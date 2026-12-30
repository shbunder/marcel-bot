import AvatarKit
import PixelKit
import SwiftUI

/// The strip at the left: one avatar for each place, Marcel first, then each project with its sidekick's avatar. An
/// avatar stands on the window's ground with no colour behind it; the chosen one lies on a sheet. Only places that
/// work are here: there is no button that does nothing yet.
struct Strip: View {
    var model: WindowModel
    /// Marcel as the member made it: its name and look.
    var marcel: Place
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        VStack(spacing: WindowLook.gap) {
            ForEach(model.places.map { $0.id == marcel.id ? marcel : $0 }) { place in
                Button { model.choose(place.id) } label: {
                    AvatarStillView(look: place.avatar, box: WindowLook.stripAvatar)
                        .frame(width: 52, height: 52)
                        .background(place.id == model.chosen ? WindowLook.sheet(scheme) : .clear)
                        .clipShape(RoundedRectangle(cornerRadius: WindowLook.corner, style: .continuous))
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(place.name)
                .accessibilityAddTraits(place.id == model.chosen ? .isSelected : [])
                .help(place.name)
            }
            Spacer(minLength: 0)
        }
        .padding(.top, WindowLook.gap)
        .frame(width: WindowLook.strip)
        .accessibilityElement(children: .contain)
        .accessibilityLabel(String(localized: "Places", bundle: .module))
    }
}
