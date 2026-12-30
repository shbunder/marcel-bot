import Darwin
import Foundation

/// A folder the member lent: what the server knows it by, the name the member reads, and where it is on this Mac.
public struct LentFolder: Equatable, Sendable, Identifiable {
    /// `fld_` and a few letters: stays the same for as long as the folder is lent.
    public let id: String
    public var name: String
    /// Nil while it cannot be found: it was moved or deleted, or its disk is not connected.
    public var url: URL?

    public init(id: String, name: String, url: URL?) {
        self.id = id
        self.name = name
        self.url = url
    }
}

/// One entry of a folder, as `list_files` gives it.
public struct Entry: Equatable, Sendable {
    public var name: String
    public var isFolder: Bool
    /// Bytes; nil for a folder.
    public var size: Int?
    public var changed: Date
}

public struct Listing: Equatable, Sendable {
    public var entries: [Entry]
    public var more: Bool
}

public struct Reading: Equatable, Sendable {
    public var text: String
    public var fromLine: Int
    public var lines: Int
    public var more: Bool
}

public struct Line: Equatable, Sendable {
    public var path: String
    public var line: Int
    public var text: String
}

public struct Found: Equatable, Sendable {
    public var found: [Line]
    public var more: Bool
}

/// Reads the folders a member lent, and nothing else (docs/contract.md, "The link"). It is the only thing between a
/// request of the server and the files of this Mac, so every request is checked here, whatever the server says:
///
/// - a path stays inside its folder, by itself and through every link on the way. This is checked on the file that
///   was really opened, not on the path before opening, since a link can change in between;
/// - a file or folder in one of the usual places for keys is refused, by its name without capitals, and by its whole
///   path on this Mac. What a member wrote in a document is not looked at: a password in a note is read like the rest;
/// - only ordinary files are read, in parts, never whole; a pipe or a device never makes a call wait;
/// - a file that is only in iCloud is not fetched;
/// - a folder that was taken back is gone at once, also for a call that is under way.
public struct FolderReader: Sendable {
    /// The contract's limits.
    public static let mostEntries = 500
    public static let mostLines = 2000
    public static let mostFound = 100
    public static let longestLine = 10_000
    /// Under the 1 MB the contract gives a result, with room for its other fields.
    public static let mostBytes = 900_000

    /// The folders that are lent now. Asked again and again during long work.
    private let folders: @Sendable () -> [LentFolder]
    private let now: @Sendable () -> Date
    /// How long one call may work before it gives what it has: well under the server's 60 seconds.
    private let patience: TimeInterval

    public init(folders: @escaping @Sendable () -> [LentFolder], patience: TimeInterval = 40,
                now: @escaping @Sendable () -> Date = Date.init) {
        self.folders = folders
        self.patience = patience
        self.now = now
    }

    // MARK: The four tools

    public func listFolders() -> [LentFolder] { folders() }

    public func listFiles(folder: String, path: String = "") throws -> Listing {
        try Self.fetchingNothing { try list(folder, path) }
    }

    public func readFile(folder: String, path: String, fromLine: Int = 1, lines: Int = FolderReader.mostLines)
        throws -> Reading {
        try Self.fetchingNothing { try read(folder, path, fromLine: fromLine, lines: lines) }
    }

    public func searchFiles(folder: String, words: String, path: String = "") throws -> Found {
        try Self.fetchingNothing { try search(folder, words: words, path: path) }
    }

    private func list(_ folder: String, _ path: String) throws -> Listing {
        let opened = try open(folder, path, as: .folder)
        defer { close(opened.descriptor) }
        guard let directory = fdopendir(dup(opened.descriptor)) else { throw Refused.cannotBeRead }
        defer { closedir(directory) }
        var names: [String] = []
        // More entries than anybody reads in one go: the first twenty thousand, then `more`.
        let most = 20_000
        while let entry = readdir(directory), names.count <= most {
            let name = withUnsafePointer(to: &entry.pointee.d_name) {
                $0.withMemoryRebound(to: CChar.self, capacity: Int(MAXNAMLEN) + 1) { String(cString: $0) }
            }
            if name != ".", name != ".." { names.append(name) }
        }
        names.sort()
        var entries: [Entry] = []
        var bytes = 0
        for name in names.prefix(Self.mostEntries) {
            var about = stat()
            guard fstatat(opened.descriptor, name, &about, AT_SYMLINK_NOFOLLOW) == 0 else { continue }
            let isFolder = about.st_mode & S_IFMT == S_IFDIR
            bytes += Self.onTheLink(name) + 80
            if bytes > Self.mostBytes { return Listing(entries: entries, more: true) }
            entries.append(Entry(name: name, isFolder: isFolder, size: isFolder ? nil : Int(about.st_size),
                                 changed: Date(timeIntervalSince1970: TimeInterval(about.st_mtimespec.tv_sec))))
        }
        return Listing(entries: entries, more: names.count > Self.mostEntries)
    }

    private func read(_ folder: String, _ path: String, fromLine: Int, lines: Int) throws -> Reading {
        let opened = try open(folder, path, as: .file)
        defer { close(opened.descriptor) }
        let first = max(1, fromLine)
        let wanted = min(max(0, lines), Self.mostLines)
        let until = now().addingTimeInterval(patience)
        var given: [String] = []
        var bytes = 0
        var number = 0
        var more = false
        try eachLine(of: opened.descriptor) { line in
            number += 1
            if number < first {
                // On the way to a far line of a very large file: not for ever.
                if number % 4096 == 0 { try stillAllowed(folder, until: until) }
                return true
            }
            let cut = Self.cut(line)
            // The line end is two bytes on the link.
            bytes += Self.onTheLink(cut) + 2
            // The first line that is asked for is always given, however it is written: one line cut at its length
            // is far under the limit.
            if given.count == wanted || (bytes > Self.mostBytes && !given.isEmpty) {
                more = true
                return false
            }
            given.append(cut)
            return true
        }
        return Reading(text: given.map { $0 + "\n" }.joined(), fromLine: first, lines: given.count, more: more)
    }

    private func search(_ folder: String, words: String, path: String) throws -> Found {
        let start = try open(folder, path, as: .folder)
        close(start.descriptor)
        let wanted = words.lowercased()
        guard !wanted.isEmpty else { return Found(found: [], more: false) }
        let until = now().addingTimeInterval(patience)
        let top = Paths.parts(path).joined(separator: "/")
        var found: [Line] = []
        var bytes = 0
        // Where the search is: each folder it is in, with the names in it and how far it got. A folder's own content
        // comes at the place of its name, so what is found is in the order of the paths, the same every time.
        var places: [(inside: String, names: [Name], next: Int)] = []
        try stillAllowed(folder, until: until)
        places.append((top, (try? names(in: folder, top)) ?? [], 0))
        while var place = places.popLast() {
            guard place.next < place.names.count else { continue }
            let name = place.names[place.next]
            place.next += 1
            places.append(place)
            // Taken back or stopped: it ends here. Out of time: what was found so far, and that there is more.
            do { try stillAllowed(folder, until: until) } catch Refused.tookTooLong {
                return Found(found: found, more: true)
            }
            let relative = place.inside.isEmpty ? name.text : place.inside + "/" + name.text
            switch name.kind {
            case .folder:
                // Not into a secret place, and not through a link: `names` gives a link as neither file nor folder.
                guard !Secrets.isSecret(part: name.text), let below = try? names(in: folder, relative) else { continue }
                places.append((relative, below, 0))
            case .file:
                guard let file = try? open(folder, relative, as: .file) else { continue }
                defer { close(file.descriptor) }
                var number = 0
                var full = false
                try? eachLine(of: file.descriptor, most: Self.mostSearched) { line in
                    number += 1
                    if number % 4096 == 0, Task.isCancelled || now() > until { return false }
                    guard line.lowercased().contains(wanted) else { return true }
                    let cut = Self.cut(line)
                    bytes += Self.onTheLink(relative) + Self.onTheLink(cut) + 40
                    if found.count == Self.mostFound || bytes > Self.mostBytes {
                        full = true
                        return false
                    }
                    found.append(Line(path: relative, line: number, text: cut))
                    return true
                }
                if full { return Found(found: found, more: true) }
            case .other: continue
            }
        }
        return Found(found: found, more: false)
    }

    /// How many bytes a text takes on the link, where it is written as JSON: a quote, a backslash and a slash take
    /// two, a sign below a space takes up to six, and every other byte is itself. A file full of such signs would
    /// otherwise go over the contract's megabyte three times, and the server closes a link for less.
    static func onTheLink(_ text: String) -> Int {
        var bytes = 0
        for byte in text.utf8 {
            switch byte {
            case UInt8(ascii: "\""), UInt8(ascii: "\\"), UInt8(ascii: "/"): bytes += 2
            case 0..<0x20: bytes += 6
            default: bytes += 1
            }
        }
        return bytes
    }

    /// Of each file only its first part is searched: a file of many megabytes is a log or a dump.
    static let mostSearched = 4_000_000

    // MARK: Opening, the one way in

    enum Kind { case file, folder }

    struct Opened {
        var descriptor: Int32
        /// Where the opened file really is on this Mac.
        var real: String
    }

    /// Opens `path` inside the lent folder `id`, and gives it only when what was really opened is inside that folder,
    /// holds no secret anywhere on its whole path, is on this Mac, and is of the kind that was asked for.
    func open(_ id: String, _ path: String, as kind: Kind) throws -> Opened {
        guard let lent = folders().first(where: { $0.id == id }) else { throw Refused.notLent }
        // As it was asked: no way up, no whole path, nothing a file name cannot hold. By its bytes (`Paths`).
        guard path.utf8.first != Paths.slash, !path.utf8.contains(0) else { throw Refused.leavesTheFolder }
        let parts = Paths.parts(path)
        guard !parts.contains(where: Paths.isDots) else { throw Refused.leavesTheFolder }
        // Where the folder is, in the form the Mac itself gives for what is open: the same form as for the file below.
        guard let root = lent.url.flatMap({ Self.place(of: $0.path) }) else { throw Refused.folderGone(lent.name) }
        let asked = parts.isEmpty ? root : (Paths.same(root, "/") ? "" : root) + "/" + parts.joined(separator: "/")
        // By its name, before anything is opened: a secret is not even touched.
        if Secrets.holdsSecrets(asked) { throw Refused.holdsSecrets }
        var before = stat()
        if stat(asked, &before) == 0 {
            // Kept in iCloud and not here: opening it would fetch it.
            if Self.isElsewhere(before) { throw Refused.notOnThisMac }
            // A pipe or a device is not even opened: opening one can do something by itself, as with a serial port.
            // What it is by the time it is open is looked at again below.
            let type = before.st_mode & S_IFMT
            if type != S_IFREG, type != S_IFDIR { throw kind == .file ? Refused.notAFile : Refused.notAFolder }
        }
        // Without waiting: a pipe that nobody writes to would otherwise never open.
        let descriptor = Darwin.open(asked, O_RDONLY | O_NONBLOCK | O_CLOEXEC)
        guard descriptor >= 0 else {
            switch errno {
            case ENOENT, ENOTDIR: throw Refused.notThere
            case ELOOP: throw Refused.leavesTheFolder
            // It, or a folder on the way to it, is only in iCloud, and nothing is fetched (`fetchingNothing`).
            case EDEADLK: throw Refused.notOnThisMac
            default: throw Refused.cannotBeRead
            }
        }
        do {
            // What was really opened, after every link on the way.
            guard let real = Self.path(of: descriptor) else { throw Refused.cannotBeRead }
            guard Self.isInside(real, root) else { throw Refused.leavesTheFolder }
            if Secrets.holdsSecrets(real) { throw Refused.holdsSecrets }
            var about = stat()
            guard fstat(descriptor, &about) == 0 else { throw Refused.cannotBeRead }
            if Self.isElsewhere(about) { throw Refused.notOnThisMac }
            let type = about.st_mode & S_IFMT
            switch kind {
            case .folder: guard type == S_IFDIR else { throw Refused.notAFolder }
            case .file:
                guard type == S_IFREG else { throw Refused.notAFile }
                // From here on it is read as every file is.
                _ = fcntl(descriptor, F_SETFL, fcntl(descriptor, F_GETFL) & ~O_NONBLOCK)
            }
            return Opened(descriptor: descriptor, real: real)
        } catch {
            close(descriptor)
            throw error
        }
    }

    /// A whole disk: everything on this Mac is inside it. macOS shows the same files at `/` and, without the system
    /// itself, at `/System/Volumes/Data`; what is opened in either says it is at `/…`.
    static let wholeDisks = ["/", "/System/Volumes/Data"] // not shown: places of macOS

    /// Whether what was opened at `real` is the lent folder at `root` or inside it. Both in the Mac's own form, and
    /// compared by their bytes.
    static func isInside(_ real: String, _ root: String) -> Bool {
        if wholeDisks.contains(where: { Paths.same($0, root) }) { return true }
        return Paths.same(real, root) || Paths.begins(real, with: root + "/")
    }

    /// Where a folder is, as the Mac says of it once it is open; nil when it is not there or is no folder.
    static func place(of path: String) -> String? {
        let descriptor = Darwin.open(path, O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_DIRECTORY)
        guard descriptor >= 0 else { return nil }
        defer { close(descriptor) }
        return Self.path(of: descriptor)
    }

    /// While `reading` runs, this thread fetches nothing that is only in iCloud: not the file that is asked for, and
    /// not a folder on the way to it. Opening such a thing then fails, and the answer says it is not on this Mac.
    /// Afterwards the thread is as it was: it is borrowed from a pool, and whatever runs on it next may fetch again.
    /// The whole reading stays on this one thread: nothing in it waits for anything else.
    static func fetchingNothing<Read>(_ reading: () throws -> Read) rethrows -> Read {
        #if os(macOS)
        let before = fetching
        _ = setiopolicy_np(IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES, IOPOL_SCOPE_THREAD,
                           IOPOL_MATERIALIZE_DATALESS_FILES_OFF)
        defer {
            if before >= 0 { _ = setiopolicy_np(IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES, IOPOL_SCOPE_THREAD, before) }
        }
        #endif
        return try reading()
    }

    #if os(macOS)
    /// Whether this thread fetches what is only in iCloud, as macOS names it.
    static var fetching: Int32 { getiopolicy_np(IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES, IOPOL_SCOPE_THREAD) }
    #endif

    /// The path with every link followed; nil when it is not there.
    static func real(_ path: String) -> String? {
        guard let resolved = realpath(path, nil) else { return nil }
        defer { free(resolved) }
        return String(cString: resolved)
    }

    /// Where an open file really is.
    static func path(of descriptor: Int32) -> String? {
        var buffer = [CChar](repeating: 0, count: Int(MAXPATHLEN))
        guard fcntl(descriptor, F_GETPATH, &buffer) == 0 else { return nil }
        return String(decoding: buffer.prefix { $0 != 0 }.map { UInt8(bitPattern: $0) }, as: UTF8.self)
    }

    /// A file whose content is in iCloud and not on this Mac.
    static func isElsewhere(_ about: stat) -> Bool {
        about.st_flags & UInt32(SF_DATALESS) != 0
    }

    // MARK: Reading in parts

    private struct Name {
        enum Kind { case file, folder, other }
        var text: String
        var kind: Kind

    }

    /// The names in a folder inside the lent one, in order, each with whether it is a file or a folder. A link is
    /// neither: a search never goes through one, so it cannot go round in a ring or out of the folder.
    private func names(in id: String, _ path: String) throws -> [Name] {
        let opened = try open(id, path, as: .folder)
        defer { close(opened.descriptor) }
        guard let directory = fdopendir(dup(opened.descriptor)) else { throw Refused.cannotBeRead }
        defer { closedir(directory) }
        var names: [Name] = []
        while let entry = readdir(directory) {
            let name = withUnsafePointer(to: &entry.pointee.d_name) {
                $0.withMemoryRebound(to: CChar.self, capacity: Int(MAXNAMLEN) + 1) { String(cString: $0) }
            }
            guard name != ".", name != ".." else { continue }
            var about = stat()
            guard fstatat(opened.descriptor, name, &about, AT_SYMLINK_NOFOLLOW) == 0 else { continue }
            let kind: Name.Kind = switch about.st_mode & S_IFMT {
            case S_IFDIR: .folder
            case S_IFREG: .file
            default: .other
            }
            names.append(Name(text: name, kind: kind))
        }
        return names.sorted { $0.text < $1.text }
    }

    /// Gives each line of an open file to `take`, read in parts of 64 kB, until `take` says false, the file ends, or
    /// `most` bytes were read. Throws `notText` for a file with a zero byte at its start and `holdsSecrets` for a
    /// private key under whatever name.
    private func eachLine(of descriptor: Int32, most: Int = .max, _ take: (String) throws -> Bool) throws {
        var rest = Data()
        var read = 0
        var buffer = [UInt8](repeating: 0, count: 65_536)
        var first = true
        while read < most {
            let count = Darwin.read(descriptor, &buffer, buffer.count)
            if count < 0 { throw Refused.cannotBeRead }
            if count == 0 { break }
            read += count
            let part = Data(buffer[0..<count])
            if first {
                first = false
                if part.prefix(8192).contains(0) { throw Refused.notText }
                if Secrets.isPrivateKey(start: part.prefix(4096)) { throw Refused.holdsSecrets }
            }
            rest.append(part)
            while let end = rest.firstIndex(of: UInt8(ascii: "\n")) {
                let line = rest[rest.startIndex..<end]
                rest = Data(rest[rest.index(after: end)...])
                guard try take(Self.text(line)) else { return }
            }
            // One line that does not end: it is cut anyway, so the start of it is enough to keep.
            if rest.count > Self.longestLine * 8 { rest = Data(rest.prefix(Self.longestLine * 8)) }
        }
        if !rest.isEmpty { _ = try take(Self.text(rest)) }
    }

    /// The bytes of one line as text; what is no text shows as a mark. A line of Windows loses its extra end.
    private static func text(_ line: Data) -> String {
        var line = line
        if line.last == UInt8(ascii: "\r") { line.removeLast() }
        return String(decoding: line, as: UTF8.self)
    }

    /// A line of at most 10,000 characters; a longer one is cut there and ends in "…".
    static func cut(_ line: String) -> String {
        line.count <= longestLine ? line : String(line.prefix(longestLine)) + "…"
    }

    /// Whether the work may go on: the folder is still lent, nobody stopped the call, and there is time left.
    private func stillAllowed(_ id: String, until: Date) throws {
        guard folders().contains(where: { $0.id == id }) else { throw Refused.notLent }
        try Task.checkCancellation()
        if now() > until { throw Refused.tookTooLong }
    }
}
