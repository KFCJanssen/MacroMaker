"""
scripts.py — Runs AutoHotkey v2 scripts with the AutoHotkey engine that ships
inside Macro Maker, so AutoHotkey doesn't have to be installed.

  * Scripts live in %APPDATA%\\MacroMaker\\scripts\\*.ahk
  * Each running script is its own AutoHotkey64.exe process. They are put in a
    Windows "job" that is closed when Macro Maker exits, so a script can never
    keep clicking after Macro Maker is gone (even if Macro Maker crashes).
  * Errors that stop a script from starting (syntax errors) and anything the
    script writes with FileAppend(..., "*") are captured and shown in the app.

AutoHotkey is free software under the GNU GPL v2 — see ahk/license.txt and
https://github.com/AutoHotkey/AutoHotkey for its source code.
"""

import os
import subprocess
import sys
import threading
import time

from app_support import log

ENGINE_NAME = "AutoHotkey64.exe"

NEW_SCRIPT_TEMPLATE = """#Requires AutoHotkey v2.0
#SingleInstance Force

; Write your AutoHotkey v2 script here, then press Run.
; Tip: Macro Maker's own hotkeys pause while a script runs (see the switch
; below), so scripts can use F6-F9 too.

F10::ExitApp()
"""


def _base_dirs():
    """Where the bundled engine can be: inside the .exe, or next to the source."""
    dirs = []
    if getattr(sys, "_MEIPASS", None):
        dirs.append(sys._MEIPASS)
    dirs.append(os.path.dirname(os.path.abspath(__file__)))
    return dirs


def find_engine():
    """Path to AutoHotkey64.exe, or None. Prefers the bundled copy; falls back
    to an installed AutoHotkey v2 when running from source."""
    for base in _base_dirs():
        p = os.path.join(base, "ahk", ENGINE_NAME)
        if os.path.exists(p):
            return p
    for root in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                 os.environ.get("LOCALAPPDATA", "")):
        if root:
            p = os.path.join(root, "AutoHotkey", "v2", ENGINE_NAME)
            if os.path.exists(p):
                return p
    return None


def engine_version():
    for base in _base_dirs():
        p = os.path.join(base, "ahk", "version.txt")
        try:
            with open(p, encoding="utf-8") as f:
                return f.read().strip()
        except OSError:
            pass
    return None


# ── Windows job object: kill scripts together with Macro Maker ──────────────
class _KillOnCloseJob:
    def __init__(self):
        self._job = None
        if sys.platform != "win32":
            return
        try:
            import ctypes
            from ctypes import wintypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CreateJobObjectW.restype = wintypes.HANDLE
            k32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
            k32.SetInformationJobObject.argtypes = [
                wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
            k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]

            class IO_COUNTERS(ctypes.Structure):
                _fields_ = [(n, ctypes.c_ulonglong) for n in (
                    "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                    "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

            class BASIC(ctypes.Structure):
                _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64),
                            ("PerJobUserTimeLimit", ctypes.c_int64),
                            ("LimitFlags", wintypes.DWORD),
                            ("MinimumWorkingSetSize", ctypes.c_size_t),
                            ("MaximumWorkingSetSize", ctypes.c_size_t),
                            ("ActiveProcessLimit", wintypes.DWORD),
                            ("Affinity", ctypes.c_size_t),
                            ("PriorityClass", wintypes.DWORD),
                            ("SchedulingClass", wintypes.DWORD)]

            class EXTENDED(ctypes.Structure):
                _fields_ = [("BasicLimitInformation", BASIC),
                            ("IoInfo", IO_COUNTERS),
                            ("ProcessMemoryLimit", ctypes.c_size_t),
                            ("JobMemoryLimit", ctypes.c_size_t),
                            ("PeakProcessMemoryUsed", ctypes.c_size_t),
                            ("PeakJobMemoryUsed", ctypes.c_size_t)]

            JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
            JobObjectExtendedLimitInformation = 9
            job = k32.CreateJobObjectW(None, None)
            info = EXTENDED()
            info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not k32.SetInformationJobObject(job, JobObjectExtendedLimitInformation,
                                               ctypes.byref(info), ctypes.sizeof(info)):
                raise OSError(ctypes.get_last_error())
            self._k32, self._job = k32, job
        except Exception:
            log.exception("Could not create job object for scripts")

    def add(self, proc: subprocess.Popen):
        if self._job:
            try:
                self._k32.AssignProcessToJobObject(self._job, int(proc._handle))
            except Exception:
                log.exception("Could not add script to job object")


# ── Running scripts ─────────────────────────────────────────────────────────
class ScriptProcess:
    def __init__(self, path, proc):
        self.path = path
        self.proc = proc
        self.output = []          # lines from stdout/stderr
        self.started = time.time()
        self._lock = threading.Lock()

    def _pump(self, stream):
        try:
            for raw in iter(stream.readline, b""):
                line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                with self._lock:
                    self.output.append(line)
                    del self.output[:-300]      # keep the last 300 lines
        except Exception:
            pass

    def text(self) -> str:
        with self._lock:
            return "\n".join(self.output)

    @property
    def running(self) -> bool:
        return self.proc.poll() is None

    @property
    def exit_code(self):
        return self.proc.poll()


class ScriptManager:
    def __init__(self, scripts_dir: str):
        self.dir = scripts_dir
        os.makedirs(self.dir, exist_ok=True)
        self._procs = {}          # path -> ScriptProcess (last run, may have ended)
        self._job = _KillOnCloseJob()

    # files ------------------------------------------------------------------
    def list_scripts(self):
        try:
            names = [f for f in os.listdir(self.dir) if f.lower().endswith(".ahk")]
        except OSError:
            names = []
        return sorted(names, key=str.lower)

    def path(self, name: str) -> str:
        return os.path.join(self.dir, name)

    def read(self, name: str) -> str:
        with open(self.path(name), encoding="utf-8-sig") as f:
            return f.read()

    def write(self, name: str, text: str):
        with open(self.path(name), "w", encoding="utf-8", newline="\r\n") as f:
            f.write(text.replace("\r\n", "\n"))

    def unique_name(self, base: str) -> str:
        base = "".join(c for c in base if c not in '\\/:*?"<>|').strip() or "Script"
        if base.lower().endswith(".ahk"):
            base = base[:-4]
        name, n = f"{base}.ahk", 2
        while os.path.exists(self.path(name)):
            name, n = f"{base} ({n}).ahk", n + 1
        return name

    # processes --------------------------------------------------------------
    def run(self, name: str) -> ScriptProcess:
        engine = find_engine()
        if not engine:
            raise FileNotFoundError(
                "The AutoHotkey engine isn't included in this copy of Macro Maker.")
        self.stop(name)
        path = self.path(name)
        CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
        proc = subprocess.Popen(
            [engine, "/ErrorStdOut=UTF-8", path],
            cwd=self.dir, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            creationflags=CREATE_NO_WINDOW)
        self._job.add(proc)
        sp = ScriptProcess(path, proc)
        threading.Thread(target=sp._pump, args=(proc.stdout,),
                         name=f"ahk-output-{name}", daemon=True).start()
        self._procs[path] = sp
        log.info("Started script %s (pid %s)", name, proc.pid)
        return sp

    def stop(self, name: str):
        sp = self._procs.get(self.path(name))
        if sp and sp.running:
            sp.proc.kill()
            try:
                sp.proc.wait(timeout=3)
            except Exception:
                pass
            log.info("Stopped script %s", name)

    def stop_all(self):
        for path in list(self._procs):
            self.stop(os.path.basename(path))

    def get(self, name: str):
        return self._procs.get(self.path(name))

    def is_running(self, name: str) -> bool:
        sp = self.get(name)
        return bool(sp and sp.running)

    def running_names(self):
        return [os.path.basename(p) for p, sp in self._procs.items() if sp.running]
