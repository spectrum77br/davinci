"""M-551 (06/12/2026): Cadastros › Produtos categoria, condições, cor, composição, modelo e Tag de
envio — excluir vários de uma vez (POST /api/produto-cadastros/excluir-varios, a peça da M-550).

Os TESTES do pedido, só com linhas criadas e apagadas pelo próprio teste (banco descartável) e o ERP
falso (monkeypatch; nenhuma rede):
(b) duas cores de teste saem; o Histórico registra cada uma como a exclusão de um item de hoje;
(c) cor de produto em Excluídos + cor livre: a livre sai, a usada é recusada (com a frase de hoje)
    e fica; a Categoria usada só por produto em Excluídos também é recusada (e o lápis, como antes);
(d) o mesmo com o Modelo (escolhido ou digitado no cadastro com o mesmo nome) e a Composição
    (reconhecida pelo código de um kit em Excluídos), também no DELETE de um só;
(e) tag em uso: o "só conferir" mostra a contagem; sem a confirmação da janela, recusada; com a
    contagem que mudou, recusada; com a MESMA contagem, sai; tag no cadastro de um produto, recusada
    mesmo confirmada;
(f) Novo e Salvado recusados ("condição fixa do sistema" na janela);
(g) 1.001 ids recusam tudo; id de cor como tag, recusado; Categoria de venda fora; sem ser
    administrador, a rota recusa e nada sai.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.models import (
    CentroCusto,
    HistoricoAlteracao,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    ProdutoRegraCondicao,
    UserRole,
)
from app.security.jwt import issue_session_token
from app.services import categorias_venda as cv
from app.services import produto_cadastros as svc
from app.services.excluir_varios import LIMITE, MOTIVO_LIMITE

pytestmark = pytest.mark.asyncio

LOTE = "/api/produto-cadastros/excluir-varios"
CHAVES = {
    "categoria": "Categoria",
    "composicao": "Composição",
    "condicao": "Condição",
    "cor": "Cor",
    "modelo": "Modelo",
    "tag_envio": "Tag de envio",
}


@pytest.fixture
async def cena(db):
    """Os seis tipos das sub-abas e um centro de custo de teste."""
    tipos = {k: ProdutoCadastroTipo(nome=n, chave=k) for k, n in CHAVES.items()}
    centro = CentroCusto(nome="Centro Teste M551")
    db.add_all([*tipos.values(), centro])
    await db.commit()
    return {"tipo": tipos, "centro": centro}


async def _cad(db, cena, chave: str, nome: str, **extra) -> ProdutoCadastro:
    if chave in ("categoria", "composicao", "modelo"):
        extra.setdefault("centro_custo_id", cena["centro"].id)
    c = ProdutoCadastro(tipo_id=cena["tipo"][chave].id, nome=nome, **extra)
    db.add(c)
    await db.commit()
    return c


@pytest.fixture
def erp(monkeypatch):
    """ERP falso: `hoje` = as contagens sem os produtos em Excluídos; `todos` = com eles
    ("com_excluidos"). `kits_todos` = os kits que só aparecem contando Excluídos."""
    estado = {
        "hoje": {"categories": {}, "tags": {}},
        "todos": {"categories": {}, "tags": {}},
        "kits_todos": [],
        "fora": False,
        "antigo": False,  # o ERP de antes da M-551 (não conta os Excluídos)
    }

    def _parte(c: dict, tags, kits: list | None) -> dict:
        out = {
            "products": 0,
            "categories": dict(c["categories"]),
            "without_category": 0,
            "tags": {t: c["tags"].get(t, 0) for t in tags or []},
        }
        if kits is not None:
            out["kits"] = kits
        return out

    async def falso(tags=None, kits=False):
        if estado["fora"]:
            return None
        hoje = _parte(estado["hoje"], tags, [] if kits else None)
        if estado["antigo"]:
            return {**hoje, "com_excluidos": None}  # como uso_no_erp marca o ERP antigo
        todos = _parte(estado["todos"], tags, list(estado["kits_todos"]) if kits else None)
        return {**hoje, "com_excluidos": todos}

    monkeypatch.setattr(svc, "uso_no_erp", falso)
    return estado


async def _admin(make_user, auth_as):
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    return u


async def _lote(client, cena, chave: str, ids, **extra) -> dict:
    corpo = {"tipo_id": str(cena["tipo"][chave].id), "ids": [str(i) for i in ids], **extra}
    r = await client.post(LOTE, json=corpo)
    assert r.status_code == 200, r.text
    return r.json()


async def _existe(db, cad_id) -> bool:
    q = select(ProdutoCadastro.id).where(ProdutoCadastro.id == cad_id)
    return (await db.execute(q.execution_options(populate_existing=True))).first() is not None


def _motivos(r: dict) -> dict[str, str]:
    return {x["id"]: x["motivo"] for x in r["recusados"]}


# ================================================================ (b) duas cores de teste


async def test_b_duas_cores_saem_e_o_historico_e_o_da_exclusao_de_um(client, db, make_user, cena):
    """Entra pelo login de verdade (o cookie): é ele que diz ao Histórico quem é a pessoa."""
    eu = await make_user(role=UserRole.ADMIN)
    token, _, _ = issue_session_token(sub=eu.open_id, role=eu.role.value)
    client.cookies.set(get_settings().cookie_name, token)
    a = await _cad(db, cena, "cor", "Azul Teste M551")
    b = await _cad(db, cena, "cor", "Azul Escuro Teste M551")
    um = await _cad(db, cena, "cor", "Cinza Teste M551")

    # Hoje: a lixeira de um item registra a exclusão no Histórico.
    r = await client.delete(f"/api/produto-cadastros/{um.id}")
    assert r.status_code == 204, r.text

    conf = await _lote(client, cena, "cor", [a.id, b.id], so_conferir=True)
    assert conf == {"detalhes": {str(a.id): "sem uso", str(b.id): "sem uso"}, "recusados": []}
    assert await _existe(db, a.id) and await _existe(db, b.id), "conferir nunca apaga"

    r = await _lote(client, cena, "cor", [a.id, b.id])
    assert r == {"excluidos": [str(a.id), str(b.id)], "recusados": [], "notas": []}
    assert not await _existe(db, a.id) and not await _existe(db, b.id)

    q = select(HistoricoAlteracao).where(
        HistoricoAlteracao.tabela == "produto_cadastros", HistoricoAlteracao.operacao == "D"
    )
    apagadas = (await db.execute(q.execution_options(populate_existing=True))).scalars().all()
    assert sorted(x.antes["nome"] for x in apagadas) == sorted(
        ["Cinza Teste M551", "Azul Teste M551", "Azul Escuro Teste M551"]
    ), "uma linha por exclusão, como a de um item"
    assert {str(x.ator_id) for x in apagadas} == {str(eu.id)}


# ================================================================ (c) cor e categoria em uso


async def test_c_cor_usada_por_produto_em_excluidos_e_recusada_a_livre_sai(
    client, db, make_user, auth_as, cena, erp
):
    await _admin(make_user, auth_as)
    usada = await _cad(db, cena, "cor", "Vermelho Teste M551")
    livre = await _cad(db, cena, "cor", "Verde Teste M551")
    # O cadastro do produto fica no DaVinci mesmo com o produto em Excluídos na base do ERP.
    db.add(ProdutoRegra(sku_base="t551excluido", cor_id=usada.id))
    await db.commit()

    conf = await _lote(client, cena, "cor", [usada.id, livre.id], so_conferir=True)
    assert conf["detalhes"] == {str(usada.id): "em uso em 1 produto", str(livre.id): "sem uso"}

    r = await _lote(client, cena, "cor", [usada.id, livre.id])
    assert r["excluidos"] == [str(livre.id)]
    assert _motivos(r) == {
        str(usada.id): "1 produto usa a cor “Vermelho Teste M551”. Troque a cor desses produtos "
        "antes: nenhum produto pode perder a cor."
    }
    assert r["recusados"][0]["nome"] == "Vermelho Teste M551"
    assert await _existe(db, usada.id) and not await _existe(db, livre.id)


async def test_c_categoria_usada_so_por_produto_em_excluidos(
    client, db, make_user, auth_as, cena, erp
):
    """A base do ERP conta a categoria só com o produto em Excluídos: a exclusão (de vários ou de
    um, e o aviso do GET /uso) recusa; o lápis (renomear) segue com a conta de antes."""
    await _admin(make_user, auth_as)
    usada = await _cad(db, cena, "categoria", "Categoria Teste M551")
    livre = await _cad(db, cena, "categoria", "Categoria Livre M551")
    erp["todos"]["categories"] = {"Categoria Teste M551": 1}

    conf = await _lote(client, cena, "categoria", [usada.id, livre.id], so_conferir=True)
    assert conf["detalhes"] == {str(usada.id): "em uso em 1 produto", str(livre.id): "sem uso"}
    r = await _lote(client, cena, "categoria", [usada.id, livre.id])
    assert r["excluidos"] == [str(livre.id)]
    frase = "1 produto usa a categoria “Categoria Teste M551”."
    assert _motivos(r)[str(usada.id)].startswith(frase)

    r1 = await client.delete(f"/api/produto-cadastros/{usada.id}")
    assert r1.status_code == 409
    assert r1.json()["detail"]["code"] == "categoria_em_uso"
    u = (await client.get(f"/api/produto-cadastros/{usada.id}/uso")).json()
    assert (u["produtos"], u["bloqueia"]) == (1, True)
    assert await _existe(db, usada.id)

    # O lápis não mudou: renomear olha só os produtos fora de Excluídos (nenhum aqui).
    r2 = await client.patch(
        f"/api/produto-cadastros/{usada.id}", json={"nome": "Categoria Teste M551 B"}
    )
    assert r2.status_code == 200, r2.text

    # O ERP antigo (antes de o contêiner dele ser refeito): só a exclusão fica sem resposta; o
    # lápis segue.
    erp["antigo"] = True
    conf = await _lote(client, cena, "categoria", [usada.id], so_conferir=True)
    assert _motivos(conf)[str(usada.id)].startswith("Não consegui conferir")
    r1 = await client.delete(f"/api/produto-cadastros/{usada.id}")
    assert r1.status_code == 503, r1.text
    r2 = await client.patch(
        f"/api/produto-cadastros/{usada.id}", json={"nome": "Categoria Teste M551 C"}
    )
    assert r2.status_code == 200, r2.text
    assert await _existe(db, usada.id)
    erp["antigo"] = False

    # Sem resposta do ERP: a conferência já mostra o motivo de hoje e a exclusão recusa.
    erp["fora"] = True
    conf = await _lote(client, cena, "categoria", [usada.id], so_conferir=True)
    assert conf["detalhes"] == {}
    assert _motivos(conf)[str(usada.id)].startswith("Não consegui conferir")
    r = await _lote(client, cena, "categoria", [usada.id])
    assert r["excluidos"] == [] and _motivos(r)[str(usada.id)].startswith("Não consegui conferir")


# ================================================================ (d) modelo e composição


async def test_d_modelo_escolhido_ou_digitado_e_recusado_tambem_um_so(
    client, db, make_user, auth_as, cena, erp
):
    await _admin(make_user, auth_as)
    escolhido = await _cad(db, cena, "modelo", "M9 Teste M551")
    digitado = await _cad(db, cena, "modelo", "M8 Teste M551")
    livre = await _cad(db, cena, "modelo", "M7 Teste M551")
    db.add_all(
        [
            ProdutoRegra(sku_base="t551m9", produto_modelo_id=escolhido.id),
            # O Modelo digitado no cadastro, com o mesmo nome (maiúsculas e espaços não contam,
            # nem os do meio: o digitado guarda como a pessoa pôs).
            ProdutoRegra(sku_base="t551m8", modelo="  m8   teste m551 "),
        ]
    )
    await db.commit()

    ids = [escolhido.id, digitado.id, livre.id]
    conf = await _lote(client, cena, "modelo", ids, so_conferir=True)
    assert conf["detalhes"] == {
        str(escolhido.id): "em uso em 1 produto",
        str(digitado.id): "em uso em 1 produto",
        str(livre.id): "sem uso",
    }
    r = await _lote(client, cena, "modelo", ids)
    assert r["excluidos"] == [str(livre.id)]
    motivos = _motivos(r)
    assert motivos[str(escolhido.id)].startswith("1 produto usa o modelo “M9 Teste M551”.")
    assert motivos[str(digitado.id)].startswith("1 produto usa o modelo “M8 Teste M551”.")

    # Um só (o DELETE de hoje): a mesma conferência.
    r1 = await client.delete(f"/api/produto-cadastros/{digitado.id}")
    assert r1.status_code == 409
    assert r1.json()["detail"]["code"] == "modelo_em_uso"
    assert await _existe(db, escolhido.id) and await _existe(db, digitado.id)


async def test_d_composicao_de_kit_em_excluidos_e_recusada_tambem_um_so(
    client, db, make_user, auth_as, cena, erp
):
    await _admin(make_user, auth_as)
    usada = await _cad(db, cena, "composicao", "Kit Teste M551", estrutura="+a551")
    escolhida = await _cad(db, cena, "composicao", "Kit Escolhido M551", estrutura="+a552")
    livre = await _cad(db, cena, "composicao", "Kit Livre M551", estrutura="+a553")
    # O kit t551+a551 está em Excluídos na base do ERP (só a conta com Excluídos o traz); o
    # cadastro dele no DaVinci diz o centro (o mesmo da composição).
    erp["kits_todos"] = [{"sku": "t551+a551", "pricing_id": None, "category": None}]
    db.add_all(
        [
            ProdutoRegra(sku_base="t551+a551", centro_custo_id=cena["centro"].id),
            ProdutoRegra(sku_base="t551b+a552", composicao_id=escolhida.id),
        ]
    )
    await db.commit()

    conf = await _lote(
        client, cena, "composicao", [usada.id, escolhida.id, livre.id], so_conferir=True
    )
    assert conf["detalhes"] == {
        str(usada.id): "em uso em 1 produto",
        str(escolhida.id): "em uso em 1 produto",
        str(livre.id): "sem uso",
    }
    r = await _lote(client, cena, "composicao", [usada.id, escolhida.id, livre.id])
    assert r["excluidos"] == [str(livre.id)]
    assert _motivos(r)[str(usada.id)].startswith("1 produto usa a composição “Kit Teste M551”.")

    r1 = await client.delete(f"/api/produto-cadastros/{usada.id}")
    assert r1.status_code == 409
    assert r1.json()["detail"]["code"] == "composicao_em_uso"
    assert await _existe(db, usada.id) and await _existe(db, escolhida.id)


# ================================================================ (e) tag em uso


async def test_e_tag_em_uso_so_sai_com_a_mesma_contagem_que_a_janela_mostrou(
    client, db, make_user, auth_as, cena, erp
):
    await _admin(make_user, auth_as)
    em_uso = await _cad(db, cena, "tag_envio", ".t5")
    livre = await _cad(db, cena, "tag_envio", ".t6")
    no_produto = await _cad(db, cena, "tag_envio", ".t7")
    db.add(ProdutoRegra(sku_base="t551t7", tag_envio_id=no_produto.id))
    await db.commit()
    # 2 produtos terminam com .t5 fora de Excluídos; 3 contando Excluídos (vale na exclusão).
    erp["hoje"]["tags"] = {".t5": 2}
    erp["todos"]["tags"] = {".t5": 3}

    ids = [em_uso.id, livre.id, no_produto.id]
    conf = await _lote(client, cena, "tag_envio", ids, so_conferir=True)
    assert conf["detalhes"] == {
        str(em_uso.id): {
            "texto": "em uso em 3 produtos",
            "aviso": "3 produtos terminam com “.t5”.",
        },
        str(livre.id): {"texto": "sem uso", "aviso": None},
    }
    assert _motivos(conf)[str(no_produto.id)].startswith("1 produto usa a Tag de envio “.t7”")

    # Cancelar = nada vai ao servidor. Sem a confirmação da janela: a tag em uso é recusada (a
    # pergunta de hoje) e fica; a livre sai.
    r = await _lote(client, cena, "tag_envio", [em_uso.id, livre.id])
    assert r["excluidos"] == [str(livre.id)]
    assert _motivos(r) == {str(em_uso.id): "3 produtos terminam com “.t5”."}
    assert await _existe(db, em_uso.id)

    # A janela mostrou outra contagem (a de antes de mudar): recusada, fica.
    visto = {str(em_uso.id): "em uso em 2 produtos"}
    r = await _lote(
        client, cena, "tag_envio", [em_uso.id], confirmados=[str(em_uso.id)], vistos=visto
    )
    assert r["excluidos"] == [] and await _existe(db, em_uso.id)

    # Tag no cadastro de um produto: recusada mesmo "confirmada".
    visto = {str(no_produto.id): "em uso em 1 produto"}
    r = await _lote(
        client, cena, "tag_envio", [no_produto.id], confirmados=[str(no_produto.id)], vistos=visto
    )
    assert r["excluidos"] == []
    assert _motivos(r)[str(no_produto.id)].startswith("1 produto usa a Tag de envio “.t7”")

    # A MESMA contagem que a janela mostrou: sai.
    visto = {str(em_uso.id): "em uso em 3 produtos"}
    r = await _lote(
        client, cena, "tag_envio", [em_uso.id], confirmados=[str(em_uso.id)], vistos=visto
    )
    assert r == {"excluidos": [str(em_uso.id)], "recusados": [], "notas": []}
    assert not await _existe(db, em_uso.id) and await _existe(db, no_produto.id)


# ================================================================ (f) Novo e Salvado


async def test_f_novo_e_salvado_nunca_saem(client, db, make_user, auth_as, cena, erp):
    await _admin(make_user, auth_as)
    novo = await _cad(db, cena, "condicao", "Novo")
    salvado = await _cad(db, cena, "condicao", "Salvado")
    usada = await _cad(db, cena, "condicao", "Usada Teste M551")
    livre = await _cad(db, cena, "condicao", "Livre Teste M551")
    db.add(ProdutoRegraCondicao(sku_base="t551c", condicao_id=usada.id))
    await db.commit()
    ids = [novo.id, salvado.id, usada.id, livre.id]

    conf = await _lote(client, cena, "condicao", ids, so_conferir=True)
    assert conf["detalhes"] == {
        str(novo.id): "condição fixa do sistema",
        str(salvado.id): "condição fixa do sistema",
        str(usada.id): "em uso em 1 produto",
        str(livre.id): "sem uso",
    }
    r = await _lote(client, cena, "condicao", ids, confirmados=[str(i) for i in ids])
    assert r["excluidos"] == [str(livre.id)]
    motivos = _motivos(r)
    assert motivos[str(novo.id)].startswith("A condição “Novo” não pode ser renomeada nem excluída")
    assert motivos[str(salvado.id)].startswith("A condição “Salvado” não pode")
    assert motivos[str(usada.id)].startswith("1 produto usa a condição “Usada Teste M551”.")
    for c in (novo, salvado, usada):
        assert await _existe(db, c.id)


# ================================================================ (g) limite, tipo, permissão


async def test_g_mil_e_um_ids_recusam_tudo(client, db, make_user, auth_as, cena, erp):
    await _admin(make_user, auth_as)
    cor = await _cad(db, cena, "cor", "Lilás Teste M551")
    ids = [uuid.uuid4() for _ in range(LIMITE)] + [cor.id]
    r = await _lote(client, cena, "cor", ids)
    assert r["excluidos"] == []
    assert len(r["recusados"]) == LIMITE + 1
    assert {x["motivo"] for x in r["recusados"]} == {MOTIVO_LIMITE}
    assert await _existe(db, cor.id)


async def test_g_outro_tipo_inexistente_e_categoria_de_venda_ficam_fora(
    client, db, make_user, auth_as, cena, erp
):
    await _admin(make_user, auth_as)
    cor = await _cad(db, cena, "cor", "Ocre Teste M551")
    sumido = uuid.uuid4()
    r = await _lote(client, cena, "tag_envio", [cor.id, sumido, "nao-e-id"])
    assert r["excluidos"] == []
    assert _motivos(r) == {
        str(cor.id): "Não é do tipo Tag de envio.",
        str(sumido): "Cadastro não encontrado.",
        "nao-e-id": "Não encontrado.",
    }
    assert r["recusados"][0]["nome"] == "Ocre Teste M551"
    # Categoria de venda (a lixeira dela transfere) e tipo sem sub-aba ficam fora.
    r = await client.post(LOTE, json={"tipo_id": str(cv.TIPO_ID), "ids": [str(cor.id)]})
    assert _motivos(r.json()) == {
        str(cor.id): "Categoria de venda sai pela lixeira dela, uma de cada vez."
    }
    feito_a_mao = ProdutoCadastroTipo(nome="Material Teste M551")
    db.add(feito_a_mao)
    await db.commit()
    r = await client.post(LOTE, json={"tipo_id": str(feito_a_mao.id), "ids": [str(cor.id)]})
    assert _motivos(r.json()) == {str(cor.id): "Este tipo não exclui vários de uma vez."}
    assert await _existe(db, cor.id)


async def test_g_so_administrador(client, db, make_user, auth_as, cena, erp):
    quase = await make_user(
        permissions={"cadastro_produtos": {"view": True, "edit": True, "delete": True}}
    )
    auth_as(quase)
    cor = await _cad(db, cena, "cor", "Bege Teste M551")
    for extra in ({}, {"so_conferir": True}):
        r = await client.post(
            LOTE, json={"tipo_id": str(cena["tipo"]["cor"].id), "ids": [str(cor.id)], **extra}
        )
        assert r.status_code == 403
    assert await _existe(db, cor.id)
