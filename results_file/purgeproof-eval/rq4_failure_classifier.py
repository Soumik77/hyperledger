import argparse
import json
from pathlib import Path

import pandas as pd


PLATFORM_PATTERNS = [
    "connection refused",
    "econnrefused",
    "unavailable",
    "deadline exceeded",
    "timed out",
    "timeout",
    "network socket disconnected",
    "eof",
    "context canceled",
    "context cancelled",
    "transport is closing",
    "failed to distribute private collection",
    "dissemination",
    "failed to collect enough transaction endorsements",
]

PROTOCOL_PATTERNS = [
    "vpc quorum not met",
    "must be approved before",
    "not yet approved",
    "payloadhash mismatch",
    "already submitted",
    "anti-resurrection",
    "already been finalized as purged",
    "purge already finalized",
    "wrong hash",
    "duplicate vpc",
]


def contains_any(text, patterns):
    text = (text or "").lower()
    return any(p in text for p in patterns)


def classify_negative_row(row):
    """
    Negative-suite logic:
    - If the invalid operation was rejected and state stayed safe, that is an expected protocol rejection.
    - If that did not happen, classify as protocol or platform failure.
    """
    error_text = str(row.get("error", ""))

    rejected_expected = str(row.get("rejected_expected", "")).strip().lower() == "true"
    post_reject_state_ok = str(row.get("post_reject_state_ok", "")).strip().lower() == "true"
    eventual_finalize_success = str(row.get("eventual_finalize_success", "")).strip().lower() == "true"

    if rejected_expected and post_reject_state_ok:
        return "expected_protocol_rejection"

    if contains_any(error_text, PLATFORM_PATTERNS):
        return "platform_failure"

    if (not rejected_expected) or (not post_reject_state_ok) or (not eventual_finalize_success):
        return "protocol_failure"

    return "unknown_failure"


def classify_resilience_row(row):
    """
    Resilience logic:
    - Successful runs are not failures.
    - Existing platform_failure_class takes precedence if present.
    - Otherwise classify from error text.
    """
    success = str(row.get("success", "")).strip().lower() == "true"
    if success:
        return "success"

    platform_failure_class = str(row.get("platform_failure_class", "")).strip().lower()
    error_text = str(row.get("error", ""))

    if platform_failure_class and platform_failure_class not in ["none", "nan"]:
        return "platform_failure"

    if contains_any(error_text, PLATFORM_PATTERNS):
        return "platform_failure"

    if contains_any(error_text, PROTOCOL_PATTERNS):
        return "protocol_failure"

    return "unknown_failure"


def summarize_counts(series):
    return series.value_counts(dropna=False).to_dict()


def main():
    parser = argparse.ArgumentParser(description="Classify RQ4 failures into protocol vs platform causes.")
    parser.add_argument("--negative-csv", default="negative_suite_results.csv")
    parser.add_argument("--resilience-csv", default="journal_resilience_results.csv")
    parser.add_argument("--summary-output", default="rq4_failure_summary.json")
    parser.add_argument("--detail-output", default="rq4_failure_details.csv")
    args = parser.parse_args()

    frames = []

    negative_path = Path(args.negative_csv)
    if negative_path.exists():
        neg = pd.read_csv(negative_path)
        neg["source"] = "negative_suite"
        neg["rq4_class"] = neg.apply(classify_negative_row, axis=1)
        frames.append(neg)

    resilience_path = Path(args.resilience_csv)
    if resilience_path.exists():
        res = pd.read_csv(resilience_path)
        res["source"] = "resilience"
        res["rq4_class"] = res.apply(classify_resilience_row, axis=1)
        frames.append(res)

    if not frames:
        raise SystemExit("No input CSVs found.")

    df = pd.concat(frames, ignore_index=True, sort=False)
    df.to_csv(args.detail_output, index=False)

    overall = summarize_counts(df["rq4_class"])

    by_source = {}
    for source, group in df.groupby("source"):
        by_source[source] = summarize_counts(group["rq4_class"])

    output = {
        "overall_counts": overall,
        "by_source_counts": by_source,
        "interpretation": {
            "expected_protocol_rejection": "Invalid operation was correctly rejected and state remained safe.",
            "protocol_failure": "Unexpected logic/correctness failure in the protocol path.",
            "platform_failure": "Underlying Fabric / network / dissemination / availability problem.",
            "unknown_failure": "Failure did not match the rule set and needs manual inspection.",
            "success": "Run completed successfully and is not counted as a failure.",
        },
    }

    with open(args.summary_output, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2)

    print(json.dumps(output, indent=2))
    print(f"\nSaved detailed row-level output to {args.detail_output}")
    print(f"Saved summary JSON to {args.summary_output}")


if __name__ == "__main__":
    main()
