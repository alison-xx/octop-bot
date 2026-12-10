import CryptoKit
import HealthKit
import StoreKit
import StoreKitTest
import SwiftUI
import XCTest
@testable import OctopBot

@MainActor
final class CharacterTests: XCTestCase {
    func testLateRotationAndLogoutCannotReplaceAnotherLogin() {
        let key = "qa.session." + UUID().uuidString
        defer { Keychain.set(nil, for: key) }
        let a = ServerBackend.Session(baseURL: URL(string: "https://example.invalid")!, token: "a", displayName: "A", cloud: true)
        var b = a
        b.token = "b"
        var rotated = a
        rotated.token = "rotated"
        Keychain.setCodable(b, for: key)
        XCTAssertFalse(Keychain.replace(a, with: rotated, for: key))
        XCTAssertFalse(Keychain.replace(a, with: nil, for: key))
        XCTAssertEqual(Keychain.codable(ServerBackend.Session.self, for: key), b)
        XCTAssertTrue(Keychain.replace(b, with: rotated, for: key))
        XCTAssertTrue(Keychain.replace(rotated, with: nil, for: key))
        XCTAssertFalse(Keychain.replace(rotated, with: a, for: key))
    }

    func testComputerCreditCodesAreRecognized() {
        XCTAssertTrue(APIError.isCreditsRequired(APIError.computerCreditsRequired))
        XCTAssertTrue(APIError.isCreditsRequired(APIError.computerPausedNoCredits))
        XCTAssertFalse(APIError.isCreditsRequired(nil))
    }

    func testCreditScenariosAndErrorDetails() {
        for kind in ["text", "image", "video"] {
            let details = CreditDetails(["need": 12.2, "balance": 3, "kind": kind])
            XCTAssertEqual(creditScenario(code: APIError.creditsRequired, details: details)?.kind.rawValue, kind)
        }
        let details = CreditDetails(["need": 12.2, "balance": 3])
        XCTAssertEqual(creditScenario(code: APIError.computerCreditsRequired, details: details)?.kind, .computer)
        XCTAssertEqual(creditScenario(code: APIError.computerPausedNoCredits, details: details)?.kind, .paused)
        XCTAssertNil(creditScenario(code: APIError.creditsRequired, details: CreditDetails(["balance": 3, "kind": "text"])))
        XCTAssertNil(creditScenario(code: APIError.creditsRequired, details: CreditDetails(["need": 1, "kind": "text"])))
        XCTAssertNil(creditScenario(code: APIError.creditsRequired, details: CreditDetails(["need": 1, "balance": 2, "kind": "unknown"])))
        // A paused computer needs no figures; starting one needs only `need`.
        XCTAssertEqual(creditScenario(code: APIError.computerPausedNoCredits, details: nil)?.kind, .paused)
        XCTAssertEqual(creditScenario(code: APIError.computerCreditsRequired, details: CreditDetails(["need": 9]))?.need, 9)
        XCTAssertNil(creditScenario(code: APIError.computerCreditsRequired, details: CreditDetails(["balance": 2])))
        let data = Data(#"{"error":{"code":"BOT_CLOUD_CREDITS_REQUIRED","details":{"need":12.2,"balance":3,"kind":"image"}}}"#.utf8)
        let http = APIError.from(status: 402, message: nil, code: HTTP.errorCode(data), details: HTTP.errorDetails(data))
        let frame = ServerFrameMapper.error(["error_code": APIError.creditsRequired, "error_details": ["need": 12.2, "balance": 3, "kind": "image"]])
        let provider = ServerFrameMapper.error(["error_code": "insufficient_balance"])
        XCTAssertEqual(provider.kind, .server)
        XCTAssertEqual(provider.message, L("error.providerBalance"))
        XCTAssertEqual(http.details, frame.details)
        XCTAssertEqual(creditScenario(code: frame.code, details: frame.details)?.kind, .image)
    }

    func testLowBalanceDismissalLasts24Hours() {
        XCTAssertTrue(AppModel.lowBalanceIsDismissed(at: 1_000, now: 1_000 + 86_399))
        XCTAssertFalse(AppModel.lowBalanceIsDismissed(at: 1_000, now: 1_000 + 86_400))
        XCTAssertFalse(AppModel.lowBalanceIsDismissed(at: 0, now: 1_000))
    }

    func testEveryShapeParsesInsideTheViewBox() {
        let library = Characters.library
        XCTAssertGreaterThanOrEqual(library.order.count, 19)
        XCTAssertEqual(Characters.shapeIds.first, "octop")
        for id in library.order {
            let shape = try! XCTUnwrap(library.shapes[id])
            let box = shape.body.boundingRect
            XCTAssertFalse(shape.body.isEmpty, id)
            XCTAssertGreaterThan(box.width, 40, id)
            XCTAssertGreaterThan(box.height, 40, id)
            XCTAssertGreaterThanOrEqual(box.minX, -1, id)
            XCTAssertLessThanOrEqual(box.maxX, 101, id)
            XCTAssertGreaterThanOrEqual(box.minY, -1, id)
            XCTAssertLessThanOrEqual(box.maxY, 101, id)
            XCTAssertFalse(shape.eyes.isEmpty, id)
        }
        XCTAssertEqual(library.inkOrder.first, "red")
        XCTAssertEqual(library.aurora.count, 3)
    }

    func testCompactPathNumbers() {
        // "1.5-.4" is two numbers, ".1.2" is two numbers, and pairs after M are linetos.
        let path = SVGPath.parse("M10 10l1.5-.4 .1.2z M50 50 60 60")
        let box = path.boundingRect
        XCTAssertEqual(box.minX, 10, accuracy: 0.001)
        XCTAssertEqual(box.maxX, 60, accuracy: 0.001)
        XCTAssertEqual(box.minY, 9.6, accuracy: 0.001)
    }

    func testCurvesAndArcs() {
        // A circle drawn with two arcs, and a heart with cubic curves (the soft character style).
        let circle = SVGPath.parse("M50 8a42 42 0 1 1 0 84a42 42 0 1 1 0-84z").boundingRect
        XCTAssertEqual(circle.minX, 8, accuracy: 0.5)
        XCTAssertEqual(circle.maxX, 92, accuracy: 0.5)
        XCTAssertEqual(circle.maxY, 92, accuracy: 0.5)
        let heart = SVGPath.parse("M50 90C28 78 8 62 8 40C8 24 20 12 34 12C42 12 47 16 50 22C53 16 58 12 66 12C80 12 92 24 92 40C92 62 72 78 50 90Z").boundingRect
        XCTAssertEqual(heart.minX, 8, accuracy: 0.5)
        XCTAssertEqual(heart.maxY, 90, accuracy: 0.5)
        XCTAssertEqual(SVGPath.parse("M0 0H10V10h-10z").boundingRect.size, CGSize(width: 10, height: 10))
    }

    func testPoseBlinksAndBobs() {
        XCTAssertLessThan(CharacterPose(time: 0.06, motion: .idle, size: 100).blink, 0.2)
        XCTAssertEqual(CharacterPose(time: 1, motion: .idle, size: 100).blink, 1)
        XCTAssertLessThan(CharacterPose(time: 0.525, motion: .working, size: 100).offsetY, -3.9)
    }
}

@MainActor
final class StreamTests: XCTestCase {
    func testLastSuccessfulServerSelectionSurvivesAStoredLegacyGrant() {
        typealias Mode = AppModel.SavedBackend
        XCTAssertEqual(Mode.restore(nil, hasLegacy: true, hasServer: true, official: false), .signedOut)
        XCTAssertEqual(Mode.restore(.server, hasLegacy: true, hasServer: true, official: false), .server)
        XCTAssertEqual(Mode.restore(nil, hasLegacy: false, hasServer: true, official: false), .server)
        XCTAssertEqual(Mode.restore(nil, hasLegacy: true, hasServer: true, official: true), .server)
        XCTAssertEqual(Mode.restore(.device, hasLegacy: true, hasServer: true, official: false), .device)
        XCTAssertEqual(Mode.restore(.signedOut, hasLegacy: true, hasServer: true, official: true), .signedOut)
    }

    func testUpgradeSealsOwnerlessPreviewsOutsideEverySignedInAccount() throws {
        let suite = UUID().uuidString
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        let stored = Data(#"{"chief":{"text":"old preview","date":1}}"#.utf8)
        defaults.set(stored, forKey: "chat.previews")
        defaults.set(["chief"], forKey: "chat.unread")
        AppModel.archiveUnattributedPreviews(defaults)
        AppModel.archiveUnattributedPreviews(defaults)
        XCTAssertEqual(defaults.array(forKey: "legacy.unattributedPreviews") as? [Data], [stored])
        XCTAssertNil(defaults.object(forKey: "chat.previews"))
        XCTAssertNil(defaults.object(forKey: "chat.unread"))
    }

    func testLegacyGrantRetirementRequiresTheRecoveredOwnerAndOriginalCredential() {
        let key = "test.legacy-grant." + UUID().uuidString
        defer { Keychain.set(nil, for: key) }
        let a = LynxceBackend.Grant(accountId: "a", accessToken: "old-a", refreshToken: "a1")
        let b = LynxceBackend.Grant(accountId: "b", accessToken: "b", refreshToken: "b1")
        let rotated = LynxceBackend.Grant(accountId: "a", accessToken: "new-a", refreshToken: "a2")
        Keychain.setCodable(a, for: key)
        for other in ["b", ""] {
            XCTAssertFalse(LynxceBackend.retireRecoveredGrant(a, owner: other, for: key))
            XCTAssertEqual(Keychain.codable(LynxceBackend.Grant.self, for: key), a)
        }
        for current in [b, rotated] {
            Keychain.setCodable(current, for: key)
            XCTAssertFalse(LynxceBackend.retireRecoveredGrant(a, owner: "a", for: key))
            XCTAssertEqual(Keychain.codable(LynxceBackend.Grant.self, for: key), current)
        }
        XCTAssertTrue(LynxceBackend.retireRecoveredGrant(rotated, owner: "a", for: key))
        XCTAssertNil(Keychain.get(key))
    }

    func testLegacyRecoveryReadsEveryPageAndReportsPartialRecords() async throws {
        var cursors: [String?] = []
        let complete = try await ServerBackend.restoreLegacyPages { cursor in
            cursors.append(cursor)
            if cursor == nil { return ["skipped": 0, "next_cursor": "second"] }
            return ["skipped": 1, "next_cursor": NSNull()]
        }
        XCTAssertEqual(cursors, [nil, "second"])
        XCTAssertFalse(complete)
    }

    func testLegacyRecoveryStopsOnRepeatedCursor() async {
        do {
            _ = try await ServerBackend.restoreLegacyPages { _ in ["skipped": 0, "next_cursor": "stuck"] }
            XCTFail("Repeated cursors must stop recovery")
        } catch { XCTAssertTrue(error is APIError) }
    }

    func testCompletionRemainsOpenUntilHistoryIsSaved() async throws {
        var saved = false
        let chat = CompletionChat(stream: { _, _, _, emit in
            emit(.text("answer"))
        }, finished: { turn, sessionId in
            // A cancellable wait reproduces the behavior of the history POST.
            try await Task.sleep(for: .milliseconds(5))
            XCTAssertEqual(sessionId, "legacy")
            XCTAssertEqual(turn.answer, "answer")
            saved = true
        })
        let turn = CompletionChat.Turn(body: [:], user: "question", startedAt: .now)
        var completions = 0
        for try await event in chat.start(turn, sessionId: "legacy", announce: nil) {
            if case .done = event {
                XCTAssertTrue(saved)
                completions += 1
            }
        }
        XCTAssertEqual(completions, 1)
    }

    func testStopDuringHistoryWritePreservesAcknowledgementOrFailure() async throws {
        for shouldFail in [false, true] {
            var releaseWrite: CheckedContinuation<Void, Never>?
            let chat = CompletionChat(stream: { _, _, _, emit in emit(.text("answer")) },
                                      finished: { _, _ in
                await withCheckedContinuation { releaseWrite = $0 }
                try Task.checkCancellation()
                if shouldFail { throw APIError.network }
            })
            let turn = CompletionChat.Turn(body: [:], user: "question", startedAt: .now)
            var events = chat.start(turn, sessionId: "legacy", announce: nil).makeAsyncIterator()
            guard case .text? = try await events.next(), case .savingHistory? = try await events.next() else {
                return XCTFail("Expected to enter the saving phase")
            }
            while releaseWrite == nil { await Task.yield() }
            chat.stop("legacy")
            releaseWrite?.resume()
            if shouldFail {
                do {
                    _ = try await events.next()
                    XCTFail("Expected the save failure")
                } catch { XCTAssertEqual(error as? APIError, .network) }
            } else {
                guard case .done? = try await events.next() else { return XCTFail("Lost acknowledgement") }
            }
        }
    }

    func testFailedHistoryWriteDoesNotReportTurnAsSaved() async {
        let chat = CompletionChat(stream: { _, _, _, emit in emit(.text("answer")) },
                                  finished: { _, _ in throw APIError.network })
        let turn = CompletionChat.Turn(body: [:], user: "question", startedAt: .now)
        var text = ""
        do {
            for try await event in chat.start(turn, sessionId: "legacy", announce: nil) {
                if case .text(let delta) = event { text += delta }
                if case .done = event { XCTFail("History did not save") }
            }
            XCTFail("Expected the history write error")
        } catch {
            XCTAssertEqual(error as? APIError, .network)
        }
        XCTAssertEqual(text, "answer")
    }

    func testInterruptedGenerationKeepsPartialAnswerAndIndependentSaveRetry() async throws {
        var modelCalls = 0
        var writes = 0
        let chat = CompletionChat(stream: { _, _, _, emit in
            modelCalls += 1
            emit(.thinking("reason"))
            emit(.text("partial"))
            throw APIError.network
        }, finished: { turn, session in
            let receipt = PendingHistory(turn: turn, sessionID: session)
            XCTAssertEqual(receipt.answer, "partial")
            XCTAssertEqual(receipt.thinking, "reason")
            XCTAssertEqual(receipt.status, .failed(APIError.network.localizedDescription))
            let items = try XCTUnwrap(receipt.body["items"] as? [[String: String]])
            XCTAssertEqual(items.last?["status"], "failed")
            writes += 1
            throw LynxceBackend.HistorySaveError(generationStatus: receipt.status) { writes += 1 }
        })
        let turn = CompletionChat.Turn(body: [:], user: "question", startedAt: .now)
        do {
            for try await _ in chat.start(turn, sessionId: "thread", announce: nil) {}
            XCTFail("Expected both failures")
        } catch let failure as LynxceBackend.HistorySaveError {
            XCTAssertEqual(failure.generationStatus, .failed(APIError.network.localizedDescription))
            try await failure.retry()
        }
        XCTAssertEqual(modelCalls, 1)
        XCTAssertEqual(writes, 2)
    }

    func testPendingHistorySurvivesReopenWithinAccountOriginBotAndThread() throws {
        let root = URL.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let origin = LynxceBackend.origin
        let original = PendingHistoryStore(origin: origin, account: "A", root: root)
        let turn = CompletionChat.Turn(body: [:], user: "question", startedAt: .now,
                                       botID: "my-bot", answer: "complete answer")
        let receipt = PendingHistory(turn: turn, sessionID: "thread")
        try original.put(receipt)
        let reopened = PendingHistoryStore(origin: origin, account: "A", root: root)
        XCTAssertTrue(reopened.turns(bot: "another-bot").isEmpty)
        XCTAssertTrue(reopened.turns(bot: "my-bot", session: "other").isEmpty)
        XCTAssertTrue(PendingHistoryStore(origin: origin, account: "B", root: root).turns(bot: "my-bot").isEmpty)
        XCTAssertTrue(PendingHistoryStore(origin: URL(string: "https://nas.example")!, account: "A", root: root)
            .turns(bot: "my-bot").isEmpty)
        let recovered = try XCTUnwrap(reopened.turns(bot: "my-bot", session: "thread").first)
        XCTAssertEqual(recovered.id, receipt.id)
        XCTAssertEqual(try JSONSerialization.data(withJSONObject: recovered.body, options: .sortedKeys),
                       try JSONSerialization.data(withJSONObject: receipt.body, options: .sortedKeys))
        var rows: [ChatMessage] = []
        recovered.overlay(on: &rows)
        recovered.overlay(on: &rows)
        XCTAssertEqual(rows.map(\.text), ["question", "complete answer"])
        XCTAssertEqual(rows.last?.status, .done)
        try reopened.remove(recovered)
        XCTAssertTrue(original.turns(bot: "my-bot").isEmpty)
    }

    func testSSEParserJoinsDataAndSplitsOnBlankLines() {
        var parser = SSEParser()
        XCTAssertNil(parser.feed("event: chunk"))
        XCTAssertNil(parser.feed("data: {\"a\":1}"))
        XCTAssertNil(parser.feed(": keep-alive"))
        XCTAssertEqual(parser.feed(""), SSEEvent(event: "chunk", data: "{\"a\":1}"))
        XCTAssertNil(parser.feed("data: [DONE]\r"))
        XCTAssertEqual(parser.finish(), SSEEvent(event: nil, data: "[DONE]"))
    }

    func testLynxceChunks() throws {
        let text = try LynxceBackend.parseChunk(#"{"choices":[{"delta":{"content":"你好"}}]}"#)
        guard case .text(let value) = text.first else { return XCTFail() }
        XCTAssertEqual(value, "你好")
        let thinking = try LynxceBackend.parseChunk(#"{"choices":[{"delta":{"reasoning_content":"hmm"}}]}"#)
        guard case .thinking(let thought) = thinking.first else { return XCTFail() }
        XCTAssertEqual(thought, "hmm")
        XCTAssertTrue(try LynxceBackend.parseChunk(#"{"usage":{"prompt_tokens":3}}"#).isEmpty)
        XCTAssertThrowsError(try LynxceBackend.parseChunk(#"{"error":{"message":"quota"}}"#)) { error in
            XCTAssertEqual((error as? APIError)?.message, "quota")
        }
    }

    func testLynxceEnvelope() throws {
        let data = try LynxceBackend.unwrap(Data(#"{"code":0,"data":{"x":1}}"#.utf8), status: 200)
        XCTAssertEqual((data as? [String: Any])?["x"] as? Int, 1)
        XCTAssertThrowsError(try LynxceBackend.unwrap(Data(#"{"code":402,"message":"no credits"}"#.utf8), status: 200)) { error in
            XCTAssertEqual((error as? APIError)?.kind, .credits)
        }
        XCTAssertThrowsError(try LynxceBackend.unwrap(Data(#"{"code":401}"#.utf8), status: 401)) { error in
            XCTAssertEqual((error as? APIError)?.kind, .unauthorized)
        }
    }

    func testLynxceChatBodyCarriesPersonaHistoryAndImages() {
        let bot = BotProfile(id: "x", name: "X", look: .fallback, isChief: false, systemPrompt: "Be brief")
        let history = [ChatMessage(role: .user, text: "hi"), ChatMessage(role: .assistant, text: "", status: .failed("x"))]
        let body = LynxceBackend.chatBody(text: "look", images: [Data([1, 2])], bot: bot, history: history, sessionId: "octop-bot-v1-a", model: nil)
        let messages = body["messages"] as! [[String: Any]]
        XCTAssertEqual(messages.count, 3)
        XCTAssertEqual(messages[0]["role"] as? String, "system")
        XCTAssertEqual((messages[2]["content"] as? [[String: Any]])?.count, 2)
        XCTAssertNil(body["model"])
        XCTAssertEqual(body["sessionId"] as? String, "octop-bot-v1-a")
    }

    func testDesktopRoleBlockIsHidden() {
        XCTAssertEqual(LynxceBackend.stripRole("hello\n\n[Octop Bot role/v1] {\"name\":\"R\"}"), "hello")
        XCTAssertEqual(LynxceBackend.stripRole("plain"), "plain")
    }
}

@MainActor
final class LynxceCodeLoginTests: XCTestCase {
    func testTargetIsEmailWithAtSignOtherwisePhone() {
        XCTAssertEqual(LynxceBackend.CodeTarget("  a@b.cn \n"), .email("a@b.cn"))
        XCTAssertEqual(LynxceBackend.CodeTarget(" 138 0013 8000 "), .phone("138 0013 8000"))
        XCTAssertEqual(LynxceBackend.CodeTarget("+8613800138000"), .phone("+8613800138000"))
        XCTAssertNil(LynxceBackend.CodeTarget("   "))
        XCTAssertTrue(LynxceBackend.CodeTarget("a@b.cn")!.isEmail)
        XCTAssertFalse(LynxceBackend.CodeTarget("13800138000")!.isEmail)
    }

    func testSignInPointsAtTheAccountFirstThenTheCodeOrPassword() {
        XCTAssertEqual(OnboardingView.missingField(account: "  ", usePassword: false), .account)
        XCTAssertEqual(OnboardingView.missingField(account: "138 0013 8000", usePassword: false), .code)
        XCTAssertEqual(OnboardingView.missingField(account: "a@b.cn", usePassword: false), .code)
        XCTAssertEqual(OnboardingView.missingField(account: " ", usePassword: true), .account)
        XCTAssertEqual(OnboardingView.missingField(account: "alice", usePassword: true), .password)
    }

    func testARealAccountCardShowsOnlyTheTotalUntilTheMemberProfileComes() {
        let card = AccountSummary(name: "alice", credits: 120)
        XCTAssertNil(card.tier)
        XCTAssertNil(card.accountHint)
        XCTAssertNil(card.expiring)
        XCTAssertNil(card.permanent)
        XCTAssertEqual(card.credits, 120)
    }

    func testCodeMustBeSixDigits() {
        XCTAssertTrue(LynxceBackend.isCode("012345"))
        XCTAssertFalse(LynxceBackend.isCode("12345"))
        XCTAssertFalse(LynxceBackend.isCode("1234567"))
        XCTAssertFalse(LynxceBackend.isCode("12a456"))
        XCTAssertFalse(LynxceBackend.isCode("١٢٣٤٥٦"))
    }

    func testRequestBodies() {
        let phone = LynxceBackend.CodeTarget.phone("13800138000")
        let email = LynxceBackend.CodeTarget.email("a@b.cn")
        XCTAssertEqual(phone.codeRequest(chinese: true).path, "/api/auth/phone-code")
        XCTAssertEqual(phone.codeRequest(chinese: true).body, ["phone": "13800138000"])
        XCTAssertEqual(email.codeRequest(chinese: true).path, "/api/auth/email-code")
        XCTAssertEqual(email.codeRequest(chinese: true).body, ["email": "a@b.cn", "locale": "zh-CN"])
        XCTAssertEqual(email.codeRequest(chinese: false).body["locale"], "en")
        XCTAssertEqual(phone.loginRequest(code: "123456").path, "/api/auth/phone-login")
        XCTAssertEqual(phone.loginRequest(code: "123456").body, ["phone": "13800138000", "code": "123456"])
        XCTAssertEqual(email.loginRequest(code: "123456").path, "/api/auth/email-login")
        XCTAssertEqual(email.loginRequest(code: "123456").body, ["email": "a@b.cn", "code": "123456"])
    }

    func testServerCodeBodies() {
        XCTAssertEqual(ServerBackend.lynxceCodeBody(target: " a@b.cn ", chinese: true), ["target": "a@b.cn", "locale": "zh"])
        XCTAssertEqual(
            ServerBackend.lynxceCodeBody(target: "13800138000", code: "123456", chinese: false),
            ["target": "13800138000", "code": "123456", "locale": "en"]
        )
    }

    func testCodeEntryCountsDownOnlyAfterASuccessfulSend() async {
        let entry = CodeEntry()
        XCTAssertFalse(entry.canSend(to: "  "))
        XCTAssertTrue(entry.canSend(to: "13800138000"))
        let failure = await entry.send { throw APIError(kind: .rejected, status: 429, message: nil) }
        XCTAssertEqual((failure as? APIError)?.status, 429)
        XCTAssertEqual(entry.countdown, 0)
        XCTAssertFalse(entry.sent)
        let none = await entry.send {}
        XCTAssertNil(none)
        XCTAssertEqual(entry.countdown, 60)
        XCTAssertFalse(entry.canSend(to: "13800138000"))
        entry.reset()
        XCTAssertTrue(entry.canSend(to: "13800138000"))
    }

    func testErrorMapping() throws {
        let preferences = Preferences.shared
        let original = preferences.language
        defer { preferences.language = original }
        preferences.language = .chinese
        func error(_ status: Int, _ body: String) -> Error {
            do { _ = try LynxceBackend.unwrap(Data(body.utf8), status: status) } catch { return error }
            XCTFail("expected a throw")
            return APIError.network
        }
        let wrong = error(401, #"{"error":{"code":"email_code_invalid","message":"邮箱验证码错误或已失效,请重新获取。"},"statusCode":401}"#)
        XCTAssertEqual(LynxceBackend.codeMessage(for: wrong), "验证码错误或已过期，请重新获取")
        let tooMany = error(429, #"{"error":{"code":"rate_limited","message":"Too Many Requests"}}"#)
        XCTAssertEqual(LynxceBackend.codeMessage(for: tooMany), "发送太频繁，请稍后再试")
        let invalid = error(400, #"{"error":{"code":"validation_error","message":"手机号：至少需要 6 个字符"},"message":"手机号：至少需要 6 个字符"}"#)
        XCTAssertEqual(LynxceBackend.codeMessage(for: invalid), "手机号：至少需要 6 个字符")
        XCTAssertEqual(LynxceBackend.codeMessage(for: APIError.network), APIError.network.localizedDescription)
        preferences.language = .english
        XCTAssertEqual(LynxceBackend.codeMessage(for: wrong), "The code is wrong or has expired. Please get a new one.")
    }
}

@MainActor
final class ServerTests: XCTestCase {
    func testBotPreparationFieldsAndPolling() throws {
        let legacy = try XCTUnwrap(ServerBackend.bot(["agent_id": "old"]))
        let starting = try XCTUnwrap(ServerBackend.bot(["agent_id": "new", "state": "starting", "preparing": true]))
        let failed = try XCTUnwrap(ServerBackend.bot(["agent_id": "bad", "state": "failed", "preparing": false, "last_error": "problem"]))
        XCTAssertTrue(legacy.canSend)
        XCTAssertNil(legacy.state)
        XCTAssertFalse(starting.canSend)
        XCTAssertEqual(starting.state, "starting")
        XCTAssertFalse(failed.canSend)
        XCTAssertEqual(failed.lastError, "problem")
        XCTAssertTrue(shouldPollBots([legacy, starting, failed]))
        XCTAssertFalse(shouldPollBots([legacy, failed]))
        let oldJSON = #"{"id":"old","name":"Old","look":{"shape":"gumdrop","color":"blue"},"isChief":false}"#.data(using: .utf8)!
        XCTAssertTrue(try JSONDecoder().decode(BotProfile.self, from: oldJSON).canSend)
    }

    func testAddressNormalization() {
        XCTAssertEqual(ServerBackend.normalize("nas.local:8080/")?.absoluteString, "https://nas.local:8080")
        XCTAssertEqual(ServerBackend.normalize("http://10.0.0.2:8080")?.absoluteString, "http://10.0.0.2:8080")
        XCTAssertNil(ServerBackend.normalize("ftp://x"))
        XCTAssertNil(ServerBackend.normalize(""))
    }

    func testLooksFollowTheDashboard() {
        XCTAssertEqual(ServerBackend.normalizedLook(shape: "whale", color: "deepseek", chief: true), .chief)
        XCTAssertEqual(ServerBackend.normalizedLook(shape: "whale", color: "deepseek", chief: false), Look(shape: "gumdrop", color: "blue"))
        XCTAssertEqual(ServerBackend.normalizedLook(shape: "acorn", color: "green", chief: false), Look(shape: "acorn", color: "green"))
        XCTAssertEqual(ServerBackend.normalizedLook(shape: nil, color: nil, chief: true), .chief)
    }

    func testSharedServerChatHistory() throws {
        let url = try XCTUnwrap(Bundle(for: Self.self).url(forResource: "server-chat-history", withExtension: "json"))
        let fixture = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? [String: Any])
        let expected = try XCTUnwrap(fixture["expected"] as? [[String: String]])
        let pages = try XCTUnwrap(fixture["pages"] as? [[String: Any]])
        XCTAssertFalse(expected.isEmpty)
        XCTAssertFalse(pages.isEmpty)
        for page in pages {
            let rows = try XCTUnwrap(page["messages"] as? [[String: Any]])
            let actual = ServerBackend.history(rows).map { ["role": $0.role.rawValue, "text": $0.text] }
            XCTAssertEqual(actual, expected)
        }
    }

    func testHistoryFoldsToolRowsAndSegments() {
        let rows: [[String: Any]] = [
            ["role": "user", "content": [["type": "text", "text": "find it"]], "timestamp": 1_700_000_000_000.0],
            ["role": "assistant", "content": [["type": "thinking", "thinking": "plan"], ["type": "tool_use", "id": "t1", "name": "web_search"]]],
            ["role": "tool", "content": [["type": "tool_result", "id": "t1", "output": "…"]]],
            ["role": "assistant", "content": [["type": "text", "text": "Found."]]],
        ]
        let messages = ServerBackend.history(rows, labels: ["web_search": "联网搜索"])
        XCTAssertEqual(messages.count, 2)
        XCTAssertEqual(messages[1].text, "Found.")
        XCTAssertEqual(messages[1].thinking, "plan")
        XCTAssertEqual(messages[1].tools.map(\.name), ["联网搜索"])
    }

    func testPausedTurnSummaryRowIsNotRepeated() {
        func row(_ id: String?, _ text: String) -> [String: Any] {
            var row: [String: Any] = ["role": "assistant", "content": [["type": "text", "text": text]]]
            if let id { row["id"] = id }
            return row
        }
        let rows: [[String: Any]] = [
            ["role": "user", "content": "plan my day"],
            row("a", "First part."), row("b", "Second part."), row(nil, "First part.Second part."),
        ]
        let messages = ServerBackend.history(rows)
        XCTAssertEqual(messages.count, 2)
        XCTAssertEqual(messages[1].text, "First part.\n\nSecond part.")
    }

    func testHitlParsingAndAnswers() throws {
        let frame: [String: Any] = ["value": [
            "pending_id": "p1",
            "action_requests": [[
                "name": "ask_user_question",
                "args": #"{"questions":[{"header":"Focus","question":"What matters today?","multi_select":true,"options":[{"label":"Ship"},{"label":"Learn"}]},{"question":"Fixed times?"}]}"#,
            ]],
        ]]
        let pause = try XCTUnwrap(HitlPause.parse(frame))
        XCTAssertEqual(pause.pendingId, "p1")
        XCTAssertTrue(pause.isQuestion)
        XCTAssertEqual(pause.questions.count, 2)
        XCTAssertTrue(pause.questions[0].multiSelect)
        XCTAssertEqual(pause.questions[0].options.map(\.label), ["Ship", "Learn"])
        XCTAssertNil(HitlPause.answerMessage(pause.questions, [.init(picked: ["Ship"]), .init()]))
        XCTAssertEqual(
            HitlPause.answerMessage(pause.questions, [.init(picked: ["Ship", "Learn"]), .init(other: "none")]),
            "Focus: Ship; Learn\nFixed times?: none"
        )

        let approval = try XCTUnwrap(HitlPause.parse(
            ["action_requests": [["name": "execute", "args": ["command": "rm -rf build"], "description": "Clean"]]],
            labels: ["execute": "Run command"]
        ))
        XCTAssertFalse(approval.isQuestion)
        XCTAssertEqual(approval.actions[0].label, "Run command")
        XCTAssertEqual(approval.actions[0].details, [.init(key: "command", value: "rm -rf build")])

        var mapper = ServerFrameMapper()
        guard case .events(let events) = try mapper.map(["type": "hitl_required", "request": frame]),
              case .pause(let mapped)? = events.first else { return XCTFail("expected a pause") }
        XCTAssertEqual(mapped.pendingId, "p1")
        guard case .finished = try mapper.map(["type": "turn.ended", "hitl_paused": true]) else { return XCTFail() }
        var resume = ServerFrameMapper(endsOnDone: true)
        guard case .finished = try resume.map(["type": "done"]) else { return XCTFail() }
    }

    func testFrameMapping() throws {
        var mapper = ServerFrameMapper()
        guard case .events(let start) = try mapper.map(["type": "tool_call_chunk", "id": "c1", "display_name": "Search"]) else { return XCTFail() }
        XCTAssertEqual(start.count, 1)
        guard case .events(let again) = try mapper.map(["type": "tool_call_chunk", "id": "c1", "args": "{"]) else { return XCTFail() }
        XCTAssertTrue(again.isEmpty)
        guard case .events(let done) = try mapper.map(["type": "tool_result", "messages": [["tool_call_id": "c1"]]]) else { return XCTFail() }
        guard case .tool(_, let name, let finished) = done.first else { return XCTFail() }
        XCTAssertEqual(name, "Search")
        XCTAssertTrue(finished)
        guard case .events(let token) = try mapper.map(["type": "token", "content": "hi"]), case .text("hi") = token.first else { return XCTFail() }
        XCTAssertThrowsError(try mapper.map(["type": "error", "message": "boom"]))
        guard case .finished = try mapper.map(["type": "turn.ended"]) else { return XCTFail() }
    }

    func testMentions() {
        let members = [
            BotProfile(id: "a1", name: "Ann", look: .fallback, isChief: false),
            BotProfile(id: "a2", name: "Ann Lee", look: .fallback, isChief: false),
            BotProfile(id: "b1", name: "Bob", look: .fallback, isChief: false),
        ]
        XCTAssertEqual(GroupRoom.mentions(in: "@Ann Lee please check", members: members), ["a2"])
        XCTAssertEqual(Set(GroupRoom.mentions(in: "@Ann and @Bob", members: members)), ["a1", "b1"])
        XCTAssertEqual(GroupRoom.mentions(in: "> @Bob said\nok", members: members), [])
        XCTAssertEqual(GroupRoomView.mentionQuery("hey @An"), "An")
        XCTAssertNil(GroupRoomView.mentionQuery("mail@x"))
    }

    func testMentionsReachBotsAndPeople() {
        let targets = [
            MentionTarget(id: "chief-1", name: "Chief"),
            MentionTarget(id: "chief-2", name: "Chief"),
            MentionTarget(id: "w1", name: "Writer"),
            MentionTarget(id: "lx_ann", name: "Ann", person: true),
            // Named like a Bot: only @id reaches this person.
            MentionTarget(id: "lx_w", name: "", person: true),
        ]
        let found = GroupRoom.resolve("@Writer ask @Ann and @Chief, then @chief-2 and @lx_w", targets: targets)
        XCTAssertEqual(Set(found.bots), ["w1", "chief-2"])
        XCTAssertEqual(Set(found.people), ["lx_ann", "lx_w"])
        XCTAssertEqual(GroupRoom.resolve("> @Ann said hi", targets: targets).people, [])
    }

    func testCollaborativeGroupFieldsDecodeLeniently() throws {
        // Older servers: no owner or people fields; every person's message is mine.
        let old = try XCTUnwrap(ServerBackend.group(
            ["group_id": "g1", "name": "Team", "admin_id": "a", "member_ids": ["a"], "reply_mode": "admin_first"], directory: [:]
        ))
        XCTAssertTrue(old.isOwner)
        XCTAssertFalse(old.collaborative)
        let joined = try XCTUnwrap(ServerBackend.group(
            ["group_id": "g2", "name": "Friends", "admin_id": "", "member_ids": ["x"], "reply_mode": "mention_only",
             "is_owner": false, "collaborative": true, "allow_member_invite": false], directory: [:]
        ))
        XCTAssertEqual(joined.adminId, "")
        XCTAssertEqual(joined.replyMode, "mention_only")
        XCTAssertFalse(joined.isOwner)
        XCTAssertTrue(joined.collaborative)
        XCTAssertFalse(joined.allowMemberInvite)
        XCTAssertTrue(joined.members.isEmpty)

        let legacy = try XCTUnwrap(ServerBackend.groupMessage(["message_id": "1", "role": "user", "text": "hi", "created_at": 1.0]))
        XCTAssertTrue(legacy.fromMe)
        XCTAssertNil(legacy.senderId)
        let theirs = try XCTUnwrap(ServerBackend.groupMessage([
            "message_id": "2", "role": "user", "text": "yo", "created_at": 2.0, "sender_id": "lx_ann", "from_me": false,
        ]))
        XCTAssertFalse(theirs.fromMe)
        XCTAssertEqual(theirs.senderId, "lx_ann")
        let event = try XCTUnwrap(ServerBackend.groupMessage(["message_id": "3", "role": "event", "event": "people", "text": "Ann joined"]))
        XCTAssertEqual(event.event, "people")

        let members = try FriendsAPI.decoder.decode(GroupMembers.self, from: Data("""
        {"people":[{"lynxce_id":"lx_me","display_name":"Me","role":"owner","state":"active","is_me":true},
                   {"lynxce_id":"lx_ann","display_name":"Ann","avatar_url":"","role":"member","state":"pending"}],
         "bots":[{"agent_id":"b1","name":"Helper","avatar":{"shape":"whale","color":"deepseek","source":"character"},
                  "owner_id":"lx_ann","mine":false,"accepts_guests":false}],
         "allow_member_invite":true,"can_invite":true}
        """.utf8))
        XCTAssertTrue(members.people[0].isMe && members.people[0].isOwner)
        XCTAssertTrue(members.people[1].isPending)
        XCTAssertNil(members.people[1].avatar)
        let bot = try XCTUnwrap(members.bot("b1"))
        XCTAssertFalse(bot.mine)
        XCTAssertFalse(bot.acceptsGuests)
        XCTAssertEqual(bot.profile(directory: []).look, Look(shape: "gumdrop", color: "blue"))
        XCTAssertTrue(members.canInvite)

        let activity = try XCTUnwrap(GroupActivity.parse([
            "group_id": "g2", "unread_count": 3, "mention_count": 1,
            "last_message": ["message_id": "9", "role": "user", "text": "@Me look\nmore", "created_at": 5.0],
        ]))
        XCTAssertEqual(activity.0, "g2")
        XCTAssertEqual(activity.1.mentionCount, 1)
        XCTAssertEqual(activity.1.lastText, "@Me look")
    }
}

@MainActor
final class TextTests: XCTestCase {
    func testMarkdownBlocks() {
        let blocks = MarkdownBlock.parse("# Title\n\nSome **bold** text\n\n- one\n- two\n\n```swift\nlet a = 1\n```\n\n| a | b |\n|---|---|\n| 1 | 2 |")
        XCTAssertEqual(blocks.count, 5)
        XCTAssertEqual(blocks[0], .heading(1, "Title"))
        XCTAssertEqual(blocks[3], .code("swift", "let a = 1"))
        XCTAssertEqual(blocks[4], .table([["a", "b"], ["1", "2"]]))
    }

    func testSpeechChunks() {
        XCTAssertEqual(Speaker.plain("**Hi** [link](http://x) `code`"), "Hi link code")
        let chunks = Speaker.chunks(String(repeating: "这是一句话。", count: 40))
        XCTAssertGreaterThan(chunks.count, 1)
        XCTAssertLessThanOrEqual(chunks[0].count, 80)
    }
}

@MainActor
final class LanguageTests: XCTestCase {
    func testInAppLanguageSwitchesStrings() {
        let preferences = Preferences.shared
        let original = preferences.language
        defer { preferences.language = original }
        preferences.language = .chinese
        XCTAssertEqual(L("common.copy"), "复制")
        XCTAssertEqual(L("error.server %lld", 502), "服务器出错（502），请稍后再试。")
        XCTAssertEqual(preferences.language.httpTag, "zh-CN")
        preferences.language = .english
        XCTAssertEqual(L("common.copy"), "Copy")
        XCTAssertEqual(LocalBots.builtIns[1].name, "Researcher")
    }
}

@MainActor
final class DirectoryTests: XCTestCase {
    private func bot(_ id: String, chief: Bool = false) -> BotProfile {
        BotProfile(id: id, name: id, look: .fallback, isChief: chief)
    }

    func testChiefPinnedThenNewestReplyThenDirectoryOrder() {
        let bots = [bot("a"), bot("chief", chief: true), bot("b"), bot("c"), bot("d")]
        let now = Date()
        let previews: [String: AppModel.Preview] = [
            "c": .init(text: "x", date: now.addingTimeInterval(-60)),
            "d": .init(text: "y", date: now),
            "chief": .init(text: "z", date: now.addingTimeInterval(10)),
        ]
        XCTAssertEqual(AppModel.order(bots, previews: previews).map(\.id), ["chief", "d", "c", "a", "b"])
    }
}

@MainActor
final class TimeTests: XCTestCase {
    private var calendar: Calendar {
        var c = Calendar(identifier: .gregorian)
        c.timeZone = TimeZone(identifier: "Asia/Shanghai")!
        return c
    }

    private func date(_ y: Int, _ m: Int, _ d: Int, _ h: Int, _ min: Int) -> Date {
        calendar.date(from: DateComponents(year: y, month: m, day: d, hour: h, minute: min))!
    }

    func testSeparatorGap() {
        let start = date(2026, 11, 23, 14, 0)
        XCTAssertTrue(TimeLabel.needsSeparator(start, after: nil))
        XCTAssertFalse(TimeLabel.needsSeparator(start.addingTimeInterval(600), after: start))
        XCTAssertTrue(TimeLabel.needsSeparator(start.addingTimeInterval(601), after: start))
    }

    func testSeparatorText() {
        let preferences = Preferences.shared
        let original = preferences.language
        defer { preferences.language = original }
        preferences.language = .chinese
        let now = date(2026, 11, 23, 15, 0)
        XCTAssertEqual(TimeLabel.text(date(2026, 11, 23, 14, 5), now: now, calendar: calendar), "14:05")
        XCTAssertEqual(TimeLabel.text(date(2026, 11, 22, 9, 30), now: now, calendar: calendar), "昨天 09:30")
        XCTAssertTrue(TimeLabel.text(date(2026, 11, 20, 14, 5), now: now, calendar: calendar).contains("11月20日"))
        XCTAssertTrue(TimeLabel.text(date(2025, 3, 1, 8, 0), now: now, calendar: calendar).contains("2025"))
        preferences.language = .english
        XCTAssertEqual(TimeLabel.text(date(2026, 11, 22, 9, 30), now: now, calendar: calendar), "Yesterday 09:30")
    }

    func testHistoryBuckets() {
        let now = date(2026, 11, 23, 15, 0)
        XCTAssertEqual(DateBucket.of(date(2026, 11, 23, 0, 1), now: now, calendar: calendar), .today)
        XCTAssertEqual(DateBucket.of(date(2026, 11, 22, 23, 0), now: now, calendar: calendar), .yesterday)
        XCTAssertEqual(DateBucket.of(date(2026, 11, 17, 12, 0), now: now, calendar: calendar), .week)
        XCTAssertEqual(DateBucket.of(date(2026, 11, 1, 12, 0), now: now, calendar: calendar), .earlier)
        XCTAssertEqual(DateBucket.of(nil, now: now, calendar: calendar), .earlier)
    }
}

/// A backend whose replies the test finishes by hand.
@MainActor
private final class FakeBackend: ChatBackend {
    var supportsGroups: Bool { false }
    var accountName: String { "tester" }
    var photo: AccountPhoto?
    var delayPhoto = false
    var pendingPhoto: CheckedContinuation<Void, Never>?
    func accountPhoto() async -> AccountPhoto? {
        if delayPhoto { await withCheckedContinuation { pendingPhoto = $0 } }
        return photo
    }
    var sent: [String] = []
    var replies: [AsyncThrowingStream<StreamEvent, Error>.Continuation] = []

    func bots() async throws -> [BotProfile] { [BotProfile(id: "b", name: "B", look: .fallback, isChief: true)] }
    var listFailures = 0
    var directory: [ConversationSummary] = []
    func conversations(for bot: BotProfile) async throws -> [ConversationSummary] {
        if listFailures > 0 { listFailures -= 1; throw APIError.network }
        return directory
    }
    func messages(in conversation: ConversationSummary, bot: BotProfile) async throws -> [ChatMessage] { [] }
    func models() async throws -> [ModelOption] { [] }
    func send(_ text: String, messageId: String, images: [Data], to bot: BotProfile, conversation: String?, history: [ChatMessage], model: String?) -> AsyncThrowingStream<StreamEvent, Error> {
        sent.append(text)
        return AsyncThrowingStream { replies.append($0) }
    }
    func stop(conversation: String, bot: BotProfile) async {}
    func deleteConversation(_ conversation: ConversationSummary, bot: BotProfile) async throws {}
    func transcribe(_ audio: Data) async throws -> String? { nil }
    func speech(for text: String) async throws -> Data? { nil }
    func registerPush(token: String) async {}
    func unregisterPush(token: String) async {}
    func signOut() async {}
}

@MainActor
final class QueueTests: XCTestCase {
    func testPersonalDefaultSkipsSharedAndUnknownOwnershipAndPrefersActivePersonalThread() {
        func row(_ id: String, _ owned: Bool?, _ active: Bool) -> ConversationSummary {
            ConversationSummary(id: id, title: "", updatedAt: nil, botId: nil, owned: owned, active: active)
        }
        let shared = row("shared", false, true), old = row("unknown", nil, true)
        XCTAssertNil(ConversationSummary.personalDefault([shared, old]))
        let recent = row("recent", true, false), active = row("active", true, true)
        XCTAssertEqual(ConversationSummary.personalDefault([shared, recent, active])?.id, active.id)
    }

    func testUncommittedObservedRowsSurviveAHistoryReadAndDoNotDuplicateTheSavedUser() {
        let previous = ChatMessage(id: "old", role: .assistant, text: "previous")
        let user = ChatMessage(id: "u", role: .user, text: "question")
        let partial = ChatMessage(id: "reply", role: .assistant, text: "prefix", status: .streaming)
        let current = ChatSession.ObservedTurn(id: "turn", anchor: previous, rows: [user, partial])
        XCTAssertEqual(current.merged([previous]).map(\.id), ["old", "u", "reply"])
        XCTAssertEqual(current.merged([previous, user]).map(\.id), ["old", "u", "reply"])
        XCTAssertTrue(current.committedTail([previous, user]).allSatisfy { $0.role != .assistant })
        XCTAssertEqual(current.committedTail([previous, user, partial]).map(\.id), ["u", "reply"])
    }

    func testFirstDirectoryFailureRetriesButExplicitlyNewChatRemainsEmpty() async throws {
        let app = AppModel(), backend = FakeBackend()
        await app.use(backend)
        let bot = try XCTUnwrap(app.bots.first)
        let session = app.session(for: bot)
        backend.directory = [.init(id: "only", title: "Saved", updatedAt: nil, botId: bot.id)]
        backend.listFailures = 1
        await session.showConversation()
        XCTAssertNil(session.conversationId)
        await session.showConversation()
        XCTAssertEqual(session.conversationId, "only")
        session.newChat()
        await session.showConversation()
        XCTAssertNil(session.conversationId)
    }

    func testInterruptedSenderUsesTheDurableAnchorAndCompletesOnItsOwnUserTurn() throws {
        var mapper = ServerFrameMapper()
        guard case .events(let events) = try mapper.map(["type": "turn.started", "turn_id": "run"]),
              case .turnStarted("run")? = events.first else { return XCTFail("Missing sender turn ID") }
        let prior = ChatMessage(id: "prior", role: .assistant, text: "previous")
        let question = ChatMessage(id: "local-user", role: .user, text: "question")
        let partial = ChatMessage(id: "local-reply", role: .assistant, text: "prefix", status: .streaming)
        let turn = ChatSession.ObservedTurn(id: "run", anchor: prior, rows: [question, partial])
        let other = ChatMessage(id: "other", role: .assistant, text: "previous completed turn")
        let savedUser = ChatMessage(id: "saved-user", role: .user, text: "question")
        let savedReply = ChatMessage(id: "saved-reply", role: .assistant, text: "prefix and complete response")
        XCTAssertFalse(turn.hasCommittedReply([prior, other, savedUser]))
        XCTAssertEqual(turn.merged([prior, savedUser]).last?.id, "local-reply")
        XCTAssertTrue(turn.hasCommittedReply([prior, savedUser, savedReply]))
    }

    func testInterruptedDecisionCompletesWithoutAPersistedAnswerBubble() {
        let baseline = ChatMessage(id: "saved", role: .assistant, text: "Question")
        let partial = ChatMessage(id: "live", role: .assistant, text: "The ans", status: .streaming)
        let turn = ChatSession.ObservedTurn(id: "run", anchor: baseline, rows: [partial], ended: true, resumed: true)
        XCTAssertFalse(turn.hasCommittedReply([baseline]))
        var extended = baseline
        extended.text += "\n\nThe answer"
        XCTAssertTrue(turn.hasCommittedReply([extended]))
        XCTAssertTrue(turn.hasCommittedReply([baseline, ChatMessage(id: "new", role: .assistant, text: "The answer")]))
    }

    func testIdleBeforeFirstTokenSettlesEmptyPlaceholderOnlyAfterHistoryRetries() {
        let user = ChatMessage(id: "q", role: .user, text: "question")
        let empty = ChatMessage(id: "reply", role: .assistant, text: "", status: .streaming)
        var turn = ChatSession.ObservedTurn(id: "run", anchor: nil, rows: [user, empty], ended: true)
        XCTAssertFalse(turn.hasCommittedReply([user]))
        turn.lastHistoryRetry = true
        XCTAssertTrue(turn.hasCommittedReply([user]))
        turn.rows[1].thinking = "already received"
        XCTAssertFalse(turn.hasCommittedReply([user]))
    }

    func testHistoryPageOverlapPreservesOrderAndReplacesTheCurrentVersion() {
        let old: [[String: Any]] = [["id": "a"], ["history_seq": 2, "content": "partial"]]
        let new: [[String: Any]] = [["history_seq": 2, "content": "finished"], ["id": "b"]]
        let rows = ChatSession.joinHistory(older: old, newer: new)
        XCTAssertEqual(rows.count, 3)
        XCTAssertEqual(rows[1]["content"] as? String, "finished")
        XCTAssertEqual(rows[2]["id"] as? String, "b")
    }

    func testRetryHistorySaveKeepsReplyAndDoesNotRunModelAgain() async throws {
        let app = AppModel()
        let backend = FakeBackend()
        await app.use(backend)
        app.allowAISharing(with: app.aiRecipient!)
        let chat = app.session(for: app.bots[0])
        chat.send("question")
        let reply = try XCTUnwrap(backend.replies.first)
        reply.yield(.text("answer"))
        reply.yield(.savingHistory)
        for _ in 0..<50 where !chat.isSavingHistory { try await Task.sleep(for: .milliseconds(20)) }
        XCTAssertTrue(chat.isSavingHistory)
        chat.stop()
        XCTAssertTrue(chat.isStreaming)
        var saves = 0
        reply.finish(throwing: LynxceBackend.HistorySaveError(retry: {
            saves += 1
            if saves == 1 { throw APIError.network }
        }))
        for _ in 0..<50 where chat.isStreaming { try await Task.sleep(for: .milliseconds(20)) }
        let id = try XCTUnwrap(chat.unsavedReplies.keys.first)
        let next = LynxceBackend.chatBody(text: "follow-up", images: [], bot: chat.bot, history: chat.messages,
                                          sessionId: "thread", model: nil)
        let context = try XCTUnwrap(next["messages"] as? [[String: String]])
        XCTAssertEqual(context.suffix(3).compactMap { $0["content"] }, ["question", "answer", "follow-up"])
        await chat.retrySaving(id)
        XCTAssertNotNil(chat.unsavedReplies[id])
        await chat.retrySaving(id)
        await chat.retrySaving(id)
        XCTAssertEqual(saves, 2)
        XCTAssertEqual(backend.sent, ["question"])
        XCTAssertNil(chat.unsavedReplies[id])
        XCTAssertEqual(chat.messages.last?.text, "answer")
        XCTAssertEqual(chat.messages.last?.status, .done)
    }

    func testRegenerateStaysUnavailableWhileManualHistoryRetryIsInFlight() async throws {
        let app = AppModel()
        let backend = FakeBackend()
        await app.use(backend)
        app.allowAISharing(with: app.aiRecipient!)
        let chat = app.session(for: app.bots[0])
        chat.send("question")
        let stream = try XCTUnwrap(backend.replies.first)
        var release: CheckedContinuation<Void, Never>?
        var acknowledged = false
        let failure = LynxceBackend.HistorySaveError(isPending: { !acknowledged }, canRetry: { release == nil }) {
            await withCheckedContinuation { release = $0 }
            acknowledged = true
        }
        stream.yield(.text("answer"))
        stream.finish(throwing: failure)
        while chat.isStreaming { await Task.yield() }
        let id = try XCTUnwrap(chat.unsavedReplies.keys.first)
        let saving = Task { await chat.retrySaving(id) }
        while release == nil { await Task.yield() }
        XCTAssertNotNil(chat.unsavedReplies[id])
        chat.retry()
        XCTAssertEqual(backend.sent, ["question"])
        release?.resume()
        await saving.value
        XCTAssertTrue(chat.unsavedReplies.isEmpty)
    }

    func testAccountPhotoBelongsToTheActiveSession() async {
        let app = AppModel()
        let first = FakeBackend()
        first.photo = AccountPhoto.direct(["id": "a", "displayName": "  林一 ", "avatarUrl": "https://photos.example/a"], accountId: "a")
        await app.use(first)
        await app.photoRefresh?.value
        let local = AccountPhoto.localAvatar(["id": 7, "avatar_url": "/api/users/7/avatar?v=123"])
        XCTAssertEqual(local?.path, "/api/users/7/avatar")
        XCTAssertEqual(local?.query, ["v": "123"])
        for wrong in ["/api/users/8/avatar?v=123", "//elsewhere.example/api/users/7/avatar", "/api/users/7/avatar?v=1&u=2"] {
            XCTAssertNil(AccountPhoto.localAvatar(["id": 7, "avatar_url": wrong]))
        }
        XCTAssertEqual(app.accountSummary.name, "林一")
        XCTAssertEqual(app.accountSummary.avatarURL?.host, "photos.example")
        XCTAssertNil(AccountPhoto.direct(["id": "a", "avatarUrl": "https://photos.example/a"], accountId: "b"))

        let next = FakeBackend()
        next.photo = AccountPhoto.cloud(["connected": true, "display_name": "Zoe", "avatar_url": "file:///private/a"])
        await app.use(next)
        await app.photoRefresh?.value
        XCTAssertEqual(app.accountSummary.name, "Zoe")
        XCTAssertNil(app.accountSummary.avatarURL)
        next.photo = AccountPhoto.cloud(["connected": true, "display_name": "Zoe", "avatar_url": "https://photos.example/b"])
        await app.refresh()
        await app.photoRefresh?.value
        XCTAssertEqual(app.accountSummary.avatarURL?.path, "/b")
        next.photo = AccountPhoto.cloud(["connected": false, "avatar_url": "https://photos.example/b"])
        await app.refresh()
        await app.photoRefresh?.value
        XCTAssertNil(app.accountSummary.avatarURL)
        await app.signOut()
        XCTAssertNil(app.accountPhotoURL)
    }

    func testSlowPhotoDoesNotBlockAccountStartupOrLeakIntoNextSession() async {
        let app = AppModel()
        let first = FakeBackend()
        first.delayPhoto = true
        first.photo = AccountPhoto(name: "first", url: "https://photos.example/first")
        await app.use(first)
        XCTAssertEqual(app.phase, .ready)
        XCTAssertFalse(app.bots.isEmpty)
        XCTAssertNil(app.accountPhotoURL)
        let oldRequest = app.photoRefresh
        let second = FakeBackend()
        second.photo = AccountPhoto(name: "next", url: nil)
        await app.use(second)
        await app.photoRefresh?.value
        first.pendingPhoto?.resume()
        await oldRequest?.value
        XCTAssertEqual(app.accountName, "next")
        XCTAssertNil(app.accountPhotoURL)
    }

    func testAIConsentBlocksBeforeAllowAndAfterWithdrawalOrAccountChange() async throws {
        let app = AppModel()
        let backend = FakeBackend()
        await app.use(backend)
        let chat = app.session(for: app.bots[0])
        chat.send("private", images: [Data([1, 2])])
        XCTAssertTrue(backend.sent.isEmpty)
        let recipient = try XCTUnwrap(app.aiRecipient)
        app.allowAISharing(with: .init(destination: "another endpoint", official: false))
        XCTAssertFalse(app.allowsAISharing)
        app.allowAISharing(with: recipient)
        chat.send("allowed")
        XCTAssertEqual(backend.sent, ["allowed"])
        app.revokeAISharing()
        chat.send("withdrawn")
        XCTAssertEqual(backend.sent, ["allowed"])
        app.allowAISharing(with: recipient)
        await app.use(FakeBackend())
        XCTAssertFalse(app.allowsAISharing)
    }

    func testAIConsentSurvivesRelaunchButNotANewSignIn() async throws {
        let first = AppModel()
        let backend = FakeBackend()
        await first.use(backend)
        first.allowAISharing(with: try XCTUnwrap(first.aiRecipient))
        // Reopening the app restores the same sign-in without asking again.
        let relaunched = AppModel()
        await relaunched.use(FakeBackend(), rememberSelection: false)
        XCTAssertTrue(relaunched.allowsAISharing)
        // Signing in again asks again, and so does the next launch.
        await relaunched.use(FakeBackend())
        XCTAssertFalse(relaunched.allowsAISharing)
        let later = AppModel()
        await later.use(FakeBackend(), rememberSelection: false)
        XCTAssertFalse(later.allowsAISharing)
    }

    func testPreparingAndFailedBotsDoNotSend() async {
        let app = AppModel()
        let backend = FakeBackend()
        await app.use(backend)
        app.allowAISharing(with: app.aiRecipient!)
        let chat = app.session(for: app.bots[0])
        chat.bot.preparing = true
        chat.send("preparing")
        chat.bot.preparing = false
        chat.bot.state = "failed"
        chat.send("failed")
        XCTAssertTrue(backend.sent.isEmpty)
        XCTAssertTrue(chat.messages.isEmpty)
        XCTAssertTrue(chat.queued.isEmpty)
    }

    func testMessagesWrittenDuringAReplyAreSentInOrderAfterIt() async throws {
        let app = AppModel()
        let backend = FakeBackend()
        await app.use(backend)
        app.allowAISharing(with: app.aiRecipient!)
        app.notifyOnReply = false
        let chat = app.session(for: app.bots[0])
        chat.send("one")
        XCTAssertTrue(chat.isStreaming)
        chat.send("two")
        chat.send("three")
        XCTAssertEqual(chat.queued.map(\.text), ["two", "three"])
        XCTAssertEqual(backend.sent, ["one"])

        backend.replies[0].yield(.text("hi"))
        backend.replies[0].finish()
        for _ in 0..<50 where backend.sent.count < 2 { try await Task.sleep(for: .milliseconds(20)) }
        XCTAssertEqual(backend.sent, ["one", "two"])
        XCTAssertEqual(chat.queued.map(\.text), ["three"])

        chat.unqueue(chat.queued[0])
        backend.replies[1].finish()
        for _ in 0..<50 where chat.isStreaming { try await Task.sleep(for: .milliseconds(20)) }
        XCTAssertEqual(backend.sent, ["one", "two"])
        XCTAssertEqual(chat.messages.filter { $0.role == .user }.map(\.text), ["one", "two"])
    }
}

@MainActor
final class SoftCharacterTests: XCTestCase {
    func testSoftCharactersMergeLikeTheDashboard() throws {
        let url = try XCTUnwrap(Bundle(for: SoftCharacterTests.self).url(forResource: "soft-characters", withExtension: "json")
            ?? Bundle.main.url(forResource: "soft-characters", withExtension: "json"))
        let soft = Characters.parse(try Data(contentsOf: url))
        XCTAssertEqual(soft.order, ["orb", "heart", "sparkle", "drop", "cloud", "bean"])
        let drop = try XCTUnwrap(soft.shapes["drop"])
        XCTAssertTrue(drop.flat)
        XCTAssertNil(drop.shade)
        XCTAssertEqual(drop.eyes.count, 2)
        XCTAssertFalse(drop.body.boundingRect.isEmpty)
        let merged = Characters.library
        XCTAssertEqual(Array(merged.order.prefix(6)), soft.order)
        XCTAssertNotNil(merged.shapes["acorn"])
        XCTAssertEqual(Array(merged.inkOrder.prefix(6)), ["red", "orange", "green", "blue", "violet", "black"])
        XCTAssertNotEqual(Characters.ink("black", dark: true), Characters.ink("black", dark: false))
    }
}

@MainActor
final class StarsTests: XCTestCase {
    func testStarCountsReadLikeTheWebsite() {
        XCTAssertEqual(GitHubStars.format(6), "6")
        XCTAssertEqual(GitHubStars.format(999), "999")
        XCTAssertEqual(GitHubStars.format(1000), "1k")
        XCTAssertEqual(GitHubStars.format(1234), "1.23k")
        XCTAssertEqual(GitHubStars.format(12_400), "12.4k")
        XCTAssertEqual(GitHubStars.format(12_000), "12k")
    }
}

@MainActor
final class AppUpdaterTests: XCTestCase {
    private let key = Curve25519.Signing.PrivateKey()

    private func signed(_ manifest: [String: Any]) throws -> (Data, String) {
        let body = try JSONSerialization.data(withJSONObject: manifest)
        return (body, try key.signature(for: body).base64EncodedString())
    }

    private var publicKey: String { key.publicKey.rawRepresentation.base64EncodedString() }

    private func manifest(stable: String?, beta: String?, rollout: Int = 100, minimum: String? = nil) -> [String: Any] {
        func entry(_ v: String) -> [String: Any] {
            var ios: [String: Any] = ["url": "https://apps.apple.com/app/id1", "version": v]
            if let minimum { ios["min_version"] = minimum }
            return ["version": "1.0.\(v.split(separator: ".").last ?? "0")", "rollout": rollout, "assets": ["ios": ios]]
        }
        var channels: [String: Any] = [:]
        if let stable { channels["stable"] = entry(stable) }
        if let beta { channels["beta"] = entry(beta) }
        return ["schema": 1, "product": "octop-bot", "channels": channels]
    }

    func testSignatureMustMatchTheExactBytes() throws {
        let (body, signature) = try signed(manifest(stable: "0.2.0", beta: nil))
        XCTAssertNotNil(try AppUpdater.verify(body, signature: signature, publicKey: publicKey))
        XCTAssertThrowsError(try AppUpdater.verify(body + Data(" ".utf8), signature: signature, publicKey: publicKey))
        XCTAssertThrowsError(try AppUpdater.verify(body, signature: signature, publicKey: AppUpdater.publicKey))
        XCTAssertThrowsError(try AppUpdater.verify(body, signature: "nope", publicKey: publicKey))
    }

    func testSelectionFollowsChannelVersionAndRollout() {
        let m = manifest(stable: "0.2.0", beta: "0.3.0")
        XCTAssertEqual(AppUpdater.select(m, installed: "0.1.0", receiveBeta: false, installId: "a")?.version, "0.2.0")
        XCTAssertEqual(AppUpdater.select(m, installed: "0.1.0", receiveBeta: true, installId: "a")?.version, "0.3.0")
        XCTAssertNil(AppUpdater.select(m, installed: "0.2.0", receiveBeta: false, installId: "a"))
        XCTAssertNil(AppUpdater.select(manifest(stable: "0.2.0", beta: nil, rollout: 0), installed: "0.1.0", receiveBeta: false, installId: "a"))
        XCTAssertEqual(AppUpdater.select(manifest(stable: "0.2.0", beta: nil, minimum: "0.1.5"), installed: "0.1.0", receiveBeta: false, installId: "a")?.urgent, true)
        XCTAssertEqual(AppUpdater.compare("0.10.0", "0.9.1"), .orderedDescending)
        XCTAssertEqual(AppUpdater.bucket(installId: "a", version: "1.0.4"), AppUpdater.bucket(installId: "a", version: "1.0.4"))
        let inside = (0..<1000).filter { AppUpdater.bucket(installId: "id-\($0)", version: "1.0.4") < 30 }.count
        XCTAssertTrue((220...380).contains(inside), "about 30 % expected, got \(inside)")
    }
}

/// A Lynxce wallet that sells packs and has App Store purchases switched on, counting what is asked.
private final class SellingAccount: CreditAccount {
    var signupCredits: Double?
    var signupExpiryDay: String?
    let token = UUID()
    var enabled = true
    var offline = false
    var delivered: Set<UInt64> = []
    var attempted: Set<UInt64> = []

    func wallet() async throws -> Wallet { Wallet(credits: 50, accountId: "a1") }
    func creditPacks() async throws -> (packs: [LynxceBackend.CreditPack], enabled: Bool) {
        let packs = [5000, 10000, 52500, 110000].map { amount in
            LynxceBackend.CreditPack(id: String(amount), name: "Credits", credits: Double(amount),
                                     productId: "cn.lynxce.octopbot.credits." + String(amount))
        }
        return (packs, enabled)
    }
    func purchaseIntent(packId: String) async throws -> (productId: String, accountToken: UUID) {
        ("cn.lynxce.octopbot.credits." + packId, token)
    }
    func submitTransaction(_ signedTransaction: String) async throws -> CreditReceipt {
        // The fixture only inspects the local StoreKit payload. Lynxce verifies the JWS in production.
        let parts = signedTransaction.split(separator: ".")
        guard parts.count == 3 else { throw APIError.network }
        var payload = String(parts[1]).replacingOccurrences(of: "-", with: "+").replacingOccurrences(of: "_", with: "/")
        payload += String(repeating: "=", count: (4 - payload.count % 4) % 4)
        guard let data = Data(base64Encoded: payload),
              let row = try JSONSerialization.jsonObject(with: data) as? [String: Any],
              let id = row["transactionId"] as? String, let number = UInt64(id),
              let product = row["productId"] as? String else { throw APIError.network }
        attempted.insert(number)
        guard !offline else { throw APIError.network }
        guard (row["appAccountToken"] as? String).flatMap(UUID.init(uuidString:)) == token else {
            throw APIError(kind: .rejected, status: 403, message: nil, code: "apple_account_token_mismatch")
        }
        let first = delivered.insert(number).inserted
        return try CreditReceipt(["transactionId": id, "productId": product,
                                  "outcome": ["status": first ? "fulfilled" : "duplicate", "orderId": "test-order"]])
    }
    func requestDeletion() async throws -> Int? { nil }
}

@MainActor
final class CloudComputerTests: XCTestCase {
    /// A file on a cloud computer that is off, and no computer slot free: the phone's own words, which
    /// point at the computer icon, rather than whatever the server sent.
    func testComputerOffAndBusyHaveTheirOwnText() {
        XCTAssertEqual(APIError.from(status: 409, message: "server text", code: "BOT_COMPUTER_OFF").errorDescription, L("error.computerOff"))
        XCTAssertEqual(APIError.from(status: 503, message: "server text", code: "BOT_COMPUTER_BUSY").errorDescription, L("error.computerBusy"))
        XCTAssertEqual(APIError.from(status: 409, message: "server text", code: "OTHER").errorDescription, "server text")
        XCTAssertNotEqual(L("computer.starting"), "computer.starting")
    }
}

@MainActor
final class CreditTests: XCTestCase {

    private func purchaseSession() async throws -> SKTestSession {
        let file = try XCTUnwrap(Bundle(for: Self.self).url(forResource: "CreditPacks", withExtension: "storekit"))
        let session = try SKTestSession(contentsOf: file)
        session.resetToDefaultState()
        session.askToBuyEnabled = false
        session.disableDialogs = true
        session.clearTransactions()
        try await session.setSimulatedError(nil, forAPI: .purchase)
        return session
    }

    func testCatalogHonorsServerSwitch() async {
        let account = SellingAccount()
        account.enabled = false
        let store = CreditStore()
        store.start(account: { account }, credited: {})
        await store.load()
        XCTAssertEqual(store.phase, .unavailable)
        XCTAssertTrue(store.offers.isEmpty)
    }

    func testStoreKitPurchaseAndRetryAfterAccountSwitch() async throws {
        let session = try await purchaseSession()
        defer { session.clearTransactions(); session.resetToDefaultState() }
        let purchaser = SellingAccount()
        var current = purchaser
        let store = CreditStore()
        store.start(account: { current }, credited: {})
        await store.load()
        let prices = ["5000": "9.99", "10000": "19.99", "52500": "99.99", "110000": "199.99"]
        XCTAssertEqual(Set(store.offers.map(\.id)), Set(prices.keys))
        for item in store.offers {
            XCTAssertEqual(item.product.id, "cn.lynxce.octopbot.credits." + item.id)
            XCTAssertEqual(item.product.price, prices[item.id].flatMap { Decimal(string: $0) })
            XCTAssertEqual(item.product.type, .consumable)
        }
        let offer = try XCTUnwrap(store.offers.first)
        XCTAssertEqual(offer.product.price, Decimal(string: "9.99"))
        XCTAssertEqual(offer.product.type, .consumable)
        let purchase = await store.buy(offer)
        XCTAssertTrue(purchase == .credited || purchase == .recorded)
        XCTAssertEqual(purchaser.delivered.count, 1)

        // Exercise a distinct transaction even if StoreKit briefly replays the previous purchase.
        let nextOffer = try XCTUnwrap(store.offers.first { $0.id != offer.id })
        purchaser.offline = true
        let offlinePurchase = await store.buy(nextOffer)
        XCTAssertEqual(offlinePurchase, .failed(L("credits.deliveryPending")))
        let undelivered = try XCTUnwrap(purchaser.attempted.subtracting(purchaser.delivered).first)
        let other = SellingAccount()
        current = other
        let staleOffer = await store.buy(nextOffer)
        XCTAssertEqual(staleOffer, .failed(L("credits.unavailable")))
        // StoreKit publishes the unfinished transaction asynchronously after the purchase sheet closes.
        for _ in 0..<40 where !other.attempted.contains(undelivered) {
            await store.flush()
            try await Task.sleep(for: .milliseconds(100))
        }
        XCTAssertTrue(other.attempted.contains(undelivered))
        XCTAssertTrue(other.delivered.isEmpty)
        purchaser.offline = false
        current = purchaser
        await store.flush()
        await store.flush()
        XCTAssertEqual(purchaser.delivered.count, 2)
        var unfinished = 0
        for await verification in Transaction.unfinished where verification.unsafePayloadValue.productID == nextOffer.product.id {
            unfinished += 1
        }
        XCTAssertEqual(unfinished, 0)
    }

    func testRepeatPurchaseOfSamePackAfterFirstDelivery() async throws {
        let session = try await purchaseSession()
        defer { session.clearTransactions(); session.resetToDefaultState() }
        let owner = SellingAccount()
        let productID = "cn.lynxce.octopbot.credits.5000"
        var signedIn = owner
        let store = CreditStore()
        store.start(account: { signedIn }, credited: {})
        // Buy through the app first so its StoreKit client is attached to this session before
        // the test controller creates the second, off-device purchase.
        await store.load()
        let offer = try XCTUnwrap(store.offers.first { $0.product.id == productID })
        let purchase = await store.buy(offer)
        XCTAssertTrue(purchase == .credited || purchase == .recorded)
        let firstID = try XCTUnwrap(owner.delivered.first)
        XCTAssertEqual(owner.delivered, [firstID])
        var firstUnfinished = true
        for _ in 0..<40 where firstUnfinished {
            firstUnfinished = false
            for await result in Transaction.unfinished where result.unsafePayloadValue.id == firstID { firstUnfinished = true }
            if firstUnfinished { try await Task.sleep(for: .milliseconds(100)) }
        }
        guard !firstUnfinished else { return XCTFail("StoreKit still has the first purchase in its unfinished queue") }

        owner.offline = true
        let second = try await session.buyProduct(identifier: productID, options: [.appAccountToken(owner.token)])
        XCTAssertNotEqual(firstID, second.id)
        let other = SellingAccount()
        signedIn = other
        for _ in 0..<40 where !other.attempted.contains(second.id) {
            await store.flush()
            try await Task.sleep(for: .milliseconds(100))
        }
        XCTAssertTrue(other.attempted.contains(second.id))
        XCTAssertTrue(other.delivered.isEmpty)
        signedIn = owner
        owner.offline = false
        await store.flush()
        await store.flush()
        XCTAssertEqual(owner.delivered, [firstID, second.id])
    }

    func testOnlyOfficialCloudCanAcknowledgeApplePurchases() throws {
        func supports(_ address: String, cloud: Bool = true) throws -> Bool {
            let base = try XCTUnwrap(URL(string: address))
            return ServerBackend(session: .init(baseURL: base, token: "", displayName: "", cloud: cloud))
                .supportsAppStorePurchases
        }
        XCTAssertTrue(try supports("https://bot.lynxce.cn"))
        XCTAssertTrue(try supports("https://bot.lynxce.cn:443/"))
        XCTAssertFalse(try supports("https://bot.lynxce.cn", cloud: false))
        for address in ["http://bot.lynxce.cn", "https://cloud.example", "https://bot.lynxce.cn:8443",
                        "https://bot.lynxce.cn/tenant", "https://bot.lynxce.cn/?tenant=2"] {
            XCTAssertFalse(try supports(address))
        }
    }

    func testStoreKitCancelledAndPendingPurchases() async throws {
        let session = try await purchaseSession()
        defer { session.clearTransactions(); session.resetToDefaultState() }
        let account = SellingAccount()
        let store = CreditStore()
        store.start(account: { account }, credited: {})
        await store.load()
        let offer = try XCTUnwrap(store.offers.first)
        try await session.setSimulatedError(.generic(.userCancelled), forAPI: .purchase)
        let cancelled = await store.buy(offer)
        XCTAssertEqual(cancelled, .cancelled)
        try await session.setSimulatedError(nil, forAPI: .purchase)
        session.askToBuyEnabled = true
        let pending = await store.buy(offer)
        XCTAssertEqual(pending, .pending)
        XCTAssertTrue(account.delivered.isEmpty)
        let requested = try XCTUnwrap(session.allTransactions().last)
        try session.approveAskToBuyTransaction(identifier: requested.identifier)
        for _ in 0..<30 where account.delivered.isEmpty {
            await store.flush()
            try await Task.sleep(for: .milliseconds(100))
        }
        XCTAssertEqual(account.delivered.count, 1)
    }

    func testAccountAPIRejectsRedirectBeforeFollowingIt() throws {
        let endpoint = URL(string: "https://bot.lynxce.cn/api/octop-bot/wallet/apple/transaction")!
        let delegate = NoAPIRedirect()
        let task = URLSession.shared.dataTask(with: endpoint)
        defer { task.cancel() }
        for code in [301, 302, 303, 307, 308] {
            let response = try XCTUnwrap(HTTPURLResponse(url: endpoint, statusCode: code, httpVersion: nil, headerFields: nil))
            let called = expectation(description: "Reject redirect")
            delegate.urlSession(.shared, task: task, willPerformHTTPRedirection: response,
                                newRequest: URLRequest(url: endpoint.appendingPathComponent("other"))) { selected in
                XCTAssertNil(selected)
                called.fulfill()
            }
            wait(for: [called], timeout: 1)
        }
    }

    func testAcceptedResponseRequiresFulfillmentEvidence() throws {
        func receipt(_ outcome: [String: Any]) throws -> CreditReceipt.Result {
            try CreditReceipt(["transactionId": "123", "productId": "p", "outcome": outcome]).result
        }
        XCTAssertThrowsError(try CreditReceipt(["ok": true]))
        XCTAssertEqual(try receipt(["status": "fulfilled"]), .retry)
        XCTAssertEqual(try receipt(["orderId": " ", "status": "fulfilled"]), .retry)
        XCTAssertEqual(try receipt(["orderId": "1", "status": "fulfilled"]), .credited)
        XCTAssertEqual(try receipt(["orderId": "1", "status": "fulfilled", "creditsSuppressed": "sandbox"]), .suppressed)
        XCTAssertEqual(try receipt(["orderId": "1", "status": "duplicate"]), .recorded)
        XCTAssertEqual(try receipt(["orderId": "1", "status": "revoked"]), .reversed)
        XCTAssertEqual(try receipt(["status": "blocked"]), .retry)
        XCTAssertEqual(try receipt(["status": "ignored"]), .retry)
    }

    func testBalanceIsTheWalletNotAMemberAllowance() {
        XCTAssertEqual(LynxceBackend.credits(inQuota: ["creditsRemaining": 1280.5, "effectiveCreditsRemaining": 10]), 1280.5)
        XCTAssertNil(LynxceBackend.credits(inQuota: ["balance": 3]))
        XCTAssertEqual(LynxceBackend.credits(inQuota: ["creditsRemaining": 0, "availableCredits": 7700]), 7700)
        XCTAssertEqual(LynxceBackend.formatCredits(12800), "12,800")
        XCTAssertEqual(LynxceBackend.formatCredits(12.5), "12.50")
        XCTAssertEqual(LynxceBackend.formatCredits(12), "12")
        XCTAssertEqual(LynxceBackend.formatCredits(0.29), "0.29")
        XCTAssertEqual(LynxceBackend.formatCredits(999.99), "999.99")
        XCTAssertEqual(LynxceBackend.formatCredits(4_454_029.04), "4,454,029")
        XCTAssertEqual(LynxceBackend.formatCredits(1000.99), "1,000")
    }

    func testOutOfCreditsIsToldApartFromFailures() {
        XCTAssertEqual(ServerFrameMapper.error(["type": "error", "message": "x", "error_code": "BOT_CLOUD_CREDITS_REQUIRED"]).kind, .credits)
        XCTAssertEqual(ServerFrameMapper.error(["type": "error", "message": "x"]).kind, .server)
        var mapper = ServerFrameMapper()
        XCTAssertThrowsError(try mapper.map(["type": "error", "error_code": "BOT_CLOUD_CREDITS_REQUIRED"])) { error in
            XCTAssertEqual((error as? APIError)?.kind, .credits)
        }
        XCTAssertEqual(APIError.from(status: 402, message: nil).kind, .credits)
        XCTAssertEqual(APIError.from(status: 400, message: nil, code: "BOT_CLOUD_CREDITS_REQUIRED").kind, .credits)
        XCTAssertEqual(HTTP.errorCode(Data(#"{"error":{"code":"BOT_CLOUD_CREDITS_REQUIRED","message":"m"}}"#.utf8)), "BOT_CLOUD_CREDITS_REQUIRED")
        XCTAssertTrue(LynxceBackend.isCreditError(["code": 402, "message": "no credits"]))
        XCTAssertFalse(LynxceBackend.isCreditError(["code": "rate_limited"]))

        let rows: [[String: Any]] = [
            ["role": "user", "content": "go"],
            ["role": "assistant", "content": [], "status": "error", "error_code": "BOT_CLOUD_CREDITS_REQUIRED"],
        ]
        let messages = ServerBackend.history(rows)
        XCTAssertEqual(messages.count, 2)
        XCTAssertEqual(messages[1].status, .outOfCredits)
    }

    func testDailyLimitIsNotOutOfCredits() {
        XCTAssertEqual(ServerFrameMapper.error(["type": "error", "error_code": "BOT_LYNXCE_DAILY_LIMIT"]).kind, .dailyLimit)
        XCTAssertEqual(APIError.from(status: 429, message: nil, code: "BOT_LYNXCE_DAILY_LIMIT").kind, .dailyLimit)
        // Direct Lynxce can send the cap as a 402; it must not become "out of credits".
        let body = Data(#"{"code":402,"message":"limit","data":{"code":"api_key_credit_limit_reached"}}"#.utf8)
        XCTAssertThrowsError(try LynxceBackend.unwrap(body, status: 200)) { XCTAssertEqual(($0 as? APIError)?.kind, .dailyLimit) }
        XCTAssertThrowsError(try LynxceBackend.unwrap(body, status: 402)) { XCTAssertEqual(($0 as? APIError)?.kind, .dailyLimit) }
        XCTAssertThrowsError(try LynxceBackend.parseChunk(#"{"error":{"code":"api_key_credit_limit_reached","message":"m"}}"#)) {
            XCTAssertEqual(($0 as? APIError)?.kind, .dailyLimit)
        }
        XCTAssertEqual(APIError.from(status: 402, message: nil, code: nil).kind, .credits)
        let rows: [[String: Any]] = [
            ["role": "user", "content": "go"],
            ["role": "assistant", "content": [], "status": "error", "error_code": "BOT_LYNXCE_DAILY_LIMIT"],
        ]
        XCTAssertEqual(ServerBackend.history(rows).last?.status, .dailyLimit)
    }

    func testServerMessageLinksAreTappable() {
        let message = "灵策积分不足，到 https://admin.lynxce.cn/recharge 充值后就能继续。"
        let links = LinkedText.links(in: message)
        XCTAssertEqual(links.map(\.url.absoluteString), ["https://admin.lynxce.cn/recharge"])
        XCTAssertEqual(String(LinkedText.attributed(message).characters), message)
        XCTAssertFalse(LinkedText.hasLink("灵策积分不足"))
    }

    func testUsageSummaryParses() {
        let usage = ServerBackend.UsageSummary.parse([
            "total_tokens": 1500, "model_calls": 3,
            "buckets": [["key": "a1", "label": "Chief", "total_tokens": 1200], ["key": "a2", "label": "", "total_tokens": 300], ["key": "z", "total_tokens": 0]],
        ])
        XCTAssertEqual(usage.totalTokens, 1500)
        XCTAssertEqual(usage.modelCalls, 3)
        XCTAssertEqual(usage.buckets.map(\.label), ["Chief", "a2"])
        XCTAssertEqual(LynxceBackend.formatCount(1_234_567), "1,234,567")
    }

    func testNamesNeverShowInternalIds() {
        XCTAssertEqual(ServerBackend.displayName(["username": "sso_abc"]), "")
        XCTAssertEqual(ServerBackend.displayName(["username": "owner", "display_name": "138****5678"]), "138****5678")
        let server = ServerBackend(session: .init(baseURL: URL(string: "https://bot.lynxce.cn")!, token: "t", displayName: "", cloud: true))
        XCTAssertEqual(server.accountName, L("account.genericName"))
        let lynxce = LynxceBackend(grant: .init(accountId: "acc_123", displayName: nil, accessToken: "a", refreshToken: "r"))
        XCTAssertEqual(lynxce.accountName, L("account.genericName"))
    }

    func testOnlyPacksWithAnAppStoreProductAreListed() {
        let data: [String: Any] = [
            "packages": [
                ["id": "p1", "name": "Small", "credits": 1000, "appleProductId": "cn.lynxce.octopbot.credits.1000"],
                ["id": "p2", "name": "Web only", "credits": 5000],
            ],
            "payment": ["apple": ["enabled": true]],
        ]
        let (packs, enabled) = LynxceBackend.creditPacks(from: data)
        XCTAssertTrue(enabled)
        XCTAssertEqual(packs, [LynxceBackend.CreditPack(id: "p1", name: "Small", credits: 1000, productId: "cn.lynxce.octopbot.credits.1000")])
        XCTAssertFalse(LynxceBackend.creditPacks(from: ["packages": []]).enabled)
    }

    func testOnlyThisAppsProductsAreDelivered() {
        XCTAssertTrue(CreditStore.isCreditPack("cn.lynxce.octopbot.credits.5000"))
        XCTAssertFalse(CreditStore.isCreditPack("cn.lynxce.octopbot.credits.1000"))
        XCTAssertFalse(CreditStore.isCreditPack("cn.lynxce.omni.credits.1000"))
        XCTAssertFalse(CreditStore.isCreditPack("cn.lynxce.octopbot"))
    }

    func testOnlyFinalRefusalsFinishATransaction() throws {
        let body = #"{"error":{"code":"apple_sandbox_rejected","message":"no sandbox"}}"#
        var refused: APIError?
        XCTAssertThrowsError(try LynxceBackend.unwrap(Data(body.utf8), status: 403)) { refused = $0 as? APIError }
        XCTAssertEqual(refused?.code, "apple_sandbox_rejected")
        XCTAssertTrue(CreditStore.isFinalRefusal(try XCTUnwrap(refused)))
        // Bought while another Lynxce account was signed in: stays queued for that account.
        for code in ["apple_account_token_mismatch", "apple_transaction_owned_by_other_account"] {
            XCTAssertFalse(CreditStore.isFinalRefusal(APIError(kind: .rejected, status: 403, message: nil, code: code)))
        }
        let noToken = APIError(kind: .rejected, status: 409, message: nil, code: "apple_account_token_missing")
        XCTAssertTrue(CreditStore.isFinalRefusal(noToken))
        // Not configured yet, or offline: tried again later.
        XCTAssertFalse(CreditStore.isFinalRefusal(APIError(kind: .rejected, status: 409, message: nil, code: "apple_product_unknown")))
        XCTAssertFalse(CreditStore.isFinalRefusal(.network))
    }
}

@MainActor
final class CloudTests: XCTestCase {
    func testCloudIsRecognisedFromServerInfo() {
        XCTAssertTrue(ServerBackend.isCloudInfo(["product": "octop-bot", "edition": "cloud"]))
        XCTAssertFalse(ServerBackend.isCloudInfo(["product": "octop-bot", "edition": "web"]))
        XCTAssertFalse(ServerBackend.isCloudInfo(["edition": "cloud"]))
    }

    func testOnlyWorkspaceDownloadsAreOpenedWithTheSession() {
        XCTAssertTrue(ServerBackend.isWorkspaceDownload(URL(string: "/api/agents/AbC123/workspace/download?path=outbound/a.pdf")!))
        XCTAssertFalse(ServerBackend.isWorkspaceDownload(URL(string: "https://example.com/api/agents/A/workspace/download?path=x")!))
        XCTAssertFalse(ServerBackend.isWorkspaceDownload(URL(string: "/api/agents/A/workspace/tree")!))
    }

    func testIntentsParseFromEitherRoute() throws {
        let token = UUID()
        let intent = try LynxceBackend.intent(from: ["productId": "cn.lynxce.octopbot.credits.1000", "appAccountToken": token.uuidString])
        XCTAssertEqual(intent.productId, "cn.lynxce.octopbot.credits.1000")
        XCTAssertEqual(intent.accountToken, token)
        XCTAssertThrowsError(try LynxceBackend.intent(from: ["productId": "x"]))
    }
}

@MainActor
final class ComputerTests: XCTestCase {
    func testComputerStatusParses() throws {
        let running = try ServerBackend.ComputerStatus.parse(["state": "running", "spec": "standard", "running_since": 1_700_000_000.0])
        XCTAssertEqual(running.state, .running)
        XCTAssertEqual(running.runningSince, Date(timeIntervalSince1970: 1_700_000_000))
        XCTAssertEqual(try ServerBackend.ComputerStatus.parse(["state": "none", "spec": "standard"]).state, .none)
        XCTAssertThrowsError(try ServerBackend.ComputerStatus.parse(["state": "melted"]))
    }
}

@MainActor
final class ScreenTests: XCTestCase {
    func testScreenPageCarriesTheTicketAndControl() {
        let url = ServerBackend.screenPage(
            base: URL(string: "https://bot.lynxce.cn")!, agentId: "AbC123", ticket: "t-1", screenSession: "s-1", control: true)
        XCTAssertEqual(url.absoluteString, "https://bot.lynxce.cn/octop-bot/screen/AbC123?ticket=t-1&session=s-1&control=1")
        let older = ServerBackend.screenPage(
            base: URL(string: "https://bot.lynxce.cn")!, agentId: "AbC123", ticket: "t-1", screenSession: nil, control: false)
        XCTAssertEqual(older.absoluteString, "https://bot.lynxce.cn/octop-bot/screen/AbC123?ticket=t-1&control=0")
        let status = try? ServerBackend.ComputerStatus.parse(["state": "running", "takeover": true])
        XCTAssertEqual(status?.takeover, true)
    }
}

@MainActor
final class FileAttachmentTests: XCTestCase {
    func testKindByExtensionThenMime() {
        XCTAssertEqual(FileKind.of(name: "Report.PDF", mime: nil), .pdf)
        XCTAssertEqual(FileKind.of(name: "a.docx", mime: nil), .word)
        XCTAssertEqual(FileKind.of(name: "dec2026.csv", mime: nil), .spreadsheet)
        XCTAssertEqual(FileKind.of(name: "deck.pptx", mime: nil), .presentation)
        XCTAssertEqual(FileKind.of(name: "logs.tar.gz", mime: nil), .archive)
        XCTAssertEqual(FileKind.of(name: "shot.png", mime: nil), .image)
        XCTAssertEqual(FileKind.of(name: "notes.txt", mime: nil), .other)
        XCTAssertEqual(FileKind.of(name: "download", mime: "application/pdf"), .pdf)
        XCTAssertEqual(FileKind.of(name: "x", mime: "image/*"), .image)
        XCTAssertEqual(FileKind.pdf.bandHex, 0xE5484D)
        XCTAssertEqual(FileKind.other.bandHex, FileKind.image.bandHex)
        XCTAssertEqual(Set(FileKind.allCases.map(\.bandHex)).count, 6)
    }

    func testTypeLabel() {
        XCTAssertEqual(FileCardText.typeLabel("a.pdf"), "PDF")
        XCTAssertEqual(FileCardText.typeLabel("a.docx"), "DOCX")
        XCTAssertEqual(FileCardText.typeLabel("README"), L("file.generic"))
        XCTAssertEqual(FileCardText.typeLabel(".env"), L("file.generic"))
        XCTAssertEqual(FileCardText.typeLabel("a.numbers"), L("file.generic"))
    }

    func testMiddleEllipsisKeepsTheExtension() {
        XCTAssertEqual(FileCardText.middleEllipsis("dec2026.csv"), "dec2026.csv")
        let long = FileCardText.middleEllipsis("Octop-quarterly-business-review-2026-final.pdf")
        XCTAssertEqual(long, "Octop-quarterly-b…inal.pdf")
        XCTAssertEqual(long.count, 26)
        XCTAssertTrue(FileCardText.middleEllipsis("这是一个非常非常非常非常非常非常非常长的中文文件名称报告.docx").hasSuffix(".docx"))
        XCTAssertEqual(FileCardText.middleEllipsis(String(repeating: "x", count: 40)).count, 26)
    }

    func testFileSize() {
        XCTAssertEqual(FileCardText.formatFileSize(512), "512 B")
        XCTAssertEqual(FileCardText.formatFileSize(1536), "1.5 KB")
        XCTAssertEqual(FileCardText.formatFileSize(2 * 1024 * 1024), "2 MB")
        XCTAssertEqual(FileCardText.formatFileSize(12 * 1024 * 1024 + 300_000), "12 MB")
        XCTAssertEqual(FileCardText.formatFileSize(3 * 1024 * 1024 * 1024), "3 GB")
    }

    func testLinksInReplyText() {
        let text = "Here: [report](/api/agents/A1/workspace/download?path=output%2Freport%201.pdf) and "
            + "[again](/api/agents/A1/workspace/download?path=output%2Freport%201.pdf), [site](https://x.dev)."
        let files = FileAttachment.links(in: text)
        XCTAssertEqual(files.count, 1)
        XCTAssertEqual(files.first?.name, "report 1.pdf")
        XCTAssertEqual(files.first?.url, "/api/agents/A1/workspace/download?path=output%2Freport%201.pdf")
        var message = ChatMessage(role: .assistant, text: text)
        message.attachments = [FileAttachment(url: "/api/agents/A1/workspace/download?path=a.csv", name: "a.csv")]
        XCTAssertEqual(message.fileCards.map(\.name), ["a.csv", "report 1.pdf"])
        XCTAssertTrue(ChatMessage(role: .user, text: text).fileCards.isEmpty)
    }

    func testAttachmentFrame() throws {
        var mapper = ServerFrameMapper()
        let outcome = try mapper.map([
            "type": "attachment", "kind": "file", "path": "/tmp/out/dec2026.csv",
            "url": "/api/agents/A1/workspace/download?path=%2Ftmp%2Fout%2Fdec2026.csv", "mime_type": "text/csv",
        ])
        guard case .events(let events) = outcome, case .attachment(let file) = events.first else { return XCTFail() }
        XCTAssertEqual(file.name, "dec2026.csv")
        XCTAssertEqual(file.kind, .spreadsheet)
        XCTAssertTrue(file.isWorkspaceDownload)
        let image = FileAttachment.fromFrame(["kind": "image", "url": "/api/agents/A1/media/preview?source=x.png"])
        XCTAssertEqual(image?.isImage, true)
        XCTAssertNil(FileAttachment.fromFrame(["kind": "file", "url": "https://evil.example/x"]))
    }

    func testHistoryAttachesDeliveredFiles() {
        let output = #"{"type":"file","path":"out/a&b.pdf","filename":"a&b.pdf","media_type":"application/pdf"}"#
        let rows: [[String: Any]] = [
            ["role": "user", "content": "make a pdf"],
            ["role": "assistant", "content": [["type": "tool_use", "id": "t1", "name": "send_file_to_user"]]],
            ["role": "tool", "content": [["type": "tool_result", "id": "t1", "name": "send_file_to_user", "output": output]]],
            ["role": "tool", "content": [["type": "tool_result", "id": "t2", "name": "write_file", "output": output]]],
            ["role": "assistant", "content": [["type": "text", "text": "Done."]]],
        ]
        let messages = ServerBackend.history(rows, agent: "A1")
        XCTAssertEqual(messages.count, 2)
        XCTAssertEqual(messages[1].text, "Done.")
        XCTAssertEqual(messages[1].attachments.map(\.name), ["a&b.pdf"])
        XCTAssertEqual(messages[1].attachments.first?.url, "/api/agents/A1/workspace/download?path=out/a%26b.pdf")
        let link = URL(string: messages[1].attachments[0].url)!
        XCTAssertEqual(FileAttachment.fromLink(link)?.name, "a&b.pdf")

        let orphan = ServerBackend.history([
            ["role": "tool", "content": [["type": "tool_result", "name": "mcp/send_file", "output": #"[{"type":"image","preview_url":"/api/agents/A1/media/preview?source=s.png","filename":"s.png"}]"#]]],
        ], agent: "A1")
        XCTAssertEqual(orphan.count, 1)
        XCTAssertEqual(orphan[0].role, .assistant)
        XCTAssertTrue(orphan[0].attachments[0].isImage)
    }

    func testHistoryAttachesGeneratedImagesAndVideos() {
        let image = #"{"type":"image_gen_tool_result","images":[{"path":"generated/images/cat.png","mediaType":"image/png"}]}"#
        let video = #"{"type":"video_gen_tool_result","videos":[{"path":"generated/videos/sea.mp4","mediaType":"video/mp4"}]}"#
        let messages = ServerBackend.history([
            ["role": "user", "content": "画一只猫，再做一段海浪的视频"],
            ["role": "tool", "content": [["type": "tool_result", "name": "generate_image", "output": image]]],
            ["role": "tool", "content": [["type": "tool_result", "name": "generate_video", "output": video]]],
            ["role": "assistant", "content": [["type": "text", "text": "好了。"]]],
        ], agent: "A1")
        XCTAssertEqual(messages[1].attachments.map(\.name), ["cat.png", "sea.mp4"])
        XCTAssertEqual(messages[1].attachments.map(\.url), [
            "/api/agents/A1/workspace/download?path=generated/images/cat.png",
            "/api/agents/A1/workspace/download?path=generated/videos/sea.mp4",
        ])
        XCTAssertTrue(messages[1].attachments[0].isImage)
        XCTAssertEqual(messages[1].attachments[1].mime, "video/mp4")
    }
}

@MainActor
final class DeviceConnectorTests: XCTestCase {
    func testToolCallDeltasJoinByIndex() {
        var calls = ToolCallAccumulator()
        calls.add(#"{"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c1","type":"function","function":{"name":"device_calendar_create_event","arguments":"{\"title\":"}}]}}]}"#)
        calls.add(#"{"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"arguments":"\"开会\",\"start\":\"2026-11-25T14:00\"}"}}]}}]}"#)
        calls.add(#"{"choices":[{"delta":{"tool_calls":[{"index":1,"id":"c2","function":{"name":"device_reminders","arguments":"{}"}}]}}]}"#)
        calls.add(#"{"choices":[{"delta":{"content":"hi"}}]}"#)
        XCTAssertEqual(calls.calls.map(\.id), ["c1", "c2"])
        XCTAssertEqual(calls.calls[0].name, "device_calendar_create_event")
        XCTAssertEqual(DeviceArgs.object(calls.calls[0].arguments)["title"] as? String, "开会")
        let message = ToolCallAccumulator.assistantMessage(text: "", calls: calls.calls)
        XCTAssertTrue(message["content"] is NSNull)
        XCTAssertEqual((message["tool_calls"] as? [[String: Any]])?.count, 2)
    }

    func testDatesWithoutOffsetAreLocalAndBareDatesAreDays() throws {
        let shanghai = try XCTUnwrap(TimeZone(identifier: "Asia/Shanghai"))
        let local = try XCTUnwrap(DeviceDates.parse("2026-11-25T14:00", zone: shanghai))
        XCTAssertFalse(local.dateOnly)
        XCTAssertEqual(DeviceDates.stamp(local.date, zone: shanghai), "2026-11-25T14:00:00+08:00")
        let zoned = try XCTUnwrap(DeviceDates.parse("2026-11-25T06:00:00Z", zone: shanghai))
        XCTAssertEqual(zoned.date, local.date)
        let day = try XCTUnwrap(DeviceDates.parse("2026-11-25", zone: shanghai))
        XCTAssertTrue(day.dateOnly)
        XCTAssertNil(DeviceDates.parse("tomorrow"))
    }

    func testDevicePausesSplitReadsFromWrites() throws {
        let reads = try XCTUnwrap(HitlPause.parse([
            "action_requests": [["name": "device_health_summary", "args": #"{"metrics":["steps"]}"#, "description": "Runs on the user's phone."]],
        ]))
        XCTAssertTrue(reads.runsUnattended)
        XCTAssertNil(reads.actions[0].description)
        let write = try XCTUnwrap(HitlPause.parse([
            "action_requests": [
                ["name": "device_calendar_events", "args": ["start": "2026-11-25", "end": "2026-11-26"]],
                ["name": "device_calendar_create_event", "args": ["title": "评审会", "start": "2026-11-25T14:00", "end": "2026-11-25T15:00", "location": "3F"]],
            ],
        ]))
        XCTAssertFalse(write.runsUnattended)
        XCTAssertTrue(write.hasDeviceActions)
        let values = write.actions[1].details.map(\.value)
        XCTAssertTrue(values.contains("评审会"))
        XCTAssertTrue(values.contains("3F"))
        XCTAssertEqual(DeviceArgs.object(write.actions[1].args)["title"] as? String, "评审会")
    }

    func testDecisionsBecomeToolMessagesInOrder() {
        let messages: [[String: Any]] = [
            ["role": "user", "content": "x"],
            ToolCallAccumulator.assistantMessage(text: "", calls: [
                .init(id: "a", name: "device_reminders", arguments: "{}"),
                .init(id: "b", name: "device_reminder_create", arguments: #"{"title":"交报告"}"#),
            ]),
        ]
        let out = LynxceBackend.answering(messages, decisions: [
            ["type": "respond", "message": #"{"reminders":[]}"#],
            ["type": "reject", "message": "The user declined."],
        ])
        XCTAssertEqual(out.count, 4)
        XCTAssertEqual(out[2]["tool_call_id"] as? String, "a")
        XCTAssertEqual(out[2]["content"] as? String, #"{"reminders":[]}"#)
        XCTAssertEqual(out[3]["content"] as? String, #"{"error":"The user declined."}"#)
    }

    func testChatBodyOffersToolsWithTheTime() throws {
        let bot = BotProfile(id: "b", name: "Chief", look: .chief, isChief: true)
        let tools = DeviceConnectors.loadSpecs().filter { $0.capability == .calendar }.map(\.openAITool)
        XCTAssertEqual(tools.count, 3)
        let zone = try XCTUnwrap(TimeZone(identifier: "Asia/Shanghai"))
        let body = LynxceBackend.chatBody(
            text: "明天下午三点开会", images: [], bot: bot, history: [], sessionId: "s", model: nil,
            tools: tools, now: Date(timeIntervalSince1970: 1_795_000_000), zone: zone
        )
        XCTAssertEqual(body["tool_choice"] as? String, "auto")
        XCTAssertEqual((body["tools"] as? [[String: Any]])?.count, 3)
        let system = (body["messages"] as? [[String: Any]])?.first { ($0["content"] as? String)?.hasPrefix("Now:") == true }
        XCTAssertEqual(system?["content"] as? String, "Now: 2026-11-18T19:06:40+08:00 (Asia/Shanghai).")
        let plain = LynxceBackend.chatBody(text: "hi", images: [], bot: bot, history: [], sessionId: "s", model: nil)
        XCTAssertNil(plain["tools"])
    }

    #if HEALTH_CONNECTOR
    func testSleepIntervalsCountOverlapsOnce() {
        let t0 = Date(timeIntervalSince1970: 0)
        let hours = HealthMetric.union([
            DateInterval(start: t0, duration: 3 * 3600),
            DateInterval(start: t0.addingTimeInterval(2 * 3600), duration: 2 * 3600),
            DateInterval(start: t0.addingTimeInterval(6 * 3600), duration: 3600),
        ]) / 3600
        XCTAssertEqual(hours, 5)
    }
    #endif

    /// Health is built in again (with Chief's check-ins): the purpose string, background refresh and its
    /// task identifier are declared, and the health tool is offered only once the switch is on.
    func testHealthIsBuiltWithCheckIns() {
        XCTAssertEqual(DeviceConnectors.shared.isAvailable[.health], HKHealthStore.isHealthDataAvailable())
        XCTAssertNotNil(DeviceConnectors.shared.spec("device_health_summary"))
        if !DeviceConnectors.shared.isOn(.health) {
            XCTAssertFalse(DeviceConnectors.shared.offeredTools.contains("device_health_summary"))
        }
        XCTAssertNotNil(Bundle.main.object(forInfoDictionaryKey: "NSHealthShareUsageDescription"))
        // `audio` keeps a voice call going in the background.
        XCTAssertEqual(Bundle.main.object(forInfoDictionaryKey: "UIBackgroundModes") as? [String], ["audio", "fetch"])
        XCTAssertEqual(
            Bundle.main.object(forInfoDictionaryKey: "BGTaskSchedulerPermittedIdentifiers") as? [String],
            [HealthSync.taskIdentifier, NotificationInbox.taskIdentifier]
        )
        XCTAssertEqual(HealthSync.taskIdentifier, "cn.lynxce.octopbot.health-sync")
    }

    /// Scheduled-task notifications polled from `GET /api/me/notifications` (PROTOCOL.md → N).
    func testNotificationInboxParsesOldestFirst() {
        let json: [String: Any] = [
            "notifications": [
                ["id": 9, "kind": "cron", "title": "Daily digest", "body": "Two stories", "data": ["agent_id": "a1", "thread_id": "t1"], "created_at": 1],
                ["id": 7, "kind": "cron", "title": "Chief", "body": "Done", "data": ["agent_id": "a2", "thread_id": "t2"], "created_at": 1],
                ["id": 8, "kind": "cron", "title": "Chief", "body": "", "data": [:], "created_at": 1],
            ],
            "latest_id": 9,
        ]
        let (items, latest) = NotificationInbox.parse(json)
        XCTAssertEqual(latest, 9)
        XCTAssertEqual(items, [
            .init(id: 7, title: "Chief", body: "Done", agentId: "a2", threadId: "t2"),
            .init(id: 9, title: "Daily digest", body: "Two stories", agentId: "a1", threadId: "t1"),
        ])
        XCTAssertEqual(NotificationInbox.parse(NSNull()).latest, 0)
    }

    /// Remote notifications need the push entitlement (Xcode turns it into `production` on App Store export).
    func testPushEntitlementIsDeclared() throws {
        let url = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("OctopBot/OctopBot.entitlements")
        let plist = try PropertyListSerialization.propertyList(from: Data(contentsOf: url), format: nil) as? [String: Any]
        XCTAssertEqual(plist?["aps-environment"] as? String, "development")
    }

    func testHealthUploadKeepsDaysWithValuesOldestFirst() throws {
        let rows: [[String: Any]] = [
            ["date": "2026-12-02", "steps": 3021.0],
            ["date": "2026-11-30", "steps": 8123.0, "sleep_hours": 6.8, "resting_heart_rate": 58.0],
            ["date": "2026-12-01"],
            ["steps": 10.0],
        ]
        let body = try XCTUnwrap(HealthSync.payload(rows: rows, timezone: "Asia/Shanghai"))
        XCTAssertEqual(body["timezone"] as? String, "Asia/Shanghai")
        XCTAssertEqual(body["source"] as? String, "ios")
        let days = try XCTUnwrap(body["days"] as? [[String: Any]])
        XCTAssertEqual(days.compactMap { $0["date"] as? String }, ["2026-11-30", "2026-12-02"])
        XCTAssertEqual(days[0]["sleep_hours"] as? Double, 6.8)
        let json = try XCTUnwrap(String(data: JSONSerialization.data(withJSONObject: body, options: [.sortedKeys]), encoding: .utf8))
        XCTAssertTrue(json.contains(#""steps":8123"#), json)

        XCTAssertNil(HealthSync.payload(rows: [["date": "2026-12-01"]], timezone: "UTC"))
        let many = (1...40).map { ["date": String(format: "2026-10-%02d", $0), "steps": Double($0)] as [String: Any] }
        let capped = try XCTUnwrap(HealthSync.payload(rows: many, timezone: "UTC")?["days"] as? [[String: Any]])
        XCTAssertEqual(capped.count, 31)
        XCTAssertEqual(capped.first?["date"] as? String, "2026-10-10")
    }

    func testCareMessagesParseAndNotifyOnlyNewOnes() {
        let json: [String: Any] = ["messages": [
            ["agent_id": "chief", "thread_id": "t1", "message_id": "m2", "text": "睡得怎么样？", "pushed_at": 1_800_000_200.5],
            ["agent_id": "chief", "thread_id": "t1", "message_id": "m1", "text": "Walk a bit today?", "pushed_at": 1_800_000_100],
            ["agent_id": "chief", "thread_id": "t1", "message_id": "m0", "text": "", "pushed_at": 1_800_000_300],
            ["thread_id": "t1", "message_id": "m3", "text": "no agent", "pushed_at": 1_800_000_400],
        ]]
        let messages = HealthSync.CareMessage.parse(json)
        XCTAssertEqual(messages.map(\.messageId), ["m2", "m1"])
        XCTAssertEqual(messages[1].pushedAt, 1_800_000_100)
        XCTAssertTrue(HealthSync.CareMessage.parse(["messages": NSNull()]).isEmpty)

        // The query rounds down, so the last one seen comes back and is skipped here.
        let first = HealthSync.unseen(messages, after: 1_800_000_000)
        XCTAssertEqual(first.messages.map(\.messageId), ["m1", "m2"])
        XCTAssertEqual(first.seen, 1_800_000_200.5)
        XCTAssertEqual(HealthSync.afterQuery(first.seen), "1800000200")
        let again = HealthSync.unseen(messages, after: first.seen)
        XCTAssertTrue(again.messages.isEmpty)
        XCTAssertEqual(again.seen, first.seen)
    }

    func testHealthSyncThrottle() {
        let now: TimeInterval = 1_800_000_000
        XCTAssertTrue(HealthSync.isDue(last: nil, now: now, interval: HealthSync.activeInterval))
        XCTAssertFalse(HealthSync.isDue(last: now - 3600, now: now, interval: HealthSync.activeInterval))
        XCTAssertTrue(HealthSync.isDue(last: now - 2 * 3600, now: now, interval: HealthSync.activeInterval))
        XCTAssertTrue(HealthSync.isDue(last: now + 600, now: now, interval: HealthSync.activeInterval))
        XCTAssertEqual(HealthSync.activeInterval, 2 * 3600)
        XCTAssertEqual(HealthSync.backgroundInterval, 4 * 3600)
    }
}

@MainActor
final class BotActivityTests: XCTestCase {
    func testUpcomingKeepsServerOrderAndSchedules() {
        let jobs = ServerBackend.UpcomingJob.parse([
            "timezone": "Asia/Shanghai",
            "jobs": [
                ["id": "a", "name": "Morning brief", "enabled": true, "schedule": "工作日 8:50", "can_toggle": true],
                ["id": "b", "name": "Script", "enabled": false, "schedule": "自定义", "can_toggle": false],
                ["name": "no id"],
            ],
        ])
        XCTAssertEqual(jobs.map(\.id), ["a", "b"])
        XCTAssertEqual(jobs[0].schedule, "工作日 8:50")
        XCTAssertTrue(jobs[0].enabled && jobs[0].canToggle)
        XCTAssertFalse(jobs[1].canToggle)
        XCTAssertFalse(jobs[0].with(enabled: false).enabled)
    }

    func testLibraryGroupsByRecencyInServerOrder() {
        func row(_ name: String, _ period: String) -> [String: Any] {
            ["name": name, "path": "outbound/" + name, "period": period, "mime": NSNull(),
             "url": "/api/agents/A/workspace/download?path=outbound%2F" + name]
        }
        let files = ServerBackend.LibraryFile.parse(["files": [
            row("new.pdf", "today"), row("old.xlsx", "older"), row("mid.md", "week"), row("b.png", "today"),
        ]])
        let groups = ServerBackend.LibraryFile.grouped(files)
        XCTAssertEqual(groups.map(\.0), [.today, .week, .older])
        XCTAssertEqual(groups[0].1.map(\.name), ["new.pdf", "b.png"])
        XCTAssertTrue(ServerBackend.isWorkspaceDownload(URL(string: files[0].url)!))
        XCTAssertEqual(ServerBackend.LibraryFile.grouped([]).count, 0)
    }

    func testLibraryIcons() {
        func file(_ name: String, _ mime: String? = nil) -> ServerBackend.LibraryFile {
            .init(name: name, path: name, mime: mime, period: .today, url: "")
        }
        XCTAssertEqual(file("a.png", "image/png").symbol, "photo")
        XCTAssertEqual(file("deck.KEY").symbol, "rectangle.on.rectangle")
        XCTAssertEqual(file("sheet.csv").symbol, "tablecells")
        XCTAssertEqual(file("blob.bin").symbol, "doc")
    }
}

@MainActor
final class ModelSourceTests: XCTestCase {
    func testBundledCatalogGroupsCompaniesFeaturedFirst() {
        let vendors = VendorCatalog.bundled.vendors
        XCTAssertFalse(vendors.isEmpty)
        // Phones call vendors themselves over the OpenAI-compatible protocol only.
        XCTAssertFalse(vendors.contains { $0.id == "anthropic" })
        let companies = VendorCompany.group(vendors)
        XCTAssertEqual(Array(companies.prefix(8).map(\.id)), VendorCompany.featured)
        // The preferred plan comes first: Tencent Cloud TokenHub, Bailian's main endpoint.
        XCTAssertEqual(companies.first { $0.id == "tencent" }?.plans.first?.id, "tencent-tokenhub")
        XCTAssertEqual(companies.first { $0.id == "aliyun" }?.plans.first?.id, "dashscope")
        XCTAssertTrue(vendors.allSatisfy { $0.baseURL.hasPrefix("https://") })
    }

    func testGroupKeepsCatalogOrderAfterFeatured() {
        let vendors = [
            KeyVendor(id: "x-1", name: "X", vendor: "xco", baseURL: "https://x"),
            KeyVendor(id: "kimi-intl", name: "Kimi intl", vendor: "kimi", baseURL: "https://k2"),
            KeyVendor(id: "kimi-cn", name: "Kimi", vendor: "kimi", baseURL: "https://k1"),
            KeyVendor(id: "y-1", name: "Y", vendor: "yco", baseURL: "https://y"),
        ]
        let companies = VendorCompany.group(vendors)
        XCTAssertEqual(companies.map(\.id), ["kimi", "xco", "yco"])
        XCTAssertEqual(companies[0].plans.map(\.id), ["kimi-cn", "kimi-intl"])
    }

    func testCompanyNamesAreLocalized() {
        Preferences.shared.language = .chinese
        defer { Preferences.shared.language = .system }
        XCTAssertEqual(VendorCompany(id: "volcengine", plans: []).name, "火山方舟")
        XCTAssertEqual(VendorCompany.name(of: "unknown-co", fallback: "Unknown"), "Unknown")
    }

    func testOwnKeyListParsesTheServerShape() throws {
        let list = OwnKeyList.parse([
            "keys": [[
                "id": "k1", "vendor": "deepseek", "name": "DeepSeek", "base_url": "https://api.deepseek.com/v1",
                "key_hint": "****7f3a", "models": [["id": "deepseek-flash", "name": "DeepSeek Flash"]], "created_at": 1.0,
            ]],
            "in_use": "k1", "selected_model": "deepseek-flash",
        ])
        XCTAssertEqual(list.keys.count, 1)
        XCTAssertEqual(list.keys[0].keyHint, "****7f3a")
        XCTAssertEqual(list.keys[0].models.first?.label, "DeepSeek Flash")
        XCTAssertEqual(list.keys[0].company, "deepseek")
        XCTAssertEqual(list.inUse, "k1")
        XCTAssertEqual(list.selectedModel, "deepseek-flash")
        XCTAssertEqual(OwnKeyList.parse(["keys": [], "in_use": NSNull()]), .empty)
    }

    func testServerCatalogKeepsCustomFlagAndAddsDocs() throws {
        let data = Data(#"{"vendors":[{"id":"deepseek","name":"DeepSeek","vendor":"deepseek","logo_id":"deepseek","base_url":"https://api.deepseek.com/v1","protocol":"openai","api_key_prefix":"sk-","models":[]}],"custom_allowed":false}"#.utf8)
        let catalog = try ServerModelKeys.catalog(data)
        XCTAssertFalse(catalog.customAllowed)
        XCTAssertEqual(catalog.vendors.first?.apiKeyPrefix, "sk-")
        XCTAssertEqual(catalog.vendors.first?.docs, "https://platform.deepseek.com/api_keys")
    }

    func testLocalAddressesAndCustomBases() {
        XCTAssertEqual(PhoneModels.localBase("192.168.1.8")?.absoluteString, "http://192.168.1.8:11434/v1")
        XCTAssertEqual(PhoneModels.localBase(" 192.168.1.8:1234/ ")?.absoluteString, "http://192.168.1.8:1234/v1")
        XCTAssertEqual(PhoneModels.localBase("http://mac.local:11434/v1")?.absoluteString, "http://mac.local:11434/v1")
        XCTAssertNil(PhoneModels.localBase("  "))
        XCTAssertEqual(PhoneModels.normalizedBase("https://api.example.com/v1/chat/completions"), "https://api.example.com/v1")
        XCTAssertEqual(PhoneModels.normalizedBase("https://api.example.com/v1/"), "https://api.example.com/v1")
        XCTAssertNil(PhoneModels.normalizedBase("ftp://x"))
        XCTAssertNil(PhoneModels.normalizedBase("not a url"))
    }

    func testModelListsFromVendorsAndOllama() {
        let openAI = PhoneModels.parseModels(Data(#"{"object":"list","data":[{"id":"a"},{"id":"b"},{"id":"a"}]}"#.utf8))
        XCTAssertEqual(openAI.map(\.id), ["a", "b"])
        let other = PhoneModels.parseModels(Data(#"{"models":[{"name":"qwen3:14b"}]}"#.utf8))
        XCTAssertEqual(other.map(\.id), ["qwen3:14b"])
        XCTAssertTrue(PhoneModels.parseModels(Data("nope".utf8)).isEmpty)
    }

    func testPhoneSelectionPicksTheEndpointAndForgetsRemovedKeys() async throws {
        let defaults = UserDefaults(suiteName: "phone-models-test")!
        defaults.removePersistentDomain(forName: "phone-models-test")
        var secrets: [String: String] = [:]
        let phone = PhoneModels(defaults: defaults, secrets: { secrets[$0] }, saveSecret: { value, id in secrets[id] = value })
        XCTAssertNil(phone.endpoint())
        XCTAssertFalse(phone.hasModel)
        phone.useLocal("missing", model: "m")
        XCTAssertNil(phone.endpoint(), "an unknown local server is no endpoint")
        phone.useLynxce()
        XCTAssertNil(phone.selection)
        // Keys are only added after the vendor accepts them, which needs the network; removing is local.
        try await phone.remove("nothing")
        XCTAssertTrue(phone.keys.isEmpty)
        XCTAssertTrue(secrets.isEmpty)
    }

    func testVendorBodyDropsLynxceFields() {
        let bot = BotProfile(id: "chief", name: "Chief", look: .chief, isChief: true, systemPrompt: "Be brief.")
        let body = LynxceBackend.chatBody(text: "hi", images: [], bot: bot, history: [], sessionId: "s", model: nil)
        let vendor = CompletionChat.vendorBody(body, model: "deepseek-flash")
        XCTAssertEqual(vendor["model"] as? String, "deepseek-flash")
        XCTAssertNil(vendor["sessionId"])
        XCTAssertNil(vendor["metadata"])
        XCTAssertNil(vendor["stream_options"])
        XCTAssertEqual(vendor["stream"] as? Bool, true)
        XCTAssertEqual((vendor["messages"] as? [[String: Any]])?.count, 2)
    }

    func testVendorErrorsNeverSignOutOrAskForCredits() {
        let refused = CompletionChat.vendorError(status: 401, data: Data())
        XCTAssertEqual(refused.kind, .rejected)
        XCTAssertEqual(refused.status, 401)
        let quota = CompletionChat.vendorError(status: 402, data: Data(#"{"error":{"message":"Insufficient Balance"}}"#.utf8))
        XCTAssertEqual(quota.kind, .rejected)
        XCTAssertTrue(quota.localizedDescription.contains("Insufficient Balance"))
        XCTAssertEqual(CompletionChat.vendorError(status: 500, data: Data()).kind, .server)
        XCTAssertEqual(CompletionChat.finishReason(#"{"choices":[{"delta":{},"finish_reason":"stop"}]}"#), "stop")
        XCTAssertNil(CompletionChat.finishReason(#"{"choices":[{"delta":{"content":"x"}}]}"#))
    }

    func testDeviceConversationsKeepTurnsPerBot() {
        let file = FileManager.default.temporaryDirectory.appending(path: "device-conv-\(UUID().uuidString).json")
        defer { try? FileManager.default.removeItem(at: file) }
        let store = DeviceConversations(file: file)
        store.create("c1", bot: "chief", title: "  第一行\n第二行")
        store.append(to: "c1", user: "第一行\n第二行", startedAt: .now, answer: "好的", thinking: "想一下")
        store.create("c2", bot: "writer", title: "draft")
        XCTAssertEqual(store.conversations(for: "chief").map(\.title), ["第一行"])
        let reloaded = DeviceConversations(file: file)
        let messages = reloaded.messages(in: "c1")
        XCTAssertEqual(messages.map(\.role), [.user, .assistant])
        XCTAssertEqual(messages.last?.thinking, "想一下")
        reloaded.delete("c1")
        XCTAssertTrue(reloaded.conversations(for: "chief").isEmpty)
        XCTAssertEqual(reloaded.conversations(for: "writer").count, 1)
    }
}

@MainActor
final class LynxceSignupSourceTests: XCTestCase {
    func testEveryLynxceCallNamesOctopBotAsTheSignupSite() {
        let signIn = LynxceBackend.headers(nil)
        XCTAssertEqual(signIn["X-Lynxce-Signup-Site"], "octop-bot")
        XCTAssertEqual(signIn["X-Lynxce-App"], "octopbot")
        XCTAssertEqual(signIn["X-Lynxce-Client"], "web")
        XCTAssertNil(signIn["Authorization"])
        let signedIn = LynxceBackend.headers("t", iap: true)
        XCTAssertEqual(signedIn["X-Lynxce-Signup-Site"], "octop-bot")
        XCTAssertEqual(signedIn["Authorization"], "Bearer t")
        XCTAssertEqual(signedIn["X-Lynxce-Iap-App"], "cn.lynxce.octopbot")
    }
}

@MainActor
final class SignupCreditNoticeTests: XCTestCase {
    func testOnlyGrantedCreditsOnNewAccountsAreShown() {
        let grant = ["credits": 125.5]
        XCTAssertEqual(newSignupCredits(["isNewUser": true, "signupGrant": grant]), 125.5)
        XCTAssertNil(newSignupCredits(["isNewUser": false, "signupGrant": grant]))
        XCTAssertNil(newSignupCredits(["isNewUser": 1, "signupGrant": grant]))
        XCTAssertNil(newSignupCredits(["isNewUser": true]))
        XCTAssertEqual(signupExpiryDayUTC(["isNewUser": true, "signupGrant": ["credits": 100, "expiresAt": "2026-12-09T01:00:00+08:00"]]), "2026-12-08")
        XCTAssertNil(signupExpiryDayUTC(["isNewUser": true, "signupGrant": grant]))
        for invalid: Any in [true, "100", -1, 0, Double.infinity] as [Any] {
            XCTAssertNil(newSignupCredits(["isNewUser": true, "signupGrant": ["credits": invalid]]))
        }
    }
}

/// Ordinary transport fixture for a connection lost during history reads.
private final class OfflineHistoryProtocol: URLProtocol, @unchecked Sendable {
    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() { client?.urlProtocol(self, didFailWithError: URLError(.notConnectedToInternet)) }
    override func stopLoading() {}
}

extension StreamTests {
    func testOfflineAccountCanReopenAndRetryOnlyItsOwnUnacknowledgedTurn() async throws {
        let root = URL.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [OfflineHistoryProtocol.self]
        let transport = URLSession(configuration: config)
        defer { transport.invalidateAndCancel() }
        func openAccount(_ id: String) -> LynxceBackend {
            LynxceBackend(grant: .init(accountId: id, accessToken: "synthetic", refreshToken: "synthetic"),
                          historyRoot: root, session: transport)
        }
        let bot = BotProfile(id: "bot", name: "QA", look: .fallback, isChief: true)
        let receipt = PendingHistory(turn: .init(body: [:], user: "question", startedAt: .now,
                                                botID: bot.id, answer: "answer"), sessionID: "octop-bot-v1-first")
        let store = PendingHistoryStore(origin: LynxceBackend.origin, account: "A", root: root)
        try store.put(receipt)
        let other = openAccount("B")
        XCTAssertTrue(other.pendingSaves(bot: bot.id, session: receipt.sessionID).isEmpty)
        do {
            _ = try await other.conversations(for: bot)
            XCTFail("B cannot recover A's local history")
        } catch { XCTAssertEqual(error as? APIError, .network) }
        let restored = openAccount("A")
        let conversations = try await restored.conversations(for: bot)
        XCTAssertEqual(conversations.map(\.id), [receipt.sessionID])
        let conversation = try XCTUnwrap(conversations.first)
        let messages = try await restored.messages(in: conversation, bot: bot)
        XCTAssertEqual(messages.map(\.text), ["question", "answer"])
        let id = try XCTUnwrap(messages.last?.id)
        let failure = try XCTUnwrap(restored.pendingSaves(bot: bot.id, session: conversation.id)[id])
        do {
            try await failure.retry()
            XCTFail("Expected the offline history append to fail")
        } catch { XCTAssertEqual(error as? APIError, .network) }
        XCTAssertNotNil(restored.pendingSaves(bot: bot.id, session: conversation.id)[id])
    }
}

extension StreamTests {
    func testStopAfterToolDeltaSavesPartialTextWithoutOpeningDevicePause() async throws {
        var finishStream: CheckedContinuation<Void, Never>?
        var callsToModel = 0
        var saved = ""
        let chat = CompletionChat(stream: { _, _, calls, emit in
            callsToModel += 1
            emit(.text("partial"))
            calls.add(#"{"choices":[{"delta":{"tool_calls":[{"index":0,"id":"read","function":{"name":"device_calendar_list","arguments":"{}"}}]}}]}"#)
            await withCheckedContinuation { finishStream = $0 }
        }, finished: { turn, _ in saved = turn.answer })
        let turn = CompletionChat.Turn(body: [:], user: "question", startedAt: .now)
        var events = chat.start(turn, sessionId: "one", announce: nil).makeAsyncIterator()
        guard case .text? = try await events.next() else { return XCTFail("Missing partial text") }
        chat.stop("one")
        finishStream?.resume()
        do {
            while let event = try await events.next() {
                if case .pause = event { XCTFail("Stopped turns must not open device tools") }
            }
        } catch is CancellationError {}
        XCTAssertEqual(callsToModel, 1)
        XCTAssertEqual(saved, "partial")
    }

    func testInterruptedDeleteRestartsOnlyInOriginalAccountAndBot() async throws {
        let root = URL.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let store = PendingHistoryStore(origin: LynxceBackend.origin, account: "A", root: root)
        let turn = PendingHistory(turn: .init(body: [:], user: "q", startedAt: .now, botID: "bot"),
                                  sessionID: "octop-bot-v1-thread")
        store.remember(turn)
        do {
            try await store.delete(bot: "bot", session: turn.sessionID) { throw APIError.network }
            XCTFail("Expected interrupted delete")
        } catch { XCTAssertEqual(error as? APIError, .network) }
        let reopened = PendingHistoryStore(origin: LynxceBackend.origin, account: "A", root: root)
        let other = PendingHistoryStore(origin: LynxceBackend.origin, account: "B", root: root)
        XCTAssertEqual(reopened.interruptedDeletions(bot: "bot"), [turn.sessionID])
        XCTAssertTrue(reopened.interruptedDeletions(bot: "other").isEmpty)
        XCTAssertTrue(other.interruptedDeletions(bot: "bot").isEmpty)
        let backend = LynxceBackend(grant: .init(accountId: "A", accessToken: "synthetic", refreshToken: "synthetic"), historyRoot: root)
        let bot = BotProfile(id: "bot", name: "qa", look: .fallback, isChief: true)
        XCTAssertNotNil(backend.deletionNotice(for: bot))
        let stream = backend.send("new", messageId: "qa-pending-delete", images: [], to: bot, conversation: turn.sessionID, history: [], model: nil)
        do {
            for try await _ in stream { XCTFail("Model dispatch must wait for deletion") }
            XCTFail("Expected pending deletion")
        } catch { XCTAssertEqual((error as? APIError)?.status, 409) }
        try await reopened.delete(bot: "bot", session: turn.sessionID) {}
        XCTAssertNil(backend.deletionNotice(for: bot))
        XCTAssertTrue(reopened.interruptedDeletions(bot: "bot").isEmpty)
        XCTAssertTrue(reopened.turns(bot: "bot").isEmpty)
    }

    func testReopenedSaveAcknowledgementAndDeleteOrderAcrossBackendInstances() async throws {
        let root = URL.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let store = PendingHistoryStore(origin: LynxceBackend.origin, account: "A", root: root)
        let reopened = PendingHistoryStore(origin: LynxceBackend.origin, account: "A", root: root)
        let turn = PendingHistory(turn: .init(body: [:], user: "q", startedAt: .now, botID: "bot", answer: "a"),
                                  sessionID: "thread")
        store.remember(turn)
        var release: CheckedContinuation<Void, Never>?
        var order: [String] = []
        let writing = Task {
            try await store.write(turn) {
                await withCheckedContinuation { release = $0 }
                order.append("append")
            }
        }
        while release == nil { await Task.yield() }
        XCTAssertFalse(reopened.canRetry(turn))
        XCTAssertTrue(reopened.isPending(turn))
        let failed = PendingHistory(turn: .init(body: [:], user: "later", startedAt: .now, botID: "bot"),
                                    sessionID: turn.sessionID)
        store.remember(failed)
        let deleting = Task {
            try await reopened.delete(bot: "bot", session: "thread") { order.append("delete") }
        }
        await Task.yield()
        release?.resume()
        try await writing.value
        try await deleting.value
        XCTAssertEqual(order, ["append", "delete"])
        XCTAssertFalse(reopened.canRetry(turn))
        let files = FileManager.default.enumerator(at: root, includingPropertiesForKeys: nil)?.allObjects as? [URL]
        XCTAssertFalse(try XCTUnwrap(files).contains { $0.lastPathComponent == failed.id.uuidString })
        XCTAssertFalse(store.isPending(failed))
        store.remember(turn)
        XCTAssertTrue(reopened.turns(bot: "bot", session: "thread").isEmpty)
        do {
            try await store.write(turn) { XCTFail("Late write recreated the deleted thread") }
            XCTFail("Expected the obsolete write to be rejected")
        } catch is CancellationError {}
    }
}

private final class DeletionResponseProtocol: URLProtocol, @unchecked Sendable {
    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        guard let url = request.url else { return }
        if request.httpMethod == "DELETE", url.lastPathComponent.hasSuffix("-queued") {
            client?.urlProtocol(self, didFailWithError: URLError(.notConnectedToInternet))
            return
        }
        let rejected = request.httpMethod == "DELETE"
        let data = rejected ? #"{"message":"Deletion refused for this conversation"}"#
            : #"{"code":0,"data":{"items":[{"id":"octop-bot-v1-denied"},{"id":"octop-bot-v1-queued"}]}}"#
        let response = HTTPURLResponse(url: url, statusCode: rejected ? 403 : 200, httpVersion: nil, headerFields: nil)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(data.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
    override func stopLoading() {}
}

extension StreamTests {
    func testQueuedDeleteAndRefusedRecoveryKeepTheirOwnStates() async throws {
        let root = URL.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [DeletionResponseProtocol.self]
        let session = URLSession(configuration: config)
        defer { session.invalidateAndCancel() }
        let backend = LynxceBackend(grant: .init(accountId: "fixture", accessToken: "fixture", refreshToken: "fixture"),
                                    historyRoot: root, session: session)
        let bot = BotProfile(id: LocalBots.chiefId, name: "qa", look: .fallback, isChief: true)
        let store = PendingHistoryStore(origin: LynxceBackend.origin, account: "fixture", root: root)
        let queued = "octop-bot-v1-queued"
        let denied = "octop-bot-v1-denied"
        for id in [queued, denied] {
            do { try await store.delete(bot: bot.id, session: id) { throw APIError.network }; XCTFail("Expected offline") }
            catch { XCTAssertEqual(error as? APIError, .network) }
        }
        let rows = try await backend.conversations(for: bot)
        XCTAssertEqual(rows.map(\.id), [denied])
        XCTAssertTrue(backend.deletionQueued(queued, bot: bot))
        XCTAssertFalse(backend.deletionQueued(denied, bot: bot))
        XCTAssertEqual(Set(backend.deletionFailures(for: bot).keys), [denied])
        XCTAssertNotNil(backend.deletionNotice(for: bot))
    }
}

@MainActor
final class AttachmentSessionTests: XCTestCase {
    private final class MarkerSource: AttachmentSource {
        let attachmentOrigin: URL
        let owner: String
        let data: Data
        var downloads = 0
        var verifications = 0
        var attachmentLoginIsCurrent = true
        var waitForDownload: (() async -> Void)?

        init(_ owner: String, origin: URL, width: Int) {
            self.owner = owner
            self.attachmentOrigin = origin
            let format = UIGraphicsImageRendererFormat()
            format.scale = 1
            data = UIGraphicsImageRenderer(size: CGSize(width: width, height: 2), format: format).pngData { context in
                UIColor.blue.setFill()
                context.fill(CGRect(x: 0, y: 0, width: width, height: 2))
            }
        }

        func attachmentOwner() async throws -> String {
            verifications += 1
            return owner
        }
        func fileSize(for url: URL) async -> Int64? { Int64(data.count) }
        func fileData(for url: URL) async throws -> Data {
            downloads += 1
            await waitForDownload?()
            return data
        }
    }

    func testEachVerifiedAccountAndOriginGetsItsOwnFileSizeAndThumbnail() async throws {
        let root = URL.temporaryDirectory.appending(path: UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let url = URL(string: "https://fixture-one.invalid")!
        let file = FileAttachment(url: "/api/agents/QA/workspace/download?path=marker.png", name: "marker.png")
        let legacyKey = SHA256.hash(data: Data((url.absoluteString + file.url).utf8)).prefix(12).map { String(format: "%02x", $0) }.joined()
        let legacyDir = root.appending(path: "attachments").appending(path: legacyKey)
        try FileManager.default.createDirectory(at: legacyDir, withIntermediateDirectories: true)
        try Data("old local marker".utf8).write(to: legacyDir.appending(path: file.name))
        let a = MarkerSource("local-a", origin: url, width: 4)
        let b = MarkerSource("local-b", origin: url, width: 8)
        let other = MarkerSource("local-a", origin: URL(string: "https://fixture-two.invalid")!, width: 12)
        var locations = Set<URL>()
        for (source, width) in [(a, 4), (b, 8), (other, 12)] {
            let store = AttachmentStore(source: source, cacheRoot: root)
            let local = try await store.localFile(file)
            let size = await store.size(of: file)
            let image = await store.thumbnail(file, size: CGSize(width: 16, height: 16), scale: 1)
            XCTAssertEqual(try Data(contentsOf: local), source.data)
            XCTAssertEqual(size, Int64(source.data.count))
            XCTAssertEqual(image?.cgImage?.width, width)
            XCTAssertTrue(locations.insert(local).inserted)
            store.invalidate()
        }
        let again = AttachmentStore(source: a, cacheRoot: root)
        let restored = try await again.localFile(file)
        XCTAssertTrue(locations.contains(restored))
        XCTAssertEqual(a.downloads, 1)
        XCTAssertEqual(a.verifications, 2)
        XCTAssertEqual(b.verifications, 1)
        XCTAssertEqual(other.verifications, 1)
    }

    func testVerifiedLoginRetainsItsAttachmentNamespaceAcrossOfflineRestart() async throws {
        let key = "qa.attachment." + UUID().uuidString
        defer { Keychain.set(nil, for: key) }
        let origin = URL(string: "https://fixture.invalid")!
        let original = ServerBackend.Session(baseURL: origin, token: "local-marker", displayName: "A", cloud: nil)
        Keychain.setCodable(original, for: key)
        let first = ServerBackend(session: original)
        do {
            _ = try await first.attachmentNamespace(storedAt: key) { throw URLError(.notConnectedToInternet) }
            XCTFail("Unverified legacy row obtained a namespace offline")
        } catch is URLError {}
        let namespace = try await first.attachmentNamespace(storedAt: key) { 7 }
        let current = try XCTUnwrap(Keychain.codable(ServerBackend.Session.self, for: key))
        XCTAssertEqual(current.attachmentIdentity?.accountID, 7)
        let reopened = ServerBackend(session: current)
        let offline = try await reopened.attachmentNamespace(storedAt: key) { throw URLError(.notConnectedToInternet) }
        XCTAssertEqual(offline, namespace)

        let newLogin = ServerBackend.Session(baseURL: origin, token: "second-local-marker", displayName: "A", cloud: nil,
                                             attachmentIdentity: .init(accountID: 7))
        Keychain.setCodable(newLogin, for: key)
        let other = ServerBackend(session: newLogin)
        let otherNamespace = try await other.attachmentNamespace(storedAt: key) { throw URLError(.notConnectedToInternet) }
        XCTAssertNotEqual(otherNamespace, namespace)
        do {
            _ = try await reopened.attachmentNamespace(storedAt: key) { 7 }
            XCTFail("Superseded credential reclaimed its namespace")
        } catch is CancellationError {}
    }

    func testLateAccountVerificationPreservesTheNewerKeychainRecord() async throws {
        let key = "qa.attachment." + UUID().uuidString
        defer { Keychain.set(nil, for: key) }
        let origin = URL(string: "https://fixture.invalid")!
        let a = ServerBackend.Session(baseURL: origin, token: "local-a", displayName: "A", cloud: nil)
        let b = ServerBackend.Session(baseURL: origin, token: "local-b", displayName: "B", cloud: nil,
                                      attachmentIdentity: .init(accountID: 8))
        Keychain.setCodable(a, for: key)
        let source = ServerBackend(session: a)
        do {
            _ = try await source.attachmentNamespace(storedAt: key) {
                Keychain.setCodable(b, for: key)
                return 7
            }
            XCTFail("Old account verification replaced the new login")
        } catch is CancellationError {}
        XCTAssertEqual(Keychain.codable(ServerBackend.Session.self, for: key), b)
    }

    func testEndingSessionDismissesItsVisibleAttachmentController() {
        final class MarkerController: UIViewController {
            var dismissed = false
            override func dismiss(animated flag: Bool, completion: (() -> Void)? = nil) {
                dismissed = true
                super.dismiss(animated: flag, completion: completion)
            }
        }
        let source = MarkerSource("preview", origin: URL(string: "https://fixture.invalid")!, width: 4)
        let store = AttachmentStore(source: source)
        let preview = MarkerController()
        store.present(preview)
        store.invalidate()
        XCTAssertTrue(preview.dismissed)
        let next = MarkerController()
        store.present(next)
        XCTAssertNil(next.presentingViewController)
    }

    func testFinishingAFileAfterSigningOutLeavesNoActiveCopy() async throws {
        let root = URL.temporaryDirectory.appending(path: UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let source = MarkerSource("late", origin: URL(string: "https://fixture.invalid")!, width: 4)
        let began = expectation(description: "local marker is ready")
        var finish: CheckedContinuation<Void, Never>?
        source.waitForDownload = {
            await withCheckedContinuation { waiter in finish = waiter; began.fulfill() }
        }
        let store = AttachmentStore(source: source, cacheRoot: root)
        let file = FileAttachment(url: "/api/agents/QA/workspace/download?path=marker.png", name: "marker.png")
        let work = Task { try await store.localFile(file) }
        await fulfillment(of: [began], timeout: 3)
        store.invalidate()
        finish?.resume()
        do { _ = try await work.value; XCTFail("Ended session returned its download") } catch is CancellationError {}
        XCTAssertFalse(FileManager.default.fileExists(atPath: root.path()))
        XCTAssertFalse(store.isActive)
        let image = await store.thumbnail(file, size: CGSize(width: 16, height: 16), scale: 1)
        let size = await store.size(of: file)
        XCTAssertNil(image)
        XCTAssertNil(size)
    }
}

@MainActor
final class ConnectorTests: XCTestCase {
    private func entry(_ kind: String, auth: String, mode: String = "remote", category: String = "office",
                       phase: String = "available", oauthReady: Bool = false, fields: [[String: Any]] = []) -> [String: Any] {
        ["kind": kind, "name": kind.uppercased(), "description": "d", "auth_kind": auth, "color": "#07c160", "phase": phase,
         "mcp_mode": mode, "category": category, "guide_url": "https://example.invalid/guide", "auth_hint": "",
         "oauth_ready": oauthReady, "credential_fields": fields]
    }

    func testSetupDecidesWhatThePhoneCanAdd() {
        let catalog = ConnectorCatalogEntry.parse([
            entry("notion", auth: "oauth2", oauthReady: true),
            entry("dida365", auth: "oauth2"),
            entry("feishu-cli", auth: "api_key", mode: "gateway"),
            entry("yuque-mcp", auth: "personal_token", mode: "stdio"),
            entry("wechat-work", auth: "auth_code"),
            entry("tencent-cloud", auth: "api_credentials"),
            entry("github", auth: "personal_token"),
            entry("tencent-ima", auth: "api_key", mode: "gateway"),
            entry("fliggy", auth: "api_key", mode: "gateway"),
            entry("qq-mail", auth: "imap_app_password", mode: "gateway"),
            ["name": "no kind"],
        ])
        let setups = Dictionary(uniqueKeysWithValues: catalog.map { ($0.kind, $0.setup) })
        XCTAssertEqual(catalog.count, 10)
        XCTAssertEqual(setups["notion"], .oauth)
        for kind in ["dida365", "feishu-cli", "yuque-mcp", "wechat-work", "tencent-cloud"] {
            XCTAssertEqual(setups[kind], .web, kind)
        }
        func fields(_ kind: String) -> [ConnectorField] {
            guard case .form(let fields) = setups[kind] else { XCTFail(kind); return [] }
            return fields
        }
        XCTAssertEqual(fields("github").map(\.key), ["token"])
        XCTAssertEqual(fields("github")[0].kind, .secret)
        XCTAssertEqual(fields("tencent-ima").map(\.key), ["api_key", "client_id"])
        XCTAssertFalse(fields("tencent-ima")[1].required)
        XCTAssertEqual(fields("fliggy").map(\.key), ["api_key"])
        XCTAssertEqual(fields("qq-mail").map(\.key), ["email", "password"])
        XCTAssertEqual(fields("qq-mail").map(\.kind), [.email, .secret])
        XCTAssertNil(catalog.first { $0.kind == "notion" }?.authHint)
    }

    func testCustomFieldsKeepTheirTypes() {
        let catalog = ConnectorCatalogEntry.parse([entry("ragflow", auth: "custom_fields", mode: "gateway", fields: [
            ["key": "base_url", "label": "Service URL", "field_type": "url", "required": true, "placeholder": "http://127.0.0.1:9380", "secret": false],
            ["key": "api_key", "label": "API Key", "field_type": "password", "required": true, "secret": true],
            ["key": "dataset_ids", "label": "Datasets", "field_type": "tags", "required": false, "help": "Comma-separated", "secret": false],
            ["key": "tenant", "label": "Tenant", "field_type": "text", "required": false, "secret": false],
        ])])
        guard case .form(let fields) = catalog[0].setup else { return XCTFail("form expected") }
        XCTAssertEqual(fields.map(\.kind), [.url, .secret, .tags, .text])
        XCTAssertEqual(fields.map(\.required), [true, true, false, false])
        XCTAssertEqual(fields[0].placeholder, "http://127.0.0.1:9380")
        XCTAssertEqual(fields[2].help, "Comma-separated")
    }

    func testCredentialsAreTrimmedAndTagsBecomeArrays() {
        let fields = [
            ConnectorField(key: "base_url", label: "URL", kind: .url),
            ConnectorField(key: "api_key", label: "Key", kind: .secret),
            ConnectorField(key: "dataset_ids", label: "IDs", kind: .tags, required: false),
            ConnectorField(key: "tenant", label: "Tenant", required: false),
        ]
        var values = ["base_url": "  https://rag.example.invalid ", "api_key": "\tsk-1\n", "dataset_ids": " a, b ,,c，d ", "tenant": "   "]
        let credentials = ConnectorCredentials.build(fields, values: values)
        XCTAssertEqual(credentials["base_url"] as? String, "https://rag.example.invalid")
        XCTAssertEqual(credentials["api_key"] as? String, "sk-1")
        XCTAssertEqual(credentials["dataset_ids"] as? [String], ["a", "b", "c", "d"])
        XCTAssertNil(credentials["tenant"])
        XCTAssertTrue(ConnectorCredentials.isComplete(fields, values: values))
        values["dataset_ids"] = " , "
        XCTAssertNil(ConnectorCredentials.build(fields, values: values)["dataset_ids"])
        values["api_key"] = "   "
        XCTAssertFalse(ConnectorCredentials.isComplete(fields, values: values))
    }

    func testOAuthTokensBecomeCredentials() {
        let credentials = ConnectorCredentials.fromOAuth([
            "access_token": "at", "refresh_token": "rt", "expires_at": 1_900_000_000, "oauth_client_id": "",
            "oauth_client_secret": NSNull(), "openid": "oid", "token_type": "bearer",
        ])
        XCTAssertEqual(Set(credentials.keys), ["access_token", "refresh_token", "expires_at", "openid"])
        XCTAssertEqual(credentials["expires_at"] as? Int, 1_900_000_000)
        let ok = ConnectorCredentials.outcome(["status": "ok", "tokens": ["access_token": "at"]])
        XCTAssertTrue(ok.ok)
        XCTAssertEqual(ok.credentials["access_token"] as? String, "at")
        let failed = ConnectorCredentials.outcome(["status": "error", "message": "denied", "tokens": [:]])
        XCTAssertFalse(failed.ok)
        XCTAssertEqual(failed.message, "denied")
    }

    func testConnectedListAndAddGroups() {
        let instances = ConnectorInstance.parse([
            ["instance_id": "i1", "kind": "github", "display_name": "GitHub", "status": "active", "default_open": true, "can_manage": true],
            ["instance_id": "i2", "kind": "notion", "display_name": "Notion", "status": "active", "default_open": false, "can_manage": true],
            ["instance_id": "i3", "kind": "qq-mail", "display_name": "Mail", "status": "error", "default_open": true, "can_manage": true],
            ["instance_id": "i4", "kind": "fliggy", "display_name": "Shared", "status": "active", "can_manage": false],
            ["instance_id": "custom:abc", "kind": "custom_mcp", "display_name": "Mine", "status": "active", "can_manage": true],
        ])
        XCTAssertEqual(instances.map(\.id), ["i1", "i2", "i3"])
        XCTAssertEqual(instances.map(\.state), [.on, .off, .attention])

        let catalog = ConnectorCatalogEntry.parse([
            entry("github", auth: "personal_token", category: "professional"),
            entry("tencent-docs", auth: "personal_token", category: "office"),
            entry("fliggy", auth: "api_key", category: "travel"),
            entry("later", auth: "api_key", category: "travel", phase: "coming_soon"),
            entry("tencent-meeting", auth: "personal_token", category: "office"),
            entry("notion", auth: "oauth2", category: "knowledge"),
        ])
        let groups = ConnectorCatalogEntry.addable(catalog, connected: instances)
        XCTAssertEqual(groups.map(\.0), ["office", "travel"])
        XCTAssertEqual(groups[0].1.map(\.kind), ["tencent-docs", "tencent-meeting"])
        XCTAssertEqual(groups[1].1.map(\.kind), ["fliggy"])
        // Connecting a category's first kind keeps the category where the catalog puts it.
        let docs = ConnectorInstance.parse([["instance_id": "d1", "kind": "tencent-docs", "display_name": "Docs", "status": "active", "can_manage": true]])
        XCTAssertEqual(ConnectorCatalogEntry.addable(catalog, connected: docs).map(\.0), ["professional", "office", "travel", "knowledge"])
        XCTAssertNotNil(ConnectorBadge.logo("tencent-docs"))
        XCTAssertNil(ConnectorBadge.logo("not-a-connector"))
        XCTAssertEqual(ConnectorsView.categoryTitle("self_hosted").isEmpty, false)
        XCTAssertEqual(ConnectorsView.categoryTitle("brand_new"), "Brand New")
    }
}

@MainActor
final class FriendsTests: XCTestCase {
    func testInviteLinksYieldTheUserId() {
        XCTAssertEqual(FriendsAPI.userId(inLink: "lynxce://friend/cm_me_000001"), "cm_me_000001")
        XCTAssertEqual(FriendsAPI.userId(inLink: " https://download.lynxce.cn/f/cm_me_000001?n=Alex "), "cm_me_000001")
        XCTAssertNil(FriendsAPI.userId(inLink: "https://download.lynxce.cn/f/abc"))
        XCTAssertNil(FriendsAPI.userId(inLink: "https://evil.example/f/cm_me_000001"))
        XCTAssertNil(FriendsAPI.userId(inLink: "lynxce://friend/cm_me_000001!x"))
    }

    func testFriendsAreGroupedByInitialWithChineseByPinyin() {
        func person(_ name: String, remark: String? = nil) -> FriendPerson {
            FriendPerson(userId: name, displayName: name, remark: remark)
        }
        let sections = FriendsAPI.sections([person("赵磊"), person("Amy"), person("Bob 林", remark: "设计"), person("🙂"), person("bella")])
        XCTAssertEqual(sections.map(\.letter), ["A", "B", "S", "Z", "#"])
        XCTAssertEqual(sections[1].friends.map(\.displayName), ["bella"])
        XCTAssertEqual(sections[2].friends.map(\.name), ["设计"])
    }

    func testMessagesDecodeFromTheServer() throws {
        let json = #"{"id":"m1","conversation_id":"dm_1","sender_id":"u1","sender_kind":"user","content":"hi","attachments":[{"kind":"image","key":"k","url":"https://x/y.png","width":10,"height":20}],"client_message_id":null,"recalled":false,"created_at":"2026-12-03T10:00:00.123Z"}"#
        let message = try FriendsAPI.decoder.decode(FriendMessage.self, from: Data(json.utf8))
        XCTAssertEqual(message.attachments.first?.height, 20)
        XCTAssertFalse(message.pending)
        XCTAssertNotEqual(message.date, .distantPast)
        let event = FriendEvent(json: #"{"type":"message.recalled","conversation_id":"dm_1","message_id":"m1"}"#)
        XCTAssertEqual(event?.messageId, "m1")
        XCTAssertNil(try FriendsAPI.decoder.decode(FriendPerson?.self, from: Data("null".utf8)))
    }
}

@MainActor
final class NotificationInboxKindTests: XCTestCase {
    func testInboxKeepsTheKind() {
        let parsed = NotificationInbox.parse([
            "latest_id": 3,
            "notifications": [
                ["id": 2, "kind": "cron_failed", "title": "Chief", "body": "Task didn't finish", "data": ["agent_id": "a1", "thread_id": ""]],
                ["id": 3, "title": "Chief", "body": "Done", "data": ["agent_id": "a1", "thread_id": "t1"]],
            ],
        ])
        XCTAssertEqual(parsed.items.map(\.kind), ["cron_failed", "cron"])
        XCTAssertEqual(parsed.items.first?.threadId, "")
        XCTAssertEqual(parsed.latest, 3)
    }
}

@MainActor
final class DirectoryLayoutTests: XCTestCase {
    private func bot(_ id: String) -> BotProfile { BotProfile(id: id, name: id, look: .fallback, isChief: false) }
    private func group(_ id: String) -> GroupSummary { GroupSummary(id: id, name: id, members: []) }

    func testBlocksFollowTheWebSidebar() {
        let layout = DirectoryLayout(workspace: [
            "revision": 4,
            "pinned": ["bot:p", "bot:s2"],
            "sections": [
                ["name": "Shop", "items": ["bot:s1", "group:team", "bot:s2", "bot:gone"], "color": "orange"],
                ["name": "Trade", "items": ["bot:t1"], "collapsed": true],
                ["name": "Empty", "items": []],
            ],
        ])
        XCTAssertEqual(layout.revision, 4)
        let blocks = layout.blocks(
            bots: [bot("s1"), bot("loose"), bot("p"), bot("s2"), bot("t1")],
            groups: [group("team"), group("trip")]
        )
        XCTAssertEqual(blocks.map(\.id), ["pinned", "groups", "section:Shop", "section:Trade", "bots"])
        XCTAssertEqual(blocks[0].entries.map(\.id), ["bot:p"])
        XCTAssertEqual(blocks[1].entries.map(\.id), ["group:trip"])
        // Pinned first, then group chats, then Bots; a stale key is ignored.
        XCTAssertEqual(blocks[2].entries.map(\.id), ["bot:s2", "group:team", "bot:s1"])
        XCTAssertEqual(blocks[2].color, "orange")
        XCTAssertTrue(blocks[3].collapsed)
        XCTAssertEqual(blocks[4].entries.map(\.id), ["bot:loose"])
    }

    func testSearchKeepsSectionsOpenAndDropsEmptyOnes() {
        let layout = DirectoryLayout(sections: [.init(name: "Trade", items: ["bot:t1"], collapsed: true)])
        let found = layout.blocks(bots: [bot("t1")], groups: [], searching: true)
        XCTAssertEqual(found.map(\.id), ["section:Trade"])
        XCTAssertFalse(found[0].collapsed)
        XCTAssertTrue(layout.blocks(bots: [], groups: [], searching: true).isEmpty)
    }

    func testNoLayoutKeepsGroupsThenBots() {
        let blocks = DirectoryLayout().blocks(bots: [bot("a")], groups: [group("g")])
        XCTAssertEqual(blocks.map(\.id), ["groups", "bots"])
    }

    func testLayoutBodyRoundTrips() throws {
        var layout = DirectoryLayout(
            sections: [.init(name: "Shop", items: ["bot:a"], collapsed: true, color: "pink")], pinned: ["group:g"], revision: 2
        )
        let data = try JSONSerialization.data(withJSONObject: layout.body)
        let decoded = DirectoryLayout(workspace: try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any]))
        XCTAssertEqual(decoded, layout)
        layout.sections[0].color = nil
        XCTAssertNil((layout.body["sections"] as? [[String: Any]])?.first?["color"])
    }
}

@MainActor
final class EnterpriseOfferTests: XCTestCase {
    private func decode(_ json: String) throws -> EnterpriseDiscovery {
        try JSONDecoder().decode(EnterpriseDiscovery.self, from: Data(json.utf8))
    }

    func testDecodesDiscovery() throws {
        let d = try decode("""
        {"offer":true,"is_enterprise":true,"active":false,"can_manage":true,
         "organization_name":"Acme","plan_name":null,"pricing_url":"https://octop-bot.lynxce.cn/pricing.html#enterprise"}
        """)
        XCTAssertTrue(d.offer && d.isEnterprise && d.canManage)
        XCTAssertFalse(d.active)
        XCTAssertEqual(d.organizationName, "Acme")
        XCTAssertFalse(EnterpriseOffer.standing(d).isActive)
        XCTAssertTrue(EnterpriseOffer.standing(try decode(#"{"offer":false,"is_enterprise":true,"active":true}"#)).isActive)
        XCTAssertFalse(EnterpriseOffer.standing(nil).isActive)
        XCTAssertNil(d.instance)
    }

    func testDecodesMemberQuota() throws {
        func body(_ text: String) throws -> Any { try JSONSerialization.jsonObject(with: Data(text.utf8)) }
        let quota = EnterpriseQuota(json: try body(#"{"limited":true,"monthly_credits":100,"used_credits":37.5,"remaining_credits":62.5}"#))
        XCTAssertEqual(quota?.monthly, 100)
        XCTAssertEqual(quota?.used, 37.5)
        // Sharing the company credits, or no limit to show, is no quota line at all.
        XCTAssertNil(EnterpriseQuota(json: try body(#"{"limited":false}"#)))
        XCTAssertNil(EnterpriseQuota(json: try body(#"{"limited":true,"monthly_credits":null}"#)))
        XCTAssertNil(EnterpriseQuota(json: nil))
    }

    func testEnterpriseBrowserSignIn() throws {
        XCTAssertTrue(ServerBackend.isBrowserSignIn(["sign_in": ["lynxce_browser"]]))
        XCTAssertFalse(ServerBackend.isBrowserSignIn(["sign_in": ["lynxce"]]))
        XCTAssertFalse(ServerBackend.isBrowserSignIn([:]))
        // A private deployment (enterprise license) signs in with the server's own accounts.
        XCTAssertTrue(ServerBackend.isPasswordSignIn(["sign_in": ["password"]]))
        XCTAssertFalse(ServerBackend.isPasswordSignIn(["sign_in": ["lynxce", "password"]]))
        XCTAssertFalse(ServerBackend.isPasswordSignIn([:]))
        let base = URL(string: "https://acme.bot.lynxce.cn")!
        XCTAssertEqual(EnterpriseLogin.startURL(base).absoluteString, "https://acme.bot.lynxce.cn/api/enterprise/login?client=app")
        XCTAssertEqual(EnterpriseLogin.outcome(URL(string: "octop-bot://enterprise-login#code=a-b_c")!), .code("a-b_c"))
        XCTAssertEqual(EnterpriseLogin.outcome(URL(string: "octop-bot://enterprise-login#error=not_member")!), .failed("not_member"))
        XCTAssertEqual(EnterpriseLogin.outcome(URL(string: "octop-bot://enterprise-login")!), .failed("generic"))
        XCTAssertNil(EnterpriseLogin.outcome(URL(string: "octop-bot://recharge/done")!))
        XCTAssertEqual(EnterpriseLogin.message("not_member"), L("enterprise.login.error.notMember"))
        XCTAssertEqual(EnterpriseLogin.message("denied"), L("enterprise.login.error.denied"))
        XCTAssertEqual(EnterpriseLogin.message("exchange"), L("enterprise.login.error.generic"))
    }

    func testDecodesCompanyInstance() throws {
        let sleeping = try decode(#"{"offer":false,"instance_url":"https://acme.bot.lynxce.cn","instance_status":"sleeping"}"#)
        XCTAssertEqual(sleeping.instance?.url.absoluteString, "https://acme.bot.lynxce.cn")
        XCTAssertEqual(sleeping.instance?.status, .sleeping)
        XCTAssertTrue(sleeping.instance?.canEnter == true)
        let paused = try decode(#"{"offer":false,"instance_url":"https://acme.bot.lynxce.cn","instance_status":"suspended"}"#)
        XCTAssertFalse(paused.instance?.canEnter == true)
        XCTAssertNotNil(paused.instance)
        // Plain http, an unknown status or a missing half is no way in at all.
        XCTAssertNil(try decode(#"{"instance_url":"http://acme.bot.lynxce.cn","instance_status":"active"}"#).instance)
        XCTAssertNil(try decode(#"{"instance_url":"https://acme.bot.lynxce.cn","instance_status":"ready"}"#).instance)
        XCTAssertNil(try decode(#"{"instance_url":null,"instance_status":null}"#).instance)
    }
}
