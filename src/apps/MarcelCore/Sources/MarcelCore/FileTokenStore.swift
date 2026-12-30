import Foundation

/// The sign-in kept in a file: for a Mac app that is signed for its own Mac only. Such an app cannot use the Keychain
/// the iPhone uses, and the Mac's older Keychain would ask for the Mac's password after every new install.
///
/// The file is in the app's own folder, which macOS keeps other apps out of. It is readable by this user only, it is
/// written whole or not at all, and it is left out of backups, so the sign-in never ends up on another disk.
public struct FileTokenStore: TokenStore {
    public let file: URL

    public init(file: URL) {
        self.file = file
    }

    /// In the app's own folder for what it keeps.
    public static func inTheAppsOwnFolder(named name: String = "sign-in") throws -> FileTokenStore {
        let folder = try FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask,
                                                 appropriateFor: nil, create: true)
        return FileTokenStore(file: folder.appendingPathComponent(name))
    }

    public func token() throws -> String? {
        guard let data = FileManager.default.contents(atPath: file.path) else {
            if FileManager.default.fileExists(atPath: file.path) { throw TokenUnreadable() }
            return nil
        }
        let token = String(decoding: data, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
        return token.isEmpty ? nil : token
    }

    public func save(_ token: String) throws {
        let manager = FileManager.default
        try manager.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        // Made beside it with the right to read it already set, then put in its place in one step: at no moment is
        // the sign-in readable by others, or half written.
        let fresh = file.deletingLastPathComponent().appendingPathComponent("." + file.lastPathComponent + ".new")
        try? manager.removeItem(at: fresh)
        guard manager.createFile(atPath: fresh.path, contents: Data(token.utf8),
                                 attributes: [.posixPermissions: 0o600]) else { throw CocoaError(.fileWriteUnknown) }
        var kept = fresh
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try kept.setResourceValues(values)
        if manager.fileExists(atPath: file.path) {
            _ = try manager.replaceItemAt(file, withItemAt: fresh)
        } else {
            try manager.moveItem(at: fresh, to: file)
        }
        // Replacing may keep what the old file said of itself: said again for the file that stays.
        try manager.setAttributes([.posixPermissions: 0o600], ofItemAtPath: file.path)
        var stays = file
        try stays.setResourceValues(values)
    }

    public func delete() throws {
        guard FileManager.default.fileExists(atPath: file.path) else { return }
        try FileManager.default.removeItem(at: file)
    }
}
