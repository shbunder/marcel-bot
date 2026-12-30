import Foundation
import LentFolders
import MCP

/// Where a phone is, as `where_am_i` gives it.
public struct Place: Equatable, Sendable {
    public var latitude: Double
    public var longitude: Double
    /// How far off it may be, in metres.
    public var accuracy: Double
    public var at: Date

    public init(latitude: Double, longitude: Double, accuracy: Double, at: Date) {
        self.latitude = latitude
        self.longitude = longitude
        self.accuracy = accuracy
        self.at = at
    }
}

/// Why a phone did not say where it is, in one plain sentence.
public struct PlaceRefused: Error, Equatable, Sendable {
    public var sentence: String

    public init(_ sentence: String) { self.sentence = sentence }
}

/// The tools a device offers over the link, as docs/contract.md names them: a Mac the four of its lent folders, an
/// iPhone its place. Each answers in the contract's form (`structuredContent`), or with why not in one sentence.
///
/// A device lists only what its member lent: a Mac with no lent folder lists no tool, and neither does an iPhone
/// whose member did not turn its place on. The server reads what a device offers from that list, so the list of
/// devices says of each one what is true now.
public enum DeviceTools {
    public static let version = "1"

    /// A Mac's MCP server: `list_folders`, `list_files`, `read_file`, `search_files`, all read only, and listed only
    /// while a folder is lent.
    public static func mac(_ reader: FolderReader) async -> Server {
        let server = Server(name: "marcel-mac", version: version, capabilities: [.tools(listChanged: true)])
        // not shown: read by the server's AI, not by the member
        await server.addTool(Tool(name: "list_folders", description: "The folders the member lent, read only.",
                                  annotations: [.readOnly])) { _, _ in
            try answer { Folders(folders: reader.listFolders().map { .init(id: $0.id, name: $0.name) }) }
        }
        // not shown: read by the server's AI, not by the member
        await server.addTool(Tool(name: "list_files", description: "What is in a lent folder, or in a folder inside it.",
                                  inputSchema: schema(["folder": "string", "path": "string"], required: ["folder"]),
                                  annotations: [.readOnly])) { arguments, _ in
            try await off { 
                let listing = try reader.listFiles(folder: text(arguments, "folder"), path: text(arguments, "path"))
                return Entries(entries: listing.entries.map {
                    .init(name: $0.name, kind: $0.isFolder ? "folder" : "file", size: $0.size, changed_at: at($0.changed))
                }, more: listing.more)
            }
        }
        // not shown: read by the server's AI, not by the member
        await server.addTool(Tool(name: "read_file", description: "Lines of a file in a lent folder.",
                                  inputSchema: schema(["folder": "string", "path": "string", "from_line": "integer",
                                                       "lines": "integer"], required: ["folder", "path"]),
                                  annotations: [.readOnly])) { arguments, _ in
            try await off {
                let read = try reader.readFile(folder: text(arguments, "folder"), path: text(arguments, "path"),
                                               fromLine: whole(arguments, "from_line") ?? 1,
                                               lines: whole(arguments, "lines") ?? FolderReader.mostLines)
                return Lines(text: read.text, from_line: read.fromLine, lines: read.lines, more: read.more)
            }
        }
        await server.addTool(Tool(name: "search_files",
                                  // not shown: read by the server's AI, not by the member
                                  description: "Lines that hold these words, in the files of a lent folder.",
                                  inputSchema: schema(["folder": "string", "words": "string", "path": "string"],
                                                      required: ["folder", "words"]),
                                  annotations: [.readOnly])) { arguments, _ in
            try await off {
                let found = try reader.searchFiles(folder: text(arguments, "folder"), words: text(arguments, "words"),
                                                   path: text(arguments, "path"))
                return FoundLines(found: found.found.map { .init(path: $0.path, line: $0.line, text: $0.text) },
                                  more: found.more)
            }
        }
        await list(of: server) { !reader.listFolders().isEmpty }
        return server
    }

    /// An iPhone's MCP server: `where_am_i`, answered only while the app is open, and listed only while the member
    /// has it turned on (`isOn`). Asked anyway while it is off, `place` says why not.
    public static func iphone(isOn: @escaping @Sendable () -> Bool = { true },
                              place: @escaping @Sendable () async throws -> Place) async -> Server {
        let server = Server(name: "marcel-iphone", version: version, capabilities: [.tools(listChanged: true)])
        // not shown: read by the server's AI, not by the member
        await server.addTool(Tool(name: "where_am_i", description: "Where this phone is now.",
                                  annotations: [.readOnly])) { _, _ in
            do {
                let place = try await place()
                return try CallTool.Result(structuredContent: Where(
                    latitude: place.latitude, longitude: place.longitude, accuracy_m: place.accuracy, at: at(place.at)))
            } catch let refused as PlaceRefused {
                return .error(refused.sentence)
            }
        }
        await list(of: server, while: isOn)
        return server
    }

    /// The tools are listed only while `lent` says so. They stay known to the server either way, so a call for one
    /// that is not listed gets its refusal in one sentence.
    private static func list(of server: Server, while lent: @escaping @Sendable () -> Bool) async {
        await server.setHandler(for: ListTools.self) { [weak server] _, _ in
            ListTools.Result(tools: lent() ? await server?.registeredTools ?? [] : [])
        }
    }

    // MARK: The contract's forms

    private struct Folders: Encodable {
        struct Folder: Encodable {
            var id: String
            var name: String
        }
        var folders: [Folder]
    }

    private struct Entries: Encodable {
        struct Entry: Encodable {
            var name: String
            var kind: String
            var size: Int?
            var changed_at: String

            /// `size` is written also when there is none: `null` for a folder, as the contract has it.
            func encode(to encoder: any Encoder) throws {
                var keyed = encoder.container(keyedBy: Keys.self)
                try keyed.encode(name, forKey: .name)
                try keyed.encode(kind, forKey: .kind)
                try keyed.encode(size, forKey: .size)
                try keyed.encode(changed_at, forKey: .changed_at)
            }

            enum Keys: String, CodingKey { case name, kind, size, changed_at }
        }
        var entries: [Entry]
        var more: Bool
    }

    private struct Lines: Encodable {
        var text: String
        var from_line: Int
        var lines: Int
        var more: Bool
    }

    private struct FoundLines: Encodable {
        struct Line: Encodable {
            var path: String
            var line: Int
            var text: String
        }
        var found: [Line]
        var more: Bool
    }

    private struct Where: Encodable {
        var latitude: Double
        var longitude: Double
        var accuracy_m: Double
        var at: String
    }

    // MARK: Asking and answering

    /// The answer in the contract's form, or the refusal's one sentence as an error.
    private static func answer(_ work: () throws -> some Encodable) throws -> CallTool.Result {
        do {
            return try CallTool.Result(structuredContent: work())
        } catch let refused as Refused {
            return .error(refused.sentence)
        }
    }

    /// The same for work that reads files: on a task of its own, which stops when the call is stopped (the server
    /// said `notifications/cancelled`, or the link closed).
    private static func off(_ work: @escaping @Sendable () throws -> some Encodable & Sendable) async throws
        -> CallTool.Result {
        let reading = Task.detached(priority: .utility) { try answer(work) }
        return try await withTaskCancellationHandler { try await reading.value } onCancel: { reading.cancel() }
    }

    private static func text(_ arguments: [String: Value], _ name: String) -> String {
        arguments[name]?.stringValue ?? ""
    }

    private static func whole(_ arguments: [String: Value], _ name: String) -> Int? { whole(arguments[name]) }

    /// A number from the server as a whole number: the nearest one, and the largest or smallest there is for one
    /// that fits none. Nil for what is no number. Whatever the server sends, nothing here stops the app.
    static func whole(_ value: Value?) -> Int? {
        if let whole = value?.intValue { return whole }
        guard let number = value?.doubleValue, !number.isNaN else { return nil }
        return Int(exactly: number.rounded()) ?? (number < 0 ? Int.min : Int.max)
    }

    private static func schema(_ properties: [String: String], required: [String]) -> Value {
        .object([
            "type": "object",
            "properties": .object(properties.mapValues { .object(["type": .string($0)]) }),
            "required": .array(required.map { .string($0) }),
        ])
    }

    /// A moment in whole seconds with an offset, as the contract writes it: 2026-12-30T05:35:17+00:00.
    static func at(_ date: Date) -> String {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime]
        formatter.timeZone = TimeZone(secondsFromGMT: 0)
        return formatter.string(from: date).replacingOccurrences(of: "Z", with: "+00:00")
    }
}
