import ActivityKit
import AppIntents
import SwiftUI
import WidgetKit

@main
struct CallActivityBundle: WidgetBundle {
    var body: some Widget { CallActivityWidget() }
}

/// A voice call with a Bot on the lock screen and in the Dynamic Island: name, timer, status, hang up.
struct CallActivityWidget: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: CallActivityAttributes.self) { context in
            LockScreenCall(context: context)
                .activityBackgroundTint(Color.black.opacity(0.82))
                .activitySystemActionForegroundColor(.white)
        } dynamicIsland: { context in
            let accent = Color(hex: context.attributes.accentHex)
            return DynamicIsland {
                DynamicIslandExpandedRegion(.leading) {
                    Label {
                        Text(context.attributes.botName).lineLimit(1)
                    } icon: {
                        Image(systemName: "phone.fill").foregroundStyle(accent)
                    }
                    .font(.headline)
                    .padding(.leading, 4)
                }
                DynamicIslandExpandedRegion(.trailing) {
                    CallTimer(start: context.state.startedAt)
                        .font(.headline.monospacedDigit())
                        .padding(.trailing, 4)
                }
                DynamicIslandExpandedRegion(.bottom) {
                    HStack {
                        StatusLine(state: context.state)
                        Spacer()
                        HangUpButton(label: context.attributes.hangUpLabel)
                    }
                    .padding(.horizontal, 4)
                }
            } compactLeading: {
                Image(systemName: "phone.fill").foregroundStyle(accent)
            } compactTrailing: {
                CallTimer(start: context.state.startedAt)
                    .font(.caption.monospacedDigit())
                    .frame(maxWidth: 44)
                    .foregroundStyle(accent)
            } minimal: {
                Image(systemName: "phone.fill").foregroundStyle(accent)
            }
            .keylineTint(accent)
        }
    }
}

private struct LockScreenCall: View {
    let context: ActivityViewContext<CallActivityAttributes>

    var body: some View {
        let accent = Color(hex: context.attributes.accentHex)
        HStack(spacing: 12) {
            Image(systemName: "phone.fill")
                .font(.title3)
                .foregroundStyle(.white)
                .frame(width: 44, height: 44)
                .background(accent, in: Circle())
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 6) {
                    Text(context.attributes.botName).font(.headline).lineLimit(1)
                    CallTimer(start: context.state.startedAt)
                        .font(.headline.monospacedDigit())
                        .foregroundStyle(.white.opacity(0.7))
                }
                StatusLine(state: context.state)
            }
            .foregroundStyle(.white)
            Spacer(minLength: 8)
            HangUpButton(label: context.attributes.hangUpLabel)
        }
        .padding(16)
    }
}

private struct StatusLine: View {
    let state: CallActivityAttributes.ContentState

    var body: some View {
        HStack(spacing: 4) {
            if state.muted { Image(systemName: "mic.slash.fill") }
            Text(state.status).lineLimit(1)
        }
        .font(.subheadline)
        .foregroundStyle(.white.opacity(0.7))
    }
}

private struct CallTimer: View {
    let start: Date

    var body: some View {
        Text(timerInterval: start...Date.distantFuture, countsDown: false, showsHours: false)
            .multilineTextAlignment(.trailing)
    }
}

private struct HangUpButton: View {
    let label: String

    var body: some View {
        Button(intent: HangUpCallIntent()) {
            Image(systemName: "phone.down.fill")
                .font(.title3)
                .foregroundStyle(.white)
                .frame(width: 44, height: 44)
                .background(Color.red, in: Circle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(Text(label))
    }
}

private extension Color {
    init(hex: String) {
        let value = UInt32(hex.trimmingCharacters(in: CharacterSet(charactersIn: "#")), radix: 16) ?? 0x19C37D
        self.init(
            red: Double((value >> 16) & 0xFF) / 255,
            green: Double((value >> 8) & 0xFF) / 255,
            blue: Double(value & 0xFF) / 255
        )
    }
}
