import Foundation

/// Which Marcel this is: the real one, or the test Marcel beside it on the same device. They are one app from one code,
/// built with names of their own, so that they share nothing: not the App Group, the Keychain or the link the widget
/// and the share extension open the app with. The build takes the names from the edition's settings (`src/editions/`,
/// through `src/apps/scripts/edition.py`) and writes them into the Info.plist of the app and of each extension; this
/// reads them from there. No name of an edition is written in the code.
public struct AppEdition: Equatable, Sendable {
    /// The App Group the app and its extensions share, and no other app.
    public let appGroup: String
    /// Where in the Keychain the app token is kept.
    public let keychainService: String
    /// The app's own link scheme, the part before `://conversation`.
    public let urlScheme: String

    /// The names of a bundle that was given none, such as the packages' tests. They belong to no app.
    public static let unnamed = AppEdition(appGroup: "group.marcel.unnamed",
                                           keychainService: "marcel.unnamed.app-token", urlScheme: "marcel-unnamed")

    /// The Marcel this code runs in: the names in its own Info.plist. A bundle without them, such as the packages'
    /// tests, is `unnamed`.
    public static let current = AppEdition(info: Bundle.main.infoDictionary)

    public init(appGroup: String, keychainService: String, urlScheme: String) {
        self.appGroup = appGroup
        self.keychainService = keychainService
        self.urlScheme = urlScheme
    }

    /// The names in an Info.plist; each missing or empty one is that of `unnamed`.
    public init(info: [String: Any]?) {
        func name(_ key: String, _ otherwise: String) -> String {
            guard let value = info?[key] as? String, !value.isEmpty, !value.contains("$(") else { return otherwise }
            return value
        }
        let group = "MarcelAppGroup" // not shown: an Info.plist key
        let keychain = "MarcelKeychainService" // not shown: an Info.plist key
        let scheme = "MarcelURLScheme" // not shown: an Info.plist key
        self.init(appGroup: name(group, Self.unnamed.appGroup),
                  keychainService: name(keychain, Self.unnamed.keychainService),
                  urlScheme: name(scheme, Self.unnamed.urlScheme))
    }

    /// The server the app was built to look for first (`MARCEL_SERVER_ADDRESS` of its edition), as the one field of a
    /// new device starts. Empty when the build gave none.
    public static func serverAddress(info: [String: Any]? = Bundle.main.infoDictionary) -> String {
        let key = "MarcelServerAddress" // not shown: an Info.plist key
        guard let value = info?[key] as? String, !value.contains("$(") else { return "" }
        return value
    }

    /// A link that opens this Marcel, and never the other: `<scheme>://<place>`.
    public func link(_ place: String) -> URL {
        URL(string: "\(urlScheme)://\(place)")!
    }
}
