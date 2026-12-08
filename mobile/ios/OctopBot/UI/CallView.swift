import SwiftUI

/// Full-screen voice call: timer and network on top, the Bot large in the middle with a ring that follows
/// the voice, live captions, then mute / speaker / captions / hang up.
struct CallView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    let call: CallSession
    /// Called once the call is over, with the thread that now holds its transcript.
    var onClose: (String?) -> Void
    @AppStorage("call.captions") private var showCaptions = true
    @State private var voices: [CallVoice] = []
    @State private var closed = false

    var body: some View {
        ZStack {
            Color.black.ignoresSafeArea()
            RadialGradient(colors: [call.bot.accent.opacity(0.32), .clear], center: .center, startRadius: 10, endRadius: 360)
                .ignoresSafeArea()
            VStack(spacing: 0) {
                header
                banners
                Spacer(minLength: 12)
                character
                Text(call.statusText)
                    .font(.headline)
                    .foregroundStyle(Color.white.opacity(0.65))
                    .padding(.top, 18)
                    .contentTransition(.opacity)
                    .animation(.snappy, value: call.statusText)
                    .accessibilityIdentifier("callStatus")
                if call.phase == .connecting, let rate = call.creditsPerMinute {
                    Text(L("call.rate %@", LynxceBackend.formatCredits(rate)))
                        .font(.footnote)
                        .foregroundStyle(Color.white.opacity(0.45))
                        .padding(.top, 4)
                }
                Spacer(minLength: 12)
                if let ending = call.ending {
                    endPanel(ending)
                } else if showCaptions {
                    captions
                }
                controls
            }
        }
        .environment(\.colorScheme, .dark)
        .preferredColorScheme(.dark)
        .statusBarHidden(false)
        .task { await call.start() }
        .task {
            guard let server = model.server else { return }
            voices = (try? await server.callVoices().voices) ?? []
        }
        .task(id: call.ending) {
            // A normal end shows "Call ended · m:ss" for a moment, then closes; errors wait for the user.
            guard let ending = call.ending, ending.code == nil else { return }
            try? await Task.sleep(for: .seconds(1.2))
            close()
        }
        .onDisappear {
            if call.ending == nil { call.hangUp() }
        }
    }

    // MARK: Top

    private var header: some View {
        ZStack {
            VStack(spacing: 2) {
                Text(call.bot.name)
                    .font(.system(.title3, design: .rounded).weight(.semibold))
                    .foregroundStyle(.white)
                    .lineLimit(1)
                timer
            }
            HStack {
                Spacer()
                if call.ending == nil {
                    Menu {
                        if voices.isEmpty {
                            Text("call.voice.loading")
                        } else {
                            Section("call.voice") {
                                ForEach(voices) { voice in
                                    Button {
                                        Haptics.tap()
                                        call.changeVoice(voice.id)
                                    } label: {
                                        if voice.id == call.voice {
                                            Label(voice.name + " · " + voice.style, systemImage: "checkmark")
                                        } else {
                                            Text(verbatim: voice.name + " · " + voice.style)
                                        }
                                    }
                                }
                            }
                        }
                    } label: {
                        Image(systemName: "ellipsis")
                            .font(.title3.weight(.semibold))
                            .frame(width: 44, height: 44)
                            .background(Color.white.opacity(0.1), in: Circle())
                            .foregroundStyle(.white)
                    }
                    .disabled(call.phase != .live)
                    .accessibilityLabel(Text("call.more"))
                }
            }
        }
        .padding(.horizontal, 20)
        .padding(.top, 8)
    }

    private var timer: some View {
        TimelineView(.periodic(from: .now, by: 1)) { context in
            let seconds: TimeInterval = if let ending = call.ending {
                ending.seconds
            } else if let started = call.startedAt {
                context.date.timeIntervalSince(started)
            } else {
                0
            }
            Text(Self.clock(seconds))
                .font(.subheadline.monospacedDigit())
                .foregroundStyle(Color.white.opacity(0.6))
                .accessibilityIdentifier("callTimer")
        }
    }

    static func clock(_ seconds: TimeInterval) -> String {
        let total = max(0, Int(seconds))
        return String(format: "%02d:%02d", total / 60, total % 60)
    }

    @ViewBuilder
    private var banners: some View {
        VStack(spacing: 8) {
            if call.ending == nil {
                if call.phase == .reconnecting || call.upstreamReconnecting {
                    banner(Text("call.reconnecting"), symbol: "arrow.triangle.2.circlepath", color: .yellow)
                } else if call.poorNetwork {
                    banner(Text("call.poorNetwork"), symbol: "wifi.exclamationmark", color: .yellow)
                }
                if call.audioInterrupted {
                    banner(Text("call.audioInterrupted"), symbol: "mic.slash", color: .orange)
                }
                switch call.notice {
                case .lowBalance(let minutes)?:
                    banner(Text(verbatim: L("call.lowBalance %lld", minutes)), symbol: "bolt.circle", color: .orange)
                case .timeLimit(let seconds)?:
                    banner(Text(verbatim: L("call.timeLimit %lld", max(1, seconds / 60))), symbol: "clock", color: .orange)
                case nil:
                    EmptyView()
                }
                if call.showHeadphoneTip {
                    banner(Text("call.headphoneTip"), symbol: "headphones", color: .white)
                }
            }
        }
        .padding(.top, 10)
        .padding(.horizontal, 20)
        .animation(.snappy, value: call.poorNetwork)
        .animation(.snappy, value: call.phase)
        .animation(.snappy, value: call.showHeadphoneTip)
    }

    private func banner(_ text: Text, symbol: String, color: Color) -> some View {
        Label { text } icon: { Image(systemName: symbol) }
            .font(.footnote.weight(.medium))
            .foregroundStyle(color == .white ? Color.white : Color.black)
            .padding(.horizontal, 14)
            .padding(.vertical, 7)
            .background(color == .white ? Color.white.opacity(0.14) : color.opacity(0.9), in: Capsule())
            .transition(.move(edge: .top).combined(with: .opacity))
    }

    // MARK: Middle

    private var character: some View {
        ZStack {
            CallRing(call: call)
            CharacterView(look: call.bot.look, size: 180, motion: call.motion, seed: call.bot.id)
        }
        .frame(height: 300)
        .contentShape(Circle())
        .onTapGesture { call.interrupt() }
        .accessibilityElement()
        .accessibilityLabel(Text(call.bot.name))
        .accessibilityHint(Text("call.tapToInterrupt"))
        .accessibilityAddTraits(.isButton)
        .accessibilityIdentifier("callCharacter")
    }

    private var captions: some View {
        ScrollViewReader { proxy in
            ScrollView {
                VStack(alignment: .leading, spacing: 8) {
                    ForEach(call.captions.suffix(4)) { line in
                        HStack(alignment: .firstTextBaseline, spacing: 6) {
                            (line.speaker == .user ? Text("call.caption.you") : Text(verbatim: call.bot.name))
                                .font(.footnote.weight(.semibold))
                                .foregroundStyle(line.speaker == .user ? Color.white.opacity(0.5) : call.bot.accent)
                            Text(verbatim: line.text)
                                .font(.subheadline)
                                .foregroundStyle(line.speaker == .user ? Color.white.opacity(0.7) : .white)
                                .opacity(line.final ? 1 : 0.85)
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .id(line.id)
                    }
                }
                .padding(14)
            }
            .frame(maxHeight: 150)
            .background(Color(white: 0.08), in: RoundedRectangle(cornerRadius: 18, style: .continuous))
            .padding(.horizontal, 20)
            .opacity(call.captions.isEmpty ? 0 : 1)
            .onChange(of: call.captions) {
                if let last = call.captions.last { proxy.scrollTo(last.id, anchor: .bottom) }
            }
        }
        .accessibilityIdentifier("callCaptions")
    }

    @ViewBuilder
    private func endPanel(_ ending: CallSession.Ending) -> some View {
        VStack(spacing: 12) {
            if ending.code == "INSUFFICIENT_CREDITS" {
                OutOfCreditsCard(canContinue: false) {}
            } else if let code = ending.code {
                Label {
                    Text(verbatim: ending.message ?? Self.reason(code))
                } icon: {
                    Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(.orange)
                }
                .font(.subheadline)
                .foregroundStyle(.white)
                .padding(14)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(Color(white: 0.08), in: RoundedRectangle(cornerRadius: 18, style: .continuous))
            } else {
                Text(L("call.endedAfter %@", Self.clock(ending.seconds)))
                    .font(.headline)
                    .foregroundStyle(Color.white.opacity(0.8))
            }
        }
        .padding(.horizontal, 20)
        .transition(.opacity)
    }

    /// The localized reason for a call error or an `unavailable_code`.
    static func reason(_ code: String) -> String {
        let key = "call.code.\(code)"
        let text = L(key)
        return text == key ? L("call.code.VOICE_CALL_UNAVAILABLE") : text
    }

    // MARK: Bottom

    private var controls: some View {
        HStack(alignment: .top) {
            if call.ending == nil {
                control(call.muted ? "mic.slash.fill" : "mic.fill", label: call.muted ? "call.unmute" : "call.mute", on: call.muted) {
                    Haptics.tap()
                    call.muted.toggle()
                }
                .accessibilityIdentifier("callMute")
                Spacer()
                control(call.speakerOn ? "speaker.wave.2.fill" : "iphone", label: call.speakerOn ? "call.speaker" : "call.earpiece", on: call.speakerOn) {
                    Haptics.tap()
                    call.speakerOn.toggle()
                }
                .accessibilityIdentifier("callSpeaker")
                Spacer()
                control("captions.bubble.fill", label: "call.captions", on: showCaptions) {
                    Haptics.tap()
                    withAnimation(.snappy) { showCaptions.toggle() }
                }
                .accessibilityIdentifier("callCaptionsToggle")
                Spacer()
                Button { call.hangUp() } label: {
                    VStack(spacing: 8) {
                        Image(systemName: "phone.down.fill")
                            .font(.title2)
                            .frame(width: 66, height: 66)
                            .background(Color.red, in: Circle())
                            .foregroundStyle(.white)
                        Text("call.hangUp").font(.caption).foregroundStyle(Color.white.opacity(0.7))
                    }
                }
                .buttonStyle(PressDown())
                .accessibilityIdentifier("callHangUp")
            } else {
                Spacer()
                Button("common.close") { close() }
                    .buttonStyle(PillButtonStyle(filled: true))
                    .accessibilityIdentifier("callClose")
                Spacer()
            }
        }
        .padding(.horizontal, 28)
        .padding(.top, 24)
        .padding(.bottom, 20)
    }

    private func control(_ symbol: String, label: LocalizedStringKey, on: Bool, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            VStack(spacing: 8) {
                Image(systemName: symbol)
                    .font(.title2)
                    .frame(width: 66, height: 66)
                    .background(on ? Color.white : Color.white.opacity(0.14), in: Circle())
                    .foregroundStyle(on ? Color.black : Color.white)
                    .contentTransition(.symbolEffect(.replace))
                Text(label).font(.caption).foregroundStyle(Color.white.opacity(0.7)).lineLimit(1)
            }
        }
        .buttonStyle(PressDown())
        .disabled(call.phase == .connecting)
    }

    private func close() {
        guard !closed else { return }
        closed = true
        onClose(call.ending?.threadId ?? call.threadId)
        dismiss()
    }
}

/// The ring around the character, following the voice. Its own view, so level changes redraw only it.
private struct CallRing: View {
    let call: CallSession
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        let level = CGFloat(call.level)
        ZStack {
            Circle()
                .stroke(call.bot.accent.opacity(0.55), lineWidth: 3)
                .frame(width: 236, height: 236)
                .scaleEffect(reduceMotion ? 1 : 1 + level * 0.28)
                .opacity(call.phase == .live ? 0.35 + Double(level) * 0.65 : 0.2)
            Circle()
                .fill(call.bot.accent.opacity(0.14 + Double(level) * 0.2))
                .frame(width: 216, height: 216)
                .scaleEffect(reduceMotion ? 1 : 1 + level * 0.14)
        }
        .animation(reduceMotion ? nil : .easeOut(duration: 0.1), value: call.level)
    }
}
