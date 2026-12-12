#!/bin/bash
# Läuft einmal beim ersten Start der Datenbank (docker-entrypoint-initdb.d).
# find_stocks_owner besitzt Schema und Tabellen; find_stocks_app ist die Rolle von web und worker:
# kein Superuser, kein BYPASSRLS, sonst griffe die Zeilen-Sperre (Row-Level-Security) nicht.
set -euo pipefail
: "${FS_OWNER_PASSWORD:?fehlt}" "${FS_APP_PASSWORD:?fehlt}"
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
     -v owner_pw="$FS_OWNER_PASSWORD" -v app_pw="$FS_APP_PASSWORD" <<'SQL'
CREATE ROLE find_stocks_owner LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE PASSWORD :'owner_pw';
CREATE ROLE find_stocks_app LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE PASSWORD :'app_pw';
REVOKE ALL ON SCHEMA public FROM PUBLIC;
ALTER SCHEMA public OWNER TO find_stocks_owner;
GRANT CONNECT ON DATABASE find_stocks TO find_stocks_owner, find_stocks_app;
SQL
