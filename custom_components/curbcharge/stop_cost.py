"""Opt-in, user-specific stop costs, separate from provider prices and ranking."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from math import isfinite
from typing import Any

from homeassistant.helpers import config_validation as cv
from voluptuous import Invalid

from .models import ChargingStation, TariffStatus


def _nonnegative_number(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("Durations must be finite non-negative numbers")
    try:
        number = float(value)
    except OverflowError as err:
        raise ValueError("Duration is too large") from err
    if not isfinite(number) or number < 0:
        raise ValueError("Durations must be finite non-negative numbers")
    return number


def _money(value: object) -> Decimal | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ValueError("Amounts must be decimal strings")
    try:
        amount = Decimal(value)
    except InvalidOperation as err:
        raise ValueError("Invalid decimal amount") from err
    if not amount.is_finite() or amount < 0 or not isfinite(float(amount)):
        raise ValueError("Amounts must be finite and non-negative")
    return amount


def _currency(value: object) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ValueError("Currency must be a supported currency code")
    try:
        return str(cv.currency(value.strip().upper()))
    except Invalid as err:
        raise ValueError("Currency must be a supported currency code") from err


@dataclass(frozen=True, slots=True)
class StopCostOverride:
    """Gross prices for one stable favorite; None never means free."""

    currency: str | None = None
    energy_price_per_kwh: Decimal | None = None
    session_fee: Decimal | None = None
    charging_price_per_minute: Decimal | None = None
    parking_type: str = "unknown"
    parking_price: Decimal | None = None
    parking_grace_minutes: float = 0
    idle_price_per_minute: Decimal | None = None
    idle_grace_minutes: float = 0

    @classmethod
    def from_config(cls, value: object) -> StopCostOverride:
        """Validate a saved rule or Options Flow input."""
        if not isinstance(value, Mapping) or value.keys() - cls().as_config().keys():
            raise ValueError("Invalid stop-cost override fields")
        rule = cls(
            currency=_currency(value.get("currency")),
            energy_price_per_kwh=_money(value.get("energy_price_per_kwh")),
            session_fee=_money(value.get("session_fee")),
            charging_price_per_minute=_money(value.get("charging_price_per_minute")),
            parking_type=value.get("parking_type", "unknown"),
            parking_price=_money(value.get("parking_price")),
            parking_grace_minutes=_nonnegative_number(
                value.get("parking_grace_minutes", 0)
            ),
            idle_price_per_minute=_money(value.get("idle_price_per_minute")),
            idle_grace_minutes=_nonnegative_number(value.get("idle_grace_minutes", 0)),
        )
        if rule.parking_type not in ("unknown", "free", "flat", "per_hour"):
            raise ValueError("Invalid parking rule")
        if (rule.parking_type in ("flat", "per_hour")) != (
            rule.parking_price is not None
        ):
            raise ValueError("A paid parking rule requires its price")
        if rule.parking_grace_minutes and rule.parking_type != "per_hour":
            raise ValueError("Parking grace requires an hourly parking rule")
        if rule.idle_grace_minutes and rule.idle_price_per_minute is None:
            raise ValueError("Idle grace requires an idle rate")
        if rule.currency is None and (
            rule.parking_type != "unknown"
            or any(
                price is not None
                for price in (
                    rule.energy_price_per_kwh,
                    rule.session_fee,
                    rule.charging_price_per_minute,
                    rule.idle_price_per_minute,
                )
            )
        ):
            raise ValueError("Overrides require an explicit currency")
        return rule

    def as_config(self) -> dict[str, Any]:
        """Return JSON-safe amounts without losing decimal precision."""
        return {
            "currency": self.currency,
            "energy_price_per_kwh": (
                str(self.energy_price_per_kwh)
                if self.energy_price_per_kwh is not None
                else None
            ),
            "session_fee": str(self.session_fee)
            if self.session_fee is not None
            else None,
            "charging_price_per_minute": (
                str(self.charging_price_per_minute)
                if self.charging_price_per_minute is not None
                else None
            ),
            "parking_type": self.parking_type,
            "parking_price": (
                str(self.parking_price) if self.parking_price is not None else None
            ),
            "parking_grace_minutes": self.parking_grace_minutes,
            "idle_price_per_minute": (
                str(self.idle_price_per_minute)
                if self.idle_price_per_minute is not None
                else None
            ),
            "idle_grace_minutes": self.idle_grace_minutes,
        }


@dataclass(frozen=True, slots=True)
class StopCostSettings:
    """Selected provider-local favorite IDs and shared stay assumptions."""

    favourite_ids: tuple[str, ...] = ()
    extra_stay_minutes: float = 0
    overrides: Mapping[str, StopCostOverride] = field(default_factory=dict)

    @classmethod
    def from_config(cls, value: object | None) -> StopCostSettings:
        """Missing options leave the feature disabled without migration."""
        if value is None:
            return cls()
        if not isinstance(value, Mapping) or set(value) != {
            "favourite_ids",
            "extra_stay_minutes",
            "overrides",
        }:
            raise ValueError("Invalid stop-cost settings")
        ids = value["favourite_ids"]
        overrides = value["overrides"]
        if (
            not isinstance(ids, list)
            or any(not isinstance(item, str) or not item.strip() for item in ids)
            or len(set(ids)) != len(ids)
            or not isinstance(overrides, Mapping)
            or any(not isinstance(key, str) or not key.strip() for key in overrides)
        ):
            raise ValueError("Invalid stop-cost favorite identities")
        return cls(
            favourite_ids=tuple(ids),
            extra_stay_minutes=_nonnegative_number(value["extra_stay_minutes"]),
            overrides={
                key: StopCostOverride.from_config(rule)
                for key, rule in overrides.items()
            },
        )

    def as_config(self) -> dict[str, Any]:
        """Return the config-entry representation."""
        return {
            "favourite_ids": list(self.favourite_ids),
            "extra_stay_minutes": self.extra_stay_minutes,
            "overrides": {
                key: rule.as_config() for key, rule in self.overrides.items()
            },
        }


@dataclass(frozen=True, slots=True)
class _Component:
    state: str
    amount: Decimal | None
    currency: str | None
    source: str
    reason: str | None
    override: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "amount": float(self.amount) if self.amount is not None else None,
            "currency": self.currency,
            "source": self.source,
            "reason": self.reason,
            "override": self.override,
        }


def _component(
    rate: Decimal | None,
    quantity: float | None,
    currency: str | None,
    source: str,
    reason: str = "fee_not_reported",
    override: str | None = None,
) -> _Component:
    if quantity == 0:
        return _Component(
            "not_applicable", Decimal(0), None, "assumption", "zero_quantity"
        )
    if quantity is None or not isfinite(quantity):
        reason = "invalid_vehicle_inputs"
    elif currency is None and rate is not None:
        reason = "currency_unknown"
    elif rate is not None:
        amount = rate * Decimal(str(quantity))
        if isfinite(float(amount)):
            return _Component("known", amount, currency, source, None, override)
        reason = "amount_out_of_range"
    return _Component("unknown", None, currency, source, reason, override)


def estimate_stop_cost(
    station: ChargingStation | None,
    rule: StopCostOverride,
    energy_kwh: float | None,
    charging_minutes: float | None,
    extra_stay_minutes: float,
) -> dict[str, Any]:
    """Estimate one stop without changing the normalized tariff."""
    tariff = station.tariff if station is not None and not station.is_stale else None
    tariff_available = (
        tariff is not None
        and tariff.effective_status is TariffStatus.AVAILABLE
        and station is not None
        and station.tariff_status in (None, TariffStatus.AVAILABLE)
    )
    try:
        provider_currency = _currency(tariff.currency) if tariff is not None else None
    except ValueError:
        provider_currency = None

    def charging_component(
        override_key: str, provider_key: str, quantity: float | None
    ) -> _Component:
        override_rate: Decimal | None = getattr(rule, override_key)
        if override_rate is not None:
            return _component(
                override_rate,
                quantity,
                rule.currency,
                "user_override",
                override=override_key,
            )
        rate: Decimal | None = (
            getattr(tariff, provider_key) if tariff_available else None
        )
        reason = "fee_not_reported"
        if rate is not None and (
            not rate.is_finite() or rate < 0 or not isfinite(float(rate))
        ):
            rate = None
            reason = "invalid_provider_rate"
        if (
            provider_key == "price_per_minute"
            and rate not in (None, Decimal(0))
            and tariff is not None
            and not tariff.charging_time_price_verified
        ):
            rate = None
            reason = "unverified_time_rate"
        return _component(rate, quantity, provider_currency, "provider", reason)

    parking_minutes = (
        charging_minutes + extra_stay_minutes if charging_minutes is not None else None
    )
    parking_rate = rule.parking_price
    parking_quantity = parking_minutes
    if rule.parking_type == "free":
        parking_rate = Decimal(0)
        parking_quantity = 1
    elif rule.parking_type == "flat":
        parking_quantity = (
            float(parking_minutes > 0) if parking_minutes is not None else None
        )
    elif rule.parking_type == "per_hour" and parking_minutes is not None:
        parking_quantity = max(0, parking_minutes - rule.parking_grace_minutes) / 60
    components = {
        "energy": charging_component(
            "energy_price_per_kwh", "price_per_kwh", energy_kwh
        ),
        "session": charging_component(
            "session_fee",
            "session_fee",
            float(energy_kwh > 0) if energy_kwh is not None else None,
        ),
        "charging_time": charging_component(
            "charging_price_per_minute", "price_per_minute", charging_minutes
        ),
        "parking": _component(
            parking_rate,
            parking_quantity,
            rule.currency,
            "unknown" if rule.parking_type == "unknown" else "user_override",
            override="parking" if rule.parking_type != "unknown" else None,
        ),
        "idle": _component(
            rule.idle_price_per_minute,
            max(0, extra_stay_minutes - rule.idle_grace_minutes),
            rule.currency,
            "user_override" if rule.idle_price_per_minute is not None else "unknown",
            override="idle_price_per_minute"
            if rule.idle_price_per_minute is not None
            else None,
        ),
    }
    currencies = {
        component.currency
        for component in components.values()
        if component.currency is not None and component.state == "known"
    }
    if not currencies:
        currencies = {value for value in (rule.currency, provider_currency) if value}
    currency = next(iter(currencies)) if len(currencies) == 1 else None
    unknown = [
        key for key, component in components.items() if component.state == "unknown"
    ]
    reason = (
        "station_unavailable"
        if station is None or station.is_stale
        else "invalid_vehicle_inputs"
        if energy_kwh is None or charging_minutes is None
        else "unknown_components"
        if unknown
        else "mixed_currencies"
        if len(currencies) > 1
        else "currency_unknown"
        if currency is None
        else None
    )
    total = (
        sum(
            (component.amount or Decimal(0) for component in components.values()),
            Decimal(0),
        )
        if reason is None
        else None
    )
    if total is not None and not isfinite(float(total)):
        total = None
        reason = "amount_out_of_range"
    return {
        "status": "complete" if reason is None else "incomplete",
        "reason": reason,
        "total": float(total) if total is not None else None,
        "currency": currency,
        "components": {
            key: component.as_dict() for key, component in components.items()
        },
        "unknown_components": unknown,
        "overrides": rule.as_config(),
        "provider_tariff_source": tariff.source if tariff is not None else None,
    }
