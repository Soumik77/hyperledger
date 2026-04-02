import argparse
import csv
import sys
import time
import uuid
from pathlib import Path

import requests


def now_ms() -> int:
    return int(time.time() * 1000)


class ApiClient:
    def __init__(self, base_url: str, timeout: int = 60):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _request(self, method: str, path: str, **kwargs):
        url = f"{self.base_url}{path}"
        response = requests.request(method, url, timeout=self.timeout, **kwargs)
        try:
            data = response.json()
        except Exception:
            raise RuntimeError(f"Non-JSON response from {url}: {response.text}")

        if response.status_code >= 400 or not data.get("ok", False):
            raise RuntimeError(f"{method} {path} failed: {data}")
        return data

    def create_record(self, patient_id: str, visit_id: str, private_data: dict, org: str = "org1"):
        return self._request(
            "POST",
            "/records",
            json={
                "org": org,
                "patientId": patient_id,
                "visitId": visit_id,
                "privateData": private_data,
            },
        )

    def read_public(self, patient_id: str, visit_id: str, org: str = "org1"):
        return self._request("GET", f"/records/{patient_id}/{visit_id}/public?org={org}")

    def request_purge(self, patient_id: str, visit_id: str, reason: str, org: str = "org1"):
        return self._request(
            "POST",
            "/purges/request",
            json={
                "org": org,
                "patientId": patient_id,
                "visitId": visit_id,
                "reason": reason,
            },
        )

    def approve_purge(self, purge_id: str, org: str):
        return self._request("POST", f"/purges/{purge_id}/approve?org={org}")

    def execute_local_purge(self, purge_id: str, org: str):
        return self._request("POST", f"/purges/{purge_id}/execute-local?org={org}")

    def submit_vpc(self, purge_id: str, payload_hash: str, local_check: str, org: str):
        return self._request(
            "POST",
            f"/purges/{purge_id}/vpc?org={org}",
            json={
                "payloadHash": payload_hash,
                "localCheck": local_check,
            },
        )

    def finalize_purge(self, purge_id: str, org: str = "org1"):
        return self._request("POST", f"/purges/{purge_id}/finalize?org={org}")

    def get_purge_request(self, purge_id: str, org: str = "org1"):
        return self._request("GET", f"/purges/{purge_id}/request?org={org}")

    def get_purge_record(self, purge_id: str, org: str = "org1"):
        return self._request("GET", f"/purges/{purge_id}/record?org={org}")

    def get_vpcs(self, purge_id: str, org: str = "org1"):
        return self._request("GET", f"/purges/{purge_id}/vpcs?org={org}")


def unique_ids(prefix: str):
    suffix = uuid.uuid4().hex[:10]
    return f"P{prefix}{suffix}", f"V{prefix}{suffix}"


def timed_step(fn):
    start = time.perf_counter()
    result = fn()
    ms = (time.perf_counter() - start) * 1000.0
    return result, round(ms, 3)


def run_one(api: ApiClient, mode: str, run_index: int):
    patient_id, visit_id = unique_ids(f"{run_index:03d}")
    private_data = {
        "diagnosis": "Evaluation synthetic case",
        "lab": "HbA1c 8.2",
        "notes": f"mode={mode}, run={run_index}",
    }

    row = {
        "run_index": run_index,
        "mode": mode,
        "patient_id": patient_id,
        "visit_id": visit_id,
        "success": False,
        "error": "",
        "purge_id": "",
        "payload_hash": "",
        "create_ms": "",
        "request_ms": "",
        "approve_org1_ms": "",
        "approve_org2_ms": "",
        "local_purge_org1_ms": "",
        "local_purge_org2_ms": "",
        "vpc_org1_ms": "",
        "vpc_org2_ms": "",
        "finalize_ms": "",
        "total_ms": "",
        "request_to_local_purge_done_ms": "",
        "request_to_finalize_ms": "",
        "final_public_status": "",
        "final_public_purged": "",
        "vpc_count": "",
        "purge_request_status": "",
        "purge_record_present": "",
    }

    workflow_start = time.perf_counter()

    try:
        _, row["create_ms"] = timed_step(
            lambda: api.create_record(patient_id, visit_id, private_data, org="org1")
        )

        public_data, _ = timed_step(lambda: api.read_public(patient_id, visit_id, org="org1"))
        payload_hash = public_data["data"]["payloadHash"]
        row["payload_hash"] = payload_hash

        purge_data, row["request_ms"] = timed_step(
            lambda: api.request_purge(patient_id, visit_id, "evaluation-delete", org="org1")
        )
        purge_id = purge_data["purgeId"]
        row["purge_id"] = purge_id
        request_done = time.perf_counter()

        _, row["approve_org1_ms"] = timed_step(lambda: api.approve_purge(purge_id, "org1"))
        _, row["approve_org2_ms"] = timed_step(lambda: api.approve_purge(purge_id, "org2"))

        _, row["local_purge_org1_ms"] = timed_step(lambda: api.execute_local_purge(purge_id, "org1"))
        _, row["local_purge_org2_ms"] = timed_step(lambda: api.execute_local_purge(purge_id, "org2"))

        local_purge_done = time.perf_counter()
        row["request_to_local_purge_done_ms"] = round((local_purge_done - request_done) * 1000.0, 3)

        if mode == "signed_vpc":
            _, row["vpc_org1_ms"] = timed_step(
                lambda: api.submit_vpc(purge_id, payload_hash, "private-db-check-passed", "org1")
            )
            _, row["vpc_org2_ms"] = timed_step(
                lambda: api.submit_vpc(purge_id, payload_hash, "private-db-check-passed", "org2")
            )
            _, row["finalize_ms"] = timed_step(lambda: api.finalize_purge(purge_id, "org1"))
            finalized_at = time.perf_counter()
            row["request_to_finalize_ms"] = round((finalized_at - request_done) * 1000.0, 3)

        public_final = api.read_public(patient_id, visit_id, org="org1")["data"]
        row["final_public_status"] = public_final["status"]
        row["final_public_purged"] = public_final["purged"]

        purge_request = api.get_purge_request(purge_id, org="org1")["data"]
        row["purge_request_status"] = purge_request["status"]

        if mode == "signed_vpc":
            vpcs = api.get_vpcs(purge_id, org="org1")["data"]
            row["vpc_count"] = len(vpcs)
            purge_record = api.get_purge_record(purge_id, org="org1")["data"]
            row["purge_record_present"] = True if purge_record else False
        else:
            row["vpc_count"] = 0
            row["purge_record_present"] = False

        row["total_ms"] = round((time.perf_counter() - workflow_start) * 1000.0, 3)
        row["success"] = True
        return row

    except Exception as exc:
        row["error"] = str(exc)
        row["total_ms"] = round((time.perf_counter() - workflow_start) * 1000.0, 3)
        return row


def main():
    parser = argparse.ArgumentParser(description="Run PurgeProof evaluation experiments.")
    parser.add_argument("--base-url", default="http://localhost:3000")
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--mode", choices=["baseline", "signed_vpc", "both"], default="both")
    parser.add_argument("--output", default="results.csv")
    args = parser.parse_args()

    api = ApiClient(args.base_url)

    modes = ["baseline", "signed_vpc"] if args.mode == "both" else [args.mode]
    rows = []

    for mode in modes:
        for run_index in range(1, args.runs + 1):
            print(f"Running mode={mode}, iteration={run_index}")
            row = run_one(api, mode, run_index)
            rows.append(row)
            print(
                f"  success={row['success']} total_ms={row['total_ms']} "
                f"status={row['final_public_status']} purge_id={row['purge_id']}"
            )
            if not row["success"]:
                print(f"  error={row['error']}", file=sys.stderr)

    output_path = Path(args.output)
    fieldnames = list(rows[0].keys()) if rows else []

    with output_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    print(f"\nSaved results to {output_path.resolve()}")


if __name__ == "__main__":
    main()
