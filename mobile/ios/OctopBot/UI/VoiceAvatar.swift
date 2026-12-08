import Observation
import SwiftUI
import UIKit

/// The call voices of the signed-in server, loaded once and shared by the call screen, the pickers and
/// the call cards in chats.
@Observable
final class CallVoiceCatalog {
    static let shared = CallVoiceCatalog()

    private(set) var list: CallVoiceList?
    private var loadedFrom: URL?
    private var loading: Task<Void, Never>?

    func voice(_ id: String?) -> CallVoice? {
        guard let id else { return nil }
        return list?.voices.first { $0.id == id }
    }

    /// Loads the voices unless this server's are already here.
    func load(_ server: ServerBackend, force: Bool = false) async {
        if !force, loadedFrom == server.callBaseURL, list != nil { return }
        if let loading { return await loading.value }
        let job = Task {
            if let voices = try? await server.callVoices() {
                list = voices
                loadedFrom = server.callBaseURL
            }
        }
        loading = job
        await job.value
        loading = nil
    }

    func update(_ list: CallVoiceList, from server: ServerBackend) {
        self.list = list
        loadedFrom = server.callBaseURL
    }
}

/// Voice portraits, cached in memory and in Caches under their URL. The server versions the URL
/// (`…/longanqian_v3.1.webp?v=4cd9d901af`), so a redrawn portrait is a new entry.
nonisolated final class VoiceAvatarCache: @unchecked Sendable {
    static let shared = VoiceAvatarCache()

    private let memory = NSCache<NSString, UIImage>()
    private let folder = URL.cachesDirectory.appending(path: "voice-avatars", directoryHint: .isDirectory)

    func cached(_ url: URL) -> UIImage? {
        let key = Self.key(url)
        if let image = memory.object(forKey: key as NSString) { return image }
        guard let data = try? Data(contentsOf: folder.appending(path: key)), let image = UIImage(data: data) else { return nil }
        memory.setObject(image, forKey: key as NSString)
        return image
    }

    func load(_ url: URL) async -> UIImage? {
        if let image = cached(url) { return image }
        guard let (data, response) = try? await HTTP.session.data(from: url),
              ((response as? HTTPURLResponse)?.statusCode ?? 200) < 400,
              let image = UIImage(data: data) else { return nil }
        let key = Self.key(url)
        memory.setObject(image, forKey: key as NSString)
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        try? data.write(to: folder.appending(path: key), options: .atomic)
        return image
    }

    /// `longanqian_v3.1.webp?v=4cd9d901af` → `longanqian_v3.1-4cd9d901af.webp`.
    static func key(_ url: URL) -> String {
        let name = url.deletingPathExtension().lastPathComponent
        let version = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems?
            .first { $0.name == "v" }?.value
        let safe = { (text: String) in String(text.map { $0.isLetter || $0.isNumber || $0 == "." || $0 == "_" ? $0 : "-" }) }
        return safe(name) + (version.map { "-" + safe($0) } ?? "") + "." + (url.pathExtension.isEmpty ? "img" : safe(url.pathExtension))
    }
}

/// A voice's round portrait; `fallback` (the Bot's own avatar) shows while it loads and if it fails.
struct VoiceAvatarView<Fallback: View>: View {
    let voice: CallVoice?
    let url: URL?
    var size: CGFloat
    /// Set to whether the portrait (not the fallback) is showing.
    var loaded: Binding<Bool>? = nil
    @ViewBuilder var fallback: () -> Fallback
    @State private var image: UIImage?

    var body: some View {
        ZStack {
            if let image {
                Image(uiImage: image)
                    .resizable()
                    .scaledToFill()
                    .frame(width: size, height: size)
                    .clipShape(Circle())
                    .transition(.opacity)
            } else {
                fallback()
            }
        }
        .frame(width: size, height: size)
        .animation(.easeOut(duration: 0.2), value: image != nil)
        .onChange(of: image != nil, initial: true) { _, showing in loaded?.wrappedValue = showing }
        .task(id: voice == nil ? nil : url) {
            guard voice != nil, let url else {
                image = nil
                return
            }
            image = VoiceAvatarCache.shared.cached(url)
            if image == nil { image = await VoiceAvatarCache.shared.load(url) }
        }
        .accessibilityHidden(true)
    }
}
