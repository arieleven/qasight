"""Runs of the test-writing pipeline (``test_writing_run``), for the cost and quality curve.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-04
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel.sql.sqltypes import AutoString

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

_JSON = sa.JSON().with_variant(JSONB(), "postgresql")


def upgrade() -> None:
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    # A database made by create_all after the model existed already has the table.
    if "test_writing_run" in tables:
        return
    op.create_table(
        "test_writing_run",
        sa.Column("id", AutoString(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("target", AutoString(length=1024), nullable=False),
        sa.Column("level", AutoString(length=32), nullable=False),
        sa.Column("tokens", sa.BigInteger(), nullable=False),
        sa.Column("quality", sa.Float(), nullable=True),
        sa.Column("baseline", sa.Float(), nullable=True),
        sa.Column("source", AutoString(length=16), nullable=False),
        sa.Column("data", _JSON, nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("test_writing_run", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_test_writing_run_created_at"), ["created_at"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("test_writing_run", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_test_writing_run_created_at"))
    op.drop_table("test_writing_run")
