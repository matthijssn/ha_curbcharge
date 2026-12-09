# User guide

## Data source and coverage

The first provider is the Dutch [NDW DOT-NL platform][dotnl], which publishes
data about publicly accessible charging points in the Netherlands. CurbCharge
uses its documented [GeoJSON consumer API][geojson-api] for locations and
availability and its [OCPI tariff data file][tariffs] for tariff components.
Data is provided by charging point operators and made available by NDW on
behalf of the Dutch Ministry of Infrastructure and Water Management. The API
consumer documentation currently warns that its specifications may change.

The GeoJSON endpoint includes a provider `last_updated` value for each point.
Availability is therefore the latest snapshot NDW supplies, not a guaranteed
real-time feed; freshness can differ by operator. The integration exposes the
station's update timestamp and does not invent missing status or price data.
DOT-NL does not supply a station name in this response, so CurbCharge uses its
address as the display name and falls back to the provider station ID if the
address is empty.

DOT-NL reports availability as counts grouped by connector characteristics.
It does not identify individual connectors or distinguish occupied, reserved,
out-of-service, and other unavailable connectors. CurbCharge reports the
available and total counts exactly, derives the count not reported available,
and leaves occupied status unknown when the source cannot establish it. The
provider-reported `open` status is displayed separately and may be unknown when
the provider omits it; CurbCharge does not infer connector availability from it
or vice versa.

Tariffs are shown only when every connector group at a station resolves to the
same active currency and price components. Date-only OCPI restrictions are
evaluated using the Netherlands local date; session-dependent or time-window
restrictions remain unknown. Conflicting, missing, incomplete, or mixed-currency tariffs also
remain unknown rather than being guessed or shown as zero. The price and
status-summary sensors expose tariff attributes, including a stable
`tariff_status` (`available`, `not_reported`, `missing`, `conditional`,
`inactive`, `incomplete`, or `ambiguous`). When no single station-wide price
is available, the status-summary sensor includes a connector-group tariff
breakdown. OCPI price components are published before VAT; CurbCharge applies
the reported VAT percentage to present a gross rate and treats a missing VAT
rate as unknown. An OCPI `TIME` component is expressed per hour and normalized
to a per-minute amount by dividing its gross hourly rate by 60; `step_size`
specifies billing granularity in seconds and does not change that rate.

The GeoJSON OpenAPI description labels `power_max` as kW, while current live
examples contain values such as `15000` for a 15 kW connector. CurbCharge
normalizes values above 1000 as watts; values at or below 1000 are treated as
kW. This follows the observed feed while accommodating the published unit
description.

### Belgium DATEX II (preview)

The Belgium adapter targets Eco-Movement's [DATEX II API][belgium-datex-api],
and can be selected in the config flow. Setup asks for an Eco-Movement API
token as a password field, validates it before creating the entry, stores it
only in config-entry data, and redacts it from diagnostics. Use this preview
only if you are authorized to access the API and have reviewed the applicable
terms. Eco-Movement issues these tokens; request access by emailing
[Eco-Movement support](mailto:support@eco-movement.com).

The `/locations` endpoint is paginated, with 1,000 sites per page. On a cold
token, setup, reauthentication, or location reconfigure validates one
authorized page and its next-page link. CurbCharge keeps that page as a
token-scoped seed for up to five minutes, then reuses it when the background
refresh fetches the remaining pages. An unconsumed seed is removed at expiry;
only a complete validated static snapshot is cached for 23 hours and shared by
entries and flows using the same token. Each page is normalized into compact
EVSE records in an executor; unused raw DATEX fields are discarded, and later
polls select from those records without reparsing the national feed. Conflicting
duplicate EVSEs are checked across all pages before the cache is replaced.
A warm complete snapshot avoids a validation request.
The full snapshot is still required to select nearby
stations or favourites, so a cold entry loads its data in the background and
its entities report unavailable until the snapshot is in. After a fresh full
download, selected stations use the status, timestamp, and
ad-hoc price bundled with their location pages for that refresh, without
per-EVSE requests.
Bundled status data is transient and is not retained with the shared static
snapshot; a warm snapshot's older statuses are ignored. Later polls continue to
use `/status` as before. A later-page failure is reported as an update failure;
the log identifies the failed page and cause, and partial station data is not
published. The feed occasionally
publishes the same EVSE under several sites with different coordinates or
addresses; because neither record can be trusted, CurbCharge omits those EVSEs
and logs a warning with their count instead of rejecting the whole feed. Each
page counts toward CurbCharge's local cap of 30 location requests per rolling
hour per token; seed reuse saves one request per cold flow. The
[Belgium API documentation][belgium-datex-api] describes a 60-second response
cache but does not publish a request quota or per-IP spacing. Eco-Movement's
separate OCPI API documents a combined limit of 750 requests per minute for its
`locations`, `evse`, and
`tariffs` endpoints ([EVSE API][eco-movement-ocpi-evse]) and recommends no more
than five simultaneous GET requests ([Data API User Guide][eco-movement-ocpi-guide]);
those limits are not documented for the Belgium DATEX II API.

Until Eco-Movement confirms limits for Belgium DATEX II, CurbCharge retains
conservative local pacing rather than treating those OCPI limits as applicable:
at least 10 seconds between requests shared by Belgium entries in one Home
Assistant instance, and at least 30 seconds between status requests for the
same EVSE and token. These are client safeguards, not confirmed provider
quotas. A token at CurbCharge's local location cap must wait for earlier
requests to leave the rolling window.

The locations feed also contains dynamic data. CurbCharge currently caches only
static infrastructure and requests status per selected EVSE on its scheduled
polls; the default interval is five minutes and CurbCharge's local pacing may
add further delay. Bulk-status refresh is not implemented. A refresh can
therefore take several minutes when many EVSEs need status updates.
A `Retry-After` response pauses requests from all Belgium entries sharing that
limiter. If a token expires or is revoked, the integration prompts for a
replacement token and validates it before updating the entry.

The official documentation describes free token access and a CC BY 4.0 licence;
review those terms before use. Parsing has been checked against the live
endpoint; no recorded production response is committed. The feed publishes
ad-hoc prices excluding VAT together with their tax rate, so CurbCharge applies
that rate to present a gross price per kWh, per minute, and per session. Status
price updates omit their currency and use the static rate's currency instead.
Time-limited prices, prices without a usable tax rate, and EVSEs with several
energy prices (price groups) remain unknown rather than guessed. Many operators
publish no price at all for their EVSEs.
Missing status remains unknown; failed updates make coordinator entities
unavailable instead of inferring charger state. A per-EVSE `404` is treated as
missing status for that station and does not fail the other station updates.
See the [Transportdata.be dataset][belgium-dataset].

### NOBIL (Norway and Sweden)

NOBIL v3 is available as two country choices backed by one shared client.
Choose **NOBIL Norway** or **NOBIL Sweden** during setup and enter your own API
key in the password field. Request a key through the official
[NOBIL API page][nobil-api]. The key is stored only in config-entry data and
redacted from diagnostics. Requests stay on the Home Assistant backend; the
integration normalizes responses and caches station models in its coordinator
before creating entities. It does not expose raw API responses.

The documented `near` search has a maximum response size of 2,000 records;
CurbCharge requests at most 50 and rejects responses larger than the published
cap. NOBIL does not publish a requests-per-time quota or polling interval, so
CurbCharge adds no fixed request-spacing rule. It honors HTTP `429` and
`Retry-After`; transient connection or server errors get at most two retries
with one- and two-second delays, followed by a shared per-key cooldown that
increases from 30 seconds to a five-minute cap. Authentication and invalid
responses are not retried.

Country records are selected using NOBIL's `NOR`/`SWE` country identifiers and
mapped to `NO`/`SE`. Station identity uses the source `International_id`.
Reported connector counts and availability are preserved; missing availability
and tariffs remain unknown. The separate NOBIL real-time WebSocket feed is not
used. Timezone-naive `Updated` values are left unknown instead of being treated
as UTC.

NOBIL API use terms require backend processing and caching before data is
provided to end users. NOBIL data are licensed under [CC BY 4.0][cc-by-4.0]:
charging-station information is provided by [NOBIL][nobil] and [Enova][enova],
normalized by CurbCharge, with no endorsement implied.

### Finland (Fintraffic/Digitraffic AFIR)

The Finland provider uses Fintraffic's [Digitraffic AFIR REST API][afir-api],
open data published under the EU Alternative Fuels Infrastructure Regulation.
No API key or account is required; requests are anonymous and send a
`Digitraffic-User` header identifying the integration. CurbCharge fetches all
Finnish (`operatorCountryCode=FI`) locations, EVSE statuses, and tariffs using
the documented cursor pagination, and defensively drops any record outside
Finland since the API is a shared multi-country dataset, not Finland-only.

Locations and tariffs are cached for 15 minutes per Home Assistant instance to
stay well under Digitraffic's documented 60-requests-per-minute-per-IP
guidance; EVSE statuses are always fetched fresh on each poll. Each EVSE
becomes one CurbCharge station; connectors without a per-connector status
report an unknown connector state, with overall availability taken from the
EVSE-level status. EVSEs reported as `REMOVED` are excluded. Pricing uses the
same OCPI-style tariff elements and price components as the NDW DOT-NL
provider; a tariff with usage-dependent restrictions (power, duration, energy,
reservation, or time-of-day) remains unknown rather than guessed, and a
tariff's own active date window is honored.

Digitraffic's open data, including AFIR, is licensed under
[CC BY 4.0][cc-by-4.0]: charging-point information is provided by
[Fintraffic/Digitraffic][digitraffic], normalized by CurbCharge, with no
endorsement implied. See the
[Finland provider research note][finland-research] for verified source
constraints.

### Switzerland (SFOE ich-tanke-strom, preview)

The Switzerland provider uses the Swiss Federal Office of Energy's
[ich-tanke-strom.ch OCPI API][ich-tanke-strom-api], the national aggregator of
charging-point operator data. No API key or account is required; requests are
anonymous and identify the integration with a `User-Agent` header. CurbCharge
fetches all locations and tariffs using the documented `Link`-header
pagination and keeps only locations whose `country` is `CHE`, so a site in
Switzerland run by a foreign operator is included while Liechtenstein and other
neighbours are not.

**Preview coverage.** Operators are migrating to this API ahead of its
December 2026 go-live; on 2026-11-03 it exposed about 4,300 charging points
against roughly 21,000 in the legacy national feed. Coverage grows as
operators connect. Treat an empty nearby result as "not yet migrated", not as
"no chargers".

Locations and tariffs are cached for 15 minutes per Home Assistant instance,
and requests are paced to stay under SFOE's documented 60-requests-per-minute
guidance. Live availability comes only from the separate OCPI EVSE Status API:
the first poll loads every current status record and later polls request only
records received since the previous poll, with a short overlap. The status
embedded in the location catalogue is refreshed only a few times a day
upstream and is never used as availability. Each EVSE becomes one CurbCharge
station; an EVSE without a status record reports unknown availability. EVSEs
reported as `REMOVED` are excluded. Pricing uses the same OCPI tariff elements
as the Finland provider: prices are in CHF, Swiss VAT is applied when the
tariff is published net, and tariffs with time-of-day, duration, or other
usage-dependent restrictions remain unknown rather than guessed. Connectors
that reference a tariff the API does not publish report a missing tariff.

SFOE publishes the data as open data under terms that allow non-commercial
use with attribution and require the data owner's permission for commercial
use. CurbCharge is non-commercial open-source software; deployments that are
commercial must obtain SFOE's permission separately. Attribution: charging
data from the Swiss Federal Office of Energy SFOE,
[ich-tanke-strom.ch][ich-tanke-strom] / [opendata.swiss][opendata-swiss],
normalized by CurbCharge, with no endorsement implied. See the
[Switzerland provider research note][switzerland-research] for verified
source constraints.

### Luxembourg (Chargy)

Choose **Chargy Luxembourg** for the Chargy/SuperChargy network. No account or
user API key is required. Requests use the
[keyless data.public.lu resource](https://data.public.lu/fr/datasets/r/22f9d77a-5138-4b02-b315-15f306b77034);
the publisher's keyed redirect URL is never stored or exposed by the adapter.
Data: Chargy, data.public.lu
([CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/)).
This covers the Chargy network, not necessarily every operator in Luxembourg.

The publisher describes a five-minute refresh. CurbCharge shares one parsed
country snapshot and a minimum five-minute download interval across all Chargy
entries, including connection validation. A one-minute scan interval therefore
reuses the snapshot; the effective refresh is at least five minutes and may be
longer with the configured interval or rate limiting. HTTP 429 honors
`Retry-After`, or uses a bounded increasing cooldown starting at five minutes.
A failed refresh makes the update fail rather than silently serving stale data.

Each device becomes one station with its reported connectors, power and status.
Offline, unspecified unavailable and unrecognized statuses remain unknown.
Plug types are unknown: the feed's numeric connector field appears to be a
socket number, and the HTML plug labels are unreliable even for SuperChargy.
Connector-type personalization cannot establish compatibility for these devices;
review your profile's unknown-data/fallback settings. No prices or per-record
timestamps are published, so tariff and provider-data age remain unknown.
See the [Luxembourg research note](provider-research/luxembourg.md) for the
verified schema, status mapping and remaining rate-header uncertainty.

### Lithuania (Via Lietuva)

Select **Via Lietuva Lithuania** for the public Lithuanian charging
infrastructure feed. No account or API key is required. The source reports
locations, live EVSE status, connector standards, power and tariffs. This is
operator-reported national data, not an independent guarantee that every
station is present; only published locations physically in Lithuania are
included, including sites run by foreign operators.

On 4 November 2026 the full feed traversal returned **1,972 published
locations, 5,749 EVSEs and 5,751 connectors**. The API's `X-Total-Count`
reported 3,291 underlying records, including rows not published to consumers.
CurbCharge advances by explicit 1,000-row offsets because the source's `Link`
pagination is malformed. A shared five-minute minimum location refresh and
15-minute tariff cache are CurbCharge policies, not published rate quotas.
Requests are paced, streamed responses are size-bounded, and an incomplete or
failed refresh makes the update fail rather than presenting a partial or stale
snapshot as current. A shorter scan interval reuses the shared snapshot.

Availability is the provider's EVSE status, not per-connector occupancy.
Connector statuses and exact available counts remain unknown; removed EVSEs
are omitted. Connector power is converted from watts to kW. Timezone-less
provider timestamps remain unknown, and fetch time is never substituted.

Prices are taken only from structured tariffs. **Gross prices are shown only
when tax treatment is explicit:** `YES` means taxes are already included;
`N/A` means no taxes apply; a net `NO` tariff requires a component VAT before
CurbCharge can calculate a gross price. Missing tax metadata, unresolved
tariff links, conflicting rates, conditional restrictions and unmodelled
parking-time charges remain unknown/incomplete rather than guessed. The
source's human-readable tariff text does not override structured prices.
Cached tariffs are re-evaluated for active dates on each update.

Data: [Via Lietuva](https://ev.vialietuva.lt/en/data-provision), normalized
and modified by CurbCharge; [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
and [ODC-BY 1.0](https://opendatacommons.org/licenses/by/1-0/). The
[dashboard/card guide](dashboards-and-automations.md) links back to these
source and licence details. See the [Lithuania source research note](provider-research/lithuania.md)
for pagination, tariff-link and tax evidence.

### United States AFDC

The U.S. provider uses the Alternative Fuels Data Center (AFDC) station API
hosted by the National Laboratory of the Rockies (NLR). During setup, enter an
API key from the [NLR Developer Network][afdc-api-key]. Signup is free; the key
is stored only in config-entry data and redacted from diagnostics. NLR's terms
permit use of its data but prohibit implying DOE/NLR endorsement.

AFDC records include public station location, network, connector/port counts,
power, station status, and a provider update timestamp. Network data are
collected through API feeds, CSV imports, or manual entries, so freshness varies
by network. NLR's standard quota is 1,000 requests per hour per key; CurbCharge
shares request pacing and `Retry-After` cooldowns across entries using that key.

AFDC status describes the station record (existing, planned, or temporarily
unavailable), not whether a connector is currently free. CurbCharge keeps
connector availability unknown and does not infer a live status from the
station-level status. AFDC's free-text pricing is not converted into a
structured tariff.

### Open Charge Map (global)

Choose **Open Charge Map (global)** and enter your own API key. Sign in at
[Open Charge Map](https://openchargemap.org/profile), open **My apps**, and
register an application to obtain a key. The key stays in config-entry data,
is sent through the `X-API-Key` header, and is redacted from diagnostics.
Authentication failures prompt for a replacement key.

OCM is a worldwide directory, not a live availability feed. Searches cross
country borders without a country picker. Only public-access, openly licensed
records are included, including public membership/payment/notice-required
locations. Private and unknown-access records are excluded. Public access does
not mean free charging. Coverage and data quality vary by source.

Operational status does not establish a free connector or current opening
hours. Availability, occupancy, and comparable prices stay unknown; free-text
pricing is not parsed. Connector quantities are reported only when unambiguous.
Availability-dependent recommendations and automations cannot promise an
available OCM charger. Keep **Include stations without availability data**
enabled to see nearby OCM records; favorites remain additive even when it is off.

Successful identical upstream queries are cached for **one hour**, shared
across entries using the same key and during connection validation. Manual
refresh does not bypass this cache. Changed search coordinates issue a new
query; cached favorite lookups are mapped relative to the current origin.
OCM prohibits repeated duplicate queries but publishes no numerical quota in
the reviewed API policy. Server `Retry-After` cooldowns are respected.

Each nearby request retrieves at most 500 records before local distance
filtering and the configured station limit. Results are not guaranteed to be
exhaustive or globally nearest-first; a response reaching that bound is marked
as potentially truncated even when local filtering leaves fewer stations.
Saved favorites are looked up separately by POI ID outside the search radius.

Station attributes report the record's actual country; the global provider's
aggregate `country_code` is unknown (`None`) and `global_provider` is true.
The existing `supported_country_codes` list describes dedicated regional
coverage, not a restriction on OCM searches. The OCM timestamp source describes
a directory record update, not a live-status observation; record age must not
be read as live availability freshness.

OCM combines multiple sources with different licenses. CurbCharge requests
`opendata=true` and shows OCM plus the original source and its license in Home
Assistant attribution and the bundled card, including with station details
hidden. Imported records must not all be described as CC BY 4.0.
See the [OCM terms](https://openchargemap.org/about/terms) and
[source research](provider-research/openchargemap.md).

The configured search coordinates and API key are sent to OCM; favorite POI IDs
are sent for saved-station lookups. Do not post credentials, exact home
coordinates, or raw provider responses in issue reports.

## Configuration

Add **CurbCharge** from **Settings → Devices & services → Add integration**.
Choose one of three location sources:

- **Home** uses Home Assistant's configured home coordinates when the
  integration sets up; they are not copied into the config entry.
- **Manual** uses the latitude and longitude you enter. These fixed coordinates
  are stored locally because they are needed for each search.
- **Entity** uses a generic Home Assistant entity selector. Select any entity
  that currently exposes valid numeric `latitude` and `longitude` attributes;
  it is not restricted to the `device_tracker` domain. CurbCharge stores the
  selected entity ID locally and resolves its coordinates at runtime, without
  persisting the changing coordinates.

Use **Reconfigure** on an existing entry to change its location source or to
select a replacement if an Entity source was renamed or removed.

### Config-entry titles

The default title follows `CurbCharge - {provider} ({location})`. Its location
label is `Home` for the Home source; the entity's friendly name, or its ID if
no friendly name exists, for Entity; and `Manual location` for Manual.
Generated titles use these labels only; coordinates are not shown.

Set **Custom entry name** during setup or later under **Options → General
settings** to choose a different title. Clear the field to restore the
generated title. On upgrade, entries with the generic title `CurbCharge` are
renamed automatically; existing custom titles are preserved.

Choose a polling interval in minutes (default 5; minimum 1), a search radius
from 100 to 10,000 metres, and a maximum of 1 to 50 stations (default 10), then
select NDW DOT-NL, the Belgium preview, NOBIL Norway, NOBIL Sweden, AFDC
United States, Digitraffic AFIR Finland, the ich-tanke-strom Switzerland
preview, Chargy Luxembourg, Via Lietuva Lithuania, or Open Charge Map (global).
Open Charge Map asks for your own OCM API key. Belgium setup asks for the
Eco-Movement API token, NOBIL asks for a NOBIL API key, and the U.S. AFDC
source asks for an NLR API key; Finland, Switzerland and Luxembourg require no
credentials. Each
provider is validated before creating the entry.
You can change the polling interval, radius, station limit, whether to include
stations without availability data, and whether to show chargers on the Home
Assistant map later in Options. Map-tracker changes take effect without
reloading the CurbCharge entry or requesting provider data; newly enabled
trackers use the current station snapshot and update on the next scheduled
poll. The other station entities and coordinator remain active.
For Entity sources, Options also offers a movement threshold that defaults to
100 metres; set it to `0` to disable the threshold. Favourites can also be
selected by their displayed names. They are stored per config entry, continue
to be refreshed outside the search radius, and are added beyond the normal
nearby station limit. The provider is selected during setup and cannot be
switched from Options.
For NDW DOT-NL, an additional setup step and the Options flow offer connector
type, minimum power, and require-available filters. Select zero or more
connector types; if several are selected, any one may match, but the same
connector group must also meet the selected power and availability criteria.
For example, **Type 2 (Mennekes)** with a minimum of `11` kW accepts a Type 2
group reporting at least `11` kW; **CCS (Combo 2)** with a minimum of `100` kW
accepts a matching CCS group reporting at least `100` kW. The thresholds are
inclusive. **Require an available connector** additionally requires that same
group to report a positive available count.

Leave connector types empty and minimum power blank to omit those filters;
minimum power must be finite and positive. Require-available is off by default.
Missing or unknown group data does not satisfy an active filter. The existing
**Include stations without availability data** option is separate and enabled
by default; turning it off excludes NDW stations with no availability report
before the station cap. The search radius remains the distance limit, and the
maximum-station cap selects the nearest matching stations (with provider
station ID as the tie-breaker). These filters are NDW-only; Belgium preview,
NOBIL, Finland AFIR, Switzerland and Luxembourg have no discovery-filter step or
options. There is no
provider-side operator discovery filter or separate maximum-distance setting.

The separate **Personalization** options page stores one optional, versioned
profile in the config entry's Options. It is disabled by default and supports
canonical connector types, minimum connector-group power, preferred and
excluded operators, an optional maximum price and currency, a fixed ranking
preset, fallback, and an unknown-data policy. A maximum price must be a
nonnegative decimal and include a three-letter currency code. It is strict:
unknown prices and prices in another currency do not satisfy the limit, and
CurbCharge does not convert currencies.

To restore profile defaults, open **Options → Personalization**, disable the
profile, clear connector types, minimum power, preferred/excluded operators,
and price/currency, select **Balanced**, enable fallback, set unknown-data
policy to **Exclude**, and save. There is no separate reset button.

Connector choices are provider-independent canonical IDs:
`IEC_62196_T1`, `IEC_62196_T2`, `IEC_62196_T1_COMBO`,
`IEC_62196_T2_COMBO`, `CHADEMO`, `TESLA`, `NEMA_5_15`, `NEMA_5_20`,
`NEMA_14_50`, `SAE_J3271`, `IEC_60309_2_SINGLE_16`,
`IEC_60309_2_THREE_16`, `IEC_60309_2_THREE_32`, and `DOMESTIC_A`. The options
page has no separate AC/DC mode selector. When connector types and minimum
power are both set, a single fresh, available connector group must satisfy
both; power or availability from another group is not combined.

Enter operator references one per line as `ndw_dot_nl:<cpo_id>`,
`eco_movement_be:<operator name>`, or `afdc_us:<network name>`. NDW's `cpo_id` identifies the CPO in its
published data; see the
[NDW OCPI data-submission documentation](https://docs.ndw.nu/en/data-uitwisseling/interface-beschrijvingen/dafne-api/dafne_api_supplier/).
It is used as a provider-scoped key, not a promise that an operator identifier
can never change; if it changes, the saved preference remains stored but no
longer matches.
Belgium currently has no stable operator ID in the available fixture, so its
names match only after trimming, collapsing whitespace, and case-folding.
AFDC network names are matched exactly as returned by the station directory.
Other providers use their operator ID when present, otherwise the trimmed
operator name; provider qualification always matters. Apart from Belgium's
whitespace/case normalization, matching is exact after trimming and does not
remove punctuation or legal suffixes. IDs and display names may change upstream,
so saved references can stop matching.

Hard constraints are compatible connector type, minimum connector-group power,
excluded operator, and maximum price in the specified currency; none is relaxed
by fallback. Preferred operators are a soft first-choice tier. The fixed
presets are **Balanced** (the existing Best nearby order), **Lowest price**,
**Shortest distance**, **Highest availability**, **Highest power**, and
**Custom**. Custom ranks known values with separate 0-100 distance, price,
availability, and power weights; unknown values score zero, different currencies
disable price comparison, and equal scores use the stable station identity.
AC/DC mode filters are not supported. Lowest price compares only
known prices when they share one currency; candidates with unknown prices sort
after known prices in that case. If eligible prices have multiple currencies or
none are known, the preset uses the Balanced order instead.

Fallback is considered only when no full match exists and `allow_fallback` is
enabled (the default). Unknown connector type, power, or operator data is
excluded by the default `Exclude` unknown-data policy; `Allow fallback` can
admit such records into the fallback pool. Unknown availability and known hard
constraint failures are never bypassed. Stable `fallback_reasons` include
`preferred_operator_not_matched`, `unknown_connector_type`, `unknown_power`,
and `unknown_operator`; rejected station details use `rejection_reason` codes
such as `maximum_price_exceeded`, `maximum_price_currency_mismatch`,
`maximum_price_unknown`, `excluded_operator`, or
`no_compatible_connector_group`. Best nearby and Top nearby report
`result_status: no_personalized_match` when the enabled profile has no eligible
result. Profile evaluation reuses the coordinator snapshot and adds no provider
requests.

When personalization is disabled or absent, the existing recommendation state,
entity IDs, `reason`, base ranking and card content retain their prior meaning.
Older entries without a profile remain disabled without a config-entry
migration.

The **EV estimates** Options page configures per-entry vehicle inputs for native
estimate sensors. Select state-of-charge (`%`) and usable-capacity (`kWh`)
sensors together, set a target from 0 to 100% (default 100%), and optionally
select a vehicle charging-power sensor (`kW`) or enter an assumed power. Use
only one power source. Optional attribute names read numeric attributes instead
of sensor states; those values are interpreted in the documented unit without
conversion. An unavailable or invalid selected power sensor does not fall back
to assumed power. Existing entries remain unconfigured until these inputs are
saved; no config-entry migration is needed.

The entry-level **Estimated charging cost** and **Estimated charging duration**
sensors use the current **Best nearby charger** only. Cost is unknown unless
the tariff has a comparable per-kWh price, valid currency, known session-fee
status, and no nonzero per-minute price. Duration uses only the configured
vehicle power, never the charger's advertised maximum. Both estimates exclude
charging losses and charging-curve variation. They update on vehicle sensor
changes and regular CurbCharge refreshes; missing or invalid inputs and no
current recommendation produce unknown values, while a failed provider refresh
makes the entities unavailable.

### Total stop costs for selected favorites

**Options → Favorite stop costs** is a separate, opt-in comparison. First save
favorites under **General settings** and configure vehicle inputs under
**EV charge estimates**. Select the favorites to compare and the expected
extra minutes left **connected after charging** (default 0). Parking covers
charging plus this extra stay. No active session or move-car reminder is needed.
An empty selection disables comparison; existing entries need no migration.

To enter personal prices, choose one selected favorite in **Edit prices** and
submit. Enter a supported currency code, such as `EUR`, and gross prices
including taxes. Repeat for another favorite as needed. Rules belong to the
stable station ID within this provider/configuration entry, not its display
name, operator, or current Best nearby recommendation.

- A charging-pass price replaces **only** the energy rate. Session and
  charging-time fees remain separate: a pass rate does not imply they are free.
- Blank charging prices restore the source-derived price, or unknown if it
  cannot be established. `0` explicitly confirms a free component.
- Parking can be unknown, explicitly free, a flat amount per stop, or a
  proportional hourly rate with an initial free period. Enter a parking price
  only for flat/hourly rules; a free period requires an hourly rule.
- An idle rate is per minute after charging ends. Its grace period requires
  an explicit idle rate. Unknown idle fees are not zero: they are only
  **not applicable** when the assumed billable idle duration is zero.
- **Clear all overrides** restores source-derived/unknown behavior for that
  favorite. Unselecting a favorite disables its comparison but retains its
  saved rules for reuse. Changing general, EV, or personalization options
  preserves the rules.

All prices and durations must be finite and non-negative. Currency codes are
validated against Home Assistant's supported currencies. There is no currency
conversion, country-default currency, or default parking/idle tariff.

#### Formulas and assumptions

Every selected favorite uses the same current battery-to-target energy `E`
and vehicle/assumed power as the existing EV estimates:

- `E = usable_capacity_kWh × max(target_SOC − current_SOC, 0) / 100`.
- Charging minutes `D = 60 × E / vehicle_power_kW`; `D = 0` when `E = 0`.
  Charger maximum power is not used. Invalid inputs never fall back to another
  power source.
- Extra connected stay is `X`; parked minutes are `D + X`.

| Component | Estimated amount |
| --- | --- |
| Energy | `E × gross price per kWh` |
| Session | One session fee if `E > 0`; otherwise not applicable |
| Charging time | `D × gross charging-time price per minute` |
| Parking | Explicitly free: `0`; flat: one fee for a nonzero parked duration; hourly: `max(D + X − free_parking_minutes, 0) × hourly_price / 60` |
| Idle | `max(X − idle_grace_minutes, 0) × idle_price_per_minute` |

These are **proportional planning estimates, not invoices**. Charging losses,
charging-curve variation, queues, billing-block rounding, minimum/maximum
bills, calendar-based parking rules, and tiered prices are not modelled.
Only use overrides that fit the stated model; otherwise leave the affected
component unknown. `complete` means all five modelled components are known
under these assumptions, not that the eventual bill is guaranteed.

The **Favorite stop costs** sensor exposes `favorites`, with each station's
ID, provider, name, `status`, `reason`, `total`, `currency`, `components`,
`unknown_components`, configured `overrides`, and `provider_tariff_source`.
Each component reports `known`, `not_applicable`, or `unknown`, its amount and
currency, source (`provider`, `user_override`, `assumption`, or `unknown`),
reason, and the applied override field. A known zero differs from an unknown
amount. Unknown applicable components retain the known breakdown but leave the
total empty. Mixed currencies within a stop also leave its total empty.

The sensor state / `comparison_status` is:

- `disabled`: no favorites selected.
- `complete`: every selected favorite has a complete total in the same
  currency. `cheapest_total` and `cheapest_favorite_ids` identify the cheapest
  estimated stop; equal totals include all tied IDs.
- `incomplete`: at least one favorite has unknown components, invalid vehicle
  inputs, or missing/stale/no-longer-saved station data. No cheapest claim is
  made, even when another favorite has a complete total.
- `mixed_currencies`: complete favorite totals use different currencies;
  no cheapest claim is made.

Attributes include the shared required kWh, charging minutes, extra stay, and
explicit assumptions. Vehicle changes update estimates without a provider
request. A failed provider refresh makes the entity unavailable. Availability
and recommendation filters do not select or rank these cost results: a cheap
estimate is not a claim that a connector is free, compatible, or reservable.
The existing **Estimated charging cost** state, attributes, unique ID, provider
prices, and recommendation ranking are unchanged. Personal rules are redacted
from diagnostics. See the [native comparison card](dashboards-and-automations.md#compare-favorite-stop-costs).

#### Verified source limitations

Checked against the published contracts and current adapters on 2026-12-08:

| Provider | Structured fee findings and stop-cost use |
| --- | --- |
| NDW DOT-NL | [OCPI tariffs](https://github.com/ocpi/ocpi/blob/2.2.1/mod_tariffs.asciidoc#tariffdimensiontype-enum) distinguish `TIME` (actively charging) from `PARKING_TIME` (connected but not charging). Both prices are hourly; `step_size` is billing granularity in seconds, **not** the price denominator. NDW's normalized charging-time rate correctly divides the gross hourly price by 60 and is usable for this proportional estimate. |
| Via Lietuva | Its [OCPI source](provider-research/lithuania.md#tariffs-and-exact-links) also supplies `ENERGY`, `FLAT`, `TIME`, and `PARKING_TIME`. Its normalized `TIME` uses hourly price / 60. Tariffs with unmodelled parking-time components remain incomplete and are not used as complete source tariffs. |
| Finland AFIR | The [published OpenAPI schema](https://afir.digitraffic.fi/swagger/openapi.json) includes `TIME`, `PARKING_TIME`, and `CONGESTION_TIME`, but does not describe their price units there. The current adapter divides time prices by `stepSize` before converting to minutes; that is not the general OCPI hourly-price rule. Nonzero normalized time rates are therefore **not reused** by this view; supply an explicit charging-time override. |
| Switzerland | The [SFOE contract](https://github.com/SFOE/ichtankestrom_Documentation/blob/main/How%20to%20query%20ich%20tanke%20strom.md) uses OCPI tariffs. Its current adapter also divides time prices by the billing step. Nonzero normalized time rates are not reused here; an explicit charging-time override is needed. |
| Belgium | The [DATEX II documentation](https://developers.eco-movement.com/v5/docs/belgium-datex-ii) documents ad-hoc prices and tax treatment. The adapter retains per-kWh, flat, and per-minute prices, but the published page does not establish whether that minute price covers only active charging or all connected time. Nonzero minute prices therefore remain unknown in this view without an override. |
| NOBIL Norway/Sweden, AFDC US, Chargy Luxembourg, Open Charge Map | The current adapters provide no normalized numeric tariffs. Free-text pricing, where present, is not parsed. Supply explicit personal prices or keep the components unknown. |

Structured OCPI `PARKING_TIME` is an **idle/connected-time charge**, not a
municipal or car-park parking fee for the whole visit. Current normalized
tariffs do not retain usable parking/idle rules or grace periods, including
OCPI restrictions. This view therefore requires explicit parking/idle rules;
it never charges a generic minute rate again as parking or infers free fees
from an absent field. Even a missing source session/time amount remains
unknown until explicitly confirmed with an override. The provider adapters
mark verified active-charging rates in normalized metadata, so this comparison
does not depend on provider IDs. Existing normalized prices are unchanged;
no extra requests or scraping are introduced.

### Departure charging goals

For public-charging trips, **Options → EV estimates** also offers an optional
departure deadline, a travel/walking buffer in minutes, and a selection of saved
favorites. Save favorites under **General settings** first. Choose a timestamp
sensor, a `datetime` entity, or an `input_datetime` helper with a time; a date-only
helper is not sufficient. Clear the departure entity to disable the goal.
Existing entries remain unconfigured and need no migration.

The entry-level **Departure goal** sensor reuses the same target SOC, battery
capacity, and vehicle charging power as the charge estimates. It does not
require a Best nearby recommendation. Its `latest_leave` attribute is the
departure deadline minus estimated charging duration minus the travel/walking
buffer: the latest time to leave **for charging**, not the trip's departure time.
The buffer must cover travel/walking and any extra margin you need. Charging
losses, changing charge curves, queues, and charger maximum power are not
modelled.

Only opted-in favorites that remain saved, are fresh, are not reported closed,
and report an available connector are considered, even outside the search
radius. Enabled personalization uses the existing compatibility, price,
operator, and fallback rules on that selected set. Unknown availability is
never available. There is no substitution with an unselected nearby charger.

Status precedence and boundaries:

| State | Meaning / stable `reason` |
| --- | --- |
| `unknown` | Disabled (`disabled`) or SOC is missing, invalid, unavailable, restored, or marked stale (`invalid_soc`). |
| `target_met` | Valid SOC already meets the target (`target_met`); no charging trip or reminder is needed, even if other inputs are missing. |
| `unknown` | Unresolvable/stale deadline (`invalid_departure`), past absolute deadline (`departure_passed`), invalid capacity/power (`invalid_capacity` / `invalid_power`), unrepresentable duration (`invalid_duration`), or failed provider refresh (`provider_unavailable`). |
| `not_achievable` | Latest leave time has been reached or passed (`insufficient_time`); otherwise no suitable selected favorite currently reports availability (`no_suitable_available_favorite`). |
| `urgent` | A suitable selected favorite is available and latest leave time is more than zero but at most 30 minutes away (`leave_soon`). |
| `on_track` | A suitable selected favorite is available and latest leave time is more than 30 minutes away (`time_available`). |

Unknown inputs have no invented estimates. Valid partial calculations can
remain visible in attributes, but are not an achievable-goal claim. Staleness
honors the inputs' `is_stale`, `restored`, and unavailable indicators; there is
no arbitrary age limit on unchanged battery readings. `available_favorites`
lists station IDs/names; other attributes expose the UTC `departure`,
`latest_leave`, target, required kWh, duration hours, buffer, and urgency window.

Time-only helpers resolve to their next strictly future local occurrence in
Home Assistant's time zone. A nonexistent spring-forward clock time is skipped
until the next day; the next occurrence during the repeated autumn hour may
be its second occurrence. Absolute `input_datetime` values use local time
(the first occurrence of an ambiguous autumn time); nonexistent local times
are unknown. Timestamp sensors and `datetime` entities must supply an offset.

Vehicle inputs, deadlines, favorites, provider updates, and exact urgency/
latest-leave/departure boundaries update the goal without additional provider
requests. A later deadline or recovered availability can restore `on_track`.
Goal settings are redacted from diagnostics.

Use the [departure reminder Blueprint](dashboards-and-automations.md#departure-goal-reminders)
for user-owned notifications with duplicate suppression. Availability is only
the latest report: **no charger is reserved, and availability can change before
arrival**. `not_achievable` describes current reports and assumptions, not a
prediction of future availability.

See the
[Belgium preview setup](#belgium-preview-setup) steps before choosing that
provider.

### Belgium preview setup

1. Request an authorized token from [Eco-Movement support](mailto:support@eco-movement.com)
   before setup. CurbCharge cannot issue a token; see the official
   [DATEX II API documentation][belgium-datex-api] for access and terms.
2. Add CurbCharge from **Settings → Devices & services → Add integration**.
   Choose Home Assistant's home location, enter a manual location, or select
   an entity with valid coordinates, then set the search radius and maximum
   station count.
3. Select **Eco-Movement Belgium**. On the next step, paste the token into the
   password field without an authentication prefix; CurbCharge adds `Bearer`
   and validates the paginated locations before creating the config entry.
4. Keep the token private. It is stored in the config entry and redacted from
   diagnostics; never include it in screenshots, logs, or issue reports. If
   the token expires or is revoked, Home Assistant starts reauthentication so
   you can enter a replacement.

The following original mockups use synthetic values; they are illustrative
examples, not captures of a live Home Assistant session.

![Illustrative Belgium setup with the provider selected and API token masked](./images/belgium-setup-example.svg)

![Illustrative Belgium entities with country/provider and search scope](./images/belgium-entities-example.svg)

## Supported stations

CurbCharge's supported coverage includes public charging points in the
Netherlands published by NDW DOT-NL, Norway and Sweden through NOBIL, and the
United States through AFDC, plus worldwide public directory coverage through
Open Charge Map. OCM and AFDC provide station-directory data, not live
connector availability. Belgium DATEX II is available as a preview for
authorized users, but is not considered release-ready until access, licensing,
quotas, and real-payload compatibility are verified. CurbCharge reports
provider data; it does not connect to or control physical chargers.
An Entity location moves the search center but does not extend provider
coverage. Each poll still applies the selected provider's geographic coverage,
configured search radius, and station limit.

## Entities

Each charging point is one Home Assistant device. CurbCharge creates:

- **Available**: on when the provider reports at least one available connector.
- **Availability percentage**: `100%` when **Available** is on, `0%` when the
  provider reports no available connectors, and unknown when availability is
  unknown. It mirrors the binary sensor; it is not a percentage of time
  available or a ratio of available to total connectors.
- **Connector availability percentage**: the station's reported
  `available_connectors / total_connectors` ratio, rounded to one decimal place.
  Partial or unknown connector counts and a zero denominator produce unknown.
  This does not change the binary-derived **Availability percentage**.
- **Available connectors**, **Occupied connectors**, **Unavailable
  connectors**, and **Total connectors**.
- **Maximum charging power**, **Price per kWh**, and **Distance**.
- **Status summary**, including connector types, operator, address, provider
  status, tariff details, coordinates, provider timestamp provenance, and
  provider-record age when known.
- **Site summary** on the parent location device when a provider reports a
  distinct site ID. This is currently supported by Belgium, Finland,
  Switzerland, and Lithuania, including sites with one EVSE.
- The Status summary's `is_favorite` attribute identifies stations selected
  as favourites for this config entry.
- One **Favorite status** sensor is created for each saved favourite and
  attached to its station device. Its state is `available` only for a known
  positive connector count, `none_available` for known zero, and `unknown` when
  availability is unknown. Stale station data and failed coordinator refreshes
  make it `unavailable`; attributes distinguish `is_stale`,
  `provider_update_success`, and `missing_refresh_count`. Numeric attributes
  expose available/total connectors, maximum power, price/currency, and
  provider-data freshness for automation triggers.
- Site summaries count the EVSE records in the current coordinator snapshot,
  not necessarily the complete physical site inventory. `in_search_area` shows
  whether any represented EVSE is in the configured radius, and
  `favorite_evse_count` identifies represented favorites. `results_may_be_truncated`
  indicates when the nearby result set may be capped. Stale EVSEs are excluded
  from availability and connector totals. The state is `available` when any
  fresh EVSE reports availability, `none_available` only when every represented
  EVSE is fresh and known unavailable, and `unknown` otherwise; the sensor is
  unavailable when no fresh EVSE remains or a coordinator update fails.
  `available_connectors` and `total_connectors` include only connector groups
  with known availability; `reported_total_connectors` and
  `connector_availability_coverage_percentage` disclose total reports and
  coverage. `connector_availability_percentage` is the available-to-known-total
  ratio. Prices are not aggregated because tariffs can differ by EVSE.
- The entry-level **Favorite summary** state is the configured favourite
  count. Its attributes report configured, discovered, known, available,
  unknown, stale, and confirmed-missing favourite counts, the last successful
  update, and nearest, cheapest, and highest-power available-favourite
  recommendations. Each recommendation uses the shared station payload; the
  cheapest result is empty when prices span multiple currencies.
- The entry-level **Operator Insights** sensor is enabled by default and its
  unitless `MEASUREMENT` state counts current provider-scoped operator groups.
  The `operators` attribute contains at most ten rows, ordered by station count
  and a stable normalized operator key. Names are trimmed, internal whitespace
  is collapsed, and matching is case-insensitive; punctuation and provider
  identity are preserved. Each row reports station counts plus any known
  availability, connector, price, and power summaries. Mixed-currency groups
  have no comparable price values. Stations without an operator name are
  counted separately as `unattributed_station_count`. No station IDs, addresses,
  or coordinates are included. The rows describe only the latest coordinator
  snapshot and are not stored as per-operator long-term statistics; only the
  numeric group count is a recordable state. This single entity can be disabled from Home Assistant's
  entity registry.
- Entry-level **Best nearby charger**, **Top nearby chargers**,
  **Nearest available charger**, **Cheapest available charger**,
  **Fastest available charger**, **Nearby charging units**, **Nearby available
  connectors**, **Nearby connector availability**, **Nearby available stations**,
  minimum/average/maximum nearby gross-price sensors per kWh, and the
  comparable-price station count. The charging-unit count covers
  current, non-stale records in that entry's configured search area (NDW
  charge-point records in the Netherlands and EVSEs in Belgium), not physical
  sites, available chargers, or nationwide coverage. Its attributes report
  unknown availability and stale records, provider, search radius, result cap,
  and whether results may be truncated.
- The available-connectors count sums only connector counts explicitly reported
  as available at current stations. It exposes known, unknown, and stale
  station counts; missing fresh availability is unknown, not zero. A Belgian
  EVSE's overall available status does not imply that its connector count is
  known.
- **Nearby connector availability** is the weighted percentage of known
  available connectors over the corresponding known total counts, rounded to
  one decimal place; it is a ratio of summed counts, not an average of station
  percentages. Connector groups with unknown availability and stale stations
  are excluded. Coverage is the known denominator over all fresh,
  provider-reported connector totals; attributes also disclose unreported
  totals. If no known denominator remains, the sensor is unknown rather than
  0%.

The entry-level **Nearby available stations** count includes a fresh in-radius
station only when at least one connector group has a known positive available
count. It counts each station once. A status-only station whose connector
counts are unknown is not counted as available by this sensor; its unknown
availability remains visible in the aggregate attributes.

These entry-level statistics share the latest snapshot and are scoped to one
config entry's fresh, in-radius records, including fresh in-radius favourites
but excluding remote or stale stations. Price aggregates reuse each station's
normalized gross tariff once, not once per connector group. Only
finite prices with a currency and an available, unambiguous tariff status are
eligible; a reported zero price is valid. Missing, conditional, incomplete,
inactive, or otherwise invalid prices do not contribute. Minimum, average, and
maximum are reported only when all eligible prices share one currency; no
currency conversion or country-based choice is made. The comparable-price
station count is zero when the eligible prices are mixed. Price attributes
distinguish valid-but-mixed prices, unknown prices, and invalid tariffs.

The entry-level **Estimated charging cost** sensor uses the currency of the
selected Best nearby station and is unknown when its tariff is incomplete or
ambiguous. **Estimated charging duration** is reported in hours when vehicle
power is available. Both sensors stay unknown until valid battery inputs are
configured and are not estimates for the Nearest, Cheapest, Fastest, or Top
nearby results.

The Home Assistant State object has its own `last_changed` and `last_updated`
timestamps. `last_changed` is when Home Assistant last observed the entity's
state value change; it changes only when the state changes. `last_updated`
changes when the state or its attributes change. For **Available**, while the
state is `on`, `last_changed` marks the last observed transition to available;
while it is `off`, it marks the last observed transition to no available
connectors. It records only the current state's last change, not separate
timestamps for the last transition in each direction. See Home Assistant's
[State and state object documentation](https://www.home-assistant.io/docs/configuration/state_object/).

These statistics are scoped to one config entry's bounded search area.
Separate entries, including overlapping searches in the same country, remain
separate and must not be summed as national coverage.

Favourites remain represented as devices when they are outside the configured
radius or the normal result cap. Nearby aggregate sensors remain radius-scoped:
they include fresh in-radius favourites but exclude remote favourites. Best
nearby gives no favourite bonus; fresh in-radius favourites compete under the
normal ranking, while remote or stale favourites are excluded.

For each availability group reported by NDW, the station also has a
disabled-by-default connector-group sensor. The provider groups connectors by type and
power characteristics; these are not individual physical connector IDs.

The occupied sensor is unknown if the provider only reports available and
total counts and some connectors are not available. This avoids treating a
reserved or out-of-service connector as occupied. The unavailable count is
`total - available`, which is the only additional count directly supported by
the NDW availability response.

With personalization disabled (the default), **Best nearby** keeps its
existing ranking: lower known prices when all candidate prices use the same
currency, then shorter distance, more available connectors, higher power, and
a stable station identifier. When personalization is enabled, its hard
constraints filter this eligible cohort before the selected preset ranks it.
Connector type, minimum power, and availability must be satisfied by the same
connector group. A fallback is used only when no full match exists and the
profile allows it; unknown availability and known hard-constraint failures are
never relaxed. The `reason` attribute retains its stable base-ranking meaning.
The presets are Balanced, Lowest price, Shortest distance, Highest
availability, Highest power, and Custom. Custom weights range from 0 to 100;
unknown values do not improve a score, mixed currencies disable price
comparison, and stable identity breaks equal scores. Preferred operators form the first-choice
tier; the selected preset ranks candidates within that tier. When no full match
exists, eligible non-preferred or explicitly permitted unknown-data candidates
may be used as fallback. Lowest price never compares different currencies; if
eligible prices have multiple currencies or none are known, the existing
Balanced order is used. When known prices share one currency, they sort ahead
of candidates with unknown prices.
The existing rank and score attributes on Best nearby and station summaries
remain objective; Top nearby items additionally expose their personalized rank
and score when personalization is enabled.

Personalized rank and score are relative to the eligible personalized cohort.
For `M` eligible candidates, the one-based personalized rank score is
`100 * (M - personalized_rank + 1) / M`; rank one scores 100. These values
change with the cohort and preset and are not absolute station-quality or
confidence measures. With no eligible personalized candidate, there is no
personalized rank or score.

The three additional selectors offer deterministic alternatives and ignore the
personalization profile. Each requires
a fresh station with a known `available_connectors` count greater than zero;
unknown availability, zero connectors, and stale records do not qualify.
**Nearest available charger** requires a known distance and chooses the
shortest. **Cheapest available charger** ignores unpriced stations, compares
only unambiguous station-level prices in one currency, and returns no station
if no price is known or known prices use multiple currencies. Its tie-breaks
are shorter distance, more available connectors, higher power, then stable
provider/station identity. **Fastest available charger** chooses the highest
positive station-level `max_power_kw`, then shorter distance and more
available connectors. It uses a lower known price only when powered
candidates' prices are comparable in one currency; missing prices sort after
known prices, and mixed currencies skip this tie-break. Stable identity breaks
any remaining tie. Fastest power is the highest reported connector-group
power, not a claim about the currently available physical plug.

The Best nearby and alternative selector sensors expose the selected station's
`best_nearby_rank`, `best_nearby_rank_score`, and
`best_nearby_candidate_count`. The Status summary sensor exposes the same
attributes for each station in the Best nearby ranking. The eligible cohort is
fresh, in-radius stations with known positive availability; a Belgium
status-only station may qualify even when its connector count is unknown. For
`N` candidates, the one-based rank score is `100 * (N - rank + 1) / N`.
Scores are relative to the current cohort, not an absolute station-quality or
confidence measure; rank one scores 100, and an empty cohort has no rank or
score and a candidate count of zero. After a failed refresh, recommendation
snapshots are not presented as current, and rank, score, and candidate count
are unknown. Existing station attributes such as
`price_per_kwh`, `currency`, `distance_m`, `available_connectors`,
`max_power_kw`, `provider`, and `provider_station_id` show the comparison
inputs; unknown inputs stay null, not zero. Provider data age is not a scoring
input. These sensors use cached coordinator results and make no extra provider
requests.

The **Top nearby chargers** sensor uses that same backend ranking and returns
at most five stations, independent of the nearby-station limit. With
personalization enabled, its list follows the personalized Best nearby order.
The existing `rank`, `score`, and `best_nearby_candidate_count` retain their
objective-ranking meanings; each item also has `personalized_rank` and
`personalized_score`. Its state is
the number of returned items; its `recommendations` attribute is `[]` after a
successful empty update and `null` after a failed update. Each item includes
the shared selected-station payload plus one-based `rank`, candidate-relative
`score`, `score_components` (`price_per_kwh`, `currency`, `distance_m`,
`available_connectors`, and `max_power_kw`), the stable `reason` code
`best_nearby_rank`, and the overall `ranking_reason`. The component values
remain null when unknown. With personalization enabled, Best nearby, Top
nearby, and Status summary include bounded personalization status, preset,
match/fallback codes, and any confirmed compatible connector group. Top nearby
items additionally include `personalized_rank` and `personalized_score`; their
base `rank` and `score` remain objective values. The bundled card shows the
profile status and fallback reason in collapsed, accessible details.
`best_nearby_candidate_count` reports the full objective eligible cohort even
when more than five stations are available. No per-rank entities, separate
recommendation history, or provider requests are created; Home Assistant
Recorder may still retain the sensor's normal state and attribute history
according to its own settings.

Best nearby, Top nearby, and alternative selection sensors expose
`result_status` values such as `selected`, `unavailable`,
`no_current_stations`, `unknown_availability`, and `none_available`.
When an enabled profile excludes every otherwise available charger, Best
nearby and Top nearby report `no_personalized_match`.
Cheapest can also report `no_comparable_price` when no known price exists or
prices use multiple currencies; Fastest reports `no_positive_power` when no
eligible station has a finite positive power; Nearest reports
`no_known_distance` when no eligible station has a known distance.

When a tracked search center moves, newly matching stations are added on the
next successful refresh. A non-favourite station absent from three consecutive
successful refreshes becomes unavailable after the first miss and its entities
and device are removed after the third. A station omitted because it no longer
matches an NDW filter follows the same lifecycle; if it matches again before
the third successful omission, its existing device and entity IDs are reused.
Saved favourites remain as unavailable devices through provider misses;
removing a favourite resumes the three-refresh removal behavior. Provider
failures and invalid location updates do not count as station absences or
replace the last successful coordinator data.

## Data updates

CurbCharge refreshes station data with a shared `DataUpdateCoordinator`. The
coordinator calls the provider once per cycle; entities never make requests.
Each config entry polls at its selected scan interval (five minutes by
default, at least one minute). This is separate from the per-request throttle:
NDW documents a maximum of 10 GeoJSON requests per second, and CurbCharge's
shared limiter spaces requests and honors `Retry-After` responses. NDW may
paginate GeoJSON results, and tariffs come from a separate OCPI file cached
for six hours. The provider client may therefore make additional HTTP requests
when more pages or uncached tariffs are needed.
NDW discovery filters run locally on the normalized, radius-bounded results
from the regular bounding-box refresh. They do not add provider requests;
matching candidates are sorted and capped before tariff lookup.
On the Status summary, `last_updated` is the provider record timestamp; on Best
nearby, `provider_last_updated` is the provider record timestamp and the legacy
`last_updated` remains the Home Assistant poll time. For both, `last_successful_update`
is when the coordinator last completed a successful refresh. Provider
timestamps describe their source record, not necessarily an availability
change, and may be older than the latest poll. The coordinator timestamp does
not advance on failed refreshes; station entities then become `unavailable`,
not `off`. These attributes are distinct from the Home Assistant State object's
`last_changed` and `last_updated` timestamps described above.

`provider_timestamp_source` identifies the timestamp as an NDW feature time,
a Belgium EVSE status time or static fallback, or a timezone-aware NOBIL record
time, or a timezone-aware AFDC directory-record time. The derived
`provider_data_age_seconds` is the whole-second age of a provider record with a
supported timestamp, calculated in UTC when coordinator-backed attributes are
written; it does not tick between polls. A missing or future timestamp, or a
Belgium static fallback timestamp, yields unknown age (`None`). NOBIL timestamps
without a timezone are left unknown; they are not assumed to be UTC. A missing NDW
timestamp does not invalidate otherwise usable availability data. Malformed
timestamps are rejected as provider errors.

The NDW source does not document a maximum update interval for an individual
station, so an unchanged timestamp can be legitimate. CurbCharge applies no
age cutoff and does not treat any age as a guarantee of current availability.
The age attribute itself does not change reported availability, Best nearby
ranking, notifications, or the coordinator's stale/unavailable behavior; only
an explicitly configured user template or Blueprint condition can use an
age limit. For Home Assistant-observed availability transitions and Recorder
history, see [Reading observed availability transitions](dashboards-and-automations.md#reading-observed-availability-transitions)
and [Historical availability and connector counts](dashboards-and-automations.md#historical-availability-and-connector-counts).

For example, a native template condition can apply a user-chosen limit:

```yaml
condition:
  - condition: template
    value_template: >
      {% set age = state_attr('sensor.your_status_summary', 'provider_data_age_seconds') %}
      {{ age is not none and age < 900 }}
```

Replace the entity ID and choose a threshold appropriate for your use; `900`
seconds (15 minutes) is illustrative only, not a CurbCharge freshness
guarantee.

These timestamps are distinct from the Home Assistant State object's
`last_changed` and `last_updated` timestamps described above. CurbCharge
reports provider data at its polling cadence; Home Assistant history records
entity state changes, so a change between polls cannot appear in the
integration's history.

### Favourite scaling and cap policy

Favourites remain uncapped and are additive to the nearby station limit. The
synthetic measurements below use one-page responses and no tariff IDs. NDW
and NOBIL favourites are assumed to be absent from the initial search response;
Belgium uses one status request per favourite with a status-capable EVSE ID and
caches its `/locations` snapshot.

| Favourites | NDW requests / limiter spacing | Belgium cold requests / spacing | Belgium warm requests / spacing | NOBIL requests / fixed spacing |
| --- | --- | --- | --- | --- |
| 0 | 1 / 0 s | 1 / 0 s | 0 / 0 s | 1 / 0 s |
| 1 | 2 / 0.11 s | 2 / 10 s | 1 / 0 s | 2 / 0 s |
| 10 | 11 / 1.10 s | 11 / 100 s | 10 / 90 s | 11 / 0 s |
| 50 | 51 / 5.50 s | 51 / 500 s | 50 / 490 s | 51 / 0 s |

NDW counts include one initial search and one follow-up bounding-box query for
each favourite missing from that response. Favourites already present do not add
a query; a tariff-feed cache miss can add one request shared by all returned
stations. Belgium cold counts include one `/locations` request; warm counts
use its cached snapshot. Each NOBIL favourite missing from the initial response
adds one documented `near` search. NOBIL has no fixed spacing; server-directed
cooldowns and transient retries are excluded. Limiter spacing assumes immediate
responses and excludes network and parsing time. The warm case assumes at least
five minutes between polls. Nearby station status requests are additional to
the favourite counts.

In the synthetic HA test with no connector groups, each returned favourite adds
11 entity-registry entries: nine station sensors, one availability binary
sensor, and one Favorite status sensor. At 50 favourites this is 550
favourite-specific entries and 50 station devices. Belgium EVSEs sharing one
site also reuse one site device, for 51 devices total; separate sites add
parent devices, and connector groups add sensor entries.

No hard cap is introduced. The Belgium 50-favourite case can spend about 8m10s
to 8m20s in rate-limit spacing, longer than the default five-minute poll. At
that default interval, one status request per EVSE averages 0.2 per minute,
below CurbCharge's local two-per-minute per-EVSE pacing; the shared 10-second
request interval is the aggregate bottleneck. These are CurbCharge safeguards,
not published Belgium DATEX II quotas. NOBIL publishes no equivalent time-based
quota, so no fixed request spacing is imposed. These synthetic counts show
linear growth
but do not establish a safe universal cut-off or an HA resource limit. Saved
favourites are therefore preserved. Any future cap needs an explicit policy that
grandfathers existing favourites instead of silently truncating them.

For an Entity source, CurbCharge samples coordinates during the normal
coordinator refreshes. It does not subscribe to every entity state change or
make a provider request for each GPS update. The movement threshold compares
each valid coordinate with the last accepted search center: smaller fixes
accumulate relative to that center, so GPS jitter below the threshold does not
move the search. With a threshold of `0`, any changed coordinates are accepted
at the next poll. Availability polling continues at its configured cadence
whether or not the center moves. A move can take up to one polling interval,
plus provider latency or rate-limit delays, to affect results; this is not
real-time tracking.

If the selected entity is unavailable or has invalid coordinates at a poll,
CurbCharge skips the provider request, retains its last successful data, and
marks station entities unavailable. It tries again on the next refresh;
updates resume when valid coordinates return.

## Services

`curbcharge.add_favorite` and `curbcharge.remove_favorite` are administrator-only
actions. Both require `config_entry_id` for a loaded CurbCharge entry and a
provider-local `station_id`; this is not a Home Assistant entity ID. Add accepts
only a freshly discovered station from the entry's latest successful nearby
search, and adding an existing favourite is an idempotent no-op. Remove works
for saved favourites even when stale or confirmed missing. Unknown IDs,
unloaded/wrong entries, and invalid calls produce visible validation errors.

Favourite membership is persisted in that config entry's options. A
membership-only change updates the favourite sensors without an immediate
provider request; normal coordinator polling supplies future provider data.
Enable **Notify on errors** in the entry's **Options → General settings** to
show Home Assistant persistent notifications for provider refresh failures,
saved-entry setup/configuration failures, and validation errors from the
favourite management services. The option is off by default. Provider notifications are
created once per outage and dismissed after a successful refresh; setup and
service-error notifications remain until manually dismissed. Disabling the
option or removing the entry clears its notifications. Inline config-flow
validation errors continue to appear in the form. These are in-app notifications
only: CurbCharge does not send mobile push notifications or call a user-selected
`notify` service. CurbCharge also does not provide device triggers or
conditions; Blueprint and automation notification actions remain user-selected.
See the
[favorite services and automation examples](dashboards-and-automations.md#favorite-services-and-automations).

For a charging stop you explicitly start, the
[move-car reminder Blueprint](dashboards-and-automations.md#move-car-reminders-for-an-explicitly-started-stop)
uses native Home Assistant helpers to remind you before the earliest parking
or idle-fee deadline, subtracting your walk-back buffer. It restores reminders
after restart without inferring your session or charging completion from
public connector status. No CurbCharge session services are required.

## Troubleshooting

- **No stations appear:** Check the configured location source, radius,
  and that the selected provider has coverage for that area.
- **Entity location is unavailable:** Check that the selected entity still
  exists and currently reports valid latitude and longitude attributes. An
  unavailable or invalid source skips provider requests until a later poll
  finds valid coordinates. If the entity was renamed or removed, use
  **Reconfigure** to select its replacement.
- **Setup cannot connect:** Check Home Assistant internet access and retry
  after a provider rate limit expires.
- **A CurbCharge error notification is missing or remains visible:** Confirm
  **Notify on errors** is enabled in the entry's **Options → General settings**.
  Provider notifications clear after a successful refresh; setup and service
  notifications must be dismissed manually. Turning the option off clears
  CurbCharge notifications. These notifications do not send mobile push; use a
  separate automation if you need that.
- **Belgium token rejected:** Confirm Eco-Movement issued the token for your
  account and that it has not expired or been revoked. Use the reauthentication
  flow for a replacement; do not include the token in a support request.
- **Belgium requests are rate limited:** Wait for the provider's `Retry-After`
  interval. All Belgium entries on the same Home Assistant host share the
  per-IP limiter; see the documented per-token limits above.
- **Belgium setup reports an unexpected format:** Check the Home Assistant logs
  for `Belgium DATEX II locations validation failed`. The warning identifies a
  parsing stage or field without printing your token or response body. Include
  that warning in a support request, not the Authorization header or dataset.
- **Belgium availability is unknown:** Static location data refreshes daily and
  dynamic status is requested per EVSE. A location can exist without a current
  status report; CurbCharge leaves that availability unknown.
- **NDW availability is unknown:** NDW may not have supplied connector availability
  for that station. CurbCharge does not infer it from operational status.
- **Price is unknown:** The provider may omit the tariff or publish conditional,
  conflicting, mixed-currency, or incomplete tax data.
- **Data looks old:** Compare the station's provider update timestamp with
  Home Assistant's last successful refresh timestamp.
- **Favorite action validation failed:** Select a loaded CurbCharge entry and
  use the provider-local station ID, not an entity ID. Add requires a station
  from the latest successful nearby search; remove accepts a saved station
  that has since gone stale or missing.
- **A station disappeared:** Temporarily missing stations remain unavailable
  for two successful polls and are removed after the third. Saved favourites
  remain unavailable until returned or unfavourited.
- **HACS shows a grey "icon not available" tile:** This is an upstream HACS
  limitation, not a CurbCharge packaging problem. CurbCharge ships its icon
  inside the integration as Home Assistant 2026.3 and later require, so it
  renders correctly under **Settings → Devices & services** and on the device
  pages. The HACS dashboard still resolves icons against the old brands CDN,
  which no longer accepts entries for custom integrations and answers with a
  placeholder image instead. See
  [hacs/integration#5171](https://github.com/hacs/integration/issues/5171);
  the Marketplace integration in Home Assistant 2026.11 shows the icon in the
  list view. Nothing needs to be reinstalled or reconfigured.

## Privacy and diagnostics

Diagnostics omit station addresses, exact station coordinates, and station
distances. They redact manual coordinates, Entity source IDs, saved favourite
references, API tokens, and personalization profile values from config-entry
data and options. A separate `personalization_profile` diagnostic summary
contains only enabled status, preset, and preference-list counts. In Entity
mode, the selected entity ID is stored locally in
the config entry and redacted from diagnostics; its changing coordinates are
not persisted or included in diagnostics. Favourite membership is stored by
provider and station ID; current display names and addresses are not persisted.
Saved coordinates are only lookup hints for NDW's spatial API and are redacted
from diagnostics.

The diagnostics `favourite_count` remains accurate, while
`favourite_references` includes at most 50 detail rows and
`favourite_references_truncated` indicates when some details were omitted.
Reference and non-favourite station IDs are represented by per-entry SHA-256
hashes derived from the config-entry ID, provider, and station ID. Station
summaries retain provider, country, availability, connector, and tariff details
but omit distance to reduce location linkability. Review downloaded diagnostics
before sharing; they are sanitized, but still contain provider and charging
status information.

CurbCharge does not log entity IDs, coordinates, credentials, or raw provider
responses. The integration does not request credentials from NDW. History and
statistics are Home Assistant Recorder data and follow its database,
retention, and exclusion settings; CurbCharge does not create a separate
history database, change Recorder settings, or send recorded history to a
provider. It does not predict availability or use AI. To download diagnostics,
open **Settings → Devices & services → CurbCharge**, open the integration menu,
and select **Download diagnostics**.

## Removing CurbCharge

Remove the integration from **Settings → Devices & services**; this also
removes its stored provider credentials. For a manual installation, delete
`custom_components/curbcharge` from the Home Assistant configuration directory
and restart Home Assistant.

[dotnl]: https://english.ndw.nu/dataportals/dot-nl
[geojson-api]: https://docs.ndw.nu/data-uitwisseling/interface-beschrijvingen/dafne-api/dafne_api_consumer_pull/
[tariffs]: https://opendata.ndw.nu/charging_point_tariffs_ocpi.json.gz
[belgium-datex-api]: https://developers.eco-movement.com/v5/docs/belgium-datex-ii
[eco-movement-ocpi-evse]: https://developers.eco-movement.com/reference/evse
[eco-movement-ocpi-guide]: https://developers.eco-movement.com/docs/data-api-user-guide
[belgium-dataset]: https://transportdata.be/en/dataset/public-charging-infrastructure-static-dataset-selected-cpos-datex-ii
[nobil]: https://nobil.no
[nobil-api]: https://info.nobil.no/api
[afdc-api-key]: https://developer.nlr.gov/signup/
[enova]: https://enova.no/english
[cc-by-4.0]: https://creativecommons.org/licenses/by/4.0/
[afir-api]: https://www.digitraffic.fi/en/road-traffic/afir/
[digitraffic]: https://www.digitraffic.fi/en/
[finland-research]: https://github.com/matthijssn/ha_curbcharge/blob/main/docs/provider-research/finland.md
[ich-tanke-strom-api]: https://github.com/SFOE/ichtankestrom_Documentation/blob/main/How%20to%20query%20ich%20tanke%20strom.md
[ich-tanke-strom]: https://www.ich-tanke-strom.ch/
[opendata-swiss]: https://opendata.swiss/dataset/ladestationen-fuer-elektroautos/
[switzerland-research]: https://github.com/matthijssn/ha_curbcharge/blob/main/docs/provider-research/switzerland.md
