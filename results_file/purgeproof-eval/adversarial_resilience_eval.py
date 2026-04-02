import argparse
import csv
import json
import subprocess
import time
import uuid
from pathlib import Path

import requests


def sh(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, text=True, capture_output=True, check=check)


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

    def execute_local_purge_allow_failure(self, purge_id: str, org: str):
        return self._request_allow_failure("POST", f"/purges/{purge_id}/execute-local?org={org}")

    def submit_vpc(self, purge_id: str, payload_hash: str, local_check: str, org: str):
        return self._request(
            "POST",
            f"/purges/{purge_id}/vpc?org={org}",
            json={"payloadHash": payload_hash, "localCheck": local_check},
        )

    def submit_vpc_allow_failure(self, purge_id: str, payload_hash: str, local_check: str, org: str):
        return self._request_allow_failure(
            "POST",
            f"/purges/{purge_id}/vpc?org={org}",
            json={"payloadHash": payload_hash, "localCheck": local_check},
        )

    def finalize_purge(self, purge_id: str, org: str = "org1"):
        return self._request("POST", f"/purges/{purge_id}/finalize?org={org}")

    def finalize_purge_allow_failure(self, purge_id: str, org: str = "org1"):
        return self._request_allow_failure("POST", f"/purges/{purge_id}/finalize?org={org}")

    def get_purge_request(self, purge_id: str, org: str = "org1"):
        return self._request("GET", f"/purges/{purge_id}/request?org={org}")

    def get_purge_record(self, purge_id: str, org: str = "org1"):
        return self._request("GET", f"/purges/{purge_id}/record?org={org}")

    def get_vpcs(self, purge_id: str, org: str = "org1"):
        return self._request("GET", f"/purges/{purge_id}/vpcs?org={org}")


def unique_ids():
    suffix = uuid.uuid4().hex[:10]
    return f"P{suffix}", f"V{suffix}"


def docker_stop(container_name: str):
    sh(["docker", "stop", container_name])


def docker_start(container_name: str):
    sh(["docker", "start", container_name])


def docker_is_running(container_name: str) -> bool:
    cp = sh(["docker", "inspect", "-f", "{{.State.Running}}", container_name], check=False)
    return cp.returncode == 0 and cp.stdout.strip().lower() == "true"


def wait_for_container_state(container_name: str, should_be_running: bool, timeout_sec: int = 60) -> bool:
    start = time.time()
    while time.time() - start < timeout_sec:
        if docker_is_running(container_name) == should_be_running:
            return True
        time.sleep(1)
    return False


def wait_until_org2_unreachable(api: ApiClient, purge_id: str, timeout_sec: int = 60) -> bool:
    start = time.time()
    while time.time() - start < timeout_sec:
        try:
            api.get_purge_request(purge_id, org="org2")
        except Exception:
            return True
        time.sleep(1)
    return False


def wait_until_org2_reachable(api: ApiClient, purge_id: str, timeout_sec: int = 90) -> bool:
    start = time.time()
    while time.time() - start < timeout_sec:
        try:
            api.get_purge_request(purge_id, org="org2")
            return True
        except Exception:
            time.sleep(2)
    return False


def wait_until_finalized(api: ApiClient, purge_id: str, patient_id: str, visit_id: str, timeout_sec: int = 90) -> bool:
    start = time.time()
    while time.time() - start < timeout_sec:
        try:
            req = api.get_purge_request(purge_id, org="org1")["data"]
            pub = api.read_public(patient_id, visit_id, org="org1")["data"]
            rec = api.get_purge_record(purge_id, org="org1")["data"]

            if (
                req.get("status") == "FINALIZED"
                and pub.get("status") == "PURGED_FINAL"
                and pub.get("purged") is True
                and rec is not None
            ):
                return True
        except Exception:
            pass

        time.sleep(2)
    return False


def retry(label, fn, attempts: int = 5, sleep_sec: int = 2):
    last_exc = None
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except Exception as exc:
            last_exc = exc
            if attempt < attempts:
                time.sleep(sleep_sec)
    raise RuntimeError(f"{label} failed after {attempts} attempts: {last_exc}")


def run_one(api: ApiClient, org2_container: str):
    patient_id, visit_id = unique_ids()
    private_data = {
        "diagnosis": "Downtime test case",
        "lab": "HbA1c 8.2",
        "notes": "Adversarial + resilience evaluation",
    }

    row = {
        "patient_id": patient_id,
        "visit_id": visit_id,
        "purge_id": "",
        "payload_hash": "",
        "org2_stopped_confirmed": False,
        "org2_api_unreachable_confirmed": False,
        "finalize_failed_while_org2_down": False,
        "org2_restarted_confirmed": False,
        "org2_api_recovered_confirmed": False,
        "finalized_after_recovery": False,
        "anti_resurrection_blocked": False,
        "recovery_latency_ms": "",
        "total_latency_ms": "",
        "vpc_count": "",
        "final_status": "",
        "error": "",
    }

    workflow_start = time.perf_counter()

    try:
        api.create_record(patient_id, visit_id, private_data, org="org1")
        public_before = api.read_public(patient_id, visit_id, org="org1")["data"]
        payload_hash = public_before["payloadHash"]
        row["payload_hash"] = payload_hash

        purge_id = api.request_purge(patient_id, visit_id, "downtime experiment", org="org1")["purgeId"]
        row["purge_id"] = purge_id

        api.approve_purge(purge_id, "org1")
        api.approve_purge(purge_id, "org2")

        api.execute_local_purge(purge_id, "org1")
        api.submit_vpc(purge_id, payload_hash, "private-db-check-passed", "org1")

        # Stop Org2 and confirm it is actually down.
        docker_stop(org2_container)
        row["org2_stopped_confirmed"] = wait_for_container_state(org2_container, should_be_running=False, timeout_sec=60)
        row["org2_api_unreachable_confirmed"] = wait_until_org2_unreachable(api, purge_id, timeout_sec=60)

        # Org2 operations should fail now.
        _, org2_local_fail = api.execute_local_purge_allow_failure(purge_id, "org2")
        _, finalize_fail = api.finalize_purge_allow_failure(purge_id, "org1")

        if not finalize_fail.get("ok", True):
            row["finalize_failed_while_org2_down"] = True

        # Restart Org2 and confirm it is back.
        recovery_start = time.perf_counter()
        docker_start(org2_container)
        row["org2_restarted_confirmed"] = wait_for_container_state(org2_container, should_be_running=True, timeout_sec=60)
        row["org2_api_recovered_confirmed"] = wait_until_org2_reachable(api, purge_id, timeout_sec=90)
        row["recovery_latency_ms"] = round((time.perf_counter() - recovery_start) * 1000.0, 3)

        if not row["org2_api_recovered_confirmed"]:
            raise RuntimeError("Org2 API did not recover in time")

        # Resume Org2 steps with retry.
        retry("Org2 execute local purge", lambda: api.execute_local_purge(purge_id, "org2"), attempts=6, sleep_sec=2)
        retry("Org2 submit signed VPC", lambda: api.submit_vpc(purge_id, payload_hash, "private-db-check-passed", "org2"), attempts=6, sleep_sec=2)
        retry("Finalize after recovery", lambda: api.finalize_purge(purge_id, "org1"), attempts=6, sleep_sec=2)

        # Wait until finalization is visible across reads.
        row["finalized_after_recovery"] = wait_until_finalized(api, purge_id, patient_id, visit_id, timeout_sec=90)

        # Now anti-resurrection must block recreation of the same logical record.
        _, recreate_data = api.create_record_allow_failure(patient_id, visit_id, private_data, org="org1")
        if not recreate_data.get("ok", True):
            msg = json.dumps(recreate_data)
            if "anti-resurrection" in msg or "already been finalized as purged" in msg:
                row["anti_resurrection_blocked"] = True

        vpcs = api.get_vpcs(purge_id, org="org1")["data"]
        row["vpc_count"] = len(vpcs)

        public_after = api.read_public(patient_id, visit_id, org="org1")["data"]
        row["final_status"] = public_after["status"]

        row["total_latency_ms"] = round((time.perf_counter() - workflow_start) * 1000.0, 3)
        return row

    except Exception as exc:
        row["error"] = str(exc)
        row["total_latency_ms"] = round((time.perf_counter() - workflow_start) * 1000.0, 3)
        return row

    finally:
        try:
            docker_start(org2_container)
        except Exception:
            pass


def main():
    parser = argparse.ArgumentParser(description="Run adversarial + resilience evaluation.")
    parser.add_argument("--base-url", default="http://localhost:3000")
    parser.add_argument("--runs", type=int, default=20)
    parser.add_argument("--org2-container", default="peer0.org2.example.com")
    parser.add_argument("--output", default="adversarial_results.csv")
    args = parser.parse_args()

    api = ApiClient(args.base_url)
    rows = []

    for i in range(1, args.runs + 1):
        print(f"Running adversarial experiment {i}/{args.runs}")
        row = run_one(api, args.org2_container)
        rows.append(row)
        print(json.dumps(row, indent=2))

    out = Path(args.output)
    with out.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    print(f"\nSaved adversarial results to {out.resolve()}")


if __name__ == "__main__":
    main()
