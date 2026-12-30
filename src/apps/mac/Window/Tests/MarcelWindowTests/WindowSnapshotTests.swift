import AvatarKit
import MarcelChat
import MarcelCore
import SwiftUI
import XCTest
@testable import MarcelWindow

/// The window as it looks, in light and dark: with every part, with a part folded away, and with a conversation.
@MainActor
final class WindowSnapshotTests: XCTestCase {
    static let size = CGSize(width: 1180, height: 720)
    static let app = ThisApp(name: "Marcel Sample", version: "1.0 (a1b2c3d)", server: URL(string: "http://127.0.0.1:1"))

    private func model(list: Bool = true, talk: Bool = true) -> WindowModel {
        let window = WindowModel(marcel: .marcel(name: "Marcel"), memory: Remembered())
        if !list { window.foldList() }
        if !talk { window.foldTalk() }
        return window
    }

    func testNotSignedIn() {
        Snapshot.assert(MarcelWindow(model: model(), talk: .notSignedIn, app: Self.app),
                        named: "NotSignedIn", size: Self.size)
    }

    func testTheListFoldedAway() {
        Snapshot.assert(MarcelWindow(model: model(list: false), talk: .notSignedIn, app: Self.app),
                        named: "ListFolded", size: Self.size)
    }

    func testTheTalkFoldedAway() {
        Snapshot.assert(MarcelWindow(model: model(talk: false), talk: .notSignedIn, app: Self.app),
                        named: "TalkFolded", size: Self.size)
    }

    func testBothFoldedAway() {
        Snapshot.assert(MarcelWindow(model: model(list: false, talk: false), talk: .notSignedIn, app: Self.app),
                        named: "BothFolded", size: Self.size, variants: [.light])
    }

    /// The talk is the iPhone's own conversation screen: the animal on top, the messages, the message box.
    func testAConversationInTheTalk() {
        let asked = Date(timeIntervalSince1970: 1_800_000_000)
        Snapshot.assert(MarcelWindow(model: model(), talk: WindowStart.demo(asked: asked).talk, app: Self.app),
                        named: "Conversation", size: Self.size)
    }

    func testAtItsSmallestSizeEveryPartStillShows() {
        Snapshot.assert(MarcelWindow(model: model(), talk: .notSignedIn, app: Self.app),
                        named: "Smallest", size: MarcelWindow.smallest, variants: [.light])
    }
}
