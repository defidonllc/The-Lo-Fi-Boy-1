"""Placeholder songs for pipeline testing without Suno (silent MP3 + manifest rows)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

from .utils import ensure_dirs, load_config, load_manifest, logger, save_manifest


def _probe_duration(path: Path) -> float:
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "quiet",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    try:
        return float(result.stdout.strip())
    except ValueError:
        return 180.0


def _ffmpeg_silent_mp3(path: Path, duration: float) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found on PATH (required for seed-demo)")
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg,
        "-y",
        "-f",
        "lavfi",
        "-i",
        "anullsrc=r=48000:cl=stereo",
        "-t",
        str(duration),
        "-c:a",
        "libmp3lame",
        "-q:a",
        "4",
        str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(
            f"ffmpeg failed: {proc.stderr[-1500:] if proc.stderr else proc.returncode}"
        )


def seed_demo_songs(
    config: dict[str, Any],
    *,
    genre: str,
    count: int,
    duration_seconds: float,
) -> None:
    """
    Append `count` manifest songs under `genre` using silent placeholder MP3s.

    Skips song ids already present. Reuses existing audio files on disk if found.
    """
    ensure_dirs(config)
    genres_cfg = {g["name"]: g for g in config["songs"]["genres"]}
    if genre not in genres_cfg:
        names = ", ".join(sorted(genres_cfg))
        raise ValueError(f"Unknown genre {genre!r}. Configured: {names}")

    g = genres_cfg[genre]
    manifest = load_manifest(config)
    songs: list[dict[str, Any]] = list(manifest.get("songs", []))
    existing_ids = {s["id"] for s in songs}
    audio_dir = Path(config["output"]["audio_dir"])

    for i in range(count):
        song_id = f"{genre}_{i + 1:03d}"
        if song_id in existing_ids:
            logger.info("Skipping %s (already in manifest)", song_id)
            continue

        out_mp3 = audio_dir / f"{song_id}.mp3"
        if not out_mp3.exists():
            logger.info("Creating silent placeholder %s (%.0fs)", out_mp3.name, duration_seconds)
            _ffmpeg_silent_mp3(out_mp3, duration_seconds)
        else:
            logger.info("Using existing audio file %s", out_mp3)

        dur = _probe_duration(out_mp3)
        title = f"{genre.replace('_', ' ').title()} — Track {i + 1} (demo)"
        songs.append(
            {
                "id": song_id,
                "title": title,
                "genre": genre,
                "style": g["style_prompt"],
                "mood": g.get("mood", ""),
                "prompt": f"Demo placeholder (no Suno). {g.get('mood', '')}",
                "task_id": "demo_seed",
                "audio_file": str(out_mp3.resolve()),
                "duration_seconds": dur,
                "status": "demo_seed",
            }
        )
        existing_ids.add(song_id)

    manifest["songs"] = songs
    save_manifest(config, manifest)
    logger.info("Demo seed complete: %d songs in manifest", len(songs))


def seed_demo_from_config_path(
    config_path: str | Path,
    *,
    genre: str,
    count: int,
    duration_seconds: float,
) -> None:
    cfg = load_config(config_path)
    seed_demo_songs(
        cfg,
        genre=genre,
        count=count,
        duration_seconds=duration_seconds,
    )
