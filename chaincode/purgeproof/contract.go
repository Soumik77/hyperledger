package main

import "github.com/hyperledger/fabric-contract-api-go/contractapi"

// All transaction functions are implemented as methods on this struct
type SmartContract struct {
	contractapi.Contract
}
