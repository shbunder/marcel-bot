import AvatarKit
import MarcelCore
import PixelKit
import SwiftUI

/// The member's projects, as a sheet over the conversation on the iPhone: the list first, and a project's talk
/// opened from it, each with its own way back. As the side chats' sheet (`SideChatsSheet`).
struct ProjectsSheet: View {
    var projects: ProjectsModel
    var devices: DevicesModel?
    /// The project open over the list, if one is.
    @Binding var open: Project.ID?
    /// Back to the conversation.
    var close: () -> Void

    var body: some View {
        Group {
            if let project = projects.project(open) {
                ProjectSheet(project: project, projects: projects, devices: devices?.devices) { open = nil }
                    .transition(.move(edge: .trailing))
            } else {
                ProjectsList(projects: projects, open: { open = $0.id }, close: close)
                    .transition(.move(edge: .leading))
            }
        }
        .animation(.easeOut(duration: 0.25), value: open)
        // The list is up to date when it shows; the names of the Macs come with the devices.
        .task {
            await projects.reload()
            await devices?.load()
        }
    }
}

/// One project's talk in the sheet, with the project's name and the way back to the list.
struct ProjectSheet: View {
    var project: Project
    var projects: ProjectsModel
    var devices: [SignedInDevice]?
    var back: () -> Void
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        // A navigation stack that never pushes, for its bar (as `SideChatSheet`).
        NavigationStack {
            ProjectTalk(project: project, projects: projects, devices: devices)
                .navigationTitle(project.name)
                .inlineTitle()
                .toolbar {
                    ToolbarItem(placement: .barStart) {
                        Button(String(localized: "Back to projects", bundle: .module), systemImage: "chevron.backward",
                               action: back)
                    }
                }
        }
        .background(Neutral.background(scheme).color.ignoresSafeArea())
    }
}

/// The list of projects: each with its sidekick's animal, its name, who its sidekick is, and whether something waits.
struct ProjectsList: View {
    var projects: ProjectsModel
    var open: (Project) -> Void
    var close: () -> Void = {}
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        NavigationStack {
            content
                .navigationTitle(String(localized: "Projects", bundle: .module))
                .inlineTitle()
                .toolbar {
                    ToolbarItem(placement: .barEnd) { closeButton }
                }
        }
    }

    @ViewBuilder private var closeButton: some View {
        if #available(iOS 26.0, macOS 26.0, *) {
            Button(role: .close, action: close)
                .accessibilityLabel(String(localized: "Back to the conversation", bundle: .module))
        } else {
            Button(String(localized: "Back to the conversation", bundle: .module), systemImage: "xmark", action: close)
        }
    }

    private var content: some View {
        ScrollView {
            ProjectsListContent(projects: projects.projects, problem: projects.problem, open: open)
                .padding(.horizontal, FeedMetrics.inset)
                .padding(.top, 8)
        }
        .refreshable { await projects.reload() }
        .background(Neutral.background(scheme).color.ignoresSafeArea())
    }
}

/// What the list shows, with nothing behind it: the projects, or why there are none to show.
struct ProjectsListContent: View {
    var projects: [Project]
    /// Why the list could not be loaded; shown above what was loaded before.
    var problem: String?
    var open: (Project) -> Void
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if let problem { quiet(problem).padding(.bottom, 8) }
            ForEach(projects) { project in
                Button { open(project) } label: { ProjectRow(project: project) }
                    .buttonStyle(.plain)
                    .accessibilityHint(String(localized: "Opens the talk with its sidekick", bundle: .module))
            }
            if projects.isEmpty, problem == nil { quiet(Self.none) }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// For somebody without a project: what one is, and where it is made. No button: a project is made on the Mac.
    static var none: String {
        String(localized: """
            A project is one thing you work on, with a sidekick of its own that reads the folders you lend it from \
            your Mac. You make one in Marcel on your Mac.
            """, bundle: .module)
    }

    private func quiet(_ text: String) -> some View {
        Text(text)
            .font(.callout)
            .foregroundStyle(Neutral.quiet(scheme).color)
            .fixedSize(horizontal: false, vertical: true)
    }
}

/// One project in a list: its sidekick's animal with no colour behind it, then its name and what is to know of it.
struct ProjectRow: View {
    var project: Project
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        HStack(spacing: 12) {
            AvatarStillView(look: project.sidekick.assistant.look, box: 44)
                .frame(width: 44, height: 44)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(project.name).font(.body).foregroundStyle(Neutral.text(scheme).color)
                Text(Self.under(project)).font(.subheadline).foregroundStyle(Neutral.quiet(scheme).color)
            }
            .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
        }
        .padding(.vertical, 6)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }

    /// Who its sidekick is, and that something waits for a Mac when it does.
    static func under(_ project: Project) -> String {
        let with = String(localized: "With \(project.sidekick.assistant.name)", bundle: .module)
        return project.waiting.isEmpty ? with : with + " · " + String(localized: "something waits for a Mac", bundle: .module)
    }
}
