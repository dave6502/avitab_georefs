#!/usr/bin/env python3
"""
Tier-1 (`quick`) test suite — 15 tests covering the 8 pinned charts.

All tests are marked @pytest.mark.quick and run in < 2 seconds if charts/EG_AIRAC_2613/ is present.
"""

import pytest
from pathlib import Path
from typing import Dict, Tuple

from tests.fetch_test_data import (
    TIER1_CHARTS, POSITIVE_CHARTS, NEGATIVE_CHARTS,
    REQUIRED_CALIBRATION_KEYS,
    build_golden_hash_map, load_golden_calibration,
    find_pdf_by_name, verify_pdf_hash,
)
from src.utils import is_georefenceable


# --- Test 1: committed golden zip -------------------------------------------

@pytest.mark.quick
def test_committed_golden_zip_accessible():
    """The committed georefs/TeamAvitabGeorefs.zip exists and contains > 100 JSONs."""
    hash_map = build_golden_hash_map()
    assert len(hash_map) >= 100, "Committed golden zip should contain at least 100 JSONs"


# --- Tests 2–7: golden schema for positive charts ---------------------------

@pytest.mark.quick
@pytest.mark.parametrize("chart", POSITIVE_CHARTS, ids=lambda c: c.slot)
def test_golden_schema(chart):
    """Each positive chart's calibration dict contains all REQUIRED_CALIBRATION_KEYS."""
    calib = load_golden_calibration(chart.json_name, chart.golden_airac)
    assert REQUIRED_CALIBRATION_KEYS.issubset(calib.keys()), \
        f"Missing keys in {chart.json_name}: {REQUIRED_CALIBRATION_KEYS - calib.keys()}"
    assert calib["prerotate"] == chart.prerotate, \
        f"prerotate mismatch: expected {chart.prerotate}, got {calib['prerotate']}"
    assert calib["hash"], f"hash field empty in {chart.json_name}"


# --- Tests 8–13: PDF found and hash matches ---------------------------------

@pytest.mark.quick
@pytest.mark.parametrize("chart", POSITIVE_CHARTS, ids=lambda c: c.slot)
def test_pdf_found_and_hash_matches(chart):
    """PDF found via find_pdf_by_name() and SHA-256 matches pinned value."""
    pdf_path = find_pdf_by_name(chart.pdf_name, "2613")
    if pdf_path is None:
        pytest.skip(f"PDF {chart.pdf_name} not found in charts/ or .cache/ — network download skipped")
    assert verify_pdf_hash(pdf_path, chart.pdf_hash), \
        f"SHA-256 mismatch for {chart.pdf_name}"


# --- Tests 14–15: negative controls -----------------------------------------

@pytest.mark.quick
def test_negative_a_file_filter():
    """Negative A: _CODING_TABLES_ in filename → is_georefenceable() = False."""
    neg_a = NEGATIVE_CHARTS[0]
    dummy_path = Path("/dummy") / neg_a.pdf_name
    assert not is_georefenceable(dummy_path), \
        f"{neg_a.pdf_name} should be filtered out by is_georefenceable()"


@pytest.mark.quick
def test_negative_b_no_golden():
    """Negative B: ADC chart passes is_georefenceable() but hash absent from 2613 golden."""
    neg_b = NEGATIVE_CHARTS[1]
    # Build 2613-only golden hash map
    import zipfile, json
    from tests.fetch_test_data import COMMITTED_GOLDEN_ZIP
    hash_map_2613 = {}
    with zipfile.ZipFile(COMMITTED_GOLDEN_ZIP) as z:
        for name in z.namelist():
            if not name.endswith(".json") or not name.startswith("2613/"):
                continue
            data = json.loads(z.read(name))
            calib = data.get("calibration", {})
            pdf_hash = calib.get("hash", "")
            if pdf_hash:
                hash_map_2613[pdf_hash] = True
    
    assert neg_b.pdf_hash not in hash_map_2613, \
        f"{neg_b.pdf_name} should not be in 2613 golden hash map"
    dummy_path = Path("/dummy") / neg_b.pdf_name
    assert is_georefenceable(dummy_path), \
        f"{neg_b.pdf_name} should pass is_georefenceable()"