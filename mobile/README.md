# Jervis Mobile — T3 Code iOS Design & Jervis Connect

Clean iOS mobile terminal for **Jervis**, rebuilt from scratch using the exact **T3 Code iOS** design language (`#0a0a0a` OLED dark / `#fcfcfc` light, DM Sans typography, `24px` grouped iOS sections, floating liquid-glass bottom dock + circular compose button) and simple **Jervis Connect** pairing.

## Quick Start (Same Wi-Fi)

```powershell
.\mobile\start_jervis_connect.ps1
```

This prints a **scannable QR code**, a **simple 6-digit code** (e.g. `482 913`), and a short **1-Tap Link** (`http://<your-ip>:8790/m/482913`).

### 3 Easy Ways to Connect Your iPhone
1. **Scan QR with iPhone Camera (Fastest — Zero Typing)**: Point your iPhone Camera at the QR code in PowerShell or in Jervis Desktop (`MOBILE CONNECT`) → tap the banner → connected automatically.
2. **Type the 6-Digit Code**: Open `http://<your-ip>:8790/mobile/` in Safari (note `http://`, not `https://` on local Wi-Fi) → enter the 6-digit code → tap **Connect**.
3. **Request Access (No Code)**: Open `http://<your-ip>:8790/mobile/` → tap **Request Access (No Code)** → click **Approve** under `MOBILE CONNECT` on your computer.

> Tip: In Safari on iOS, tap **Share → Add to Home Screen** for full-screen standalone app mode.

## Remote Access Anywhere (Cloudflare Tunnel — Optional)

When you are ready to connect over 4G/5G away from home:

```powershell
winget install Cloudflare.cloudflared
.\mobile\start_jervis_connect.ps1 -Tunnel
```

## Development

```powershell
cd mobile
npm install
npm run build
```
