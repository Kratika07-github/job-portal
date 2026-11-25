"""
Ziventra business settings for Agent 3 (Offshore Feasibility).

These are DEFAULTS until sales confirms them (Phase 3.2 questions):
  1. Does Ziventra have a US / UK entity?           -> has_us_entity / has_uk_entity
  2. Which engagement models are accepted?          -> accepted_engagements / rejected_engagements
  3. How much timezone overlap can be given?        -> max_overlap_hours (note only for now)
  4. Is hybrid or travel acceptable?                -> travel_ok
  5. Minimum rate?                                  -> min_hourly_usd (note only for now)
  6. Target countries?                              -> target_countries (note only for now)

Change values here (or pass a Business(...) to assess()); nothing else needs to change.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Business:
    has_us_entity: bool = False
    has_uk_entity: bool = False
    # engagement types Ziventra can deliver as a vendor
    accepted_engagements: frozenset[str] = field(default_factory=lambda: frozenset({"contract", "contract_to_hire", "freelance"}))
    # engagement types Ziventra never takes
    rejected_engagements: frozenset[str] = field(default_factory=lambda: frozenset({"internship"}))
    # anything else (permanent, part_time, unknown) stays "unknown" with a question for the company
    travel_ok: bool = False
    max_overlap_hours: int = 4
    min_hourly_usd: float | None = None
    target_countries: tuple[str, ...] = ("US", "UK", "CA", "AU", "EU")
    # our delivery country: "only:<this>" in a JD is a yes, not a no
    delivery_countries: tuple[str, ...] = ("india", "in")


DEFAULT = Business()
