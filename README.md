# SeatSense – Intelligent LRC Seat Availability System

Hackathon project for **ABV-IIITM Gwalior** (TES-Synora Hackathon): real-time, room-wise and seat-wise availability tracking with QR-based check-in/check-out and automatic 2-hour presence reconfirmation.

> **Sample Data Note:** All LRC floor counts, reading room names, table layouts, and seat counts in this repository use **clearly labelled sample data** for demonstration and testing, not an official architectural map of the actual ABV-IIITM LRC.

## Tech Stack
- **Frontend:** React + Vite + Tailwind CSS (+ Recharts for analytics)
- **Backend:** Python 3.12/3.13 + FastAPI + WebSockets
- **Database:** SQLite (local development)

## Project Structure
- `backend/` — FastAPI server, SQLite database models, QR & expiry logic
- `frontend/` — React + Vite + Tailwind CSS web application

## Status
- **Milestone 0:** Repository & folder structure initialized. Next: install Python 3.12/3.13 + Node.js LTS and verify the local toolchain.
