"""Install the public-only tariff snapshot atomically as a local operator."""
import fcntl
import json
import os
import secrets
import stat

from .photo_tariff_catalog import fetch_public_snapshot
from .photo_tariff_snapshot import TARIFF_DIRECTORY, TARIFF_FILENAME, book_from_snapshot

_BOUND = 65536


def _regular_owned(meta, owner):
    return (stat.S_ISREG(meta.st_mode) and meta.st_uid == owner and meta.st_nlink == 1
            and not meta.st_mode & (stat.S_IWGRP | stat.S_IWOTH))


def _install(directory, data, *, owner, now=None):
    verified = book_from_snapshot(data, now=now)
    observed = verified.records[0].observed_at
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        meta = os.fstat(fd)
        if meta.st_uid != owner or meta.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            raise PermissionError('Untrusted tariff directory')
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            old = os.open(TARIFF_FILENAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=fd)
        except FileNotFoundError:
            pass
        else:
            with os.fdopen(old, 'rb') as previous:
                before = os.fstat(previous.fileno())
                if not _regular_owned(before, owner) or not 1 <= before.st_size <= _BOUND:
                    raise PermissionError('Untrusted previous tariff')
                from datetime import datetime

                raw = previous.read(_BOUND + 1)
                if len(raw) != before.st_size:
                    raise ValueError('Previous tariff changed during read')
                prior = datetime.fromisoformat(json.loads(raw)['observed_at'])
                if prior >= observed:
                    raise ValueError('Refusing to overwrite an equally recent or newer tariff')
        staged = '.photo-tariff-' + secrets.token_hex(12)
        staged_fd = os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                            0o600, dir_fd=fd)
        try:
            with os.fdopen(staged_fd, 'wb') as file:
                file.write(data)
                file.flush()
                os.fchmod(file.fileno(), 0o644)
                os.fsync(file.fileno())
            os.replace(staged, TARIFF_FILENAME, src_dir_fd=fd, dst_dir_fd=fd)
            staged = None
            os.fsync(fd)
        finally:
            if staged is not None:
                os.unlink(staged, dir_fd=fd)
    finally:
        os.close(fd)


def main():
    if os.geteuid() != 0:
        raise PermissionError('A trusted local operator must install this tariff')
    _install(TARIFF_DIRECTORY, fetch_public_snapshot(), owner=0)


if __name__ == '__main__':
    main()
