"""The version the app reports (and the pages reload on) matches the add-on's."""

import re
from pathlib import Path

import app


def test_reported_version_matches_the_add_on_version():
    config = (Path(__file__).parent.parent / "energy_manager" / "config.yaml").read_text()
    assert re.search(r'^version: "([^"]+)"', config, re.M).group(1) == app.__version__
