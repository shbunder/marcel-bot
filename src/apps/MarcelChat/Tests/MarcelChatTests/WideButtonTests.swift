import AvatarKit
import PixelKit
import SwiftUI
import XCTest
@testable import MarcelChat

/// The wide button every form ends with, switched off: "Make the project" before there is a name.
final class WideButtonTests: XCTestCase {
    private let looks = [MemberLook.standIn] + AvatarLook.readyMade.joined().map { MemberLook($0) }

    /// On every member's colour, in light and in dark, the words of a switched-off button stand out from its ground
    /// by 3:1 at least. The button's usual dark words at half strength did not in dark: the ground goes dark there.
    func testTheWordsOnASwitchedOffButtonCanBeReadInLightAndInDark() {
        for scheme in [ColorScheme.light, .dark] {
            for look in looks {
                let ground = WideButton.offGround(look.button, scheme)
                let words = WideButton.offWords(on: look.button, scheme)
                XCTAssertGreaterThanOrEqual(words.contrast(with: ground), 3,
                                            "\(scheme) on \(look.button): \(words.contrast(with: ground))")
                // As it was drawn before: the dark words and the ground, both at half strength on the page.
                let groundWas = look.button.mixed(with: Neutral.background(scheme), amount: 0.5)
                let wordsWere = look.buttonText.mixed(with: groundWas, amount: 0.5)
                if scheme == .dark { XCTAssertLessThan(wordsWere.contrast(with: groundWas), 3, "the fault this repairs") }
            }
        }
    }

    /// Switched off still looks switched off: a paler ground than the button's own, and words less strong than the
    /// page's text.
    func testASwitchedOffButtonIsPalerThanOneThatIsOn() {
        for scheme in [ColorScheme.light, .dark] {
            for look in looks {
                let ground = WideButton.offGround(look.button, scheme)
                XCTAssertNotEqual(ground, look.button)
                XCTAssertLessThan(WideButton.offWords(on: look.button, scheme).contrast(with: ground),
                                  Neutral.text(scheme).contrast(with: ground))
            }
        }
    }
}
