import MarcelChat
import MarcelCore
import PixelKit
import SwiftUI

/// A project's own page, in the middle: what it is for, who its sidekick is, the folders lent to it with whether
/// their Mac is on, and what waits for a Mac. The talk with the sidekick is at the right.
struct ProjectPage: View {
    var project: Project
    var projects: ProjectsModel
    var devices: [SignedInDevice]?
    /// The settings of this project, in its own file; nil where the page is shown without them.
    var settings: SettingsModel?

    private var file: String { SettingsModel.file(ofProject: project.id) }

    var body: some View {
        ScrollView {
            ProjectPageContent(project: project, devices: devices, settings: settings,
                               problem: projects.cancelProblem(project.id) ?? projects.problem,
                               deleteProblem: projects.deleteProblem(project.id),
                               isDeleting: projects.deleting.contains(project.id),
                               delete: { Task { _ = await projects.delete(project.id) } },
                               cancel: { waiting in Task { await projects.takeAway(waiting, in: project) } })
            .padding(28)
            .frame(maxWidth: 520, alignment: .leading)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .task(id: project.id) { await settings?.open(file) }
    }
}

/// What the page shows, with nothing behind it: the tests draw it as it is.
struct ProjectPageContent: View {
    var project: Project
    var devices: [SignedInDevice]?
    /// The project's settings, to change here: its name, its goal and its sidekick's name, tone and model.
    var settings: SettingsModel?
    var problem: String?
    /// Why the last "Delete this project…" did not work.
    var deleteProblem: String?
    var isDeleting = false
    /// Deletes the project, after the one question. Nil: the page has no such button.
    var delete: (() -> Void)?
    var cancel: (Waiting) -> Void
    @Environment(\.colorScheme) private var scheme
    @State private var confirming = false

    var body: some View {
        VStack(alignment: .leading, spacing: 24) {
            ScreenHeader(title: project.name, subtitle: Self.with(project.sidekick))
            if let problem { WarningBox(text: problem) }
            // One value, one place: with the project's settings on the page, the goal stands there, to change.
            if !project.goal.isEmpty, !showsSettings {
                part(String(localized: "What it is for", bundle: .module)) {
                    Text(project.goal)
                        .foregroundStyle(WindowLook.text(scheme))
                        .fixedSize(horizontal: false, vertical: true)
                        .textSelection(.enabled)
                }
            }
            part(String(localized: "Folders", bundle: .module)) {
                if project.folders.isEmpty {
                    Text("No folder is lent to this project.", bundle: .module).foregroundStyle(WindowLook.quiet(scheme))
                } else {
                    RowCard(items: project.folders) { folder in
                        row("folder", folder.name, Self.where_(folder, devices))
                    }
                }
            }
            if !project.waiting.isEmpty {
                part(String(localized: "Waiting for a Mac", bundle: .module)) {
                    RowCard(items: project.waiting) { waiting in
                        HStack(spacing: 12) {
                            row("clock", waiting.what, Self.waits(waiting, devices))
                            Button(String(localized: "Cancel", bundle: .module)) { cancel(waiting) }
                                .buttonStyle(.plain)
                                .foregroundStyle(WindowLook.text(scheme))
                                .padding(.horizontal, 14)
                                .frame(minHeight: 30)
                                .background(WindowLook.sheet(scheme), in: Capsule())
                                .padding(.trailing, 16)
                                .accessibilityLabel(String(localized: "Cancel: \(waiting.what)", bundle: .module))
                        }
                    }
                }
            }
            if let settings, showsSettings {
                part(String(localized: "Settings", bundle: .module)) {
                    SettingsFileContent(name: SettingsModel.file(ofProject: project.id), model: settings)
                }
            }
            if let delete { deleting(delete) }
        }
    }

    /// The last thing on the page: "Delete this project…", and the one question before it is done.
    private func deleting(_ delete: @escaping () -> Void) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            if let deleteProblem { WarningBox(text: deleteProblem) }
            Button(String(localized: "Delete this project…", bundle: .module)) { confirming = true }
                .buttonStyle(.plain)
                .foregroundStyle(WindowLook.text(scheme))
                .padding(.horizontal, 16)
                .frame(minHeight: 36)
                .background(Neutral.field(scheme).color, in: Capsule())
                .opacity(isDeleting ? 0.5 : 1)
                .disabled(isDeleting)
                .confirmationDialog(Self.asks(project), isPresented: $confirming, titleVisibility: .visible) {
                    Button(String(localized: "Delete the project", bundle: .module), role: .destructive, action: delete)
                } message: {
                    Text(Self.whatGoes(project))
                }
        }
    }

    static func asks(_ project: Project) -> String {
        String(localized: "Delete \(project.name)?", bundle: .module)
    }

    /// What deleting takes away and what it leaves, as the contract's `DELETE /projects/{id}` has it: the project, its
    /// conversation and what waits go, and nothing of it is kept. A folder is lent by its Mac, not by the project,
    /// so nothing about the folders changes.
    static func whatGoes(_ project: Project) -> String {
        let goes = String(localized: """
            The project, its talk with \(project.sidekick.assistant.name) and what waits in it are deleted. They \
            cannot be brought back.
            """, bundle: .module)
        // A project without a folder has nothing to say about folders.
        guard !project.folders.isEmpty else { return goes }
        return goes + " " + String(localized: "The folders stay on the Mac as they are, and stay lent.", bundle: .module)
    }

    /// Whether the project's own settings are on the page: its file was read.
    private var showsSettings: Bool { settings?.file(SettingsModel.file(ofProject: project.id)) != nil }

    private func part(_ title: String, @ViewBuilder _ content: () -> some View) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(title)
                .font(.headline)
                .foregroundStyle(WindowLook.text(scheme))
                .accessibilityAddTraits(.isHeader)
            content()
        }
    }

    private func row(_ symbol: String, _ title: String, _ under: String) -> some View {
        HStack(spacing: 12) {
            Image(systemName: symbol)
                .font(.title3)
                .foregroundStyle(WindowLook.quiet(scheme))
                .frame(width: 28)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(title).foregroundStyle(WindowLook.text(scheme))
                Text(under).font(.subheadline).foregroundStyle(WindowLook.quiet(scheme))
            }
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityElement(children: .combine)
            Spacer(minLength: 8)
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 10)
        .frame(minHeight: 52)
    }

    static func with(_ sidekick: Sidekick) -> String {
        String(localized: "With \(sidekick.assistant.name), its sidekick.", bundle: .module)
    }

    /// Which Mac a folder is on, and whether the sidekick can read it now. The Mac you are looking at is "this Mac",
    /// and is on while you look at it.
    static func where_(_ folder: ProjectFolder, _ devices: [SignedInDevice]?) -> String {
        if devices?.first(where: { $0.id == folder.device })?.thisOne == true {
            return folder.on
                ? String(localized: "Read only · on this Mac", bundle: .module)
                : String(localized: "Read only · on this Mac, which Marcel cannot reach now", bundle: .module)
        }
        let mac = name(folder.device, devices)
        return folder.on
            ? String(localized: "Read only · on \(mac), which is on now", bundle: .module)
            : String(localized: "Read only · on \(mac), which is off now", bundle: .module)
    }

    static func waits(_ waiting: Waiting, _ devices: [SignedInDevice]?) -> String {
        String(localized: "Done by itself once \(name(waiting.device, devices)) is on", bundle: .module)
    }

    static func name(_ device: String, _ devices: [SignedInDevice]?) -> String { ProjectNotes.mac(device, devices) }
}
