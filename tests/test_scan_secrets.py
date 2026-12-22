"""Secret-scanner unit tests (Phase 10, S4)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from scan_secrets import scan_diff_stream  # type: ignore[import-not-found]

FAKE_DIFF = """\
commit abcdef1234567890
+++ b/src/config.py
+API_KEY = "sk-abcdefghijklmnopqrstuvwxyz1234"
+aws = "AKIAIOSFODNN7EXAMPLE"
+normal = "just a regular line"
commit 0987654321abcdef
+++ b/frontend/playwright.config.ts
+  ATLAS_API__ADMIN_TOKEN: "e2e-operator-token",
"""


def test_finds_provider_keys_and_masks_them() -> None:
    findings = scan_diff_stream(FAKE_DIFF)
    kinds = {finding.kind for finding in findings}
    assert "aws-access-key" in kinds
    assert "openai-style-key" in kinds
    for finding in findings:
        assert "..." in finding.masked or finding.masked == "***"
        assert "IOSFODNN" not in finding.masked  # middle is masked


def test_allowlisted_throwaway_tokens_do_not_match() -> None:
    findings = scan_diff_stream(FAKE_DIFF)
    assert all("e2e-operator-token" not in finding.masked for finding in findings)


def test_clean_diff_has_no_findings() -> None:
    diff = "commit x\n+++ b/a.py\n+print('hello')\n"
    assert scan_diff_stream(diff) == []


def test_removed_lines_are_ignored() -> None:
    # A deleted secret still exists in history -- but the scanner reports
    # ADDED lines; deletion of a previously committed key is caught at
    # the commit that added it.
    diff = "commit x\n+++ b/a.py\n-AKIAIOSFODNN7EXAMPLE\n"
    assert scan_diff_stream(diff) == []
