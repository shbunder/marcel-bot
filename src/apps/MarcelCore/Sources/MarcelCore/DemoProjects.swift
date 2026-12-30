import Foundation

/// Made-up projects for the demo, where no server is: a garden whose Mac is off, with something that waits, and the
/// taxes on a Mac that is on. Kept in memory; nothing is asked of anybody.
public actor DemoProjects: ProjectsClient {
    private var all: [Project]
    /// The Mac that is off, where the garden's folder is.
    public static let otherMac = "dev_imac" // not shown: an id

    public init(asked: Date = Date(timeIntervalSinceNow: -600)) {
        // not shown: the demo, here and below
        all = [
            Project(id: "prj_garden", name: "Garden", goal: "A new terrace before summer", // not shown: the demo
                    sidekick: Sidekick(name: "Moss", avatar: "frog", tone: "warm", model: "auto"), // not shown: the demo
                    // not shown: the demo
                    folders: [ProjectFolder(device: Self.otherMac, folder: "fld_garden", name: "Garden plans", on: false)],
                    // not shown: the demo
                    waiting: [Waiting(id: "wait_1", device: Self.otherMac, what: "Read the price of the sand in quote.txt",
                                      since: asked)]),
            Project(id: "prj_taxes", name: "Taxes 2026", // not shown: the demo
                    sidekick: Sidekick(name: "Abacus", avatar: "owl", tone: "plain", model: "auto"), // not shown: the demo
                    // not shown: the demo
                    folders: [ProjectFolder(device: "dev_mac1", folder: "fld_taxes", name: "Taxes 2026", on: true)]),
        ]
    }

    /// These projects, for a picture of something the two of the demo do not show.
    public init(projects: [Project]) { all = projects }

    public func projects() async throws -> [Project] { all }
    public func project(_ id: String) async throws -> Project? { all.first { $0.id == id } }

    public func takeAway(_ waiting: String, in project: String) async throws {
        guard let at = all.firstIndex(where: { $0.id == project }) else { return }
        all[at].waiting.removeAll { $0.id == waiting }
    }

    public func delete(_ project: String) async throws {
        all.removeAll { $0.id == project }
    }

    public func create(_ new: NewProject) async throws -> Project {
        let project = Project(id: "prj_" + String(all.count + 1), name: new.name, goal: new.goal, // not shown: an id
                              sidekick: new.sidekick,
                              folders: new.folders.map {
                                  ProjectFolder(device: $0.device, folder: $0.folder, name: $0.name, on: true)
                              })
        all.append(project)
        return project
    }

    /// What was said in a made-up project so far.
    public static func talk(of project: String, asked: Date = Date(timeIntervalSinceNow: -600)) -> [ChatMessage] {
        guard project == "prj_garden" else { return [] } // not shown: the demo
        return [
            // not shown: the demo
            ChatMessage(id: "p-1", author: .member, text: "How much are the stones in quote.txt?", time: asked),
            // not shown: the demo
            ChatMessage(id: "p-2", author: .marcel, text: "quote.txt says: Stones: 1,240 euros", time: asked,
                        work: Work(steps: ["read_file"], started: asked, finished: asked + 2)), // not shown: the demo
        ]
    }
}
