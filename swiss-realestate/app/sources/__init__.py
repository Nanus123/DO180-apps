"""Source adapter registry."""

from __future__ import annotations

import logging
from urllib.parse import parse_qsl

from ..config import Settings
from .base import PLATFORM_LABELS, RawListing, SourceAdapter, platform_label
from .demo import DemoSource
from .feed import FeedSource
from .flatfox import FlatfoxSource

log = logging.getLogger(__name__)

__all__ = ["PLATFORM_LABELS", "RawListing", "SourceAdapter", "platform_label", "build_sources"]


def build_sources(settings: Settings, names: list[str] | None = None) -> list[SourceAdapter]:
    adapters: list[SourceAdapter] = []
    for name in names or settings.sources:
        if name == "demo":
            adapters.append(DemoSource(settings.demo_listings, settings.demo_seed))
        elif name == "flatfox" and not FeedSource.from_env("flatfox"):
            adapters.append(FlatfoxSource(settings.flatfox_max_pages, delay_s=settings.request_delay_s,
                                          extra_params=dict(parse_qsl(settings.flatfox_params))))
        else:
            feed = FeedSource.from_env(name)
            if feed is None:
                log.warning("Quelle '%s' übersprungen: FEED_%s_URL ist nicht gesetzt.", name, name.upper())
                continue
            adapters.append(feed)
    return adapters
