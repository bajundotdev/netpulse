import logging

import pytest

from app.config import Settings


@pytest.mark.parametrize(
    "raw,expected", [("30", 30), ("1", 1), ("365", 365), ("0", 14), ("abc", 14), ("999", 14), ("", 14)]
)
def test_traffic_days_env(monkeypatch, raw, expected):
    monkeypatch.setenv("NETPULSE_TRAFFIC_DAYS", raw)
    assert Settings.from_env().traffic_days == expected


def test_traffic_days_default_and_warning(monkeypatch, caplog):
    monkeypatch.delenv("NETPULSE_TRAFFIC_DAYS", raising=False)
    assert Settings.from_env().traffic_days == 14
    monkeypatch.setenv("NETPULSE_TRAFFIC_DAYS", "abc")
    with caplog.at_level(logging.WARNING):
        Settings.from_env()
    assert "NETPULSE_TRAFFIC_DAYS" in caplog.text
