# PyInstaller recipe for the encoder app. Build with: packaging/build.ps1 (or build.sh on Linux)
import os
from PyInstaller.utils.hooks import collect_all, collect_submodules, copy_metadata

datas = [(os.path.join(SPECPATH, "..", "src", "muqdj", "player_app", "fonts"), "muqdj/player_app/fonts")]
binaries = []
hiddenimports = ["muqdj.encoder_app.main"] + collect_submodules("mutagen")

for pkg in ["muq", "x_clip", "nnAudio", "easydict"]:
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

for pkg in [
    "transformers", "tokenizers", "huggingface_hub", "safetensors", "tqdm", "regex",
    "requests", "packaging", "filelock", "numpy", "pyyaml", "torch", "einops", "x_clip", "muq",
]:
    datas += copy_metadata(pkg)

a = Analysis(
    [os.path.join(SPECPATH, "launch_encoder.py")],
    pathex=[os.path.join(SPECPATH, "..", "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=[
        "tkinter", "matplotlib", "IPython", "jupyter", "notebook", "pytest", "PyQt5", "PyQt6",
        "tensorflow", "jax", "sklearn", "pandas",
        "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtQml",
        "PySide6.QtQuick", "PySide6.QtPdf", "PySide6.Qt3DCore", "PySide6.QtCharts",
    ],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="MuQ-DJ-Encoder",
    console=False,
    icon=None,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="MuQ-DJ-Encoder", upx=False)
