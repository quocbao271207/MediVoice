import SwiftUI
import WebKit

/// MediVoice Edge on iPhone / iPad: a full-screen web view over the in-app server
/// (127.0.0.1:8765), the screen kept on for long sessions. Everything runs on the device;
/// nothing goes online. Same structure as the Android tablet app (android/MainActivity.kt).
@main
struct MediVoiceApp: App {
    @StateObject private var boot = Boot.shared
    @Environment(\.scenePhase) private var scenePhase

    var body: some Scene {
        WindowGroup {
            Group {
                if let error = boot.error {
                    Text(error).font(.title3).padding(32)
                } else {
                    WebView(url: URL(string: "http://127.0.0.1:\(Boot.port)/")!)
                        .ignoresSafeArea(.container)
                }
            }
            .background(Color(red: 0xED / 255, green: 0xF2 / 255, blue: 0xF8 / 255))
            .statusBarHidden(true)
            .persistentSystemOverlays(.hidden)
            .onAppear { UIApplication.shared.isIdleTimerDisabled = true }
            .onChange(of: scenePhase) { _, phase in
                if phase == .background { boot.engine?.stopSignListen() }
            }
        }
    }
}

/// Starts the engine and the server once per process.
final class Boot: ObservableObject {
    static let shared = Boot()
    static let port: UInt16 = 8765
    @Published var error: String?
    let models = Models.documents
    private(set) var engine: Engine?
    private(set) var api: Api?
    private let server = LocalServer()

    private init() {
        models.ensureFolder()
        AudioSession.configure()
        AudioSession.requestMic { _ in }
        let e = Engine(models: models)
        let a = Api(engine: e)
        server.handler = { req, reply in a.handle(req, reply) }
        do {
            try server.start(port: Boot.port)
        } catch {
            self.error = "Không mở được máy chủ nội bộ 127.0.0.1:\(Boot.port): \(error.localizedDescription)"
        }
        engine = e
        api = a
        e.warmUp()
    }
}

struct WebView: UIViewRepresentable {
    let url: URL

    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeUIView(context: Context) -> WKWebView {
        let cfg = WKWebViewConfiguration()
        // Distinguish this embedded server from Android, which provides its own learning API.
        cfg.applicationNameForUserAgent = "MediVoice-iOS"
        cfg.allowsInlineMediaPlayback = true
        cfg.mediaTypesRequiringUserActionForPlayback = []
        cfg.websiteDataStore = .default()
        let w = WKWebView(frame: .zero, configuration: cfg)
        w.isOpaque = false
        w.backgroundColor = UIColor(red: 0xED / 255, green: 0xF2 / 255, blue: 0xF8 / 255, alpha: 1)
        w.scrollView.contentInsetAdjustmentBehavior = .never
        // The page keeps the header and tabs fixed. Only its inner panes should scroll.
        w.scrollView.bounces = false
        w.scrollView.alwaysBounceHorizontal = false
        w.scrollView.alwaysBounceVertical = false
        w.scrollView.scrollsToTop = false
        w.scrollView.isDirectionalLockEnabled = true
        // A horizontal swipe in a lesson must not navigate to a previous tab.
        w.allowsBackForwardNavigationGestures = false
        w.uiDelegate = context.coordinator
        w.navigationDelegate = context.coordinator
        #if DEBUG
        if #available(iOS 16.4, *) { w.isInspectable = true }   // Safari › Develop › device
        #endif
        context.coordinator.load(w, url)
        return w
    }

    func updateUIView(_ w: WKWebView, context: Context) {}

    final class Coordinator: NSObject, WKUIDelegate, WKNavigationDelegate {
        private var url: URL?

        func load(_ w: WKWebView, _ url: URL) {
            self.url = url
            w.load(URLRequest(url: url))
        }

        /// The sign-language screen asks for the camera; the page is our own bundled UI on
        /// 127.0.0.1, so grant without a second prompt (iOS still shows its own permission once).
        func webView(_ webView: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin,
                     initiatedByFrame frame: WKFrameInfo, type: WKMediaCaptureType,
                     decisionHandler: @escaping (WKPermissionDecision) -> Void) {
            decisionHandler(origin.host == "127.0.0.1" ? .grant : .deny)
        }

        /// The server may still be starting on the very first launch: retry instead of a blank page.
        func webView(_ w: WKWebView, didFailProvisionalNavigation nav: WKNavigation!, withError error: Error) {
            guard let url else { return }
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { w.load(URLRequest(url: url)) }
        }

        /// Exported files (sign templates, summaries) open in the share sheet instead of leaving the app.
        func webView(_ w: WKWebView, decidePolicyFor action: WKNavigationAction,
                     decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            if let u = action.request.url, u.host != "127.0.0.1", u.scheme == "http" || u.scheme == "https" {
                decisionHandler(.cancel)   // offline app: never navigate away
                return
            }
            decisionHandler(.allow)
        }
    }
}
