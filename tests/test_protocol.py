from PIL import Image

from apex5 import oled, rgb


def test_key_table_matches_openrgb_order():
    assert len(rgb.KEY_CODES) == 112
    assert len(set(rgb.KEY_CODES)) == 112
    assert rgb.KEY_CODES[:3] == [0x04, 0x05, 0x06]
    assert rgb.KEY_CODES[36:41] == [0x28, 0x29, 0x2A, 0x2B, 0x2C]
    assert rgb.KEY_CODES[-1] == 0xFB


def test_direct_packet_layout():
    pkt = rgb.build_direct_packet({0x04: (1, 2, 3), 0x29: (255, 0, 128)})
    assert len(pkt) == 643
    assert pkt[:3] == bytes([0x00, 0x3A, 2])
    assert pkt[3:11] == bytes([0x04, 1, 2, 3, 0x29, 255, 0, 128])
    assert set(pkt[11:]) == {0}


def test_parse_color():
    assert rgb.parse_color("#FF8000") == (255, 128, 0)
    assert rgb.parse_color("f00") == (255, 0, 0)
    assert rgb.parse_color("blue") == (0, 0, 255)


def test_resolve_keys():
    assert rgb.resolve_keys("Esc") == [0x29]
    assert rgb.resolve_keys("cmd") == [0xE3]
    assert sorted(rgb.resolve_keys("wasd")) == sorted([0x1A, 0x04, 0x16, 0x07])


def test_oled_report_bit_layout():
    img = oled.blank()
    img.putpixel((0, 0), 1)      # top-left -> byte 1, MSB
    img.putpixel((127, 39), 1)   # bottom-right -> byte 640, LSB
    img.putpixel((9, 1), 1)      # row 1, x=9 -> byte 1+16+1, bit 0x40
    rep = oled.image_to_report(img)
    assert len(rep) == 642
    assert rep[0] == 0x61
    assert rep[1] == 0x80
    assert rep[640] == 0x01
    assert rep[18] == 0x40
    assert rep[641] == 0


def test_text_and_image_render_to_panel_size(tmp_path):
    assert oled.from_text("Hello world").size == (128, 40)
    p = tmp_path / "x.png"
    Image.new("RGB", (300, 300), (200, 50, 50)).save(p)
    img = oled.from_file(p)
    assert img.size == (128, 40) and img.mode == "1"


def test_screens_render_to_panel_size():
    from apex5 import screens
    info = {"title": "A very long song title that must scroll", "artist": "Someone",
            "state": "playing", "position": 30, "duration": 120, "fetched_at": 0}
    for img in (screens.clock(0), screens.now_playing(info, 5),
                screens.system([10, 50, 90], 42), screens.message("hi")):
        assert img.size == (128, 40) and img.mode == "1"
    # scrolling text must actually move between frames
    assert screens.now_playing(info, 5).tobytes() != screens.now_playing(info, 6).tobytes()


def test_calendar_selection_and_text():
    from apex5 import cal, screens
    now = 1_000_000.0
    ev = lambda t, s, e, ad=False: {"title": t, "start": now + s, "end": now + e, "all_day": ad, "location": ""}
    running = ev("Running", -600, 1800)
    soon = ev("Soon", 600, 1200)
    later = ev("Later", 7200, 9000)
    assert cal.next_event([running, later], now) == (running, "ongoing")
    assert cal.next_event([running, soon], now) == (soon, "upcoming")
    assert cal.next_event([later], now) == (later, "upcoming")
    assert cal.next_event([ev("Holiday", -100, 80000, True)], now)[1] == "allday"
    assert cal.next_event([], now) == (None, None)
    assert cal.alert_event([soon], now) is None
    assert cal.alert_event([ev("Now", 240, 900)], now)["title"] == "Now"
    assert cal.when_text(soon, "upcoming", now) == "in 10 min"
    assert cal.when_text(running, "ongoing", now).startswith("now · until")
    for img in (screens.next_event(soon, "in 10 min", now), screens.next_event(None, "", now),
                screens.meeting_alert(soon, "in 10 min", now)):
        assert img.size == (128, 40)


def test_volume_and_weather_screens():
    from apex5 import screens
    w = {"place": "London", "temp": 12.1, "feels": 10, "high": 12.2, "low": 9.8,
         "label": "Cloudy", "icon": "cloud", "fetched_at": 0}
    for img in (screens.volume_overlay(50, False), screens.volume_overlay(0, True),
                screens.weather(w, "°", 0), screens.weather(None, "°", 0)):
        assert img.size == (128, 40) and img.mode == "1"
    assert screens.volume_overlay(80, False).tobytes() != screens.volume_overlay(20, False).tobytes()


def test_spare_keys_table():
    from apex5 import actions
    codes = [v[1] for v in actions.SPARE_KEYS.values()]
    assert len(set(codes)) == len(codes)
    assert set(actions.DEFAULTS) == set(actions.SPARE_KEYS)
    assert all(a in actions.ACTIONS for a in actions.DEFAULTS.values() if a)


def test_supported_models():
    from apex5.device import APEX5_PID, MODELS, SUPPORTED_PIDS
    assert APEX5_PID in SUPPORTED_PIDS and MODELS[APEX5_PID].tested
    assert {0x1612, 0x1618, 0x1610, 0x1614} <= set(SUPPORTED_PIDS)
    assert all(m.pid == pid for pid, m in MODELS.items())
    assert MODELS[0x1618].tkl and not MODELS[APEX5_PID].tkl
