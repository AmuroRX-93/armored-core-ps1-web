# Armored Core (PS1) Web Player

A minimal, zero-dependency local web player for PlayStation 1 *Armored Core* (`SLPS-00900`) powered by **EmulatorJS** (`pcsx_rearmed`) and a lightweight Python streaming server.

> **Notice**: This repository contains **code and UI assets only**. No copyrighted game ROMs, PlayStation BIOS files, localization patches, or third-party binary patches are included. You must supply your own legally dumped files.

## Features
- **Single-ROM on-the-fly streaming**: Applies optional delta localization patches (`.ac1d.zlib`) and VanLaser PPF 3.0 dual-analog patches (`.ppf`) dynamically in memory while streaming an uncompressed `.zip` (`.cue` + `.bin`) — no duplicated 500 MB ROM files.
- **Orthogonal live UI switchers**: Independent `汉化 / 日版` and `双摇杆 / 双摇杆（反转） / 原版` frosted-glass pill switchers.
- **Zero-restart Y-axis inversion**: Switching between `双摇杆` and `双摇杆（反转）` toggles right-stick Y inversion live via `navigator.getGamepads()` without restarting the game.
- **Monochrome frosted-glass UI**: Pure black canvas backdrop, auto-hiding top/bottom bars during gameplay, automatic background-luminance text contrast across all EmulatorJS modals/menus, and self-hosted **Cinzel** (`OFL-1.1`) + Noto Serif SC typography.

## Setup (Bring Your Own Files)
Place your own files into `assets/`:

1. **Base PS1 ROM** (required):
   - `assets/roms/Armored Core (Japan) (Rev 1).bin`
2. **PS1 BIOS** (recommended):
   - `assets/bios/scph5501.bin`
3. **Dual-Analog PPF 3.0 Patch** (optional, e.g. VanLaser's True Analogs v1.53):
   - `assets/patches/AC1-Japan-SLPS-00900-True-Analogs-Patch-VanLaser.ppf`
   - `assets/patches/AC1-Japan-SLPS-00900-True-Analogs-Patch-INVERTED_LOOK-VanLaser.ppf`
4. **Chinese Localization Delta Patch** (optional):
   - `assets/patches/AC1-JP-to-CN-v1.1.9.ac1d.zlib`

## Run
- **macOS**: Double-click `start.command` or run `./start.sh`
- **Windows / Linux**:
  ```bash
  python3 server.py --host 127.0.0.1 --port 8080
  ```
- Open `http://127.0.0.1:8080/` in your browser.

## Licenses
- Bundled font: `Cinzel-Regular.ttf` under SIL Open Font License 1.1 (`assets/fonts/OFL.txt`).
- Emulator frontend: [EmulatorJS](https://emulatorjs.org/) loaded via CDN.
