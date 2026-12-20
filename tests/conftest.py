"""Fixtures for HA Family Chores tests."""

import pytest

pytest_plugins = "pytest_homeassistant_custom_component"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture(autouse=True)
def allow_test_ha_version(request, monkeypatch):
    """The newest test harness is HA 2026.10; the integration needs 2026.11. Lower the bar for tests,
    except the test that checks the bar itself."""
    if "real_min_version" not in request.keywords:
        monkeypatch.setattr("custom_components.ha_family_chores.MIN_HA_VERSION", "2026.8.0")
