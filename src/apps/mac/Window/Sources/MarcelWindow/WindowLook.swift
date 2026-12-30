import PixelKit
import SwiftUI

/// The window's own measures and its two grounds. Quiet: no lines and no colour of its own. The parts are told apart
/// by a shade, and the only colour on a screen is the one button that does something and the animals themselves.
enum WindowLook {
    /// The strip of places at the left.
    static let strip: CGFloat = 64
    static let list: CGFloat = 232
    static let talk: CGFloat = 390
    /// The least room the middle keeps.
    static let middle: CGFloat = 360
    /// The bar on top. Its middle stays free for the field that finds things (⌘K), which is not there yet.
    static let bar: CGFloat = 44
    /// Between two sheets, and around them.
    static let gap: CGFloat = 8
    static let corner: CGFloat = 12
    /// The box of an avatar in the strip. The 42-pixel avatar zooms by whole numbers: 44 pt draws it 42 pt wide.
    static let stripAvatar: CGFloat = 44

    /// What the window is made of: a shade of the background, on which the sheets lie.
    static func ground(_ scheme: ColorScheme) -> Color { Neutral.field(scheme).color }
    /// A sheet: the middle and the talk, and the line of the list that is chosen.
    static func sheet(_ scheme: ColorScheme) -> Color { Neutral.background(scheme).color }
    static func text(_ scheme: ColorScheme) -> Color { Neutral.text(scheme).color }
    static func quiet(_ scheme: ColorScheme) -> Color { Neutral.quiet(scheme).color }

    /// The smallest window that still shows every part.
    static var smallest: CGSize {
        CGSize(width: strip + list + middle + talk + 2 * gap, height: 480)
    }
}

extension View {
    /// Lays this on a sheet with round corners.
    func onSheet(_ scheme: ColorScheme) -> some View {
        background(WindowLook.sheet(scheme))
            .clipShape(RoundedRectangle(cornerRadius: WindowLook.corner, style: .continuous))
    }
}
