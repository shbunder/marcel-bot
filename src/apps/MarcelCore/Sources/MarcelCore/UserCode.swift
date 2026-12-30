import Foundation

/// The code a new device shows, as the member scanned or typed it (docs/contract.md, "Signing in", step 3).
///
/// A scanned code is an address with the code in it. Only the code is taken: the address is never opened and never
/// asked anything, so a code made by somebody else cannot send the app to another server.
public struct UserCode: Equatable, Sendable {
    /// Eight letters or digits in two groups: `WDJB-MJHT`.
    public let text: String

    static let length = 8

    /// Nil for anything that holds no code of eight letters or digits.
    public init?(_ scannedOrTyped: String) {
        let given = scannedOrTyped.trimmingCharacters(in: .whitespacesAndNewlines)
        let name = "user_code" // not shown: a name in an address
        let inAnAddress = URLComponents(string: given)?.queryItems?.first { $0.name == name }?.value
        // An address without the code in it is no code: its own letters are not taken for one.
        if inAnAddress == nil, given.contains("://") { return nil }
        let letters = (inAnAddress ?? given).uppercased().unicodeScalars.filter {
            ("A"..."Z").contains($0) || ("0"..."9").contains($0)
        }
        guard letters.count == Self.length else { return nil }
        let all = String(String.UnicodeScalarView(letters))
        text = all.prefix(4) + "-" + all.suffix(4)
    }
}
