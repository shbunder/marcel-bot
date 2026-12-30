import PixelKit
import SwiftUI

/// The Mac app's window. From left to right: the strip of places, the list of the chosen place, the middle, and the
/// talk. The list and the talk fold away (⌘B and ⌥⌘B). The window is one quiet ground on which the middle and the
/// talk lie as two sheets.
public struct MarcelWindow: View {
    var model: WindowModel
    var talk: Talk
    var app: ThisApp
    @Environment(\.colorScheme) private var scheme

    public init(model: WindowModel, talk: Talk = .notSignedIn, app: ThisApp = .current) {
        self.model = model
        self.talk = talk
        self.app = app
    }

    /// The smallest size the window takes.
    public static var smallest: CGSize { WindowLook.smallest }

    public var body: some View {
        HStack(spacing: 0) {
            Strip(model: model)
                // Under the window's three round buttons.
                .padding(.top, WindowLook.bar - WindowLook.gap)
            VStack(spacing: 0) {
                TopBar(model: model)
                HStack(spacing: WindowLook.gap) {
                    if model.showsList { PlaceList(model: model).padding(.trailing, -WindowLook.gap) }
                    middle.onSheet(scheme)
                    if model.showsTalk { TalkPanel(place: model.place, talk: talk).onSheet(scheme) }
                }
                .padding([.trailing, .bottom], WindowLook.gap)
            }
        }
        .background(WindowLook.ground(scheme))
        .ignoresSafeArea()
        .frame(minWidth: WindowLook.smallest.width, minHeight: WindowLook.smallest.height)
    }

    @ViewBuilder private var middle: some View {
        switch model.page {
        case .thisMac: ThisMacPage(app: app, signedIn: talk.signedIn).frame(minWidth: WindowLook.middle)
        }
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
