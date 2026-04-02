import argparse
import csv
import json
import shlex
import subprocess
import threading
import time
from pathlib import Path


def run_capture(cmd):
    return subprocess.run(cmd, shell=True, text=True, capture_output=True)


def discover_chaincode_containers(keyword="purgeproof"):
    result = run_capture('docker ps --format "{{.Names}}"')
    if result.returncode != 0:
        return []
    names = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    return [name for name in names if keyword.lower() in name.lower()]


def parse_percent(s):
    s = (s or "").strip().replace("%", "")
    try:
        return float(s)
    except Exception:
        return 0.0


def parse_mem_to_mib(mem_str):
    """
    Example input: '12.34MiB / 15.56GiB'
    We only parse the left side (current usage).
    """
    try:
        used = mem_str.split("/")[0].strip()
        value = "".join(ch for ch in used if ch.isdigit() or ch == ".")
        unit = "".join(ch for ch in used if ch.isalpha())
        value = float(value)

        unit_map = {
            "B": 1 / (1024 * 1024),
            "KiB": 1 / 1024,
            "MiB": 1,
            "GiB": 1024,
            "TiB": 1024 * 1024,
            "kB": 1 / 1024,
            "MB": 1,
            "GB": 1024,
            "TB": 1024 * 1024,
        }
        return value * unit_map.get(unit, 0.0)
    except Exception:
        return 0.0


def get_docker_stats(containers):
    if not containers:
        return {"cpu_total_pct": 0.0, "mem_total_mib": 0.0, "rows": []}

    quoted = " ".join(shlex.quote(c) for c in containers)
    cmd = f'docker stats --no-stream --format "{{{{json .}}}}" {quoted}'
    result = run_capture(cmd)

    if result.returncode != 0:
        return {"cpu_total_pct": 0.0, "mem_total_mib": 0.0, "rows": []}

    rows = []
    cpu_total = 0.0
    mem_total = 0.0

    for line in result.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            cpu = parse_percent(obj.get("CPUPerc", "0%"))
            mem = parse_mem_to_mib(obj.get("MemUsage", "0MiB / 0GiB"))
            cpu_total += cpu
            mem_total += mem
            rows.append({
                "container": obj.get("Name", ""),
                "cpu_pct": cpu,
                "mem_mib": mem,
            })
        except Exception:
            continue

    return {
        "cpu_total_pct": cpu_total,
        "mem_total_mib": mem_total,
        "rows": rows,
    }


def count_completed_runs(csv_path):
    csv_path = Path(csv_path)
    if not csv_path.exists():
        return 0

    with csv_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    if not rows:
        return 0

    # Prefer a success-like column if available.
    preferred_cols = ["success", "workflow_finalized", "finalized", "ok"]
    for col in preferred_cols:
        if col in rows[0]:
            return sum(str(r.get(col, "")).strip().lower() == "true" for r in rows)

    return len(rows)


class DockerSampler(threading.Thread):
    def __init__(self, containers, sample_interval_sec, out_csv):
        super().__init__(daemon=True)
        self.containers = containers
        self.sample_interval_sec = sample_interval_sec
        self.out_csv = Path(out_csv)
        self.stop_flag = threading.Event()
        self.samples = []

    def run(self):
        while not self.stop_flag.is_set():
            ts = time.time()
            stats = get_docker_stats(self.containers)
            self.samples.append({
                "ts": ts,
                "cpu_total_pct": stats["cpu_total_pct"],
                "mem_total_mib": stats["mem_total_mib"],
            })
            time.sleep(self.sample_interval_sec)

        if self.samples:
            with self.out_csv.open("w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=["ts", "cpu_total_pct", "mem_total_mib"])
                writer.writeheader()
                writer.writerows(self.samples)

    def stop(self):
        self.stop_flag.set()


def summarize_samples(samples):
    if not samples:
        return {
            "avg_cpu_pct_total": 0.0,
            "max_cpu_pct_total": 0.0,
            "avg_mem_mib_total": 0.0,
            "max_mem_mib_total": 0.0,
        }

    cpu_values = [s["cpu_total_pct"] for s in samples]
    mem_values = [s["mem_total_mib"] for s in samples]

    return {
        "avg_cpu_pct_total": sum(cpu_values) / len(cpu_values),
        "max_cpu_pct_total": max(cpu_values),
        "avg_mem_mib_total": sum(mem_values) / len(mem_values),
        "max_mem_mib_total": max(mem_values),
    }


def run_mode(mode_name, command, results_csv, containers, sample_interval, out_dir):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    log_file = out_dir / f"{mode_name}_workload.log"
    stats_file = out_dir / f"{mode_name}_docker_stats.csv"

    sampler = DockerSampler(containers=containers, sample_interval_sec=sample_interval, out_csv=stats_file)
    sampler.start()

    start = time.time()
    with log_file.open("w", encoding="utf-8") as lf:
        proc = subprocess.Popen(
            command,
            shell=True,
            stdout=lf,
            stderr=subprocess.STDOUT,
            text=True,
        )
        return_code = proc.wait()
    elapsed_sec = time.time() - start

    sampler.stop()
    sampler.join()

    completed_runs = count_completed_runs(results_csv)
    throughput_wps = completed_runs / elapsed_sec if elapsed_sec > 0 else 0.0
    sample_summary = summarize_samples(sampler.samples)

    row = {
        "mode": mode_name,
        "return_code": return_code,
        "elapsed_sec": round(elapsed_sec, 3),
        "completed_runs": completed_runs,
        "throughput_workflows_per_sec": round(throughput_wps, 6),
        "avg_cpu_pct_total": round(sample_summary["avg_cpu_pct_total"], 3),
        "max_cpu_pct_total": round(sample_summary["max_cpu_pct_total"], 3),
        "avg_mem_mib_total": round(sample_summary["avg_mem_mib_total"], 3),
        "max_mem_mib_total": round(sample_summary["max_mem_mib_total"], 3),
        "results_csv": str(results_csv),
        "stats_csv": str(stats_file),
        "log_file": str(log_file),
    }
    return row


def main():
    parser = argparse.ArgumentParser(description="Measure RQ1 performance overhead: latency/throughput/resource usage.")
    parser.add_argument("--baseline-cmd", required=True, help="Shell command that runs the baseline workload.")
    parser.add_argument("--baseline-csv", required=True, help="CSV produced by the baseline workload.")
    parser.add_argument("--signed-cmd", required=True, help="Shell command that runs the signed-VPC workload.")
    parser.add_argument("--signed-csv", required=True, help="CSV produced by the signed-VPC workload.")
    parser.add_argument(
        "--containers",
        nargs="*",
        default=["peer0.org1.example.com", "peer0.org2.example.com", "orderer.example.com"],
        help="Containers to monitor with docker stats.",
    )
    parser.add_argument("--chaincode-keyword", default="purgeproof", help="Auto-include chaincode containers matching this keyword.")
    parser.add_argument("--sample-interval", type=float, default=1.0, help="Docker stats sampling interval in seconds.")
    parser.add_argument("--output", default="rq1_overhead_summary.csv")
    parser.add_argument("--workdir", default="rq1_monitor_artifacts")
    args = parser.parse_args()

    chaincode_containers = discover_chaincode_containers(args.chaincode_keyword)
    all_containers = list(dict.fromkeys(args.containers + chaincode_containers))

    print("Monitoring containers:")
    for c in all_containers:
        print(" -", c)

    rows = []
    rows.append(
        run_mode(
            "baseline",
            args.baseline_cmd,
            args.baseline_csv,
            all_containers,
            args.sample_interval,
            args.workdir,
        )
    )
    rows.append(
        run_mode(
            "signed_vpc",
            args.signed_cmd,
            args.signed_csv,
            all_containers,
            args.sample_interval,
            args.workdir,
        )
    )

    with open(args.output, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    print(f"\nSaved RQ1 summary to {args.output}")
    for row in rows:
        print(json.dumps(row, indent=2))


if __name__ == "__main__":
    main()

