"""Add trainable 7-stage agent tables, station licensing, and zero-PII telemetry.

Revision ID: 20261203_0002
Revises: 20261116_0001
Create Date: 2026-12-03
"""
from alembic import op

revision = "20261203_0002"
down_revision = "20261116_0001"
branch_labels = None
depends_on = None


def upgrade():
    from utils.db import Base
    import models.models  # noqa: F401
    import models.user  # noqa: F401

    bind = op.get_bind()
    Base.metadata.create_all(bind=bind, checkfirst=True)
    if bind.dialect.name == "postgresql":
        statements = (
            "ALTER TABLE cases ADD COLUMN IF NOT EXISTS legal_code VARCHAR(30) DEFAULT 'BNSS_2023'",
            "ALTER TABLE cases ADD COLUMN IF NOT EXISTS fir_reg_no VARCHAR(80)",
            "ALTER TABLE cases ADD COLUMN IF NOT EXISTS fir_time VARCHAR(32)",
            "ALTER TABLE cases ADD COLUMN IF NOT EXISTS gde_reference VARCHAR(160)",
            "ALTER TABLE cases ADD COLUMN IF NOT EXISTS place_of_occurrence VARCHAR(255)",
            "ALTER TABLE cases ADD COLUMN IF NOT EXISTS added_sections JSONB NOT NULL DEFAULT '[]'::jsonb",
            "ALTER TABLE cases ADD COLUMN IF NOT EXISTS accused_profiles JSONB NOT NULL DEFAULT '[]'::jsonb",
            "ALTER TABLE cases ADD COLUMN IF NOT EXISTS witness_registry JSONB NOT NULL DEFAULT '[]'::jsonb",
            "ALTER TABLE cases ADD COLUMN IF NOT EXISTS financial_artifacts JSONB NOT NULL DEFAULT '{}'::jsonb",
            "ALTER TABLE cases ADD COLUMN IF NOT EXISTS oc_name VARCHAR(160)",
            "ALTER TABLE cases ADD COLUMN IF NOT EXISTS compiled_chargesheet JSONB",
            "ALTER TABLE case_diaries ADD COLUMN IF NOT EXISTS cd_number_int INTEGER DEFAULT 1",
            "ALTER TABLE case_diaries ADD COLUMN IF NOT EXISTS cd_number_roman VARCHAR(16) DEFAULT 'I'",
            "ALTER TABLE case_diaries ADD COLUMN IF NOT EXISTS cd_type VARCHAR(40) DEFAULT 'SUBSEQUENT_CD'",
            "ALTER TABLE case_diaries ADD COLUMN IF NOT EXISTS place_of_entry VARCHAR(160)",
            "ALTER TABLE case_diaries ADD COLUMN IF NOT EXISTS sections_snapshot JSONB NOT NULL DEFAULT '[]'::jsonb",
            "ALTER TABLE case_diaries ADD COLUMN IF NOT EXISTS entries JSONB NOT NULL DEFAULT '[]'::jsonb",
            "ALTER TABLE case_diaries ADD COLUMN IF NOT EXISTS attachments JSONB NOT NULL DEFAULT '[]'::jsonb",
            "ALTER TABLE case_diaries ADD COLUMN IF NOT EXISTS agent_trace JSONB NOT NULL DEFAULT '{}'::jsonb",
            "ALTER TABLE case_diaries ADD COLUMN IF NOT EXISTS prev_hash VARCHAR(64) DEFAULT 'GENESIS'",
            "ALTER TABLE case_diaries ADD COLUMN IF NOT EXISTS is_trained BOOLEAN DEFAULT FALSE",
        )
        for stmt in statements:
            op.execute(stmt)

    index_statements = (
        "CREATE INDEX IF NOT EXISTS ix_cases_owner_id ON cases (owner_id)",
        "CREATE INDEX IF NOT EXISTS ix_case_diaries_case_num ON case_diaries (case_id, diary_number)",
        "CREATE INDEX IF NOT EXISTS ix_seizure_records_case_id ON seizure_records (case_id)",
        "CREATE INDEX IF NOT EXISTS ix_statement_records_case_id ON statement_records (case_id)",
        "CREATE INDEX IF NOT EXISTS ix_learned_rules_skill_active ON learned_rules (skill_key, is_active)",
        "CREATE INDEX IF NOT EXISTS ix_training_examples_skill ON training_examples (skill_key)",
        "CREATE INDEX IF NOT EXISTS ix_telemetry_created_at ON agent_telemetry_events (created_at)",
    )
    for idx_stmt in index_statements:
        op.execute(idx_stmt)


def downgrade():
    pass
