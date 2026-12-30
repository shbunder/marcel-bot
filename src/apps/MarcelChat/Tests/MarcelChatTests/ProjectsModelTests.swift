import MarcelCore
import XCTest
@testable import MarcelChat

/// The projects' server, by hand.
final class FakeProjects: ProjectsClient, @unchecked Sendable {
    private let lock = NSLock()
    private var all: [Project] = []
    private var listings = 0
    private var asked: [String] = []
    private var taken: [String] = []
    private var failure: ProjectsError?
    private var raw: (any Error)?
    private var cancelFailure: ProjectsError?
    private var oneFailure: ProjectsError?

    var projects_: [Project] {
        get { lock.withLock { all } }
        set { lock.withLock { all = newValue } }
    }
    var fails: ProjectsError? {
        get { lock.withLock { failure } }
        set { lock.withLock { failure = newValue } }
    }
    /// An error as it comes from underneath, not one of the client's own: a request that was stopped.
    var failsWith: (any Error)? {
        get { lock.withLock { raw } }
        set { lock.withLock { raw = newValue } }
    }
    /// Only taking away what waits fails.
    var cancelFails: ProjectsError? {
        get { lock.withLock { cancelFailure } }
        set { lock.withLock { cancelFailure = newValue } }
    }
    /// Only asking for one project fails.
    var projectFails: ProjectsError? {
        get { lock.withLock { oneFailure } }
        set { lock.withLock { oneFailure = newValue } }
    }
    var listed: Int { lock.withLock { listings } }
    var askedFor: [String] { lock.withLock { asked } }
    var takenAway: [String] { lock.withLock { taken } }

    func projects() async throws -> [Project] {
        try lock.withLock {
            listings += 1
            if let raw { throw raw }
            if let failure { throw failure }
            return all
        }
    }

    func project(_ id: String) async throws -> Project? {
        try lock.withLock {
            asked.append(id)
            if let raw { throw raw }
            if let failure = failure ?? oneFailure { throw failure }
            return all.first { $0.id == id }
        }
    }

    func takeAway(_ waiting: String, in project: String) async throws {
        try? await Task.sleep(for: takes)
        try lock.withLock {
            if let failure = failure ?? cancelFailure { throw failure }
            taken.append(project + "/" + waiting)
            if let at = all.firstIndex(where: { $0.id == project }) { all[at].waiting.removeAll { $0.id == waiting } }
        }
    }

    private var creations: [NewProject] = []
    private var tries: [NewProject] = []
    private var requests: [String: String] = [:]
    private var loses = false
    private var deletions: [String] = []
    private var deleteFailure: (any Error)?
    private var slow: Duration = .zero
    var created: [NewProject] { lock.withLock { creations } }
    /// Every try to make a project, also one that failed.
    var tried: [NewProject] { lock.withLock { tries } }
    /// The next project is made, but its answer does not arrive.
    var losesTheAnswer: Bool {
        get { lock.withLock { loses } }
        set { lock.withLock { loses = newValue } }
    }
    var deleted: [String] { lock.withLock { deletions } }
    /// Only deleting a project fails.
    var deleteFails: (any Error)? {
        get { lock.withLock { deleteFailure } }
        set { lock.withLock { deleteFailure = newValue } }
    }

    func delete(_ project: String) async throws {
        try lock.withLock {
            if let failure = deleteFailure ?? failure { throw failure }
            deletions.append(project)
            all.removeAll { $0.id == project }
        }
    }
    /// How long making a project takes: long enough for a second press to come meanwhile.
    var takes: Duration {
        get { lock.withLock { slow } }
        set { lock.withLock { slow = newValue } }
    }

    func create(_ new: NewProject) async throws -> Project {
        try? await Task.sleep(for: takes)
        return try lock.withLock {
            tries.append(new)
            if let failure { throw failure }
            // The same request again: the project that was made then, as the server does.
            if let request = new.request, let id = requests[request], let then = all.first(where: { $0.id == id }) {
                return then
            }
            creations.append(new)
            let project = Project(id: "prj_new\(creations.count)", name: new.name, goal: new.goal, sidekick: new.sidekick,
                                  folders: new.folders.map {
                                      ProjectFolder(device: $0.device, folder: $0.folder, name: $0.name, on: true)
                                  })
            all.append(project)
            if let request = new.request { requests[request] = project.id }
            if loses {
                loses = false
                throw ProjectsError.outOfReach
            }
            return project
        }
    }
}

/// A conversation that counts how often it was asked for.
final class CountedTransport: ChatTransport, @unchecked Sendable {
    private let lock = NSLock()
    private var loads = 0
    var loaded: Int { lock.withLock { loads } }

    func conversation() async throws -> Conversation {
        lock.withLock { loads += 1 }
        return Conversation(messages: [], running: false)
    }
    func earlier(before cursor: String) async throws -> Conversation { Conversation(messages: [], running: false) }
    func has(_ ids: [String]) async throws -> Set<String> { [] }
    func send(_ text: String, attachments: [Attachment], id: String, earlier: [String])
        -> AsyncThrowingStream<TurnUpdate, Error> { AsyncThrowingStream { $0.finish() } }
    func attachment(at address: String) async throws -> Data { Data() }
    func answer(_ question: String, yes: Bool) -> AsyncThrowingStream<TurnUpdate, Error> { AsyncThrowingStream { $0.finish() } }
    func follow() -> AsyncThrowingStream<TurnUpdate, Error> { AsyncThrowingStream { $0.finish() } }
    func seen(_ runId: String) async {}
    func held() -> Conversation? { nil }
}

@MainActor
final class ProjectsModelTests: XCTestCase {
    private var client: FakeProjects!
    private var transports: [String: CountedTransport] = [:]
    private var model: ProjectsModel!

    private let garden = Project(
        id: "prj_garden", name: "Garden", goal: "A new terrace before summer",
        sidekick: Sidekick(name: "Moss", avatar: "frog", tone: "warm", model: "auto"),
        folders: [ProjectFolder(device: "dev_mac1", folder: "fld_garden", name: "Garden plans", on: false)],
        waiting: [Waiting(id: "wait_1", device: "dev_mac1", what: "Read the price of the stones in quote.txt")])
    private let taxes = Project(id: "prj_taxes", name: "Taxes",
                                sidekick: Sidekick(name: "Abacus", avatar: "owl", tone: "plain", model: "auto"))

    override func setUp() async throws {
        client = FakeProjects()
        transports = [:]
        model = ProjectsModel(client: client) { [unowned self] project in
            let transport = CountedTransport()
            transports[project.id] = transport
            return ChatModel(transport: transport, unsent: MemoryUnsentStore(), assistant: project.sidekick.assistant)
        }
    }

    private func settle() async {
        for _ in 0..<20 { await Task.yield() }
        try? await Task.sleep(for: .milliseconds(30))
    }

    func testTheListShowsTheProjectsTheServerGives() async {
        client.projects_ = [garden, taxes]
        await model.reload()
        XCTAssertEqual(model.projects.map(\.name), ["Garden", "Taxes"])
        XCTAssertNil(model.problem)
    }

    func testAListThatCannotBeLoadedStaysAsItWasAndSaysWhy() async {
        client.projects_ = [garden]
        await model.reload()
        client.fails = .outOfReach
        await model.reload()
        XCTAssertEqual(model.projects.map(\.name), ["Garden"])
        XCTAssertNotNil(model.problem)
        client.fails = .signedOut
        await model.reload()
        XCTAssertTrue(model.signedOut)
    }

    /// Each time the stream opens the list is asked for again: nothing is kept of a project deleted meanwhile.
    func testWhenTheStreamOpensTheListIsAskedForAgainAndAProjectThatIsNotInItIsGone() async {
        client.projects_ = [garden, taxes]
        await model.reload()
        _ = model.chat(taxes)
        client.projects_ = [garden]

        model.heard(.opened)
        await settle()

        XCTAssertEqual(model.projects.map(\.id), ["prj_garden"])
        XCTAssertEqual(client.listed, 2)
    }

    func testAProjectThatChangedIsAskedForAndShowsAsItIsNow() async {
        client.projects_ = [garden, taxes]
        await model.reload()
        var now = garden
        now.waiting = []
        now.folders[0].on = true
        client.projects_ = [now, taxes]

        model.heard(.projectChanged("prj_garden", 8))
        await settle()

        XCTAssertEqual(client.askedFor, ["prj_garden"])
        XCTAssertEqual(model.projects.first?.waiting, [])
        XCTAssertEqual(model.projects.first?.folders.first?.on, true)
        XCTAssertEqual(model.projects.map(\.id), ["prj_garden", "prj_taxes"], "it keeps its place")
    }

    func testAProjectMadeOnAnotherDeviceComesIntoTheList() async {
        client.projects_ = [garden]
        await model.reload()
        client.projects_ = [garden, taxes]

        model.heard(.projectChanged("prj_taxes", 0))
        await settle()

        XCTAssertEqual(model.projects.map(\.id), ["prj_garden", "prj_taxes"])
    }

    func testAProjectThatIsGoneLeavesTheListAndItsTalkIsClosed() async {
        client.projects_ = [garden, taxes]
        await model.reload()
        model.show("prj_taxes")
        client.projects_ = [garden]

        model.heard(.projectChanged("prj_taxes", 3))
        await settle()

        XCTAssertEqual(model.projects.map(\.id), ["prj_garden"])
        XCTAssertNil(model.showing, "the talk of a project that is gone does not stay open")
    }

    /// The server takes a device that was given a project's conversation as one that showed it, and then sends no
    /// notification. So it is asked for only while that project's talk is on screen.
    func testAProjectsConversationIsAskedForOnlyWhileItShows() async {
        client.projects_ = [garden, taxes]
        await model.reload()
        _ = model.chat(garden)
        _ = model.chat(taxes)

        model.heard(.projectChanged("prj_garden", 8))
        await settle()
        XCTAssertEqual(transports["prj_garden"]?.loaded, 0, "not on screen: not asked for")

        model.show("prj_garden")
        model.heard(.projectChanged("prj_garden", 9))
        model.heard(.projectChanged("prj_taxes", 4))
        await settle()
        XCTAssertEqual(transports["prj_garden"]?.loaded, 1)
        XCTAssertEqual(transports["prj_taxes"]?.loaded, 0)

        model.show(nil)
        model.heard(.projectChanged("prj_garden", 10))
        await settle()
        XCTAssertEqual(transports["prj_garden"]?.loaded, 1)
    }

    func testTheMainConversationsNumbersAreNotTheProjects() async {
        client.projects_ = [garden]
        await model.reload()
        model.heard(.changed(12))
        await settle()
        XCTAssertEqual(client.askedFor, [])
        XCTAssertEqual(client.listed, 1)
    }

    func testTheTalkOfAProjectIsTheSameOneEveryTimeAndSpeaksAsItsSidekick() async {
        client.projects_ = [garden]
        await model.reload()
        let first = model.chat(garden)
        XCTAssertTrue(first === model.chat(garden))
        XCTAssertEqual(first.assistantName, "Moss")
        XCTAssertEqual(transports.count, 1)
    }

    func testWhatWaitsIsTakenAwayAtOnceAndAskedOfTheServer() async {
        client.projects_ = [garden]
        await model.reload()

        await model.takeAway(garden.waiting[0], in: garden)

        XCTAssertEqual(client.takenAway, ["prj_garden/wait_1"])
        XCTAssertEqual(model.projects.first?.waiting, [])
        XCTAssertNil(model.problem)
    }

    /// The server is gone: the line comes back, and the reason stands by it, not over the whole list.
    func testWhatCouldNotBeCancelledComesBackAndSaysWhyByItsProject() async {
        client.projects_ = [garden, taxes]
        await model.reload()
        client.fails = .outOfReach

        await model.takeAway(garden.waiting[0], in: garden)

        XCTAssertEqual(model.projects.first?.waiting.count, 1)
        XCTAssertEqual(model.cancelProblem("prj_garden"), ProjectsError.outOfReach.sentence)
        XCTAssertNil(model.cancelProblem("prj_taxes"))
        XCTAssertNil(model.problem, "the list itself has no fault")

        // The next one that works takes the sentence away.
        client.fails = nil
        await model.takeAway(garden.waiting[0], in: garden)
        XCTAssertNil(model.cancelProblem("prj_garden"))
        XCTAssertEqual(model.projects.first?.waiting, [])
    }

    /// A Cancel failed and said why. Then the Mac came on and the work was done: the project no longer has that line,
    /// and the sentence about it goes with it.
    func testTheReasonOfAFailedCancelGoesWhenTheLineItIsAboutIsGone() async {
        client.projects_ = [garden]
        await model.reload()
        client.fails = .outOfReach
        await model.takeAway(garden.waiting[0], in: garden)
        XCTAssertNotNil(model.cancelProblem("prj_garden"))
        client.fails = nil

        // Another change of the project keeps it: the line still waits.
        var renamed = garden
        renamed.name = "Garden 2027"
        client.projects_ = [renamed]
        await model.changed("prj_garden")
        XCTAssertNotNil(model.cancelProblem("prj_garden"))

        // The work was done: nothing waits, and nothing is said about a line that is not there.
        var done = renamed
        done.waiting = []
        client.projects_ = [done]
        await model.changed("prj_garden")
        XCTAssertNil(model.cancelProblem("prj_garden"))

        // The same when the whole list is loaded again.
        client.projects_ = [garden]
        await model.reload()
        client.fails = .outOfReach
        await model.takeAway(garden.waiting[0], in: garden)
        XCTAssertNotNil(model.cancelProblem("prj_garden"))
        client.fails = nil
        client.projects_ = [done]
        await model.reload()
        XCTAssertNil(model.cancelProblem("prj_garden"))
    }

    /// The cancel was lost on its way, but the work was done meanwhile: the server has nothing waiting. The project
    /// is asked for again, and nothing that no longer waits is put back.
    func testACancelThatFailsAsksForTheProjectAgainAndPutsNothingBackThatNoLongerWaits() async {
        client.projects_ = [garden]
        await model.reload()
        var done = garden
        done.waiting = []
        client.projects_ = [done]
        client.cancelFails = .outOfReach

        await model.takeAway(garden.waiting[0], in: garden)

        XCTAssertEqual(client.askedFor, ["prj_garden"], "after a cancel that failed, the project is asked for again")
        XCTAssertEqual(model.projects.first?.waiting, [], "the server has nothing waiting, so neither has the screen")
        XCTAssertNil(model.cancelProblem("prj_garden"), "nothing went wrong that the member has to know of")
    }

    /// While the cancel is on its way the project changes: its newer version is not written over with an old line.
    // MARK: Deleting a project

    func testDeletingTakesTheProjectOutOfTheListWithItsTalk() async {
        client.projects_ = [garden]
        await model.reload()
        let chat = model.chat(garden)
        model.show("prj_garden")

        let done = await model.delete("prj_garden")

        XCTAssertTrue(done)
        XCTAssertEqual(client.deleted, ["prj_garden"])
        XCTAssertEqual(model.projects, [])
        XCTAssertNil(model.showing)
        XCTAssertNil(model.deleteProblem("prj_garden"))
        XCTAssertFalse(model.chat(garden) === chat, "the talk is not kept for a project that is gone")
    }

    func testADeleteThatFailsKeepsTheProjectAndSaysWhyUntilItWorks() async {
        client.projects_ = [garden]
        await model.reload()
        client.deleteFails = ProjectsError.outOfReach

        let failed = await model.delete("prj_garden")

        XCTAssertFalse(failed)
        XCTAssertEqual(model.projects.map(\.id), ["prj_garden"])
        XCTAssertEqual(model.deleteProblem("prj_garden"), ProjectsError.outOfReach.sentence)
        XCTAssertNil(model.problem, "said by the button, not as a fault of the list")

        client.deleteFails = nil
        let done = await model.delete("prj_garden")

        XCTAssertTrue(done)
        XCTAssertEqual(model.projects, [])
        XCTAssertNil(model.deleteProblem("prj_garden"))
    }

    func testADeleteThatWasStoppedSaysNothingAndADeviceThatIsSignedOutIsToldSo() async {
        client.projects_ = [garden]
        await model.reload()
        client.deleteFails = URLError(.cancelled)

        let stopped = await model.delete("prj_garden")

        XCTAssertFalse(stopped)
        XCTAssertNil(model.deleteProblem("prj_garden"))
        XCTAssertEqual(model.projects.map(\.id), ["prj_garden"])

        client.deleteFails = ProjectsError.signedOut
        _ = await model.delete("prj_garden")
        XCTAssertTrue(model.signedOut)
    }

    func testANewerVersionOfTheProjectIsNotWrittenOverByAnOldLine() async {
        client.projects_ = [garden]
        await model.reload()
        client.takes = .milliseconds(150)
        client.cancelFails = .outOfReach
        let cancelling = Task { await model.takeAway(garden.waiting[0], in: garden) }
        try? await Task.sleep(for: .milliseconds(40))
        // The work was done meanwhile, and the stream told.
        var done = garden
        done.waiting = []
        done.folders[0].on = true
        client.projects_ = [done]
        await model.changed("prj_garden")
        // Then the server goes, also for asking again.
        client.projectFails = .outOfReach

        await cancelling.value

        XCTAssertEqual(model.projects.first?.waiting, [], "what came in meanwhile is newer than the line that was taken out")
        XCTAssertEqual(model.projects.first?.folders.first?.on, true)
    }

    // MARK: A request that was stopped

    /// A sheet closed early or a pull let go stops the request under way. That is no fault of the server: nothing is
    /// said, and what was there stays.
    func testAStoppedLoadSaysNothingAndKeepsWhatWasThere() async {
        client.projects_ = [garden]
        await model.reload()
        for stopped in [URLError(.cancelled) as any Error, CancellationError()] {
            client.failsWith = stopped
            await model.reload()
            await model.changed("prj_garden")
            XCTAssertNil(model.problem, "\(stopped)")
            XCTAssertEqual(model.projects.map(\.name), ["Garden"])
            XCTAssertFalse(model.signedOut)
        }
        // A server that is really gone still says so.
        client.failsWith = URLError(.notConnectedToInternet)
        await model.reload()
        XCTAssertNotNil(model.problem)
    }

    func testASidekickIsAnAssistantWithItsOwnNameToneAndAvatar() {
        XCTAssertEqual(garden.sidekick.assistant, Assistant(name: "Moss", tone: "warm", avatar: "frog"))
        XCTAssertEqual(Sidekick(name: "", avatar: "", tone: "", model: "").assistant.name, Assistant.marcel.name,
                       "a sidekick without a name is not shown without one")
    }
}

/// A conversation with a stream the test speaks on.
final class SpokenTransport: ChatTransport, @unchecked Sendable {
    private let counted = CountedTransport()
    private let lock = NSLock()
    private var speak: AsyncThrowingStream<LiveEvent, Error>.Continuation?
    var loaded: Int { counted.loaded }

    func say(_ event: LiveEvent) { lock.withLock { speak }?.yield(event) }
    var isOpen: Bool { lock.withLock { speak != nil } }

    func liveEvents() -> AsyncThrowingStream<LiveEvent, Error>? {
        let (stream, continuation) = AsyncThrowingStream<LiveEvent, Error>.makeStream()
        lock.withLock { speak = continuation }
        return stream
    }

    func conversation() async throws -> Conversation { try await counted.conversation() }
    func earlier(before cursor: String) async throws -> Conversation { Conversation(messages: [], running: false) }
    func has(_ ids: [String]) async throws -> Set<String> { [] }
    func send(_ text: String, attachments: [Attachment], id: String, earlier: [String])
        -> AsyncThrowingStream<TurnUpdate, Error> { AsyncThrowingStream { $0.finish() } }
    func attachment(at address: String) async throws -> Data { Data() }
    func answer(_ question: String, yes: Bool) -> AsyncThrowingStream<TurnUpdate, Error> { AsyncThrowingStream { $0.finish() } }
    func follow() -> AsyncThrowingStream<TurnUpdate, Error> { AsyncThrowingStream { $0.finish() } }
    func seen(_ runId: String) async {}
    func held() -> Conversation? { nil }
}

/// The one stream is the main conversation's. What it tells of a project goes on to the projects, and is no reason
/// to load the main conversation again.
@MainActor
final class TheStreamTellsOfProjectsTests: XCTestCase {
    func testWhatIsNotTheConversationsOwnIsHandedOnAndLoadsNothing() async {
        let transport = SpokenTransport()
        let chat = ChatModel(transport: transport, unsent: MemoryUnsentStore())
        var heard: [LiveEvent] = []
        chat.heard = { heard.append($0) }
        await chat.reload()
        for _ in 0..<200 where !transport.isOpen { try? await Task.sleep(for: .milliseconds(10)) }
        XCTAssertTrue(transport.isOpen)
        let before = transport.loaded

        transport.say(.opened)
        transport.say(.projectChanged("prj_garden", 40))
        for _ in 0..<200 where heard.count < 2 { try? await Task.sleep(for: .milliseconds(10)) }

        XCTAssertEqual(heard, [.opened, .projectChanged("prj_garden", 40)])
        XCTAssertEqual(transport.loaded, before, "a project's change does not load the main conversation")

        transport.say(.changed(3))
        for _ in 0..<200 where transport.loaded == before { try? await Task.sleep(for: .milliseconds(10)) }
        XCTAssertEqual(transport.loaded, before + 1)
        XCTAssertEqual(heard.count, 2, "its own change is its own")
        chat.wentAway()
    }
}
