"""Pipeline orchestrator: coordinates all stages with state tracking."""

from __future__ import annotations

from typing import Any

from .utils import logger, load_config, load_manifest, save_manifest, ensure_dirs
from .song_generator import generate_all_songs
from .image_generator import generate_images_for_songs
from .video_compositor import compose_all_videos
from .block_assembler import assemble_blocks
from .youtube_uploader import upload_all_blocks


STAGES = [
    "generate_songs",
    "generate_images",
    "compose_videos",
    "assemble_blocks",
    "upload",
]


def run_pipeline(
    config_path: str = "config.yaml",
    start_stage: str | None = None,
    end_stage: str | None = None,
) -> None:
    """
    Run the full pipeline or a subset of stages.

    start_stage/end_stage let you resume from or stop at a specific stage.
    Each stage is idempotent: it skips already-completed work via manifest.
    """
    config = load_config(config_path)
    ensure_dirs(config)

    start_idx = STAGES.index(start_stage) if start_stage else 0
    end_idx = STAGES.index(end_stage) + 1 if end_stage else len(STAGES)
    active_stages = STAGES[start_idx:end_idx]

    logger.info(
        "Pipeline starting — stages: %s",
        " → ".join(active_stages),
    )

    for stage in active_stages:
        logger.info("=" * 60)
        logger.info("STAGE: %s", stage)
        logger.info("=" * 60)

        if stage == "generate_songs":
            generate_all_songs(config)

        elif stage == "generate_images":
            generate_images_for_songs(config)

        elif stage == "compose_videos":
            compose_all_videos(config)

        elif stage == "assemble_blocks":
            assemble_blocks(config)

        elif stage == "upload":
            upload_all_blocks(config)

    manifest = load_manifest(config)
    _print_summary(manifest)


def _print_summary(manifest: dict[str, Any]) -> None:
    songs = manifest.get("songs", [])
    blocks = manifest.get("blocks", [])
    uploads = manifest.get("uploads", [])

    logger.info("=" * 60)
    logger.info("PIPELINE SUMMARY")
    logger.info("=" * 60)
    logger.info("Songs generated:   %d", len(songs))
    logger.info(
        "Songs with images: %d",
        sum(1 for s in songs if s.get("images")),
    )
    logger.info(
        "Songs with video:  %d",
        sum(1 for s in songs if s.get("video_file")),
    )
    logger.info("Blocks assembled:  %d", len(blocks))
    logger.info("Videos uploaded:   %d", len(uploads))

    for u in uploads:
        logger.info("  → %s: %s", u["title"], u["url"])
