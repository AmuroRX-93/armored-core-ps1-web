#!/usr/bin/env python3
"""
Local web server for Armored Core (SLPS-00900) EmulatorJS Demo.
Stores only ONE base PS1 ROM (Japan Rev 1) and applies both the CN v1.1.9 delta patch
and VanLaser v1.53 PPF3 dual-analog patches on-the-fly while streaming uncompressed
ZIP (.cue + .bin) images. Zero third-party Python dependencies.
"""

from __future__ import annotations

import argparse
import bisect
import http.server
import json
import struct
import sys
import zlib
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

ROOT_DIR = Path(__file__).resolve().parent
ASSETS_DIR = ROOT_DIR / "assets"
BASE_ROM_PATH = ASSETS_DIR / "roms" / "Armored Core (Japan) (Rev 1).bin"
BIOS_PATH = ASSETS_DIR / "bios" / "scph5501.bin"
PATCHES_DIR = ASSETS_DIR / "patches"

CN_DELTA_PATH = PATCHES_DIR / "AC1-JP-to-CN-v1.1.9.ac1d.zlib"
PPF_PATCH_FILES: Dict[str, Path] = {
    "normal": PATCHES_DIR / "AC1-Japan-SLPS-00900-True-Analogs-Patch-VanLaser.ppf",
    "inverted": PATCHES_DIR / "AC1-Japan-SLPS-00900-True-Analogs-Patch-INVERTED_LOOK-VanLaser.ppf",
}

CHUNK_SIZE = 1024 * 1024  # 1 MiB streaming buffer

CUE_NAME = b"ac1.cue"
BIN_NAME = b"ac1.bin"
CUE_BYTES = (
    b'FILE "ac1.bin" BINARY\r\n'
    b"  TRACK 01 MODE2/2352\r\n"
    b"    INDEX 01 00:00:00\r\n"
)
CUE_CRC = zlib.crc32(CUE_BYTES) & 0xFFFFFFFF


class OverlayPatch:
    """Base class for sorted (offset, bytes) overlay patches."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.description = ""
        self.chunks: List[Tuple[int, bytes]] = []
        self.offsets: List[int] = []
        self.max_len = 0
        self.total_bytes = 0

    def _finalize(self, chunks: List[Tuple[int, bytes]]) -> None:
        chunks.sort(key=lambda item: item[0])
        self.chunks = chunks
        self.offsets = [item[0] for item in chunks]
        self.max_len = max((len(d) for _, d in chunks), default=0)
        self.total_bytes = sum(len(d) for _, d in chunks)

    def apply_to_window(self, buf: bytearray, window_start: int) -> None:
        if not self.chunks:
            return
        window_end = window_start + len(buf)
        idx = bisect.bisect_left(self.offsets, max(0, window_start - self.max_len))
        n = len(self.chunks)
        while idx < n:
            offset, data = self.chunks[idx]
            if offset >= window_end:
                break
            chunk_end = offset + len(data)
            if chunk_end > window_start:
                ov_start = max(window_start, offset)
                ov_end = min(window_end, chunk_end)
                buf[ov_start - window_start : ov_end - window_start] = data[
                    ov_start - offset : ov_end - offset
                ]
            idx += 1


class PPF3Patch(OverlayPatch):
    """Parsed PPF 3.0 patch."""

    def __init__(self, name: str, path: Path, rom_path: Path) -> None:
        super().__init__(name)
        self.path = path
        self.block_check_ok = False
        self._load(rom_path)

    def _load(self, rom_path: Path) -> None:
        rom_size = rom_path.stat().st_size
        raw = self.path.read_bytes()
        if raw[:5] != b"PPF30" or raw[5] != 2:
            raise ValueError(f"Unsupported PPF format in {self.path}")
        self.description = raw[6:56].decode("ascii", "replace").strip()
        imagetype, blockcheck, undo = raw[56], raw[57], raw[58]
        pos = 60
        if blockcheck:
            expected = raw[pos : pos + 1024]
            pos += 1024
            check_offset = 0x9320 if imagetype == 0 else 0x80A0
            with rom_path.open("rb") as f:
                f.seek(check_offset)
                actual = f.read(1024)
            self.block_check_ok = actual == expected
            if not self.block_check_ok:
                raise ValueError(f"PPF block check failed for {self.path}")

        end = len(raw)
        if raw.endswith(b"@END_FILE_ID.DIZ"):
            idx = raw.rfind(b"@BEGIN_FILE_ID.DIZ")
            if idx != -1:
                end = idx

        chunks: List[Tuple[int, bytes]] = []
        while pos < end:
            offset = struct.unpack_from("<Q", raw, pos)[0]
            pos += 8
            length = raw[pos]
            pos += 1
            data = raw[pos : pos + length]
            pos += length
            if undo:
                pos += length
            if offset + length > rom_size:
                raise ValueError(f"Patch offset out of range: {offset}+{length} > {rom_size}")
            chunks.append((offset, data))

        if pos != end:
            raise ValueError(f"Unexpected trailing bytes in {self.path}: {pos} != {end}")
        self._finalize(chunks)


class DeltaPatch(OverlayPatch):
    """Compact zlib-compressed AC1D delta patch (JP Rev 1 -> CN v1.1.9)."""

    def __init__(self, name: str, path: Path, rom_size: int) -> None:
        super().__init__(name)
        self.path = path
        self.description = "Armored Core (Japan) CN v1.1.9 Delta"
        self._load(rom_size)

    def _load(self, rom_size: int) -> None:
        raw = zlib.decompress(self.path.read_bytes())
        if raw[:4] != b"AC1D":
            raise ValueError(f"Invalid delta magic in {self.path}")
        count = struct.unpack_from("<I", raw, 4)[0]
        pos = 8
        chunks: List[Tuple[int, bytes]] = []
        for _ in range(count):
            offset, length = struct.unpack_from("<QI", raw, pos)
            pos += 12
            data = raw[pos : pos + length]
            pos += length
            if offset + length > rom_size:
                raise ValueError(f"Delta offset out of range: {offset}+{length} > {rom_size}")
            chunks.append((offset, data))
        if pos != len(raw):
            raise ValueError(f"Trailing bytes in delta {self.path}: {pos} != {len(raw)}")
        self._finalize(chunks)


ROM_SIZE = BASE_ROM_PATH.stat().st_size if BASE_ROM_PATH.is_file() else 0
CN_DELTA: Optional[DeltaPatch] = (
    DeltaPatch("cn", CN_DELTA_PATH, ROM_SIZE)
    if (ROM_SIZE > 0 and CN_DELTA_PATH.is_file())
    else None
)
PPF_PATCHES: Dict[str, PPF3Patch] = (
    {
        mode: PPF3Patch(mode, path, BASE_ROM_PATH)
        for mode, path in PPF_PATCH_FILES.items()
        if path.is_file()
    }
    if ROM_SIZE > 0
    else {}
)


def get_patch_stack(lang: str, mode: str) -> List[OverlayPatch]:
    stack: List[OverlayPatch] = []
    if lang == "cn" and CN_DELTA is not None:
        stack.append(CN_DELTA)
    if mode in PPF_PATCHES:
        stack.append(PPF_PATCHES[mode])
    return stack


def compute_patched_crc32(patches: Sequence[OverlayPatch]) -> int:
    crc = 0
    offset = 0
    with BASE_ROM_PATH.open("rb") as f:
        while True:
            data = f.read(CHUNK_SIZE)
            if not data:
                break
            if patches:
                buf = bytearray(data)
                for p in patches:
                    p.apply_to_window(buf, offset)
                crc = zlib.crc32(buf, crc)
            else:
                crc = zlib.crc32(data, crc)
            offset += len(data)
    return crc & 0xFFFFFFFF


def build_stored_zip_parts(bin_crc: int) -> Tuple[bytes, bytes, int]:
    lfh_cue = struct.pack(
        "<IHHHHHIIIHH",
        0x04034B50,
        20, 0, 0, 0, 0,
        CUE_CRC,
        len(CUE_BYTES),
        len(CUE_BYTES),
        len(CUE_NAME),
        0,
    ) + CUE_NAME + CUE_BYTES

    bin_local_offset = len(lfh_cue)
    lfh_bin = struct.pack(
        "<IHHHHHIIIHH",
        0x04034B50,
        20, 0, 0, 0, 0,
        bin_crc,
        ROM_SIZE,
        ROM_SIZE,
        len(BIN_NAME),
        0,
    ) + BIN_NAME

    prefix = lfh_cue + lfh_bin
    cd_offset = len(prefix) + ROM_SIZE

    cd_cue = struct.pack(
        "<IHHHHHHIIIHHHHHII",
        0x02014B50,
        20, 20, 0, 0, 0, 0,
        CUE_CRC,
        len(CUE_BYTES),
        len(CUE_BYTES),
        len(CUE_NAME),
        0, 0, 0, 0, 0,
        0,
    ) + CUE_NAME

    cd_bin = struct.pack(
        "<IHHHHHHIIIHHHHHII",
        0x02014B50,
        20, 20, 0, 0, 0, 0,
        bin_crc,
        ROM_SIZE,
        ROM_SIZE,
        len(BIN_NAME),
        0, 0, 0, 0, 0,
        bin_local_offset,
    ) + BIN_NAME

    cd = cd_cue + cd_bin
    eocd = struct.pack(
        "<IHHHHIIH",
        0x06054B50,
        0, 0,
        2, 2,
        len(cd),
        cd_offset,
        0,
    )
    suffix = cd + eocd
    total_size = len(prefix) + ROM_SIZE + len(suffix)
    return prefix, suffix, total_size


ZIP_CRC_CACHE: Dict[Tuple[str, str], Tuple[bytes, bytes, int]] = {}


def get_zip_parts(lang: str, mode: str) -> Tuple[bytes, bytes, int]:
    key = (lang, mode)
    if key not in ZIP_CRC_CACHE:
        crc = compute_patched_crc32(get_patch_stack(lang, mode))
        ZIP_CRC_CACHE[key] = build_stored_zip_parts(crc)
    return ZIP_CRC_CACHE[key]


class AC1RequestHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT_DIR), **kwargs)

    def end_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        super().end_headers()

    def do_HEAD(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path.startswith("/rom/"):
            self._handle_rom(parsed.path, head_only=True)
            return
        super().do_HEAD()

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/status":
            self._handle_status()
            return
        if parsed.path.startswith("/rom/"):
            self._handle_rom(parsed.path, head_only=False)
            return
        super().do_GET()

    def _handle_status(self) -> None:
        payload = {
            "game": "Armored Core (SLPS-00900)",
            "base_rom": BASE_ROM_PATH.name,
            "rom_size": ROM_SIZE,
            "bios_present": BIOS_PATH.is_file(),
            "cn_delta_chunks": len(CN_DELTA.chunks) if CN_DELTA is not None else 0,
            "patches": {
                mode: {
                    "description": p.description,
                    "chunks": len(p.chunks),
                    "patched_bytes": p.total_bytes,
                    "block_check_ok": p.block_check_ok,
                }
                for mode, p in PPF_PATCHES.items()
            },
        }
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _handle_rom(self, path: str, head_only: bool) -> None:
        zip_map: Dict[str, Tuple[str, str]] = {
            "/rom/cn-normal.zip": ("cn", "normal"),
            "/rom/cn-inverted.zip": ("cn", "inverted"),
            "/rom/cn-original.zip": ("cn", "original"),
            "/rom/jp-normal.zip": ("jp", "normal"),
            "/rom/jp-inverted.zip": ("jp", "inverted"),
            "/rom/jp-original.zip": ("jp", "original"),
            "/rom/ac1-normal.zip": ("jp", "normal"),
            "/rom/ac1-inverted.zip": ("jp", "inverted"),
            "/rom/ac1-original.zip": ("jp", "original"),
        }
        target = zip_map.get(path)
        if target is None:
            self.send_error(404, "Unknown ROM variant")
            return
        if ROM_SIZE == 0:
            self.send_error(404, f"Base ROM missing: place it at {BASE_ROM_PATH}")
            return

        lang, mode = target
        patches = get_patch_stack(lang, mode)
        prefix, suffix, total_size = get_zip_parts(lang, mode)

        self.send_response(200)
        self.send_header("Content-Type", "application/zip")
        self.send_header("Content-Length", str(total_size))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if head_only:
            return

        try:
            self.wfile.write(prefix)
            offset = 0
            with BASE_ROM_PATH.open("rb") as f:
                while True:
                    data = f.read(CHUNK_SIZE)
                    if not data:
                        break
                    if patches:
                        buf = bytearray(data)
                        for p in patches:
                            p.apply_to_window(buf, offset)
                        self.wfile.write(buf)
                    else:
                        self.wfile.write(data)
                    offset += len(data)
            self.wfile.write(suffix)
        except (BrokenPipeError, ConnectionResetError):
            pass


class ThreadingHTTPServer(http.server.ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def main() -> None:
    parser = argparse.ArgumentParser(description="Armored Core 1 Web Demo Server")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8080, help="Bind port (default: 8080)")
    args = parser.parse_args()

    if ROM_SIZE == 0:
        print(f"[AC1 Web Demo] WARNING: Base ROM not found at {BASE_ROM_PATH}")
    else:
        print(f"[AC1 Web Demo] Base ROM: {BASE_ROM_PATH.name} ({ROM_SIZE:,} bytes)")
    if CN_DELTA is not None:
        print(f"[AC1 Web Demo] CN Delta: {CN_DELTA_PATH.name} ({len(CN_DELTA.chunks):,} chunks)")
    else:
        print(f"[AC1 Web Demo] CN Delta: not installed (optional)")
    print(f"[AC1 Web Demo] BIOS: {BIOS_PATH.name} (exists={BIOS_PATH.is_file()})")
    for mode, p in PPF_PATCHES.items():
        print(
            f"[AC1 Web Demo] PPF '{mode}': {len(p.chunks)} chunks, "
            f"{p.total_bytes} bytes, block_check={p.block_check_ok}"
        )
    print(f"[AC1 Web Demo] Serving at http://{args.host}:{args.port}/")
    sys.stdout.flush()

    server = ThreadingHTTPServer((args.host, args.port), AC1RequestHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[AC1 Web Demo] Stopped.")


if __name__ == "__main__":
    main()
