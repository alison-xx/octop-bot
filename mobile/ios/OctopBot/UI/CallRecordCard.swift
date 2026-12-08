import SwiftUI

/// One finished call in the chat: phone icon, "语音通话", duration (what it cost is under 用量),
/// the voice's portrait, and what was said, folded to two lines.
struct CallRecordCard: View {
    @Environment(AppModel.self) private var model
    let record: VoiceCallRecord
    let bot: BotProfile
    @State private var expanded = false
    @State private var catalog = CallVoiceCatalog.shared

    var body: some View {
        let voice = catalog.voice(record.voice)
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 12) {
                Image(systemName: "phone.fill")
                    .font(.callout.weight(.semibold))
                    .foregroundStyle(.white)
                    .frame(width: 36, height: 36)
                    .background(Color.green, in: Circle())
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text("call.card.title").font(.subheadline.weight(.semibold)).foregroundStyle(Palette.text)
                    Text(verbatim: summary).font(.footnote.monospacedDigit()).foregroundStyle(Palette.secondary)
                }
                Spacer(minLength: 8)
                VoiceAvatarView(voice: voice, url: voice.flatMap { model.server?.callAvatarURL($0) }, size: 36) {
                    CharacterView(look: bot.look, size: 30, seed: bot.id)
                }
                .accessibilityHidden(true)
            }
            if !record.lines.isEmpty {
                Text(transcript)
                    .font(.subheadline)
                    .foregroundStyle(Palette.text)
                    .lineLimit(expanded ? nil : 2)
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
                    .accessibilityIdentifier("callCardTranscript")
                Button {
                    Haptics.tap()
                    withAnimation(.snappy) { expanded.toggle() }
                } label: {
                    Text(expanded ? "call.card.collapse" : "call.card.expand")
                        .font(.footnote.weight(.semibold))
                }
                .buttonStyle(.plain)
                .foregroundStyle(bot.accent)
                .accessibilityIdentifier("callCardExpand")
            }
        }
        .padding(14)
        .frame(maxWidth: 420, alignment: .leading)
        .background(Palette.surface, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 18, style: .continuous).stroke(Palette.hairline, lineWidth: 0.5))
        .frame(maxWidth: .infinity, alignment: .leading)
        .contextMenu {
            if !record.lines.isEmpty {
                Button("common.copy", systemImage: "doc.on.doc") { Clipboard.copy(String(transcript.characters)) }
            }
        }
        .task {
            if let server = model.server { await catalog.load(server) }
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel(Text(verbatim: L("call.card.title") + "，" + CallView.spokenDuration(record.seconds)))
        .accessibilityIdentifier("callCard")
    }

    private var summary: String { CallView.clock(record.seconds) }

    /// "你：…" and "Bot：…", one line each.
    private var transcript: AttributedString {
        var out = AttributedString()
        for (index, line) in record.lines.enumerated() {
            var speaker = AttributedString((line.fromUser ? L("call.caption.you") : bot.name) + L("call.card.colon"))
            speaker.font = .subheadline.weight(.semibold)
            speaker.foregroundColor = line.fromUser ? Palette.secondary : bot.accent
            out += speaker
            out += AttributedString(line.text)
            if index < record.lines.count - 1 { out += AttributedString("\n") }
        }
        return out
    }
}
