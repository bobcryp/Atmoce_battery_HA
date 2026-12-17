"""Firmware update entities for the gateway and each microinverter.

They only tell: the update is still installed through Atmoce's cloud (the
gateway has to be online), so there is no install action here. The latest
version is the one the cloud would push to this installation, as worked out in
firmware.py, which is the point for a gateway kept off the internet.
"""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.components.update import UpdateDeviceClass, UpdateEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import AtmoceCoordinator
from .firmware import PACKAGE_GATEWAY, PACKAGE_MICROINVERTER
from .sensor import _device_info, gateway_device_id, mi_device_info

# Campaigns change every few weeks; twice a day is plenty.
FIRMWARE_CHECK_INTERVAL = timedelta(hours=12)

# Home Assistant caps release_summary at 255 characters.
_SUMMARY_MAX = 255


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: AtmoceCoordinator = hass.data[DOMAIN][entry.entry_id]
    if not coordinator.firmware_check_available:
        return

    async_add_entities([AtmoceGatewayFirmwareUpdate(coordinator)])

    known: set[str] = set()

    @callback
    def _add_new_microinverters() -> None:
        new = [mi["serial_number"] for mi in coordinator.microinverters]
        new = [serial for serial in new if serial not in known]
        if not new:
            return
        known.update(new)
        gateway_id = gateway_device_id(hass, entry, coordinator.serial_number)
        async_add_entities(
            AtmoceMicroinverterFirmwareUpdate(coordinator, serial, gateway_id)
            for serial in new
        )

    _add_new_microinverters()
    entry.async_on_unload(coordinator.async_add_listener(_add_new_microinverters))

    async def _async_check(_now: Any = None) -> None:
        await coordinator.async_load_firmware_offers()

    entry.async_create_background_task(hass, _async_check(), "atmoce_firmware_check")
    entry.async_on_unload(
        async_track_time_interval(hass, _async_check, FIRMWARE_CHECK_INTERVAL)
    )


class _AtmoceFirmwareUpdate(CoordinatorEntity[AtmoceCoordinator], UpdateEntity):
    """Installed firmware (Modbus) against the update the cloud would offer."""

    _attr_has_entity_name = True
    _attr_translation_key = "firmware"
    _attr_device_class = UpdateDeviceClass.FIRMWARE
    _package_type: int

    @property
    def _installed(self) -> str | None:
        raise NotImplementedError

    @property
    def _offer(self) -> dict[str, str] | None:
        installed = self._installed
        offers = self.coordinator.firmware_offers
        if installed is None or offers is None:
            return None
        return offers.get((self._package_type, installed))

    @property
    def installed_version(self) -> str | None:
        return self._installed

    @property
    def latest_version(self) -> str | None:
        # Unknown until the portal has been read once; then the installed
        # version itself when nothing is offered, which reads as up to date.
        if self.coordinator.firmware_offers is None:
            return None
        offer = self._offer
        return offer["version"] if offer else self._installed

    @property
    def release_summary(self) -> str | None:
        offer = self._offer
        if not offer or not offer["summary"]:
            return None
        return offer["summary"][:_SUMMARY_MAX]


class AtmoceGatewayFirmwareUpdate(_AtmoceFirmwareUpdate):
    """Firmware of the gateway."""

    _package_type = PACKAGE_GATEWAY

    def __init__(self, coordinator: AtmoceCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.serial_number}_firmware_update"
        self._attr_device_info = _device_info(coordinator)

    @property
    def _installed(self) -> str | None:
        version = self.coordinator.firmware_version
        return None if version in ("", "unknown") else version


class AtmoceMicroinverterFirmwareUpdate(_AtmoceFirmwareUpdate):
    """Firmware of one microinverter."""

    _package_type = PACKAGE_MICROINVERTER

    def __init__(
        self, coordinator: AtmoceCoordinator, serial: str, gateway_id: str
    ) -> None:
        super().__init__(coordinator)
        self._serial = serial
        self._attr_unique_id = f"{serial}_firmware_update"
        self._attr_device_info = mi_device_info(self._mi, serial, gateway_id)

    @property
    def _mi(self) -> dict[str, Any] | None:
        for mi in self.coordinator.microinverters:
            if mi["serial_number"] == self._serial:
                return mi
        return None

    @property
    def _installed(self) -> str | None:
        mi = self._mi
        return (mi or {}).get("firmware") or None

    @property
    def available(self) -> bool:
        return super().available and self._mi is not None
