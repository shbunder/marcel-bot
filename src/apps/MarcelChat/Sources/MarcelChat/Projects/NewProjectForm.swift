import AvatarKit
import MarcelCore
import PixelKit
import SwiftUI

/// Making a project, on a Mac: its name and what it is for, its sidekick's animal and name, and the folders of this
/// Mac it may read. One button with a colour, the one that makes it. The form takes the sidekick's own colours as an
/// animal is chosen.
public struct NewProjectForm: View {
    @Bindable var model: NewProjectModel
    /// Why the folder chosen here was not lent; said under the folders.
    var folderProblem: String?
    /// Opens the system's folder window, to lend a folder that is not lent yet. Nil where no folder can be chosen.
    var chooseFolder: (() -> Void)?
    /// Told the project once it is made.
    var made: (Project) -> Void
    /// Whether the fifteen animals are open, to choose another.
    @State private var choosingAnimal = false
    @FocusState private var inName: Bool
    @Environment(\.colorScheme) private var scheme

    public init(model: NewProjectModel, folderProblem: String? = nil, chooseFolder: (() -> Void)? = nil,
                made: @escaping (Project) -> Void) {
        self.model = model
        self.folderProblem = folderProblem
        self.chooseFolder = chooseFolder
        self.made = made
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 20) {
            ScreenHeader(title: String(localized: "New project", bundle: .module),
                         subtitle: String(localized: "One thing you work on, with a sidekick of its own.", bundle: .module))
            // What stands in an empty field says it is an example, so it is not taken for something typed.
            EntryField(label: String(localized: "Name", bundle: .module), text: $model.name,
                       example: String(localized: "For example: Garden", bundle: .module))
                .focused($inName)
            EntryField(label: String(localized: "What it is for", bundle: .module), text: $model.goal,
                       example: String(localized: "For example: a new terrace before summer", bundle: .module),
                       help: String(localized: "You can leave this empty.", bundle: .module))
            part(String(localized: "Its sidekick", bundle: .module)) { sidekick }
            if let chooseFolder { folders(chooseFolder) }
            if let problem = model.problem { WarningBox(text: problem) }
            WideButton(title: String(localized: "Make the project", bundle: .module), isMain: true,
                       isEnabled: model.canMake, isBusy: model.isMaking) {
                Task { if let project = await model.make() { made(project) } }
            }
        }
        .memberAvatar(model.avatar)
        // Return: to the name while there is none, else the project is made.
        .onSubmit {
            switch model.returnPressed() {
            case .goesToTheName: inName = true
            case .makes: Task { if let project = await model.make() { made(project) } }
            case .nothing: break
            }
        }
    }

    /// The sidekick on one line: its animal, its name, and the way to another animal. The fifteen open over the form
    /// and close on a choice, so the form stays short and the folders stay in sight.
    private var sidekick: some View {
        HStack(alignment: .bottom, spacing: 12) {
            AvatarStillView(look: model.avatar, box: AvatarChoice.box)
                .frame(width: AvatarChoice.box, height: AvatarChoice.box)
                .accessibilityLabel(model.avatar.inWords)
            EntryField(label: String(localized: "Name of the sidekick", bundle: .module), text: $model.sidekickName)
            Button(String(localized: "Another animal", bundle: .module)) { choosingAnimal = true }
                .buttonStyle(.plain)
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(Neutral.text(scheme).color)
                .padding(.horizontal, 14)
                .frame(minHeight: AvatarChoice.box)
                .popover(isPresented: $choosingAnimal, arrowEdge: .bottom) {
                    AvatarGrid(chosen: model.avatar) { look in
                        model.choose(look)
                        choosingAnimal = false
                    }
                    .padding(20)
                    .frame(width: 380)
                    .memberAvatar(model.avatar)
                }
        }
    }

    /// This Mac's lent folders to tick. Another folder is chosen from the line of the heading, so the button that
    /// makes the project stays near.
    private func folders(_ choose: @escaping () -> Void) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .firstTextBaseline) {
                Text("Folders from this Mac", bundle: .module)
                    .font(.headline)
                    .foregroundStyle(Neutral.text(scheme).color)
                    .accessibilityAddTraits(.isHeader)
                Spacer(minLength: 8)
                Button(model.folders.isEmpty ? String(localized: "Choose a folder…", bundle: .module)
                                             : String(localized: "Choose another folder…", bundle: .module),
                       action: choose)
                    .buttonStyle(.plain)
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(Neutral.text(scheme).color)
            }
            if !model.folders.isEmpty {
                RowCard(items: model.folders) { folder in
                    FolderTick(folder: folder, isOn: model.chosen.contains(folder.id)) { model.toggle(folder.id) }
                }
            }
            if let folderProblem { WarningBox(text: folderProblem) }
            Text(Self.aboutFolders)
                .font(.subheadline)
                .foregroundStyle(Neutral.quiet(scheme).color)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    /// What ticking and choosing a folder does, and what it does not.
    static var aboutFolders: String {
        String(localized: """
            The sidekick reads only the folders you tick. It cannot change anything in them. A project can also have \
            none.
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
