import Foundation

/// Why a lent folder did not give what was asked, in one plain sentence. The sentence goes to the server as the
/// answer; it names no path of this Mac outside the lent folder.
public enum Refused: Error, Equatable, Sendable {
    /// No folder with this id is lent, or it was taken back.
    case notLent
    /// The path leaves the lent folder, by itself or through a link in the folder.
    case leavesTheFolder
    /// The file or folder is one of the usual places for keys, by its name or by where it is.
    case holdsSecrets
    /// Nothing is there under that name.
    case notThere
    /// It is there, but it is no ordinary file: a folder, a pipe, a device.
    case notAFile
    /// It is there, but it is no folder.
    case notAFolder
    /// The file is kept in iCloud and is not on this Mac now. Reading it would fetch it.
    case notOnThisMac
    /// It is not text: a picture, a program.
    case notText
    /// The lent folder itself cannot be found: it was moved or deleted, or its disk is not connected.
    case folderGone(String)
    /// This Mac did not allow it to be read.
    case cannotBeRead
    /// It took longer than a call may.
    case tookTooLong

    public var sentence: String {
        switch self {
        case .notLent: String(localized: "That folder is not lent.", bundle: .module)
        case .leavesTheFolder: String(localized: "That path leaves the lent folder.", bundle: .module)
        case .holdsSecrets: String(localized: "That is one of the usual places for keys, so it is not read.", bundle: .module)
        case .notThere: String(localized: "Nothing is there under that name.", bundle: .module)
        case .notAFile: String(localized: "That is not a file that can be read.", bundle: .module)
        case .notAFolder: String(localized: "That is not a folder.", bundle: .module)
        case .notOnThisMac:
            String(localized: "That file is kept in iCloud and is not on this Mac now.", bundle: .module)
        case .notText: String(localized: "That file is not text.", bundle: .module)
        case .folderGone(let name):
            String(localized: """
                The folder “\(name)” cannot be found: it was moved or deleted, or its disk is not connected.
                """, bundle: .module)
        case .cannotBeRead: String(localized: "This Mac did not allow that to be read.", bundle: .module)
        case .tookTooLong: String(localized: "That took too long. Ask for a smaller part.", bundle: .module)
        }
    }
}
