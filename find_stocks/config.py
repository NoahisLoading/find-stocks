"""Konfiguration laden (Gebühren, Horizonte, Filter) und Datenverzeichnis bestimmen."""
from __future__ import annotations

import copy
import os
from functools import lru_cache
from pathlib import Path

import yaml

_PKG_CONFIG = Path(__file__).parent / "config"


def home_dir() -> Path:
    """Verzeichnis für Datenbank und Cache. Überschreibbar mit FIND_STOCKS_HOME."""
    path = Path(os.environ.get("FIND_STOCKS_HOME", Path.home() / ".find_stocks"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def _load(name: str) -> dict:
    """Lädt die Paket-Konfiguration und überlagert sie mit einer Datei im Datenverzeichnis."""
    with open(_PKG_CONFIG / name, encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    user_file = Path(os.environ.get("FIND_STOCKS_HOME", Path.home() / ".find_stocks")) / name
    if user_file.exists():
        with open(user_file, encoding="utf-8") as fh:
            data = _merge(data, yaml.safe_load(fh) or {})
    return data


def _merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


@lru_cache(maxsize=1)
def settings() -> dict:
    return _load("settings.yaml")


@lru_cache(maxsize=1)
def brokers() -> dict:
    return _load("brokers.yaml")


def horizon(name: str) -> dict:
    hz = settings()["horizons"]
    if name not in hz:
        raise ValueError(f"Unbekannter Horizont '{name}'. Erlaubt: {', '.join(hz)}")
    return hz[name]
