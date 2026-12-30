import SwiftUI

// What an iPhone and a Mac name differently, said once, so the screens read the same for both.

extension View {
    /// No bar of iOS's own above a screen that draws its own top. A Mac has no such bar.
    func withoutNavigationBar() -> some View {
        #if os(iOS)
        toolbar(.hidden, for: .navigationBar)
        #else
        self
        #endif
    }

    /// The title small in the bar, not large under it. A Mac has only the one kind.
    func inlineTitle() -> some View {
        #if os(iOS)
        navigationBarTitleDisplayMode(.inline)
        #else
        self
        #endif
    }

    /// A screen over the whole of this one. On a Mac it comes as a sheet in the window.
    func wholeScreen<Item: Identifiable, Content: View>(
        item: Binding<Item?>, @ViewBuilder content: @escaping (Item) -> Content
    ) -> some View {
        #if os(iOS)
        fullScreenCover(item: item, content: content)
        #else
        sheet(item: item, content: content)
        #endif
    }

    /// The shape iOS lifts out of the screen when a menu opens on this. A Mac lifts nothing.
    func menuPreviewShape<S: Shape>(_ shape: S) -> some View {
        #if os(iOS)
        contentShape(.contextMenuPreview, shape)
        #else
        self
        #endif
    }

    /// Each word starts with a capital as it is typed. A Mac's keyboard leaves that to the member.
    func capitalizingWords() -> some View {
        #if os(iOS)
        textInputAutocapitalization(.words)
        #else
        self
        #endif
    }
}

extension ToolbarItemPlacement {
    /// The start of the bar on top: where "Back" or "Cancel" goes.
    static var barStart: ToolbarItemPlacement {
        #if os(iOS)
        .topBarLeading
        #else
        .cancellationAction
        #endif
    }

    /// The end of the bar on top: where "Close" or "Done" goes.
    static var barEnd: ToolbarItemPlacement {
        #if os(iOS)
        .topBarTrailing
        #else
        .confirmationAction
        #endif
    }
}
