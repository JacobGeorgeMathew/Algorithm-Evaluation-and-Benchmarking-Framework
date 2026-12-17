"""Persist stage lifecycles, candidate ownership and typed exchanges."""
from alembic import op
import sqlalchemy as sa

revision = "0003_pipeline_stages"
down_revision = "0002_research_outputs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "stage_execution",
        sa.Column("run_id", sa.Text, sa.ForeignKey("experiment_run.run_id"), primary_key=True),
        sa.Column("execution_id", sa.Text, primary_key=True),
        sa.Column("ordinal", sa.Integer, nullable=False),
        sa.Column("parent_id", sa.Text),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.UniqueConstraint("run_id", "ordinal"),
        sa.ForeignKeyConstraint(["run_id", "parent_id"], ["stage_execution.run_id", "stage_execution.execution_id"]),
        sa.CheckConstraint("ordinal > 0 AND json_valid(body)"),
        sa.CheckConstraint("status IN ('running', 'completed', 'budget_exhausted', 'time_limit', 'error', 'skipped', 'cancelled')"),
    )
    op.create_table(
        "stage_candidate",
        sa.Column("run_id", sa.Text, primary_key=True),
        sa.Column("solution_id", sa.Text, primary_key=True),
        sa.Column("execution_id", sa.Text, nullable=False),
        sa.UniqueConstraint("run_id", "execution_id", "solution_id"),
        sa.ForeignKeyConstraint(["run_id", "solution_id"], ["solution.run_id", "solution.solution_id"]),
        sa.ForeignKeyConstraint(["run_id", "execution_id"], ["stage_execution.run_id", "stage_execution.execution_id"]),
    )
    op.create_table(
        "stage_exchange",
        sa.Column("run_id", sa.Text, primary_key=True),
        sa.Column("exchange_id", sa.Text, primary_key=True),
        sa.Column("source_execution_id", sa.Text, nullable=False),
        sa.Column("target_execution_id", sa.Text, nullable=False),
        sa.Column("source_solution_id", sa.Text, nullable=False),
        sa.Column("elapsed_ns", sa.BigInteger, nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.ForeignKeyConstraint(
            ["run_id", "source_execution_id", "source_solution_id"],
            ["stage_candidate.run_id", "stage_candidate.execution_id", "stage_candidate.solution_id"],
        ),
        sa.ForeignKeyConstraint(["run_id", "target_execution_id"], ["stage_execution.run_id", "stage_execution.execution_id"]),
        sa.CheckConstraint("elapsed_ns >= 0 AND json_valid(body)"),
    )


def downgrade() -> None:
    for table in ("stage_exchange", "stage_candidate", "stage_execution"):
        op.drop_table(table)
