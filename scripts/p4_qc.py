"""Quality-check a finished run before analysing it. No API calls.

Checks the manifest, turn counts, single model and prompt version, probe results,
ground truth, and that re-scoring the stored proposals gives the stored scores.
Exits with status 1 if any check fails.
Usage: python scripts/p4_qc.py runs/a3-main [--episodes episodes/a3_episodes.yaml]
"""
import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rescore import rescore  # noqa: E402

from LoreWeaver.harness import load_episodes  # noqa: E402
from LoreWeaver.quality import (  # noqa: E402
    Finding,
    check_clean_code,
    check_ground_truth,
    check_manifest_complete,
    check_probe_results,
    check_rescored_matches,
    check_single_configuration,
    check_turn_counts,
    failed_findings,
    report_failures,
)
from LoreWeaver.runplan import read_rows  # noqa: E402


def main() -> None:
    parser: argparse.ArgumentParser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_directory", type=Path)
    parser.add_argument("--episodes", default="episodes/a3_episodes.yaml")
    arguments: argparse.Namespace = parser.parse_args()

    manifest: dict[str, Any] = json.loads((arguments.run_directory / "config.json").read_text())
    rows: list[dict[str, Any]] = read_rows(arguments.run_directory / "turns.jsonl")
    calls: list[dict[str, Any]] = read_rows(arguments.run_directory / "calls.jsonl")
    episodes: list[dict[str, Any]] = [
        episode for episode in load_episodes(arguments.episodes) if episode["id"] in manifest["episodes"]
    ]
    rescored_rows: list[dict[str, Any]] = rescore(rows, episodes, manifest["world"])

    findings: list[Finding] = [
        check_manifest_complete(manifest),
        check_turn_counts(rows, episodes, manifest["systems"], manifest["seeds"]),
        check_single_configuration(manifest, calls),
        check_clean_code(manifest),
        check_probe_results(rows, episodes),
        check_ground_truth(rows),
        check_rescored_matches(rows, rescored_rows),
        report_failures(rows, manifest["systems"]),
    ]
    for finding in findings:
        status: str = "PASS" if finding.passed else "FAIL"
        print(f"[{status}] {finding.check}: {finding.detail}")
    failed: list[Finding] = failed_findings(findings)
    print(f"\n{len(findings) - len(failed)} of {len(findings)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
