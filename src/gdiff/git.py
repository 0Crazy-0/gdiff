import hashlib
import os
import re
import subprocess
from pathlib import Path

from gdiff.errors import GdiffError

_OUTPUT_ENCODING = "utf-8"  # pragma: no mutate
_MAX_COMPONENT_BYTES = 255
_PROJECT_HASH_LENGTH = 8
_MAX_PROJECT_NAME_BYTES = _MAX_COMPONENT_BYTES - 1 - _PROJECT_HASH_LENGTH


def ensure_repo() -> None:
    code, _ = _run("rev-parse", "--git-dir")
    if code != 0:
        raise GdiffError("Not inside a git repository.")


def project_name() -> str | None:
    """Return a worktree-aware project ID (<name>-<hash>), or None outside git."""
    code, out = _run_bytes("rev-parse", "--path-format=absolute", "--git-common-dir")
    if code != 0:
        return None
    raw = out.removesuffix(b"\n")
    if not raw.strip():
        return None
    common_dir = Path(os.fsdecode(raw)).resolve()
    name = common_dir.parent.name if common_dir.name == ".git" else common_dir.name
    if not name:
        return None
    digest = hashlib.sha256(os.fsencode(common_dir)).hexdigest()[:_PROJECT_HASH_LENGTH]
    return f"{_truncate_fs_name(name, _MAX_PROJECT_NAME_BYTES)}-{digest}"


def _truncate_fs_name(name: str, max_bytes: int) -> str:
    kept: list[str] = []
    size = 0
    for ch in name:
        ch_len = len(os.fsencode(ch))
        if size + ch_len > max_bytes:
            break
        kept.append(ch)
        size += ch_len
    return "".join(kept)


def has_staged() -> bool:
    # `git diff --quiet` exits 0 when there is nothing and 1 when there are changes
    code, _ = _run("diff", "--cached", "--quiet")
    if code not in (0, 1):
        raise GdiffError("git diff failed.")
    return code == 1


def staged_diff() -> str:
    return _run_checked("diff", "--cached", "--no-color", "--stat", "--patch")


def resolve_commit(target: str) -> str:
    """Turn a position (1 = latest), hash or ref into a full commit hash."""
    if re.fullmatch(r"\d{1,6}", target, re.ASCII):
        return _resolve_position(target)
    return _resolve_ref(target)


def commit_diff(commit_hash: str) -> str:
    stat = _run_checked("show", "-m", "--first-parent", "--stat", "--format=", commit_hash)
    patch = _run_checked("show", "-m", "--first-parent", "-p", "--format=", commit_hash)
    return f"{stat}\n{patch}"


def commit_message(commit_hash: str, with_info: bool = False) -> str:
    """The message exactly as written; with_info adds hash, author and date first."""
    message = _run_checked(
        "log",
        "-1",
        "--encoding=UTF-8",
        "--format=%B",
        commit_hash,
    ).rstrip("\n")
    if not with_info:
        return f"{message}\n"
    header = _run_checked(
        "log",
        "-1",
        "--encoding=UTF-8",
        "--date=default",
        "--format=Commit: %H%nShort:  %h%nAuthor: %an <%ae>%nDate:   %ad",
        commit_hash,
    ).rstrip("\n")
    return f"{header}\n\n{message}\n"


def _run_bytes(*args: str) -> tuple[int, bytes]:
    """Run git and return (exit code, raw stdout bytes)."""
    try:
        result = subprocess.run(["git", *args], capture_output=True, check=False)
    except FileNotFoundError:
        raise GdiffError("git is not installed.") from None
    return result.returncode, result.stdout


def _run(*args: str) -> tuple[int, str]:
    """Run git and return (exit code, stdout).

    Output is decoded by hand instead of using text=True, because text mode
    would turn CRLF into LF and silently alter diffs of Windows files.
    """
    code, stdout = _run_bytes(*args)
    return code, stdout.decode(_OUTPUT_ENCODING, "replace")


def _run_checked(*args: str) -> str:
    code, out = _run(*args)
    if code != 0:
        raise GdiffError(f"git {args[0]} failed.")
    return out


def _resolve_position(target: str) -> str:
    """Resolve a short all-digit value as a position in git log order.

    Counts from HEAD. Every reachable commit counts, including merge commits
    and the commits of merged branches.
    """
    if not re.fullmatch(r"[1-9]\d*", target, re.ASCII):
        raise GdiffError(
            f"Invalid commit position '{target}'. Must be a positive integer (e.g. 1, 2, 3)."
        )
    position = int(target)

    code, _ = _run("rev-parse", "--verify", "HEAD")
    if code != 0:
        raise GdiffError("No commits found in repository.")

    total = int(_run_checked("rev-list", "--count", "HEAD").strip())
    if position > total:
        noun = "commit" if total == 1 else "commits"
        raise GdiffError(
            f"Commit at position {position} does not exist (branch only has {total} {noun})."
        )

    commit_hash = _run_checked(
        "rev-list", f"--skip={position - 1}", "--max-count=1", "HEAD"
    ).strip()
    if not commit_hash:
        raise GdiffError(f"Failed to resolve commit at position {target}.")
    return commit_hash


def _resolve_ref(target: str) -> str:
    """Resolve anything that is not a position as a hash or ref."""
    if not target or target.startswith("-"):
        raise GdiffError(
            f"Invalid commit '{target}'. Use a position (e.g. 1, 2, 3) or a commit hash."
        )

    code, out = _run("rev-parse", "--verify", "--quiet", f"{target}^{{commit}}")
    commit_hash = out.strip()
    if code != 0 or not commit_hash:
        raise GdiffError(f"Commit '{target}' not found.")
    return commit_hash
