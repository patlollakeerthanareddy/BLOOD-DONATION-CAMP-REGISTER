"""Core domain models, eligibility rule engine, blood compatibility matcher, and structured logging."""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime
import logging
import os
from typing import Any, Callable

VALID_BLOOD_GROUPS: tuple[str, ...] = ("O+", "A+", "B+", "AB+", "O-", "A-", "B-", "AB-")
REQUIRED_KEYS: tuple[str, ...] = (
    "id",
    "name",
    "age",
    "weight_kg",
    "hemoglobin_gdl",
    "blood_group",
    "days_since_last_donation",
    "camp_zone",
    "registered_at",
    "eligible",
)

# Medical ABO/Rh red-cell transfusion compatibility matrix:
# Maps Recipient Blood Group -> Tuple of Compatible Donor Blood Groups (ordered by clinical preference)
COMPATIBILITY_MATRIX: dict[str, tuple[str, ...]] = {
    "O-":  ("O-",),
    "O+":  ("O+", "O-"),
    "A-":  ("A-", "O-"),
    "A+":  ("A+", "A-", "O+", "O-"),
    "B-":  ("B-", "O-"),
    "B+":  ("B+", "B-", "O+", "O-"),
    "AB-": ("AB-", "A-", "B-", "O-"),
    "AB+": ("AB+", "AB-", "A+", "A-", "B+", "B-", "O+", "O-"),
}


def setup_logger(name: str = "blood_camp", log_file: str = "camp_audit.log") -> logging.Logger:
    """Configure structured file + warning-level console logging."""
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    fmt = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    try:
        fh = logging.FileHandler(log_file, encoding="utf-8")
        fh.setLevel(logging.INFO)
        fh.setFormatter(fmt)
        logger.addHandler(fh)
    except OSError:
        pass
    ch = logging.StreamHandler()
    ch.setLevel(logging.WARNING)
    ch.setFormatter(fmt)
    logger.addHandler(ch)
    return logger


logger = setup_logger()


@dataclass(frozen=True)
class EligibilityRule:
    """Reusable, decoupled validation rule for medical screening."""
    name: str
    check: Callable[[int, float, float, int], bool]
    failure_message: Callable[[int, float, float, int], str]


DEFAULT_ELIGIBILITY_RULES: tuple[EligibilityRule, ...] = (
    EligibilityRule(
        name="age_range",
        check=lambda age, wt, hb, days: 18 <= age <= 65,
        failure_message=lambda age, wt, hb, days: f"Age {age} outside 18-65",
    ),
    EligibilityRule(
        name="min_weight",
        check=lambda age, wt, hb, days: wt >= 50.0,
        failure_message=lambda age, wt, hb, days: f"Weight {wt:.1f}kg < 50.0kg",
    ),
    EligibilityRule(
        name="min_hemoglobin",
        check=lambda age, wt, hb, days: hb >= 12.5,
        failure_message=lambda age, wt, hb, days: f"Hb {hb:.1f}g/dL < 12.5g/dL",
    ),
    EligibilityRule(
        name="cooldown_period",
        check=lambda age, wt, hb, days: days == 0 or days >= 90,
        failure_message=lambda age, wt, hb, days: f"Cooldown {days}d < 90d",
    ),
)


@dataclass
class DonorRecord:
    id: str
    name: str
    age: int
    weight_kg: float
    hemoglobin_gdl: float
    blood_group: str
    days_since_last_donation: int
    camp_zone: str
    registered_at: str
    eligible: bool

    @staticmethod
    def compute_eligibility(
        age: int,
        weight_kg: float,
        hb_gdl: float,
        days_since_last: int,
        rules: tuple[EligibilityRule, ...] = DEFAULT_ELIGIBILITY_RULES,
    ) -> tuple[bool, list[str]]:
        reasons: list[str] = []
        for rule in rules:
            if not rule.check(age, weight_kg, hb_gdl, days_since_last):
                reasons.append(rule.failure_message(age, weight_kg, hb_gdl, days_since_last))
        return (len(reasons) == 0), reasons

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def validate_record_dict(raw: dict[str, Any]) -> DonorRecord:
    """Validate and coerce raw dictionary data into a clean DonorRecord."""
    missing = [k for k in REQUIRED_KEYS if k not in raw]
    if missing:
        raise ValueError(f"Missing schema fields: {', '.join(missing)}")

    name = str(raw["name"]).strip()
    if not name:
        raise ValueError("Volunteer name cannot be blank.")

    bg = str(raw["blood_group"]).strip().upper()
    if bg not in VALID_BLOOD_GROUPS:
        raise ValueError(f"Invalid blood group: {bg}")

    age = int(raw["age"])
    weight_kg = float(raw["weight_kg"])
    hb_gdl = float(raw["hemoglobin_gdl"])
    days_since_last = int(raw["days_since_last_donation"])

    if not (1 <= age <= 120):
        raise ValueError(f"Out-of-range age: {age}")
    if not (10.0 <= weight_kg <= 300.0):
        raise ValueError(f"Out-of-range weight: {weight_kg}")
    if not (2.0 <= hb_gdl <= 25.0):
        raise ValueError(f"Out-of-range hemoglobin: {hb_gdl}")
    if days_since_last < 0:
        raise ValueError(f"Negative cooldown days: {days_since_last}")

    eligible, _ = DonorRecord.compute_eligibility(age, weight_kg, hb_gdl, days_since_last)
    return DonorRecord(
        id=str(raw["id"]).strip(),
        name=name,
        age=age,
        weight_kg=round(weight_kg, 1),
        hemoglobin_gdl=round(hb_gdl, 1),
        blood_group=bg,
        days_since_last_donation=days_since_last,
        camp_zone=str(raw["camp_zone"]).strip() or "Main Auditorium",
        registered_at=str(raw["registered_at"]).strip()
        or datetime.now().isoformat(timespec="seconds"),
        eligible=eligible,
    )


def find_compatible_donors(
    records: list[DonorRecord], recipient_blood_group: str
) -> list[DonorRecord]:
    """
    Emergency Donor Matching Engine:
    Returns eligible donors compatible with `recipient_blood_group`,
    prioritized by exact blood-group match first, then highest hemoglobin readiness.
    """
    target = recipient_blood_group.strip().upper()
    if target not in COMPATIBILITY_MATRIX:
        raise ValueError(f"Unsupported recipient blood group: {recipient_blood_group}")

    compatible_groups = COMPATIBILITY_MATRIX[target]
    priority_map = {bg: idx for idx, bg in enumerate(compatible_groups)}

    matches = [r for r in records if r.eligible and r.blood_group in priority_map]
    matches.sort(key=lambda r: (priority_map[r.blood_group], -r.hemoglobin_gdl, -r.days_since_last_donation))
    logger.info("Emergency match query for %s -> %d eligible donor(s) found.", target, len(matches))
    return matches


def compute_analytics(records: list[DonorRecord]) -> dict[str, Any]:
    """Compute camp-wide KPIs, blood group counts, and low-reserve threshold alerts."""
    total = len(records)
    eligible_recs = [r for r in records if r.eligible]
    bg_counts = Counter(r.blood_group for r in records)
    elig_bg_counts = Counter(r.blood_group for r in eligible_recs)
    avg_hb = round(sum(r.hemoglobin_gdl for r in records) / total, 2) if total else 0.0
    avg_wt = round(sum(r.weight_kg for r in records) / total, 1) if total else 0.0
    low_stock_groups = [bg for bg in VALID_BLOOD_GROUPS if elig_bg_counts[bg] < 2]
    return {
        "total": total,
        "eligible": len(eligible_recs),
        "deferred": total - len(eligible_recs),
        "eligibility_rate": round((len(eligible_recs) / total) * 100, 1) if total else 0.0,
        "avg_hb": avg_hb,
        "avg_weight": avg_wt,
        "bg_counts": {bg: bg_counts[bg] for bg in VALID_BLOOD_GROUPS},
        "elig_bg_counts": {bg: elig_bg_counts[bg] for bg in VALID_BLOOD_GROUPS},
        "low_stock_groups": low_stock_groups,
    }
