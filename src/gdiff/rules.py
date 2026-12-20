"""Finding, validating and installing the commit-message rule. Never prints or asks."""

import os
import re
import shutil
import stat
import sys
from importlib import resources
from pathlib import Path

from gdiff.errors import GdiffError
from gdiff.ui import safe_text

ALLOWED_SUFFIXES = (".txt",)
RULE_FILENAME = "rule.txt"
PROJECTS_DIRNAME = "projects"

_PROJECT_SUFFIX_RE = re.compile(r"^(.+)-([0-9a-f]{8})$")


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
    try:
        return candidate if _is_file(candidate) else None
    except OSError as exc:
        raise GdiffError(
            f"Cannot read rule file {safe_text(candidate)}: {safe_text(exc)}"
        ) from None


def project_display_name(project_id: str) -> str:
    """Return the readable repository name from a project ID, stripping its 8-hex hash suffix."""
    match = _PROJECT_SUFFIX_RE.match(project_id)
    return match.group(1) if match else project_id


def project_label(project_id: str) -> str:
    """Return the display name unless it is ambiguous or matches another project ID."""
    display = project_display_name(project_id)
    safe_display = safe_text(display)
    projects = list_projects()
    matches = [
        other for other in projects if safe_text(project_display_name(other)) == safe_display
    ]
    collides_with_id = display != project_id and (
        any(safe_text(other) == safe_display for other in projects)
        or existing_project_dir(display) is not None
    )
    return display if matches == [project_id] and not collides_with_id else project_id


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
    try:
        if not _is_dir(root):
            return []
        return sorted(
            entry.name
            for entry in root.iterdir()
            if _is_dir(entry) and _is_file(entry / RULE_FILENAME)
        )
    except OSError as exc:
        raise GdiffError(
            f"Cannot read projects directory {safe_text(root)}: {safe_text(exc)}"
        ) from None


def default_rule_path() -> Path:
    # A real file on disk: gdiff is installed as loose files, not as a zipapp
    return Path(str(resources.files("gdiff") / "data" / RULE_FILENAME))  # pragma: no mutate


def resolve_rule(custom: Path | None = None, *, project: str | None = None) -> Path:
    """--rule file > project rule > user rule in the config dir > rule shipped with gdiff."""
    if custom is not None:
        if custom.suffix.lower() not in ALLOWED_SUFFIXES:
            raise GdiffError(f"Rule file must have a .txt extension: {safe_text(custom)}")

        if not custom.is_file():
            raise GdiffError(f"Rule file not found: {safe_text(custom)}")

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
        f"Built-in rule file is missing: {safe_text(packaged)}",
        hint="The installation looks broken. Try reinstalling gdiff.",
    )


def check_rule(path: Path, *, is_project: bool = False) -> None:
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise GdiffError(f"Cannot read rule file {safe_text(path)}: {safe_text(exc)}") from None
    if size == 0:
        reset_cmd = "gdiff project reset" if is_project else "gdiff rule reset"
        raise GdiffError(
            f"Rule file is empty: {safe_text(path)}",
            hint=f"Please edit the file or run '{reset_cmd}' to restore the default rule.",
        )


def read_rule(path: Path) -> str:
    # Read bytes and decode by hand so CRLF in the rule is kept as written
    try:
        return path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise GdiffError(f"Cannot read rule file {safe_text(path)}: {safe_text(exc)}") from None


def write_user_rule(*, overwrite: bool = True) -> Path:
    """Copy the built-in rule to the config dir."""
    return _copy_default_rule(user_rule_path(), overwrite=overwrite)


def write_project_rule(name: str, *, overwrite: bool = True) -> Path:
    """Copy the built-in rule to the project's config directory."""
    if not _is_valid_project_name(name):
        raise GdiffError(f"Invalid project name: '{safe_text(name)}'.")
    target = project_rule_path(name)
    _check_project_dir_case(target.parent, name)
    return _copy_default_rule(target, overwrite=overwrite)


def remove_project(name: str) -> Path:
    """Remove a project's config directory (exact case match)."""
    target = existing_project_dir(name)
    if target is None:
        raise GdiffError(
            f"Project '{safe_text(name)}' not found.",
            hint="Run 'gdiff project list' to see existing projects.",
        )
    try:
        shutil.rmtree(target)
    except OSError as exc:
        raise GdiffError(
            f"Cannot remove project directory {safe_text(target)}: {safe_text(exc)}"
        ) from None
    return target


def _is_valid_project_name(name: str) -> bool:
    if not name or name in (".", ".."):
        return False
    seps = (os.sep, os.altsep) if os.altsep else (os.sep,)
    return not any(sep in name for sep in seps)


def _is_dir(path: Path) -> bool:
    try:
        return stat.S_ISDIR(os.stat(path).st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return False


def _is_file(path: Path) -> bool:
    try:
        return stat.S_ISREG(os.stat(path).st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return False


def _check_project_dir_case(project_dir: Path, name: str) -> None:
    """Reject a project directory that resolves to an entry with different casing."""
    try:
        target_stat = os.stat(project_dir)
    except (FileNotFoundError, NotADirectoryError):
        return
    except OSError as exc:
        raise GdiffError(
            f"Cannot write {safe_text(project_dir / RULE_FILENAME)}: {safe_text(exc)}"
        ) from None
    if not stat.S_ISDIR(target_stat.st_mode):
        return
    if _exact_project_entry(name) is not None:
        return
    alias = _case_alias_entry(project_dir.parent, target_stat)
    safe_name = safe_text(name)
    safe_dir = safe_text(project_dir)
    if alias is not None:
        raise GdiffError(
            f"Cannot create project rule for '{safe_name}': directory {safe_dir} "
            f"conflicts with existing directory '{safe_text(alias.name)}'."
        )
    raise GdiffError(
        f"Cannot create project rule for '{safe_name}': directory {safe_dir} "
        f"does not match '{safe_name}' exactly."
    )


def _case_alias_entry(root: Path, target_stat: os.stat_result) -> Path | None:
    try:
        for entry in root.iterdir():
            try:
                if os.path.samestat(target_stat, os.stat(entry)):
                    return entry
            except OSError:
                continue
    except OSError:
        return None
    return None


def _exact_project_entry(name: str) -> Path | None:
    """Find a project directory matching name with exact case on every OS."""
    if not _is_valid_project_name(name):
        return None
    root = projects_dir()
    try:
        if not _is_dir(root):
            return None
        for entry in root.iterdir():
            if entry.name == name and _is_dir(entry):
                return entry
    except OSError as exc:
        raise GdiffError(
            f"Cannot read projects directory {safe_text(root)}: {safe_text(exc)}"
        ) from None
    return None


def _copy_default_rule(target: Path, *, overwrite: bool = True) -> Path:
    """Copy the built-in rule to target.

    With overwrite=False the target is created exclusively and
    FileExistsError is raised if it already exists.
    """
    source = default_rule_path()
    if not source.is_file():
        raise GdiffError(f"Built-in rule file is missing: {safe_text(source)}")

    # Directory problems are always a GdiffError, never FileExistsError
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise GdiffError(f"Cannot write {safe_text(target)}: {safe_text(exc)}") from None

    if overwrite:
        try:
            shutil.copyfile(source, target)
        except OSError as exc:
            raise GdiffError(f"Cannot write {safe_text(target)}: {safe_text(exc)}") from None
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
                    f"Cannot write {safe_text(target)}: {safe_text(exc)}. "
                    f"Also failed to remove the partial file: {safe_text(cleanup_exc)}"
                ) from None
        elif isinstance(exc, FileExistsError):
            raise  # "xb" rejected an existing target: the caller decides
        raise GdiffError(f"Cannot write {safe_text(target)}: {safe_text(exc)}") from None
    return target
