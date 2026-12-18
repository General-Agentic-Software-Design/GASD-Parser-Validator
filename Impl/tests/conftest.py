"""Shared prerequisites for downstream proof tests."""

import shutil

import pytest


@pytest.fixture(scope="session")
def proof_tools():
    missing = [name for name in ("pox", "lean") if shutil.which(name) is None]
    if missing:
        pytest.skip("Missing proof prerequisites: " + ", ".join(missing))
