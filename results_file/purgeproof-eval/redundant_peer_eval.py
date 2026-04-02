import argparse
import csv
import json
import subprocess
import time
import uuid
from pathlib import Path

import requests


def sh(cmd, check=True):
    return subprocess.run(cmd, text=True, capture_output=True, check=check)


def docker_stop(container_name):
    sh(["docker", "stop", container_name])


def docker_start(container_name):
    sh(["docker", "start", container_name])


class ApiClient:
    def __init__(self, base_url: str, timeout: int = 60):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _request(self, method, path, **kwargs):
        url = f"{self.base_url}{path}"
        response = requests.request(method, url, timeout=self.timeout, **kwargs)
        data = response.json()
        if response.status_code >= 400 or not data.get("ok", False):
            raise RuntimeError(json.dumps(data))
        return data

    def _request_allow_failure(self, method, path, **kwargs):
        url = f"{self.base_url}{path}"
        response = requests.request(method, url, timeout=self.timeout, **kwargs)
        try:
            data = response.json()
        except Exception:
            data = {"ok": False, "error": response.text}
        return response.status_code, data

    def create_record(self, org, peer, patient_id, visit_id, private_data):
        return self._request("POST", "/records", json={
            "org": org, "peer": peer, "patientId": patient_id, "visitId": visit_id, "privateData": private_data
        })

    def read_public(self, org, peer, patient_id, visit_id):
        return self._request("GET", f"/records/{patient_id}/{visit_id}/public?org={org}&peer={peer}")

    def request_purge(self, org, peer, patient_id, visit_id, reason):
        return self._request("POST", "/purges/request", json={
            "org": org, "peer": peer, "patientId": patient_id, "visitId": visit_id, "reason": reason
        })

    def approve_purge(self, org, peer, purge_id):
        return self._request("POST", f"/purges/{purge_id}/approve?org={org}&peer={peer}")

    def execute_local_purge(self, org, peer, purge_id):
        return self._request("POST", f"/purges/{purge_id}/execute-local?org={org}&peer={peer}")

    def submit_vpc(self, org, peer, purge_id, payload_hash, local_check):
        return self._request("POST", f"/purges/{purge_id}/vpc?org={org}&peer={peer}", json={
            "payloadHash": payload_hash, "localCheck": local_check
        })

    def finalize_purge(self, org, peer, purge_id):
        return self._request("POST", f"/purges/{purge_id}/finalize?org={org}&peer={peer}")

    def health(self, org, peer):
        return self._request("GET", f"/admin/health/{org}?peer={peer}")

    def health_allow_failure(self, org, peer):
        return self._request_allow_failure("GET", f"/admin/health/{org}?peer={peer}")


def wait_health(api, org, peer, expect_ok=True, timeout_sec=90):
    start = time.time()
    while time.time() - start < timeout_sec:
        _, data = api.health_allow_failure(org, peer)
        ok = bool(data.get("ok", False))
        if ok == expect_ok:
            return True
        time.sleep(2)
    return False


def unique_ids():
    s = uuid.uuid4().hex[:10]
    return f"P{s}", f"V{s}"


def run_one(api):
    patient_id, visit_id = unique_ids()
    row = {
        "patient_id": patient_id,
        "visit_id": visit_id,
        "success": False,
        "purge_id": "",
        "error": "",
        "final_status": "",
        "org2_peer1_used": True,
    }

    private_data = {
        "diagnosis": "redundancy eval case",
        "lab": "HbA1c 8.2",
        "notes": "peer redundancy experiment"
    }

    try:
        api.create_record("org1", "peer0", patient_id, visit_id, private_data)
        public_data = api.read_public("org1", "peer0", patient_id, visit_id)
        payload_hash = public_data["data"]["payloadHash"]

        purge_data = api.request_purge("org1", "peer0", patient_id, visit_id, "redundancy-eval")
        purge_id = purge_data["purgeId"]
        row["purge_id"] = purge_id

        api.approve_purge("org1", "peer0", purge_id)
        api.approve_purge("org2", "peer0", purge_id)

        api.execute_local_purge("org1", "peer0", purge_id)
        api.submit_vpc("org1", "peer0", purge_id, payload_hash, "private-db-check-passed")

        docker_stop("peer0.org2.example.com")
        wait_health(api, "org2", "peer0", expect_ok=False, timeout_sec=60)
        wait_health(api, "org2", "peer1", expect_ok=True, timeout_sec=60)

        api.execute_local_purge("org2", "peer1", purge_id)
        api.submit_vpc("org2", "peer1", purge_id, payload_hash, "private-db-check-passed")

        api.finalize_purge("org1", "peer0", purge_id)

        final_public = api.read_public("org1", "peer0", patient_id, visit_id)["data"]
        row["final_status"] = final_public["status"]
        row["success"] = (final_public["status"] == "PURGED_FINAL")

        docker_start("peer0.org2.example.com")
        return row

    except Exception as exc:
        row["error"] = str(exc)
        try:
            docker_start("peer0.org2.example.com")
        except Exception:
            pass
        return row


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://localhost:3000")
    parser.add_argument("--runs", type=int, default=20)
    parser.add_argument("--output", default="redundant_peer_results.csv")
    args = parser.parse_args()

    api = ApiClient(args.base_url)
    rows = []

    for i in range(args.runs):
        print(f"Run {i+1}/{args.runs}")
        row = run_one(api)
        rows.append(row)
        print(json.dumps(row, indent=2))

    with open(args.output, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    print(f"Saved to {args.output}")


if __name__ == "__main__":
    main()
