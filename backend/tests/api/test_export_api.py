import io
import os
import tempfile
import zipfile

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.services.export import ExportService
from tests.api.conftest import fake_factory

RANGE = {"start": "2026-12-01T00:00:00", "end": "2026-12-02T12:30:00"}


def test_export_zip_download(client):
    r = client.get("/api/export.zip", params={**RANGE, "include": ["events", "devices"]})
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/zip"
    assert (
        r.headers["content-disposition"]
        == 'attachment; filename="netpulse-export-20261201-0000-20261202-1230.zip"'
    )
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert "README.txt" in names
    assert "events.csv" in names and "devices.csv" in names
    assert "status-history.csv" not in names


def test_export_needs_a_part(client):
    r = client.get("/api/export.zip", params=RANGE)
    assert r.status_code == 422
    assert r.json()["detail"] == "choose at least one file to export"


def test_export_bad_range(client):
    r = client.get(
        "/api/export.zip",
        params={"start": RANGE["end"], "end": RANGE["start"], "include": ["events"]},
    )
    assert r.status_code == 422
    assert r.json()["detail"] == "start must be before end"


@pytest.mark.parametrize(
    "start,end",
    [
        ("0001-01-01T00:00:00+08:00", "2026-12-02T12:30:00"),
        ("2026-12-01T00:00:00", "9999-12-31T23:59:00Z"),
    ],
)
def test_export_dates_out_of_limits(client, start, end):
    r = client.get("/api/export.zip", params={"start": start, "end": end, "include": ["events"]})
    assert r.status_code == 422
    assert r.json()["detail"] == "dates must be between 1970 and 2100"


def test_export_unknown_part(client):
    r = client.get("/api/export.zip", params={**RANGE, "include": ["passwords"]})
    assert r.status_code == 422


def test_export_rejects_foreign_host(client):
    r = client.get(
        "/api/export.zip",
        params={**RANGE, "include": ["events"]},
        headers={"Host": "evil.example"},
    )
    assert r.status_code == 400


@pytest.fixture
def tracked(monkeypatch):
    """Records the path of every temporary file the export creates."""
    paths: list[str] = []
    real = tempfile.NamedTemporaryFile

    def recording(*args, **kwargs):
        f = real(*args, **kwargs)
        paths.append(f.name)
        return f

    monkeypatch.setattr(tempfile, "NamedTemporaryFile", recording)
    return paths


def test_temp_file_removed(settings, client, tracked, monkeypatch):
    params = {**RANGE, "include": ["events"]}

    # a normal download
    assert client.get("/api/export.zip", params=params).status_code == 200
    assert len(tracked) == 1
    assert not os.path.exists(tracked[0])

    # a malformed Range header: FileResponse answers 400 without running `background`
    r = client.get("/api/export.zip", params=params, headers={"Range": "bytes=abc"})
    assert r.status_code == 400
    assert len(tracked) == 2
    assert not os.path.exists(tracked[1])

    # a failed build
    async def boom(self, *args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(ExportService, "write_zip", boom)
    app = create_app(settings, factory=fake_factory(), start_monitor=False)
    with TestClient(app, base_url="http://localhost", raise_server_exceptions=False) as c:
        assert c.get("/api/export.zip", params=params).status_code == 500
    assert len(tracked) == 3
    assert not os.path.exists(tracked[2])


def test_locked_temp_file_does_not_break_download(client, tracked, monkeypatch):
    real = os.unlink

    def locked(path, *args, **kwargs):
        if path in tracked:
            raise PermissionError(13, "in use")
        return real(path, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", locked)
    r = client.get("/api/export.zip", params={**RANGE, "include": ["events"]})
    assert r.status_code == 200
    assert "README.txt" in zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    monkeypatch.undo()
    for path in tracked:
        if os.path.exists(path):
            os.unlink(path)
