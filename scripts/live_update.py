#!/usr/bin/env python3
"""Signed over-the-air web bundles for the native student app.

    python scripts/live_update.py keygen  --out ~/.cubeats/live-update.key
    python scripts/live_update.py publish --key-file ~/.cubeats/live-update.key \
        --out deploy/bundles/student [--version 2026.12.25-1] [--min-native-version 1.0]
    python scripts/live_update.py verify  --bundles deploy/bundles/student --public-key <base64>
    python scripts/live_update.py public-key --key-file ~/.cubeats/live-update.key

Layout written by `publish` (served read-only by Caddy at
https://<API_HOST>/bundles/student/):

    <out>/latest.json                       signed envelope of the newest bundle
    <out>/<version>/manifest.json           same envelope, per version
    <out>/<version>/files/<path>            the bundle's files (the Vite dist/)

Envelope (JSON):
    {"format": 1, "key_id": "<hex>", "manifest": "<base64>", "signature": "<base64>"}
`signature` = Ed25519 over SIGNING_CONTEXT + the raw manifest bytes (the
base64 is decoded back to the exact bytes that were signed, so nobody has to
agree on a canonical JSON form). The manifest:
    {"format": 1, "app_id": "com.cubeats.student", "channel": "student",
     "version": "...", "sequence": <int>, "min_native_version": "1.0",
     "created_at": "...Z", "files": [{"path": "index.html", "sha256": "<hex>", "size": <int>}, ...]}

The native apps (ios/App/App/LiveUpdateCore.swift,
android/.../liveupdate/LiveUpdateCore.java) implement exactly the checks in
`verify_envelope` / `validate_manifest` below, and scripts/tests/ cross-checks
all three against the same vectors.

Only Python's `cryptography` package is needed (already in the backend's
locked requirements). The private key never goes into the repo or onto the
server: keygen refuses to write inside the repository.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_APP_DIR = REPO_ROOT / "frontend" / "student-app"

FORMAT = 1
SIGNING_CONTEXT = b"cubeats-live-update-v1\n"
APP_ID = "com.cubeats.student"
CHANNEL = "student"
KEY_ENV = "LIVE_UPDATE_SIGNING_KEY"  # base64 of the raw 32-byte Ed25519 seed
STAMP_FILE = "cubeats-bundle.json"

# Limits — mirrored in the native code. Generous for a ~2 MB Vite build.
MAX_ENVELOPE_BYTES = 1024 * 1024
MAX_FILES = 2000
MAX_FILE_BYTES = 25 * 1024 * 1024
MAX_TOTAL_BYTES = 100 * 1024 * 1024
MAX_PATH_LENGTH = 512
MAX_PATH_SEGMENTS = 16

VERSION_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z._-]{0,63}$")
SEGMENT_RE = re.compile(r"^[0-9A-Za-z_@+~-][0-9A-Za-z._@+~-]{0,254}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
NATIVE_VERSION_RE = re.compile(r"^[0-9]{1,9}(\.[0-9]{1,9}){0,3}$")


class BundleError(Exception):
    pass


# --------------------------------------------------------------------------
# Rules (the reference the native code mirrors)
# --------------------------------------------------------------------------


def validate_path(path: object) -> str:
    """A bundle-relative file path: '/'-separated, no '.'/'..', no absolute
    path, no backslash, conservative charset per segment. Segments may not
    start with '.', which also excludes '.' and '..'."""
    if not isinstance(path, str) or not path or len(path) > MAX_PATH_LENGTH:
        raise BundleError(f"bad path {path!r}")
    segments = path.split("/")
    if len(segments) > MAX_PATH_SEGMENTS:
        raise BundleError(f"path too deep: {path!r}")
    for segment in segments:
        if not SEGMENT_RE.match(segment):
            raise BundleError(f"bad path {path!r}")
    return path


def parse_native_version(value: object) -> tuple[int, ...]:
    if not isinstance(value, str) or not NATIVE_VERSION_RE.match(value):
        raise BundleError(f"bad native version {value!r}")
    parts = [int(p) for p in value.split(".")]
    return tuple(parts + [0] * (4 - len(parts)))


def native_version_satisfies(installed: str, minimum: str) -> bool:
    return parse_native_version(installed) >= parse_native_version(minimum)


def _is_int(value: object, expected: int) -> bool:
    # bool is an int subclass in Python: `True == 1`. JSON true is not 1.
    return type(value) is int and value == expected


def validate_manifest(manifest: object, *, app_id: str = APP_ID, channel: str = CHANNEL) -> dict:
    if not isinstance(manifest, dict):
        raise BundleError("manifest is not an object")
    if not _is_int(manifest.get("format"), FORMAT):
        raise BundleError("unsupported manifest format")
    if manifest.get("app_id") != app_id or manifest.get("channel") != channel:
        raise BundleError("manifest is for another app/channel")
    version = manifest.get("version")
    if not isinstance(version, str) or not VERSION_RE.match(version):
        raise BundleError("bad version")
    sequence = manifest.get("sequence")
    if type(sequence) is not int or not 0 < sequence < 2**53:
        raise BundleError("bad sequence")
    parse_native_version(manifest.get("min_native_version"))
    files = manifest.get("files")
    if not isinstance(files, list) or not files or len(files) > MAX_FILES:
        raise BundleError("bad file list")
    seen = set()
    exact = set()
    total = 0
    for entry in files:
        if not isinstance(entry, dict):
            raise BundleError("bad file entry")
        path = validate_path(entry.get("path"))
        folded = path.lower()  # iOS/macOS file systems are case-insensitive
        if folded in seen:
            raise BundleError(f"duplicate path {path!r}")
        seen.add(folded)
        exact.add(path)
        if not isinstance(entry.get("sha256"), str) or not SHA256_RE.match(entry["sha256"]):
            raise BundleError(f"bad sha256 for {path!r}")
        size = entry.get("size")
        if type(size) is not int or not 0 <= size <= MAX_FILE_BYTES:
            raise BundleError(f"bad size for {path!r}")
        total += size
    if total > MAX_TOTAL_BYTES:
        raise BundleError("bundle too large")
    if "index.html" not in exact:
        raise BundleError("bundle has no index.html")
    return manifest


def key_id(public_raw: bytes) -> str:
    return hashlib.sha256(public_raw).hexdigest()[:16]


def verify_envelope(envelope_bytes: bytes, public_raw: bytes, **kwargs) -> dict:
    """Signature first, then parse: nothing in the manifest is looked at
    before it's known to come from the key holder."""
    if len(envelope_bytes) > MAX_ENVELOPE_BYTES:
        raise BundleError("envelope too large")
    try:
        envelope = json.loads(envelope_bytes)
    except (ValueError, UnicodeDecodeError) as exc:
        raise BundleError("envelope is not JSON") from exc
    if not isinstance(envelope, dict) or not _is_int(envelope.get("format"), FORMAT):
        raise BundleError("unsupported envelope format")
    try:
        manifest_bytes = base64.b64decode(envelope.get("manifest", ""), validate=True)
        signature = base64.b64decode(envelope.get("signature", ""), validate=True)
    except (ValueError, TypeError) as exc:
        raise BundleError("bad base64") from exc
    if len(signature) != 64:
        raise BundleError("bad signature length")
    try:
        Ed25519PublicKey.from_public_bytes(public_raw).verify(signature, SIGNING_CONTEXT + manifest_bytes)
    except InvalidSignature as exc:
        raise BundleError("signature does not verify") from exc
    try:
        manifest = json.loads(manifest_bytes)
    except (ValueError, UnicodeDecodeError) as exc:
        raise BundleError("manifest is not JSON") from exc
    return validate_manifest(manifest, **kwargs)


# --------------------------------------------------------------------------
# Keys
# --------------------------------------------------------------------------


def public_raw_of(private: Ed25519PrivateKey) -> bytes:
    return private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def load_private_key(key_file: str | None) -> Ed25519PrivateKey:
    if key_file:
        data = Path(key_file).expanduser().read_bytes()
        key = serialization.load_pem_private_key(data, password=None)
        if not isinstance(key, Ed25519PrivateKey):
            raise BundleError("key file is not an Ed25519 private key")
        return key
    raw = os.environ.get(KEY_ENV, "").strip()
    if not raw:
        raise BundleError(f"no signing key: pass --key-file or set {KEY_ENV}")
    try:
        seed = base64.b64decode(raw, validate=True)
    except ValueError as exc:
        raise BundleError(f"{KEY_ENV} is not base64") from exc
    if len(seed) != 32:
        raise BundleError(f"{KEY_ENV} must be the base64 of a 32-byte seed")
    return Ed25519PrivateKey.from_private_bytes(seed)


def _inside_repo(path: Path) -> bool:
    try:
        path.resolve().relative_to(REPO_ROOT)
        return True
    except ValueError:
        return False


def keygen(out: str, *, allow_in_repo: bool = False) -> bytes:
    path = Path(out).expanduser()
    if _inside_repo(path) and not allow_in_repo:
        raise BundleError("refusing to write the private key inside the repository; pick a path outside it")
    if path.exists():
        raise BundleError(f"{path} exists; not overwriting a signing key")
    path.parent.mkdir(parents=True, exist_ok=True)
    private = Ed25519PrivateKey.generate()
    pem = private.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(pem)
    return public_raw_of(private)


# --------------------------------------------------------------------------
# Publish
# --------------------------------------------------------------------------


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def collect_files(dist: Path) -> list[dict]:
    files = []
    total = 0
    for path in sorted(dist.rglob("*")):
        if path.is_symlink():
            raise BundleError(f"symlink in build output: {path}")
        if not path.is_file():
            continue
        rel = path.relative_to(dist).as_posix()
        validate_path(rel)
        size = path.stat().st_size
        if size > MAX_FILE_BYTES:
            raise BundleError(f"{rel} is larger than {MAX_FILE_BYTES} bytes")
        total += size
        files.append({"path": rel, "sha256": sha256_file(path), "size": size})
    if len(files) > MAX_FILES or total > MAX_TOTAL_BYTES:
        raise BundleError("build output exceeds the bundle limits")
    if not any(f["path"] == "index.html" for f in files):
        raise BundleError("build output has no index.html")
    return files


def sign_manifest(manifest: dict, private: Ed25519PrivateKey) -> bytes:
    manifest_bytes = json.dumps(manifest, separators=(",", ":"), sort_keys=True).encode()
    signature = private.sign(SIGNING_CONTEXT + manifest_bytes)
    envelope = {
        "format": FORMAT,
        "key_id": key_id(public_raw_of(private)),
        "manifest": base64.b64encode(manifest_bytes).decode(),
        "signature": base64.b64encode(signature).decode(),
    }
    return (json.dumps(envelope, indent=1) + "\n").encode()


def _previous_sequence(out: Path) -> int:
    latest = out / "latest.json"
    if not latest.exists():
        return 0
    try:
        envelope = json.loads(latest.read_bytes())
        return int(json.loads(base64.b64decode(envelope["manifest"]))["sequence"])
    except (ValueError, KeyError, TypeError):
        return 0


def _atomic_write(path: Path, data: bytes):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def build_app(app_dir: Path, version: str, build_cmd: str):
    env = dict(os.environ, VITE_LIVE_UPDATE_VERSION=version)
    print(f"building {app_dir} ({build_cmd}) with VITE_LIVE_UPDATE_VERSION={version}", file=sys.stderr)
    subprocess.run(build_cmd, shell=True, cwd=app_dir, env=env, check=True)


def _dist_mentions(dist: Path, needle: str) -> bool:
    data = needle.encode()
    return any(p.read_bytes().find(data) != -1 for p in (dist / "assets").glob("*.js"))


def publish(
    *,
    out: str,
    private: Ed25519PrivateKey,
    app_dir: Path = DEFAULT_APP_DIR,
    version: str | None = None,
    min_native_version: str = "1.0",
    build_cmd: str | None = "npm run build",
    keep: int = 5,
    now: float | None = None,
    allow_dev_api: bool = False,
) -> dict:
    out_dir = Path(out).expanduser()
    out_dir.mkdir(parents=True, exist_ok=True)
    now = time.time() if now is None else now
    version = version or datetime.fromtimestamp(now, timezone.utc).strftime("%Y.%m.%d-%H%M%S")
    if not VERSION_RE.match(version):
        raise BundleError(f"bad version {version!r}")
    parse_native_version(min_native_version)
    if (out_dir / version).exists():
        raise BundleError(f"version {version} already published")
    sequence = max(int(now), _previous_sequence(out_dir) + 1)

    dist = app_dir / "dist"
    if build_cmd:
        build_app(app_dir, version, build_cmd)
    elif not (dist / "assets").is_dir() or not _dist_mentions(dist, version):
        # The JS confirms itself to the native side with the version it was
        # built with; publishing a dist built for another version would make
        # every install roll back. So --no-build needs a matching build.
        raise BundleError(f"dist/ was not built with VITE_LIVE_UPDATE_VERSION={version}")

    if not allow_dev_api and _dist_mentions(dist, "http://localhost:8000"):
        raise BundleError("dist/ was built against the dev API (http://localhost:8000); "
                          "set VITE_API_BASE_URL / VITE_WS_BASE_URL (scripts/publish-web-bundle.sh does)")

    stamp = {"version": version, "sequence": sequence}
    (dist / STAMP_FILE).write_text(json.dumps(stamp) + "\n")
    files = collect_files(dist)
    manifest = {
        "format": FORMAT,
        "app_id": APP_ID,
        "channel": CHANNEL,
        "version": version,
        "sequence": sequence,
        "min_native_version": min_native_version,
        "created_at": datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "files": files,
    }
    envelope = sign_manifest(manifest, private)
    verify_envelope(envelope, public_raw_of(private))  # self-check

    # Files first, latest.json last (atomic rename): a client can never see
    # a manifest whose files aren't all in place yet.
    staging = Path(tempfile.mkdtemp(dir=out_dir, prefix=f".staging-{version}-"))
    try:
        for entry in files:
            target = staging / "files" / entry["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(dist / entry["path"], target)
        (staging / "manifest.json").write_bytes(envelope)
        for path in [staging, *staging.rglob("*")]:
            os.chmod(path, 0o755 if path.is_dir() else 0o644)
        os.rename(staging, out_dir / version)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    _atomic_write(out_dir / "latest.json", envelope)
    prune(out_dir, keep=keep, current=version)
    return manifest


def prune(out_dir: Path, *, keep: int, current: str):
    """Keep the newest `keep` versions (by their manifest's sequence)."""
    versions = []
    for child in out_dir.iterdir():
        manifest_path = child / "manifest.json"
        if child.is_dir() and not child.name.startswith(".") and manifest_path.exists():
            try:
                seq = json.loads(base64.b64decode(json.loads(manifest_path.read_bytes())["manifest"]))["sequence"]
            except (ValueError, KeyError, TypeError):
                continue
            versions.append((seq, child))
    versions.sort(reverse=True)
    for _, child in versions[max(keep, 1):]:
        if child.name != current:
            shutil.rmtree(child)


def verify_published(bundles: str, public_raw: bytes) -> dict:
    """What a device does, against a local directory: latest.json →
    signature → manifest rules → every file's size + SHA-256."""
    root = Path(bundles)
    manifest = verify_envelope((root / "latest.json").read_bytes(), public_raw)
    base = root / manifest["version"] / "files"
    for entry in manifest["files"]:
        path = base / entry["path"]
        if path.stat().st_size != entry["size"] or sha256_file(path) != entry["sha256"]:
            raise BundleError(f"{entry['path']} does not match the manifest")
    return manifest


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("keygen", help="create a signing key (outside the repo) and print the public key")
    p.add_argument("--out", required=True)

    p = sub.add_parser("public-key", help="print the base64 public key for a signing key")
    p.add_argument("--key-file")

    p = sub.add_parser("publish", help="build, sign and write a bundle")
    p.add_argument("--out", required=True, help="e.g. deploy/bundles/student")
    p.add_argument("--key-file", help=f"PEM private key (else ${KEY_ENV})")
    p.add_argument("--app-dir", default=str(DEFAULT_APP_DIR))
    p.add_argument("--version")
    p.add_argument("--min-native-version", default="1.0",
                   help="lowest native app version (CFBundleShortVersionString / versionName) this bundle runs on")
    p.add_argument("--build-cmd", default="npm run build")
    p.add_argument("--no-build", action="store_true", help="use an existing dist/ built with the same --version")
    p.add_argument("--keep", type=int, default=5)
    p.add_argument("--allow-dev-api", action="store_true", help="allow a build that talks to http://localhost:8000")

    p = sub.add_parser("verify", help="check a published directory like a device would")
    p.add_argument("--bundles", required=True)
    p.add_argument("--public-key", required=True, help="base64 raw public key")

    args = parser.parse_args(argv)
    try:
        if args.command == "keygen":
            public = keygen(args.out)
            print(f"private key written to {args.out} (chmod 600). Keep it in your password manager.", file=sys.stderr)
            print(base64.b64encode(public).decode())
        elif args.command == "public-key":
            print(base64.b64encode(public_raw_of(load_private_key(args.key_file))).decode())
        elif args.command == "publish":
            if args.no_build and not args.version:
                raise BundleError("--no-build needs the --version the dist/ was built with")
            manifest = publish(
                out=args.out,
                private=load_private_key(args.key_file),
                app_dir=Path(args.app_dir),
                version=args.version,
                min_native_version=args.min_native_version,
                build_cmd=None if args.no_build else args.build_cmd,
                keep=args.keep,
                allow_dev_api=args.allow_dev_api,
            )
            size = sum(f["size"] for f in manifest["files"])
            print(f"published {manifest['version']} (sequence {manifest['sequence']}, "
                  f"{len(manifest['files'])} files, {size} bytes) to {args.out}")
        elif args.command == "verify":
            manifest = verify_published(args.bundles, base64.b64decode(args.public_key, validate=True))
            print(f"OK {manifest['version']} (sequence {manifest['sequence']}, {len(manifest['files'])} files)")
    except BundleError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
