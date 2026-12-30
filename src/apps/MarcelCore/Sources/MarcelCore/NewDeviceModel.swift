import Foundation
import Observation

/// A new device signing in, as its screen follows it: the address of the server, then the code to show while it
/// waits for a member's yes on a device of theirs that is signed in already.
@MainActor
@Observable
public final class NewDeviceModel {
    public enum Step: Equatable, Sendable {
        /// The one field, for the server's address.
        case address
        /// The code is being asked for.
        case asking
        /// The code shows, and the device waits for the yes.
        case waiting(SignInCode)
        /// It ended without a sign-in: why, in one sentence. A new code can be asked for.
        case ended(String)
    }

    /// What is in the field. It starts as the address the app was built to look for.
    public var address: String
    public private(set) var step: Step = .address
    /// Why the address did not work, under the field.
    public private(set) var problem: String?

    @ObservationIgnored private let signIn: NewDeviceSignIn
    @ObservationIgnored private let signedIn: @MainActor (PairedBackend) -> Void
    @ObservationIgnored private var waiting: Task<Void, Never>?

    public init(address: String, signIn: NewDeviceSignIn, signedIn: @escaping @MainActor (PairedBackend) -> Void) {
        self.address = address
        self.signIn = signIn
        self.signedIn = signedIn
    }

    /// Asks the server at the address for a code, shows it, and waits for the yes.
    @discardableResult
    public func ask() -> Task<Void, Never> {
        waiting?.cancel()
        problem = nil
        step = .asking
        let task = Task { [weak self] in
            guard let self else { return }
            do {
                let (code, server) = try await signIn.ask(at: address)
                try Task.checkCancellation()
                step = .waiting(code)
                let backend = try await signIn.wait(for: code, at: server)
                try Task.checkCancellation()
                step = .address
                signedIn(backend)
            } catch is CancellationError {
                // Stopped by the member: the screen is where they put it.
            } catch let error as SignInError where error == .notLetIn || error == .tooLate {
                step = .ended(error.localizedDescription)
            } catch {
                // An address that is none, or a server that does not answer: back at the field, with why.
                step = .address
                problem = error.localizedDescription
            }
        }
        waiting = task
        return task
    }

    /// Back to the field: the member wants another address, or leaves. The code that showed is asked about no more.
    public func stop() {
        waiting?.cancel()
        waiting = nil
        step = .address
    }
}
