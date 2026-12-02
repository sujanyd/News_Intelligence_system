"""add oauth provider columns and security indexes to users

Revision ID: 0004_oauth_columns_and_indexes
Revises: 0003_auth_user_admin_tables
Create Date: 2026-12-02 08:05:00.000000

Safely idempotent so it succeeds both on brand-new databases migrating
from 0001 -> 0004 and on existing databases where OAuth columns were added.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0004_oauth_columns_and_indexes'
down_revision: Union[str, None] = '0003_auth_user_admin_tables'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _existing_columns(table_name: str) -> set[str]:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    return {col['name'] for col in insp.get_columns(table_name)}


def _existing_indexes(table_name: str) -> set[str]:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    return {idx['name'] for idx in insp.get_indexes(table_name)}


def upgrade() -> None:
    cols = _existing_columns('users')
    indexes = _existing_indexes('users')

    if 'auth_provider' not in cols:
        op.add_column(
            'users',
            sa.Column('auth_provider', sa.String(50), server_default='local', nullable=False),
        )
    if 'provider_user_id' not in cols:
        op.add_column(
            'users',
            sa.Column('provider_user_id', sa.String(255), nullable=True),
        )
    if 'avatar_url' not in cols:
        op.add_column(
            'users',
            sa.Column('avatar_url', sa.String(512), nullable=True),
        )

    if 'ix_users_provider_user_id' not in indexes:
        op.create_index('ix_users_provider_user_id', 'users', ['provider_user_id'], unique=False)
    if 'ix_users_account_status' not in indexes:
        op.create_index('ix_users_account_status', 'users', ['account_status'], unique=False)


def downgrade() -> None:
    indexes = _existing_indexes('users')
    cols = _existing_columns('users')

    if 'ix_users_account_status' in indexes:
        op.drop_index('ix_users_account_status', table_name='users')
    if 'ix_users_provider_user_id' in indexes:
        op.drop_index('ix_users_provider_user_id', table_name='users')

    if 'avatar_url' in cols:
        op.drop_column('users', 'avatar_url')
    if 'provider_user_id' in cols:
        op.drop_column('users', 'provider_user_id')
    if 'auth_provider' in cols:
        op.drop_column('users', 'auth_provider')
