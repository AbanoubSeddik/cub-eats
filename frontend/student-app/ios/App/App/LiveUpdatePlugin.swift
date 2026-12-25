// Live updates — the Capacitor plugin (JS name "LiveUpdate") plus the
// launch-time bundle choice used by MainViewController. Logic lives in
// LiveUpdateCore.swift; this file is the iOS glue (config, URLSession,
// timers, WebView base path). See CLAUDE.md "Live updates & feature flags".
//
// Config (capacitor.config.ts → plugins.LiveUpdate, baked into the signed
// app, not changeable by a downloaded bundle):
//   updateUrl          e.g. https://api.cubeats.de/bundles/student
//   publicKey          base64 raw Ed25519 public key (empty → disabled)
//   appReadyTimeoutMs  default 10000

import Capacitor
import Foundation

enum LiveUpdateEnvironment {
    static let appId = "com.cubeats.student"
    static let channel = "student"

    static var root: URL {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        return base.appendingPathComponent("live-update", isDirectory: true)
    }

    static var builtinWebDir: URL? {
        Bundle.main.url(forResource: "public", withExtension: nil)
    }

    static var nativeVersion: String {
        Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "0"
    }

    /// Changes with every App Store / TestFlight build.
    static var nativeBuild: String {
        let build = Bundle.main.infoDictionary?["CFBundleVersion"] as? String ?? "0"
        return "\(nativeVersion)(\(build))"
    }

    static var allowLoopbackHTTP: Bool {
        #if DEBUG
        return true
        #else
        return false
        #endif
    }
}

/// Called once per cold start, before the WebView exists.
enum LiveUpdateLauncher {
    /// The directory to serve the web app from, or nil for the built-in one.
    static func prepareLaunch() -> URL? {
        let store = LiveUpdateStore(root: LiveUpdateEnvironment.root)
        let (state, choice) = LiveUpdateStateMachine.launch(
            store.loadState(), nativeBuild: LiveUpdateEnvironment.nativeBuild, exists: store.exists
        )
        do {
            try store.saveState(state)
        } catch {
            // Can't record the trial → can't roll it back safely: use built-in.
            CAPLog.print("LiveUpdate: cannot save state (\(error)); using the built-in bundle")
            return nil
        }
        store.cleanup(keeping: state)
        excludeFromBackup(LiveUpdateEnvironment.root)
        if case .bundle(let ref) = choice {
            CAPLog.print("LiveUpdate: launching bundle \(ref.version)\(state.trial == ref ? " (trial)" : "")")
            return store.bundleDir(ref)
        }
        return nil
    }

    private static func excludeFromBackup(_ url: URL) {
        var url = url
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try? url.setResourceValues(values)
    }
}

@objc(LiveUpdatePlugin)
public class LiveUpdatePlugin: CAPPlugin, CAPBridgedPlugin {
    public let identifier = "LiveUpdatePlugin"
    public let jsName = "LiveUpdate"
    public let pluginMethods: [CAPPluginMethod] = [
        CAPPluginMethod(name: "getState", returnType: CAPPluginReturnPromise),
        CAPPluginMethod(name: "sync", returnType: CAPPluginReturnPromise),
        CAPPluginMethod(name: "notifyAppReady", returnType: CAPPluginReturnPromise)
    ]

    private let queue = DispatchQueue(label: "com.cubeats.liveupdate")  // serialises all state access
    private let store = LiveUpdateStore(root: LiveUpdateEnvironment.root)
    private var syncing = false
    private var trialTimer: DispatchWorkItem?

    private var updateURL: URL? {
        guard let raw = getConfig().getString("updateUrl"), let url = URL(string: raw.trimmingCharacters(in: CharacterSet(charactersIn: "/"))),
              LiveUpdateRules.isAllowedUpdateURL(url, allowLoopbackHTTP: LiveUpdateEnvironment.allowLoopbackHTTP) else { return nil }
        return url
    }

    private var publicKey: Data? {
        guard let raw = getConfig().getString("publicKey"), let key = Data(base64Encoded: raw), key.count == 32 else { return nil }
        return key
    }

    override public func load() {
        let timeoutMs = max(2000, getConfig().getInt("appReadyTimeoutMs", 10000))
        queue.async {
            guard self.store.loadState().trial != nil else { return }
            let work = DispatchWorkItem { [weak self] in self?.trialDidTimeOut() }
            self.trialTimer = work
            self.queue.asyncAfter(deadline: .now() + .milliseconds(timeoutMs), execute: work)
        }
    }

    // MARK: JS methods

    @objc func getState(_ call: CAPPluginCall) {
        queue.async {
            let state = self.store.loadState()
            call.resolve([
                "enabled": self.updateURL != nil && self.publicKey != nil,
                "nativeVersion": LiveUpdateEnvironment.nativeVersion,
                "currentVersion": Self.nullable(state.current?.version),
                "pendingVersion": Self.nullable(state.pending?.version),
                "trialVersion": Self.nullable(state.trial?.version)
            ])
        }
    }

    @objc func notifyAppReady(_ call: CAPPluginCall) {
        let version = call.getString("version") ?? ""
        queue.async {
            let (state, confirmed) = LiveUpdateStateMachine.appReady(self.store.loadState(), version: version)
            if confirmed {
                self.trialTimer?.cancel()
                self.trialTimer = nil
                try? self.store.saveState(state)
                self.store.cleanup(keeping: state)
            }
            call.resolve(["confirmed": confirmed])
        }
    }

    /// Check → download → verify → stage as pending (applied next cold start).
    @objc func sync(_ call: CAPPluginCall) {
        guard let base = updateURL, let key = publicKey else {
            call.resolve(["status": "disabled"])
            return
        }
        queue.async {
            if self.syncing {
                call.resolve(["status": "busy"])
                return
            }
            self.syncing = true
            defer { self.syncing = false }
            do {
                let envelope = try LiveUpdateDownloader.fetch(base.appendingPathComponent("latest.json"),
                                                              maxBytes: LiveUpdateLimits.maxEnvelopeBytes, exact: false)
                let manifest = try LiveUpdateRules.verifyEnvelope(envelope, publicKey: key,
                                                                  appId: LiveUpdateEnvironment.appId,
                                                                  channel: LiveUpdateEnvironment.channel)
                let builtinSeq = LiveUpdateEnvironment.builtinWebDir.map(LiveUpdateStore.builtinSequence) ?? 0
                let decision = LiveUpdateStateMachine.shouldDownload(self.store.loadState(), builtinSequence: builtinSeq,
                                                                     manifest: manifest,
                                                                     nativeVersion: LiveUpdateEnvironment.nativeVersion)
                switch decision {
                case .upToDate: call.resolve(["status": "up_to_date"]); return
                case .incompatible: call.resolve(["status": "incompatible", "version": manifest.version]); return
                case .knownBad: call.resolve(["status": "known_bad", "version": manifest.version]); return
                case .download: break
                }
                let filesBase = base.appendingPathComponent(manifest.version).appendingPathComponent("files")
                let ref = try self.store.install(manifest, fileURL: { file in
                    // Validated path: only [A-Za-z0-9._@+~-] and '/', so no escaping needed.
                    URL(string: filesBase.absoluteString + "/" + file.path)!
                }, fetch: { url, size in
                    try LiveUpdateDownloader.fetch(url, maxBytes: size, exact: true)
                })
                let state = LiveUpdateStateMachine.downloaded(self.store.loadState(), ref)
                try self.store.saveState(state)
                self.store.cleanup(keeping: state)
                CAPLog.print("LiveUpdate: \(ref.version) downloaded; applies on next launch")
                call.resolve(["status": "downloaded", "version": ref.version])
            } catch {
                CAPLog.print("LiveUpdate: sync failed: \(error)")
                call.resolve(["status": "error", "error": "\(error)"])
            }
        }
    }

    private static func nullable(_ value: String?) -> Any {
        value ?? NSNull()
    }

    // MARK: Rollback

    private func trialDidTimeOut() {
        let (state, choice) = LiveUpdateStateMachine.trialTimedOut(store.loadState(), exists: store.exists)
        try? store.saveState(state)
        trialTimer = nil
        let path: String?
        switch choice {
        case .bundle(let ref): path = store.bundleDir(ref).path
        case .builtin: path = LiveUpdateEnvironment.builtinWebDir?.path
        }
        CAPLog.print("LiveUpdate: bundle did not call notifyAppReady in time; rolling back")
        guard let path else { return }
        DispatchQueue.main.async { [weak self] in
            (self?.bridge?.viewController as? CAPBridgeViewController)?.setServerBasePath(path: path)
        }
    }
}

/// Synchronous HTTPS GET with a hard size cap (call off the main thread).
/// Redirects are refused, so the bytes always come from the configured host.
final class LiveUpdateDownloader: NSObject, URLSessionDataDelegate {
    private let maxBytes: Int
    private var data = Data()
    private var failure: Error?
    private let done = DispatchSemaphore(value: 0)

    private init(maxBytes: Int) {
        self.maxBytes = maxBytes
    }

    static func fetch(_ url: URL, maxBytes: Int, exact: Bool) throws -> Data {
        guard LiveUpdateRules.isAllowedUpdateURL(url, allowLoopbackHTTP: LiveUpdateEnvironment.allowLoopbackHTTP) else {
            throw LiveUpdateError.invalid("refusing non-https URL")
        }
        let delegate = LiveUpdateDownloader(maxBytes: maxBytes)
        let config = URLSessionConfiguration.ephemeral
        config.requestCachePolicy = .reloadIgnoringLocalCacheData
        config.timeoutIntervalForRequest = 30
        config.timeoutIntervalForResource = 300
        let session = URLSession(configuration: config, delegate: delegate, delegateQueue: nil)
        defer { session.invalidateAndCancel() }
        session.dataTask(with: url).resume()
        delegate.done.wait()
        if let failure = delegate.failure { throw failure }
        if exact && delegate.data.count != maxBytes { throw LiveUpdateError.invalid("size mismatch") }
        return delegate.data
    }

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive response: URLResponse,
                    completionHandler: @escaping (URLSession.ResponseDisposition) -> Void) {
        guard let http = response as? HTTPURLResponse, http.statusCode == 200 else {
            failure = LiveUpdateError.invalid("HTTP \((response as? HTTPURLResponse)?.statusCode ?? 0)")
            completionHandler(.cancel)
            return
        }
        if response.expectedContentLength > Int64(maxBytes) {
            failure = LiveUpdateError.invalid("response too large")
            completionHandler(.cancel)
            return
        }
        completionHandler(.allow)
    }

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive chunk: Data) {
        if data.count + chunk.count > maxBytes {
            failure = LiveUpdateError.invalid("response too large")
            dataTask.cancel()
            return
        }
        data.append(chunk)
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        failure = LiveUpdateError.invalid("redirect refused")
        completionHandler(nil)
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        if failure == nil, let error { failure = error }
        done.signal()
    }
}
