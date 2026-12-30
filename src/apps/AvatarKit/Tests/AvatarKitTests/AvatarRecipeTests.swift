import XCTest
@testable import AvatarKit

/// The reader: a recipe becomes an avatar, or the stand-in (the two square eyes on gold). Never a crash.
final class AvatarRecipeTests: XCTestCase {
    /// A small valid recipe: a head, a body, a tail that moves, a bow of 18 accessory pixels, two eyes on the head.
    private let valid = """
    {"version": 1, "name": "test", "words": "a test animal with a bow",
     "colours": {"main": "#e8b450", "extra": {"e": "#9c5a2c"}, "app": {"wheel": 45, "shift": 0}},
     "mouth": "drawn",
     "face": {"eyeL": [12, 4], "eyeR": [18, 4], "mouth": [16, 9]},
     "parts": [
       {"x": 22, "y": 20, "rows": ["b.", "b.", "b.", "ee", "ee"], "tag": "tail"},
       {"x": 10, "y": 11, "blob": {"w": 12, "h": 9, "letter": "b", "top": [1], "bottom": [1]}, "group": "body"},
       {"x": 9, "y": 0, "blob": {"w": 14, "h": 14, "letter": "b", "top": [3, 1, 0], "bottom": [0, 1, 2, 4]}, "group": "head"}
     ],
     "accessory": {"kind": "bow", "w": 6, "x": 13, "y": 18}}
    """

    private func replaced(_ text: String, _ old: String, _ new: String) -> String {
        XCTAssertTrue(text.contains(old), "the test recipe has no \(old)")
        return text.replacingOccurrences(of: old, with: new)
    }

    // MARK: An avatar of one's own (docs/contract.md, "Avatars")

    /// The server names an avatar of one's own `own-` and an id of small letters or digits. A ready-made one has
    /// small letters only. Nothing else is a name.
    func testARecipeOfOnesOwnIsReadUnderTheNameTheServerGaveIt() {
        let own = AvatarLook.read(recipeJSON: replaced(valid, "\"name\": \"test\"", "\"name\": \"own-k3f92x8q\""))
        XCTAssertFalse(own.isStandIn)
        XCTAssertEqual(own.code, "own-k3f92x8q")
        let longest = "own-" + String(repeating: "a1", count: 20)
        XCTAssertFalse(AvatarLook.read(recipeJSON: replaced(valid, "\"name\": \"test\"", "\"name\": \"\(longest)\"")).isStandIn)
        for name in ["own-", "own-K3F", "Own-k3f", "own-k3f-9", "frog-1", "frog1", "own_k3f", longest + "a", "own- k3f", ""] {
            let look = AvatarLook.read(recipeJSON: replaced(valid, "\"name\": \"test\"", "\"name\": \"\(name)\""))
            XCTAssertTrue(look.isStandIn, "\"\(name)\" is no name of an avatar")
        }
    }

    /// The contract's example of a drawing: its recipe is one the app draws, with nothing to mend.
    func testTheContractsExampleOfADrawingIsARecipeTheAppDraws() throws {
        let file = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("contract/avatar_drawing.json")
        let drawing = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: file)) as? [String: Any])
        let recipe = try XCTUnwrap(drawing["recipe"])
        let json = String(decoding: try JSONSerialization.data(withJSONObject: recipe), as: UTF8.self)

        XCTAssertEqual(OwnAvatar.faults(recipeJSON: json), [])
        XCTAssertEqual(AvatarLook.read(recipeJSON: json).code, "own-k3f92x8q")
        XCTAssertNotNil(OwnAvatar.picture(recipeJSON: json))
    }

    /// What is wrong with a drawing is told to the AI all at once, each rule with where it is broken: the AI gets
    /// three tries, and one fault a try would waste them.
    func testEveryRuleADrawingBreaksIsToldAtOnceWithWhere() {
        XCTAssertEqual(OwnAvatar.faults(recipeJSON: valid), [])

        // In two pieces, with a main colour that does not show on the dark background, and no room for the bow.
        var broken = replaced(valid, "\"parts\": [", "\"parts\": [{\"x\": 0, \"y\": 0, \"rows\": [\"b\"]},")
        broken = replaced(broken, "#e8b450", "#2c2a2c")
        let faults = OwnAvatar.faults(recipeJSON: broken)

        XCTAssertGreaterThanOrEqual(faults.count, 2, "\(faults)")
        XCTAssertTrue(faults.contains { $0.contains("2 pieces") }, "\(faults)")
        XCTAssertTrue(faults.contains { $0.contains("main colour") && $0.contains("#2c2a2c") }, "\(faults)")
        XCTAssertTrue(faults.allSatisfy { $0.count <= 300 }, "the server takes 300 characters for a fault")

        // An eye beside the head: it says which eye and where.
        let eyeOff = OwnAvatar.faults(recipeJSON: replaced(valid, "\"eyeL\": [12, 4]", "\"eyeL\": [1, 4]"))
        XCTAssertTrue(eyeOff.contains { $0.contains("[1, 4]") }, "\(eyeOff)")
        // A piece off the canvas: how many pixels are lost.
        let cut = OwnAvatar.faults(recipeJSON: replaced(valid, "\"x\": 22, \"y\": 20", "\"x\": 40, \"y\": 20"))
        XCTAssertTrue(cut.contains { $0.contains("cut off") }, "\(cut)")
    }

    /// A recipe the app cannot read at all has one fault, which names what cannot be read.
    func testARecipeThatCannotBeReadSaysWhichPartCannot() {
        XCTAssertEqual(OwnAvatar.faults(recipeJSON: "{not json").count, 1)
        let noEye = OwnAvatar.faults(recipeJSON: replaced(valid, "\"eyeL\": [12, 4], ", ""))
        XCTAssertEqual(noEye.count, 1)
        XCTAssertTrue(noEye[0].contains("eyeL"), "\(noEye)")
        let version = OwnAvatar.faults(recipeJSON: replaced(valid, "\"version\": 1", "\"version\": 2"))
        XCTAssertTrue(version[0].contains("version"), "\(version)")
        XCTAssertNil(OwnAvatar.picture(recipeJSON: "{not json"), "nothing to draw")
    }

    /// The AI gets the drawing to look at: a PNG, enlarged so that a pixel can be told from its neighbour, and far
    /// under the megabyte the server takes. Also of a drawing that breaks a rule: that is the one to mend.
    func testTheDrawingIsAPNGForTheAIToLookAtAlsoWhenItBreaksARule() throws {
        let png = try XCTUnwrap(OwnAvatar.picture(recipeJSON: valid))
        XCTAssertEqual(Array(png.prefix(8)), [0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A])
        XCTAssertLessThan(png.count, 200_000)

        let twoPieces = replaced(valid, "\"parts\": [", "\"parts\": [{\"x\": 0, \"y\": 0, \"rows\": [\"b\"]},")
        XCTAssertFalse(OwnAvatar.faults(recipeJSON: twoPieces).isEmpty)
        let broken = try XCTUnwrap(OwnAvatar.picture(recipeJSON: twoPieces))
        XCTAssertNotEqual(broken, png)
    }

    func testAValidRecipeIsAnAvatar() {
        XCTAssertNoThrow(try AvatarRecipe.read(Data(valid.utf8)))
        let look = AvatarLook.read(recipeJSON: valid)
        XCTAssertFalse(look.isStandIn)
        XCTAssertEqual(look.code, "test")
        XCTAssertEqual(look.inWords, "A test animal with a bow")
    }

    /// Every file in the bundle is a recipe the reader accepts, and says which rule it breaks when it does not.
    func testEveryBundledRecipeIsRead() throws {
        let folder = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("../Sources/AvatarKit/Resources/recipes").standardized
        let files = try FileManager.default.contentsOfDirectory(atPath: folder.path).filter { $0.hasSuffix(".json") }
        XCTAssertEqual(files.count, 15)
        for file in files {
            XCTAssertNoThrow(try AvatarRecipe.read(Data(contentsOf: folder.appendingPathComponent(file))), file)
        }
    }

    func testBrokenRecipesGiveTheStandIn() {
        let broken: [(String, String)] = [
            ("nonsense JSON", "{not json"),
            ("empty data", ""),
            ("the wrong version", replaced(valid, "\"version\": 1", "\"version\": 2")),
            ("a bad letter", replaced(valid, "\"letter\": \"b\", \"top\": [3", "\"letter\": \"Q\", \"top\": [3")),
            ("a piece off the canvas", replaced(valid, "\"x\": 22, \"y\": 20", "\"x\": 40, \"y\": 20")),
            ("two islands", replaced(valid, "\"parts\": [", "\"parts\": [{\"x\": 0, \"y\": 0, \"rows\": [\"b\"]},")),
            ("no eye", replaced(valid, "\"eyeL\": [12, 4], ", "")),
            ("a low-contrast main colour", replaced(valid, "#e8b450", "#2c2a2c")),
            ("no accessory", replaced(valid, "\"kind\": \"bow\"", "\"kind\": \"fishing rod\"")),
            ("a negative top", replaced(valid, "\"top\": [3, 1, 0]", "\"top\": [-1, 1, 0]")),
            ("a negative bottom", replaced(valid, "\"bottom\": [0, 1, 2, 4]", "\"bottom\": [-3, 1, 2, 4]")),
            ("a huge x", replaced(valid, "\"x\": 22, \"y\": 20", "\"x\": 9223372036854775807, \"y\": 20")),
            ("a huge negative y", replaced(valid, "\"x\": 22, \"y\": 20", "\"x\": 22, \"y\": -9223372036854775808")),
            ("a huge accessory x", replaced(valid, "\"x\": 13, \"y\": 18", "\"x\": 9223372036854775807, \"y\": 18")),
            ("a huge eye", replaced(valid, "\"eyeL\": [12, 4]", "\"eyeL\": [9223372036854775807, 4]")),
            ("a huge block width", replaced(valid, "\"w\": 14, \"h\": 14", "\"w\": 9223372036854775807, \"h\": 14")),
            ("a part with nothing drawn", replaced(valid, "\"rows\": [\"b.\", \"b.\", \"b.\", \"ee\", \"ee\"]", "\"rows\": [\"..\", \"..\"]")),
            ("a minus sign in a colour", replaced(valid, "#e8b450", "#-fffff")),
        ]
        for (what, json) in broken {
            let look = AvatarLook.read(recipeJSON: json)
            XCTAssertTrue(look.isStandIn, "\(what) should give the stand-in")
        }
    }

    func testTheStandInIsGoldWithBlueButtons() {
        XCTAssertEqual(AvatarLook.standIn.main.hex, "#ebc141")
        XCTAssertEqual(AvatarLook.standIn.second.hex, "#8faffc")
    }

    func testAnOldCodeAndAnUnknownOneGiveTheStandIn() {
        XCTAssertNil(AvatarLook(code: "giraffe-00k8-0jeq"))
        XCTAssertNil(AvatarLook(code: "unicorn-00k8-0jeq"))
        XCTAssertNil(AvatarLook(code: ""))
        XCTAssertTrue(AvatarLook.forCode("giraffe-00k8-0jeq").isStandIn)
        XCTAssertTrue(AvatarLook.forCode("no-such-animal").isStandIn)
        XCTAssertTrue(AvatarLook.forCode(nil).isStandIn)
    }

    func testTheFifteenReadyMadeAvatarsAreAvatarsNotStandIns() {
        let rows = AvatarLook.readyMade.map { $0.map(\.code) }
        XCTAssertEqual(rows, [
            ["giraffe", "elephant", "rhino", "lion", "tiger"],
            ["duck", "frog", "axolotl", "crocodile", "narwhal"],
            ["hedgehog", "raccoon", "owl", "bat", "unicorn"],
        ])
        for look in rows.flatMap({ $0 }).map({ AvatarLook.forCode($0) }) {
            XCTAssertFalse(look.isStandIn, look.code)
        }
    }

    /// The seven whose drawing has its own mouth get no mouth from the app: the approved picture has none extra.
    func testTheSevenWithTheirOwnMouthGetNoExtraOne() {
        for code in ["elephant", "duck", "frog", "axolotl", "crocodile", "owl", "bat"] {
            guard let mouth = AvatarLook(code: code)?.recipe?.animal.mouth else {
                return XCTFail("\(code) is not an avatar")
            }
            if case .inDrawing = mouth {} else { XCTFail("\(code) still draws an extra mouth") }
        }
    }

    /// A mirrored piece whose rows differ in length: each row turns over inside the piece's width, so a short row stays
    /// on its own line instead of moving to the other side.
    func testAMirroredPieceWithRowsOfDifferentLengthsMirrorsRight() throws {
        let text = replaced(valid, #"{"x": 22, "y": 20, "rows": ["b.", "b.", "b.", "ee", "ee"], "tag": "tail"},"#,
            #"{"x": 22, "y": 20, "rows": ["b.", "b.", "b.", "ee", "ee"], "tag": "tail"}, {"x": 8, "y": 10, "rows": ["bb", "b"], "mirror": true, "group": "body"},"#)
        let recipe = try AvatarRecipe.read(Data(text.utf8))
        let mirrored = recipe.animal.parts.filter { $0.side == .right && $0.pixels.count == 2 }
        let piece = try XCTUnwrap(mirrored.first)
        let b = try XCTUnwrap(recipeInk("b"))
        XCTAssertEqual(piece.pixels, [[b, b], [empty, b]], "the short row is on the right of the mirror image")
    }

    /// The eyes of `valid` are at (12, 4) and (18, 4); a piece added to the head lies under the left one.
    private func withHeadPiece(_ piece: String) -> String {
        replaced(valid, anchor, anchor + ", " + piece)
    }

    private let anchor = #"{"x": 9, "y": 0, "blob": {"w": 14, "h": 14, "letter": "b", "top": [3, 1, 0], "bottom": [0, 1, 2, 4]}, "group": "head"}"#

    /// An eye may run over hair (owner, 2026-12-21): a hair piece under the left eye, and the body under the rest of it.
    func testAnEyeMayRunOverHair() {
        let look = AvatarLook.read(recipeJSON: withHeadPiece(#"{"x": 11, "y": 3, "rows": ["ee", "ee", "ee"], "outline": "none", "hair": true, "group": "head"}"#))
        XCTAssertFalse(look.isStandIn, "an eye over hair is allowed")
    }

    /// Still refused: an eye over two body colours, and an eye over the outline of a hair piece.
    func testAnEyeOverTwoBodyColoursOrHairOutlineIsStillRefused() {
        let twoColours = AvatarLook.read(recipeJSON: withHeadPiece(#"{"x": 13, "y": 4, "rows": ["c", "c", "c"], "outline": "none"}"#))
        XCTAssertTrue(twoColours.isStandIn, "an eye over two body colours")
        let hairOutline = AvatarLook.read(recipeJSON: withHeadPiece(#"{"x": 11, "y": 3, "rows": ["ee", "ee", "ee"], "hair": true, "group": "head"}"#))
        XCTAssertTrue(hairOutline.isStandIn, "an eye over the outline of hair")
    }
}
