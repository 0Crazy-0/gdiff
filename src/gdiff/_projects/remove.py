"""Staged, crash-recoverable project directory removal."""

import json
import os
import stat
from pathlib import Path

from gdiff._projects import fs as _fs
from gdiff._projects import rules as _project_rules
from gdiff.errors import GdiffError

_REMOVE_TARGET_NAME = "target"
_REMOVE_META_NAME = "operation.json"


def _encode_remove_meta(name: str, dev: int, ino: int) -> bytes:
    return json.dumps({"name": name, "dev": dev, "ino": ino}, separators=(",", ":")).encode("utf-8")


def _write_remove_meta_fd(stage_fd: int, name: str, dev: int, ino: int) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | getattr(os, "O_BINARY", 0)
    data = _encode_remove_meta(name, dev, ino)
    fd = os.open(_REMOVE_META_NAME, flags, 0o600, dir_fd=stage_fd)
    try:
        _fs._write_all(fd, data)
        os.fsync(fd)
        os.close(fd)
    except BaseException:
        _fs._close_fd(fd)
        _fs._unlink_quietly(_REMOVE_META_NAME, dir_fd=stage_fd)
        raise


def _write_remove_meta_path(stage_dir: Path, name: str, dev: int, ino: int) -> None:
    flags = (
        os.O_WRONLY
        | os.O_CREAT
        | os.O_EXCL
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_BINARY", 0)
    )
    meta_path = stage_dir / _REMOVE_META_NAME
    data = _encode_remove_meta(name, dev, ino)
    fd = os.open(meta_path, flags, 0o600)
    try:
        _fs._write_all(fd, data)
        os.fsync(fd)
        os.close(fd)
    except BaseException:
        _fs._close_fd(fd)
        _fs._unlink_quietly(meta_path)
        raise


def _read_remove_meta(stage_dir: Path) -> tuple[str, int | None, int | None] | None:
    meta_path = stage_dir / _REMOVE_META_NAME
    try:
        if not _fs._is_file(meta_path):
            return None
        raw = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict):
        return None
    name = raw.get("name")
    if not isinstance(name, str) or not _project_rules._is_valid_project_name(name):
        return None
    dev = raw.get("dev")
    ino = raw.get("ino")
    dev_val = dev if isinstance(dev, int) and not isinstance(dev, bool) else None
    ino_val = ino if isinstance(ino, int) and not isinstance(ino, bool) else None
    return name, dev_val, ino_val


def _pending_removal_from_dir(
    entry: Path, name: str | None
) -> tuple[Path, str, int | None, int | None] | None:
    if not entry.name.startswith(_fs._REMOVE_STAGE_PREFIX):
        return None
    try:
        if not _fs._is_real_dir(entry) or not _fs._is_real_dir(entry / _REMOVE_TARGET_NAME):
            return None
    except OSError:
        return None
    meta = _read_remove_meta(entry)
    if meta is None:
        return None
    entry_name, dev, ino = meta
    if name is not None and entry_name != name:
        return None
    return entry, entry_name, dev, ino


def _find_pending_removals(
    root: Path, name: str | None = None
) -> list[tuple[Path, str, int | None, int | None]]:
    try:
        if not _fs._is_dir(root):
            return []
        entries = list(root.iterdir())
    except OSError:
        return []
    found = [
        item for entry in entries if (item := _pending_removal_from_dir(entry, name)) is not None
    ]
    return sorted(found, key=lambda item: (item[1], item[0].name))


def _project_pending_removal_error(name: str, stage_dir: Path) -> GdiffError:
    return GdiffError(
        f"Project '{name}' has an incomplete removal staged at {stage_dir / _REMOVE_TARGET_NAME}.",
        hint=f"Run 'gdiff project remove {name}' to finish removal.",
    )


def _project_remove_failed_error(
    name: str,
    display_path: Path,
    stage_dir: Path | None,
    exc: BaseException,
    *,
    restored: bool,
) -> GdiffError:
    message = (
        str(exc)
        if isinstance(exc, GdiffError)
        else f"Cannot remove project directory {display_path}: {exc}"
    )
    if restored:
        return GdiffError(message, hint="The project directory was restored.")
    if stage_dir is not None:
        return GdiffError(
            message,
            hint=(
                f"Remaining contents stay staged at {stage_dir / _REMOVE_TARGET_NAME}. "
                f"Run 'gdiff project remove {name}' to retry removal."
            ),
        )
    return GdiffError(message)


def _pending_project_target(root: Path, name: str) -> _project_rules.ProjectTarget:
    pending = _find_pending_removals(root, name)
    if not pending:
        raise _project_rules._project_missing_error(name)
    stage_dir, _, meta_dev, meta_ino = pending[0]
    staged_target = stage_dir / _REMOVE_TARGET_NAME
    try:
        st = os.lstat(staged_target)
    except FileNotFoundError:
        _fs._unlink_quietly(stage_dir / _REMOVE_META_NAME)
        _fs._rmdir_quietly(stage_dir)
        raise _project_rules._project_missing_error(name) from None
    except OSError as exc:
        raise _project_remove_failed_error(
            name, root / name, stage_dir, exc, restored=False
        ) from None
    if not stat.S_ISDIR(st.st_mode) or not _project_rules._matches_optional_identity(
        st, meta_dev, meta_ino
    ):
        raise _project_rules._project_changed_error(name)
    return _project_rules.ProjectTarget(
        name=name,
        path=root / name,
        dev=st.st_dev,
        ino=st.st_ino,
        _stage_name=stage_dir.name,
    )


def _cleanup_failed_stage_fd(
    stage_fd: int | None,
    entry_name: str,
    parent_fd: int,
    name: str,
    *,
    renamed: bool,
) -> bool:
    if stage_fd is None:
        return False
    restored = (
        _fs._restore_if_absent_fd(stage_fd, entry_name, parent_fd, name) if renamed else False
    )
    if not renamed or restored:
        _fs._unlink_quietly(_REMOVE_META_NAME, dir_fd=stage_fd)
    return restored


def _cleanup_failed_stage_path(
    stage_dir: Path | None,
    staged_target: Path | None,
    target: Path,
    *,
    renamed: bool,
) -> bool:
    if stage_dir is None:
        return False
    restored = (
        _fs._restore_if_absent_path(staged_target, target)
        if renamed and staged_target is not None
        else False
    )
    if not renamed or restored:
        _fs._unlink_quietly(stage_dir / _REMOVE_META_NAME)
    return restored


def _verify_staged_dir_fd(
    name: str,
    stage_name: str,
    stage_fd: int,
    entry_name: str,
    expected: _project_rules.ProjectTarget,
) -> None:
    assert expected._parent_fd is not None
    moved = os.stat(entry_name, dir_fd=stage_fd, follow_symlinks=False)
    if _project_rules._is_expected_dir(moved, expected):
        return
    restored = _cleanup_failed_stage_fd(
        stage_fd, entry_name, expected._parent_fd, name, renamed=True
    )
    err = _project_rules._project_changed_error(name)
    if not restored:
        stage_dir = expected.path.parent / stage_name
        raise _project_remove_failed_error(name, expected.path, stage_dir, err, restored=False)
    raise err


def _remove_project_by_fd(root: Path, name: str, expected: _project_rules.ProjectTarget) -> Path:
    assert expected._parent_fd is not None and expected._dir_fd is not None
    if expected._stage_name is not None:
        return _resume_remove_project_by_fd(name, expected)
    _project_rules._verify_projects_root_matches(root, name, expected._parent_fd, rule=False)
    _project_rules._verify_dir_entry_matches(
        name,
        expected._parent_fd,
        expected.dev,
        expected.ino,
        rule=False,
    )
    stage_name: str | None = None
    stage_fd: int | None = None
    entry_name = _REMOVE_TARGET_NAME
    renamed = False
    try:
        stage_name, stage_fd = _fs._create_staging_dir_fd(expected._parent_fd)
        _write_remove_meta_fd(stage_fd, name, expected.dev, expected.ino)
        os.rename(name, entry_name, src_dir_fd=expected._parent_fd, dst_dir_fd=stage_fd)
        renamed = True
        _verify_staged_dir_fd(name, stage_name, stage_fd, entry_name, expected)
        _fs._remove_dir_contents(expected._dir_fd, defer_name=_project_rules.RULE_FILENAME)
        os.rmdir(entry_name, dir_fd=stage_fd)
        _fs._unlink_quietly(_REMOVE_META_NAME, dir_fd=stage_fd)
    except FileNotFoundError:
        if stage_fd is not None and renamed:
            _fs._unlink_quietly(_REMOVE_META_NAME, dir_fd=stage_fd)
        raise _project_rules._project_missing_error(name, removed_during_prompt=True) from None
    except OSError as exc:
        restored = _cleanup_failed_stage_fd(
            stage_fd, entry_name, expected._parent_fd, name, renamed=renamed
        )
        stage_dir = (
            expected.path.parent / stage_name if stage_name is not None and renamed else None
        )
        raise _project_remove_failed_error(
            name, expected.path, stage_dir, exc, restored=restored
        ) from None
    except BaseException:
        _cleanup_failed_stage_fd(stage_fd, entry_name, expected._parent_fd, name, renamed=renamed)
        raise
    finally:
        _fs._close_fd(stage_fd)
        if stage_name is not None:
            _fs._rmdir_quietly(stage_name, dir_fd=expected._parent_fd)
    return expected.path


def _resume_remove_project_by_fd(name: str, expected: _project_rules.ProjectTarget) -> Path:
    assert (
        expected._parent_fd is not None
        and expected._dir_fd is not None
        and expected._stage_name is not None
    )
    stage_name = expected._stage_name
    stage_dir = expected.path.parent / stage_name
    stage_fd: int | None = None
    entry_name = _REMOVE_TARGET_NAME
    try:
        stage_fd = os.open(
            stage_name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=expected._parent_fd
        )
        moved = os.stat(entry_name, dir_fd=stage_fd, follow_symlinks=False)
        if not _project_rules._is_expected_dir(moved, expected):
            raise _project_rules._project_changed_error(name)
        _fs._remove_dir_contents(expected._dir_fd, defer_name=_project_rules.RULE_FILENAME)
        os.rmdir(entry_name, dir_fd=stage_fd)
        _fs._unlink_quietly(_REMOVE_META_NAME, dir_fd=stage_fd)
    except FileNotFoundError:
        if stage_fd is not None:
            _fs._unlink_quietly(_REMOVE_META_NAME, dir_fd=stage_fd)
        raise _project_rules._project_missing_error(name, removed_during_prompt=True) from None
    except OSError as exc:
        raise _project_remove_failed_error(
            name, expected.path, stage_dir, exc, restored=False
        ) from None
    finally:
        _fs._close_fd(stage_fd)
        _fs._rmdir_quietly(stage_name, dir_fd=expected._parent_fd)
    return expected.path


def _remove_staged_dir_path(
    name: str,
    target: Path,
    stage_dir: Path,
    staged_target: Path,
    expected: _project_rules.ProjectTarget,
) -> None:
    if not _project_rules._is_expected_dir(os.lstat(staged_target), expected):
        _cleanup_failed_stage_path(stage_dir, staged_target, target, renamed=True)
        raise _project_rules._project_changed_error(name)
    _fs._remove_non_matching_entries_path(staged_target, _project_rules.RULE_FILENAME)
    _fs._rmtree_or_error(staged_target, display_path=target)
    _fs._unlink_quietly(stage_dir / _REMOVE_META_NAME)


def _verify_path_remove_target(
    target: Path | None, name: str, expected: _project_rules.ProjectTarget
) -> Path:
    if target is None:
        raise _project_rules._project_missing_error(name, removed_during_prompt=True)
    try:
        st = os.lstat(target)
    except FileNotFoundError:
        raise _project_rules._project_missing_error(name, removed_during_prompt=True) from None
    except OSError as exc:
        raise GdiffError(f"Cannot remove project directory {target}: {exc}") from None
    if not _project_rules._is_expected_dir(st, expected):
        raise _project_rules._project_changed_error(name)
    return target


def _remove_project_by_path(
    target: Path | None, name: str, expected: _project_rules.ProjectTarget
) -> Path:
    if expected._stage_name is not None:
        return _resume_remove_project_by_path(name, expected)
    target = _verify_path_remove_target(target, name, expected)
    stage_dir: Path | None = None
    staged_target: Path | None = None
    renamed = False
    try:
        stage_dir = _fs._create_staging_dir_path(target.parent)
        _write_remove_meta_path(stage_dir, name, expected.dev, expected.ino)
        staged_target = stage_dir / _REMOVE_TARGET_NAME
        os.rename(target, staged_target)
        renamed = True
        _remove_staged_dir_path(name, target, stage_dir, staged_target, expected)
    except FileNotFoundError:
        if stage_dir is not None and renamed:
            _fs._unlink_quietly(stage_dir / _REMOVE_META_NAME)
        raise _project_rules._project_missing_error(name, removed_during_prompt=True) from None
    except (GdiffError, OSError) as exc:
        restored = _cleanup_failed_stage_path(stage_dir, staged_target, target, renamed=renamed)
        if isinstance(exc, GdiffError) and not renamed:
            raise
        raise _project_remove_failed_error(
            name, target, stage_dir if renamed else None, exc, restored=restored
        ) from None
    except BaseException:
        _cleanup_failed_stage_path(stage_dir, staged_target, target, renamed=renamed)
        raise
    finally:
        if stage_dir is not None:
            _fs._rmdir_quietly(stage_dir)
    return target


def _resume_remove_project_by_path(name: str, expected: _project_rules.ProjectTarget) -> Path:
    assert expected._stage_name is not None
    target = expected.path
    stage_dir = target.parent / expected._stage_name
    staged_target = stage_dir / _REMOVE_TARGET_NAME
    try:
        moved = os.lstat(staged_target)
    except FileNotFoundError:
        _fs._unlink_quietly(stage_dir / _REMOVE_META_NAME)
        _fs._rmdir_quietly(stage_dir)
        raise _project_rules._project_missing_error(name, removed_during_prompt=True) from None
    except OSError as exc:
        raise _project_remove_failed_error(name, target, stage_dir, exc, restored=False) from None
    if not stat.S_ISDIR(moved.st_mode) or (moved.st_dev, moved.st_ino) != (
        expected.dev,
        expected.ino,
    ):
        raise _project_rules._project_changed_error(name)
    try:
        _fs._remove_non_matching_entries_path(staged_target, _project_rules.RULE_FILENAME)
        _fs._rmtree_or_error(staged_target, display_path=target)
        _fs._unlink_quietly(stage_dir / _REMOVE_META_NAME)
    except GdiffError as exc:
        raise _project_remove_failed_error(name, target, stage_dir, exc, restored=False) from None
    except OSError as exc:
        raise _project_remove_failed_error(name, target, stage_dir, exc, restored=False) from None
    finally:
        _fs._rmdir_quietly(stage_dir)
    return target
