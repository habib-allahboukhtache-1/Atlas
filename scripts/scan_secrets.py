"""Scan the WHOLE git history for committed secrets (Phase 10, S4).

Streams ``git log --all -p`` (every commit diff, every branch) through
a set of high-precision patterns - provider token shapes, private key
blocks, and long random-looking assignments to secret-named variables.
Reports file/commit matches with the secret masked; exits 1 when
anything is found.

Allowlisted: the documented THROWAWAY e2e tokens in the Playwright
config (they are test values, not secrets - and the allowlist names
them explicitly so the scan cannot hide a real one).

Usage::  python scripts/scan_secrets.py [--max-commits N]
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from dataclasses import dataclass

REPO_ROOT = None  # cwd is the repo; git does the rest

PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("aws-access-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github-token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36,}\b")),
    ("slack-token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("openai-style-key", re.compile(r"\bsk-[A-Za-z0-9]{20,}\b")),
    (
        "secret-assignment",
        re.compile(
            r"(?i)\b(?:api[_-]?key|secret|token|password)\b\s*[:=]\s*[\"']([A-Za-z0-9_\-/+=]{24,})[\"']"
        ),
    ),
)

# Explicit, named exceptions: throwaway values that exist in the repo by
# design (they are not secrets and are overridable in any real setup).
ALLOWLIST = {
    "e2e-operator-token",
    "e2e-viewer-token",
}


@dataclass(frozen=True, slots=True)
class Finding:
    """One match: where, what kind, masked text."""

    commit: str
    location: str
    kind: str
    masked: str


def _mask(text: str) -> str:
    return text[:6] + "..." + text[-4:] if len(text) > 12 else "***"


def scan_diff_stream(stream: str, max_findings: int = 50) -> list[Finding]:
    """Parse `git log -p` text and return findings (pure, testable)."""
    findings: list[Finding] = []
    commit = "?"
    file_name = "?"
    for line in stream.splitlines():
        if line.startswith("commit "):
            commit = line.split()[1][:10]
        elif line.startswith("+++ b/"):
            file_name = line[6:]
        elif line.startswith("+") and not line.startswith("+++"):
            added = line[1:]
            for kind, pattern in PATTERNS:
                for match in pattern.finditer(added):
                    candidate = match.group(1) if match.groups() else match.group(0)
                    if candidate in ALLOWLIST:
                        continue
                    findings.append(
                        Finding(
                            commit=commit,
                            location=file_name,
                            kind=kind,
                            masked=_mask(match.group(0)),
                        )
                    )
                    if len(findings) >= max_findings:
                        return findings
    return findings


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--max-commits", type=int, default=None)
    args = parser.parse_args(argv)

    revision = "HEAD"
    if args.max_commits:
        revision = f"HEAD~{args.max_commits}..HEAD"
    result = subprocess.run(
        ["git", "log", "--all", "-p", "--no-color", revision],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    findings = scan_diff_stream(result.stdout)
    commits_scanned = result.stdout.count("\ncommit ") + result.stdout.startswith("commit ")
    print(
        f"secret scan: {commits_scanned} commit diff(s) scanned "
        f"({'ALL history' if not args.max_commits else revision}), "
        f"{len(findings)} finding(s)"
    )
    for finding in findings:
        print(
            f"  {finding.kind}: {finding.location} ({finding.commit}) -> {finding.masked}",
            file=sys.stderr,
        )
    return 0 if not findings else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
