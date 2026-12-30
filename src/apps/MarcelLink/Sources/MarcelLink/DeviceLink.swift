import Foundation
import MCP

/// What the device does after a link ended (docs/contract.md, "The link").
public enum LinkAfter: Equatable, Sendable {
    /// The server no longer knows this device's sign-in (401, or closed with 4401): the app asks the member to sign
    /// in, and does not try again.
    case signedOut
    /// A newer link of this same device took over (4409): this one is not opened again.
    case takenOver
    /// Anything else, a server that restarted or a network that dropped: open it again, after a wait.
    case openAgain
}

public enum LinkRules {
    public static let signedOut = 4401
    public static let takenOver = 4409

    public static func after(_ ended: LinkEnded) -> LinkAfter {
        if ended.status == 401 || ended.closeCode == signedOut { return .signedOut }
        if ended.closeCode == takenOver { return .takenOver }
        return .openAgain
    }

    /// How long to wait before opening again: 1, 2, 4 and at most 30 seconds, by how many links in a row did not
    /// come to be open.
    public static func wait(afterFailures failures: Int) -> Duration {
        .seconds(min(30, 1 << min(max(0, failures), 5)))
    }

    /// Where the link is, for a server at `server`: the same address as a WebSocket, at `/devices/link`.
    public static func address(for server: URL) -> URL? {
        guard var parts = URLComponents(url: server.appending(path: "devices/link"), resolvingAgainstBaseURL: false)
        else { return nil }
        switch parts.scheme?.lowercased() {
        case "https": parts.scheme = "wss"
        case "http": parts.scheme = "ws"
        default: return nil
        }
        return parts.url
    }
}

/// Keeps the link to the member's server open for as long as the app runs and the device is signed in: opens it,
/// answers over it as an MCP server, and opens it again when it is lost.
public actor DeviceLink {
    public enum State: Equatable, Sendable {
        /// Not open: never opened yet, or waiting to open again.
        case off
        /// Open: the server can ask this device.
        case on
        /// The server no longer knows this device. Nothing is tried any more.
        case signedOut
        /// A newer link of this device took over. Nothing is tried any more.
        case takenOver
    }

    public private(set) var state = State.off

    private let server: URL
    private let token: @Sendable () -> String?
    private let makeServer: @Sendable () async -> Server
    private let session: URLSession
    private let pause: @Sendable (Duration) async throws -> Void
    private let changed: @Sendable (State) -> Void
    /// The MCP server of the link that is open now, to tell it what changed.
    private var speaking: Server?
    /// Which link this is, counted from the first: what an earlier link still reports changes nothing.
    private var number = 0

    /// `makeServer` gives a new MCP server for each link, with the device's tools. `changed` hears every new state.
    public init(server: URL, token: @escaping @Sendable () -> String?,
                makeServer: @escaping @Sendable () async -> Server,
                session: URLSession = URLSession(configuration: .ephemeral),
                pause: @escaping @Sendable (Duration) async throws -> Void = { try await Task.sleep(for: $0) },
                changed: @escaping @Sendable (State) -> Void = { _ in }) {
        self.server = server
        self.token = token
        self.makeServer = makeServer
        self.session = session
        self.pause = pause
        self.changed = changed
    }

    /// Opens the link and keeps it open. Comes back when the server says the device is signed out, when a newer link
    /// took over, or when the task is cancelled (the app closes the link itself, as when the member signs out).
    public func keepOpen() async {
        guard let address = LinkRules.address(for: server) else { return }
        var failures = 0
        while !Task.isCancelled {
            // No sign-in to be read just now. Only the server says a device is signed out (401, 4401): this is tried
            // again, and the app closes the link itself when the member signs out.
            guard let token = token() else {
                become(.off)
                failures += 1
                do { try await pause(LinkRules.wait(afterFailures: failures)) } catch { return }
                continue
            }
            let wasOpen = Opened()
            let transport = LinkTransport(address: address, token: token, session: session) { wasOpen.mark() }
            let speaking = await makeServer()
            self.speaking = speaking
            number += 1
            let mine = number
            do {
                try await speaking.start(transport: transport)
                // The server speaks first (`initialize`): from its first message on the link is open.
                let watching = Task { [weak self] in
                    while !wasOpen.isMarked, !Task.isCancelled { try? await Task.sleep(for: .milliseconds(20)) }
                    if wasOpen.isMarked { await self?.opened(mine) }
                }
                await withTaskCancellationHandler {
                    try? await speaking.waitUntilFinished()
                } onCancel: {
                    Task { await speaking.stop() }
                }
                watching.cancel()
            } catch {
                // It could not even begin: as a link that was lost.
            }
            let ended = await transport.ended
            // From here on this link is over: a late word that it opened is not taken.
            number += 1
            await speaking.stop()
            self.speaking = nil
            if Task.isCancelled { return become(.off) }
            switch LinkRules.after(ended) {
            case .signedOut: return become(.signedOut)
            case .takenOver: return become(.takenOver)
            case .openAgain:
                become(.off)
                failures = wasOpen.isMarked ? 0 : failures + 1
                do { try await pause(LinkRules.wait(afterFailures: failures)) } catch { return }
            }
        }
        become(.off)
    }

    /// The lent folders changed: says so over the link that is open (MCP's `notifications/tools/list_changed`).
    public func toolsChanged() async {
        try? await speaking?.notify(ToolListChangedNotification.message())
    }

    /// Link `number` heard the server's first message.
    private func opened(_ link: Int) {
        guard link == number else { return }
        become(.on)
    }

    private func become(_ new: State) {
        guard state != new else { return }
        state = new
        changed(new)
    }
}

/// Whether the server's first message came on a link.
final class Opened: @unchecked Sendable {
    private let lock = NSLock()
    private var marked = false

    func mark() { lock.withLock { marked = true } }
    var isMarked: Bool { lock.withLock { marked } }
}
