"""short workflow ids

Revision ID: 0005_short_workflow_ids
Revises: 0004_workspace_research_state
Create Date: 2026-04-29
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005_short_workflow_ids"
down_revision: str | None = "0004_workspace_research_state"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_MAP = {
    "discovery_lab": "discovery",
    "literature_intelligence": "literature",
    "novelty_radar": "novelty",
    "experiment_designer": "experiment",
    "report_builder": "report",
    "dataset_explorer": "dataset",
    "imaging_assistant": "imaging",
    "pdf_intelligence": "pdf",
    "combined_attachment_intelligence": "combined",
}

DOWNGRADE_MAP = {value: key for key, value in UPGRADE_MAP.items()}


def upgrade() -> None:
    _rewrite_modes(UPGRADE_MAP)
    op.execute(
        """
        UPDATE workspace_research_state
        SET artifacts_json = artifacts_json
            - 'agent_runs'
            - 'used_datasets'
            - 'used_images'
            - 'used_files'
            - 'raw_dataset_rows_included'
            - 'raw_image_bytes_included'
            - 'source_count'
        """
    )


def downgrade() -> None:
    _rewrite_modes(DOWNGRADE_MAP)


def _rewrite_modes(mapping: dict[str, str]) -> None:
    connection = op.get_bind()
    for old_value, new_value in mapping.items():
        connection.exec_driver_sql(
            "UPDATE agent_runs SET mode = %s WHERE mode = %s",
            (new_value, old_value),
        )
        connection.exec_driver_sql(
            """
            UPDATE workspace_research_state
            SET artifacts_json = jsonb_set(
                artifacts_json,
                '{agent_runs}',
                COALESCE((
                    SELECT jsonb_agg(
                        CASE
                            WHEN item->>'mode' = %s
                            THEN jsonb_set(item, '{mode}', to_jsonb(%s::text), true)
                            ELSE item
                        END
                    )
                    FROM jsonb_array_elements(COALESCE(artifacts_json->'agent_runs', '[]'::jsonb)) AS item
                ), '[]'::jsonb),
                true
            )
            WHERE artifacts_json ? 'agent_runs'
            """,
            (old_value, new_value),
        )
