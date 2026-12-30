import MarcelCore

/// Answers each of Marcel's questions for the phone with the part of iOS that knows (LOC-1, PHONE-1, MAR-231).
struct ThePhone: PhoneAnswering {
    /// The phone as the app uses it: its place is asked only while "Say where this phone is" is on.
    static var behindItsSwitch: any PhoneAnswering {
        BehindThePlaceSwitch(isOn: { PlaceSwitch.isOn }, phone: ThePhone())
    }

    func answer(_ question: Reply.Step) async -> PhoneAnswer {
        switch question.name {
        case "phone_location": await PhoneLocator().answer(question)
        case "phone_calendar": await PhoneCalendar().answer(question)
        case "phone_contacts": await PhoneContacts().answer(question)
        case "phone_hand_off": await PhoneHandOff().answer(question)
        default: .unknown
        }
    }
}
