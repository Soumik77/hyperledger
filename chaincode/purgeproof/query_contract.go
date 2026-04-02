package main

import (
	"encoding/json"
	"errors"
	"fmt"

	"github.com/hyperledger/fabric-contract-api-go/contractapi"
)

// GetPurgeRequest returns the stored purge request object for a given purge ID.
func (s *SmartContract) GetPurgeRequest(
	ctx contractapi.TransactionContextInterface,
	purgeID string,
) (*PurgeRequest, error) {
	return s.readPurgeRequest(ctx, purgeID)
}

// GetPurgeRecord returns the finalized purge record for a given purge ID.
func (s *SmartContract) GetPurgeRecord(
	ctx contractapi.TransactionContextInterface,
	purgeID string,
) (*PurgeRecord, error) {
	return s.readPurgeRecord(ctx, purgeID)
}

// GetVPCsByPurgeID returns all VPC submissions for one purge ID.
// It scans the world state using the VPC key prefix.
func (s *SmartContract) GetVPCsByPurgeID(
	ctx contractapi.TransactionContextInterface,
	purgeID string,
) ([]*VPCRecord, error) {
	prefix := fmt.Sprintf("vpc:%s:", purgeID)
	startKey := prefix
	endKey := prefix + "\uffff"

	iter, err := ctx.GetStub().GetStateByRange(startKey, endKey)
	if err != nil {
		return nil, err
	}
	defer iter.Close()

	records := []*VPCRecord{}
	for iter.HasNext() {
		kv, err := iter.Next()
		if err != nil {
			return nil, err
		}

		var rec VPCRecord
		if err := json.Unmarshal(kv.Value, &rec); err != nil {
			return nil, err
		}
		records = append(records, &rec)
	}

	return records, nil
}

// ListRecordsByPatient returns all public visit records for one patient.
// It uses the public record key prefix based on the patient ID.
func (s *SmartContract) ListRecordsByPatient(
	ctx contractapi.TransactionContextInterface,
	patientID string,
) ([]*PatientPublic, error) {
	prefix := fmt.Sprintf("public:patient:%s:visit:", patientID)
	startKey := prefix
	endKey := prefix + "\uffff"

	iter, err := ctx.GetStub().GetStateByRange(startKey, endKey)
	if err != nil {
		return nil, err
	}
	defer iter.Close()

	records := []*PatientPublic{}
	for iter.HasNext() {
		kv, err := iter.Next()
		if err != nil {
			return nil, err
		}

		var rec PatientPublic
		if err := json.Unmarshal(kv.Value, &rec); err != nil {
			return nil, err
		}
		records = append(records, &rec)
	}

	if len(records) == 0 {
		return nil, errors.New("no public records found for the given patient")
	}

	return records, nil
}

// ListAllPurgeRequests returns every purge request stored in world state.
// This is useful when you forgot the PurgeID and want to inspect all requests.
func (s *SmartContract) ListAllPurgeRequests(
	ctx contractapi.TransactionContextInterface,
) ([]*PurgeRequest, error) {
	// All purge request keys start with: purgeRequest:
	startKey := "purgeRequest:"
	endKey := "purgeRequest:\uffff"

	iter, err := ctx.GetStub().GetStateByRange(startKey, endKey)
	if err != nil {
		return nil, err
	}
	defer iter.Close()

	requests := []*PurgeRequest{}
	for iter.HasNext() {
		kv, err := iter.Next()
		if err != nil {
			return nil, err
		}

		var req PurgeRequest
		if err := json.Unmarshal(kv.Value, &req); err != nil {
			return nil, err
		}

		requests = append(requests, &req)
	}

	return requests, nil
}

// ListAllPurgeRecords returns every finalized purge record stored in world state.
// This is useful for audit dashboards and evaluation scripts.
func (s *SmartContract) ListAllPurgeRecords(
	ctx contractapi.TransactionContextInterface,
) ([]*PurgeRecord, error) {
	startKey := "purgeRecord:"
	endKey := "purgeRecord:\uffff"

	iter, err := ctx.GetStub().GetStateByRange(startKey, endKey)
	if err != nil {
		return nil, err
	}
	defer iter.Close()

	records := []*PurgeRecord{}
	for iter.HasNext() {
		kv, err := iter.Next()
		if err != nil {
			return nil, err
		}

		var rec PurgeRecord
		if err := json.Unmarshal(kv.Value, &rec); err != nil {
			return nil, err
		}
		records = append(records, &rec)
	}

	return records, nil
}
