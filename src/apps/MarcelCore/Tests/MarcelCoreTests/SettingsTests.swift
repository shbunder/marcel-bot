import Foundation
import XCTest

@testable import MarcelCore

/// The member's settings (docs/contract.md, "Settings"), against the examples of `src/contract/`.
final class BackendSettingsTests: XCTestCase {
    private var server: StubServer!
    private var tokens: MemoryTokens!
    private var settings: BackendSettings!

    override func setUpWithError() throws {
        (server, tokens) = (StubServer(), MemoryTokens())
        try tokens.save("the-app-token")
        settings = BackendSettings(address: URL(string: "https://marcel.example.org")!, tokens: tokens,
                                   session: server.session)
    }

    private func asked() -> [String] { server.requests.map { "\($0.method) \($0.path)" } }

    // MARK: Reading

    func testTheFilesAreThoseTheServerNamesInItsOrder() async throws {
        server.on("GET /settings", .json(200, #"{"files": ["mine", "family", "projects/prj_garden"]}"#))

        let files = try await settings.files()

        XCTAssertEqual(files, ["mine", "family", "projects/prj_garden"])
        XCTAssertEqual(server.requests.first?.headers["Authorization"], "Bearer the-app-token")
    }

    func testTheMembersOwnFileIsReadAsTheContractHasIt() async throws {
        server.on("GET /settings/mine", .json(200, Contract.text("settings_mine")))

        let mine = try await settings.file("mine")

        XCTAssertEqual(mine.name, "mine")
        XCTAssertEqual(mine.version, 4)
        XCTAssertTrue(mine.text.hasPrefix("{\n  // Light, dark, or the same as your device\n  \"look\": \"dark\","))
        XCTAssertEqual(mine.settings.map(\.key),
                       ["look", "language", "quiet_hours", "marcel.name", "marcel.tone", "marcel.model"])
        XCTAssertEqual(mine.settings[0], Setting(
            key: "look", name: "Light or dark", says: "Light, dark, or the same as your device", value: .text("dark"),
            normal: .text("device"), changed: true, kind: .choice, choices: ["device", "light", "dark"], risks: [],
            fixed: false))
        XCTAssertEqual(mine.settings.map(\.name),
                       ["Light or dark", "Language", "No sound between", "Assistant's name", "Tone", "Which AI Marcel uses"],
                       "what stands on the row of each")
        let hours = mine.settings[2]
        XCTAssertEqual(hours.kind, .time)
        XCTAssertEqual(hours.value, .text("22:00-07:00"))
        XCTAssertNil(hours.choices)
        XCTAssertFalse(hours.changed)
        XCTAssertEqual(mine.settings[3].kind, .text)
        XCTAssertEqual(mine.settings.filter(\.changed).map(\.key), ["look", "marcel.tone"])
        XCTAssertTrue(mine.settings.allSatisfy(\.canChange))
    }

    func testAProjectsFileIsAskedForUnderItsProject() async throws {
        server.on("GET /settings/projects/prj_garden", .json(200, Contract.text("settings_project")))

        let file = try await settings.file("projects/prj_garden")

        XCTAssertEqual(asked(), ["GET /settings/projects/prj_garden"])
        XCTAssertEqual(file.name, "projects/prj_garden")
        XCTAssertEqual(file.settings.map(\.key), ["name", "goal", "sidekick.name", "sidekick.tone", "sidekick.model"])
        // A setting without a normal value shows its own value as normal, and is not changed.
        let name = try XCTUnwrap(file.settings.first)
        XCTAssertEqual(name.normal, name.value)
        XCTAssertFalse(name.changed)
    }

    /// The family's file has every kind there is: a list of choices, a number that may be nothing, yes or no, and
    /// one that is only shown.
    func testTheFamilysFileIsReadWithEveryKindOfValue() async throws {
        server.on("GET /settings/family", .json(200, Contract.text("settings_family")))

        let family = try await settings.file("family")
        func setting(_ key: String) throws -> Setting { try XCTUnwrap(family.settings.first { $0.key == key }, key) }

        XCTAssertEqual(family.version, 3)
        XCTAssertEqual(family.settings.count, 20)
        let provider = try setting("accounts.home.provider")
        XCTAssertEqual(provider.kind, .choice)
        XCTAssertEqual(provider.choices?.count, 8)
        XCTAssertEqual(provider.risks, ["money"])
        XCTAssertEqual(try setting("accounts.home.free").value, .yesNo(false))
        let key = try setting("accounts.home.has_key")
        XCTAssertEqual(key.value, .yesNo(true))
        XCTAssertTrue(key.fixed)
        XCTAssertFalse(key.canChange, "shown, never changed")
        let levels = try setting("people.ben.levels")
        XCTAssertEqual(levels.kind, .choices)
        XCTAssertEqual(levels.value, .list(["quick", "normal"]))
        XCTAssertEqual(levels.normal, .list(["quick", "normal", "deep"]))
        XCTAssertEqual(levels.choices, ["quick", "normal", "deep"])
        XCTAssertTrue(levels.changed)
        XCTAssertEqual(try setting("people.ann.dollars_a_day").value, .none, "null: no limit")
        let limit = try setting("people.ben.dollars_a_day")
        XCTAssertEqual(limit.kind, .number)
        XCTAssertEqual(limit.value, .number(2))
        XCTAssertEqual(limit.normal, .none)
        XCTAssertEqual(try setting("people.ann.web").risks, ["share"])
    }

    func testANumberIsReadAndSentAsWrittenWithoutABinaryTail() async throws {
        let body = #"""
            {"version": 5, "text": "", "settings": [{"key": "people.ben.dollars_a_day", "says": "", "value": 2.35,
              "normal": null, "changed": true, "kind": "number", "choices": null, "risks": ["money"], "fixed": false}]}
            """#
        server.on("GET /settings/family", .json(200, body))
        server.on("PATCH /settings/family", .json(200, body))

        let read = try await settings.file("family")
        XCTAssertEqual(read.settings.first?.value, .number(Decimal(string: "2.35")!))
        _ = try await settings.change(["people.ben.dollars_a_day": .number(Decimal(string: "0.1")!)], in: "family",
                                      version: 5)

        let sent = String(decoding: try XCTUnwrap(server.requests.last?.body), as: UTF8.self)
        XCTAssertTrue(sent.contains(#""people.ben.dollars_a_day":0.1}"#), sent)
    }

    /// A newer server may have a kind this version does not know, or a value in a form it cannot read. Both are
    /// kept with what they say and are not changeable: a setting with `risks` is always on a page, so none may drop
    /// out of the list. The rest of the file is still there.
    func testWhatThisVersionDoesNotKnowOfASettingDoesNotLoseTheFile() async throws {
        server.on("GET /settings/mine", .json(200, #"""
            {"version": 9, "text": "{}", "settings": [
              {"key": "colour", "says": "The colour", "value": "#ff0000", "normal": "#000000", "changed": true,
               "kind": "colour", "choices": null, "risks": [], "fixed": false, "new_field": 1},
              {"key": "nested", "says": "Who may pay", "value": {"a": 1}, "normal": null, "changed": true,
               "kind": "text", "risks": ["money"]},
              {"key": "look", "value": "dark", "kind": "choice", "choices": ["device", "light", "dark"]}
            ]}
            """#))

        let mine = try await settings.file("mine")

        XCTAssertEqual(mine.settings.map(\.key), ["colour", "nested", "look"])
        XCTAssertEqual(mine.settings[0].kind, .other("colour"))
        XCTAssertFalse(mine.settings[0].canChange)
        // A value in a form this version cannot read: still there, with what it says and its risks.
        XCTAssertEqual(mine.settings[1].value, .unreadable)
        XCTAssertEqual(mine.settings[1].says, "Who may pay")
        XCTAssertEqual(mine.settings[1].risks, ["money"])
        XCTAssertTrue(mine.settings[1].changed)
        XCTAssertFalse(mine.settings[1].canChange, "what cannot be shown cannot be changed here")
        // What is missing counts as empty: no normal is the value itself, as for a project's name.
        XCTAssertEqual(mine.settings[2].normal, .text("dark"))
        XCTAssertFalse(mine.settings[2].changed)
        XCTAssertEqual(mine.settings[2].risks, [])
        XCTAssertTrue(mine.settings[2].canChange)
    }

    /// Every setting of the contract's examples has a short name for its row: never empty, and at most 30 characters.
    /// In the family's file no two under one account or member have the same.
    func testEverySettingOfTheExamplesHasAShortNameForItsRow() throws {
        for example in ["settings_mine", "settings_project", "settings_family"] {
            let file = try BackendSettings.read(example, (Data(Contract.text(example).utf8), 200))
            XCTAssertFalse(file.settings.isEmpty, example)
            for setting in file.settings {
                XCTAssertFalse(setting.name.isEmpty, "\(example) \(setting.key)")
                XCTAssertLessThanOrEqual(setting.name.count, 30, "\(example) \(setting.key)")
                XCTAssertNotEqual(setting.name, setting.says, "\(example) \(setting.key)")
            }
            let rows = file.settings.map { ($0.about ?? "") + "|" + $0.name }
            XCTAssertEqual(Set(rows).count, rows.count, "\(example): two rows that read the same")
        }
    }

    /// The family's file says whom or what a setting is about: the name of a member or of an account, for a heading.
    /// A server that does not say it yet gives none.
    func testWhomASettingIsAboutIsReadWhenTheServerSaysIt() async throws {
        server.on("GET /settings/family", .json(200, #"""
            {"version": 1, "text": "", "settings": [
              {"key": "people.mem_1.web", "says": "Marcel may search the web for Ann", "value": true,
               "normal": true, "changed": false, "kind": "yes_no", "about": "Ann"},
              {"key": "accounts.home.free", "says": "\"home\" costs nothing", "value": false, "kind": "yes_no",
               "about": null},
              {"key": "people.mem_2.web", "says": "Marcel may search the web for Ben", "value": true,
               "kind": "yes_no"}
            ]}
            """#))

        let family = try await settings.file("family")

        XCTAssertEqual(family.settings.map(\.about), ["Ann", nil, nil])
    }

    // MARK: Saving

    func testAChangeNamesItsSettingsAndTheVersionThatWasRead() async throws {
        server.on("PATCH /settings/mine", .json(200, Contract.text("settings_mine")))

        let after = try await settings.change(["marcel.tone": .text("playful"), "look": .none], in: "mine", version: 3)

        XCTAssertEqual(after.version, 4, "the file as it is after")
        XCTAssertEqual(asked(), ["PATCH /settings/mine"])
        let request = try XCTUnwrap(server.requests.first)
        XCTAssertEqual(request.headers["Content-Type"], "application/json")
        let sent = try XCTUnwrap(request.json)
        XCTAssertEqual(sent["version"] as? Int, 3)
        let changes = try XCTUnwrap(sent["changes"] as? [String: Any])
        XCTAssertEqual(changes.keys.sorted(), ["look", "marcel.tone"])
        XCTAssertEqual(changes["marcel.tone"] as? String, "playful")
        XCTAssertTrue(changes["look"] is NSNull, "null puts a setting back to normal")
    }

    func testEveryKindOfValueIsSentAsJSONHasIt() async throws {
        server.on("PATCH /settings/family", .json(200, Contract.text("settings_family")))

        _ = try await settings.change([
            "people.ben.levels": .list(["quick"]), "people.ben.web": .yesNo(false), "people.ben.dollars_a_day": .number(5),
            "accounts.work": .none,
        ], in: "family", version: 3)

        let changes = try XCTUnwrap(server.requests.first?.json?["changes"] as? [String: Any])
        XCTAssertEqual(changes["people.ben.levels"] as? [String], ["quick"])
        let web = try XCTUnwrap(changes["people.ben.web"] as? NSNumber)
        XCTAssertTrue(CFGetTypeID(web) == CFBooleanGetTypeID(), "false, not 0")
        XCTAssertEqual(changes["people.ben.dollars_a_day"] as? Int, 5)
        XCTAssertTrue(changes["accounts.work"] is NSNull)
    }

    func testTheWholeFileIsSentAsTheMemberTypedIt() async throws {
        server.on("PUT /settings/mine", .json(200, Contract.text("settings_mine")))
        let typed = "{\n  // mine\n  \"look\": \"dark\",\n}\n"

        let after = try await settings.write(typed, to: "mine", version: 4)

        XCTAssertEqual(after.settings.count, 6)
        let sent = try XCTUnwrap(server.requests.first?.json)
        XCTAssertEqual(sent["version"] as? Int, 4)
        XCTAssertEqual(sent["text"] as? String, typed)
        XCTAssertEqual(sent.keys.sorted(), ["text", "version"])
    }

    // MARK: What can go wrong

    func testMistakesComeTogetherEachWithItsLineAndItsSetting() async throws {
        server.on("PUT /settings/mine", .json(422, Contract.text("settings_mistakes")))
        await XCTAssertThrowsErrorAsync(try await settings.write("{}", to: "mine", version: 4)) {
            XCTAssertEqual($0 as? SettingsError, .mistakes([
                SettingsMistake(line: 3, key: "look", says: #""drak" is not a choice for "look". Did you mean "dark"?"#),
            ]))
        }
        // About the text itself: no setting. In a change: no line.
        server.on("PATCH /settings/mine", .json(422, #"""
            {"mistakes": [{"line": 0, "key": null, "says": "This is not JSON."},
                          {"line": 0, "key": "look", "says": "\"drak\" is not a choice."}]}
            """#))
        await XCTAssertThrowsErrorAsync(try await settings.change(["look": .text("drak")], in: "mine", version: 4)) {
            XCTAssertEqual($0 as? SettingsError, .mistakes([
                SettingsMistake(line: 0, key: nil, says: "This is not JSON."),
                SettingsMistake(line: 0, key: "look", says: #""drak" is not a choice."#),
            ]))
        }
    }

    /// What the member reads is the server's own sentence, in their language. The app adds no words of its own.
    func testSavedInBetweenGoneSignedOutAndOutOfReachEachSaySo() async {
        let between = "Somebody saved these settings in between. Read them again."
        server.on("PATCH /settings/mine", .json(409, #"{"detail": "\#(between)"}"#))
        await XCTAssertThrowsErrorAsync(try await settings.change([:], in: "mine", version: 1)) {
            XCTAssertEqual($0 as? SettingsError, .savedInBetween(between))
            XCTAssertEqual(($0 as? SettingsError)?.sentence, between)
        }
        let noFile = "Er is geen bestand met instellingen met die naam."
        server.on("GET /settings/projects/prj_old", .json(404, #"{"detail": "\#(noFile)"}"#))
        await XCTAssertThrowsErrorAsync(try await settings.file("projects/prj_old")) {
            XCTAssertEqual($0 as? SettingsError, .gone(noFile))
            XCTAssertEqual(($0 as? SettingsError)?.sentence, noFile)
        }
        // A server that says nothing with it: still known for what it is, with the app's sentence for a refusal.
        server.on("PUT /settings/mine", .status(409))
        await XCTAssertThrowsErrorAsync(try await settings.write("{}", to: "mine", version: 1)) {
            XCTAssertEqual($0 as? SettingsError, .savedInBetween(""))
            XCTAssertEqual(($0 as? SettingsError)?.sentence,
                           TransportError.refused(409).sentence(assistant: Assistant.marcel.name))
        }
        server.on("GET /settings", .status(401))
        await XCTAssertThrowsErrorAsync(try await settings.files()) { XCTAssertEqual($0 as? SettingsError, .signedOut) }
        server.on("GET /settings", .offline)
        await XCTAssertThrowsErrorAsync(try await settings.files()) { XCTAssertEqual($0 as? SettingsError, .outOfReach) }
        server.on("GET /settings", .status(500))
        await XCTAssertThrowsErrorAsync(try await settings.files()) {
            XCTAssertEqual($0 as? SettingsError, .unexpected(500))
        }
    }

    /// The family's AI accounts cannot be read on the server: its own sentence, not "out of reach".
    func testTheServersOwnSentenceIsTold() async {
        let sentence = "Marcel cannot answer now: the family's AI accounts cannot be read on the server."
        server.on("GET /settings/family", .json(503, #"{"detail": "\#(sentence)"}"#))
        await XCTAssertThrowsErrorAsync(try await settings.file("family")) {
            XCTAssertEqual($0 as? SettingsError, .said(sentence))
            XCTAssertEqual(($0 as? SettingsError)?.sentence, sentence)
        }
        // A 422 that is no list of mistakes still says what the server said.
        server.on("PATCH /settings/mine", .json(422, #"{"detail": "The body is not as expected."}"#))
        await XCTAssertThrowsErrorAsync(try await settings.change([:], in: "mine", version: 1)) {
            XCTAssertEqual($0 as? SettingsError, .said("The body is not as expected."))
        }
    }

    func testWithoutASignInNothingIsAsked() async throws {
        try tokens.delete()
        await XCTAssertThrowsErrorAsync(try await settings.files()) { XCTAssertEqual($0 as? SettingsError, .signedOut) }
        XCTAssertEqual(server.requests.count, 0)
    }
}

/// The made-up settings of the demo and the pictures are the contract's examples, and change as the server's do.
final class DemoSettingsTests: XCTestCase {
    func testTheyAreTheContractsExamplesAndAParentHasTheFamilysFileToo() async throws {
        let plain = DemoSettings()
        let names = try await plain.files()
        XCTAssertEqual(names, ["mine", "projects/prj_garden", "projects/prj_taxes"])
        let mine = try await plain.file("mine")
        XCTAssertEqual(mine.settings.map(\.key),
                       ["look", "language", "quiet_hours", "marcel.name", "marcel.tone", "marcel.model"])
        XCTAssertEqual(mine.settings.first?.says, "Light, dark, or the same as your device")
        XCTAssertEqual(mine.settings.first?.value, .text("device"), "the demo follows the device")
        // Each with the short name the contract's example gives it.
        for (example, demo) in [("settings_mine", "mine"), ("settings_project", "projects/prj_garden")] {
            let contract = try BackendSettings.read(example, (Data(Contract.text(example).utf8), 200))
            let shown = try await plain.file(demo)
            XCTAssertEqual(shown.settings.map(\.name), contract.settings.map(\.name), example)
        }
        XCTAssertEqual(mine.settings.filter(\.changed).map(\.key), ["marcel.tone"])
        let garden = try await plain.file("projects/prj_garden")
        XCTAssertEqual(garden.settings.count, 5)
        let taxes = try await plain.file("projects/prj_taxes")
        XCTAssertEqual(taxes.settings.first?.value, .text("Taxes 2026"))
        XCTAssertEqual(taxes.settings.filter(\.changed), [])
        do {
            _ = try await plain.file("family")
            XCTFail("a member who is no parent has no family file")
        } catch {
            XCTAssertEqual(error as? SettingsError, .gone(""))
        }

        let parent = DemoSettings(parent: true)
        let files = try await parent.files()
        XCTAssertEqual(files, ["mine", "family", "projects/prj_garden", "projects/prj_taxes"])
        let family = try await parent.file("family")
        XCTAssertEqual(family.settings.count, 20, "two accounts, the second without its key, and two members")
        let example = try BackendSettings.read("family", (Data(Contract.text("settings_family").utf8), 200))
        XCTAssertEqual(family.settings.map(\.name), example.settings.map(\.name))
        // The server says whom each setting is about, and what to do about a key that is not there.
        XCTAssertEqual(Set(family.settings.compactMap(\.about)), ["home", "work", "Ann", "Ben"])
        let noKey = try XCTUnwrap(family.settings.first { $0.key == "accounts.work.has_key" })
        XCTAssertEqual(noKey.value, .yesNo(false))
        XCTAssertTrue(noKey.changed, "it stands with what was changed, where a page begins")
        XCTAssertEqual(noKey.says, "The server has no key for \"work\": put MARCEL_KEY_WORK in the server's secrets file")
    }

    func testAChangeIsAppliedAndTheVersionGoesUpAndAnOldVersionIsRefused() async throws {
        let demo = DemoSettings()

        let dark = try await demo.change(["marcel.tone": .text("playful"), "look": .text("dark")], in: "mine", version: 4)
        XCTAssertEqual(dark.settings.first { $0.key == "look" }?.changed, true)
        let after = try await demo.change(["look": .none], in: "mine", version: 5)

        XCTAssertEqual(after.version, 6)
        XCTAssertEqual(after.settings.first { $0.key == "marcel.tone" }?.value, .text("playful"))
        let look = try XCTUnwrap(after.settings.first { $0.key == "look" })
        XCTAssertEqual(look.value, .text("device"))
        XCTAssertFalse(look.changed)
        do {
            _ = try await demo.change(["look": .text("dark")], in: "mine", version: 4)
            XCTFail("an old version was taken")
        } catch {
            XCTAssertEqual(error as? SettingsError,
                           .savedInBetween("Somebody saved these settings in between. Read them again."))
        }
    }

    /// The demo's files have their text too, written from the values as the server writes it: a line of explanation
    /// above each setting, and a key with a dot nested.
    func testTheDemosTextIsWrittenFromTheValuesAsTheContractsExampleIs() async throws {
        let demo = DemoSettings()
        // The example has the look on dark; put the demo there to compare word for word.
        let mine = try await demo.change(["look": .text("dark")], in: "mine", version: 4)
        let example = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(Contract.text("settings_mine").utf8))
            as? [String: Any])

        XCTAssertEqual(mine.text, example["text"] as? String)

        let project = try await demo.file("projects/prj_garden")
        let written = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(Contract.text("settings_project").utf8))
            as? [String: Any])
        XCTAssertEqual(project.text, written["text"] as? String)
    }

    func testForAPictureItCanRefuseOnceAndHaveSomebodyElseSave() async throws {
        let look = Setting(key: "look", says: "Light or dark", value: .text("dark"), normal: .text("device"),
                           changed: true, kind: .choice, choices: ["device", "light", "dark"])
        let demo = DemoSettings(files: [SettingsFile(name: "mine", version: 1, text: "", settings: [look])])
        let names = try await demo.files()
        XCTAssertEqual(names, ["mine"])

        await demo.refuseNext(.outOfReach)
        do {
            _ = try await demo.change(["look": .text("light")], in: "mine", version: 1)
            XCTFail("it was not refused")
        } catch {
            XCTAssertEqual(error as? SettingsError, .outOfReach)
        }
        let saved = try await demo.change(["look": .text("light")], in: "mine", version: 1)
        XCTAssertEqual(saved.version, 2, "refused once only")

        await demo.savedElsewhere("look", .text("device"), in: "mine")
        let now = try await demo.file("mine")
        XCTAssertEqual(now.version, 3)
        XCTAssertEqual(now.settings.first?.value, .text("device"))
        XCTAssertEqual(now.settings.first?.changed, false)
    }
}

/// The stream tells of a file of settings (docs/contract.md, "Hearing of changes").
final class SettingsEventsTests: XCTestCase {
    func testAFileOfSettingsIsToldWithItsVersion() {
        var reader = LiveEvents()
        let lines = [
            "event: settings_changed", #"data: {"file": "mine", "version": 5}"#, "",
            "event: changed", #"data: {"number": 12}"#, "",
            "event: settings_changed", #"data: {"file": "family", "version": 2}"#, "",
        ]
        XCTAssertEqual(lines.compactMap { reader.read($0) },
                       [.settingsChanged("mine", 5), .changed(12), .settingsChanged("family", 2)])
    }

    func testOneWithoutItsFileOrItsVersionIsNotTold() {
        var reader = LiveEvents()
        XCTAssertNil(reader.read("event: settings_changed"))
        XCTAssertNil(reader.read(#"data: {"version": 5}"#))
        XCTAssertNil(reader.read("event: settings_changed"))
        XCTAssertNil(reader.read(#"data: {"file": "mine"}"#))
        // Its version is never taken for the main conversation's number.
        XCTAssertNil(reader.read("event: changed"))
        XCTAssertNil(reader.read(#"data: {"file": "mine", "version": 5}"#))
    }
}

private func XCTAssertThrowsErrorAsync<T>(_ call: @autoclosure () async throws -> T, _ check: (Error) -> Void,
                                          file: StaticString = #filePath, line: UInt = #line) async {
    do {
        _ = try await call()
        XCTFail("nothing was thrown", file: file, line: line)
    } catch {
        check(error)
    }
}
