"""Caller-owned private file primitives shared by pi-re helpers; not a sandbox.

Every operation refuses relative paths, parent traversal and symlinks at any existing
component. Distinct ownership policies keep distinct names:

- private state (`private_directory`, `read_private_json`, `write_private_json`,
  `open_private`, `create_private_file`): no group/other mode bits, single-link files;
- `claim_private_directory`: adopt an owned directory another tool may have created
  loosely and tighten it to 0700 (the live Pi agent directory, RE state roots);
- shared Pi configuration (`read_config_object`, `replace_config_object`): owned
  single-link regular files whose existing mode belongs to Pi, replaced as 0600.
"""

import contextlib
import json
import os
import stat
import uuid
from pathlib import Path

from errors import LabError

METADATA_BYTES = 16 * 1024
CONFIG_BYTES = 16 * 1024 * 1024


class PrivateFileError(LabError, ValueError):
    """Unsafe private path or file: blocked lab operations and invalid helper input alike."""


def safe_path(path):
    """Return an absolute Path with no parent traversal and no symlinked component."""
    path = Path(path)
    if not path.is_absolute() or ".." in path.parts:
        raise PrivateFileError("Private paths must be absolute without parent traversal")
    # Dangling links count: is_symlink inspects the entry, not its target.
    for item in (path, *path.parents):
        if item.is_symlink():
            raise PrivateFileError("Private paths must not contain symlinks")
    return path


def require_private(info, directory=False):
    """Caller-owned directory/regular file without group/other bits; files single-link."""
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if not kind(info.st_mode) or info.st_uid != os.getuid():
        raise PrivateFileError("Private state must be caller-owned directories/regular files")
    if not directory and info.st_nlink != 1:
        raise PrivateFileError("Private files must be single-link (no hardlinks)")
    if info.st_mode & 0o077:
        raise PrivateFileError("Private state must be private to the caller")


def check_private_entry(path, directory=False):
    """Validate an existing private entry without following it; False when absent."""
    path = safe_path(path)
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    require_private(info, directory)
    return True


def verify_private_descriptor(fd, path):
    """The open descriptor and the unfollowed path name one private regular file."""
    path = safe_path(path)
    info = os.fstat(fd)
    require_private(info)
    entry = path.lstat()
    if (info.st_dev, info.st_ino) != (entry.st_dev, entry.st_ino):
        raise PrivateFileError("Private file was replaced while open")


def private_directory(path):
    """Create (0700) or verify a caller-owned directory without group/other access."""
    path = safe_path(path)
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    require_private(path.lstat(), directory=True)
    return path


def claim_private_directory(path):
    """Create or adopt a caller-owned directory and tighten its mode to 0700."""
    path = safe_path(path)
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
            raise PrivateFileError("Private state directories must belong to the caller")
        os.fchmod(fd, 0o700)
    finally:
        os.close(fd)
    return path


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def open_private(path, exclusive=False):
    """Open (creating 0600) a private binary file; `exclusive` refuses an existing one."""
    path = safe_path(path)
    flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK
    if exclusive:
        flags |= os.O_EXCL
    fd = os.open(path, flags, 0o600)
    try:
        verify_private_descriptor(fd, path)
        return os.fdopen(fd, "w+b" if exclusive else "r+b")
    except BaseException:
        os.close(fd)
        raise


def create_private_file(path, content, mode=0o600):
    """Exclusively create and fsync a new file: never truncate or reuse an existing one."""
    path = safe_path(path)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, "wb") as stream:
        os.fchmod(stream.fileno(), mode)
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())


def replace_file(path, content):
    """Atomically replace `path` with fsynced 0600 bytes, then fsync its directory.

    Callers choose and check the ownership policy of an existing target first.
    """
    path = safe_path(path)
    temp = path.with_name(path.name + "." + uuid.uuid4().hex)
    try:
        create_private_file(temp, content)
        os.replace(temp, path)
        sync_directory(path.parent)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temp)


def _json_object(data, invalid):
    try:
        value = json.loads(data)
    except (ValueError, UnicodeError, RecursionError) as error:
        raise PrivateFileError(invalid) from error
    if not isinstance(value, dict):
        raise PrivateFileError(invalid)
    return value


def _encode(value):
    return (json.dumps(value, indent=2) + "\n").encode()


def read_private_json(path, limit=METADATA_BYTES):
    """Bounded JSON object from an existing private single-link caller-owned file."""
    if not check_private_entry(path):
        raise PrivateFileError("Missing private metadata")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            verify_private_descriptor(stream.fileno(), path)
            data = stream.read(limit + 1)
    except OSError as error:
        raise PrivateFileError("Inaccessible private metadata") from error
    if len(data) > limit:
        raise PrivateFileError("Private metadata is too large")
    return _json_object(data, "Invalid private metadata")


def write_private_json(path, value):
    """Atomically publish private metadata; an existing target must already be private."""
    content = _encode(value)
    check_private_entry(path)
    replace_file(path, content)


def check_config_file(path):
    """An existing shared configuration file must be an owned single-link regular file."""
    path = safe_path(path)
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
        raise PrivateFileError(
            "Private configuration must be caller-owned single-link regular files"
        )
    return True


def read_config_object(path, limit=CONFIG_BYTES):
    """Shared Pi configuration object, or {} when absent; its mode belongs to Pi."""
    if not check_config_file(path):
        return {}
    invalid = f"Invalid private configuration: {path.name}"
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
                raise PrivateFileError(
                    "Private configuration must be caller-owned single-link regular files"
                )
            data = stream.read(limit + 1)
    except OSError as error:
        raise PrivateFileError(invalid) from error
    if len(data) > limit:
        raise PrivateFileError(f"Private configuration is too large: {path.name}")
    try:
        value = json.loads(data)
    except (ValueError, UnicodeError, RecursionError) as error:
        raise PrivateFileError(invalid) from error
    if not isinstance(value, dict):
        raise PrivateFileError(f"Private configuration must be an object: {path.name}")
    return value


def replace_config_object(path, value):
    """Atomically replace shared configuration with an indented 0600 JSON object."""
    content = _encode(value)
    check_config_file(path)
    replace_file(path, content)
