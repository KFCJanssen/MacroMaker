"""
fisher.py — Minecraft auto fisher.

How it knows a fish bit: Minecraft can show subtitles for sounds (Options > Music &
Sounds > Show Subtitles). When a fish bites, the subtitle "Fishing Bobber splashes"
appears in the bottom-right corner. The fisher learns once what that line looks like
on your screen, then: cast -> wait for that line -> reel in -> wait -> cast again.

  * only the middle part of the learned line is matched, so the direction arrow
    (< or >) that Minecraft puts next to a subtitle doesn't matter, and similar
    lines ("Fishing Bobber thrown" / "retrieved") don't count
  * after a cast it first waits until no splash line is on screen, so the splash of
    the previous catch (subtitles stay ~3 s) isn't mistaken for a new bite
  * it pauses while Minecraft isn't the active window, and — so you can do the
    server's AFK check yourself — while any menu, chat or check screen is open
    (Minecraft shows the mouse cursor then); it beeps so you notice
"""

import random
import threading
import time

from PIL import Image

import win_input
from app_support import log

TEXT_MIN = 170          # a pixel is "text" if its darkest channel is at least this


# ── Image helpers ─────────────────────────────────────────────────────────────
def text_mask(img: Image.Image) -> Image.Image:
    """Black/white image: white where there is bright (subtitle) text."""
    r, g, b = img.convert("RGB").split()
    from PIL import ImageChops
    darkest = ImageChops.darker(ImageChops.darker(r, g), b)
    return darkest.point(lambda v: 255 if v >= TEXT_MIN else 0, mode="L")


def _rows(mask: Image.Image):
    w, h = mask.size
    data = mask.tobytes()
    return [data[y * w:(y + 1) * w] for y in range(h)]


def subtitle_text_mask(img: Image.Image) -> Image.Image:
    """Like text_mask, but keeps only thin bright strokes on a near-black background
    (subtitle text), not bright bits of the world such as sky or snow."""
    from PIL import ImageChops
    img = img.convert("RGB")
    r, g, b = img.split()
    brightest = ImageChops.lighter(ImageChops.lighter(r, g), b)
    dark = brightest.point(lambda v: 255 if v < 70 else 0, mode="L")

    def near(dx, dy):
        out = None
        for k in range(1, 5):
            sh = ImageChops.offset(dark, dx * k, dy * k)
            out = sh if out is None else ImageChops.lighter(out, sh)
        return out
    horiz = ImageChops.darker(near(1, 0), near(-1, 0))     # dark on both sides
    vert = ImageChops.darker(near(0, 1), near(0, -1))      # dark above and below
    return ImageChops.darker(text_mask(img), ImageChops.lighter(horiz, vert))


def find_lines(img: Image.Image):
    """Split a screenshot of the subtitle area into text lines.
    Returns [{'box': (x0, y0, x1, y1), 'image': crop}] from top to bottom."""
    mask = subtitle_text_mask(img)
    w, h = mask.size
    rows = _rows(mask)
    filled = [r.count(255) >= 3 for r in rows]
    bands, y = [], 0
    while y < h:
        if filled[y]:
            y0 = y
            gap = 0
            while y < h and gap <= 1:
                gap = 0 if filled[y] else gap + 1
                y += 1
            y1 = y - gap
            if 4 <= y1 - y0 <= 60:
                bands.append((y0, y1))
        else:
            y += 1
    lines = []
    for y0, y1 in bands:
        cols = [x for x in range(w) if any(rows[yy][x] for yy in range(y0, y1))]
        if not cols:
            continue
        # one subtitle = columns with gaps no wider than ~3 characters; keep the widest
        max_gap = 3 * (y1 - y0)
        groups, start, prev = [], cols[0], cols[0]
        for x in cols[1:]:
            if x - prev > max_gap:
                groups.append((start, prev + 1))
                start = x
            prev = x
        groups.append((start, prev + 1))
        x0, x1 = max(groups, key=lambda g: g[1] - g[0])
        if x1 - x0 < 20:
            continue
        lines.append({"box": (x0, y0, x1, y1), "image": img.crop((x0, y0, x1, y1))})
    return lines


class SplashMatcher:
    """Finds the learned subtitle line anywhere in a screenshot."""

    def __init__(self, line_image: Image.Image):
        w, h = line_image.size
        # keep the middle 70 %: skips the < > direction arrows at the ends
        mid = line_image.crop((int(w * 0.15), 0, int(w * 0.85), h))
        # rows/columns that really hold subtitle text (not world pixels next to the box)
        strokes = _rows(subtitle_text_mask(mid))
        counts = [r.count(255) for r in strokes]
        if not counts or max(counts) == 0:
            raise ValueError("No text found in that line")
        keep = [i for i, c in enumerate(counts) if c >= max(2, 0.08 * max(counts))]
        top, bottom = keep[0], keep[-1] + 1
        mask = text_mask(mid).crop((0, top, mid.width, bottom))
        bbox = mask.getbbox()
        if not bbox:
            raise ValueError("No text found in that line")
        self.mask = mask.crop(bbox)
        self.w, self.h = self.mask.size
        self.rows = _rows(self.mask)
        # the 3 rows with the most text pixels are used to find candidates quickly
        order = sorted(range(self.h), key=lambda i: -self.rows[i].count(255))
        self.keys = [i for i in order[:3] if self.rows[i].count(255) >= 3]
        self.total = self.w * self.h

    def find(self, img: Image.Image, max_wrong=0.06) -> bool:
        if img is None:
            return False
        mask = text_mask(img)
        W, H = mask.size
        if W < self.w or H < self.h:
            return False
        rows = _rows(mask)
        tried = set()
        for y in range(H - self.h + 1):
            for k in self.keys:
                row, key = rows[y + k], self.rows[k]
                x = row.find(key)
                while x != -1:
                    if (x, y) not in tried:
                        tried.add((x, y))
                        if self._wrong(rows, x, y) <= max_wrong * self.total:
                            return True
                    x = row.find(key, x + 1)
        return False

    def _wrong(self, rows, x, y) -> int:
        wrong = 0
        for j, trow in enumerate(self.rows):
            seg = rows[y + j][x:x + self.w]
            if seg != trow:
                wrong += sum(1 for a, b in zip(seg, trow) if a != b)
        return wrong


def subtitle_area(rect):
    """Bottom-right part of the game window where subtitles appear."""
    x, y, w, h = rect
    return x + int(w * 0.55), y + int(h * 0.40), w - int(w * 0.55), h - int(h * 0.40)


# ── The fisher ────────────────────────────────────────────────────────────────
class AutoFisher:
    def __init__(self, on_status=None, on_alert=None, on_stopped=None):
        self.matcher = None
        self.running = False
        self.pause_on_menu = True
        self.bite_timeout_s = 45      # no bite for this long -> reel in and cast again
        self.max_timeouts = 4         # that many in a row -> stop (rod broken? no water?)
        self.reel_delay = (0.15, 0.45)
        self.recast_delay = (0.7, 1.3)
        self.catches = 0
        self.on_status = on_status
        self.on_alert = on_alert
        self.on_stopped = on_stopped
        self._thread = None

    # ui ---------------------------------------------------------------------
    def _status(self, text):
        if self.on_status and text != getattr(self, "_last_status", None):
            self._last_status = text
            self.on_status(text)

    def start(self):
        if self.running:
            return
        if self.matcher is None:
            raise RuntimeError("Teach the fisher the splash line first.")
        self.running = True
        self.catches = 0
        self._last_status = None
        self._thread = threading.Thread(target=self._run,
                                        name="auto-fisher", daemon=True)
        self._thread.start()

    def stop(self, reason="Stopped"):
        if not self.running:
            return
        self.running = False
        self._stop_reason = reason

    def toggle(self):
        self.stop() if self.running else self.start()

    # loop -------------------------------------------------------------------
    def _sleep(self, seconds):
        end = time.monotonic() + seconds
        while self.running and time.monotonic() < end:
            time.sleep(0.02)

    def _run(self):
        self._stop_reason = "Stopped"
        self._status("Click into Minecraft to start fishing…")
        hwnd = win_input.wait_for_other_window(lambda: self.running)
        exe = win_input.window_exe(hwnd)
        log.info("Auto fisher started on %s", exe or "?")
        state = "cast"
        timeouts = 0
        menu_alerted = False
        cast_at = 0.0
        seen_clear = False
        try:
            while self.running:
                if win_input.IS_WINDOWS and win_input.foreground_window() != hwnd:
                    self._status("Paused — the game isn't the active window")
                    time.sleep(0.3)
                    continue
                if self.pause_on_menu and not win_input.cursor_hidden():
                    if not menu_alerted:
                        menu_alerted = True
                        log.info("Auto fisher paused: a menu/screen is open")
                        if self.on_alert:
                            self.on_alert("Minecraft opened a screen (AFK check?) — fishing paused")
                    self._status("Paused — a menu or screen is open (AFK check?)")
                    time.sleep(0.2)
                    continue
                if menu_alerted:              # back in the game: start fresh
                    menu_alerted = False
                    self._sleep(0.8)
                    state = "cast"

                if state == "cast":
                    win_input.click("right")
                    cast_at = time.monotonic()
                    seen_clear = False
                    state = "wait"
                    self._status(f"Waiting for a bite…  ({self.catches} caught)")
                    continue

                # state == "wait"
                waited = time.monotonic() - cast_at
                rect = win_input.client_rect(hwnd)
                found = False
                if rect and waited > 0.8:
                    found = self.matcher.find(win_input.grab(*subtitle_area(rect)))
                if waited > 0.8 and not found:
                    seen_clear = True
                if found and seen_clear:
                    self._sleep(random.uniform(*self.reel_delay))
                    win_input.click("right")              # reel in
                    self.catches += 1
                    timeouts = 0
                    log.info("Auto fisher: catch %d", self.catches)
                    self._status(f"Caught one!  ({self.catches} caught)")
                    self._sleep(random.uniform(*self.recast_delay))
                    state = "cast"
                    continue
                if waited > self.bite_timeout_s:
                    timeouts += 1
                    log.info("Auto fisher: no bite in %ss (%d in a row)", self.bite_timeout_s, timeouts)
                    win_input.click("right")              # reel in, cast again
                    if timeouts >= self.max_timeouts:
                        self._stop_reason = (f"No bites {timeouts} times in a row — "
                                             "check your rod and the water")
                        if self.on_alert:
                            self.on_alert(self._stop_reason)
                        break
                    self._sleep(1.0)
                    state = "cast"
                    continue
                time.sleep(0.05)
        except Exception:
            log.exception("Auto fisher crashed")
            self._stop_reason = "Stopped because of an error (see error.log)"
        finally:
            self.running = False
            log.info("Auto fisher stopped: %s (%d caught)", self._stop_reason, self.catches)
            if self.on_stopped:
                self.on_stopped(self._stop_reason)
