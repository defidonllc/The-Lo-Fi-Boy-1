#!/usr/bin/env python3
"""Pre-flight check: verify all credentials and dependencies are in place."""

import os
import shutil
import sys
from pathlib import Path

CHECKS_PASSED = 0
CHECKS_FAILED = 0
CHECKS_WARNED = 0


def ok(msg: str) -> None:
    global CHECKS_PASSED
    CHECKS_PASSED += 1
    print(f"  ✅  {msg}")


def fail(msg: str) -> None:
    global CHECKS_FAILED
    CHECKS_FAILED += 1
    print(f"  ❌  {msg}")


def warn(msg: str) -> None:
    global CHECKS_WARNED
    CHECKS_WARNED += 1
    print(f"  ⚠️   {msg}")


def check_python():
    v = sys.version_info
    if v >= (3, 10):
        ok(f"Python {v.major}.{v.minor}.{v.micro}")
    else:
        fail(f"Python {v.major}.{v.minor} — need 3.10+")


def check_ffmpeg():
    if shutil.which("ffmpeg"):
        ok("FFmpeg is installed")
    else:
        fail("FFmpeg not found — run: brew install ffmpeg")

    if shutil.which("ffprobe"):
        ok("ffprobe is installed")
    else:
        fail("ffprobe not found — usually comes with FFmpeg")


def check_python_deps():
    required = [
        "click", "yaml", "requests", "aiohttp", "ffmpeg",
        "PIL", "jinja2", "rich", "mutagen",
    ]
    for mod in required:
        try:
            __import__(mod)
            ok(f"Python package: {mod}")
        except ImportError:
            fail(f"Python package missing: {mod} — run: pip install -r requirements.txt")

    google_mods = [
        ("googleapiclient", "google-api-python-client"),
        ("google_auth_oauthlib", "google-auth-oauthlib"),
        ("httplib2", "httplib2"),
    ]
    for mod, pkg in google_mods:
        try:
            __import__(mod)
            ok(f"Python package: {mod}")
        except ImportError:
            fail(f"Python package missing: {mod} — run: pip install {pkg}")


def check_suno_key():
    key = os.environ.get("SUNO_API_KEY", "")
    if key and key != "${SUNO_API_KEY}":
        ok(f"SUNO_API_KEY is set ({key[:8]}...)")
    else:
        fail(
            "SUNO_API_KEY not set — run: export SUNO_API_KEY='your-key'\n"
            "         Get one at https://sunoapi.com or https://evolink.ai"
        )


def check_gcp_project():
    project = os.environ.get("GCP_PROJECT_ID", "")
    if project and project != "${GCP_PROJECT_ID}":
        ok(f"GCP_PROJECT_ID is set: {project}")
    else:
        warn(
            "GCP_PROJECT_ID not set — needed for Vertex AI Imagen\n"
            "         Set it with: export GCP_PROJECT_ID='your-project-id'\n"
            "         Or switch to local_sd backend in config.yaml"
        )


def check_youtube_credentials():
    creds_path = Path("credentials/client_secrets.json")
    if creds_path.exists():
        ok(f"YouTube OAuth credentials found: {creds_path}")
    else:
        fail(
            "credentials/client_secrets.json not found\n"
            "         Download from Google Cloud Console → APIs → Credentials → OAuth Client ID\n"
            "         See SETUP_GUIDE.md for step-by-step instructions"
        )

    token_path = Path("credentials/youtube_token.json")
    if token_path.exists():
        ok("YouTube auth token found (already authorized)")
    else:
        warn("No YouTube auth token yet — will prompt for browser login on first upload")


def check_config():
    config_path = Path("config.yaml")
    if config_path.exists():
        ok("config.yaml found")
    else:
        fail("config.yaml not found")


def check_output_dirs():
    for d in ["output/audio", "output/images", "output/videos"]:
        Path(d).mkdir(parents=True, exist_ok=True)
    ok("Output directories ready")


def main():
    print("\n🔍 Pre-flight Check for @The-Lo-Fi-Boy-1 Pipeline\n")
    print("=" * 55)

    print("\n📦 System Dependencies:")
    check_python()
    check_ffmpeg()

    print("\n🐍 Python Packages:")
    check_python_deps()

    print("\n🔑 API Keys & Credentials:")
    check_suno_key()
    check_gcp_project()
    check_youtube_credentials()

    print("\n📁 Project Files:")
    check_config()
    check_output_dirs()

    print("\n" + "=" * 55)
    print(f"\n  Results: {CHECKS_PASSED} passed, {CHECKS_FAILED} failed, {CHECKS_WARNED} warnings\n")

    if CHECKS_FAILED == 0:
        print("  🚀 All good! Run the pipeline with:")
        print("     python3 -m src run\n")
    else:
        print("  ⛔ Fix the issues above before running the pipeline.")
        print("  📖 See SETUP_GUIDE.md for detailed instructions.\n")

    return 0 if CHECKS_FAILED == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
