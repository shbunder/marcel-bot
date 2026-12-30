import MarcelChat
import MarcelCore
import MarcelLink
import MarcelWelcome
import PixelKit
import SwiftUI
import UIKit

/// The welcome screen until the phone is paired, then "Create your Marcel" for a member who has no avatar yet, then the
/// conversation. No tab bar. While paired, the Face ID lock
/// covers everything (`AppLock`). The conversation is loaded from the backend on start and whenever the app comes
/// back from the background; when the backend no longer knows this phone, the app forgets the pairing and shows the
/// welcome screen again with the reason, keeping the member's unsent messages (MAR-205).
struct RootView: View {
    private let start: AppStart
    private let notifications: Notifications?
    @State private var phone: PhoneModel
    @State private var lock: AppLock
    /// Face ID and notifications, for "This phone" (PROFILE-1).
    @State private var settings: PhoneSettings
    /// The link the server asks this phone over: open while the app is open and the phone is signed in.
    @State private var link: LinkKeeper
    @State private var saidFirst = false
    /// A sign-in with a code that is under way, from the welcome screen.
    @State private var newDevice: NewDeviceModel?
    @Environment(\.scenePhase) private var scenePhase

    init(start: AppStart, notifications: Notifications? = nil) {
        self.start = start
        self.notifications = notifications
        let lock = AppLock()
        if !start.locks { lock.signedIn() }
        _lock = State(initialValue: lock)
        let link = LinkKeeper()
        _link = State(initialValue: link)
        _settings = State(initialValue: PhoneSettings(
            faceID: lock.enabled, lock: { lock.enabled = $0 }, notifications: { await Notifications.shown() },
            openNotifications: Notifications.openSettings, saysWhereItIs: PlaceSwitch.isOn,
            share: { on in
                PlaceSwitch.set(on)
                // The server is told at once what this phone offers now.
                link.lendingChanged()
                // Turned on: iOS asks its own question now, while the member looks at it, not when Marcel first asks.
                if on { Task { _ = try? await PhoneLocator.place() } }
            }))
        _phone = State(initialValue: PhoneModel(pairing: start.pairing, unsent: start.unsent, creates: start.creates,
                                                transport: start.transport, connections: start.connections,
                                                assistant: start.assistant, sideChats: start.sideChats,
                                                sideTransport: start.sideTransport, sideUnsent: start.sideUnsent,
                                                disconnecting: start.disconnecting, devices: start.devices,
                                                projects: start.projects, projectTransport: start.projectTransport,
                                                settings: start.settings, look: start.look))
    }

    var body: some View {
        screen
            // Face ID in a window above everything, sheets included.
            .appLock(lock, paired: phone.member != nil)
            // The one place the member's avatar and its colours are set; every screen reads them.
            .memberAvatar(phone.avatar)
            // The member's own setting `look`: light, dark, or as the phone is.
            .preferredColorScheme(SettingsModel.scheme(phone.member?.settings.look))
            // Whichever screen shows and whichever request found out.
            .onChange(of: phone.signedOut) { _, out in if out { phone.refused() } }
            // Signed in with a code: its screen goes, and there is no lock straight after signing in.
            .onChange(of: phone.member != nil) { _, signedIn in
                guard signedIn, newDevice != nil else { return }
                newDevice = nil
                lock.signedIn()
            }
            .onChange(of: scenePhase) { _, now in
                if now == .active { notifications?.cleared() }
                phone.scene(now)
            }
            .onChange(of: scenePhase) { _, now in if now == .active { takeShared() } }
            // The link: only while the app is open and in front, and only for a phone that is signed in. It closes as
            // soon as the app is no longer in front: once in the background iOS stops the app before it can say so,
            // and the server would think for some ten seconds that the phone still answers.
            .onChange(of: Linked(to: phone.member?.backend, open: scenePhase == .active), initial: true) { _, now in
                keepLink(now)
            }
            // The server no longer knows this phone, heard over the link.
            .onChange(of: link.state) { _, state in if state == .signedOut { phone.refused() } }
    }

    /// Which server the link goes to, and whether the app is open.
    private struct Linked: Equatable {
        var address: URL?
        var since: Date?
        var open: Bool

        init(to backend: PairedBackend?, open: Bool) {
            address = backend?.address
            since = backend?.pairedAt
            self.open = open
        }
    }

    private func keepLink(_ now: Linked) {
        guard now.open, let backend = phone.member?.backend, let token = start.linkToken else { return link.close() }
        link.open(server: backend.address, token: token(backend),
                  lending: .place(isOn: { PlaceSwitch.isOn }, place: { try await PhoneLocator.place() }))
    }

    @ViewBuilder private var screen: some View {
        if let member = phone.member {
            if let create = member.create {
                CreateMarcelScreen(create: create) { member.created() }
            } else {
                ChatScreen(model: member.chat, phone: member.backend, connections: member.connections,
                           yours: member.yours, settings: settings, showsYourMarcel: start.showsYourMarcel,
                           sides: member.sides, devices: member.devices, projects: member.projects,
                           memberSettings: member.settings, disconnect: { Task { await phone.disconnect() } })
                    // The camera that reads a new device's code, for "Devices" behind the avatar.
                    .environment(\.codeScanner, CodeScanner { read in AnyView(CodeCamera { read($0) }) })
                    .task { takeShared() }
                    .task { await begin(member) }
            }
        } else {
            WelcomeView(note: note, another: { newDevice = newDevice ?? phone.newDevice(
                address: AppEdition.serverAddress(), service: start.signIn) }, pair: pair)
                .task {
                    guard let link = start.pairingLink else { return }
                    try? await pair(link)
                }
                // Signing in with a code that a device of the member lets in: over the welcome screen until it is
                // done or the member goes back.
                .fullScreenCover(isPresented: Binding(get: { newDevice != nil }, set: { if !$0 { newDevice = nil } })) {
                    if let newDevice {
                        NewDeviceScreen(model: newDevice) { self.newDevice = nil }
                    }
                }
        }
    }

    /// What "Ask Marcel" in another app's share sheet left (MAR-233), for the message box: taken when the conversation
    /// shows and whenever the app comes to the front while it does. Until then it stays in the tray, so a share made
    /// before pairing, or with the app closed before it got there, is not lost.
    private func takeShared() {
        guard let member = phone.member, member.create == nil, let tray = ShareTray.shared else { return }
        AskInbox.shared.take(from: tray)
    }

    /// Why the welcome screen shows on a phone that was paired.
    private var note: String? {
        if phone.noLongerConnected { return WelcomeView.noLongerConnected }
        return phone.serverNotTold ? WelcomeView.serverNotTold : nil
    }

    private func begin(_ member: MemberModel) async {
        let chat = member.chat
        // Something announced while the app is open (a job's note) shows at once.
        notifications?.arrived = { Task { await chat.reload() } }
        await chat.reload()
        if let first = start.firstMessage, !saidFirst {
            saidFirst = true
            chat.draft = first
            chat.send()
        }
        // iOS's question about notifications comes after the first message Marcel answers, and holds nothing up
        // (MAR-208).
        if let push = start.push, let notifications {
            notifications.use(push(member.backend), standIn: start.pushAddress)
            chat.ask(notifications)
        }
    }

    private func pair(_ text: String) async throws {
        try await phone.pair(text)
        // No lock straight after signing in.
        lock.signedIn()
    }
}
