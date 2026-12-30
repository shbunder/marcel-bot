import Foundation

/// Why a question about the member's devices was not answered.
public enum DevicesError: Error, Equatable, Sendable {
    /// The server no longer knows this device's sign-in. The app asks to sign in again.
    case signedOut
    case outOfReach
    /// The server's own sentence, in the member's language, shown as it is: no device waits with that code, too many
    /// wrong codes, no such device.
    case said(String)
    case unexpected(Int)

    /// What the member reads.
    public var sentence: String {
        switch self {
        case .signedOut: TransportError.signedOut.sentence(assistant: Assistant.marcel.name)
        case .outOfReach: ConnectionsError.outOfReach.sentence
        case .said(let sentence): sentence
        case .unexpected(let status): TransportError.refused(status).sentence(assistant: Assistant.marcel.name)
        }
    }
}

/// The member's devices, and letting a new one in (docs/contract.md, "Devices" and "Signing in", steps 3 and 4).
public protocol DevicesClient: Sendable {
    func devices() async throws -> [SignedInDevice]
    /// Signs one of the member's devices out: its sign-in stops.
    func signOut(_ id: String) async throws
    /// The device that shows this code, for the member to recognise before they say yes.
    func waiting(with code: UserCode) async throws -> WaitingDevice
    func answer(_ code: UserCode, letIn: Bool) async throws
}

/// The real client: `GET /devices`, `DELETE /devices/{id}`, `GET` and `POST /sign-in-requests/{code}`.
public struct BackendDevices: DevicesClient {
    public let address: URL
    private let tokens: any TokenSource
    let session: URLSession

    static let wait: TimeInterval = 15

    public init(address: URL, tokens: any TokenSource, session: URLSession = URLSession(configuration: .ephemeral)) {
        self.address = address
        self.tokens = tokens
        self.session = session
    }

    public func devices() async throws -> [SignedInDevice] {
        let (data, status) = try await send("GET", to: "devices")
        guard status == 200 else { throw Self.error(status, data) }
        struct Listed: Decodable {
            struct Device: Decodable {
                var id: String
                var name: String
                var kind: String
                var seen_at: String?
                var this_one: Bool?
                var on: Bool?
                var offers: [String]?
            }
            var devices: [Device]
        }
        guard let listed = try? JSONDecoder().decode(Listed.self, from: data) else {
            throw DevicesError.unexpected(status)
        }
        return listed.devices.map {
            SignedInDevice(id: $0.id, name: $0.name, kind: $0.kind, seenAt: ServerTime.date($0.seen_at),
                           thisOne: $0.this_one ?? false, on: $0.on ?? false, offers: $0.offers ?? [])
        }
    }

    public func signOut(_ id: String) async throws {
        let (data, status) = try await send("DELETE", to: "devices/\(id)")
        guard status == 204 else { throw Self.error(status, data) }
    }

    public func waiting(with code: UserCode) async throws -> WaitingDevice {
        let (data, status) = try await send("GET", to: "sign-in-requests/\(code.text)")
        guard status == 200 else { throw Self.error(status, data) }
        struct Asked: Decodable {
            struct Device: Decodable {
                var name: String
                var kind: String
            }
            var device: Device
            var asked_at: String?
        }
        guard let asked = try? JSONDecoder().decode(Asked.self, from: data) else {
            throw DevicesError.unexpected(status)
        }
        return WaitingDevice(name: asked.device.name, kind: asked.device.kind, askedAt: ServerTime.date(asked.asked_at))
    }

    public func answer(_ code: UserCode, letIn: Bool) async throws {
        let body = try JSONEncoder().encode(["approve": letIn])
        let (data, status) = try await send("POST", to: "sign-in-requests/\(code.text)", body: body)
        guard status == 204 else { throw Self.error(status, data) }
    }

    /// 401: signed out. 404 and 429: the server's own sentence. Anything else: its number.
    static func error(_ status: Int, _ data: Data) -> DevicesError {
        struct Refusal: Decodable { var detail: String }
        switch status {
        case 401: return .signedOut
        case 404, 429:
            guard let refusal = try? JSONDecoder().decode(Refusal.self, from: data), !refusal.detail.isEmpty else {
                return .unexpected(status)
            }
            return .said(refusal.detail)
        default: return .unexpected(status)
        }
    }

    private func send(_ method: String, to path: String, body: Data? = nil) async throws -> (Data, Int) {
        let token: String?
        do { token = try tokens.appToken() } catch { throw DevicesError.outOfReach }
        guard let token else { throw DevicesError.signedOut }
        var request = URLRequest(url: address.appending(path: path), timeoutInterval: Self.wait)
        request.sayLanguage()
        request.httpMethod = method
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        if let body {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = body
        }
        let (data, response): (Data, URLResponse)
        do {
            (data, response) = try await session.data(for: request)
        } catch let error as URLError where error.code != .cancelled {
            throw DevicesError.outOfReach
        }
        if HomeServer.outOfReach(response) { throw DevicesError.outOfReach }
        return (data, (response as? HTTPURLResponse)?.statusCode ?? 0)
    }
}

extension Pairing {
    /// The member's devices on a paired backend, asked with this device's sign-in.
    public func devices(for backend: PairedBackend, session: URLSession = URLSession(configuration: .ephemeral))
        -> BackendDevices {
        BackendDevices(address: backend.address, tokens: tokens(for: backend), session: session)
    }
}

/// No devices to ask about: where no server is, as in a preview or the demo.
public struct NoDevices: DevicesClient {
    public init() {}

    public func devices() async throws -> [SignedInDevice] { [] }
    public func signOut(_ id: String) async throws {}
    public func waiting(with code: UserCode) async throws -> WaitingDevice { throw DevicesError.outOfReach }
    public func answer(_ code: UserCode, letIn: Bool) async throws {}
}
