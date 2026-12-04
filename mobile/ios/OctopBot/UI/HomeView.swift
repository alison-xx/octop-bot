import SwiftUI

/// Opens the Bot drawer from a conversation's title bar; nil where the directory is always beside it (iPad).
private struct OpenDrawerKey: EnvironmentKey {
    static let defaultValue: (() -> Void)? = nil
}

/// Unread friend messages or requests: the drawer button shows a dot.
private struct DrawerBadgeKey: EnvironmentKey {
    static let defaultValue = false
}

extension EnvironmentValues {
    var openDrawer: (() -> Void)? {
        get { self[OpenDrawerKey.self] }
        set { self[OpenDrawerKey.self] = newValue }
    }

    var drawerBadge: Bool {
        get { self[DrawerBadgeKey.self] }
        set { self[DrawerBadgeKey.self] = newValue }
    }
}

/// The signed-in app, laid out like bot.lynxce.cn on a phone: the open conversation fills the screen and the
/// Bot directory slides in from the left (Chief, groups, Bots, then the account). Wide screens keep it beside.
struct HomeView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.horizontalSizeClass) private var sizeClass
    /// The conversation on screen; nil follows the last Bot (Chief on a first launch).
    @State private var current: Route?
    @State private var drawerOpen = false
    @State private var drawerDrag: CGFloat = 0
    @State private var searching = false
    @State private var showSettings = false
    @State private var showCredits = false
    @State private var editing: BotProfile?
    @State private var creating = false
    @State private var creatingGroup = false
    @State private var voiceBot: BotProfile?
    @State private var query = ""
    @FocusState private var searchFocused: Bool
    /// Lynxce friends of the account signed in to the server; nil elsewhere.
    @State private var friends: FriendsStore?
    @State private var showFriends = false
    @State private var friendSheet: FriendSheet?

    enum Route: Hashable {
        case bot(String)
        case group(GroupSummary)
        case friend(String)
        case friendProfile(String)
    }

    private var friendsShown: Bool { friends?.available == true }

    /// Groups with my friends in them: Octop Bot cloud, with friends available.
    private var groupFriends: FriendsStore? { friendsShown && model.server?.isCloud == true ? friends : nil }

    private var shown: Route? { current ?? model.lastBot.map { .bot($0.id) } }

    var body: some View {
        Group {
            if sizeClass == .regular {
                // Wide screens (iPad, an unfolded iPhone Duo) keep the directory beside the conversation.
                NavigationSplitView {
                    drawer
                        .navigationSplitViewColumnWidth(min: 300, ideal: 340, max: 400)
                        .toolbar(.hidden, for: .navigationBar)
                } detail: {
                    main
                }
                .navigationSplitViewStyle(.balanced)
            } else {
                GeometryReader { geo in
                    let width = min(geo.size.width * 0.84, 340)
                    let offset = drawerOpen ? min(0, drawerDrag) : -width + max(0, drawerDrag)
                    let progress = 1 + offset / width
                    ZStack(alignment: .leading) {
                        main
                            .environment(\.openDrawer, { setDrawer(true) })
                            .environment(\.drawerBadge, (friends?.badge ?? 0) > 0)
                            .offset(x: (width + offset) * 0.18)
                            .allowsHitTesting(!drawerOpen)
                        Color.black.opacity(0.32 * progress)
                            .ignoresSafeArea()
                            .allowsHitTesting(drawerOpen)
                            .onTapGesture { setDrawer(false) }
                        drawer
                            .frame(width: width)
                            // The shadow belongs to the panel only, not to every row in it.
                            .background(
                                Palette.sidebar
                                    .shadow(color: .black.opacity(progress > 0 ? 0.18 : 0), radius: 16, x: 4)
                                    .ignoresSafeArea()
                            )
                            .offset(x: offset)
                    }
                    // Swipe from the left edge to open, or the drawer to the left to close.
                    .simultaneousGesture(
                        DragGesture(minimumDistance: 12)
                            .onChanged { value in
                                if drawerOpen {
                                    drawerDrag = min(0, value.translation.width)
                                } else if value.startLocation.x < 28 {
                                    drawerDrag = max(0, min(width, value.translation.width))
                                }
                            }
                            .onEnded { value in
                                let moved = drawerOpen ? -value.translation.width : value.translation.width
                                let opening = !drawerOpen && value.startLocation.x < 28
                                if drawerOpen ? moved > width * 0.3 : (opening && moved > width * 0.3) {
                                    setDrawer(!drawerOpen)
                                } else {
                                    withAnimation(.snappy) { drawerDrag = 0 }
                                }
                            }
                    )
                }
            }
        }
        .task(id: model.notificationChat) {
            guard let target = model.notificationChat, let server = model.server else { return }
            // Check the current signed-in directory, including after a cold start or account switch.
            if model.bots.isEmpty { await model.refresh() }
            guard model.server === server, model.notificationChat == target else { return }
            if target.threadId.isEmpty, let bot = model.bots.first(where: { $0.id == target.botId }) {
                current = .bot(bot.id)
                setDrawer(false)
                model.notificationChat = nil
                return
            }
            guard let bot = model.bots.first(where: { $0.id == target.botId }),
                  let rows = try? await server.conversations(for: bot),
                  let row = rows.first(where: { $0.id == target.threadId }),
                  model.server === server, model.notificationChat == target else { return }
            await model.session(for: bot).open(row)
            guard !Task.isCancelled, model.server === server, model.notificationChat == target else { return }
            current = .bot(bot.id)
            setDrawer(false)
            model.notificationChat = nil
        }
        .onChange(of: scenePhase) { _, phase in
            // Bots, looks and groups may have changed on the desktop while we were away.
            if phase == .active {
                Task { await model.refresh() }
                AppUpdater.shared.checkIfDue()
            }
        }
        .task(id: scenePhase == .active && shouldPollBots(model.bots)) {
            guard scenePhase == .active, shouldPollBots(model.bots) else { return }
            while !Task.isCancelled && shouldPollBots(model.bots) {
                do { try await Task.sleep(for: .milliseconds(1500)) } catch { return }
                await model.refreshPreparingBots()
            }
        }
        // A deleted Bot or group closes its conversation; the last Bot (or Chief) takes over.
        .onChange(of: model.bots.map(\.id)) { _, ids in
            if case .bot(let id)? = current, !ids.contains(id) { current = nil }
        }
        .onChange(of: model.groups.map(\.id)) { _, ids in
            if case .group(let group)? = current, !ids.contains(group.id) { current = nil }
        }
        .task {
            // A quiet update check shortly after launch; never in the way of the first screen.
            try? await Task.sleep(for: .seconds(10))
            AppUpdater.shared.checkIfDue()
        }
        .sheet(isPresented: $showSettings) { SettingsView() }
        .sheet(isPresented: $showCredits) { CreditsSheet() }
        .sheet(item: $editing) { bot in BotEditor(bot: bot) }
        .sheet(isPresented: $creating) {
            BotEditor(
                bot: BotProfile(
                    id: "custom-" + UUID().uuidString.lowercased(), name: "", look: Look(shape: "gumdrop", color: "blue"),
                    isChief: false, systemPrompt: "", isLocal: true
                ),
                isNew: true
            )
        }
        .sheet(isPresented: $creatingGroup) { GroupCreator(friends: groupFriends) }
        .sheet(item: $friendSheet) { sheet in
            if let friends {
                switch sheet {
                case .add: AddFriendSheet(store: friends) { open(.friendProfile($0)) }
                case .requests: FriendRequestsSheet(store: friends) { open(.friendProfile($0)) }
                case .blocked: BlockedSheet(store: friends)
                }
            }
        }
        // Friends live while the app is in front: the server's relayed Lynxce stream, or polling.
        .task(id: scenePhase == .active ? model.server.map(ObjectIdentifier.init) : nil) {
            guard scenePhase == .active, let server = model.server else {
                friends?.stop()
                if model.server == nil { friends = nil }
                return
            }
            if friends?.server !== server {
                friends?.stop()
                friends = FriendsStore(server: server)
            }
            friends?.start()
        }
        .onDisappear { friends?.stop() }
        .onChange(of: friendsShown) { _, shown in
            guard !shown else { return }
            showFriends = false
            switch current {
            case .friend?, .friendProfile?: current = nil
            default: break
            }
        }
        .fullScreenCover(item: $voiceBot) { bot in
            consentGate(close: { voiceBot = nil }) { VoiceModeView(chat: model.session(for: bot)) }
        }
    }

    private func setDrawer(_ open: Bool) {
        if open {
            Haptics.tap()
        } else {
            searchFocused = false
        }
        withAnimation(reduceMotion ? .easeOut(duration: 0.15) : .snappy(duration: 0.3)) {
            drawerOpen = open
            drawerDrag = 0
        }
    }

    /// The open conversation, or what stands in for it while the Bots load.
    private var main: some View {
        NavigationStack {
            Group {
                if let shown {
                    destination(shown).id(shown)
                } else {
                    placeholder
                }
            }
        }
    }

    private var placeholder: some View {
        VStack(spacing: 0) {
            HStack {
                DrawerButton { setDrawer(true) }
                    .opacity(sizeClass == .regular ? 0 : 1)
                Spacer()
            }
            .padding(.horizontal, 10)
            Spacer()
            if model.isLoading || model.loadError == nil {
                ProgressView()
            } else if let error = model.loadError {
                ContentUnavailableView {
                    Label("home.offline", systemImage: "wifi.exclamationmark")
                } description: {
                    Text(error)
                } actions: {
                    Button("common.retry") { Task { await model.refresh() } }
                }
            }
            Spacer()
        }
        .background(Palette.background.ignoresSafeArea())
        .toolbar(.hidden, for: .navigationBar)
    }

    // MARK: Drawer

    /// The Bot directory: Chief on a tile of its own, the server's groups, every other Bot, and the account.
    private var drawer: some View {
        let chief = shownBots.first { $0.isChief }
        let others = shownBots.filter { !$0.isChief }
        return VStack(spacing: 0) {
            HStack(spacing: 4) {
                CharacterView(look: .chief, size: 26, seed: "drawer")
                Text(verbatim: "Octop Bot").font(.headline).foregroundStyle(Palette.text)
                Spacer(minLength: 4)
                drawerIcon(searching ? "xmark" : "magnifyingglass", label: "home.search") {
                    withAnimation(.snappy) {
                        searching.toggle()
                        if !searching { query = "" }
                    }
                    searchFocused = searching
                }
                Group {
                    if model.server != nil {
                        Menu {
                            Button("bot.new", systemImage: "person.badge.plus") { creating = true }
                            Button("groups.new", systemImage: "person.3") { creatingGroup = true }
                            if friendsShown {
                                Button("friends.add", systemImage: "person.badge.plus") { friendSheet = .add }
                            }
                        } label: { drawerIconLabel("plus") }
                            .accessibilityIdentifier("newMenu")
                    } else {
                        Button { creating = true } label: { drawerIconLabel("plus") }
                            .accessibilityLabel(Text("bot.new"))
                            .accessibilityIdentifier("newBot")
                    }
                }
                .foregroundStyle(Palette.text)
            }
            .padding(.leading, 14)
            .padding(.trailing, 8)
            .padding(.vertical, 6)
            if searching {
                HStack(spacing: 8) {
                    Image(systemName: "magnifyingglass").foregroundStyle(Palette.secondary)
                    TextField("home.search", text: $query)
                        .focused($searchFocused)
                        .submitLabel(.search)
                        .autocorrectionDisabled()
                }
                .font(.subheadline)
                .padding(.horizontal, 12)
                .frame(height: 38)
                .background(Palette.raised, in: Capsule())
                .padding(.horizontal, 12)
                .padding(.bottom, 6)
                .transition(.move(edge: .top).combined(with: .opacity))
            }
            if friendsShown {
                drawerTabs.padding(.horizontal, 12).padding(.bottom, 6)
            }
            ScrollView {
                VStack(alignment: .leading, spacing: 2) {
                    if showFriends, friendsShown, let friends {
                        FriendsDirectory(
                            store: friends, query: query,
                            selectedChat: { if case .friend(let id)? = current { return id } else { return nil } }(),
                            selectedProfile: { if case .friendProfile(let id)? = current { return id } else { return nil } }(),
                            openChat: { open(.friend($0)) },
                            openProfile: { open(.friendProfile($0)) },
                            openSheet: { sheet in
                                setDrawer(false)
                                friendSheet = sheet
                            }
                        )
                    } else {
                    if let release = AppUpdater.shared.bannerRelease {
                        UpdateBanner(release: release).padding(.bottom, 8)
                    }
                    if let error = model.loadError, !model.bots.isEmpty {
                        Button { Task { await model.refresh() } } label: {
                            Label(error, systemImage: "wifi.exclamationmark")
                                .font(.footnote)
                                .foregroundStyle(.orange)
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .padding(10)
                                .background(Color.orange.opacity(0.12), in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                        }
                        .buttonStyle(.plain)
                        .padding(.bottom, 8)
                    }
                    if let chief {
                        ChiefTile(bot: chief, selected: shown == .bot(chief.id)) { open(.bot(chief.id)) }
                            .contextMenu { menu(for: chief) }
                            .accessibilityIdentifier("bot-\(chief.name)")
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 6)
                    }
                    if model.server != nil && model.groups.isEmpty && query.isEmpty {
                        DrawerSection(title: "groups.title", count: 0)
                        Text("groups.empty").font(.footnote).foregroundStyle(Palette.secondary)
                            .padding(.horizontal, 10).padding(.vertical, 6)
                    }
                    // Pinned, groups, the owner's sections, then Bots in none, as on the web.
                    ForEach(model.layout.blocks(bots: others, groups: model.server == nil ? [] : shownGroups, searching: !query.isEmpty)) { block in
                        blockHeader(block)
                        if !block.collapsed {
                            ForEach(block.entries) { entry in drawerRow(entry, in: block) }
                        }
                    }
                    if shownBots.isEmpty && shownGroups.isEmpty && !query.isEmpty {
                        Text("home.noMatch").font(.subheadline).foregroundStyle(Palette.secondary)
                            .frame(maxWidth: .infinity)
                            .padding(.top, 24)
                    }
                    }
                }
                .padding(.horizontal, 8)
                .padding(.bottom, 12)
                .animation(reduceMotion ? nil : .snappy, value: shownBots.map(\.id))
            }
            .scrollDismissesKeyboard(.immediately)
            .refreshable {
                if showFriends, let friends { await friends.reloadAll() } else { await model.refresh() }
            }
            Divider().overlay(Palette.hairline)
            accountRow
        }
        .background(Palette.sidebar.ignoresSafeArea())
    }

    /// "Bot · Friends", with the friends' unread count.
    private var drawerTabs: some View {
        HStack(spacing: 2) {
            tab(false) { Text("friends.tabBots") }
            tab(true) {
                HStack(spacing: 5) {
                    Text("friends.tabFriends")
                    if let count = friends?.badge, count > 0 { FriendCount(count: count) }
                }
            }
        }
        .padding(3)
        .background(Palette.raised, in: Capsule())
    }

    private func tab<Label: View>(_ isFriends: Bool, @ViewBuilder label: () -> Label) -> some View {
        Button {
            Haptics.tap()
            withAnimation(.snappy(duration: 0.2)) { showFriends = isFriends }
        } label: {
            label()
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(showFriends == isFriends ? Palette.text : Palette.secondary)
                .frame(maxWidth: .infinity)
                .frame(height: 32)
                .background(showFriends == isFriends ? Palette.segment : .clear, in: Capsule())
                .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .accessibilityIdentifier(isFriends ? "drawerFriends" : "drawerBots")
    }

    /// Who is signed in, with the Lynxce balance; opens Settings.
    private var accountRow: some View {
        Button { showSettings = true } label: {
            HStack(spacing: 10) {
                LynxceAvatar(name: model.accountName, url: model.accountPhotoURL, localImage: model.localAccountImage, size: 34, branded: false)
                VStack(alignment: .leading, spacing: 1) {
                    Text(model.accountName).font(.subheadline.weight(.semibold)).foregroundStyle(Palette.text).lineLimit(1)
                    if model.balance != nil {
                        BalanceLabel(allowsRetry: false).font(.caption).foregroundStyle(Palette.secondary).lineLimit(1)
                    } else {
                        Label(model.modeLabel, systemImage: model.modeSymbol)
                            .font(.caption).foregroundStyle(Palette.secondary).lineLimit(1)
                    }
                }
                Spacer(minLength: 4)
                Image(systemName: "gearshape").font(.body).foregroundStyle(Palette.secondary)
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 10)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(Text("settings.title"))
        .accessibilityIdentifier("openSettings")
    }

    private func drawerIcon(_ symbol: String, label: LocalizedStringKey, action: @escaping () -> Void) -> some View {
        Button(action: action) { drawerIconLabel(symbol) }
            .foregroundStyle(Palette.text)
            .accessibilityLabel(Text(label))
    }

    private func drawerIconLabel(_ symbol: String) -> some View {
        Image(systemName: symbol)
            .font(.system(size: 16, weight: .medium))
            .frame(width: 38, height: 38)
            .contentShape(Rectangle())
    }

    private func open(_ route: Route) {
        Haptics.tap()
        current = route
        setDrawer(false)
    }

    @ViewBuilder
    private func destination(_ route: Route) -> some View {
        switch route {
        // Friend chats go to people, not to an AI service.
        case .friend(let id):
            if let friends {
                FriendChatView(store: friends, friendId: id) { current = .friendProfile(id) }
            }
        case .friendProfile(let id):
            if let friends {
                FriendProfileView(store: friends, userId: id, onChat: { current = .friend(id) },
                                  onRequests: { friendSheet = .requests })
            }
        default:
            consentGate(close: { setDrawer(true) }) { chatDestination(route) }
        }
    }

    @ViewBuilder
    private func consentGate<Content: View>(close: @escaping () -> Void, @ViewBuilder content: () -> Content) -> some View {
        if model.allowsAISharing {
            content()
        } else {
            AIConsentView(close: close)
        }
    }

    @ViewBuilder
    private func chatDestination(_ route: Route) -> some View {
        switch route {
        case .bot(let id):
            if let bot = model.bots.first(where: { $0.id == id }) {
                ChatScreen(chat: model.session(for: bot))
            } else {
                ProgressView()
            }
        case .group(let group):
            GroupRoomView(group: group, friends: groupFriends)
        case .friend, .friendProfile:
            EmptyView()
        }
    }

    private var shownBots: [BotProfile] {
        let text = query.trimmingCharacters(in: .whitespaces)
        guard !text.isEmpty else { return model.orderedBots }
        return model.orderedBots.filter {
            $0.name.localizedCaseInsensitiveContains(text)
                || ($0.subtitle ?? "").localizedCaseInsensitiveContains(text)
                || (model.previews[$0.id]?.text ?? "").localizedCaseInsensitiveContains(text)
        }
    }

    private var shownGroups: [GroupSummary] {
        let text = query.trimmingCharacters(in: .whitespaces)
        guard !text.isEmpty else { return model.groups }
        return model.groups.filter {
            $0.name.localizedCaseInsensitiveContains(text)
                || $0.members.contains { $0.name.localizedCaseInsensitiveContains(text) }
        }
    }

    @ViewBuilder
    private func blockHeader(_ block: DirectoryLayout.Block) -> some View {
        switch block.kind {
        case .pinned: DrawerSection(title: "home.pinned", count: block.entries.count)
        case .groups: DrawerSection(title: "groups.title", count: block.entries.count)
        case .bots: DrawerSection(title: "home.bots", count: block.entries.count)
        case .section:
            SectionHeader(block: block, unread: block.entries.filter(isUnread).count, folding: query.isEmpty) {
                Haptics.tap()
                withAnimation(reduceMotion ? nil : .snappy(duration: 0.25)) { model.toggleSection(block.name) }
            }
        }
    }

    private func isUnread(_ entry: DirectoryLayout.Entry) -> Bool {
        switch entry {
        case .bot(let bot): model.unread.contains(bot.id)
        case .group(let group): (model.groupActivity[group.id]?.unreadCount ?? 0) > 0
        }
    }

    @ViewBuilder
    private func drawerRow(_ entry: DirectoryLayout.Entry, in block: DirectoryLayout.Block) -> some View {
        switch entry {
        case .bot(let bot):
            Button { open(.bot(bot.id)) } label: {
                DrawerBotRow(bot: bot, selected: shown == .bot(bot.id))
            }
            .buttonStyle(DrawerRowStyle())
            .contextMenu { menu(for: bot) }
            .accessibilityIdentifier("bot-\(bot.name)")
        case .group(let group):
            Button { open(.group(group)) } label: {
                DrawerGroupRow(
                    group: group, activity: model.groupActivity[group.id],
                    selected: {
                        if case .group(let open)? = shown { return open.id == group.id } else { return false }
                    }(),
                    // A team's own chat under the team's heading: don't repeat the name.
                    title: block.kind == .section && group.name == block.name ? L("home.teamChat") : nil
                )
            }
            .buttonStyle(DrawerRowStyle())
        }
    }

    @ViewBuilder
    private func menu(for bot: BotProfile) -> some View {
        if model.unread.contains(bot.id) {
            Button("home.markRead", systemImage: "checkmark.message") { model.markRead(bot) }
        }
        if model.canEdit(bot) {
            Button("bot.edit", systemImage: "paintpalette") { editing = bot }
        }
        Button("voice.title", systemImage: "waveform") { voiceBot = bot }.disabled(!bot.canSend)
        if bot.isLocal {
            Button("common.delete", systemImage: "trash", role: .destructive) { model.deleteLocalBot(bot) }
        }
    }
}

/// What a Bot is doing now, or its last message, or who it is.
private struct BotStatusLine: View {
    @Environment(AppModel.self) private var model
    let bot: BotProfile
    var lines = 2

    var body: some View {
        let motion = model.motion(of: bot)
        let unread = model.unread.contains(bot.id)
        Group {
            if !bot.isLocal && bot.state == "failed" {
                HStack(spacing: 6) {
                    Text("bot.startFailed")
                    Button("common.retry") { Task { await model.retryBot(bot) } }
                        .buttonStyle(.borderless)
                        .fontWeight(.semibold)
                }
                .foregroundStyle(Palette.secondary)
            } else if !bot.isLocal && bot.preparing {
                Text("bot.preparing").foregroundStyle(Palette.secondary)
            } else if motion != .idle {
                Text(motion == .thinking ? "chat.thinking" : "chat.typing").foregroundStyle(bot.accent)
            } else {
                Text(model.previews[bot.id]?.text ?? bot.subtitle ?? "")
                    .foregroundStyle(unread ? Palette.text : Palette.secondary)
                    .fontWeight(unread ? .medium : .regular)
            }
        }
        .lineLimit(lines)
        .multilineTextAlignment(.leading)
    }
}

/// When the Bot last spoke, or a dot in its colour while unread.
private struct BotBadge: View {
    @Environment(AppModel.self) private var model
    let bot: BotProfile

    var body: some View {
        if model.unread.contains(bot.id) {
            Circle().fill(bot.accent).frame(width: 10, height: 10)
                .overlay(Circle().stroke(Palette.background, lineWidth: 2).padding(-1.5))
                .accessibilityLabel(Text("home.unread"))
        } else if let date = model.previews[bot.id]?.date {
            Text(date.relative).font(.caption2).monospacedDigit().foregroundStyle(Palette.secondary)
        }
    }
}

/// Asks once before anything goes to an AI service: what is sent, to whom, and the policy.
private struct AIConsentView: View {
    @Environment(AppModel.self) private var model
    var close: () -> Void

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                VStack(alignment: .leading, spacing: 14) {
                    Image(systemName: "hand.raised.fill")
                        .font(.system(size: 24, weight: .semibold))
                        .foregroundStyle(.white)
                        .frame(width: 56, height: 56)
                        .background(
                            LinearGradient(colors: [Palette.brandButtonTop, Palette.brandButtonBottom], startPoint: .top, endPoint: .bottom),
                            in: RoundedRectangle(cornerRadius: 16, style: .continuous)
                        )
                    Text("aiConsent.title").font(.title2.bold()).foregroundStyle(Palette.text)
                        .accessibilityAddTraits(.isHeader)
                }
                if let recipient = model.aiRecipient {
                    VStack(alignment: .leading, spacing: 0) {
                        point("text.bubble", Text("aiConsent.data"))
                        Divider().padding(.leading, 46)
                        point("arrow.up.forward.app", Text(verbatim: L("aiConsent.recipient %@", recipient.destination)).fontWeight(.semibold))
                        if recipient.official {
                            Divider().padding(.leading, 46)
                            point("cloud", Text("aiConsent.cloud"))
                        }
                        if model.server != nil && !recipient.official {
                            Divider().padding(.leading, 46)
                            point("server.rack", Text("aiConsent.selfHosted"))
                        }
                        Divider().padding(.leading, 46)
                        point("waveform", Text("aiConsent.voice"))
                    }
                    .background(Palette.surface, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
                    Link(destination: URL(string: "https://octop-bot.lynxce.cn/privacy.html")!) {
                        Label("aiConsent.policy", systemImage: "doc.text")
                            .font(.subheadline.weight(.semibold))
                            .foregroundStyle(Palette.brandText)
                    }
                    VStack(spacing: 10) {
                        Button { model.allowAISharing(with: recipient) } label: {
                            Text("aiConsent.allow")
                                .font(.headline)
                                .frame(maxWidth: .infinity)
                                .frame(height: 52)
                                .background(
                                    LinearGradient(colors: [Palette.brandButtonTop, Palette.brandButtonBottom], startPoint: .top, endPoint: .bottom),
                                    in: RoundedRectangle(cornerRadius: 16, style: .continuous)
                                )
                                .foregroundStyle(.white)
                        }
                        .buttonStyle(PressDown())
                        .accessibilityIdentifier("allowAISharing")
                        declineButton
                    }
                    .padding(.top, 4)
                } else {
                    Text("aiConsent.noRecipient").foregroundStyle(Palette.secondary)
                    if model.server != nil {
                        Button("aiConsent.refresh") { Task { await model.refreshServerKeys() } }
                            .buttonStyle(PillButtonStyle(filled: true))
                    }
                    declineButton
                }
            }
            .padding(24)
            .frame(maxWidth: 560, alignment: .leading)
        }
        .frame(maxWidth: .infinity)
        .background(Palette.background.ignoresSafeArea())
    }

    private var declineButton: some View {
        Button(action: close) {
            Text("aiConsent.decline")
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(Palette.secondary)
                .frame(maxWidth: .infinity)
                .frame(height: 44)
        }
        .buttonStyle(.plain)
    }

    private func point(_ symbol: String, _ text: Text) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 14) {
            Image(systemName: symbol)
                .font(.system(size: 15, weight: .semibold))
                .foregroundStyle(Palette.brandText)
                .frame(width: 20)
            text
                .font(.subheadline)
                .foregroundStyle(Palette.text)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 13)
    }
}

/// The title-bar button that slides the Bot drawer in.
struct DrawerButton: View {
    @Environment(\.drawerBadge) private var badge
    var action: () -> Void

    var body: some View {
        Button {
            action()
        } label: {
            Image(systemName: "sidebar.left")
                .font(.system(size: 18, weight: .regular))
                .frame(width: 44, height: 44)
                .overlay(alignment: .topTrailing) {
                    if badge {
                        Circle().fill(Color.red).frame(width: 8, height: 8).offset(x: -8, y: 10)
                            .accessibilityLabel(Text("home.unread"))
                    }
                }
                .contentShape(Rectangle())
        }
        .foregroundStyle(Palette.text)
        .accessibilityLabel(Text("home.bots"))
        .accessibilityIdentifier("openDrawer")
    }
}

/// A drawer section heading with its count, like "Groups 2".
private struct DrawerSection: View {
    let title: LocalizedStringKey
    let count: Int

    var body: some View {
        HStack(spacing: 6) {
            Text(title).foregroundStyle(Palette.text)
            Text(verbatim: "\(count)").monospacedDigit().foregroundStyle(Palette.secondary)
        }
        .font(.subheadline.weight(.semibold))
        .padding(.horizontal, 10)
        .padding(.top, 16)
        .padding(.bottom, 4)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
    }
}

/// One of the owner's sections (a team, a project): tap to fold it, here and on the web. Folded, it shows a few of
/// its Bots and how many entries are unread.
private struct SectionHeader: View {
    let block: DirectoryLayout.Block
    let unread: Int
    /// False while searching: every match stays visible.
    let folding: Bool
    let toggle: () -> Void

    var body: some View {
        Button(action: toggle) {
            HStack(spacing: 8) {
                Image(systemName: "chevron.right")
                    .font(.caption.weight(.bold))
                    .foregroundStyle(Palette.secondary)
                    .rotationEffect(.degrees(block.collapsed ? 0 : 90))
                    .opacity(folding ? 1 : 0.4)
                if let tint = Self.tint(block.color) {
                    Circle().fill(tint).frame(width: 8, height: 8)
                }
                Text(block.name)
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(Palette.text)
                    .lineLimit(1)
                Text(verbatim: "\(block.entries.count)")
                    .font(.footnote.weight(.semibold).monospacedDigit())
                    .foregroundStyle(Palette.secondary)
                Spacer(minLength: 4)
                if block.collapsed {
                    HStack(spacing: -6) {
                        ForEach(portraits) { bot in
                            CharacterView(look: bot.look, size: 20, seed: bot.id)
                                .frame(width: 22, height: 22)
                        }
                    }
                    if unread > 0 {
                        Text(verbatim: unread > 99 ? "99+" : "\(unread)")
                            .font(.caption2.weight(.bold).monospacedDigit())
                            .foregroundStyle(.white)
                            .padding(.horizontal, 6)
                            .frame(minWidth: 18, minHeight: 18)
                            .background(Palette.brand, in: Capsule())
                    }
                }
            }
            .padding(.horizontal, 10)
            .frame(minHeight: 40)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(!folding)
        .padding(.top, 8)
        .accessibilityAddTraits(.isHeader)
        .accessibilityValue(Text(block.collapsed ? "home.sectionCollapsed" : "home.sectionExpanded"))
        .accessibilityIdentifier("section-\(block.name)")
    }

    /// Up to three of the section's Bots, counting the members of its groups.
    private var portraits: [BotProfile] {
        var seen = Set<String>()
        let bots = block.entries.flatMap { entry -> [BotProfile] in
            switch entry {
            case .bot(let bot): [bot]
            case .group(let group): group.members
            }
        }
        return Array(bots.filter { seen.insert($0.id).inserted }.prefix(3))
    }

    /// The web's section colors.
    static func tint(_ name: String?) -> Color? {
        switch name {
        case "blue": Color(hex: "#3879d9")
        case "orange": Color(hex: "#d98032")
        case "green": Color(hex: "#28865d")
        case "purple": Color(hex: "#8e57c9")
        case "pink": Color(hex: "#cd5988")
        default: nil
        }
    }
}

/// Drawer rows darken while pressed, like the web sidebar.
private struct DrawerRowStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .background(configuration.isPressed ? Palette.raised.opacity(0.8) : .clear, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
    }
}

/// Chief at the top of the drawer: its character on a tile, the name under it.
private struct ChiefTile: View {
    @Environment(AppModel.self) private var model
    let bot: BotProfile
    var selected: Bool
    var action: () -> Void

    var body: some View {
        Button(action: action) {
            VStack(spacing: 4) {
                CharacterView(look: bot.look, size: 64, motion: model.motion(of: bot), seed: bot.id)
                    .overlay(alignment: .bottomTrailing) {
                        Image(systemName: "star.fill")
                            .font(.system(size: 9, weight: .bold))
                            .foregroundStyle(.white)
                            .frame(width: 18, height: 18)
                            .background(Color.orange.gradient, in: Circle())
                            .overlay(Circle().stroke(Palette.raised, lineWidth: 2))
                    }
                HStack(spacing: 4) {
                    Text(bot.name).font(.subheadline.weight(.semibold)).foregroundStyle(Palette.text)
                    if model.unread.contains(bot.id) {
                        Circle().fill(bot.accent).frame(width: 7, height: 7)
                    }
                }
            }
            .frame(width: 116, height: 116)
            .background(Palette.raised, in: RoundedRectangle(cornerRadius: 22, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 22, style: .continuous)
                    .stroke(selected ? bot.accent.opacity(0.7) : .clear, lineWidth: 1.5)
            )
        }
        .buttonStyle(PressDown())
    }
}

/// One Bot in the drawer: its character, name, and what it last said (or is doing).
private struct DrawerBotRow: View {
    let bot: BotProfile
    var selected: Bool

    var body: some View {
        HStack(spacing: 12) {
            CharacterView(look: bot.look, size: 38, seed: bot.id)
                .frame(width: 40, height: 40)
            VStack(alignment: .leading, spacing: 2) {
                Text(bot.name).font(.subheadline.weight(.semibold)).foregroundStyle(Palette.text).lineLimit(1)
                BotStatusLine(bot: bot, lines: 1).font(.caption)
            }
            Spacer(minLength: 4)
            BotBadge(bot: bot)
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 7)
        .background(selected ? Palette.raised : .clear, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
        .contentShape(Rectangle())
    }
}

private struct DrawerGroupRow: View {
    let group: GroupSummary
    var activity: GroupActivity?
    var selected: Bool
    /// Shown instead of the group's name.
    var title: String? = nil

    var body: some View {
        let unread = (activity?.unreadCount ?? 0) > 0
        HStack(spacing: 12) {
            Group {
                if group.members.isEmpty {
                    // A group I joined: its Bots are other people's.
                    Image(systemName: "person.2.fill")
                        .font(.system(size: 16))
                        .foregroundStyle(Palette.secondary)
                        .frame(width: 40, height: 40)
                        .background(Palette.raised, in: Circle())
                } else {
                    GroupCharacterView(members: group.members, size: 40)
                }
            }
            .frame(width: 40, height: 40)
            VStack(alignment: .leading, spacing: 2) {
                Text(title ?? group.name).font(.subheadline.weight(.semibold)).foregroundStyle(Palette.text).lineLimit(1)
                (mentionTag + Text(verbatim: activity?.lastText ?? group.members.map(\.name).joined(separator: "、")))
                    .font(.caption)
                    .foregroundStyle(unread ? Palette.text : Palette.secondary)
                    .lineLimit(1)
            }
            Spacer(minLength: 0)
            if unread {
                Circle().fill(Palette.brand).frame(width: 10, height: 10)
                    .accessibilityLabel(Text("home.unread"))
            }
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 7)
        .background(selected ? Palette.raised : .clear, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
        .contentShape(Rectangle())
    }

    /// "[有人@我] " while unread messages @ me.
    private var mentionTag: Text {
        guard (activity?.mentionCount ?? 0) > 0 else { return Text(verbatim: "") }
        return Text("groups.mentionedMe").foregroundStyle(.red) + Text(verbatim: " ")
    }
}

/// "Version X is available": opens the App Store / TestFlight; closing it hides this version for good.
private struct UpdateBanner: View {
    let release: AppUpdater.Release
    @Environment(\.openURL) private var openURL

    var body: some View {
        HStack(spacing: 12) {
            Image(systemName: release.urgent ? "exclamationmark.arrow.circlepath" : "arrow.down.circle.fill")
                .font(.title2)
                .foregroundStyle(release.urgent ? .orange : .blue)
            Text(release.urgent ? L("update.urgent %@", release.version) : L("update.available %@", release.version))
                .font(.subheadline.weight(.medium))
                .foregroundStyle(Palette.text)
                .frame(maxWidth: .infinity, alignment: .leading)
            Button("update.action") { openURL(release.url) }
                .buttonStyle(PillButtonStyle(filled: true))
            Button {
                withAnimation(.snappy) { AppUpdater.shared.dismissBanner() }
            } label: {
                Image(systemName: "xmark").font(.footnote.weight(.semibold)).foregroundStyle(Palette.secondary)
            }
            .buttonStyle(.plain)
            .accessibilityLabel(Text("common.close"))
        }
        .padding(12)
        .background(Palette.surface, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
    }
}
