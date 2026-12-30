import Foundation
import LentFolders
import Observation

/// What this device lends over the link.
public enum Lending: Sendable {
    /// A Mac: the folders its member lent, read only.
    case folders(FolderReader)
    /// An iPhone: where it is. `isOn` says whether the member has that turned on; `place` gives it, or why not.
    case place(isOn: @Sendable () -> Bool, place: @Sendable () async throws -> Place)
}

/// The link as an app holds it: opened when the device is signed in, closed when it is not, and what it is now for a
/// screen to show. The apps need nothing else of this package, and nothing of MCP.
@MainActor
@Observable
public final class LinkKeeper {
    /// `.on` while the member's Marcel can ask this device.
    public private(set) var state = DeviceLink.State.off

    @ObservationIgnored private var link: DeviceLink?
    @ObservationIgnored private var keeping: Task<Void, Never>?
    /// Which link this is: what an earlier one still reports changes nothing.
    @ObservationIgnored private var number = 0

    public init() {}

    /// Opens the link to `server` and keeps it open until `close()`, or until the server no longer knows this device.
    /// A link that was open already is closed first.
    public func open(server: URL, token: @escaping @Sendable () -> String?, lending: Lending,
                     session: URLSession = URLSession(configuration: .ephemeral)) {
        close()
        number += 1
        let mine = number
        let link = DeviceLink(server: server, token: token, makeServer: {
            switch lending {
            case .folders(let reader): await DeviceTools.mac(reader)
            case .place(let isOn, let place): await DeviceTools.iphone(isOn: isOn, place: place)
            }
        }, session: session, changed: { [weak self] state in
            Task { @MainActor in
                guard let self, self.number == mine else { return }
                self.state = state
            }
        })
        self.link = link
        keeping = Task { await link.keepOpen() }
    }

    /// Closes the link: the member signed out, or the app has nothing to answer any more.
    public func close() {
        number += 1
        keeping?.cancel()
        keeping = nil
        link = nil
        state = .off
    }

    /// What the member lends changed: the server is told, and asks again what this device offers.
    public func lendingChanged() {
        guard let link else { return }
        Task { await link.toolsChanged() }
    }
}
