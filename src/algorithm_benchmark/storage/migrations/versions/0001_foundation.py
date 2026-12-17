"""Initial versioned definitions, trial attempts, checkpoints and audits."""
from alembic import op
import sqlalchemy as sa

revision = "0001_foundation"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "artifact",
        sa.Column("sha256", sa.Text, primary_key=True),
        sa.Column("size_bytes", sa.BigInteger, nullable=False),
        sa.CheckConstraint("length(sha256) = 64 AND sha256 NOT GLOB '*[^0-9a-f]*'"),
        sa.CheckConstraint("size_bytes >= 0"),
    )
    op.create_table(
        "definition",
        sa.Column("kind", sa.Text, primary_key=True),
        sa.Column("stable_id", sa.Text, primary_key=True),
        sa.Column("version", sa.Text, primary_key=True),
        sa.Column("content_sha256", sa.Text, nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.Column("artifact_sha256", sa.Text, sa.ForeignKey("artifact.sha256")),
        sa.CheckConstraint("json_valid(body)"),
    )
    op.create_table(
        "experiment_config",
        sa.Column("experiment_id", sa.Text, primary_key=True),
        sa.Column("config_sha256", sa.Text, nullable=False, unique=True),
        sa.Column("config_json", sa.Text, nullable=False),
        sa.CheckConstraint("json_valid(config_json)"),
    )
    op.create_table(
        "experiment_definition",
        sa.Column("experiment_id", sa.Text, sa.ForeignKey("experiment_config.experiment_id"), primary_key=True),
        sa.Column("kind", sa.Text, primary_key=True),
        sa.Column("stable_id", sa.Text, nullable=False),
        sa.Column("version", sa.Text, nullable=False),
        sa.ForeignKeyConstraint(
            ["kind", "stable_id", "version"],
            ["definition.kind", "definition.stable_id", "definition.version"],
        ),
    )
    op.create_index("ix_experiment_definition_ref", "experiment_definition", ["kind", "stable_id", "version"])
    op.create_table(
        "experiment_run",
        sa.Column("run_id", sa.Text, primary_key=True),
        sa.Column("experiment_id", sa.Text, sa.ForeignKey("experiment_config.experiment_id"), nullable=False),
        sa.Column("attempt", sa.Integer, nullable=False),
        sa.Column("retry_of", sa.Text),
        sa.Column("owner_id", sa.Text, nullable=False),
        sa.Column("state", sa.Text, nullable=False),
        sa.Column("termination_reason", sa.Text),
        sa.Column("environment_kind", sa.Text, nullable=False, server_default="environment"),
        sa.Column("environment_id", sa.Text, nullable=False),
        sa.Column("environment_version", sa.Text, nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.UniqueConstraint("experiment_id", "attempt"),
        sa.UniqueConstraint("experiment_id", "run_id"),
        sa.ForeignKeyConstraint(["experiment_id", "retry_of"], ["experiment_run.experiment_id", "experiment_run.run_id"]),
        sa.ForeignKeyConstraint(
            ["environment_kind", "environment_id", "environment_version"],
            ["definition.kind", "definition.stable_id", "definition.version"],
        ),
        sa.CheckConstraint("attempt >= 1"),
        sa.CheckConstraint("(attempt = 1) = (retry_of IS NULL)"),
        sa.CheckConstraint("retry_of IS NULL OR retry_of != run_id"),
        sa.CheckConstraint("environment_kind = 'environment'"),
        sa.CheckConstraint("state IN ('planned', 'running', 'terminal')"),
        sa.CheckConstraint("termination_reason IN ('completed', 'budget_exhausted', 'time_limit', 'cancelled', 'error', 'worker_lost')"),
        sa.CheckConstraint("(state = 'terminal') = (termination_reason IS NOT NULL)"),
        sa.CheckConstraint("json_valid(body)"),
    )
    op.create_index(
        "uq_run_active_experiment", "experiment_run", ["experiment_id"], unique=True,
        sqlite_where=sa.text("state IN ('planned', 'running')"),
    )
    op.create_index("ix_run_state", "experiment_run", ["state", "experiment_id"])
    op.create_table(
        "run_event",
        sa.Column("run_id", sa.Text, sa.ForeignKey("experiment_run.run_id"), primary_key=True),
        sa.Column("seq", sa.BigInteger, primary_key=True),
        sa.Column("elapsed_ns", sa.BigInteger, nullable=False),
        sa.Column("event_type", sa.Text, nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.CheckConstraint("seq >= 0 AND elapsed_ns >= 0 AND json_valid(body)"),
    )
    op.create_table(
        "solution",
        sa.Column("solution_id", sa.Text, primary_key=True),
        sa.Column("run_id", sa.Text, sa.ForeignKey("experiment_run.run_id"), nullable=False),
        sa.Column("artifact_sha256", sa.Text, sa.ForeignKey("artifact.sha256")),
        sa.Column("body", sa.Text, nullable=False),
        sa.UniqueConstraint("run_id", "solution_id"),
        sa.CheckConstraint("json_valid(body)"),
    )
    op.create_table(
        "solution_lineage",
        sa.Column("run_id", sa.Text, primary_key=True),
        sa.Column("solution_id", sa.Text, primary_key=True),
        sa.Column("parent_solution_id", sa.Text, primary_key=True),
        sa.ForeignKeyConstraint(["run_id", "solution_id"], ["solution.run_id", "solution.solution_id"]),
        sa.ForeignKeyConstraint(["run_id", "parent_solution_id"], ["solution.run_id", "solution.solution_id"]),
        sa.CheckConstraint("solution_id != parent_solution_id"),
    )
    op.create_table(
        "solution_set",
        sa.Column("set_id", sa.Text, primary_key=True),
        sa.Column("run_id", sa.Text, sa.ForeignKey("experiment_run.run_id"), nullable=False),
        sa.Column("event_seq", sa.BigInteger, nullable=False),
        sa.Column("role", sa.Text, nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.UniqueConstraint("run_id", "set_id"),
        sa.ForeignKeyConstraint(["run_id", "event_seq"], ["run_event.run_id", "run_event.seq"]),
        sa.CheckConstraint("role IN ('final', 'incumbent', 'population', 'pareto_front') AND json_valid(body)"),
    )
    op.create_table(
        "set_member",
        sa.Column("run_id", sa.Text, primary_key=True),
        sa.Column("set_id", sa.Text, primary_key=True),
        sa.Column("solution_id", sa.Text, primary_key=True),
        sa.Column("ordinal", sa.Integer, nullable=False),
        sa.UniqueConstraint("run_id", "set_id", "ordinal"),
        sa.ForeignKeyConstraint(["run_id", "set_id"], ["solution_set.run_id", "solution_set.set_id"]),
        sa.ForeignKeyConstraint(["run_id", "solution_id"], ["solution.run_id", "solution.solution_id"]),
        sa.CheckConstraint("ordinal >= 0"),
    )
    op.create_index("ix_set_member_solution", "set_member", ["run_id", "solution_id"])
    op.create_table(
        "run_assessment",
        sa.Column("assessment_id", sa.Text, primary_key=True),
        sa.Column("run_id", sa.Text, sa.ForeignKey("experiment_run.run_id"), nullable=False),
        sa.Column("profile_kind", sa.Text, nullable=False, server_default="evaluation_profile"),
        sa.Column("profile_id", sa.Text, nullable=False),
        sa.Column("profile_version", sa.Text, nullable=False),
        sa.Column("state", sa.Text, nullable=False),
        sa.Column("error", sa.Text),
        sa.UniqueConstraint("run_id", "assessment_id"),
        sa.ForeignKeyConstraint(
            ["profile_kind", "profile_id", "profile_version"],
            ["definition.kind", "definition.stable_id", "definition.version"],
        ),
        sa.CheckConstraint("profile_kind = 'evaluation_profile'"),
        sa.CheckConstraint("state IN ('complete', 'error') AND (state = 'error') = (error IS NOT NULL)"),
    )
    op.create_table(
        "solution_audit",
        sa.Column("assessment_id", sa.Text, primary_key=True),
        sa.Column("solution_id", sa.Text, primary_key=True),
        sa.Column("run_id", sa.Text, nullable=False),
        sa.Column("feasibility", sa.Text, nullable=False),
        sa.Column("evidence", sa.Text),
        sa.ForeignKeyConstraint(["run_id", "assessment_id"], ["run_assessment.run_id", "run_assessment.assessment_id"]),
        sa.ForeignKeyConstraint(["run_id", "solution_id"], ["solution.run_id", "solution.solution_id"]),
        sa.CheckConstraint("feasibility IN ('feasible', 'infeasible', 'unknown')"),
    )
    for name in ("objective_value", "constraint_result"):
        subject = [sa.Column("subject", sa.Text, primary_key=True)] if name == "constraint_result" else []
        op.create_table(
            name,
            sa.Column("assessment_id", sa.Text, primary_key=True),
            sa.Column("solution_id", sa.Text, primary_key=True),
            sa.Column("result_key", sa.Text, primary_key=True),
            *subject,
            sa.Column("ordinal", sa.Integer, nullable=False),
            sa.Column("body", sa.Text, nullable=False),
            sa.ForeignKeyConstraint(["assessment_id", "solution_id"], ["solution_audit.assessment_id", "solution_audit.solution_id"]),
            sa.UniqueConstraint("assessment_id", "solution_id", "ordinal"),
            sa.CheckConstraint("ordinal >= 0 AND json_valid(body)"),
        )


def downgrade() -> None:
    for name in (
        "constraint_result", "objective_value", "solution_audit", "run_assessment", "set_member",
        "solution_set", "solution_lineage", "solution", "run_event", "experiment_run",
        "experiment_definition", "experiment_config", "definition", "artifact",
    ):
        op.drop_table(name)
