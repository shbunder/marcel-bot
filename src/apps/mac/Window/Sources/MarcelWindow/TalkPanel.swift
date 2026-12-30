import AvatarKit
import MarcelChat
import PixelKit
import SwiftUI

/// What the talk at the right holds.
public enum Talk {
    /// This Mac is not signed in, so there is nobody to talk with yet.
    case notSignedIn
    /// The conversation, as on the iPhone: the same screen from the same code.
    case conversation(ChatModel, YourMarcelModel)

    var signedIn: Bool {
        if case .notSignedIn = self { false } else { true }
    }
}

/// The talk, at the right: the animal on top, the messages under it and the message box at the bottom.
struct TalkPanel: View {
    var place: Place
    var talk: Talk
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        Group {
            switch talk {
            case .notSignedIn:
                notSignedIn
            case .conversation(let chat, let yours):
                ChatScreen(model: chat, yours: yours).padding(.top, 12).padding(.bottom, 8)
            }
        }
        .memberAvatar(place.avatar)
        .frame(width: WindowLook.talk)
        .frame(maxHeight: .infinity)
    }

    private var notSignedIn: some View {
        VStack(spacing: 0) {
            LivingAvatarView(look: place.avatar, state: .idle, box: 96, name: place.name)
                .padding(.top, 12)
            Spacer(minLength: 0)
            Text("This Mac is not signed in yet.", bundle: .module)
                .font(.body)
                .foregroundStyle(WindowLook.quiet(scheme))
                .multilineTextAlignment(.center)
                .padding(.horizontal, 24)
            Spacer(minLength: 0)
            Spacer(minLength: 0)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}
