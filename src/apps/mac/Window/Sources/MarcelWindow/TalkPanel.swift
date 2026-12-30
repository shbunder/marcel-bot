import AvatarKit
import MarcelChat
import MarcelCore
import PixelKit
import SwiftUI

/// The talk, at the right: the animal on top, the messages under it and the message box at the bottom. Signed in, it
/// is the iPhone's own conversation screen, from the same code.
struct TalkPanel: View {
    var place: Place
    var member: MemberModel?
    /// The chosen project: the talk is then with its sidekick.
    var project: Project?
    /// Whether the project's own page is open in the middle: its folders and what waits stand there then.
    var aboutIsOpen = false
    /// A project that is being made: its sidekick shows already, and the talk starts once it is made.
    var making: NewProjectModel?
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        Group {
            if let making {
                notYet(making)
            } else if let member, let project {
                ProjectTalk(project: project, projects: member.projects, devices: member.devices.devices,
                            showsNotes: !aboutIsOpen)
                    .padding(.top, 12)
                    .padding(.bottom, 8)
            } else if let member {
                // "Your Marcel" is not behind the avatar on a Mac yet, and the side chats have no place here yet.
                ChatScreen(model: member.chat, connections: member.connections, yours: member.yours,
                           opensYourMarcel: false)
                    .padding(.top, 12)
                    .padding(.bottom, 8)
                    .task { await member.chat.reload() }
            } else {
                notSignedIn
            }
        }
        .frame(width: WindowLook.talk)
        .frame(maxHeight: .infinity)
    }

    private func notYet(_ making: NewProjectModel) -> some View {
        VStack(spacing: 0) {
            LivingAvatarView(look: making.avatar, state: .idle, box: 96, name: making.sidekickName)
                .padding(.top, 12)
            Spacer(minLength: 0)
            Text("The talk with \(making.sidekickName) starts once the project is made.", bundle: .module)
                .font(.body)
                .foregroundStyle(WindowLook.quiet(scheme))
                .multilineTextAlignment(.center)
                .padding(.horizontal, 24)
            Spacer(minLength: 0)
            Spacer(minLength: 0)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private var notSignedIn: some View {
        VStack(spacing: 0) {
            LivingAvatarView(look: place.avatar, state: .idle, box: 96, name: place.name)
                .padding(.top, 12)
            Spacer(minLength: 0)
            Text("This Mac is not signed in.", bundle: .module)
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
