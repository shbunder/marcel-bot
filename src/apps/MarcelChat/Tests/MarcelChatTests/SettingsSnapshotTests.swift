import AvatarKit
import MarcelCore
import PixelKit
import SwiftUI
import XCTest

@testable import MarcelChat

/// The settings as they look on the iPhone, light and dark, and the app's own few words around a setting. The same
/// list stands in the Mac's window (src/apps/mac), which has pictures of its own.
@MainActor
final class SettingsSnapshotTests: XCTestCase {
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

    private let projects = [
        Project(id: "prj_garden", name: "Garden", sidekick: Sidekick(name: "Moss", avatar: "frog", tone: "warm", model: "auto")),
        Project(id: "prj_taxes", name: "Taxes 2026", sidekick: Sidekick(name: "Abacus", avatar: "owl", tone: "plain", model: "auto")),
    ]

    private func demo() async -> SettingsModel {
        let model = SettingsModel(client: DemoSettings())
        await model.reload()
        await model.open(SettingsModel.mine)
        return model
    }

    /// The member's own settings: what was changed first, each with the server's line above it; then a row for each
    /// project's settings.
    func testTheList() async {
        let model = await demo()
        Snapshot.assert(Screen { SettingsListContent(model: model, projects: projects, back: {}) },
                        named: "SettingsList", variants: [.light, .dark, .largestText], padding: 0)
    }

    func testTheSettingsOfAProject() async {
        let model = await demo()
        await model.open("projects/prj_garden")
        Snapshot.assert(Screen { SettingsOfAProjectContent(file: "projects/prj_garden", model: model, projects: projects, back: {}) },
                        named: "SettingsOfAProject", variants: [.light, .dark], padding: 0)
    }

    /// What can stand under a setting: the value somebody else saved meanwhile beside what the member gave, a
    /// mistake in the server's words, a risk, one that only shows how things are, a model that is none of the
    /// choices, and a value this version cannot show.
    func testWhatCanStandUnderASetting() async {
        let client = DemoSettings(files: [SettingsFile(name: "family", version: 3, text: "", settings: [
            Setting(key: "people.ben.dollars_a_day", says: "How many dollars Ben may spend in a day; null is no limit",
                    value: .number(2), normal: .none, changed: true, kind: .number, risks: ["money"]),
            Setting(key: "accounts.home.normal", says: "The model of \"home\" for normal work: Marcel, the sidekicks and jobs",
                    value: .text("claude-sonnet-5-6"), normal: .text("claude-sonnet-5-6"), changed: false, kind: .text,
                    risks: ["money"]),
            Setting(key: "people.ben.web", says: "Whether Marcel may search the web and read pages for Ben",
                    value: .yesNo(true), normal: .yesNo(true), changed: false, kind: .yesNo, risks: ["share"]),
            Setting(key: "accounts.home.has_key", says: "Whether the server has the key of \"home\"", value: .yesNo(true),
                    normal: .yesNo(true), changed: false, kind: .yesNo, fixed: true),
            Setting(key: "people.ben.model", says: "Which AI Ben's Marcel uses: auto, quick, normal, deep, or an exact model",
                    value: .text("anthropic:claude-opus-5-6"), normal: .text("auto"), changed: true, kind: .choice,
                    choices: ["auto", "quick", "normal"]),
            Setting(key: "people.ben.pays", says: "Who pays for Ben", value: .unreadable, normal: .none, changed: false,
                    kind: .text, risks: ["later"]),
        ])])
        let model = SettingsModel(client: client)
        await model.reload()
        await model.open("family")
        // Somebody else gave Ben 5 dollars a day while this member typed 10.
        await client.savedElsewhere("people.ben.dollars_a_day", .number(5), in: "family")
        await model.change("people.ben.dollars_a_day", to: .number(10), in: "family")
        await client.refuseNext(.mistakes([SettingsMistake(
            line: 0, key: "accounts.home.normal", says: "\"claude-sonet\" is not a model the price list knows.")]))
        await model.change("accounts.home.normal", to: .text("claude-sonet"), in: "family")

        // Nothing was sent after the refusal: the member has not chosen yet.
        XCTAssertEqual(model.kept("people.ben.dollars_a_day", in: "family"),
                       SettingsModel.Kept(mine: .number(10), theirs: .number(5)))
        Snapshot.assert(Screen { SettingsFileContent(name: "family", model: model) }, named: "SettingsUnderASetting",
                        variants: [.light, .dark], padding: 0)
    }

    /// "Your Marcel" has a row for the settings when the app can show them.
    func testYourMarcelHasARowForTheSettings() {
        let juno = Assistant(name: "Juno", tone: "warm", avatar: "axolotl")
        Snapshot.assert(Screen { YourMarcelContent(assistant: juno, needsYou: 0, devices: true, settings: true, back: {}) { _ in } }
            .memberAvatar(juno.look), named: "YourMarcelWithSettings", variants: [.light], padding: 0)
        XCTAssertEqual(YourMarcelRow.rows(juno, needsYou: 0, devices: true, settings: true).map(\.id),
                       [.lookAndName, .behaviour, .connections, .devices, .settings, .thisPhone])
        XCTAssertEqual(YourMarcelRow.rows(juno, needsYou: 0).map(\.id), [.lookAndName, .behaviour, .connections, .thisPhone])
        XCTAssertEqual(YourMarcelScreen.place(of: .settings), .settings)
    }

    // MARK: The app's own words

    func testAValueIsWrittenAsTheMemberReadsIt() {
        XCTAssertEqual(SettingWords.words(.text("warm")), "warm")
        XCTAssertEqual(SettingWords.words(.number(Decimal(string: "2.35")!)), "2.35")
        XCTAssertEqual(SettingWords.words(.number(2)), "2")
        XCTAssertEqual(SettingWords.words(.list(["quick", "normal"])), "quick, normal")
        XCTAssertEqual(SettingWords.words(.yesNo(true)), "Yes")
        XCTAssertEqual(SettingWords.words(.yesNo(false)), "No")
        XCTAssertEqual(SettingWords.words(.none), "")
    }

    /// What is typed becomes the value of its kind. What is no number is sent as it is: the server then says what is
    /// wrong, in its own sentence.
    func testWhatIsTypedBecomesAValueOfItsKind() {
        XCTAssertEqual(SettingWords.value(typed: "  Juno ", kind: .text), .text("Juno"))
        XCTAssertEqual(SettingWords.value(typed: "22:00-07:00", kind: .time), .text("22:00-07:00"))
        XCTAssertEqual(SettingWords.value(typed: "2.35", kind: .number), .number(Decimal(string: "2.35")!))
        XCTAssertEqual(SettingWords.value(typed: "2,5", kind: .number), .number(Decimal(string: "2.5")!), "a comma as in Dutch")
        XCTAssertEqual(SettingWords.value(typed: "", kind: .number), SettingValue.none, "empty: no limit")
        XCTAssertEqual(SettingWords.value(typed: "two", kind: .number), .text("two"))
        XCTAssertEqual(SettingWords.value(typed: "1.2.3", kind: .number), .text("1.2.3"))
        XCTAssertEqual(SettingWords.value(typed: "-5", kind: .number), .text("-5"))
    }

    /// One line for each thing a wrong value can do. In the family's file "yours" would not be right; and a word this
    /// version does not know still says something.
    func testEachRiskHasALineAndAnUnknownOneStillSaysToTakeCare() {
        XCTAssertEqual(SettingWords.risks(["money", "share", "send"]), [
            "A wrong value here can cost money.",
            "A wrong value here can show something of yours to somebody else.",
            "A wrong value here can send something in your name.",
        ])
        XCTAssertEqual(SettingWords.risks(["share"], family: true),
                       ["A wrong value here can show something of a member to somebody else."])
        XCTAssertEqual(SettingWords.risks(["later"]), ["Take care with this one."])
        XCTAssertEqual(SettingWords.risks([]), [])
    }

    /// Each of the two buttons says what becomes of both values.
    func testKeepingAndLettingGoEachSayWhatBecomesOfBothValues() {
        XCTAssertEqual(SettingWords.keepMine(.text("Juno"), over: .text("Otto")), "Save “Juno”. It replaces “Otto”.")
        XCTAssertEqual(SettingWords.letGo(.text("Juno"), for: .text("Otto")), "Leave it at “Otto”. “Juno” is not saved.")
        XCTAssertEqual(SettingWords.keepMine(.number(10), over: .none), "Save “10”. It replaces nothing.")
        XCTAssertEqual(SettingWords.letGo(.none, for: .number(5)), "Leave it at “5”. nothing is not saved.")
    }
}
