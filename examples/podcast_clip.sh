#!/usr/bin/env bash
set -euo pipefail

# We require CLIPSDK_KEY and a podcast or video URL as the first argument
if [[ -z "${CLIPSDK_KEY:-}" ]]; then
  echo "error: set CLIPSDK_KEY=csdk_live_..." >&2
  exit 1
fi

VIDEO_URL="${1:-}"
if [[ -z "$VIDEO_URL" ]]; then
  echo "usage: CLIPSDK_KEY=csdk_live_... $0 <video_url> [webhook_url]" >&2
  exit 1
fi

WEBHOOK_URL="${2:-}"
BASE_URL="${CLIPSDK_BASE_URL:-https://api.clipsdk.com}"
IDEMPOTENCY_KEY="podcast-$(date +%s)-$$"

request_with_retry() {
  local method="$1"
  local url="$2"
  local body="${3:-}"
  local idem_key="${4:-}"
  local attempt=1
  local max_attempts=4

  while true; do
    local tmp_body tmp_headers http_code
    tmp_body="$(mktemp)"
    tmp_headers="$(mktemp)"

    local curl_args=(
      -sS -o "$tmp_body" -D "$tmp_headers" -w "%{http_code}"
      -X "$method" "$url"
      -H "Authorization: Bearer ${CLIPSDK_KEY}"
      -H "Accept: application/json"
      --max-time 95
    )

    if [[ -n "$idem_key" ]]; then
      curl_args+=(-H "Idempotency-Key: ${idem_key}")
    fi

    if [[ -n "$body" ]]; then
      curl_args+=(-H "Content-Type: application/json" -d "$body")
    fi

    # We trap curl transport failures so transient network drops retry cleanly
    http_code="$(curl "${curl_args[@]}" || echo "000")"

    if [[ "$http_code" == "200" || "$http_code" == "201" || "$http_code" == "202" ]]; then
      cat "$tmp_body"
      rm -f "$tmp_body" "$tmp_headers"
      return 0
    fi

    local retry_after
    retry_after="$(awk 'BEGIN{IGNORECASE=1} /^retry-after:/ {gsub("\r",""); print $2; exit}' "$tmp_headers")"

    if (( attempt < max_attempts )) && [[ "$http_code" == "000" || "$http_code" == "408" || "$http_code" == "429" || "$http_code" == "500" || "$http_code" == "502" || "$http_code" == "503" || "$http_code" == "504" || ( "$http_code" == "409" && -n "$retry_after" ) ]]; then
      local sleep_s="${retry_after:-$(( 2 ** attempt ))}"
      echo "retry ${attempt}/${max_attempts}: HTTP ${http_code}, waiting ${sleep_s}s..." >&2
      rm -f "$tmp_body" "$tmp_headers"
      sleep "$sleep_s"
      attempt=$((attempt + 1))
      continue
    fi

    echo "API error (HTTP ${http_code}): $(cat "$tmp_body")" >&2
    rm -f "$tmp_body" "$tmp_headers"
    return 1
  done
}

# We assemble the JSON payload safely with jq so special URL characters never break JSON
payload="$(jq -n \
  --arg video_url "$VIDEO_URL" \
  --arg webhook_url "$WEBHOOK_URL" \
  '{
    video_url: $video_url,
    clips: 5,
    min_seconds: 25,
    max_seconds: 60,
    aspect: "9:16",
    reframe: "auto",
    captions: "karaoke",
    hook: true
  } + (if $webhook_url != "" then {webhook_url: $webhook_url} else {} end)')"

echo "Submitting clipping job..." >&2
response="$(request_with_retry POST "${BASE_URL}/v1/clips?wait=60" "$payload" "$IDEMPOTENCY_KEY")"

job_id="$(jq -r '.job.id' <<< "$response")"
status="$(jq -r '.job.status' <<< "$response")"
stage="$(jq -r '.job.stage // "queued"' <<< "$response")"
echo "Job ${job_id}: status=${status} stage=${stage}" >&2

# We long-poll GET /v1/jobs/{id}?wait=60 until the job finishes
while [[ "$status" == "queued" || "$status" == "running" ]]; do
  sleep 5
  response="$(request_with_retry GET "${BASE_URL}/v1/jobs/${job_id}?wait=60")"
  status="$(jq -r '.job.status' <<< "$response")"
  stage="$(jq -r '.job.stage // "done"' <<< "$response")"
  echo "Job ${job_id}: status=${status} stage=${stage}" >&2
done

if [[ "$status" != "succeeded" ]]; then
  echo "Job failed: $(jq -c '.job.error' <<< "$response")" >&2
  exit 1
fi

jq -r '.job.result.clips[] | "#\(.rank) [score \(.score)/100] \(.title) (\(.duration_s)s)\n  video: \(.video)\n  srt:   \(.srt)\n  post:  \(.post_caption)\n"' <<< "$response"
