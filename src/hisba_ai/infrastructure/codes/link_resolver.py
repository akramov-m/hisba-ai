"""Maps a URL from a QR code to a tracked site by its host name."""

from collections.abc import Mapping
from urllib.parse import urlsplit, urlunsplit

from hisba_ai.domain.product import ProductRef


class HostLinkResolver:
    """``{"idea.uz": "idea"}`` matches ``idea.uz``, ``www.idea.uz`` and ``m.idea.uz``.

    hisba-main matches the canonical URL against the product URLs the crawler stored.
    Site-specific id parsing can be added later as another ``LinkResolver`` without touching
    this class.
    """

    def __init__(self, site_hosts: Mapping[str, str]) -> None:
        self._hosts = {h.lower().removeprefix("www."): code for h, code in site_hosts.items()}

    @property
    def site_codes(self) -> list[str]:
        return sorted(set(self._hosts.values()))

    def resolve(self, text: str) -> ProductRef | None:
        candidate = text.strip()
        if "://" not in candidate:
            candidate = f"https://{candidate}"
        try:
            parts = urlsplit(candidate)
        except ValueError:
            return None
        host = (parts.hostname or "").lower()
        if not host or parts.scheme not in {"http", "https"}:
            return None

        site = self._site_for(host)
        if site is None:
            return None
        # Canonical form (https, no "www.", no fragment) so the same page printed in different
        # ways resolves to one URL. hisba-main compares it the same way (see AGENTS.md).
        netloc = parts.netloc.lower().removeprefix("www.")
        url = urlunsplit(("https", netloc, parts.path or "/", parts.query, ""))
        return ProductRef(site_code=site, url=url)

    def _site_for(self, host: str) -> str | None:
        for known, code in self._hosts.items():
            if host == known or host.endswith(f".{known}"):
                return code
        return None
