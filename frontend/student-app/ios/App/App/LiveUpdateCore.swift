// Live updates (signed over-the-air web bundles) — platform-neutral core.
//
// Foundation + CryptoKit only (no UIKit, no Capacitor) so it compiles and is
// tested on macOS too: native-tests/ios/main.swift cross-checks it against
// scripts/live_update.py (the reference implementation of every rule here)
// and against the Java twin in android/.../liveupdate/LiveUpdateCore.java.
// See CLAUDE.md "Live updates & feature flags".
//
// Security model: the update server is NOT trusted. A bundle is only ever
// installed if (1) the manifest carries a valid Ed25519 signature from the
// public key baked into this app, (2) it is for this app/channel, newer than
// anything installed, compatible with this native version, and (3) every
// file matches the size and SHA-256 the signed manifest lists. Paths are
// validated so no file can land outside the bundle directory.

import CryptoKit
import Foundation

enum LiveUpdateError: Error, Equatable, CustomStringConvertible {
    case invalid(String)
    var description: String {
        switch self {
        case .invalid(let reason): return reason
        }
    }
}

enum LiveUpdateLimits {
    static let format = 1
    static let maxEnvelopeBytes = 1024 * 1024
    static let maxFiles = 2000
    static let maxFileBytes = 25 * 1024 * 1024
    static let maxTotalBytes = 100 * 1024 * 1024
    static let maxPathLength = 512
    static let maxPathSegments = 16
    static let maxBadEntries = 20
}

struct BundleFile: Equatable {
    let path: String
    let sha256: String
    let size: Int
}

struct BundleManifest: Equatable {
    let version: String
    let sequence: Int64
    let minNativeVersion: String
    let files: [BundleFile]
    var ref: BundleRef { BundleRef(version: version, sequence: sequence) }
}

enum LiveUpdateRules {
    static let signingContext = Data("cubeats-live-update-v1\n".utf8)

    private static let alnum = Set("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz")
    private static let segmentFirst = alnum.union("_@+~-")
    private static let segmentRest = segmentFirst.union(".")
    private static let versionRest = alnum.union("._-")
    private static let hexLower = Set("0123456789abcdef")

    /// Bundle-relative path: '/'-separated segments, none empty, none
    /// starting with '.', conservative charset (so no '..', no absolute
    /// path, no backslash, no NUL, no percent-escapes).
    static func validatePath(_ path: String) throws {
        guard !path.isEmpty, path.utf8.count <= LiveUpdateLimits.maxPathLength else {
            throw LiveUpdateError.invalid("bad path")
        }
        let segments = path.split(separator: "/", omittingEmptySubsequences: false)
        guard segments.count <= LiveUpdateLimits.maxPathSegments else { throw LiveUpdateError.invalid("path too deep") }
        for segment in segments {
            guard let first = segment.first, segment.count <= 255, segmentFirst.contains(first),
                  segment.dropFirst().allSatisfy({ segmentRest.contains($0) }) else {
                throw LiveUpdateError.invalid("bad path")
            }
        }
    }

    static func validateVersion(_ version: String) -> Bool {
        guard let first = version.first, version.count <= 64, alnum.contains(first) else { return false }
        return version.dropFirst().allSatisfy { versionRest.contains($0) }
    }

    /// "1", "1.2", "1.2.3", "1.2.3.4" (each part 1-9 digits), padded to 4.
    static func parseNativeVersion(_ value: String) throws -> [Int] {
        let parts = value.split(separator: ".", omittingEmptySubsequences: false)
        guard (1...4).contains(parts.count) else { throw LiveUpdateError.invalid("bad native version") }
        var numbers: [Int] = []
        for part in parts {
            guard (1...9).contains(part.count), part.allSatisfy({ $0.isASCII && $0.isNumber }), let n = Int(part) else {
                throw LiveUpdateError.invalid("bad native version")
            }
            numbers.append(n)
        }
        return numbers + Array(repeating: 0, count: 4 - numbers.count)
    }

    static func nativeVersion(_ installed: String, satisfies minimum: String) -> Bool {
        guard let have = try? parseNativeVersion(installed), let need = try? parseNativeVersion(minimum) else { return false }
        return have.lexicographicallyPrecedes(need) == false
    }

    static func sha256Hex(_ data: Data) -> String {
        SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    }

    /// https only. Plain http is accepted for 127.0.0.1 / localhost when
    /// `allowLoopbackHTTP` (debug builds only — simulator testing).
    static func isAllowedUpdateURL(_ url: URL, allowLoopbackHTTP: Bool) -> Bool {
        guard let scheme = url.scheme?.lowercased(), let host = url.host?.lowercased(), !host.isEmpty,
              url.user == nil, url.password == nil, url.query == nil, url.fragment == nil else { return false }
        if scheme == "https" { return true }
        return allowLoopbackHTTP && scheme == "http" && (host == "127.0.0.1" || host == "localhost")
    }

    // MARK: Envelope + manifest

    /// Verifies the signature *before* looking at the manifest's content,
    /// then applies every manifest rule. Mirrors live_update.verify_envelope.
    static func verifyEnvelope(_ data: Data, publicKey: Data, appId: String, channel: String) throws -> BundleManifest {
        guard data.count <= LiveUpdateLimits.maxEnvelopeBytes else { throw LiveUpdateError.invalid("envelope too large") }
        guard let envelope = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            throw LiveUpdateError.invalid("envelope is not JSON")
        }
        guard isInt(envelope["format"], equalTo: LiveUpdateLimits.format) else {
            throw LiveUpdateError.invalid("unsupported envelope format")
        }
        guard let manifestB64 = envelope["manifest"] as? String, let signatureB64 = envelope["signature"] as? String,
              let manifestBytes = Data(base64Encoded: manifestB64), let signature = Data(base64Encoded: signatureB64) else {
            throw LiveUpdateError.invalid("bad base64")
        }
        guard signature.count == 64 else { throw LiveUpdateError.invalid("bad signature length") }
        guard let key = try? Curve25519.Signing.PublicKey(rawRepresentation: publicKey) else {
            throw LiveUpdateError.invalid("bad public key")
        }
        guard key.isValidSignature(signature, for: signingContext + manifestBytes) else {
            throw LiveUpdateError.invalid("signature does not verify")
        }
        guard let manifest = try? JSONSerialization.jsonObject(with: manifestBytes) as? [String: Any] else {
            throw LiveUpdateError.invalid("manifest is not JSON")
        }
        return try validateManifest(manifest, appId: appId, channel: channel)
    }

    static func validateManifest(_ m: [String: Any], appId: String, channel: String) throws -> BundleManifest {
        guard isInt(m["format"], equalTo: LiveUpdateLimits.format) else { throw LiveUpdateError.invalid("unsupported manifest format") }
        guard m["app_id"] as? String == appId, m["channel"] as? String == channel else {
            throw LiveUpdateError.invalid("manifest is for another app/channel")
        }
        guard let version = m["version"] as? String, validateVersion(version) else { throw LiveUpdateError.invalid("bad version") }
        guard let sequence = int64(m["sequence"]), sequence > 0, sequence < (Int64(1) << 53) else {
            throw LiveUpdateError.invalid("bad sequence")
        }
        guard let minNative = m["min_native_version"] as? String else { throw LiveUpdateError.invalid("bad native version") }
        _ = try parseNativeVersion(minNative)
        guard let list = m["files"] as? [Any], !list.isEmpty, list.count <= LiveUpdateLimits.maxFiles else {
            throw LiveUpdateError.invalid("bad file list")
        }
        var files: [BundleFile] = []
        var folded = Set<String>()
        var total = 0
        var hasIndex = false
        for item in list {
            guard let entry = item as? [String: Any], let path = entry["path"] as? String else {
                throw LiveUpdateError.invalid("bad file entry")
            }
            try validatePath(path)
            guard folded.insert(path.lowercased()).inserted else { throw LiveUpdateError.invalid("duplicate path") }
            guard let hash = entry["sha256"] as? String, hash.count == 64, hash.allSatisfy({ hexLower.contains($0) }) else {
                throw LiveUpdateError.invalid("bad sha256")
            }
            guard let size64 = int64(entry["size"]), size64 >= 0, size64 <= Int64(LiveUpdateLimits.maxFileBytes) else {
                throw LiveUpdateError.invalid("bad size")
            }
            total += Int(size64)
            if path == "index.html" { hasIndex = true }
            files.append(BundleFile(path: path, sha256: hash, size: Int(size64)))
        }
        guard total <= LiveUpdateLimits.maxTotalBytes else { throw LiveUpdateError.invalid("bundle too large") }
        guard hasIndex else { throw LiveUpdateError.invalid("bundle has no index.html") }
        return BundleManifest(version: version, sequence: sequence, minNativeVersion: minNative, files: files)
    }

    /// JSON integers only: rejects booleans (NSNumber in Foundation) and
    /// floating-point values.
    private static func int64(_ value: Any?) -> Int64? {
        guard let number = value as? NSNumber, CFGetTypeID(number) != CFBooleanGetTypeID(),
              !CFNumberIsFloatType(number) else { return nil }
        return number.int64Value
    }

    private static func isInt(_ value: Any?, equalTo expected: Int) -> Bool {
        int64(value) == Int64(expected)
    }
}

// MARK: - State machine

struct BundleRef: Codable, Equatable {
    var version: String
    var sequence: Int64
}

/// Persisted in <root>/state.json.
///   current — confirmed good (notifyAppReady was called while it ran)
///   pending — downloaded + verified, applied on the next cold start
///   trial   — being tried this launch; still set at the next launch = it
///             never confirmed (crash, hang, or bad build) → rolled back
struct LiveUpdateState: Codable, Equatable {
    var nativeBuild: String = ""
    var current: BundleRef?
    var pending: BundleRef?
    var trial: BundleRef?
    var bad: [Int64] = []
}

enum LaunchChoice: Equatable {
    case builtin
    case bundle(BundleRef)
}

enum DownloadDecision: Equatable {
    case download
    case upToDate
    case incompatible
    case knownBad
}

enum LiveUpdateStateMachine {
    /// Cold start. `exists` says whether a bundle's directory is complete.
    static func launch(_ input: LiveUpdateState, nativeBuild: String, exists: (BundleRef) -> Bool) -> (LiveUpdateState, LaunchChoice) {
        var state = input
        if state.nativeBuild != nativeBuild {
            // New App Store/Play binary: its built-in bundle is the new
            // baseline; everything downloaded for the old binary goes.
            state = LiveUpdateState(nativeBuild: nativeBuild)
            return (state, .builtin)
        }
        if let trial = state.trial {
            state.bad = markBad(state.bad, trial.sequence)
            state.trial = nil
        }
        if let pending = state.pending {
            state.pending = nil
            if !state.bad.contains(pending.sequence), exists(pending) {
                state.trial = pending
                return (state, .bundle(pending))
            }
        }
        if let current = state.current {
            if exists(current) { return (state, .bundle(current)) }
            state.current = nil
        }
        return (state, .builtin)
    }

    /// notifyAppReady(version) from the running JS. Only the trial bundle's
    /// own JS can confirm it (an old cached script reporting another
    /// version must not).
    static func appReady(_ input: LiveUpdateState, version: String) -> (LiveUpdateState, Bool) {
        var state = input
        guard let trial = state.trial else { return (state, true) }
        guard trial.version == version else { return (state, false) }
        state.current = trial
        state.trial = nil
        return (state, true)
    }

    /// The trial didn't confirm within the timeout: mark it bad and go back
    /// to the last good bundle (or the built-in one) right away.
    static func trialTimedOut(_ input: LiveUpdateState, exists: (BundleRef) -> Bool) -> (LiveUpdateState, LaunchChoice) {
        var state = input
        guard let trial = state.trial else {
            if let current = state.current, exists(current) { return (state, .bundle(current)) }
            return (state, .builtin)
        }
        state.bad = markBad(state.bad, trial.sequence)
        state.trial = nil
        if let current = state.current, exists(current) { return (state, .bundle(current)) }
        state.current = nil
        return (state, .builtin)
    }

    static func shouldDownload(_ state: LiveUpdateState, builtinSequence: Int64, manifest: BundleManifest, nativeVersion: String) -> DownloadDecision {
        if state.bad.contains(manifest.sequence) { return .knownBad }
        let newest = [builtinSequence, state.current?.sequence ?? 0, state.pending?.sequence ?? 0, state.trial?.sequence ?? 0].max() ?? 0
        if manifest.sequence <= newest { return .upToDate }
        if !LiveUpdateRules.nativeVersion(nativeVersion, satisfies: manifest.minNativeVersion) { return .incompatible }
        return .download
    }

    static func downloaded(_ input: LiveUpdateState, _ ref: BundleRef) -> LiveUpdateState {
        var state = input
        state.pending = ref
        return state
    }

    private static func markBad(_ bad: [Int64], _ sequence: Int64) -> [Int64] {
        var out = bad.filter { $0 != sequence }
        out.append(sequence)
        return Array(out.suffix(LiveUpdateLimits.maxBadEntries))
    }
}

// MARK: - Storage

/// <root>/state.json, <root>/bundles/<version>/..., <root>/tmp/...
/// Root is in Application Support (private to the app, excluded from
/// backups by the plugin).
final class LiveUpdateStore {
    let root: URL
    private let fm = FileManager.default

    init(root: URL) {
        self.root = root
    }

    var bundlesDir: URL { root.appendingPathComponent("bundles", isDirectory: true) }
    private var tmpDir: URL { root.appendingPathComponent("tmp", isDirectory: true) }
    private var stateURL: URL { root.appendingPathComponent("state.json") }

    func bundleDir(_ ref: BundleRef) -> URL {
        bundlesDir.appendingPathComponent(ref.version, isDirectory: true)
    }

    func exists(_ ref: BundleRef) -> Bool {
        LiveUpdateRules.validateVersion(ref.version)
            && fm.fileExists(atPath: bundleDir(ref).appendingPathComponent("index.html").path)
    }

    func loadState() -> LiveUpdateState {
        guard let data = try? Data(contentsOf: stateURL),
              let state = try? JSONDecoder().decode(LiveUpdateState.self, from: data) else { return LiveUpdateState() }
        return state
    }

    func saveState(_ state: LiveUpdateState) throws {
        try fm.createDirectory(at: root, withIntermediateDirectories: true)
        try JSONEncoder().encode(state).write(to: stateURL, options: .atomic)
    }

    /// Deletes every bundle directory not referenced by `state`, and any
    /// leftover partial download.
    func cleanup(keeping state: LiveUpdateState) {
        let keep = Set([state.current, state.pending, state.trial].compactMap { $0?.version })
        if let names = try? fm.contentsOfDirectory(atPath: bundlesDir.path) {
            for name in names where !keep.contains(name) {
                try? fm.removeItem(at: bundlesDir.appendingPathComponent(name))
            }
        }
        try? fm.removeItem(at: tmpDir)
    }

    /// Downloads every file through `fetch(url, maxBytes)`, checks size and
    /// SHA-256, writes into a temp dir and moves it into place only when
    /// all files verified. Throws on the first mismatch (nothing installed).
    func install(_ manifest: BundleManifest, fileURL: (BundleFile) -> URL, fetch: (URL, Int) throws -> Data) throws -> BundleRef {
        let staging = tmpDir.appendingPathComponent("\(manifest.version)-\(UUID().uuidString)", isDirectory: true)
        try fm.createDirectory(at: staging, withIntermediateDirectories: true)
        let stagingPath = staging.standardizedFileURL.path + "/"
        do {
            for file in manifest.files {
                try LiveUpdateRules.validatePath(file.path)  // again: never trust the caller
                let data = try fetch(fileURL(file), file.size)
                guard data.count == file.size else { throw LiveUpdateError.invalid("size mismatch for \(file.path)") }
                guard LiveUpdateRules.sha256Hex(data) == file.sha256 else {
                    throw LiveUpdateError.invalid("hash mismatch for \(file.path)")
                }
                let target = staging.appendingPathComponent(file.path).standardizedFileURL
                guard target.path.hasPrefix(stagingPath) else { throw LiveUpdateError.invalid("path escapes bundle") }
                try fm.createDirectory(at: target.deletingLastPathComponent(), withIntermediateDirectories: true)
                try data.write(to: target, options: .atomic)
            }
            try fm.createDirectory(at: bundlesDir, withIntermediateDirectories: true)
            let ref = manifest.ref
            let destination = bundleDir(ref)
            if fm.fileExists(atPath: destination.path) { try fm.removeItem(at: destination) }
            try fm.moveItem(at: staging, to: destination)
            return ref
        } catch {
            try? fm.removeItem(at: staging)
            throw error
        }
    }

    /// The built-in bundle's own sequence (written by the publish script
    /// into cubeats-bundle.json); 0 when the app was built without it.
    static func builtinSequence(webDir: URL) -> Int64 {
        guard let data = try? Data(contentsOf: webDir.appendingPathComponent("cubeats-bundle.json")),
              let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let number = json["sequence"] as? NSNumber else { return 0 }
        return number.int64Value
    }
}
