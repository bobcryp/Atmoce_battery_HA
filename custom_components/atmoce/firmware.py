"""Which firmware updates the Atmoce cloud would push to this installation.

The web portal lists every upgrade campaign Atmoce runs, and an owner login
can read them: each one says which package type it is for, which installed
versions it upgrades, to what, and where it applies. A gateway that is online
gets them pushed; one kept off the internet never hears of them. This module
works out, from those campaigns, what the cloud would offer each device here,
so Home Assistant can show it without the gateway going online.

Seen on the portal (December 2026), undocumented:
  packageType   1 = gateway, 2 = microinverter (3 battery, 4 backup box ...)
  status        1 = published
  sourceVersion comma-separated list of the versions it upgrades
  ranges        rangeType 1: ISO 3166 numeric country codes ("250" = France)
                rangeType 0: station ids
"""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any

PACKAGE_GATEWAY = 1
PACKAGE_MICROINVERTER = 2

RANGE_STATIONS = 0
RANGE_COUNTRIES = 1

CAMPAIGN_PUBLISHED = 1


def versions(text: str | None) -> set[str]:
    """The versions of a comma-separated sourceVersion."""
    return {v.strip() for v in (text or "").split(",") if v.strip()}


def version_key(version: str) -> tuple[int, ...]:
    """Sort key of a dotted version such as 01.02.00.01.16."""
    return tuple(int(p) if p.isdigit() else 0 for p in version.split("."))


def candidate_campaigns(
    campaigns: Iterable[dict[str, Any]], installed: dict[int, set[str]]
) -> list[dict[str, Any]]:
    """Published campaigns that upgrade a version installed here.

    Only these are worth reading in detail to check where they apply.
    """
    return [
        c
        for c in campaigns
        if c.get("status") == CAMPAIGN_PUBLISHED
        and c.get("valid", True)
        and installed.get(c.get("packageType"), set()) & versions(c.get("sourceVersion"))
    ]


def applies_here(
    detail: dict[str, Any], station_id: int, country_code: str | None
) -> bool:
    """Whether a campaign's ranges include this station or its country."""
    ranges = detail.get("ranges") or {}
    values = {str(v) for v in ranges.get("ranges") or []}
    if ranges.get("rangeType") == RANGE_COUNTRIES:
        return country_code is not None and country_code in values
    if ranges.get("rangeType") == RANGE_STATIONS:
        return str(station_id) in values
    # An unknown kind of range: better to show nothing than a false offer.
    return False


def build_offers(
    campaigns: Iterable[dict[str, Any]],
    details: dict[int, dict[str, Any]],
    station_id: int,
    country_code: str | None,
) -> dict[tuple[int, str], dict[str, str]]:
    """The update offered for each (package type, installed version).

    When two campaigns upgrade the same version, the newest target wins.
    """
    offers: dict[tuple[int, str], dict[str, str]] = {}
    for campaign in campaigns:
        detail = details.get(campaign.get("id"))
        target = campaign.get("targetVersion")
        if not detail or not target or not applies_here(detail, station_id, country_code):
            continue
        for source in versions(campaign.get("sourceVersion")):
            if source == target:
                continue
            key = (campaign.get("packageType"), source)
            current = offers.get(key)
            if current is None or version_key(target) > version_key(current["version"]):
                offers[key] = {
                    "version": target,
                    "summary": (campaign.get("description") or "").strip(),
                }
    return offers
