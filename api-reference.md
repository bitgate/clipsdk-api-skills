# ClipSDK REST API Reference

Concise reference for every live ClipSDK endpoint, request parameter, response field, webhook header, billing rule, and error code. Authoritative live schemas: [OpenAPI 3.1](https://api.clipsdk.com/openapi.json) and [llms.txt](https://api.clipsdk.com/llms.txt).

## Base URL, Auth & Idempotency

- **Base URL**: `https://api.clipsdk.com`
- **Auth Header**: `Authorization: Bearer csdk_live_...` on every `/v1/*` endpoint. Output and upload URLs under `/f/{key}` require no auth.
- **Request Tracing**: Every response carries a `Request-Id` header matching `error.request_id` on failures.
- **Idempotency (`POST /v1/clips` and `POST /v1/uploads`)**: Send `Idempotency-Key: <1-255 visible ASCII chars>`. Repeating the same key and request body within 24 hours returns the original response with `Idempotent-Replayed: true` without starting or billing a second job. Reusing the key with a different body returns `409 IDEMPOTENCY_CONFLICT`; retrying while the initial request is still in flight returns `409 IDEMPOTENCY_CONFLICT` with `Retry-After: 1`. Keys are scoped per API key.

## `POST /v1/clips`

Transcribes a long video, selects and scores the best standalone moments, reframes to the target aspect ratio, burns in captions and optional hook headlines, and renders MP4 clips with JPG posters and SRT/VTT subtitles.

### Query Parameters & Headers

- `?wait=0..300` (integer, default `60`): Hold request open up to N seconds waiting for completion.
- `Prefer`: Alternative to `?wait`, e.g. `wait=120` or `respond-async`.
- `Idempotency-Key`: Safe retry key (24h TTL).

### Request Body

Must include either `video_url` or `from_job`:

| Field | Type | Default | Constraints & Notes |
| --- | --- | --- | --- |
| `video_url` | string (URI, <=4096) | | Video link (YouTube, TikTok, Twitch, Kick, X, Facebook, Loom, Zoom, Google Drive, Dropbox, Dailymotion, Streamable, Vidyard, Wistia, LinkedIn), direct MP4/MOV/WebM/MKV URL, or `video_url` from `POST /v1/uploads`. Default scheme port only, no `user:pass@`. Up to 5 GB; first 3h clipped if longer. |
| `from_job` | string | | `^job_[a-z0-9]{20}$` of an earlier succeeded job (<7 days old) on the same account; skips moments already clipped. |
| `clips` | integer | `5` | `1`-`20` (`1`-`50` on paid accounts). Fewer returned if fewer strong moments exist. |
| `min_seconds` | integer | `20` | `10`-`90` (`10`-`180` on paid accounts). |
| `max_seconds` | integer | `60` | `15`-`90` (`15`-`180` on paid accounts); must be `>= min_seconds + 5`. |
| `aspect` | enum | `"9:16"` | `"9:16"` (1080x1920), `"1:1"` (1080x1080), `"4:5"` (1080x1350), `"16:9"` (1920x1080). |
| `reframe` | enum | `"auto"` | `"auto"` (active speaker), `"center"`, `"none"` (whole frame over blurred copy). |
| `captions` | `false` \| enum \| object | `"bold"` | Presets: `"bold"`, `"karaoke"`, `"minimal"`, `"punch"`, `"boxed"`, `"neon"`, `"clean"`, `"flash"`. SRT and VTT always returned. |
| `hook` | boolean \| object | `false` | Burns clip title over opening seconds. `true` uses `"classic"`. |
| `language` | string \| null | auto | ISO 639-1 code (e.g. `"en"`, `"es"`). |
| `prompt` | string \| null | null | Up to 500 chars guiding clip selection. |
| `quality` | enum | `"standard"` | `"standard"` or `"high"` (sharper output, `1.5x` job price). |
| `bleep` | boolean | `false` | Bleeps profanity in audio and stars words in captions, SRT/VTT, and hook. |
| `first_seconds` | integer | full (<=3h) | `60`-`10800` (>= `min_seconds`); only this prefix is transcribed and billed. |
| `webhook_url` | string (HTTPS) \| null | null | Default HTTPS port only, no `user:pass@`. |

#### `captions` Style Object

```json
{
  "preset": "karaoke",
  "font": "Montserrat",
  "position": "bottom",
  "max_words": 4,
  "uppercase": false,
  "text_color": "#FFFFFF",
  "highlight_color": "#FACC15",
  "outline_color": "#000000",
  "size": 1.0,
  "keyword_color": "#FACC15",
  "pop_in": true
}
```

- `preset`: `bold`, `karaoke`, `minimal`, `punch`, `boxed`, `neon`, `clean`, `flash`
- `font`: `Montserrat`, `Anton`, `Bebas Neue`, `Poppins`
- `position`: `top`, `middle`, `bottom`, `center`
- `max_words`: `1`-`8`
- `size`: `0.5`-`2.0`
- Colors: `#RGB`, `#RRGGBB`, or CSS color name (`keyword_color` also accepts `null`)

#### `hook` Style Object

```json
{
  "template": "banner",
  "font": "Bebas Neue",
  "position": "top",
  "text_color": "#FFFFFF",
  "background_color": "#111827",
  "size": 1.0,
  "seconds": 4
}
```

- `template`: `classic` (default), `outline`, `sticky`, `banner`, `pill`
- `font`: `Montserrat`, `Anton`, `Bebas Neue`, `Poppins`
- `position`: `top`, `middle`, `bottom`, `center`
- `background_color`: color string or `null`
- `size`: `0.5`-`2.0`
- `seconds`: integer `1`-`90` or `null`

### Responses

- `200 OK`: `{ "job": { ... } }` with `status: "succeeded"` or `"failed"`.
- `202 Accepted`: `{ "job": { ... } }` with `status: "queued"` or `"running"`, plus `Location` and `Retry-After: 5`.
- Errors: `400`, `401`, `402 PAYMENT_REQUIRED`, `409 IDEMPOTENCY_CONFLICT` / `JOB_NOT_SUCCEEDED`, `413 PAYLOAD_TOO_LARGE` (>2 MB body), `429 RATE_LIMITED`, `500`, `503`.

## `GET /v1/jobs/{id}`

Returns the current state of a job. Any API key belonging to the same account can read the job.

- Query: `?wait=0..300` (default `0`), or `Prefer` header.
- `200 OK`: Finished (`succeeded` or `failed`).
- `202 Accepted`: Still `queued` or `running`, with `Location` and `Retry-After: 5`.
- `404 NOT_FOUND`: Unknown, deleted, or expired job.

### Job Envelope

```json
{
  "job": {
    "id": "job_0123456789abcdefghij",
    "op": "clips",
    "status": "succeeded",
    "stage": null,
    "created_at": "2026-12-06T12:00:00.000Z",
    "finished_at": "2026-12-06T12:03:12.000Z",
    "result": {
      "source": { "duration_s": 3600, "language": "en", "speakers": 2 },
      "clips": [
        {
          "rank": 1,
          "score": 89,
          "title": "Why usage pricing wins developer adoption",
          "reason": "Clear thesis and concrete numbers with strong opening hook.",
          "start_s": 412.4,
          "end_s": 458.1,
          "duration_s": 45.7,
          "transcript": "...",
          "post_caption": "...",
          "video": "https://api.clipsdk.com/f/...",
          "poster": "https://api.clipsdk.com/f/...",
          "srt": "https://api.clipsdk.com/f/...",
          "vtt": "https://api.clipsdk.com/f/...",
          "edit": null
        }
      ],
      "locked": null
    },
    "usage": { "source_minutes": 60, "clips": 5, "output_seconds": 214.5 },
    "pricing": { "basis": "source_minutes", "reason": null, "quality_multiplier": 1 },
    "error": null,
    "poll_url": "https://api.clipsdk.com/v1/jobs/job_0123456789abcdefghij"
  }
}
```

- `stage`: `fetching`, `transcribing`, `ranking`, `reframing`, `rendering`, or `null` when queued/finished.
- `score`: `0`-`100` (`80-100` ready to post as-is, `50-79` works with some context, `<50` weak).
- `locked`: `null` on paid accounts and 1-clip free jobs. On an unpaid account's free first video with >1 clip, `clips` contains up to 2 unlocked clips and `locked` lists the remaining clips with `unlock_url` and `expires_at`.

## `DELETE /v1/jobs/{id}`

Deletes a finished job immediately instead of waiting 7 days, removing its clips, transcript, rendered files, and its `/v1/uploads` source once no other job references it. Does not change billing.

- `200 OK`: `{ "id": "job_...", "deleted": true }` (idempotent on repeat calls; subsequent `GET` returns `404`).
- `404 NOT_FOUND`: Unknown or expired job.
- `409 JOB_NOT_FINISHED`: Job or one of its clip edits is still running (includes `Retry-After`).

## `POST /v1/uploads`

Issues a 1-hour presigned upload URL for local files up to 5,000,000,000 bytes (5 GB). Supports `Idempotency-Key`.

- Request: `{ "filename": "episode-42.mp4", "size": 734003200 }`
- Response (`201 Created`): `{ "upload_url": "https://...", "video_url": "https://api.clipsdk.com/f/...", "expires_at": "..." }`
- Upload step: `PUT` the exact raw file bytes to `upload_url` with `Content-Length: <size>` and **NO `Authorization` header** before `expires_at`. Any `2xx` confirms storage.
- Retention: Stored for 7 days; counts toward 20 GB/UTC day per account.

## `GET /v1/jobs/{id}/clips/{rank}/words`

Returns word-level timestamps for one clip (`rank` `1`..`999`, `1` is best) so you can choose exact trim boundaries or fix caption words before calling `/edit`.

- Response (`200 OK`): `{ "segment_s": 45.7, "words": [{ "text": "Why", "start_s": 0.12, "end_s": 0.34 }] }`
- `start_s` and `end_s` are seconds relative to the clip's original untrimmed start (`0` to `segment_s`).
- Errors: `401`, `404 NOT_FOUND`, `409 CLIP_LOCKED`, `410 CLIP_EXPIRED` (within 1 hour of 7-day expiry), `503`.

## `POST /v1/jobs/{id}/clips/{rank}/edit`

Re-renders a single clip from a succeeded job with only the specified overrides. Paid accounts only; up to 20 edits per clip and 100 edits per UTC day, until 1 hour before files expire.

### Request Body (all fields optional; pass at least one)

| Field | Type | Notes |
| --- | --- | --- |
| `trim` | `{ start_s, end_s }` | Seconds from clip's original start (`0` to `segment_s`), minimum 3 seconds long. A later trim can restore earlier cuts. |
| `aspect` | `"9:16" \| "1:1" \| "4:5" \| "16:9"` | New output aspect ratio. |
| `reframe` | `"auto" \| "center" \| "none"` | New reframing mode. |
| `captions` | `false` \| preset \| style object | Pass a style object without `preset` to keep the current preset. |
| `hook` | `boolean` \| style object | Style object also accepts `text` (<=1024 chars) to customize the burned-in headline. |
| `words` | array (`1`-`3000` items) | Full word list from `GET .../words` with corrected `text` (`{text, start_s, end_s}`). |
| `bleep` | boolean | `true` bleeps profanity; `false` restores original audio/text. |

### Response & Polling

- `202 Accepted`: `{ "clip": { "status": "rendering", "revision": 0, "edits_left": 19, ... } }`
- Poll `GET /v1/jobs/{id}` until that clip's `edit.status` is `"idle"` (new `video`/`poster`/`srt`/`vtt` URLs replace old ones and `revision` increments) or `"failed"`.
- Errors: `400`, `401`, `402 PAYMENT_REQUIRED`, `404`, `409 EDIT_IN_PROGRESS` / `CLIP_LOCKED`, `410 CLIP_EXPIRED`, `413` (>256 KB body), `429 RATE_LIMITED`, `503`.

## `GET /f/{key}`

Serves rendered clip MP4s, JPG posters, SRT/VTT files, and uploaded source files.

- No authentication header required.
- Valid for 7 days from job/upload creation.
- Supports HTTP `Range` requests (`200`, `206`, `416`, `404`).

## Webhooks

Sent via HTTPS `POST` to `webhook_url` when a job reaches `succeeded` or `failed`.

- Body: `{ "event": "job.succeeded" | "job.failed", "job": { ... } }`
- Headers:
  - `Clipsdk-Signature: t=<unix>,v1=<hex HMAC-SHA256 of "<t>.<body>">`
  - `Clipsdk-Job-Id`: job ID
  - `Clipsdk-Attempt`: `1` through `5`
  - `Idempotency-Key`: `<job_id>:<status>`
  - `User-Agent`: `clipsdk-webhooks/1`
- Delivery policy: 5 attempts (immediate, +10s, +1m, +5m, +30m), 15-second timeout each, identical body per attempt; any `2xx` marks delivered; redirects are not followed. Reject signatures with `t` older than 5 minutes (300 seconds).

## Pricing, Quotas & Error Codes

### Pricing Rules

- `$0.03 / source min` for the first 2,000 source minutes per UTC month, then `$0.02 / source min`.
- Floor of `$0.03 / delivered clip min` when delivered clip cost exceeds source cost (`pricing.reason: "volume_floor"`).
- Floor of `$0.08 / delivered clip min` for heavy sources (`>1080p`, `>60 fps`, `>55 Mb/s` H.264, or `>20 Mb/s` other codecs; `pricing.reason`: `above_1080p`, `above_60fps`, or `high_bitrate`). HDR alone does not change pricing.
- `quality: "high"` applies `pricing.quality_multiplier: 1.5`.
- Billed per second. Free first video (up to 60 min source) bills `$0` (`pricing.basis: "free_video"`). Failed jobs and failed clip renders bill `$0`.

### Account Quotas & Failure Allowances

- Source max: 5 GB, up to 48h (first 3h clipped if longer).
- Concurrency & daily limits (shared across account keys): 3 running jobs, 200 jobs/UTC day, 20 GB uploads/UTC day.
- Counted failure limits (excludes `INTERNAL`): 30 counted failures in 1 hour, or counted failures consuming more than `max($0.50, 25% of 24h charges)` over 24 hours -> `429 RATE_LIMITED` with `Retry-After`.

### Error Envelope & Job Failure Codes

All HTTP errors return `{ "error": { "code", "message", "issues"?, "request_id" } }`.

- **HTTP status codes**: `400 INVALID_REQUEST` / `INVALID_JSON`, `401 UNAUTHORIZED`, `402 PAYMENT_REQUIRED`, `404 NOT_FOUND`, `409 IDEMPOTENCY_CONFLICT` / `JOB_NOT_SUCCEEDED` / `JOB_NOT_FINISHED` / `EDIT_IN_PROGRESS` / `CLIP_LOCKED`, `410 CLIP_EXPIRED`, `413 PAYLOAD_TOO_LARGE`, `429 RATE_LIMITED`, `500 INTERNAL`, `503 DB_UNAVAILABLE` / `UNAVAILABLE`.
- **Job failure codes** (`200` with `job.status: "failed"`): `INPUT_FETCH_FAILED`, `INPUT_UNSUPPORTED`, `INPUT_TOO_LONG`, `INPUT_TOO_SHORT`, `INPUT_TOO_LARGE`, `INPUT_CHANGED`, `NO_SPEECH`, `INSUFFICIENT_CREDIT`, `TIMEOUT`, `LINK_FETCH_FAILED`, `JOB_EXPIRED`, `INTERNAL`.
