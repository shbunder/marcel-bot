// swift-tools-version: 6.0
// The Mac app's window: the strip of places, the list, the middle and the talk. A package of its own so its screens
// have tests; the app (../App) only opens the window.
import PackageDescription

let package = Package(
    name: "MarcelWindow",
    defaultLocalization: "en",
    platforms: [.macOS(.v15)],
    products: [.library(name: "MarcelWindow", targets: ["MarcelWindow"])],
    dependencies: [
        .package(path: "../../MarcelCore"),
        .package(path: "../../PixelKit"),
        .package(path: "../../AvatarKit"),
        .package(path: "../../MarcelChat"),
        .package(path: "../../MarcelLink"),
    ],
    targets: [
        .target(
            name: "MarcelWindow",
            dependencies: [
                .product(name: "MarcelCore", package: "MarcelCore"),
                .product(name: "PixelKit", package: "PixelKit"),
                .product(name: "AvatarKit", package: "AvatarKit"),
                .product(name: "MarcelChat", package: "MarcelChat"),
                .product(name: "LentFolders", package: "MarcelLink"),
                .product(name: "MarcelLink", package: "MarcelLink"),
            ],
            resources: [.process("Localizable.xcstrings")]
        ),
        .testTarget(name: "MarcelWindowTests", dependencies: ["MarcelWindow"], exclude: ["__Snapshots__"]),
    ]
)
