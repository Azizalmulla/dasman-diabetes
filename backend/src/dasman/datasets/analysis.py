from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pandas as pd

from dasman.datasets.profiler import _read_dataframe, _round_float

ALLOWED_ANALYSIS_TYPES = {
    "descriptive",
    "correlation",
    "group_comparison",
    "missingness",
    "outliers",
    "chart",
    "auto_suggest",
}
MAX_ANALYSIS_COLUMNS = 20
MAX_ANALYSIS_ROWS = 100_000
MAX_ANALYSIS_CELLS = 2_000_000
SCATTER_GRID_BINS = 10
MAX_GROUPS = 20


class DatasetAnalysisError(ValueError):
    pass


def run_dataset_analysis(
    path: Path,
    *,
    question: str,
    analysis_type: str | None,
    selected_variables: list[str] | None = None,
    profile: dict[str, Any] | None = None,
) -> dict[str, Any]:
    requested_type = analysis_type or "auto_suggest"
    if requested_type not in ALLOWED_ANALYSIS_TYPES:
        raise DatasetAnalysisError("Unsupported analysis type")

    _validate_sync_limits(profile)
    dataframe = _read_dataframe(path)
    dataframe.columns = [str(column) for column in dataframe.columns]
    _validate_sync_limits({"row_count": len(dataframe), "column_count": len(dataframe.columns)})
    variables = _validate_variables(dataframe, selected_variables or [], profile=profile)
    resolved_type = _resolve_analysis_type(
        requested_type=requested_type,
        question=question,
        variables=variables,
        dataframe=dataframe,
    )

    result: dict[str, Any] = {
        "analysis_type": resolved_type,
        "question": question,
        "selected_variables": variables,
        "row_count": int(len(dataframe)),
        "column_count": int(len(dataframe.columns)),
        "computed_by": "python_pandas_whitelisted_analysis",
        "raw_rows_included": False,
        "warnings": [],
        "result": {},
        "chart": None,
        "limitations": [
            "Exploratory analysis only; profiling and summary statistics do not prove causal relationships.",
            "Computed results may be affected by missing data, coding choices, and unadjusted confounding.",
            "No patient-specific conclusions or clinical decisions should be made from this output.",
        ],
    }
    if profile and profile.get("warnings"):
        result["warnings"].extend(profile.get("warnings", []))

    if resolved_type == "correlation":
        result["result"] = _correlation(dataframe, variables)
    elif resolved_type == "group_comparison":
        result["result"] = _group_comparison(dataframe, variables)
    elif resolved_type == "missingness":
        result["result"] = _missingness(dataframe, variables)
    elif resolved_type == "outliers":
        result["result"] = _outliers(dataframe, variables)
    elif resolved_type == "chart":
        result["result"], result["chart"] = _chart(dataframe, variables)
    else:
        result["result"] = _descriptive(dataframe, variables)

    return result


def analysis_result_for_llm(result: dict[str, Any]) -> dict[str, Any]:
    return {
        "analysis_type": result.get("analysis_type"),
        "question": result.get("question"),
        "selected_variables": result.get("selected_variables", []),
        "row_count": result.get("row_count"),
        "column_count": result.get("column_count"),
        "computed_by": result.get("computed_by"),
        "result": result.get("result"),
        "chart": _chart_metadata_for_llm(result.get("chart")),
        "warnings": result.get("warnings", []),
        "limitations": result.get("limitations", []),
        "raw_rows_included": False,
    }


def _validate_variables(
    dataframe: pd.DataFrame,
    variables: list[str],
    *,
    profile: dict[str, Any] | None,
) -> list[str]:
    columns = {str(column) for column in dataframe.columns}
    profile_columns = _profile_columns(profile)
    allowed_columns = profile_columns or columns
    cleaned = [str(variable).strip() for variable in variables if str(variable).strip()]
    invalid = [
        variable
        for variable in cleaned
        if variable not in allowed_columns or variable not in columns
    ]
    if invalid:
        raise DatasetAnalysisError(f"Unknown dataset variables: {', '.join(invalid)}")
    if len(cleaned) > MAX_ANALYSIS_COLUMNS:
        raise DatasetAnalysisError(f"Select at most {MAX_ANALYSIS_COLUMNS} variables")
    return list(dict.fromkeys(cleaned))


def _profile_columns(profile: dict[str, Any] | None) -> set[str]:
    if not isinstance(profile, dict):
        return set()
    column_names = profile.get("column_names")
    if isinstance(column_names, list):
        return {str(column) for column in column_names}
    columns = profile.get("columns")
    if isinstance(columns, list):
        return {
            str(column.get("name"))
            for column in columns
            if isinstance(column, dict) and column.get("name") is not None
        }
    return set()


def _validate_sync_limits(profile: dict[str, Any] | None) -> None:
    if not isinstance(profile, dict):
        return
    row_count = _int_or_none(profile.get("row_count"))
    column_count = _int_or_none(profile.get("column_count"))
    if row_count is not None and row_count > MAX_ANALYSIS_ROWS:
        raise DatasetAnalysisError(
            f"Dataset has {row_count} rows; synchronous Phase 3B analysis supports up to "
            f"{MAX_ANALYSIS_ROWS} rows. Use a smaller extract or wait for queued jobs in a later phase."
        )
    if (
        row_count is not None
        and column_count is not None
        and row_count * column_count > MAX_ANALYSIS_CELLS
    ):
        raise DatasetAnalysisError(
            "Dataset is too large for synchronous Phase 3B analysis. "
            f"Limit is {MAX_ANALYSIS_CELLS} cells for exploratory jobs."
        )


def _int_or_none(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _resolve_analysis_type(
    *,
    requested_type: str,
    question: str,
    variables: list[str],
    dataframe: pd.DataFrame,
) -> str:
    if requested_type != "auto_suggest":
        return requested_type

    lower_question = question.lower()
    if any(term in lower_question for term in ("correlat", "association", "relationship")):
        return "correlation"
    if any(
        term in lower_question for term in ("compare", "across", "between", "by group", "grade")
    ):
        return "group_comparison"
    if any(term in lower_question for term in ("missing", "missingness", "null")):
        return "missingness"
    if "outlier" in lower_question:
        return "outliers"
    if any(term in lower_question for term in ("chart", "plot", "graph", "visual")):
        return "chart"
    if not variables:
        return "descriptive"
    numeric_variables = _numeric_columns(dataframe, variables)
    if len(numeric_variables) >= 2:
        return "correlation"
    return "descriptive"


def _selected_or_all_numeric(dataframe: pd.DataFrame, variables: list[str]) -> list[str]:
    candidates = variables or [str(column) for column in dataframe.columns]
    return _numeric_columns(dataframe, candidates)[:MAX_ANALYSIS_COLUMNS]


def _numeric_columns(dataframe: pd.DataFrame, variables: Iterable[str]) -> list[str]:
    numeric: list[str] = []
    for variable in variables:
        if variable not in dataframe.columns:
            continue
        series = pd.to_numeric(dataframe[variable], errors="coerce")
        if series.notna().sum() > 0 and pd.api.types.is_numeric_dtype(dataframe[variable]):
            numeric.append(variable)
    return numeric


def _categorical_columns(dataframe: pd.DataFrame, variables: Iterable[str]) -> list[str]:
    return [
        variable
        for variable in variables
        if variable in dataframe.columns and variable not in _numeric_columns(dataframe, [variable])
    ]


def _descriptive(dataframe: pd.DataFrame, variables: list[str]) -> dict[str, Any]:
    numeric_variables = _selected_or_all_numeric(dataframe, variables)
    summaries = []
    for variable in numeric_variables:
        series = pd.to_numeric(dataframe[variable], errors="coerce")
        clean = series.dropna()
        summaries.append(
            {
                "variable": variable,
                "count": int(clean.count()),
                "missing_count": int(series.isna().sum()),
                "mean": _round_float(clean.mean()) if not clean.empty else None,
                "std": _round_float(clean.std()) if not clean.empty else None,
                "min": _round_float(clean.min()) if not clean.empty else None,
                "median": _round_float(clean.median()) if not clean.empty else None,
                "max": _round_float(clean.max()) if not clean.empty else None,
            }
        )
    return {"numeric_summary": summaries}


def _correlation(dataframe: pd.DataFrame, variables: list[str]) -> dict[str, Any]:
    numeric_variables = _selected_or_all_numeric(dataframe, variables)
    if len(numeric_variables) < 2:
        raise DatasetAnalysisError("Correlation requires at least two numeric variables")
    correlations = []
    for index, left in enumerate(numeric_variables):
        for right in numeric_variables[index + 1 :]:
            pair = dataframe[[left, right]].apply(pd.to_numeric, errors="coerce").dropna()
            correlations.append(
                {
                    "variable_x": left,
                    "variable_y": right,
                    "method": "pearson",
                    "n": int(len(pair)),
                    "correlation": _round_float(pair[left].corr(pair[right]))
                    if len(pair) >= 2
                    else None,
                }
            )
    return {"correlations": correlations}


def _group_comparison(dataframe: pd.DataFrame, variables: list[str]) -> dict[str, Any]:
    if len(variables) < 2:
        raise DatasetAnalysisError(
            "Group comparison requires one group variable and at least one numeric variable"
        )
    group_variable = variables[0]
    numeric_variables = _numeric_columns(dataframe, variables[1:])
    if not numeric_variables:
        raise DatasetAnalysisError(
            "Group comparison requires at least one numeric comparison variable"
        )

    group_counts = dataframe[group_variable].dropna().astype(str).value_counts().head(MAX_GROUPS)
    summaries = []
    for group_value in group_counts.index:
        group_frame = dataframe[dataframe[group_variable].astype(str) == str(group_value)]
        metrics = []
        for variable in numeric_variables:
            series = pd.to_numeric(group_frame[variable], errors="coerce").dropna()
            metrics.append(
                {
                    "variable": variable,
                    "count": int(series.count()),
                    "mean": _round_float(series.mean()) if not series.empty else None,
                    "std": _round_float(series.std()) if not series.empty else None,
                    "median": _round_float(series.median()) if not series.empty else None,
                }
            )
        summaries.append(
            {
                "group_variable": group_variable,
                "group_value": str(group_value),
                "row_count": int(group_counts[group_value]),
                "metrics": metrics,
            }
        )
    return {
        "group_variable": group_variable,
        "numeric_variables": numeric_variables,
        "groups": summaries,
        "note": "This is an unadjusted descriptive group comparison, not a hypothesis test or causal analysis.",
    }


def _missingness(dataframe: pd.DataFrame, variables: list[str]) -> dict[str, Any]:
    target_variables = variables or [
        str(column) for column in dataframe.columns[:MAX_ANALYSIS_COLUMNS]
    ]
    if len(target_variables) >= 2 and target_variables[0] not in _numeric_columns(
        dataframe, [target_variables[0]]
    ):
        group_variable = target_variables[0]
        by_group = []
        group_counts = (
            dataframe[group_variable].dropna().astype(str).value_counts().head(MAX_GROUPS)
        )
        for group_value in group_counts.index:
            group_frame = dataframe[dataframe[group_variable].astype(str) == str(group_value)]
            by_group.append(
                {
                    "group_variable": group_variable,
                    "group_value": str(group_value),
                    "row_count": int(len(group_frame)),
                    "variables": _missingness_for_variables(group_frame, target_variables[1:]),
                }
            )
        return {"missingness_by_group": by_group}
    return {"missingness": _missingness_for_variables(dataframe, target_variables)}


def _missingness_for_variables(
    dataframe: pd.DataFrame, variables: list[str]
) -> list[dict[str, Any]]:
    row_count = len(dataframe)
    return [
        {
            "variable": variable,
            "missing_count": int(dataframe[variable].isna().sum()),
            "missing_percent": round((int(dataframe[variable].isna().sum()) / row_count) * 100, 2)
            if row_count
            else 0,
        }
        for variable in variables
        if variable in dataframe.columns
    ]


def _outliers(dataframe: pd.DataFrame, variables: list[str]) -> dict[str, Any]:
    numeric_variables = _selected_or_all_numeric(dataframe, variables)
    summaries = []
    for variable in numeric_variables:
        series = pd.to_numeric(dataframe[variable], errors="coerce").dropna()
        if len(series) < 4:
            summaries.append(
                {
                    "variable": variable,
                    "method": "iqr",
                    "count": 0,
                    "lower_bound": None,
                    "upper_bound": None,
                    "note": "At least four non-missing values are needed for IQR outlier screening.",
                }
            )
            continue
        q1 = series.quantile(0.25)
        q3 = series.quantile(0.75)
        iqr = q3 - q1
        lower = q1 - 1.5 * iqr
        upper = q3 + 1.5 * iqr
        summaries.append(
            {
                "variable": variable,
                "method": "iqr",
                "count": int(((series < lower) | (series > upper)).sum()),
                "lower_bound": _round_float(lower),
                "upper_bound": _round_float(upper),
            }
        )
    return {"outliers": summaries}


def _chart(dataframe: pd.DataFrame, variables: list[str]) -> tuple[dict[str, Any], dict[str, Any]]:
    numeric_variables = _selected_or_all_numeric(dataframe, variables)
    categorical_variables = _categorical_columns(dataframe, variables)
    if len(numeric_variables) >= 2:
        chart = _scatter_chart(dataframe, numeric_variables[0], numeric_variables[1])
    elif numeric_variables:
        chart = _histogram_chart(dataframe, numeric_variables[0])
    elif categorical_variables:
        chart = _bar_chart(dataframe, categorical_variables[0])
    else:
        raise DatasetAnalysisError("Chart generation requires a numeric or categorical variable")
    return {"chart_summary": chart.get("summary")}, chart


def _histogram_chart(dataframe: pd.DataFrame, variable: str) -> dict[str, Any]:
    series = pd.to_numeric(dataframe[variable], errors="coerce").dropna()
    bins = min(10, max(3, int(series.nunique()))) if not series.empty else 3
    counts = pd.cut(series, bins=bins).value_counts(sort=False)
    return {
        "type": "histogram",
        "title": f"Distribution of {variable}",
        "x": variable,
        "bins": [
            {"label": str(interval), "count": int(count)} for interval, count in counts.items()
        ],
        "summary": f"Histogram-ready distribution for {variable}.",
    }


def _scatter_chart(dataframe: pd.DataFrame, x_variable: str, y_variable: str) -> dict[str, Any]:
    pair = dataframe[[x_variable, y_variable]].apply(pd.to_numeric, errors="coerce").dropna()
    if pair.empty:
        raise DatasetAnalysisError("Scatter chart requires non-missing paired numeric values")
    binned = pair.copy()
    binned["x_bin"] = pd.cut(
        binned[x_variable],
        bins=SCATTER_GRID_BINS,
        labels=False,
        duplicates="drop",
    )
    binned["y_bin"] = pd.cut(
        binned[y_variable],
        bins=SCATTER_GRID_BINS,
        labels=False,
        duplicates="drop",
    )
    cells = (
        binned.dropna(subset=["x_bin", "y_bin"])
        .groupby(["x_bin", "y_bin"], observed=True)
        .size()
        .reset_index(name="count")
    )
    return {
        "type": "scatter",
        "title": f"{x_variable} vs {y_variable}",
        "x": x_variable,
        "y": y_variable,
        "aggregation": "grid_count",
        "grid_bins": SCATTER_GRID_BINS,
        "cells": [
            {
                "x_bin": int(row["x_bin"]),
                "y_bin": int(row["y_bin"]),
                "count": int(row["count"]),
            }
            for _, row in cells.iterrows()
        ],
        "pair_count": int(len(pair)),
        "summary": f"Aggregated scatter grid for {x_variable} and {y_variable}; raw point pairs are not included.",
    }


def _bar_chart(dataframe: pd.DataFrame, variable: str) -> dict[str, Any]:
    counts = dataframe[variable].dropna().astype(str).value_counts().head(MAX_GROUPS)
    return {
        "type": "bar",
        "title": f"Counts by {variable}",
        "x": variable,
        "bars": [{"label": str(value), "count": int(count)} for value, count in counts.items()],
        "summary": f"Bar chart counts for {variable}.",
    }


def _chart_metadata_for_llm(chart: Any) -> dict[str, Any] | None:
    if not isinstance(chart, dict):
        return None
    return {
        "type": chart.get("type"),
        "title": chart.get("title"),
        "x": chart.get("x"),
        "y": chart.get("y"),
        "aggregation": chart.get("aggregation"),
        "grid_bins": chart.get("grid_bins"),
        "pair_count": chart.get("pair_count"),
        "cell_count": len(chart.get("cells", [])) if isinstance(chart.get("cells"), list) else None,
        "summary": chart.get("summary"),
    }
