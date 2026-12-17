"""17/12/2026 (Eduardo: "a thatcher precisa ver o botão iniciar, ela que vai fazer a devolução", "o
grupo dela no caso"). A devolução pela tela Pedidos (o "Iniciar" da coluna Devolução e a janela
"Devolução do pedido N" da M-836) passa a ser de quem tem a linha Devoluções nos grupos:

- "editar" + o Pedidos dos grupos: o Iniciar (`pode_iniciar` da expedição), a prévia com `pode` e
  o Salvar; "ver": só a prévia, sem salvar; sem a linha: nada (403);
- só pedido de loja da equipe da pessoa (o mais novo com o número); fora: 404, como o inexistente;
- na lista de consulta, o pedido em Aguardando Devolução da equipe aparece mesmo sem item das tags
  do estoque da pessoa (a chave `sem_tag_nas_situacoes` da cerca, que o ERP aplica);
- as listas de Cadastros do produto que veio (o Perdimento) abrem para quem faz a devolução.

Só dados FALSOS.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.erp_local import store_sales_filtros as filtros
from app.models import BlingOrder, StoreInfo, UserRole
from app.services import devolucao_pecas as dp
from app.services import pedidos_consulta, produto_incluir

AGUARDANDO, EM_ABERTO = "83957", "6"
EDITAR = {"view": True, "edit": True, "delete": False}
VER = {"view": True, "edit": False, "delete": False}
PEDIDOS = {"view": True, "edit": False, "delete": False}


def _bid(numero: str, extra: int = 0) -> int:
    return 26_000_000_000 + int(numero) * 10 + extra


def _pedido(numero: str, loja: str, situacao: str = AGUARDANDO, **kw) -> BlingOrder:
    base = {
        "bling_id": _bid(numero),
        "numero": numero,
        "numeroloja": f"2612{numero}",
        "data": datetime(2026, 12, 10, 3, 0, tzinfo=UTC),
        "situacao": situacao,
        "item_index": 0,
        "loja": loja,
        "item_codigo": "dg053.sp",
    }
    return BlingOrder(**{**base, **kw})


@pytest.fixture
async def lojas(db, make_user):
    sufixo = uuid4().hex[:8]
    loja_101, loja_102 = f"81{sufixo}", f"82{sufixo}"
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
        ]
    )
    await db.commit()
    return loja_101, loja_102


async def _pessoa(db, make_user, devolucoes: dict | None, *, equipes=(101,), tags=("dv",)):
    permissoes: dict = {"erp_pedidos": PEDIDOS}
    if devolucoes is not None:
        permissoes["devolucoes"] = devolucoes
    u = await make_user(role=UserRole.USER, permissions=permissoes)
    u.stock_tags = list(tags)
    u.sales_teams = list(equipes)
    await db.commit()
    return u


@pytest.fixture
def janela(monkeypatch):
    """A prévia e o Salvar de verdade leem o Estoque (o ERP): aqui só se vê quem chega neles."""
    chamadas: list[tuple] = []

    async def _previa(session, numero, *, pode, eu=None):
        chamadas.append(("previa", numero, pode))
        return {"numero": numero, "pode_salvar": pode, "total": 358.0}

    async def _salvar(session, numero, corpo, *, chave, user, retomar=None):
        chamadas.append(("salvar", numero, chave))
        return {"numero": numero, "repetido": False}

    monkeypatch.setattr(dp, "previa", _previa)
    monkeypatch.setattr(dp, "salvar", _salvar)
    return chamadas


def _url(numero: str) -> str:
    return f"/api/pedidos-venda/{numero}/devolucao"


async def _salvar(client, numero: str):
    return await client.post(
        _url(numero),
        json={"chegou": True, "pecas": []},
        headers={"Idempotency-Key": f"teste-{uuid4().hex}"},
    )


async def test_quem_faz_a_devolucao_pelo_grupo(db, make_user):
    editar = await _pessoa(db, make_user, EDITAR)
    ver = await _pessoa(db, make_user, VER)
    sem = await _pessoa(db, make_user, None)
    assert pedidos_consulta.faz_devolucao(editar) is True
    assert pedidos_consulta.ve_devolucao(editar) is True
    assert pedidos_consulta.faz_devolucao(ver) is False
    assert pedidos_consulta.ve_devolucao(ver) is True
    assert pedidos_consulta.faz_devolucao(sem) is False
    assert pedidos_consulta.ve_devolucao(sem) is False
    assert pedidos_consulta.situacoes_sem_tag(editar) == [AGUARDANDO]
    assert pedidos_consulta.situacoes_sem_tag(ver) == [AGUARDANDO]
    assert pedidos_consulta.situacoes_sem_tag(sem) == []
    # Devoluções sem o Pedidos dos grupos: não lê os pedidos, não faz a devolução por eles.
    so_devolucoes = await make_user(role=UserRole.USER, permissions={"devolucoes": EDITAR})
    so_devolucoes.stock_tags = ["dv"]
    await db.commit()
    assert pedidos_consulta.faz_devolucao(so_devolucoes) is False
    assert pedidos_consulta.ve_devolucao(so_devolucoes) is False


async def test_a_janela_abre_e_salva_so_o_pedido_da_equipe(
    client, db, make_user, auth_as, lojas, janela
):
    loja_101, loja_102 = lojas
    db.add_all(
        [
            _pedido("400101", loja_101),
            _pedido("400102", loja_102),
            # O número se repete entre anos: vale o pedido mais novo (o de 2026, de outra equipe).
            _pedido(
                "400103",
                loja_101,
                bling_id=_bid("400103", 1),
                data=datetime(2025, 3, 1, tzinfo=UTC),
            ),
            _pedido("400103", loja_102, bling_id=_bid("400103", 2)),
            # O mais novo é da equipe, mas o de 2025 é de outra: a janela misturaria as peças.
            _pedido(
                "400104",
                loja_102,
                bling_id=_bid("400104", 1),
                data=datetime(2025, 3, 1, tzinfo=UTC),
            ),
            _pedido("400104", loja_101, bling_id=_bid("400104", 2)),
        ]
    )
    await db.commit()
    thatcher = await _pessoa(db, make_user, EDITAR)
    auth_as(thatcher)

    r = await client.get(_url("400101"))
    assert r.status_code == 200, r.text
    assert r.json()["pode_salvar"] is True
    r = await _salvar(client, "400101")
    assert r.status_code == 200, r.text
    assert [c[:2] for c in janela] == [("previa", "400101"), ("salvar", "400101")]

    janela.clear()
    for numero in ("400102", "400103"):
        assert (await client.get(_url(numero))).status_code == 404
        r = await _salvar(client, numero)
        assert r.status_code == 404
        assert r.json()["detail"]["code"] == "pedido_nao_encontrado"
    assert (await client.get(_url("400104"))).status_code == 409
    r = await _salvar(client, "400104")
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "numero_de_outra_equipe"
    assert janela == []  # nada chegou ao serviço

    # Sem equipe: todas as lojas.
    janela.clear()
    auth_as(await _pessoa(db, make_user, EDITAR, equipes=()))
    assert (await client.get(_url("400102"))).status_code == 200
    assert (await _salvar(client, "400103")).status_code == 200
    assert [c[:2] for c in janela] == [("previa", "400102"), ("salvar", "400103")]


async def test_so_ver_le_a_previa_sem_salvar_e_sem_a_linha_nada(
    client, db, make_user, auth_as, lojas, janela
):
    loja_101, _ = lojas
    db.add(_pedido("400201", loja_101))
    await db.commit()

    auth_as(await _pessoa(db, make_user, VER))
    r = await client.get(_url("400201"))
    assert r.status_code == 200, r.text
    assert r.json()["pode_salvar"] is False
    r = await _salvar(client, "400201")
    assert r.status_code == 403
    assert r.json()["detail"]["code"] == "sem_permissao"

    auth_as(await _pessoa(db, make_user, None))
    assert (await client.get(_url("400201"))).status_code == 403
    assert (await _salvar(client, "400201")).status_code == 403
    assert [c[0] for c in janela] == ["previa"]


async def test_o_iniciar_da_coluna_devolucao_vem_do_grupo(client, db, make_user, auth_as):
    for devolucoes, esperado in ((EDITAR, True), (VER, False), (None, False)):
        auth_as(await _pessoa(db, make_user, devolucoes))
        r = await client.post("/api/pedidos-venda/expedicao", json={"numeros": []})
        assert r.status_code == 200, r.text
        assert r.json()["pode_iniciar"] is esperado, devolucoes


async def test_a_cerca_da_lista_nao_corta_pela_tag_o_aguardando_devolucao(db, make_user, lojas):
    loja_101, loja_102 = lojas
    db.add_all(
        [
            _pedido("400301", loja_101),  # Aguardando Devolução da equipe, item fora da tag dv
            _pedido("400302", loja_101, situacao=EM_ABERTO),  # outra situação: a tag corta
            _pedido("400303", loja_102),  # de outra equipe
            _pedido("400304", loja_101, item_codigo="dg053.dv", situacao=EM_ABERTO),  # na tag
            # Aguardando em 2025, Em aberto agora: vale o mais novo.
            _pedido(
                "400305",
                loja_101,
                bling_id=_bid("400305", 1),
                data=datetime(2025, 3, 1, tzinfo=UTC),
            ),
            _pedido("400305", loja_101, bling_id=_bid("400305", 2), situacao=EM_ABERTO),
        ]
    )
    await db.commit()
    numeros = ["400301", "400302", "400303", "400304", "400305"]

    thatcher = await _pessoa(db, make_user, VER)
    cerca = await pedidos_consulta.cerca(db, thatcher)
    assert cerca["sem_tag_nas_situacoes"] == [AGUARDANDO]
    assert cerca["tags"] is not None and cerca["equipes"] is not None
    # Só a coluna Devolução (a expedição) solta a tag; as rotas que mudam o pedido seguem com ela.
    assert await pedidos_consulta.numeros_na_cerca(db, thatcher, numeros) == ["400304"]
    assert await pedidos_consulta.numeros_na_cerca(db, thatcher, numeros, para_devolucao=True) == [
        "400301",
        "400304",
    ]

    outro = await _pessoa(db, make_user, None)
    assert "sem_tag_nas_situacoes" not in await pedidos_consulta.cerca(db, outro)
    assert await pedidos_consulta.numeros_na_cerca(db, outro, numeros) == ["400304"]
    assert await pedidos_consulta.numeros_na_cerca(db, outro, numeros, para_devolucao=True) == [
        "400304"
    ]


def test_o_erp_aplica_a_situacao_sem_tag(monkeypatch):
    vistos: list[str] = []

    def _tag(sku, cerca):
        vistos.append(sku)
        return False  # nenhum item nas tags da pessoa

    monkeypatch.setattr(filtros, "_sku_within", _tag)
    linha = {
        "equipe": "1",
        "bling_situation": 83957,
        "channel": "shopee",
        "bling_skus": ["dg053.sp"],
        "skus": ["dg053.sp"],
        "registros": (),
    }
    cerca = filtros._fence(
        {"tags": ["dv"], "equipes": ["1"], "sem_tag_nas_situacoes": [AGUARDANDO]}
    )
    assert filtros.within(linha, cerca) is True
    assert vistos == []  # a tag nem foi olhada
    assert filtros.within({**linha, "equipe": "2"}, cerca) is False  # a equipe corta
    assert filtros.within({**linha, "bling_situation": 6}, cerca) is False  # a tag corta
    # A cerca de antes (sem a chave) e a das situações do armazém continuam cortando.
    assert filtros.within(linha, filtros._fence({"tags": ["dv"], "equipes": ["1"]})) is False
    armazem = {"tags": ["dv"], "equipes": None, "situacoes": [EM_ABERTO]}
    assert (
        filtros.within(linha, filtros._fence({**armazem, "sem_tag_nas_situacoes": [AGUARDANDO]}))
        is False
    )
    with pytest.raises(Exception):  # noqa: B017, PT011
        filtros._fence({"tags": ["dv"], "sem_tag_nas_situacoes": ["abc"]})


async def test_as_listas_do_produto_que_veio_para_quem_faz_a_devolucao(
    client, db, make_user, auth_as, monkeypatch
):
    async def _opcoes(session):
        return {"cores": [], "condicoes": [], "centros": []}

    monkeypatch.setattr(produto_incluir, "opcoes", _opcoes)
    auth_as(await _pessoa(db, make_user, EDITAR))
    assert (await client.get("/api/produtos-incluir/opcoes")).status_code == 200
    auth_as(await _pessoa(db, make_user, VER))
    assert (await client.get("/api/produtos-incluir/opcoes")).status_code == 403
    auth_as(await make_user(role=UserRole.ADMIN))
    assert (await client.get("/api/produtos-incluir/opcoes")).status_code == 200


async def test_o_total_que_o_grupo_fecha_nao_vem_na_previa(
    client, db, make_user, auth_as, lojas, janela, monkeypatch
):
    loja_101, _ = lojas
    db.add(_pedido("400401", loja_101))
    await db.commit()
    thatcher = await _pessoa(db, make_user, EDITAR)
    auth_as(thatcher)
    assert (await client.get(_url("400401"))).json()["total"] == 358.0

    from app.services import acesso_colunas

    real = acesso_colunas.campos_cortados

    def _fecha_total(user, tabela):
        return frozenset({"total"}) if tabela == "pedidos" else real(user, tabela)

    monkeypatch.setattr(acesso_colunas, "campos_cortados", _fecha_total)
    r = await client.get(_url("400401"))
    assert r.status_code == 200, r.text
    assert r.json()["total"] is None
