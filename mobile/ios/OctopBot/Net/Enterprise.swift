import Foundation

/// The signed-in Lynxce account's enterprise standing (Octop Bot cloud,
/// `GET /api/octop-bot/enterprise/discover`). The iOS page describes the plans and never links
/// to the website (App Store 3.1.1); Android opens the website's `pricing_url`. Both offer to
/// sign in to the company's own space once `instance_status` lets members in.
struct EnterpriseDiscovery: Decodable, Equatable {
    /// Invite the account to open an enterprise plan.
    var offer: Bool
    var isEnterprise: Bool
    var active: Bool
    var canManage: Bool
    var organizationName: String?
    var planName: String?
    /// The company's own space (its dedicated instance), once it has one.
    var instance: EnterpriseInstance?

    enum CodingKeys: String, CodingKey {
        case offer, active
        case isEnterprise = "is_enterprise"
        case canManage = "can_manage"
        case organizationName = "organization_name"
        case planName = "plan_name"
        case instanceURL = "instance_url"
        case instanceStatus = "instance_status"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        offer = try c.decodeIfPresent(Bool.self, forKey: .offer) ?? true
        isEnterprise = try c.decodeIfPresent(Bool.self, forKey: .isEnterprise) ?? false
        active = try c.decodeIfPresent(Bool.self, forKey: .active) ?? false
        canManage = try c.decodeIfPresent(Bool.self, forKey: .canManage) ?? false
        organizationName = try c.decodeIfPresent(String.self, forKey: .organizationName)
        planName = try c.decodeIfPresent(String.self, forKey: .planName)
        let url = (try? c.decodeIfPresent(String.self, forKey: .instanceURL)).flatMap { $0 }.flatMap(URL.init(string:))
        let status = (try? c.decodeIfPresent(String.self, forKey: .instanceStatus)).flatMap { $0 }.flatMap(EnterpriseInstance.Status.init(rawValue:))
        if let url, url.scheme == "https", url.host() != nil, let status {
            instance = EnterpriseInstance(url: url, status: status)
        }
    }
}

/// `discover`'s `instance_url` (https only) and `instance_status`.
struct EnterpriseInstance: Equatable {
    enum Status: String {
        /// Open: sign in now.
        case active
        /// Asleep: the first visit wakes it in about a minute.
        case sleeping
        /// Paused by the company.
        case suspended
        /// Not open to members yet.
        case preparing
    }

    var url: URL
    var status: Status

    var canEnter: Bool { status == .active || status == .sleeping }
}

/// A member's monthly company quota on a hosted company instance (`/api/enterprise/me/quota`).
struct EnterpriseQuota: Equatable {
    var monthly: Double
    var used: Double

    /// nil when the member shares the company credits (`limited: false`) or the body is unusable.
    init?(json: Any?) {
        guard let body = json as? [String: Any], body["limited"] as? Bool == true,
              let monthly = (body["monthly_credits"] as? NSNumber)?.doubleValue
        else { return nil }
        self.monthly = monthly
        used = (body["used_credits"] as? NSNumber)?.doubleValue ?? 0
    }
}

/// What Settings knows about enterprise plans on this server.
enum EnterpriseOffer: Equatable {
    /// Not offered here (self-hosted, phone-only, or the cloud's flag is off).
    case off
    /// Signed in to a company's own space (`server-info.enterprise`): its name, possibly empty, and
    /// the member's monthly quota when Lynxce enforces one.
    case space(String, quota: EnterpriseQuota?)
    /// Offered; nil when the account's standing could not be read (the plain invitation shows).
    case standing(EnterpriseDiscovery?)

    /// The account has an active plan: no invitation, status only.
    var isActive: Bool {
        if case .standing(let d?) = self { return !d.offer }
        return false
    }
}

extension ServerBackend {
    /// A company's own space (`server-info.enterprise`, named by `/api/enterprise/me`); otherwise
    /// `server-info.capabilities.enterprise_offer`, then the account's standing.
    func enterpriseOffer() async -> EnterpriseOffer {
        guard let info = try? await json(.get, "/api/octop-bot/server-info") as? [String: Any] else { return .off }
        if info["enterprise"] as? Bool == true {
            let me = try? await json(.get, "/api/enterprise/me") as? [String: Any]
            let name = (me?["organization_name"] as? String ?? "").trimmingCharacters(in: .whitespaces)
            // A private deployment has no Lynxce, so no member quota (web: the account menu's `company`).
            let capabilities = info["capabilities"] as? [String: Any]
            guard capabilities?["enterprise_license"] as? Bool != true else { return .space(name, quota: nil) }
            let quota = try? await json(.get, "/api/enterprise/me/quota")
            return .space(name, quota: EnterpriseQuota(json: quota))
        }
        guard isCloud,
              let capabilities = info["capabilities"] as? [String: Any],
              capabilities["enterprise_offer"] as? Bool == true
        else { return .off }
        guard let data = try? await raw(.get, "/api/octop-bot/enterprise/discover") else { return .standing(nil) }
        return .standing(try? JSONDecoder().decode(EnterpriseDiscovery.self, from: data))
    }
}

extension ServerBackend {
    /// Whether this server is a company's own space (`server-info.enterprise`); nil when unreadable.
    func isEnterpriseSpace() async -> Bool? {
        guard let info = try? await json(.get, "/api/octop-bot/server-info") as? [String: Any] else { return nil }
        return info["enterprise"] as? Bool == true
    }

    /// The company watermark's「姓名 · 账号」when the company turned it on (`/api/enterprise/me`), nil
    /// when off. Throws when it could not be read: the caller keeps what it shows.
    func enterpriseWatermark() async throws -> String? {
        let me = try await json(.get, "/api/enterprise/me") as? [String: Any]
        guard me?["watermark"] as? Bool == true else { return nil }
        let label = (me?["watermark_label"] as? String ?? "").trimmingCharacters(in: .whitespaces)
        return label.isEmpty ? nil : label
    }
}
