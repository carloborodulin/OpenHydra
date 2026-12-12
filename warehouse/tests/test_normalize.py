from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any

import polars as pl
import pytest
from cdeclient.models import (
    Agency,
    ArrestTotalsResponse,
    ChartResponse,
    HateCrimeResponse,
    LesdcResponse,
    NibrsEstimationResponse,
    NibrsResponse,
    PropertyResponse,
    ShrResponse,
    SummarizedResponse,
    UofSummary,
)
from pydantic import TypeAdapter

from openhydra_etl import normalize


def test_summarized_to_frame(sample: Callable[[str], Any]) -> None:
    resp = SummarizedResponse.model_validate(sample("summarized_national_homicide"))
    df = normalize.summarized_to_frame(resp, level="national", area="US", offense="homicide")
    assert df.columns == list(normalize.SUMMARIZED_SCHEMA)
    assert df.height > 0
    assert df.schema["period"] == pl.Date
    assert set(df["series"].unique()) >= {"offenses", "clearances"}


def test_summarized_state_drops_national_benchmark(sample: Callable[[str], Any]) -> None:
    # A state query also returns a "United States ..." benchmark series; it must
    # be dropped so it doesn't collide with the state's own series and inflate
    # the rate via the mart's max() pivot.
    resp = SummarizedResponse.model_validate(sample("summarized_state_NY_violent"))
    df = normalize.summarized_to_frame(resp, level="state", area="NY", offense="violent-crime")
    # Exactly one row per (series, measure, period) — no benchmark duplicates.
    dup = df.group_by(["series", "measure", "period"]).len().filter(pl.col("len") > 1)
    assert dup.height == 0
    assert set(df["measure"].unique()) == {"rate", "actual"}
    assert df["period"].min() >= date(2000, 1, 1)


def test_agencies_to_frame(sample: Callable[[str], Any]) -> None:
    by_county = TypeAdapter(dict[str, list[Agency]]).validate_python(sample("agency_by_state_NY"))
    df = normalize.agencies_to_frame(by_county)
    assert df.columns == list(normalize.AGENCIES_SCHEMA)
    assert df.height > 100  # NY has 537 agencies
    assert df["ori"].null_count() == 0
    assert df.schema["latitude"] == pl.Float64


def test_arrests_to_frame(sample: Callable[[str], Any]) -> None:
    resp = ArrestTotalsResponse.model_validate(sample("arrest_national_all_totals"))
    df = normalize.arrests_to_frame(
        resp, level="national", area="US", code="all", window_from="01-2020", window_to="12-2022"
    )
    assert df.columns == list(normalize.ARRESTS_SCHEMA)
    assert df.height > 0
    assert "Arrestee Sex" in set(df["category"].unique())
    # The canonical slug of code "all" is "all", never an aggregate like violent-crime.
    assert set(df["offense"].unique()) == {"all"}
    assert set(df["arrest_code"].unique()) == {"all"}
    assert set(df["window_from"].unique()) == {"01-2020"}


def test_hate_crime_to_frame(sample: Callable[[str], Any]) -> None:
    resp = HateCrimeResponse.model_validate(sample("hate_crime_national_totals"))
    df = normalize.hate_crime_to_frame(resp, level="national", area="US")
    assert df.columns == list(normalize.HATE_CRIME_SCHEMA)
    assert df.height > 0
    cats = set(df["category"].unique())
    assert "bias_category" in cats  # from incident_section
    assert "offender_race" in cats  # from bias_section
    assert df["value"].null_count() == 0


def test_shr_to_frame(sample: Callable[[str], Any]) -> None:
    resp = ShrResponse.model_validate(sample("shr_national_totals"))
    df = normalize.shr_to_frame(resp, level="national", area="US")
    assert df.columns == list(normalize.SHR_SCHEMA)
    assert df.height > 0
    cats = set(df["category"].unique())
    # composite section_dimension categories disambiguate victim vs offender
    assert {"victim_age", "offender_age", "offense_weapons"} <= cats
    assert df["value"].null_count() == 0


def test_property_to_frame(sample: Callable[[str], Any]) -> None:
    resp = PropertyResponse.model_validate(sample("supplemental_national_NB_totals"))
    df = normalize.property_to_frame(resp, level="national", area="US", offense="NB", year=2023)
    assert df.columns == list(normalize.PROPERTY_SCHEMA)
    assert set(df["year"].unique()) == {2023}
    assert df.height > 0
    assert set(df["offense"].unique()) == {"NB"}
    assert {"stolen_value", "recovered_value"} <= set(df["category"].unique())


def test_nibrs_to_frame(sample: Callable[[str], Any]) -> None:
    resp = NibrsResponse.model_validate(sample("nibrs_national_13A_totals"))
    df = normalize.nibrs_to_frame(resp, level="national", area="US", offense="13A")
    assert df.columns == list(normalize.NIBRS_SCHEMA)
    assert df.height > 0
    assert set(df["offense"].unique()) == {"13A"}
    assert {"victim_location", "offense_weapons"} <= set(df["category"].unique())


def test_lesdc_to_frame_mapping_shape(sample: Callable[[str], Any]) -> None:
    # manner: section value is a list of one {label: count} map.
    resp = LesdcResponse.from_payload(sample("lesdc_manner_2022"))
    df = normalize.lesdc_to_frame(resp, year=2022, chart_type="manner")
    assert df.columns == list(normalize.LESDC_SCHEMA)
    assert df.height > 0
    assert set(df["section"].unique()) <= {"S", "AS"}
    assert "Firearm" in set(df["label"])


def test_lesdc_to_frame_record_shape(sample: Callable[[str], Any]) -> None:
    # demographics: list of {count, description} records — labels are descriptions.
    resp = LesdcResponse.from_payload(sample("lesdc_demographics_2022"))
    df = normalize.lesdc_to_frame(resp, year=2022, chart_type="demographics")
    assert df.height > 0
    assert "Female" in set(df["label"])


def test_uof_participation_to_frame(sample: Callable[[str], Any]) -> None:
    summary = UofSummary.from_payload(sample("uof_US_2022"), year=2022)
    assert summary.participation is not None
    df = normalize.uof_participation_to_frame([summary.participation])
    assert df.columns == list(normalize.UOF_PARTICIPATION_SCHEMA)
    assert df.row(0) == (2022, 10447.0, 18514.0, 75.0)


def test_uof_questions_to_frame(sample: Callable[[str], Any]) -> None:
    summary = UofSummary.from_payload(sample("uof_US_2022"), year=2022)
    df = normalize.uof_questions_to_frame(summary.question_items(), year=2022)
    assert df.columns == list(normalize.UOF_QUESTIONS_SCHEMA)
    assert set(df["category"].unique()) == {"report", "force", "contact", "means"}
    assert df["value"].null_count() == 0
    # Report and contact hold percents; force and means hold FBI ranks.
    report = df.filter(pl.col("category") == "report")
    assert report["value"].sum() == pytest.approx(100.6)
    force = df.filter(pl.col("category") == "force")
    assert sorted(force["value"]) == [1.0, 2.0, 3.0, 3.0, 5.0]


def test_nibrs_estimation_to_frame(sample: Callable[[str], Any]) -> None:
    resp = NibrsEstimationResponse.from_payload(sample("nibrs_estimation_national_55_2022"))
    df = normalize.nibrs_estimation_to_frame(resp, level="national", area="US", offense="55")
    assert df.columns == list(normalize.NIBRS_ESTIMATION_SCHEMA)
    assert df.height > 0
    assert set(df["offense"].unique()) == {"55"}
    cats = set(df["category"].unique())
    assert {"Victim_Victim race", "Offense_Location type"} <= cats
    assert df["value"].null_count() == 0
    # The FBI interval is kept, and it contains the estimate.
    white = df.filter((pl.col("category") == "Victim_Victim race") & (pl.col("label") == "White"))
    assert white.select("value", "lower", "upper").row(0) == pytest.approx(
        (530626.0, 454835.466181853, 606417.241813674)
    )
    assert df.filter(~pl.col("value").is_between(pl.col("lower"), pl.col("upper"))).height == 0


def test_pe_to_frame(sample: Callable[[str], Any]) -> None:
    resp = ChartResponse.model_validate(sample("pe_national"))
    df = normalize.pe_to_frame(resp, level="national", area="US")
    assert df.columns == list(normalize.PE_SCHEMA)
    assert df.height > 0
    assert set(df["section"].unique()) <= {"rate", "actual"}
    assert df.schema["year"] == pl.Int32
