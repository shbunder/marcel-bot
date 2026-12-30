import MarcelWindow
import SwiftUI

/// The Mac app: one window. Everything in it is in the package `MarcelWindow` (../Window), where its tests are.
@main
struct MarcelMacApp: App {
    @State private var window = WindowModel()
    @State private var start = WindowStart.from(arguments: ProcessInfo.processInfo.arguments)

    var body: some Scene {
        Window(ThisApp.current.name, id: "main") { // not shown: an id
            MarcelWindow(model: window, phone: start.phone, lending: start.lending)
                #if DEBUG
                .onAppear { WindowPicture.takeIfAsked() }
                #endif
        }
        // No bar of macOS's own: the window draws its own top, under the three round buttons.
        .windowStyle(.hiddenTitleBar)
        .windowResizability(.contentMinSize)
        .defaultSize(width: 1180, height: 760)
        .commands { FoldCommands(model: window) }
    }
}

#if DEBUG
/// `-MarcelPicture <name>`: a debug build saves a picture of its own window, round buttons included, as `<name>.png`
/// in its own temporary folder, and closes. For looking at the real app from a terminal, which may not see the screen.
@MainActor
enum WindowPicture {
    static func takeIfAsked() {
        let arguments = ProcessInfo.processInfo.arguments
        let flag = "-MarcelPicture" // not shown: a launch argument
        guard let at = arguments.firstIndex(of: flag), arguments.indices.contains(at + 1) else { return }
        let file = FileManager.default.temporaryDirectory.appendingPathComponent(arguments[at + 1] + ".png")
        // Once the window has drawn itself, or after as many seconds as `-MarcelPictureAfter` says.
        let after = "-MarcelPictureAfter" // not shown: a launch argument
        let wait = arguments.firstIndex(of: after).flatMap { arguments.indices.contains($0 + 1) ? Double(arguments[$0 + 1]) : nil }
        DispatchQueue.main.asyncAfter(deadline: .now() + (wait ?? 2)) {
            defer { NSApp.terminate(nil) }
            guard let whole = NSApp.windows.first(where: \.isVisible)?.contentView?.superview,
                  let picture = whole.bitmapImageRepForCachingDisplay(in: whole.bounds) else { return }
            whole.cacheDisplay(in: whole.bounds, to: picture)
            try? picture.representation(using: .png, properties: [:])?.write(to: file)
            print(file.path)
        }
    }
}
#endif
