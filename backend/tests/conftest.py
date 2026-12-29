
"""Shared pytest configuration for API tests."""

import pytest

from app.api.auth import current_user
from app.main import app


@pytest.fixture(autouse=True)
def isolate_authentication_for_functional_api_tests(request, monkeypatch):
    """Keep trial and voice functional tests independent of account authentication.

    Authentication and CSRF behaviour are tested separately in test_auth.py
    and test_release.py. This override applies only to tests whose purpose is
    trial/voice functionality, not authentication.
    """
    module_name = request.module.__name__.rsplit(".", 1)[-1]

    anonymous_modules = {
        "test_trials",
        "test_reliability",
        "test_voice",
    }

    if module_name in anonymous_modules:
        monkeypatch.setitem(
            app.dependency_overrides,
            current_user,
            lambda: None,
        )

    yield
