import argparse
import csv
import json
import time
import uuid
from pathlib import Path

import requests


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
            raise RuntimeError(json.dumps(data))
        return data

    def _request_allow_failure(self, method: str, path: str, **kwargs):
        url = f"{self.base_url}{path}"
        response = requests.request(method, url, timeout=self.timeout, **kwargs)
        try:
            data = response.json()
        except Exception:
            data = {"ok": False, "error": response.text}
        return response.status_code, data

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

    def create_record_allow_failure(self, patient_id: str, visit_id: str, private_data: dict, org: str = "org1"):
        return self._request_allow_failure(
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


def unique_ids():
    suffix = uuid.uuid4().hex[:10]
    return f"P{suffix}", f"V{suffix}"


def classify_recreate_error(msg: str) -> str:
    text = (msg or "").lower()
    if "anti-resurrection" in text:
        return "anti_resurrection_blocked"
    if "already been finalized as purged" in text:
        return "anti_resurrection_blocked"
    if "already exists" in text:
        return "duplicate_exists"
    return "other"


def run_one(api: ApiClient, run_index: int):
    patient_id, visit_id = unique_ids()
    private_data = {
        "diagnosis": "Anti-resurrection test case",
        "lab": "HbA1c 8.2",
        "notes": f"anti-resurrection run {run_index}",
    }

    row = {
        "run_index": run_index,
        "patient_id": patient_id,
        "visit_id": visit_id,
        "purge_id": "",
        "finalized": False,
        "recreate_blocked": False,
        "error_class": "",
        "purge_record_present_after_recreate": False,
        "final_state_intact": False,
        "recreate_rejection_ms": "",
        "public_status_after_recreate": "",
        "public_purged_after_recreate": "",
        "error": "",
    }

    try:
        # Valid workflow
        api.create_record(patient_id, visit_id, private_data, org="org1")
        public_before = api.read_public(patient_id, visit_id, org="org1")["data"]
        payload_hash = public_before["payloadHash"]

        purge_data = api.request_purge(patient_id, visit_id, "anti-resurrection-eval", org="org1")
        purge_id = purge_data["purgeId"]
        row["purge_id"] = purge_id

        api.approve_purge(purge_id, "org1")
        api.approve_purge(purge_id, "org2")

        api.execute_local_purge(purge_id, "org1")
        api.execute_local_purge(purge_id, "org2")

        api.submit_vpc(purge_id, payload_hash, "private-db-check-passed", "org1")
        api.submit_vpc(purge_id, payload_hash, "private-db-check-passed", "org2")

        api.finalize_purge(purge_id, "org1")
        row["finalized"] = True

        # Invalid recreate attempt with same patientId/visitId
        start = time.perf_counter()
        _, recreate_data = api.create_record_allow_failure(patient_id, visit_id, private_data, org="org1")
        row["recreate_rejection_ms"] = round((time.perf_counter() - start) * 1000.0, 3)

        if not recreate_data.get("ok", True):
            msg = json.dumps(recreate_data)
            row["error_class"] = classify_recreate_error(msg)
            if row["error_class"] == "anti_resurrection_blocked":
                row["recreate_blocked"] = True

        # Public state must still stay finalized
        public_after = api.read_public(patient_id, visit_id, org="org1")["data"]
        row["public_status_after_recreate"] = public_after.get("status", "")
        row["public_purged_after_recreate"] = public_after.get("purged", "")

        if public_after.get("status") == "PURGED_FINAL" and public_after.get("purged") is True:
            row["final_state_intact"] = True

        # Purge record should still be present
        purge_record = api.get_purge_record(purge_id, org="org1")["data"]
        if purge_record is not None:
            row["purge_record_present_after_recreate"] = True

        return row

    except Exception as exc:
        row["error"] = str(exc)
        return row


def main():
    parser = argparse.ArgumentParser(description="Evaluate anti-resurrection enforcement.")
    parser.add_argument("--base-url", default="http://localhost:3000")
    parser.add_argument("--runs", type=int, default=20)
    parser.add_argument("--output", default="anti_resurrection_results.csv")
    args = parser.parse_args()

    api = ApiClient(args.base_url)
    rows = []

    for i in range(1, args.runs + 1):
        print(f"Run {i}/{args.runs}")
        row = run_one(api, i)
        rows.append(row)
        print(json.dumps(row, indent=2))

    output_path = Path(args.output)
    with output_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    print(f"\nSaved results to {output_path.resolve()}")


if __name__ == "__main__":
    main()
