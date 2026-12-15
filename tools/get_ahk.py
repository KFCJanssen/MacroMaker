"""
Downloads the AutoHotkey v2 engine that Macro Maker bundles, into ./ahk/:
  ahk/AutoHotkey64.exe, ahk/license.txt (GNU GPL v2), ahk/version.txt

The zip's SHA256 is checked against the hash AutoHotkey publishes next to it.
Run:  python tools/get_ahk.py            (skips if ahk/ is already there)
      python tools/get_ahk.py --force
"""
import hashlib
import io
import json
import os
import re
import sys
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "ahk")
BASE = "https://www.autohotkey.com/download/2.0/"
UA = {"User-Agent": "MacroMaker-build"}


def get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        return r.read()


def latest_version() -> str:
    try:
        return get(BASE + "version.txt").decode().strip()
    except Exception as e:
        print(f"version.txt unavailable ({e}); asking GitHub instead")
        data = json.loads(get("https://api.github.com/repos/AutoHotkey/AutoHotkey/releases/latest"))
        return data["tag_name"].lstrip("v")


def expected_sha256(ver: str, name: str) -> str:
    """The published SHA256 of the zip: from a .sha256 file next to it if there
    is one, otherwise from AutoHotkey's GitHub release for that version."""
    try:
        return get(BASE + name + ".sha256").decode().split()[0].strip().lower()
    except Exception as e:
        print(f"{name}.sha256 unavailable ({e}); using the GitHub release")
    rel = json.loads(get(f"https://api.github.com/repos/AutoHotkey/AutoHotkey/releases/tags/v{ver}"))
    m = re.search(r"([0-9A-Fa-f]{64})\s+" + re.escape(name), rel.get("body") or "")
    if m:
        return m.group(1).lower()
    for a in rel.get("assets", []):
        if a.get("name") == name and str(a.get("digest", "")).startswith("sha256:"):
            return a["digest"].split(":", 1)[1].lower()
    sys.exit(f"No published SHA256 found for {name}")


def main():
    exe = os.path.join(OUT, "AutoHotkey64.exe")
    if os.path.exists(exe) and "--force" not in sys.argv:
        print("AutoHotkey engine already present:", exe)
        return
    ver = latest_version()
    if not ver.startswith("2."):
        sys.exit(f"Unexpected AutoHotkey version {ver!r}")
    name = f"AutoHotkey_{ver}.zip"
    print("Downloading", name)
    blob = get(BASE + name)
    expected = expected_sha256(ver, name)
    actual = hashlib.sha256(blob).hexdigest()
    if actual != expected:
        sys.exit(f"SHA256 mismatch for {name}: expected {expected}, got {actual}")
    print("SHA256 OK", actual)

    z = zipfile.ZipFile(io.BytesIO(blob))
    names = z.namelist()
    engine = next(n for n in names if n.lower().endswith("autohotkey64.exe"))
    lic = next((n for n in names if "license" in n.lower()), None)
    os.makedirs(OUT, exist_ok=True)
    with open(exe, "wb") as f:
        f.write(z.read(engine))
    if lic:
        with open(os.path.join(OUT, "license.txt"), "wb") as f:
            f.write(z.read(lic))
    else:
        sys.exit("No license file found in the AutoHotkey zip")
    with open(os.path.join(OUT, "version.txt"), "w") as f:
        f.write(ver)
    print(f"AutoHotkey {ver} ready in {OUT}")


if __name__ == "__main__":
    main()
