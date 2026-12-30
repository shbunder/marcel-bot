import LentFolders
import MarcelChat
import MarcelCore
import MarcelLink
import XCTest
@testable import MarcelWindow

/// What this Mac lends: the page shows it, one button takes it back, and a Mac that is signed out lends nothing.
@MainActor
final class LentFoldersModelTests: XCTestCase {
    private var top: URL!
    private var garden: URL!
    private var store: LentFolderStore!

    override func setUpWithError() throws {
        top = FileManager.default.temporaryDirectory.appendingPathComponent("marcel-window-\(UUID().uuidString)")
        garden = top.appendingPathComponent("Garden plans")
        try FileManager.default.createDirectory(at: garden, withIntermediateDirectories: true)
        store = LentFolderStore(memory: NothingKept())
    }

    override func tearDown() {
        try? FileManager.default.removeItem(at: top)
    }

    private static let server = PairedBackend(address: URL(string: "http://127.0.0.1:1")!,
                                              pairedAt: Date(timeIntervalSince1970: 1_800_000_000))

    func testALentFolderShowsAndIsTakenBackWithOneButton() throws {
        let model = LentFoldersModel(store: store)

        model.lend(garden)

        XCTAssertEqual(model.lent.map(\.name), ["Garden plans"])
        XCTAssertEqual(model.lent.map(\.isThere), [true])
        XCTAssertNil(model.problem)
        XCTAssertEqual(store.folders.count, 1)

        model.takeBack(try XCTUnwrap(model.lent.first?.id))

        XCTAssertEqual(model.lent, [])
        XCTAssertEqual(store.folders, [])
    }

    func testAFolderThatIsRefusedSaysWhyAndIsNotLent() throws {
        let keys = top.appendingPathComponent(".ssh")
        try FileManager.default.createDirectory(at: keys, withIntermediateDirectories: true)
        let model = LentFoldersModel(store: store)

        model.lend(keys)

        XCTAssertEqual(model.lent, [])
        XCTAssertEqual(model.problem, LendRefused.holdsSecrets.sentence)
        XCTAssertFalse(model.problem?.contains("never") ?? true, "it promises no more than it does")

        model.lend(garden)
        XCTAssertNil(model.problem, "the next folder that is lent takes the sentence away")
    }

    func testAWholeHomeFolderIsLentOnlyAfterTheMemberSaidYesToIt() throws {
        let made = MadeUpFolders([])
        let model = LentFoldersModel(store: made)

        model.lend(URL(fileURLWithPath: "/Users/sam"))

        XCTAssertEqual(model.lent, [], "not lent before the question is answered")
        let asking = try XCTUnwrap(model.asking)
        XCTAssertEqual(asking.whole, .home)

        model.notAfterAll()
        XCTAssertNil(model.asking)
        XCTAssertEqual(model.lent, [])
        model.lendAll(asking)
        XCTAssertEqual(model.lent, [], "a question that was closed lends nothing later")

        model.lend(URL(fileURLWithPath: "/Volumes/Backup"))
        let again = try XCTUnwrap(model.asking)
        XCTAssertEqual(again.whole, .otherDisk("Backup"))
        model.lendAll(again)
        XCTAssertEqual(model.lent.map(\.name), ["Backup"])
        XCTAssertNil(model.asking)
    }

    func testAFolderAmongOthersIsLentWithoutAQuestion() {
        let model = LentFoldersModel(store: store)
        model.lend(garden)
        XCTAssertNil(model.asking)
        XCTAssertEqual(model.lent.count, 1)
    }

    func testEachLargePlaceHasItsOwnQuestion() {
        let all: [WholePlace] = [.home, .everyHome, .disk, .everyDisk, .otherDisk("Backup")]
        XCTAssertEqual(Set(all.map(LentFoldersContent.asks)).count, all.count)
        XCTAssertTrue(LentFoldersContent.asks(.otherDisk("Backup")).contains("Backup"))
    }

    // MARK: Lending from the form that makes a project

    private func form() -> NewProjectModel {
        let projects = ProjectsModel(client: NoProjects()) { _ in ChatModel(transport: CannedTransport()) }
        return NewProjectModel(projects: projects, mac: "dev_mac1", tone: "plain")
    }

    func testLendingSaysWhatCameOfIt() throws {
        let keys = top.appendingPathComponent(".ssh")
        try FileManager.default.createDirectory(at: keys, withIntermediateDirectories: true)
        let model = LentFoldersModel(store: store)

        guard case .lent(let id) = model.lend(garden) else { return XCTFail("the garden was not lent") }
        XCTAssertEqual(model.lent.map(\.id), [id])
        XCTAssertEqual(model.lend(keys), .refused(LendRefused.holdsSecrets.sentence))
        XCTAssertEqual(model.couldNotChoose(), .refused(LendRefused.notAllowed.sentence))

        let whole = LentFoldersModel(store: MadeUpFolders([]))
        XCTAssertEqual(whole.lend(URL(fileURLWithPath: "/Users/sam")), .asks)
        let asking = try XCTUnwrap(whole.asking)
        guard case .lent = whole.lendAll(asking) else { return XCTFail("a whole home was not lent after the yes") }
    }

    /// "The sidekick reads only the folders you tick": a folder lent on the page "Lent folders" is offered in the
    /// form, and not ticked. Only one chosen from the form itself is.
    func testOnlyAFolderChosenFromTheFormIsTicked() throws {
        let other = top.appendingPathComponent("Taxes")
        try FileManager.default.createDirectory(at: other, withIntermediateDirectories: true)
        let model = LentFoldersModel(store: store)
        // On the page "Lent folders", some time before.
        model.lend(garden)

        let form = form()
        XCTAssertNil(NewProjectPage.take(nil, form: form, lent: model.lent))
        XCTAssertEqual(form.folders.map(\.name), ["Garden plans"])
        XCTAssertEqual(form.chosen, [], "nobody ticked it")

        // From the form: lent, and ticked.
        let outcome = model.lend(other)
        XCTAssertNil(NewProjectPage.take(outcome, form: form, lent: model.lent))
        XCTAssertEqual(form.folders.map(\.name), ["Garden plans", "Taxes"])
        XCTAssertEqual(form.chosen.count, 1)
        XCTAssertEqual(form.folders.first { form.chosen.contains($0.id) }?.name, "Taxes")

        // What the model lends later, elsewhere, is offered and not ticked.
        XCTAssertNil(NewProjectPage.take(nil, form: form, lent: model.lent))
        XCTAssertEqual(form.chosen.count, 1)
    }

    /// A folder that is refused in the form says why there, under its folders.
    func testAFolderRefusedInTheFormSaysWhyInTheForm() throws {
        let keys = top.appendingPathComponent(".ssh")
        try FileManager.default.createDirectory(at: keys, withIntermediateDirectories: true)
        let model = LentFoldersModel(store: store)
        let form = form()

        let said = NewProjectPage.take(model.lend(keys), form: form, lent: model.lent)

        XCTAssertEqual(said, LendRefused.holdsSecrets.sentence)
        XCTAssertEqual(form.folders, [])
        // The next folder that is lent takes the sentence away.
        XCTAssertNil(NewProjectPage.take(model.lend(garden), form: form, lent: model.lent))
    }

    func testAMacThatIsSignedOutTakesEveryFolderBack() {
        let model = LentFoldersModel(store: store, token: { _ in { "the-app-token" } })
        model.signedIn(Self.server)
        model.lend(garden)
        XCTAssertEqual(model.lent.count, 1)

        model.signedIn(nil)

        XCTAssertEqual(model.lent, [])
        XCTAssertEqual(store.folders, [], "whoever signs in next lends their own")
        XCTAssertEqual(model.link.state, .off)
    }

    func testAMacThatIsSignedInOpensItsLinkWithItsOwnSignIn() async {
        let asked = Asked()
        let model = LentFoldersModel(store: store, token: { backend in
            { asked.note(backend.address); return "the-app-token" }
        })

        model.signedIn(Self.server)
        // The same sign-in told again, as when the member changes their Marcel's name: the link stays as it is.
        var renamed = Self.server
        renamed.assistant = Assistant(name: "Juno", tone: "warm", avatar: "axolotl")
        model.signedIn(renamed)

        for _ in 0..<500 where asked.all.isEmpty { try? await Task.sleep(for: .milliseconds(10)) }
        XCTAssertEqual(asked.all.first, Self.server.address)
        model.signedIn(nil)
    }

    func testTheDemoOpensNoLink() {
        let model = LentFoldersModel(store: MadeUpFolders(), pretending: .on)
        model.signedIn(Self.server)
        XCTAssertEqual(model.link.state, .off)
        XCTAssertEqual(model.reach, .on, "the demo says what a Mac in reach says")
    }

    func testWhetherMarcelCanReachThisMacIsSaidOnlyWhileAFolderIsLent() {
        let model = LentFoldersModel(store: store, token: { _ in { nil } })
        XCTAssertNil(model.reach)
        model.lend(garden)
        XCTAssertEqual(model.reach, .off)
    }

    func testAFoldersPlaceIsWrittenFromTheMembersHome() {
        XCTAssertEqual(LentFoldersContent.short("/Users/sam/Documents/Garden plans", home: "/Users/sam"),
                       "~/Documents/Garden plans")
        XCTAssertEqual(LentFoldersContent.short("/Users/sam", home: "/Users/sam"), "~")
        XCTAssertEqual(LentFoldersContent.short("/Users/samantha/Notes", home: "/Users/sam"), "/Users/samantha/Notes")
        XCTAssertEqual(LentFoldersContent.short("/Volumes/Backup/Photos", home: "/Users/sam"), "/Volumes/Backup/Photos")
        XCTAssertEqual(LentFoldersContent.short("/Volumes/Backup", home: ""), "/Volumes/Backup")
        XCTAssertFalse(LentFoldersContent.home.contains("/Library/Containers/"))
    }

    func testEachStateOfTheLinkHasItsOwnSentence() {
        XCTAssertNotEqual(LentFoldersContent.says(.on), LentFoldersContent.says(.off))
        XCTAssertNotEqual(LentFoldersContent.says(.takenOver), LentFoldersContent.says(.off))
        XCTAssertEqual(LentFoldersContent.says(.signedOut), LentFoldersContent.says(.off))
    }
}

private final class NothingKept: LentFolderMemory, @unchecked Sendable {
    private let lock = NSLock()
    private var kept: Data?

    func load() -> Data? { lock.withLock { kept } }
    func save(_ data: Data?) { lock.withLock { kept = data } }
}

private final class Asked: @unchecked Sendable {
    private let lock = NSLock()
    private var addresses: [URL] = []

    func note(_ address: URL) { lock.withLock { addresses.append(address) } }
    var all: [URL] { lock.withLock { addresses } }
}
