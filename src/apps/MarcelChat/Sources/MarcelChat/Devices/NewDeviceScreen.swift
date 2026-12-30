import CoreImage
import CoreImage.CIFilterBuiltins
import MarcelCore
import PixelKit
import SwiftUI

/// A new device signing in (docs/contract.md, "Signing in"): the one field for the server's address, then the code to
/// scan or type on a device of the member that is signed in already. The same screen on an iPhone and on a Mac.
public struct NewDeviceScreen: View {
    @Bindable var model: NewDeviceModel
    /// Back to where the member came from. Nil where there is nowhere to go back to.
    var back: (() -> Void)?
    @Environment(\.colorScheme) private var scheme

    public init(model: NewDeviceModel, back: (() -> Void)? = nil) {
        self.model = model
        self.back = back
    }

    public var body: some View {
        ScrollView {
            NewDeviceContent(model: model, back: back).padding(ConnectionMetrics.inset)
        }
        .background(Neutral.background(scheme).color.ignoresSafeArea())
        .withoutNavigationBar()
        .onDisappear { model.stop() }
    }
}

/// What the screen draws, without the scroll view around it (the snapshot tests draw this).
public struct NewDeviceContent: View {
    @Bindable var model: NewDeviceModel
    var back: (() -> Void)?
    @Environment(\.colorScheme) private var scheme

    public init(model: NewDeviceModel, back: (() -> Void)? = nil) {
        self.model = model
        self.back = back
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 24) {
            switch model.step {
            case .address, .asking: address
            case .waiting(let code): waiting(code)
            case .ended(let why): ended(why)
            }
        }
        .frame(maxWidth: 480, alignment: .leading)
        .frame(maxWidth: .infinity)
    }

    @ViewBuilder private var address: some View {
        ScreenHeader(title: String(localized: "Sign in with another device", bundle: .module),
                     subtitle: String(localized: "A device where you are signed in lets this one in.", bundle: .module),
                     back: back)
        EntryField(label: String(localized: "Address of the server", bundle: .module), text: $model.address,
                   help: String(localized: "Where Marcel runs at home.", bundle: .module), isLink: true)
        if let problem = model.problem { WarningBox(text: problem) }
        WideButton(title: String(localized: "Show the code", bundle: .module), isMain: true,
                   isEnabled: !model.address.trimmingCharacters(in: .whitespaces).isEmpty,
                   isBusy: model.step == .asking) { model.ask() }
    }

    @ViewBuilder private func waiting(_ code: SignInCode) -> some View {
        ScreenHeader(title: String(localized: "Let this device in", bundle: .module), back: { model.stop() })
        Text("""
            On a device where you are signed in, open Devices, choose “Let a new device in”, and scan this code or \
            type it.
            """, bundle: .module)
            .foregroundStyle(Neutral.text(scheme).color)
            .fixedSize(horizontal: false, vertical: true)
        VStack(spacing: 16) {
            CodePicture(link: code.link)
                .frame(width: 220, height: 220)
                .accessibilityLabel(String(localized: "The code to scan", bundle: .module))
            Text(code.userCode)
                .font(.system(.largeTitle, design: .monospaced).weight(.bold))
                .foregroundStyle(Neutral.text(scheme).color)
                .textSelection(.enabled)
                // Letter by letter: VoiceOver would try to read the code as a word.
                .accessibilityLabel(code.userCode.map(String.init).joined(separator: " "))
            Text("Waiting for your yes…", bundle: .module)
                .font(.subheadline)
                .foregroundStyle(Neutral.quiet(scheme).color)
        }
        .frame(maxWidth: .infinity)
    }

    @ViewBuilder private func ended(_ why: String) -> some View {
        ScreenHeader(title: String(localized: "Sign in with another device", bundle: .module), back: { model.stop() })
        WarningBox(text: why)
        WideButton(title: String(localized: "Ask for a new code", bundle: .module), isMain: true) { model.ask() }
    }
}

/// A code to scan, drawn from its text: dark on white with white around it, in light and dark alike, so that a
/// camera reads it.
struct CodePicture: View {
    var link: String

    var body: some View {
        if let picture = Self.picture(of: link) {
            Image(decorative: picture, scale: 1)
                .interpolation(.none)
                .resizable()
                .scaledToFit()
                .padding(12)
                .background(Color.white, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
        }
    }

    /// The code as its squares, each twelve pixels wide with hard edges: however it is then drawn, a camera reads it.
    static func picture(of text: String) -> CGImage? {
        let filter = CIFilter.qrCodeGenerator()
        filter.message = Data(text.utf8)
        filter.correctionLevel = "M" // not shown: a setting of the code
        guard let squares = filter.outputImage?.samplingNearest()
            .transformed(by: CGAffineTransform(scaleX: 12, y: 12)) else { return nil }
        return CIContext().createCGImage(squares, from: squares.extent)
    }
}
