#!/usr/bin/env python3
"""
Data Analyst Studio
Desktop analytics application that imports CSV datasets, runs automated
EDA/modeling/forecasting via the local analytics service, renders an
interactive report with PDF export/printing, and opens runnable notebooks.
"""

from __future__ import annotations

import csv
import html
import json
import os
import re
import subprocess
import sys
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import requests
from PySide6.QtCore import QMarginsF, Qt, QThread, QUrl, Signal
from PySide6.QtGui import (
    QAction,
    QDesktopServices,
    QDragEnterEvent,
    QDropEvent,
    QFontDatabase,
    QIcon,
    QPageLayout,
    QPageSize,
)
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

try:
    from PySide6.QtPrintSupport import QPrintDialog, QPrinter

    HAS_PRINTSUPPORT = True
except Exception:
    HAS_PRINTSUPPORT = False

try:
    from PySide6.QtWebEngineCore import QWebEngineSettings
    from PySide6.QtWebEngineWidgets import QWebEngineView

    HAS_WEBENGINE = True
except Exception:
    HAS_WEBENGINE = False


APP_NAME = "Data Analyst Studio"
APP_DIR = Path(__file__).resolve().parent
DEFAULT_SERVICE_URL = (
    os.environ.get("DATA_ANALYST_API_URL")
    or os.environ.get("N8N_DATA_ANALYST_WEBHOOK")
    or "http://localhost:5678/webhook/data-analyst-csv"
)


def _resolve_reports_dir() -> Path:
    preferred = APP_DIR / "reports"
    try:
        preferred.mkdir(parents=True, exist_ok=True)
        probe = preferred / ".write_probe"
        probe.write_text("", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return preferred
    except Exception:
        fallback = Path.home() / "DataAnalystStudio" / "reports"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


REPORTS_DIR = _resolve_reports_dir()


def open_with_default_app(target: Path) -> bool:
    """Open a file or folder using the OS default handler (Windows/macOS/Linux)."""
    resolved = target.resolve()
    try:
        if QDesktopServices.openUrl(QUrl.fromLocalFile(str(resolved))):
            return True
    except Exception:
        pass
    try:
        if sys.platform == "win32":
            os.startfile(str(resolved))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(resolved)])
        else:
            subprocess.Popen(["xdg-open", str(resolved)])
        return True
    except Exception:
        try:
            webbrowser.open(resolved.as_uri())
            return True
        except Exception:
            return False


def _cli_python_executable() -> str:
    """Return a console-capable Python executable (avoids pythonw.exe stdout=None on Windows)."""
    if sys.platform == "win32":
        exe = Path(sys.executable)
        if exe.name.lower() == "pythonw.exe":
            candidate = exe.with_name("python.exe")
            if candidate.exists():
                return str(candidate)
    return sys.executable


def _is_inside_reports_dir(path: Path) -> bool:
    try:
        return path.resolve().is_relative_to(REPORTS_DIR.resolve())
    except Exception:
        return False


def _subprocess_no_window_kwargs() -> dict[str, Any]:
    if sys.platform == "win32":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    return {}


def _subprocess_detached_kwargs() -> dict[str, Any]:
    if sys.platform == "win32":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        return {"creationflags": flags}
    return {"start_new_session": True}


def sanitize_slug(name: str) -> str:
    stem = Path(name).stem
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", stem).strip("_")
    return slug or "dataset"


def inspect_csv(file_path: Path) -> tuple[list[str], int]:
    """Quick local header and row count preview."""
    headers: list[str] = []
    row_count = 0
    try:
        with open(file_path, "r", encoding="utf-8-sig", errors="replace", newline="") as f:
            sample = f.read(4096)
            f.seek(0)
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
            except Exception:
                dialect = csv.excel
            reader = csv.reader(f, dialect)
            first = next(reader, None)
            if first:
                headers = [h.strip() for h in first if h is not None]
            for _ in reader:
                row_count += 1
    except Exception:
        pass
    return headers, row_count


def format_model_score(modeling: dict[str, Any]) -> str:
    if modeling.get("status") != "trained":
        return "—"
    if modeling.get("taskType") == "regression":
        r2 = modeling.get("testR2")
        return f"R² {r2}" if r2 is not None else "—"
    if modeling.get("taskType") == "classification":
        acc = modeling.get("accuracy")
        return f"{round(acc * 100, 1)}%" if acc is not None else "—"
    return "—"


def format_report_time(iso_str: str, fallback_path: Path) -> str:
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00")).astimezone()
        return dt.strftime("%b %d, %H:%M")
    except Exception:
        try:
            return datetime.fromtimestamp(fallback_path.stat().st_mtime).strftime("%b %d, %H:%M")
        except Exception:
            return ""


def notebook_to_preview_html(nb: dict[str, Any], nb_path: Path) -> str:
    """Clean light preview of notebook cells."""
    parts = [
        """<!DOCTYPE html><html><head><meta charset="utf-8"><style>
        body{background:#f4f6fb;color:#1e293b;font-family:'Segoe UI',Inter,system-ui,sans-serif;margin:0;padding:18px;line-height:1.55;}
        .hdr{background:#ffffff;border:1px solid #e2e8f0;border-radius:10px;padding:11px 16px;margin-bottom:16px;font-size:13px;color:#0f172a;}
        .hdr code{color:#4f46e5;background:#eef2ff;padding:2px 6px;border-radius:5px;font-size:12px;}
        .cell{margin-bottom:12px;border-radius:10px;border:1px solid #e2e8f0;overflow:hidden;background:#ffffff;}
        .md{background:#ffffff;padding:12px 16px;border-left:3.5px solid #4f46e5;font-size:13px;color:#334155;}
        .code-lbl{background:#f1f5f9;color:#475569;font-size:11px;font-weight:600;padding:5px 12px;font-family:monospace;border-bottom:1px solid #e2e8f0;}
        pre{background:#f8fafc;color:#0f172a;margin:0;padding:12px;overflow-x:auto;font-family:'JetBrains Mono',Menlo,monospace;font-size:12px;}
        </style></head><body>""",
        f'<div class="hdr"><strong>{html.escape(nb_path.name)}</strong> · Saved in <code>reports/</code></div>',
    ]
    code_idx = 1
    for cell in nb.get("cells", []):
        ctype = cell.get("cell_type", "")
        src = "".join(cell.get("source", []))
        if ctype == "markdown":
            rendered = html.escape(src).replace("\n", "<br>")
            parts.append(f'<div class="cell md">{rendered}</div>')
        elif ctype == "code":
            parts.append(
                f'<div class="cell"><div class="code-lbl">Cell {code_idx}</div><pre>{html.escape(src)}</pre></div>'
            )
            code_idx += 1
    parts.append("</body></html>")
    return "".join(parts)


class AnalysisWorker(QThread):
    progress = Signal(str)
    succeeded = Signal(dict)
    failed = Signal(str)

    def __init__(self, csv_path: Path, service_url: str, forecast_periods: int = 6) -> None:
        super().__init__()
        self.csv_path = csv_path
        self.service_url = service_url.strip()
        self.forecast_periods = forecast_periods

    def run(self) -> None:
        try:
            self.progress.emit(f"Analyzing {self.csv_path.name}...")
            form_data = {
                "fileName": self.csv_path.name,
                "sourceFilePath": str(self.csv_path),
                "forecastPeriods": str(self.forecast_periods),
            }
            with open(self.csv_path, "rb") as fp:
                files = {"data": (self.csv_path.name, fp, "text/csv")}
                resp = requests.post(self.service_url, files=files, data=form_data, timeout=180)

            if resp.status_code >= 400:
                try:
                    err_json = resp.json()
                    msg = err_json.get("message") or err_json.get("error") or resp.text
                except Exception:
                    msg = resp.text[:400]
                self.failed.emit(str(msg))
                return

            payload = resp.json()
            if isinstance(payload, list) and payload:
                payload = payload[0]
            if not isinstance(payload, dict) or not payload.get("ok"):
                msg = payload.get("message", "Unexpected response from analytics service.") if isinstance(payload, dict) else "Unexpected response from analytics service."
                self.failed.emit(str(msg))
                return

            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            slug = sanitize_slug(self.csv_path.name)
            html_path = REPORTS_DIR / f"{slug}_{ts}_report.html"
            nb_path = REPORTS_DIR / f"{slug}_{ts}_analysis.ipynb"
            meta_path = REPORTS_DIR / f"{slug}_{ts}_summary.json"

            html_report = payload.get("htmlReport", "")
            nb_json = payload.get("notebookJson", {})
            if isinstance(nb_json, dict) and isinstance(nb_json.get("cells"), list):
                for idx, cell in enumerate(nb_json["cells"], start=1):
                    if isinstance(cell, dict) and not cell.get("id"):
                        cell["id"] = f"cell-{idx:02d}"

            html_path.write_text(html_report, encoding="utf-8")
            nb_path.write_text(json.dumps(nb_json, indent=2, ensure_ascii=False), encoding="utf-8")

            summary_bundle = {k: v for k, v in payload.items() if k not in ("htmlReport", "notebookJson")}
            summary_bundle["_htmlPath"] = str(html_path)
            summary_bundle["_notebookPath"] = str(nb_path)
            summary_bundle["_sourceCsv"] = str(self.csv_path)
            meta_path.write_text(json.dumps(summary_bundle, indent=2, ensure_ascii=False), encoding="utf-8")

            payload["_htmlPath"] = str(html_path)
            payload["_notebookPath"] = str(nb_path)
            payload["_metaPath"] = str(meta_path)
            self.succeeded.emit(payload)

        except requests.exceptions.ConnectionError:
            self.failed.emit(
                "Analytics service is not reachable.\n\n"
                "Ensure the local background service is running on port 5678 and try again."
            )
        except requests.exceptions.Timeout:
            self.failed.emit("Analysis timed out. Try a smaller CSV file.")
        except Exception as exc:
            self.failed.emit(str(exc))


class NotebookExecuteWorker(QThread):
    progress = Signal(str)
    finished_exec = Signal(bool, str)

    def __init__(self, nb_path: Path) -> None:
        super().__init__()
        self.nb_path = nb_path

    def run(self) -> None:
        try:
            self.progress.emit(f"Running {self.nb_path.name}...")
            cmd = [
                _cli_python_executable(),
                "-m",
                "jupyter",
                "nbconvert",
                "--to",
                "notebook",
                "--execute",
                "--inplace",
                "--ExecutePreprocessor.timeout=120",
                str(self.nb_path),
            ]
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=180,
                **_subprocess_no_window_kwargs(),
            )
            if proc.returncode == 0:
                self.finished_exec.emit(True, str(self.nb_path))
            else:
                self.finished_exec.emit(False, (proc.stderr or proc.stdout)[-500:])
        except Exception as exc:
            self.finished_exec.emit(False, str(exc))


LIGHT_QSS = """
QMainWindow, QWidget {
    background-color: #f4f6fb;
    color: #0f172a;
    font-family: 'Segoe UI', 'SF Pro Text', 'Inter', 'Helvetica Neue', Arial, sans-serif;
    font-size: 13px;
}
QFrame#sidebar {
    background-color: #ffffff;
    border-right: 1px solid #e2e8f0;
}
QFrame#card {
    background-color: #ffffff;
    border: 1px solid #e2e8f0;
    border-radius: 12px;
}
QFrame#dropzone {
    background-color: #eef2ff;
    border: 1.5px dashed #6366f1;
    border-radius: 12px;
}
QLabel {
    background-color: transparent;
    border: none;
}
QLabel#appTitle {
    font-size: 18px;
    font-weight: 800;
    color: #4f46e5;
    letter-spacing: -0.3px;
}
QLabel#sectionHdr {
    font-size: 10.5px;
    font-weight: 700;
    color: #64748b;
    letter-spacing: 1px;
}
QLabel#muted {
    color: #64748b;
    font-size: 12px;
}
QPushButton {
    background-color: #ffffff;
    color: #334155;
    border: 1px solid #cbd5e1;
    border-radius: 9px;
    padding: 8px 12px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #f1f5f9;
    border-color: #94a3b8;
    color: #0f172a;
}
QPushButton:disabled {
    color: #94a3b8;
    background-color: #f8fafc;
    border-color: #e2e8f0;
}
QPushButton#primaryBtn {
    background-color: #4f46e5;
    border: 1px solid #4338ca;
    color: #ffffff;
    font-weight: 700;
    padding: 11px 14px;
}
QPushButton#primaryBtn:hover {
    background-color: #4338ca;
}
QPushButton#primaryBtn:disabled {
    background-color: #e2e8f0;
    border-color: #cbd5e1;
    color: #94a3b8;
}
QPushButton#accentBtn {
    background-color: #0d9488;
    border: 1px solid #0f766e;
    color: #ffffff;
    font-weight: 700;
}
QPushButton#accentBtn:hover {
    background-color: #0f766e;
}
QPushButton#accentBtn:disabled {
    background-color: #f1f5f9;
    border-color: #e2e8f0;
    color: #94a3b8;
}
QListWidget, QPlainTextEdit {
    background-color: #f8fafc;
    color: #1e293b;
    border: 1px solid #e2e8f0;
    border-radius: 9px;
    padding: 4px;
}
QPlainTextEdit {
    font-family: 'Cascadia Mono', 'SF Mono', 'Menlo', 'Consolas', 'DejaVu Sans Mono', monospace;
    font-size: 12px;
}
QListWidget::item {
    padding: 7px 9px;
    border-radius: 7px;
    color: #334155;
}
QListWidget::item:selected {
    background-color: #eef2ff;
    color: #4338ca;
    font-weight: 600;
}
QListWidget::item:hover {
    background-color: #f1f5f9;
}
QTabWidget::pane {
    border: 1px solid #e2e8f0;
    background-color: #ffffff;
    border-radius: 10px;
}
QTabBar::tab {
    background-color: transparent;
    color: #64748b;
    padding: 9px 18px;
    margin-right: 4px;
    font-weight: 600;
    border-bottom: 2px solid transparent;
}
QTabBar::tab:hover {
    color: #334155;
    background-color: #eef2ff;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
}
QTabBar::tab:selected {
    color: #4f46e5;
    border-bottom: 2.5px solid #4f46e5;
    background-color: #ffffff;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
}
QProgressBar {
    background-color: #e2e8f0;
    border: none;
    border-radius: 4px;
    height: 7px;
    text-align: center;
}
QProgressBar::chunk {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #4f46e5, stop:1 #0d9488);
    border-radius: 4px;
}
QScrollBar:vertical {
    background: transparent;
    width: 8px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: #cbd5e1;
    border-radius: 4px;
    min-height: 24px;
}
QScrollBar::handle:vertical:hover {
    background: #94a3b8;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QScrollBar:horizontal {
    background: transparent;
    height: 8px;
    margin: 2px;
}
QScrollBar::handle:horizontal {
    background: #cbd5e1;
    border-radius: 4px;
    min-width: 24px;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}
QMenuBar {
    background-color: #ffffff;
    color: #334155;
    border-bottom: 1px solid #e2e8f0;
}
QMenuBar::item:selected {
    background-color: #eef2ff;
    color: #4f46e5;
}
QMenu {
    background-color: #ffffff;
    color: #1e293b;
    border: 1px solid #e2e8f0;
}
QMenu::item:selected {
    background-color: #eef2ff;
    color: #4338ca;
}
QSplitter::handle {
    background-color: #e2e8f0;
    width: 1px;
}
"""


class DataAnalystWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1380, 860)
        self.setAcceptDrops(True)

        self.selected_csv: Optional[Path] = None
        self.current_html_path: Optional[Path] = None
        self.current_nb_path: Optional[Path] = None
        self.current_payload: Optional[dict[str, Any]] = None
        self.worker: Optional[AnalysisWorker] = None
        self.nb_worker: Optional[NotebookExecuteWorker] = None
        self.jupyter_proc: Optional[subprocess.Popen] = None
        self._active_printer: Any = None
        self._print_job_active = False

        self._build_ui()
        self._load_history()
        self._show_welcome_page()
        self._log("Application started.")

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter)

        # ---- LEFT SIDEBAR ----
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setMinimumWidth(300)
        sidebar.setMaximumWidth(360)
        sb_layout = QVBoxLayout(sidebar)
        sb_layout.setContentsMargins(16, 18, 16, 16)
        sb_layout.setSpacing(12)

        title = QLabel(APP_NAME)
        title.setObjectName("appTitle")
        sb_layout.addWidget(title)

        # Dropzone
        dz = QFrame()
        dz.setObjectName("dropzone")
        dz_layout = QVBoxLayout(dz)
        dz_layout.setContentsMargins(14, 16, 14, 16)
        dz_layout.setSpacing(10)

        dz_lbl = QLabel("Drop CSV here")
        dz_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        dz_lbl.setStyleSheet("color:#3730a3;font-weight:600;font-size:12.5px;")
        dz_layout.addWidget(dz_lbl)

        self.add_btn = QPushButton("+ Add CSV File")
        self.add_btn.setObjectName("primaryBtn")
        self.add_btn.clicked.connect(self.choose_csv_file)
        dz_layout.addWidget(self.add_btn)

        self.file_info_lbl = QLabel("")
        self.file_info_lbl.setObjectName("muted")
        self.file_info_lbl.setWordWrap(True)
        self.file_info_lbl.setVisible(False)
        dz_layout.addWidget(self.file_info_lbl)
        sb_layout.addWidget(dz)

        self.run_btn = QPushButton("Analyze")
        self.run_btn.setEnabled(False)
        self.run_btn.clicked.connect(self.run_analysis)
        sb_layout.addWidget(self.run_btn)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        sb_layout.addWidget(self.progress_bar)

        self.status_lbl = QLabel("Ready")
        self.status_lbl.setObjectName("muted")
        self.status_lbl.setWordWrap(True)
        sb_layout.addWidget(self.status_lbl)

        sb_layout.addSpacing(4)
        out_hdr = QLabel("EXPORT")
        out_hdr.setObjectName("sectionHdr")
        sb_layout.addWidget(out_hdr)

        self.jupyter_btn = QPushButton("Open Notebook")
        self.jupyter_btn.setObjectName("accentBtn")
        self.jupyter_btn.setEnabled(False)
        self.jupyter_btn.clicked.connect(self.open_in_jupyter)
        sb_layout.addWidget(self.jupyter_btn)

        row_btns = QHBoxLayout()
        row_btns.setSpacing(8)
        self.browser_html_btn = QPushButton("Browser View")
        self.browser_html_btn.setEnabled(False)
        self.browser_html_btn.clicked.connect(self.open_html_in_browser)
        self.pdf_btn = QPushButton("PDF / Print")
        self.pdf_btn.setEnabled(False)
        self.pdf_btn.clicked.connect(self.print_or_save_pdf)
        row_btns.addWidget(self.browser_html_btn)
        row_btns.addWidget(self.pdf_btn)
        sb_layout.addLayout(row_btns)

        row_btns2 = QHBoxLayout()
        row_btns2.setSpacing(8)
        self.exec_nb_btn = QPushButton("Run Notebook")
        self.exec_nb_btn.setEnabled(False)
        self.exec_nb_btn.clicked.connect(self.execute_and_open_jupyter)
        self.folder_btn = QPushButton("Reports Folder")
        self.folder_btn.clicked.connect(self.open_reports_folder)
        row_btns2.addWidget(self.exec_nb_btn)
        row_btns2.addWidget(self.folder_btn)
        sb_layout.addLayout(row_btns2)

        sb_layout.addSpacing(4)
        hist_hdr_row = QHBoxLayout()
        hist_hdr = QLabel("HISTORY")
        hist_hdr.setObjectName("sectionHdr")
        hist_hdr_row.addWidget(hist_hdr, 1)
        self.clear_hist_btn = QPushButton("Clear All")
        self.clear_hist_btn.setStyleSheet(
            "QPushButton { padding: 3px 9px; font-size: 11px; color: #e11d48; background: transparent; border: 1px solid #fecdd3; border-radius: 6px; }"
            "QPushButton:hover { background: #fff1f2; border-color: #fb7185; color: #be123c; }"
            "QPushButton:disabled { color: #94a3b8; border-color: #e2e8f0; background: transparent; }"
        )
        self.clear_hist_btn.setEnabled(False)
        self.clear_hist_btn.clicked.connect(self._confirm_clear_history)
        hist_hdr_row.addWidget(self.clear_hist_btn)
        sb_layout.addLayout(hist_hdr_row)

        self.history_list = QListWidget()
        self.history_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.history_list.customContextMenuRequested.connect(self._on_history_context_menu)
        self.history_list.itemClicked.connect(self._on_history_clicked)
        self.history_list.itemSelectionChanged.connect(self._update_history_buttons)
        del_act = QAction(self.history_list)
        del_act.setShortcut(Qt.Key.Key_Delete)
        del_act.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        del_act.triggered.connect(self._delete_selected_history)
        self.history_list.addAction(del_act)
        sb_layout.addWidget(self.history_list, 1)

        self.del_hist_btn = QPushButton("Delete Selected")
        self.del_hist_btn.setStyleSheet(
            "QPushButton { padding: 6px 10px; font-size: 12px; color: #e11d48; background: #ffffff; border: 1px solid #fecdd3; border-radius: 8px; }"
            "QPushButton:hover { background: #fff1f2; border-color: #fb7185; color: #be123c; }"
            "QPushButton:disabled { color: #94a3b8; border-color: #e2e8f0; background: #f8fafc; }"
        )
        self.del_hist_btn.setEnabled(False)
        self.del_hist_btn.clicked.connect(self._delete_selected_history)
        sb_layout.addWidget(self.del_hist_btn)

        splitter.addWidget(sidebar)

        # ---- MAIN WORKSPACE ----
        right = QWidget()
        r_layout = QVBoxLayout(right)
        r_layout.setContentsMargins(10, 10, 10, 10)

        self.tabs = QTabWidget()
        r_layout.addWidget(self.tabs)

        # Tab 1: Report
        if HAS_WEBENGINE:
            self.web_view = QWebEngineView()
            settings = self.web_view.settings()
            settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)
            settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
            self.web_view.page().printRequested.connect(self.print_or_save_pdf)
            self.web_view.page().pdfPrintingFinished.connect(self._on_pdf_finished)
            self.web_view.printFinished.connect(self._on_print_finished)
            self.web_view.loadFinished.connect(self._apply_report_light_theme)
        else:
            self.web_view = QTextBrowser()
            self.web_view.setOpenExternalLinks(True)
        self.tabs.addTab(self.web_view, "Report")

        # Tab 2: Insights
        self.insights_scroll = QScrollArea()
        self.insights_scroll.setWidgetResizable(True)
        self.insights_container = QWidget()
        self.insights_layout = QVBoxLayout(self.insights_container)
        self.insights_layout.setContentsMargins(18, 18, 18, 18)
        self.insights_layout.setSpacing(12)
        placeholder = QLabel("Add a CSV file to generate insights and predictions.")
        placeholder.setObjectName("muted")
        self.insights_layout.addWidget(placeholder)
        self.insights_layout.addStretch(1)
        self.insights_scroll.setWidget(self.insights_container)
        self.tabs.addTab(self.insights_scroll, "Insights")

        # Tab 3: Notebook
        nb_tab = QWidget()
        nb_layout = QVBoxLayout(nb_tab)
        nb_layout.setContentsMargins(10, 10, 10, 10)
        nb_top = QHBoxLayout()
        self.nb_path_lbl = QLabel("No notebook generated yet.")
        self.nb_path_lbl.setObjectName("muted")
        self.nb_open_inline_btn = QPushButton("Open in Jupyter")
        self.nb_open_inline_btn.setObjectName("accentBtn")
        self.nb_open_inline_btn.setEnabled(False)
        self.nb_open_inline_btn.clicked.connect(self.open_in_jupyter)
        nb_top.addWidget(self.nb_path_lbl, 1)
        nb_top.addWidget(self.nb_open_inline_btn)
        nb_layout.addLayout(nb_top)
        if HAS_WEBENGINE:
            self.nb_preview = QWebEngineView()
        else:
            self.nb_preview = QTextBrowser()
        nb_layout.addWidget(self.nb_preview, 1)
        self.tabs.addTab(nb_tab, "Notebook")

        # Tab 4: Logs
        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        fixed_font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        fixed_font.setPointSize(10)
        self.log_box.setFont(fixed_font)
        self.tabs.addTab(self.log_box, "Logs")

        splitter.addWidget(right)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)

        # Keyboard shortcuts without a visible File menu bar
        self.menuBar().setVisible(False)
        act_add = QAction(self)
        act_add.setShortcut("Ctrl+O")
        act_add.triggered.connect(self.choose_csv_file)
        act_pdf = QAction(self)
        act_pdf.setShortcut("Ctrl+P")
        act_pdf.triggered.connect(self.print_or_save_pdf)
        act_quit = QAction(self)
        act_quit.setShortcut("Ctrl+Q")
        act_quit.triggered.connect(self.close)
        self.addAction(act_add)
        self.addAction(act_pdf)
        self.addAction(act_quit)

    def _set_busy(self, busy: bool) -> None:
        has_report = bool(self.current_html_path and self.current_html_path.exists())
        has_nb = bool(self.current_nb_path and self.current_nb_path.exists())
        self.add_btn.setEnabled(not busy)
        self.run_btn.setEnabled((not busy) and bool(self.selected_csv))
        self.history_list.setEnabled(not busy)
        self.del_hist_btn.setEnabled((not busy) and self.history_list.currentItem() is not None)
        self.clear_hist_btn.setEnabled((not busy) and self.history_list.count() > 0)
        self.browser_html_btn.setEnabled((not busy) and has_report)
        self.pdf_btn.setEnabled((not busy) and has_report)
        self.jupyter_btn.setEnabled((not busy) and has_nb)
        self.exec_nb_btn.setEnabled((not busy) and has_nb)
        self.nb_open_inline_btn.setEnabled((not busy) and has_nb)
        self.progress_bar.setRange(0, 0 if busy else 1)
        if not busy:
            self.progress_bar.setValue(1 if has_report else 0)

    # ---- Drag & Drop ----
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        for url in event.mimeData().urls():
            path = Path(url.toLocalFile())
            if path.suffix.lower() == ".csv" and path.exists():
                self.set_csv_file(path)
                event.acceptProposedAction()
                return
        QMessageBox.information(self, "Unsupported File", "Please drop a valid .csv file.")

    # ---- File Selection ----
    def choose_csv_file(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Select CSV File",
            str(APP_DIR),
            "CSV Files (*.csv);;All Files (*)",
        )
        if file_path:
            self.set_csv_file(Path(file_path))

    def set_csv_file(self, path: Path) -> None:
        if not path.exists():
            QMessageBox.warning(self, "File Not Found", f"Could not find:\n{path}")
            return
        if path.suffix.lower() != ".csv":
            QMessageBox.warning(self, "Unsupported File", "Only CSV (.csv) files are supported.")
            return

        self.selected_csv = path
        size_kb = path.stat().st_size / 1024
        headers, rows = inspect_csv(path)
        self.file_info_lbl.setText(
            f"<b>{html.escape(path.name)}</b><br>"
            f"{rows:,} rows · {len(headers)} cols · {size_kb:,.1f} KB"
        )
        self.file_info_lbl.setVisible(True)
        self.run_btn.setEnabled(True)
        self._log(f"Loaded {path.name} ({rows:,} rows, {len(headers)} cols, {size_kb:.1f} KB)")
        self.run_analysis()

    # ---- Analysis Execution ----
    def run_analysis(self) -> None:
        if not self.selected_csv or not self.selected_csv.exists():
            QMessageBox.warning(self, "No File Selected", "Please add a CSV file first.")
            return
        if self.worker and self.worker.isRunning():
            return

        self._set_busy(True)
        self.status_lbl.setText(f"Analyzing {self.selected_csv.name}...")
        self._log(f"Starting analysis: {self.selected_csv.name}")

        self.worker = AnalysisWorker(self.selected_csv, DEFAULT_SERVICE_URL, forecast_periods=6)
        self.worker.progress.connect(self._on_progress)
        self.worker.succeeded.connect(self._on_success)
        self.worker.failed.connect(self._on_failure)
        self.worker.start()

    def _on_progress(self, msg: str) -> None:
        self.status_lbl.setText(msg)
        self._log(msg)

    def _on_success(self, payload: dict[str, Any]) -> None:
        self.current_payload = payload
        self.current_html_path = Path(payload["_htmlPath"])
        self.current_nb_path = Path(payload["_notebookPath"])

        self._render_html_file(self.current_html_path)
        self._render_insights(payload)

        nb_json = payload.get("notebookJson", {})
        if nb_json:
            self._render_nb_preview(nb_json, self.current_nb_path)
        self.nb_path_lbl.setText(self.current_nb_path.name)

        summary = payload.get("summary", {})
        score_txt = format_model_score(payload.get("modeling", {}))
        self.status_lbl.setText(
            f"{summary.get('rows', 0):,} rows · Quality {summary.get('qualityScore', '-')}/100 · {score_txt}"
        )
        self._log(f"Saved report: {self.current_html_path.name}")
        self._set_busy(False)
        self._load_history()
        self.tabs.setCurrentIndex(0)

    def _on_failure(self, err_msg: str) -> None:
        self._set_busy(False)
        self.progress_bar.setValue(0)
        self.status_lbl.setText("Analysis failed")
        self._log(f"ERROR: {err_msg}")
        QMessageBox.critical(self, "Analysis Error", err_msg)

    # ---- Rendering ----
    def _show_welcome_page(self) -> None:
        welcome = """<!DOCTYPE html><html><head><meta charset="utf-8"><style>
        body{background:#f4f6fb;color:#0f172a;font-family:'Segoe UI',Inter,system-ui,sans-serif;display:flex;align-items:center;justify-content:center;min-height:92vh;margin:0;padding:24px;}
        .box{max-width:700px;width:100%;background:#ffffff;border:1px solid #e2e8f0;border-radius:18px;padding:40px 36px;text-align:center;box-shadow:0 8px 30px rgba(15,23,42,0.06);}
        h1{margin:0 0 8px;color:#4f46e5;font-size:28px;letter-spacing:-0.4px;}
        p{color:#64748b;font-size:14.5px;margin:0 0 30px;}
        .grid{display:grid;grid-template-columns:repeat(3,1fr);gap:14px;text-align:left;}
        .step{background:#f8fafc;border:1px solid #e2e8f0;border-radius:12px;padding:18px;}
        .num{display:inline-block;background:#eef2ff;color:#4f46e5;border:1px solid #c7d2fe;font-size:11px;font-weight:800;width:24px;height:24px;line-height:22px;text-align:center;border-radius:999px;margin-bottom:10px;}
        .step h3{margin:0 0 4px;font-size:13.5px;color:#0f172a;}
        .step p{margin:0;font-size:12px;color:#64748b;line-height:1.5;}
        </style></head><body><div class="box">
        <h1>Data Analyst Studio</h1>
        <p>Automated insights, predictions, forecasting, and interactive reports from any CSV.</p>
        <div class="grid">
          <div class="step"><span class="num">1</span><h3>Add CSV</h3><p>Click <b>+ Add CSV File</b> or drag and drop a dataset into the window.</p></div>
          <div class="step"><span class="num">2</span><h3>Explore</h3><p>Inspect data quality, correlations, segments, anomalies, and live predictions.</p></div>
          <div class="step"><span class="num">3</span><h3>Export</h3><p>Save a clean A4 PDF report, print directly, or open the runnable notebook.</p></div>
        </div>
        </div></body></html>"""
        self.web_view.setHtml(welcome)

    def _apply_report_light_theme(self, ok: bool) -> None:
        if not ok or not HAS_WEBENGINE or not self.current_html_path:
            return
        js = """(() => {
  if (!document.querySelector('nav.tabs')) return false;
  document.body.classList.add('light');
  let st = document.getElementById('__das_theme_polish');
    if (!st) {
      st = document.createElement('style');
      st.id = '__das_theme_polish';
      st.textContent = `
        body.light { --bg:#f4f6fb; --panel:#ffffff; --panel-2:#f1f5f9; --text:#0f172a; --muted:#64748b; --border:#e2e8f0; --accent:#4f46e5; --accent2:#0d9488; }
        body.light header { background: linear-gradient(120deg, #4338ca, #0f766e); }
        body.light .kpi, body.light .card, body.light .insight-card { box-shadow: 0 2px 10px rgba(15,23,42,0.04); }
      `;
      document.head.appendChild(st);
    }
  return true;
})()"""
        self.web_view.page().runJavaScript(js)

    def _render_html_file(self, html_path: Path) -> None:
        if HAS_WEBENGINE:
            self.web_view.load(QUrl.fromLocalFile(str(html_path.resolve())))
        else:
            self.web_view.setHtml(html_path.read_text(encoding="utf-8", errors="replace"))

    def _render_nb_preview(self, nb_json: dict[str, Any], nb_path: Path) -> None:
        self.nb_preview.setHtml(notebook_to_preview_html(nb_json, nb_path))

    def _render_insights(self, payload: dict[str, Any]) -> None:
        while self.insights_layout.count():
            item = self.insights_layout.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        summary = payload.get("summary", {})
        modeling = payload.get("modeling", {})
        forecast = payload.get("forecast")
        insights = payload.get("insights", [])

        kpi_frame = QFrame()
        kpi_frame.setObjectName("card")
        kg = QGridLayout(kpi_frame)
        kg.setContentsMargins(18, 14, 18, 14)

        kpis = [
            ("Rows", f"{summary.get('rows', 0):,}"),
            ("Columns", str(summary.get("columns", 0))),
            ("Quality", f"{summary.get('qualityScore', '-')}/100"),
            ("Missing", f"{summary.get('missingRatePct', 0)}%"),
            ("Model", format_model_score(modeling)),
            (
                "Forecast",
                f"{forecast.get('projectedChangePct', 0):+.1f}%"
                if forecast and forecast.get("projectedChangePct") is not None
                else "—",
            ),
        ]
        for idx, (lbl, val) in enumerate(kpis):
            l_title = QLabel(lbl.upper())
            l_title.setObjectName("sectionHdr")
            l_val = QLabel(val)
            l_val.setStyleSheet("font-size:20px;font-weight:800;color:#4f46e5;")
            kg.addWidget(l_title, 0, idx)
            kg.addWidget(l_val, 1, idx)
        self.insights_layout.addWidget(kpi_frame)

        hdr = QLabel("KEY INSIGHTS")
        hdr.setObjectName("sectionHdr")
        self.insights_layout.addWidget(hdr)

        sev_colors = {"high": "#e11d48", "medium": "#d97706", "low": "#0284c7", "info": "#0d9488"}
        for ins in insights:
            card = QFrame()
            card.setObjectName("card")
            color = sev_colors.get(ins.get("severity", "info"), "#4f46e5")
            card.setStyleSheet(
                f"QFrame#card {{ background:#ffffff; border:1px solid #e2e8f0; border-left:3.5px solid {color}; border-radius:10px; }}"
            )
            cl = QVBoxLayout(card)
            cl.setContentsMargins(14, 12, 14, 12)
            cl.setSpacing(4)
            meta = QLabel(ins.get("category", "Insight").upper())
            meta.setStyleSheet(f"color:{color};font-size:10.5px;font-weight:700;letter-spacing:0.6px;")
            t = QLabel(ins.get("title", ""))
            t.setWordWrap(True)
            t.setStyleSheet("font-size:14px;font-weight:700;color:#0f172a;")
            d = QLabel(ins.get("detail", ""))
            d.setWordWrap(True)
            d.setStyleSheet("font-size:12.5px;color:#475569;")
            cl.addWidget(meta)
            cl.addWidget(t)
            cl.addWidget(d)
            self.insights_layout.addWidget(card)

        self.insights_layout.addStretch(1)

    # ---- History ----
    def _load_history(self) -> None:
        self.history_list.clear()
        summaries = sorted(REPORTS_DIR.glob("*_summary.json"), reverse=True)
        for p in summaries[:30]:
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                fname = data.get("fileName", p.stem)
                when = format_report_time(str(data.get("analyzedAt", "")), p)
                score = format_model_score(data.get("modeling", {}))
                label = f"{fname}\n{when} · {score}" if when else f"{fname} · {score}"
                item = QListWidgetItem(label)
                item.setData(Qt.ItemDataRole.UserRole, str(p))
                self.history_list.addItem(item)
            except Exception:
                continue
        self._update_history_buttons()

    def _update_history_buttons(self) -> None:
        enabled = self.history_list.isEnabled()
        self.del_hist_btn.setEnabled(enabled and self.history_list.currentItem() is not None)
        self.clear_hist_btn.setEnabled(enabled and self.history_list.count() > 0)

    def _reset_workspace(self) -> None:
        self.current_html_path = None
        self.current_nb_path = None
        self.current_payload = None
        self._show_welcome_page()
        self.nb_preview.setHtml("")
        self.nb_path_lbl.setText("No notebook generated yet.")
        while self.insights_layout.count():
            child = self.insights_layout.takeAt(0)
            w = child.widget()
            if w:
                w.deleteLater()
        placeholder = QLabel("Add a CSV file to generate insights and predictions.")
        placeholder.setObjectName("muted")
        self.insights_layout.addWidget(placeholder)
        self.insights_layout.addStretch(1)
        self.status_lbl.setText("Ready")

    def _delete_selected_history(self) -> None:
        item = self.history_list.currentItem()
        if not item:
            return
        meta_path = Path(item.data(Qt.ItemDataRole.UserRole))
        self._delete_history_report(meta_path)

    def _confirm_clear_history(self) -> None:
        count = self.history_list.count()
        if count == 0:
            return
        ans = QMessageBox.question(
            self,
            "Clear History",
            f"Delete all saved reports ({count}) from history?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        self._clear_all_history()

    def _clear_all_history(self) -> None:
        deleted = 0
        for p in list(REPORTS_DIR.glob("*_summary.json")):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                for key in ("_htmlPath", "_notebookPath"):
                    raw = data.get(key)
                    if not raw:
                        continue
                    target = Path(raw)
                    if target.exists() and _is_inside_reports_dir(target):
                        target.unlink(missing_ok=True)
                p.unlink(missing_ok=True)
                deleted += 1
            except Exception:
                continue
        self._reset_workspace()
        self._load_history()
        self._set_busy(False)
        self._log(f"Cleared {deleted} report(s) from history.")

    def _on_history_clicked(self, item: QListWidgetItem) -> None:
        meta_path = Path(item.data(Qt.ItemDataRole.UserRole))
        if not meta_path.exists():
            return
        try:
            data = json.loads(meta_path.read_text(encoding="utf-8"))
            hp = Path(data.get("_htmlPath", ""))
            np_ = Path(data.get("_notebookPath", ""))
            self.current_html_path = hp if hp.exists() else None
            self.current_nb_path = np_ if np_.exists() else None
            if self.current_html_path:
                self._render_html_file(self.current_html_path)
            if self.current_nb_path:
                nb_json = json.loads(self.current_nb_path.read_text(encoding="utf-8"))
                self._render_nb_preview(nb_json, self.current_nb_path)
                self.nb_path_lbl.setText(self.current_nb_path.name)
            else:
                self.nb_path_lbl.setText("No notebook generated yet.")
            self.current_payload = data
            self._render_insights(data)
            summary = data.get("summary", {})
            self.status_lbl.setText(
                f"{summary.get('rows', 0):,} rows · Quality {summary.get('qualityScore', '-')}/100 · {format_model_score(data.get('modeling', {}))}"
            )
            self._set_busy(False)
            self.tabs.setCurrentIndex(0)
            self._log(f"Opened {meta_path.name}")
        except Exception as exc:
            self._log(f"Failed to load history item: {exc}")

    def _on_history_context_menu(self, pos: Any) -> None:
        item = self.history_list.itemAt(pos)
        if not item:
            return
        menu = QMenu(self)
        act_del = menu.addAction("Delete Report")
        if menu.exec(self.history_list.mapToGlobal(pos)) == act_del:
            meta_path = Path(item.data(Qt.ItemDataRole.UserRole))
            self._delete_history_report(meta_path)

    def _delete_history_report(self, meta_path: Path) -> None:
        try:
            data = json.loads(meta_path.read_text(encoding="utf-8"))
            for key in ("_htmlPath", "_notebookPath"):
                raw = data.get(key)
                if not raw:
                    continue
                p = Path(raw)
                if p.exists() and _is_inside_reports_dir(p):
                    p.unlink(missing_ok=True)
            meta_path.unlink(missing_ok=True)
            if (self.current_html_path and not self.current_html_path.exists()) or (
                self.current_nb_path and not self.current_nb_path.exists()
            ):
                self._reset_workspace()
            self._load_history()
            self._set_busy(False)
            self._log(f"Deleted report: {meta_path.name}")
        except Exception as exc:
            QMessageBox.warning(self, "Delete Failed", str(exc))

    # ---- Print / PDF ----
    @staticmethod
    def _print_prepare_js() -> str:
        return """(() => {
  const old = document.getElementById('__das_print_style');
  if (old) old.remove();
  const s = document.createElement('style');
  s.id = '__das_print_style';
  s.textContent = `
    :root, body, body.light {
      --bg:#ffffff !important; --panel:#ffffff !important; --panel-2:#f1f5f9 !important;
      --text:#0f172a !important; --muted:#475569 !important; --border:#cbd5e1 !important;
      --accent:#0284c7 !important; --accent2:#7c3aed !important;
    }
    html, body {
      background:#ffffff !important; color:#0f172a !important;
      -webkit-print-color-adjust:exact !important; print-color-adjust:exact !important;
    }
    header { -webkit-print-color-adjust:exact !important; print-color-adjust:exact !important; }
    .header-actions, nav.tabs, .search-box { display:none !important; }
    main { padding:14px 10px !important; max-width:none !important; }
    .tab-pane { display:block !important; margin-bottom:20px !important; }
    .tab-pane::before {
      display:block; font-size:15px; font-weight:800; color:#0f172a;
      border-bottom:2px solid #0284c7; padding:6px 0 4px; margin:16px 0 12px;
      page-break-after:avoid; break-after:avoid;
    }
    #tab-overview::before { content:"1. Overview"; margin-top:4px; }
    #tab-eda::before { content:"2. Analysis & Correlations"; page-break-before:always; break-before:page; }
    #tab-predict::before { content:"3. Predictions & Forecast"; page-break-before:always; break-before:page; }
    #tab-segments::before { content:"4. Segments & Anomalies"; page-break-before:always; break-before:page; }
    #tab-data::before { content:"5. Data Preview"; page-break-before:always; break-before:page; }
    .card, .kpi, .insight-card, .chart-card, tr {
      break-inside:avoid !important; page-break-inside:avoid !important;
    }
    .table-wrap, pre { max-height:none !important; overflow:visible !important; }
    .grid-2, .grid-3 { grid-template-columns:1fr 1fr !important; }
    table { font-size:10.5px !important; }
  `;
  document.head.appendChild(s);
  return true;
})()"""

    @staticmethod
    def _print_cleanup_js() -> str:
        return """(() => {
  const old = document.getElementById('__das_print_style');
  if (old) old.remove();
  return true;
})()"""

    def print_or_save_pdf(self) -> None:
        if self._print_job_active:
            return
        if not self.current_html_path or not self.current_html_path.exists():
            QMessageBox.information(self, "No Report", "Add a CSV file or select a report first.")
            return
        if not HAS_WEBENGINE:
            webbrowser.open(self.current_html_path.resolve().as_uri())
            return

        self.tabs.setCurrentIndex(0)
        box = QMessageBox(self)
        box.setWindowTitle("PDF / Print")
        box.setText("Export the complete report (Overview, Analysis, Predictions, Segments, Data Preview).")
        btn_pdf = box.addButton("Save as PDF", QMessageBox.ButtonRole.AcceptRole)
        btn_print = box.addButton("Print...", QMessageBox.ButtonRole.ActionRole) if HAS_PRINTSUPPORT else None
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        clicked = box.clickedButton()

        if clicked == btn_pdf:
            default_pdf = REPORTS_DIR / f"{self.current_html_path.stem}.pdf"
            pdf_file, _ = QFileDialog.getSaveFileName(self, "Save PDF", str(default_pdf), "PDF Files (*.pdf)")
            if not pdf_file:
                return
            if not pdf_file.lower().endswith(".pdf"):
                pdf_file += ".pdf"
            self.export_pdf_to_path(Path(pdf_file))
        elif btn_print is not None and clicked == btn_print:
            printer = QPrinter(QPrinter.PrinterMode.HighResolution)
            printer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
            printer.setPageOrientation(QPageLayout.Orientation.Portrait)
            printer.setPageMargins(QMarginsF(10, 10, 10, 10), QPageLayout.Unit.Millimeter)
            dlg = QPrintDialog(printer, self)
            dlg.setWindowTitle("Print Report")
            if dlg.exec() != QPrintDialog.DialogCode.Accepted:
                return
            self._active_printer = printer
            self._print_job_active = True
            self.status_lbl.setText("Printing...")
            self.web_view.page().runJavaScript(self._print_prepare_js(), lambda _ok: self.web_view.print(printer))

    def export_pdf_to_path(self, pdf_path: Path) -> None:
        self._print_job_active = True
        self.pdf_btn.setEnabled(False)
        self.status_lbl.setText(f"Saving {pdf_path.name}...")
        self._log(f"Exporting PDF: {pdf_path}")
        layout = QPageLayout(
            QPageSize(QPageSize.PageSizeId.A4),
            QPageLayout.Orientation.Portrait,
            QMarginsF(10, 10, 10, 10),
            QPageLayout.Unit.Millimeter,
        )
        self.web_view.page().runJavaScript(
            self._print_prepare_js(),
            lambda _ok: self.web_view.page().printToPdf(str(pdf_path), layout),
        )

    def _on_pdf_finished(self, file_path: str, success: bool) -> None:
        self._print_job_active = False
        self.pdf_btn.setEnabled(bool(self.current_html_path and self.current_html_path.exists()))
        self.web_view.page().runJavaScript(self._print_cleanup_js())
        if success:
            self.status_lbl.setText(f"Saved {Path(file_path).name}")
            self._log(f"PDF saved: {file_path}")
            if self.isVisible() and os.environ.get("QT_QPA_PLATFORM") != "offscreen":
                ans = QMessageBox.question(
                    self,
                    "PDF Saved",
                    f"Saved to:\n{file_path}\n\nOpen now?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                )
                if ans == QMessageBox.StandardButton.Yes:
                    open_with_default_app(Path(file_path))
        else:
            self.status_lbl.setText("PDF export failed")
            self._log(f"ERROR: PDF export failed: {file_path}")
            if self.isVisible() and os.environ.get("QT_QPA_PLATFORM") != "offscreen":
                QMessageBox.critical(self, "Export Failed", f"Could not save PDF:\n{file_path}")

    def _on_print_finished(self, success: bool) -> None:
        self._print_job_active = False
        self._active_printer = None
        self.web_view.page().runJavaScript(self._print_cleanup_js())
        self.status_lbl.setText("Sent to printer" if success else "Print canceled")
        self._log("Print completed." if success else "Print canceled or failed.")

    # ---- Open Outputs ----
    def open_html_in_browser(self) -> None:
        if self.current_html_path and self.current_html_path.exists():
            webbrowser.open(self.current_html_path.resolve().as_uri())
            self._log(f"Opened in browser: {self.current_html_path.name}")

    def open_reports_folder(self) -> None:
        if not open_with_default_app(REPORTS_DIR):
            QMessageBox.information(self, "Reports Folder", str(REPORTS_DIR))

    def open_in_jupyter(self) -> None:
        if not self.current_nb_path or not self.current_nb_path.exists():
            QMessageBox.information(self, "No Notebook", "Add a CSV file or select a report first.")
            return
        self._launch_jupyter(self.current_nb_path)

    def execute_and_open_jupyter(self) -> None:
        if not self.current_nb_path or not self.current_nb_path.exists():
            return
        if self.nb_worker and self.nb_worker.isRunning():
            return
        self._set_busy(True)
        self.nb_worker = NotebookExecuteWorker(self.current_nb_path)
        self.nb_worker.progress.connect(self._on_progress)
        self.nb_worker.finished_exec.connect(self._on_nb_exec_done)
        self.nb_worker.start()

    def _on_nb_exec_done(self, ok: bool, info: str) -> None:
        self._set_busy(False)
        if ok:
            self._log(f"Notebook executed: {Path(info).name}")
            self._launch_jupyter(Path(info))
        else:
            self._log(f"Notebook execution issue: {info}")
            QMessageBox.warning(
                self,
                "Notebook Warning",
                f"Could not run all cells automatically. Opening notebook directly.\n\n{info}",
            )
            if self.current_nb_path:
                self._launch_jupyter(self.current_nb_path)

    def _launch_jupyter(self, nb_path: Path) -> None:
        try:
            cmd = [
                _cli_python_executable(),
                "-m",
                "notebook",
                str(nb_path.resolve()),
                "--notebook-dir",
                str(REPORTS_DIR.resolve()),
            ]
            self.jupyter_proc = subprocess.Popen(
                cmd,
                cwd=str(REPORTS_DIR),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                **_subprocess_detached_kwargs(),
            )
            self.status_lbl.setText(f"Opened {nb_path.name}")
            self._log(f"Launched notebook: {nb_path.name}")
        except Exception as exc:
            self._log(f"ERROR: Could not launch notebook: {exc}")
            QMessageBox.critical(self, "Notebook Error", str(exc))

    def _log(self, text: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self.log_box.appendPlainText(f"[{ts}] {text}")


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(True)
    icon_candidates = ["app_icon.ico", "app_icon.png", "app_icon.svg"] if sys.platform == "win32" else ["app_icon.svg", "app_icon.png"]
    for name in icon_candidates:
        icon_path = APP_DIR / name
        if icon_path.exists():
            app.setWindowIcon(QIcon(str(icon_path)))
            break
    app.setStyleSheet(LIGHT_QSS)
    win = DataAnalystWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
