import Foundation
import LentFolders
import MarcelChat
import MarcelCore

/// How the window starts: with this Mac's own sign-in, if it has one. A debug build can also start with a made-up
/// conversation, to look at the talk without a server.
@MainActor
public struct WindowStart {
    /// Whether this Mac is signed in, and as whom.
    public var phone: PhoneModel
    /// The folders this Mac lends, and the link they are asked over.
    public var lending: LentFoldersModel

    public init(phone: PhoneModel, lending: LentFoldersModel) {
        self.phone = phone
        self.lending = lending
    }

    /// From the launch arguments. `-MarcelDemo` is read in a debug build only: an installed app cannot turn it on.
    public static func from(arguments: [String]) -> WindowStart {
        #if DEBUG
        if arguments.contains(demoArgument) { return demo() }
        #endif
        return normal()
    }

    /// The real one. The sign-in is kept in a file in the app's own folder (`FileTokenStore`): a Mac app that is signed
    /// for its own Mac cannot use the Keychain the iPhone uses. Where the server is, and who the member is, is kept
    /// in the app's settings; neither is secret.
    public static func normal() -> WindowStart {
        let tokens: any TokenStore = (try? FileTokenStore.inTheAppsOwnFolder()) ?? OnlyUntilTheAppCloses()
        let pairing = Pairing(service: BackendPairingService(), tokens: tokens, device: .current)
        return WindowStart(phone: PhoneModel(
            pairing: pairing, unsent: UserDefaultsUnsentStore(),
            transport: { KeepingTransport(pairing.transport(for: $0), copy: ConversationCopyFile(paired: $0)) },
            connections: { pairing.connections(for: $0) },
            assistant: { pairing.assistant(for: $0) },
            devices: { pairing.devices(for: $0) },
            projects: { pairing.projects(for: $0) },
            projectTransport: { backend, id in pairing.transport(for: backend).project(id) },
            settings: { pairing.settings(for: $0) }, look: .onThisDevice),
            lending: LentFoldersModel(token: { pairing.token(for: $0) }))
    }

    #if DEBUG
    static let demoArgument = "-MarcelDemo" // not shown: a launch argument

    /// Signed in to nothing real: a short conversation kept in memory, answered by a stand-in, a made-up list of
    /// devices and, unless `projects` is false, two made-up projects. No server, nothing stored.
    static func demo(asked: Date = Date(timeIntervalSinceNow: -600), projects: Bool = true,
                     with other: [Project]? = nil) -> WindowStart {
        let backend = PairedBackend(address: URL(string: "https://demo.invalid")!, pairedAt: asked,
                                    assistant: .marcel, device: "dev_mac1") // not shown: the demo
        // not shown: the demo, a debug build's switch, here and below
        let history = [
            // not shown: the demo
            ChatMessage(id: "demo-1", author: .member, text: "What is the weather like this afternoon?", time: asked),
            // not shown: the demo
            ChatMessage(id: "demo-2", author: .marcel, text: "Sunny and 12 degrees this afternoon.", time: asked,
                        work: Work(steps: ["weather"], started: asked, finished: asked + 6)),
        ]
        let pairing = Pairing(service: BackendPairingService(), tokens: OnlyUntilTheAppCloses("demo-token"),
                              backends: DemoBackends(backend))
        return WindowStart(phone: PhoneModel(
            pairing: pairing, unsent: MemoryUnsentStore(),
            transport: { _ in CannedTransport(history: history) },
            connections: { _ in DemoConnections() },
            assistant: { _ in DemoAssistant() },
            disconnecting: { _ in NobodyToTell() },
            devices: { _ in DemoDevices(asked: asked, projects: projects) },
            projects: { _ in
                if let other { return DemoProjects(projects: other) }
                return projects ? DemoProjects(asked: asked) as any ProjectsClient : NoProjects()
            },
            projectTransport: { _, id in CannedTransport(history: DemoProjects.talk(of: id, asked: asked)) },
            settings: { _ in DemoSettings() }),
            lending: LentFoldersModel(store: MadeUpFolders(), pretending: .on))
    }
    #endif
}

#if DEBUG
/// For trying the real app from a terminal, which cannot press a button in it (README.md, "Looking at the real app").
/// `-MarcelShowCode`: a Mac that is not signed in asks for its code at once, and says the code on its output.
@MainActor
enum TryOut {
    static let showCodeArgument = "-MarcelShowCode" // not shown: a launch argument
    static let serverArgument = "-MarcelServerAddress" // not shown: a launch argument

    static func begin(_ newDevice: NewDeviceModel?) {
        guard ProcessInfo.processInfo.arguments.contains(showCodeArgument) else { return }
        newDevice?.ask()
    }

    static func say(_ step: NewDeviceModel.Step?) {
        guard ProcessInfo.processInfo.arguments.contains(showCodeArgument), case .waiting(let code) = step else { return }
        print("code: \(code.userCode)") // not shown: a debug build's output
        fflush(stdout)
    }

    static let lendArgument = "-MarcelLend" // not shown: a launch argument
    static let pageArgument = "-MarcelPage" // not shown: a launch argument

    private static func value(of argument: String) -> String? {
        let arguments = ProcessInfo.processInfo.arguments
        guard let at = arguments.firstIndex(of: argument), arguments.indices.contains(at + 1) else { return nil }
        return arguments[at + 1]
    }

    /// Once this Mac is signed in. `-MarcelLend <folder>` lends a folder as if it was chosen in the folder window, and
    /// says what came of it. macOS only lets the app do that with a folder it may read already: one in its own
    /// temporary folder. `-MarcelPage <page>` opens a page: `thisMac`, `lentFolders` or `devices`.
    static func signedIn(_ lending: LentFoldersModel, _ window: WindowModel) {
        if let folder = value(of: lendArgument) {
            lending.lend(URL(fileURLWithPath: folder))
            for lent in lending.lent { print("lent: \(lent.id) \(lent.name)") } // not shown: a debug build's output
            if let problem = lending.problem { print("not lent: \(problem)") } // not shown: a debug build's output
            fflush(stdout)
        }
        if let page = value(of: pageArgument).flatMap(Page.init(rawValue:)) { window.open(page) }
    }

    /// Says on the output whether Marcel can reach this Mac, at every change.
    static func say(link state: String) {
        guard value(of: lendArgument) != nil else { return }
        print("link: \(state)") // not shown: a debug build's output
        fflush(stdout)
    }

    /// `-MarcelServerAddress <address>`: the field for the server's address starts with this one.
    static func server(_ app: ThisApp, arguments: [String] = ProcessInfo.processInfo.arguments) -> ThisApp {
        guard let at = arguments.firstIndex(of: serverArgument), arguments.indices.contains(at + 1),
              let address = URL(string: arguments[at + 1]) else { return app }
        var app = app
        app.server = address
        return app
    }
}
#endif

/// A sign-in kept in memory only: where the app's own folder cannot be used, and in the demo.
final class OnlyUntilTheAppCloses: TokenStore, @unchecked Sendable {
    private let lock = NSLock()
    private var kept: String?

    init(_ kept: String? = nil) { self.kept = kept }

    func token() throws -> String? { lock.withLock { kept } }
    func save(_ token: String) throws { lock.withLock { kept = token } }
    func delete() throws { lock.withLock { kept = nil } }
}

#if DEBUG
/// Where the server is, kept in memory only.
final class DemoBackends: PairedBackendStore, @unchecked Sendable {
    private let lock = NSLock()
    private var kept: PairedBackend?

    init(_ kept: PairedBackend? = nil) { self.kept = kept }

    func load() -> PairedBackend? { lock.withLock { kept } }
    func save(_ backend: PairedBackend) throws { lock.withLock { kept = backend } }
    func clear() { lock.withLock { kept = nil } }
}

/// The demo's assistant, kept in memory.
private actor DemoAssistant: AssistantClient {
    private var now = Assistant.marcel

    func change(_ change: AssistantChange) async throws -> Assistant {
        now = Assistant(name: change.name ?? now.name, tone: change.tone ?? now.tone, avatar: change.avatar ?? now.avatar)
        return now
    }

    func introduce() async throws {}
}

/// The demo has no connections.
private struct DemoConnections: ConnectionsClient {
    func connections() async throws -> [Connection] { [] }
    func signIn(_ id: String, values: [String: String]) async throws -> Connection { throw ConnectionsError.outOfReach }
    func switchOff(_ id: String, forget: Bool) async throws -> Connection { throw ConnectionsError.outOfReach }
    func change(_ id: String, list: String, _ change: EntryChange) async throws -> Connection {
        throw ConnectionsError.outOfReach
    }
}

/// The demo has no server to tell that it signed out.
private struct NobodyToTell: DisconnectTelling {
    func disconnect(token: String) async -> Bool { true }
}

/// The demo's lent folders: two made-up ones. Nothing is read, and nothing is kept.
final class MadeUpFolders: FolderLending, @unchecked Sendable {
    private let lock = NSLock()
    private var all: [LentFolderStore.Lent]

    init(_ all: [LentFolderStore.Lent] = [
        // not shown: the demo
        .init(id: "fld_garden", name: "Garden plans", path: "~/Documents/Garden plans", isThere: true),
        // not shown: the demo
        .init(id: "fld_taxes", name: "Taxes 2026", path: "~/Documents/Taxes 2026", isThere: true),
    ]) {
        self.all = all
    }

    var lent: [LentFolderStore.Lent] { lock.withLock { all } }
    var folders: [LentFolder] { [] }

    func whole(_ chosen: URL) throws -> WholePlace? { LentFolderStore.whole(chosen.path) }

    func lend(_ chosen: URL) throws -> LentFolder {
        let id = "fld_" + String(chosen.lastPathComponent.hashValue.magnitude % 100_000) // not shown: an id
        lock.withLock {
            all.append(.init(id: id, name: chosen.lastPathComponent, path: chosen.path, isThere: true))
        }
        return LentFolder(id: id, name: chosen.lastPathComponent, url: nil)
    }

    func takeBack(_ id: String) { lock.withLock { all.removeAll { $0.id == id } } }
    func takeAllBack() { lock.withLock { all = [] } }
    func lookAgain() {}
}

/// The demo's devices: this Mac and an iPhone, and one new Mac that waits with the code WDJB-MJHT.
private actor DemoDevices: DevicesClient {
    private var listed: [SignedInDevice]

    init(asked: Date, projects: Bool) {
        // not shown: the demo
        listed = [SignedInDevice(id: "dev_mac1", name: "MacBook", kind: "mac", seenAt: asked, thisOne: true, on: true,
                                 // not shown: names of tools
                                 offers: ["list_files", "list_folders", "read_file", "search_files"]),
                  SignedInDevice(id: "dev_phone1", name: "iPhone", kind: "iphone", seenAt: asked - 86_400,
                                 offers: ["where_am_i"])] // not shown: a name of a tool
        // A Mac that is off, where the demo's garden project has its folder.
        if projects {
            // not shown: the demo
            listed.append(SignedInDevice(id: DemoProjects.otherMac, name: "iMac", kind: "mac", seenAt: asked - 172_800,
                                         // not shown: names of tools
                                         offers: ["list_files", "list_folders", "read_file", "search_files"]))
        }
    }

    func devices() async throws -> [SignedInDevice] { listed }
    func signOut(_ id: String) async throws { listed.removeAll { $0.id == id } }

    func waiting(with code: UserCode) async throws -> WaitingDevice {
        // not shown: the demo
        WaitingDevice(name: "Mac mini", kind: "mac")
    }

    func answer(_ code: UserCode, letIn: Bool) async throws {
        // not shown: the demo
        if letIn { listed.append(SignedInDevice(id: "dev_mac2", name: "Mac mini", kind: "mac")) }
    }
}
#endif
