"""Add homepage display configuration and prediction result schema."""

from typing import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20261016_02"
down_revision: str | Sequence[str] | None = "20261014_01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


BIGINT_PK = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
    ]


def upgrade() -> None:
    op.create_table(
        "herb_display_config",
        sa.Column(
            "herb_id",
            BIGINT_PK,
            sa.ForeignKey("herb.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "primary_series_id",
            BIGINT_PK,
            sa.ForeignKey("price_series.id"),
            nullable=False,
        ),
        sa.Column(
            "public_visible", sa.Boolean(), nullable=False, server_default=sa.true()
        ),
        sa.Column("display_order", sa.Integer(), nullable=False),
        *_timestamps(),
        sa.UniqueConstraint(
            "primary_series_id", name="uq_herb_display_config_primary_series_id"
        ),
    )
    op.create_table(
        "prediction_run",
        sa.Column("id", BIGINT_PK, primary_key=True),
        sa.Column("model_name", sa.String(128), nullable=False),
        sa.Column("model_version", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("trained_at", sa.DateTime(timezone=True)),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("metrics", sa.JSON()),
        *_timestamps(),
        sa.CheckConstraint(
            "status IN ('draft','published','failed')",
            name="ck_prediction_run_status",
        ),
    )
    op.create_table(
        "price_prediction",
        sa.Column("id", BIGINT_PK, primary_key=True),
        sa.Column(
            "run_id", BIGINT_PK, sa.ForeignKey("prediction_run.id"), nullable=False
        ),
        sa.Column(
            "series_id", BIGINT_PK, sa.ForeignKey("price_series.id"), nullable=False
        ),
        sa.Column("target_date", sa.Date(), nullable=False),
        sa.Column("predicted_price", sa.Numeric(12, 4), nullable=False),
        sa.Column("lower_price", sa.Numeric(12, 4), nullable=False),
        sa.Column("upper_price", sa.Numeric(12, 4), nullable=False),
        *_timestamps(),
        sa.UniqueConstraint(
            "run_id",
            "series_id",
            "target_date",
            name="uq_prediction_run_series_date",
        ),
        sa.CheckConstraint(
            "predicted_price > 0", name="ck_prediction_positive"
        ),
        sa.CheckConstraint("lower_price > 0", name="ck_prediction_lower_positive"),
        sa.CheckConstraint("upper_price > 0", name="ck_prediction_upper_positive"),
        sa.CheckConstraint(
            "lower_price <= predicted_price", name="ck_prediction_lower_bound"
        ),
        sa.CheckConstraint(
            "predicted_price <= upper_price", name="ck_prediction_upper_bound"
        ),
    )


def downgrade() -> None:
    op.drop_table("price_prediction")
    op.drop_table("prediction_run")
    op.drop_table("herb_display_config")
