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
    @FocusState private var typing: Bool
    @Environment(\.colorScheme) private var scheme

    public init(project: Project, projects: ProjectsModel, devices: [SignedInDevice]? = nil) {
        self.project = project
        self.projects = projects
        self.devices = devices
    }

    public var body: some View {
        let chat = projects.chat(project)
        // A project's talk takes words only: no photo or file in a message, in the first version.
        ConversationView(model: chat, typing: $typing, attaches: false)
            .safeAreaInset(edge: .top, spacing: 0) {
                VStack(spacing: 0) {
                    ChatAvatarButton(name: chat.assistantName, avatar: chat.avatar, word: chat.statusWord)
                    ProjectNotes(project: project, devices: devices) { waiting in
                        Task { await projects.takeAway(waiting, in: project) }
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
/// with the button that takes it away.
struct ProjectNotes: View {
    var project: Project
    var devices: [SignedInDevice]?
    var takeAway: (Waiting) -> Void
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if project.folders.isEmpty {
                note("folder", Self.noFolder)
            }
            ForEach(project.folders) { folder in
                note(folder.on ? "folder" : "folder.badge.questionmark", Self.says(folder, on: Self.mac(folder.device, devices)))
            }
            ForEach(project.waiting) { waiting in
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    note("clock", Self.says(waiting, for: Self.mac(waiting.device, devices)))
                    Spacer(minLength: 4)
                    Button(String(localized: "Take away", bundle: .module)) { takeAway(waiting) }
                        .buttonStyle(.plain)
                        .font(.footnote.weight(.semibold))
                        .foregroundStyle(Neutral.text(scheme).color)
                        .frame(minHeight: 28)
                        .accessibilityLabel(String(localized: "Take away: \(waiting.what)", bundle: .module))
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, PixelMetrics.steps(3))
        .padding(.vertical, 8)
    }

    private func note(_ symbol: String, _ text: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            Image(systemName: symbol)
                .font(.footnote)
                .foregroundStyle(Neutral.quiet(scheme).color)
                .frame(width: 18)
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

    /// The Mac's name as the member gave it; "a Mac" while the devices are not known, or for one that is not listed.
    static func mac(_ device: String, _ devices: [SignedInDevice]?) -> String {
        devices?.first { $0.id == device }?.name ?? String(localized: "a Mac", bundle: .module)
    }

    static func says(_ folder: ProjectFolder, on mac: String) -> String {
        folder.on
            ? String(localized: "Reads “\(folder.name)” on \(mac).", bundle: .module)
            : String(localized: "“\(folder.name)” is on \(mac), which is off now.", bundle: .module)
    }

    static func says(_ waiting: Waiting, for mac: String) -> String {
        String(localized: "Waits for \(mac): \(waiting.what)", bundle: .module)
    }
}
