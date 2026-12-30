import Foundation

/// Tells the home server that this phone disconnects (MAR-261), so its app token is let in no longer and its push
/// address hears nothing more. The phone forgets itself first; this gets the token it had.
public protocol DisconnectTelling: Sendable {
    /// True when the server took it, or no longer knew the token. False when it could not be reached or refused.
    func disconnect(token: String) async -> Bool
}

/// The real one: `DELETE <backend>/devices/<this device>` with the device's own app token (docs/contract.md,
/// "Devices"). A device that was never told its id, one paired before devices had one, asks the list which it is.
public struct BackendDisconnect: DisconnectTelling {
    /// Seconds to wait for a server out of reach before saying it was not told.
    public static let patience: TimeInterval = 10

    public let address: URL
    /// What the server knows this device by, when the sign-in said so.
    public let device: String?
    let session: URLSession

    public init(address: URL, device: String? = nil, session: URLSession = BackendDisconnect.session()) {
        self.address = address
        self.device = device
        self.session = session
    }

    public static func session() -> URLSession {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.timeoutIntervalForRequest = patience
        configuration.timeoutIntervalForResource = patience
        return URLSession(configuration: configuration)
    }

    public func disconnect(token: String) async -> Bool {
        let devices = BackendDevices(address: address, tokens: OneToken(token), session: session)
        do {
            guard let id = try await thisDevice(devices) else { return false }
            try await devices.signOut(id)
            return true
        } catch DevicesError.signedOut {
            // The server no longer knows this token, which is what disconnecting asks of it.
            return true
        } catch {
            return false
        }
    }

    private func thisDevice(_ devices: BackendDevices) async throws -> String? {
        if let device { return device }
        return try await devices.devices().first(where: \.thisOne)?.id
    }
}

/// The token a device had, for the last thing it asks with it.
private struct OneToken: TokenSource {
    let value: String

    init(_ value: String) { self.value = value }

    func token() throws -> String? { value }
}

extension Pairing {
    /// "Disconnect this phone": the phone forgets itself at once, as `forget` does, and gets back what tells the
    /// server it was paired with, with the token it had (MAR-261). A phone that was not paired has nothing to tell.
    public func leave(telling server: (PairedBackend) -> any DisconnectTelling) -> @Sendable () async -> Bool {
        guard let backend, let token = try? tokens(for: backend).token() else {
            forget()
            return { true }
        }
        let telling = server(backend)
        forget()
        return { await telling.disconnect(token: token) }
    }
}
