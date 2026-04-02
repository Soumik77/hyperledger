import argparse
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd


def main():
    parser = argparse.ArgumentParser(description="Build anti-resurrection paper artifacts.")
    parser.add_argument("--input", default="anti_resurrection_results.csv")
    parser.add_argument("--output-dir", default="anti_resurrection_artifacts")
    args = parser.parse_args()

    outdir = Path(args.output_dir)
    (outdir / "figures").mkdir(parents=True, exist_ok=True)
    (outdir / "text").mkdir(parents=True, exist_ok=True)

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

    metrics = {
        "Workflow finalized": df["finalized"].mean() * 100,
        "Recreate blocked": df["recreate_blocked"].mean() * 100,
        "Purge record present": df["purge_record_present_after_recreate"].mean() * 100,
        "Final state intact": df["final_state_intact"].mean() * 100,
    }

    plt.figure(figsize=(8, 5))
    plt.bar(list(metrics.keys()), list(metrics.values()))
    plt.ylabel("Rate (%)")
    plt.title("Anti-Resurrection Enforcement Rates")
    plt.xticks(rotation=20, ha="right")
    plt.tight_layout()
    plt.savefig(outdir / "figures" / "anti_resurrection_rates.png", dpi=250)
    plt.close()

    text = f"""
Anti-Resurrection Results Section

We evaluated anti-resurrection enforcement by executing the full purge workflow and then attempting
to recreate the same logical record using the original patientId and visitId. Across {len(df)} runs,
the workflow finalized successfully in {int(df["finalized"].sum())}/{len(df)} runs. The recreate attempt
was blocked in {int(df["recreate_blocked"].sum())}/{len(df)} runs. Furthermore, the purge record remained
present after the blocked recreate attempt in {int(df["purge_record_present_after_recreate"].sum())}/{len(df)} runs,
and the public state remained unchanged with status = PURGED_FINAL and purged = true in
{int(df["final_state_intact"].sum())}/{len(df)} runs. The mean rejection latency for the recreate attempt was
{df["recreate_rejection_ms"].mean():.2f} ms, indicating that anti-resurrection enforcement occurred immediately
at transaction submission time.
""".strip()

    (outdir / "text" / "anti_resurrection_results_section.txt").write_text(text, encoding="utf-8")
    print(f"Artifacts saved to {outdir.resolve()}")


if __name__ == "__main__":
    main()
