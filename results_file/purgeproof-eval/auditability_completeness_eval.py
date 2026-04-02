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


def unique_ids():
    suffix = uuid.uuid4().hex[:10]
    return f"P{suffix}", f"V{suffix}"


def timed_call(fn):
    start = time.perf_counter()
    result = fn()
    latency_ms = round((time.perf_counter() - start) * 1000.0, 3)
    return result, latency_ms


def run_one(api: ApiClient, run_index: int):
    patient_id, visit_id = unique_ids()
    private_data = {
        "diagnosis": "Audit completeness test case",
        "lab": "HbA1c 8.2",
        "notes": f"auditability run {run_index}",
    }

    row = {
        "run_index": run_index,
        "patient_id": patient_id,
        "visit_id": visit_id,
        "purge_id": "",
        "workflow_finalized": False,

        "purge_request_present": False,
        "purge_request_status_finalized": False,
        "purge_request_approvals_complete": False,

        "vpc_records_present": False,
        "vpc_orgs_complete": False,
        "vpc_verified_complete": False,
        "vpc_signature_fields_complete": False,

        "purge_record_present": False,
        "purge_record_required_orgs_complete": False,
        "purge_record_vpc_orgs_complete": False,

        "public_state_final": False,

        "audit_complete": False,

        "purge_request_query_ms": "",
        "vpcs_query_ms": "",
        "purge_record_query_ms": "",
        "public_record_query_ms": "",
        "total_audit_query_ms": "",

        "error": "",
    }

    try:
        # Valid workflow first
        api.create_record(patient_id, visit_id, private_data, org="org1")
        public_before = api.read_public(patient_id, visit_id, org="org1")["data"]
        payload_hash = public_before["payloadHash"]

        purge_data = api.request_purge(patient_id, visit_id, "auditability-eval", org="org1")
        purge_id = purge_data["purgeId"]
        row["purge_id"] = purge_id

        api.approve_purge(purge_id, "org1")
        api.approve_purge(purge_id, "org2")

        api.execute_local_purge(purge_id, "org1")
        api.execute_local_purge(purge_id, "org2")

        api.submit_vpc(purge_id, payload_hash, "private-db-check-passed", "org1")
        api.submit_vpc(purge_id, payload_hash, "private-db-check-passed", "org2")

        api.finalize_purge(purge_id, "org1")
        row["workflow_finalized"] = True

        # Query audit trail components and measure query latency
        total_start = time.perf_counter()

        purge_request_resp, row["purge_request_query_ms"] = timed_call(
            lambda: api.get_purge_request(purge_id, org="org1")
        )
        vpcs_resp, row["vpcs_query_ms"] = timed_call(
            lambda: api.get_vpcs(purge_id, org="org1")
        )
        purge_record_resp, row["purge_record_query_ms"] = timed_call(
            lambda: api.get_purge_record(purge_id, org="org1")
        )
        public_after_resp, row["public_record_query_ms"] = timed_call(
            lambda: api.read_public(patient_id, visit_id, org="org1")
        )

        row["total_audit_query_ms"] = round((time.perf_counter() - total_start) * 1000.0, 3)

        purge_request = purge_request_resp["data"]
        vpcs = vpcs_resp["data"]
        purge_record = purge_record_resp["data"]
        public_after = public_after_resp["data"]

        # 1) Purge request checks
        row["purge_request_present"] = purge_request is not None
        if purge_request:
            row["purge_request_status_finalized"] = purge_request.get("status") == "FINALIZED"
            approvals = sorted(purge_request.get("approvals", []))
            row["purge_request_approvals_complete"] = approvals == ["Org1MSP", "Org2MSP"]

        # 2) VPC checks
        row["vpc_records_present"] = isinstance(vpcs, list) and len(vpcs) == 2
        if isinstance(vpcs, list) and len(vpcs) == 2:
            orgs = sorted([v.get("orgMsp", "") for v in vpcs])
            row["vpc_orgs_complete"] = orgs == ["Org1MSP", "Org2MSP"]

            verified_flags = [bool(v.get("verified", False)) for v in vpcs]
            row["vpc_verified_complete"] = all(verified_flags)

            signature_fields_ok = True
            for v in vpcs:
                if not v.get("signedMessage"):
                    signature_fields_ok = False
                if not v.get("signatureB64"):
                    signature_fields_ok = False
                if not v.get("signatureAlgorithm"):
                    signature_fields_ok = False
                if not v.get("signerSubject"):
                    signature_fields_ok = False
                if not v.get("signerFingerprint"):
                    signature_fields_ok = False
            row["vpc_signature_fields_complete"] = signature_fields_ok

        # 3) Purge record checks
        row["purge_record_present"] = purge_record is not None
        if purge_record:
            required_orgs = sorted(purge_record.get("requiredOrgs", []))
            vpc_orgs = sorted(purge_record.get("vpcOrgs", []))
            row["purge_record_required_orgs_complete"] = required_orgs == ["Org1MSP", "Org2MSP"]
            row["purge_record_vpc_orgs_complete"] = vpc_orgs == ["Org1MSP", "Org2MSP"]

        # 4) Final public state
        row["public_state_final"] = (
            public_after.get("status") == "PURGED_FINAL" and public_after.get("purged") is True
        )

        row["audit_complete"] = all([
            row["workflow_finalized"],
            row["purge_request_present"],
            row["purge_request_status_finalized"],
            row["purge_request_approvals_complete"],
            row["vpc_records_present"],
            row["vpc_orgs_complete"],
            row["vpc_verified_complete"],
            row["vpc_signature_fields_complete"],
            row["purge_record_present"],
            row["purge_record_required_orgs_complete"],
            row["purge_record_vpc_orgs_complete"],
            row["public_state_final"],
        ])

        return row

    except Exception as exc:
        row["error"] = str(exc)
        return row


def main():
    parser = argparse.ArgumentParser(description="Evaluate auditability completeness.")
    parser.add_argument("--base-url", default="http://localhost:3000")
    parser.add_argument("--runs", type=int, default=20)
    parser.add_argument("--output", default="auditability_results.csv")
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
