"""
On-Demand Utility & Asset Generator for FRIDAY AI.
Provides instant, 100% offline-capable generation of:
- Scannable ISO/IEC 18004 QR Code PNG images (Byte mode, Versions 1-6, EC Level L)
- Futuristic / solid / gradient PNG images
- Cryptographically secure random passwords, PINs, UUIDs, numbers, coin flips, dice rolls, and hex colors
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import io
import math
from pathlib import Path
import random
import re
import secrets
import string
import struct
from typing import Any, List, Optional, Tuple
import urllib.parse
import uuid

from PIL import Image, ImageDraw
import requests

from config.constants import DATA_DIR

GENERATED_DIR = DATA_DIR / "generated"
GENERATED_DIR.mkdir(parents=True, exist_ok=True)


# ── Pure-Python ISO/IEC 18004 QR Code Encoder (Byte Mode, EC Level L, V1-V6) ─

# (version): (total_codewords, ec_codewords_per_block, num_blocks, data_capacity_bytes)
_QR_V_SPECS = {
    1: (26, 7, 1, 17),
    2: (44, 10, 1, 32),
    3: (70, 15, 1, 53),
    4: (100, 20, 1, 78),
    5: (134, 26, 1, 106),
    6: (172, 18, 2, 134),
}

_ALIGNMENT_CENTERS = {
    1: [],
    2: [6, 18],
    3: [6, 22],
    4: [6, 26],
    5: [6, 30],
    6: [6, 34],
}

# Precompute GF(256) log/exp tables with primitive poly 0x11D
_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_x = 1
for _i in range(255):
    _GF_EXP[_i] = _x
    _GF_LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _GF_EXP[_i] = _GF_EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator_poly(degree: int) -> List[int]:
    poly = [1]
    for i in range(degree):
        # Multiply poly by (x - alpha^i) -> in GF(2^m), + and - are XOR
        factor = [1, _GF_EXP[i]]
        res = [0] * (len(poly) + 1)
        for p_i, p_v in enumerate(poly):
            for f_i, f_v in enumerate(factor):
                res[p_i + f_i] ^= _gf_mul(p_v, f_v)
        poly = res
    return poly


def _rs_encode(data: List[int], ec_count: int) -> List[int]:
    gen = _rs_generator_poly(ec_count)
    msg = list(data) + [0] * ec_count
    for i in range(len(data)):
        coef = msg[i]
        if coef != 0:
            for j in range(1, len(gen)):
                msg[i + j] ^= _gf_mul(gen[j], coef)
    return msg[len(data):]


def _format_info_bits(mask_id: int) -> int:
    """Computes 15-bit format info for EC level L (01) and mask_id (0..7)."""
    data = (0b01 << 3) | (mask_id & 0b111)
    rem = data << 10
    gen = 0b10100110111  # 0x537
    for bit in range(14, 9, -1):
        if rem & (1 << bit):
            rem ^= gen << (bit - 10)
    raw = (data << 10) | rem
    return raw ^ 0b101010000010010  # 0x5412


def _encode_qr_matrix(payload: str) -> List[List[bool]]:
    """Encodes UTF-8 payload into a standard QR code boolean matrix (True = dark)."""
    raw_bytes = payload.encode("utf-8")
    n_bytes = len(raw_bytes)

    version = None
    for v in range(1, 7):
        if n_bytes <= _QR_V_SPECS[v][3]:
            version = v
            break
    if version is None:
        # Truncate safely to V6 capacity if exceedingly long
        raw_bytes = raw_bytes[:134]
        n_bytes = len(raw_bytes)
        version = 6

    total_cw, ec_per_block, num_blocks, _ = _QR_V_SPECS[version]
    total_data_cw = total_cw - ec_per_block * num_blocks

    # 1. Build bit stream: Mode (0100 = Byte, 4 bits) + Count (8 bits for V1-V9) + Data + Terminator + Pad
    bits: List[int] = []

    def _push_bits(val: int, length: int):
        for shift in range(length - 1, -1, -1):
            bits.append((val >> shift) & 1)

    _push_bits(0b0100, 4)
    _push_bits(n_bytes, 8)
    for b in raw_bytes:
        _push_bits(b, 8)

    max_bits = total_data_cw * 8
    terminator = min(4, max_bits - len(bits))
    bits.extend([0] * terminator)
    while len(bits) % 8 != 0:
        bits.append(0)

    data_cws = []
    for i in range(0, len(bits), 8):
        byte_val = 0
        for b in bits[i : i + 8]:
            byte_val = (byte_val << 1) | b
        data_cws.append(byte_val)

    pad_bytes = (0xEC, 0x11)
    pad_idx = 0
    while len(data_cws) < total_data_cw:
        data_cws.append(pad_bytes[pad_idx % 2])
        pad_idx += 1

    # 2. Split into blocks and compute Reed-Solomon EC codewords
    block_size = total_data_cw // num_blocks
    data_blocks: List[List[int]] = []
    ec_blocks: List[List[int]] = []
    offset = 0
    for _ in range(num_blocks):
        blk = data_cws[offset : offset + block_size]
        offset += block_size
        data_blocks.append(blk)
        ec_blocks.append(_rs_encode(blk, ec_per_block))

    final_cws: List[int] = []
    for i in range(block_size):
        for blk in data_blocks:
            final_cws.append(blk[i])
    for i in range(ec_per_block):
        for ec in ec_blocks:
            final_cws.append(ec[i])

    # Remainder bits: V1=0, V2-V6=7
    stream_bits: List[int] = []
    for cw in final_cws:
        for shift in range(7, -1, -1):
            stream_bits.append((cw >> shift) & 1)
    if version >= 2:
        stream_bits.extend([0] * 7)

    # 3. Initialize module grid & reserved function map
    size = 17 + 4 * version
    grid: List[List[Optional[bool]]] = [[None] * size for _ in range(size)]
    is_func = [[False] * size for _ in range(size)]

    def _set_func(r: int, c: int, val: bool):
        if 0 <= r < size and 0 <= c < size:
            grid[r][c] = val
            is_func[r][c] = True

    def _draw_finder(top: int, left: int):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = top + dr, left + dc
                if not (0 <= r < size and 0 <= c < size):
                    continue
                if dr in (-1, 7) or dc in (-1, 7):
                    _set_func(r, c, False)
                elif dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4):
                    _set_func(r, c, True)
                else:
                    _set_func(r, c, False)

    _draw_finder(0, 0)
    _draw_finder(0, size - 7)
    _draw_finder(size - 7, 0)

    # Alignment patterns
    centers = _ALIGNMENT_CENTERS[version]
    for cr in centers:
        for cc in centers:
            if is_func[cr][cc]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    dark = max(abs(dr), abs(dc)) != 1
                    _set_func(cr + dr, cc + dc, dark)

    # Timing patterns
    for i in range(8, size - 8):
        dark = (i % 2 == 0)
        if not is_func[6][i]:
            _set_func(6, i, dark)
        if not is_func[i][6]:
            _set_func(i, 6, dark)

    # Dark module & reserve format info strips
    _set_func(4 * version + 9, 8, True)
    for i in range(9):
        if i != 6:
            if not is_func[8][i]:
                _set_func(8, i, False)
            if not is_func[i][8]:
                _set_func(i, 8, False)
    for i in range(size - 8, size):
        if not is_func[8][i]:
            _set_func(8, i, False)
    for i in range(size - 7, size):
        if not is_func[i][8]:
            _set_func(i, 8, False)

    # 4. Place data bits in zig-zag columns
    bit_idx = 0
    up = True
    col = size - 1
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if up else range(size)
        for r in rows:
            for c in (col, col - 1):
                if not is_func[r][c]:
                    val = bool(stream_bits[bit_idx]) if bit_idx < len(stream_bits) else False
                    grid[r][c] = val
                    bit_idx += 1
        up = not up
        col -= 2

    # 5. Evaluate all 8 masks and pick the lowest penalty
    def _mask_cond(m: int, r: int, c: int) -> bool:
        if m == 0:
            return (r + c) % 2 == 0
        if m == 1:
            return r % 2 == 0
        if m == 2:
            return c % 3 == 0
        if m == 3:
            return (r + c) % 3 == 0
        if m == 4:
            return ((r // 2) + (c // 3)) % 2 == 0
        if m == 5:
            return ((r * c) % 2 + (r * c) % 3) == 0
        if m == 6:
            return (((r * c) % 2) + ((r * c) % 3)) % 2 == 0
        return (((r + c) % 2) + ((r * c) % 3)) % 2 == 0

    def _apply_format(mat: List[List[bool]], mask_id: int):
        fmt = _format_info_bits(mask_id)
        for i in range(6):
            bit = bool((fmt >> i) & 1)
            mat[8][i] = bit
            mat[size - 1 - i][8] = bit
        mat[8][7] = bool((fmt >> 6) & 1)
        mat[size - 7][8] = bool((fmt >> 6) & 1)
        mat[8][8] = bool((fmt >> 7) & 1)
        mat[8][size - 8] = bool((fmt >> 7) & 1)
        mat[7][8] = bool((fmt >> 8) & 1)
        mat[8][size - 7] = bool((fmt >> 8) & 1)
        for i in range(9, 15):
            bit = bool((fmt >> i) & 1)
            mat[14 - i][8] = bit
            mat[8][size - 15 + i] = bit

    def _penalty(mat: List[List[bool]]) -> int:
        pen = 0
        # Rule 1: adjacent modules in row/column
        for r in range(size):
            run_row = 1
            run_col = 1
            for c in range(1, size):
                if mat[r][c] == mat[r][c - 1]:
                    run_row += 1
                    if run_row == 5:
                        pen += 3
                    elif run_row > 5:
                        pen += 1
                else:
                    run_row = 1
                if mat[c][r] == mat[c - 1][r]:
                    run_col += 1
                    if run_col == 5:
                        pen += 3
                    elif run_col > 5:
                        pen += 1
                else:
                    run_col = 1
        # Rule 2: 2x2 blocks
        for r in range(size - 1):
            for c in range(size - 1):
                v = mat[r][c]
                if v == mat[r][c + 1] == mat[r + 1][c] == mat[r + 1][c + 1]:
                    pen += 3
        # Rule 4: dark ratio
        dark_count = sum(1 for row in mat for cell in row if cell)
        pct = (dark_count * 100) // (size * size)
        pen += min(abs(pct - 50) // 5, 10) * 10
        return pen

    best_mat: Optional[List[List[bool]]] = None
    best_pen = 10**9
    for mask_id in range(8):
        cand: List[List[bool]] = [
            [
                (bool(grid[r][c]) ^ _mask_cond(mask_id, r, c)) if not is_func[r][c] else bool(grid[r][c])
                for c in range(size)
            ]
            for r in range(size)
        ]
        _apply_format(cand, mask_id)
        p = _penalty(cand)
        if p < best_pen:
            best_pen = p
            best_mat = cand

    assert best_mat is not None
    return best_mat


class UtilityGeneratorService:
    """Generates practical offline/instant digital outputs: QR images, art images, passwords, UUIDs, random values."""

    @staticmethod
    def generate_qr_image(
        data: Optional[str] = None,
        output_path: Optional[Path] = None,
        module_px: int = 12,
        quiet_modules: int = 4,
    ) -> Tuple[Path, str]:
        """
        Generates a scannable QR code PNG image and returns (file_path, encoded_payload).
        If data is None or empty, generates a random unique token/URL payload.
        """
        payload = (data or "").strip()
        if not payload:
            token = secrets.token_hex(6)
            payload = f"https://friday-ai.local/qr/{token}"

        matrix = _encode_qr_matrix(payload)
        n = len(matrix)
        img_size = (n + 2 * quiet_modules) * module_px

        img = Image.new("RGB", (img_size, img_size), "white")
        draw = ImageDraw.Draw(img)
        for r in range(n):
            for c in range(n):
                if matrix[r][c]:
                    x0 = (c + quiet_modules) * module_px
                    y0 = (r + quiet_modules) * module_px
                    draw.rectangle([x0, y0, x0 + module_px - 1, y0 + module_px - 1], fill="black")

        if output_path is None:
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            output_path = GENERATED_DIR / f"friday_qr_{ts}_{secrets.token_hex(2)}.png"
        output_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(output_path, format="PNG")
        return output_path, payload

    @staticmethod
    def _clean_media_prompt(prompt: str) -> str:
        q = (prompt or "").strip()
        q = re.sub(
            r"^(?:hey\s+friday|friday|please|can\s+you|could\s+you)\s+",
            "",
            q,
            flags=re.IGNORECASE,
        ).strip()
        q = re.sub(
            r"^(?:generate|create|make|give\s+me|provide\s+me|show\s+me|find\s+me|render|produce|draw|animate)\s+(?:a\s+|an\s+|some\s+)?",
            "",
            q,
            flags=re.IGNORECASE,
        ).strip()
        q = re.sub(
            r"^(?:\d+\s*(?:sec|second|s)s?\s+)?(?:images?|pictures?|wallpapers?|photos?|pics?|art(?:work)?|drawings?|sketch(?:es)?|videos?|clips?|animations?|gifs?)\s*(?:of|about|showing|with|for)?\s*",
            "",
            q,
            flags=re.IGNORECASE,
        ).strip(" .!?")
        return q

    @staticmethod
    def _render_procedural_frame(
        prompt: str,
        width: int,
        height: int,
        phase: float = 0.0,
        stars: Optional[List[Tuple[int, int, int]]] = None,
    ) -> Image.Image:
        """Renders a prompt-aware procedural frame (used for both offline images and animated videos)."""
        p_lower = (prompt or "").lower()
        palettes = [
            ((10, 12, 22), (255, 121, 0), (255, 190, 75)),     # FRIDAY Stark Orange
            ((8, 18, 38), (0, 185, 255), (140, 240, 255)),     # Cyber Cyan
            ((22, 10, 38), (168, 85, 247), (244, 114, 182)),   # Neon Nebula
            ((8, 28, 24), (16, 185, 129), (110, 231, 183)),    # Emerald Matrix
            ((36, 14, 28), (249, 115, 22), (253, 224, 71)),    # Golden Sunset
        ]

        is_tree = any(w in p_lower for w in ("tree", "oak", "pine", "forest", "wood", "plant", "leaf", "leaves"))
        is_sunset = any(w in p_lower for w in ("sunset", "sunrise", "mountain", "sun", "orange", "gold"))
        is_ocean = any(w in p_lower for w in ("ocean", "sea", "wave", "water", "blue", "sky"))
        is_space = any(w in p_lower for w in ("space", "galaxy", "star", "cosmos", "nebula", "planet", "purple"))
        is_nature = any(w in p_lower for w in ("green", "nature", "emerald", "matrix"))

        if is_tree:
            c_bg, c1, c2 = (70, 145, 225), (175, 220, 250), (34, 139, 34)
        elif is_sunset:
            c_bg, c1, c2 = palettes[4]
        elif is_ocean:
            c_bg, c1, c2 = palettes[1]
        elif is_space:
            c_bg, c1, c2 = palettes[2]
        elif is_nature:
            c_bg, c1, c2 = palettes[3]
        elif any(w in p_lower for w in ("stark", "friday", "arc", "reactor", "cyber", "neon")):
            c_bg, c1, c2 = palettes[0]
        else:
            # Deterministic palette choice for consistent multi-frame video, random if static
            idx = abs(hash(p_lower)) % len(palettes) if p_lower else 0
            c_bg, c1, c2 = palettes[idx]

        img = Image.new("RGB", (width, height), c_bg)
        draw = ImageDraw.Draw(img)

        # Vertical smooth gradient
        for y in range(height):
            t = y / max(1, height - 1)
            r = int(c_bg[0] * (1 - t * 0.55) + c1[0] * (t * 0.55))
            g = int(c_bg[1] * (1 - t * 0.55) + c1[1] * (t * 0.55))
            b = int(c_bg[2] * (1 - t * 0.55) + c1[2] * (t * 0.55))
            draw.line([(0, y), (width, y)], fill=(min(255, r), min(255, g), min(255, b)))

        cx, cy = width // 2, height // 2

        if is_tree:
            # Scenic tree with sunlit sky, rolling grass, trunk, branches, and swaying canopy
            sun_x, sun_y = int(width * 0.8), int(height * 0.2)
            draw.ellipse([sun_x - 36, sun_y - 36, sun_x + 36, sun_y + 36], fill=(255, 240, 160))
            ground_y = int(height * 0.78)
            draw.rectangle([0, ground_y, width, height], fill=(46, 125, 50))
            sway = int(6 * math.sin(phase * 2 * math.pi))
            trunk_w = max(18, width // 24)
            # Trunk
            draw.polygon(
                [
                    (cx - trunk_w, ground_y + 10),
                    (cx + trunk_w, ground_y + 10),
                    (cx + trunk_w // 2 + sway // 3, int(height * 0.44)),
                    (cx - trunk_w // 2 + sway // 3, int(height * 0.44)),
                ],
                fill=(101, 67, 33),
            )
            # Main branches
            draw.line([(cx, int(height * 0.52)), (cx - width // 10 + sway, int(height * 0.36))], fill=(101, 67, 33), width=max(6, trunk_w // 3))
            draw.line([(cx, int(height * 0.50)), (cx + width // 10 + sway, int(height * 0.35))], fill=(101, 67, 33), width=max(6, trunk_w // 3))
            # Layered leafy canopy clusters
            canopy = [
                (cx - 70 + sway, int(height * 0.38), 85, (27, 94, 32)),
                (cx + 70 + sway, int(height * 0.38), 85, (27, 94, 32)),
                (cx + sway, int(height * 0.27), 100, (46, 125, 50)),
                (cx - 45 + sway, int(height * 0.31), 72, (67, 160, 71)),
                (cx + 45 + sway, int(height * 0.32), 72, (76, 175, 80)),
                (cx + sway, int(height * 0.36), 76, (56, 142, 60)),
            ]
            for lx, ly, rad, col in canopy:
                draw.ellipse([lx - rad, ly - rad, lx + rad, ly + rad], fill=col)
        elif is_sunset:
            # Glowing sun + layered mountains
            sun_y = int(height * (0.48 + 0.03 * math.sin(phase * 2 * math.pi)))
            sun_r = min(width, height) // 5
            draw.ellipse([cx - sun_r, sun_y - sun_r, cx + sun_r, sun_y + sun_r], fill=c2)
            pts_back = [(0, height)]
            for x in range(0, width + 40, 40):
                my = int(height * 0.62 - 45 * abs(math.sin(x * 0.008 + 0.5)))
                pts_back.append((x, my))
            pts_back.append((width, height))
            draw.polygon(pts_back, fill=(45, 22, 42))
            pts_front = [(0, height)]
            for x in range(0, width + 30, 30):
                my = int(height * 0.74 - 35 * abs(math.cos(x * 0.011)))
                pts_front.append((x, my))
            pts_front.append((width, height))
            draw.polygon(pts_front, fill=(20, 10, 24))
        elif is_ocean:
            # Animated wave crests
            for layer in range(4):
                y_base = int(height * (0.48 + layer * 0.11))
                pts = [(0, height)]
                for x in range(0, width + 20, 20):
                    wy = y_base + int(14 * math.sin(x * 0.02 + phase * 2 * math.pi * (layer + 1) * 0.5 + layer))
                    pts.append((x, wy))
                pts.append((width, height))
                shade = (
                    max(0, c_bg[0] + layer * 8),
                    min(255, c_bg[1] + layer * 32),
                    min(255, c1[2] - layer * 25),
                )
                draw.polygon(pts, fill=shade)
        else:
            # Starfield + rotating HUD / orbital rings
            if stars:
                for sx, sy, sr in stars:
                    px = int((sx + phase * width * 0.25) % width)
                    draw.ellipse([px - sr, sy - sr, px + sr, sy + sr], fill=c2)
            base_rad = min(width, height) // 7
            for idx in range(1, 5):
                rad = base_rad + idx * 32 + int(6 * math.sin(phase * 2 * math.pi + idx))
                col = c2 if idx % 2 == 0 else c1
                start_deg = int((phase * 360 * (1 if idx % 2 == 0 else -1)) % 360)
                draw.arc([cx - rad, cy - rad, cx + rad, cy + rad], start=start_deg, end=start_deg + 130, fill=col, width=3)
                draw.arc([cx - rad, cy - rad, cx + rad, cy + rad], start=start_deg + 180, end=start_deg + 310, fill=col, width=3)
            # Core diamond
            d = 18 + int(4 * math.sin(phase * 2 * math.pi))
            draw.polygon([(cx, cy - d), (cx + d, cy), (cx, cy + d), (cx - d, cy)], fill=c2)

        return img

    @staticmethod
    def _write_mjpeg_avi(frames: List[Image.Image], output_path: Path, fps: int = 16) -> Path:
        """Writes a standard RIFF/AVI 1.0 MJPEG video file playable natively on Windows."""
        if not frames:
            raise ValueError("Cannot write AVI with 0 frames.")

        width, height = frames[0].size
        jpeg_frames: List[bytes] = []
        max_frame_size = 0
        for fr in frames:
            buf = io.BytesIO()
            fr.convert("RGB").save(buf, format="JPEG", quality=85)
            jb = buf.getvalue()
            jpeg_frames.append(jb)
            if len(jb) > max_frame_size:
                max_frame_size = len(jb)

        num_frames = len(jpeg_frames)
        usec_per_frame = int(1_000_000 / max(1, fps))

        # Build 'avih' (56 bytes)
        avih_data = struct.pack(
            "<14I",
            usec_per_frame,         # dwMicroSecPerFrame
            max_frame_size * fps,   # dwMaxBytesPerSec
            0,                      # dwPaddingGranularity
            0x10,                   # dwFlags (AVIF_HASINDEX)
            num_frames,             # dwTotalFrames
            0,                      # dwInitialFrames
            1,                      # dwStreams
            max_frame_size,         # dwSuggestedBufferSize
            width,                  # dwWidth
            height,                 # dwHeight
            0, 0, 0, 0,             # dwReserved[4]
        )
        avih_chunk = b"avih" + struct.pack("<I", len(avih_data)) + avih_data

        # Build 'strh' (56 bytes)
        strh_data = struct.pack(
            "<4s4sIHHIIIIIIIIhhhh",
            b"vids",        # fccType
            b"MJPG",        # fccHandler
            0,              # dwFlags
            0,              # wPriority
            0,              # wLanguage
            0,              # dwInitialFrames
            1,              # dwScale
            fps,            # dwRate
            0,              # dwStart
            num_frames,     # dwLength
            max_frame_size, # dwSuggestedBufferSize
            10000,          # dwQuality
            0,              # dwSampleSize
            0, 0, width, height,  # rcFrame
        )
        strh_chunk = b"strh" + struct.pack("<I", len(strh_data)) + strh_data

        # Build 'strf' (BITMAPINFOHEADER, 40 bytes)
        strf_data = struct.pack(
            "<IiiHH4sIiiII",
            40,                     # biSize
            width,                  # biWidth
            height,                 # biHeight
            1,                      # biPlanes
            24,                     # biBitCount
            b"MJPG",                # biCompression
            width * height * 3,     # biSizeImage
            0, 0, 0, 0,             # pels/colors
        )
        strf_chunk = b"strf" + struct.pack("<I", len(strf_data)) + strf_data

        strl_body = b"strl" + strh_chunk + strf_chunk
        strl_list = b"LIST" + struct.pack("<I", len(strl_body)) + strl_body

        hdrl_body = b"hdrl" + avih_chunk + strl_list
        hdrl_list = b"LIST" + struct.pack("<I", len(hdrl_body)) + hdrl_body

        # Build 'movi' body and 'idx1'
        movi_chunks = bytearray()
        idx1_entries = bytearray()
        offset = 4  # Relative to start of 'movi' fourcc
        for jb in jpeg_frames:
            chunk_hdr = b"00dc" + struct.pack("<I", len(jb))
            movi_chunks.extend(chunk_hdr)
            movi_chunks.extend(jb)
            if len(jb) % 2 == 1:
                movi_chunks.append(0)
            idx1_entries.extend(struct.pack("<4sIII", b"00dc", 0x10, offset, len(jb)))
            offset += 8 + len(jb) + (len(jb) % 2)

        movi_list = b"LIST" + struct.pack("<I", 4 + len(movi_chunks)) + b"movi" + bytes(movi_chunks)
        idx1_chunk = b"idx1" + struct.pack("<I", len(idx1_entries)) + bytes(idx1_entries)

        riff_body = b"AVI " + hdrl_list + movi_list + idx1_chunk
        riff_file = b"RIFF" + struct.pack("<I", len(riff_body)) + riff_body

        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(riff_file)
        return output_path

    @staticmethod
    def _download_valid_image(url: str, headers: dict, timeout: float = 6.0) -> Optional[Image.Image]:
        try:
            resp = requests.get(url, headers=headers, timeout=timeout)
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if resp.status_code == 200 and "image" in ctype and len(resp.content) > 256:
                img = Image.open(io.BytesIO(resp.content))
                img.load()
                return img.convert("RGB")
        except Exception:
            pass
        return None

    @classmethod
    def _fetch_media_images(
        cls,
        prompt: str,
        width: int,
        height: int,
        max_images: int = 1,
    ) -> Tuple[List[Image.Image], str]:
        """
        Fetches AI-generated or real high-resolution photographs in parallel:
        - Pollinations AI (fast 8s window)
        - Wikipedia PageImages (iconic subject photo, <1s)
        - Wikimedia Commons bitmap photos (skipping diagrams/charts unless asked)
        """
        clean = cls._clean_media_prompt(prompt)
        if not clean or clean.lower() in ("random", "something", "anything", "art"):
            return [], ""

        browser_headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
            )
        }
        wiki_headers = {"User-Agent": "FridayAIAssistant/1.3 (https://github.com/atuldangii/Friday)"}
        q_lower = clean.lower()
        wants_diagram = any(w in q_lower for w in ("diagram", "chart", "graph", "map", "logo", "flag", "icon"))
        q_words = [w for w in re.findall(r"[a-z0-9]+", q_lower) if len(w) >= 2]

        def _try_pollinations() -> Optional[Image.Image]:
            url = f"https://image.pollinations.ai/prompt/{urllib.parse.quote(clean)}"
            return cls._download_valid_image(
                f"{url}?width={width}&height={height}&nologo=true",
                headers=browser_headers,
                timeout=8.0,
            )

        def _try_wikipedia_pageimages() -> List[Image.Image]:
            out: List[Image.Image] = []
            try:
                r = requests.get(
                    "https://en.wikipedia.org/w/api.php",
                    params={
                        "action": "query",
                        "generator": "search",
                        "gsrsearch": clean,
                        "gsrlimit": "4",
                        "prop": "pageimages",
                        "pithumbsize": str(max(800, width)),
                        "format": "json",
                    },
                    headers=wiki_headers,
                    timeout=4.5,
                )
                if r.status_code != 200:
                    return out
                pages = (r.json().get("query") or {}).get("pages") or {}
                for page in sorted(pages.values(), key=lambda p: p.get("index", 999)):
                    title_lower = (page.get("title") or "").lower()
                    if q_words and not any(w in title_lower for w in q_words):
                        continue
                    thumb = (page.get("thumbnail") or {}).get("source")
                    if not thumb:
                        continue
                    img = cls._download_valid_image(thumb, headers=wiki_headers, timeout=5.0)
                    if img is not None:
                        out.append(img)
                        if len(out) >= max_images:
                            break
            except Exception:
                pass
            return out

        def _try_wikimedia_commons() -> List[Image.Image]:
            out: List[Image.Image] = []
            try:
                r = requests.get(
                    "https://commons.wikimedia.org/w/api.php",
                    params={
                        "action": "query",
                        "generator": "search",
                        "gsrnamespace": "6",
                        "gsrsearch": f"{clean} filetype:bitmap",
                        "gsrlimit": "6",
                        "prop": "imageinfo",
                        "iiprop": "url|mime",
                        "iiurlwidth": str(max(800, width)),
                        "format": "json",
                    },
                    headers=wiki_headers,
                    timeout=4.5,
                )
                if r.status_code != 200:
                    return out
                pages = (r.json().get("query") or {}).get("pages") or {}
                for page in sorted(pages.values(), key=lambda p: p.get("index", 999)):
                    title_lower = (page.get("title") or "").lower()
                    if not wants_diagram and any(
                        bad in title_lower for bad in ("diagram", "chart", "graph", "binary", "theorem", "icon", "logo", "map")
                    ):
                        continue
                    infos = page.get("imageinfo") or []
                    if not infos:
                        continue
                    mime = (infos[0].get("mime") or "").lower()
                    if mime and mime not in ("image/jpeg", "image/png", "image/webp"):
                        continue
                    img_url = infos[0].get("thumburl") or infos[0].get("url")
                    if not img_url:
                        continue
                    img = cls._download_valid_image(img_url, headers=wiki_headers, timeout=5.0)
                    if img is not None:
                        out.append(img)
                        if len(out) >= max_images:
                            break
            except Exception:
                pass
            return out

        ai_img: Optional[Image.Image] = None
        wiki_imgs: List[Image.Image] = []
        commons_imgs: List[Image.Image] = []

        with ThreadPoolExecutor(max_workers=3) as pool:
            f_poll = pool.submit(_try_pollinations)
            f_wiki = pool.submit(_try_wikipedia_pageimages)
            f_comm = pool.submit(_try_wikimedia_commons)
            try:
                ai_img = f_poll.result(timeout=9.0)
            except Exception:
                ai_img = None
            try:
                wiki_imgs = f_wiki.result(timeout=6.0)
            except Exception:
                wiki_imgs = []
            try:
                commons_imgs = f_comm.result(timeout=6.0)
            except Exception:
                commons_imgs = []

        collected: List[Image.Image] = []
        label = ""
        if ai_img is not None:
            collected.append(ai_img)
            label = "AI Synthesis"
        for im in wiki_imgs + commons_imgs:
            if len(collected) >= max_images:
                break
            collected.append(im)
            if not label:
                label = "Visual Search"

        return collected, label

    @staticmethod
    def _fetch_free_ai_image(prompt: str, width: int, height: int) -> Optional[Image.Image]:
        """Backwards-compatible single-image helper."""
        imgs, _ = UtilityGeneratorService._fetch_media_images(prompt, width, height, max_images=1)
        return imgs[0] if imgs else None

    @classmethod
    def generate_art_image(
        cls,
        prompt: str = "",
        output_path: Optional[Path] = None,
        width: int = 800,
        height: int = 500,
        cloud_ai: Any = None,
        allow_network: bool = True,
    ) -> Tuple[Path, str]:
        """
        Generates a PNG image using a 3-tier pipeline:
        1. Gemini Imagen / Gemini Image Gen (if GEMINI_API_KEY is configured)
        2. Parallel AI image generation + Wikipedia/Wikimedia high-res photo retrieval
        3. Instant offline prompt-aware procedural scene renderer (always succeeds)
        Returns (output_path, engine_label).
        """
        if output_path is None:
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            output_path = GENERATED_DIR / f"friday_image_{ts}_{secrets.token_hex(2)}.png"
        output_path.parent.mkdir(parents=True, exist_ok=True)

        clean_prompt = cls._clean_media_prompt(prompt) or "futuristic glowing arc reactor abstract art"

        # Tier 1: Cloud Imagen / Gemini Image
        if cloud_ai is not None and getattr(cloud_ai, "is_configured", lambda: False)():
            ok, _ = cloud_ai.generate_ai_image(clean_prompt, output_path)
            if ok and output_path.exists():
                return output_path, "Gemini Imagen"

        # Tier 2: Parallel AI / Wikipedia / Wikimedia real image
        if allow_network:
            imgs, label = cls._fetch_media_images(clean_prompt, width=width, height=height, max_images=1)
            if imgs:
                imgs[0].save(output_path, format="PNG")
                return output_path, label or "AI Synthesis"

        # Tier 3: Rich offline procedural scene
        stars = [
            (secrets.randbelow(width), secrets.randbelow(height), 1 + secrets.randbelow(2))
            for _ in range(45)
        ]
        img = cls._render_procedural_frame(prompt, width=width, height=height, phase=0.15, stars=stars)
        img.save(output_path, format="PNG")
        return output_path, "Procedural Studio"

    @classmethod
    def generate_video(
        cls,
        prompt: str = "",
        output_path: Optional[Path] = None,
        duration_seconds: int = 3,
        fps: int = 16,
        output_format: str = "avi",
        width: int = 640,
        height: int = 360,
        cloud_ai: Any = None,
        allow_network: bool = True,
    ) -> Tuple[Path, str]:
        """
        Generates a playable video (.mp4 via Veo when configured, or .avi/.gif locally).
        Supports multi-scene Ken Burns pan/zoom + crossfades or smooth procedural animation.
        """
        fmt = (output_format or "avi").lower().strip(".")
        if fmt not in ("avi", "gif", "mp4"):
            fmt = "avi"

        clean_prompt = cls._clean_media_prompt(prompt) or "glowing futuristic arc reactor energy waves"
        duration_seconds = max(2, min(10, int(duration_seconds)))

        if output_path is None:
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            ext = "mp4" if (cloud_ai and getattr(cloud_ai, "is_configured", lambda: False)() and fmt == "mp4") else fmt
            output_path = GENERATED_DIR / f"friday_video_{ts}_{secrets.token_hex(2)}.{ext}"
        output_path.parent.mkdir(parents=True, exist_ok=True)

        # Tier 1: Gemini Veo when configured
        if cloud_ai is not None and getattr(cloud_ai, "is_configured", lambda: False)() and fmt != "gif":
            mp4_target = output_path.with_suffix(".mp4")
            ok, _ = cloud_ai.generate_ai_video(clean_prompt, mp4_target)
            if ok and mp4_target.exists():
                return mp4_target, "Gemini Veo"

        # Tier 2 / 3: Render smooth animated frames
        total_frames = max(12, duration_seconds * fps)
        frames: List[Image.Image] = []

        scenes, label = cls._fetch_media_images(clean_prompt, width=896, height=512, max_images=3) if allow_network else ([], "")
        if scenes:
            # Multi-scene Ken Burns zoom/pan with smooth crossfades between scenes
            num_scenes = len(scenes)
            frames_per_scene = max(1, total_frames // num_scenes)

            def _ken_burns_frame(base_img: Image.Image, local_t: float, direction: int) -> Image.Image:
                bw, bh = base_img.size
                zoom = 1.0 + 0.16 * local_t
                crop_w = max(64, int(bw / zoom))
                crop_h = max(64, int(bh / zoom))
                pan = local_t if direction % 2 == 0 else (1.0 - local_t)
                x0 = int((bw - crop_w) * (0.15 + 0.7 * pan))
                y0 = int((bh - crop_h) * 0.5)
                return base_img.crop((x0, y0, x0 + crop_w, y0 + crop_h)).resize(
                    (width, height), Image.Resampling.BILINEAR
                )

            for i in range(total_frames):
                scene_idx = min(num_scenes - 1, i // frames_per_scene)
                local_t = (i % frames_per_scene) / max(1, frames_per_scene - 1)
                fr = _ken_burns_frame(scenes[scene_idx], local_t, scene_idx)
                # Crossfade last 4 frames of a scene into the next scene
                if scene_idx + 1 < num_scenes and (i % frames_per_scene) >= max(0, frames_per_scene - 4):
                    alpha = ((i % frames_per_scene) - max(0, frames_per_scene - 4) + 1) / 5.0
                    nxt = _ken_burns_frame(scenes[scene_idx + 1], 0.0, scene_idx + 1)
                    fr = Image.blend(fr, nxt, min(1.0, max(0.0, alpha)))
                frames.append(fr)
            engine_label = "AI Motion Video" if label == "AI Synthesis" else "Cinematic Motion Video"
        else:
            stars = [
                (secrets.randbelow(width), secrets.randbelow(height), 1 + secrets.randbelow(2))
                for _ in range(45)
            ]
            for i in range(total_frames):
                phase = i / float(total_frames)
                frames.append(
                    cls._render_procedural_frame(prompt, width=width, height=height, phase=phase, stars=stars)
                )
            engine_label = "Procedural Motion Engine"

        if fmt == "gif":
            gif_path = output_path.with_suffix(".gif")
            frames[0].save(
                gif_path,
                save_all=True,
                append_images=frames[1:],
                duration=int(1000 / max(1, fps)),
                loop=0,
            )
            return gif_path, engine_label

        avi_path = output_path.with_suffix(".avi")
        cls._write_mjpeg_avi(frames, avi_path, fps=fps)
        return avi_path, engine_label

    @staticmethod
    def try_instant_utility(query: str) -> Optional[Tuple[str, str]]:
        """
        Handles non-image instant generation requests:
        passwords, PINs, UUIDs, random numbers, coin flips, dice rolls, random colors.
        Returns (response_text, thought) or None.
        """
        q_lower = (query or "").lower().strip()

        # 1. Password / PIN generation
        if re.search(r"\b(?:password|passcode)\b", q_lower) and re.search(
            r"\b(?:generate|create|give|provide|make|random|strong|new)\b", q_lower
        ):
            len_m = re.search(r"\b(\d{1,2})\s*(?:char|character|digit|letter)s?\b", q_lower)
            length = int(len_m.group(1)) if len_m else 16
            length = max(8, min(64, length))
            alphabet = string.ascii_letters + string.digits + "!@#$%^&*"
            pw = "".join(secrets.choice(alphabet) for _ in range(length))
            try:
                import pyperclip
                pyperclip.copy(pw)
                clip_note = " (also copied to your clipboard)"
            except Exception:
                clip_note = ""
            return (
                f"Here is a secure {length}-character random password{clip_note}: {pw}",
                f"Utility Generator: Created cryptographically random {length}-character password.",
            )

        if re.search(r"\b(?:pin|otp)\b", q_lower) and re.search(
            r"\b(?:generate|create|give|provide|make|random|new)\b", q_lower
        ):
            len_m = re.search(r"\b(\d{1,2})\s*(?:digit|char|character)s?\b", q_lower)
            length = int(len_m.group(1)) if len_m else 6
            length = max(4, min(12, length))
            pin = "".join(secrets.choice(string.digits) for _ in range(length))
            return (
                f"Here is a random {length}-digit PIN: {pin}",
                f"Utility Generator: Generated random {length}-digit PIN.",
            )

        # 2. UUID generation
        if re.search(r"\buuid\b", q_lower) and re.search(
            r"\b(?:generate|create|give|provide|make|random|new)\b", q_lower
        ):
            val = str(uuid.uuid4())
            try:
                import pyperclip
                pyperclip.copy(val)
                clip_note = " (copied to clipboard)"
            except Exception:
                clip_note = ""
            return (
                f"Generated UUID{clip_note}: {val}",
                "Utility Generator: Generated UUID v4.",
            )

        # 3. Coin flip & Dice roll
        if re.search(r"\b(?:flip|toss)\s+(?:a\s+)?coin\b", q_lower):
            side = secrets.choice(["Heads", "Tails"])
            return (f"It landed on {side}.", "Utility Generator: Random coin flip.")

        if re.search(r"\broll\s+(?:a\s+)?(?:dice|die)\b", q_lower):
            val = secrets.randbelow(6) + 1
            return (f"You rolled a {val}.", "Utility Generator: Random 6-sided die roll.")

        # 4. Random number
        rand_range = re.search(
            r"\brandom\s+number\b.*?\b(?:between|from)\s+(\-?\d+)\s+(?:and|to)\s+(\-?\d+)",
            q_lower,
        )
        if rand_range:
            a, b = int(rand_range.group(1)), int(rand_range.group(2))
            lo, hi = min(a, b), max(a, b)
            num = random.randint(lo, hi)
            return (
                f"Your random number between {lo} and {hi} is {num}.",
                f"Utility Generator: Sampled uniform integer in [{lo}, {hi}].",
            )
        if re.search(r"\b(?:give|pick|generate|provide)\b.*\brandom\s+number\b", q_lower):
            num = random.randint(1, 100)
            return (
                f"Your random number is {num}.",
                "Utility Generator: Sampled random integer in [1, 100].",
            )

        # 5. Random hex color (when not asking for an image)
        if re.search(r"\brandom\s+(?:hex\s+)?color\b", q_lower) and "image" not in q_lower:
            hx = f"#{secrets.token_hex(3).upper()}"
            return (
                f"Here is a random hex color: {hx}.",
                "Utility Generator: Generated random 24-bit hex color.",
            )

        return None
