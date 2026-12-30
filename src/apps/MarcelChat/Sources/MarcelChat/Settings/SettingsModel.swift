import MarcelCore
import Observation
import SwiftUI

/// The member's settings (docs/contract.md, "Settings"): the files the server names, each read when it is opened,
/// and one setting changed at a time.
///
/// Every sentence here that reaches the member is the server's: what a setting `says`, a mistake, and why a file was
/// not read or not saved. A value the member gave that could not be saved is kept (`Kept`), with the value somebody
/// else saved meanwhile beside it, until the member chooses: their words are never thrown away.
@MainActor
@Observable
public final class SettingsModel {
    /// What the member gave for a setting and the server has not saved.
    public struct Kept: Equatable, Sendable {
        /// The value the member gave.
        public var mine: SettingValue
        /// What somebody else saved meanwhile; nil when the save failed for another reason.
        public var theirs: SettingValue?
    }

    /// Where the look is kept between two starts of the app, so that it starts in the look it had.
    public struct LookMemory {
        public var read: () -> String?
        public var write: (String) -> Void

        public init(read: @escaping () -> String?, write: @escaping (String) -> Void) {
            self.read = read
            self.write = write
        }

        /// On this device, with the app's other small things.
        public static var onThisDevice: LookMemory {
            let key = "MarcelLook" // not shown: a key
            return LookMemory(read: { UserDefaults.standard.string(forKey: key) },
                              write: { UserDefaults.standard.set($0, forKey: key) })
        }

        /// Nowhere: for a demo and for pictures.
        public static var nowhere: LookMemory { LookMemory(read: { nil }, write: { _ in }) }
    }

    /// The member's `look`, the one setting the app itself follows: `device`, `light` or `dark`. As it was at the
    /// last start until the member's own file is read.
    public private(set) var look: String

    /// The colour scheme a look asks for; nil for `device`, and for a look this version does not know: as the device is.
    public static func scheme(_ look: String?) -> ColorScheme? {
        switch look {
        case "light": .light // not shown: a value of the contract
        case "dark": .dark // not shown: the same
        default: nil
        }
    }

    /// The files this member may change, in the server's order: `mine`, `family` for a parent, one for each project.
    public private(set) var files: [String] = []
    /// Why the list of files could not be read; nil when it was.
    public private(set) var problem: String?
    /// The server no longer knows this device's sign-in.
    public private(set) var signedOut = false

    private var read: [String: SettingsFile] = [:]
    private var problems: [String: String] = [:]
    private var wrong: [String: [SettingsMistake]] = [:]
    private var kept: [String: [String: Kept]] = [:]
    private var saving: [String: Set<String>] = [:]

    @ObservationIgnored private let client: any SettingsClient
    @ObservationIgnored private let lookMemory: LookMemory
    /// The version of each file as the stream or a save of this device last told it.
    @ObservationIgnored private var told: [String: Int] = [:]

    /// A setting was saved from this device: its file and its key. A name, tone or model has one value, whichever
    /// door changed it, so who shows it elsewhere reads it again.
    @ObservationIgnored public var saved: (String, String) -> Void = { _, _ in }
    /// A file moved to another version, and not by a save of this device.
    @ObservationIgnored public var changedElsewhere: (String) -> Void = { _ in }

    public init(client: any SettingsClient, look: LookMemory = .nowhere) {
        self.client = client
        lookMemory = look
        self.look = look.read() ?? "device" // not shown: a value of the contract
    }

    // MARK: Reading

    /// Reads which files there are, and again each file that was read before. A file the server no longer names is
    /// gone: a project that was deleted, or `family` for somebody who is no parent any more.
    public func reload() async {
        do {
            files = try await client.files()
            problem = nil
        } catch {
            return say(error) { problem = $0 }
        }
        for name in read.keys where !files.contains(name) { forget(name) }
        for name in files where read[name] != nil { await load(name) }
    }

    /// Reads a file that is shown now, unless it was read before.
    public func open(_ name: String) async {
        if read[name] == nil { await load(name) }
    }

    /// The file as it was last read; nil until it was.
    public func file(_ name: String) -> SettingsFile? { read[name] }

    /// The settings of a file in the order a screen shows them: those that were changed first, then the others, each
    /// in the server's own order.
    public func shown(_ name: String) -> [Setting] {
        let all = read[name]?.settings ?? []
        return all.filter(\.changed) + all.filter { !$0.changed }
    }

    /// Why this file was not read, or its last change not saved, in the server's words; nil when all is well.
    public func problem(of name: String) -> String? { problems[name] }

    /// What is wrong with the last value given for this setting, in the server's words.
    public func mistake(_ key: String, in name: String) -> String? {
        let said = (wrong[name] ?? []).filter { $0.key == key }.map(\.says)
        return said.isEmpty ? nil : said.joined(separator: " ")
    }

    /// What is wrong with the last change that is about no setting of this file.
    public func mistakes(in name: String) -> [SettingsMistake] {
        let keys = Set((read[name]?.settings ?? []).map(\.key))
        return (wrong[name] ?? []).filter { $0.key.map { !keys.contains($0) } ?? true }
    }

    /// What the member gave for this setting that is not saved.
    public func kept(_ key: String, in name: String) -> Kept? { kept[name]?[key] }

    /// Whether a change of this setting is on its way.
    public func isSaving(_ key: String, in name: String) -> Bool { saving[name]?.contains(key) ?? false }

    // MARK: Changing

    /// Gives a setting another value; `.none` puts it back to normal. True when the server saved it. When it did
    /// not, the value stays kept with the reason: a mistake beside the setting, or what somebody else saved meanwhile
    /// beside what the member gave. A second change of the same setting while one is on its way does nothing.
    @discardableResult
    public func change(_ key: String, to value: SettingValue, in name: String) async -> Bool {
        guard let file = read[name], let setting = file.settings.first(where: { $0.key == key }), setting.canChange,
              value != .unreadable, !isSaving(key, in: name) else { return false }
        saving[name, default: []].insert(key)
        defer { saving[name]?.remove(key) }
        kept[name, default: [:]][key] = Kept(mine: value)
        wrong[name]?.removeAll { $0.key == key }
        problems[name] = nil
        do {
            let after = try await client.change([key: value], in: name, version: file.version)
            took(after)
            told[name] = after.version
            kept[name]?[key] = nil
            wrong[name] = nil
            saved(name, key)
            return true
        } catch SettingsError.mistakes(let mistakes) {
            wrong[name] = mistakes
        } catch SettingsError.savedInBetween(let said) {
            await savedInBetween(key, gave: value, in: name, said: said)
        } catch SettingsError.gone(let said) {
            forget(name)
            files.removeAll { $0 == name }
            problem = SettingsError.gone(said).sentence
        } catch {
            say(error) { problems[name] = $0 }
        }
        return false
    }

    /// The member keeps what they gave, over what somebody else saved meanwhile: it is sent again.
    @discardableResult
    public func keepMine(_ key: String, in name: String) async -> Bool {
        guard let mine = kept[name]?[key]?.mine else { return false }
        return await change(key, to: mine, in: name)
    }

    /// The member lets go of what they gave: the setting is as the server has it.
    public func letGo(_ key: String, in name: String) {
        kept[name]?[key] = nil
        wrong[name]?.removeAll { $0.key == key }
        if kept[name]?.values.contains(where: { $0.theirs != nil }) != true { problems[name] = nil }
    }

    // MARK: The stream

    /// What the one stream told. A file of settings is at another version: it is read again when it was read before.
    /// A project changed: so may its file have. The stream opened: the list of files is read again.
    public func heard(_ event: LiveEvent) {
        switch event {
        case .opened: Task { await reload() }
        case .settingsChanged(let name, let version):
            Task { await changed(name, version: version) }
        case .projectChanged(let id, _):
            let name = Self.file(ofProject: id)
            if read[name] != nil { Task { await load(name) } }
        case .changed: break
        }
    }

    /// The member's own file.
    public static let mine = "mine" // not shown: a file's name
    /// The family's file, which only the owner and parents have.
    public static let family = "family" // not shown: a file's name

    /// The file of a project's settings.
    public static func file(ofProject id: String) -> String { "projects/" + id } // not shown: a file's name

    /// The project a file is of; nil for `mine` and `family`.
    public static func project(ofFile name: String) -> String? {
        name.hasPrefix("projects/") ? String(name.dropFirst(9)) : nil // not shown: a file's name
    }

    func changed(_ name: String, version: Int) async {
        // The first word of the stream says how things are; only a version that moved since is a change.
        let before = told[name] ?? read[name]?.version
        told[name] = version
        if let before, before != version { changedElsewhere(name) }
        // A file this member did not have before: they became a parent, and the list says so.
        if !files.contains(name) { await reload() }
        // The member's own file is read also when it was never shown: the look of the app is in it.
        if name == Self.mine, read[name] == nil, files.contains(name) { return await load(name) }
        if let file = read[name], file.version != version { await load(name) }
    }

    // MARK: Private

    private func load(_ name: String) async {
        do {
            let file = try await client.file(name)
            took(file)
            if told[name] == nil { told[name] = file.version }
            problems[name] = nil
            settle(name)
        } catch SettingsError.gone {
            forget(name)
            files.removeAll { $0 == name }
        } catch {
            say(error) { problems[name] = $0 }
        }
    }

    /// The save was refused because somebody saved in between. The file is read again, and what it has now stands
    /// beside what the member gave; when it is the same, there is nothing left to choose.
    private func savedInBetween(_ key: String, gave: SettingValue, in name: String, said: String) async {
        let sentence = SettingsError.savedInBetween(said).sentence
        guard let now = try? await client.file(name) else {
            problems[name] = sentence
            return
        }
        took(now)
        let theirs = now.settings.first { $0.key == key }?.value
        if theirs == gave {
            kept[name]?[key] = nil
        } else {
            kept[name]?[key] = Kept(mine: gave, theirs: theirs)
            problems[name] = sentence
        }
    }

    /// After a file was read: what was kept and is now the file's own value needs no choice any more.
    private func settle(_ name: String) {
        guard let file = read[name] else { return }
        for (key, value) in kept[name] ?? [:] where file.settings.first(where: { $0.key == key })?.value == value.mine {
            kept[name]?[key] = nil
        }
    }

    /// A file as the server has it now. The member's own says how the app looks.
    private func took(_ file: SettingsFile) {
        read[file.name] = file
        guard file.name == Self.mine, case .text(let now)? = file.settings.first(where: { $0.key == "look" })?.value, // not shown: a key
              now != look else { return }
        look = now
        lookMemory.write(now)
    }

    private func forget(_ name: String) {
        told[name] = nil
        read[name] = nil
        problems[name] = nil
        wrong[name] = nil
        kept[name] = nil
    }

    private func say(_ error: any Error, _ tell: (String) -> Void) {
        // A request the app itself stopped is no fault of the server: nothing is said, and what was there stays.
        if Stopped.was(error) { return }
        let known = (error as? SettingsError) ?? .outOfReach
        if known == .signedOut { signedOut = true }
        tell(known.sentence)
    }
}
