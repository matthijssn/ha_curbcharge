"""Tests for setup, unloading, and dynamically discovered stations."""

import asyncio
import logging
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

import custom_components.curbcharge as curbcharge
import custom_components.curbcharge.config_flow as config_flow
import custom_components.curbcharge.coordinator as coordinator_module
import custom_components.curbcharge.entity as curbcharge_entity
from custom_components.curbcharge.const import (
    CONF_API_TOKEN,
    CONF_CONNECTOR_TYPES,
    CONF_ENTRY_NAME,
    CONF_EV_ESTIMATES,
    CONF_FAVOURITES,
    CONF_INCLUDE_UNKNOWN,
    CONF_LOCATION_ENTITY,
    CONF_LOCATION_MOVEMENT_THRESHOLD,
    CONF_LOCATION_SOURCE,
    CONF_MAX_STATIONS,
    CONF_MIN_POWER_KW,
    CONF_NOTIFY_ON_ERROR,
    CONF_PERSONALIZATION,
    CONF_PROVIDER,
    CONF_REQUIRE_AVAILABLE,
    CONF_SCAN_INTERVAL,
    CONF_SEARCH_RADIUS,
    CONF_STOP_COSTS,
    DEFAULT_LOCATION_MOVEMENT_THRESHOLD_M,
    DEFAULT_SCAN_INTERVAL_MINUTES,
    DOMAIN,
    LOCATION_ENTITY,
    LOCATION_HOME,
    LOCATION_MANUAL,
    PROVIDER_ECO_MOVEMENT_BE,
    PROVIDER_NDW_DOT_NL,
)
from custom_components.curbcharge.coordinator import CurbChargeCoordinator
from custom_components.curbcharge.entity import (
    cleanup_location_device_if_unused,
    location_device_identifier,
    station_device_identifier,
)
from custom_components.curbcharge.models import (
    ChargingTariff,
    ConnectorStatus,
    ConnectorTypeId,
    DiscoveryFilterSettings,
    EVEstimateSettings,
    FavouriteStationReference,
    OperatorReference,
    PersonalizationProfile,
    StationDiscoveryResult,
    parse_favourite_references,
)
from custom_components.curbcharge.providers.base import (
    ChargingProviderError,
    ProviderRateLimitError,
)
from custom_components.curbcharge.stop_cost import StopCostOverride, StopCostSettings
from tests.conftest import FakeProvider

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")


def _entry(
    overrides: dict[str, object] | None = None,
    *,
    unique_id: str = "test-search-area",
    entry_id: str | None = None,
    options: dict[str, object] | None = None,
) -> MockConfigEntry:
    data: dict[str, object] = {
        CONF_LOCATION_SOURCE: LOCATION_MANUAL,
        CONF_PROVIDER: PROVIDER_NDW_DOT_NL,
        CONF_SEARCH_RADIUS: 500,
        CONF_MAX_STATIONS: 10,
        CONF_LATITUDE: 52.0,
        CONF_LONGITUDE: 5.0,
    }
    if overrides is not None:
        data.update(overrides)
    return MockConfigEntry(
        domain=DOMAIN,
        title="CurbCharge",
        entry_id=entry_id,
        unique_id=unique_id,
        data=data,
        options=options or {},
    )


def _entity_entry(
    entity_id: str,
    *,
    options: dict[str, object] | None = None,
) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title="CurbCharge",
        unique_id="test-entity-search-area",
        data={
            CONF_LOCATION_SOURCE: LOCATION_ENTITY,
            CONF_LOCATION_ENTITY: entity_id,
            CONF_PROVIDER: PROVIDER_NDW_DOT_NL,
            CONF_SEARCH_RADIUS: 500,
            CONF_MAX_STATIONS: 10,
        },
        options=options or {},
    )


def _has_device(device_registry, entry_id: str, identifier: tuple[str, str]) -> bool:
    return _device_for_identifier(device_registry, entry_id, identifier) is not None


def _device_for_identifier(device_registry, entry_id: str, identifier: tuple[str, str]):
    get_child = getattr(device_registry, "async_get_child_device_by_identifier", None)
    child = get_child(identifier, entry_id) if get_child is not None else None
    if child is not None:
        return child
    return next(
        (
            device
            for device in dr.async_entries_for_config_entry(device_registry, entry_id)
            if identifier in device.identifiers
        ),
        None,
    )


def _favorite_reference(station) -> dict[str, object]:
    location = station.location
    has_parent_location = (
        location is not None and location.provider_id != station.provider_id
    )
    return FavouriteStationReference(
        provider=station.provider,
        provider_id=station.provider_id,
        name=station.provider_id,
        latitude=station.latitude,
        longitude=station.longitude,
        location_id=(
            location.provider_id
            if location is not None and has_parent_location
            else None
        ),
    ).as_config()


@pytest.mark.asyncio
async def test_migrate_v1_favorites_to_stable_references(hass):
    legacy_favorite = {
        "provider": PROVIDER_NDW_DOT_NL,
        "provider_id": "station-1",
        "name": "Private station address",
        "latitude": 52.0,
        "longitude": 5.0,
        "location_id": "site-1",
        "location_name": "Private site name",
        "location_operator": "Private operator",
    }
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="favorite-migration",
        version=1,
        title="CurbCharge",
        data={CONF_PROVIDER: PROVIDER_NDW_DOT_NL},
        options={
            CONF_FAVOURITES: [legacy_favorite],
            CONF_SCAN_INTERVAL: 5,
        },
    )
    entry.add_to_hass(hass)

    assert await curbcharge.async_migrate_entry(hass, entry)

    assert entry.version == 3
    assert entry.title == "CurbCharge - NDW DOT-NL (Manual location)"
    assert entry.options == {
        CONF_FAVOURITES: [
            {
                "provider": PROVIDER_NDW_DOT_NL,
                "provider_id": "station-1",
                "name": "station-1",
                "latitude": 52.0,
                "longitude": 5.0,
                "location_id": "site-1",
            }
        ],
        CONF_SCAN_INTERVAL: 5,
    }


@pytest.mark.asyncio
async def test_migrate_v1_without_favorites_defaults_to_empty(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="empty-favorite-migration",
        version=1,
        title="CurbCharge",
        data={CONF_PROVIDER: PROVIDER_NDW_DOT_NL},
    )
    entry.add_to_hass(hass)

    assert await curbcharge.async_migrate_entry(hass, entry)

    assert entry.version == 3
    assert entry.title == "CurbCharge - NDW DOT-NL (Manual location)"
    assert entry.options[CONF_FAVOURITES] == []


@pytest.mark.asyncio
async def test_invalid_favorite_migration_fails_without_discarding_options(
    hass, caplog
):
    legacy_favorite = {
        "provider": PROVIDER_NDW_DOT_NL,
        "provider_id": "station-1",
        "name": "Private station address",
        "latitude": "invalid",
        "longitude": 5.0,
    }
    options = {CONF_FAVOURITES: [legacy_favorite], CONF_SCAN_INTERVAL: 5}
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="invalid-favorite-migration",
        version=1,
        data={CONF_PROVIDER: PROVIDER_NDW_DOT_NL},
        options=options,
    )
    entry.add_to_hass(hass)

    with caplog.at_level(logging.ERROR):
        assert not await curbcharge.async_migrate_entry(hass, entry)

    assert entry.version == 1
    assert entry.options == options
    assert "Private station address" not in caplog.text
    assert "invalid saved data" in caplog.text


@pytest.mark.asyncio
async def test_migration_accepts_current_version(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="current-favorite-version",
        version=3,
        data={CONF_PROVIDER: PROVIDER_NDW_DOT_NL},
    )
    entry.add_to_hass(hass)

    assert await curbcharge.async_migrate_entry(hass, entry)
    assert entry.options == {}


@pytest.mark.asyncio
async def test_migrate_v2_generates_title_without_coordinates(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="generic-title-migration",
        version=2,
        title="CurbCharge",
        data={
            CONF_LOCATION_SOURCE: LOCATION_HOME,
            CONF_PROVIDER: PROVIDER_NDW_DOT_NL,
            CONF_LATITUDE: 52.1,
            CONF_LONGITUDE: 5.1,
        },
        options={CONF_SCAN_INTERVAL: 5},
    )
    entry.add_to_hass(hass)

    assert await curbcharge.async_migrate_entry(hass, entry)

    assert entry.version == 3
    assert entry.title == "CurbCharge - NDW DOT-NL (Home)"
    assert "52.1" not in entry.title
    assert "5.1" not in entry.title
    assert entry.options == {CONF_SCAN_INTERVAL: 5}


@pytest.mark.asyncio
async def test_migrate_v2_preserves_custom_title_as_override(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="custom-title-migration",
        version=2,
        title="Garage chargers",
        data={
            CONF_LOCATION_SOURCE: LOCATION_HOME,
            CONF_PROVIDER: PROVIDER_NDW_DOT_NL,
        },
    )
    entry.add_to_hass(hass)

    assert await curbcharge.async_migrate_entry(hass, entry)

    assert entry.version == 3
    assert entry.title == "Garage chargers"
    assert entry.options[CONF_ENTRY_NAME] == "Garage chargers"


@pytest.mark.asyncio
async def test_migrate_v2_applies_saved_title_override(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="saved-custom-title-migration",
        version=2,
        title="CurbCharge",
        data={
            CONF_LOCATION_SOURCE: LOCATION_HOME,
            CONF_PROVIDER: PROVIDER_NDW_DOT_NL,
        },
        options={CONF_ENTRY_NAME: "Garage chargers"},
    )
    entry.add_to_hass(hass)

    assert await curbcharge.async_migrate_entry(hass, entry)

    assert entry.version == 3
    assert entry.title == "Garage chargers"
    assert entry.options[CONF_ENTRY_NAME] == "Garage chargers"


@pytest.mark.asyncio
async def test_migration_rejects_unknown_version(hass, caplog):
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="unknown-favorite-version",
        version=4,
        data={CONF_PROVIDER: PROVIDER_NDW_DOT_NL},
    )
    entry.add_to_hass(hass)

    with caplog.at_level(logging.ERROR):
        assert not await curbcharge.async_migrate_entry(hass, entry)

    assert entry.version == 4
    assert "version 4" in caplog.text


@pytest.mark.asyncio
async def test_migration_rejects_invalid_provider(hass, caplog):
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="invalid-favorite-provider",
        version=1,
        data={CONF_PROVIDER: 123},
        options={CONF_FAVOURITES: []},
    )
    entry.add_to_hass(hass)

    with caplog.at_level(logging.ERROR):
        assert not await curbcharge.async_migrate_entry(hass, entry)

    assert entry.version == 1
    assert "invalid provider" in caplog.text


@pytest.mark.asyncio
async def test_setup_assigns_generated_title_without_changing_unique_id(
    hass, monkeypatch
):
    entry = _entry()
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, title="CurbCharge")
    remove_update_listener = entry.add_update_listener(
        curbcharge._async_options_updated
    )
    entry._async_set_state(  # noqa: SLF001
        hass, ConfigEntryState.SETUP_IN_PROGRESS, None
    )
    provider = FakeProvider([()])
    monkeypatch.setattr(curbcharge, "create_provider", lambda *_args: provider)
    monkeypatch.setattr(hass.config_entries, "async_forward_entry_setups", AsyncMock())
    unique_id = entry.unique_id

    assert await curbcharge.async_setup_entry(hass, entry)
    await hass.async_block_till_done()

    assert entry.title == "CurbCharge - NDW DOT-NL (Manual location)"
    assert len(provider.station_calls) == 1
    remove_update_listener()
    assert entry.unique_id == unique_id
    assert entry.data[CONF_LATITUDE] == 52.0
    assert entry.data[CONF_LONGITUDE] == 5.0


@pytest.mark.asyncio
async def test_setup_reconfiguration_updates_generated_title(hass, monkeypatch):
    entry = _entry()
    entry.add_to_hass(hass)
    hass.states.async_set(
        "sensor.vehicle_location",
        "home",
        {CONF_LATITUDE: 52.0, CONF_LONGITUDE: 5.0, "friendly_name": "Work"},
    )
    coordinator = CurbChargeCoordinator(
        hass, FakeProvider([()]), 52.0, 5.0, 500, 10, 5, True, config_entry=entry
    )
    entry.runtime_data = coordinator
    reloaded = AsyncMock()
    monkeypatch.setattr(hass.config_entries, "async_reload", reloaded)
    hass.config_entries.async_update_entry(
        entry,
        data={
            **entry.data,
            CONF_LOCATION_SOURCE: LOCATION_ENTITY,
            CONF_LOCATION_ENTITY: "sensor.vehicle_location",
        },
        title="CurbCharge - NDW DOT-NL (Manual location)",
    )

    await curbcharge._async_options_updated(hass, entry)

    assert entry.title == "CurbCharge - NDW DOT-NL (Work)"
    reloaded.assert_awaited_once_with(entry.entry_id)


@pytest.mark.asyncio
async def test_setup_rejects_non_string_entry_name(hass, monkeypatch):
    entry = _entry(options={CONF_ENTRY_NAME: 123, CONF_NOTIFY_ON_ERROR: True})
    create_notification = AsyncMock()
    monkeypatch.setattr(
        curbcharge, "async_create_error_notification", create_notification
    )

    with pytest.raises(ConfigEntryNotReady) as error:
        await curbcharge.async_setup_entry(hass, entry)

    assert error.value.translation_key == "invalid_config"
    create_notification.assert_awaited_once_with(
        hass, entry.entry_id, "setup", "invalid_config"
    )


@pytest.mark.asyncio
async def test_options_update_applies_and_clears_custom_title(hass, monkeypatch):
    entry = _entry(options={CONF_ENTRY_NAME: "Garage chargers"})
    entry.add_to_hass(hass)
    provider = FakeProvider([()])
    coordinator = CurbChargeCoordinator(
        hass, provider, 52.0, 5.0, 500, 10, 5, True, config_entry=entry
    )
    entry.runtime_data = coordinator
    request_refresh = AsyncMock()
    monkeypatch.setattr(coordinator, "async_request_refresh", request_refresh)
    data = dict(entry.data)

    await curbcharge._async_options_updated(hass, entry)

    assert entry.title == "Garage chargers"
    assert dict(entry.data) == data
    request_refresh.assert_awaited_once()

    hass.config_entries.async_update_entry(entry, options={CONF_ENTRY_NAME: ""})
    await curbcharge._async_options_updated(hass, entry)

    assert entry.title == "CurbCharge - NDW DOT-NL (Manual location)"
    assert entry.unique_id == "test-search-area"
    assert request_refresh.await_count == 2


@pytest.mark.asyncio
async def test_options_update_reloads_for_non_string_entry_name(hass, monkeypatch):
    entry = _entry(options={CONF_ENTRY_NAME: 123})
    entry.add_to_hass(hass)
    coordinator = CurbChargeCoordinator(
        hass, FakeProvider([()]), 52.0, 5.0, 500, 10, 5, True, config_entry=entry
    )
    entry.runtime_data = coordinator
    reload_entry = AsyncMock()
    monkeypatch.setattr(hass.config_entries, "async_reload", reload_entry)

    await curbcharge._async_options_updated(hass, entry)

    reload_entry.assert_awaited_once_with(entry.entry_id)


@pytest.mark.asyncio
async def test_saved_favourite_placeholder_recovers_after_restart(
    hass, monkeypatch, sample_stations
):
    station = sample_stations[0]
    provider = FakeProvider([(), (station,)])
    monkeypatch.setattr(curbcharge, "create_provider", lambda *_args: provider)
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="favorite-placeholder",
        data={
            CONF_LOCATION_SOURCE: LOCATION_MANUAL,
            CONF_PROVIDER: PROVIDER_NDW_DOT_NL,
            CONF_SEARCH_RADIUS: 500,
            CONF_MAX_STATIONS: 10,
            CONF_LATITUDE: 52.0,
            CONF_LONGITUDE: 5.0,
        },
        options={CONF_FAVOURITES: [_favorite_reference(station)]},
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    summary_entity = next(
        entity
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
        if entity.unique_id
        == f"{station.provider}_{station.provider_id}_status_summary_{entry.entry_id}"
    )
    stale_state = hass.states.get(summary_entity.entity_id)
    assert stale_state is not None
    assert stale_state.state == "unavailable"
    assert entry.runtime_data.data[station.provider_id].is_stale

    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    recovered_state = hass.states.get(summary_entity.entity_id)
    assert recovered_state is not None
    assert recovered_state.state == "available"
    assert not entry.runtime_data.data[station.provider_id].is_stale

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


def test_dynamic_station_setup_requires_an_active_platform(hass, monkeypatch):
    entry = _entry()
    coordinator = CurbChargeCoordinator(
        hass,
        FakeProvider(),
        latitude=52.0,
        longitude=5.0,
        radius_m=500,
        max_stations=10,
        scan_interval_minutes=30,
        include_unknown=True,
        config_entry=entry,
    )
    monkeypatch.setattr(curbcharge_entity, "async_get_current_platform", lambda: None)

    with pytest.raises(RuntimeError, match="active platform"):
        curbcharge_entity.setup_dynamic_station_entities(
            hass,
            entry,
            coordinator,
            lambda _entities: None,
            lambda _station: (),
        )


@pytest.mark.asyncio
async def test_belgium_favourite_placeholder_keeps_parent_device(
    hass, monkeypatch, sample_stations
):
    station = _provider_station(
        sample_stations[0],
        PROVIDER_ECO_MOVEMENT_BE,
        "Eco-Movement Belgium",
        "BE",
    )
    provider = FakeProvider([(), (station,)])
    provider.provider_id = PROVIDER_ECO_MOVEMENT_BE
    provider.provider_name = "Eco-Movement Belgium"
    provider.country_code = "BE"
    monkeypatch.setattr(curbcharge, "create_provider", lambda *_args: provider)
    entry = _entry(
        {CONF_PROVIDER: PROVIDER_ECO_MOVEMENT_BE, CONF_API_TOKEN: "test-token"},
        unique_id="belgium-favourite-area",
        options={CONF_FAVOURITES: [_favorite_reference(station)]},
    )
    entry.add_to_hass(hass)

    assert station.location is not None
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    device_registry = dr.async_get(hass)
    station_identifier = station_device_identifier(
        PROVIDER_ECO_MOVEMENT_BE, station.provider_id
    )
    parent_identifier = location_device_identifier(
        PROVIDER_ECO_MOVEMENT_BE, station.location.provider_id
    )
    assert _has_device(device_registry, entry.entry_id, station_identifier)
    parent = next(
        device
        for device in dr.async_entries_for_config_entry(device_registry, entry.entry_id)
        if parent_identifier in device.identifiers
    )

    child_getter = getattr(
        device_registry, "async_get_child_device_by_identifier", None
    )
    child = (
        child_getter(station_identifier, entry.entry_id)
        if child_getter is not None
        else next(
            device
            for device in dr.async_entries_for_config_entry(
                device_registry, entry.entry_id
            )
            if station_identifier in device.identifiers
        )
    )
    assert (
        getattr(child, "parent_device_id", None) == parent.id
        or getattr(child, "via_device_id", None) == parent.id
    )

    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    assert entry.runtime_data.data[station.provider_id].is_stale is False
    assert _has_device(device_registry, entry.entry_id, station_identifier)
    assert _has_device(device_registry, entry.entry_id, parent_identifier)

    provider.snapshots.extend([(), (), ()])
    provider_call_count = len(provider.station_calls)
    hass.config_entries.async_update_entry(entry, options={})
    await hass.async_block_till_done()
    assert len(provider.station_calls) == provider_call_count
    assert entry.runtime_data.data[station.provider_id].is_stale is False
    for refresh in range(3):
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
        if refresh < 2:
            assert _has_device(device_registry, entry.entry_id, station_identifier)
            assert _has_device(device_registry, entry.entry_id, parent_identifier)

    assert not _has_device(device_registry, entry.entry_id, station_identifier)
    assert not _has_device(device_registry, entry.entry_id, parent_identifier)


@pytest.mark.asyncio
async def test_unfavouriting_uses_existing_device_removal_grace(
    hass, monkeypatch, sample_stations
):
    station = sample_stations[0]
    provider = FakeProvider([(station,), (), (), ()])
    monkeypatch.setattr(curbcharge, "create_provider", lambda *_args: provider)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="CurbCharge",
        unique_id="favorite-removal",
        data={
            CONF_LOCATION_SOURCE: LOCATION_MANUAL,
            CONF_PROVIDER: PROVIDER_NDW_DOT_NL,
            CONF_SEARCH_RADIUS: 500,
            CONF_MAX_STATIONS: 10,
            CONF_LATITUDE: 52.0,
            CONF_LONGITUDE: 5.0,
        },
        options={CONF_FAVOURITES: [_favorite_reference(station)]},
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    identifier = station_device_identifier(station.provider, station.provider_id)
    device_registry = dr.async_get(hass)
    assert _has_device(device_registry, entry.entry_id, identifier)

    hass.config_entries.async_update_entry(entry, options={})
    await hass.async_block_till_done()
    assert entry.runtime_data is coordinator
    assert len(provider.station_calls) == 1
    assert not entry.runtime_data.data[station.provider_id].is_stale

    for refresh in range(3):
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        if refresh < 2:
            assert _has_device(device_registry, entry.entry_id, identifier)
    assert not _has_device(device_registry, entry.entry_id, identifier)


@pytest.mark.asyncio
async def test_bundled_card_is_served_without_copying_to_www(
    hass, hass_client, monkeypatch, sample_stations
):
    provider = FakeProvider([(sample_stations[0],)])
    monkeypatch.setattr(curbcharge, "create_provider", lambda *_args: provider)
    entry = _entry()
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    client = await hass_client()

    response = await client.get("/curbcharge/curbcharge-card.js")

    assert response.status == 200
    card_path = Path(curbcharge.__file__).parent / "www" / "curbcharge-card.js"
    assert await response.read() == card_path.read_bytes()
    assert "Cache-Control" not in response.headers
    assert not (Path(hass.config.config_dir) / "www" / "curbcharge-card.js").exists()


def _provider_station(station, provider_id, provider_name, country_code):
    if provider_id == PROVIDER_ECO_MOVEMENT_BE:
        assert station.location is not None
        location = replace(
            station.location,
            provider_id="site-1",
            provider=provider_id,
            provider_name=provider_name,
            country_code=country_code,
            name="Example site",
        )
        return replace(
            station,
            provider_id="evse-1",
            evse_id="evse-1",
            provider=provider_id,
            provider_name=provider_name,
            country_code=country_code,
            location=location,
        )
    return replace(
        station,
        provider=provider_id,
        provider_name=provider_name,
        country_code=country_code,
    )


@pytest.mark.asyncio
async def test_operator_insights_is_one_entry_entity_and_user_disableable(
    hass, monkeypatch, sample_stations
):
    station = replace(
        _provider_station(sample_stations[0], PROVIDER_NDW_DOT_NL, "NDW DOT-NL", "NL"),
        operator="Example CPO",
    )
    provider = FakeProvider([(station,)])
    monkeypatch.setattr(curbcharge, "create_provider", lambda *_args: provider)
    entry = _entry(unique_id="operator-insights-entry")
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    registry = er.async_get(hass)
    operator_entities = [
        entity
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
        if entity.unique_id == f"{entry.entry_id}_operator_insights"
    ]
    assert len(operator_entities) == 1
    operator_entity = operator_entities[0]
    assert operator_entity.disabled_by is None
    assert operator_entity.device_id is None
    state = hass.states.get(operator_entity.entity_id)
    assert state is not None and state.state == "1"

    registry.async_update_entity(
        operator_entity.entity_id, disabled_by=er.RegistryEntryDisabler.USER
    )
    updated = registry.entities[operator_entity.entity_id]
    assert updated.disabled_by is er.RegistryEntryDisabler.USER


@pytest.mark.asyncio
async def test_favorite_sensors_follow_coordinator_changes_without_provider_calls(
    hass, monkeypatch, sample_stations
):
    station = _provider_station(
        sample_stations[0],
        PROVIDER_ECO_MOVEMENT_BE,
        "Eco-Movement Belgium",
        "BE",
    )
    assert station.location is not None
    provider = FakeProvider([(station,)])
    provider.provider_id = PROVIDER_ECO_MOVEMENT_BE
    provider.provider_name = "Eco-Movement Belgium"
    provider.country_code = "BE"
    monkeypatch.setattr(curbcharge, "create_provider", lambda *_args: provider)
    entry = _entry(
        {CONF_PROVIDER: PROVIDER_ECO_MOVEMENT_BE, CONF_API_TOKEN: "test-token"},
        unique_id="favorite-sensor-dynamic",
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    coordinator = entry.runtime_data
    registry = er.async_get(hass)
    device_registry = dr.async_get(hass)
    status_unique_id = (
        f"{station.provider}_{station.provider_id}_favorite_status_{entry.entry_id}"
    )
    summary_unique_id = f"{entry.entry_id}_favorite_summary"

    def registry_entry(unique_id: str):
        return next(
            (
                entity
                for entity in er.async_entries_for_config_entry(
                    registry, entry.entry_id
                )
                if entity.unique_id == unique_id
            ),
            None,
        )

    assert registry_entry(status_unique_id) is None
    summary = registry_entry(summary_unique_id)
    assert summary is not None
    summary_state = hass.states.get(summary.entity_id)
    assert summary_state is not None and summary_state.state == "0"
    assert len(provider.station_calls) == 1

    favourite = parse_favourite_references(
        [_favorite_reference(station)], station.provider
    )[0]
    coordinator.update_options(
        radius_m=coordinator.radius_m,
        max_stations=coordinator.max_stations,
        scan_interval_minutes=coordinator.scan_interval_minutes,
        include_unknown=coordinator.include_unknown,
        favourites=(favourite,),
        location_movement_threshold_m=coordinator.location_movement_threshold_m,
        discovery_filters=coordinator.discovery_filters,
    )
    coordinator.async_update_listeners()
    await hass.async_block_till_done()

    status = registry_entry(status_unique_id)
    assert status is not None
    status_state = hass.states.get(status.entity_id)
    assert status_state is not None
    assert status_state.state in {"available", "none_available"}
    summary_state = hass.states.get(summary.entity_id)
    assert summary_state is not None and summary_state.state == "1"

    station_identifier = station_device_identifier(
        station.provider, station.provider_id
    )
    station_device = _device_for_identifier(
        device_registry, entry.entry_id, station_identifier
    )
    assert station_device is not None
    parent_identifier = location_device_identifier(
        station.provider, station.location.provider_id
    )
    parent_device = next(
        device
        for device in dr.async_entries_for_config_entry(device_registry, entry.entry_id)
        if parent_identifier in device.identifiers
    )
    assert status.device_id == station_device.id
    assert getattr(station_device, "parent_device_id", None) == parent_device.id or (
        getattr(station_device, "via_device_id", None) == parent_device.id
    )
    assert len(provider.station_calls) == 1

    coordinator.update_options(
        radius_m=coordinator.radius_m,
        max_stations=coordinator.max_stations,
        scan_interval_minutes=coordinator.scan_interval_minutes,
        include_unknown=coordinator.include_unknown,
        favourites=(),
        location_movement_threshold_m=coordinator.location_movement_threshold_m,
        discovery_filters=coordinator.discovery_filters,
    )
    coordinator.async_update_listeners()
    await hass.async_block_till_done()

    assert registry_entry(status_unique_id) is None
    assert hass.states.get(status.entity_id) is None
    summary_state = hass.states.get(summary.entity_id)
    assert summary_state is not None and summary_state.state == "0"
    assert len(provider.station_calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("provider_id", "provider_name", "country_code"),
    [
        (PROVIDER_NDW_DOT_NL, "NDW DOT-NL", "NL"),
        (PROVIDER_ECO_MOVEMENT_BE, "Eco-Movement Belgium", "BE"),
        ("open_charge_map", "Open Charge Map (global)", None),
    ],
)
async def test_setup_unload_and_reload_keep_stable_entities(
    hass, monkeypatch, sample_stations, provider_id, provider_name, country_code
):
    station = _provider_station(
        sample_stations[0], provider_id, provider_name, country_code
    )

    provider = FakeProvider([(station,)])
    provider.provider_id = provider_id
    provider.provider_name = provider_name
    provider.country_code = country_code
    monkeypatch.setattr(curbcharge, "create_provider", lambda *_args: provider)
    overrides: dict[str, object] = {CONF_PROVIDER: provider_id}
    if provider_id in (PROVIDER_ECO_MOVEMENT_BE, "open_charge_map"):
        overrides[CONF_API_TOKEN] = "test-token"
    entry = _entry(
        overrides,
        options={CONF_FAVOURITES: [_favorite_reference(station)]},
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    device_registry = dr.async_get(hass)
    devices = dr.async_entries_for_config_entry(device_registry, entry.entry_id)
    station_identifier = station_device_identifier(provider_id, station.provider_id)
    get_child_device = getattr(
        device_registry, "async_get_child_device_by_identifier", None
    )
    station_device = (
        get_child_device(station_identifier, entry.entry_id)
        if get_child_device is not None
        else None
    )
    if station_device is None:
        station_device = next(
            device for device in devices if station_identifier in device.identifiers
        )
    assert (
        station_device.name == f"{station.name} ({provider_id}:{station.provider_id})"
    )

    if (
        station.location is not None
        and station.location.provider_id != station.provider_id
    ):
        parent_identifier = location_device_identifier(
            provider_id, station.location.provider_id
        )
        parent_device = next(
            device for device in devices if parent_identifier in device.identifiers
        )
        assert parent_device.name == (
            f"{station.location.name} ({provider_id}:{station.location.provider_id})"
        )
        assert (
            getattr(station_device, "parent_device_id", None) == parent_device.id
            or getattr(station_device, "via_device_id", None) == parent_device.id
        )
    else:
        assert len(devices) == 1

    before = {
        item.unique_id
        for item in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    expected_station_entities = {
        f"{provider_id}_{station.provider_id}_available_{entry.entry_id}",
        f"{provider_id}_{station.provider_id}_availability_percentage_{entry.entry_id}",
        f"{provider_id}_{station.provider_id}_price_per_kwh_{entry.entry_id}",
        f"{provider_id}_{station.provider_id}_status_summary_{entry.entry_id}",
    }
    expected_favorite_status_entity = (
        f"{provider_id}_{station.provider_id}_favorite_status_{entry.entry_id}"
    )
    expected_selection_entities = {
        f"{entry.entry_id}_nearest_available_charger",
        f"{entry.entry_id}_cheapest_available_charger",
        f"{entry.entry_id}_fastest_available_charger",
    }
    expected_connector_entities = {
        (
            f"{provider_id}_{station.provider_id}_connector_group_"
            f"{connector.provider_connector_id.rsplit(':', 1)[-1]}_{entry.entry_id}"
        )
        for connector in station.connectors
    }
    assert expected_station_entities <= before
    assert expected_favorite_status_entity in before
    assert expected_selection_entities <= before
    assert expected_connector_entities <= before
    assert len(provider.station_calls) == 1

    available_entity = next(
        item
        for item in er.async_entries_for_config_entry(registry, entry.entry_id)
        if item.unique_id
        == f"{provider_id}_{station.provider_id}_available_{entry.entry_id}"
    )
    summary_entity = next(
        item
        for item in er.async_entries_for_config_entry(registry, entry.entry_id)
        if item.unique_id
        == f"{provider_id}_{station.provider_id}_status_summary_{entry.entry_id}"
    )
    summary_state = hass.states.get(summary_entity.entity_id)
    available_state = hass.states.get(available_entity.entity_id)
    assert summary_state is not None
    assert available_state is not None
    assert station.name in summary_state.attributes["friendly_name"]
    assert available_state.state == "on"

    coordinator = entry.runtime_data
    coordinator.async_set_updated_data(
        {station.provider_id: replace(station, is_stale=True)}
    )
    await hass.async_block_till_done()
    stale_state = hass.states.get(available_entity.entity_id)
    assert stale_state is not None
    assert stale_state.state == "unavailable"
    coordinator.async_set_updated_data({station.provider_id: station})
    await hass.async_block_till_done()
    restored_state = hass.states.get(available_entity.entity_id)
    assert restored_state is not None
    assert restored_state.state == "on"

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    after = {
        item.unique_id
        for item in er.async_entries_for_config_entry(registry, entry.entry_id)
    }

    assert before == after
    assert len(provider.station_calls) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("favorite_count", [0, 1, 10, 50])
@pytest.mark.parametrize(
    ("provider_id", "provider_name", "country_code"),
    [
        (PROVIDER_NDW_DOT_NL, "NDW DOT-NL", "NL"),
        (PROVIDER_ECO_MOVEMENT_BE, "Eco-Movement Belgium", "BE"),
    ],
)
async def test_favorite_entity_and_device_growth_is_linear(
    hass,
    monkeypatch,
    sample_stations,
    favorite_count,
    provider_id,
    provider_name,
    country_code,
):
    shared_location = None
    if provider_id == PROVIDER_ECO_MOVEMENT_BE:
        assert sample_stations[0].location is not None
        shared_location = replace(
            sample_stations[0].location,
            provider_id="favorite-scaling-site",
            provider=provider_id,
            provider_name=provider_name,
            country_code=country_code,
            name="Synthetic shared site",
        )

    stations = tuple(
        replace(
            sample_stations[0],
            provider_id=f"favorite-scaling-{index}",
            name=f"Synthetic favorite {index}",
            latitude=52.0,
            longitude=5.0,
            distance_m=1000,
            connectors=(),
            provider=provider_id,
            provider_name=provider_name,
            country_code=country_code,
            location=shared_location,
            evse_id=f"BE*FAVORITE*{index}"
            if provider_id == PROVIDER_ECO_MOVEMENT_BE
            else None,
        )
        for index in range(favorite_count)
    )
    provider = FakeProvider([stations])
    provider.provider_id = provider_id
    provider.provider_name = provider_name
    provider.country_code = country_code
    monkeypatch.setattr(curbcharge, "create_provider", lambda *_args: provider)

    overrides: dict[str, object] = {CONF_PROVIDER: provider_id}
    if provider_id == PROVIDER_ECO_MOVEMENT_BE:
        overrides[CONF_API_TOKEN] = "test-token"
    entry = _entry(
        overrides,
        unique_id=f"favorite-scaling-{provider_id}-{favorite_count}",
        options={
            CONF_FAVOURITES: [_favorite_reference(station) for station in stations]
        },
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    entity_entries = er.async_entries_for_config_entry(
        er.async_get(hass), entry.entry_id
    )
    station_prefixes = tuple(
        f"{provider_id}_{station.provider_id}_" for station in stations
    )
    favorite_entities = [
        entity
        for entity in entity_entries
        if any(entity.unique_id.startswith(prefix) for prefix in station_prefixes)
    ]
    assert len(favorite_entities) == favorite_count * 13
    assert (
        sum(
            entity.unique_id.endswith(f"_favorite_status_{entry.entry_id}")
            for entity in favorite_entities
        )
        == favorite_count
    )

    device_registry = dr.async_get(hass)
    devices = dr.async_entries_for_config_entry(device_registry, entry.entry_id)
    station_identifiers = {
        station_device_identifier(provider_id, station.provider_id)
        for station in stations
    }
    assert (
        sum(
            _has_device(device_registry, entry.entry_id, identifier)
            for identifier in station_identifiers
        )
        == favorite_count
    )
    get_child_device = getattr(
        device_registry, "async_get_child_device_by_identifier", None
    )
    child_device_count = (
        sum(
            get_child_device(identifier, entry.entry_id) is not None
            for identifier in station_identifiers
        )
        if get_child_device is not None
        else 0
    )

    expected_parent_devices = (
        1 if provider_id == PROVIDER_ECO_MOVEMENT_BE and favorite_count else 0
    )
    assert len(devices) + child_device_count == favorite_count + expected_parent_devices


@pytest.mark.asyncio
async def test_station_availability_percentage_is_unavailable_during_provider_failure(
    hass, monkeypatch, sample_stations
):
    station = sample_stations[0]
    provider = FakeProvider([(station,), ChargingProviderError("offline"), (station,)])
    monkeypatch.setattr(curbcharge, "create_provider", lambda *_args: provider)
    entry = _entry()
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    availability_entity = next(
        entity
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
        if entity.unique_id
        == (
            f"{station.provider}_{station.provider_id}_availability_percentage_"
            f"{entry.entry_id}"
        )
    )
    connector_availability_entity = next(
        entity
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
        if entity.unique_id
        == (
            f"{station.provider}_{station.provider_id}_"
            f"connector_availability_percentage_{entry.entry_id}"
        )
    )

    state = hass.states.get(availability_entity.entity_id)
    assert state is not None
    assert float(state.state) == 100.0
    connector_state = hass.states.get(connector_availability_entity.entity_id)
    assert connector_state is not None
    assert float(connector_state.state) == 50.0

    coordinator = entry.runtime_data
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert not coordinator.last_update_success
    state = hass.states.get(availability_entity.entity_id)
    assert state is not None
    assert state.state == "unavailable"
    connector_state = hass.states.get(connector_availability_entity.entity_id)
    assert connector_state is not None
    assert connector_state.state == "unavailable"

    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert coordinator.last_update_success
    state = hass.states.get(availability_entity.entity_id)
    assert state is not None
    assert float(state.state) == 100.0
    connector_state = hass.states.get(connector_availability_entity.entity_id)
    assert connector_state is not None
    assert float(connector_state.state) == 50.0
    assert len(provider.station_calls) == 3


@pytest.mark.asyncio
async def test_nl_and_be_entries_refresh_fail_recover_and_reload_independently(
    hass, monkeypatch, sample_stations
):
    nl_station = _provider_station(
        sample_stations[0], PROVIDER_NDW_DOT_NL, "NDW DOT-NL", "NL"
    )
    be_station = _provider_station(
        sample_stations[0],
        PROVIDER_ECO_MOVEMENT_BE,
        "Eco-Movement Belgium",
        "BE",
    )
    nl_provider = FakeProvider(
        [
            (nl_station,),
            ChargingProviderError("offline"),
            (nl_station,),
            (nl_station,),
            (nl_station,),
        ]
    )
    nl_provider.provider_id = PROVIDER_NDW_DOT_NL
    nl_provider.provider_name = "NDW DOT-NL"
    nl_provider.country_code = "NL"
    be_provider = FakeProvider(
        [
            (be_station,),
            (be_station,),
            ChargingProviderError("offline"),
            (be_station,),
            (be_station,),
        ]
    )
    be_provider.provider_id = PROVIDER_ECO_MOVEMENT_BE
    be_provider.provider_name = "Eco-Movement Belgium"
    be_provider.country_code = "BE"
    providers = {
        PROVIDER_NDW_DOT_NL: nl_provider,
        PROVIDER_ECO_MOVEMENT_BE: be_provider,
    }
    monkeypatch.setattr(
        curbcharge,
        "create_provider",
        lambda provider_id, *_args: providers[provider_id],
    )

    nl_entry = _entry(
        {CONF_PROVIDER: PROVIDER_NDW_DOT_NL},
        unique_id="nl-search-area",
        entry_id="nl-entry",
    )
    be_entry = _entry(
        {
            CONF_PROVIDER: PROVIDER_ECO_MOVEMENT_BE,
            CONF_API_TOKEN: "test-token",
        },
        unique_id="be-search-area",
        entry_id="be-entry",
    )
    assert nl_entry.entry_id != be_entry.entry_id
    nl_entry.add_to_hass(hass)
    be_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(nl_entry.entry_id)
    await hass.async_block_till_done()
    assert nl_entry.runtime_data.provider_id == PROVIDER_NDW_DOT_NL
    assert be_entry.runtime_data.provider_id == PROVIDER_ECO_MOVEMENT_BE

    registry = er.async_get(hass)
    nl_entities = er.async_entries_for_config_entry(registry, nl_entry.entry_id)
    be_entities = er.async_entries_for_config_entry(registry, be_entry.entry_id)
    nl_unique_ids = {entity.unique_id for entity in nl_entities}
    be_unique_ids = {entity.unique_id for entity in be_entities}
    assert nl_unique_ids.isdisjoint(be_unique_ids)
    statistics_suffixes = (
        "nearby_available_stations",
        "nearby_minimum_price_per_kwh",
        "nearby_average_price_per_kwh",
        "nearby_maximum_price_per_kwh",
        "nearby_comparable_price_station_count",
    )
    assert {
        f"{nl_entry.entry_id}_{suffix}" for suffix in statistics_suffixes
    } <= nl_unique_ids
    assert {
        f"{be_entry.entry_id}_{suffix}" for suffix in statistics_suffixes
    } <= be_unique_ids

    nl_count = next(
        entity
        for entity in nl_entities
        if entity.unique_id == f"{nl_entry.entry_id}_nearby_charging_units"
    )
    be_count = next(
        entity
        for entity in be_entities
        if entity.unique_id == f"{be_entry.entry_id}_nearby_charging_units"
    )
    nl_available_connectors = next(
        entity
        for entity in nl_entities
        if entity.unique_id == f"{nl_entry.entry_id}_nearby_available_connectors"
    )
    be_available_connectors = next(
        entity
        for entity in be_entities
        if entity.unique_id == f"{be_entry.entry_id}_nearby_available_connectors"
    )
    nl_availability_percentage = next(
        entity
        for entity in nl_entities
        if entity.unique_id == f"{nl_entry.entry_id}_nearby_availability_percentage"
    )
    be_availability_percentage = next(
        entity
        for entity in be_entities
        if entity.unique_id == f"{be_entry.entry_id}_nearby_availability_percentage"
    )
    nl_available = next(
        entity
        for entity in nl_entities
        if entity.unique_id
        == (
            f"{PROVIDER_NDW_DOT_NL}_{nl_station.provider_id}_available_"
            f"{nl_entry.entry_id}"
        )
    )
    be_available = next(
        entity
        for entity in be_entities
        if entity.unique_id
        == (
            f"{PROVIDER_ECO_MOVEMENT_BE}_{be_station.provider_id}_available_"
            f"{be_entry.entry_id}"
        )
    )
    nl_count_state = hass.states.get(nl_count.entity_id)
    be_count_state = hass.states.get(be_count.entity_id)
    nl_available_connectors_state = hass.states.get(nl_available_connectors.entity_id)
    be_available_connectors_state = hass.states.get(be_available_connectors.entity_id)
    nl_percentage_state = hass.states.get(nl_availability_percentage.entity_id)
    be_percentage_state = hass.states.get(be_availability_percentage.entity_id)
    assert nl_count_state is not None and nl_count_state.state == "1"
    assert be_count_state is not None and be_count_state.state == "1"
    assert (
        nl_available_connectors_state is not None
        and nl_available_connectors_state.state == "2"
    )
    assert (
        be_available_connectors_state is not None
        and be_available_connectors_state.state == "2"
    )
    assert nl_percentage_state is not None
    assert float(nl_percentage_state.state) == 50.0
    assert be_percentage_state is not None
    assert float(be_percentage_state.state) == 50.0
    assert nl_count_state.attributes["country_code"] == "NL"
    assert be_count_state.attributes["country_code"] == "BE"
    assert nl_count_state.attributes["provider_id"] == PROVIDER_NDW_DOT_NL
    assert be_count_state.attributes["provider_id"] == PROVIDER_ECO_MOVEMENT_BE
    assert nl_count_state.attributes["supported_country_codes"][:2] == ["NL", "BE"]
    assert be_count_state.attributes["supported_country_codes"][:2] == ["NL", "BE"]
    assert nl_count_state.attributes["coverage_scope"] == "configured_search_area"
    assert be_count_state.attributes["coverage_scope"] == "configured_search_area"

    nl_coordinator = nl_entry.runtime_data
    be_coordinator = be_entry.runtime_data
    assert set(nl_coordinator.data) == {nl_station.provider_id}
    assert set(be_coordinator.data) == {be_station.provider_id}

    await asyncio.gather(
        nl_coordinator.async_refresh(),
        be_coordinator.async_refresh(),
    )
    await hass.async_block_till_done()
    assert not nl_coordinator.last_update_success
    assert be_coordinator.last_update_success
    assert hass.states.get(nl_count.entity_id).state == "unavailable"
    assert hass.states.get(nl_available_connectors.entity_id).state == "unavailable"
    assert hass.states.get(nl_availability_percentage.entity_id).state == "unavailable"
    assert hass.states.get(nl_available.entity_id).state == "unavailable"
    assert hass.states.get(be_count.entity_id).state == "1"
    assert hass.states.get(be_available_connectors.entity_id).state == "2"
    assert float(hass.states.get(be_availability_percentage.entity_id).state) == 50.0
    assert hass.states.get(be_available.entity_id).state == "on"

    await asyncio.gather(
        nl_coordinator.async_refresh(),
        be_coordinator.async_refresh(),
    )
    await hass.async_block_till_done()
    assert nl_coordinator.last_update_success
    assert not be_coordinator.last_update_success
    assert hass.states.get(nl_count.entity_id).state == "1"
    assert hass.states.get(nl_available_connectors.entity_id).state == "2"
    assert float(hass.states.get(nl_availability_percentage.entity_id).state) == 50.0
    assert hass.states.get(nl_available.entity_id).state == "on"
    assert hass.states.get(be_count.entity_id).state == "unavailable"
    assert hass.states.get(be_available_connectors.entity_id).state == "unavailable"
    assert hass.states.get(be_availability_percentage.entity_id).state == "unavailable"
    assert hass.states.get(be_available.entity_id).state == "unavailable"

    await asyncio.gather(
        nl_coordinator.async_refresh(),
        be_coordinator.async_refresh(),
    )
    await hass.async_block_till_done()
    assert nl_coordinator.last_update_success
    assert be_coordinator.last_update_success
    assert hass.states.get(nl_count.entity_id).state == "1"
    assert hass.states.get(be_count.entity_id).state == "1"
    assert hass.states.get(nl_available_connectors.entity_id).state == "2"
    assert hass.states.get(be_available_connectors.entity_id).state == "2"
    assert float(hass.states.get(nl_availability_percentage.entity_id).state) == 50.0
    assert float(hass.states.get(be_availability_percentage.entity_id).state) == 50.0

    assert await hass.config_entries.async_unload(nl_entry.entry_id)
    await hass.async_block_till_done()
    nl_unloaded_count = hass.states.get(nl_count.entity_id)
    assert nl_unloaded_count is not None
    assert nl_unloaded_count.state == "unavailable"
    nl_unloaded_available_connectors = hass.states.get(
        nl_available_connectors.entity_id
    )
    assert nl_unloaded_available_connectors is not None
    assert nl_unloaded_available_connectors.state == "unavailable"
    nl_unloaded_percentage = hass.states.get(nl_availability_percentage.entity_id)
    assert nl_unloaded_percentage is not None
    assert nl_unloaded_percentage.state == "unavailable"
    assert hass.states.get(be_count.entity_id).state == "1"
    assert hass.states.get(be_available_connectors.entity_id).state == "2"
    assert float(hass.states.get(be_availability_percentage.entity_id).state) == 50.0
    assert be_coordinator.last_update_success

    assert await hass.config_entries.async_setup(nl_entry.entry_id)
    await hass.async_block_till_done()
    assert {
        entity.unique_id
        for entity in er.async_entries_for_config_entry(registry, nl_entry.entry_id)
    } == nl_unique_ids
    assert hass.states.get(nl_count.entity_id).state == "1"
    assert hass.states.get(be_count.entity_id).state == "1"
    assert hass.states.get(nl_available_connectors.entity_id).state == "2"
    assert hass.states.get(be_available_connectors.entity_id).state == "2"
    assert float(hass.states.get(nl_availability_percentage.entity_id).state) == 50.0
    assert float(hass.states.get(be_availability_percentage.entity_id).state) == 50.0

    assert await hass.config_entries.async_unload(be_entry.entry_id)
    await hass.async_block_till_done()
    be_unloaded_count = hass.states.get(be_count.entity_id)
    assert be_unloaded_count is not None
    assert be_unloaded_count.state == "unavailable"
    be_unloaded_available_connectors = hass.states.get(
        be_available_connectors.entity_id
    )
    assert be_unloaded_available_connectors is not None
    assert be_unloaded_available_connectors.state == "unavailable"
    be_unloaded_percentage = hass.states.get(be_availability_percentage.entity_id)
    assert be_unloaded_percentage is not None
    assert be_unloaded_percentage.state == "unavailable"
    assert hass.states.get(nl_count.entity_id).state == "1"
    assert hass.states.get(nl_available_connectors.entity_id).state == "2"
    assert float(hass.states.get(nl_availability_percentage.entity_id).state) == 50.0

    assert await hass.config_entries.async_setup(be_entry.entry_id)
    await hass.async_block_till_done()
    assert {
        entity.unique_id
        for entity in er.async_entries_for_config_entry(registry, be_entry.entry_id)
    } == be_unique_ids
    assert hass.states.get(be_count.entity_id).state == "1"
    assert hass.states.get(nl_count.entity_id).state == "1"
    assert hass.states.get(be_available_connectors.entity_id).state == "2"
    assert hass.states.get(nl_available_connectors.entity_id).state == "2"
    assert float(hass.states.get(be_availability_percentage.entity_id).state) == 50.0
    assert float(hass.states.get(nl_availability_percentage.entity_id).state) == 50.0


@pytest.mark.asyncio
async def test_same_country_entries_keep_coverage_counts_per_search_area(
    hass, monkeypatch, sample_stations
):
    first, second = sample_stations[:2]
    providers = iter((FakeProvider([(first,)]), FakeProvider([(second,)])))
    monkeypatch.setattr(curbcharge, "create_provider", lambda *_args: next(providers))

    first_entry = _entry(
        unique_id="nl-area-one",
        entry_id="nl-area-one-entry",
    )
    first_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(first_entry.entry_id)
    await hass.async_block_till_done()

    second_entry = _entry(
        unique_id="nl-area-two",
        entry_id="nl-area-two-entry",
    )
    second_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(second_entry.entry_id)
    await hass.async_block_till_done()

    registry = er.async_get(hass)
    first_entities = er.async_entries_for_config_entry(registry, first_entry.entry_id)
    second_entities = er.async_entries_for_config_entry(registry, second_entry.entry_id)
    first_unique_ids = {entity.unique_id for entity in first_entities}
    second_unique_ids = {entity.unique_id for entity in second_entities}
    assert first_unique_ids.isdisjoint(second_unique_ids)

    first_count = next(
        entity
        for entity in first_entities
        if entity.unique_id == f"{first_entry.entry_id}_nearby_charging_units"
    )
    second_count = next(
        entity
        for entity in second_entities
        if entity.unique_id == f"{second_entry.entry_id}_nearby_charging_units"
    )
    first_state = hass.states.get(first_count.entity_id)
    second_state = hass.states.get(second_count.entity_id)
    assert first_state is not None and first_state.state == "1"
    assert second_state is not None and second_state.state == "1"
    assert first_state.attributes["country_code"] == "NL"
    assert second_state.attributes["country_code"] == "NL"
    assert first_state.attributes["coverage_scope"] == "configured_search_area"
    assert second_state.attributes["coverage_scope"] == "configured_search_area"

    first_coordinator = first_entry.runtime_data
    second_coordinator = second_entry.runtime_data
    assert set(first_coordinator.data) == {first.provider_id}
    assert set(second_coordinator.data) == {second.provider_id}


@pytest.mark.asyncio
async def test_legacy_netherlands_entry_loads_without_provider_field(
    hass, monkeypatch, sample_stations
):
    station = sample_stations[0]
    provider = FakeProvider([(station,)])
    calls: list[tuple[object, ...]] = []

    def create_provider(*args):
        calls.append(args)
        return provider

    monkeypatch.setattr(curbcharge, "create_provider", create_provider)
    legacy_data = dict(_entry().data)
    legacy_data.pop(CONF_PROVIDER)
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="legacy-netherlands-entry",
        data=legacy_data,
    )
    old_unique_id = entry.unique_id
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    device_identifier = (
        DOMAIN,
        f"{PROVIDER_NDW_DOT_NL}:{station.provider_id}",
    )
    assert calls[0][0] == PROVIDER_NDW_DOT_NL
    assert entry.runtime_data.provider_id == PROVIDER_NDW_DOT_NL
    assert entry.unique_id == old_unique_id
    assert _has_device(dr.async_get(hass), entry.entry_id, device_identifier)
    assert CONF_PROVIDER not in entry.data


@pytest.mark.asyncio
async def test_moving_search_adds_and_removes_station_entities_after_three_polls(
    hass, monkeypatch, sample_stations
):
    first, newly_discovered = sample_stations[:2]
    entity_id = "sensor.vehicle_location"
    initial = (52.0, 5.0)
    moved = (52.0011, 5.0)
    hass.states.async_set(
        entity_id,
        "moving",
        {CONF_LATITUDE: initial[0], CONF_LONGITUDE: initial[1]},
    )
    provider = FakeProvider(
        [(first,), (newly_discovered,), (newly_discovered,), (newly_discovered,)]
    )
    monkeypatch.setattr(curbcharge, "create_provider", lambda *_args: provider)
    entry = _entity_entry(entity_id)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    device_registry = dr.async_get(hass)
    first_identifier = (
        DOMAIN,
        f"{first.provider}:{first.provider_id}",
    )
    new_identifier = (
        DOMAIN,
        f"{newly_discovered.provider}:{newly_discovered.provider_id}",
    )

    assert _has_device(device_registry, entry.entry_id, first_identifier)
    assert not _has_device(device_registry, entry.entry_id, new_identifier)
    registry = er.async_get(hass)
    first_available = next(
        entity
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
        if entity.unique_id
        == f"{first.provider}_{first.provider_id}_available_{entry.entry_id}"
    )
    first_availability_percentage = next(
        entity
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
        if entity.unique_id
        == (
            f"{first.provider}_{first.provider_id}_availability_percentage_"
            f"{entry.entry_id}"
        )
    )

    hass.states.async_set(
        entity_id,
        "moving",
        {CONF_LATITUDE: moved[0], CONF_LONGITUDE: moved[1]},
    )
    await hass.async_block_till_done()
    assert len(provider.station_calls) == 1

    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert provider.station_calls[-1][:2] == moved
    assert _has_device(device_registry, entry.entry_id, first_identifier)
    assert _has_device(device_registry, entry.entry_id, new_identifier)
    assert first_available.unique_id == (
        f"{first.provider}_{first.provider_id}_available_{entry.entry_id}"
    )
    first_state = hass.states.get(first_available.entity_id)
    assert first_state is not None
    assert first_state.state == "unavailable"
    percentage_state = hass.states.get(first_availability_percentage.entity_id)
    assert percentage_state is not None
    assert percentage_state.state == "unavailable"

    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert _has_device(device_registry, entry.entry_id, first_identifier)

    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert first.provider_id in coordinator.removed_station_ids
    assert not _has_device(device_registry, entry.entry_id, first_identifier)
    assert _has_device(device_registry, entry.entry_id, new_identifier)
    entity_unique_ids = {
        entity.unique_id
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    assert (
        f"{first.provider}_{first.provider_id}_available_{entry.entry_id}"
        not in entity_unique_ids
    )
    assert (
        f"{first.provider}_{first.provider_id}_availability_percentage_{entry.entry_id}"
        not in entity_unique_ids
    )
    assert (
        f"{newly_discovered.provider}_{newly_discovered.provider_id}_available_{entry.entry_id}"
        in entity_unique_ids
    )
    assert (
        f"{newly_discovered.provider}_{newly_discovered.provider_id}_availability_percentage_{entry.entry_id}"
        in entity_unique_ids
    )


@pytest.mark.asyncio
async def test_connector_groups_are_added_and_missing_groups_keep_registry_state(
    hass, monkeypatch, sample_stations
):
    station = sample_stations[0]
    original_group = station.connectors[0]
    added_group = replace(
        original_group,
        provider_connector_id=f"{station.provider_id}:added-group",
        count=3,
        available_count=1,
    )
    updated_station = replace(station, connectors=(*station.connectors, added_group))
    missing_station = replace(
        updated_station,
        connectors=tuple(
            connector
            for connector in updated_station.connectors
            if connector.provider_connector_id != original_group.provider_connector_id
        ),
    )
    provider = FakeProvider([(station,), (updated_station,), (missing_station,)])
    monkeypatch.setattr(curbcharge, "create_provider", lambda *_args: provider)
    entry = _entry()
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    registry = er.async_get(hass)
    original_unique_id = (
        f"{station.provider}_{station.provider_id}_connector_group_"
        f"{original_group.provider_connector_id.rsplit(':', 1)[-1]}_{entry.entry_id}"
    )
    added_unique_id = (
        f"{station.provider}_{station.provider_id}_connector_group_added-group_"
        f"{entry.entry_id}"
    )
    original_registry_entry = next(
        entity
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
        if entity.unique_id == original_unique_id
    )
    registry.async_update_entity(
        original_registry_entry.entity_id, name="Custom connector group"
    )

    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert added_unique_id in {
        entity.unique_id
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
    }

    await coordinator.async_refresh()
    await hass.async_block_till_done()
    current_entries = er.async_entries_for_config_entry(registry, entry.entry_id)
    retained_group = next(
        entity for entity in current_entries if entity.unique_id == original_unique_id
    )
    assert retained_group.name == "Custom connector group"
    assert added_unique_id in {entity.unique_id for entity in current_entries}
    assert len(provider.station_calls) == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("reverse_setup", [False, True])
async def test_overlapping_station_entries_keep_independent_entities_and_cleanup(
    hass, monkeypatch, sample_stations, reverse_setup
):
    station = sample_stations[0]
    first_entry = _entry(
        unique_id="overlap-area-one",
        entry_id="overlap-entry-one",
        options={CONF_SEARCH_RADIUS: 100},
    )
    second_entry = _entry(
        unique_id="overlap-area-two",
        entry_id="overlap-entry-two",
        options={CONF_SEARCH_RADIUS: 200},
    )
    station_by_entry = {
        first_entry.entry_id: replace(station, distance_m=30),
        second_entry.entry_id: replace(station, distance_m=60),
    }
    setup_order = [first_entry, second_entry]
    if reverse_setup:
        setup_order.reverse()
    providers = {
        setup_order[0].entry_id: FakeProvider(
            [
                (station_by_entry[setup_order[0].entry_id],),
                ChargingProviderError("offline"),
                (),
                (),
                (),
            ]
        ),
        setup_order[1].entry_id: FakeProvider(
            [(station_by_entry[setup_order[1].entry_id],)]
        ),
    }
    provider_order = iter(providers[entry.entry_id] for entry in setup_order)
    monkeypatch.setattr(
        curbcharge, "create_provider", lambda *_args: next(provider_order)
    )
    for entry in setup_order:
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    registry = er.async_get(hass)
    device_registry = dr.async_get(hass)
    available_entities = {}
    for entry in (first_entry, second_entry):
        entities = er.async_entries_for_config_entry(registry, entry.entry_id)
        available_id = (
            f"{station.provider}_{station.provider_id}_available_{entry.entry_id}"
        )
        distance_id = (
            f"{station.provider}_{station.provider_id}_distance_{entry.entry_id}"
        )
        available = next(
            entity for entity in entities if entity.unique_id == available_id
        )
        distance = next(
            entity for entity in entities if entity.unique_id == distance_id
        )
        available_entities[entry.entry_id] = available
        assert hass.states.get(available.entity_id).state == "on"
        assert hass.states.get(distance.entity_id).state == str(
            station_by_entry[entry.entry_id].distance_m
        )

    assert _has_device(
        device_registry,
        first_entry.entry_id,
        station_device_identifier(station.provider, station.provider_id),
    )
    assert _has_device(
        device_registry,
        second_entry.entry_id,
        station_device_identifier(station.provider, station.provider_id),
    )

    removed_entry = setup_order[0]
    survivor_entry = setup_order[1]
    removed_device = _device_for_identifier(
        device_registry,
        removed_entry.entry_id,
        station_device_identifier(station.provider, station.provider_id),
    )
    assert removed_device is not None
    orphan = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{station.provider}_{station.provider_id}_orphan",
        config_entry=removed_entry,
        device_id=removed_device.id,
    )
    removed_coordinator = removed_entry.runtime_data
    await removed_coordinator.async_refresh()
    await hass.async_block_till_done()
    assert not removed_coordinator.last_update_success
    assert (
        hass.states.get(available_entities[removed_entry.entry_id].entity_id).state
        == "unavailable"
    )
    assert (
        hass.states.get(available_entities[survivor_entry.entry_id].entity_id).state
        == "on"
    )

    for _ in range(3):
        await removed_coordinator.async_refresh()
        await hass.async_block_till_done()

    removed_station_id = (
        f"{station.provider}_{station.provider_id}_available_{removed_entry.entry_id}"
    )
    survivor_station_id = (
        f"{station.provider}_{station.provider_id}_available_{survivor_entry.entry_id}"
    )
    assert removed_station_id not in {
        entity.unique_id
        for entity in er.async_entries_for_config_entry(
            registry, removed_entry.entry_id
        )
    }
    assert registry.async_get_entity_id("sensor", DOMAIN, orphan.unique_id) is None
    assert survivor_station_id in {
        entity.unique_id
        for entity in er.async_entries_for_config_entry(
            registry, survivor_entry.entry_id
        )
    }
    assert _has_device(
        device_registry,
        survivor_entry.entry_id,
        station_device_identifier(station.provider, station.provider_id),
    )
    assert not _has_device(
        device_registry,
        removed_entry.entry_id,
        station_device_identifier(station.provider, station.provider_id),
    )


@pytest.mark.asyncio
async def test_returning_station_is_not_removed_while_cleanup_waits_for_lock(
    hass, monkeypatch, sample_stations
):
    station = sample_stations[0]
    provider = FakeProvider([(station,), (), (), (), (station,)])
    monkeypatch.setattr(curbcharge, "create_provider", lambda *_args: provider)
    entry = _entry()
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    identifier = station_device_identifier(station.provider, station.provider_id)
    device_registry = dr.async_get(hass)
    assert _has_device(device_registry, entry.entry_id, identifier)

    async with coordinator.station_removal_lock:
        for _ in range(3):
            await coordinator.async_refresh()
            await asyncio.sleep(0)
        assert station.provider_id in coordinator.removed_station_ids

        await coordinator.async_refresh()
        await asyncio.sleep(0)
        assert station.provider_id in coordinator.data

    await hass.async_block_till_done()

    assert station.provider_id not in coordinator.removed_station_ids
    assert _has_device(device_registry, entry.entry_id, identifier)


@pytest.mark.asyncio
async def test_stations_with_the_same_address_get_unique_device_names(
    hass, monkeypatch, sample_stations
):
    first, second = sample_stations[:2]
    second = replace(second, name=first.name, address=first.address)
    provider = FakeProvider([(first, second)])
    monkeypatch.setattr(curbcharge, "create_provider", lambda *_args: provider)
    entry = _entry()
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    names = [device.name for device in devices]

    assert len(devices) == 2
    assert len(set(names)) == 2
    assert set(names) == {
        f"{station.name} ({station.provider}:{station.provider_id})"
        for station in (first, second)
    }


def test_empty_location_device_cleanup_removes_orphaned_device(hass, monkeypatch):
    entry = _entry()
    parent_identifier = location_device_identifier(
        PROVIDER_ECO_MOVEMENT_BE, "empty-site"
    )
    parent_device = SimpleNamespace(
        id="parent-device",
        identifiers={parent_identifier},
        config_entries=set(),
    )
    removed_devices = []
    device_registry = SimpleNamespace(
        async_update_device=lambda _device_id, **_kwargs: parent_device,
        async_remove_device=removed_devices.append,
    )
    monkeypatch.setattr(
        curbcharge_entity.dr,
        "async_get",
        lambda _hass: device_registry,
    )
    monkeypatch.setattr(
        curbcharge_entity.dr,
        "async_entries_for_config_entry",
        lambda _registry, _entry_id: [parent_device],
    )
    monkeypatch.setattr(
        curbcharge_entity.dr,
        "async_entries_for_parent_device",
        lambda _registry, _device_id: (),
        raising=False,
    )
    monkeypatch.setattr(curbcharge_entity.er, "async_get", lambda _hass: object())
    monkeypatch.setattr(
        curbcharge_entity.er,
        "async_entries_for_device",
        lambda _registry, _device_id: (),
    )

    cleanup_location_device_if_unused(hass, entry, parent_identifier)

    assert removed_devices == [parent_device.id]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "remove_parent_before_final_cleanup",
    [False, True],
    ids=("cleanup-parent", "parent-already-removed"),
)
@pytest.mark.parametrize(
    "use_legacy_via_device",
    [False, True],
    ids=("child-device-info", "legacy-via-device"),
)
async def test_belgium_evse_devices_are_children_of_location_and_cleanup_parent(
    hass,
    monkeypatch,
    sample_stations,
    remove_parent_before_final_cleanup,
    use_legacy_via_device,
):
    if use_legacy_via_device:
        monkeypatch.setattr(dr, "ChildDeviceInfo", None, raising=False)

    sample_station = sample_stations[0]
    assert sample_station.location is not None
    location = replace(
        sample_station.location,
        provider_id="site-1",
        provider=PROVIDER_ECO_MOVEMENT_BE,
        provider_name="Eco-Movement Belgium",
        country_code="BE",
        name="Example charging site",
    )
    first_evse = replace(
        sample_station,
        provider_id="evse-1",
        name="EVSE 1",
        provider=PROVIDER_ECO_MOVEMENT_BE,
        provider_name="Eco-Movement Belgium",
        country_code="BE",
        location=location,
        evse_id=None,
    )
    second_evse = replace(
        first_evse,
        provider_id="evse-2",
        name="EVSE 2",
    )
    provider = FakeProvider(
        [
            (first_evse, second_evse),
            (second_evse,),
            (second_evse,),
            (second_evse,),
            (),
            (),
            (),
        ]
    )
    provider.provider_id = PROVIDER_ECO_MOVEMENT_BE
    provider.provider_name = "Eco-Movement Belgium"
    provider.country_code = "BE"
    monkeypatch.setattr(curbcharge, "create_provider", lambda *_args: provider)
    entry = _entry(
        {CONF_PROVIDER: PROVIDER_ECO_MOVEMENT_BE, CONF_API_TOKEN: "test-token"}
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    device_registry = dr.async_get(hass)
    parent_identifier = location_device_identifier(
        PROVIDER_ECO_MOVEMENT_BE, location.provider_id
    )
    parent_device = next(
        device
        for device in dr.async_entries_for_config_entry(device_registry, entry.entry_id)
        if parent_identifier in device.identifiers
    )

    def evse_device(evse_id: str):
        identifier = station_device_identifier(PROVIDER_ECO_MOVEMENT_BE, evse_id)
        get_child = getattr(
            device_registry, "async_get_child_device_by_identifier", None
        )
        child = get_child(identifier, entry.entry_id) if get_child is not None else None
        if child is not None:
            return child
        return next(
            (
                device
                for device in dr.async_entries_for_config_entry(
                    device_registry, entry.entry_id
                )
                if identifier in device.identifiers
            ),
            None,
        )

    entity_registry = er.async_get(hass)
    site_summary_unique_id = (
        f"{PROVIDER_ECO_MOVEMENT_BE}_site-1_site_summary_{entry.entry_id}"
    )
    site_summary_entry = next(
        registry_entry
        for registry_entry in er.async_entries_for_config_entry(
            entity_registry, entry.entry_id
        )
        if registry_entry.unique_id == site_summary_unique_id
    )
    assert site_summary_entry.device_id == parent_device.id

    first_device = evse_device("evse-1")
    second_device = evse_device("evse-2")
    assert first_device is not None
    assert second_device is not None
    assert getattr(first_device, "parent_device_id", None) == parent_device.id or (
        getattr(first_device, "via_device_id", None) == parent_device.id
    )
    assert getattr(second_device, "parent_device_id", None) == parent_device.id or (
        getattr(second_device, "via_device_id", None) == parent_device.id
    )

    for _ in range(3):
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
    assert evse_device("evse-1") is None
    assert evse_device("evse-2") is not None
    assert parent_device in dr.async_entries_for_config_entry(
        device_registry, entry.entry_id
    )
    assert site_summary_unique_id in {
        registry_entry.unique_id
        for registry_entry in er.async_entries_for_config_entry(
            entity_registry, entry.entry_id
        )
    }

    if remove_parent_before_final_cleanup:
        device_registry.async_remove_device(parent_device.id)

    for _ in range(3):
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
    assert evse_device("evse-2") is None
    assert site_summary_unique_id not in {
        registry_entry.unique_id
        for registry_entry in er.async_entries_for_config_entry(
            entity_registry, entry.entry_id
        )
    }
    assert parent_identifier not in {
        identifier
        for device in dr.async_entries_for_config_entry(device_registry, entry.entry_id)
        for identifier in device.identifiers
    }


def test_entry_location_rejects_invalid_or_incomplete_coordinates(hass):
    invalid_locations = (
        {CONF_LOCATION_SOURCE: LOCATION_MANUAL},
        {CONF_LATITUDE: True, CONF_LONGITUDE: 5},
        {CONF_LATITUDE: float("nan"), CONF_LONGITUDE: 5},
        {CONF_LATITUDE: 91, CONF_LONGITUDE: 5},
        {CONF_LATITUDE: 52, CONF_LONGITUDE: 181},
    )
    for location in invalid_locations:
        assert curbcharge._entry_location(hass, location) is None

    hass.config.latitude = 0
    hass.config.longitude = 0
    assert (
        curbcharge._entry_location(hass, {CONF_LOCATION_SOURCE: LOCATION_HOME}) is None
    )

    hass.config.latitude = 52
    hass.config.longitude = 5
    assert curbcharge._entry_location(hass, {CONF_LOCATION_SOURCE: LOCATION_HOME}) == (
        52.0,
        5.0,
    )


@pytest.mark.asyncio
async def test_setup_requires_a_valid_location(hass):
    entry = _entry({CONF_LATITUDE: None, CONF_LONGITUDE: None})

    with pytest.raises(ConfigEntryNotReady) as error:
        await curbcharge.async_setup_entry(hass, entry)

    assert error.value.translation_key == "location_not_configured"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("overrides", "expected_interval"),
    [
        ({}, DEFAULT_SCAN_INTERVAL_MINUTES),
        ({CONF_SCAN_INTERVAL: 12}, 12),
    ],
)
async def test_setup_uses_initial_scan_interval(
    hass, monkeypatch, overrides, expected_interval
):
    entry = _entry(overrides)
    provider = FakeProvider([()])
    monkeypatch.setattr(curbcharge, "create_provider", lambda *_args: provider)
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    assert entry.runtime_data.scan_interval_minutes == expected_interval
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.asyncio
async def test_setup_loads_ev_estimate_settings(hass, monkeypatch):
    settings = EVEstimateSettings(
        soc_entity="sensor.ev_soc",
        capacity_entity="sensor.ev_capacity",
        target_soc=80,
        assumed_power_kw=7.2,
    )
    entry = _entry(options={CONF_EV_ESTIMATES: settings.as_config()})
    monkeypatch.setattr(
        curbcharge, "create_provider", lambda *_args: FakeProvider([()])
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    assert entry.runtime_data.ev_estimate_settings == settings
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.asyncio
async def test_ev_estimates_update_when_vehicle_sensor_changes(
    hass, monkeypatch, sample_stations
):
    base_station = sample_stations[0]
    connector = replace(
        base_station.connectors[0],
        status=ConnectorStatus.AVAILABLE,
        count=1,
        available_count=1,
        max_power_kw=300,
    )
    station = replace(
        base_station,
        distance_m=10,
        connectors=(connector,),
        tariff=ChargingTariff(
            "EUR", Decimal("0.35"), Decimal("2.50"), None, None, "test"
        ),
        tariff_status=None,
        availability_reported=True,
    )
    settings = EVEstimateSettings(
        soc_entity="sensor.ev_soc",
        capacity_entity="sensor.ev_capacity",
        target_soc=80,
        assumed_power_kw=10,
    )
    hass.states.async_set("sensor.ev_soc", "50", {"unit_of_measurement": "%"})
    hass.states.async_set("sensor.ev_capacity", "60", {"unit_of_measurement": "kWh"})
    provider = FakeProvider([(station,)])
    monkeypatch.setattr(curbcharge, "create_provider", lambda *_args: provider)
    entry = _entry(options={CONF_EV_ESTIMATES: settings.as_config()})
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    registry = er.async_get(hass)
    cost_entity_id = registry.async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_estimated_charging_cost"
    )
    duration_entity_id = registry.async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_estimated_charging_duration"
    )
    assert cost_entity_id is not None
    assert duration_entity_id is not None
    assert hass.states.get(cost_entity_id).state == "8.8"
    assert hass.states.get(duration_entity_id).state == "1.8"

    hass.states.async_set("sensor.ev_soc", "60", {"unit_of_measurement": "%"})
    await hass.async_block_till_done()

    assert hass.states.get(cost_entity_id).state == "6.7"
    assert hass.states.get(duration_entity_id).state == "1.2"
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.freeze_time("2026-12-01T08:00:00+00:00")
async def test_departure_goal_updates_on_inputs_availability_and_time(
    hass, monkeypatch, sample_stations, freezer
):
    station = replace(sample_stations[0], is_open=True)
    favorite = FavouriteStationReference.from_station(station)
    settings = EVEstimateSettings(
        soc_entity="sensor.ev_soc",
        capacity_entity="sensor.ev_capacity",
        assumed_power_kw=6,
        target_soc=80,
        departure_entity="sensor.departure",
        departure_buffer_minutes=15,
        departure_favourite_ids=(station.provider_id,),
    )
    hass.states.async_set("sensor.ev_soc", "50", {"unit_of_measurement": "%"})
    hass.states.async_set("sensor.ev_capacity", "60", {"unit_of_measurement": "kWh"})
    hass.states.async_set(
        "sensor.departure", "2026-12-01T13:00:00Z", {"device_class": "timestamp"}
    )
    provider = FakeProvider([(station,)])
    monkeypatch.setattr(curbcharge, "create_provider", lambda *_args: provider)
    entry = _entry(
        options={
            CONF_EV_ESTIMATES: settings.as_config(),
            CONF_FAVOURITES: [favorite.as_config()],
            CONF_SCAN_INTERVAL: 1440,
        }
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    entity_id = er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_departure_goal"
    )
    assert entity_id is not None
    assert hass.states.get(entity_id).state == "on_track"
    for hour, minute, expected in [(9, 15, "urgent"), (9, 45, "not_achievable")]:
        now = datetime(2026, 12, 1, hour, minute, tzinfo=UTC)
        freezer.move_to(now)
        async_fire_time_changed(hass, now)
        await hass.async_block_till_done()
        assert hass.states.get(entity_id).state == expected
    hass.states.async_set(
        "sensor.departure", "2026-12-01T14:00:00Z", {"device_class": "timestamp"}
    )
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state == "on_track"
    for soc, expected in [
        ("80", "target_met"),
        ("unavailable", "unknown"),
        ("50", "on_track"),
    ]:
        hass.states.async_set("sensor.ev_soc", soc, {"unit_of_measurement": "%"})
        await hass.async_block_till_done()
        assert hass.states.get(entity_id).state == expected
    coordinator = entry.runtime_data
    coordinator.async_set_updated_data(
        {station.provider_id: replace(station, is_stale=True)}
    )
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state == "not_achievable"
    coordinator.async_set_updated_data({station.provider_id: station})
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state == "on_track"
    assert len(provider.station_calls) == 1
    assert await hass.config_entries.async_unload(entry.entry_id)
    unloaded_state = hass.states.get(entity_id)
    assert unloaded_state is None or unloaded_state.state == "unavailable"
    now = datetime(2026, 12, 1, 15, tzinfo=UTC)
    freezer.move_to(now)
    async_fire_time_changed(hass, now)
    await hass.async_block_till_done()
    assert hass.states.get(entity_id) is unloaded_state
    assert len(provider.station_calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("key", "value"),
    [
        (CONF_PROVIDER, "unsupported"),
        (CONF_SEARCH_RADIUS, 1),
        (CONF_MAX_STATIONS, 0),
        (CONF_SCAN_INTERVAL, 0),
        (CONF_INCLUDE_UNKNOWN, 1),
        (CONF_FAVOURITES, "invalid"),
    ],
)
async def test_setup_rejects_invalid_options(hass, key, value):
    entry = _entry({key: value})

    with pytest.raises(ConfigEntryNotReady) as error:
        await curbcharge.async_setup_entry(hass, entry)

    assert error.value.translation_key == "invalid_config"


@pytest.mark.asyncio
async def test_setup_rejects_malformed_saved_personalization_profile(hass):
    entry = _entry(options={CONF_PERSONALIZATION: {"unknown": True}})

    with pytest.raises(ConfigEntryNotReady) as error:
        await curbcharge.async_setup_entry(hass, entry)

    assert error.value.translation_key == "invalid_config"


@pytest.mark.asyncio
@pytest.mark.parametrize("option", [CONF_EV_ESTIMATES, CONF_STOP_COSTS])
async def test_setup_rejects_malformed_saved_estimate_options(hass, option):
    entry = _entry(options={option: {"unknown": True}})

    with pytest.raises(ConfigEntryNotReady) as error:
        await curbcharge.async_setup_entry(hass, entry)

    assert error.value.translation_key == "invalid_config"


async def test_stop_costs_update_on_vehicle_inputs_and_reload_for_overrides(
    hass, monkeypatch, sample_stations
):
    station = replace(
        sample_stations[0],
        tariff=ChargingTariff(
            "EUR", Decimal("0.35"), Decimal("2.5"), None, None, "test"
        ),
        tariff_status=None,
    )
    favorite = FavouriteStationReference.from_station(station)
    vehicle = EVEstimateSettings(
        soc_entity="sensor.ev_soc",
        capacity_entity="sensor.ev_capacity",
        target_soc=80,
        assumed_power_kw=10,
    )
    rule = StopCostOverride(
        currency="EUR",
        energy_price_per_kwh=Decimal("0.25"),
        session_fee=Decimal(1),
        charging_price_per_minute=Decimal(0),
        parking_type="free",
    )
    settings = StopCostSettings(
        (station.provider_id,), overrides={station.provider_id: rule}
    )
    entry = _entry(
        options={
            CONF_EV_ESTIMATES: vehicle.as_config(),
            CONF_FAVOURITES: [favorite.as_config()],
            CONF_STOP_COSTS: settings.as_config(),
        }
    )
    provider = FakeProvider([(station,)])
    monkeypatch.setattr(curbcharge, "create_provider", lambda *_args: provider)
    hass.states.async_set("sensor.ev_soc", "50", {"unit_of_measurement": "%"})
    hass.states.async_set("sensor.ev_capacity", "60", {"unit_of_measurement": "kWh"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert entry.runtime_data.stop_cost_settings == settings
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_favorite_stop_costs"
    )
    assert hass.states.get(entity_id).state == "complete"
    assert hass.states.get(entity_id).attributes["cheapest_total"] == 5.5
    calls = len(provider.station_calls)
    hass.states.async_set("sensor.ev_soc", "60", {"unit_of_measurement": "%"})
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).attributes["cheapest_total"] == 4
    assert len(provider.station_calls) == calls
    changed = replace(
        settings,
        overrides={
            station.provider_id: replace(rule, energy_price_per_kwh=Decimal("0.5"))
        },
    )
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_STOP_COSTS: changed.as_config()}
    )
    await hass.async_block_till_done()
    assert entry.runtime_data.stop_cost_settings == changed
    assert hass.states.get(entity_id).attributes["cheapest_total"] == 7
    assert (
        registry.async_get_entity_id(
            "sensor", DOMAIN, f"{entry.entry_id}_favorite_stop_costs"
        )
        == entity_id
    )
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "filters",
    [
        {CONF_CONNECTOR_TYPES: ["UNKNOWN_CODE"]},
        {CONF_MIN_POWER_KW: 0},
        {CONF_MIN_POWER_KW: float("inf")},
        {CONF_REQUIRE_AVAILABLE: 1},
    ],
)
async def test_setup_rejects_invalid_discovery_filter_settings(hass, filters):
    entry = _entry(filters)

    with pytest.raises(ConfigEntryNotReady) as error:
        await curbcharge.async_setup_entry(hass, entry)

    assert error.value.translation_key == "invalid_config"


@pytest.mark.asyncio
@pytest.mark.parametrize("threshold", [True, -1, 100.5])
async def test_setup_rejects_invalid_entity_movement_threshold(hass, threshold):
    entity_id = "sensor.vehicle_location"
    hass.states.async_set(
        entity_id,
        "moving",
        {CONF_LATITUDE: 52.0, CONF_LONGITUDE: 5.0},
    )
    entry = _entity_entry(
        entity_id,
        options={CONF_LOCATION_MOVEMENT_THRESHOLD: threshold},
    )

    with pytest.raises(ConfigEntryNotReady) as error:
        await curbcharge.async_setup_entry(hass, entry)

    assert error.value.translation_key == "invalid_config"


@pytest.mark.asyncio
async def test_setup_requires_a_belgium_token(hass):
    entry = _entry({CONF_PROVIDER: PROVIDER_ECO_MOVEMENT_BE})

    with pytest.raises(ConfigEntryNotReady) as error:
        await curbcharge.async_setup_entry(hass, entry)

    assert error.value.translation_key == "invalid_config"


@pytest.mark.asyncio
async def test_setup_rejects_a_malformed_belgium_token(hass):
    entry = _entry(
        {
            CONF_PROVIDER: PROVIDER_ECO_MOVEMENT_BE,
            CONF_API_TOKEN: "bad\nheader",
        }
    )

    with pytest.raises(ConfigEntryNotReady) as error:
        await curbcharge.async_setup_entry(hass, entry)

    assert error.value.translation_key == "invalid_config"


@pytest.mark.asyncio
async def test_setup_passes_belgium_token_to_provider_factory(hass, monkeypatch):
    token = "test-belgium-token"
    entry = _entry(
        {
            CONF_PROVIDER: PROVIDER_ECO_MOVEMENT_BE,
            CONF_API_TOKEN: token,
        }
    )
    provider = FakeProvider([()])
    calls: list[tuple[object, ...]] = []

    def create_provider(*args):
        calls.append(args)
        return provider

    monkeypatch.setattr(curbcharge, "create_provider", create_provider)
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert calls[0][0] == PROVIDER_ECO_MOVEMENT_BE
    assert calls[0][2:] == (hass, token)
    assert entry.runtime_data.provider_id == PROVIDER_NDW_DOT_NL


@pytest.mark.asyncio
async def test_setup_translates_provider_initialization_error(hass, monkeypatch):
    entry = _entry()

    def fail_provider(*_args):
        raise ChargingProviderError("private provider details")

    monkeypatch.setattr(curbcharge, "create_provider", fail_provider)

    with pytest.raises(ConfigEntryNotReady) as error:
        await curbcharge.async_setup_entry(hass, entry)

    assert error.value.translation_key == "unsupported_provider"


@pytest.mark.asyncio
async def test_setup_error_notification_preserves_config_entry_error(hass, monkeypatch):
    entry = _entry(
        {CONF_LOCATION_SOURCE: LOCATION_ENTITY},
        options={CONF_NOTIFY_ON_ERROR: True},
    )
    create_notification = AsyncMock()
    monkeypatch.setattr(
        curbcharge, "async_create_error_notification", create_notification
    )

    with pytest.raises(ConfigEntryNotReady) as error:
        await curbcharge.async_setup_entry(hass, entry)

    assert error.value.translation_key == "location_not_configured"
    create_notification.assert_awaited_once_with(
        hass, entry.entry_id, "setup", "location_not_configured"
    )


@pytest.mark.asyncio
async def test_setup_error_notifications_are_opt_in(hass, monkeypatch):
    entry = _entry({CONF_LOCATION_SOURCE: LOCATION_ENTITY})
    create_notification = AsyncMock()
    monkeypatch.setattr(
        curbcharge, "async_create_error_notification", create_notification
    )

    with pytest.raises(ConfigEntryNotReady):
        await curbcharge.async_setup_entry(hass, entry)

    create_notification.assert_not_awaited()


@pytest.mark.asyncio
async def test_setup_error_notification_remains_after_setup_recovers(hass, monkeypatch):
    entry = _entry(
        {CONF_LOCATION_SOURCE: LOCATION_ENTITY},
        options={CONF_NOTIFY_ON_ERROR: True},
    )
    entry.add_to_hass(hass)
    create_notification = AsyncMock()
    dismiss_notification = Mock()
    dismiss_notifications = Mock()
    monkeypatch.setattr(
        curbcharge, "async_create_error_notification", create_notification
    )
    monkeypatch.setattr(
        coordinator_module, "async_dismiss_error_notification", dismiss_notification
    )
    monkeypatch.setattr(
        curbcharge, "async_dismiss_error_notifications", dismiss_notifications
    )

    with pytest.raises(ConfigEntryNotReady):
        await curbcharge.async_setup_entry(hass, entry)

    hass.config_entries.async_update_entry(
        entry,
        data={**entry.data, CONF_LOCATION_SOURCE: LOCATION_MANUAL},
    )
    entry._async_set_state(  # noqa: SLF001
        hass, ConfigEntryState.SETUP_IN_PROGRESS, None
    )
    monkeypatch.setattr(
        curbcharge, "create_provider", lambda *_args: FakeProvider([()])
    )
    monkeypatch.setattr(hass.config_entries, "async_forward_entry_setups", AsyncMock())

    assert await curbcharge.async_setup_entry(hass, entry)

    create_notification.assert_awaited_once_with(
        hass, entry.entry_id, "setup", "location_not_configured"
    )
    dismiss_notification.assert_not_called()
    dismiss_notifications.assert_not_called()


@pytest.mark.asyncio
async def test_platform_setup_error_creates_notification_and_propagates(
    hass, monkeypatch
):
    entry = _entry(options={CONF_NOTIFY_ON_ERROR: True})
    entry.add_to_hass(hass)
    entry._async_set_state(  # noqa: SLF001
        hass, ConfigEntryState.SETUP_IN_PROGRESS, None
    )
    monkeypatch.setattr(
        curbcharge, "create_provider", lambda *_args: FakeProvider([()])
    )
    create_notification = AsyncMock()
    monkeypatch.setattr(
        curbcharge, "async_create_error_notification", create_notification
    )
    monkeypatch.setattr(
        hass.config_entries,
        "async_forward_entry_setups",
        AsyncMock(side_effect=HomeAssistantError("platform setup failed")),
    )

    with pytest.raises(HomeAssistantError, match="platform setup failed"):
        await curbcharge.async_setup_entry(hass, entry)

    create_notification.assert_awaited_once_with(
        hass, entry.entry_id, "setup", "setup_failed"
    )


@pytest.mark.asyncio
async def test_remove_entry_dismisses_its_notifications(hass, monkeypatch):
    entry = _entry()
    dismiss_notifications = Mock()
    monkeypatch.setattr(
        curbcharge, "async_dismiss_error_notifications", dismiss_notifications
    )

    await curbcharge.async_remove_entry(hass, entry)

    dismiss_notifications.assert_called_once_with(hass, entry.entry_id)


@pytest.mark.asyncio
async def test_disabling_error_notifications_dismisses_without_refreshing(
    hass, monkeypatch
):
    entry = _entry(options={CONF_NOTIFY_ON_ERROR: False})
    entry.add_to_hass(hass)
    provider = FakeProvider([()])
    coordinator = CurbChargeCoordinator(
        hass,
        provider,
        52.0,
        5.0,
        500,
        10,
        5,
        True,
        config_entry=entry,
        notify_on_error=True,
    )
    entry.runtime_data = coordinator
    dismiss_notifications = Mock()
    monkeypatch.setattr(
        curbcharge, "async_dismiss_error_notifications", dismiss_notifications
    )

    await curbcharge._async_options_updated(hass, entry)

    assert not coordinator.notify_on_error
    assert provider.station_calls == []
    dismiss_notifications.assert_called_once_with(hass, entry.entry_id)


@pytest.mark.asyncio
async def test_invalid_error_notification_option_reloads_entry(hass, monkeypatch):
    entry = _entry(options={CONF_NOTIFY_ON_ERROR: "yes"})
    entry.add_to_hass(hass)
    reload_entry = AsyncMock()
    monkeypatch.setattr(hass.config_entries, "async_reload", reload_entry)

    await curbcharge._async_options_updated(hass, entry)

    reload_entry.assert_awaited_once_with(entry.entry_id)


@pytest.mark.asyncio
async def test_enabling_error_notifications_during_outage_notifies_without_refreshing(
    hass, monkeypatch
):
    entry = _entry(options={CONF_NOTIFY_ON_ERROR: True})
    entry.add_to_hass(hass)
    provider = FakeProvider([()])
    coordinator = CurbChargeCoordinator(
        hass,
        provider,
        52.0,
        5.0,
        500,
        10,
        5,
        True,
        config_entry=entry,
    )
    await coordinator._log_update_unavailable("ProviderRateLimitError", "rate_limited")
    entry.runtime_data = coordinator
    create_notification = AsyncMock()
    monkeypatch.setattr(
        coordinator_module, "async_create_error_notification", create_notification
    )

    await curbcharge._async_options_updated(hass, entry)

    assert coordinator.notify_on_error
    assert provider.station_calls == []
    create_notification.assert_awaited_once_with(
        hass, entry.entry_id, "provider", "rate_limited"
    )


@pytest.mark.asyncio
async def test_setup_translates_first_refresh_failure(hass, monkeypatch):
    entry = _entry()
    provider = FakeProvider([ChargingProviderError("private provider details")])
    monkeypatch.setattr(curbcharge, "create_provider", lambda *_args: provider)
    entry.add_to_hass(hass)

    assert not await hass.config_entries.async_setup(entry.entry_id)


@pytest.mark.asyncio
async def test_setup_translates_first_refresh_rate_limit(hass, monkeypatch):
    entry = _entry()
    provider = FakeProvider([ProviderRateLimitError("limited", retry_after=600)])
    monkeypatch.setattr(curbcharge, "create_provider", lambda *_args: provider)
    entry.add_to_hass(hass)
    entry._async_set_state(  # noqa: SLF001
        hass, ConfigEntryState.SETUP_IN_PROGRESS, None
    )

    with pytest.raises(ConfigEntryNotReady) as error:
        await curbcharge.async_setup_entry(hass, entry)

    assert len(provider.station_calls) == 1
    assert error.value.translation_domain == DOMAIN
    assert error.value.translation_key == "rate_limited"


@pytest.mark.asyncio
async def test_entity_location_updates_on_polls_without_state_change_requests(
    hass, monkeypatch, sample_stations
):
    entity_id = "sensor.vehicle_location"
    initial = (52.0, 5.0)
    subthreshold = (52.0005, 5.0)
    moved = (52.0011, 5.0)
    hass.states.async_set(
        entity_id,
        "moving",
        {CONF_LATITUDE: initial[0], CONF_LONGITUDE: initial[1]},
    )
    station = sample_stations[0]
    provider = FakeProvider([(station,), (station,), (station,)])
    monkeypatch.setattr(curbcharge, "create_provider", lambda *_args: provider)
    entry = _entity_entry(entity_id)
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data

    assert coordinator.location_movement_threshold_m == (
        DEFAULT_LOCATION_MOVEMENT_THRESHOLD_M
    )
    assert provider.station_calls[0][:2] == initial
    assert CONF_LATITUDE not in entry.data
    assert CONF_LONGITUDE not in entry.data

    hass.states.async_set(
        entity_id,
        "moving",
        {CONF_LATITUDE: subthreshold[0], CONF_LONGITUDE: subthreshold[1]},
    )
    await hass.async_block_till_done()
    assert len(provider.station_calls) == 1

    await coordinator.async_refresh()
    assert provider.station_calls[-1][:2] == initial

    hass.states.async_set(
        entity_id,
        "moving",
        {CONF_LATITUDE: moved[0], CONF_LONGITUDE: moved[1]},
    )
    await hass.async_block_till_done()
    assert len(provider.station_calls) == 2

    await coordinator.async_refresh()
    assert provider.station_calls[-1][:2] == moved


@pytest.mark.asyncio
async def test_invalid_entity_location_makes_entities_unavailable_then_recovers(
    hass, monkeypatch, sample_stations, caplog
):
    entity_id = "sensor.vehicle_location"
    location = (52.0, 5.0)
    recovered_location = (52.0011, 5.0)
    hass.states.async_set(
        entity_id,
        "moving",
        {CONF_LATITUDE: location[0], CONF_LONGITUDE: location[1]},
    )
    station = sample_stations[0]
    provider = FakeProvider([(station,), (station,)])
    monkeypatch.setattr(curbcharge, "create_provider", lambda *_args: provider)
    entry = _entity_entry(
        entity_id,
        options={CONF_LOCATION_MOVEMENT_THRESHOLD: 0},
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    registry = er.async_get(hass)
    available_entity = next(
        entity
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
        if entity.unique_id
        == f"{PROVIDER_NDW_DOT_NL}_{station.provider_id}_available_{entry.entry_id}"
    )
    state = hass.states.get(available_entity.entity_id)
    assert state is not None
    assert state.state == "on"

    hass.states.async_set(
        entity_id,
        "unavailable",
        {CONF_LATITUDE: location[0], CONF_LONGITUDE: location[1]},
    )
    await hass.async_block_till_done()
    assert len(provider.station_calls) == 1

    caplog.clear()
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert not coordinator.last_update_success
    assert len(provider.station_calls) == 1
    assert coordinator.data[station.provider_id] == station
    assert "CurbCharge data update failed (LocationUnavailable)" in caplog.text
    assert entity_id not in caplog.text
    assert str(location[0]) not in caplog.text
    assert str(location[1]) not in caplog.text
    state = hass.states.get(available_entity.entity_id)
    assert state is not None
    assert state.state == "unavailable"

    hass.states.async_set(
        entity_id,
        "moving",
        {
            CONF_LATITUDE: recovered_location[0],
            CONF_LONGITUDE: recovered_location[1],
        },
    )
    await hass.async_block_till_done()
    assert len(provider.station_calls) == 1

    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert coordinator.last_update_success
    assert len(provider.station_calls) == 2
    assert provider.station_calls[-1][:2] == recovered_location
    state = hass.states.get(available_entity.entity_id)
    assert state is not None
    assert state.state == "on"


@pytest.mark.asyncio
async def test_options_update_reloads_the_entry(hass, monkeypatch):
    entry = _entry()
    reloaded: list[str] = []

    async def reload_entry(entry_id: str) -> None:
        reloaded.append(entry_id)

    monkeypatch.setattr(hass.config_entries, "async_reload", reload_entry)

    await curbcharge._async_options_updated(hass, entry)

    assert reloaded == [entry.entry_id]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "options",
    [
        {CONF_SEARCH_RADIUS: 1},
        {CONF_FAVOURITES: "invalid"},
        {CONF_CONNECTOR_TYPES: ["UNKNOWN_CODE"]},
    ],
)
async def test_invalid_live_options_reload_the_entry(hass, monkeypatch, options):
    entry = _entry(options=options)
    entry.add_to_hass(hass)
    entry.runtime_data = CurbChargeCoordinator(
        hass,
        FakeProvider(),
        52.0,
        5.0,
        500,
        10,
        5,
        True,
        config_entry=entry,
    )
    reloaded: list[str] = []

    async def reload_entry(entry_id: str) -> None:
        reloaded.append(entry_id)

    monkeypatch.setattr(hass.config_entries, "async_reload", reload_entry)

    await curbcharge._async_options_updated(hass, entry)

    assert reloaded == [entry.entry_id]


@pytest.mark.asyncio
async def test_changed_ev_estimate_options_reload_entity_listeners(hass, monkeypatch):
    entry = _entry()
    entry.add_to_hass(hass)
    entry.runtime_data = CurbChargeCoordinator(
        hass,
        FakeProvider(),
        52.0,
        5.0,
        500,
        10,
        5,
        True,
        config_entry=entry,
    )
    settings = EVEstimateSettings(
        soc_entity="sensor.ev_soc",
        capacity_entity="sensor.ev_capacity",
    )
    hass.config_entries.async_update_entry(
        entry, options={CONF_EV_ESTIMATES: settings.as_config()}
    )
    reloaded: list[str] = []

    async def reload_entry(entry_id: str) -> None:
        reloaded.append(entry_id)

    monkeypatch.setattr(hass.config_entries, "async_reload", reload_entry)
    await curbcharge._async_options_updated(hass, entry)

    assert reloaded == [entry.entry_id]


@pytest.mark.asyncio
async def test_belgium_options_update_keeps_discovery_filters_empty(hass, monkeypatch):
    provider = FakeProvider()
    provider.provider_id = PROVIDER_ECO_MOVEMENT_BE
    provider.provider_name = "Eco-Movement Belgium"
    provider.country_code = "BE"
    entry = _entry(
        {CONF_PROVIDER: PROVIDER_ECO_MOVEMENT_BE, CONF_API_TOKEN: "test-token"}
    )
    entry.add_to_hass(hass)
    coordinator = CurbChargeCoordinator(
        hass,
        provider,
        52.0,
        5.0,
        500,
        10,
        5,
        True,
        config_entry=entry,
    )
    entry.runtime_data = coordinator
    refresh_requests: list[bool] = []

    async def request_refresh() -> None:
        refresh_requests.append(True)

    monkeypatch.setattr(coordinator, "async_request_refresh", request_refresh)

    await curbcharge._async_options_updated(hass, entry)

    assert coordinator.discovery_filters == DiscoveryFilterSettings()
    assert refresh_requests == [True]


@pytest.mark.asyncio
async def test_profile_only_options_update_recomputes_without_provider_request(
    hass, sample_stations, monkeypatch
):
    def station(base, provider_id, distance, price, operator_id):
        connector = replace(
            base.connectors[0],
            provider_connector_id=provider_id,
            connector_type_id=ConnectorTypeId.TYPE_2,
            status=ConnectorStatus.AVAILABLE,
            max_power_kw=50,
            count=1,
            available_count=1,
        )
        return replace(
            base,
            provider_id=provider_id,
            distance_m=distance,
            connectors=(connector,),
            tariff=ChargingTariff(
                currency="EUR",
                price_per_kwh=Decimal(price),
                session_fee=None,
                price_per_minute=None,
                description=None,
                source="test",
            ),
            operator_id=operator_id,
        )

    cheap = station(sample_stations[0], "NL-CHEAP", 10, "0.10", "other")
    preferred = station(sample_stations[1], "NL-PREFERRED", 100, "0.50", "preferred")
    provider = FakeProvider([(cheap, preferred)])
    entry = _entry()
    entry.add_to_hass(hass)
    coordinator = CurbChargeCoordinator(
        hass,
        provider,
        52.0,
        5.0,
        500,
        10,
        5,
        True,
        config_entry=entry,
    )
    entry.runtime_data = coordinator
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert coordinator.best_station == cheap
    assert len(provider.station_calls) == 1

    profile = PersonalizationProfile(
        enabled=True,
        preferred_operators=(OperatorReference(PROVIDER_NDW_DOT_NL, "preferred"),),
    )
    hass.config_entries.async_update_entry(
        entry,
        options={CONF_PERSONALIZATION: profile.as_config()},
    )
    refresh_requests: list[bool] = []

    async def request_refresh() -> None:
        refresh_requests.append(True)

    monkeypatch.setattr(coordinator, "async_request_refresh", request_refresh)
    await curbcharge._async_options_updated(hass, entry)
    await hass.async_block_till_done()

    assert coordinator.best_station == preferred
    assert provider.station_calls == [(52.0, 5.0, 500, 10, ())]
    assert refresh_requests == []


@pytest.mark.asyncio
async def test_location_change_still_reloads_entry(hass, monkeypatch):
    entry = _entry()
    entry.add_to_hass(hass)
    entry.runtime_data = CurbChargeCoordinator(
        hass,
        FakeProvider(),
        52.0,
        5.0,
        500,
        10,
        5,
        True,
        config_entry=entry,
    )
    reloaded: list[str] = []

    async def reload_entry(entry_id: str) -> None:
        reloaded.append(entry_id)

    monkeypatch.setattr(hass.config_entries, "async_reload", reload_entry)
    hass.config_entries.async_update_entry(
        entry,
        data={**entry.data, CONF_LATITUDE: 52.1},
    )

    await curbcharge._async_options_updated(hass, entry)

    assert reloaded == [entry.entry_id]


@pytest.mark.asyncio
async def test_loaded_reauth_reloads_entry_once(hass, monkeypatch):
    provider = FakeProvider()
    provider.provider_id = PROVIDER_ECO_MOVEMENT_BE
    provider.provider_name = "Eco-Movement Belgium"
    provider.country_code = "BE"
    monkeypatch.setattr(curbcharge, "create_provider", lambda *_args: provider)
    monkeypatch.setattr(config_flow, "create_provider", lambda *_args: provider)
    entry = _entry(
        {CONF_PROVIDER: PROVIDER_ECO_MOVEMENT_BE, CONF_API_TOKEN: "old-token"}
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.update_listeners

    reloaded: list[str] = []

    async def reload_entry(entry_id: str) -> bool:
        reloaded.append(entry_id)
        return True

    monkeypatch.setattr(hass.config_entries, "async_reload", reload_entry)
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": "reauth", "entry_id": entry.entry_id},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_TOKEN: "replacement-token"}
    )
    await hass.async_block_till_done()

    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_API_TOKEN] == "replacement-token"
    assert reloaded == [entry.entry_id]


@pytest.mark.asyncio
async def test_loaded_reconfigure_reloads_entry_once(hass, monkeypatch):
    old_location = (52.0, 5.0)
    new_location = (52.1, 5.1)
    provider = FakeProvider()
    monkeypatch.setattr(curbcharge, "create_provider", lambda *_args: provider)
    monkeypatch.setattr(config_flow, "create_provider", lambda *_args: provider)
    entry = _entry(
        unique_id=config_flow._config_unique_id(PROVIDER_NDW_DOT_NL, *old_location, 500)
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.update_listeners

    reloaded: list[str] = []

    async def reload_entry(entry_id: str) -> bool:
        reloaded.append(entry_id)
        return True

    monkeypatch.setattr(hass.config_entries, "async_reload", reload_entry)
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": "reconfigure", "entry_id": entry.entry_id},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_LOCATION_SOURCE: LOCATION_MANUAL}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_LATITUDE: new_location[0], CONF_LONGITUDE: new_location[1]},
    )
    await hass.async_block_till_done()

    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_LATITUDE] == new_location[0]
    assert entry.data[CONF_LONGITUDE] == new_location[1]
    assert entry.unique_id == config_flow._config_unique_id(
        PROVIDER_NDW_DOT_NL, *new_location, 500
    )
    assert reloaded == [entry.entry_id]


@pytest.mark.asyncio
async def test_reconfigure_preserves_legacy_entity_ids_and_custom_names(
    hass, monkeypatch, sample_stations
):
    station = sample_stations[0]
    provider = FakeProvider([(station,)])
    monkeypatch.setattr(curbcharge, "create_provider", lambda *_args: provider)
    monkeypatch.setattr(config_flow, "create_provider", lambda *_args: provider)
    entry = _entry(unique_id="legacy-search-identity", entry_id="stable-entry-id")
    entry.add_to_hass(hass)
    registry = er.async_get(hass)

    legacy_aggregate = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{entry.unique_id}_best_nearby_charger",
        config_entry=entry,
        suggested_object_id="my_best_charger",
    )
    registry.async_update_entity(legacy_aggregate.entity_id, name="My best charger")
    legacy_station = registry.async_get_or_create(
        "binary_sensor",
        DOMAIN,
        f"{station.provider}_{station.provider_id}_available",
        config_entry=entry,
        suggested_object_id="my_station_availability",
    )
    registry.async_update_entity(
        legacy_station.entity_id, name="My station availability"
    )

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    aggregate = next(
        entity
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
        if entity.unique_id == f"{entry.entry_id}_best_nearby_charger"
    )
    station_entity = next(
        entity
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
        if entity.unique_id
        == f"{station.provider}_{station.provider_id}_available_{entry.entry_id}"
    )
    assert aggregate.entity_id == legacy_aggregate.entity_id
    assert aggregate.name == "My best charger"
    assert station_entity.entity_id == legacy_station.entity_id
    assert station_entity.name == "My station availability"

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": "reconfigure", "entry_id": entry.entry_id},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_LOCATION_SOURCE: LOCATION_MANUAL}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_LATITUDE: 52.1, CONF_LONGITUDE: 5.1}
    )
    await hass.async_block_till_done()

    assert result["reason"] == "reconfigure_successful"
    aggregate = next(
        entity
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
        if entity.unique_id == f"{entry.entry_id}_best_nearby_charger"
    )
    station_entity = next(
        entity
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
        if entity.unique_id
        == f"{station.provider}_{station.provider_id}_available_{entry.entry_id}"
    )
    assert aggregate.entity_id == legacy_aggregate.entity_id
    assert aggregate.name == "My best charger"
    assert station_entity.entity_id == legacy_station.entity_id
    assert station_entity.name == "My station availability"


def test_migrate_entity_unique_id_keeps_existing_target_identity(hass):
    entry = _entry()
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    legacy = registry.async_get_or_create(
        "sensor", DOMAIN, "legacy-unique-id", config_entry=entry
    )
    existing = registry.async_get_or_create(
        "sensor", DOMAIN, "current-unique-id", config_entry=entry
    )

    curbcharge_entity.migrate_entity_unique_id(
        hass, entry, "sensor", "legacy-unique-id", "current-unique-id"
    )

    assert registry.async_get_entity_id("sensor", DOMAIN, "legacy-unique-id") == (
        legacy.entity_id
    )
    assert registry.async_get_entity_id("sensor", DOMAIN, "current-unique-id") == (
        existing.entity_id
    )


@pytest.mark.asyncio
async def test_options_update_applies_favourites_to_live_coordinator(
    hass, monkeypatch, sample_stations
):
    station = sample_stations[0]
    provider = FakeProvider([(station,), (station,)])
    monkeypatch.setattr(curbcharge, "create_provider", lambda *_args: provider)
    entry = _entry()
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    reloaded: list[str] = []

    async def reload_entry(entry_id: str) -> None:
        reloaded.append(entry_id)

    monkeypatch.setattr(hass.config_entries, "async_reload", reload_entry)
    favourite = {
        "provider": station.provider,
        "provider_id": station.provider_id,
        "name": station.provider_id,
        "latitude": station.latitude,
        "longitude": station.longitude,
    }
    hass.config_entries.async_update_entry(
        entry,
        options={
            CONF_SCAN_INTERVAL: 1,
            CONF_SEARCH_RADIUS: 100,
            CONF_MAX_STATIONS: 3,
            CONF_PROVIDER: PROVIDER_NDW_DOT_NL,
            CONF_INCLUDE_UNKNOWN: True,
            CONF_FAVOURITES: [favourite],
        },
    )
    await hass.async_block_till_done()

    assert entry.runtime_data is coordinator
    assert reloaded == []
    assert coordinator.radius_m == 100
    assert coordinator.max_stations == 3
    assert coordinator.scan_interval_minutes == 1
    assert coordinator.favourite_ids == {station.provider_id}
    assert provider.station_calls[-1][-1] == (
        FavouriteStationReference(
            station.provider,
            station.provider_id,
            station.provider_id,
            station.latitude,
            station.longitude,
        ),
    )


@pytest.mark.asyncio
async def test_discovery_filter_changes_preserve_live_station_lifecycle(
    hass, monkeypatch, sample_stations
):
    station = sample_stations[0]

    class FilterAwareProvider(FakeProvider):
        async def async_get_stations(
            self,
            latitude: float,
            longitude: float,
            radius_m: int,
            max_stations: int,
            favourites: tuple[FavouriteStationReference, ...] = (),
            discovery_filters: DiscoveryFilterSettings | None = None,
            include_unknown: bool = True,
        ) -> StationDiscoveryResult:
            result = await super().async_get_stations(
                latitude,
                longitude,
                radius_m,
                max_stations,
                favourites,
                discovery_filters,
                include_unknown,
            )
            filters = discovery_filters or DiscoveryFilterSettings()
            return StationDiscoveryResult(
                nearby=tuple(
                    candidate
                    for candidate in result.nearby
                    if (include_unknown or candidate.availability_reported)
                    and filters.matches_station(candidate)
                ),
                favourites=result.favourites,
            )

    provider = FilterAwareProvider([(station,)])
    monkeypatch.setattr(curbcharge, "create_provider", lambda *_args: provider)
    entry = _entry()
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    registry = er.async_get(hass)
    device_registry = dr.async_get(hass)
    availability_entity = next(
        entity
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
        if entity.unique_id
        == f"{station.provider}_{station.provider_id}_available_{entry.entry_id}"
    )
    station_identifier = station_device_identifier(
        station.provider, station.provider_id
    )

    assert provider.discovery_filter_calls[0] == (DiscoveryFilterSettings(), True)
    assert hass.states.get(availability_entity.entity_id).state == "on"

    filters = DiscoveryFilterSettings(minimum_power_kw=60.0)
    hass.config_entries.async_update_entry(entry, options={CONF_MIN_POWER_KW: 60.0})
    await hass.async_block_till_done()

    assert entry.runtime_data is coordinator
    assert coordinator.discovery_filters == filters
    assert provider.discovery_filter_calls[-1] == (filters, True)
    assert coordinator._missing_refreshes == {station.provider_id: 1}
    assert hass.states.get(availability_entity.entity_id).state == "unavailable"
    assert _has_device(device_registry, entry.entry_id, station_identifier)

    provider.snapshots.append(ChargingProviderError("offline"))
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert not coordinator.last_update_success
    assert coordinator._missing_refreshes == {station.provider_id: 1}

    matching_station = replace(
        station,
        connectors=tuple(
            replace(connector, max_power_kw=60.0)
            if connector.connector_type == "IEC_62196_T2"
            else connector
            for connector in station.connectors
        ),
    )
    provider.snapshots.append((matching_station,))
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert coordinator.discovery_filters == filters
    assert coordinator._missing_refreshes == {}
    assert hass.states.get(availability_entity.entity_id).state == "on"
    assert _has_device(device_registry, entry.entry_id, station_identifier)
    assert (
        sum(
            entity.unique_id
            == f"{station.provider}_{station.provider_id}_available_{entry.entry_id}"
            for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
        )
        == 1
    )

    provider.snapshots.append((station,))
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert coordinator._missing_refreshes == {station.provider_id: 1}

    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert coordinator._missing_refreshes == {station.provider_id: 2}
    assert _has_device(device_registry, entry.entry_id, station_identifier)

    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert station.provider_id in coordinator.removed_station_ids
    assert station.provider_id not in coordinator.data
    assert not _has_device(device_registry, entry.entry_id, station_identifier)
    assert all(
        entity.unique_id
        != f"{station.provider}_{station.provider_id}_available_{entry.entry_id}"
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
    )


@pytest.mark.asyncio
async def test_options_update_applies_entity_movement_threshold(hass, monkeypatch):
    entity_id = "sensor.vehicle_location"
    initial = (52.0, 5.0)
    moved = (52.0005, 5.0)
    hass.states.async_set(
        entity_id,
        "moving",
        {CONF_LATITUDE: initial[0], CONF_LONGITUDE: initial[1]},
    )
    provider = FakeProvider([(), ()])
    monkeypatch.setattr(curbcharge, "create_provider", lambda *_args: provider)
    entry = _entity_entry(
        entity_id,
        options={CONF_LOCATION_MOVEMENT_THRESHOLD: 100},
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    hass.states.async_set(
        entity_id,
        "moving",
        {CONF_LATITUDE: moved[0], CONF_LONGITUDE: moved[1]},
    )
    await hass.async_block_till_done()

    hass.config_entries.async_update_entry(
        entry,
        options={CONF_LOCATION_MOVEMENT_THRESHOLD: 0},
    )
    await hass.async_block_till_done()

    assert entry.runtime_data is coordinator
    assert coordinator.location_movement_threshold_m == 0
    assert provider.station_calls[-1][:2] == moved


@pytest.mark.asyncio
async def test_slow_provider_setup_does_not_wait_for_first_refresh(
    hass, monkeypatch, sample_stations
):
    """A cold Belgium snapshot can exceed Home Assistant's startup timeout."""
    station = sample_stations[0]
    release = asyncio.Event()

    class SlowProvider(FakeProvider):
        defers_initial_refresh = True

        async def async_get_stations(self, *args, **kwargs):
            await release.wait()
            return await super().async_get_stations(*args, **kwargs)

    provider = SlowProvider([(station,)])
    monkeypatch.setattr(curbcharge, "create_provider", lambda *args: provider)
    entry = _entry()
    entry.add_to_hass(hass)
    device_identifier = (DOMAIN, f"{PROVIDER_NDW_DOT_NL}:{station.provider_id}")

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    coordinator = entry.runtime_data
    assert entry.state is ConfigEntryState.LOADED
    assert not coordinator.last_update_success
    assert coordinator.data is None
    assert not _has_device(dr.async_get(hass), entry.entry_id, device_identifier)

    release.set()
    await hass.async_block_till_done(wait_background_tasks=True)

    assert coordinator.last_update_success
    assert station.provider_id in coordinator.data
    assert _has_device(dr.async_get(hass), entry.entry_id, device_identifier)
