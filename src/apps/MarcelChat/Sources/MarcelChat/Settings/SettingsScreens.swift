import MarcelCore
import PixelKit
import SwiftUI

/// The app's own few words around a setting. What a setting says, and what is wrong with a value, are the server's.
public enum SettingWords {
    /// A value of this setting as the member reads it. A choice the app knows has the app's own word, the one a
    /// family uses ("Same as this device", "Nederlands"); one it does not know, an exact model included, stands as
    /// the server gives it. A number as written; no number is "No limit". A list with commas.
    public static func words(_ value: SettingValue, key: String = "", kind: Setting.Kind = .text) -> String {
        switch value {
        case .unreadable: ""
        case .none: kind == .number ? String(localized: "No limit", bundle: .module) : ""
        case .text(let text): choice(text, key: key)
        case .number(let number): NSDecimalNumber(decimal: number).stringValue
        case .yesNo(let yes): yes ? String(localized: "Yes", bundle: .module) : String(localized: "No", bundle: .module)
        case .list(let list): list.map { choice($0, key: key) }.joined(separator: ", ")
        }
    }

    /// The app's own word for a choice it knows, by the setting it is a choice of; else the server's word as it is.
    /// The file as text keeps the file's words.
    public static func choice(_ raw: String, key: String) -> String {
        switch (key.split(separator: ".").last.map(String.init) ?? key, raw) {
        case ("look", "device"), ("language", "device"): String(localized: "Same as this device", bundle: .module) // not shown: the file's words
        case ("look", "light"): String(localized: "Light", bundle: .module) // not shown: the file's words
        case ("look", "dark"): String(localized: "Dark", bundle: .module) // not shown: the file's words
        case ("language", "en"): String(localized: "English", bundle: .module) // not shown: the file's words
        case ("language", "nl"): String(localized: "Nederlands", bundle: .module) // not shown: the file's words
        case ("tone", _): Tone(rawValue: raw)?.title ?? raw // not shown: the file's word
        case ("model", "auto"), ("levels", "auto"): String(localized: "Auto", bundle: .module) // not shown: the file's words
        case ("model", "quick"), ("levels", "quick"): String(localized: "Quick", bundle: .module) // not shown: the file's words
        case ("model", "normal"), ("levels", "normal"): String(localized: "Normal", bundle: .module) // not shown: the file's words
        case ("model", "deep"), ("levels", "deep"): String(localized: "Deep", bundle: .module) // not shown: the file's words
        default: raw
        }
    }

    /// What stands in a field for a value: the words to type, so a number as written and nothing for no value.
    public static func typed(_ value: SettingValue) -> String {
        switch value {
        case .text(let text): text
        case .number(let number): NSDecimalNumber(decimal: number).stringValue
        case .none, .unreadable, .yesNo, .list: ""
        }
    }

    /// What the member typed, as the value of a setting of this kind. An empty field is no value. A number is digits,
    /// with at most one comma or point and one or two digits behind it. Anything else is sent as the words typed:
    /// the server then says what is wrong in its own sentence. Never a guess about an amount of money: "1,000" and
    /// "1.000" are not taken for one, nor for a thousand.
    public static func value(typed: String, kind: Setting.Kind) -> SettingValue {
        let words = typed.trimmingCharacters(in: .whitespacesAndNewlines)
        guard kind == .number else { return .text(words) }
        if words.isEmpty { return .none }
        guard words.wholeMatch(of: /[0-9]+([.,][0-9]{1,2})?/) != nil,
              let number = Decimal(string: words.replacingOccurrences(of: ",", with: "."),
                                   locale: Locale(identifier: "en_US_POSIX")) // not shown: a locale's name
        else { return .text(words) }
        return .number(number)
    }

    /// One line for each thing a wrong value can do, in the order the server names them. `family`: the file is about
    /// every member, so "yours" would not be right. A word this version does not know still says to take care.
    public static func risks(_ risks: [String], family: Bool = false) -> [String] {
        risks.map { risk in
            switch risk {
            case "money": String(localized: "A wrong value here can cost money.", bundle: .module) // not shown: the server's word
            case "share": // not shown: the server's word
                family
                    ? String(localized: "A wrong value here can show something of a member to somebody else.", bundle: .module)
                    : String(localized: "A wrong value here can show something of yours to somebody else.", bundle: .module)
            case "send": String(localized: "A wrong value here can send something in your name.", bundle: .module) // not shown: the server's word
            default: String(localized: "Take care with this one.", bundle: .module)
            }
        }
    }

    /// What a value of this setting is called in a sentence: its words in quotes. An empty text is "nothing".
    static func named(_ value: SettingValue, key: String = "", kind: Setting.Kind = .text) -> String {
        let words = words(value, key: key, kind: kind)
        return words.isEmpty ? String(localized: "nothing", bundle: .module) : String(localized: "“\(words)”", bundle: .module)
    }

    /// Keeping what the member gave, over what somebody else saved meanwhile: says what becomes of both.
    public static func keepMine(_ mine: SettingValue, over theirs: SettingValue, key: String = "",
                                kind: Setting.Kind = .text) -> String {
        String(localized: "Save \(named(mine, key: key, kind: kind)). It replaces \(named(theirs, key: key, kind: kind)).",
               bundle: .module)
    }

    /// Letting go of what the member gave: says what becomes of both.
    public static func letGo(_ mine: SettingValue, for theirs: SettingValue, key: String = "",
                             kind: Setting.Kind = .text) -> String {
        String(localized: "Leave it at \(named(theirs, key: key, kind: kind)). \(named(mine, key: key, kind: kind)) is not saved.",
               bundle: .module)
    }
}

/// One file of settings as a list: what was changed first, then the rest. Each setting is one line of a card, with
/// its short name and its value, and opens where it stands.
public struct SettingsFileContent: View {
    var name: String
    var model: SettingsModel
    /// Whether the settings that were not changed and have no risk show too. They are there when looked for: by
    /// "And … more" here, or by their words in the field that finds a setting.
    @State private var showsAll: Bool
    @Environment(\.colorScheme) private var scheme

    public init(name: String, model: SettingsModel, showsAll: Bool = false) {
        self.name = name
        self.model = model
        _showsAll = State(initialValue: showsAll)
    }

    public var body: some View {
        let shown = showsAll ? model.shown(name) : model.onThePage(name)
        let more = model.foundBySearchOnly(name).count
        VStack(alignment: .leading, spacing: 20) {
            if let problem = model.problem(of: name) { WarningBox(text: problem) }
            ForEach(Array(model.mistakes(in: name).enumerated()), id: \.offset) { _, mistake in
                WarningBox(text: mistake.says)
            }
            if !shown.isEmpty { SettingRows(settings: shown, file: name, model: model) }
            if more > 0 {
                Button(showsAll ? String(localized: "Show fewer", bundle: .module)
                    : String(localized: "And \(more) more", bundle: .module)) { showsAll.toggle() }
                    .buttonStyle(.plain)
                    .font(.subheadline)
                    .foregroundStyle(Neutral.quiet(scheme).color)
                    .frame(minHeight: 32)
                    .contentShape(Rectangle())
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// Settings as the lines of one grey card, as the rows of "Your Marcel" and of "Devices" are.
struct SettingRows: View {
    var settings: [Setting]
    var file: String
    var model: SettingsModel

    var body: some View {
        RowCard(items: settings) { SettingView(setting: $0, file: file, model: model) }
    }
}

/// The field that finds a setting: a magnifying glass, the words, and a cross that empties it.
public struct FindASettingField: View {
    @Binding var words: String
    /// What the field stands on, where the usual shade would not show: the bar on top of the Mac's window.
    var ground: Color?
    @Environment(\.colorScheme) private var scheme
    @Environment(\.fieldsDrawnStill) private var still

    public init(words: Binding<String>, ground: Color? = nil) {
        _words = words
        self.ground = ground
    }

    public static var title: String { String(localized: "Find a setting", bundle: .module) }

    public var body: some View {
        HStack(spacing: 8) {
            Image(systemName: "magnifyingglass").foregroundStyle(Neutral.quiet(scheme).color).accessibilityHidden(true)
            if still {
                // A picture cannot draw a field that takes the keyboard: the words, or what the field asks for.
                Text(words.isEmpty ? Self.title : words)
                    .foregroundStyle((words.isEmpty ? Neutral.quiet(scheme) : Neutral.text(scheme)).color)
                    .frame(maxWidth: .infinity, alignment: .leading)
            } else {
                TextField(Self.title, text: $words, prompt: Text(Self.title).foregroundStyle(Neutral.quiet(scheme).color))
                    .textFieldStyle(.plain)
                    .autocorrectionDisabled()
                    #if os(iOS)
                    .textInputAutocapitalization(.never)
                    #endif
                    .foregroundStyle(Neutral.text(scheme).color)
                    .accessibilityLabel(Self.title)
            }
            if !words.isEmpty {
                Button { words = "" } label: {
                    Image(systemName: "xmark.circle.fill").foregroundStyle(Neutral.quiet(scheme).color)
                }
                .buttonStyle(.plain)
                .accessibilityLabel(String(localized: "Empty the field", bundle: .module))
            }
        }
        .padding(.horizontal, 14)
        .frame(minHeight: 36)
        .background(ground ?? ConnectionColors.surface(scheme).color, in: Capsule())
    }
}

/// What the field found: each setting under the name of the file it is in, to open and change right there.
public struct SettingsFoundContent: View {
    var words: String
    var model: SettingsModel
    var projects: [Project]
    @Environment(\.colorScheme) private var scheme

    public init(words: String, model: SettingsModel, projects: [Project] = []) {
        self.words = words
        self.model = model
        self.projects = projects
    }

    /// What a file is called above what was found in it: a project by its name.
    public static func title(of file: String, projects: [Project]) -> String {
        if file == SettingsModel.mine { return String(localized: "Your settings", bundle: .module) }
        if file == SettingsModel.family { return SettingsListContent.familysTitle }
        let project = projects.first { $0.id == SettingsModel.project(ofFile: file) }
        return project?.name ?? file
    }

    public var body: some View {
        let found = model.find(words)
        let files = model.files.filter { file in found.contains { $0.file == file } }
        VStack(alignment: .leading, spacing: 20) {
            if found.isEmpty {
                Text("No setting has these words.", bundle: .module)
                    .foregroundStyle(Neutral.quiet(scheme).color)
                    .fixedSize(horizontal: false, vertical: true)
            }
            ForEach(files, id: \.self) { file in
                VStack(alignment: .leading, spacing: 10) {
                    GroupLabel(text: Self.title(of: file, projects: projects))
                    // In the family's file a short name says what, not whose: each stands under whom it is about.
                    ForEach(SettingsModel.groups(of: found.filter { $0.file == file }.map(\.setting))) { group in
                        if let title = group.title { AboutLabel(text: title) }
                        SettingRows(settings: group.settings, file: file, model: model)
                    }
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// "Settings" on the iPhone, behind "Your Marcel": the member's own file, and a row for each project that has one.
public struct SettingsListContent: View {
    var model: SettingsModel
    var projects: [Project]
    var back: (() -> Void)?
    /// Opens the settings of a project, by its file.
    var open: (String) -> Void
    /// The words in the field that finds a setting. While there are any, what was found stands in place of the list.
    @State private var words: String

    public init(model: SettingsModel, projects: [Project] = [], finding words: String = "", back: (() -> Void)? = nil,
                open: @escaping (String) -> Void = { _ in }) {
        self.model = model
        self.projects = projects
        self.back = back
        self.open = open
        _words = State(initialValue: words)
    }

    /// The projects the server names a file for, in its order, each with its file.
    private var files: [ProjectFile] {
        model.files.compactMap { file in
            guard let id = SettingsModel.project(ofFile: file), let project = projects.first(where: { $0.id == id })
            else { return nil }
            return ProjectFile(id: file, name: project.name)
        }
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 24) {
            ScreenHeader(title: String(localized: "Settings", bundle: .module), back: back)
            FindASettingField(words: $words)
            if let problem = model.problem { WarningBox(text: problem) }
            if words.trimmingCharacters(in: .whitespaces).isEmpty {
                SettingsFileContent(name: SettingsModel.mine, model: model)
                // Only for the owner and parents: the server names the family's file for nobody else.
                if model.files.contains(SettingsModel.family) {
                    VStack(alignment: .leading, spacing: 10) {
                        GroupLabel(text: String(localized: "Of the family", bundle: .module))
                        RowCard(items: [ProjectFile(id: SettingsModel.family, name: Self.familysTitle)]) { file in
                            ValueRow(title: file.name, value: "") { open(file.id) }
                        }
                    }
                }
                if !files.isEmpty {
                    VStack(alignment: .leading, spacing: 10) {
                        GroupLabel(text: String(localized: "Of a project", bundle: .module))
                        RowCard(items: files) { file in
                            ValueRow(title: file.name, value: "") { open(file.id) }
                        }
                    }
                }
            } else {
                SettingsFoundContent(words: words, model: model, projects: projects)
            }
        }
        // The field looks in every file: they are read once somebody types.
        .task(id: words.isEmpty) { if !words.isEmpty { await model.openAll() } }
        .onDisappear { model.leftThePage() }
    }

    /// What the family's file is called, on its row and above its page.
    public static var familysTitle: String { String(localized: "The family's settings", bundle: .module) }

    struct ProjectFile: Identifiable, Equatable {
        var id: String
        var name: String
    }
}

/// The settings of one project, on the iPhone: its name on top, then its file.
public struct SettingsOfAProjectContent: View {
    var file: String
    var model: SettingsModel
    var projects: [Project]
    var showsAll: Bool
    var back: (() -> Void)?
    /// Opens the form for a new account of the family, one step down.
    var addAccount: (() -> Void)?

    public init(file: String, model: SettingsModel, projects: [Project] = [], showsAll: Bool = false,
                back: (() -> Void)? = nil, addAccount: (() -> Void)? = nil) {
        self.file = file
        self.model = model
        self.projects = projects
        self.showsAll = showsAll
        self.back = back
        self.addAccount = addAccount
    }

    public var body: some View {
        let project = projects.first { $0.id == SettingsModel.project(ofFile: file) }
        let isFamily = file == SettingsModel.family
        VStack(alignment: .leading, spacing: 24) {
            ScreenHeader(title: isFamily ? SettingsListContent.familysTitle
                             : project?.name ?? String(localized: "Settings", bundle: .module),
                         subtitle: isFamily ? nil : String(localized: "Settings", bundle: .module), back: back)
            SettingsListOf(name: file, model: model, showsAll: showsAll, addAccount: addAccount)
        }
        .onDisappear { model.leftThePage() }
    }
}

/// One setting as a line of a list: its short name, and its value in grey, dark when it was changed. A tap opens it
/// where it stands: the server's line of explanation, the choices or the field, and under them what needs saying: a
/// mistake, a value that was not saved, a value somebody else saved meanwhile, a risk, and the way back to normal.
/// Which one is open is the model's to say: one at a time, and always what needs the member.
struct SettingView: View {
    var setting: Setting
    var file: String
    var model: SettingsModel
    @State private var draft = ""
    @Environment(\.colorScheme) private var scheme
    @Environment(\.dynamicTypeSize) private var textSize

    private var key: String { setting.key }
    private var isOpen: Bool { model.showsOpen(key, in: file) }
    private var kept: SettingsModel.Kept? { model.kept(key, in: file) }
    private var isSaving: Bool { model.isSaving(key, in: file) }
    /// What a field holds: what the member gave or is typing while that is not saved, else what the server has.
    private var inTheField: SettingValue { kept?.becomes ?? model.draft(key, in: file) ?? setting.value }
    /// What a choice shows: what the server has, and what the member gave only while it is on its way.
    private var chosen: SettingValue { model.chosen(key, in: file) ?? setting.value }

    private func words(_ value: SettingValue) -> String { SettingWords.words(value, key: key, kind: setting.kind) }
    private func named(_ value: SettingValue) -> String { SettingWords.named(value, key: key, kind: setting.kind) }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            line
            if isOpen {
                opened
                    .padding(.horizontal, 16)
                    .padding(.bottom, 14)
                    .environment(\.ground, .card)
                    .disabled(isSaving)
            }
        }
        .onChange(of: inTheField, initial: true) { _, now in
            // A field somebody is typing in is theirs: only what the model holds for it puts other words there.
            if SettingWords.value(typed: draft, kind: setting.kind) != now { draft = SettingWords.typed(now) }
        }
        .onChange(of: draft) { _, _ in
            if let typed = typedNow { model.typed(key, typed, in: file) }
        }
    }

    // MARK: The line

    /// The line of a setting: its name, its value, and a mark that it opens. At normal text sizes always one line: a
    /// long value is cut. At the largest sizes the value stands under the name, on as many lines as it needs.
    private var line: some View {
        Button { model.tapped(key, in: file) } label: {
            HStack(spacing: 12) {
                if textSize.isAccessibilitySize {
                    VStack(alignment: .leading, spacing: 4) {
                        nameText
                        valueText
                    }
                    .fixedSize(horizontal: false, vertical: true)
                    Spacer(minLength: 0)
                } else {
                    nameText.fixedSize(horizontal: false, vertical: true).layoutPriority(1)
                    Spacer(minLength: 0)
                    valueText.lineLimit(1).truncationMode(.tail)
                }
                Image(systemName: isOpen ? "chevron.up" : "chevron.down")
                    .font(.footnote.weight(.semibold))
                    .foregroundStyle(Neutral.quiet(scheme).color)
                    .accessibilityHidden(true)
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 8)
            .frame(minHeight: PixelMetrics.minTapTarget + 8)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(spoken)
        .accessibilityValue(words(setting.value))
    }

    /// What VoiceOver calls the line. In the family's file a name says what, not whose: whom it is about goes first.
    private var spoken: String {
        setting.about.map { $0 + ", " + setting.name } ?? setting.name // not shown: two texts joined for VoiceOver
    }

    private var nameText: some View { Text(setting.name).foregroundStyle(Neutral.text(scheme).color) }

    /// The value as the server has it. Dark when it is another than the normal one: what was changed is told by
    /// that, and by standing first.
    @ViewBuilder private var valueText: some View {
        let value = words(setting.value)
        if !value.isEmpty {
            Text(value).foregroundStyle((setting.changed ? Neutral.text(scheme) : Neutral.quiet(scheme)).color)
        }
    }

    // MARK: Open

    private var opened: some View {
        VStack(alignment: .leading, spacing: 8) {
            control
            // What is wrong stands right under the value it is about.
            if let mistake = model.mistake(key, in: file) { WarningBox(text: mistake) }
            if let kept, let theirs = kept.theirs {
                choice(mine: kept.becomes, theirs: theirs)
            } else {
                if let kept, let reason = kept.reason { notSaved(kept.becomes, reason) }
                if let typed = typedNow, typed != setting.value {
                    // An emptied field of a number is not nothing to spend: it is no limit at all.
                    if typed == .none, setting.kind == .number {
                        quiet(String(localized: "Empty means no limit.", bundle: .module))
                    }
                    small(String(localized: "Save", bundle: .module)) { send(typed) }
                }
                risks
            }
            if setting.changed, setting.canChange, kept == nil {
                backToNormal
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    // MARK: The control, by kind

    @ViewBuilder private var control: some View {
        if setting.value == .unreadable {
            label
            quiet(String(localized: "This version of the app cannot show this value.", bundle: .module))
        } else if !setting.canChange {
            // It only shows how things are: its value stands on the line, its sentence here.
            label
        } else {
            switch setting.kind {
            case .yesNo: yesNo
            case .choice: chips(many: false)
            case .choices: chips(many: true)
            case .text, .number, .time, .other: typed
            }
        }
    }

    private var label: some View {
        Text(setting.says)
            .font(.footnote)
            .foregroundStyle(Neutral.quiet(scheme).color)
            .fixedSize(horizontal: false, vertical: true)
    }

    /// What stands in the field as a value, for a setting that is typed; nil for one that is chosen or switched.
    private var typedNow: SettingValue? {
        guard setting.canChange, setting.value != .unreadable else { return nil }
        switch setting.kind {
        case .text, .number, .time, .other: return SettingWords.value(typed: draft, kind: setting.kind)
        case .yesNo, .choice, .choices: return nil
        }
    }

    /// The field. An empty one of a number shows "No limit" in grey: that is what it means.
    private var typed: some View {
        EntryField(label: setting.says, text: $draft,
                   example: setting.kind == .number ? SettingWords.words(.none, kind: .number) : nil)
            .onSubmit { if let now = typedNow, now != setting.value { send(now) } }
    }

    /// What a wrong value here can do, one line each.
    private var risks: some View {
        ForEach(SettingWords.risks(setting.risks, family: file == SettingsModel.family), id: \.self) { line in
            quiet(line)
        }
    }

    /// Yes or no, as two choices: the chosen one dark, as every other choice is.
    private var yesNo: some View {
        VStack(alignment: .leading, spacing: 6) {
            label
            HStack(spacing: 8) {
                ForEach([true, false], id: \.self) { yes in
                    let word = words(.yesNo(yes))
                    ChoiceChip(word: word, isOn: chosen == .yesNo(yes), wide: false,
                               label: setting.says + ": " + word) { send(.yesNo(yes)) } // not shown: two texts joined for VoiceOver
                }
            }
        }
    }

    /// The choices side by side, or under each other where they do not fit. More than four, such as the eight AI
    /// companies, go on in a next row instead, as on the page of a new account. One of them for a `choice`, some of
    /// them for `choices`. A value that is none of the choices, such as an exact model, stands first as it is.
    private func chips(many: Bool) -> some View {
        let picked: [String] = {
            switch chosen {
            case .list(let list): list
            case .text(let one): [one]
            default: []
            }
        }()
        let offered = setting.choices ?? []
        let all = picked.filter { !offered.contains($0) && !$0.isEmpty } + offered
        func tap(_ choice: String) {
            guard many else { return send(.text(choice)) }
            // In the server's own order, each once.
            let next = offered.filter { $0 == choice ? !picked.contains($0) : picked.contains($0) }
            send(.list(next))
        }
        return VStack(alignment: .leading, spacing: 6) {
            label
            if all.count > FlowOfChoices.few {
                FlowOfChoices(choices: all, isOn: { picked.contains($0) }, word: { SettingWords.choice($0, key: key) },
                              says: setting.says) { tap($0) }
            } else {
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: 8) { ForEach(all, id: \.self) { chip($0, isOn: picked.contains($0), wide: false) { tap($0) } } }
                    VStack(spacing: 8) { ForEach(all, id: \.self) { chip($0, isOn: picked.contains($0), wide: true) { tap($0) } } }
                }
            }
        }
    }

    private func chip(_ choice: String, isOn: Bool, wide: Bool, tap: @escaping (String) -> Void) -> some View {
        let word = SettingWords.choice(choice, key: key)
        return ChoiceChip(word: word, isOn: isOn, wide: wide,
                          label: setting.says + ": " + word) { tap(choice) } // not shown: two texts joined for VoiceOver
    }

    // MARK: Under the control

    /// Somebody saved another value for this setting meanwhile. Both stand here, and nothing is sent until the
    /// member chooses; each button says what becomes of both values. A risk is said again before a value is saved
    /// over another.
    private func choice(mine: SettingValue, theirs: SettingValue) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("You gave \(named(mine)). Meanwhile it was saved as \(named(theirs)).", bundle: .module)
                .font(.subheadline)
                .foregroundStyle(Neutral.text(scheme).color)
                .fixedSize(horizontal: false, vertical: true)
            risks
            WideButton(title: SettingWords.keepMine(mine, over: theirs, key: key, kind: setting.kind), isMain: false) {
                Task { await model.keepMine(key, in: file) }
            }
            WideButton(title: SettingWords.letGo(mine, for: theirs, key: key, kind: setting.kind), isMain: false) {
                model.letGo(key, in: file)
            }
        }
    }

    /// What the member gave was not saved, and why, beside the setting it is about. A switch or a choice shows what
    /// the server has meanwhile, so the value given stands here by name, to try again.
    private func notSaved(_ value: SettingValue, _ reason: String) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            WarningBox(bold: String(localized: "\(named(value)) is not saved.", bundle: .module), text: reason)
            small(String(localized: "Try again", bundle: .module)) { Task { await model.keepMine(key, in: file) } }
        }
    }

    private func quiet(_ line: String) -> some View {
        Text(line)
            .font(.footnote)
            .foregroundStyle(Neutral.quiet(scheme).color)
            .fixedSize(horizontal: false, vertical: true)
    }

    /// The way back to the normal value, as grey words: there for who looks for it, quiet for who does not. Still a
    /// button to VoiceOver, and as high to press as a small action in a row: what a finger needs on the iPhone, the
    /// Mac's own height on the Mac, where more would leave a gap under every changed setting.
    private var backToNormal: some View {
        Button { send(.none) } label: {
            Text("Back to normal: \(named(setting.normal))", bundle: .module)
                .font(.subheadline)
                .foregroundStyle(Neutral.quiet(scheme).color)
                .multilineTextAlignment(.leading)
                .fixedSize(horizontal: false, vertical: true)
                .frame(minHeight: RowAction.reach, alignment: .leading)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }

    /// A small button without a colour: "Save", "Try again". In the page's own grey: it stands on the card.
    private func small(_ title: String, action: @escaping () -> Void) -> some View {
        Button(title, action: action)
            .buttonStyle(.plain)
            .font(.subheadline)
            .foregroundStyle(Neutral.text(scheme).color)
            .padding(.horizontal, 14)
            .frame(minHeight: 32)
            .background(Neutral.background(scheme).color, in: Capsule())
            .contentShape(Capsule())
    }

    private func send(_ value: SettingValue) {
        Task { await model.change(key, to: value, in: file) }
    }
}
