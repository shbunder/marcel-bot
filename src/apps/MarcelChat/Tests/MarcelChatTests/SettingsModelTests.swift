import MarcelCore
import XCTest
@testable import MarcelChat

/// The settings' server, by hand: it keeps files, counts versions, and can be told to refuse.
final class FakeSettings: SettingsClient, @unchecked Sendable {
    private let lock = NSLock()
    private var names: [String] = []
    private var kept: [String: SettingsFile] = [:]
    private var failure: (any Error)?
    private var saveFailure: (any Error)?
    private var asked: [String] = []
    private var sent: [(file: String, changes: [String: SettingValue], version: Int)] = []
    private var slow: Duration = .zero

    var files_: [String] {
        get { lock.withLock { names } }
        set { lock.withLock { names = newValue } }
    }
    /// Every request fails with this.
    var fails: (any Error)? {
        get { lock.withLock { failure } }
        set { lock.withLock { failure = newValue } }
    }
    /// Only a save fails with this, once.
    var nextSaveFails: (any Error)? {
        get { lock.withLock { saveFailure } }
        set { lock.withLock { saveFailure = newValue } }
    }
    /// How long a save takes: long enough for a second one to come meanwhile.
    var takes: Duration {
        get { lock.withLock { slow } }
        set { lock.withLock { slow = newValue } }
    }
    var askedFor: [String] { lock.withLock { asked } }
    var changes: [(file: String, changes: [String: SettingValue], version: Int)] { lock.withLock { sent } }

    func put(_ file: SettingsFile) { lock.withLock { kept[file.name] = file } }
    func has(_ name: String) -> SettingsFile? { lock.withLock { kept[name] } }

    /// Somebody else saves a value: the version goes up, as on the server.
    func elsewhere(_ key: String, is value: SettingValue, in name: String) {
        lock.withLock {
            guard var file = kept[name], let at = file.settings.firstIndex(where: { $0.key == key }) else { return }
            file.settings[at].value = value
            file.settings[at].changed = value != file.settings[at].normal
            file.version += 1
            kept[name] = file
        }
    }

    func files() async throws -> [String] {
        try lock.withLock {
            asked.append("files")
            if let failure { throw failure }
            return names
        }
    }

    func file(_ name: String) async throws -> SettingsFile {
        try lock.withLock {
            asked.append(name)
            if let failure { throw failure }
            guard let file = kept[name] else { throw SettingsError.gone("There is no file of settings with that name.") }
            return file
        }
    }

    func change(_ changes: [String: SettingValue], in name: String, version: Int) async throws -> SettingsFile {
        try? await Task.sleep(for: takes)
        return try lock.withLock {
            sent.append((name, changes, version))
            if let failure { throw failure }
            if let once = saveFailure {
                saveFailure = nil
                throw once
            }
            guard var file = kept[name] else { throw SettingsError.gone("There is no file of settings with that name.") }
            guard file.version == version else {
                throw SettingsError.savedInBetween("Somebody saved these settings in between. Read them again.")
            }
            for (key, value) in changes {
                guard let at = file.settings.firstIndex(where: { $0.key == key }) else { continue }
                file.settings[at].value = value == .none ? file.settings[at].normal : value
                file.settings[at].changed = file.settings[at].value != file.settings[at].normal
            }
            file.version += 1
            kept[name] = file
            return file
        }
    }

    func write(_ text: String, to name: String, version: Int) async throws -> SettingsFile {
        try await file(name)
    }
}

/// The settings as a screen needs them: what there is, changed first, one change at a time, and nothing the member
/// gave thrown away.
@MainActor
final class SettingsModelTests: XCTestCase {
    private var client: FakeSettings!
    private var model: SettingsModel!

    private let mine = SettingsFile(name: "mine", version: 4, text: "{}", settings: [
        Setting(key: "look", says: "Light, dark, or the same as your device", value: .text("dark"), normal: .text("device"),
                changed: true, kind: .choice, choices: ["device", "light", "dark"]),
        Setting(key: "language", says: "The language Marcel writes in", value: .text("device"), normal: .text("device"),
                changed: false, kind: .choice, choices: ["device", "en", "nl"]),
        Setting(key: "marcel.name", says: "What your assistant is called", value: .text("Marcel"), normal: .text("Marcel"),
                changed: false, kind: .text),
        Setting(key: "marcel.tone", says: "How your assistant talks to you", value: .text("warm"), normal: .text("plain"),
                changed: true, kind: .choice, choices: ["plain", "warm", "playful"]),
    ])
    private let garden = SettingsFile(name: "projects/prj_garden", version: 2, text: "{}", settings: [
        Setting(key: "name", says: "What the project is called", value: .text("Garden"), normal: .text("Garden"),
                changed: false, kind: .text),
    ])
    private let family = SettingsFile(name: "family", version: 3, text: "{}", settings: [
        Setting(key: "accounts.home.has_key", says: "Whether the server has the key of \"home\"", value: .yesNo(true),
                normal: .yesNo(true), changed: false, kind: .yesNo, fixed: true),
    ])

    private var rememberedLook: String?

    override func setUp() async throws {
        client = FakeSettings()
        client.files_ = ["mine", "projects/prj_garden"]
        client.put(mine)
        client.put(garden)
        rememberedLook = nil
        model = SettingsModel(client: client, look: lookMemory)
    }

    private var lookMemory: SettingsModel.LookMemory {
        SettingsModel.LookMemory(read: { self.rememberedLook }, write: { self.rememberedLook = $0 })
    }

    // MARK: The look

    /// `look` is the one setting the app itself follows: light, dark, or as the device is.
    func testTheLookIsTheMembersOwnSettingAndFollowsTheDeviceUntilItIsKnown() async {
        XCTAssertEqual(model.look, "device")
        XCTAssertNil(SettingsModel.scheme(model.look), "as the device is")

        await model.reload()
        await model.open("mine")

        XCTAssertEqual(model.look, "dark")
        XCTAssertEqual(SettingsModel.scheme(model.look), .dark)
        XCTAssertEqual(SettingsModel.scheme("light"), .light)
        XCTAssertNil(SettingsModel.scheme("sepia"), "a look this version does not know: as the device is")

        await model.change("look", to: .text("light"), in: "mine")
        XCTAssertEqual(model.look, "light")
    }

    /// The app starts in the look it had, before the server has said anything.
    func testTheLookIsRememberedForTheNextStart() async {
        await model.reload()
        await model.open("mine")
        XCTAssertEqual(rememberedLook, "dark")

        let next = SettingsModel(client: client, look: lookMemory)
        XCTAssertEqual(next.look, "dark")
    }

    /// The member's own file is read as soon as the stream tells of it, also when "Settings" was never opened: the
    /// look is in it, and may have been changed on another device.
    func testTheMembersOwnFileIsReadWhenTheStreamTellsOfItSoTheLookIsRightWithoutOpeningSettings() async {
        await model.changed("mine", version: 4)

        XCTAssertEqual(model.look, "dark")
        XCTAssertEqual(model.files, ["mine", "projects/prj_garden"])

        client.elsewhere("look", is: .text("light"), in: "mine")
        await model.changed("mine", version: 5)
        XCTAssertEqual(model.look, "light")
    }

    // MARK: Reading

    func testTheFilesAreNamedAndAFileIsReadOnlyWhenItIsOpened() async {
        await model.reload()

        XCTAssertEqual(model.files, ["mine", "projects/prj_garden"])
        XCTAssertNil(model.file("mine"))
        XCTAssertEqual(client.askedFor, ["files"], "no file is read before it is shown")

        await model.open("mine")
        await model.open("mine")

        XCTAssertEqual(model.file("mine")?.version, 4)
        XCTAssertEqual(client.askedFor, ["files", "mine"], "read once")
    }

    func testWhatWasChangedStandsFirstAndTheRestKeepsTheServersOrder() async {
        await model.reload()
        await model.open("mine")

        XCTAssertEqual(model.shown("mine").map(\.key), ["look", "marcel.tone", "language", "marcel.name"])
        XCTAssertEqual(model.shown("not read"), [])
    }

    func testAListThatCannotBeReadSaysWhyInTheServersWordsAndKeepsWhatWasThere() async {
        await model.reload()
        let sentence = "Marcel cannot answer now: the family's AI accounts cannot be read on the server."
        client.fails = SettingsError.said(sentence)

        await model.reload()

        XCTAssertEqual(model.problem, sentence)
        XCTAssertEqual(model.files, ["mine", "projects/prj_garden"])

        client.fails = nil
        await model.reload()
        XCTAssertNil(model.problem)
    }

    func testAFileThatCannotBeReadSaysSoByThatFileAndAStoppedRequestSaysNothing() async {
        await model.reload()
        client.fails = SettingsError.outOfReach
        await model.open("mine")
        XCTAssertEqual(model.problem(of: "mine"), SettingsError.outOfReach.sentence)
        XCTAssertNil(model.problem, "the list itself was read")

        client.fails = URLError(.cancelled)
        await model.open("projects/prj_garden")
        XCTAssertNil(model.problem(of: "projects/prj_garden"))

        client.fails = SettingsError.signedOut
        await model.open("projects/prj_garden")
        XCTAssertTrue(model.signedOut)
    }

    // MARK: Changing

    func testAChangeIsSentWithTheVersionThatWasReadAndTheFileIsAsTheServerHasItAfter() async {
        await model.reload()
        await model.open("mine")

        let saved = await model.change("marcel.tone", to: .text("playful"), in: "mine")

        XCTAssertTrue(saved)
        XCTAssertEqual(client.changes.count, 1)
        XCTAssertEqual(client.changes.first?.changes, ["marcel.tone": .text("playful")])
        XCTAssertEqual(client.changes.first?.version, 4)
        XCTAssertEqual(model.file("mine")?.version, 5)
        XCTAssertEqual(model.file("mine")?.settings.first { $0.key == "marcel.tone" }?.value, .text("playful"))
        XCTAssertNil(model.kept("marcel.tone", in: "mine"))
    }

    func testBackToNormalSendsNothingAsItsValueAndTheSettingIsNoLongerAmongTheChanged() async {
        await model.reload()
        await model.open("mine")

        await model.change("look", to: .none, in: "mine")

        XCTAssertEqual(client.changes.first?.changes, ["look": SettingValue.none])
        XCTAssertEqual(model.shown("mine").map(\.key), ["marcel.tone", "look", "language", "marcel.name"])
    }

    func testASettingThatOnlyShowsHowThingsAreIsNeverSent() async {
        client.files_ = ["mine", "family"]
        client.put(family)
        await model.reload()
        await model.open("family")

        let saved = await model.change("accounts.home.has_key", to: .yesNo(false), in: "family")

        XCTAssertFalse(saved)
        XCTAssertEqual(client.changes.count, 0)
        let unknown = await model.change("no.such.key", to: .text("x"), in: "family")
        XCTAssertFalse(unknown)
        XCTAssertEqual(client.changes.count, 0)
    }

    func testAMistakeIsSaidBesideItsSettingInTheServersWordsAndWhatWasGivenIsKept() async {
        await model.reload()
        await model.open("mine")
        let says = #""Marcel!" has a sign a name cannot have."#
        client.nextSaveFails = SettingsError.mistakes([SettingsMistake(line: 0, key: "marcel.name", says: says)])

        let saved = await model.change("marcel.name", to: .text("Marcel!"), in: "mine")

        XCTAssertFalse(saved)
        XCTAssertEqual(model.mistake("marcel.name", in: "mine"), says)
        XCTAssertNil(model.mistake("look", in: "mine"))
        XCTAssertEqual(model.kept("marcel.name", in: "mine"), SettingsModel.Kept(mine: .text("Marcel!"), theirs: nil))
        XCTAssertEqual(model.file("mine")?.settings.first { $0.key == "marcel.name" }?.value, .text("Marcel"))

        // A better value: saved, and nothing is said any more.
        let again = await model.change("marcel.name", to: .text("Juno"), in: "mine")
        XCTAssertTrue(again)
        XCTAssertNil(model.mistake("marcel.name", in: "mine"))
        XCTAssertNil(model.kept("marcel.name", in: "mine"))
    }

    func testAMistakeAboutNoSettingOfTheFileIsStillSaid() async {
        await model.reload()
        await model.open("mine")
        client.nextSaveFails = SettingsError.mistakes([SettingsMistake(line: 0, key: nil, says: "This cannot be read.")])

        await model.change("marcel.name", to: .text("Juno"), in: "mine")

        XCTAssertEqual(model.mistakes(in: "mine").map(\.says), ["This cannot be read."])
        XCTAssertNil(model.mistake("marcel.name", in: "mine"))
    }

    /// Somebody saved in between. What the member gave is kept, what the server has now stands beside it, and the
    /// member chooses.
    func testSavedInBetweenKeepsWhatTheMemberGaveBesideWhatIsThereNow() async {
        await model.reload()
        await model.open("mine")
        client.elsewhere("marcel.name", is: .text("Otto"), in: "mine")

        let saved = await model.change("marcel.name", to: .text("Juno"), in: "mine")

        XCTAssertFalse(saved)
        XCTAssertEqual(model.kept("marcel.name", in: "mine"), SettingsModel.Kept(mine: .text("Juno"), theirs: .text("Otto")))
        XCTAssertEqual(model.problem(of: "mine"), "Somebody saved these settings in between. Read them again.")
        XCTAssertEqual(model.file("mine")?.version, 5, "the file was read again")
        XCTAssertEqual(model.file("mine")?.settings.first { $0.key == "marcel.name" }?.value, .text("Otto"))

        // The member keeps their own: sent again, with the version of now.
        let kept = await model.keepMine("marcel.name", in: "mine")

        XCTAssertTrue(kept)
        XCTAssertEqual(client.changes.last?.version, 5)
        XCTAssertEqual(client.has("mine")?.settings.first { $0.key == "marcel.name" }?.value, .text("Juno"))
        XCTAssertNil(model.kept("marcel.name", in: "mine"))
        XCTAssertNil(model.problem(of: "mine"))
    }

    func testLettingGoLeavesTheSettingAsTheServerHasIt() async {
        await model.reload()
        await model.open("mine")
        client.elsewhere("marcel.name", is: .text("Otto"), in: "mine")
        await model.change("marcel.name", to: .text("Juno"), in: "mine")

        model.letGo("marcel.name", in: "mine")

        XCTAssertNil(model.kept("marcel.name", in: "mine"))
        XCTAssertNil(model.problem(of: "mine"))
        XCTAssertEqual(client.has("mine")?.settings.first { $0.key == "marcel.name" }?.value, .text("Otto"))
        XCTAssertEqual(client.changes.count, 1, "nothing more was sent")
    }

    /// Somebody else gave this setting the same value meanwhile. The save is refused all the same, but there is
    /// nothing to choose between: the setting already is what the member wanted.
    func testSavedInBetweenWithTheSameValueThereNeedsNoChoice() async {
        await model.reload()
        await model.open("mine")
        client.elsewhere("marcel.name", is: .text("Juno"), in: "mine")

        await model.change("marcel.name", to: .text("Juno"), in: "mine")

        XCTAssertNil(model.kept("marcel.name", in: "mine"), "it is already what the member wanted")
        XCTAssertNil(model.problem(of: "mine"))
    }

    func testASecondChangeOfTheSameSettingWhileOneIsOnItsWayDoesNothing() async throws {
        await model.reload()
        await model.open("mine")
        client.takes = .milliseconds(200)

        let model = try XCTUnwrap(self.model)
        let first = Task { await model.change("marcel.tone", to: .text("playful"), in: "mine") }
        try? await Task.sleep(for: .milliseconds(50))
        XCTAssertTrue(model.isSaving("marcel.tone", in: "mine"))
        let second = await model.change("marcel.tone", to: .text("plain"), in: "mine")
        let done = await first.value

        XCTAssertTrue(done)
        XCTAssertFalse(second)
        XCTAssertEqual(client.changes.count, 1)
        XCTAssertFalse(model.isSaving("marcel.tone", in: "mine"))
    }

    func testASaveThatDidNotArriveKeepsWhatWasGivenAndSaysWhy() async {
        await model.reload()
        await model.open("mine")
        client.nextSaveFails = SettingsError.outOfReach

        await model.change("marcel.name", to: .text("Juno"), in: "mine")

        XCTAssertEqual(model.kept("marcel.name", in: "mine")?.mine, .text("Juno"))
        XCTAssertEqual(model.problem(of: "mine"), SettingsError.outOfReach.sentence)

        let again = await model.keepMine("marcel.name", in: "mine")
        XCTAssertTrue(again)
        XCTAssertNil(model.problem(of: "mine"))
    }

    // MARK: The stream

    func testAFileAtAnotherVersionIsReadAgainAndOneAtTheSameVersionIsNot() async {
        await model.reload()
        await model.open("mine")
        client.elsewhere("look", is: .text("light"), in: "mine")

        await model.changed("mine", version: 4)
        XCTAssertEqual(client.askedFor, ["files", "mine"], "the version the app has: nothing to read")

        await model.changed("mine", version: 5)
        XCTAssertEqual(model.file("mine")?.settings.first { $0.key == "look" }?.value, .text("light"))

        // A file that was never opened is not read because it changed.
        await model.changed("projects/prj_garden", version: 9)
        XCTAssertNil(model.file("projects/prj_garden"))
    }

    /// Somebody became a parent: the stream tells of `family`, which this member did not have before.
    func testAFileThatIsNewToTheMemberMakesTheListBeReadAgain() async {
        await model.reload()
        client.files_ = ["mine", "family", "projects/prj_garden"]
        client.put(family)

        await model.changed("family", version: 3)

        XCTAssertEqual(model.files, ["mine", "family", "projects/prj_garden"])
    }

    func testAFileTheServerNoLongerNamesIsGone() async {
        client.files_ = ["mine", "family", "projects/prj_garden"]
        client.put(family)
        await model.reload()
        await model.open("family")
        await model.open("projects/prj_garden")

        // No parent any more, and the project was deleted.
        client.files_ = ["mine"]
        await model.reload()

        XCTAssertEqual(model.files, ["mine"])
        XCTAssertNil(model.file("family"))
        XCTAssertNil(model.file("projects/prj_garden"))
    }

    func testAProjectThatChangedHasItsFileReadAgainWhenItWasOpen() async {
        await model.reload()
        await model.open("projects/prj_garden")
        client.elsewhere("name", is: .text("Terrace"), in: "projects/prj_garden")

        model.heard(.projectChanged("prj_garden", 7))
        await until { self.model.file("projects/prj_garden")?.version == 3 }

        XCTAssertEqual(model.file("projects/prj_garden")?.settings.first?.value, .text("Terrace"))
        XCTAssertEqual(SettingsModel.file(ofProject: "prj_garden"), "projects/prj_garden")
    }

    func testWhatWasKeptAndIsNowTheFilesOwnValueNeedsNoChoiceAnyMore() async {
        await model.reload()
        await model.open("mine")
        client.nextSaveFails = SettingsError.outOfReach
        await model.change("marcel.name", to: .text("Juno"), in: "mine")
        XCTAssertNotNil(model.kept("marcel.name", in: "mine"))

        // The save did arrive after all, or the member typed the same on another device.
        client.elsewhere("marcel.name", is: .text("Juno"), in: "mine")
        await model.changed("mine", version: 5)

        XCTAssertNil(model.kept("marcel.name", in: "mine"))
    }

    // MARK: What the rest of the app is told

    /// Marcel's name and tone have one value, whichever door changed them. Saved here, the conversation must show
    /// them; so the model says which setting of which file was saved.
    func testASavedSettingIsToldWithItsFileAndAFailedOneIsNot() async {
        var saved: [String] = []
        model.saved = { saved.append($0 + " " + $1) }
        await model.reload()
        await model.open("mine")

        await model.change("marcel.tone", to: .text("playful"), in: "mine")
        client.nextSaveFails = SettingsError.outOfReach
        await model.change("marcel.name", to: .text("Juno"), in: "mine")

        XCTAssertEqual(saved, ["mine marcel.tone"])
    }

    /// The stream tells the version of a file when it opens and whenever it moves. Only a version that moved, and not
    /// by a save of this device, is a change from elsewhere.
    func testAFileThatMovedElsewhereIsToldOnceAndTheFirstWordOfTheStreamAndAnOwnSaveAreNot() async {
        var moved: [String] = []
        model.changedElsewhere = { moved.append($0) }
        await model.reload()

        // The stream opens: the version as it is. Nothing moved.
        await model.changed("mine", version: 4)
        XCTAssertEqual(moved, [])

        // Saved on another device.
        client.elsewhere("marcel.name", is: .text("Otto"), in: "mine")
        await model.changed("mine", version: 5)
        await model.changed("mine", version: 5)
        XCTAssertEqual(moved, ["mine"])

        // Saved here: the stream then tells the version this device made itself.
        await model.open("mine")
        await model.change("marcel.tone", to: .text("playful"), in: "mine")
        await model.changed("mine", version: 6)
        XCTAssertEqual(moved, ["mine"])
    }

    private func until(_ done: @escaping @MainActor () -> Bool) async {
        for _ in 0..<200 where !done() { try? await Task.sleep(for: .milliseconds(10)) }
    }
}
