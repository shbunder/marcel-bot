import AvatarKit
import Foundation
import MarcelCore
import Observation

/// One place in the strip at the left: Marcel, and later one for each project, with its sidekick's avatar.
public struct Place: Identifiable, Equatable, Sendable {
    public let id: String
    public var name: String
    /// A ready-made avatar or one of the member's own: the strip draws either.
    public var avatar: AvatarLook

    public init(id: String, name: String, avatar: AvatarLook) {
        self.id = id
        self.name = name
        self.avatar = avatar
    }

    /// Marcel's own place, always the first.
    public static func marcel(name: String, avatar: AvatarLook = .standIn) -> Place {
        Place(id: "marcel", name: name, avatar: avatar) // not shown: an id
    }
}

/// One line of a place's list. What it opens shows in the middle.
public enum Page: String, CaseIterable, Identifiable, Sendable {
    case thisMac
    /// The folders of this Mac that Marcel may read. Only while this Mac is signed in.
    case lentFolders
    /// The member's signed-in devices, and letting a new one in. Only while this Mac is signed in.
    case devices
    /// The member's own settings. Only while this Mac is signed in.
    case settings
    /// A project's own page: its goal, the folders lent to it, and what waits for a Mac.
    case about
    /// Making a project.
    case newProject

    public var id: String { rawValue }

    public var title: String {
        switch self {
        case .thisMac: String(localized: "This Mac", bundle: .module)
        case .lentFolders: String(localized: "Lent folders", bundle: .module)
        case .devices: String(localized: "Devices", bundle: .module)
        case .settings: String(localized: "Settings", bundle: .module)
        case .about: String(localized: "About", bundle: .module)
        case .newProject: String(localized: "New project", bundle: .module)
        }
    }
}

/// What the window remembers between two launches: which parts were folded away.
public protocol WindowMemory: Sendable {
    func remembered(_ key: String) -> Bool?
    func remember(_ value: Bool, _ key: String)
}

/// The app's own settings on this Mac.
public struct DefaultsWindowMemory: WindowMemory, @unchecked Sendable {
    private let defaults: UserDefaults

    public init(defaults: UserDefaults = .standard) { self.defaults = defaults }

    public func remembered(_ key: String) -> Bool? { defaults.object(forKey: key) as? Bool }
    public func remember(_ value: Bool, _ key: String) { defaults.set(value, forKey: key) }
}

/// The window: the places in the strip, the one chosen, the lines of its list, and which parts are folded away.
/// The strip holds only places that work. Today that is Marcel.
@MainActor
@Observable
public final class WindowModel {
    public private(set) var places: [Place]
    public private(set) var chosen: Place.ID
    public private(set) var page: Page
    /// The list, between the strip and the middle. ⌘B folds it away.
    public private(set) var showsList: Bool
    /// The talk, at the right. ⌥⌘B folds it away.
    public private(set) var showsTalk: Bool

    /// The words in the field on top that finds a setting (⌘K). While there are any, what was found is in the middle.
    public var finding = ""
    /// Whether the middle shows what the field on top found.
    public var isFinding: Bool { signedIn && !finding.trimmingCharacters(in: .whitespaces).isEmpty }

    private let memory: any WindowMemory
    static let listKey = "MarcelWindowShowsList" // not shown: a settings key
    static let talkKey = "MarcelWindowShowsTalk" // not shown: a settings key

    public init(marcel: Place, memory: any WindowMemory = DefaultsWindowMemory()) {
        places = [marcel]
        chosen = marcel.id
        page = .thisMac
        self.memory = memory
        showsList = memory.remembered(Self.listKey) ?? true
        showsTalk = memory.remembered(Self.talkKey) ?? true
    }

    /// The window of the app: Marcel in the strip, and what was folded away the last time.
    public convenience init() {
        self.init(marcel: .marcel(name: Assistant.marcel.name))
    }

    /// The place whose list and talk show.
    public var place: Place { places.first { $0.id == chosen } ?? places[0] }

    /// Whether this Mac is signed in: a Mac that is not has nothing but itself to show.
    public var signedIn = false {
        didSet {
            // A Mac that is signed out has no projects to show, and makes none.
            if !signedIn {
                making = false
                show([])
            }
            if !pages.contains(page) { page = pages[0] }
            if !signedIn {
                lettingIn = false
                finding = ""
            }
        }
    }
    /// On the page of the devices: whether a new device is being let in, in place of the list.
    public var lettingIn = false

    /// Whether the member is making a project: the plus of the strip is chosen, and no place is.
    public private(set) var making = false

    /// The plus under the places: a project is being made. Only while this Mac is signed in.
    public func startProject() {
        guard signedIn else { return }
        finding = ""
        making = true
        page = .newProject
        lettingIn = false
    }

    /// The project was made: it is in the strip, and chosen.
    public func made(_ project: Place, among projects: [Place]) {
        making = false
        show(projects.contains(where: { $0.id == project.id }) ? projects : projects + [project])
        choose(project.id)
    }

    /// The lines of the chosen place's list: Marcel's own, a project's, or the one of a project being made.
    public var pages: [Page] {
        if making { return [.newProject] }
        if chosen != places[0].id { return [.about] }
        return signedIn ? [.thisMac, .lentFolders, .devices, .settings] : [.thisMac]
    }

    /// Whether the chosen place is a project, and not Marcel or a project being made.
    public var showsAProject: Bool { !making && chosen != places[0].id }

    /// The member's projects, each a place in the strip after Marcel, with its sidekick's avatar. A project that is
    /// gone leaves the strip; when it was the chosen one, Marcel is.
    public func show(_ projects: [Place]) {
        let now = [places[0]] + projects.filter { $0.id != places[0].id }
        guard now != places else { return }
        places = now
        if !places.contains(where: { $0.id == chosen }) {
            let wasMaking = making
            choose(places[0].id)
            // A project that went away elsewhere does not take the member out of the one they are making.
            if wasMaking { startProject() }
        }
    }

    /// Chooses a place of the strip. One that is not there changes nothing.
    public func choose(_ id: Place.ID) {
        guard places.contains(where: { $0.id == id }) else { return }
        finding = ""
        chosen = id
        // What was typed for a new project stays until it is made; the member is only somewhere else now.
        making = false
        if !pages.contains(page) { page = pages[0] }
        lettingIn = false
    }

    public func open(_ page: Page) {
        guard pages.contains(page) else { return }
        finding = ""
        self.page = page
        lettingIn = false
    }

    public func foldList() {
        showsList.toggle()
        memory.remember(showsList, Self.listKey)
    }

    public func foldTalk() {
        showsTalk.toggle()
        memory.remember(showsTalk, Self.talkKey)
    }
}
