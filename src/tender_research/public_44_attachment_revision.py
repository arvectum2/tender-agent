"""Read the canonical notice revision binding emitted by the public 44-FZ parser."""
from urllib.parse import urlsplit


def revision_context(meta: dict | None) -> tuple[int, str, str] | None:
    if not isinstance(meta, dict) or meta.get("source") != "external_public_44fz_detail":
        return None
    raw = meta.get("raw")
    if not isinstance(raw, dict) or raw.get("revision_active") is not True:
        return None
    number = raw.get("revision")
    published = raw.get("revision_publication_timestamp")
    source = raw.get("revision_source_url")
    if (type(number) is not int or number <= 0
            or not isinstance(published, str) or not published.strip()
            or not isinstance(source, str)):
        return None
    try:
        url = urlsplit(source)
        if (url.scheme != "https" or url.hostname != "zakupki.gov.ru"
                or url.username is not None or url.password is not None or url.port not in (None, 443)):
            return None
    except ValueError:
        return None
    return number, published, source
