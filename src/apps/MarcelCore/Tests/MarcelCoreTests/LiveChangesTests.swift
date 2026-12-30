import Foundation
import XCTest

@testable import MarcelCore

/// How the app listens to marcel-agent's live stream of changes while it is open (MAR-160, ADR-026 point 8).
final class LiveChangesTests: XCTestCase {
    private let server = StubServer()

    private func transport() -> BackendTransport {
        BackendTransport(address: URL(string: "https://marcel.example.org")!, tokens: LiveToken(), session: server.session)
    }

    private func heard(_ stream: AsyncThrowingStream<Int, Error>?) async throws -> [Int] {
        var numbers: [Int] = []
        for try await number in try XCTUnwrap(stream) { numbers.append(number) }
        return numbers
    }

    func testEachChangedNumberIsHeardInOrderAndTheRestOfTheStreamIsNot() async throws {
        server.on("GET /conversation/changes", .stream("""
            event: changed
            data: {"number": 4}

            : keep-alive

            event: changed
            data: {"number": 5}

            """))

        let numbers = try await heard(transport().liveChanges())

        XCTAssertEqual(numbers, [4, 5])
        XCTAssertEqual(server.requests.first?.headers["Authorization"], "Bearer live-token")
    }

    /// A project's number is never taken for the main conversation's, however the events are cut into pieces.
    func testTheMainConversationHearsOnlyItsOwnNumber() async throws {
        let both = "event: project_changed\ndata: {\"project\": \"prj_garden\", \"number\": 40}\n\n"
            + "event: changed\ndata: {\"number\": 3}\n\n"
            + "event: settings_changed\ndata: {\"file\": \"mine\", \"version\": 77}\n\n"
            + "event: project_changed\ndata: {\"project\": \"prj_garden\", \"number\": 41}\n\n"
            + "event: changed\ndata: {\"number\": 4}\n\n"
        server.on("GET /conversation/changes", .stream(both, breaks: true))

        let numbers = try await heard(transport().liveChanges())

        XCTAssertEqual(numbers, [3, 4])
    }

    func testEverythingTheStreamTellsIsHeardInOrderWithItsOpening() async throws {
        let both = "event: project_changed\ndata: {\"project\": \"prj_garden\", \"number\": 40}\n\n"
            + "event: changed\ndata: {\"number\": 3}\n\n"
        server.on("GET /conversation/changes", .stream(both, breaks: true))

        var events: [LiveEvent] = []
        for try await event in try XCTUnwrap(transport().liveEvents()) { events.append(event) }

        XCTAssertEqual(events, [.opened, .projectChanged("prj_garden", 40), .changed(3)])
    }

    func testAStreamThatEndsEndsWhatIsHeard() async throws {
        server.on("GET /conversation/changes", .stream("event: changed\ndata: {\"number\": 1}\n", breaks: true))
        let numbers = try await heard(transport().liveChanges())
        XCTAssertEqual(numbers, [1], "a dropped connection ends the stream; the app connects again")
    }

    func testATokenTakenBackSignsThePhoneOut() async {
        server.on("GET /conversation/changes", .status(401))
        do {
            _ = try await heard(transport().liveChanges())
            XCTFail("a refused token must end it")
        } catch {
            XCTAssertEqual(error as? TransportError, .signedOut)
        }
    }

    func testAnUnreachableServerSaysSo() async {
        server.on("GET /conversation/changes", .offline)
        do {
            _ = try await heard(transport().liveChanges())
            XCTFail("an unreachable server must end it")
        } catch {
            XCTAssertEqual(error as? TransportError, .unreachable)
        }
    }

    func testTheTunnelsErrorPageIsOutOfReach() async {
        for status in [502, 503, 530] {
            server.on("GET /conversation/changes", .tunnel(status))
            do {
                _ = try await heard(transport().liveChanges())
                XCTFail("\(status) was heard")
            } catch {
                XCTAssertEqual(error as? TransportError, .unreachable, "\(status)")
            }
        }
    }

    func testAnotherAnswerIsRefused() async {
        server.on("GET /conversation/changes", .status(404))
        do {
            _ = try await heard(transport().liveChanges())
            XCTFail("an unknown answer must end it")
        } catch {
            XCTAssertEqual(error as? TransportError, .refused(404))
        }
    }

    func testTheCopyPassesTheStreamOn() async throws {
        server.on("GET /conversation/changes", .stream("event: changed\ndata: {\"number\": 3}\n"))
        let folder = FileManager.default.temporaryDirectory.appending(path: UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: folder) }
        let keeping = KeepingTransport(transport(), copy: ConversationCopyFile(folder: folder, paired: PairedBackend(address: URL(string: "https://marcel.example.org")!, pairedAt: Date(timeIntervalSince1970: 1_000))))

        let numbers = try await heard(keeping.liveChanges())

        XCTAssertEqual(numbers, [3])
    }

    func testAStandInHasNoLiveStream() {
        XCTAssertNil(CannedTransport().liveChanges())
    }
}

private struct LiveToken: TokenSource {
    func token() throws -> String? { "live-token" }
}
