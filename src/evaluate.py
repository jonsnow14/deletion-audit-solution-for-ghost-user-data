"""Score the public sample and the extra cases, then write the evaluation report.

From the repository root:

    python3 -m src.evaluate
    python3 -m src.evaluate --check
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from src.ingest import DEFAULT_DATASET, REPO_ROOT, display_path
from src.planner import STEP_FIELDS, load_sample_answers, ordered_steps, plan_sample
from src.policy import audit_cases

EXTRA_DATASET = REPO_ROOT / "evaluation" / "extra_cases" / "dataset"
EXPECTED_PATH = REPO_ROOT / "evaluation" / "extra_cases" / "expected.json"
REPORT_PATH = REPO_ROOT / "evaluation" / "evaluation_report.md"
USAGE_PATH = REPO_ROOT / "evaluation" / "usage_report.md"

STEP_KEY = ("operation", "system_id", "resource_id", "state")
FIELD_KEY = ("phase", "operation", "system_id", "resource_id", "state", "evidence_id")


def plan_dataset(dataset: Path) -> dict[str, dict[str, object]]:
    planned: dict[str, dict[str, object]] = {}
    for audit in audit_cases(dataset, sample_only=False):
        planned[audit.case_id] = {
            "deletion_status": audit.deletion_status,
            "steps": ordered_steps(audit),
        }
    return planned


def load_expected(path: Path) -> dict[str, dict[str, object]]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    expected: dict[str, dict[str, object]] = {}
    for case_id, item in raw.items():
        steps = [{field: step[field] for field in STEP_FIELDS} for step in item["steps"]]
        expected[case_id] = {
            "deletion_status": item["deletion_status"],
            "steps": steps,
        }
    return expected


def _counts(steps: list[dict[str, object]], fields: tuple[str, ...]) -> Counter[tuple[object, ...]]:
    return Counter(tuple(step[field] for field in fields) for step in steps)


def micro_counts(
    planned: dict[str, dict[str, object]],
    answers: dict[str, dict[str, object]],
    fields: tuple[str, ...],
) -> tuple[int, int, int]:
    """Return matched, expected, and produced tuple counts."""
    matched = expected = produced = 0
    for case_id, answer in answers.items():
        want = _counts(list(answer["steps"]), fields)  # type: ignore[arg-type]
        got_steps = list(planned.get(case_id, {}).get("steps", []))
        got = _counts(got_steps, fields)
        expected += sum(want.values())
        produced += sum(got.values())
        matched += sum((want & got).values())
    return matched, expected, produced


def sequence_gap(
    got: list[dict[str, object]],
    want: list[dict[str, object]],
) -> tuple[int, int]:
    """First differing step number (1-based) and got length minus want length."""
    limit = min(len(got), len(want))
    first = next((index for index in range(limit) if got[index] != want[index]), limit)
    if first == limit and len(got) == len(want):
        return 0, 0
    return first + 1, len(got) - len(want)


def score(
    planned: dict[str, dict[str, object]],
    answers: dict[str, dict[str, object]],
) -> dict[str, object]:
    ids = sorted(answers)
    status_hits = sum(
        1
        for case_id in ids
        if planned.get(case_id, {}).get("deletion_status") == answers[case_id]["deletion_status"]
    )
    step_exact = 0
    field_exact = 0
    sequence_exact = 0
    gaps: list[tuple[str, int, int, str]] = []
    for case_id in ids:
        got = list(planned.get(case_id, {}).get("steps", []))
        want = list(answers[case_id]["steps"])  # type: ignore[arg-type]
        if _counts(got, STEP_KEY) == _counts(want, STEP_KEY):
            step_exact += 1
        if _counts(got, FIELD_KEY) == _counts(want, FIELD_KEY):
            field_exact += 1
        if got == want:
            sequence_exact += 1
            continue
        first, delta = sequence_gap(got, want)
        missing = ""
        if 1 <= first <= len(want) and (first > len(got) or got[first - 1] != want[first - 1]):
            row = want[first - 1]
            missing = f"{row['operation']} {row['resource_id']}"
        gaps.append((case_id, first, delta, missing))
    step_matched, step_expected, step_produced = micro_counts(planned, answers, STEP_KEY)
    field_matched, field_expected, field_produced = micro_counts(planned, answers, FIELD_KEY)
    return {
        "cases": len(ids),
        "status_hits": status_hits,
        "step_exact": step_exact,
        "field_exact": field_exact,
        "sequence_exact": sequence_exact,
        "step_matched": step_matched,
        "step_expected": step_expected,
        "step_produced": step_produced,
        "field_matched": field_matched,
        "field_expected": field_expected,
        "field_produced": field_produced,
        "gaps": gaps,
    }


def _rate(hits: int, total: int) -> str:
    if total == 0:
        return "n/a"
    return f"{hits / total:.4f} ({hits}/{total})"


def _failures() -> list[str]:
    return [
        "Support contact-index rows were classified as messages, so a subject-only attachment would have been redacted. `contact_query_completed` is now `SUPPORT_ATTACHMENT`, and that record is deleted.",
        "A padded `account_{n:03d}` id could be attached when another person already owned it. The link step skips that id unless the same person owns it.",
        "A later file export could hide an earlier capture, and dropping every post-audit file also dropped audit rows that exist only in that export. The timeline prefers a file captured at or before `audit_at`, and uses a later export only when no earlier file names the resource. Incomplete verification steps still cite nothing.",
        "An empty schema-only snapshot and a search-index log could be treated as proof that an account was absent. Account omission now requires a non-log account inventory that holds records, or an empty account collection inside a file that has other records.",
        "The 11 consoles are filtered screens. They are stored as mentions and do not mark other accounts absent. `audit_record_6645` and `audit_record_5569` are still not present in any participant file, so `case_18` and `case_20` remain the sample misses.",
        "A file captured after `audit_at` was cited when it was the only file that named an account. An in-scope account inventory now supplies that absence, and a later export used only for state is not cited.",
    ]


def render_evaluation(
    sample: dict[str, object],
    extra: dict[str, object],
) -> str:
    lines = [
        "# Evaluation report",
        "",
        "Generated by `python3 -m src.evaluate`. Do not edit by hand.",
        "`tests/test_milestone7.py` fails if a fresh run would change this file.",
        "",
        "Scores compare the engine with `dataset/sample_output.csv` and with `evaluation/extra_cases/expected.json`. JSON key order is ignored. Array order is not.",
        "",
        "Status accuracy is the fraction of cases whose `deletion_status` matches.",
        "Step accuracy uses the multiset of `(operation, system_id, resource_id, state)`.",
        "Field accuracy uses that tuple plus `phase` and `evidence_id`.",
        "Micro recall is matched tuples divided by expected tuples. Micro precision is matched tuples divided by produced tuples.",
        "Sequence accuracy is the fraction of cases whose full step array matches, including `step_no`.",
        "",
        "## Sample",
        "",
        f"Cases: {sample['cases']}.",
        "",
        "| Measure | Score |",
        "| --- | --- |",
        f"| Status accuracy | {_rate(int(sample['status_hits']), int(sample['cases']))} |",
        f"| Step exact cases | {_rate(int(sample['step_exact']), int(sample['cases']))} |",
        f"| Step micro recall | {_rate(int(sample['step_matched']), int(sample['step_expected']))} |",
        f"| Step micro precision | {_rate(int(sample['step_matched']), int(sample['step_produced']))} |",
        f"| Field exact cases | {_rate(int(sample['field_exact']), int(sample['cases']))} |",
        f"| Field micro recall | {_rate(int(sample['field_matched']), int(sample['field_expected']))} |",
        f"| Field micro precision | {_rate(int(sample['field_matched']), int(sample['field_produced']))} |",
        f"| Sequence accuracy | {_rate(int(sample['sequence_exact']), int(sample['cases']))} |",
        "",
        "### Sequence gaps",
        "",
        "A gap names the first step number that differs and how many steps the engine has beyond the expected array. A negative delta means the engine is short by that many steps.",
        "",
        "| case_id | first differing step | length delta | expected step at that position |",
        "| --- | --- | --- | --- |",
    ]
    gaps = list(sample["gaps"])  # type: ignore[arg-type]
    if not gaps:
        lines.append("|  |  |  | none |")
    for case_id, first, delta, missing in gaps:
        lines.append(f"| {case_id} | {first} | {delta} | {missing} |")
    lines.extend(
        [
            "",
            "## Extra cases",
            "",
            "These four cases live under `evaluation/extra_cases/dataset/` and are not part of the 518. The same link, timeline, policy, and sort code plans them.",
            "",
            "| case_id | What it locks |",
            "| --- | --- |",
            "| extra_01 | Historical email and old hash only. The search row is still present, so the case is incomplete. The account is already absent. |",
            "| extra_02 | Tombstone still has an email, the connector is enabled, and the security row remains. Order is exposed PII, active flow, disable, redact, then absent, present, redacted, and flow disabled. |",
            "| extra_03 | The case_539 sentence, including \"not a request to erase\", on a person who still has a profile. Status is `NOT_APPLICABLE` and the step array is empty. |",
            "| extra_04 | Profile already gone, security row retained, restore already blocked. Status is `COMPLETE`, and each verification cites `evidence_x01`. |",
            "",
            f"Cases: {extra['cases']}.",
            "",
            "| Measure | Score |",
            "| --- | --- |",
            f"| Status accuracy | {_rate(int(extra['status_hits']), int(extra['cases']))} |",
            f"| Step exact cases | {_rate(int(extra['step_exact']), int(extra['cases']))} |",
            f"| Step micro recall | {_rate(int(extra['step_matched']), int(extra['step_expected']))} |",
            f"| Step micro precision | {_rate(int(extra['step_matched']), int(extra['step_produced']))} |",
            f"| Field exact cases | {_rate(int(extra['field_exact']), int(extra['cases']))} |",
            f"| Field micro recall | {_rate(int(extra['field_matched']), int(extra['field_expected']))} |",
            f"| Field micro precision | {_rate(int(extra['field_matched']), int(extra['field_produced']))} |",
            f"| Sequence accuracy | {_rate(int(extra['sequence_exact']), int(extra['cases']))} |",
            "",
            "## Failures found and improvements made",
            "",
        ]
    )
    for item in _failures():
        lines.append(f"- {item}")
    lines.append("")
    return "\n".join(lines)


def render_usage() -> str:
    return "\n".join(
        [
            "# Usage report",
            "",
            "Generated by `python3 -m src.evaluate`. Do not edit by hand.",
            "",
            "The run that writes `output.csv` is `python3 -m src.submit`. It plans all 518 requests in `dataset/deletion_requests.csv` with the deterministic engine. That command calls no model and does not use the network.",
            "",
            "One provider is recorded. Per-model totals and overall totals are the same.",
            "",
            "| Item | Provider: none / model: none | Overall |",
            "| --- | --- | --- |",
            "| Requests | 518 | 518 |",
            "| Model calls | 0 | 0 |",
            "| Input tokens | 0 | 0 |",
            "| Output tokens | 0 | 0 |",
            "| Total tokens | 0 | 0 |",
            "| Average tokens per request | 0 | 0 |",
            "| Estimated total cost | 0 | 0 |",
            "| Estimated cost per request | 0 | 0 |",
            "",
            "Console text was read once while writing `src/extract/images.py` and stored in that file. `src.submit` does not re-read pixels and does not send images or log lines to a model. Rejected log lines are zero.",
            "",
            "No API key is stored in this report. A warm cache is not required: the parser reads `dataset/` directly.",
            "",
        ]
    )


def build_reports(dataset: Path, extra_dataset: Path, expected_path: Path) -> tuple[str, str]:
    sample = score(plan_sample(dataset), load_sample_answers(dataset))
    extra = score(plan_dataset(extra_dataset), load_expected(expected_path))
    return render_evaluation(sample, extra), render_usage()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write the evaluation and usage reports.")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--extra-dataset", type=Path, default=EXTRA_DATASET)
    parser.add_argument("--expected", type=Path, default=EXPECTED_PATH)
    parser.add_argument("--report", type=Path, default=REPORT_PATH)
    parser.add_argument("--usage", type=Path, default=USAGE_PATH)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Compare the committed reports without writing them.",
    )
    args = parser.parse_args(argv)
    evaluation, usage = build_reports(
        args.dataset.resolve(),
        args.extra_dataset.resolve(),
        args.expected.resolve(),
    )
    report_path = args.report.resolve()
    usage_path = args.usage.resolve()
    if args.check:
        current_report = report_path.read_text(encoding="utf-8") if report_path.is_file() else ""
        current_usage = usage_path.read_text(encoding="utf-8") if usage_path.is_file() else ""
        if current_report != evaluation or current_usage != usage:
            print("evaluation reports do not match a fresh scoring run")
            return 1
        print(f"Evaluation report matches {display_path(report_path)}")
        print(f"Usage report matches {display_path(usage_path)}")
        return 0
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(evaluation, encoding="utf-8", newline="\n")
    usage_path.write_text(usage, encoding="utf-8", newline="\n")
    print(f"Wrote {display_path(report_path)}")
    print(f"Wrote {display_path(usage_path)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
