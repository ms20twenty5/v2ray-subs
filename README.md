# V2Ray/Xray Subscription Engine

A modular, production-quality V2Ray/Xray subscription generator that runs
locally on Windows and automatically through GitHub Actions.

## IMPORTANT SECURITY NOTICE

- **Public proxies are not private.** Public V2Ray/Xray configurations
  collected from the internet are operated by unknown parties. Do not
  send sensitive credentials, personal data, or confidential traffic
  through them.
- **No guarantees.** This tool does not promise unlimited bandwidth,
  guaranteed availability, or any specific level of anonymity or security.
- **Country and latency data** are only included when reliably measured
  or geolocated. Nothing is fabricated.

## Project Overview

This engine collects public V2Ray/Xray proxy configurations from
maintained GitHub sources, tests real proxy connectivity through
temporary Xray-core instances, and generates Base64 + plain-text
subscription files compatible with v2Box, v2rayNG, Nekoray, Streisand,
and other V2Ray clients.

The pipeline consists of three stages:
1. **Harvester** - collects proxy links from 15+ public sources
2. **Tester** - downloads Xray-core, launches temporary SOCKS5 proxies,
   and verifies real HTTPS reachability through each tunnel
3. **Builder** - generates Base64 and plain-text subscription files
   with node labels (country flag, protocol, latency)

Optional modules:
- **Private Xray server** - configure your own authorized VPS
- **Cloudflare WARP** - information and guidance (separate from proxy)

## File Structure

```
v2ray_gen/
├── main.py              # Interactive menu
├── config.py            # Paths and default settings
├── utils.py             # Logging, URI parsing, helpers
├── harvester.py         # Multi-source proxy collector
├── tester.py            # Real proxy connectivity tester
├── builder.py           # Subscription generator
├── private_server.py    # Private Xray server configuration
├── warp_gen.py          # Cloudflare WARP information
├── geoip.py             # IP geolocation
├── subscription.py      # Subscription management
├── requirements.txt     # Python dependencies
├── README.md            # This file
├── .gitignore           # Git ignore rules
├── run.bat              # Windows launcher
├── update.bat           # Windows one-shot updater
│
├── data/                # Dynamic data (generated at runtime)
│   ├── collected.txt
│   ├── working.txt
│   └── failed.txt
│
├── sub/                 # Subscription output (generated at runtime)
│   ├── sub.txt          # Base64-encoded subscription
│   ├── raw.txt          # Plain-text subscription
│   └── status.json      # Run statistics
│
├── config/              # Static configuration
│   └── sources.txt      # Subscription source URLs
│
├── logs/                # Runtime logs
│   └── harvester.log
│
├── xray_bin/            # Xray-core binaries (NOT committed to git)
│   └── xray.exe (Windows) / xray (Linux)
│
└── .github/
    └── workflows/
        └── update_sub.yml   # GitHub Actions (every 2 hours)
```

## Installation

### Windows (Local)

1. **Install Python 3.11+** from https://python.org
   - During installation, check "Add Python to PATH"

2. **Open PowerShell** and navigate to the project:
   ```powershell
   cd E:\urology\v2ray_gen
   ```

3. **Run the launcher:**
   ```powershell
   .\run.bat
   ```

   The launcher will:
   - Check for Python
   - Create a virtual environment if needed
   - Install requirements
   - Launch the interactive menu

### Linux (GitHub Actions)

No local installation needed. The `.github/workflows/update_sub.yml`
file runs the pipeline automatically every 2 hours on GitHub's free
runners.

## First Execution

1. Run `.\run.bat` (Windows) or `python main.py`
2. Select option **1** to collect public proxy configurations
3. Select option **2** to test collected configurations
   - This downloads Xray-core and tests each node
   - May take several minutes depending on node count
4. Select option **3** to generate subscriptions
5. Select option **8** to open the subscription folder
6. Copy the subscription URL from `sub/sub.txt` or `sub/raw.txt`

## How to Update Subscriptions

### Manual (Windows)
```powershell
.\update.bat
```
Or run `python main.py` and select option **4** (complete update).

### Automatic (GitHub Actions)
1. Push your code to a GitHub repository
2. Go to your repo → **Actions** tab
3. Click **"I understand my workflows, go ahead and enable them."**
4. The workflow runs every 2 hours automatically
5. You can also manually trigger it via **"Run workflow"**

## GitHub Setup

1. Create a new public repository on GitHub
2. Push your local code:
   ```powershell
   git init
   git add .
   git commit -m "init"
   git branch -M main
   git remote add origin https://github.com/YOUR_USERNAME/YOUR_REPO.git
   git push -u origin main
   ```
3. Enable GitHub Actions in the repo
3a. Go to **Settings** → **Actions** → **General**
3b. Under "Workflow permissions," select **Read and write permissions**
3c. Click **Save**

## Permanent Subscription URL

After pushing to GitHub and enabling Actions, your permanent subscription
URL is:

```
https://raw.githubusercontent.com/YOUR_USERNAME/YOUR_REPO/main/sub/raw.txt
```

For Base64-encoded version:
```
https://raw.githubusercontent.com/YOUR_USERNAME/YOUR_REPO/main/sub/sub.txt
```

Replace `YOUR_USERNAME` and `YOUR_REPO` with your actual values.

Paste this URL into your V2Ray client's subscription field.

## Importing into v2Box (iOS)

1. Open v2Box
2. Tap **+** → **Subscription**
3. Paste your permanent raw.txt URL
4. Save → pull down to refresh
5. Tap a node → toggle **Connect**
6. Allow the VPN profile when iOS prompts

## Importing into v2rayNG (Android)

1. Open v2rayNG
2. Tap `+` → **Import from URL**
3. Paste your permanent URL
4. Tap the new subscription → **Update**
5. Tap the connect switch

## Private Xray Server Configuration

For a private, self-controlled proxy:

1. Rent a VPS (AWS Lightsail, DigitalOcean, Hetzner, Vultr, etc.)
2. Install Xray-core on the VPS
3. Configure VLESS Reality, VLESS TLS, or Trojan TLS
4. Set environment variables on your client machine:
   - `V2RAY_PRIVATE_SERVER_ENABLED=true`
   - `V2RAY_PRIVATE_SERVER_PROTOCOL=vless-reality` (or vless-tls, trojan-tls)
   - `V2RAY_PRIVATE_SERVER_HOST=your-vps-ip`
   - `V2RAY_PRIVATE_SERVER_PORT=443`
   - `V2RAY_PRIVATE_SERVER_UUID=your-uuid`
   - `V2RAY_PRIVATE_SERVER_PASSWORD=your-password`
   - (For Reality:) `V2RAY_PRIVATE_SERVER_PRIVATE_KEY`, `PUBLIC_KEY`, `SHORT_ID`, `SNI`

**Never commit these secrets to GitHub.** Add them to `.env` and ensure
`.env` is in `.gitignore`.

## Cloudflare WARP

WARP is a separate service from Xray proxies:
- WARP routes traffic through Cloudflare's network
- Xray proxies route traffic through your configured upstream server
- Using WARP does NOT make public proxies private

Download the official WARP client from https://cloudflare-warp.com/

This project does not generate WARP credentials or configurations.

## Troubleshooting

| Issue | Solution |
|-------|----------|
| `python` not found | Install Python 3.11+ and add to PATH |
| No nodes collected | Check internet connection; GitHub raw URLs may be temporarily down |
| No working nodes | Free public nodes expire quickly; re-run harvester |
| Xray download fails | Check firewall; GitHub API may be rate-limited |
| v2Box won't connect | Try a different country node; enable TUN mode in v2Box settings |
| GitHub Actions fails | Check the Actions tab logs for error details |

## Security and Privacy Limitations

- **This tool does not provide anonymity.**
- **Public proxies are operated by unknown parties.**
- **Do not send sensitive data through public proxies.**
- **Xray-core binaries are platform-specific and not committed to git.**
- **The GitHub Actions runner is a shared environment; do not store secrets there.**

## License

This tool is provided for educational purposes. Users are responsible
for complying with their local laws and network policies.
