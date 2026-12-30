import AvatarKit
import SwiftUI
import AppKit
import XCTest
@testable import MarcelWindow

/// What the window remembers, in memory.
final class Remembered: WindowMemory, @unchecked Sendable {
    var kept: [String: Bool]

    init(_ kept: [String: Bool] = [:]) { self.kept = kept }

    func remembered(_ key: String) -> Bool? { kept[key] }
    func remember(_ value: Bool, _ key: String) { kept[key] = value }
}

@MainActor
final class WindowModelTests: XCTestCase {
    private func model(_ memory: Remembered = Remembered()) -> WindowModel {
        WindowModel(marcel: .marcel(name: "Marcel"), memory: memory)
    }

    func testTheStripHoldsOnlyMarcelAndItIsChosen() {
        let window = model()
        XCTAssertEqual(window.places.map(\.name), ["Marcel"])
        XCTAssertEqual(window.place.id, "marcel")
        XCTAssertEqual(window.pages, [.thisMac])
        XCTAssertEqual(window.page, .thisMac)
    }

    func testAMacThatIsSignedInAlsoListsItsLentFoldersAndItsDevices() {
        let window = model()
        window.signedIn = true
        XCTAssertEqual(window.pages, [.thisMac, .lentFolders, .devices, .settings])
        window.open(.lentFolders)
        XCTAssertEqual(window.page, .lentFolders)
        window.open(.devices)
        XCTAssertEqual(window.page, .devices)
    }

    func testSignedOutAgainItIsBackAtThisMacWithNothingLeftOpen() {
        let window = model()
        window.signedIn = true
        window.open(.devices)
        window.lettingIn = true
        window.signedIn = false
        XCTAssertEqual(window.pages, [.thisMac])
        XCTAssertEqual(window.page, .thisMac)
        XCTAssertFalse(window.lettingIn)
    }

    func testAMacThatIsNotSignedInHasNoPageForLentFolders() {
        let window = model()
        window.open(.lentFolders)
        XCTAssertEqual(window.page, .thisMac)
        window.signedIn = true
        window.open(.lentFolders)
        window.signedIn = false
        XCTAssertEqual(window.page, .thisMac)
    }

    // MARK: Projects in the strip

    private let garden = Place(id: "prj_garden", name: "Garden", avatar: .forCode("frog"))
    private let taxes = Place(id: "prj_taxes", name: "Taxes 2026", avatar: .forCode("owl"))

    func testEachProjectIsAPlaceInTheStripAfterMarcel() {
        let window = model()
        window.signedIn = true
        window.show([garden, taxes])
        XCTAssertEqual(window.places.map(\.name), ["Marcel", "Garden", "Taxes 2026"])
        XCTAssertEqual(window.place.id, "marcel", "Marcel stays the chosen one")
        XCTAssertFalse(window.showsAProject)
    }

    func testAChosenProjectHasItsOwnListAndMarcelHasItsOwnAgain() {
        let window = model()
        window.signedIn = true
        window.show([garden])
        window.open(.devices)
        window.lettingIn = true

        window.choose("prj_garden")

        XCTAssertTrue(window.showsAProject)
        XCTAssertEqual(window.pages, [.about])
        XCTAssertEqual(window.page, .about)
        XCTAssertFalse(window.lettingIn)
        window.open(.devices)
        XCTAssertEqual(window.page, .about, "Marcel's pages are not a project's")

        window.choose("marcel")
        XCTAssertEqual(window.pages, [.thisMac, .lentFolders, .devices, .settings])
        XCTAssertEqual(window.page, .thisMac)
    }

    func testAProjectThatIsGoneLeavesTheStripAndMarcelIsChosen() {
        let window = model()
        window.signedIn = true
        window.show([garden, taxes])
        window.choose("prj_taxes")

        window.show([garden])

        XCTAssertEqual(window.places.map(\.id), ["marcel", "prj_garden"])
        XCTAssertEqual(window.place.id, "marcel")
        XCTAssertEqual(window.page, .thisMac)
    }

    func testAProjectThatChangedKeepsItsPlaceAndStaysChosen() {
        let window = model()
        window.signedIn = true
        window.show([garden, taxes])
        window.choose("prj_garden")
        var renamed = garden
        renamed.name = "Garden 2027"

        window.show([renamed, taxes])

        XCTAssertEqual(window.place.name, "Garden 2027")
        XCTAssertEqual(window.page, .about)
    }

    func testAMacThatIsSignedOutHasNoProjectsInItsStrip() {
        let window = model()
        window.signedIn = true
        window.show([garden])
        window.choose("prj_garden")

        window.signedIn = false

        XCTAssertEqual(window.places.map(\.id), ["marcel"])
        XCTAssertEqual(window.page, .thisMac)
    }

    // MARK: Making a project

    func testThePlusStartsAProjectAndChoosingAPlaceLeavesIt() {
        let window = model()
        window.startProject()
        XCTAssertFalse(window.making, "a Mac that is not signed in makes no project")

        window.signedIn = true
        window.show([garden])
        window.startProject()
        XCTAssertTrue(window.making)
        XCTAssertEqual(window.pages, [.newProject])
        XCTAssertEqual(window.page, .newProject)
        XCTAssertFalse(window.showsAProject)

        window.choose("prj_garden")
        XCTAssertFalse(window.making)
        XCTAssertEqual(window.page, .about)

        window.startProject()
        window.choose("marcel")
        XCTAssertFalse(window.making)
        XCTAssertEqual(window.page, .thisMac)
    }

    // MARK: The field on top

    /// Words in the field on top put what was found in the middle. Going somewhere, by the strip, the list or the
    /// plus, empties the field: the member asked for that place. A Mac that is not signed in finds nothing.
    func testWhatTheFieldOnTopFoundShowsUntilTheMemberGoesSomewhere() {
        let window = WindowModel(marcel: .marcel(name: "Marcel"), memory: Remembered())
        window.finding = "tone"
        XCTAssertFalse(window.isFinding, "not signed in: no settings to find")

        window.signedIn = true
        window.show([Place(id: "prj_garden", name: "Garden", avatar: .standIn)])
        XCTAssertTrue(window.isFinding)
        window.finding = "   "
        XCTAssertFalse(window.isFinding)

        window.finding = "tone"
        window.open(.settings)
        XCTAssertEqual(window.finding, "")
        window.finding = "tone"
        window.choose("prj_garden")
        XCTAssertEqual(window.finding, "")
        window.finding = "tone"
        window.startProject()
        XCTAssertEqual(window.finding, "")

        window.finding = "tone"
        window.signedIn = false
        XCTAssertEqual(window.finding, "", "not kept for whoever signs in next")
    }

    func testAProjectThatWasMadeIsInTheStripAndChosen() {
        let window = model()
        window.signedIn = true
        window.show([garden])
        window.startProject()

        window.made(taxes, among: [garden])

        XCTAssertFalse(window.making)
        XCTAssertEqual(window.places.map(\.id), ["marcel", "prj_garden", "prj_taxes"])
        XCTAssertEqual(window.place.id, "prj_taxes")
        XCTAssertEqual(window.page, .about)
    }

    func testAProjectThatGoesAwayElsewhereDoesNotEndTheOneBeingMade() {
        let window = model()
        window.signedIn = true
        window.show([garden, taxes])
        window.choose("prj_taxes")
        window.startProject()

        window.show([garden])

        XCTAssertTrue(window.making)
        XCTAssertEqual(window.page, .newProject)
    }

    func testSignedOutNoProjectIsBeingMade() {
        let window = model()
        window.signedIn = true
        window.startProject()
        window.signedIn = false
        XCTAssertFalse(window.making)
        XCTAssertEqual(window.page, .thisMac)
    }

    func testAPageThatIsNotInTheListCannotBeOpened() {
        let window = model()
        window.open(.devices)
        XCTAssertEqual(window.page, .thisMac)
    }

    func testOpeningAPageLeavesLettingADeviceIn() {
        let window = model()
        window.signedIn = true
        window.open(.devices)
        window.lettingIn = true
        window.open(.devices)
        XCTAssertFalse(window.lettingIn)
    }

    func testANewWindowShowsEveryPart() {
        let window = model()
        XCTAssertTrue(window.showsList)
        XCTAssertTrue(window.showsTalk)
    }

    func testTheListAndTheTalkFoldAwayEachByItself() {
        let window = model()
        window.foldList()
        XCTAssertFalse(window.showsList)
        XCTAssertTrue(window.showsTalk)
        window.foldTalk()
        XCTAssertFalse(window.showsTalk)
        window.foldList()
        XCTAssertTrue(window.showsList)
        XCTAssertFalse(window.showsTalk)
    }

    func testWhatWasFoldedAwayStaysSoAtTheNextStart() {
        let memory = Remembered()
        model(memory).foldTalk()
        let next = model(memory)
        XCTAssertTrue(next.showsList)
        XCTAssertFalse(next.showsTalk)
        next.foldList()
        XCTAssertFalse(model(memory).showsList)
    }

    func testAPlaceThatIsNotInTheStripCannotBeChosen() {
        let window = model()
        window.choose("prj_garden")
        XCTAssertEqual(window.chosen, "marcel")
        window.choose("marcel")
        XCTAssertEqual(window.chosen, "marcel")
    }

    func testAPlaceTakesAnAvatarOfTheMembersOwnAsWellAsAReadyMadeOne() throws {
        let duck = try XCTUnwrap(AvatarLook(code: "duck"))
        XCTAssertEqual(Place.marcel(name: "Juno", avatar: duck).avatar, duck)
        let own = AvatarLook.read(recipeJSON: "{}")
        XCTAssertEqual(Place(id: "prj_garden", name: "Moss", avatar: own).avatar, own)
    }

    func testTheKeysAreCommandBAndOptionCommandB() {
        XCTAssertEqual(Fold.list.shortcut, KeyboardShortcut("b", modifiers: .command))
        XCTAssertEqual(Fold.talk.shortcut, KeyboardShortcut("b", modifiers: [.command, .option]))
    }

    func testTheButtonAndTheMenuSayWhatPressingDoesNow() {
        XCTAssertEqual(Fold.list.title(shown: true), "Hide the list")
        XCTAssertEqual(Fold.list.title(shown: false), "Show the list")
        XCTAssertEqual(Fold.talk.title(shown: true), "Hide the conversation")
        XCTAssertEqual(Fold.talk.title(shown: false), "Show the conversation")
    }
}

final class ThisAppTests: XCTestCase {
    func testItReadsWhatTheBuildWrote() {
        let app = ThisApp(info: ["CFBundleDisplayName": "Marcel Sample", "CFBundleShortVersionString": "1.0",
                                 "MarcelBuiltFrom": "a1b2c3d", "MarcelServerAddress": "http://127.0.0.1:1"])
        XCTAssertEqual(app.name, "Marcel Sample")
        XCTAssertEqual(app.version, "1.0 (a1b2c3d)")
        XCTAssertEqual(app.server, URL(string: "http://127.0.0.1:1"))
    }

    func testWhatTheBuildDidNotFillInCountsAsNotGiven() {
        let app = ThisApp(info: ["CFBundleName": "Marcel Sample", "MarcelBuiltFrom": "$(MARCEL_BUILT_FROM)",
                                 "MarcelServerAddress": "$(MARCEL_SERVER_ADDRESS)"])
        XCTAssertEqual(app.name, "Marcel Sample")
        XCTAssertEqual(app.version, "")
        XCTAssertNil(app.server)
    }

    func testWithoutAnInfoPlistItIsMarcelWithNoServer() {
        XCTAssertEqual(ThisApp(info: nil), ThisApp(name: "Marcel", version: "", server: nil))
    }

    func testAnAddressThatIsNoAddressIsNoServer() {
        XCTAssertNil(ThisApp(info: ["MarcelServerAddress": "not an address"]).server)
        XCTAssertNil(ThisApp(info: ["MarcelServerAddress": 7521]).server)
    }
}

/// The file of settings is typed as it is saved: a quote stays a straight quote.
@MainActor
final class PlainTextEditorTests: XCTestCase {
    /// macOS likes to make typed quotes curly, two hyphens a dash, and "(c)" a sign. In a file of settings each of
    /// those is a mistake the member did not make.
    func testWhatIsTypedInTheFileIsLeftAsItIsTyped() {
        let view = NSTextView()
        // As a text view comes when the system's own settings are on.
        view.isAutomaticQuoteSubstitutionEnabled = true
        view.isAutomaticDashSubstitutionEnabled = true
        view.isAutomaticTextReplacementEnabled = true
        view.isAutomaticSpellingCorrectionEnabled = true
        view.isRichText = true

        PlainTextEditor.asTyped(view)

        XCTAssertFalse(view.isAutomaticQuoteSubstitutionEnabled, "a quote must stay a straight quote")
        XCTAssertFalse(view.isAutomaticDashSubstitutionEnabled)
        XCTAssertFalse(view.isAutomaticTextReplacementEnabled)
        XCTAssertFalse(view.isAutomaticSpellingCorrectionEnabled)
        XCTAssertFalse(view.isContinuousSpellCheckingEnabled)
        XCTAssertFalse(view.isRichText, "pasted text comes in as plain text")
        XCTAssertEqual(view.font?.isFixedPitch, true, "the columns of the file line up")
    }
}
