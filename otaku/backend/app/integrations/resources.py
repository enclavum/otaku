"""The integrations as a frontend reaches them (`IntegrationsResource`):
the sites a card is fetched from by a link, which a frontend lists as
it takes one; the drawing presets, which a frontend offers where a
picture is drawn; web search, its ONE key in either frontend — sealed into
its section of integrations.toml and live in the app at once, never
read back out — and otaku's own support desk, a reader's request sent
through the site. The work is the domain's (`app.integrations.services`)."""

from __future__ import annotations

from otaku.backend.app.core.services import App
from otaku.backend.app.integrations import services as domain_integrations
from otaku.backend.app.integrations.schemas import (
    CardSite,
    DrawingPreset,
    WebSearch,
    as_drawing_preset,
)
from otaku.backend.base import Changed, Resource


class IntegrationsResource(Resource):
    """/integrations — what otaku asks of a service besides the model."""

    def __init__(self, app: App) -> None:
        super().__init__(app)
        self.cards = CardSitesResource(app)
        self.drawing_presets = DrawingPresetsResource(app)
        self.web_search = WebSearchResource(app)
        self.support_requests = SupportRequestsResource(app)


class CardSitesResource(Resource):
    """/integrations/cards — the sites a card is fetched from by a link."""

    def list(self) -> tuple[CardSite, ...]:
        """The sites a card's page is fetched from, by name,
        alphabetically: each its hosts, the main one first."""
        sites = domain_integrations.get_card_sites(self._app)
        return tuple(CardSite(name, hosts) for name, hosts in sites.items())


class DrawingPresetsResource(Resource):
    """/integrations/drawing-presets — the ways a picture is drawn."""

    def list(self) -> tuple[DrawingPreset, ...]:
        """The drawing presets in the order a frontend offers them, each
        with why it cannot draw as configured, read from its engine's
        settings and files — never asking the service."""
        presets = domain_integrations.list_drawing_presets(self._app)
        return tuple(as_drawing_preset(name, info) for name, info in presets)


class WebSearchResource(Resource):
    """/integrations/web-search — the web search integration."""

    def get(self) -> WebSearch:
        """Where web search stands — whether it holds a key, never the
        key."""
        return WebSearch(domain_integrations.get_web_search(self._app))

    def update(self, *, api_key: str) -> Changed[WebSearch]:
        """The web search key: sealed into its section (founded where a
        hand edit dropped it), live in the app at once; "" forgets it, and
        forgetting none says so. Raises Refused for a key that could not
        be sealed and a write the file would not take — nothing
        changed."""
        said = domain_integrations.update_web_search(self._app, api_key)
        return Changed(self.get(), said)


class SupportRequestsResource(Resource):
    """/integrations/support-requests — a reader's request to otaku's
    author."""

    def create(self, *, body: str, email: str = "") -> Changed[None]:
        """Send `body`, and `email` where one is given, to otaku's
        author. Raises Refused for an empty or too long body, an address
        that is none, and a request that could not be sent."""
        return Changed(
            None, domain_integrations.create_support_request(self._app, body, email=email)
        )
