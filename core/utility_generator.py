"""
On-Demand Utility & Asset Generator for FRIDAY AI.
Provides instant, 100% offline-capable generation of:
- Scannable ISO/IEC 18004 QR Code PNG images (Byte mode, Versions 1-6, EC Level L)
- Futuristic / solid / gradient PNG images
- Cryptographically secure random passwords, PINs, UUIDs, numbers, coin flips, dice rolls, and hex colors
"""

from __future__ import annotations

from datetime import datetime
import math
from pathlib import Path
import random
import re
import secrets
import string
from typing import List, Optional, Tuple
import uuid

from PIL import Image, ImageDraw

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
    def generate_art_image(
        prompt: str = "",
        output_path: Optional[Path] = None,
        width: int = 800,
        height: int = 500,
    ) -> Tuple[Path, str]:
        """Generates a crisp abstract/gradient sci-fi PNG image locally via Pillow."""
        p_lower = (prompt or "").lower()

        # Choose palette based on prompt cues or random vibrant Stark/cyberpunk tones
        palettes = [
            ((10, 12, 20), (255, 121, 0), (255, 180, 60)),     # FRIDAY Stark Orange
            ((12, 20, 38), (0, 180, 255), (120, 240, 255)),    # Cyber Cyan
            ((24, 12, 36), (168, 85, 247), (236, 72, 153)),    # Neon Violet
            ((8, 28, 24), (16, 185, 129), (110, 231, 183)),    # Emerald Matrix
        ]
        if any(w in p_lower for w in ("blue", "cyan", "ocean", "sky")):
            c_bg, c1, c2 = palettes[1]
        elif any(w in p_lower for w in ("purple", "violet", "pink", "space")):
            c_bg, c1, c2 = palettes[2]
        elif any(w in p_lower for w in ("green", "emerald", "forest")):
            c_bg, c1, c2 = palettes[3]
        elif any(w in p_lower for w in ("orange", "gold", "stark", "friday")):
            c_bg, c1, c2 = palettes[0]
        else:
            c_bg, c1, c2 = random.choice(palettes)

        img = Image.new("RGB", (width, height), c_bg)
        draw = ImageDraw.Draw(img)

        # Smooth diagonal gradient bands
        for y in range(height):
            t = y / max(1, height - 1)
            r = int(c_bg[0] * (1 - t * 0.45) + c1[0] * (t * 0.45))
            g = int(c_bg[1] * (1 - t * 0.45) + c1[1] * (t * 0.45))
            b = int(c_bg[2] * (1 - t * 0.45) + c1[2] * (t * 0.45))
            draw.line([(0, y), (width, y)], fill=(r, g, b))

        # Geometric concentric arcs & rings
        cx, cy = width // 2, height // 2
        for idx, rad in enumerate(range(60, min(width, height) // 2, 36)):
            col = c2 if idx % 2 == 0 else c1
            draw.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], outline=col, width=2)

        if output_path is None:
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            output_path = GENERATED_DIR / f"friday_art_{ts}_{secrets.token_hex(2)}.png"
        output_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(output_path, format="PNG")
        return output_path, f"#{c1[0]:02X}{c1[1]:02X}{c1[2]:02X}"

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
