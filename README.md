# Orbit Haven 3D — Your Laptop, As A House (v2)

Control your laptop from your phone through a **3D isometric house**.
Each room controls one part of your laptop, instantly.
Drag to rotate the house, pinch to zoom, double-tap to reset, tap a room to enter.
It starts in **Chrome Studio**, your most-used room.

| Room | What it does |
|---|---|
| 🌐 Chrome Studio | Google search, sites, tabs, back/forward, zoom, history, incognito, bookmarks |
| ▶️ YouTube Lounge | Search YouTube and it plays on the laptop, Shorts, Subscriptions, Music, theatre, miniplayer |
| 🎬 Cinema | Netflix / Prime / Disney+ Hotstar, movie search, full TV remote, Cinema Mode |
| 🗂️ Desk | Apps, launch any app by name, file browser, type/paste, clipboard bridge, uploads, create folders |
| 🖱️ Control Tower | Live laptop screen (tap the picture to click there), trackpad, drag-lock, window snap/min/max |
| ⚡ Power Hall | Live battery/memory/disk, brightness, volume, keep-awake, lock/sleep/restart/shutdown, settings, command box |

Plus, above the house:

- **✨ Magic bar** — type anything (or tap 🎤 and speak): a video, a Google search,
  a website, text to type on the laptop, or an app to launch. Smart mode figures it out.
- **One-tap scenes** — 🎬 Movie Night, 🌅 Morning, 🎯 Focus, 📽️ Presentation, 🌙 Lights Out.
- **Live status** — laptop name, response time in ms, and what window is open right now.
- **Day/night house** — lit windows and fireflies at night, toggle any time.

**🔒 Delete lock:** there is no delete action anywhere in the system.
Uploads never overwrite, and delete / format / wipe shell commands are
refused by the agent itself. Everything else is yours.

## How it works

```
Phone (web app on Vercel)  ──►  Haven Agent (small program on your laptop)  ──►  Windows
     3D isometric house            pairing token + instant actions
```

A web page cannot reach into your laptop by itself, so the tiny local
**Haven Agent** (the software) does the actual controlling.
The web app is just the beautiful remote.

## Setup — 3 minutes

### Step 1: the laptop software (once)
1. Unzip this folder on your laptop.
2. Open the `agent` folder and double-click **Install_Haven_Agent.bat**.
3. It installs, starts, and shows:
   - a phone address like `http://192.168.1.20:8765`
   - your **pairing token**
4. If Windows Firewall asks, click **Allow** (private network).
5. Keep that window open while you want control. Later, just run
   **Start_Haven_Agent.bat**. Whenever the agent is open, your phone can connect.

### Step 2: phone — same Wi-Fi (fastest)
Open the phone address the agent shows (for example
`http://192.168.1.20:8765`) in your phone browser. The agent serves the
house itself. Tap **Connect**, paste the pairing token, done.
Add it to your home screen for an app feel (it's a PWA).

### Step 3: phone — hosted on Vercel (from anywhere)
1. Deploy this folder to Vercel (drag the folder into
   [vercel.com/new](https://vercel.com/new), or `npx vercel` inside it).
   No build settings needed — `vercel.json` already routes to the app.
2. Browsers block an https page from calling a local http address, so for
   anywhere-access give the agent an https address:
   - Install cloudflared once: `winget install Cloudflare.cloudflared`
   - Run **Start_Haven_Anywhere.bat** — it prints an
     `https://….trycloudflare.com` address.
3. Open your Vercel page on the phone, tap **Connect**, paste that https
   address and your pairing token. Now the house works from any network.

> The tunnel address changes each time you restart it (free quick
> tunnels). Your pairing token stays the same, and nobody can control
> anything without it. Never share the token.

## Built for a low-end phone

- The house is a real 3D model (x/y/z rooms, walls and furniture) projected
  isometrically onto canvas — **no WebGL, no libraries, one small HTML file**,
  so it flies where a Three.js scene would stutter.
- Pixel ratio is capped, rendering is capped at 30 fps and pauses when the
  tab is hidden, and particles only appear on higher quality tiers.
- Quality picker in Connect: **Essential** (fastest) / **Auto** / **Cinematic**.
- Every tap is one small request with optimistic feedback and a haptic tick.
  Trackpad movement is batched every 40 ms; the live screen refreshes about
  1.3×/second at phone-friendly size and stops when you leave the room.
- Respects reduced-motion, big tap targets, works offline as an installed PWA
  shell (controls still need the laptop reachable, of course).

## Safety notes

- The agent only accepts requests with your pairing token, and locks out
  repeated wrong-token attempts for 5 minutes.
- Power actions and closing a window ask for confirmation in the app first.
- The command box can run normal commands on **your** laptop, but delete,
  format and wipe commands are blocked. That blocklist is a safety net,
  not a sandbox — treat the token like a house key.
- Stop control any time by closing the agent window.

## Files

```
web/     the 3D isometric house web app (deploy this folder to Vercel)
agent/   Haven Agent v2 for the laptop (Windows .bat installers + Python)
vercel.json
```

Made for Aatish. House rules: everything instant, nothing deletable. 🏠
