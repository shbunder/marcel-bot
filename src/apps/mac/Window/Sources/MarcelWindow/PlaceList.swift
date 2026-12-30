import PixelKit
import SwiftUI

/// The list of the chosen place: its name, and one line for each thing it has. The chosen line lies on a sheet.
struct PlaceList: View {
    var model: WindowModel
    /// The chosen place, by the name the member gave it.
    var place: Place
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        // Read here, not in a line: a line that was made in the same moment the page changed (a Mac that signs in
        // and opens a page at once) otherwise stays as it was drawn first.
        let chosen = model.page
        return VStack(alignment: .leading, spacing: 2) {
            Text(place.name)
                .font(.headline)
                .foregroundStyle(WindowLook.text(scheme))
                .padding(.horizontal, 10)
                .padding(.bottom, 8)
                .accessibilityAddTraits(.isHeader)
            // A project being made has its name on top and no line under it yet: the form is all there is.
            ForEach(model.making ? [] : model.pages) { page in
                Button { model.open(page) } label: {
                    Text(page.title)
                        .font(.body)
                        .foregroundStyle(WindowLook.text(scheme))
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 7)
                        .background(page == chosen ? WindowLook.sheet(scheme) : .clear)
                        .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(page == chosen ? .isSelected : [])
            }
            Spacer(minLength: 0)
        }
        .padding(.top, WindowLook.gap + 4)
        .padding(.trailing, WindowLook.gap)
        .frame(width: WindowLook.list, alignment: .leading)
    }
}
