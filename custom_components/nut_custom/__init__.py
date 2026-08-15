"""The nut_custom component with custom action support and auto-button generation for ALL commands."""

from dataclasses import dataclass
import logging
from typing import TYPE_CHECKING
import voluptuous as vol

from aionut import AIONUTClient, NUTError

from homeassistant.const import (
    CONF_ALIAS,
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_RESOURCES,
    CONF_SCAN_INTERVAL,
    CONF_USERNAME,
    EVENT_HOMEASSISTANT_STOP,
)
from homeassistant.core import Event, HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv, device_registry as dr
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, format_mac

from .const import DOMAIN, INTEGRATION_SUPPORTED_COMMANDS, PLATFORMS
from .coordinator import NutConfigEntry, NutCoordinator, NutRuntimeData

NUT_FAKE_SERIAL = ["unknown", "blank"]
_LOGGER = logging.getLogger(__name__)

SERVICE_RUN_COMMAND = "run_command"
ATTR_COMMAND_NAME = "command_name"

SERVICE_RUN_COMMAND_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_COMMAND_NAME): cv.string,
    }
)


def outlet_numbers_from_status(status: dict[str, str]) -> set[int]:
    """Return the outlet numbers reported by the device."""
    if (num_outlets := status.get("outlet.count")) is not None:
        try:
            count = int(num_outlets)
        except ValueError:
            _LOGGER.debug("Invalid outlet.count value: %s", num_outlets)
        else:
            return set(range(1, count + 1))

    outlet_numbers: set[int] = set()
    prefix = "outlet."
    for key in status:
        rest = key.removeprefix(prefix)
        if rest == key:
            continue
        number = rest.split(".", 1)[0]
        if number.isdigit() and int(number) > 0:
            outlet_numbers.add(int(number))

    return outlet_numbers


async def async_setup_entry(hass: HomeAssistant, entry: NutConfigEntry) -> bool:
    """Set up Network UPS Tools (NUT) Custom from a config entry."""
    config = entry.data
    host = config[CONF_HOST]
    port = config[CONF_PORT]
    alias = config.get(CONF_ALIAS)
    username = config.get(CONF_USERNAME)
    password = config.get(CONF_PASSWORD)

    data = PyNUTData(host, port, alias, username, password)
    entry.async_on_unload(data.async_shutdown)

    coordinator = NutCoordinator(hass, data, entry)
    await coordinator.async_config_entry_first_refresh()

    entry.async_on_unload(
        hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, data.async_shutdown)
    )
    status = coordinator.data
    unique_id = _unique_id_from_status(status) or entry.entry_id

    # Fetch ALL available commands on the UPS
    user_available_commands = set(await data.async_list_commands() or {})
    _LOGGER.info("NUT Custom integration available commands for %s: %s", alias, user_available_commands)

    entry.runtime_data = NutRuntimeData(
        coordinator, data, unique_id, user_available_commands
    )

    connections: set[tuple[str, str]] | None = None
    if data.device_info.mac_address is not None:
        connections = {(CONNECTION_NETWORK_MAC, data.device_info.mac_address)}

    device_registry = dr.async_get(hass)
    device_registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, unique_id)},
        connections=connections,
        name=data.name.title(),
        manufacturer=data.device_info.manufacturer,
        model=data.device_info.model,
        model_id=data.device_info.model_id,
        sw_version=data.device_info.firmware,
        serial_number=data.device_info.serial,
        suggested_area=data.device_info.device_location,
    )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # Register custom nut_custom.run_command action service
    async def async_handle_run_command(call: ServiceCall) -> None:
        """Handle the run_command action call."""
        command_name = call.data[ATTR_COMMAND_NAME]
        _LOGGER.info("Running NUT action command '%s' via nut_custom service", command_name)
        await data.async_run_command(command_name)

    if not hass.services.has_service(DOMAIN, SERVICE_RUN_COMMAND):
        hass.services.async_register(
            DOMAIN,
            SERVICE_RUN_COMMAND,
            async_handle_run_command,
            schema=SERVICE_RUN_COMMAND_SCHEMA,
        )

    return True


async def async_unload_entry(hass: HomeAssistant, entry: NutConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


def _strip_optional(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def _manufacturer_from_status(status: dict[str, str]) -> str | None:
    return (
        status.get("device.mfr")
        or status.get("ups.mfr")
        or status.get("ups.vendorid")
        or status.get("driver.version.data")
    )


def _model_from_status(status: dict[str, str]) -> str | None:
    return status.get("device.model") or status.get("ups.model")


def _firmware_from_status(status: dict[str, str]) -> str | None:
    return (
        status.get("ups.firmware")
        or status.get("ups.firmware.aux")
        or status.get("driver.version.internal")
    )


def _serial_from_status(status: dict[str, str]) -> str | None:
    serial = status.get("device.serial") or status.get("ups.serial")
    if serial is None or serial.lower() in NUT_FAKE_SERIAL:
        return None
    return serial


def _unique_id_from_status(status: dict[str, str]) -> str | None:
    if serial := _serial_from_status(status):
        return serial
    return None


@dataclass
class NUTDeviceInfo:
    manufacturer: str | None
    model: str | None
    model_id: str | None
    firmware: str | None
    serial: str | None
    mac_address: str | None
    device_location: str | None


class PyNUTData:
    """Stores data retrieved from NUT."""

    def __init__(
        self,
        host: str,
        port: int,
        alias: str | None,
        username: str | None,
        password: str | None,
    ) -> None:
        self._client = AIONUTClient(
            host, port, username=username, password=password
        )
        self._alias = alias
        self._status: dict[str, str] = {}
        self._device_info: NUTDeviceInfo | None = None
        self.device_name: str | None = None
        self.ups_list: dict[str, str] | None = None

    @property
    def device_info(self) -> NUTDeviceInfo:
        if self._device_info is None:
            return NUTDeviceInfo(None, None, None, None, None, None, None)
        return self._device_info

    @property
    def name(self) -> str:
        if self._alias is None:
            return DOMAIN
        return self._alias

    async def _async_get_alias(self) -> str | None:
        if not (ups_list := await self._client.list_ups()):
            _LOGGER.error("Empty list while getting NUT ups aliases")
            return None
        self.ups_list = ups_list
        return list(ups_list)[0]

    def _get_device_info(self) -> NUTDeviceInfo | None:
        if not self._status:
            return None
        manufacturer = _strip_optional(_manufacturer_from_status(self._status))
        model = _strip_optional(_model_from_status(self._status))
        model_id: str | None = _strip_optional(self._status.get("device.part"))
        firmware = _strip_optional(_firmware_from_status(self._status))
        serial = _strip_optional(_serial_from_status(self._status))
        mac_address = _strip_optional(self._status.get("device.macaddr"))
        if mac_address is not None:
            mac_address = format_mac(mac_address.replace(" ", ":"))
        device_location: str | None = _strip_optional(
            self._status.get("device.location")
        )
        return NUTDeviceInfo(
            manufacturer,
            model,
            model_id,
            firmware,
            serial,
            mac_address,
            device_location,
        )

    async def _async_get_status(self) -> dict[str, str]:
        if self._alias is None:
            self._alias = await self._async_get_alias()
        if TYPE_CHECKING:
            assert self._alias is not None
        return await self._client.list_vars(self._alias)

    async def async_update(self) -> dict[str, str]:
        self._status = await self._async_get_status()
        if self._device_info is None:
            self._device_info = self._get_device_info()
        if self.device_name is None:
            self.device_name = self.name.title()
        return self._status

    async def async_run_command(self, command_name: str) -> None:
        if TYPE_CHECKING:
            assert self._alias is not None
        try:
            await self._client.run_command(self._alias, command_name)
        except NUTError as err:
            raise HomeAssistantError(
                f"Error executing NUT command '{command_name}': {err}"
            ) from err

    async def async_list_commands(self) -> set[str] | None:
        if TYPE_CHECKING:
            assert self._alias is not None
        try:
            return await self._client.list_commands(self._alias)
        except NUTError as err:
            _LOGGER.error("Error retrieving supported commands %s", err)
            return None

    @callback
    def async_shutdown(self, _: Event | None = None) -> None:
        self._client.shutdown()
