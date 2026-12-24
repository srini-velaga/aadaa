"""Where the database settings may point, and which login they name."""

import pytest

from database.connection import maintenance_url
from database.demo import reader_url

HOSTED = "aws-0-us-east-1.pooler.supabase.com"


@pytest.fixture(autouse=True)
def settings(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("POSTGRES_HOST", "PGSSLMODE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("POSTGRES_PORT", "5432")
    monkeypatch.setenv("POSTGRES_DB", "postgres")
    monkeypatch.setenv("POSTGRES_USER", "demo")
    monkeypatch.setenv("POSTGRES_PASSWORD", "synthetic-admin")
    monkeypatch.setenv("DEMO_DB_PASSWORD", "synthetic-demo")


def test_local_by_default() -> None:
    assert maintenance_url().host == "127.0.0.1"
    assert maintenance_url().username == "demo"
    assert reader_url().username == "finance_demo_reader"
    assert reader_url().password == "synthetic-demo"


@pytest.mark.parametrize("mode", [None, "disable", "prefer", "require", "verify-ca"])
def test_remote_needs_a_verified_server(
    monkeypatch: pytest.MonkeyPatch, mode: str | None
) -> None:
    monkeypatch.setenv("POSTGRES_HOST", HOSTED)
    if mode:
        monkeypatch.setenv("PGSSLMODE", mode)
    for url in (maintenance_url, reader_url):
        with pytest.raises(ValueError, match="PGSSLMODE=verify-full"):
            url()


def test_pooler_logins_carry_the_project(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POSTGRES_HOST", HOSTED)
    monkeypatch.setenv("PGSSLMODE", "verify-full")
    monkeypatch.setenv("POSTGRES_USER", "postgres.syntheticref")
    assert maintenance_url().host == HOSTED
    assert maintenance_url().username == "postgres.syntheticref"
    assert reader_url().username == "finance_demo_reader.syntheticref"
