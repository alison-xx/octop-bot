import AVFoundation
import SwiftUI

/// 通话音色: the account default (Settings) or one Bot's voice (Bot editor). Picking saves at once and
/// applies from the next call; ▶ plays the voice's sample.
struct CallVoicePicker: View {
    let server: ServerBackend
    /// A Bot's own voice; nil edits the account default.
    var agent: String? = nil
    @State private var list: CallVoiceList?
    /// The chosen voice; nil = the Bot follows the account default.
    @State private var selected: String?
    @State private var error: String?
    @State private var saving = false
    @State private var player = VoicePreviewPlayer()

    var body: some View {
        List {
            if let list {
                if agent != nil {
                    Section {
                        row(title: L("call.voice.followDefault"), detail: list.voices.first { $0.id == list.defaultVoice }.map(Self.detail),
                            selected: selected == nil, voice: nil)
                    }
                }
                Section {
                    ForEach(list.voices) { voice in
                        row(title: voice.name, detail: Self.detail(voice), selected: selected == voice.id, voice: voice)
                    }
                } footer: {
                    Text("call.voice.footer")
                }
            } else if error == nil {
                ProgressView().frame(maxWidth: .infinity)
            }
            if let error {
                Section { Text(error).foregroundStyle(.red) }
            }
        }
        .navigationTitle("call.voice")
        .navigationBarTitleDisplayMode(.inline)
        .task { await load() }
        .onDisappear { player.stop() }
    }

    static func detail(_ voice: CallVoice) -> String {
        let gender = voice.gender == "male" ? L("call.voice.male") : voice.gender == "female" ? L("call.voice.female") : ""
        return [voice.style, gender].filter { !$0.isEmpty }.joined(separator: " · ")
    }

    private func row(title: String, detail: String?, selected: Bool, voice: CallVoice?) -> some View {
        HStack(spacing: 12) {
            Button { pick(voice?.id) } label: {
                HStack(spacing: 12) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(verbatim: title).foregroundStyle(Palette.text)
                        if let detail, !detail.isEmpty {
                            Text(verbatim: detail).font(.footnote).foregroundStyle(Palette.secondary)
                        }
                    }
                    Spacer(minLength: 8)
                    if selected {
                        Image(systemName: "checkmark").font(.body.weight(.semibold)).foregroundStyle(.green)
                    }
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .disabled(saving)
            .accessibilityAddTraits(selected ? .isSelected : [])
            if let voice {
                Button {
                    Haptics.tap()
                    player.toggle(voice.id) { try await server.callVoicePreview(voice.id) }
                } label: {
                    Image(systemName: player.playing == voice.id ? "stop.circle.fill" : "play.circle.fill")
                        .font(.title2)
                        .foregroundStyle(.green)
                        .contentTransition(.symbolEffect(.replace))
                }
                .buttonStyle(.plain)
                .accessibilityLabel(Text(player.playing == voice.id ? "call.voice.stop" : "call.voice.play"))
            }
        }
        .padding(.vertical, 2)
    }

    private func load() async {
        do {
            let voices = try await server.callVoices()
            if let agent {
                let settings = try await server.callSettings(agent: agent)
                selected = settings.voiceIsDefault ? nil : settings.voice
            } else {
                selected = voices.defaultVoice
            }
            list = voices
            error = nil
        } catch {
            self.error = error.localizedDescription
        }
    }

    private func pick(_ voice: String?) {
        guard voice != selected, agent != nil || voice != nil else { return }
        Haptics.tap()
        let previous = selected
        selected = voice
        saving = true
        Task {
            defer { saving = false }
            do {
                if let agent {
                    _ = try await server.setCallVoice(voice, agent: agent)
                } else if let voice {
                    try await server.setDefaultCallVoice(voice)
                    list?.defaultVoice = voice
                }
                error = nil
            } catch {
                selected = previous
                self.error = error.localizedDescription
            }
        }
    }
}

/// Plays one voice sample at a time.
@Observable
final class VoicePreviewPlayer {
    private(set) var playing: String?
    private var player: AVAudioPlayer?
    private var job: Task<Void, Never>?

    func toggle(_ id: String, file: @escaping () async throws -> URL) {
        let wasPlaying = playing == id
        stop()
        guard !wasPlaying else { return }
        playing = id
        job = Task {
            defer { if !Task.isCancelled { playing = nil } }
            guard let url = try? await file(), !Task.isCancelled,
                  let player = try? AVAudioPlayer(contentsOf: url) else { return }
            try? AVAudioSession.sharedInstance().setCategory(.playback, mode: .default)
            try? AVAudioSession.sharedInstance().setActive(true)
            self.player = player
            player.play()
            while player.isPlaying, !Task.isCancelled { try? await Task.sleep(for: .milliseconds(120)) }
        }
    }

    func stop() {
        job?.cancel()
        job = nil
        player?.stop()
        player = nil
        playing = nil
    }
}
