import PixelKit
import SwiftUI

/// The list of the chosen place: its name, and one line for each thing it has. The chosen line lies on a sheet.
struct PlaceList: View {
    var model: WindowModel
    /// The chosen place, by the name the member gave it.
    var place: Place
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(place.name)
                .font(.headline)
                .foregroundStyle(WindowLook.text(scheme))
                .padding(.horizontal, 10)
                .padding(.bottom, 8)
                .accessibilityAddTraits(.isHeader)
            ForEach(model.pages) { page in
                Button { model.open(page) } label: {
                    Text(page.title)
                        .font(.body)
                        .foregroundStyle(WindowLook.text(scheme))
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 7)
                        .background(page == model.page ? WindowLook.sheet(scheme) : .clear)
                        .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(page == model.page ? .isSelected : [])
            }
            Spacer(minLength: 0)
        }
        .padding(.top, WindowLook.gap + 4)
        .padding(.trailing, WindowLook.gap)
        .frame(width: WindowLook.list, alignment: .leading)
    }
}
