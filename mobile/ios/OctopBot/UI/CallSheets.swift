import AVFoundation
import AVKit
import SwiftUI

/// The sheets around a call: microphone explainer and "denied", not enough credits, no 千问 key.

/// Shown once, before the system asks for the microphone.
struct CallMicExplainer: View {
    @Environment(\.dismiss) private var dismiss
    let botName: String
    var onContinue: () -> Void

    var body: some View {
        CallSheetLayout(symbol: "mic.fill", tint: .green, title: Text("call.mic.title"), message: Text(L("call.mic.body %@", botName))) {
            Button {
                dismiss()
                onContinue()
            } label: {
                Text("call.mic.continue").frame(maxWidth: .infinity)
            }
            .buttonStyle(PillButtonStyle(filled: true))
            .accessibilityIdentifier("callMicContinue")
            Button("common.cancel") { dismiss() }
                .foregroundStyle(Palette.secondary)
        }
    }
}

/// The microphone was refused earlier; only Settings can turn it back on.
struct CallMicDenied: View {
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        CallSheetLayout(symbol: "mic.slash.fill", tint: .orange, title: Text("call.mic.deniedTitle"), message: Text("call.mic.deniedBody")) {
            Button {
                dismiss()
                if let url = URL(string: UIApplication.openSettingsURLString) { UIApplication.shared.open(url) }
            } label: {
                Text("call.mic.openSettings").frame(maxWidth: .infinity)
            }
            .buttonStyle(PillButtonStyle(filled: true))
            .accessibilityIdentifier("callMicOpenSettings")
            Button("common.cancel") { dismiss() }
                .foregroundStyle(Palette.secondary)
        }
    }
}

/// `lynxce` mode with less than a minute's credits: top up first.
struct CallTopUpSheet: View {
    @Environment(\.dismiss) private var dismiss
    let needed: Double
    @State private var showCredits = false

    var body: some View {
        CallSheetLayout(symbol: "bolt.circle.fill", tint: .orange, title: Text("call.topUp.title"),
                        message: Text(L("call.topUp.body %@", LynxceBackend.formatCredits(needed)))) {
            if CreditPurchases.inApp {
                Button {
                    showCredits = true
                } label: {
                    Text("credits.recharge").frame(maxWidth: .infinity)
                }
                .buttonStyle(PillButtonStyle(filled: true))
                .accessibilityIdentifier("callTopUp")
            }
            Button("common.close") { dismiss() }
                .foregroundStyle(Palette.secondary)
        }
        .sheet(isPresented: $showCredits) { CreditsSheet() }
    }
}

/// Local mode without a 千问 key: say so, open the voice-call settings, link to the Bailian console.
struct CallKeyRequiredSheet: View {
    @Environment(\.dismiss) private var dismiss
    @Environment(\.openURL) private var openURL
    var helpURL: URL?
    var onOpenSettings: () -> Void

    var body: some View {
        CallSheetLayout(symbol: "key.fill", tint: .orange, title: Text("call.key.requiredTitle"), message: Text("call.key.requiredBody")) {
            Button {
                dismiss()
                onOpenSettings()
            } label: {
                Text("call.key.openSettings").frame(maxWidth: .infinity)
            }
            .buttonStyle(PillButtonStyle(filled: true))
            .accessibilityIdentifier("callKeyOpenSettings")
            if let helpURL {
                Button {
                    openURL(helpURL)
                } label: {
                    Label("call.key.help", systemImage: "arrow.up.right.square")
                }
                .accessibilityHint(Text("call.key.helpHint"))
            }
        }
    }
}

private struct CallSheetLayout<Actions: View>: View {
    let symbol: String
    let tint: Color
    let title: Text
    let message: Text
    @ViewBuilder var actions: () -> Actions

    var body: some View {
        VStack(spacing: 14) {
            Image(systemName: symbol)
                .font(.system(size: 30, weight: .semibold))
                .foregroundStyle(tint)
                .frame(width: 68, height: 68)
                .background(tint.opacity(0.14), in: Circle())
                .accessibilityHidden(true)
            title
                .font(.title3.weight(.semibold))
                .foregroundStyle(Palette.text)
                .multilineTextAlignment(.center)
                .accessibilityAddTraits(.isHeader)
            message
                .font(.subheadline)
                .foregroundStyle(Palette.secondary)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
            VStack(spacing: 12) { actions() }
                .padding(.top, 6)
        }
        .padding(.horizontal, 24)
        .padding(.top, 28)
        .padding(.bottom, 16)
        .frame(maxWidth: 460)
        .presentationDetents([.height(380), .large])
        .presentationDragIndicator(.visible)
    }
}

/// Settings → 语音通话: voice, greeting, default output, and (local servers) the user's own 千问 key.
struct VoiceCallSettingsView: View {
    let server: ServerBackend
    @Environment(\.openURL) private var openURL
    @State private var preferences: CallPreferences?
    @State private var error: String?
    @State private var key = ""
    @State private var busy = false
    @State private var test: CallKeyTest?
    @State private var confirmRemove = false
    @State private var speakerDefault = CallOutputDefault.speaker
    @AppStorage(CallTile.settingKey) private var floatingWindow = true
    @State private var catalog = CallVoiceCatalog.shared

    var body: some View {
        List {
            Section {
                NavigationLink {
                    CallVoicePicker(server: server)
                } label: {
                    HStack(spacing: 12) {
                        let voice = catalog.voice(preferences?.voice ?? catalog.list?.defaultVoice)
                        VoiceAvatarView(voice: voice, url: voice.flatMap(server.callAvatarURL), size: 40) {
                            Circle().fill(Palette.surface).overlay(Image(systemName: "person.wave.2").foregroundStyle(Palette.secondary))
                        }
                        LabeledContent {
                            Text(verbatim: voice?.name ?? "")
                        } label: {
                            Text("call.voice")
                        }
                    }
                }
                .accessibilityIdentifier("callSettingsVoice")
                if let preferences {
                    Toggle(isOn: Binding(get: { preferences.greeting }, set: setGreeting)) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text("call.greeting")
                            Text("call.greeting.detail").font(.footnote).foregroundStyle(Palette.secondary)
                        }
                    }
                    .tint(.green)
                    .disabled(busy)
                    .accessibilityIdentifier("callGreeting")
                }
                Picker(selection: $speakerDefault) {
                    Label("call.speaker", systemImage: "speaker.wave.2.fill").tag(true)
                    Label("call.earpiece", systemImage: "iphone").tag(false)
                } label: {
                    Text("call.output.default")
                }
                .onChange(of: speakerDefault) { _, value in CallOutputDefault.speaker = value }
                .accessibilityIdentifier("callOutputDefault")
                if AVPictureInPictureController.isPictureInPictureSupported() {
                    Toggle(isOn: $floatingWindow) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text("call.pip.setting")
                            Text("call.pip.setting.detail").font(.footnote).foregroundStyle(Palette.secondary)
                        }
                    }
                    .tint(.green)
                    .accessibilityIdentifier("callFloatingWindow")
                }
            } footer: {
                Text("call.output.footer")
            }

            if let preferences {
                if preferences.ownKey.allowed {
                    keySection(preferences)
                }
                Section {
                    LabeledContent {
                        Text(modeText(preferences.mode))
                    } label: {
                        Text("call.mode")
                    }
                    .accessibilityIdentifier("callMode")
                } footer: {
                    Text(modeFooter(preferences.mode))
                }
            } else if error == nil {
                Section { ProgressView().frame(maxWidth: .infinity) }
            }
            if let error {
                Section { Text(verbatim: error).foregroundStyle(.red) }
            }
        }
        .navigationTitle("call.settings")
        .navigationBarTitleDisplayMode(.inline)
        .task {
            await catalog.load(server)
            await load()
        }
        .confirmationDialog(Text("call.key.removeConfirm"), isPresented: $confirmRemove, titleVisibility: .visible) {
            Button("call.key.remove", role: .destructive) { removeKey() }
        }
    }

    @ViewBuilder
    private func keySection(_ preferences: CallPreferences) -> some View {
        Section {
            if preferences.ownKey.configured {
                LabeledContent {
                    Text(verbatim: preferences.ownKey.keyHint ?? "••••").monospaced()
                } label: {
                    Label("call.key.saved", systemImage: "checkmark.seal.fill").foregroundStyle(.green)
                }
                .accessibilityIdentifier("callKeyHint")
                Button {
                    runTest(nil)
                } label: {
                    HStack {
                        Label("call.key.test", systemImage: "antenna.radiowaves.left.and.right")
                        if busy { Spacer(); ProgressView() }
                    }
                }
                .disabled(busy)
                .accessibilityIdentifier("callKeyTest")
                Button("call.key.remove", role: .destructive) { confirmRemove = true }
                    .disabled(busy)
                    .accessibilityIdentifier("callKeyRemove")
            }
            // No password content type: the Keychain must not offer to save the key, nor fill in a password.
            SecureField(preferences.ownKey.configured ? "call.key.replacePlaceholder" : "call.key.placeholder", text: $key)
                .autocorrectionDisabled()
                .textInputAutocapitalization(.never)
                .accessibilityIdentifier("callKeyField")
            if !key.isEmpty {
                Button {
                    saveKey()
                } label: {
                    HStack {
                        Text("call.key.save")
                        if busy { Spacer(); ProgressView() }
                    }
                }
                .disabled(busy || key.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                .accessibilityIdentifier("callKeySave")
            }
            if let test {
                testResult(test)
            }
        } header: {
            Text("call.key.section")
        } footer: {
            VStack(alignment: .leading, spacing: 6) {
                Text("call.key.footer")
                if let url = preferences.keyHelpURL {
                    Button {
                        openURL(url)
                    } label: {
                        Label("call.key.help", systemImage: "arrow.up.right.square").font(.footnote)
                    }
                    .accessibilityHint(Text("call.key.helpHint"))
                }
            }
        }
    }

    private func testResult(_ test: CallKeyTest) -> some View {
        Label {
            VStack(alignment: .leading, spacing: 2) {
                Text(test.ok ? "call.key.testOK" : Self.keyProblemTitle(test.code))
                    .foregroundStyle(Palette.text)
                if !test.ok, let message = test.message {
                    Text(verbatim: message).font(.footnote).foregroundStyle(Palette.secondary)
                }
            }
        } icon: {
            Image(systemName: test.ok ? "checkmark.circle.fill" : "xmark.octagon.fill")
                .foregroundStyle(test.ok ? Color.green : Color.red)
        }
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("callKeyTestResult")
    }

    /// The test failed: name whose problem it is (the key's, not the app's).
    static func keyProblemTitle(_ code: String?) -> LocalizedStringKey {
        switch code {
        case CallKeyCode.invalid: "call.key.invalid"
        case CallKeyCode.noBalance: "call.key.noBalance"
        case CallKeyCode.required: "call.key.requiredTitle"
        default: "call.key.testFailed"
        }
    }

    private func modeText(_ mode: String) -> LocalizedStringKey {
        switch mode {
        case "lynxce": "call.mode.lynxce"
        case "own_key": "call.mode.ownKey"
        default: "call.mode.none"
        }
    }

    private func modeFooter(_ mode: String) -> LocalizedStringKey {
        switch mode {
        case "lynxce": "call.mode.lynxceFooter"
        case "own_key": "call.mode.ownKeyFooter"
        default: "call.mode.noneFooter"
        }
    }

    private func load() async {
        do {
            preferences = try await server.callPreferences()
            error = nil
        } catch {
            self.error = error.localizedDescription
        }
    }

    private func setGreeting(_ value: Bool) {
        guard let previous = preferences else { return }
        Haptics.tap()
        preferences?.greeting = value
        perform {
            do {
                preferences = try await server.setCallGreeting(value)
            } catch {
                preferences = previous
                throw error
            }
        }
    }

    private func saveKey() {
        let value = key.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !value.isEmpty else { return }
        perform {
            preferences = try await server.saveCallKey(value)
            // The key now lives on the server only.
            key = ""
            test = nil
            Haptics.success()
        }
    }

    private func removeKey() {
        perform {
            preferences = try await server.removeCallKey()
            test = nil
        }
    }

    private func runTest(_ value: String?) {
        test = nil
        perform {
            let result = try await server.testCallKey(value)
            test = result
            result.ok ? Haptics.success() : Haptics.error()
        }
    }

    private func perform(_ work: @escaping () async throws -> Void) {
        busy = true
        Task {
            defer { busy = false }
            do {
                try await work()
                error = nil
            } catch {
                self.error = error.localizedDescription
            }
        }
    }
}
