import Foundation
import XCTest

@testable import MarcelCore

/// An avatar from a description (docs/contract.md, "Avatars"), against the example of `src/contract/`.
final class BackendAvatarDrawingsTests: XCTestCase {
    private var server: StubServer!
    private var tokens: MemoryTokens!
    private var drawings: BackendAvatarDrawings!

    override func setUpWithError() throws {
        (server, tokens) = (StubServer(), MemoryTokens())
        try tokens.save("the-app-token")
        drawings = BackendAvatarDrawings(address: URL(string: "https://marcel.example.org")!, tokens: tokens,
                                         session: server.session)
    }

    private func asked() -> [String] { server.requests.map { "\($0.method) \($0.path)" } }

    func testADrawingIsAskedForWithTheMembersWordsAndTheAppsOwnRequest() async throws {
        server.on("POST /avatar-drawings", .json(201, Contract.text("avatar_drawing")))

        let drawing = try await drawings.draw("a green frog with a scarf", request: "r1a2b3", from: nil)

        XCTAssertEqual(drawing.id, "k3f92x8q")
        XCTAssertEqual(drawing.words, "a green frog with a scarf")
        XCTAssertEqual(drawing.attempt, 1)
        // The recipe as text, as the app's reader takes it: the same object the server gave.
        let recipe = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(drawing.recipe.utf8)) as? NSDictionary)
        let example = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(Contract.text("avatar_drawing").utf8))
            as? [String: Any])
        XCTAssertEqual(recipe, example["recipe"] as? NSDictionary)
        XCTAssertEqual(recipe["name"] as? String, "own-k3f92x8q")

        let request = try XCTUnwrap(server.requests.first)
        XCTAssertEqual(request.headers["Authorization"], "Bearer the-app-token")
        XCTAssertEqual(request.json as NSDictionary?, ["request": "r1a2b3", "words": "a green frog with a scarf"])
    }

    /// To change an avatar of one's own, its recipe goes along as an object, not as text in text.
    func testChangingOneOfYourOwnSendsItsRecipeAlong() async throws {
        server.on("POST /avatar-drawings", .json(200, Contract.text("avatar_drawing")))

        _ = try await drawings.draw("with a red scarf", request: "r2", from: #"{"version": 1, "name": "own-old1"}"#)

        let sent = try XCTUnwrap(server.requests.first?.json)
        XCTAssertEqual(sent["from"] as? NSDictionary, ["version": 1, "name": "own-old1"])
    }

    /// Sent again with what is wrong and a picture of it: the try the faults are about, each fault, and the PNG.
    func testADrawingIsMadeAgainWithItsFaultsAndItsPicture() async throws {
        server.on("POST /avatar-drawings/k3f92x8q/again", .json(200, Contract.text("avatar_drawing")))
        let png = Data([0x89, 0x50, 0x4E, 0x47])

        _ = try await drawings.again("k3f92x8q", attempt: 1, faults: ["The animal is in 2 pieces."], picture: png)
        _ = try await drawings.again("k3f92x8q", attempt: 2, faults: ["Too dark."], picture: nil)

        XCTAssertEqual(asked(), ["POST /avatar-drawings/k3f92x8q/again", "POST /avatar-drawings/k3f92x8q/again"])
        let first = try XCTUnwrap(server.requests.first?.json)
        XCTAssertEqual(first["try"] as? Int, 1)
        XCTAssertEqual(first["faults"] as? [String], ["The animal is in 2 pieces."])
        XCTAssertEqual(first["picture"] as? String, png.base64EncodedString())
        let second = try XCTUnwrap(server.requests.last?.json)
        XCTAssertEqual(second["try"] as? Int, 2)
        XCTAssertTrue(second["picture"] is NSNull, "no picture is null, not left out")
    }

    func testADrawingIsAskedForAgainByItsIdAfterTheAppWasClosed() async throws {
        server.on("GET /avatar-drawings/k3f92x8q", .json(200, Contract.text("avatar_drawing")))

        let drawing = try await drawings.drawing("k3f92x8q")

        XCTAssertEqual(drawing.id, "k3f92x8q")
        XCTAssertEqual(asked(), ["GET /avatar-drawings/k3f92x8q"])
    }

    /// One try may take three minutes: the app waits longer than that, and does not give up at the usual quarter.
    func testTheAppWaitsAsLongAsOneTryMayTake() {
        XCTAssertGreaterThan(BackendAvatarDrawings.wait, 180)
    }

    /// The server's own sentence is told as it is: at the daily limit, when the AI cannot be reached, when three are
    /// being made already.
    func testWhatTheServerRefusesIsToldInItsOwnSentence() async {
        let limit = "You have reached what you may spend today. Tomorrow there is room again."
        server.on("POST /avatar-drawings", .json(429, #"{"detail": "\#(limit)"}"#))
        await XCTAssertThrowsErrorAsync(try await drawings.draw("a frog", request: "r1", from: nil)) {
            XCTAssertEqual($0 as? AvatarDrawingsError, .said(limit))
        }
        let noAI = "The AI could not be reached. Try again in a moment."
        server.on("POST /avatar-drawings/k3/again", .json(503, #"{"detail": "\#(noAI)"}"#))
        await XCTAssertThrowsErrorAsync(try await drawings.again("k3", attempt: 1, faults: ["x"], picture: nil)) {
            XCTAssertEqual($0 as? AvatarDrawingsError, .said(noAI))
        }
    }

    func testTheThirdTryOtherWordsADrawingThatIsGoneAndASignOutEachSaySo() async {
        server.on("POST /avatar-drawings/k3/again", .json(409, #"{"detail": "The third try cannot be made again."}"#))
        await XCTAssertThrowsErrorAsync(try await drawings.again("k3", attempt: 3, faults: ["x"], picture: nil)) {
            XCTAssertEqual($0 as? AvatarDrawingsError, .noMoreTries)
        }
        server.on("POST /avatar-drawings", .json(409, #"{"detail": "This request had other words."}"#))
        await XCTAssertThrowsErrorAsync(try await drawings.draw("a cat", request: "r1", from: nil)) {
            XCTAssertEqual($0 as? AvatarDrawingsError, .otherWords)
        }
        server.on("GET /avatar-drawings/old", .json(404, #"{"detail": "There is no such drawing."}"#))
        await XCTAssertThrowsErrorAsync(try await drawings.drawing("old")) {
            XCTAssertEqual($0 as? AvatarDrawingsError, .gone)
        }
        server.on("GET /avatar-drawings/k3", .status(401))
        await XCTAssertThrowsErrorAsync(try await drawings.drawing("k3")) {
            XCTAssertEqual($0 as? AvatarDrawingsError, .signedOut)
        }
        server.on("GET /avatar-drawings/k3", .offline)
        await XCTAssertThrowsErrorAsync(try await drawings.drawing("k3")) {
            XCTAssertEqual($0 as? AvatarDrawingsError, .outOfReach)
        }
        server.on("GET /avatar-drawings/k3", .json(200, #"{"id": "k3", "words": "x"}"#))
        await XCTAssertThrowsErrorAsync(try await drawings.drawing("k3")) {
            XCTAssertEqual($0 as? AvatarDrawingsError, .unexpected(200), "an answer without a recipe is no drawing")
        }
    }

    /// The app makes up a request for each drawing: 1 to 40 small letters or digits, another each time.
    func testARequestIsSmallLettersAndDigitsAndAnotherEachTime() {
        let one = AvatarDrawing.newRequest(), two = AvatarDrawing.newRequest()
        XCTAssertNotNil(one.wholeMatch(of: /[a-z0-9]{1,40}/))
        XCTAssertNotEqual(one, two)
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
