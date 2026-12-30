import MarcelChat
import MarcelCore
import PixelKit
import SwiftUI

/// "This Mac", in the middle: which Marcel this app is, its version and the server it talks to. A Mac that is not
/// signed in signs in here; one that is can be signed out.
struct ThisMacPage: View {
    var app: ThisApp
    var phone: PhoneModel
    /// The sign-in with a code, while this Mac is not signed in.
    var newDevice: NewDeviceModel?

    @State private var link = ""
    @State private var linkProblem: String?
    @State private var pairing = false
    @State private var confirming = false
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 28) {
                if let member = phone.member { signedIn(member) } else { notSignedIn }
            }
            .padding(28)
            .frame(maxWidth: 520, alignment: .leading)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private var title: some View {
        Text(Page.thisMac.title)
            .font(.title2.weight(.semibold))
            .foregroundStyle(WindowLook.text(scheme))
            .accessibilityAddTraits(.isHeader)
    }

    @ViewBuilder private func signedIn(_ member: MemberModel) -> some View {
        title
        facts(server: member.backend.address)
        Button(String(localized: "Sign this Mac out", bundle: .module)) { confirming = true }
            .buttonStyle(.plain)
            .foregroundStyle(WindowLook.text(scheme))
            .padding(.horizontal, 16)
            .frame(minHeight: 36)
            .background(Neutral.field(scheme).color, in: Capsule())
            .confirmationDialog(String(localized: "Sign this Mac out?", bundle: .module), isPresented: $confirming,
                                titleVisibility: .visible) {
                Button(String(localized: "Sign out", bundle: .module), role: .destructive) {
                    Task { await phone.disconnect() }
                }
            } message: {
                Text("To sign in again you need a device that is signed in, or a new link.", bundle: .module)
            }
    }

    @ViewBuilder private var notSignedIn: some View {
        if let note { Text(note).foregroundStyle(WindowLook.quiet(scheme)).fixedSize(horizontal: false, vertical: true) }
        if let newDevice {
            NewDeviceContent(model: newDevice)
        }
        if newDevice?.step == .address || newDevice == nil { withALink }
        facts(server: nil)
    }

    /// Why this Mac, which was signed in, is not any more.
    private var note: String? {
        if phone.noLongerConnected {
            return String(localized: "This Mac is no longer signed in. Sign in again to go on.", bundle: .module)
        }
        if phone.serverNotTold {
            return String(localized: """
                This Mac is signed out, but the server could not be told. Sign it out on another device too, under \
                Devices.
                """, bundle: .module)
        }
        return nil
    }

    /// The first device of a member signs in with the link the server's owner made.
    private var withALink: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Or with a link", bundle: .module)
                .font(.headline)
                .foregroundStyle(WindowLook.text(scheme))
                .accessibilityAddTraits(.isHeader)
            EntryField(label: String(localized: "Pairing link", bundle: .module), text: $link,
                       example: "https://…/pair#…", // not shown: the shape of a link
                       help: String(localized: "From the person who runs Marcel at home. It works once.",
                                    bundle: .module), isLink: true)
            if let linkProblem { WarningBox(text: linkProblem) }
            WideButton(title: String(localized: "Connect", bundle: .module), isMain: false,
                       isEnabled: !link.trimmingCharacters(in: .whitespaces).isEmpty, isBusy: pairing) {
                pairing = true
                linkProblem = nil
                Task {
                    do { try await phone.pair(link) } catch { linkProblem = error.localizedDescription }
                    link = ""
                    pairing = false
                }
            }
        }
    }

    private func facts(server: URL?) -> some View {
        VStack(alignment: .leading, spacing: 14) {
            fact(String(localized: "Name", bundle: .module), app.name)
            if !app.version.isEmpty { fact(String(localized: "Version", bundle: .module), app.version) }
            if let server {
                fact(String(localized: "Server", bundle: .module), server.absoluteString)
            }
        }
    }

    private func fact(_ name: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(name).font(.callout).foregroundStyle(WindowLook.quiet(scheme))
            Text(value).font(.body).foregroundStyle(WindowLook.text(scheme)).textSelection(.enabled)
        }
        .accessibilityElement(children: .combine)
    }
}

/// "Devices", in the middle: the member's signed-in devices, and letting a new one in. On a Mac the new device's code
/// is typed.
struct DevicesPage: View {
    var devices: DevicesModel
    var model: WindowModel

    var body: some View {
        ScrollView {
            Group {
                if model.lettingIn {
                    LetInContent(model: devices) { model.lettingIn = false }
                } else {
                    DevicesContent(model: devices) {
                        devices.startOver()
                        model.lettingIn = true
                    }
                }
            }
            .padding(28)
            .frame(maxWidth: 520, alignment: .leading)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .task { await devices.load() }
    }
}
