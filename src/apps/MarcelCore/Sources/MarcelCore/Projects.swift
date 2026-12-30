import Foundation

/// Who the member talks to in a project (docs/contract.md, "Projects").
public struct Sidekick: Equatable, Sendable {
    public var name: String
    /// The name of a ready-made avatar, or of one of the member's own.
    public var avatar: String
    public var tone: String
    /// Kept as given; every sidekick runs on the server's one model for now.
    public var model: String

    public init(name: String, avatar: String, tone: String, model: String) {
        self.name = name
        self.avatar = avatar
        self.tone = tone
        self.model = model
    }
}

/// A folder a Mac of the member lends to a project.
public struct ProjectFolder: Equatable, Sendable, Identifiable {
    /// The Mac that lends it, by its id among the member's devices.
    public var device: String
    /// The folder's id on that Mac.
    public var folder: String
    public var name: String
    /// Whether that Mac's link is open: the sidekick can read the folder now.
    public var on: Bool

    public var id: String { device + "/" + folder }

    public init(device: String, folder: String, name: String, on: Bool) {
        self.device = device
        self.folder = folder
        self.name = name
        self.on = on
    }
}

/// Something the sidekick does once a Mac that is off is on again.
public struct Waiting: Equatable, Sendable, Identifiable {
    public var id: String
    /// The Mac it waits for.
    public var device: String
    /// What is to be done, in one sentence.
    public var what: String
    public var since: Date?

    public init(id: String, device: String, what: String, since: Date? = nil) {
        self.id = id
        self.device = device
        self.what = what
        self.since = since
    }
}

/// One project of the member, with its sidekick, the folders lent to it and what waits for a Mac.
public struct Project: Equatable, Sendable, Identifiable {
    public var id: String
    public var name: String
    public var goal: String
    public var sidekick: Sidekick
    public var folders: [ProjectFolder]
    public var waiting: [Waiting]

    public init(id: String, name: String, goal: String = "",
                sidekick: Sidekick = Sidekick(name: "", avatar: "", tone: "", model: ""),
                folders: [ProjectFolder] = [], waiting: [Waiting] = []) {
        self.id = id
        self.name = name
        self.goal = goal
        self.sidekick = sidekick
        self.folders = folders
        self.waiting = waiting
    }
}

/// A project as the member makes it (docs/contract.md, `POST /projects`).
public struct NewProject: Equatable, Sendable {
    /// A folder a Mac of the member lends to it: the Mac, the folder's id on that Mac, and its name.
    public struct Folder: Equatable, Sendable {
        public var device: String
        public var folder: String
        public var name: String

        public init(device: String, folder: String, name: String) {
            self.device = device
            self.folder = folder
            self.name = name
        }
    }

    public var name: String
    /// What it is for; may be empty.
    public var goal: String
    public var sidekick: Sidekick
    /// May be empty: a project without a folder is a talk with a sidekick that reads nothing.
    public var folders: [Folder]
    /// What the form that makes it made up, 1 to 40 small letters or digits: the same for every try of that form, so
    /// that a try whose answer got lost does not make a second project. Nil: every try makes one.
    public var request: String?

    public init(name: String, goal: String = "", sidekick: Sidekick, folders: [Folder] = [], request: String? = nil) {
        self.name = name
        self.goal = goal
        self.sidekick = sidekick
        self.folders = folders
        self.request = request
    }

    /// A `request` for one form: 32 small letters and digits that no other form has.
    public static func newRequest() -> String {
        UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
    }
}

/// Why a question about the member's projects was not answered.
public enum ProjectsError: Error, Equatable, Sendable {
    /// The server no longer knows this device's sign-in. The app asks to sign in again.
    case signedOut
    case outOfReach
    /// The server's own sentence, in the member's language, shown as it is.
    case said(String)
    case unexpected(Int)

    /// What the member reads.
    public var sentence: String {
        switch self {
        case .signedOut: TransportError.signedOut.sentence(assistant: Assistant.marcel.name)
        case .outOfReach: ConnectionsError.outOfReach.sentence
        case .said(let sentence): sentence
        case .unexpected(let status): TransportError.refused(status).sentence(assistant: Assistant.marcel.name)
        }
    }
}

/// The member's projects, as an app asks for them.
public protocol ProjectsClient: Sendable {
    func projects() async throws -> [Project]
    /// One project as it is now; nil when it is gone.
    func project(_ id: String) async throws -> Project?
    /// Takes away one thing that waits for a Mac.
    func takeAway(_ waiting: String, in project: String) async throws
    /// Deletes a project, with its talk and what waits in it. One that is gone already is deleted.
    func delete(_ project: String) async throws
    /// Makes a project, and gives it as the server made it.
    func create(_ new: NewProject) async throws -> Project
}

/// The real client: `GET` and `POST /projects`, `GET /projects/{id}`, `DELETE /projects/{id}/waiting/{waiting}`.
public struct BackendProjects: ProjectsClient {
    public let address: URL
    private let tokens: any TokenSource
    let session: URLSession

    static let wait: TimeInterval = 15

    public init(address: URL, tokens: any TokenSource, session: URLSession = URLSession(configuration: .ephemeral)) {
        self.address = address
        self.tokens = tokens
        self.session = session
    }

    public func projects() async throws -> [Project] {
        let (data, status) = try await send("GET", to: "projects")
        guard status == 200 else { throw Self.error(status, data) }
        struct Listed: Decodable { var projects: [Read] }
        guard let listed = try? JSONDecoder().decode(Listed.self, from: data) else {
            throw ProjectsError.unexpected(status)
        }
        return listed.projects.map(\.project)
    }

    public func project(_ id: String) async throws -> Project? {
        let (data, status) = try await send("GET", to: "projects/\(id)")
        if status == 404 { return nil }
        guard status == 200 else { throw Self.error(status, data) }
        guard let read = try? JSONDecoder().decode(Read.self, from: data) else { throw ProjectsError.unexpected(status) }
        return read.project
    }

    public func takeAway(_ waiting: String, in project: String) async throws {
        let (data, status) = try await send("DELETE", to: "projects/\(project)/waiting/\(waiting)")
        guard status == 204 else { throw Self.error(status, data) }
    }

    public func delete(_ project: String) async throws {
        let (data, status) = try await send("DELETE", to: "projects/\(project)")
        // 404: it is gone already, which is what was asked.
        guard status == 204 || status == 404 else { throw Self.error(status, data) }
    }

    /// Makes the project, and gives it as the form has it. A try with the `request` of an earlier one, whose answer
    /// got lost, gets the project made then (`200`), and the server looks at nothing else in the body: what the
    /// member changed in the form between the two tries is then sent on its own (`PATCH`).
    public func create(_ new: NewProject) async throws -> Project {
        var body = Self.fields(of: new)
        if let request = new.request { body["request"] = request }
        let (data, status) = try await send("POST", to: "projects", body: JSONSerialization.data(withJSONObject: body))
        guard status == 201 || status == 200 else { throw Self.error(status, data) }
        guard let read = try? JSONDecoder().decode(Read.self, from: data) else { throw ProjectsError.unexpected(status) }
        let made = read.project
        guard status == 200 else { return made }
        let differs = Self.fields(of: new).filter { field, _ in !Self.has(made, field, of: new) }
        guard !differs.isEmpty else { return made }
        let (changed, said) = try await send("PATCH", to: "projects/\(made.id)",
                                             body: JSONSerialization.data(withJSONObject: differs))
        guard said == 200 else { throw Self.error(said, changed) }
        guard let now = try? JSONDecoder().decode(Read.self, from: changed) else { throw ProjectsError.unexpected(said) }
        return now.project
    }

    /// What a project is made of, as the contract writes it.
    private static func fields(of new: NewProject) -> [String: Any] {
        [
            "name": new.name, "goal": new.goal,
            "sidekick": ["name": new.sidekick.name, "avatar": new.sidekick.avatar, "tone": new.sidekick.tone,
                         "model": new.sidekick.model],
            "folders": new.folders.map { ["device": $0.device, "folder": $0.folder, "name": $0.name] },
        ]
    }

    /// Whether the project the server has is, in this field, what the form says.
    private static func has(_ made: Project, _ field: String, of new: NewProject) -> Bool {
        switch field {
        case "name": made.name == new.name // not shown: a field of the contract
        case "goal": made.goal == new.goal // not shown: the same
        case "sidekick": made.sidekick == new.sidekick // not shown: the same
        default:
            made.folders.map { NewProject.Folder(device: $0.device, folder: $0.folder, name: $0.name) } == new.folders
        }
    }

    /// A project as the server writes it. What is missing counts as empty, and what this version does not know is
    /// left out.
    private struct Read: Decodable {
        struct Sidekick: Decodable {
            var name: String?
            var avatar: String?
            var tone: String?
            var model: String?
        }
        struct Folder: Decodable {
            var device: String
            var folder: String
            var name: String?
            var on: Bool?
        }
        struct Waits: Decodable {
            var id: String
            var device: String?
            var what: String?
            var since: String?
        }
        var id: String
        var name: String
        var goal: String?
        var sidekick: Sidekick?
        var folders: [Folder]?
        var waiting: [Waits]?

        var project: Project {
            Project(id: id, name: name, goal: goal ?? "",
                    sidekick: MarcelCore.Sidekick(name: sidekick?.name ?? "", avatar: sidekick?.avatar ?? "",
                                                  tone: sidekick?.tone ?? "", model: sidekick?.model ?? ""),
                    folders: (folders ?? []).map {
                        ProjectFolder(device: $0.device, folder: $0.folder, name: $0.name ?? "", on: $0.on ?? false)
                    },
                    waiting: (waiting ?? []).map {
                        Waiting(id: $0.id, device: $0.device ?? "", what: $0.what ?? "", since: ServerTime.date($0.since))
                    })
        }
    }

    /// 401: signed out. A refusal with the server's own sentence: that sentence. Anything else: its number.
    static func error(_ status: Int, _ data: Data) -> ProjectsError {
        struct Refusal: Decodable { var detail: String }
        if status == 401 { return .signedOut }
        guard (400..<500).contains(status), let refusal = try? JSONDecoder().decode(Refusal.self, from: data),
              !refusal.detail.isEmpty else { return .unexpected(status) }
        return .said(refusal.detail)
    }

    private func send(_ method: String, to path: String, body: Data? = nil) async throws -> (Data, Int) {
        let token: String?
        do { token = try tokens.appToken() } catch { throw ProjectsError.outOfReach }
        guard let token else { throw ProjectsError.signedOut }
        var request = URLRequest(url: address.appending(path: path), timeoutInterval: Self.wait)
        request.sayLanguage()
        request.httpMethod = method
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        if let body {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = body
        }
        let (data, response): (Data, URLResponse)
        do {
            (data, response) = try await session.data(for: request)
        } catch let error as URLError where error.code != .cancelled {
            throw ProjectsError.outOfReach
        }
        if HomeServer.outOfReach(response) { throw ProjectsError.outOfReach }
        return (data, (response as? HTTPURLResponse)?.statusCode ?? 0)
    }
}

extension Pairing {
    /// The member's projects on a paired backend, asked with this device's sign-in.
    public func projects(for backend: PairedBackend, session: URLSession = URLSession(configuration: .ephemeral))
        -> BackendProjects {
        BackendProjects(address: backend.address, tokens: tokens(for: backend), session: session)
    }
}

/// No projects to ask about: where no server is, as in a preview or the demo.
public struct NoProjects: ProjectsClient {
    public init() {}

    public func projects() async throws -> [Project] { [] }
    public func project(_ id: String) async throws -> Project? { nil }
    public func takeAway(_ waiting: String, in project: String) async throws {}
    public func delete(_ project: String) async throws {}
    public func create(_ new: NewProject) async throws -> Project { throw ProjectsError.outOfReach }
}

/// What the one stream a device keeps open tells (docs/contract.md, "Hearing of changes").
public enum LiveEvent: Equatable, Sendable {
    /// The stream is open: the app asks for the list of projects again, since nothing is kept of a project that was
    /// deleted meanwhile.
    case opened
    /// The main conversation changed; its newest number.
    case changed(Int)
    /// A project changed, or was deleted: its id, and the newest number of its conversation.
    case projectChanged(String, Int)
    /// A file of settings is at this version now: `mine`, or `family` for the owner and parents. Told once when the
    /// stream opens, and whenever the version moves, by whichever door. A project's file has no such event:
    /// `projectChanged` tells of it.
    case settingsChanged(String, Int)
}

/// Reads the stream line by line. Each event has a line with its name and a line with its data; the name stands for
/// the next line of data. The lines come without the empty ones between events, so an event is not ended by one.
/// An event this version does not know is left alone.
struct LiveEvents {
    /// The name on the last `event:` line, until its data came.
    private var event: String?

    mutating func read(_ line: String) -> LiveEvent? {
        if line.hasPrefix("event:") {
            event = line.dropFirst(6).trimmingCharacters(in: .whitespaces)
            return nil
        }
        guard line.hasPrefix("data:") else { return nil }
        // Data without a name is the main conversation's, as a server before projects sent it.
        let name = event ?? "changed" // not shown: the name of an event
        event = nil
        struct Told: Decodable {
            var number: Int?
            var project: String?
            var file: String?
            var version: Int?
        }
        guard let told = try? JSONDecoder().decode(Told.self, from: Data(line.dropFirst(5).utf8)) else { return nil }
        switch name {
        case "changed": return told.number.map { .changed($0) } // not shown: the name of an event
        case "project_changed": // not shown: the same
            guard let project = told.project, let number = told.number else { return nil }
            return .projectChanged(project, number)
        case "settings_changed": // not shown: the same
            guard let file = told.file, let version = told.version else { return nil }
            return .settingsChanged(file, version)
        default: return nil
        }
    }
}

/// A request that was stopped by the app itself: a sheet closed early, a pull let go, a task cancelled. It says so in
/// its own way, as a cancelled task or as a connection that was cancelled. That is no fault of the server: whoever
/// asked says nothing about it, and keeps what was there.
public enum Stopped {
    public static func was(_ error: any Error) -> Bool {
        error is CancellationError || (error as? URLError)?.code == .cancelled
    }
}
