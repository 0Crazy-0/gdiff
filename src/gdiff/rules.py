"""Finding, validating and installing the commit-message rule. Never prints or asks."""

import errno
import os
import re
import shutil
import stat
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

from gdiff.errors import GdiffError

ALLOWED_SUFFIXES = (".txt",)
RULE_FILENAME = "rule.txt"
PROJECTS_DIRNAME = "projects"

_PROJECT_SUFFIX_RE = re.compile(r"^(.+)-([0-9a-f]{8})$")

_SUPPORTS_DIR_FD = (
    hasattr(os, "O_DIRECTORY")
    and hasattr(os, "O_NOFOLLOW")
    and os.open in os.supports_dir_fd
    and os.stat in os.supports_dir_fd
    and os.listdir in os.supports_fd
    and os.scandir in os.supports_fd
    and os.rmdir in os.supports_dir_fd
    and os.unlink in os.supports_dir_fd
)


@dataclass(frozen=True)
class ProjectTarget:
    """Identity binding a destructive project confirmation to one filesystem instance."""

    name: str
    path: Path
    dev: int
    ino: int
    dir_dev: int | None = None
    dir_ino: int | None = None
    _parent_fd: int | None = None
    _dir_fd: int | None = None
    _file_fd: int | None = None

    def __repr__(self) -> str:
        return (
            f"ProjectTarget(name={self.name!r}, path={self.path!r}, "
            f"dev={self.dev!r}, ino={self.ino!r}, "
            f"dir_dev={self.dir_dev!r}, dir_ino={self.dir_ino!r})"
        )


def config_dir() -> Path:
    override = os.environ.get("GDIFF_CONFIG_HOME")

    if override:
        return Path(override)

    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")

    return Path(base) / "gdiff"


def user_rule_path() -> Path:
    return config_dir() / RULE_FILENAME


def existing_user_rule() -> Path | None:
    """The user's own rule, if there is one."""
    candidate = config_dir() / RULE_FILENAME
    return candidate if candidate.is_file() else None


def projects_dir() -> Path:
    return config_dir() / PROJECTS_DIRNAME


def project_rule_path(name: str) -> Path:
    return projects_dir() / name / RULE_FILENAME


def existing_project_dir(name: str) -> Path | None:
    return _exact_project_entry(name)


def existing_project_rule(name: str) -> Path | None:
    """Return the project's rule.txt if its directory matches name exactly."""
    entry = _exact_project_entry(name)
    if entry is None:
        return None
    candidate = entry / RULE_FILENAME
    return candidate if candidate.is_file() else None


@contextmanager
def open_project_dir(name: str) -> Iterator[ProjectTarget | None]:
    """Open and pin a project directory so confirmations bind to that exact instance."""
    if not _is_valid_project_name(name):
        yield None
        return
    if not _SUPPORTS_DIR_FD:
        entry = _exact_project_entry(name)
        if entry is None:
            yield None
            return
        try:
            st = os.lstat(entry)
        except OSError:
            yield None
            return
        if not stat.S_ISDIR(st.st_mode):
            yield None
            return
        yield ProjectTarget(name=name, path=entry, dev=st.st_dev, ino=st.st_ino)
        return

    parent_fd: int | None = None
    dir_fd: int | None = None
    try:
        root = projects_dir()
        parent_fd, dir_fd = _open_exact_project_dir_fd(root, name)
        if parent_fd is None or dir_fd is None:
            yield None
            return
        st = os.fstat(dir_fd)
        yield ProjectTarget(
            name=name,
            path=root / name,
            dev=st.st_dev,
            ino=st.st_ino,
            _parent_fd=parent_fd,
            _dir_fd=dir_fd,
        )
    finally:
        _close_fd(dir_fd)
        _close_fd(parent_fd)


@contextmanager
def open_project_rule(name: str) -> Iterator[ProjectTarget | None]:
    """Open and pin a project rule file so confirmations bind to that exact instance."""
    if not _is_valid_project_name(name):
        yield None
        return
    if not _SUPPORTS_DIR_FD:
        rule = existing_project_rule(name)
        if rule is None:
            yield None
            return
        try:
            file_stat = os.lstat(rule)
            dir_stat = os.lstat(rule.parent)
        except OSError:
            yield None
            return
        if not stat.S_ISREG(file_stat.st_mode) or not stat.S_ISDIR(dir_stat.st_mode):
            yield None
            return
        yield ProjectTarget(
            name=name,
            path=rule,
            dev=file_stat.st_dev,
            ino=file_stat.st_ino,
            dir_dev=dir_stat.st_dev,
            dir_ino=dir_stat.st_ino,
        )
        return

    parent_fd: int | None = None
    dir_fd: int | None = None
    file_fd: int | None = None
    try:
        root = projects_dir()
        parent_fd, dir_fd = _open_exact_project_dir_fd(root, name)
        if parent_fd is None or dir_fd is None:
            yield None
            return
        try:
            file_fd = os.open(RULE_FILENAME, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=dir_fd)
            file_stat = os.fstat(file_fd)
            dir_stat = os.fstat(dir_fd)
        except OSError:
            yield None
            return
        if not stat.S_ISREG(file_stat.st_mode):
            yield None
            return
        yield ProjectTarget(
            name=name,
            path=root / name / RULE_FILENAME,
            dev=file_stat.st_dev,
            ino=file_stat.st_ino,
            dir_dev=dir_stat.st_dev,
            dir_ino=dir_stat.st_ino,
            _parent_fd=parent_fd,
            _dir_fd=dir_fd,
            _file_fd=file_fd,
        )
    finally:
        _close_fd(file_fd)
        _close_fd(dir_fd)
        _close_fd(parent_fd)


def project_display_name(project_id: str) -> str:
    """Return the readable repository name from a project ID, stripping its 8-hex hash suffix."""
    match = _PROJECT_SUFFIX_RE.match(project_id)
    return match.group(1) if match else project_id


def find_projects(name_or_id: str) -> list[str]:
    """Find matching project IDs: exact ID match first, otherwise match by display name."""
    if not _is_valid_project_name(name_or_id):
        return []
    if existing_project_dir(name_or_id) is not None:
        return [name_or_id]
    return [
        project_id
        for project_id in list_projects()
        if project_display_name(project_id) == name_or_id
    ]


def list_projects() -> list[str]:
    """Return sorted names of projects that contain a rule.txt."""
    root = projects_dir()
    if not root.is_dir():
        return []
    try:
        entries = list(root.iterdir())
    except OSError as exc:
        raise GdiffError(f"Cannot read projects directory {root}: {exc}") from None
    return sorted(
        entry.name for entry in entries if entry.is_dir() and (entry / RULE_FILENAME).is_file()
    )


def default_rule_path() -> Path:
    # A real file on disk: gdiff is installed as loose files, not as a zipapp
    return Path(str(resources.files("gdiff") / "data" / RULE_FILENAME))  # pragma: no mutate


def resolve_rule(custom: Path | None = None, *, project: str | None = None) -> Path:
    """--rule file > project rule > user rule in the config dir > rule shipped with gdiff."""
    if custom is not None:
        if custom.suffix.lower() not in ALLOWED_SUFFIXES:
            raise GdiffError(f"Rule file must have a .txt extension: {custom}")

        if not custom.is_file():
            raise GdiffError(f"Rule file not found: {custom}")

        return custom

    if project is not None:
        project_rule = existing_project_rule(project)
        if project_rule:
            return project_rule

    user_rule = existing_user_rule()
    if user_rule:
        return user_rule

    packaged = default_rule_path()
    if packaged.is_file():
        return packaged
    raise GdiffError(
        f"Built-in rule file is missing: {packaged}",
        hint="The installation looks broken. Try reinstalling gdiff.",
    )


def check_rule(path: Path) -> None:
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise GdiffError(f"Cannot read rule file {path}: {exc}") from None
    if size == 0:
        raise GdiffError(
            f"Rule file is empty: {path}",
            hint="Please edit the file or run 'gdiff rule reset' to restore the default rule.",
        )


def read_rule(path: Path) -> str:
    # Read bytes and decode by hand so CRLF in the rule is kept as written
    try:
        return path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise GdiffError(f"Cannot read rule file {path}: {exc}") from None


def write_user_rule(*, overwrite: bool = True) -> Path:
    """Copy the built-in rule to the config dir."""
    return _copy_default_rule(user_rule_path(), overwrite=overwrite)


def write_project_rule(name: str, *, overwrite: bool = True) -> Path:
    """Copy the built-in rule to the project's config directory."""
    if not _is_valid_project_name(name):
        raise GdiffError(f"Invalid project name: '{name}'.")
    return _copy_default_rule(project_rule_path(name), overwrite=overwrite)


def reset_project_rule(name: str, *, expected: ProjectTarget) -> Path:
    """Overwrite a project rule with the built-in default only if it is still the same instance."""
    if expected.name != name:
        raise _project_rule_changed_error(name)
    content = _read_default_rule_bytes(expected.path)
    if (
        _SUPPORTS_DIR_FD
        and expected._parent_fd is not None
        and expected._dir_fd is not None
        and expected._file_fd is not None
    ):
        return _reset_project_rule_by_fd(name, expected, content)
    return _reset_project_rule_by_path(name, expected, content)


def _reset_project_rule_by_fd(name: str, expected: ProjectTarget, content: bytes) -> Path:
    assert expected._parent_fd is not None and expected._dir_fd is not None
    _verify_projects_root_matches(name, expected._parent_fd, rule=True)
    _verify_dir_entry_matches(
        name,
        expected._parent_fd,
        expected.dir_dev,
        expected.dir_ino,
        rule=True,
    )
    write_fd = _open_rule_for_write(name, expected)
    try:
        current = os.fstat(write_fd)
        if not _matches_regular_file(current, expected) or current.st_nlink == 0:
            raise _project_rule_changed_error(name)
        os.lseek(write_fd, 0, os.SEEK_SET)
        os.ftruncate(write_fd, 0)
        _write_all(write_fd, content)
    except OSError as exc:
        raise GdiffError(f"Cannot write {expected.path}: {exc}") from None
    finally:
        _close_fd(write_fd)
    return expected.path


def _open_rule_for_write(name: str, expected: ProjectTarget) -> int:
    assert expected._dir_fd is not None
    try:
        return os.open(
            RULE_FILENAME,
            os.O_WRONLY | os.O_NOFOLLOW,
            dir_fd=expected._dir_fd,
        )
    except FileNotFoundError:
        raise _project_rule_missing_error(name) from None
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.EISDIR, errno.ENOTDIR):
            raise _project_rule_changed_error(name) from None
        raise GdiffError(f"Cannot write {expected.path}: {exc}") from None


def _reset_project_rule_by_path(name: str, expected: ProjectTarget, content: bytes) -> Path:
    current_path = existing_project_rule(name)
    if current_path is None:
        raise _project_rule_missing_error(name)
    try:
        dir_stat = os.lstat(current_path.parent)
        file_stat = os.lstat(current_path)
    except FileNotFoundError:
        raise _project_rule_missing_error(name) from None
    except OSError as exc:
        raise GdiffError(f"Cannot write {current_path}: {exc}") from None
    if (
        not stat.S_ISDIR(dir_stat.st_mode)
        or (dir_stat.st_dev, dir_stat.st_ino) != (expected.dir_dev, expected.dir_ino)
        or not _matches_regular_file(file_stat, expected)
    ):
        raise _project_rule_changed_error(name)
    try:
        with current_path.open("r+b") as dst:
            if not _matches_regular_file(os.fstat(dst.fileno()), expected):
                raise _project_rule_changed_error(name)
            dst.seek(0)
            dst.truncate()
            dst.write(content)
    except FileNotFoundError:
        raise _project_rule_missing_error(name) from None
    except OSError as exc:
        raise GdiffError(f"Cannot write {current_path}: {exc}") from None
    return current_path


def _matches_regular_file(file_stat: os.stat_result, expected: ProjectTarget) -> bool:
    return stat.S_ISREG(file_stat.st_mode) and (file_stat.st_dev, file_stat.st_ino) == (
        expected.dev,
        expected.ino,
    )


def remove_project(name: str, *, expected: ProjectTarget | None = None) -> Path:
    """Remove a project's config directory (exact case match).

    When ``expected`` is provided, remove only if the same directory instance
    still occupies the project slot.
    """
    if expected is None:
        target = existing_project_dir(name)
        if target is None:
            raise _project_missing_error(name)
        return _rmtree_or_error(target)

    if expected.name != name:
        raise _project_changed_error(name)
    if _SUPPORTS_DIR_FD and expected._parent_fd is not None and expected._dir_fd is not None:
        return _remove_project_by_fd(name, expected)
    return _remove_project_by_path(name, expected)


def _remove_project_by_fd(name: str, expected: ProjectTarget) -> Path:
    assert expected._parent_fd is not None and expected._dir_fd is not None
    _verify_projects_root_matches(name, expected._parent_fd, rule=False)
    _verify_dir_entry_matches(
        name,
        expected._parent_fd,
        expected.dev,
        expected.ino,
        rule=False,
    )
    try:
        _remove_dir_contents(expected._dir_fd)
        os.rmdir(name, dir_fd=expected._parent_fd)
    except FileNotFoundError:
        raise _project_missing_error(name, removed_during_prompt=True) from None
    except OSError as exc:
        raise GdiffError(f"Cannot remove project directory {expected.path}: {exc}") from None
    return expected.path


def _remove_project_by_path(name: str, expected: ProjectTarget) -> Path:
    target = existing_project_dir(name)
    if target is None:
        raise _project_missing_error(name, removed_during_prompt=True)
    try:
        st = os.lstat(target)
    except FileNotFoundError:
        raise _project_missing_error(name, removed_during_prompt=True) from None
    except OSError as exc:
        raise GdiffError(f"Cannot remove project directory {target}: {exc}") from None
    if not stat.S_ISDIR(st.st_mode) or (st.st_dev, st.st_ino) != (expected.dev, expected.ino):
        raise _project_changed_error(name)
    return _rmtree_or_error(target)


def _rmtree_or_error(target: Path) -> Path:
    try:
        shutil.rmtree(target)
    except OSError as exc:
        raise GdiffError(f"Cannot remove project directory {target}: {exc}") from None
    return target


def _is_valid_project_name(name: str) -> bool:
    return bool(name) and "/" not in name and "\\" not in name and name not in (".", "..")


def _close_fd(fd: int | None) -> None:
    if fd is not None:
        try:
            os.close(fd)
        except OSError:
            pass


def _open_exact_project_dir_fd(root: Path, name: str) -> tuple[int | None, int | None]:
    parent_fd: int | None = None
    try:
        parent_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
        if name not in os.listdir(parent_fd):
            _close_fd(parent_fd)
            return None, None
        dir_fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
        return parent_fd, dir_fd
    except OSError:
        _close_fd(parent_fd)
        return None, None


def _verify_projects_root_matches(name: str, parent_fd: int, *, rule: bool) -> None:
    try:
        root_stat = os.stat(projects_dir())
        parent_stat = os.fstat(parent_fd)
    except FileNotFoundError:
        if rule:
            raise _project_rule_missing_error(name) from None
        raise _project_missing_error(name, removed_during_prompt=True) from None
    except OSError:
        raise _project_rule_changed_error(name) if rule else _project_changed_error(name) from None
    if (root_stat.st_dev, root_stat.st_ino) != (parent_stat.st_dev, parent_stat.st_ino):
        raise _project_rule_changed_error(name) if rule else _project_changed_error(name)


def _verify_dir_entry_matches(
    name: str,
    parent_fd: int,
    expected_dev: int | None,
    expected_ino: int | None,
    *,
    rule: bool,
) -> None:
    try:
        current = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    except FileNotFoundError:
        if rule:
            raise _project_rule_missing_error(name) from None
        raise _project_missing_error(name, removed_during_prompt=True) from None
    except OSError:
        raise _project_rule_changed_error(name) if rule else _project_changed_error(name) from None
    if not stat.S_ISDIR(current.st_mode) or (current.st_dev, current.st_ino) != (
        expected_dev,
        expected_ino,
    ):
        raise _project_rule_changed_error(name) if rule else _project_changed_error(name)


def _remove_dir_contents(dir_fd: int) -> None:
    if isinstance(dir_fd, bool) or not isinstance(dir_fd, int) or dir_fd < 0:
        raise ValueError(f"Expected a valid directory fd, got {dir_fd!r}")
    with os.scandir(dir_fd) as it:
        entries = list(it)
    for entry in entries:
        if entry.is_dir(follow_symlinks=False):
            child_fd = os.open(
                entry.name,
                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                dir_fd=dir_fd,
            )
            try:
                _remove_dir_contents(child_fd)
            finally:
                _close_fd(child_fd)
            os.rmdir(entry.name, dir_fd=dir_fd)
        else:
            os.unlink(entry.name, dir_fd=dir_fd)


def _read_default_rule_bytes(target: Path) -> bytes:
    source = default_rule_path()
    if not source.is_file():
        raise GdiffError(f"Built-in rule file is missing: {source}")
    try:
        return source.read_bytes()
    except OSError as exc:
        raise GdiffError(f"Cannot write {target}: {exc}") from None


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    written = 0
    while written < len(view):
        written += os.write(fd, view[written:])


def _project_missing_error(name: str, *, removed_during_prompt: bool = False) -> GdiffError:
    if removed_during_prompt:
        return GdiffError(
            f"Project '{name}' no longer exists.",
            hint="Run 'gdiff project list' to see existing projects.",
        )
    return GdiffError(
        f"Project '{name}' not found.",
        hint="Run 'gdiff project list' to see existing projects.",
    )


def _project_changed_error(name: str) -> GdiffError:
    return GdiffError(
        f"Project '{name}' changed while waiting for confirmation.",
        hint=f"Nothing was removed. Run 'gdiff project remove {name}' again to review it.",
    )


def _project_rule_missing_error(name: str) -> GdiffError:
    return GdiffError(
        f"Project rule for '{name}' no longer exists.",
        hint="Run 'gdiff project create' to create one.",
    )


def _project_rule_changed_error(name: str) -> GdiffError:
    return GdiffError(
        f"Project rule for '{name}' changed while waiting for confirmation.",
        hint="Nothing was overwritten. Run 'gdiff project reset' again to review it.",
    )


def _exact_project_entry(name: str) -> Path | None:
    """Find a project directory matching name with exact case on every OS."""
    if not _is_valid_project_name(name):
        return None
    root = projects_dir()
    if not root.is_dir():
        return None
    try:
        entries = list(root.iterdir())
    except OSError:
        return None
    for entry in entries:
        if entry.name == name and entry.is_dir():
            return entry
    return None


def _copy_default_rule(target: Path, *, overwrite: bool = True) -> Path:
    """Copy the built-in rule to target.

    With overwrite=False the target is created exclusively and
    FileExistsError is raised if it already exists.
    """
    source = default_rule_path()
    if not source.is_file():
        raise GdiffError(f"Built-in rule file is missing: {source}")

    # Directory problems are always a GdiffError, never FileExistsError
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise GdiffError(f"Cannot write {target}: {exc}") from None

    if overwrite:
        try:
            shutil.copyfile(source, target)
        except OSError as exc:
            raise GdiffError(f"Cannot write {target}: {exc}") from None
        return target

    created = False  # pragma: no mutate
    try:
        with source.open("rb") as src, target.open("xb") as dst:
            created = True
            shutil.copyfileobj(src, dst)
    except OSError as exc:
        if created:
            try:
                target.unlink(missing_ok=True)
            except OSError as cleanup_exc:
                raise GdiffError(
                    f"Cannot write {target}: {exc}. "
                    f"Also failed to remove the partial file: {cleanup_exc}"
                ) from None
        elif isinstance(exc, FileExistsError):
            raise  # "xb" rejected an existing target: the caller decides
        raise GdiffError(f"Cannot write {target}: {exc}") from None
    return target
