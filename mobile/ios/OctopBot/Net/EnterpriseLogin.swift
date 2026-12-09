import AuthenticationServices
import Foundation
import UIKit

/// Signing in to a company's enterprise space in the browser (`server-info.sign_in == ["lynxce_browser"]`):
/// the member authorizes on Lynxce, the server sends the browser back to `octop-bot://enterprise-login`
/// with a one-time code, and the app exchanges that code for a session.
enum EnterpriseLogin {
    static let callbackScheme = "octop-bot"
    /// The old code sign-in on such a server answers 403 with this code.
    static let browserRequired = "ENTERPRISE_BROWSER_SIGN_IN"

    enum Outcome: Equatable {
        case code(String)
        /// `state`, `denied`, `invalid_token`, `exchange`, `not_member`, `disabled` or `generic`.
        case failed(String)
    }

    static func startURL(_ base: URL) -> URL {
        var components = URLComponents(url: base.appending(path: "/api/enterprise/login"), resolvingAgainstBaseURL: false)!
        components.queryItems = [URLQueryItem(name: "client", value: "app")]
        return components.url!
    }

    /// `octop-bot://enterprise-login#code=…` or `#error=…`; nil for any other URL.
    static func outcome(_ url: URL) -> Outcome? {
        guard url.scheme == callbackScheme, url.host() == "enterprise-login" else { return nil }
        var components = URLComponents()
        components.percentEncodedQuery = url.fragment(percentEncoded: true)
        let items = components.queryItems ?? []
        if let code = items.first(where: { $0.name == "code" })?.value, !code.isEmpty { return .code(code) }
        return .failed(items.first(where: { $0.name == "error" })?.value ?? "generic")
    }

    static func message(_ reason: String) -> String {
        switch reason {
        case "state": L("enterprise.login.error.state")
        case "denied": L("enterprise.login.error.denied")
        case "not_member": L("enterprise.login.error.notMember")
        case "disabled": L("enterprise.login.error.disabled")
        default: L("enterprise.login.error.generic")
        }
    }
}

/// The Lynxce authorization in a browser sheet. Not ephemeral: the server keeps the sign-in's state
/// in a cookie that must survive from the first page to the return.
final class EnterpriseBrowserSignIn: NSObject, ASWebAuthenticationPresentationContextProviding {
    /// The one-time code; `CancellationError` when the member closes the sheet.
    @MainActor
    func code(_ base: URL) async throws -> String {
        let url: URL = try await withCheckedThrowingContinuation { continuation in
            let web = ASWebAuthenticationSession(url: EnterpriseLogin.startURL(base), callbackURLScheme: EnterpriseLogin.callbackScheme) { url, error in
                if let url {
                    continuation.resume(returning: url)
                } else if (error as? ASWebAuthenticationSessionError)?.code == .canceledLogin {
                    continuation.resume(throwing: CancellationError())
                } else {
                    continuation.resume(throwing: APIError(kind: .network, status: 0, message: nil))
                }
            }
            web.presentationContextProvider = self
            web.prefersEphemeralWebBrowserSession = false
            if !web.start() { continuation.resume(throwing: APIError(kind: .network, status: 0, message: nil)) }
        }
        switch EnterpriseLogin.outcome(url) {
        case .code(let code): return code
        case .failed(let reason): throw APIError(kind: .rejected, status: 403, message: EnterpriseLogin.message(reason))
        case nil: throw APIError(kind: .rejected, status: 400, message: EnterpriseLogin.message("generic"))
        }
    }

    func presentationAnchor(for session: ASWebAuthenticationSession) -> ASPresentationAnchor {
        let scenes = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
        let scene = scenes.first { $0.activationState == .foregroundActive } ?? scenes.first
        return scene?.keyWindow ?? ASPresentationAnchor()
    }
}
