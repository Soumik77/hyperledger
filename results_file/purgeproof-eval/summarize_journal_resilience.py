import argparse
import math

import pandas as pd


def wilson_interval(successes: int, total: int, z: float = 1.96):
    if total == 0:
        return (float("nan"), float("nan"), float("nan"))

    phat = successes / total
    denom = 1 + z**2 / total
    center = (phat + z**2 / (2 * total)) / denom
    margin = (z * math.sqrt((phat * (1 - phat) + z**2 / (4 * total)) / total)) / denom
    return phat, max(0.0, center - margin), min(1.0, center + margin)


def show_rate(df, col: str):
    successes = int(df[col].sum())
    total = len(df)
    rate, lo, hi = wilson_interval(successes, total)
    print(f"{col}: {successes}/{total} = {rate:.3f} (95% CI: {lo:.3f}, {hi:.3f})")


def main():
    parser = argparse.ArgumentParser(description="Summarize journal resilience results.")
    parser.add_argument("--input", default="journal_resilience_results.csv")
    args = parser.parse_args()

    df = pd.read_csv(args.input)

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
        df[col] = df[col].astype(str).str.lower().eq("true")

    for col in ["recovery_latency_ms", "total_latency_ms", "vpc_count"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    print("\n===== JOURNAL RESILIENCE SUMMARY =====")
    print(f"runs: {len(df)}")
    show_rate(df, "org2_stopped_confirmed")
    show_rate(df, "org2_health_down_confirmed")
    show_rate(df, "finalize_failed_while_org2_down")
    show_rate(df, "org2_started_confirmed")
    show_rate(df, "org2_health_recovered_confirmed")
    show_rate(df, "finalized_after_recovery")
    show_rate(df, "anti_resurrection_blocked")
    show_rate(df, "platform_failure")
    show_rate(df, "protocol_failure")

    print(f"avg_recovery_latency_ms: {df['recovery_latency_ms'].mean():.3f}")
    print(f"median_recovery_latency_ms: {df['recovery_latency_ms'].median():.3f}")
    print(f"avg_total_latency_ms: {df['total_latency_ms'].mean():.3f}")
    print(f"median_total_latency_ms: {df['total_latency_ms'].median():.3f}")
    print(f"avg_vpc_count: {df['vpc_count'].mean():.3f}")

    print("\n===== PLATFORM FAILURE CLASSES =====")
    print(df["platform_failure_class"].fillna("none").value_counts())

    print("\n===== FINAL STATUS COUNTS =====")
    print(df["final_status"].fillna("NaN").value_counts())

    failures = df[df["error"].fillna("") != ""]
    if not failures.empty:
        print("\n===== FAILURES =====")
        print(failures[["patient_id", "visit_id", "purge_id", "platform_failure_class", "error"]].to_string(index=False))


if __name__ == "__main__":
    main()
