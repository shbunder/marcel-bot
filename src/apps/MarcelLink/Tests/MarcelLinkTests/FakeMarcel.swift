import Foundation
import Network

/// Marcel's server as a device meets it over the link: it takes one WebSocket after the other on a port of this
/// computer, and the test says what it sends. Nothing of MCP is in it: the test writes the messages itself, as the
/// server's own MCP client would.
final class FakeMarcel: @unchecked Sendable {
    private let listener: NWListener
    private let queue = DispatchQueue(label: "fake-marcel")
    private let lock = NSLock()
    private var links: [Link] = []
    private var waiters: [(Int, CheckedContinuation<Link, Never>)] = []
    private let seen: HeadersSeen

    /// One WebSocket a device opened.
    final class Link: @unchecked Sendable {
        let connection: NWConnection
        private let lock = NSLock()
        private var texts: [String] = []
        private var waiting: [CheckedContinuation<String, Never>] = []
        private var closed = false

        init(_ connection: NWConnection) { self.connection = connection }

        func listen() {
            connection.receiveMessage { [weak self] data, context, _, error in
                guard let self else { return }
                let metadata = context?.protocolMetadata(definition: NWProtocolWebSocket.definition)
                    as? NWProtocolWebSocket.Metadata
                if error != nil || metadata?.opcode == .close {
                    self.lock.withLock { self.closed = true }
                    return
                }
                if metadata?.opcode == .text, let data {
                    let text = String(decoding: data, as: UTF8.self)
                    let waiter = self.lock.withLock { () -> CheckedContinuation<String, Never>? in
                        if self.waiting.isEmpty {
                            self.texts.append(text)
                            return nil
                        }
                        return self.waiting.removeFirst()
                    }
                    waiter?.resume(returning: text)
                }
                self.listen()
            }
        }

        /// Sends one text frame: one JSON-RPC message.
        func say(_ text: String) {
            let metadata = NWProtocolWebSocket.Metadata(opcode: .text)
            let context = NWConnection.ContentContext(identifier: "text", metadata: [metadata])
            connection.send(content: Data(text.utf8), contentContext: context, isComplete: true,
                            completion: .contentProcessed { _ in })
        }

        /// The next message the device sent.
        func hear() async -> String {
            await withCheckedContinuation { continuation in
                let ready = lock.withLock { () -> String? in
                    if texts.isEmpty {
                        waiting.append(continuation)
                        return nil
                    }
                    return texts.removeFirst()
                }
                if let ready { continuation.resume(returning: ready) }
            }
        }

        /// The device's messages that came within `seconds`, without waiting for more.
        func heard(within seconds: Double) async -> [String] {
            try? await Task.sleep(for: .seconds(seconds))
            return lock.withLock {
                let all = texts
                texts = []
                return all
            }
        }

        /// The message that answers request `id`, skipping what else the device says meanwhile.
        func answer(to id: Int) async -> [String: Any] {
            while true {
                let text = await hear()
                guard let message = try? JSONSerialization.jsonObject(with: Data(text.utf8)) as? [String: Any]
                else { continue }
                if message["id"] as? Int == id { return message }
            }
        }

        /// The same message as it came over the link, to measure it.
        func text(answering id: Int) async -> String {
            while true {
                let text = await hear()
                guard let message = try? JSONSerialization.jsonObject(with: Data(text.utf8)) as? [String: Any]
                else { continue }
                if message["id"] as? Int == id { return text }
            }
        }

        /// A WebSocket ping frame; true when the pong came back.
        func ping() async -> Bool {
            await withCheckedContinuation { continuation in
                let metadata = NWProtocolWebSocket.Metadata(opcode: .ping)
                metadata.setPongHandler(DispatchQueue.global()) { error in continuation.resume(returning: error == nil) }
                let context = NWConnection.ContentContext(identifier: "ping", metadata: [metadata])
                connection.send(content: Data(), contentContext: context, isComplete: true,
                                completion: .contentProcessed { _ in })
            }
        }

        /// Closes the WebSocket with a code, as the server does: 4401 signed out, 4409 taken over.
        func close(_ code: Int) {
            let metadata = NWProtocolWebSocket.Metadata(opcode: .close)
            metadata.closeCode = code >= 4000 ? .privateCode(UInt16(code))
                : .protocolCode(NWProtocolWebSocket.CloseCode.Defined(rawValue: UInt16(code)) ?? .goingAway)
            let context = NWConnection.ContentContext(identifier: "close", metadata: [metadata])
            connection.send(content: nil, contentContext: context, isComplete: true,
                            completion: .contentProcessed { [connection] _ in connection.cancel() })
        }

        /// Drops the connection without a word, as a network that goes away.
        func drop() { connection.forceCancel() }

        var isClosed: Bool { lock.withLock { closed } }
    }

    init() throws {
        let parameters = NWParameters.tcp
        let options = NWProtocolWebSocket.Options()
        options.autoReplyPing = true
        options.maximumMessageSize = 4 * 1024 * 1024
        // Before the options go into the listener: it takes them as they are then.
        let headersSeen = HeadersSeen()
        options.setClientRequestHandler(queue) { _, headers in
            headersSeen.add(headers)
            return NWProtocolWebSocket.Response(status: .accept, subprotocol: nil)
        }
        seen = headersSeen
        parameters.defaultProtocolStack.applicationProtocols.insert(options, at: 0)
        listener = try NWListener(using: parameters, on: .any)
        listener.newConnectionHandler = { [weak self] connection in
            guard let self else { return }
            let link = Link(connection)
            connection.start(queue: self.queue)
            link.listen()
            let waiter = self.lock.withLock { () -> CheckedContinuation<Link, Never>? in
                self.links.append(link)
                guard let at = self.waiters.firstIndex(where: { $0.0 == self.links.count }) else { return nil }
                return self.waiters.remove(at: at).1
            }
            waiter?.resume(returning: link)
        }
    }

    /// Starts listening; gives the address a device is told.
    func start() async throws -> URL {
        let ready = AsyncStream<Void>.makeStream()
        listener.stateUpdateHandler = { state in if case .ready = state { ready.continuation.yield() } }
        listener.start(queue: queue)
        for await _ in ready.stream { break }
        return URL(string: "http://127.0.0.1:\(listener.port!.rawValue)")!
    }

    func stop() {
        listener.cancel()
        lock.withLock { links }.forEach { $0.connection.cancel() }
    }

    /// The `number`th WebSocket a device opened, counted from 1; waits for it.
    func link(_ number: Int = 1) async -> Link {
        await withCheckedContinuation { continuation in
            let ready = lock.withLock { () -> Link? in
                if links.count >= number { return links[number - 1] }
                waiters.append((number, continuation))
                return nil
            }
            if let ready { continuation.resume(returning: ready) }
        }
    }

    var linksOpened: Int { lock.withLock { links.count } }

    /// The `Authorization` header each WebSocket was asked for with.
    var authorizations: [String] {
        seen.all.map { headers in headers.first { $0.name.lowercased() == "authorization" }?.value ?? "" }
    }
}

/// The headers each WebSocket was asked for with.
final class HeadersSeen: @unchecked Sendable {
    private let lock = NSLock()
    private var asked: [[(name: String, value: String)]] = []

    func add(_ headers: [(name: String, value: String)]) { lock.withLock { asked.append(headers) } }
    var all: [[(name: String, value: String)]] { lock.withLock { asked } }
}

/// A server that answers the request for a WebSocket with a plain refusal, as Marcel's does for a sign-in it does
/// not know: `401`.
final class Refusing: @unchecked Sendable {
    private let listener: NWListener
    private let queue = DispatchQueue(label: "refusing")
    private let lock = NSLock()
    private var count = 0

    init(status: Int) throws {
        listener = try NWListener(using: .tcp, on: .any)
        listener.newConnectionHandler = { [weak self] connection in
            guard let self else { return }
            self.lock.withLock { self.count += 1 }
            connection.start(queue: self.queue)
            connection.receive(minimumIncompleteLength: 1, maximumLength: 8192) { _, _, _, _ in
                let answer = "HTTP/1.1 \(status) Refused\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                connection.send(content: Data(answer.utf8), completion: .contentProcessed { _ in connection.cancel() })
            }
        }
    }

    func start() async -> URL {
        let ready = AsyncStream<Void>.makeStream()
        listener.stateUpdateHandler = { state in if case .ready = state { ready.continuation.yield() } }
        listener.start(queue: queue)
        for await _ in ready.stream { break }
        return URL(string: "http://127.0.0.1:\(listener.port!.rawValue)")!
    }

    func stop() { listener.cancel() }
    var asked: Int { lock.withLock { count } }
}
