import AvatarKit
import Foundation
import MarcelCore
import Observation

/// An avatar from a member's own words (docs/contract.md, "Avatars"): the AI writes the recipe, the app checks and
/// draws it.
///
/// One drawing is made at a time. A drawing that breaks a rule of the ready-made ones never reaches the member: it
/// goes back to the AI with every fault and a picture of it, up to the third try. What passed is offered, up to
/// three, and the earlier ones stay beside the new one to choose from. Only the member's tap chooses; the page that
/// shows this saves the choice.
///
/// Each drawing has a `request` the app makes up and keeps until the answer is there. When no answer comes, or the
/// app was closed meanwhile, the same request goes again: the server gives the same drawing and nothing is paid twice.
@MainActor
@Observable
public final class AvatarDrawingModel {
    /// Where the words, what was offered and the request under way are kept between two starts of the app.
    public struct Memory {
        public var read: () -> Data?
        /// Nil: nothing is kept any more.
        public var write: (Data?) -> Void

        public init(read: @escaping () -> Data?, write: @escaping (Data?) -> Void) {
            self.read = read
            self.write = write
        }

        static let key = "marcel.avatar-drawings" // not shown: a key

        /// On this device, by the place that draws: Marcel's own avatar, a new project, one project. All places are
        /// in one entry, so that signing out forgets them together (`forgetAll`).
        public static func onThisDevice(_ place: String, defaults: UserDefaults = .standard) -> Memory {
            Memory(read: { (defaults.dictionary(forKey: key) as? [String: Data])?[place] },
                   write: { new in
                       var all = (defaults.dictionary(forKey: key) as? [String: Data]) ?? [:]
                       all[place] = new
                       if all.isEmpty { defaults.removeObject(forKey: key) } else { defaults.set(all, forKey: key) }
                   })
        }

        /// Forgets what every place kept: for a device that signs out, so that the next member finds no words and
        /// no drawing of the one before. Every model that is alive forgets too, at once, and a drawing one of them
        /// has under way changes nothing any more: nothing is written back after this.
        @MainActor
        public static func forgetAll(defaults: UserDefaults = .standard) {
            AvatarDrawingModel.everyModelLetsGo()
            defaults.removeObject(forKey: key)
        }

        /// Nowhere: for a demo and for pictures.
        public static var nowhere: Memory { Memory(read: { nil }, write: { _ in }) }
    }

    /// How a recipe is checked, and drawn for the AI to look at.
    public struct Check {
        /// Each rule the recipe breaks and where, as sentences for the AI. Empty when the app draws it as it is.
        public var faults: (String) -> [String]
        /// The drawing as a PNG, or nil when there is nothing to draw.
        public var picture: (String) -> Data?

        public init(faults: @escaping (String) -> [String], picture: @escaping (String) -> Data?) {
            self.faults = faults
            self.picture = picture
        }

        /// With the rules of the ready-made avatars, as AvatarKit draws.
        public static var asTheAppDraws: Check {
            Check(faults: { OwnAvatar.faults(recipeJSON: $0) }, picture: { OwnAvatar.picture(recipeJSON: $0) })
        }
    }

    /// How many drawings a member gets to choose from.
    public static let most = 3
    /// What the server takes: the words, the faults and each fault in characters as it counts them, the picture in
    /// bytes.
    static let longestWords = 300
    static let mostFaults = 20
    static let longestFault = 300
    static let largestPicture = 1_000_000

    /// The app's own sentence for a drawing that still breaks a rule after the last try. Rules and tries are the
    /// app's and the AI's business, not the member's.
    public static var didNotWork: String {
        String(localized: "That did not work. Your words are still here. Other words may help.", bundle: .module)
    }

    /// The member's words, at most 300 characters as the server counts them.
    public var words: String {
        get { written }
        set { written = Self.fitting(newValue, Self.longestWords) }
    }
    /// The drawings that passed, oldest first: these are what the member chooses from.
    public private(set) var offered: [AvatarDrawing] = []
    /// A drawing is being made now.
    public private(set) var making = false
    /// Why the last drawing was not made; nil when all is well. The server's own sentence as it comes.
    public private(set) var problem: String?
    /// The server no longer knows this device's sign-in.
    public private(set) var signedOut = false
    /// The recipe of an avatar of the member's own, to change that one; nil to draw a new one.
    public var from: String?

    private var written = ""
    private var pending: Pending?
    @ObservationIgnored private let client: any AvatarDrawingsClient
    @ObservationIgnored private let memory: Memory
    @ObservationIgnored private let check: Check
    /// Counts each making and each forgetting. A drawing that comes in under an older number was forgotten
    /// meanwhile, or is not the newest: it changes nothing and writes nothing.
    @ObservationIgnored private var turn = 0

    /// The models that are alive, to tell when every place forgets (`Memory.forgetAll`).
    private final class Alive {
        weak var model: AvatarDrawingModel?
        init(_ model: AvatarDrawingModel) { self.model = model }
    }
    private static var alive: [Alive] = []

    fileprivate static func everyModelLetsGo() {
        alive.removeAll { $0.model == nil }
        for one in alive { one.model?.letGo() }
    }

    /// The drawing that is asked for and not there yet.
    private struct Pending: Codable, Equatable {
        var request: String
        var words: String
        var from: String?
        /// The drawing's id, once the server gave one.
        var id: String?
        /// It ended with a reason that was told: it waits for the member's own press.
        var stopped = false
    }

    private struct Kept: Codable {
        var words: String
        var offered: [AvatarDrawing]
        var pending: Pending?
    }

    public init(client: any AvatarDrawingsClient, from: String? = nil, memory: Memory = .nowhere,
                check: Check = .asTheAppDraws) {
        self.client = client
        self.from = from
        self.memory = memory
        self.check = check
        if let data = memory.read(), let kept = try? JSONDecoder().decode(Kept.self, from: data) {
            written = Self.fitting(kept.words, Self.longestWords)
            offered = Array(kept.offered.prefix(Self.most))
            pending = kept.pending
        }
        Self.alive.removeAll { $0.model == nil }
        Self.alive.append(Alive(self))
    }

    /// The words as they go to the server: without the space around them.
    private var sent: String { written.trimmingCharacters(in: .whitespacesAndNewlines) }

    /// A drawing can be asked for: there are words, none is being made, and fewer than three are offered.
    public var canDraw: Bool { !making && offered.count < Self.most && !sent.isEmpty }

    /// A drawing was being made when the app was closed or the page left: `goOn` takes it up.
    public var isWaiting: Bool { pending.map { !$0.stopped } ?? false }

    /// Makes one drawing from the words: the first, or another one beside those offered. When the last one ended
    /// with a reason and the words are the same, its request goes again, so that what was made is not paid twice.
    public func draw() async {
        guard canDraw else { return }
        if let waiting = pending, waiting.words == sent, waiting.from == from {
            pending?.stopped = false
        } else {
            pending = Pending(request: AvatarDrawing.newRequest(), words: sent, from: from)
        }
        keep()
        await make(pressed: true)
    }

    /// Goes on with a drawing that was being made when the app was closed: the same request, or the drawing by its
    /// id. Asks nothing when the last one ended with a reason; that one waits for the member's press.
    public func goOn() async {
        guard !making, isWaiting, offered.count < Self.most else { return }
        await make(pressed: false)
    }

    /// Forgets the words, what was offered and what was asked for, here and on the device: after the member chose,
    /// and when this device signs out. A drawing that is under way changes nothing any more when it comes in: it is
    /// not offered, not sent back to be mended, and nothing of it is written. A new one can be asked for at once.
    public func forget() {
        letGo()
        memory.write(nil)
    }

    /// Forgets here, without writing: what is under way is no longer this model's.
    private func letGo() {
        turn += 1
        making = false
        written = ""
        offered = []
        pending = nil
        problem = nil
        signedOut = false
    }

    // MARK: Making one

    private func make(pressed: Bool) async {
        turn += 1
        let mine = turn
        making = true
        problem = nil
        // Forgotten meanwhile, a newer drawing may be under way: its `making` is not this one's to switch off.
        defer { if mine == turn { making = false } }
        // A request the server no longer takes is replaced once, and only when the member pressed: opening the app
        // never pays for a new drawing.
        var mayStartAnew = pressed
        while mine == turn, var now = pending {
            do {
                var drawing: AvatarDrawing
                if let id = now.id {
                    drawing = try await client.drawing(id)
                } else {
                    drawing = try await client.draw(now.words, request: now.request, from: now.from)
                    guard mine == turn else { return }
                    now.id = drawing.id
                    pending = now
                    keep()
                }
                while true {
                    // After every answer: what was forgotten meanwhile is not offered, not kept and not mended.
                    guard mine == turn else { return }
                    let faults = check.faults(drawing.recipe)
                    if faults.isEmpty {
                        offered.append(drawing)
                        pending = nil
                        keep()
                        return
                    }
                    guard drawing.attempt < AvatarDrawing.tries else { throw AvatarDrawingsError.noMoreTries }
                    drawing = try await client.again(drawing.id, attempt: drawing.attempt,
                                                     faults: Self.fitting(faults), picture: picture(of: drawing))
                }
            } catch {
                // Forgotten meanwhile: nothing is said and nothing is kept, whatever went wrong.
                guard mine == turn else { return }
                // A request the app itself stopped is no fault of the server: nothing is said, and `goOn` takes the
                // drawing up again.
                if Stopped.was(error) { return }
                let known = (error as? AvatarDrawingsError) ?? .outOfReach
                switch known {
                case .noMoreTries:
                    pending = nil
                    keep()
                    problem = Self.didNotWork
                    return
                case .gone, .otherWords:
                    guard mayStartAnew else {
                        pending = nil
                        keep()
                        if pressed { problem = known.sentence }
                        return
                    }
                    mayStartAnew = false
                    pending = Pending(request: AvatarDrawing.newRequest(), words: now.words, from: now.from)
                    keep()
                default:
                    if known == .signedOut { signedOut = true }
                    problem = known.sentence
                    pending?.stopped = true
                    keep()
                    return
                }
            }
        }
    }

    private func picture(of drawing: AvatarDrawing) -> Data? {
        guard let png = check.picture(drawing.recipe), png.count <= Self.largestPicture else { return nil }
        return png
    }

    private func keep() {
        memory.write(try? JSONEncoder().encode(Kept(words: written, offered: offered, pending: pending)))
    }

    // MARK: What the server takes

    /// At most twenty faults of at most 300 characters each, none empty.
    static func fitting(_ faults: [String]) -> [String] {
        Array(faults.map { fitting($0, longestFault) }.filter { !$0.isEmpty }.prefix(mostFaults))
    }

    /// The start of a text that is at most `most` characters as the server counts them (Unicode scalars), cut
    /// between two signs as a person sees them, never inside one.
    static func fitting(_ text: String, _ most: Int) -> String {
        guard text.unicodeScalars.count > most else { return text }
        var fits = "", count = 0
        for sign in text {
            count += sign.unicodeScalars.count
            if count > most { break }
            fits.append(sign)
        }
        return fits
    }
}
