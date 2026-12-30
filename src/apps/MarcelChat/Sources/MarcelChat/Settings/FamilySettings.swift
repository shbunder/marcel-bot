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
                VStack(alignment: .leading, spacing: 14) {
                    if let title = group.title {
                        Text(title)
                            .font(.headline)
                            .foregroundStyle(Neutral.text(scheme).color)
                            .accessibilityAddTraits(.isHeader)
                    }
                    ForEach(group.settings) { SettingView(setting: $0, file: file, model: model) }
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

/// Choices side by side, on as many lines as they need: the names of the AI companies.
struct FlowOfChoices: View {
    var choices: [String]
    var chosen: String
    var choose: (String) -> Void
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        // Rows of at most four: eight companies make two rows on a phone.
        let rows = stride(from: 0, to: choices.count, by: 4).map { Array(choices[$0..<min($0 + 4, choices.count)]) }
        VStack(alignment: .leading, spacing: 8) {
            ForEach(rows, id: \.self) { row in
                HStack(spacing: 8) {
                    ForEach(row, id: \.self) { choice in
                        let isOn = choice == chosen
                        Button { choose(choice) } label: {
                            Text(choice)
                                .font(.subheadline.weight(isOn ? .semibold : .regular))
                                .foregroundStyle((isOn ? Neutral.background(scheme) : Neutral.text(scheme)).color)
                                .lineLimit(1)
                                .minimumScaleFactor(0.8)
                                .padding(.horizontal, 12)
                                .frame(minHeight: PixelMetrics.minTapTarget)
                                .background((isOn ? Neutral.text(scheme) : ConnectionColors.surface(scheme)).color,
                                            in: RoundedRectangle(cornerRadius: 22, style: .continuous))
                        }
                        .buttonStyle(.plain)
                        .accessibilityAddTraits(isOn ? .isSelected : [])
                    }
                }
            }
        }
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
