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


def main():
    parser = argparse.ArgumentParser(description="Summarize full negative-test safety suite.")
    parser.add_argument("--input", default="negative_suite_results.csv")
    parser.add_argument("--summary-output", default="negative_suite_summary.csv")
    parser.add_argument("--latex-output", default="negative_suite_table.tex")
    args = parser.parse_args()

    df = pd.read_csv(args.input)

    for col in ["rejected_expected", "post_reject_state_ok", "eventual_finalize_success"]:
        df[col] = df[col].astype(str).str.lower().eq("true")

    df["rejection_latency_ms"] = pd.to_numeric(df["rejection_latency_ms"], errors="coerce")

    summary_rows = []

    print("\n===== NEGATIVE TEST SUITE SUMMARY =====")
    for case_name, group in df.groupby("case_name"):
        total = len(group)

        rejected = int(group["rejected_expected"].sum())
        rejected_rate, rejected_lo, rejected_hi = wilson_interval(rejected, total)

        state_ok = int(group["post_reject_state_ok"].sum())
        state_rate, state_lo, state_hi = wilson_interval(state_ok, total)

        eventual = int(group["eventual_finalize_success"].sum())
        eventual_rate, eventual_lo, eventual_hi = wilson_interval(eventual, total)

        mean_latency = group["rejection_latency_ms"].mean()
        median_latency = group["rejection_latency_ms"].median()

        print(f"\nCase: {case_name}")
        print(f"  rejection rate: {rejected}/{total} = {rejected_rate:.3f} (95% CI: {rejected_lo:.3f}, {rejected_hi:.3f})")
        print(f"  state integrity rate: {state_ok}/{total} = {state_rate:.3f} (95% CI: {state_lo:.3f}, {state_hi:.3f})")
        print(f"  eventual finalize rate: {eventual}/{total} = {eventual_rate:.3f} (95% CI: {eventual_lo:.3f}, {eventual_hi:.3f})")
        print(f"  mean rejection latency: {mean_latency:.3f} ms")
        print(f"  median rejection latency: {median_latency:.3f} ms")

        summary_rows.append({
            "case_name": case_name,
            "runs": total,
            "rejected_count": rejected,
            "rejected_rate": rejected_rate,
            "state_ok_count": state_ok,
            "state_ok_rate": state_rate,
            "eventual_finalize_count": eventual,
            "eventual_finalize_rate": eventual_rate,
            "mean_rejection_latency_ms": mean_latency,
            "median_rejection_latency_ms": median_latency,
        })

    summary_df = pd.DataFrame(summary_rows)
    summary_df.to_csv(args.summary_output, index=False)

    # Build LaTeX table
    lines = []
    lines.append(r"\begin{table}[t]")
    lines.append(r"\centering")
    lines.append(r"\caption{Negative-test safety evaluation results.}")
    lines.append(r"\begin{tabular}{lrrrr}")
    lines.append(r"\hline")
    lines.append(r"Case & Runs & Reject Rate (\%) & State Safe (\%) & Mean Reject Latency (ms) \\")
    lines.append(r"\hline")

    for _, row in summary_df.iterrows():
        lines.append(
            f"{row['case_name']} & "
            f"{int(row['runs'])} & "
            f"{100*row['rejected_rate']:.1f} & "
            f"{100*row['state_ok_rate']:.1f} & "
            f"{row['mean_rejection_latency_ms']:.2f} \\\\"
        )

    lines.append(r"\hline")
    lines.append(r"\end{tabular}")
    lines.append(r"\end{table}")

    Path(args.latex_output).write_text("\n".join(lines), encoding="utf-8")

    failures = df[df["error"].fillna("") != ""]
    if not failures.empty:
        print("\n===== FAILURES =====")
        print(failures[["case_name", "run_index", "patient_id", "visit_id", "error"]].to_string(index=False))

    print(f"\nSaved summary CSV to {args.summary_output}")
    print(f"Saved LaTeX table to {args.latex_output}")


if __name__ == "__main__":
    main()
