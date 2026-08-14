# 📄 Updated README.md — For End Users (Not Developers)

You're absolutely right — you already have the executables built. Most people just want to **download and run** the app, not build it from source.

Here's a **user-focused README**:

---

## File: `README.md`

```markdown
# TCM — Tumblr Content Manager

**A complete desktop app for managing Tumblr content — download, upload, automate, and track reblogs.**

---

## 📥 Download

| Platform | File | Download |
|----------|------|----------|
| **Linux** | `TCM-Linux-x64` | [Download Latest Release](https://github.com/yourusername/tcm-modular/releases) |
| **Windows** | `TCM-Windows-x64.exe` | [Download Latest Release](https://github.com/yourusername/tcm-modular/releases) |

> **No installation required.** Just download and run the executable.

---

## What Can You Do With TCM?

| Feature | Description |
|---------|-------------|
| 📥 **Archiver** | Download entire Tumblr blogs (images, videos, text) |
| 📤 **Publisher** | Post with AI-generated captions (Google Gemini) |
| 🤖 **Automator** | Automate scanning, queueing, and uploading |
| 🔗 **Reblog Web** | Visual reblog tree — see who reblogged your posts |
| ⚙️ **Settings** | Configure API keys and paths |
| 🐛 **Debug** | Real-time anomaly monitoring |

---

## Quick Start

### 1. Download the executable for your OS

### 2. Run it

**Linux:**
```bash
./TCM-Linux-x64
```

**Windows:**
```
Double-click TCM-Windows-x64.exe
```

### 3. Set up your API keys

1. Open the **Settings** tab
2. Enter your **Tumblr API keys** (OAuth 1.0a)
   - Get them from [Tumblr API Console](https://www.tumblr.com/oauth/apps)
3. (Optional) Enter your **Google Gemini API key** for AI captions
   - Get it from [Google AI Studio](https://aistudio.google.com)

### 4. Start using it!

---

## First Steps

### Download a Blog
1. Go to the **Archiver** tab
2. Click **+ Add** and enter a blog name
3. Select an output folder
4. Click **Start Download**

### Publish a Post
1. Go to the **Publisher** tab
2. Write a title and body
3. Drag and drop images/videos
4. Click **Post**

### Automate Uploads
1. Go to the **Automator** tab
2. Set up folder auto-tags
3. Enable scheduled runs
4. Click **Scan** and **Upload All**

### View Reblog Chains
1. Go to the **Gallery** tab
2. Select an image
3. Right-click → **View Reblog Web**

---

## System Requirements

| Platform | Minimum |
|----------|---------|
| **Linux** | Ubuntu 20.04+ / any modern distro |
| **Windows** | Windows 10+ |
| **Memory** | 4GB RAM (8GB recommended for large blogs) |
| **Storage** | Depends on how much content you download |

---

## 💡 Tips

- **AI Captions** — Gemini quota is 20 per day. Use them wisely.
- **Scheduling** — Automator can run scans and uploads automatically.
- **Parallel Downloads** — Increase parallel count for faster downloads (but don't hit Tumblr's rate limits).

---

## Troubleshooting

### "Tumblr API keys not configured"
→ Go to **Settings** → Enter your keys → Click **Test Connection**

### "No profiles — add one below"
→ Go to **Archiver** → Click **+ Add** → Enter a blog name and folder

### Gallery is empty
→ You need to download some posts first

### AI captions not working
→ Check your Gemini API key in **Settings** → Check quota (20/day)

---

## 🔗 Links

- **Tumblr API Console**: [https://www.tumblr.com/oauth/apps](https://www.tumblr.com/oauth/apps)
- **Google AI Studio**: [https://aistudio.google.com](https://aistudio.google.com)

---

## License

Private — for personal use only.

---

**Built with ❤️ for the Tumblr community.**
```

---

## What Changed

| Before | After |
|--------|-------|
| Installation instructions | Removed — users just download the executable |
| Python/pip setup | Removed |
| Build instructions | Removed |
| Developer-focused content | Reduced |
| User-focused content | Added (download, quick start, tips) |
| Troubleshooting | Streamlined |

---

**This README is for users, not developers.** 🚀