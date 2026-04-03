# Continue Prompt — Paste This Into a New Chat

---

## Goal

Finish the **AI Music-to-YouTube pipeline** for **@The-Lo-Fi-Boy-1**: Suno music → images → FFmpeg videos → 2h blocks → YouTube (with AI disclosure). Project lives in this workspace.

## Workspace

`/Users/tartianionnubula/Documents/Cursor projects/Music Folder/Music`

## What’s already done

- **Pipeline code** in `src/`: `song_generator`, `image_generator`, `video_compositor`, `block_assembler`, `metadata_builder`, `youtube_uploader`, `orchestrator`, `cli`, `utils`.
- **CLI**: `python3 -m src run` plus `generate-songs`, `generate-images`, `compose-videos`, `assemble-blocks`, `upload`, `status`.
- **Config**: `config.yaml` (genres, FFmpeg/YouTube settings, paths).
- **Template**: `templates/description.txt.j2`.
- **Env**: `SUNO_API_KEY` and `GCP_PROJECT_ID=the-lo-fi-boy-1` (also appended to `~/.zshrc` for GCP).
- **Google Cloud** project `the-lo-fi-boy-1`: YouTube Data API v3 + Vertex AI enabled; OAuth consent “Lo-Fi Boy Pipeline”; **Desktop OAuth client** “Lo-Fi Boy Pipeline” created.
- **Credentials**: `credentials/client_secrets.json` exists (Desktop app JSON). First YouTube upload will open browser OAuth; token saves to `credentials/youtube_token.json`.
- **Test users**: `don.rmgllc@gmail.com` added under **Google Auth Platform → Audience** (use **Enter** after typing email so it becomes a chip before **Save**). Console may show an “ineligible” warning; verify the row appears in the table.
- **Pre-flight**: `python3 setup_check.py` was passing (20 checks); expect one warning until first YouTube OAuth completes.

## Critical blocker: Suno API provider mismatch

There are **two different** third-party APIs:

| Provider        | Base URL (typical)              | Your key |
|----------------|----------------------------------|----------|
| **sunoapi.org**| `https://api.sunoapi.org/api/v1` | Needs key **from** [sunoapi.org](https://sunoapi.org) |
| **sunoapi.com**| `https://api.sunoapi.com/api/v1` | Your `SUNO_API_KEY` (**sk_…**) works here |

**Verified with curl:** `POST https://api.sunoapi.com/api/v1/suno/create` with Bearer `SUNO_API_KEY` returns JSON like `{"message":"success","task_id":"..."}` (snake_case `task_id`, not sunoapi.org’s `data.taskId`).

**Current repo state:**

- `config.yaml` → `suno.base_url: "https://api.sunoapi.org/api/v1"` and `model: "V4_5"`.
- `src/song_generator.py` → implements **sunoapi.org** shape: `POST …/generate`, `GET …/generate/record-info?taskId=…`, camelCase fields (`customMode`, `callBackUrl`, etc.).

So the code and config target **sunoapi.org**, but the user’s key authenticates on **sunoapi.com** → **401 Unauthorized** on org, or wrong endpoints if pointed at `.com` without rewriting the client.

**Still unknown:** the correct **status / result** endpoint for **sunoapi.com** (many guessed paths returned **404 HTML**, not JSON). Next step is to use the provider’s **current** docs (they may live under **aimusicapi.ai** / dashboard) or implement **webhook `callBackUrl`** if polling isn’t documented.

**Pick one path forward:**

1. **Stay on sunoapi.com:** Implement `song_generator` for `POST /api/v1/suno/create` + documented poll/callback; keep `base_url` as `https://api.sunoapi.com/api/v1` and adjust paths/payload/response parsing (`task_id`, field names).
2. **Switch to sunoapi.org:** Get an API key from sunoapi.org, set `SUNO_API_KEY`, keep current `song_generator` + org `base_url`; confirm `callBackUrl` requirement (empty string may be invalid—check docs).

## Commands to remember

```bash
cd "/Users/tartianionnubula/Documents/Cursor projects/Music Folder/Music"
python3 setup_check.py
python3 -m src status
python3 -m src generate-songs --genre lofi --count 2   # after Suno client is fixed
```

## Key paths

- `config.yaml` — Suno `base_url`, model, genres, YouTube, output dirs
- `src/song_generator.py` — Suno integration (needs provider alignment)
- `credentials/client_secrets.json`, `credentials/youtube_token.json` (after OAuth)
- `SETUP_GUIDE.md`, `setup_check.py`
- Plan (if present): `.cursor/plans/ai_music_youtube_pipeline_505587f1.plan.md`

## YouTube output spec (reference)

MP4, H.264 High, 1080p 30fps ~8 Mbps, AAC-LC 48 kHz 384 kbps stereo, `-movflags +faststart`.

## Security note for the human

If an **OAuth client secret** was ever pasted into a chat or committed, **rotate** it in Google Cloud (Clients → add new secret, disable old) and refresh `credentials/client_secrets.json`. Do **not** paste secrets into the new chat—only describe filenames and env var names.

---

**Ask the new assistant:** Align `song_generator.py` + `config.yaml` with the **same** Suno provider as `SUNO_API_KEY`, find the real **task status / download** flow for that provider, then run `generate-songs --genre lofi --count 2` end-to-end.
