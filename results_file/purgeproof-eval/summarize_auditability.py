import argparse
import math
from pathlib import Path

import pandas as pd


def wilson_interval(successes: int, total: int, z: float = 1.96):
    if total == 0:
        return (float("nan"), float("nan"), float("nan"))

    phat = successes / total
    denom = 1 + z**2 / total
    center = (phat + z**2 / (2 * total)) / denom
    margin = (z * math.sqrt((phat * (1 - phat) + z**2 / (4 * total)) / total)) / denom
    return phat, max(0.0, center - margin), min(1.0, center + margin)


def show_rate(df, col):
    successes = int(df[col].sum())
    total = len(df)
    rate, lo, hi = wilson_interval(successes, total)
    print(f"{col}: {successes}/{total} = {rate:.3f} (95% CI: {lo:.3f}, {hi:.3f})")
    return successes, total, rate, lo, hi


def main():
    parser = argparse.ArgumentParser(description="Summarize auditability completeness.")
    parser.add_argument("--input", default="auditability_results.csv")
    parser.add_argument("--summary-output", default="auditability_summary.csv")
    parser.add_argument("--latex-output", default="auditability_table.tex")
    args = parser.parse_args()

    df = pd.read_csv(args.input)

    bool_cols = [
        "workflow_finalized",
        "purge_request_present",
        "purge_request_status_finalized",
        "purge_request_approvals_complete",
        "vpc_records_present",
        "vpc_orgs_complete",
        "vpc_verified_complete",
        "vpc_signature_fields_complete",
        "purge_record_present",
        "purge_record_required_orgs_complete",
        "purge_record_vpc_orgs_complete",
        "public_state_final",
        "audit_complete",
    ]
    for col in bool_cols:
        df[col] = df[col].astype(str).str.lower().eq("true")

    latency_cols = [
        "purge_request_query_ms",
        "vpcs_query_ms",
        "purge_record_query_ms",
        "public_record_query_ms",
        "total_audit_query_ms",
    ]
    for col in latency_cols:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    print("\n===== AUDITABILITY SUMMARY =====")
    print(f"runs: {len(df)}")

    metrics = {}
    for col in bool_cols:
        metrics[col] = show_rate(df, col)

    print(f"avg_purge_request_query_ms: {df['purge_request_query_ms'].mean():.3f}")
    print(f"avg_vpcs_query_ms: {df['vpcs_query_ms'].mean():.3f}")
    print(f"avg_purge_record_query_ms: {df['purge_record_query_ms'].mean():.3f}")
    print(f"avg_public_record_query_ms: {df['public_record_query_ms'].mean():.3f}")
    print(f"avg_total_audit_query_ms: {df['total_audit_query_ms'].mean():.3f}")

    summary_rows = [{
        "runs": len(df),
        "workflow_finalized_rate": metrics["workflow_finalized"][2],
        "purge_request_present_rate": metrics["purge_request_present"][2],
        "purge_request_status_finalized_rate": metrics["purge_request_status_finalized"][2],
        "purge_request_approvals_complete_rate": metrics["purge_request_approvals_complete"][2],
        "vpc_records_present_rate": metrics["vpc_records_present"][2],
        "vpc_orgs_complete_rate": metrics["vpc_orgs_complete"][2],
        "vpc_verified_complete_rate": metrics["vpc_verified_complete"][2],
        "vpc_signature_fields_complete_rate": metrics["vpc_signature_fields_complete"][2],
        "purge_record_present_rate": metrics["purge_record_present"][2],
        "purge_record_required_orgs_complete_rate": metrics["purge_record_required_orgs_complete"][2],
        "purge_record_vpc_orgs_complete_rate": metrics["purge_record_vpc_orgs_complete"][2],
        "public_state_final_rate": metrics["public_state_final"][2],
        "audit_complete_rate": metrics["audit_complete"][2],
        "avg_total_audit_query_ms": df["total_audit_query_ms"].mean(),
    }]
    pd.DataFrame(summary_rows).to_csv(args.summary_output, index=False)

    lines = []
    lines.append(r"\begin{table}[t]")
    lines.append(r"\centering")
    lines.append(r"\caption{Auditability completeness evaluation results.}")
    lines.append(r"\begin{tabular}{lrr}")
    lines.append(r"\hline")
    lines.append(r"Metric & Success / Runs & Rate (\%) \\")
    lines.append(r"\hline")

    selected = [
        "workflow_finalized",
        "purge_request_present",
        "purge_request_approvals_complete",
        "vpc_records_present",
        "vpc_verified_complete",
        "purge_record_present",
        "public_state_final",
        "audit_complete",
    ]
    label_map = {
        "workflow_finalized": "Workflow finalized",
        "purge_request_present": "Purge request present",
        "purge_request_approvals_complete": "Approvals complete",
        "vpc_records_present": "Two VPCs present",
        "vpc_verified_complete": "All VPCs verified",
        "purge_record_present": "Purge record present",
        "public_state_final": "Public state finalized",
        "audit_complete": "Full audit complete",
    }

    for key in selected:
        s, t, r, _, _ = metrics[key]
        lines.append(f"{label_map[key]} & {s}/{t} & {100*r:.1f} \\\\")

    lines.append(r"\hline")
    lines.append(r"\end{tabular}")
    lines.append(r"\end{table}")

    Path(args.latex_output).write_text("\n".join(lines), encoding="utf-8")

    failures = df[df["error"].fillna("") != ""]
    if not failures.empty:
        print("\n===== FAILURES =====")
        print(failures[["run_index", "patient_id", "visit_id", "error"]].to_string(index=False))

    print(f"\nSaved summary CSV to {args.summary_output}")
    print(f"Saved LaTeX table to {args.latex_output}")


if __name__ == "__main__":
    main()
