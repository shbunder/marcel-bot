import Foundation

/// A drawing of an avatar that the AI made from a member's words (docs/contract.md, "Avatars").
public struct AvatarDrawing: Equatable, Sendable, Codable {
    public var id: String
    /// The member's own words.
    public var words: String
    /// Which try this is, from 1. A drawing can be made again twice.
    public var attempt: Int
    /// The recipe as JSON text, as AvatarKit's reader takes it. Its `name` is `own-` and the drawing's id.
    public var recipe: String

    public init(id: String, words: String, attempt: Int, recipe: String) {
        self.id = id
        self.words = words
        self.attempt = attempt
        self.recipe = recipe
    }

    /// How often a drawing can be made in all: once, and again twice.
    public static let tries = 3

    /// A `request` for one drawing: 32 small letters and digits that no other has. Kept until the answer is there,
    /// so that asking again after the app was closed gives the same drawing and nothing is paid twice.
    public static func newRequest() -> String {
        UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
    }
}

/// Why a drawing was not made or not given.
public enum AvatarDrawingsError: Error, Equatable, Sendable {
    case signedOut
    case outOfReach
    /// The server's own sentence for the member: the daily limit, an AI that cannot be reached, three at one time.
    case said(String)
    /// The third try cannot be made again.
    case noMoreTries
    /// The same `request` was sent before with other words: the app made a mistake, not the member.
    case otherWords
    /// Another member's drawing, an unknown one, or one older than a day.
    case gone
    case unexpected(Int)

    /// What a screen says when a drawing could not be made. The server's own sentence as it comes.
    public var sentence: String {
        switch self {
        case .signedOut: TransportError.signedOut.sentence(assistant: Assistant.marcel.name)
        case .outOfReach: ConnectionsError.outOfReach.sentence
        case .said(let sentence): sentence
        case .noMoreTries, .otherWords: Self.refused(409)
        case .gone: Self.refused(404)
        case .unexpected(let status): Self.refused(status)
        }
    }

    private static func refused(_ status: Int) -> String {
        TransportError.refused(status).sentence(assistant: Assistant.marcel.name)
    }
}

/// The drawings of avatars on the server.
public protocol AvatarDrawingsClient: Sendable {
    /// Asks for a drawing from these words. `request` is the app's own word for this one drawing: sent again, the
    /// server gives the same drawing. `from`: the recipe of an avatar of the member's own, to change that one.
    func draw(_ words: String, request: String, from: String?) async throws -> AvatarDrawing
    /// Has the whole drawing made again: the try the faults are about, each rule it breaks and where, and a picture
    /// of it as a PNG.
    func again(_ id: String, attempt: Int, faults: [String], picture: Data?) async throws -> AvatarDrawing
    /// The drawing as it stands, for an app that was closed meanwhile.
    func drawing(_ id: String) async throws -> AvatarDrawing
}

/// The real client: `POST /avatar-drawings`, `POST /avatar-drawings/{id}/again`, `GET /avatar-drawings/{id}`.
public struct BackendAvatarDrawings: AvatarDrawingsClient {
    public let address: URL
    private let tokens: any TokenSource
    let session: URLSession

    /// One try may take 180 seconds on the server; the app waits a little longer than that.
    static let wait: TimeInterval = 200

    public init(address: URL, tokens: any TokenSource, session: URLSession = URLSession(configuration: .ephemeral)) {
        self.address = address
        self.tokens = tokens
        self.session = session
    }

    public func draw(_ words: String, request: String, from: String?) async throws -> AvatarDrawing {
        var body: [String: Any] = ["request": request, "words": words]
        if let from, let recipe = try? JSONSerialization.jsonObject(with: Data(from.utf8)) { body["from"] = recipe }
        let (data, status) = try await send("POST", to: "avatar-drawings", body: body)
        // 409 here: the same request with other words.
        if status == 409 { throw AvatarDrawingsError.otherWords }
        return try Self.read(data, status)
    }

    public func again(_ id: String, attempt: Int, faults: [String], picture: Data?) async throws -> AvatarDrawing {
        let body: [String: Any] = ["try": attempt, "faults": faults,
                                   "picture": picture.map { $0.base64EncodedString() as Any } ?? NSNull()]
        let (data, status) = try await send("POST", to: "avatar-drawings/\(id)/again", body: body)
        // 409 here: the third try cannot be made again.
        if status == 409 { throw AvatarDrawingsError.noMoreTries }
        return try Self.read(data, status)
    }

    public func drawing(_ id: String) async throws -> AvatarDrawing {
        let (data, status) = try await send("GET", to: "avatar-drawings/\(id)")
        return try Self.read(data, status)
    }

    /// The drawing from the server's answer; its recipe as text with its keys in order, so that the same recipe is
    /// the same text.
    static func read(_ data: Data, _ status: Int) throws -> AvatarDrawing {
        guard status == 200 || status == 201 else { throw error(status, data) }
        guard let read = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let id = read["id"] as? String, let recipe = read["recipe"] as? [String: Any],
              let written = try? JSONSerialization.data(withJSONObject: recipe, options: [.sortedKeys])
        else { throw AvatarDrawingsError.unexpected(status) }
        return AvatarDrawing(id: id, words: read["words"] as? String ?? "", attempt: read["try"] as? Int ?? 1,
                             recipe: String(decoding: written, as: UTF8.self))
    }

    /// 401: signed out. 404: gone. Another refusal with the server's own sentence, the daily limit and an AI that
    /// cannot be reached among them: that sentence. Anything else: its number.
    static func error(_ status: Int, _ data: Data) -> AvatarDrawingsError {
        if status == 401 { return .signedOut }
        if status == 404 { return .gone }
        let said = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
        if (400..<600).contains(status), let detail = said?["detail"] as? String, !detail.isEmpty { return .said(detail) }
        return .unexpected(status)
    }

    private func send(_ method: String, to path: String, body: [String: Any]? = nil) async throws -> (Data, Int) {
        let token: String?
        do { token = try tokens.appToken() } catch { throw AvatarDrawingsError.outOfReach }
        guard let token else { throw AvatarDrawingsError.signedOut }
        var request = URLRequest(url: address.appending(path: path), timeoutInterval: Self.wait)
        request.sayLanguage()
        request.httpMethod = method
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        if let body {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try? JSONSerialization.data(withJSONObject: body)
        }
        let (data, response): (Data, URLResponse)
        do {
            (data, response) = try await session.data(for: request)
        } catch let error as URLError where error.code != .cancelled {
            throw AvatarDrawingsError.outOfReach
        }
        if HomeServer.outOfReach(response) { throw AvatarDrawingsError.outOfReach }
        return (data, (response as? HTTPURLResponse)?.statusCode ?? 0)
    }
}

extension Pairing {
    /// The drawings of avatars on a paired backend, asked with this device's sign-in.
    public func avatarDrawings(for backend: PairedBackend, session: URLSession = URLSession(configuration: .ephemeral))
        -> BackendAvatarDrawings {
        BackendAvatarDrawings(address: backend.address, tokens: tokens(for: backend), session: session)
    }
}
