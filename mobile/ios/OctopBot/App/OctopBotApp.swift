import SwiftUI
import UIKit
import UserNotifications

@main
struct OctopBotApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) private var delegate
    @State private var model = AppModel()
    @State private var preferences = Preferences.shared

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(model)
                .environment(preferences)
                .environment(\.locale, preferences.language.locale)
                .preferredColorScheme(preferences.appearance.colorScheme)
                .task {
                    delegate.model = model
                    // A call cut short by a forced quit leaves its Live Activity on the lock screen.
                    await CallSession.endStaleActivities()
                    await model.start()
                }
        }
    }
}

final class AppDelegate: NSObject, UIApplicationDelegate, UNUserNotificationCenterDelegate {
    private var pendingChat: AppModel.NotificationChat?
    weak var model: AppModel? {
        didSet {
            if let pendingChat { model?.notificationChat = pendingChat; self.pendingChat = nil }
        }
    }

    /// The completion handler must run on the main thread: the `async` form of this method finishes on a
    /// background thread, and UIKit then aborts when a tap launches the app.
    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
        withCompletionHandler completionHandler: @escaping () -> Void
    ) {
        let info = response.notification.request.content.userInfo
        let bot = (info["agent_id"] ?? info["bot_id"]) as? String ?? ""
        let thread = info["thread_id"] as? String ?? ""
        nonisolated(unsafe) let done = completionHandler
        DispatchQueue.main.async {
            MainActor.assumeIsolated {
                // An empty thread (a scheduled task that failed) opens the Bot's latest chat.
                if !bot.isEmpty {
                    let chat = AppModel.NotificationChat(botId: bot, threadId: thread)
                    if let model = self.model { model.notificationChat = chat } else { self.pendingChat = chat }
                }
            }
            done()
        }
    }

    func application(_ application: UIApplication, didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        UNUserNotificationCenter.current().delegate = self
        KeyboardDismissal.shared.install()
        HealthSync.registerBackgroundTask()
        NotificationInbox.registerBackgroundTask()
        // A token can change between launches; ask for it again whenever notifications are allowed.
        Task {
            if await Notifier.status() == .authorized { application.registerForRemoteNotifications() }
        }
        return true
    }

    func application(_ application: UIApplication, didRegisterForRemoteNotificationsWithDeviceToken deviceToken: Data) {
        let token = deviceToken.map { String(format: "%02x", $0) }.joined()
        model?.pushToken = token
        Task { await model?.backend?.registerPush(token: token) }
    }

    /// While the app is open, a notification shows as a banner unless it is about the chat on screen:
    /// Chief's check-ins (`care.*`), scheduled-task results and failures, and replies from other chats.
    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter, willPresent notification: UNNotification
    ) async -> UNNotificationPresentationOptions {
        let request = notification.request
        let info = request.content.userInfo
        let kind = info["kind"] as? String
        let shown = request.identifier.hasPrefix("care.") || ["cron", "cron_failed", "reply"].contains(kind ?? "")
        guard shown else { return [] }
        let bot = info["agent_id"] as? String ?? ""
        let onScreen = await MainActor.run { [weak self] in self?.model?.isShowing(bot) ?? false }
        if kind == "reply" { return onScreen ? [] : [.banner, .list, .sound] }
        // Replies already buzzed when they landed; unasked news buzzes as it shows.
        await MainActor.run { Haptics.replyArrived() }
        return [.banner, .list, .sound]
    }
}

struct RootView: View {
    @Environment(AppModel.self) private var model
    /// The call screen asked for the voice-call settings (a key problem in local mode).
    @State private var callSettingsOpen = false

    var body: some View {
        ZStack {
            switch model.phase {
            case .launching:
                SplashView().transition(.opacity)
            case .signedOut:
                OnboardingView().transition(.opacity)
            case .ready:
                HomeView().transition(.opacity)
                    .overlay {
                        if let server = model.server { EnterpriseWatermark(server: server) }
                    }
                    .overlay(alignment: .top) {
                        if let notice = model.signupNotice {
                            Text(verbatim: notice)
                                .font(.callout)
                                .padding()
                                .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 12))
                                .padding(.horizontal)
                                .task(id: notice) {
                                    UIAccessibility.post(notification: .announcement, argument: notice)
                                    try? await Task.sleep(for: .seconds(5))
                                    if !Task.isCancelled { model.signupNotice = nil }
                                }
                        }
                    }
            }
        }
        .animation(.easeOut(duration: 0.35), value: model.phase)
        // The call screen sits above every conversation: changing the Bot on screen never ends a call.
        .fullScreenCover(item: Binding(get: { model.call }, set: { model.call = $0 }), onDismiss: {
            // Credits changed during the call: the next tap decides from fresh settings.
            model.callSettingsRevision += 1
        }) { call in
            CallView(call: call, onClose: { thread in
                // A DEBUG call to another test server's Bot leaves no thread here; nor does a signed-out account.
                guard let thread, let server = model.server, server === call.server,
                      server.callAgent(call.bot.id) == call.bot.id,
                      model.bots.contains(where: { $0.id == call.bot.id }) else { return }
                Task { await model.session(for: call.bot).openThread(thread) }
            }, onOpenSettings: {
                Task {
                    // After the call screen has gone.
                    try? await Task.sleep(for: .milliseconds(450))
                    callSettingsOpen = true
                }
            })
            .tint(call.bot.accent)
        }
        .sheet(isPresented: $callSettingsOpen, onDismiss: { model.callSettingsRevision += 1 }) {
            if let server = model.server {
                NavigationStack {
                    VoiceCallSettingsView(server: server)
                        .toolbar { ToolbarItem(placement: .confirmationAction) { Button("common.done") { callSettingsOpen = false } } }
                }
            }
        }
        .tint(Palette.text)
        // Files a Bot links to live on its server; open them with this account's access.
        .environment(\.openURL, OpenURLAction { [server = model.server] url in
            guard ServerBackend.isWorkspaceDownload(url) else { return .systemAction }
            guard let server, server.attachments.isActive else { return .discarded }
            Task { await FileOpener.open(url, from: server) }
            return .handled
        })
    }
}

/// Continues the system launch screen: the same art in the same place, then the name fades in.
struct SplashView: View {
    static let artSize: CGFloat = 240
    @State private var shown = false

    var body: some View {
        ZStack {
            Color("LaunchBackground").ignoresSafeArea()
            Image("LaunchArt")
                .resizable()
                .scaledToFit()
                .frame(width: Self.artSize, height: Self.artSize)
                .scaleEffect(shown ? 1.03 : 1)
                .animation(.easeInOut(duration: 1.6).repeatForever(autoreverses: true), value: shown)
            VStack(spacing: 6) {
                Text(verbatim: "Octop Bot")
                    .font(.system(size: 30, weight: .bold, design: .rounded))
                    .foregroundStyle(Palette.text)
                Text("onboarding.tagline")
                    .font(.subheadline)
                    .foregroundStyle(Palette.secondary)
            }
            .offset(y: Self.artSize / 2 + 44)
            .opacity(shown ? 1 : 0)
            .offset(y: shown ? 0 : 8)
            .animation(.easeOut(duration: 0.45).delay(0.1), value: shown)
        }
        // The system launch screen centers its image in the whole screen, not the safe area.
        .ignoresSafeArea()
        .onAppear { shown = true }
        .accessibilityElement(children: .combine)
    }
}

/// Tapping outside the text input being edited closes the keyboard, on every screen and sheet
/// (scrolling a chat already did). The tap still reaches whatever was under it; a tap on the
/// input itself, another input, or the input's own row (the composer's attach and send buttons)
/// keeps the keyboard up.
final class KeyboardDismissal: NSObject, UIGestureRecognizerDelegate {
    static let shared = KeyboardDismissal()
    fileprivate weak var responder: UIResponder?
    /// How far above and below the input a tap still counts as its row.
    private let rowSlack: CGFloat = 24

    func install() {
        NotificationCenter.default.addObserver(
            self, selector: #selector(windowBecameKey(_:)), name: UIWindow.didBecomeKeyNotification, object: nil
        )
    }

    @objc private func windowBecameKey(_ note: Notification) {
        guard let window = note.object as? UIWindow,
              !(window.gestureRecognizers ?? []).contains(where: { $0.delegate === self }) else { return }
        let tap = UITapGestureRecognizer(target: self, action: #selector(tapped(_:)))
        tap.cancelsTouchesInView = false
        tap.delaysTouchesEnded = false
        tap.delegate = self
        window.addGestureRecognizer(tap)
    }

    @objc private func tapped(_ tap: UITapGestureRecognizer) {
        if tap.state == .ended { tap.view?.endEditing(true) }
    }

    /// The view being edited in ``window``, if any.
    private func editing(in window: UIWindow) -> UIView? {
        responder = nil
        UIApplication.shared.sendAction(#selector(UIResponder.octopReportFirstResponder), to: nil, from: nil, for: nil)
        guard let view = responder as? UIView, view is UITextInput, view.window === window else { return nil }
        return view
    }

    func gestureRecognizer(_ gesture: UIGestureRecognizer, shouldReceive touch: UITouch) -> Bool {
        guard let window = gesture.view as? UIWindow, let input = editing(in: window) else { return false }
        var view = touch.view
        while let current = view {
            if current is UITextInput { return false }
            view = current.superview
        }
        let row = input.convert(input.bounds, to: window).insetBy(dx: 0, dy: -rowSlack)
        let y = touch.location(in: window).y
        return y < row.minY || y > row.maxY
    }

    func gestureRecognizer(
        _ gesture: UIGestureRecognizer, shouldRecognizeSimultaneouslyWith other: UIGestureRecognizer
    ) -> Bool { true }
}

private extension UIResponder {
    @objc func octopReportFirstResponder() { KeyboardDismissal.shared.responder = self }
}
