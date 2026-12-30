import MarcelChat
import MarcelCore
import SwiftUI

/// The member's own settings, in the middle: what was changed first, each with the server's one line above it.
struct SettingsPage: View {
    var settings: SettingsModel

    var body: some View {
        ScrollView {
            SettingsPageContent(settings: settings)
                .padding(28)
                .frame(maxWidth: 520, alignment: .leading)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
        .task {
            await settings.reload()
            await settings.open(SettingsModel.mine)
        }
    }
}

/// What the page shows, with nothing behind it: the tests draw it as it is.
struct SettingsPageContent: View {
    var settings: SettingsModel

    var body: some View {
        VStack(alignment: .leading, spacing: 24) {
            ScreenHeader(title: Page.settings.title)
            if let problem = settings.problem { WarningBox(text: problem) }
            SettingsFileContent(name: SettingsModel.mine, model: settings)
        }
    }
}
