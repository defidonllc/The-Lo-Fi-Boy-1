"""CLI entry point for the AI Music-to-YouTube pipeline."""

from __future__ import annotations

import os
import runpy
from pathlib import Path

import click
from rich.console import Console

console = Console()


@click.group()
@click.option("--config", "-c", default="config.yaml", help="Path to config file")
@click.pass_context
def cli(ctx: click.Context, config: str) -> None:
    """AI Music-to-YouTube Pipeline for @The-Lo-Fi-Boy-1"""
    ctx.ensure_object(dict)
    ctx.obj["config_path"] = config


@cli.command("check")
@click.pass_context
def check_cmd(ctx: click.Context) -> None:
    """Run pre-flight checks (environment, deps, credentials)."""
    cfg_path = Path(ctx.obj["config_path"]).expanduser().resolve()
    project_root = cfg_path.parent
    script = project_root / "setup_check.py"
    if not script.is_file():
        console.print(f"[red]setup_check.py not found at {script}[/red]")
        raise SystemExit(1)
    old_cwd = Path.cwd()
    try:
        os.chdir(project_root)
        runpy.run_path(str(script), run_name="__main__")
    finally:
        os.chdir(old_cwd)


@cli.command()
@click.option("--start", type=click.Choice([
    "generate_songs", "generate_images", "compose_videos",
    "assemble_blocks", "upload",
]), default=None, help="Stage to start from")
@click.option("--end", type=click.Choice([
    "generate_songs", "generate_images", "compose_videos",
    "assemble_blocks", "upload",
]), default=None, help="Stage to stop at")
@click.pass_context
def run(ctx: click.Context, start: str | None, end: str | None) -> None:
    """Run the full pipeline (or a range of stages)."""
    from .orchestrator import run_pipeline

    run_pipeline(ctx.obj["config_path"], start_stage=start, end_stage=end)


@cli.command("generate-songs")
@click.option("--genre", default=None, help="Only generate songs for this genre")
@click.option("--count", type=int, default=None, help="Override song count")
@click.pass_context
def generate_songs(ctx: click.Context, genre: str | None, count: int | None) -> None:
    """Generate AI songs via Suno API."""
    from .utils import load_config, ensure_dirs
    from .song_generator import generate_all_songs

    config = load_config(ctx.obj["config_path"])
    ensure_dirs(config)

    if genre:
        config["songs"]["genres"] = [
            g for g in config["songs"]["genres"] if g["name"] == genre
        ]
        if not config["songs"]["genres"]:
            console.print(f"[red]Genre '{genre}' not found in config[/red]")
            return

    if count is not None:
        for g in config["songs"]["genres"]:
            g["count"] = count

    generate_all_songs(config)


@cli.command("generate-images")
@click.option(
    "--backend",
    type=click.Choice(["vertex_ai", "local_sd", "placeholder"]),
    default=None,
    help="Override image_generation.backend from config (e.g. placeholder = no API keys)",
)
@click.pass_context
def generate_images(ctx: click.Context, backend: str | None) -> None:
    """Generate AI images for all songs."""
    import copy

    from .utils import load_config, ensure_dirs
    from .image_generator import generate_images_for_songs

    config = copy.deepcopy(load_config(ctx.obj["config_path"]))
    ensure_dirs(config)
    if backend:
        config["image_generation"]["backend"] = backend
    generate_images_for_songs(config)


@cli.command("compose-videos")
@click.pass_context
def compose_videos(ctx: click.Context) -> None:
    """Compose video for each song (Ken Burns + audio)."""
    from .utils import load_config, ensure_dirs
    from .video_compositor import compose_all_videos

    config = load_config(ctx.obj["config_path"])
    ensure_dirs(config)
    compose_all_videos(config)


@cli.command("assemble-blocks")
@click.pass_context
def assemble_blocks_cmd(ctx: click.Context) -> None:
    """Assemble song videos into 2-hour blocks."""
    from .utils import load_config, ensure_dirs
    from .block_assembler import assemble_blocks

    config = load_config(ctx.obj["config_path"])
    ensure_dirs(config)
    assemble_blocks(config)


@cli.command("upload")
@click.option("--privacy", type=click.Choice(["public", "unlisted", "private"]),
              default=None, help="Override privacy status")
@click.option(
    "--dry-run",
    is_flag=True,
    help="Build title/description/thumbnail only; no OAuth or upload",
)
@click.option(
    "--write-preview",
    is_flag=True,
    help="Write output/youtube_preview/<block_id>/{title,description,tags}.txt",
)
@click.pass_context
def upload(ctx: click.Context, privacy: str | None, dry_run: bool, write_preview: bool) -> None:
    """Upload assembled blocks to YouTube (@The-Lo-Fi-Boy-1)."""
    from .utils import load_config
    from .youtube_uploader import upload_all_blocks

    config = load_config(ctx.obj["config_path"])
    if privacy:
        config["youtube"]["privacy_status"] = privacy
    upload_all_blocks(config, dry_run=dry_run, write_preview=write_preview)


@cli.command("seed-demo")
@click.option("--genre", default="lofi", help="Genre name from config.yaml")
@click.option("--count", type=int, default=2, help="How many placeholder songs to add")
@click.option(
    "--duration",
    type=float,
    default=45.0,
    show_default=True,
    help="Length in seconds for each silent MP3",
)
@click.pass_context
def seed_demo(
    ctx: click.Context,
    genre: str,
    count: int,
    duration: float,
) -> None:
    """Add silent placeholder MP3s + manifest rows (test pipeline without Suno)."""
    from .utils import load_config, ensure_dirs
    from .demo_seed import seed_demo_songs

    config = load_config(ctx.obj["config_path"])
    ensure_dirs(config)
    seed_demo_songs(
        config,
        genre=genre,
        count=count,
        duration_seconds=duration,
    )


@cli.command("status")
@click.pass_context
def status(ctx: click.Context) -> None:
    """Show pipeline status from manifest."""
    from .utils import load_config, load_manifest

    config = load_config(ctx.obj["config_path"])
    manifest = load_manifest(config)

    songs = manifest.get("songs", [])
    blocks = manifest.get("blocks", [])
    uploads = manifest.get("uploads", [])

    console.print("\n[bold]Pipeline Status[/bold]")
    console.print(f"  Songs generated:   [cyan]{len(songs)}[/cyan]")
    console.print(
        f"  Songs with images: [cyan]{sum(1 for s in songs if s.get('images'))}[/cyan]"
    )
    console.print(
        f"  Songs with video:  [cyan]{sum(1 for s in songs if s.get('video_file'))}[/cyan]"
    )
    console.print(f"  Blocks assembled:  [cyan]{len(blocks)}[/cyan]")
    console.print(f"  Videos uploaded:   [cyan]{len(uploads)}[/cyan]")

    if blocks:
        console.print("\n[bold]Blocks:[/bold]")
        for b in blocks:
            uploaded = "✓" if b["id"] in {u["block_id"] for u in uploads} else "✗"
            console.print(
                f"  [{uploaded}] {b['id']} — {b['genre']} — "
                f"{b['song_count']} songs — {b['total_duration_formatted']}"
            )

    if uploads:
        console.print("\n[bold]Uploads:[/bold]")
        for u in uploads:
            console.print(f"  {u['title']}")
            console.print(f"    → {u['url']}")

    console.print()


def main() -> None:
    cli()


if __name__ == "__main__":
    main()
