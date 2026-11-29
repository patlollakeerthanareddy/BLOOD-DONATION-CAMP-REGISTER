#!/usr/bin/env python3
"""
Zero-Dependency Local REST API & Static File Server (Python Standard Library http.server).
Consolidates all business logic, SQLite persistence, analytics, and emergency donor matching
into a single backend API consumed by the Web UI and external clients.
"""

from __future__ import annotations

from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from urllib.parse import parse_qs, urlparse

from core import (
    DonorRecord,
    compute_analytics,
    find_compatible_donors,
    logger,
    validate_record_dict,
)
from repository import SQLiteDonorRepository

REPO = SQLiteDonorRepository("blood_camp.db")
REPO.seed_from_file_if_empty("sample_donors.json")


class CampAPIHandler(BaseHTTPRequestHandler):
    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self) -> None:
        self._send_json(200, {"ok": True})

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        params = parse_qs(parsed.query)

        if parsed.path in ("/", "/index.html"):
            if os.path.exists("index.html"):
                with open("index.html", "rb") as f:
                    content = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)
                return
            self._send_json(404, {"error": "index.html not found"})
            return

        if parsed.path == "/api/donors":
            q = params.get("q", [""])[0]
            bg = params.get("blood_group", ["All"])[0]
            recs = REPO.search(query=q, blood_group=bg)
            self._send_json(200, {"count": len(recs), "records": [r.to_dict() for r in recs]})
            return

        if parsed.path == "/api/analytics":
            stats = compute_analytics(REPO.list_all())
            self._send_json(200, stats)
            return

        if parsed.path == "/api/match":
            recipient = params.get("recipient", [""])[0]
            try:
                matches = find_compatible_donors(REPO.list_all(), recipient)
                self._send_json(
                    200,
                    {
                        "recipient": recipient.upper(),
                        "match_count": len(matches),
                        "compatible_donors": [r.to_dict() for r in matches],
                    },
                )
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            return

        self._send_json(404, {"error": f"Unknown endpoint: {parsed.path}"})

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path != "/api/donors":
            self._send_json(404, {"error": f"Unknown POST endpoint: {parsed.path}"})
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw = json.loads(self.rfile.read(length).decode("utf-8"))
            raw.setdefault("id", f"BD-{1001 + REPO.count()}")
            raw.setdefault("camp_zone", "Main Auditorium")
            raw.setdefault("registered_at", datetime.now().isoformat(timespec="seconds"))
            raw.setdefault("eligible", False)
            record = validate_record_dict(raw)
            REPO.add(record)
            _, reasons = DonorRecord.compute_eligibility(
                record.age, record.weight_kg, record.hemoglobin_gdl, record.days_since_last_donation
            )
            self._send_json(201, {"record": record.to_dict(), "deferral_reasons": reasons})
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
            logger.warning("API validation rejected POST /api/donors: %s", exc)
            self._send_json(400, {"error": str(exc)})


def run_server(host: str = "127.0.0.1", port: int = 8000) -> None:
    server = ThreadingHTTPServer((host, port), CampAPIHandler)
    logger.info("Blood Donation Camp API running at http://%s:%d", host, port)
    print(f"Blood Donation Camp API & Web UI running at http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server cleanly.")
        server.server_close()


if __name__ == "__main__":
    run_server()
