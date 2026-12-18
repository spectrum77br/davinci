# ruff: noqa: S608 — o schema é o do teste (conftest), não do usuário.
"""M-809 (12/12/2026): a lista "contas_cadastro" de reference.sql, lida no banco de teste.

TODAS as contas de Cadastros › Contas (store_info), as ativas E as arquivadas, com a coluna
Integração (integration_id; nula quando a conta não está ligada), o código da loja (M-970:
bling_store_id, para o nome da conta em Pedidos) e o código de vínculo próprio (M-1005:
codigo_vinculo, em texto, para o pedido do ERP achar a conta sem código) — com e sem equipe.
As chaves são as da projeção do ERP (reference.FIELDS): nada de senha, e-mail, CNPJ ou endereço.
Só dados FALSOS; nenhuma rede.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.erp_local import reference as erp_reference
from app.models import Integration, IntegrationPlatform, StoreInfo
from tests.conftest import TEST_SCHEMA

pytestmark = pytest.mark.asyncio


def _consulta_contas_cadastro() -> str:
    sql = Path(erp_reference.__file__).with_name("reference.sql").read_text()
    m = re.search(r"'contas_cadastro',(\(SELECT .*?\) t\)),\n 'priorities'", sql, re.S)
    assert m, "a lista contas_cadastro sumiu de reference.sql"
    return "SELECT " + m.group(1).replace("davinci.", f'"{TEST_SCHEMA}".')


async def test_a_copia_traz_todas_as_contas_do_cadastro_com_a_integracao(
    db: AsyncSession, make_user
):
    dono = await make_user()
    carrefour = Integration(
        user_id=dono.id,
        platform=IntegrationPlatform("carrefour"),
        name="Carrefour Poofy",
        credentials=b"x",
    )
    db.add(carrefour)
    await db.flush()
    contas = [
        # Ligada pela coluna Integração, sem equipe (fora do contas_equipe).
        StoreInfo(
            user_id=dono.id,
            platform="carrefour",
            account_name="poofy",
            integration_id=carrefour.id,
            bling_store_id="206354372",
            email="nao-vai@exemplo.test",
            cnpj="00.000.000/0001-00",
        ),
        # Sem integração, com equipe; o nome com espaço no fim vem como está (o ERP tira).
        StoreInfo(user_id=dono.id, platform="mercadolivre", account_name="VR ", commercial_team=2),
        # Arquivada: vem, marcada.
        StoreInfo(
            user_id=dono.id,
            platform="shopee",
            account_name="antiga",
            archived_at=datetime(2026, 12, 1, tzinfo=UTC),
        ),
    ]
    db.add_all(contas)
    await db.commit()
    valor = (await db.execute(text(_consulta_contas_cadastro()))).scalar_one()
    linhas = json.loads(valor) if isinstance(valor, str) else valor
    assert all(set(r) == erp_reference.FIELDS["contas_cadastro"] for r in linhas)
    por_nome = {r["name"]: r for r in linhas}
    assert por_nome == {
        "poofy": {
            "id": str(contas[0].id),
            "platform": "carrefour",
            "name": "poofy",
            "integration_id": str(carrefour.id),
            "bling_store_id": "206354372",
            "codigo_vinculo": str(contas[0].codigo_vinculo),
            "archived": False,
        },
        "VR ": {
            "id": str(contas[1].id),
            "platform": "mercadolivre",
            "name": "VR ",
            "integration_id": None,
            "bling_store_id": None,
            "codigo_vinculo": str(contas[1].codigo_vinculo),
            "archived": False,
        },
        "antiga": {
            "id": str(contas[2].id),
            "platform": "shopee",
            "name": "antiga",
            "integration_id": None,
            "bling_store_id": None,
            "codigo_vinculo": str(contas[2].codigo_vinculo),
            "archived": True,
        },
    }
    assert [r["id"] for r in linhas] == sorted(r["id"] for r in linhas), "na ordem do id"
