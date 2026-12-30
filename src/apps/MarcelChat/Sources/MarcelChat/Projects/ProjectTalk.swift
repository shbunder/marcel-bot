import AvatarKit
import MarcelCore
import PixelKit
import SwiftUI

/// The talk with a project's sidekick (docs/contract.md, "Projects"): the sidekick on top, what it reads and what
/// waits for a Mac under it, then the messages and the message box. The iPhone shows it in the projects sheet, the
/// Mac in its talk.
///
/// The project's conversation is asked for while this is on screen, and not otherwise: the server takes a device
/// that was given it as one that showed it.
public struct ProjectTalk: View {
    var project: Project
    var projects: ProjectsModel
    /// The member's devices, for the name of the Mac a folder is on. Nil until they are known.
    var devices: [SignedInDevice]?
    /// Whether the folders and what waits stand under the sidekick. Not where the same stands beside the talk, as on
    /// the Mac while the project's own page is open: "Cancel" is then on the screen once.
    var showsNotes: Bool
    @FocusState private var typing: Bool
    @Environment(\.colorScheme) private var scheme

    public init(project: Project, projects: ProjectsModel, devices: [SignedInDevice]? = nil, showsNotes: Bool = true) {
        self.project = project
        self.projects = projects
        self.devices = devices
        self.showsNotes = showsNotes
    }

    public var body: some View {
        let chat = projects.chat(project)
        // A project's talk takes words only: no photo or file in a message, in the first version.
        ConversationView(model: chat, typing: $typing, attaches: false)
            .safeAreaInset(edge: .top, spacing: 0) {
                VStack(spacing: 0) {
                    ChatAvatarButton(name: chat.assistantName, avatar: chat.avatar, word: chat.statusWord)
                    if showsNotes {
                        ProjectNotes(project: project, devices: devices, problem: projects.cancelProblem(project.id)) { waiting in
                            Task { await projects.takeAway(waiting, in: project) }
                        }
                        // A project that opens starts with its lines folded again.
                        .id(project.id)
                    }
                }
                .background(Neutral.background(scheme).color)
            }
            .background(Neutral.background(scheme).color.ignoresSafeArea())
            // The sidekick's own look, and its colours, for as long as its talk shows.
            .memberAvatar(project.sidekick.assistant.look)
            .task(id: project.id) {
                projects.show(project.id)
                await chat.reload()
            }
            .onDisappear { if projects.showing == project.id { projects.show(nil) } }
    }
}

/// Under the sidekick: the folders it reads, with whether their Mac is on, and what waits for a Mac that is off, each
/// with the button that cancels it. Two lines at most, so the talk keeps its room; "And 3 more" opens the rest.
public struct ProjectNotes: View {
    var project: Project
    var devices: [SignedInDevice]?
    /// Why the last "Cancel" did not work; said under the lines, where the line came back.
    var problem: String?
    var cancel: (Waiting) -> Void
    /// Whether every line shows. The tests draw it open.
    @State var showsAll = false
    @Environment(\.colorScheme) private var scheme
    @Environment(\.dynamicTypeSize) private var textSize
    /// The room for a line's sign grows with the text.
    @ScaledMetric(relativeTo: .footnote) private var sign: CGFloat = 18

    /// How many lines show before "And … more".
    static let most = 2

    /// One line: a folder, or something that waits.
    enum Line: Identifiable, Equatable {
        case folder(ProjectFolder)
        case waiting(Waiting)

        var id: String {
            switch self {
            case .folder(let folder): "folder " + folder.id // not shown: an id
            case .waiting(let waiting): "waiting " + waiting.id // not shown: an id
            }
        }
    }

    /// Every line there is: the folders first, then what waits.
    static func lines(of project: Project) -> [Line] {
        project.folders.map(Line.folder) + project.waiting.map(Line.waiting)
    }

    /// The lines that show, and how many more there are.
    static func shown(of project: Project, all: Bool) -> (lines: [Line], more: Int) {
        let lines = lines(of: project)
        if all || lines.count <= most { return (lines, 0) }
        return (Array(lines.prefix(most)), lines.count - most)
    }

    public var body: some View {
        let shown = Self.shown(of: project, all: showsAll)
        VStack(alignment: .leading, spacing: 6) {
            if project.folders.isEmpty { note("folder", Self.noFolder) }
            ForEach(shown.lines) { line in
                switch line {
                case .folder(let folder): note("folder", Self.says(folder, on: Self.mac(folder.device, devices)))
                case .waiting(let waiting): waits(waiting)
                }
            }
            if shown.more > 0 {
                fold(String(localized: "And \(shown.more) more", bundle: .module)) { showsAll = true }
            } else if showsAll, Self.lines(of: project).count > Self.most {
                fold(String(localized: "Show fewer", bundle: .module)) { showsAll = false }
            }
            if let problem {
                Text(problem)
                    .font(.footnote)
                    .foregroundStyle(Neutral.text(scheme).color)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.leading, sign + 6)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        // The margins of the messages under it.
        .padding(.horizontal, FeedMetrics.inset)
        .padding(.vertical, 8)
    }

    /// What waits, with "Cancel" beside it, or under it where the text is very large.
    @ViewBuilder private func waits(_ waiting: Waiting) -> some View {
        let text = Self.says(waiting, in: project, devices)
        if textSize.isAccessibilitySize {
            VStack(alignment: .leading, spacing: 2) {
                note("clock", text)
                cancelButton(waiting).padding(.leading, sign + 6)
            }
        } else {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                note("clock", text)
                Spacer(minLength: 4)
                cancelButton(waiting)
            }
        }
    }

    /// Nothing asks for a second yes: nothing is lost but the question.
    private func cancelButton(_ waiting: Waiting) -> some View {
        Button(String(localized: "Cancel", bundle: .module)) { cancel(waiting) }
            .buttonStyle(.plain)
            .font(.footnote.weight(.semibold))
            .foregroundStyle(Neutral.text(scheme).color)
            .frame(minHeight: 28)
            .accessibilityLabel(String(localized: "Cancel: \(waiting.what)", bundle: .module))
    }

    private func fold(_ title: String, _ action: @escaping () -> Void) -> some View {
        Button(title, action: action)
            .buttonStyle(.plain)
            .font(.footnote.weight(.semibold))
            .foregroundStyle(Neutral.quiet(scheme).color)
            .padding(.leading, sign + 6)
            .frame(minHeight: 28)
    }

    private func note(_ symbol: String, _ text: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            Image(systemName: symbol)
                .font(.footnote)
                .foregroundStyle(Neutral.quiet(scheme).color)
                .frame(width: sign)
                .accessibilityHidden(true)
            Text(text)
                .font(.footnote)
                .foregroundStyle(Neutral.quiet(scheme).color)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    static var noFolder: String {
        String(localized: "No folder is lent to this project. Lend one in Marcel on your Mac.", bundle: .module)
    }

    /// The Mac's name as the member gave it; "this Mac" for the one they are looking at; "a Mac" while the devices
    /// are not known, or for one that is not listed.
    public static func mac(_ device: String, _ devices: [SignedInDevice]?) -> String {
        guard let known = devices?.first(where: { $0.id == device }) else {
            return String(localized: "a Mac", bundle: .module)
        }
        return known.thisOne ? String(localized: "this Mac", bundle: .module) : known.name
    }

    static func says(_ folder: ProjectFolder, on mac: String) -> String {
        folder.on
            ? String(localized: "Reads “\(folder.name)” on \(mac).", bundle: .module)
            : String(localized: "“\(folder.name)” is on \(mac), which is off now.", bundle: .module)
    }

    /// What waits. The Mac it waits for is named only when the project's folders are on more than one Mac: with one,
    /// the folder's own line says which Mac is off.
    static func says(_ waiting: Waiting, in project: Project, _ devices: [SignedInDevice]?) -> String {
        guard Set(project.folders.map(\.device)).count > 1 else {
            return String(localized: "Waits: \(waiting.what)", bundle: .module)
        }
        return String(localized: "Waits for \(mac(waiting.device, devices)): \(waiting.what)", bundle: .module)
    }
}
