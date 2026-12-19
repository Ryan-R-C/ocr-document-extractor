"""sistema que criou o processamento e a tarefa (autenticação por chave de API)

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-18 10:00:00

Coluna anulável: os registros anteriores (e os criados com API_AUTENTICACAO=false) ficam sem
sistema e nenhum sistema autenticado os enxerga. Como vivem no máximo o TTL (8 h / 16 h),
nada é preenchido retroativamente.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("processamentos", sa.Column("sistema", sa.String(length=64), nullable=True))
    op.add_column("tarefas_extracao", sa.Column("sistema", sa.String(length=64), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("tarefas_extracao") as tabela:
        tabela.drop_column("sistema")
    with op.batch_alter_table("processamentos") as tabela:
        tabela.drop_column("sistema")
