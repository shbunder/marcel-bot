import Foundation
import LentFolders
import MarcelCore
import MarcelLink
import Observation

/// The folders this Mac lends, as the page needs them: the real ones (`LentFolderStore`), or made-up ones in the demo.
public protocol FolderLending: AnyObject, Sendable {
    var lent: [LentFolderStore.Lent] { get }
    /// What the link reads from.
    var folders: [LentFolder] { get }
    /// What the chosen folder is, when it holds very much at once: the member is asked before it is lent.
    func whole(_ chosen: URL) throws -> WholePlace?
    @discardableResult func lend(_ chosen: URL) throws -> LentFolder
    func takeBack(_ id: String)
    func takeAllBack()
    func lookAgain()
}

extension LentFolderStore: FolderLending {}

/// What this Mac lends its member's Marcel: the folders, and the link the server asks them over.
///
/// The link is open for as long as the app runs and this Mac is signed in. A Mac that is signed out takes every folder
/// back: whoever signs in next lends their own.
@MainActor
@Observable
public final class LentFoldersModel {
    public private(set) var lent: [LentFolderStore.Lent]
    /// Why the last folder was not lent, in one sentence.
    public private(set) var problem: String?
    /// A whole home folder or a whole disk that the member chose: lent only after they said yes to it.
    public private(set) var asking: Asking?

    public struct Asking: Equatable, Sendable {
        public var folder: URL
        public var whole: WholePlace
    }
    public let link = LinkKeeper()

    @ObservationIgnored private let store: any FolderLending
    /// The sign-in for the link to a server. Nil where there is no server to link to: the demo.
    @ObservationIgnored private let token: ((PairedBackend) -> @Sendable () -> String?)?
    /// What the demo says of the link it does not have.
    @ObservationIgnored private let pretended: DeviceLink.State?
    @ObservationIgnored private var linked: Linked?

    private struct Linked: Equatable {
        var address: URL
        var since: Date?
    }

    public init(store: any FolderLending = LentFolderStore(),
                token: ((PairedBackend) -> @Sendable () -> String?)? = nil, pretending: DeviceLink.State? = nil) {
        self.store = store
        self.token = token
        pretended = pretending
        lent = store.lent
    }

    /// Whether Marcel can reach this Mac, for the page to say. Nil while nothing is lent: there is nothing to reach.
    public var reach: DeviceLink.State? {
        if lent.isEmpty { return nil }
        return token == nil ? pretended : link.state
    }

    /// What came of lending a folder, for whoever asked: the page "Lent folders", or the form that makes a project.
    public enum Outcome: Equatable, Sendable {
        /// Lent, under this id.
        case lent(String)
        /// A whole home folder or a whole disk: the page asks first (`asking`).
        case asks
        /// Not lent, and why, in one sentence.
        case refused(String)
    }

    /// The member chose a folder in the system's folder window. A whole home folder or a whole disk is not lent yet:
    /// the page asks first.
    @discardableResult
    public func lend(_ chosen: URL) -> Outcome {
        asking = nil
        do {
            if let whole = try store.whole(chosen) {
                asking = Asking(folder: chosen, whole: whole)
                problem = nil
                return .asks
            }
        } catch {
            let why = ((error as? LendRefused) ?? .notAllowed).sentence
            problem = why
            return .refused(why)
        }
        return reallyLend(chosen)
    }

    /// The member said yes to lending all of it.
    @discardableResult
    public func lendAll(_ asked: Asking) -> Outcome {
        guard asking == asked else { return .asks }
        asking = nil
        return reallyLend(asked.folder)
    }

    /// The member closed the question: nothing is lent.
    public func notAfterAll() {
        asking = nil
    }

    private func reallyLend(_ chosen: URL) -> Outcome {
        defer { show() }
        do {
            let lent = try store.lend(chosen)
            problem = nil
            return .lent(lent.id)
        } catch {
            let why = ((error as? LendRefused) ?? .notAllowed).sentence
            problem = why
            return .refused(why)
        }
    }

    /// The system's folder window gave no folder, and not because the member closed it.
    @discardableResult
    public func couldNotChoose() -> Outcome {
        problem = LendRefused.notAllowed.sentence
        return .refused(LendRefused.notAllowed.sentence)
    }

    /// From now on nothing in the folder is given, also not to a request that is under way.
    public func takeBack(_ id: String) {
        store.takeBack(id)
        problem = nil
        show()
    }

    /// When the page opens: a folder on a disk that was connected since is found again.
    public func lookAgain() {
        store.lookAgain()
        lent = store.lent
    }

    /// This Mac is signed in to `backend`, or to nothing. Told at the start and at every change.
    public func signedIn(_ backend: PairedBackend?) {
        guard let backend else {
            linked = nil
            link.close()
            store.takeAllBack()
            lent = store.lent
            problem = nil
            asking = nil
            return
        }
        let now = Linked(address: backend.address, since: backend.pairedAt)
        guard linked != now, let token else { return }
        linked = now
        let store = store
        link.open(server: backend.address, token: token(backend),
                  lending: .folders(FolderReader(folders: { store.folders })))
    }

    private func show() {
        lent = store.lent
        link.lendingChanged()
    }
}
