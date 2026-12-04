"""M-122 (28/11/2026): a Condição do produto (Avulso, Novo, Salvado…), no molde da Cor da M-107.

- Migration 0522 num schema de teste: o tipo "Condição" (chave 'condicao') nasce COM Avulso, Novo
  e Salvado; um tipo "Condição" criado pela tela é reaproveitado (ganha a chave, fica com os nomes
  e só ganha os que faltam, sem repetir sem olhar maiúsculas); a tabela `produto_regra_condicoes`
  igual ao modelo (PK sku_base + condicao_id, FK RESTRICT para produto_cadastros, índice, gatilho
  do Histórico), vazia; `produto_regras` (margem_min) intocada; sobe, desce (o tipo fica, com os
  nomes, sem a chave) e sobe de novo sem duplicar nada.
- Cadastros › Produtos (tipo Condição, regras da Cor): a lista mostra "Produtos 2 | Condição |
  Avulso/Novo/Salvado" entre Categoria de venda e Tag de envio; só administrador inclui; nome
  repetido é recusado; condição em uso não sai nem muda de tipo (409 `condicao_em_uso`, também com
  confirmar=true e também na corrida, pelo RESTRICT) e a lixeira avisa antes (GET /uso bloqueia);
  RENOMEAR pode e o produto mostra o nome novo; GET /condicoes (o menu) em ordem A–Z. Desde
  30/11/2026 esses testes usam condições criadas na tela: Avulso, Novo e Salvado não trocam de
  nome nem saem (tests/test_produto_condicao_trava.py).
- GET/PUT /api/produto-regras/{sku}: M-201 (30/11/2026) UMA condição só por produto (ou nenhuma):
  a lista com mais de uma e marcar uma por cima de outra são recusadas com "Escolha uma condição
  só." (400 `condicao_uma_so`, nada gravado, nem os outros campos do pedido); a lista com uma troca;
  desmarcar sempre pode (o produto que tem duas, de antes, sai delas assim); a leitura continua em
  lista (condicao_ids/condicao_nomes). Pelo código sem a tag (dg019.ra = dg019.sp; o kit tem a
  sua); recusa id que não é Condição; quem só vê lê e não grava; a Margem mín continua aceita e
  guardada; o Histórico registra cada marca e desmarca com o nome.
- POST /api/produto-regras/lista: `condicao_ids`/`condicao_nomes` de cada produto, com número fixo
  de consultas.
- Migration 0566 (M-462): o Avulso sai do cadastro. Os testes acima continuam com ele: hoje é uma
  condição comum (sem trava), como outra criada na tela.
Só dados FALSOS; nenhuma rede.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
import uuid
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from httpx import AsyncClient
from sqlalchemy import event, select, text
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.config import get_settings
from app.historico import leitura, nomes
from app.historico import sql as historico_sql
from app.models import (
    Base,
    HistoricoAlteracao,
    Product,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    ProdutoRegraCondicao,
    UserRole,
)
from app.models.produto_cadastro import (
    CHAVE_CATEGORIA,
    CHAVE_CONDICAO,
    CHAVE_COR,
    CHAVE_TAG_ENVIO,
)
from app.routers import produto_cadastros as rotas_cadastros
from app.security.jwt import issue_session_token
from tests.conftest import TEST_SCHEMA

pytestmark = pytest.mark.asyncio

REGRAS = "/api/produto-regras"
CADS = "/api/produto-cadastros"
TAGS = (".cd", ".ci", ".pi", ".ra", ".sa", ".sp")


# ================================================================ cenário


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    """Os tipos da 0508 (Categoria com Celular; Tag de envio com as 6 tags), a Cor da 0521 com
    Vermelho e a Condição da 0522 com Avulso, Novo e Salvado (criados fora de ordem: a tela e o
    menu ordenam A–Z)."""
    admin = await make_user(role=UserRole.ADMIN)
    leitor = await make_user(permissions={"tabela_precos_produtos": {"view": True}})
    cat = ProdutoCadastroTipo(nome="Categoria", chave=CHAVE_CATEGORIA)
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    cor = ProdutoCadastroTipo(nome="Cor", chave=CHAVE_COR)
    cond = ProdutoCadastroTipo(nome="Condição", chave=CHAVE_CONDICAO)
    db.add_all([cat, tag, cor, cond])
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in TAGS)
    celular = ProdutoCadastro(tipo_id=cat.id, nome="Celular")
    vermelho = ProdutoCadastro(tipo_id=cor.id, nome="Vermelho")
    salvado = ProdutoCadastro(tipo_id=cond.id, nome="Salvado")
    novo = ProdutoCadastro(tipo_id=cond.id, nome="Novo")
    avulso = ProdutoCadastro(tipo_id=cond.id, nome="Avulso")
    db.add_all([celular, vermelho, salvado, novo, avulso])
    await db.commit()
    # A margem herdada da lista lê as variantes da Tabela de Preços (vazias aqui: 9% padrão).
    await db.execute(
        text(
            f'CREATE TABLE IF NOT EXISTS "{TEST_SCHEMA}".pricing_product_variant ('
            " pricing_product_id uuid NOT NULL, segment_id uuid, variant_norm text NOT NULL,"
            " vlen int NOT NULL)"
        )
    )
    await db.execute(text(f'DELETE FROM "{TEST_SCHEMA}".pricing_product_variant'))
    await db.commit()
    return SimpleNamespace(
        admin=admin,
        leitor=leitor,
        tipo_cat=cat,
        tipo_cor=cor,
        tipo_cond=cond,
        celular=celular,
        vermelho=vermelho,
        avulso=avulso,
        novo=novo,
        salvado=salvado,
    )


async def _put(client: AsyncClient, sku: str, **corpo):
    return await client.put(f"{REGRAS}/{sku}", json=corpo)


def _cond(r) -> tuple[list[str], list[str]]:
    b = r.json()
    return b["condicao_ids"], b["condicao_nomes"]


async def _marcadas(db: AsyncSession) -> list[tuple[str, str]]:
    rows = (
        await db.execute(
            select(ProdutoRegraCondicao.sku_base, ProdutoCadastro.nome)
            .join(ProdutoCadastro, ProdutoCadastro.id == ProdutoRegraCondicao.condicao_id)
            .order_by(ProdutoRegraCondicao.sku_base, ProdutoCadastro.nome)
        )
    ).all()
    return [tuple(r) for r in rows]


# ================================================================ cadastro do produto (GET/PUT)


async def test_uma_condicao_so_marcar_outra_por_cima_e_recusado(
    client, auth_as, cena, db: AsyncSession
):
    """M-201: uma condição só. Marcar uma por cima de outra é recusado com o aviso do pedido; a
    troca vai pela lista inteira (o menu do cadastro manda condicao_ids com a escolhida)."""
    auth_as(cena.admin)
    r = await client.get(f"{REGRAS}/z0400.sp")
    assert r.status_code == 200, r.text
    assert _cond(r) == ([], []), "nenhum produto nasce com condição"
    r = await _put(client, "z0400.sp", condicao_marcar=str(cena.salvado.id))
    assert r.status_code == 200, r.text
    assert _cond(r) == ([str(cena.salvado.id)], ["Salvado"])
    assert r.json()["sku_base"] == "z0400"
    # Marcar outra com o Salvado marcado: recusado, nada muda.
    r = await _put(client, "z0400.sp", condicao_marcar=str(cena.avulso.id))
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == {"code": "condicao_uma_so", "message": "Escolha uma condição só."}
    assert await _marcadas(db) == [("z0400", "Salvado")]
    # Marcar a que já está marcada não muda nada (nem duplica).
    r = await _put(client, "z0400.sp", condicao_marcar=str(cena.salvado.id))
    assert r.status_code == 200 and _cond(r)[1] == ["Salvado"]
    # Só a condição: a linha de produto_regras (Margem mín, Cor…) não é criada.
    assert await db.get(ProdutoRegra, "z0400") is None
    # Trocar = a lista inteira com a escolhida (o que o menu do cadastro manda).
    r = await _put(client, "z0400.ci", condicao_ids=[str(cena.avulso.id)])
    assert r.status_code == 200 and _cond(r) == ([str(cena.avulso.id)], ["Avulso"])
    # Trocar pela marca + desmarca da que estava também pode (fica uma só).
    r = await _put(
        client,
        "z0400.ci",
        condicao_marcar=str(cena.novo.id),
        condicao_desmarcar=str(cena.avulso.id),
    )
    assert r.status_code == 200 and _cond(r)[1] == ["Novo"]
    # Desmarcar a marcada deixa vazio; desmarcar a que não está marcada não faz nada.
    r = await _put(client, "z0400.ci", condicao_desmarcar=str(cena.novo.id))
    assert _cond(r) == ([], [])
    r = await _put(client, "z0400.ci", condicao_desmarcar=str(cena.novo.id))
    assert r.status_code == 200 and _cond(r) == ([], [])
    assert await _marcadas(db) == []


async def test_produto_com_duas_de_antes_sai_delas_desmarcando_ou_trocando(
    client, auth_as, cena, db: AsyncSession
):
    """Os produtos que ficaram com Avulso + Salvado (antes da M-201): a leitura mostra as duas, em
    lista; desmarcar uma deixa a outra; marcar uma terceira é recusado; a lista com uma troca."""
    auth_as(cena.admin)
    db.add_all(
        ProdutoRegraCondicao(sku_base=b, condicao_id=c.id)
        for b in ("z2819", "z2820")
        for c in (cena.avulso, cena.salvado)
    )
    await db.commit()
    r = await client.get(f"{REGRAS}/z2819")
    assert _cond(r)[1] == ["Avulso", "Salvado"], "a leitura continua em lista"
    r = await _put(client, "z2819", condicao_marcar=str(cena.novo.id))
    assert r.status_code == 400 and r.json()["detail"]["code"] == "condicao_uma_so"
    r = await _put(client, "z2819", condicao_desmarcar=str(cena.avulso.id))
    assert r.status_code == 200 and _cond(r)[1] == ["Salvado"]
    r = await _put(client, "z2820", condicao_ids=[str(cena.salvado.id)])
    assert r.status_code == 200 and _cond(r)[1] == ["Salvado"]
    assert await _marcadas(db) == [("z2819", "Salvado"), ("z2820", "Salvado")]


async def test_vale_pelo_codigo_sem_a_tag_e_o_kit_tem_a_sua(client, auth_as, cena):
    auth_as(cena.admin)
    await _put(client, "dg019.ra", condicao_marcar=str(cena.novo.id))
    r = await client.get(f"{REGRAS}/dg019.sp")
    assert (r.json()["sku_base"], _cond(r)[1]) == ("dg019", ["Novo"])
    kit = await client.get(f"{REGRAS}/dg019.ra+a020.ra")
    assert (kit.json()["sku_base"], _cond(kit)[1]) == ("dg019+a020", [])
    r = await _put(client, "dg019.sp+a020.sp", condicao_marcar=str(cena.avulso.id))
    assert _cond(r)[1] == ["Avulso"]
    assert _cond(await client.get(f"{REGRAS}/dg019.ci"))[1] == ["Novo"]


async def test_lista_inteira_troca_e_vai_junto_com_os_outros_campos(
    client, auth_as, cena, db: AsyncSession
):
    auth_as(cena.admin)
    # M-201: a lista com mais de uma é recusada — e nada do pedido é gravado (nem a margem).
    ids = [str(cena.salvado.id), str(cena.novo.id)]
    r = await _put(client, "a001.ci", condicao_ids=ids, margem_min="0.12")
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == {"code": "condicao_uma_so", "message": "Escolha uma condição só."}
    assert await db.get(ProdutoRegra, "a001") is None and await _marcadas(db) == []
    ids = [str(cena.salvado.id), str(cena.salvado.id)]  # repetido conta 1
    r = await _put(client, "a001.ci", condicao_ids=ids, margem_min="0.12")
    assert r.status_code == 200, r.text
    assert _cond(r)[1] == ["Salvado"]
    # A Margem mín sai só da TELA: o servidor continua aceitando, guardando e devolvendo.
    assert r.json()["margem_min"] == 0.12
    assert (await db.get(ProdutoRegra, "a001", populate_existing=True)).margem_min == Decimal(
        "0.1200"
    )
    # Marcar por cima de outra junto com outro campo: recusado, e o outro campo também não grava.
    r = await _put(client, "a001.ci", condicao_marcar=str(cena.novo.id), margem_min="0.2")
    assert r.status_code == 400 and r.json()["detail"]["code"] == "condicao_uma_so"
    assert (await db.get(ProdutoRegra, "a001", populate_existing=True)).margem_min == Decimal(
        "0.1200"
    )
    r = await _put(client, "a001.ci", condicao_ids=[str(cena.avulso.id)])
    assert _cond(r)[1] == ["Avulso"]
    r = await _put(client, "a001.ci", condicao_ids=[])
    assert _cond(r) == ([], [])
    assert r.json()["margem_min"] == 0.12, "trocar as condições não mexe na margem"
    # Lista inteira junto com marca/desmarca: recusado (um jeito por vez).
    r = await _put(client, "a001.ci", condicao_ids=[], condicao_marcar=str(cena.avulso.id))
    assert r.status_code == 400 and r.json()["detail"]["code"] == "condicao_invalida"
    r = await _put(
        client,
        "a001.ci",
        condicao_marcar=str(cena.avulso.id),
        condicao_desmarcar=str(cena.avulso.id),
    )
    assert r.status_code == 400
    # Marcar uma e desmarcar a que estava no mesmo pedido pode (fica uma só).
    await _put(client, "a001.ci", condicao_marcar=str(cena.novo.id))
    r = await _put(
        client,
        "a001.ci",
        condicao_marcar=str(cena.salvado.id),
        condicao_desmarcar=str(cena.novo.id),
    )
    assert _cond(r)[1] == ["Salvado"]


async def test_recusa_o_que_nao_e_condicao_e_quem_so_ve_nao_troca(
    client, auth_as, cena, db: AsyncSession
):
    auth_as(cena.admin)
    ruins = (str(cena.vermelho.id), str(cena.celular.id), str(uuid.uuid4()), "avulso", 7, "")
    for ruim in ruins:
        r = await _put(client, "dg115.ci", condicao_marcar=ruim)
        assert r.status_code == 400, ruim
        assert r.json()["detail"]["code"] == "condicao_invalida"
        assert "Cadastros › Produtos" in r.json()["detail"]["message"]
    for ruim in ([str(cena.vermelho.id)], [str(cena.avulso.id), "x"], "avulso", None):
        r = await _put(client, "dg115.ci", condicao_ids=ruim)
        assert r.status_code == 400, ruim
        assert r.json()["detail"]["code"] == "condicao_invalida"
    r = await _put(client, "dg115.ci", condicao_desmarcar="nao-e-id")
    assert r.status_code == 400
    assert await _marcadas(db) == []
    # O `condition` do Bling e a rota da Condição especial não são este campo.
    r = await _put(client, "dg115.ci", condition="usado")
    assert r.status_code == 400 and r.json()["detail"]["code"] == "campo_desconhecido"
    await _put(client, "dg115.ci", condicao_marcar=str(cena.avulso.id))
    # Quem vê a Tabela de Preços › Produtos lê (travado) e não grava.
    auth_as(cena.leitor)
    r = await client.get(f"{REGRAS}/dg115.sp")
    assert r.status_code == 200 and r.json()["pode_editar"] is False
    assert _cond(r)[1] == ["Avulso"]
    for corpo in (
        {"condicao_marcar": str(cena.novo.id)},
        {"condicao_desmarcar": str(cena.avulso.id)},
        {"condicao_ids": []},
    ):
        assert (await _put(client, "dg115.sp", **corpo)).status_code == 403, corpo
    assert await _marcadas(db) == [("dg115", "Avulso")]


async def test_historico_registra_cada_marca_e_desmarca_com_o_nome(client, db: AsyncSession, cena):
    token, _, _ = issue_session_token(sub=cena.admin.open_id, role=cena.admin.role.value)
    client.cookies.set(get_settings().cookie_name, token)
    for corpo in (
        {"condicao_marcar": str(cena.avulso.id)},
        {"condicao_marcar": str(cena.avulso.id)},  # já marcada: nada novo no Histórico
        {"condicao_ids": [str(cena.salvado.id)]},  # a troca (M-201): sai Avulso, entra Salvado
    ):
        assert (await _put(client, "z0400.sp", **corpo)).status_code == 200, corpo
    # Recusada (M-201: uma só): nada no Histórico.
    assert (await _put(client, "z0400.sp", condicao_marcar=str(cena.novo.id))).status_code == 400
    alteracoes = (
        (
            await db.execute(
                select(HistoricoAlteracao)
                .where(HistoricoAlteracao.tabela == "produto_regra_condicoes")
                .order_by(HistoricoAlteracao.id)
            )
        )
        .scalars()
        .all()
    )
    assert [a.operacao for a in alteracoes] == ["I", "D", "I"]
    assert {a.rotulo for a in alteracoes} == {"z0400"}
    assert {str(a.ator_id) for a in alteracoes} == {str(cena.admin.id)}
    fk = await leitura.nomes_de_fk(db, alteracoes)

    def condicao(a):
        return next(c for c in leitura.campos(a, fk) if c["campo"] == "condicao_id")

    assert condicao(alteracoes[0]) == {
        "campo": "condicao_id",
        "nome": "Condição",
        "antes": None,
        "depois": "Avulso",
    }
    assert condicao(alteracoes[1]) == {
        "campo": "condicao_id",
        "nome": "Condição",
        "antes": "Avulso",
        "depois": None,
    }
    assert condicao(alteracoes[2])["depois"] == "Salvado"
    assert nomes.nome_tabela("produto_regra_condicoes") == "Condição (Estoque)"
    # M-123: a Condição especial do produto aparece como "Condição de venda".
    assert nomes.nome_tabela("produto_condicoes_especiais") == "Condição de venda (Estoque)"
    assert nomes.nome_campo("pedido_de") == "Condição de venda: de (data do pedido)"
    assert nomes.nome_campo("piso") == "Condição de venda: margem mínima (%)"


# ================================================================ Cadastros › Produtos


async def test_tipo_condicao_na_lista_e_o_menu_em_ordem(client, auth_as, cena, db):
    auth_as(cena.leitor)  # o menu do cadastro: qualquer pessoa logada e ativa
    r = await client.get(f"{CADS}/condicoes")
    assert r.status_code == 200, r.text
    assert r.json() == {
        "condicoes": [
            {"id": str(cena.avulso.id), "nome": "Avulso"},
            {"id": str(cena.novo.id), "nome": "Novo"},
            {"id": str(cena.salvado.id), "nome": "Salvado"},
        ]
    }
    auth_as(cena.admin)
    corpo = (await client.get(CADS)).json()
    tipo = next(t for t in corpo["tipos"] if t["chave"] == "condicao")
    assert (tipo["nome"], tipo["tabela"]) == ("Condição", "Estoque")
    linhas = [(c["tabela"], c["tipo_nome"], c["nome"]) for c in corpo["cadastros"]]
    tres = [
        ("Estoque", "Condição", "Avulso"),
        ("Estoque", "Condição", "Novo"),
        ("Estoque", "Condição", "Salvado"),
    ]
    i = linhas.index(tres[0])
    assert linhas[i : i + 3] == tres, "as três juntas, em ordem A–Z"
    ordem_tipos = list(dict.fromkeys(t for _, t, _ in linhas))
    assert ordem_tipos.index("Condição") > ordem_tipos.index("Categoria")
    assert ordem_tipos.index("Condição") < ordem_tipos.index("Tag de envio")
    # Sem nenhuma: lista vazia.
    await db.execute(
        ProdutoCadastro.__table__.delete().where(ProdutoCadastro.tipo_id == cena.tipo_cond.id)
    )
    await db.commit()
    assert (await client.get(f"{CADS}/condicoes")).json() == {"condicoes": []}


async def test_nova_condicao_sem_repetir_e_so_administrador(client, auth_as, cena, make_user):
    auth_as(cena.admin)
    r = await client.post(CADS, json={"tipo_id": str(cena.tipo_cond.id), "nome": "  Usado  "})
    assert r.status_code == 201, r.text
    assert (r.json()["nome"], r.json()["tipo_chave"]) == ("Usado", "condicao")
    r = await client.post(CADS, json={"tipo_id": str(cena.tipo_cond.id), "nome": "SALVADO"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "nome_repetido"
    quase = await make_user(
        permissions={"cadastro_produtos": {"view": True, "edit": True, "delete": True}}
    )
    auth_as(quase)
    r = await client.post(CADS, json={"tipo_id": str(cena.tipo_cond.id), "nome": "Vitrine"})
    assert r.status_code == 403
    nomes_cond = [c["nome"] for c in (await client.get(f"{CADS}/condicoes")).json()["condicoes"]]
    assert nomes_cond == ["Avulso", "Novo", "Salvado", "Usado"]


async def test_condicao_em_uso_nao_sai_mas_renomeia_e_o_produto_mostra_o_nome_novo(
    client, auth_as, cena, db: AsyncSession
):
    """Com condições criadas na tela (Vitrine, Mostruário, Outlet): desde 30/11/2026 Avulso, Novo
    e Salvado não trocam de nome nem saem, com ou sem uso (tests/test_produto_condicao_trava.py)."""
    auth_as(cena.admin)
    vitrine = ProdutoCadastro(tipo_id=cena.tipo_cond.id, nome="Vitrine")
    mostruario = ProdutoCadastro(tipo_id=cena.tipo_cond.id, nome="Mostruário")
    outlet = ProdutoCadastro(tipo_id=cena.tipo_cond.id, nome="Outlet")
    db.add_all([vitrine, mostruario, outlet])
    await db.commit()
    await _put(client, "dg115.ci", condicao_marcar=str(vitrine.id))
    # M-201: duas condições no mesmo produto só existem de antes (a rota recusa): direto no banco.
    db.add_all(
        ProdutoRegraCondicao(sku_base="a001", condicao_id=c.id) for c in (vitrine, mostruario)
    )
    await db.commit()
    uso = (await client.get(f"{CADS}/{vitrine.id}/uso")).json()
    assert uso == {
        "regra": "condicao",
        "produtos": 2,
        "bloqueia": True,
        "mensagem": "2 produtos usam a condição “Vitrine”. Desmarque essa condição nesses "
        "produtos antes: nenhum produto pode perder a condição.",
    }
    um = (await client.get(f"{CADS}/{mostruario.id}/uso")).json()
    assert (um["produtos"], um["bloqueia"]) == (1, True)
    assert um["mensagem"].startswith("1 produto usa a condição “Mostruário”.")
    for url in (f"{CADS}/{vitrine.id}", f"{CADS}/{vitrine.id}?confirmar=true"):
        r = await client.delete(url)
        assert r.status_code == 409, url
        assert r.json()["detail"]["code"] == "condicao_em_uso"
        assert r.json()["detail"]["produtos"] == 2
    # Mudar de tipo (virar Cor) tiraria a condição dos produtos: recusado.
    r = await client.patch(
        f"{CADS}/{vitrine.id}", json={"tipo_id": str(cena.tipo_cor.id), "confirmar": True}
    )
    assert r.status_code == 409 and r.json()["detail"]["code"] == "condicao_em_uso"
    # Renomear pode (o produto guarda o id): o cadastro do produto mostra o nome novo, em A–Z.
    r = await client.patch(f"{CADS}/{vitrine.id}", json={"nome": "Unitário"})
    assert r.status_code == 200, r.text
    assert _cond(await client.get(f"{REGRAS}/a001.ci"))[1] == ["Mostruário", "Unitário"]
    # Condição sem uso sai.
    assert (await client.get(f"{CADS}/{outlet.id}/uso")).json()["bloqueia"] is False
    assert (await client.delete(f"{CADS}/{outlet.id}")).status_code == 204
    # Desmarcada nos dois, ela também sai.
    await _put(client, "dg115.ci", condicao_desmarcar=str(vitrine.id))
    await _put(client, "a001.ci", condicao_ids=[str(mostruario.id)])
    assert (await client.delete(f"{CADS}/{vitrine.id}")).status_code == 204


async def test_condicao_marcada_na_corrida_da_lixeira_nao_sai(
    client, auth_as, cena, db: AsyncSession, monkeypatch
):
    """O RESTRICT da 0522: se a contagem da lixeira não viu a marca (corrida entre a lixeira e o
    cadastro do produto), o banco recusa e a rota responde 409 — nenhum produto perde a
    condição. Com uma condição criada na tela: desde 30/11/2026 Avulso, Novo e Salvado nem chegam
    à contagem (409 `condicao_nome_fixo`, tests/test_produto_condicao_trava.py)."""
    auth_as(cena.admin)
    vitrine = ProdutoCadastro(tipo_id=cena.tipo_cond.id, nome="Vitrine")
    db.add(vitrine)
    await db.commit()
    await _put(client, "dg115.ci", condicao_marcar=str(vitrine.id))

    async def nao_viu(session, condicao_id):
        nao_viu.chamadas += 1
        return 0 if nao_viu.chamadas == 1 else 1

    nao_viu.chamadas = 0
    monkeypatch.setattr(rotas_cadastros, "produtos_com_condicao", nao_viu)
    r = await client.delete(f"{CADS}/{vitrine.id}")
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["code"] == "condicao_em_uso"
    assert "condição “Vitrine”" in r.json()["detail"]["mensagem"]
    assert await db.get(ProdutoCadastro, vitrine.id, populate_existing=True) is not None
    assert await _marcadas(db) == [("dg115", "Vitrine")]


# ================================================================ a lista do Produtos 2


class _Contador:
    """Conta os comandos SQL mandados ao banco durante o bloco."""

    def __init__(self) -> None:
        self.n = 0

    def __enter__(self):
        event.listen(_db.engine.sync_engine, "before_cursor_execute", self._conta)
        return self

    def __exit__(self, *exc):
        event.remove(_db.engine.sync_engine, "before_cursor_execute", self._conta)

    def _conta(self, *args, **kwargs) -> None:
        self.n += 1


async def test_lista_traz_as_condicoes_de_cada_produto_sem_consulta_por_produto(
    client, auth_as, cena, db: AsyncSession
):
    auth_as(cena.admin)
    # M-201: a leitura continua em lista — o produto com duas (de antes; a rota não deixa mais
    # marcar a segunda) mostra as duas, em A–Z.
    db.add_all(
        ProdutoRegraCondicao(sku_base="z0400", condicao_id=c.id)
        for c in (cena.salvado, cena.avulso)
    )
    await db.commit()
    await _put(client, "dg115.ci", condicao_marcar=str(cena.novo.id))
    itens = [{"sku": s} for s in ("z0400.sp", "z0400.ci", "dg115.ra", "a001.ci")]
    r = await client.post(f"{REGRAS}/lista", json={"produtos": itens})
    assert r.status_code == 200, r.text
    p = r.json()["produtos"]
    assert p["z0400.sp"]["condicao_nomes"] == ["Avulso", "Salvado"]
    assert p["z0400.sp"]["condicao_ids"] == [str(cena.avulso.id), str(cena.salvado.id)]
    assert p["z0400.ci"]["condicao_nomes"] == ["Avulso", "Salvado"]
    assert p["dg115.ra"]["condicao_nomes"] == ["Novo"]
    assert (p["a001.ci"]["condicao_ids"], p["a001.ci"]["condicao_nomes"]) == ([], [])
    # Igual ao GET de um produto.
    for item in itens:
        um = await client.get(f"{REGRAS}/{item['sku']}")
        assert _cond(um) == (p[item["sku"]]["condicao_ids"], p[item["sku"]]["condicao_nomes"])

    def produtos(n: int) -> list[dict]:
        return [{"sku": f"z{400 + i % 3:04d}.{TAGS[i % len(TAGS)][1:]}"} for i in range(n)]

    contagens = []
    for n in (3, 60):
        with _Contador() as c:
            r = await client.post(f"{REGRAS}/lista", json={"produtos": produtos(n)})
        assert r.status_code == 200
        contagens.append(c.n)
    assert 0 < contagens[0] == contagens[1], contagens


# ================================================================ migration 0522

_VERSOES = Path(__file__).resolve().parent.parent / "alembic" / "versions"
_TABELA = "produto_regra_condicoes"


def _carregar(arquivo: str = "0522_produto_condicao.py"):
    spec = importlib.util.spec_from_file_location(f"migration_{arquivo[:4]}", _VERSOES / arquivo)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _estrutura(db: AsyncSession, schema: str) -> dict:
    """Colunas, restrições e índices de `produto_regra_condicoes`, sem o nome do schema."""

    def limpo(s: str | None) -> str | None:
        return s.replace(f'"{schema}".', "").replace(f"{schema}.", "") if s else s

    p = {"s": schema, "t": _TABELA}
    colunas = (
        await db.execute(
            text(
                "SELECT column_name, udt_name, is_nullable, column_default, is_generated,"
                " generation_expression FROM information_schema.columns"
                " WHERE table_schema = :s AND table_name = :t ORDER BY ordinal_position"
            ),
            p,
        )
    ).all()
    restricoes = (
        await db.execute(
            text(
                "SELECT co.conname, pg_get_constraintdef(co.oid) FROM pg_constraint co "
                "JOIN pg_class cl ON cl.oid = co.conrelid "
                "JOIN pg_namespace n ON n.oid = cl.relnamespace "
                "WHERE n.nspname = :s AND cl.relname = :t ORDER BY co.conname"
            ),
            p,
        )
    ).all()
    indices = (
        await db.execute(
            text(
                "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = :s "
                "AND tablename = :t ORDER BY indexname"
            ),
            p,
        )
    ).all()
    return {
        "colunas": [tuple(r) for r in colunas],
        "restricoes": [(r[0], limpo(r[1])) for r in restricoes],
        "indices": [(r[0], limpo(r[1])) for r in indices],
    }


async def _rascunho(db: AsyncSession, nome: str) -> tuple[str, str]:
    """Um schema com o que a 0522 encontra na produção: as tabelas da 0508 e `produto_regras`
    (com a cor da 0521), `users` e as funções do Histórico (para o gatilho)."""
    modelo = Base.metadata.schema
    rascunho = f"{modelo}_{nome}"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    for t in ("produto_cadastro_tipos", "produto_cadastros", "produto_regras"):
        await db.execute(text(f'CREATE TABLE "{rascunho}".{t} (LIKE "{modelo}".{t} INCLUDING ALL)'))
    await db.execute(text(f'CREATE TABLE "{rascunho}".users (id uuid PRIMARY KEY)'))
    for comando in historico_sql.funcoes(rascunho):
        await db.execute(text(comando))
    await db.commit()
    return modelo, rascunho


async def _passo(db: AsyncSession, mod, nome: str) -> None:
    def _rodar(conn) -> None:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mod, nome)()

    conn = await db.connection()
    await conn.run_sync(_rodar)
    await db.commit()


async def _tipos(db: AsyncSession, schema: str) -> list[tuple]:
    return [
        tuple(r)
        for r in (
            await db.execute(
                text(
                    "SELECT t.nome, t.chave,"
                    " string_agg(c.nome, ',' ORDER BY c.nome COLLATE \"C\")"
                    f' FROM "{schema}".produto_cadastro_tipos t'
                    f' LEFT JOIN "{schema}".produto_cadastros c ON c.tipo_id = t.id'
                    ' GROUP BY t.nome, t.chave ORDER BY t.nome COLLATE "C"'
                )
            )
        ).all()
    ]


async def test_migration_0522_cria_o_tipo_com_os_tres_nomes_igual_ao_modelo_e_desce(
    db: AsyncSession,
):
    mod = _carregar()
    assert (mod.revision, mod.down_revision) == ("0522_produto_condicao", "0521_produto_cor")
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    raiz = Path(__file__).resolve().parent.parent
    cfg = Config(str(raiz / "alembic.ini"))
    cfg.set_main_option("script_location", str(raiz / "alembic"))
    roteiro = ScriptDirectory.from_config(cfg)
    # Ponta única (a 0523/0524 da M-124/M-126 vêm depois desta).
    assert len(roteiro.get_heads()) == 1, roteiro.get_heads()
    assert roteiro.get_revision("0522_produto_condicao").down_revision == "0521_produto_cor"

    modelo, rascunho = await _rascunho(db, "m0522")
    for sql in (
        f'INSERT INTO "{rascunho}".produto_cadastro_tipos (id, nome, chave) VALUES '
        "('00000000-0000-0000-0000-0000000000a1', 'Categoria', 'categoria'),"
        "('00000000-0000-0000-0000-0000000000a2', 'Tag de envio', 'tag_envio'),"
        "('00000000-0000-0000-0000-0000000000a3', 'Cor', 'cor')",
        f'INSERT INTO "{rascunho}".produto_cadastros (tipo_id, nome) VALUES '
        "('00000000-0000-0000-0000-0000000000a1', 'Celular'),"
        "('00000000-0000-0000-0000-0000000000a2', '.sp')",
        f'INSERT INTO "{rascunho}".produto_regras (sku_base, margem_min, duimp_padrao) '
        "VALUES ('dg115', 0.12, 'texto'), ('b001.12', NULL, NULL)",
    ):
        await db.execute(text(sql))
    await db.commit()
    regras = (
        f'SELECT sku_base, margem_min::text, duimp_padrao, cor_id FROM "{rascunho}".produto_regras'
        " ORDER BY sku_base"
    )
    antes = (await db.execute(text(regras))).all()

    mod.SCHEMA = rascunho
    try:
        await _passo(db, mod, "upgrade")
        feito = await _estrutura(db, rascunho)
        assert feito["colunas"], "a tabela nasceu"
        assert feito == await _estrutura(db, modelo)
        fk = dict(feito["restricoes"])["fk_produto_regra_condicoes_condicao_id_produto_cadastros"]
        assert "ON DELETE RESTRICT" in fk
        gatilho = (
            await db.execute(
                text(
                    "SELECT count(*) FROM pg_trigger WHERE tgname = 'historico_captura' "
                    f"AND tgrelid = '\"{rascunho}\".{_TABELA}'::regclass"
                )
            )
        ).scalar_one()
        assert gatilho == 1
        # O tipo nasce com a chave e os três nomes; nada mais muda (nem a Margem mín).
        assert await _tipos(db, rascunho) == [
            ("Categoria", "categoria", "Celular"),
            ("Condição", "condicao", "Avulso,Novo,Salvado"),
            ("Cor", "cor", None),
            ("Tag de envio", "tag_envio", ".sp"),
        ]
        assert (await db.execute(text(regras))).all() == antes
        vazia = f'SELECT count(*) FROM "{rascunho}".{_TABELA}'
        assert (await db.execute(text(vazia))).scalar_one() == 0
        # Condição em uso não sai (RESTRICT); condição que não existe não entra.
        await db.execute(
            text(
                f'INSERT INTO "{rascunho}".{_TABELA} (sku_base, condicao_id) SELECT '
                f"'z0400', c.id FROM \"{rascunho}\".produto_cadastros c "
                f'JOIN "{rascunho}".produto_cadastro_tipos t ON t.id = c.tipo_id '
                "WHERE t.chave = 'condicao' AND c.nome = 'Avulso'"
            )
        )
        await db.commit()
        with pytest.raises(Exception, match="fk_produto_regra_condicoes_condicao_id"):
            await db.execute(
                text(
                    f'DELETE FROM "{rascunho}".produto_cadastros c USING '
                    f'"{rascunho}".produto_cadastro_tipos t WHERE t.id = c.tipo_id '
                    "AND t.chave = 'condicao' AND c.nome = 'Avulso'"
                )
            )
        await db.rollback()
        with pytest.raises(Exception, match="fk_produto_regra_condicoes_condicao_id"):
            await db.execute(
                text(
                    f'INSERT INTO "{rascunho}".{_TABELA} (sku_base, condicao_id) '
                    "VALUES ('z0400', :c)"
                ).bindparams(c=uuid.uuid4())
            )
        await db.rollback()
        with pytest.raises(Exception, match="ck_produto_regra_condicoes_sku_base"):
            await db.execute(
                text(
                    f'INSERT INTO "{rascunho}".{_TABELA} (sku_base, condicao_id) SELECT '
                    f"'Z0400', id FROM \"{rascunho}\".produto_cadastros LIMIT 1"
                )
            )
        await db.rollback()

        # Desce: a tabela sai; o tipo fica com os nomes, sem a regra.
        await _passo(db, mod, "downgrade")
        assert await _estrutura(db, rascunho) == {"colunas": [], "restricoes": [], "indices": []}
        assert ("Condição", None, "Avulso,Novo,Salvado") in await _tipos(db, rascunho)
        assert (await db.execute(text(regras))).all() == antes
        # Sobe de novo: reencontra o tipo pelo nome, devolve a chave e não repete os nomes.
        await _passo(db, mod, "upgrade")
        assert [t for t in await _tipos(db, rascunho) if t[0] == "Condição"] == [
            ("Condição", "condicao", "Avulso,Novo,Salvado")
        ]
        assert (await _estrutura(db, rascunho))["colunas"] == feito["colunas"]
        assert (await db.execute(text(vazia))).scalar_one() == 0
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


async def test_migration_0522_usa_o_tipo_condicao_criado_pela_tela(db: AsyncSession):
    """Um tipo "condicao" (sem acento) criado pela tela, sem chave, ganha a chave, fica com os
    nomes que tinha e só ganha os que faltam (sem repetir "novo" = "Novo")."""
    mod = _carregar()
    _, rascunho = await _rascunho(db, "m0522b")
    await db.execute(
        text(
            f'INSERT INTO "{rascunho}".produto_cadastro_tipos (id, nome) VALUES '
            "('00000000-0000-0000-0000-0000000000b1', 'condicao')"
        )
    )
    await db.execute(
        text(
            f'INSERT INTO "{rascunho}".produto_cadastros (tipo_id, nome) VALUES '
            "('00000000-0000-0000-0000-0000000000b1', 'novo'),"
            "('00000000-0000-0000-0000-0000000000b1', 'Usado')"
        )
    )
    await db.commit()
    mod.SCHEMA = rascunho
    try:
        await _passo(db, mod, "upgrade")
        tipos = (
            await db.execute(
                text(f'SELECT id::text, nome, chave FROM "{rascunho}".produto_cadastro_tipos')
            )
        ).all()
        assert tipos == [("00000000-0000-0000-0000-0000000000b1", "condicao", "condicao")]
        assert await _tipos(db, rascunho) == [
            ("condicao", "condicao", "Avulso,Salvado,Usado,novo"),
        ]
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


# ================================================================ migration 0566 (M-462)


async def test_migration_0566_avulso_vira_novo_ou_salvado_e_sai_do_cadastro(
    client, auth_as, db: AsyncSession, cena
):
    mod = _carregar("0566_condicao_sem_avulso.py")
    mod.SCHEMA = TEST_SCHEMA
    # O mesmo nome em outro tipo fica.
    db.add(ProdutoCadastro(tipo_id=cena.tipo_cor.id, nome="Avulso"))
    db.add_all(
        Product(user_id=cena.admin.id, sku=sku, name=nome)
        for sku, nome in (
            ("z2822", "leite em po AVULSO"),
            ("z2829", "Uranyx WP35S AVULSO SALVADO"),
            ("Z2830.sp", "Mala avariada AVULSO"),
            ("z28311", "Outro produto SALVADO"),  # não é o z2831
            ("z2832", "Uranyx Marine SALVADO"),
        )
    )
    db.add_all(
        ProdutoRegraCondicao(sku_base=base, condicao_id=c.id)
        for base, c in (
            ("z2822", cena.avulso),
            ("z2829", cena.avulso),
            ("z2830", cena.avulso),
            ("z2831", cena.avulso),
            # Já tinha outra (de antes da M-201): só perde o Avulso.
            ("z2832", cena.avulso),
            ("z2832", cena.novo),
            ("z0001", cena.salvado),
        )
    )
    await db.commit()
    avulso_id = cena.avulso.id

    await _passo(db, mod, "upgrade")
    esperado = [
        ("z0001", "Salvado"),
        ("z2822", "Novo"),
        ("z2829", "Salvado"),
        ("z2830", "Salvado"),
        ("z2831", "Novo"),
        ("z2832", "Novo"),
    ]
    assert await _marcadas(db) == esperado
    auth_as(cena.admin)
    menu = (await client.get(f"{CADS}/condicoes")).json()["condicoes"]
    assert [c["nome"] for c in menu] == ["Novo", "Salvado"]
    assert ("Cor", "cor", "Avulso,Vermelho") in await _tipos(db, TEST_SCHEMA)
    # O Histórico antigo continua dizendo "Avulso" (e não o id).
    antiga = HistoricoAlteracao(tabela=_TABELA, operacao="D", antes={"condicao_id": str(avulso_id)})
    assert "Avulso" in (await leitura.nomes_de_fk(db, [antiga])).values()

    # Sem o cadastro (subir de novo): nada. Descer: o nome volta, sem produto.
    await _passo(db, mod, "upgrade")
    await _passo(db, mod, "downgrade")
    await _passo(db, mod, "downgrade")
    assert await _marcadas(db) == esperado
    menu = (await client.get(f"{CADS}/condicoes")).json()["condicoes"]
    assert [c["nome"] for c in menu] == ["Avulso", "Novo", "Salvado"]
