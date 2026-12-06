#!/usr/bin/env node
import crypto from "node:crypto";
import { setTimeout as delay } from "node:timers/promises";

const RETRYABLE_STATUS = new Set([408, 429, 500, 502, 503, 504]);
const BASE_URL = (process.env.CLIPSDK_BASE_URL || "https://api.clipsdk.com").replace(/\/+$/, "");
const API_KEY = (process.env.CLIPSDK_KEY || "").trim();

function parseRetryAfterMs(header) {
  if (!header) return null;
  const seconds = Number(header);
  if (Number.isFinite(seconds)) return Math.max(0, seconds) * 1000;
  const parsedDate = Date.parse(header);
  return Number.isFinite(parsedDate) ? Math.max(0, parsedDate - Date.now()) : null;
}

async function requestJson(method, path, { body, idempotencyKey, timeoutMs = 95_000, maxAttempts = 4 } = {}) {
  const url = `${BASE_URL}${path}`;
  const headers = {
    Authorization: `Bearer ${API_KEY}`,
    Accept: "application/json",
  };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (idempotencyKey) headers["Idempotency-Key"] = idempotencyKey;

  // We retry transient network errors, 5xx responses, 429 limits, and in-flight idempotency conflicts
  for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
    try {
      const response = await fetch(url, {
        method,
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
        signal: AbortSignal.timeout(timeoutMs),
      });

      const requestId = response.headers.get("request-id");
      const text = await response.text();
      const data = text ? JSON.parse(text) : {};

      if (response.ok) return { status: response.status, data, requestId };

      const code = data?.error?.code || `HTTP_${response.status}`;
      const message = data?.error?.message || text.slice(0, 300);
      const retryAfterMs = parseRetryAfterMs(response.headers.get("retry-after"));
      const inFlightConflict = response.status === 409 && code === "IDEMPOTENCY_CONFLICT" && retryAfterMs !== null;

      if (attempt < maxAttempts && (RETRYABLE_STATUS.has(response.status) || inFlightConflict)) {
        const waitMs = retryAfterMs ?? Math.min(16_000, 1000 * 2 ** (attempt - 1));
        console.error(`retry ${attempt}/${maxAttempts - 1} after ${code}, waiting ${Math.round(waitMs)}ms...`);
        await delay(waitMs);
        continue;
      }

      throw new Error(`HTTP ${response.status} ${code}: ${message}${requestId ? ` (request_id=${requestId})` : ""}`);
    } catch (error) {
      const isFinalAttempt = attempt >= maxAttempts;
      const isApiError = error instanceof Error && error.message.startsWith("HTTP ");
      if (isFinalAttempt || isApiError) throw error;

      const waitMs = Math.min(16_000, 1000 * 2 ** (attempt - 1));
      console.error(`network retry ${attempt}/${maxAttempts - 1} (${error.message}), waiting ${waitMs}ms...`);
      await delay(waitMs);
    }
  }

  throw new Error(`Exhausted retries for ${method} ${path}`);
}

async function main() {
  const videoUrl = process.argv[2];
  const webhookUrl = process.argv[3];

  if (!API_KEY) {
    console.error("error: set CLIPSDK_KEY=csdk_live_...");
    process.exit(1);
  }
  if (!videoUrl) {
    console.error("usage: CLIPSDK_KEY=csdk_live_... node examples/podcast_clip.mjs <video_url> [webhook_url]");
    process.exit(1);
  }

  const payload = {
    video_url: videoUrl,
    clips: 5,
    min_seconds: 25,
    max_seconds: 60,
    aspect: "9:16",
    reframe: "auto",
    captions: "karaoke",
    hook: true,
    ...(webhookUrl ? { webhook_url: webhookUrl } : {}),
  };

  const idempotencyKey = `podcast-${crypto.randomUUID()}`;
  let { data } = await requestJson("POST", "/v1/clips?wait=60", { body: payload, idempotencyKey });
  let { job } = data;
  console.error(`Job ${job.id}: status=${job.status} stage=${job.stage ?? "queued"}`);

  // We poll with ?wait=60 until ClipSDK reports succeeded or failed
  while (job.status === "queued" || job.status === "running") {
    await delay(5000);
    ({ data } = await requestJson("GET", `/v1/jobs/${encodeURIComponent(job.id)}?wait=60`));
    job = data.job;
    console.error(`Job ${job.id}: status=${job.status} stage=${job.stage ?? "done"}`);
  }

  if (job.status !== "succeeded") {
    console.error(`Job failed: ${job.error?.code ?? "UNKNOWN"} - ${job.error?.message ?? "no details"}`);
    process.exit(1);
  }

  for (const clip of job.result.clips) {
    console.log(`#${clip.rank} [score ${clip.score}/100] ${clip.title} (${clip.duration_s}s)`);
    console.log(`  video: ${clip.video}`);
    if (clip.srt) console.log(`  srt:   ${clip.srt}`);
    console.log(`  post:  ${clip.post_caption}\n`);
  }

  console.error(`Done: ${job.result.clips.length} clips, source_minutes=${job.usage?.source_minutes ?? 0}`);
}

main().catch((error) => {
  console.error(error instanceof Error ? error.message : String(error));
  process.exit(1);
});
