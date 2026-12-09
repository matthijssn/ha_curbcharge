# Dashboards and automations

## Lovelace card

The CurbCharge card is bundled with the integration; it is not a separate HACS
plugin or a file that needs to be copied into `www`. The integration serves it
at `/curbcharge/curbcharge-card.js`. In **Settings → Dashboards → Resources**,
add that URL once as a JavaScript module. HACS updates the card with the
integration; reload or restart Home Assistant after updating.

For Via Lietuva station data, its attribution, both data licences and the
normalization notice, see the [Lithuania section of the user guide](usage.md#lithuania-via-lietuva).

Existing dashboards using `/local/curbcharge-card.js` only need a one-time
resource URL change to `/curbcharge/curbcharge-card.js`; the card configuration
does not need to change. After updating the resource, you can remove
`/config/www/curbcharge-card.js` if no other dashboard uses it. Future card
updates arrive with the integration. CurbCharge does not add a HACS frontend
item, dependency, or manifest setting for this bundled card.

### Native dashboard (no extra frontend cards)

A native dashboard can use Home Assistant's built-in Markdown and Entities
cards to show the integration-level **Best nearby** recommendation, station
details, and nearby aggregate sensors. The
[complete copyable YAML](../examples/curbcharge-dashboard.yaml) is ready to add
to a dashboard. Replace each `sensor.your_...` value with the corresponding
entity ID from your Home Assistant entity picker. Best nearby uses
CurbCharge's multi-factor ranking; it is not necessarily the closest station.
Use **Nearest available charger** when distance alone should determine the
selection.

For providers with a distinct site ID, a native Entities card can show the
parent location's site summary alongside the per-EVSE entities:

```yaml
type: entities
entities:
  - entity: sensor.your_site_summary
```

### Native map and tap-to-navigate links

The built-in Map card can plot any entity with `latitude` and `longitude`
attributes. Per-station **Status summary** sensors already provide them;
**Best nearby** provides the selected destination coordinates, and a supported
provider's **Site summary** provides the parent location coordinates. To map a
site rather than each EVSE, use:

```yaml
type: map
entities:
  - entity: sensor.your_site_summary
```

The **Show chargers on the Home Assistant map** option is enabled by default.
It adds a `device_tracker` for each discovered charger, named after the
charging station. Add a tracker to the map to show that charger directly:

```yaml
type: map
entities:
  - entity: device_tracker.your_charger
```

Trackers follow the configured nearby-station limit and favorites. Disable the
option in **CurbCharge → General settings** to remove them; the existing
station summary sensors remain available.

In the
[complete Map card example](../examples/curbcharge-map.yaml), replace both
example IDs with the entities from your instance, or remove the Status summary
row if it would duplicate the Best nearby marker. The card may also show Home
Assistant's Home zone; it is not used as a directions origin.

For one-tap links, use the built-in Markdown card template in
[`examples/curbcharge-navigation.yaml`](../examples/curbcharge-navigation.yaml).
It reads the selected entity's destination coordinates, using its address only
if coordinates are absent. Change the entity ID in both `entity_id` and the
template to use a per-station Status summary sensor instead.

Best nearby links appear only for a selected, available recommendation. A
Status summary with unknown connector availability can still provide directions
when it has valid coordinates or an address. No link is shown for a missing
destination or an unavailable/stale entity. The URLs omit route-origin
parameters, so they do not send Home Assistant's home, search-area, or vehicle
coordinates; a compatible map app can use the mobile device's current location.
The `geo:` link opens a map location only and is not turn-by-turn navigation.

These HTTPS links are opened only after the user taps them. App handoff depends
on the operating system, browser, Companion App, and installed map apps.
Google Maps and Waze may open their installed app or fall back to the provider
website. Apple Maps links use Apple's unified Maps URL format on supported
Apple operating systems; other devices may handle them differently. The
optional `geo:` URI works only when the operating system has a compatible map
handler. These are expected fallbacks, not guarantees for every device.

Before relying on the links, use the Home Assistant Companion App on Android
and iOS to tap each provider link with its app installed and absent, confirm the
fallback behavior, and check that directions start from the mobile device. Also
verify that the `geo:` link opens a location without claiming to start
navigation.

See the Home Assistant [Map card](https://www.home-assistant.io/dashboards/map/)
and [Markdown card](https://www.home-assistant.io/dashboards/markdown/)
documentation, plus the provider formats for
[Google Maps](https://developers.google.com/maps/documentation/urls/get-started),
[Apple Maps](https://developer.apple.com/documentation/mapkit/unified-map-urls),
and [Waze](https://developers.google.com/waze/deeplinks).

The native view has no custom-card dependency. If you prefer the bundled
CurbCharge card's summary layout, set its `entity` to a station **Status
summary** sensor, the Best nearby sensor, or the Top nearby chargers sensor:

```yaml
type: custom:curbcharge-card
entity: sensor.your_best_nearby_charger
```

To render the bounded Top N list instead, select its entry-level sensor:

```yaml
type: custom:curbcharge-card
entity: sensor.your_top_nearby_chargers
```

Existing YAML that sets only `entity` to a Status summary sensor remains
compatible. The card editor also offers standard or compact layout and controls
for price, connector details, station details, and update times. Secondary
details remain expandable and start collapsed. For YAML, the same options are
available:

```yaml
type: custom:curbcharge-card
entity: sensor.your_best_nearby_charger
layout: compact
title: Nearby chargers
show_price: true
show_connector_details: true
show_station_details: false
show_update_times: false
hide_fields:
  - price_per_kwh
  - available_connectors
```

EV charging estimates are optional and hidden by default. To enable them on a
single-station Status Summary or recommendation card, select separate sensors
for battery state of charge and usable capacity. Values must be in `%` and
`kWh`; sensor states must report those units. An optional attribute name reads
a numeric attribute instead of the sensor state, interpreted in the same
documented unit without conversion. Set a target percentage (100 by default).
For duration, select an EV charging-power sensor in `kW` or, if none is
available, enter an assumed power. A configured but unavailable/invalid power
sensor does not fall back to the assumed value.

```yaml
type: custom:curbcharge-card
entity: sensor.your_best_nearby_charger
enable_ev_estimates: true
ev_soc_entity: sensor.ev_battery_level
ev_capacity_entity: sensor.ev_usable_battery_capacity
ev_target_soc: 80
ev_power_entity: sensor.ev_charging_power
```

For integrations that expose the values as attributes, use keys such as
`ev_soc_attribute: battery_level`. To use a manual power assumption instead,
omit `ev_power_entity` and set `ev_assumed_power_kw: 7.2`.

The card shows estimates only when their required inputs are valid and current.
Cost requires an available, unambiguous tariff with a per-kWh rate and known
session-fee status; non-zero per-minute charges and incomplete tariffs suppress
the cost estimate. Duration is battery energy divided by the selected or
assumed charging power. Estimates exclude battery charging losses, charging
curve/power variation, and tariff components not represented by provider data;
they are not predictions of an actual charging session. Top nearby lists do
not show per-station EV estimates. These remain per-card estimates; configure
vehicle inputs in CurbCharge Options to use native estimate entities in
automations.

With only `entity` set, all metric groups are shown by default.
`show_price` controls price; `show_connector_details` controls occupied,
unavailable, and total counts; `show_station_details` controls address, maximum
power, distance, and provider-reported open status; `show_update_times` controls
the provider record timestamp, timestamp source and age, and last successful
Home Assistant refresh. Missing or unsupported provider source/age displays
**Unknown**; it does not imply stale data or change the availability status.
`title` is an optional plain-text card heading; when it is omitted or blank,
the existing station or recommendation heading is used. `hide_fields` hides
individual rows across station summaries and Top nearby recommendations while
leaving the status, navigation, and accessibility structure intact. Its field
IDs are `available_connectors`, `price_per_kwh`, `occupied_connectors`,
`unavailable_connectors`, `total_connectors`, `operator`, `address`,
`max_power_kw`, `distance_m`, `is_open`, `provider_last_updated`,
`provider_timestamp_source`, `provider_data_age_seconds`,
`last_successful_update`, `rank`, `score`, `reason`, `personalization`,
`preset`, `matched_connector_group`, and `fallback_reason`. Existing
`show_*` options continue to control their metric groups; omitting
`hide_fields` leaves all rows enabled.

The card reads only the selected Home Assistant entity; it makes no provider
requests. It displays the station name and operator when available, address,
availability, connector counts, maximum power, distance, price/currency when
known, and update times. Labels follow the Home Assistant language in English,
Dutch, French, German, Norwegian Bokmål (`nb`), Swedish (`sv`), Finnish
(`fi`), Italian (`it`), or Latvian (`lv`). Language is
independent of the selected provider country; station names and reported
currencies are preserved, and prices are not converted.
When configured with **Top nearby chargers**, it renders the backend-ordered
recommendations as one ordered list, including each station's rank, score,
ranking explanation, availability, and available price, power, and distance.
It does not sort the list or create per-result navigation links.
When personalization is enabled, Best nearby's collapsed **More details**
section includes its localized profile summary. Each Top nearby item has a
collapsed **Personalized** disclosure with its match status and, when used, a
textual fallback explanation. These details use the existing Home Assistant
attributes; a disabled profile adds no new card content.
When the entity has a valid destination, a collapsed **Navigate** disclosure
offers explicit Google Maps, Apple Maps, Waze, and open-map links; nothing opens
until the user taps a link. It is hidden for an unavailable/stale entity or an
unselected Best nearby result. A Status summary with unknown availability can
still offer links when its destination is valid.

For recommendation sensors, `provider_last_updated` is the provider station
record time and `last_successful_update` is the last successful Home Assistant
refresh. Best nearby's legacy `last_updated` meaning is preserved and should
not be used as the provider timestamp. Its `result_status` distinguishes
`selected`, `no_current_stations`, `unknown_availability`, `none_available`,
and `unavailable`. Unknown values are not zero; when the entity is unavailable,
the bundled card does not show old measurements as current. The Status summary
and Best nearby also expose `provider_timestamp_source` and
`provider_data_age_seconds`; see [Data updates](usage.md#data-updates) for their
semantics. With update times enabled, the card shows the provider timestamp,
source and age separately from the last successful Home Assistant refresh.

### Norwegian Bokmål and Swedish release smoke check

Owner-run Home Assistant UI validation for `nb` and `sv` remains an outstanding
release gate tracked in [#257](https://github.com/matthijssn/ha_curbcharge/issues/257);
automated translation and card tests do not replace it. On a safe instance,
switch between both profile languages and inspect setup, options, both NOBIL
country/key prompts, entity/state/action labels, card details/navigation, and
the visual editor. Also check Norwegian-provider data in Swedish and
Swedish-provider data in Norwegian, including a language switch on an existing
card/editor without changing saved IDs or customized names.

### Finnish release smoke check

Owner-run Home Assistant UI validation for `fi` remains an outstanding release
gate tracked in [#291](https://github.com/matthijssn/ha_curbcharge/issues/291);
automated translation and card tests do not replace it. On a safe instance,
switch the profile language to Finnish and inspect setup, options, the
Digitraffic AFIR Finland provider choice, entity/state/action labels, card
details/navigation, and the visual editor. Also check Finnish UI with a
non-Finland provider's data and a non-Finnish UI with Finland's data,
including a language switch on an existing card/editor without changing
saved IDs or customized names.

### Latvian release smoke check

Owner-run Home Assistant UI validation for `lv` remains an outstanding
release check tracked in [#331](https://github.com/matthijssn/ha_curbcharge/issues/331);
automated translation and card tests do not replace it. On a safe instance,
switch the profile language to Latvian and inspect setup/options, entities,
services, the bundled card and editor. Check Latvian UI with different
providers and a language switch on an existing card/editor without changing
saved IDs or customized names. Record the HA version, target release/commit,
card version and pass/fail/blocked result; do not claim an unrun smoke check
passed.

Use safe positive, zero, unknown, and unavailable data, and inspect
`{connector_type}` substitution, accented characters, and longer labels. Record
the HA version, target release/commit and bundled-card version, locale,
surface/scenario, date, and pass/fail/blocked result with sanitized evidence in
the issue or release PR. Use mocks for rejected/replacement credentials; do not
trigger live authentication failures or quotas for this check.

### Optional: dynamic station list with Auto-Entities

Auto-Entities is a separate community frontend card. Install it separately
through HACS Frontend and register the JavaScript module resource specified by
its own installation instructions. This optional example is not required by
CurbCharge and is separate from the native dashboard above:

```yaml
type: custom:auto-entities
card:
  type: entities
  title: CurbCharge station summaries
filter:
  include:
    - entity_id: "sensor.*_status_summary"
sort:
  method: name
```

Adjust the filter to include only the stations or areas you want to list.

### Illustrations

These desktop and mobile mockups use synthetic values only; they are not live
Home Assistant captures and contain no real location data.

![Synthetic desktop dashboard with a selected example station and nearby aggregate sensors](images/curbcharge-dashboard-selected.svg)

![Synthetic mobile dashboard showing no-current-station and unavailable edge states](images/curbcharge-dashboard-mobile-edge.svg)

## Use cases and automations

### Charger recommendations

Add an **Entities** card and select **Nearest available charger**,
**Cheapest available charger**, **Fastest available charger**, and optionally
**Best nearby charger** in the Home Assistant card editor. The entity IDs are
specific to your config entry; for YAML dashboards, replace the example IDs
with the IDs shown in your Home Assistant entity picker:

```yaml
type: entities
title: Charger recommendations
entities:
  - entity: sensor.your_nearest_available_charger
  - entity: sensor.your_cheapest_available_charger
  - entity: sensor.your_fastest_available_charger
  - entity: sensor.your_best_nearby_charger
  - entity: sensor.your_top_nearby_chargers
```

The Top nearby state is the number of listed results; the ordered list and
candidate-relative scores are available as attributes. A template can read the
first recommendation without re-sorting it:

```jinja
{% set recommendations = state_attr('sensor.your_top_nearby_chargers', 'recommendations') or [] %}
{% if recommendations %}
  {{ recommendations[0]['name'] }} (rank {{ recommendations[0]['rank'] }}, score {{ recommendations[0]['score'] }}/100)
{% else %}
  No current recommendation ({{ states('sensor.your_top_nearby_chargers') }})
{% endif %}
```

For example, this automation notifies when the top-ranked station or score
changes; it checks for a non-empty list so successful empty and unavailable
results are not treated as a charger:

```yaml
alias: Notify about the top nearby charger
trigger:
  - platform: state
    entity_id: sensor.your_top_nearby_chargers
condition:
  - condition: template
    value_template: >
      {% set recommendations = state_attr('sensor.your_top_nearby_chargers', 'recommendations') or [] %}
      {{ recommendations | count > 0 }}
action:
  - service: notify.notify
    data:
      message: >
        {% set recommendations = state_attr('sensor.your_top_nearby_chargers', 'recommendations') or [] %}
        {% if recommendations %}
          {% set recommendation = recommendations[0] %}
          {{ recommendation['name'] }} (rank {{ recommendation['rank'] }}, score {{ recommendation['score'] }}/100).
        {% else %}
          No current recommendation is available.
        {% endif %}
mode: single
```

Automations can use the selected station name as the sensor state and read
distance, price, currency, power, or the selection reason from its attributes.
For example, notify when the cheapest available station changes:

```yaml
alias: Notify about the cheapest available charger
trigger:
  - platform: state
    entity_id: sensor.your_cheapest_available_charger
condition:
  - condition: template
    value_template: >
      {{ trigger.to_state is not none
         and trigger.to_state.state not in ['unknown', 'unavailable'] }}
action:
  - service: notify.notify
    data:
      title: Cheapest available charger
      message: >
        {{ trigger.to_state.state }} is
        {{ trigger.to_state.attributes.price_per_kwh }}
        {{ trigger.to_state.attributes.currency }} per kWh,
        {{ trigger.to_state.attributes.distance_m }} m away.
mode: single
```

The values are recalculated with the regular coordinator refresh, so an
automation responds to poll updates rather than every provider or GPS event.

### Native EV charge estimate entities

Configure vehicle inputs under **Options → EV estimates**. State of charge and
usable battery capacity are required together; choose a measured vehicle power
sensor or an assumed kW value for duration. Optional attributes are interpreted
in the corresponding documented unit without conversion. A selected but
invalid or unavailable power sensor does not fall back to assumed power.

The entry-level **Estimated charging cost** and **Estimated charging duration**
entities estimate the current **Best nearby** charger only. Cost is in the
station's currency and remains unknown for incomplete or ambiguous tariffs;
duration is in hours and uses vehicle power, never charger maximum power.
Missing or invalid battery inputs or no current recommendation leave the
estimates unknown; a failed provider refresh makes the entities unavailable.
These estimates exclude charging losses and charging-curve variation.

Use the entity picker to find the config-entry-specific entity IDs:

```yaml
type: entities
title: Best nearby charge estimate
entities:
  - entity: sensor.your_estimated_charging_cost
  - entity: sensor.your_estimated_charging_duration
```

For example, notify when the estimated cost is below 10 in the station's
reported currency. The condition skips unknown and unavailable states; CurbCharge
does not convert currencies.

```yaml
alias: Notify when Best nearby charging is below budget
trigger:
  - platform: state
    entity_id: sensor.your_estimated_charging_cost
condition:
  - condition: template
    value_template: >
      {{ states('sensor.your_estimated_charging_cost') not in ['unknown', 'unavailable']
         and states('sensor.your_estimated_charging_cost') | float(999999) < 10 }}
action:
  - service: notify.notify
    data:
      message: >
        Best nearby estimate: {{ states('sensor.your_estimated_charging_cost') }}
        {{ state_attr('sensor.your_estimated_charging_cost', 'unit_of_measurement') }}.
        Estimated duration: {{ states('sensor.your_estimated_charging_duration') }} h.
mode: single
```

### Compare favorite stop costs

Configure **Options → Favorite stop costs** after saving favorites and EV
inputs. The [stop-cost guide](usage.md#total-stop-costs-for-selected-favorites)
explains pass prices, parking/idle rules, assumptions, and unknown components.
This native card compares every selected favorite, not only Best nearby.
Replace the example entity ID with your entry's **Favorite stop costs** sensor.

```yaml
type: markdown
title: Favorite stop costs
content: >-
  {% set entity = 'sensor.your_favorite_stop_costs' %}
  {% if states(entity) in ['unknown', 'unavailable', 'disabled'] %}
  Stop-cost comparison is not available.
  {% else %}
  {% for favorite in state_attr(entity, 'favorites') or [] %}
  - **{{ favorite.name }}**:
    {% if favorite.status == 'complete' %}
    {{ favorite.total }} {{ favorite.currency }}
    {% else %}
    incomplete ({{ favorite.reason }}); check the component breakdown.
    {% endif %}
  {% endfor %}
  {% if is_state(entity, 'complete') %}
  Cheapest estimate: {{ state_attr(entity, 'cheapest_total') }}
  {{ state_attr(entity, 'currency') }}.
  {% else %}
  No cheapest comparison: some costs are unknown or currencies differ.
  {% endif %}
  {% endif %}
```

Automations must likewise require state `complete` before using
`cheapest_total` or `cheapest_favorite_ids`. Do not replace unknown totals with
zero or compare the known portion of an incomplete stop against a full total.
The sensor does not promise availability or change recommendation ranking.

### Departure-goal reminders

Configure [a departure charging goal](usage.md#departure-charging-goals) under
**Options → EV estimates**, including its saved favorites. The **Departure
goal** sensor reports whether the target is already met, on track, urgent, or
not achievable from current reports. `latest_leave` is a UTC timestamp
attribute; urgency starts 30 minutes before that time. Invalid inputs produce
`unknown` with a reason instead of a reassuring status.

Import the [departure reminder Blueprint](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https://github.com/matthijssn/ha_curbcharge/blob/main/blueprints/automation/curbcharge/notify_when_departure_goal_needs_attention.yaml).
As with other Blueprints, import is separate from installing through HACS.
Create a dedicated **Text** helper with maximum length **255**, leave its
initial value unset so Home Assistant restores it, and select it as reminder
history. Clear the helper's current value once after creation (for example,
call `input_text.set_value` with `value: ""`); a never-initialized helper is
`unknown` and deliberately blocks reminders. Do not configure an `initial`
value, which would reset history on every restart.
Use a separate helper for each automation. The sensor and notification
action belong to your chosen entry; CurbCharge does not send mobile messages
itself.

Example helper and automation (replace the example entity IDs):

```yaml
input_text:
  charging_departure_reminders:
    name: Charging departure reminder history
    max: 255

automation:
  - alias: Remind me to charge before departure
    use_blueprint:
      path: curbcharge/notify_when_departure_goal_needs_attention.yaml
      input:
        departure_goal_entity: sensor.your_departure_goal
        reminder_memory: input_text.charging_departure_reminders
        notification_action:
          - action: notify.notify
            data:
              title: Charging before departure
              message: >-
                {% if reason == 'no_suitable_available_favorite' %}
                  No selected favorite currently reports suitable availability.
                {% elif reason == 'insufficient_time' %}
                  There is not enough time under the current charging assumptions.
                {% else %}
                  Leave for charging soon; latest leave time: {{ latest_leave }}.
                {% endif %}
                Currently reported options:
                {{ available_favorites | map(attribute='station_name') | join(', ') }}.
                Availability may change before arrival. No charger is reserved.
```

The Blueprint runs the selected action at most once per departure and reason:
`leave_soon`, `no_suitable_available_favorite`, and `insufficient_time`.
It suppresses target-met/unknown/on-track states, repeated provider updates,
and repeated conditions after recovery or restart. A new departure starts a
new reminder record. It records an **attempt before** calling the action to
prevent duplicate delivery; if your action fails, Home Assistant exposes the
automation error, but that attempt is not retried automatically. Clear the
helper to allow another attempt. An unknown or unavailable helper blocks
reminders. Malformed JSON produces a visible template error in the automation
trace and blocks delivery; restore the helper or clear its value. No reminder
starts or controls a charging session.

### Personalization templates and triggers

The following templates use the existing `personalization` attributes. Replace
the example entity ID and connector criteria with the values configured in your
profile. With personalization disabled, the attribute is absent and the
expressions safely return false:

```jinja
{% set profile = state_attr('sensor.your_best_nearby_charger', 'personalization') or {} %}
{{ 'preferred_operator' in profile.get('preference_matches', []) }}
```

Check whether Best nearby used a fallback and inspect its stable reason codes:

```jinja
{% set profile = state_attr('sensor.your_best_nearby_charger', 'personalization') or {} %}
{{ profile.get('fallback_used', false) }}
```

To require a preferred operator and a confirmed compatible connector group,
check both the preference match and the group facts. This example requires a
CCS Combo 2 group with at least 100 kW:

```jinja
{% set profile = state_attr('sensor.your_best_nearby_charger', 'personalization') or {} %}
{% set group = profile.get('matched_connector_group') or {} %}
{{ 'preferred_operator' in profile.get('preference_matches', [])
   and group.get('connector_type_id') == 'IEC_62196_T2_COMBO'
   and group.get('max_power_kw') is not none
   and group.get('max_power_kw') >= 100 }}
```

An enabled profile with no eligible result has a distinct status:

```jinja
{{ state_attr('sensor.your_best_nearby_charger', 'result_status') == 'no_personalized_match' }}
```

To react only when the selected station changes, compare its provider-scoped
station ID before and after the sensor update. Attach any action you choose;
this trigger/condition fragment does not assume a notification platform:

```yaml
trigger:
  - platform: state
    entity_id: sensor.your_best_nearby_charger
condition:
  - condition: template
    value_template: >
      {% set old_id = trigger.from_state.attributes.get('provider_station_id')
         if trigger.from_state is not none else none %}
      {% set new_id = trigger.to_state.attributes.get('provider_station_id')
         if trigger.to_state is not none else none %}
      {{ old_id is not none and new_id is not none and old_id != new_id }}
```

### Favorite services and automations

Favorites belong to one CurbCharge config entry. The administrator-only
`curbcharge.add_favorite` and `curbcharge.remove_favorite` actions require
`config_entry_id` for a loaded CurbCharge entry and a provider-local
`station_id`; do not pass a Home Assistant entity ID as the station ID. In the
action UI, select the config entry and enter the provider station ID. In YAML,
replace the placeholders:

```yaml
sequence:
  - service: curbcharge.add_favorite
    data:
      config_entry_id: "YOUR_CONFIG_ENTRY_ID"
      station_id: "PROVIDER_LOCAL_STATION_ID"
```

Add accepts a station only when it was freshly discovered in that entry's last
successful nearby search; a duplicate add is a no-op. An invalid/unloaded entry
or a station that is not freshly discovered returns a visible validation
error. Remove also accepts a saved favorite that has become stale or is
confirmed missing:

```yaml
sequence:
  - service: curbcharge.remove_favorite
    data:
      config_entry_id: "YOUR_CONFIG_ENTRY_ID"
      station_id: "PROVIDER_LOCAL_STATION_ID"
```

A membership-only change updates the favorite sensors without an immediate
provider request; the next regular coordinator poll refreshes provider data.
The services do not call providers or notification actions.

Each saved favorite has a config-entry-scoped **Favorite status** sensor on
its station device. Its state is `available` only when a positive connector
count is known, `none_available` when the known count is zero, and `unknown`
when availability is not known. Stale provider data or a failed refresh makes
the entity `unavailable`; `is_stale`, `provider_update_success`, and
`missing_refresh_count` distinguish these cases. Numeric attributes include
`available_connectors`, `total_connectors`, `max_power_kw`, `price_per_kwh`,
`currency`, and `provider_data_age_seconds`.

The entry-level **Favorite summary** sensor has the configured favorite count
as its state. Its attributes report configured, discovered, known,
available, unknown, stale, and confirmed-missing favorite counts, plus
`last_successful_update`. `discovered_count` counts fresh provider results;
`known_count`, `available_count`, and `unknown_count` count favorite stations,
not connector units. A favorite becomes confirmed missing after three
consecutive successful omissions; failed refreshes do not increment that
count. The `nearest_available_favorite`, `cheapest_available_favorite`, and
`highest_power_available_favorite` attributes use the same station payload as
the other selection sensors. The cheapest result is empty when the available
favorites have mixed currencies; stale and unknown values are not treated as
zero.

Availability thresholds live in automations, not CurbCharge configuration.
For example, respond to either a known zero or unknown count becoming
positively available, while deliberately excluding recovery from an
unavailable provider:

```yaml
alias: Notify when a favorite becomes available
trigger:
  - platform: state
    entity_id: sensor.your_favorite_status
    from: "none_available"
    to: "available"
    id: known_zero
  - platform: state
    entity_id: sensor.your_favorite_status
    from: "unknown"
    to: "available"
    id: unknown_to_positive
action:
  - service: notify.notify
    data:
      message: >
        Favorite {{ state_attr(trigger.entity_id, 'provider_station_id') }}
        now reports
        {{ state_attr(trigger.entity_id, 'available_connectors') }}
        available connectors.
mode: single
```

Use numeric-state triggers on `available_connectors` for connector thresholds.
The conditions below ensure the reading is current and known:

```yaml
alias: Notify when a favorite has more than two connectors
trigger:
  - platform: numeric_state
    entity_id: sensor.your_favorite_status
    attribute: available_connectors
    above: 2
condition:
  - condition: template
    value_template: >
      {{ is_state('sensor.your_favorite_status', 'available')
         and state_attr('sensor.your_favorite_status', 'provider_update_success') is true
         and state_attr('sensor.your_favorite_status', 'is_stale') is false }}
action:
  - service: notify.notify
    data:
      message: "A favorite now reports more than two available connectors."
mode: single
```

For two or fewer connectors, use `below: 3`; this includes a known zero but
does not confuse unknown data with zero:

```yaml
alias: Notify when a favorite has two or fewer connectors
trigger:
  - platform: numeric_state
    entity_id: sensor.your_favorite_status
    attribute: available_connectors
    below: 3
condition:
  - condition: template
    value_template: >
      {{ states('sensor.your_favorite_status') in ['available', 'none_available']
         and state_attr('sensor.your_favorite_status', 'provider_update_success') is true
         and state_attr('sensor.your_favorite_status', 'is_stale') is false }}
action:
  - service: notify.notify
    data:
      message: "A favorite now reports two or fewer available connectors."
mode: single
```

Price automations should check the expected currency as well as the threshold.
For a EUR price below `0.30` per kWh:

```yaml
alias: Notify when a favorite drops below 0.30 EUR per kWh
trigger:
  - platform: numeric_state
    entity_id: sensor.your_favorite_status
    attribute: price_per_kwh
    below: 0.30
condition:
  - condition: template
    value_template: >
      {{ is_state('sensor.your_favorite_status', 'available')
         and state_attr('sensor.your_favorite_status', 'currency') == 'EUR'
         and state_attr('sensor.your_favorite_status', 'provider_update_success') is true
         and state_attr('sensor.your_favorite_status', 'is_stale') is false }}
action:
  - service: notify.notify
    data:
      message: >
        Favorite price is
        {{ state_attr('sensor.your_favorite_status', 'price_per_kwh') }} EUR/kWh.
mode: single
```

To report a confirmed missing favorite without treating a provider outage as
a miss, wait for the third successful omission and require both freshness
flags:

```yaml
alias: Notify when a favorite is confirmed missing
trigger:
  - platform: template
    value_template: >
      {{ is_state('sensor.your_favorite_status', 'unavailable')
         and state_attr('sensor.your_favorite_status', 'provider_update_success') is true
         and state_attr('sensor.your_favorite_status', 'is_stale') is true
         and state_attr('sensor.your_favorite_status', 'missing_refresh_count') == 3 }}
action:
  - service: notify.notify
    data:
      message: >
        Favorite
        {{ state_attr('sensor.your_favorite_status', 'provider_station_id') }}
        was missing in three successful refreshes.
mode: single
```

These snippets use `notify.notify` only as an example of a user-owned action;
replace it with a notification target configured in your Home Assistant.
CurbCharge never calls notification services. Favorites are uncapped; many
remote NDW favorites can add rate-limited lookups and lengthen a refresh. See
[Data updates](usage.md#data-updates) for provider timing details.

### Availability notifications

Import the [CurbCharge availability notification Blueprint](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fmatthijssn%2Fha_curbcharge%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fcurbcharge%2Fnotify_when_charging_point_available.yaml)
into Home Assistant. Blueprint import is separate from installing CurbCharge
through HACS. Create an automation from the imported Blueprint, select one or
more station **Status summary** or **Favorite Status** sensors, then choose
your preferred Home Assistant notification action.

By default, the Blueprint triggers on a known `none_available` →
`available` transition, preserving the original behavior. The **Availability
transition** input can instead target a known `available` →
`none_available` transition or either known transition. Startup,
`unknown`/`unavailable` recovery, and provider outages do not count as
availability changes. You can require the target state to remain for a
minimum duration; this timer resets if Home Assistant restarts or the
automation reloads. The action receives `station_name`, `station_entity`,
`previous_status`, and `current_status`.

The optional provider-data-age check is off by default. If enabled, the
Blueprint first uses the selected sensor's `provider_data_age_seconds` when
available, then falls back to its provider `last_updated` timestamp. It
suppresses the action when the selected age is missing, invalid, in the future,
or older than the configured maximum. Provider timestamps can describe a
record update, not necessarily an availability change, and the data provider
does not promise a fixed maximum age. Set this guard to a threshold appropriate
for your use; it is not a guarantee that the station is currently available.
Polling also adds latency, so notifications are not real-time.

In your selected action, the Blueprint provides `station_name` and
`station_entity` variables. To create a simple manual automation instead,
listen for the same explicit Status summary transition:

```yaml
alias: Notify when a charging station is available
trigger:
  - platform: state
    entity_id: sensor.your_station_status_summary
    from: "none_available"
    to: "available"
action:
  - service: notify.notify
    data:
      title: Charging station available
      message: "{{ trigger.to_state.attributes.station_name }} now reports an available connector."
mode: single
```

### Notify when any nearby station becomes available

Import the [nearby availability Blueprint](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https://github.com/matthijssn/ha_curbcharge/blob/main/blueprints/automation/curbcharge/notify_when_nearby_station_becomes_available.yaml)
to watch one entry's **Nearby available stations** count without selecting
individual nearby stations. Select the matching **Top nearby chargers** sensor
from the same CurbCharge entry. The Blueprint triggers when both the previous
and current counts are numeric and the count increases; it ignores startup and
unknown/unavailable recovery.

The action receives `previous_available_station_count`,
`available_station_count`, `available_stations_entity`,
`top_nearby_entity`, and `current_top_nearby_recommendations`. The
recommendations are current context, not a station-by-station change log, so
do not claim a particular station caused the increase unless your own
automation can verify that.

### Notify when favorite data needs attention

Import the [favorite data Blueprint](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https://github.com/matthijssn/ha_curbcharge/blob/main/blueprints/automation/curbcharge/notify_when_favorite_data_needs_attention.yaml)
and select the entry's **Favorite summary** sensor. It can notify when the
stale or confirmed-missing favorite count increases after a successful refresh,
or when a provider update fails after at least one successful refresh. It
ignores initial setup failures, recovery, and unchanged failures. These
notifications describe data quality, not charger availability.

The action receives `data_issue` (`favorites_stale`,
`favorites_confirmed_missing`, or `provider_update_failed`),
`stale_favorite_count`, `confirmed_missing_favorite_count`,
`configured_favorite_count`, and `last_successful_update`. A confirmed-missing
favorite has been absent in three successful refreshes; CurbCharge does not
remove it automatically.

### Notify when a favorite tariff crosses a threshold

Import the [favorite tariff Blueprint](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https://github.com/matthijssn/ha_curbcharge/blob/main/blueprints/automation/curbcharge/notify_when_favorite_tariff_crosses_threshold.yaml),
select one or more **Favorite Status** sensors, and enter a price per kWh,
currency code, and crossing direction. It triggers only when a reported,
unambiguous tariff in that currency crosses the threshold; a price that starts
already above or below the threshold does not trigger. Unknown, incomplete, or
ambiguous tariffs are ignored.

The action receives `station_name`, `station_entity`, `previous_price`,
`current_price`, `currency`, `price_threshold`, and `threshold_direction`.

### Move-car reminders for an explicitly started stop

Import the [move-car reminder Blueprint](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https://github.com/matthijssn/ha_curbcharge/blob/main/blueprints/automation/curbcharge/remind_to_move_car.yaml)
separately from installing CurbCharge through HACS. This is a personal reminder,
not session detection: public connector status never starts, ends, or changes
your stop, and the reminder never means charging has finished.

Create two **Toggle** helpers, a **Text** helper for your selected station, and
one or two **Date and/or time** helpers with **both date and time enabled**.
Add one more date-and-time helper for the **Calculated reminder time**; the
Blueprint manages it, so do not edit it or select it as a deadline.
Select the applicable parking-limit and/or idle-fee deadline helpers in the
Blueprint. Every selected deadline must be set; if only one limit applies,
select only that helper, rather than inventing a second deadline. Select your
notification action and a non-negative walk-back buffer in minutes.

The reminder is scheduled at **the earliest deadline minus the buffer**. For
example, parking until 14:00, idle fees from 13:45, and a 10-minute walk produce
a 13:35 reminder. This does not add grace time or calculate fees.
Native date/time helpers use whole seconds; fractional-minute buffers round
the reminder down to the earlier second, not past the requested reminder time.
Missing station labels, unavailable helpers, incomplete date/time helpers,
and invalid buffers produce an in-app setup notification and an automation
trace error instead of scheduling a misleading reminder.

The following complete YAML example uses both deadlines. Merge these sections
with your existing configuration, or use a Home Assistant package. Replace
`notify.notify` with your configured notification action. For a single limit,
remove the other date/time helper, script field, setter, and Blueprint input
list item.

```yaml
input_boolean:
  curbcharge_stop_active:
    name: CurbCharge stop active
  curbcharge_move_reminder_sent:
    name: CurbCharge move reminder attempted
input_text:
  curbcharge_stop_station:
    name: CurbCharge selected station
    max: 255
input_datetime:
  curbcharge_parking_until:
    name: CurbCharge parking until
    has_date: true
    has_time: true
  curbcharge_idle_from:
    name: CurbCharge idle fees from
    has_date: true
    has_time: true
  curbcharge_move_reminder_at:
    name: CurbCharge calculated reminder time
    has_date: true
    has_time: true

script:
  curbcharge_start_stop:
    alias: Start or replace my charging stop
    mode: single
    fields:
      station_name:
        name: Station name or identifier
        required: true
        selector:
          text: {}
      parking_until:
        name: Parking until
        required: true
        selector:
          datetime: {}
      idle_from:
        name: Idle fees from
        required: true
        selector:
          datetime: {}
    sequence:
      - action: input_boolean.turn_off
        target:
          entity_id: input_boolean.curbcharge_stop_active
      - action: input_text.set_value
        target:
          entity_id: input_text.curbcharge_stop_station
        data:
          value: "{{ station_name }}"
      - action: input_datetime.set_datetime
        target:
          entity_id: input_datetime.curbcharge_parking_until
        data:
          datetime: "{{ parking_until }}"
      - action: input_datetime.set_datetime
        target:
          entity_id: input_datetime.curbcharge_idle_from
        data:
          datetime: "{{ idle_from }}"
      - action: input_boolean.turn_off
        target:
          entity_id: input_boolean.curbcharge_move_reminder_sent
      - action: input_boolean.turn_on
        target:
          entity_id: input_boolean.curbcharge_stop_active
  curbcharge_cancel_stop:
    alias: Cancel my charging stop
    sequence:
      - action: input_boolean.turn_off
        target:
          entity_id: input_boolean.curbcharge_stop_active

automation:
  - id: curbcharge_move_car_reminder
    alias: Remind me to move my car
    use_blueprint:
      path: curbcharge/remind_to_move_car.yaml
      input:
        session_active: input_boolean.curbcharge_stop_active
        reminder_sent: input_boolean.curbcharge_move_reminder_sent
        station_label: input_text.curbcharge_stop_station
        deadline_entities:
          - input_datetime.curbcharge_parking_until
          - input_datetime.curbcharge_idle_from
        reminder_time: input_datetime.curbcharge_move_reminder_at
        walk_back_minutes: 10
        notification_action:
          - action: notify.notify
            data:
              title: Time to return to your car
              message: >-
                Return to {{ station_name }}.
                Your earliest parking/idle-fee deadline is
                {{ as_local(as_datetime(deadline)).strftime('%H:%M') }}.
```

Run **Start or replace my charging stop** from **Developer tools > Actions**,
entering the station name/identifier you chose and the actual local deadlines.
An automation can also call this script with those fields, for example copying
a chosen favorite's name into `station_name`. Run **Cancel my charging stop**
when you leave. Do not turn the active toggle on directly to replace a stop:
the start script turns it off first, updates the inputs, resets reminder
history, and only then activates the replacement.

Editing a deadline while active reschedules a pending reminder and cancels the
old schedule. Once a reminder has been attempted, edits do not send another one.
Each automation needs its own helper set. Do not set `initial` on these helpers:
their native restored state must preserve the active stop, selected station,
deadlines, and reminder-attempt flag across restarts. No integration session
services or custom storage are involved.

The calculated helper drives a native time trigger, not a long-running
automation delay that could hold up startup. Cancellation leaves its displayed
time in place, but the inactive stop suppresses any action at that time.
Home Assistant startup and automation reload both re-evaluate the saved stop.
A reminder that became due offline runs as soon as Home Assistant starts;
future reminders resume waiting. Nothing can deliver while Home Assistant is
offline. Keep the automation enabled. This uses absolute deadlines, not just
a timer-finished event that could be missed during downtime.

The attempt flag is saved **before** invoking your action to avoid duplicate
attempts after restart or deadline edits. A failed/interrupted action is visible
in the automation trace but is not automatically retried. Explicitly clear the
reminder-attempt toggle to retry an active stop, or start a replacement stop.
Cancellation cannot retract a notification already handed to your notification
service. Abrupt power loss can also lose native helper state not yet saved to
disk; this is not an exactly-once delivery guarantee. The action receives
`station_name`, `deadline_entity`, `deadline`, `reminder_at` (ISO timestamps),
and `walk_back_minutes`.

### Reading observed availability transitions

For **Available**, `on` and `off` are known provider reports. `unknown` means
the latest snapshot has no usable availability; `unavailable` means the entity
cannot currently report, for example because its station is stale or a
coordinator refresh failed. Neither is an `off` state. A missed station becomes
unavailable after a successful poll; non-favourites are removed after three
consecutive successful misses, while favourites remain unavailable. Failed
refreshes do not count as misses.

To inspect how long the current state has been known, paste this guarded
template into **Developer tools > Template**. It returns seconds only for a
current `on` or `off` state:

```jinja
{% set entity_id = 'binary_sensor.your_station_available' %}
{% set current = states(entity_id) %}
{% if current in ['on', 'off'] %}
  {% set state = states.binary_sensor.your_station_available %}
  {{ (as_timestamp(now()) - as_timestamp(state.last_changed)) | int }}
{% else %}
  No known availability state
{% endif %}
```

`last_changed` is the time Home Assistant observed that transition, not the
provider's actual transition time. CurbCharge does not restore a station's
prior live state after a Home Assistant restart or config-entry reload; a fresh
snapshot establishes the current state, so this duration does not span a
restart. Earlier transitions may still be visible in Recorder-backed History
while they remain within its retention.

In an automation, `trigger.from_state` and `trigger.to_state` are the state
objects on either side of the trigger. Guard against missing or non-binary
states so startup, recovery from a gap, and attribute-only updates are not
reported as known availability transitions:

```yaml
alias: Notify about an observed availability transition
trigger:
  - platform: state
    entity_id: binary_sensor.your_station_available
condition:
  - condition: template
    value_template: >
      {{ trigger.from_state is not none
         and trigger.to_state is not none
         and trigger.from_state.state in ['on', 'off']
         and trigger.to_state.state in ['on', 'off']
         and trigger.from_state.state != trigger.to_state.state }}
action:
  - service: notify.notify
    data:
      title: Station availability changed
      message: >
        Home Assistant observed {{ trigger.from_state.state }} to
        {{ trigger.to_state.state }} at {{ trigger.to_state.last_changed }}.
mode: single
```

The trigger timestamp is Home Assistant's observation time. This example reads
built-in state objects only; it does not create a timestamp entity or save a
separate transition history.

### Historical availability and connector counts

The **Available** binary sensor gives a per-station `on`/`off` timeline from
provider snapshots. The **Availability percentage** sensor is the current
snapshot expressed as `100%`, `0%`, or unknown; it does not calculate the
percentage of time a charger was available. The nearby connector percentage is
a separate, search-area aggregate weighted by known connector counts.

The station-level **Connector availability percentage** uses reported
`available_connectors / total_connectors`. It remains unknown when counts are
partial or unknown, or when the total is zero. It is separate from the
binary-derived **Availability percentage** and does not change that entity's
history or meaning.

To calculate how long a station was reported available, create Home Assistant's
built-in [History Stats](https://www.home-assistant.io/integrations/history_stats/)
helpers for its **Available** binary sensor. This daily example reports
available time, known `on`/`off` time, availability among known time, and
coverage of today's period. Replace the binary sensor entity ID and adjust the
start/end templates for another station or period:

```yaml
sensor:
  - platform: history_stats
    name: Station available time today
    entity_id: binary_sensor.your_station_available
    state: "on"
    type: time
    start: "{{ today_at() }}"
    end: "{{ now() }}"
  - platform: history_stats
    name: Station known availability time today
    entity_id: binary_sensor.your_station_available
    state:
      - "on"
      - "off"
    type: time
    start: "{{ today_at() }}"
    end: "{{ now() }}"

template:
  - sensor:
      - name: Station availability among known time today
        unit_of_measurement: "%"
        state: >
          {% set available = states('sensor.station_available_time_today') %}
          {% set known = states('sensor.station_known_availability_time_today') %}
          {% if is_number(available) and is_number(known) and known | float(0) > 0 %}
            {{ (100 * (available | float) / (known | float)) | round(1) }}
          {% else %}
            unknown
          {% endif %}
      - name: Station known data coverage today
        unit_of_measurement: "%"
        state: >
          {% set known = states('sensor.station_known_availability_time_today') %}
          {% set period_hours = (as_timestamp(now()) - as_timestamp(today_at())) / 3600 %}
          {% if is_number(known) and known | float(0) > 0 and period_hours > 0 %}
            {{ (100 * (known | float) / period_hours) | round(1) }}
          {% else %}
            unknown
          {% endif %}
```

The helper uses Home Assistant's [History](https://www.home-assistant.io/integrations/history/)
data, which is stored by [Recorder](https://www.home-assistant.io/integrations/recorder/),
and is limited by its retention. The `time` helpers report hours and count only
`on` and `off`;
unknown provider availability and unavailable entities are gaps, not known
downtime. The availability percentage divides available time by known time,
while coverage divides known time by the requested period. Both remain unknown
when no known time is available, instead of reporting a misleading zero. Keep
the requested period within Recorder's retained history: purged or excluded
history cannot be recovered, and this calculation describes provider-reported
observations, not guaranteed charger uptime.

Use a [History Graph](https://www.home-assistant.io/dashboards/history-graph/)
for recent state changes and connector counts:

```yaml
type: history-graph
title: Station availability and connector counts
hours_to_show: 24
entities:
  - binary_sensor.your_station_available
  - sensor.your_station_available_connectors
  - sensor.your_station_total_connectors
```

For longer-term hourly trends, use Home Assistant's
[Statistics Graph](https://www.home-assistant.io/dashboards/statistics-graph/)
with the per-station percentage sensor:

```yaml
type: statistics-graph
title: Station availability, hourly
days_to_show: 30
period: hour
chart_type: line
stat_types:
  - mean
entities:
  - sensor.your_station_availability_percentage
```

For the reported share of connectors available at the station, graph the
`connector_availability_percentage` sensor instead:

```yaml
type: statistics-graph
title: Connector availability, hourly
days_to_show: 30
period: hour
chart_type: line
stat_types:
  - mean
entities:
  - sensor.your_station_connector_availability_percentage
```

Connector counts have different units, so graph them in a separate card:

```yaml
type: statistics-graph
title: Connector counts, hourly
days_to_show: 30
period: hour
chart_type: line
stat_types:
  - mean
entities:
  - sensor.your_station_available_connectors
  - sensor.your_station_total_connectors
```

The configured search area also has `nearby_available_stations`,
`nearby_minimum_price_per_kwh`, `nearby_average_price_per_kwh`,
`nearby_maximum_price_per_kwh`, and `nearby_comparable_price_station_count`.
Price aggregates count each station once and have a value only when all
eligible prices share one currency. Their unit follows that currency (for
example, `EUR/kWh`); mixed currencies produce unknown prices with
`currency_status: mixed_currencies`. Price sensor attributes report
contributing and excluded station counts and tariff quality statuses without
listing station IDs.

A built-in Statistics Graph can show the search-area station and comparable
price counts:

```yaml
type: statistics-graph
title: Nearby availability and comparable prices
days_to_show: 30
period: hour
chart_type: line
stat_types:
  - mean
entities:
  - sensor.your_nearby_available_stations
  - sensor.your_nearby_comparable_price_station_count
```

For a price graph, use the minimum, average, and maximum sensors only while the
eligible prices remain in one currency:

```yaml
type: statistics-graph
title: Nearby gross prices
days_to_show: 30
period: hour
chart_type: line
stat_types:
  - mean
entities:
  - sensor.your_nearby_minimum_price_per_kwh
  - sensor.your_nearby_average_price_per_kwh
  - sensor.your_nearby_maximum_price_per_kwh
```

The price unit follows the current eligible currency. A currency change changes
the unit metadata; currencies are not convertible, so Recorder may interrupt
long-term statistics for that sensor. Review **Developer Tools → Statistics**
after a unit change, and do not compare or combine values across currencies.
CurbCharge does not convert prices or keep a separate historical store.

A built-in Markdown card can display the latest bounded Operator Insights rows:

```yaml
type: markdown
content: |
  {% set entity = 'sensor.your_operator_insights' %}
  {% set operators = state_attr(entity, 'operators') or [] %}
  {% for row in operators %}
  - **{{ row.operator | e }}** ({{ row.provider | e }}): {{ row.station_count }} stations
  {% endfor %}
  {% if state_attr(entity, 'operator_list_truncated') %}
  _Showing {{ state_attr(entity, 'displayed_operator_group_count') }} of {{ state_attr(entity, 'total_operator_group_count') }} groups._
  {% endif %}
```

These count, percentage, and price entities are `MEASUREMENT` snapshots from
successful coordinator updates. Recorder statistics summarize the samples it
observes; they are not time-weighted availability or a custom history. The
`Operator Insights` numeric group count is recordable, but its per-operator
`operators` attribute is only the latest bounded snapshot and has no separate
long-term series.

The price sensors have no currency device class; their unit is the current
eligible currency per kWh. If that currency changes, Home Assistant sees a unit
metadata change. Currencies are not convertible, so long-term statistics may
be interrupted or require attention in **Developer Tools → Statistics**.
Do not compare price statistics across currencies. CurbCharge does not convert
prices or keep a separate historical store.

Home Assistant's [Recorder](https://www.home-assistant.io/integrations/recorder/)
keeps detailed state history for 10 days by default (`purge_keep_days`); this
can be changed in the Home Assistant Recorder configuration. Five-minute
statistics follow that retention, while hourly long-term statistics for
measurement sensors such as availability percentages and nearby counts are
retained indefinitely. Price statistics are available while their unit
metadata remains compatible; currency changes may interrupt that series. The
hourly mean of the binary-derived percentage sensor is a trend of reported
`0%`/`100%` values, not an exact time-in-state calculation; it cannot show
changes between provider polls.
For numeric sensors with long-term statistics, History Graph may use hourly
aggregates for older portions of its range; binary sensor transitions remain
limited to retained detailed history.

Recorder storage is managed by Home Assistant. Each enabled station entity
included in Recorder adds history and eligible statistics, so following more
stations increases database use. Choose Recorder retention and exclusions to
suit your instance; long-term statistics persist until removed or the database
is cleared. Replace the example entity IDs above with the IDs shown in your
Home Assistant entity picker.
