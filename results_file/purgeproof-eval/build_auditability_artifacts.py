import argparse
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd


def main():
    parser = argparse.ArgumentParser(description="Build auditability paper artifacts.")
    parser.add_argument("--input", default="auditability_results.csv")
    parser.add_argument("--output-dir", default="auditability_artifacts")
    args = parser.parse_args()

    outdir = Path(args.output_dir)
    (outdir / "figures").mkdir(parents=True, exist_ok=True)
    (outdir / "text").mkdir(parents=True, exist_ok=True)

    df = pd.read_csv(args.input)

    bool_cols = [
        "workflow_finalized",
        "purge_request_present",
        "purge_request_approvals_complete",
        "vpc_records_present",
        "vpc_verified_complete",
        "purge_record_present",
        "public_state_final",
        "audit_complete",
    ]
    for col in bool_cols:
        df[col] = df[col].astype(str).str.lower().eq("true")

    df["total_audit_query_ms"] = pd.to_numeric(df["total_audit_query_ms"], errors="coerce")

    metrics = {
        "Workflow finalized": df["workflow_finalized"].mean() * 100,
        "Purge request present": df["purge_request_present"].mean() * 100,
        "Approvals complete": df["purge_request_approvals_complete"].mean() * 100,
        "Two VPCs present": df["vpc_records_present"].mean() * 100,
        "VPCs verified": df["vpc_verified_complete"].mean() * 100,
        "Purge record present": df["purge_record_present"].mean() * 100,
        "Public state final": df["public_state_final"].mean() * 100,
        "Full audit complete": df["audit_complete"].mean() * 100,
    }

    plt.figure(figsize=(10, 5))
    plt.bar(list(metrics.keys()), list(metrics.values()))
    plt.ylabel("Rate (%)")
    plt.title("Auditability Completeness Rates")
    plt.xticks(rotation=25, ha="right")
    plt.tight_layout()
    plt.savefig(outdir / "figures" / "auditability_completeness_rates.png", dpi=250)
    plt.close()

    text = f"""
Auditability Results Section

We evaluated auditability completeness by executing the full purge workflow and then querying all expected
audit artifacts: the purge request, the signed VPC set, the purge record, and the final public record state.
Across {len(df)} runs, the workflow finalized successfully in {int(df["workflow_finalized"].sum())}/{len(df)} runs.
The purge request was present in {int(df["purge_request_present"].sum())}/{len(df)} runs, and complete approval
evidence was present in {int(df["purge_request_approvals_complete"].sum())}/{len(df)} runs. Two VPC records were
present in {int(df["vpc_records_present"].sum())}/{len(df)} runs, with verified signed evidence in
{int(df["vpc_verified_complete"].sum())}/{len(df)} runs. The purge record was present in
{int(df["purge_record_present"].sum())}/{len(df)} runs, and the public record remained in the finalized state
in {int(df["public_state_final"].sum())}/{len(df)} runs. Overall, the complete expected audit trail was observed in
{int(df["audit_complete"].sum())}/{len(df)} runs. The mean total latency for querying the full audit trail was
{df["total_audit_query_ms"].mean():.2f} ms.
""".strip()

    (outdir / "text" / "auditability_results_section.txt").write_text(text, encoding="utf-8")
    print(f"Artifacts saved to {outdir.resolve()}")


if __name__ == "__main__":
    main()
