import Foundation
import XCTest

@testable import MarcelCore

/// The member's projects (docs/contract.md, "Projects"), against the examples of `src/contract/`.
final class BackendProjectsTests: XCTestCase {
    private var server: StubServer!
    private var tokens: MemoryTokens!
    private var projects: BackendProjects!

    override func setUpWithError() throws {
        (server, tokens) = (StubServer(), MemoryTokens())
        try tokens.save("the-app-token")
        projects = BackendProjects(address: URL(string: "https://marcel.example.org")!, tokens: tokens,
                                   session: server.session)
    }

    func testTheListIsReadAsTheContractHasIt() async throws {
        server.on("GET /projects", .json(200, Contract.text("projects")))

        let listed = try await projects.projects()

        XCTAssertEqual(listed.count, 1)
        let garden = try XCTUnwrap(listed.first)
        XCTAssertEqual(garden.id, "prj_garden")
        XCTAssertEqual(garden.name, "Garden")
        XCTAssertEqual(garden.goal, "A new terrace before summer")
        XCTAssertEqual(garden.sidekick, Sidekick(name: "Moss", avatar: "frog", tone: "warm", model: "auto"))
        XCTAssertEqual(garden.folders, [ProjectFolder(device: "dev_mac1", folder: "fld_garden", name: "Garden plans",
                                                      on: false)])
        XCTAssertEqual(garden.waiting.map(\.id), ["wait_1"])
        XCTAssertEqual(garden.waiting.first?.device, "dev_mac1")
        XCTAssertEqual(garden.waiting.first?.what, "Read the price of the stones in quote.txt")
        // 2027-01-04T09:31:00+01:00
        XCTAssertEqual(garden.waiting.first?.since, Date(timeIntervalSince1970: 1_799_051_460))
        let request = try XCTUnwrap(server.requests.first)
        XCTAssertEqual(request.headers["Authorization"], "Bearer the-app-token")
    }

    func testOneProjectIsReadAndOneThatIsGoneSaysSo() async throws {
        server.on("GET /projects/prj_garden", .json(200, Contract.text("project")))
        server.on("GET /projects/prj_gone", .json(404, #"{"detail": "There is no such project."}"#))

        let garden = try await projects.project("prj_garden")
        XCTAssertEqual(garden?.name, "Garden")
        let gone = try await projects.project("prj_gone")
        XCTAssertNil(gone, "a project that is not there is gone, not a fault")
    }

    func testWhatThisVersionDoesNotKnowOfAProjectIsLeftOut() async throws {
        server.on("GET /projects", .json(200, #"""
            {"projects": [{"id": "prj_a", "name": "A", "goal": "", "sidekick": {"name": "Moss", "avatar": "frog",
              "tone": "warm", "model": "auto", "mood": "new"}, "folders": [], "waiting": [], "colour": "new"},
             {"id": "prj_b", "name": "B"}]}
            """#))

        let listed = try await projects.projects()

        XCTAssertEqual(listed.map(\.id), ["prj_a", "prj_b"])
        XCTAssertEqual(listed[1].sidekick, Sidekick(name: "", avatar: "", tone: "", model: ""))
        XCTAssertEqual(listed[1].folders, [])
    }

    // MARK: Making one

    private let garden = NewProject(
        name: "Garden", goal: "A new terrace before summer",
        sidekick: Sidekick(name: "Moss", avatar: "frog", tone: "warm", model: "auto"),
        folders: [NewProject.Folder(device: "dev_mac1", folder: "fld_garden", name: "Garden plans")])

    func testANewProjectIsSentAsTheContractHasIt() async throws {
        server.on("POST /projects", .json(201, Contract.text("project")))

        let made = try await projects.create(garden)

        XCTAssertEqual(made.id, "prj_garden")
        XCTAssertEqual(made.sidekick.name, "Moss")
        let request = try XCTUnwrap(server.requests.first)
        XCTAssertEqual(request.headers["Content-Type"], "application/json")
        let sent = try XCTUnwrap(request.json as NSDictionary?)
        let example = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(Contract.text("project_new").utf8))
            as? NSDictionary)
        XCTAssertEqual(sent, example, "word for word the example of src/contract")
    }

    // MARK: The same request twice (docs/contract.md)

    func testAFormsRequestGoesWithTheProjectAndNothingElseChanges() async throws {
        server.on("POST /projects", .json(201, Contract.text("project")))
        var asked = garden
        asked.request = "a1b2c3"

        _ = try await projects.create(asked)

        var sent = try XCTUnwrap(server.requests.first?.json)
        XCTAssertEqual(sent.removeValue(forKey: "request") as? String, "a1b2c3")
        let example = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(Contract.text("project_new").utf8))
            as? NSDictionary)
        XCTAssertEqual(sent as NSDictionary, example, "the rest is word for word the example of src/contract")
        // Without one, none is sent: the first test holds the body to the example.
    }

    /// The first try's answer got lost. The second try gets the project made then, with 200. It is as the form
    /// says: nothing more is asked.
    func testASecondTryThatFindsTheProjectAsTheFormHasItAsksNothingMore() async throws {
        server.on("POST /projects", .json(200, Contract.text("project")))

        let made = try await projects.create(garden)

        XCTAssertEqual(made.id, "prj_garden")
        XCTAssertEqual(server.requests.map { "\($0.method) \($0.path)" }, ["POST /projects"])
    }

    /// Between the two tries the member changed the name and unticked the folder. The server gives the project of
    /// the first try and looks at nothing else in the body, so the app sends what differs.
    func testASecondTryThatFindsAnOlderProjectSendsWhatDiffers() async throws {
        server.on("POST /projects", .json(200, Contract.text("project")))
        server.on("PATCH /projects/prj_garden", .json(200, #"""
            {"id": "prj_garden", "name": "Terrace", "goal": "A new terrace before summer",
             "sidekick": {"name": "Moss", "avatar": "frog", "tone": "warm", "model": "auto"}, "folders": []}
            """#))
        var changed = garden
        changed.name = "Terrace"
        changed.folders = []

        let made = try await projects.create(changed)

        XCTAssertEqual(made.name, "Terrace")
        XCTAssertEqual(made.folders, [])
        XCTAssertEqual(server.requests.map { "\($0.method) \($0.path)" }, ["POST /projects", "PATCH /projects/prj_garden"])
        let sent = try XCTUnwrap(server.requests.last?.json)
        XCTAssertEqual(sent.keys.sorted(), ["folders", "name"], "only what differs")
        XCTAssertEqual(sent["name"] as? String, "Terrace")
        XCTAssertEqual((sent["folders"] as? [Any])?.count, 0)
    }

    func testASecondTryWithAnotherSidekickSendsTheSidekickWhole() async throws {
        server.on("POST /projects", .json(200, Contract.text("project")))
        server.on("PATCH /projects/prj_garden", .json(200, Contract.text("project")))
        var changed = garden
        changed.sidekick.name = "Fern"

        _ = try await projects.create(changed)

        let sent = try XCTUnwrap(server.requests.last?.json)
        XCTAssertEqual(sent.keys.sorted(), ["sidekick"])
        XCTAssertEqual(sent["sidekick"] as? [String: String],
                       ["name": "Fern", "avatar": "frog", "tone": "warm", "model": "auto"])
    }

    /// The project is there, but not as the form says: that is told, and the next try starts the same way.
    func testWhatDiffersAndIsRefusedIsToldInTheServersSentence() async {
        server.on("POST /projects", .json(200, Contract.text("project")))
        server.on("PATCH /projects/prj_garden", .json(422, #"{"detail": "A project's name has at most 60 characters."}"#))
        var changed = garden
        changed.name = "Terrace"
        await XCTAssertThrowsErrorAsync(try await projects.create(changed)) {
            XCTAssertEqual($0 as? ProjectsError, .said("A project's name has at most 60 characters."))
        }
    }

    // MARK: Deleting

    func testDeletingAsksForThatProjectAndOneThatIsGoneAlreadyIsDeleted() async throws {
        server.on("DELETE /projects/prj_garden", .status(204))
        try await projects.delete("prj_garden")
        XCTAssertEqual(server.requests.map { "\($0.method) \($0.path)" }, ["DELETE /projects/prj_garden"])
        XCTAssertNil(server.requests.first?.body)

        server.on("DELETE /projects/prj_old", .json(404, #"{"detail": "There is no such project."}"#))
        try await projects.delete("prj_old")
    }

    func testADeleteThatIsRefusedOrLostSaysSo() async {
        server.on("DELETE /projects/prj_garden", .status(401))
        await XCTAssertThrowsErrorAsync(try await projects.delete("prj_garden")) {
            XCTAssertEqual($0 as? ProjectsError, .signedOut)
        }
        server.on("DELETE /projects/prj_garden", .offline)
        await XCTAssertThrowsErrorAsync(try await projects.delete("prj_garden")) {
            XCTAssertEqual($0 as? ProjectsError, .outOfReach)
        }
        server.on("DELETE /projects/prj_garden", .status(500))
        await XCTAssertThrowsErrorAsync(try await projects.delete("prj_garden")) {
            XCTAssertEqual($0 as? ProjectsError, .unexpected(500))
        }
    }

    func testAProjectWithoutAFolderOrAGoalIsSentWithNone() async throws {
        server.on("POST /projects", .json(201, #"{"id": "prj_a", "name": "Notes"}"#))
        var plain = garden
        plain.goal = ""
        plain.folders = []

        _ = try await projects.create(plain)

        let sent = try XCTUnwrap(server.requests.first?.json)
        XCTAssertEqual(sent["goal"] as? String, "")
        XCTAssertEqual((sent["folders"] as? [Any])?.count, 0)
    }

    func testANameTheServerRefusesIsToldInItsOwnSentence() async {
        server.on("POST /projects", .json(422, #"{"detail": "A project's name has at most 60 characters."}"#))
        await XCTAssertThrowsErrorAsync(try await projects.create(garden)) {
            XCTAssertEqual($0 as? ProjectsError, .said("A project's name has at most 60 characters."))
        }
    }

    func testAServerThatIsGoneSaysSo() async {
        server.on("POST /projects", .offline)
        await XCTAssertThrowsErrorAsync(try await projects.create(garden)) {
            XCTAssertEqual($0 as? ProjectsError, .outOfReach)
        }
    }

    func testTakingAwayWhatWaitsAsksForThatOneOnly() async throws {
        server.on("DELETE /projects/prj_garden/waiting/wait_1", .status(204))

        try await projects.takeAway("wait_1", in: "prj_garden")

        XCTAssertEqual(server.requests.map { "\($0.method) \($0.path)" }, ["DELETE /projects/prj_garden/waiting/wait_1"])
    }

    func testWhatTheServerRefusesIsToldAsItIs() async {
        server.on("GET /projects", .status(401))
        await XCTAssertThrowsErrorAsync(try await projects.projects()) { XCTAssertEqual($0 as? ProjectsError, .signedOut) }
        server.on("DELETE /projects/prj_garden/waiting/wait_9", .json(404, #"{"detail": "Nothing waits under that name."}"#))
        await XCTAssertThrowsErrorAsync(try await projects.takeAway("wait_9", in: "prj_garden")) {
            XCTAssertEqual($0 as? ProjectsError, .said("Nothing waits under that name."))
        }
        server.on("GET /projects", .status(500))
        await XCTAssertThrowsErrorAsync(try await projects.projects()) { XCTAssertEqual($0 as? ProjectsError, .unexpected(500)) }
    }

    func testWithoutASignInNothingIsAsked() async {
        try? tokens.delete()
        await XCTAssertThrowsErrorAsync(try await projects.projects()) { XCTAssertEqual($0 as? ProjectsError, .signedOut) }
        XCTAssertTrue(server.requests.isEmpty)
    }
}

/// A request that was stopped is told apart from a server that did not answer.
final class StoppedTests: XCTestCase {
    func testAStoppedRequestIsACancelledTaskOrACancelledConnection() {
        XCTAssertTrue(Stopped.was(CancellationError()))
        XCTAssertTrue(Stopped.was(URLError(.cancelled)))
        XCTAssertFalse(Stopped.was(URLError(.timedOut)))
        XCTAssertFalse(Stopped.was(URLError(.notConnectedToInternet)))
        XCTAssertFalse(Stopped.was(ProjectsError.outOfReach))
        XCTAssertFalse(Stopped.was(DevicesError.signedOut))
    }
}

/// What the one stream a device keeps open says (docs/contract.md, "Hearing of changes").
final class LiveEventsTests: XCTestCase {
    func testEachEventIsReadWithItsOwnName() {
        var reader = LiveEvents()
        let lines = [
            ": still here", "",
            "event: changed", #"data: {"number": 12}"#, "",
            "event: project_changed", #"data: {"project": "prj_garden", "number": 7}"#, "",
            "event: settings_changed", #"data: {"file": "mine", "version": 5}"#, "",
            "event: something_new", #"data: {"number": 99}"#, "",
            #"data: {"number": 13}"#, "",
        ]
        let read = lines.compactMap { reader.read($0) }
        XCTAssertEqual(read, [.changed(12), .projectChanged("prj_garden", 7), .settingsChanged("mine", 5), .changed(13)],
                       "a project's number is never taken for the main conversation's, and what is new is left out")
    }

    func testALineThatIsNoDataOrCannotBeReadGivesNothing() {
        var reader = LiveEvents()
        XCTAssertNil(reader.read("event: project_changed"))
        XCTAssertNil(reader.read("data: not json"))
        XCTAssertNil(reader.read(#"data: {"project": "prj_garden"}"#), "no number: not told")
        XCTAssertNil(reader.read("id: 4"))
    }
}

/// A project's talk goes to the project's own addresses, in the form of the main conversation.
final class ProjectTransportTests: XCTestCase {
    private var server: StubServer!
    private var transport: BackendTransport!

    override func setUpWithError() throws {
        server = StubServer()
        let tokens = MemoryTokens()
        try tokens.save("the-app-token")
        transport = BackendTransport(address: URL(string: "https://marcel.example.org")!, tokens: tokens,
                                     session: server.session, retryDelays: [.zero]).project("prj_garden")
    }

    func testItsConversationIsAskedAtTheProject() async throws {
        server.on("GET /projects/prj_garden/conversation", .json(200, #"""
            {"messages": [{"id": "m1", "role": "user", "content": "How much are the stones?"},
                          {"id": "m2", "role": "assistant", "content": "1,240 euros."}],
             "times": {}, "running": false, "number": 2}
            """#))

        let conversation = try await transport.conversation()

        XCTAssertEqual(conversation.messages.map(\.text), ["How much are the stones?", "1,240 euros."])
        XCTAssertEqual(server.requests.map(\.path), ["/projects/prj_garden/conversation"])
    }

    func testItHasNoStreamAndNoPageBeforeOfItsOwn() async throws {
        XCTAssertNil(transport.liveChanges(), "the one stream of the main conversation tells of projects too")
        let earlier = try await transport.earlier(before: "m1")
        XCTAssertEqual(earlier.messages, [])
        await transport.seen("run-1")
        XCTAssertTrue(server.requests.isEmpty, "nothing was asked for either")
    }

    /// Each talk stops its own turn. A side chat's stop once went to the main conversation's: it stopped the reply
    /// there and left the side chat running.
    func testStoppingATurnAsksTheTalkItIsIn() async throws {
        let tokens = MemoryTokens()
        try tokens.save("the-app-token")
        let main = BackendTransport(address: URL(string: "https://marcel.example.org")!, tokens: tokens,
                                    session: server.session, retryDelays: [.zero])
        server.on("POST /agent/stop", .status(204))
        server.on("POST /side-chats/side_1/agent/stop", .status(204))
        server.on("POST /projects/prj_garden/agent/stop", .status(204))

        await main.stopTurn()
        await main.sideChat("side_1").stopTurn()
        await transport.stopTurn()

        XCTAssertEqual(server.requests.map { "\($0.method) \($0.path)" },
                       ["POST /agent/stop", "POST /side-chats/side_1/agent/stop", "POST /projects/prj_garden/agent/stop"])
    }

    func testAServerWithoutAStopForASideChatIsLeftAtThatAndTheMainConversationIsNotStopped() async throws {
        let tokens = MemoryTokens()
        try tokens.save("the-app-token")
        let main = BackendTransport(address: URL(string: "https://marcel.example.org")!, tokens: tokens,
                                    session: server.session, retryDelays: [.zero])
        server.on("POST /side-chats/side_1/agent/stop", .status(404))
        server.on("POST /agent/stop", .status(204))

        await main.sideChat("side_1").stopTurn()

        XCTAssertEqual(server.requests.map(\.path), ["/side-chats/side_1/agent/stop"])
    }
}

/// What an async call throws, handed to `check`; a call that throws nothing fails the test.
private func XCTAssertThrowsErrorAsync<T>(_ call: @autoclosure () async throws -> T, _ check: (Error) -> Void,
                                          file: StaticString = #filePath, line: UInt = #line) async {
    do {
        _ = try await call()
        XCTFail("nothing was thrown", file: file, line: line)
    } catch {
        check(error)
    }
}
