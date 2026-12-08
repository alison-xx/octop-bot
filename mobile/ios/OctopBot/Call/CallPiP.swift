import AVFoundation
import AVKit
import CoreMedia
import SwiftUI
import UIKit

/// The call's floating window: Picture in Picture fed by an `AVSampleBufferDisplayLayer` we draw into
/// (voice portrait, who is talking, the timer). It starts by itself when the app leaves the foreground
/// during a call; its restore button brings the call screen back.
///
/// No camera is used, so neither `AVPictureInPictureVideoCallViewController` nor the multitasking
/// camera entitlement is needed; the `audio` background mode covers Picture in Picture.
@Observable
final class CallPiP: NSObject {
    /// The inline layer the window grows from; it sits behind the call screen's portrait.
    let sourceView = CallPiPSourceView()
    private(set) var floating = false

    private weak var call: CallSession?
    private var controller: AVPictureInPictureController?
    private var pump: Task<Void, Never>?
    private var activeObserver: NSObjectProtocol?
    private var avatarURL: URL?
    private var avatar: UIImage?
    private var badge: UIImage?
    private var pool: CVPixelBufferPool?
    private var format: CMVideoFormatDescription?
    private var endedAt: Date?

    static let pixelSize = CGSize(width: 360, height: 480)

    /// Called once the call screen is up.
    func attach(_ call: CallSession) {
        guard self.call == nil, AVPictureInPictureController.isPictureInPictureSupported() else { return }
        self.call = call
        badge = Self.snapshot(CharacterView(look: call.bot.look, size: 40, seed: call.bot.id), size: 40)
        let source = AVPictureInPictureController.ContentSource(sampleBufferDisplayLayer: sourceView.displayLayer, playbackDelegate: self)
        let controller = AVPictureInPictureController(contentSource: source)
        controller.delegate = self
        controller.requiresLinearPlayback = true
        self.controller = controller
        update()
        activeObserver = NotificationCenter.default.addObserver(forName: UIApplication.didBecomeActiveNotification, object: nil, queue: .main) { [weak self] _ in
            // Back in the app (not through the restore button): the call screen is right there.
            MainActor.assumeIsolated { self?.controller?.stopPictureInPicture() }
        }
        pump = Task { [weak self] in
            while !Task.isCancelled, let self {
                let rate = self.render()
                try? await Task.sleep(for: .milliseconds(1000 / rate))
            }
        }
    }

    /// The portrait of the call's voice, from the versioned `avatar` URL.
    func setAvatar(_ url: URL?) {
        guard url != avatarURL else { return }
        avatarURL = url
        avatar = url.flatMap(VoiceAvatarCache.shared.cached)
        guard let url, avatar == nil else { return }
        Task {
            let image = await VoiceAvatarCache.shared.load(url)
            if avatarURL == url { avatar = image }
        }
    }

    /// Follows the call and the setting: only a connected call floats away.
    func update() {
        guard let controller, let call else { return }
        controller.canStartPictureInPictureAutomaticallyFromInline = CallTile.enabled && call.phase == .live
    }

    func detach() {
        pump?.cancel()
        pump = nil
        if let activeObserver { NotificationCenter.default.removeObserver(activeObserver) }
        activeObserver = nil
        controller?.stopPictureInPicture()
        controller = nil
        sourceView.displayLayer.sampleBufferRenderer.flush(removingDisplayedImage: true, completionHandler: nil)
    }

    // MARK: Frames

    /// Draws one frame and returns the frame rate to keep.
    private func render() -> Int {
        guard let call else { return 1 }
        let mode = CallTile.mode(phase: call.phase, state: call.state, muted: call.muted,
                                 upstreamReconnecting: call.upstreamReconnecting, audioInterrupted: call.audioInterrupted)
        if mode == .ended {
            // "通话已结束" for a moment, then the window goes.
            if endedAt == nil { endedAt = Date() }
            if floating, let endedAt, Date().timeIntervalSince(endedAt) > 1.6 { controller?.stopPictureInPicture() }
        }
        let seconds = call.ending?.seconds ?? call.startedAt.map { Date().timeIntervalSince($0) } ?? 0
        let tile = CallTileDrawing(
            mode: mode,
            level: CGFloat(call.level),
            accent: UIColor(call.bot.accent),
            avatar: avatar,
            badge: badge,
            clock: call.phase == .connecting ? "" : CallView.clock(seconds),
            status: call.statusText,
            working: call.working ? L("call.pip.working") : nil,
            time: Date().timeIntervalSinceReferenceDate
        )
        if let buffer = sampleBuffer(tile) {
            let renderer = sourceView.displayLayer.sampleBufferRenderer
            if renderer.status == .failed || renderer.requiresFlushToResumeDecoding { renderer.flush() }
            renderer.enqueue(buffer)
        }
        return CallTile.frameRate(floating: floating, mode: mode)
    }

    private func sampleBuffer(_ tile: CallTileDrawing) -> CMSampleBuffer? {
        let size = Self.pixelSize
        if pool == nil {
            let attributes: [String: Any] = [
                kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA,
                kCVPixelBufferWidthKey as String: Int(size.width),
                kCVPixelBufferHeightKey as String: Int(size.height),
                kCVPixelBufferIOSurfacePropertiesKey as String: [String: Any](),
                kCVPixelBufferCGBitmapContextCompatibilityKey as String: true,
            ]
            CVPixelBufferPoolCreate(nil, nil, attributes as CFDictionary, &pool)
        }
        guard let pool else { return nil }
        var pixels: CVPixelBuffer?
        guard CVPixelBufferPoolCreatePixelBuffer(nil, pool, &pixels) == kCVReturnSuccess, let pixels else { return nil }
        CVPixelBufferLockBaseAddress(pixels, [])
        if let context = CGContext(
            data: CVPixelBufferGetBaseAddress(pixels), width: Int(size.width), height: Int(size.height),
            bitsPerComponent: 8, bytesPerRow: CVPixelBufferGetBytesPerRow(pixels),
            space: CGColorSpace(name: CGColorSpace.sRGB)!,
            bitmapInfo: CGImageAlphaInfo.premultipliedFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue
        ) {
            // UIKit drawing: origin at the top left, in points of a 180 × 240 tile.
            context.translateBy(x: 0, y: size.height)
            context.scaleBy(x: size.width / CallTileDrawing.size.width, y: -size.height / CallTileDrawing.size.height)
            UIGraphicsPushContext(context)
            tile.draw(in: context)
            UIGraphicsPopContext()
        }
        CVPixelBufferUnlockBaseAddress(pixels, [])

        if format == nil {
            CMVideoFormatDescriptionCreateForImageBuffer(allocator: nil, imageBuffer: pixels, formatDescriptionOut: &format)
        }
        guard let format else { return nil }
        var timing = CMSampleTimingInfo(duration: .invalid, presentationTimeStamp: CMClockGetTime(CMClockGetHostTimeClock()), decodeTimeStamp: .invalid)
        var buffer: CMSampleBuffer?
        CMSampleBufferCreateReadyWithImageBuffer(allocator: nil, imageBuffer: pixels, formatDescription: format, sampleTiming: &timing, sampleBufferOut: &buffer)
        if let buffer, let attachments = CMSampleBufferGetSampleAttachmentsArray(buffer, createIfNecessary: true) as? [NSMutableDictionary] {
            attachments.first?[kCMSampleAttachmentKey_DisplayImmediately] = true
        }
        return buffer
    }

    private static func snapshot(_ view: some View, size: CGFloat) -> UIImage? {
        let renderer = ImageRenderer(content: view.frame(width: size, height: size))
        renderer.scale = 3
        return renderer.uiImage
    }
}

extension CallPiP: AVPictureInPictureControllerDelegate {
    nonisolated func pictureInPictureControllerDidStartPictureInPicture(_ controller: AVPictureInPictureController) {
        MainActor.assumeIsolated { floating = true }
    }

    nonisolated func pictureInPictureControllerDidStopPictureInPicture(_ controller: AVPictureInPictureController) {
        MainActor.assumeIsolated { floating = false }
    }

    /// The restore button: the call screen never went away, so the app just comes back to it.
    nonisolated func pictureInPictureController(
        _ controller: AVPictureInPictureController,
        restoreUserInterfaceForPictureInPictureStopWithCompletionHandler completionHandler: @escaping (Bool) -> Void
    ) {
        completionHandler(true)
    }
}

extension CallPiP: AVPictureInPictureSampleBufferPlaybackDelegate {
    // A live call: no pausing, no seeking.
    nonisolated func pictureInPictureController(_ controller: AVPictureInPictureController, setPlaying playing: Bool) {}

    nonisolated func pictureInPictureControllerTimeRangeForPlayback(_ controller: AVPictureInPictureController) -> CMTimeRange {
        CMTimeRange(start: .negativeInfinity, duration: .positiveInfinity)
    }

    nonisolated func pictureInPictureControllerIsPlaybackPaused(_ controller: AVPictureInPictureController) -> Bool { false }

    nonisolated func pictureInPictureController(_ controller: AVPictureInPictureController, didTransitionToRenderSize newRenderSize: CMVideoDimensions) {}

    nonisolated func pictureInPictureController(_ controller: AVPictureInPictureController, skipByInterval skipInterval: CMTime, completion completionHandler: @escaping () -> Void) {
        completionHandler()
    }
}

/// Hosts the display layer the window starts from.
final class CallPiPSourceView: UIView {
    override class var layerClass: AnyClass { AVSampleBufferDisplayLayer.self }

    var displayLayer: AVSampleBufferDisplayLayer { layer as! AVSampleBufferDisplayLayer }

    override init(frame: CGRect) {
        super.init(frame: frame)
        displayLayer.videoGravity = .resizeAspect
        isUserInteractionEnabled = false
        accessibilityElementsHidden = true
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) is not used") }
}

/// Hosts the one shared source view. Each placement gets its own container and takes the source view over,
/// so a rotation that builds the new layout before tearing down the old one can't leave it detached.
struct CallPiPSource: UIViewRepresentable {
    let pip: CallPiP

    func makeUIView(context: Context) -> UIView {
        let container = UIView()
        container.isUserInteractionEnabled = false
        adopt(into: container)
        return container
    }

    func updateUIView(_ container: UIView, context: Context) { adopt(into: container) }

    private func adopt(into container: UIView) {
        let source = pip.sourceView
        guard source.superview !== container else { return }
        source.removeFromSuperview()
        source.frame = container.bounds
        source.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        container.addSubview(source)
    }
}

/// One frame of the floating window, in points of a 180 × 240 tile.
struct CallTileDrawing {
    static let size = CGSize(width: 180, height: 240)

    var mode: CallTile.Mode
    var level: CGFloat
    var accent: UIColor
    var avatar: UIImage?
    var badge: UIImage?
    var clock: String
    var status: String
    /// "执行中", or nil.
    var working: String?
    var time: TimeInterval

    func draw(in context: CGContext) {
        let size = Self.size
        // Dark, tinted by the Bot's colour: readable over any app.
        let top = accent.mixed(with: .black, by: 0.55).cgColor
        let bottom = UIColor(white: 0.07, alpha: 1).cgColor
        if let gradient = CGGradient(colorsSpace: CGColorSpace(name: CGColorSpace.sRGB), colors: [top, bottom] as CFArray, locations: [0, 1]) {
            context.drawLinearGradient(gradient, start: .zero, end: CGPoint(x: 0, y: size.height), options: [])
        }

        let center = CGPoint(x: size.width / 2, y: 98)
        let radius: CGFloat = 46
        drawRings(context, center: center, radius: radius)

        // The portrait (or the Bot's own character), the Bot as a badge.
        let rect = CGRect(x: center.x - radius, y: center.y - radius, width: radius * 2, height: radius * 2)
        context.saveGState()
        UIBezierPath(ovalIn: rect).addClip()
        if let avatar {
            avatar.draw(in: Self.fill(avatar.size, into: rect))
        } else {
            accent.withAlphaComponent(0.3).setFill()
            UIRectFill(rect)
            badge?.draw(in: rect.insetBy(dx: radius * 0.25, dy: radius * 0.25))
        }
        context.restoreGState()
        if mode == .connecting || mode == .reconnecting || mode == .ended {
            UIColor.black.withAlphaComponent(0.35).setFill()
            UIBezierPath(ovalIn: rect).fill()
        }
        if avatar != nil, let badge {
            let small = CGRect(x: rect.maxX - 26, y: rect.maxY - 26, width: 26, height: 26)
            UIColor.white.setFill()
            UIBezierPath(ovalIn: small).fill()
            badge.draw(in: small.insetBy(dx: 3, dy: 3))
        }
        if mode == .muted {
            let small = CGRect(x: rect.minX, y: rect.maxY - 26, width: 26, height: 26)
            UIColor.systemRed.setFill()
            UIBezierPath(ovalIn: small).fill()
            Self.symbol("mic.slash.fill", size: 12)?.draw(in: small.insetBy(dx: 6, dy: 6))
        }

        Self.text(clock, font: .monospacedDigitSystemFont(ofSize: 26, weight: .semibold), color: .white, centeredAt: CGPoint(x: center.x, y: 176))
        Self.text(status, font: .systemFont(ofSize: 13, weight: .medium), color: UIColor.white.withAlphaComponent(0.78), centeredAt: CGPoint(x: center.x, y: 206))

        if let working {
            let font = UIFont.systemFont(ofSize: 11, weight: .semibold)
            let label = NSAttributedString(string: working, attributes: [.font: font, .foregroundColor: UIColor.white])
            let width = label.size().width + 24
            let pill = CGRect(x: 8, y: 8, width: width, height: 20)
            accent.setFill()
            UIBezierPath(roundedRect: pill, cornerRadius: 10).fill()
            let pulse = 0.55 + 0.45 * (sin(time * 4) + 1) / 2
            UIColor.white.withAlphaComponent(pulse).setFill()
            UIBezierPath(ovalIn: CGRect(x: pill.minX + 8, y: pill.midY - 3, width: 6, height: 6)).fill()
            label.draw(at: CGPoint(x: pill.minX + 18, y: pill.midY - label.size().height / 2))
        }
    }

    /// The call screen's rings, simplified: who is talking, at a glance.
    private func drawRings(_ context: CGContext, center: CGPoint, radius: CGFloat) {
        func circle(_ r: CGFloat) -> UIBezierPath {
            UIBezierPath(ovalIn: CGRect(x: center.x - r, y: center.y - r, width: r * 2, height: r * 2))
        }
        switch mode {
        case .connecting, .reconnecting:
            for index in 0..<3 {
                let progress = CGFloat(((time / 1.8) + Double(index) / 3).truncatingRemainder(dividingBy: 1))
                let ring = circle(radius * (1.02 + 0.4 * progress))
                ring.lineWidth = 2
                accent.withAlphaComponent((1 - progress) * 0.7).setStroke()
                ring.stroke()
            }
        case .ended, .paused, .muted:
            let ring = circle(radius * 1.06)
            ring.lineWidth = 2
            ring.setLineDash([4, 6], count: 2, phase: 0)
            UIColor.white.withAlphaComponent(0.3).setStroke()
            ring.stroke()
        case .listening:
            let breath = CGFloat((sin(time * 2.2) + 1) / 2)
            let r = radius * (1.08 + 0.04 * breath + 0.1 * level)
            accent.withAlphaComponent(0.16 + 0.08 * breath).setFill()
            circle(r).fill()
        case .hearing:
            let r = radius * (1.08 + 0.26 * level)
            accent.withAlphaComponent(0.22 + 0.2 * level).setFill()
            circle(r).fill()
            let ring = circle(r)
            ring.lineWidth = 2 + 3 * level
            accent.setStroke()
            ring.stroke()
        case .thinking:
            let start = CGFloat(time * 3.2)
            for (offset, alpha) in [(CGFloat(0), CGFloat(1)), (.pi, 0.4)] {
                let arc = UIBezierPath(arcCenter: center, radius: radius * 1.14, startAngle: start + offset, endAngle: start + offset + 1.6, clockwise: true)
                arc.lineWidth = 4
                arc.lineCapStyle = .round
                accent.withAlphaComponent(alpha).setStroke()
                arc.stroke()
            }
        case .speaking:
            accent.withAlphaComponent(0.25 + 0.25 * level).setFill()
            circle(radius * (1.06 + 0.14 * level)).fill()
            for index in 0..<3 {
                let progress = CGFloat(((time / 1.2) + Double(index) / 3).truncatingRemainder(dividingBy: 1))
                let ring = circle(radius * (1.06 + (0.25 + 0.3 * level) * progress))
                ring.lineWidth = 2.5
                accent.withAlphaComponent((1 - progress) * (0.45 + 0.5 * level)).setStroke()
                ring.stroke()
            }
        }
    }

    private static func fill(_ image: CGSize, into rect: CGRect) -> CGRect {
        guard image.width > 0, image.height > 0 else { return rect }
        let scale = max(rect.width / image.width, rect.height / image.height)
        let size = CGSize(width: image.width * scale, height: image.height * scale)
        return CGRect(x: rect.midX - size.width / 2, y: rect.midY - size.height / 2, width: size.width, height: size.height)
    }

    private static func text(_ text: String, font: UIFont, color: UIColor, centeredAt point: CGPoint) {
        guard !text.isEmpty else { return }
        let string = NSAttributedString(string: text, attributes: [.font: font, .foregroundColor: color])
        let measured = string.size()
        let width = min(measured.width, size.width - 16)
        string.draw(with: CGRect(x: point.x - width / 2, y: point.y - measured.height / 2, width: width, height: measured.height),
                    options: [.usesLineFragmentOrigin, .truncatesLastVisibleLine], context: nil)
    }

    private static func symbol(_ name: String, size: CGFloat) -> UIImage? {
        UIImage(systemName: name, withConfiguration: UIImage.SymbolConfiguration(pointSize: size, weight: .bold))?
            .withTintColor(.white, renderingMode: .alwaysOriginal)
    }
}

private extension UIColor {
    func mixed(with other: UIColor, by amount: CGFloat) -> UIColor {
        var (r1, g1, b1, a1): (CGFloat, CGFloat, CGFloat, CGFloat) = (0, 0, 0, 0)
        var (r2, g2, b2, a2): (CGFloat, CGFloat, CGFloat, CGFloat) = (0, 0, 0, 0)
        getRed(&r1, green: &g1, blue: &b1, alpha: &a1)
        other.getRed(&r2, green: &g2, blue: &b2, alpha: &a2)
        return UIColor(red: r1 + (r2 - r1) * amount, green: g1 + (g2 - g1) * amount, blue: b1 + (b2 - b1) * amount, alpha: 1)
    }
}
