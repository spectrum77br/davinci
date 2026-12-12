"""M-808 (11/12/2026, Prévia 146, 2 de 3): a coluna Nota da Pedidos.

Pedidos › Pedidos (ERP) ganhou a coluna "Nota" no grupo Envio do Layout, com o
XML e o PDF da NF PRODUTO: os MESMOS dados da Notas fiscais / Faturamento NF
(o `nf_produto` de /api/notas-fiscais/pos-vendas), casando pelo número do
pedido na plataforma. A rota POST /api/notas-fiscais/pos-vendas/notas-produto
recebe os números da página e devolve a NF produto de cada um. Mesma permissão
e mesma cerca de equipe do Pós Vendas; só leitura.

O cenário é o de test_notas_fiscais_equipes.py (envios em 02/06 e 03/06).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User, UserRole, UserStatus
from app.routers.notas_fiscais import _janelas_de_envio
from tests.test_notas_fiscais_equipes import (  # noqa: F401 — o cenário (fixture)
    _pos_vendas,
    cenario,
)

pytestmark = pytest.mark.asyncio

ROTA = "/api/notas-fiscais/pos-vendas/notas-produto"
# Os números na plataforma do cenário (numeroloja = "MK" + número do Bling).
TODOS_MK = ["MK874001", "MK874002", "MK874003", "MK874004", "MK874005", "MK874011", "MK874012"]


async def _notas(client: AsyncClient, numeros: list[str]) -> dict[str, dict]:
    r = await client.post(ROTA, json={"numeros": numeros})
    assert r.status_code == 200, r.text
    return r.json()["pedidos"]


async def test_nota_produto_e_a_mesma_do_pos_vendas(
    client: AsyncClient, auth_as: Callable[[User | None], None], cenario: dict
):
    auth_as(cenario["admin"])
    linhas = await _pos_vendas(client)
    notas = await _notas(client, TODOS_MK)
    # Exatamente os pedidos que têm NF produto no Pós Vendas, com a MESMA nota (id, número, emitente, CNPJ, via, XML guardado).
    esperado = {
        linha["pedido_marketplace"]: linha["nf_produto"]
        for linha in linhas.values()
        if linha["nf_produto"]
    }
    assert notas == esperado
    assert set(notas) == {"MK874001", "MK874002", "MK874004", "MK874012"}
    # A nota do coletor tem o XML guardado (o botão PDF); a do espelho do Bling sem o XML aqui, não.
    assert notas["MK874001"]["numero"] == "6001" and notas["MK874001"]["xml_guardado"] is True
    assert notas["MK874004"]["numero"] == "5004" and notas["MK874004"]["xml_guardado"] is False
    assert notas["MK874004"]["via"] == "cpf"
    assert notas["MK874004"]["emitente"] == "AVULSA" and notas["MK874004"]["cnpj"] == "33333333000133"
    # Sem NF produto (só a embalagem, ou nenhuma): fora da resposta (a célula mostra "—").
    assert "MK874003" not in notas and "MK874005" not in notas and "MK874011" not in notas


async def test_so_os_numeros_pedidos_e_numero_desconhecido_nao_quebra(
    client: AsyncClient, auth_as: Callable[[User | None], None], cenario: dict
):
    auth_as(cenario["admin"])
    assert set(await _notas(client, ["MK874001", "  MK874012 ", "NAO-EXISTE", ""])) == {
        "MK874001",
        "MK874012",
    }
    # O número do Bling não é o número na plataforma: não casa.
    assert await _notas(client, ["874001"]) == {}
    assert await _notas(client, []) == {}


async def test_cerca_de_equipe_e_permissao(
    client: AsyncClient,
    auth_as: Callable[[User | None], None],
    cenario: dict,
    db: AsyncSession,
):
    # A equipe só leva a nota dos pedidos dela — a MESMA que o admin vê.
    auth_as(cenario["admin"])
    do_admin = await _notas(client, TODOS_MK)
    auth_as(cenario["londres"])
    londres = await _notas(client, TODOS_MK)
    assert set(londres) == {"MK874001", "MK874004"}
    assert all(londres[k] == do_admin[k] for k in londres)
    auth_as(cenario["israel"])
    assert set(await _notas(client, TODOS_MK)) == {"MK874002", "MK874012"}
    auth_as(cenario["sem_loja"])
    assert await _notas(client, TODOS_MK) == {}
    # Sem a permissão Notas fiscais "ver": 403, nada sai.
    email = f"sem-nf-{uuid.uuid4().hex[:6]}@davinci-test.com"
    sem = User(
        open_id=f"email:{email}",
        email=email,
        name="sem nf",
        role=UserRole.USER,
        status=UserStatus.ACTIVE,
        permissions={"erp_pedidos": {"view": True}},
    )
    db.add(sem)
    await db.commit()
    await db.refresh(sem)
    auth_as(sem)
    r = await client.post(ROTA, json={"numeros": TODOS_MK})
    assert r.status_code == 403


async def test_teto_de_pedidos(
    client: AsyncClient, auth_as: Callable[[User | None], None], cenario: dict
):
    auth_as(cenario["admin"])
    r = await client.post(ROTA, json={"numeros": [f"X{i}" for i in range(201)]})
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "pedidos_demais"
    r = await client.post(ROTA, json={"numeros": [f"X{i}" for i in range(200)]})
    assert r.status_code == 200 and r.json() == {"pedidos": {}}


def test_janelas_de_envio():
    d = date
    assert _janelas_de_envio([]) == []
    assert _janelas_de_envio([d(2026, 6, 2), d(2026, 6, 3), d(2026, 6, 2)]) == [
        (d(2026, 6, 2), d(2026, 6, 3))
    ]
    # Mais de 3 dias de distância: duas leituras.
    assert _janelas_de_envio([d(2026, 6, 1), d(2026, 6, 10)]) == [
        (d(2026, 6, 1), d(2026, 6, 1)),
        (d(2026, 6, 10), d(2026, 6, 10)),
    ]
    # Dias seguidos por mais de 62 dias: corta no teto do Pós Vendas.
    seguidos = [d(2026, 1, 1).fromordinal(d(2026, 1, 1).toordinal() + i) for i in range(70)]
    janelas = _janelas_de_envio(seguidos)
    assert len(janelas) == 2
    assert all((ate - de).days <= 62 for de, ate in janelas)
    assert janelas[0][0] == d(2026, 1, 1) and janelas[-1][1] == seguidos[-1]
