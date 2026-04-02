package main

import "fmt"

// privateCollection is the fabric private data collection
// that stores sensitive patient payloads
const privateCollection = "patientSensitiveCollection"

// requiredOrgs defines the organizations that must approve and certify a purge
func requiredOrgs() []string {
	return []string{"Org1MSP", "Org2MSP"}
}

// LogicalKey creates the canonical logical key for a patient visit
func logicalKey(patientID, visitID string) string {
	return fmt.Sprintf("patient:%s:visit:%s", patientID, visitID)
}

// publicKey stores the public metadata record.
func publicKey(logical string) string {
	return "public:" + logical
}

// purgeRequestKey stores a purge request object
func purgeRequestKey(purgeID string) string {
	return "purgeRequest:" + purgeID
}

// purgeRecordKey stores the final purge record object.
func purgeRecordKey(purgeID string) string {
	return "purgeRecord:" + purgeID
}

// antiResurrectionKey stores a marker that prevents a logically purged record
// from being recreated later with the same logical key
func antiResurrectionKey(logical string) string {
	return "purgedLogicalKey" + logical
}

// vpcKey stores a VPC submission for one purge and one orgs
func vpcKey(purgeID, orgMSP string) string {
	return fmt.Sprintf("vpc:%s:%s", purgeID, orgMSP)
}
