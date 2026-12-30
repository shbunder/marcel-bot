import AvatarKit
import MarcelCore
import XCTest
@testable import MarcelChat

/// Making a project: what the form holds, and what pressing "Make the project" does.
@MainActor
final class NewProjectModelTests: XCTestCase {
    private var client: FakeProjects!
    private var projects: ProjectsModel!

    private let folders = [NewProjectModel.Folder(id: "fld_garden", name: "Garden plans", place: "~/Documents/Garden plans"),
                           NewProjectModel.Folder(id: "fld_taxes", name: "Taxes 2026", place: "~/Documents/Taxes 2026")]

    override func setUp() async throws {
        client = FakeProjects()
        projects = ProjectsModel(client: client) { _ in ChatModel(transport: CountedTransport(), unsent: MemoryUnsentStore()) }
    }

    private func form(taken: [String] = []) -> NewProjectModel {
        NewProjectModel(projects: projects, mac: "dev_mac1", tone: "warm", taken: taken)
    }

    func testASidekickIsReadyWithAnAnimalAndANameBeforeAnythingIsChosen() {
        let form = form()
        XCTAssertFalse(form.avatar.isStandIn)
        XCTAssertFalse(form.sidekickName.isEmpty)
        XCTAssertEqual(form.sidekickName, NewProjectModel.readyName(for: form.avatar))
        XCTAssertEqual(form.name, "")
        XCTAssertFalse(form.canMake, "a project needs a name")
    }

    func testTheReadyAnimalIsOneThatNoOtherBotOfTheMemberHas() {
        let all = AvatarLook.readyMade.joined().map(\.code)
        let first = form().avatar.code
        let next = form(taken: [first]).avatar.code
        XCTAssertNotEqual(next, first)
        XCTAssertTrue(all.contains(next))
        // With every animal taken, one is offered all the same.
        XCTAssertFalse(form(taken: all).avatar.isStandIn)
    }

    func testEachAnimalHasAReadyNameOfItsOwn() {
        let names = AvatarLook.readyMade.joined().map { NewProjectModel.readyName(for: $0) }
        XCTAssertEqual(Set(names).count, 15)
        XCTAssertFalse(names.contains(""))
    }

    func testTheNameFollowsTheAnimalUntilTheMemberTypesOne() throws {
        let form = form()
        let owl = try XCTUnwrap(AvatarLook(code: "owl"))
        let frog = try XCTUnwrap(AvatarLook(code: "frog"))

        form.choose(owl)
        XCTAssertEqual(form.sidekickName, NewProjectModel.readyName(for: owl))

        form.sidekickName = "Juno"
        form.choose(frog)
        XCTAssertEqual(form.sidekickName, "Juno", "a name the member typed stays")
        XCTAssertEqual(form.avatar, frog)
    }

    func testMakingSendsWhatTheFormHoldsAndGivesTheProject() async throws {
        let form = form()
        form.name = "  Garden  "
        form.goal = "A new terrace before summer"
        form.choose(try XCTUnwrap(AvatarLook(code: "frog")))
        form.sidekickName = "Moss"
        form.offer(folders)
        form.toggle("fld_garden")

        let made = await form.make()

        XCTAssertEqual(made?.name, "Garden")
        // The form's own `request` goes with it; what it is, is its own test.
        XCTAssertEqual(client.created, [NewProject(
            name: "Garden", goal: "A new terrace before summer",
            sidekick: Sidekick(name: "Moss", avatar: "frog", tone: "warm", model: "auto"),
            folders: [NewProject.Folder(device: "dev_mac1", folder: "fld_garden", name: "Garden plans")],
            request: client.created.first?.request)])
        XCTAssertNotNil(client.created.first?.request)
        XCTAssertEqual(projects.projects.map(\.name), ["Garden"], "it is in the list at once")
        XCTAssertNil(form.problem)
    }

    func testAProjectWithoutAFolderIsAllowed() async {
        let form = form()
        form.name = "Notes"
        form.offer(folders)
        let made = await form.make()
        XCTAssertNotNil(made)
        XCTAssertEqual(client.created.first?.folders, [])
    }

    func testAFolderChosenRightThereIsOfferedAndTicked() {
        let form = form()
        form.offer([folders[0]])
        form.lent(folders[1], among: folders)
        XCTAssertEqual(form.folders.map(\.id), ["fld_garden", "fld_taxes"])
        XCTAssertEqual(form.chosen, ["fld_taxes"], "the one just chosen is ticked; the other is as it was")
        form.toggle("fld_taxes")
        XCTAssertEqual(form.chosen, [])
    }

    func testAFolderThatWasTakenBackMeanwhileIsNotSent() async {
        let form = form()
        form.name = "Garden"
        form.offer(folders)
        form.toggle("fld_garden")
        form.toggle("fld_taxes")
        form.offer([folders[1]])
        _ = await form.make()
        XCTAssertEqual(client.created.first?.folders.map(\.folder), ["fld_taxes"])
    }

    func testANameTheServerRefusesSaysWhyAndKeepsEverythingTyped() async {
        let form = form()
        form.name = "Garden"
        form.goal = "A new terrace"
        form.sidekickName = "Moss"
        client.fails = .said("A project's name has at most 60 characters.")

        let made = await form.make()

        XCTAssertNil(made)
        XCTAssertEqual(form.problem, "A project's name has at most 60 characters.")
        XCTAssertEqual([form.name, form.goal, form.sidekickName], ["Garden", "A new terrace", "Moss"])
        XCTAssertTrue(form.canMake)
    }

    /// The server is gone between typing and pressing: nothing typed is lost, and pressing again makes it.
    func testWithTheServerGoneNothingTypedIsLostAndPressingAgainMakesIt() async {
        let form = form()
        form.name = "Garden"
        form.goal = "A new terrace"
        form.sidekickName = "Moss"
        form.offer(folders)
        form.toggle("fld_garden")
        client.fails = .outOfReach

        let first = await form.make()

        XCTAssertNil(first)
        XCTAssertNotNil(form.problem)
        XCTAssertEqual([form.name, form.goal, form.sidekickName], ["Garden", "A new terrace", "Moss"])
        XCTAssertEqual(form.chosen, ["fld_garden"])
        XCTAssertEqual(projects.projects, [])

        client.fails = nil
        let second = await form.make()

        XCTAssertEqual(second?.name, "Garden")
        XCTAssertNil(form.problem)
        XCTAssertEqual(client.created.count, 1)
    }

    /// One `request` for one form: the same on every try, so that the server can tell a second try from a second
    /// project. Another form has another.
    func testEveryTryOfOneFormCarriesTheSameRequestAndAnotherFormHasAnother() async throws {
        let form = form()
        form.name = "Garden"
        client.fails = .outOfReach
        _ = await form.make()
        client.fails = nil
        _ = await form.make()

        let sent = client.tried.compactMap(\.request)
        XCTAssertEqual(sent.count, 2)
        XCTAssertEqual(sent[0], sent[1])
        XCTAssertNotNil(sent[0].wholeMatch(of: /[a-z0-9]{1,40}/), "1 to 40 small letters or digits: \(sent[0])")

        let other = self.form()
        other.name = "Taxes"
        _ = await other.make()
        XCTAssertNotEqual(client.tried.last?.request, sent[0])
    }

    /// The project was made, but the answer never came. Pressing again gives that project, not a second one.
    func testAnAnswerThatGotLostDoesNotMakeASecondProject() async {
        let form = form()
        form.name = "Garden"
        client.losesTheAnswer = true

        let first = await form.make()

        XCTAssertNil(first)
        XCTAssertNotNil(form.problem)

        let second = await form.make()

        XCTAssertEqual(second?.name, "Garden")
        XCTAssertNil(form.problem)
        XCTAssertEqual(client.projects_.count, 1, "one project at the server")
        XCTAssertEqual(projects.projects.count, 1, "and one in the list")
    }

    func testPressingTwiceMakesOneProject() async {
        let form = form()
        form.name = "Garden"
        client.takes = .milliseconds(150)

        async let first = form.make()
        async let second = form.make()
        let made = await [first, second]

        XCTAssertEqual(client.created.count, 1)
        XCTAssertEqual(made.compactMap(\.self).count, 1, "the second press makes nothing")
        XCTAssertEqual(projects.projects.count, 1)
        XCTAssertFalse(form.isMaking)
        // Made: pressing once more does not make it again.
        let third = await form.make()
        XCTAssertNil(third)
        XCTAssertEqual(client.created.count, 1)
    }

    func testReturnGoesToTheNameWhileThereIsNoneAndMakesTheProjectOnceThereIs() async {
        let form = form()
        XCTAssertEqual(form.returnPressed(), .goesToTheName)
        form.name = "   "
        XCTAssertEqual(form.returnPressed(), .goesToTheName, "spaces are no name")
        form.name = "Garden"
        XCTAssertEqual(form.returnPressed(), .makes)
        _ = await form.make()
        XCTAssertEqual(form.returnPressed(), .nothing, "made: Return makes it no second time")
    }

    func testTheWordsUnderTheFoldersSayWhatASidekickCanAndCannotDo() {
        XCTAssertEqual(NewProjectForm.aboutFolders, "The sidekick reads only the folders you tick. It cannot change "
            + "anything in them. A project can also have none.")
    }

    func testAnEmptySidekickNameTakesTheAnimalsOwn() async {
        let form = form()
        form.name = "Garden"
        form.sidekickName = "   "
        _ = await form.make()
        XCTAssertEqual(client.created.first?.sidekick.name, NewProjectModel.readyName(for: form.avatar))
    }
}
