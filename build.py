"""Zostaví desktopovú appku cez PyInstaller.

    pip install -r requirements.txt -r requirements-desktop.txt
    python build.py

Výstup v priečinku dist/:
  * Windows: dist/StudijnyPartak.exe        (jeden súbor)
  * macOS:   dist/StudijnyPartak.app        (aplikácia)
  * Linux:   dist/StudijnyPartak/StudijnyPartak

Pozn.: PyInstaller nevie cross-kompilovať – .exe treba zostaviť na Windows,
.app na Macu. Preto to robí GitHub Actions (.github/workflows/build.yml).
"""

import os
import sys

import PyInstaller.__main__

NAME = "StudijnyPartak"
sep = os.pathsep

args = [
    "desktop.py",
    f"--name={NAME}",
    "--noconfirm",
    "--clean",
    f"--add-data=app/static{sep}app/static",
    # uvicorn importuje niektoré časti dynamicky
    "--collect-submodules=uvicorn",
    "--hidden-import=app.main",
    # pywebview + .NET most (pythonnet) musia byť v balíku, inak na cudzom PC
    # spadne na starý Internet Explorer a appka vyzerá rozbito
    "--collect-all=webview",
]
if sys.platform == "win32":
    args += ["--hidden-import=webview.platforms.edgechromium", "--collect-all=clr_loader",
             "--collect-all=pythonnet"]

if "--console" not in sys.argv:
    args.append("--windowed")  # bez čierneho okna terminálu

if sys.platform == "win32":
    args += ["--onefile", "--icon=assets/icon.ico"]
elif sys.platform == "darwin":
    args += ["--icon=assets/icon.png", "--osx-bundle-identifier=sk.bubkovcloud.studijnypartak"]
else:
    args += ["--icon=assets/icon.png"]

PyInstaller.__main__.run(args)
