# SeatSense – Intelligent LRC Seat Availability System

Hackathon project for **ABV-IIITM Gwalior** (TES-Synora Hackathon): a real-time, room-wise and seat-wise availability and space utilization system for the Learning Resource Centre (LRC), featuring QR-based check-in/check-out, automatic two-hour presence reconfirmation, and race-safe occupancy tracking.

> **Sample Data Disclaimer:** All LRC floor counts, reading room names, table layouts, coordinates, and seat counts seeded by default (`backend/layouts/sample_lrc_layout.json`) are **clearly labelled fictional sample data** for demonstration and testing. They do not claim to represent the verified architectural layout of the actual ABV-IIITM Gwalior LRC. You can replace them anytime via `PUT /api/layout` or by updating the layout JSON file.

> **Occupancy & QR Presence Note:** Scanning a seat QR code **identifies the seat**—it does not prove continuous physical presence. SeatSense models occupancy through **explicit check-in**, **check-out**, and **periodic two-hour reconfirmation** (with automatic seat release if a session is not reconfirmed within 2 hours).

---

## Problem Statement

During examination periods, the Learning Resource Centre (LRC) becomes heavily crowded. Students frequently walk from their hostels to the LRC without knowing whether seats are available, and unoccupied seats often remain blocked by unattended belongings.

SeatSense addresses this by providing:
- Live room-wise, table-wise, and seat-wise availability via REST APIs
- Unique per-seat QR codes for fast check-in and check-out
- Automatic two-hour session expiration and seat release without manual intervention
- Configurable floor/room/table/seat layouts ready for verified campus data

---

## Technology Stack

- **Backend:** Python `3.12`, FastAPI (`>=0.115.0`), Uvicorn (`[standard]`), SQLAlchemy (`>=2.0.36`), Pydantic (`>=2.9.0`)
- **Database:** SQLite (`WAL` mode + `PRAGMA foreign_keys=ON` + partial unique indexes)
- **QR Code Generation:** `segno` (`>=1.6.1`, pure-Python PNG & SVG QR generation)
- **Frontend (Scaffolded in Milestone 0):** React (`^19.3.1`), Vite (`^8.4.4`), Tailwind CSS (`^4.3.5`)
- **Testing:** `pytest` + `httpx` (FastAPI `TestClient`)

---

## Prerequisites

- **Python 3.12 or 3.13** (using `py -3.12` on Windows)
- **Node.js LTS** and `npm`
- **Git** (`2.x`)

> **Windows PowerShell Note:** If Windows Script Execution Policy blocks `npm` (`npm.ps1 cannot be loaded`), run `npm.cmd` instead of `npm`.

---

## Setup & Running the Backend

### 1. Clone & install backend dependencies

```powershell
git clone https://github.com/synora09/SeatSense.git
cd SeatSense\backend
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

### 2. Run the FastAPI server

From `backend/`:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

On startup, the server automatically:
1. Creates all SQLite tables and indexes (`init_db()`).
2. Idempotently seeds the configurable sample layout (`backend/layouts/sample_lrc_layout.json` — 2 floors, 4 rooms, 9 tables, 54 seats) and 3 demo student accounts (`2026BCS001`, `2026BCS002`, `2026IMT003`, password: `seatsense-demo`) when `SEED_SAMPLE_DATA=true`.
3. Starts the background expiry reaper loop (`EXPIRY_CHECK_INTERVAL_SECONDS=30`) to automatically release expired two-hour sessions.

- Health check: `http://127.0.0.1:8000/health`
- Swagger API docs: `http://127.0.0.1:8000/docs`

### 3. Run backend tests

From `backend/`:

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

### 4. Frontend (Milestone 0 build check)

From `frontend/`:

```powershell
npm.cmd install
npm.cmd run build
```

---

## Database Structure

The SQLite schema (`backend/app/models.py`) models both physical layout and active occupancy:

1. **`floors`** — LRC floors (`id`, unique `floor_number`, unique `name`, `description`, `is_sample_data`).
2. **`rooms`** — Reading rooms belonging to a floor (`id`, `floor_id` FK, unique `room_code`, `name`, `description`, `is_active`, `is_sample_data`).
3. **`tables`** — Study tables inside a room (`id`, `room_id` FK, `(room_id, table_code)` unique, `label`, `capacity` enforced via `CHECK (capacity IN (4, 6, 8))`, editable `pos_x`, `pos_y`, `width`, `height`).
4. **`seats`** — Individual seats belonging to a table and room (`id`, `table_id` FK, `room_id` FK, unique `seat_code`, `(table_id, seat_number)` unique, editable `pos_x`/`pos_y`, unique stable `qr_token`, `status`, `last_verified_at`).
5. **`students`** — Minimal prototype student accounts (`id`, unique `roll_number`, `display_name`, PBKDF2-HMAC-SHA256 `password_hash`, `created_at`). Public occupancy endpoints never expose student identities.
6. **`seat_sessions`** — Occupancy sessions (`id`, `seat_id` FK, `student_id` FK, `status` in `active|completed|expired`, UTC-aware `checked_in_at`, `last_confirmed_at`, `expires_at`, `checked_out_at`).

### Concurrency & Race-Condition Protection
- **Exclusive Write Transactions:** Check-in, reconfirmation, check-out, and expiry runs inside `BEGIN IMMEDIATE` SQLite transactions (`atomic_write_transaction`).
- **Conditional Seat Lock:** Check-in executes `UPDATE seats SET status='occupied' WHERE id=:id AND status='available'` and verifies `rowcount == 1`.
- **Database Partial Unique Indexes:**
  - `uq_active_session_per_seat` (`UNIQUE(seat_id) WHERE status = 'active'`)
  - `uq_active_session_per_student` (`UNIQUE(student_id) WHERE status = 'active'`)

---

## QR & Session Workflow

1. **QR Generation:** Each seat has a stable, unguessable `qr_token` (e.g., `SS-XXXXXXXXXXXXXXXX`) encoded into `QR_BASE_URL?token=<qr_token>`. Calling `POST /api/qr/generate` preserves existing tokens and never changes seat identities.
2. **QR Lookup:** `GET /api/qr/lookup/{qr_token}` (or `GET /api/qr/lookup?token=...`) returns public seat, table, room, floor, and live availability info.
3. **Check-In:** Authenticated student calls `POST /api/sessions/check-in` with `qr_token` (or full scan URL). Backend atomically marks the seat `occupied` and creates an `active` session valid for `SEAT_RECONFIRM_MINUTES` (default `120` minutes).
4. **Reconfirmation:** Before the 2-hour window expires, the student calls `POST /api/sessions/reconfirm` (or `POST /api/sessions/{session_id}/reconfirm`) to reset `expires_at` to `now + 120 minutes`.
5. **Check-Out & Auto-Expiry:**
   - Manual `POST /api/sessions/check-out` marks the session `completed` and sets the seat back to `available`.
   - If not reconfirmed within 2 hours, both the background reaper task and lazy pre-read/pre-write checks mark the session `expired` and release the seat to `available`.

---

## Implemented API Endpoints

### Health & Authentication
- `GET /health` — Service health check
- `POST /api/auth/register` — Register prototype student account (`roll_number`, `display_name`, `password`)
- `POST /api/auth/login` — Authenticate and receive HMAC-signed bearer token
- `GET /api/auth/me` — Get current authenticated student profile

### Layout, Floors, Rooms, Tables & Seats (Milestone 1)
- `GET /api/layout` / `PUT /api/layout` — Export or replace/merge full JSON layout configuration
- `GET /api/floors` / `POST /api/floors` / `PATCH /api/floors/{floor_id}` / `DELETE /api/floors/{floor_id}`
- `GET /api/floors/{floor_id}/rooms` / `POST /api/floors/{floor_id}/rooms`
- `GET /api/rooms` — List rooms (optional `?floor_id=`)
- `GET /api/rooms/{room_id}/tables` — Get room summary, tables, and seats
- `GET /api/rooms/{room_id}/occupancy` — Room-wise occupancy summary
- `PATCH /api/rooms/{room_id}` / `DELETE /api/rooms/{room_id}`
- `POST /api/rooms/{room_id}/tables` — Add a 4-, 6-, or 8-seat table
- `GET /api/tables/{table_id}` / `GET /api/tables/{table_id}/occupancy` / `PATCH /api/tables/{table_id}` / `DELETE /api/tables/{table_id}`
- `GET /api/seats` (optional `?room_id=&status=`) / `GET /api/seats/{seat_id}` / `GET /api/seats/{seat_id}/availability` / `PATCH /api/seats/{seat_id}`
- `GET /api/occupancy/summary` — Building-wide and room-wise live availability summary

### QR Codes & Seat Sessions (Milestone 2)
- `POST /api/qr/generate` & `GET /api/qr/seats` — Ensure/list stable QR metadata for all seats
- `GET /api/qr/lookup` (`?token=...`) & `GET /api/qr/lookup/{qr_token}` — Resolve seat details by QR token or scan URL
- `GET /api/qr/seats/{seat_id}/image?format=png|svg` — Download single seat QR image
- `GET /api/qr/download-all?format=png|svg` — Download ZIP archive of QR images for all seats + `qr_manifest.json`
- `POST /api/sessions/check-in` — Atomic QR check-in (authenticated student)
- `GET /api/sessions/active` — Get current student's active session
- `GET /api/sessions/{session_id}` — Get session details (owner only)
- `POST /api/sessions/reconfirm` & `POST /api/sessions/{session_id}/reconfirm` — Extend active session by 2 hours
- `POST /api/sessions/check-out` & `POST /api/sessions/{session_id}/check-out` — Check out and release seat

---

## Project Structure

```text
.
├── .gitignore
├── README.md
├── backend/
│   ├── .env.example
│   ├── pyproject.toml
│   ├── requirements.txt
│   ├── layouts/
│   │   └── sample_lrc_layout.json
│   ├── app/
│   │   ├── __init__.py
│   │   ├── config.py
│   │   ├── database.py
│   │   ├── main.py
│   │   ├── models.py
│   │   ├── schemas.py
│   │   ├── security.py
│   │   ├── seed.py
│   │   ├── routers/
│   │   │   ├── auth.py
│   │   │   ├── floors.py
│   │   │   ├── layout.py
│   │   │   ├── qr.py
│   │   │   ├── rooms.py
│   │   │   ├── seats.py
│   │   │   ├── sessions.py
│   │   │   └── tables.py
│   │   └── services/
│   │       ├── auth.py
│   │       ├── clock.py
│   │       ├── layout.py
│   │       ├── qr.py
│   │       └── sessions.py
│   └── tests/
│       ├── conftest.py
│       ├── test_health.py
│       ├── test_milestone1.py
│       └── test_milestone2.py
└── frontend/
    ├── .env.example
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

- **Milestone 0 (Complete):** Repo, Git, Python 3.12 venv, FastAPI `/health`, and React + Vite + Tailwind CSS scaffold verified.
- **Milestone 1 (Complete):** SQLAlchemy models, SQLite constraints, configurable sample layout seeding, and core layout/occupancy/auth REST APIs implemented and tested.
- **Milestone 2 (Complete):** Segno QR generation/downloads, QR lookup, atomic check-in/check-out, one-active-seat-per-student enforcement, and two-hour reconfirmation/auto-expiry implemented and tested.
- **Milestone 3 (Pending):** Interactive LRC map UI and WebSocket real-time updates (not started yet).

## External Libraries & AI Disclosure

- **External libraries:** FastAPI, Uvicorn, SQLAlchemy, Pydantic, Segno, Pytest, HTTPX, React, Vite, Tailwind CSS.
- **AI tools used:** AI coding assistance was used during architecture design, code implementation, and test verification for SeatSense.
