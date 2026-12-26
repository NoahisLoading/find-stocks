"""Freien Arbeitsspeicher ans System zurückgeben."""
from __future__ import annotations

import ctypes
import gc


def freigeben() -> None:
    """Nach dem Verwerfen großer Tabellen aufrufen. glibc behält freigegebenen Speicher sonst für sich (gemessen: von
    1,8 GB verworfenem Scan-Kontext blieben 1,6 GB belegt), und der Container stößt ans Speicherlimit."""
    gc.collect()
    try:
        ctypes.CDLL(None).malloc_trim(0)
    except (AttributeError, OSError):   # macOS ohne Docker und Alpine kennen die Funktion nicht
        pass
