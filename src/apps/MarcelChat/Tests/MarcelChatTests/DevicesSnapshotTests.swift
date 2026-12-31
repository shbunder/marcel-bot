import AvatarKit
import MarcelCore
import PixelKit
import SwiftUI
import XCTest

@testable import MarcelChat

/// Signing in with a code, the member's devices and letting a new one in, as they look on the iPhone, light and dark.
/// The same screens stand in the Mac's window (src/apps/mac), which has pictures of its own.
@MainActor
final class DevicesSnapshotTests: XCTestCase {
    private struct Screen<Content: View>: View {
        @ViewBuilder var content: Content
        @Environment(\.colorScheme) private var scheme

        var body: some View {
            VStack(spacing: 24) { content }
                .padding(ConnectionMetrics.inset)
                .frame(maxWidth: .infinity, alignment: .topLeading)
                .background(Neutral.background(scheme).color)
                .environment(\.fieldsDrawnStill, true)
        }
    }

    private func newDevice(_ service: HandSignIn = HandSignIn()) -> NewDeviceModel {
        let pairing = Pairing(service: BackendPairingService(), tokens: HandTokens(), backends: HandBackends())
        return NewDeviceModel(address: "https://marcel.example.org",
                              signIn: NewDeviceSignIn(service: service, pairing: pairing)) { _ in }
    }

    private func devices() async -> DevicesModel {
        let model = DevicesModel(client: HandDevices())
        await model.load()
        return model
    }

    private func check<V: View>(_ view: V, _ name: String,
                                variants: [Snapshot.Variant] = [.light, .dark, .largestText]) {
        Snapshot.assert(Screen { view }, named: name, variants: variants, padding: 0)
    }

    func testANewDeviceAsksForTheServersAddress() {
        check(NewDeviceContent(model: newDevice(), back: {}), "NewDeviceAddress")
    }

    func testANewDeviceShowsItsCodeWhileItWaits() async {
        let model = newDevice()
        model.ask()
        while model.step == .asking { await Task.yield() }
        XCTAssertEqual(model.step, .waiting(HandSignIn.code))
        check(NewDeviceContent(model: model), "NewDeviceCode")
        model.stop()
    }

    func testANewDeviceThatWasNotLetInSaysSoAndCanAskAgain() async {
        let service = HandSignIn()
        service.refuses = true
        let model = newDevice(service)
        await model.ask().value
        XCTAssertEqual(model.step, .ended("This device was not let in."))
        check(NewDeviceContent(model: model), "NewDeviceNotLetIn", variants: [.light, .dark])
    }

    func testAnAddressThatIsNotSafeIsExplainedUnderTheField() async {
        let model = newDevice()
        model.address = "http://marcel.example.org"
        await model.ask().value
        check(NewDeviceContent(model: model, back: {}), "NewDeviceAddressNotSafe", variants: [.light])
    }

    func testTheDevices() async {
        check(DevicesContent(model: await devices(), back: {}) {}, "Devices")
    }

    /// "Sign out" beside a device is the pill of every small action in a row: VoiceOver reads which device, and a
    /// finger has the height it needs though the pill shows less.
    func testSignOutBesideADeviceIsAButtonThatSaysWhichAndIsHighEnoughToPress() async throws {
        let model = await devices()
        let found = VoiceOverTree.elements(of: Screen { DevicesContent(model: model, back: {}) {} })
        let signOut = try XCTUnwrap(found.first { $0.label == "Sign Ann's MacBook out" }, "\(found)")
        XCTAssertTrue(signOut.isButton)
        XCTAssertGreaterThanOrEqual(signOut.object.accessibilityFrame.height, PixelMetrics.minTapTarget)
        XCTAssertEqual(RowAction.pill, 30, "the pill itself is as on the Mac")
    }

    func testLettingADeviceInStartsWithItsCode() async {
        check(LetInContent(model: await devices(), back: {}), "LetInCode", variants: [.light, .dark])
    }

    func testAPhoneWithACameraCanScanTheCode() async {
        check(LetInContent(model: await devices(), back: {})
            .environment(\.codeScanner, CodeScanner { _ in AnyView(Color.clear) }), "LetInCodeWithCamera",
              variants: [.light])
    }

    func testBeforeTheYesTheMemberReadsWhichDeviceAsks() async {
        let model = await devices()
        await model.look(up: "WDJB-MJHT")
        check(LetInContent(model: model, back: {}), "LetInIsThisYou")
    }

    func testAWrongCodeShowsTheServersSentence() async {
        let model = await devices()
        model.typed = "BCDF-GHJK"
        await model.look(up: model.typed)
        check(LetInContent(model: model, back: {}), "LetInWrongCode", variants: [.light])
    }

    func testAfterTheYesItSaysTheDeviceIsLetIn() async {
        let model = await devices()
        await model.look(up: "WDJB-MJHT")
        await model.answer(letIn: true)
        check(LetInContent(model: model, back: {}), "LetInDone", variants: [.light])
    }

    /// "Your Marcel" has a row for the devices when the app can show them.
    func testYourMarcelHasARowForTheDevices() {
        let juno = Assistant(name: "Juno", tone: "warm", avatar: "axolotl")
        Snapshot.assert(Screen { YourMarcelContent(assistant: juno, needsYou: 0, devices: true, back: {}) { _ in } }
            .memberAvatar(juno.look), named: "YourMarcelWithDevices", variants: [.light, .dark], padding: 0)
        XCTAssertEqual(YourMarcelRow.rows(juno, needsYou: 0, devices: true).map(\.id),
                       [.lookAndName, .behaviour, .connections, .devices, .thisPhone])
        XCTAssertEqual(YourMarcelRow.rows(juno, needsYou: 0).map(\.id), [.lookAndName, .behaviour, .connections, .thisPhone])
        XCTAssertEqual(YourMarcelScreen.place(of: .devices), .devices)
    }

    func testWhenADeviceWasLastSeen() {
        let calendar = Calendar(identifier: .gregorian)
        let now = Date(timeIntervalSince1970: 1_800_000_000)
        let device = SignedInDevice(id: "d", name: "A Mac", kind: "mac", seenAt: now.addingTimeInterval(-90_000))
        XCTAssertTrue(DeviceRow.seen(device, now: now, calendar: calendar).hasPrefix("Last seen "))
        XCTAssertEqual(DeviceRow.seen(SignedInDevice(id: "d", name: "A Mac", kind: "mac", thisOne: true), now: now),
                       "This device")
        XCTAssertEqual(DeviceRow.seen(SignedInDevice(id: "d", name: "A Mac", kind: "mac"), now: now), "")
    }

    /// Two lines for a device, each short enough for a phone: whether Marcel can ask it now or when it was last
    /// seen, and what it lends.
    func testWhatADeviceLendsAndWhetherItIsOn() {
        let folders = ["list_files", "list_folders", "read_file", "search_files"]
        let now = Date(timeIntervalSince1970: 1_800_000_000)
        let mac = SignedInDevice(id: "d", name: "A Mac", kind: "mac", thisOne: true, on: true, offers: folders)
        XCTAssertEqual(DeviceRow.seen(mac), "This device · on now")
        XCTAssertEqual(DeviceRow.lends(mac), "Lends folders, read only")

        var off = mac
        off.on = false
        XCTAssertEqual(DeviceRow.seen(off), "This device · off now", "it lends something Marcel cannot ask for now")

        // Another device: on now, or when it was last seen, which says it is off.
        var other = SignedInDevice(id: "p", name: "A phone", kind: "iphone", seenAt: now.addingTimeInterval(-90_000),
                                   on: true, offers: ["where_am_i"])
        XCTAssertEqual(DeviceRow.seen(other, now: now), "On now")
        XCTAssertEqual(DeviceRow.lends(other), "Says where it is")
        other.on = false
        XCTAssertTrue(DeviceRow.seen(other, now: now).hasPrefix("Last seen "))
        XCTAssertFalse(DeviceRow.seen(other, now: now).contains("·"), "one short line")
        other.seenAt = nil
        XCTAssertEqual(DeviceRow.seen(other, now: now), "Off now")

        let plain = SignedInDevice(id: "p", name: "A phone", kind: "iphone", thisOne: true)
        XCTAssertEqual(DeviceRow.seen(plain), "This device", "a device that lends nothing and is off says no more")
        XCTAssertNil(DeviceRow.lends(plain))
        XCTAssertEqual(DeviceRow.seen(SignedInDevice(id: "p", name: "A phone", kind: "iphone", thisOne: true, on: true)),
                       "This device · on now")
    }

    func testTheCodeToScanIsDrawnWithHardEdges() throws {
        let picture = try XCTUnwrap(CodePicture.picture(of: HandSignIn.code.link))
        XCTAssertEqual(picture.width, picture.height)
        XCTAssertEqual(picture.width % 12, 0, "each square is twelve pixels wide")
        XCTAssertGreaterThan(picture.width, 250)
    }
}

/// A server that gives a code and then never an answer, or a no.
final class HandSignIn: SignInService, @unchecked Sendable {
    static let code = SignInCode(deviceCode: "example-device-code", userCode: "WDJB-MJHT",
                                 link: "https://marcel.example.org/sign-in?user_code=WDJB-MJHT", interval: 0.01)
    var refuses = false

    func ask(at server: URL, device: ThisDevice) async throws -> SignInCode { Self.code }

    func collect(_ code: SignInCode, at server: URL) async throws -> SignInWait {
        if refuses { throw SignInError.notLetIn }
        try await Task.sleep(for: .seconds(3600))
        return .pending
    }
}

final class HandDevices: DevicesClient, @unchecked Sendable {
    func devices() async throws -> [SignedInDevice] {
        // The phone says where it is and is on; the Mac lends folders and is off.
        [SignedInDevice(id: "dev_phone1", name: "Ann's iPhone", kind: "iphone", thisOne: true, on: true,
                        offers: ["where_am_i"]),
         SignedInDevice(id: "dev_mac1", name: "Ann's MacBook", kind: "mac",
                        seenAt: Date(timeIntervalSince1970: 1_767_528_000),
                        offers: ["list_files", "list_folders", "read_file", "search_files"])]
    }

    func signOut(_ id: String) async throws {}

    func waiting(with code: UserCode) async throws -> WaitingDevice {
        guard code.text == "WDJB-MJHT" else {
            throw DevicesError.said("No device is waiting with that code. Look at the code on the new device again; "
                + "it works for ten minutes.")
        }
        return WaitingDevice(name: "Ann's Mac mini", kind: "mac")
    }

    func answer(_ code: UserCode, letIn: Bool) async throws {}
}

final class HandTokens: TokenStore, @unchecked Sendable {
    func token() throws -> String? { nil }
    func save(_ token: String) throws {}
    func delete() throws {}
}

final class HandBackends: PairedBackendStore, @unchecked Sendable {
    func load() -> PairedBackend? { nil }
    func save(_ backend: PairedBackend) throws {}
    func clear() {}
}
