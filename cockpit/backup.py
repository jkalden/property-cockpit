"""Encrypted backups and the restore drill.

A backup is ONE file, `cockpit-<UTC time>.pcb`: a tar archive of the data folder, encrypted with AES-256-GCM under a
key derived (scrypt) from the backup passphrase. The archive holds

- `manifest.json`: format, creation time, kind, data_id, and the SHA-256 of every other member;
- `cockpit.db`: a consistent snapshot taken with SQLite's backup API (still SQLCipher-encrypted for real data);
- `auth.json`, `cockpit-data.json`, and everything under `dokumente/`;
- `db_key`: the database key, for real data. It lives only inside the encrypted archive, so the backup passphrase
  alone restores everything on a new machine. Keep that passphrase on paper, apart from the computer.

The plain tar is built in the data folder's own `tmp/` (on the encrypted drive), never in the system temp folder, and
removed as soon as it is encrypted. `restore` writes into an empty folder outside every repository, checks every
hash, opens the database with the key from the archive and runs `PRAGMA integrity_check`.

The file format of the encryption is the one of mail-to-ledger (backup/crypto.py) with its own magic: 4 MiB chunks,
each with a nonce built from a random prefix and the chunk index, the last chunk flagged, so a truncated or reordered
file fails instead of restoring silently short.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import struct
import tarfile
from datetime import datetime, timezone
from hashlib import scrypt
from pathlib import Path
from typing import BinaryIO, Optional

from . import audit, paths, secretstore
from . import db as DB

MAGIC = b"PCB1"
SUFFIX = ".pcb"
CHUNK = 4 * 1024 * 1024
N, R, P = 2 ** 15, 8, 1
LAST = 0x80000000
MIN_PASSPHRASE = 16


class BadBackup(ValueError):
    pass


class BackupError(RuntimeError):
    pass


# ── encryption ─────────────────────────────────────────────────────────────────────────────────────────────────────

def _key(passphrase: str, salt: bytes, n=N, r=R, p=P) -> bytes:
    return scrypt(passphrase.encode("utf-8"), salt=salt, n=n, r=r, p=p, maxmem=64 * 1024 * 1024, dklen=32)


def encrypt(src: BinaryIO, dst: BinaryIO, passphrase: str) -> int:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    salt, prefix = os.urandom(16), os.urandom(8)
    aes = AESGCM(_key(passphrase, salt))
    dst.write(MAGIC + salt + struct.pack(">III", N, R, P) + prefix)
    total, idx = 0, 0
    buf = src.read(CHUNK)
    while True:
        nxt = src.read(CHUNK)
        last = not nxt
        nonce = prefix + struct.pack(">I", idx | (LAST if last else 0))
        ct = aes.encrypt(nonce, buf, MAGIC)
        dst.write(struct.pack(">I", len(ct)) + ct)
        total += len(buf)
        idx += 1
        if last:
            return total
        buf = nxt


def decrypt(src: BinaryIO, dst: BinaryIO, passphrase: str) -> int:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    head = src.read(4 + 16 + 12 + 8)
    if len(head) < 40 or head[:4] != MAGIC:
        raise BadBackup("not a cockpit backup")
    salt = head[4:20]
    n, r, p = struct.unpack(">III", head[20:32])
    prefix = head[32:40]
    aes = AESGCM(_key(passphrase, salt, n, r, p))
    total, idx, ended = 0, 0, False
    while True:
        ln = src.read(4)
        if not ln:
            break
        if ended:
            raise BadBackup("data after the last chunk")
        (size,) = struct.unpack(">I", ln)
        ct = src.read(size)
        pt = None
        for last in (False, True):
            try:
                pt = aes.decrypt(prefix + struct.pack(">I", idx | (LAST if last else 0)), ct, MAGIC)
                ended = last
                break
            except InvalidTag:
                pt = None
        if pt is None:
            raise BadBackup("wrong passphrase or a damaged backup")
        dst.write(pt)
        total += len(pt)
        idx += 1
    if not ended:
        raise BadBackup("the backup is cut short")
    return total


# ── backup ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _target_dir(target: Path) -> Path:
    target = Path(target).resolve()
    repo = paths.inside_git_repo(target)
    if repo is not None:
        raise BackupError(f"the backup folder lies inside the git repository {repo}")
    target.mkdir(parents=True, exist_ok=True)
    return target


def passphrase() -> str:
    pw = secretstore.get(secretstore.BACKUP_PASS)
    if not pw:
        raise BackupError("no backup passphrase in the secret store; set it with `cockpit set-secret backup_passphrase`")
    if len(pw) < MIN_PASSPHRASE:
        raise BackupError(f"the backup passphrase is shorter than {MIN_PASSPHRASE} characters")
    return pw


def create(lay: paths.Layout, target: Path, pw: str) -> Path:
    """Write one encrypted backup of the data folder into `target`. Returns the file."""
    target = _target_dir(target)
    if paths.inside_git_repo(lay.root) is not None:
        raise BackupError("the data folder lies inside a git repository")
    try:
        target.relative_to(lay.root)
        raise BackupError("the backup folder lies inside the data folder; a backup must be kept apart from it")
    except ValueError:
        pass
    key = DB.key_for(lay)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    work = lay.tmp / f"backup-{stamp}"
    work.mkdir(parents=True)
    out = target / f"cockpit-{stamp}{SUFFIX}"
    part = out.with_name(out.name + ".part")
    try:
        snap = work / "cockpit.db"
        src = DB.connect(lay.db, key)
        dst = DB.connect(snap, key)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        for side in ("-wal", "-shm"):
            Path(str(snap) + side).unlink(missing_ok=True)

        members: list[tuple[str, Path]] = [("cockpit.db", snap), (paths.MARKER, lay.marker)]
        if lay.auth.exists():
            members.append(("auth.json", lay.auth))
        for f in sorted(lay.documents.rglob("*")):
            if f.is_file():
                members.append((f.relative_to(lay.root).as_posix(), f))

        manifest = {"format": 1, "created": DB.now_utc(), "kind": lay.kind, "data_id": lay.data_id,
                    "db_encrypted": key is not None, "files": {name: _sha256(p) for name, p in members}}
        tar_path = work / "archive.tar"
        with tarfile.open(tar_path, "w") as tar:
            _add_bytes(tar, "manifest.json", json.dumps(manifest, indent=2).encode("utf-8"))
            for name, p in members:
                tar.add(p, arcname=name, recursive=False)
            if key is not None:
                _add_bytes(tar, "db_key", key.encode("ascii"))
        with open(tar_path, "rb") as fin, open(part, "wb") as fout:
            encrypt(fin, fout, pw)
        os.replace(part, out)
    finally:
        part.unlink(missing_ok=True)
        shutil.rmtree(work, ignore_errors=True)

    with DB.session(lay) as con:
        audit.log(con, "backup", note=f"{out.name}, {out.stat().st_size} bytes, {len(manifest['files'])} files")
    return out


def _add_bytes(tar: tarfile.TarFile, name: str, data: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(data)
    info.mtime = int(datetime.now(timezone.utc).timestamp())
    info.mode = 0o600
    tar.addfile(info, io.BytesIO(data))


# ── restore ────────────────────────────────────────────────────────────────────────────────────────────────────────

def restore(backup_file: Path, target: Path, pw: str, install_key: bool = False, key_out=None) -> dict:
    """Restore a backup into an empty (or new) folder outside every repository and verify it.

    The database key from the archive is used for the check and NOT written to disk. With `install_key` it is put
    into this machine's secret store (refused if a different key is stored there for the same data folder). On a
    server without a keyring, `key_out` (a writable binary stream, e.g. a pipe into `systemd-creds encrypt`) gets the
    key instead; the caller makes sure that stream is not a terminal."""
    target = Path(target).resolve()
    repo = paths.inside_git_repo(target)
    if repo is not None:
        raise BackupError(f"the restore folder lies inside the git repository {repo}")
    if target.exists() and any(target.iterdir()):
        raise BackupError(f"{target} is not empty; restore only into an empty folder")
    target.mkdir(parents=True, exist_ok=True)

    tar_path = target / ".restore.tar"
    key: Optional[str] = None
    try:
        with open(backup_file, "rb") as fin, open(tar_path, "wb") as fout:
            decrypt(fin, fout, pw)
        with tarfile.open(tar_path, "r") as tar:
            manifest = json.loads(tar.extractfile("manifest.json").read().decode("utf-8"))
            for m in tar.getmembers():
                if m.name == "manifest.json":
                    continue
                if m.name == "db_key":
                    key = tar.extractfile(m).read().decode("ascii")
                    continue
                if m.name not in manifest["files"]:
                    raise BadBackup(f"unexpected member {m.name!r}")
                tar.extract(m, target, filter="data")
    finally:
        tar_path.unlink(missing_ok=True)

    bad = [name for name, digest in manifest["files"].items() if _sha256(target / name) != digest]
    if bad:
        raise BadBackup(f"hash mismatch after restore: {bad}")
    if manifest["db_encrypted"] and not key:
        raise BadBackup("the backup holds an encrypted database but no key")

    lay = paths.layout_of(target)
    con = DB.connect(lay.db, key)
    try:
        integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
        entries = con.execute("SELECT count(*) FROM protokoll").fetchone()[0]
    finally:
        con.close()
    if integrity != "ok":
        raise BadBackup(f"integrity check failed: {integrity}")

    installed = None
    if install_key and key:
        existing = secretstore.get(secretstore.DB_KEY, scope=lay.data_id)
        if existing and existing != key:
            raise BackupError("this machine stores a different key for the same data folder; not overwritten")
        installed = existing == key or secretstore.put(secretstore.DB_KEY, key, scope=lay.data_id)
    if key_out is not None and key:
        key_out.write(key.encode("ascii"))
        key_out.flush()
        installed = "an die Pipe übergeben"
    return {"target": str(target), "kind": manifest["kind"], "data_id": manifest["data_id"],
            "created": manifest["created"], "files": len(manifest["files"]), "integrity": integrity,
            "protokoll_entries": entries, "db_encrypted": manifest["db_encrypted"], "key_installed": installed}
