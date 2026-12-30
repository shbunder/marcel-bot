import LentFolders
import MarcelChat
import MarcelLink
import PixelKit
import SwiftUI
import UniformTypeIdentifiers

/// "Lent folders", in the middle: the folders of this Mac that Marcel may read. A folder is chosen in the system's own
/// folder window, and one button takes it back.
struct LentFoldersPage: View {
    var model: LentFoldersModel
    @State private var choosing = false

    var body: some View {
        ScrollView {
            LentFoldersContent(lent: model.lent, reach: model.reach, problem: model.problem,
                               lend: { choosing = true }, takeBack: model.takeBack)
                .padding(28)
                .frame(maxWidth: 520, alignment: .leading)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
        .fileImporter(isPresented: $choosing, allowedContentTypes: [.folder]) { chosen in
            switch chosen {
            case .success(let folder): model.lend(folder)
            case .failure: model.couldNotChoose()
            }
        }
        .onAppear { model.lookAgain() }
    }
}

/// What the page shows, with nothing behind it: the tests draw it as it is.
struct LentFoldersContent: View {
    var lent: [LentFolderStore.Lent]
    /// Whether Marcel can reach this Mac now. Nil where that says nothing: no folder is lent.
    var reach: DeviceLink.State?
    var problem: String?
    var lend: () -> Void
    var takeBack: (String) -> Void
    /// The member's own home folder, written as `~` in a folder's place.
    var home = LentFoldersContent.home

    @Environment(\.colorScheme) private var scheme

    var body: some View {
        VStack(alignment: .leading, spacing: 24) {
            ScreenHeader(title: Page.lentFolders.title,
                         subtitle: String(localized: """
                            Marcel can read what is in these folders, and nothing else on this Mac. Read only: it \
                            cannot change, add or delete anything. It never reads files that hold secrets, such as \
                            passwords and keys.
                            """, bundle: .module))
            if let problem { WarningBox(text: problem) }
            if lent.isEmpty {
                Text("No folder is lent.", bundle: .module).foregroundStyle(WindowLook.quiet(scheme))
            } else {
                RowCard(items: lent) { folder in
                    LentFolderRow(folder: folder, place: Self.short(folder.path, home: home)) { takeBack(folder.id) }
                }
            }
            WideButton(title: String(localized: "Lend a folder…", bundle: .module), isMain: true, action: lend)
            if let reach {
                Text(Self.says(reach))
                    .font(.subheadline)
                    .foregroundStyle(WindowLook.quiet(scheme))
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    /// Whether Marcel can ask this Mac now, in one sentence.
    static func says(_ reach: DeviceLink.State) -> String {
        switch reach {
        case .on: String(localized: "Marcel can reach this Mac now, for as long as this app is open.", bundle: .module)
        case .off, .signedOut:
            String(localized: "Marcel cannot reach this Mac now. This app keeps trying.", bundle: .module)
        case .takenOver:
            String(localized: """
                Marcel reaches this Mac through another open copy of this app. Close that one, then open this app \
                again.
                """, bundle: .module)
        }
    }

    /// A folder's place as the member knows it: `~/Documents/Garden plans`.
    static func short(_ path: String, home: String) -> String {
        guard !home.isEmpty, home != "/" else { return path }
        if path == home { return "~" }
        return path.hasPrefix(home + "/") ? "~" + path.dropFirst(home.count) : path
    }

    /// The member's home folder. Not the app's own folder, which is what macOS calls home inside the app.
    static var home: String {
        guard let entry = getpwuid(getuid()), let folder = entry.pointee.pw_dir else { return "" }
        return String(cString: folder)
    }
}

/// One lent folder: its name, "Read only" and its place, and the button that takes it back.
struct LentFolderRow: View {
    var folder: LentFolderStore.Lent
    var place: String
    var takeBack: () -> Void
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        HStack(spacing: 12) {
            Image(systemName: folder.isThere ? "folder" : "questionmark.folder")
                .font(.title3)
                .foregroundStyle(WindowLook.quiet(scheme))
                .frame(width: 28)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(folder.name).foregroundStyle(WindowLook.text(scheme))
                Text(folder.isThere
                     ? String(localized: "Read only · \(place)", bundle: .module)
                     : String(localized: """
                        Cannot be found now: it was moved or deleted, or its disk is not connected. It was at \(place).
                        """, bundle: .module))
                    .font(.subheadline)
                    .foregroundStyle(WindowLook.quiet(scheme))
            }
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityElement(children: .combine)
            Spacer(minLength: 8)
            Button(String(localized: "Take back", bundle: .module), action: takeBack)
                .buttonStyle(.plain)
                .foregroundStyle(WindowLook.text(scheme))
                .padding(.horizontal, 14)
                .frame(minHeight: 30)
                .background(WindowLook.sheet(scheme), in: Capsule())
                .accessibilityLabel(String(localized: "Take \(folder.name) back", bundle: .module))
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 10)
        .frame(minHeight: 52)
    }
}
