import MarcelCore
import PixelKit
import SwiftUI

/// The app's own words around the family's accounts.
public enum FamilyWords {
    /// Who uses an account now, for the question before it is taken away: their names where the server gives them,
    /// else how many.
    public static func whoUses(_ users: SettingsModel.Users) -> String {
        if users.count == 0 { return String(localized: "No member uses this account now.", bundle: .module) }
        if users.names.count == users.count {
            let names = ListFormatter.localizedString(byJoining: users.names)
            return users.count == 1
                ? String(localized: "\(names) uses this account now.", bundle: .module)
                : String(localized: "\(names) use this account now.", bundle: .module)
        }
        return users.count == 1
            ? String(localized: "1 member uses this account now.", bundle: .module)
            : String(localized: "\(users.count) members use this account now.", bundle: .module)
    }

    public static func asks(_ account: String) -> String {
        String(localized: "Take the account “\(account)” away?", bundle: .module)
    }

    /// The three levels an account has a model for, with the words of the field for each.
    static let levels: [(key: String, label: String)] = [
        ("quick", String(localized: "Model for quick work", bundle: .module)), // not shown: a key of the contract
        ("normal", String(localized: "Model for normal work", bundle: .module)), // not shown: a key of the contract
        ("deep", String(localized: "Model for deep work", bundle: .module)), // not shown: a key of the contract
    ]
}

/// The family's settings, for the owner and parents, in the server's own order. First what most parents change: who
/// may spend what, and the web on or off. "And … more" shows the rest on the same page: each AI account under its
/// name, with taking it away and making a new one, which is one step down.
public struct FamilySettingsContent: View {
    var model: SettingsModel
    /// Opens the form for a new account, one step down. Nil: no such button.
    var addAccount: (() -> Void)?
    @State private var showsAll: Bool
    @State private var takingAway: String?
    @Environment(\.colorScheme) private var scheme

    private let file = SettingsModel.family

    public init(model: SettingsModel, showsAll: Bool = false, addAccount: (() -> Void)? = nil) {
        self.model = model
        self.addAccount = addAccount
        _showsAll = State(initialValue: showsAll)
    }

    public var body: some View {
        let more = model.behind(file)
        VStack(alignment: .leading, spacing: 24) {
            if let problem = model.problem(of: file) { WarningBox(text: problem) }
            ForEach(Array(model.mistakes(in: file).enumerated()), id: \.offset) { _, mistake in
                WarningBox(text: mistake.says)
            }
            ForEach(model.groups(file, all: showsAll)) { group in
                VStack(alignment: .leading, spacing: 10) {
                    if let title = group.title { AboutLabel(text: title) }
                    SettingRows(settings: group.settings, file: file, model: model)
                    if showsAll, let account = group.account {
                        small(String(localized: "Take “\(account)” away…", bundle: .module)) { takingAway = account }
                    }
                }
            }
            if more > 0 {
                Button(showsAll ? String(localized: "Show fewer", bundle: .module)
                    : String(localized: "And \(more) more", bundle: .module)) { showsAll.toggle() }
                    .buttonStyle(.plain)
                    .font(.subheadline)
                    .foregroundStyle(Neutral.quiet(scheme).color)
                    .frame(minHeight: 32)
                    .contentShape(Rectangle())
            }
            // With the accounts: why one was not taken away, and the way to a new one.
            if showsAll {
                if let problem = model.accountProblem { WarningBox(text: problem) }
                if let addAccount { small(String(localized: "Add an account…", bundle: .module), action: addAccount) }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        // One question before an account goes, with who uses it now.
        .confirmationDialog(takingAway.map(FamilyWords.asks) ?? "", isPresented: Binding(
            get: { takingAway != nil }, set: { if !$0 { takingAway = nil } }), titleVisibility: .visible,
                            presenting: takingAway) { account in
            Button(String(localized: "Take it away", bundle: .module), role: .destructive) {
                Task { await model.takeAway(account: account) }
            }
        } message: { account in
            Text(FamilyWords.whoUses(model.users(of: account)))
        }
    }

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
}

/// A new AI account, on a page of its own, one step down from the family's settings: its name, its company, and the
/// model behind each level for who wants to give one.
public struct NewAccountContent: View {
    var model: SettingsModel
    var back: (() -> Void)?
    /// The account was made.
    var done: () -> Void

    public init(model: SettingsModel, back: (() -> Void)? = nil, done: @escaping () -> Void) {
        self.model = model
        self.back = back
        self.done = done
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 24) {
            ScreenHeader(title: String(localized: "A new account", bundle: .module), back: back)
            NewAccountForm(model: model, done: done)
        }
    }
}

struct NewAccountForm: View {
    var model: SettingsModel
    var done: () -> Void
    @State private var name = ""
    @State private var provider = ""
    @State private var models: [String: String] = [:]
    @State private var isAdding = false
    @Environment(\.colorScheme) private var scheme

    /// The providers the server knows: the choices of an account that is there.
    private var providers: [String] {
        (model.file(SettingsModel.family)?.settings ?? [])
            .first { $0.key.hasPrefix("accounts.") && $0.key.hasSuffix(".provider") }?.choices ?? [] // not shown: keys
    }

    private var canAdd: Bool { SettingsModel.isAccountName(name) && !provider.isEmpty && !isAdding }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            EntryField(label: String(localized: "Name of the account", bundle: .module), text: $name,
                       help: String(localized: "1 to 20 small letters or digits, starting with a letter.", bundle: .module))
            VStack(alignment: .leading, spacing: 6) {
                Text("Which AI company it is with", bundle: .module)
                    .font(.footnote)
                    .foregroundStyle(Neutral.quiet(scheme).color)
                FlowOfChoices(choices: providers, chosen: provider) { provider = $0 }
            }
            ForEach(FamilyWords.levels, id: \.key) { level in
                EntryField(label: level.label, text: Binding(get: { models[level.key] ?? "" }, set: { models[level.key] = $0 }))
            }
            Text("A model left empty is the company's usual one, when the server knows it.", bundle: .module)
                .font(.footnote)
                .foregroundStyle(Neutral.quiet(scheme).color)
                .fixedSize(horizontal: false, vertical: true)
            if let problem = model.accountProblem { WarningBox(text: problem) }
            WideButton(title: String(localized: "Add the account", bundle: .module), isMain: false, isEnabled: canAdd,
                       isBusy: isAdding) {
                isAdding = true
                Task {
                    if await model.addAccount(name, provider: provider, models: models) { done() }
                    isAdding = false
                }
            }
        }
        // A page of its own starts clean: nothing of an account that was not made or not taken away before.
        .onAppear { model.forgetAccountProblem() }
    }
}

/// Whom or what a group of settings is about, above their card: the name of a member or of an account, in bold.
struct AboutLabel: View {
    var text: String
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        Text(text)
            .font(.headline)
            .foregroundStyle(Neutral.text(scheme).color)
            .padding(.leading, 4)
            .accessibilityAddTraits(.isHeader)
    }
}

/// One choice as a button, dark when it is the chosen one. The same in the list of settings and on the page of a
/// new account.
struct ChoiceChip: View {
    var word: String
    var isOn: Bool
    /// Under each other a choice takes the whole width and as many lines as it needs; side by side it stays on one.
    var wide: Bool
    /// What VoiceOver reads, when that is more than the word.
    var label: String?
    var tap: () -> Void
    @Environment(\.colorScheme) private var scheme
    @Environment(\.ground) private var ground

    var body: some View {
        Button(action: tap) {
            Text(word)
                .font(.body.weight(isOn ? .semibold : .regular))
                .foregroundStyle((isOn ? Neutral.background(scheme) : Neutral.text(scheme)).color)
                // Side by side a choice stays on one line; under each other it may take more, and large text does.
                .lineLimit(wide ? nil : 1)
                .multilineTextAlignment(.leading)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 16)
                .padding(.vertical, 8)
                .frame(maxWidth: wide ? .infinity : nil, minHeight: PixelMetrics.minTapTarget, alignment: wide ? .leading : .center)
                .background((isOn ? Neutral.text(scheme) : ground.field(scheme)).color,
                            in: RoundedRectangle(cornerRadius: 22, style: .continuous))
                .contentShape(RoundedRectangle(cornerRadius: 22, style: .continuous))
        }
        .buttonStyle(.plain)
        .accessibilityLabel(label ?? word)
        .accessibilityAddTraits(isOn ? .isSelected : [])
    }
}

/// Many choices side by side, on as many lines as they need: the names of the AI companies, on the page of a new
/// account and in the family's list. Each is as large as any other choice. Where not even two fit beside each other,
/// at the largest text, they stand under each other, each over the whole width.
struct FlowOfChoices: View {
    var choices: [String]
    var isOn: (String) -> Bool
    /// What a choice is called on screen: the file's own word unless the app has one.
    var word: (String) -> String = { $0 }
    /// The line the choices stand under, for VoiceOver to read with each of them; nil when they need none.
    var says: String?
    var choose: (String) -> Void

    /// Up to this many choices are few: the list shows those on one line or under each other, as it always did.
    static let few = 4

    init(choices: [String], chosen: String, choose: @escaping (String) -> Void) {
        self.init(choices: choices, isOn: { $0 == chosen }, choose: choose)
    }

    init(choices: [String], isOn: @escaping (String) -> Bool, word: @escaping (String) -> String = { $0 },
         says: String? = nil, choose: @escaping (String) -> Void) {
        self.choices = choices
        self.isOn = isOn
        self.word = word
        self.says = says
        self.choose = choose
    }

    var body: some View {
        ViewThatFits(in: .horizontal) {
            RowsThatWrap(spacing: 8) { ForEach(choices, id: \.self) { chip($0, wide: false) } }
            VStack(spacing: 8) { ForEach(choices, id: \.self) { chip($0, wide: true) } }
        }
    }

    private func chip(_ choice: String, wide: Bool) -> some View {
        let word = word(choice)
        return ChoiceChip(word: word, isOn: isOn(choice), wide: wide,
                          label: says.map { $0 + ": " + word }) { choose(choice) } // not shown: two texts joined for VoiceOver
    }
}

/// Lays views out side by side and goes on to a next row when one does not fit. The rows are made even: eight that
/// need three rows stand three, three and two, not three, four and one.
struct RowsThatWrap: Layout {
    var spacing: CGFloat = 8

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let sizes = subviews.map { $0.sizeThatFits(.unspecified) }
        let width = proposal.width.flatMap { $0.isFinite ? $0 : nil } ?? Self.roomForTwo(sizes, spacing)
        let rows = Self.rows(sizes.map(\.width), in: width, spacing)
        return CGSize(width: rows.map { Self.width(of: $0, sizes, spacing) }.max() ?? 0,
                      height: Self.height(of: rows, sizes, spacing))
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        let sizes = subviews.map { $0.sizeThatFits(.unspecified) }
        var y = bounds.minY
        for row in Self.rows(sizes.map(\.width), in: bounds.width, spacing) {
            var x = bounds.minX
            for at in row {
                subviews[at].place(at: CGPoint(x: x, y: y), proposal: ProposedViewSize(sizes[at]))
                x += sizes[at].width + spacing
            }
            y += (row.map { sizes[$0].height }.max() ?? 0) + spacing
        }
    }

    /// What it asks for when it may be as wide as it likes: room for the two widest neighbours beside each other.
    /// With less than that there are no rows, only a column, and whoever lays this out can choose a real column.
    static func roomForTwo(_ sizes: [CGSize], _ spacing: CGFloat) -> CGFloat {
        zip(sizes, sizes.dropFirst()).map { $0.width + spacing + $1.width }.max() ?? sizes.first?.width ?? 0
    }

    /// Which views stand in which row, by their place in the list. First as many in a row as fit, to know how many
    /// rows are needed; then the same number of rows with as few in each as that takes, when those fit too.
    static func rows(_ widths: [CGFloat], in room: CGFloat, _ spacing: CGFloat) -> [[Int]] {
        func filled(atMost: Int) -> [[Int]] {
            var rows: [[Int]] = [], used: CGFloat = 0
            for (at, width) in widths.enumerated() {
                if let last = rows.last, last.count < atMost, used + spacing + width <= room + 0.5 {
                    rows[rows.count - 1].append(at)
                    used += spacing + width
                } else {
                    rows.append([at])
                    used = width
                }
            }
            return rows
        }
        let full = filled(atMost: .max)
        guard full.count > 1 else { return full }
        let even = filled(atMost: Int((Double(widths.count) / Double(full.count)).rounded(.up)))
        return even.count == full.count ? even : full
    }

    private static func width(of row: [Int], _ sizes: [CGSize], _ spacing: CGFloat) -> CGFloat {
        row.reduce(0) { $0 + sizes[$1].width } + spacing * CGFloat(max(row.count - 1, 0))
    }

    private static func height(of rows: [[Int]], _ sizes: [CGSize], _ spacing: CGFloat) -> CGFloat {
        rows.reduce(0) { $0 + ($1.map { sizes[$0].height }.max() ?? 0) } + spacing * CGFloat(max(rows.count - 1, 0))
    }
}

/// One file of settings as a list, whichever file: the family's in its groups, any other changed first.
public struct SettingsListOf: View {
    var name: String
    var model: SettingsModel
    var showsAll: Bool
    /// Opens the form for a new account of the family, one step down.
    var addAccount: (() -> Void)?

    public init(name: String, model: SettingsModel, showsAll: Bool = false, addAccount: (() -> Void)? = nil) {
        self.name = name
        self.model = model
        self.showsAll = showsAll
        self.addAccount = addAccount
    }

    public var body: some View {
        if name == SettingsModel.family {
            FamilySettingsContent(model: model, showsAll: showsAll, addAccount: addAccount)
        } else {
            SettingsFileContent(name: name, model: model, showsAll: showsAll)
        }
    }
}
