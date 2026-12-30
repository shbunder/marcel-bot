#if os(macOS)
import Foundation
import XCTest

@testable import LentFolders

/// The folders a member lent are kept between two launches, and one that was taken back is gone at once.
final class LentFolderStoreTests: XCTestCase {
    private var top: URL!
    private var garden: URL!
    private var taxes: URL!
    private var memory: InMemory!

    override func setUpWithError() throws {
        let base = URL(fileURLWithPath: try XCTUnwrap(FolderReader.real(NSTemporaryDirectory())))
        top = base.appendingPathComponent("marcel-store-\(UUID().uuidString)")
        garden = top.appendingPathComponent("Garden plans")
        taxes = top.appendingPathComponent("Taxes")
        for folder in [garden!, taxes!] {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        }
        try "Stones: 1,240 euros\n".write(to: garden.appendingPathComponent("quote.txt"), atomically: true, encoding: .utf8)
        try "Paid in March.\n".write(to: taxes.appendingPathComponent("2026.txt"), atomically: true, encoding: .utf8)
        memory = InMemory()
    }

    override func tearDown() {
        try? FileManager.default.removeItem(at: top)
    }

    private func store() -> LentFolderStore { LentFolderStore(memory: memory) }

    private func reader(_ store: LentFolderStore) -> FolderReader { FolderReader(folders: { store.folders }) }

    func testALentFolderIsListedAndCanBeRead() throws {
        let store = store()
        let lent = try store.lend(garden)

        XCTAssertTrue(lent.id.hasPrefix("fld_"))
        XCTAssertEqual(lent.name, "Garden plans")
        XCTAssertEqual(store.lent, [.init(id: lent.id, name: "Garden plans", path: garden.path, isThere: true)])
        XCTAssertEqual(try reader(store).readFile(folder: lent.id, path: "quote.txt").text, "Stones: 1,240 euros\n")
    }

    func testItIsStillLentAfterTheAppOpensAgain() throws {
        let lent = try store().lend(garden)

        let again = store()

        XCTAssertEqual(again.lent.map(\.id), [lent.id])
        XCTAssertEqual(try reader(again).readFile(folder: lent.id, path: "quote.txt").text, "Stones: 1,240 euros\n")
    }

    func testTakenBackIsGoneAtOnceAndStaysGone() throws {
        let store = store()
        let lent = try store.lend(garden)
        let other = try store.lend(taxes)
        let reader = reader(store)

        store.takeBack(lent.id)

        XCTAssertEqual(store.lent.map(\.id), [other.id])
        XCTAssertThrowsError(try reader.readFile(folder: lent.id, path: "quote.txt")) {
            XCTAssertEqual($0 as? Refused, .notLent)
        }
        XCTAssertEqual(try reader.readFile(folder: other.id, path: "2026.txt").text, "Paid in March.\n")
        XCTAssertEqual(self.store().lent.map(\.id), [other.id])
    }

    func testAMacThatIsSignedOutLendsNothingToWhoeverSignsInNext() throws {
        let store = store()
        let lent = try store.lend(garden)
        try store.lend(taxes)
        let told = Counter()
        store.changed = { told.add() }

        store.takeAllBack()

        XCTAssertEqual(store.lent, [])
        XCTAssertNil(memory.load())
        XCTAssertEqual(self.store().lent, [])
        XCTAssertThrowsError(try reader(store).listFiles(folder: lent.id)) { XCTAssertEqual($0 as? Refused, .notLent) }
        XCTAssertEqual(told.count, 1)
        store.takeAllBack()
        XCTAssertEqual(told.count, 1, "nothing changed")
    }

    func testTheSameFolderIsLentOnce() throws {
        let store = store()
        let first = try store.lend(garden)
        // The same folder by another way of writing its place.
        let second = try store.lend(taxes.appendingPathComponent("../Garden plans"))

        XCTAssertEqual(second.id, first.id)
        XCTAssertEqual(store.lent.count, 1)
    }

    func testTwoFoldersEachHaveTheirOwnId() throws {
        let store = store()
        XCTAssertNotEqual(try store.lend(garden).id, try store.lend(taxes).id)
    }

    func testAFolderOfSecretsIsNotLent() throws {
        let keys = top.appendingPathComponent(".SSH")
        try FileManager.default.createDirectory(at: keys, withIntermediateDirectories: true)
        let store = store()

        XCTAssertThrowsError(try store.lend(keys)) { XCTAssertEqual($0 as? LendRefused, .holdsSecrets) }
        XCTAssertEqual(store.lent, [])
        XCTAssertNil(memory.load())
    }

    /// The one case where a click too many shares a lot: the member is asked once before it is lent.
    func testAWholeHomeFolderOrAWholeDiskIsKnownForWhatItIs() {
        XCTAssertEqual(LentFolderStore.whole("/Users/ann"), .home)
        XCTAssertEqual(LentFolderStore.whole("/Users/ann/"), .home)
        XCTAssertEqual(LentFolderStore.whole("/Users"), .everyHome)
        XCTAssertEqual(LentFolderStore.whole("/"), .disk)
        XCTAssertEqual(LentFolderStore.whole("/System/Volumes/Data"), .disk)
        XCTAssertEqual(LentFolderStore.whole("/Volumes"), .everyDisk)
        XCTAssertEqual(LentFolderStore.whole("/Volumes/Backup"), .otherDisk("Backup"))
        XCTAssertNil(LentFolderStore.whole("/Users/ann/Documents"))
        XCTAssertNil(LentFolderStore.whole("/Users/ann/Documents/Garden plans"))
        XCTAssertNil(LentFolderStore.whole("/Volumes/Backup/Photos"))
        XCTAssertNil(LentFolderStore.whole("/Users/Shared/Garden"))
        // A name that begins with an accent is a name: the folder is not taken for a whole home.
        XCTAssertNil(LentFolderStore.whole("/Users/ann/\u{0301}k"))
    }

    func testAsLentItSaysWhatAFolderOnThisMacIs() throws {
        XCTAssertNil(try store().whole(garden))
        XCTAssertEqual(try store().whole(URL(fileURLWithPath: "/Users")), .everyHome)
        XCTAssertEqual(try store().whole(URL(fileURLWithPath: "/")), .disk)
        XCTAssertThrowsError(try store().whole(top.appendingPathComponent("nothing here")))
    }

    func testAFileIsNotLent() throws {
        let store = store()
        XCTAssertThrowsError(try store.lend(garden.appendingPathComponent("quote.txt"))) {
            XCTAssertEqual($0 as? LendRefused, .notAFolder)
        }
        XCTAssertThrowsError(try store.lend(top.appendingPathComponent("nothing here"))) {
            XCTAssertEqual($0 as? LendRefused, .notAFolder)
        }
    }

    func testADeletedFolderIsStillListedAndSaysSoWhileTheOthersWork() throws {
        let store = store()
        let lent = try store.lend(garden)
        let other = try store.lend(taxes)
        try FileManager.default.removeItem(at: garden)

        for store in [store, self.store()] {
            XCTAssertEqual(store.lent.map(\.isThere), [false, true])
            XCTAssertEqual(store.lent.first?.path, garden.path)
            XCTAssertThrowsError(try reader(store).listFiles(folder: lent.id)) {
                XCTAssertEqual($0 as? Refused, .folderGone("Garden plans"))
            }
            XCTAssertEqual(try reader(store).readFile(folder: other.id, path: "2026.txt").text, "Paid in March.\n")
        }
    }

    func testAFolderThatWasMovedIsFoundAgainUnderItsNewName() throws {
        let lent = try store().lend(garden)
        let moved = top.appendingPathComponent("Garden 2027")
        try FileManager.default.moveItem(at: garden, to: moved)

        let again = store()

        XCTAssertEqual(again.lent, [.init(id: lent.id, name: "Garden 2027", path: moved.path, isThere: true)])
        XCTAssertEqual(try reader(again).readFile(folder: lent.id, path: "quote.txt").text, "Stones: 1,240 euros\n")
    }

    func testAFolderThatComesBackIsFoundAgain() throws {
        let store = store()
        let lent = try store.lend(garden)
        let away = top.appendingPathComponent("away")
        try FileManager.default.moveItem(at: garden, to: away)
        try FileManager.default.removeItem(at: away)
        XCTAssertEqual(self.store().lent.map(\.isThere), [false])

        // As a disk that is connected again: a folder at the same place.
        try FileManager.default.createDirectory(at: garden, withIntermediateDirectories: true)
        let again = self.store()
        again.lookAgain()

        XCTAssertEqual(again.lent.map(\.isThere), [true])
        XCTAssertNoThrow(try reader(again).listFiles(folder: lent.id))
    }

    func testWhatItCannotReadOfItsMemoryCountsAsNothingLent() {
        memory.save(Data("not what it wrote".utf8))
        XCTAssertEqual(store().lent, [])
    }

    func testEveryChangeIsTold() throws {
        let store = store()
        let told = Counter()
        store.changed = { told.add() }

        let lent = try store.lend(garden)
        XCTAssertEqual(told.count, 1)
        _ = try store.lend(garden)
        XCTAssertEqual(told.count, 1, "nothing changed")
        store.takeBack(lent.id)
        XCTAssertEqual(told.count, 2)
        store.takeBack(lent.id)
        XCTAssertEqual(told.count, 2, "nothing changed")
    }
}

private final class InMemory: LentFolderMemory, @unchecked Sendable {
    private let lock = NSLock()
    private var kept: Data?

    func load() -> Data? { lock.withLock { kept } }
    func save(_ data: Data?) { lock.withLock { kept = data } }
}

private final class Counter: @unchecked Sendable {
    private let lock = NSLock()
    private var value = 0

    func add() { lock.withLock { value += 1 } }
    var count: Int { lock.withLock { value } }
}
#endif
