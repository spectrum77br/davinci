"""M-356 (03/12/2026): as regras de prioridade por produto (a geral, com a ordem das tags, e as
específicas por dia e horário). O robô da prioridade não troca por elas.

- a migration 0555 igual ao modelo, com os CHECKs e o índice único da geral; desce e sobe de novo;
- GET pelo número (a019.cd = a019.ci), as opções, o 1º que já existia, o kit (1ª peça, só leitura),
  quem não é administrador e quem não tem outra tag;
- PUT: grava, muda só a linha que mudou, limpa, tudo ou nada, cada recusa com a frase da tela,
  versão velha (409), 403 e a troca do 1º pelo PUT de sempre;
- o Histórico mostra com nomes claros e o registro do robô fica fora dele.
Só dados FALSOS; nenhuma rede.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
from datetime import time
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from httpx import AsyncClient
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.historico import leitura, nomes
from app.historico import sql as hsql
from app.models import (
    Base,
    HistoricoAlteracao,
    Product,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoPrioridadeRegra,
    ProdutoRegra,
    UserRole,
)
from app.models import produto_regras as modelo
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.security.jwt import issue_session_token
from app.services import produto_prioridade_regras as pregras
from app.services.dias_semana import texto_dias

ROTA = "/api/produto-regras"
TAGS = (".cd", ".ci", ".dv", ".pi", ".ra", ".sa", ".sp")
SEMANA = [0, 1, 2, 3, 4]
MSG_FORA = "Só produto simples com o mesmo número em outra tag."
MSG_TAG = "Escolha uma tag de venda: .ci, .dv, .pi, .ra, .sa ou .sp."
MSG_MUDARAM = "As regras mudaram. Confira e clique em Fechar de novo."
_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0555_prioridade_regras.py"

# (sku, formato, situação, estoque)
_PRODUTOS = (
    ("dg054.ci", "S", "A", 117),
    ("dg054.sp", "S", "A", 155),
    ("dg054.ra", "S", "I", 40),  # inativo
    ("dg054.us", "S", "A", 3),
    ("dg054.cd", "S", "A", 900),
    ("dg054+a003", "E", "A", 1),
    ("dg054.ci+a003.ci", "E", "A", 1),
    ("a019.ci", "S", "A", 11),
    ("a019.pi", "S", "A", 12),
    ("a019.ra", "S", "A", 13),
    ("a019.sp", "S", "A", 14),
    ("a019.cd", "S", "A", 999),
    ("b025.12", "S", "A", 84),
    ("z2826", "S", "A", 7),
    ("dg099.ci", "S", "A", 5),
)


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    admin = await make_user(role=UserRole.ADMIN)
    leitor = await make_user(permissions={"tabela_precos_produtos": {"view": True}})
    sem_ver = await make_user()
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tag)
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in TAGS)
    db.add_all(
        Product(user_id=admin.id, sku=s, name=f"Produto {s}", formato=f, situacao=sit, stock=e)
        for s, f, sit, e in _PRODUTOS
    )
    await db.commit()
    # O GET do cadastro lê esta tabela, que nasce por SQL na produção (não está no modelo).
    await db.execute(
        text(
            f'CREATE TABLE IF NOT EXISTS "{Base.metadata.schema}".pricing_product_variant ('
            " pricing_product_id uuid NOT NULL, segment_id uuid, variant_norm text NOT NULL,"
            " vlen int NOT NULL)"
        )
    )
    await db.commit()
    return SimpleNamespace(admin=admin, leitor=leitor, sem_ver=sem_ver)


def _url(sku: str) -> str:
    return f"{ROTA}/{sku}/prioridade-regras"


async def _get(client: AsyncClient, sku: str) -> dict:
    r = await client.get(_url(sku))
    assert r.status_code == 200, r.text
    return r.json()


def _esp(dias, de, ate, tag, **extra) -> dict:
    return {"dias": dias, "de": de, "ate": ate, "tag": tag, **extra}


FOTOS = [_esp(SEMANA, "00:00", "11:59", ".sp"), _esp(SEMANA, "12:00", "23:59", ".ci")]


async def _put(client: AsyncClient, sku: str, geral, especificas, versao: str | None = None):
    versao = versao if versao is not None else (await _get(client, sku))["versao"]
    return await client.put(
        _url(sku), json={"geral": geral, "especificas": especificas, "versao": versao}
    )


async def _gravou(client: AsyncClient, sku: str, geral, especificas) -> dict:
    r = await _put(client, sku, geral, especificas)
    assert r.status_code == 200, r.text
    assert r.json() == await _get(client, sku)
    return r.json()


async def _linhas(db: AsyncSession, base: str) -> list[ProdutoPrioridadeRegra]:
    return list(
        (
            await db.execute(
                select(ProdutoPrioridadeRegra)
                .where(ProdutoPrioridadeRegra.sku_base == base)
                .order_by(ProdutoPrioridadeRegra.tipo.desc(), ProdutoPrioridadeRegra.hora_inicio)
                .execution_options(populate_existing=True)
            )
        ).scalars()
    )


async def _primeira(db: AsyncSession, base: str) -> str | None:
    regra = await db.get(ProdutoRegra, base, populate_existing=True)
    return regra.prioridade_estoque if regra is not None else None


async def _prioridade_de_hoje(client: AsyncClient, sku: str, valor: str | None) -> None:
    r = await client.put(f"{ROTA}/{sku}", json={"prioridade_estoque": valor})
    assert r.status_code == 200, r.text


def _recusa(r, message: str, code: str | None = None, status: int = 400) -> None:
    assert r.status_code == status, r.text
    assert r.json()["detail"]["message"] == message
    if code is not None:
        assert r.json()["detail"]["code"] == code


# ================================================================ leitura


@pytest.mark.asyncio
async def test_get_com_a_prioridade_de_hoje_e_as_opcoes(client, auth_as, cena):
    """O 1º da geral é a Prioridade que já existe; vale para o número em qualquer tag."""
    auth_as(cena.admin)
    await _prioridade_de_hoje(client, "dg054.ci", "sp")
    esperado = {
        "sku_base": "dg054",
        "pode_editar": True,
        "motivo": None,
        "modo": "desligado",
        "opcoes": [
            {"tag": ".ci", "ativo": True, "disponivel": 117},
            {"tag": ".sp", "ativo": True, "disponivel": 155},
        ],
        "geral": [".sp"],
        "especificas": [],
    }
    for sku in ("dg054.ci", "dg054.sp", "DG054.CI", "dg054.cd", "dg054.ra"):
        d = await _get(client, sku)
        assert isinstance(d.pop("versao"), str), sku
        assert d == esperado, sku
    # a019: as quatro tags de venda, sem o .cd.
    d = await _get(client, "a019.cd")
    assert [o["tag"] for o in d["opcoes"]] == [".ci", ".pi", ".ra", ".sp"]
    assert (d["geral"], d["pode_editar"]) == ([], True)


@pytest.mark.asyncio
async def test_get_kit_sem_outra_tag_e_quem_nao_e_administrador(client, auth_as, cena):
    auth_as(cena.admin)
    await _gravou(client, "dg054.ci", [".sp", ".ci"], FOTOS)
    # Kit: as do número da 1ª peça, só leitura.
    numero, kit = await _get(client, "dg054.sp"), await _get(client, "dg054.ci+a003.ci")
    assert (kit["motivo"], kit["pode_editar"], kit["sku_base"]) == ("kit", False, "dg054")
    for campo in ("geral", "especificas", "opcoes", "versao"):
        assert kit[campo] == numero[campo], campo
    # Mala, sem tag, .us e número com uma tag de venda só.
    for sku in ("b025.12", "z2826", "dg054.us", "dg099.ci"):
        d = await _get(client, sku)
        assert (d["motivo"], d["pode_editar"]) == ("sem_outra_tag", False), sku
        assert (d["opcoes"], d["geral"], d["especificas"]) == ([], [], []), sku
    auth_as(cena.leitor)
    d = await _get(client, "dg054.ci")
    assert (d["motivo"], d["pode_editar"]) == ("so_admin", False)
    assert d["geral"] == [".sp", ".ci"] and len(d["especificas"]) == 2
    assert (await _get(client, "b025.12"))["motivo"] == "sem_outra_tag"
    assert (await _put(client, "dg054.ci", [], [])).status_code == 403
    auth_as(cena.sem_ver)
    assert (await client.get(_url("dg054.ci"))).status_code == 403


# ================================================================ gravação


@pytest.mark.asyncio
async def test_put_do_exemplo_grava_e_o_primeiro_segue(client, auth_as, cena, db):
    auth_as(cena.admin)
    await _prioridade_de_hoje(client, "dg054.ci", "sp")
    d = await _gravou(client, "dg054.ci", [".sp", ".ci"], FOTOS)
    assert d["geral"] == [".sp", ".ci"]
    assert [{k: v for k, v in e.items() if k != "id"} for e in d["especificas"]] == FOTOS
    assert await _primeira(db, "dg054") == "sp"
    geral, manha, tarde = await _linhas(db, "dg054")
    assert (geral.tipo, geral.tags, geral.dias, geral.hora_inicio) == ("geral", ["ci"], None, None)
    assert (manha.dias, manha.hora_inicio, manha.hora_fim, manha.tags) == (
        SEMANA,
        time(0),
        time(11, 59),
        ["sp"],
    )
    assert tarde.tags == ["ci"] and tarde.atualizado_por == cena.admin.id
    # O cadastro de sempre continua vendo a mesma Prioridade.
    r = await client.get(f"{ROTA}/dg054.ci")
    assert r.json()["prioridade_estoque"] == "sp"


@pytest.mark.asyncio
async def test_put_sem_prioridade_antes_cria_o_primeiro(client, auth_as, cena, db):
    """Também pela página do .cd: vale o número. A tag aceita "sp" e ".SP"."""
    auth_as(cena.admin)
    d = await _gravou(client, "a019.cd", ["SP", ".ra"], [])
    assert d["geral"] == [".sp", ".ra"]
    assert await _primeira(db, "a019") == "sp"


@pytest.mark.asyncio
async def test_put_so_mexe_na_linha_que_mudou_e_sem_mudanca_nao_grava(client, auth_as, cena, db):
    auth_as(cena.admin)
    d = await _gravou(client, "dg054.ci", [".sp", ".ci"], FOTOS)
    antes = {r.id: r.atualizado_em for r in await _linhas(db, "dg054")}
    regra = await db.get(ProdutoRegra, "dg054", populate_existing=True)
    regra_em = regra.atualizado_em
    # Igual (com os ids e também sem eles): nada grava.
    for especificas in (d["especificas"], FOTOS):
        assert (await _gravou(client, "dg054.ci", d["geral"], especificas)) == d
    assert {r.id: r.atualizado_em for r in await _linhas(db, "dg054")} == antes
    # Só a da tarde muda (às 23:00): as outras ficam com a mesma linha e a mesma hora.
    manha, tarde = d["especificas"]
    d2 = await _gravou(client, "dg054.ci", d["geral"], [manha, {**tarde, "ate": "23:00"}])
    assert [e["id"] for e in d2["especificas"]] == [manha["id"], tarde["id"]]
    depois = {str(r.id): r.atualizado_em for r in await _linhas(db, "dg054")}
    mudaram = [i for i, em in depois.items() if em != {str(k): v for k, v in antes.items()}[i]]
    assert mudaram == [tarde["id"]]
    regra = await db.get(ProdutoRegra, "dg054", populate_existing=True)
    assert regra.atualizado_em == regra_em
    # Troca de horário entre as duas, com o id de cada uma: vale o conjunto final, não o meio.
    trocadas = [{**manha, "de": "12:00", "ate": "23:00"}, {**tarde, "de": "00:00", "ate": "11:59"}]
    d3 = await _gravou(client, "dg054.ci", d["geral"], trocadas)
    assert [e["tag"] for e in d3["especificas"]] == [".ci", ".sp"]


@pytest.mark.asyncio
async def test_lista_vazia_limpa_tudo(client, auth_as, cena, db):
    auth_as(cena.admin)
    await _gravou(client, "dg054.ci", [".sp", ".ci"], FOTOS)
    d = await _gravou(client, "dg054.ci", [], [])
    assert (d["geral"], d["especificas"]) == ([], [])
    assert await _linhas(db, "dg054") == []
    assert await _primeira(db, "dg054") is None
    # Só a específica, sem geral: pode.
    d = await _gravou(client, "dg054.ci", [], FOTOS[:1])
    assert (d["geral"], len(d["especificas"])) == ([], 1)


@pytest.mark.asyncio
async def test_primeiro_trocado_pelo_put_de_hoje(client, auth_as, cena, db):
    """A leitura usa o novo e tira a repetida; desmarcado, a geral fica vazia. A versão muda."""
    auth_as(cena.admin)
    d = await _gravou(client, "a019.ci", [".sp", ".ra", ".pi"], [])
    await _prioridade_de_hoje(client, "a019.ci", "ra")
    novo = await _get(client, "a019.ci")
    assert novo["geral"] == [".ra", ".pi"]
    assert novo["versao"] != d["versao"]
    _recusa(await _put(client, "a019.ci", [".sp"], [], d["versao"]), MSG_MUDARAM, status=409)
    await _prioridade_de_hoje(client, "a019.ci", None)
    assert (await _get(client, "a019.ci"))["geral"] == []
    # Gravar com a geral vazia limpa também a linha escondida: o próximo 1º não traz o 2º velho.
    assert len(await _linhas(db, "a019")) == 1
    await _gravou(client, "a019.ci", [], [])
    assert await _linhas(db, "a019") == []
    await _prioridade_de_hoje(client, "a019.ci", "sp")
    assert (await _get(client, "a019.ci"))["geral"] == [".sp"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("guardada", "hoje", "pedida"),
    [
        ([".sp", ".ra", ".pi"], None, [".ci"]),
        ([".sp", ".ci"], "ci", [".sp"]),
        ([".sp", ".ra", ".pi"], "ra", [".ci", ".pi"]),
    ],
)
async def test_tag_escondida_pelo_put_de_hoje_nao_volta_sozinha(
    client, auth_as, cena, guardada, hoje, pedida
):
    auth_as(cena.admin)
    await _gravou(client, "a019.ci", guardada, [])
    await _prioridade_de_hoje(client, "a019.pi", hoje)
    assert (await _gravou(client, "a019.ci", pedida, []))["geral"] == pedida


@pytest.mark.asyncio
async def test_linha_criada_pelo_cadastro_no_meio_nao_vira_regras_mudaram(
    client, auth_as, cena, db, monkeypatch
):
    """O número ainda sem linha em produto_regras, e o cadastro grava outro campo no mesmo instante:
    a segunda volta grava por cima, sem perder o que a pessoa montou nem o outro campo."""
    auth_as(cena.admin)
    travar = pregras._travar
    voltas = []

    async def com_corrida(session, base):
        linha = await travar(session, base)
        voltas.append(linha)
        if len(voltas) == 1:
            assert linha is None
            db.add(ProdutoRegra(sku_base=base, ncm="85171300"))
            await db.commit()
        return linha

    monkeypatch.setattr(pregras, "_travar", com_corrida)
    assert (await _gravou(client, "dg054.ci", [".sp"], FOTOS))["geral"] == [".sp"]
    regra = await db.get(ProdutoRegra, "dg054", populate_existing=True)
    assert len(voltas) == 2
    assert (regra.prioridade_estoque, regra.ncm) == ("sp", "85171300")


# ================================================================ recusas


@pytest.mark.asyncio
async def test_cada_recusa_com_a_frase_da_tela_e_nada_gravado(client, auth_as, cena, db):
    auth_as(cena.admin)
    d = await _gravou(client, "dg054.ci", [".sp"], FOTOS)
    antes = [(r.id, r.dias, r.hora_fim, r.tags) for r in await _linhas(db, "dg054")]
    ok = [".sp"]
    casos = [
        ([".sp", ".sp"], FOTOS, "A tag .sp está duas vezes na regra geral."),
        ([".sp", ".cd"], FOTOS, MSG_TAG),
        ([".us"], FOTOS, MSG_TAG),
        ([".sp", ".ra"], FOTOS, "Não há dg054.ra ativo no Estoque."),
        ([".pi"], FOTOS, "Não há dg054.pi ativo no Estoque."),
        (ok, [_esp(SEMANA, "00:00", "11:59", None)], "Escolha a tag de envio da regra."),
        (ok, [_esp(SEMANA, "00:00", "11:59", " ")], "Escolha a tag de envio da regra."),
        (ok, [_esp([], "00:00", "11:59", ".sp")], "Escolha pelo menos um dia da semana."),
        (ok, [_esp([0], "24:00", "24:30", ".sp")], "Horário inválido."),
        (ok, [_esp([0], "00:00", "23:60", ".sp")], "Horário inválido."),
        (ok, [_esp([0], "", "23:59", ".sp")], "Horário inválido."),
        (ok, [_esp([0], 8, "23:59", ".sp")], "Horário inválido."),
        (
            ok,
            [_esp([0], "22:00", "06:00", ".sp")],
            "O fim vem antes do início. Para passar da meia-noite, faça duas regras.",
        ),
        (ok, [_esp([0], "00:00", "11:59", ".cd")], MSG_TAG),
        (ok, [_esp([0], "00:00", "11:59", ".ra")], "Não há dg054.ra ativo no Estoque."),
        (
            ok,
            [_esp([0], "11:00", "13:00", ".ci"), _esp(SEMANA, "00:00", "11:59", ".sp")],
            "Duas regras se cruzam: Seg a Sex 00:00–11:59 e Seg 11:00–13:00.",
        ),
        (
            # As pontas contam.
            ok,
            [_esp([5], "08:00", "12:00", ".ci"), _esp([5, 6], "12:00", "18:00", ".sp")],
            "Duas regras se cruzam: Sáb 08:00–12:00 e Sáb e Dom 12:00–18:00.",
        ),
    ]
    for geral, especificas, frase in casos:
        _recusa(await _put(client, "dg054.ci", geral, especificas), frase)
    # Nada pela metade: a geral certa do mesmo PUT também não entra.
    r = await _put(client, "dg054.ci", [".ci"], [_esp([], "00:00", "11:59", ".sp")])
    assert r.status_code == 400
    assert await _primeira(db, "dg054") == "sp"
    assert [(r.id, r.dias, r.hora_fim, r.tags) for r in await _linhas(db, "dg054")] == antes
    assert (await _get(client, "dg054.ci")) == d


@pytest.mark.asyncio
async def test_recusa_pelo_produto_e_formato(client, auth_as, cena):
    auth_as(cena.admin)
    for sku in ("dg054.ci+a003.ci", "b025.12", "z2826", "dg054.us", "dg099.ci"):
        _recusa(await _put(client, sku, [], []), MSG_FORA, "prioridade_fora")
    versao = (await _get(client, "dg054.ci"))["versao"]
    completo = {"geral": [], "especificas": [], "versao": versao}
    for falta in completo:
        corpo = {k: v for k, v in completo.items() if k != falta}
        r = await client.put(_url("dg054.ci"), json=corpo)
        _recusa(r, f"Faltou mandar: {falta}.", "campo_obrigatorio")
    r = await client.put(_url("dg054.ci"), json={**completo, "modo": "ativo"})
    _recusa(r, "Campo que não existe aqui: modo.", "campo_desconhecido")
    for geral, especificas in (
        ("sp", []),
        ([1], []),
        ([None], []),
        ([], "x"),
        ([], ["x"]),
        ([], [_esp([7], "00:00", "01:00", ".sp")]),
        ([], [_esp([True], "00:00", "01:00", ".sp")]),
        ([], [_esp("0", "00:00", "01:00", ".sp")]),
        ([], [_esp([0], "00:00", "01:00", ".sp", id="x")]),
        ([], [_esp([0], "00:00", "01:00", ".sp")] * 101),
    ):
        r = await _put(client, "dg054.ci", geral, especificas)
        assert (r.status_code, r.json()["detail"]["code"]) == (400, "regras_invalidas")
    assert (await client.get(_url(".ra"))).status_code == 400


@pytest.mark.asyncio
async def test_tag_que_ficou_inativa_so_sai(client, auth_as, cena, db):
    """O que já estava guardado passa; a tag continua nas opções com ativo false."""
    auth_as(cena.admin)
    d = await _gravou(client, "a019.ci", [".sp", ".ra"], [_esp([6], "08:00", "10:00", ".ra")])
    await db.execute(update(Product).where(Product.sku == "a019.ra").values(situacao="I"))
    await db.commit()
    agora = await _get(client, "a019.ci")
    assert {"tag": ".ra", "ativo": False, "disponivel": None} in agora["opcoes"]
    assert agora["versao"] == d["versao"]
    # Sem mexer nas linhas do .ra: passa, e a nova entra.
    nova = _esp([0], "08:00", "10:00", ".ci")
    d2 = await _gravou(client, "a019.ci", agora["geral"], [*agora["especificas"], nova])
    assert len(d2["especificas"]) == 2
    # Mexer em outra tag da geral não esbarra nele.
    await _gravou(client, "a019.ci", [".sp", ".ra", ".pi"], d2["especificas"])
    await _gravou(client, "a019.ci", [".sp", ".ra"], d2["especificas"])
    # Levar para o 1º ou mudar a regra dele recusa; tirar, pode.
    frase = "Não há a019.ra ativo no Estoque."
    _recusa(await _put(client, "a019.ci", [".ra", ".sp"], d2["especificas"]), frase)
    mudada = [{**e, "ate": "10:30"} for e in d2["especificas"] if e["tag"] == ".ra"]
    _recusa(await _put(client, "a019.ci", d2["geral"], mudada), frase)
    d3 = await _gravou(client, "a019.ci", [".sp"], [])
    assert all(o["ativo"] for o in d3["opcoes"])
    _recusa(await _put(client, "a019.ci", [".sp", ".ra"], []), frase)


@pytest.mark.asyncio
async def test_guardada_com_uma_tag_de_venda_so_ainda_da_para_tirar(client, auth_as, cena, db):
    auth_as(cena.admin)
    await _gravou(client, "dg054.ci", [".sp"], [])
    await db.execute(update(Product).where(Product.sku == "dg054.sp").values(situacao="I"))
    await db.commit()
    d = await _get(client, "dg054.ci")
    assert (d["motivo"], d["pode_editar"], d["geral"]) == (None, True, [".sp"])
    d = await _gravou(client, "dg054.ci", [], [])
    assert d["motivo"] == "sem_outra_tag"


@pytest.mark.asyncio
async def test_versao_velha_e_id_que_nao_existe_mais(client, auth_as, cena, db):
    auth_as(cena.admin)
    d = await _gravou(client, "dg054.ci", [".sp", ".ci"], FOTOS)
    d2 = await _gravou(client, "dg054.ci", [".sp"], d["especificas"])
    velha = await _put(client, "dg054.ci", [".sp"], [], d["versao"])
    _recusa(velha, MSG_MUDARAM, "regras_mudaram", 409)
    # Id de uma regra que saiu (ou de outro produto), com a versão certa.
    a019 = await _gravou(client, "a019.ci", [".sp"], FOTOS[:1])
    r = await _put(client, "dg054.ci", [".sp"], a019["especificas"])
    _recusa(r, MSG_MUDARAM, "regras_mudaram", 409)
    r = await _put(client, "dg054.ci", [".sp"], [d2["especificas"][0]] * 2)
    _recusa(r, MSG_MUDARAM, "regras_mudaram", 409)
    assert await _get(client, "dg054.ci") == d2
    assert len(await _linhas(db, "a019")) == 1


# ================================================================ Histórico


@pytest.mark.asyncio
async def test_historico_com_nomes_claros(client, db: AsyncSession, cena):
    token, _, _ = issue_session_token(sub=cena.admin.open_id, role=cena.admin.role.value)
    client.cookies.set(get_settings().cookie_name, token)
    d = await _gravou(client, "dg054.ci", [".sp", ".ci"], FOTOS[:1])
    regra = {**d["especificas"][0], "dias": [0, 2, 4], "ate": "10:30"}
    await _gravou(client, "dg054.ci", [".sp"], [regra])
    alteracoes = list(
        (
            await db.execute(
                select(HistoricoAlteracao)
                .where(HistoricoAlteracao.tabela == "produto_prioridade_regras")
                .order_by(HistoricoAlteracao.id)
            )
        ).scalars()
    )
    assert sorted(a.operacao for a in alteracoes) == ["D", "I", "I", "U"]
    assert {a.rotulo for a in alteracoes} == {"dg054"}
    fk = await leitura.nomes_de_fk(db, alteracoes)
    criadas = [a for a in alteracoes if a.operacao == "I"]
    vistos = [{c["nome"]: c["depois"] for c in leitura.campos(a, fk)} for a in criadas]
    especifica = next(v for v in vistos if "Dias da semana" in v)
    assert especifica["Dias da semana"] == "Seg a Sex"
    assert (especifica["Das"], especifica["Às"]) == ("00:00", "11:59")
    assert especifica["Tags de envio, em ordem"] == ".sp"
    geral = next(v for v in vistos if v is not especifica)
    assert (geral["Tipo"], geral["Tags de envio, em ordem"]) == ("regra geral", ".ci")
    mudou = leitura.campos(next(a for a in alteracoes if a.operacao == "U"), fk)
    assert {c["nome"]: (c["antes"], c["depois"]) for c in mudou if c["campo"] != "tipo"} == {
        "Dias da semana": ("Seg a Sex", "Seg, Qua e Sex"),
        "Às": ("11:59", "10:30"),
    }
    assert nomes.nome_tabela("produto_prioridade_regras") == "Regra de prioridade (Estoque)"


def test_o_registro_do_robo_fica_fora_do_historico():
    cobertas = hsql.a_cobrir(["produto_prioridade_regras", "prioridade_regras_registro"])
    assert cobertas == ["produto_prioridade_regras"]


def test_texto_dos_dias():
    assert texto_dias(range(7)) == "Todos os dias"
    assert texto_dias([4, 0, 1, 2, 3]) == "Seg a Sex"
    assert texto_dias([4, 5, 6]) == "Sex a Dom"
    assert texto_dias([0, 2, 4]) == "Seg, Qua e Sex"
    assert texto_dias([0, 1, 2, 4]) == "Seg, Ter, Qua e Sex"
    assert texto_dias([5, 6]) == "Sáb e Dom"
    assert texto_dias([6]) == "Dom"
    assert texto_dias([]) == "—"


# ================================================================ sem as tabelas


@pytest.mark.asyncio
async def test_sem_as_tabelas_so_as_rotas_novas_falham(client, auth_as, cena, db):
    """Com o código no ar e a migration não: o cadastro de sempre lê e grava como hoje."""
    auth_as(cena.admin)
    s = f'"{Base.metadata.schema}"'
    tabela = f"{s}.produto_prioridade_regras"
    await db.execute(text(f"ALTER TABLE {tabela} RENAME TO produto_prioridade_regras_fora"))
    await db.commit()
    try:
        await _prioridade_de_hoje(client, "dg054.ci", "sp")
        assert (await client.get(f"{ROTA}/dg054.ci")).json()["prioridade_estoque"] == "sp"
        r = await client.post(f"{ROTA}/lista", json={"produtos": [{"sku": "dg054.ci"}]})
        assert r.json()["produtos"]["dg054.ci"]["prioridade_estoque"] == "sp"
        with pytest.raises(Exception, match="produto_prioridade_regras"):
            await client.get(_url("dg054.ci"))
    finally:
        await db.rollback()
        await db.execute(text(f"ALTER TABLE {tabela}_fora RENAME TO produto_prioridade_regras"))
        await db.commit()


# ================================================================ migration 0555


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0555", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _catalogo(db: AsyncSession, schema: str, tabela: str) -> dict:
    def limpo(s: str | None) -> str | None:
        return s.replace(f'"{schema}".', "").replace(f"{schema}.", "") if s else s

    p = {"s": schema, "t": tabela}
    consultas = {
        "colunas": "SELECT column_name, udt_name, is_nullable, column_default, "
        "generation_expression FROM information_schema.columns "
        "WHERE table_schema = :s AND table_name = :t ORDER BY column_name",
        "constraints": "SELECT co.conname, pg_get_constraintdef(co.oid) FROM pg_constraint co "
        "JOIN pg_class cl ON cl.oid = co.conrelid JOIN pg_namespace n ON n.oid = cl.relnamespace "
        "WHERE n.nspname = :s AND cl.relname = :t ORDER BY co.conname",
        "indices": "SELECT indexname, indexdef FROM pg_indexes "
        "WHERE schemaname = :s AND tablename = :t ORDER BY indexname",
    }
    return {
        nome: [tuple(limpo(v) for v in r) for r in (await db.execute(text(q), p)).all()]
        for nome, q in consultas.items()
    }


@pytest.mark.asyncio
async def test_0555_igual_ao_modelo_checks_e_desce(db: AsyncSession):
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    mod = _carregar()
    assert mod.revision == "0555_prioridade_regras"
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1
    # As tags do CHECK são as da Prioridade de hoje.
    assert str(list(modelo.PRIORIDADE_ESTOQUE_TAGS)) in modelo.CHECK_PRIORIDADE_REGRA_TAGS

    do_modelo, rascunho = Base.metadata.schema, f"{Base.metadata.schema}_m0555"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    await db.execute(text(f'CREATE TABLE "{rascunho}".users (id uuid PRIMARY KEY)'))
    await db.commit()

    def _rodar(conn, passo: str) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, passo)()

    mod.SCHEMA = rascunho
    try:
        for _volta in range(2):
            await (await db.connection()).run_sync(_rodar, "upgrade")
            await db.commit()
            for tabela in (mod.REGRAS, mod.REGISTRO):
                novo = await _catalogo(db, rascunho, tabela)
                assert novo["colunas"], tabela
                # O 'dv' do modelo é da 0569 (M-463).
                vivo = await _catalogo(db, do_modelo, tabela)
                vivo["constraints"] = [
                    (nome, regra.replace("'dv'::text, ", "")) for nome, regra in vivo["constraints"]
                ]
                assert novo == vivo, tabela
            if _volta == 0:
                await _checks(db, f'"{rascunho}".{mod.REGRAS}')
            await (await db.connection()).run_sync(_rodar, "downgrade")
            await db.commit()
            assert (await _catalogo(db, rascunho, mod.REGRAS))["colunas"] == []
            assert (await _catalogo(db, rascunho, mod.REGISTRO))["colunas"] == []
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


async def _checks(db: AsyncSession, tabela: str) -> None:
    inserir = (
        f"INSERT INTO {tabela} (sku_base, tipo, dias, hora_inicio, hora_fim, tags) VALUES "
        "('dg054', :tipo, CAST(:dias AS smallint[]), CAST(:de AS time), CAST(:ate AS time), "
        "CAST(:tags AS text[]))"
    )
    geral = {"tipo": "geral", "dias": None, "de": None, "ate": None, "tags": ["ci", "ra"]}
    esp = {"tipo": "especifica", "dias": [0, 6], "de": time(8), "ate": time(8), "tags": ["sp"]}
    for boa in (geral, esp, esp):
        await db.execute(text(inserir), boa)
    await db.commit()
    for ruim in (
        geral,  # uma geral por número
        {**esp, "tipo": "outra"},
        {**esp, "tags": []},
        {**esp, "tags": ["cd"]},
        {**esp, "tags": ["sp", "ci"]},
        {**esp, "dias": []},
        {**esp, "dias": [7]},
        {**esp, "dias": None},
        {**esp, "ate": time(7, 59)},
        {**esp, "ate": None},
        {**geral, "dias": [0]},
    ):
        with pytest.raises(IntegrityError):
            await db.execute(text(inserir), ruim)
        await db.rollback()
