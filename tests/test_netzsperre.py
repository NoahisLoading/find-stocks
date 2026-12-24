"""Die Netzsperre aus conftest.py greift wirklich: über Pythons Sockets und über curl_cffi (yfinance)."""
import socket
import urllib.request

import pytest


def test_socket_und_dns_nach_draussen_gesperrt(kein_netz):
    with pytest.raises(OSError, match="gesperrt"):
        socket.create_connection(("192.0.2.1", 443), timeout=1)      # Dokumentations-Adresse (RFC 5737)
    with pytest.raises(OSError, match="gesperrt"):
        socket.getaddrinfo("query1.finance.yahoo.com", 443)
    with pytest.raises(OSError):
        urllib.request.urlopen("https://example.org", timeout=1)
    assert len(kein_netz) >= 3
    kein_netz.clear()   # Versuche waren hier Absicht


def test_curl_cffi_gesperrt(kein_netz):
    from curl_cffi import requests
    with pytest.raises(Exception, match="gesperrt"):
        requests.get("https://query1.finance.yahoo.com/", timeout=1)
    assert kein_netz == ["curl_cffi (yfinance)"]
    kein_netz.clear()


def test_lokaler_server_bleibt_erreichbar():
    srv = socket.create_server(("127.0.0.1", 0))
    try:
        socket.create_connection(srv.getsockname(), timeout=1).close()
    finally:
        srv.close()
