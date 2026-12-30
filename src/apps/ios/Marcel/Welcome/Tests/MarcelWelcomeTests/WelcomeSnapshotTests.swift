import SwiftUI
import XCTest

@testable import MarcelWelcome

@MainActor
final class WelcomeSnapshotTests: XCTestCase {
    func testTheWelcomeScreen() {
        Snapshot.assert(WelcomeView { _ in }.environment(\.welcomeStill, true), named: "Welcome", padding: 0)
    }

    /// A member who uses Marcel on another device already can sign in with a code that device lets in.
    func testTheWelcomeScreenWithSigningInWithAnotherDevice() {
        var opened = 0
        let view = WelcomeView(another: { opened += 1 }) { _ in }.environment(\.welcomeStill, true)
        Snapshot.assert(view, named: "WelcomeWithAnotherDevice", variants: [.light, .dark], padding: 0)
        let labels = VoiceOverTree.elements(of: view).map(\.label)
        XCTAssertTrue(labels.contains("Sign in with another device"), "\(labels)")
        XCTAssertFalse(VoiceOverTree.elements(of: WelcomeView { _ in }.environment(\.welcomeStill, true))
            .map(\.label).contains("Sign in with another device"), "no such way where the app gives none")
        XCTAssertEqual(opened, 0)
    }

    func testTheCamera() {
        let flow = WelcomeFlow { _ in }
        flow.scan()
        Snapshot.assert(WelcomeView(flow: flow).environment(\.welcomeStill, true), named: "WelcomeScan",
                        variants: [.light, .dark], padding: 0)
    }

    func testThePastedLinkThatNoLongerWorks() {
        let flow = WelcomeFlow { _ in }
        flow.step = .paste
        flow.pasted = "https://marcel.example/pair#old"
        flow.problem = "This link no longer works. Ask for a new one."
        Snapshot.assert(WelcomeView(flow: flow).environment(\.welcomeStill, true), named: "WelcomePaste",
                        variants: [.light, .dark], padding: 0)
    }

    /// After Marcel's server refused this phone (MAR-205): the welcome screen says why.
    func testTheWelcomeScreenAfterARefusal() {
        Snapshot.assert(WelcomeView(note: WelcomeView.noLongerConnected) { _ in }.environment(\.welcomeStill, true),
                        named: "WelcomeNoLongerConnected", variants: [.light, .dark], padding: 0)
    }

    func testTheLock() {
        let lock = AppLock(authenticator: FakeAuthenticator(), now: { 0 },
                           defaults: UserDefaults(suiteName: "welcome-lock-snapshot")!)
        Snapshot.assert(LockView(lock: lock).frame(height: 600).environment(\.welcomeStill, true), named: "Locked",
                        padding: 0)
    }
}
