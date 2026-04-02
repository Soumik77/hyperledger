import express from 'express';
import dotenv from 'dotenv';
import path from 'path';
import { fileURLToPath } from 'url';
import cors from 'cors';
import { withContract } from './gateway.js';
import { signVPCForOrg } from './vpcSigner.js';

dotenv.config();

const app = express();
const port = Number(process.env.PORT || 3000);
const utf8Decoder = new TextDecoder();

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

app.use(cors());
app.use(express.json());
app.use(express.static(path.join(__dirname, '..', 'public')));

function parseFabricResult(resultBytes) {
  if (!resultBytes || resultBytes.length === 0) {
    return null;
  }

  const text = utf8Decoder.decode(resultBytes);

  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

function getRequiredEndorsingOrgs() {
  return ['Org1MSP', 'Org2MSP'];
}


function getOrg(req) {
  return req.query?.org || req.body?.org || 'org1';
}

function getPeer(req) {
  return 'peer0';
}

function getMspId(org) {
  return String(org).toLowerCase() === 'org2' ? 'Org2MSP' : 'Org1MSP';
}

function errorResponse(res, error, status = 500) {
  const message = error?.message || String(error);
  const details = error?.details || error?.cause?.details || null;

  console.error('API Error:', message);
  if (details) {
    console.error('Gateway details:', details);
  }

  return res.status(status).json({
    ok: false,
    error: message,
    details,
  });
}

app.get('/', (_req, res) => {
  res.sendFile(path.join(__dirname, '..', 'public', 'index.html'));
});

app.get('/health', (_req, res) => {
  res.json({ ok: true, service: 'purgeproof-api' });
});

app.get('/admin/health/:org', async (req, res) => {
  try {
    const org = req.params.org;
    const peer = getPeer(req);

    const data = await withContract(org, peer, async ({ contract, channelName, chaincodeName }) => {
      const result = await contract.evaluate('ListAllPurgeRequests');

      return {
        org,
        peer,
        channelName,
        chaincodeName,
        reachable: true,
        sampleType: Array.isArray(parseFabricResult(result))
          ? 'array'
          : typeof parseFabricResult(result),
      };
    });

    return res.json({ ok: true, data });
  } catch (error) {
    return errorResponse(res, error);
  }
});

/**
 * Create patient record.
 * Private payload is sent as transient data so it does not go to world state.
 */
app.post('/records', async (req, res) => {
  try {
    const { patientId, visitId, privateData } = req.body;
    const org = getOrg(req);

    if (!patientId || !visitId || !privateData) {
      return res.status(400).json({
        ok: false,
        error: 'patientId, visitId, and privateData are required',
      });
    }

    const result = await withContract(org, getPeer(req), async ({ contract }) => {
      return await contract.submit('CreatePatientRecord', {
        arguments: [patientId, visitId],
        transientData: {
          private_properties: Buffer.from(JSON.stringify(privateData)),
        },
        endorsingOrganizations: getRequiredEndorsingOrgs(),
      });
    });

    return res.json({
      ok: true,
      message: 'Patient record created',
      result: parseFabricResult(result),
    });
  } catch (error) {
    return errorResponse(res, error);
  }
});

/**
 * Read public record.
 */
app.get('/records/:patientId/:visitId/public', async (req, res) => {
  try {
    const { patientId, visitId } = req.params;

    const result = await withContract(getOrg(req), getPeer(req), async ({ contract }) => {
      return await contract.evaluate('ReadPublicRecord', {
        arguments: [patientId, visitId],
      });
    });

    return res.json({
      ok: true,
      data: parseFabricResult(result),
    });
  } catch (error) {
    return errorResponse(res, error);
  }
});

/**
 * Read private record.
 * Use org=org1 or org=org2 depending on which org should read.
 */
app.get('/records/:patientId/:visitId/private', async (req, res) => {
  try {
    const { patientId, visitId } = req.params;

    const result = await withContract(getOrg(req), getPeer(req), async ({ contract }) => {
      return await contract.evaluate('ReadPrivateRecord', {
        arguments: [patientId, visitId],
      });
    });

    return res.json({
      ok: true,
      data: parseFabricResult(result),
    });
  } catch (error) {
    return errorResponse(res, error);
  }
});

/**
 * List all public records for a patient.
 */
app.get('/patients/:patientId/records', async (req, res) => {
  try {
    const { patientId } = req.params;

    const result = await withContract(getOrg(req), getPeer(req), async ({ contract }) => {
      return await contract.evaluate('ListRecordsByPatient', {
        arguments: [patientId],
      });
    });

    return res.json({
      ok: true,
      data: parseFabricResult(result),
    });
  } catch (error) {
    return errorResponse(res, error);
  }
});

/**
 * Request purge.
 */
app.post('/purges/request', async (req, res) => {
  try {
    const { patientId, visitId, reason } = req.body;

    if (!patientId || !visitId || !reason) {
      return res.status(400).json({
        ok: false,
        error: 'patientId, visitId, and reason are required',
      });
    }

    const result = await withContract(getOrg(req), getPeer(req), async ({ contract }) => {
      return await contract.submit('RequestPurge', {
        arguments: [patientId, visitId, reason],
      });
    });

    return res.json({
      ok: true,
      purgeId: parseFabricResult(result),
    });
  } catch (error) {
    return errorResponse(res, error);
  }
});

/**
 * Approve purge as Org1 or Org2.
 */
app.post('/purges/:purgeId/approve', async (req, res) => {
  try {
    const { purgeId } = req.params;

    const result = await withContract(getOrg(req), getPeer(req), async ({ contract }) => {
      return await contract.submit('ApprovePurge', {
        arguments: [purgeId],
      });
    });

    return res.json({
      ok: true,
      message: 'Purge approved',
      result: parseFabricResult(result),
    });
  } catch (error) {
    return errorResponse(res, error);
  }
});

/**
 * Execute local purge as Org1 or Org2.
 */
app.post('/purges/:purgeId/execute-local', async (req, res) => {
  try {
    const { purgeId } = req.params;
    const org = getOrg(req);

    const result = await withContract(org, getPeer(req), async ({ contract }) => {
      return await contract.submit('ExecuteLocalPurge', {
        arguments: [purgeId],
        endorsingOrganizations: getRequiredEndorsingOrgs(),
      });
    });

    return res.json({
      ok: true,
      message: 'Local purge executed',
      result: parseFabricResult(result),
    });
  } catch (error) {
    return errorResponse(res, error);
  }
});

/**
 * Submit SIGNED VPC as Org1 or Org2.
 * Backend signs a canonical message using the org admin key,
 * then submits the signature to chaincode for on-chain verification.
 */
app.post('/purges/:purgeId/vpc', async (req, res) => {
  try {
    const { purgeId } = req.params;
    const { payloadHash, localCheck } = req.body;
    const org = getOrg(req);

    if (!payloadHash || !localCheck) {
      return res.status(400).json({
        ok: false,
        error: 'payloadHash and localCheck are required',
      });
    }

    const data = await withContract(org, getPeer(req), async ({ contract }) => {
      const purgeRequestBytes = await contract.evaluate('GetPurgeRequest', {
        arguments: [purgeId],
      });

      const purgeRequest = parseFabricResult(purgeRequestBytes);
      if (!purgeRequest?.logicalKey) {
        throw new Error('Could not resolve logicalKey for signed VPC');
      }

      const signed = await signVPCForOrg({
        org,
        purgeId,
        logicalKey: purgeRequest.logicalKey,
        payloadHash,
        localCheck,
      });

      const submitResult = await contract.submit('SubmitSignedVPC', {
        arguments: [purgeId, payloadHash, localCheck, signed.signatureB64],
        endorsingOrganizations: getRequiredEndorsingOrgs(),
      });

      return {
        txResult: parseFabricResult(submitResult),
        signatureAlgorithm: 'SHA256-detached-signature',
        signedMessage: signed.message,
        signatureB64: signed.signatureB64,
      };
    });

    return res.json({
      ok: true,
      message: 'Signed VPC submitted',
      data,
    });
  } catch (error) {
    return errorResponse(res, error);
  }
});

/**
 * Finalize purge.
 */
app.post('/purges/:purgeId/finalize', async (req, res) => {
  try {
    const { purgeId } = req.params;

    const result = await withContract(getOrg(req), getPeer(req), async ({ contract }) => {
      return await contract.submit('FinalizePurge', {
        arguments: [purgeId],
      });
    });

    return res.json({
      ok: true,
      message: 'Purge finalized',
      result: parseFabricResult(result),
    });
  } catch (error) {
    return errorResponse(res, error);
  }
});

/**
 * Audit/query endpoints
 */
app.get('/purges/requests', async (req, res) => {
  try {
    const result = await withContract(getOrg(req), getPeer(req), async ({ contract }) => {
      return await contract.evaluate('ListAllPurgeRequests');
    });

    return res.json({
      ok: true,
      data: parseFabricResult(result),
    });
  } catch (error) {
    return errorResponse(res, error);
  }
});

app.get('/purges/records', async (req, res) => {
  try {
    const result = await withContract(getOrg(req), getPeer(req), async ({ contract }) => {
      return await contract.evaluate('ListAllPurgeRecords');
    });

    return res.json({
      ok: true,
      data: parseFabricResult(result),
    });
  } catch (error) {
    return errorResponse(res, error);
  }
});

app.get('/purges/:purgeId/request', async (req, res) => {
  try {
    const { purgeId } = req.params;

    const result = await withContract(getOrg(req), getPeer(req), async ({ contract }) => {
      return await contract.evaluate('GetPurgeRequest', {
        arguments: [purgeId],
      });
    });

    return res.json({
      ok: true,
      data: parseFabricResult(result),
    });
  } catch (error) {
    return errorResponse(res, error);
  }
});

app.get('/purges/:purgeId/record', async (req, res) => {
  try {
    const { purgeId } = req.params;

    const result = await withContract(getOrg(req), getPeer(req), async ({ contract }) => {
      return await contract.evaluate('GetPurgeRecord', {
        arguments: [purgeId],
      });
    });

    return res.json({
      ok: true,
      data: parseFabricResult(result),
    });
  } catch (error) {
    return errorResponse(res, error);
  }
});

app.get('/purges/:purgeId/vpcs', async (req, res) => {
  try {
    const { purgeId } = req.params;

    const result = await withContract(getOrg(req), getPeer(req), async ({ contract }) => {
      return await contract.evaluate('GetVPCsByPurgeID', {
        arguments: [purgeId],
      });
    });

    return res.json({
      ok: true,
      data: parseFabricResult(result),
    });
  } catch (error) {
    return errorResponse(res, error);
  }
});

app.use((req, res) => {
  res.status(404).json({
    ok: false,
    error: `Route not found: ${req.method} ${req.originalUrl}`,
  });
});

app.use((err, req, res, next) => {
  console.error('Unhandled Express error:', err);
  res.status(500).json({
    ok: false,
    error: err?.message || 'Internal server error',
  });
});

app.listen(port, () => {
  console.log(`PurgeProof API listening on http://localhost:${port}`);
});