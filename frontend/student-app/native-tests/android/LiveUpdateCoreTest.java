package com.cubeats.student.liveupdate;

import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.security.Signature;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * Off-device test of the Android live-update core (pure Java; no Android
 * SDK needed). Built and run by scripts/tests/test_live_update.py:
 *   javac --release 8 -d out Ed25519.java MiniJson.java LiveUpdateCore.java LiveUpdateCoreTest.java
 *   java -cp out com.cubeats.student.liveupdate.LiveUpdateCoreTest <vectors dir> <scratch dir>
 */
public final class LiveUpdateCoreTest {
    private static final List<String> failures = new ArrayList<>();
    private static int checks;

    private static void check(boolean ok, String message) {
        checks++;
        if (!ok) failures.add(message);
    }

    private static byte[] hex(String s) {
        byte[] out = new byte[s.length() / 2];
        for (int i = 0; i < out.length; i++) out[i] = (byte) Integer.parseInt(s.substring(2 * i, 2 * i + 2), 16);
        return out;
    }

    private static boolean eq(Object a, Object b) {
        return a == null ? b == null || b == MiniJson.NULL : a.equals(b);
    }

    public static void main(String[] args) throws Exception {
        File vectorsDir = new File(args[0]);
        File scratch = new File(args[1]);
        LiveUpdateCore.deleteRecursively(scratch);
        Map<?, ?> v = (Map<?, ?>) MiniJson.parse(new String(LiveUpdateCore.readAll(new File(vectorsDir, "vectors.json")), "UTF-8"));
        byte[] publicKey = LiveUpdateCore.Base64Strict.decode((String) v.get("public_key"));
        String appId = (String) v.get("app_id");
        String channel = (String) v.get("channel");

        // 0. Ed25519 against RFC 8032 §7.1 test vectors 1-3, then against the JDK's own Ed25519.
        String[][] rfc = {
            {"d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a", "",
             "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"},
            {"3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c", "72",
             "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00"},
            {"fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025", "af82",
             "6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a"},
        };
        for (String[] t : rfc) {
            byte[] pk = hex(t[0]);
            byte[] msg = hex(t[1]);
            byte[] sig = hex(t[2]);
            check(Ed25519.verify(pk, msg, sig), "RFC vector " + t[0].substring(0, 8));
            byte[] bad = sig.clone();
            bad[5] ^= 1;
            check(!Ed25519.verify(pk, msg, bad), "RFC vector tampered " + t[0].substring(0, 8));
            byte[] badMsg = new byte[msg.length + 1];
            check(!Ed25519.verify(pk, badMsg, sig), "RFC vector other message " + t[0].substring(0, 8));
        }
        KeyPairGenerator gen = KeyPairGenerator.getInstance("Ed25519");
        for (int i = 0; i < 20; i++) {
            KeyPair kp = gen.generateKeyPair();
            byte[] encoded = kp.getPublic().getEncoded();  // X.509: 12-byte prefix + 32-byte key
            byte[] raw = new byte[32];
            System.arraycopy(encoded, encoded.length - 32, raw, 0, 32);
            byte[] msg = ("message " + i).getBytes("UTF-8");
            Signature s = Signature.getInstance("Ed25519");
            s.initSign(kp.getPrivate());
            s.update(msg);
            byte[] sig = s.sign();
            check(Ed25519.verify(raw, msg, sig), "JDK signature " + i);
            msg[0] ^= 1;
            check(!Ed25519.verify(raw, msg, sig), "JDK signature, other message " + i);
        }

        // 1. Envelopes.
        for (Map.Entry<?, ?> e : ((Map<?, ?>) v.get("envelopes")).entrySet()) {
            String name = (String) e.getKey();
            boolean ok = (Boolean) e.getValue();
            byte[] data = LiveUpdateCore.readAll(new File(vectorsDir, "envelopes/" + name + ".json"));
            try {
                LiveUpdateCore.Manifest m = LiveUpdateCore.verifyEnvelope(data, publicKey, appId, channel);
                check(ok, "envelope " + name + ": accepted, expected reject");
                if (name.equals("valid")) {
                    Map<?, ?> expected = (Map<?, ?>) v.get("valid_manifest");
                    check(m.version.equals(expected.get("version")), "valid: version");
                    check(m.sequence == (Long) expected.get("sequence"), "valid: sequence");
                    check(m.files.size() == (Long) expected.get("files"), "valid: files");
                }
            } catch (LiveUpdateCore.InvalidBundle ex) {
                check(!ok, "envelope " + name + ": rejected (" + ex.getMessage() + "), expected accept");
            }
        }

        // 2. Paths, native versions, URLs, base64.
        for (Object o : (List<?>) v.get("paths")) {
            List<?> pair = (List<?>) o;
            boolean accepted;
            try {
                LiveUpdateCore.validatePath((String) pair.get(0));
                accepted = true;
            } catch (LiveUpdateCore.InvalidBundle ex) {
                accepted = false;
            }
            check(accepted == (Boolean) pair.get(1), "path '" + pair.get(0) + "': accepted=" + accepted);
        }
        for (Object o : (List<?>) v.get("native")) {
            List<?> row = (List<?>) o;
            boolean r = LiveUpdateCore.nativeVersionSatisfies((String) row.get(0), (String) row.get(1));
            check(r == (Boolean) row.get(2), "native " + row.get(0) + " >= " + row.get(1) + ": " + r);
        }
        check(LiveUpdateCore.isAllowedUpdateUrl("https://api.cubeats.de/bundles/student", false), "https ok");
        check(!LiveUpdateCore.isAllowedUpdateUrl("http://api.cubeats.de/bundles/student", true), "http remote refused");
        check(!LiveUpdateCore.isAllowedUpdateUrl("http://127.0.0.1:8765/b", false), "http loopback refused in release");
        check(LiveUpdateCore.isAllowedUpdateUrl("http://127.0.0.1:8765/b", true), "http loopback ok in debug");
        check(!LiveUpdateCore.isAllowedUpdateUrl("https://user:pw@api.cubeats.de/b", false), "userinfo refused");
        check(!LiveUpdateCore.isAllowedUpdateUrl("file:///etc/passwd", true), "file refused");
        check(LiveUpdateCore.Base64Strict.decode("abc") == null, "base64 length");
        check(LiveUpdateCore.Base64Strict.decode("ab=c") == null, "base64 inner padding");
        check(new String(LiveUpdateCore.Base64Strict.decode("aGk="), "UTF-8").equals("hi"), "base64 decode");

        // 3. Install a real published bundle; refuse tampered copies.
        Map<?, ?> bundle = (Map<?, ?>) v.get("bundle");
        LiveUpdateCore.Manifest manifest = LiveUpdateCore.verifyEnvelope(
            LiveUpdateCore.readAll(new File((String) bundle.get("latest"))), publicKey, appId, channel);
        LiveUpdateCore.Fetcher local = (url, size) -> {
            File f = new File(url);
            if (!f.isFile()) throw new IOException("missing " + url);
            FileInputStream in = new FileInputStream(f);
            try {
                return LiveUpdateCore.readCapped(in, size);
            } finally {
                in.close();
            }
        };
        LiveUpdateCore.Store store = new LiveUpdateCore.Store(new File(scratch, "store"));
        for (Object variant : (List<?>) bundle.get("variants")) {
            try {
                store.install(manifest, new File(vectorsDir, (String) variant).getPath(), local);
                check(false, "install " + variant + ": accepted");
            } catch (IOException | LiveUpdateCore.InvalidBundle ex) {
                check(!store.bundleDir(manifest.ref()).exists(), "install " + variant + ": partial bundle left");
            }
        }
        LiveUpdateCore.BundleRef ref = store.install(manifest, (String) bundle.get("files"), local);
        check(store.exists(ref), "installed bundle exists");
        check(countFiles(store.bundleDir(ref)) == (Long) bundle.get("count"), "installed file count");
        FileInputStream stamp = new FileInputStream(new File(store.bundleDir(ref), "cubeats-bundle.json"));
        check(LiveUpdateCore.builtinSequence(stamp) == manifest.sequence, "stamp sequence");
        stamp.close();
        LiveUpdateCore.State keep = new LiveUpdateCore.State();
        keep.nativeBuild = "x";
        keep.current = ref;
        keep.bad.add(7L);
        store.saveState(keep);
        LiveUpdateCore.State loaded = store.loadState();
        check(loaded.toJson().equals(keep.toJson()), "state round-trips: " + loaded.toJson());
        store.cleanup(keep);
        check(store.exists(ref), "cleanup keeps current");
        store.cleanup(new LiveUpdateCore.State());
        check(!store.exists(ref), "cleanup removes unreferenced");

        // 4. State-machine scenarios (shared with the Swift harness).
        for (Object so : (List<?>) v.get("scenarios")) {
            Map<?, ?> scenario = (Map<?, ?>) so;
            String name = (String) scenario.get("name");
            LiveUpdateCore.State state = new LiveUpdateCore.State();
            final Set<String> missing = new HashSet<>();
            LiveUpdateCore.Exists exists = r -> !missing.contains(r.version);
            for (Object st : (List<?>) scenario.get("steps")) {
                Map<?, ?> step = (Map<?, ?>) st;
                String op = (String) step.get("op");
                Object expect = step.get("expect") == MiniJson.NULL ? null : step.get("expect");
                if (op.equals("launch")) {
                    LiveUpdateCore.Launch l = LiveUpdateCore.launch(state, (String) step.get("native"), exists);
                    state = l.state;
                    String got = l.bundle == null ? null : l.bundle.version;
                    check(eq(got, expect), name + ": launch -> " + got + ", expected " + expect);
                    if (step.containsKey("trial")) {
                        check(eq(state.trial == null ? null : state.trial.version, step.get("trial")), name + ": trial");
                    }
                } else if (op.equals("download")) {
                    state = LiveUpdateCore.downloaded(state, new LiveUpdateCore.BundleRef((String) step.get("version"), (Long) step.get("sequence")));
                } else if (op.equals("ready")) {
                    LiveUpdateCore.State next = LiveUpdateCore.appReady(state, (String) step.get("version"));
                    check((next != null) == (Boolean) expect, name + ": ready -> " + (next != null));
                    if (next != null) state = next;
                } else if (op.equals("timeout")) {
                    LiveUpdateCore.Launch l = LiveUpdateCore.trialTimedOut(state, exists);
                    state = l.state;
                    String got = l.bundle == null ? null : l.bundle.version;
                    check(eq(got, expect), name + ": timeout -> " + got);
                } else if (op.equals("missing")) {
                    missing.add((String) step.get("version"));
                } else if (op.equals("check")) {
                    check(eq(state.current == null ? null : state.current.version, step.get("current")), name + ": current");
                    check(eq(state.pending == null ? null : state.pending.version, step.get("pending")), name + ": pending");
                    check(eq(state.trial == null ? null : state.trial.version, step.get("trial")), name + ": trial");
                    check(state.bad.equals(step.get("bad")), name + ": bad " + state.bad);
                } else if (op.equals("should")) {
                    LiveUpdateCore.Manifest m = new LiveUpdateCore.Manifest("x", (Long) step.get("sequence"),
                        (String) step.get("min"), new ArrayList<LiveUpdateCore.BundleFile>());
                    LiveUpdateCore.Decision d = LiveUpdateCore.shouldDownload(state, (Long) step.get("builtin"), m, (String) step.get("native"));
                    check(d.name().toLowerCase().equals(expect), name + ": should -> " + d + ", expected " + expect);
                } else {
                    check(false, "unknown op " + op);
                }
            }
        }

        if (failures.isEmpty()) {
            System.out.println("ALL PASSED (" + checks + " checks)");
        } else {
            System.out.println("FAILED " + failures.size() + "/" + checks + ":");
            for (String f : failures) System.out.println("  - " + f);
            System.exit(1);
        }
    }

    private static int countFiles(File dir) {
        int n = 0;
        File[] children = dir.listFiles();
        if (children == null) return 0;
        for (File c : children) n += c.isDirectory() ? countFiles(c) : 1;
        return n;
    }
}
