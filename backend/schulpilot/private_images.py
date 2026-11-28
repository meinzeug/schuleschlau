"""Bounded, private access to flat upload files.

The database normally stores generated filenames; it is still not a filesystem
capability. A damaged or restored row must not escape uploads, follow a link,
read a device or hand an arbitrary path to an archive or a provider.
"""

import hashlib
import hmac
import os
import re
import stat

from .config import settings

MAX_IMAGE_BYTES = 10 * 1024 * 1024
_NAME = re.compile(r"[A-Za-z0-9_-]{1,150}\.jpg", re.ASCII)
_DIGEST = re.compile(r"[a-f0-9]{64}", re.ASCII)
_HASH_CHUNK_BYTES = 64 * 1024


def valid_name(name):
    return isinstance(name, str) and _NAME.fullmatch(name) is not None


def _open_image(name, max_bytes, *, buffering=-1):
    """Open a single-link regular upload without following filesystem links."""
    if not valid_name(name) or type(max_bytes) is not int or not 0 < max_bytes <= MAX_IMAGE_BYTES:
        return None
    try:
        directory = os.open(settings.data_dir / "uploads", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        try:
            descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        except OSError:
            return None
        try:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > max_bytes:
                os.close(descriptor)
                return None
            return os.fdopen(descriptor, "rb", buffering=buffering), info
        except OSError:
            os.close(descriptor)
            return None
    finally:
        os.close(directory)


def read(name, max_bytes=MAX_IMAGE_BYTES):
    """Return bytes for a regular bounded upload, otherwise None.

    Open relative to an independently opened directory and never follow the
    final symlink. O_NONBLOCK prevents a corrupted FIFO from blocking a worker.
    """
    opened = _open_image(name, max_bytes)
    if opened is None:
        return None
    source, _ = opened
    try:
        with source:
            data = source.read(max_bytes + 1)
            return data if len(data) <= max_bytes else None
    except OSError:
        return None


def _identity(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


def matches_digest(name, digest, max_bytes=MAX_IMAGE_BYTES):
    """Compare a bounded file without retaining its image bytes in memory.

    Refuse a changed descriptor or pathname during the check. Callers still
    need the normal application locks; an external writer could change a file
    after this function returns.
    """
    if not isinstance(digest, str) or _DIGEST.fullmatch(digest) is None:
        return False
    # Each pass must reach the file, not reuse a BufferedReader's old bytes.
    opened = _open_image(name, max_bytes, buffering=0)
    if opened is None:
        return False
    source, before = opened
    try:
        with source:
            # Some filesystems have coarse timestamp resolution. A writer may
            # change a chunk already read without changing the observed stat
            # values; repeat the streaming hash rather than relying only on
            # mtime/ctime. This does not fence an uncooperative external writer.
            for _ in range(2):
                source.seek(0)
                hasher, total = hashlib.sha256(), 0
                while chunk := source.read(min(_HASH_CHUNK_BYTES, max_bytes + 1 - total)):
                    total += len(chunk)
                    if total > max_bytes:
                        return False
                    hasher.update(chunk)
                after = os.fstat(source.fileno())
                if (total != before.st_size or _identity(before) != _identity(after)
                        or not hmac.compare_digest(hasher.hexdigest(), digest)):
                    return False
            # The original descriptor can still refer to a renamed inode.
            # Reopen by the same hardened rules to reject pathname replacement.
            current = _open_image(name, max_bytes)
            if current is None:
                return False
            current_source, current_info = current
            with current_source:
                if _identity(after) != _identity(current_info):
                    return False
            return True
    except OSError:
        return False


def remove(name):
    """Unlink a single upload entry; invalid paths never escape its directory."""
    if not valid_name(name):
        raise ValueError("Invalid private upload name")
    try:
        directory = os.open(settings.data_dir / "uploads", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return
    try:
        try:
            os.unlink(name, dir_fd=directory)
        except FileNotFoundError:
            pass
    finally:
        os.close(directory)
