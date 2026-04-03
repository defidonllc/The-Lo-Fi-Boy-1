"""Build YouTube video metadata: titles, descriptions, tags, thumbnails."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader
from PIL import Image, ImageDraw, ImageFont

from .utils import logger


def _load_template() -> Environment:
    templates_dir = Path(__file__).parent.parent / "templates"
    return Environment(
        loader=FileSystemLoader(str(templates_dir)),
        keep_trailing_newline=True,
    )


MOOD_DESCRIPTIONS = {
    "lofi": (
        "Chill lo-fi hip hop beats to relax, study, and focus. "
        "Let the warm jazzy loops carry you through your day."
    ),
    "ambient": (
        "Ethereal ambient soundscapes for deep relaxation, meditation, and sleep. "
        "Float through dreamlike textures and gentle atmospheres."
    ),
    "edm": (
        "Uplifting melodic EDM and progressive house vibes. "
        "Energize your workout, drive, or creative session."
    ),
    "chillpop": (
        "Dreamy chill pop with soft vocals and warm acoustic tones. "
        "Perfect background music for a cozy day."
    ),
}


def build_title(block: dict[str, Any], config: dict[str, Any]) -> str:
    genre = block["genre"]
    duration = block["total_duration_formatted"]
    genre_label = genre.replace("_", " ").title()

    templates = {
        "lofi": f"Lo-Fi Chill Beats — {duration} Study & Relax Mix",
        "ambient": f"Ambient Dreamscapes — {duration} Sleep & Meditation Mix",
        "edm": f"Melodic EDM — {duration} Uplifting Progressive Mix",
        "chillpop": f"Chill Pop Vibes — {duration} Feel-Good Mix",
    }

    return templates.get(genre, f"{genre_label} — {duration} Mix")


def build_description(block: dict[str, Any], config: dict[str, Any]) -> str:
    env = _load_template()
    template = env.get_template("description.txt.j2")

    genre = block["genre"]
    channel = config.get("youtube", {}).get("channel_handle", "@The-Lo-Fi-Boy-1")

    tracks = [
        {"timestamp": ch["timestamp"], "title": ch["title"]}
        for ch in block.get("chapters", [])
    ]

    return template.render(
        block_title=build_title(block, config),
        channel_handle=channel,
        mood_description=MOOD_DESCRIPTIONS.get(genre, f"A curated {genre} mix."),
        tracks=tracks,
        genre=genre,
    )


def build_tags(block: dict[str, Any], config: dict[str, Any]) -> list[str]:
    base_tags = list(config.get("youtube", {}).get("tags", []))
    genre = block["genre"]

    genre_tags = {
        "lofi": ["lofi hip hop", "study beats", "chill hop", "jazzy beats", "lo-fi"],
        "ambient": ["ambient music", "sleep music", "meditation", "relaxation", "soundscape"],
        "edm": ["melodic edm", "progressive house", "electronic", "uplifting trance"],
        "chillpop": ["chill pop", "indie pop", "acoustic", "dreamy pop", "soft music"],
    }

    return list(dict.fromkeys(base_tags + genre_tags.get(genre, [genre])))


def generate_thumbnail(
    block: dict[str, Any],
    songs: list[dict[str, Any]],
    config: dict[str, Any],
) -> Path | None:
    """Pick the first image from the block's songs and add title text overlay."""
    # Find first available image from songs in this block
    source_image: Path | None = None
    for song_id in block.get("song_ids", []):
        matching = [s for s in songs if s["id"] == song_id]
        if matching and matching[0].get("images"):
            candidate = Path(matching[0]["images"][0])
            if candidate.exists():
                source_image = candidate
                break

    if source_image is None:
        logger.warning("No source image for thumbnail of %s", block["id"])
        return None

    videos_dir = Path(config["output"]["videos_dir"])
    thumb_path = videos_dir / f"{block['id']}_thumb.jpg"

    img = Image.open(source_image).convert("RGB")
    img = img.resize((1280, 720), Image.LANCZOS)

    draw = ImageDraw.Draw(img)

    # Semi-transparent overlay bar at bottom
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    overlay_draw = ImageDraw.Draw(overlay)
    bar_top = 720 - 140
    overlay_draw.rectangle([(0, bar_top), (1280, 720)], fill=(0, 0, 0, 160))
    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(img)

    title = build_title(block, config)

    try:
        font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 42)
    except OSError:
        font = ImageFont.load_default()

    bbox = draw.textbbox((0, 0), title, font=font)
    text_w = bbox[2] - bbox[0]
    text_x = (1280 - text_w) // 2
    text_y = bar_top + 30

    draw.text((text_x + 2, text_y + 2), title, fill=(0, 0, 0), font=font)
    draw.text((text_x, text_y), title, fill=(255, 255, 255), font=font)

    channel = config.get("youtube", {}).get("channel_handle", "@The-Lo-Fi-Boy-1")
    try:
        small_font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 24)
    except OSError:
        small_font = ImageFont.load_default()

    ch_bbox = draw.textbbox((0, 0), channel, font=small_font)
    ch_w = ch_bbox[2] - ch_bbox[0]
    draw.text(
        ((1280 - ch_w) // 2, text_y + 55),
        channel,
        fill=(200, 200, 200),
        font=small_font,
    )

    img.save(thumb_path, "JPEG", quality=90)
    logger.info("Generated thumbnail: %s", thumb_path)
    return thumb_path


def build_upload_metadata(
    block: dict[str, Any],
    songs: list[dict[str, Any]],
    config: dict[str, Any],
) -> dict[str, Any]:
    """Build the complete metadata dict for a YouTube upload."""
    yt = config.get("youtube", {})
    thumb = generate_thumbnail(block, songs, config)

    return {
        "title": build_title(block, config),
        "description": build_description(block, config),
        "tags": build_tags(block, config),
        "category_id": yt.get("category_id", "10"),
        "privacy_status": yt.get("privacy_status", "unlisted"),
        "default_language": yt.get("default_language", "en"),
        "made_for_kids": yt.get("made_for_kids", False),
        "ai_disclosure": yt.get("ai_disclosure", True),
        "thumbnail_path": str(thumb) if thumb else None,
        "video_path": block["file"],
    }
