// swift-tools-version: 6.0
// MarcelLink: what a device lends to its member's Marcel. `LentFolders` reads the folders a member lent on a Mac, and
// refuses everything else; it depends on nothing, so that the part that guards the member's files is small and its
// tests are quick.
import PackageDescription

let package = Package(
    name: "MarcelLink",
    defaultLocalization: "en",
    platforms: [.iOS(.v18), .macOS(.v15)],
    products: [.library(name: "LentFolders", targets: ["LentFolders"])],
    targets: [
        .target(name: "LentFolders", resources: [.process("Localizable.xcstrings")]),
        .testTarget(name: "LentFoldersTests", dependencies: ["LentFolders"]),
    ]
)
