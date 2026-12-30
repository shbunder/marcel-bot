import Foundation

/// The code a new device was given to show, and what it asks its answer with (docs/contract.md, "Signing in": OAuth's
/// device flow, RFC 8628).
public struct SignInCode: Equatable, Sendable {
    /// Secret: only this device has it, and it trades it for the sign-in once a member said yes.
    public var deviceCode: String
    /// What the member reads and types on a device that is signed in already: `WDJB-MJHT`.
    public var userCode: String
    /// The same code as an address, to show as a picture to scan.
    public var link: String
    /// How long the code can be used, in seconds.
    public var lasts: TimeInterval
    /// How long to leave between two questions, in seconds.
    public var interval: TimeInterval

    public init(deviceCode: String, userCode: String, link: String, lasts: TimeInterval = 600,
                interval: TimeInterval = 3) {
        self.deviceCode = deviceCode
        self.userCode = userCode
        self.link = link
        self.lasts = lasts
        self.interval = interval
    }
}

/// What the server says when the new device asks whether it was let in yet.
public enum SignInWait: Equatable, Sendable {
    /// Nobody answered yet.
    case pending
    /// Asked too soon: leave more time between two questions.
    case slowDown
    case signedIn(PairingAnswer)
}

public enum SignInError: Error, LocalizedError, Equatable {
    case unreachable
    /// A member said no, or the device that said yes was signed out since.
    case notLetIn
    /// Nobody answered while the code could be used.
    case tooLate
    /// As many devices wait for an answer as the server allows.
    case busy
    case refused(Int)

    public var errorDescription: String? {
        switch self {
        case .unreachable:
            String(localized: "The server could not be reached. Check the address and that this device is online.",
                   bundle: .module)
        case .notLetIn: String(localized: "This device was not let in.", bundle: .module)
        case .tooLate: String(localized: "Nobody answered in time. Ask for a new code.", bundle: .module)
        case .busy:
            String(localized: "The server has too many devices waiting just now. Try again in a few minutes.",
                   bundle: .module)
        // The status as plain digits: a number would be written "1.234" in Dutch.
        case .refused(let status):
            String(localized: "The server could not sign this device in (error \(String(status))). Try again later.",
                   bundle: .module)
        }
    }
}

/// What a new device asks the server, before it has a sign-in.
public protocol SignInService: Sendable {
    func ask(at server: URL, device: ThisDevice) async throws -> SignInCode
    func collect(_ code: SignInCode, at server: URL) async throws -> SignInWait
}

/// The real one: `POST /device_authorization` and `POST /token`, both forms, both without a token.
public struct BackendSignInService: SignInService {
    let session: URLSession

    static let client = "marcel-app"
    static let grant = "urn:ietf:params:oauth:grant-type:device_code"

    public init(session: URLSession = URLSession(configuration: .ephemeral)) {
        self.session = session
    }

    public func ask(at server: URL, device: ThisDevice) async throws -> SignInCode {
        let (data, status) = try await post("device_authorization", at: server, [
            "client_id": Self.client, "device_name": device.name, "device_kind": device.kind.rawValue,
        ])
        guard status == 200 else {
            throw Self.refusal(data) == "slow_down" ? SignInError.busy : SignInError.refused(status)
        }
        struct Given: Decodable {
            var device_code: String
            var user_code: String
            var verification_uri_complete: String
            var expires_in: Double?
            var interval: Double?
        }
        guard let given = try? JSONDecoder().decode(Given.self, from: data), !given.device_code.isEmpty,
              !given.user_code.isEmpty else { throw SignInError.refused(status) }
        return SignInCode(deviceCode: given.device_code, userCode: given.user_code,
                          link: given.verification_uri_complete, lasts: given.expires_in ?? 600,
                          interval: max(1, given.interval ?? 3))
    }

    public func collect(_ code: SignInCode, at server: URL) async throws -> SignInWait {
        let (data, status) = try await post("token", at: server, [
            "client_id": Self.client, "device_code": code.deviceCode, "grant_type": Self.grant,
        ])
        if status == 200 {
            struct LetIn: Decodable {
                struct Member: Decodable { var id: String }
                struct Device: Decodable { var id: String }
                var access_token: String
                var member: Member?
                var device: Device?
            }
            guard let letIn = try? JSONDecoder().decode(LetIn.self, from: data), !letIn.access_token.isEmpty else {
                throw SignInError.refused(status)
            }
            return .signedIn(PairingAnswer(token: letIn.access_token, assistant: Assistant.read(from: data),
                                           member: letIn.member?.id, device: letIn.device?.id))
        }
        switch Self.refusal(data) {
        case "authorization_pending": return .pending
        case "slow_down": return .slowDown
        case "access_denied": throw SignInError.notLetIn
        case "expired_token": throw SignInError.tooLate
        default: throw SignInError.refused(status)
        }
    }

    /// Why not, in OAuth's word: `{"error": "authorization_pending"}`.
    private static func refusal(_ data: Data) -> String? {
        struct Refused: Decodable { var error: String }
        return (try? JSONDecoder().decode(Refused.self, from: data))?.error
    }

    private func post(_ path: String, at server: URL, _ fields: [String: String]) async throws -> (Data, Int) {
        var request = URLRequest(url: server.appending(path: path), timeoutInterval: 15)
        request.sayLanguage()
        request.httpMethod = "POST"
        request.setValue("application/x-www-form-urlencoded", forHTTPHeaderField: "Content-Type")
        var form = URLComponents()
        form.queryItems = fields.sorted { $0.key < $1.key }.map { URLQueryItem(name: $0.key, value: $0.value) }
        // In a form a plus stands for a space, and URLComponents leaves a plus as it is.
        request.httpBody = Data((form.percentEncodedQuery ?? "").replacingOccurrences(of: "+", with: "%2B").utf8)
        let (data, response): (Data, URLResponse)
        do {
            (data, response) = try await session.data(for: request)
        } catch let error as URLError where error.code != .cancelled {
            throw SignInError.unreachable
        } catch is URLError {
            // Stopped by the member while it was on its way: said as every other stop, never as an error to show.
            throw CancellationError()
        }
        if HomeServer.outOfReach(response) { throw SignInError.unreachable }
        return (data, (response as? HTTPURLResponse)?.statusCode ?? 0)
    }
}

/// A new device signing in: it asks for a code, shows it, and asks again and again until a member said yes on a
/// device of theirs that is signed in already.
public struct NewDeviceSignIn: Sendable {
    private let service: any SignInService
    private let pairing: Pairing
    private let pause: @Sendable (Duration) async throws -> Void
    private let clock: @Sendable () -> Date

    /// RFC 8628, 3.5: after `slow_down`, five seconds more between two questions, from then on.
    static let slower: TimeInterval = 5

    public init(service: any SignInService, pairing: Pairing,
                pause: @escaping @Sendable (Duration) async throws -> Void = { try await Task.sleep(for: $0) },
                clock: @escaping @Sendable () -> Date = Date.init) {
        self.service = service
        self.pairing = pairing
        self.pause = pause
        self.clock = clock
    }

    /// Asks the server at `address` for a code to show. Throws `ServerAddressError` for an address that is none.
    public func ask(at address: String) async throws -> (SignInCode, URL) {
        let server = try ServerAddress(address).url
        return (try await service.ask(at: server, device: pairing.device), server)
    }

    /// Waits for the yes, then keeps the sign-in as a pairing does. Ends with `SignInError.notLetIn` after a no, and
    /// with `.tooLate` once the code is too old, also when the server never says so. While the server is out of reach
    /// it keeps asking: the member may be walking to the other device.
    ///
    /// Stopping (the task is cancelled) takes hold between two questions, never in the middle of one. The server gives
    /// the sign-in once: a question cut off half-way could lose it, and leave a device signed in that nobody can
    /// use. So a question that is on its way is heard out, and a yes it brings is kept: the member gave it.
    public func wait(for code: SignInCode, at server: URL) async throws -> PairedBackend {
        let until = clock().addingTimeInterval(code.lasts)
        var interval = code.interval
        while true {
            try await pause(.seconds(interval))
            try Task.checkCancellation()
            guard clock() < until else { throw SignInError.tooLate }
            let service = service
            // A task of its own: it does not stop when this one is told to.
            let heard = await Task { try await service.collect(code, at: server) }.result
            let answer: SignInWait
            switch heard {
            case .success(let said): answer = said
            case .failure(SignInError.unreachable): continue
            case .failure(let error): throw error
            }
            switch answer {
            case .pending: continue
            case .slowDown: interval += Self.slower
            case .signedIn(let letIn): return try pairing.keep(letIn, at: server)
            }
        }
    }
}
