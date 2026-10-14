"""Create the initial normalized herb market schema."""

from typing import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20261014_01"
down_revision: str | Sequence[str] | None = None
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
        "data_source",
        sa.Column("id", BIGINT_PK, primary_key=True),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("base_url", sa.String(512)),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        *_timestamps(),
        sa.UniqueConstraint("code", name="uq_data_source_code"),
    )
    op.create_table(
        "herb",
        sa.Column("id", BIGINT_PK, primary_key=True),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("pinyin", sa.String(128)),
        sa.Column("aliases", sa.JSON()),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        *_timestamps(),
        sa.UniqueConstraint("code", name="uq_herb_code"),
    )
    op.create_table(
        "market",
        sa.Column("id", BIGINT_PK, primary_key=True),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("short_name", sa.String(64)),
        sa.Column("province", sa.String(64)),
        sa.Column("city", sa.String(64)),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        *_timestamps(),
        sa.UniqueConstraint("code", name="uq_market_code"),
    )
    op.create_table(
        "region",
        sa.Column("id", BIGINT_PK, primary_key=True),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("parent_id", BIGINT_PK, sa.ForeignKey("region.id")),
        sa.Column("level", sa.String(32), nullable=False),
        *_timestamps(),
        sa.UniqueConstraint("code", name="uq_region_code"),
    )
    op.create_table(
        "herb_specification",
        sa.Column("id", BIGINT_PK, primary_key=True),
        sa.Column("herb_id", BIGINT_PK, sa.ForeignKey("herb.id"), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("description", sa.Text()),
        *_timestamps(),
        sa.UniqueConstraint(
            "herb_id", "name", name="uq_herb_specification_herb_name"
        ),
    )
    op.create_table(
        "price_series",
        sa.Column("id", BIGINT_PK, primary_key=True),
        sa.Column(
            "series_code", sa.String(128), nullable=False, unique=True
        ),
        sa.Column("source_id", BIGINT_PK, sa.ForeignKey("data_source.id"), nullable=False),
        sa.Column("herb_id", BIGINT_PK, sa.ForeignKey("herb.id"), nullable=False),
        sa.Column("market_id", BIGINT_PK, sa.ForeignKey("market.id"), nullable=False),
        sa.Column(
            "origin_region_id", BIGINT_PK, sa.ForeignKey("region.id"), nullable=False
        ),
        sa.Column(
            "specification_id",
            BIGINT_PK,
            sa.ForeignKey("herb_specification.id"),
            nullable=False,
        ),
        sa.Column("source_params", sa.JSON(), nullable=False),
        sa.Column("source_unit", sa.String(32)),
        sa.Column(
            "unit_status", sa.String(16), nullable=False, server_default="unknown"
        ),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        *_timestamps(),
        sa.CheckConstraint(
            "unit_status IN ('unknown','verified','converted')",
            name="ck_price_series_unit_status",
        ),
        sa.UniqueConstraint(
            "source_id",
            "herb_id",
            "market_id",
            "origin_region_id",
            "specification_id",
            name="uq_price_series_dimensions",
        ),
    )
    op.create_table(
        "ingest_run",
        sa.Column("id", BIGINT_PK, primary_key=True),
        sa.Column("run_code", sa.String(64), nullable=False, unique=True),
        sa.Column("task_type", sa.String(16), nullable=False),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("requested_series_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("success_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("skipped_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "inserted_observation_count", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "revised_observation_count", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column("error_summary", sa.Text()),
        sa.CheckConstraint(
            "status IN ('running','success','partial','failed')",
            name="ck_ingest_run_status",
        ),
        sa.CheckConstraint(
            "task_type IN ('collection','import')", name="ck_ingest_run_task_type"
        ),
    )
    op.create_table(
        "raw_artifact",
        sa.Column("id", BIGINT_PK, primary_key=True),
        sa.Column(
            "run_id",
            BIGINT_PK,
            sa.ForeignKey("ingest_run.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("series_id", BIGINT_PK, sa.ForeignKey("price_series.id"), nullable=False),
        sa.Column("relative_path", sa.String(512), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("file_size", sa.BigInteger(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("content_type", sa.String(128), nullable=False),
        sa.UniqueConstraint("run_id", "series_id", name="uq_raw_artifact_run_series"),
    )
    op.create_table(
        "price_observation",
        sa.Column("id", BIGINT_PK, primary_key=True),
        sa.Column("series_id", BIGINT_PK, sa.ForeignKey("price_series.id"), nullable=False),
        sa.Column("quote_date", sa.Date(), nullable=False),
        sa.Column("source_price", sa.Numeric(12, 4), nullable=False),
        sa.Column("source_unit", sa.String(32)),
        sa.Column("normalized_price", sa.Numeric(12, 4)),
        sa.Column("normalized_unit", sa.String(32)),
        sa.Column("unit_status", sa.String(16), nullable=False),
        sa.Column("raw_artifact_id", BIGINT_PK, sa.ForeignKey("raw_artifact.id")),
        sa.Column(
            "first_seen_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column(
            "last_seen_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        *_timestamps(),
        sa.CheckConstraint(
            "source_price > 0", name="ck_price_observation_positive_source_price"
        ),
        sa.CheckConstraint(
            "unit_status IN ('unknown','verified','converted')",
            name="ck_price_observation_unit_status",
        ),
        sa.UniqueConstraint(
            "series_id", "quote_date", name="uq_price_observation_series_date"
        ),
    )
    op.create_index(
        "ix_price_observation_date_series",
        "price_observation",
        ["quote_date", "series_id"],
    )
    op.create_table(
        "price_revision",
        sa.Column("id", BIGINT_PK, primary_key=True),
        sa.Column(
            "observation_id",
            BIGINT_PK,
            sa.ForeignKey("price_observation.id"),
            nullable=False,
        ),
        sa.Column(
            "discovered_run_id",
            BIGINT_PK,
            sa.ForeignKey("ingest_run.id"),
            nullable=False,
        ),
        sa.Column("old_source_price", sa.Numeric(12, 4), nullable=False),
        sa.Column("new_source_price", sa.Numeric(12, 4), nullable=False),
        sa.Column("old_source_unit", sa.String(32)),
        sa.Column("new_source_unit", sa.String(32)),
        sa.Column(
            "discovered_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.CheckConstraint(
            "old_source_price > 0", name="ck_price_revision_positive_old_price"
        ),
        sa.CheckConstraint(
            "new_source_price > 0", name="ck_price_revision_positive_new_price"
        ),
    )
    op.create_table(
        "series_quality",
        sa.Column("id", BIGINT_PK, primary_key=True),
        sa.Column(
            "run_id",
            BIGINT_PK,
            sa.ForeignKey("ingest_run.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("series_id", BIGINT_PK, sa.ForeignKey("price_series.id"), nullable=False),
        sa.Column("record_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("first_date", sa.Date()),
        sa.Column("last_date", sa.Date()),
        sa.Column("missing_day_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("longest_gap_days", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("duplicate_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("conflict_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("isolated_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("distinct_price_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("price_change_count", sa.Integer(), nullable=False, server_default="0"),
        sa.UniqueConstraint("run_id", "series_id", name="uq_series_quality_run_series"),
    )


def downgrade() -> None:
    op.drop_table("series_quality")
    op.drop_table("price_revision")
    op.drop_index("ix_price_observation_date_series", table_name="price_observation")
    op.drop_table("price_observation")
    op.drop_table("raw_artifact")
    op.drop_table("ingest_run")
    op.drop_table("price_series")
    op.drop_table("herb_specification")
    op.drop_table("region")
    op.drop_table("market")
    op.drop_table("herb")
    op.drop_table("data_source")
