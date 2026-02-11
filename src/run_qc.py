"""
Main script to run quality control checks on intake data.
"""

from pathlib import Path

# If you run this from the repo root (recommended), this import works as-is.
from qc_intake import generate_clean_intake

ROOT = Path(__file__).resolve().parents[1]

if __name__ == "__main__":
    results = generate_clean_intake(
        intake_csv=ROOT / "data" / "raw" / "specimen_intake.csv",
        site_catalog_csv=ROOT / "data" / "reference" / "site_catalog.csv",
        out_dir=ROOT / "outputs",
        barcode_regex=r"^[A-Z0-9]{10}$",
    )
    print(results)

