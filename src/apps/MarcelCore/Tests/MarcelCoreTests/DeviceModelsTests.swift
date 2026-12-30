import Foundation
import XCTest

@testable import MarcelCore

/// What the screens for signing in and for the member's devices show, step by step.
@MainActor
final class NewDeviceModelTests: XCTestCase {
    private var service: FakeSignInService!
    private var tokens: MemoryTokens!
    private var waits: Waits!
    private var signedIn: [PairedBackend] = []

    override func setUp() {
        (service, tokens, waits, signedIn) = (FakeSignInService(), MemoryTokens(), Waits(), [])
    }

    private func model(address: String = "https://marcel.example.org") -> NewDeviceModel {
        let pairing = Pairing(service: FakePairingService(), tokens: tokens, backends: MemoryBackends())
        let waits = waits!
        let signIn = NewDeviceSignIn(service: service, pairing: pairing, pause: { try waits.pause($0) },
                                     clock: { waits.now })
        return NewDeviceModel(address: address, signIn: signIn) { [weak self] in self?.signedIn.append($0) }
    }

    func testItStartsAtTheFieldWithTheAddressTheAppWasBuiltWith() {
        let model = model(address: "http://127.0.0.1:7521")
        XCTAssertEqual(model.step, .address)
        XCTAssertEqual(model.address, "http://127.0.0.1:7521")
        XCTAssertNil(model.problem)
    }

    func testAfterTheYesTheDeviceIsSignedIn() async {
        service.answers = [.pending, .signedIn(PairingAnswer(token: "the-app-token", member: "ann"))]
        let model = model()

        await model.ask().value

        XCTAssertEqual(signedIn.map(\.member), ["ann"])
        XCTAssertEqual(tokens.value, "the-app-token")
        XCTAssertEqual(model.step, .address)
    }

    func testWhileItWaitsTheCodeShows() async {
        // The first wait never ends, so the model stays where the member sees the code.
        waits.cancelAfter = 0
        let model = model()

        await model.ask().value

        XCTAssertEqual(model.step, .waiting(service.code))
        XCTAssertEqual(signedIn, [])
    }

    func testAnAddressOnAnotherComputerWithoutHttpsIsRefusedAtTheField() async {
        let model = model(address: "http://marcel.example.org")

        await model.ask().value

        XCTAssertEqual(model.step, .address)
        XCTAssertEqual(model.problem, "An address on another computer must begin with https://.")
        XCTAssertEqual(service.asked, [])
    }

    func testANoOrACodeTooOldEndsItWithOneSentenceAndANewCodeCanBeAskedFor() async {
        service.then = .notLetIn
        let model = model()

        await model.ask().value
        XCTAssertEqual(model.step, .ended("This device was not let in."))

        service.then = nil
        service.answers = [.signedIn(PairingAnswer(token: "t"))]
        await model.ask().value
        XCTAssertEqual(signedIn.count, 1)
    }

    func testStoppedByTheMemberItIsBackAtTheField() async {
        waits.cancelAfter = 0
        let model = model()
        await model.ask().value

        model.stop()

        XCTAssertEqual(model.step, .address)
        XCTAssertEqual(signedIn, [])
    }
}

@MainActor
final class DevicesModelTests: XCTestCase {
    private var client: FakeDevices!
    private var model: DevicesModel!

    override func setUp() {
        client = FakeDevices()
        model = DevicesModel(client: client)
    }

    func testTheListIsLoaded() async {
        XCTAssertNil(model.devices)
        await model.load()
        XCTAssertEqual(model.devices?.map(\.name), ["Ann's MacBook", "Ann's iPhone"])
        XCTAssertNil(model.problem)
    }

    func testAListThatDidNotLoadSaysWhyAndKeepsWhatItHad() async {
        await model.load()
        client.fails = .outOfReach
        await model.load()
        XCTAssertEqual(model.devices?.count, 2)
        XCTAssertNotNil(model.problem)
        XCTAssertFalse(model.signedOut)
    }

    func testADeviceThatIsSignedOutIsGoneFromTheList() async {
        await model.load()
        await model.signOut(model.devices![0])
        XCTAssertEqual(client.signedOut, ["dev_mac1"])
        XCTAssertEqual(model.devices?.map(\.id), ["dev_phone1"])
    }

    func testAServerThatNoLongerKnowsThisDeviceMeansSignedOut() async {
        client.fails = .signedOut
        await model.load()
        XCTAssertTrue(model.signedOut)
    }

    func testACodeThatIsNoneIsNeverAskedAbout() async {
        await model.look(up: "WDJB")
        XCTAssertEqual(model.letIn, .code)
        XCTAssertEqual(model.codeProblem, "A code has eight letters. Look at the new device again.")
        XCTAssertEqual(client.lookedUp, [])
    }

    func testATypedOrScannedCodeShowsWhichDeviceAsks() async {
        await model.look(up: "https://elsewhere.example/sign-in?user_code=wdjbmjht")
        XCTAssertEqual(client.lookedUp, ["WDJB-MJHT"])
        XCTAssertEqual(model.letIn, .asks(UserCode("WDJB-MJHT")!, WaitingDevice(name: "A new Mac", kind: "mac")))
        XCTAssertNil(model.codeProblem)
    }

    func testTheServersSentenceForAWrongCodeShowsUnderTheField() async {
        client.fails = .said("No device is waiting with that code.")
        await model.look(up: "WDJB-MJHT")
        XCTAssertEqual(model.letIn, .code)
        XCTAssertEqual(model.codeProblem, "No device is waiting with that code.")
    }

    func testAYesLetsItInAndTheListShowsIt() async {
        model.typed = "wdjb mjht"
        await model.look(up: model.typed)
        client.listed.append(SignedInDevice(id: "dev_mac2", name: "A new Mac", kind: "mac"))

        await model.answer(letIn: true)

        XCTAssertEqual(client.answered.map(\.letIn), [true])
        XCTAssertEqual(model.letIn, .answered("A new Mac", letIn: true))
        XCTAssertEqual(model.devices?.count, 3)
        XCTAssertEqual(model.typed, "", "the code is used up")
    }

    func testANoIsSentToo() async {
        await model.look(up: "WDJB-MJHT")
        await model.answer(letIn: false)
        XCTAssertEqual(client.answered.map(\.letIn), [false])
        XCTAssertEqual(model.letIn, .answered("A new Mac", letIn: false))
    }

    func testNothingIsAnsweredBeforeTheMemberSawWhichDeviceAsks() async {
        await model.answer(letIn: true)
        XCTAssertEqual(client.answered.count, 0)
    }

    func testStartingOverForgetsTheCodeAndWhatWasSaid() async {
        await model.look(up: "x")
        model.typed = "x"
        model.startOver()
        XCTAssertEqual(model.letIn, .code)
        XCTAssertEqual(model.typed, "")
        XCTAssertNil(model.codeProblem)
    }

    /// A request that was stopped is no fault of the server: nothing is said, and the list stays.
    func testAStoppedLoadOfTheDevicesSaysNothingAndKeepsTheList() async {
        let client = FakeDevices()
        let model = DevicesModel(client: client)
        await model.load()
        XCTAssertEqual(model.devices?.count, 2)
        client.failsWith = URLError(.cancelled)

        await model.load()

        XCTAssertNil(model.problem)
        XCTAssertEqual(model.devices?.count, 2)
        client.failsWith = URLError(.timedOut)
        await model.load()
        XCTAssertNotNil(model.problem, "a server that does not answer still says so")
    }

}

final class FakeDevices: DevicesClient, @unchecked Sendable {
    private let lock = NSLock()
    var listed = [SignedInDevice(id: "dev_mac1", name: "Ann's MacBook", kind: "mac"),
                  SignedInDevice(id: "dev_phone1", name: "Ann's iPhone", kind: "iphone", thisOne: true)]
    var fails: DevicesError?
    /// An error as it comes from underneath: a request that was stopped.
    var failsWith: (any Error)?
    private(set) var signedOut: [String] = []
    private(set) var lookedUp: [String] = []
    private(set) var answered: [(code: String, letIn: Bool)] = []

    func devices() async throws -> [SignedInDevice] {
        try lock.withLock {
            if let failsWith { throw failsWith }
            if let fails { throw fails }
            return listed
        }
    }

    func signOut(_ id: String) async throws {
        try lock.withLock {
            if let fails { throw fails }
            signedOut.append(id)
            listed.removeAll { $0.id == id }
        }
    }

    func waiting(with code: UserCode) async throws -> WaitingDevice {
        try lock.withLock {
            lookedUp.append(code.text)
            if let fails { throw fails }
            return WaitingDevice(name: "A new Mac", kind: "mac")
        }
    }

    func answer(_ code: UserCode, letIn: Bool) async throws {
        try lock.withLock {
            if let fails { throw fails }
            answered.append((code.text, letIn))
        }
    }
}
