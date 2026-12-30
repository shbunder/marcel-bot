import XCTest
@testable import MarcelCore

/// Which Marcel the app is, the real one or the test Marcel, read from its Info.plist.
final class AppEditionTests: XCTestCase {
    func testAnInfoPlistWithoutTheKeysHasTheNamesOfNoApp() {
        XCTAssertEqual(AppEdition(info: nil), .unnamed)
        XCTAssertEqual(AppEdition(info: [:]), .unnamed)
        XCTAssertEqual(AppEdition.unnamed.appGroup, "group.marcel.unnamed")
        XCTAssertEqual(AppEdition.unnamed.keychainService, "marcel.unnamed.app-token")
        XCTAssertEqual(AppEdition.unnamed.urlScheme, "marcel-unnamed")
    }

    func testTheNamesComeFromTheInfoPlist() {
        let sample = AppEdition(info: ["MarcelAppGroup": "group.org.example.sample",
                                       "MarcelKeychainService": "org.example.sample.app-token",
                                       "MarcelURLScheme": "sample"])
        XCTAssertEqual(sample.appGroup, "group.org.example.sample")
        XCTAssertEqual(sample.keychainService, "org.example.sample.app-token")
        XCTAssertEqual(sample.urlScheme, "sample")
        XCTAssertEqual(sample.link("conversation"), URL(string: "sample://conversation"))
    }

    /// An extension carries no Keychain service: it keeps the unnamed one for that and its own for the rest.
    /// An empty or unexpanded value counts as missing.
    func testAMissingOrEmptyKeyFallsBackOnlyForThatName() {
        let edition = AppEdition(info: ["MarcelAppGroup": "group.x", "MarcelURLScheme": "", "MarcelKeychainService": 3])
        XCTAssertEqual(edition.appGroup, "group.x")
        XCTAssertEqual(edition.urlScheme, "marcel-unnamed")
        XCTAssertEqual(edition.keychainService, "marcel.unnamed.app-token")
        XCTAssertEqual(AppEdition(info: ["MarcelURLScheme": "$(MARCEL_URL_SCHEME)"]).urlScheme, "marcel-unnamed")
    }

    func testTheServerToLookForFirstComesFromTheInfoPlistToo() {
        XCTAssertEqual(AppEdition.serverAddress(info: ["MarcelServerAddress": "http://127.0.0.1:7521"]),
                       "http://127.0.0.1:7521")
        XCTAssertEqual(AppEdition.serverAddress(info: ["MarcelServerAddress": "$(MARCEL_SERVER_ADDRESS)"]), "")
        XCTAssertEqual(AppEdition.serverAddress(info: nil), "")
        XCTAssertEqual(AppEdition.serverAddress(), "", "the tests were built with none")
    }

    /// The package's own tests run without the app's Info.plist: they have the names of no app.
    func testTheTestsRunWithTheNamesOfNoApp() {
        XCTAssertEqual(AppEdition.current, .unnamed)
        XCTAssertEqual(KeychainTokenStore.defaultService, AppEdition.unnamed.keychainService)
        XCTAssertEqual(ShareTray.opensApp, URL(string: "marcel-unnamed://share"))
    }
}
