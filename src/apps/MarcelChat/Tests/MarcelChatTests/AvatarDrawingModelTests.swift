import AvatarKit
import MarcelCore
import XCTest
@testable import MarcelChat

/// The server's drawings, by hand: it gives the same drawing for the same request, makes a drawing again with the
/// next try, and "draws" what the test says the AI draws next. Never a real AI.
final class HandDrawings: AvatarDrawingsClient, @unchecked Sendable {
    enum Next { case good, bad, fails(any Error) }
    struct Asked: Equatable {
        var what: String
        var request = ""
        var words = ""
        var from: String?
        var attempt = 0
        var faults: [String] = []
        var picture: Data?
    }

    private let lock = NSLock()
    private var script: [Next] = []
    private var calls: [Asked] = []
    private var drawings: [String: AvatarDrawing] = [:]
    private var requests: [String: String] = [:]
    private var loses = false
    private var slow: Duration = .zero
    private var holding = false
    private var tickets = 0
    private var passed = 0
    let good: String
    let bad: String

    init() throws {
        let file = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("contract/avatar_drawing.json")
        let example = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: file)) as? [String: Any])
        var recipe = try XCTUnwrap(example["recipe"] as? [String: Any])
        good = String(decoding: try JSONSerialization.data(withJSONObject: recipe, options: [.sortedKeys]), as: UTF8.self)
        // A main colour that does not show on the dark background: a rule of the ready-made ones.
        var colours = try XCTUnwrap(recipe["colours"] as? [String: Any])
        colours["main"] = "#2c2a2c"
        recipe["colours"] = colours
        bad = String(decoding: try JSONSerialization.data(withJSONObject: recipe, options: [.sortedKeys]), as: UTF8.self)
    }

    /// What the AI draws next, one for each time it is asked. Past the end: a good drawing.
    var draws: [Next] {
        get { lock.withLock { script } }
        set { lock.withLock { script = newValue } }
    }
    var asked: [Asked] { lock.withLock { calls } }
    /// How often the AI was asked, and so paid.
    var paid: Int { lock.withLock { drawings.values.reduce(0) { $0 + $1.attempt } } }
    /// The next drawing is made, but its answer does not arrive.
    var losesTheAnswer: Bool {
        get { lock.withLock { loses } }
        set { lock.withLock { loses = newValue } }
    }
    var takes: Duration {
        get { lock.withLock { slow } }
        set { lock.withLock { slow = newValue } }
    }
    /// Every answer waits until the test lets it pass, in the order asked.
    var holds: Bool {
        get { lock.withLock { holding } }
        set { lock.withLock { holding = newValue } }
    }
    /// Lets the next answers pass.
    func letPass(_ answers: Int = 1) { lock.withLock { passed += answers } }
    /// Waits until this many requests have reached the server.
    func reached(_ requests: Int) async {
        while lock.withLock({ tickets < requests }) { try? await Task.sleep(for: .milliseconds(2)) }
    }
    private func held() async {
        let ticket = lock.withLock { () -> Int in
            guard holding else { return 0 }
            tickets += 1
            return tickets
        }
        while lock.withLock({ ticket > passed }) { try? await Task.sleep(for: .milliseconds(2)) }
    }

    /// The server made this drawing again while the app was away.
    func madeAgainMeanwhile(_ id: String, _ next: Next) {
        lock.withLock {
            guard var drawing = drawings[id] else { return }
            drawing.attempt += 1
            if case .bad = next { drawing.recipe = bad } else { drawing.recipe = good }
            drawings[id] = drawing
        }
    }
    func forgets(_ id: String) { lock.withLock { drawings[id] = nil } }

    private func recipe() throws -> String {
        guard !script.isEmpty else { return good }
        switch script.removeFirst() {
        case .good: return good
        case .bad: return bad
        case .fails(let error): throw error
        }
    }

    func draw(_ words: String, request: String, from: String?) async throws -> AvatarDrawing {
        try? await Task.sleep(for: takes)
        await held()
        return try lock.withLock {
            calls.append(Asked(what: "draw", request: request, words: words, from: from))
            if let id = requests[request], let then = drawings[id] { return then }
            let drawing = AvatarDrawing(id: "d\(drawings.count + 1)", words: words, attempt: 1, recipe: try recipe())
            drawings[drawing.id] = drawing
            requests[request] = drawing.id
            if loses {
                loses = false
                throw AvatarDrawingsError.outOfReach
            }
            return drawing
        }
    }

    func again(_ id: String, attempt: Int, faults: [String], picture: Data?) async throws -> AvatarDrawing {
        try? await Task.sleep(for: takes)
        await held()
        return try lock.withLock {
            calls.append(Asked(what: "again", attempt: attempt, faults: faults, picture: picture))
            guard var drawing = drawings[id] else { throw AvatarDrawingsError.gone }
            if drawing.attempt > attempt { return drawing }
            if attempt >= AvatarDrawing.tries { throw AvatarDrawingsError.noMoreTries }
            drawing.recipe = try recipe()
            drawing.attempt += 1
            drawings[id] = drawing
            return drawing
        }
    }

    func drawing(_ id: String) async throws -> AvatarDrawing {
        try lock.withLock {
            calls.append(Asked(what: "get \(id)"))
            guard let drawing = drawings[id] else { throw AvatarDrawingsError.gone }
            return drawing
        }
    }
}

/// What the app keeps of a drawing between two starts, in a test.
final class KeptInATest: @unchecked Sendable {
    private let lock = NSLock()
    private var data: Data?
    var memory: AvatarDrawingModel.Memory {
        .init(read: { self.lock.withLock { self.data } }, write: { new in self.lock.withLock { self.data = new } })
    }
    var isEmpty: Bool { lock.withLock { data == nil } }
}

@MainActor
final class AvatarDrawingModelTests: XCTestCase {
    private var server: HandDrawings!
    private var kept: KeptInATest!

    override func setUp() async throws {
        server = try HandDrawings()
        kept = KeptInATest()
    }

    private func model(from: String? = nil, check: AvatarDrawingModel.Check = .asTheAppDraws) -> AvatarDrawingModel {
        AvatarDrawingModel(client: server, from: from, memory: kept.memory, check: check)
    }

    // MARK: One at a time, up to three

    func testADrawingThatPassesIsOfferedAndAnotherOneComesBesideItUpToThree() async {
        let model = model()
        XCTAssertFalse(model.canDraw, "without words there is nothing to draw")
        model.words = "  a green frog with a scarf \n"
        XCTAssertTrue(model.canDraw)

        await model.draw()

        XCTAssertEqual(model.offered.map(\.id), ["d1"])
        XCTAssertNil(model.problem)
        XCTAssertFalse(model.making)
        XCTAssertEqual(server.asked.map(\.words), ["a green frog with a scarf"], "the words go without the space around")
        XCTAssertFalse(AvatarLook.read(recipeJSON: model.offered[0].recipe).isStandIn, "what is offered is drawn")

        await model.draw()
        await model.draw()
        XCTAssertEqual(model.offered.map(\.id), ["d1", "d2", "d3"], "the earlier ones stay to choose from")
        XCTAssertEqual(Set(server.asked.map(\.request)).count, 3, "each drawing has a request of its own")
        XCTAssertTrue(server.asked.allSatisfy { $0.request.wholeMatch(of: /[a-z0-9]{1,40}/) != nil })

        XCTAssertFalse(model.canDraw, "three to choose from, not more")
        await model.draw()
        XCTAssertEqual(server.asked.count, 3)
    }

    func testOnlyOneDrawingIsMadeAtATime() async {
        let model = model()
        model.words = "a frog"
        server.takes = .milliseconds(80)

        let first = Task { await model.draw() }
        try? await Task.sleep(for: .milliseconds(20))
        XCTAssertTrue(model.making)
        XCTAssertFalse(model.canDraw)
        await model.draw()
        await first.value

        XCTAssertEqual(server.asked.count, 1)
        XCTAssertEqual(model.offered.count, 1)
    }

    // MARK: A drawing that breaks a rule

    func testADrawingThatBreaksARuleGoesBackWithItsFaultsAndAPictureUntilItPasses() async throws {
        let model = model()
        model.words = "a frog"
        server.draws = [.bad, .bad, .good]

        await model.draw()

        XCTAssertEqual(server.asked.map(\.what), ["draw", "again", "again"])
        XCTAssertEqual(server.asked.dropFirst().map(\.attempt), [1, 2], "each names the try its faults are about")
        for again in server.asked.dropFirst() {
            XCTAssertTrue(again.faults.contains { $0.contains("main colour") && $0.contains("#2c2a2c") }, "\(again.faults)")
            XCTAssertEqual(Array(try XCTUnwrap(again.picture).prefix(4)), [0x89, 0x50, 0x4E, 0x47], "a PNG of it")
        }
        XCTAssertEqual(model.offered.map(\.attempt), [3])
        XCTAssertEqual(model.offered.map(\.recipe), [server.good], "only the drawing that passed is offered")
        XCTAssertNil(model.problem)
    }

    /// The member never sees a drawing that breaks a rule, also not while the next try is made.
    func testWhileADrawingIsMendedNothingOfItIsOffered() async {
        let model = model()
        model.words = "a frog"
        server.draws = [.bad, .good]
        server.takes = .milliseconds(60)

        let making = Task { await model.draw() }
        try? await Task.sleep(for: .milliseconds(90))
        XCTAssertTrue(model.making)
        XCTAssertEqual(model.offered, [])
        await making.value
        XCTAssertEqual(model.offered.count, 1)
    }

    func testAfterTheThirdTryTheAppSaysInItsOwnWordsThatItDidNotWork() async {
        let model = model()
        model.words = "a frog"
        server.draws = [.bad, .bad, .bad]

        await model.draw()

        XCTAssertEqual(server.asked.map(\.what), ["draw", "again", "again"], "the third try is not sent again")
        XCTAssertEqual(model.offered, [])
        XCTAssertEqual(model.problem, AvatarDrawingModel.didNotWork)
        XCTAssertEqual(model.words, "a frog", "the words are still there")
        XCTAssertTrue(model.canDraw)
        // Nothing about rules or tries: those are the app's and the AI's, not the member's.
        for word in ["rule", "tries", "try ", "third", "fault"] {
            XCTAssertFalse(AvatarDrawingModel.didNotWork.localizedCaseInsensitiveContains(word), word)
        }

        // The same words once more is a new drawing, not the one that did not work.
        await model.draw()
        XCTAssertEqual(model.offered.count, 1)
        XCTAssertNil(model.problem)
        XCTAssertEqual(Set(server.asked.filter { $0.what == "draw" }.map(\.request)).count, 2)
    }

    /// The server takes 1 to 20 faults of at most 300 characters each, and a picture of at most 1 MB.
    func testWhatGoesBackFitsWhatTheServerTakes() async {
        let long = String(repeating: "é", count: 400)
        var checks = 0
        let check = AvatarDrawingModel.Check(
            faults: { _ in
                checks += 1
                return checks == 1 ? (1...30).map { "\($0) \(long)" } : []
            },
            picture: { _ in Data(count: 1_000_001) })
        let model = model(check: check)
        model.words = "a frog"

        await model.draw()

        let again = server.asked[1]
        XCTAssertEqual(again.faults.count, 20)
        XCTAssertTrue(again.faults.allSatisfy { $0.unicodeScalars.count <= 300 && !$0.isEmpty })
        XCTAssertNil(again.picture, "a picture over 1 MB does not go; the words do")
        XCTAssertEqual(model.offered.count, 1)
    }

    // MARK: What the server says

    func testTheServersOwnSentenceIsShownAsItComesAndTheWordsStay() async {
        let limit = "You have reached what you may spend today. Tomorrow there is room again."
        let model = model()
        model.words = "a frog"
        server.draws = [.fails(AvatarDrawingsError.said(limit))]

        await model.draw()

        XCTAssertEqual(model.problem, limit)
        XCTAssertEqual(model.offered, [])
        XCTAssertEqual(model.words, "a frog")
        XCTAssertTrue(model.canDraw)

        // The member presses again: the same request, which the server starts anew.
        await model.draw()
        XCTAssertNil(model.problem)
        XCTAssertEqual(model.offered.count, 1)
        XCTAssertEqual(Set(server.asked.map(\.request)).count, 1)
    }

    func testARefusalWhileADrawingIsMendedKeepsWhatWasPaidFor() async {
        let noAI = "The AI could not be reached. Try again in a moment."
        let model = model()
        model.words = "a frog"
        server.draws = [.bad, .fails(AvatarDrawingsError.said(noAI)), .good]

        await model.draw()
        XCTAssertEqual(model.problem, noAI)
        XCTAssertEqual(model.offered, [])

        // Again: the drawing that is there is mended, not a new one paid for.
        await model.draw()
        XCTAssertEqual(server.asked.filter { $0.what == "draw" }.count, 1)
        XCTAssertEqual(model.offered.map(\.id), ["d1"])
        XCTAssertEqual(model.offered.map(\.attempt), [2])
        XCTAssertNil(model.problem)
    }

    /// No answer came: the same request again gives the drawing that was made, and nothing is paid twice.
    func testWhenNoAnswerComesTheSameRequestIsSentAgain() async {
        let model = model()
        model.words = "a frog"
        server.losesTheAnswer = true

        await model.draw()
        XCTAssertEqual(model.problem, AvatarDrawingsError.outOfReach.sentence)
        XCTAssertEqual(model.offered, [])

        await model.draw()
        XCTAssertEqual(model.offered.map(\.id), ["d1"])
        XCTAssertEqual(server.paid, 1)
        XCTAssertEqual(server.asked.map(\.request).count, 2)
        XCTAssertEqual(Set(server.asked.map(\.request)).count, 1)
    }

    func testOtherWordsAfterARefusalAreANewRequest() async {
        let model = model()
        model.words = "a frog"
        server.draws = [.fails(AvatarDrawingsError.said("Not now."))]
        await model.draw()

        model.words = "a blue frog"
        await model.draw()

        XCTAssertEqual(server.asked.map(\.words), ["a frog", "a blue frog"])
        XCTAssertEqual(Set(server.asked.map(\.request)).count, 2, "the same request with other words is refused")
        XCTAssertEqual(model.offered.count, 1)
    }

    func testASignInThatIsGoneSaysSo() async {
        let model = model()
        model.words = "a frog"
        server.draws = [.fails(AvatarDrawingsError.signedOut)]

        await model.draw()

        XCTAssertTrue(model.signedOut)
        XCTAssertEqual(model.problem, AvatarDrawingsError.signedOut.sentence)
    }

    func testAMistakeOfTheAppsOwnIsMendedWithANewRequest() async {
        let model = model()
        model.words = "a frog"
        server.draws = [.fails(AvatarDrawingsError.otherWords)]

        await model.draw()

        XCTAssertEqual(model.offered.count, 1)
        XCTAssertEqual(Set(server.asked.map(\.request)).count, 2)

        // Twice in a row it is said, not tried for ever.
        server.draws = [.fails(AvatarDrawingsError.otherWords), .fails(AvatarDrawingsError.otherWords)]
        await model.draw()
        XCTAssertEqual(model.problem, AvatarDrawingsError.otherWords.sentence)
        XCTAssertEqual(server.asked.count, 4)
    }

    // MARK: To change one of your own

    func testToChangeOneOfYourOwnItsRecipeGoesAlong() async {
        let model = model(from: server.good)
        model.words = "with a red scarf"

        await model.draw()

        XCTAssertEqual(server.asked.map(\.from), [server.good])
    }

    // MARK: After the app was closed

    func testAfterBeingClosedItGoesOnWithTheSameRequestAndWhatWasOfferedIsThere() async {
        let first = model()
        first.words = "a frog"
        await first.draw()
        // The app is closed while the second is made: the request is stopped on this side, the server finishes it.
        server.draws = [.fails(CancellationError())]
        await first.draw()
        XCTAssertNil(first.problem, "a request the app stopped itself is no problem to tell")
        XCTAssertEqual(first.offered.map(\.id), ["d1"])

        let second = model()
        XCTAssertEqual(second.words, "a frog")
        XCTAssertEqual(second.offered.map(\.id), ["d1"])
        XCTAssertTrue(second.isWaiting, "a drawing was being made")
        await second.goOn()

        XCTAssertEqual(second.offered.count, 2)
        let requests = server.asked.filter { $0.what == "draw" }.map(\.request)
        XCTAssertEqual(requests.count, 3)
        XCTAssertEqual(requests[1], requests[2], "the same request as before the app was closed")
        XCTAssertFalse(second.isWaiting)
    }

    func testClosedWhileADrawingWasMendedItGoesOnFromTheDrawingAsItStands() async {
        let first = model()
        first.words = "a frog"
        server.draws = [.bad, .fails(CancellationError())]
        await first.draw()
        XCTAssertEqual(first.offered, [])
        // Meanwhile the server finished the second try.
        server.madeAgainMeanwhile("d1", .good)

        let second = model()
        await second.goOn()

        XCTAssertEqual(server.asked.suffix(1).map(\.what), ["get d1"], "asked for by its id: nothing is paid again")
        XCTAssertEqual(server.asked.filter { $0.what == "draw" }.count, 1)
        XCTAssertEqual(second.offered.map(\.attempt), [2])
    }

    /// What stopped with a reason waits for the member's own press: opening the app asks nothing and pays nothing.
    func testWhatWasRefusedIsNotAskedAgainWithoutThePress() async {
        let first = model()
        first.words = "a frog"
        server.draws = [.fails(AvatarDrawingsError.said("Not now."))]
        await first.draw()

        let second = model()
        XCTAssertFalse(second.isWaiting)
        await second.goOn()

        XCTAssertEqual(server.asked.count, 1)
        XCTAssertEqual(second.words, "a frog")
    }

    func testADrawingTheServerNoLongerKeepsIsLetGoQuietly() async {
        let first = model()
        first.words = "a frog"
        server.draws = [.bad, .fails(CancellationError())]
        await first.draw()
        server.forgets("d1")

        let second = model()
        await second.goOn()

        XCTAssertNil(second.problem)
        XCTAssertFalse(second.isWaiting)
        XCTAssertEqual(server.asked.filter { $0.what == "draw" }.count, 1, "no new drawing without the member's press")
        XCTAssertEqual(second.words, "a frog")
    }

    func testForgettingLeavesNothingOnTheDevice() async {
        let model = model()
        model.words = "a frog"
        await model.draw()
        XCTAssertFalse(kept.isEmpty)

        model.forget()

        XCTAssertTrue(kept.isEmpty)
        XCTAssertEqual(model.words, "")
        XCTAssertEqual(model.offered, [])
        XCTAssertNil(model.problem)
    }

    // MARK: Forgotten while a drawing is made

    /// Starts a drawing from these words and forgets everything while the server is still busy with it.
    private func forgottenWhileMade(_ words: String = "a secret mouse") async -> (AvatarDrawingModel, Task<Void, Never>) {
        server.holds = true
        let model = model()
        model.words = words
        let making = Task { await model.draw() }
        await server.reached(1)
        XCTAssertFalse(kept.isEmpty, "the request under way is kept")
        model.forget()
        XCTAssertTrue(kept.isEmpty)
        XCTAssertFalse(model.making)
        return (model, making)
    }

    private func assertNothingCameBack(_ model: AvatarDrawingModel, file: StaticString = #filePath, line: UInt = #line) {
        XCTAssertEqual(model.offered, [], file: file, line: line)
        XCTAssertNil(model.problem, file: file, line: line)
        XCTAssertFalse(model.signedOut, file: file, line: line)
        XCTAssertFalse(model.making, file: file, line: line)
        XCTAssertFalse(model.isWaiting, file: file, line: line)
        XCTAssertEqual(model.words, "", file: file, line: line)
        XCTAssertTrue(kept.isEmpty, "nothing is written on the device after it was forgotten", file: file, line: line)
    }

    /// After a sign-out the next member uses this device: the words of the one before do not come back with a
    /// drawing that was still under way.
    func testADrawingThatPassesAfterItWasForgottenIsNotOfferedAndNotKept() async {
        let (model, making) = await forgottenWhileMade()

        server.letPass()
        await making.value

        assertNothingCameBack(model)
    }

    func testADrawingThatFailsAfterItWasForgottenSaysNothingAndKeepsNothing() async {
        for failure in [AvatarDrawingsError.said("Not now."), .signedOut, .outOfReach, .otherWords, .gone] {
            kept = KeptInATest()
            server.draws = [.fails(failure)]
            let (model, making) = await forgottenWhileMade()

            // More than one, so that a request sent for nobody is seen and not waited for.
            server.letPass(5)
            await making.value

            assertNothingCameBack(model)
            XCTAssertEqual(server.asked.filter { $0.what == "draw" }.count, 1, "\(failure): no new request for nobody")
            server = try? HandDrawings()
        }
    }

    /// A drawing with a fault that comes in after it was forgotten is not sent back: that costs money for nobody.
    func testADrawingWithAFaultIsNotMendedAfterItWasForgotten() async {
        server.draws = [.bad, .good]
        let (model, making) = await forgottenWhileMade()

        // More than one, so that an `again` sent for nobody is seen and not waited for.
        server.letPass(5)
        await making.value

        XCTAssertEqual(server.asked.map(\.what), ["draw"], "no `again` is sent")
        assertNothingCameBack(model)
    }

    func testForgottenWhileADrawingIsMendedNothingOfItComesBack() async {
        server.holds = true
        server.draws = [.bad, .good]
        let model = model()
        model.words = "a secret mouse"
        let making = Task { await model.draw() }
        await server.reached(1)
        server.letPass()
        await server.reached(2)

        model.forget()
        server.letPass()
        await making.value

        XCTAssertEqual(server.asked.map(\.what), ["draw", "again"], "the one that was under way, and no other")
        assertNothingCameBack(model)
    }

    /// A new drawing may be asked for at once after forgetting, also while the old one is still coming in. The old
    /// one's end changes nothing of the new one.
    func testANewDrawingBegunMeanwhileIsNotTouchedByTheOldOne() async {
        let (model, old) = await forgottenWhileMade()
        model.words = "a cat"
        XCTAssertTrue(model.canDraw, "at once, also while the old one is still coming in")
        let new = Task { await model.draw() }
        await server.reached(2)

        // The old one's answer comes first.
        server.letPass()
        await old.value
        XCTAssertTrue(model.making, "the new one is still being made")
        XCTAssertEqual(model.offered, [])
        XCTAssertEqual(model.words, "a cat")

        server.letPass()
        await new.value
        XCTAssertEqual(model.offered.map(\.words), ["a cat"])
        XCTAssertFalse(model.making)
        let reopened = self.model()
        XCTAssertEqual(reopened.words, "a cat")
        XCTAssertEqual(reopened.offered.map(\.words), ["a cat"], "only the new one is kept")
        XCTAssertFalse(reopened.isWaiting)
    }

    /// Signing out forgets every place together. A model that is still alive then, with a drawing under way, writes
    /// nothing back and shows nothing of it.
    func testForgettingEveryPlaceAlsoStopsAModelThatIsStillAlive() async throws {
        let name = "avatar-drawings-test-\(UUID().uuidString)"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: name))
        defer { defaults.removePersistentDomain(forName: name) }
        server.holds = true
        let model = AvatarDrawingModel(client: server, memory: .onThisDevice("marcel", defaults: defaults))
        model.words = "a secret mouse"
        let making = Task { await model.draw() }
        await server.reached(1)
        XCTAssertNotNil(defaults.object(forKey: AvatarDrawingModel.Memory.key))

        AvatarDrawingModel.Memory.forgetAll(defaults: defaults)
        XCTAssertEqual(model.words, "", "what the model shows is gone at once")
        server.letPass()
        await making.value

        XCTAssertNil(defaults.object(forKey: AvatarDrawingModel.Memory.key), "nothing is written back")
        XCTAssertEqual(model.offered, [])
        XCTAssertEqual(model.words, "")
        XCTAssertNil(model.problem)
        XCTAssertFalse(model.making)

        // It is of use again for whoever signs in next.
        server.holds = false
        model.words = "a cat"
        await model.draw()
        XCTAssertEqual(model.offered.map(\.words), ["a cat"])
    }

    func testWhatIsKeptThatCannotBeReadIsNothing() {
        kept.memory.write(Data("not what the app wrote".utf8))
        let model = model()
        XCTAssertEqual(model.words, "")
        XCTAssertEqual(model.offered, [])
    }

    /// On the device each place that draws keeps its own, and signing out forgets them all together.
    func testWhatIsKeptOnTheDeviceIsByPlaceAndForgottenTogether() async throws {
        let name = "avatar-drawings-test-\(UUID().uuidString)"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: name))
        defer { defaults.removePersistentDomain(forName: name) }
        func place(_ place: String) -> AvatarDrawingModel {
            AvatarDrawingModel(client: server, memory: .onThisDevice(place, defaults: defaults))
        }

        let marcel = place("marcel")
        marcel.words = "a frog"
        await marcel.draw()
        let project = place("new-project")
        XCTAssertEqual(project.words, "", "another place starts empty")
        project.words = "a mouse"
        await project.draw()

        XCTAssertEqual(place("marcel").words, "a frog")
        XCTAssertEqual(place("marcel").offered.map(\.id), ["d1"])
        XCTAssertEqual(place("new-project").offered.map(\.id), ["d2"])

        marcel.forget()
        XCTAssertEqual(place("marcel").words, "")
        XCTAssertEqual(place("new-project").words, "a mouse", "forgetting one place leaves the other")

        AvatarDrawingModel.Memory.forgetAll(defaults: defaults)
        XCTAssertEqual(place("new-project").words, "")
        XCTAssertNil(defaults.object(forKey: AvatarDrawingModel.Memory.key))
    }

    // MARK: The words

    /// The server takes 300 characters and counts as it does, not as a phone does: a family of four is one sign on
    /// the phone and seven for the server.
    func testTheWordsAreAtMost300CharactersAsTheServerCounts() {
        let model = model()
        model.words = String(repeating: "a", count: 320)
        XCTAssertEqual(model.words.count, 300)

        let family = "👨‍👩‍👧‍👦"
        XCTAssertEqual(family.unicodeScalars.count, 7)
        model.words = String(repeating: family, count: 50)
        XCTAssertEqual(model.words, String(repeating: family, count: 42), "whole signs only: 42 times 7 is 294")

        model.words = " \n "
        XCTAssertFalse(model.canDraw)
    }
}
