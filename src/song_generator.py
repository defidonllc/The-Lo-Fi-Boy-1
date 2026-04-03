"""Suno API integration for AI music generation."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import requests
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn

from .utils import (
    InsufficientCreditsError,
    ensure_dirs,
    load_manifest,
    logger,
    retry,
    save_manifest,
)

# sunoapi.com POST /suno/create — allowed "mv" values (API validation error if wrong).
_SUNOAPI_COM_MV_ALLOWED: tuple[str, ...] = (
    "sonic-v3-5",
    "sonic-v4",
    "sonic-v4-5",
    "sonic-v4-5-plus",
    "sonic-v5",
    "sonic-v5-5",
)


def _normalize_sunoapi_com_mv(suno_cfg: dict[str, Any]) -> str:
    """Pick a valid mv for api.sunoapi.com from config mv or legacy model name."""
    allowed_lc = {x.lower(): x for x in _SUNOAPI_COM_MV_ALLOWED}
    raw_mv = suno_cfg.get("mv")
    if raw_mv is not None and str(raw_mv).strip():
        key = str(raw_mv).strip().lower()
        if key in allowed_lc:
            return allowed_lc[key]
        logger.warning(
            "suno.mv %r is not a valid sonic-* id; using fallback. Allowed: %s",
            raw_mv,
            ", ".join(_SUNOAPI_COM_MV_ALLOWED),
        )

    model = str(suno_cfg.get("model", "")).upper().replace(" ", "").replace("-", "_")
    legacy: dict[str, str] = {
        "V3_5": "sonic-v3-5",
        "V3": "sonic-v3-5",
        "V4": "sonic-v4",
        "V4_5": "sonic-v4-5",
        "V4_5PLUS": "sonic-v4-5-plus",
        "V4_5_PLUS": "sonic-v4-5-plus",
        "V5": "sonic-v5",
        "V5_5": "sonic-v5-5",
        "V5-5": "sonic-v5-5",
    }
    if model in legacy:
        return legacy[model]
    if "V5_5" in model or "V55" in model:
        return "sonic-v5-5"
    if "V4_5" in model or "V45" in model:
        return "sonic-v4-5"
    if "PLUS" in model:
        return "sonic-v4-5-plus"

    return "sonic-v5"


class SunoClient:
    """Synchronous client for Suno music generation via third-party API."""

    def __init__(self, config: dict[str, Any]):
        suno_cfg = config["suno"]
        self.api_key = suno_cfg["api_key"]
        self.base_url = suno_cfg["base_url"].rstrip("/")
        self.model = suno_cfg["model"]
        self.poll_interval = suno_cfg["poll_interval_seconds"]
        self.max_polls = suno_cfg["max_poll_attempts"]
        self.output_dir = Path(config["output"]["audio_dir"])
        self.instrumental = bool(suno_cfg.get("instrumental", False))
        self._mv_sunoapi_com = _normalize_sunoapi_com_mv(suno_cfg)
        self._sunoapi_com = "sunoapi.com" in self.base_url.lower()
        self.headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    @retry(max_attempts=3, delay=5.0, skip_exceptions=(InsufficientCreditsError,))
    def submit_generation(self, prompt: str, style: str, title: str) -> str:
        """Submit a song generation task. Returns task_id."""
        if self._sunoapi_com:
            return self._submit_sunoapi_com(prompt, title)

        payload = {
            "model": self.model,
            "customMode": True,
            "instrumental": self.instrumental,
            "prompt": prompt,
            "style": style,
            "title": title,
            "callBackUrl": "",
        }
        resp = requests.post(
            f"{self.base_url}/generate",
            json=payload,
            headers=self.headers,
            timeout=30,
        )
        resp.raise_for_status()
        body = resp.json()

        if body.get("code") != 200:
            raise RuntimeError(f"Suno API error: {body.get('msg', body)}")

        task_id = (body.get("data") or {}).get("taskId")
        if not task_id:
            raise ValueError(f"No taskId in response: {body}")
        logger.info("Submitted generation task %s for '%s'", task_id, title)
        return task_id

    def _submit_sunoapi_com(self, prompt: str, title: str) -> str:
        """POST /suno/create (sunoapi.com): gpt_description_prompt + make_instrumental + mv."""
        payload: dict[str, Any] = {
            "gpt_description_prompt": prompt,
            "make_instrumental": self.instrumental,
            "mv": self._mv_sunoapi_com,
        }

        resp = requests.post(
            f"{self.base_url}/suno/create",
            json=payload,
            headers=self.headers,
            timeout=60,
        )
        body = resp.json() if resp.content else {}

        if resp.status_code == 402:
            raise InsufficientCreditsError(
                "Suno API: insufficient credits (402). "
                f"{body.get('error', body)}"
            )
        if 400 <= resp.status_code < 500:
            raise RuntimeError(
                f"Suno API HTTP {resp.status_code}: {body or resp.text[:800]}"
            )
        if resp.status_code >= 400:
            resp.raise_for_status()

        if body.get("message") != "success":
            raise RuntimeError(f"Suno API error: {body}")
        task_id = body.get("task_id")
        if not task_id:
            raise ValueError(f"No task_id in response: {body}")
        logger.info("Submitted generation task %s for '%s'", task_id, title)
        return str(task_id)

    _COM_CLIP_SUCCESS = {"succeeded"}
    _COM_CLIP_FAILURE = {"failed", "error", "cancelled", "canceled"}

    @retry(max_attempts=3, delay=2.0)
    def poll_status(self, task_id: str) -> dict[str, Any]:
        """Poll task status (shape depends on provider)."""
        if self._sunoapi_com:
            return self._poll_sunoapi_com(task_id)

        resp = requests.get(
            f"{self.base_url}/generate/record-info",
            params={"taskId": task_id},
            headers=self.headers,
            timeout=30,
        )
        resp.raise_for_status()
        body = resp.json()
        if body.get("code") != 200:
            raise RuntimeError(f"Suno poll error: {body.get('msg', body)}")
        return body.get("data", {})

    def _poll_sunoapi_com(self, task_id: str) -> dict[str, Any]:
        """GET /suno/task/{task_id}: 202 while running; 200 with clip list when ready."""
        resp = requests.get(
            f"{self.base_url}/suno/task/{task_id}",
            headers={"Authorization": f"Bearer {self.api_key}"},
            timeout=60,
        )

        if resp.status_code == 202:
            return {"_provider": "sunoapi_com", "status": "PENDING", "clips": []}

        if resp.status_code == 404:
            try:
                err = resp.json().get("error", resp.text)
            except Exception:
                err = resp.text
            raise RuntimeError(f"Suno task not found: {err}")

        resp.raise_for_status()
        body = resp.json()

        if body.get("code") != 200:
            raise RuntimeError(f"Suno poll error: {body.get('msg', body)}")

        clips: list[dict[str, Any]] = body.get("data") or []
        if not clips:
            return {"_provider": "sunoapi_com", "status": "PENDING", "clips": []}

        states = [((c.get("state") or "").lower()) for c in clips]
        if any(s in self._COM_CLIP_FAILURE for s in states):
            bad = next(c for c in clips if (c.get("state") or "").lower() in self._COM_CLIP_FAILURE)
            raise RuntimeError(
                f"Suno generation failed: clip state={bad.get('state')!r}"
            )

        if all(s in self._COM_CLIP_SUCCESS for s in states):
            return {"_provider": "sunoapi_com", "status": "SUCCESS", "clips": clips}

        return {"_provider": "sunoapi_com", "status": "PENDING", "clips": clips}

    _TERMINAL_SUCCESS = {"SUCCESS"}
    _TERMINAL_FAILURE = {
        "CREATE_TASK_FAILED", "GENERATE_AUDIO_FAILED",
        "CALLBACK_EXCEPTION", "SENSITIVE_WORD_ERROR",
    }

    def wait_for_completion(self, task_id: str) -> dict[str, Any]:
        """Block until a task completes or times out."""
        for attempt in range(self.max_polls):
            data = self.poll_status(task_id)

            if data.get("_provider") == "sunoapi_com":
                status = (data.get("status") or "").upper()
                if status in self._TERMINAL_SUCCESS:
                    return data
                if status in self._TERMINAL_FAILURE:
                    raise RuntimeError(
                        f"Task {task_id} failed ({status}): "
                        f"{data.get('errorMessage', 'unknown')}"
                    )
                logger.debug(
                    "Task %s status: %s (poll %d/%d)",
                    task_id, status or "PENDING", attempt + 1, self.max_polls,
                )
                time.sleep(self.poll_interval)
                continue

            status = (data.get("status") or "").upper()
            if status in self._TERMINAL_SUCCESS:
                return data
            if status in self._TERMINAL_FAILURE:
                raise RuntimeError(
                    f"Task {task_id} failed ({status}): "
                    f"{data.get('errorMessage', 'unknown')}"
                )

            logger.debug("Task %s status: %s (poll %d/%d)", task_id, status, attempt + 1, self.max_polls)
            time.sleep(self.poll_interval)

        raise TimeoutError(
            f"Task {task_id} did not complete within "
            f"{self.max_polls * self.poll_interval}s"
        )

    @retry(max_attempts=3, delay=3.0)
    def download_audio(self, audio_url: str, filename: str) -> Path:
        """Download the generated audio file."""
        self.output_dir.mkdir(parents=True, exist_ok=True)
        out_path = self.output_dir / filename

        resp = requests.get(audio_url, timeout=120, stream=True)
        resp.raise_for_status()

        with open(out_path, "wb") as f:
            for chunk in resp.iter_content(chunk_size=8192):
                f.write(chunk)

        logger.info("Downloaded %s (%.1f MB)", out_path, out_path.stat().st_size / 1e6)
        return out_path

    def _extract_audio_url(self, data: dict[str, Any]) -> str:
        """Extract the audio download URL from a completed task response.

        The record-info endpoint nests audio data at
        data.response.sunoData[].audioUrl.
        """
        if data.get("_provider") == "sunoapi_com":
            clips = data.get("clips") or []
            for clip in clips:
                if (clip.get("state") or "").lower() in self._COM_CLIP_SUCCESS:
                    url = clip.get("audio_url") or clip.get("audioUrl")
                    if url:
                        return str(url)
            raise ValueError(f"No succeeded clip with audio_url: {data}")

        response = data.get("response") or {}
        suno_data = response.get("sunoData") or []
        if suno_data and isinstance(suno_data, list):
            url = suno_data[0].get("audioUrl") or suno_data[0].get("audio_url")
            if url:
                return url

        if "audio_url" in data:
            return data["audio_url"]
        raise ValueError(f"Cannot find audio URL in response: {data}")

    def generate_song(
        self, genre_name: str, style: str, mood: str, index: int
    ) -> dict[str, Any]:
        """Full lifecycle: submit -> poll -> download. Returns song metadata."""
        title = f"{genre_name.replace('_', ' ').title()} — Track {index + 1}"
        prompt = f"Create a {mood} song. Style: {style}"

        task_id = self.submit_generation(prompt, style, title)
        result = self.wait_for_completion(task_id)
        audio_url = self._extract_audio_url(result)

        safe_name = f"{genre_name}_{index + 1:03d}.mp3"
        audio_path = self.download_audio(audio_url, safe_name)

        duration = _get_audio_duration(audio_path)

        return {
            "id": f"{genre_name}_{index + 1:03d}",
            "title": title,
            "genre": genre_name,
            "style": style,
            "mood": mood,
            "prompt": prompt,
            "task_id": task_id,
            "audio_file": str(audio_path),
            "duration_seconds": duration,
            "status": "generated",
        }


def _get_audio_duration(path: Path) -> float:
    """Get duration of an audio file in seconds using mutagen."""
    try:
        from mutagen.mp3 import MP3

        audio = MP3(str(path))
        return audio.info.length
    except Exception:
        logger.warning("Could not read duration for %s, defaulting to 180s", path)
        return 180.0


def generate_all_songs(config: dict[str, Any]) -> list[dict[str, Any]]:
    """Generate all songs defined in config, updating manifest as we go."""
    ensure_dirs(config)
    manifest = load_manifest(config)
    existing_ids = {s["id"] for s in manifest.get("songs", [])}

    client = SunoClient(config)
    genres = config["songs"]["genres"]

    all_songs = list(manifest.get("songs", []))

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TextColumn("[progress.percentage]{task.percentage:>3.0f}%"),
    ) as progress:
        total = sum(g["count"] for g in genres)
        task = progress.add_task("Generating songs", total=total)

        for genre_cfg in genres:
            name = genre_cfg["name"]
            style = genre_cfg["style_prompt"]
            mood = genre_cfg.get("mood", "")

            for i in range(genre_cfg["count"]):
                song_id = f"{name}_{i + 1:03d}"
                if song_id in existing_ids:
                    logger.info("Skipping %s (already generated)", song_id)
                    progress.advance(task)
                    continue

                try:
                    song_meta = client.generate_song(name, style, mood, i)
                    all_songs.append(song_meta)
                    existing_ids.add(song_id)

                    manifest["songs"] = all_songs
                    save_manifest(config, manifest)
                except Exception as exc:
                    logger.error("Failed to generate %s: %s", song_id, exc)

                progress.advance(task)

    manifest["songs"] = all_songs
    save_manifest(config, manifest)
    logger.info("Song generation complete: %d songs", len(all_songs))
    return all_songs
