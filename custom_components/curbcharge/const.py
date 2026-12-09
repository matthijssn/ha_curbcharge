"""Constants for the CurbCharge integration."""

from datetime import timedelta

from homeassistant.const import Platform

DOMAIN = "curbcharge"
CONFIG_ENTRY_VERSION = 3
PLATFORMS = (Platform.BINARY_SENSOR, Platform.SENSOR)
OPTIONAL_PLATFORMS = (Platform.DEVICE_TRACKER,)

CONF_LOCATION_SOURCE = "location_source"
CONF_LOCATION_ENTITY = "location_entity"
CONF_LOCATION_MOVEMENT_THRESHOLD = "location_movement_threshold"
CONF_ENTRY_NAME = "entry_name"
CONF_PROVIDER = "provider"
CONF_API_TOKEN = "api_token"
CONF_SEARCH_RADIUS = "search_radius"
CONF_MAX_STATIONS = "max_stations"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_INCLUDE_UNKNOWN = "include_unknown"
CONF_DEVICE_TRACKERS = "device_trackers"
CONF_NOTIFY_ON_ERROR = "notify_on_error"
CONF_CONNECTOR_TYPES = "connector_types"
CONF_MIN_POWER_KW = "min_power_kw"
CONF_REQUIRE_AVAILABLE = "require_available"
CONF_FAVOURITES = "favourites"
CONF_PERSONALIZATION = "personalization"
CONF_EV_ESTIMATES = "ev_estimates"
CONF_STOP_COSTS = "stop_costs"
CONF_EV_SOC_ENTITY = "soc_entity"
CONF_EV_SOC_ATTRIBUTE = "soc_attribute"
CONF_EV_CAPACITY_ENTITY = "capacity_entity"
CONF_EV_CAPACITY_ATTRIBUTE = "capacity_attribute"
CONF_EV_POWER_ENTITY = "power_entity"
CONF_EV_POWER_ATTRIBUTE = "power_attribute"
CONF_EV_TARGET_SOC = "target_soc"
CONF_EV_ASSUMED_POWER_KW = "assumed_power_kw"
CONF_EV_DEPARTURE_ENTITY = "departure_entity"
CONF_EV_DEPARTURE_BUFFER = "departure_buffer_minutes"
CONF_EV_DEPARTURE_FAVOURITES = "departure_favourite_ids"
PERSONALIZATION_PROFILE_VERSION = 1
CONF_PERSONALIZATION_VERSION = "schema_version"
CONF_PERSONALIZATION_ENABLED = "enabled"
CONF_CONNECTOR_TYPE_IDS = "connector_type_ids"
CONF_PERSONALIZATION_MIN_POWER_KW = "minimum_power_kw"
CONF_PREFERRED_OPERATORS = "preferred_operators"
CONF_EXCLUDED_OPERATORS = "excluded_operators"
CONF_MAXIMUM_PRICE = "maximum_price"
CONF_MAXIMUM_PRICE_CURRENCY = "maximum_price_currency"
CONF_RANKING_PRESET = "ranking_preset"
CONF_CUSTOM_DISTANCE_WEIGHT = "custom_distance_weight"
CONF_CUSTOM_PRICE_WEIGHT = "custom_price_weight"
CONF_CUSTOM_AVAILABILITY_WEIGHT = "custom_availability_weight"
CONF_CUSTOM_POWER_WEIGHT = "custom_power_weight"
CONF_ALLOW_FALLBACK = "allow_fallback"
CONF_UNKNOWN_DATA_POLICY = "unknown_data_policy"

LOCATION_HOME = "home"
LOCATION_MANUAL = "manual"
LOCATION_ENTITY = "entity"

PROVIDER_NDW_DOT_NL = "ndw_dot_nl"
COUNTRY_NL = "NL"
PROVIDER_NAME = "NDW DOT-NL"
PROVIDER_ECO_MOVEMENT_BE = "eco_movement_be"
PROVIDER_ECO_MOVEMENT_BE_NAME = "Eco-Movement Belgium"
COUNTRY_BE = "BE"
PROVIDER_NOBIL_NO = "nobil_no"
PROVIDER_NOBIL_NO_NAME = "NOBIL Norway"
PROVIDER_NOBIL_SE = "nobil_se"
PROVIDER_NOBIL_SE_NAME = "NOBIL Sweden"
PROVIDER_AFDC_US = "afdc_us"
PROVIDER_AFDC_US_NAME = "AFDC United States"
PROVIDER_OPEN_CHARGE_MAP = "open_charge_map"
PROVIDER_OPEN_CHARGE_MAP_NAME = "Open Charge Map (global)"
PROVIDER_DIGITRAFFIC_AFIR_FI = "digitraffic_afir_fi"
PROVIDER_DIGITRAFFIC_AFIR_FI_NAME = "Digitraffic AFIR Finland"
PROVIDER_ICH_TANKE_STROM_CH = "ich_tanke_strom_ch"
PROVIDER_ICH_TANKE_STROM_CH_NAME = "ich-tanke-strom Switzerland"
PROVIDER_CHARGY_LU = "chargy_lu"
PROVIDER_CHARGY_LU_NAME = "Chargy Luxembourg"
PROVIDER_VIA_LIETUVA_LT = "via_lietuva_lt"
PROVIDER_VIA_LIETUVA_LT_NAME = "Via Lietuva Lithuania"
COUNTRY_NO = "NO"
COUNTRY_SE = "SE"
COUNTRY_US = "US"
COUNTRY_FI = "FI"
COUNTRY_CH = "CH"
COUNTRY_LU = "LU"
COUNTRY_LT = "LT"
NOBIL_PROVIDER_IDS = (PROVIDER_NOBIL_NO, PROVIDER_NOBIL_SE)
SUPPORTED_PROVIDER_IDS = (
    PROVIDER_NDW_DOT_NL,
    PROVIDER_ECO_MOVEMENT_BE,
    *NOBIL_PROVIDER_IDS,
    PROVIDER_AFDC_US,
    PROVIDER_DIGITRAFFIC_AFIR_FI,
    PROVIDER_ICH_TANKE_STROM_CH,
    PROVIDER_CHARGY_LU,
    PROVIDER_VIA_LIETUVA_LT,
    PROVIDER_OPEN_CHARGE_MAP,
)
PROVIDERS_REQUIRING_API_TOKEN = (
    PROVIDER_ECO_MOVEMENT_BE,
    *NOBIL_PROVIDER_IDS,
    PROVIDER_AFDC_US,
    PROVIDER_OPEN_CHARGE_MAP,
)
SUPPORTED_COUNTRY_CODES = (
    COUNTRY_NL,
    COUNTRY_BE,
    COUNTRY_NO,
    COUNTRY_SE,
    COUNTRY_US,
    COUNTRY_FI,
    COUNTRY_CH,
    COUNTRY_LU,
    COUNTRY_LT,
)
PROVIDER_API_URL = (
    "https://dotnl.ndw.nu/api/rest/geojson/dynamic-road-status/"
    "charge-point-data/v1/features"
)
TARIFF_FEED_URL = "https://opendata.ndw.nu/charging_point_tariffs_ocpi.json.gz"

DEFAULT_SCAN_INTERVAL_MINUTES = 5
MIN_SCAN_INTERVAL_MINUTES = 1
DEFAULT_LOCATION_MOVEMENT_THRESHOLD_M = 100
DEFAULT_SEARCH_RADIUS_M = 500
MIN_SEARCH_RADIUS_M = 100
MAX_SEARCH_RADIUS_M = 10_000
NOBIL_API_KEY_INFO_URL = "https://info.nobil.no/api"
AFDC_API_KEY_SIGNUP_URL = "https://developer.nlr.gov/signup/"
OPEN_CHARGE_MAP_API_KEY_URL = "https://openchargemap.org/profile"
DEFAULT_MAX_STATIONS = 10
MIN_MAX_STATIONS = 1
MAX_MAX_STATIONS = 50
DEFAULT_INCLUDE_UNKNOWN = True
DEFAULT_DEVICE_TRACKERS = True
DEFAULT_NOTIFY_ON_ERROR = False
DEFAULT_CONNECTOR_TYPES: tuple[str, ...] = ()
DEFAULT_MIN_POWER_KW: float | None = None
DEFAULT_REQUIRE_AVAILABLE = False
DEFAULT_EV_TARGET_SOC = 100
NDW_CONNECTOR_TYPE_SELECTOR_OPTIONS = (
    ("type-2", "IEC_62196_T2"),
    ("ccs-combo-2", "IEC_62196_T2_COMBO"),
    ("chademo", "CHADEMO"),
    ("cee-16a-single-phase", "IEC_60309_2_SINGLE_16"),
    ("cee-16a-three-phase", "IEC_60309_2_THREE_16"),
    ("cee-32a-three-phase", "IEC_60309_2_THREE_32"),
    ("domestic-a", "DOMESTIC_A"),
)
NDW_CONNECTOR_TYPE_CODES = tuple(
    code for _selector_value, code in NDW_CONNECTOR_TYPE_SELECTOR_OPTIONS
)

MISSING_STATION_REFRESHES = 3
TARIFF_CACHE_TTL = timedelta(hours=6)
GEOJSON_REQUEST_TIMEOUT = timedelta(seconds=20)
TARIFF_REQUEST_TIMEOUT = timedelta(seconds=60)
MAX_BBOX_AREA_DEG2 = 1.0
