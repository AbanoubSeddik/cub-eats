package com.cubeats.student.liveupdate;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.URI;
import java.nio.charset.Charset;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

/**
 * Live updates (signed over-the-air web bundles): platform-neutral core.
 * Pure Java (no android.* imports, no API newer than Android 7 / API 24) so
 * it compiles and is tested off-device: native-tests/android/ cross-checks
 * it against scripts/live_update.py (the reference for every rule here) and
 * the Swift twin ios/App/App/LiveUpdateCore.swift.
 *
 * Security model: the update server is NOT trusted. A bundle is installed
 * only if the manifest is signed (Ed25519) by the key baked into the app,
 * is for this app/channel, newer than what's installed, compatible with
 * this native version, and every file matches the size + SHA-256 the
 * signed manifest lists. Paths are validated so nothing lands outside the
 * bundle directory.
 */
public final class LiveUpdateCore {
    public static final int FORMAT = 1;
    public static final int MAX_ENVELOPE_BYTES = 1024 * 1024;
    public static final int MAX_FILES = 2000;
    public static final int MAX_FILE_BYTES = 25 * 1024 * 1024;
    public static final long MAX_TOTAL_BYTES = 100L * 1024 * 1024;
    public static final int MAX_PATH_LENGTH = 512;
    public static final int MAX_PATH_SEGMENTS = 16;
    public static final int MAX_BAD_ENTRIES = 20;
    static final Charset UTF8 = Charset.forName("UTF-8");
    public static final byte[] SIGNING_CONTEXT = "cubeats-live-update-v1\n".getBytes(UTF8);

    private LiveUpdateCore() {}

    public static final class InvalidBundle extends Exception {
        private static final long serialVersionUID = 1L;

        public InvalidBundle(String message) {
            super(message);
        }
    }

    public static final class BundleFile {
        public final String path;
        public final String sha256;
        public final int size;

        BundleFile(String path, String sha256, int size) {
            this.path = path;
            this.sha256 = sha256;
            this.size = size;
        }
    }

    public static final class Manifest {
        public final String version;
        public final long sequence;
        public final String minNativeVersion;
        public final List<BundleFile> files;

        Manifest(String version, long sequence, String minNativeVersion, List<BundleFile> files) {
            this.version = version;
            this.sequence = sequence;
            this.minNativeVersion = minNativeVersion;
            this.files = files;
        }

        public BundleRef ref() {
            return new BundleRef(version, sequence);
        }
    }

    public static final class BundleRef {
        public final String version;
        public final long sequence;

        public BundleRef(String version, long sequence) {
            this.version = version;
            this.sequence = sequence;
        }

        @Override
        public boolean equals(Object o) {
            if (!(o instanceof BundleRef)) return false;
            BundleRef other = (BundleRef) o;
            return version.equals(other.version) && sequence == other.sequence;
        }

        @Override
        public int hashCode() {
            return version.hashCode() * 31 + (int) (sequence ^ (sequence >>> 32));
        }
    }

    // ------------------------------------------------------------------
    // Rules
    // ------------------------------------------------------------------

    private static boolean isAlnum(char c) {
        return (c >= '0' && c <= '9') || (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z');
    }

    private static boolean segmentFirst(char c) {
        return isAlnum(c) || c == '_' || c == '@' || c == '+' || c == '~' || c == '-';
    }

    /** '/'-separated segments, none empty, none starting with '.', conservative charset. */
    public static void validatePath(String path) throws InvalidBundle {
        if (path == null || path.isEmpty() || path.length() > MAX_PATH_LENGTH) throw new InvalidBundle("bad path");
        String[] segments = path.split("/", -1);
        if (segments.length > MAX_PATH_SEGMENTS) throw new InvalidBundle("path too deep");
        for (String segment : segments) {
            if (segment.isEmpty() || segment.length() > 255 || !segmentFirst(segment.charAt(0))) throw new InvalidBundle("bad path");
            for (int k = 1; k < segment.length(); k++) {
                char c = segment.charAt(k);
                if (!segmentFirst(c) && c != '.') throw new InvalidBundle("bad path");
            }
        }
    }

    public static boolean validateVersion(String version) {
        if (version == null || version.isEmpty() || version.length() > 64 || !isAlnum(version.charAt(0))) return false;
        for (int k = 1; k < version.length(); k++) {
            char c = version.charAt(k);
            if (!isAlnum(c) && c != '.' && c != '_' && c != '-') return false;
        }
        return true;
    }

    public static int[] parseNativeVersion(String value) throws InvalidBundle {
        if (value == null) throw new InvalidBundle("bad native version");
        String[] parts = value.split("\\.", -1);
        if (parts.length < 1 || parts.length > 4) throw new InvalidBundle("bad native version");
        int[] out = new int[4];
        for (int k = 0; k < parts.length; k++) {
            String part = parts[k];
            if (part.isEmpty() || part.length() > 9) throw new InvalidBundle("bad native version");
            for (int j = 0; j < part.length(); j++) {
                char c = part.charAt(j);
                if (c < '0' || c > '9') throw new InvalidBundle("bad native version");
            }
            out[k] = Integer.parseInt(part);
        }
        return out;
    }

    public static boolean nativeVersionSatisfies(String installed, String minimum) {
        try {
            int[] have = parseNativeVersion(installed);
            int[] need = parseNativeVersion(minimum);
            for (int k = 0; k < 4; k++) {
                if (have[k] != need[k]) return have[k] > need[k];
            }
            return true;
        } catch (InvalidBundle e) {
            return false;
        }
    }

    /** https only; plain http only for 127.0.0.1/localhost when allowed (debug builds). */
    public static boolean isAllowedUpdateUrl(String url, boolean allowLoopbackHttp) {
        try {
            URI uri = new URI(url);
            String scheme = uri.getScheme() == null ? "" : uri.getScheme().toLowerCase(Locale.ROOT);
            String host = uri.getHost() == null ? "" : uri.getHost().toLowerCase(Locale.ROOT);
            if (host.isEmpty() || uri.getRawUserInfo() != null || uri.getRawQuery() != null || uri.getRawFragment() != null) return false;
            if (scheme.equals("https")) return true;
            return allowLoopbackHttp && scheme.equals("http") && (host.equals("127.0.0.1") || host.equals("localhost"));
        } catch (Exception e) {
            return false;
        }
    }

    public static String sha256Hex(byte[] data) {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256").digest(data);
            StringBuilder out = new StringBuilder(64);
            for (byte b : digest) out.append(String.format(Locale.ROOT, "%02x", b & 0xff));
            return out.toString();
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
    }

    /** Signature first, then parse + rules. Mirrors live_update.verify_envelope. */
    public static Manifest verifyEnvelope(byte[] data, byte[] publicKey, String appId, String channel) throws InvalidBundle {
        if (data == null || data.length > MAX_ENVELOPE_BYTES) throw new InvalidBundle("envelope too large");
        Map<?, ?> envelope;
        try {
            Object parsed = MiniJson.parse(new String(data, UTF8));
            if (!(parsed instanceof Map)) throw new InvalidBundle("envelope is not JSON");
            envelope = (Map<?, ?>) parsed;
        } catch (IllegalArgumentException e) {
            throw new InvalidBundle("envelope is not JSON");
        }
        if (!isInt(envelope.get("format"), FORMAT)) throw new InvalidBundle("unsupported envelope format");
        Object m = envelope.get("manifest");
        Object sig = envelope.get("signature");
        if (!(m instanceof String) || !(sig instanceof String)) throw new InvalidBundle("bad base64");
        byte[] manifestBytes = Base64Strict.decode((String) m);
        byte[] signature = Base64Strict.decode((String) sig);
        if (manifestBytes == null || signature == null) throw new InvalidBundle("bad base64");
        if (signature.length != 64) throw new InvalidBundle("bad signature length");
        if (publicKey == null || publicKey.length != 32) throw new InvalidBundle("bad public key");
        byte[] signed = new byte[SIGNING_CONTEXT.length + manifestBytes.length];
        System.arraycopy(SIGNING_CONTEXT, 0, signed, 0, SIGNING_CONTEXT.length);
        System.arraycopy(manifestBytes, 0, signed, SIGNING_CONTEXT.length, manifestBytes.length);
        if (!Ed25519.verify(publicKey, signed, signature)) throw new InvalidBundle("signature does not verify");
        Object manifest;
        try {
            manifest = MiniJson.parse(new String(manifestBytes, UTF8));
        } catch (IllegalArgumentException e) {
            throw new InvalidBundle("manifest is not JSON");
        }
        if (!(manifest instanceof Map)) throw new InvalidBundle("manifest is not JSON");
        return validateManifest((Map<?, ?>) manifest, appId, channel);
    }

    public static Manifest validateManifest(Map<?, ?> m, String appId, String channel) throws InvalidBundle {
        if (!isInt(m.get("format"), FORMAT)) throw new InvalidBundle("unsupported manifest format");
        if (!appId.equals(m.get("app_id")) || !channel.equals(m.get("channel"))) {
            throw new InvalidBundle("manifest is for another app/channel");
        }
        Object version = m.get("version");
        if (!(version instanceof String) || !validateVersion((String) version)) throw new InvalidBundle("bad version");
        Object sequence = m.get("sequence");
        if (!(sequence instanceof Long) || (Long) sequence <= 0 || (Long) sequence >= (1L << 53)) {
            throw new InvalidBundle("bad sequence");
        }
        Object minNative = m.get("min_native_version");
        if (!(minNative instanceof String)) throw new InvalidBundle("bad native version");
        parseNativeVersion((String) minNative);
        Object list = m.get("files");
        if (!(list instanceof List) || ((List<?>) list).isEmpty() || ((List<?>) list).size() > MAX_FILES) {
            throw new InvalidBundle("bad file list");
        }
        List<BundleFile> files = new ArrayList<>();
        Set<String> folded = new HashSet<>();
        long total = 0;
        boolean hasIndex = false;
        for (Object item : (List<?>) list) {
            if (!(item instanceof Map)) throw new InvalidBundle("bad file entry");
            Map<?, ?> entry = (Map<?, ?>) item;
            Object path = entry.get("path");
            if (!(path instanceof String)) throw new InvalidBundle("bad file entry");
            validatePath((String) path);
            if (!folded.add(((String) path).toLowerCase(Locale.ROOT))) throw new InvalidBundle("duplicate path");
            Object hash = entry.get("sha256");
            if (!(hash instanceof String) || !isLowerHex64((String) hash)) throw new InvalidBundle("bad sha256");
            Object size = entry.get("size");
            if (!(size instanceof Long) || (Long) size < 0 || (Long) size > MAX_FILE_BYTES) throw new InvalidBundle("bad size");
            total += (Long) size;
            if (path.equals("index.html")) hasIndex = true;
            files.add(new BundleFile((String) path, (String) hash, (int) (long) (Long) size));
        }
        if (total > MAX_TOTAL_BYTES) throw new InvalidBundle("bundle too large");
        if (!hasIndex) throw new InvalidBundle("bundle has no index.html");
        return new Manifest((String) version, (Long) sequence, (String) minNative, files);
    }

    private static boolean isInt(Object value, long expected) {
        return value instanceof Long && (Long) value == expected;
    }

    private static boolean isLowerHex64(String s) {
        if (s.length() != 64) return false;
        for (int k = 0; k < 64; k++) {
            char c = s.charAt(k);
            if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return false;
        }
        return true;
    }

    /** Standard alphabet, padding required, no whitespace. null = invalid. */
    static final class Base64Strict {
        private static final String ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

        static byte[] decode(String s) {
            if (s.length() % 4 != 0) return null;
            ByteArrayOutputStream out = new ByteArrayOutputStream(s.length() / 4 * 3);
            for (int k = 0; k < s.length(); k += 4) {
                int[] v = new int[4];
                int pad = 0;
                for (int j = 0; j < 4; j++) {
                    char c = s.charAt(k + j);
                    if (c == '=') {
                        if (k + 4 != s.length() || j < 2) return null;
                        v[j] = 0;
                        pad++;
                    } else {
                        if (pad > 0) return null;
                        int idx = ALPHABET.indexOf(c);
                        if (idx < 0) return null;
                        v[j] = idx;
                    }
                }
                int n = (v[0] << 18) | (v[1] << 12) | (v[2] << 6) | v[3];
                out.write((n >> 16) & 0xff);
                if (pad < 2) out.write((n >> 8) & 0xff);
                if (pad < 1) out.write(n & 0xff);
            }
            return out.toByteArray();
        }
    }

    // ------------------------------------------------------------------
    // State machine (same rules as the Swift twin)
    // ------------------------------------------------------------------

    /**
     * current = confirmed good; pending = downloaded, applied next cold
     * start; trial = being tried this launch (still set at the next launch
     * = never confirmed → rolled back).
     */
    public static final class State {
        public String nativeBuild = "";
        public BundleRef current;
        public BundleRef pending;
        public BundleRef trial;
        public List<Long> bad = new ArrayList<>();

        public State copy() {
            State s = new State();
            s.nativeBuild = nativeBuild;
            s.current = current;
            s.pending = pending;
            s.trial = trial;
            s.bad = new ArrayList<>(bad);
            return s;
        }

        public String toJson() {
            StringBuilder out = new StringBuilder("{\"nativeBuild\":").append(quote(nativeBuild));
            out.append(",\"current\":").append(ref(current));
            out.append(",\"pending\":").append(ref(pending));
            out.append(",\"trial\":").append(ref(trial));
            out.append(",\"bad\":[");
            for (int k = 0; k < bad.size(); k++) out.append(k == 0 ? "" : ",").append(bad.get(k));
            return out.append("]}").toString();
        }

        public static State fromJson(String json) {
            State s = new State();
            try {
                Object parsed = MiniJson.parse(json);
                if (!(parsed instanceof Map)) return s;
                Map<?, ?> m = (Map<?, ?>) parsed;
                if (m.get("nativeBuild") instanceof String) s.nativeBuild = (String) m.get("nativeBuild");
                s.current = refFrom(m.get("current"));
                s.pending = refFrom(m.get("pending"));
                s.trial = refFrom(m.get("trial"));
                if (m.get("bad") instanceof List) {
                    for (Object o : (List<?>) m.get("bad")) if (o instanceof Long) s.bad.add((Long) o);
                }
            } catch (IllegalArgumentException e) {
                return new State();
            }
            return s;
        }

        private static BundleRef refFrom(Object o) {
            if (!(o instanceof Map)) return null;
            Map<?, ?> m = (Map<?, ?>) o;
            if (!(m.get("version") instanceof String) || !(m.get("sequence") instanceof Long)) return null;
            return new BundleRef((String) m.get("version"), (Long) m.get("sequence"));
        }

        private static String ref(BundleRef r) {
            return r == null ? "null" : "{\"version\":" + quote(r.version) + ",\"sequence\":" + r.sequence + "}";
        }

        private static String quote(String s) {
            StringBuilder out = new StringBuilder("\"");
            for (int k = 0; k < s.length(); k++) {
                char c = s.charAt(k);
                if (c == '"' || c == '\\') out.append('\\').append(c);
                else if (c < 0x20) out.append(String.format(Locale.ROOT, "\\u%04x", (int) c));
                else out.append(c);
            }
            return out.append('"').toString();
        }
    }

    /** Launch decision: null bundle = the built-in one. */
    public static final class Launch {
        public final State state;
        public final BundleRef bundle;

        Launch(State state, BundleRef bundle) {
            this.state = state;
            this.bundle = bundle;
        }
    }

    public interface Exists {
        boolean exists(BundleRef ref);
    }

    public enum Decision { DOWNLOAD, UP_TO_DATE, INCOMPATIBLE, KNOWN_BAD }

    public static Launch launch(State input, String nativeBuild, Exists exists) {
        State state = input.copy();
        if (!state.nativeBuild.equals(nativeBuild)) {
            State fresh = new State();
            fresh.nativeBuild = nativeBuild;
            return new Launch(fresh, null);
        }
        if (state.trial != null) {
            markBad(state, state.trial.sequence);
            state.trial = null;
        }
        if (state.pending != null) {
            BundleRef pending = state.pending;
            state.pending = null;
            if (!state.bad.contains(pending.sequence) && exists.exists(pending)) {
                state.trial = pending;
                return new Launch(state, pending);
            }
        }
        if (state.current != null) {
            if (exists.exists(state.current)) return new Launch(state, state.current);
            state.current = null;
        }
        return new Launch(state, null);
    }

    /** Returns the new state when confirmed, null when the version doesn't match the trial. */
    public static State appReady(State input, String version) {
        State state = input.copy();
        if (state.trial == null) return state;
        if (!state.trial.version.equals(version)) return null;
        state.current = state.trial;
        state.trial = null;
        return state;
    }

    public static Launch trialTimedOut(State input, Exists exists) {
        State state = input.copy();
        if (state.trial != null) {
            markBad(state, state.trial.sequence);
            state.trial = null;
        }
        if (state.current != null && exists.exists(state.current)) return new Launch(state, state.current);
        state.current = null;
        return new Launch(state, null);
    }

    public static Decision shouldDownload(State state, long builtinSequence, Manifest manifest, String nativeVersion) {
        if (state.bad.contains(manifest.sequence)) return Decision.KNOWN_BAD;
        long newest = builtinSequence;
        if (state.current != null) newest = Math.max(newest, state.current.sequence);
        if (state.pending != null) newest = Math.max(newest, state.pending.sequence);
        if (state.trial != null) newest = Math.max(newest, state.trial.sequence);
        if (manifest.sequence <= newest) return Decision.UP_TO_DATE;
        if (!nativeVersionSatisfies(nativeVersion, manifest.minNativeVersion)) return Decision.INCOMPATIBLE;
        return Decision.DOWNLOAD;
    }

    public static State downloaded(State input, BundleRef ref) {
        State state = input.copy();
        state.pending = ref;
        return state;
    }

    private static void markBad(State state, long sequence) {
        state.bad.remove(Long.valueOf(sequence));
        state.bad.add(sequence);
        while (state.bad.size() > MAX_BAD_ENTRIES) state.bad.remove(0);
    }

    // ------------------------------------------------------------------
    // Storage: <root>/state.json, <root>/bundles/<version>/, <root>/tmp/
    // ------------------------------------------------------------------

    public interface Fetcher {
        /** GET `url`; must return exactly `size` bytes or throw. */
        byte[] fetch(String url, int size) throws IOException;
    }

    public static final class Store implements Exists {
        public final File root;

        public Store(File root) {
            this.root = root;
        }

        public File bundlesDir() {
            return new File(root, "bundles");
        }

        private File tmpDir() {
            return new File(root, "tmp");
        }

        public File bundleDir(BundleRef ref) {
            return new File(bundlesDir(), ref.version);
        }

        @Override
        public boolean exists(BundleRef ref) {
            return validateVersion(ref.version) && new File(bundleDir(ref), "index.html").isFile();
        }

        public State loadState() {
            File f = new File(root, "state.json");
            if (!f.isFile()) return new State();
            try {
                return State.fromJson(new String(readAll(f), UTF8));
            } catch (IOException e) {
                return new State();
            }
        }

        public void saveState(State state) throws IOException {
            if (!root.isDirectory() && !root.mkdirs()) throw new IOException("cannot create " + root);
            File tmp = new File(root, "state.json.tmp");
            writeAll(tmp, state.toJson().getBytes(UTF8));
            if (!tmp.renameTo(new File(root, "state.json"))) throw new IOException("cannot save state");
        }

        public void cleanup(State state) {
            Set<String> keep = new HashSet<>();
            if (state.current != null) keep.add(state.current.version);
            if (state.pending != null) keep.add(state.pending.version);
            if (state.trial != null) keep.add(state.trial.version);
            String[] names = bundlesDir().list();
            if (names != null) {
                for (String name : names) if (!keep.contains(name)) deleteRecursively(new File(bundlesDir(), name));
            }
            deleteRecursively(tmpDir());
        }

        /** Fetch, check size + SHA-256, stage, then move into place. Nothing installed on any failure. */
        public BundleRef install(Manifest manifest, String filesBaseUrl, Fetcher fetcher) throws IOException, InvalidBundle {
            File staging = new File(tmpDir(), manifest.version + "-" + UUID.randomUUID());
            if (!staging.mkdirs()) throw new IOException("cannot create staging dir");
            String stagingPath = staging.getCanonicalPath() + File.separator;
            try {
                for (BundleFile file : manifest.files) {
                    validatePath(file.path);  // again: never trust the caller
                    byte[] data = fetcher.fetch(filesBaseUrl + "/" + file.path, file.size);
                    if (data.length != file.size) throw new InvalidBundle("size mismatch for " + file.path);
                    if (!sha256Hex(data).equals(file.sha256)) throw new InvalidBundle("hash mismatch for " + file.path);
                    File target = new File(staging, file.path);
                    if (!target.getCanonicalPath().startsWith(stagingPath)) throw new InvalidBundle("path escapes bundle");
                    File parent = target.getParentFile();
                    if (parent != null && !parent.isDirectory() && !parent.mkdirs()) throw new IOException("mkdir failed");
                    writeAll(target, data);
                }
                File bundles = bundlesDir();
                if (!bundles.isDirectory() && !bundles.mkdirs()) throw new IOException("mkdir failed");
                BundleRef ref = manifest.ref();
                File destination = bundleDir(ref);
                deleteRecursively(destination);
                if (!staging.renameTo(destination)) throw new IOException("cannot move bundle into place");
                return ref;
            } catch (IOException | InvalidBundle e) {
                deleteRecursively(staging);
                throw e;
            }
        }
    }

    /** cubeats-bundle.json in the built-in web dir (written by the publish script); 0 if absent. */
    public static long builtinSequence(InputStream stampJson) {
        if (stampJson == null) return 0;
        try {
            Object parsed = MiniJson.parse(new String(readAll(stampJson), UTF8));
            if (parsed instanceof Map && ((Map<?, ?>) parsed).get("sequence") instanceof Long) {
                return (Long) ((Map<?, ?>) parsed).get("sequence");
            }
        } catch (IOException | IllegalArgumentException e) {
            return 0;
        }
        return 0;
    }

    // ------------------------------------------------------------------
    // IO helpers
    // ------------------------------------------------------------------

    static byte[] readAll(File f) throws IOException {
        InputStream in = new FileInputStream(f);
        try {
            return readAll(in);
        } finally {
            in.close();
        }
    }

    static byte[] readAll(InputStream in) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] buf = new byte[16384];
        int n;
        while ((n = in.read(buf)) != -1) out.write(buf, 0, n);
        return out.toByteArray();
    }

    /** Reads at most `max` bytes; throws if the stream has more. */
    public static byte[] readCapped(InputStream in, int max) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream(Math.min(max, 1 << 20));
        byte[] buf = new byte[16384];
        int total = 0;
        int n;
        while ((n = in.read(buf)) != -1) {
            total += n;
            if (total > max) throw new IOException("response too large");
            out.write(buf, 0, n);
        }
        return out.toByteArray();
    }

    static void writeAll(File f, byte[] data) throws IOException {
        OutputStream out = new FileOutputStream(f);
        try {
            out.write(data);
        } finally {
            out.close();
        }
    }

    static void deleteRecursively(File f) {
        if (!f.exists()) return;
        boolean symlink;
        try {
            File parent = f.getAbsoluteFile().getParentFile();
            symlink = parent != null && !f.getCanonicalFile().equals(new File(parent.getCanonicalFile(), f.getName()));
        } catch (IOException e) {
            symlink = true;  // unsure: never descend
        }
        File[] children = f.isDirectory() && !symlink ? f.listFiles() : null;
        if (children != null) for (File c : children) deleteRecursively(c);
        //noinspection ResultOfMethodCallIgnored
        f.delete();
    }
}
