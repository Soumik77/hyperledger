package main

// PatientPublic stores the public metadata of a patient visit.
// The sensitive medical payload is kept in the private data collection.
type PatientPublic struct {
	DocType     string `json:"docType"`
	PatientID   string `json:"patientId"`
	VisitID     string `json:"visitId"`
	LogicalKey  string `json:"logicalKey"`
	PayloadHash string `json:"payloadHash"`
	CreatedBy   string `json:"createdBy"`
	CreatedMSP  string `json:"createdMsp"`
	CreatedAt   string `json:"createdAt"`
	Status      string `json:"status"`
	Purged      bool   `json:"purged"`
}

// PurgeRequest represents a request to purge a patient record.
// It captures who requested the purge, why it was requested,
// and which organizations have approved it.
type PurgeRequest struct {
	DocType      string   `json:"docType"`
	PurgeID      string   `json:"purgeId"`
	LogicalKey   string   `json:"logicalKey"`
	Reason       string   `json:"reason"`
	RequestedBy  string   `json:"requestedBy"`
	RequestedMSP string   `json:"requestedMsp"`
	RequestedAt  string   `json:"requestedAt"`
	Status       string   `json:"status"`
	Approvals    []string `json:"approvals"`
}

// VPCRecord represents a Verifiable Purge Certificate submitted by one org.
// In this MVP, it stores the org identity, submitter, payload hash, and local check.
type VPCRecord struct {
	DocType            string `json:"docType"`
	PurgeID            string `json:"purgeId"`
	OrgMSP             string `json:"orgMsp"`
	SubmitterID        string `json:"submitterId"`
	PayloadHash        string `json:"payloadHash"`
	LocalCheck         string `json:"localCheck"`
	SignedMessage      string `json:"signedMessage"`
	SignatureB64       string `json:"signatureB64"`
	SignatureAlgorithm string `json:"signatureAlgorithm"`
	SignerSubject      string `json:"signerSubject"`
	SignerFingerprint  string `json:"signerFingerprint"`
	Verified           bool   `json:"verified"`
	SubmittedAt        string `json:"submittedAt"`
	SubmittedTx        string `json:"submittedTx"`
}

// PurgeRecord is the final on-chain audit object created after a purge is finalized.
// It shows which orgs were required and which orgs submitted VPCs.
type PurgeRecord struct {
	DocType      string   `json:"docType"`
	PurgeID      string   `json:"purgeId"`
	LogicalKey   string   `json:"logicalKey"`
	RequiredOrgs []string `json:"requiredOrgs"`
	VPCOrgs      []string `json:"vpcOrgs"`
	FinalizedAt  string   `json:"finalizedAt"`
	FinalizedBy  string   `json:"finalizedBy"`
	FinalizedMSP string   `json:"finalizedMsp"`
}
