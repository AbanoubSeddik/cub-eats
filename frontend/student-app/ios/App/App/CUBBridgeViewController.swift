// The app's root view controller. MainViewController (live updates) picks the
// web bundle and registers LiveUpdatePlugin; this subclass adds the
// LiveActivityPlugin (local app-target plugin, registered per Capacitor's
// "custom native code" docs) and deep links from the widget / Live Activity
// (cubeats://open?path=…).

import UIKit
import WebKit
import Capacitor

class CUBBridgeViewController: MainViewController {
    override open func capacitorDidLoad() {
        super.capacitorDidLoad()
        bridge?.registerPluginInstance(LiveActivityPlugin())
        DeepLinkRouter.shared.attach(self)
        #if DEBUG
        // Simulator testing without the "Open in CUB Eats?" prompt that
        // `simctl openurl` shows: `-CUBOpenPath /orders/12` goes through the
        // same allowlisted router as a real deep link.
        if let path = UserDefaults.standard.string(forKey: "CUBOpenPath"), let url = DeepLink.url(path: path) {
            DeepLinkRouter.shared.handle(url)
        }
        #if canImport(ActivityKit)
        LiveActivityDemo.runIfRequested()
        #endif
        #endif
    }
}

/// Routes an allowlisted deep link into the React app without a reload:
/// history.pushState + a popstate event, which React Router's
/// BrowserRouter listens to. On a cold start the path is applied as soon
/// as the web view has loaded (the router then reads it on mount).
final class DeepLinkRouter {
    static let shared = DeepLinkRouter()

    private weak var controller: CAPBridgeViewController?
    private var pendingPath: String?

    func attach(_ controller: CAPBridgeViewController) {
        self.controller = controller
        flush(attempt: 0)
    }

    /// True if the URL was one of ours (handled or queued).
    @discardableResult
    func handle(_ url: URL) -> Bool {
        guard let path = DeepLink.path(from: url) else { return false }
        pendingPath = path
        DispatchQueue.main.async { self.flush(attempt: 0) }
        return true
    }

    private func flush(attempt: Int) {
        guard let path = pendingPath else { return }
        guard let webView = controller?.webView, webView.url != nil, !webView.isLoading else {
            if attempt < 40 {
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) { self.flush(attempt: attempt + 1) }
            }
            return
        }
        pendingPath = nil
        // `path` passed the allowlist (digits and fixed segments only);
        // JSON-encode it anyway so it can never break out of the string.
        guard let data = try? JSONSerialization.data(withJSONObject: [path], options: []),
              let array = String(data: data, encoding: .utf8) else { return }
        let script = "(function(p){if(location.pathname!==p){history.pushState(null,'',p);"
            + "dispatchEvent(new PopStateEvent('popstate'));}})(\(array)[0]);"
        webView.evaluateJavaScript(script, completionHandler: nil)
    }
}
