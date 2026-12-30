import Foundation
import MarcelChat
import MarcelCore

/// How the window starts: not signed in, since signing in on a Mac is not built yet. A debug build can also start
/// with a made-up conversation, to look at the talk without a server.
@MainActor
public struct WindowStart {
    public var talk: Talk

    public init(talk: Talk = .notSignedIn) { self.talk = talk }

    /// From the launch arguments. `-MarcelDemo` is read in a debug build only: an installed app cannot turn it on.
    public static func from(arguments: [String]) -> WindowStart {
        #if DEBUG
        if arguments.contains(demoArgument) { return demo() }
        #endif
        return WindowStart()
    }

    #if DEBUG
    static let demoArgument = "-MarcelDemo" // not shown: a launch argument

    /// A short conversation kept in memory, answered by a stand-in: no server, nothing stored.
    static func demo(asked: Date = Date(timeIntervalSinceNow: -600)) -> WindowStart {
        // not shown: the demo, a debug build's switch, here and below
        let history = [
            // not shown: the demo
            ChatMessage(id: "demo-1", author: .member, text: "What is the weather like this afternoon?", time: asked),
            // not shown: the demo
            ChatMessage(id: "demo-2", author: .marcel, text: "Sunny and 12 degrees this afternoon.", time: asked,
                        work: Work(steps: ["weather"], started: asked, finished: asked + 6)),
        ]
        let chat = ChatModel(transport: CannedTransport(history: history), messages: history)
        let yours = YourMarcelModel(assistant: .marcel, client: DemoAssistant(), saved: { _ in })
        return WindowStart(talk: .conversation(chat, yours))
    }
    #endif
}

#if DEBUG
/// The demo's assistant, kept in memory.
private actor DemoAssistant: AssistantClient {
    private var now = Assistant.marcel

    func change(_ change: AssistantChange) async throws -> Assistant {
        now = Assistant(name: change.name ?? now.name, tone: change.tone ?? now.tone, avatar: change.avatar ?? now.avatar)
        return now
    }

    func introduce() async throws {}
}
#endif
