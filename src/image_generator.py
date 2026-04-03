"""AI image generation with Vertex AI Imagen, local SD, or FFmpeg placeholder images."""

from __future__ import annotations

import hashlib
import shutil
import subprocess
from pathlib import Path
from typing import Any, Protocol

from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn

from .utils import logger, retry, load_manifest, save_manifest, ensure_dirs


class ImageBackend(Protocol):
    def generate(self, prompt: str, output_path: Path) -> Path: ...


# ---------------------------------------------------------------------------
# Google Vertex AI Imagen backend
# ---------------------------------------------------------------------------


class VertexAIImagenBackend:
    def __init__(self, config: dict[str, Any]):
        cfg = config["image_generation"]["vertex_ai"]
        self.project_id = cfg["project_id"]
        self.location = cfg["location"]
        self.model_name = cfg["model"]
        self.aspect_ratio = cfg.get("aspect_ratio", "16:9")
        self.safety_level = cfg.get("safety_filter_level", "block_few")
        self._client = None

    def _get_model(self):
        if self._client is None:
            from google.cloud import aiplatform
            from vertexai.preview.vision_models import ImageGenerationModel

            aiplatform.init(project=self.project_id, location=self.location)
            self._client = ImageGenerationModel.from_pretrained(self.model_name)
        return self._client

    @retry(max_attempts=3, delay=5.0)
    def generate(self, prompt: str, output_path: Path) -> Path:
        model = self._get_model()
        response = model.generate_images(
            prompt=prompt,
            number_of_images=1,
            aspect_ratio=self.aspect_ratio,
            safety_filter_level=self.safety_level,
        )

        if not response.images:
            raise RuntimeError(f"No images returned for prompt: {prompt[:80]}...")

        output_path.parent.mkdir(parents=True, exist_ok=True)
        response.images[0].save(str(output_path))
        logger.info("Generated image: %s", output_path)
        return output_path


# ---------------------------------------------------------------------------
# Local Stable Diffusion (SDXL) backend
# ---------------------------------------------------------------------------


class LocalSDBackend:
    def __init__(self, config: dict[str, Any]):
        cfg = config["image_generation"]["local_sd"]
        self.model_id = cfg["model_id"]
        self.width = cfg["width"]
        self.height = cfg["height"]
        self.steps = cfg["num_inference_steps"]
        self.guidance = cfg["guidance_scale"]
        self._pipe = None

    def _get_pipe(self):
        if self._pipe is None:
            import torch
            from diffusers import StableDiffusionXLPipeline

            device = "mps" if torch.backends.mps.is_available() else (
                "cuda" if torch.cuda.is_available() else "cpu"
            )
            self._pipe = StableDiffusionXLPipeline.from_pretrained(
                self.model_id,
                torch_dtype=torch.float16 if device != "cpu" else torch.float32,
            ).to(device)
            logger.info("Loaded SD pipeline on %s", device)
        return self._pipe

    @retry(max_attempts=2, delay=3.0)
    def generate(self, prompt: str, output_path: Path) -> Path:
        pipe = self._get_pipe()
        image = pipe(
            prompt=prompt,
            width=self.width,
            height=self.height,
            num_inference_steps=self.steps,
            guidance_scale=self.guidance,
        ).images[0]

        output_path.parent.mkdir(parents=True, exist_ok=True)
        image.save(str(output_path))
        logger.info("Generated image: %s", output_path)
        return output_path


# ---------------------------------------------------------------------------
# Placeholder images (FFmpeg lavfi color — no ML or cloud)
# ---------------------------------------------------------------------------


class PlaceholderImageBackend:
    """Deterministic solid-color frame from SHA-256(prompt); exercises video pipeline offline."""

    def __init__(self, config: dict[str, Any]):
        cfg = config["image_generation"].get("placeholder", {})
        self.width = int(cfg.get("width", 1920))
        self.height = int(cfg.get("height", 1080))

    def generate(self, prompt: str, output_path: Path) -> Path:
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise RuntimeError("ffmpeg not found on PATH (required for placeholder images)")
        digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
        color = f"0x{digest[:6]}"
        output_path.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            ffmpeg,
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c={color}:s={self.width}x{self.height}:r=1",
            "-frames:v",
            "1",
            str(output_path),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(
                f"FFmpeg placeholder image failed: {proc.stderr[-1200:] if proc.stderr else proc.returncode}"
            )
        logger.info("Generated placeholder image: %s", output_path)
        return output_path


# ---------------------------------------------------------------------------
# Factory + orchestration
# ---------------------------------------------------------------------------


def _create_backend(config: dict[str, Any]) -> ImageBackend:
    backend_name = config["image_generation"]["backend"]
    if backend_name == "vertex_ai":
        return VertexAIImagenBackend(config)
    elif backend_name == "local_sd":
        return LocalSDBackend(config)
    elif backend_name == "placeholder":
        return PlaceholderImageBackend(config)
    else:
        raise ValueError(f"Unknown image backend: {backend_name}")


def _images_per_song(config: dict[str, Any]) -> int:
    ig = config["image_generation"]
    name = ig["backend"]
    return int(ig.get(name, {}).get("images_per_song", 3))


def generate_images_for_songs(config: dict[str, Any]) -> None:
    """Generate images for every song in the manifest that doesn't have them yet."""
    ensure_dirs(config)
    manifest = load_manifest(config)
    songs = manifest.get("songs", [])

    if not songs:
        logger.warning("No songs in manifest — run song generation first")
        return

    backend = _create_backend(config)
    images_dir = Path(config["output"]["images_dir"])
    genres_cfg = {g["name"]: g for g in config["songs"]["genres"]}
    images_per_song = _images_per_song(config)

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TextColumn("[progress.percentage]{task.percentage:>3.0f}%"),
    ) as progress:
        task = progress.add_task("Generating images", total=len(songs))

        for song in songs:
            if song.get("images"):
                progress.advance(task)
                continue

            genre_name = song["genre"]
            genre_cfg = genres_cfg.get(genre_name, {})
            prompts = genre_cfg.get("image_prompts", [])

            if not prompts:
                prompts = [f"{genre_name} music aesthetic, beautiful, 16:9"]

            song_images: list[str] = []
            for img_idx in range(images_per_song):
                prompt = prompts[img_idx % len(prompts)]
                # Add variation so images within the same genre aren't identical
                prompt += f", variation {img_idx + 1}, unique composition"

                filename = f"{song['id']}_img{img_idx + 1:02d}.png"
                out_path = images_dir / filename

                if out_path.exists():
                    song_images.append(str(out_path))
                    continue

                try:
                    backend.generate(prompt, out_path)
                    song_images.append(str(out_path))
                except Exception as exc:
                    logger.error(
                        "Failed to generate image %s for %s: %s",
                        img_idx + 1,
                        song["id"],
                        exc,
                    )

            song["images"] = song_images
            save_manifest(config, manifest)
            progress.advance(task)

    save_manifest(config, manifest)
    total_images = sum(len(s.get("images", [])) for s in songs)
    logger.info("Image generation complete: %d images across %d songs", total_images, len(songs))
