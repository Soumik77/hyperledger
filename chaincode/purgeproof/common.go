package main

import (
	"crypto"
	"crypto/ecdsa"
	"crypto/rsa"
	"crypto/sha256"
	"crypto/x509"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"encoding/pem"
	"errors"
	"fmt"
	"sort"
	"time"

	proto "github.com/golang/protobuf/proto"
	"github.com/hyperledger/fabric-contract-api-go/contractapi"
	msp "github.com/hyperledger/fabric-protos-go/msp"
)

// nowUTC returns the current UTC time in RFC3339 format.
func nowUTC() string {
	return time.Now().UTC().Format(time.RFC3339)
}

// contains checks whether a string exists inside a slice.
func contains(xs []string, x string) bool {
	for _, v := range xs {
		if v == x {
			return true
		}
	}
	return false
}

// sortedUnique removes duplicates and returns the values in sorted order.
func sortedUnique(xs []string) []string {
	m := map[string]struct{}{}
	for _, x := range xs {
		m[x] = struct{}{}
	}

	out := make([]string, 0, len(m))
	for k := range m {
		out = append(out, k)
	}

	sort.Strings(out)
	return out
}

// clientID returns the Fabric client identity string of the invoker.
func (s *SmartContract) clientID(ctx contractapi.TransactionContextInterface) (string, error) {
	return ctx.GetClientIdentity().GetID()
}

// clientMSP returns the MSP ID of the invoking client's organization.
func (s *SmartContract) clientMSP(ctx contractapi.TransactionContextInterface) (string, error) {
	return ctx.GetClientIdentity().GetMSPID()
}

// putState marshals a Go struct and stores it under the given world-state key.
func (s *SmartContract) putState(ctx contractapi.TransactionContextInterface, key string, value interface{}) error {
	b, err := json.Marshal(value)
	if err != nil {
		return err
	}
	return ctx.GetStub().PutState(key, b)
}

// readPublic loads a PatientPublic record by logical key.
func (s *SmartContract) readPublic(ctx contractapi.TransactionContextInterface, logical string) (*PatientPublic, error) {
	b, err := ctx.GetStub().GetState(publicKey(logical))
	if err != nil {
		return nil, err
	}
	if b == nil {
		return nil, errors.New("public record not found")
	}

	var rec PatientPublic
	if err := json.Unmarshal(b, &rec); err != nil {
		return nil, err
	}
	return &rec, nil
}

// readPurgeRequest loads a PurgeRequest by purge ID.
func (s *SmartContract) readPurgeRequest(ctx contractapi.TransactionContextInterface, purgeID string) (*PurgeRequest, error) {
	b, err := ctx.GetStub().GetState(purgeRequestKey(purgeID))
	if err != nil {
		return nil, err
	}
	if b == nil {
		return nil, errors.New("purge request not found")
	}

	var req PurgeRequest
	if err := json.Unmarshal(b, &req); err != nil {
		return nil, err
	}
	return &req, nil
}

// readPurgeRecord loads a finalized PurgeRecord by purge ID.
func (s *SmartContract) readPurgeRecord(ctx contractapi.TransactionContextInterface, purgeID string) (*PurgeRecord, error) {
	b, err := ctx.GetStub().GetState(purgeRecordKey(purgeID))
	if err != nil {
		return nil, err
	}
	if b == nil {
		return nil, errors.New("purge record not found")
	}

	var rec PurgeRecord
	if err := json.Unmarshal(b, &rec); err != nil {
		return nil, err
	}
	return &rec, nil
}

// canonicalVPCMessage defines the exact string that must be signed off-chain
// and verified on-chain. Both backend and chaincode must use the same format.
func canonicalVPCMessage(purgeID, logicalKey, payloadHash, localCheck, orgMSP string) string {
	return fmt.Sprintf(
		"PurgeProof-VPC-v1\npurgeId=%s\nlogicalKey=%s\npayloadHash=%s\nlocalCheck=%s\norgMsp=%s",
		purgeID,
		logicalKey,
		payloadHash,
		localCheck,
		orgMSP,
	)
}

// clientCertificate extracts the invoker certificate from the transaction creator.
func (s *SmartContract) clientCertificate(ctx contractapi.TransactionContextInterface) (*x509.Certificate, error) {
	creatorBytes, err := ctx.GetStub().GetCreator()
	if err != nil {
		return nil, err
	}

	serializedIdentity := &msp.SerializedIdentity{}
	if err := proto.Unmarshal(creatorBytes, serializedIdentity); err != nil {
		return nil, fmt.Errorf("failed to unmarshal serialized identity: %w", err)
	}

	block, _ := pem.Decode(serializedIdentity.IdBytes)
	var certBytes []byte
	if block != nil {
		certBytes = block.Bytes
	} else {
		certBytes = serializedIdentity.IdBytes
	}

	cert, err := x509.ParseCertificate(certBytes)
	if err != nil {
		return nil, fmt.Errorf("failed to parse client certificate: %w", err)
	}

	return cert, nil
}

// certFingerprintSHA256 returns a hex SHA-256 fingerprint of the certificate.
func certFingerprintSHA256(cert *x509.Certificate) string {
	sum := sha256.Sum256(cert.Raw)
	return hex.EncodeToString(sum[:])
}

// verifyDetachedSignature verifies a base64-encoded detached signature over the given message.
// It supports the common Fabric test-network ECDSA certs and also RSA.
func verifyDetachedSignature(cert *x509.Certificate, message, signatureB64 string) (bool, string, error) {
	if signatureB64 == "" {
		return false, "", errors.New("signature must not be empty")
	}

	sigBytes, err := base64.StdEncoding.DecodeString(signatureB64)
	if err != nil {
		return false, "", fmt.Errorf("invalid base64 signature: %w", err)
	}

	hashBytes := sha256.Sum256([]byte(message))

	switch pub := cert.PublicKey.(type) {
	case *ecdsa.PublicKey:
		ok := ecdsa.VerifyASN1(pub, hashBytes[:], sigBytes)
		return ok, "SHA256-ECDSA", nil

	case *rsa.PublicKey:
		err := rsa.VerifyPKCS1v15(pub, crypto.SHA256, hashBytes[:], sigBytes)
		if err != nil {
			return false, "SHA256-RSA", nil
		}
		return true, "SHA256-RSA", nil

	default:
		return false, "", fmt.Errorf("unsupported public key type: %T", cert.PublicKey)
	}
}
