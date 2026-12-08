import Foundation

/// The signed-in Lynxce account's enterprise standing (Octop Bot cloud,
/// `GET /api/octop-bot/enterprise/discover`). The iOS page describes the plans and never links
/// to the website (App Store 3.1.1); Android opens the website's `pricing_url`.
struct EnterpriseDiscovery: Decodable, Equatable {
    /// Invite the account to open an enterprise plan.
    var offer: Bool
    var isEnterprise: Bool
    var active: Bool
    var canManage: Bool
    var organizationName: String?
    var planName: String?

    enum CodingKeys: String, CodingKey {
        case offer, active
        case isEnterprise = "is_enterprise"
        case canManage = "can_manage"
        case organizationName = "organization_name"
        case planName = "plan_name"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        offer = try c.decodeIfPresent(Bool.self, forKey: .offer) ?? true
        isEnterprise = try c.decodeIfPresent(Bool.self, forKey: .isEnterprise) ?? false
        active = try c.decodeIfPresent(Bool.self, forKey: .active) ?? false
        canManage = try c.decodeIfPresent(Bool.self, forKey: .canManage) ?? false
        organizationName = try c.decodeIfPresent(String.self, forKey: .organizationName)
        planName = try c.decodeIfPresent(String.self, forKey: .planName)
    }
}

/// What Settings knows about enterprise plans on this server.
enum EnterpriseOffer: Equatable {
    /// Not offered here (self-hosted, phone-only, or the cloud's flag is off).
    case off
    /// Offered; nil when the account's standing could not be read (the plain invitation shows).
    case standing(EnterpriseDiscovery?)

    /// The account has an active plan: no invitation, status only.
    var isActive: Bool {
        if case .standing(let d?) = self { return !d.offer }
        return false
    }
}

extension ServerBackend {
    /// `server-info.capabilities.enterprise_offer`, then the account's standing.
    func enterpriseOffer() async -> EnterpriseOffer {
        guard isCloud,
              let info = try? await json(.get, "/api/octop-bot/server-info") as? [String: Any],
              let capabilities = info["capabilities"] as? [String: Any],
              capabilities["enterprise_offer"] as? Bool == true
        else { return .off }
        guard let data = try? await raw(.get, "/api/octop-bot/enterprise/discover") else { return .standing(nil) }
        return .standing(try? JSONDecoder().decode(EnterpriseDiscovery.self, from: data))
    }
}
