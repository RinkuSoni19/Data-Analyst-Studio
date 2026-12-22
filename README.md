# Data Analyst Studio

Cross-platform desktop application (**Windows · macOS · Linux**) powered by **Python (PySide6)** and an **n8n automation workflow** that turns any CSV file into an interactive HTML analytics report, multi-page PDF, ML predictions & forecasts, and a runnable Jupyter Notebook (`.ipynb`).

## Features

- **Drag & Drop CSV Import** — add any CSV file from the desktop window with instant local header/row preview.
- **Automated n8n Analysis Backend** — validates uploads, parses binary or raw CSV text, profiles data quality, computes correlations & K-Means segments, trains regression/classification models with cross-validation, detects anomalies, and generates forecasts (no external LLM/API keys required).
- **Interactive Light-Theme Report** — rendered directly inside the app with Overview, Analysis, Predictions, Segments, and Data Preview tabs.
- **Print & Multi-Page PDF Export** — exports clean A4 PDF reports directly from the viewer or sends to a printer.
- **Runnable Jupyter Notebook** — generates an `nbformat 4.5` `.ipynb` notebook that opens or executes all cells right in Jupyter.
- **Local Report History** — browse, reopen, or delete saved reports (selected, `Delete` key, right-click, or clear all).
- **Cross-Platform** — single Python codebase with OS-aware launchers (`run_app.sh` / `run_app.bat`), shortcuts (`install_shortcut.py`), fonts, file openers, and writable report-folder fallback.

## n8n Automation Workflow

This project uses **n8n** as its automated 12-node backend pipeline. When a CSV is added in the desktop app, it is sent via HTTP `POST` to an n8n webhook that handles the end-to-end data analysis workflow and returns the report JSON, interactive HTML, and runnable Jupyter Notebook.

![Data Analyst Studio — n8n Automation Workflow](docs/n8n-workflow.png)

### Workflow Pipeline (`12 nodes`)

1. **Webhook: Receive CSV** — accepts multipart CSV uploads or raw CSV text over `POST`.
2. **Validate Input & Input Valid?** — schema-checks the request; invalid payloads return `400` via **Respond 400 Invalid Input**.
3. **Group: Analyze & Report (`8 nodes`)**:
   - **Is Binary Upload?** routes to **Extract CSV File** (binary file) or **Parse CSV Text** (RFC-4180 fallback).
   - **Profile & Analyze Data** — type inference, quality score, summary stats, histograms, Pearson correlation matrix, group-by trends, and K-Means clustering.
   - **Train Models & Predict** — auto target detection, one-hot categorical encoding, train/test split, 5-fold cross-validation, baseline comparison, anomaly detection, what-if scenario coefficients, and forecasting.
   - **Build Report & Notebook** — generates the self-contained light-theme HTML report and runnable Jupyter Notebook (`nbformat 4.5`).
   - **Respond 200 Analysis Report** returns the complete payload; all 5 fallible nodes wire `onError (continueErrorOutput)` to **Respond Error (422/500)** for clean error handling (`422` for empty CSVs, `500` for runtime errors).

## Tech Stack

- **Desktop App**: Python 3.10+, PySide6 (`QtWebEngine`, `QtPrintSupport`), `requests`
- **Automation Backend**: n8n (Webhook, Edit Fields, If, Extract from File, JavaScript Code nodes, Respond to Webhook)
- **Notebooks & Data Science**: Jupyter Notebook, `nbconvert`, `nbformat`, `pandas`, `numpy`, `scipy`, `scikit-learn`, `matplotlib`, `seaborn`

## Setup (Any OS)

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python install_shortcut.py
```

### Backend Configuration

Start your n8n instance with the **Data Analyst** webhook active, then launch the app. To point to a custom endpoint URL, set:

```bash
# Preferred (also accepts N8N_DATA_ANALYST_WEBHOOK as a fallback)
export DATA_ANALYST_API_URL="http://localhost:5678/webhook/data-analyst-csv"
```

## Run

- **Windows**: double-click `run_app.bat` (or Desktop shortcut)
- **macOS / Linux**: run `./run_app.sh` (or Desktop shortcut / app menu)

## Project Structure

- `data_analyst_app.py` — cross-platform PySide6 desktop app
- `docs/n8n-workflow.png` — n8n automation workflow diagram
- `install_shortcut.py` — Windows (`.lnk`), macOS (`.app`), and Linux (`.desktop`) shortcut installer
- `requirements.txt` — Python dependencies
- `run_app.sh` / `run_app.bat` — cross-platform launchers
- `app_icon.svg` — application icon
- `reports/` — generated locally (excluded from git via `.gitignore`)

## Privacy

User CSV files, generated HTML/PDF reports, notebooks, logs, virtual environments, and secrets are excluded via `.gitignore` and never committed to the repository.
