"""
Windows smoke test, run by GitHub Actions before every release.
Starts the real app, exercises tray hide/restore, the jiggler, settings
persistence and AutoHotkey scripts, then checks that a second launch hands
over to the first.
"""
import os
import subprocess
import sys
import time
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import main  # noqa: E402

errors = []


def run_app(script):
    app = main.App()

    def on_error(*exc):
        errors.append(exc)
        traceback.print_exception(*exc)
    app.report_callback_exception = on_error
    for delay_ms, fn in script(app):
        app.after(delay_ms, fn)
    app.mainloop()
    return app


# 1) version label matches VERSION file
version = open(os.path.join(ROOT, "VERSION")).read().strip()
assert main.APP_VERSION == version, f"APP_VERSION {main.APP_VERSION} != VERSION {version}"

# 2) start, hide to tray, restore, jiggler on/off, change settings, quit
if os.path.exists(main.SETTINGS_FILE):
    os.remove(main.SETTINGS_FILE)
run_app(lambda app: [
    (1500, app._hide_to_tray),
    (2500, app._show_from_tray),
    (3000, app._jiggle_panel._toggle),
    (4000, app._jiggle_panel._toggle),
    (4200, lambda: app._ac_panel._interval_var.set("1234")),
    (4200, lambda: app._macro_panel._gap_var.set("2.5")),
    (4200, lambda: app._macro_panel._speed_var.set("2×")),
    (4100, lambda: app._select_nav("Auto Fisher")),
    (4150, lambda: (app._ac_panel._mode_var.set("Hold"), app._ac_panel._on_mode_change())),
    (4200, lambda: app._select_nav("Mouse Jiggler")),
    (4400, lambda: (app._settings_panel.theme_var.set("Light"),
                    app._settings_panel.apply_theme())),
    (4800, lambda: app._select_nav("Settings")),
    (5200, lambda: (app._settings_panel.theme_var.set("Dark"),
                    app._settings_panel.apply_theme())),
    (5400, lambda: app._select_nav("Mouse Jiggler")),
    (7000, app._quit),
])
assert os.path.exists(main.SETTINGS_FILE), "settings.json was not written"

# 3) settings come back after a restart
seen = {}
run_app(lambda app: [
    (1000, lambda: seen.update(
        interval=app._ac_panel._interval_var.get(),
        gap=app._macro_panel._gap_var.get(),
        speed=app._macro_panel._speed_var.get(),
        tab=app._current_tab,
        theme=app._settings_panel.theme_var.get())),
    (1500, app._quit),
])
assert seen == {"interval": "1234", "gap": "2.5", "speed": "2×",
                "tab": "Mouse Jiggler", "theme": "Dark"}, seen

# 4) --tray starts hidden
hidden = {}
app = main.App(start_hidden=True)
app.after(1500, lambda: (hidden.update(state=app.state()), app._quit()))
app.mainloop()
assert hidden["state"] == "withdrawn", hidden

# 5) AutoHotkey scripts: run, output, errors, stop, hotkey pause
import tempfile  # noqa: E402
from scripts import ScriptManager, find_engine  # noqa: E402

assert find_engine(), "bundled AutoHotkey engine not found"
sdir = tempfile.mkdtemp()
mgr = ScriptManager(sdir)


def wait_exit(sp, timeout=15):
    end = time.time() + timeout
    while sp.running and time.time() < end:
        time.sleep(0.2)
    time.sleep(0.5)          # let the output reader catch up
    return not sp.running


# 5a) a script that writes a file and prints a line, then exits
mgr.write("hello.ahk", '#Requires AutoHotkey v2.0\n'
          'FileAppend("hi from ahk", A_ScriptDir "\\out.txt")\n'
          'FileAppend("printed line`n", "*")\n'
          'ExitApp(0)\n')
sp = mgr.run("hello.ahk")
assert wait_exit(sp), "hello.ahk did not exit"
assert sp.exit_code == 0, f"hello.ahk exit code {sp.exit_code}: {sp.text()}"
assert open(os.path.join(sdir, "out.txt")).read() == "hi from ahk"
assert "printed line" in sp.text(), sp.text()

# 5b) a syntax error is reported instead of a pop-up
mgr.write("broken.ahk", '#Requires AutoHotkey v2.0\nx := (\n')
sp = mgr.run("broken.ahk")
assert wait_exit(sp), "broken.ahk did not exit"
assert sp.exit_code != 0 and sp.text().strip(), (sp.exit_code, sp.text())
print("syntax error output:", sp.text())

# 5c) a script with hotkeys keeps running until stopped
mgr.write("hotkeys.ahk", '#Requires AutoHotkey v2.0\n#SingleInstance Force\n'
          'F6::ToolTip("F6")\nF10::ExitApp()\n')
sp = mgr.run("hotkeys.ahk")
time.sleep(2)
assert sp.running, f"hotkeys.ahk exited early: {sp.text()}"
mgr.stop("hotkeys.ahk")
assert not sp.running, "stop() did not end the script"

# 5d) in the app: running a script pauses Macro Maker's hotkeys, quitting stops it
main.SCRIPTS_DIR = sdir
seen_scripts = {}


def start_script(app):
    panel = app._scripts_panel
    panel._mgr = ScriptManager(sdir)
    panel._reload_list(select="hotkeys.ahk")
    panel._toggle_run()


def check_script(app):
    seen_scripts["running"] = app._scripts_panel.running_count()
    seen_scripts["paused"] = app._hk.paused
    seen_scripts["sp"] = app._scripts_panel._mgr.get("hotkeys.ahk")


run_app(lambda app: [
    (800, lambda: app._select_nav("Scripts")),
    (1200, lambda: start_script(app)),
    (3500, lambda: check_script(app)),
    (4000, app._quit),
])
assert seen_scripts["running"] == 1, seen_scripts
assert seen_scripts["paused"] is True, seen_scripts
time.sleep(1)
assert not seen_scripts["sp"].running, "script still running after Macro Maker quit"

# 6) a second copy hands over to the first and exits
first = subprocess.Popen([sys.executable, "main.py"])
time.sleep(6)
second = subprocess.run([sys.executable, "main.py"], timeout=30)
assert second.returncode == 0, f"second instance exit code {second.returncode}"
assert first.poll() is None, "first instance died"
first.kill()

assert os.path.exists(main.LOG_FILE), "error.log was not created"
assert not errors, f"{len(errors)} error(s) during smoke test"
print("smoke test passed")
