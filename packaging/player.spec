# PyInstaller recipe for the player app. No torch: the player only reads vectors with numpy.
import os
from PyInstaller.utils.hooks import collect_submodules

hidden = ["muqdj.player_app.main", "muqdj.tagger_app.window"] + collect_submodules("mutagen")

a = Analysis(
    [os.path.join(SPECPATH, "launch_player.py")],
    pathex=[os.path.join(SPECPATH, "..", "src")],
    datas=[(os.path.join(SPECPATH, "..", "src", "muqdj", "player_app", "fonts"), "muqdj/player_app/fonts")],
    hiddenimports=hidden,
    excludes=[
        "torch", "torchaudio", "torchvision", "transformers", "tokenizers", "safetensors",
        "tkinter", "matplotlib", "IPython", "jupyter", "notebook", "pytest", "PyQt5", "PyQt6",
        "tensorflow", "jax", "sklearn", "pandas", "scipy", "PIL",
        "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtQml",
        "PySide6.QtQuick", "PySide6.QtPdf", "PySide6.Qt3DCore", "PySide6.QtCharts",
    ],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="MuQ-DJ-Player", console=False, icon=None, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="MuQ-DJ-Player", upx=False)
