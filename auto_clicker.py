import threading
import time
import pyautogui

import win_input

pyautogui.PAUSE = 0
pyautogui.FAILSAFE = True


class AutoClicker:
    def __init__(self, on_status_change=None):
        self.running = False
        self.interval_ms = 1000
        self.use_cursor = True
        self.fixed_x = 500
        self.fixed_y = 500
        self.button = "left"
        self.repeat_forever = True
        self.repeat_count = 10
        self.mode = "click"          # "click" = click repeatedly, "hold" = keep it pressed
        self.on_hold_state = None    # on_hold_state(text) for the UI in hold mode
        self._thread = None
        self._clicks_done = 0
        self.on_status_change = on_status_change

    def start(self):
        if self.running:
            return
        self.running = True
        self._clicks_done = 0
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        if self.on_status_change:
            self.on_status_change(True)

    def stop(self):
        self.running = False
        if self.on_status_change:
            self.on_status_change(False)

    def toggle(self):
        if self.running:
            self.stop()
        else:
            self.start()

    def _run(self):
        if self.mode == "hold":
            self._run_hold()
            return
        while self.running:
            try:
                if self.use_cursor:
                    pyautogui.click(button=self.button)
                else:
                    pyautogui.click(self.fixed_x, self.fixed_y, button=self.button)
                self._clicks_done += 1
                if not self.repeat_forever and self._clicks_done >= self.repeat_count:
                    self.stop()
                    return
                interval = max(10, self.interval_ms) / 1000.0
                time.sleep(interval)
            except pyautogui.FailSafeException:
                self.stop()
                return
            except Exception:
                time.sleep(0.1)

    # ── Hold mode ────────────────────────────────────────────────────────────
    def _hold_status(self, text):
        if self.on_hold_state and text != getattr(self, "_last_hold_text", None):
            self._last_hold_text = text
            self.on_hold_state(text)

    def _run_hold(self):
        """Keep the button pressed while the window it was started in is in front.
        Lets go when you switch to another window and presses again when you come
        back. In games that hide the mouse cursor while you play (Minecraft), it
        also lets go while a menu, chat or AFK-check screen is open, so it never
        drags items around in a menu."""
        self._hold_status("Click into the window to hold in…")
        target = win_input.wait_for_other_window(lambda: self.running)
        game = False          # becomes True once we see the cursor hidden in it
        held = False
        try:
            while self.running:
                front = (not win_input.IS_WINDOWS) or win_input.foreground_window() == target
                hidden = win_input.cursor_hidden()
                if front and hidden:
                    game = True
                ok = front and (hidden or not game)
                if ok and not held:
                    win_input.mouse_down(self.button)
                    held = True
                    self._hold_status("Holding")
                elif not ok and held:
                    win_input.mouse_up(self.button)
                    held = False
                    self._hold_status("Let go — " + ("a menu is open" if front else
                                                     "another window is active"))
                time.sleep(0.1)
        finally:
            if held:
                win_input.mouse_up(self.button)
            self._last_hold_text = None
