import SwiftUI

/// The company's watermark over the app (enterprise space only): the member's name and account with
/// the current time, when the company turned it on. It never takes touches. The switch is read again
/// every few minutes and whenever the app comes back, so an administrator's change reaches open phones.
struct EnterpriseWatermark: View {
    let server: ServerBackend
    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.colorScheme) private var colorScheme
    /// nil until server-info has answered.
    @State private var enterprise: Bool?
    @State private var label: String?

    static let refresh: Duration = .seconds(5 * 60)

    var body: some View {
        // A ZStack, not a Group: an empty Group has no view for the task below to run on.
        ZStack {
            if let label {
                TimelineView(.everyMinute) { context in
                    WatermarkTiles(lines: [label, Self.time.string(from: context.date)], dark: colorScheme == .dark)
                }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .allowsHitTesting(false)
        .accessibilityHidden(true)
        .ignoresSafeArea()
        .task(id: ObjectIdentifier(server)) {
            enterprise = nil
            label = nil
            while !Task.isCancelled {
                await read()
                try? await Task.sleep(for: Self.refresh)
            }
        }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active { Task { await read() } }
        }
    }

    private func read() async {
        if enterprise == nil { enterprise = await server.isEnterpriseSpace() }
        guard enterprise == true else { return }
        // A failed read keeps what is shown: it must not take the watermark away.
        do { label = try await server.enterpriseWatermark() } catch {}
    }

    private static let time: DateFormatter = {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd HH:mm"
        return f
    }()
}

/// The lines, centred and turned -22°, repeated across the view. A tile grows with the text, so a
/// long name is never cut off (the same tile as the web's).
struct WatermarkTiles: View {
    let lines: [String]
    let dark: Bool

    private static let fontSize: CGFloat = 14
    private static let lineHeight: CGFloat = 20
    private static let angle: Double = -22

    var body: some View {
        Canvas { context, size in
            let color = dark ? Color.white.opacity(0.07) : Color.black.opacity(0.06)
            let texts = lines.map { context.resolve(Text(verbatim: $0).font(.system(size: Self.fontSize)).foregroundColor(color)) }
            let textW = max(texts.map { $0.measure(in: CGSize(width: 2000, height: 100)).width }.max() ?? 1, 1)
            let textH = CGFloat(lines.count) * Self.lineHeight
            let rad = abs(Self.angle) * .pi / 180
            let tileW = ceil(textW * cos(rad) + textH * sin(rad) + 80)
            let tileH = ceil(textW * sin(rad) + textH * cos(rad) + 80)
            var y: CGFloat = 0
            while y < size.height {
                var x: CGFloat = 0
                while x < size.width {
                    var tile = context
                    tile.translateBy(x: x + tileW / 2, y: y + tileH / 2)
                    tile.rotate(by: .degrees(Self.angle))
                    for (i, text) in texts.enumerated() {
                        let offset = (CGFloat(i) - CGFloat(texts.count - 1) / 2) * Self.lineHeight
                        tile.draw(text, at: CGPoint(x: 0, y: offset), anchor: .center)
                    }
                    x += tileW
                }
                y += tileH
            }
        }
    }
}
