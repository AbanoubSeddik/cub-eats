// Off-device test of ios/App/App/LiveUpdateCore.swift (macOS, no Xcode
// needed). Built and run by scripts/tests/test_live_update.py:
//   swiftc -swift-version 5 LiveUpdateCore.swift main.swift -o harness
//   ./harness <vectors dir> <scratch dir>
// Vectors come from the Python reference (scripts/live_update.py).

import Foundation

var failures: [String] = []
var checks = 0

func check(_ condition: Bool, _ message: @autoclosure () -> String) {
    checks += 1
    if !condition { failures.append(message()) }
}

let args = CommandLine.arguments
guard args.count == 3 else {
    print("usage: harness <vectors dir> <scratch dir>")
    exit(2)
}
let vectorsDir = URL(fileURLWithPath: args[1])
let scratch = URL(fileURLWithPath: args[2])
try? FileManager.default.removeItem(at: scratch)

let vectors = try JSONSerialization.jsonObject(with: Data(contentsOf: vectorsDir.appendingPathComponent("vectors.json"))) as! [String: Any]
let publicKey = Data(base64Encoded: vectors["public_key"] as! String)!
let appId = vectors["app_id"] as! String
let channel = vectors["channel"] as! String

// 1. Envelopes: same accept/reject as Python.
for (name, ok) in vectors["envelopes"] as! [String: Bool] {
    let data = try Data(contentsOf: vectorsDir.appendingPathComponent("envelopes/\(name).json"))
    do {
        let manifest = try LiveUpdateRules.verifyEnvelope(data, publicKey: publicKey, appId: appId, channel: channel)
        check(ok, "envelope \(name): accepted, expected reject")
        if name == "valid" {
            let expected = vectors["valid_manifest"] as! [String: Any]
            check(manifest.version == expected["version"] as! String, "valid: version")
            check(manifest.sequence == (expected["sequence"] as! NSNumber).int64Value, "valid: sequence")
            check(manifest.files.count == expected["files"] as! Int, "valid: file count")
        }
    } catch {
        check(!ok, "envelope \(name): rejected (\(error)), expected accept")
    }
}

// 2. Paths and native versions.
for case let pair as [Any] in vectors["paths"] as! [Any] {
    let path = pair[0] as! String
    let ok = pair[1] as! Bool
    let accepted = (try? LiveUpdateRules.validatePath(path)) != nil
    check(accepted == ok, "path \(path.debugDescription): accepted=\(accepted), expected \(ok)")
}
for case let row as [Any] in vectors["native"] as! [Any] {
    let result = LiveUpdateRules.nativeVersion(row[0] as! String, satisfies: row[1] as! String)
    check(result == row[2] as! Bool, "native \(row[0]) >= \(row[1]): \(result)")
}

// 3. URLs.
check(LiveUpdateRules.isAllowedUpdateURL(URL(string: "https://api.cubeats.de/bundles/student")!, allowLoopbackHTTP: false), "https ok")
check(!LiveUpdateRules.isAllowedUpdateURL(URL(string: "http://api.cubeats.de/bundles/student")!, allowLoopbackHTTP: true), "http remote refused")
check(!LiveUpdateRules.isAllowedUpdateURL(URL(string: "http://127.0.0.1:8765/b")!, allowLoopbackHTTP: false), "http loopback refused in release")
check(LiveUpdateRules.isAllowedUpdateURL(URL(string: "http://127.0.0.1:8765/b")!, allowLoopbackHTTP: true), "http loopback ok in debug")
check(!LiveUpdateRules.isAllowedUpdateURL(URL(string: "https://user:pw@api.cubeats.de/b")!, allowLoopbackHTTP: false), "userinfo refused")
check(!LiveUpdateRules.isAllowedUpdateURL(URL(string: "file:///etc/passwd")!, allowLoopbackHTTP: true), "file refused")

// 4. Install a real published bundle (and refuse tampered copies).
let bundle = vectors["bundle"] as! [String: Any]
let manifest = try LiveUpdateRules.verifyEnvelope(Data(contentsOf: URL(fileURLWithPath: bundle["latest"] as! String)),
                                                  publicKey: publicKey, appId: appId, channel: channel)
func localFetch(_ dir: String) -> (BundleFile) -> URL {
    { file in URL(fileURLWithPath: dir).appendingPathComponent(file.path) }
}
func readCapped(_ url: URL, _ size: Int) throws -> Data {
    guard let data = FileManager.default.contents(atPath: url.path) else { throw LiveUpdateError.invalid("missing") }
    guard data.count <= size else { throw LiveUpdateError.invalid("too large") }
    return data
}
let store = LiveUpdateStore(root: scratch.appendingPathComponent("store"))
for variant in bundle["variants"] as! [String] {
    do {
        _ = try store.install(manifest, fileURL: localFetch(vectorsDir.appendingPathComponent(variant).path), fetch: readCapped)
        check(false, "install \(variant): accepted")
    } catch {
        check(!FileManager.default.fileExists(atPath: store.bundleDir(manifest.ref).path), "install \(variant): partial bundle left")
    }
}
let ref = try store.install(manifest, fileURL: localFetch(bundle["files"] as! String), fetch: readCapped)
check(store.exists(ref), "installed bundle exists")
let installed = try FileManager.default.subpathsOfDirectory(atPath: store.bundleDir(ref).path)
    .filter { !$0.hasSuffix("assets") }
check(installed.count == bundle["count"] as! Int, "installed file count \(installed.count)")
check(LiveUpdateStore.builtinSequence(webDir: store.bundleDir(ref)) == manifest.sequence, "stamp sequence")
var keepState = LiveUpdateState(nativeBuild: "x")
keepState.current = ref
try store.saveState(keepState)
check(store.loadState() == keepState, "state round-trips")
store.cleanup(keeping: keepState)
check(store.exists(ref), "cleanup keeps current")
store.cleanup(keeping: LiveUpdateState(nativeBuild: "x"))
check(!store.exists(ref), "cleanup removes unreferenced")

// 5. State-machine scenarios (shared with the Java harness).
for case let scenario as [String: Any] in vectors["scenarios"] as! [Any] {
    let name = scenario["name"] as! String
    var state = LiveUpdateState()
    var missing = Set<String>()
    let exists: (BundleRef) -> Bool = { !missing.contains($0.version) }
    func label(_ choice: LaunchChoice) -> String? {
        if case .bundle(let ref) = choice { return ref.version }
        return nil
    }
    for case let step as [String: Any] in scenario["steps"] as! [Any] {
        let op = step["op"] as! String
        let expect = step["expect"] as? String
        switch op {
        case "launch":
            let (next, choice) = LiveUpdateStateMachine.launch(state, nativeBuild: step["native"] as! String, exists: exists)
            state = next
            check(label(choice) == expect, "\(name): launch → \(label(choice) ?? "builtin"), expected \(expect ?? "builtin")")
            if step.keys.contains("trial") {
                check(state.trial?.version == step["trial"] as? String, "\(name): trial \(state.trial?.version ?? "nil")")
            }
        case "download":
            state = LiveUpdateStateMachine.downloaded(state, BundleRef(version: step["version"] as! String,
                                                                       sequence: (step["sequence"] as! NSNumber).int64Value))
        case "ready":
            let (next, confirmed) = LiveUpdateStateMachine.appReady(state, version: step["version"] as! String)
            state = next
            check(confirmed == step["expect"] as! Bool, "\(name): ready → \(confirmed)")
        case "timeout":
            let (next, choice) = LiveUpdateStateMachine.trialTimedOut(state, exists: exists)
            state = next
            check(label(choice) == expect, "\(name): timeout → \(label(choice) ?? "builtin")")
        case "missing":
            missing.insert(step["version"] as! String)
        case "check":
            check(state.current?.version == step["current"] as? String, "\(name): current \(state.current?.version ?? "nil")")
            check(state.pending?.version == step["pending"] as? String, "\(name): pending \(state.pending?.version ?? "nil")")
            check(state.trial?.version == step["trial"] as? String, "\(name): trial \(state.trial?.version ?? "nil")")
            check(state.bad == (step["bad"] as! [NSNumber]).map { $0.int64Value }, "\(name): bad \(state.bad)")
        case "should":
            let m = BundleManifest(version: "x", sequence: (step["sequence"] as! NSNumber).int64Value,
                                   minNativeVersion: step["min"] as! String, files: [])
            let decision = LiveUpdateStateMachine.shouldDownload(state, builtinSequence: (step["builtin"] as! NSNumber).int64Value,
                                                                 manifest: m, nativeVersion: step["native"] as! String)
            let names: [DownloadDecision: String] = [.download: "download", .upToDate: "up_to_date",
                                                     .incompatible: "incompatible", .knownBad: "known_bad"]
            check(names[decision] == expect, "\(name): should → \(names[decision]!), expected \(expect!)")
        default:
            check(false, "unknown op \(op)")
        }
    }
}

if failures.isEmpty {
    print("ALL PASSED (\(checks) checks)")
} else {
    print("FAILED \(failures.count)/\(checks):")
    failures.forEach { print("  - \($0)") }
    exit(1)
}
