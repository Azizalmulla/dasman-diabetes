from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

MAX_TOP_VALUES = 5
MAX_PROFILE_COLUMNS = 200


def profile_dataset_file(path: Path) -> dict[str, Any]:
    warnings: list[str] = []
    if path.suffix.lower() in {".xlsx", ".xls"}:
        warnings.append(
            "Excel formulas/macros are not executed. Profiling uses workbook cell values available to the parser."
        )
    try:
        dataframe = _read_dataframe(path)
    except Exception:
        return {
            "status": "failed",
            "warnings": [
                *warnings,
                "Could not parse dataset. Confirm the file is a valid CSV or Excel workbook.",
            ],
            "columns": [],
        }

    if len(dataframe.columns) > MAX_PROFILE_COLUMNS:
        warnings.append(
            f"Dataset has {len(dataframe.columns)} columns; profiling first {MAX_PROFILE_COLUMNS} columns."
        )
        dataframe = dataframe.iloc[:, :MAX_PROFILE_COLUMNS]

    columns = [_column_profile(dataframe, column) for column in dataframe.columns]
    duplicate_rows = int(dataframe.duplicated().sum()) if len(dataframe) else 0
    return {
        "status": "profiled",
        "row_count": int(len(dataframe)),
        "column_count": int(len(dataframe.columns)),
        "column_names": [str(column) for column in dataframe.columns],
        "columns": columns,
        "duplicate_row_count": duplicate_rows,
        "warnings": warnings,
    }


def dataset_profile_for_llm(profile: dict[str, Any]) -> dict[str, Any]:
    columns = profile.get("columns") if isinstance(profile.get("columns"), list) else []
    return {
        "status": profile.get("status"),
        "row_count": profile.get("row_count"),
        "column_count": profile.get("column_count"),
        "column_names": profile.get("column_names", []),
        "duplicate_row_count": profile.get("duplicate_row_count", 0),
        "warnings": profile.get("warnings", []),
        "columns": [
            {
                "name": column.get("name"),
                "inferred_type": column.get("inferred_type"),
                "missing_count": column.get("missing_count"),
                "missing_percent": column.get("missing_percent"),
                "unique_count": column.get("unique_count"),
                "numeric_stats": column.get("numeric_stats"),
                "outlier_flags": column.get("outlier_flags"),
            }
            for column in columns[:MAX_PROFILE_COLUMNS]
            if isinstance(column, dict)
        ],
        "raw_rows_included": False,
        "categorical_values_included": False,
    }


def _read_dataframe(path: Path) -> pd.DataFrame:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return pd.read_csv(path)
    if suffix in {".xlsx", ".xls"}:
        return pd.read_excel(path)
    raise ValueError("Unsupported dataset format")


def _column_profile(dataframe: pd.DataFrame, column: Any) -> dict[str, Any]:
    series = dataframe[column]
    missing_count = int(series.isna().sum())
    row_count = len(series)
    profile: dict[str, Any] = {
        "name": str(column),
        "inferred_type": _inferred_type(series),
        "missing_count": missing_count,
        "missing_percent": round((missing_count / row_count) * 100, 2) if row_count else 0,
        "unique_count": int(series.nunique(dropna=True)),
    }
    numeric_series = pd.to_numeric(series, errors="coerce")
    if numeric_series.notna().sum() > 0 and _is_numeric(series):
        profile["numeric_stats"] = _numeric_stats(numeric_series)
        profile["outlier_flags"] = _outlier_flags(numeric_series)
    else:
        profile["top_values"] = _top_values(series)
    return profile


def _inferred_type(series: pd.Series) -> str:
    if pd.api.types.is_numeric_dtype(series):
        return "numeric"
    if pd.api.types.is_datetime64_any_dtype(series):
        return "datetime"
    if pd.api.types.is_bool_dtype(series):
        return "boolean"
    return "categorical_or_text"


def _is_numeric(series: pd.Series) -> bool:
    return pd.api.types.is_numeric_dtype(series)


def _numeric_stats(series: pd.Series) -> dict[str, float | int | None]:
    clean = series.dropna()
    if clean.empty:
        return {"count": 0, "mean": None, "std": None, "min": None, "median": None, "max": None}
    return {
        "count": int(clean.count()),
        "mean": _round_float(clean.mean()),
        "std": _round_float(clean.std()),
        "min": _round_float(clean.min()),
        "median": _round_float(clean.median()),
        "max": _round_float(clean.max()),
    }


def _outlier_flags(series: pd.Series) -> dict[str, Any]:
    clean = series.dropna()
    if len(clean) < 4:
        return {"method": "iqr", "count": 0, "lower_bound": None, "upper_bound": None}
    q1 = clean.quantile(0.25)
    q3 = clean.quantile(0.75)
    iqr = q3 - q1
    lower = q1 - 1.5 * iqr
    upper = q3 + 1.5 * iqr
    count = int(((clean < lower) | (clean > upper)).sum())
    return {
        "method": "iqr",
        "count": count,
        "lower_bound": _round_float(lower),
        "upper_bound": _round_float(upper),
    }


def _top_values(series: pd.Series) -> list[dict[str, Any]]:
    value_counts = series.dropna().astype(str).value_counts().head(MAX_TOP_VALUES)
    return [{"value": str(value), "count": int(count)} for value, count in value_counts.items()]


def _round_float(value: Any) -> float | None:
    if pd.isna(value):
        return None
    return round(float(value), 4)
