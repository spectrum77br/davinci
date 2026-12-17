"""17/12/2026 — Pedidos › Devolução: o nome do cliente para a caixa de busca.

O Eduardo: a thatcher "tem que achar pelo nome", "e a devolução também". Cada item de
GET /api/pedidos-venda/devolucoes passa a trazer `cliente`, o `nome_destinatario` do pedido da peça
(o mesmo do Cliente da aba Pedidos), só para a busca da tela (pedidos2-devolucoes.js: não é coluna e
não vai no Excel). Nada mais do destinatário vem (documento, endereço, CEP, cidade). A cerca da
pessoa é a mesma de antes: a do administrador e a do grupo (a equipe corta, a tag do estoque não).

A tela: erp_local_tests/pedidos2-devolucoes-busca.cjs. Só dados FALSOS.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.models import BlingOrder, Devolution, StoreInfo, UserRole
from app.services import erp_acesso
from app.services.pricing import linhas_do_cadastro_leitura as leitura

pytestmark = pytest.mark.asyncio

ROTA = "/api/pedidos-venda/devolucoes"
RESOLVIDO = "545902"
DEZ = datetime(2026, 12, 5, 15, 0, tzinfo=UTC)
VER = {"devolucoes": {"view": True, "edit": False, "delete": False}}
# Os campos do item (o contrato da M-867) + o `cliente` de hoje; nenhum outro dado do destinatário.
CAMPOS = {
    "id",
    "pedido_bling",
    "bling_id",
    "pedido_marketplace",
    "cliente",
    "plataforma",
    "plataforma_codigo",
    "conta",
    "equipe",
    "centro_custo",
    "descricao",
    "codigo",
    "custo",
    "custo_dica",
    "data_devolucao",
    "dia_devolucao",
    "data_pedido",
    "situacao",
    "situacao_id",
    "financeiro",
    "financeiro_lancado_em",
    "pode_financeiro",
}
# O resto do destinatário, inventado: nada disso pode sair na resposta.
DESTINATARIO = {
    "documento_destinatario": "DOC-FALSO-0001",
    "cep_destino": "CEP-FALSO-99",
    "endereco_destino": "Rua de Mentira",
    "numero_destino": "NUM-FALSO-7",
    "complemento_destino": "Bloco Falso",
    "bairro_destino": "Bairro Inventado",
    "cidade_destino": "Cidade Falsa",
}


@pytest.fixture(autouse=True)
def estoque(monkeypatch):
    async def _buscar(transport=None):
        return (
            "Código;Descrição;Tipo;Situação;Custo inicial\ndg053;Celular Falso;simple;active;860,00"
        )

    monkeypatch.setattr(leitura, "buscar_produtos_do_erp", _buscar)


@pytest.fixture
async def admin(db, make_user, auth_as, monkeypatch):
    u = await make_user(role=UserRole.ADMIN, email=f"adm-{uuid4().hex[:6]}@davinci-test.com")
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({u.email}))
    auth_as(u)
    return u


def _bid(numero: str) -> int:
    return 26_000_000_000 + int(numero)


def _pedido(numero: str, **kw) -> BlingOrder:
    base = {
        "bling_id": _bid(numero),
        "numero": numero,
        "numeroloja": f"2612{numero}",
        "data": datetime(2026, 12, 1, 3, 0, tzinfo=UTC),
        "situacao": RESOLVIDO,
        "item_index": 0,
    }
    return BlingOrder(**{**base, **kw})


def _peca(numero: str, **kw) -> Devolution:
    base = {
        "conta": "Shopee Falsa",
        "condicao_produto": "Novo",
        "quantidade": 1,
        "sku": "dg053.sp",
        "pedido_bling": numero,
        "pedido_marketplace": f"2612{numero}",
        "created_at": DEZ,
    }
    return Devolution(**{**base, **kw})


async def _itens(client) -> list[dict]:
    r = await client.get(ROTA)
    assert r.status_code == 200, r.text
    return r.json()["itens"]


async def test_o_nome_do_cliente_vem_em_cada_peca_e_nada_mais_do_destinatario(client, db, admin):
    """Cada peça traz o nome do cliente do pedido DELA: as duas peças do pedido de dois itens, o
    número repetido entre anos (cada peça com o nome do pedido do ano dela), o nome com espaços em
    volta (sem eles) e o pedido sem nome (None)."""
    ano_passado = datetime(2025, 5, 1, tzinfo=UTC)
    celular, capa = _peca("300701"), _peca("300701", sku="a901", produtos="Capa Falsa")
    db.add_all(
        [
            # O pedido de dois itens: o nome se repete em cada linha do espelho.
            _pedido("300701", nome_destinatario="Édna Conceição Fictícia", **DESTINATARIO),
            _pedido(
                "300701",
                nome_destinatario="Édna Conceição Fictícia",
                item_index=1,
                item_codigo="a901",
                **DESTINATARIO,
            ),
            celular,
            capa,
            # O 300702 existe em 2025 (outro cliente) e em 2026: a peça é do de 2026.
            _pedido(
                "300702", bling_id=71, data=ano_passado, nome_destinatario="Nome Do Ano Passado"
            ),
            _pedido("300702", bling_id=72, nome_destinatario="  João Brandão Teste  "),
            _peca("300702"),
            _pedido("300703", nome_destinatario=None),
            _peca("300703"),
        ]
    )
    await db.commit()

    itens = await _itens(client)

    for item in itens:
        assert set(item) == CAMPOS
    por_peca = {i["id"]: i["cliente"] for i in itens}
    assert por_peca[str(celular.id)] == por_peca[str(capa.id)] == "Édna Conceição Fictícia"
    assert {(i["pedido_bling"], i["bling_id"], i["cliente"]) for i in itens} == {
        ("300701", _bid("300701"), "Édna Conceição Fictícia"),
        ("300702", 72, "João Brandão Teste"),
        ("300703", _bid("300703"), None),
    }
    texto = str(itens)
    assert "Nome Do Ano Passado" not in texto  # o pedido de um ano não dá nome ao do outro
    for valor in DESTINATARIO.values():
        assert valor not in texto


async def test_o_grupo_recebe_o_nome_e_a_cerca_continua_a_mesma(client, db, make_user, auth_as):
    """A thatcher (grupo com a linha Devoluções, tag `dv`, equipe 101) recebe o nome das peças que
    ela já via: as das lojas da equipe dela, de qualquer produto. O nome do pedido de loja de outra
    equipe não vem na resposta (nem o número). Sem equipe, todas, cada uma com o nome. Sem o
    Financeiro, como antes."""
    sufixo = uuid4().hex[:8]
    loja_101, loja_102 = f"91{sufixo}", f"92{sufixo}"
    dono = await make_user(role=UserRole.USER, permissions={})
    db.add_all(
        [
            StoreInfo(
                user_id=dono.id,
                platform="shopee",
                account_name=f"loja-a-{sufixo}",
                sales_team=101,
                bling_store_id=loja_101,
            ),
            StoreInfo(
                user_id=dono.id,
                platform="shopee",
                account_name=f"loja-b-{sufixo}",
                sales_team=102,
                bling_store_id=loja_102,
            ),
            _pedido(
                "300711",
                loja=loja_101,
                item_codigo="b030.18",
                nome_destinatario="Cliente Mala Falsa",
            ),
            _peca("300711", sku="b030.18"),
            _pedido(
                "300712",
                loja=loja_101,
                item_codigo="dg053.sp",
                nome_destinatario="Cliente Celular Falso",
            ),
            _peca("300712", sku="dg053.sp"),
            _pedido(
                "300713",
                loja=loja_102,
                item_codigo="dg053.dv",
                nome_destinatario="Cliente Outra Equipe",
            ),
            _peca("300713", sku="dg053.dv"),
        ]
    )
    thatcher = await make_user(role=UserRole.USER, permissions=VER)
    thatcher.stock_tags = ["dv"]
    thatcher.sales_teams = [101]
    await db.commit()
    auth_as(thatcher)

    r = await client.get(ROTA)
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["pode_financeiro"] is False
    assert sorted((i["pedido_bling"], i["cliente"]) for i in corpo["itens"]) == [
        ("300711", "Cliente Mala Falsa"),
        ("300712", "Cliente Celular Falso"),
    ]
    for item in corpo["itens"]:
        assert set(item) == CAMPOS
        assert (item["financeiro"], item["pode_financeiro"]) == (None, False)
    assert "Cliente Outra Equipe" not in r.text and "300713" not in r.text

    thatcher.sales_teams = None  # sem equipe: todas, a tag não tira nenhuma
    await db.commit()
    assert sorted((i["pedido_bling"], i["cliente"]) for i in await _itens(client)) == [
        ("300711", "Cliente Mala Falsa"),
        ("300712", "Cliente Celular Falso"),
        ("300713", "Cliente Outra Equipe"),
    ]


async def test_sem_a_linha_devolucoes_nem_a_lista_nem_o_nome(client, db, make_user, auth_as):
    """Quem não tem a linha Devoluções continua sem a lista (403): o nome não abre porta nova."""
    db.add_all([_pedido("300721", nome_destinatario="Cliente Fechado Falso"), _peca("300721")])
    so_pedidos = await make_user(
        role=UserRole.USER, permissions={"erp_pedidos": {"view": True, "edit": True}}
    )
    so_pedidos.stock_tags = ["pi"]
    await db.commit()
    for quem in (await make_user(role=UserRole.USER, permissions={}), so_pedidos):
        auth_as(quem)
        r = await client.get(ROTA)
        assert r.status_code == 403
        assert "Cliente Fechado Falso" not in r.text


async def test_o_nome_vem_de_qualquer_linha_do_pedido(client, db, admin):
    """A 1ª linha do pedido pode ter ficado sem o nome (o conserto dos nomes grava linha por linha):
    vale o de qualquer linha do mesmo pedido, como na tela Devoluções."""
    db.add_all(
        [
            _pedido("300731", nome_destinatario=None),
            _pedido(
                "300731",
                item_index=1,
                item_codigo="a901",
                nome_destinatario="Nome Da Segunda Linha",
            ),
            _peca("300731"),
        ]
    )
    await db.commit()

    assert [i["cliente"] for i in await _itens(client)] == ["Nome Da Segunda Linha"]


async def test_o_grupo_que_fecha_o_cliente_da_pedidos_nao_recebe_o_nome(
    client, db, make_user, auth_as, monkeypatch
):
    """A caixinha Cliente da Pedidos nos grupos vale aqui também (como o Total na janela da
    devolução): fechada, a lista vem inteira, igual, mas sem o nome; outra coluna fechada não tira
    o nome. No administrador o grupo não fecha nada."""
    db.add_all([_pedido("300741", nome_destinatario="Cliente Da Caixinha Falsa"), _peca("300741")])
    u = await make_user(role=UserRole.USER, permissions=VER)
    u.stock_tags = ["dv"]
    u.colunas_grupo = {"pedidos": {"ocultas": ["cliente"], "sem_layout": False}}
    await db.commit()
    auth_as(u)

    r = await client.get(ROTA)
    assert r.status_code == 200, r.text
    assert [(i["pedido_bling"], i["cliente"]) for i in r.json()["itens"]] == [("300741", None)]
    assert "Cliente Da Caixinha Falsa" not in r.text

    u.colunas_grupo = {"pedidos": {"ocultas": ["total", "cep"], "sem_layout": False}}
    await db.commit()
    assert [i["cliente"] for i in await _itens(client)] == ["Cliente Da Caixinha Falsa"]

    adm = await make_user(role=UserRole.ADMIN, email=f"adm-{uuid4().hex[:6]}@davinci-test.com")
    adm.colunas_grupo = {"pedidos": {"ocultas": ["cliente"], "sem_layout": False}}
    await db.commit()
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({adm.email}))
    auth_as(adm)
    assert [i["cliente"] for i in await _itens(client)] == ["Cliente Da Caixinha Falsa"]
