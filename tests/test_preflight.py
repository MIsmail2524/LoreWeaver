"""Tests for the pre-run checks and the p4_preflight script."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from LoreWeaver.preflight import (
    ESTIMATED_TOKENS_PER_TURN,
    SAFETY_MARGIN,
    check_api_key,
    check_disk_space,
    check_git_clean,
    check_tag,
    check_tests_pass,
    check_token_budget,
    estimate_remaining_tokens,
)
from LoreWeaver.runplan import RunUnit

ROOT: Path = Path(__file__).resolve().parents[1]


def git(directory: Path, *arguments: str) -> None:
    subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *arguments],
                   cwd=directory, check=True, capture_output=True)


def make_repository(directory: Path) -> Path:
    git(directory, "init", "-q")
    (directory / "tracked.txt").write_text("first")
    git(directory, "add", "tracked.txt")
    git(directory, "commit", "-q", "-m", "first")
    return directory


def test_clean_tree_passes_and_edited_tracked_file_fails(tmp_path: Path) -> None:
    make_repository(tmp_path)
    assert check_git_clean(tmp_path).passed
    (tmp_path / "untracked.txt").write_text("ignored by the check")
    assert check_git_clean(tmp_path).passed
    (tmp_path / "tracked.txt").write_text("changed")
    assert not check_git_clean(tmp_path).passed


def test_git_failure_outside_a_repository_is_reported(tmp_path: Path) -> None:
    assert not check_git_clean(tmp_path).passed


def test_tag_must_be_on_the_checked_out_commit(tmp_path: Path) -> None:
    make_repository(tmp_path)
    assert not check_tag(tmp_path, "a3-freeze").passed
    git(tmp_path, "tag", "a3-freeze")
    assert check_tag(tmp_path, "a3-freeze").passed
    (tmp_path / "tracked.txt").write_text("second")
    git(tmp_path, "commit", "-q", "-am", "second")
    assert not check_tag(tmp_path, "a3-freeze").passed


def test_test_command_result_decides_the_check(tmp_path: Path) -> None:
    assert check_tests_pass([sys.executable, "-c", "print('all good')"], tmp_path).passed
    failing = check_tests_pass([sys.executable, "-c", "import sys; print('1 failed'); sys.exit(1)"], tmp_path)
    assert not failing.passed and failing.detail == "1 failed"


def test_api_key_is_never_printed() -> None:
    finding = check_api_key({"GROQ_API_KEY": "secret-value", "LW_MODEL": "openai/gpt-oss-120b"})
    assert finding.passed and "secret-value" not in finding.detail and "gpt-oss-120b" in finding.detail
    assert not check_api_key({}).passed
    assert not check_api_key({"GROQ_API_KEY": ""}).passed


def test_disk_space_check_uses_the_requested_minimum(tmp_path: Path) -> None:
    assert check_disk_space(tmp_path, minimum_megabytes=1).passed
    assert not check_disk_space(tmp_path, minimum_megabytes=10 ** 12).passed


def test_remaining_tokens_include_the_safety_margin() -> None:
    units: list[RunUnit] = [RunUnit(0, "e01", "S1"), RunUnit(0, "e01", "S3")]
    expected: float = 7 * (ESTIMATED_TOKENS_PER_TURN["S1"] + ESTIMATED_TOKENS_PER_TURN["S3"]) * SAFETY_MARGIN
    assert abs(estimate_remaining_tokens(units, {"e01": 7}) - expected) <= 1
    assert estimate_remaining_tokens([], {"e01": 7}) == 0


def test_token_budget_reports_days_and_always_passes() -> None:
    assert "3 day(s)" in check_token_budget(450_000, daily_limit=200_000).detail
    assert "0 day(s)" in check_token_budget(0).detail
    assert check_token_budget(10 ** 9).passed


def test_script_says_no_go_when_a_check_fails() -> None:
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "p4_preflight.py"), "--skip-tests",
         "--tag", "tag-that-does-not-exist", "--out", "does-not-exist"],
        capture_output=True, text=True, cwd=ROOT)
    assert result.returncode == 1
    assert "0 of 60 units already finished" in result.stdout
    assert "[FAIL] freeze tag" in result.stdout
    assert "NO-GO" in result.stdout
