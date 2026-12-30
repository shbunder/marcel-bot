import Foundation

/// The example messages of `src/contract/`: what the server and the apps say to each other (docs/contract.md). The
/// server's tests check that it answers in this form; these tests check that the apps can read it.
enum Contract {
    static let folder = URL(fileURLWithPath: #filePath)
        .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("contract")

    /// The example called `name`, as it is written.
    static func text(_ name: String) -> String {
        let file = folder.appendingPathComponent(name + ".json")
        guard let text = try? String(contentsOf: file, encoding: .utf8) else {
            fatalError("no example \(file.path)")
        }
        return text
    }
}
