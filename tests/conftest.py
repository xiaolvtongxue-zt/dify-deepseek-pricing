"""The default test run never reads external rates or credentials."""

import pytest


@pytest.fixture(autouse=True)
def offline_catalog(monkeypatch):
    import httpx
    from models import catalog

    monkeypatch.setattr(catalog, "catalog", catalog.Catalog())

    def offline(*args, **kwargs):
        raise OSError("offline rate test")

    monkeypatch.setattr(httpx, "stream", offline)
