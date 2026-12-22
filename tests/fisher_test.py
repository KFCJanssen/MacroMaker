"""
Auto fisher + hold mode tests, run by GitHub Actions on Windows before a release.
  1. subtitle matching on synthetic screenshots (crisp pixel font at GUI scale 2,
     noisy world around the subtitle box, arrows on either side, fading text)
  2. the fishing loop with fake input: leftover splash from the previous catch
     must be ignored, every real bite reeled in
  3. Windows helpers: screen capture, foreground window, cursor state
  4. hold mode presses and always releases the button
"""
import os
import random
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PIL import Image, ImageDraw, ImageFont  # noqa: E402
import fisher  # noqa: E402
import win_input  # noqa: E402

font = ImageFont.load_default_imagefont()


def _shot(lines, w, h, seed, fade):
    rnd = random.Random(seed)
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    for _ in range(400):
        x, y = rnd.randrange(w), rnd.randrange(h)
        c = rnd.choice([(40, 90, 30), (90, 70, 50), (120, 120, 130), (230, 230, 235)])
        d.rectangle([x, y, x + rnd.randrange(2, 12), y + rnd.randrange(2, 6)], fill=c)
    box_w = max(d.textlength(t, font=font) for t, _ in lines) + 30
    x1 = w - 5
    x0 = x1 - box_w
    y = h - 6 - 12 * len(lines)
    d.rectangle([x0, y - 2, x1, h - 10], fill=(12, 12, 12))
    for text, arrow in lines:
        tw = d.textlength(text, font=font)
        col = (fade, fade, fade)
        d.text((x0 + (box_w - tw) / 2, y), text, fill=col, font=font)
        if arrow == "<":
            d.text((x0 + 3, y), "<", fill=col, font=font)
        elif arrow == ">":
            d.text((x1 - 9, y), ">", fill=col, font=font)
        y += 12
    return img


def shot(lines, w=520, h=300, seed=1, fade=255, scale=2):
    small = _shot(lines, w // scale, h // scale, seed, fade)
    return small.resize((small.width * scale, small.height * scale), Image.NEAREST)


# 1) matching ------------------------------------------------------------------
learn = shot([("Lava pops", ""), ("Water flows", ">"), ("Fishing Bobber splashes", "<")], seed=2)
lines = fisher.find_lines(learn)
splash = min(lines, key=lambda l: abs(l["box"][1] - 2 * (150 - 6 - 12)))
m = fisher.SplashMatcher(splash["image"])
cases = [
    ([("Fishing Bobber splashes", ">"), ("Zombie groans", "<")], 255, True),
    ([("Water flows", ""), ("Fishing Bobber splashes", "")], 255, True),
    ([("Fishing Bobber splashes", "<")], 200, True),
    ([("Fishing Bobber thrown", "<"), ("Water flows", "")], 255, False),
    ([("Fishing Bobber retrieved", ">")], 255, False),
    ([("Lava pops", ""), ("Lava crackles", ">")], 255, False),
]
for i, (ls, fade, want) in enumerate(cases):
    got = m.find(shot(ls, seed=10 + i, fade=fade))
    assert got == want, f"matching case {i}: expected {want}, got {got}"
print("1) matching OK")

# 2) fishing loop with fake input ----------------------------------------------
real = {k: getattr(win_input, k) for k in ("IS_WINDOWS", "click", "grab", "client_rect",
                                           "cursor_hidden", "foreground_window", "is_own_window")}
T0 = time.monotonic()
events = []
SPLASH = shot([("Fishing Bobber splashes", "<")], seed=5)
NONE = shot([("Water flows", "")], seed=6)
st = {"bite_at": None, "old_until": 0}


def now():
    return time.monotonic() - T0


def fake_click(button="left", hold_s=0.06):
    events.append(round(now(), 2))
    if st["bite_at"] is not None and now() >= st["bite_at"]:
        st["old_until"] = now() + 2.5       # the splash subtitle stays a while
        st["bite_at"] = None
    else:
        st["bite_at"] = now() + 3.0


def fake_grab(*a):
    t = now()
    if t < st["old_until"]:
        return SPLASH
    if st["bite_at"] is not None and st["bite_at"] <= t <= st["bite_at"] + 3:
        return SPLASH
    return NONE


win_input.IS_WINDOWS = False
win_input.click, win_input.grab = fake_click, fake_grab
win_input.client_rect = lambda h: (0, 0, 1040, 600)
win_input.cursor_hidden = lambda: True
f = fisher.AutoFisher()
f.matcher = m
f.start()
time.sleep(12)
f.stop()
time.sleep(0.5)
for k, v in real.items():
    setattr(win_input, k, v)
# every reel must come 0.15-0.45 s after a bite (3 s after the cast before it)
assert f.catches >= 2, f"only {f.catches} catches: {events}"
for i in range(1, len(events) - 1, 2):
    gap = events[i] - events[i - 1]
    assert 3.0 <= gap <= 3.0 + 0.45 + 0.3, f"reel {i} came {gap:.2f}s after the cast: {events}"
print(f"2) fishing loop OK ({f.catches} catches, clicks at {events})")

# 3) Windows helpers -------------------------------------------------------------
if sys.platform == "win32":
    img = win_input.grab(0, 0, 64, 32)
    assert img is not None and img.size == (64, 32), "screen capture failed"
    assert isinstance(win_input.cursor_hidden(), bool)
    hwnd = win_input.foreground_window()
    print(f"3) windows helpers OK (foreground: {win_input.window_exe(hwnd) or 'none'})")

    # 4) hold mode presses and releases --------------------------------------------
    import ctypes
    from auto_clicker import AutoClicker
    VK_LBUTTON = 0x01
    ac = AutoClicker()
    ac.mode, ac.button = "hold", "left"
    win_input.wait_for_other_window = lambda running, poll=0.1: win_input.foreground_window()
    ac.start()
    time.sleep(1.0)
    states = getattr(ac, "_last_hold_text", None)
    ac.stop()
    time.sleep(0.5)
    down = ctypes.windll.user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000
    assert not down, "left button still held after stopping hold mode"
    print(f"4) hold mode OK (state while running: {states})")
print("fisher tests passed")
