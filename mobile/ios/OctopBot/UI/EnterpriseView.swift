import SwiftUI

/// Settings → Enterprise (Octop Bot cloud): the account's enterprise plan, or an invitation to
/// open one. Mirrors the web's `SettingsEnterpriseOffer`, without its link to the website
/// (App Store 3.1.1): iOS only describes the plans.
struct EnterpriseView: View {
    var discovery: EnterpriseDiscovery?

    private static let benefits: [(key: String, symbol: String, color: Color)] = [
        ("configure", "building.2", .blue),
        ("permissions", "point.3.connected.trianglepath.dotted", .purple),
        ("billing", "wallet.bifold", .orange),
        ("handover", "person.2.badge.gearshape", .teal),
    ]

    private var organization: String { discovery?.organizationName ?? "" }

    var body: some View {
        Form {
            if let discovery, !discovery.offer {
                Section {
                    status(
                        symbol: "checkmark.seal.fill", color: .green,
                        title: L("enterprise.active", organization, discovery.planName ?? ""),
                        hint: L("enterprise.activeHint")
                    )
                }
                .accessibilityIdentifier("enterpriseActive")
            } else {
                Section {
                    Text("enterprise.description")
                        .font(.subheadline)
                        .foregroundStyle(Palette.secondary)
                        .listRowBackground(Color.clear)
                        .listRowInsets(EdgeInsets(top: 4, leading: 4, bottom: 4, trailing: 4))
                }
                if let discovery, discovery.isEnterprise {
                    Section {
                        status(
                            symbol: "exclamationmark.triangle.fill", color: .orange,
                            title: L("enterprise.inactive", organization),
                            hint: L(discovery.canManage ? "enterprise.inactiveManager" : "enterprise.inactiveMember")
                        )
                    }
                    .accessibilityIdentifier("enterpriseInactive")
                }
                Section {
                    ForEach(Self.benefits, id: \.key) { benefit in
                        Label {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(verbatim: L("enterprise.benefits.\(benefit.key).title")).font(.body.weight(.semibold))
                                Text(verbatim: L("enterprise.benefits.\(benefit.key).text"))
                                    .font(.footnote)
                                    .foregroundStyle(Palette.secondary)
                            }
                        } icon: {
                            SettingsIcon(symbol: benefit.symbol, color: benefit.color)
                        }
                        .padding(.vertical, 2)
                    }
                }
            }
        }
        .navigationTitle("enterprise.title")
        .navigationBarTitleDisplayMode(.inline)
    }

    private func status(symbol: String, color: Color, title: String, hint: String) -> some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: symbol)
                .font(.title3)
                .foregroundStyle(color)
            VStack(alignment: .leading, spacing: 3) {
                Text(verbatim: title).font(.body.weight(.semibold))
                Text(verbatim: hint).font(.footnote).foregroundStyle(Palette.secondary)
            }
        }
        .padding(.vertical, 4)
    }
}
