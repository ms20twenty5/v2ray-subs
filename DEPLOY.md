# V2Ray/Xray Permanent Subscription — Deployment Guide

**100% free ($0 forever).** Run once, paste one permanent URL into your VPN app, never change it again.

## File Layout

```
v2ray_gen/
├── harvester.py              # Aggregator + Xray tunnel verifier
├── requirements.txt          # Python deps (aiohttp)
├── subs/                     # Generated subscription files (all.txt, nl.txt, de.txt, fi.txt, in.txt, us.txt, gb.txt, sg.txt, jp.txt)
├── ready_to_paste.txt        # Plain-text links for manual copy
├── .github/
│   └── workflows/
│       └── auto_update.yml   # Runs every 1 hour on GitHub Actions
└── worker/
    ├── index.js              # Cloudflare Worker (permanent link proxy + /health + Telegram bot)
    └── wrangler.toml         # Worker config (auto-filled from git remote by harvester.py)
```

---

## Step 1 — Run Locally (generates your subscription files now)

```powershell
cd E:\urology\v2ray_gen
pip install -r requirements.txt
python harvester.py
```

What happens:
- Fetches from 15+ GitHub V2Ray/Xray collectors
- Filters for DPI-resistant protocols (VLESS Reality/TLS, Hysteria2, Trojan TLS)
- Downloads Xray-core and verifies real HTTPS reachability through each node
- Geolocates and keeps the fastest 10 per country (NL, DE, FI, IN, US, GB, SG, JP)
- Saves `subs/all.txt` — **your single permanent subscription link source**

**Output files:**
| File | Format | Use |
|------|--------|-----|
| `subs/all.txt` | base64 | Your permanent subscription URL (paste into app) |
| `subs/nl.txt`, `de.txt`, `fi.txt`, `in.txt`, `us.txt`, `gb.txt`, `sg.txt`, `jp.txt` | base64 | Per-country subscriptions |
| `subs/ready_to_paste.txt` | plain text | Copy individual links manually |

---

## Step 2 — Push to GitHub (auto-updates every hour)

```powershell
cd E:\urology\v2ray_gen
git init
git add .
git commit -m "init: permanent v2ray subscription generator"
git branch -M main
git remote add origin https://github.com/YOUR_USERNAME/YOUR_REPO.git
git push -u origin main
```

Then on GitHub.com:
1. Go to your repo → **Actions** tab → **"I understand my workflows, go ahead and enable them."**
2. `auto_update.yml` runs every 1 hour, continuously replacing dead nodes with fresh ones.

**Your permanent subscription URL** (after push):
```
https://raw.githubusercontent.com/YOUR_USERNAME/YOUR_REPO/main/subs/all.txt
```

---

## Step 3 — Deploy Cloudflare Worker (permanent URL + proxy + Telegram bot)

```powershell
cd E:\urology\v2ray_gen\worker

# Install wrangler
npm install -g wrangler

# Login to Cloudflare
wrangler login

# Set your GitHub raw base (replace with your actual username/repo)
wrangler var put GITHUB_RAW_BASE
# Paste: https://raw.githubusercontent.com/YOUR_USERNAME/YOUR_REPO/main/subs

# Optional: Telegram bot token
wrangler secret put BOT_TOKEN
# Paste token from @BotFather

# Deploy
wrangler deploy
```

Wrangler prints your worker URL, e.g.:
```
https://v2ray-sub-worker.your-subdomain.workers.dev
```

**Your permanent link to paste into any V2Ray app:**
```
https://v2ray-sub-worker.your-subdomain.workers.dev/sub/all
```

Country-specific links:
- `/sub/all` — all countries
- `/sub/nl` — Netherlands
- `/sub/de` — Germany
- `/sub/fi` — Finland
- `/sub/in` — India
- `/sub/us` — USA
- `/sub/gb` — UK
- `/sub/sg` — Singapore
- `/sub/jp` — Japan

---

## Verify It Works

```powershell
# Check health (shows live server count)
curl https://YOUR_WORKER.workers.dev/health

# Test subscription link directly
curl -I https://YOUR_WORKER.workers.dev/sub/all
```

**Headers you should see:**
```
Profile-Update-Interval: 1
Subscription-Userinfo: upload=0; download=0; total=0; expire=0
Profile-Title: Global Auto-VPN
```

---

## Use in Your VPN App

Paste this **one URL** into v2rayN, v2rayNG, Streisand, v2Box, or Nekoray:
```
https://YOUR_WORKER.workers.dev/sub/all
```

The link auto-updates every hour via GitHub Actions — you never need to change it.

---

## Troubleshooting

| Issue | Fix |
|-------|-----|
| `harvester.py` finds 0 nodes | Public sources temporarily down — run again in 30 minutes |
| Worker returns 502 on /sub | Verify `GITHUB_RAW_BASE` is set correctly via `wrangler var put` |
| Telegram bot not responding | Set webhook: `curl -X POST "https://api.telegram.org/bot<TOKEN>/setWebhook?url=https://WORKER.workers.dev/webhook"` |
| Nodes show but won't connect | Free public nodes expire; GitHub Actions replaces them within 1 hour |
