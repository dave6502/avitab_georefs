#!/usr/bin/env python3
"""
Pytest configuration for the 4-tier test pyramid.

Registers the four markers and adds Tier-4 CLI options.
"""

import pytest


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "quick: Tier 1 — 8 pinned charts, no network required if charts/ present"
    )
    config.addinivalue_line(
        "markers", "current: Tier 2 — all charts from the latest downloadable AIRAC cycle"
    )
    config.addinivalue_line(
        "markers", "all_live: Tier 3 — all charts across all live AIRAC cycles on NATS AIP"
    )
    config.addinivalue_line(
        "markers", "local: Tier 4 — local 4-year archive (requires --pdfs and --golden)"
    )


def pytest_addoption(parser):
    parser.addoption(
        "--pdfs",
        action="store",
        default=None,
        help="Path to local PDF archive (Tier 4). Overrides NATS_LOCAL_PDFS env var.",
    )
    parser.addoption(
        "--golden",
        action="store",
        default=None,
        help="Path to local golden JSON directory (Tier 4). Overrides NATS_LOCAL_GOLDEN env var.",
    )