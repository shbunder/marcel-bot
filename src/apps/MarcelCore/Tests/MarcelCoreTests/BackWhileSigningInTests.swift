import Foundation
import XCTest

@testable import MarcelCore

/// The member presses Back while a new device asks the server something. The screen is then where they put it, with
/// no word of an error; and a yes that the server gave at that very moment is not lost, so no device is ever signed
/// in that nobody can use.
@MainActor
final class BackWhileSigningInTests: XCTestCase {
    private var tokens: MemoryTokens!
    private var backends: MemoryBackends!
    private var told: [PairedBackend] = []

    override func setUp() {
        (tokens, backends, told) = (MemoryTokens(), MemoryBackends(), [])
    }

    private func model(_ service: any SignInService, address: String = "https://marcel.example.org") -> NewDeviceModel {
        let pairing = Pairing(service: FakePairingService(), tokens: tokens, backends: backends)
        let signIn = NewDeviceSignIn(service: service, pairing: pairing, pause: { _ in await Task.yield() })
        return NewDeviceModel(address: address, signIn: signIn) { [weak self] in self?.told.append($0) }
    }

    /// A port of this Mac or simulator that takes a connection and never answers.
    private func silentPort() throws -> (address: String, close: () -> Void) {
        let socket = Darwin.socket(AF_INET, SOCK_STREAM, 0)
        var address = sockaddr_in()
        address.sin_family = sa_family_t(AF_INET)
        address.sin_addr.s_addr = inet_addr("127.0.0.1")
        var length = socklen_t(MemoryLayout<sockaddr_in>.size)
        let bound = withUnsafeMutablePointer(to: &address) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { Darwin.bind(socket, $0, length) }
        }
        XCTAssertEqual(bound, 0)
        XCTAssertEqual(Darwin.listen(socket, 4), 0)
        _ = withUnsafeMutablePointer(to: &address) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { getsockname(socket, $0, &length) }
        }
        return ("http://127.0.0.1:\(UInt16(bigEndian: address.sin_port))", { Darwin.close(socket) })
    }

    private func until(_ what: String, _ condition: () -> Bool) async {
        for _ in 0..<2000 where !condition() { try? await Task.sleep(for: .milliseconds(5)) }
        XCTAssertTrue(condition(), what)
    }

    /// The real request, to a server that does not answer: stopping it is not "the server could not be reached", and
    /// not the word "cancelled" on the screen.
    func testBackWhileTheCodeIsAskedForLeavesNoErrorOnTheScreen() async throws {
        let port = try silentPort()
        defer { port.close() }
        let model = model(BackendSignInService(), address: port.address)

        let asking = model.ask()
        try await Task.sleep(for: .milliseconds(300))
        XCTAssertEqual(model.step, .asking)
        model.stop()
        await asking.value

        XCTAssertEqual(model.step, .address)
        XCTAssertNil(model.problem)
        XCTAssertEqual(told, [])
    }

    func testARequestThatWasStoppedIsNotSaidToBeAServerOutOfReach() async throws {
        let port = try silentPort()
        defer { port.close() }
        let service = BackendSignInService()
        let asking = Task { try await service.ask(at: URL(string: port.address)!, device: .plain) }
        try await Task.sleep(for: .milliseconds(300))
        asking.cancel()
        do {
            _ = try await asking.value
            XCTFail("a code was given")
        } catch {
            XCTAssertTrue(error is CancellationError, "\(error)")
        }
    }

    /// The member goes back and asks again; then the first asking fails late. The screen follows the second.
    func testWhatAnEarlierAskingStillBringsDoesNotChangeTheScreen() async {
        let service = SteppedSignIn()
        let model = model(service)

        let first = model.ask()
        await until("the first code is asked for") { service.asks == 1 }
        model.stop()
        let second = model.ask()
        await until("the second code is asked for") { service.asks == 2 }
        service.failAsk(1, with: SignInError.unreachable)
        await first.value
        XCTAssertEqual(model.step, .asking, "the first one's late error is not the second one's")
        XCTAssertNil(model.problem)

        service.giveCode(2)
        await until("the second code shows") { model.step == .waiting(service.code) }
        model.stop()
        // A question that was on its way already is heard out before the waiting ends.
        service.answer(.pending)
        await second.value
    }

    /// The yes comes in at the moment of Back: the member said yes, so the device is signed in, and the app knows it.
    func testAYesThatComesAtTheMomentOfBackSignsTheDeviceIn() async {
        let service = SteppedSignIn()
        let model = model(service)

        let asking = model.ask()
        service.giveCode(1)
        await until("the question for the answer is on its way") { service.collects == 1 }
        model.stop()
        XCTAssertEqual(model.step, .address)
        service.answer(.signedIn(PairingAnswer(token: "the-app-token", member: "ann", device: "dev_mac1")))
        await asking.value

        XCTAssertEqual(tokens.value, "the-app-token")
        XCTAssertEqual(backends.load()?.device, "dev_mac1")
        XCTAssertEqual(told.map(\.device), ["dev_mac1"], "the app is told, so the screen does not say signed out")
        XCTAssertFalse(service.sawItselfStopped, "the question that was on its way is heard out, not cut off")
    }

    /// Without a yes, Back ends it: the question on its way is heard out, and no other one is asked.
    func testWithoutAYesBackEndsTheWaiting() async {
        let service = SteppedSignIn()
        let model = model(service)

        let asking = model.ask()
        service.giveCode(1)
        await until("the question for the answer is on its way") { service.collects == 1 }
        model.stop()
        service.answer(.pending)
        await asking.value

        XCTAssertEqual(service.collects, 1)
        XCTAssertNil(tokens.value)
        XCTAssertEqual(told, [])
        XCTAssertEqual(model.step, .address)
    }

    /// Back, a new code asked for, and then the yes to the first code arrives: signed in once, and the second code
    /// is waited for no longer.
    func testAYesToAnEarlierCodeSignsInAndEndsTheWaitForTheNewerOne() async {
        let service = SteppedSignIn()
        let model = model(service)

        let first = model.ask()
        service.giveCode(1)
        await until("the first question is on its way") { service.collects == 1 }
        model.stop()
        let second = model.ask()
        service.giveCode(2)
        await until("the second code shows") { model.step == .waiting(service.code) }
        service.answer(.signedIn(PairingAnswer(token: "the-app-token", device: "dev_mac1")))
        await first.value
        // The second code's own question, if one was on its way, is heard out; after it nothing more is asked.
        service.answer(.pending)
        await second.value
        let asked = service.collects
        try? await Task.sleep(for: .milliseconds(50))
        XCTAssertEqual(service.collects, asked, "the second code is asked about no more")

        XCTAssertEqual(told.count, 1)
        XCTAssertEqual(tokens.value, "the-app-token")
        XCTAssertEqual(model.step, .address)
        XCTAssertNil(model.problem)
    }
}

/// A server whose answers the test gives one by one, when it chooses.
final class SteppedSignIn: SignInService, @unchecked Sendable {
    private let lock = NSLock()
    let code = SignInCode(deviceCode: "example-device-code", userCode: "WDJB-MJHT", link: "x", interval: 0.001)
    private var waitingAsks: [Int: CheckedContinuation<SignInCode, any Error>] = [:]
    private var readyAsks: [Int: Result<SignInCode, any Error>] = [:]
    private var waitingCollects: [CheckedContinuation<SignInWait, any Error>] = []
    private var readyCollects: [SignInWait] = []
    private var asked = 0
    private var collected = 0
    private var stopped = false

    var asks: Int { lock.withLock { asked } }
    var collects: Int { lock.withLock { collected } }
    /// Whether a question for the answer found its own task cancelled.
    var sawItselfStopped: Bool { lock.withLock { stopped } }

    func ask(at server: URL, device: ThisDevice) async throws -> SignInCode {
        try await withCheckedThrowingContinuation { continuation in
            lock.withLock {
                asked += 1
                if let ready = readyAsks.removeValue(forKey: asked) {
                    continuation.resume(with: ready)
                } else {
                    waitingAsks[asked] = continuation
                }
            }
        }
    }

    func giveCode(_ number: Int) { finishAsk(number, .success(code)) }
    func failAsk(_ number: Int, with error: any Error) { finishAsk(number, .failure(error)) }

    private func finishAsk(_ number: Int, _ result: Result<SignInCode, any Error>) {
        let waiting = lock.withLock { () -> CheckedContinuation<SignInCode, any Error>? in
            if let waiting = waitingAsks.removeValue(forKey: number) { return waiting }
            readyAsks[number] = result
            return nil
        }
        waiting?.resume(with: result)
    }

    func collect(_ code: SignInCode, at server: URL) async throws -> SignInWait {
        let answer: SignInWait = try await withCheckedThrowingContinuation { continuation in
            lock.withLock {
                collected += 1
                if readyCollects.isEmpty { waitingCollects.append(continuation) } else { continuation.resume(returning: readyCollects.removeFirst()) }
            }
        }
        if Task.isCancelled { lock.withLock { stopped = true } }
        return answer
    }

    func answer(_ answer: SignInWait) {
        let waiting = lock.withLock { () -> CheckedContinuation<SignInWait, any Error>? in
            if waitingCollects.isEmpty {
                readyCollects.append(answer)
                return nil
            }
            return waitingCollects.removeFirst()
        }
        waiting?.resume(returning: answer)
    }
}
