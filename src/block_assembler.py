"""Assemble individual song videos into ~2-hour blocks for YouTube upload."""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path
from typing import Any

from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn

from .utils import logger, load_manifest, save_manifest, ensure_dirs, format_duration


def _probe_duration(path: Path) -> float:
    result = subprocess.run(
        [
            "ffprobe", "-v", "quiet",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    try:
        return float(result.stdout.strip())
    except ValueError:
        return 180.0


def _plan_blocks(
    songs: list[dict[str, Any]],
    target_minutes: int,
    group_by_genre: bool,
) -> list[list[dict[str, Any]]]:
    """
    Partition songs into blocks that approximate target_minutes each.
    Optionally groups by genre first so each block is thematically consistent.
    """
    if group_by_genre:
        by_genre: dict[str, list[dict[str, Any]]] = {}
        for s in songs:
            by_genre.setdefault(s["genre"], []).append(s)
        ordered: list[dict[str, Any]] = []
        for genre_songs in by_genre.values():
            ordered.extend(genre_songs)
    else:
        ordered = list(songs)

    target_seconds = target_minutes * 60
    blocks: list[list[dict[str, Any]]] = []
    current_block: list[dict[str, Any]] = []
    current_dur = 0.0

    for song in ordered:
        dur = song.get("duration_seconds", 180.0)
        if current_dur + dur > target_seconds and current_block:
            blocks.append(current_block)
            current_block = []
            current_dur = 0.0
        current_block.append(song)
        current_dur += dur

    if current_block:
        blocks.append(current_block)

    return blocks


def _concat_videos(
    song_videos: list[Path],
    output_path: Path,
    crossfade: float,
    config: dict[str, Any],
) -> Path:
    """Concatenate song videos into a single block using FFmpeg concat demuxer."""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Use concat demuxer (fast, no re-encode if codecs match)
    concat_file = output_path.parent / f"{output_path.stem}_concat.txt"
    with open(concat_file, "w") as f:
        for vp in song_videos:
            f.write(f"file '{vp.resolve()}'\n")

    vc = config.get("video", {})

    cmd = [
        "ffmpeg", "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", str(concat_file),
        "-c:v", vc.get("video_codec", "libx264"),
        "-profile:v", vc.get("video_profile", "high"),
        "-pix_fmt", vc.get("pixel_format", "yuv420p"),
        "-b:v", vc.get("video_bitrate", "8M"),
        "-c:a", vc.get("audio_codec", "aac"),
        "-b:a", vc.get("audio_bitrate", "384k"),
        "-ar", str(vc.get("audio_sample_rate", 48000)),
        "-movflags", "+faststart",
        str(output_path),
    ]

    logger.info("Assembling block: %s (%d songs)", output_path.name, len(song_videos))
    result = subprocess.run(cmd, capture_output=True, text=True)
    concat_file.unlink(missing_ok=True)

    if result.returncode != 0:
        logger.error("FFmpeg concat stderr:\n%s", result.stderr[-2000:])
        raise RuntimeError(f"Block assembly failed: {output_path.name}")

    logger.info(
        "Block assembled: %s (%.1f MB)",
        output_path.name,
        output_path.stat().st_size / 1e6,
    )
    return output_path


def _build_chapter_markers(songs: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Build timestamp chapter list for YouTube description."""
    chapters = []
    offset = 0.0
    for song in songs:
        chapters.append({
            "timestamp": format_duration(offset),
            "title": song.get("title", song["id"]),
        })
        offset += song.get("duration_seconds", 180.0)
    return chapters


def assemble_blocks(config: dict[str, Any]) -> list[dict[str, Any]]:
    """
    Assemble all song videos into 2-hour blocks.
    Returns list of block metadata dicts.
    """
    ensure_dirs(config)
    manifest = load_manifest(config)
    songs = manifest.get("songs", [])

    songs_with_video = [s for s in songs if s.get("video_file") and Path(s["video_file"]).exists()]
    if not songs_with_video:
        logger.warning("No song videos found — run video composition first")
        return []

    block_cfg = config.get("blocks", {})
    target_min = block_cfg.get("target_duration_minutes", 120)
    crossfade = block_cfg.get("crossfade_between_songs_seconds", 2)
    group_genre = block_cfg.get("genre_grouping", True)

    planned = _plan_blocks(songs_with_video, target_min, group_genre)
    videos_dir = Path(config["output"]["videos_dir"])

    blocks_meta: list[dict[str, Any]] = []

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TextColumn("[progress.percentage]{task.percentage:>3.0f}%"),
    ) as progress:
        task = progress.add_task("Assembling blocks", total=len(planned))

        for block_idx, block_songs in enumerate(planned):
            block_id = f"block_{block_idx + 1:03d}"
            block_path = videos_dir / f"{block_id}.mp4"

            # Determine primary genre for this block
            genre_counts: dict[str, int] = {}
            for s in block_songs:
                genre_counts[s["genre"]] = genre_counts.get(s["genre"], 0) + 1
            primary_genre = max(genre_counts, key=genre_counts.get)  # type: ignore[arg-type]

            chapters = _build_chapter_markers(block_songs)
            total_dur = sum(s.get("duration_seconds", 180.0) for s in block_songs)

            if not block_path.exists():
                song_videos = [Path(s["video_file"]) for s in block_songs]
                _concat_videos(song_videos, block_path, crossfade, config)

            block_meta = {
                "id": block_id,
                "file": str(block_path),
                "genre": primary_genre,
                "song_count": len(block_songs),
                "total_duration_seconds": total_dur,
                "total_duration_formatted": format_duration(total_dur),
                "chapters": chapters,
                "song_ids": [s["id"] for s in block_songs],
            }
            blocks_meta.append(block_meta)
            progress.advance(task)

    manifest["blocks"] = blocks_meta
    save_manifest(config, manifest)
    logger.info("Block assembly complete: %d blocks", len(blocks_meta))
    return blocks_meta
