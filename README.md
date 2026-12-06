# ClipSDK API Skills: Automated Podcast & Video Clipping + Captions API

ClipSDK turns long-form podcasts, YouTube videos, interviews, webinars, and stream VODs into vertical 9:16 short clips with active-speaker reframing, 8 burned-in caption presets, SRT/VTT subtitles, hook headlines, and ready-to-post copy through one REST API (`https://api.clipsdk.com`) or MCP server (`https://mcp.clipsdk.com/mcp`). Pricing is pay-as-you-go at `$0.03/source min` (`$0.02/min` past 2,000 source min/UTC month), billed per second, with your first video up to 60 minutes free (`$0`) and failed jobs billed `$0`.

This repository ships ready-to-install AI agent skills (`SKILL.md`) for Claude Code, Cursor, and Codex, a complete endpoint reference, and production-ready curl, Python, and Node.js workflows for automated podcast clipping pipelines and webhook consumers.

## Install Agent Skill

Install the ClipSDK API skill so Claude Code, Cursor, or Codex automatically calls the ClipSDK REST API or MCP server with valid parameters, idempotency keys, polling, presigned uploads, and HMAC webhook verification instead of writing brittle local ffmpeg or whisper scripts.

### Claude Code

Global install across all projects:

```bash
mkdir -p ~/.claude/skills/clipsdk-api
curl -fsSL https://raw.githubusercontent.com/bitgate/clipsdk-api-skills/main/skills/clipsdk-api/SKILL.md \
  -o ~/.claude/skills/clipsdk-api/SKILL.md
```

Project-scoped install (commit to share with your team):

```bash
mkdir -p .claude/skills/clipsdk-api
curl -fsSL https://raw.githubusercontent.com/bitgate/clipsdk-api-skills/main/skills/clipsdk-api/SKILL.md \
  -o .claude/skills/clipsdk-api/SKILL.md
```

### Cursor & Codex

- **Cursor**: Save `skills/clipsdk-api/SKILL.md` into `.cursor/skills/clipsdk-api/SKILL.md` (or `~/.cursor/skills/clipsdk-api/SKILL.md`).
- **Codex**: Save `skills/clipsdk-api/SKILL.md` into `~/.codex/skills/clipsdk-api/SKILL.md` (or `.agents/skills/clipsdk-api/SKILL.md` in your repo).

### Connect ClipSDK MCP Server

Pair the skill with either the hosted Streamable HTTP MCP server or the local stdio MCP server from [bitgate/clipsdk-mcp](https://github.com/bitgate/clipsdk-mcp):

```bash
# Hosted MCP (Streamable HTTP, POST only, Bearer auth, no OAuth)
claude mcp add --transport http clipsdk https://mcp.clipsdk.com/mcp \
  --header "Authorization: Bearer csdk_live_..."

# Local stdio MCP (uploads local files automatically and saves MP4/JPG/SRT/VTT to disk)
claude mcp add clipsdk --env CLIPSDK_KEY=csdk_live_... \
  -- npx -y github:bitgate/clipsdk-mcp
```

Get an API key (`csdk_live_...`) at [clipsdk.com/dashboard/keys](https://clipsdk.com/dashboard/keys).

## Podcast Clipping Quickstart

Send one `POST https://api.clipsdk.com/v1/clips` request with a podcast MP4, YouTube episode URL, or direct video link to generate ranked 9:16 clips with active-speaker reframing, burned-in karaoke captions, and opening hook headlines. ClipSDK holds the request up to 60 seconds by default (`?wait=0..300`), returns `200` when finished or `202` with `Location` and `Retry-After: 5` while rendering, and pushes a signed webhook to `webhook_url` on completion.

### curl

```bash
export CLIPSDK_KEY="csdk_live_..."

curl -sS -X POST "https://api.clipsdk.com/v1/clips?wait=60" \
  -H "Authorization: Bearer $CLIPSDK_KEY" \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: podcast-ep42-v1" \
  -d '{
    "video_url": "https://cdn.example.com/podcast-ep42.mp4",
    "clips": 5,
    "min_seconds": 25,
    "max_seconds": 60,
    "aspect": "9:16",
    "reframe": "auto",
    "captions": "karaoke",
    "hook": true,
    "prompt": "sharp founder takeaways and counterintuitive advice",
    "webhook_url": "https://app.example.com/webhooks/clipsdk"
  }'
```

When the call returns HTTP `202`, poll `GET /v1/jobs/{id}?wait=60` until `job.status` is `"succeeded"` or `"failed"`:

```bash
curl -sS "https://api.clipsdk.com/v1/jobs/job_0123456789abcdefghij?wait=60" \
  -H "Authorization: Bearer $CLIPSDK_KEY"
```

### Python

See [`examples/podcast_clip.py`](examples/podcast_clip.py) for the complete runnable CLI with retries and clip downloads, and [`examples/upload_and_clip.py`](examples/upload_and_clip.py) for local file uploads up to 5 GB.

```python
import json, os, time, urllib.request, uuid

API_KEY = os.environ["CLIPSDK_KEY"]
BASE_URL = "https://api.clipsdk.com"

def request_json(method, path, body=None, idempotency_key=None):
    headers = {"Authorization": f"Bearer {API_KEY}", "Accept": "application/json"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    req = urllib.request.Request(f"{BASE_URL}{path}", data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=90) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))

status, payload = request_json(
    "POST",
    "/v1/clips?wait=60",
    {
        "video_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "clips": 5,
        "aspect": "9:16",
        "reframe": "auto",
        "captions": "karaoke",
        "hook": True,
    },
    idempotency_key=f"podcast-{uuid.uuid4().hex}",
)

job = payload["job"]
while job["status"] in ("queued", "running"):
    time.sleep(5)
    _, payload = request_json("GET", f"/v1/jobs/{job['id']}?wait=60")
    job = payload["job"]

if job["status"] != "succeeded":
    raise RuntimeError(f"Job failed: {job['error']}")

for clip in job["result"]["clips"]:
    print(f"#{clip['rank']} [{clip['score']}/100] {clip['title']} -> {clip['video']}")
```

### Node.js

See [`examples/podcast_clip.mjs`](examples/podcast_clip.mjs) for the full runnable script with automatic backoff and `Retry-After` handling, and [`examples/webhook_verify.mjs`](examples/webhook_verify.mjs) for HMAC webhook verification.

```js
import crypto from "node:crypto";

const API_KEY = process.env.CLIPSDK_KEY;
const headers = {
  Authorization: `Bearer ${API_KEY}`,
  "Content-Type": "application/json",
  "Idempotency-Key": `podcast-${crypto.randomUUID()}`,
};

let res = await fetch("https://api.clipsdk.com/v1/clips?wait=60", {
  method: "POST",
  headers,
  body: JSON.stringify({
    video_url: "https://cdn.example.com/podcast-ep42.mp4",
    clips: 5,
    aspect: "9:16",
    reframe: "auto",
    captions: "karaoke",
    hook: true,
    webhook_url: "https://app.example.com/webhooks/clipsdk",
  }),
});

let { job } = await res.json();
while (job.status === "queued" || job.status === "running") {
  const poll = await fetch(`https://api.clipsdk.com/v1/jobs/${job.id}?wait=60`, {
    headers: { Authorization: `Bearer ${API_KEY}` },
  });
  ({ job } = await poll.json());
}

console.log(job.result.clips.map((c) => ({ rank: c.rank, score: c.score, title: c.title, video: c.video })));
```

### Runnable Examples

| File | What it demonstrates |
| --- | --- |
| [`examples/podcast_clip.sh`](examples/podcast_clip.sh) | Bash + curl + jq podcast clipping workflow with `Idempotency-Key`, retries, and `202` long-polling |
| [`examples/podcast_clip.py`](examples/podcast_clip.py) | Python 3 zero-dependency CLI for clipping podcast/YouTube URLs with karaoke captions and optional MP4/SRT download |
| [`examples/podcast_clip.mjs`](examples/podcast_clip.mjs) | Node 20+ ESM script with transient error retries, `Retry-After` backoff, and score/usage output |
| [`examples/upload_and_clip.py`](examples/upload_and_clip.py) | Three-step local file flow: `POST /v1/uploads` -> presigned `PUT` (no auth header) -> `POST /v1/clips` |
| [`examples/webhook_verify.mjs`](examples/webhook_verify.mjs) | Webhook HTTP server + HMAC-SHA256 `Clipsdk-Signature` verifier with 5-minute replay window and `--self-test` |

## REST API Endpoints

ClipSDK exposes 7 clean REST endpoints under `https://api.clipsdk.com` using `Authorization: Bearer csdk_live_...` on every `/v1/*` call and open signed `/f/{key}` file URLs valid for 7 days. Full request/response schemas live in [`api-reference.md`](api-reference.md) and [`https://api.clipsdk.com/openapi.json`](https://api.clipsdk.com/openapi.json).

| Method & Endpoint | Purpose | Key Behavior |
| --- | --- | --- |
| `POST /v1/clips` | Create ranked captioned clips from a video URL, upload, or prior job (`from_job`) | `?wait=0..300` (default `60`); `200` finished, `202` running; `Idempotency-Key` 24h |
| `GET /v1/jobs/{id}` | Poll job progress, fetch clip URLs, or check post-render clip edit status | `?wait=0..300` (default `0`); `200` finished, `202` running with `Location` + `Retry-After: 5` |
| `DELETE /v1/jobs/{id}` | Immediately delete a finished job, its clips, transcript, and unreferenced upload | `200 {id, deleted: true}`; `409 JOB_NOT_FINISHED` if running |
| `POST /v1/uploads` | Mint a 1-hour presigned upload URL for local files up to 5 GB | `201 {upload_url, video_url, expires_at}`; PUT raw bytes with exact `Content-Length` and no `Authorization` header |
| `GET /v1/jobs/{id}/clips/{rank}/words` | Retrieve word-level timestamps (`segment_s`, `words[{text, start_s, end_s}]`) | Use before `POST .../edit` to pick exact trim cuts or fix caption words |
| `POST /v1/jobs/{id}/clips/{rank}/edit` | Re-render one clip with trim, aspect, reframe, captions, hook, words, or bleep | `202 {clip}`; paid accounts; up to 20 edits/clip and 100 edits/UTC day |
| `GET /f/{key}` | Download rendered MP4, JPG poster, SRT/VTT captions, or uploaded source | No auth required; valid 7 days; supports HTTP `Range` (`200`/`206`/`416`) |

### `POST /v1/clips` Parameters

| Parameter | Values | Default | Notes |
| --- | --- | --- | --- |
| `video_url` | Public video link, direct file URL, or `/v1/uploads` `video_url` | Required* | Supports YouTube, TikTok, Twitch, Kick, X, Facebook, Loom, Zoom, Google Drive, Dropbox, Dailymotion, Streamable, Vidyard, Wistia, LinkedIn, or direct MP4/MOV/WebM/MKV (*omit when using `from_job`) |
| `from_job` | `job_<20 lowercase alnum>` | None | Clip an earlier succeeded job (<7 days old) again while skipping moments already clipped |
| `clips` | `1`-`20` (up to `50` on paid accounts) | `5` | Returned best-first (`rank: 1` highest score) |
| `min_seconds` | `10`-`90` (up to `180` on paid accounts) | `20` | Minimum target clip duration |
| `max_seconds` | `15`-`90` (up to `180` on paid accounts) | `60` | Must be at least `min_seconds + 5` |
| `aspect` | `9:16`, `1:1`, `4:5`, `16:9` | `9:16` | `9:16` renders 1080x1920 for Shorts, Reels, and TikTok |
| `reframe` | `auto`, `center`, `none` | `auto` | `auto` tracks active speakers; `center` crops middle; `none` fits whole frame over blurred background |
| `captions` | `false`, preset name, or style object | `bold` | 8 presets below; SRT and VTT files are always generated even when `captions: false` |
| `hook` | `false`, `true`, or style object | `false` | Burns clip title over opening seconds (`classic`, `outline`, `sticky`, `banner`, `pill`) |
| `language` | ISO 639-1 code (e.g. `en`, `es`, `de`) | Auto-detected | Spoken audio language hint |
| `prompt` | Up to 500 characters | None | Directs moment selection (e.g. `"moments about SaaS pricing"`) |
| `quality` | `standard`, `high` | `standard` | `high` renders sharper higher-bitrate files at `1.5x` job price |
| `bleep` | `true`, `false` | `false` | Bleeps profanity in audio and censors words in captions, SRT/VTT, and hook |
| `first_seconds` | `60`-`10800` (>= `min_seconds`) | Full video (up to 3h) | Transcribes, clips, and bills only the first N seconds |
| `webhook_url` | HTTPS URL (default port, no `user:pass@`) | None | Receives signed `job.succeeded` or `job.failed` POST |

## Burned-In Caption Presets

ClipSDK ships 8 built-in burned-in caption presets plus custom style objects (`font`, `position`, `max_words`, `uppercase`, `text_color`, `highlight_color`, `outline_color`, `size`, `keyword_color`, `pop_in`) and always delivers downloadable `.srt` and `.vtt` subtitle tracks alongside every rendered clip.

| Preset | Best Fit |
| --- | --- |
| `bold` | High-contrast default style for podcasts, interviews, and talking-head Shorts |
| `karaoke` | Word-by-word active highlight synced to speech for TikTok, Reels, and YouTube Shorts |
| `minimal` | Clean, understated subtitles for webinars, keynotes, and B2B clips |
| `punch` | High-impact punchy typography built for fast-paced hooks and opinion clips |
| `boxed` | Solid background boxes behind text for busy multi-speaker or outdoor footage |
| `neon` | Glowing accent caption style for gaming, stream VODs, and high-energy clips |
| `clean` | Crisp modern typography for educational content, explainers, and SaaS demos |
| `flash` | Rapid word-burst presentation for high-retention short-form feeds |

Pass `captions: false` to omit burned-in captions while still receiving `.srt` and `.vtt` files, or pass an object such as `{"preset": "karaoke", "font": "Montserrat", "position": "bottom", "keyword_color": "#FACC15", "pop_in": true}` (fonts: `Montserrat`, `Anton`, `Bebas Neue`, `Poppins`; positions: `top`, `middle`, `bottom`, `center`).

Hook headline overlays (`hook: true` or `hook: {"template": "banner", "seconds": 4}`) support 5 templates: `classic`, `outline`, `sticky`, `banner`, and `pill`.

## Pricing & Limits

ClipSDK uses transparent per-second usage pricing starting at `$0.03/source min` (`$0.02/source min` after 2,000 source minutes in a UTC month) with zero monthly subscription fees, a `$0` free first video (up to 60 minutes), and `$0` billing on failed jobs.

| Pricing Tier / Rule | Rate | Details |
| --- | --- | --- |
| Standard source rate | `$0.03 / source min` | Billed per second for the first 2,000 source min per UTC month |
| Volume source rate | `$0.02 / source min` | Automatic discount past 2,000 source min per UTC month |
| Delivered clip floor | `$0.03 / delivered clip min` | Applies only when total delivered clip duration costs more than source duration |
| Heavy source floor | `$0.08 / delivered clip min` | Applies to sources >1080p, >60 fps, >55 Mb/s H.264, or >20 Mb/s other codecs (HDR alone does not change price) |
| High quality multiplier | `1.5x` | When `quality: "high"` is requested |
| Free first video | `$0` | First clips job per account on sources up to 60 min |
| Failed jobs & failed clip renders | `$0` | Never billed |

### Account & Source Limits

- **Max source size**: 5 GB (MP4, MOV, WebM, or MKV with speech; videos over 3 hours are clipped from the first 3 hours).
- **Concurrency & daily quotas**: 3 concurrent running jobs, 200 jobs per UTC day, and 20 GB of direct uploads per UTC day per account.
- **Post-render clip edits**: Up to 20 edits per clip and 100 edits per UTC day on paid accounts (available until 1 hour before files expire).
- **File retention**: Outputs and uploads stay accessible at `/f/{key}` for 7 days (or delete earlier with `DELETE /v1/jobs/{id}`).

## Webhook Verification

ClipSDK signs every webhook delivery (`job.succeeded` or `job.failed`) with HMAC-SHA256 in the `Clipsdk-Signature` header (`t=<unix>,v1=<hex>` over `"<t>.<rawBody>"`), retries up to 5 times (immediate, +10s, +1m, +5m, +30m) with a 15-second timeout, and includes `Clipsdk-Job-Id`, `Clipsdk-Attempt`, and `Idempotency-Key: <job_id>:<status>`. Always verify against the raw request body bytes and reject timestamps older than 5 minutes:

```js
import crypto from "node:crypto";

export function verifyClipsdkWebhook(rawBody, signatureHeader, secret, maxAgeSeconds = 300) {
  const parts = Object.fromEntries(
    signatureHeader.split(",").map((kv) => kv.trim().split("=")),
  );
  const timestamp = Number(parts.t);
  if (!Number.isFinite(timestamp) || !parts.v1) return false;
  if (Math.abs(Math.floor(Date.now() / 1000) - timestamp) > maxAgeSeconds) return false;

  const expected = crypto
    .createHmac("sha256", secret)
    .update(`${parts.t}.${rawBody}`)
    .digest("hex");

  const actualBuf = Buffer.from(parts.v1, "hex");
  const expectedBuf = Buffer.from(expected, "hex");
  return actualBuf.length === expectedBuf.length && crypto.timingSafeEqual(actualBuf, expectedBuf);
}
```

Run the full server and self-test in [`examples/webhook_verify.mjs`](examples/webhook_verify.mjs).

## ClipSDK vs Alternatives

Compare ClipSDK against Vizard API, Klap API, and Shotstack for automated podcast clipping, burned-in captions, predictable per-minute pricing, signed webhooks, and AI agent workflows:

| Capability | ClipSDK | Vizard API | Klap API | Shotstack |
| --- | --- | --- | --- | --- |
| **1-Hour Podcast -> 10 Captioned Clips** | **`$1.80`** (`$1.20` at volume; first 60-min video `$0`) | Monthly Creator/Business credit subscription required | **`$8.44`** (`$0.44` input + `10 x $0.32` short + `10 x $0.48` export) | `$0.20/min` PAYG (`$39-$499/mo` plans) for rendering only; DIY clipping pipeline |
| **Pricing Model** | Pure pay-as-you-go per second (`$0.03/min`, `$0.02/min` volume), `$0` failed jobs | Recurring monthly workspace plan + credit buckets | Per-video + per-short + per-export stacked fees | Render minutes + per-model AI credits |
| **Single-Call AI Podcast Clipping** | Yes (`POST /v1/clips` ranks, scores 0-100, reframes, captions, titles) | Yes (workspace project API) | Two-step (generate shorts, then export each short) | No (low-level timeline JSON renderer; requires separate transcription + LLM + crop) |
| **Burned-In Captions + Subtitles** | 8 presets + custom style objects + hook headlines + SRT/VTT | Preset templates + SRT | Preset styles | Manual caption tracks |
| **Active-Speaker 9:16 Reframe** | Built-in (`auto`, `center`, `none`) across 9:16, 1:1, 4:5, 16:9 | Built-in | Built-in | Manual crop coordinates |
| **Post-Render Word-Level Edit API** | Built-in (`GET /words` + `POST /edit`: trim, fix words, captions, hook, bleep) | Workspace editor | Export re-renders | Full timeline re-submission |
| **Signed Webhooks + Idempotency** | HMAC-SHA256 `Clipsdk-Signature`, 5 retries, 24h `Idempotency-Key`, `?wait=0..300` | Webhooks | Webhooks | Webhooks |
| **MCP Server + Agent Skills** | Hosted Streamable HTTP (`mcp.clipsdk.com/mcp`) + local open-source stdio MCP + `SKILL.md` | Hosted agent MCP | Hosted MCP | Render MCP |

ClipSDK delivers a complete single-call podcast-to-Shorts pipeline at **4.7x lower cost than Klap API** on a 1-hour episode with 10 clips, with zero monthly subscription lock-in, built-in word-level editing, and both hosted and local MCP tooling for coding agents.

## Links & Documentation

- Product & Dashboard: [https://clipsdk.com](https://clipsdk.com)
- API Documentation: [https://docs.clipsdk.com](https://docs.clipsdk.com)
- Integration Guides: [https://guides.clipsdk.com](https://guides.clipsdk.com)
- OpenAPI 3.1 Spec: [https://api.clipsdk.com/openapi.json](https://api.clipsdk.com/openapi.json)
- LLM-Friendly Docs: [https://api.clipsdk.com/llms.txt](https://api.clipsdk.com/llms.txt)
- Full Endpoint Reference (this repo): [`api-reference.md`](api-reference.md)
- ClipSDK MCP Server Repo: [https://github.com/bitgate/clipsdk-mcp](https://github.com/bitgate/clipsdk-mcp)

## License

MIT
