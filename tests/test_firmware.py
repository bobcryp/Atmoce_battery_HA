"""Tests for the firmware update lookup: campaigns, portal calls, entities."""
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.atmoce.firmware import (
    PACKAGE_GATEWAY,
    PACKAGE_MICROINVERTER,
    applies_here,
    build_offers,
    candidate_campaigns,
    version_key,
    versions,
)
from custom_components.atmoce.update import (
    AtmoceGatewayFirmwareUpdate,
    AtmoceMicroinverterFirmwareUpdate,
)
from custom_components.atmoce.web_client import AtmoceWebClient

STATION = 23451
FRANCE = "250"

# Shapes of real campaigns read from the portal (December 2026), trimmed.
NORDIC_MI = {
    "id": 59, "packageType": 2, "status": 1, "valid": True,
    "sourceVersion": "01.02.00.00.12,01.02.00.00.13,01.02.00.00.17,01.02.00.00.07",
    "targetVersion": "01.02.00.01.16",
    "description": "Software package for 2in1 micro inverter",
}
FRENCH_MI = {
    "id": 22, "packageType": 2, "status": 1, "valid": True,
    "sourceVersion": "01.02.00.00.07,01.02.00.00.08,01.02.00.00.10",
    "targetVersion": "01.02.00.01.16",
    "description": "Software package for 2in1 micro inverter",
}
STATIONS_GATEWAY = {
    "id": 74, "packageType": 1, "status": 1, "valid": True,
    "sourceVersion": "01.01.00.30.11,01.02.00.01.15,01.02.00.01.17",
    "targetVersion": "01.02.00.03.08",
    "description": "Software package for SCU\nSCU Ver:01.02.00.03.08",
}
DETAILS = {
    59: {"ranges": {"rangeType": 1, "ranges": ["208", "246", "276", "040"]}},
    22: {"ranges": {"rangeType": 1, "ranges": ["250", "380"]}},
    74: {"ranges": {"rangeType": 0, "ranges": ["1", "2", "32768"]}},
}
INSTALLED = {
    PACKAGE_GATEWAY: {"01.02.00.01.17"},
    PACKAGE_MICROINVERTER: {"01.02.00.00.17", "01.02.00.00.13"},
}


class TestHelpers:
    def test_versions_split_and_strip(self):
        assert versions(" 01.02.00.00.13, 01.02.00.00.17,,") == {
            "01.02.00.00.13", "01.02.00.00.17",
        }
        assert versions(None) == set()

    def test_version_key_orders_numerically(self):
        assert version_key("01.02.00.01.19") > version_key("01.02.00.01.16")
        assert version_key("01.02.00.03.08") > version_key("01.02.00.01.17")


class TestCandidates:
    def test_keeps_campaigns_for_installed_versions(self):
        found = candidate_campaigns([NORDIC_MI, FRENCH_MI, STATIONS_GATEWAY], INSTALLED)
        assert [c["id"] for c in found] == [59, 74]

    def test_skips_unpublished_and_invalid(self):
        assert candidate_campaigns([{**NORDIC_MI, "status": 0}], INSTALLED) == []
        assert candidate_campaigns([{**NORDIC_MI, "valid": False}], INSTALLED) == []

    def test_package_type_must_match(self):
        as_gateway = {**NORDIC_MI, "packageType": PACKAGE_GATEWAY}
        assert candidate_campaigns([as_gateway], INSTALLED) == []


class TestRanges:
    def test_country(self):
        assert applies_here(DETAILS[22], STATION, FRANCE)
        assert not applies_here(DETAILS[59], STATION, FRANCE)
        assert not applies_here(DETAILS[22], STATION, None)

    def test_station(self):
        assert not applies_here(DETAILS[74], STATION, FRANCE)
        assert applies_here({"ranges": {"rangeType": 0, "ranges": [STATION]}}, STATION, None)

    def test_unknown_range_type_is_not_an_offer(self):
        assert not applies_here({"ranges": {"rangeType": 7, "ranges": ["250"]}}, STATION, FRANCE)
        assert not applies_here({}, STATION, FRANCE)


class TestOffers:
    def test_real_situation_offers_nothing(self):
        """December 2026: the French installation is in no campaign's range."""
        campaigns = candidate_campaigns([NORDIC_MI, FRENCH_MI, STATIONS_GATEWAY], INSTALLED)
        assert build_offers(campaigns, DETAILS, STATION, FRANCE) == {}

    def test_offer_when_country_included(self):
        details = {59: {"ranges": {"rangeType": 1, "ranges": ["250"]}}}
        offers = build_offers([NORDIC_MI], details, STATION, FRANCE)
        assert offers[(PACKAGE_MICROINVERTER, "01.02.00.00.13")] == {
            "version": "01.02.00.01.16",
            "summary": "Software package for 2in1 micro inverter",
        }
        assert (PACKAGE_MICROINVERTER, "01.02.00.00.17") in offers

    def test_offer_when_station_listed(self):
        details = {74: {"ranges": {"rangeType": 0, "ranges": [str(STATION)]}}}
        offers = build_offers([STATIONS_GATEWAY], details, STATION, FRANCE)
        assert offers[(PACKAGE_GATEWAY, "01.02.00.01.17")]["version"] == "01.02.00.03.08"

    def test_newest_target_wins(self):
        newer = {**NORDIC_MI, "id": 60, "targetVersion": "01.02.00.01.19"}
        details = {
            59: {"ranges": {"rangeType": 1, "ranges": ["250"]}},
            60: {"ranges": {"rangeType": 1, "ranges": ["250"]}},
        }
        for order in ([NORDIC_MI, newer], [newer, NORDIC_MI]):
            offers = build_offers(order, details, STATION, FRANCE)
            assert offers[(PACKAGE_MICROINVERTER, "01.02.00.00.17")]["version"] == "01.02.00.01.19"

    def test_no_offer_to_the_same_version(self):
        same = {**NORDIC_MI, "sourceVersion": "01.02.00.01.16"}
        details = {59: {"ranges": {"rangeType": 1, "ranges": ["250"]}}}
        assert build_offers([same], details, STATION, FRANCE) == {}


# ── Portal client ─────────────────────────────────────────────────────────────
def _paged(rows, total_page=1):
    return {"success": True, "data": {"data": rows, "totalPage": total_page}}


class TestWebClient:
    @pytest.mark.asyncio
    async def test_campaigns_read_every_page(self):
        client = AtmoceWebClient("me@example.com", "pw")
        client._async_post = AsyncMock(side_effect=[_paged([{"id": 1}], 2), _paged([{"id": 2}], 2)])
        assert [c["id"] for c in await client.async_list_upgrade_campaigns()] == [1, 2]
        assert client._async_post.call_args_list[1].args[1]["pageNum"] == 2

    @pytest.mark.asyncio
    async def test_failed_page_raises(self):
        client = AtmoceWebClient("me@example.com", "pw")
        client._async_post = AsyncMock(return_value={"success": False, "msg": "No access."})
        with pytest.raises(ValueError):
            await client.async_list_upgrade_campaigns()

    @pytest.mark.asyncio
    async def test_country_code_from_name(self):
        client = AtmoceWebClient("me@example.com", "pw")
        client._async_post = AsyncMock(side_effect=[
            _paged([{"stationId": STATION, "country": "France", "sn": "ES1"}]),
            {"success": True, "data": {"list": [
                {"name": "Albania", "abbr": "Albania", "code": "008"},
                {"name": "France", "abbr": "France", "code": "250"},
            ]}},
        ])
        assert await client.async_get_country_code(STATION) == "250"

    @pytest.mark.asyncio
    async def test_country_code_unknown(self):
        client = AtmoceWebClient("me@example.com", "pw")
        client._async_post = AsyncMock(return_value=_paged([]))
        assert await client.async_get_country_code(STATION) is None


# ── Coordinator and entities ──────────────────────────────────────────────────
@pytest.fixture
def web_coordinator(coordinator):
    coordinator._web_email = "me@example.com"
    coordinator._web_password = "pw"
    coordinator._station_id = STATION
    coordinator.firmware_version = "01.02.00.01.17"
    coordinator._mi_data = [
        {"serial_number": "ES1", "firmware": "01.02.00.00.17", "channels": []},
        {"serial_number": "ES2", "firmware": "01.02.00.00.13", "channels": []},
    ]
    coordinator.async_update_listeners = MagicMock()
    client = MagicMock()
    client.async_get_country_code = AsyncMock(return_value=FRANCE)
    client.async_list_upgrade_campaigns = AsyncMock(
        return_value=[NORDIC_MI, FRENCH_MI, STATIONS_GATEWAY]
    )
    client.async_get_upgrade_campaign = AsyncMock(side_effect=lambda i: DETAILS[i])
    coordinator._web_client = client
    return coordinator


class TestCoordinator:
    def test_installed_firmware(self, web_coordinator):
        assert web_coordinator.installed_firmware() == INSTALLED

    def test_needs_web_login(self, coordinator):
        assert not coordinator.firmware_check_available

    @pytest.mark.asyncio
    async def test_load_reads_only_candidate_details(self, web_coordinator):
        await web_coordinator.async_load_firmware_offers()
        client = web_coordinator._web_client
        assert sorted(c.args[0] for c in client.async_get_upgrade_campaign.call_args_list) == [59, 74]
        assert web_coordinator.firmware_offers == {}
        web_coordinator.async_update_listeners.assert_called_once()

    @pytest.mark.asyncio
    async def test_country_read_once(self, web_coordinator):
        await web_coordinator.async_load_firmware_offers()
        await web_coordinator.async_load_firmware_offers()
        web_coordinator._web_client.async_get_country_code.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_failure_keeps_last_answer(self, web_coordinator):
        web_coordinator.firmware_offers = {(2, "x"): {"version": "y", "summary": ""}}
        web_coordinator._web_client.async_list_upgrade_campaigns = AsyncMock(
            side_effect=ValueError("down")
        )
        await web_coordinator.async_load_firmware_offers()
        assert web_coordinator.firmware_offers == {(2, "x"): {"version": "y", "summary": ""}}


class TestEntities:
    def test_unknown_before_first_check(self, web_coordinator):
        entity = AtmoceGatewayFirmwareUpdate(web_coordinator)
        assert entity.installed_version == "01.02.00.01.17"
        assert entity.latest_version is None

    def test_up_to_date_when_nothing_offered(self, web_coordinator):
        web_coordinator.firmware_offers = {}
        entity = AtmoceGatewayFirmwareUpdate(web_coordinator)
        assert entity.latest_version == entity.installed_version
        assert entity.release_summary is None

    def test_microinverter_offer(self, web_coordinator):
        web_coordinator.firmware_offers = {
            (PACKAGE_MICROINVERTER, "01.02.00.00.13"): {
                "version": "01.02.00.01.16", "summary": "x" * 300,
            },
        }
        old = AtmoceMicroinverterFirmwareUpdate(web_coordinator, "ES2", "gw")
        current = AtmoceMicroinverterFirmwareUpdate(web_coordinator, "ES1", "gw")
        assert old.installed_version == "01.02.00.00.13"
        assert old.latest_version == "01.02.00.01.16"
        assert len(old.release_summary) == 255
        assert current.latest_version == "01.02.00.00.17"
        assert old.unique_id == "ES2_firmware_update"

    def test_gateway_unknown_version(self, web_coordinator):
        web_coordinator.firmware_version = "unknown"
        web_coordinator.firmware_offers = {}
        entity = AtmoceGatewayFirmwareUpdate(web_coordinator)
        assert entity.installed_version is None
        assert entity.latest_version is None

    def test_missing_microinverter_unavailable(self, web_coordinator):
        entity = AtmoceMicroinverterFirmwareUpdate(web_coordinator, "ES9", "gw")
        web_coordinator.last_update_success = True
        assert entity.available is False
        assert entity.installed_version is None
