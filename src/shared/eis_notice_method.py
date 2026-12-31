"""Pure native EIS 44-FZ XML notice type to source-specific method mapping.

Callers must independently validate namespace, document identity, law and
archive custody. This is not legal/current status or HTML discovery evidence.
"""

OFFICIAL_44_NOTICE_METHODS = {
    "epNotificationEF2020": "COMPETITIVE_ELECTRONIC_AUCTION",
    "epNotificationEZK2020": "COMPETITIVE_ELECTRONIC_QUOTATIONS",
    "epNotificationEOK2020": "COMPETITIVE_OPEN_ELECTRONIC_COMPETITION",
}


def verified_44_notice_method(law: str, document_type: str) -> str | None:
    """Map only a caller-verified 44-FZ XML notice; unknown types remain unknown."""
    return OFFICIAL_44_NOTICE_METHODS.get(document_type) if law == "44fz" else None
