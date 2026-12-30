import MarcelCore
import PixelKit
import SwiftUI
import XCTest
@testable import MarcelChat

/// The projects on screen: a project in the list, and what stands under its sidekick in the talk.
@MainActor
final class ProjectsScreensTests: XCTestCase {
    static let garden = Project(
        id: "prj_garden", name: "Garden", goal: "A new terrace before summer",
        sidekick: Sidekick(name: "Moss", avatar: "frog", tone: "warm", model: "auto"),
        folders: [ProjectFolder(device: "dev_mac1", folder: "fld_garden", name: "Garden plans", on: false)],
        waiting: [Waiting(id: "wait_1", device: "dev_mac1", what: "Read the price of the stones in quote.txt")])
    static let taxes = Project(
        id: "prj_taxes", name: "Taxes 2026", sidekick: Sidekick(name: "Abacus", avatar: "owl", tone: "plain", model: "auto"),
        folders: [ProjectFolder(device: "dev_mac1", folder: "fld_taxes", name: "Taxes 2026", on: true)])
    static let devices = [SignedInDevice(id: "dev_mac1", name: "Ann's MacBook", kind: "mac"),
                          SignedInDevice(id: "dev_phone1", name: "Ann's iPhone", kind: "iphone", thisOne: true)]

    private struct Ground<Content: View>: View {
        @ViewBuilder var content: Content
        @Environment(\.colorScheme) private var scheme

        var body: some View {
            content
                .padding(.horizontal, 16)
                .padding(.vertical, 12)
                .frame(maxWidth: .infinity, alignment: .topLeading)
                .background(Neutral.background(scheme).color)
        }
    }

    func testAProjectInTheListShowsItsSidekicksAnimalItsNameAndWhatWaits() {
        Snapshot.assert(Ground {
            VStack(alignment: .leading, spacing: 0) {
                ProjectRow(project: Self.garden)
                ProjectRow(project: Self.taxes)
            }
        }, named: "ProjectRows", variants: [.light, .dark, .largestText], padding: 0)
        XCTAssertEqual(ProjectRow.under(Self.garden), "With Moss · something waits for a Mac")
        XCTAssertEqual(ProjectRow.under(Self.taxes), "With Abacus")
    }

    func testUnderTheSidekickStandWhatItReadsAndWhatWaits() {
        Snapshot.assert(Ground { ProjectNotes(project: Self.garden, devices: Self.devices) { _ in } },
                        named: "ProjectNotesWaiting", variants: [.light, .dark, .largestText], padding: 0)
        Snapshot.assert(Ground { ProjectNotes(project: Self.taxes, devices: Self.devices) { _ in } },
                        named: "ProjectNotesOn", variants: [.light], padding: 0)
        var none = Self.taxes
        none.folders = []
        Snapshot.assert(Ground { ProjectNotes(project: none, devices: Self.devices) { _ in } },
                        named: "ProjectNotesNoFolder", variants: [.light], padding: 0)
    }

    func testAFolderSaysWhichMacItIsOnAndWhetherThatMacIsOn() {
        let mac = ProjectNotes.mac("dev_mac1", Self.devices)
        XCTAssertEqual(mac, "Ann's MacBook")
        XCTAssertEqual(ProjectNotes.says(Self.taxes.folders[0], on: mac), "Reads “Taxes 2026” on Ann's MacBook.")
        XCTAssertEqual(ProjectNotes.says(Self.garden.folders[0], on: mac),
                       "“Garden plans” is on Ann's MacBook, which is off now.")
    }

    func testAMacThatIsNotKnownIsAMac() {
        XCTAssertEqual(ProjectNotes.mac("dev_other", Self.devices), "a Mac")
        XCTAssertEqual(ProjectNotes.mac("dev_mac1", nil), "a Mac", "while the devices are not loaded")
    }

    func testWhatWaitsSaysWhichMacItWaitsForAndWhat() {
        XCTAssertEqual(ProjectNotes.says(Self.garden.waiting[0], for: "Ann's MacBook"),
                       "Waits for Ann's MacBook: Read the price of the stones in quote.txt")
    }

    func testTheBarHasAPlaceForProjectsOnlyWhereThereAreProjectsToShow() {
        XCTAssertEqual(ChatSection.allCases, [.conversation, .sides, .projects])
        XCTAssertEqual(ChatSection.projects.title, "Projects")
    }
}
