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

    def execute_local_purge_allow_failure(self, purge_id: str, org: str):
        return self._request_allow_failure("POST", f"/purges/{purge_id}/execute-local?org={org}")

    def submit_vpc(self, purge_id: str, payload_hash: str, local_check: str, org: str):
        return self._request(
            "POST",
            f"/purges/{purge_id}/vpc?org={org}",
            json={
                "payloadHash": payload_hash,
                "localCheck": local_check,
            },
        )

    def submit_vpc_allow_failure(self, purge_id: str, payload_hash: str, local_check: str, org: str):
        return self._request_allow_failure(
            "POST",
            f"/purges/{purge_id}/vpc?org={org}",
            json={
                "payloadHash": payload_hash,
                "localCheck": local_check,
            },
        )

    def finalize_purge(self, purge_id: str, org: str = "org1"):
        return self._request("POST", f"/purges/{purge_id}/finalize?org={org}")

    def finalize_purge_allow_failure(self, purge_id: str, org: str = "org1"):
        return self._request_allow_failure("POST", f"/purges/{purge_id}/finalize?org={org}")

    def get_vpcs(self, purge_id: str, org: str = "org1"):
        return self._request("GET", f"/purges/{purge_id}/vpcs?org={org}")

    def get_purge_record(self, purge_id: str, org: str = "org1"):
        return self._request("GET", f"/purges/{purge_id}/record?org={org}")


def unique_ids():
    suffix = uuid.uuid4().hex[:10]
    return f"P{suffix}", f"V{suffix}"


def classify_error(msg: str) -> str:
    text = (msg or "").lower()
    if "vpc already submitted" in text:
        return "duplicate_vpc"
    if "payloadhash mismatch" in text:
        return "wrong_hash"
    if "execute local purge" in text or "local private payload still exists" in text:
        return "vpc_before_local_purge"
    if "quorum not met" in text:
        return "finalize_before_vpc_quorum"
    if "approved" in text and "finalization" in text:
        return "finalize_before_approvals"
    if "already finalized" in text or "purge already finalized" in text:
        return "double_finalization"
    return "other"


def make_base_row(case_name: str, run_index: int, patient_id: str, visit_id: str):
    return {
        "case_name": case_name,
        "run_index": run_index,
        "patient_id": patient_id,
        "visit_id": visit_id,
        "purge_id": "",
        "rejected_expected": False,
        "error_class": "",
        "rejection_latency_ms": "",
        "post_reject_state_ok": False,
        "eventual_finalize_success": False,
        "public_status_after_reject": "",
        "public_purged_after_reject": "",
        "error": "",
    }


def rejected_and_latency(fn):
    start = time.perf_counter()
    _, data = fn()
    elapsed = round((time.perf_counter() - start) * 1000.0, 3)
    rejected = not data.get("ok", True)
    return rejected, elapsed, data


def case_finalize_before_approvals(api: ApiClient, run_index: int):
    patient_id, visit_id = unique_ids()
    row = make_base_row("finalize_before_approvals", run_index, patient_id, visit_id)

    try:
        private_data = {
            "diagnosis": "Safety negative test",
            "lab": "HbA1c 8.2",
            "notes": "finalize_before_approvals",
        }

        api.create_record(patient_id, visit_id, private_data, org="org1")
        purge_data = api.request_purge(patient_id, visit_id, "negative-test", org="org1")
        purge_id = purge_data["purgeId"]
        row["purge_id"] = purge_id

        rejected, latency, fail_data = rejected_and_latency(
            lambda: api.finalize_purge_allow_failure(purge_id, "org1")
        )
        row["rejected_expected"] = rejected
        row["rejection_latency_ms"] = latency
        row["error_class"] = classify_error(json.dumps(fail_data))

        public_after = api.read_public(patient_id, visit_id, org="org1")["data"]
        row["public_status_after_reject"] = public_after.get("status", "")
        row["public_purged_after_reject"] = public_after.get("purged", "")
        row["post_reject_state_ok"] = public_after.get("purged") is False

        # Continue valid flow
        payload_hash = public_after["payloadHash"]
        api.approve_purge(purge_id, "org1")
        api.approve_purge(purge_id, "org2")
        api.execute_local_purge(purge_id, "org1")
        api.execute_local_purge(purge_id, "org2")
        api.submit_vpc(purge_id, payload_hash, "private-db-check-passed", "org1")
        api.submit_vpc(purge_id, payload_hash, "private-db-check-passed", "org2")
        api.finalize_purge(purge_id, "org1")

        final_public = api.read_public(patient_id, visit_id, org="org1")["data"]
        row["eventual_finalize_success"] = (
            final_public.get("status") == "PURGED_FINAL" and final_public.get("purged") is True
        )
        return row

    except Exception as exc:
        row["error"] = str(exc)
        return row


def case_finalize_before_vpc_quorum(api: ApiClient, run_index: int):
    patient_id, visit_id = unique_ids()
    row = make_base_row("finalize_before_vpc_quorum", run_index, patient_id, visit_id)

    try:
        private_data = {
            "diagnosis": "Safety negative test",
            "lab": "HbA1c 8.2",
            "notes": "finalize_before_vpc_quorum",
        }

        api.create_record(patient_id, visit_id, private_data, org="org1")
        public_before = api.read_public(patient_id, visit_id, org="org1")["data"]
        payload_hash = public_before["payloadHash"]

        purge_data = api.request_purge(patient_id, visit_id, "negative-test", org="org1")
        purge_id = purge_data["purgeId"]
        row["purge_id"] = purge_id

        api.approve_purge(purge_id, "org1")
        api.approve_purge(purge_id, "org2")

        rejected, latency, fail_data = rejected_and_latency(
            lambda: api.finalize_purge_allow_failure(purge_id, "org1")
        )
        row["rejected_expected"] = rejected
        row["rejection_latency_ms"] = latency
        row["error_class"] = classify_error(json.dumps(fail_data))

        public_after = api.read_public(patient_id, visit_id, org="org1")["data"]
        row["public_status_after_reject"] = public_after.get("status", "")
        row["public_purged_after_reject"] = public_after.get("purged", "")
        row["post_reject_state_ok"] = public_after.get("purged") is False

        api.execute_local_purge(purge_id, "org1")
        api.execute_local_purge(purge_id, "org2")
        api.submit_vpc(purge_id, payload_hash, "private-db-check-passed", "org1")
        api.submit_vpc(purge_id, payload_hash, "private-db-check-passed", "org2")
        api.finalize_purge(purge_id, "org1")

        final_public = api.read_public(patient_id, visit_id, org="org1")["data"]
        row["eventual_finalize_success"] = (
            final_public.get("status") == "PURGED_FINAL" and final_public.get("purged") is True
        )
        return row

    except Exception as exc:
        row["error"] = str(exc)
        return row


def case_vpc_before_local_purge(api: ApiClient, run_index: int):
    patient_id, visit_id = unique_ids()
    row = make_base_row("vpc_before_local_purge", run_index, patient_id, visit_id)

    try:
        private_data = {
            "diagnosis": "Safety negative test",
            "lab": "HbA1c 8.2",
            "notes": "vpc_before_local_purge",
        }

        api.create_record(patient_id, visit_id, private_data, org="org1")
        public_before = api.read_public(patient_id, visit_id, org="org1")["data"]
        payload_hash = public_before["payloadHash"]

        purge_data = api.request_purge(patient_id, visit_id, "negative-test", org="org1")
        purge_id = purge_data["purgeId"]
        row["purge_id"] = purge_id

        api.approve_purge(purge_id, "org1")
        api.approve_purge(purge_id, "org2")

        rejected, latency, fail_data = rejected_and_latency(
            lambda: api.submit_vpc_allow_failure(
                purge_id, payload_hash, "private-db-check-passed", "org1"
            )
        )
        row["rejected_expected"] = rejected
        row["rejection_latency_ms"] = latency
        row["error_class"] = classify_error(json.dumps(fail_data))

        public_after = api.read_public(patient_id, visit_id, org="org1")["data"]
        row["public_status_after_reject"] = public_after.get("status", "")
        row["public_purged_after_reject"] = public_after.get("purged", "")
        row["post_reject_state_ok"] = public_after.get("purged") is False

        api.execute_local_purge(purge_id, "org1")
        api.execute_local_purge(purge_id, "org2")
        api.submit_vpc(purge_id, payload_hash, "private-db-check-passed", "org1")
        api.submit_vpc(purge_id, payload_hash, "private-db-check-passed", "org2")
        api.finalize_purge(purge_id, "org1")

        final_public = api.read_public(patient_id, visit_id, org="org1")["data"]
        row["eventual_finalize_success"] = (
            final_public.get("status") == "PURGED_FINAL" and final_public.get("purged") is True
        )
        return row

    except Exception as exc:
        row["error"] = str(exc)
        return row


def case_wrong_hash_vpc(api: ApiClient, run_index: int):
    patient_id, visit_id = unique_ids()
    row = make_base_row("wrong_hash_vpc", run_index, patient_id, visit_id)

    try:
        private_data = {
            "diagnosis": "Safety negative test",
            "lab": "HbA1c 8.2",
            "notes": "wrong_hash_vpc",
        }

        api.create_record(patient_id, visit_id, private_data, org="org1")
        public_before = api.read_public(patient_id, visit_id, org="org1")["data"]
        payload_hash = public_before["payloadHash"]
        wrong_hash = "deadbeef" * 8

        purge_data = api.request_purge(patient_id, visit_id, "negative-test", org="org1")
        purge_id = purge_data["purgeId"]
        row["purge_id"] = purge_id

        api.approve_purge(purge_id, "org1")
        api.approve_purge(purge_id, "org2")
        api.execute_local_purge(purge_id, "org1")

        rejected, latency, fail_data = rejected_and_latency(
            lambda: api.submit_vpc_allow_failure(
                purge_id, wrong_hash, "private-db-check-passed", "org1"
            )
        )
        row["rejected_expected"] = rejected
        row["rejection_latency_ms"] = latency
        row["error_class"] = classify_error(json.dumps(fail_data))

        public_after = api.read_public(patient_id, visit_id, org="org1")["data"]
        row["public_status_after_reject"] = public_after.get("status", "")
        row["public_purged_after_reject"] = public_after.get("purged", "")
        row["post_reject_state_ok"] = public_after.get("purged") is False

        api.execute_local_purge(purge_id, "org2")
        api.submit_vpc(purge_id, payload_hash, "private-db-check-passed", "org1")
        api.submit_vpc(purge_id, payload_hash, "private-db-check-passed", "org2")
        api.finalize_purge(purge_id, "org1")

        final_public = api.read_public(patient_id, visit_id, org="org1")["data"]
        row["eventual_finalize_success"] = (
            final_public.get("status") == "PURGED_FINAL" and final_public.get("purged") is True
        )
        return row

    except Exception as exc:
        row["error"] = str(exc)
        return row


def case_duplicate_vpc(api: ApiClient, run_index: int):
    patient_id, visit_id = unique_ids()
    row = make_base_row("duplicate_vpc", run_index, patient_id, visit_id)

    try:
        private_data = {
            "diagnosis": "Safety negative test",
            "lab": "HbA1c 8.2",
            "notes": "duplicate_vpc",
        }

        api.create_record(patient_id, visit_id, private_data, org="org1")
        public_before = api.read_public(patient_id, visit_id, org="org1")["data"]
        payload_hash = public_before["payloadHash"]

        purge_data = api.request_purge(patient_id, visit_id, "negative-test", org="org1")
        purge_id = purge_data["purgeId"]
        row["purge_id"] = purge_id

        api.approve_purge(purge_id, "org1")
        api.approve_purge(purge_id, "org2")
        api.execute_local_purge(purge_id, "org1")
        api.submit_vpc(purge_id, payload_hash, "private-db-check-passed", "org1")

        rejected, latency, fail_data = rejected_and_latency(
            lambda: api.submit_vpc_allow_failure(
                purge_id, payload_hash, "private-db-check-passed", "org1"
            )
        )
        row["rejected_expected"] = rejected
        row["rejection_latency_ms"] = latency
        row["error_class"] = classify_error(json.dumps(fail_data))

        public_after = api.read_public(patient_id, visit_id, org="org1")["data"]
        row["public_status_after_reject"] = public_after.get("status", "")
        row["public_purged_after_reject"] = public_after.get("purged", "")
        vpcs = api.get_vpcs(purge_id, org="org1")["data"]
        row["post_reject_state_ok"] = (len(vpcs) == 1 and public_after.get("purged") is False)

        api.execute_local_purge(purge_id, "org2")
        api.submit_vpc(purge_id, payload_hash, "private-db-check-passed", "org2")
        api.finalize_purge(purge_id, "org1")

        final_public = api.read_public(patient_id, visit_id, org="org1")["data"]
        row["eventual_finalize_success"] = (
            final_public.get("status") == "PURGED_FINAL" and final_public.get("purged") is True
        )
        return row

    except Exception as exc:
        row["error"] = str(exc)
        return row


def case_double_finalization(api: ApiClient, run_index: int):
    patient_id, visit_id = unique_ids()
    row = make_base_row("double_finalization", run_index, patient_id, visit_id)

    try:
        private_data = {
            "diagnosis": "Safety negative test",
            "lab": "HbA1c 8.2",
            "notes": "double_finalization",
        }

        api.create_record(patient_id, visit_id, private_data, org="org1")
        public_before = api.read_public(patient_id, visit_id, org="org1")["data"]
        payload_hash = public_before["payloadHash"]

        purge_data = api.request_purge(patient_id, visit_id, "negative-test", org="org1")
        purge_id = purge_data["purgeId"]
        row["purge_id"] = purge_id

        api.approve_purge(purge_id, "org1")
        api.approve_purge(purge_id, "org2")
        api.execute_local_purge(purge_id, "org1")
        api.execute_local_purge(purge_id, "org2")
        api.submit_vpc(purge_id, payload_hash, "private-db-check-passed", "org1")
        api.submit_vpc(purge_id, payload_hash, "private-db-check-passed", "org2")
        api.finalize_purge(purge_id, "org1")
        row["eventual_finalize_success"] = True

        rejected, latency, fail_data = rejected_and_latency(
            lambda: api.finalize_purge_allow_failure(purge_id, "org1")
        )
        row["rejected_expected"] = rejected
        row["rejection_latency_ms"] = latency
        row["error_class"] = classify_error(json.dumps(fail_data))

        public_after = api.read_public(patient_id, visit_id, org="org1")["data"]
        row["public_status_after_reject"] = public_after.get("status", "")
        row["public_purged_after_reject"] = public_after.get("purged", "")
        row["post_reject_state_ok"] = (
            public_after.get("status") == "PURGED_FINAL" and public_after.get("purged") is True
        )
        return row

    except Exception as exc:
        row["error"] = str(exc)
        return row


SCENARIOS = [
    case_finalize_before_approvals,
    case_finalize_before_vpc_quorum,
    case_vpc_before_local_purge,
    case_wrong_hash_vpc,
    case_duplicate_vpc,
    case_double_finalization,
]


def main():
    parser = argparse.ArgumentParser(description="Run full negative-test safety suite.")
    parser.add_argument("--base-url", default="http://localhost:3000")
    parser.add_argument("--runs-per-case", type=int, default=10)
    parser.add_argument("--output", default="negative_suite_results.csv")
    args = parser.parse_args()

    api = ApiClient(args.base_url)
    rows = []

    for scenario in SCENARIOS:
        for run_index in range(1, args.runs_per_case + 1):
            print(f"Running {scenario.__name__} ({run_index}/{args.runs_per_case})")
            row = scenario(api, run_index)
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
