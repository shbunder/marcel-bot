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
        /// What is sent: the value the member gave, or `.none` for "back to normal".
        public var mine: SettingValue
        /// The value the setting then has: what the member gave, or its normal value for "back to normal". This is
        /// what is shown and named, and what is compared with what the server has.
        public var becomes: SettingValue
        /// What the server had for this setting at the moment the member gave theirs. When the server has another
        /// value later, somebody else changed it, however the member's own save went.
        public var from: SettingValue
        /// What somebody else saved for this setting meanwhile; nil when nobody did.
        public var theirs: SettingValue?
        /// Why it was not saved, when it is no mistake of the value: the server out of reach, or its own sentence.
        public var reason: String?

        public init(mine: SettingValue, becomes: SettingValue, from: SettingValue, theirs: SettingValue? = nil,
                    reason: String? = nil) {
            self.mine = mine
            self.becomes = becomes
            self.from = from
            self.theirs = theirs
            self.reason = reason
        }
    }

    /// How often a save is sent again by itself when the server says the file moved but this setting did not.
    static let tries = 3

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

    /// The whole file as the member typed it, which the server has not saved.
    public struct KeptText: Equatable, Sendable {
        public var mine: String
        /// The file's text at the moment the member began typing theirs. When the file has another text later,
        /// somebody else changed it, however the member's own save went.
        public var from: String
        /// The file as somebody else saved it meanwhile; nil when nobody did.
        public var theirs: String?
        /// Why it was not saved, when it has no mistake and nobody saved meanwhile: the server out of reach, or its
        /// own sentence.
        public var reason: String?

        public init(mine: String, from: String, theirs: String? = nil, reason: String? = nil) {
            self.mine = mine
            self.from = from
            self.theirs = theirs
            self.reason = reason
        }
    }

    /// A setting that was found, with the file it is in.
    public struct Found: Identifiable, Equatable, Sendable {
        public var file: String
        public var setting: Setting
        public var id: String { file + " " + setting.key }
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
    /// What the member is typing for a setting, and the value of the server it started from.
    private var drafts: [String: [String: (value: SettingValue, from: SettingValue)]] = [:]
    /// The saves of one file go one after the other, each with the newest version: this is the last one.
    @ObservationIgnored private var queue: [String: Task<Bool, Never>] = [:]
    private var keptTexts: [String: KeptText] = [:]
    private var wrongTexts: [String: [SettingsMistake]] = [:]
    private var writing: Set<String> = []
    /// The text somebody is typing for a file and has not sent, and the file's text it started from.
    private var textDrafts: [String: (text: String, from: String)] = [:]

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
        // Asked for by the member or by a stream that opened: what the server has now is taken as it is.
        for name in files where read[name] != nil { await load(name, asItIs: true) }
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

    /// Gives a setting another value; `.none` puts it back to normal. True when the setting is as the member wants
    /// it. The saves of one file go one after the other, each with the newest version, so two settings changed
    /// right after each other are both saved. When the server says the file moved but this setting did not, the
    /// save is sent again by itself. When it is not saved, the value stays kept with why: a mistake beside the
    /// setting, what somebody else really saved for it meanwhile, or the reason. A second change of the same setting
    /// while one is on its way does nothing.
    @discardableResult
    public func change(_ key: String, to value: SettingValue, in name: String) async -> Bool {
        guard let setting = setting(key, in: name), setting.canChange, value != .unreadable, !isSaving(key, in: name)
        else { return false }
        saving[name, default: []].insert(key)
        drafts[name]?[key] = nil
        let becomes = value == .none ? setting.normal : value
        // What the server has now, at the moment the member gives theirs: the value to hold every later one against.
        let from = setting.value
        kept[name, default: [:]][key] = Kept(mine: value, becomes: becomes, from: from)
        wrong[name]?.removeAll { $0.key == key }
        let earlier = queue[name]
        let save = Task { @MainActor [weak self] in
            _ = await earlier?.value
            return await self?.send(key, value, becomes: becomes, from: from, in: name) ?? false
        }
        queue[name] = save
        let done = await save.value
        saving[name]?.remove(key)
        return done
    }

    private func send(_ key: String, _ value: SettingValue, becomes: SettingValue, from: SettingValue,
                      in name: String) async -> Bool {
        var said = ""
        for _ in 0..<Self.tries {
            guard let file = read[name], let now = file.settings.first(where: { $0.key == key })?.value else { return false }
            // Its turn has come, with the newest version, so the server would take it. But if the setting is no
            // longer what it was when the member gave theirs, somebody else changed it meanwhile: not sent.
            if now == becomes {
                kept[name]?[key] = nil
                return true
            }
            if now != from {
                kept[name]?[key] = Kept(mine: value, becomes: becomes, from: from, theirs: now,
                                        reason: said.isEmpty ? nil : said)
                return false
            }
            do {
                let after = try await client.change([key: value], in: name, version: file.version)
                took(after)
                told[name] = after.version
                kept[name]?[key] = nil
                wrong[name]?.removeAll { $0.key == key || $0.key == nil }
                saved(name, key)
                return true
            } catch SettingsError.mistakes(let mistakes) {
                wrong[name] = (wrong[name] ?? []).filter { $0.key != key && $0.key != nil } + mistakes
                return false
            } catch SettingsError.savedInBetween(let sentence) {
                said = SettingsError.savedInBetween(sentence).sentence
                // The file as it is now, which is newer than the one this save was sent with.
                guard let now = try? await client.file(name) else { break }
                took(now)
                // Read again. The next round holds this setting against what it was when the member gave theirs: the
                // same means another setting of the file moved, and the save goes again with the version of now.
            } catch SettingsError.gone(let sentence) {
                forget(name)
                files.removeAll { $0 == name }
                problem = SettingsError.gone(sentence).sentence
                return false
            } catch {
                // A request the app itself stopped says nothing; the value is still what the member gave.
                var reason: String?
                say(error) { reason = $0 }
                kept[name]?[key]?.reason = reason
                if reason == nil { kept[name]?[key] = nil }
                return false
            }
        }
        kept[name]?[key]?.reason = said
        return false
    }

    /// The member keeps what they gave, over what somebody else saved meanwhile, or tries again what was not saved.
    @discardableResult
    public func keepMine(_ key: String, in name: String) async -> Bool {
        guard let mine = kept[name]?[key]?.mine else { return false }
        return await change(key, to: mine, in: name)
    }

    /// The member lets go of what they gave: the setting is as the server has it.
    public func letGo(_ key: String, in name: String) {
        kept[name]?[key] = nil
        drafts[name]?[key] = nil
        wrong[name]?.removeAll { $0.key == key }
    }

    /// What the member is typing for a setting, before it is saved. Kept here so that it is not lost when the same
    /// setting changes elsewhere meanwhile: saving it is then the same choice as after a save that came too late.
    /// The server's own value is no draft.
    public func typed(_ key: String, _ value: SettingValue, in name: String) {
        guard let setting = setting(key, in: name), setting.canChange, kept[name]?[key] == nil else { return }
        if value == setting.value {
            drafts[name]?[key] = nil
        } else {
            drafts[name, default: [:]][key] = (value, drafts[name]?[key]?.from ?? setting.value)
        }
    }

    /// What the member is typing for this setting; nil when nothing other than what is saved.
    public func draft(_ key: String, in name: String) -> SettingValue? { drafts[name]?[key]?.value }

    /// What a switch or a choice shows: what the member gave while it is on its way, else what the server has. One
    /// whose save failed goes back to what the server has, so that it never says something that is not so.
    public func chosen(_ key: String, in name: String) -> SettingValue? {
        if isSaving(key, in: name), let kept = kept[name]?[key] { return kept.becomes }
        return setting(key, in: name)?.value
    }

    private func setting(_ key: String, in name: String) -> Setting? {
        read[name]?.settings.first { $0.key == key }
    }

    // MARK: One row open

    /// A page shows each setting as one line, and one of them open: its choices or its field, what a wrong value can
    /// do, and the way back to normal. This is the one the member opened, by its file and its key.
    public private(set) var opened: Found.ID?

    /// A tap on the line of a setting: it opens, and the one that was open closes. A tap on the open one closes it.
    public func tapped(_ key: String, in name: String) {
        let id = name + " " + key
        opened = opened == id ? nil : id
    }

    /// The member left the page: the next time it shows lines only, but for what needs them.
    public func leftThePage() { opened = nil }

    /// Whether a page shows this setting open: the one the member opened, and every one that needs them, which a
    /// tap does not close.
    public func showsOpen(_ key: String, in name: String) -> Bool {
        opened == name + " " + key || needsTheMember(key, in: name)
    }

    /// What must not wait behind a closed line: a value that was not saved or is wrong, one somebody else saved
    /// meanwhile, words in a field that were not saved yet, and a setting that only shows how things are and is not
    /// as it should be, such as an account without its key: its sentence says what to do.
    private func needsTheMember(_ key: String, in name: String) -> Bool {
        if kept[name]?[key] != nil || drafts[name]?[key] != nil || mistake(key, in: name) != nil { return true }
        guard let setting = setting(key, in: name) else { return false }
        return setting.fixed && setting.changed
    }

    // MARK: The file as text

    /// Saves the whole file as the member typed it. True when the server saved it, or when it is the file as it is.
    /// It waits its turn behind the saves of this file that are on their way, and goes with the newest version.
    /// When it is not saved, the text stays kept: with its mistakes, each with its line; beside the file as somebody
    /// else saved it meanwhile; or with the reason. A second save while one is on its way does nothing.
    @discardableResult
    public func write(_ text: String, to name: String) async -> Bool {
        guard let file = read[name], !writing.contains(name) else { return false }
        writing.insert(name)
        wrongTexts[name] = nil
        // The file's text this one started from: where the typing began, or the choice that is being made.
        let from = textDrafts[name]?.from ?? keptTexts[name].map { $0.theirs ?? $0.from } ?? file.text
        textDrafts[name] = nil
        keptTexts[name] = KeptText(mine: text, from: from)
        let earlier = queue[name]
        let save = Task { @MainActor [weak self] in
            _ = await earlier?.value
            return await self?.sendText(text, from: from, to: name) ?? false
        }
        queue[name] = save
        let done = await save.value
        writing.remove(name)
        return done
    }

    private func sendText(_ text: String, from: String, to name: String) async -> Bool {
        var said = ""
        for _ in 0..<Self.tries {
            guard let file = read[name] else { return false }
            // The file as it is: nothing to send.
            guard text != file.text else {
                keptTexts[name] = nil
                return true
            }
            // Its turn has come with the newest version, so the server would take it. But the file is no longer the
            // text this one started from: somebody else changed it meanwhile. Not sent; the member chooses.
            if file.text != from {
                keptTexts[name] = KeptText(mine: text, from: from, theirs: file.text, reason: said.isEmpty ? nil : said)
                return false
            }
            do {
                let after = try await client.write(text, to: name, version: file.version)
                took(after)
                told[name] = after.version
                keptTexts[name] = nil
                // Each setting that has another value now, for who shows it elsewhere.
                for setting in after.settings where file.settings.first(where: { $0.key == setting.key })?.value != setting.value {
                    saved(name, setting.key)
                }
                return true
            } catch SettingsError.mistakes(let mistakes) {
                wrongTexts[name] = mistakes
                return false
            } catch SettingsError.savedInBetween(let sentence) {
                said = SettingsError.savedInBetween(sentence).sentence
                guard let now = try? await client.file(name) else { break }
                took(now)
                // Read again. The next round holds the file against the text this one started from: the same means
                // only the version moved, and the save goes again with the version of now.
            } catch SettingsError.gone(let sentence) {
                forget(name)
                files.removeAll { $0 == name }
                problem = SettingsError.gone(sentence).sentence
                return false
            } catch {
                var reason: String?
                say(error) { reason = $0 }
                keptTexts[name]?.reason = reason
                return false
            }
        }
        keptTexts[name]?.reason = said
        return false
    }

    /// The text the member typed for this file that is not saved.
    public func keptText(in name: String) -> KeptText? { keptTexts[name] }

    /// What the member is typing in the file, before it is sent. Kept here and not in the view, so that it is still
    /// there after "As a list", another page or the search, and is not lost when the file changes elsewhere: it then
    /// becomes the choice with both texts. The file's own text is no draft.
    public func typeText(_ text: String, in name: String) {
        guard let file = read[name], !writing.contains(name) else { return }
        if let kept = keptTexts[name] {
            // Typing on in a text that was not saved: what is kept follows. Back at the file as it is, with nothing
            // of anybody else's beside it, there is nothing to keep.
            if text == file.text, kept.theirs == nil {
                keptTexts[name] = nil
                wrongTexts[name] = nil
            } else {
                keptTexts[name]?.mine = text
            }
        } else if text == file.text {
            textDrafts[name] = nil
        } else {
            textDrafts[name] = (text, textDrafts[name]?.from ?? file.text)
        }
    }

    /// What stands in the editor of a file: what the member typed and is not saved, else the file as it is saved.
    public func textShown(in name: String) -> String {
        keptTexts[name]?.mine ?? textDrafts[name]?.text ?? read[name]?.text ?? ""
    }

    /// The text that is being typed for this file; nil when it is the file as it is saved.
    public func textDraft(in name: String) -> String? { textDrafts[name]?.text }

    /// What is wrong in the text that was last sent, each with its line, in the server's words.
    public func textMistakes(in name: String) -> [SettingsMistake] { wrongTexts[name] ?? [] }

    /// Whether a save of the whole file is on its way.
    public func isWriting(_ name: String) -> Bool { writing.contains(name) }

    /// The member keeps the text they typed, over the file somebody else saved meanwhile: it is sent again.
    @discardableResult
    public func keepMyText(in name: String) async -> Bool {
        guard let mine = keptTexts[name]?.mine else { return false }
        return await write(mine, to: name)
    }

    /// The member lets go of the text they typed: the file is as the server has it.
    public func letGoOfText(in name: String) {
        keptTexts[name] = nil
        textDrafts[name] = nil
        wrongTexts[name] = nil
    }

    // MARK: Finding a setting

    /// Reads every file the server names that was not read yet: the field on top looks in all of them.
    public func openAll() async {
        for name in files where read[name] == nil { await load(name) }
    }

    /// The settings that have every one of these words in their line, their key or their value, whatever the capitals
    /// and accents. In the order of the files, and in a file what was changed first. Nothing typed finds nothing.
    public func find(_ words: String) -> [Found] {
        let wanted = Self.plain(words).split(separator: " ")
        guard !wanted.isEmpty else { return [] }
        return files.flatMap { name in
            shown(name).filter { setting in
                wanted.allSatisfy { Self.plain(Self.words(of: setting)).contains($0) }
            }
            .map { Found(file: name, setting: $0) }
        }
    }

    /// Everything a setting can be found by: its name, its line, its key, its value and its choices, each in the
    /// file's own words and in the words the app shows for them ("nl" and "Nederlands").
    static func words(of setting: Setting) -> String {
        var all = [setting.name, setting.says, setting.key, SettingWords.typed(setting.value),
                   SettingWords.words(setting.value, key: setting.key, kind: setting.kind)]
        if case .list(let list) = setting.value { all += list }
        for choice in setting.choices ?? [] { all += [choice, SettingWords.choice(choice, key: setting.key)] }
        return all.joined(separator: " ")
    }

    private static func plain(_ text: String) -> String {
        text.folding(options: [.caseInsensitive, .diacriticInsensitive], locale: nil)
    }

    // MARK: What a page shows without being asked

    /// What a page of this file shows by itself: what was changed, then what a wrong value can do harm with. A
    /// setting with `risks` is always on a page.
    public func onThePage(_ name: String) -> [Setting] {
        shown(name).filter { $0.changed || !$0.risks.isEmpty }
    }

    /// The rest: not changed and without a risk. There when looked for.
    public func foundBySearchOnly(_ name: String) -> [Setting] {
        shown(name).filter { !$0.changed && $0.risks.isEmpty }
    }

    // MARK: The family's accounts

    /// Settings that belong together in a file: an AI account's, or one member's. A file without such groups is one
    /// group.
    public struct Group: Identifiable, Equatable, Sendable {
        public var id: String
        /// An account's own name. Nil for a member's group, where each line names the member, and for the rest.
        public var title: String?
        /// The account this group is of, to take it away; nil for any other group.
        public var account: String?
        public var settings: [Setting]
    }

    /// The settings in their groups, each group where its first setting stands. `accounts.<name>.…` is an account,
    /// `people.<id>.…` a member.
    public static func groups(of settings: [Setting]) -> [Group] {
        var groups: [Group] = []
        for setting in settings {
            let parts = setting.key.split(separator: ".").map(String.init)
            let isAccount = parts.count >= 3 && parts[0] == "accounts" // not shown: a key of the contract
            let isMember = parts.count >= 3 && parts[0] == "people" // not shown: a key of the contract
            let id = isAccount || isMember ? parts[0] + "." + parts[1] : ""
            if let at = groups.firstIndex(where: { $0.id == id }) {
                groups[at].settings.append(setting)
                if groups[at].title == nil || isAccount, let about = setting.about { groups[at].title = about }
            } else {
                // Whom the server says it is about; an account's own name until it does. A member has no heading
                // until the server names them: an id is not a name.
                groups.append(Group(id: id, title: setting.about ?? (isAccount ? parts[1] : nil),
                                    account: isAccount ? parts[1] : nil, settings: [setting]))
            }
        }
        return groups
    }

    /// The groups of a file as a page shows them, in the server's own order: a parent looks for a person or an
    /// account first, so those stay where the file has them. `all`: also what was not changed and has no risk.
    public func groups(_ name: String, all: Bool) -> [Group] {
        Self.groups(of: (read[name]?.settings ?? []).filter { all || inSight($0, in: name) })
    }

    /// How many settings of a file a page does not show by itself: "And 4 more".
    public func behind(_ name: String) -> Int {
        (read[name]?.settings ?? []).filter { !inSight($0, in: name) }.count
    }

    /// What a page shows without being asked. What was changed, always. In the family's file, what most parents
    /// change: who may spend what, and the web on or off; its accounts and the rest are one tap further, on the same
    /// page. In any other file, what a wrong value can do harm with.
    private func inSight(_ setting: Setting, in name: String) -> Bool {
        if setting.changed { return true }
        guard name == Self.family else { return !setting.risks.isEmpty }
        return setting.key.hasPrefix("people.") // not shown: a key of the contract
            && (setting.key.hasSuffix(".dollars_a_day") || setting.key.hasSuffix(".web")) // not shown: keys
    }

    /// Who uses an account now, by the family's file: their names where the server gives them, and how many.
    public struct Users: Equatable, Sendable {
        public var names: [String]
        public var count: Int
    }

    /// The members whose account this is, for the question before it is taken away.
    public func users(of account: String) -> Users {
        let theirs = (read[Self.family]?.settings ?? []).filter {
            $0.key.hasPrefix("people.") && $0.key.hasSuffix(".account") && $0.value == .text(account) // not shown: keys
        }
        return Users(names: theirs.compactMap(\.about), count: theirs.count)
    }

    /// Why the last account was not made or not taken away, in the server's words where it said any.
    public private(set) var accountProblem: String?

    /// A form that opens anew has nothing to say about an earlier try.
    public func forgetAccountProblem() { accountProblem = nil }

    /// Whether this can be the name of an account: 1 to 20 small letters or digits, starting with a letter.
    public static func isAccountName(_ name: String) -> Bool {
        name.wholeMatch(of: /[a-z][a-z0-9]{0,19}/) != nil
    }

    /// The accounts the family's file has, in its order.
    public var accounts: [String] {
        Self.groups(of: read[Self.family]?.settings ?? []).compactMap(\.account)
    }

    /// Makes an AI account in the family's file: its name, its provider, and the model behind each level that was
    /// given; a level left empty is the server's to fill. One request. Nothing is sent for a name that cannot be
    /// one, or that an account already has: that would change the other account.
    @discardableResult
    public func addAccount(_ name: String, provider: String, models: [String: String]) async -> Bool {
        guard Self.isAccountName(name), read[Self.family] != nil else { return false }
        var changes: [String: SettingValue] = ["accounts.\(name).provider": .text(provider)] // not shown: a key
        for (level, model) in models {
            let typed = model.trimmingCharacters(in: .whitespaces)
            if !typed.isEmpty { changes["accounts.\(name).\(level)"] = .text(typed) } // not shown: a key
        }
        return await sendToTheFamily(changes) { [weak self] in
            guard let self, self.accounts.contains(name) else { return nil }
            return String(localized: "There is an account with this name already.", bundle: .module)
        }
    }

    /// Takes an AI account away, with everything of it. One that is gone already is taken away. The server refuses
    /// an account a member uses, and the last one, in its own words.
    @discardableResult
    public func takeAway(account name: String) async -> Bool {
        guard read[Self.family] != nil else { return false }
        guard accounts.contains(name) else { return true }
        var gone = false
        let done = await sendToTheFamily(["accounts.\(name)": .none]) { [weak self] in // not shown: a key
            // Taken away by somebody else meanwhile: that is what was asked.
            if self?.accounts.contains(name) == false { gone = true }
            return gone ? "" : nil
        }
        if gone { accountProblem = nil }
        return done || gone
    }

    /// One request to the family's file, in its turn behind its other saves, and again by itself when the file moved
    /// meanwhile. `stop` is asked before each try, on the file as it is then: a sentence stops it.
    private func sendToTheFamily(_ changes: [String: SettingValue], unless stop: @escaping @MainActor () -> String?) async -> Bool {
        let name = Self.family
        accountProblem = nil
        let earlier = queue[name]
        let save = Task { @MainActor [weak self] () -> Bool in
            _ = await earlier?.value
            guard let self else { return false }
            var said = ""
            for _ in 0..<Self.tries {
                guard let file = self.read[name] else { return false }
                if let why = stop() {
                    self.accountProblem = why.isEmpty ? nil : why
                    return false
                }
                do {
                    let after = try await self.client.change(changes, in: name, version: file.version)
                    self.took(after)
                    self.told[name] = after.version
                    return true
                } catch SettingsError.mistakes(let mistakes) {
                    self.accountProblem = mistakes.map(\.says).joined(separator: " ")
                    return false
                } catch SettingsError.savedInBetween(let sentence) {
                    said = SettingsError.savedInBetween(sentence).sentence
                    guard let now = try? await self.client.file(name) else { break }
                    self.took(now)
                } catch SettingsError.gone(let sentence) {
                    self.forget(name)
                    self.files.removeAll { $0 == name }
                    self.problem = SettingsError.gone(sentence).sentence
                    return false
                } catch {
                    self.say(error) { self.accountProblem = $0 }
                    return false
                }
            }
            self.accountProblem = said
            return false
        }
        queue[name] = save
        return await save.value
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
        if let file = read[name], file.version != version { await load(name, told: version) }
    }

    // MARK: Private

    /// Reads a file. `asItIs`: whatever its version, as after a pull to refresh or a stream that opened. `told`: the
    /// version the stream said it has now.
    private func load(_ name: String, asItIs: Bool = false, told version: Int? = nil) async {
        do {
            let file = try await client.file(name)
            // An older answer that arrives late does not replace a newer file. A file that really went back, as on
            // a server put back from a backup, is taken when it was asked for as it is, or is what the stream told.
            if let have = read[name], file.version < have.version, !asItIs, file.version != version { return }
            took(file)
            if told[name] == nil { told[name] = file.version }
            problems[name] = nil
        } catch SettingsError.gone {
            forget(name)
            files.removeAll { $0 == name }
        } catch {
            say(error) { problems[name] = $0 }
        }
    }

    /// A file as the server has it now. What was kept and is the file's own value now needs no choice any more; a
    /// setting somebody is typing in, and that got another value elsewhere, becomes a choice with both values. The
    /// member's own file says how the app looks.
    private func took(_ file: SettingsFile) {
        let name = file.name
        read[name] = file
        // The whole file as text, by the same rule: a kept text that is the file now needs no choice; another text
        // than the one it started from is somebody else's; back at that one, nothing of theirs is in the way.
        if let one = keptTexts[name], !writing.contains(name) {
            if file.text == one.mine {
                keptTexts[name] = nil
            } else {
                keptTexts[name]?.theirs = file.text == one.from ? nil : file.text
            }
        }
        if let draft = textDrafts[name], file.text != draft.from {
            textDrafts[name] = nil
            if file.text != draft.text { keptTexts[name] = KeptText(mine: draft.text, from: draft.from, theirs: file.text) }
        }
        // What was kept and is not on its way. The file's own value now: nothing left to choose. Another value than
        // when the member gave theirs: somebody else changed it, and the member chooses, however their own save
        // went. Back at what it was: nothing of anybody else's stands in the way.
        for (key, one) in kept[name] ?? [:] where !isSaving(key, in: name) {
            guard let now = file.settings.first(where: { $0.key == key })?.value else { continue }
            if now == one.becomes {
                kept[name]?[key] = nil
            } else {
                kept[name]?[key]?.theirs = now == one.from ? nil : now
            }
        }
        for (key, draft) in drafts[name] ?? [:] {
            guard let now = file.settings.first(where: { $0.key == key })?.value, now != draft.from else { continue }
            drafts[name]?[key] = nil
            if now != draft.value {
                kept[name, default: [:]][key] = Kept(mine: draft.value, becomes: draft.value, from: draft.from, theirs: now)
            }
        }
        guard name == Self.mine, case .text(let now)? = file.settings.first(where: { $0.key == "look" })?.value, // not shown: a key
              now != look else { return }
        look = now
        lookMemory.write(now)
    }

    private func forget(_ name: String) {
        if opened?.hasPrefix(name + " ") == true { opened = nil }
        textDrafts[name] = nil
        keptTexts[name] = nil
        wrongTexts[name] = nil
        told[name] = nil
        read[name] = nil
        problems[name] = nil
        wrong[name] = nil
        kept[name] = nil
        drafts[name] = nil
    }

    private func say(_ error: any Error, _ tell: (String) -> Void) {
        // A request the app itself stopped is no fault of the server: nothing is said, and what was there stays.
        if Stopped.was(error) { return }
        let known = (error as? SettingsError) ?? .outOfReach
        if known == .signedOut { signedOut = true }
        tell(known.sentence)
    }
}
