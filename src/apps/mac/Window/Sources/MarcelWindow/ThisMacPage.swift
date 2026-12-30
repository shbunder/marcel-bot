import PixelKit
import SwiftUI

/// "This Mac", in the middle: which Marcel this app is, its version, where it looks for the server, and whether it is
/// signed in. Nothing to press: signing in is not built yet.
struct ThisMacPage: View {
    var app: ThisApp
    var signedIn: Bool
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        VStack(alignment: .leading, spacing: 20) {
            Text(Page.thisMac.title)
                .font(.title2.weight(.semibold))
                .foregroundStyle(WindowLook.text(scheme))
                .accessibilityAddTraits(.isHeader)
            VStack(alignment: .leading, spacing: 14) {
                fact(String(localized: "Name", bundle: .module), app.name)
                if !app.version.isEmpty { fact(String(localized: "Version", bundle: .module), app.version) }
                if let server = app.server {
                    fact(String(localized: "Looks for the server at", bundle: .module), server.absoluteString)
                }
            }
            if !signedIn {
                Text("This Mac is not signed in yet.", bundle: .module)
                    .font(.body)
                    .foregroundStyle(WindowLook.quiet(scheme))
            }
        }
        .padding(28)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    private func fact(_ name: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(name).font(.callout).foregroundStyle(WindowLook.quiet(scheme))
            Text(value).font(.body).foregroundStyle(WindowLook.text(scheme)).textSelection(.enabled)
        }
        .accessibilityElement(children: .combine)
    }
}
