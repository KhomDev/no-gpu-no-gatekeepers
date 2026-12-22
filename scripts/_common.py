"""Shared stdlib-only utilities for the No GPU, No Gatekeepers pipeline.

All file I/O uses explicit UTF-8 encoding, all subprocess invocations enforce
shell=False, and all state transitions use atomic JSON writes with schema
validation.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "1.0"
DEFAULT_STATE_DIR = ".ngng-state"
# Concurrent git/gh calls: enough to hide network latency, few enough to stay under rate limits.
MAX_PARALLEL = 5
# The leak scanner parses this output, so user settings must not colour or rewrite it.
GIT_PLAIN_DIFF = ("git", "diff", "--no-color", "--no-ext-diff", "--no-textconv")

REPO_SLUG_RE = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")
GITHUB_LOGIN_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")
WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")
UNSAFE_BRANCH_CHARS_RE = re.compile(r"[^a-z0-9/_-]")
GITHUB_REMOTE_RE = re.compile(
    r"^(?:https?://github\.com/|git@github\.com:|ssh://git@github\.com/)"
    r"([A-Za-z0-9._-]+)/([A-Za-z0-9._-]+?)(?:\.git)?/?$"
)
POWERSHELL_TYPOGRAPHIC_QUOTES = "\u2018\u2019\u201a\u201b"
TYPOGRAPHIC_DOUBLE_QUOTES = "\u201c\u201d\u201e\u201f"


class PipelineError(Exception):
    """Base error for deterministic pipeline failures."""


class StateError(PipelineError, ValueError):
    """Raised when a state artifact is missing, corrupted, or invalid."""


class PathTraversalError(PipelineError, ValueError):
    """Raised when a path attempts to escape its allowed root directory."""


class PolicyGateError(PipelineError):
    """Raised when a stage is blocked by a policy or verification gate."""


@dataclass(frozen=True)
class CommandResult:
    """Structured result from a shell=False subprocess execution."""

    argv: list[str]
    returncode: int
    stdout: str
    stderr: str
    timed_out: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


CommandRunner = Callable[[Sequence[str], Path | None, float], CommandResult]


@dataclass(frozen=True)
class SecretFinding:
    """Redacted finding from the secret and local-path leakage scanner."""

    kind: str
    line_number: int
    redacted_match: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_LEAK_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("github_classic_pat", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("github_fine_grained_pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("huggingface_token", re.compile(r"\bhf_[A-Za-z0-9]{20,}\b")),
    ("api_secret_key", re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}\b")),
    ("aws_access_key_id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    (
        "private_key_block",
        re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"),
    ),
    ("bearer_token", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{20,}")),
    (
        "windows_user_path",
        re.compile(r'(?i)[A-Z]:(?:\\{1,2}|/)Users(?:\\{1,2}|/)[^\\/\s"\'\x60<>|]+'),
    ),
    (
        "msys_user_path",
        re.compile(
            r'(?i)(?<![A-Za-z0-9_])(?:/mnt|/cygdrive)?/[a-z]/Users/[^/\s"\'\x60<>|]+'
        ),
    ),
    ("macos_user_path", re.compile(r"(?<![A-Za-z0-9_])/Users/[A-Za-z0-9._-]+(?![A-Za-z0-9._-])")),
    ("linux_user_path", re.compile(r"(?<![A-Za-z0-9_])/home/[A-Za-z0-9._-]+(?![A-Za-z0-9._-])")),
)


def use_utf8_output() -> None:
    """Print UTF-8 even when piped: Windows would otherwise crash on an emoji in an issue title."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _kill_process_tree(proc: subprocess.Popen[str]) -> None:
    """Terminate an entire subprocess tree cleanly on both Windows and POSIX."""
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
            shell=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=10,
        )
        try:
            proc.kill()
        except OSError:
            pass
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except OSError:
            try:
                proc.kill()
            except OSError:
                pass


def run_cmd(
    argv: Sequence[str],
    cwd: Path | None = None,
    timeout: float = 60.0,
) -> CommandResult:
    """Run a command strictly with shell=False, killing the full process tree on timeout."""
    cmd = [str(part) for part in argv]
    if not cmd or not cmd[0].strip():
        raise ValueError("Command argv must be a non-empty sequence of strings.")
    popen_kwargs: dict[str, Any] = {
        "cwd": str(cwd) if cwd is not None else None,
        "shell": False,
        "stdin": subprocess.DEVNULL,
        # Never block on a credential prompt or popup: fail so the caller can report it.
        "env": {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"},
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
    else:
        popen_kwargs["start_new_session"] = True

    try:
        proc = subprocess.Popen(cmd, **popen_kwargs)
    except FileNotFoundError as exc:
        return CommandResult(
            argv=cmd,
            returncode=127,
            stdout="",
            stderr=f"Executable not found: {exc.filename or cmd[0]}",
            timed_out=False,
        )

    try:
        stdout, stderr = proc.communicate(timeout=timeout)
        return CommandResult(
            argv=cmd,
            returncode=proc.returncode if proc.returncode is not None else 1,
            stdout=stdout or "",
            stderr=stderr or "",
            timed_out=False,
        )
    except subprocess.TimeoutExpired:
        _kill_process_tree(proc)
        for pipe in (proc.stdout, proc.stderr):
            if pipe is not None:
                try:
                    pipe.close()
                except OSError:
                    pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        return CommandResult(
            argv=cmd,
            returncode=124,
            stdout="",
            stderr=f"Command timed out after {timeout}s (process tree terminated).",
            timed_out=True,
        )


def split_command(command_str: str) -> list[str]:
    """Split a CLI command string into argv without invoking a shell.

    Preserves Windows backslash paths while stripping matching outer quotes.
    """
    if not isinstance(command_str, str) or not command_str.strip():
        raise ValueError("Command string must be non-empty.")
    if "\x00" in command_str:
        raise ValueError("Command string must not contain null bytes.")
    tokens = shlex.split(command_str, posix=(os.name != "nt"))
    if os.name == "nt":
        cleaned: list[str] = []
        for token in tokens:
            if len(token) >= 2 and token[0] == token[-1] and token[0] in ("'", '"'):
                cleaned.append(token[1:-1])
            else:
                cleaned.append(token)
        tokens = cleaned
    if not tokens:
        raise ValueError("Command string produced no arguments.")
    return tokens


def _sanitize_shell_arg_text(value: str) -> str:
    if not isinstance(value, str):
        raise TypeError("Shell argument value must be a string.")
    if "\x00" in value:
        raise ValueError("Shell argument must not contain null bytes.")
    collapsed = re.sub(r"[\r\n]+", " ", value)
    return "".join(ch for ch in collapsed if ord(ch) >= 32 and ord(ch) != 127)


def sanitize_title(title: str, max_len: int = 100) -> str:
    """Sanitize a PR/issue title so it cannot inject flags into Windows PowerShell 5.1 native calls.

    Replaces ASCII and typographic double quotes with ASCII single quotes, strips
    control characters and newlines, collapses runs of whitespace, trims to max_len, and
    drops trailing backslashes (which would escape the closing quote of a native argument).
    """
    cleaned = _sanitize_shell_arg_text(title)
    cleaned = cleaned.replace('"', "'")
    for ch in TYPOGRAPHIC_DOUBLE_QUOTES:
        cleaned = cleaned.replace(ch, "'")
    for ch in POWERSHELL_TYPOGRAPHIC_QUOTES:
        cleaned = cleaned.replace(ch, "'")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:max_len].rstrip("\\ ").strip()


def quote_posix(value: str) -> str:
    """Safely quote a single argument for POSIX shells (bash/zsh/sh)."""
    cleaned = _sanitize_shell_arg_text(value)
    return shlex.quote(cleaned)


def quote_powershell(value: str) -> str:
    """Safely quote a single literal string argument for Windows PowerShell / pwsh.

    PowerShell treats Unicode typographic single quotes (U+2018, U+2019, U+201A,
    U+201B) as single-quote string delimiters. We normalize those to ASCII "'"
    first and then double every ASCII "'" inside single quotes so PowerShell
    parses the entire result as one literal string token with zero code execution.
    """
    cleaned = _sanitize_shell_arg_text(value)
    for ch in POWERSHELL_TYPOGRAPHIC_QUOTES:
        cleaned = cleaned.replace(ch, "'")
    escaped = cleaned.replace("'", "''")
    return f"'{escaped}'"


def quote_powershell_native(value: str) -> str:
    """Quote an argument for passing to a native executable (e.g. gh.exe) on PowerShell 5.1.

    On Windows PowerShell 5.1, an unescaped '"' inside a single-quoted string
    splits argv inside Win32 CommandLineToArgvW. We replace double quotes with
    single quotes before applying PowerShell single-quoting.
    """
    cleaned = _sanitize_shell_arg_text(value)
    cleaned = cleaned.replace('"', "'")
    for ch in TYPOGRAPHIC_DOUBLE_QUOTES:
        cleaned = cleaned.replace(ch, "'")
    return quote_powershell(cleaned)


def parse_github_remote_url(url: str) -> tuple[str, str] | None:
    """Parse a GitHub HTTPS or SSH remote URL into (owner, repo), or None."""
    match = GITHUB_REMOTE_RE.match(url.strip())
    if not match:
        return None
    return match.group(1), match.group(2)


def detect_gh_user(runner: CommandRunner = run_cmd) -> str | None:
    """Return the authenticated GitHub login via gh api user, or None if unavailable."""
    res = runner(["gh", "api", "user", "--jq", ".login"], None, 10.0)
    if res.returncode != 0 or res.timed_out:
        return None
    login = res.stdout.strip().splitlines()[0].strip() if res.stdout.strip() else ""
    if login and GITHUB_LOGIN_RE.match(login):
        return login
    return None


def _upstream_owner_set(upstream_slug: str, upstream_aliases: Sequence[str] = ()) -> set[str]:
    owners = {validate_repo_slug(upstream_slug).split("/", 1)[0].lower()}
    for alias in upstream_aliases:
        try:
            owners.add(validate_repo_slug(alias).split("/", 1)[0].lower())
        except (TypeError, ValueError):
            continue
    return owners


def is_upstream_remote(
    repo_path: Path,
    remote: str,
    upstream_slug: str,
    upstream_aliases: Sequence[str] = (),
    runner: CommandRunner = run_cmd,
) -> bool:
    """Return True when pushing to `remote` would write to the upstream repository."""
    res = runner(["git", "remote", "get-url", "--push", remote], repo_path, 15.0)
    parsed = parse_github_remote_url(res.stdout) if res.returncode == 0 else None
    return parsed is not None and parsed[0].lower() in _upstream_owner_set(
        upstream_slug, upstream_aliases
    )


def detect_fork_remote(
    repo_path: Path,
    upstream_slug: str,
    upstream_aliases: Sequence[str] = (),
    expected_fork_owner: str | None = None,
    runner: CommandRunner = run_cmd,
    user_lookup: Callable[[], str | None] | None = None,
) -> dict[str, str | None]:
    """Inspect git remotes to distinguish upstream (and its aliases) from the user's fork remote.

    Never assumes an arbitrary non-upstream owner (such as a renamed upstream org)
    is the user's fork. When authenticated user / expected_fork_owner is known, a
    remote is accepted as a fork only if its owner matches that user. When offline
    (owner unknown), only an explicit remote named 'fork' is accepted — never 'origin'.
    Pass user_lookup to share one cached login lookup across many repositories.
    """
    upstream_owners = _upstream_owner_set(upstream_slug, upstream_aliases)

    res = runner(["git", "remote", "-v"], repo_path, 15.0)
    if res.returncode != 0:
        return {
            "upstream_remote": None,
            "fork_remote": None,
            "fork_owner": None,
        }

    remotes: dict[str, str] = {}
    for line in res.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] not in remotes:
            remotes[parts[0]] = parts[1]

    upstream_remote: str | None = None
    non_upstream: list[tuple[str, str]] = []
    for name, url in remotes.items():
        parsed = parse_github_remote_url(url)
        if parsed is None:
            continue
        owner, _repo = parsed
        if owner.lower() in upstream_owners:
            if upstream_remote is None or name == "upstream":
                upstream_remote = name
        else:
            non_upstream.append((name, owner))

    fork_remote: str | None = None
    fork_owner: str | None = None
    if non_upstream:
        verified_user = expected_fork_owner or (
            user_lookup() if user_lookup is not None else detect_gh_user(runner=runner)
        )
        if verified_user:
            matching = [
                (n, o) for n, o in non_upstream if o.lower() == verified_user.lower()
            ]
            if matching:
                preferred = next(
                    ((n, o) for n, o in matching if n in ("fork", "origin")),
                    matching[0],
                )
                fork_remote, fork_owner = preferred
        else:
            # Offline / unknown user: ONLY trust an explicit "fork" remote, never "origin"
            explicit_fork = next(((n, o) for n, o in non_upstream if n == "fork"), None)
            if explicit_fork is not None:
                fork_remote, fork_owner = explicit_fork

    return {
        "upstream_remote": upstream_remote,
        "fork_remote": fork_remote,
        "fork_owner": fork_owner,
    }


def ensure_state_dir(state_dir: Path) -> Path:
    """Create and return the pipeline state directory."""
    resolved = state_dir.resolve()
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved


def write_text_atomic(path: Path, text: str) -> Path:
    """Atomically write UTF-8 text to disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise
    return path


def write_json_atomic(
    path: Path,
    payload: dict[str, Any],
    schema_type: str,
) -> Path:
    """Atomically write a versioned JSON state artifact."""
    if not isinstance(payload, dict):
        raise StateError("State payload must be a JSON object.")
    envelope = dict(payload)
    envelope["schema_version"] = SCHEMA_VERSION
    envelope["schema_type"] = schema_type
    envelope["generated_at"] = utc_now_iso()
    serialized = json.dumps(envelope, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    return write_text_atomic(path, serialized)


def read_json_state(
    path: Path,
    expected_schema_type: str | None = None,
    required_keys: Sequence[str] = (),
) -> dict[str, Any]:
    """Read and validate a JSON state artifact."""
    if not path.exists():
        raise StateError(f"State file not found: {path}")
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise StateError(f"Failed to read state file {path}: {exc}") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise StateError(f"Corrupted JSON in {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise StateError(f"State file {path} must contain a JSON object.")
    version = data.get("schema_version")
    if version != SCHEMA_VERSION:
        raise StateError(
            f"Unsupported schema_version in {path}: {version!r} (expected {SCHEMA_VERSION!r})."
        )
    if expected_schema_type is not None:
        actual_type = data.get("schema_type")
        if actual_type != expected_schema_type:
            raise StateError(
                f"Wrong schema_type in {path}: {actual_type!r} (expected {expected_schema_type!r})."
            )
    missing = [key for key in required_keys if key not in data]
    if missing:
        raise StateError(f"Missing required keys in {path}: {', '.join(missing)}")
    return data


def validate_repo_slug(slug: str) -> str:
    """Validate an owner/repo slug strictly."""
    if not isinstance(slug, str):
        raise TypeError("Repo slug must be a string.")
    cleaned = slug.strip()
    if not REPO_SLUG_RE.match(cleaned) or ".." in cleaned:
        raise ValueError(f"Invalid repository slug: {slug!r}")
    owner, repo = cleaned.split("/", 1)
    if owner.startswith("-") or repo.startswith("-") or owner in {".", ".."} or repo in {".", ".."}:
        raise ValueError(f"Invalid repository slug components: {slug!r}")
    return cleaned


def sanitize_slug(raw: str, max_len: int = 48, fallback: str = "item") -> str:
    """Convert arbitrary untrusted text into a strictly safe, idempotent ASCII slug."""
    if max_len < 1:
        raise ValueError("max_len must be >= 1")
    text = raw if isinstance(raw, str) else str(raw)
    ascii_only = text.lower().encode("ascii", errors="ignore").decode("ascii")
    dashed = re.sub(r"[^a-z0-9]+", "-", ascii_only)
    collapsed = re.sub(r"-{2,}", "-", dashed).strip("-")
    if len(collapsed) > max_len:
        collapsed = collapsed[:max_len].strip("-")
    if not collapsed:
        safe_fallback = re.sub(r"[^a-z0-9]+", "-", fallback.lower()).strip("-") or "item"
        return safe_fallback[:max_len].strip("-") or "item"
    return collapsed


def sanitize_branch_name(
    issue_number: int | str,
    title: str,
    prefix: str = "fix",
    max_len: int = 72,
) -> str:
    """Build a strictly git-safe, shell-safe branch name like fix/123-short-slug."""
    clean_prefix = sanitize_slug(prefix, max_len=16, fallback="fix")
    issue_digits = re.sub(r"[^0-9]", "", str(issue_number))
    issue_part = issue_digits[:10] if issue_digits else "0"
    header = f"{clean_prefix}/{issue_part}-"
    remaining = max(8, max_len - len(header))
    title_slug = sanitize_slug(title, max_len=remaining, fallback="patch")
    branch = f"{header}{title_slug}"
    if not is_safe_git_branch(branch):
        raise ValueError(f"Generated unsafe git branch name: {branch!r}")
    return branch


def is_safe_git_branch(branch: str) -> bool:
    """Return True iff branch satisfies strict git-ref and shell safety invariants."""
    if not branch or len(branch) > 120:
        return False
    if branch.startswith(("-", ".", "/")) or branch.endswith((".", "/", "-", ".lock")):
        return False
    if ".." in branch or "@{" in branch or "//" in branch or "\\" in branch:
        return False
    if any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in branch):
        return False
    return UNSAFE_BRANCH_CHARS_RE.search(branch) is None


def resolve_contained_path(base_dir: Path, raw_path: str | Path) -> Path:
    """Resolve raw_path strictly inside base_dir, blocking traversal on all OSes."""
    raw_str = str(raw_path)
    if not raw_str or not raw_str.strip():
        raise PathTraversalError("Path must not be empty.")
    if "\x00" in raw_str:
        raise PathTraversalError("Path must not contain null bytes.")
    if raw_str.startswith(("\\\\", "//")) or WINDOWS_DRIVE_RE.match(raw_str):
        raise PathTraversalError(f"Absolute or UNC path rejected: {raw_str!r}")
    normalized_slashes = raw_str.replace("\\", "/")
    if normalized_slashes.startswith("/"):
        raise PathTraversalError(f"Absolute path rejected: {raw_str!r}")
    parts = [part for part in normalized_slashes.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        raise PathTraversalError(f"Path traversal component '..' rejected: {raw_str!r}")
    base_resolved = base_dir.resolve()
    candidate = (base_resolved.joinpath(*parts)).resolve() if parts else base_resolved
    try:
        candidate.relative_to(base_resolved)
    except ValueError as exc:
        raise PathTraversalError(
            f"Resolved path {candidate} escapes base directory {base_resolved}."
        ) from exc
    return candidate


def detect_toolchains(
    which_fn: Callable[[str], str | None] = shutil.which,
) -> dict[str, str | None]:
    """Detect locally available CPU-only development toolchains."""
    tools = ("git", "gh", "python", "node", "go", "cmake", "ruff")
    found: dict[str, str | None] = {}
    for tool in tools:
        path = which_fn(tool)
        if tool == "python" and path is None:
            path = which_fn("python3") or sys.executable
        found[tool] = path
    return found


def _redact_match(value: str) -> str:
    """Return a non-sensitive redacted preview of a matched secret or path."""
    cleaned = value.strip()
    if len(cleaned) <= 8:
        return "[REDACTED]"
    return f"{cleaned[:4]}...[REDACTED]"


def scan_text_for_leaks(text: str) -> list[SecretFinding]:
    """Scan text for API keys, tokens, private keys, and local user home paths."""
    if not text:
        return []
    findings: list[SecretFinding] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        for kind, pattern in _LEAK_PATTERNS:
            for match in pattern.finditer(line):
                findings.append(
                    SecretFinding(
                        kind=kind,
                        line_number=line_no,
                        redacted_match=_redact_match(match.group(0)),
                    )
                )
    return findings


def scan_diff_for_leaks(diff_text: str) -> list[SecretFinding]:
    """Scan ONLY added lines in a unified git diff, so REMOVING a leaked path is allowed.

    File headers are recognised by position (between 'diff --git' and the first '@@'),
    never by a '+++ ' prefix alone: an added line whose content starts with '++ ' looks
    identical to a header.
    """
    if not diff_text:
        return []
    findings: list[SecretFinding] = []
    in_header = False
    is_git_diff = False
    for line_no, line in enumerate(diff_text.split("\n"), start=1):
        if line.startswith("diff --git "):
            in_header = is_git_diff = True
            continue
        if line.startswith("@@ "):
            in_header = False
            continue
        if in_header or not line.startswith("+"):
            continue
        if not is_git_diff and line.startswith("+++ "):
            continue
        findings.extend(
            SecretFinding(kind=f.kind, line_number=line_no, redacted_match=f.redacted_match)
            for f in scan_text_for_leaks(line[1:])
        )
    return findings
