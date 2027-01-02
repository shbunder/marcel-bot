import Foundation

/// The value of a setting, as JSON has it (docs/contract.md, "Settings"): a word, a number, yes or no, a list of
/// words, or nothing (`null`: no limit, or "back to normal" in a change).
public enum SettingValue: Equatable, Sendable {
    case none
    case text(String)
    /// As written, without the rounding of a binary number: a limit in dollars has at most two decimals.
    case number(Decimal)
    case yesNo(Bool)
    case list([String])
    /// A value in a form this version of the app cannot read, such as one a newer server nests. Its setting is
    /// still shown, with what it says; it cannot be changed here, and it is never sent.
    case unreadable

    /// From what `JSONSerialization` read.
    init(json: Any) {
        switch json {
        case is NSNull: self = .none
        case let text as String: self = .text(text)
        case let number as NSNumber:
            if CFGetTypeID(number) == CFBooleanGetTypeID() {
                self = .yesNo(number.boolValue)
            } else if let exact = Decimal(string: number.stringValue, locale: Locale(identifier: "en_US_POSIX")) { // not shown: a locale's name
                self = .number(exact)
            } else {
                self = .unreadable
            }
        case let list as [String]: self = .list(list)
        default: self = .unreadable
        }
    }

    /// For `JSONSerialization` to write.
    var json: Any {
        switch self {
        case .none, .unreadable: NSNull()
        case .text(let text): text
        case .number(let number): NSDecimalNumber(decimal: number)
        case .yesNo(let yes): yes
        case .list(let list): list
        }
    }
}

/// One setting of a file: what it is, what it says in the member's language, its value and its normal value.
public struct Setting: Equatable, Sendable, Identifiable {
    /// How a value is given. One this version does not know is kept with its name, so that the setting still shows.
    public enum Kind: Equatable, Sendable {
        case text, number, yesNo, choice, choices, time
        case other(String)

        init(_ name: String) {
            switch name {
            case "text": self = .text // not shown: a kind of the contract
            case "number": self = .number // not shown: the same
            case "yes_no": self = .yesNo // not shown: the same
            case "choice": self = .choice // not shown: the same
            case "choices": self = .choices // not shown: the same
            case "time": self = .time // not shown: the same
            default: self = .other(name)
            }
        }
    }

    /// Its name in the file, with a dot for what is nested: `marcel.tone`.
    public var key: String
    /// What it is called in a list, in the member's language: a few words, such as "Tone". The server gives one for
    /// every setting.
    public var name: String
    /// One line of explanation, in the member's language.
    public var says: String
    public var value: SettingValue
    public var normal: SettingValue
    /// Whether the value is another than the normal one. A screen of settings begins with these.
    public var changed: Bool
    public var kind: Kind
    /// What can be chosen, for a `choice` and for `choices`; nil for the other kinds.
    public var choices: [String]?
    /// `money`, `share` or `send`, when a wrong value can cost money, share something or send something. Such a
    /// setting is always on a page; one without may be found by search only.
    public var risks: [String]
    /// It only shows how things are, and cannot be changed here.
    public var fixed: Bool
    /// Whom or what it is about, in the family's file: the name of the member or of the account, for a heading above
    /// their settings. Nil elsewhere, and from a server that does not say it.
    public var about: String?

    public var id: String { key }

    /// Whether the member can give it another value here: not a fixed one, not one of a kind this version does
    /// not know how to give, and not one whose value it cannot read.
    public var canChange: Bool {
        if case .other = kind { return false }
        return !fixed && value != .unreadable
    }

    public init(key: String, name: String = "", says: String, value: SettingValue, normal: SettingValue, changed: Bool,
                kind: Kind, choices: [String]? = nil, risks: [String] = [], fixed: Bool = false, about: String? = nil) {
        self.about = about
        self.key = key
        self.name = name
        self.says = says
        self.value = value
        self.normal = normal
        self.changed = changed
        self.kind = kind
        self.choices = choices
        self.risks = risks
        self.fixed = fixed
    }
}

/// One file of settings as the server gives it: `mine`, `family`, or `projects/<id>`.
public struct SettingsFile: Equatable, Sendable {
    public var name: String
    /// Goes up with every save and every change by another door. A save sends the one it read.
    public var version: Int
    /// The whole file as text: JSON with comments, written by the server from the values.
    public var text: String
    public var settings: [Setting]

    public init(name: String, version: Int, text: String, settings: [Setting]) {
        self.name = name
        self.version = version
        self.text = text
        self.settings = settings
    }
}

/// One thing that is wrong in what was sent, in the member's language.
public struct SettingsMistake: Equatable, Sendable {
    /// The line in the text the member typed, from 1. 0 for a mistake in a change, and for a setting the text leaves out.
    public var line: Int
    /// The setting it is about, to show the sentence beside it; nil when it is about the text itself.
    public var key: String?
    public var says: String

    public init(line: Int, key: String?, says: String) {
        self.line = line
        self.key = key
        self.says = says
    }
}

/// Why a file of settings was not read or not saved.
public enum SettingsError: Error, Equatable, Sendable {
    /// The server no longer knows this device's sign-in.
    case signedOut
    case outOfReach
    /// Nothing was changed: these are wrong, all of them together.
    case mistakes([SettingsMistake])
    /// Somebody saved in between: read the file again. With the server's own sentence; empty when it gave none.
    case savedInBetween(String)
    /// The file is not there, or not this member's. With the server's own sentence; empty when it gave none.
    case gone(String)
    /// The server's own sentence, such as when the family's AI accounts cannot be read.
    case said(String)
    case unexpected(Int)

    /// One sentence for the member. What the server said is told in its words, which are in the member's language;
    /// only where it said nothing does the app use a sentence of its own. Mistakes are shown each beside its setting
    /// or its line; this is for the rest.
    public var sentence: String {
        switch self {
        case .signedOut: TransportError.signedOut.sentence(assistant: Assistant.marcel.name)
        case .outOfReach: ConnectionsError.outOfReach.sentence
        case .mistakes(let mistakes): mistakes.map(\.says).joined(separator: " ")
        case .savedInBetween(let said): said.isEmpty ? Self.refused(409) : said
        case .gone(let said): said.isEmpty ? Self.refused(404) : said
        case .said(let sentence): sentence
        case .unexpected(let status): Self.refused(status)
        }
    }

    private static func refused(_ status: Int) -> String {
        TransportError.refused(status).sentence(assistant: Assistant.marcel.name)
    }
}

/// The member's settings on the server (docs/contract.md, "Settings").
public protocol SettingsClient: Sendable {
    /// The files this member may change, in the server's order: `mine`, `family` for a parent, one for each project.
    func files() async throws -> [String]
    func file(_ name: String) async throws -> SettingsFile
    /// Changes the settings it names and leaves the others. `.none` puts a setting back to normal. `version` is the
    /// one that was read. Gives the file as it is after.
    func change(_ changes: [String: SettingValue], in file: String, version: Int) async throws -> SettingsFile
    /// Saves the whole file as the member typed it. Gives the file as it is after.
    func write(_ text: String, to file: String, version: Int) async throws -> SettingsFile
}

/// The real client: `GET /settings`, and `GET`, `PATCH` and `PUT /settings/{file}`.
public struct BackendSettings: SettingsClient {
    public let address: URL
    private let tokens: any TokenSource
    let session: URLSession

    static let wait: TimeInterval = 15

    public init(address: URL, tokens: any TokenSource, session: URLSession = URLSession(configuration: .ephemeral)) {
        self.address = address
        self.tokens = tokens
        self.session = session
    }

    public func files() async throws -> [String] {
        let (data, status) = try await send("GET", to: "settings")
        guard status == 200 else { throw Self.error(status, data) }
        guard let read = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let files = read["files"] as? [String] else { throw SettingsError.unexpected(status) }
        return files
    }

    public func file(_ name: String) async throws -> SettingsFile {
        try Self.read(name, await send("GET", to: "settings/" + name))
    }

    public func change(_ changes: [String: SettingValue], in file: String, version: Int) async throws -> SettingsFile {
        let body: [String: Any] = ["version": version, "changes": changes.mapValues(\.json)]
        return try Self.read(file, await send("PATCH", to: "settings/" + file,
                                              body: JSONSerialization.data(withJSONObject: body)))
    }

    public func write(_ text: String, to file: String, version: Int) async throws -> SettingsFile {
        let body: [String: Any] = ["version": version, "text": text]
        return try Self.read(file, await send("PUT", to: "settings/" + file,
                                              body: JSONSerialization.data(withJSONObject: body)))
    }

    /// The file from the server's answer. A setting without a key is left out; what else is missing counts as empty.
    /// A value this version cannot read stays in the list as `unreadable`.
    static func read(_ name: String, _ answer: (Data, Int)) throws -> SettingsFile {
        let (data, status) = answer
        guard status == 200 else { throw error(status, data) }
        guard let read = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let version = read["version"] as? Int, let settings = read["settings"] as? [[String: Any]]
        else { throw SettingsError.unexpected(status) }
        return SettingsFile(name: name, version: version, text: read["text"] as? String ?? "",
                            settings: settings.compactMap(setting))
    }

    private static func setting(_ read: [String: Any]) -> Setting? {
        guard let key = read["key"] as? String else { return nil }
        let value = SettingValue(json: read["value"] ?? NSNull())
        // No normal given: its own value, as for a setting that has none. `null` is a normal of its own: no limit.
        let normal = read["normal"].map(SettingValue.init(json:)) ?? value
        return Setting(key: key, name: read["name"] as? String ?? "", says: read["says"] as? String ?? "", value: value,
                       normal: normal,
                       changed: read["changed"] as? Bool ?? (value != normal),
                       kind: Setting.Kind(read["kind"] as? String ?? ""), choices: read["choices"] as? [String],
                       risks: read["risks"] as? [String] ?? [], fixed: read["fixed"] as? Bool ?? false,
                       about: read["about"] as? String)
    }

    /// 401: signed out. 404: not there. 409: saved in between. 422 with mistakes: those. Another refusal with the
    /// server's own sentence, the 503 of the accounts among them: that sentence. Anything else: its number.
    static func error(_ status: Int, _ data: Data) -> SettingsError {
        let said = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
        let detail = said?["detail"] as? String ?? ""
        switch status {
        case 401: return .signedOut
        case 404: return .gone(detail)
        case 409: return .savedInBetween(detail)
        default: break
        }
        if status == 422, let mistakes = said?["mistakes"] as? [[String: Any]] {
            let read = mistakes.compactMap { mistake -> SettingsMistake? in
                guard let says = mistake["says"] as? String, !says.isEmpty else { return nil }
                return SettingsMistake(line: mistake["line"] as? Int ?? 0, key: mistake["key"] as? String, says: says)
            }
            if !read.isEmpty { return .mistakes(read) }
        }
        if (400..<600).contains(status), !detail.isEmpty { return .said(detail) }
        return .unexpected(status)
    }

    private func send(_ method: String, to path: String, body: Data? = nil) async throws -> (Data, Int) {
        let token: String?
        do { token = try tokens.appToken() } catch { throw SettingsError.outOfReach }
        guard let token else { throw SettingsError.signedOut }
        var request = URLRequest(url: address.appending(path: path), timeoutInterval: Self.wait)
        request.sayLanguage()
        request.httpMethod = method
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        if let body {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = body
        }
        let (data, response): (Data, URLResponse)
        do {
            (data, response) = try await session.data(for: request)
        } catch let error as URLError where error.code != .cancelled {
            throw SettingsError.outOfReach
        }
        if HomeServer.outOfReach(response) { throw SettingsError.outOfReach }
        return (data, (response as? HTTPURLResponse)?.statusCode ?? 0)
    }
}

extension Pairing {
    /// The member's settings on a paired backend, asked with this device's sign-in.
    public func settings(for backend: PairedBackend, session: URLSession = URLSession(configuration: .ephemeral))
        -> BackendSettings {
        BackendSettings(address: backend.address, tokens: tokens(for: backend), session: session)
    }
}

/// No settings: for a preview, and for an app that has no server.
public struct NoSettings: SettingsClient {
    public init() {}
    public func files() async throws -> [String] { [] }
    public func file(_ name: String) async throws -> SettingsFile { throw SettingsError.gone("") }
    public func change(_ changes: [String: SettingValue], in file: String, version: Int) async throws -> SettingsFile {
        throw SettingsError.gone("")
    }
    public func write(_ text: String, to file: String, version: Int) async throws -> SettingsFile {
        throw SettingsError.gone("")
    }
}
