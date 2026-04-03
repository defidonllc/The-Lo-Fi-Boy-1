"""YouTube Data API v3 uploader with OAuth 2.0, resumable uploads, and AI disclosure."""

from __future__ import annotations

import http.client
import json
import random
import time
from pathlib import Path
from typing import Any

import httplib2
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

from .utils import logger, load_manifest, save_manifest

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube",
]

RETRIABLE_STATUS_CODES = [500, 502, 503, 504]
RETRIABLE_EXCEPTIONS = (httplib2.HttpLib2Error, IOError, http.client.NotConnected,
                        http.client.IncompleteRead, http.client.ImproperConnectionState,
                        http.client.CannotSendRequest, http.client.CannotSendHeader,
                        http.client.ResponseNotReady, http.client.BadStatusLine)

MAX_RETRIES = 10


class YouTubeUploader:
    def __init__(self, config: dict[str, Any]):
        yt_cfg = config.get("youtube", {})
        self.credentials_file = Path(yt_cfg["credentials_file"])
        self.token_file = Path(yt_cfg["token_file"])
        self._youtube = None

    def _authenticate(self):
        """OAuth 2.0 flow: reuse saved token or launch browser for consent."""
        creds = None

        if self.token_file.exists():
            creds = Credentials.from_authorized_user_file(
                str(self.token_file), SCOPES
            )

        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                if not self.credentials_file.exists():
                    raise FileNotFoundError(
                        f"YouTube OAuth credentials not found: {self.credentials_file}\n"
                        "Download client_secrets.json from Google Cloud Console → "
                        "APIs & Services → Credentials → OAuth 2.0 Client IDs"
                    )
                flow = InstalledAppFlow.from_client_secrets_file(
                    str(self.credentials_file), SCOPES
                )
                creds = flow.run_local_server(port=0)

            self.token_file.parent.mkdir(parents=True, exist_ok=True)
            self.token_file.write_text(creds.to_json())
            logger.info("YouTube credentials saved to %s", self.token_file)

        return creds

    def get_service(self):
        if self._youtube is None:
            creds = self._authenticate()
            self._youtube = build("youtube", "v3", credentials=creds)
        return self._youtube

    def upload_video(self, metadata: dict[str, Any]) -> str | None:
        """
        Upload a video to YouTube with resumable upload and metadata.
        Returns the video ID on success, None on failure.
        """
        youtube = self.get_service()
        video_path = Path(metadata["video_path"])

        if not video_path.exists():
            logger.error("Video file not found: %s", video_path)
            return None

        body = {
            "snippet": {
                "title": metadata["title"][:100],
                "description": metadata["description"][:5000],
                "tags": metadata["tags"][:500],
                "categoryId": metadata.get("category_id", "10"),
                "defaultLanguage": metadata.get("default_language", "en"),
            },
            "status": {
                "privacyStatus": metadata.get("privacy_status", "unlisted"),
                "selfDeclaredMadeForKids": metadata.get("made_for_kids", False),
            },
        }

        media = MediaFileUpload(
            str(video_path),
            mimetype="video/mp4",
            resumable=True,
            chunksize=50 * 1024 * 1024,  # 50 MB chunks
        )

        request = youtube.videos().insert(
            part="snippet,status",
            body=body,
            media_body=media,
        )

        video_id = self._resumable_upload(request, metadata["title"])

        if video_id:
            # Set thumbnail if available
            thumb = metadata.get("thumbnail_path")
            if thumb and Path(thumb).exists():
                self._set_thumbnail(youtube, video_id, thumb)

            # Log AI disclosure note
            if metadata.get("ai_disclosure"):
                logger.info(
                    "AI disclosure included in description for video %s. "
                    "Remember to also check the 'Altered content' box in YouTube Studio "
                    "if the automated flag isn't set via API.",
                    video_id,
                )

        return video_id

    def _resumable_upload(self, request, title: str) -> str | None:
        """Execute resumable upload with exponential backoff retry."""
        response = None
        error = None
        retry = 0

        logger.info("Starting upload: %s", title)

        while response is None:
            try:
                status, response = request.next_chunk()
                if status:
                    pct = int(status.progress() * 100)
                    logger.info("Upload progress: %d%%", pct)
            except HttpError as e:
                if e.resp.status in RETRIABLE_STATUS_CODES:
                    error = f"Retriable HTTP error {e.resp.status}: {e.content}"
                else:
                    raise
            except RETRIABLE_EXCEPTIONS as e:
                error = f"Retriable error: {e}"

            if error is not None:
                retry += 1
                if retry > MAX_RETRIES:
                    logger.error("Upload failed after %d retries", MAX_RETRIES)
                    return None

                sleep_seconds = random.random() * (2 ** retry)
                logger.warning(
                    "%s — retrying in %.1fs (attempt %d/%d)",
                    error, sleep_seconds, retry, MAX_RETRIES,
                )
                time.sleep(sleep_seconds)
                error = None

        video_id = response.get("id")
        logger.info(
            "Upload complete! Video ID: %s — https://youtu.be/%s",
            video_id, video_id,
        )
        return video_id

    def _set_thumbnail(self, youtube, video_id: str, thumb_path: str) -> None:
        try:
            youtube.thumbnails().set(
                videoId=video_id,
                media_body=MediaFileUpload(thumb_path, mimetype="image/jpeg"),
            ).execute()
            logger.info("Thumbnail set for video %s", video_id)
        except HttpError as e:
            logger.warning("Failed to set thumbnail: %s", e)


def _preview_export_dir(config: dict[str, Any]) -> Path:
    return Path(config["output"]["manifest_file"]).resolve().parent / "youtube_preview"


def _write_preview_files(
    block_id: str,
    metadata: dict[str, Any],
    base_dir: Path,
) -> Path:
    """Write title.txt, description.txt, tags.txt for manual YouTube Studio paste or records."""
    out = base_dir / block_id
    out.mkdir(parents=True, exist_ok=True)
    (out / "title.txt").write_text(metadata["title"].strip() + "\n", encoding="utf-8")
    (out / "description.txt").write_text(metadata["description"], encoding="utf-8")
    (out / "tags.txt").write_text("\n".join(metadata["tags"]) + "\n", encoding="utf-8")
    logger.info("Wrote preview files under %s", out)
    return out


def _log_dry_run_preview(block: dict[str, Any], metadata: dict[str, Any]) -> None:
    """Log what would be uploaded (no API calls)."""
    vpath = Path(metadata["video_path"])
    logger.info("── Block %s ──", block["id"])
    logger.info("  Video file: %s", vpath.resolve())
    logger.info("  File exists: %s", vpath.exists())
    logger.info("  Title: %s", metadata["title"])
    logger.info("  Privacy: %s", metadata["privacy_status"])
    thumb = metadata.get("thumbnail_path")
    if thumb:
        tp = Path(thumb)
        logger.info("  Thumbnail: %s (exists=%s)", tp, tp.exists())
    tag_preview = metadata["tags"][:15]
    extra = len(metadata["tags"]) - len(tag_preview)
    tags_str = ", ".join(tag_preview) + (f", … (+{extra} more)" if extra > 0 else "")
    logger.info("  Tags: %s", tags_str)
    desc = metadata["description"]
    clip = 600
    logger.info(
        "  Description (%d chars, first %d):\n%s",
        len(desc),
        min(clip, len(desc)),
        desc[:clip] + ("…" if len(desc) > clip else ""),
    )


def upload_all_blocks(
    config: dict[str, Any],
    *,
    dry_run: bool = False,
    write_preview: bool = False,
) -> None:
    """Upload all assembled blocks to YouTube, optionally preview/export metadata only."""
    from .metadata_builder import build_upload_metadata

    manifest = load_manifest(config)
    blocks = manifest.get("blocks", [])
    songs = manifest.get("songs", [])

    if not blocks:
        logger.warning("No blocks in manifest — run block assembly first")
        return

    uploads = list(manifest.get("uploads", []))
    uploaded_blocks = {u["block_id"] for u in uploads}

    preview_base = _preview_export_dir(config) if write_preview else None

    uploader: YouTubeUploader | None = None if dry_run else YouTubeUploader(config)

    for block in blocks:
        already_up = block["id"] in uploaded_blocks

        if already_up and not dry_run and not write_preview:
            logger.info("Skipping %s (already uploaded)", block["id"])
            continue

        metadata = build_upload_metadata(block, songs, config)

        if write_preview and preview_base is not None:
            _write_preview_files(block["id"], metadata, preview_base)

        if dry_run:
            if already_up:
                logger.info("%s — already uploaded; metadata shown below for reference", block["id"])
            _log_dry_run_preview(block, metadata)
            continue

        if already_up:
            continue

        assert uploader is not None
        video_id = uploader.upload_video(metadata)

        if video_id:
            uploads.append({
                "block_id": block["id"],
                "video_id": video_id,
                "url": f"https://youtu.be/{video_id}",
                "title": metadata["title"],
                "privacy": metadata["privacy_status"],
            })
            manifest["uploads"] = uploads
            save_manifest(config, manifest)
            logger.info("Uploaded %s → https://youtu.be/%s", block["id"], video_id)
        else:
            logger.error("Failed to upload %s", block["id"])

    if dry_run:
        pending = sum(1 for b in blocks if b["id"] not in uploaded_blocks)
        logger.info(
            "Dry run complete — %d block(s) still pending upload (see logs above)",
            pending,
        )
    else:
        logger.info("Upload complete: %d/%d blocks", len(uploads), len(blocks))
