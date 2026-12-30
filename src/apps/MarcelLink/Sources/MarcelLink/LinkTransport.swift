import Foundation
import Logging
import MCP

/// Why a link ended, as far as the device can tell.
public struct LinkEnded: Equatable, Sendable {
    /// The code the server closed the WebSocket with; nil when it never opened or just broke.
    public var closeCode: Int?
    /// The answer to the request that asks for the WebSocket, when it was refused: 401 for a sign-in the server does
    /// not know.
    public var status: Int?

    public init(closeCode: Int? = nil, status: Int? = nil) {
        self.closeCode = closeCode
        self.status = status
    }
}

/// The link as the MCP library sees it (docs/contract.md, "The link"): one WebSocket that the device opened, with the
/// device's sign-in in the `Authorization` header. Each text frame is one JSON-RPC message of MCP. It serves one
/// connection; a link that is opened again is a new one.
///
/// The server's ping frames are answered by the system's WebSocket itself; nothing here has to.
public actor LinkTransport: Transport {
    /// Where the SDK writes. Only what went wrong: at every link it also warns that the tools are listed by this
    /// package itself (`DeviceTools`), which is meant.
    public nonisolated let logger: Logger = {
        var logger = Logger(label: "marcel.link") // not shown: a name in a log
        logger.logLevel = .error
        return logger
    }()
    private let task: URLSessionWebSocketTask
    private let incoming: AsyncThrowingStream<Data, any Swift.Error>
    private let incomingContinuation: AsyncThrowingStream<Data, any Swift.Error>.Continuation
    private var state = State.idle
    private var reading: Task<Void, Never>?
    /// The first message of the server came: the link is open.
    private let opened: @Sendable () -> Void

    private enum State { case idle, connected, closed }

    /// The largest message the device takes: the server's own guard is 2 MB.
    static let largestMessage = 2 * 1024 * 1024

    public init(address: URL, token: String, session: URLSession, opened: @escaping @Sendable () -> Void = {}) {
        var request = URLRequest(url: address)
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        task = session.webSocketTask(with: request)
        task.maximumMessageSize = Self.largestMessage
        self.opened = opened
        (incoming, incomingContinuation) = AsyncThrowingStream.makeStream()
    }

    public func connect() async throws {
        switch state {
        case .idle: state = .connected
        case .connected: throw MCPError.alreadyConnected
        case .closed: throw MCPError.connectionClosed
        }
        task.resume()
        let task = task, continuation = incomingContinuation, opened = opened
        reading = Task {
            var first = true
            do {
                while true {
                    let message = try await task.receive()
                    if first {
                        first = false
                        opened()
                    }
                    switch message {
                    case .string(let text): continuation.yield(Data(text.utf8))
                    case .data(let data): continuation.yield(data)
                    @unknown default: break
                    }
                }
            } catch {
                // Closed by the server, broken, or refused: the stream ends, and `ended` says how.
                continuation.finish()
            }
        }
    }

    public func disconnect() async {
        guard state != .closed else { return }
        state = .closed
        task.cancel(with: .goingAway, reason: nil)
        reading?.cancel()
        incomingContinuation.finish()
    }

    public func send(_ data: Data, options: TransportSendOptions) async throws {
        switch state {
        case .idle: throw MCPError.notConnected
        case .connected: try await task.send(.string(String(decoding: data, as: UTF8.self)))
        case .closed: throw MCPError.connectionClosed
        }
    }

    public func receive() -> AsyncThrowingStream<Data, any Swift.Error> { incoming }

    /// How the link ended, once its stream has ended.
    public var ended: LinkEnded {
        let code = task.closeCode.rawValue
        let status = (task.response as? HTTPURLResponse)?.statusCode
        // 101 is the answer that opens a WebSocket: no refusal.
        return LinkEnded(closeCode: code == 0 ? nil : code, status: status == 101 ? nil : status)
    }
}
