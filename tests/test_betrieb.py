"""Server-Betrieb (Phase G): migrate als Besitzer, danach web/worker als App-Rolle ohne Schema-Änderungen."""
import os

import pytest

from find_stocks import betrieb, db, mandanten, portfolio

pytestmark = pytest.mark.skipif(not os.environ.get("FIND_STOCKS_TEST_PG"), reason="nur mit Postgres")

APP = "find_stocks_app_test"


def test_migrate_then_app_role_works_without_ddl(home, monkeypatch):
    owner = db.connect()
    raw = owner._raw
    if not raw.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (APP,)).fetchone():
        raw.execute(f"CREATE ROLE {APP} NOSUPERUSER NOBYPASSRLS")
    tables = betrieb.migrate(owner, APP)
    assert {"profiles", "positions", "user_state", "user_rules"} <= set(tables)
    with pytest.raises(ValueError):
        betrieb.migrate(owner, "x; DROP TABLE users")
    owner.close()

    url = db.database_url().replace("-capp.user_id=local", f"-capp.user_id= -crole={APP}")
    monkeypatch.setenv("FIND_STOCKS_DATABASE_URL", url)
    monkeypatch.setenv("FIND_STOCKS_DB_MIGRATE", "0")
    app = db.connect()                       # ohne DDL: würde als App-Rolle sonst an ALTER TABLE scheitern
    betrieb.check_app_role(app)              # App-Rolle ist sicher
    with mandanten.as_customer(app, "kunde-1"):
        portfolio.create_profile(app, "Depot", 1000, "tr", "bestpreis")
    with mandanten.as_customer(app, "kunde-2"):
        assert portfolio.list_profiles(app) == []
    app.set_user(None)
    assert app.execute("SELECT COUNT(*) FROM profiles").fetchone()[0] == 0   # ohne Kunde: nichts
    app.close()
