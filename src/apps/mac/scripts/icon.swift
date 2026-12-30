// Makes a Mac icon (.icns) from the iPhone's square picture: the same picture in the round-cornered shape a Mac icon
// has, with the room around it macOS expects. Run by `make -C src/apps/mac icons` after the picture changed; the
// result is kept in git, so building the app needs no drawing.
//
//     swift icon.swift <the 1024-pixel PNG> <the .icns to write>
import AppKit
import Foundation

let arguments = CommandLine.arguments
guard arguments.count == 3, let source = NSImage(contentsOfFile: arguments[1]),
      let picture = source.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
    FileHandle.standardError.write(Data("usage: swift icon.swift <the 1024-pixel PNG> <the .icns to write>\n".utf8))
    exit(2)
}

/// The picture at `side` pixels: 824 of 1024 wide, centred, its corners rounded.
func icon(side: Int) -> Data {
    let space = CGColorSpace(name: CGColorSpace.sRGB)!
    let context = CGContext(data: nil, width: side, height: side, bitsPerComponent: 8, bytesPerRow: 0, space: space,
                            bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
    let unit = CGFloat(side) / 1024
    let box = CGRect(x: 100 * unit, y: 100 * unit, width: 824 * unit, height: 824 * unit)
    context.addPath(CGPath(roundedRect: box, cornerWidth: 185 * unit, cornerHeight: 185 * unit, transform: nil))
    context.clip()
    // The picture is made of big squares: keep their edges sharp where it is drawn large.
    context.interpolationQuality = side >= 512 ? .none : .high
    context.draw(picture, in: box)
    let image = context.makeImage()!
    return NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:])!
}

let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString + ".iconset")
try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
defer { try? FileManager.default.removeItem(at: folder) }
for points in [16, 32, 128, 256, 512] {
    try icon(side: points).write(to: folder.appendingPathComponent("icon_\(points)x\(points).png"))
    try icon(side: points * 2).write(to: folder.appendingPathComponent("icon_\(points)x\(points)@2x.png"))
}
let make = Process()
make.executableURL = URL(fileURLWithPath: "/usr/bin/iconutil")
make.arguments = ["--convert", "icns", "--output", arguments[2], folder.path]
try make.run()
make.waitUntilExit()
exit(make.terminationStatus)
