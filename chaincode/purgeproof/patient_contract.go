package main

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"

	"github.com/hyperledger/fabric-contract-api-go/contractapi"
)

// CreatePatientRecord creates a new patient visit record.
//
// Public metadata is stored in world state.
// Sensitive medical payload is stored in the private data collection.
// The anti-resurrection marker is checked first so a finalized purged record
// cannot be recreated later with the same logical key.
func (s *SmartContract) CreatePatientRecord(
	ctx contractapi.TransactionContextInterface,
	patientID string,
	visitID string,
) error {
	logical := logicalKey(patientID, visitID)

	// Prevent re-creation of a logically purged record.
	anti, err := ctx.GetStub().GetState(antiResurrectionKey(logical))
	if err != nil {
		return err
	}
	if anti != nil {
		return fmt.Errorf("anti-resurrection rule: logical record %s has already been finalized as purged", logical)
	}

	// Prevent duplicate active record creation.
	existingPublic, err := ctx.GetStub().GetState(publicKey(logical))
	if err != nil {
		return err
	}
	if existingPublic != nil {
		return fmt.Errorf("record %s already exists", logical)
	}

	// Sensitive data must be passed through transient data.
	transient, err := ctx.GetStub().GetTransient()
	if err != nil {
		return err
	}
	privateJSON, ok := transient["private_properties"]
	if !ok || len(privateJSON) == 0 {
		return errors.New("transient field private_properties is required")
	}

	// Store a hash publicly so the private payload can be referenced/audited
	// without exposing its contents.
	hashBytes := sha256.Sum256(privateJSON)
	payloadHash := hex.EncodeToString(hashBytes[:])

	// Save the sensitive record into the private collection.
	if err := ctx.GetStub().PutPrivateData(privateCollection, logical, privateJSON); err != nil {
		return err
	}

	cid, err := s.clientID(ctx)
	if err != nil {
		return err
	}
	msp, err := s.clientMSP(ctx)
	if err != nil {
		return err
	}

	publicRec := PatientPublic{
		DocType:     "patientPublic",
		PatientID:   patientID,
		VisitID:     visitID,
		LogicalKey:  logical,
		PayloadHash: payloadHash,
		CreatedBy:   cid,
		CreatedMSP:  msp,
		CreatedAt:   nowUTC(),
		Status:      "ACTIVE",
		Purged:      false,
	}

	return s.putState(ctx, publicKey(logical), publicRec)
}

// ReadPublicRecord returns the public metadata for a patient visit.
func (s *SmartContract) ReadPublicRecord(
	ctx contractapi.TransactionContextInterface,
	patientID string,
	visitID string,
) (*PatientPublic, error) {
	return s.readPublic(ctx, logicalKey(patientID, visitID))
}

// ReadPrivateRecord returns the sensitive payload from the private collection.
// This is only available to organizations that are allowed to access that collection.
func (s *SmartContract) ReadPrivateRecord(
	ctx contractapi.TransactionContextInterface,
	patientID string,
	visitID string,
) (string, error) {
	logical := logicalKey(patientID, visitID)

	b, err := ctx.GetStub().GetPrivateData(privateCollection, logical)
	if err != nil {
		return "", err
	}
	if b == nil {
		return "", errors.New("private record not found")
	}

	return string(b), nil
}
