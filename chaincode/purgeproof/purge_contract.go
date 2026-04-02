package main

import (
	"errors"
	"fmt"

	"github.com/hyperledger/fabric-contract-api-go/contractapi"
)

// RequestPurge starts the purge workflow for a patient visit.
// The request is stored in world state and the public record status is updated.
func (s *SmartContract) RequestPurge(
	ctx contractapi.TransactionContextInterface,
	patientID string,
	visitID string,
	reason string,
) (string, error) {
	logical := logicalKey(patientID, visitID)

	pub, err := s.readPublic(ctx, logical)
	if err != nil {
		return "", err
	}
	if pub.Purged {
		return "", errors.New("record already purged")
	}

	cid, err := s.clientID(ctx)
	if err != nil {
		return "", err
	}
	msp, err := s.clientMSP(ctx)
	if err != nil {
		return "", err
	}

	// Use the transaction ID as the purge request ID.
	purgeID := ctx.GetStub().GetTxID()

	req := PurgeRequest{
		DocType:      "purgeRequest",
		PurgeID:      purgeID,
		LogicalKey:   logical,
		Reason:       reason,
		RequestedBy:  cid,
		RequestedMSP: msp,
		RequestedAt:  nowUTC(),
		Status:       "REQUESTED",
		Approvals:    []string{},
	}

	pub.Status = "PURGE_REQUESTED"

	if err := s.putState(ctx, purgeRequestKey(purgeID), req); err != nil {
		return "", err
	}
	if err := s.putState(ctx, publicKey(logical), pub); err != nil {
		return "", err
	}

	return purgeID, nil
}

// ApprovePurge records approval from one required organization.
// When all required organizations approve, the request status becomes APPROVED.
func (s *SmartContract) ApprovePurge(
	ctx contractapi.TransactionContextInterface,
	purgeID string,
) error {
	req, err := s.readPurgeRequest(ctx, purgeID)
	if err != nil {
		return err
	}

	msp, err := s.clientMSP(ctx)
	if err != nil {
		return err
	}
	if !contains(requiredOrgs(), msp) {
		return fmt.Errorf("%s is not an allowed approving org", msp)
	}

	if !contains(req.Approvals, msp) {
		req.Approvals = append(req.Approvals, msp)
		req.Approvals = sortedUnique(req.Approvals)
	}

	if len(req.Approvals) == len(requiredOrgs()) {
		req.Status = "APPROVED"
	}

	return s.putState(ctx, purgeRequestKey(purgeID), req)
}

// ExecuteLocalPurge removes the sensitive payload from the private data collection.
// This is only allowed after the purge request is fully approved.
func (s *SmartContract) ExecuteLocalPurge(
	ctx contractapi.TransactionContextInterface,
	purgeID string,
) error {
	req, err := s.readPurgeRequest(ctx, purgeID)
	if err != nil {
		return err
	}
	if req.Status != "APPROVED" {
		return errors.New("purge request is not yet approved by all required orgs")
	}

	if err := ctx.GetStub().PurgePrivateData(privateCollection, req.LogicalKey); err != nil {
		return err
	}

	pub, err := s.readPublic(ctx, req.LogicalKey)
	if err != nil {
		return err
	}
	pub.Status = "PURGING"

	return s.putState(ctx, publicKey(req.LogicalKey), pub)
}

// SubmitSignedVPC stores a signed Verifiable Purge Certificate.
// The backend signs a canonical VPC message off-chain using the org admin key.
// The chaincode reconstructs the same message and verifies the signature
// against the invoker's X.509 certificate before accepting the VPC.
func (s *SmartContract) SubmitSignedVPC(
	ctx contractapi.TransactionContextInterface,
	purgeID string,
	payloadHash string,
	localCheck string,
	signatureB64 string,
) error {
	req, err := s.readPurgeRequest(ctx, purgeID)
	if err != nil {
		return err
	}
	if req.Status != "APPROVED" {
		return errors.New("purge request must be approved before submitting signed VPCs")
	}

	// Do not allow VPC submission after finalization.
	existingPurgeRecordBytes, err := ctx.GetStub().GetState(purgeRecordKey(purgeID))
	if err != nil {
		return err
	}
	if existingPurgeRecordBytes != nil {
		return errors.New("purge already finalized; no more VPC submissions allowed")
	}

	cid, err := s.clientID(ctx)
	if err != nil {
		return err
	}
	msp, err := s.clientMSP(ctx)
	if err != nil {
		return err
	}
	if !contains(requiredOrgs(), msp) {
		return fmt.Errorf("%s is not an allowed org for signed VPC submission", msp)
	}

	// Reject duplicate VPC submission from the same org.
	existingVPCBytes, err := ctx.GetStub().GetState(vpcKey(purgeID, msp))
	if err != nil {
		return err
	}
	if existingVPCBytes != nil {
		return fmt.Errorf("VPC already submitted by org %s for purge %s", msp, purgeID)
	}

	// Check payload hash against the original public record.
	pub, err := s.readPublic(ctx, req.LogicalKey)
	if err != nil {
		return err
	}
	if payloadHash == "" {
		return errors.New("payloadHash must not be empty")
	}
	if payloadHash != pub.PayloadHash {
		return fmt.Errorf("payloadHash mismatch: expected %s, got %s", pub.PayloadHash, payloadHash)
	}

	// Ensure local private data has already been purged before certification.
	localPrivateBytes, err := ctx.GetStub().GetPrivateData(privateCollection, req.LogicalKey)
	if err != nil {
		return err
	}
	if localPrivateBytes != nil {
		return errors.New("local private payload still exists; execute local purge before submitting signed VPC")
	}

	if localCheck == "" {
		return errors.New("localCheck must not be empty")
	}

	// Build the canonical message and verify the detached signature.
	signedMessage := canonicalVPCMessage(purgeID, req.LogicalKey, payloadHash, localCheck, msp)

	cert, err := s.clientCertificate(ctx)
	if err != nil {
		return err
	}

	verified, signatureAlgorithm, err := verifyDetachedSignature(cert, signedMessage, signatureB64)
	if err != nil {
		return err
	}
	if !verified {
		return errors.New("invalid signed VPC: signature verification failed")
	}

	vpc := VPCRecord{
		DocType:            "vpcRecord",
		PurgeID:            purgeID,
		OrgMSP:             msp,
		SubmitterID:        cid,
		PayloadHash:        payloadHash,
		LocalCheck:         localCheck,
		SignedMessage:      signedMessage,
		SignatureB64:       signatureB64,
		SignatureAlgorithm: signatureAlgorithm,
		SignerSubject:      cert.Subject.String(),
		SignerFingerprint:  certFingerprintSHA256(cert),
		Verified:           true,
		SubmittedAt:        nowUTC(),
		SubmittedTx:        ctx.GetStub().GetTxID(),
	}

	return s.putState(ctx, vpcKey(purgeID, msp), vpc)
}

// SubmitVPC is kept only for backward compatibility.
// In the signed-VPC version of the project, unsigned submissions are disabled.
func (s *SmartContract) SubmitVPC(
	ctx contractapi.TransactionContextInterface,
	purgeID string,
	payloadHash string,
	localCheck string,
) error {
	return errors.New("unsigned VPC submission is disabled; use SubmitSignedVPC")
}

// FinalizePurge creates the final purge record, marks the public record as purged,
// updates the purge request status to FINALIZED, and writes the anti-resurrection marker.
//
// Hardening added here:
// 1. do not finalize twice
// 2. verify VPC quorum explicitly
// 3. persist FINALIZED state back into the PurgeRequest object
func (s *SmartContract) FinalizePurge(
	ctx contractapi.TransactionContextInterface,
	purgeID string,
) error {
	req, err := s.readPurgeRequest(ctx, purgeID)
	if err != nil {
		return err
	}
	if req.Status != "APPROVED" {
		return errors.New("purge request must be APPROVED before finalization")
	}

	// Prevent double finalization.
	existingPurgeRecordBytes, err := ctx.GetStub().GetState(purgeRecordKey(purgeID))
	if err != nil {
		return err
	}
	if existingPurgeRecordBytes != nil {
		return errors.New("purge already finalized")
	}

	found := []string{}
	for _, org := range requiredOrgs() {
		b, err := ctx.GetStub().GetState(vpcKey(purgeID, org))
		if err != nil {
			return err
		}
		if b != nil {
			found = append(found, org)
		}
	}
	found = sortedUnique(found)

	if len(found) != len(requiredOrgs()) {
		return fmt.Errorf("cannot finalize purge: VPC quorum not met, found=%v required=%v", found, requiredOrgs())
	}

	cid, err := s.clientID(ctx)
	if err != nil {
		return err
	}
	msp, err := s.clientMSP(ctx)
	if err != nil {
		return err
	}

	record := PurgeRecord{
		DocType:      "purgeRecord",
		PurgeID:      purgeID,
		LogicalKey:   req.LogicalKey,
		RequiredOrgs: requiredOrgs(),
		VPCOrgs:      found,
		FinalizedAt:  nowUTC(),
		FinalizedBy:  cid,
		FinalizedMSP: msp,
	}

	pub, err := s.readPublic(ctx, req.LogicalKey)
	if err != nil {
		return err
	}
	pub.Status = "PURGED_FINAL"
	pub.Purged = true

	// Mark the request as finalized too, so audit queries show the final lifecycle state.
	req.Status = "FINALIZED"

	if err := s.putState(ctx, purgeRecordKey(purgeID), record); err != nil {
		return err
	}
	if err := ctx.GetStub().PutState(antiResurrectionKey(req.LogicalKey), []byte(nowUTC())); err != nil {
		return err
	}
	if err := s.putState(ctx, publicKey(req.LogicalKey), pub); err != nil {
		return err
	}
	return s.putState(ctx, purgeRequestKey(purgeID), req)
}
