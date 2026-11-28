"""Go / no-go check before starting or resuming the real run. Makes no API calls.

Usage: python scripts/p4_preflight.py --out runs/a3-main --tag a3-freeze
Exits with status 1 (NO-GO) if any check fails.
"""
import argparse
import sys
from pathlib import Path

ROOT: Path = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from LoreWeaver.harness import load_episodes  # noqa: E402
from LoreWeaver.llm import load_env  # noqa: E402
from LoreWeaver.preflight import (  # noqa: E402
    DEFAULT_DAILY_TOKEN_LIMIT,
    check_api_key,
    check_disk_space,
    check_git_clean,
    check_tag,
    check_tests_pass,
    check_token_budget,
    estimate_remaining_tokens,
)
from LoreWeaver.quality import Finding, failed_findings  # noqa: E402
from LoreWeaver.runplan import find_complete_units, plan_units, read_rows  # noqa: E402


def main() -> None:
    parser: argparse.ArgumentParser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("runs/a3-main"), help="run directory")
    parser.add_argument("--tag", default="a3-freeze", help="tag that HEAD must carry")
    parser.add_argument("--episodes", default="episodes/a3_episodes.yaml")
    parser.add_argument("--systems", nargs="+", default=["S1", "S2", "S3"])
    parser.add_argument("--seeds", nargs="+", type=int, default=[0, 1])
    parser.add_argument("--daily-limit", type=int, default=DEFAULT_DAILY_TOKEN_LIMIT)
    parser.add_argument("--skip-tests", action="store_true", help="skip the test suite")
    arguments: argparse.Namespace = parser.parse_args()

    load_env()
    episodes: list[dict] = load_episodes(arguments.episodes)
    turn_counts: dict[str, int] = {episode["id"]: len(episode["turns"]) for episode in episodes}
    planned = plan_units(arguments.seeds, [episode["id"] for episode in episodes], arguments.systems)
    finished = find_complete_units(read_rows(arguments.out / "turns.jsonl"), turn_counts)
    remaining = [unit for unit in planned if unit not in finished]

    findings: list[Finding] = [
        check_git_clean(ROOT),
        check_tag(ROOT, arguments.tag),
        check_api_key(),
        check_disk_space(ROOT),
        check_token_budget(estimate_remaining_tokens(remaining, turn_counts), arguments.daily_limit),
    ]
    if not arguments.skip_tests:
        findings.append(check_tests_pass([sys.executable, "-m", "pytest", "-q"], ROOT))
    print(f"{len(planned) - len(remaining)} of {len(planned)} units already finished in {arguments.out}")
    for finding in findings:
        status: str = "PASS" if finding.passed else "FAIL"
        print(f"[{status}] {finding.check}: {finding.detail}")
    failed: list[Finding] = failed_findings(findings)
    print("NO-GO" if failed else "GO")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
