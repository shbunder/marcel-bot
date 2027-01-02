import MarcelChat
import MarcelCore
import PixelKit
import AppKit
import SwiftUI

/// The member's own settings, in the middle: as a list, or as the file itself.
struct SettingsPage: View {
    var settings: SettingsModel

    var body: some View {
        ScrollView {
            SettingsPageContent(settings: settings)
                .padding(28)
                .frame(maxWidth: 520, alignment: .leading)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
        .task {
            await settings.reload()
            await settings.open(SettingsModel.mine)
            // For the owner and parents the server names the family's file too.
            if settings.files.contains(SettingsModel.family) { await settings.open(SettingsModel.family) }
        }
        .onDisappear { settings.leftThePage() }
    }
}

/// What the page shows, with nothing behind it: the tests draw it as it is.
struct SettingsPageContent: View {
    var settings: SettingsModel
    @State var asAFile = false
    @State var familyAsAFile = false
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        VStack(alignment: .leading, spacing: 24) {
            ScreenHeader(title: Page.settings.title)
            if let problem = settings.problem { WarningBox(text: problem) }
            ListOrFile(name: SettingsModel.mine, settings: settings, asAFile: $asAFile)
            // Only the owner and parents have it: for them the server names the file.
            if settings.files.contains(SettingsModel.family), settings.file(SettingsModel.family) != nil {
                Text(SettingsListContent.familysTitle)
                    .font(.title2.weight(.bold))
                    .foregroundStyle(WindowLook.text(scheme))
                    .padding(.top, 12)
                    .accessibilityAddTraits(.isHeader)
                ListOrFile(name: SettingsModel.family, settings: settings, asAFile: $familyAsAFile)
            }
        }
    }
}

/// One file of settings in either of its two forms: the list, or the file as text. The same settings, whichever
/// form: the server writes the text from the values.
struct ListOrFile: View {
    var name: String
    var settings: SettingsModel
    @Binding var asAFile: Bool
    /// The form for a new account of the family, one step down: a sheet over the page.
    @State private var addingAccount = false
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        VStack(alignment: .leading, spacing: 20) {
            HStack(spacing: 8) {
                form(String(localized: "As a list", bundle: .module), isOn: !asAFile) { asAFile = false }
                form(String(localized: "As a file", bundle: .module), isOn: asAFile) { asAFile = true }
            }
            if asAFile {
                SettingsTextContent(name: name, settings: settings)
            } else {
                SettingsListOf(name: name, model: settings) { addingAccount = true }
            }
        }
        .sheet(isPresented: $addingAccount) {
            ScrollView {
                NewAccountContent(model: settings, back: { addingAccount = false }, done: { addingAccount = false })
                    .padding(28)
            }
            .frame(width: 460, height: 620)
            .background(WindowLook.sheet(scheme))
        }
    }

    private func form(_ title: String, isOn: Bool, action: @escaping () -> Void) -> some View {
        Button(title, action: action)
            .buttonStyle(.plain)
            .font(.subheadline.weight(isOn ? .semibold : .regular))
            // The chosen one is dark, as every chosen word is.
            .foregroundStyle(isOn ? WindowLook.sheet(scheme) : WindowLook.quiet(scheme))
            .padding(.horizontal, 14)
            .frame(minHeight: 30)
            .background(isOn ? WindowLook.text(scheme) : .clear, in: Capsule())
            .contentShape(Capsule())
            .accessibilityAddTraits(isOn ? .isSelected : [])
    }
}

/// A file of settings as text: JSON with a line of explanation above each setting, as the server writes it. What is
/// typed is saved whole. Mistakes come back all together, each with its line, in the server's words.
struct SettingsTextContent: View {
    var name: String
    var settings: SettingsModel
    @Environment(\.colorScheme) private var scheme
    @Environment(\.textDrawnStill) private var still

    private var saved: String { settings.file(name)?.text ?? "" }
    private var kept: SettingsModel.KeptText? { settings.keptText(in: name) }
    /// What is typed lives in the model, not here: it is still there after "As a list", another page or the search,
    /// and is not lost when the file changes elsewhere.
    private var typed: Binding<String> {
        Binding(get: { settings.textShown(in: name) }, set: { settings.typeText($0, in: name) })
    }

    /// The text to type in. A picture cannot draw a field that takes the keyboard: there it is the words alone.
    @ViewBuilder private var editor: some View {
        if still {
            Text(typed.wrappedValue).frame(maxWidth: .infinity, alignment: .topLeading)
        } else {
            PlainTextEditor(text: typed, label: String(localized: "The file as text", bundle: .module))
        }
    }

    var body: some View {
        let text = typed.wrappedValue
        VStack(alignment: .leading, spacing: 12) {
            if let problem = settings.problem(of: name) { WarningBox(text: problem) }
            editor
                .font(.system(.callout, design: .monospaced))
                .foregroundStyle(WindowLook.text(scheme))
                .padding(12)
                .frame(minHeight: 320, alignment: .topLeading)
                .background(Neutral.field(scheme).color, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
            ForEach(Array(settings.textMistakes(in: name).enumerated()), id: \.offset) { _, mistake in
                WarningBox(bold: Self.at(mistake, in: text), text: mistake.says)
            }
            if let kept, let theirs = kept.theirs {
                savedMeanwhile(theirs)
            } else if text != saved {
                if let reason = kept?.reason {
                    WarningBox(bold: String(localized: "The file is not saved.", bundle: .module), text: reason)
                }
                HStack(spacing: 8) {
                    small(String(localized: "Save the file", bundle: .module)) {
                        Task { await settings.write(text, to: name) }
                    }
                    small(String(localized: "Put back what is saved", bundle: .module)) {
                        settings.letGoOfText(in: name)
                    }
                }
            }
        }
        .disabled(settings.isWriting(name))
    }

    /// Where a mistake is: the number of its line in what was typed, and that line itself, so that it is found at a
    /// glance. Nothing for a mistake that is about no line, such as a setting the text leaves out.
    static func at(_ mistake: SettingsMistake, in typed: String) -> String? {
        guard mistake.line > 0 else { return nil }
        let lines = typed.split(separator: "\n", omittingEmptySubsequences: false)
        let number = String(localized: "Line \(mistake.line)", bundle: .module)
        guard lines.indices.contains(mistake.line - 1) else { return number }
        let line = lines[mistake.line - 1].trimmingCharacters(in: .whitespaces)
        return line.isEmpty ? number : number + ": " + line // not shown: a sign between the two
    }

    /// Somebody saved the file meanwhile. What they saved stands under what the member typed, and nothing is sent
    /// until the member chooses; each button says what becomes of both texts.
    private func savedMeanwhile(_ theirs: String) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("As it was saved meanwhile:", bundle: .module)
                .font(.subheadline)
                .foregroundStyle(WindowLook.text(scheme))
            Text(theirs)
                .font(.system(.callout, design: .monospaced))
                .foregroundStyle(WindowLook.quiet(scheme))
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(12)
                .background(Neutral.field(scheme).color, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
            WideButton(title: String(localized: "Save what I typed. It replaces what was saved meanwhile.", bundle: .module),
                       isMain: false) { Task { await settings.keepMyText(in: name) } }
            WideButton(title: String(localized: "Leave it as it was saved meanwhile. What I typed is not saved.", bundle: .module),
                       isMain: false) { settings.letGoOfText(in: name) }
        }
    }

    private func small(_ title: String, action: @escaping () -> Void) -> some View {
        Button(title, action: action)
            .buttonStyle(.plain)
            .font(.subheadline)
            .foregroundStyle(WindowLook.text(scheme))
            .padding(.horizontal, 14)
            .frame(minHeight: 32)
            .background(Neutral.field(scheme).color, in: Capsule())
            .contentShape(Capsule())
    }
}

/// What the field on top found, in the middle: each setting under the name of its file, to change right there.
struct FoundPage: View {
    var words: String
    var settings: SettingsModel
    var projects: [Project]

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 24) {
                ScreenHeader(title: FindASettingField.title)
                SettingsFoundContent(words: words, model: settings, projects: projects)
            }
            .padding(28)
            .frame(maxWidth: 520, alignment: .leading)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .onDisappear { settings.leftThePage() }
        // The field looks in every file the member has.
        .task {
            await settings.reload()
            await settings.openAll()
        }
    }
}

extension EnvironmentValues {
    /// Whether a text to type in is drawn as its words alone, for a picture.
    @Entry var textDrawnStill = false
}

/// A field for a file: what is typed stays as it is typed. macOS makes typed quotes curly, two hyphens a dash and
/// corrects spelling; in a file of settings each of those is a mistake the member did not make.
struct PlainTextEditor: NSViewRepresentable {
    @Binding var text: String
    /// What VoiceOver calls the field. A label given in SwiftUI does not reach the text view inside.
    var label: String

    /// A text view that changes nothing of what is typed, in a font whose letters are all as wide.
    static func asTyped(_ view: NSTextView) {
        view.isRichText = false
        view.isAutomaticQuoteSubstitutionEnabled = false
        view.isAutomaticDashSubstitutionEnabled = false
        view.isAutomaticTextReplacementEnabled = false
        view.isAutomaticSpellingCorrectionEnabled = false
        view.isAutomaticLinkDetectionEnabled = false
        view.isContinuousSpellCheckingEnabled = false
        view.isGrammarCheckingEnabled = false
        view.smartInsertDeleteEnabled = false
        view.allowsUndo = true
        view.drawsBackground = false
        view.textContainerInset = .zero
        view.font = .monospacedSystemFont(ofSize: NSFont.preferredFont(forTextStyle: .callout).pointSize, weight: .regular)
        view.textColor = .labelColor
    }

    func makeCoordinator() -> Coordinator { Coordinator(text: $text) }

    func makeNSView(context: Context) -> NSScrollView {
        let scroll = NSTextView.scrollableTextView()
        scroll.drawsBackground = false
        scroll.hasVerticalScroller = true
        if let view = scroll.documentView as? NSTextView {
            Self.asTyped(view)
            view.setAccessibilityLabel(label)
            view.delegate = context.coordinator
            view.string = text
        }
        return scroll
    }

    func updateNSView(_ scroll: NSScrollView, context: Context) {
        context.coordinator.text = $text
        // Only what somebody else put there: typing must not move the cursor.
        guard let view = scroll.documentView as? NSTextView, view.string != text else { return }
        view.string = text
    }

    @MainActor
    final class Coordinator: NSObject, NSTextViewDelegate {
        var text: Binding<String>

        init(text: Binding<String>) { self.text = text }

        func textDidChange(_ notification: Notification) {
            guard let view = notification.object as? NSTextView else { return }
            text.wrappedValue = view.string
        }
    }
}
