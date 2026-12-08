"""Exact DNS host normalization shared by the traffic adapter and its mitmdump addon.

Stdlib-only: mitmdump imports it beside capture_addon.py from the same directory.
"""

import re

LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def exact_host(value):
    """Lowercase exact DNS host, or None: no wildcards, URLs, ports, suffixes or IP ranges."""
    if not isinstance(value, str) or len(value) > 253:
        return None
    value = value.lower()
    if not all(LABEL.fullmatch(label) for label in value.split(".")):
        return None
    return value
