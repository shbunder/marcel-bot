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
    /// A project the member is making, kept until it is made: going elsewhere and coming back loses nothing typed.
    @State private var newProject: NewProjectModel?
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
            Strip(model: model, marcel: marcel)
                // Under the window's three round buttons.
                .padding(.top, WindowLook.bar - WindowLook.gap)
            VStack(spacing: 0) {
                TopBar(model: model)
                HStack(spacing: WindowLook.gap) {
                    // No list beside the form for a new project: it would only say "New project" once more.
                    if model.showsList, !model.making {
                        PlaceList(model: model, place: place).padding(.trailing, -WindowLook.gap)
                    }
                    middle.onSheet(scheme)
                    if model.showsTalk {
                        TalkPanel(place: place, member: phone.member, project: project, aboutIsOpen: model.page == .about,
                                  making: model.making ? newProject : nil)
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
        // The member's own setting `look`: light, dark, or as the Mac is.
        .preferredColorScheme(SettingsModel.scheme(phone.member?.settings.look))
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
        // The plus of the strip: a form for a new project, the same one until it is made.
        .onChange(of: model.making, initial: true) { _, making in
            if making, newProject == nil { newProject = Self.newProject(for: phone.member) }
        }
        // Signed out: what was typed for a project is not kept for whoever signs in next.
        .onChange(of: phone.member == nil) { _, out in if out { newProject = nil } }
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

    /// A new project for this member: its sidekick starts with an animal that neither their Marcel nor another of
    /// their sidekicks has, and talks as their Marcel does. Nil when this Mac is not signed in.
    static func newProject(for member: MemberModel?) -> NewProjectModel? {
        guard let member else { return nil }
        // This Mac as the server knows it: from its sign-in, or else from the list of devices.
        let mac = member.backend.device ?? member.devices.devices?.first(where: \.thisOne)?.id ?? ""
        let taken = [member.chat.assistant.avatar].compactMap(\.self) + member.projects.projects.map(\.sidekick.avatar)
        return NewProjectModel(projects: member.projects, mac: mac, tone: member.chat.assistant.tone, taken: taken)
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
        // A project being made is a place of its own, with the animal chosen for its sidekick so far.
        if model.making {
            return Place(id: "new", name: Page.newProject.title, avatar: newProject?.avatar ?? .standIn) // not shown: an id
        }
        return model.place.id == marcel.id ? marcel : model.place
    }

    /// Marcel's own place, with the name and the look the member gave their Marcel: in the strip whichever place is
    /// chosen.
    private var marcel: Place {
        var place = model.places[0]
        if let member = phone.member {
            place.name = member.chat.assistantName
            place.avatar = phone.avatar
        }
        return place
    }

    @ViewBuilder private var middle: some View {
        Group {
            if model.isFinding, let member = phone.member {
                FoundPage(words: model.finding, settings: member.settings, projects: member.projects.projects)
            } else {
                pageInTheMiddle
            }
        }
        .frame(minWidth: WindowLook.middle, maxHeight: .infinity, alignment: .top)
    }

    @ViewBuilder private var pageInTheMiddle: some View {
        Group {
            switch model.page {
            case .thisMac: ThisMacPage(app: app, phone: phone, newDevice: newDevice)
            case .lentFolders: LentFoldersPage(model: lending)
            case .about:
                if let member = phone.member, let project {
                    ProjectPage(project: project, projects: member.projects, devices: member.devices.devices,
                                settings: member.settings)
                }
            case .newProject:
                if let newProject {
                    NewProjectPage(form: newProject, lending: lending) { project in
                        self.newProject = nil
                        model.made(Place(id: project.id, name: project.name, avatar: project.sidekick.assistant.look),
                                   among: projectPlaces)
                    }
                }
            case .devices:
                if let member = phone.member { DevicesPage(devices: member.devices, model: model) }
            case .settings:
                if let member = phone.member { SettingsPage(settings: member.settings) }
            }
        }
    }
}

/// The bar on top: at its ends the two buttons that fold the list and the talk away. Its middle is left free.
struct TopBar: View {
    @Bindable var model: WindowModel
    @FocusState private var finds: Bool
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        HStack(spacing: 0) {
            fold(Fold.list, shown: model.showsList, symbol: "sidebar.left", action: model.foldList)
            Spacer(minLength: 8)
            if model.signedIn {
                // The field on top: finds a setting in any file, to change it there. ⌘K puts the cursor in it, and
                // Escape empties it.
                FindASettingField(words: $model.finding, ground: WindowLook.sheet(scheme))
                    .focused($finds)
                    .overlay(alignment: .trailing) {
                        if model.finding.isEmpty {
                            Text(verbatim: "⌘K")
                                .font(.footnote)
                                .foregroundStyle(WindowLook.quiet(scheme))
                                .padding(.trailing, 14)
                                .accessibilityHidden(true)
                        }
                    }
                    .frame(maxWidth: 320)
                    .onExitCommand {
                        model.finding = ""
                        finds = false
                    }
                    .background {
                        // A button nobody sees, for its keys.
                        Button(action: { finds = true }, label: { EmptyView() })
                            .keyboardShortcut("k", modifiers: .command)
                            .opacity(0)
                            .accessibilityHidden(true)
                    }
                Spacer(minLength: 8)
            }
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
