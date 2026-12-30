import Foundation

/// "Say where this phone is", on "This phone": whether the member lets Marcel ask where this phone is. Kept in the
/// app's settings, and off until the member turns it on. iOS asks its own question only after that.
enum PlaceSwitch {
    static let key = "MarcelSaysWhereItIs" // not shown: a settings key

    static var isOn: Bool { UserDefaults.standard.bool(forKey: key) }

    static func set(_ on: Bool) { UserDefaults.standard.set(on, forKey: key) }

    /// What Marcel hears when it asks anyway.
    static var offSentence: String {
        String(localized: "This phone does not say where it is: its owner has that turned off.")
    }
}
