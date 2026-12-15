# SeatSense – Intelligent LRC Seat Availability System

Hackathon project for **ABV-IIITM Gwalior** (TES-Synora Hackathon): a real-time, room-wise and seat-wise availability system for the Learning Resource Centre (LRC) with QR-based check-in/check-out, automatic 2-hour presence reconfirmation, and occupancy analytics.

> **Sample Data Disclaimer:** All LRC floor counts, reading room names, table layouts, and seat counts used in this project are **clearly labelled sample data** created for demonstration and testing. They do not claim to represent the official architectural layout of the actual ABV-IIITM Gwalior LRC.

---

## Problem Statement

During examination periods, the Learning Resource Centre (LRC) becomes heavily crowded. Students frequently walk from their hostels to the LRC without knowing whether seats are available, and unoccupied seats often remain blocked by unattended belongings.

SeatSense addresses this by providing:
- Live room-wise and seat-wise availability updates without manual page refreshes
- QR-based seat check-in, check-out, and 2-hour presence reconfirmation
- Occupancy trends and room utilization analytics

---

## Technology Stack

- **Frontend:** React (`^19.3.1`), Vite (`^8.4.4`), Tailwind CSS (`^4.3.5` via `@tailwindcss/vite`)
- **Backend:** Python `3.12`, FastAPI (`>=0.115.0`), Uvicorn (`[standard]` with WebSockets), SQLAlchemy (`>=2.0.36`), Pydantic (`>=2.9.0`), Segno (`>=1.6.1`)
- **Database:** SQLite (local development)
- **Testing:** `pytest` + `httpx` (FastAPI `TestClient`)
- **Real-Time Communication:** WebSockets

---

## Prerequisites

- **Python 3.12 or 3.13** (using the Python Launcher `py -3.12` on Windows, avoiding MSYS2 or Windows Store stubs)
- **Node.js LTS** (`v26.15.0` or LTS release with `npm`)
- **Git** (`2.x`)

> **Windows PowerShell Note:** If Windows Script Execution Policy blocks `npm` (`npm.ps1 cannot be loaded`), run `npm.cmd` instead of `npm` (for example, `npm.cmd install` and `npm.cmd run dev`).

---

## Installation & Setup

### 1. Clone the repository

```powershell
git clone https://github.com/synora09/SeatSense.git
cd SeatSense
```

### 2. Backend setup (`backend/`)

```powershell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

### 3. Frontend setup (`frontend/`)

```powershell
cd ..\frontend
npm.cmd install
Copy-Item .env.example .env
```

---

## Running the Application & Tests

### Run Backend (FastAPI + Uvicorn)

From `backend/`:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

- Health check: `http://127.0.0.1:8000/health`
- Interactive API docs (Swagger): `http://127.0.0.1:8000/docs`

### Run Backend Tests

From `backend/`:

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

### Run Frontend (Vite Dev Server & Production Build)

From `frontend/`:

```powershell
# Development server (proxies /api and /ws to 127.0.0.1:8000)
npm.cmd run dev

# Production build check
npm.cmd run build
```

---

## Project Structure

```text
.
├── .gitignore
├── README.md
├── backend/
│   ├── .env.example
│   ├── .gitkeep
│   ├── pyproject.toml
│   ├── requirements.txt
│   ├── app/
│   │   ├── __init__.py
│   │   └── main.py
│   └── tests/
│       └── test_health.py
└── frontend/
    ├── .env.example
    ├── .gitkeep
    ├── index.html
    ├── package.json
    ├── package-lock.json
    ├── vite.config.js
    └── src/
        ├── App.jsx
        ├── index.css
        └── main.jsx
```

---

## Current Development Status

- **Milestone 0 (Complete):** Toolchain verified (Python 3.12, Node.js LTS, Git), `backend/.venv` and FastAPI `/health` verified, React + Vite + Tailwind CSS scaffolded and production build verified, environment templates (`.env.example`) and Git ignore rules configured.
- **Milestone 1 (Next — awaiting approval):** Database schema, clearly labelled sample LRC seed data, and core REST API endpoints.
