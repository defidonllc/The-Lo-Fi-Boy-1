# AI Music-to-YouTube Pipeline

Automated pipeline for **@The-Lo-Fi-Boy-1** that generates AI music, creates visuals, composites 2-hour video blocks, and uploads to YouTube.

## Quick Start

```bash
# Install dependencies
pip install -r requirements.txt

# Also need FFmpeg installed
brew install ffmpeg   # macOS

# Set API keys
export SUNO_API_KEY="your-suno-api-key"
export GCP_PROJECT_ID="your-gcp-project"  # for Vertex AI Imagen

# Run the full pipeline
python -m src run --config config.yaml

# Or run individual stages
python -m src generate-songs --genre lofi --count 5

# Without Suno / Vertex: FFmpeg placeholders, then rest of pipeline
python -m src seed-demo --genre lofi --count 2 --duration 45
python -m src generate-images --backend placeholder
python -m src compose-videos
python -m src assemble-blocks

# With Vertex Imagen (default backend in config.yaml)
python -m src generate-images
python -m src upload --dry-run
python -m src upload --dry-run --write-preview
python -m src upload --privacy unlisted

# Check pipeline status
python -m src status

# Pre-flight (deps, FFmpeg, API env vars, OAuth files)
python -m src check
```

## Pipeline Stages

| Stage | Command | Description |
|-------|---------|-------------|
| 1 | `generate-songs` | Generate AI music via Suno API |
| 2 | `generate-images` | Create artwork via Vertex AI Imagen (or local SD) |
| 3 | `compose-videos` | Composite per-song videos with Ken Burns effect |
| 4 | `assemble-blocks` | Stitch songs into ~2-hour blocks |
| 5 | `upload` | Upload to YouTube with metadata and AI disclosure |

## YouTube Setup

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create a project and enable the **YouTube Data API v3**
3. Create **OAuth 2.0 Client ID** credentials (Desktop application)
4. Download the JSON and save as `credentials/client_secrets.json`
5. First upload run will open a browser for one-time OAuth consent

## Configuration

Edit `config.yaml` to customize:
- Song genres, counts, and style prompts
- Image generation prompts per genre
- Video encoding settings (resolution, bitrate, FPS)
- Block duration targets
- YouTube metadata (tags, privacy, category)

## Output Format

- **Container:** MP4 with fast-start
- **Video:** H.264 High Profile, 1080p, 30fps, 8 Mbps
- **Audio:** AAC-LC, 48 kHz, 384 kbps stereo

## Cost Estimate

Per 50-song batch:
- Suno music generation: ~$5.50
- Vertex AI Imagen: ~$4.50
- YouTube API: Free
- **Total: ~$10**
