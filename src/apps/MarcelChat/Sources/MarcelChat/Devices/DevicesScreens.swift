import MarcelCore
import PixelKit
import SwiftUI

/// A camera that reads a code, where a device has one: the iPhone app gives its own. Nil on a Mac, where the code is
/// typed.
public struct CodeScanner {
    /// The camera's picture; it calls back with the text of each code it reads.
    public var view: @MainActor (@escaping @MainActor (String) -> Void) -> AnyView

    public init(view: @escaping @MainActor (@escaping @MainActor (String) -> Void) -> AnyView) {
        self.view = view
    }
}

extension EnvironmentValues {
    /// The camera that reads a new device's code, when this device has one.
    @Entry public var codeScanner: CodeScanner?
}

/// The member's signed-in devices (docs/contract.md, "Devices"): which they are, this one marked, signing another one
/// out, and the way to let a new one in.
public struct DevicesContent: View {
    var model: DevicesModel
    var back: (() -> Void)?
    var letIn: () -> Void

    @State private var leaving: SignedInDevice?
    @Environment(\.colorScheme) private var scheme

    public init(model: DevicesModel, back: (() -> Void)? = nil, letIn: @escaping () -> Void) {
        self.model = model
        self.back = back
        self.letIn = letIn
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 24) {
            ScreenHeader(title: String(localized: "Devices", bundle: .module),
                         subtitle: String(localized: "Where you are signed in.", bundle: .module), back: back)
            if let problem = model.problem { WarningBox(text: problem) }
            if let devices = model.devices, !devices.isEmpty {
                RowCard(items: devices) { device in
                    DeviceRow(device: device, signOut: device.thisOne ? nil : { leaving = device })
                }
            }
            WideButton(title: String(localized: "Let a new device in", bundle: .module), isMain: true, action: letIn)
        }
        // The device goes to the button with the question (`presenting`): the button never has to read `leaving`,
        // which the dialog empties as it closes, on some systems before the button's own action runs.
        .confirmationDialog(
            leaving.map { String(localized: "Sign \($0.name) out?", bundle: .module) } ?? "",
            isPresented: Binding(get: { leaving != nil }, set: { if !$0 { leaving = nil } }), titleVisibility: .visible,
            presenting: leaving
        ) { device in
            Button(String(localized: "Sign out", bundle: .module), role: .destructive) {
                Task { await model.signOut(device) }
            }
        } message: { _ in
            Text("It can no longer talk with Marcel until it is let in again.", bundle: .module)
        }
    }
}

/// One device: its kind as a sign, its name, when it was last seen, what it lends, and "Sign out" for another device
/// than this one.
struct DeviceRow: View {
    var device: SignedInDevice
    var signOut: (() -> Void)?
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        HStack(spacing: 12) {
            Image(systemName: device.kind == "mac" ? "laptopcomputer" : "iphone") // not shown: the kind as the server names it
                .font(.title3)
                .foregroundStyle(Neutral.quiet(scheme).color)
                .frame(width: 28)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(device.name).foregroundStyle(Neutral.text(scheme).color)
                // Two lines at most: when it was seen and whether it is on, and what it lends.
                Text([Self.seen(device), Self.lends(device) ?? ""].filter { !$0.isEmpty }.joined(separator: "\n"))
                    .font(.subheadline).foregroundStyle(Neutral.quiet(scheme).color)
            }
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityElement(children: .combine)
            Spacer(minLength: 8)
            if let signOut {
                Button(String(localized: "Sign out", bundle: .module), action: signOut)
                    .buttonStyle(.plain)
                    .foregroundStyle(Neutral.text(scheme).color)
                    .padding(.vertical, 8)
                    .accessibilityLabel(String(localized: "Sign \(device.name) out", bundle: .module))
            }
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 10)
        .frame(minHeight: PixelMetrics.minTapTarget + 8)
    }

    /// "This device", or when it last asked the server something: the day, and the time when that was today. Then
    /// whether Marcel can ask it something now: "on now", or "off now" for a device that lends something.
    static func seen(_ device: SignedInDevice, now: Date = Date(), calendar: Calendar = .current) -> String {
        [when(device, now: now, calendar: calendar), reach(device)].compactMap { $0 }.joined(separator: " · ")
    }

    private static func when(_ device: SignedInDevice, now: Date, calendar: Calendar) -> String? {
        if device.thisOne { return String(localized: "This device", bundle: .module) }
        guard let seen = device.seenAt else { return nil }
        let when = calendar.isDate(seen, inSameDayAs: now)
            ? seen.formatted(date: .omitted, time: .shortened)
            : seen.formatted(date: .abbreviated, time: .omitted)
        return String(localized: "Last seen \(when)", bundle: .module)
    }

    /// A device that lends nothing and is off says nothing: there is nothing Marcel would ask it.
    private static func reach(_ device: SignedInDevice) -> String? {
        if device.on { return String(localized: "on now", bundle: .module) }
        return device.lends == nil ? nil : String(localized: "off now", bundle: .module)
    }

    /// What the device lends Marcel, in words. Nothing for one that lends nothing.
    static func lends(_ device: SignedInDevice) -> String? {
        switch device.lends {
        case .folders: String(localized: "Lends folders, read only", bundle: .module)
        case .place: String(localized: "Says where it is", bundle: .module)
        case nil: nil
        }
    }
}

/// Letting a new device in: its code is scanned or typed, the member reads which device asks, and says yes or no.
public struct LetInContent: View {
    @Bindable var model: DevicesModel
    var back: () -> Void

    @State private var scanning = false
    @Environment(\.codeScanner) private var scanner
    @Environment(\.colorScheme) private var scheme

    public init(model: DevicesModel, back: @escaping () -> Void) {
        self.model = model
        self.back = back
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 24) {
            switch model.letIn {
            case .code, .looking: code
            case .asks(let code, let device): asks(code, device, busy: false)
            case .answering(let code, let device): asks(code, device, busy: true)
            case .answered(let name, let letIn): answered(name, letIn)
            }
        }
        .sheet(isPresented: $scanning) {
            if let scanner {
                scanner.view { read in
                    scanning = false
                    Task { await model.look(up: read) }
                }
                .ignoresSafeArea()
            }
        }
    }

    private var title: String { String(localized: "Let a new device in", bundle: .module) }

    @ViewBuilder private var code: some View {
        ScreenHeader(title: title,
                     subtitle: String(localized: "The new device shows a code. Scan it, or type it here.",
                                      bundle: .module), back: back)
        if scanner != nil {
            WideButton(title: String(localized: "Scan the code", bundle: .module), isMain: true) { scanning = true }
        }
        EntryField(label: String(localized: "The code on the new device", bundle: .module), text: $model.typed,
                   example: "WDJB-MJHT") // not shown: an example of a code
        if let problem = model.codeProblem { WarningBox(text: problem) }
        WideButton(title: String(localized: "Continue", bundle: .module), isMain: scanner == nil,
                   isEnabled: !model.typed.trimmingCharacters(in: .whitespaces).isEmpty,
                   isBusy: model.letIn == .looking) { Task { await model.look(up: model.typed) } }
    }

    @ViewBuilder private func asks(_ code: UserCode, _ device: WaitingDevice, busy: Bool) -> some View {
        ScreenHeader(title: String(localized: "Is this you?", bundle: .module), back: { model.startOver() })
        VStack(alignment: .leading, spacing: 8) {
            Text("\(device.name) wants to sign in as you, with this code:", bundle: .module)
                .foregroundStyle(Neutral.text(scheme).color)
            Text(code.text)
                .font(.system(.title, design: .monospaced).weight(.bold))
                .foregroundStyle(Neutral.text(scheme).color)
                .accessibilityLabel(code.text.map(String.init).joined(separator: " "))
        }
        .fixedSize(horizontal: false, vertical: true)
        WarningBox(bold: String(localized: "Only say yes to a device in front of you.", bundle: .module),
                   text: String(localized: """
                       A device chooses its own name. Check that the code here is the code on its screen.
                       """, bundle: .module))
        VStack(spacing: 12) {
            WideButton(title: String(localized: "Yes, let it in", bundle: .module), isMain: true, isBusy: busy) {
                Task { await model.answer(letIn: true) }
            }
            WideButton(title: String(localized: "No", bundle: .module), isMain: false, isEnabled: !busy) {
                Task { await model.answer(letIn: false) }
            }
        }
    }

    @ViewBuilder private func answered(_ name: String, _ letIn: Bool) -> some View {
        ScreenHeader(title: title, back: {
            model.startOver()
            back()
        })
        Text(letIn ? String(localized: "\(name) is let in.", bundle: .module)
                   : String(localized: "\(name) was not let in.", bundle: .module))
            .foregroundStyle(Neutral.text(scheme).color)
            .fixedSize(horizontal: false, vertical: true)
        WideButton(title: String(localized: "Done", bundle: .module), isMain: true) {
            model.startOver()
            back()
        }
    }
}
