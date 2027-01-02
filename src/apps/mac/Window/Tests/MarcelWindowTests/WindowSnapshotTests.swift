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
    /// The day of the made-up conversation: Thursday 15 January 2026.
    static let asked = Date(timeIntervalSince1970: 1_768_478_400)
    /// The day the pictures are drawn on, whatever day the test runs: two days later in the same year, so that the
    /// day line is the date without "Today" and without a year. With the real day the pictures changed at New Year.
    static let drawnOn = asked.addingTimeInterval(2 * 24 * 3600)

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
    private func signedIn(projects: Bool = false) async -> PhoneModel {
        // Without projects unless a picture is about them: the strip then holds Marcel alone, as before.
        let phone = WindowStart.demo(asked: Self.asked, projects: projects).phone
        await phone.member?.chat.reload()
        return phone
    }

    private func window(_ model: WindowModel, _ phone: PhoneModel, newDevice: NewDeviceModel? = nil,
                        lending: LentFoldersModel? = nil, drawnOn: Date = WindowSnapshotTests.drawnOn) -> some View {
        MarcelWindow(model: model, phone: phone,
                     lending: lending ?? LentFoldersModel(store: MadeUpFolders(), pretending: .on), app: Self.app,
                     signIn: NeverAnswers(), newDevice: newDevice)
            .environment(\.countsDaysFrom, drawnOn)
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

    /// The day above the messages follows the moment a picture gives, never the clock of the day the test runs. So
    /// the same conversation is drawn twice more: on its own day it says "Today", and a year on it names the year.
    /// Drawn by the clock, these two would fail on every day but one, and the others failed at New Year.
    func testTheDayLineFollowsTheMomentOfThePictureNotTheClock() async {
        let phone = await signedIn()
        Snapshot.assert(window(model(), phone, drawnOn: Self.asked.addingTimeInterval(3600)),
                        named: "ConversationOnItsOwnDay", size: Self.size, variants: [.light])
        Snapshot.assert(window(model(), phone, drawnOn: Self.asked.addingTimeInterval(366 * 24 * 3600)),
                        named: "ConversationAYearOn", size: Self.size, variants: [.light])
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

    /// A project chosen in the strip: its own page in the middle, and the talk with its sidekick at the right.
    func testAProject() async throws {
        let phone = await signedIn(projects: true)
        let member = try XCTUnwrap(phone.member)
        await member.projects.reload()
        await member.devices.load()
        let garden = try XCTUnwrap(member.projects.project("prj_garden"))
        await member.projects.chat(garden).reload()
        // The project's own settings stand on its page, under what waits.
        await member.settings.reload()
        await member.settings.open(SettingsModel.file(ofProject: "prj_garden"))
        let places = member.projects.projects.map { Place(id: $0.id, name: $0.name, avatar: $0.sidekick.assistant.look) }
        XCTAssertEqual(places.map(\.name), ["Garden", "Taxes 2026"])
        let window = model()
        // The sidekick stands still for its picture: its talk loads as it shows, and would catch it mid-breath.
        Snapshot.assert(self.window(window, phone).environment(\.avatarsDrawnStill, true), named: "Project",
                        size: Self.size, before: {
            window.signedIn = true
            window.show(places)
            window.choose("prj_garden")
        })
        // With the projects in the strip, Marcel's own place looks as before but for the two animals under it.
        Snapshot.assert(self.window(window, phone).environment(\.avatarsDrawnStill, true), named: "ProjectsInTheStrip",
                        size: Self.size, variants: [.light],
                        before: {
                            window.signedIn = true
                            window.show(places)
                            window.choose("marcel")
                        })
    }

    /// Making a project: the form in the middle, with its sidekick ready and this Mac's lent folders to tick.
    func testMakingAProject() async throws {
        let phone = await signedIn(projects: true)
        let member = try XCTUnwrap(phone.member)
        await member.projects.reload()
        let places = member.projects.projects.map { Place(id: $0.id, name: $0.name, avatar: $0.sidekick.assistant.look) }
        let window = model()
        let making = {
            window.signedIn = true
            window.show(places)
            window.startProject()
        }
        Snapshot.assert(self.window(window, phone).environment(\.avatarsDrawnStill, true), named: "NewProject",
                        size: Self.size, before: making)
        // In the smallest window the form still reaches its folders.
        Snapshot.assert(self.window(window, phone).environment(\.avatarsDrawnStill, true), named: "NewProjectSmallest",
                        size: MarcelWindow.smallest, variants: [.light], before: making)
    }

    /// A folder chosen in the form was refused: the form says why, under its folders.
    func testMakingAProjectWithAFolderThatWasRefused() async throws {
        let phone = await signedIn(projects: true)
        let form = try XCTUnwrap(MarcelWindow.newProject(for: phone.member))
        let lent: [LentFolderStore.Lent] = [
            .init(id: "fld_garden", name: "Garden plans", path: "/Users/sam/Documents/Garden plans", isThere: true),
        ]
        let said = NewProjectPage.take(.refused(LendRefused.holdsSecrets.sentence), form: form, lent: lent,
                                       home: "/Users/sam")
        let page = OnASheet {
            NewProjectForm(model: form, folderProblem: said, chooseFolder: {}, made: { _ in })
                .padding(28)
                .frame(width: 520, alignment: .leading)
        }
        Snapshot.assert(page.environment(\.avatarsDrawnStill, true), named: "NewProjectFolderRefused",
                        size: CGSize(width: 576, height: 640))
    }

    func testANewProjectStartsWithAnAnimalNoOtherBotOfTheMemberHasAndThisMacsFolders() async throws {
        let phone = await signedIn(projects: true)
        let member = try XCTUnwrap(phone.member)
        await member.projects.reload()
        let form = try XCTUnwrap(MarcelWindow.newProject(for: member))
        XCTAssertFalse(["frog", "owl"].contains(form.avatar.code), "the garden has the frog and the taxes the owl")
        XCTAssertFalse(form.sidekickName.isEmpty)
        XCTAssertNil(MarcelWindow.newProject(for: nil))

        let lent = [LentFolderStore.Lent(id: "fld_a", name: "Garden plans", path: "/Users/sam/Documents/Garden plans", isThere: true),
                    LentFolderStore.Lent(id: "fld_b", name: "Photos 2025", path: "/Volumes/Backup/Photos 2025", isThere: false)]
        XCTAssertEqual(NewProjectPage.folders(lent, home: "/Users/sam"),
                       [NewProjectModel.Folder(id: "fld_a", name: "Garden plans", place: "~/Documents/Garden plans")],
                       "a folder that cannot be found now is not offered")
    }

    /// More projects than the strip holds: the places scroll, and the plus stays in sight under them.
    func testWithManyProjectsThePlacesScrollAndThePlusStaysInSight() async {
        let animals = ["frog", "owl", "duck", "lion", "tiger", "bat", "rhino", "raccoon", "narwhal", "unicorn",
                       "hedgehog", "crocodile"]
        let many = animals.enumerated().map {
            Project(id: "prj_\($0.offset)", name: "Project \($0.offset)",
                    sidekick: Sidekick(name: "Sidekick \($0.offset)", avatar: $0.element, tone: "plain", model: "auto"))
        }
        let phone = WindowStart.demo(asked: Self.asked, with: many).phone
        await phone.member?.chat.reload()
        await phone.member?.projects.reload()
        let places = many.map { Place(id: $0.id, name: $0.name, avatar: $0.sidekick.assistant.look) }
        let window = model()
        Snapshot.assert(self.window(window, phone).environment(\.avatarsDrawnStill, true), named: "ManyProjects",
                        size: MarcelWindow.smallest, variants: [.light], before: {
                            window.signedIn = true
                            window.show(places)
                        })
        // Thirteen places want far more than the smallest window is tall.
        XCTAssertGreaterThan(Strip.height(places: 13), MarcelWindow.smallest.height)
        XCTAssertEqual(Strip.height(places: 1), 52)
        XCTAssertEqual(Strip.height(places: 0), 0)
    }

    /// One question before a project is deleted. It says what goes and what stays, as the contract's DELETE has it:
    /// the project, its conversation and what waits go; a folder is lent by its Mac, so the folders stay as they are.
    func testTheQuestionBeforeDeletingSaysWhatGoesAndWhatStays() {
        let moss = Sidekick(name: "Moss", avatar: "frog", tone: "warm", model: "auto")
        let garden = Project(id: "prj_garden", name: "Garden", goal: "", sidekick: moss, folders: [
            ProjectFolder(device: "dev_mac1", folder: "fld_garden", name: "Garden plans", on: true),
        ])
        XCTAssertEqual(ProjectPageContent.asks(garden), "Delete Garden?")
        XCTAssertEqual(ProjectPageContent.whatGoes(garden), """
            The project, its talk with Moss and what waits in it are deleted. They cannot be brought back. \
            The folders stay on the Mac as they are, and stay lent.
            """)
        // A project without a folder: nothing is said about folders.
        let notes = Project(id: "prj_notes", name: "Notes", goal: "", sidekick: moss)
        XCTAssertEqual(ProjectPageContent.whatGoes(notes),
                       "The project, its talk with Moss and what waits in it are deleted. They cannot be brought back.")
    }

    /// The page ends with "Delete this project…". A delete that did not work says why, above the button.
    func testAProjectsPageWithADeleteThatFailed() {
        let garden = Project(id: "prj_garden", name: "Garden", goal: "A new terrace before summer",
                             sidekick: Sidekick(name: "Moss", avatar: "frog", tone: "warm", model: "auto"), folders: [
            ProjectFolder(device: "dev_mac1", folder: "fld_garden", name: "Garden plans", on: true),
        ])
        let page = OnASheet {
            ProjectPageContent(project: garden, devices: [SignedInDevice(id: "dev_mac1", name: "MacBook", kind: "mac")],
                               deleteProblem: ProjectsError.outOfReach.sentence, delete: {}, cancel: { _ in })
                .padding(28)
                .frame(width: 520, alignment: .leading)
        }
        Snapshot.assert(page, named: "ProjectDeleteFailed", size: CGSize(width: 576, height: 460))
    }

    // MARK: Settings

    /// The member's own settings: one line each, what was changed first. A second picture has one of them open, one
    /// that a wrong value can cost money with: the server's line, the choices, and what a wrong value can do.
    func testSettings() async throws {
        let phone = await signedIn()
        let member = try XCTUnwrap(phone.member)
        await member.settings.reload()
        await member.settings.open(SettingsModel.mine)
        let window = model()
        Snapshot.assert(self.window(window, phone), named: "Settings", size: Self.size, before: {
            window.signedIn = true
            window.open(.settings)
        })
        Snapshot.assert(self.window(window, phone), named: "SettingsOneOpen", size: Self.size, before: {
            window.signedIn = true
            window.open(.settings)
            // A page that goes away closes what was open on it: opened again for each picture.
            if !member.settings.showsOpen("marcel.model", in: SettingsModel.mine) {
                member.settings.tapped("marcel.model", in: SettingsModel.mine)
            }
        })
        member.settings.leftThePage()
    }

    /// What can stand under a setting: a mistake in the server's words, the value somebody else saved meanwhile
    /// beside what the member gave, a risk, one that only shows how things are, a model that is none of the choices,
    /// and a value this version cannot show.
    func testWhatCanStandUnderASetting() async throws {
        let demo = DemoSettings(files: [SettingsFile(name: "family", version: 3, text: "", settings: [
            Setting(key: "people.ben.dollars_a_day", name: "Dollars a day",
                    says: "How many dollars Ben may spend in a day; empty is no limit",
                    value: .number(2), normal: .none, changed: true, kind: .number, risks: ["money"]),
            Setting(key: "accounts.home.normal", name: "Model for normal work",
                    says: "The model of \"home\" for normal work: Marcel, the sidekicks and jobs",
                    value: .text("claude-sonnet-5-6"), normal: .text("claude-sonnet-5-6"), changed: false, kind: .text,
                    risks: ["money"]),
            Setting(key: "people.ben.web", name: "May use the web",
                    says: "Marcel may search the web and read pages for Ben",
                    value: .yesNo(true), normal: .yesNo(true), changed: false, kind: .yesNo, risks: ["share"]),
            Setting(key: "accounts.home.has_key", name: "Key on the server",
                    says: "Whether the server has the key of \"home\"", value: .yesNo(true),
                    normal: .yesNo(true), changed: false, kind: .yesNo, fixed: true),
            Setting(key: "people.ben.model", name: "Which AI Marcel uses",
                    says: "Which AI Ben's Marcel uses: auto, quick, normal, deep, or an exact model",
                    value: .text("anthropic:claude-opus-5-6"), normal: .text("auto"), changed: true, kind: .choice,
                    choices: ["auto", "quick", "normal"]),
            Setting(key: "people.ben.pays", name: "Who pays",
                    says: "Who pays for Ben", value: .unreadable, normal: .none, changed: false,
                    kind: .text, risks: ["later"]),
        ])])
        let settings = SettingsModel(client: demo)
        await settings.reload()
        await settings.open("family")
        // Somebody else gave Ben 5 dollars a day while this member typed 10.
        await demo.savedElsewhere("people.ben.dollars_a_day", .number(5), in: "family")
        await settings.change("people.ben.dollars_a_day", to: .number(10), in: "family")
        await demo.refuseNext(.mistakes([SettingsMistake(
            line: 0, key: "accounts.home.normal", says: "\"claude-sonet\" is not a model the price list knows.")]))
        await settings.change("accounts.home.normal", to: .text("claude-sonet"), in: "family")
        // A switch whose save did not arrive: it shows what the server has, and says beside it what was not saved.
        await demo.refuseNext(.outOfReach)
        await settings.change("people.ben.web", to: .yesNo(false), in: "family")

        let page = OnASheet {
            SettingsFileContent(name: "family", model: settings, showsAll: true)
                .padding(28)
                .frame(width: 520, alignment: .leading)
        }
        Snapshot.assert(page, named: "SettingsUnderASetting", size: CGSize(width: 576, height: 1130))
    }

    /// The same settings as the file they are: JSON with the server's line above each setting, to type in.
    func testTheSettingsAsAFileAndAMistakeThatPointsAtItsLine() async throws {
        let demo = DemoSettings()
        let settings = SettingsModel(client: demo)
        await settings.reload()
        await settings.open(SettingsModel.mine)
        let page = OnASheet {
            SettingsPageContent(settings: settings, asAFile: true)
                .environment(\.textDrawnStill, true)
                .padding(28)
                .frame(width: 520, alignment: .leading)
        }
        Snapshot.assert(page, named: "SettingsAsAFile", size: CGSize(width: 576, height: 600))

        // A slip of the finger in line 3, and a setting left out: both said at once, the first with its line.
        let saved = try XCTUnwrap(settings.file(SettingsModel.mine)?.text)
        let typed = saved.replacingOccurrences(of: "\"look\": \"device\"", with: "\"look\": \"drak\"")
        let slip = SettingsMistake(line: 3, key: "look", says: "\"drak\" is not a choice for \"look\". Did you mean \"dark\"?")
        let leftOut = SettingsMistake(line: 0, key: "marcel.model", says: "\"marcel.model\" is left out. It must be in the file.")
        await demo.refuseNext(.mistakes([slip, leftOut]))
        let done = await settings.write(typed, to: SettingsModel.mine)

        XCTAssertFalse(done)
        XCTAssertEqual(settings.keptText(in: SettingsModel.mine)?.mine, typed, "what was typed is kept")
        XCTAssertEqual(SettingsTextContent.at(slip, in: typed), "Line 3: \"look\": \"drak\",")
        XCTAssertNil(SettingsTextContent.at(leftOut, in: typed), "about no line")
        XCTAssertEqual(SettingsTextContent.at(SettingsMistake(line: 99, key: nil, says: ""), in: typed), "Line 99")
        Snapshot.assert(page, named: "SettingsFileMistakes", size: CGSize(width: 576, height: 740), variants: [.light])
    }

    /// For the owner and parents the page goes on with the family's settings: the AI accounts, and each member's.
    func testTheSettingsOfAParentGoOnWithTheFamilys() async throws {
        let settings = SettingsModel(client: DemoSettings(parent: true))
        await settings.reload()
        await settings.open(SettingsModel.mine)
        await settings.open(SettingsModel.family)
        let page = OnASheet {
            SettingsPageContent(settings: settings)
                .padding(28)
                .frame(width: 520, alignment: .leading)
        }
        Snapshot.assert(page, named: "SettingsOfAParent", size: CGSize(width: 576, height: 2100))
    }

    /// Somebody saved the file meanwhile: what the member typed stays, what was saved stands under it, and two
    /// buttons say what becomes of both.
    func testAFileThatWasSavedMeanwhileKeepsWhatWasTyped() async throws {
        let demo = DemoSettings()
        let settings = SettingsModel(client: demo)
        await settings.reload()
        await settings.open(SettingsModel.mine)
        let saved = try XCTUnwrap(settings.file(SettingsModel.mine)?.text)
        let typed = saved.replacingOccurrences(of: "\"look\": \"device\"", with: "\"look\": \"dark\"")
        await demo.savedElsewhere("marcel.name", .text("Otto"), in: SettingsModel.mine)

        let done = await settings.write(typed, to: SettingsModel.mine)

        XCTAssertFalse(done)
        let kept = try XCTUnwrap(settings.keptText(in: SettingsModel.mine))
        XCTAssertEqual(kept.mine, typed, "never lost")
        XCTAssertEqual(kept.theirs?.contains("\"name\": \"Otto\""), true)
        let page = OnASheet {
            SettingsPageContent(settings: settings, asAFile: true)
                .environment(\.textDrawnStill, true)
                .padding(28)
                .frame(width: 520, alignment: .leading)
        }
        Snapshot.assert(page, named: "SettingsFileSavedMeanwhile", size: CGSize(width: 576, height: 1500), variants: [.light])
    }

    /// Words in the field on top: what was found in every file is in the middle, each under its file's name.
    func testWhatTheFieldOnTopFound() async throws {
        let phone = await signedIn(projects: true)
        let member = try XCTUnwrap(phone.member)
        await member.projects.reload()
        await member.settings.reload()
        await member.settings.openAll()
        let window = model()
        Snapshot.assert(self.window(window, phone), named: "SettingsFound", size: Self.size, before: {
            window.signedIn = true
            window.finding = "called"
        })
    }

    func testAProjectsPageSaysWhichMacAFolderIsOnAndWhatWaits() {
        let folder = ProjectFolder(device: "dev_mac1", folder: "fld_garden", name: "Garden plans", on: false)
        let devices = [SignedInDevice(id: "dev_mac1", name: "MacBook", kind: "mac")]
        XCTAssertEqual(ProjectPageContent.where_(folder, devices), "Read only · on MacBook, which is off now")
        var on = folder
        on.on = true
        XCTAssertEqual(ProjectPageContent.where_(on, devices), "Read only · on MacBook, which is on now")
        XCTAssertEqual(ProjectPageContent.where_(on, nil), "Read only · on a Mac, which is on now")
        // The Mac you are looking at has no need of its name, and is on while you look at it.
        let here = [SignedInDevice(id: "dev_mac1", name: "MacBook", kind: "mac", thisOne: true)]
        XCTAssertEqual(ProjectPageContent.where_(on, here), "Read only · on this Mac")
        XCTAssertEqual(ProjectPageContent.where_(folder, here), "Read only · on this Mac, which Marcel cannot reach now")
        XCTAssertEqual(ProjectPageContent.waits(Waiting(id: "w", device: "dev_mac1", what: "Read quote.txt"), devices),
                       "Done by itself once MacBook is on")
        XCTAssertEqual(ProjectPageContent.with(Sidekick(name: "Moss", avatar: "frog", tone: "warm", model: "auto")),
                       "With Moss, its sidekick.")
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

/// A page alone, on the window's own background, in light and in dark.
private struct OnASheet<Content: View>: View {
    @ViewBuilder var content: Content
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        content.background(WindowLook.sheet(scheme))
    }
}
