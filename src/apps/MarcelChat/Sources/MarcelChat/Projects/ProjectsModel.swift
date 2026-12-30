import MarcelCore
import Observation

extension Sidekick {
    /// The sidekick as the talk shows it: an assistant with its own name, tone and avatar.
    public var assistant: Assistant {
        Assistant(name: name.isEmpty ? Assistant.marcel.name : name, tone: tone.isEmpty ? Assistant.marcel.tone : tone,
                  avatar: avatar.isEmpty ? nil : avatar)
    }
}

/// The member's projects (docs/contract.md, "Projects"): the list, and the talk with each project's sidekick.
///
/// Each project has its own `ChatModel`, made once and kept while the app runs, as a side chat has. What the one
/// stream tells of a project is heard here (`heard`): the project is asked for again, and its conversation too, but
/// only while its talk is on screen. The server takes a device that was given a project's conversation as one that
/// showed it, and then sends that device no notification.
@MainActor
@Observable
public final class ProjectsModel {
    /// The list, in the server's order. Empty until the first load.
    public private(set) var projects: [Project] = []
    /// What the list says when something could not be done; nil when all is well.
    public private(set) var problem: String?
    /// The project whose talk is on screen now.
    public private(set) var showing: Project.ID?
    /// The server no longer knows this device's sign-in.
    public private(set) var signedOut = false

    @ObservationIgnored private let client: any ProjectsClient
    @ObservationIgnored private let makeChat: (Project) -> ChatModel
    @ObservationIgnored private var open: [String: ChatModel] = [:]
    /// How often each project came from the server: a line that was taken out is not put back into a newer one.
    @ObservationIgnored private var versions: [Project.ID: Int] = [:]
    /// Why the last "Cancel" in a project did not work, and which line it was about, to say by that line.
    private var cancelProblems: [Project.ID: (waiting: Waiting.ID, sentence: String)] = [:]
    /// Why the last "Delete this project…" did not work, to say by that button.
    private var deleteProblems: [Project.ID: String] = [:]
    /// The projects that are being deleted now.
    public private(set) var deleting: Set<Project.ID> = []

    /// `makeChat` makes the talk of one project, with its own transport to the server.
    public init(client: any ProjectsClient, makeChat: @escaping (Project) -> ChatModel) {
        self.client = client
        self.makeChat = makeChat
    }

    /// Loads the list. A failure keeps the list as it was and says why. A project that is not in the list is gone.
    public func reload() async {
        do {
            let listed = try await client.projects()
            projects = listed
            for project in listed {
                versions[project.id, default: 0] += 1
                forgetWhatNoLongerWaits(in: project)
            }
            for id in open.keys where !listed.contains(where: { $0.id == id }) { gone(id) }
            if let showing, !listed.contains(where: { $0.id == showing }) { self.showing = nil }
            problem = nil
        } catch {
            say(error)
        }
    }

    /// What the one stream told. Opened: the list is asked for again. A project changed: that project is.
    public func heard(_ event: LiveEvent) {
        switch event {
        case .opened: Task { await reload() }
        case .projectChanged(let id, _): Task { await changed(id) }
        case .changed, .settingsChanged: break
        }
    }

    /// The project as it is now: changed in its place, new at the end, or gone. Its conversation is loaded again only
    /// while its talk is on screen.
    func changed(_ id: String) async {
        do {
            guard let now = try await client.project(id) else {
                projects.removeAll { $0.id == id }
                gone(id)
                return
            }
            took(now)
            if showing == id, let chat = open[id] { await chat.reload() }
        } catch {
            say(error)
        }
    }

    /// The talk with one project's sidekick, the same one every time it is asked for.
    public func chat(_ project: Project) -> ChatModel {
        if let model = open[project.id] { return model }
        let model = makeChat(project)
        open[project.id] = model
        return model
    }

    /// The project by its id, as it is now.
    public func project(_ id: Project.ID?) -> Project? { projects.first { $0.id == id } }

    /// Which project's talk is on screen: nil when none is. Only that one's conversation is asked for.
    public func show(_ id: Project.ID?) {
        showing = id
    }

    /// Cancels something that waits for a Mac: gone from the list at once. When the server did not take it away, the
    /// project is asked for again, since the work may have been done meanwhile. Only when that fails too, and no
    /// newer version of the project came in meanwhile, is the line put back, with the reason by it.
    public func takeAway(_ waiting: Waiting, in project: Project) async {
        guard let at = projects.firstIndex(where: { $0.id == project.id }),
              let place = projects[at].waiting.firstIndex(of: waiting) else { return }
        projects[at].waiting.remove(at: place)
        cancelProblems[project.id] = nil
        let version = versions[project.id, default: 0]
        do {
            try await client.takeAway(waiting.id, in: project.id)
        } catch {
            if Stopped.was(error) { return await asItIsNow(project.id) }
            let known = (error as? ProjectsError) ?? .outOfReach
            if known == .signedOut { signedOut = true }
            // What the server has now is what counts.
            if let now = try? await client.project(project.id) {
                took(now)
                // Still waiting there: the cancel did not work, and the member is told.
                if now.waiting.contains(where: { $0.id == waiting.id }) {
                    cancelProblems[project.id] = (waiting.id, known.sentence)
                }
                return
            }
            // The server did not say: as it was, unless something newer came in meanwhile.
            if versions[project.id, default: 0] == version,
               let again = projects.firstIndex(where: { $0.id == project.id }),
               !projects[again].waiting.contains(where: { $0.id == waiting.id }) {
                projects[again].waiting.insert(waiting, at: min(place, projects[again].waiting.count))
            }
            cancelProblems[project.id] = (waiting.id, known.sentence)
        }
    }

    /// Why the last "Cancel" in this project did not work; nil when it did, or none was tried.
    public func cancelProblem(_ project: Project.ID) -> String? { cancelProblems[project]?.sentence }

    /// A project as the server has it now: changed in its place, or new at the end.
    private func took(_ now: Project) {
        versions[now.id, default: 0] += 1
        forgetWhatNoLongerWaits(in: now)
        if let at = projects.firstIndex(where: { $0.id == now.id }) { projects[at] = now } else { projects.append(now) }
    }

    /// The sentence about a Cancel that failed is about one line. When a newer version of the project no longer has
    /// that line, the work was done or it was taken away elsewhere, and there is nothing left to say.
    private func forgetWhatNoLongerWaits(in project: Project) {
        guard let said = cancelProblems[project.id], !project.waiting.contains(where: { $0.id == said.waiting })
        else { return }
        cancelProblems[project.id] = nil
    }

    /// After a request that was stopped: the project as the server has it, when it says.
    private func asItIsNow(_ id: Project.ID) async {
        if let now = try? await client.project(id) { took(now) }
    }

    /// Makes a project. Made, it is in the list at once, at its end; not made, the reason comes back and nothing here
    /// changes.
    public func create(_ new: NewProject) async -> Result<Project, ProjectsError> {
        do {
            let project = try await client.create(new)
            took(project)
            return .success(project)
        } catch {
            let known = (error as? ProjectsError) ?? .outOfReach
            if known == .signedOut { signedOut = true }
            return .failure(known)
        }
    }

    /// Deletes a project, with its talk and what waits in it. True when it is gone: out of the list at once. False
    /// when it is not: the project stays, and the reason is kept for its page. A second press meanwhile does nothing.
    public func delete(_ id: Project.ID) async -> Bool {
        guard !deleting.contains(id) else { return false }
        deleting.insert(id)
        defer { deleting.remove(id) }
        deleteProblems[id] = nil
        do {
            try await client.delete(id)
        } catch {
            // A request the app itself stopped: nothing is said. Whether it is gone, the list tells when it loads.
            if Stopped.was(error) { return false }
            let known = (error as? ProjectsError) ?? .outOfReach
            if known == .signedOut { signedOut = true }
            deleteProblems[id] = known.sentence
            return false
        }
        projects.removeAll { $0.id == id }
        versions[id] = nil
        gone(id)
        return true
    }

    /// Why the last "Delete this project…" did not work; nil when it did, or none was tried.
    public func deleteProblem(_ project: Project.ID) -> String? { deleteProblems[project] }

    /// The device is signed out: the talks that are open forget what they kept unsent, as the conversation does.
    func forget() {
        for model in open.values { model.forgetEverything() }
    }

    /// The app is in front again: the talk that is on screen catches up.
    public func cameBack() async {
        if let showing, let chat = open[showing] { await chat.cameBack() }
    }

    private func gone(_ id: String) {
        cancelProblems[id] = nil
        deleteProblems[id] = nil
        open[id]?.forgetEverything()
        open[id] = nil
        if showing == id { showing = nil }
    }

    private func say(_ error: Error) {
        // A request the app itself stopped is no fault of the server: nothing is said, and what was there stays.
        if Stopped.was(error) { return }
        let known = (error as? ProjectsError) ?? .outOfReach
        if known == .signedOut { signedOut = true }
        problem = known.sentence
    }
}
