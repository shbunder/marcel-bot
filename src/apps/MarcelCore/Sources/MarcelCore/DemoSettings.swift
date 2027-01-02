import Foundation

/// Made-up settings for the demo and for pictures, where no server is: the member's own file, one for each made-up
/// project, and the family's when the member is a parent. They are the contract's examples, with the sentences the
/// server writes. Kept in memory; a change is applied as the server would, and the version goes up.
public actor DemoSettings: SettingsClient {
    private var all: [String: SettingsFile] = [:]
    private var order: [String]
    private var refusal: SettingsError?
    /// The text of a file as somebody typed it, until a setting of it changes again.
    private var typed: [String: String] = [:]

    /// `parent`: with the family's file, as the owner and parents have it.
    public init(parent: Bool = false) {
        order = ["mine"] + (parent ? ["family"] : []) + ["projects/prj_garden", "projects/prj_taxes"] // not shown: the demo
        for (name, written) in [("mine", Self.mine), ("family", Self.family), ("projects/prj_garden", Self.garden), // not shown: the demo
                                ("projects/prj_taxes", Self.taxes)] where order.contains(name) { // not shown: the demo
            all[name] = try? BackendSettings.read(name, (Data(written.utf8), 200))
        }
        // The example has the look on dark. The demo follows the device, and the pictures draw both light and dark.
        if var mine = all["mine"], let look = mine.settings.firstIndex(where: { $0.key == "look" }) { // not shown: the demo
            mine.settings[look].value = mine.settings[look].normal
            mine.settings[look].changed = false
            all["mine"] = mine // not shown: the demo
        }
    }

    /// These files, for a picture of something the examples do not show.
    public init(files: [SettingsFile]) {
        order = files.map(\.name)
        for file in files { all[file.name] = file }
    }

    /// The next save is refused with this, once: a mistake, or a server that is out of reach.
    public func refuseNext(_ error: SettingsError) { refusal = error }

    /// Somebody else saves a value: the version goes up, so the next save from here comes too late.
    public func savedElsewhere(_ key: String, _ value: SettingValue, in name: String) {
        guard var file = all[name], let at = file.settings.firstIndex(where: { $0.key == key }) else { return }
        file.settings[at].value = value
        file.settings[at].changed = value != file.settings[at].normal
        file.version += 1
        all[name] = file
        typed[name] = nil
    }

    public func files() async throws -> [String] { order }

    /// The file as text, written from its values as the server writes it: JSON with comments, a line of explanation
    /// above each setting, and a key with a dot nested. Only for the demo: the real text is the server's.
    static func text(of settings: [Setting]) -> String {
        var lines = ["{"]
        var open: String?
        for (at, setting) in settings.enumerated() {
            let parts = setting.key.split(separator: ".", maxSplits: 1).map(String.init)
            let group = parts.count > 1 ? parts[0] : nil
            let next = settings.indices.contains(at + 1) ? settings[at + 1] : nil
            let nextGroup = next.flatMap { $0.key.contains(".") ? String($0.key.split(separator: ".")[0]) : nil }
            if group != open, let group {
                lines.append("  \"\(group)\": {")
                open = group
            }
            let indent = group == nil ? "  " : "    "
            let comma = (next == nil || (group != nil && nextGroup != group)) ? "" : ","
            lines.append(indent + "// " + setting.says)
            lines.append(indent + "\"\(parts.last ?? setting.key)\": \(json(setting.value))\(comma)")
            if group != nil, nextGroup != group {
                lines.append("  }" + (next == nil ? "" : ","))
                open = nil
            }
            if next != nil { lines.append("") }
        }
        lines.append("}")
        return lines.joined(separator: "\n") + "\n"
    }

    private static func json(_ value: SettingValue) -> String {
        switch value {
        case .none, .unreadable: "null" // not shown: JSON
        case .text(let text): "\"" + text.replacingOccurrences(of: "\"", with: "\\\"") + "\""
        case .number(let number): NSDecimalNumber(decimal: number).stringValue
        case .yesNo(let yes): yes ? "true" : "false" // not shown: JSON
        case .list(let list): "[" + list.map { "\"\($0)\"" }.joined(separator: ", ") + "]"
        }
    }

    /// The file with its text as its values are now.
    private func written(_ file: SettingsFile) -> SettingsFile {
        var file = file
        file.text = typed[file.name] ?? Self.text(of: file.settings)
        return file
    }

    public func file(_ name: String) async throws -> SettingsFile {
        guard let file = all[name] else { throw SettingsError.gone("") }
        return written(file)
    }

    public func change(_ changes: [String: SettingValue], in name: String, version: Int) async throws -> SettingsFile {
        if let refusal {
            self.refusal = nil
            throw refusal
        }
        guard var file = all[name] else { throw SettingsError.gone("") }
        guard file.version == version else {
            // not shown: the demo; the server's own sentence
            throw SettingsError.savedInBetween("Somebody saved these settings in between. Read them again.")
        }
        for (key, value) in changes {
            guard let at = file.settings.firstIndex(where: { $0.key == key }) else { continue }
            file.settings[at].value = value == .none ? file.settings[at].normal : value
            file.settings[at].changed = file.settings[at].value != file.settings[at].normal
        }
        file.version += 1
        all[name] = file
        typed[name] = nil
        return written(file)
    }

    /// Takes the text as it is typed and keeps it; the demo does not read values out of it.
    public func write(_ text: String, to name: String, version: Int) async throws -> SettingsFile {
        if let refusal {
            self.refusal = nil
            throw refusal
        }
        guard var file = all[name] else { throw SettingsError.gone("") }
        guard file.version == version else {
            // not shown: the demo; the server's own sentence
            throw SettingsError.savedInBetween("Somebody saved these settings in between. Read them again.")
        }
        file.version += 1
        all[name] = file
        typed[name] = text
        return written(file)
    }

    // not shown: the demo; the contract's example settings_mine.json
    private static let mine = #"""
    {"version": 4, "text": "", "settings": [
      {"key": "look", "name": "Light or dark", "says": "Light, dark, or the same as your device", "value": "dark", "normal": "device", "changed": true, "kind": "choice", "choices": ["device", "light", "dark"], "risks": [], "fixed": false},
      {"key": "language", "name": "Language", "says": "The language Marcel writes in: English (en), Dutch (nl), or the same as your device", "value": "device", "normal": "device", "changed": false, "kind": "choice", "choices": ["device", "en", "nl"], "risks": [], "fixed": false},
      {"key": "quiet_hours", "name": "No sound between", "says": "No sound between these times, or off", "value": "22:00-07:00", "normal": "22:00-07:00", "changed": false, "kind": "time", "choices": null, "risks": [], "fixed": false},
      {"key": "marcel.name", "name": "Assistant's name", "says": "What your assistant is called", "value": "Marcel", "normal": "Marcel", "changed": false, "kind": "text", "choices": null, "risks": [], "fixed": false},
      {"key": "marcel.tone", "name": "Tone", "says": "How your assistant talks to you: plain, warm or playful", "value": "warm", "normal": "plain", "changed": true, "kind": "choice", "choices": ["plain", "warm", "playful"], "risks": [], "fixed": false},
      {"key": "marcel.model", "name": "Which AI Marcel uses", "says": "Which AI Marcel uses: auto, quick, normal, deep, or an exact model", "value": "auto", "normal": "auto", "changed": false, "kind": "choice", "choices": ["auto", "quick", "normal"], "risks": ["money"], "fixed": false}
    ]}
    """#

    // not shown: the demo; the contract's example settings_project.json
    private static let garden = #"""
    {"version": 2, "text": "", "settings": [
      {"key": "name", "name": "Name", "says": "What the project is called", "value": "Garden", "normal": "Garden", "changed": false, "kind": "text", "choices": null, "risks": [], "fixed": false},
      {"key": "goal", "name": "What it is for", "says": "What the project is for", "value": "A new terrace before summer", "normal": "", "changed": true, "kind": "text", "choices": null, "risks": [], "fixed": false},
      {"key": "sidekick.name", "name": "Sidekick's name", "says": "What the sidekick of this project is called", "value": "Moss", "normal": "Moss", "changed": false, "kind": "text", "choices": null, "risks": [], "fixed": false},
      {"key": "sidekick.tone", "name": "Sidekick's tone", "says": "How the sidekick talks to you: plain, warm or playful", "value": "warm", "normal": "plain", "changed": true, "kind": "choice", "choices": ["plain", "warm", "playful"], "risks": [], "fixed": false},
      {"key": "sidekick.model", "name": "Which AI", "says": "Which AI the sidekick uses: auto, quick, normal, deep, or an exact model", "value": "auto", "normal": "auto", "changed": false, "kind": "choice", "choices": ["auto", "quick", "normal"], "risks": ["money"], "fixed": false}
    ]}
    """#

    // not shown: the demo; the same file for the second made-up project
    private static let taxes = #"""
    {"version": 2, "text": "", "settings": [
      {"key": "name", "name": "Name", "says": "What the project is called", "value": "Taxes 2026", "normal": "Taxes 2026", "changed": false, "kind": "text", "choices": null, "risks": [], "fixed": false},
      {"key": "goal", "name": "What it is for", "says": "What the project is for", "value": "", "normal": "", "changed": false, "kind": "text", "choices": null, "risks": [], "fixed": false},
      {"key": "sidekick.name", "name": "Sidekick's name", "says": "What the sidekick of this project is called", "value": "Abacus", "normal": "Abacus", "changed": false, "kind": "text", "choices": null, "risks": [], "fixed": false},
      {"key": "sidekick.tone", "name": "Sidekick's tone", "says": "How the sidekick talks to you: plain, warm or playful", "value": "plain", "normal": "plain", "changed": false, "kind": "choice", "choices": ["plain", "warm", "playful"], "risks": [], "fixed": false},
      {"key": "sidekick.model", "name": "Which AI", "says": "Which AI the sidekick uses: auto, quick, normal, deep, or an exact model", "value": "auto", "normal": "auto", "changed": false, "kind": "choice", "choices": ["auto", "quick", "normal"], "risks": ["money"], "fixed": false}
    ]}
    """#

    // not shown: the demo; the contract's example settings_family.json
    private static let family = #"""
    {"version": 3, "text": "", "settings": [
      {"key": "accounts.home.provider", "name": "AI company", "says": "Which AI company the account \"home\" is with", "value": "anthropic", "normal": "anthropic", "changed": false, "kind": "choice", "choices": ["anthropic", "openai", "google", "groq", "mistral", "cohere", "xai", "bedrock"], "risks": ["money"], "fixed": false, "about": "home"},
      {"key": "accounts.home.quick", "name": "Model for quick work", "says": "The model of \"home\" for quick work: small things in the background, and talks set to quick", "value": "claude-haiku-5-5", "normal": "claude-haiku-5-5", "changed": false, "kind": "text", "choices": null, "risks": ["money"], "fixed": false, "about": "home"},
      {"key": "accounts.home.normal", "name": "Model for normal work", "says": "The model of \"home\" for normal work: Marcel, the sidekicks and jobs", "value": "claude-sonnet-5-6", "normal": "claude-sonnet-5-6", "changed": false, "kind": "text", "choices": null, "risks": ["money"], "fixed": false, "about": "home"},
      {"key": "accounts.home.deep", "name": "Model for deep work", "says": "The model of \"home\" for deep work, for who may ask for the best", "value": "claude-opus-5-6", "normal": "claude-opus-5-6", "changed": false, "kind": "text", "choices": null, "risks": ["money"], "fixed": false, "about": "home"},
      {"key": "accounts.home.free", "name": "Costs nothing", "says": "\"home\" costs nothing, so what it answers counts in nobody's limit", "value": false, "normal": false, "changed": false, "kind": "yes_no", "choices": null, "risks": ["money"], "fixed": false, "about": "home"},
      {"key": "accounts.home.has_key", "name": "Key on the server", "says": "Whether the server has the key of \"home\"", "value": true, "normal": true, "changed": false, "kind": "yes_no", "choices": null, "risks": [], "fixed": true, "about": "home"},
      {"key": "accounts.work.provider", "name": "AI company", "says": "Which AI company the account \"work\" is with", "value": "openai", "normal": "openai", "changed": false, "kind": "choice", "choices": ["anthropic", "openai", "google", "groq", "mistral", "cohere", "xai", "bedrock"], "risks": ["money"], "fixed": false, "about": "work"},
      {"key": "accounts.work.quick", "name": "Model for quick work", "says": "The model of \"work\" for quick work: small things in the background, and talks set to quick", "value": "gpt-5-mini", "normal": "gpt-5-mini", "changed": false, "kind": "text", "choices": null, "risks": ["money"], "fixed": false, "about": "work"},
      {"key": "accounts.work.normal", "name": "Model for normal work", "says": "The model of \"work\" for normal work: Marcel, the sidekicks and jobs", "value": "gpt-5", "normal": "gpt-5", "changed": false, "kind": "text", "choices": null, "risks": ["money"], "fixed": false, "about": "work"},
      {"key": "accounts.work.deep", "name": "Model for deep work", "says": "The model of \"work\" for deep work, for who may ask for the best", "value": "gpt-5-pro", "normal": "gpt-5-pro", "changed": false, "kind": "text", "choices": null, "risks": ["money"], "fixed": false, "about": "work"},
      {"key": "accounts.work.free", "name": "Costs nothing", "says": "\"work\" costs nothing, so what it answers counts in nobody's limit", "value": false, "normal": false, "changed": false, "kind": "yes_no", "choices": null, "risks": ["money"], "fixed": false, "about": "work"},
      {"key": "accounts.work.has_key", "name": "Key on the server", "says": "The server has no key for \"work\": put MARCEL_KEY_WORK in the server's secrets file", "value": false, "normal": true, "changed": true, "kind": "yes_no", "choices": null, "risks": [], "fixed": true, "about": "work"},
      {"key": "people.ann.account", "name": "AI account", "says": "Which AI account Ann uses", "value": "home", "normal": "home", "changed": false, "kind": "choice", "choices": ["home", "work"], "risks": ["money"], "fixed": false, "about": "Ann"},
      {"key": "people.ann.levels", "name": "Levels they may use", "says": "Which levels Ann may use: quick, normal, deep", "value": ["quick", "normal", "deep"], "normal": ["quick", "normal", "deep"], "changed": false, "kind": "choices", "choices": ["quick", "normal", "deep"], "risks": ["money"], "fixed": false, "about": "Ann"},
      {"key": "people.ann.dollars_a_day", "name": "Dollars a day", "says": "How many dollars Ann may spend in a day; empty is no limit", "value": null, "normal": null, "changed": false, "kind": "number", "choices": null, "risks": ["money"], "fixed": false, "about": "Ann"},
      {"key": "people.ann.web", "name": "May use the web", "says": "Marcel may search the web and read pages for Ann", "value": true, "normal": true, "changed": false, "kind": "yes_no", "choices": null, "risks": ["share"], "fixed": false, "about": "Ann"},
      {"key": "people.ben.account", "name": "AI account", "says": "Which AI account Ben uses", "value": "home", "normal": "home", "changed": false, "kind": "choice", "choices": ["home", "work"], "risks": ["money"], "fixed": false, "about": "Ben"},
      {"key": "people.ben.levels", "name": "Levels they may use", "says": "Which levels Ben may use: quick, normal, deep", "value": ["quick", "normal"], "normal": ["quick", "normal", "deep"], "changed": true, "kind": "choices", "choices": ["quick", "normal", "deep"], "risks": ["money"], "fixed": false, "about": "Ben"},
      {"key": "people.ben.dollars_a_day", "name": "Dollars a day", "says": "How many dollars Ben may spend in a day; empty is no limit", "value": 2, "normal": null, "changed": true, "kind": "number", "choices": null, "risks": ["money"], "fixed": false, "about": "Ben"},
      {"key": "people.ben.web", "name": "May use the web", "says": "Marcel may search the web and read pages for Ben", "value": true, "normal": true, "changed": false, "kind": "yes_no", "choices": null, "risks": ["share"], "fixed": false, "about": "Ben"}
    ]}
    """#
}
