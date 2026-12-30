import AvatarKit
import LentFolders
import MarcelChat
import MarcelCore
import SwiftUI
import XCTest
@testable import MarcelWindow

/// The window as it looks, in light and dark: not signed in, signing in with a code, signed in with a conversation,
/// the devices, letting a new device in, and with a part folded away.
@MainActor
final class WindowSnapshotTests: XCTestCase {
    static let size = CGSize(width: 1180, height: 720)
    static let app = ThisApp(name: "Marcel Sample", version: "1.0 (a1b2c3d)", server: URL(string: "http://127.0.0.1:1"))
    /// A day that is past: on the day itself the window would say "Today", and the pictures would differ.
    static let asked = Date(timeIntervalSince1970: 1_768_478_400)

    private func model(list: Bool = true, talk: Bool = true) -> WindowModel {
        let window = WindowModel(marcel: .marcel(name: "Marcel"), memory: Remembered())
        if !list { window.foldList() }
        if !talk { window.foldTalk() }
        return window
    }

    /// A Mac that is not signed in, with nothing kept anywhere.
    private func notSignedIn() -> PhoneModel {
        let pairing = Pairing(service: BackendPairingService(), tokens: OnlyUntilTheAppCloses(), backends: DemoBackends())
        return PhoneModel(pairing: pairing, unsent: MemoryUnsentStore(), transport: { _ in CannedTransport() },
                          connections: { _ in fatalError("not signed in") }, assistant: { _ in fatalError("not signed in") })
    }

    /// A Mac that is signed in, with its conversation loaded: a picture never shows it half there.
    private func signedIn() async -> PhoneModel {
        let phone = WindowStart.demo(asked: Self.asked).phone
        await phone.member?.chat.reload()
        return phone
    }

    private func window(_ model: WindowModel, _ phone: PhoneModel, newDevice: NewDeviceModel? = nil,
                        lending: LentFoldersModel? = nil) -> MarcelWindow {
        MarcelWindow(model: model, phone: phone,
                     lending: lending ?? LentFoldersModel(store: MadeUpFolders(), pretending: .on), app: Self.app,
                     signIn: NeverAnswers(), newDevice: newDevice)
    }

    func testNotSignedIn() {
        Snapshot.assert(window(model(), notSignedIn()), named: "NotSignedIn", size: Self.size)
    }

    /// The code a Mac shows while it waits for the yes on a device that is signed in.
    func testWaitingWithItsCode() async {
        let phone = notSignedIn()
        let newDevice = phone.newDevice(address: "http://127.0.0.1:1", service: NeverAnswers())
        newDevice.ask()
        while newDevice.step == .asking { await Task.yield() }
        XCTAssertEqual(newDevice.step, .waiting(NeverAnswers.code))
        Snapshot.assert(window(model(), phone, newDevice: newDevice), named: "WaitingWithItsCode", size: Self.size)
        newDevice.stop()
    }

    /// Signed in: the talk is the iPhone's own conversation screen, the animal on top, the messages, the message box.
    func testSignedInWithAConversation() async {
        let phone = await signedIn()
        XCTAssertEqual(phone.member?.chat.messages.count, 2)
        Snapshot.assert(window(model(), phone), named: "Conversation", size: Self.size)
    }

    func testTheDevices() async throws {
        let phone = await signedIn()
        let window = model()
        window.signedIn = true
        window.open(.devices)
        await phone.member?.devices.load()
        XCTAssertEqual(phone.member?.devices.devices?.count, 2)
        Snapshot.assert(self.window(window, phone), named: "Devices", size: Self.size)
    }

    /// The folders this Mac lends: each with "Read only", its place, and the button that takes it back.
    func testTheLentFolders() async {
        let phone = await signedIn()
        let window = model()
        Snapshot.assert(self.window(window, phone), named: "LentFolders", size: Self.size,
                        before: { window.signedIn = true; window.open(.lentFolders) })
    }

    func testNoFolderLent() async {
        let phone = await signedIn()
        let window = model()
        let lending = LentFoldersModel(store: MadeUpFolders([]), pretending: .on)
        Snapshot.assert(self.window(window, phone, lending: lending), named: "LentFoldersNone", size: Self.size,
                        variants: [.light], before: { window.signedIn = true; window.open(.lentFolders) })
    }

    /// A folder that cannot be found says so, a folder that was refused says why, and so does a Mac out of reach.
    func testALentFolderThatCannotBeFoundAndOneThatWasRefused() {
        let lent: [LentFolderStore.Lent] = [
            .init(id: "fld_garden", name: "Garden plans", path: "/Users/sam/Documents/Garden plans", isThere: true),
            .init(id: "fld_photos", name: "Photos 2025", path: "/Volumes/Backup/Photos 2025", isThere: false),
        ]
        let page = LentFoldersContent(lent: lent, reach: .off, problem: LendRefused.holdsSecrets.sentence, lend: {},
                                      takeBack: { _ in }, home: "/Users/sam")
            .padding(28)
            .frame(width: 520, alignment: .leading)
            .background(WindowLook.sheet(.light))
        Snapshot.assert(page, named: "LentFoldersProblems", size: CGSize(width: 576, height: 560), variants: [.light])
    }

    /// The member reads which device asks, with its code, before they say yes.
    func testLettingANewDeviceIn() async throws {
        let phone = await signedIn()
        let devices = try XCTUnwrap(phone.member?.devices)
        let window = model()
        window.signedIn = true
        window.open(.devices)
        await devices.load()
        Snapshot.assert(self.window(window, phone), named: "LetInCode", size: Self.size, variants: [.light],
                        before: { window.lettingIn = true })
        await devices.look(up: "WDJB-MJHT")
        XCTAssertEqual(devices.letIn, .asks(UserCode("WDJB-MJHT")!, WaitingDevice(name: "Mac mini", kind: "mac")))
        Snapshot.assert(self.window(window, phone), named: "LetInIsThisYou", size: Self.size,
                        before: { window.lettingIn = true })
    }

    func testTheListFoldedAway() {
        Snapshot.assert(window(model(list: false), notSignedIn()), named: "ListFolded", size: Self.size)
    }

    func testTheTalkFoldedAway() {
        Snapshot.assert(window(model(talk: false), notSignedIn()), named: "TalkFolded", size: Self.size)
    }

    func testBothFoldedAway() {
        Snapshot.assert(window(model(list: false, talk: false), notSignedIn()), named: "BothFolded", size: Self.size,
                        variants: [.light])
    }

    func testAtItsSmallestSizeEveryPartStillShows() {
        Snapshot.assert(window(model(), notSignedIn()), named: "Smallest", size: MarcelWindow.smallest,
                        variants: [.light])
    }
}

/// A server that gives a code and then never an answer: the Mac stays where it shows the code.
struct NeverAnswers: SignInService {
    static let code = SignInCode(deviceCode: "example-device-code", userCode: "WDJB-MJHT",
                                 link: "https://marcel.example.org/sign-in?user_code=WDJB-MJHT")

    func ask(at server: URL, device: ThisDevice) async throws -> SignInCode { Self.code }
    func collect(_ code: SignInCode, at server: URL) async throws -> SignInWait { .pending }
}
