"""Repository layer providing indexed SQLite persistence plus JSON/CSV import & export."""

from __future__ import annotations

from abc import ABC, abstractmethod
import csv
import json
import os
import sqlite3
from typing import Any

from core import DonorRecord, REQUIRED_KEYS, logger, validate_record_dict


class DonorRepository(ABC):
    @abstractmethod
    def list_all(self) -> list[DonorRecord]:
        ...

    @abstractmethod
    def add(self, record: DonorRecord) -> DonorRecord:
        ...

    @abstractmethod
    def search(self, query: str = "", blood_group: str = "All") -> list[DonorRecord]:
        ...

    @abstractmethod
    def count(self) -> int:
        ...


class SQLiteDonorRepository(DonorRepository):
    """ACID-compliant, indexed SQLite repository using Python Standard Library sqlite3."""

    def __init__(self, db_path: str = "blood_camp.db") -> None:
        self.db_path = db_path
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS donors (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    age INTEGER NOT NULL,
                    weight_kg REAL NOT NULL,
                    hemoglobin_gdl REAL NOT NULL,
                    blood_group TEXT NOT NULL,
                    days_since_last_donation INTEGER NOT NULL,
                    camp_zone TEXT NOT NULL,
                    registered_at TEXT NOT NULL,
                    eligible INTEGER NOT NULL
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_donors_blood_group ON donors(blood_group)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_donors_eligible ON donors(eligible)")
        logger.info("Initialized SQLite repository at %s", self.db_path)

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> DonorRecord:
        return DonorRecord(
            id=row["id"],
            name=row["name"],
            age=int(row["age"]),
            weight_kg=float(row["weight_kg"]),
            hemoglobin_gdl=float(row["hemoglobin_gdl"]),
            blood_group=row["blood_group"],
            days_since_last_donation=int(row["days_since_last_donation"]),
            camp_zone=row["camp_zone"],
            registered_at=row["registered_at"],
            eligible=bool(row["eligible"]),
        )

    def list_all(self) -> list[DonorRecord]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM donors ORDER BY id ASC").fetchall()
        return [self._row_to_record(r) for r in rows]

    def count(self) -> int:
        with self._connect() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM donors").fetchone()[0])

    def add(self, record: DonorRecord) -> DonorRecord:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO donors
                (id, name, age, weight_kg, hemoglobin_gdl, blood_group,
                 days_since_last_donation, camp_zone, registered_at, eligible)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.id,
                    record.name,
                    record.age,
                    record.weight_kg,
                    record.hemoglobin_gdl,
                    record.blood_group,
                    record.days_since_last_donation,
                    record.camp_zone,
                    record.registered_at,
                    1 if record.eligible else 0,
                ),
            )
        logger.info("Persisted donor %s (%s, %s, eligible=%s)", record.id, record.name, record.blood_group, record.eligible)
        return record

    def search(self, query: str = "", blood_group: str = "All") -> list[DonorRecord]:
        sql = "SELECT * FROM donors WHERE 1=1"
        params: list[Any] = []
        if blood_group and blood_group != "All":
            sql += " AND blood_group = ?"
            params.append(blood_group.strip().upper())
        if query.strip():
            like = f"%{query.strip().lower()}%"
            sql += " AND (LOWER(name) LIKE ? OR LOWER(id) LIKE ? OR LOWER(camp_zone) LIKE ?)"
            params.extend([like, like, like])
        sql += " ORDER BY id ASC"
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._row_to_record(r) for r in rows]

    def seed_from_file_if_empty(self, path: str) -> int:
        """Seed SQLite database from JSON or CSV if currently empty."""
        if self.count() > 0 or not os.path.exists(path):
            return 0
        imported, errors = bulk_import_file(path, self)
        logger.info("Seeded %d records from %s (%d row errors).", imported, path, len(errors))
        return imported


def bulk_import_file(path: str, repo: DonorRepository) -> tuple[int, list[str]]:
    """Bulk ingest JSON or CSV dataset with row-by-row validation error audit log."""
    ext = os.path.splitext(path)[1].lower()
    imported = 0
    errors: list[str] = []

    try:
        if ext == ".json":
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            rows = data["records"] if isinstance(data, dict) and "records" in data else data
            if not isinstance(rows, list):
                raise ValueError("JSON root must be a list or object with 'records'.")
        elif ext == ".csv":
            with open(path, "r", newline="", encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
        else:
            raise ValueError(f"Unsupported file extension: {ext}")
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        msg = f"Failed to read {path}: {exc}"
        logger.error(msg)
        return 0, [msg]

    for idx, raw in enumerate(rows, start=1):
        try:
            rec = validate_record_dict(raw)
            repo.add(rec)
            imported += 1
        except (ValueError, KeyError, TypeError) as exc:
            err_msg = f"Row {idx}: {exc}"
            errors.append(err_msg)
            logger.warning("Bulk import skipped %s", err_msg)

    return imported, errors


def export_records_file(path: str, records: list[DonorRecord]) -> None:
    """Atomically export records to JSON or CSV."""
    ext = os.path.splitext(path)[1].lower()
    tmp_path = f"{path}.tmp"
    if ext == ".json":
        payload = {"schema_version": "2.0", "records": [r.to_dict() for r in records]}
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
    elif ext == ".csv":
        with open(tmp_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(REQUIRED_KEYS))
            writer.writeheader()
            for r in records:
                writer.writerow(r.to_dict())
    else:
        raise ValueError(f"Unsupported export extension: {ext}")
    os.replace(tmp_path, path)
    logger.info("Exported %d records atomically to %s", len(records), path)
