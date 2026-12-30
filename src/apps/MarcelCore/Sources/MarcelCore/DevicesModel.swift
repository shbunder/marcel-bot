import Foundation
import Observation

/// The member's devices as a signed-in device shows them, and letting a new one in: the code the new device shows is
/// scanned or typed, the member reads which device asks, and says yes or no.
@MainActor
@Observable
public final class DevicesModel {
    /// Letting a new device in, step by step.
    public enum LetIn: Equatable, Sendable {
        /// Nothing asked yet: the code is scanned or typed.
        case code
        /// The server is asked which device shows the code.
        case looking
        /// This device asks to be let in. The member says yes or no.
        case asks(UserCode, WaitingDevice)
        /// The yes or no is on its way.
        case answering(UserCode, WaitingDevice)
        /// Answered: the device's name, and whether it was let in.
        case answered(String, letIn: Bool)
    }

    /// Nil until the list was loaded once.
    public private(set) var devices: [SignedInDevice]?
    /// Why the list, or signing a device out, did not work.
    public private(set) var problem: String?
    /// The server no longer knows this device's sign-in: the app asks to sign in again.
    public private(set) var signedOut = false

    public private(set) var letIn = LetIn.code
    /// What the member typed as the code.
    public var typed = ""
    /// Why the code did not work, under its field: the server's own sentence, or that a code has eight letters.
    public private(set) var codeProblem: String?

    @ObservationIgnored private let client: any DevicesClient

    public init(client: any DevicesClient) {
        self.client = client
    }

    public func load() async {
        do {
            devices = try await client.devices()
            problem = nil
        } catch {
            took(error) { problem = $0 }
        }
    }

    /// Signs another of the member's devices out, and shows the list as it is then.
    public func signOut(_ device: SignedInDevice) async {
        do {
            try await client.signOut(device.id)
            devices?.removeAll { $0.id == device.id }
            problem = nil
        } catch {
            took(error) { problem = $0 }
        }
    }

    /// Asks which device shows the code that was scanned or typed. From a scanned address only the code is taken.
    public func look(up scannedOrTyped: String) async {
        guard let code = UserCode(scannedOrTyped) else {
            codeProblem = String(localized: "A code has eight letters. Look at the new device again.", bundle: .module)
            return
        }
        codeProblem = nil
        letIn = .looking
        do {
            letIn = .asks(code, try await client.waiting(with: code))
        } catch {
            letIn = .code
            took(error) { codeProblem = $0 }
        }
    }

    /// The member's yes or no to the device that asks.
    public func answer(letIn yes: Bool) async {
        guard case .asks(let code, let device) = letIn else { return }
        letIn = .answering(code, device)
        do {
            try await client.answer(code, letIn: yes)
            typed = ""
            letIn = .answered(device.name, letIn: yes)
            if yes { await load() }
        } catch {
            letIn = .code
            took(error) { codeProblem = $0 }
        }
    }

    /// Back to the start of letting a device in, with nothing typed and nothing said.
    public func startOver() {
        letIn = .code
        typed = ""
        codeProblem = nil
    }

    private func took(_ error: any Error, say: (String) -> Void) {
        // A request the app itself stopped: nothing is said, and what was there stays.
        if Stopped.was(error) { return }
        let error = error as? DevicesError ?? .outOfReach
        if error == .signedOut { signedOut = true }
        say(error.sentence)
    }
}
