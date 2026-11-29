#!/usr/bin/env python3
"""Blood Donation Camp Register — Zero-Dependency Python 3.10+ CLI backed by SQLite."""

from __future__ import annotations

from datetime import datetime
import math
import os
import sys

from core import (
    DonorRecord,
    VALID_BLOOD_GROUPS,
    compute_analytics,
    find_compatible_donors,
    logger,
)
from repository import SQLiteDonorRepository, bulk_import_file, export_records_file

if os.name == "nt":
    os.system("")
USE_ANSI = bool(getattr(sys.stdout, "isatty", lambda: False)()) and os.environ.get("NO_COLOR") is None


def ansi(code: str, text: str) -> str:
    return f"\033[{code}m{text}\033[0m" if USE_ANSI else text


def prompt_int(label: str, min_val: int, max_val: int) -> int:
    while True:
        raw = input(f"  {label} [{min_val}..{max_val}]: ").strip()
        try:
            val = int(raw)
            if min_val <= val <= max_val:
                return val
            print(ansi("31", f"  ! Value must be between {min_val} and {max_val}."))
        except ValueError:
            print(ansi("31", "  ! Invalid integer. Please enter digits only."))


def prompt_float(label: str, min_val: float, max_val: float) -> float:
    while True:
        raw = input(f"  {label} [{min_val}..{max_val}]: ").strip()
        try:
            val = float(raw)
            if math.isnan(val) or math.isinf(val):
                raise ValueError
            if min_val <= val <= max_val:
                return round(val, 1)
            print(ansi("31", f"  ! Value must be between {min_val} and {max_val}."))
        except ValueError:
            print(ansi("31", "  ! Invalid number. Please enter a numeric value."))


def prompt_blood_group(label: str = "Blood Group") -> str:
    opts = ", ".join(VALID_BLOOD_GROUPS)
    while True:
        raw = input(f"  {label} ({opts}): ").strip().upper()
        if raw in VALID_BLOOD_GROUPS:
            return raw
        print(ansi("31", f"  ! Invalid blood group. Choose from: {opts}"))


def prompt_non_empty(label: str) -> str:
    while True:
        raw = input(f"  {label}: ").strip()
        if raw:
            return raw
        print(ansi("31", "  ! This field cannot be blank."))


def print_analytics(records: list[DonorRecord]) -> None:
    stats = compute_analytics(records)
    print(ansi("1;36", "\n=== BLOOD DONATION CAMP ANALYTICS ==="))
    print(
        f"Total Registered: {stats['total']} | Eligible: {ansi('32', str(stats['eligible']))} | "
        f"Deferred: {ansi('33', str(stats['deferred']))} | Pass Rate: {stats['eligibility_rate']}%"
    )
    print(f"Average Weight: {stats['avg_weight']} kg | Average Hemoglobin: {stats['avg_hb']} g/dL\n")
    print(f"{'Group':<6} {'Total':>6} {'Eligible':>9} {'Share':>8}  Distribution")
    print("-" * 58)
    max_c = max(stats["bg_counts"].values(), default=1)
    for bg in VALID_BLOOD_GROUPS:
        c = stats["bg_counts"][bg]
        ec = stats["elig_bg_counts"][bg]
        share = (c / stats["total"] * 100) if stats["total"] else 0.0
        bar_len = math.ceil((c / max_c) * 18) if c > 0 else 0
        print(f"{bg:<6} {c:>6} {ec:>9} {share:>7.1f}%  {ansi('36', '#' * bar_len)}")
    if stats["low_stock_groups"]:
        print(
            ansi(
                "33",
                f"\n[Threshold Alert] Low eligible reserve (<2) for: {', '.join(stats['low_stock_groups'])}",
            )
        )


def run_cli(db_path: str = "blood_camp.db", seed_path: str = "sample_donors.json") -> None:
    repo = SQLiteDonorRepository(db_path)
    repo.seed_from_file_if_empty(seed_path)

    print(ansi("1;35", "\n╔══════════════════════════════════════════════════╗"))
    print(ansi("1;35", "║     BLOOD DONATION CAMP REGISTER (SQLite CLI)    ║"))
    print(ansi("1;35", "╚══════════════════════════════════════════════════╝"))
    print(f"Database: {db_path} ({repo.count()} records) | Audit Log: camp_audit.log")

    while True:
        print("\n[1] Register Volunteer   [2] View Records         [3] Analytics")
        print("[4] Search Donors        [5] Emergency Match      [6] Bulk Import CSV/JSON")
        print("[7] Export JSON & CSV    [0] Exit")
        choice = input("Select option: ").strip()

        if choice == "1":
            vol_id = f"BD-{1001 + repo.count()}"
            name = prompt_non_empty("Volunteer Full Name")
            age = prompt_int("Age (years)", 18, 65)
            weight_kg = prompt_float("Weight (kg)", 50.0, 200.0)
            hb_gdl = prompt_float("Hemoglobin (g/dL)", 12.5, 22.0)
            bg = prompt_blood_group()
            days_last = prompt_int("Days Since Last Donation (0 if first time)", 0, 1000)
            zone = prompt_non_empty("Camp Zone")
            eligible, reasons = DonorRecord.compute_eligibility(age, weight_kg, hb_gdl, days_last)
            rec = DonorRecord(
                id=vol_id,
                name=name,
                age=age,
                weight_kg=weight_kg,
                hemoglobin_gdl=hb_gdl,
                blood_group=bg,
                days_since_last_donation=days_last,
                camp_zone=zone,
                registered_at=datetime.now().isoformat(timespec="seconds"),
                eligible=eligible,
            )
            repo.add(rec)
            st = ansi("32", "ELIGIBLE") if eligible else ansi("33", f"DEFERRED ({'; '.join(reasons)})")
            print(ansi("32", f"  Saved {rec.id} ({rec.name}) -> {st}"))

        elif choice == "2":
            recs = repo.list_all()
            print(f"\n{'ID':<8} {'Name':<22} {'Age':>3} {'Wt':>6} {'Hb':>6} {'Grp':<4} {'Status'}")
            print("-" * 68)
            for r in recs[-15:]:
                st = ansi("32", "ELIGIBLE") if r.eligible else ansi("33", "DEFERRED")
                print(f"{r.id:<8} {r.name:<22} {r.age:>3} {r.weight_kg:>6.1f} {r.hemoglobin_gdl:>6.1f} {r.blood_group:<4} {st}")

        elif choice == "3":
            print_analytics(repo.list_all())

        elif choice == "4":
            q = input("  Keyword (Name/ID/Zone, blank for all): ").strip()
            grp = input("  Blood Group (or All): ").strip().upper() or "All"
            matches = repo.search(query=q, blood_group=grp)
            print(f"  Found {len(matches)} matching record(s):")
            for r in matches[:20]:
                print(f"   - {r.id}: {r.name} | {r.blood_group} | {r.camp_zone} | Eligible={r.eligible}")

        elif choice == "5":
            recipient = prompt_blood_group("Recipient Blood Group")
            matches = find_compatible_donors(repo.list_all(), recipient)
            print(ansi("1;36", f"\n  Compatible Eligible Donors for {recipient} ({len(matches)} available):"))
            for r in matches[:10]:
                print(f"   - {r.id}: {r.name:<20} | {r.blood_group:<3} | Hb {r.hemoglobin_gdl:.1f} g/dL | {r.camp_zone}")

        elif choice == "6":
            path = prompt_non_empty("Path to CSV/JSON file")
            imported, errors = bulk_import_file(path, repo)
            print(ansi("32", f"  Imported {imported} record(s). Skipped {len(errors)} invalid row(s)."))
            for e in errors[:5]:
                print(ansi("33", f"   - {e}"))

        elif choice == "7":
            recs = repo.list_all()
            export_records_file("export_donors.json", recs)
            export_records_file("export_donors.csv", recs)
            print(ansi("32", "  Exported export_donors.json and export_donors.csv"))

        elif choice == "0":
            logger.info("CLI session ended cleanly.")
            print(ansi("32", "Database synced & logged. Goodbye!"))
            break
        else:
            print(ansi("31", "Invalid option. Choose 0-7."))


if __name__ == "__main__":
    db_arg = sys.argv[1] if len(sys.argv) > 1 else "blood_camp.db"
    run_cli(db_arg)
