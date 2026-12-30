import MarcelCore
import PixelKit
import SwiftUI

/// The app's own few words around a setting. What a setting says, and what is wrong with a value, are the server's.
public enum SettingWords {
    /// A value as the member reads it: a word as it is, a number as written, a list with commas. Nothing for no value.
    public static func words(_ value: SettingValue) -> String {
        switch value {
        case .none, .unreadable: ""
        case .text(let text): text
        case .number(let number): NSDecimalNumber(decimal: number).stringValue
        case .yesNo(let yes): yes ? String(localized: "Yes", bundle: .module) : String(localized: "No", bundle: .module)
        case .list(let list): list.joined(separator: ", ")
        }
    }

    /// What the member typed, as the value of a setting of this kind. An empty field is no value. What is no number
    /// is sent as the words it is: the server then says what is wrong, in its own sentence.
    public static func value(typed: String, kind: Setting.Kind) -> SettingValue {
        let words = typed.trimmingCharacters(in: .whitespacesAndNewlines)
        guard kind == .number else { return .text(words) }
        if words.isEmpty { return .none }
        let plain = words.replacingOccurrences(of: ",", with: ".")
        guard plain.allSatisfy({ $0.isNumber || $0 == "." }), plain.filter({ $0 == "." }).count <= 1,
              let number = Decimal(string: plain, locale: Locale(identifier: "en_US_POSIX")) // not shown: a locale's name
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

    /// What a value is called in a sentence: itself in quotes, or "nothing" for none.
    static func named(_ value: SettingValue) -> String {
        let words = words(value)
        return words.isEmpty ? String(localized: "nothing", bundle: .module) : String(localized: "“\(words)”", bundle: .module)
    }

    /// Keeping what the member gave, over what somebody else saved meanwhile: says what becomes of both.
    public static func keepMine(_ mine: SettingValue, over theirs: SettingValue) -> String {
        String(localized: "Save \(named(mine)). It replaces \(named(theirs)).", bundle: .module)
    }

    /// Letting go of what the member gave: says what becomes of both.
    public static func letGo(_ mine: SettingValue, for theirs: SettingValue) -> String {
        String(localized: "Leave it at \(named(theirs)). \(named(mine)) is not saved.", bundle: .module)
    }
}

/// One file of settings as a list: what was changed first, then the rest. Each setting has the server's one line
/// above it, as in the file itself, and is changed right there.
public struct SettingsFileContent: View {
    var name: String
    var model: SettingsModel
    @Environment(\.colorScheme) private var scheme

    public init(name: String, model: SettingsModel) {
        self.name = name
        self.model = model
    }

    public var body: some View {
        let shown = model.shown(name)
        let changed = shown.filter(\.changed)
        let rest = shown.filter { !$0.changed }
        VStack(alignment: .leading, spacing: 20) {
            if let problem = model.problem(of: name) { WarningBox(text: problem) }
            ForEach(Array(model.mistakes(in: name).enumerated()), id: \.offset) { _, mistake in
                WarningBox(text: mistake.says)
            }
            if !changed.isEmpty {
                GroupLabel(text: String(localized: "Changed", bundle: .module))
                ForEach(changed) { SettingView(setting: $0, file: name, model: model) }
            }
            if !rest.isEmpty {
                if !changed.isEmpty { GroupLabel(text: String(localized: "Not changed", bundle: .module)) }
                ForEach(rest) { SettingView(setting: $0, file: name, model: model) }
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

    public init(model: SettingsModel, projects: [Project] = [], back: (() -> Void)? = nil,
                open: @escaping (String) -> Void = { _ in }) {
        self.model = model
        self.projects = projects
        self.back = back
        self.open = open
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
            if let problem = model.problem { WarningBox(text: problem) }
            SettingsFileContent(name: SettingsModel.mine, model: model)
            if !files.isEmpty {
                VStack(alignment: .leading, spacing: 10) {
                    GroupLabel(text: String(localized: "Of a project", bundle: .module))
                    RowCard(items: files) { file in
                        ValueRow(title: file.name, value: "") { open(file.id) }
                    }
                }
            }
        }
    }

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
    var back: (() -> Void)?

    public init(file: String, model: SettingsModel, projects: [Project] = [], back: (() -> Void)? = nil) {
        self.file = file
        self.model = model
        self.projects = projects
        self.back = back
    }

    public var body: some View {
        let project = projects.first { $0.id == SettingsModel.project(ofFile: file) }
        VStack(alignment: .leading, spacing: 24) {
            ScreenHeader(title: project?.name ?? String(localized: "Settings", bundle: .module),
                         subtitle: String(localized: "Settings", bundle: .module), back: back)
            SettingsFileContent(name: file, model: model)
        }
    }
}

/// One setting: what it says, its value to change, and under it what needs saying: a risk, a mistake, a value
/// somebody else saved meanwhile, and the way back to normal.
struct SettingView: View {
    var setting: Setting
    var file: String
    var model: SettingsModel
    @State private var draft = ""
    @Environment(\.colorScheme) private var scheme

    private var key: String { setting.key }
    private var kept: SettingsModel.Kept? { model.kept(key, in: file) }
    private var isSaving: Bool { model.isSaving(key, in: file) }
    /// What the control shows: what the member gave while that is not saved, else what the server has.
    private var current: SettingValue { kept?.mine ?? setting.value }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            control
            // What is wrong stands right under the value it is about.
            if let mistake = model.mistake(key, in: file) { WarningBox(text: mistake) }
            if let typed = typedNow, typed != setting.value, kept?.theirs == nil {
                small(String(localized: "Save", bundle: .module)) { send(typed) }
            }
            if let kept, let theirs = kept.theirs {
                choice(mine: kept.mine, theirs: theirs)
            } else {
                risks
            }
            if setting.changed, setting.canChange, kept == nil {
                small(String(localized: "Back to normal: \(SettingWords.named(setting.normal))", bundle: .module)) {
                    send(.none)
                }
            }
        }
        .disabled(isSaving)
        .onChange(of: current, initial: true) { _, now in draft = SettingWords.words(now) }
    }

    // MARK: The control, by kind

    @ViewBuilder private var control: some View {
        if setting.value == .unreadable {
            shownOnly(String(localized: "This version of the app cannot show this value.", bundle: .module))
        } else if !setting.canChange {
            shownOnly(SettingWords.words(setting.value))
        } else {
            switch setting.kind {
            case .yesNo: yesNo
            case .choice: chips(many: false)
            case .choices: chips(many: true)
            case .text, .number, .time, .other: typed
            }
        }
    }

    /// A setting that only shows how things are: its line, and its value in grey.
    private func shownOnly(_ value: String) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            label
            Text(value)
                .foregroundStyle(Neutral.quiet(scheme).color)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, 16)
                .padding(.vertical, 8)
                .frame(minHeight: ConnectionMetrics.field)
                .background(ConnectionColors.surface(scheme).color, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
        }
        .accessibilityElement(children: .combine)
    }

    private var label: some View {
        Text(setting.says)
            .font(.footnote)
            .foregroundStyle(Neutral.quiet(scheme).color)
            .fixedSize(horizontal: false, vertical: true)
    }

    /// What stands in the field as a value, for a setting that is typed; nil for one that is chosen or switched.
    private var typedNow: SettingValue? {
        guard setting.canChange else { return nil }
        switch setting.kind {
        case .text, .number, .time, .other: return SettingWords.value(typed: draft, kind: setting.kind)
        case .yesNo, .choice, .choices: return nil
        }
    }

    private var typed: some View {
        EntryField(label: setting.says, text: $draft)
            .onSubmit { if let now = typedNow, now != setting.value { send(now) } }
    }

    /// What a wrong value here can do, one line each.
    private var risks: some View {
        ForEach(SettingWords.risks(setting.risks, family: file == SettingsModel.family), id: \.self) { line in
            quiet(line)
        }
    }

    private var yesNo: some View {
        let isOn = Binding(get: { current == .yesNo(true) }, set: { send(.yesNo($0)) })
        return Toggle(isOn: isOn) {
            Text(setting.says)
                .foregroundStyle(Neutral.text(scheme).color)
                .fixedSize(horizontal: false, vertical: true)
        }
        .toggleStyle(MemberSwitch())
        .padding(.horizontal, 16)
        .padding(.vertical, 8)
        .frame(minHeight: ConnectionMetrics.field)
        .background(ConnectionColors.surface(scheme).color, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
        .accessibilityValue(SettingWords.words(current))
    }

    /// The choices side by side, or under each other where they do not fit. One of them for a `choice`, some of them
    /// for `choices`. A value that is none of the choices, such as an exact model, stands first as it is.
    private func chips(many: Bool) -> some View {
        let chosen: [String] = { if case .list(let list) = current { list } else { [SettingWords.words(current)] } }()
        let offered = setting.choices ?? []
        let all = chosen.filter { !offered.contains($0) && !$0.isEmpty } + offered
        func tap(_ choice: String) {
            guard many else { return send(.text(choice)) }
            // In the server's own order, each once.
            let next = offered.filter { $0 == choice ? !chosen.contains($0) : chosen.contains($0) }
            send(.list(next))
        }
        return VStack(alignment: .leading, spacing: 6) {
            label
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 8) { ForEach(all, id: \.self) { chip($0, isOn: chosen.contains($0), wide: false) { tap($0) } } }
                VStack(spacing: 8) { ForEach(all, id: \.self) { chip($0, isOn: chosen.contains($0), wide: true) { tap($0) } } }
            }
        }
    }

    private func chip(_ choice: String, isOn: Bool, wide: Bool, tap: @escaping (String) -> Void) -> some View {
        Button { tap(choice) } label: {
            Text(choice)
                .font(.body.weight(isOn ? .semibold : .regular))
                .foregroundStyle((isOn ? Neutral.background(scheme) : Neutral.text(scheme)).color)
                // Side by side a choice stays on one line; under each other it may take more, and large text does.
                .lineLimit(wide ? nil : 1)
                .multilineTextAlignment(.leading)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 16)
                .padding(.vertical, 8)
                .frame(maxWidth: wide ? .infinity : nil, minHeight: PixelMetrics.minTapTarget, alignment: wide ? .leading : .center)
                .background((isOn ? Neutral.text(scheme) : ConnectionColors.surface(scheme)).color,
                            in: RoundedRectangle(cornerRadius: 22, style: .continuous))
                .contentShape(RoundedRectangle(cornerRadius: 22, style: .continuous))
        }
        .buttonStyle(.plain)
        .accessibilityLabel(setting.says + ": " + choice) // not shown: two texts joined for VoiceOver
        .accessibilityAddTraits(isOn ? .isSelected : [])
    }

    // MARK: Under the control

    /// Somebody saved another value meanwhile. Both stand here, and nothing is sent until the member chooses; each
    /// button says what becomes of both values. A risk is said again before a value is saved over another.
    private func choice(mine: SettingValue, theirs: SettingValue) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("You gave \(SettingWords.named(mine)). Meanwhile it was saved as \(SettingWords.named(theirs)).", bundle: .module)
                .font(.subheadline)
                .foregroundStyle(Neutral.text(scheme).color)
                .fixedSize(horizontal: false, vertical: true)
            risks
            WideButton(title: SettingWords.keepMine(mine, over: theirs), isMain: false) {
                Task { await model.keepMine(key, in: file) }
            }
            WideButton(title: SettingWords.letGo(mine, for: theirs), isMain: false) { model.letGo(key, in: file) }
        }
    }

    private func quiet(_ line: String) -> some View {
        Text(line)
            .font(.footnote)
            .foregroundStyle(Neutral.quiet(scheme).color)
            .fixedSize(horizontal: false, vertical: true)
    }

    /// A small button without a colour: "Save", "Back to normal".
    private func small(_ title: String, action: @escaping () -> Void) -> some View {
        Button(title, action: action)
            .buttonStyle(.plain)
            .font(.subheadline)
            .foregroundStyle(Neutral.text(scheme).color)
            .padding(.horizontal, 14)
            .frame(minHeight: 32)
            .background(ConnectionColors.surface(scheme).color, in: Capsule())
            .contentShape(Capsule())
    }

    private func send(_ value: SettingValue) {
        Task { await model.change(key, to: value, in: file) }
    }
}
