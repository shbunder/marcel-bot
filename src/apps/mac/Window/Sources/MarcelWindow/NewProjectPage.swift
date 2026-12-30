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

    var body: some View {
        ScrollView {
            NewProjectForm(model: form, chooseFolder: { choosing = true }, made: made)
                .padding(28)
                .frame(maxWidth: 520, alignment: .leading)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
        .fileImporter(isPresented: $choosing, allowedContentTypes: [.folder]) { chosen in
            switch chosen {
            case .success(let folder): lending.lend(folder)
            case .failure: lending.couldNotChoose()
            }
        }
        // A whole home folder or a whole disk: the same one question as on "Lent folders".
        .confirmationDialog(lending.asking.map { LentFoldersContent.asks($0.whole) } ?? "",
                            isPresented: Binding(get: { lending.asking != nil }, set: { if !$0 { lending.notAfterAll() } }),
                            titleVisibility: .visible, presenting: lending.asking) { asking in
            Button(String(localized: "Lend all of it", bundle: .module)) { lending.lendAll(asking) }
        } message: { _ in
            Text("Marcel can then read everything in it, except the usual places for keys.", bundle: .module)
        }
        // What this Mac lends, as it is now; a folder that was lent here is ticked.
        .onChange(of: lending.lent, initial: true) { _, _ in offer() }
        .onChange(of: lending.justLent) { _, _ in offer() }
    }

    private func offer() {
        let folders = Self.folders(lending.lent)
        if let new = lending.justLent, let folder = folders.first(where: { $0.id == new }) {
            form.lent(folder, among: folders)
            lending.tookNote()
        } else {
            form.offer(folders)
        }
    }

    /// The folders this Mac lends and can find now, as the form offers them.
    static func folders(_ lent: [LentFolderStore.Lent], home: String = LentFoldersContent.home) -> [NewProjectModel.Folder] {
        lent.filter(\.isThere).map {
            NewProjectModel.Folder(id: $0.id, name: $0.name, place: LentFoldersContent.short($0.path, home: home))
        }
    }
}
