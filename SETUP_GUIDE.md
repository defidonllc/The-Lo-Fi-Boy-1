# Setup Guide — @The-Lo-Fi-Boy-1 Pipeline

Follow these 3 steps to get all credentials. Each takes about 5 minutes.

---

## Step 1: Suno API Key

Since Suno doesn't have an official public API yet, you need a third-party provider.
The cheapest option is **SunoAPI.com** (~$0.08-0.11 per song).

1. Go to **https://sunoapi.com** (or https://evolink.ai as an alternative)
2. Sign up / log in
3. Go to **Dashboard → API Keys**
4. Click **Create API Key**
5. Copy the key

Then run this in your terminal:

```bash
export SUNO_API_KEY="paste-your-key-here"
```

To make it permanent, add that line to your `~/.zshrc`:

```bash
echo 'export SUNO_API_KEY="paste-your-key-here"' >> ~/.zshrc
```

---

## Step 2: Google Cloud Project (for Vertex AI Imagen + YouTube API)

You only need ONE Google Cloud project for both image generation and YouTube uploads.

### 2a. Create the Project

1. Go to **https://console.cloud.google.com**
2. Click the project dropdown at the top → **New Project**
3. Name it something like `lofi-boy-pipeline`
4. Note the **Project ID** (shown below the name, e.g. `lofi-boy-pipeline-123456`)
5. Click **Create**

### 2b. Enable APIs

In the same project, enable these two APIs:

1. Go to **APIs & Services → Library**
2. Search for **"Vertex AI API"** → click → **Enable**
3. Search for **"YouTube Data API v3"** → click → **Enable**

### 2c. Set Up Billing

Vertex AI requires billing to be active:

1. Go to **Billing** in the left sidebar
2. Link a billing account (or create one)
3. Note: you get $300 free credits for new GCP accounts

### 2d. Save the Project ID

```bash
export GCP_PROJECT_ID="your-project-id-here"
```

Add to `~/.zshrc` to persist:

```bash
echo 'export GCP_PROJECT_ID="your-project-id-here"' >> ~/.zshrc
```

---

## Step 3: YouTube OAuth Credentials (client_secrets.json)

This lets the pipeline upload videos to your @The-Lo-Fi-Boy-1 channel.

### 3a. Create OAuth Consent Screen

1. In Google Cloud Console, go to **APIs & Services → OAuth consent screen**
2. Select **External** → click **Create**
3. Fill in:
   - App name: `Lo-Fi Boy Pipeline`
   - User support email: your email
   - Developer contact: your email
4. Click **Save and Continue**
5. On the **Scopes** page, click **Add or Remove Scopes**
   - Add: `https://www.googleapis.com/auth/youtube.upload`
   - Add: `https://www.googleapis.com/auth/youtube`
6. Click **Save and Continue**
7. On **Test users**, click **Add users** → add the Gmail address that owns @The-Lo-Fi-Boy-1
8. Click **Save and Continue** → **Back to Dashboard**

### 3b. Create OAuth Client ID

1. Go to **APIs & Services → Credentials**
2. Click **+ Create Credentials → OAuth client ID**
3. Application type: **Desktop app**
4. Name: `Lo-Fi Boy Pipeline`
5. Click **Create**
6. Click **Download JSON** (the download icon)
7. Rename the downloaded file to `client_secrets.json`
8. Move it to your project:

```bash
mv ~/Downloads/client_secrets.json "/Users/tartianionnubula/Documents/Cursor projects/Music Folder/Music/credentials/client_secrets.json"
```

### 3c. First-Time Authorization

The first time you run the upload command, a browser window will open asking you
to authorize the app to access your YouTube account. Sign in with the Google account
that owns @The-Lo-Fi-Boy-1 and click "Allow". This is a one-time step — the token
gets saved to `credentials/youtube_token.json` for future runs.

---

## Verify Setup

Once you have all credentials, run the verification script:

```bash
python3 setup_check.py
```

This will confirm everything is configured correctly before you start generating.
