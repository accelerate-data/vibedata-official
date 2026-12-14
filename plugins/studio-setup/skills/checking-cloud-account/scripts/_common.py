"""Shared pieces for the cloud account check scripts.

The scripts are read-only: they shell out to the operator's own cloud CLI with
argument lists and report what the account allows. Nothing here signs in, and
nothing prints a secret.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import TextIO

PASS = "PASS"
WARN = "WARN"
FAIL = "FAIL"
UNKNOWN = "UNKNOWN"
MANUAL = "MANUAL"
STATUSES = (PASS, WARN, FAIL, UNKNOWN, MANUAL)

DEFAULT_CLI_TIMEOUT = 90
DEFAULT_HTTP_TIMEOUT = 30
# A policy or role file is a few tens of KiB; anything near this is not one.
MAX_FETCH_BYTES = 2 * 1024 * 1024


@dataclass
class Result:
    """One check's outcome. `fix` says what to do and who does it, when not PASS."""

    id: str
    title: str
    status: str
    detail: str = ""
    fix: str = ""
    # Text for the operator to run, one command per entry, in order. The script
    # never runs them: a fix may need an admin's rights, and the check is read-only.
    commands: list[str] = field(default_factory=list)


def cmd(*parts: str) -> str:
    """One command line for a person to paste. Every part is shell-quoted, so a value
    from the user or the cloud (a name with a space, a stray `;`) cannot change it."""
    return " ".join(shlex.quote(part) for part in parts)


@dataclass
class Report:
    cloud: str
    target: dict[str, object]
    results: list[Result] = field(default_factory=list)

    def add(self, result: Result) -> Result:
        self.results.append(result)
        return result

    def summary(self) -> dict[str, int]:
        counts = {status: 0 for status in STATUSES}
        for result in self.results:
            counts[result.status] += 1
        return counts

    def exit_code(self) -> int:
        counts = self.summary()
        if counts[FAIL]:
            return 1
        if counts[UNKNOWN]:
            return 2
        return 0

    def to_dict(self) -> dict[str, object]:
        return {
            "cloud": self.cloud,
            "target": self.target,
            "results": [
                {
                    "id": r.id,
                    "title": r.title,
                    "status": r.status,
                    "detail": r.detail,
                    "fix": r.fix,
                    "commands": r.commands,
                }
                for r in self.results
            ],
            "summary": self.summary(),
        }


def source_file_commands(location: str, default_name: str) -> tuple[list[str], str]:
    """(download commands, file name) for a published file the commands will name.

    An https source is downloaded under its default name. A local path is named by its
    basename, never by a path from this machine: the admin runs the commands elsewhere.
    """
    if location.startswith("https://"):
        return [cmd("curl", "-fsSLo", default_name, location)], default_name
    return [], os.path.basename(location)


def needs_file_sentence(location: str, file_name: str, flag: str) -> str:
    """The sentence telling the admin to bring a local file; empty for a downloaded one."""
    if location.startswith("https://"):
        return ""
    return f" The admin needs the file {file_name}, the one passed with {flag}, in the folder they run the commands from."


# ---------------------------------------------------------------------------
# Redaction


_REDACTIONS = [
    # Bearer tokens and Google / JWT shaped access tokens.
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+"), "Bearer [redacted]"),
    (re.compile(r"\bya29\.[A-Za-z0-9._-]+"), "[redacted]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*"), "[redacted]"),
    # AWS access key ids and session tokens.
    (re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"), "[redacted]"),
    (
        re.compile(
            r"(?i)(secret[_ ]?access[_ ]?key|session[_ ]?token|password|client[_ ]?secret)"
            r"(\s*[=:]\s*)\S+"
        ),
        r"\1\2[redacted]",
    ),
]


def redact(text: str) -> str:
    """Strip anything shaped like a credential from text we are about to show."""
    for pattern, replacement in _REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


def first_line(text: str, limit: int = 300) -> str:
    """The first non-empty line, redacted and clipped, for a one-line detail.

    A first line ending in a colon is only a heading (gcloud prints "Could not fetch
    resource:" and the reason on the next line), so the next line is joined to it.
    """
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return ""
    line = lines[0]
    if line.endswith(":") and len(lines) > 1:
        line = f"{line} {lines[1].lstrip('- ')}"
    return redact(line)[:limit]


# ---------------------------------------------------------------------------
# CLI runner


@dataclass
class CmdResult:
    returncode: int
    stdout: str = ""
    stderr: str = ""
    missing: bool = False  # the executable is not on PATH
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.missing and not self.timed_out


Runner = Callable[..., CmdResult]


def subprocess_runner(
    args: list[str],
    timeout: int = DEFAULT_CLI_TIMEOUT,
    env: dict[str, str] | None = None,
) -> CmdResult:
    """Run one CLI call. Argument list only: a value is never parsed by a shell."""
    merged = dict(os.environ)
    if env:
        merged.update(env)
    try:
        done = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=merged,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except FileNotFoundError:
        return CmdResult(returncode=127, missing=True)
    except subprocess.TimeoutExpired:
        return CmdResult(returncode=124, timed_out=True)
    return CmdResult(returncode=done.returncode, stdout=done.stdout, stderr=done.stderr)


class CliError(Exception):
    """A CLI call that did not give a usable answer."""

    def __init__(self, kind: str, message: str, stderr: str = ""):
        super().__init__(message)
        self.kind = kind  # missing | timeout | failed | badjson
        self.stderr = stderr

    def __str__(self) -> str:
        return self.args[0]


def cli_json(
    runner: Runner, args: list[str], timeout: int = DEFAULT_CLI_TIMEOUT, env: dict[str, str] | None = None
) -> object:
    """Run a CLI call and parse its stdout as JSON, or raise CliError."""
    result = runner(args, timeout=timeout, env=env)
    name = args[0]
    if result.missing:
        raise CliError("missing", f"`{name}` is not on PATH")
    if result.timed_out:
        raise CliError("timeout", f"`{' '.join(args[:3])}` timed out after {timeout}s")
    if result.returncode != 0:
        message = first_line(result.stderr) or f"exit code {result.returncode}"
        raise CliError("failed", message, result.stderr)
    text = result.stdout.strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        raise CliError("badjson", f"`{name}` did not return JSON ({error.msg})") from error


def refused(error: CliError) -> bool:
    """True when the cloud said no (permissions), as opposed to a transport fault."""
    text = (error.stderr or str(error)).lower()
    return any(
        marker in text
        for marker in (
            "accessdenied",
            "access denied",
            "authorizationfailed",
            "not authorized",
            "permission_denied",
            "permission denied",
            "forbidden",
            "unauthorizedoperation",
        )
    )


def unknown_from(error: CliError, id: str, title: str, what: str, fix: str) -> Result:
    """The UNKNOWN result for a read that failed or was refused."""
    kind = "was refused" if refused(error) else "failed"
    return Result(id, title, UNKNOWN, f"{what} {kind}: {error}", fix)


# ---------------------------------------------------------------------------
# HTTP (Google REST calls and the published policy / role files)


@dataclass
class HttpResponse:
    status: int
    body: object  # parsed JSON when the body is JSON, else the text


Http = Callable[..., HttpResponse]


def urllib_http(
    method: str,
    url: str,
    headers: dict[str, str] | None = None,
    body: object | None = None,
    timeout: int = DEFAULT_HTTP_TIMEOUT,
) -> HttpResponse:
    """One HTTPS call. A bearer token lives only in `headers`, in memory."""
    if not url.startswith("https://"):
        raise ValueError("only https URLs are fetched")
    data = None
    sent = dict(headers or {})
    if body is not None:
        data = json.dumps(body).encode()
        sent.setdefault("Content-Type", "application/json")
    request = urllib.request.Request(url, data=data, headers=sent, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
            raw = response.read(MAX_FETCH_BYTES + 1)
            status = response.status
    except urllib.error.HTTPError as error:
        raw = error.read(MAX_FETCH_BYTES + 1)
        status = error.code
    if len(raw) > MAX_FETCH_BYTES:
        raise ValueError("response is larger than expected")
    text = raw.decode("utf-8", "replace")
    try:
        return HttpResponse(status, json.loads(text))
    except json.JSONDecodeError:
        return HttpResponse(status, text)


def load_text_source(location: str, http: Http) -> str:
    """Read a published policy or role file from a local path or an https URL."""
    if location.startswith("https://"):
        response = http("GET", location, timeout=DEFAULT_HTTP_TIMEOUT)
        if response.status != 200:
            raise OSError(f"{location} answered HTTP {response.status}")
        if isinstance(response.body, str):
            return response.body
        return json.dumps(response.body)
    if "://" in location:
        raise OSError("only a path or an https URL is accepted")
    with open(location, encoding="utf-8") as handle:
        text = handle.read(MAX_FETCH_BYTES + 1)
    if len(text) > MAX_FETCH_BYTES:
        raise OSError(f"{location} is larger than expected")
    return text


# ---------------------------------------------------------------------------
# Bounded pagination


def collect_pages(
    fetch: Callable[[str | None], tuple[list, str | None]],
    max_pages: int,
) -> tuple[list, bool]:
    """Read pages until there is no continuation, or `max_pages` have been read.

    The bound counts pages read, not tokens seen, so a service that keeps
    returning a continuation without advancing still stops. The second value is
    True when the cap was hit with more left: the caller must report UNKNOWN,
    never a partial answer.
    """
    items: list = []
    token: str | None = None
    for _ in range(max_pages):
        page, token = fetch(token)
        items.extend(page)
        if not token:
            return items, False
    return items, True


def chunks(items: list, size: int) -> Iterable[list]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


# ---------------------------------------------------------------------------
# Output


def render_human(report: Report) -> str:
    lines = [f"{report.cloud} account check"]
    for key, value in report.target.items():
        if value not in (None, ""):
            lines.append(f"  {key}: {value}")
    lines.append("")
    for result in report.results:
        lines.append(f"[{result.status:<7}] {result.title}  ({result.id})")
        if result.detail:
            lines.append(f"           {result.detail}")
        if result.fix and result.status != PASS:
            lines.append(f"           Fix: {result.fix}")
        if result.commands and result.status != PASS:
            lines.extend(f"             {command}" for command in result.commands)
    counts = report.summary()
    lines.append("")
    lines.append("Summary: " + ", ".join(f"{counts[s]} {s}" for s in STATUSES))
    return "\n".join(lines)


def emit(report: Report, as_json: bool, out: TextIO | None = None) -> int:
    stream = out or sys.stdout
    if as_json:
        stream.write(json.dumps(report.to_dict(), indent=2) + "\n")
    else:
        stream.write(render_human(report) + "\n")
    return report.exit_code()


def positive_int(maximum: int | None = None) -> Callable[[str], int]:
    def parse(value: str) -> int:
        number = int(value)
        if number < 1 or (maximum is not None and number > maximum):
            limit = f" and at most {maximum}" if maximum else ""
            raise ValueError(f"must be at least 1{limit}")
        return number

    return parse
