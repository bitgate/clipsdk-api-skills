#!/usr/bin/env node
import assert from "node:assert/strict";
import crypto from "node:crypto";
import http from "node:http";

const MAX_AGE_SECONDS = 300;
const MAX_BODY_BYTES = 2 * 1024 * 1024;

// We parse t=<unix>,v1=<hex> from Clipsdk-Signature and verify HMAC-SHA256 over "<t>.<rawBody>"
export function verifyClipsdkSignature(rawBody, signatureHeader, secret, { nowSeconds = Math.floor(Date.now() / 1000), maxAgeSeconds = MAX_AGE_SECONDS } = {}) {
  if (typeof signatureHeader !== "string" || !secret) return { ok: false, reason: "missing_signature_or_secret" };

  let timestamp = null;
  const signatures = [];
  for (const part of signatureHeader.split(",")) {
    const [key, value] = part.trim().split("=", 2);
    if (key === "t") timestamp = value;
    if (key === "v1" && value) signatures.push(value);
  }

  const tsNum = Number(timestamp);
  if (!timestamp || !Number.isInteger(tsNum) || signatures.length === 0) {
    return { ok: false, reason: "malformed_signature_header" };
  }

  if (Math.abs(nowSeconds - tsNum) > maxAgeSeconds) {
    return { ok: false, reason: "timestamp_outside_tolerance" };
  }

  const rawText = Buffer.isBuffer(rawBody) ? rawBody.toString("utf8") : String(rawBody);
  const expectedHex = crypto.createHmac("sha256", secret).update(`${timestamp}.${rawText}`).digest("hex");
  const expectedBuf = Buffer.from(expectedHex, "hex");

  for (const candidateHex of signatures) {
    if (!/^[0-9a-fA-F]{64}$/.test(candidateHex)) continue;
    const actualBuf = Buffer.from(candidateHex, "hex");
    if (actualBuf.length === expectedBuf.length && crypto.timingSafeEqual(actualBuf, expectedBuf)) {
      return { ok: true, timestamp: tsNum };
    }
  }

  return { ok: false, reason: "signature_mismatch" };
}

export function signClipsdkPayload(rawBody, secret, timestamp = Math.floor(Date.now() / 1000)) {
  const rawText = Buffer.isBuffer(rawBody) ? rawBody.toString("utf8") : String(rawBody);
  const digest = crypto.createHmac("sha256", secret).update(`${timestamp}.${rawText}`).digest("hex");
  return `t=${timestamp},v1=${digest}`;
}

function runSelfTest() {
  const secret = "whsec_test_clipsdk_secret";
  const now = 1_796_565_600;
  const payload = JSON.stringify({ event: "job.succeeded", job: { id: "job_0123456789abcdefghij", status: "succeeded" } });

  const validSig = signClipsdkPayload(payload, secret, now - 30);
  assert.deepEqual(verifyClipsdkSignature(payload, validSig, secret, { nowSeconds: now }), { ok: true, timestamp: now - 30 });

  const staleSig = signClipsdkPayload(payload, secret, now - 301);
  assert.equal(verifyClipsdkSignature(payload, staleSig, secret, { nowSeconds: now }).reason, "timestamp_outside_tolerance");

  const tampered = verifyClipsdkSignature(`${payload} `, validSig, secret, { nowSeconds: now });
  assert.equal(tampered.ok, false);
  assert.equal(tampered.reason, "signature_mismatch");

  console.log("webhook_verify self-test passed");
}

function startServer() {
  const secret = (process.env.CLIPSDK_WEBHOOK_SECRET || "").trim();
  if (!secret) {
    console.error("error: set CLIPSDK_WEBHOOK_SECRET before starting the webhook server (or pass --self-test)");
    process.exit(1);
  }

  const port = Number(process.env.PORT || 8787);
  const seenDeliveries = new Set();

  const server = http.createServer(async (req, res) => {
    if (req.method !== "POST") {
      res.writeHead(405).end("Method Not Allowed");
      return;
    }

    // We buffer the raw bytes verbatim because re-serializing JSON breaks signature verification
    const chunks = [];
    let totalBytes = 0;
    for await (const chunk of req) {
      totalBytes += chunk.length;
      if (totalBytes > MAX_BODY_BYTES) {
        res.writeHead(413).end("Payload Too Large");
        return;
      }
      chunks.push(chunk);
    }

    const rawBody = Buffer.concat(chunks);
    const sigHeader = req.headers["clipsdk-signature"];
    const verified = verifyClipsdkSignature(rawBody, Array.isArray(sigHeader) ? sigHeader[0] : sigHeader, secret);
    if (!verified.ok) {
      res.writeHead(401, { "Content-Type": "application/json" }).end(JSON.stringify({ error: verified.reason }));
      return;
    }

    const idempotencyKey = String(req.headers["idempotency-key"] || "");
    const jobId = String(req.headers["clipsdk-job-id"] || "");
    const attempt = String(req.headers["clipsdk-attempt"] || "1");

    if (idempotencyKey && seenDeliveries.has(idempotencyKey)) {
      res.writeHead(200, { "Content-Type": "application/json" }).end(JSON.stringify({ received: true, duplicate: true }));
      return;
    }

    let payload;
    try {
      payload = JSON.parse(rawBody.toString("utf8"));
    } catch {
      res.writeHead(400, { "Content-Type": "application/json" }).end(JSON.stringify({ error: "invalid_json" }));
      return;
    }

    if (idempotencyKey) seenDeliveries.add(idempotencyKey);
    console.log(`Verified ClipSDK webhook: event=${payload.event} job=${jobId || payload.job?.id} attempt=${attempt}`);
    res.writeHead(200, { "Content-Type": "application/json" }).end(JSON.stringify({ received: true }));
  });

  server.listen(port, () => {
    console.log(`ClipSDK webhook listener running on http://127.0.0.1:${port}`);
  });
}

if (process.argv.includes("--self-test")) {
  runSelfTest();
} else if (process.argv[1] && import.meta.url === `file://${process.argv[1]}`) {
  startServer();
}
