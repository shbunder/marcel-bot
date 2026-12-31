import PixelKit
import SwiftUI

/// A small action in a row: "Sign out" beside a device, "Take back" beside a lent folder, "Cancel" beside what
/// waits. One look on both apps: a pill without a colour of its own, in the other grey than the ground it stands on.
public struct RowAction: View {
    /// What the action stands on: a row in a grey card, or a line on the page itself.
    public enum Ground: Sendable {
        case card
        case page
    }

    var title: String
    var says: String
    var ground: Ground
    var action: () -> Void
    @Environment(\.colorScheme) private var scheme

    /// How high the pill is, and how high the place to press it: a finger needs more than the pill shows.
    static let pill: CGFloat = 30
    #if os(macOS)
    static let reach: CGFloat = pill
    #else
    static let reach: CGFloat = PixelMetrics.minTapTarget
    #endif

    /// `says` is what VoiceOver reads: the action with what it is about, such as "Sign Ann's MacBook out".
    public init(_ title: String, says: String, on ground: Ground = .card, action: @escaping () -> Void) {
        self.title = title
        self.says = says
        self.ground = ground
        self.action = action
    }

    public var body: some View {
        Button(action: action) {
            Text(title)
                .foregroundStyle(Neutral.text(scheme).color)
                .padding(.horizontal, 14)
                .frame(minHeight: Self.pill)
                .background((ground == .card ? Neutral.background(scheme) : ConnectionColors.surface(scheme)).color,
                            in: Capsule())
                .frame(minHeight: Self.reach)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(says)
    }
}
