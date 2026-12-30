import Foundation

/// Which files and folders are the usual places for keys, by their names (docs/contract.md, "The link": `.env*`, private keys, `.ssh`,
/// `.git/config`), and a few more places of the same kind. A lent folder never gives these, whoever asks.
///
/// A name is compared without capitals and with its letters brought to one form: a Mac does not tell `.ENV` from
/// `.env`, nor a letter written in another way from the same letter.
public enum Secrets {
    /// The part of a path as it is compared: small letters, one form for each letter.
    static func plain(_ name: String) -> String {
        name.precomposedStringWithCompatibilityMapping.lowercased()
    }

    /// Folders that are secret with everything in them.
    static let folders: Set<String> = [".ssh", ".gnupg", ".aws", ".kube", ".docker", "keychains"]
    /// Files that are secret by their whole name.
    static let files: Set<String> = [".netrc", ".git-credentials", ".npmrc", ".pypirc", ".pgpass", ".htpasswd"]
    /// Private keys by the start of their name.
    static let keyStarts = ["id_rsa", "id_ed25519", "id_ecdsa", "id_dsa"]
    /// Private keys and stores of them by the end of their name.
    static let keyEnds = [".pem", ".key", ".p12", ".pfx", ".p8", ".ppk", ".jks", ".keystore", ".kdbx"]

    /// Whether one part of a path is secret by itself.
    static func isSecret(part: String) -> Bool {
        let name = plain(part)
        return name.hasPrefix(".env") || folders.contains(name) || files.contains(name)
            || keyStarts.contains { name.hasPrefix($0) } || keyEnds.contains { name.hasSuffix($0) }
    }

    /// The two folders in a home's Library that hold the member's own documents: iCloud Drive, and the cloud drives
    /// of others such as Dropbox, Google Drive and OneDrive.
    static let cloudDocuments: Set<String> = ["mobile documents", "cloudstorage"] // not shown: names of folders

    /// Whether a path leads to one of the usual places for keys, or through one: by any of its parts, by
    /// `.git/config`, or because it is inside a `Library` folder directly in somebody's home, where apps keep their
    /// own sign-ins. The member's cloud documents in that Library are not: they are documents like any other, and
    /// inside them the usual names stay refused.
    ///
    /// This goes by names and places only. A password that a member wrote in a document is read like the rest of it.
    public static func holdsSecrets(_ path: String) -> Bool {
        let parts = path.split(separator: "/").map(String.init)
        // A path is judged as it really is. One that still goes up is not trusted to stay where it says.
        if parts.contains("..") { return true }
        if parts.contains(where: isSecret(part:)) { return true }
        let names = parts.map(plain)
        for (at, name) in names.enumerated() where at > 0 {
            if name == "config", names[at - 1] == ".git" { return true }
        }
        // /Users/<somebody>/Library, also when the home folder itself was lent.
        if names.count >= 3, names[0] == "users", names[2] == "library" {
            return !(names.count >= 4 && cloudDocuments.contains(names[3]))
        }
        return false
    }

    /// Whether the start of a file is a private key, under whatever name: `-----BEGIN … PRIVATE KEY-----`.
    public static func isPrivateKey(start: Data) -> Bool {
        guard let begin = start.range(of: Data("-----BEGIN ".utf8)) else { return false } // not shown: a key's start
        let after = start[begin.upperBound...].prefix(64)
        return after.range(of: Data("PRIVATE KEY-----".utf8)) != nil // not shown: a key's start
    }
}
