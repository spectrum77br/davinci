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
from datetime import UTC, date, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User, UserRole, UserStatus
from app.routers import notas_fiscais as nf_router
from app.routers.notas_fiscais import _janelas_de_envio
from tests.test_notas_fiscais_equipes import (  # noqa: F401 — o cenário (fixture)
    _DIA,
    CPF_A,
    LOJA_LONDRES,
    _coletada,
    _pedido,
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
    assert r.status_code == 200 and r.json() == {"pedidos": {}, "por_bling": {}, "sem_leitura": []}


def test_janelas_de_envio():
    d = date
    assert _janelas_de_envio([]) == []
    assert _janelas_de_envio([d(2026, 6, 2), d(2026, 6, 3), d(2026, 6, 2)]) == [
        (d(2026, 6, 2), d(2026, 6, 3))
    ]
    # Até 13 dias (as notas lidas de uma e da outra se tocam): uma leitura só.
    assert _janelas_de_envio([d(2026, 6, 1), d(2026, 6, 14)]) == [(d(2026, 6, 1), d(2026, 6, 14))]
    # Mais de 13 dias de distância: duas leituras.
    assert _janelas_de_envio([d(2026, 6, 1), d(2026, 6, 15)]) == [
        (d(2026, 6, 1), d(2026, 6, 1)),
        (d(2026, 6, 15), d(2026, 6, 15)),
    ]
    # Dias seguidos por mais de 62 dias: corta no teto do Pós Vendas.
    seguidos = [d(2026, 1, 1).fromordinal(d(2026, 1, 1).toordinal() + i) for i in range(70)]
    janelas = _janelas_de_envio(seguidos)
    assert len(janelas) == 2
    assert all((ate - de).days <= 62 for de, ate in janelas)
    assert janelas[0][0] == d(2026, 1, 1) and janelas[-1][1] == seguidos[-1]


async def test_reenvio_cada_pedido_do_bling_com_a_sua_nota(
    client: AsyncClient,
    auth_as: Callable[[User | None], None],
    cenario: dict,
    db: AsyncSession,
):
    """Revisão da M-808: o mesmo número na plataforma em dois pedidos do Bling
    (reenvio, ou pedido dividido), cada um com a sua NF produto. `por_bling`
    traz a de cada um; `pedidos` não escolhe uma ao acaso (fica sem o número)."""
    primeiro = _pedido("874031", LOJA_LONDRES, "111.222.333-44", 90)
    reenvio = _pedido("874032", LOJA_LONDRES, "111.222.333-44", 90, envio=_DIA + timedelta(days=20))
    # Os dois no mesmo número na plataforma.
    primeiro.numeroloja = reenvio.numeroloja = "MKDUP31"
    db.add_all(
        [
            primeiro,
            reenvio,
            _coletada(
                "6031",
                pedido="874031",
                cpf=CPF_A,
                valor=90,
                emissao=datetime(2026, 6, 1, 14, tzinfo=UTC),
            ),
            _coletada(
                "6032",
                pedido="874032",
                cpf=CPF_A,
                valor=90,
                emissao=datetime(2026, 6, 21, 14, tzinfo=UTC),
            ),
        ]
    )
    await db.commit()
    auth_as(cenario["admin"])
    r = await client.post(ROTA, json={"numeros": ["MKDUP31", "MK874001"]})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["por_bling"]["874031"]["numero"] == "6031"
    assert corpo["por_bling"]["874032"]["numero"] == "6032"
    assert "MKDUP31" not in corpo["pedidos"]
    # O reenvio que ainda não saiu (sem dia de envio): o número na plataforma
    # também não vai em `pedidos` (a linha dele não herda a nota do original).
    original = _pedido("874035", LOJA_LONDRES, "111.222.333-44", 90)
    novo = _pedido("874036", LOJA_LONDRES, "111.222.333-44", 90)
    original.numeroloja = novo.numeroloja = "MKDUP35"
    novo.em_andamento_data = None
    db.add_all(
        [
            original,
            novo,
            _coletada(
                "6035",
                pedido="874035",
                cpf=CPF_A,
                valor=90,
                emissao=datetime(2026, 6, 1, 15, tzinfo=UTC),
            ),
        ]
    )
    await db.commit()
    r = await client.post(ROTA, json={"numeros": ["MKDUP35"]})
    assert r.json()["por_bling"]["874035"]["numero"] == "6035"
    assert r.json()["pedidos"] == {}
    # O pedido de um só pedido do Bling continua nos dois.
    assert corpo["pedidos"]["MK874001"]["numero"] == "6001"
    assert corpo["por_bling"]["874001"] == corpo["pedidos"]["MK874001"]
    assert corpo["sem_leitura"] == []


async def test_teto_de_leituras(
    client: AsyncClient,
    auth_as: Callable[[User | None], None],
    cenario: dict,
    monkeypatch: pytest.MonkeyPatch,
):
    """Envios espalhados demais: só as leituras mais recentes; os pedidos das
    outras vêm em `sem_leitura` (nada de nota errada)."""
    leituras: list[tuple[date, date]] = []
    montar = nf_router.montar_pos_vendas

    async def contando(session, de, ate, **kw):
        leituras.append((de, ate))
        return await montar(session, de, ate, **kw)

    monkeypatch.setattr(nf_router, "montar_pos_vendas", contando)
    monkeypatch.setattr(nf_router, "_NOTAS_PRODUTO_MAX_JANELAS", 0)
    auth_as(cenario["admin"])
    r = await client.post(ROTA, json={"numeros": TODOS_MK})
    assert r.status_code == 200, r.text
    assert r.json() == {"pedidos": {}, "por_bling": {}, "sem_leitura": sorted(TODOS_MK)}
    assert leituras == []
    # A cerca de equipe vale também aqui: o pedido de outra equipe não aparece.
    auth_as(cenario["londres"])
    r = await client.post(ROTA, json={"numeros": TODOS_MK})
    assert r.json()["sem_leitura"] == ["MK874001", "MK874004", "MK874005", "MK874011"]
    auth_as(cenario["sem_loja"])
    r = await client.post(ROTA, json={"numeros": TODOS_MK})
    assert r.json() == {"pedidos": {}, "por_bling": {}, "sem_leitura": []}
    auth_as(cenario["admin"])
    monkeypatch.setattr(nf_router, "_NOTAS_PRODUTO_MAX_JANELAS", 8)
    r = await client.post(ROTA, json={"numeros": TODOS_MK})
    assert r.json()["sem_leitura"] == [] and len(leituras) == 1
