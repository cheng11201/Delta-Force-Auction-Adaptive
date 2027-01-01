"""Build from an existing, trusted 64-bit Python 3.11 environment. No downloads."""
import hashlib
import os
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
BASE = Path(sys.base_prefix)
SITE = Path(sys.prefix) / "Lib" / "site-packages"
RUNTIME = BUILD / "runtime.zip"
MODULES = set("""_yaml annotated_types colorama comtypes cv2 dxcam flatbuffers google
loguru markdown_it mdurl mss numpy numpy.libs onnxruntime packaging PIL pyclipper pydantic
pydantic_core pygments pynput pywin32_system32 rapidocr_onnxruntime rich shapely shapely.libs
tqdm typing_inspection win32 win32_setctime win32com win32comext yaml pythoncom.py six.py
typing_extensions.py pywin32.pth""".split())
DIST = {m.lower().replace("-", "_") for m in MODULES}
DIST.update({"pywin32", "opencv_python", "pillow", "pyyaml", "protobuf", "typing_extensions",
             "markdown_it_py", "six"})
SKIP = {"__pycache__", "tests", "test", "demos", "demo", "samples", ".git", ".pytest_cache"}
EXCLUDE = {"direct_url.json", "RECORD", "INSTALLER", "REQUESTED", "origin.json"}


def add_tree(z, root, prefix, excluded=()):
    for folder, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP and d not in excluded)
        for name in sorted(names):
            p = Path(folder) / name
            if name in EXCLUDE or p.suffix.lower() in {".pyc", ".pyo", ".pdb", ".log", ".chm", ".lnk"}:
                continue
            if p.is_symlink():
                raise ValueError(f"Unexpected symlink {p}")
            z.write(p, prefix + "/" + p.relative_to(root).as_posix())


def runtime():
    if sys.version_info[:2] != (3, 11) or sys.maxsize <= 2**32 or sys.platform != "win32":
        raise RuntimeError("Use Windows x64 Python 3.11")
    if sys.prefix == sys.base_prefix or not (SITE / "rapidocr_onnxruntime").is_dir():
        raise RuntimeError("Use a virtual environment with the project and OCR dependencies")
    with zipfile.ZipFile(RUNTIME, "w", zipfile.ZIP_DEFLATED, compresslevel=5) as z:
        for name in ["python.exe", "python3.dll", "python311.dll", "LICENSE.txt",
                     "vcruntime140.dll", "vcruntime140_1.dll"]:
            z.write(BASE / name, "runtime/" + name)
        add_tree(z, BASE / "DLLs", "runtime/DLLs")
        add_tree(z, BASE / "Lib", "runtime/Lib",
                 {"site-packages", "idlelib", "venv", "ensurepip", "tkinter", "turtledemo"})
        for p in sorted(SITE.iterdir()):
            dist = p.name.split("-")[0].lower()
            if p.name not in MODULES and not (p.name.endswith(".dist-info") and dist in DIST):
                continue
            dest = "runtime/Lib/site-packages/" + p.name
            if p.is_dir():
                add_tree(z, p, dest)
            else:
                z.write(p, dest)
        z.writestr("runtime/python311._pth",
                   ".\nDLLs\nLib\nLib/site-packages\n../src\nimport site\n")
    print("Runtime compressed:", RUNTIME.stat().st_size)


def app():
    with zipfile.ZipFile(BUILD / "app.zip", "w", zipfile.ZIP_DEFLATED) as z:
        add_tree(z, ROOT / "src" / "auction_sniper", "src/auction_sniper")
        for name in ["config/settings.yaml", "config/layouts/_base.yaml", "config/layouts/_16x10.yaml",
                     "README.md", "NOTICE.md"]:
            z.write(ROOT / name, name)
        for name in ["balance_banner", "buy_dialog", "list_locked", "list_red_price", "list_unlocked"]:
            path = f"assets/reference/{name}_1365x768.png"
            z.write(ROOT / path, path)
    digest = hashlib.sha256()
    for path in (RUNTIME, BUILD / "app.zip"):
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(1024*1024), b""):
                digest.update(chunk)
    (BUILD / "PackageId.cs").write_text(
        'internal static class PackageId { public const string Value = "' +
        digest.hexdigest()[:16] + '"; }', encoding="ascii")


if __name__ == "__main__":
    BUILD.mkdir(exist_ok=True)
    if "--app-only" not in sys.argv:
        runtime()
    if "--runtime-only" not in sys.argv:
        app()
