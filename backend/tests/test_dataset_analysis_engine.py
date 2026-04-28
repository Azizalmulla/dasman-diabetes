import pytest

from dasman.datasets.analysis import DatasetAnalysisError, run_dataset_analysis


def test_analysis_engine_rejects_large_sync_jobs_and_aggregates_scatter(tmp_path) -> None:
    dataset_path = tmp_path / "chart.csv"
    dataset_path.write_text("bmi,hba1c\n28.1,7.2\n31.4,8.4\n35.0,9.1\n33.5,8.8\n")

    oversized_profile = {
        "row_count": 100_001,
        "column_count": 2,
        "column_names": ["bmi", "hba1c"],
    }
    with pytest.raises(DatasetAnalysisError, match="synchronous Phase 3B analysis"):
        run_dataset_analysis(
            dataset_path,
            question="Correlate BMI with HbA1c.",
            analysis_type="correlation",
            selected_variables=["bmi", "hba1c"],
            profile=oversized_profile,
        )

    result = run_dataset_analysis(
        dataset_path,
        question="Generate a chart for BMI and HbA1c.",
        analysis_type="chart",
        selected_variables=["bmi", "hba1c"],
        profile={"row_count": 4, "column_count": 2, "column_names": ["bmi", "hba1c"]},
    )

    assert result["chart"]["aggregation"] == "grid_count"
    assert "cells" in result["chart"]
    assert "points" not in result["chart"]


def test_analysis_engine_validates_variables_against_profile(tmp_path) -> None:
    dataset_path = tmp_path / "variables.csv"
    dataset_path.write_text("bmi,hba1c\n28.1,7.2\n31.4,8.4\n")

    with pytest.raises(DatasetAnalysisError, match="Unknown dataset variables"):
        run_dataset_analysis(
            dataset_path,
            question="Correlate BMI with an arbitrary expression.",
            analysis_type="correlation",
            selected_variables=["bmi", "hba1c + 1"],
            profile={"row_count": 2, "column_count": 2, "column_names": ["bmi", "hba1c"]},
        )
