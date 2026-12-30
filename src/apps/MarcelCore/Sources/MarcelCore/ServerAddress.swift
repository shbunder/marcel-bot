import Foundation

/// Where a new device looks for the server, as the member left or typed it in the one field for it
/// (docs/contract.md, "Signing in", step 0).
public struct ServerAddress: Equatable, Sendable {
    public let url: URL

    /// Reads what was typed. Without `https://` in front, that is meant. Plain `http://` is taken only for a server on
    /// this same computer.
    public init(_ text: String) throws {
        var text = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if !text.contains("://") { text = "https://" + text }
        guard var parts = URLComponents(string: text), let scheme = parts.scheme?.lowercased(),
              scheme == "https" || scheme == "http", let host = parts.host, !host.isEmpty,
              parts.user == nil, parts.password == nil, parts.query == nil, parts.fragment == nil
        else { throw ServerAddressError.notAnAddress }
        while parts.path.hasSuffix("/") { parts.path.removeLast() }
        guard let url = parts.url else { throw ServerAddressError.notAnAddress }
        let bare = host.lowercased().trimmingCharacters(in: CharacterSet(charactersIn: "[]"))
        guard scheme == "https" || PairingLink.thisMachine.contains(bare) else { throw ServerAddressError.notSafe }
        self.url = url
    }
}

public enum ServerAddressError: Error, LocalizedError, Equatable {
    case notAnAddress
    /// An address in every other way, but plain HTTP to another computer.
    case notSafe

    public var errorDescription: String? {
        switch self {
        case .notAnAddress:
            String(localized: "That is not the address of a server. It looks like https://marcel.example.org.",
                   bundle: .module)
        case .notSafe:
            String(localized: "An address on another computer must begin with https://.", bundle: .module)
        }
    }
}
