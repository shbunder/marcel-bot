import AppKit
import ImageIO
import SwiftUI
import UniformTypeIdentifiers
import XCTest
@testable import PixelKit

/// Pictures of the window, compared pixel by pixel with the PNGs in `__Snapshots__/` (the rules of the other packages,
/// copied: test support cannot be shared between packages). The view is drawn in a real window that is never put on
/// screen, at two pixels a point whatever screen this Mac has. To accept a deliberate change, record again:
/// `make -C src/apps/mac record`, look at the new PNGs, and commit them. A missing picture is recorded and fails the
/// test, so a new one is never accepted without a look.
@MainActor
enum Snapshot {
    enum Variant: String, CaseIterable {
        case light, dark

        var scheme: ColorScheme { self == .dark ? .dark : .light }
        var appearance: NSAppearance? { NSAppearance(named: self == .dark ? .darkAqua : .aqua) }
    }

    static let scale = 2

    nonisolated static var referenceFolder: URL {
        URL(fileURLWithPath: #filePath).deletingLastPathComponent().appendingPathComponent("__Snapshots__")
    }

    nonisolated static var failureFolder: URL {
        // src/apps/mac/.build/window-snapshot-failures (ignored by git)
        URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().appendingPathComponent(".build/window-snapshot-failures")
    }

    nonisolated static var isRecording: Bool { ProcessInfo.processInfo.environment["MARCELWINDOW_RECORD"] == "1" }

    /// Draws `view` at `size` points in a window of its own, light or dark, with nothing moving.
    static func render<V: View>(_ view: V, variant: Variant, size: CGSize) -> CGImage? {
        let content = view
            .frame(width: size.width, height: size.height)
            .environment(\.colorScheme, variant.scheme)
            .environment(\.pixelReduceMotionOverride, true)
        let hosting = NSHostingView(rootView: content)
        hosting.frame = CGRect(origin: .zero, size: size)
        let window = NSWindow(contentRect: hosting.frame, styleMask: [.borderless], backing: .buffered, defer: false)
        window.appearance = variant.appearance
        window.contentView = hosting
        hosting.layoutSubtreeIfNeeded()
        // Twice round the run loop: a list and an avatar draw themselves only once they are in a window.
        for _ in 0..<2 { RunLoop.main.run(until: Date().addingTimeInterval(0.05)) }
        hosting.layoutSubtreeIfNeeded()
        guard let bitmap = NSBitmapImageRep(
            bitmapDataPlanes: nil, pixelsWide: Int(size.width) * scale, pixelsHigh: Int(size.height) * scale,
            bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
            bytesPerRow: 0, bitsPerPixel: 0) else { return nil }
        bitmap.size = size
        hosting.cacheDisplay(in: hosting.bounds, to: bitmap)
        return bitmap.cgImage
    }

    /// The macOS the pictures were drawn on (`__Snapshots__/runtime.txt`). Text is drawn differently from one macOS to
    /// the next, so comparing on another would fail for reasons that are not a change of design.
    nonisolated static var runtime: String {
        let version = ProcessInfo.processInfo.operatingSystemVersion
        return "\(version.majorVersion).\(version.minorVersion)"
    }

    static func checkRuntime(file: StaticString, line: UInt) -> Bool {
        let marker = referenceFolder.appendingPathComponent("runtime.txt")
        if isRecording {
            try? FileManager.default.createDirectory(at: referenceFolder, withIntermediateDirectories: true)
            try? Data((runtime + "\n").utf8).write(to: marker)
            return true
        }
        let recorded = (try? String(contentsOf: marker, encoding: .utf8))?
            .trimmingCharacters(in: .whitespacesAndNewlines)
        guard let recorded, recorded == runtime else {
            XCTFail("The pictures were drawn on macOS \(recorded ?? "(unknown)"), this Mac runs macOS \(runtime). "
                + "Record them again with `make -C src/apps/mac record` and look at them.", file: file, line: line)
            return false
        }
        return true
    }

    /// Checks `view` in light and dark against its pictures.
    static func assert<V: View>(
        _ view: V, named name: String, size: CGSize, variants: [Variant] = Variant.allCases,
        before: () -> Void = {}, file: StaticString = #filePath, line: UInt = #line
    ) {
        guard checkRuntime(file: file, line: line) else { return }
        for variant in variants {
            // What the window resets when it is made (which page is open) is set again for each picture.
            before()
            let fileName = "\(name).\(variant.rawValue).png"
            guard let image = render(view, variant: variant, size: size) else {
                XCTFail("\(fileName): the view did not draw", file: file, line: line)
                continue
            }
            compare(image, fileName: fileName, file: file, line: line)
        }
    }

    static func compare(_ image: CGImage, fileName: String, file: StaticString, line: UInt) {
        let reference = referenceFolder.appendingPathComponent(fileName)
        let exists = FileManager.default.fileExists(atPath: reference.path)
        if isRecording || !exists {
            do {
                try FileManager.default.createDirectory(at: referenceFolder, withIntermediateDirectories: true)
                try png(image).write(to: reference)
            } catch {
                XCTFail("\(fileName): could not record (\(error))", file: file, line: line)
                return
            }
            XCTFail("\(fileName): recorded a new picture. Look at it, then run the tests again.",
                    file: file, line: line)
            return
        }
        guard let data = try? Data(contentsOf: reference), let expected = decode(data) else {
            XCTFail("\(fileName): the picture could not be read", file: file, line: line)
            return
        }
        let result = difference(expected, image)
        guard result.differs else { return }
        try? FileManager.default.createDirectory(at: failureFolder, withIntermediateDirectories: true)
        let actualURL = failureFolder.appendingPathComponent(fileName)
        try? png(image).write(to: actualURL)
        XCTFail("\(fileName): \(result.message). This run's picture is at \(actualURL.path)", file: file, line: line)
    }

    struct Difference {
        var differs: Bool
        var message: String
    }

    /// A pixel counts as changed when any channel moves by more than 8 of 255, and one changed pixel fails.
    static func difference(_ expected: CGImage, _ actual: CGImage) -> Difference {
        guard expected.width == actual.width, expected.height == actual.height else {
            return Difference(differs: true, message: "the size changed from \(expected.width)×\(expected.height) "
                + "to \(actual.width)×\(actual.height) pixels")
        }
        let a = rgba(expected), b = rgba(actual)
        var changed = 0
        var index = 0
        while index < a.count {
            if abs(Int(a[index]) - Int(b[index])) > 8 || abs(Int(a[index + 1]) - Int(b[index + 1])) > 8
                || abs(Int(a[index + 2]) - Int(b[index + 2])) > 8 || abs(Int(a[index + 3]) - Int(b[index + 3])) > 8 {
                changed += 1
            }
            index += 4
        }
        let total = expected.width * expected.height
        let allowed = 0
        return Difference(differs: changed > allowed,
                          message: "\(changed) of \(total) pixels changed (allowed: \(allowed))")
    }

    static func rgba(_ image: CGImage) -> [UInt8] {
        var bytes = [UInt8](repeating: 0, count: image.width * image.height * 4)
        let space = CGColorSpace(name: CGColorSpace.sRGB)!
        bytes.withUnsafeMutableBytes { buffer in
            let context = CGContext(data: buffer.baseAddress, width: image.width, height: image.height,
                                    bitsPerComponent: 8, bytesPerRow: image.width * 4, space: space,
                                    bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
            context.draw(image, in: CGRect(x: 0, y: 0, width: image.width, height: image.height))
        }
        return bytes
    }

    static func png(_ image: CGImage) throws -> Data {
        let data = NSMutableData()
        guard let destination = CGImageDestinationCreateWithData(data, UTType.png.identifier as CFString, 1, nil)
        else { throw CocoaError(.fileWriteUnknown) }
        CGImageDestinationAddImage(destination, image, nil)
        guard CGImageDestinationFinalize(destination) else { throw CocoaError(.fileWriteUnknown) }
        return data as Data
    }

    static func decode(_ data: Data) -> CGImage? {
        guard let source = CGImageSourceCreateWithData(data as CFData, nil) else { return nil }
        return CGImageSourceCreateImageAtIndex(source, 0, nil)
    }
}
