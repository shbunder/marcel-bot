// swift-tools-version: 6.0
// MarcelLink: what a device lends to its member's Marcel, and the link it is asked over (docs/contract.md, "The link").
//
// - `LentFolders` reads the folders a member lent on a Mac, and refuses everything else. It depends on nothing, so the
//   part that guards the member's files is small and its tests are quick.
// - `MarcelLink` keeps the link open and answers over it as an MCP server. It is the only code of the apps that uses
//   the MCP Swift SDK, at one exact version (README.md, "What it brings").
import PackageDescription

let package = Package(
    name: "MarcelLink",
    defaultLocalization: "en",
    platforms: [.iOS(.v18), .macOS(.v15)],
    products: [
        .library(name: "LentFolders", targets: ["LentFolders"]),
        .library(name: "MarcelLink", targets: ["MarcelLink"]),
    ],
    dependencies: [
        .package(url: "https://github.com/modelcontextprotocol/swift-sdk.git", exact: "1.0.0"),
    ],
    targets: [
        .target(name: "LentFolders", resources: [.process("Localizable.xcstrings")]),
        .target(name: "MarcelLink", dependencies: ["LentFolders", .product(name: "MCP", package: "swift-sdk")]),
        .testTarget(name: "LentFoldersTests", dependencies: ["LentFolders"]),
        .testTarget(name: "MarcelLinkTests", dependencies: ["MarcelLink"]),
    ]
)
