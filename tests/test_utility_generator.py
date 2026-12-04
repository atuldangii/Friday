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

from ai.tool_schemas import GenerateImageAction, GenerateQrAction, GenerateVideoAction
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

    art_path, engine_label = UtilityGeneratorService.generate_art_image(
        prompt="create a blue cyber wallpaper image",
        output_path=tmp_path / "art.png",
        allow_network=False,
    )
    assert art_path.exists()
    assert engine_label == "Procedural Studio"
    with Image.open(art_path) as im:
        assert im.size == (800, 500)


def test_offline_procedural_mjpeg_avi_and_gif_video_generation(tmp_path):
    """Verifies pure-Python MJPEG AVI container structure and animated GIF generation."""
    avi_path, engine_label = UtilityGeneratorService.generate_video(
        prompt="generate a sunset over mountains video",
        output_path=tmp_path / "sunset.avi",
        duration_seconds=2,
        fps=8,
        output_format="avi",
        allow_network=False,
    )
    assert avi_path.exists()
    assert engine_label == "Procedural Motion Engine"
    raw = avi_path.read_bytes()
    assert raw[:4] == b"RIFF"
    assert raw[8:12] == b"AVI "
    assert b"hdrl" in raw and b"MJPG" in raw and b"movi" in raw and b"idx1" in raw
    # Verify at least one valid embedded JPEG frame inside movi
    first_dc = raw.find(b"00dc")
    assert first_dc != -1
    frame_len = int.from_bytes(raw[first_dc + 4 : first_dc + 8], "little")
    jpeg_bytes = raw[first_dc + 8 : first_dc + 8 + frame_len]
    assert jpeg_bytes[:2] == b"\xff\xd8"

    gif_path, gif_label = UtilityGeneratorService.generate_video(
        prompt="generate a glowing arc reactor gif",
        output_path=tmp_path / "reactor.gif",
        duration_seconds=2,
        fps=8,
        output_format="gif",
        allow_network=False,
    )
    assert gif_path.exists()
    with Image.open(gif_path) as im:
        assert im.format == "GIF"
        assert getattr(im, "n_frames", 1) >= 12


def test_tiered_ai_image_and_ken_burns_video(tmp_path):
    """Verifies AI image tier and Ken Burns motion video over an AI-generated scene."""
    import io

    sample_img = Image.new("RGB", (512, 512), (255, 121, 0))
    buf = io.BytesIO()
    sample_img.save(buf, format="PNG")
    fake_resp = MagicMock(status_code=200, headers={"Content-Type": "image/png"}, content=buf.getvalue())

    with patch("core.utility_generator.requests.get", return_value=fake_resp):
        img_path, label = UtilityGeneratorService.generate_art_image(
            prompt="cyberpunk city skyline",
            output_path=tmp_path / "ai_city.png",
        )
        assert img_path.exists()
        assert label == "AI Synthesis"

        vid_path, v_label = UtilityGeneratorService.generate_video(
            prompt="cyberpunk city skyline",
            output_path=tmp_path / "ai_city.avi",
            duration_seconds=2,
            fps=8,
        )
        assert vid_path.exists()
        assert v_label == "AI Motion Video"


def test_command_router_qr_image_and_video_routing():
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

    a5 = router.route("create a 5 second video of ocean waves")
    assert isinstance(a5, GenerateVideoAction)
    assert a5.duration_seconds == 5
    assert a5.output_format == "avi"

    a6 = router.route("make an animated gif of a space galaxy")
    assert isinstance(a6, GenerateVideoAction)
    assert a6.output_format == "gif"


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

        res_vid = engine.deliberate("what is a video codec?")
        assert res_vid.intent == "conversation"


def test_friday_core_generates_video_end_to_end(tmp_path):
    core = FridayCore()
    core.tts = MagicMock()
    core.file_ctrl.open_path = MagicMock(return_value=(True, "Opened"))

    target_avi = tmp_path / "e2e_video.avi"
    orig_vid = UtilityGeneratorService.generate_video

    def _vid_in_tmp(**kwargs):
        kwargs["output_path"] = target_avi
        kwargs["allow_network"] = False
        kwargs["fps"] = 8
        return orig_vid(**kwargs)

    with patch("core.assistant.UtilityGeneratorService.generate_video", side_effect=_vid_in_tmp):
        reply = core.process_command("create a 2 second video of a glowing arc reactor")

    assert target_avi.exists()
    assert "Generated 2s video" in reply
    core.file_ctrl.open_path.assert_called_once_with(str(target_avi))


def test_give_me_an_image_of_tree_never_falls_back_to_wikipedia(tmp_path):
    """'Give me an image of tree' must generate/provide an image, NOT Wikipedia text."""
    core = FridayCore()
    core.tts = MagicMock()
    core.file_ctrl.open_path = MagicMock(return_value=(True, "Opened"))

    target_png = tmp_path / "tree.png"
    orig_art = UtilityGeneratorService.generate_art_image

    def _art_in_tmp(**kwargs):
        kwargs["output_path"] = target_png
        kwargs["allow_network"] = False
        return orig_art(**kwargs)

    with patch("core.assistant.UtilityGeneratorService.generate_art_image", side_effect=_art_in_tmp):
        reply = core.process_command("Give me an image of tree")

    assert target_png.exists()
    assert "Created image" in reply
    assert "Quadtree" not in reply
    core.file_ctrl.open_path.assert_called_once_with(str(target_png))


def test_wikimedia_and_wikipedia_image_fallback(tmp_path):
    """When Pollinations is unavailable, Wikipedia PageImages / Wikimedia Commons provides a real photo."""
    import io
    from PIL import Image as PILImage

    sample_img = PILImage.new("RGB", (400, 300), (34, 139, 34))
    buf = io.BytesIO()
    sample_img.save(buf, format="JPEG")
    img_bytes = buf.getvalue()

    def fake_get(url, **kwargs):
        if "pollinations" in url:
            raise ConnectionError("Pollinations unreachable")
        if "en.wikipedia.org" in url:
            r = MagicMock(status_code=200)
            r.json.return_value = {
                "query": {
                    "pages": {
                        "1": {"index": 1, "title": "Tree", "thumbnail": {"source": "https://upload.wikimedia.org/oak_tree.jpg"}},
                        "2": {"index": 2, "title": "Kruskal's tree theorem"},
                    }
                }
            }
            return r
        if "commons.wikimedia.org" in url:
            r = MagicMock(status_code=200)
            r.json.return_value = {
                "query": {
                    "pages": {
                        "1": {"index": 1, "title": "File:Rain tree.jpg", "imageinfo": [{"mime": "image/jpeg", "thumburl": "https://upload.wikimedia.org/rain_tree.jpg"}]}
                    }
                }
            }
            return r
        return MagicMock(status_code=200, headers={"Content-Type": "image/jpeg"}, content=img_bytes)

    with patch("core.utility_generator.requests.get", side_effect=fake_get):
        img_path, label = UtilityGeneratorService.generate_art_image(
            prompt="Generate an image of tree",
            output_path=tmp_path / "wiki_tree.png",
        )
        assert img_path.exists()
        assert label == "Visual Search"

        vid_path, v_label = UtilityGeneratorService.generate_video(
            prompt="Generate a video of tree",
            output_path=tmp_path / "wiki_tree.avi",
            duration_seconds=2,
            fps=8,
        )
        assert vid_path.exists()
        assert v_label == "Cinematic Motion Video"


def test_chat_bubble_renders_inline_image_and_video_previews(tmp_path):
    import os
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication, QPushButton
    from ui.chat_widget import MessageBubble

    app = QApplication.instance() or QApplication([])

    img_path, _ = UtilityGeneratorService.generate_art_image(
        prompt="tree",
        output_path=tmp_path / "inline_tree.png",
        allow_network=False,
    )
    bubble_img = MessageBubble("FRIDAY", f"Created image '{img_path.name}' at {img_path}.")
    buttons = bubble_img.findChildren(QPushButton)
    assert any("Open Full Image" in b.text() for b in buttons)

    avi_path, _ = UtilityGeneratorService.generate_video(
        prompt="tree",
        output_path=tmp_path / "inline_tree.avi",
        duration_seconds=2,
        fps=6,
        allow_network=False,
    )
    bubble_vid = MessageBubble("FRIDAY", f"Generated 2s video '{avi_path.name}' at {avi_path}.")
    vid_buttons = bubble_vid.findChildren(QPushButton)
    assert any("Play Video" in b.text() for b in vid_buttons)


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
