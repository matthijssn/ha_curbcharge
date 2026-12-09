"""Pure stop-cost checks, runnable with unittest without the Linux-only HA plugin."""

import json
import unittest
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

from custom_components.curbcharge.models import ChargingTariff, TariffStatus
from custom_components.curbcharge.providers.ndw_nl import _station_from_feature
from custom_components.curbcharge.stop_cost import (
    StopCostOverride,
    StopCostSettings,
    estimate_stop_cost,
)


class StopCostTests(unittest.TestCase):
    def setUp(self):
        fixture = json.loads(
            (Path(__file__).parent / "fixtures" / "stations.json").read_text()
        )
        self.station = replace(
            _station_from_feature(fixture["features"][0], 52, 5),
            tariff=ChargingTariff(
                "EUR",
                Decimal("0.5"),
                Decimal("2"),
                Decimal("0.02"),
                None,
                "test",
                charging_time_price_verified=True,
            ),
            tariff_status=TariffStatus.AVAILABLE,
        )
        self.free_parking = StopCostOverride(currency="EUR", parking_type="free")

    def test_source_components_and_personal_parking_idle_rules(self):
        tariff = self.station.tariff
        rule = StopCostOverride.from_config(
            {
                "currency": "eur",
                "parking_type": "per_hour",
                "parking_price": "2",
                "parking_grace_minutes": 30,
                "idle_price_per_minute": "0.1",
                "idle_grace_minutes": 10,
            }
        )
        result = estimate_stop_cost(self.station, rule, 20, 120, 30)
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["total"], 20.4)
        self.assertEqual(result["currency"], "EUR")
        for key, amount in {
            "energy": 10,
            "session": 2,
            "charging_time": 2.4,
            "parking": 4,
            "idle": 2,
        }.items():
            self.assertEqual(result["components"][key]["amount"], amount)
            self.assertEqual(result["components"][key]["state"], "known")
        self.assertEqual(result["components"]["energy"]["source"], "provider")
        self.assertEqual(result["components"]["parking"]["override"], "parking")
        self.assertEqual(result["components"]["idle"]["source"], "user_override")
        self.assertEqual(result["provider_tariff_source"], "test")
        self.assertEqual(self.station.tariff, tariff)

    def test_free_flat_and_unknown_parking_are_distinct(self):
        for rule, amount, state in (
            (self.free_parking, 0, "known"),
            (
                replace(
                    self.free_parking, parking_type="flat", parking_price=Decimal("3")
                ),
                3,
                "known",
            ),
            (StopCostOverride(), None, "unknown"),
        ):
            with self.subTest(rule=rule):
                result = estimate_stop_cost(self.station, rule, 20, 120, 0)
                self.assertEqual(result["components"]["parking"]["amount"], amount)
                self.assertEqual(result["components"]["parking"]["state"], state)
                self.assertEqual(
                    result["components"]["idle"]["state"], "not_applicable"
                )
                self.assertEqual(
                    result["total"], None if amount is None else 14.4 + amount
                )
        result = estimate_stop_cost(self.station, StopCostOverride(), 20, 120, 15)
        self.assertEqual(result["unknown_components"], ["parking", "idle"])
        self.assertEqual(result["reason"], "unknown_components")
        self.assertEqual(result["components"]["energy"]["amount"], 10)

    def test_grace_boundaries_and_zero_energy(self):
        rule = StopCostOverride(
            currency="EUR",
            parking_type="per_hour",
            parking_price=Decimal("1"),
            parking_grace_minutes=120,
            idle_price_per_minute=Decimal("0.1"),
            idle_grace_minutes=15,
        )
        for extra, parking, idle in ((15, 0, 0), (30, 0, 1.5), (45, 0.25, 3)):
            with self.subTest(extra=extra):
                result = estimate_stop_cost(self.station, rule, 20, 90, extra)
                self.assertEqual(result["components"]["parking"]["amount"], parking)
                self.assertEqual(result["components"]["idle"]["amount"], idle)
        result = estimate_stop_cost(self.station, StopCostOverride(), 0, 0, 0)
        self.assertEqual(result["total"], 0)
        self.assertTrue(
            all(
                component["state"] == "not_applicable"
                for component in result["components"].values()
            )
        )
        flat = replace(
            self.free_parking, parking_type="flat", parking_price=Decimal("5")
        )
        self.assertEqual(estimate_stop_cost(self.station, flat, 0, 0, 0)["total"], 0)

    def test_pass_overrides_do_not_mutate_source_and_can_be_removed(self):
        rule = replace(self.free_parking, energy_price_per_kwh=Decimal("0.25"))
        result = estimate_stop_cost(self.station, rule, 20, 120, 0)
        self.assertEqual(result["total"], 9.4)
        self.assertEqual(
            result["components"]["energy"]["override"], "energy_price_per_kwh"
        )
        self.assertEqual(self.station.tariff.price_per_kwh, Decimal("0.5"))
        self.assertEqual(
            estimate_stop_cost(self.station, self.free_parking, 20, 120, 0)["total"],
            14.4,
        )
        no_fees = replace(
            self.free_parking,
            energy_price_per_kwh=Decimal(0),
            session_fee=Decimal(0),
            charging_price_per_minute=Decimal(0),
            idle_price_per_minute=Decimal(0),
        )
        unpriced = replace(self.station, tariff=None)
        self.assertEqual(estimate_stop_cost(unpriced, no_fees, 20, 120, 15)["total"], 0)
        result = estimate_stop_cost(unpriced, self.free_parking, 20, 120, 15)
        self.assertIsNone(result["total"])
        self.assertEqual(
            result["unknown_components"], ["energy", "session", "charging_time", "idle"]
        )

    def test_only_verified_nonzero_provider_time_rates_are_used(self):
        for provider, verified in (
            ("ndw_dot_nl", True),
            ("ndw_dot_nl", False),
            ("other_provider", True),
            ("other_provider", False),
        ):
            with self.subTest(provider=provider, verified=verified):
                station = replace(
                    self.station,
                    provider=provider,
                    tariff=replace(
                        self.station.tariff, charging_time_price_verified=verified
                    ),
                )
                result = estimate_stop_cost(station, self.free_parking, 20, 120, 0)
                if verified:
                    self.assertEqual(result["total"], 14.4)
                else:
                    self.assertIsNone(result["total"])
                    self.assertEqual(
                        result["components"]["charging_time"]["reason"],
                        "unverified_time_rate",
                    )
                override = replace(
                    self.free_parking, charging_price_per_minute=Decimal("0.03")
                )
                self.assertEqual(
                    estimate_stop_cost(station, override, 20, 120, 0)["total"], 15.6
                )
                free_time = replace(
                    station, tariff=replace(station.tariff, price_per_minute=Decimal(0))
                )
                self.assertEqual(
                    estimate_stop_cost(free_time, self.free_parking, 20, 120, 0)[
                        "total"
                    ],
                    12,
                )

    def test_incompatible_currencies_keep_breakdowns_without_total(self):
        rule = replace(
            self.free_parking, currency="USD", energy_price_per_kwh=Decimal("0.25")
        )
        result = estimate_stop_cost(self.station, rule, 20, 120, 0)
        self.assertIsNone(result["total"])
        self.assertIsNone(result["currency"])
        self.assertEqual(result["reason"], "mixed_currencies")
        self.assertEqual(result["components"]["energy"]["currency"], "USD")
        self.assertEqual(result["components"]["session"]["currency"], "EUR")
        for currency in ("", "ZZZ"):
            station = replace(
                self.station, tariff=replace(self.station.tariff, currency=currency)
            )
            result = estimate_stop_cost(station, self.free_parking, 20, 120, 0)
            self.assertEqual(
                result["components"]["energy"]["reason"], "currency_unknown"
            )
            self.assertIsNone(result["total"])
            result = estimate_stop_cost(station, StopCostOverride(), 0, 0, 0)
            self.assertEqual(result["reason"], "currency_unknown")

    def test_invalid_and_unavailable_inputs_never_become_complete(self):
        for station in (None, replace(self.station, is_stale=True)):
            result = estimate_stop_cost(station, self.free_parking, 20, 120, 0)
            self.assertEqual(result["reason"], "station_unavailable")
            self.assertIsNone(result["total"])
        for energy, minutes in ((None, 120), (20, None), (None, None)):
            result = estimate_stop_cost(
                self.station, self.free_parking, energy, minutes, 0
            )
            self.assertEqual(result["reason"], "invalid_vehicle_inputs")
            self.assertIsNone(result["total"])
            self.assertEqual(result["components"]["parking"]["amount"], 0)
        flat = replace(self.free_parking, parking_type="flat", parking_price=Decimal(1))
        self.assertIsNone(estimate_stop_cost(self.station, flat, 20, None, 0)["total"])
        for status in (TariffStatus.CONDITIONAL, TariffStatus.INACTIVE):
            station = replace(
                self.station, tariff=replace(self.station.tariff, status=status)
            )
            self.assertIsNone(
                estimate_stop_cost(station, self.free_parking, 20, 120, 0)["total"]
            )
        station = replace(self.station, tariff_status=TariffStatus.AMBIGUOUS)
        self.assertIsNone(
            estimate_stop_cost(station, self.free_parking, 20, 120, 0)["total"]
        )
        for price in ("-1", "NaN", "Infinity", "1e309"):
            station = replace(
                self.station,
                tariff=replace(self.station.tariff, price_per_kwh=Decimal(price)),
            )
            result = estimate_stop_cost(station, self.free_parking, 20, 120, 0)
            self.assertEqual(
                result["components"]["energy"]["reason"], "invalid_provider_rate"
            )
        huge = replace(self.free_parking, energy_price_per_kwh=Decimal("1e308"))
        result = estimate_stop_cost(self.station, huge, 20, 120, 0)
        self.assertEqual(
            result["components"]["energy"]["reason"], "amount_out_of_range"
        )
        huge = replace(
            huge, session_fee=Decimal("1e308"), charging_price_per_minute=Decimal(0)
        )
        self.assertEqual(
            estimate_stop_cost(self.station, huge, 1, 1, 0)["reason"],
            "amount_out_of_range",
        )
        hourly = replace(
            self.free_parking, parking_type="per_hour", parking_price=Decimal(0)
        )
        self.assertIsNone(
            estimate_stop_cost(self.station, hourly, 20, 1e308, 1e308)["total"]
        )

    def test_settings_round_trip_and_reject_invalid_prices_rules_and_durations(self):
        rule = StopCostOverride.from_config(
            {
                "currency": " eur ",
                "energy_price_per_kwh": "0.123400",
                "session_fee": "0",
            }
        )
        settings = StopCostSettings(("stable-id",), 15, {"stable-id": rule})
        self.assertEqual(
            StopCostSettings.from_config(json.loads(json.dumps(settings.as_config()))),
            settings,
        )
        self.assertEqual(
            settings.as_config()["overrides"]["stable-id"]["energy_price_per_kwh"],
            "0.123400",
        )
        self.assertEqual(StopCostSettings.from_config(None), StopCostSettings())
        self.assertEqual(
            StopCostOverride.from_config({"currency": "", "session_fee": ""}),
            StopCostOverride(),
        )
        invalid_rules = [
            None,
            [],
            {"other": "0"},
            {"currency": 12},
            {"currency": "EU"},
            {"currency": "ZZZ"},
            {"currency": "EÜR"},
            {"energy_price_per_kwh": "0.2"},
            {"currency": "EUR", "parking_type": "invalid"},
            {"currency": "EUR", "parking_type": "flat"},
            {"currency": "EUR", "parking_type": "free", "parking_price": "1"},
            {"parking_grace_minutes": 1},
            {"idle_grace_minutes": 1},
        ]
        for key in (
            "energy_price_per_kwh",
            "session_fee",
            "charging_price_per_minute",
            "idle_price_per_minute",
        ):
            invalid_rules.extend(
                {"currency": "EUR", key: value}
                for value in ("-0.1", "NaN", "Infinity", "1e309", "invalid", True, 0.5)
            )
        for key in ("parking_grace_minutes", "idle_grace_minutes"):
            invalid_rules.extend(
                {key: value}
                for value in (-1, float("nan"), float("inf"), True, "2", 10**1000)
            )
        for value in invalid_rules:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    StopCostOverride.from_config(value)
        invalid_settings = [
            [],
            {},
            {"unknown": True},
            {**settings.as_config(), "favourite_ids": "stable-id"},
            {**settings.as_config(), "favourite_ids": [""]},
            {**settings.as_config(), "favourite_ids": [None]},
            {**settings.as_config(), "favourite_ids": ["stable-id", "stable-id"]},
            {**settings.as_config(), "overrides": []},
            {**settings.as_config(), "overrides": {"": rule.as_config()}},
            {**settings.as_config(), "extra_stay_minutes": -1},
        ]
        for value in invalid_settings:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    StopCostSettings.from_config(value)
