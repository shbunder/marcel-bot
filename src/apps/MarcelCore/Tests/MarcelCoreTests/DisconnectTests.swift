import Foundation
import XCTest

@testable import MarcelCore

/// MAR-261: "Disconnect this phone" also tells the home server (`DELETE /devices/<this device>`, docs/contract.md), which then lets the phone's token in no longer and
/// sends nothing more to its push address. The phone disconnects whether or not the server can be told.
final class DisconnectTests: XCTestCase {
    private var server: StubServer!
    private var tokens: MemoryTokens!
    private var backends: MemoryBackends!
    private var pairing: Pairing!

    override func setUp() {
        (server, tokens, backends) = (StubServer(), MemoryTokens(), MemoryBackends())
        pairing = Pairing(service: FakePairingService(token: "the-app-token"), tokens: tokens, backends: backends)
    }

    private func leave(knowing device: String? = "dev_phone1") async throws -> Bool {
        let service = FakePairingService(token: "the-app-token")
        service.device = device
        pairing = Pairing(service: service, tokens: tokens, backends: backends)
        _ = try await pairing.pair("https://marcel.example.org/pair#code")
        let tell = pairing.leave {
            BackendDisconnect(address: $0.address, device: $0.device, session: self.server.session)
        }
        // Forgotten before the server is asked anything.
        XCTAssertNil(pairing.backend)
        XCTAssertEqual(server.requests.count, 0)
        return await tell()
    }

    func testTheServerIsToldWithTheTokenThePhoneHad() async throws {
        server.on("DELETE /devices/dev_phone1", .status(204))

        let told = try await leave()

        XCTAssertTrue(told)
        let sent = try XCTUnwrap(server.requests.first)
        XCTAssertEqual(server.requests.count, 1)
        XCTAssertEqual(sent.host, "marcel.example.org")
        XCTAssertEqual(sent.path, "/devices/dev_phone1")
        XCTAssertEqual(sent.headers["Authorization"], "Bearer the-app-token")
        XCTAssertNil(try tokens.token())
    }

    /// A phone paired before devices had an id: the list says which one it is (`this_one`), and that one is signed out.
    func testADeviceThatWasNeverToldItsIdAsksTheListWhichItIs() async throws {
        server.on("GET /devices", .json(200, Contract.text("devices")))
        server.on("DELETE /devices/dev_phone1", .status(204))

        let told = try await leave(knowing: nil)

        XCTAssertTrue(told)
        XCTAssertEqual(server.requests.map { "\($0.method) \($0.path)" }, ["GET /devices", "DELETE /devices/dev_phone1"])
        XCTAssertEqual(Set(server.requests.map { $0.headers["Authorization"] }), ["Bearer the-app-token"])
    }

    func testNoOtherDeviceOfTheMemberIsEverSignedOutInItsPlace() async throws {
        // A list that does not say which device asks: nothing is signed out, and the member is told the server was not.
        server.on("GET /devices", .json(200, #"{"devices": [{"id": "dev_mac1", "name": "A Mac", "kind": "mac"}]}"#))

        let told = try await leave(knowing: nil)

        XCTAssertFalse(told)
        XCTAssertEqual(server.requests.map(\.method), ["GET"])
    }

    func testAServerOutOfReachIsNotToldButThePhoneIsDisconnectedAnyway() async throws {
        server.on("DELETE /devices/dev_phone1", .offline)

        let told = try await leave()

        XCTAssertFalse(told)
        XCTAssertNil(pairing.backend)
        XCTAssertNil(try tokens.token())
    }

    func testAServerThatNoLongerKnowsThePhoneCountsAsTold() async throws {
        server.on("DELETE /devices/dev_phone1", .status(401))

        let told = try await leave()

        XCTAssertTrue(told)
    }

    func testAServerThatFailsIsNotTold() async throws {
        server.on("DELETE /devices/dev_phone1", .status(500))

        let told = try await leave()

        XCTAssertFalse(told)
    }

    func testAPhoneThatWasNotPairedTellsNobody() async {
        let tell = pairing.leave {
            BackendDisconnect(address: $0.address, device: $0.device, session: self.server.session)
        }

        let told = await tell()

        XCTAssertTrue(told)
        XCTAssertEqual(server.requests.count, 0)
    }

    func testAServerOutOfReachIsWaitedForAShortTimeOnly() {
        let configuration = BackendDisconnect.session().configuration

        XCTAssertEqual(configuration.timeoutIntervalForRequest, 10)
        XCTAssertEqual(configuration.timeoutIntervalForResource, 10)
    }
}
