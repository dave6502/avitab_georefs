#!/usr/bin/env python3
"""
Idempotent test data manager for the 4-tier test pyramid.

- Caches downloaded NATS eAIP AIRAC ZIPs into .cache/airac/<cycle>/
- Caches TeamAvitab golden JSON releases into .cache/golden/<cycle>/
- Provides helpers to find PDFs by name/hash and load golden calibrations
- Pins the 8 Tier-1 charts (6 positive, 2 negative) for the quick suite

No imports from helpers/ — reference material only.
"""

import hashlib
import json
import re
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# Add repo root to path so we can import src.utils
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from src.utils import get_pdf_hash, is_georefenceable


# --- Top-level constants ----------------------------------------------------

TIER1_AIRAC = "2613"
TIER1_GOLDEN_RELEASE = "2612_2613"
COMMITTED_GOLDEN_ZIP = REPO_ROOT / "georefs" / "TeamAvitabGeorefs.zip"

REQUIRED_CALIBRATION_KEYS = frozenset({
    "hash", "prerotate",
    "x1", "y1", "latitude1", "longitude1",
    "x2", "y2", "latitude2", "longitude2",
    "x3", "y3", "latitude3", "longitude3",
})

NATS_BASE_URL = "https://nats-uk.ead-it.com/cms-nats/export/sites/default/en/Publications/AIP/HTML_AIP/"
GITHUB_RELEASE_URL = "https://github.com/TeamAvitab/avitab_georefs/releases/download/{release}/TeamAvitabGeorefs.zip"


# --- Tier-1 pinned chart set ------------------------------------------------

@dataclass(frozen=True)
class ChartSpec:
    """Immutable spec for a pinned Tier-1 chart."""
    slot: str          # human label e.g. "1_IAP_Cardiff"
    pdf_name: str      # reorganised PDF filename (basename only)
    json_name: str     # golden JSON basename ("" for negatives)
    golden_airac: str  # AIRAC the JSON lives under ("" for negatives)
    prerotate: int     # expected value: 0 or 90
    pdf_hash: str      # SHA-256 of raw unmodified PDF bytes
    is_negative: bool
    neg_type: str      # "" | "file_filter" | "no_golden"


TIER1_CHARTS = [
    ChartSpec(
        slot="1_IAP_Cardiff",
        pdf_name="EGFF_8_01_IAC_ILS_DME_NDB_L_RWY_12.pdf",
        json_name="EGFF_8_01.json",
        golden_airac="2613",
        prerotate=0,
        pdf_hash="e3e012b1120100ab9359a934a8aa6359decadfa982210c7515d3bbdb613d61db",
        is_negative=False,
        neg_type="",
    ),
    ChartSpec(
        slot="2_STAR_Cardiff",
        pdf_name="EGFF_7_01_RNAV5_DME_DME_or_GNSS_STAR_WEVBE_1C.pdf",
        json_name="EGFF_7_01.json",
        golden_airac="2613",
        prerotate=0,
        pdf_hash="d2a1d13c28e7f7bed2cbb9f5af9538bf6f647b1a11347d9e564ad6e665420ad3",
        is_negative=False,
        neg_type="",
    ),
    ChartSpec(
        slot="3_STAR_Heathrow_rotated",
        pdf_name="EGLL_7_06_RNAV5_DME_DME_or_GNSS_STAR_BARMI_1H_LOGAN_2H.pdf",
        json_name="EGLL_7_06.json",
        golden_airac="2613",
        prerotate=90,
        pdf_hash="331debf6f31313b16748b70e5335f7ae709bc93db74fc56b41891e72b406750f",
        is_negative=False,
        neg_type="",
    ),
    ChartSpec(
        slot="4_IAP_Inverness",
        pdf_name="EGPE_8_01_IAC_ILS_DME_VOR_RWY_05_CAT_A_B.pdf",
        json_name="EGPE_8_01.json",
        golden_airac="2613",
        prerotate=0,
        pdf_hash="30ffa2280f997419c76abaefde91089d5addef14e2b932c3ac0d33f601244cf4",
        is_negative=False,
        neg_type="",
    ),
    ChartSpec(
        slot="5_Control_Zone_Glasgow",
        pdf_name="EGPF_4_01_CONTROL_ZONE_ENTRY_EXIT_LANES_and_VRPS.pdf",
        json_name="EGPF_4_01.json",
        golden_airac="2612",
        prerotate=0,
        pdf_hash="b2af02eee2cdd025bf68b011e513f7692b97bb7118dd5a242f624fff0a1dd4e1",
        is_negative=False,
        neg_type="",
    ),
    ChartSpec(
        slot="6_SID_Glasgow",
        pdf_name="EGPF_6_01_SID_NORBO_JET_AIRCRAFT_ONLY.pdf",
        json_name="EGPF_6_01.json",
        golden_airac="2613",
        prerotate=0,
        pdf_hash="0619fad9b8d35164c06a33c3709a14ddb2b019d8123806817fc04f0ddedd7bfd",
        is_negative=False,
        neg_type="",
    ),
    ChartSpec(
        slot="7_NegA_file_filter",
        pdf_name="EGBJ_8_10_IAP_CODING_TABLES_RNP_RWY_08.pdf",
        json_name="",
        golden_airac="",
        prerotate=0,
        pdf_hash="c3b4d67e2e826a5d95ff547663033462ad71adf2416e6ec4a99153c233ed5b6d",
        is_negative=True,
        neg_type="file_filter",
    ),
    ChartSpec(
        slot="8_NegB_ADC_no_ticks",
        pdf_name="EGAA_2_01_AERODROME_CHART.pdf",
        json_name="",
        golden_airac="",
        prerotate=0,
        pdf_hash="de9574555e641b3f364bc7017077c101fc05df0b5ca53ea84ed9a787c6bddb71",
        is_negative=True,
        neg_type="no_golden",
    ),
]

POSITIVE_CHARTS = [c for c in TIER1_CHARTS if not c.is_negative]  # 6 items
# --- Golden JSON helpers (no network — read from committed zip) -----------

def build_golden_hash_map(
    zip_path: Path = COMMITTED_GOLDEN_ZIP,
) -> Dict[str, Tuple[str, str, int]]:
    """
    Read every JSON in a TeamAvitabGeorefs.zip and return:
        { pdf_sha256_hash: (json_name, airac_id, prerotate) }
    Uses the committed georefs/TeamAvitabGeorefs.zip by default — always
    available offline, no network needed.
    Skips non-JSON entries and entries without the expected path depth.
    """
    hash_map = {}
    with zipfile.ZipFile(zip_path) as z:
        for name in z.namelist():
            if not name.endswith(".json"):
                continue
            parts = name.split("/")
            if len(parts) != 3 or parts[0] not in ("2612", "2613"):
                continue
            airac_id = parts[0]
            json_name = parts[2]
            try:
                data = json.loads(z.read(name))
                calib = data.get("calibration", {})
                if not isinstance(calib, dict):
                    continue
                pdf_hash = calib.get("hash", "")
                prerotate = calib.get("prerotate", 0)
                if pdf_hash and isinstance(prerotate, int):
                    hash_map[pdf_hash] = (json_name, airac_id, prerotate)
            except (json.JSONDecodeError, KeyError, TypeError):
                continue
    return hash_map


def load_golden_calibration(
    json_name: str,
    airac_id: str,
    zip_path: Path = COMMITTED_GOLDEN_ZIP,
) -> dict:
    """
    Return the 'calibration' dict for a specific JSON entry.
    Path inside zip: "{airac_id}/EG/{json_name}"
    Raises KeyError if not found.
    """
    zip_path = zip_path.resolve()
    with zipfile.ZipFile(zip_path) as z:
        name = f"{airac_id}/EG/{json_name}"
        data = json.loads(z.read(name))
        return data["calibration"]


# --- PDF lookup helpers ----------------------------------------------------

# --- Download / cache helpers (used by Tier 2/3/4) -------------------------

def _nats_zip_url(airac_id: str) -> str:
    """Construct the NATS AIP ZIP URL for the given 4-digit AIRAC cycle identifier."""
    from src.airac import Airac
    airac = Airac.from_identifier(airac_id)
    year, cycle = airac.get_year() % 100, airac.get_ordinal()
    return f"{NATS_BASE_URL}AIRAC-{cycle:02d}-{year:02d}.zip"


def ensure_airac_cached(airac_id: str, force: bool = False) -> Optional[Path]:
    """
    Ensure a reorganised AIRAC PDF tree is available. Returns the root path, or None on failure.

    Search / build order:
      1. charts/EG_AIRAC_{airac_id}/ already has *.pdf files → return immediately (no work)
      2. .cache/airac/{airac_id}/ already has *.pdf files and force=False → return immediately
      3. Download ZIP to .cache/airac/{airac_id}/, extract, call reorganise()
      4. Any network or IO exception → return None (caller should pytest.skip)
    """
    local_dir = _local_charts_dir(airac_id)
    cache_dir = airac_cache_dir(airac_id)

    # 1. Local charts/ already populated?
    if local_dir.exists():
        pdfs = list(local_dir.rglob("*.pdf"))
        if pdfs:
            return local_dir

    # 2. Cache already populated?
    if not force and cache_dir.exists():
        pdfs = list(cache_dir.rglob("*.pdf"))
        if pdfs:
            return cache_dir

    # 3. Download and reorganise
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        zip_url = _nats_zip_url(airac_id)
        zip_name = f"AIRAC-{airac_id[-2:]}-{airac_id[:2]}.zip"
        zip_path = cache_dir / zip_name

        # Download
        import requests
        response = requests.get(zip_url, stream=True, timeout=30)
        response.raise_for_status()
        with open(zip_path, "wb") as f:
            for chunk in response.iter_content(chunk_size=8192):
                f.write(chunk)

        # Extract
        import zipfile
        with zipfile.ZipFile(zip_path) as z:
            z.extractall(cache_dir)

        # Reorganise (inline import to avoid circular sys.path)
        sys.path.insert(0, str(REPO_ROOT / "scripts"))
        from reorganise import reorganise
        reorganise(cache_dir)

        return cache_dir

    except Exception:
        return None


def ensure_golden_cached(release: str, force: bool = False) -> Optional[Path]:
    """
    Ensure a TeamAvitabGeorefs.zip for the given release pair is available.
    Returns path to the directory containing TeamAvitabGeorefs.zip, or None on failure.

    For TIER1_GOLDEN_RELEASE ("2612_2613"):
      → Committed georefs/TeamAvitabGeorefs.zip always wins; return its parent immediately.
    For any other release:
      → Check .cache/golden/{release}/TeamAvitabGeorefs.zip; download from GitHub if absent.
      → Returns None on network failure.
    """
    if release == TIER1_GOLDEN_RELEASE:
        return COMMITTED_GOLDEN_ZIP.parent

    cache_dir = golden_cache_dir(release)
    zip_path = cache_dir / "TeamAvitabGeorefs.zip"

    if not force and zip_path.exists():
        return cache_dir

    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        url = GITHUB_RELEASE_URL.format(release=release)
        import requests
        response = requests.get(url, stream=True, timeout=30)
        response.raise_for_status()
        with open(zip_path, "wb") as f:
            for chunk in response.iter_content(chunk_size=8192):
                f.write(chunk)
        return cache_dir
    except Exception:
        return None
def _local_charts_dir(airac_id: str) -> Path:
    """charts/EG_AIRAC_{airac_id}/ — the working copy, may already be populated."""
    return REPO_ROOT / "charts" / f"EG_AIRAC_{airac_id}"


def find_pdf_by_name(pdf_name: str, airac_id: str) -> Optional[Path]:
    """
    Search for a reorganised PDF by its basename in:
      1. charts/EG_AIRAC_{airac_id}/  (local working copy — checked first)
      2. .cache/airac/{airac_id}/     (download cache)
    Returns the first Path found, or None.
    Uses rglob(pdf_name) — O(1) for most filesystems once the index is warm.
    """
    local_dir = _local_charts_dir(airac_id)
    cache_dir = airac_cache_dir(airac_id)

    for root in (local_dir, cache_dir):
        if not root.exists():
            continue
        matches = list(root.rglob(pdf_name))
        if matches:
            return matches[0]
    return None


def verify_pdf_hash(pdf_path: Path, expected_hash: str) -> bool:
    """SHA-256 of pdf_path bytes == expected_hash."""
    return get_pdf_hash(pdf_path) == expected_hash
NEGATIVE_CHARTS = [c for c in TIER1_CHARTS if c.is_negative]      # 2 items


# --- Cache directory helpers -----------------------------------------------

def cache_dir() -> Path:
    """Returns REPO_ROOT/.cache — created on first use by callers."""
    return REPO_ROOT / ".cache"


def airac_cache_dir(airac_id: str) -> Path:
    return cache_dir() / "airac" / airac_id


def golden_cache_dir(release: str) -> Path:
    return cache_dir() / "golden" / release