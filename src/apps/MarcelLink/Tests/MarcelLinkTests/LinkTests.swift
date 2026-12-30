import Foundation
import LentFolders
import MCP
import XCTest

@testable import MarcelLink

/// The link of docs/contract.md, between a device and a server that the test plays: what the device answers, what it
/// does when the link closes, and that it comes back.
final class LinkTests: XCTestCase {
    private var marcel: FakeMarcel!
    private var address: URL!
    private var top: URL!
    private var folders: Folders!
    private var keeping: Task<Void, Never>?
    private var states: States!

    override func setUp() async throws {
        marcel = try FakeMarcel()
        address = try await marcel.start()
        top = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("marcel-link-\(UUID().uuidString)")
        let lent = top.appendingPathComponent("Garden plans")
        try FileManager.default.createDirectory(at: lent.appendingPathComponent("drawings"), withIntermediateDirectories: true)
        try "Stones: 1,240 euros\nSand: 90 euros\n".write(to: lent.appendingPathComponent("quote.txt"),
                                                         atomically: true, encoding: .utf8)
        try "TOKEN=hunter2\n".write(to: lent.appendingPathComponent(".env"), atomically: true, encoding: .utf8)
        folders = Folders([LentFolder(id: "fld_garden", name: "Garden plans", url: lent)])
        states = States()
    }

    override func tearDown() async throws {
        keeping?.cancel()
        await keeping?.value
        marcel.stop()
        try? FileManager.default.removeItem(at: top)
    }

    /// A Mac that keeps the link open, with the folders of the test.
    @discardableResult
    private func mac(token: String? = "the-app-token", waits: Waits = Waits()) -> DeviceLink {
        let folders = folders!, states = states!
        let reader = FolderReader(folders: { folders.now })
        let link = DeviceLink(server: address, token: { token }, makeServer: { await DeviceTools.mac(reader) },
                              pause: { waits.pause($0) }, changed: { states.add($0) })
        keeping = Task { await link.keepOpen() }
        return link
    }

    /// The start the contract gives: `initialize`, then `tools/list`.
    @discardableResult
    private func begin(_ link: FakeMarcel.Link) async -> [String] {
        link.say(#"{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"marcel-server","version":"1"}}}"#)
        _ = await link.answer(to: 1)
        link.say(#"{"jsonrpc":"2.0","method":"notifications/initialized"}"#)
        link.say(#"{"jsonrpc":"2.0","id":2,"method":"tools/list"}"#)
        let listed = await link.answer(to: 2)
        let tools = (listed["result"] as? [String: Any])?["tools"] as? [[String: Any]] ?? []
        return tools.compactMap { $0["name"] as? String }
    }

    private func call(_ link: FakeMarcel.Link, _ id: Int, _ tool: String, _ arguments: String = "{}") {
        link.say(#"{"jsonrpc":"2.0","id":\#(id),"method":"tools/call","params":{"name":"\#(tool)","arguments":\#(arguments)}}"#)
    }

    private func result(_ message: [String: Any]) -> [String: Any] { message["result"] as? [String: Any] ?? [:] }

    private func structured(_ message: [String: Any]) -> [String: Any] {
        result(message)["structuredContent"] as? [String: Any] ?? [:]
    }

    // MARK: As an app holds it

    func testAnAppOpensTheLinkSeesItOnAndClosesIt() async {
        let folders = folders!
        let keeper = await LinkKeeper()
        await keeper.open(server: address, token: { "the-app-token" }, lending: .folders(FolderReader(folders: { folders.now })))
        let link = await marcel.link()
        let tools = await begin(link)
        XCTAssertEqual(tools.count, 4)
        for _ in 0..<1000 where await keeper.state != .on { try? await Task.sleep(for: .milliseconds(10)) }
        let on = await keeper.state
        XCTAssertEqual(on, .on)

        await keeper.lendingChanged()
        let said = await link.hear()
        XCTAssertTrue(said.contains("list_changed"), said)

        let closing = Date()
        await keeper.close()
        let off = await keeper.state
        XCTAssertEqual(off, .off)
        for _ in 0..<1000 where !link.isClosed { try? await Task.sleep(for: .milliseconds(10)) }
        XCTAssertTrue(link.isClosed)
        // At once: an app that goes to the background has only a moment before it is stopped.
        XCTAssertLessThan(Date().timeIntervalSince(closing), 1, "the server hears at once that the device is off")
    }

    func testAnAppIsToldWhenTheServerNoLongerKnowsTheDevice() async {
        let folders = folders!
        let keeper = await LinkKeeper()
        await keeper.open(server: address, token: { "the-app-token" }, lending: .folders(FolderReader(folders: { folders.now })))
        let link = await marcel.link()
        await begin(link)
        for _ in 0..<1000 where await keeper.state != .on { try? await Task.sleep(for: .milliseconds(10)) }
        let on = await keeper.state
        XCTAssertEqual(on, .on)

        link.close(4401)

        for _ in 0..<1000 where await keeper.state != .signedOut { try? await Task.sleep(for: .milliseconds(10)) }
        let out = await keeper.state
        XCTAssertEqual(out, .signedOut)
        await keeper.close()
    }

    // MARK: The start

    func testTheLinkIsAWebSocketAtDevicesLinkWithTheDevicesSignIn() async {
        mac()
        // After the first words: the WebSocket is asked for only once the connection stands.
        await begin(await marcel.link())
        XCTAssertEqual(marcel.authorizations, ["Bearer the-app-token"])
        XCTAssertEqual(LinkRules.address(for: URL(string: "https://marcel.example.org")!)?.absoluteString,
                       "wss://marcel.example.org/devices/link")
        XCTAssertEqual(LinkRules.address(for: URL(string: "http://127.0.0.1:7521")!)?.absoluteString,
                       "ws://127.0.0.1:7521/devices/link")
        XCTAssertNil(LinkRules.address(for: URL(string: "ftp://example.org")!))
    }

    func testAMacOffersTheFourToolsOfTheContractAndNoOther() async {
        mac()
        let tools = await begin(await marcel.link())
        XCTAssertEqual(tools.sorted(), ["list_files", "list_folders", "read_file", "search_files"])
        await until("the link is on") { self.states.all.last == .on }
    }

    func testAMacThatLendsNothingOffersNoToolUntilAFolderIsLent() async {
        let garden = folders.now
        folders.lend([])
        let device = mac()
        let link = await marcel.link()
        let before = await begin(link)
        XCTAssertEqual(before, [], "nothing is lent: Devices says nothing of this Mac")
        await until("the link is on") { self.states.all.last == .on }

        // What nobody lent is not given either, whatever the server asks.
        call(link, 30, "list_files", #"{"folder":"fld_garden"}"#)
        let notLent = result(await link.answer(to: 30))
        XCTAssertEqual(notLent["isError"] as? Bool, true)

        folders.lend(garden)
        await device.toolsChanged()
        let said = await link.hear()
        XCTAssertTrue(said.contains("list_changed"), said)
        link.say(#"{"jsonrpc":"2.0","id":31,"method":"tools/list"}"#)
        let listed = (result(await link.answer(to: 31))["tools"] as? [[String: Any]] ?? []).compactMap { $0["name"] as? String }
        XCTAssertEqual(listed.sorted(), ["list_files", "list_folders", "read_file", "search_files"])

        folders.lend([])
        await device.toolsChanged()
        _ = await link.hear()
        link.say(#"{"jsonrpc":"2.0","id":32,"method":"tools/list"}"#)
        let after = result(await link.answer(to: 32))
        XCTAssertEqual((after["tools"] as? [[String: Any]])?.count, 0)
    }

    func testAnIPhoneOffersItsPlaceOnlyWhileTheMemberHasTurnedItOn() async {
        let on = Switch(false)
        let states = states!
        let device = DeviceLink(server: address, token: { "t" }, makeServer: {
            await DeviceTools.iphone(isOn: { on.isOn }) {
                guard on.isOn else { throw PlaceRefused("This phone does not say where it is.") }
                return Place(latitude: 50.85, longitude: 4.35, accuracy: 20, at: Date())
            }
        }, pause: { _ in }, changed: { states.add($0) })
        keeping = Task { await device.keepOpen() }
        let link = await marcel.link()
        let before = await begin(link)
        XCTAssertEqual(before, [])
        await until("the link is on") { self.states.all.last == .on }

        // Asked anyway: why not, in one sentence.
        call(link, 40, "where_am_i")
        let refused = result(await link.answer(to: 40))
        XCTAssertEqual(refused["isError"] as? Bool, true)
        XCTAssertNil(refused["structuredContent"])

        on.isOn = true
        await device.toolsChanged()
        let said = await link.hear()
        XCTAssertTrue(said.contains("list_changed"), said)
        link.say(#"{"jsonrpc":"2.0","id":41,"method":"tools/list"}"#)
        let listed = (result(await link.answer(to: 41))["tools"] as? [[String: Any]] ?? []).compactMap { $0["name"] as? String }
        XCTAssertEqual(listed, ["where_am_i"])
    }

    func testTheVersionOfMCPIsTheOneTheServerAsksFor() async {
        mac()
        let link = await marcel.link()
        link.say(#"{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"s","version":"1"}}}"#)
        let answer = await link.answer(to: 1)
        XCTAssertEqual(result(answer)["protocolVersion"] as? String, "2025-06-18")
    }

    func testTheSystemsWebSocketAnswersAPingByItself() async {
        mac()
        let link = await marcel.link()
        let answered = await link.ping()
        XCTAssertTrue(answered, "the pong came back, and nothing in the app had to send it")
    }

    // MARK: The answers, in the contract's form

    func testTheFourToolsAnswerInTheFormOfTheContract() async throws {
        mac()
        let link = await marcel.link()
        await begin(link)

        call(link, 10, "list_folders")
        let lent = structured(await link.answer(to: 10))
        XCTAssertEqual(try json(lent), #"{"folders":[{"id":"fld_garden","name":"Garden plans"}]}"#)

        call(link, 11, "list_files", #"{"folder":"fld_garden"}"#)
        let listed = structured(await link.answer(to: 11))
        let entries = try XCTUnwrap(listed["entries"] as? [[String: Any]])
        XCTAssertEqual(entries.map { $0["name"] as? String }, [".env", "drawings", "quote.txt"])
        XCTAssertEqual(entries.map { $0["kind"] as? String }, ["file", "folder", "file"])
        XCTAssertTrue(entries[1]["size"] is NSNull, "a folder's size is null, and it is there")
        XCTAssertEqual(entries[2]["size"] as? Int, 35)
        let changed = try XCTUnwrap(entries[2]["changed_at"] as? String)
        XCTAssertNotNil(changed.range(of: #"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00$"#, options: .regularExpression), changed)
        XCTAssertEqual(listed["more"] as? Bool, false)
        XCTAssertEqual(Set(entries[0].keys), Set(example("list_files", "entries").keys))

        call(link, 12, "read_file", #"{"folder":"fld_garden","path":"quote.txt"}"#)
        let read = structured(await link.answer(to: 12))
        XCTAssertEqual(try json(read), Contract.compact("read_file"))

        call(link, 13, "search_files", #"{"folder":"fld_garden","words":"stones"}"#)
        let found = structured(await link.answer(to: 13))
        XCTAssertEqual(try json(found), Contract.compact("search_files"))
    }

    func testARefusalIsAnErrorWithOnePlainSentence() async {
        mac()
        let link = await marcel.link()
        await begin(link)
        let asked: [(String, String, String)] = [
            ("read_file", #"{"folder":"fld_garden","path":".env"}"#, "That is one of the usual places for keys, so it is not read."),
            ("read_file", #"{"folder":"fld_garden","path":"../outside.txt"}"#, "That path leaves the lent folder."),
            ("read_file", #"{"folder":"fld_other","path":"quote.txt"}"#, "That folder is not lent."),
            ("list_files", #"{"folder":"fld_garden","path":"quote.txt"}"#, "That is not a folder."),
            ("read_file", #"{}"#, "That folder is not lent."),
        ]
        for (number, (tool, arguments, sentence)) in asked.enumerated() {
            call(link, 20 + number, tool, arguments)
            let answer = result(await link.answer(to: 20 + number))
            XCTAssertEqual(answer["isError"] as? Bool, true, tool)
            XCTAssertNil(answer["structuredContent"], "a refusal gives nothing of the file")
            let said = (answer["content"] as? [[String: Any]])?.compactMap { $0["text"] as? String } ?? []
            XCTAssertEqual(said, [sentence])
        }
    }

    /// Whatever the server sends, the app stays up: a number too large for a whole number once ended it.
    func testANumberThatFitsNoWholeNumberIsAnsweredAndNeverStopsTheApp() async {
        mac()
        let link = await marcel.link()
        await begin(link)
        let odd = [#""from_line":1e300"#, #""lines":1e300"#, #""from_line":-1e300,"lines":-1e300"#,
                   #""from_line":99999999999999999999999999"#, #""from_line":9223372036854775808"#,
                   #""lines":2.7"#, #""from_line":"three""#, #""from_line":null"#]
        for (number, part) in odd.enumerated() {
            call(link, 80 + number, "read_file", #"{"folder":"fld_garden","path":"quote.txt",\#(part)}"#)
            let answer = await link.answer(to: 80 + number)
            XCTAssertNotNil(answer["result"], part)
        }
        call(link, 99, "read_file", #"{"folder":"fld_garden","path":"quote.txt","lines":2.7}"#)
        let nearest = structured(await link.answer(to: 99))
        XCTAssertEqual(nearest["lines"] as? Int, 2, "2.7 asks for the nearest whole number, 3; the file has two lines")
        call(link, 100, "list_folders")
        let after = structured(await link.answer(to: 100))
        XCTAssertNotNil(after["folders"], "the link still answers")
    }

    /// The same for what is no MCP at all, and for values of the wrong kind.
    func testWhatIsNotWhatItShouldBeNeverStopsTheAppAndTheLinkGoesOnAnswering() async {
        mac()
        let link = await marcel.link()
        await begin(link)
        let deep = String(repeating: "[", count: 100_000) + String(repeating: "]", count: 100_000)
        let odd = [
            "not json at all", "[]", "{}", "null", "\u{0}\u{1}", #"{"jsonrpc":"2.0"}"#,
            #"{"jsonrpc":"2.0","id":200,"method":"tools/call"}"#,
            #"{"jsonrpc":"2.0","id":201,"method":"tools/call","params":{"name":"read_file","arguments":"text"}}"#,
            #"{"jsonrpc":"2.0","id":202,"method":"tools/call","params":{"name":"read_file","arguments":{"folder":5,"path":["a"]}}}"#,
            #"{"jsonrpc":"2.0","id":203,"method":"tools/call","params":{"name":"make_coffee","arguments":{}}}"#,
            #"{"jsonrpc":"2.0","id":204,"method":"tools/call","params":{"name":"read_file","arguments":{"folder":"fld_garden","path":"quote.txt","deep":\#(deep)}}}"#,
            #"{"jsonrpc":"2.0","id":205,"method":"no/such/method"}"#,
            #"{"jsonrpc":"2.0","id":"a string for an id","method":"tools/list"}"#,
            #"{"jsonrpc":"2.0","method":"notifications/cancelled","params":{"requestId":123456}}"#,
        ]
        for message in odd { link.say(message) }
        call(link, 210, "read_file", #"{"folder":"fld_garden","path":"quote.txt","lines":1}"#)
        let after = structured(await link.answer(to: 210))
        XCTAssertEqual(after["text"] as? String, "Stones: 1,240 euros\n", "the link still answers")
    }

    func testANumberFromTheServerBecomesTheNearestWholeNumberThatFits() {
        XCTAssertEqual(DeviceTools.whole(.int(7)), 7)
        XCTAssertEqual(DeviceTools.whole(.double(2.7)), 3)
        XCTAssertEqual(DeviceTools.whole(.double(-2.2)), -2)
        XCTAssertEqual(DeviceTools.whole(.double(1e300)), Int.max)
        XCTAssertEqual(DeviceTools.whole(.double(-1e300)), Int.min)
        XCTAssertEqual(DeviceTools.whole(.double(.infinity)), Int.max)
        XCTAssertEqual(DeviceTools.whole(.double(-.infinity)), Int.min)
        XCTAssertEqual(DeviceTools.whole(.double(9_223_372_036_854_775_808)), Int.max)
        XCTAssertNil(DeviceTools.whole(.double(.nan)))
        XCTAssertNil(DeviceTools.whole(.string("three")))
        XCTAssertNil(DeviceTools.whole(nil))
    }

    /// The contract: the device keeps every result under 1 MB. Measured where it counts, on the link: letters that
    /// JSON writes with more bytes than the file holds (a quote, a backslash, an escape sign) must not push it over.
    func testAnAnswerStaysUnderOneMegabyteOnTheLinkWhateverTheFileHolds() async throws {
        let lent = top.appendingPathComponent("Garden plans")
        // Each letter here is one byte in the file and two to six in JSON.
        let nasty = String(repeating: "\"\\/\u{1B}\u{01}\t", count: 1500)
        let big = (1...1900).map { "needle \($0) " + nasty + "\n" }.joined()
        try big.write(to: lent.appendingPathComponent("log.txt"), atomically: true, encoding: .utf8)
        try FileManager.default.createDirectory(at: lent.appendingPathComponent("many"), withIntermediateDirectories: true)
        for number in 1...500 {
            let name = String(format: "%03d", number) + String(repeating: "\u{1B}\"", count: 120)
            FileManager.default.createFile(atPath: lent.appendingPathComponent("many/" + name).path, contents: Data())
        }
        mac()
        let link = await marcel.link()
        await begin(link)
        // Five hundred of the longest names fit; the file and what is found in it do not.
        let asks = [("read_file", #"{"folder":"fld_garden","path":"log.txt"}"#, "text", true),
                    ("search_files", #"{"folder":"fld_garden","words":"needle"}"#, "found", true),
                    ("list_files", #"{"folder":"fld_garden","path":"many"}"#, "entries", false)]
        for (number, (tool, arguments, holds, more)) in asks.enumerated() {
            call(link, 110 + number, tool, arguments)
            let text = await link.text(answering: 110 + number)
            XCTAssertLessThan(text.utf8.count, 1_000_000, "\(tool): \(text.utf8.count) bytes on the link")
            let message = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(text.utf8)) as? [String: Any])
            let given = structured(message)
            XCTAssertNotNil(given[holds], tool)
            XCTAssertEqual(given["more"] as? Bool, more, "\(tool) says whether there is more than it gave")
        }
        // What was given is whole: a line is not cut in the middle of a letter's bytes, and the next part follows on.
        call(link, 120, "read_file", #"{"folder":"fld_garden","path":"log.txt"}"#)
        let first = structured(await link.answer(to: 120))
        let lines = try XCTUnwrap(first["lines"] as? Int)
        XCTAssertGreaterThan(lines, 10)
        call(link, 121, "read_file", #"{"folder":"fld_garden","path":"log.txt","from_line":\#(lines + 1),"lines":1}"#)
        let next = structured(await link.answer(to: 121))
        XCTAssertTrue((next["text"] as? String ?? "").hasPrefix("needle \(lines + 1) "))
    }

    func testWhenTheLentFoldersChangeTheDeviceSaysSo() async {
        let device = mac()
        let link = await marcel.link()
        await begin(link)
        await until("the link is on") { self.states.all.last == .on }
        _ = await link.heard(within: 0.1)

        await device.toolsChanged()

        let said = await link.hear()
        XCTAssertTrue(said.contains(#""method":"notifications\/tools\/list_changed""#)
            || said.contains(#""method":"notifications/tools/list_changed""#), said)
    }

    // MARK: Calls that take long

    func testACallThatWasCancelledStopsAndSendsNoResult() async {
        folders.slow = 1.5
        mac()
        let link = await marcel.link()
        await begin(link)

        call(link, 30, "search_files", #"{"folder":"fld_garden","words":"stones"}"#)
        try? await Task.sleep(for: .milliseconds(300))
        link.say(#"{"jsonrpc":"2.0","method":"notifications/cancelled","params":{"requestId":30,"reason":"took too long"}}"#)
        let after = await link.heard(within: 2.5)

        XCTAssertFalse(after.contains { $0.contains(#""id":30"#) }, "no result for a call that was stopped: \(after)")
        // And the link is as good as before.
        folders.slow = 0
        call(link, 31, "list_folders")
        let next = await link.answer(to: 31)
        XCTAssertNotNil(next["result"])
    }

    func testFourCallsAreAnsweredAtTheSameTime() async {
        folders.slow = 0.6
        mac()
        let link = await marcel.link()
        await begin(link)
        let started = Date()

        for id in 40..<44 { call(link, id, "list_files", #"{"folder":"fld_garden"}"#) }
        var answered: Set<Int> = []
        while answered.count < 4 {
            let text = await link.hear()
            if let message = try? JSONSerialization.jsonObject(with: Data(text.utf8)) as? [String: Any],
               let id = message["id"] as? Int, message["result"] != nil { answered.insert(id) }
        }

        XCTAssertEqual(answered, [40, 41, 42, 43])
        XCTAssertLessThan(Date().timeIntervalSince(started), 1.8, "one after the other would take 2.4 seconds")
        XCTAssertEqual(folders.mostAtOnce, 4)
    }

    // MARK: A link that ends

    func testALinkThatClosesInTheMiddleOfACallLeavesNothingHangingAndTheNextLinkWorks() async {
        folders.slow = 1.0
        mac()
        let first = await marcel.link(1)
        await begin(first)
        await until("the link is on") { self.states.all.last == .on }
        call(first, 50, "search_files", #"{"folder":"fld_garden","words":"stones"}"#)
        try? await Task.sleep(for: .milliseconds(200))

        first.drop()

        // It opens again by itself, and answers as before.
        let second = await marcel.link(2)
        folders.slow = 0
        let tools = await begin(second)
        XCTAssertEqual(tools.count, 4)
        call(second, 51, "read_file", #"{"folder":"fld_garden","path":"quote.txt"}"#)
        let answer = await second.answer(to: 51)
        XCTAssertEqual(structured(answer)["lines"] as? Int, 2)
        // The call of the first link is not answered on the second, and its work is over.
        let stray = await second.heard(within: 1.5)
        XCTAssertFalse(stray.contains { $0.contains(#""id":50"#) }, "\(stray)")
        await until("no call is still at work") { self.folders.atWork == 0 }
        XCTAssertEqual(states.all.filter { $0 == .on }.count, 2)
        XCTAssertTrue(states.all.contains(.off))
    }

    func testSignedOutByTheServerItStopsForGoodAndTheAppIsTold() async {
        for (code, expected) in [(4401, DeviceLink.State.signedOut), (4409, .takenOver)] {
            let marcel = try! FakeMarcel()
            let address = try! await marcel.start()
            let states = States()
            let link = DeviceLink(server: address, token: { "t" },
                                  makeServer: { await DeviceTools.iphone { throw PlaceRefused("no") } },
                                  pause: { _ in }, changed: { states.add($0) })
            let keeping = Task { await link.keepOpen() }
            let opened = await marcel.link()
            await begin(opened)

            opened.close(code)
            await keeping.value

            let state = await link.state
            XCTAssertEqual(state, expected, "\(code)")
            XCTAssertEqual(states.all.last, expected)
            try? await Task.sleep(for: .milliseconds(300))
            XCTAssertEqual(marcel.linksOpened, 1, "it is not opened again after \(code)")
            marcel.stop()
        }
    }

    func testAServerThatDoesNotKnowTheSignInIsNotAskedAgain() async {
        let refusing = try! Refusing(status: 401)
        let address = await refusing.start()
        let link = DeviceLink(server: address, token: { "an-old-token" },
                              makeServer: { await DeviceTools.iphone { throw PlaceRefused("no") } }, pause: { _ in })
        await link.keepOpen()
        let state = await link.state
        XCTAssertEqual(state, .signedOut)
        XCTAssertEqual(refusing.asked, 1)
        refusing.stop()
    }

    /// Only the server says that a device is signed out. A sign-in that cannot be read just now (a file or a
    /// Keychain that does not answer) opens no link and is tried again: the app must not forget its sign-in for it.
    func testASignInThatCannotBeReadOpensNoLinkAndIsTriedAgainNeverTakenForSignedOut() async {
        let waits = Waits(stopAfter: 4)
        let link = mac(token: nil, waits: waits)
        await until("it waited four times") { waits.all.count == 4 }
        let state = await link.state
        XCTAssertEqual(state, .off)
        XCTAssertFalse(states.all.contains(.signedOut))
        XCTAssertEqual(marcel.linksOpened, 0)
        XCTAssertEqual(waits.all, [2, 4, 8, 16])
        waits.release()
    }

    func testOnceTheSignInCanBeReadAgainTheLinkOpens() async {
        let token = Switch(false)
        let folders = folders!, states = states!
        let reader = FolderReader(folders: { folders.now })
        let link = DeviceLink(server: address, token: { token.isOn ? "the-app-token" : nil },
                              makeServer: { await DeviceTools.mac(reader) },
                              pause: { _ in try? await Task.sleep(for: .milliseconds(20)) }, changed: { states.add($0) })
        keeping = Task { await link.keepOpen() }
        try? await Task.sleep(for: .milliseconds(100))
        XCTAssertEqual(marcel.linksOpened, 0)

        token.isOn = true

        let opened = await marcel.link()
        await begin(opened)
        await until("the link is on") { self.states.all.last == .on }
    }

    func testAfterAnyOtherEndItOpensAgainAfterOneTwoFourAndAtMostThirtySeconds() async {
        // A server that refuses in another way than "signed out": every try fails before the link is open.
        let refusing = try! Refusing(status: 503)
        let address = await refusing.start()
        let waits = Waits(stopAfter: 8)
        let link = DeviceLink(server: address, token: { "t" },
                              makeServer: { await DeviceTools.iphone { throw PlaceRefused("no") } },
                              pause: { waits.pause($0) })
        let keeping = Task { await link.keepOpen() }
        await until("eight waits") { waits.all.count >= 8 }
        keeping.cancel()
        waits.release()
        await keeping.value
        XCTAssertEqual(Array(waits.all.prefix(8)), [2, 4, 8, 16, 30, 30, 30, 30].map(Double.init))
        refusing.stop()
        XCTAssertEqual((0...7).map { LinkRules.wait(afterFailures: $0) },
                       [1, 2, 4, 8, 16, 30, 30, 30].map { Duration.seconds($0) })
    }

    func testAfterALinkThatWasOpenTheWaitStartsAtOneSecondAgain() async {
        let waits = Waits()
        mac(waits: waits)
        for number in 1...3 {
            let link = await marcel.link(number)
            await begin(link)
            await until("the link is on") { self.states.all.filter { $0 == .on }.count == number }
            link.close(1011)
        }
        _ = await marcel.link(4)
        XCTAssertEqual(waits.all, [1, 1, 1], "each of these links was open: the next one comes after a second")
    }

    func testWhatTheDeviceDoesAfterEachEnd() {
        XCTAssertEqual(LinkRules.after(LinkEnded(status: 401)), .signedOut)
        XCTAssertEqual(LinkRules.after(LinkEnded(closeCode: 4401)), .signedOut)
        XCTAssertEqual(LinkRules.after(LinkEnded(closeCode: 4409)), .takenOver)
        for code in [1000, 1001, 1002, 1006, 1009, 1011] {
            XCTAssertEqual(LinkRules.after(LinkEnded(closeCode: code)), .openAgain, "\(code)")
        }
        XCTAssertEqual(LinkRules.after(LinkEnded()), .openAgain)
        XCTAssertEqual(LinkRules.after(LinkEnded(status: 503)), .openAgain)
    }

    // MARK: An iPhone

    func testAnIPhoneOffersItsPlaceInTheFormOfTheContract() async throws {
        let at = Date(timeIntervalSince1970: 1_799_051_400)
        let states = states!
        let link = DeviceLink(server: address, token: { "t" }, makeServer: {
            await DeviceTools.iphone { Place(latitude: 50.85, longitude: 4.35, accuracy: 20, at: at) }
        }, pause: { _ in }, changed: { states.add($0) })
        keeping = Task { await link.keepOpen() }
        let opened = await marcel.link()
        let tools = await begin(opened)
        XCTAssertEqual(tools, ["where_am_i"])

        call(opened, 60, "where_am_i")
        let place = structured(await opened.answer(to: 60))
        XCTAssertEqual(Set(place.keys), Set(Contract.object("where_am_i").keys))
        XCTAssertEqual(place["latitude"] as? Double, 50.85)
        XCTAssertEqual(place["accuracy_m"] as? Double, 20)
        XCTAssertEqual(place["at"] as? String, "2027-01-04T08:30:00+00:00")
    }

    func testAnIPhoneThatMayNotSayWhereItIsSaysWhyInOneSentence() async {
        let link = DeviceLink(server: address, token: { "t" }, makeServer: {
            await DeviceTools.iphone { throw PlaceRefused("The member has not allowed Marcel to see where this phone is.") }
        }, pause: { _ in })
        keeping = Task { await link.keepOpen() }
        let opened = await marcel.link()
        await begin(opened)
        call(opened, 61, "where_am_i")
        let answer = result(await opened.answer(to: 61))
        XCTAssertEqual(answer["isError"] as? Bool, true)
        let said = (answer["content"] as? [[String: Any]])?.compactMap { $0["text"] as? String } ?? []
        XCTAssertEqual(said, ["The member has not allowed Marcel to see where this phone is."])
    }

    // MARK: Helpers

    private func until(_ what: String, _ condition: @escaping () -> Bool) async {
        for _ in 0..<1000 where !condition() { try? await Task.sleep(for: .milliseconds(10)) }
        XCTAssertTrue(condition(), what)
    }

    private func json(_ object: [String: Any]) throws -> String {
        String(decoding: try JSONSerialization.data(withJSONObject: object, options: [.sortedKeys]), as: UTF8.self)
    }

    private func example(_ name: String, _ list: String) -> [String: Any] {
        (Contract.object(name)[list] as? [[String: Any]])?.first ?? [:]
    }
}

/// The example messages of `src/contract/`.
enum Contract {
    static let folder = URL(fileURLWithPath: #filePath)
        .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("contract")

    static func object(_ name: String) -> [String: Any] {
        let data = try! Data(contentsOf: folder.appendingPathComponent(name + ".json"))
        return try! JSONSerialization.jsonObject(with: data) as! [String: Any]
    }

    /// The example on one line with its keys in order, to compare with what a device said.
    static func compact(_ name: String) -> String {
        String(decoding: try! JSONSerialization.data(withJSONObject: object(name), options: [.sortedKeys]), as: UTF8.self)
    }
}

/// The lent folders of a test: they can be slow to say, to make a call take long, and count how many ask at once.
final class Folders: @unchecked Sendable {
    private let lock = NSLock()
    private var folders: [LentFolder]
    private var busy = 0
    private var most = 0
    private var seconds = 0.0

    init(_ folders: [LentFolder]) { self.folders = folders }

    var slow: Double {
        get { lock.withLock { seconds } }
        set { lock.withLock { seconds = newValue } }
    }
    /// Lends other folders from now on.
    func lend(_ new: [LentFolder]) { lock.withLock { folders = new } }

    var mostAtOnce: Int { lock.withLock { most } }
    var atWork: Int { lock.withLock { busy } }

    var now: [LentFolder] {
        let wait = lock.withLock { () -> Double in
            busy += 1
            most = max(most, busy)
            return seconds
        }
        if wait > 0 { Thread.sleep(forTimeInterval: wait) }
        return lock.withLock {
            busy -= 1
            return folders
        }
    }
}

final class Switch: @unchecked Sendable {
    private let lock = NSLock()
    private var on: Bool

    init(_ on: Bool) { self.on = on }

    var isOn: Bool {
        get { lock.withLock { on } }
        set { lock.withLock { on = newValue } }
    }
}

final class States: @unchecked Sendable {
    private let lock = NSLock()
    private var seen: [DeviceLink.State] = []

    func add(_ state: DeviceLink.State) { lock.withLock { seen.append(state) } }
    var all: [DeviceLink.State] { lock.withLock { seen } }
}

/// The waits before a link is opened again: noted, and over at once. After `stopAfter` of them the next one holds
/// until it is released, so a test can look at them.
final class Waits: @unchecked Sendable {
    private let lock = NSLock()
    private var waited: [Double] = []
    private let stopAfter: Int?
    private var released = false

    init(stopAfter: Int? = nil) { self.stopAfter = stopAfter }

    var all: [Double] { lock.withLock { waited } }
    func release() { lock.withLock { released = true } }

    func pause(_ duration: Duration) {
        let hold = lock.withLock { () -> Bool in
            waited.append(Double(duration.components.seconds))
            return stopAfter.map { waited.count >= $0 } ?? false
        }
        while hold, !lock.withLock({ released }) { Thread.sleep(forTimeInterval: 0.01) }
    }
}
