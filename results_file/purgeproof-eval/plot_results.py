import argparse
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd


def as_numeric(df, cols):
    for col in cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    return df


def save_total_latency_chart(df, output_dir: Path):
    summary = df.groupby("mode", as_index=False)["total_ms"].mean()

    plt.figure(figsize=(7, 5))
    plt.bar(summary["mode"], summary["total_ms"])
    plt.title("Average end-to-end latency by mode")
    plt.xlabel("Mode")
    plt.ylabel("Latency (ms)")
    plt.tight_layout()
    plt.savefig(output_dir / "avg_total_latency_by_mode.png", dpi=200)
    plt.close()


def save_phase_chart(df, output_dir: Path):
    phase_cols = [
        "create_ms",
        "request_ms",
        "approve_org1_ms",
        "approve_org2_ms",
        "local_purge_org1_ms",
        "local_purge_org2_ms",
        "vpc_org1_ms",
        "vpc_org2_ms",
        "finalize_ms",
    ]

    melted = (
        df.groupby("mode", as_index=False)[phase_cols]
        .mean()
        .melt(id_vars="mode", var_name="phase", value_name="avg_ms")
    )
    melted = melted.dropna(subset=["avg_ms"])

    plt.figure(figsize=(12, 6))
    for mode in melted["mode"].unique():
        subset = melted[melted["mode"] == mode]
        plt.plot(subset["phase"], subset["avg_ms"], marker="o", label=mode)

    plt.title("Average phase latency by mode")
    plt.xlabel("Phase")
    plt.ylabel("Latency (ms)")
    plt.xticks(rotation=45, ha="right")
    plt.legend()
    plt.tight_layout()
    plt.savefig(output_dir / "avg_phase_latency_by_mode.png", dpi=200)
    plt.close()


def save_success_chart(df, output_dir: Path):
    summary = df.groupby("mode", as_index=False)["success"].mean()
    summary["success_pct"] = summary["success"] * 100

    plt.figure(figsize=(7, 5))
    plt.bar(summary["mode"], summary["success_pct"])
    plt.title("Success rate by mode")
    plt.xlabel("Mode")
    plt.ylabel("Success (%)")
    plt.tight_layout()
    plt.savefig(output_dir / "success_rate_by_mode.png", dpi=200)
    plt.close()


def main():
    parser = argparse.ArgumentParser(description="Plot PurgeProof evaluation results.")
    parser.add_argument("--input", default="results.csv")
    parser.add_argument("--output-dir", default="plots")
    args = parser.parse_args()

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    df = pd.read_csv(args.input)
    df["success"] = df["success"].astype(str).str.lower().eq("true")
    df = df[df["success"]].copy()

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
    df = as_numeric(df, numeric_cols)

    save_total_latency_chart(df, output_dir)
    save_phase_chart(df, output_dir)
    save_success_chart(df, output_dir)

    print(f"Plots saved to {output_dir.resolve()}")


if __name__ == "__main__":
    main()
