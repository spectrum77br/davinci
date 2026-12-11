"""M-696 (10/12/2026) — Pedidos › coluna Reembolso: o valor do conserto digitado no lançamento
Manutenção da Devolução (`devolutions.custo_manutencao`), lido sempre de lá
(`routers/pedido_reembolso.py`). Só leitura, só banco.

M-751 (11/12/2026): a coluna passa a ser a soma COM SINAL dos reembolsos do pedido. Antes da virada
(a migração dos antigos), o custo da Manutenção entra daqui como débito (negativo), com `n`; depois
dela, ele é linha da tabela nova (tests/test_reembolsos_m748_m751.py).
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.models import Devolution, UserRole
from app.services import erp_acesso

ROTA = "/api/pedidos-venda/reembolso"
CONTA = "Shopee Inova"


@pytest.fixture
async def harry(db, make_user, auth_as, monkeypatch):
    """Administrador liberado no ERP: vê o Pedidos inteiro."""
    u = await make_user(role=UserRole.ADMIN, email="harry@davinci-test.com")
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({u.email}))
    auth_as(u)
    return u


def _lanc(bling, marketplace, condicao="Manutenção", custo=None):
    return Devolution(
        pedido_bling=bling,
        pedido_marketplace=marketplace,
        conta=CONTA,
        condicao_produto=condicao,
        custo_manutencao=custo,
    )


async def test_o_reembolso_e_o_valor_digitado_no_lancamento_manutencao(client, db, harry):
    db.add_all(
        [
            # O exemplo da prévia: 70,00 no 2000018509205724; o 587417757030843409 sem valor ("—").
            _lanc("313500", "2000018509205724", custo=70.0),
            _lanc("313501", "587417757030843409"),
            # Outra condição não entra, mesmo com o campo preenchido (lançamento que mudou de condição).
            _lanc("313502", "261118JER9PARJ", condicao="Novo", custo=50.0),
            # Duas peças com o técnico no mesmo pedido: a soma dos valores digitados.
            _lanc("313503", "261103A8GSPSH6", custo=100.0),
            _lanc("313503", "261103A8GSPSH6", custo=20.5),
            _lanc("313503", "261103A8GSPSH6"),
            # Sem o número do sistema: a chave é o do marketplace. Condição com espaço sobrando.
            _lanc(None, "261119P0T83BCG", condicao=" Manutenção ", custo=30.0),
            # M-751: zero digitado não é reembolso (a coluna mostra "—").
            _lanc("313505", "261026K38S60YH", custo=0.0),
            # Sem pedido nenhum: não há linha da lista para ele.
            _lanc(None, None, custo=15.0),
        ]
    )
    await db.commit()

    r = await client.post(
        ROTA,
        json={
            "numeros": [
                "313500",
                " 313501 ",
                "313502",
                "313503",
                "261119P0T83BCG",
                "313505",
                "999999",
                "",
            ]
        },
    )

    assert r.status_code == 200, r.text
    assert r.json() == {
        "pedidos": {
            "313500": {
                "valor": -70.0,
                "n": 1,
                "pedido_bling": "313500",
                "pedido_marketplace": "2000018509205724",
            },
            "313503": {
                "valor": -120.5,
                "n": 2,
                "pedido_bling": "313503",
                "pedido_marketplace": "261103A8GSPSH6",
            },
            "261119P0T83BCG": {
                "valor": -30.0,
                "n": 1,
                "pedido_bling": None,
                "pedido_marketplace": "261119P0T83BCG",
            },
        }
    }
    # Pelo número do marketplace o pedido também é achado (a lista tem os dois); a chave segue a do sistema.
    pelo_marketplace = (await client.post(ROTA, json={"numeros": ["2000018509205724"]})).json()
    assert list(pelo_marketplace["pedidos"]) == ["313500"]
    # `null`: todos os pedidos com valor (o Excel da lista filtrada).
    todos = (await client.post(ROTA, json={"numeros": None})).json()["pedidos"]
    assert sorted(todos) == ["261119P0T83BCG", "313500", "313503"]
    assert (await client.post(ROTA, json={})).json()["pedidos"] == todos
    # Vazio e limite.
    assert (await client.post(ROTA, json={"numeros": []})).json() == {"pedidos": {}}
    assert (await client.post(ROTA, json={"numeros": ["", "  "]})).json() == {"pedidos": {}}
    assert (await client.post(ROTA, json={"numeros": ["1"] * 401})).status_code == 422
    assert (await client.post(ROTA, json={"numeros": ["1" * 61]})).status_code == 422


async def test_o_valor_novo_vem_na_proxima_leitura_e_nada_e_gravado(client, db, harry):
    """Sem cópia no pedido: o que a Devolução (ou a Manutenção) grava aparece na leitura seguinte
    (o Atualizar da tela); apagar o valor volta ao "—"."""
    lanc = _lanc("313600", "587417757030843409")
    db.add(lanc)
    await db.commit()
    corpo = {"numeros": ["313600"]}
    assert (await client.post(ROTA, json=corpo)).json() == {"pedidos": {}}
    lanc.custo_manutencao = 150.0
    await db.commit()
    assert (await client.post(ROTA, json=corpo)).json()["pedidos"]["313600"]["valor"] == -150.0
    lanc.custo_manutencao = None
    await db.commit()
    assert (await client.post(ROTA, json=corpo)).json() == {"pedidos": {}}
    # A leitura não mexe no lançamento.
    lanc.custo_manutencao = 150.0
    await db.commit()
    antes = (await db.execute(select(Devolution.updated_at).where(Devolution.id == lanc.id))).one()
    assert (await client.post(ROTA, json=corpo)).status_code == 200
    depois = (await db.execute(select(Devolution.updated_at).where(Devolution.id == lanc.id))).one()
    assert depois == antes


async def test_so_quem_ve_o_pedidos_inteiro_le_o_reembolso(client, db, make_user, auth_as):
    """A mesma régua da coluna Status: quem não entra no ERP não lê por fora, e o Pedidos de
    consulta dos grupos (erp_pedidos) não tem esta coluna."""
    db.add(_lanc("313700", "2000018509205724", custo=70.0))
    await db.commit()
    auth_as(await make_user(role=UserRole.ADMIN, email="fora@davinci-test.com"))
    r = await client.post(ROTA, json={"numeros": ["313700"]})
    assert r.status_code == 403 and r.json()["detail"] == {"code": "erp_sem_acesso"}
    consulta = await make_user(
        role=UserRole.USER,
        email="consulta@davinci-test.com",
        permissions={"erp_pedidos": {"view": True, "edit": False, "delete": False}},
    )
    consulta.stock_tags = ["pi"]  # o Pedidos de consulta só abre com tag de estoque
    await db.commit()
    auth_as(consulta)
    assert erp_acesso.ve_pedidos(consulta)
    r = await client.post(ROTA, json={"numeros": ["313700"]})
    assert r.status_code == 403 and r.json()["detail"] == {"code": "erp_sem_acesso"}
