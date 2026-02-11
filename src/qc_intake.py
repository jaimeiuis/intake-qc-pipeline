"""
Quality control functions for specimen intake data.
"""
from __future__ import annotations

import re
from pathlib import Path
from datetime import datetime, timezone, timedelta
import pandas as pd


ALLOWED_SOURCE = {"CLIENT_BATCH", "MANUAL_SCAN"}


def generate_clean_intake(
    intake_csv: str | Path,
    site_catalog_csv: str | Path,
    out_dir: str | Path,
    barcode_regex: str = r"^[A-Z0-9]{10}$",
    future_grace_minutes: int = 5,
    dedupe_within_seconds: int = 120,
) -> dict:
    """
    Reads specimen_intake.csv, applies normalization + QC rules, and writes:
      - clean_intake.csv (no ERROR rows; optionally deduped)
      - qc_exceptions.csv (row-level exceptions with severity/rule/message)
      - qc_summary.csv (counts by severity/rule)

    Returns a small dict of output paths and counts for logging/README demos.
    """
    intake_csv = Path(intake_csv)
    site_catalog_csv = Path(site_catalog_csv)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # ---------------------------
    # Load
    # ---------------------------
    df = pd.read_csv(intake_csv, dtype=str).fillna("")
    sites = pd.read_csv(site_catalog_csv, dtype=str).fillna("")
    valid_sites = set(sites["site_id"].astype(str).str.strip())

    # Keep raw copies for exception reporting
    df["barcode_raw"] = df.get("barcode", "").astype(str)

    # ---------------------------
    # Normalization (auto-fix)
    # ---------------------------
    df["scan_id"] = df.get("scan_id", "").astype(str).str.strip()
    df["site_id"] = df.get("site_id", "").astype(str).str.strip()
    df["source"] = df.get("source", "").astype(str).str.strip().str.upper()
    df["batch_id"] = df.get("batch_id", "").astype(str).str.strip()
    df["operator_id"] = df.get("operator_id", "").astype(str).str.strip()

    # Normalize barcode: trim, uppercase, remove hyphens
    df["barcode_normalized"] = (
        df.get("barcode", "")
        .astype(str)
        .str.strip()
        .str.upper()
        .str.replace("-", "", regex=False)
    )

    # Parse scanned_at
    scanned_raw = df.get("scanned_at", "").astype(str)
    df["scanned_at_raw"] = scanned_raw
    df["scanned_at_dt"] = pd.to_datetime(scanned_raw, errors="coerce", utc=False)

    # ---------------------------
    # QC rules -> exceptions table
    # ---------------------------
    exceptions = []

    def add_exc(mask, rule_id, severity, field, message, suggested_action):
        if mask is None:
            return
        rows = df.loc[mask, ["scan_id", "barcode_raw", "barcode_normalized", "source",
                             "site_id", "batch_id", "operator_id", "scanned_at_raw"]].copy()
        if rows.empty:
            return
        rows.insert(0, "rule_id", rule_id)
        rows.insert(1, "severity", severity)
        rows.insert(2, "field", field)
        rows.insert(3, "message", message)
        rows.insert(4, "suggested_action", suggested_action)
        exceptions.append(rows)

    # R01: scan_id present + unique
    add_exc(df["scan_id"].eq(""), "R01", "ERROR", "scan_id",
            "scan_id is missing", "regenerate or re-export scan events with unique scan_id")
    dup_scan = df["scan_id"].ne("") & df["scan_id"].duplicated(keep=False)
    add_exc(dup_scan, "R01", "ERROR", "scan_id",
            "scan_id is not unique", "dedupe scan events or regenerate unique scan_id")

    # R02: barcode present
    add_exc(df["barcode_normalized"].eq(""), "R02", "ERROR", "barcode",
            "barcode is missing after normalization", "rescan / correct barcode and re-import")

    # R03: barcode pattern
    pat = re.compile(barcode_regex)
    bad_pat = df["barcode_normalized"].ne("") & ~df["barcode_normalized"].map(lambda x: bool(pat.match(x)))
    add_exc(bad_pat, "R03", "ERROR", "barcode",
            f"barcode does not match pattern {barcode_regex}", "rescan barcode or correct formatting at source")

    # R04: scanned_at parseable
    add_exc(df["scanned_at_dt"].isna(), "R04", "ERROR", "scanned_at",
            "scanned_at is not a valid datetime", "fix datetime formatting or re-export")

    # R05: scanned_at not in future (with grace)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    grace = timedelta(minutes=future_grace_minutes)
    future = df["scanned_at_dt"].notna() & (df["scanned_at_dt"] > (now + grace))
    add_exc(future, "R05", "ERROR", "scanned_at",
            f"scanned_at occurs in the future (>{future_grace_minutes} min grace)", "check device clock / export timezone")

    # R06: source allowed
    bad_source = ~df["source"].isin(ALLOWED_SOURCE)
    add_exc(bad_source, "R06", "ERROR", "source",
            f"source must be one of {sorted(ALLOWED_SOURCE)}", "correct source values")

    # R07: site_id exists
    bad_site = df["site_id"].eq("") | ~df["site_id"].isin(valid_sites)
    add_exc(bad_site, "R07", "ERROR", "site_id",
            "site_id missing or not found in site_catalog", "correct site_id or update reference table")

    # R08: batch_id required for CLIENT_BATCH
    need_batch = df["source"].eq("CLIENT_BATCH") & df["batch_id"].eq("")
    add_exc(need_batch, "R08", "ERROR", "batch_id",
            "batch_id required when source=CLIENT_BATCH", "add batch_id from manifest or export metadata")

    # R09: operator_id required for MANUAL_SCAN
    need_op = df["source"].eq("MANUAL_SCAN") & df["operator_id"].eq("")
    add_exc(need_op, "R09", "ERROR", "operator_id",
            "operator_id required when source=MANUAL_SCAN", "capture operator_id at scan time")

    # R10: duplicate barcode within same batch (WARN; keep earliest later)
    in_batch = df["batch_id"].ne("")
    dup_barcode_batch = in_batch & df["barcode_normalized"].ne("") & df.duplicated(subset=["batch_id", "barcode_normalized"], keep=False)
    add_exc(dup_barcode_batch, "R10", "WARN", "barcode",
            "duplicate barcode within batch_id", "dedupe; keep earliest scan event")

    # R11: repeated scans within short window (WARN)
    # Sort by barcode + time, flag subsequent scans within dedupe window
    tmp = df[df["barcode_normalized"].ne("") & df["scanned_at_dt"].notna()].copy()
    tmp = tmp.sort_values(["barcode_normalized", "scanned_at_dt"])
    tmp["prev_time"] = tmp.groupby("barcode_normalized")["scanned_at_dt"].shift(1)
    tmp["delta_sec"] = (tmp["scanned_at_dt"] - tmp["prev_time"]).dt.total_seconds()
    dup_quick_ids = set(tmp.loc[tmp["delta_sec"].notna() & (tmp["delta_sec"] <= dedupe_within_seconds), "scan_id"])
    add_exc(df["scan_id"].isin(dup_quick_ids), "R11", "WARN", "barcode",
            f"barcode rescanned within {dedupe_within_seconds}s", "dedupe; keep earliest scan unless workflow requires rescan")

    # Build exceptions dataframe
    if exceptions:
        exc = pd.concat(exceptions, ignore_index=True)
        exc.insert(0, "exception_id", [f"EXC_{i:06d}" for i in range(1, len(exc) + 1)])
    else:
        exc = pd.DataFrame(columns=[
            "exception_id","rule_id","severity","field","message","suggested_action",
            "scan_id","barcode_raw","barcode_normalized","source","site_id","batch_id","operator_id","scanned_at_raw"
        ])

    # ---------------------------
    # Determine "clean" rows: exclude any scan_id that has ERROR
    # ---------------------------
    error_scan_ids = set(exc.loc[exc["severity"] == "ERROR", "scan_id"].astype(str))
    clean = df[~df["scan_id"].isin(error_scan_ids)].copy()

    # Deduping strategy: for duplicates flagged in R10/R11, keep earliest scanned_at
    # (only applies when scanned_at_dt exists; otherwise stable sort by scan_id)
    clean = clean.sort_values(["barcode_normalized", "scanned_at_dt", "scan_id"], na_position="last")
    clean = clean.drop_duplicates(subset=["barcode_normalized", "batch_id"], keep="first")

    # Final clean output columns (contract for Project #2)
    clean_out = pd.DataFrame({
        "barcode": clean["barcode_normalized"],
        "patient_id": "",  # optional; leave blank in intake unless provided
        "site_id": clean["site_id"],
        "collected_at": "",  # optional; can be added later
        "scanned_at": clean["scanned_at_raw"],
        "source": clean["source"],
        "batch_id": clean["batch_id"],
        "operator_id": clean["operator_id"],
    })

    # ---------------------------
    # Write outputs
    # ---------------------------
    exceptions_path = out_dir / "qc_exceptions.csv"
    summary_path = out_dir / "qc_summary.csv"
    clean_path = out_dir / "clean_intake.csv"

    exc.to_csv(exceptions_path, index=False)

    if not exc.empty:
        summary = (
            exc.groupby(["severity", "rule_id"])
            .size()
            .reset_index(name="count")
            .sort_values(["severity", "rule_id"])
        )
        total_rows = len(df) if len(df) else 1
        summary["pct_of_rows"] = (summary["count"] / total_rows * 100).round(2)
    else:
        summary = pd.DataFrame(columns=["severity", "rule_id", "count", "pct_of_rows"])
    summary.to_csv(summary_path, index=False)

    clean_out.to_csv(clean_path, index=False)

    return {
        "clean_intake_csv": str(clean_path),
        "qc_exceptions_csv": str(exceptions_path),
        "qc_summary_csv": str(summary_path),
        "rows_in": int(len(df)),
        "rows_clean": int(len(clean_out)),
        "exceptions": int(len(exc)),
    }
