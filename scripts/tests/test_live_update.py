"""Tests for scripts/live_update.py, plus a cross-check of the native cores.

    python -m unittest discover -s scripts/tests -v      (from the repo root)

The cross-check writes one set of vectors (signed envelopes — good and
malicious — path/version cases, a published bundle and tampered copies, and
state-machine scenarios) and runs:
  - the Swift core  (ios/App/App/LiveUpdateCore.swift, compiled for macOS)
  - the Java core   (android/.../liveupdate/*.java, compiled with javac)
against them. Each is skipped (not failed) when its compiler is missing,
unless LIVE_UPDATE_REQUIRE_NATIVE=1.
"""

import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import live_update as lu  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
STUDENT = REPO / "frontend" / "student-app"
SWIFT_CORE = STUDENT / "ios" / "App" / "App" / "LiveUpdateCore.swift"
SWIFT_HARNESS = STUDENT / "native-tests" / "ios" / "main.swift"
JAVA_SRC = STUDENT / "android" / "app" / "src" / "main" / "java" / "com" / "cubeats" / "student" / "liveupdate"
JAVA_HARNESS = STUDENT / "native-tests" / "android" / "LiveUpdateCoreTest.java"
REQUIRE_NATIVE = os.environ.get("LIVE_UPDATE_REQUIRE_NATIVE") == "1"

FAKE_BUILD = (
    f"{sys.executable} -c \"import os,pathlib; d=pathlib.Path('dist'); (d/'assets').mkdir(parents=True, exist_ok=True); "
    "(d/'index.html').write_text('<!doctype html><script src=/assets/index-abc.js></script>'); "
    "(d/'assets'/'index-abc.js').write_text('const v=' + repr(os.environ['VITE_LIVE_UPDATE_VERSION'])); "
    "(d/'assets'/'inter-latin-wght-normal-Dx4kXJAl.woff2').write_bytes(bytes(range(256))*40)\""
)


def manifest_for(**overrides):
    base = {
        "format": 1, "app_id": lu.APP_ID, "channel": lu.CHANNEL, "version": "2026.12.25-1",
        "sequence": 1766660000, "min_native_version": "1.0", "created_at": "2026-12-25T12:00:00Z",
        "files": [{"path": "index.html", "sha256": "0" * 64, "size": 10},
                  {"path": "assets/index-abc.js", "sha256": "a" * 64, "size": 20}],
    }
    base.update(overrides)
    return base


def raw_envelope(manifest_bytes: bytes, signature: bytes, **extra) -> bytes:
    env = {"format": 1, "key_id": "x", "manifest": base64.b64encode(manifest_bytes).decode(),
           "signature": base64.b64encode(signature).decode(), **extra}
    return json.dumps(env).encode()


def signed_raw(manifest_bytes: bytes, key: Ed25519PrivateKey) -> bytes:
    return raw_envelope(manifest_bytes, key.sign(lu.SIGNING_CONTEXT + manifest_bytes))


def envelope_cases(key, other_key):
    """name → (envelope bytes, expected ok?)."""
    good = lu.sign_manifest(manifest_for(), key)
    good_bytes = json.dumps(manifest_for(), sort_keys=True).encode()
    flipped = bytearray(good_bytes)
    flipped[10] ^= 0x01

    def files(*entries):
        return manifest_for(files=[{"path": "index.html", "sha256": "0" * 64, "size": 1}, *entries])

    def f(path, size=1, sha="1" * 64):
        return {"path": path, "sha256": sha, "size": size}

    cases = {
        "valid": (good, True),
        "valid-unicode-escaped-json": (signed_raw(json.dumps(manifest_for(created_at="caf\u00e9")).encode(), key), True),
        "wrong-key": (lu.sign_manifest(manifest_for(), other_key), False),
        "manifest-tampered": (raw_envelope(bytes(flipped), key.sign(lu.SIGNING_CONTEXT + good_bytes)), False),
        "signed-without-context": (raw_envelope(good_bytes, key.sign(good_bytes)), False),
        "signature-truncated": (raw_envelope(good_bytes, key.sign(lu.SIGNING_CONTEXT + good_bytes)[:63]), False),
        "signature-zero": (raw_envelope(good_bytes, bytes(64)), False),
        "envelope-not-json": (b"<html>oops</html>", False),
        "envelope-format-2": (json.dumps({**json.loads(good), "format": 2}).encode(), False),
        "envelope-format-true": (json.dumps({**json.loads(good), "format": True}).encode(), False),
        "bad-base64": (json.dumps({**json.loads(good), "manifest": "!!!"}).encode(), False),
        "manifest-not-json": (signed_raw(b"not json", key), False),
        "traversal-dotdot": (lu.sign_manifest(files(f("../evil.js")), key), False),
        "traversal-inner": (lu.sign_manifest(files(f("assets/../../evil.js")), key), False),
        "absolute-path": (lu.sign_manifest(files(f("/etc/passwd")), key), False),
        "backslash": (lu.sign_manifest(files(f("assets\\evil.js")), key), False),
        "empty-segment": (lu.sign_manifest(files(f("assets//x.js")), key), False),
        "hidden-segment": (lu.sign_manifest(files(f(".well-known/x")), key), False),
        "dot-segment": (lu.sign_manifest(files(f("./x.js")), key), False),
        "percent-escape": (lu.sign_manifest(files(f("%2e%2e/x.js")), key), False),
        "nul-byte": (lu.sign_manifest(files(f("x\u0000.js")), key), False),
        "non-ascii": (lu.sign_manifest(files(f("caf\u00e9.js")), key), False),
        "too-deep": (lu.sign_manifest(files(f("/".join(["d"] * 17))), key), False),
        "duplicate-case": (lu.sign_manifest(files(f("A.js"), f("a.js")), key), False),
        "no-index": (lu.sign_manifest(manifest_for(files=[f("app.js")]), key), False),
        "index-wrong-case": (lu.sign_manifest(manifest_for(files=[f("INDEX.HTML")]), key), False),
        "file-too-big": (lu.sign_manifest(files(f("big.bin", size=lu.MAX_FILE_BYTES + 1)), key), False),
        "total-too-big": (lu.sign_manifest(files(*[f(f"p{i}.bin", size=lu.MAX_FILE_BYTES) for i in range(5)]), key), False),
        "size-negative": (lu.sign_manifest(files(f("x.js", size=-1)), key), False),
        "size-float": (lu.sign_manifest(files(f("x.js", size=1.5)), key), False),
        "sha-upper": (lu.sign_manifest(files(f("x.js", sha="A" * 64)), key), False),
        "sha-short": (lu.sign_manifest(files(f("x.js", sha="a" * 63)), key), False),
        "other-app": (lu.sign_manifest(manifest_for(app_id="com.evil"), key), False),
        "other-channel": (lu.sign_manifest(manifest_for(channel="dashboard"), key), False),
        "sequence-float": (lu.sign_manifest(manifest_for(sequence=1.5), key), False),
        "sequence-bool": (lu.sign_manifest(manifest_for(sequence=True), key), False),
        "sequence-zero": (lu.sign_manifest(manifest_for(sequence=0), key), False),
        "sequence-huge": (lu.sign_manifest(manifest_for(sequence=2**53), key), False),
        "version-traversal": (lu.sign_manifest(manifest_for(version="../x"), key), False),
        "version-slash": (lu.sign_manifest(manifest_for(version="a/b"), key), False),
        "min-native-bad": (lu.sign_manifest(manifest_for(min_native_version="1.x"), key), False),
        "manifest-format-2": (lu.sign_manifest(manifest_for(format=2), key), False),
        "files-empty": (lu.sign_manifest(manifest_for(files=[]), key), False),
        "files-not-list": (lu.sign_manifest(manifest_for(files={"index.html": 1}), key), False),
    }
    return cases


PATH_CASES = [
    ("index.html", True), ("assets/index-Ab_9.js", True), ("assets/inter-latin@400+x~y.woff2", True),
    ("a/b/c/d.e.f", True), ("x..y", True),
    ("", False), ("..", False), (".", False), ("../a", False), ("a/..", False), ("a/./b", False),
    ("/a", False), ("a/", False), ("a\\b", False), ("C:x", False), ("a b", False), ("a?b", False),
    ("a#b", False), ("a%2fb", False), (".env", False), ("assets/.hidden", False), ("é", False),
    ("x" * 256, False), ("/".join(["a"] * 16), True), ("/".join(["a"] * 17), False),
]

NATIVE_CASES = [
    ("1.0", "1.0", True), ("1.0.1", "1.0", True), ("1.0", "1.0.1", False), ("2", "1.9.9", True),
    ("1.10", "1.9", True), ("1.9", "1.10", False), ("1.0.0.0", "1", True), ("1.0", "1.x", False),
    ("1.0", "", False), ("", "1.0", False), ("1..0", "1.0", False), ("1.0.0.0.0", "1.0", False),
]

STATE_SCENARIOS = [
    {"name": "happy path", "steps": [
        {"op": "launch", "native": "1.0(1)", "expect": None},
        {"op": "download", "version": "v1", "sequence": 10},
        {"op": "launch", "native": "1.0(1)", "expect": "v1", "trial": "v1"},
        {"op": "ready", "version": "v1", "expect": True},
        {"op": "check", "current": "v1", "pending": None, "trial": None, "bad": []},
        {"op": "launch", "native": "1.0(1)", "expect": "v1", "trial": None},
    ]},
    {"name": "crash before ready rolls back to built-in", "steps": [
        {"op": "launch", "native": "1.0(1)", "expect": None},
        {"op": "download", "version": "v1", "sequence": 10},
        {"op": "launch", "native": "1.0(1)", "expect": "v1", "trial": "v1"},
        {"op": "launch", "native": "1.0(1)", "expect": None, "trial": None},
        {"op": "check", "current": None, "pending": None, "trial": None, "bad": [10]},
        {"op": "should", "sequence": 10, "min": "1.0", "native": "1.0", "builtin": 0, "expect": "known_bad"},
    ]},
    {"name": "crash rolls back to previous good bundle", "steps": [
        {"op": "launch", "native": "1.0(1)", "expect": None},
        {"op": "download", "version": "v1", "sequence": 10},
        {"op": "launch", "native": "1.0(1)", "expect": "v1"},
        {"op": "ready", "version": "v1", "expect": True},
        {"op": "download", "version": "v2", "sequence": 20},
        {"op": "launch", "native": "1.0(1)", "expect": "v2", "trial": "v2"},
        {"op": "launch", "native": "1.0(1)", "expect": "v1", "trial": None},
        {"op": "check", "current": "v1", "pending": None, "trial": None, "bad": [20]},
    ]},
    {"name": "ready timeout rolls back at once", "steps": [
        {"op": "launch", "native": "1.0(1)", "expect": None},
        {"op": "download", "version": "v1", "sequence": 10},
        {"op": "launch", "native": "1.0(1)", "expect": "v1"},
        {"op": "ready", "version": "v1", "expect": True},
        {"op": "download", "version": "v2", "sequence": 20},
        {"op": "launch", "native": "1.0(1)", "expect": "v2"},
        {"op": "timeout", "expect": "v1"},
        {"op": "check", "current": "v1", "pending": None, "trial": None, "bad": [20]},
        {"op": "launch", "native": "1.0(1)", "expect": "v1", "trial": None},
    ]},
    {"name": "timeout with no good bundle goes to built-in", "steps": [
        {"op": "launch", "native": "1.0(1)", "expect": None},
        {"op": "download", "version": "v1", "sequence": 10},
        {"op": "launch", "native": "1.0(1)", "expect": "v1"},
        {"op": "timeout", "expect": None},
        {"op": "check", "current": None, "pending": None, "trial": None, "bad": [10]},
    ]},
    {"name": "old JS reporting another version can't confirm", "steps": [
        {"op": "launch", "native": "1.0(1)", "expect": None},
        {"op": "download", "version": "v1", "sequence": 10},
        {"op": "launch", "native": "1.0(1)", "expect": "v1"},
        {"op": "ready", "version": "builtin", "expect": False},
        {"op": "check", "current": None, "pending": None, "trial": "v1", "bad": []},
    ]},
    {"name": "new native binary resets everything", "steps": [
        {"op": "launch", "native": "1.0(1)", "expect": None},
        {"op": "download", "version": "v1", "sequence": 10},
        {"op": "launch", "native": "1.0(1)", "expect": "v1"},
        {"op": "ready", "version": "v1", "expect": True},
        {"op": "launch", "native": "1.1(2)", "expect": None, "trial": None},
        {"op": "check", "current": None, "pending": None, "trial": None, "bad": []},
    ]},
    {"name": "missing bundle directory falls back", "steps": [
        {"op": "launch", "native": "1.0(1)", "expect": None},
        {"op": "download", "version": "v1", "sequence": 10},
        {"op": "missing", "version": "v1"},
        {"op": "launch", "native": "1.0(1)", "expect": None, "trial": None},
        {"op": "check", "current": None, "pending": None, "trial": None, "bad": []},
    ]},
    {"name": "download decisions", "steps": [
        {"op": "launch", "native": "1.0(1)", "expect": None},
        {"op": "should", "sequence": 40, "min": "1.0", "native": "1.0", "builtin": 50, "expect": "up_to_date"},
        {"op": "should", "sequence": 50, "min": "1.0", "native": "1.0", "builtin": 50, "expect": "up_to_date"},
        {"op": "should", "sequence": 60, "min": "2.0", "native": "1.0", "builtin": 50, "expect": "incompatible"},
        {"op": "should", "sequence": 60, "min": "1.0", "native": "1.0", "builtin": 50, "expect": "download"},
        {"op": "download", "version": "v6", "sequence": 60},
        {"op": "should", "sequence": 60, "min": "1.0", "native": "1.0", "builtin": 50, "expect": "up_to_date"},
        {"op": "should", "sequence": 70, "min": "1.0", "native": "1.0", "builtin": 50, "expect": "download"},
    ]},
]


def write_vectors(root: Path):
    key = Ed25519PrivateKey.generate()
    other = Ed25519PrivateKey.generate()
    public = lu.public_raw_of(key)
    (root / "envelopes").mkdir(parents=True)
    expect = {}
    for name, (data, ok) in envelope_cases(key, other).items():
        (root / "envelopes" / f"{name}.json").write_bytes(data)
        expect[name] = ok
    good = manifest_for()
    vectors = {
        "public_key": base64.b64encode(public).decode(),
        "app_id": lu.APP_ID,
        "channel": lu.CHANNEL,
        "envelopes": expect,
        "valid_manifest": {"version": good["version"], "sequence": good["sequence"], "files": len(good["files"])},
        "paths": PATH_CASES,
        "native": NATIVE_CASES,
        "scenarios": STATE_SCENARIOS,
    }

    # A real published bundle + tampered copies, for install().
    app = root / "app"
    app.mkdir()
    out = root / "published"
    manifest = lu.publish(out=str(out), private=key, app_dir=app, version="2026.12.25-1",
                          build_cmd=FAKE_BUILD, now=1766660000)
    files = out / manifest["version"] / "files"
    for variant, mutate in {
        "tampered": lambda p: p.write_bytes(b"X" + p.read_bytes()[1:]),  # same size, other hash
        "oversize": lambda p: p.write_bytes(p.read_bytes() + b"!"),
        "missing": lambda p: p.unlink(),
    }.items():
        copy = root / variant
        shutil.copytree(files, copy)
        mutate(copy / "assets" / "index-abc.js")
    vectors["bundle"] = {"latest": str(out / "latest.json"), "files": str(files),
                         "version": manifest["version"], "count": len(manifest["files"]),
                         "variants": ["tampered", "oversize", "missing"]}
    (root / "vectors.json").write_text(json.dumps(vectors))
    return vectors


class RulesTests(unittest.TestCase):
    def setUp(self):
        self.key = Ed25519PrivateKey.generate()
        self.other = Ed25519PrivateKey.generate()

    def test_envelope_cases(self):
        public = lu.public_raw_of(self.key)
        for name, (data, ok) in envelope_cases(self.key, self.other).items():
            with self.subTest(name):
                if ok:
                    self.assertEqual(lu.verify_envelope(data, public)["version"], "2026.12.25-1")
                else:
                    with self.assertRaises(lu.BundleError):
                        lu.verify_envelope(data, public)

    def test_paths(self):
        for path, ok in PATH_CASES:
            with self.subTest(path):
                if ok:
                    lu.validate_path(path)
                else:
                    with self.assertRaises(lu.BundleError):
                        lu.validate_path(path)

    def test_native_versions(self):
        for installed, minimum, ok in NATIVE_CASES:
            with self.subTest((installed, minimum)):
                try:
                    result = lu.native_version_satisfies(installed, minimum)
                except lu.BundleError:
                    result = False
                self.assertEqual(result, ok)

    def test_envelope_size_cap(self):
        with self.assertRaises(lu.BundleError):
            lu.verify_envelope(b" " * (lu.MAX_ENVELOPE_BYTES + 1), lu.public_raw_of(self.key))


class PublishTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.key = Ed25519PrivateKey.generate()
        self.public = lu.public_raw_of(self.key)
        self.app = self.tmp / "app"
        self.app.mkdir()
        self.out = self.tmp / "bundles" / "student"

    def publish(self, version, now=1766660000, **kwargs):
        return lu.publish(out=str(self.out), private=self.key, app_dir=self.app, version=version,
                          build_cmd=kwargs.pop("build_cmd", FAKE_BUILD), now=now, **kwargs)

    def test_publish_and_verify(self):
        manifest = self.publish("v1")
        self.assertEqual(lu.verify_published(str(self.out), self.public)["version"], "v1")
        paths = {f["path"] for f in manifest["files"]}
        self.assertEqual(paths, {"index.html", "assets/index-abc.js", "assets/inter-latin-wght-normal-Dx4kXJAl.woff2",
                                 lu.STAMP_FILE})
        stamp = json.loads((self.out / "v1" / "files" / lu.STAMP_FILE).read_text())
        self.assertEqual(stamp, {"version": "v1", "sequence": manifest["sequence"]})
        self.assertIn(b"'v1'", (self.out / "v1" / "files" / "assets" / "index-abc.js").read_bytes())
        self.assertEqual(json.loads((self.out / "latest.json").read_bytes()), json.loads((self.out / "v1" / "manifest.json").read_bytes()))
        self.assertEqual(oct((self.out / "latest.json").stat().st_mode & 0o777), "0o644")
        self.assertFalse(any(p.name.startswith(".") for p in self.out.iterdir()))

    def test_sequence_is_monotonic_even_if_clock_goes_back(self):
        first = self.publish("v1", now=2_000_000_000)
        second = self.publish("v2", now=1_000_000_000)
        self.assertGreater(second["sequence"], first["sequence"])

    def test_rejects_existing_version_and_bad_input(self):
        self.publish("v1")
        with self.assertRaises(lu.BundleError):
            self.publish("v1")
        with self.assertRaises(lu.BundleError):
            self.publish("../x")
        with self.assertRaises(lu.BundleError):
            self.publish("v9", min_native_version="one")

    def test_no_build_requires_matching_version(self):
        self.publish("v1")
        with self.assertRaises(lu.BundleError):
            self.publish("v2", build_cmd=None)

    def test_refuses_dev_api_build(self):
        dev_build = FAKE_BUILD.replace("'const v='", "'const api=\\'http://localhost:8000\\';const v='")
        with self.assertRaises(lu.BundleError):
            self.publish("v1", build_cmd=dev_build)
        self.assertFalse((self.out / "v1").exists())
        self.publish("v2", build_cmd=dev_build, allow_dev_api=True)

    def test_tampered_file_fails_verification(self):
        self.publish("v1")
        target = self.out / "v1" / "files" / "assets" / "index-abc.js"
        target.write_bytes(target.read_bytes().replace(b"v1", b"v9"))
        with self.assertRaises(lu.BundleError):
            lu.verify_published(str(self.out), self.public)

    def test_symlink_in_dist_refused(self):
        dist = self.app / "dist"
        (dist / "assets").mkdir(parents=True)
        (dist / "index.html").write_text("x")
        (dist / "assets" / "a.js").write_text("const v='v1'")
        (dist / "link").symlink_to("/etc/passwd")
        with self.assertRaises(lu.BundleError):
            self.publish("v1", build_cmd=None)

    def test_prune_keeps_latest(self):
        for i in range(4):
            self.publish(f"v{i}", now=1766660000 + i)
        lu.prune(self.out, keep=2, current="v3")
        self.assertEqual(sorted(p.name for p in self.out.iterdir() if p.is_dir()), ["v2", "v3"])

    def test_env_key_and_keygen(self):
        seed = base64.b64encode(os.urandom(32)).decode()
        os.environ[lu.KEY_ENV] = seed
        self.addCleanup(os.environ.pop, lu.KEY_ENV, None)
        self.assertIsNotNone(lu.load_private_key(None))
        os.environ[lu.KEY_ENV] = "short"
        with self.assertRaises(lu.BundleError):
            lu.load_private_key(None)
        key_path = self.tmp / "k" / "live-update.key"
        public = lu.keygen(str(key_path))
        self.assertEqual(len(public), 32)
        self.assertEqual(oct(key_path.stat().st_mode & 0o777), "0o600")
        self.assertEqual(lu.public_raw_of(lu.load_private_key(str(key_path))), public)
        with self.assertRaises(lu.BundleError):
            lu.keygen(str(key_path))  # never overwrite

    def test_keygen_refuses_repo(self):
        with self.assertRaises(lu.BundleError):
            lu.keygen(str(REPO / "frontend" / "oops.key"))
        self.assertFalse((REPO / "frontend" / "oops.key").exists())


class NativeCrossCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.vectors = write_vectors(cls.tmp / "vectors")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def need(self, tool):
        if shutil.which(tool) is None:
            if REQUIRE_NATIVE:
                self.fail(f"{tool} not found")
            self.skipTest(f"{tool} not found")

    def run_checked(self, cmd, **kwargs):
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=600, **kwargs)
        if result.returncode != 0:
            self.fail(f"{cmd[0]} failed:\n{result.stdout}\n{result.stderr}")
        return result.stdout

    def test_swift_core(self):
        # LiveUpdateCore.swift uses CryptoKit, which exists only on Apple
        # platforms; Linux CI runners have swiftc but no CryptoKit.
        if sys.platform != "darwin":
            self.skipTest("Swift core needs CryptoKit (macOS only)")
        self.need("swiftc")
        binary = self.tmp / "swift-harness"
        self.run_checked(["swiftc", "-swift-version", "5", "-O", str(SWIFT_CORE), str(SWIFT_HARNESS), "-o", str(binary)])
        out = self.run_checked([str(binary), str(self.tmp / "vectors"), str(self.tmp / "swift-store")])
        self.assertIn("ALL PASSED", out)

    def test_java_core(self):
        self.need("javac")
        classes = self.tmp / "java-classes"
        sources = sorted(str(p) for p in JAVA_SRC.glob("*.java")
                         if p.name in {"Ed25519.java", "MiniJson.java", "LiveUpdateCore.java"})
        self.run_checked(["javac", "--release", "8", "-Xlint:-options", "-d", str(classes), *sources, str(JAVA_HARNESS)])
        out = self.run_checked(["java", "-cp", str(classes), "com.cubeats.student.liveupdate.LiveUpdateCoreTest",
                                str(self.tmp / "vectors"), str(self.tmp / "java-store")])
        self.assertIn("ALL PASSED", out)


if __name__ == "__main__":
    unittest.main()
