# Blood Donation Camp Register (Pro Edition)

An offline-first **Blood Donation Camp Register** engineered with a **3-tier Python 3.10+ architecture**, indexed **SQLite** database, **structured audit logging**, **automated test suite**, **emergency ABO/Rh donor matching engine**, **local REST API**, and an **Apple Liquid Glass HTML5 Web UI**.

## Architecture & Improvements
- **Core Domain & Rule Engine (`core.py`):** Decoupled `EligibilityRule` engine, `DonorRecord` dataclass, `COMPATIBILITY_MATRIX` emergency donor matcher, and structured `logging` (`camp_audit.log`).
- **Indexed Database Layer (`repository.py`):** ACID-compliant `SQLiteDonorRepository` (`blood_camp.db`) with indexes on `blood_group` and `eligible`, plus bulk CSV/JSON import with row-by-row error logs and atomic exports.
- **Unified Local REST API (`api_server.py`):** Zero-dependency `ThreadingHTTPServer` exposing `/api/donors`, `/api/analytics`, `/api/match`, and serving `index.html`.
- **Interactive CLI (`blood_register.py`):** Zero-dependency terminal interface with ANSI formatting and emergency donor matching.
- **Automated Test Suite (`tests/test_blood_register.py`):** Verifies all medical boundary rules, SQLite persistence, compatibility matching, and CSV/JSON roundtrips.

## Quick Start

### 1. Run Automated Tests
```bash
python -m unittest discover -s tests -v
```
*(Or with pytest: `pytest -v`)*

### 2. Run the SQLite-Backed Terminal CLI
```bash
python blood_register.py
```

### 3. Run the Unified REST API & Web UI
```bash
python api_server.py
```
Then open `http://127.0.0.1:8000` in your browser.
