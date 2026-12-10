import AVKit
import SwiftUI

/// Full-screen voice call. Top: network, the Bot and its voice, and the timer. Middle: the voice's portrait
/// (the Bot's own avatar as a badge) inside a ring that shows who is talking. Then captions, and the controls
/// within thumb reach: mute, a large hang-up in the middle, the audio output. Landscape puts the portrait on
/// the left and captions and controls on the right.
struct CallView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @Environment(\.verticalSizeClass) private var verticalSizeClass
    let call: CallSession
    /// Called once the call is over, with the thread that now holds its transcript.
    var onClose: (String?) -> Void
    /// The voice-call settings (a key problem in local mode); the call screen closes first.
    var onOpenSettings: (() -> Void)? = nil
    @AppStorage("call.captionsExpanded") private var captionsExpanded = false
    @State private var catalog = CallVoiceCatalog.shared
    @State private var choosingVoice = false
    @State private var closed = false
    /// The floating window while the app is in the background.
    @State private var pip = CallPiP()

    private var voice: CallVoice? { catalog.voice(call.voice) }
    private var landscape: Bool { verticalSizeClass == .compact }

    var body: some View {
        ZStack {
            CallBackdrop(accent: call.bot.accent, live: call.phase == .live)
            if landscape {
                HStack(spacing: 0) {
                    VStack(spacing: 0) {
                        header
                        Spacer(minLength: 4)
                        orb(size: 128)
                        status
                        Spacer(minLength: 4)
                    }
                    .frame(maxWidth: .infinity)
                    VStack(spacing: 0) {
                        banners
                        Spacer(minLength: 8)
                        lowerPanel
                        controls
                    }
                    .frame(maxWidth: .infinity)
                }
            } else {
                VStack(spacing: 0) {
                    header
                    banners
                    Spacer(minLength: 8)
                    // Expanded captions take room from the portrait, not from the header.
                    orb(size: captionsExpanded && call.ending == nil && !call.captions.isEmpty ? 150 : 196)
                    status
                    Spacer(minLength: 8)
                    lowerPanel
                        .layoutPriority(1)
                    controls
                }
            }
        }
        .dynamicTypeSize(...DynamicTypeSize.accessibility2)
        .statusBarHidden(false)
        .task { await call.start() }
        .task {
            guard let server = model.server else { return }
            await catalog.load(server)
        }
        .task(id: call.ending) {
            // A normal end shows "Call ended · m:ss" for a moment, then closes; errors wait for the user.
            guard let ending = call.ending, ending.code == nil else { return }
            try? await Task.sleep(for: .seconds(1.6))
            close()
        }
        .sheet(isPresented: $choosingVoice) {
            CallVoiceSheet(call: call, voices: catalog.list?.voices ?? [])
                .presentationDetents([.medium, .large])
        }
        .task { pip.attach(call) }
        .onChange(of: call.phase) { pip.update() }
        .onChange(of: voice.flatMap { model.server?.callAvatarURL($0) }, initial: true) { _, url in pip.setAvatar(url) }
        .onDisappear {
            pip.detach()
            if call.ending == nil { call.hangUp() }
        }
    }

    // MARK: Top

    private var header: some View {
        HStack(alignment: .top, spacing: 8) {
            NetworkBars(quality: call.network, live: call.phase == .live)
                .frame(width: 44, height: 44)
            Spacer(minLength: 0)
            VStack(spacing: 2) {
                Text(verbatim: call.bot.name)
                    .font(.title3.weight(.semibold))
                    .foregroundStyle(Palette.text)
                    .lineLimit(1)
                if let voice {
                    Text(verbatim: voice.name + (voice.style.isEmpty ? "" : " · " + voice.style))
                        .font(.footnote)
                        .foregroundStyle(Palette.secondary)
                        .lineLimit(1)
                }
                timer
            }
            .accessibilityElement(children: .combine)
            Spacer(minLength: 0)
            HStack(spacing: 2) {
                if call.ending == nil {
                    RoutePicker(tint: UIColor(Palette.text))
                        .frame(width: 40, height: 44)
                        .accessibilityLabel(Text("call.route.choose"))
                        .accessibilityIdentifier("callRoutePicker")
                    Button {
                        Haptics.tap()
                        choosingVoice = true
                    } label: {
                        Image(systemName: "person.wave.2")
                            .font(.body.weight(.semibold))
                            .frame(width: 40, height: 44)
                            .foregroundStyle(Palette.text)
                    }
                    .disabled(call.phase != .live)
                    .accessibilityLabel(Text("call.voice.change"))
                    .accessibilityIdentifier("callVoiceButton")
                }
            }
            .frame(minWidth: 44, alignment: .trailing)
        }
        .padding(.horizontal, 12)
        .padding(.top, 6)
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
            Text(Self.clock(seconds)).monospacedDigit()
            .font(.subheadline)
            .foregroundStyle(Palette.secondary)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(Text("call.duration"))
            .accessibilityValue(Text(verbatim: Self.spokenDuration(seconds)))
            .accessibilityIdentifier("callTimer")
        }
    }

    static func clock(_ seconds: TimeInterval) -> String {
        let total = max(0, Int(seconds))
        return String(format: "%02d:%02d", total / 60, total % 60)
    }

    static func spokenDuration(_ seconds: TimeInterval) -> String {
        let formatter = DateComponentsFormatter()
        formatter.unitsStyle = .full
        formatter.allowedUnits = seconds >= 60 ? [.minute, .second] : [.second]
        var calendar = Calendar.current
        calendar.locale = Preferences.shared.language.locale
        formatter.calendar = calendar
        return formatter.string(from: max(0, seconds.rounded())) ?? clock(seconds)
    }

    @ViewBuilder
    private var banners: some View {
        VStack(spacing: 8) {
            if call.ending == nil {
                if call.phase == .reconnecting || call.upstreamReconnecting {
                    CallBanner(text: L("call.reconnecting"), symbol: "arrow.triangle.2.circlepath", tone: .warning)
                } else if call.poorNetwork {
                    CallBanner(text: L("call.poorNetwork"), symbol: "wifi.exclamationmark", tone: .warning)
                }
                if call.audioInterrupted {
                    CallBanner(text: L("call.audioInterrupted"), symbol: "pause.circle", tone: .alert)
                }
                switch call.notice {
                case .lowBalance(let minutes)?:
                    CallBanner(text: L("call.lowBalance %lld", minutes), symbol: "bolt.circle", tone: .alert)
                case .timeLimit(let seconds)?:
                    CallBanner(text: L("call.timeLimit %lld", max(1, seconds / 60)), symbol: "clock", tone: .alert)
                case nil:
                    EmptyView()
                }
                if call.showHeadphoneTip {
                    CallBanner(text: L("call.headphoneTip"), symbol: "headphones", tone: .info)
                }
            }
        }
        .padding(.top, 8)
        .padding(.horizontal, 20)
        .animation(.snappy, value: call.poorNetwork)
        .animation(.snappy, value: call.phase)
        .animation(.snappy, value: call.audioInterrupted)
        .animation(.snappy, value: call.notice)
        .animation(.snappy, value: call.showHeadphoneTip)
    }

    // MARK: Middle

    private func orb(size: CGFloat) -> some View {
        CallOrb(call: call, voice: voice, avatarURL: voice.flatMap { model.server?.callAvatarURL($0) }, size: size)
            // The floating window grows out of the portrait. Its layer shows the window's own dark tile,
            // so it stays small enough to hide under the opaque portrait at its smallest (0.92×).
            .background { CallPiPSource(pip: pip).frame(width: size * 0.45, height: size * 0.6) }
            .onTapGesture { call.interrupt() }
            .accessibilityElement()
            .accessibilityLabel(Text(verbatim: [call.bot.name, voice?.name].compactMap { $0 }.joined(separator: "，")))
            .accessibilityValue(Text(verbatim: call.statusText))
            .accessibilityHint(call.phase == .live && call.state == .botSpeaking ? Text("call.tapToInterrupt") : Text(verbatim: ""))
            .accessibilityAddTraits(call.phase == .live ? .isButton : [])
            .accessibilityAction(named: Text("call.tapToInterrupt")) { call.interrupt() }
            .accessibilityIdentifier("callCharacter")
    }

    private var status: some View {
        VStack(spacing: 4) {
            Text(verbatim: call.statusText)
                .font(.headline)
                .foregroundStyle(Palette.secondary)
                .contentTransition(.opacity)
                .animation(.snappy, value: call.statusText)
                .accessibilityIdentifier("callStatus")
        }
        .multilineTextAlignment(.center)
        .padding(.top, landscape ? 10 : 22)
        .padding(.horizontal, 20)
        .accessibilityHidden(true)
    }

    @ViewBuilder
    private var lowerPanel: some View {
        if let ending = call.ending {
            endPanel(ending)
        } else {
            VStack(spacing: 10) {
                if let task = call.task {
                    CallTaskChip(task: task, answered: call.taskAnswered, cancel: call.cancelTask, confirm: call.confirmTask)
                        .id(task.id)
                        .transition(.move(edge: .bottom).combined(with: .opacity))
                }
                CallCaptions(call: call, expanded: $captionsExpanded, compactHeight: landscape)
            }
            .padding(.horizontal, 16)
            .animation(.snappy, value: call.task)
        }
    }

    @ViewBuilder
    private func endPanel(_ ending: CallSession.Ending) -> some View {
        VStack(spacing: 12) {
            if ending.code == "INSUFFICIENT_CREDITS" {
                OutOfCreditsCard(canContinue: false) {}
            } else if let code = ending.code, ending.reason != "hangup" {
                VStack(alignment: .leading, spacing: 10) {
                    Label {
                        Text(verbatim: ending.message ?? Self.reason(code))
                    } icon: {
                        Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(.orange)
                    }
                    .font(.subheadline)
                    .foregroundStyle(Palette.text)
                    if CallKeyCode.isKeyProblem(code) {
                        Text("call.key.problemHint").font(.footnote).foregroundStyle(Palette.secondary)
                        Button("call.key.openSettings") { openSettings() }
                            .buttonStyle(PillButtonStyle(filled: true))
                            .accessibilityIdentifier("callOpenKeySettings")
                    } else if code == "MIC_DENIED" {
                        Button("call.mic.openSettings") {
                            if let url = URL(string: UIApplication.openSettingsURLString) { UIApplication.shared.open(url) }
                        }
                        .buttonStyle(PillButtonStyle(filled: true))
                    }
                }
                .padding(14)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(Palette.surface, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
            } else {
                VStack(spacing: 4) {
                    Text(L("call.endedAfter %@", Self.clock(ending.seconds)))
                        .font(.headline)
                        .foregroundStyle(Palette.text)
                }
                .accessibilityElement(children: .combine)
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
        HStack(alignment: .top, spacing: 0) {
            if call.ending == nil {
                CallControl(
                    symbol: call.muted ? "mic.slash.fill" : "mic.fill",
                    label: Text(call.muted ? "call.unmute" : "call.mute"),
                    on: call.muted
                ) {
                    call.muted.toggle()
                }
                .disabled(call.phase == .connecting)
                .accessibilityLabel(Text("call.mute"))
                .accessibilityValue(Text(call.muted ? "call.a11y.on" : "call.a11y.off"))
                .accessibilityAddTraits(call.muted ? .isSelected : [])
                .accessibilityIdentifier("callMute")
                .frame(maxWidth: .infinity)

                Button { call.hangUp() } label: {
                    VStack(spacing: 8) {
                        Image(systemName: "phone.down.fill")
                            .font(.title)
                            .frame(width: 78, height: 78)
                            .background(Color.red, in: Circle())
                            .foregroundStyle(.white)
                            .shadow(color: .red.opacity(0.35), radius: 12, y: 4)
                        Text("call.hangUp").font(.caption).foregroundStyle(Palette.secondary).lineLimit(1)
                    }
                }
                .buttonStyle(PressDown())
                .accessibilityLabel(Text("call.hangUp"))
                .accessibilityIdentifier("callHangUp")
                .frame(maxWidth: .infinity)

                outputControl
                    .frame(maxWidth: .infinity)
            } else {
                Spacer()
                Button("common.close") { close() }
                    .buttonStyle(PillButtonStyle(filled: true))
                    .accessibilityIdentifier("callClose")
                Spacer()
            }
        }
        .padding(.horizontal, 20)
        .padding(.top, landscape ? 12 : 22)
        .padding(.bottom, landscape ? 8 : 18)
    }

    /// Speaker ⇄ earpiece; with a headset or Bluetooth connected, the system route picker instead.
    private var outputControl: some View {
        let chosen = CallRoute(kind: call.speakerOn ? .speaker : .receiver, title: L(call.speakerOn ? "call.speaker" : "call.earpiece"))
        // An iPad has no earpiece: it only gets the system picker.
        let external = call.route?.isExternal == true || CallRoute.hasExternalOutput() || UIDevice.current.userInterfaceIdiom != .phone
        // On the phone itself, show the choice at once (the route follows within a moment).
        let route = external ? (call.route ?? chosen) : chosen
        return CallControl(symbol: route.symbol, label: Text(verbatim: route.title), on: route.kind == .speaker) {
            guard !external else { return }
            call.speakerOn.toggle()
        }
        .overlay(alignment: .top) {
            if external {
                // The system menu (iPhone / Speaker / AirPods…), invisible over our own button.
                RoutePicker(tint: .clear)
                    .frame(width: 70, height: 70)
            }
        }
        .disabled(call.phase == .connecting)
        .accessibilityLabel(Text("call.route.output"))
        .accessibilityValue(Text(verbatim: route.title))
        .accessibilityHint(Text(external ? "call.route.chooseHint" : "call.route.toggleHint"))
        .accessibilityIdentifier("callSpeaker")
    }

    private func close() {
        guard !closed else { return }
        closed = true
        onClose(call.ending?.threadId ?? call.threadId)
        dismiss()
    }

    private func openSettings() {
        close()
        onOpenSettings?()
    }
}

// MARK: - Pieces

/// A soft wash of the Bot's colour that brightens once the call connects.
private struct CallBackdrop: View {
    let accent: Color
    let live: Bool
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        ZStack {
            (scheme == .dark ? Color.black : Palette.background)
            RadialGradient(colors: [accent.opacity(scheme == .dark ? (live ? 0.34 : 0.22) : (live ? 0.22 : 0.14)), .clear],
                           center: .center, startRadius: 10, endRadius: 420)
            LinearGradient(colors: [.clear, accent.opacity(scheme == .dark ? 0.10 : 0.06)], startPoint: .top, endPoint: .bottom)
        }
        .ignoresSafeArea()
        .animation(.easeInOut(duration: 0.6), value: live)
    }
}

/// The portrait and its ring: pulses while dialing, breathes while listening, swells with the user's voice,
/// turns while thinking and ripples while the Bot speaks.
private struct CallOrb: View {
    let call: CallSession
    let voice: CallVoice?
    let avatarURL: URL?
    let size: CGFloat
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.colorScheme) private var scheme
    @State private var portrait = false
    @State private var connectedAt: Date?
    @State private var interruptedAt: Date?

    var body: some View {
        let accent = call.bot.accent
        let level = Double(call.level)
        ZStack {
            TimelineView(.animation(minimumInterval: 1 / 30, paused: reduceMotion || call.phase == .ended)) { timeline in
                let time = timeline.date.timeIntervalSinceReferenceDate
                Canvas { context, canvas in
                    draw(context: context, canvas: canvas, time: time, level: level, accent: accent, now: timeline.date)
                }
            }
            .frame(width: size * 1.9, height: size * 1.9)
            .allowsHitTesting(false)

            VoiceAvatarView(voice: voice, url: avatarURL, size: size, loaded: $portrait) {
                ZStack {
                    Circle().fill(accent.opacity(0.18))
                    CharacterView(look: call.bot.look, size: size * 0.72, motion: call.motion, seed: call.bot.id)
                }
            }
            // Opaque, so neither a see-through portrait nor the tinted fallback shows the layer beneath.
            .background(Palette.background, in: Circle())
            .overlay(Circle().stroke(Palette.background.opacity(0.6), lineWidth: 2))
            .saturation(call.phase == .live ? 1 : 0.55)
            .scaleEffect(avatarScale(level: level))
            .overlay(alignment: .bottomTrailing) {
                // The voice is who you hear; the badge says which Bot it is.
                if portrait {
                    CharacterView(look: call.bot.look, size: size * 0.2, motion: call.motion, seed: call.bot.id)
                        .frame(width: size * 0.3, height: size * 0.3)
                        .background(Palette.background, in: Circle())
                        .overlay(Circle().stroke(accent.opacity(0.6), lineWidth: 2))
                        .offset(x: -size * 0.02, y: -size * 0.02)
                        .transition(.scale.combined(with: .opacity))
                        .accessibilityHidden(true)
                }
            }
            .overlay(alignment: .top) {
                if interruptedAt != nil {
                    Label("call.interrupted", systemImage: "hand.raised.fill")
                        .font(.caption.weight(.semibold))
                        .padding(.horizontal, 10)
                        .padding(.vertical, 5)
                        .background(.thinMaterial, in: Capsule())
                        .foregroundStyle(Palette.text)
                        .offset(y: -size * 0.28)
                        .transition(.scale(scale: 0.6).combined(with: .opacity))
                        .accessibilityIdentifier("callInterrupted")
                }
            }
            .animation(.spring(response: 0.45, dampingFraction: 0.62), value: call.phase == .live)
            .animation(.spring(response: 0.25, dampingFraction: 0.5), value: interruptedAt)
            .animation(reduceMotion ? nil : .easeOut(duration: 0.12), value: level)
        }
        .frame(width: size * 1.9, height: size * 1.9)
        .contentShape(Circle())
        .onChange(of: call.phase) { old, new in
            if new == .live && old == .connecting { connectedAt = Date() }
        }
        .onChange(of: call.interruptCount) {
            interruptedAt = Date()
            Task {
                try? await Task.sleep(for: .seconds(1.25))
                interruptedAt = nil
            }
        }
    }

    private func avatarScale(level: Double) -> CGFloat {
        if call.phase != .live { return call.phase == .ended ? 0.96 : 0.92 }
        if let interruptedAt, Date().timeIntervalSince(interruptedAt) < 0.25 { return 0.9 }
        if reduceMotion { return 1 }
        switch call.state {
        case .botSpeaking: return 1 + level * 0.05
        case .userSpeaking: return 1 + level * 0.02
        default: return 1
        }
    }

    private func draw(context: GraphicsContext, canvas: CGSize, time: TimeInterval, level: Double, accent: Color, now: Date) {
        let center = CGPoint(x: canvas.width / 2, y: canvas.height / 2)
        let radius = size / 2
        func circle(_ r: CGFloat) -> Path {
            Path(ellipseIn: CGRect(x: center.x - r, y: center.y - r, width: r * 2, height: r * 2))
        }
        let strong = scheme == .dark ? 1.0 : 0.85

        // The burst when the call connects.
        if let connectedAt {
            let t = now.timeIntervalSince(connectedAt)
            if t < 0.8 {
                let progress = t / 0.8
                context.stroke(circle(radius * (1 + 0.7 * progress)), with: .color(accent.opacity((1 - progress) * 0.8)), lineWidth: 4)
            }
        }

        switch call.phase {
        case .connecting, .reconnecting:
            // Dialing: rings leaving the portrait, one every 0.6 s.
            for index in 0..<3 {
                let progress = ((time / 1.8) + Double(index) / 3).truncatingRemainder(dividingBy: 1)
                context.stroke(circle(radius * (1.02 + 0.55 * progress)), with: .color(accent.opacity((1 - progress) * 0.55 * strong)), lineWidth: 2)
            }
        case .ended:
            context.stroke(circle(radius * 1.04), with: .color(accent.opacity(0.2)), lineWidth: 2)
        case .live:
            if call.audioInterrupted || call.muted && call.state != .botSpeaking && call.state != .thinking {
                context.stroke(circle(radius * 1.06), with: .color(Color.secondary.opacity(0.35)), style: StrokeStyle(lineWidth: 2, dash: [4, 6]))
                return
            }
            switch call.state {
            case .listening:
                // Breathing, nudged by what the microphone hears.
                let breath = (sin(time * 2.2) + 1) / 2
                let r = radius * (1.07 + 0.03 * breath + 0.12 * level)
                context.fill(circle(r), with: .color(accent.opacity(0.10 + 0.06 * breath)))
                context.stroke(circle(r), with: .color(accent.opacity(0.45 * strong)), lineWidth: 2)
            case .userSpeaking:
                // Swells with the user's voice.
                let r = radius * (1.08 + 0.32 * level)
                context.fill(circle(r), with: .color(accent.opacity(0.16 + 0.18 * level)))
                context.stroke(circle(r), with: .color(accent.opacity(0.85 * strong)), lineWidth: 3 + 3 * level)
            case .thinking:
                // Two arcs turning around the portrait.
                let r = radius * 1.12
                let start = Angle.radians(time * 3.2)
                for (offset, alpha) in [(0.0, 0.9), (Double.pi, 0.35)] {
                    var arc = Path()
                    arc.addArc(center: center, radius: r, startAngle: start + .radians(offset), endAngle: start + .radians(offset + 1.6), clockwise: false)
                    context.stroke(arc, with: .color(accent.opacity(alpha * strong)), style: StrokeStyle(lineWidth: 4, lineCap: .round))
                }
                context.fill(circle(radius * 1.04), with: .color(accent.opacity(0.08)))
            case .botSpeaking:
                // Ripples that grow with the Bot's voice.
                context.fill(circle(radius * (1.06 + 0.16 * level)), with: .color(accent.opacity(0.18 + 0.22 * level)))
                for index in 0..<3 {
                    let progress = ((time / 1.2) + Double(index) / 3).truncatingRemainder(dividingBy: 1)
                    let r = radius * (1.06 + (0.3 + 0.5 * level) * progress)
                    context.stroke(circle(r), with: .color(accent.opacity((1 - progress) * (0.35 + 0.6 * level) * strong)), lineWidth: 2.5)
                }
            }
        }
    }
}

/// Live captions: the last two lines, or every line so far (scrolling) when expanded.
private struct CallCaptions: View {
    let call: CallSession
    @Binding var expanded: Bool
    var compactHeight: Bool
    @State private var contentHeight: CGFloat = 0

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Button {
                Haptics.tap()
                withAnimation(.snappy) { expanded.toggle() }
            } label: {
                HStack(spacing: 6) {
                    Image(systemName: "captions.bubble")
                    Text("call.captions")
                    Spacer()
                    Text(expanded ? "call.captions.collapse" : "call.captions.expand")
                    Image(systemName: "chevron.up")
                        .rotationEffect(.degrees(expanded ? 180 : 0))
                }
                .font(.footnote.weight(.semibold))
                .foregroundStyle(Palette.secondary)
                .padding(.horizontal, 14)
                .padding(.top, 10)
                .padding(.bottom, 6)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(Text(expanded ? "call.captions.collapse" : "call.captions.expand"))
            .accessibilityIdentifier("callCaptionsToggle")

            if call.captions.isEmpty {
                Text(call.phase == .live ? "call.captions.empty" : "call.captions.waiting")
                    .font(.callout)
                    .foregroundStyle(Palette.secondary.opacity(0.8))
                    .padding(.horizontal, 14)
                    .padding(.bottom, 12)
            } else if expanded {
                // Only as tall as what was said; scrolls once it outgrows the panel.
                ScrollViewReader { proxy in
                    ScrollView {
                        lines(call.captions, limit: nil)
                            .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { contentHeight = $0 }
                    }
                    // Shrinks (and scrolls) when the screen is short rather than pushing the header off.
                    .frame(minHeight: min(captionsHeight, 64), maxHeight: captionsHeight)
                    .onAppear { scrollToEnd(proxy, animated: false) }
                    .onChange(of: call.captions) { scrollToEnd(proxy, animated: true) }
                }
            } else {
                // A steady floor, so the orb above doesn't hop as lines wrap.
                lines(Array(call.captions.suffix(2)), limit: 2)
                    .frame(minHeight: compactHeight ? nil : 120, alignment: .topLeading)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 20, style: .continuous))
        .accessibilityIdentifier("callCaptions")
    }

    private var captionsHeight: CGFloat { min(max(contentHeight, 1), compactHeight ? 140 : 260) }

    private func lines(_ captions: [CallSession.Caption], limit: Int?) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            ForEach(captions) { line in
                VStack(alignment: .leading, spacing: 2) {
                    (line.speaker == .user ? Text("call.caption.you") : Text(verbatim: call.bot.name))
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(line.speaker == .user ? Palette.secondary : call.bot.accent)
                    Text(verbatim: line.text)
                        .font(line.speaker == .user ? .callout : .body)
                        .foregroundStyle(line.speaker == .user ? Palette.secondary : Palette.text)
                        .opacity(line.final ? 1 : 0.75)
                        .lineLimit(limit)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .id(line.id)
                .accessibilityElement(children: .combine)
            }
        }
        .padding(.horizontal, 14)
        .padding(.bottom, 12)
        .animation(.snappy, value: captions.map(\.id))
    }

    private func scrollToEnd(_ proxy: ScrollViewProxy, animated: Bool) {
        guard let last = call.captions.last else { return }
        if animated {
            withAnimation(.easeOut(duration: 0.2)) { proxy.scrollTo(last.id, anchor: .bottom) }
        } else {
            proxy.scrollTo(last.id, anchor: .bottom)
        }
    }
}

/// A round control with its label under it.
private struct CallControl: View {
    let symbol: String
    let label: Text
    let on: Bool
    let action: () -> Void

    var body: some View {
        Button {
            action()
        } label: {
            VStack(spacing: 8) {
                Image(systemName: symbol)
                    .font(.title2)
                    .frame(width: 64, height: 64)
                    .background(on ? Palette.text : Palette.text.opacity(0.1), in: Circle())
                    .foregroundStyle(on ? Palette.background : Palette.text)
                    .contentTransition(.symbolEffect(.replace))
                label.font(.caption).foregroundStyle(Palette.secondary).lineLimit(1).minimumScaleFactor(0.8)
            }
        }
        .buttonStyle(PressDown())
    }
}

/// The Bot task the call started: what it is doing, its approval request, or how it ended.
struct CallTaskChip: View {
    let task: CallTask
    /// A button was tapped and the server has not answered yet.
    var answered = false
    let cancel: () -> Void
    let confirm: (Bool) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .top, spacing: 10) {
                icon.frame(width: 20, height: 20)
                VStack(alignment: .leading, spacing: 2) {
                    Text(verbatim: task.title)
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(Palette.text)
                        .lineLimit(1)
                    if let detail {
                        Text(verbatim: detail)
                            .font(.footnote)
                            .foregroundStyle(Palette.secondary)
                            .lineLimit(2)
                            .contentTransition(.opacity)
                    }
                }
                Spacer(minLength: 0)
                if task.status == .running {
                    Button("call.task.cancel", action: cancel)
                        .font(.footnote.weight(.medium))
                        .foregroundStyle(Palette.secondary)
                        .accessibilityIdentifier("callTaskCancel")
                }
            }
            if task.status == .confirm {
                HStack(spacing: 10) {
                    Spacer(minLength: 0)
                    Button("call.task.refuse") { confirm(false) }
                        .buttonStyle(PillButtonStyle())
                        .accessibilityIdentifier("callTaskRefuse")
                    Button("call.task.approve") { confirm(true) }
                        .buttonStyle(PillButtonStyle(filled: true))
                        .accessibilityIdentifier("callTaskApprove")
                }
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Palette.surface, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
        .disabled(answered)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("callTask")
    }

    @ViewBuilder
    private var icon: some View {
        switch task.status {
        case .running:
            ProgressView().controlSize(.small).tint(Palette.secondary)
        case .confirm:
            Image(systemName: "hand.raised.fill").foregroundStyle(.orange)
        case .done:
            Image(systemName: "checkmark.circle.fill").foregroundStyle(.green)
        case .failed:
            Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(.orange)
        case .cancelled:
            Image(systemName: "stop.circle").foregroundStyle(Palette.secondary)
        }
    }

    /// The second line.
    private var detail: String? {
        switch task.status {
        case .running:
            return task.step.isEmpty ? L("call.task.working") : task.step
        case .confirm:
            return L("call.task.needsApproval %@", task.summary)
        case .done:
            return task.summary.isEmpty ? L("call.task.done") : task.summary
        case .failed:
            return task.summary.isEmpty ? L("call.task.failed") : L("call.task.failed") + " · " + task.summary
        case .cancelled:
            return L("call.task.cancelled")
        }
    }
}

private struct CallBanner: View {
    enum Tone { case info, warning, alert }

    let text: String
    let symbol: String
    let tone: Tone

    var body: some View {
        Label { Text(verbatim: text) } icon: { Image(systemName: symbol) }
            .font(.footnote.weight(.medium))
            .foregroundStyle(tone == .info ? Palette.text : Color.black)
            .padding(.horizontal, 14)
            .padding(.vertical, 7)
            .background(background, in: Capsule())
            .transition(.move(edge: .top).combined(with: .opacity))
            .accessibilityAddTraits(.updatesFrequently)
    }

    private var background: Color {
        switch tone {
        case .info: Palette.text.opacity(0.1)
        case .warning: Color.yellow.opacity(0.92)
        case .alert: Color.orange.opacity(0.92)
        }
    }
}

/// Three bars from the ping round trip.
private struct NetworkBars: View {
    let quality: CallNetwork
    let live: Bool

    var body: some View {
        HStack(alignment: .bottom, spacing: 2.5) {
            ForEach(1...3, id: \.self) { bar in
                RoundedRectangle(cornerRadius: 1.5)
                    .fill(bar <= quality.bars ? color : Palette.secondary.opacity(0.3))
                    .frame(width: 4, height: CGFloat(4 + bar * 4))
            }
        }
        .opacity(live ? 1 : 0.4)
        .animation(.snappy, value: quality)
        .accessibilityElement()
        .accessibilityLabel(Text("call.network"))
        .accessibilityValue(Text(quality == .good ? "call.network.good" : quality == .fair ? "call.network.fair" : "call.network.poor"))
        .accessibilityIdentifier("callNetwork")
    }

    private var color: Color {
        switch quality {
        case .good: .green
        case .fair: .yellow
        case .poor: .orange
        }
    }
}

/// The system's audio route menu (iPhone, Speaker, AirPods, the car…).
struct RoutePicker: UIViewRepresentable {
    var tint: UIColor

    func makeUIView(context: Context) -> AVRoutePickerView {
        let picker = AVRoutePickerView()
        picker.prioritizesVideoDevices = false
        picker.backgroundColor = .clear
        return picker
    }

    func updateUIView(_ picker: AVRoutePickerView, context: Context) {
        picker.tintColor = tint
        picker.activeTintColor = tint == .clear ? .clear : .systemGreen
    }
}

/// Change the voice mid-call: portraits, names, styles. The new voice is also saved for this Bot.
private struct CallVoiceSheet: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    let call: CallSession
    let voices: [CallVoice]

    var body: some View {
        NavigationStack {
            List(voices) { voice in
                Button {
                    Haptics.tap()
                    call.changeVoice(voice.id)
                    dismiss()
                } label: {
                    HStack(spacing: 12) {
                        VoiceAvatarView(voice: voice, url: model.server?.callAvatarURL(voice), size: 48) {
                            Circle().fill(Palette.surface).overlay(Image(systemName: "person.wave.2").foregroundStyle(Palette.secondary))
                        }
                        VStack(alignment: .leading, spacing: 2) {
                            Text(verbatim: voice.name).foregroundStyle(Palette.text)
                            Text(verbatim: CallVoicePicker.detail(voice)).font(.footnote).foregroundStyle(Palette.secondary)
                        }
                        Spacer()
                        if voice.id == call.voice {
                            Image(systemName: "checkmark").font(.body.weight(.semibold)).foregroundStyle(.green)
                        }
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(voice.id == call.voice ? .isSelected : [])
            }
            .navigationTitle("call.voice")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("common.done") { dismiss() } } }
        }
    }
}
