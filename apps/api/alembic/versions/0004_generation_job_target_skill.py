"""generation job target skill (explicit Skill identity for refinements)

Revision ID: 0004
Revises: 0003
"""
from alembic import op
import sqlalchemy as sa


revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('generation_jobs', sa.Column('target_skill_id', sa.String(length=32), nullable=True))


def downgrade() -> None:
    op.drop_column('generation_jobs', 'target_skill_id')
