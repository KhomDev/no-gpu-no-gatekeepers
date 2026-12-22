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

REPO_SLUG_RE = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")
WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")
UNSAFE_BRANCH_CHARS_RE = re.compile(r"[^a-z0-9/_-]")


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
    ("api_secret_key", re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}\b")),
    ("aws_access_key_id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    (
        "private_key_block",
        re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"),
    ),
    ("bearer_token", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{20,}")),
    (
        "windows_user_path",
        re.compile(r"(?i)[A-Z]:[\\/]Users[\\/][^\\/\s\"'\x60<>|]+"),
    ),
    ("macos_user_path", re.compile(r"(?<![A-Za-z0-9_])/Users/[A-Za-z0-9._-]+(?:/|$|\s)")),
    ("linux_user_path", re.compile(r"(?<![A-Za-z0-9_])/home/[A-Za-z0-9._-]+(?:/|$|\s)")),
)


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def run_cmd(
    argv: Sequence[str],
    cwd: Path | None = None,
    timeout: float = 60.0,
) -> CommandResult:
    """Execute a command safely with shell=False and explicit UTF-8 decoding."""
    cmd = [str(part) for part in argv]
    if not cmd or not cmd[0].strip():
        raise ValueError("Command argv must be a non-empty sequence of strings.")
    try:
        completed = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd is not None else None,
            shell=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        return CommandResult(
            argv=cmd,
            returncode=completed.returncode,
            stdout=completed.stdout,
            stderr=completed.stderr,
            timed_out=False,
        )
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout if isinstance(exc.stdout, str) else ""
        stderr = exc.stderr if isinstance(exc.stderr, str) else ""
        return CommandResult(
            argv=cmd,
            returncode=124,
            stdout=stdout,
            stderr=f"{stderr}\nCommand timed out after {timeout}s.".strip(),
            timed_out=True,
        )
    except FileNotFoundError as exc:
        return CommandResult(
            argv=cmd,
            returncode=127,
            stdout="",
            stderr=f"Executable not found: {exc.filename or cmd[0]}",
            timed_out=False,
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
    """Convert arbitrary untrusted text into a strictly safe, idempotent ASCII slug.

    Invariants:
    - Non-empty, lowercase ASCII [a-z0-9-] only
    - Never starts or ends with '-'
    - Never contains '..', whitespace, backslashes, control chars, or shell metacharacters
    - Idempotent: sanitize_slug(sanitize_slug(x)) == sanitize_slug(x)
    """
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
