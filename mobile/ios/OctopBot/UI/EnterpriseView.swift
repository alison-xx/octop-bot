import SwiftUI

/// Settings → Enterprise (Octop Bot cloud): the account's enterprise plan, or an invitation to
/// open one. Mirrors the web's `SettingsEnterpriseOffer`, without its link to the website
/// (App Store 3.1.1): iOS only describes the plans. Once the company's own space lets members in,
/// [enter] signs this phone in to it (web: opens it in a new tab).
struct EnterpriseView: View {
    var discovery: EnterpriseDiscovery?
    /// Leave the personal space and sign in at the company's address.
    var enter: (URL) -> Void = { _ in }
    @State private var confirmEnter = false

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
                        hint: discovery.instance == nil ? L("enterprise.activeHint") : nil
                    )
                }
                .accessibilityIdentifier("enterpriseActive")
                instanceSection(discovery)
            } else {
                Section {
                    Text("enterprise.description")
                        .font(.subheadline)
                        .foregroundStyle(Palette.secondary)
                        .listRowBackground(Color.clear)
                        .listRowInsets(EdgeInsets(top: 4, leading: 4, bottom: 4, trailing: 4))
                }
                if let discovery { instanceSection(discovery) }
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
        .confirmationDialog("enterprise.instance.confirm", isPresented: $confirmEnter, titleVisibility: .visible) {
            if let url = discovery?.instance?.url {
                Button("enterprise.instance.open") { enter(url) }
            }
            Button("common.cancel", role: .cancel) {}
        } message: {
            Text("enterprise.instance.confirm.message")
        }
    }

    /// The company's own space: a way in, or why not yet.
    @ViewBuilder
    private func instanceSection(_ discovery: EnterpriseDiscovery) -> some View {
        if let instance = discovery.instance {
            Section {
                if instance.canEnter {
                    Button {
                        confirmEnter = true
                    } label: {
                        Label("enterprise.instance.open", systemImage: "arrow.right.circle.fill")
                            .font(.body.weight(.semibold))
                    }
                    .accessibilityIdentifier("enterpriseEnter")
                }
            } footer: {
                Text(verbatim: L("enterprise.instance.\(instance.status.rawValue)"))
            }
            .accessibilityIdentifier("enterpriseInstance")
        }
    }

    private func status(symbol: String, color: Color, title: String, hint: String?) -> some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: symbol)
                .font(.title3)
                .foregroundStyle(color)
            VStack(alignment: .leading, spacing: 3) {
                Text(verbatim: title).font(.body.weight(.semibold))
                if let hint {
                    Text(verbatim: hint).font(.footnote).foregroundStyle(Palette.secondary)
                }
            }
        }
        .padding(.vertical, 4)
    }
}
