"""Read the optional decision from systemd's service credential directory only."""
import os
import stat

_NAME = "schuleschlau-photo-pilot-v1"
_LIMIT = 1024


def operator_record():
    """No fallback path, writes, logging, API or family-controlled input.

    The service manager must supply a protected credentials directory.
    Bytes still have to match the grant and cannot authorize a request alone.
    """
    folder = os.environ.get("CREDENTIALS_DIRECTORY", "")
    if not os.path.isabs(folder):
        return None
    try:
        directory = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            stats = os.fstat(directory)
            if stats.st_uid not in (0, os.geteuid()) or stats.st_mode & 0o022:
                return None
            fd = os.open(_NAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            with os.fdopen(fd, "rb") as source:
                info = os.fstat(source.fileno())
                if (not stat.S_ISREG(info.st_mode) or info.st_uid not in (0, os.geteuid())
                        or info.st_mode & 0o277 or not 0 < info.st_size <= _LIMIT):
                    return None
                raw = source.read(_LIMIT + 1)
            return raw if 0 < len(raw) == info.st_size <= _LIMIT else None
        finally:
            os.close(directory)
    except OSError:
        return None
