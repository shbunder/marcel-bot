import LentFolders
import MarcelChat
import MarcelCore
import SwiftUI
import UniformTypeIdentifiers

/// Making a project, in the middle: the form (`NewProjectForm`), with this Mac's lent folders to tick. A folder that
/// is not lent yet is chosen right here, in macOS's own folder window, and is lent by that.
struct NewProjectPage: View {
    var form: NewProjectModel
    var lending: LentFoldersModel
    /// Told the project once it is made.
    var made: (Project) -> Void
    @State private var choosing = false
    /// Why the folder chosen here was not lent; said under the form's folders.
    @State private var folderProblem: String?

    var body: some View {
        ScrollView {
            NewProjectForm(model: form, folderProblem: folderProblem, chooseFolder: { choosing = true }, made: made)
                .padding(28)
                .frame(maxWidth: 520, alignment: .leading)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
        .fileImporter(isPresented: $choosing, allowedContentTypes: [.folder]) { chosen in
            switch chosen {
            case .success(let folder): took(lending.lend(folder))
            case .failure: took(lending.couldNotChoose())
            }
        }
        // A whole home folder or a whole disk: the same one question as on "Lent folders".
        .confirmationDialog(lending.asking.map { LentFoldersContent.asks($0.whole) } ?? "",
                            isPresented: Binding(get: { lending.asking != nil }, set: { if !$0 { lending.notAfterAll() } }),
                            titleVisibility: .visible, presenting: lending.asking) { asking in
            Button(String(localized: "Lend all of it", bundle: .module)) { took(lending.lendAll(asking)) }
        } message: { _ in
            Text("Marcel can then read everything in it, except the usual places for keys.", bundle: .module)
        }
        // What this Mac lends, as it is now. Offered, not ticked: only a folder chosen from this form is.
        .onChange(of: lending.lent, initial: true) { _, lent in _ = Self.take(nil, form: form, lent: lent) }
    }

    private func took(_ outcome: LentFoldersModel.Outcome) {
        folderProblem = Self.take(outcome, form: form, lent: lending.lent)
    }

    /// Brings the form up to what this Mac lends now. `outcome` is what came of a folder chosen from this form: lent,
    /// it is ticked; refused, the sentence comes back to be said under the form's folders. Nil: nothing was chosen
    /// here, and nothing is ticked, whatever was lent elsewhere.
    static func take(_ outcome: LentFoldersModel.Outcome?, form: NewProjectModel, lent: [LentFolderStore.Lent],
                     home: String = LentFoldersContent.home) -> String? {
        let offered = folders(lent, home: home)
        switch outcome {
        case .lent(let id):
            if let folder = offered.first(where: { $0.id == id }) {
                form.lent(folder, among: offered)
            } else {
                form.offer(offered)
            }
            return nil
        case .refused(let why):
            form.offer(offered)
            return why
        case .asks, nil:
            form.offer(offered)
            return nil
        }
    }

    /// The folders this Mac lends and can find now, as the form offers them.
    static func folders(_ lent: [LentFolderStore.Lent], home: String = LentFoldersContent.home) -> [NewProjectModel.Folder] {
        lent.filter(\.isThere).map {
            NewProjectModel.Folder(id: $0.id, name: $0.name, place: LentFoldersContent.short($0.path, home: home))
        }
    }
}
