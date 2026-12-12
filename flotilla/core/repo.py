"""Which repository a directory belongs to, identical from the main checkout and every worktree.

The ledger is keyed by the repository, not by the directory: a session in a linked worktree and a
session in the main checkout must land in the same log, or the fleet's state splits in two.
"""

from __future__ import annotations

import hashlib
import re
import stat
import subprocess
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path

_URL = re.compile(r"^([a-z][a-z0-9+.-]*)://(?:[^@/]+@)?([^/:]+)(?::(\d+))?/(.+)$", re.IGNORECASE)
_DEFAULT_PORT = {
    "ssh": "22", "git+ssh": "22", "ssh+git": "22",
    "https": "443", "http": "80", "git": "9418", "ftp": "21", "ftps": "990",
}
_SCP = re.compile(r"^(?:[^@/]+@)?([^/:]+):(?!//)(.+)$")


class NotARepository(RuntimeError):
    """The directory is not inside a git repository."""


@dataclass(frozen=True)
class RepoIdentity:
    root: Path
    common_dir: Path
    origin: str | None
    key: str
    old_key: str | None = None


def normalize_origin(url: str, base: Path | None = None) -> str:
    """A stable name for an origin. Local paths are resolved against `base` (the repository),
    never against the process's working directory, which differs between worktrees."""
    return _origin_names(url, base)[0]


def _origin_names(url: str, base: Path | None) -> tuple[str, str | None]:
    """The normalized origin and, only for a non-default port, its pre-0.34.1 name."""
    url = url.strip()
    if url.lower().startswith("file://"):
        url = url[len("file://"):]
    elif not url.startswith(("/", ".", "~")):
        match = _URL.match(url)
        if match:
            scheme, host, port, path = match.groups()
            host = host.lower()
            path = path.rstrip("/").removesuffix(".git")
            if port:
                port = port.lstrip("0") or "0"
                if port != _DEFAULT_PORT.get(scheme.lower()):
                    return f"{host}:{port}/{path}", f"{host}/{path}"
            return f"{host}/{path}", None
        match = _SCP.match(url)
        if match:   # Everything after the colon is the path, even if it starts with digits.
            host, path = match.groups()
            return f"{host.lower()}/{path.rstrip('/').removesuffix('.git')}", None
    local = Path(url).expanduser()
    if not local.is_absolute() and base is not None:
        local = Path(base) / local
    return f"path:{local.resolve()}", None


def repo_key(normalized: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", normalized.lower()).strip("-")[:60].strip("-")
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:12]
    return f"{slug}-{digest}"


def _git(cwd: Path, *args: str, run=subprocess.run) -> subprocess.CompletedProcess:
    return run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=False)


def identify(cwd: Path, run=subprocess.run) -> RepoIdentity:
    top = _git(cwd, "rev-parse", "--show-toplevel", run=run)
    if top.returncode != 0:
        raise NotARepository(f"{cwd} is not inside a git repository")
    common = _git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir", run=run)
    origin_done = _git(cwd, "config", "--get", "remote.origin.url", run=run)
    origin = origin_done.stdout.strip() or None
    common_dir = Path(common.stdout.strip()).resolve()
    normalized, old = _origin_names(origin, common_dir.parent) if origin else (f"local:{common_dir}", None)
    return RepoIdentity(root=Path(top.stdout.strip()).resolve(), common_dir=common_dir,
                        origin=origin, key=repo_key(normalized), old_key=repo_key(old) if old else None)


# A command can open several ledgers, or repeatedly open the same one while watching.
_port_warnings = ContextVar("port_warnings", default=None)


@contextmanager
def port_warnings(out):
    """Report each affected project once per command or session start, on the caller's stream."""
    token = _port_warnings.set((out, set()) if out is not None else None)
    try:
        yield
    finally:
        _port_warnings.reset(token)


def _has_ledger(directory: Path, key: str) -> bool:
    """Check for a regular file. Let errors other than a missing file suppress the warning."""
    try:
        return stat.S_ISREG((directory / f"{key}.jsonl").stat().st_mode)
    except FileNotFoundError:
        return False


def warn_old_ledger(ident: RepoIdentity, state: Path) -> None:
    """Check only file metadata. The old ledger may be another repository's."""
    try:
        target = _port_warnings.get()
        if target is None or not ident.old_key or ident.old_key == ident.key:
            return
        out, warned = target
        if ident.key in warned:
            return
        from flotilla.core.text import visible
        directory = state / "ledger"
        if not _has_ledger(directory, ident.key) and _has_ledger(directory, ident.old_key):
            print(f"flotilla: warning: origin uses a non-default port. In {visible(str(state))} the new key "
                  f"{ident.key} has no ledger yet. The old key {ident.old_key} has one. The old state may belong "
                  "to another repository on the same host, so nothing was moved. Only the person decides "
                  "whether to move state. A session must not rename or move these files. Only tell the person. "
                  "See USER_MANUAL.md, Troubleshooting, Remotes with a non-default port.", file=out)
            warned.add(ident.key)
    except Exception:  # noqa: BLE001 - a warning must never block a command or hook
        return
