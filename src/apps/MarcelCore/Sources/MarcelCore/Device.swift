import Foundation
#if canImport(UIKit)
import UIKit
#endif

/// What a device says of itself when it signs in (docs/contract.md, "Signing in"): the name the member will know it by
/// in the list of their devices, and whether it is an iPhone or a Mac.
public struct ThisDevice: Codable, Equatable, Sendable {
    public enum Kind: String, Codable, Sendable {
        case iphone, mac
    }

    public var name: String
    public var kind: Kind

    public init(name: String, kind: Kind) {
        self.name = name
        self.kind = kind
    }

    /// A device of this kind without a name of its own: what the tests sign in as.
    public static var plain: ThisDevice {
        #if canImport(UIKit)
        ThisDevice(name: "iPhone", kind: .iphone) // not shown: a device's own name
        #else
        ThisDevice(name: "Mac", kind: .mac) // not shown: a device's own name
        #endif
    }

    /// This device, by the name it has in its own settings.
    @MainActor public static var current: ThisDevice {
        #if canImport(UIKit)
        ThisDevice(name: tidy(UIDevice.current.name, or: plain.name), kind: .iphone)
        #else
        ThisDevice(name: tidy(Host.current().localizedName ?? "", or: plain.name), kind: .mac)
        #endif
    }

    /// One line of at most 100 characters, as the server takes it; `otherwise` when nothing is left.
    static func tidy(_ name: String, or otherwise: String) -> String {
        let line = name.components(separatedBy: .newlines).joined(separator: " ")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        return line.isEmpty ? otherwise : String(line.prefix(100))
    }
}

/// One of the member's signed-in devices, as `GET /devices` lists it.
public struct SignedInDevice: Equatable, Sendable, Identifiable {
    public var id: String
    public var name: String
    /// `iphone` or `mac`; a kind this version does not know is kept as it came.
    public var kind: String
    /// When it last asked the server something.
    public var seenAt: Date?
    /// The device that asked for the list.
    public var thisOne: Bool
    /// Whether its link is open: the member's Marcel can ask it something now.
    public var on: Bool
    /// The names of the tools it offered last, also while it is off (docs/contract.md, "The link").
    public var offers: [String]

    public init(id: String, name: String, kind: String, seenAt: Date? = nil, thisOne: Bool = false, on: Bool = false,
                offers: [String] = []) {
        self.id = id
        self.name = name
        self.kind = kind
        self.seenAt = seenAt
        self.thisOne = thisOne
        self.on = on
        self.offers = offers
    }

    /// What a device lends its member's Marcel, by the tools it offers.
    public enum Lends: Equatable, Sendable {
        /// A Mac's folders, read only.
        case folders
        /// Where a phone is.
        case place
    }

    /// Nil for a device that lends nothing, or only what this version does not know.
    public var lends: Lends? {
        let folders: Set = ["list_folders", "list_files", "read_file", "search_files"] // not shown: names of tools
        if !folders.isDisjoint(with: offers) { return .folders }
        if offers.contains("where_am_i") { return .place } // not shown: a name of a tool
        return nil
    }
}

/// A device that asked to be signed in and shows a code, as the member who is to say yes reads it.
public struct WaitingDevice: Equatable, Sendable {
    public var name: String
    public var kind: String
    public var askedAt: Date?

    public init(name: String, kind: String, askedAt: Date? = nil) {
        self.name = name
        self.kind = kind
        self.askedAt = askedAt
    }
}

enum ServerTime {
    /// A moment as the server writes it: whole seconds with an offset, such as 2026-12-30T05:35:17+00:00.
    static func date(_ text: String?) -> Date? {
        guard let text else { return nil }
        return ISO8601DateFormatter().date(from: text)
    }
}
