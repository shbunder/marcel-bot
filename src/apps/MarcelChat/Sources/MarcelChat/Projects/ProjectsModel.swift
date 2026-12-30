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
        case .changed: break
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
            if let at = projects.firstIndex(where: { $0.id == id }) { projects[at] = now } else { projects.append(now) }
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

    /// Takes away something that waits for a Mac: gone from the list at once, and put back with the reason when the
    /// server did not take it away.
    public func takeAway(_ waiting: Waiting, in project: Project) async {
        guard let at = projects.firstIndex(where: { $0.id == project.id }),
              let place = projects[at].waiting.firstIndex(of: waiting) else { return }
        projects[at].waiting.remove(at: place)
        do {
            try await client.takeAway(waiting.id, in: project.id)
            problem = nil
        } catch {
            if let again = projects.firstIndex(where: { $0.id == project.id }),
               !projects[again].waiting.contains(waiting) {
                projects[again].waiting.insert(waiting, at: min(place, projects[again].waiting.count))
            }
            say(error)
        }
    }

    /// Makes a project. Made, it is in the list at once, at its end; not made, the reason comes back and nothing here
    /// changes.
    public func create(_ new: NewProject) async -> Result<Project, ProjectsError> {
        do {
            let project = try await client.create(new)
            if !projects.contains(where: { $0.id == project.id }) { projects.append(project) }
            return .success(project)
        } catch {
            let known = (error as? ProjectsError) ?? .outOfReach
            if known == .signedOut { signedOut = true }
            return .failure(known)
        }
    }

    /// The device is signed out: the talks that are open forget what they kept unsent, as the conversation does.
    func forget() {
        for model in open.values { model.forgetEverything() }
    }

    /// The app is in front again: the talk that is on screen catches up.
    public func cameBack() async {
        if let showing, let chat = open[showing] { await chat.cameBack() }
    }

    private func gone(_ id: String) {
        open[id]?.forgetEverything()
        open[id] = nil
        if showing == id { showing = nil }
    }

    private func say(_ error: Error) {
        let known = (error as? ProjectsError) ?? .outOfReach
        if known == .signedOut { signedOut = true }
        problem = known.sentence
    }
}
