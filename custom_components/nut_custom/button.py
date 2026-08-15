"""Provides button entities for ALL available NUT instant commands."""

import logging
from typing import override

from homeassistant.components.button import (
    ButtonDeviceClass,
    ButtonEntity,
    ButtonEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import outlet_numbers_from_status
from .coordinator import NutConfigEntry
from .entity import NUTBaseEntity

_LOGGER = logging.getLogger(__name__)

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: NutConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the NUT buttons for ALL reported commands."""
    pynut_data = config_entry.runtime_data
    coordinator = pynut_data.coordinator
    status = coordinator.data
    data = pynut_data.data
    unique_id = pynut_data.unique_id

    # Fetch all commands available on the device reported by the NUT driver
    available_commands = await data.async_list_commands() or {}
    _LOGGER.debug("NUT custom integration discovered commands: %s", available_commands)

    entities: list[NUTButton] = []

    # 1. Outlet cycle buttons
    outlet_numbers = outlet_numbers_from_status(status)
    for outlet_num in sorted(outlet_numbers):
        outlet_name: str = (
            status.get(f"outlet.{outlet_num}.name")
            or status.get(f"outlet.{outlet_num}.desc")
            or str(outlet_num)
        )
        cmd_key = f"outlet.{outlet_num}.load.cycle"
        if cmd_key in available_commands:
            desc = ButtonEntityDescription(
                key=cmd_key,
                name=f"Outlet {outlet_name} Load Cycle",
                device_class=ButtonDeviceClass.RESTART,
            )
            entities.append(NUTButton(coordinator, desc, data, unique_id, cmd_key))

    # 2. Dynamic buttons for ALL other commands on the UPS device
    for cmd_name in sorted(available_commands.keys()):
        if cmd_name.startswith("outlet."):
            continue  # Outlets handled above

        # Determine readable button name & device class
        readable_name = cmd_name.replace(".", " ").replace("_", " ").title()
        device_class = None
        if "reboot" in cmd_name or "restart" in cmd_name:
            device_class = ButtonDeviceClass.RESTART
        elif "shutdown" in cmd_name or "off" in cmd_name:
            device_class = ButtonDeviceClass.UPDATE

        desc = ButtonEntityDescription(
            key=f"cmd_{cmd_name}",
            name=f"Command {readable_name}",
            device_class=device_class,
        )
        entities.append(NUTButton(coordinator, desc, data, unique_id, cmd_name))

    async_add_entities(entities)


class NUTButton(NUTBaseEntity, ButtonEntity):
    """Representation of a button entity for any NUT command."""

    def __init__(
        self,
        coordinator,
        description: ButtonEntityDescription,
        data,
        unique_id: str,
        command_name: str,
    ) -> None:
        """Initialize the NUT button."""
        super().__init__(coordinator, description, data, unique_id)
        self._command_name = command_name
        self._attr_unique_id = f"{unique_id}_{command_name}"

    @override
    async def async_press(self) -> None:
        """Press the button to execute the NUT command."""
        _LOGGER.info("Executing NUT instant command: %s", self._command_name)
        await self.pynut_data.async_run_command(self._command_name)
