import * as grpc from '@grpc/grpc-js';
import { connect, hash, signers } from '@hyperledger/fabric-gateway';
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

function getOrgPeerConfig(org = 'org1', peer = 'peer0') {
  const upperOrg = org.toUpperCase();
  const upperPeer = peer.toUpperCase();

  if (!['ORG1', 'ORG2'].includes(upperOrg)) {
    throw new Error(`Unsupported org "${org}". Use "org1" or "org2".`);
  }

  if (!['PEER0', 'PEER1'].includes(upperPeer)) {
    throw new Error(`Unsupported peer "${peer}". Use "peer0" or "peer1".`);
  }

  return {
    mspId: requireEnv(`${upperOrg}_MSP_ID`, process.env[`${upperOrg}_MSP_ID`]),
    certPath: requireEnv(`${upperOrg}_CERT_PATH`, process.env[`${upperOrg}_CERT_PATH`]),
    keyDir: requireEnv(`${upperOrg}_KEY_DIR`, process.env[`${upperOrg}_KEY_DIR`]),
    tlsCertPath: requireEnv(
      `${upperOrg}_${upperPeer}_TLS_CERT_PATH`,
      process.env[`${upperOrg}_${upperPeer}_TLS_CERT_PATH`]
    ),
    peerEndpoint: requireEnv(
      `${upperOrg}_${upperPeer}_ENDPOINT`,
      process.env[`${upperOrg}_${upperPeer}_ENDPOINT`]
    ),
    peerHostAlias: requireEnv(
      `${upperOrg}_${upperPeer}_HOST_ALIAS`,
      process.env[`${upperOrg}_${upperPeer}_HOST_ALIAS`]
    ),
  };
}

async function firstFileInDirectory(dirPath) {
  const files = await fs.readdir(dirPath);
  const realFiles = files.filter(name => !name.startsWith('.'));

  if (!realFiles.length) {
    throw new Error(`No files found in directory: ${dirPath}`);
  }

  return path.join(dirPath, realFiles[0]);
}

async function resolveFileOrDirectory(pathOrDir) {
  const stat = await fs.stat(pathOrDir);

  if (stat.isDirectory()) {
    return await firstFileInDirectory(pathOrDir);
  }

  return pathOrDir;
}

async function newIdentity(cfg) {
  const certFile = await resolveFileOrDirectory(cfg.certPath);
  const credentials = await fs.readFile(certFile);

  return {
    mspId: cfg.mspId,
    credentials,
  };
}

async function newSigner(cfg) {
  const keyPath = await firstFileInDirectory(cfg.keyDir);
  const privateKeyPem = await fs.readFile(keyPath);
  const privateKey = crypto.createPrivateKey(privateKeyPem);
  return signers.newPrivateKeySigner(privateKey);
}

async function newGrpcConnection(cfg) {
  const tlsRootCert = await fs.readFile(cfg.tlsCertPath);
  const tlsCredentials = grpc.credentials.createSsl(tlsRootCert);

  return new grpc.Client(cfg.peerEndpoint, tlsCredentials, {
    'grpc.ssl_target_name_override': cfg.peerHostAlias,
    'grpc.default_authority': cfg.peerHostAlias,
    'grpc.keepalive_time_ms': 120000,
    'grpc.keepalive_timeout_ms': 20000,
    'grpc.max_receive_message_length': 20 * 1024 * 1024,
  });
}

export async function openContract(org = 'org1', peer = 'peer0') {
  const cfg = getOrgPeerConfig(org, peer);
  const channelName = requireEnv('CHANNEL_NAME', process.env.CHANNEL_NAME);
  const chaincodeName = requireEnv('CHAINCODE_NAME', process.env.CHAINCODE_NAME);

  const client = await newGrpcConnection(cfg);
  const identity = await newIdentity(cfg);
  const signer = await newSigner(cfg);

  const gateway = connect({
    client,
    identity,
    signer,
    hash: hash.sha256,
  });

  const network = gateway.getNetwork(channelName);
  const contract = network.getContract(chaincodeName);

  return { gateway, client, network, contract, cfg, channelName, chaincodeName };
}

export async function withContract(org, peer, fn) {
  const { gateway, client, contract, cfg, channelName, chaincodeName } = await openContract(org, peer);
  try {
    return await fn({ contract, cfg, channelName, chaincodeName });
  } finally {
    gateway.close();
    client.close();
  }
}