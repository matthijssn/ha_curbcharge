"""Tests for documented native CurbCharge dashboards and automations."""

from datetime import timedelta
from pathlib import Path

import pytest
import yaml
from homeassistant.components.automation.config import AUTOMATION_BLUEPRINT_SCHEMA
from homeassistant.components.blueprint import Blueprint, BlueprintInputs
from homeassistant.core import CoreState, State
from homeassistant.helpers.template import Template
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.util import yaml as yaml_util
from pytest_homeassistant_custom_component.common import (
    async_fire_time_changed,
    async_mock_service,
    mock_restore_cache,
)

REPOSITORY_ROOT = Path(__file__).parent.parent
README_PATH = REPOSITORY_ROOT / "README.md"
GUIDE_PATH = REPOSITORY_ROOT / "docs" / "dashboards-and-automations.md"
DASHBOARD_PATH = REPOSITORY_ROOT / "examples" / "curbcharge-dashboard.yaml"
MAP_PATH = REPOSITORY_ROOT / "examples" / "curbcharge-map.yaml"
NAVIGATION_PATH = REPOSITORY_ROOT / "examples" / "curbcharge-navigation.yaml"


def _yaml_block_containing(text, marker):
    marker_index = text.index(marker)
    block_start = text.rfind("```yaml\n", 0, marker_index)
    assert block_start >= 0
    content_start = block_start + len("```yaml\n")
    block_end = text.index("\n```", marker_index)
    return yaml.safe_load(text[content_start:block_end])


def test_documented_dashboard_examples_parse_and_link_to_canonical_files():
    readme = README_PATH.read_text(encoding="utf-8")
    guide = GUIDE_PATH.read_text(encoding="utf-8")
    lovelace_section = guide.split("## Lovelace card", 1)[1].split(
        "## Use cases and automations", 1
    )[0]
    assert all(
        f"]({path})" in readme
        for path in (
            "docs/usage.md",
            "docs/dashboards-and-automations.md",
            "docs/development.md",
        )
    )
    dashboard = yaml.safe_load(DASHBOARD_PATH.read_text(encoding="utf-8"))
    map_example = yaml.safe_load(MAP_PATH.read_text(encoding="utf-8"))
    navigation_example = yaml.safe_load(NAVIGATION_PATH.read_text(encoding="utf-8"))
    assert "](../examples/curbcharge-dashboard.yaml)" in lovelace_section
    assert "](../examples/curbcharge-map.yaml)" in lovelace_section
    assert "](../examples/curbcharge-navigation.yaml)" in lovelace_section
    assert all(
        isinstance(example, dict)
        for example in (dashboard, map_example, navigation_example)
    )

    cards = dashboard["views"][0]["cards"]
    assert {card["type"] for card in cards} == {"markdown", "entities"}

    entities_cards = [card for card in cards if card["type"] == "entities"]
    recommendation_rows = entities_cards[0]["entities"]
    displayed_attributes = {
        row["attribute"]
        for row in recommendation_rows
        if row.get("type") == "attribute"
    }
    assert displayed_attributes >= {
        "result_status",
        "best_nearby_rank",
        "best_nearby_rank_score",
        "best_nearby_candidate_count",
        "is_favorite",
        "address",
        "available_connectors",
        "total_connectors",
        "distance_m",
        "max_power_kw",
        "price_per_kwh",
        "currency",
        "provider_last_updated",
        "last_successful_update",
    }

    aggregate_entities = {row["entity"] for row in entities_cards[1]["entities"]}
    assert aggregate_entities >= {
        "sensor.your_nearby_charging_units",
        "sensor.your_nearby_available_connectors",
        "sensor.your_nearby_availability_percentage",
    }

    favorite_rows = entities_cards[2]["entities"]
    assert {row.get("entity") for row in favorite_rows} >= {
        "sensor.your_favorite_summary",
        "sensor.your_favorite_status",
    }
    favorite_attributes = {
        row["attribute"] for row in favorite_rows if row.get("type") == "attribute"
    }
    assert favorite_attributes >= {
        "configured_count",
        "discovered_count",
        "available_count",
        "unknown_count",
        "stale_count",
        "missing_count",
        "available_connectors",
        "price_per_kwh",
        "currency",
        "is_stale",
    }

    favorite_guide = guide.split("### Favorite services and automations", 1)[1].split(
        "### Availability notifications", 1
    )[0]
    assert "curbcharge.add_favorite" in favorite_guide
    assert "curbcharge.remove_favorite" in favorite_guide
    assert "notify.notify" in favorite_guide
    assert "provider_update_success" in favorite_guide
    assert "missing_refresh_count" in favorite_guide

    map_entities = {row["entity"] for row in map_example["entities"]}
    assert map_entities >= {
        "sensor.your_best_nearby_charger",
        "sensor.your_station_status_summary",
    }
    assert all(entity.startswith("sensor.") for entity in map_entities)

    navigation_template = navigation_example["content"]
    assert "state_attr(source_entity, 'latitude')" in navigation_template
    assert "state_attr(source_entity, 'longitude')" in navigation_template
    assert "origin=" not in navigation_template
    assert "source=" not in navigation_template

    native_section, optional_section = lovelace_section.split(
        "### Optional: dynamic station list with Auto-Entities", 1
    )
    assert "custom:auto-entities" not in native_section
    assert "custom:auto-entities" in optional_section


@pytest.mark.parametrize(
    "state", ["complete", "incomplete", "mixed_currencies", "unavailable", "disabled"]
)
def test_stop_cost_card_never_claims_cheapest_from_incomplete_results(hass, state):
    config = _yaml_block_containing(
        GUIDE_PATH.read_text(encoding="utf-8"), "title: Favorite stop costs"
    )
    hass.states.async_set(
        "sensor.your_favorite_stop_costs",
        state,
        {
            "favorites": [
                {
                    "name": "Synthetic favorite",
                    "status": "incomplete" if state == "incomplete" else "complete",
                    "total": None if state == "incomplete" else 12.5,
                    "currency": "EUR",
                    "reason": "unknown_components" if state == "incomplete" else None,
                }
            ],
            "cheapest_total": 12.5,
            "currency": "EUR",
        },
    )
    rendered = Template(config["content"], hass).async_render()
    assert ("Cheapest estimate:" in rendered) == (state == "complete")
    if state == "incomplete":
        assert "incomplete (unknown_components)" in rendered
        assert "12.5" not in rendered
    if state in ("unavailable", "disabled"):
        assert "Synthetic favorite" not in rendered


def test_documented_departure_reminder_handles_no_available_favorites(hass):
    guide = GUIDE_PATH.read_text(encoding="utf-8")
    config = _yaml_block_containing(guide, "charging_departure_reminders:")
    inputs = config["automation"][0]["use_blueprint"]["input"]
    message = inputs["notification_action"][0]["data"]["message"]
    rendered = Template(message, hass).async_render(
        {
            "reason": "no_suitable_available_favorite",
            "available_favorites": [],
            "latest_leave": "2026-12-01T09:45:00+00:00",
        }
    )
    assert "No selected favorite currently reports suitable availability." in rendered
    assert "No charger is reserved." in rendered


def test_documented_personalization_templates_and_trigger_parse():
    guide = GUIDE_PATH.read_text(encoding="utf-8")
    section = guide.split("### Personalization templates and triggers", 1)[1].split(
        "### Favorite services and automations", 1
    )[0]
    assert "preferred_operator" in section
    assert "fallback_used" in section
    assert "IEC_62196_T2_COMBO" in section
    assert "no_personalized_match" in section
    assert "provider_station_id" in section
    assert "does not assume a notification platform" in section

    trigger = _yaml_block_containing(
        section, "entity_id: sensor.your_best_nearby_charger"
    )
    assert trigger["trigger"][0]["platform"] == "state"
    assert trigger["condition"][0]["condition"] == "template"
    assert "provider_station_id" in trigger["condition"][0]["value_template"]


def test_coverage_aware_availability_history_example(hass):
    guide = GUIDE_PATH.read_text(encoding="utf-8")
    config = _yaml_block_containing(guide, "name: Station available time today")

    available_time, known_time = config["sensor"]
    assert available_time["state"] == "on"
    assert available_time["type"] == known_time["type"] == "time"
    assert known_time["state"] == ["on", "off"]
    assert available_time["start"] == known_time["start"]
    assert available_time["end"] == known_time["end"]

    templates = {
        sensor["name"]: sensor["state"] for sensor in config["template"][0]["sensor"]
    }
    availability = Template(
        templates["Station availability among known time today"], hass
    )
    coverage = Template(templates["Station known data coverage today"], hass)

    assert availability.async_render().strip() == "unknown"
    assert coverage.async_render().strip() == "unknown"

    hass.states.async_set(
        "sensor.station_known_availability_time_today",
        "4",
    )
    hass.states.async_set("sensor.station_available_time_today", "0")
    assert float(availability.async_render()) == 0

    period_hours = float(
        Template(
            "{{ (as_timestamp(now()) - as_timestamp(today_at())) / 3600 }}", hass
        ).async_render()
    )
    hass.states.async_set(
        "sensor.station_known_availability_time_today",
        str(period_hours / 2),
    )
    hass.states.async_set(
        "sensor.station_available_time_today",
        str(period_hours / 4),
    )
    assert float(availability.async_render()) == 50
    if period_hours > 0:
        assert float(coverage.async_render()) == 50
    else:
        assert coverage.async_render().strip() == "unknown"


async def _setup_move_car(hass, input_overrides=None):
    hass.set_state(CoreState.not_running)
    guide = GUIDE_PATH.read_text(encoding="utf-8")
    config = _yaml_block_containing(guide, "name: CurbCharge stop active")
    automation = config["automation"][0]
    inputs = automation["use_blueprint"]["input"]
    inputs.update(
        {
            "walk_back_minutes": 2,
            "notification_action": [
                {
                    "action": "notify.move_car_test",
                    "data": {
                        "message": "{{ station_name }}",
                        "data": {
                            "deadline_entity": "{{ deadline_entity }}",
                            "deadline": "{{ deadline }}",
                            "reminder_at": "{{ reminder_at }}",
                        },
                    },
                }
            ],
        }
    )
    inputs.update(input_overrides or {})
    path = (
        REPOSITORY_ROOT
        / "blueprints"
        / "automation"
        / "curbcharge"
        / "remind_to_move_car.yaml"
    )
    blueprint = Blueprint(
        yaml_util.load_yaml_dict(path),
        path=str(path),
        expected_domain="automation",
        schema=AUTOMATION_BLUEPRINT_SCHEMA,
    )
    blueprint_inputs = BlueprintInputs(blueprint, automation)
    blueprint_inputs.validate()
    config["automation"] = [blueprint_inputs.async_substitute()]
    for domain in (
        "input_boolean",
        "input_text",
        "input_datetime",
        "persistent_notification",
        "script",
    ):
        assert await async_setup_component(hass, domain, config)
    reminders = async_mock_service(hass, "notify", "move_car_test")
    errors = async_mock_service(hass, "persistent_notification", "create")
    assert await async_setup_component(hass, "automation", config)
    await hass.async_start()
    await hass.async_block_till_done()
    return reminders, errors


async def _start_stop(hass, parking_until, idle_from, station="Library"):
    await hass.services.async_call(
        "script",
        "curbcharge_start_stop",
        {
            "station_name": station,
            "parking_until": dt_util.as_local(parking_until).isoformat(),
            "idle_from": dt_util.as_local(idle_from).isoformat(),
        },
        blocking=True,
    )
    await hass.async_block_till_done()


async def _advance_stop_time(hass, freezer, seconds):
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()


@pytest.mark.asyncio
@pytest.mark.timeout(15)
@pytest.mark.parametrize(
    ("limits", "parking_seconds", "idle_seconds", "earliest"),
    [
        (["parking_until"], 600, 900, "parking_until"),
        (["idle_from"], 600, 900, "idle_from"),
        (["parking_until", "idle_from"], 600, 900, "parking_until"),
        (["parking_until", "idle_from"], 900, 600, "idle_from"),
    ],
)
async def test_move_car_uses_earliest_deadline_minus_buffer(
    hass, freezer, limits, parking_seconds, idle_seconds, earliest
):
    freezer.move_to("2026-01-10T10:00:00+00:00")
    reminders, errors = await _setup_move_car(
        hass,
        {"deadline_entities": [f"input_datetime.curbcharge_{key}" for key in limits]},
    )
    now = dt_util.utcnow()
    await _start_stop(
        hass,
        now + timedelta(seconds=parking_seconds),
        now + timedelta(seconds=idle_seconds),
    )
    for public_state in ("available", "none_available", "unavailable"):
        hass.states.async_set("sensor.favorite_status", public_state)
        await hass.async_block_till_done()
    seconds = parking_seconds if earliest == "parking_until" else idle_seconds
    await _advance_stop_time(hass, freezer, seconds - 120 - 1)
    assert not reminders
    await _advance_stop_time(hass, freezer, 1)
    assert len(reminders) == 1
    assert reminders[0].data["message"] == "Library"
    data = reminders[0].data["data"]
    assert data["deadline_entity"] == f"input_datetime.curbcharge_{earliest}"
    assert dt_util.parse_datetime(data["deadline"]) == now + timedelta(seconds=seconds)
    assert dt_util.parse_datetime(data["reminder_at"]) == now + timedelta(
        seconds=seconds - 120
    )
    assert hass.states.is_state("input_boolean.curbcharge_stop_active", "on")
    assert hass.states.is_state("input_boolean.curbcharge_move_reminder_sent", "on")
    assert not errors


@pytest.mark.asyncio
@pytest.mark.timeout(15)
async def test_move_car_fractional_buffer_uses_native_second_precision(hass, freezer):
    freezer.move_to("2026-01-10T10:00:00+00:00")
    reminders, errors = await _setup_move_car(hass, {"walk_back_minutes": 0.01})
    now = dt_util.utcnow()
    await _start_stop(hass, now + timedelta(seconds=600), now + timedelta(seconds=900))
    assert (
        hass.states.get("input_datetime.curbcharge_move_reminder_at").attributes[
            "timestamp"
        ]
        == now.timestamp() + 599
    )
    await _advance_stop_time(hass, freezer, 598)
    assert not reminders
    await _advance_stop_time(hass, freezer, 1)
    assert len(reminders) == 1
    assert not errors


@pytest.mark.asyncio
@pytest.mark.timeout(15)
@pytest.mark.parametrize("change", ["cancel", "replace", "extend", "shorten"])
async def test_move_car_cancels_or_replaces_pending_wait(hass, freezer, change):
    freezer.move_to("2026-01-10T10:00:00+00:00")
    reminders, errors = await _setup_move_car(hass)
    now = dt_util.utcnow()
    await _start_stop(hass, now + timedelta(seconds=600), now + timedelta(seconds=1200))
    await _advance_stop_time(hass, freezer, 60)
    if change == "cancel":
        await hass.services.async_call(
            "script", "curbcharge_cancel_stop", blocking=True
        )
    elif change == "replace":
        await _start_stop(
            hass,
            now + timedelta(seconds=900),
            now + timedelta(seconds=1200),
            "Supermarket",
        )
    else:
        await hass.services.async_call(
            "input_datetime",
            "set_datetime",
            {
                "entity_id": "input_datetime.curbcharge_parking_until",
                "timestamp": now.timestamp() + (300 if change == "shorten" else 900),
            },
            blocking=True,
        )
    await hass.async_block_till_done()
    await _advance_stop_time(hass, freezer, 119)
    assert not reminders
    await _advance_stop_time(hass, freezer, 1)
    assert len(reminders) == (1 if change == "shorten" else 0)
    await _advance_stop_time(hass, freezer, 300)
    assert len(reminders) == (1 if change == "shorten" else 0)
    await _advance_stop_time(hass, freezer, 300)
    assert len(reminders) == (0 if change == "cancel" else 1)
    if change == "replace":
        assert reminders[0].data["message"] == "Supermarket"
    assert not errors


@pytest.mark.asyncio
@pytest.mark.timeout(15)
@pytest.mark.parametrize(
    ("active", "sent", "deadline_seconds", "expected"),
    [
        ("on", "off", -60, 1),
        ("on", "off", 600, 1),
        ("on", "on", -60, 0),
        ("off", "off", -60, 0),
    ],
)
async def test_move_car_recovers_restored_helpers_without_timer_event(
    hass, freezer, active, sent, deadline_seconds, expected
):
    freezer.move_to("2026-01-10T10:00:00+00:00")
    now = dt_util.utcnow()
    deadline = now + timedelta(seconds=deadline_seconds)
    mock_restore_cache(
        hass,
        [
            State("input_boolean.curbcharge_stop_active", active),
            State("input_boolean.curbcharge_move_reminder_sent", sent),
            State("input_text.curbcharge_stop_station", "Restored station"),
            State(
                "input_datetime.curbcharge_parking_until",
                dt_util.as_local(deadline).strftime("%Y-%m-%d %H:%M:%S"),
            ),
        ],
    )
    reminders, errors = await _setup_move_car(
        hass, {"deadline_entities": ["input_datetime.curbcharge_parking_until"]}
    )
    if deadline_seconds > 0:
        assert not reminders
        await _advance_stop_time(hass, freezer, deadline_seconds - 120)
    assert len(reminders) == expected
    if expected:
        assert reminders[0].data["message"] == "Restored station"
    await hass.services.async_call(
        "input_datetime",
        "set_datetime",
        {
            "entity_id": "input_datetime.curbcharge_parking_until",
            "timestamp": now.timestamp() - 300,
        },
        blocking=True,
    )
    hass.bus.async_fire("automation_reloaded")
    await hass.async_block_till_done()
    assert len(reminders) == expected
    assert not errors


@pytest.mark.asyncio
@pytest.mark.timeout(15)
@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"station_label": "input_text.missing"}, "station name"),
        ({"deadline_entities": []}, "at least one"),
        (
            {"deadline_entities": ["input_datetime.missing"]},
            "valid date and time",
        ),
        ({"walk_back_minutes": -1}, "non-negative"),
        (
            {"reminder_sent": "input_boolean.curbcharge_stop_active"},
            "different toggle",
        ),
        (
            {"reminder_time": "input_datetime.curbcharge_parking_until"},
            "separate from",
        ),
    ],
)
async def test_move_car_surfaces_invalid_inputs(hass, freezer, overrides, message):
    freezer.move_to("2026-01-10T10:00:00+00:00")
    reminders, errors = await _setup_move_car(hass, overrides)
    now = dt_util.utcnow()
    await _start_stop(hass, now + timedelta(seconds=600), now + timedelta(seconds=900))
    assert errors
    assert message in errors[-1].data["message"]
    assert not reminders
    await _advance_stop_time(hass, freezer, 1000)
    assert not reminders


@pytest.mark.asyncio
@pytest.mark.timeout(15)
@pytest.mark.parametrize("invalid", ["blank_station", "time_only", "unavailable"])
async def test_move_car_invalidated_inputs_cancel_old_wait(hass, freezer, invalid):
    freezer.move_to("2026-01-10T10:00:00+00:00")
    reminders, errors = await _setup_move_car(hass)
    now = dt_util.utcnow()
    await _start_stop(hass, now + timedelta(seconds=600), now + timedelta(seconds=900))
    if invalid == "blank_station":
        await hass.services.async_call(
            "input_text",
            "set_value",
            {"entity_id": "input_text.curbcharge_stop_station", "value": "  "},
            blocking=True,
        )
    else:
        entity_id = "input_datetime.curbcharge_parking_until"
        previous = hass.states.get(entity_id)
        hass.states.async_set(
            entity_id,
            "unavailable" if invalid == "unavailable" else previous.state,
            {**previous.attributes, "has_date": invalid != "time_only"},
        )
    await hass.async_block_till_done()
    assert errors
    await _advance_stop_time(hass, freezer, 1000)
    assert not reminders


@pytest.mark.asyncio
@pytest.mark.timeout(15)
async def test_move_car_failed_action_requires_explicit_retry(hass, freezer):
    freezer.move_to("2026-01-10T10:00:00+00:00")
    reminders, errors = await _setup_move_car(
        hass,
        {
            "notification_action": [
                {"action": "notify.move_car_test"},
                {"stop": "Simulated delivery failure", "error": True},
            ]
        },
    )
    now = dt_util.utcnow()
    await _start_stop(hass, now, now)
    assert len(reminders) == 1
    assert hass.states.is_state("input_boolean.curbcharge_move_reminder_sent", "on")
    hass.bus.async_fire("automation_reloaded")
    await hass.async_block_till_done()
    assert len(reminders) == 1
    await hass.services.async_call(
        "input_boolean",
        "turn_off",
        {"entity_id": "input_boolean.curbcharge_move_reminder_sent"},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert len(reminders) == 2
    assert not errors
