import AvatarKit
import MarcelCore
import PixelKit
import SwiftUI

/// Making a project, on a Mac: its name and what it is for, its sidekick's animal and name, and the folders of this
/// Mac it may read. One button with a colour, the one that makes it. The form takes the sidekick's own colours as an
/// animal is chosen.
public struct NewProjectForm: View {
    @Bindable var model: NewProjectModel
    /// Opens the system's folder window, to lend a folder that is not lent yet. Nil where no folder can be chosen.
    var chooseFolder: (() -> Void)?
    /// Told the project once it is made.
    var made: (Project) -> Void
    @Environment(\.colorScheme) private var scheme

    public init(model: NewProjectModel, chooseFolder: (() -> Void)? = nil, made: @escaping (Project) -> Void) {
        self.model = model
        self.chooseFolder = chooseFolder
        self.made = made
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 24) {
            ScreenHeader(title: String(localized: "New project", bundle: .module),
                         subtitle: String(localized: "One thing you work on, with a sidekick of its own.", bundle: .module))
            EntryField(label: String(localized: "Name", bundle: .module), text: $model.name,
                       example: String(localized: "Garden", bundle: .module))
            EntryField(label: String(localized: "What it is for", bundle: .module), text: $model.goal,
                       example: String(localized: "A new terrace before summer", bundle: .module),
                       help: String(localized: "You can leave this empty.", bundle: .module))
            part(String(localized: "Its sidekick", bundle: .module)) {
                AvatarGrid(chosen: model.avatar) { model.choose($0) }
                EntryField(label: String(localized: "Name of the sidekick", bundle: .module), text: $model.sidekickName)
            }
            if let chooseFolder {
                part(String(localized: "Folders from this Mac", bundle: .module)) { folders(chooseFolder) }
            }
            if let problem = model.problem { WarningBox(text: problem) }
            WideButton(title: String(localized: "Make the project", bundle: .module), isMain: true,
                       isEnabled: model.canMake, isBusy: model.isMaking) {
                Task { if let project = await model.make() { made(project) } }
            }
        }
        .memberAvatar(model.avatar)
    }

    @ViewBuilder private func folders(_ choose: @escaping () -> Void) -> some View {
        if !model.folders.isEmpty {
            RowCard(items: model.folders) { folder in
                FolderTick(folder: folder, isOn: model.chosen.contains(folder.id)) { model.toggle(folder.id) }
            }
        }
        Text(Self.aboutFolders)
            .font(.subheadline)
            .foregroundStyle(Neutral.quiet(scheme).color)
            .fixedSize(horizontal: false, vertical: true)
        WideButton(title: model.folders.isEmpty ? String(localized: "Choose a folder…", bundle: .module)
                                                : String(localized: "Choose another folder…", bundle: .module),
                   isMain: false, action: choose)
    }

    /// What ticking and choosing a folder does, and what it does not.
    static var aboutFolders: String {
        String(localized: """
            The sidekick reads the folders you tick, and no other. A folder you choose here is lent to Marcel: it \
            becomes readable, and nothing more. A project can also have none.
            """, bundle: .module)
    }

    private func part(_ title: String, @ViewBuilder _ content: () -> some View) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(title)
                .font(.headline)
                .foregroundStyle(Neutral.text(scheme).color)
                .accessibilityAddTraits(.isHeader)
            content()
        }
    }
}

/// One folder of this Mac, with a tick when the project may read it.
struct FolderTick: View {
    var folder: NewProjectModel.Folder
    var isOn: Bool
    var toggle: () -> Void
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        Button(action: toggle) {
            HStack(spacing: 12) {
                Image(systemName: isOn ? "checkmark.square.fill" : "square")
                    .font(.title3)
                    .foregroundStyle(isOn ? Neutral.text(scheme).color : Neutral.quiet(scheme).color)
                    .frame(width: 28)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text(folder.name).foregroundStyle(Neutral.text(scheme).color)
                    Text(folder.place).font(.subheadline).foregroundStyle(Neutral.quiet(scheme).color)
                }
                .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 8)
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 10)
            .frame(minHeight: 52)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(isOn ? .isSelected : [])
    }
}
