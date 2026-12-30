import Foundation

/// What this app knows about itself: which Marcel it is, which version, and where it looks for the server. The build
/// writes these into the app's Info.plist from the edition's settings (`src/editions/`); nothing of it is written here.
public struct ThisApp: Equatable, Sendable {
    /// The name under the icon, such as the test Marcel's own.
    public var name: String
    /// The version, and what it was built from: `1.0 (a1b2c3d)`.
    public var version: String
    /// The server the app looks for first. Nil when the build gave none.
    public var server: URL?

    public init(name: String, version: String, server: URL?) {
        self.name = name
        self.version = version
        self.server = server
    }

    /// The app this code runs in.
    public static let current = ThisApp(info: Bundle.main.infoDictionary)

    /// Read from an Info.plist. A value that is missing, empty or was never filled in (`$(…)`) counts as not given.
    public init(info: [String: Any]?) {
        func given(_ key: String) -> String? {
            guard let value = info?[key] as? String, !value.isEmpty, !value.contains("$(") else { return nil }
            return value
        }
        let display = "CFBundleDisplayName" // not shown: an Info.plist key
        let bundle = "CFBundleName" // not shown: an Info.plist key
        let short = "CFBundleShortVersionString" // not shown: an Info.plist key
        let built = "MarcelBuiltFrom" // not shown: an Info.plist key
        let address = "MarcelServerAddress" // not shown: an Info.plist key
        let fallback = "Marcel" // not shown: a name, never translated
        name = given(display) ?? given(bundle) ?? fallback
        version = [given(short), given(built).map { "(\($0))" }].compactMap { $0 }.joined(separator: " ")
        server = given(address).flatMap(URL.init(string:)).flatMap { $0.host == nil ? nil : $0 }
    }
}
