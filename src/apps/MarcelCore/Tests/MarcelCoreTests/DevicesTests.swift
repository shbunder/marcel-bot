import Foundation
import XCTest

@testable import MarcelCore

/// The member's devices, and letting a new one in, against the examples of `src/contract/`.
final class BackendDevicesTests: XCTestCase {
    private var server: StubServer!
    private var tokens: MemoryTokens!
    private var devices: BackendDevices!
    private let code = UserCode("WDJB-MJHT")!

    override func setUpWithError() throws {
        (server, tokens) = (StubServer(), MemoryTokens())
        try tokens.save("the-app-token")
        devices = BackendDevices(address: URL(string: "https://marcel.example.org")!, tokens: tokens,
                                 session: server.session)
    }

    func testTheListIsReadAsTheContractHasIt() async throws {
        server.on("GET /devices", .json(200, Contract.text("devices")))

        let listed = try await devices.devices()

        XCTAssertEqual(listed.map(\.id), ["dev_mac1", "dev_phone1"])
        XCTAssertEqual(listed.map(\.name), ["Ann's MacBook", "Ann's iPhone"])
        XCTAssertEqual(listed.map(\.kind), ["mac", "iphone"])
        XCTAssertEqual(listed.map(\.thisOne), [false, true])
        XCTAssertEqual(listed.map(\.on), [false, true])
        XCTAssertEqual(listed[0].offers, ["list_files", "list_folders", "read_file", "search_files"])
        XCTAssertEqual(listed.map(\.lends), [.folders, .place])
        // 2027-01-04T08:10:00+01:00: whole seconds with an offset.
        XCTAssertEqual(listed[0].seenAt, Date(timeIntervalSince1970: 1_799_046_600))
        let request = try XCTUnwrap(server.requests.first)
        XCTAssertEqual(request.headers["Authorization"], "Bearer the-app-token")
        XCTAssertEqual(request.headers["Accept-Language"], "en")
    }

    func testADeviceOfAKindThisVersionDoesNotKnowIsStillListed() async throws {
        server.on("GET /devices", .json(200, #"{"devices": [{"id": "dev_w1", "name": "A watch", "kind": "watch"}]}"#))

        let listed = try await devices.devices()

        XCTAssertEqual(listed, [SignedInDevice(id: "dev_w1", name: "A watch", kind: "watch")])
        XCTAssertNil(listed[0].lends)
    }

    func testADeviceThatOffersOnlyWhatThisVersionDoesNotKnowLendsNothing() {
        XCTAssertNil(SignedInDevice(id: "d", name: "A Mac", kind: "mac", offers: ["make_coffee"]).lends)
        XCTAssertEqual(SignedInDevice(id: "d", name: "A Mac", kind: "mac", offers: ["read_file"]).lends, .folders)
    }

    func testSigningADeviceOutAsksForThatDeviceOnly() async throws {
        server.on("DELETE /devices/dev_mac1", .status(204))

        try await devices.signOut("dev_mac1")

        XCTAssertEqual(server.requests.map { "\($0.method) \($0.path)" }, ["DELETE /devices/dev_mac1"])
    }

    func testTheDeviceThatShowsACodeIsReadAsTheContractHasIt() async throws {
        server.on("GET /sign-in-requests/WDJB-MJHT", .json(200, Contract.text("sign_in_request")))

        let waiting = try await devices.waiting(with: code)

        XCTAssertEqual(waiting.name, "Ann's MacBook")
        XCTAssertEqual(waiting.kind, "mac")
        XCTAssertNotNil(waiting.askedAt)
    }

    func testYesAndNoAreSentAsTheContractHasThem() async throws {
        server.on("POST /sign-in-requests/WDJB-MJHT", .status(204))

        try await devices.answer(code, letIn: true)
        try await devices.answer(code, letIn: false)

        XCTAssertEqual(server.requests.map { $0.json as? [String: Bool] }, [["approve": true], ["approve": false]])
        XCTAssertEqual(server.requests.first?.headers["Content-Type"], "application/json")
    }

    func testTheServersOwnSentenceIsShownAsItIs() async {
        let none = "No device is waiting with that code. Look at the code on the new device again; it works for ten minutes."
        let many = "Too many wrong codes from this device. Try again in ten minutes."
        server.on("GET /sign-in-requests/WDJB-MJHT", .json(404, #"{"detail": "\#(none)"}"#),
                  .json(429, #"{"detail": "\#(many)"}"#))
        for expected in [none, many] {
            do {
                _ = try await devices.waiting(with: code)
                XCTFail("a device was found")
            } catch {
                XCTAssertEqual(error as? DevicesError, .said(expected))
                XCTAssertEqual((error as? DevicesError)?.sentence, expected)
            }
        }
    }

    func testEveryOtherRefusal() async {
        server.on("GET /devices", .status(401), .status(500), .tunnel(502), .offline, .json(404, "{}"),
                  .json(200, "not json"))
        var seen: [DevicesError?] = []
        for _ in 0..<6 {
            do {
                _ = try await devices.devices()
                seen.append(nil)
            } catch {
                seen.append(error as? DevicesError)
            }
        }
        XCTAssertEqual(seen, [.signedOut, .unexpected(500), .outOfReach, .outOfReach, .unexpected(404),
                              .unexpected(200)])
    }

    func testADeviceThatIsNotSignedInAsksNothing() async throws {
        try tokens.delete()
        do {
            _ = try await devices.devices()
            XCTFail("listed")
        } catch {
            XCTAssertEqual(error as? DevicesError, .signedOut)
        }
        XCTAssertEqual(server.requests.count, 0)
    }
}
