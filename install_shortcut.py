#!/usr/bin/env python3
"""
Cross-platform Desktop shortcut installer for Data Analyst Studio.
Supports Windows (.lnk), macOS (.app), and Linux (.desktop).
"""

from __future__ import annotations

import shlex
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

APP_NAME = "Data Analyst Studio"
APP_DIR = Path(__file__).resolve().parent
APP_SCRIPT = APP_DIR / "data_analyst_app.py"
ICON_SVG = APP_DIR / "app_icon.svg"


def get_python_executable() -> Path:
    if sys.platform == "win32":
        for rel in (".venv/Scripts/pythonw.exe", ".venv/Scripts/python.exe"):
            p = APP_DIR / rel
            if p.exists():
                return p
    else:
        p = APP_DIR / ".venv/bin/python"
        if p.exists():
            return p
    return Path(sys.executable)


def install_linux() -> None:
    desktop_dir = Path.home() / "Desktop"
    apps_dir = Path.home() / ".local" / "share" / "applications"
    launcher = APP_DIR / "run_app.sh"
    launcher.chmod(launcher.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    entry = f"""[Desktop Entry]
Version=1.0
Type=Application
Name={APP_NAME}
GenericName=Automated CSV Data Analyst
Comment=Upload CSV files for insights, predictions, PDF export, and notebooks
Exec="{launcher}"
Path={APP_DIR}
Icon={ICON_SVG}
Terminal=false
Categories=Development;DataVisualization;
Keywords=csv;data;analyst;jupyter;ml;prediction;pdf;
StartupNotify=true
StartupWMClass={APP_NAME}
"""
    apps_dir.mkdir(parents=True, exist_ok=True)
    app_entry = apps_dir / "data-analyst-studio.desktop"
    app_entry.write_text(entry, encoding="utf-8")
    app_entry.chmod(app_entry.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    if desktop_dir.exists():
        desk_entry = desktop_dir / "DataAnalystStudio.desktop"
        desk_entry.write_text(entry, encoding="utf-8")
        desk_entry.chmod(desk_entry.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        if shutil.which("gio"):
            subprocess.run(["gio", "set", str(desk_entry), "metadata::trusted", "true"], check=False)
        print(f"Installed Desktop shortcut: {desk_entry}")

    if shutil.which("update-desktop-database"):
        subprocess.run(["update-desktop-database", str(apps_dir)], check=False)
    print(f"Installed menu entry: {app_entry}")


def install_macos() -> None:
    desktop_dir = Path.home() / "Desktop"
    app_bundle = desktop_dir / f"{APP_NAME}.app"
    macos_dir = app_bundle / "Contents" / "MacOS"
    macos_dir.mkdir(parents=True, exist_ok=True)

    py = get_python_executable()
    exec_script = macos_dir / "DataAnalystStudio"
    exec_script.write_text(
        f'#!/usr/bin/env bash\nexec {shlex.quote(str(py))} {shlex.quote(str(APP_SCRIPT))} "$@"\n',
        encoding="utf-8",
    )
    exec_script.chmod(exec_script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    escaped_name = xml_escape(APP_NAME)
    plist = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>{escaped_name}</string>
  <key>CFBundleDisplayName</key><string>{escaped_name}</string>
  <key>CFBundleIdentifier</key><string>com.local.data-analyst-studio</string>
  <key>CFBundleVersion</key><string>1.0</string>
  <key>CFBundleExecutable</key><string>DataAnalystStudio</string>
  <key>CFBundlePackageType</key><string>APPL</string>
</dict>
</plist>
"""
    (app_bundle / "Contents" / "Info.plist").write_text(plist, encoding="utf-8")
    print(f"Installed macOS app bundle: {app_bundle}")


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def install_windows() -> None:
    py = get_python_executable()
    icon_ico = APP_DIR / "app_icon.ico"
    lines = [
        "$desktop = [Environment]::GetFolderPath('Desktop')",
        f"$lnkPath = Join-Path $desktop {_ps_quote(f'{APP_NAME}.lnk')}",
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($lnkPath)",
        f"$s.TargetPath = {_ps_quote(str(py))}",
        f"$s.Arguments = {_ps_quote(f'\"{APP_SCRIPT}\"')}",
        f"$s.WorkingDirectory = {_ps_quote(str(APP_DIR))}",
        f"$s.Description = {_ps_quote(APP_NAME)}",
    ]
    if icon_ico.exists():
        lines.append(f"$s.IconLocation = {_ps_quote(str(icon_ico))}")
    lines.extend(["$s.Save()", "Write-Output $lnkPath"])
    ps_script = "; ".join(lines)
    res = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    print(f"Installed Windows shortcut: {res.stdout.strip()}")


def main() -> None:
    if sys.platform == "win32":
        install_windows()
    elif sys.platform == "darwin":
        install_macos()
    else:
        install_linux()


if __name__ == "__main__":
    main()
