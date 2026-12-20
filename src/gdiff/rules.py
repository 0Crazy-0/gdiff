"""Finding, validating and installing the commit-message rule. Never prints or asks."""

import os
import re
import shutil
import stat
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from importlib import resources
from pathlib import Path

from gdiff._projects.fs import (
    _SUPPORTS_DIR_FD,
    _close_fd,
    _create_staging_dir_fd,  # noqa: F401
    _create_staging_dir_path,  # noqa: F401
    _is_dir,
    _is_file,
    _is_real_dir,
    _remove_dir_contents,  # noqa: F401
    _restore_if_absent_fd,  # noqa: F401
    _restore_if_absent_path,  # noqa: F401
    _rmdir_quietly,  # noqa: F401
    _rmtree_or_error,
    _stat_real_dir,
    _temp_remove_name,  # noqa: F401
    _unlink_quietly,  # noqa: F401
    _write_all,  # noqa: F401
)
from gdiff._projects.remove import (
    _REMOVE_META_NAME,  # noqa: F401
    _REMOVE_TARGET_NAME,
    _encode_remove_meta,  # noqa: F401
    _project_pending_removal_error,
    _project_remove_failed_error,  # noqa: F401
    _read_remove_meta,  # noqa: F401
    _write_remove_meta_fd,  # noqa: F401
    _write_remove_meta_path,  # noqa: F401
)
from gdiff._projects.remove import (
    _find_pending_removals as _find_pending_removals_in_root,
)
from gdiff._projects.remove import (
    _pending_project_target as _pending_project_target_in_root,
)
from gdiff._projects.remove import (
    _remove_project_by_fd as _remove_project_by_fd_in_root,
)
from gdiff._projects.remove import (
    _remove_project_by_path as _remove_project_by_path_impl,
)
from gdiff._projects.rules import (
    RULE_FILENAME,
    ProjectTarget,
    _is_valid_project_name,
    _matches_optional_identity,
    _matches_regular_file,  # noqa: F401
    _open_exact_project_dir_fd,
    _project_changed_error,
    _project_rule_changed_error,
    _project_rule_missing_error,
    _stat_rule_entry,  # noqa: F401
    _temp_rule_name,  # noqa: F401
    _verify_dir_entry_matches,  # noqa: F401
    _verify_rule_path_matches,  # noqa: F401
    _write_project_rule_by_fd,
    _write_project_rule_by_path,
    _write_rule_exclusive_fd,  # noqa: F401
    _write_rule_exclusive_path,  # noqa: F401
    _write_temp_rule_fd,  # noqa: F401
    _write_temp_rule_path,  # noqa: F401
)
from gdiff._projects.rules import (
    _reset_project_rule_by_fd as _reset_project_rule_by_fd_in_root,
)
from gdiff._projects.rules import (
    _reset_project_rule_by_path as _reset_project_rule_by_path_impl,
)
from gdiff._projects.rules import (
    _verify_projects_root_matches as _verify_projects_root_matches_in_root,
)
from gdiff.errors import GdiffError

ALLOWED_SUFFIXES = (".txt",)
PROJECTS_DIRNAME = "projects"

_PROJECT_SUFFIX_RE = re.compile(r"^(.+)-([0-9a-f]{8})$")

__all__ = [
    "ALLOWED_SUFFIXES",
    "PROJECTS_DIRNAME",
    "RULE_FILENAME",
    "ProjectTarget",
    "check_rule",
    "config_dir",
    "default_rule_path",
    "existing_project_dir",
    "existing_project_rule",
    "existing_user_rule",
    "find_projects",
    "list_projects",
    "open_project_dir",
    "open_project_rule",
    "project_display_name",
    "project_label",
    "project_rule_path",
    "projects_dir",
    "read_rule",
    "remove_project",
    "reset_project_rule",
    "resolve_rule",
    "user_rule_path",
    "write_project_rule",
    "write_user_rule",
]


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
        pending = _find_pending_removals(name)
        if pending:
            raise _project_pending_removal_error(name, pending[0][0])
        return None
    candidate = entry / RULE_FILENAME
    try:
        return candidate if _is_file(candidate) else None
    except OSError as exc:
        raise GdiffError(f"Cannot read rule file {candidate}: {exc}") from None


def _find_pending_removals(
    name: str | None = None,
) -> list[tuple[Path, str, int | None, int | None]]:
    return _find_pending_removals_in_root(projects_dir(), name)


def _pending_project_target(name: str) -> ProjectTarget:
    return _pending_project_target_in_root(projects_dir(), name)


def _verify_projects_root_matches(name: str, parent_fd: int, *, rule: bool) -> None:
    _verify_projects_root_matches_in_root(projects_dir(), name, parent_fd, rule=rule)


def _remove_project_by_fd(name: str, expected: ProjectTarget) -> Path:
    return _remove_project_by_fd_in_root(projects_dir(), name, expected)


def _remove_project_by_path(name: str, expected: ProjectTarget) -> Path:
    target = None if expected._stage_name is not None else existing_project_dir(name)
    return _remove_project_by_path_impl(target, name, expected)


def _reset_project_rule_by_fd(name: str, expected: ProjectTarget, content: bytes) -> Path:
    return _reset_project_rule_by_fd_in_root(projects_dir(), name, expected, content)


def _reset_project_rule_by_path(name: str, expected: ProjectTarget, content: bytes) -> Path:
    current_path = existing_project_rule(name)
    if current_path is None:
        raise _project_rule_missing_error(name)
    return _reset_project_rule_by_path_impl(current_path, name, expected, content)


@contextmanager
def open_project_dir(name: str) -> Iterator[ProjectTarget | None]:
    """Open and pin a project directory so confirmations bind to that exact instance."""
    if not _is_valid_project_name(name):
        yield None
        return
    if not _SUPPORTS_DIR_FD:
        yield _open_project_dir_path(name)
        return

    parent_fd: int | None = None
    stage_fd: int | None = None
    dir_fd: int | None = None
    try:
        parent_fd, stage_fd, dir_fd, target = _open_project_dir_fd(projects_dir(), name)
        yield target
    finally:
        _close_fd(dir_fd)
        _close_fd(stage_fd)
        _close_fd(parent_fd)


def _open_project_dir_path(name: str) -> ProjectTarget | None:
    entry = _exact_project_entry(name)
    if entry is not None:
        st = _stat_real_dir(entry)
        if st is None:
            return None
        return ProjectTarget(name=name, path=entry, dev=st.st_dev, ino=st.st_ino)
    pending = _find_pending_removals(name)
    if not pending:
        return None
    stage_dir, _, meta_dev, meta_ino = pending[0]
    st = _stat_real_dir(stage_dir / _REMOVE_TARGET_NAME)
    if st is None or not _matches_optional_identity(st, meta_dev, meta_ino):
        return None
    return ProjectTarget(
        name=name,
        path=projects_dir() / name,
        dev=st.st_dev,
        ino=st.st_ino,
        _stage_name=stage_dir.name,
    )


def _open_project_dir_fd(
    root: Path, name: str
) -> tuple[int | None, int | None, int | None, ProjectTarget | None]:
    parent_fd, dir_fd = _open_exact_project_dir_fd(root, name)
    if parent_fd is not None and dir_fd is not None:
        st = os.fstat(dir_fd)
        target = ProjectTarget(
            name=name,
            path=root / name,
            dev=st.st_dev,
            ino=st.st_ino,
            _parent_fd=parent_fd,
            _dir_fd=dir_fd,
        )
        return parent_fd, None, dir_fd, target
    pending = _find_pending_removals(name)
    if not pending:
        return None, None, None, None
    stage_dir, _, meta_dev, meta_ino = pending[0]
    stage_fd: int | None = None
    try:
        parent_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
        stage_fd = os.open(
            stage_dir.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd
        )
        dir_fd = os.open(
            _REMOVE_TARGET_NAME,
            os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
            dir_fd=stage_fd,
        )
        st = os.fstat(dir_fd)
    except OSError:
        return parent_fd, stage_fd, dir_fd, None
    if not _matches_optional_identity(st, meta_dev, meta_ino):
        return parent_fd, stage_fd, dir_fd, None
    target = ProjectTarget(
        name=name,
        path=root / name,
        dev=st.st_dev,
        ino=st.st_ino,
        _parent_fd=parent_fd,
        _dir_fd=dir_fd,
        _stage_name=stage_dir.name,
    )
    return parent_fd, stage_fd, dir_fd, target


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
        flags = os.O_RDONLY | os.O_NOFOLLOW
        if hasattr(os, "O_NONBLOCK"):
            flags |= os.O_NONBLOCK
        try:
            file_fd = os.open(RULE_FILENAME, flags, dir_fd=dir_fd)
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


def project_label(project_id: str) -> str:
    """Return the display name unless it is ambiguous or matches another project ID."""
    display = project_display_name(project_id)
    projects = list_projects()
    matches = [other for other in projects if project_display_name(other) == display]
    collides_with_id = display != project_id and (
        display in projects or existing_project_dir(display) is not None
    )
    return display if matches == [project_id] and not collides_with_id else project_id


def find_projects(name_or_id: str) -> list[str]:
    """Find matching project IDs: exact ID match first, otherwise match by display name."""
    if not _is_valid_project_name(name_or_id):
        return []
    if existing_project_dir(name_or_id) is not None:
        return [name_or_id]
    matches = [
        project_id
        for project_id in list_projects()
        if project_display_name(project_id) == name_or_id
    ]
    if matches:
        return matches
    pending_names = sorted({entry[1] for entry in _find_pending_removals()})
    if name_or_id in pending_names:
        return [name_or_id]
    return [
        project_id for project_id in pending_names if project_display_name(project_id) == name_or_id
    ]


def list_projects() -> list[str]:
    """Return sorted names of projects that contain a rule.txt."""
    root = projects_dir()
    try:
        if not _is_dir(root):
            return []
        entries = list(root.iterdir())
        return sorted(
            entry.name
            for entry in entries
            if _is_real_dir(entry) and _is_file(entry / RULE_FILENAME)
        )
    except OSError as exc:
        raise GdiffError(f"Cannot read projects directory {root}: {exc}") from None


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


def check_rule(path: Path, *, is_project: bool = False) -> None:
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise GdiffError(f"Cannot read rule file {path}: {exc}") from None
    if size == 0:
        reset_cmd = "gdiff project reset" if is_project else "gdiff rule reset"
        raise GdiffError(
            f"Rule file is empty: {path}",
            hint=f"Please edit the file or run '{reset_cmd}' to restore the default rule.",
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
    """Copy the built-in rule to the project's config directory atomically."""
    if not _is_valid_project_name(name):
        raise GdiffError(f"Invalid project name: '{name}'.")
    _check_project_dir_case(name)
    target = project_rule_path(name)
    content = _read_default_rule_bytes(target)
    # Directory problems are always a GdiffError, never FileExistsError
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise GdiffError(f"Cannot write {target}: {exc}") from None

    if _SUPPORTS_DIR_FD:
        return _write_project_rule_by_fd(target, content, overwrite=overwrite)
    return _write_project_rule_by_path(target, content, overwrite=overwrite)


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


def remove_project(name: str, *, expected: ProjectTarget | None = None) -> Path:
    """Remove a project's config directory (exact case match).

    When ``expected`` is provided, remove only if the same directory instance
    still occupies the project slot (or a matching staged removal directory).
    """
    if expected is None:
        target = existing_project_dir(name)
        if target is not None:
            return _rmtree_or_error(target)
        return _remove_project_by_path(name, _pending_project_target(name))

    if expected.name != name:
        raise _project_changed_error(name)
    if _SUPPORTS_DIR_FD and expected._parent_fd is not None and expected._dir_fd is not None:
        return _remove_project_by_fd(name, expected)
    return _remove_project_by_path(name, expected)


def _read_default_rule_bytes(target: Path) -> bytes:
    source = default_rule_path()
    try:
        if not source.is_file():
            raise GdiffError(f"Built-in rule file is missing: {source}")
        return source.read_bytes()
    except FileNotFoundError:
        raise GdiffError(f"Built-in rule file is missing: {source}") from None
    except OSError as exc:
        raise GdiffError(f"Cannot write {target}: {exc}") from None


def _check_project_dir_case(name: str) -> None:
    """Raise GdiffError if a project directory exists differing from name only by case."""
    root = projects_dir()
    try:
        if not _is_dir(root):
            return
        entries = list(root.iterdir())
        if any(entry.name == name for entry in entries):
            return
        folded = name.casefold()
        for entry in entries:
            if entry.name.casefold() == folded and _is_real_dir(entry):
                raise GdiffError(
                    f"Project directory '{entry.name}' already exists "
                    f"with different case than '{name}'."
                )
    except OSError as exc:
        raise GdiffError(f"Cannot read projects directory {root}: {exc}") from None


def _exact_project_entry(name: str) -> Path | None:
    """Find a project directory matching name with exact case on every OS."""
    if not _is_valid_project_name(name):
        return None
    root = projects_dir()
    try:
        if not _is_dir(root):
            return None
        entries = list(root.iterdir())
        for entry in entries:
            if entry.name == name and _is_real_dir(entry):
                return entry
    except OSError as exc:
        raise GdiffError(f"Cannot read projects directory {root}: {exc}") from None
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
