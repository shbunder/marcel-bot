import Foundation
import XCTest

@testable import MarcelCore

/// A new device signing in: OAuth's device flow as docs/contract.md has it, against the examples of `src/contract/`.
final class BackendSignInTests: XCTestCase {
    private var server: StubServer!
    private var service: BackendSignInService!
    private let address = URL(string: "https://marcel.example.org")!
    private let code = SignInCode(deviceCode: "example-device-code", userCode: "WDJB-MJHT", link: "x")

    override func setUp() {
        server = StubServer()
        service = BackendSignInService(session: server.session)
    }

    private func form(_ request: StubServer.Request) -> [String: String] {
        var parts = URLComponents()
        parts.percentEncodedQuery = request.body.map { String(decoding: $0, as: UTF8.self) }
        return Dictionary(uniqueKeysWithValues: (parts.queryItems ?? []).map { ($0.name, $0.value ?? "") })
    }

    func testANewDeviceAsksForACodeWithItsNameAndKind() async throws {
        server.on("POST /device_authorization", .json(200, Contract.text("device_authorization")))

        let given = try await service.ask(at: address, device: ThisDevice(name: "Ann's & Ben's Mac+", kind: .mac))

        XCTAssertEqual(given, SignInCode(deviceCode: "example-device-code", userCode: "WDJB-MJHT",
                                         link: "https://marcel.example.org/sign-in?user_code=WDJB-MJHT",
                                         lasts: 600, interval: 3))
        let request = try XCTUnwrap(server.requests.first)
        XCTAssertEqual(request.headers["Content-Type"], "application/x-www-form-urlencoded")
        XCTAssertNil(request.headers["Authorization"], "a device that is not signed in has no token to send")
        XCTAssertEqual(form(request), ["client_id": "marcel-app", "device_name": "Ann's & Ben's Mac+",
                                       "device_kind": "mac"])
    }

    func testAServerWithTooManyWaitingSaysSoInOneSentence() async {
        server.on("POST /device_authorization", .json(400, #"{"error": "slow_down"}"#))
        do {
            _ = try await service.ask(at: address, device: .plain)
            XCTFail("a code was given")
        } catch {
            XCTAssertEqual(error as? SignInError, .busy)
        }
    }

    func testUntilAMemberAnsweredTheServerSaysPending() async throws {
        server.on("POST /token", .json(400, Contract.text("token_pending")))

        let answer = try await service.collect(code, at: address)

        XCTAssertEqual(answer, .pending)
        XCTAssertEqual(form(try XCTUnwrap(server.requests.first)), [
            "client_id": "marcel-app", "device_code": "example-device-code",
            "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
        ])
    }

    func testAfterTheYesTheSignInComesWithWhoseDeviceThisIs() async throws {
        server.on("POST /token", .json(200, Contract.text("token")))

        let answer = try await service.collect(code, at: address)

        XCTAssertEqual(answer, .signedIn(PairingAnswer(token: "example-token", assistant: Assistant(name: "Marcel"),
                                                        member: "ann", device: "dev_mac1")))
    }

    func testTheOtherAnswersOfOAuth() async {
        server.on("POST /token", .json(400, #"{"error": "slow_down"}"#), .json(400, #"{"error": "access_denied"}"#),
                  .json(400, #"{"error": "expired_token"}"#), .json(400, #"{"error": "invalid_client"}"#),
                  .status(500), .offline)
        var seen: [String] = []
        for _ in 0..<6 {
            do {
                seen.append("\(try await service.collect(code, at: address))")
            } catch {
                seen.append("\(error)")
            }
        }
        XCTAssertEqual(seen, ["slowDown", "notLetIn", "tooLate", "refused(400)", "refused(500)", "unreachable"])
    }

    func testWhatTheMemberReads() {
        XCTAssertEqual(SignInError.notLetIn.errorDescription, "This device was not let in.")
        XCTAssertEqual(SignInError.tooLate.errorDescription, "Nobody answered in time. Ask for a new code.")
    }
}

/// The waiting itself, with a clock and a server that the test moves by hand.
final class NewDeviceSignInTests: XCTestCase {
    private let server = URL(string: "https://marcel.example.org")!
    private var service: FakeSignInService!
    private var tokens: MemoryTokens!
    private var backends: MemoryBackends!
    private var waits: Waits!

    override func setUp() {
        (service, tokens, backends, waits) = (FakeSignInService(), MemoryTokens(), MemoryBackends(), Waits())
    }

    private func signIn() -> NewDeviceSignIn {
        let pairing = Pairing(service: FakePairingService(), tokens: tokens, backends: backends,
                              device: ThisDevice(name: "Ann's MacBook", kind: .mac))
        let waits = waits!
        return NewDeviceSignIn(service: service, pairing: pairing, pause: { try waits.pause($0) }, clock: { waits.now })
    }

    func testItAsksTheServerAtTheAddressGivenAsThisDevice() async throws {
        let (code, at) = try await signIn().ask(at: " marcel.example.org ")

        XCTAssertEqual(at, server)
        XCTAssertEqual(code.userCode, "WDJB-MJHT")
        XCTAssertEqual(service.asked, [ThisDevice(name: "Ann's MacBook", kind: .mac)])
    }

    func testAnAddressThatIsNotSafeIsNeverAsked() async {
        do {
            _ = try await signIn().ask(at: "http://marcel.example.org")
            XCTFail("asked")
        } catch {
            XCTAssertEqual(error as? ServerAddressError, .notSafe)
        }
        XCTAssertEqual(service.asked, [])
    }

    func testItAsksEveryIntervalUntilTheYesAndThenIsSignedIn() async throws {
        service.answers = [.pending, .pending, .signedIn(PairingAnswer(token: "the-app-token", member: "ann",
                                                                         device: "dev_mac1"))]

        let backend = try await signIn().wait(for: service.code, at: server)

        XCTAssertEqual(waits.waited, [3, 3, 3])
        XCTAssertEqual(backend.address, server)
        XCTAssertEqual(backend.member, "ann")
        XCTAssertEqual(backend.device, "dev_mac1")
        XCTAssertEqual(tokens.value, "the-app-token")
        XCTAssertEqual(backends.load(), backend)
    }

    func testAskedToSlowDownItLeavesFiveSecondsMoreFromThenOn() async throws {
        service.answers = [.slowDown, .pending, .slowDown, .signedIn(PairingAnswer(token: "t"))]

        _ = try await signIn().wait(for: service.code, at: server)

        XCTAssertEqual(waits.waited, [3, 8, 8, 13])
    }

    func testANoEndsItAndNothingIsKept() async {
        service.answers = [.pending]
        service.then = .notLetIn
        do {
            _ = try await signIn().wait(for: service.code, at: server)
            XCTFail("signed in")
        } catch {
            XCTAssertEqual(error as? SignInError, .notLetIn)
        }
        XCTAssertNil(tokens.value)
        XCTAssertNil(backends.load())
    }

    func testItStopsByItselfOnceTheCodeIsTooOldAlsoWhenTheServerNeverSaysSo() async {
        service.answers = Array(repeating: .pending, count: 1000)
        do {
            _ = try await signIn().wait(for: service.code, at: server)
            XCTFail("signed in")
        } catch {
            XCTAssertEqual(error as? SignInError, .tooLate)
        }
        XCTAssertEqual(waits.waited.reduce(0, +), 600, "ten minutes, the time the code can be used")
        XCTAssertEqual(service.collected, 199, "the last question is not asked: the code is too old by then")
    }

    func testAServerOutOfReachIsAskedAgain() async throws {
        service.answers = [.pending]
        service.unreachable = 2
        service.afterwards = .signedIn(PairingAnswer(token: "t"))

        _ = try await signIn().wait(for: service.code, at: server)

        XCTAssertEqual(service.collected, 4)
    }

    func testStoppedByTheMemberItStops() async {
        waits.cancelAfter = 2
        service.answers = Array(repeating: .pending, count: 10)
        do {
            _ = try await signIn().wait(for: service.code, at: server)
            XCTFail("signed in")
        } catch {
            XCTAssertTrue(error is CancellationError)
        }
        XCTAssertEqual(service.collected, 2)
    }
}

/// The time the test lets pass, and how long each wait was.
final class Waits: @unchecked Sendable {
    private let lock = NSLock()
    private var passed: [TimeInterval] = []
    private var time = Date(timeIntervalSince1970: 1_800_000_000)
    /// The wait after this many throws as a cancelled task does.
    var cancelAfter: Int?

    var waited: [TimeInterval] { lock.withLock { passed } }
    var now: Date { lock.withLock { time } }

    func pause(_ duration: Duration) throws {
        try lock.withLock {
            if let cancelAfter, passed.count >= cancelAfter { throw CancellationError() }
            let seconds = TimeInterval(duration.components.seconds)
            passed.append(seconds)
            time += seconds
        }
    }
}

final class FakeSignInService: SignInService, @unchecked Sendable {
    private let lock = NSLock()
    let code = SignInCode(deviceCode: "example-device-code", userCode: "WDJB-MJHT",
                          link: "https://marcel.example.org/sign-in?user_code=WDJB-MJHT")
    private var devices: [ThisDevice] = []
    private var count = 0
    /// What is answered, one after the other.
    var answers: [SignInWait] = []
    /// Thrown once the answers are used up.
    var then: SignInError?
    /// Or given once they are used up and the server was out of reach `unreachable` times.
    var afterwards: SignInWait?
    var unreachable = 0

    var asked: [ThisDevice] { lock.withLock { devices } }
    var collected: Int { lock.withLock { count } }

    func ask(at server: URL, device: ThisDevice) async throws -> SignInCode {
        lock.withLock { devices.append(device) }
        return code
    }

    func collect(_ code: SignInCode, at server: URL) async throws -> SignInWait {
        try lock.withLock {
            count += 1
            if !answers.isEmpty { return answers.removeFirst() }
            if let then { throw then }
            if unreachable > 0 {
                unreachable -= 1
                throw SignInError.unreachable
            }
            return afterwards ?? .pending
        }
    }
}
