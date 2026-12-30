import Darwin
import Foundation
import XCTest

@testable import LentFolders

/// A lent folder gives what is in it, and refuses everything else: the Mac is the only guard of the member's files.
final class FolderReaderTests: XCTestCase {
    private var top: URL!
    private var lent: URL!
    private var outside: URL!
    private var folders: Lent!
    private var reader: FolderReader!

    override func setUpWithError() throws {
        // Its real place: the temporary folder is itself behind a link on a Mac.
        let base = URL(fileURLWithPath: try XCTUnwrap(FolderReader.real(NSTemporaryDirectory())))
        top = base.appendingPathComponent("marcel-lent-\(UUID().uuidString)")
        lent = top.appendingPathComponent("Garden plans")
        outside = top.appendingPathComponent("outside")
        try FileManager.default.createDirectory(at: lent, withIntermediateDirectories: true)
        try FileManager.default.createDirectory(at: outside, withIntermediateDirectories: true)
        try write("Stones: 1,240 euros\nSand: 90 euros\n", "quote.txt")
        try write("The terrace faces south.\n", "drawings/notes.txt")
        try "the house key is under the mat\n".write(to: outside.appendingPathComponent("private.txt"),
                                                     atomically: true, encoding: .utf8)
        folders = Lent([LentFolder(id: "fld_garden", name: "Garden plans", url: lent)])
        let folders = folders!
        reader = FolderReader(folders: { folders.now })
    }

    override func tearDown() {
        try? FileManager.default.removeItem(at: top)
    }

    private func write(_ text: String, _ path: String) throws {
        let file = lent.appendingPathComponent(path)
        try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        try text.write(to: file, atomically: true, encoding: .utf8)
    }

    private func link(_ path: String, to target: String) throws {
        let file = lent.appendingPathComponent(path)
        try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        try FileManager.default.createSymbolicLink(atPath: file.path, withDestinationPath: target)
    }

    private func refusal(_ work: () throws -> Any, file: StaticString = #filePath, line: UInt = #line) -> Refused? {
        do {
            let given = try work()
            XCTFail("it was given: \(given)", file: file, line: line)
            return nil
        } catch {
            return error as? Refused
        }
    }

    // MARK: What it gives

    func testAFileIsReadAsTheContractHasIt() throws {
        let read = try reader.readFile(folder: "fld_garden", path: "quote.txt")
        XCTAssertEqual(read, Reading(text: "Stones: 1,240 euros\nSand: 90 euros\n", fromLine: 1, lines: 2, more: false))
    }

    func testLinesAreGivenFromALineOnAndMoreSaysThereAreOthers() throws {
        try write((1...10).map { "line \($0)\n" }.joined(), "ten.txt")
        let read = try reader.readFile(folder: "fld_garden", path: "ten.txt", fromLine: 4, lines: 3)
        XCTAssertEqual(read, Reading(text: "line 4\nline 5\nline 6\n", fromLine: 4, lines: 3, more: true))
        let last = try reader.readFile(folder: "fld_garden", path: "ten.txt", fromLine: 8, lines: 3)
        XCTAssertEqual(last, Reading(text: "line 8\nline 9\nline 10\n", fromLine: 8, lines: 3, more: false))
        let past = try reader.readFile(folder: "fld_garden", path: "ten.txt", fromLine: 50)
        XCTAssertEqual(past, Reading(text: "", fromLine: 50, lines: 0, more: false))
    }

    func testAFileWithoutALastLineEndAndOneFromWindowsReadTheSame() throws {
        try write("one\r\ntwo\r\nthree", "windows.txt")
        XCTAssertEqual(try reader.readFile(folder: "fld_garden", path: "windows.txt").text, "one\ntwo\nthree\n")
    }

    func testAtMostTwoThousandLinesAreGivenWhateverIsAsked() throws {
        try write((1...2500).map { "\($0)\n" }.joined(), "long.txt")
        let read = try reader.readFile(folder: "fld_garden", path: "long.txt", lines: 100_000)
        XCTAssertEqual(read.lines, 2000)
        XCTAssertTrue(read.more)
    }

    func testALineOfMoreThanTenThousandCharactersIsCutAndEndsInThreeDots() throws {
        try write(String(repeating: "a", count: 25_000) + "\nshort\n", "wide.txt")
        let read = try reader.readFile(folder: "fld_garden", path: "wide.txt")
        let lines = read.text.split(separator: "\n")
        XCTAssertEqual(lines[0].count, 10_001)
        XCTAssertTrue(lines[0].hasSuffix("…"))
        XCTAssertEqual(lines[1], "short")
    }

    func testAResultStaysUnderOneMegabyteByGivingFewerLines() throws {
        try write((1...600).map { _ in String(repeating: "b", count: 9_000) + "\n" }.joined(), "heavy.txt")
        let read = try reader.readFile(folder: "fld_garden", path: "heavy.txt")
        XCTAssertLessThan(read.text.utf8.count, 1_000_000)
        XCTAssertLessThan(read.lines, 600)
        XCTAssertTrue(read.more)
        // And it goes on from where it stopped.
        let next = try reader.readFile(folder: "fld_garden", path: "heavy.txt", fromLine: read.lines + 1)
        XCTAssertEqual(next.fromLine, read.lines + 1)
        XCTAssertGreaterThan(next.lines, 0)
    }

    func testAVeryLargeFileIsReadInPartsAndAFarLineIsReached() throws {
        let file = lent.appendingPathComponent("large.txt")
        FileManager.default.createFile(atPath: file.path, contents: nil)
        let handle = try FileHandle(forWritingTo: file)
        let block = Data((1...10_000).map { _ in "0123456789012345678901234567890123456789\n" }.joined().utf8)
        for _ in 0..<60 { handle.write(block) }
        handle.write(Data("the last line\n".utf8))
        try handle.close()

        let read = try reader.readFile(folder: "fld_garden", path: "large.txt", fromLine: 600_001, lines: 5)

        XCTAssertEqual(read, Reading(text: "the last line\n", fromLine: 600_001, lines: 1, more: false))
    }

    func testAFolderIsListedByNameWithKindSizeAndWhenItChanged() throws {
        let listing = try reader.listFiles(folder: "fld_garden")
        XCTAssertEqual(listing.entries.map(\.name), ["drawings", "quote.txt"])
        XCTAssertEqual(listing.entries.map(\.isFolder), [true, false])
        XCTAssertEqual(listing.entries.map(\.size), [nil, 35])
        XCTAssertLessThan(abs(listing.entries[1].changed.timeIntervalSinceNow), 120)
        XCTAssertFalse(listing.more)
        XCTAssertEqual(try reader.listFiles(folder: "fld_garden", path: "drawings").entries.map(\.name), ["notes.txt"])
        XCTAssertEqual(try reader.listFiles(folder: "fld_garden", path: "/drawings/".trimmingCharacters(
            in: CharacterSet(charactersIn: "/")) + "/").entries.count, 1)
    }

    func testAtMostFiveHundredEntriesAreListedAndMoreSaysSo() throws {
        for number in 1...520 { try write("", "many/\(String(format: "%04d", number)).txt") }
        let listing = try reader.listFiles(folder: "fld_garden", path: "many")
        XCTAssertEqual(listing.entries.count, 500)
        XCTAssertEqual(listing.entries.first?.name, "0001.txt")
        XCTAssertTrue(listing.more)
    }

    func testWordsAreFoundWithoutMindingCapitalsWithPathAndLine() throws {
        let found = try reader.searchFiles(folder: "fld_garden", words: "STONES")
        XCTAssertEqual(found, Found(found: [Line(path: "quote.txt", line: 1, text: "Stones: 1,240 euros")], more: false))
        let below = try reader.searchFiles(folder: "fld_garden", words: "terrace", path: "drawings")
        XCTAssertEqual(below.found.map(\.path), ["drawings/notes.txt"])
        XCTAssertEqual(try reader.searchFiles(folder: "fld_garden", words: "").found, [])
        XCTAssertEqual(try reader.searchFiles(folder: "fld_garden", words: "nothing like this").found, [])
    }

    func testAtMostAHundredLinesAreFoundAndMoreSaysSo() throws {
        try write((1...150).map { "match \($0)\n" }.joined(), "matches.txt")
        let found = try reader.searchFiles(folder: "fld_garden", words: "match")
        XCTAssertEqual(found.found.count, 100)
        XCTAssertTrue(found.more)
        try write((1...100).map { "exactly \($0)\n" }.joined(), "hundred.txt")
        let exactly = try reader.searchFiles(folder: "fld_garden", words: "exactly")
        XCTAssertEqual(exactly.found.count, 100)
        XCTAssertFalse(exactly.more, "a hundred and no more is not `more`")
    }

    func testTheOrderOfWhatIsFoundIsTheSameEveryTime() throws {
        for name in ["b/2.txt", "a/1.txt", "c.txt", "a/b/0.txt"] { try write("needle\n", name) }
        let paths = try reader.searchFiles(folder: "fld_garden", words: "needle").found.map(\.path)
        XCTAssertEqual(paths, ["a/1.txt", "a/b/0.txt", "b/2.txt", "c.txt"])
    }

    // MARK: A path stays inside its folder

    func testAPathThatLeavesTheFolderIsRefusedHoweverItIsWritten() throws {
        for path in ["../outside/private.txt", "drawings/../../outside/private.txt", "..", "./quote.txt",
                     outside.appendingPathComponent("private.txt").path, "/etc/hosts", "quote.txt\0.png",
                     "drawings/../quote.txt"] {
            XCTAssertEqual(refusal { try reader.readFile(folder: "fld_garden", path: path) }, .leavesTheFolder, path)
            XCTAssertEqual(refusal { try reader.listFiles(folder: "fld_garden", path: path) }, .leavesTheFolder, path)
            XCTAssertEqual(refusal { try reader.searchFiles(folder: "fld_garden", words: "key", path: path) },
                           .leavesTheFolder, path)
        }
    }

    func testALinkInTheFolderThatLeadsOutOfItIsRefused() throws {
        try link("shortcut.txt", to: outside.appendingPathComponent("private.txt").path)
        try link("elsewhere", to: outside.path)
        try link("up", to: "..")

        XCTAssertEqual(refusal { try reader.readFile(folder: "fld_garden", path: "shortcut.txt") }, .leavesTheFolder)
        XCTAssertEqual(refusal { try reader.readFile(folder: "fld_garden", path: "elsewhere/private.txt") },
                       .leavesTheFolder)
        XCTAssertEqual(refusal { try reader.listFiles(folder: "fld_garden", path: "elsewhere") }, .leavesTheFolder)
        XCTAssertEqual(refusal { try reader.listFiles(folder: "fld_garden", path: "up") }, .leavesTheFolder)
        XCTAssertEqual(refusal { try reader.readFile(folder: "fld_garden", path: "up/outside/private.txt") },
                       .leavesTheFolder)
        // And a search finds nothing of what lies behind them.
        XCTAssertEqual(try reader.searchFiles(folder: "fld_garden", words: "house key").found, [])
    }

    func testALinkThatStaysInsideTheFolderIsRead() throws {
        try link("also-the-quote.txt", to: "quote.txt")
        XCTAssertEqual(try reader.readFile(folder: "fld_garden", path: "also-the-quote.txt").lines, 2)
    }

    /// What counts is the file that was opened: a name that is fine as written, behind which a link was put.
    func testAFileThatBecameALinkOutOfTheFolderIsRefusedAsSoonAsItIsOne() throws {
        try write("harmless\n", "swapped.txt")
        XCTAssertEqual(try reader.readFile(folder: "fld_garden", path: "swapped.txt").text, "harmless\n")
        try FileManager.default.removeItem(at: lent.appendingPathComponent("swapped.txt"))
        try link("swapped.txt", to: outside.appendingPathComponent("private.txt").path)
        XCTAssertEqual(refusal { try reader.readFile(folder: "fld_garden", path: "swapped.txt") }, .leavesTheFolder)
        let opened = try? reader.open("fld_garden", "quote.txt", as: .file)
        XCTAssertEqual(opened?.real, lent.appendingPathComponent("quote.txt").path, "the place of the opened file itself")
        if let opened { close(opened.descriptor) }
    }

    func testALinkRingDoesNotKeepASearchGoingRound() throws {
        try link("drawings/back", to: "..")
        try link("ring-a", to: "ring-b")
        try link("ring-b", to: "ring-a")
        let found = try reader.searchFiles(folder: "fld_garden", words: "terrace")
        XCTAssertEqual(found.found.map(\.path), ["drawings/notes.txt"])
        XCTAssertNotNil(refusal { try reader.readFile(folder: "fld_garden", path: "ring-a") })
    }

    // MARK: Secrets

    func testFilesThatHoldSecretsAreRefusedByName() throws {
        let secret = [".env", ".env.local", ".envrc", "config/.env.production", "id_rsa", "id_ed25519", "id_rsa.pub",
                      "server.pem", "site.key", "bundle.p12", ".ssh/config", ".ssh/known_hosts", ".git/config",
                      "project/.git/config", ".netrc", ".npmrc", ".aws/credentials", ".gnupg/pubring.kbx"]
        for path in secret {
            try write("TOKEN=hunter2\n", path)
            XCTAssertEqual(refusal { try reader.readFile(folder: "fld_garden", path: path) }, .holdsSecrets, path)
        }
        XCTAssertEqual(try reader.searchFiles(folder: "fld_garden", words: "hunter2").found, [], "nothing of them is found")
    }

    func testCapitalsAndOtherWaysToWriteTheSameLettersAreRefusedLikeTheSmallOnes() throws {
        // A Mac does not tell these apart, so the file `.env` answers to each of them.
        try write("TOKEN=hunter2\n", ".env")
        try write("key\n", ".ssh/id_rsa")
        try write("[user]\n", ".git/config")
        for path in [".ENV", ".Env", ".ssh/ID_RSA", ".SSH/id_rsa", ".Ssh/id_rsa", ".git/CONFIG", ".GIT/config",
                     ".ｅｎｖ", "．ｅｎｖ"] {
            XCTAssertEqual(refusal { try reader.readFile(folder: "fld_garden", path: path) }, .holdsSecrets, path)
        }
        for name in ["ID_RSA", "Id_Ed25519", "SERVER.PEM", ".ENV.LOCAL", "ｉｄ_ｒｓａ", ".e\u{0301}nv".replacingOccurrences(of: "\u{0301}", with: "")] {
            XCTAssertTrue(Secrets.holdsSecrets("a/\(name)"), name)
        }
        for name in ["environment.txt", "idea_rsa.txt", "keys.txt", "pemmican.txt", "config", "git/config", "ssh.txt"] {
            XCTAssertFalse(Secrets.holdsSecrets("a/\(name)"), name)
        }
    }

    func testASecretFolderIsNotListedAndNotSearchedThrough() throws {
        try write("TOKEN=hunter2\n", ".ssh/notes.txt")
        XCTAssertEqual(refusal { try reader.listFiles(folder: "fld_garden", path: ".ssh") }, .holdsSecrets)
        XCTAssertEqual(refusal { try reader.searchFiles(folder: "fld_garden", words: "hunter2", path: ".ssh") },
                       .holdsSecrets)
        XCTAssertEqual(try reader.searchFiles(folder: "fld_garden", words: "hunter2").found, [])
        // Its name stands in the list of its folder, as with the server's stand-in device; nothing of what is in it.
        XCTAssertTrue(try reader.listFiles(folder: "fld_garden").entries.map(\.name).contains(".ssh"))
    }

    func testAPrivateKeyUnderAnotherNameIsRefusedByWhatIsInIt() throws {
        try write("-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXk\n-----END OPENSSH PRIVATE KEY-----\n", "notes.txt")
        try write("-----BEGIN RSA PRIVATE KEY-----\nMIIE\n", "backup.txt")
        try write("How to begin: -----BEGIN CERTIFICATE-----\npublic\n", "certificate.txt")
        XCTAssertEqual(refusal { try reader.readFile(folder: "fld_garden", path: "notes.txt") }, .holdsSecrets)
        XCTAssertEqual(refusal { try reader.readFile(folder: "fld_garden", path: "backup.txt") }, .holdsSecrets)
        XCTAssertEqual(try reader.readFile(folder: "fld_garden", path: "certificate.txt").lines, 2)
        XCTAssertEqual(try reader.searchFiles(folder: "fld_garden", words: "b3BlbnNzaC1rZXk").found, [])
        XCTAssertEqual(try reader.searchFiles(folder: "fld_garden", words: "MIIE").found, [])
    }

    func testALinkWithAHarmlessNameToASecretIsRefused() throws {
        try write("TOKEN=hunter2\n", ".env")
        try link("readme.txt", to: ".env")
        XCTAssertEqual(refusal { try reader.readFile(folder: "fld_garden", path: "readme.txt") }, .holdsSecrets)
    }

    /// The member lent a folder that is itself a secret place, or lies in one: the whole path counts.
    func testAFolderThatIsItselfASecretPlaceGivesNothing() throws {
        let ssh = top.appendingPathComponent("home/.ssh")
        let inside = top.appendingPathComponent("home/.aws/project")
        for folder in [ssh, inside] {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            try "harmless words\n".write(to: folder.appendingPathComponent("notes.txt"), atomically: true, encoding: .utf8)
        }
        folders.now = [LentFolder(id: "fld_ssh", name: "ssh", url: ssh), LentFolder(id: "fld_in", name: "in", url: inside)]
        for id in ["fld_ssh", "fld_in"] {
            XCTAssertEqual(refusal { try reader.readFile(folder: id, path: "notes.txt") }, .holdsSecrets, id)
            XCTAssertEqual(refusal { try reader.listFiles(folder: id) }, .holdsSecrets, id)
            XCTAssertEqual(refusal { try reader.searchFiles(folder: id, words: "harmless") }, .holdsSecrets, id)
        }
    }

    // MARK: Found in the review of step 4

    #if os(macOS)
    /// Reading borrows a thread that others use after it. While it reads, that thread fetches nothing from iCloud;
    /// when the reading is done, also with a refusal, the thread is as it was.
    func testNothingIsFetchedWhileItReadsAndTheThreadIsAsItWasAfterwards() throws {
        let seen = Policies()
        let lent = lent!
        let watching = FolderReader(folders: {
            seen.note(FolderReader.fetching)
            return [LentFolder(id: "fld_garden", name: "Garden plans", url: lent)]
        })
        let before = FolderReader.fetching
        XCTAssertNotEqual(before, IOPOL_MATERIALIZE_DATALESS_FILES_OFF, "a thread fetches, until it reads for Marcel")

        _ = try watching.readFile(folder: "fld_garden", path: "quote.txt")
        _ = try watching.listFiles(folder: "fld_garden")
        _ = try watching.searchFiles(folder: "fld_garden", words: "stones")
        XCTAssertThrowsError(try watching.readFile(folder: "fld_garden", path: "../outside/private.txt"))
        XCTAssertThrowsError(try watching.listFiles(folder: "fld_garden", path: "no-such-folder"))

        XCTAssertGreaterThan(seen.all.count, 4)
        XCTAssertTrue(seen.all.allSatisfy { $0 == IOPOL_MATERIALIZE_DATALESS_FILES_OFF }, "\(seen.all)")
        XCTAssertEqual(FolderReader.fetching, before)
    }
    #endif

    func testATextIsCountedAsItIsWrittenOnTheLink() {
        XCTAssertEqual(FolderReader.onTheLink("plain words"), 11)
        XCTAssertEqual(FolderReader.onTheLink("\"\\/"), 6)
        XCTAssertEqual(FolderReader.onTheLink("\u{1B}\u{01}"), 12)
        XCTAssertEqual(FolderReader.onTheLink("é"), 2, "two bytes in the file, the same two on the link")
        XCTAssertEqual(FolderReader.onTheLink(""), 0)
    }

    /// However a line is written, the first one asked for is given: reading can always go on.
    func testOneLineOfTheWorstSignsIsStillGiven() throws {
        try write(String(repeating: "\u{01}", count: 20_000) + "\nnext\n", "worst.txt")
        let read = try reader.readFile(folder: "fld_garden", path: "worst.txt")
        XCTAssertEqual(read.lines, 2)
        XCTAssertLessThan(FolderReader.onTheLink(read.text), FolderReader.mostBytes)
    }

    /// The page offers to lend a whole disk, so a whole disk gives what is on it.
    func testAWholeDiskThatWasLentGivesWhatIsOnIt() throws {
        folders.now = [LentFolder(id: "fld_disk", name: "Macintosh HD", url: URL(fileURLWithPath: "/")),
                       // Where macOS keeps everything that is not the system itself. What is opened there says
                       // it is at `/…`, not at `/System/Volumes/Data/…`.
                       LentFolder(id: "fld_data", name: "Data", url: URL(fileURLWithPath: "/System/Volumes/Data"))]
        XCTAssertTrue(try reader.listFiles(folder: "fld_disk").entries.map(\.name).contains("usr"))
        XCTAssertTrue(try reader.listFiles(folder: "fld_disk", path: "usr/share/dict").entries.map(\.name)
            .contains("README"))
        XCTAssertEqual(try reader.readFile(folder: "fld_disk", path: "usr/share/dict/README", lines: 1).lines, 1)
        XCTAssertEqual(try reader.readFile(folder: "fld_data", path: "private/etc/hosts", lines: 1).lines, 1)
        // The usual places for keys stay refused, by their name, before anything is opened.
        for id in ["fld_disk", "fld_data"] {
            for path in ["Users/nobody-here/Library/Preferences/x.plist", "Users/nobody-here/.ssh/id_ed25519",
                         "private/etc/ssl/private/server.key"] {
                XCTAssertEqual(refusal { try reader.readFile(folder: id, path: path) }, .holdsSecrets, "\(id) \(path)")
            }
            XCTAssertEqual(refusal { try reader.readFile(folder: id, path: "../etc/hosts") }, .leavesTheFolder, id)
        }
    }

    /// Another disk may hold a whole home folder: an old Mac's disk, a clone, a backup.
    func testALibraryInAHomeIsRefusedWhereverItStands() {
        for path in ["/Volumes/Old/Users/x/Library/Messages/chat.db", "/Volumes/Old/Users/x/Library",
                     "/Volumes/Backup/2026-12-30/clone/Users/x/Library/Cookies/Cookies.binarycookies",
                     "/System/Volumes/Data/Users/x/Library/Mail/V10", "/Volumes/Old/USERS/x/LIBRARY/Keychains"] {
            XCTAssertTrue(Secrets.holdsSecrets(path), path)
        }
        // The member's cloud documents there are documents like any other, the usual names in them aside.
        for path in ["/Volumes/Old/Users/x/Library/Mobile Documents/com~apple~CloudDocs/notes.txt",
                     "/System/Volumes/Data/Users/x/Library/CloudStorage/Dropbox/notes.txt"] {
            XCTAssertFalse(Secrets.holdsSecrets(path), path)
        }
        XCTAssertTrue(Secrets.holdsSecrets("/Volumes/Old/Users/x/Library/Mobile Documents/com~apple~CloudDocs/.env"))
        // Not a home's Library: a folder of that name elsewhere, or the disk's own.
        for path in ["/Users/x/Documents/Library/books.txt", "/Volumes/Old/Library/Fonts/a.ttf",
                     "/Volumes/Old/Users/Library.txt", "/Volumes/Old/Users/x/Documents/notes.txt"] {
            XCTAssertFalse(Secrets.holdsSecrets(path), path)
        }
    }

    /// Keys the first list did not know: Marcel's own server among them, which may run on the Mac that lends.
    func testMoreOfTheUsualPlacesForKeys() throws {
        let secret = [
            // A name that ends in `.env`, as the server's own key file does.
            "secrets.env", "prod.env", "deploy/Staging.ENV",
            // Marcel's own server: every member's conversations, their copies, and this computer's keys.
            ".marcel-bot/members/tess/conversation.json", ".marcel-bot-test/family.json", ".marcel/data.sqlite",
            ".Marcel-Bot/family.json", "marcel-bot-backups/2026-12-30.tar", "marcel-bot-test-backups/a.tar",
            ".config/marcel-bot/settings.json", ".config/marcel-bot-test/notes.txt",
            // Sign-ins other programs keep.
            ".password-store/mail.gpg", ".my.cnf", ".config/op/config", ".config/rclone/rclone.conf",
            ".config/gh/hosts.yml", ".config/gcloud/credentials.db", ".CONFIG/GH/hosts.yml", ".azure/accessTokens.json",
            ".terraform.d/credentials.tfrc.json", ".vault-token", ".cargo/credentials", ".cargo/credentials.toml",
            // What was typed in a terminal, passwords among it.
            ".zsh_history", ".bash_history",
        ]
        for path in secret {
            XCTAssertTrue(Secrets.holdsSecrets("/Users/x/" + path), path)
            try write("TOKEN=hunter2\n", path)
            XCTAssertEqual(refusal { try reader.readFile(folder: "fld_garden", path: path) }, .holdsSecrets, path)
        }
        XCTAssertEqual(try reader.searchFiles(folder: "fld_garden", words: "hunter2").found, [], "nothing of them is found")
        // What only looks like them is read.
        for path in ["environment.env.txt", "envelope.txt", ".config/ghostty/config", ".config/git/ignore",
                     ".cargo/registry/index.txt", "Developer/marcel-bot/README.md", "marcel-notes/backups.txt",
                     "history.txt", ".config/fish/fish_variables"] {
            XCTAssertFalse(Secrets.holdsSecrets("/Users/x/" + path), path)
        }
    }

    /// An accent at the start of a name joins the slash before it into one letter for Swift. A path is cut and
    /// compared by its bytes, so such a name is a name like any other.
    func testANameThatBeginsWithAnAccentIsCutAtItsSlashLikeAnyOther() throws {
        let odd = "\u{0301}k"
        XCTAssertEqual(("a/" + odd).split(separator: "/").count, 1, "what Swift's own cutting makes of it")
        XCTAssertTrue(Secrets.holdsSecrets("/a/.ssh/" + odd))
        XCTAssertTrue(Secrets.holdsSecrets("/Users/x/Library/" + odd))
        XCTAssertTrue(Secrets.holdsSecrets("/a/.git/config/" + odd))
        XCTAssertFalse(Secrets.holdsSecrets("/Users/x/Documents/" + odd))
        try write("key\n", ".ssh/" + odd)
        XCTAssertEqual(refusal { try reader.readFile(folder: "fld_garden", path: ".ssh/" + odd) }, .holdsSecrets)
        XCTAssertEqual(try reader.searchFiles(folder: "fld_garden", words: "key").found, [])
        // An ordinary file whose name begins so is read, listed and found.
        try write("plain words\n", "notes/" + odd)
        try write("top words\n", odd)
        XCTAssertEqual(try reader.readFile(folder: "fld_garden", path: "notes/" + odd).text, "plain words\n")
        XCTAssertEqual(try reader.readFile(folder: "fld_garden", path: odd).text, "top words\n")
        XCTAssertEqual(try reader.listFiles(folder: "fld_garden", path: "notes").entries.map(\.name), [odd])
        XCTAssertEqual(try reader.searchFiles(folder: "fld_garden", words: "plain words").found.map(\.path),
                       ["notes/" + odd])
        // A whole path and a way up stay what they are with such a name behind them.
        XCTAssertEqual(refusal { try reader.readFile(folder: "fld_garden", path: "/" + odd) }, .leavesTheFolder)
        XCTAssertEqual(refusal { try reader.readFile(folder: "fld_garden", path: "../" + odd) }, .leavesTheFolder)
        XCTAssertEqual(refusal { try reader.readFile(folder: "fld_garden", path: "notes/../" + odd) }, .leavesTheFolder)
    }

    func testWhatAppsKeepInAHomesLibraryIsSecretAlsoWhenTheHomeFolderWasLent() {
        XCTAssertTrue(Secrets.holdsSecrets("/Users/ann/Library/Application Support/Marcel/sign-in"))
        XCTAssertTrue(Secrets.holdsSecrets("/Users/ann/Library"))
        XCTAssertTrue(Secrets.holdsSecrets("/Users/ann/library/Keychains/login.keychain-db"))
        XCTAssertTrue(Secrets.holdsSecrets("/Users/ann/.ssh/id_ed25519"))
        XCTAssertFalse(Secrets.holdsSecrets("/Users/ann/Documents/Library/books.txt"))
        XCTAssertFalse(Secrets.holdsSecrets("/Users/ann/Documents/Garden plans/quote.txt"))
    }

    /// iCloud Drive, and Dropbox and the like, keep a member's own documents in their Library.
    func testTheMembersCloudDocumentsInTheirLibraryCanBeLent() {
        let icloud = "/Users/ann/Library/Mobile Documents/com~apple~CloudDocs"
        let dropbox = "/Users/ann/Library/CloudStorage/Dropbox"
        for place in [icloud, dropbox] {
            XCTAssertFalse(Secrets.holdsSecrets(place + "/Garden plans"), place)
            XCTAssertFalse(Secrets.holdsSecrets(place + "/Garden plans/quote.txt"), place)
            // Inside them the usual names stay refused.
            XCTAssertTrue(Secrets.holdsSecrets(place + "/Garden plans/.env"), place)
            XCTAssertTrue(Secrets.holdsSecrets(place + "/.ssh/id_ed25519"), place)
            XCTAssertTrue(Secrets.holdsSecrets(place + "/site/.git/config"), place)
            // A path that goes from there back into the rest of the Library.
            XCTAssertTrue(Secrets.holdsSecrets(place + "/../../Preferences/com.apple.mail.plist"), place)
            XCTAssertTrue(Secrets.holdsSecrets(place + "/../Keychains/login.keychain-db"), place)
        }
        XCTAssertFalse(Secrets.holdsSecrets("/Users/ann/LIBRARY/mobile documents/com~apple~CloudDocs/notes.txt"))
        XCTAssertFalse(Secrets.holdsSecrets("/Users/ann/Library/Mobile Documents"))
        XCTAssertFalse(Secrets.holdsSecrets("/Users/ann/Library/CloudStorage"))
        // The rest of the Library stays refused, also what only looks like the two.
        for rest in ["Preferences/x.plist", "Application Support/Marcel/sign-in", "Mobile Documents 2/notes.txt",
                     "CloudStorageBackup/notes.txt", "Containers/com.example/Data/Library/CloudStorage/x", "Mail/V10"] {
            XCTAssertTrue(Secrets.holdsSecrets("/Users/ann/Library/" + rest), rest)
        }
        XCTAssertTrue(Secrets.holdsSecrets("/Users/ann/Library"))
    }

    // MARK: What is no ordinary file

    func testAPipeIsRefusedAtOnceAndNeverMakesACallWait() throws {
        XCTAssertEqual(mkfifo(lent.appendingPathComponent("pipe").path, 0o644), 0)
        let started = Date()
        XCTAssertEqual(refusal { try reader.readFile(folder: "fld_garden", path: "pipe") }, .notAFile)
        XCTAssertEqual(try reader.searchFiles(folder: "fld_garden", words: "stones").found.count, 1)
        XCTAssertLessThan(Date().timeIntervalSince(started), 5)
        XCTAssertTrue(try reader.listFiles(folder: "fld_garden").entries.map(\.name).contains("pipe"))
    }

    /// A pipe or a device is not even opened: opening one can do something by itself. A serial port, for one,
    /// signals what is plugged into it; with a whole disk lent, `/dev` is in reach.
    func testWhatIsNoFileAndNoFolderIsNeverOpened() throws {
        let pipe = lent.appendingPathComponent("pipe").path
        XCTAssertEqual(mkfifo(pipe, 0o644), 0)
        try link("to-the-pipe", to: pipe)
        // Somebody waits to write: their open comes back the moment anybody opens the pipe to read.
        let writer = Opening()
        Thread.detachNewThread {
            let descriptor = Darwin.open(pipe, O_WRONLY)
            writer.done()
            if descriptor >= 0 { close(descriptor) }
        }
        Thread.sleep(forTimeInterval: 0.2)
        for path in ["pipe", "to-the-pipe"] {
            XCTAssertEqual(refusal { try reader.readFile(folder: "fld_garden", path: path) }, .notAFile, path)
            XCTAssertEqual(refusal { try reader.listFiles(folder: "fld_garden", path: path) }, .notAFolder, path)
        }
        _ = try reader.searchFiles(folder: "fld_garden", words: "stones")
        Thread.sleep(forTimeInterval: 0.2)
        XCTAssertFalse(writer.isDone, "the pipe was opened")
        // Let the writer go.
        let reading = Darwin.open(pipe, O_RDONLY | O_NONBLOCK)
        Thread.sleep(forTimeInterval: 0.1)
        close(reading)
        XCTAssertTrue(writer.isDone)

        folders.now = [LentFolder(id: "fld_disk", name: "Macintosh HD", url: URL(fileURLWithPath: "/"))]
        XCTAssertEqual(refusal { try reader.readFile(folder: "fld_disk", path: "dev/null") }, .notAFile)
    }

    func testAFolderIsNoFileAndAFileIsNoFolder() throws {
        XCTAssertEqual(refusal { try reader.readFile(folder: "fld_garden", path: "drawings") }, .notAFile)
        XCTAssertEqual(refusal { try reader.listFiles(folder: "fld_garden", path: "quote.txt") }, .notAFolder)
        XCTAssertEqual(refusal { try reader.readFile(folder: "fld_garden", path: "no-such.txt") }, .notThere)
        XCTAssertEqual(refusal { try reader.listFiles(folder: "fld_garden", path: "quote.txt/x") }, .notThere)
    }

    func testWhatIsNotTextIsNotReadAndNotSearched() throws {
        try Data([0x89, 0x50, 0x4E, 0x47, 0x00, 0x01, 0x02]).write(to: lent.appendingPathComponent("picture.png"))
        try Data("stones\0hidden stones\n".utf8).write(to: lent.appendingPathComponent("program"))
        XCTAssertEqual(refusal { try reader.readFile(folder: "fld_garden", path: "picture.png") }, .notText)
        XCTAssertEqual(try reader.searchFiles(folder: "fld_garden", words: "hidden").found, [])
    }

    func testAFileThatIsOnlyInICloudIsToldByItsMark() {
        var here = stat()
        XCTAssertFalse(FolderReader.isElsewhere(here))
        here.st_flags = UInt32(SF_DATALESS)
        XCTAssertTrue(FolderReader.isElsewhere(here))
        XCTAssertEqual(Refused.notOnThisMac.sentence, "That file is kept in iCloud and is not on this Mac now.")
    }

    // MARK: Folders that come and go

    func testAFolderThatIsNotLentGivesNothing() {
        XCTAssertEqual(refusal { try reader.readFile(folder: "fld_other", path: "quote.txt") }, .notLent)
        XCTAssertEqual(refusal { try reader.listFiles(folder: "", path: "") }, .notLent)
        XCTAssertEqual(refusal { try reader.searchFiles(folder: "Garden plans", words: "stones") }, .notLent)
    }

    func testAFolderThatWasTakenBackIsGoneAtOnce() throws {
        XCTAssertEqual(try reader.readFile(folder: "fld_garden", path: "quote.txt").lines, 2)
        folders.now = []
        XCTAssertEqual(refusal { try reader.readFile(folder: "fld_garden", path: "quote.txt") }, .notLent)
        XCTAssertEqual(reader.listFolders(), [])
    }

    func testAFolderTakenBackWhileItIsSearchedStopsTheSearch() throws {
        for number in 1...300 { try write("needle\n", "deep/\(number)/file.txt") }
        // Lent for the first looks, then taken back.
        folders.takeBackAfter = 40
        XCTAssertEqual(refusal { try reader.searchFiles(folder: "fld_garden", words: "nothing") }, .notLent)
    }

    func testAFolderThatWasDeletedSaysSoAndTheOthersStillWork() throws {
        let second = top.appendingPathComponent("House")
        try FileManager.default.createDirectory(at: second, withIntermediateDirectories: true)
        try "the roof\n".write(to: second.appendingPathComponent("roof.txt"), atomically: true, encoding: .utf8)
        folders.now.append(LentFolder(id: "fld_house", name: "House", url: second))
        try FileManager.default.removeItem(at: lent)

        XCTAssertEqual(refusal { try reader.readFile(folder: "fld_garden", path: "quote.txt") }, .folderGone("Garden plans"))
        XCTAssertEqual(refusal { try reader.listFiles(folder: "fld_garden") }, .folderGone("Garden plans"))
        XCTAssertEqual(Refused.folderGone("Garden plans").sentence,
                       "The folder “Garden plans” cannot be found: it was moved or deleted, or its disk is not connected.")
        XCTAssertEqual(try reader.readFile(folder: "fld_house", path: "roof.txt").text, "the roof\n")
        XCTAssertEqual(reader.listFolders().map(\.id), ["fld_garden", "fld_house"])
    }

    // MARK: Long work ends

    func testASearchOutOfTimeGivesWhatItHasAndSaysThereIsMore() throws {
        for number in 1...50 { try write("needle \(number)\n", "many/\(String(format: "%03d", number)).txt") }
        let clock = Clock()
        let folders = folders!
        // Each look at the clock is a second later; the search has ten.
        let hurried = FolderReader(folders: { folders.now }, patience: 10, now: { clock.tick() })
        let found = try hurried.searchFiles(folder: "fld_garden", words: "needle")
        XCTAssertTrue(found.more)
        XCTAssertLessThan(found.found.count, 50)
    }

    func testAStoppedCallStopsTheSearch() async throws {
        for number in 1...2000 { try write("x\n", "wide/\(number).txt") }
        let reader = reader!
        let searching = Task { try reader.searchFiles(folder: "fld_garden", words: "nothing") }
        searching.cancel()
        do {
            _ = try await searching.value
            XCTFail("the search went on to its end")
        } catch {
            XCTAssertTrue(error is CancellationError, "\(error)")
        }
    }

    /// A hundred thousand files: the search ends well within the minute a call has, and says there is more when it
    /// did not get through them all.
    func testASearchThroughAHundredThousandFilesEndsInTime() throws {
        let many = lent.appendingPathComponent("archive")
        for folder in 0..<100 {
            let inside = many.appendingPathComponent(String(format: "%03d", folder))
            try FileManager.default.createDirectory(at: inside, withIntermediateDirectories: true)
            for file in 0..<1000 {
                let descriptor = Darwin.open(inside.appendingPathComponent("\(file).txt").path, O_WRONLY | O_CREAT, 0o644)
                _ = "nothing of note\n".withCString { Darwin.write(descriptor, $0, 16) }
                Darwin.close(descriptor)
            }
        }
        try write("the one needle\n", "archive/099/needle.txt")

        let started = Date()
        let found = try reader.searchFiles(folder: "fld_garden", words: "the one needle")
        let took = Date().timeIntervalSince(started)

        XCTAssertLessThan(took, 55, "a call has sixty seconds")
        XCTAssertTrue(found.more || found.found.map(\.path) == ["archive/099/needle.txt"],
                      "either it got through them all and found it, or it says there is more")
        print("searched a hundred thousand files in \(Int(took)) s, more: \(found.more)")
    }
}

/// Whether a thread fetched from iCloud, each time the reader looked at the lent folders.
final class Policies: @unchecked Sendable {
    private let lock = NSLock()
    private var noted: [Int32] = []

    func note(_ policy: Int32) { lock.withLock { noted.append(policy) } }
    var all: [Int32] { lock.withLock { noted } }
}

final class Opening: @unchecked Sendable {
    private let lock = NSLock()
    private var opened = false

    func done() { lock.withLock { opened = true } }
    var isDone: Bool { lock.withLock { opened } }
}

/// The folders that are lent, as the test changes them.
final class Lent: @unchecked Sendable {
    private let lock = NSLock()
    private var folders: [LentFolder]
    private var asked = 0
    /// After this many looks the folders are taken back.
    var takeBackAfter: Int?

    init(_ folders: [LentFolder]) { self.folders = folders }

    var now: [LentFolder] {
        get {
            lock.withLock {
                asked += 1
                if let takeBackAfter, asked > takeBackAfter { return [] }
                return folders
            }
        }
        set { lock.withLock { folders = newValue } }
    }
}

final class Clock: @unchecked Sendable {
    private let lock = NSLock()
    private var time = Date(timeIntervalSince1970: 1_800_000_000)

    func tick() -> Date {
        lock.withLock {
            time += 1
            return time
        }
    }
}
