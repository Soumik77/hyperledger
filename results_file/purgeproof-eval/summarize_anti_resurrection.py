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
    parser = argparse.ArgumentParser(description="Summarize anti-resurrection evaluation.")
    parser.add_argument("--input", default="anti_resurrection_results.csv")
    parser.add_argument("--summary-output", default="anti_resurrection_summary.csv")
    parser.add_argument("--latex-output", default="anti_resurrection_table.tex")
    args = parser.parse_args()

    df = pd.read_csv(args.input)

    bool_cols = [
        "finalized",
        "recreate_blocked",
        "purge_record_present_after_recreate",
        "final_state_intact",
    ]
    for col in bool_cols:
        df[col] = df[col].astype(str).str.lower().eq("true")

    df["recreate_rejection_ms"] = pd.to_numeric(df["recreate_rejection_ms"], errors="coerce")

    print("\n===== ANTI-RESURRECTION SUMMARY =====")
    print(f"runs: {len(df)}")

    finalized = show_rate(df, "finalized")
    blocked = show_rate(df, "recreate_blocked")
    purge_record = show_rate(df, "purge_record_present_after_recreate")
    state_intact = show_rate(df, "final_state_intact")

    mean_latency = df["recreate_rejection_ms"].mean()
    median_latency = df["recreate_rejection_ms"].median()
    print(f"avg_recreate_rejection_ms: {mean_latency:.3f}")
    print(f"median_recreate_rejection_ms: {median_latency:.3f}")

    summary_rows = [{
        "runs": len(df),
        "finalized_count": finalized[0],
        "finalized_rate": finalized[2],
        "recreate_blocked_count": blocked[0],
        "recreate_blocked_rate": blocked[2],
        "purge_record_present_count": purge_record[0],
        "purge_record_present_rate": purge_record[2],
        "final_state_intact_count": state_intact[0],
        "final_state_intact_rate": state_intact[2],
        "mean_recreate_rejection_ms": mean_latency,
        "median_recreate_rejection_ms": median_latency,
    }]

    pd.DataFrame(summary_rows).to_csv(args.summary_output, index=False)

    lines = []
    lines.append(r"\begin{table}[t]")
    lines.append(r"\centering")
    lines.append(r"\caption{Anti-resurrection enforcement results.}")
    lines.append(r"\begin{tabular}{lrr}")
    lines.append(r"\hline")
    lines.append(r"Metric & Success / Runs & Rate (\%) \\")
    lines.append(r"\hline")
    lines.append(f"Workflow finalized & {finalized[0]}/{finalized[1]} & {100*finalized[2]:.1f} \\\\")
    lines.append(f"Recreate blocked & {blocked[0]}/{blocked[1]} & {100*blocked[2]:.1f} \\\\")
    lines.append(f"Purge record still present & {purge_record[0]}/{purge_record[1]} & {100*purge_record[2]:.1f} \\\\")
    lines.append(f"Final public state intact & {state_intact[0]}/{state_intact[1]} & {100*state_intact[2]:.1f} \\\\")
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
