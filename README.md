# Intake QC Pipeline (Specimen Barcode Intake)

This project demonstrates an upstream QC + normalization step for high-throughput specimen intake feeds (e.g., pre-scanned barcode batches from a client or manual scan logs). It produces audit-friendly exception outputs and a **load-ready contract file** designed for downstream ingestion.

Together with Project #2, this forms a simple two-stage pipeline:
- **Stage 1 (this repo):** validate/normalize intake + exception reporting
- **Stage 2 (Project #2):** load into SQLite + traceability lineage + exception queries

## What it does
Given a raw intake file (`specimen_intake.csv`) and reference data (`site_catalog.csv`), the pipeline:
- normalizes identifiers (trim/uppercase/remove separators)
- validates required fields, patterns, timestamps, and reference integrity
- emits a structured exception log (**ERROR/WARN**) with suggested remediation actions
- outputs a clean intake contract file: `outputs/clean_intake.csv`

## Outputs
- `outputs/clean_intake.csv` — load-ready intake contract (barcode-normalized; rows with **ERRORs removed**)
- `outputs/qc_exceptions.csv` — row-level QC exceptions (severity, rule, message, suggested action)
- `outputs/qc_summary.csv` — rollup counts by rule/severity

## Downstream compatibility (Project #2)
The `outputs/clean_intake.csv` contract is designed to be directly ingested by the **Pooling/Reflex Traceability Model** (Project #2), which loads this intake feed into SQLite and supports lineage + exception detection queries.

Downstream repo: https://github.com/jaimeiuis/pool-traceability-model

## Quickstart
Demo inputs live in data/raw/ and data/reference/

```bash
pip install -r requirements.txt
python src/run_qc.py


