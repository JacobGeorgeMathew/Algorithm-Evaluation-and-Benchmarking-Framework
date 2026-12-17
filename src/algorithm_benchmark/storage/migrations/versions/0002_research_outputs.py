"""Persist frozen analysis inputs, report artifacts and external imports."""
from alembic import op
import sqlalchemy as sa

revision = "0002_research_outputs"
down_revision = "0001_foundation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "research_output",
        sa.Column("output_id", sa.Text, primary_key=True),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.CheckConstraint("kind IN ('comparison', 'external_trace') AND json_valid(body)"),
    )
    op.create_table(
        "research_artifact",
        sa.Column("output_id", sa.Text, sa.ForeignKey("research_output.output_id"), primary_key=True),
        sa.Column("name", sa.Text, primary_key=True),
        sa.Column("sha256", sa.Text, sa.ForeignKey("artifact.sha256"), nullable=False),
        sa.Column("media_type", sa.Text, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("research_artifact")
    op.drop_table("research_output")
