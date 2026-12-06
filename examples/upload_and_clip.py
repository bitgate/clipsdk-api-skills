#!/usr/bin/env python3
"""Upload a local video (up to 5 GB) via POST /v1/uploads and clip it with ClipSDK."""

from __future__ import annotations

import argparse
import http.client
import json
import os
import pathlib
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any

MAX_UPLOAD_BYTES = 5_000_000_000
RETRYABLE_STATUSES = {408, 429, 500, 502, 503, 504}


def request_json(
    base_url: str,
    api_key: str,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
    max_attempts: int = 4,
) -> dict[str, Any]:
    url = f"{base_url.rstrip('/')}{path}"
    headers = {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}
    raw_body: bytes | None = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        raw_body = json.dumps(body).encode("utf-8")
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key

    for attempt in range(1, max_attempts + 1):
        req = urllib.request.Request(url, data=raw_body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=95) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            text = exc.read().decode("utf-8", errors="replace")
            retry_after = exc.headers.get("Retry-After")
            if attempt < max_attempts and (exc.code in RETRYABLE_STATUSES or (exc.code == 409 and retry_after)):
                wait_s = float(retry_after) if retry_after and retry_after.isdigit() else float(2 ** (attempt - 1))
                print(f"retry {attempt}/{max_attempts - 1} (HTTP {exc.code}), waiting {wait_s:.1f}s...", file=sys.stderr)
                time.sleep(wait_s)
                continue
            raise RuntimeError(f"HTTP {exc.code} calling {method} {path}: {text[:400]}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            if attempt < max_attempts:
                time.sleep(float(2 ** (attempt - 1)))
                continue
            raise RuntimeError(f"Network error calling {method} {path}: {exc}") from exc

    raise RuntimeError(f"Exhausted retries calling {method} {path}")


def stream_put_file(upload_url: str, file_path: pathlib.Path, size: int, max_attempts: int = 3) -> None:
    parsed = urllib.parse.urlsplit(upload_url)
    target_path = parsed.path + (f"?{parsed.query}" if parsed.query else "")
    conn_cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection

    # We stream raw bytes directly to the presigned URL with exact Content-Length and NO Authorization header
    for attempt in range(1, max_attempts + 1):
        conn = conn_cls(parsed.netloc, timeout=300)
        try:
            conn.putrequest("PUT", target_path)
            conn.putheader("Content-Length", str(size))
            conn.endheaders()

            with file_path.open("rb") as fh:
                while chunk := fh.read(1024 * 1024):
                    conn.send(chunk)

            resp = conn.getresponse()
            resp_body = resp.read().decode("utf-8", errors="replace")
            if 200 <= resp.status < 300:
                return

            if attempt < max_attempts and resp.status in RETRYABLE_STATUSES:
                time.sleep(float(2 ** (attempt - 1)))
                continue
            raise RuntimeError(f"Presigned PUT failed with HTTP {resp.status}: {resp_body[:300]}")
        except (http.client.HTTPException, TimeoutError, OSError) as exc:
            if attempt < max_attempts:
                print(f"upload retry {attempt}/{max_attempts - 1} ({exc})...", file=sys.stderr)
                time.sleep(float(2 ** (attempt - 1)))
                continue
            raise RuntimeError(f"Upload failed: {exc}") from exc
        finally:
            conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Upload a local video file and create ClipSDK clips.")
    parser.add_argument("file", type=pathlib.Path, help="Local MP4, MOV, WebM, or MKV file (up to 5 GB)")
    parser.add_argument("--clips", type=int, default=5)
    parser.add_argument("--captions", default="bold")
    parser.add_argument("--aspect", default="9:16")
    parser.add_argument("--prompt", default=None)
    args = parser.parse_args()

    api_key = os.environ.get("CLIPSDK_KEY", "").strip()
    if not api_key:
        print("error: set CLIPSDK_KEY=csdk_live_...", file=sys.stderr)
        return 1

    if not args.file.is_file():
        print(f"error: file not found: {args.file}", file=sys.stderr)
        return 1

    size = args.file.stat().st_size
    if size <= 0 or size > MAX_UPLOAD_BYTES:
        print(f"error: file size {size} bytes must be between 1 byte and 5 GB", file=sys.stderr)
        return 1

    base_url = os.environ.get("CLIPSDK_BASE_URL", "https://api.clipsdk.com")

    print(f"Requesting upload ticket for {args.file.name} ({size} bytes)...", file=sys.stderr)
    ticket = request_json(
        base_url,
        api_key,
        "POST",
        "/v1/uploads",
        body={"filename": args.file.name, "size": size},
        idempotency_key=f"upload-{uuid.uuid4().hex}",
    )

    print("Uploading bytes to presigned URL...", file=sys.stderr)
    stream_put_file(ticket["upload_url"], args.file, size)
    print(f"Uploaded -> video_url={ticket['video_url']}", file=sys.stderr)

    clip_body: dict[str, Any] = {
        "video_url": ticket["video_url"],
        "clips": args.clips,
        "aspect": args.aspect,
        "reframe": "auto",
        "captions": False if args.captions == "false" else args.captions,
    }
    if args.prompt:
        clip_body["prompt"] = args.prompt

    payload = request_json(
        base_url,
        api_key,
        "POST",
        "/v1/clips?wait=60",
        body=clip_body,
        idempotency_key=f"clip-{uuid.uuid4().hex}",
    )
    job = payload["job"]
    print(f"Job {job['id']}: status={job['status']} stage={job.get('stage')}", file=sys.stderr)

    while job["status"] in ("queued", "running"):
        time.sleep(5)
        payload = request_json(base_url, api_key, "GET", f"/v1/jobs/{job['id']}?wait=60")
        job = payload["job"]
        print(f"Job {job['id']}: status={job['status']} stage={job.get('stage')}", file=sys.stderr)

    if job["status"] != "succeeded":
        print(f"Job failed: {job.get('error')}", file=sys.stderr)
        return 1

    for clip in job["result"]["clips"]:
        print(f"#{clip['rank']} [score {clip['score']}/100] {clip['title']} -> {clip['video']}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except RuntimeError as err:
        print(f"error: {err}", file=sys.stderr)
        raise SystemExit(1)
