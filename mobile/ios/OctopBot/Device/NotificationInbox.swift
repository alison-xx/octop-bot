import BackgroundTasks
import Foundation
import UserNotifications

/// Scheduled-task notifications from the signed-in server (mobile/PROTOCOL.md → "N. Notifications").
/// The server pushes them through APNs when it holds Octop Bot's key; otherwise (most self-hosted
/// servers) the phone polls `GET /api/me/notifications` in background refreshes. Server mode only.
@MainActor
final class NotificationInbox {
    static let shared = NotificationInbox()
    nonisolated static let taskIdentifier = "cn.lynxce.octopbot.notifications"
    static let backgroundInterval: TimeInterval = 15 * 60
    /// `notifications` returns at most this many per call.
    static let pageSize = 20

    struct Item: Equatable {
        let id: Int
        /// cron, cron_failed or reply.
        var kind = "cron"
        let title: String
        let body: String
        let agentId: String
        let threadId: String
    }

    private var server: ServerBackend?
    private var account: String?
    private let defaults = UserDefaults.standard

    private init() {}

    private static func cursorKey(_ account: String) -> String { "notifications.after." + account }
    private static func pushKey(_ account: String) -> String { "notifications.push." + account }

    /// The app is active with `server` (nil outside server mode): start from now on a new account,
    /// and keep polling in the background unless the server pushes.
    func appActive(_ server: ServerBackend?) async {
        await connect(server)
        guard let server, let account, self.server === server else { return }
        if defaults.object(forKey: Self.cursorKey(account)) == nil { await poll() }
        schedule()
    }

    /// The server answered the push registration: `push` false means it cannot reach this phone.
    func pushRegistered(_ server: ServerBackend, push: Bool) async {
        await connect(server)
        guard let account, self.server === server else { return }
        defaults.set(push, forKey: Self.pushKey(account))
        schedule()
    }

    func signOut() {
        server = nil
        account = nil
        BGTaskScheduler.shared.cancel(taskRequestWithIdentifier: Self.taskIdentifier)
    }

    private func connect(_ server: ServerBackend?) async {
        guard server !== self.server || (server != nil && account == nil) else { return }
        self.server = server
        account = nil
        guard let server, let key = await HealthSync.accountKey(server), self.server === server else { return }
        account = key
    }

    /// Show what arrived since the last poll. The first poll on an account only remembers where "now" is.
    func poll() async {
        guard let server, let account else { return }
        let key = Self.cursorKey(account)
        var after = defaults.object(forKey: key) as? Int
        for _ in 0..<5 {
            guard let json = try? await server.json(.get, "/api/me/notifications", query: ["after": String(after ?? 0)]),
                  self.server === server else { return }
            let (items, latest) = Self.parse(json)
            guard let cursor = after else {
                defaults.set(latest, forKey: key)
                return
            }
            let fresh = items.filter { $0.id > cursor }
            for item in fresh { Self.notify(item) }
            after = fresh.last?.id ?? cursor
            defaults.set(after, forKey: key)
            guard items.count >= Self.pageSize, !fresh.isEmpty else { return }
        }
    }

    nonisolated static func parse(_ json: Any) -> (items: [Item], latest: Int) {
        let body = json as? [String: Any]
        let rows = body?["notifications"] as? [[String: Any]] ?? []
        let items: [Item] = rows.compactMap { row in
            let data = row["data"] as? [String: Any] ?? [:]
            guard let id = (row["id"] as? NSNumber)?.intValue,
                  let body = row["body"] as? String, !body.isEmpty else { return nil }
            return Item(
                id: id,
                kind: row["kind"] as? String ?? "cron",
                title: row["title"] as? String ?? "Octop Bot",
                body: body,
                agentId: data["agent_id"] as? String ?? "",
                threadId: data["thread_id"] as? String ?? ""
            )
        }
        return (items.sorted { $0.id < $1.id }, (body?["latest_id"] as? NSNumber)?.intValue ?? 0)
    }

    /// Tapping it opens that Bot's chat (see `AppDelegate`).
    private static func notify(_ item: Item) {
        let content = UNMutableNotificationContent()
        content.title = item.title
        content.body = item.body
        content.sound = .default
        content.threadIdentifier = item.agentId + ":" + item.threadId
        content.userInfo = ["kind": item.kind, "agent_id": item.agentId, "thread_id": item.threadId]
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: "octop.n.\(item.id)", content: content, trigger: nil))
    }

    // MARK: Background refresh

    /// Call before the app finishes launching.
    nonisolated static func registerBackgroundTask() {
        BGTaskScheduler.shared.register(forTaskWithIdentifier: taskIdentifier, using: .main) { task in
            nonisolated(unsafe) let task = task
            MainActor.assumeIsolated { NotificationInbox.shared.run(task) }
        }
    }

    private func run(_ task: BGTask) {
        let work = Task {
            // A background launch may come before the UI signs in.
            if server == nil { await connect(AppModel.savedServer()) }
            schedule()
            await poll()
        }
        task.expirationHandler = { @Sendable in work.cancel() }
        Task {
            await work.value
            task.setTaskCompleted(success: !work.isCancelled)
        }
    }

    private func schedule() {
        guard let account, !defaults.bool(forKey: Self.pushKey(account)) else {
            BGTaskScheduler.shared.cancel(taskRequestWithIdentifier: Self.taskIdentifier)
            return
        }
        let request = BGAppRefreshTaskRequest(identifier: Self.taskIdentifier)
        request.earliestBeginDate = Date(timeIntervalSinceNow: Self.backgroundInterval)
        try? BGTaskScheduler.shared.submit(request)
    }
}
