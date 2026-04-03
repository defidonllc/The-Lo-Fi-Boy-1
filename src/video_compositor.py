"""FFmpeg video compositor: Ken Burns effect, crossfades, YouTube-spec encoding."""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path
from typing import Any

from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn

from .utils import logger, load_manifest, save_manifest, ensure_dirs


# ---------------------------------------------------------------------------
# YouTube-spec encoding defaults
# ---------------------------------------------------------------------------

YOUTUBE_DEFAULTS = {
    "video_codec": "libx264",
    "video_profile": "high",
    "video_bitrate": "8M",
    "pixel_format": "yuv420p",
    "audio_codec": "aac",
    "audio_bitrate": "384k",
    "audio_sample_rate": 48000,
    "fps": 30,
    "resolution": "1920x1080",
}


def _vcfg(config: dict[str, Any]) -> dict[str, Any]:
    """Merge config video section with defaults."""
    return {**YOUTUBE_DEFAULTS, **config.get("video", {})}


def _run_ffmpeg(cmd: list[str], description: str = "") -> None:
    logger.debug("FFmpeg: %s", " ".join(cmd))
    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        logger.error("FFmpeg stderr:\n%s", result.stderr[-2000:])
        raise RuntimeError(f"FFmpeg failed ({description}): exit {result.returncode}")


# ---------------------------------------------------------------------------
# Ken Burns effect on a single image for a given duration
# ---------------------------------------------------------------------------


def _ken_burns_segment(
    image_path: Path,
    duration: float,
    output_path: Path,
    config: dict[str, Any],
    direction: int = 0,
) -> Path:
    """
    Create a video segment from a single image with slow zoom/pan.

    direction 0 = zoom in, 1 = zoom out, 2 = pan left, 3 = pan right
    """
    vc = _vcfg(config)
    w, h = vc["resolution"].split("x")
    fps = vc["fps"]
    kb = config.get("video", {}).get("ken_burns", {})
    zoom_start, zoom_end = kb.get("zoom_range", [1.0, 1.15])

    total_frames = int(duration * fps)

    if direction == 0:  # zoom in
        zoompan = (
            f"zoompan=z='min({zoom_end},max({zoom_start},"
            f"{zoom_start}+(({zoom_end}-{zoom_start})*(on/{total_frames}))))'"
            f":x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
            f":d={total_frames}:s={w}x{h}:fps={fps}"
        )
    elif direction == 1:  # zoom out
        zoompan = (
            f"zoompan=z='min({zoom_end},max({zoom_start},"
            f"{zoom_end}-(({zoom_end}-{zoom_start})*(on/{total_frames}))))'"
            f":x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
            f":d={total_frames}:s={w}x{h}:fps={fps}"
        )
    elif direction == 2:  # pan left to right
        zoompan = (
            f"zoompan=z='{zoom_start}'"
            f":x='(iw-iw/zoom)*(on/{total_frames})'"
            f":y='ih/2-(ih/zoom/2)'"
            f":d={total_frames}:s={w}x{h}:fps={fps}"
        )
    else:  # pan right to left
        zoompan = (
            f"zoompan=z='{zoom_start}'"
            f":x='(iw-iw/zoom)*(1-on/{total_frames})'"
            f":y='ih/2-(ih/zoom/2)'"
            f":d={total_frames}:s={w}x{h}:fps={fps}"
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        "ffmpeg", "-y",
        "-loop", "1",
        "-i", str(image_path),
        "-vf", zoompan,
        "-t", str(duration),
        "-c:v", vc["video_codec"],
        "-profile:v", vc["video_profile"],
        "-pix_fmt", vc["pixel_format"],
        "-b:v", vc["video_bitrate"],
        "-an",
        str(output_path),
    ]

    _run_ffmpeg(cmd, f"Ken Burns: {image_path.name}")
    return output_path


# ---------------------------------------------------------------------------
# Build per-song video: cycle through images with crossfades + audio
# ---------------------------------------------------------------------------


def compose_song_video(
    song: dict[str, Any],
    config: dict[str, Any],
) -> Path:
    """
    Create a complete video for one song:
    - Cycle through the song's images with Ken Burns + crossfade
    - Mux with the audio track
    - Encode to YouTube spec
    """
    vc = _vcfg(config)
    images = [Path(p) for p in song.get("images", []) if Path(p).exists()]
    audio_path = Path(song["audio_file"])
    duration = song.get("duration_seconds", 180.0)
    crossfade = config.get("video", {}).get("crossfade_seconds", 3)

    if not images:
        raise FileNotFoundError(f"No images for song {song['id']}")
    if not audio_path.exists():
        raise FileNotFoundError(f"Audio not found: {audio_path}")

    videos_dir = Path(config["output"]["videos_dir"])
    final_path = videos_dir / f"{song['id']}.mp4"

    if final_path.exists():
        logger.info("Song video already exists: %s", final_path)
        return final_path

    # Calculate how long to show each image
    num_images = len(images)
    overlap_total = crossfade * max(0, num_images - 1)
    per_image_dur = (duration + overlap_total) / num_images

    # Generate Ken Burns segments for each image
    segments: list[Path] = []
    tmp_dir = Path(tempfile.mkdtemp(prefix="lofi_comp_"))

    for idx, img in enumerate(images):
        seg_path = tmp_dir / f"seg_{idx:03d}.mp4"
        direction = idx % 4
        _ken_burns_segment(img, per_image_dur, seg_path, config, direction)
        segments.append(seg_path)

    # Crossfade the segments together
    if len(segments) == 1:
        merged_video = segments[0]
    else:
        merged_video = _crossfade_segments(segments, crossfade, tmp_dir, config)

    # Mux merged visual + audio into final YouTube-spec MP4
    cmd = [
        "ffmpeg", "-y",
        "-i", str(merged_video),
        "-i", str(audio_path),
        "-map", "0:v",
        "-map", "1:a",
        "-c:v", vc["video_codec"],
        "-profile:v", vc["video_profile"],
        "-pix_fmt", vc["pixel_format"],
        "-b:v", vc["video_bitrate"],
        "-r", str(vc["fps"]),
        "-c:a", vc["audio_codec"],
        "-b:a", vc["audio_bitrate"],
        "-ar", str(vc["audio_sample_rate"]),
        "-movflags", "+faststart",
        "-shortest",
        str(final_path),
    ]

    _run_ffmpeg(cmd, f"Final mux: {song['id']}")

    # Cleanup temp files
    for seg in segments:
        seg.unlink(missing_ok=True)
    merged_video.unlink(missing_ok=True)
    tmp_dir.rmdir()

    logger.info("Composed video: %s (%.1f MB)", final_path, final_path.stat().st_size / 1e6)
    return final_path


def _crossfade_segments(
    segments: list[Path],
    crossfade: float,
    tmp_dir: Path,
    config: dict[str, Any],
) -> Path:
    """Apply xfade filter between consecutive video segments."""
    vc = _vcfg(config)

    current = segments[0]
    for i in range(1, len(segments)):
        output = tmp_dir / f"xfade_{i:03d}.mp4"

        # xfade offset = duration of current accumulated video - crossfade
        probe_dur = _probe_duration(current)
        offset = max(0, probe_dur - crossfade)

        cmd = [
            "ffmpeg", "-y",
            "-i", str(current),
            "-i", str(segments[i]),
            "-filter_complex",
            f"xfade=transition=fade:duration={crossfade}:offset={offset}",
            "-c:v", vc["video_codec"],
            "-profile:v", vc["video_profile"],
            "-pix_fmt", vc["pixel_format"],
            "-b:v", vc["video_bitrate"],
            "-an",
            str(output),
        ]

        _run_ffmpeg(cmd, f"Crossfade segment {i}")

        if current != segments[0]:
            current.unlink(missing_ok=True)
        current = output

    return current


def _probe_duration(path: Path) -> float:
    """Get video duration using ffprobe."""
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


# ---------------------------------------------------------------------------
# Batch compose all songs
# ---------------------------------------------------------------------------


def compose_all_videos(config: dict[str, Any]) -> None:
    """Compose video for every song in the manifest."""
    ensure_dirs(config)
    manifest = load_manifest(config)
    songs = manifest.get("songs", [])

    if not songs:
        logger.warning("No songs in manifest")
        return

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TextColumn("[progress.percentage]{task.percentage:>3.0f}%"),
    ) as progress:
        task = progress.add_task("Composing videos", total=len(songs))

        for song in songs:
            if song.get("video_file"):
                progress.advance(task)
                continue

            try:
                video_path = compose_song_video(song, config)
                song["video_file"] = str(video_path)
                save_manifest(config, manifest)
            except Exception as exc:
                logger.error("Failed to compose video for %s: %s", song["id"], exc)

            progress.advance(task)

    save_manifest(config, manifest)
    composed = sum(1 for s in songs if s.get("video_file"))
    logger.info("Video composition complete: %d/%d songs", composed, len(songs))
