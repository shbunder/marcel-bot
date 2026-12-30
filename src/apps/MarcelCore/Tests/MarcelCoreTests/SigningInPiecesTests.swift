import Foundation
import XCTest

@testable import MarcelCore

/// The small pieces of signing in: what a device says of itself, the code a new device shows, and the address of the
/// server a new device is given.
final class ThisDeviceTests: XCTestCase {
    func testItIsSentAsTheContractHasIt() throws {
        let sent = try JSONSerialization.jsonObject(
            with: JSONEncoder().encode(ThisDevice(name: "Ann's MacBook", kind: .mac))) as? [String: String]
        XCTAssertEqual(sent, ["name": "Ann's MacBook", "kind": "mac"])
    }

    func testANameIsOneLineOfAtMostAHundredCharacters() {
        XCTAssertEqual(ThisDevice.tidy("  Ann's\niPhone  ", or: "iPhone"), "Ann's iPhone")
        XCTAssertEqual(ThisDevice.tidy(String(repeating: "a", count: 300), or: "iPhone").count, 100)
        XCTAssertEqual(ThisDevice.tidy(" \n ", or: "iPhone"), "iPhone")
    }

    @MainActor func testThisDeviceHasANameAndTheKindOfWhatTheTestsRunOn() {
        XCTAssertFalse(ThisDevice.current.name.isEmpty)
        XCTAssertEqual(ThisDevice.current.kind, ThisDevice.plain.kind)
    }
}

final class UserCodeTests: XCTestCase {
    func testATypedCodeIsTakenHoweverItWasTyped() {
        for typed in ["WDJB-MJHT", "wdjb-mjht", " WDJB MJHT ", "wdjbmjht", "W D J B - M J H T"] {
            XCTAssertEqual(UserCode(typed)?.text, "WDJB-MJHT", typed)
        }
    }

    func testFromAScannedAddressOnlyTheCodeIsTaken() {
        let scanned = Contract.text("device_authorization")
        let link = try? XCTUnwrap((try? JSONSerialization.jsonObject(with: Data(scanned.utf8)) as? [String: Any])?[
            "verification_uri_complete"] as? String)
        XCTAssertEqual(UserCode(link ?? "")?.text, "WDJB-MJHT")
        // Whoever made the picture chose its address: nothing of it but the code is kept.
        XCTAssertEqual(UserCode("https://elsewhere.example/sign-in?user_code=WDJB-MJHT")?.text, "WDJB-MJHT")
        XCTAssertEqual(UserCode("https://elsewhere.example/x?a=1&user_code=wdjbmjht#y")?.text, "WDJB-MJHT")
    }

    func testWhatHoldsNoCodeIsNoCode() {
        for nothing in ["", "WDJB", "WDJB-MJHT-X", "https://marcel.example.org/sign-in",
                        "https://marcel.example.org/pair#WDJBMJHT", "https://wdjbmjht.example/",
                        "https://marcel.example.org/sign-in?user_code=", "ÀÉÎÕÜÀÉÎ"] {
            XCTAssertNil(UserCode(nothing), nothing)
        }
    }
}

final class ServerAddressTests: XCTestCase {
    func testAnAddressIsTakenWithOrWithoutHttpsInFront() throws {
        XCTAssertEqual(try ServerAddress("https://marcel.example.org").url.absoluteString, "https://marcel.example.org")
        XCTAssertEqual(try ServerAddress(" marcel.example.org/ \n").url.absoluteString, "https://marcel.example.org")
        XCTAssertEqual(try ServerAddress("https://example.org/marcel/").url.absoluteString, "https://example.org/marcel")
    }

    func testPlainHttpIsTakenOnlyForAServerOnThisSameComputer() throws {
        for here in ["http://127.0.0.1:7521", "http://localhost:7521", "http://[::1]:7521"] {
            XCTAssertEqual(try ServerAddress(here).url.absoluteString, here)
        }
        for elsewhere in ["http://marcel.example.org", "http://192.168.1.20:7521", "http://127.0.0.1.example.org"] {
            XCTAssertThrowsError(try ServerAddress(elsewhere), elsewhere) {
                XCTAssertEqual($0 as? ServerAddressError, .notSafe)
            }
        }
        XCTAssertEqual(ServerAddressError.notSafe.errorDescription,
                       "An address on another computer must begin with https://.")
    }

    func testWhatIsNoAddressIsRefused() {
        for nothing in ["", "   ", "ftp://example.org", "https://", "https://user:secret@example.org",
                        "https://example.org/?a=1", "https://example.org/#x", "marcel bot"] {
            XCTAssertThrowsError(try ServerAddress(nothing), nothing) {
                XCTAssertEqual($0 as? ServerAddressError, .notAnAddress)
            }
        }
    }
}

/// The Mac's sign-in, kept in a file (a Mac app signed for its own Mac cannot use the iPhone's Keychain).
final class FileTokenStoreTests: XCTestCase {
    private var folder: URL!
    private var store: FileTokenStore!

    override func setUp() {
        folder = FileManager.default.temporaryDirectory.appendingPathComponent("marcel-tests-\(UUID().uuidString)")
        store = FileTokenStore(file: folder.appendingPathComponent("kept/sign-in"))
    }

    override func tearDown() {
        try? FileManager.default.removeItem(at: folder)
    }

    private func rights() throws -> Int {
        let attributes = try FileManager.default.attributesOfItem(atPath: store.file.path)
        return try XCTUnwrap(attributes[.posixPermissions] as? Int)
    }

    func testNothingIsKeptAtFirst() throws {
        XCTAssertNil(try store.token())
        XCTAssertNoThrow(try store.delete())
    }

    func testWhatIsKeptIsGivenBackAndGoneWhenDeleted() throws {
        try store.save("app_secret_token")
        XCTAssertEqual(try store.token(), "app_secret_token")
        XCTAssertEqual(try FileTokenStore(file: store.file).token(), "app_secret_token", "it is there at the next start")
        try store.delete()
        XCTAssertNil(try store.token())
        XCTAssertFalse(FileManager.default.fileExists(atPath: store.file.path))
    }

    func testOnlyThisUserMayReadIt() throws {
        try store.save("app_secret_token")
        XCTAssertEqual(try rights(), 0o600)
        try store.save("another_token")
        XCTAssertEqual(try rights(), 0o600, "also after it was replaced")
        XCTAssertEqual(try store.token(), "another_token")
    }

    func testAFileSomebodyMadeReadableIsMadePrivateAgainWhenTheSignInIsKept() throws {
        try store.save("app_secret_token")
        try FileManager.default.setAttributes([.posixPermissions: 0o644], ofItemAtPath: store.file.path)
        try store.save("another_token")
        XCTAssertEqual(try rights(), 0o600)
    }

    func testItIsLeftOutOfBackups() throws {
        try store.save("app_secret_token")
        XCTAssertEqual(try store.file.resourceValues(forKeys: [.isExcludedFromBackupKey]).isExcludedFromBackup, true)
        try store.save("another_token")
        XCTAssertEqual(try store.file.resourceValues(forKeys: [.isExcludedFromBackupKey]).isExcludedFromBackup, true)
    }

    func testNothingHalfWrittenIsLeftBeside() throws {
        try store.save("app_secret_token")
        try store.save("another_token")
        let beside = try FileManager.default.contentsOfDirectory(atPath: store.file.deletingLastPathComponent().path)
        XCTAssertEqual(beside, ["sign-in"])
    }

    func testAnEmptyFileIsNoSignIn() throws {
        try store.save("app_secret_token")
        try Data().write(to: store.file)
        XCTAssertNil(try store.token())
    }

    func testAFileThatCannotBeReadIsAnErrorAndNotASignOut() throws {
        // A folder where the file should be: there, and not readable as a sign-in.
        try FileManager.default.createDirectory(at: store.file, withIntermediateDirectories: true)
        XCTAssertThrowsError(try store.token())
    }

    /// The sign-in is never in what a log or an error would show of the store.
    func testTheSignInIsNotInWhatTheStoreSaysOfItselfOrInItsErrors() throws {
        try store.save("app_secret_token")
        XCTAssertFalse(String(describing: store).contains("app_secret_token"))
        XCTAssertFalse(String(reflecting: store).contains("app_secret_token"))
        // A place that cannot be written: a file where its folder should be.
        let blocked = folder.appendingPathComponent("blocked")
        try Data().write(to: blocked)
        let other = FileTokenStore(file: blocked.appendingPathComponent("sign-in"))
        XCTAssertThrowsError(try other.save("another_secret_token")) {
            XCTAssertFalse(String(describing: $0).contains("another_secret_token"))
            XCTAssertFalse($0.localizedDescription.contains("another_secret_token"))
        }
    }

    func testItsOwnFolderIsTheAppsOwn() throws {
        let own = try FileTokenStore.inTheAppsOwnFolder()
        XCTAssertEqual(own.file.lastPathComponent, "sign-in")
        XCTAssertTrue(own.file.path.contains("Application Support"))
    }
}
