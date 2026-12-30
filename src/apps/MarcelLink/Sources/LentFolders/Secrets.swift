import Foundation

/// A path as bytes. Swift's own letters will not do for cutting and comparing paths: an accent at the start of a name
/// joins the slash before it into one letter, so `a/` followed by such a name has no slash to cut at, and does not
/// begin with `a/`. A slash is one byte and is never part of another letter's bytes.
enum Paths {
    static let slash = UInt8(ascii: "/")

    /// The parts between the slashes, empty ones left out.
    static func parts(_ path: String) -> [String] {
        path.utf8.split(separator: slash, omittingEmptySubsequences: true).map { String(decoding: $0, as: UTF8.self) }
    }

    static func begins(_ text: String, with start: String) -> Bool { text.utf8.starts(with: start.utf8) }

    static func ends(_ text: String, with end: String) -> Bool {
        text.utf8.reversed().starts(with: end.utf8.reversed())
    }

    static func same(_ one: String, _ other: String) -> Bool { one.utf8.elementsEqual(other.utf8) }

    /// `.` or `..`: the folder itself, or the way up.
    static func isDots(_ part: String) -> Bool { same(part, ".") || same(part, "..") }
}

/// Which files and folders are the usual places for keys, by their names and places (docs/contract.md, "The link":
/// `.env` files, private keys, `.ssh`, `.git/config`, the server's own folders), and more of the same kind. A lent
/// folder never gives these, whoever asks.
///
/// A name is compared without capitals and with its letters brought to one form: a Mac does not tell `.ENV` from
/// `.env`, nor a letter written in another way from the same letter.
public enum Secrets {
    /// The part of a path as it is compared: small letters, one form for each letter.
    static func plain(_ name: String) -> String {
        name.precomposedStringWithCompatibilityMapping.lowercased()
    }

    /// Folders that are secret with everything in them: sign-ins of ssh, gpg and the cloud programs.
    static let folders: Set<String> = [".ssh", ".gnupg", ".aws", ".kube", ".docker", "keychains", ".azure",
                                       ".terraform.d", ".password-store"]
    /// Files that are secret by their whole name: sign-ins, and what was typed in a terminal.
    static let files: Set<String> = [".netrc", ".git-credentials", ".npmrc", ".pypirc", ".pgpass", ".htpasswd",
                                     ".vault-token", ".my.cnf", ".zsh_history", ".bash_history"]
    /// Private keys by the start of their name, and `.env` with whatever follows.
    static let keyStarts = ["id_rsa", "id_ed25519", "id_ecdsa", "id_dsa", ".env"]
    /// Private keys and stores of them by the end of their name, and a file of settings that ends in `.env`.
    static let keyEnds = [".pem", ".key", ".p12", ".pfx", ".p8", ".ppk", ".jks", ".keystore", ".kdbx", ".env"]
    /// Secret by a folder and what is directly in it.
    static let pairs: [(in: String, name: String)] = [
        (".git", "config"), (".config", "gh"), (".config", "gcloud"), (".config", "op"), (".config", "rclone"),
        (".cargo", "credentials"), (".cargo", "credentials.toml"),
    ]
    /// Marcel's own server, which may run on the Mac that lends. Its folders hold the conversations of every member
    /// of the family, the copies of them, and this computer's keys: one member lending their home folder must not
    /// open them. By the start of the name, so that every edition's folders are covered and none is named here.
    static let marcel = "marcel" // not shown: the start of a folder's name
    static let marcelsFolders = ".marcel" // not shown: the start of a folder's name
    static let marcelsCopies = "-backups" // not shown: the end of a folder's name
    static let settings = ".config" // not shown: the name of a folder

    /// Whether one part of a path is secret by itself.
    static func isSecret(part: String) -> Bool {
        let name = plain(part)
        return folders.contains(name) || files.contains(name)
            || keyStarts.contains { Paths.begins(name, with: $0) } || keyEnds.contains { Paths.ends(name, with: $0) }
            || Paths.begins(name, with: marcelsFolders)
            || (Paths.begins(name, with: marcel) && Paths.ends(name, with: marcelsCopies))
    }

    /// The two folders in a home's Library that hold the member's own documents: iCloud Drive, and the cloud drives
    /// of others such as Dropbox, Google Drive and OneDrive.
    static let cloudDocuments: Set<String> = ["mobile documents", "cloudstorage"] // not shown: names of folders

    /// Whether a path leads to one of the usual places for keys, or through one: by any of its parts, by a folder
    /// and what is in it (`.git/config`), or because it is inside the `Library` of somebody's home, where apps keep
    /// their own sign-ins. That holds wherever the home stands: on this disk, on an old Mac's disk, in a copy of a
    /// disk. The member's cloud documents in a Library are not: they are documents like any other, and inside them
    /// the usual names stay refused.
    ///
    /// This goes by names and places only. A password that a member wrote in a document is read like the rest of it.
    public static func holdsSecrets(_ path: String) -> Bool {
        let parts = Paths.parts(path)
        // A path is judged as it really is. One that still goes up is not trusted to stay where it says.
        if parts.contains(where: { Paths.same($0, "..") }) { return true }
        if parts.contains(where: isSecret(part:)) { return true }
        let names = parts.map(plain)
        for (at, name) in names.enumerated() where at > 0 {
            let folder = names[at - 1]
            if pairs.contains(where: { $0.in == folder && $0.name == name }) { return true }
            if folder == settings, Paths.begins(name, with: marcel) { return true }
        }
        // <anywhere>/Users/<somebody>/Library, also when the home folder itself was lent.
        for at in names.indices where names[at] == "users" && at + 2 < names.count && names[at + 2] == "library" {
            if !(at + 3 < names.count && cloudDocuments.contains(names[at + 3])) { return true }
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
