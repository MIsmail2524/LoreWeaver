"""Checks to run before starting or resuming the real run. None of them call the API."""
from __future__ import annotations

import math
import os
import shutil
import subprocess
from pathlib import Path

from .llm import resolve_provider
from .quality import Finding
from .runplan import RunUnit

# Rough tokens per turn, from the verification runs on e01, e02 and e05. S3 includes regenerations.
# Long episodes cost more per turn because the chat history grows, so treat these as estimates.
ESTIMATED_TOKENS_PER_TURN: dict[str, int] = {"S1": 1100, "S2": 1400, "S3": 1800}
SAFETY_MARGIN: float = 1.3
DEFAULT_DAILY_TOKEN_LIMIT: int = 200_000


def run_command(command: list[str], directory: Path) -> subprocess.CompletedProcess:
    return subprocess.run(command, cwd=directory, capture_output=True, text=True)


def check_git_clean(directory: Path) -> Finding:
    """No uncommitted changes to tracked files."""
    result: subprocess.CompletedProcess = run_command(
        ["git", "status", "--porcelain", "--untracked-files=no"], directory)
    if result.returncode != 0:
        return Finding("git tree", False, f"git failed: {result.stderr.strip()}")
    changed: list[str] = result.stdout.splitlines()
    if changed:
        return Finding("git tree", False, f"{len(changed)} tracked files changed; first: {changed[:3]}")
    return Finding("git tree", True, "no uncommitted changes to tracked files")


def check_tag(directory: Path, tag: str) -> Finding:
    """The checked-out commit carries the freeze tag."""
    result: subprocess.CompletedProcess = run_command(["git", "tag", "--points-at", "HEAD"], directory)
    tags: list[str] = result.stdout.split()
    if tag in tags:
        return Finding("freeze tag", True, f"HEAD is tagged {tag}")
    return Finding("freeze tag", False, f"HEAD is not tagged {tag}; tags on HEAD: {tags or 'none'}")


def check_tests_pass(command: list[str], directory: Path) -> Finding:
    result: subprocess.CompletedProcess = run_command(command, directory)
    last_line: str = (result.stdout.strip().splitlines() or ["no output"])[-1]
    return Finding("tests", result.returncode == 0, last_line)


def check_api_key(environment: dict[str, str] | None = None) -> Finding:
    """The chosen provider's key is set. The value itself is never printed."""
    values: dict[str, str] = dict(os.environ) if environment is None else environment
    try:
        provider = resolve_provider(values.get("LW_PROVIDER"))
    except ValueError as error:
        return Finding("api key", False, str(error))
    variable: str = provider.key_variable
    if values.get(variable):
        model: str = values.get("LW_MODEL") or f"{provider.default_model} (default)"
        return Finding("api key", True, f"{variable} is set; provider {provider.name}, model {model}")
    return Finding("api key", False, f"{variable} is missing for provider {provider.name}; put it in .env")


def check_disk_space(directory: Path, minimum_megabytes: int = 200) -> Finding:
    free_megabytes: int = shutil.disk_usage(directory).free // (1024 * 1024)
    return Finding("disk space", free_megabytes >= minimum_megabytes,
                   f"{free_megabytes} MB free, {minimum_megabytes} MB needed")


def estimate_remaining_tokens(remaining_units: list[RunUnit], turn_counts: dict[str, int]) -> int:
    """Estimated tokens for the units still to run, including the safety margin."""
    tokens: float = sum(
        turn_counts[unit.episode_identifier] * ESTIMATED_TOKENS_PER_TURN[unit.system]
        for unit in remaining_units
    )
    return math.ceil(tokens * SAFETY_MARGIN)


def check_token_budget(estimated_tokens: int, daily_limit: int = DEFAULT_DAILY_TOKEN_LIMIT) -> Finding:
    """Informational: how many days of quota the remaining units need. Always passes."""
    days: int = math.ceil(estimated_tokens / daily_limit) if estimated_tokens else 0
    return Finding(
        "token budget (info)", True,
        f"about {estimated_tokens} tokens left to run, {days} day(s) at {daily_limit} tokens per day")
