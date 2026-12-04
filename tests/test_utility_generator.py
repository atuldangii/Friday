"""
Tests for FRIDAY's on-demand utility & asset generator:
- ISO/IEC 18004 pure-Python QR code PNG generation (random, explicit payload, clipboard)
- Abstract/gradient PNG image generation
- Instant utilities (passwords, PINs, UUIDs, random numbers, coin flip, dice roll, hex colors)
- Proper distinction between creation commands ('provide me a random qr code image')
  and knowledge questions ('what is a qr code?').
"""

from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest
from PIL import Image

from ai.tool_schemas import GenerateImageAction, GenerateQrAction
from core.assistant import FridayCore
from core.command_router import CommandRouter
from core.deliberative_engine import DeliberativeReasoningEngine
from core.memory import MemoryManager
from core.utility_generator import UtilityGeneratorService, _encode_qr_matrix


def test_qr_matrix_structure_and_png_generation(tmp_path):
    """Verifies valid QR matrix finder/timing/dark modules and saved PNG image."""
    mat = _encode_qr_matrix("https://github.com/atuldangii/Friday")
    n = len(mat)
    assert n >= 21 and (n - 17) % 4 == 0

    # Top-left finder pattern outer 7x7 dark border and center 3x3 dark block
    assert all(mat[0][c] for c in range(7))
    assert all(mat[6][c] for c in range(7))
    assert mat[3][3] is True
    assert mat[1][1] is False

    # Dark module at (n - 8, 8)
    assert mat[n - 8][8] is True

    out_file = tmp_path / "test_qr.png"
    saved_path, payload = UtilityGeneratorService.generate_qr_image(
        data="https://github.com/atuldangii/Friday",
        output_path=out_file,
    )
    assert saved_path.exists()
    assert payload == "https://github.com/atuldangii/Friday"
    with Image.open(saved_path) as im:
        assert im.format == "PNG"
        assert im.size[0] == im.size[1] and im.size[0] > 200


def test_random_qr_and_art_image_generation(tmp_path):
    qr_path, payload = UtilityGeneratorService.generate_qr_image(output_path=tmp_path / "rand_qr.png")
    assert qr_path.exists()
    assert payload.startswith("https://friday-ai.local/qr/")

    art_path, accent = UtilityGeneratorService.generate_art_image(
        prompt="create a blue cyber wallpaper image",
        output_path=tmp_path / "art.png",
    )
    assert art_path.exists()
    assert accent.startswith("#")
    with Image.open(art_path) as im:
        assert im.size == (800, 500)


def test_command_router_qr_and_image_routing():
    router = CommandRouter()

    a1 = router.route("provide me a random qr code image")
    assert isinstance(a1, GenerateQrAction)
    assert a1.data is None

    a2 = router.route("generate a qr code for https://github.com")
    assert isinstance(a2, GenerateQrAction)
    assert a2.data == "https://github.com"

    a3 = router.route("create a qr code for my clipboard")
    assert isinstance(a3, GenerateQrAction)
    assert a3.use_clipboard is True

    a4 = router.route("generate a blue gradient wallpaper image")
    assert isinstance(a4, GenerateImageAction)


def test_friday_core_provides_random_qr_image_end_to_end(tmp_path):
    core = FridayCore()
    core.tts = MagicMock()
    core.file_ctrl.open_path = MagicMock(return_value=(True, "Opened"))

    target_png = tmp_path / "e2e_qr.png"
    orig_gen = UtilityGeneratorService.generate_qr_image

    def _gen_in_tmp(data=None, output_path=None, **kwargs):
        return orig_gen(data=data, output_path=target_png, **kwargs)

    with patch("core.assistant.UtilityGeneratorService.generate_qr_image", side_effect=_gen_in_tmp):
        reply = core.process_command("provide me a random qr code image")

    assert target_png.exists()
    assert "Generated QR code image" in reply
    core.file_ctrl.open_path.assert_called_once_with(str(target_png))


def test_what_is_qr_code_remains_informational():
    mem = MemoryManager()
    mem.clear_all()
    engine = DeliberativeReasoningEngine(memory_manager=mem)

    with patch.object(engine.knowledge, "_fetch_live_general_knowledge", return_value=None):
        res = engine.deliberate("what is a qr code?")
        assert res.intent == "conversation"


def test_instant_utilities_passwords_pins_uuid_random():
    pw_res = UtilityGeneratorService.try_instant_utility("generate a strong 20 character password")
    assert pw_res is not None and "20-character" in pw_res[0]

    pin_res = UtilityGeneratorService.try_instant_utility("give me a 6 digit pin")
    assert pin_res is not None and "6-digit PIN" in pin_res[0]

    uuid_res = UtilityGeneratorService.try_instant_utility("generate a random uuid")
    assert uuid_res is not None and len(uuid_res[0].split(":")[-1].strip()) == 36

    coin_res = UtilityGeneratorService.try_instant_utility("flip a coin")
    assert coin_res is not None and ("Heads" in coin_res[0] or "Tails" in coin_res[0])

    dice_res = UtilityGeneratorService.try_instant_utility("roll a dice")
    assert dice_res is not None and "rolled a" in dice_res[0]

    num_res = UtilityGeneratorService.try_instant_utility("give me a random number between 10 and 20")
    assert num_res is not None and "between 10 and 20" in num_res[0]

    color_res = UtilityGeneratorService.try_instant_utility("give me a random hex color")
    assert color_res is not None and "#" in color_res[0]
