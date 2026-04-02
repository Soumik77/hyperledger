import crypto from 'crypto';
import { promises as fs } from 'fs';
import path from 'path';
import dotenv from 'dotenv';

dotenv.config();

function requireEnv(name, value) {
  if (!value) {
    throw new Error(`Missing required environment variable: ${name}`);
  }
  return value;
}

function getSigningConfig(org = 'org1') {
  const upper = org.toUpperCase();

  if (!['ORG1', 'ORG2'].includes(upper)) {
    throw new Error(`Unsupported org "${org}". Use "org1" or "org2".`);
  }

  return {
    mspId: requireEnv(`${upper}_MSP_ID`, process.env[`${upper}_MSP_ID`]),
    keyDir: requireEnv(`${upper}_KEY_DIR`, process.env[`${upper}_KEY_DIR`]),
  };
}

async function firstFileInDirectory(dirPath) {
  const files = await fs.readdir(dirPath);
  const realFiles = files.filter(name => !name.startsWith('.'));

  if (!realFiles.length) {
    throw new Error(`No key files found in directory: ${dirPath}`);
  }

  return path.join(dirPath, realFiles[0]);
}

// This function MUST match the canonicalVPCMessage() function in chaincode/common.go.
export function canonicalVPCMessage({ purgeId, logicalKey, payloadHash, localCheck, orgMsp }) {
  return [
    'PurgeProof-VPC-v1',
    `purgeId=${purgeId}`,
    `logicalKey=${logicalKey}`,
    `payloadHash=${payloadHash}`,
    `localCheck=${localCheck}`,
    `orgMsp=${orgMsp}`,
  ].join('\n');
}

export async function signVPCForOrg({ org, purgeId, logicalKey, payloadHash, localCheck }) {
  const cfg = getSigningConfig(org);
  const keyPath = await firstFileInDirectory(cfg.keyDir);
  const privateKeyPem = await fs.readFile(keyPath);
  const privateKey = crypto.createPrivateKey(privateKeyPem);

  const message = canonicalVPCMessage({
    purgeId,
    logicalKey,
    payloadHash,
    localCheck,
    orgMsp: cfg.mspId,
  });

  const signatureB64 = crypto
    .sign('sha256', Buffer.from(message, 'utf8'), privateKey)
    .toString('base64');

  return {
    orgMsp: cfg.mspId,
    message,
    signatureB64,
  };
}