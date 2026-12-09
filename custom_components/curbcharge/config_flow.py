"""UI configuration and options flows for CurbCharge."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigFlowResult as FlowResult
else:
    from homeassistant.data_entry_flow import FlowResult

from .const import (
    AFDC_API_KEY_SIGNUP_URL,
    CONF_ALLOW_FALLBACK,
    CONF_API_TOKEN,
    CONF_CONNECTOR_TYPE_IDS,
    CONF_CONNECTOR_TYPES,
    CONF_CUSTOM_AVAILABILITY_WEIGHT,
    CONF_CUSTOM_DISTANCE_WEIGHT,
    CONF_CUSTOM_POWER_WEIGHT,
    CONF_CUSTOM_PRICE_WEIGHT,
    CONF_DEVICE_TRACKERS,
    CONF_ENTRY_NAME,
    CONF_EV_ASSUMED_POWER_KW,
    CONF_EV_CAPACITY_ATTRIBUTE,
    CONF_EV_CAPACITY_ENTITY,
    CONF_EV_DEPARTURE_BUFFER,
    CONF_EV_DEPARTURE_ENTITY,
    CONF_EV_DEPARTURE_FAVOURITES,
    CONF_EV_ESTIMATES,
    CONF_EV_POWER_ATTRIBUTE,
    CONF_EV_POWER_ENTITY,
    CONF_EV_SOC_ATTRIBUTE,
    CONF_EV_SOC_ENTITY,
    CONF_EV_TARGET_SOC,
    CONF_EXCLUDED_OPERATORS,
    CONF_FAVOURITES,
    CONF_INCLUDE_UNKNOWN,
    CONF_LOCATION_ENTITY,
    CONF_LOCATION_MOVEMENT_THRESHOLD,
    CONF_LOCATION_SOURCE,
    CONF_MAX_STATIONS,
    CONF_MAXIMUM_PRICE,
    CONF_MAXIMUM_PRICE_CURRENCY,
    CONF_MIN_POWER_KW,
    CONF_NOTIFY_ON_ERROR,
    CONF_PERSONALIZATION,
    CONF_PERSONALIZATION_ENABLED,
    CONF_PERSONALIZATION_MIN_POWER_KW,
    CONF_PERSONALIZATION_VERSION,
    CONF_PREFERRED_OPERATORS,
    CONF_PROVIDER,
    CONF_RANKING_PRESET,
    CONF_REQUIRE_AVAILABLE,
    CONF_SCAN_INTERVAL,
    CONF_SEARCH_RADIUS,
    CONF_STOP_COSTS,
    CONF_UNKNOWN_DATA_POLICY,
    CONFIG_ENTRY_VERSION,
    DEFAULT_DEVICE_TRACKERS,
    DEFAULT_EV_TARGET_SOC,
    DEFAULT_INCLUDE_UNKNOWN,
    DEFAULT_LOCATION_MOVEMENT_THRESHOLD_M,
    DEFAULT_MAX_STATIONS,
    DEFAULT_NOTIFY_ON_ERROR,
    DEFAULT_SCAN_INTERVAL_MINUTES,
    DEFAULT_SEARCH_RADIUS_M,
    DOMAIN,
    LOCATION_ENTITY,
    LOCATION_HOME,
    LOCATION_MANUAL,
    MAX_MAX_STATIONS,
    MAX_SEARCH_RADIUS_M,
    MIN_MAX_STATIONS,
    MIN_SCAN_INTERVAL_MINUTES,
    MIN_SEARCH_RADIUS_M,
    NDW_CONNECTOR_TYPE_SELECTOR_OPTIONS,
    NOBIL_API_KEY_INFO_URL,
    NOBIL_PROVIDER_IDS,
    OPEN_CHARGE_MAP_API_KEY_URL,
    PERSONALIZATION_PROFILE_VERSION,
    PROVIDER_AFDC_US,
    PROVIDER_CHARGY_LU,
    PROVIDER_DIGITRAFFIC_AFIR_FI,
    PROVIDER_ECO_MOVEMENT_BE,
    PROVIDER_ICH_TANKE_STROM_CH,
    PROVIDER_NDW_DOT_NL,
    PROVIDER_NOBIL_NO,
    PROVIDER_NOBIL_SE,
    PROVIDER_OPEN_CHARGE_MAP,
    PROVIDER_VIA_LIETUVA_LT,
    SUPPORTED_PROVIDER_IDS,
)
from .coordinator import CurbChargeCoordinator
from .entry_title import entry_title, normalize_entry_name
from .location import resolve_location, valid_coordinates
from .models import (
    ChargingStation,
    ConnectorTypeId,
    DiscoveryFilterSettings,
    EVEstimateSettings,
    FavouriteStationReference,
    PersonalizationProfile,
    PersonalizationRankingPreset,
    PersonalizationUnknownDataPolicy,
    parse_favourite_references,
    parse_operator_reference_lines,
)
from .notifications import async_dismiss_error_notifications
from .providers import create_provider
from .providers.afdc import is_valid_afdc_api_key
from .providers.base import (
    AuthenticationError,
    ChargingProviderError,
    InvalidProviderResponseError,
    ProviderConnectionError,
    ProviderRateLimitError,
    UnsupportedLocationError,
    UnsupportedProviderError,
)
from .providers.belgium import is_valid_belgium_api_token
from .providers.nobil import is_valid_nobil_api_key
from .providers.openchargemap import is_valid_openchargemap_api_key
from .schema import vol
from .stop_cost import StopCostOverride, StopCostSettings

type FlowSchema = Any


def manual_location_schema(
    latitude: float | None = None, longitude: float | None = None
) -> FlowSchema:
    """Return the schema for manually entered coordinates."""
    return vol.Schema(
        {
            (
                vol.Required(CONF_LATITUDE)
                if latitude is None
                else vol.Required(CONF_LATITUDE, default=latitude)
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=-90,
                    max=90,
                    step="any",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            (
                vol.Required(CONF_LONGITUDE)
                if longitude is None
                else vol.Required(CONF_LONGITUDE, default=longitude)
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=-180,
                    max=180,
                    step="any",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
        }
    )


def entity_location_schema(entity_id: str | None = None) -> FlowSchema:
    """Return a generic Home Assistant entity selector for location sources."""
    key = (
        vol.Required(CONF_LOCATION_ENTITY)
        if entity_id is None
        else vol.Required(CONF_LOCATION_ENTITY, default=entity_id)
    )
    return vol.Schema(
        {
            key: selector.EntitySelector(selector.EntitySelectorConfig()),
        }
    )


def belgium_credentials_schema() -> FlowSchema:
    """Return a password field for the Belgium provider token."""
    return vol.Schema(
        {
            vol.Required(CONF_API_TOKEN): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
            )
        }
    )


def nobil_credentials_schema() -> FlowSchema:
    """Return a password field for the NOBIL API key."""
    return vol.Schema(
        {
            vol.Required(CONF_API_TOKEN): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
            )
        }
    )


def afdc_credentials_schema() -> FlowSchema:
    """Return a password field for the user's NLR API key."""
    return vol.Schema(
        {
            vol.Required(CONF_API_TOKEN): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
            )
        }
    )


def openchargemap_credentials_schema() -> FlowSchema:
    """Return a password field for the user's Open Charge Map API key."""
    return vol.Schema(
        {
            vol.Required(CONF_API_TOKEN): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
            )
        }
    )


def _scan_interval_field(default: Any) -> tuple[Any, Any]:
    return (
        vol.Required(CONF_SCAN_INTERVAL, default=default),
        selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=MIN_SCAN_INTERVAL_MINUTES,
                step=1,
                mode=selector.NumberSelectorMode.BOX,
            )
        ),
    )


def station_options_schema(
    *,
    radius: int = DEFAULT_SEARCH_RADIUS_M,
    max_stations: int = DEFAULT_MAX_STATIONS,
    scan_interval_minutes: int = DEFAULT_SCAN_INTERVAL_MINUTES,
    provider_id: str = PROVIDER_NDW_DOT_NL,
    entry_name: str = "",
) -> FlowSchema:
    """Return the initial provider and station-search schema."""
    scan_interval_key, scan_interval_selector = _scan_interval_field(
        scan_interval_minutes
    )
    return vol.Schema(
        {
            scan_interval_key: scan_interval_selector,
            vol.Required(CONF_SEARCH_RADIUS, default=radius): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=MIN_SEARCH_RADIUS_M,
                    max=MAX_SEARCH_RADIUS_M,
                    step=1,
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_MAX_STATIONS, default=max_stations
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=MIN_MAX_STATIONS,
                    max=MAX_MAX_STATIONS,
                    step=1,
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Required(CONF_PROVIDER, default=provider_id): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        PROVIDER_NDW_DOT_NL,
                        PROVIDER_ECO_MOVEMENT_BE,
                        PROVIDER_NOBIL_NO,
                        PROVIDER_NOBIL_SE,
                        PROVIDER_AFDC_US,
                        PROVIDER_DIGITRAFFIC_AFIR_FI,
                        PROVIDER_ICH_TANKE_STROM_CH,
                        PROVIDER_CHARGY_LU,
                        PROVIDER_VIA_LIETUVA_LT,
                        PROVIDER_OPEN_CHARGE_MAP,
                    ],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                    translation_key="provider",
                )
            ),
            vol.Optional(
                CONF_ENTRY_NAME, description={"suggested_value": entry_name}
            ): selector.TextSelector(),
        }
    )


def _discovery_filter_fields(
    settings: DiscoveryFilterSettings | None = None,
) -> dict[Any, Any]:
    """Return translated NDW-only discovery filter fields."""
    settings = settings or DiscoveryFilterSettings()
    selector_value_by_code = {
        code: selector_value
        for selector_value, code in NDW_CONNECTOR_TYPE_SELECTOR_OPTIONS
    }
    minimum_power_validator = (
        vol.Range(min=0, min_included=False)
        if vol.__name__ == "probatio"
        else _validate_minimum_power_kw
    )
    return {
        vol.Optional(
            CONF_CONNECTOR_TYPES,
            default=[
                selector_value_by_code[connector_type]
                for connector_type in settings.connector_types
            ],
        ): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=[
                    selector_value
                    for selector_value, _code in NDW_CONNECTOR_TYPE_SELECTOR_OPTIONS
                ],
                multiple=True,
                mode=selector.SelectSelectorMode.LIST,
                translation_key="ndw_connector_type",
            )
        ),
        vol.Optional(
            CONF_MIN_POWER_KW,
            description={"suggested_value": settings.minimum_power_kw},
        ): vol.Any(
            None,
            vol.All(
                selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0,
                        step="any",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                minimum_power_validator,
            ),
        ),
        vol.Required(
            CONF_REQUIRE_AVAILABLE, default=settings.require_available
        ): selector.BooleanSelector(),
    }


def _validate_minimum_power_kw(value: Any) -> float:
    """Validate the positive, finite power selector value."""
    try:
        settings = DiscoveryFilterSettings.from_config({CONF_MIN_POWER_KW: value})
    except ValueError as err:
        raise vol.Invalid("Minimum power must be a finite positive number") from err
    assert settings.minimum_power_kw is not None
    return settings.minimum_power_kw


def options_schema(
    defaults: dict[str, Any],
    *,
    favourite_options: list[selector.SelectOptionDict] | None = None,
) -> FlowSchema:
    """Return the editable runtime options schema."""
    provider_id = defaults.get(CONF_PROVIDER, PROVIDER_NDW_DOT_NL)
    if provider_id not in SUPPORTED_PROVIDER_IDS:
        provider_id = PROVIDER_NDW_DOT_NL
    favourites = parse_favourite_references(
        defaults.get(CONF_FAVOURITES, []), provider_id
    )
    scan_interval_key, scan_interval_selector = _scan_interval_field(
        defaults.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_MINUTES)
    )
    schema: dict[Any, Any] = {
        scan_interval_key: scan_interval_selector,
        vol.Required(
            CONF_SEARCH_RADIUS,
            default=defaults.get(CONF_SEARCH_RADIUS, DEFAULT_SEARCH_RADIUS_M),
        ): selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=MIN_SEARCH_RADIUS_M,
                max=MAX_SEARCH_RADIUS_M,
                step=1,
                mode=selector.NumberSelectorMode.BOX,
            )
        ),
        vol.Required(
            CONF_MAX_STATIONS,
            default=defaults.get(CONF_MAX_STATIONS, DEFAULT_MAX_STATIONS),
        ): selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=MIN_MAX_STATIONS,
                max=MAX_MAX_STATIONS,
                step=1,
                mode=selector.NumberSelectorMode.BOX,
            )
        ),
        vol.Required(CONF_PROVIDER, default=provider_id): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=[provider_id],
                mode=selector.SelectSelectorMode.DROPDOWN,
                translation_key="provider",
            )
        ),
        vol.Required(
            CONF_INCLUDE_UNKNOWN,
            default=defaults.get(CONF_INCLUDE_UNKNOWN, DEFAULT_INCLUDE_UNKNOWN),
        ): selector.BooleanSelector(),
        vol.Required(
            CONF_DEVICE_TRACKERS,
            default=defaults.get(CONF_DEVICE_TRACKERS, DEFAULT_DEVICE_TRACKERS),
        ): selector.BooleanSelector(),
        # The frontend omits a cleared optional text field, so a default would
        # restore the saved name; a suggested value keeps clearing possible.
        vol.Optional(
            CONF_ENTRY_NAME,
            description={"suggested_value": defaults.get(CONF_ENTRY_NAME, "")},
        ): selector.TextSelector(),
        vol.Required(
            CONF_NOTIFY_ON_ERROR,
            default=defaults.get(CONF_NOTIFY_ON_ERROR, DEFAULT_NOTIFY_ON_ERROR),
        ): selector.BooleanSelector(),
        vol.Optional(
            CONF_FAVOURITES,
            default=[favourite.provider_id for favourite in favourites],
        ): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=favourite_options or [],
                multiple=True,
                mode=selector.SelectSelectorMode.LIST,
            )
        ),
    }
    if provider_id == PROVIDER_NDW_DOT_NL:
        schema.update(
            _discovery_filter_fields(DiscoveryFilterSettings.from_config(defaults))
        )
    if defaults.get(CONF_LOCATION_SOURCE) == LOCATION_ENTITY:
        schema[
            vol.Required(
                CONF_LOCATION_MOVEMENT_THRESHOLD,
                default=defaults.get(
                    CONF_LOCATION_MOVEMENT_THRESHOLD,
                    DEFAULT_LOCATION_MOVEMENT_THRESHOLD_M,
                ),
            )
        ] = selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=0,
                step=1,
                mode=selector.NumberSelectorMode.BOX,
            )
        )
    return vol.Schema(schema)


def personalization_schema(profile: PersonalizationProfile) -> FlowSchema:
    """Return the validated profile's editable options schema."""
    return vol.Schema(
        {
            vol.Required(
                CONF_PERSONALIZATION_ENABLED, default=profile.enabled
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_CONNECTOR_TYPE_IDS,
                default=[
                    connector.value.lower() for connector in profile.connector_type_ids
                ],
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[connector.value.lower() for connector in ConnectorTypeId],
                    multiple=True,
                    mode=selector.SelectSelectorMode.LIST,
                    translation_key="personalization_connector_type",
                )
            ),
            vol.Optional(
                CONF_PERSONALIZATION_MIN_POWER_KW,
                description={"suggested_value": profile.minimum_power_kw},
            ): vol.Any(
                None,
                selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0,
                        step="any",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
            ),
            # Cleared optional text is omitted on submit, and a default would refill
            # it (a None default also fails text validation); suggest values instead.
            vol.Optional(
                CONF_PREFERRED_OPERATORS,
                description={
                    "suggested_value": "\n".join(
                        reference.as_input()
                        for reference in profile.preferred_operators
                    )
                },
            ): selector.TextSelector(selector.TextSelectorConfig(multiline=True)),
            vol.Optional(
                CONF_EXCLUDED_OPERATORS,
                description={
                    "suggested_value": "\n".join(
                        reference.as_input() for reference in profile.excluded_operators
                    )
                },
            ): selector.TextSelector(selector.TextSelectorConfig(multiline=True)),
            vol.Optional(
                CONF_MAXIMUM_PRICE,
                description={
                    "suggested_value": (
                        str(profile.maximum_price)
                        if profile.maximum_price is not None
                        else None
                    )
                },
            ): selector.TextSelector(),
            vol.Optional(
                CONF_MAXIMUM_PRICE_CURRENCY,
                description={"suggested_value": profile.maximum_price_currency},
            ): selector.TextSelector(),
            vol.Required(
                CONF_RANKING_PRESET, default=profile.ranking_preset.value
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[preset.value for preset in PersonalizationRankingPreset],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                    translation_key="personalization_ranking_preset",
                )
            ),
            vol.Required(
                CONF_CUSTOM_DISTANCE_WEIGHT, default=profile.custom_distance_weight
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=100, step=1, mode=selector.NumberSelectorMode.BOX
                )
            ),
            vol.Required(
                CONF_CUSTOM_PRICE_WEIGHT, default=profile.custom_price_weight
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=100, step=1, mode=selector.NumberSelectorMode.BOX
                )
            ),
            vol.Required(
                CONF_CUSTOM_AVAILABILITY_WEIGHT,
                default=profile.custom_availability_weight,
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=100, step=1, mode=selector.NumberSelectorMode.BOX
                )
            ),
            vol.Required(
                CONF_CUSTOM_POWER_WEIGHT, default=profile.custom_power_weight
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=100, step=1, mode=selector.NumberSelectorMode.BOX
                )
            ),
            vol.Required(
                CONF_ALLOW_FALLBACK, default=profile.allow_fallback
            ): selector.BooleanSelector(),
            vol.Required(
                CONF_UNKNOWN_DATA_POLICY,
                default=profile.unknown_data_policy.value,
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        policy.value for policy in PersonalizationUnknownDataPolicy
                    ],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                    translation_key="personalization_unknown_data_policy",
                )
            ),
        }
    )


def ev_estimates_schema(
    settings: EVEstimateSettings,
    favourite_options: list[selector.SelectOptionDict] | None = None,
) -> FlowSchema:
    """Return the editable vehicle inputs for native charge estimates."""
    # Cleared optional fields are omitted on submit; a default would restore them.
    return vol.Schema(
        {
            vol.Optional(
                CONF_EV_SOC_ENTITY, description={"suggested_value": settings.soc_entity}
            ): vol.Any(
                None,
                selector.EntitySelector(selector.EntitySelectorConfig(domain="sensor")),
            ),
            vol.Optional(
                CONF_EV_SOC_ATTRIBUTE,
                description={"suggested_value": settings.soc_attribute},
            ): vol.Any(None, selector.TextSelector()),
            vol.Optional(
                CONF_EV_CAPACITY_ENTITY,
                description={"suggested_value": settings.capacity_entity},
            ): vol.Any(
                None,
                selector.EntitySelector(selector.EntitySelectorConfig(domain="sensor")),
            ),
            vol.Optional(
                CONF_EV_CAPACITY_ATTRIBUTE,
                description={"suggested_value": settings.capacity_attribute},
            ): vol.Any(None, selector.TextSelector()),
            vol.Optional(
                CONF_EV_POWER_ENTITY,
                description={"suggested_value": settings.power_entity},
            ): vol.Any(
                None,
                selector.EntitySelector(selector.EntitySelectorConfig(domain="sensor")),
            ),
            vol.Optional(
                CONF_EV_POWER_ATTRIBUTE,
                description={"suggested_value": settings.power_attribute},
            ): vol.Any(None, selector.TextSelector()),
            vol.Required(
                CONF_EV_TARGET_SOC, default=settings.target_soc
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0,
                    max=100,
                    step=1,
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Optional(
                CONF_EV_ASSUMED_POWER_KW,
                description={"suggested_value": settings.assumed_power_kw},
            ): vol.Any(
                None,
                selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0,
                        step="any",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
            ),
            vol.Optional(
                CONF_EV_DEPARTURE_ENTITY,
                description={"suggested_value": settings.departure_entity},
            ): vol.Any(
                None,
                selector.EntitySelector(
                    selector.EntitySelectorConfig(
                        filter=[
                            {"domain": "input_datetime"},
                            {"domain": "datetime"},
                            {"domain": "sensor", "device_class": "timestamp"},
                        ]
                    )
                ),
            ),
            vol.Required(
                CONF_EV_DEPARTURE_BUFFER, default=settings.departure_buffer_minutes
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, step="any", mode=selector.NumberSelectorMode.BOX
                )
            ),
            vol.Optional(
                CONF_EV_DEPARTURE_FAVOURITES,
                default=list(settings.departure_favourite_ids),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=favourite_options or [],
                    multiple=True,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
        }
    )


def _ev_estimate_settings_from_input(
    user_input: Mapping[str, Any],
) -> EVEstimateSettings:
    """Validate form input and return normalized vehicle estimate settings."""
    return EVEstimateSettings.from_config(
        {
            CONF_EV_SOC_ENTITY: user_input.get(CONF_EV_SOC_ENTITY),
            CONF_EV_SOC_ATTRIBUTE: user_input.get(CONF_EV_SOC_ATTRIBUTE),
            CONF_EV_CAPACITY_ENTITY: user_input.get(CONF_EV_CAPACITY_ENTITY),
            CONF_EV_CAPACITY_ATTRIBUTE: user_input.get(CONF_EV_CAPACITY_ATTRIBUTE),
            CONF_EV_POWER_ENTITY: user_input.get(CONF_EV_POWER_ENTITY),
            CONF_EV_POWER_ATTRIBUTE: user_input.get(CONF_EV_POWER_ATTRIBUTE),
            CONF_EV_TARGET_SOC: user_input.get(
                CONF_EV_TARGET_SOC, DEFAULT_EV_TARGET_SOC
            ),
            CONF_EV_ASSUMED_POWER_KW: user_input.get(CONF_EV_ASSUMED_POWER_KW),
            CONF_EV_DEPARTURE_ENTITY: user_input.get(CONF_EV_DEPARTURE_ENTITY),
            CONF_EV_DEPARTURE_BUFFER: user_input.get(CONF_EV_DEPARTURE_BUFFER, 0),
            CONF_EV_DEPARTURE_FAVOURITES: user_input.get(
                CONF_EV_DEPARTURE_FAVOURITES, []
            ),
        }
    )


def stop_costs_schema(
    settings: StopCostSettings, favourites: list[selector.SelectOptionDict]
) -> FlowSchema:
    """Select favorites and the common connected-idle assumption."""
    return vol.Schema(
        {
            vol.Optional(
                "favourite_ids", default=list(settings.favourite_ids)
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(options=favourites, multiple=True)
            ),
            vol.Required(
                "extra_stay_minutes", default=settings.extra_stay_minutes
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, step="any", mode=selector.NumberSelectorMode.BOX
                )
            ),
            vol.Optional("edit_favourite", default=None): vol.Any(
                None,
                selector.SelectSelector(
                    selector.SelectSelectorConfig(options=favourites)
                ),
            ),
        }
    )


def stop_cost_override_schema(rule: StopCostOverride) -> FlowSchema:
    """Expose simple gross fee rules; blank prices restore source/unknown values."""
    defaults = rule.as_config()
    fields: dict[Any, Any] = {
        vol.Required("clear_overrides", default=False): selector.BooleanSelector(),
        vol.Optional("currency", description={"suggested_value": rule.currency}): (
            vol.Any(None, selector.TextSelector())
        ),
    }
    for key in ("energy_price_per_kwh", "session_fee", "charging_price_per_minute"):
        fields[vol.Optional(key, description={"suggested_value": defaults[key]})] = (
            vol.Any(None, selector.TextSelector())
        )
    fields[vol.Required("parking_type", default=rule.parking_type)] = (
        selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=["unknown", "free", "flat", "per_hour"],
                translation_key="stop_cost_parking",
            )
        )
    )
    for key in ("parking_price", "idle_price_per_minute"):
        fields[vol.Optional(key, description={"suggested_value": defaults[key]})] = (
            vol.Any(None, selector.TextSelector())
        )
    for key in ("parking_grace_minutes", "idle_grace_minutes"):
        fields[vol.Required(key, default=defaults[key])] = selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=0, step="any", mode=selector.NumberSelectorMode.BOX
            )
        )
    return vol.Schema(fields)


def _personalization_profile_from_input(
    user_input: Mapping[str, Any],
) -> PersonalizationProfile:
    """Convert form strings to the validated, serialized profile shape."""
    maximum_price = user_input.get(CONF_MAXIMUM_PRICE)
    if maximum_price is not None:
        if not isinstance(maximum_price, str):
            raise ValueError("Maximum price must be entered as a decimal string")
        maximum_price = maximum_price.strip() or None

    currency = user_input.get(CONF_MAXIMUM_PRICE_CURRENCY)
    if currency is not None:
        if not isinstance(currency, str):
            raise ValueError("Maximum price currency must be a string")
        currency = currency.strip() or None

    raw_connector_type_ids = user_input.get(CONF_CONNECTOR_TYPE_IDS, [])
    if not isinstance(raw_connector_type_ids, (list, tuple)):
        raise ValueError("Personalization connector types must be a list")
    connector_type_ids: list[str] = []
    for raw_connector_type_id in raw_connector_type_ids:
        if not isinstance(raw_connector_type_id, str):
            raise ValueError("Personalization connector type is invalid")
        try:
            connector_type_id = ConnectorTypeId(raw_connector_type_id.upper()).value
        except ValueError as err:
            raise ValueError("Personalization connector type is invalid") from err
        if connector_type_id not in connector_type_ids:
            connector_type_ids.append(connector_type_id)

    preferred_operators = parse_operator_reference_lines(
        user_input.get(CONF_PREFERRED_OPERATORS, "")
    )
    excluded_operators = parse_operator_reference_lines(
        user_input.get(CONF_EXCLUDED_OPERATORS, "")
    )
    return PersonalizationProfile.from_config(
        {
            CONF_PERSONALIZATION_VERSION: PERSONALIZATION_PROFILE_VERSION,
            CONF_PERSONALIZATION_ENABLED: user_input.get(
                CONF_PERSONALIZATION_ENABLED, False
            ),
            CONF_CONNECTOR_TYPE_IDS: connector_type_ids,
            CONF_PERSONALIZATION_MIN_POWER_KW: user_input.get(
                CONF_PERSONALIZATION_MIN_POWER_KW
            ),
            CONF_PREFERRED_OPERATORS: [
                reference.as_config() for reference in preferred_operators
            ],
            CONF_EXCLUDED_OPERATORS: [
                reference.as_config() for reference in excluded_operators
            ],
            CONF_MAXIMUM_PRICE: maximum_price,
            CONF_MAXIMUM_PRICE_CURRENCY: currency,
            CONF_RANKING_PRESET: user_input.get(
                CONF_RANKING_PRESET, PersonalizationRankingPreset.BALANCED.value
            ),
            CONF_CUSTOM_DISTANCE_WEIGHT: user_input.get(
                CONF_CUSTOM_DISTANCE_WEIGHT, 25.0
            ),
            CONF_CUSTOM_PRICE_WEIGHT: user_input.get(CONF_CUSTOM_PRICE_WEIGHT, 25.0),
            CONF_CUSTOM_AVAILABILITY_WEIGHT: user_input.get(
                CONF_CUSTOM_AVAILABILITY_WEIGHT, 25.0
            ),
            CONF_CUSTOM_POWER_WEIGHT: user_input.get(CONF_CUSTOM_POWER_WEIGHT, 25.0),
            CONF_ALLOW_FALLBACK: user_input.get(CONF_ALLOW_FALLBACK, True),
            CONF_UNKNOWN_DATA_POLICY: user_input.get(
                CONF_UNKNOWN_DATA_POLICY,
                PersonalizationUnknownDataPolicy.EXCLUDE.value,
            ),
        }
    )


def _show_form(
    flow: config_entries.ConfigFlow | config_entries.OptionsFlow,
    *,
    step_id: str,
    data_schema: FlowSchema,
    errors: dict[str, str] | None = None,
    description_placeholders: dict[str, str] | None = None,
) -> FlowResult:
    """Show a form using the schema library for the installed Core version."""
    return flow.async_show_form(
        step_id=step_id,
        data_schema=data_schema,
        errors=errors,
        description_placeholders=description_placeholders,
    )


class CurbChargeConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Set up a CurbCharge location and validate the provider connection."""

    VERSION = CONFIG_ENTRY_VERSION

    def __init__(self) -> None:
        """Initialize flow state."""
        self._location_source: str | None = None
        self._location_entity_id: str | None = None
        self._latitude: float | None = None
        self._longitude: float | None = None
        self._provider_id = PROVIDER_NDW_DOT_NL
        self._search_radius = DEFAULT_SEARCH_RADIUS_M
        self._max_stations = DEFAULT_MAX_STATIONS
        self._scan_interval = DEFAULT_SCAN_INTERVAL_MINUTES
        self._discovery_filters = DiscoveryFilterSettings()
        self._entry_name = ""

    def _update_entry_and_abort(
        self,
        entry: ConfigEntry,
        *,
        data: dict[str, Any],
        reason: str,
        unique_id: str | None = None,
    ) -> FlowResult:
        """Let an installed update listener reload an already-loaded entry."""
        if entry.update_listeners:
            if unique_id is None:
                self.hass.config_entries.async_update_entry(entry, data=data)
            else:
                self.hass.config_entries.async_update_entry(
                    entry, data=data, unique_id=unique_id
                )
            return self.async_abort(reason=reason)

        if unique_id is None:
            return self.async_update_reload_and_abort(entry, data=data, reason=reason)
        return self.async_update_reload_and_abort(
            entry, data=data, unique_id=unique_id, reason=reason
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Choose Home Assistant or manual coordinates."""
        if user_input is not None:
            self._location_source = user_input[CONF_LOCATION_SOURCE]
            if self._location_source == LOCATION_HOME:
                location = _home_location(self.hass)
                if location is None:
                    return _show_form(
                        self,
                        step_id="user",
                        data_schema=_location_source_schema(),
                        errors={"base": "location_not_configured"},
                    )
                self._latitude, self._longitude = location
                return await self.async_step_station_options()
            if self._location_source == LOCATION_ENTITY:
                return await self.async_step_entity_location()
            return await self.async_step_manual_location()

        return _show_form(self, step_id="user", data_schema=_location_source_schema())

    async def async_step_entity_location(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Select an entity with current valid coordinates."""
        if user_input is None:
            return _show_form(
                self,
                step_id="entity_location",
                data_schema=entity_location_schema(),
            )

        entity_id = user_input[CONF_LOCATION_ENTITY]
        location = resolve_location(
            self.hass,
            {
                CONF_LOCATION_SOURCE: LOCATION_ENTITY,
                CONF_LOCATION_ENTITY: entity_id,
            },
        )
        if location is None:
            return _show_form(
                self,
                step_id="entity_location",
                data_schema=entity_location_schema(entity_id),
                errors={"base": "invalid_entity_location"},
            )
        self._location_source = LOCATION_ENTITY
        self._location_entity_id = entity_id
        self._latitude, self._longitude = location
        return await self.async_step_station_options()

    async def async_step_reauth(
        self, _entry_data: dict[str, Any] | None = None
    ) -> FlowResult:
        """Ask for a replacement Belgium API token."""
        provider_id = (
            _entry_data.get(CONF_PROVIDER)
            if _entry_data is not None
            else self._get_reauth_entry().data.get(CONF_PROVIDER)
        )
        if provider_id == PROVIDER_ECO_MOVEMENT_BE:
            return await self.async_step_reauth_confirm()
        if provider_id in NOBIL_PROVIDER_IDS:
            return await self.async_step_nobil_reauth_confirm()
        if provider_id == PROVIDER_AFDC_US:
            return await self.async_step_afdc_reauth_confirm()
        if provider_id == PROVIDER_OPEN_CHARGE_MAP:
            return await self.async_step_openchargemap_reauth_confirm()
        return self.async_abort(reason="unsupported_provider")

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Validate and save a replacement Belgium API token."""
        entry = self._get_reauth_entry()
        if user_input is None:
            return _show_form(
                self,
                step_id="reauth_confirm",
                data_schema=belgium_credentials_schema(),
            )

        token = user_input[CONF_API_TOKEN]
        if not is_valid_belgium_api_token(token):
            return _show_form(
                self,
                step_id="reauth_confirm",
                data_schema=belgium_credentials_schema(),
                errors={"base": "invalid_api_token"},
            )

        options = {**entry.data, **entry.options}
        provider_id = options.get(CONF_PROVIDER, PROVIDER_NDW_DOT_NL)
        location = _entry_location(self.hass, entry.data)
        if provider_id != PROVIDER_ECO_MOVEMENT_BE:
            return self.async_abort(reason="unsupported_provider")
        if location is None:
            return self.async_abort(reason="location_not_configured")

        try:
            provider = create_provider(
                provider_id, async_get_clientsession(self.hass), self.hass, token
            )
            await provider.async_validate_connection(
                location[0],
                location[1],
                int(options.get(CONF_SEARCH_RADIUS, DEFAULT_SEARCH_RADIUS_M)),
            )
        except ChargingProviderError as err:
            return _show_form(
                self,
                step_id="reauth_confirm",
                data_schema=belgium_credentials_schema(),
                errors={"base": _flow_error(err)},
            )

        data = dict(entry.data)
        data[CONF_API_TOKEN] = token
        return self._update_entry_and_abort(
            entry,
            data=data,
            reason="reauth_successful",
        )

    async def async_step_nobil_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Validate and save a replacement NOBIL API key."""
        entry = self._get_reauth_entry()
        if user_input is None:
            return _show_form(
                self,
                step_id="nobil_reauth_confirm",
                data_schema=nobil_credentials_schema(),
                description_placeholders={"nobil_api_url": NOBIL_API_KEY_INFO_URL},
            )

        api_key = user_input[CONF_API_TOKEN]
        if not is_valid_nobil_api_key(api_key):
            return _show_form(
                self,
                step_id="nobil_reauth_confirm",
                data_schema=nobil_credentials_schema(),
                errors={"base": "invalid_nobil_api_key"},
                description_placeholders={"nobil_api_url": NOBIL_API_KEY_INFO_URL},
            )

        options = {**entry.data, **entry.options}
        provider_id = options.get(CONF_PROVIDER, PROVIDER_NDW_DOT_NL)
        location = _entry_location(self.hass, entry.data)
        if provider_id not in NOBIL_PROVIDER_IDS:
            return self.async_abort(reason="unsupported_provider")
        if location is None:
            return self.async_abort(reason="location_not_configured")

        try:
            provider = create_provider(
                provider_id,
                async_get_clientsession(self.hass),
                self.hass,
                api_key,
            )
            await provider.async_validate_connection(
                location[0],
                location[1],
                int(options.get(CONF_SEARCH_RADIUS, DEFAULT_SEARCH_RADIUS_M)),
            )
        except ChargingProviderError as err:
            return _show_form(
                self,
                step_id="nobil_reauth_confirm",
                data_schema=nobil_credentials_schema(),
                errors={"base": _flow_error(err)},
                description_placeholders={"nobil_api_url": NOBIL_API_KEY_INFO_URL},
            )

        data = dict(entry.data)
        data[CONF_API_TOKEN] = api_key
        return self._update_entry_and_abort(
            entry,
            data=data,
            reason="nobil_reauth_successful",
        )

    async def async_step_openchargemap_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Validate a replacement key without changing the saved search identity."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            api_key = user_input[CONF_API_TOKEN]
            if not is_valid_openchargemap_api_key(api_key):
                errors["base"] = "invalid_openchargemap_api_key"
            else:
                options = {**entry.data, **entry.options}
                if options.get(CONF_PROVIDER) != PROVIDER_OPEN_CHARGE_MAP:
                    return self.async_abort(reason="unsupported_provider")
                location = _entry_location(self.hass, entry.data)
                if location is None:
                    return self.async_abort(reason="location_not_configured")
                try:
                    provider = create_provider(
                        PROVIDER_OPEN_CHARGE_MAP,
                        async_get_clientsession(self.hass),
                        self.hass,
                        api_key,
                    )
                    await provider.async_validate_connection(
                        *location,
                        int(options.get(CONF_SEARCH_RADIUS, DEFAULT_SEARCH_RADIUS_M)),
                    )
                except ChargingProviderError as err:
                    errors["base"] = _flow_error(err)
                else:
                    return self._update_entry_and_abort(
                        entry,
                        data={**entry.data, CONF_API_TOKEN: api_key},
                        reason="openchargemap_reauth_successful",
                    )
        return _show_form(
            self,
            step_id="openchargemap_reauth_confirm",
            data_schema=openchargemap_credentials_schema(),
            errors=errors,
            description_placeholders={
                "openchargemap_api_url": OPEN_CHARGE_MAP_API_KEY_URL
            },
        )

    async def async_step_afdc_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Validate and save a replacement AFDC/NLR API key."""
        entry = self._get_reauth_entry()
        placeholders = {"afdc_api_url": AFDC_API_KEY_SIGNUP_URL}
        if user_input is None:
            return _show_form(
                self,
                step_id="afdc_reauth_confirm",
                data_schema=afdc_credentials_schema(),
                description_placeholders=placeholders,
            )

        api_key = user_input[CONF_API_TOKEN]
        if not is_valid_afdc_api_key(api_key):
            return _show_form(
                self,
                step_id="afdc_reauth_confirm",
                data_schema=afdc_credentials_schema(),
                errors={"base": "invalid_afdc_api_key"},
                description_placeholders=placeholders,
            )

        options = {**entry.data, **entry.options}
        provider_id = options.get(CONF_PROVIDER, PROVIDER_NDW_DOT_NL)
        location = _entry_location(self.hass, entry.data)
        if provider_id != PROVIDER_AFDC_US:
            return self.async_abort(reason="unsupported_provider")
        if location is None:
            return self.async_abort(reason="location_not_configured")

        try:
            provider = create_provider(
                provider_id,
                async_get_clientsession(self.hass),
                self.hass,
                api_key,
            )
            await provider.async_validate_connection(
                location[0],
                location[1],
                int(options.get(CONF_SEARCH_RADIUS, DEFAULT_SEARCH_RADIUS_M)),
            )
        except ChargingProviderError as err:
            return _show_form(
                self,
                step_id="afdc_reauth_confirm",
                data_schema=afdc_credentials_schema(),
                errors={"base": _flow_error(err)},
                description_placeholders=placeholders,
            )

        data = dict(entry.data)
        data[CONF_API_TOKEN] = api_key
        return self._update_entry_and_abort(
            entry,
            data=data,
            reason="afdc_reauth_successful",
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Allow a user to change the configured search location."""
        entry = self._get_reconfigure_entry()
        if user_input is None:
            return _show_form(
                self,
                step_id="reconfigure",
                data_schema=_location_source_schema(
                    entry.data.get(CONF_LOCATION_SOURCE, LOCATION_HOME)
                ),
            )

        self._location_source = user_input[CONF_LOCATION_SOURCE]
        if self._location_source == LOCATION_HOME:
            location = _home_location(self.hass)
            if location is None:
                return _show_form(
                    self,
                    step_id="reconfigure",
                    data_schema=_location_source_schema(LOCATION_HOME),
                    errors={"base": "location_not_configured"},
                )
            self._latitude, self._longitude = location
            return await self._async_save_reconfigured_location(entry)
        if self._location_source == LOCATION_ENTITY:
            return await self.async_step_reconfigure_entity_location()

        stored_latitude = entry.data.get(CONF_LATITUDE)
        stored_longitude = entry.data.get(CONF_LONGITUDE)
        current_location: tuple[float, float] | None
        if (
            entry.data.get(CONF_LOCATION_SOURCE) == LOCATION_MANUAL
            and isinstance(stored_latitude, (int, float))
            and not isinstance(stored_latitude, bool)
            and isinstance(stored_longitude, (int, float))
            and not isinstance(stored_longitude, bool)
            and _valid_coordinates(float(stored_latitude), float(stored_longitude))
        ):
            current_location = (float(stored_latitude), float(stored_longitude))
        else:
            current_location = _home_location(self.hass)
        self._latitude, self._longitude = (
            current_location if current_location is not None else (None, None)
        )
        return _show_form(
            self,
            step_id="reconfigure_manual_location",
            data_schema=manual_location_schema(self._latitude, self._longitude),
        )

    async def async_step_reconfigure_entity_location(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> FlowResult:
        """Select or replace an Entity search location during reconfigure."""
        entry = self._get_reconfigure_entry()
        if user_input is None:
            default_entity_id = entry.data.get(CONF_LOCATION_ENTITY)
            return _show_form(
                self,
                step_id="reconfigure_entity_location",
                data_schema=entity_location_schema(default_entity_id),
            )

        entity_id = user_input[CONF_LOCATION_ENTITY]
        location = resolve_location(
            self.hass,
            {
                CONF_LOCATION_SOURCE: LOCATION_ENTITY,
                CONF_LOCATION_ENTITY: entity_id,
            },
        )
        if location is None:
            return _show_form(
                self,
                step_id="reconfigure_entity_location",
                data_schema=entity_location_schema(entity_id),
                errors={"base": "invalid_entity_location"},
            )
        self._location_source = LOCATION_ENTITY
        self._location_entity_id = entity_id
        self._latitude, self._longitude = location
        return await self._async_save_reconfigured_location(entry)

    async def async_step_reconfigure_manual_location(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Collect replacement coordinates for a manual search location."""
        if user_input is None:
            return self.async_abort(reason="location_not_configured")

        latitude = float(user_input[CONF_LATITUDE])
        longitude = float(user_input[CONF_LONGITUDE])
        if not _valid_coordinates(latitude, longitude):
            return _show_form(
                self,
                step_id="reconfigure_manual_location",
                data_schema=manual_location_schema(latitude, longitude),
                errors={"base": "invalid_location"},
            )
        self._location_source = LOCATION_MANUAL
        self._latitude = latitude
        self._longitude = longitude
        return await self._async_save_reconfigured_location(
            self._get_reconfigure_entry()
        )

    async def _async_save_reconfigured_location(self, entry: ConfigEntry) -> FlowResult:
        """Validate a replacement location and update the existing entry."""
        assert self._location_source is not None
        assert self._latitude is not None
        assert self._longitude is not None

        options = {**entry.data, **entry.options}
        provider_id = options.get(CONF_PROVIDER, PROVIDER_NDW_DOT_NL)
        radius = int(options.get(CONF_SEARCH_RADIUS, DEFAULT_SEARCH_RADIUS_M))
        try:
            provider = create_provider(
                provider_id,
                async_get_clientsession(self.hass),
                self.hass,
                entry.data.get(CONF_API_TOKEN),
            )
            await provider.async_validate_connection(
                self._latitude, self._longitude, radius
            )
        except ChargingProviderError as err:
            if self._location_source == LOCATION_MANUAL:
                return _show_form(
                    self,
                    step_id="reconfigure_manual_location",
                    data_schema=manual_location_schema(self._latitude, self._longitude),
                    errors={"base": _flow_error(err)},
                )
            if self._location_source == LOCATION_ENTITY:
                assert self._location_entity_id is not None
                return _show_form(
                    self,
                    step_id="reconfigure_entity_location",
                    data_schema=entity_location_schema(self._location_entity_id),
                    errors={"base": _flow_error(err)},
                )
            return _show_form(
                self,
                step_id="reconfigure",
                data_schema=_location_source_schema(LOCATION_HOME),
                errors={"base": _flow_error(err)},
            )

        if self._location_source == LOCATION_ENTITY:
            assert self._location_entity_id is not None
            new_unique_id = _config_unique_id_entity(
                provider_id, self._location_entity_id, radius
            )
        else:
            new_unique_id = _config_unique_id(
                provider_id, self._latitude, self._longitude, radius
            )
        if new_unique_id != entry.unique_id:
            await self.async_set_unique_id(new_unique_id)
            self._abort_if_unique_id_configured()

        data = dict(entry.data)
        data[CONF_LOCATION_SOURCE] = self._location_source
        if self._location_source == LOCATION_MANUAL:
            data[CONF_LATITUDE] = self._latitude
            data[CONF_LONGITUDE] = self._longitude
        else:
            data.pop(CONF_LATITUDE, None)
            data.pop(CONF_LONGITUDE, None)
        if self._location_source == LOCATION_ENTITY:
            assert self._location_entity_id is not None
            data[CONF_LOCATION_ENTITY] = self._location_entity_id
        else:
            data.pop(CONF_LOCATION_ENTITY, None)
        return self._update_entry_and_abort(
            entry,
            unique_id=new_unique_id,
            data=data,
            reason="reconfigure_successful",
        )

    async def async_step_manual_location(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Collect and validate manual coordinates."""
        if user_input is not None:
            latitude = float(user_input[CONF_LATITUDE])
            longitude = float(user_input[CONF_LONGITUDE])
            if not _valid_coordinates(latitude, longitude):
                return _show_form(
                    self,
                    step_id="manual_location",
                    data_schema=manual_location_schema(),
                    errors={"base": "invalid_location"},
                )
            self._latitude = latitude
            self._longitude = longitude
            return await self.async_step_station_options()

        return _show_form(
            self, step_id="manual_location", data_schema=manual_location_schema()
        )

    async def async_step_station_options(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Configure search limits and verify the provider before saving."""
        if user_input is not None:
            if (
                self._latitude is None
                or self._longitude is None
                or not _valid_coordinates(self._latitude, self._longitude)
            ):
                return self.async_abort(reason="location_not_configured")

            provider_id = user_input[CONF_PROVIDER]
            radius = int(user_input[CONF_SEARCH_RADIUS])
            max_stations = int(user_input[CONF_MAX_STATIONS])
            self._scan_interval = int(user_input[CONF_SCAN_INTERVAL])
            self._entry_name = normalize_entry_name(user_input.get(CONF_ENTRY_NAME, ""))
            self._provider_id = provider_id
            self._search_radius = radius
            self._max_stations = max_stations
            if self._location_source == LOCATION_ENTITY:
                assert self._location_entity_id is not None
                unique_id = _config_unique_id_entity(
                    provider_id, self._location_entity_id, radius
                )
            else:
                unique_id = _config_unique_id(
                    provider_id, self._latitude, self._longitude, radius
                )
            await self.async_set_unique_id(unique_id)
            self._abort_if_unique_id_configured()

            if provider_id == PROVIDER_ECO_MOVEMENT_BE:
                return await self.async_step_belgium_credentials()
            if provider_id in NOBIL_PROVIDER_IDS:
                return await self.async_step_nobil_credentials()
            if provider_id == PROVIDER_AFDC_US:
                return await self.async_step_afdc_credentials()
            if provider_id == PROVIDER_OPEN_CHARGE_MAP:
                return await self.async_step_openchargemap_credentials()
            if provider_id == PROVIDER_NDW_DOT_NL:
                return await self.async_step_discovery_filters()
            return await self._async_validate_and_create_entry()

        return _show_form(
            self,
            step_id="station_options",
            data_schema=station_options_schema(
                scan_interval_minutes=self._scan_interval,
                radius=self._search_radius,
                max_stations=self._max_stations,
                provider_id=self._provider_id,
                entry_name=self._entry_name,
            ),
        )

    async def async_step_discovery_filters(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Configure the optional NDW connector-group filters."""
        if user_input is not None:
            try:
                self._discovery_filters = DiscoveryFilterSettings.from_config(
                    user_input
                )
            except ValueError:
                return _show_form(
                    self,
                    step_id="discovery_filters",
                    data_schema=vol.Schema(
                        _discovery_filter_fields(self._discovery_filters)
                    ),
                    errors={"base": "invalid_discovery_filters"},
                )
            return await self._async_validate_and_create_entry()

        return _show_form(
            self,
            step_id="discovery_filters",
            data_schema=vol.Schema(_discovery_filter_fields(self._discovery_filters)),
        )

    async def async_step_belgium_credentials(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Collect and validate the Belgium API token."""
        if user_input is None:
            return _show_form(
                self,
                step_id="belgium_credentials",
                data_schema=belgium_credentials_schema(),
            )

        token = user_input[CONF_API_TOKEN]
        if not is_valid_belgium_api_token(token):
            return _show_form(
                self,
                step_id="belgium_credentials",
                data_schema=belgium_credentials_schema(),
                errors={"base": "invalid_api_token"},
            )
        return await self._async_validate_and_create_entry(token)

    async def async_step_nobil_credentials(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Collect and validate the end user's NOBIL API key."""
        if user_input is None:
            return _show_form(
                self,
                step_id="nobil_credentials",
                data_schema=nobil_credentials_schema(),
                description_placeholders={"nobil_api_url": NOBIL_API_KEY_INFO_URL},
            )

        api_key = user_input[CONF_API_TOKEN]
        if not is_valid_nobil_api_key(api_key):
            return _show_form(
                self,
                step_id="nobil_credentials",
                data_schema=nobil_credentials_schema(),
                errors={"base": "invalid_nobil_api_key"},
                description_placeholders={"nobil_api_url": NOBIL_API_KEY_INFO_URL},
            )
        return await self._async_validate_and_create_entry(api_key)

    async def async_step_afdc_credentials(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Collect and validate the user's AFDC/NLR API key."""
        placeholders = {"afdc_api_url": AFDC_API_KEY_SIGNUP_URL}
        if user_input is None:
            return _show_form(
                self,
                step_id="afdc_credentials",
                data_schema=afdc_credentials_schema(),
                description_placeholders=placeholders,
            )

        api_key = user_input[CONF_API_TOKEN]
        if not is_valid_afdc_api_key(api_key):
            return _show_form(
                self,
                step_id="afdc_credentials",
                data_schema=afdc_credentials_schema(),
                errors={"base": "invalid_afdc_api_key"},
                description_placeholders=placeholders,
            )
        return await self._async_validate_and_create_entry(api_key)

    async def async_step_openchargemap_credentials(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Collect the user's key for the global directory provider."""
        if user_input is not None:
            api_key = user_input[CONF_API_TOKEN]
            if is_valid_openchargemap_api_key(api_key):
                return await self._async_validate_and_create_entry(api_key)
            errors = {"base": "invalid_openchargemap_api_key"}
        else:
            errors = {}
        return _show_form(
            self,
            step_id="openchargemap_credentials",
            data_schema=openchargemap_credentials_schema(),
            errors=errors,
            description_placeholders={
                "openchargemap_api_url": OPEN_CHARGE_MAP_API_KEY_URL
            },
        )

    async def _async_validate_and_create_entry(
        self, token: str | None = None
    ) -> FlowResult:
        """Validate the selected provider and create the config entry."""
        assert self._latitude is not None
        assert self._longitude is not None
        assert self._location_source is not None

        try:
            provider = create_provider(
                self._provider_id,
                async_get_clientsession(self.hass),
                self.hass,
                token,
            )
            await provider.async_validate_connection(
                self._latitude, self._longitude, self._search_radius
            )
        except ChargingProviderError as err:
            if self._provider_id == PROVIDER_OPEN_CHARGE_MAP:
                return _show_form(
                    self,
                    step_id="openchargemap_credentials",
                    data_schema=openchargemap_credentials_schema(),
                    errors={"base": _flow_error(err)},
                    description_placeholders={
                        "openchargemap_api_url": OPEN_CHARGE_MAP_API_KEY_URL
                    },
                )
            if self._provider_id == PROVIDER_ECO_MOVEMENT_BE:
                return _show_form(
                    self,
                    step_id="belgium_credentials",
                    data_schema=belgium_credentials_schema(),
                    errors={"base": _flow_error(err)},
                )
            if self._provider_id in NOBIL_PROVIDER_IDS:
                return _show_form(
                    self,
                    step_id="nobil_credentials",
                    data_schema=nobil_credentials_schema(),
                    errors={"base": _flow_error(err)},
                    description_placeholders={"nobil_api_url": NOBIL_API_KEY_INFO_URL},
                )
            if self._provider_id == PROVIDER_AFDC_US:
                return _show_form(
                    self,
                    step_id="afdc_credentials",
                    data_schema=afdc_credentials_schema(),
                    errors={"base": _flow_error(err)},
                    description_placeholders={"afdc_api_url": AFDC_API_KEY_SIGNUP_URL},
                )
            if self._provider_id == PROVIDER_NDW_DOT_NL:
                return _show_form(
                    self,
                    step_id="discovery_filters",
                    data_schema=vol.Schema(
                        _discovery_filter_fields(self._discovery_filters)
                    ),
                    errors={"base": _flow_error(err)},
                )
            return _show_form(
                self,
                step_id="station_options",
                data_schema=station_options_schema(
                    scan_interval_minutes=self._scan_interval,
                    radius=self._search_radius,
                    max_stations=self._max_stations,
                    provider_id=self._provider_id,
                    entry_name=self._entry_name,
                ),
                errors={"base": _flow_error(err)},
            )

        data: dict[str, Any] = {
            CONF_LOCATION_SOURCE: self._location_source,
            CONF_PROVIDER: self._provider_id,
            CONF_SEARCH_RADIUS: self._search_radius,
            CONF_MAX_STATIONS: self._max_stations,
            CONF_SCAN_INTERVAL: self._scan_interval,
        }
        if self._location_source == LOCATION_MANUAL:
            data[CONF_LATITUDE] = self._latitude
            data[CONF_LONGITUDE] = self._longitude
        elif self._location_source == LOCATION_ENTITY:
            assert self._location_entity_id is not None
            data[CONF_LOCATION_ENTITY] = self._location_entity_id
        if self._provider_id == PROVIDER_NDW_DOT_NL:
            data.update(self._discovery_filters.as_config())
        if token is not None:
            data[CONF_API_TOKEN] = token
        entry_data = {**data, CONF_ENTRY_NAME: self._entry_name}
        return self.async_create_entry(
            title=entry_title(self.hass, entry_data),
            data=data,
            options={CONF_ENTRY_NAME: self._entry_name},
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: ConfigEntry,
    ) -> CurbChargeOptionsFlow:
        """Create the options flow."""
        return CurbChargeOptionsFlow()


class CurbChargeOptionsFlow(config_entries.OptionsFlow):
    """Edit general, personalization, and EV estimate settings."""

    async def async_step_init(
        self, _user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Show the options menu or surface malformed saved settings."""
        try:
            self._saved_personalization_profile()
        except ValueError:
            return await self.async_step_personalization()
        try:
            self._saved_ev_estimate_settings()
        except ValueError:
            return await self.async_step_ev_estimates()
        try:
            self._saved_stop_cost_settings()
        except ValueError:
            return await self.async_step_stop_costs()
        return self.async_show_menu(
            step_id="init",
            menu_options=["general", "personalization", "ev_estimates", "stop_costs"],
        )

    def _saved_personalization_profile(self) -> PersonalizationProfile:
        return PersonalizationProfile.from_config(
            self.config_entry.options.get(CONF_PERSONALIZATION)
        )

    def _saved_ev_estimate_settings(self) -> EVEstimateSettings:
        return EVEstimateSettings.from_config(
            self.config_entry.options.get(CONF_EV_ESTIMATES)
        )

    def _saved_stop_cost_settings(self) -> StopCostSettings:
        return StopCostSettings.from_config(
            self.config_entry.options.get(CONF_STOP_COSTS)
        )

    async def async_step_general(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Save general options or show their current values."""
        defaults = {**self.config_entry.data, **self.config_entry.options}
        provider_id = defaults.get(CONF_PROVIDER, PROVIDER_NDW_DOT_NL)
        if provider_id not in SUPPORTED_PROVIDER_IDS:
            provider_id = PROVIDER_NDW_DOT_NL
        saved_profile = self._saved_personalization_profile()
        saved_ev_estimates = self._saved_ev_estimate_settings()
        saved_favourites = parse_favourite_references(
            defaults.get(CONF_FAVOURITES, []), provider_id
        )
        favourite_options, favourite_references = _favourite_selector_options(
            getattr(self.config_entry, "runtime_data", None), saved_favourites
        )

        if user_input is not None:
            try:
                discovery_filters = (
                    DiscoveryFilterSettings.from_config(user_input)
                    if provider_id == PROVIDER_NDW_DOT_NL
                    else None
                )
            except ValueError:
                return _show_form(
                    self,
                    step_id="general",
                    data_schema=options_schema(
                        defaults, favourite_options=favourite_options
                    ),
                    errors={"base": "invalid_discovery_filters"},
                )
            try:
                favourites = _selected_favourites(
                    user_input.get(CONF_FAVOURITES),
                    favourite_references,
                    saved_favourites,
                    getattr(self.config_entry, "runtime_data", None),
                )
            except ValueError:
                return _show_form(
                    self,
                    step_id="general",
                    data_schema=options_schema(
                        defaults, favourite_options=favourite_options
                    ),
                    errors={"base": "invalid_favourites"},
                )
            data = {
                CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL]),
                CONF_SEARCH_RADIUS: int(user_input[CONF_SEARCH_RADIUS]),
                CONF_MAX_STATIONS: int(user_input[CONF_MAX_STATIONS]),
                CONF_PROVIDER: user_input[CONF_PROVIDER],
                CONF_ENTRY_NAME: normalize_entry_name(
                    user_input.get(CONF_ENTRY_NAME, "")
                ),
                CONF_INCLUDE_UNKNOWN: user_input[CONF_INCLUDE_UNKNOWN],
                CONF_DEVICE_TRACKERS: user_input.get(
                    CONF_DEVICE_TRACKERS, DEFAULT_DEVICE_TRACKERS
                ),
                CONF_NOTIFY_ON_ERROR: user_input.get(
                    CONF_NOTIFY_ON_ERROR,
                    defaults.get(CONF_NOTIFY_ON_ERROR, DEFAULT_NOTIFY_ON_ERROR),
                ),
                CONF_FAVOURITES: [favourite.as_config() for favourite in favourites],
            }
            if CONF_PERSONALIZATION in self.config_entry.options:
                data[CONF_PERSONALIZATION] = saved_profile.as_config()
            if CONF_EV_ESTIMATES in self.config_entry.options:
                data[CONF_EV_ESTIMATES] = saved_ev_estimates.as_config()
            if CONF_STOP_COSTS in self.config_entry.options:
                data[CONF_STOP_COSTS] = self._saved_stop_cost_settings().as_config()
            if discovery_filters is not None:
                data.update(discovery_filters.as_config())
            if defaults.get(CONF_LOCATION_SOURCE) == LOCATION_ENTITY:
                data[CONF_LOCATION_MOVEMENT_THRESHOLD] = int(
                    user_input.get(
                        CONF_LOCATION_MOVEMENT_THRESHOLD,
                        defaults.get(
                            CONF_LOCATION_MOVEMENT_THRESHOLD,
                            DEFAULT_LOCATION_MOVEMENT_THRESHOLD_M,
                        ),
                    )
                )
            if not data[CONF_NOTIFY_ON_ERROR]:
                async_dismiss_error_notifications(self.hass, self.config_entry.entry_id)
            return self.async_create_entry(title="", data=data)

        return _show_form(
            self,
            step_id="general",
            data_schema=options_schema(defaults, favourite_options=favourite_options),
        )

    async def async_step_ev_estimates(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Validate and save optional vehicle inputs for charge estimates."""
        try:
            settings = self._saved_ev_estimate_settings()
            saved_settings_invalid = False
        except ValueError:
            settings = EVEstimateSettings()
            saved_settings_invalid = True

        defaults = {**self.config_entry.data, **self.config_entry.options}
        favourites = parse_favourite_references(
            defaults.get(CONF_FAVOURITES, []),
            defaults.get(CONF_PROVIDER, PROVIDER_NDW_DOT_NL),
        )
        favourite_ids = {favourite.provider_id for favourite in favourites}
        favourite_options, _references = _favourite_selector_options(
            getattr(self.config_entry, "runtime_data", None), favourites
        )
        favourite_options = [
            option for option in favourite_options if option["value"] in favourite_ids
        ]
        if user_input is not None:
            try:
                settings = _ev_estimate_settings_from_input(user_input)
                if not set(settings.departure_favourite_ids) <= favourite_ids:
                    raise ValueError("Departure goals may only use saved favorites")
                if settings.departure_entity is not None:
                    departure = self.hass.states.get(settings.departure_entity)
                    domain = settings.departure_entity.split(".")[0]
                    if (
                        departure is None
                        or (
                            domain == "input_datetime"
                            and departure.attributes.get("has_time") is not True
                        )
                        or (
                            domain == "sensor"
                            and departure.attributes.get("device_class") != "timestamp"
                        )
                    ):
                        raise ValueError("Select a timestamp or a helper with a time")
            except ValueError:
                return _show_form(
                    self,
                    step_id="ev_estimates",
                    data_schema=ev_estimates_schema(settings, favourite_options),
                    errors={"base": "invalid_ev_estimate_settings"},
                )
            options = dict(self.config_entry.options)
            options[CONF_EV_ESTIMATES] = settings.as_config()
            return self.async_create_entry(title="", data=options)

        return _show_form(
            self,
            step_id="ev_estimates",
            data_schema=ev_estimates_schema(settings, favourite_options),
            errors=(
                {"base": "invalid_saved_ev_estimate_settings"}
                if saved_settings_invalid
                else None
            ),
        )

    async def async_step_stop_costs(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Save selections, optionally editing one favorite's personal prices."""
        errors = {}
        try:
            settings = self._saved_stop_cost_settings()
        except ValueError:
            settings = StopCostSettings()
            errors["base"] = "invalid_saved_stop_cost_settings"
        defaults = {**self.config_entry.data, **self.config_entry.options}
        favourites = parse_favourite_references(
            defaults.get(CONF_FAVOURITES, []),
            defaults.get(CONF_PROVIDER, PROVIDER_NDW_DOT_NL),
        )
        favourite_ids = {favourite.provider_id for favourite in favourites}
        options, _references = _favourite_selector_options(
            getattr(self.config_entry, "runtime_data", None), favourites
        )
        options = [option for option in options if option["value"] in favourite_ids]
        if user_input is not None:
            try:
                settings = StopCostSettings.from_config(
                    {
                        "favourite_ids": user_input.get("favourite_ids", []),
                        "extra_stay_minutes": user_input.get("extra_stay_minutes", 0),
                        "overrides": settings.as_config()["overrides"],
                    }
                )
                edit = user_input.get("edit_favourite")
                if not set(settings.favourite_ids) <= favourite_ids or (
                    edit is not None and edit not in settings.favourite_ids
                ):
                    raise ValueError("Choose saved favorites selected for comparison")
            except ValueError:
                errors = {"base": "invalid_stop_cost_settings"}
            else:
                self._pending_stop_costs = settings
                if edit is not None:
                    self._stop_cost_favourite = edit
                    return await self.async_step_stop_cost_override()
                return self._save_stop_costs(settings)
        return _show_form(
            self,
            step_id="stop_costs",
            data_schema=stop_costs_schema(settings, options),
            errors=errors,
        )

    async def async_step_stop_cost_override(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Validate or clear the rules for the selected stable favorite."""
        settings = self._pending_stop_costs
        station_id = self._stop_cost_favourite
        rule = settings.overrides.get(station_id, StopCostOverride())
        errors = {}
        if user_input is not None:
            try:
                clear = user_input.get("clear_overrides", False)
                if not isinstance(clear, bool):
                    raise ValueError("Clear overrides must be a boolean")
                rule = (
                    StopCostOverride()
                    if clear
                    else StopCostOverride.from_config(
                        {
                            key: value
                            for key, value in user_input.items()
                            if key != "clear_overrides"
                        }
                    )
                )
            except ValueError:
                errors["base"] = "invalid_stop_cost_override"
            else:
                overrides = dict(settings.overrides)
                if rule == StopCostOverride():
                    overrides.pop(station_id, None)
                else:
                    overrides[station_id] = rule
                return self._save_stop_costs(
                    StopCostSettings(
                        settings.favourite_ids, settings.extra_stay_minutes, overrides
                    )
                )
        return _show_form(
            self,
            step_id="stop_cost_override",
            data_schema=stop_cost_override_schema(rule),
            errors=errors,
            description_placeholders={"station": station_id},
        )

    def _save_stop_costs(self, settings: StopCostSettings) -> FlowResult:
        options = dict(self.config_entry.options)
        options[CONF_STOP_COSTS] = settings.as_config()
        return self.async_create_entry(title="", data=options)

    async def async_step_personalization(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Validate and save the optional personalization profile."""
        try:
            profile = self._saved_personalization_profile()
            saved_profile_invalid = False
        except ValueError:
            profile = PersonalizationProfile()
            saved_profile_invalid = True

        if user_input is not None:
            try:
                profile = _personalization_profile_from_input(user_input)
            except ValueError:
                return _show_form(
                    self,
                    step_id="personalization",
                    data_schema=personalization_schema(profile),
                    errors={"base": "invalid_personalization_profile"},
                )
            options = dict(self.config_entry.options)
            options[CONF_PERSONALIZATION] = profile.as_config()
            return self.async_create_entry(title="", data=options)

        return _show_form(
            self,
            step_id="personalization",
            data_schema=personalization_schema(profile),
            errors=(
                {"base": "invalid_saved_personalization_profile"}
                if saved_profile_invalid
                else None
            ),
        )


def _favourite_selector_options(
    coordinator: CurbChargeCoordinator | None,
    saved_favourites: tuple[FavouriteStationReference, ...],
) -> tuple[list[selector.SelectOptionDict], dict[str, FavouriteStationReference]]:
    """Build human-readable options while retaining saved out-of-radius entries."""
    references = {favourite.provider_id: favourite for favourite in saved_favourites}
    labels = {
        favourite.provider_id: favourite.provider_id for favourite in saved_favourites
    }
    if coordinator is not None:
        for station in (coordinator.data or {}).values():
            if station.is_stale:
                continue
            references[station.provider_id] = _favourite_reference(station)
            labels[station.provider_id] = _favourite_label(station)

    counts: dict[str, int] = {}
    for label in labels.values():
        counts[label] = counts.get(label, 0) + 1
    options: list[selector.SelectOptionDict] = [
        {
            "value": provider_id,
            "label": (f"{label} ({provider_id[-6:]})" if counts[label] > 1 else label),
        }
        for provider_id, label in sorted(
            labels.items(), key=lambda item: (item[1].casefold(), item[0])
        )
    ]
    return options, references


def _favourite_reference(station: ChargingStation) -> FavouriteStationReference:
    return FavouriteStationReference.from_station(station)


def _favourite_label(station: ChargingStation) -> str:
    """Describe a station by its address/name and distance, not its raw ID."""
    label = station.address or station.name
    if station.name != label:
        label = f"{label} - {station.name}"
    if station.operator:
        label = f"{label} - {station.operator}"
    if station.distance_m is not None:
        label = f"{label} ({station.distance_m} m)"
    return label


def _selected_favourites(
    selected_ids: object,
    available_references: dict[str, FavouriteStationReference],
    saved_favourites: tuple[FavouriteStationReference, ...],
    coordinator: CurbChargeCoordinator | None,
) -> tuple[FavouriteStationReference, ...]:
    """Resolve selector values and reject selections no longer present."""
    if not isinstance(selected_ids, list) or any(
        not isinstance(provider_id, str) for provider_id in selected_ids
    ):
        raise ValueError("Favourite selection must be a list of station IDs")
    if len(set(selected_ids)) != len(selected_ids):
        raise ValueError("Favourite selection contains duplicate station IDs")

    saved_ids = {favourite.provider_id for favourite in saved_favourites}
    current_ids = (
        {
            station.provider_id
            for station in (coordinator.data or {}).values()
            if not station.is_stale
        }
        if coordinator is not None
        else set()
    )
    favourites: list[FavouriteStationReference] = []
    for provider_id in selected_ids:
        favourite = available_references.get(provider_id)
        if favourite is None or (
            provider_id not in saved_ids and provider_id not in current_ids
        ):
            raise ValueError("Selected favourite is no longer available")
        favourites.append(favourite)
    return tuple(favourites)


def _location_source_schema(
    default: str = LOCATION_HOME,
) -> FlowSchema:
    return vol.Schema(
        {
            vol.Required(
                CONF_LOCATION_SOURCE, default=default
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[LOCATION_HOME, LOCATION_MANUAL, LOCATION_ENTITY],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                    translation_key="location_source",
                )
            )
        }
    )


def _home_location(hass: HomeAssistant) -> tuple[float, float] | None:
    return resolve_location(hass, {CONF_LOCATION_SOURCE: LOCATION_HOME})


def _entry_location(
    hass: HomeAssistant, data: Mapping[str, Any]
) -> tuple[float, float] | None:
    """Return the config entry's current home, manual, or entity location."""
    return resolve_location(hass, data)


def _valid_coordinates(latitude: float, longitude: float) -> bool:
    return valid_coordinates(latitude, longitude) is not None


def _config_unique_id(
    provider: str, latitude: float, longitude: float, radius: int
) -> str:
    area_digest = hashlib.sha256(
        f"{latitude:.6f},{longitude:.6f},{radius}".encode()
    ).hexdigest()[:16]
    return f"{provider}_{area_digest}"


def _config_unique_id_entity(provider: str, entity_id: str, radius: int) -> str:
    entity_digest = hashlib.sha256(f"entity:{entity_id}:{radius}".encode()).hexdigest()[
        :16
    ]
    return f"{provider}_entity_{entity_digest}"


def _flow_error(error: ChargingProviderError) -> str:
    if isinstance(error, AuthenticationError):
        return "auth"
    if isinstance(error, ProviderRateLimitError):
        return "rate_limited"
    if isinstance(error, InvalidProviderResponseError):
        return "invalid_response"
    if isinstance(error, UnsupportedLocationError):
        return "invalid_location"
    if isinstance(error, UnsupportedProviderError):
        return "unsupported_provider"
    if isinstance(error, ProviderConnectionError):
        return "cannot_connect"
    return "cannot_connect"
