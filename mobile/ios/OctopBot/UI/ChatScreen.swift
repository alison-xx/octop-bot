import AVFoundation
import PhotosUI
import SafariServices
import SwiftUI

/// One Bot's chat, pushed from the directory.
struct ChatScreen: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @Environment(\.horizontalSizeClass) private var sizeClass
    @Environment(\.openDrawer) private var openDrawer
    let chat: ChatSession
    @State private var showHistory = false
    @State private var showVoice = false
    @State private var editing = false
    /// Octop Bot cloud only: the Bot's cloud computer floating over the chat.
    @State private var cloudFloat: CloudFloat?
    /// Server Bots only: whether this Bot can take a voice call (nil until known, or on servers without calls).
    @State private var callSettings: CallSettings?
    @State private var call: CallSession?
    @State private var callUnavailable: String?
    @State private var callSheet: CallSheet?
    @State private var callSettingsOpen = false
    /// The key sheet asked for the settings: open them once it has gone (two sheets can't swap in one step).
    @State private var settingsAfterSheet = false
    @Environment(\.scenePhase) private var scenePhase

    var body: some View {
        VStack(spacing: 0) {
            topBar
            if model.showsLowBalanceBanner {
                LowBalanceBanner().transition(.move(edge: .top).combined(with: .opacity))
            }
            ConversationView(chat: chat)
                .overlay {
                    if let cloudFloat { CloudFloatOverlay(float: cloudFloat, bot: chat.bot) }
                }
            if let pause = chat.pause, !chat.isStreaming {
                HitlCard(chat: chat, pause: pause)
                    .id(pause.id)
            }
            Composer(
                chat: chat, onVoice: { showVoice = true },
                onCall: callAction,
                callEnabled: callSettings?.available == true && chat.bot.canSend,
                callHint: callSettings?.needsOwnKey == true ? L("call.key.requiredTitle") : nil
            )
        }
        .animation(.snappy, value: chat.pause)
        .animation(.snappy, value: model.showsLowBalanceBanner)
        .background(Palette.background.ignoresSafeArea())
        .toolbar(.hidden, for: .navigationBar)
        .tint(chat.bot.accent)
        .sheet(isPresented: $showHistory) { HistorySheet(chat: chat) }
        .sheet(isPresented: $editing) { BotEditor(bot: chat.bot) }
        .fullScreenCover(isPresented: $showVoice) { VoiceModeView(chat: chat) }
        // Credits changed during the call: the next tap decides from fresh settings.
        .fullScreenCover(item: $call, onDismiss: refreshCallSettings) { call in
            CallView(call: call, onClose: { thread in
                // A DEBUG call to another test server's Bot leaves no thread here.
                guard let thread, model.server?.callAgent(chat.bot.id) == chat.bot.id else { return }
                Task { await chat.openThread(thread) }
            }, onOpenSettings: {
                Task {
                    // After the call screen has gone.
                    try? await Task.sleep(for: .milliseconds(450))
                    callSettingsOpen = true
                }
            })
        }
        .sheet(item: $callSheet, onDismiss: {
            if settingsAfterSheet {
                settingsAfterSheet = false
                callSettingsOpen = true
            }
        }) { sheet in
            switch sheet {
            case .explainMicrophone:
                CallMicExplainer(botName: chat.bot.name) {
                    Task {
                        // The system prompt follows the explainer; then dial if allowed.
                        if await AVAudioApplication.requestRecordPermission() { startCall() } else { callSheet = .microphoneDenied }
                    }
                }
            case .microphoneDenied:
                CallMicDenied()
            case .topUp(let needed):
                CallTopUpSheet(needed: needed)
            case .keyRequired(let help):
                CallKeyRequiredSheet(helpURL: help) { settingsAfterSheet = true }
            }
        }
        .sheet(isPresented: $callSettingsOpen, onDismiss: refreshCallSettings) {
            if let server = model.server {
                NavigationStack {
                    VoiceCallSettingsView(server: server)
                        .toolbar { ToolbarItem(placement: .confirmationAction) { Button("common.done") { callSettingsOpen = false } } }
                }
            }
        }
        .alert(Text("call.unavailable"), isPresented: Binding(get: { callUnavailable != nil }, set: { if !$0 { callUnavailable = nil } })) {
            Button("common.done") { callUnavailable = nil }
        } message: {
            Text(verbatim: callUnavailable ?? "")
        }
        .task(id: chat.bot.id) {
            guard !chat.bot.isLocal, let server = model.server else { return }
            callSettings = try? await server.callSettings(agent: chat.bot.id)
        }
        .onAppear {
            model.lastBotId = chat.bot.id
            model.showing(chat.bot)
        }
        .onDisappear { model.hiding(chat.bot) }
        // A phone-local Bot deleted from its editor closes its chat too.
        .onChange(of: LocalBots.shared.custom.map(\.id)) { _, ids in
            if chat.bot.isLocal && !ids.contains(chat.bot.id) { dismiss() }
        }
        .task(id: scenePhase == .active) {
            if scenePhase == .active { await chat.showConversation() }
        }
        .task(id: scenePhase == .active && !chat.isStreaming ? chat.conversationId : nil) {
            guard scenePhase == .active, !chat.isStreaming, let id = chat.conversationId else { return }
            await chat.observe(id)
        }
        // Polls only while this chat is open and the app is in front (the screen is never streamed in the background).
        .task(id: scenePhase == .active) {
            guard scenePhase == .active, !chat.bot.isLocal, let server = model.server, server.isCloud else { return }
            let float = cloudFloat ?? CloudFloat(server: server, botId: chat.bot.id)
            cloudFloat = float
            await float.run()
        }
        .fullScreenCover(isPresented: Binding(
            get: { cloudFloat?.expanded ?? false },
            set: { cloudFloat?.expanded = $0 }
        )) {
            if let cloudFloat { CloudScreenCover(float: cloudFloat, bot: chat.bot) }
        }
        // A light tap when a reply starts, a success buzz when it lands.
        .onChange(of: chat.isStreaming) { _, streaming in
            streaming ? Haptics.tap() : Haptics.success()
        }
    }

    private static let barIcon = Font.system(size: 18, weight: .regular)

    /// Like bot.lynxce.cn on a phone: the drawer (or back) on the left, the Bot as a pill in the middle that opens
    /// its profile, history and a new chat on the right.
    private var topBar: some View {
        ZStack {
            HStack(spacing: 2) {
                if let openDrawer {
                    DrawerButton(action: openDrawer)
                } else if sizeClass != .regular {
                    // Side by side with the directory (iPad, an unfolded iPhone Duo) there is nothing to go back to.
                    Button { dismiss() } label: {
                        Image(systemName: "chevron.left").font(.system(size: 19, weight: .semibold)).frame(width: 44, height: 44)
                    }
                    .accessibilityLabel(Text("common.back"))
                }
                Spacer(minLength: 0)
                if let cloudFloat, cloudFloat.available {
                    CloudFloatToggle(float: cloudFloat)
                }
                Button { showHistory = true } label: {
                    Image(systemName: "clock.arrow.circlepath").font(Self.barIcon).frame(width: 40, height: 44)
                }
                .accessibilityLabel(Text("chat.history"))
                Button {
                    Haptics.tap()
                    withAnimation(.snappy) { chat.newChat() }
                } label: {
                    Image(systemName: "square.and.pencil").font(Self.barIcon).frame(width: 40, height: 44)
                }
                .accessibilityLabel(Text("chat.new"))
                .disabled(chat.messages.isEmpty && !chat.isStreaming)
            }
            botPill
        }
        .foregroundStyle(Palette.text)
        .padding(.horizontal, 6)
        .padding(.bottom, 2)
        .background(Palette.background)
        .zIndex(1)
    }

    /// Only Bots whose server offers calls get the call button (local Bots and older servers keep voice mode).
    private var callAction: (() -> Void)? {
        guard callSettings != nil else { return nil }
        return startCall
    }

    /// Dial at once unless something must come first: the microphone, credits, a 千问 key.
    private func startCall() {
        guard let server = model.server, call == nil else { return }
        Haptics.tap()
        func decide(_ settings: CallSettings?) -> CallPreflight {
            CallPreflight.decide(
                settings: settings, microphone: AVAudioApplication.shared.recordPermission,
                injectedMicrophone: CallSession.injectedAudio != nil
            )
        }
        // With the user's own key there are no credits to run out: dial at once on the cached settings
        // (the server still checks the key). Otherwise read the balance afresh, briefly, so a user who just
        // spent their credits gets the top-up sheet instead of a dial tone and a refusal.
        if let cached = callSettings, cached.mode == "own_key", decide(cached) == .dial, chat.bot.canSend {
            call = CallSession(bot: chat.bot, server: server, thread: chat.conversationId, settings: cached)
            return
        }
        let agent = chat.bot.id
        Task {
            let fresh = await withTaskGroup(of: CallSettings?.self) { group in
                group.addTask { try? await server.callSettings(agent: agent) }
                group.addTask {
                    try? await Task.sleep(for: .milliseconds(2500))
                    return nil
                }
                let first = await group.next() ?? nil
                group.cancelAll()
                return first
            }
            let settings = fresh ?? callSettings
            if let settings { callSettings = settings }
            let preflight = decide(settings)
            switch preflight {
            case .dial:
                guard chat.bot.canSend, let settings else {
                    callUnavailable = L("call.code.AGENT_NOT_RUNNING")
                    return
                }
                call = CallSession(bot: chat.bot, server: server, thread: chat.conversationId, settings: settings)
            case .explainMicrophone:
                callSheet = .explainMicrophone
            case .microphoneDenied:
                callSheet = .microphoneDenied
            case .topUp(let needed):
                callSheet = .topUp(needed)
            case .keyRequired:
                let help = (try? await server.callPreferences())?.keyHelpURL
                callSheet = .keyRequired(help)
            case .unavailable(let code):
                callUnavailable = CallView.reason(code)
            }
        }
    }

    private func refreshCallSettings() {
        guard let server = model.server else { return }
        Task { callSettings = try? await server.callSettings(agent: chat.bot.id) }
    }

    private var botPill: some View {
        Button { if model.canEdit(chat.bot) { editing = true } } label: {
            HStack(spacing: 6) {
                CharacterView(look: chat.bot.look, size: 24, motion: chat.motion, seed: chat.bot.id)
                Text(chat.bot.name).font(.subheadline.weight(.semibold)).lineLimit(1)
                if chat.isStreaming {
                    Text(chat.motion == .thinking ? "chat.thinking" : "chat.typing")
                        .font(.caption)
                        .foregroundStyle(chat.bot.accent)
                        .lineLimit(1)
                        .transition(.opacity)
                }
                if model.canEdit(chat.bot) {
                    Image(systemName: "chevron.down").font(.caption2.weight(.bold)).foregroundStyle(Palette.secondary)
                }
            }
            .padding(.leading, 8)
            .padding(.trailing, 12)
            .frame(height: 36)
            .background(Palette.background, in: Capsule())
            .overlay(Capsule().stroke(Palette.hairline, lineWidth: 1))
            .shadow(color: .black.opacity(0.05), radius: 4, y: 1)
            .frame(maxWidth: 200)
            .animation(.snappy, value: chat.isStreaming)
        }
        .buttonStyle(.plain)
        .accessibilityIdentifier("botTitle")
    }
}

/// Messages of the open conversation, or the Bot's welcome when it is empty.
struct ConversationView: View {
    let chat: ChatSession
    @State private var atBottom = true
    @State private var viewing: ImageGallery?

    /// A call's transcript lines fold into its card when the card is in the list.
    static func shown(_ messages: [ChatMessage]) -> [ChatMessage] {
        let cards = Set(messages.compactMap(\.voiceCall?.callId))
        guard !cards.isEmpty else { return messages }
        return messages.filter { message in message.voiceCallTurn.map { !cards.contains($0) } ?? true }
    }

    var body: some View {
        Group {
            if chat.messages.isEmpty {
                if chat.isLoading {
                    ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    EmptyChat(chat: chat)
                }
            } else {
                ScrollViewReader { proxy in
                    ScrollView {
                        LazyVStack(alignment: .leading, spacing: 18) {
                            if chat.older != nil {
                                Button {
                                    guard let anchor = chat.messages.first?.id else { return }
                                    Task {
                                        await chat.loadOlder()
                                        proxy.scrollTo(anchor, anchor: .top)
                                    }
                                } label: { Label("chat.older", systemImage: "arrow.up") }
                                .disabled(chat.isStreaming || chat.loadingOlder)
                            }
                            let shown = Self.shown(chat.messages)
                            ForEach(Array(shown.enumerated()), id: \.element.id) { index, message in
                                let previous = index > 0 ? shown[index - 1].createdAt : nil
                                if TimeLabel.needsSeparator(message.createdAt, after: previous) {
                                    TimeSeparator(date: message.createdAt)
                                }
                                MessageRow(
                                    chat: chat, message: message, isLast: message.id == chat.messages.last?.id,
                                    onImage: { images, index in viewing = ImageGallery(images: images, index: index) }
                                )
                                .id(message.id)
                            }
                            ForEach(chat.queued) { queued in
                                QueuedRow(message: queued) { withAnimation(.snappy) { chat.unqueue(queued) } }
                            }
                            Color.clear.frame(height: 8).id("bottom")
                                .onAppear { atBottom = true }
                                .onDisappear { atBottom = false }
                        }
                        .padding(.horizontal, 16)
                        .padding(.top, 8)
                    }
                    .scrollDismissesKeyboard(.interactively)
                    .defaultScrollAnchor(.bottom)
                    // Reflow only moves the bottom when the user is following it. Avoid animating each token.
                    .onChange(of: chat.messages.last?.id) {
                        if atBottom { proxy.scrollTo("bottom", anchor: .bottom) }
                    }
                    .onChange(of: chat.queued.last?.id) {
                        if atBottom { proxy.scrollTo("bottom", anchor: .bottom) }
                    }
                    .onChange(of: chat.scrollToEndRequest) {
                        withAnimation(.snappy) { proxy.scrollTo("bottom", anchor: .bottom) }
                    }
                    .overlay(alignment: .bottom) {
                        if !atBottom {
                            Button {
                                Haptics.tap()
                                withAnimation(.snappy) { proxy.scrollTo("bottom", anchor: .bottom) }
                            } label: {
                                Image(systemName: "arrow.down")
                                    .font(.callout.weight(.semibold))
                                    .frame(width: 38, height: 38)
                                    .background(Palette.raised, in: Circle())
                                    .overlay(Circle().stroke(Palette.hairline, lineWidth: 0.5))
                                    .shadow(color: .black.opacity(0.2), radius: 6, y: 2)
                            }
                            .foregroundStyle(Palette.text)
                            .padding(.bottom, 8)
                            .transition(.scale.combined(with: .opacity))
                            .accessibilityLabel(Text("chat.jumpToLatest"))
                        }
                    }

                }
            }
        }
        .chatTextSize()
        .frame(maxHeight: .infinity)
        // Messages fade out under the title bar instead of being cut off by it.
        .overlay(alignment: .top) {
            LinearGradient(colors: [Palette.background, Palette.background.opacity(0)], startPoint: .top, endPoint: .bottom)
                .frame(height: 30)
                .allowsHitTesting(false)
        }
        .overlay(alignment: .top) {
            if let error = chat.error {
                ErrorBanner(text: error) { withAnimation { chat.error = nil } }
            }
        }
        .animation(.snappy, value: chat.error)
        .task(id: chat.error) {
            // A message with a link stays until closed, so the link can be tapped.
            guard let error = chat.error, !LinkedText.hasLink(error) else { return }
            try? await Task.sleep(for: .seconds(4))
            withAnimation { chat.error = nil }
        }
        .fullScreenCover(item: $viewing) { gallery in ImageViewer(gallery: gallery) }
    }
}

/// A message written while the Bot was replying; it goes out when the reply ends.
private struct QueuedRow: View {
    var message: ChatMessage
    var remove: () -> Void

    var body: some View {
        HStack {
            Spacer(minLength: 48)
            VStack(alignment: .trailing, spacing: 4) {
                if !message.text.isEmpty {
                    Text(message.text)
                        .padding(.horizontal, 16)
                        .padding(.vertical, 11)
                        .background(Palette.surface.opacity(0.6), in: RoundedRectangle(cornerRadius: 20, style: .continuous))
                        .overlay(RoundedRectangle(cornerRadius: 20, style: .continuous).strokeBorder(Palette.hairline, style: StrokeStyle(lineWidth: 1, dash: [4, 3])))
                        .foregroundStyle(Palette.secondary)
                } else if !message.images.isEmpty {
                    Label("chat.queued.photos \(message.images.count)", systemImage: "photo")
                        .font(.footnote).foregroundStyle(Palette.secondary)
                }
                Button(action: remove) {
                    HStack(spacing: 4) {
                        Image(systemName: "clock")
                        Text("chat.queued")
                        Image(systemName: "xmark.circle.fill")
                    }
                    .font(.caption2)
                    .foregroundStyle(Palette.secondary)
                }
                .buttonStyle(.plain)
                .accessibilityLabel(Text("chat.queued.cancel"))
            }
        }
        .transition(.opacity)
    }
}

/// A short error at the top of a timeline; tap to dismiss. A server message with a link (e.g. the
/// Lynxce recharge page) keeps the link tappable and gets a close button instead.
struct ErrorBanner: View {
    var text: String
    var dismiss: () -> Void

    var body: some View {
        let linked = LinkedText.hasLink(text)
        HStack(spacing: 6) {
            Image(systemName: "exclamationmark.circle.fill")
            LinkedText(text: text).lineLimit(linked ? 3 : 2)
            if linked {
                Button(action: dismiss) {
                    Image(systemName: "xmark").font(.caption.weight(.semibold)).foregroundStyle(Palette.secondary)
                }
                .buttonStyle(.plain)
                .accessibilityLabel(Text("common.close"))
            }
        }
        .font(.footnote)
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
        .background(.regularMaterial, in: Capsule())
        .overlay(Capsule().stroke(.red.opacity(0.35), lineWidth: 0.5))
        .foregroundStyle(Palette.text)
        .contentShape(Capsule())
        .onTapGesture { if !linked { dismiss() } }
        .padding(.top, 8)
        .padding(.horizontal, 16)
        .transition(.move(edge: .top).combined(with: .opacity))
    }
}

/// Text whose URLs are tappable and open in an in-app Safari sheet.
struct LinkedText: View {
    var text: String
    var body: some View {
        Text(Self.attributed(text))
            .environment(\.openURL, OpenURLAction { url in
                FileOpener.present(SFSafariViewController(url: url))
                return .handled
            })
    }

    static func links(in text: String) -> [(range: Range<String.Index>, url: URL)] {
        guard let detector = try? NSDataDetector(types: NSTextCheckingResult.CheckingType.link.rawValue) else { return [] }
        return detector.matches(in: text, range: NSRange(text.startIndex..., in: text)).compactMap { match in
            guard let url = match.url, ["http", "https"].contains(url.scheme ?? ""),
                  let range = Range(match.range, in: text) else { return nil }
            return (range, url)
        }
    }

    static func hasLink(_ text: String) -> Bool { !links(in: text).isEmpty }

    static func attributed(_ text: String) -> AttributedString {
        var out = AttributedString()
        var cursor = text.startIndex
        for link in links(in: text) {
            out += AttributedString(text[cursor..<link.range.lowerBound])
            var piece = AttributedString(text[link.range])
            piece.link = link.url
            piece.underlineStyle = .single
            out += piece
            cursor = link.range.upperBound
        }
        out += AttributedString(text[cursor...])
        return out
    }
}

struct TimeSeparator: View {
    var date: Date

    var body: some View {
        Text(TimeLabel.text(date))
            .font(.caption)
            .foregroundStyle(Palette.secondary)
            .frame(maxWidth: .infinity)
            .padding(.top, 4)
    }
}

private struct EmptyChat: View {
    let chat: ChatSession

    /// Built-in roles get their own starters; everyone else the general ones.
    static func suggestions(for bot: BotProfile) -> [String] {
        let roles = ["researcher", "engineer", "translator", "writer", "companion"]
        guard roles.contains(bot.id) else { return ["chat.suggest.plan", "chat.suggest.explain", "chat.suggest.write"] }
        return (1...3).map { "chat.suggest.\(bot.id).\($0)" }
    }

    var body: some View {
        VStack(spacing: 14) {
            Spacer()
            CharacterView(look: chat.bot.look, size: 140, motion: .idle, seed: chat.bot.id)
                .background(
                    Circle()
                        .fill(RadialGradient(colors: [chat.bot.accent.opacity(0.28), .clear], center: .center, startRadius: 0, endRadius: 120))
                        .frame(width: 240, height: 240)
                )
                .padding(.bottom, 6)
            Text("chat.greeting \(chat.bot.name)")
                .font(.system(.title2, design: .rounded).weight(.semibold))
                .foregroundStyle(Palette.text)
            if let subtitle = chat.bot.subtitle {
                Text(subtitle).font(.subheadline).foregroundStyle(Palette.secondary)
                    .multilineTextAlignment(.center).lineLimit(3).padding(.horizontal, 32)
            }
            Spacer()
            VStack(spacing: 8) {
                ForEach(Self.suggestions(for: chat.bot), id: \.self) { key in
                    let text = L(key)
                    Button {
                        Haptics.tap()
                        chat.send(text)
                    } label: {
                        HStack(spacing: 10) {
                            Image(systemName: "sparkle")
                                .font(.footnote.weight(.semibold))
                                .foregroundStyle(chat.bot.accent)
                            Text(text)
                                .font(.subheadline)
                                .foregroundStyle(Palette.text)
                                .lineLimit(2)
                                .multilineTextAlignment(.leading)
                            Spacer(minLength: 8)
                            Image(systemName: "arrow.up.right")
                                .font(.caption.weight(.semibold))
                                .foregroundStyle(Palette.secondary)
                        }
                        .padding(.horizontal, 14)
                        .padding(.vertical, 12)
                        .background(Palette.surface, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
                    }
                    .buttonStyle(PressDown())
                    .disabled(!chat.bot.canSend)
                }
            }
            .padding(.horizontal, 16)
            .padding(.bottom, 10)
            .frame(maxWidth: 560)
        }
    }
}

struct MessageRow: View {
    @Environment(AppModel.self) private var model
    @Environment(Preferences.self) private var preferences
    let chat: ChatSession
    var message: ChatMessage
    var isLast: Bool
    var onImage: ([Data], Int) -> Void = { _, _ in }
    @State private var showThinking: Bool?

    var body: some View {
        if let record = message.voiceCall {
            CallRecordCard(record: record, bot: chat.bot)
        } else {
            content
        }
    }

    @ViewBuilder
    private var content: some View {
        switch message.role {
        case .user: userBubble
        case .system:
            Text(message.text)
                .font(.caption)
                .foregroundStyle(Palette.secondary)
                .multilineTextAlignment(.center)
                .frame(maxWidth: .infinity)
        case .assistant: assistant
        }
    }

    private var thinkingOpen: Bool { showThinking ?? preferences.expandThinking }

    private var userBubble: some View {
        HStack {
            Spacer(minLength: 48)
            VStack(alignment: .trailing, spacing: 6) {
                if !message.images.isEmpty {
                    HStack(spacing: 6) {
                        ForEach(Array(message.images.enumerated()), id: \.offset) { index, data in
                            if let image = UIImage(data: data) {
                                Button { onImage(message.images, index) } label: {
                                    Image(uiImage: image).resizable().scaledToFill()
                                        .frame(width: 96, height: 96).clipShape(RoundedRectangle(cornerRadius: 14))
                                }
                                .buttonStyle(.plain)
                            }
                        }
                    }
                }
                if !message.text.isEmpty {
                    Text(message.text)
                        .lineSpacing(2)
                        .padding(.horizontal, 15)
                        .padding(.vertical, 10)
                        .background(Palette.bubble, in: UnevenRoundedRectangle(
                            topLeadingRadius: 20, bottomLeadingRadius: 20, bottomTrailingRadius: 6, topTrailingRadius: 20, style: .continuous
                        ))
                        .foregroundStyle(Palette.text)
                        .textSelection(.enabled)
                        .contextMenu {
                            Button("common.copy", systemImage: "doc.on.doc") { Clipboard.copy(message.text) }
                            if !chat.isStreaming {
                                Button("chat.edit", systemImage: "pencil") { chat.edit(message) }
                            }
                        }
                }
            }
        }
    }

    private var assistant: some View {
        // Full width without an avatar, like the web: the Bot is already in the title bar.
        HStack(alignment: .top, spacing: 0) {
            VStack(alignment: .leading, spacing: 8) {
                if !message.thinking.isEmpty {
                    Button { withAnimation(.snappy) { showThinking = !thinkingOpen } } label: {
                        HStack(spacing: 4) {
                            Image(systemName: "sparkles").font(.caption)
                            Text(message.status == .streaming && message.text.isEmpty ? "chat.thinking" : "chat.thought")
                            Image(systemName: thinkingOpen ? "chevron.up" : "chevron.down").font(.caption2.weight(.bold))
                        }
                        .font(.subheadline)
                        .foregroundStyle(Palette.secondary)
                    }
                    .buttonStyle(.plain)
                    if thinkingOpen {
                        Text(message.thinking)
                            .font(.footnote)
                            .foregroundStyle(Palette.secondary)
                            .padding(.leading, 10)
                            .overlay(alignment: .leading) { Capsule().fill(Palette.hairline).frame(width: 2) }
                            .textSelection(.enabled)
                    }
                }
                if !message.tools.isEmpty {
                    FlowChips(tools: message.tools)
                }
                if !message.text.isEmpty {
                    if message.status == .streaming {
                        // Bold and bullets render while it streams, so "**" and "- " never show raw.
                        Text(MarkdownText.streaming(message.text)).lineSpacing(3).foregroundStyle(Palette.text)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    } else {
                        MarkdownText(text: message.text).foregroundStyle(Palette.text)
                    }
                } else if message.status == .streaming && message.thinking.isEmpty && message.tools.isEmpty {
                    HStack(spacing: 8) {
                        CharacterView(look: chat.bot.look, size: 28, motion: chat.motion, seed: chat.bot.id)
                        TypingDots()
                    }
                }
                let files = message.fileCards
                if !files.isEmpty {
                    AttachmentStrip(files: files)
                }
                if message.status.isStoppedByLynxce {
                    // Not an error: top up (or wait for the daily reset), then "Continue" re-runs the turn like retry does.
                    OutOfCreditsCard(
                        reason: message.status == .dailyLimit ? .dailyLimit : .outOfCredits,
                        scenario: message.creditScenario,
                        canContinue: isLast && !chat.isStreaming && chat.unsavedReplies[message.id] == nil
                    ) { chat.retry() }
                } else if case .failed(let reason) = message.status {
                    HStack(spacing: 10) {
                        Label { LinkedText(text: reason) } icon: { Image(systemName: "exclamationmark.triangle") }
                            .font(.footnote).foregroundStyle(.red)
                        if isLast && chat.unsavedReplies[message.id] == nil {
                            Button("chat.retry") { chat.retry() }.font(.footnote.weight(.semibold))
                        }
                    }
                } else if message.status == .done && !message.text.isEmpty {
                    ReplyActions(chat: chat, message: message, isLast: isLast && chat.unsavedReplies[message.id] == nil)
                }
                if let receipt = chat.unsavedReplies[message.id] {
                    HStack {
                        Text(receipt.canRetry() ? LocalizedStringKey("chat.historySaveFailed") : LocalizedStringKey("chat.savingHistory")).font(.footnote).foregroundStyle(.secondary)
                        Button("chat.retrySave") { Task { await chat.retrySaving(message.id) } }
                            .font(.footnote.weight(.semibold))
                            .disabled(!receipt.canRetry() || chat.savingReplies.contains(message.id))
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .contextMenu {
            Button("common.copy", systemImage: "doc.on.doc") { Clipboard.copy(message.text) }
            Button("chat.readAloud", systemImage: "speaker.wave.2") {
                Speaker.shared.speak(message.text, backend: model.backend, id: message.id) { model.allowsAISharing }
            }
            ShareLink(item: message.text) { Label("common.share", systemImage: "square.and.arrow.up") }
            if isLast && chat.unsavedReplies[message.id] == nil && message.status != .streaming && !message.status.isStoppedByLynxce {
                Button("chat.retry", systemImage: "arrow.clockwise") { chat.retry() }
            }
        }
    }
}

/// Copy / read aloud / share / retry under a finished reply.
private struct ReplyActions: View {
    @Environment(AppModel.self) private var model
    let chat: ChatSession
    var message: ChatMessage
    var isLast: Bool
    @State private var copied = false
    private var speaker: Speaker { Speaker.shared }

    var body: some View {
        let speaking = speaker.speakingId == message.id
        HStack(spacing: 2) {
            action(copied ? "checkmark" : "doc.on.doc", label: "common.copy") {
                Clipboard.copy(message.text)
                copied = true
                Task {
                    try? await Task.sleep(for: .seconds(1.5))
                    copied = false
                }
            }
            action(speaking ? "stop.circle" : "speaker.wave.2", label: speaking ? "chat.stopReading" : "chat.readAloud") {
                if speaking {
                    speaker.stop()
                } else {
                    speaker.speak(message.text, backend: model.backend, id: message.id) { model.allowsAISharing }
                }
            }
            ShareLink(item: message.text) {
                Image(systemName: "square.and.arrow.up").frame(width: 34, height: 30)
            }
            .accessibilityLabel(Text("common.share"))
            if isLast && !chat.isStreaming {
                action("arrow.clockwise", label: "chat.retry") { chat.retry() }
            }
        }
        .font(.footnote.weight(.medium))
        .foregroundStyle(Palette.secondary)
        .padding(.leading, -8)
        .contentTransition(.symbolEffect(.replace))
    }

    private func action(_ symbol: String, label: LocalizedStringKey, perform: @escaping () -> Void) -> some View {
        Button(action: perform) {
            Image(systemName: symbol).frame(width: 34, height: 30)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(Text(label))
    }
}

enum Clipboard {
    static func copy(_ text: String) {
        UIPasteboard.general.string = text
        Haptics.success()
    }
}

/// Tool steps of one reply: the running step while working, a one-line summary once done.
private struct FlowChips: View {
    var tools: [ToolStep]
    @State private var expanded = false

    private var running: ToolStep? { tools.last { !$0.done } }
    private var distinct: Int { Set(tools.map(\.name)).count }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if tools.count <= 2 {
                ForEach(tools) { chip($0) }
            } else {
                Button { withAnimation(.snappy) { expanded.toggle() } } label: {
                    HStack(spacing: 6) {
                        if let running {
                            ProgressView().controlSize(.mini)
                            Text("chat.tool.running \(running.name)")
                        } else {
                            Image(systemName: "checkmark.circle.fill").foregroundStyle(.green)
                            Text("chat.tool.summary \(distinct) \(tools.count)")
                        }
                        Image(systemName: expanded ? "chevron.up" : "chevron.down").font(.caption2.weight(.bold))
                    }
                    .font(.caption)
                    .foregroundStyle(Palette.secondary)
                    .padding(.horizontal, 10)
                    .padding(.vertical, 5)
                    .background(Palette.surface, in: Capsule())
                }
                .buttonStyle(.plain)
                if expanded {
                    ForEach(tools) { chip($0) }.padding(.leading, 10)
                }
            }
        }
    }

    private func chip(_ tool: ToolStep) -> some View {
        HStack(spacing: 6) {
            if tool.done {
                Image(systemName: "checkmark.circle.fill").foregroundStyle(.green)
            } else {
                ProgressView().controlSize(.mini)
            }
            Text(tool.done ? "chat.tool.done \(tool.name)" : "chat.tool.running \(tool.name)")
        }
        .font(.caption)
        .foregroundStyle(Palette.secondary)
        .padding(.horizontal, 10)
        .padding(.vertical, 5)
        .background(Palette.surface, in: Capsule())
    }
}

struct TypingDots: View {
    var body: some View {
        TimelineView(.animation) { timeline in
            let t = timeline.date.timeIntervalSinceReferenceDate
            HStack(spacing: 5) {
                ForEach(0..<3) { i in
                    Circle().fill(Palette.secondary).frame(width: 7, height: 7)
                        .opacity(0.35 + 0.65 * (sin(t * 5 - Double(i) * 0.8) + 1) / 2)
                }
            }
            .padding(.vertical, 6)
        }
    }
}

/// Floating pill composer: photos, text, mic / send / stop.
struct Composer: View {
    @Environment(AppModel.self) private var model
    @Bindable var chat: ChatSession
    /// Voice mode, offered in place of Send while nothing is typed (like the web composer).
    var onVoice: (() -> Void)? = nil
    /// A Bot that takes calls offers the call in place of voice mode; a greyed one says why when tapped.
    var onCall: (() -> Void)? = nil
    var callEnabled = true
    /// Why a dimmed call button is dimmed (VoiceOver).
    var callHint: String? = nil
    @State private var photos: [PhotosPickerItem] = []
    @State private var images: [Data] = []
    @State private var recorder = VoiceRecorder()
    @FocusState private var focused: Bool

    var body: some View {
        VStack(spacing: 8) {
            if !chat.bot.canSend {
                HStack {
                    if chat.bot.state == "failed" {
                        // "failed" also covers a missing or broken model, so the title stays generic.
                        VStack(alignment: .leading, spacing: 2) {
                            Text("bot.startFailed").fontWeight(.semibold).foregroundStyle(Palette.text)
                            if let error = chat.bot.lastError, !error.isEmpty { Text(verbatim: error) }
                        }
                        Spacer(minLength: 8)
                        Button("common.retry") { Task { await model.retryBot(chat.bot) } }
                    } else {
                        Text("bot.preparingChat")
                    }
                }.font(.subheadline).foregroundStyle(Palette.secondary).padding(.horizontal)
            }
            if !images.isEmpty {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 8) {
                        ForEach(Array(images.enumerated()), id: \.offset) { index, data in
                            ZStack(alignment: .topTrailing) {
                                if let image = UIImage(data: data) {
                                    Image(uiImage: image).resizable().scaledToFill()
                                        .frame(width: 64, height: 64).clipShape(RoundedRectangle(cornerRadius: 12))
                                }
                                Button { images.remove(at: index) } label: {
                                    Image(systemName: "xmark.circle.fill").symbolRenderingMode(.palette)
                                        .foregroundStyle(.white, .black.opacity(0.6))
                                }
                                .padding(3)
                            }
                        }
                    }
                    .padding(.horizontal, 20)
                }
            }
            HStack(alignment: .bottom, spacing: 6) {
                PhotosPicker(selection: $photos, maxSelectionCount: 4, matching: .images) {
                    Image(systemName: "plus").font(.title3.weight(.medium)).frame(width: 44, height: 44)
                }
                .foregroundStyle(Palette.text)
                .accessibilityLabel(Text("chat.attach"))
                TextField(composerPrompt, text: $chat.draft, axis: .vertical)
                    .lineLimit(1...6)
                    .focused($focused)
                    .padding(.vertical, 10)
                    .accessibilityIdentifier("composer")
                trailingButton
            }
            .disabled(!chat.bot.canSend)
            .padding(.leading, 6)
            .padding(.trailing, 5)
            .padding(.vertical, 4)
            .background(Palette.surface, in: RoundedRectangle(cornerRadius: 26, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 26, style: .continuous)
                    .stroke(focused ? chat.bot.accent.opacity(0.55) : Palette.hairline, lineWidth: focused ? 1 : 0.5)
            )
            .animation(.snappy(duration: 0.2), value: focused)
            .padding(.horizontal, 12)
            .padding(.bottom, 8)
        }
        .chatTextSize()
        .onChange(of: chat.focusRequest) { focused = true }
        .task(id: recorder.failure) {
            guard recorder.failure != nil else { return }
            try? await Task.sleep(for: .seconds(4))
            recorder.clearFailure()
        }
        .onChange(of: photos) {
            let picked = photos
            photos = []
            Task {
                for item in picked {
                    if let data = try? await item.loadTransferable(type: Data.self), let jpeg = ImageResizer.jpeg(data) {
                        images.append(jpeg)
                    }
                }
            }
        }
    }

    private var composerPrompt: String {
        if recorder.isRecording { return L("chat.listening") }
        if let pause = chat.pause { return L(pause.isQuestion ? "hitl.ask.composer" : "hitl.composer") }
        if chat.isSavingHistory { return L("chat.savingHistory") }
        if chat.isStreaming { return L("chat.placeholder.queue") }
        return recorder.failure ?? L("chat.placeholder.to %@", chat.bot.name)
    }

    @ViewBuilder
    private var trailingButton: some View {
        let empty = chat.draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && images.isEmpty
        if chat.isSavingHistory {
            ProgressView().frame(width: 44, height: 44)
                .accessibilityLabel(Text("chat.savingHistory"))
        } else if chat.isStreaming {
            Button { chat.stop() } label: {
                Image(systemName: "stop.fill").font(.callout).frame(width: 36, height: 36)
                    .background(Palette.text, in: Circle()).foregroundStyle(Palette.background)
                    .frame(width: 44, height: 44).contentShape(Rectangle())
            }
            .accessibilityLabel(Text("chat.stop"))
        }
        if !empty {
            sendButton
        } else if !chat.isStreaming {
            Button(action: toggleDictation) {
                Image(systemName: recorder.isRecording ? "stop.circle.fill" : "mic")
                    .font(.system(size: 19))
                    .frame(width: 38, height: 44)
                    .foregroundStyle(recorder.isRecording ? .red : Palette.secondary)
            }
            .accessibilityLabel(Text("chat.dictate"))
            if let onCall, !recorder.isRecording {
                Button(action: onCall) {
                    Image(systemName: "phone.fill")
                        .font(.system(size: 16, weight: .semibold))
                        .frame(width: 36, height: 36)
                        .background(callEnabled ? Palette.text : Palette.secondary.opacity(0.35), in: Circle())
                        .foregroundStyle(Palette.background)
                        .frame(width: 44, height: 44)
                        .contentShape(Rectangle())
                }
                .accessibilityLabel(Text("call.start"))
                .accessibilityHint(Text(verbatim: callHint ?? (callEnabled ? "" : L("call.unavailable"))))
                .accessibilityIdentifier("callButton")
                .transition(.scale.combined(with: .opacity))
            } else if let onVoice, !recorder.isRecording {
                Button(action: onVoice) {
                    Image(systemName: "waveform")
                        .font(.system(size: 16, weight: .semibold))
                        .frame(width: 36, height: 36)
                        .background(Palette.text, in: Circle())
                        .foregroundStyle(Palette.background)
                        .frame(width: 44, height: 44)
                        .contentShape(Rectangle())
                }
                .accessibilityLabel(Text("voice.title"))
                .transition(.scale.combined(with: .opacity))
            }
        }
    }

    private var sendButton: some View {
        Button(action: send) {
            Image(systemName: "arrow.up").font(.callout.weight(.bold)).frame(width: 36, height: 36)
                .background(chat.bot.accent, in: Circle()).foregroundStyle(chat.bot.accentForeground)
                .frame(width: 44, height: 44).contentShape(Rectangle())
        }
        .accessibilityLabel(Text("chat.send"))
        .accessibilityIdentifier("send")
    }

    private func send() {
        guard chat.bot.canSend else { return }
        Haptics.tap()
        chat.send(chat.draft, images: images)
        chat.draft = ""
        images = []
    }

    private func toggleDictation() {
        Task {
            if recorder.isRecording {
                if let heard = await recorder.finish(backend: model.backend, mayShare: { model.allowsAISharing }), !heard.isEmpty {
                    chat.draft = chat.draft.isEmpty ? heard : chat.draft + " " + heard
                    focused = true
                }
            } else {
                await recorder.start()
            }
        }
    }
}

enum ImageResizer {
    /// Downscale photos to 1600 px JPEG so uploads stay small.
    static func jpeg(_ data: Data, maxSide: CGFloat = 1600) -> Data? {
        guard let image = UIImage(data: data) else { return nil }
        let scale = min(1, maxSide / max(image.size.width, image.size.height))
        let size = CGSize(width: image.size.width * scale, height: image.size.height * scale)
        let format = UIGraphicsImageRendererFormat.default()
        format.scale = 1
        let resized = UIGraphicsImageRenderer(size: size, format: format).image { _ in image.draw(in: CGRect(origin: .zero, size: size)) }
        return resized.jpegData(compressionQuality: 0.82)
    }
}

/// What the call button may show before dialing.
enum CallSheet: Identifiable, Equatable {
    case explainMicrophone, microphoneDenied
    case topUp(Double)
    case keyRequired(URL?)

    var id: String {
        switch self {
        case .explainMicrophone: "mic"
        case .microphoneDenied: "micDenied"
        case .topUp: "topUp"
        case .keyRequired: "key"
        }
    }
}
