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

    /// The member's own settings, quiet: the field that finds a setting, what was changed, what a wrong value can do
    /// harm with, and "And 4 more" for the rest; then a row for each project's settings.
    func testTheList() async {
        let model = await demo()
        Snapshot.assert(Screen { SettingsListContent(model: model, projects: projects, back: {}) },
                        named: "SettingsList", variants: [.light, .dark, .largestText], padding: 0)
        XCTAssertEqual(model.onThePage(SettingsModel.mine).map(\.key), ["marcel.tone", "marcel.model"])
        XCTAssertEqual(model.foundBySearchOnly(SettingsModel.mine).count, 4)
    }

    /// Words in the field: what was found in every file stands in place of the list, each under its file's name.
    func testWhatTheFieldFound() async {
        let model = await demo()
        await model.openAll()
        Snapshot.assert(Screen { SettingsListContent(model: model, projects: projects, finding: "called", back: {}) },
                        named: "SettingsFound", variants: [.light, .dark], padding: 0)
        Snapshot.assert(Screen { SettingsListContent(model: model, projects: projects, finding: "zebra", back: {}) },
                        named: "SettingsFoundNothing", variants: [.light], padding: 0)
        XCTAssertEqual(SettingsFoundContent.title(of: "mine", projects: projects), "Your settings")
        XCTAssertEqual(SettingsFoundContent.title(of: "family", projects: projects), "The family's settings")
        XCTAssertEqual(SettingsFoundContent.title(of: "projects/prj_garden", projects: projects), "Garden")
        XCTAssertEqual(SettingsFoundContent.title(of: "projects/prj_gone", projects: projects), "projects/prj_gone")
    }

    func testTheSettingsOfAProject() async {
        let model = await demo()
        await model.open("projects/prj_garden")
        Snapshot.assert(Screen { SettingsOfAProjectContent(file: "projects/prj_garden", model: model, projects: projects, back: {}) },
                        named: "SettingsOfAProject", variants: [.light, .dark], padding: 0)
    }

    /// What can stand under a setting: the value somebody else saved meanwhile beside what the member gave, a
    /// mistake in the server's words, a switch that was not saved, a risk, one that only shows how things are, a
    /// model that is none of the choices, and a value this version cannot show.
    func testWhatCanStandUnderASetting() async {
        let client = DemoSettings(files: [SettingsFile(name: "family", version: 3, text: "", settings: [
            Setting(key: "people.ben.dollars_a_day", says: "How many dollars Ben may spend in a day; empty (null) is no limit",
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
        // A switch whose save did not arrive: it shows what the server has, and says beside it what was not saved.
        await client.refuseNext(.outOfReach)
        await model.change("people.ben.web", to: .yesNo(false), in: "family")
        XCTAssertEqual(model.chosen("people.ben.web", in: "family"), .yesNo(true))

        // Nothing was sent after the refusal: the member has not chosen yet.
        XCTAssertEqual(model.kept("people.ben.dollars_a_day", in: "family"), SettingsModel.Kept(
            mine: .number(10), becomes: .number(10), from: .number(2), theirs: .number(5),
            reason: "Somebody saved these settings in between. Read them again."))
        Snapshot.assert(Screen { SettingsFileContent(name: "family", model: model, showsAll: true) },
                        named: "SettingsUnderASetting", variants: [.light, .dark], padding: 0)
    }

    // MARK: The family's settings

    private func parent() async -> SettingsModel {
        let model = SettingsModel(client: DemoSettings(parent: true))
        await model.reload()
        await model.open(SettingsModel.mine)
        await model.open(SettingsModel.family)
        return model
    }

    /// For the owner and parents. First what most parents change: who may spend what, and the web on or off. One tap
    /// further, on the same page: each AI account under its name, to take away, and the way to a new one.
    func testTheFamilysSettings() async {
        let model = await parent()
        Snapshot.assert(Screen { SettingsOfAProjectContent(file: SettingsModel.family, model: model, back: {}) {} },
                        named: "SettingsFamily", variants: [.light, .dark], padding: 0)
        Snapshot.assert(Screen {
            SettingsOfAProjectContent(file: SettingsModel.family, model: model, showsAll: true, back: {}) {}
        }, named: "SettingsFamilyAll", variants: [.light], padding: 0)
        XCTAssertEqual(model.groups(SettingsModel.family, all: false).flatMap(\.settings).map(\.key), [
            "accounts.work.has_key",
            "people.ann.dollars_a_day", "people.ann.web", "people.ben.levels", "people.ben.dollars_a_day", "people.ben.web",
        ], "what most parents change, and what was changed: a key that is not there among it")
        // The heading of a group is the name the server gives; who uses an account is told by name.
        XCTAssertEqual(model.groups(SettingsModel.family, all: false).map(\.title), ["work", "Ann", "Ben"])
        XCTAssertEqual(FamilyWords.whoUses(model.users(of: "home")), "Ann and Ben use this account now.")
        XCTAssertEqual(FamilyWords.whoUses(model.users(of: "work")), "No member uses this account now.")
        // A parent has a row for it under their own settings; another member has none.
        Snapshot.assert(Screen { SettingsListContent(model: model, projects: projects, back: {}) },
                        named: "SettingsListOfAParent", variants: [.light], padding: 0)
        let member = await demo()
        XCTAssertFalse(member.files.contains(SettingsModel.family))
    }

    /// A new account is a page of its own, one step down.
    func testANewAccount() async {
        let model = await parent()
        Snapshot.assert(Screen { NewAccountContent(model: model, back: {}, done: {}) }, named: "SettingsFamilyNewAccount",
                        variants: [.light, .dark], padding: 0)
        XCTAssertEqual(YourMarcelScreen.place(of: .settings), .settings)
    }

    /// The question before an account is taken away names who uses it now: by name where the server gives names,
    /// else by how many.
    func testTheQuestionBeforeAnAccountGoesSaysWhoUsesItNow() {
        XCTAssertEqual(FamilyWords.asks("work"), "Take the account “work” away?")
        XCTAssertEqual(FamilyWords.whoUses(SettingsModel.Users(names: [], count: 0)), "No member uses this account now.")
        XCTAssertEqual(FamilyWords.whoUses(SettingsModel.Users(names: ["Ann"], count: 1)), "Ann uses this account now.")
        XCTAssertEqual(FamilyWords.whoUses(SettingsModel.Users(names: ["Ann", "Ben"], count: 2)),
                       "Ann and Ben use this account now.")
        XCTAssertEqual(FamilyWords.whoUses(SettingsModel.Users(names: [], count: 1)), "1 member uses this account now.")
        XCTAssertEqual(FamilyWords.whoUses(SettingsModel.Users(names: [], count: 3)), "3 members use this account now.")
        // Names for some only: counted, never a list that leaves somebody out.
        XCTAssertEqual(FamilyWords.whoUses(SettingsModel.Users(names: ["Ann"], count: 2)), "2 members use this account now.")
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
        XCTAssertEqual(SettingWords.words(.text("Juno")), "Juno")
        XCTAssertEqual(SettingWords.words(.number(Decimal(string: "2.35")!)), "2.35")
        XCTAssertEqual(SettingWords.words(.number(2)), "2")
        XCTAssertEqual(SettingWords.words(.yesNo(true)), "Yes")
        XCTAssertEqual(SettingWords.words(.yesNo(false)), "No")
        XCTAssertEqual(SettingWords.words(.none), "")
    }

    /// The buttons say what a family says, not what the file says: the app has its own words for the choices it
    /// knows, by the setting they are a choice of. What it does not know stands as the server gives it.
    func testAKnownChoiceHasTheAppsOwnWordAndAnUnknownOneStandsAsItIs() {
        XCTAssertEqual(["device", "light", "dark"].map { SettingWords.choice($0, key: "look") },
                       ["Same as this device", "Light", "Dark"])
        XCTAssertEqual(["device", "en", "nl"].map { SettingWords.choice($0, key: "language") },
                       ["Same as this device", "English", "Nederlands"])
        XCTAssertEqual(["plain", "warm", "playful"].map { SettingWords.choice($0, key: "marcel.tone") },
                       ["Plain", "Warm", "Playful"], "the words Behaviour uses")
        XCTAssertEqual(SettingWords.choice("warm", key: "sidekick.tone"), "Warm")
        XCTAssertEqual(["auto", "quick", "normal", "deep"].map { SettingWords.choice($0, key: "marcel.model") },
                       ["Auto", "Quick", "Normal", "Deep"])
        XCTAssertEqual(SettingWords.choice("auto", key: "sidekick.model"), "Auto")
        XCTAssertEqual(SettingWords.words(.list(["quick", "normal"]), key: "people.ben.levels"), "Quick, Normal")
        // An exact model, a provider, a tone a newer server has: as they come.
        XCTAssertEqual(SettingWords.choice("anthropic:claude-opus-5-6", key: "marcel.model"), "anthropic:claude-opus-5-6")
        XCTAssertEqual(SettingWords.choice("anthropic", key: "accounts.home.provider"), "anthropic")
        XCTAssertEqual(SettingWords.choice("gruff", key: "marcel.tone"), "gruff")
        XCTAssertEqual(SettingWords.choice("light", key: "marcel.name"), "light", "only for the setting it is a choice of")
        // "Back to normal" and the two buttons of a clash use the same words.
        XCTAssertEqual(SettingWords.named(.text("plain"), key: "marcel.tone", kind: .choice), "“Plain”")
        XCTAssertEqual(SettingWords.keepMine(.text("plain"), over: .text("playful"), key: "marcel.tone", kind: .choice),
                       "Save “Plain”. It replaces “Playful”.")
    }

    /// For a number, no value is no limit: never "nothing", which a parent reads as nothing to spend.
    func testNoNumberIsNoLimitEverywhere() {
        XCTAssertEqual(SettingWords.words(.none, key: "people.ben.dollars_a_day", kind: .number), "No limit")
        XCTAssertEqual(SettingWords.named(.none, kind: .number), "“No limit”")
        XCTAssertEqual(SettingWords.keepMine(.none, over: .number(8), kind: .number), "Save “No limit”. It replaces “8”.")
        XCTAssertEqual(SettingWords.letGo(.none, for: .number(8), kind: .number), "Leave it at “8”. “No limit” is not saved.")
        XCTAssertEqual(SettingWords.letGo(.number(10), for: .none, kind: .number), "Leave it at “No limit”. “10” is not saved.")
        XCTAssertEqual(SettingWords.typed(.none), "", "the field itself is empty, and shows the words in grey")
        XCTAssertEqual(SettingWords.typed(.number(Decimal(string: "2.5")!)), "2.5")
        XCTAssertEqual(SettingWords.typed(.text("plain")), "plain", "a field holds the file's own words")
    }

    /// What is typed becomes the value of its kind. A number is digits with at most one separator and one or two
    /// digits behind it; anything else is sent as the words typed, so the server says what is wrong. Never a guess
    /// about an amount of money.
    func testWhatIsTypedBecomesAValueOfItsKindAndAnAmountIsNeverGuessed() {
        XCTAssertEqual(SettingWords.value(typed: "  Juno ", kind: .text), .text("Juno"))
        XCTAssertEqual(SettingWords.value(typed: "22:00-07:00", kind: .time), .text("22:00-07:00"))
        XCTAssertEqual(SettingWords.value(typed: "", kind: .number), SettingValue.none, "empty: no limit")
        XCTAssertEqual(SettingWords.value(typed: "8", kind: .number), .number(8))
        XCTAssertEqual(SettingWords.value(typed: "2.35", kind: .number), .number(Decimal(string: "2.35")!))
        XCTAssertEqual(SettingWords.value(typed: "2,5", kind: .number), .number(Decimal(string: "2.5")!), "a comma as in Dutch")
        for unclear in ["1,000", "1.000", "10.000", "1½", "1.2.3", "-5", "two", "5 ", "1e3", "٣", ".5", "5."] {
            let trimmed = unclear.trimmingCharacters(in: .whitespaces)
            if trimmed == "5" { continue }
            XCTAssertEqual(SettingWords.value(typed: unclear, kind: .number), .text(trimmed), unclear)
        }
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
    }
}
