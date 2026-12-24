"""Fixtures for the tests that run inside a real Home Assistant.

They need `pytest-homeassistant-custom-component`, which brings Home Assistant with it.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

from fake_cooker import FakeCooker  # noqa: E402

DOMAIN = "tokit_induction_cooker"


@pytest.fixture(autouse=True)
def _custom_integrations(request: pytest.FixtureRequest) -> None:
    """Let Home Assistant load this integration. Skipped for tests that don't use Home Assistant."""
    if "hass" in request.fixturenames:
        request.getfixturevalue("enable_custom_integrations")


@pytest.fixture(autouse=True)
def _nothing_deprecated(caplog: pytest.LogCaptureFixture):
    """Home Assistant names an integration that uses something on its way out. Each one breaks in a later release."""
    yield
    said = [record.getMessage() for when in ("setup", "call") for record in caplog.get_records(when)]
    assert [text for text in said if DOMAIN in text and ("deprecat" in text.lower() or "Detected" in text)] == []


@pytest.fixture
def cooker(socket_enabled: None, monkeypatch: pytest.MonkeyPatch):
    """A pretend cooker on a local port, with the integration pointed at it."""
    from custom_components.tokit_induction_cooker import miio

    with FakeCooker() as fake:
        monkeypatch.setattr(miio, "PORT", fake.port)
        yield fake
