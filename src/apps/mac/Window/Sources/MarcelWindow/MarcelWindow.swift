import AvatarKit
import MarcelChat
import MarcelCore
import PixelKit
import SwiftUI

/// The Mac app's window. From left to right: the strip of places, the list of the chosen place, the middle, and the
/// talk. The list and the talk fold away (⌘B and ⌥⌘B). The window is one quiet ground on which the middle and the
/// talk lie as two sheets.
public struct MarcelWindow: View {
    var model: WindowModel
    /// Whether this Mac is signed in, and as whom: the same model the iPhone app has.
    var phone: PhoneModel
    var app: ThisApp
    /// Asked by a Mac that signs in with a code.
    var signIn: any SignInService
    /// The folders this Mac lends, and the link they are asked over.
    var lending: LentFoldersModel

    /// The sign-in with a code, kept while this Mac is not signed in.
    @State private var newDevice: NewDeviceModel?
    @Environment(\.colorScheme) private var scheme
    @Environment(\.scenePhase) private var scenePhase

    public init(model: WindowModel, phone: PhoneModel, lending: LentFoldersModel, app: ThisApp = .current,
                signIn: any SignInService = BackendSignInService()) {
        #if DEBUG
        self.init(model: model, phone: phone, lending: lending, app: TryOut.server(app), signIn: signIn, newDevice: nil)
        #else
        self.init(model: model, phone: phone, lending: lending, app: app, signIn: signIn, newDevice: nil)
        #endif
    }

    /// `newDevice`: a sign-in that is under way already (the tests draw one that waits with its code).
    init(model: WindowModel, phone: PhoneModel, lending: LentFoldersModel, app: ThisApp,
         signIn: any SignInService = BackendSignInService(), newDevice: NewDeviceModel?) {
        self.model = model
        self.phone = phone
        self.lending = lending
        self.app = app
        self.signIn = signIn
        model.signedIn = phone.member != nil
        _newDevice = State(initialValue: phone.member == nil
                           ? (newDevice ?? Self.newDevice(phone, app, signIn)) : nil)
    }

    private static func newDevice(_ phone: PhoneModel, _ app: ThisApp, _ signIn: any SignInService) -> NewDeviceModel {
        phone.newDevice(address: app.server?.absoluteString ?? "", service: signIn)
    }

    /// The smallest size the window takes.
    public static var smallest: CGSize { WindowLook.smallest }

    public var body: some View {
        HStack(spacing: 0) {
            Strip(model: model, marcel: place)
                // Under the window's three round buttons.
                .padding(.top, WindowLook.bar - WindowLook.gap)
            VStack(spacing: 0) {
                TopBar(model: model)
                HStack(spacing: WindowLook.gap) {
                    if model.showsList { PlaceList(model: model, place: place).padding(.trailing, -WindowLook.gap) }
                    middle.onSheet(scheme)
                    if model.showsTalk {
                        TalkPanel(place: place, member: phone.member, project: project, aboutIsOpen: model.page == .about)
                            .onSheet(scheme)
                    }
                }
                .padding([.trailing, .bottom], WindowLook.gap)
            }
        }
        .background(WindowLook.ground(scheme))
        .ignoresSafeArea()
        .frame(minWidth: WindowLook.smallest.width, minHeight: WindowLook.smallest.height)
        // The one place the member's avatar and its colours are set; every part of the window reads them.
        .memberAvatar(phone.avatar)
        .onChange(of: phone.member == nil, initial: true) { _, out in
            model.signedIn = !out
            // A Mac that is signed out again gets a new way in, with nothing of the last one left on it.
            let way = out ? (newDevice ?? Self.newDevice(phone, app, signIn)) : nil
            newDevice = way
            #if DEBUG
            // Also for a Mac that was signed out while the app was open: it asks for a new code at once.
            if out { TryOut.begin(way) } else { TryOut.signedIn(lending, model) }
            #endif
        }
        #if DEBUG
        .onChange(of: newDevice?.step) { _, step in TryOut.say(step) }
        #endif
        // Each project is a place in the strip. The names of the Macs come with the devices.
        .onChange(of: projectPlaces, initial: true) { _, places in model.show(places) }
        .task(id: phone.member?.backend.address) {
            await phone.member?.projects.reload()
            await phone.member?.devices.load()
        }
        // The link is open while this Mac is signed in. A Mac that is signed out lends nothing any more.
        .onChange(of: phone.member?.backend, initial: true) { _, backend in lending.signedIn(backend) }
        // The server no longer knows this Mac: the sign-in is taken away and the member is asked to sign in again.
        .onChange(of: phone.signedOut) { _, out in if out { phone.refused() } }
        // The same, heard over the link.
        .onChange(of: lending.link.state) { _, state in
            if state == .signedOut { phone.refused() }
            #if DEBUG
            TryOut.say(link: "\(state)")
            #endif
        }
        .onChange(of: scenePhase) { _, now in phone.scene(now) }
    }

    /// The chosen project, as it is now; nil when Marcel is chosen.
    private var project: Project? {
        model.showsAProject ? phone.member?.projects.project(model.chosen) : nil
    }

    /// The member's projects as places of the strip, each with its sidekick's avatar.
    private var projectPlaces: [Place] {
        (phone.member?.projects.projects ?? []).map {
            Place(id: $0.id, name: $0.name, avatar: $0.sidekick.assistant.look)
        }
    }

    /// The chosen place, with the look the member gave their Marcel.
    private var place: Place {
        var place = model.place
        if let member = phone.member, place.id == Place.marcel(name: "").id {
            place.name = member.chat.assistantName
            place.avatar = phone.avatar
        }
        return place
    }

    @ViewBuilder private var middle: some View {
        Group {
            switch model.page {
            case .thisMac: ThisMacPage(app: app, phone: phone, newDevice: newDevice)
            case .lentFolders: LentFoldersPage(model: lending)
            case .about:
                if let member = phone.member, let project {
                    ProjectPage(project: project, projects: member.projects, devices: member.devices.devices)
                }
            case .devices:
                if let member = phone.member { DevicesPage(devices: member.devices, model: model) }
            }
        }
        .frame(minWidth: WindowLook.middle, maxHeight: .infinity, alignment: .top)
    }
}

/// The bar on top: at its ends the two buttons that fold the list and the talk away. Its middle is left free.
struct TopBar: View {
    var model: WindowModel
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        HStack(spacing: 0) {
            fold(Fold.list, shown: model.showsList, symbol: "sidebar.left", action: model.foldList)
            Spacer(minLength: 0)
            fold(Fold.talk, shown: model.showsTalk, symbol: "sidebar.right", action: model.foldTalk)
        }
        .padding(.leading, 10)
        .padding(.trailing, WindowLook.gap + 4)
        .frame(height: WindowLook.bar)
    }

    private func fold(_ fold: Fold, shown: Bool, symbol: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.system(size: 15))
                .foregroundStyle(WindowLook.quiet(scheme))
                .frame(width: 32, height: 28)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(fold.title(shown: shown))
        .help(fold.title(shown: shown))
    }
}

/// The two parts that fold away, each with its words and its keys.
public enum Fold: Sendable {
    case list, talk

    /// What the menu and the button say: what pressing it does now.
    public func title(shown: Bool) -> String {
        switch (self, shown) {
        case (.list, true): String(localized: "Hide the list", bundle: .module)
        case (.list, false): String(localized: "Show the list", bundle: .module)
        case (.talk, true): String(localized: "Hide the conversation", bundle: .module)
        case (.talk, false): String(localized: "Show the conversation", bundle: .module)
        }
    }

    /// ⌘B for the list, ⌥⌘B for the talk.
    public var shortcut: KeyboardShortcut {
        switch self {
        case .list: KeyboardShortcut("b", modifiers: .command)
        case .talk: KeyboardShortcut("b", modifiers: [.command, .option])
        }
    }
}

/// The two lines in the View menu, with their keys.
public struct FoldCommands: Commands {
    var model: WindowModel

    public init(model: WindowModel) { self.model = model }

    public var body: some Commands {
        CommandGroup(replacing: .sidebar) {
            Button(Fold.list.title(shown: model.showsList), action: model.foldList)
                .keyboardShortcut(Fold.list.shortcut)
            Button(Fold.talk.title(shown: model.showsTalk), action: model.foldTalk)
                .keyboardShortcut(Fold.talk.shortcut)
        }
    }
}
