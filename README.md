# Data Analyst Studio

Cross-platform desktop app (**Windows · macOS · Linux**) to analyze CSV files with interactive charts, predictions, forecasting, PDF export, and runnable notebooks.

## Setup (Any OS)

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python install_shortcut.py
```

## Run

- **Windows**: double-click `run_app.bat` (or Desktop shortcut)
- **macOS / Linux**: run `./run_app.sh` (or Desktop shortcut / app menu)

Set `DATA_ANALYST_API_URL` to configure your analytics backend endpoint (defaults to the local service on port `5678`).

## Files

- `data_analyst_app.py` — cross-platform desktop app
- `requirements.txt` — Python dependencies
- `install_shortcut.py` — Windows / macOS / Linux Desktop shortcut installer
- `run_app.sh` / `run_app.bat` — launchers
- `app_icon.svg` — app icon
- `reports/` — saved reports and notebooks
