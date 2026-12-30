import Foundation

/// What the phone answers when Marcel asks it something only the phone knows (LOC-1). marcel-agent declares these
/// tools; when Marcel calls one, the turn ends with the question, and the app sends the answer as the next turn's
/// message, so the member sees one reply.
public enum PhoneAnswer: Equatable, Sendable {
    /// The town, and the position to about a kilometre: never the street.
    case located(place: String, latitude: Double, longitude: Double, timeZone: String)
    /// The member's calendar and reminders for the days asked (PHONE-1).
    case calendar(CalendarPage)
    /// The people in the member's contacts whose name matches the one asked (MAR-231).
    case contacts(ContactsPage)
    /// A message, mail, call or route opened for the member to send or start, or not (MAR-231).
    case handedOff(HandOff)
    /// The phone has nothing that opens this hand-off, such as Mail when it is not installed.
    case couldNotOpen(HandOff)
    /// The member has not allowed Marcel to see this: "where this phone is", "their calendar and reminders",
    /// "their contacts".
    case notAllowed(to: String)
    /// Marcel asked in a way the phone cannot answer; the sentence says what is wrong.
    case wrongQuestion(String)
    /// No position came in time.
    case unknown
    /// The member has "Say where this phone is" turned off: the phone was not asked.
    case placeTurnedOff

    /// What Marcel hears when it asks for the place while the switch is off: why not, and where the member turns it
    /// on, so that Marcel can tell them.
    // not shown: words for the model
    public static let placeTurnedOffSentence = "This phone does not say where it is: its owner has that turned off. "
        // not shown: words for the model
        + "They can turn it on in the Marcel app on this phone: the avatar, then \"This phone\", then "
        + "\"Say where this phone is\"." // not shown: words for the model

    /// The tools the phone answers, by the names marcel-agent gives them.
    public static let tools: Set<String> = ["phone_location", "phone_calendar", "phone_contacts", "phone_hand_off"]

    /// The answer as the model reads it: JSON with its keys in a fixed order.
    public var json: String {
        let object: [String: Any] = switch self {
        case let .located(place, latitude, longitude, timeZone):
            ["place": place, "latitude": Self.aboutAKilometre(latitude),
             "longitude": Self.aboutAKilometre(longitude), "time_zone": timeZone]
        case let .calendar(page): page.json
        case let .contacts(page): page.json
        case let .handedOff(handOff): handOff.json
        case let .couldNotOpen(handOff):
            // not shown: words for the model
            ["error": "This phone could not open \(handOff.app), so nothing was opened and nothing was sent.",
             "sent": false]
        // not shown: words for the model
        case let .notAllowed(what): ["error": "The member has not allowed Marcel to see \(what)."]
        case let .wrongQuestion(sentence): ["error": sentence]
        case .unknown: ["error": "This phone could not tell where it is just now."] // not shown: words for the model
        // not shown: words for the model
        case .placeTurnedOff: ["error": Self.placeTurnedOffSentence]
        }
        let data = (try? JSONSerialization.data(withJSONObject: object, options: [.sortedKeys, .withoutEscapingSlashes])) ?? Data()
        return String(decoding: data, as: UTF8.self)
    }

    /// Two decimals of a degree: about a kilometre. A decimal number, so the JSON says 51.05, not 51.049999999999997.
    /// A latitude or longitude as a phone gives it to Marcel: two decimals, about a kilometre.
    public static func toAboutAKilometre(_ degrees: Double) -> Double {
        (degrees * 100).rounded() / 100
    }

    static func aboutAKilometre(_ degrees: Double) -> NSDecimalNumber {
        NSDecimalNumber(string: String(format: "%.2f", locale: Locale(identifier: "en_US_POSIX"), degrees))
    }
}

/// Answers Marcel's questions for the phone. The app's answers ask iOS; tests use a fake.
public protocol PhoneAnswering: Sendable {
    /// `question` is the tool Marcel called, with what it asked in `arguments`.
    func answer(_ question: Reply.Step) async -> PhoneAnswer
}

/// Stands before the phone's own answers: where the phone is, is asked only while the member has "Say where this
/// phone is" turned on. Off, the phone is not asked at all, so iOS shows no question of its own, and Marcel hears why.
public struct BehindThePlaceSwitch: PhoneAnswering {
    private let isOn: @Sendable () -> Bool
    private let phone: any PhoneAnswering

    public init(isOn: @escaping @Sendable () -> Bool, phone: any PhoneAnswering) {
        self.isOn = isOn
        self.phone = phone
    }

    public func answer(_ question: Reply.Step) async -> PhoneAnswer {
        if question.name == "phone_location", !isOn() { return .placeTurnedOff } // not shown: the name of a tool
        return await phone.answer(question)
    }
}
