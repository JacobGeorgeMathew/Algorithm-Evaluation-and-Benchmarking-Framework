"""Persist optional independently evaluated domain measurements with each audit."""

import sqlalchemy as sa
from alembic import op

revision = "0004_panel_measurements"
down_revision = "0003_pipeline_stages"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("solution_audit", sa.Column(
        "measurements", sa.Text, sa.CheckConstraint("json_valid(measurements) AND json_type(measurements) = 'object'"),
        nullable=False, server_default="{}",
    ))


def downgrade() -> None:
    op.drop_column("solution_audit", "measurements")
