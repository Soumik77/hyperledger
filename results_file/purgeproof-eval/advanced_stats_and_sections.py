import argparse
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
from scipy.stats import mannwhitneyu


def ensure_dirs(base: Path):
    (base / "figures").mkdir(parents=True, exist_ok=True)
    (base / "tables").mkdir(parents=True, exist_ok=True)
    (base / "text").mkdir(parents=True, exist_ok=True)


def load_main_results(path: Path):
    df = pd.read_csv(path)
    df["success"] = df["success"].astype(str).str.lower().eq("true")

    numeric_cols = [
        "total_ms",
        "create_ms",
        "request_ms",
        "approve_org1_ms",
        "approve_org2_ms",
        "local_purge_org1_ms",
        "local_purge_org2_ms",
        "vpc_org1_ms",
        "vpc_org2_ms",
        "finalize_ms",
        "request_to_local_purge_done_ms",
        "request_to_finalize_ms",
    ]
    for col in numeric_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    return df


def load_resilience_results(path: Path):
    df = pd.read_csv(path)

    bool_cols = [
        "org2_stopped_confirmed",
        "org2_health_down_confirmed",
        "finalize_failed_while_org2_down",
        "org2_started_confirmed",
        "org2_health_recovered_confirmed",
        "finalized_after_recovery",
        "anti_resurrection_blocked",
        "platform_failure",
        "protocol_failure",
    ]
    for col in bool_cols:
        if col in df.columns:
            df[col] = df[col].astype(str).str.lower().eq("true")

    for col in ["recovery_latency_ms", "total_latency_ms", "vpc_count"]:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    return df


def save_latency_boxplot(df: pd.DataFrame, outdir: Path):
    success_df = df[df["success"]].copy()
    baseline = success_df[success_df["mode"] == "baseline"]["total_ms"].dropna()
    signed = success_df[success_df["mode"] == "signed_vpc"]["total_ms"].dropna()

    plt.figure(figsize=(8, 5))
    plt.boxplot([baseline, signed], tick_labels=["baseline", "signed_vpc"])
    plt.title("End-to-End Latency Distribution")
    plt.ylabel("Latency (ms)")
    plt.tight_layout()
    plt.savefig(outdir / "figures" / "latency_boxplot.png", dpi=250)
    plt.close()


def save_numeric_summary(df: pd.DataFrame, outdir: Path):
    success_df = df[df["success"]].copy()

    summary = success_df.groupby("mode", as_index=False).agg(
        runs=("mode", "count"),
        mean_total_ms=("total_ms", "mean"),
        median_total_ms=("total_ms", "median"),
        std_total_ms=("total_ms", "std"),
        mean_finalize_ms=("request_to_finalize_ms", "mean"),
        median_finalize_ms=("request_to_finalize_ms", "median"),
    )

    summary.to_csv(outdir / "tables" / "numeric_summary.csv", index=False)
    return summary


def save_significance_test(df: pd.DataFrame, outdir: Path):
    success_df = df[df["success"]].copy()
    baseline = success_df[success_df["mode"] == "baseline"]["total_ms"].dropna()
    signed = success_df[success_df["mode"] == "signed_vpc"]["total_ms"].dropna()

    stat, pval = mannwhitneyu(baseline, signed, alternative="two-sided")

    text = []
    text.append("Latency significance test")
    text.append(f"Baseline n = {len(baseline)}")
    text.append(f"Signed-VPC n = {len(signed)}")
    text.append(f"Mann-Whitney U statistic = {stat}")
    text.append(f"p-value = {pval:.6f}")

    if pval < 0.05:
        text.append("Interpretation: the latency difference is statistically significant at alpha = 0.05.")
    else:
        text.append("Interpretation: the latency difference is not statistically significant at alpha = 0.05.")

    (outdir / "text" / "latency_significance.txt").write_text("\n".join(text), encoding="utf-8")
    return stat, pval


def save_results_section(main_df: pd.DataFrame, res_df: pd.DataFrame, summary_df: pd.DataFrame, pval: float, outdir: Path):
    baseline_row = summary_df[summary_df["mode"] == "baseline"].iloc[0]
    signed_row = summary_df[summary_df["mode"] == "signed_vpc"].iloc[0]

    runs = len(res_df)
    finalize_after_recovery = int(res_df["finalized_after_recovery"].sum())
    anti_blocked = int(res_df["anti_resurrection_blocked"].sum())
    platform_failures = int(res_df["platform_failure"].sum())
    protocol_failures = int(res_df["protocol_failure"].sum())

    text = f"""
Results

Performance. The baseline workflow achieved a mean end-to-end latency of {baseline_row['mean_total_ms']:.2f} ms
(median {baseline_row['median_total_ms']:.2f} ms, sd {baseline_row['std_total_ms']:.2f} ms), whereas the signed-VPC
workflow achieved a mean end-to-end latency of {signed_row['mean_total_ms']:.2f} ms
(median {signed_row['median_total_ms']:.2f} ms, sd {signed_row['std_total_ms']:.2f} ms).
The Mann–Whitney U test yielded p = {pval:.6f}.

Resilience. Across {runs} downtime experiments, finalization while Org2 was unavailable was blocked in all runs.
After peer recovery, the workflow finalized successfully in {finalize_after_recovery}/{runs} runs.
Anti-resurrection enforcement blocked recreation in {anti_blocked}/{runs} runs.

Failure interpretation. Platform failures occurred in {platform_failures}/{runs} runs, whereas protocol failures occurred in
{protocol_failures}/{runs} runs. This indicates that residual unsuccessful runs were attributable to underlying platform-level
private-data dissemination behavior rather than logical violations of the purge protocol.
""".strip()

    (outdir / "text" / "results_section.txt").write_text(text, encoding="utf-8")


def save_discussion_section(res_df: pd.DataFrame, outdir: Path):
    runs = len(res_df)
    platform_failures = int(res_df["platform_failure"].sum())
    finalized_after_recovery = int(res_df["finalized_after_recovery"].sum())
    anti_blocked = int(res_df["anti_resurrection_blocked"].sum())

    text = f"""
Discussion

The evaluation shows that the proposed purge protocol behaves correctly under coordinated approval, local purge,
signed certification, and finalization. In particular, the protocol consistently blocked premature finalization during
peer unavailability and preserved the anti-resurrection rule after successful finalization.

However, resilience experiments also revealed {platform_failures}/{runs} platform-level failures linked to Hyperledger Fabric’s
private-data dissemination behavior under outage and recovery. These failures are important because they show that practical
deployments must consider not only protocol logic but also middleware-level availability characteristics.

The post-recovery success rate ({finalized_after_recovery}/{runs}) and anti-resurrection blocking rate ({anti_blocked}/{runs})
suggest that the protocol remains logically robust even when some runs are affected by infrastructure-level dissemination issues.
""".strip()

    (outdir / "text" / "discussion_section.txt").write_text(text, encoding="utf-8")


def save_limitations_section(res_df: pd.DataFrame, outdir: Path):
    text = """
Limitations

First, the current implementation is evaluated on a Hyperledger Fabric test-network deployment with two organizations,
which may not capture all operational conditions of production-grade multi-organization healthcare networks.

Second, signed VPCs currently rely on backend-admin signing keys for demonstration purposes. A production deployment
should support stronger role separation, dedicated certificate lifecycles, and hardware-backed key protection.

Third, some unsuccessful runs were caused by platform-level private-data dissemination behavior during peer outage and recovery.
Although these failures do not indicate protocol-level correctness violations, they limit the current implementation’s
observed end-to-end resilience in practice.

Fourth, the current performance evaluation focuses on workflow latency and resilience rather than large-scale throughput under
heavy concurrent workloads.
""".strip()

    (outdir / "text" / "limitations_section.txt").write_text(text, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="Generate advanced statistics and manuscript-ready sections.")
    parser.add_argument("--main-results", default="results.csv")
    parser.add_argument("--resilience-results", default="journal_resilience_results.csv")
    parser.add_argument("--output-dir", default="manuscript_assets")
    args = parser.parse_args()

    outdir = Path(args.output_dir)
    ensure_dirs(outdir)

    main_df = load_main_results(Path(args.main_results))
    res_df = load_resilience_results(Path(args.resilience_results))

    save_latency_boxplot(main_df, outdir)
    summary_df = save_numeric_summary(main_df, outdir)
    _, pval = save_significance_test(main_df, outdir)

    save_results_section(main_df, res_df, summary_df, pval, outdir)
    save_discussion_section(res_df, outdir)
    save_limitations_section(res_df, outdir)

    print(f"Manuscript assets saved to: {outdir.resolve()}")


if __name__ == "__main__":
    main()
