"""Base entity for Honda Prologue."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER
from .coordinator import PrologueCoordinator


class PrologueEntity(CoordinatorEntity[PrologueCoordinator]):
    """Shared device info and naming."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: PrologueCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_unique_id = f"{coordinator.vin}_{key}"
        # Stable tag the dashboard card uses to find each entity, even if
        # the user renames the entity ID.
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.vin)},
            manufacturer=MANUFACTURER,
            model=entry.data.get("model") or "Prologue",
            name=entry.title,
            serial_number=coordinator.vin,
        )

    @property
    def available(self) -> bool:
        """Show data as long as we have ever received it."""
        return self.coordinator.data is not None


class PrologueControlEntity(PrologueEntity):
    """Buttons and settings stay usable even before the first update."""

    @property
    def available(self) -> bool:
        return True
