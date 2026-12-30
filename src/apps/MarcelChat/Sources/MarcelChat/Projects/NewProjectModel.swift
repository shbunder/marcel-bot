import AvatarKit
import MarcelCore
import Observation

/// A project while the member makes it (docs/contract.md, `POST /projects`): its name and what it is for, its
/// sidekick's animal and name, and the folders of this Mac it may read.
///
/// The sidekick is ready before anything is chosen: an animal no other bot of the member has, with a name of its own.
/// What was typed stays until the project is made, whatever the server says. Pressing twice makes one project.
@MainActor
@Observable
public final class NewProjectModel {
    /// A folder this Mac lends, as the form offers it.
    public struct Folder: Equatable, Sendable, Identifiable {
        public var id: String
        public var name: String
        /// Where it is on this Mac, as the member reads it.
        public var place: String

        public init(id: String, name: String, place: String) {
            self.id = id
            self.name = name
            self.place = place
        }
    }

    public var name = ""
    public var goal = ""
    public var sidekickName: String {
        didSet { if sidekickName != Self.readyName(for: avatar) { typedAName = true } }
    }
    public private(set) var avatar: AvatarLook
    /// The folders this Mac lends now.
    public private(set) var folders: [Folder] = []
    /// Which of them this project may read. None is allowed.
    public private(set) var chosen: Set<String> = []
    /// Why it was not made, in one sentence.
    public private(set) var problem: String?
    public private(set) var isMaking = false
    /// The project, once it is made: the form makes it once.
    public private(set) var made: Project?

    @ObservationIgnored private let projects: ProjectsModel
    /// This Mac, as the server knows it.
    @ObservationIgnored private let mac: String
    /// How the sidekick talks: as the member's own Marcel does.
    @ObservationIgnored private let tone: String
    @ObservationIgnored private var typedAName = false
    /// This form's own word for the project it makes, the same on every try: a try whose answer got lost then gives
    /// the project made then, not a second one (docs/contract.md, "The same request twice").
    @ObservationIgnored private let request = NewProject.newRequest()

    /// `taken`: the avatars the member's Marcel and their other sidekicks have, so that a new one starts with another.
    public init(projects: ProjectsModel, mac: String, tone: String, taken: [String] = []) {
        self.projects = projects
        self.mac = mac
        self.tone = tone
        let ready = Self.ready(taken: taken)
        avatar = ready
        sidekickName = Self.readyName(for: ready)
    }

    public var trimmedName: String { name.trimmingCharacters(in: .whitespacesAndNewlines) }

    /// A project needs a name, and is made once.
    public var canMake: Bool { !trimmedName.isEmpty && !isMaking && made == nil }

    /// What Return does in the form.
    public enum Return: Equatable, Sendable {
        /// There is no name yet: the cursor goes to it.
        case goesToTheName
        case makes
        /// The project is being made, or was made.
        case nothing
    }

    public func returnPressed() -> Return {
        if isMaking || made != nil { return .nothing }
        return trimmedName.isEmpty ? .goesToTheName : .makes
    }

    /// Another animal. Its ready name comes with it, unless the member typed a name of their own.
    public func choose(_ look: AvatarLook) {
        let followed = !typedAName
        avatar = look
        if followed {
            sidekickName = Self.readyName(for: look)
            typedAName = false
        }
    }

    /// The folders this Mac lends now. One that is no longer lent is no longer chosen.
    public func offer(_ lent: [Folder]) {
        folders = lent
        chosen.formIntersection(lent.map(\.id))
    }

    /// A folder the member chose right here was lent: it is offered with the others, and ticked.
    public func lent(_ folder: Folder, among lent: [Folder]) {
        offer(lent)
        if lent.contains(where: { $0.id == folder.id }) { chosen.insert(folder.id) }
    }

    public func toggle(_ folder: String) {
        guard folders.contains(where: { $0.id == folder }) else { return }
        if chosen.contains(folder) { chosen.remove(folder) } else { chosen.insert(folder) }
    }

    /// Makes the project. Nil when it was not made: the sentence says why, and everything typed is still there. A
    /// second press while the first is under way, or after it was made, makes nothing.
    public func make() async -> Project? {
        guard canMake else { return nil }
        isMaking = true
        defer { isMaking = false }
        let typed = sidekickName.trimmingCharacters(in: .whitespacesAndNewlines)
        let new = NewProject(
            name: trimmedName, goal: goal.trimmingCharacters(in: .whitespacesAndNewlines),
            sidekick: Sidekick(name: typed.isEmpty ? Self.readyName(for: avatar) : typed, avatar: avatar.code,
                               tone: tone, model: "auto"), // not shown: the server's word for its own choice
            folders: folders.filter { chosen.contains($0.id) }.map {
                NewProject.Folder(device: mac, folder: $0.id, name: $0.name)
            },
            request: request)
        switch await projects.create(new) {
        case .success(let project):
            made = project
            problem = nil
            return project
        case .failure(let why):
            problem = why.sentence
            return nil
        }
    }

    // MARK: The ready choice

    /// The first animal that no other bot of the member has; the first of all when each is taken.
    static func ready(taken: [String]) -> AvatarLook {
        let all = Array(AvatarLook.readyMade.joined())
        // Not Marcel's usual first choices: a sidekick starts further down the rows.
        let order = all.dropFirst(5) + all.prefix(5)
        return order.first { !taken.contains($0.code) } ?? order.first ?? .standIn
    }

    /// A name for each of the fifteen, for a sidekick that has none yet. Names, never translated.
    static func readyName(for look: AvatarLook) -> String {
        // not shown: names, never translated
        let names = ["giraffe": "Twig", "elephant": "Tembo", "rhino": "Ridge", "lion": "Ember", "tiger": "Stripe",
                     // not shown: names, never translated
                     "duck": "Puddle", "frog": "Moss", "axolotl": "Coral", "crocodile": "Reed", "narwhal": "Tusk",
                     // not shown: names, never translated
                     "hedgehog": "Bramble", "raccoon": "Bandit", "owl": "Abacus", "bat": "Dusk", "unicorn": "Comet"]
        return names[look.code] ?? "Sidekick" // not shown: a name, never translated
    }
}
