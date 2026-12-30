#if os(macOS)
import Foundation

/// Why a folder was not lent, in one plain sentence for the member.
public enum LendRefused: Error, Equatable, Sendable {
    /// The folder is one of the usual places for keys, or lies in one: nothing in it would ever be read.
    case holdsSecrets
    /// It is no folder, or it is not there.
    case notAFolder
    /// This Mac did not let the app keep its way to the folder.
    case notAllowed

    public var sentence: String {
        switch self {
        case .holdsSecrets:
            String(localized: "That folder is a place where keys are kept, so it cannot be lent.", bundle: .module)
        case .notAFolder: String(localized: "That is not a folder.", bundle: .module)
        case .notAllowed: String(localized: "This Mac did not allow that folder to be lent.", bundle: .module)
        }
    }
}

/// A folder that holds very much at once: lending it is allowed, but the member is asked once first.
public enum WholePlace: Equatable, Sendable {
    /// Somebody's whole home folder.
    case home
    /// The folder with the home folder of everybody on this Mac.
    case everyHome
    /// The whole disk of this Mac.
    case disk
    /// The folder with every other disk that is connected.
    case everyDisk
    /// A whole other disk, by its name.
    case otherDisk(String)
}

/// Where the list of lent folders is kept between two launches.
public protocol LentFolderMemory: Sendable {
    func load() -> Data?
    /// Nil: nothing is lent any more.
    func save(_ data: Data?)
}

/// The app's own settings on this Mac. Nothing in the list is secret: names, places, and macOS's own note of each
/// folder.
public struct DefaultsLentFolderMemory: LentFolderMemory, @unchecked Sendable {
    private let defaults: UserDefaults
    static let key = "MarcelLentFolders" // not shown: a settings key

    public init(defaults: UserDefaults = .standard) { self.defaults = defaults }

    public func load() -> Data? { defaults.data(forKey: Self.key) }

    public func save(_ data: Data?) {
        if let data { defaults.set(data, forKey: Self.key) } else { defaults.removeObject(forKey: Self.key) }
    }
}

/// The folders the member lent on this Mac.
///
/// macOS keeps the app inside its own folder. A folder the member chose in the system's own folder window is handed
/// to the app for reading only, and the app keeps macOS's note of it (a security-scoped bookmark, made read only) so
/// the folder is still lent after the app opens again. Taking a folder back gives that up at once.
public final class LentFolderStore: @unchecked Sendable {
    /// One lent folder, as the member reads it on the page.
    public struct Lent: Equatable, Sendable, Identifiable {
        public var id: String
        public var name: String
        /// Where it is on this Mac, or where it was when it was last found.
        public var path: String
        /// False when it was moved or deleted, or its disk is not connected.
        public var isThere: Bool

        public init(id: String, name: String, path: String, isThere: Bool) {
            self.id = id
            self.name = name
            self.path = path
            self.isThere = isThere
        }
    }

    private struct Kept: Codable {
        var id: String
        var name: String
        var path: String
        /// macOS's own note of the folder, with which it is found again, also after it was moved.
        var bookmark: Data
    }

    private struct Folder {
        var kept: Kept
        /// The folder as macOS handed it over; nil while it cannot be found.
        var url: URL?
    }

    private let memory: any LentFolderMemory
    private let lock = NSLock()
    private var all: [Folder] = []
    private var heard: (@Sendable () -> Void)?
    private var lookedAgain = Date.distantPast

    /// Called after a folder was lent or taken back, never for a change that changed nothing.
    public var changed: (@Sendable () -> Void)? {
        get { lock.withLock { heard } }
        set { lock.withLock { heard = newValue } }
    }

    public init(memory: any LentFolderMemory = DefaultsLentFolderMemory()) {
        self.memory = memory
        let kept = memory.load().flatMap { try? JSONDecoder().decode([Kept].self, from: $0) } ?? []
        all = kept.map { Self.find($0) }
        if all.contains(where: { $0.url != nil }) { save() }
    }

    deinit {
        for folder in all { folder.url?.stopAccessingSecurityScopedResource() }
    }

    /// What the page shows: every lent folder, also one that cannot be found now.
    public var lent: [Lent] {
        lock.withLock {
            all.map { folder in
                let place = folder.url.flatMap { FolderReader.real($0.path) }
                return Lent(id: folder.kept.id, name: folder.kept.name, path: place ?? folder.kept.path,
                            isThere: place != nil)
            }
        }
    }

    /// What the reader reads from. Asked again and again: a folder that was taken back is not in the next answer.
    public var folders: [LentFolder] {
        lock.withLock {
            // A disk that was connected since: looked for again, but not at every call.
            if all.contains(where: { $0.url == nil }), Date().timeIntervalSince(lookedAgain) > 10 { findMissing() }
            return all.map { LentFolder(id: $0.kept.id, name: $0.kept.name, url: $0.url) }
        }
    }

    /// What a real path on this Mac is, when it is more than a folder among others.
    public static func whole(_ path: String) -> WholePlace? {
        let parts = path.split(separator: "/").map(String.init)
        let users = "Users", shared = "Shared", disks = "Volumes" // not shown: names of folders of macOS
        let data = ["System", "Volumes", "Data"] // not shown: names of folders of macOS
        switch parts.count {
        case 0: return .disk
        case 1 where parts[0] == users: return .everyHome
        case 1 where parts[0] == disks: return .everyDisk
        case 2 where parts[0] == users && parts[1] != shared: return .home
        case 2 where parts[0] == disks: return .otherDisk(parts[1])
        // Where macOS keeps everything that is not the system itself.
        case 3 where parts == data: return .disk
        default: return nil
        }
    }

    /// The same for a folder the member chose, before it is lent.
    public func whole(_ chosen: URL) throws -> WholePlace? {
        let handed = chosen.startAccessingSecurityScopedResource()
        defer { if handed { chosen.stopAccessingSecurityScopedResource() } }
        guard let place = FolderReader.real(chosen.path) else { throw LendRefused.notAFolder }
        return Self.whole(place)
    }

    /// Lends the folder the member chose. One that is lent already stays as it is.
    @discardableResult
    public func lend(_ chosen: URL) throws -> LentFolder {
        // The folder window hands the folder over for as long as this takes.
        let handed = chosen.startAccessingSecurityScopedResource()
        defer { if handed { chosen.stopAccessingSecurityScopedResource() } }
        var isFolder: ObjCBool = false
        guard FileManager.default.fileExists(atPath: chosen.path, isDirectory: &isFolder), isFolder.boolValue,
              let place = FolderReader.real(chosen.path) else { throw LendRefused.notAFolder }
        if Secrets.holdsSecrets(place) { throw LendRefused.holdsSecrets }
        let (lent, isNew): (LentFolder, Bool) = try lock.withLock {
            if let already = all.first(where: { $0.url.flatMap { FolderReader.real($0.path) } == place }) {
                return (LentFolder(id: already.kept.id, name: already.kept.name, url: already.url), false)
            }
            guard let bookmark = try? chosen.bookmarkData(
                options: [.withSecurityScope, .securityScopeAllowOnlyReadAccess], includingResourceValuesForKeys: nil,
                relativeTo: nil) else { throw LendRefused.notAllowed }
            let kept = Kept(id: Self.newId(), name: URL(fileURLWithPath: place).lastPathComponent, path: place,
                            bookmark: bookmark)
            let folder = Self.find(kept)
            guard folder.url != nil else { throw LendRefused.notAllowed }
            all.append(folder)
            save()
            return (LentFolder(id: folder.kept.id, name: folder.kept.name, url: folder.url), true)
        }
        if isNew { changed?() }
        return lent
    }

    /// Takes a folder back: from then on nothing in it is given, also not to a call that is under way.
    public func takeBack(_ id: String) {
        let taken: Bool = lock.withLock {
            guard let at = all.firstIndex(where: { $0.kept.id == id }) else { return false }
            all.remove(at: at).url?.stopAccessingSecurityScopedResource()
            save()
            return true
        }
        if taken { changed?() }
    }

    /// Takes every folder back: the Mac is signed out, and lends nothing to whoever signs in next.
    public func takeAllBack() {
        let taken: Bool = lock.withLock {
            guard !all.isEmpty else { return false }
            for folder in all { folder.url?.stopAccessingSecurityScopedResource() }
            all = []
            save()
            return true
        }
        if taken { changed?() }
    }

    /// Looks again for the folders that could not be found: when the page opens, and when the app comes to the front.
    public func lookAgain() {
        lock.withLock { findMissing() }
    }

    // MARK: Under the lock

    private func findMissing() {
        lookedAgain = Date()
        var found = false
        for at in all.indices where all[at].url == nil {
            all[at] = Self.find(all[at].kept)
            found = found || all[at].url != nil
        }
        if found { save() }
    }

    private func save() {
        let kept = all.map(\.kept)
        memory.save(kept.isEmpty ? nil : try? JSONEncoder().encode(kept))
    }

    // MARK: macOS's note of a folder

    /// Finds a kept folder again and takes what macOS hands over. A folder that was moved or renamed comes with its
    /// new place and name.
    private static func find(_ kept: Kept) -> Folder {
        var stale = false
        guard let url = try? URL(resolvingBookmarkData: kept.bookmark,
                                 options: [.withSecurityScope, .withoutUI, .withoutMounting], relativeTo: nil,
                                 bookmarkDataIsStale: &stale) else { return Folder(kept: kept, url: nil) }
        // False outside macOS's sandbox, where nothing has to be handed over.
        _ = url.startAccessingSecurityScopedResource()
        guard let place = FolderReader.real(url.path) else {
            url.stopAccessingSecurityScopedResource()
            return Folder(kept: kept, url: nil)
        }
        var kept = kept
        kept.path = place
        kept.name = URL(fileURLWithPath: place).lastPathComponent
        if stale, let renewed = try? url.bookmarkData(
            options: [.withSecurityScope, .securityScopeAllowOnlyReadAccess], includingResourceValuesForKeys: nil,
            relativeTo: nil) {
            kept.bookmark = renewed
        }
        return Folder(kept: kept, url: url)
    }

    /// `fld_` and eight letters and digits.
    static func newId() -> String {
        let letters = Array("abcdefghijklmnopqrstuvwxyz0123456789") // not shown: an id
        return "fld_" + String((0..<8).map { _ in letters.randomElement()! }) // not shown: an id
    }
}
#endif
