from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
import respx
from httpx import Response

from cdeclient.client import CdeClient
from cdeclient.constants import (
    ARREST_OFFENSE_CODES,
    ARREST_OFFENSES,
    ARREST_ROLLUPS,
    Offense,
    arrest_code,
    arrest_components,
)
from cdeclient.errors import CdeDecodeError

BASE = "https://api.test/crime/fbi/cde"
UOF_CATEGORIES = ("report", "contact", "force", "means")


def _client() -> CdeClient:
    # Zero-wait, no-op sleep so retry tests run instantly.
    return CdeClient(
        api_key="test-key",
        base_url=BASE,
        base_wait=0,
        max_wait=0,
        sleep=lambda _: None,
    )


@respx.mock
def test_agencies_builds_url_and_injects_key(sample: Callable[[str], Any]) -> None:
    route = respx.get(f"{BASE}/agency/byStateAbbr/NY").mock(
        return_value=Response(200, json=sample("agency_by_state_NY"))
    )
    with _client() as c:
        out = c.agencies_by_state("ny")  # lower-case → upper-cased in the path

    assert route.called
    assert route.calls.last.request.url.params["API_KEY"] == "test-key"
    counties = list(out)
    assert out[counties[0]][0].ori


@respx.mock
def test_agencies_guam_metadata_envelope_yields_empty(sample: Callable[[str], Any]) -> None:
    # Guam (GM) returns a metadata envelope ({"cde_agencies_query": {...}}) with no
    # county→agency lists; it must parse to an empty mapping, not raise.
    route = respx.get(f"{BASE}/agency/byStateAbbr/GM").mock(
        return_value=Response(200, json=sample("agency_by_state_GM"))
    )
    with _client() as c:
        out = c.agencies_by_state("GM")

    assert route.called
    assert out == {}


@respx.mock
def test_retries_on_503_then_succeeds(sample: Callable[[str], Any]) -> None:
    route = respx.get(f"{BASE}/summarized/national/homicide").mock(
        side_effect=[
            Response(503),
            Response(200, json=sample("summarized_national_homicide")),
        ]
    )
    with _client() as c:
        r = c.summarized_national("homicide", "01-2020", "12-2022")

    assert route.call_count == 2
    assert "United States Offenses" in r.offenses.rates


@respx.mock
def test_summarized_normalizes_date_range_and_offense_enum() -> None:
    route = respx.get(f"{BASE}/summarized/national/violent-crime").mock(
        return_value=Response(200, json={"offenses": {"rates": {}, "actuals": {}}})
    )
    with _client() as c:
        c.summarized_national(Offense.VIOLENT_CRIME, "2020-01", "2022-12")

    params = route.calls.last.request.url.params
    assert params["from"] == "01-2020"  # YYYY-MM normalized to MM-YYYY
    assert params["to"] == "12-2022"


@respx.mock
def test_pe_uses_canonical_path_and_year_range() -> None:
    # The canonical `/pe` path returns real data; `/pe/national` returns all-null.
    route = respx.get(f"{BASE}/pe").mock(
        return_value=Response(200, json={"rates": {}, "actuals": {}})
    )
    with _client() as c:
        c.police_employment_national("2018", "2022")

    params = route.calls.last.request.url.params
    assert params["from"] == "2018"
    assert params["to"] == "2022"


@respx.mock
def test_pe_state_uses_canonical_path() -> None:
    route = respx.get(f"{BASE}/pe/NY").mock(
        return_value=Response(200, json={"rates": {}, "actuals": {}})
    )
    with _client() as c:
        c.police_employment_state("ny", "2018", "2022")

    assert route.called


@respx.mock
def test_arrests_agency_builds_path(sample: Callable[[str], Any]) -> None:
    route = respx.get(f"{BASE}/arrest/agency/NY0303000/11").mock(
        return_value=Response(200, json=sample("arrest_state_NY_all"))
    )
    with _client() as c:
        c.arrests_agency("NY0303000", "11", from_="01-2020", to="12-2022")

    assert route.called
    params = route.calls.last.request.url.params
    assert params["type"] == "totals"
    assert params["from"] == "01-2020"


@respx.mock
def test_hate_crime_national_parses_breakdowns(sample: Callable[[str], Any]) -> None:
    route = respx.get(f"{BASE}/hate-crime/national").mock(
        return_value=Response(200, json=sample("hate_crime_national_totals"))
    )
    with _client() as c:
        r = c.hate_crime_national("01-2020", "12-2022")

    assert route.called
    assert route.calls.last.request.url.params["type"] == "totals"
    bd = r.breakdowns  # bias_section + incident_section merged: {dimension: {label: count}}
    assert "bias_category" in bd  # from incident_section
    assert "offender_race" in bd  # from bias_section
    assert bd["bias_category"]["Religion"] > 0


@respx.mock
def test_hate_crime_agency_omits_type(sample: Callable[[str], Any]) -> None:
    route = respx.get(f"{BASE}/hate-crime/agency/NY0303000").mock(
        return_value=Response(200, json=sample("hate_crime_agency"))
    )
    with _client() as c:
        r = c.hate_crime_agency("NY0303000", "01-2020", "12-2022")

    assert route.called
    assert "type" not in route.calls.last.request.url.params
    assert "bias_category" in r.breakdowns


@respx.mock
def test_shr_national_parses_sectioned_breakdowns(sample: Callable[[str], Any]) -> None:
    route = respx.get(f"{BASE}/shr/national").mock(
        return_value=Response(200, json=sample("shr_national_totals"))
    )
    with _client() as c:
        r = c.shr_national("01-2020", "12-2022")

    assert route.called
    assert route.calls.last.request.url.params["type"] == "totals"
    bd = r.breakdowns  # composite "<section>_<dimension>" keys
    assert "victim_age" in bd and "offender_age" in bd  # disambiguated
    assert bd["offense_weapons"]["Handgun"] > 0


@respx.mock
def test_property_national_parses_value_breakdowns(sample: Callable[[str], Any]) -> None:
    route = respx.get(f"{BASE}/supplemental/national/NB").mock(
        return_value=Response(200, json=sample("supplemental_national_NB_totals"))
    )
    with _client() as c:
        r = c.property_national("NB", "01-2020", "12-2022")

    assert route.called
    assert route.calls.last.request.url.params["type"] == "totals"
    bd = r.breakdowns
    assert "stolen_value" in bd and "recovered_value" in bd
    assert bd["stolen_value"]["Firearms"] > 0


@respx.mock
def test_nibrs_national_parses_sectioned_breakdowns(sample: Callable[[str], Any]) -> None:
    route = respx.get(f"{BASE}/nibrs/national/13A").mock(
        return_value=Response(200, json=sample("nibrs_national_13A_totals"))
    )
    with _client() as c:
        r = c.nibrs_national("13A", "01-2020", "12-2022")

    assert route.called
    assert route.calls.last.request.url.params["type"] == "totals"
    bd = r.breakdowns
    # NIBRS adds victim location & relationship beyond SHR's dimensions
    assert {"victim_location", "victim_relationship", "offense_weapons"} <= set(bd)


@respx.mock
def test_lesdc_extracts_S_and_AS_sections(sample: Callable[[str], Any]) -> None:
    route = respx.get(f"{BASE}/lesdc").mock(
        return_value=Response(200, json=sample("lesdc_manner_2022"))
    )
    with _client() as c:
        r = c.lesdc("manner", 2022)

    assert route.called
    params = route.calls.last.request.url.params
    assert params["chartType"] == "manner"
    assert params["year"] == "2022"
    # The single-element list wrapper is unwrapped to the S/AS sections.
    assert set(r.sections) == {"S", "AS"}


@respx.mock
def test_uof_summary_reads_national_participation_and_groups(
    sample: Callable[[str], Any],
) -> None:
    route = respx.get(f"{BASE}/uof").mock(return_value=Response(200, json=sample("uof_US_2022")))
    with _client() as c:
        s = c.uof_summary(2022)

    params = route.calls.last.request.url.params
    assert (params["year"], params["location"]) == ("2022", "US")
    p = s.participation
    assert p is not None
    assert (p.data_year, p.participating_agencies, p.total_agencies) == (2022, 10447, 18514)
    assert p.participation_percent == 75
    items = s.question_items()
    per_quest = {q: sum(1 for i in items if i.quest == q) for q in UOF_CATEGORIES}
    assert per_quest == {"report": 3, "contact": 9, "force": 5, "means": 5}
    # Force and resistance hold FBI ranks (1 is the most frequent answer).
    force = {i.item: i.value for i in items if i.quest == "force"}
    assert force["Firearm"] == 1


@respx.mock
def test_uof_summary_null_payload_is_empty() -> None:
    # The API answers null for a location it does not know.
    respx.get(f"{BASE}/uof").mock(
        return_value=Response(200, content=b"null", headers={"content-type": "application/json"})
    )
    with _client() as c:
        s = c.uof_summary(2022, location="national")

    assert s.participation is None
    assert s.question_items() == []


@respx.mock
def test_uof_summary_rejects_a_changed_kind_of_value(sample: Callable[[str], Any]) -> None:
    # A rank group that comes back with counts must not be stored as ranks.
    payload = sample("uof_US_2022")
    group = payload["questions"]["Subject - Force Applied"]
    group["counts"], group["rank"] = group["rank"], None
    respx.get(f"{BASE}/uof").mock(return_value=Response(200, json=payload))
    with _client() as c, pytest.raises(CdeDecodeError):
        c.uof_summary(2022)


@respx.mock
def test_nibrs_estimation_national_flattens_sections(sample: Callable[[str], Any]) -> None:
    route = respx.get(f"{BASE}/nibrs-estimation/national/55").mock(
        return_value=Response(200, json=sample("nibrs_estimation_national_55_2022"))
    )
    with _client() as c:
        r = c.nibrs_estimation_national("55", 2022)

    assert route.called
    assert route.calls.last.request.url.params["year"] == "2022"
    bd = r.breakdowns  # {"<section>_<dimension>": {label: estimate}}, bounds dropped
    assert "Victim_Victim race" in bd
    assert "Offense_Location type" in bd
    # confidence-bound keys must not leak into the labels
    assert "lower_bound" not in bd["Victim_Victim race"]


@respx.mock
def test_pe_agency_uses_state_and_ori_path() -> None:
    route = respx.get(f"{BASE}/pe/NY/NY0303000").mock(
        return_value=Response(200, json={"rates": {}, "actuals": {}})
    )
    with _client() as c:
        c.police_employment_agency("ny", "NY0303000", "2018", "2022")

    assert route.called
    params = route.calls.last.request.url.params
    assert params["from"] == "2018"  # yearly range, not MM-YYYY


@respx.mock
def test_summarized_tolerates_null_series_for_sparse_area() -> None:
    # An agency with no reported data returns offenses.actuals = null (not {}).
    respx.get(f"{BASE}/summarized/agency/ZZ9999999/homicide").mock(
        return_value=Response(200, json={"offenses": {"rates": None, "actuals": None}})
    )
    with _client() as c:
        r = c.summarized_agency("ZZ9999999", "homicide", "01-2020", "12-2022")
    assert r.offenses.rates == {} and r.offenses.actuals == {}


@respx.mock
def test_pe_tolerates_null_series() -> None:
    respx.get(f"{BASE}/pe/NY/NY0303000").mock(
        return_value=Response(200, json={"rates": None, "actuals": None})
    )
    with _client() as c:
        r = c.police_employment_agency("NY", "NY0303000", "2018", "2022")
    assert r.rates == {} and r.actuals == {}


def test_arrest_offense_codes_cover_all_offenses() -> None:
    # Every summarized slug is a single code or a rollup of single codes, never "all".
    assert set(ARREST_OFFENSE_CODES) | set(ARREST_ROLLUPS) == set(Offense)
    assert ARREST_OFFENSE_CODES[Offense.HOMICIDE] == "11"
    assert "all" not in ARREST_OFFENSE_CODES.values()
    for parts in ARREST_ROLLUPS.values():
        assert all(p in ARREST_OFFENSE_CODES for p in parts)


def test_arrest_offenses_taxonomy_is_complete() -> None:
    # All 48 arrest_offense codes from the API enum are mapped, each unique.
    assert len(ARREST_OFFENSES) == 48
    assert len({info.code for info in ARREST_OFFENSES.values()}) == 48
    # The single-code Part I slugs align with the summarized Offense slugs.
    assert ARREST_OFFENSES["homicide"].code == "11"
    assert ARREST_OFFENSES["drug-abuse-violations"].category == "Drug/Narcotic Offenses"


def test_arrest_code_resolves_slugs_and_codes() -> None:
    assert arrest_code("homicide") == "11"  # arrest slug (also a summarized slug)
    assert arrest_code("drug-abuse-violations") == "150"  # arrest-only slug
    assert arrest_code("150") == "150"  # raw code passes through
    assert arrest_code(None) == "all"
    assert arrest_code("") == "all"
    with pytest.raises(ValueError, match="rollup"):
        arrest_code("violent-crime")
    with pytest.raises(ValueError, match="unknown"):
        arrest_code("nonsense")


def test_arrest_components() -> None:
    assert arrest_components("homicide") == ("11",)
    assert arrest_components("all") == ("all",)
    assert arrest_components("violent-crime") == ("11", "20", "30", "50")
    assert arrest_components("property-crime") == ("60", "70", "90", "110")
