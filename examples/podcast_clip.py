#!/usr/bin/env python3
"""Clip a podcast or YouTube video with burned-in captions via the ClipSDK REST API."""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
import time
import urllib.error
import urllib.request
import uuid
from typing import Any

RETRYABLE_STATUSES = {408, 429, 500, 502, 503, 504}


class ClipSdkApiError(RuntimeError):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        request_id: str | None = None,
        retry_after: float | None = None,
    ) -> None:
        detail = f"HTTP {status} {code}: {message}"
        if request_id:
            detail = f"{detail} (request_id={request_id})"
        super().__init__(detail)
        self.status = status
        self.code = code
        self.request_id = request_id
        self.retry_after = retry_after


def parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return max(0.0, float(value.strip()))
    except ValueError:
        return None


def request_json(
    base_url: str,
    api_key: str,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
    timeout_s: float = 95.0,
    max_attempts: int = 4,
) -> tuple[int, dict[str, Any]]:
    url = f"{base_url.rstrip('/')}{path}"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json",
    }
    raw_body: bytes | None = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        raw_body = json.dumps(body).encode("utf-8")
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key

    # We retry transient HTTP/network failures while honoring Retry-After headers
    for attempt in range(1, max_attempts + 1):
        req = urllib.request.Request(url, data=raw_body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return resp.status, data
        except urllib.error.HTTPError as exc:
            text = exc.read().decode("utf-8", errors="replace")
            request_id = exc.headers.get("Request-Id")
            retry_after = parse_retry_after(exc.headers.get("Retry-After"))
            try:
                err_body = json.loads(text).get("error", {})
            except json.JSONDecodeError:
                err_body = {}
            code = str(err_body.get("code") or f"HTTP_{exc.code}")
            message = str(err_body.get("message") or text[:300])
            request_id = request_id or err_body.get("request_id")

            is_in_flight_idem = exc.code == 409 and code == "IDEMPOTENCY_CONFLICT" and retry_after is not None
            should_retry = attempt < max_attempts and (exc.code in RETRYABLE_STATUSES or is_in_flight_idem)
            if should_retry:
                wait_s = retry_after if retry_after is not None else min(16.0, float(2 ** (attempt - 1)))
                print(f"retry {attempt}/{max_attempts - 1} after {code}, sleeping {wait_s:.1f}s...", file=sys.stderr)
                time.sleep(wait_s)
                continue
            raise ClipSdkApiError(exc.code, code, message, request_id, retry_after) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            if attempt < max_attempts:
                wait_s = min(16.0, float(2 ** (attempt - 1)))
                print(f"network retry {attempt}/{max_attempts - 1} ({exc}), sleeping {wait_s:.1f}s...", file=sys.stderr)
                time.sleep(wait_s)
                continue
            raise RuntimeError(f"Network error calling {method} {path}: {exc}") from exc

    raise RuntimeError(f"Exhausted retries calling {method} {path}")


def download_file(url: str, dest: pathlib.Path, max_attempts: int = 3) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(1, max_attempts + 1):
        try:
            with urllib.request.urlopen(url, timeout=120) as resp, dest.open("wb") as out:
                while chunk := resp.read(1024 * 256):
                    out.write(chunk)
            return
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError) as exc:
            if attempt < max_attempts:
                time.sleep(float(2 ** (attempt - 1)))
                continue
            raise RuntimeError(f"Failed downloading {url}: {exc}") from exc


def main() -> int:
    parser = argparse.ArgumentParser(description="Create captioned podcast clips with ClipSDK.")
    parser.add_argument("video_url", help="Public podcast, YouTube, or direct MP4/MOV/WebM/MKV URL")
    parser.add_argument("--clips", type=int, default=5, help="Number of clips (1-50, default 5)")
    parser.add_argument("--min-seconds", type=int, default=20, help="Shortest clip duration (10-180)")
    parser.add_argument("--max-seconds", type=int, default=60, help="Longest clip duration (15-180)")
    parser.add_argument("--aspect", default="9:16", choices=["9:16", "1:1", "4:5", "16:9"])
    parser.add_argument("--reframe", default="auto", choices=["auto", "center", "none"])
    parser.add_argument(
        "--captions",
        default="karaoke",
        choices=["bold", "karaoke", "minimal", "punch", "boxed", "neon", "clean", "flash", "false"],
    )
    parser.add_argument("--hook", action="store_true", help="Burn clip title over the opening seconds")
    parser.add_argument("--bleep", action="store_true", help="Bleep swear words in audio and captions")
    parser.add_argument("--prompt", default=None, help="Topic guidance (max 500 chars)")
    parser.add_argument("--language", default=None, help="ISO 639-1 language code, e.g. en")
    parser.add_argument("--webhook-url", default=None, help="Optional HTTPS webhook receiver URL")
    parser.add_argument("--download-dir", type=pathlib.Path, default=None, help="Save MP4 and SRT files here")
    args = parser.parse_args()

    api_key = os.environ.get("CLIPSDK_KEY", "").strip()
    if not api_key:
        print("error: set CLIPSDK_KEY=csdk_live_...", file=sys.stderr)
        return 1

    base_url = os.environ.get("CLIPSDK_BASE_URL", "https://api.clipsdk.com")
    body: dict[str, Any] = {
        "video_url": args.video_url,
        "clips": args.clips,
        "min_seconds": args.min_seconds,
        "max_seconds": args.max_seconds,
        "aspect": args.aspect,
        "reframe": args.reframe,
        "captions": False if args.captions == "false" else args.captions,
        "hook": args.hook,
        "bleep": args.bleep,
    }
    if args.prompt:
        body["prompt"] = args.prompt
    if args.language:
        body["language"] = args.language
    if args.webhook_url:
        body["webhook_url"] = args.webhook_url

    idempotency_key = f"podcast-{uuid.uuid4().hex}"
    _, payload = request_json(base_url, api_key, "POST", "/v1/clips?wait=60", body=body, idempotency_key=idempotency_key)
    job = payload["job"]
    print(f"Job {job['id']}: status={job['status']} stage={job.get('stage')}", file=sys.stderr)

    # We keep long-polling GET /v1/jobs/{id}?wait=60 until the job finishes
    while job["status"] in ("queued", "running"):
        time.sleep(5)
        _, payload = request_json(base_url, api_key, "GET", f"/v1/jobs/{job['id']}?wait=60")
        job = payload["job"]
        print(f"Job {job['id']}: status={job['status']} stage={job.get('stage')}", file=sys.stderr)

    if job["status"] != "succeeded":
        err = job.get("error") or {}
        print(f"Job failed: {err.get('code')} - {err.get('message')}", file=sys.stderr)
        return 1

    clips = job["result"]["clips"]
    for clip in clips:
        print(f"#{clip['rank']} [score {clip['score']}/100] {clip['title']} ({clip['duration_s']}s)")
        print(f"  video: {clip['video']}")
        if clip.get("srt"):
            print(f"  srt:   {clip['srt']}")
        print(f"  post:  {clip['post_caption']}\n")

        if args.download_dir:
            prefix = f"{clip['rank']:02d}"
            download_file(clip["video"], args.download_dir / f"{prefix}.mp4")
            if clip.get("srt"):
                download_file(clip["srt"], args.download_dir / f"{prefix}.srt")

    usage = job.get("usage") or {}
    print(f"Done: {len(clips)} clips from {usage.get('source_minutes', 0)} source minutes.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ClipSdkApiError as err:
        print(f"API error: {err}", file=sys.stderr)
        raise SystemExit(1)
