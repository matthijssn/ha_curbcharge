"""Tests for CurbCharge sensor values and attributes."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from homeassistant.components.sensor import SensorStateClass
from homeassistant.const import PERCENTAGE, EntityCategory
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.curbcharge.const import (
    DOMAIN,
    MISSING_STATION_REFRESHES,
    PROVIDER_ECO_MOVEMENT_BE,
)
from custom_components.curbcharge.coordinator import CurbChargeCoordinator
from custom_components.curbcharge.entity import station_device_identifier
from custom_components.curbcharge.models import (
    ChargingConnector,
    ChargingLocation,
    ChargingTariff,
    ConnectorStatus,
    ConnectorTypeId,
    EVEstimateSettings,
    EVSEStatus,
    FavouriteStationReference,
    OperatorReference,
    PersonalizationProfile,
    ProviderTimestampSource,
    StationDiscoveryResult,
    TariffStatus,
)
from custom_components.curbcharge.providers.base import ChargingProviderError
from custom_components.curbcharge.sensor import (
    AvailabilityPercentageSensor,
    AvailableConnectorsSensor,
    BestNearbyChargerSensor,
    CheapestAvailableChargerSensor,
    ConnectorAvailabilityPercentageSensor,
    ConnectorGroupSensor,
    DepartureGoalSensor,
    DistanceSensor,
    EstimatedChargingCostSensor,
    EstimatedChargingDurationSensor,
    FastestAvailableChargerSensor,
    FavoriteStatusSensor,
    FavoriteStopCostsSensor,
    FavoriteSummarySensor,
    MaximumChargingPowerSensor,
    NearbyAvailabilityPercentageSensor,
    NearbyAvailableConnectorsSensor,
    NearbyAvailableStationsSensor,
    NearbyAveragePricePerKwhSensor,
    NearbyChargingUnitsSensor,
    NearbyComparablePriceStationCountSensor,
    NearbyMaximumPricePerKwhSensor,
    NearbyMinimumPricePerKwhSensor,
    NearestAvailableChargerSensor,
    OccupiedConnectorsSensor,
    OperatorInsightsSensor,
    PricePerKwhSensor,
    SiteSummarySensor,
    StatusSummarySensor,
    TopNearbyChargersSensor,
    TotalConnectorsSensor,
    UnavailableConnectorsSensor,
    _departure_deadline,
    _departure_goal,
    async_setup_dynamic_favorite_status_sensors,
    async_setup_dynamic_site_summary_sensors,
)
from custom_components.curbcharge.statistics import MAX_OPERATOR_SUMMARIES
from custom_components.curbcharge.stop_cost import StopCostOverride, StopCostSettings
from tests.conftest import FakeProvider


async def test_global_directory_attribution_and_truncation(hass, sample_stations):
    station = replace(
        sample_stations[0],
        provider="open_charge_map",
        provider_name="Open Charge Map (global)",
        country_code="DE",
        availability_reported=False,
        tariff=None,
        source_name="Synthetic contributor",
        source_url="https://example.org",
        source_license="CC BY 4.0",
        last_updated=datetime(2026, 1, 1, tzinfo=UTC),
        last_updated_source=ProviderTimestampSource.OPEN_CHARGE_MAP,
    )
    provider = FakeProvider()
    provider.provider_id = "open_charge_map"
    provider.provider_name = "Open Charge Map (global)"
    provider.country_code = None

    async def get_stations(*_args, **_kwargs):
        return StationDiscoveryResult((station,), (), results_may_be_truncated=True)

    provider.async_get_stations = get_stations
    coordinator = _coordinator(hass, station, provider=provider)
    await coordinator.async_refresh()
    summary = StatusSummarySensor(coordinator, station)
    assert summary.attribution == station.attribution
    assert "Synthetic contributor" in summary.attribution
    assert summary.extra_state_attributes["source_license"] == "CC BY 4.0"
    assert summary.extra_state_attributes["country_code"] == "DE"
    assert summary.native_value == "unknown"
    entry = MockConfigEntry(domain=DOMAIN)
    best = BestNearbyChargerSensor(coordinator, entry)
    assert best.native_value is None
    top = TopNearbyChargersSensor(coordinator, entry)
    assert top.extra_state_attributes["recommendations"] == []
    nearby = NearbyChargingUnitsSensor(coordinator, entry)
    assert nearby.extra_state_attributes["country_code"] is None
    assert nearby.extra_state_attributes["global_provider"] is True
    assert nearby.extra_state_attributes["results_may_be_truncated"] is True
    assert (
        station.provider_data_age_seconds(datetime(2030, 1, 1, tzinfo=UTC)) is not None
    )
    coordinator.async_set_updated_data({})
    assert summary.attribution is None


def test_source_metadata_reaches_selected_and_ranked_payloads(hass, sample_stations):
    station = replace(
        sample_stations[0],
        source_name="Synthetic contributor",
        source_url="https://example.org",
        source_license="CC BY 4.0",
    )
    coordinator = _coordinator(hass, station)
    entry = MockConfigEntry(domain=DOMAIN)
    best = BestNearbyChargerSensor(coordinator, entry)
    assert best.extra_state_attributes["source_url"] == station.source_url
    top = TopNearbyChargersSensor(coordinator, entry)
    assert (
        top.extra_state_attributes["recommendations"][0]["attribution"]
        == station.attribution
    )


def _coordinator(
    hass,
    station,
    *,
    max_stations=10,
    include_unknown=True,
    provider=None,
    favourites=(),
    personalization_profile=None,
    ev_estimate_settings=None,
    stop_cost_settings=None,
):
    if provider is None:
        provider = FakeProvider()
    coordinator = CurbChargeCoordinator(
        hass,
        provider,
        52.0,
        5.0,
        500,
        max_stations,
        5,
        include_unknown,
        favourites,
        personalization_profile=personalization_profile,
        ev_estimate_settings=ev_estimate_settings,
        stop_cost_settings=stop_cost_settings,
    )
    coordinator.async_set_updated_data({station.provider_id: station})
    return coordinator


def _selection_station(station, *, distance, power, price):
    connector = replace(
        station.connectors[0],
        count=1,
        available_count=1,
        max_power_kw=power,
    )
    return replace(
        station,
        distance_m=distance,
        connectors=(connector,),
        tariff=ChargingTariff("EUR", Decimal(price), None, None, None, "test"),
    )


def test_ev_estimate_sensors_use_best_nearby_price_and_vehicle_power(
    hass, sample_stations
):
    station = _selection_station(
        sample_stations[0], distance=10, power=300, price="0.35"
    )
    station = replace(
        station,
        tariff=replace(
            station.tariff,
            session_fee=Decimal("2.50"),
            price_per_minute=Decimal("0"),
        ),
    )
    hass.states.async_set("sensor.ev_soc", "25", {"unit_of_measurement": "%"})
    hass.states.async_set("sensor.ev_capacity", "60", {"unit_of_measurement": "kWh"})
    hass.states.async_set("sensor.ev_power", "11", {"unit_of_measurement": "kW"})
    coordinator = _coordinator(
        hass,
        station,
        ev_estimate_settings=EVEstimateSettings(
            soc_entity="sensor.ev_soc",
            capacity_entity="sensor.ev_capacity",
            power_entity="sensor.ev_power",
            target_soc=80,
        ),
    )
    entry = MockConfigEntry(domain=DOMAIN, entry_id="ev-estimates")
    cost = EstimatedChargingCostSensor(coordinator, entry)
    duration = EstimatedChargingDurationSensor(coordinator, entry)

    assert cost.native_value == pytest.approx(14.05)
    assert cost.native_unit_of_measurement == "EUR"
    assert duration.native_value == pytest.approx(3)


@pytest.mark.parametrize(
    "comparison", ["complete", "tie", "mixed_currencies", "incomplete"]
)
def test_stop_costs_compare_only_selected_favorites_without_changing_legacy_estimates(
    hass, sample_stations, comparison
):
    stations = [
        _selection_station(station, distance=10 + index, power=300, price="0.35")
        for index, station in enumerate(
            (
                *sample_stations[:2],
                replace(sample_stations[0], provider_id="unselected-station"),
            )
        )
    ]
    favorites = tuple(
        FavouriteStationReference.from_station(station) for station in stations[:2]
    )
    ids = [favorite.provider_id for favorite in favorites]
    rule = StopCostOverride(
        currency="EUR",
        energy_price_per_kwh=Decimal("0.5"),
        session_fee=Decimal(1),
        charging_price_per_minute=Decimal(0),
        parking_type="free",
        idle_price_per_minute=Decimal(0),
    )
    second = replace(rule, energy_price_per_kwh=Decimal("0.25"))
    if comparison == "tie":
        second = rule
    elif comparison == "mixed_currencies":
        second = replace(second, currency="USD")
    elif comparison == "incomplete":
        second = replace(second, parking_type="unknown")
    settings = StopCostSettings(tuple(ids), 15, {ids[0]: rule, ids[1]: second})
    hass.states.async_set("sensor.ev_soc", "50", {"unit_of_measurement": "%"})
    hass.states.async_set("sensor.ev_capacity", "60", {"unit_of_measurement": "kWh"})
    coordinator = _coordinator(
        hass,
        stations[0],
        favourites=favorites,
        ev_estimate_settings=EVEstimateSettings(
            soc_entity="sensor.ev_soc",
            capacity_entity="sensor.ev_capacity",
            target_soc=80,
            assumed_power_kw=10,
        ),
        stop_cost_settings=settings,
    )
    coordinator.async_set_updated_data(
        {station.provider_id: station for station in stations}
    )
    entry = MockConfigEntry(domain=DOMAIN, entry_id="stop-costs")
    cost = EstimatedChargingCostSensor(coordinator, entry)
    before = (
        cost.native_value,
        cost.extra_state_attributes,
        cost.unique_id,
        coordinator.recommendation_results,
    )
    sensor = FavoriteStopCostsSensor(coordinator, entry)
    attributes = sensor.extra_state_attributes
    assert sensor.native_value == ("complete" if comparison == "tie" else comparison)
    assert [item["station_id"] for item in attributes["favorites"]] == ids
    assert attributes["required_energy_kwh"] == 18
    assert attributes["charging_minutes"] == 108
    assert attributes["extra_stay_minutes"] == 15
    if comparison in ("complete", "tie"):
        assert attributes["currency"] == "EUR"
        assert attributes["cheapest_total"] == (10 if comparison == "tie" else 5.5)
        assert attributes["cheapest_favorite_ids"] == (
            sorted(ids) if comparison == "tie" else [ids[1]]
        )
    else:
        assert attributes["cheapest_total"] is None
        assert attributes["cheapest_favorite_ids"] == []
        assert attributes["currency"] is None
        assert attributes["favorites"][0]["total"] == 10
    assert (
        cost.native_value,
        cost.extra_state_attributes,
        cost.unique_id,
        coordinator.recommendation_results,
    ) == before
    assert all(station.tariff.price_per_kwh == Decimal("0.35") for station in stations)


def test_stop_costs_disabled_and_unavailable_inputs(hass, sample_stations):
    station = sample_stations[0]
    favorite = FavouriteStationReference.from_station(station)
    coordinator = _coordinator(
        hass,
        station,
        favourites=(favorite,),
        ev_estimate_settings=EVEstimateSettings(
            soc_entity="sensor.ev_soc",
            capacity_entity="sensor.ev_capacity",
            target_soc=80,
            assumed_power_kw=10,
        ),
    )
    sensor = FavoriteStopCostsSensor(coordinator, MockConfigEntry(domain=DOMAIN))
    assert sensor.native_value == "disabled"
    rule = StopCostOverride(
        currency="EUR",
        energy_price_per_kwh=Decimal(0),
        session_fee=Decimal(0),
        charging_price_per_minute=Decimal(0),
        parking_type="free",
    )
    coordinator.stop_cost_settings = StopCostSettings(
        (station.provider_id,), overrides={station.provider_id: rule}
    )
    assert sensor.native_value == "incomplete"
    assert (
        sensor.extra_state_attributes["favorites"][0]["reason"]
        == "invalid_vehicle_inputs"
    )
    hass.states.async_set("sensor.ev_soc", "90", {"unit_of_measurement": "%"})
    hass.states.async_set("sensor.ev_capacity", "60", {"unit_of_measurement": "kWh"})
    assert sensor.native_value == "complete"
    assert sensor.extra_state_attributes["cheapest_total"] == 0
    assert sensor.extra_state_attributes["charging_minutes"] == 0
    hass.states.async_set("sensor.ev_soc", "50", {"unit_of_measurement": "%"})
    coordinator.last_update_success = False
    assert sensor.native_value == "incomplete"
    assert not sensor.available
    coordinator.last_update_success = True
    coordinator.async_set_updated_data(
        {station.provider_id: replace(station, is_stale=True)}
    )
    assert sensor.native_value == "incomplete"
    coordinator.async_set_updated_data({station.provider_id: station})
    coordinator.favourite_ids.clear()
    assert sensor.native_value == "incomplete"
    assert sensor.extra_state_attributes["cheapest_favorite_ids"] == []
    coordinator.favourite_ids.add(station.provider_id)
    coordinator.ev_estimate_settings = replace(
        coordinator.ev_estimate_settings, assumed_power_kw=1e-306
    )
    sensor = FavoriteStopCostsSensor(coordinator, MockConfigEntry(domain=DOMAIN))
    assert sensor.native_value == "incomplete"
    assert sensor.extra_state_attributes["charging_minutes"] is None


def test_ev_estimates_use_attributes_and_zero_energy(hass, sample_stations):
    station = _selection_station(
        sample_stations[0], distance=10, power=300, price="0.35"
    )
    station = replace(
        station,
        tariff=replace(station.tariff, session_fee=Decimal("2.50")),
    )
    hass.states.async_set("sensor.ev", "not-a-number", {"soc": 50})
    hass.states.async_set("sensor.battery", "not-a-number", {"capacity": 60})
    hass.states.async_set("sensor.charging", "not-a-number", {"power_kw": 7.2})
    settings = EVEstimateSettings(
        soc_entity="sensor.ev",
        soc_attribute="soc",
        capacity_entity="sensor.battery",
        capacity_attribute="capacity",
        power_entity="sensor.charging",
        power_attribute="power_kw",
        target_soc=20,
    )
    coordinator = _coordinator(hass, station, ev_estimate_settings=settings)
    entry = MockConfigEntry(domain=DOMAIN, entry_id="zero-energy")

    assert EstimatedChargingCostSensor(coordinator, entry).native_value == 0
    assert EstimatedChargingDurationSensor(coordinator, entry).native_value == 0


def test_unconfigured_ev_estimates_remain_unknown(hass, sample_stations):
    station = _selection_station(
        sample_stations[0], distance=10, power=300, price="0.35"
    )
    coordinator = _coordinator(hass, station)
    entry = MockConfigEntry(domain=DOMAIN, entry_id="unconfigured-estimates")
    cost = EstimatedChargingCostSensor(coordinator, entry)

    assert cost.native_value is None
    assert cost.native_unit_of_measurement == "EUR"
    assert EstimatedChargingDurationSensor(coordinator, entry).native_value is None

    coordinator = _coordinator(
        hass,
        station,
        ev_estimate_settings=EVEstimateSettings(
            soc_entity="sensor.ev_soc",
            capacity_entity="sensor.ev_capacity",
        ),
    )
    assert EstimatedChargingCostSensor(coordinator, entry).native_value is None


@pytest.mark.parametrize(
    ("soc", "attributes"),
    [
        ("unknown", {"unit_of_measurement": "%"}),
        ("not-a-number", {"unit_of_measurement": "%"}),
        ("101", {"unit_of_measurement": "%"}),
        ("50", {"unit_of_measurement": "‰"}),
        ("50", {"unit_of_measurement": "%", "restored": True}),
        ("50", {"unit_of_measurement": "%", "is_stale": True}),
    ],
)
def test_ev_estimate_sensors_ignore_invalid_battery_state(
    hass, sample_stations, soc, attributes
):
    station = _selection_station(
        sample_stations[0], distance=10, power=300, price="0.35"
    )
    hass.states.async_set("sensor.ev_soc", soc, attributes)
    hass.states.async_set("sensor.ev_capacity", "60", {"unit_of_measurement": "kWh"})
    coordinator = _coordinator(
        hass,
        station,
        ev_estimate_settings=EVEstimateSettings(
            soc_entity="sensor.ev_soc",
            capacity_entity="sensor.ev_capacity",
            assumed_power_kw=7.2,
        ),
    )
    entry = MockConfigEntry(domain=DOMAIN, entry_id="invalid-battery-input")

    assert EstimatedChargingCostSensor(coordinator, entry).native_value is None
    assert EstimatedChargingDurationSensor(coordinator, entry).native_value is None


@pytest.mark.parametrize("soc_value", [True, ["50"]])
def test_ev_estimate_attributes_must_be_numeric(hass, sample_stations, soc_value):
    station = _selection_station(
        sample_stations[0], distance=10, power=300, price="0.35"
    )
    hass.states.async_set("sensor.ev", "stale", {"soc": soc_value})
    hass.states.async_set("sensor.capacity", "60", {"unit_of_measurement": "kWh"})
    coordinator = _coordinator(
        hass,
        station,
        ev_estimate_settings=EVEstimateSettings(
            soc_entity="sensor.ev",
            soc_attribute="soc",
            capacity_entity="sensor.capacity",
            assumed_power_kw=7.2,
        ),
    )
    entry = MockConfigEntry(domain=DOMAIN, entry_id="invalid-ev-attribute")

    assert EstimatedChargingCostSensor(coordinator, entry).native_value is None
    assert EstimatedChargingDurationSensor(coordinator, entry).native_value is None


@pytest.mark.parametrize(
    ("capacity", "attributes"),
    [
        ("unknown", {"unit_of_measurement": "kWh"}),
        ("0", {"unit_of_measurement": "kWh"}),
        ("60", {"unit_of_measurement": "Wh"}),
    ],
)
def test_ev_estimates_ignore_invalid_capacity(
    hass, sample_stations, capacity, attributes
):
    station = _selection_station(
        sample_stations[0], distance=10, power=300, price="0.35"
    )
    hass.states.async_set("sensor.ev_soc", "0", {"unit_of_measurement": "%"})
    hass.states.async_set("sensor.ev_capacity", capacity, attributes)
    coordinator = _coordinator(
        hass,
        station,
        ev_estimate_settings=EVEstimateSettings(
            soc_entity="sensor.ev_soc",
            capacity_entity="sensor.ev_capacity",
            assumed_power_kw=7.2,
        ),
    )
    entry = MockConfigEntry(domain=DOMAIN, entry_id="invalid-capacity")

    assert EstimatedChargingCostSensor(coordinator, entry).native_value is None
    assert EstimatedChargingDurationSensor(coordinator, entry).native_value is None


@pytest.mark.parametrize(
    ("power", "attributes"),
    [
        ("unknown", {"unit_of_measurement": "kW"}),
        ("0", {"unit_of_measurement": "kW"}),
        ("5", {"unit_of_measurement": "W"}),
    ],
)
def test_invalid_vehicle_power_does_not_produce_duration(
    hass, sample_stations, power, attributes
):
    station = _selection_station(
        sample_stations[0], distance=10, power=300, price="0.35"
    )
    hass.states.async_set("sensor.ev_soc", "50", {"unit_of_measurement": "%"})
    hass.states.async_set("sensor.ev_capacity", "60", {"unit_of_measurement": "kWh"})
    hass.states.async_set("sensor.ev_power", power, attributes)
    coordinator = _coordinator(
        hass,
        station,
        ev_estimate_settings=EVEstimateSettings(
            soc_entity="sensor.ev_soc",
            capacity_entity="sensor.ev_capacity",
            power_entity="sensor.ev_power",
            target_soc=80,
        ),
    )
    entry = MockConfigEntry(domain=DOMAIN, entry_id="invalid-vehicle-power")

    assert EstimatedChargingCostSensor(coordinator, entry).native_value is not None
    assert EstimatedChargingDurationSensor(coordinator, entry).native_value is None


def test_ev_estimate_duration_rejects_non_finite_result(hass, sample_stations):
    station = _selection_station(
        sample_stations[0], distance=10, power=300, price="0.35"
    )
    hass.states.async_set("sensor.ev_soc", "0", {"unit_of_measurement": "%"})
    hass.states.async_set(
        "sensor.ev_capacity", "1.79e308", {"unit_of_measurement": "kWh"}
    )
    hass.states.async_set("sensor.ev_power", "0.1", {"unit_of_measurement": "kW"})
    coordinator = _coordinator(
        hass,
        station,
        ev_estimate_settings=EVEstimateSettings(
            soc_entity="sensor.ev_soc",
            capacity_entity="sensor.ev_capacity",
            power_entity="sensor.ev_power",
        ),
    )
    entry = MockConfigEntry(domain=DOMAIN, entry_id="overflowing-duration")

    assert EstimatedChargingCostSensor(coordinator, entry).native_value is not None
    assert EstimatedChargingDurationSensor(coordinator, entry).native_value is None


@pytest.mark.parametrize(
    "tariff",
    [
        None,
        ChargingTariff("EUR", Decimal("0.35"), None, Decimal("0.01"), None, "test"),
        ChargingTariff("EUR", Decimal("0.35"), Decimal("-1"), None, None, "test"),
        ChargingTariff("EUR", Decimal("0.35"), Decimal("NaN"), None, None, "test"),
        ChargingTariff("EUR", Decimal("-0.01"), None, None, None, "test"),
        ChargingTariff("EURO", Decimal("0.35"), None, None, None, "test"),
        ChargingTariff("€UR", Decimal("0.35"), None, None, None, "test"),
        ChargingTariff("1UR", Decimal("0.35"), None, None, None, "test"),
        ChargingTariff("EUR", Decimal("1e308"), None, None, None, "test"),
        ChargingTariff(
            "EUR",
            Decimal("0.35"),
            None,
            None,
            None,
            "test",
            status=TariffStatus.INCOMPLETE,
        ),
    ],
)
def test_ev_estimate_cost_requires_a_complete_per_kwh_tariff(
    hass, sample_stations, tariff
):
    station = _selection_station(
        sample_stations[0], distance=10, power=300, price="0.35"
    )
    station = replace(station, tariff=tariff)
    hass.states.async_set("sensor.ev_soc", "25", {"unit_of_measurement": "%"})
    hass.states.async_set("sensor.ev_capacity", "60", {"unit_of_measurement": "kWh"})
    coordinator = _coordinator(
        hass,
        station,
        ev_estimate_settings=EVEstimateSettings(
            soc_entity="sensor.ev_soc",
            capacity_entity="sensor.ev_capacity",
            assumed_power_kw=7.2,
        ),
    )
    entry = MockConfigEntry(domain=DOMAIN, entry_id="incomplete-tariff")

    assert EstimatedChargingCostSensor(coordinator, entry).native_value is None
    assert EstimatedChargingDurationSensor(coordinator, entry).native_value is not None


def _belgian_evse(
    station, location, evse_id, connector_count, available_count, *, count_reported=True
):
    connector = ChargingConnector(
        provider_connector_id=f"{evse_id}:connector-group",
        connector_type="TYPE2",
        status=ConnectorStatus.UNKNOWN,
        max_power_kw=22.0,
        count=connector_count,
        available_count=available_count,
    )
    return replace(
        station,
        provider_id=evse_id,
        name=evse_id,
        connectors=(connector,),
        provider=PROVIDER_ECO_MOVEMENT_BE,
        provider_name="Eco-Movement Belgium",
        country_code="BE",
        location=location,
        evse_id=evse_id,
        evse_status=EVSEStatus.AVAILABLE,
        availability_reported=True,
        connector_count_reported=count_reported,
    )


def _departure_coordinator(hass, sample_stations):
    station = _selection_station(
        sample_stations[0], distance=2000, power=300, price="0.35"
    )
    hass.states.async_set("sensor.ev_soc", "50", {"unit_of_measurement": "%"})
    hass.states.async_set("sensor.ev_capacity", "60", {"unit_of_measurement": "kWh"})
    hass.states.async_set(
        "sensor.departure", "2026-12-01T13:00:00+00:00", {"device_class": "timestamp"}
    )
    return _coordinator(
        hass,
        station,
        favourites=(_favourite_reference(station),),
        ev_estimate_settings=EVEstimateSettings(
            soc_entity="sensor.ev_soc",
            capacity_entity="sensor.ev_capacity",
            target_soc=80,
            assumed_power_kw=6,
            departure_entity="sensor.departure",
            departure_buffer_minutes=15,
            departure_favourite_ids=(station.provider_id,),
        ),
    )


@pytest.mark.parametrize(
    ("now", "expected", "reason", "next_update"),
    [
        ("08:00", "on_track", "time_available", "09:15"),
        ("09:14", "on_track", "time_available", "09:15"),
        ("09:15", "urgent", "leave_soon", "09:45"),
        ("09:44", "urgent", "leave_soon", "09:45"),
        ("09:45", "not_achievable", "insufficient_time", "13:00"),
        ("12:00", "not_achievable", "insufficient_time", "13:00"),
        ("13:00", None, "departure_passed", None),
    ],
)
def test_departure_goal_boundaries(
    hass, sample_stations, now, expected, reason, next_update
):
    coordinator = _departure_coordinator(hass, sample_stations)

    def at(time):
        return datetime.fromisoformat(f"2026-12-01T{time}:00+00:00")

    state, attributes, scheduled = _departure_goal(coordinator, at(now))
    assert (state, attributes["reason"]) == (expected, reason)
    assert scheduled == (at(next_update) if next_update else None)
    if next_update:
        assert attributes["energy_needed_kwh"] == 18
        assert attributes["duration_hours"] == 3
        assert attributes["latest_leave"] == at("09:45").isoformat()
        assert attributes["available_favorites"][0]["station_id"] == (
            sample_stations[0].provider_id
        )
    assert coordinator.provider.station_calls == []


@pytest.mark.parametrize(
    ("entity", "value", "attributes", "expected_reason"),
    [
        ("sensor.ev_soc", "unknown", {}, "invalid_soc"),
        (
            "sensor.ev_soc",
            "50",
            {"unit_of_measurement": "%", "is_stale": True},
            "invalid_soc",
        ),
        ("sensor.ev_soc", "101", {"unit_of_measurement": "%"}, "invalid_soc"),
        ("sensor.ev_capacity", "0", {"unit_of_measurement": "kWh"}, "invalid_capacity"),
        ("sensor.departure", "bad", {"device_class": "timestamp"}, "invalid_departure"),
        (
            "sensor.departure",
            "2026-12-01T13:00:00Z",
            {"device_class": "timestamp", "is_stale": True},
            "invalid_departure",
        ),
    ],
)
def test_departure_goal_invalid_inputs_are_explicit(
    hass, sample_stations, entity, value, attributes, expected_reason
):
    coordinator = _departure_coordinator(hass, sample_stations)
    hass.states.async_set(entity, value, attributes)
    state, attributes, _next = _departure_goal(
        coordinator, datetime(2026, 12, 1, 8, tzinfo=UTC)
    )
    assert state is None
    assert attributes["reason"] == expected_reason


def test_departure_goal_disabled_target_met_and_invalid_power(hass, sample_stations):
    coordinator = _departure_coordinator(hass, sample_stations)
    now = datetime(2026, 12, 1, 8, tzinfo=UTC)
    settings = coordinator.ev_estimate_settings
    coordinator.ev_estimate_settings = EVEstimateSettings()
    assert _departure_goal(coordinator, now)[1]["reason"] == "disabled"
    coordinator.ev_estimate_settings = replace(settings, soc_entity=None)
    assert _departure_goal(coordinator, now)[1]["reason"] == "invalid_soc"
    coordinator.ev_estimate_settings = replace(settings, assumed_power_kw=None)
    assert _departure_goal(coordinator, now)[1]["reason"] == "invalid_power"
    coordinator.ev_estimate_settings = replace(settings, assumed_power_kw=1e-300)
    assert _departure_goal(coordinator, now)[1]["reason"] == "invalid_duration"
    hass.states.async_set("sensor.ev_soc", "80", {"unit_of_measurement": "%"})
    coordinator.last_update_success = False
    goal = _departure_goal(coordinator, now)
    assert goal[0] == "target_met"
    assert goal[1]["latest_leave"] is None
    assert goal[1]["available_favorites"] == []
    sensor = DepartureGoalSensor(coordinator, MockConfigEntry(domain=DOMAIN))
    assert sensor.available
    assert sensor.native_value == "target_met"
    assert sensor.extra_state_attributes["reason"] == "target_met"


@pytest.mark.parametrize(
    "problem",
    ["stale", "closed", "unknown", "removed", "missing", "incompatible", "provider"],
)
def test_departure_goal_never_substitutes_an_unselected_station(
    hass, sample_stations, problem
):
    coordinator = _departure_coordinator(hass, sample_stations)
    selected = coordinator.data[sample_stations[0].provider_id]
    other = replace(selected, provider_id="unselected", distance_m=10)
    if problem == "stale":
        selected = replace(selected, is_stale=True)
    elif problem == "closed":
        selected = replace(selected, is_open=False)
    elif problem == "unknown":
        selected = replace(selected, availability_reported=False)
    elif problem == "removed":
        coordinator.favourite_ids = set()
    elif problem == "incompatible":
        coordinator.personalization_profile = PersonalizationProfile(
            enabled=True,
            minimum_power_kw=350,
        )
    data = {selected.provider_id: selected, other.provider_id: other}
    if problem == "missing":
        del data[selected.provider_id]
    coordinator.async_set_updated_data(data)
    if problem == "provider":
        coordinator.last_update_success = False
    state, attributes, _next = _departure_goal(
        coordinator, datetime(2026, 12, 1, 8, tzinfo=UTC)
    )
    assert attributes["available_favorites"] == []
    assert state == (None if problem == "provider" else "not_achievable")
    assert attributes["reason"] == (
        "provider_unavailable"
        if problem == "provider"
        else "no_suitable_available_favorite"
    )


@pytest.mark.parametrize(
    ("now", "time", "expected"),
    [
        ("2026-12-01T08:00:00Z", "10:30:00", "2026-12-01T09:30:00Z"),
        ("2026-12-01T11:00:00Z", "10:30:00", "2026-12-02T09:30:00Z"),
        ("2026-03-29T00:00:00Z", "02:30:00", "2026-03-30T00:30:00Z"),
        ("2026-10-25T00:45:00Z", "02:30:00", "2026-10-25T01:30:00Z"),
    ],
)
def test_departure_time_only_uses_next_local_occurrence(hass, now, time, expected):
    dt_util.set_default_time_zone(ZoneInfo("Europe/Amsterdam"))
    hass.states.async_set(
        "input_datetime.departure", time, {"has_date": False, "has_time": True}
    )
    assert _departure_deadline(
        hass, "input_datetime.departure", datetime.fromisoformat(now)
    ) == datetime.fromisoformat(expected)


@pytest.mark.parametrize(
    ("entity", "value", "attributes", "expected"),
    [
        (
            "sensor.departure",
            "2026-12-01T13:00:00Z",
            {"device_class": "timestamp"},
            "2026-12-01T13:00:00Z",
        ),
        ("datetime.departure", "2026-12-01T13:00:00+01:00", {}, "2026-12-01T12:00:00Z"),
        (
            "input_datetime.departure",
            "2026-12-01 13:00:00",
            {"has_time": True, "has_date": True},
            "2026-12-01T12:00:00Z",
        ),
        (
            "input_datetime.departure",
            "2026-03-29 02:30:00",
            {"has_time": True, "has_date": True},
            None,
        ),
        (
            "input_datetime.departure",
            "25:00:00",
            {"has_time": True, "has_date": False},
            None,
        ),
        (
            "input_datetime.departure",
            "2026-12-01",
            {"has_time": False, "has_date": True},
            None,
        ),
        ("sensor.departure", "2026-12-01T13:00:00Z", {}, None),
        (
            "sensor.departure",
            "2026-12-01 13:00:00",
            {"device_class": "timestamp"},
            None,
        ),
        ("datetime.departure", "2026-99-01T13:00:00Z", {}, None),
        ("datetime.departure", "invalid", {}, None),
        ("datetime.departure", "unknown", {}, None),
        ("datetime.departure", "2026-12-01T13:00:00Z", {"restored": True}, None),
    ],
)
def test_departure_deadline_requires_resolvable_fresh_time(
    hass, entity, value, attributes, expected
):
    dt_util.set_default_time_zone(ZoneInfo("Europe/Amsterdam"))
    now = datetime(2026, 12, 1, 8, tzinfo=UTC)
    assert _departure_deadline(hass, entity, now) is None
    hass.states.async_set(entity, value, attributes)
    assert _departure_deadline(hass, entity, now) == (
        datetime.fromisoformat(expected) if expected else None
    )


def _favourite_reference(station):
    return FavouriteStationReference(
        provider=station.provider,
        provider_id=station.provider_id,
        name=station.provider_id,
        latitude=station.latitude,
        longitude=station.longitude,
    )


def test_site_summary_sensor_reports_fresh_partial_availability(hass, sample_stations):
    base = sample_stations[0]
    location = ChargingLocation(
        provider_id="site-1",
        provider=PROVIDER_ECO_MOVEMENT_BE,
        provider_name="Eco-Movement Belgium",
        country_code="BE",
        name="Example site",
        latitude=50.85,
        longitude=4.35,
        address="Example address",
        operator="Example CPO",
        last_updated=None,
    )
    available = _belgian_evse(base, location, "evse-available", 2, 1)
    none_available = replace(
        _belgian_evse(base, location, "evse-none", 3, 0),
        evse_status=EVSEStatus.UNKNOWN,
    )
    unknown = replace(
        _belgian_evse(base, location, "evse-unknown", 4, None),
        evse_status=EVSEStatus.UNKNOWN,
    )
    stale = replace(
        _belgian_evse(base, location, "evse-stale", 9, 0),
        evse_status=EVSEStatus.UNKNOWN,
        is_stale=True,
    )
    coordinator = _coordinator(
        hass,
        available,
        favourites=(_favourite_reference(none_available),),
    )
    coordinator.async_set_updated_data(
        {
            station.provider_id: station
            for station in (available, none_available, unknown, stale)
        }
    )
    coordinator.nearby_station_ids = {
        available.provider_id,
        none_available.provider_id,
        unknown.provider_id,
    }
    entry = MockConfigEntry(domain=DOMAIN, unique_id="site-summary")
    sensor = SiteSummarySensor(
        coordinator,
        entry,
        (PROVIDER_ECO_MOVEMENT_BE, location.provider_id),
    )

    assert sensor.native_value == "available"
    assert sensor.available
    assert sensor.unique_id == (
        f"{PROVIDER_ECO_MOVEMENT_BE}_site-1_site_summary_{entry.entry_id}"
    )
    assert sensor.device_info["identifiers"] == {
        (DOMAIN, f"{PROVIDER_ECO_MOVEMENT_BE}:location:site-1")
    }
    attributes = sensor.extra_state_attributes
    assert attributes["site_name"] == "Example site"
    assert attributes["represented_evse_count"] == 4
    assert attributes["fresh_evse_count"] == 3
    assert attributes["stale_evse_count"] == 1
    assert attributes["available_evse_count"] == 1
    assert attributes["none_available_evse_count"] == 1
    assert attributes["unknown_availability_evse_count"] == 1
    assert attributes["available_connectors"] == 1
    assert attributes["total_connectors"] == 5
    assert attributes["reported_total_connectors"] == 9
    assert attributes["connector_availability_percentage"] == 20.0
    assert attributes["connector_availability_coverage_percentage"] == 55.6
    assert attributes["in_search_area"]
    assert attributes["favorite_evse_count"] == 1
    assert "provider_station_id" not in attributes


def test_site_summary_sensor_is_unavailable_without_fresh_data(hass, sample_stations):
    base = sample_stations[0]
    location = ChargingLocation(
        provider_id="site-stale",
        provider=PROVIDER_ECO_MOVEMENT_BE,
        provider_name="Eco-Movement Belgium",
        country_code="BE",
        name="Stale site",
        latitude=50.85,
        longitude=4.35,
        address=None,
        operator=None,
        last_updated=None,
    )
    stale = replace(
        _belgian_evse(base, location, "evse-stale", 2, 0),
        evse_status=EVSEStatus.UNKNOWN,
        is_stale=True,
    )
    coordinator = _coordinator(hass, stale)
    entry = MockConfigEntry(domain=DOMAIN, unique_id="stale-site-summary")
    sensor = SiteSummarySensor(
        coordinator,
        entry,
        (PROVIDER_ECO_MOVEMENT_BE, location.provider_id),
    )

    assert not sensor.available
    assert sensor.native_value == "unknown"
    assert sensor.extra_state_attributes["fresh_evse_count"] == 0
    assert sensor.extra_state_attributes["available_connectors"] is None

    coordinator.async_set_updated_data({})
    assert not sensor.available
    assert sensor.extra_state_attributes["represented_evse_count"] == 0


@pytest.mark.asyncio
async def test_site_summary_setup_requires_an_active_platform(
    hass, monkeypatch, sample_stations
):
    monkeypatch.setattr(
        "custom_components.curbcharge.sensor.async_get_current_platform",
        lambda: None,
    )
    coordinator = _coordinator(hass, sample_stations[0])

    with pytest.raises(RuntimeError, match="require an active platform"):
        await async_setup_dynamic_site_summary_sensors(
            hass,
            MockConfigEntry(domain=DOMAIN, unique_id="site-no-platform"),
            coordinator,
            lambda _entities: None,
        )


def test_nearby_charging_units_counts_current_records_and_reports_scope(
    hass, sample_stations
):
    current, stale, unknown_availability = sample_stations
    coordinator = _coordinator(hass, current, max_stations=2)
    coordinator.async_set_updated_data(
        {
            current.provider_id: current,
            stale.provider_id: replace(stale, is_stale=True),
            unknown_availability.provider_id: unknown_availability,
        }
    )
    entry = MockConfigEntry(domain=DOMAIN, unique_id="test-nearby-area")
    sensor = NearbyChargingUnitsSensor(coordinator, entry)

    assert sensor.native_value == 2
    assert sensor.unique_id == f"{entry.entry_id}_nearby_charging_units"
    assert sensor.state_class is SensorStateClass.MEASUREMENT
    assert sensor.extra_state_attributes == {
        "provider": "NDW DOT-NL",
        "provider_id": "ndw_dot_nl",
        "country_code": "NL",
        "supported_country_codes": [
            "NL",
            "BE",
            "NO",
            "SE",
            "US",
            "FI",
            "CH",
            "LU",
            "LT",
        ],
        "coverage_scope": "configured_search_area",
        "search_radius_m": 500,
        "max_stations": 2,
        "counted_unit": "charging_station",
        "include_unknown": True,
        "unknown_availability_count": 1,
        "stale_station_count": 1,
        "results_may_be_truncated": True,
        "last_successful_update": None,
    }


def test_nearby_charging_units_handles_uninitialized_and_empty_data(
    hass, sample_stations
):
    provider = FakeProvider([(sample_stations[0],)])
    coordinator = CurbChargeCoordinator(hass, provider, 52.0, 5.0, 500, 2, 5, True)
    sensor = NearbyChargingUnitsSensor(
        coordinator,
        MockConfigEntry(domain=DOMAIN, unique_id="test-nearby-area"),
    )

    assert sensor.native_value is None
    assert sensor.extra_state_attributes["unknown_availability_count"] is None
    assert sensor.extra_state_attributes["results_may_be_truncated"] is None
    assert len(provider.snapshots) == 1

    coordinator.async_set_updated_data({})
    assert sensor.native_value == 0
    assert sensor.extra_state_attributes["unknown_availability_count"] == 0
    assert sensor.extra_state_attributes["stale_station_count"] == 0
    assert sensor.extra_state_attributes["results_may_be_truncated"] is False
    assert len(provider.snapshots) == 1


def test_nearby_charging_units_truncation_is_unknown_with_stale_records(
    hass, sample_stations
):
    current, stale = sample_stations[:2]
    coordinator = _coordinator(hass, current, max_stations=2)
    coordinator.async_set_updated_data(
        {
            current.provider_id: current,
            stale.provider_id: replace(stale, is_stale=True),
        }
    )
    sensor = NearbyChargingUnitsSensor(
        coordinator,
        MockConfigEntry(domain=DOMAIN, unique_id="test-nearby-area"),
    )

    assert sensor.native_value == 1
    assert sensor.extra_state_attributes["stale_station_count"] == 1
    assert sensor.extra_state_attributes["results_may_be_truncated"] is None


def test_nearby_charging_units_does_not_claim_truncation_after_filtering(
    hass, sample_stations
):
    coordinator = _coordinator(
        hass, sample_stations[0], max_stations=2, include_unknown=False
    )
    sensor = NearbyChargingUnitsSensor(
        coordinator,
        MockConfigEntry(domain=DOMAIN, unique_id="test-nearby-area"),
    )

    assert sensor.native_value == 1
    assert sensor.extra_state_attributes["results_may_be_truncated"] is None


def test_nearby_available_connectors_sums_nl_groups_and_reports_coverage(
    hass, sample_stations
):
    first, zero, unknown = sample_stations
    stale = replace(first, provider_id="NL-STALE", is_stale=True)
    coordinator = _coordinator(hass, first, max_stations=3)
    coordinator.async_set_updated_data(
        {
            first.provider_id: first,
            zero.provider_id: zero,
            unknown.provider_id: unknown,
            stale.provider_id: stale,
        }
    )
    entry = MockConfigEntry(domain=DOMAIN, unique_id="nl-search-area")
    sensor = NearbyAvailableConnectorsSensor(coordinator, entry)

    assert sensor.native_value == 2
    assert sensor.unique_id == f"{entry.entry_id}_nearby_available_connectors"
    assert sensor.state_class is SensorStateClass.MEASUREMENT
    attributes = sensor.extra_state_attributes
    assert attributes["provider_id"] == "ndw_dot_nl"
    assert attributes["country_code"] == "NL"
    assert attributes["counted_unit"] == "connector"
    assert attributes["fresh_station_count"] == 3
    assert attributes["known_availability_station_count"] == 2
    assert attributes["unknown_availability_station_count"] == 1
    assert attributes["stale_station_count"] == 1
    assert attributes["max_stations"] == 3
    assert attributes["results_may_be_truncated"] is True


def test_nearby_available_connectors_returns_unknown_without_fresh_counts(
    hass, sample_stations
):
    unknown = sample_stations[2]
    provider = FakeProvider([(sample_stations[0],)])
    coordinator = CurbChargeCoordinator(hass, provider, 52.0, 5.0, 500, 10, 5, True)
    sensor = NearbyAvailableConnectorsSensor(
        coordinator,
        MockConfigEntry(domain=DOMAIN, unique_id="test-nearby-area"),
    )

    assert sensor.native_value is None
    assert sensor.extra_state_attributes["fresh_station_count"] is None
    assert sensor.extra_state_attributes["unknown_availability_station_count"] is None
    assert len(provider.snapshots) == 1

    coordinator.async_set_updated_data({})
    assert sensor.native_value is None
    assert sensor.available
    assert sensor.extra_state_attributes["fresh_station_count"] == 0
    assert sensor.extra_state_attributes["known_availability_station_count"] == 0
    assert sensor.extra_state_attributes["unknown_availability_station_count"] == 0

    coordinator.async_set_updated_data({unknown.provider_id: unknown})
    assert sensor.native_value is None
    assert sensor.extra_state_attributes["unknown_availability_station_count"] == 1

    coordinator.async_set_updated_data(
        {unknown.provider_id: replace(unknown, is_stale=True)}
    )
    assert sensor.native_value is None
    assert sensor.extra_state_attributes["fresh_station_count"] == 0
    assert sensor.extra_state_attributes["unknown_availability_station_count"] == 0
    assert sensor.extra_state_attributes["stale_station_count"] == 1
    assert len(provider.snapshots) == 1


def test_nearby_available_connectors_distinguishes_known_zero(hass, sample_stations):
    station = sample_stations[1]
    coordinator = _coordinator(hass, station)
    sensor = NearbyAvailableConnectorsSensor(
        coordinator,
        MockConfigEntry(domain=DOMAIN, unique_id="test-nearby-area"),
    )

    assert sensor.native_value == 0
    assert sensor.extra_state_attributes["known_availability_station_count"] == 1
    assert sensor.extra_state_attributes["unknown_availability_station_count"] == 0


def test_nearby_available_connectors_sums_be_evse_counts_once_per_unit(
    hass, sample_stations
):
    location = ChargingLocation(
        provider_id="site-1",
        provider=PROVIDER_ECO_MOVEMENT_BE,
        provider_name="Eco-Movement Belgium",
        country_code="BE",
        name="Example site",
        latitude=50.85,
        longitude=4.35,
        address=None,
        operator="Example CPO",
        last_updated=None,
    )
    first = _belgian_evse(sample_stations[0], location, "evse-1", 2, 1)
    second = _belgian_evse(sample_stations[0], location, "evse-2", 3, 2)
    provider = FakeProvider()
    provider.provider_id = PROVIDER_ECO_MOVEMENT_BE
    provider.provider_name = "Eco-Movement Belgium"
    provider.country_code = "BE"
    coordinator = _coordinator(hass, first, provider=provider)
    coordinator.async_set_updated_data(
        {first.provider_id: first, second.provider_id: second}
    )
    sensor = NearbyAvailableConnectorsSensor(
        coordinator,
        MockConfigEntry(domain=DOMAIN, unique_id="be-search-area"),
    )

    assert first.location is second.location
    assert sensor.native_value == 3
    assert sensor.extra_state_attributes["provider_id"] == PROVIDER_ECO_MOVEMENT_BE
    assert sensor.extra_state_attributes["country_code"] == "BE"
    assert sensor.extra_state_attributes["fresh_station_count"] == 2
    assert sensor.extra_state_attributes["known_availability_station_count"] == 2
    assert sensor.extra_state_attributes["unknown_availability_station_count"] == 0


def test_nearby_available_connectors_does_not_infer_from_be_evse_status(
    hass, sample_stations
):
    location = ChargingLocation(
        provider_id="site-1",
        provider=PROVIDER_ECO_MOVEMENT_BE,
        provider_name="Eco-Movement Belgium",
        country_code="BE",
        name="Example site",
        latitude=50.85,
        longitude=4.35,
        address=None,
        operator="Example CPO",
        last_updated=None,
    )
    station = _belgian_evse(
        sample_stations[0],
        location,
        "evse-unknown-count",
        2,
        None,
        count_reported=False,
    )
    provider = FakeProvider()
    provider.provider_id = PROVIDER_ECO_MOVEMENT_BE
    provider.provider_name = "Eco-Movement Belgium"
    provider.country_code = "BE"
    coordinator = _coordinator(hass, station, provider=provider)
    sensor = NearbyAvailableConnectorsSensor(
        coordinator,
        MockConfigEntry(domain=DOMAIN, unique_id="be-search-area"),
    )

    assert station.has_available_connectors is True
    assert station.available_connectors is None
    assert sensor.native_value is None
    assert sensor.extra_state_attributes["unknown_availability_station_count"] == 1


def test_nearby_availability_percentage_sums_known_groups_and_reports_coverage(
    hass, sample_stations
):
    first, zero, _unknown = sample_stations
    partial = replace(
        first,
        provider_id="NL-PARTIAL",
        connectors=(
            ChargingConnector(
                "known-group",
                None,
                ConnectorStatus.UNKNOWN,
                None,
                count=3,
                available_count=1,
            ),
            ChargingConnector(
                "unknown-group",
                None,
                ConnectorStatus.UNKNOWN,
                None,
                count=2,
            ),
        ),
    )
    stale = replace(first, provider_id="NL-STALE", is_stale=True)
    coordinator = _coordinator(hass, first, max_stations=3)
    coordinator.async_set_updated_data(
        {
            first.provider_id: first,
            zero.provider_id: zero,
            partial.provider_id: partial,
            stale.provider_id: stale,
        }
    )
    entry = MockConfigEntry(domain=DOMAIN, unique_id="nl-search-area")
    sensor = NearbyAvailabilityPercentageSensor(coordinator, entry)

    assert partial.available_connectors is None
    assert sensor.native_value == 33.3
    assert sensor.native_unit_of_measurement == PERCENTAGE
    assert sensor.state_class is SensorStateClass.MEASUREMENT
    assert sensor.unique_id == f"{entry.entry_id}_nearby_availability_percentage"
    attributes = sensor.extra_state_attributes
    assert attributes["available_connectors"] == 3
    assert attributes["total_connectors"] == 9
    assert attributes["reported_total_connectors"] == 11
    assert attributes["availability_coverage_percent"] == 81.8
    assert attributes["unknown_availability_connector_count"] == 2
    assert attributes["known_connector_group_count"] == 4
    assert attributes["excluded_connector_group_count"] == 1
    assert attributes["unknown_availability_station_count"] == 1
    assert attributes["unreported_total_station_count"] == 0
    assert attributes["fresh_station_count"] == 3
    assert attributes["stale_station_count"] == 1


def test_nearby_availability_percentage_reports_full_and_zero(hass, sample_stations):
    full = sample_stations[0]
    full = replace(
        full,
        connectors=tuple(
            replace(
                connector,
                status=ConnectorStatus.AVAILABLE,
                available_count=None,
            )
            for connector in full.connectors
        ),
    )
    full_sensor = NearbyAvailabilityPercentageSensor(
        _coordinator(hass, full),
        MockConfigEntry(domain=DOMAIN, unique_id="full-area"),
    )
    zero_sensor = NearbyAvailabilityPercentageSensor(
        _coordinator(hass, sample_stations[1]),
        MockConfigEntry(domain=DOMAIN, unique_id="zero-area"),
    )

    assert full_sensor.native_value == 100.0
    assert zero_sensor.native_value == 0.0


def test_nearby_availability_percentage_is_unknown_without_a_denominator(
    hass, sample_stations
):
    provider = FakeProvider([(sample_stations[0],)])
    coordinator = CurbChargeCoordinator(hass, provider, 52.0, 5.0, 500, 10, 5, True)
    sensor = NearbyAvailabilityPercentageSensor(
        coordinator,
        MockConfigEntry(domain=DOMAIN, unique_id="test-nearby-area"),
    )

    assert sensor.native_value is None
    assert sensor.extra_state_attributes["total_connectors"] is None
    coordinator.async_set_updated_data({})
    assert sensor.native_value is None
    assert sensor.available
    assert sensor.extra_state_attributes["total_connectors"] == 0
    assert sensor.extra_state_attributes["availability_coverage_percent"] is None

    unknown = replace(
        sample_stations[0],
        connectors=(
            ChargingConnector(
                "unknown-group",
                None,
                ConnectorStatus.UNKNOWN,
                None,
                count=2,
            ),
        ),
    )
    coordinator.async_set_updated_data({unknown.provider_id: unknown})
    assert sensor.native_value is None
    assert sensor.extra_state_attributes["reported_total_connectors"] == 2
    assert sensor.extra_state_attributes["unknown_availability_connector_count"] == 2
    assert sensor.extra_state_attributes["availability_coverage_percent"] == 0.0

    unreported_availability = replace(unknown, availability_reported=False)
    coordinator.async_set_updated_data(
        {unreported_availability.provider_id: unreported_availability}
    )
    assert sensor.native_value is None
    assert sensor.extra_state_attributes["reported_total_connectors"] == 2
    assert sensor.extra_state_attributes["unknown_availability_connector_count"] == 2
    assert sensor.extra_state_attributes["unknown_availability_station_count"] == 1

    unreported_total = replace(unknown, connector_count_reported=False)
    coordinator.async_set_updated_data({unreported_total.provider_id: unreported_total})
    assert sensor.native_value is None
    assert sensor.extra_state_attributes["unreported_total_station_count"] == 1
    assert sensor.extra_state_attributes["total_connectors"] == 0

    coordinator.async_set_updated_data(
        {unknown.provider_id: replace(unknown, is_stale=True)}
    )
    assert sensor.native_value is None
    assert sensor.extra_state_attributes["fresh_station_count"] == 0
    assert sensor.extra_state_attributes["stale_station_count"] == 1
    assert len(provider.snapshots) == 1


def test_nearby_availability_percentage_does_not_infer_be_evse_status(
    hass, sample_stations
):
    location = ChargingLocation(
        provider_id="site-1",
        provider=PROVIDER_ECO_MOVEMENT_BE,
        provider_name="Eco-Movement Belgium",
        country_code="BE",
        name="Example site",
        latitude=50.85,
        longitude=4.35,
        address=None,
        operator="Example CPO",
        last_updated=None,
    )
    station = _belgian_evse(sample_stations[0], location, "evse-available", 2, None)
    provider = FakeProvider()
    provider.provider_id = PROVIDER_ECO_MOVEMENT_BE
    provider.provider_name = "Eco-Movement Belgium"
    provider.country_code = "BE"
    sensor = NearbyAvailabilityPercentageSensor(
        _coordinator(hass, station, provider=provider),
        MockConfigEntry(domain=DOMAIN, unique_id="be-search-area"),
    )

    assert station.has_available_connectors is True
    assert sensor.native_value is None
    assert sensor.extra_state_attributes["reported_total_connectors"] == 2
    assert sensor.extra_state_attributes["unknown_availability_connector_count"] == 2
    assert sensor.extra_state_attributes["availability_coverage_percent"] == 0.0


def test_nearby_available_stations_counts_known_positive_connector_availability(
    hass, sample_stations
):
    available, zero, unknown = sample_stations
    stale = replace(available, provider_id="NL-STALE", is_stale=True)
    coordinator = _coordinator(hass, available, max_stations=3)
    coordinator.async_set_updated_data(
        {
            available.provider_id: available,
            zero.provider_id: zero,
            unknown.provider_id: unknown,
            stale.provider_id: stale,
        }
    )
    entry = MockConfigEntry(domain=DOMAIN, unique_id="available-stations-area")
    sensor = NearbyAvailableStationsSensor(coordinator, entry)

    assert sensor.native_value == 1
    assert sensor.unique_id == f"{entry.entry_id}_nearby_available_stations"
    assert sensor.state_class is SensorStateClass.MEASUREMENT
    attributes = sensor.extra_state_attributes
    assert attributes["counted_unit"] == "charging_station"
    assert attributes["available_station_count"] == 1
    assert attributes["fresh_station_count"] == 3
    assert attributes["known_availability_station_count"] == 2
    assert attributes["unknown_availability_station_count"] == 1
    assert attributes["stale_station_count"] == 1

    coordinator.async_set_updated_data({})
    assert sensor.native_value == 0


def test_connector_sensors_do_not_infer_occupancy(hass, sample_stations):
    station = sample_stations[0]
    coordinator = _coordinator(hass, station)

    available = AvailableConnectorsSensor(coordinator, station)
    assert available.native_value == 2
    assert available.entity_category is EntityCategory.DIAGNOSTIC
    assert UnavailableConnectorsSensor(coordinator, station).native_value == 2
    assert OccupiedConnectorsSensor(coordinator, station).native_value is None
    assert TotalConnectorsSensor(coordinator, station).native_value == 4
    assert MaximumChargingPowerSensor(coordinator, station).native_value == 50
    assert DistanceSensor(coordinator, station).native_value == 0


def test_station_availability_percentage_mirrors_binary_sensor(hass, sample_stations):
    station = sample_stations[0]
    coordinator = _coordinator(hass, station)
    sensor = AvailabilityPercentageSensor(coordinator, station)

    assert sensor.native_value == 100
    assert sensor.native_unit_of_measurement == PERCENTAGE
    assert sensor.state_class is SensorStateClass.MEASUREMENT
    assert sensor.unique_id == (
        f"{station.provider}_{station.provider_id}_availability_percentage"
    )

    unavailable = replace(
        station,
        connectors=tuple(
            replace(connector, available_count=0) for connector in station.connectors
        ),
    )
    unavailable_sensor = AvailabilityPercentageSensor(
        _coordinator(hass, unavailable), unavailable
    )
    assert unavailable_sensor.native_value == 0

    unknown = replace(station, availability_reported=False)
    unknown_sensor = AvailabilityPercentageSensor(_coordinator(hass, unknown), unknown)
    assert unknown_sensor.native_value is None

    stale = replace(station, is_stale=True)
    stale_sensor = AvailabilityPercentageSensor(_coordinator(hass, stale), stale)
    assert not stale_sensor.available


def test_station_connector_availability_percentage_uses_complete_counts(
    hass, sample_stations
):
    station = sample_stations[0]
    coordinator = _coordinator(hass, station)
    sensor = ConnectorAvailabilityPercentageSensor(coordinator, station)

    assert station.available_connectors == 2
    assert station.total_connectors == 4
    assert sensor.native_value == 50.0
    assert sensor.native_unit_of_measurement == PERCENTAGE
    assert sensor.state_class is SensorStateClass.MEASUREMENT
    assert sensor.unique_id == (
        f"{station.provider}_{station.provider_id}_connector_availability_percentage"
    )
    assert AvailabilityPercentageSensor(coordinator, station).native_value == 100.0

    zero = sample_stations[1]
    assert (
        ConnectorAvailabilityPercentageSensor(
            _coordinator(hass, zero), zero
        ).native_value
        == 0.0
    )

    partial = replace(
        station,
        connectors=(
            ChargingConnector(
                "known-group",
                None,
                ConnectorStatus.UNKNOWN,
                None,
                count=2,
                available_count=1,
            ),
            ChargingConnector(
                "unknown-group",
                None,
                ConnectorStatus.UNKNOWN,
                None,
                count=2,
            ),
        ),
    )
    partial_sensor = ConnectorAvailabilityPercentageSensor(
        _coordinator(hass, partial), partial
    )
    assert partial.available_connectors is None
    assert partial_sensor.native_value is None

    empty = replace(station, connectors=())
    empty_sensor = ConnectorAvailabilityPercentageSensor(
        _coordinator(hass, empty), empty
    )
    assert empty.total_connectors == 0
    assert empty_sensor.native_value is None


def test_recorder_sensors_are_unknown_before_the_first_snapshot(hass, sample_stations):
    coordinator = CurbChargeCoordinator(
        hass, FakeProvider(), 52.0, 5.0, 500, 10, 5, True
    )
    entry = MockConfigEntry(domain=DOMAIN, unique_id="uninitialized-statistics-area")
    station_percentage = ConnectorAvailabilityPercentageSensor(
        coordinator, sample_stations[0]
    )
    available_stations = NearbyAvailableStationsSensor(coordinator, entry)
    prices = (
        NearbyMinimumPricePerKwhSensor(coordinator, entry),
        NearbyAveragePricePerKwhSensor(coordinator, entry),
        NearbyMaximumPricePerKwhSensor(coordinator, entry),
    )
    comparable_count = NearbyComparablePriceStationCountSensor(coordinator, entry)

    assert station_percentage.native_value is None
    assert available_stations.native_value is None
    assert available_stations.extra_state_attributes["data_quality_status"] is None
    assert all(sensor.native_value is None for sensor in prices)
    assert all(sensor.native_unit_of_measurement is None for sensor in prices)
    assert all(
        sensor.extra_state_attributes["currency_status"] is None for sensor in prices
    )
    assert prices[0].extra_state_attributes["tariff_status_counts"] is None
    assert comparable_count.native_value is None
    assert comparable_count.extra_state_attributes["currency_status"] is None


def test_connector_group_sensor_exposes_provider_group_counts(hass, sample_stations):
    station = sample_stations[0]
    coordinator = _coordinator(hass, station)
    connector = station.connectors[0]
    sensor = ConnectorGroupSensor(coordinator, station, connector)

    assert sensor.native_value == connector.count
    assert sensor.extra_state_attributes["available_connectors"] == (
        connector.available_count
    )
    assert sensor.extra_state_attributes["connector_type"] == connector.connector_type
    assert sensor.entity_registry_enabled_default is False

    updated_connector = replace(connector, count=4, available_count=0)
    coordinator.async_set_updated_data(
        {
            station.provider_id: replace(
                station,
                connectors=(
                    updated_connector,
                    *station.connectors[1:],
                ),
            )
        }
    )
    assert sensor.native_value == 4
    assert sensor.extra_state_attributes["available_connectors"] == 0
    assert sensor.extra_state_attributes["unavailable_connectors"] == 4

    coordinator.async_set_updated_data(
        {station.provider_id: replace(station, connectors=station.connectors[1:])}
    )
    assert not sensor.available
    assert sensor.native_value is None
    assert sensor.extra_state_attributes["available_connectors"] is None

    coordinator.async_set_updated_data({station.provider_id: station})
    assert sensor.available
    assert sensor.native_value == connector.count

    coordinator.async_set_updated_data({})
    assert sensor.connector is None

    unknown_connector = replace(connector, connector_type=None)
    unknown_sensor = ConnectorGroupSensor(coordinator, station, unknown_connector)
    assert unknown_sensor.translation_placeholders["connector_type"] == "Unknown"


def test_price_sensor_uses_decimal_tariff_and_currency_unit(hass, sample_stations):
    tariff = ChargingTariff(
        "EUR",
        Decimal("0.257"),
        None,
        Decimal("0.0605"),
        "Public tariff",
        "NDW DOT-NL",
        tariff_id="tariff-1",
        tariff_type="AD_HOC_PAYMENT",
        status=TariffStatus.AVAILABLE,
    )
    station = replace(
        sample_stations[0],
        connectors=(),
        tariff=tariff,
        tariff_status=TariffStatus.AVAILABLE,
    )
    coordinator = _coordinator(hass, station)
    sensor = PricePerKwhSensor(coordinator, station)

    assert sensor.native_value == 0.257
    assert sensor.native_unit_of_measurement == "EUR/kWh"
    attributes = sensor.extra_state_attributes
    assert attributes["price_per_kwh"] == 0.257
    assert attributes["price_per_minute"] == 0.0605
    assert attributes["currency"] == "EUR"
    assert attributes["tariff_description"] == "Public tariff"
    assert attributes["tariff_source"] == "NDW DOT-NL"
    assert attributes["tariff_ids"] == ["tariff-1"]
    assert attributes["tariff_type"] == "AD_HOC_PAYMENT"
    assert attributes["tariff_status"] == "available"

    summary_attributes = StatusSummarySensor(
        coordinator, station
    ).extra_state_attributes
    assert {key: summary_attributes[key] for key in attributes} == attributes


def test_price_sensor_is_unknown_without_tariff(hass, sample_stations):
    station = sample_stations[0]
    sensor = PricePerKwhSensor(_coordinator(hass, station), station)

    assert sensor.native_value is None
    assert sensor.native_unit_of_measurement is None

    unknown_price = ChargingTariff("EUR", None, None, None, None, "NDW DOT-NL")
    station = replace(station, tariff=unknown_price)
    sensor = PricePerKwhSensor(_coordinator(hass, station), station)
    assert sensor.native_value is None
    assert sensor.native_unit_of_measurement == "EUR/kWh"
    assert sensor.extra_state_attributes["tariff_status"] == "incomplete"


def test_nearby_price_sensors_aggregate_each_station_once(hass, sample_stations):
    zero = replace(
        sample_stations[0],
        provider_id="NL-PRICE-ZERO",
        connectors=(
            ChargingConnector(
                "zero-group-a",
                None,
                ConnectorStatus.UNKNOWN,
                None,
                count=2,
                available_count=1,
            ),
            ChargingConnector(
                "zero-group-b",
                None,
                ConnectorStatus.UNKNOWN,
                None,
                count=3,
                available_count=2,
            ),
        ),
        tariff=ChargingTariff(
            "EUR",
            Decimal("0"),
            None,
            None,
            None,
            "test",
            status=TariffStatus.AVAILABLE,
        ),
        tariff_status=TariffStatus.AVAILABLE,
    )
    positive = replace(
        sample_stations[1],
        provider_id="NL-PRICE-POSITIVE",
        tariff=ChargingTariff(
            "EUR",
            Decimal("0.4"),
            None,
            None,
            None,
            "test",
            status=TariffStatus.AVAILABLE,
        ),
        tariff_status=TariffStatus.AVAILABLE,
    )
    incomplete = replace(
        sample_stations[2],
        provider_id="NL-PRICE-INCOMPLETE",
        tariff=ChargingTariff(
            "EUR",
            Decimal("0.9"),
            None,
            None,
            None,
            "test",
            status=TariffStatus.INCOMPLETE,
        ),
        tariff_status=TariffStatus.INCOMPLETE,
    )
    coordinator = _coordinator(hass, zero, max_stations=5)
    coordinator.async_set_updated_data(
        {
            zero.provider_id: zero,
            positive.provider_id: positive,
            incomplete.provider_id: incomplete,
        }
    )
    entry = MockConfigEntry(domain=DOMAIN, unique_id="price-statistics-area")
    minimum = NearbyMinimumPricePerKwhSensor(coordinator, entry)
    average = NearbyAveragePricePerKwhSensor(coordinator, entry)
    maximum = NearbyMaximumPricePerKwhSensor(coordinator, entry)
    comparable_count = NearbyComparablePriceStationCountSensor(coordinator, entry)

    assert minimum.native_value == 0.0
    assert average.native_value == 0.2
    assert maximum.native_value == 0.4
    assert comparable_count.native_value == 2
    assert minimum.native_unit_of_measurement == "EUR/kWh"
    assert average.native_unit_of_measurement == "EUR/kWh"
    assert maximum.native_unit_of_measurement == "EUR/kWh"
    assert all(
        sensor.state_class is SensorStateClass.MEASUREMENT
        and sensor.device_class is None
        for sensor in (minimum, average, maximum, comparable_count)
    )
    assert minimum.unique_id == (f"{entry.entry_id}_nearby_minimum_price_per_kwh")

    attributes = minimum.extra_state_attributes
    assert attributes["currency"] == "EUR"
    assert attributes["currency_status"] == "single_currency"
    assert attributes["data_quality_status"] == "partial"
    assert attributes["known_price_station_count"] == 2
    assert attributes["comparable_price_station_count"] == 2
    assert attributes["contributing_price_station_count"] == 2
    assert attributes["excluded_price_station_count"] == 1
    assert attributes["unknown_price_station_count"] == 1
    assert attributes["invalid_tariff_station_count"] == 1
    assert attributes["mixed_currency_station_count"] == 0
    assert attributes["tariff_status_counts"] == {
        "available": 2,
        "incomplete": 1,
    }
    assert "station_ids" not in attributes


def test_nearby_price_sensors_are_unknown_for_mixed_currencies(hass, sample_stations):
    euro = replace(
        sample_stations[0],
        provider_id="NL-PRICE-EUR",
        tariff=ChargingTariff(
            "EUR",
            Decimal("0.2"),
            None,
            None,
            None,
            "test",
            status=TariffStatus.AVAILABLE,
        ),
        tariff_status=TariffStatus.AVAILABLE,
    )
    dollar = replace(
        sample_stations[1],
        provider_id="NL-PRICE-USD",
        tariff=ChargingTariff(
            "USD",
            Decimal("0.3"),
            None,
            None,
            None,
            "test",
            status=TariffStatus.AVAILABLE,
        ),
        tariff_status=TariffStatus.AVAILABLE,
    )
    missing = replace(
        sample_stations[2],
        provider_id="NL-PRICE-MISSING",
        tariff=None,
        tariff_status=None,
    )
    coordinator = _coordinator(hass, euro, max_stations=5)
    coordinator.async_set_updated_data(
        {
            euro.provider_id: euro,
            dollar.provider_id: dollar,
            missing.provider_id: missing,
        }
    )
    entry = MockConfigEntry(domain=DOMAIN, unique_id="mixed-price-area")
    sensors = (
        NearbyMinimumPricePerKwhSensor(coordinator, entry),
        NearbyAveragePricePerKwhSensor(coordinator, entry),
        NearbyMaximumPricePerKwhSensor(coordinator, entry),
    )
    count_sensor = NearbyComparablePriceStationCountSensor(coordinator, entry)

    assert all(sensor.native_value is None for sensor in sensors)
    assert all(sensor.native_unit_of_measurement is None for sensor in sensors)
    assert count_sensor.native_value == 0
    attributes = sensors[0].extra_state_attributes
    assert attributes["currency"] is None
    assert attributes["currency_status"] == "mixed_currencies"
    assert attributes["known_price_station_count"] == 2
    assert attributes["comparable_price_station_count"] == 0
    assert attributes["contributing_price_station_count"] == 0
    assert attributes["excluded_price_station_count"] == 3
    assert attributes["unknown_price_station_count"] == 1
    assert attributes["mixed_currency_station_count"] == 2


@pytest.mark.asyncio
async def test_recorder_sensors_become_unavailable_on_provider_failure(
    hass, sample_stations
):
    station = sample_stations[0]
    provider = FakeProvider([(station,), ChargingProviderError("offline")])
    coordinator = _coordinator(hass, station, provider=provider)
    entry = MockConfigEntry(domain=DOMAIN, unique_id="recorder-area")
    sensors = (
        ConnectorAvailabilityPercentageSensor(coordinator, station),
        NearbyAvailableStationsSensor(coordinator, entry),
        NearbyMinimumPricePerKwhSensor(coordinator, entry),
        NearbyAveragePricePerKwhSensor(coordinator, entry),
        NearbyMaximumPricePerKwhSensor(coordinator, entry),
        NearbyComparablePriceStationCountSensor(coordinator, entry),
    )

    await coordinator.async_refresh()
    snapshot = coordinator.statistics_snapshot
    await coordinator.async_refresh()

    assert not coordinator.last_update_success
    assert coordinator.statistics_snapshot is snapshot
    assert all(not sensor.available for sensor in sensors)
    assert len(provider.station_calls) == 2


def test_status_summary_exposes_operational_and_provider_status(hass, sample_stations):
    station = sample_stations[0]
    coordinator = _coordinator(hass, station)
    sensor = StatusSummarySensor(coordinator, station)

    assert sensor.native_value == "available"
    assert sensor.extra_state_attributes["available_connectors"] == 2
    assert sensor.extra_state_attributes["occupied_connectors"] is None
    assert sensor.extra_state_attributes["unknown_connectors"] == 2
    assert sensor.extra_state_attributes["reserved_connectors"] is None
    assert sensor.extra_state_attributes["is_open"] is True
    assert sensor.extra_state_attributes["latitude"] == 52.0
    assert sensor.extra_state_attributes["address"] == "Teststraat 1"
    assert sensor.extra_state_attributes["station_name"] == station.name
    assert sensor.extra_state_attributes["total_connectors"] == station.total_connectors
    assert sensor.extra_state_attributes["distance_m"] == station.distance_m
    assert sensor.extra_state_attributes["max_power_kw"] == station.max_power_kw
    assert sensor.extra_state_attributes["tariff_status"] == "incomplete"
    tariff_groups = [
        group
        for group in sensor.extra_state_attributes["connector_tariffs"]
        if group["tariff_ids"]
    ]
    assert len(tariff_groups) == 1
    assert tariff_groups[0]["tariff_ids"] == ["tariff-eur-022"]


def test_summary_exposes_conflicting_connector_tariffs(hass, sample_stations):
    station = sample_stations[0]
    tariff_a = ChargingTariff("EUR", Decimal("0.2"), None, None, None, "NDW DOT-NL")
    tariff_b = ChargingTariff("EUR", Decimal("0.3"), None, None, None, "NDW DOT-NL")
    connector_a = replace(
        station.connectors[0],
        tariff_ids=("tariff-a",),
        tariffs=(tariff_a,),
        tariff_status=TariffStatus.AVAILABLE,
    )
    connector_b = replace(
        station.connectors[1],
        tariff_ids=("tariff-b",),
        tariffs=(tariff_b,),
        tariff_status=TariffStatus.AVAILABLE,
    )
    station = replace(
        station,
        connectors=(connector_a, connector_b),
        tariff=None,
        tariff_status=TariffStatus.AMBIGUOUS,
    )
    coordinator = _coordinator(hass, station)

    summary_attributes = StatusSummarySensor(
        coordinator, station
    ).extra_state_attributes
    price_attributes = PricePerKwhSensor(coordinator, station).extra_state_attributes

    assert summary_attributes["price_per_kwh"] is None
    assert summary_attributes["tariff_status"] == "ambiguous"
    assert [
        group["tariffs"][0]["price_per_kwh"]
        for group in summary_attributes["connector_tariffs"]
    ] == [0.2, 0.3]
    assert price_attributes["price_per_kwh"] is None
    assert price_attributes["tariff_status"] == "ambiguous"


def test_best_nearby_sensor_exposes_selection_reason(hass, sample_stations, caplog):
    station = replace(
        sample_stations[0],
        tariff=ChargingTariff("EUR", Decimal("0.42"), None, None, None, "test"),
    )
    coordinator = _coordinator(
        hass, station, favourites=(_favourite_reference(station),)
    )
    coordinator.last_successful_update = datetime(2025, 1, 2, 3, 4, 5, tzinfo=UTC)
    entry = MockConfigEntry(domain=DOMAIN, unique_id="hashed-area")
    sensor = BestNearbyChargerSensor(coordinator, entry)
    attributes = sensor.extra_state_attributes

    assert sensor.native_value == station.name
    assert attributes["is_favorite"] is True
    assert attributes["result_status"] == "selected"
    assert attributes["station_id"] == station.provider_id
    assert attributes["provider_station_id"] == station.provider_id
    assert attributes["station_name"] == station.name
    assert attributes["address"] == station.address
    assert attributes["operator"] == station.operator
    assert attributes["latitude"] == station.latitude
    assert attributes["longitude"] == station.longitude
    assert attributes["available_connectors"] == 2
    assert attributes["total_connectors"] == 4
    assert attributes["max_power_kw"] == 50
    assert attributes["price_per_kwh"] == 0.42
    assert attributes["currency"] == "EUR"
    assert attributes["operator"] == station.operator
    assert attributes["provider_last_updated"] == station.last_updated.isoformat()
    assert attributes["last_updated"] == "2025-01-02T03:04:05+00:00"
    assert attributes["last_successful_update"] == attributes["last_updated"]
    assert attributes["reason"] == "only_available_station"
    assert "personalization" not in attributes
    assert not {
        "google_maps_url",
        "apple_maps_url",
        "waze_url",
        "geo_url",
    }.intersection(attributes)
    assert station.address not in caplog.text
    assert str(station.latitude) not in caplog.text
    assert str(station.longitude) not in caplog.text


def test_personalization_status_attributes_cover_full_partial_and_fallback(
    hass, sample_stations
):
    base = sample_stations[0]

    def station(provider_id, operator_id, price):
        selected = _selection_station(base, distance=100, power=50, price=price)
        connector = replace(
            selected.connectors[0],
            connector_type_id=ConnectorTypeId.TYPE_2,
        )
        return replace(
            selected,
            provider_id=provider_id,
            operator_id=operator_id,
            connectors=(connector,),
        )

    full = station("NL-FULL-MATCH", "preferred", "0.30")
    partial = station("NL-PARTIAL-MATCH", "other", "0.10")
    profile = PersonalizationProfile(
        enabled=True,
        connector_type_ids=(ConnectorTypeId.TYPE_2,),
        minimum_power_kw=22,
        preferred_operators=(OperatorReference(base.provider, "preferred"),),
    )
    coordinator = CurbChargeCoordinator(
        hass,
        FakeProvider(),
        52.0,
        5.0,
        500,
        10,
        5,
        True,
        personalization_profile=profile,
    )
    coordinator.async_set_updated_data(
        {full.provider_id: full, partial.provider_id: partial}
    )

    full_personalization = StatusSummarySensor(
        coordinator, full
    ).extra_state_attributes["personalization"]
    partial_personalization = StatusSummarySensor(
        coordinator, partial
    ).extra_state_attributes["personalization"]
    fallback_coordinator = CurbChargeCoordinator(
        hass,
        FakeProvider(),
        52.0,
        5.0,
        500,
        10,
        5,
        True,
        personalization_profile=profile,
    )
    fallback_coordinator.async_set_updated_data({partial.provider_id: partial})
    fallback_personalization = StatusSummarySensor(
        fallback_coordinator, partial
    ).extra_state_attributes["personalization"]
    best_fallback = BestNearbyChargerSensor(
        fallback_coordinator,
        MockConfigEntry(domain=DOMAIN, unique_id="personalized-fallback"),
    ).extra_state_attributes["personalization"]

    assert full_personalization["match_status"] == "full_match"
    assert full_personalization["matched_connector_group"] == {
        "connector_type_id": ConnectorTypeId.TYPE_2.value,
        "max_power_kw": 50,
        "available_connectors": 1,
    }
    assert full_personalization["preference_matches"] == ["preferred_operator"]
    assert partial_personalization["match_status"] == "partial_match"
    assert partial_personalization["fallback_used"] is False
    assert partial_personalization["preference_mismatches"] == ["preferred_operator"]
    assert fallback_personalization["match_status"] == "fallback"
    assert fallback_personalization["fallback_used"] is True
    assert fallback_personalization["fallback_reasons"] == [
        "preferred_operator_not_matched"
    ]
    assert best_fallback["match_status"] == "fallback"


def test_personalization_no_match_has_a_distinct_result_status(hass, sample_stations):
    station = _selection_station(
        sample_stations[0], distance=10, power=50, price="0.42"
    )
    profile = PersonalizationProfile(
        enabled=True,
        maximum_price=Decimal("0.10"),
        maximum_price_currency="EUR",
    )
    coordinator = CurbChargeCoordinator(
        hass,
        FakeProvider(),
        52.0,
        5.0,
        500,
        10,
        5,
        True,
        personalization_profile=profile,
    )
    coordinator.async_set_updated_data({station.provider_id: station})
    sensor = BestNearbyChargerSensor(
        coordinator, MockConfigEntry(domain=DOMAIN, unique_id="no-profile-match")
    )

    attributes = sensor.extra_state_attributes

    assert attributes["result_status"] == "no_personalized_match"
    assert attributes["personalization"]["match_status"] == "no_match"
    assert attributes["personalization"]["rejection_reason"] == (
        "no_personalized_match"
    )
    station_personalization = StatusSummarySensor(
        coordinator, station
    ).extra_state_attributes["personalization"]
    assert station_personalization["match_status"] == "no_match"
    assert station_personalization["rejection_reason"] == "maximum_price_exceeded"


@pytest.mark.asyncio
async def test_personalization_status_is_unavailable_after_refresh_failure(
    hass, sample_stations
):
    station = _selection_station(
        sample_stations[0], distance=10, power=50, price="0.42"
    )
    provider = FakeProvider([(station,), ChargingProviderError("offline")])
    coordinator = _coordinator(
        hass,
        station,
        provider=provider,
        personalization_profile=PersonalizationProfile(enabled=True),
    )
    sensor = BestNearbyChargerSensor(
        coordinator, MockConfigEntry(domain=DOMAIN, unique_id="personalization-failed")
    )

    await coordinator.async_refresh()
    await coordinator.async_refresh()

    assert not coordinator.last_update_success
    assert coordinator.personalization_evaluation_for(station) is None
    assert sensor.extra_state_attributes["personalization"]["match_status"] == (
        "unavailable"
    )


@pytest.mark.parametrize(
    "source",
    [
        ProviderTimestampSource.NDW_FEATURE,
        ProviderTimestampSource.BELGIUM_EVSE_STATUS,
    ],
)
def test_summary_and_best_nearby_expose_provider_age_and_source(
    hass, sample_stations, monkeypatch, source
):
    now = datetime(2025, 1, 2, 3, 6, 5, tzinfo=UTC)
    provider_updated = now - timedelta(seconds=120, milliseconds=400)
    ha_updated = now - timedelta(seconds=30)
    station = replace(
        sample_stations[0],
        last_updated=provider_updated,
        last_updated_source=source,
    )
    coordinator = _coordinator(hass, station)
    coordinator.last_successful_update = ha_updated
    monkeypatch.setattr(
        "custom_components.curbcharge.sensor.dt_util.utcnow", lambda: now
    )

    summary = StatusSummarySensor(coordinator, station).extra_state_attributes
    best = BestNearbyChargerSensor(
        coordinator, MockConfigEntry(domain=DOMAIN, unique_id="age-area")
    ).extra_state_attributes

    assert summary["last_updated"] == provider_updated.isoformat()
    assert summary["last_successful_update"] == ha_updated.isoformat()
    assert summary["provider_data_age_seconds"] == 120
    assert summary["provider_timestamp_source"] == source.value
    assert best["provider_last_updated"] == provider_updated.isoformat()
    assert best["last_updated"] == ha_updated.isoformat()
    assert best["last_successful_update"] == ha_updated.isoformat()
    assert best["provider_data_age_seconds"] == 120
    assert best["provider_timestamp_source"] == source.value


def test_best_nearby_ranking_ignores_provider_record_age(
    hass, sample_stations, monkeypatch
):
    now = datetime(2025, 1, 2, 3, 6, 5, tzinfo=UTC)
    older_cheaper = replace(
        _selection_station(sample_stations[0], distance=100, power=50, price="0.20"),
        last_updated=now - timedelta(days=30),
        last_updated_source=ProviderTimestampSource.NDW_FEATURE,
    )
    newer_costlier = replace(
        _selection_station(sample_stations[1], distance=50, power=150, price="0.40"),
        last_updated=now,
        last_updated_source=ProviderTimestampSource.NDW_FEATURE,
    )
    coordinator = _coordinator(hass, older_cheaper)
    coordinator.async_set_updated_data(
        {
            older_cheaper.provider_id: older_cheaper,
            newer_costlier.provider_id: newer_costlier,
        }
    )
    coordinator.nearby_station_ids = {
        older_cheaper.provider_id,
        newer_costlier.provider_id,
    }
    monkeypatch.setattr(
        "custom_components.curbcharge.sensor.dt_util.utcnow", lambda: now
    )
    sensor = BestNearbyChargerSensor(
        coordinator, MockConfigEntry(domain=DOMAIN, unique_id="age-ranking-area")
    )

    assert coordinator.best_station == older_cheaper
    assert sensor.native_value == older_cheaper.name
    attributes = sensor.extra_state_attributes
    assert attributes["reason"] == "lowest_price_per_kwh"
    assert attributes["best_nearby_rank"] == 1
    assert attributes["best_nearby_rank_score"] == 100
    assert attributes["best_nearby_candidate_count"] == 2
    assert attributes["provider_data_age_seconds"] == 30 * 24 * 60 * 60
    alternate_attributes = StatusSummarySensor(
        coordinator, newer_costlier
    ).extra_state_attributes
    assert alternate_attributes["best_nearby_rank"] == 2
    assert alternate_attributes["best_nearby_rank_score"] == 50
    assert alternate_attributes["best_nearby_candidate_count"] == 2


def test_best_nearby_rank_keeps_status_only_inputs_unknown(hass, sample_stations):
    status_only = replace(
        sample_stations[0],
        connectors=(),
        distance_m=100,
        availability_reported=True,
        connector_count_reported=False,
        evse_status=EVSEStatus.AVAILABLE,
    )
    coordinator = _coordinator(hass, status_only)
    attributes = StatusSummarySensor(coordinator, status_only).extra_state_attributes

    assert attributes["available_connectors"] is None
    assert attributes["max_power_kw"] is None
    assert attributes["price_per_kwh"] is None
    assert attributes["currency"] is None
    assert attributes["best_nearby_rank"] == 1
    assert attributes["best_nearby_rank_score"] == 100
    assert attributes["best_nearby_candidate_count"] == 1


def test_provider_age_is_unknown_for_missing_future_and_static_timestamps(
    hass, sample_stations, monkeypatch
):
    now = datetime(2025, 1, 2, 3, 6, 5, tzinfo=UTC)
    monkeypatch.setattr(
        "custom_components.curbcharge.sensor.dt_util.utcnow", lambda: now
    )
    stations = (
        replace(
            sample_stations[0],
            last_updated=None,
            last_updated_source=ProviderTimestampSource.NDW_FEATURE,
        ),
        replace(
            sample_stations[0],
            last_updated=now + timedelta(seconds=1),
            last_updated_source=ProviderTimestampSource.NDW_FEATURE,
        ),
        replace(
            sample_stations[0],
            last_updated=now - timedelta(hours=1),
            last_updated_source=ProviderTimestampSource.BELGIUM_STATIC_FALLBACK,
        ),
    )

    for station in stations:
        coordinator = _coordinator(hass, station)
        attributes = StatusSummarySensor(coordinator, station).extra_state_attributes
        assert attributes["provider_data_age_seconds"] is None


def test_best_nearby_result_status_distinguishes_empty_unknown_and_unavailable(
    hass, sample_stations
):
    station = sample_stations[0]
    coordinator = _coordinator(hass, station)
    sensor = BestNearbyChargerSensor(
        coordinator, MockConfigEntry(domain=DOMAIN, unique_id="status-area")
    )

    coordinator.async_set_updated_data({})
    attributes = sensor.extra_state_attributes
    assert attributes["result_status"] == "no_current_stations"
    assert attributes["provider_data_age_seconds"] is None
    assert attributes["provider_timestamp_source"] is None
    assert "latitude" not in attributes
    assert "longitude" not in attributes
    assert "address" not in attributes

    unknown = replace(station, availability_reported=False)
    coordinator.async_set_updated_data({unknown.provider_id: unknown})
    attributes = sensor.extra_state_attributes
    assert attributes["result_status"] == "unknown_availability"
    assert "latitude" not in attributes
    assert "longitude" not in attributes
    assert "address" not in attributes

    unavailable = replace(
        station,
        connectors=tuple(
            replace(connector, available_count=0) for connector in station.connectors
        ),
    )
    coordinator.async_set_updated_data({unavailable.provider_id: unavailable})
    attributes = sensor.extra_state_attributes
    assert attributes["result_status"] == "none_available"
    assert "latitude" not in attributes
    assert "longitude" not in attributes
    assert "address" not in attributes


@pytest.mark.asyncio
async def test_best_nearby_result_status_is_unavailable_on_provider_failure(
    hass, sample_stations
):
    station = sample_stations[0]
    provider = FakeProvider([(station,), ChargingProviderError("offline")])
    coordinator = CurbChargeCoordinator(hass, provider, 52.0, 5.0, 500, 10, 5, True)
    sensor = BestNearbyChargerSensor(
        coordinator, MockConfigEntry(domain=DOMAIN, unique_id="failed-area")
    )

    await coordinator.async_refresh()
    await coordinator.async_refresh()

    assert not sensor.available
    assert sensor.native_value is None
    attributes = sensor.extra_state_attributes
    assert attributes["result_status"] == "unavailable"
    assert "station_id" not in attributes
    assert "latitude" not in attributes
    assert "longitude" not in attributes
    assert "address" not in attributes


def test_selection_sensors_report_station_details_and_reasons(hass, sample_stations):
    nearest_station = _selection_station(
        sample_stations[0], distance=100, power=50, price="0.40"
    )
    fastest_cheapest_station = _selection_station(
        sample_stations[1], distance=200, power=150, price="0.20"
    )
    remote_favourite = _selection_station(
        replace(sample_stations[0], provider_id="remote-favourite"),
        distance=2_000,
        power=1_000,
        price="0.01",
    )
    provider = FakeProvider()
    coordinator = _coordinator(hass, nearest_station, provider=provider)
    coordinator.async_set_updated_data(
        {
            nearest_station.provider_id: nearest_station,
            fastest_cheapest_station.provider_id: fastest_cheapest_station,
            remote_favourite.provider_id: remote_favourite,
        }
    )
    coordinator.nearby_station_ids = {
        nearest_station.provider_id,
        fastest_cheapest_station.provider_id,
    }
    coordinator.favourite_ids = {remote_favourite.provider_id}
    coordinator.last_successful_update = datetime(2025, 1, 2, 3, 4, 5, tzinfo=UTC)
    entry = MockConfigEntry(domain=DOMAIN, unique_id="selector-area")
    sensors = (
        (
            NearestAvailableChargerSensor(coordinator, entry),
            nearest_station,
            "shortest_distance",
            "nearest_available_charger",
            2,
            50.0,
        ),
        (
            CheapestAvailableChargerSensor(coordinator, entry),
            fastest_cheapest_station,
            "lowest_price_per_kwh",
            "cheapest_available_charger",
            1,
            100.0,
        ),
        (
            FastestAvailableChargerSensor(coordinator, entry),
            fastest_cheapest_station,
            "highest_maximum_power",
            "fastest_available_charger",
            1,
            100.0,
        ),
    )

    for sensor, station, reason, suffix, rank, score in sensors:
        assert sensor.native_value == station.name
        assert sensor.unique_id == f"{entry.entry_id}_{suffix}"
        assert sensor.extra_state_attributes == {
            "reason": reason,
            "result_status": "selected",
            "last_updated": "2025-01-02T03:04:05+00:00",
            "last_successful_update": "2025-01-02T03:04:05+00:00",
            "best_nearby_rank": rank,
            "best_nearby_rank_score": score,
            "best_nearby_candidate_count": 2,
            "is_favorite": station.provider_id in coordinator.favourite_ids,
            "station_id": station.provider_id,
            "provider_station_id": station.provider_id,
            "provider": station.provider,
            "country_code": station.country_code,
            "name": station.name,
            "station_name": station.name,
            "operator": station.operator,
            "address": station.address,
            "distance_m": station.distance_m,
            "available_connectors": 1,
            "total_connectors": 1,
            "max_power_kw": station.max_power_kw,
            "price_per_kwh": float(station.tariff.price_per_kwh),
            "currency": "EUR",
            "session_fee": None,
            "price_per_minute": None,
            "tariff_status": "available",
            "provider_last_updated": station.last_updated.isoformat(),
            "latitude": station.latitude,
            "longitude": station.longitude,
        }

    assert provider.station_calls == []


def test_top_nearby_sensor_returns_bounded_backend_ranked_payload(
    hass, sample_stations
):
    base = sample_stations[0]
    stations = []
    for index in range(7):
        station = _selection_station(
            base,
            distance=50 + index * 50,
            power=10 + index,
            price=f"0.{20 - index:02d}",
        )
        stations.append(
            replace(
                station,
                provider_id=f"top-{index}",
                name=f"Station {index}",
                location=(
                    replace(station.location, provider_id=f"location-{index}")
                    if station.location is not None
                    else None
                ),
            )
        )
    stale = replace(
        _selection_station(base, distance=10, power=500, price="0.01"),
        provider_id="stale-top",
        name="Stale",
        is_stale=True,
    )
    provider = FakeProvider()
    coordinator = _coordinator(hass, stations[0], max_stations=1, provider=provider)
    coordinator.async_set_updated_data(
        {station.provider_id: station for station in (*stations, stale)}
    )
    entry = MockConfigEntry(domain=DOMAIN, unique_id="top-area")
    sensor = TopNearbyChargersSensor(coordinator, entry)
    reloaded_sensor = TopNearbyChargersSensor(coordinator, entry)

    assert sensor.native_value == 5
    assert sensor.unique_id == f"{entry.entry_id}_top_nearby_chargers"
    assert reloaded_sensor.unique_id == sensor.unique_id
    assert sensor.device_info is None
    attributes = sensor.extra_state_attributes
    recommendations = attributes["recommendations"]
    assert attributes["result_status"] == "selected"
    assert attributes["best_nearby_candidate_count"] == 7
    assert len(recommendations) == 5
    assert [item["name"] for item in recommendations] == [
        "Station 6",
        "Station 5",
        "Station 4",
        "Station 3",
        "Station 2",
    ]
    assert [item["rank"] for item in recommendations] == [1, 2, 3, 4, 5]
    assert [item["score"] for item in recommendations] == pytest.approx(
        [100, 600 / 7, 500 / 7, 400 / 7, 300 / 7]
    )
    assert all("personalized_rank" not in item for item in recommendations)
    assert all("personalized_score" not in item for item in recommendations)
    assert recommendations[0]["reason"] == "best_nearby_rank"
    assert recommendations[0]["ranking_reason"] == attributes["reason"]
    assert recommendations[0]["score_components"] == {
        "price_per_kwh": 0.14,
        "currency": "EUR",
        "distance_m": 350,
        "available_connectors": 1,
        "max_power_kw": 16,
    }
    assert "Stale" not in [item["name"] for item in recommendations]
    assert provider.station_calls == []


def test_top_nearby_sensor_uses_personalized_order_and_keeps_objective_scores(
    hass, sample_stations
):
    base = sample_stations[0]
    nonpreferred = replace(
        _selection_station(base, distance=10, power=50, price="0.10"),
        provider_id="NL-NONPREFERRED",
        name="Nonpreferred",
        operator_id="other",
    )
    preferred_cheaper = replace(
        _selection_station(base, distance=100, power=50, price="0.30"),
        provider_id="NL-PREFERRED-CHEAPER",
        name="Preferred cheaper",
        operator_id="preferred-a",
    )
    preferred_farther = replace(
        _selection_station(base, distance=200, power=50, price="0.40"),
        provider_id="NL-PREFERRED-FARTHER",
        name="Preferred farther",
        operator_id="preferred-b",
    )
    profile = PersonalizationProfile(
        enabled=True,
        preferred_operators=(
            OperatorReference(base.provider, "preferred-a"),
            OperatorReference(base.provider, "preferred-b"),
        ),
    )
    coordinator = CurbChargeCoordinator(
        hass,
        FakeProvider(),
        52.0,
        5.0,
        500,
        10,
        5,
        True,
        personalization_profile=profile,
    )
    coordinator.async_set_updated_data(
        {
            station.provider_id: station
            for station in (nonpreferred, preferred_cheaper, preferred_farther)
        }
    )
    sensor = TopNearbyChargersSensor(
        coordinator, MockConfigEntry(domain=DOMAIN, unique_id="personalized-top")
    )

    recommendations = sensor.extra_state_attributes["recommendations"]

    assert [item["name"] for item in recommendations] == [
        "Preferred cheaper",
        "Preferred farther",
    ]
    assert [item["rank"] for item in recommendations] == [2, 3]
    assert [item["score"] for item in recommendations] == pytest.approx(
        [200 / 3, 100 / 3]
    )
    assert [item["personalized_rank"] for item in recommendations] == [1, 2]
    assert [item["personalized_score"] for item in recommendations] == [100, 50]
    assert recommendations[0]["personalization"]["match_status"] == "full_match"
    assert recommendations[0]["personalization"]["preset"] == "balanced"
    assert recommendations[0]["personalization"]["preference_matches"] == [
        "preferred_operator"
    ]


def test_top_nearby_sensor_distinguishes_empty_unknown_and_none_available(
    hass, sample_stations
):
    station = sample_stations[0]
    coordinator = _coordinator(hass, station)
    sensor = TopNearbyChargersSensor(
        coordinator, MockConfigEntry(domain=DOMAIN, unique_id="top-status-area")
    )

    coordinator.async_set_updated_data({})
    assert sensor.native_value == 0
    assert sensor.extra_state_attributes["result_status"] == "no_current_stations"
    assert sensor.extra_state_attributes["recommendations"] == []

    unknown = replace(station, availability_reported=False)
    coordinator.async_set_updated_data({unknown.provider_id: unknown})
    assert sensor.native_value == 0
    assert sensor.extra_state_attributes["result_status"] == "unknown_availability"
    assert sensor.extra_state_attributes["recommendations"] == []

    unavailable = replace(
        station,
        connectors=tuple(
            replace(connector, available_count=0) for connector in station.connectors
        ),
    )
    coordinator.async_set_updated_data({unavailable.provider_id: unavailable})
    assert sensor.native_value == 0
    assert sensor.extra_state_attributes["result_status"] == "none_available"
    assert sensor.extra_state_attributes["recommendations"] == []


@pytest.mark.asyncio
async def test_top_nearby_sensor_does_not_publish_old_results_after_failure(
    hass, sample_stations
):
    station = sample_stations[0]
    provider = FakeProvider([(station,), ChargingProviderError("offline")])
    coordinator = CurbChargeCoordinator(hass, provider, 52.0, 5.0, 500, 10, 5, True)
    sensor = TopNearbyChargersSensor(
        coordinator, MockConfigEntry(domain=DOMAIN, unique_id="top-failed-area")
    )

    await coordinator.async_refresh()
    assert sensor.native_value == 1

    await coordinator.async_refresh()

    assert not coordinator.last_update_success
    assert sensor.native_value is None
    assert sensor.extra_state_attributes["result_status"] == "unavailable"
    assert sensor.extra_state_attributes["recommendations"] is None
    assert len(provider.station_calls) == 2
    assert all(call[:3] == (52.0, 5.0, 500) for call in provider.station_calls)


def test_nearest_sensor_reports_reason_when_distance_is_unknown(hass, sample_stations):
    station = _selection_station(
        sample_stations[0], distance=None, power=50, price="0.40"
    )
    coordinator = _coordinator(hass, station)
    coordinator.nearby_station_ids = {station.provider_id}
    coordinator.async_set_updated_data(coordinator.data or {})
    sensor = NearestAvailableChargerSensor(
        coordinator,
        MockConfigEntry(domain=DOMAIN, unique_id="unknown-distance-area"),
    )

    assert sensor.native_value is None
    assert sensor.extra_state_attributes["reason"] == "no_known_distance"
    assert sensor.extra_state_attributes["result_status"] == "no_known_distance"


def test_alternative_selection_statuses_cover_unknown_and_missing_values(
    hass, sample_stations
):
    station = sample_stations[0]
    coordinator = _coordinator(hass, station)
    nearest = NearestAvailableChargerSensor(
        coordinator, MockConfigEntry(domain=DOMAIN, unique_id="status-nearest")
    )

    unknown = replace(station, availability_reported=False)
    coordinator.async_set_updated_data({unknown.provider_id: unknown})
    assert nearest.extra_state_attributes["result_status"] == "unknown_availability"

    unavailable = replace(
        station,
        connectors=tuple(
            replace(connector, available_count=0) for connector in station.connectors
        ),
    )
    coordinator.async_set_updated_data({unavailable.provider_id: unavailable})
    assert nearest.extra_state_attributes["result_status"] == "none_available"

    no_price = replace(
        _selection_station(station, distance=100, power=50, price="0.2"), tariff=None
    )
    coordinator.async_set_updated_data({no_price.provider_id: no_price})
    cheapest = CheapestAvailableChargerSensor(
        coordinator, MockConfigEntry(domain=DOMAIN, unique_id="status-cheapest")
    )
    assert cheapest.extra_state_attributes["result_status"] == "no_comparable_price"

    no_power = _selection_station(station, distance=100, power=0, price="0.2")
    coordinator.async_set_updated_data({no_power.provider_id: no_power})
    fastest = FastestAvailableChargerSensor(
        coordinator, MockConfigEntry(domain=DOMAIN, unique_id="status-fastest")
    )
    assert fastest.extra_state_attributes["result_status"] == "no_positive_power"


def test_selection_sensors_expose_reason_and_timestamp_without_results(
    hass, sample_stations
):
    provider = FakeProvider()
    coordinator = _coordinator(hass, sample_stations[0], provider=provider)
    coordinator.async_set_updated_data({})
    coordinator.last_successful_update = datetime(2025, 1, 2, 3, 4, 5, tzinfo=UTC)
    entry = MockConfigEntry(domain=DOMAIN, unique_id="empty-selector-area")
    sensors = (
        NearestAvailableChargerSensor(coordinator, entry),
        CheapestAvailableChargerSensor(coordinator, entry),
        FastestAvailableChargerSensor(coordinator, entry),
    )

    for sensor in sensors:
        assert sensor.native_value is None
        assert sensor.extra_state_attributes == {
            "reason": "no_available_station",
            "result_status": "no_current_stations",
            "last_updated": "2025-01-02T03:04:05+00:00",
            "last_successful_update": "2025-01-02T03:04:05+00:00",
            "best_nearby_rank": None,
            "best_nearby_rank_score": None,
            "best_nearby_candidate_count": 0,
        }

    assert provider.station_calls == []


@pytest.mark.asyncio
async def test_selection_sensor_does_not_publish_old_result_after_refresh_failure(
    hass, sample_stations
):
    station = _selection_station(
        sample_stations[0], distance=100, power=50, price="0.20"
    )
    provider = FakeProvider([(station,), ChargingProviderError("offline")])
    coordinator = _coordinator(hass, station, provider=provider)
    sensor = NearestAvailableChargerSensor(
        coordinator,
        MockConfigEntry(domain=DOMAIN, unique_id="failed-selector-area"),
    )

    await coordinator.async_refresh()
    assert sensor.native_value == station.name

    await coordinator.async_refresh()

    assert not coordinator.last_update_success
    assert coordinator.data[station.provider_id] == station
    assert sensor.native_value is None
    attributes = sensor.extra_state_attributes
    assert attributes["reason"] == "unavailable"
    assert attributes["result_status"] == "unavailable"
    assert attributes["best_nearby_rank"] is None
    assert attributes["best_nearby_rank_score"] is None
    assert attributes["best_nearby_candidate_count"] is None
    assert "station_id" not in attributes


def test_selection_sensors_handle_uninitialized_coordinator(hass):
    provider = FakeProvider()
    coordinator = CurbChargeCoordinator(hass, provider, 52.0, 5.0, 500, 10, 5, True)
    entry = MockConfigEntry(domain=DOMAIN, unique_id="uninitialized-selector-area")
    sensors = (
        NearestAvailableChargerSensor(coordinator, entry),
        CheapestAvailableChargerSensor(coordinator, entry),
        FastestAvailableChargerSensor(coordinator, entry),
    )

    for sensor in sensors:
        assert sensor.native_value is None
        assert sensor.extra_state_attributes == {
            "reason": "unavailable",
            "result_status": "unavailable",
            "last_updated": None,
            "last_successful_update": None,
            "best_nearby_rank": None,
            "best_nearby_rank_score": None,
            "best_nearby_candidate_count": None,
        }

    assert provider.station_calls == []


def test_cheapest_sensor_reports_mixed_currency_no_result(hass, sample_stations):
    euro_station = _selection_station(
        sample_stations[0], distance=100, power=50, price="0.20"
    )
    dollar_station = replace(
        _selection_station(sample_stations[1], distance=200, power=150, price="0.10"),
        tariff=ChargingTariff("USD", Decimal("0.10"), None, None, None, "test"),
    )
    provider = FakeProvider()
    coordinator = _coordinator(hass, euro_station, provider=provider)
    coordinator.async_set_updated_data(
        {
            euro_station.provider_id: euro_station,
            dollar_station.provider_id: dollar_station,
        }
    )
    coordinator.last_successful_update = datetime(2025, 1, 2, 3, 4, 5, tzinfo=UTC)
    sensor = CheapestAvailableChargerSensor(
        coordinator,
        MockConfigEntry(domain=DOMAIN, unique_id="mixed-currency-area"),
    )

    assert sensor.native_value is None
    assert sensor.extra_state_attributes == {
        "reason": "mixed_currencies",
        "result_status": "no_comparable_price",
        "last_updated": "2025-01-02T03:04:05+00:00",
        "last_successful_update": "2025-01-02T03:04:05+00:00",
        "best_nearby_rank": None,
        "best_nearby_rank_score": None,
        "best_nearby_candidate_count": 2,
    }
    assert provider.station_calls == []


def test_status_summary_exposes_favourite_per_config_entry(hass, sample_stations):
    station = sample_stations[0]
    favourite_coordinator = _coordinator(
        hass, station, favourites=(_favourite_reference(station),)
    )
    regular_coordinator = _coordinator(hass, station)

    assert StatusSummarySensor(favourite_coordinator, station).extra_state_attributes[
        "is_favorite"
    ]
    assert not StatusSummarySensor(regular_coordinator, station).extra_state_attributes[
        "is_favorite"
    ]

    favourite_entry = MockConfigEntry(
        domain=DOMAIN, entry_id="favorite-entry-one", unique_id="favorite-area-one"
    )
    regular_entry = MockConfigEntry(
        domain=DOMAIN, entry_id="favorite-entry-two", unique_id="favorite-area-two"
    )
    favourite_sensor = FavoriteStatusSensor(
        favourite_coordinator, station, favourite_entry
    )
    regular_sensor = FavoriteStatusSensor(regular_coordinator, station, regular_entry)
    favourite_summary = FavoriteSummarySensor(favourite_coordinator, favourite_entry)
    regular_summary = FavoriteSummarySensor(regular_coordinator, regular_entry)
    assert favourite_sensor.extra_state_attributes["is_favorite"]
    assert not regular_sensor.extra_state_attributes["is_favorite"]
    assert favourite_sensor.unique_id != regular_sensor.unique_id
    assert favourite_summary.unique_id != regular_summary.unique_id
    assert favourite_sensor.device_info["identifiers"] == {
        station_device_identifier(station.provider, station.provider_id)
    }
    assert (
        regular_sensor.device_info["identifiers"]
        == favourite_sensor.device_info["identifiers"]
    )

    other_provider_station = replace(station, provider=PROVIDER_ECO_MOVEMENT_BE)
    other_provider = FakeProvider()
    other_provider.provider_id = PROVIDER_ECO_MOVEMENT_BE
    other_coordinator = _coordinator(
        hass,
        other_provider_station,
        provider=other_provider,
        favourites=(_favourite_reference(other_provider_station),),
    )
    other_sensor = FavoriteStatusSensor(
        other_coordinator, other_provider_station, favourite_entry
    )
    assert other_sensor.unique_id != favourite_sensor.unique_id
    assert (
        other_sensor.device_info["identifiers"]
        != favourite_sensor.device_info["identifiers"]
    )


def test_favorite_status_requires_known_connector_counts(hass, sample_stations):
    station = sample_stations[0]
    entry = MockConfigEntry(domain=DOMAIN, unique_id="favorite-status")
    favourite = _favourite_reference(station)

    available_sensor = FavoriteStatusSensor(
        _coordinator(hass, station, favourites=(favourite,)), station, entry
    )
    assert available_sensor.native_value == "available"
    attributes = available_sensor.extra_state_attributes
    assert attributes["available_connectors"] == station.available_connectors
    assert attributes["total_connectors"] == station.total_connectors
    assert attributes["max_power_kw"] == station.max_power_kw
    assert "price_per_kwh" in attributes
    assert "currency" in attributes
    assert attributes["provider_update_success"] is True
    assert attributes["is_stale"] is False

    zero_station = replace(
        station,
        provider_id="known-zero",
        availability_reported=True,
        connector_count_reported=True,
        connectors=tuple(
            replace(connector, available_count=0) for connector in station.connectors
        ),
    )
    zero_sensor = FavoriteStatusSensor(
        _coordinator(
            hass,
            zero_station,
            favourites=(_favourite_reference(zero_station),),
        ),
        zero_station,
        entry,
    )
    assert zero_sensor.native_value == "none_available"

    unknown_station = replace(
        station, provider_id="unknown-availability", availability_reported=False
    )
    unknown_sensor = FavoriteStatusSensor(
        _coordinator(
            hass,
            unknown_station,
            favourites=(_favourite_reference(unknown_station),),
        ),
        unknown_station,
        entry,
    )
    assert unknown_sensor.native_value == "unknown"

    stale_station = replace(station, is_stale=True)
    stale_sensor = FavoriteStatusSensor(
        _coordinator(
            hass, stale_station, favourites=(_favourite_reference(stale_station),)
        ),
        stale_station,
        entry,
    )
    assert not stale_sensor.available
    assert stale_sensor.extra_state_attributes["is_stale"] is True

    no_data_coordinator = _coordinator(hass, station, favourites=(favourite,))
    no_data_coordinator.async_set_updated_data({})
    no_data_sensor = FavoriteStatusSensor(no_data_coordinator, station, entry)
    assert no_data_sensor.native_value == "unknown"
    assert no_data_sensor.extra_state_attributes["available_connectors"] is None


@pytest.mark.asyncio
async def test_favorite_status_setup_requires_an_active_platform(
    hass, monkeypatch, sample_stations
):
    monkeypatch.setattr(
        "custom_components.curbcharge.sensor.async_get_current_platform",
        lambda: None,
    )
    coordinator = _coordinator(hass, sample_stations[0])

    with pytest.raises(RuntimeError, match="require an active platform"):
        await async_setup_dynamic_favorite_status_sensors(
            hass,
            MockConfigEntry(domain=DOMAIN, unique_id="favorite-no-platform"),
            coordinator,
            lambda _entities: None,
        )


@pytest.mark.asyncio
async def test_favorite_status_distinguishes_provider_failure(hass, sample_stations):
    station = sample_stations[0]
    snapshots = [(station,), ChargingProviderError("offline"), (station,)]
    provider = FakeProvider(snapshots)
    coordinator = _coordinator(
        hass, station, provider=provider, favourites=(_favourite_reference(station),)
    )
    sensor = FavoriteStatusSensor(
        coordinator,
        station,
        MockConfigEntry(domain=DOMAIN, unique_id="failed-favorite-status"),
    )

    await coordinator.async_refresh()
    await coordinator.async_refresh()

    assert not sensor.available
    attributes = sensor.extra_state_attributes
    assert attributes["provider_update_success"] is False
    assert attributes["is_stale"] is False

    await coordinator.async_refresh()

    assert sensor.available
    assert sensor.extra_state_attributes["provider_update_success"] is True


def test_favorite_summary_counts_and_recommends_fresh_available_favorites(
    hass, sample_stations
):
    nearest_eur = _selection_station(
        sample_stations[0], distance=100, power=50, price="0.40"
    )
    highest_power_usd = replace(
        _selection_station(sample_stations[1], distance=200, power=150, price="0.30"),
        provider_id="available-usd",
        tariff=ChargingTariff("USD", Decimal("0.30"), None, None, None, "test"),
    )
    known_zero = replace(
        sample_stations[0],
        provider_id="known-zero",
        availability_reported=True,
        connector_count_reported=True,
        connectors=tuple(
            replace(connector, available_count=0)
            for connector in sample_stations[0].connectors
        ),
    )
    unknown = replace(
        sample_stations[0],
        provider_id="unknown-availability",
        availability_reported=False,
    )
    stale = replace(sample_stations[1], provider_id="stale-favorite", is_stale=True)
    missing_id = "missing-favorite"
    stations = (nearest_eur, highest_power_usd, known_zero, unknown, stale)
    favourites = tuple(_favourite_reference(station) for station in stations) + (
        FavouriteStationReference(
            provider=nearest_eur.provider,
            provider_id=missing_id,
            name=missing_id,
            latitude=nearest_eur.latitude,
            longitude=nearest_eur.longitude,
        ),
    )
    coordinator = _coordinator(hass, nearest_eur, favourites=favourites)
    coordinator.async_set_updated_data(
        {station.provider_id: station for station in stations}
    )
    coordinator._missing_refreshes.update(  # noqa: SLF001
        {
            stale.provider_id: MISSING_STATION_REFRESHES,
            missing_id: MISSING_STATION_REFRESHES,
        }
    )
    coordinator.last_successful_update = datetime(2025, 1, 2, 3, 4, 5, tzinfo=UTC)
    summary = FavoriteSummarySensor(
        coordinator,
        MockConfigEntry(
            domain=DOMAIN, entry_id="favorite-summary-entry", unique_id="favorite-area"
        ),
    )

    assert summary.native_value == 6
    attributes = summary.extra_state_attributes
    assert attributes["configured_count"] == 6
    assert attributes["discovered_count"] == 4
    assert attributes["known_count"] == 3
    assert attributes["available_count"] == 2
    assert attributes["unknown_count"] == 1
    assert attributes["stale_count"] == 2
    assert attributes["missing_count"] == 2
    assert attributes["last_successful_update"] == "2025-01-02T03:04:05+00:00"
    assert attributes["cheapest_available_favorite"]["reason"] == "mixed_currencies"
    assert attributes["nearest_available_favorite"]["station_id"] == (
        nearest_eur.provider_id
    )
    assert attributes["highest_power_available_favorite"]["station_id"] == (
        highest_power_usd.provider_id
    )


def test_operator_insights_exposes_bounded_provider_scoped_snapshot(
    hass, sample_stations
):
    template = sample_stations[0]
    first = replace(
        template,
        provider_id="NL-OPERATOR-1",
        operator=" Example   CPO ",
        distance_m=100,
        tariff=ChargingTariff(
            "EUR",
            Decimal("0.20"),
            None,
            None,
            None,
            "test",
            status=TariffStatus.AVAILABLE,
        ),
        tariff_status=TariffStatus.AVAILABLE,
    )
    second = replace(
        template,
        provider_id="NL-OPERATOR-2",
        operator="example cpo",
        distance_m=100,
        tariff=ChargingTariff(
            "USD",
            Decimal("0.30"),
            None,
            None,
            None,
            "test",
            status=TariffStatus.AVAILABLE,
        ),
        tariff_status=TariffStatus.AVAILABLE,
    )
    belgian = replace(
        template,
        provider_id="BE-OPERATOR",
        provider=PROVIDER_ECO_MOVEMENT_BE,
        provider_name="Eco-Movement Belgium",
        country_code="BE",
        operator="Example CPO",
        distance_m=100,
    )
    other_operators = tuple(
        replace(
            template,
            provider_id=f"NL-OPERATOR-{index + 10}",
            operator=f"Operator {index:02}",
            distance_m=100,
        )
        for index in range(10)
    )
    unattributed = replace(
        template, provider_id="NL-UNATTRIBUTED", operator=None, distance_m=100
    )
    stations = (first, second, belgian, *other_operators, unattributed)
    coordinator = _coordinator(hass, first, max_stations=50)
    coordinator.async_set_updated_data(
        {station.provider_id: station for station in stations}
    )
    entry = MockConfigEntry(
        domain=DOMAIN, entry_id="operator-insights-entry", unique_id="operator-area"
    )
    sensor = OperatorInsightsSensor(coordinator, entry)

    assert sensor.native_value == 12
    assert sensor.unique_id == f"{entry.entry_id}_operator_insights"
    assert sensor.state_class is SensorStateClass.MEASUREMENT
    assert sensor.native_unit_of_measurement is None
    assert sensor.device_class is None
    assert sensor.entity_registry_enabled_default is True
    attributes = sensor.extra_state_attributes
    assert attributes["total_operator_group_count"] == 12
    assert attributes["displayed_operator_group_count"] == MAX_OPERATOR_SUMMARIES
    assert attributes["operator_list_truncated"] is True
    assert attributes["unattributed_station_count"] == 1
    assert len(attributes["operators"]) == MAX_OPERATOR_SUMMARIES

    operators = attributes["operators"]
    assert operators[0]["provider"] == first.provider
    assert operators[0]["station_count"] == 2
    assert " ".join(operators[0]["operator"].split()).casefold() == "example cpo"
    assert operators[0]["currency_status"] == "mixed_currencies"
    assert operators[0]["minimum_price_per_kwh"] is None
    assert operators[0]["average_price_per_kwh"] is None
    assert any(
        row["provider"] == belgian.provider and row["station_count"] == 1
        for row in operators
    )
    order_keys = [
        (
            -row["station_count"],
            row["provider"],
            " ".join(row["operator"].split()).casefold(),
        )
        for row in operators
    ]
    assert order_keys == sorted(order_keys)
    for row in operators:
        assert (
            not {
                "station_id",
                "provider_station_id",
                "address",
                "latitude",
                "longitude",
            }
            & row.keys()
        )

    unique_id = sensor.unique_id
    coordinator.async_set_updated_data({first.provider_id: first})
    assert sensor.unique_id == unique_id
    assert sensor.native_value == 1


def test_operator_insights_is_unknown_before_first_snapshot(hass):
    coordinator = CurbChargeCoordinator(
        hass, FakeProvider(), 52.0, 5.0, 500, 10, 5, True
    )
    sensor = OperatorInsightsSensor(
        coordinator,
        MockConfigEntry(domain=DOMAIN, unique_id="uninitialized-operator-area"),
    )

    assert sensor.native_value is None
    attributes = sensor.extra_state_attributes
    assert attributes["total_operator_group_count"] is None
    assert attributes["displayed_operator_group_count"] is None
    assert attributes["operator_list_truncated"] is None
    assert attributes["operators"] is None


@pytest.mark.asyncio
async def test_favorite_summary_reports_unavailable_during_provider_failure(
    hass, sample_stations
):
    station = sample_stations[0]
    provider = FakeProvider([(station,), ChargingProviderError("offline")])
    coordinator = _coordinator(
        hass, station, provider=provider, favourites=(_favourite_reference(station),)
    )
    summary = FavoriteSummarySensor(
        coordinator, MockConfigEntry(domain=DOMAIN, unique_id="failed-summary")
    )

    await coordinator.async_refresh()
    await coordinator.async_refresh()

    assert not summary.available
    attributes = summary.extra_state_attributes
    assert attributes["configured_count"] == 1
    assert attributes["provider_update_success"] is False
    assert attributes["discovered_count"] is None
    assert attributes["cheapest_available_favorite"]["reason"] == "unavailable"


def test_nearby_aggregates_and_best_exclude_remote_favourites(hass, sample_stations):
    normal = replace(sample_stations[0], provider_id="normal-available", distance_m=100)
    nearby_favourite = replace(
        sample_stations[0], provider_id="nearby-favourite", distance_m=400
    )
    remote_favourite = replace(
        sample_stations[0],
        provider_id="remote-favourite",
        distance_m=2_000,
        tariff=ChargingTariff("EUR", Decimal("0.01"), None, None, None, "provider"),
    )
    favourites = (
        _favourite_reference(nearby_favourite),
        _favourite_reference(remote_favourite),
    )
    coordinator = _coordinator(hass, normal, max_stations=1, favourites=favourites)
    coordinator.async_set_updated_data(
        {
            normal.provider_id: normal,
            nearby_favourite.provider_id: nearby_favourite,
            remote_favourite.provider_id: remote_favourite,
        }
    )
    coordinator.nearby_station_ids = {normal.provider_id}

    area_entry = MockConfigEntry(domain=DOMAIN, unique_id="favorite-area")
    units = NearbyChargingUnitsSensor(coordinator, area_entry)
    available = NearbyAvailableConnectorsSensor(coordinator, area_entry)
    best = BestNearbyChargerSensor(coordinator, area_entry)

    assert units.native_value == 2
    assert available.native_value == 4
    assert best.native_value == normal.name


def test_entities_are_unavailable_without_current_station_data(hass, sample_stations):
    station = sample_stations[0]
    stale_coordinator = _coordinator(hass, replace(station, is_stale=True))
    assert not AvailableConnectorsSensor(stale_coordinator, station).available
    assert not AvailabilityPercentageSensor(stale_coordinator, station).available

    coordinator = _coordinator(hass, station)
    connector_sensor = AvailableConnectorsSensor(coordinator, station)
    percentage_sensor = AvailabilityPercentageSensor(coordinator, station)
    assert connector_sensor.available

    coordinator.async_set_updated_data({})
    assert not connector_sensor.available
    assert not percentage_sensor.available
    assert percentage_sensor.native_value is None
    assert StatusSummarySensor(coordinator, station).native_value == "unknown"
    assert StatusSummarySensor(coordinator, station).extra_state_attributes == {
        "provider_station_id": station.provider_id,
        "provider_data_age_seconds": None,
        "provider_timestamp_source": None,
        "best_nearby_rank": None,
        "best_nearby_rank_score": None,
        "best_nearby_candidate_count": 0,
    }

    entry = MockConfigEntry(domain=DOMAIN, unique_id="hashed-area")
    best_sensor = BestNearbyChargerSensor(coordinator, entry)
    assert best_sensor.native_value is None
    assert best_sensor.extra_state_attributes["reason"] == "no_available_station"
