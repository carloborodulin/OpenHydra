"""Pydantic models for CDE API responses.

The CDE API mixes strict records (agencies) with loosely-keyed chart payloads
(series names and demographic labels vary per request), so the chart models keep
``extra="allow"`` and expose the stable parts (``rates``/``actuals`` time series
and ``cde_properties``) as typed fields.
"""

from __future__ import annotations

from typing import Any

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator

# series name -> period (MM-YYYY or YYYY) -> value
TimeSeries = dict[str, dict[str, float | None]]


class CdeProperties(BaseModel):
    model_config = ConfigDict(extra="allow")

    # The API returns these either as a string or as a {source: date} dict
    # (e.g. {"UCR": "05/2026"}), so keep them untyped.
    max_data_date: Any = None
    last_refresh_date: Any = None


class Agency(BaseModel):
    """A reporting agency (ORI), as returned by /agency/byStateAbbr."""

    model_config = ConfigDict(extra="allow")

    ori: str
    agency_name: str
    agency_type_name: str | None = None
    counties: str | None = None
    state_abbr: str | None = None
    state_name: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    is_nibrs: bool | None = None
    nibrs_start_date: str | None = None


AgenciesByCounty = dict[str, list[Agency]]


class _Envelope(BaseModel):
    model_config = ConfigDict(extra="allow")

    populations: dict[str, Any] = Field(default_factory=dict)
    tooltips: dict[str, Any] = Field(default_factory=dict)
    cde_properties: CdeProperties | None = None

    @field_validator("populations", "tooltips", mode="before")
    @classmethod
    def _null_to_empty(cls, value: Any) -> Any:
        # Some responses (e.g. /pe) send these as null rather than {}.
        return {} if value is None else value


class Offenses(BaseModel):
    model_config = ConfigDict(extra="allow")

    rates: TimeSeries = Field(default_factory=dict)
    actuals: TimeSeries = Field(default_factory=dict)

    @field_validator("rates", "actuals", mode="before")
    @classmethod
    def _series_null_to_empty(cls, value: Any) -> Any:
        # Sparse areas (e.g. an agency with no reported data) send rates/actuals
        # as null rather than {}; coerce so validation still passes.
        return {} if value is None else value


class SummarizedResponse(_Envelope):
    """/summarized/* — monthly offense & clearance series under ``offenses``."""

    offenses: Offenses


class ChartResponse(_Envelope):
    """Shared shape for /arrest?type=counts and /pe (top-level rates/actuals)."""

    rates: TimeSeries = Field(default_factory=dict)
    actuals: TimeSeries = Field(default_factory=dict)

    @field_validator("rates", "actuals", mode="before")
    @classmethod
    def _series_null_to_empty(cls, value: Any) -> Any:
        return {} if value is None else value


class ArrestTotalsResponse(_Envelope):
    """/arrest?type=totals — demographic breakdowns as extra fields.

    Each breakdown (e.g. ``"Arrestee Sex"``) maps a label to a count; access them
    uniformly via :attr:`breakdowns`.
    """

    @property
    def breakdowns(self) -> dict[str, Any]:
        extra = self.__pydantic_extra__ or {}
        return {key: value for key, value in extra.items() if isinstance(value, dict)}


class HateCrimeResponse(BaseModel):
    """/hate-crime/* (type=totals, and the state/agency variants).

    Two sections of dimensional breakdowns: ``bias_section`` (offense_type,
    location_type, offender_race, offender_ethnicity, judicial_district; the
    FBI removed victim_type in 2026-11) and ``incident_section`` (bias,
    bias_category). Each
    dimension maps a label to a count; access them merged — one entry per
    dimension — via :attr:`breakdowns`, the same shape as
    :attr:`ArrestTotalsResponse.breakdowns`.

    (The ``type=counts`` variant returns the top-level rates/actuals shape and is
    parsed with :class:`ChartResponse` instead.)
    """

    model_config = ConfigDict(extra="allow")

    bias_section: dict[str, Any] = Field(default_factory=dict)
    incident_section: dict[str, Any] = Field(default_factory=dict)

    @field_validator("bias_section", "incident_section", mode="before")
    @classmethod
    def _null_to_empty(cls, value: Any) -> Any:
        return {} if value is None else value

    @property
    def breakdowns(self) -> dict[str, Any]:
        merged: dict[str, Any] = {}
        for section in (self.bias_section, self.incident_section):
            for dimension, mapping in section.items():
                if isinstance(mapping, dict):
                    merged[dimension] = mapping
        return merged


class _VictimOffenderBreakdowns(BaseModel):
    """Shared totals shape for SHR + NIBRS: ``victim``, ``offense``, and
    ``offender`` sections, each a set of ``{label: count}`` dimensions. Exposed
    via :attr:`breakdowns` as ``{"<section>_<dimension>": {label: count}}`` (e.g.
    ``victim_age``, ``offender_race``, ``offense_weapons``) so victim/offender
    dimensions of the same name don't collide.

    (The ``type=counts`` variant returns the rates/actuals shape — parse it with
    :class:`ChartResponse` / :class:`SummarizedResponse`.)
    """

    model_config = ConfigDict(extra="allow")

    victim: dict[str, Any] = Field(default_factory=dict)
    offense: dict[str, Any] = Field(default_factory=dict)
    offender: dict[str, Any] = Field(default_factory=dict)

    @field_validator("victim", "offense", "offender", mode="before")
    @classmethod
    def _null_to_empty(cls, value: Any) -> Any:
        return {} if value is None else value

    @property
    def breakdowns(self) -> dict[str, Any]:
        merged: dict[str, Any] = {}
        for name, section in (
            ("victim", self.victim),
            ("offense", self.offense),
            ("offender", self.offender),
        ):
            if not isinstance(section, dict):
                continue
            for dimension, mapping in section.items():
                if isinstance(mapping, dict):
                    merged[f"{name}_{dimension}"] = mapping
        return merged


class ShrResponse(_VictimOffenderBreakdowns):
    """/shr/* type=totals — Supplementary Homicide Report breakdowns (victim &
    offender: age/sex/race/ethnicity; offense: weapons/circumstance/relationship)."""


class NibrsResponse(_VictimOffenderBreakdowns):
    """/nibrs/* type=totals — incident-based breakdowns. Same victim/offense/
    offender sections as SHR, with extra dimensions (victim location &
    relationship, offense related_offenses)."""


class LesdcResponse(BaseModel):
    """/lesdc?chartType=&year= — one chart's data for a year (national only).

    The API wraps it as a single-element list whose one (chart-specific) key maps
    to ``{"S": ..., "AS": ...}`` — Suicide and Attempted-Suicide sections. This
    model normalizes to :attr:`sections`. Section values are chart-shaped (a
    ``{label: count}`` map, or a list of ``{count, description}`` records, or a
    totals record), so flatten them in the warehouse normalizer.
    """

    sections: dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def from_payload(cls, payload: Any) -> LesdcResponse:
        sections: dict[str, Any] = {}
        if isinstance(payload, list) and payload and isinstance(payload[0], dict):
            for value in payload[0].values():
                if isinstance(value, dict):
                    sections = value
                    break
        return cls(sections=sections)


# The four question groups of /uof: the FBI name -> (category, kind of value).
# The categories are the quest keys of the former /uof/questions route, so the
# stored data keeps its categories. A percent is a share of the reported
# incidents. A rank orders the answers: 1 is the most frequent answer.
UOF_QUESTION_GROUPS: dict[str, tuple[str, str]] = {
    "Incident - Reason(s) for Report": ("report", "percent"),
    "Incident - Reason for Initial Contact": ("contact", "percent"),
    "Subject - Force Applied": ("force", "rank"),
    "Subject - Method of Subject Resistance": ("means", "rank"),
}


class UofParticipation(BaseModel):
    """One year of Use-of-Force participation.

    /uof gives ``par_agencies``, ``total_agencies`` and ``percent_agencies``.
    ``percent_agencies`` is the FBI participation figure: the share of sworn
    officers that the participating agencies employ. It is not a share of
    agencies (2022: 75%, while 10,447 of 18,514 agencies is 56.4%)."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    data_year: int | None = None
    participating_agencies: float | None = Field(
        default=None, validation_alias=AliasChoices("participating_agencies", "par_agencies")
    )
    total_agencies: float | None = None
    participation_percent: float | None = Field(
        default=None, validation_alias=AliasChoices("participation_percent", "percent_agencies")
    )


class UofQuestionItem(BaseModel):
    """One answer of a Use-of-Force question group.

    ``quest`` is the category (report / contact / force / means), ``item`` the
    label of the answer and ``value`` a percent or a rank (see
    ``UOF_QUESTION_GROUPS``)."""

    model_config = ConfigDict(extra="allow")

    quest: str | None = None
    item: str | None = None
    value: Any = None


class UofValues(BaseModel):
    """The values of one kind in a question group: answer label -> value."""

    model_config = ConfigDict(extra="allow")

    data: dict[str, Any] = Field(default_factory=dict)

    @field_validator("data", mode="before")
    @classmethod
    def _null_is_empty(cls, v: Any) -> Any:
        return v if v is not None else {}


class UofQuestionGroup(BaseModel):
    """One question group of /uof. The FBI fills one kind of value; the others are null."""

    model_config = ConfigDict(extra="allow")

    rank: UofValues | None = None
    counts: UofValues | None = None
    percent: UofValues | None = None


class UofSummary(BaseModel):
    """One year of the Use-of-Force collection for one location (/uof).

    ``location=US`` gives the national figures. A known question group must hold
    its expected kind of value. If the FBI changes the kind, validation fails, so
    the extract keeps its last good data and the contract check reports it."""

    model_config = ConfigDict(extra="allow")

    year: int | None = None
    participation: UofParticipation | None = None
    questions: dict[str, UofQuestionGroup] = Field(default_factory=dict)

    @field_validator("questions", mode="before")
    @classmethod
    def _null_is_empty(cls, v: Any) -> Any:
        return v if v is not None else {}

    @model_validator(mode="after")
    def _check_kinds(self) -> UofSummary:
        for name, (_, kind) in UOF_QUESTION_GROUPS.items():
            group = self.questions.get(name)
            if group is not None and getattr(group, kind) is None:
                raise ValueError(f"{name}: the FBI gives no {kind} values")
        return self

    @classmethod
    def from_payload(cls, payload: Any, *, year: int) -> UofSummary:
        """Parse a /uof payload. The API answers null for an unknown location."""
        body = dict(payload) if isinstance(payload, dict) else {}
        part = body.get("participation")
        if isinstance(part, dict):
            body["participation"] = {**part, "data_year": year}
        return cls.model_validate({**body, "year": year})

    def question_items(self) -> list[UofQuestionItem]:
        """The answers of the known question groups, one item for each answer."""
        items: list[UofQuestionItem] = []
        for name, (quest, kind) in UOF_QUESTION_GROUPS.items():
            group = self.questions.get(name)
            values = getattr(group, kind) if group is not None else None
            if values is None:
                continue
            items.extend(
                UofQuestionItem(quest=quest, item=label, value=value)
                for label, value in values.data.items()
            )
        return items


_NIBRS_EST_BOUNDS = ("lower_bound", "upper_bound")


class NibrsEstimationResponse(BaseModel):
    """/nibrs-estimation/* — modeled (estimated) counts with confidence intervals.

    Wrapped as a single-element list of ``{data: {section: {dimension: [records]}}}``
    (sections: Arrest, Incident, Offense, Victim). Each record has one bucket key
    (the label) plus ``lower_bound``/``upper_bound``. :attr:`breakdowns` flattens
    to ``{"<section>_<dimension>": {label: estimate}}`` (dropping the bounds), the
    same shape the other breakdown groups use.
    """

    model_config = ConfigDict(extra="allow")

    data: dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def from_payload(cls, payload: Any) -> NibrsEstimationResponse:
        record = payload[0] if isinstance(payload, list) and payload else (payload or {})
        data = record.get("data") if isinstance(record, dict) else None
        return cls(data=data if isinstance(data, dict) else {})

    @property
    def breakdowns(self) -> dict[str, Any]:
        merged: dict[str, Any] = {}
        for section, dims in self.data.items():
            if not isinstance(dims, dict):
                continue
            for dimension, records in dims.items():
                if not isinstance(records, list):
                    continue
                mapping: dict[str, float] = {}
                for rec in records:
                    if not isinstance(rec, dict):
                        continue
                    for key, val in rec.items():
                        if key in ("lower_bound", "upper_bound"):
                            continue
                        if isinstance(val, (int, float)) and not isinstance(val, bool):
                            mapping[str(key)] = float(val)
                if mapping:
                    merged[f"{section}_{dimension}"] = mapping
        return merged

    @property
    def bounds(self) -> dict[str, dict[str, tuple[float | None, float | None]]]:
        """``{"<section>_<dimension>": {label: (lower_bound, upper_bound)}}``.

        The FBI publishes each estimate with an interval. Keep it: a ranking of
        estimates means little without it.
        """
        out: dict[str, dict[str, tuple[float | None, float | None]]] = {}
        for section, dims in self.data.items():
            if not isinstance(dims, dict):
                continue
            for dimension, records in dims.items():
                if not isinstance(records, list):
                    continue
                mapping: dict[str, tuple[float | None, float | None]] = {}
                for rec in records:
                    if not isinstance(rec, dict):
                        continue
                    lo, hi = rec.get("lower_bound"), rec.get("upper_bound")
                    for key in rec:
                        if key not in _NIBRS_EST_BOUNDS:
                            mapping[str(key)] = (
                                float(lo) if isinstance(lo, int | float) else None,
                                float(hi) if isinstance(hi, int | float) else None,
                            )
                out[f"{section}_{dimension}"] = mapping
        return out


class PropertyResponse(BaseModel):
    """/supplemental/* type=totals — expanded property (stolen/recovered values
    and offense analysis).

    Sections ``offense_analysis`` (location/monetary counts & average values) and
    ``stolen_and_recovered`` (stolen_value, recovered_value). Each sub-dimension
    maps a label to a value; some are null for a given offense. Dimension names
    are unique across the two sections, so :attr:`breakdowns` keys on the
    dimension directly (e.g. ``stolen_value``, ``location_counts``).
    """

    model_config = ConfigDict(extra="allow")

    offense_analysis: dict[str, Any] = Field(default_factory=dict)
    stolen_and_recovered: dict[str, Any] = Field(default_factory=dict)

    @field_validator("offense_analysis", "stolen_and_recovered", mode="before")
    @classmethod
    def _null_to_empty(cls, value: Any) -> Any:
        return {} if value is None else value

    @property
    def breakdowns(self) -> dict[str, Any]:
        merged: dict[str, Any] = {}
        for section in (self.offense_analysis, self.stolen_and_recovered):
            if not isinstance(section, dict):
                continue
            for dimension, mapping in section.items():
                if isinstance(mapping, dict):
                    merged[dimension] = mapping
        return merged
