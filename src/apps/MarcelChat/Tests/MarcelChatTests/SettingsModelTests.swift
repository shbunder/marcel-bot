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
    private var restless = false
    private var stale: SettingsFile?

    /// Somebody else saves another setting of the file every time it is read: every save from here comes too late.
    var movesOnEveryRead: Bool {
        get { lock.withLock { restless } }
        set { lock.withLock { restless = newValue } }
    }
    /// The next read of a file gives this older answer, once: one that was on its way before a save.
    var nextReadGives: SettingsFile? {
        get { lock.withLock { stale } }
        set { lock.withLock { stale = newValue } }
    }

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
            if let late = stale, late.name == name {
                stale = nil
                return late
            }
            guard let file = kept[name] else { throw SettingsError.gone("There is no file of settings with that name.") }
            if restless {
                // Right after this read somebody saves again: what was read is already behind.
                var moved = file
                moved.version += 1
                kept[name] = moved
            }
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
            for (key, value) in changes.sorted(by: { $0.key < $1.key }) {
                let parts = key.split(separator: ".").map(String.init)
                // `"accounts.<name>": null` takes the whole account away.
                if parts.count == 2, parts[0] == "accounts", value == .none {
                    file.settings.removeAll { $0.key.hasPrefix(key + ".") }
                    continue
                }
                // A provider for a name that is not there makes the account.
                if parts.count == 3, parts[0] == "accounts", parts[2] == "provider",
                   !file.settings.contains(where: { $0.key == key }) {
                    let account = "accounts." + parts[1]
                    file.settings.append(Setting(key: key, says: "Which AI company the account \"\(parts[1])\" is with",
                                                 value: value, normal: value, changed: false, kind: .choice,
                                                 choices: ["anthropic", "openai"], risks: ["money"]))
                    for level in ["quick", "normal", "deep"] {
                        file.settings.append(Setting(key: account + "." + level, says: "The model of \"\(parts[1])\" for \(level) work",
                                                     value: .text("usual-" + level), normal: .text("usual-" + level),
                                                     changed: false, kind: .text, risks: ["money"]))
                    }
                    continue
                }
                guard let at = file.settings.firstIndex(where: { $0.key == key }) else { continue }
                file.settings[at].value = value == .none ? file.settings[at].normal : value
                file.settings[at].changed = file.settings[at].value != file.settings[at].normal
            }
            file.version += 1
            kept[name] = file
            return file
        }
    }

    private var texts: [(file: String, text: String, version: Int)] = []
    var written: [(file: String, text: String, version: Int)] { lock.withLock { texts } }

    /// Somebody else saves the whole file as this text.
    func elsewhere(text: String, in name: String) {
        lock.withLock {
            guard var file = kept[name] else { return }
            file.text = text
            file.version += 1
            kept[name] = file
        }
    }

    /// Takes the text as it is, and the value of `look` from it when it has one: enough to see a change.
    func write(_ text: String, to name: String, version: Int) async throws -> SettingsFile {
        try lock.withLock {
            texts.append((name, text, version))
            if let failure { throw failure }
            if let once = saveFailure {
                saveFailure = nil
                throw once
            }
            guard var file = kept[name] else { throw SettingsError.gone("There is no file of settings with that name.") }
            guard file.version == version else {
                throw SettingsError.savedInBetween("Somebody saved these settings in between. Read them again.")
            }
            file.text = text
            if let look = text.firstMatch(of: /"look": "([a-z]+)"/), let at = file.settings.firstIndex(where: { $0.key == "look" }) {
                file.settings[at].value = .text(String(look.1))
                file.settings[at].changed = file.settings[at].value != file.settings[at].normal
            }
            file.version += 1
            kept[name] = file
            return file
        }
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
        Setting(key: "language", says: "The language Marcel writes in: English (en), Dutch (nl), or the same as your device",
                value: .text("device"), normal: .text("device"),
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
        XCTAssertEqual(model.kept("marcel.name", in: "mine"),
                       SettingsModel.Kept(mine: .text("Marcel!"), becomes: .text("Marcel!"), from: .text("Marcel")))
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
        XCTAssertEqual(model.kept("marcel.name", in: "mine"), SettingsModel.Kept(
            mine: .text("Juno"), becomes: .text("Juno"), from: .text("Marcel"), theirs: .text("Otto"),
            reason: "Somebody saved these settings in between. Read them again."))
        XCTAssertNil(model.problem(of: "mine"), "said beside the setting, not at the top of the page")
        XCTAssertEqual(client.changes.count, 1, "nothing is sent until the member chooses")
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

        let asWanted = await model.change("marcel.name", to: .text("Juno"), in: "mine")

        XCTAssertTrue(asWanted)
        XCTAssertNil(model.kept("marcel.name", in: "mine"), "it is already what the member wanted")
        XCTAssertNil(model.problem(of: "mine"))
        XCTAssertEqual(client.changes.count, 1, "not sent a second time")
    }

    // MARK: Saves that meet each other

    /// Two settings changed right after each other: the second waits for the first and goes with the version the
    /// first made. Nobody else did anything, so nobody is told that somebody did.
    func testTwoSettingsChangedRightAfterEachOtherAreBothSaved() async throws {
        await model.reload()
        await model.open("mine")
        client.takes = .milliseconds(150)
        let model = try XCTUnwrap(self.model)

        let look = Task { await model.change("look", to: .text("light"), in: "mine") }
        try? await Task.sleep(for: .milliseconds(40))
        let tone = await model.change("marcel.tone", to: .text("playful"), in: "mine")
        let lookSaved = await look.value

        XCTAssertTrue(lookSaved)
        XCTAssertTrue(tone)
        XCTAssertEqual(client.changes.map(\.version), [4, 5], "one after the other, each with the newest version")
        XCTAssertNil(model.kept("marcel.tone", in: "mine"))
        XCTAssertNil(model.problem(of: "mine"))
        XCTAssertEqual(client.has("mine")?.settings.first { $0.key == "marcel.tone" }?.value, .text("playful"))
        XCTAssertEqual(client.has("mine")?.settings.first { $0.key == "look" }?.value, .text("light"))
    }

    /// Somebody else saved ANOTHER setting of the file. This one still has the value it had: the save is sent
    /// again with the new version by itself, and the member is asked nothing.
    func testSomebodyElseSavingAnotherSettingIsNoClashAndTheSaveGoesAgainByItself() async {
        await model.reload()
        await model.open("mine")
        client.elsewhere("look", is: .text("light"), in: "mine")

        let saved = await model.change("marcel.tone", to: .text("playful"), in: "mine")

        XCTAssertTrue(saved)
        XCTAssertEqual(client.changes.map(\.version), [4, 5])
        XCTAssertNil(model.kept("marcel.tone", in: "mine"))
        XCTAssertEqual(model.file("mine")?.settings.first { $0.key == "look" }?.value, .text("light"), "theirs is kept")
        XCTAssertEqual(model.file("mine")?.settings.first { $0.key == "marcel.tone" }?.value, .text("playful"))
    }

    /// A file that keeps moving: after a few tries the server's sentence stands beside the setting, with what the
    /// member gave, to try again.
    func testAfterAFewTriesTheServersSentenceStandsBesideTheSetting() async {
        await model.reload()
        await model.open("mine")
        client.elsewhere("look", is: .text("light"), in: "mine")
        client.movesOnEveryRead = true

        let saved = await model.change("marcel.tone", to: .text("playful"), in: "mine")

        XCTAssertFalse(saved)
        XCTAssertEqual(client.changes.count, SettingsModel.tries)
        XCTAssertEqual(model.kept("marcel.tone", in: "mine"), SettingsModel.Kept(
            mine: .text("playful"), becomes: .text("playful"), from: .text("warm"), theirs: nil,
            reason: "Somebody saved these settings in between. Read them again."))
    }

    /// "Back to normal" that meets another value: named as the normal value, never as nothing, and still sent as
    /// nothing. When what is there now is the normal value, there is nothing to choose.
    func testBackToNormalInAClashIsTheNormalValue() async {
        await model.reload()
        await model.open("mine")
        client.elsewhere("marcel.tone", is: .text("playful"), in: "mine")

        let saved = await model.change("marcel.tone", to: .none, in: "mine")

        XCTAssertFalse(saved)
        XCTAssertEqual(model.kept("marcel.tone", in: "mine"), SettingsModel.Kept(
            mine: .none, becomes: .text("plain"), from: .text("warm"), theirs: .text("playful"),
            reason: "Somebody saved these settings in between. Read them again."))
        let kept = await model.keepMine("marcel.tone", in: "mine")
        XCTAssertTrue(kept)
        XCTAssertEqual(client.changes.last?.changes, ["marcel.tone": SettingValue.none], "sent as nothing")
        XCTAssertEqual(client.has("mine")?.settings.first { $0.key == "marcel.tone" }?.value, .text("plain"))

        // Somebody else put the look back to normal meanwhile: that is what the member asked for.
        client.elsewhere("look", is: .text("device"), in: "mine")
        let asWanted = await model.change("look", to: .none, in: "mine")
        XCTAssertTrue(asWanted)
        XCTAssertNil(model.kept("look", in: "mine"))
    }

    // MARK: What somebody is typing

    /// The same setting changes elsewhere while the member types in it. Their words stay, and saving them is the
    /// same choice as after a save that came too late: nothing goes through without a word.
    func testWhatIsBeingTypedStaysWhenTheSettingChangesElsewhereAndBecomesAChoice() async {
        await model.reload()
        await model.open("mine")
        model.typed("marcel.name", .text("Juno"), in: "mine")
        XCTAssertEqual(model.draft("marcel.name", in: "mine"), .text("Juno"))

        client.elsewhere("marcel.name", is: .text("Otto"), in: "mine")
        await model.changed("mine", version: 5)

        XCTAssertEqual(model.kept("marcel.name", in: "mine"),
                       SettingsModel.Kept(mine: .text("Juno"), becomes: .text("Juno"), from: .text("Marcel"), theirs: .text("Otto")))
        XCTAssertEqual(client.changes.count, 0, "nothing was sent")
        XCTAssertEqual(model.file("mine")?.settings.first { $0.key == "marcel.name" }?.value, .text("Otto"))
    }

    func testADraftIsLeftAloneByAnotherSettingAndDroppedWhenItIsWhatWasSavedElsewhere() async {
        await model.reload()
        await model.open("mine")
        model.typed("marcel.name", .text("Juno"), in: "mine")

        // Another setting moved: the draft stays a draft.
        client.elsewhere("look", is: .text("light"), in: "mine")
        await model.changed("mine", version: 5)
        XCTAssertEqual(model.draft("marcel.name", in: "mine"), .text("Juno"))
        XCTAssertNil(model.kept("marcel.name", in: "mine"))

        // Somebody else saved the very words: nothing to choose, and nothing left to save.
        client.elsewhere("marcel.name", is: .text("Juno"), in: "mine")
        await model.changed("mine", version: 6)
        XCTAssertNil(model.draft("marcel.name", in: "mine"))
        XCTAssertNil(model.kept("marcel.name", in: "mine"))

        // Typed back to what is saved: no draft.
        model.typed("marcel.name", .text("Ju"), in: "mine")
        model.typed("marcel.name", .text("Juno"), in: "mine")
        XCTAssertNil(model.draft("marcel.name", in: "mine"))
    }

    // MARK: A switch or a choice that was not saved

    /// A switch whose save failed must not go on saying what the member gave: it shows what the server has, and
    /// what was given stands beside it with the reason, to try again.
    func testAChoiceThatWasNotSavedGoesBackToWhatTheServerHasWithTheReasonBesideIt() async throws {
        await model.reload()
        await model.open("mine")
        client.takes = .milliseconds(100)
        client.nextSaveFails = SettingsError.outOfReach
        let model = try XCTUnwrap(self.model)

        let save = Task { await model.change("marcel.tone", to: .text("playful"), in: "mine") }
        try? await Task.sleep(for: .milliseconds(30))
        XCTAssertEqual(model.chosen("marcel.tone", in: "mine"), .text("playful"), "on its way: what the member gave")
        let saved = await save.value

        XCTAssertFalse(saved)
        XCTAssertEqual(model.chosen("marcel.tone", in: "mine"), .text("warm"), "not saved: what the server has")
        XCTAssertEqual(model.kept("marcel.tone", in: "mine"), SettingsModel.Kept(
            mine: .text("playful"), becomes: .text("playful"), from: .text("warm"), theirs: nil,
            reason: SettingsError.outOfReach.sentence))
        XCTAssertNil(model.problem(of: "mine"), "the reason stands beside the setting")

        client.takes = .zero
        let again = await model.keepMine("marcel.tone", in: "mine")
        XCTAssertTrue(again)
        XCTAssertEqual(model.chosen("marcel.tone", in: "mine"), .text("playful"))
        XCTAssertNil(model.kept("marcel.tone", in: "mine"))
    }

    // MARK: What slipped by while a value was not saved

    /// A save failed because the server was out of reach, which is just when another change slips by. Somebody else
    /// saves another value for the same setting; when the file is read, what the member gave becomes the choice
    /// with both values. "Try again" must never save over it without a word.
    func testAValueThatWasNotSavedBecomesAChoiceWhenSomebodyElseSavedAnotherMeanwhile() async {
        await model.reload()
        await model.open("mine")
        client.nextSaveFails = SettingsError.outOfReach
        await model.change("marcel.name", to: .text("Juno"), in: "mine")
        XCTAssertNil(model.kept("marcel.name", in: "mine")?.theirs)

        client.elsewhere("marcel.name", is: .text("Otto"), in: "mine")
        await model.changed("mine", version: 5)

        XCTAssertEqual(model.kept("marcel.name", in: "mine"), SettingsModel.Kept(
            mine: .text("Juno"), becomes: .text("Juno"), from: .text("Marcel"), theirs: .text("Otto"),
            reason: SettingsError.outOfReach.sentence))
        XCTAssertEqual(client.changes.count, 1, "nothing was sent again")
    }

    /// The same for a choice: the tone that was not saved, while somebody else chose another.
    func testAChoiceThatWasNotSavedBecomesAChoiceBetweenTwoWhenSomebodyElseChoseAnother() async {
        await model.reload()
        await model.open("mine")
        client.nextSaveFails = SettingsError.outOfReach
        await model.change("marcel.tone", to: .text("playful"), in: "mine")

        client.elsewhere("marcel.tone", is: .text("plain"), in: "mine")
        await model.reload()

        XCTAssertEqual(model.kept("marcel.tone", in: "mine")?.theirs, .text("plain"))
        XCTAssertEqual(model.kept("marcel.tone", in: "mine")?.from, .text("warm"))
        XCTAssertEqual(model.chosen("marcel.tone", in: "mine"), .text("plain"), "the switch shows what the server has")
    }

    /// And for a value that stayed kept after a mistake.
    func testAValueKeptAfterAMistakeBecomesAChoiceWhenTheSettingChangedElsewhere() async {
        await model.reload()
        await model.open("mine")
        client.nextSaveFails = SettingsError.mistakes([SettingsMistake(line: 0, key: "marcel.name", says: "Too long.")])
        await model.change("marcel.name", to: .text("Juno the Great"), in: "mine")

        client.elsewhere("marcel.name", is: .text("Otto"), in: "mine")
        await model.changed("mine", version: 5)

        XCTAssertEqual(model.kept("marcel.name", in: "mine")?.theirs, .text("Otto"))
    }

    /// Somebody else's value that goes away again leaves no choice behind: there is nothing of theirs to save over.
    func testAChoiceGoesAwayWhenTheSettingIsBackAtWhatItWas() async {
        await model.reload()
        await model.open("mine")
        client.nextSaveFails = SettingsError.outOfReach
        await model.change("marcel.name", to: .text("Juno"), in: "mine")
        client.elsewhere("marcel.name", is: .text("Otto"), in: "mine")
        await model.changed("mine", version: 5)
        client.elsewhere("marcel.name", is: .text("Marcel"), in: "mine")
        await model.changed("mine", version: 6)

        XCTAssertNil(model.kept("marcel.name", in: "mine")?.theirs)
        XCTAssertEqual(model.kept("marcel.name", in: "mine")?.mine, .text("Juno"), "what was given is still kept")
    }

    /// A save waits its turn behind another of the same file. While it waits, somebody else changes the very setting
    /// it is about. Its turn comes with the newest version, so the server would take it: it must not be sent, and
    /// the member chooses. The value to compare with is the one from the moment the member gave theirs.
    func testASaveThatWaitedItsTurnIsNotSentOverWhatSomebodyElseSavedMeanwhile() async throws {
        await model.reload()
        await model.open("mine")
        client.takes = .milliseconds(150)
        let model = try XCTUnwrap(self.model)

        let look = Task { await model.change("look", to: .text("light"), in: "mine") }
        try? await Task.sleep(for: .milliseconds(30))
        let tone = Task { await model.change("marcel.tone", to: .text("playful"), in: "mine") }
        try? await Task.sleep(for: .milliseconds(30))
        // While both wait: somebody else chooses plain. The first save then comes too late, and reads the file again.
        client.elsewhere("marcel.tone", is: .text("plain"), in: "mine")
        let lookSaved = await look.value
        let toneSaved = await tone.value

        XCTAssertTrue(lookSaved, "the look was not touched by anybody else: saved, by itself")
        XCTAssertFalse(toneSaved)
        XCTAssertEqual(model.kept("marcel.tone", in: "mine")?.theirs, .text("plain"))
        XCTAssertEqual(model.kept("marcel.tone", in: "mine")?.from, .text("warm"))
        XCTAssertEqual(client.has("mine")?.settings.first { $0.key == "marcel.tone" }?.value, .text("plain"),
                       "theirs was not saved over")
        XCTAssertFalse(client.changes.contains { $0.changes["marcel.tone"] != nil }, "the tone was never sent")
    }

    // MARK: An answer that comes late

    /// A read that started before a save can arrive after it. The older file does not replace the newer one.
    func testAnOlderAnswerThatArrivesLateDoesNotReplaceANewerFile() async {
        await model.reload()
        await model.open("mine")
        await model.change("marcel.tone", to: .text("playful"), in: "mine")
        XCTAssertEqual(model.file("mine")?.version, 5)

        // The stream tells of version 6, and the read it starts gets the answer of before the save.
        client.nextReadGives = mine
        await model.changed("mine", version: 6)

        XCTAssertEqual(model.file("mine")?.version, 5)
        XCTAssertEqual(model.file("mine")?.settings.first { $0.key == "marcel.tone" }?.value, .text("playful"))
    }

    /// A server put back from a backup really has an older file. What the member asks for by pulling, what a stream
    /// that opens brings, and the version the stream itself tells, are taken as they are.
    func testAFileThatReallyWentBackIsTakenWhenAskedForOrTold() async {
        await model.reload()
        await model.open("mine")
        await model.change("marcel.tone", to: .text("playful"), in: "mine")
        client.put(mine)  // the backup: version 4 again

        await model.reload()
        XCTAssertEqual(model.file("mine")?.version, 4)
        XCTAssertEqual(model.file("mine")?.settings.first { $0.key == "marcel.tone" }?.value, .text("warm"))

        await model.change("marcel.tone", to: .text("playful"), in: "mine")
        client.put(mine)
        await model.changed("mine", version: 4)
        XCTAssertEqual(model.file("mine")?.version, 4, "the version the stream told")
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
        XCTAssertEqual(model.kept("marcel.name", in: "mine")?.reason, SettingsError.outOfReach.sentence)
        XCTAssertNil(model.problem(of: "mine"), "beside the setting, where the member is looking")

        let again = await model.keepMine("marcel.name", in: "mine")
        XCTAssertTrue(again)
        XCTAssertNil(model.kept("marcel.name", in: "mine"))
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

    // MARK: The file as text

    func testTheWholeFileIsSavedAsTypedWithTheVersionThatWasReadAndTheListFollows() async {
        var saved: [String] = []
        model.saved = { saved.append($0 + " " + $1) }
        await model.reload()
        await model.open("mine")
        let typed = "{\n  \"look\": \"light\"\n}\n"

        let done = await model.write(typed, to: "mine")

        XCTAssertTrue(done)
        XCTAssertEqual(client.written.map(\.text), [typed])
        XCTAssertEqual(client.written.first?.version, 4)
        XCTAssertEqual(model.file("mine")?.version, 5)
        XCTAssertEqual(model.file("mine")?.text, typed)
        XCTAssertEqual(model.look, "light", "the list and the app follow what the file says now")
        XCTAssertNil(model.keptText(in: "mine"))
        XCTAssertEqual(saved, ["mine look"], "each setting that has another value now is told")
    }

    /// Mistakes come all together, each with its line. Nothing is changed, and what was typed is kept.
    func testMistakesInTheTextAreToldWithTheirLinesAndWhatWasTypedIsKept() async {
        await model.reload()
        await model.open("mine")
        let mistakes = [SettingsMistake(line: 3, key: "look", says: "\"drak\" is not a choice for \"look\". Did you mean \"dark\"?"),
                        SettingsMistake(line: 9, key: nil, says: "A comma is missing here.")]
        client.nextSaveFails = SettingsError.mistakes(mistakes)

        let done = await model.write("{ wrong", to: "mine")

        XCTAssertFalse(done)
        XCTAssertEqual(model.textMistakes(in: "mine"), mistakes)
        XCTAssertEqual(model.keptText(in: "mine"), SettingsModel.KeptText(mine: "{ wrong", from: "{}"))
        XCTAssertEqual(model.file("mine")?.text, "{}", "the file is as it was")
        XCTAssertNil(model.mistake("look", in: "mine"), "a mistake in the text is not said in the list")

        // Typed right: saved, and the mistakes are gone.
        let again = await model.write("{}", to: "mine")
        XCTAssertTrue(again)
        XCTAssertEqual(model.textMistakes(in: "mine"), [])
        XCTAssertNil(model.keptText(in: "mine"))
    }

    /// Somebody saved in between: the member's text is kept, the file as it is now stands beside it, and nothing is
    /// sent until the member chooses.
    func testATextSavedInBetweenKeepsWhatTheMemberTypedBesideTheFileAsItIsNow() async {
        await model.reload()
        await model.open("mine")
        client.elsewhere(text: "{ \"look\": \"dark\" }", in: "mine")

        let done = await model.write("{ \"look\": \"light\" }", to: "mine")

        XCTAssertFalse(done)
        XCTAssertEqual(model.keptText(in: "mine"), SettingsModel.KeptText(
            mine: "{ \"look\": \"light\" }", from: "{}", theirs: "{ \"look\": \"dark\" }",
            reason: "Somebody saved these settings in between. Read them again."))
        XCTAssertNil(model.problem(of: "mine"), "said beside the text, not at the top of the page")
        XCTAssertEqual(client.written.count, 1, "nothing more is sent by itself")

        let kept = await model.keepMyText(in: "mine")

        XCTAssertTrue(kept)
        XCTAssertEqual(client.written.last?.version, 5, "with the version of now")
        XCTAssertEqual(client.has("mine")?.text, "{ \"look\": \"light\" }")
        XCTAssertNil(model.keptText(in: "mine"))
        XCTAssertNil(model.problem(of: "mine"))
    }

    func testLettingGoOfATextLeavesTheFileAsTheServerHasIt() async {
        await model.reload()
        await model.open("mine")
        client.elsewhere(text: "{ \"look\": \"dark\" }", in: "mine")
        await model.write("{ \"look\": \"light\" }", to: "mine")

        model.letGoOfText(in: "mine")

        XCTAssertNil(model.keptText(in: "mine"))
        XCTAssertNil(model.problem(of: "mine"))
        XCTAssertEqual(model.textMistakes(in: "mine"), [])
        XCTAssertEqual(model.file("mine")?.text, "{ \"look\": \"dark\" }")
        XCTAssertEqual(client.written.count, 1)
    }

    /// A save that did not arrive keeps what was typed, with the reason beside the text.
    func testATextThatDidNotArriveIsKeptWithTheReasonAndASettingOnItsWayGoesFirst() async throws {
        await model.reload()
        await model.open("mine")
        client.nextSaveFails = SettingsError.outOfReach

        let done = await model.write("{ \"look\": \"light\" }", to: "mine")

        XCTAssertFalse(done)
        XCTAssertEqual(model.keptText(in: "mine"), SettingsModel.KeptText(
            mine: "{ \"look\": \"light\" }", from: "{}", theirs: nil, reason: SettingsError.outOfReach.sentence))
        XCTAssertNil(model.problem(of: "mine"))

        // A setting that is on its way goes first, and the text then goes with the version that made.
        client.takes = .milliseconds(120)
        let model = try XCTUnwrap(self.model)
        let tone = Task { await model.change("marcel.tone", to: .text("playful"), in: "mine") }
        try? await Task.sleep(for: .milliseconds(30))
        let again = await model.keepMyText(in: "mine")
        let toneSaved = await tone.value

        XCTAssertTrue(toneSaved)
        XCTAssertTrue(again)
        XCTAssertEqual(client.written.last?.version, 5, "the version the setting's save made")
    }

    /// The file typed as MINE; the save fails with the server out of reach; somebody else saves THEIRS and the stream
    /// tells it. "Save the file" must not put MINE over THEIRS without a question: the member gets both.
    func testATextThatWasNotSavedBecomesAChoiceWhenSomebodyElseSavedTheFileMeanwhile() async {
        await model.reload()
        await model.open("mine")
        client.nextSaveFails = SettingsError.outOfReach
        await model.write("MINE", to: "mine")
        XCTAssertNil(model.keptText(in: "mine")?.theirs)

        client.elsewhere(text: "THEIRS", in: "mine")
        await model.changed("mine", version: 5)

        XCTAssertEqual(model.keptText(in: "mine"), SettingsModel.KeptText(
            mine: "MINE", from: "{}", theirs: "THEIRS", reason: SettingsError.outOfReach.sentence))
        XCTAssertEqual(client.written.count, 1, "nothing was sent again")

        // Back at what it was: nothing of anybody else's stands in the way.
        client.elsewhere(text: "{}", in: "mine")
        await model.changed("mine", version: 6)
        XCTAssertNil(model.keptText(in: "mine")?.theirs)
        XCTAssertEqual(model.keptText(in: "mine")?.mine, "MINE")
    }

    /// The same after a mistake in the text.
    func testATextKeptAfterAMistakeBecomesAChoiceWhenTheFileChangedElsewhere() async {
        await model.reload()
        await model.open("mine")
        client.nextSaveFails = SettingsError.mistakes([SettingsMistake(line: 1, key: nil, says: "This is not JSON.")])
        await model.write("MINE", to: "mine")

        client.elsewhere(text: "THEIRS", in: "mine")
        await model.changed("mine", version: 5)

        XCTAssertEqual(model.keptText(in: "mine")?.theirs, "THEIRS")
    }

    /// A text that waits its turn behind another save of the file, while somebody else saves the file: its turn comes
    /// with the newest version, so the server would take it. It is not sent, and the member chooses.
    func testATextThatWaitedItsTurnIsNotSentOverWhatSomebodyElseSavedMeanwhile() async throws {
        await model.reload()
        await model.open("mine")
        client.takes = .milliseconds(150)
        let model = try XCTUnwrap(self.model)

        let look = Task { await model.change("look", to: .text("light"), in: "mine") }
        try? await Task.sleep(for: .milliseconds(30))
        let text = Task { await model.write("MINE", to: "mine") }
        try? await Task.sleep(for: .milliseconds(30))
        client.elsewhere(text: "THEIRS", in: "mine")
        _ = await look.value
        let saved = await text.value

        XCTAssertFalse(saved)
        XCTAssertEqual(model.keptText(in: "mine")?.theirs, "THEIRS")
        XCTAssertEqual(model.keptText(in: "mine")?.from, "{}")
        XCTAssertEqual(client.written.count, 0, "the text was never sent")
    }

    // MARK: A text somebody is typing

    /// What is typed in the file and not sent yet lives here, not in the view: it is still there after "As a list",
    /// another page or the search. The file's own text is no draft.
    func testATextThatIsBeingTypedIsKeptUntilItIsSavedOrPutBack() async {
        await model.reload()
        await model.open("mine")
        XCTAssertNil(model.textDraft(in: "mine"))

        model.typeText("{ \"look\": ", in: "mine")
        XCTAssertEqual(model.textDraft(in: "mine"), "{ \"look\": ")

        // Typed back to what is saved: no draft.
        model.typeText("{}", in: "mine")
        XCTAssertNil(model.textDraft(in: "mine"))

        model.typeText("{ \"look\": \"light\" }", in: "mine")
        let saved = await model.write("{ \"look\": \"light\" }", to: "mine")
        XCTAssertTrue(saved)
        XCTAssertNil(model.textDraft(in: "mine"), "saved: nothing is being typed any more")
    }

    /// After a mistake the member types on in the same text: what is kept follows the typing, and typed back to the
    /// file as it is, nothing is kept any more.
    func testTypingOnAfterAMistakeChangesWhatIsKept() async {
        await model.reload()
        await model.open("mine")
        client.nextSaveFails = SettingsError.mistakes([SettingsMistake(line: 1, key: nil, says: "This is not JSON.")])
        await model.write("{ wrong", to: "mine")

        model.typeText("{ better", in: "mine")
        XCTAssertEqual(model.keptText(in: "mine")?.mine, "{ better")
        XCTAssertEqual(model.keptText(in: "mine")?.from, "{}")

        model.typeText("{}", in: "mine")
        XCTAssertNil(model.keptText(in: "mine"))
        XCTAssertEqual(model.textMistakes(in: "mine"), [], "nothing typed is wrong any more")
    }

    /// Anything in the file changes elsewhere while the member types in it: a tone changed on the phone is enough.
    /// Their text stays, and becomes the choice with both texts; nothing goes through without a word.
    func testATextThatIsBeingTypedStaysWhenTheFileChangesElsewhereAndBecomesAChoice() async {
        await model.reload()
        await model.open("mine")
        model.typeText("MINE, HALF TYPED", in: "mine")

        client.elsewhere(text: "THEIRS", in: "mine")
        await model.changed("mine", version: 5)

        XCTAssertEqual(model.keptText(in: "mine"),
                       SettingsModel.KeptText(mine: "MINE, HALF TYPED", from: "{}", theirs: "THEIRS"))
        XCTAssertNil(model.textDraft(in: "mine"), "it is kept as the choice now")
        XCTAssertEqual(client.written.count, 0)

        // Somebody else typed the very same: nothing to choose.
        model.letGoOfText(in: "mine")
        model.typeText("SAME", in: "mine")
        client.elsewhere(text: "SAME", in: "mine")
        await model.changed("mine", version: 6)
        XCTAssertNil(model.keptText(in: "mine"))
        XCTAssertNil(model.textDraft(in: "mine"))
    }

    func testATextThatIsTheFileAsItIsSendsNothing() async {
        await model.reload()
        await model.open("mine")

        let done = await model.write("{}", to: "mine")

        XCTAssertTrue(done, "it is saved already")
        XCTAssertEqual(client.written.count, 0)
    }

    // MARK: Finding a setting

    /// The field on top finds a setting in any file by the words of its line, its key or its value.
    func testASettingIsFoundInAnyFileByItsLineItsKeyOrItsValue() async {
        await model.reload()
        await model.openAll()

        XCTAssertEqual(client.askedFor.sorted(), ["files", "mine", "projects/prj_garden"])
        XCTAssertEqual(model.find("talks").map(\.id), ["mine marcel.tone"])
        XCTAssertEqual(model.find("TONE").map(\.id), ["mine marcel.tone"], "by its key, whatever the capitals")
        XCTAssertEqual(model.find("warm").map(\.id), ["mine marcel.tone"], "by its value")
        XCTAssertEqual(model.find("called").map(\.id), ["mine marcel.name", "projects/prj_garden name"],
                       "in every file, in the order of the files")
        XCTAssertEqual(model.find("assistant called").map(\.id), ["mine marcel.name"], "every word must be there")
        XCTAssertEqual(model.find("  "), [], "nothing typed finds nothing")
        XCTAssertEqual(model.find("zebra"), [])
    }

    /// The field knows the words on the buttons as well as the file's: "Nederlands" and "Dutch" find the language,
    /// "Playful" finds the tone though it is not chosen, and so do the file's own "nl" and "playful".
    func testASettingIsFoundByTheAppsOwnWordsAndByItsChoices() async {
        await model.reload()
        await model.openAll()

        XCTAssertEqual(model.find("Nederlands").map(\.id), ["mine language"], "the word on the button")
        XCTAssertEqual(model.find("dutch").map(\.id), ["mine language"], "the server's line")
        XCTAssertEqual(model.find("nl").map(\.id), ["mine language"], "the file's word for a choice")
        XCTAssertEqual(model.find("Playful").map(\.id), ["mine marcel.tone"], "a choice that is not chosen")
        XCTAssertEqual(model.find("same as this device").map(\.id), ["mine look", "mine language"])
        XCTAssertEqual(model.find("Dark").map(\.id), ["mine look"])
    }

    /// Changed ones first, also among what is found.
    func testAmongWhatIsFoundWhatWasChangedStandsFirst() async {
        await model.reload()
        await model.openAll()

        XCTAssertEqual(model.find("the").map(\.id).prefix(2), ["mine look", "mine language"])
        XCTAssertEqual(model.find("device").map(\.id), ["mine look", "mine language"])
    }

    // MARK: What a page shows without being asked

    /// A page shows what was changed and what a wrong value can do harm with. The rest is there when looked for.
    func testAPageShowsWhatWasChangedAndWhatHasARiskAndCountsTheRest() async {
        var risky = mine
        risky.settings.append(Setting(key: "marcel.model", says: "Which AI Marcel uses", value: .text("auto"),
                                      normal: .text("auto"), changed: false, kind: .choice, choices: ["auto", "quick"],
                                      risks: ["money"]))
        client.put(risky)
        await model.reload()
        await model.open("mine")

        XCTAssertEqual(model.onThePage("mine").map(\.key), ["look", "marcel.tone", "marcel.model"])
        XCTAssertEqual(model.foundBySearchOnly("mine").map(\.key), ["language", "marcel.name"])
        XCTAssertEqual(model.shown("mine").count, 5, "all of them, for who asks for all")
    }

    // MARK: The family's accounts

    private var home: SettingsFile {
        SettingsFile(name: "family", version: 3, text: "{}", settings: [
            Setting(key: "accounts.home.provider", says: "Which AI company the account \"home\" is with",
                    value: .text("anthropic"), normal: .text("anthropic"), changed: false, kind: .choice,
                    choices: ["anthropic", "openai"], risks: ["money"]),
            Setting(key: "accounts.home.has_key", says: "Whether the server has the key of \"home\"", value: .yesNo(true),
                    normal: .yesNo(true), changed: false, kind: .yesNo, fixed: true),
            Setting(key: "people.ann.account", says: "Which AI account Ann uses", value: .text("home"),
                    normal: .text("home"), changed: false, kind: .choice, choices: ["home"], risks: ["money"]),
            Setting(key: "people.ann.web", says: "Marcel may search the web and read pages for Ann",
                    value: .yesNo(true), normal: .yesNo(true), changed: false, kind: .yesNo, risks: ["share"]),
            Setting(key: "people.ben.account", says: "Which AI account Ben uses", value: .text("home"),
                    normal: .text("home"), changed: false, kind: .choice, choices: ["home"], risks: ["money"]),
        ])
    }

    private func family() async {
        client.files_ = ["mine", "family"]
        client.put(home)
        await model.reload()
        await model.open("family")
    }

    /// The family's file is in groups: each account under its own name, and each member's settings together.
    func testTheFamilysSettingsStandInGroupsAnAccountUnderItsName() async {
        await family()

        let groups = model.groups("family", all: true)

        XCTAssertEqual(groups.map(\.title), ["home", nil, nil], "an account has its name; a member's line names them")
        XCTAssertEqual(groups.map { $0.settings.map(\.key) }, [
            ["accounts.home.provider", "accounts.home.has_key"],
            ["people.ann.account", "people.ann.web"],
            ["people.ben.account"],
        ])
        XCTAssertEqual(groups.map(\.account), ["home", nil, nil])
        // The family's page shows first what most parents change: who may spend what, and the web on or off. The
        // rest, the accounts among it, is one tap further: "And 4 more".
        XCTAssertEqual(model.groups("family", all: false).map { $0.settings.map(\.key) }, [["people.ann.web"]])
        XCTAssertEqual(model.behind("family"), 4)
        await model.open("mine")
        XCTAssertEqual(model.behind("mine"), 2, "elsewhere: what was not changed and has no risk")
        XCTAssertEqual(SettingsModel.groups(of: mine.settings).count, 1, "a file without groups is one group")
        XCTAssertNil(SettingsModel.groups(of: mine.settings).first?.title)
    }

    /// When the server says whom a setting is about, that name stands above the group, for an account and for a
    /// member; and the question before an account is taken away can name who uses it now.
    func testAGroupTakesItsHeadingFromWhomTheServerSaysItIsAboutAndAnAccountKnowsWhoUsesIt() async {
        var named = home
        for at in named.settings.indices {
            let key = named.settings[at].key
            named.settings[at].about = key.hasPrefix("people.ann") ? "Ann" : key.hasPrefix("people.ben") ? "Ben" : "home"
        }
        client.files_ = ["mine", "family"]
        client.put(named)
        await model.reload()
        await model.open("family")

        XCTAssertEqual(model.groups("family", all: true).map(\.title), ["home", "Ann", "Ben"])
        XCTAssertEqual(model.users(of: "home"), SettingsModel.Users(names: ["Ann", "Ben"], count: 2))
        XCTAssertEqual(model.users(of: "work"), SettingsModel.Users(names: [], count: 0))
    }

    /// A server that does not say whom a setting is about yet: no heading for a member, and those who use an account
    /// are counted, not named.
    func testWithoutNamesFromTheServerAMemberHasNoHeadingAndUsersAreCounted() async {
        await family()

        XCTAssertEqual(model.groups("family", all: true).map(\.title), ["home", nil, nil])
        XCTAssertEqual(model.users(of: "home"), SettingsModel.Users(names: [], count: 2))
    }

    /// What was changed is in sight on the family's page too, wherever it stands in the file.
    func testOnTheFamilysPageWhatWasChangedIsInSightBesideWhatMostParentsChange() async {
        var changed = home
        changed.settings.append(Setting(key: "people.ben.dollars_a_day", says: "How many dollars Ben may spend in a day",
                                        value: .number(2), normal: .none, changed: true, kind: .number, risks: ["money"]))
        changed.settings[0].value = .text("openai")
        changed.settings[0].changed = true
        client.files_ = ["mine", "family"]
        client.put(changed)
        await model.reload()
        await model.open("family")

        XCTAssertEqual(model.groups("family", all: false).map { $0.settings.map(\.key) },
                       [["accounts.home.provider"], ["people.ann.web"], ["people.ben.dollars_a_day"]])
        XCTAssertEqual(model.behind("family"), 3)
    }

    /// An account is made with its name, its provider and, when given, the models behind its levels, in one request.
    func testAnAccountIsMadeInOneRequestWithItsProviderAndTheModelsThatWereGiven() async {
        await family()

        let made = await model.addAccount("work", provider: "openai", models: ["quick": "gpt-fast", "deep": ""])

        XCTAssertTrue(made)
        XCTAssertEqual(client.changes.count, 1)
        XCTAssertEqual(client.changes.first?.file, "family")
        XCTAssertEqual(client.changes.first?.version, 3)
        XCTAssertEqual(client.changes.first?.changes,
                       ["accounts.work.provider": .text("openai"), "accounts.work.quick": .text("gpt-fast")],
                       "a model that was left empty is left to the server")
        XCTAssertEqual(model.groups("family", all: true).compactMap(\.title), ["home", "work"])
        XCTAssertNil(model.accountProblem)
    }

    /// The name of an account is 1 to 20 small letters or digits and starts with a letter. The app does not send
    /// what cannot be one; what the server refuses is said in its own words.
    func testAnAccountsNameIsCheckedBeforeItIsSentAndTheServersRefusalIsToldInItsWords() async {
        await family()
        XCTAssertTrue(SettingsModel.isAccountName("work"))
        XCTAssertTrue(SettingsModel.isAccountName("a2"))
        for wrong in ["", "Work", "2nd", "my account", "a.b", String(repeating: "a", count: 21), "café"] {
            XCTAssertFalse(SettingsModel.isAccountName(wrong), wrong)
        }
        let refused = await model.addAccount("My Work", provider: "openai", models: [:])
        XCTAssertFalse(refused)
        XCTAssertEqual(client.changes.count, 0)

        // An account of that name is there already: nothing is sent, it would change that account's provider.
        let twice = await model.addAccount("home", provider: "openai", models: [:])
        XCTAssertFalse(twice)
        XCTAssertEqual(client.changes.count, 0)

        let says = "\"gpt-fast\" is not a model the price list knows."
        client.nextSaveFails = SettingsError.mistakes([SettingsMistake(line: 0, key: "accounts.work.quick", says: says)])
        let wrong = await model.addAccount("work", provider: "openai", models: ["quick": "gpt-fast"])
        XCTAssertFalse(wrong)
        XCTAssertEqual(model.accountProblem, says)
    }

    /// Taking an account away sends its name with nothing; an account in use is refused in the server's words.
    func testAnAccountIsTakenAwayWithItsNameAndARefusalIsToldInTheServersWords() async {
        await family()
        await model.addAccount("work", provider: "openai", models: [:])

        let gone = await model.takeAway(account: "work")

        XCTAssertTrue(gone)
        XCTAssertEqual(client.changes.last?.changes, ["accounts.work": SettingValue.none])
        XCTAssertEqual(model.groups("family", all: true).compactMap(\.title), ["home"])

        let says = "Ann and Ben use the account \"home\". Give them another account first."
        client.nextSaveFails = SettingsError.mistakes([SettingsMistake(line: 0, key: "accounts.home", says: says)])
        let refused = await model.takeAway(account: "home")
        XCTAssertFalse(refused)
        XCTAssertEqual(model.accountProblem, says)
        XCTAssertEqual(model.groups("family", all: true).compactMap(\.title), ["home"], "still there")
    }

    /// Somebody else saved another setting of the family's file meanwhile: the account is still made, by itself. But
    /// when somebody made an account of that name meanwhile, nothing is sent over it.
    func testMakingAnAccountGoesAgainByItselfUnlessOneOfThatNameWasMadeMeanwhile() async {
        await family()
        client.elsewhere("people.ann.web", is: .yesNo(false), in: "family")

        let made = await model.addAccount("work", provider: "openai", models: [:])

        XCTAssertTrue(made)
        XCTAssertEqual(client.changes.map(\.version), [3, 4])

        // Another parent makes "school" just before this one does.
        var theirs = client.has("family")!
        theirs.settings.append(Setting(key: "accounts.school.provider", says: "", value: .text("anthropic"),
                                       normal: .text("anthropic"), changed: false, kind: .choice))
        theirs.version += 1
        client.put(theirs)
        let mine = await model.addAccount("school", provider: "openai", models: [:])
        XCTAssertFalse(mine)
        XCTAssertEqual(client.has("family")?.settings.first { $0.key == "accounts.school.provider" }?.value,
                       .text("anthropic"), "theirs was not changed")
        XCTAssertNotNil(model.accountProblem)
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

    // MARK: One row open

    /// A page shows each setting as one line. A tap opens one; a tap on another closes the first; a tap on the open
    /// one closes it.
    func testOneSettingIsOpenAtATime() async {
        await model.reload()
        await model.openAll()
        XCTAssertFalse(model.showsOpen("marcel.tone", in: "mine"))

        model.tapped("marcel.tone", in: "mine")
        XCTAssertTrue(model.showsOpen("marcel.tone", in: "mine"))
        XCTAssertFalse(model.showsOpen("look", in: "mine"))

        model.tapped("look", in: "mine")
        XCTAssertTrue(model.showsOpen("look", in: "mine"))
        XCTAssertFalse(model.showsOpen("marcel.tone", in: "mine"), "one at a time")

        // The same key in another file is another setting.
        model.tapped("name", in: "projects/prj_garden")
        XCTAssertFalse(model.showsOpen("look", in: "mine"))
        XCTAssertTrue(model.showsOpen("name", in: "projects/prj_garden"))

        model.tapped("name", in: "projects/prj_garden")
        XCTAssertFalse(model.showsOpen("name", in: "projects/prj_garden"), "a tap on the open one closes it")

        // Leaving the page closes what was open: coming back, every setting is a line again.
        model.tapped("look", in: "mine")
        model.leftThePage()
        XCTAssertFalse(model.showsOpen("look", in: "mine"))
    }

    /// What needs the member is open without a tap, and a tap does not close it: a value that was not saved, a
    /// mistake, a value somebody else saved meanwhile, and what is being typed.
    func testWhatNeedsTheMemberIsOpenByItself() async {
        await model.reload()
        await model.open("mine")

        // Not saved: the server was out of reach.
        client.nextSaveFails = SettingsError.outOfReach
        await model.change("marcel.name", to: .text("Juno"), in: "mine")
        XCTAssertTrue(model.showsOpen("marcel.name", in: "mine"))
        model.tapped("look", in: "mine")
        XCTAssertTrue(model.showsOpen("marcel.name", in: "mine"), "opening another leaves it open")
        model.tapped("marcel.name", in: "mine")
        model.tapped("marcel.name", in: "mine")
        XCTAssertTrue(model.showsOpen("marcel.name", in: "mine"), "a tap does not close it")
        model.letGo("marcel.name", in: "mine")
        model.tapped("look", in: "mine")
        XCTAssertFalse(model.showsOpen("marcel.name", in: "mine"), "let go: a row as any other")

        // A mistake in the server's words.
        client.nextSaveFails = SettingsError.mistakes([SettingsMistake(line: 0, key: "marcel.tone", says: "No such tone.")])
        await model.change("marcel.tone", to: .text("loud"), in: "mine")
        XCTAssertTrue(model.showsOpen("marcel.tone", in: "mine"))

        // Saved elsewhere meanwhile: a choice between two.
        client.elsewhere("language", is: .text("nl"), in: "mine")
        await model.change("language", to: .text("en"), in: "mine")
        XCTAssertNotNil(model.kept("language", in: "mine")?.theirs)
        XCTAssertTrue(model.showsOpen("language", in: "mine"))
    }

    /// Words in a field that were not saved keep their row open: they are not lost behind a closed line.
    func testWhatIsBeingTypedKeepsItsRowOpen() async {
        await model.reload()
        await model.open("mine")
        model.tapped("marcel.name", in: "mine")
        model.typed("marcel.name", .text("Ju"), in: "mine")
        model.tapped("look", in: "mine")
        XCTAssertTrue(model.showsOpen("marcel.name", in: "mine"))
        XCTAssertTrue(model.showsOpen("look", in: "mine"))

        model.typed("marcel.name", .text("Marcel"), in: "mine")
        XCTAssertFalse(model.showsOpen("marcel.name", in: "mine"), "typed back to what is saved: nothing to keep")
    }

    /// A setting that only shows how things are, and is not as it should be, is open by itself: its sentence says what
    /// to do. Such as an account whose key is not on the server.
    func testASettingThatOnlyShowsAndIsNotNormalIsOpenByItself() async {
        client.files_ = ["mine", "family"]
        client.put(SettingsFile(name: "family", version: 1, text: "{}", settings: [
            Setting(key: "accounts.home.has_key", name: "Key on the server", says: "Whether the server has the key of \"home\"",
                    value: .yesNo(true), normal: .yesNo(true), changed: false, kind: .yesNo, fixed: true),
            Setting(key: "accounts.work.has_key", name: "Key on the server",
                    says: "The server has no key for \"work\": put MARCEL_KEY_WORK in the server's secrets file",
                    value: .yesNo(false), normal: .yesNo(true), changed: true, kind: .yesNo, fixed: true),
        ]))
        await model.reload()
        await model.open("family")

        XCTAssertTrue(model.showsOpen("accounts.work.has_key", in: "family"))
        XCTAssertFalse(model.showsOpen("accounts.home.has_key", in: "family"))
    }

    /// The field finds a setting by the short name on its row too.
    func testASettingIsFoundByTheNameOnItsRow() async {
        var file = mine
        file.settings[3].name = "Tone of voice"
        client.put(file)
        await model.reload()
        await model.openAll()

        XCTAssertEqual(model.find("voice").map(\.id), ["mine marcel.tone"])
    }

    private func until(_ done: @escaping @MainActor () -> Bool) async {
        for _ in 0..<200 where !done() { try? await Task.sleep(for: .milliseconds(10)) }
    }
}
