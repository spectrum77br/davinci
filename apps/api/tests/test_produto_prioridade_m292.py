"""M-292 (02/12/2026): a Prioridade de estoque no servidor do cadastro do Estoque (ex-Produtos 2).

Pedido do dono: "acrescentar campo prioridade" no produto, só quando ele é simples e tem o mesmo
número em outra tag de venda, e só para a tag que existir diferente dele ("No caso do dg050.ci, ele
só poderia ir para .sp, pois não existe a tag desse produto em .ra."). Cobre:
- a migration 0551 (depois da 0547, uma ponta só): `produto_regras.prioridade_estoque` varchar(2)
  vazia, CHECK ci/pi/ra/sa/sp validado, igual ao modelo; desce e sobe de novo;
- GET: o EXEMPLO do pedido (dg054.ci: .sp 155; dg054.sp: .ci 117; dg053.ci: .sp 0; dg010.pi: .sp
  16; dg019.ra: .sp 55; a019.ci: .pi, .ra e .sp sem o .cd) e as vazias (a019.cd, z2826, kit
  dg010.pi+a020.pi, .us, fora do cadastro, excluído); A–Z, estoque 0, código repetido uma vez só,
  maiúscula, formato vazio conta como simples e situação vazia como ativa (igual no GET, no PUT e
  na lista, como o Controle de Estoque);
- PUT: "sp", ".sp", "SP" guardam "sp"; null e "" tiram; cria como a Cor; cada recusa (400 no
  formato _erro, nada gravado, nem o outro campo do mesmo PUT); alvo inativo ou kit; a tag guardada
  que ficou inativa (ativo false, estoque null, só desmarca); só administrador;
- vale para o número inteiro (a019, item 2); o kit não herda da peça; PUT de outro campo não mexe;
- a lista (POST /lista): o valor pela mesma regra, null no kit, no inativo e na própria tag, com no
  máximo uma leitura a mais (nenhuma sem nada guardado); só acrescenta o campo;
- o Histórico mostra "Prioridade de estoque".
Só dados FALSOS; nenhuma rede.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from httpx import AsyncClient
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.historico import leitura, nomes
from app.models import (
    Base,
    HistoricoAlteracao,
    Product,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    UserRole,
)
from app.models import produto_regras as modelo_regras
from app.models.produto_cadastro import CHAVE_COR, CHAVE_TAG_ENVIO
from app.security.jwt import issue_session_token
from app.services import produto_prioridade as pprio
from app.services.estoque_familia import LOTES_DE_PRIORIDADE
from tests.conftest import TEST_SCHEMA

pytestmark = pytest.mark.asyncio

ROTA = "/api/produto-regras"
CAMPO = "prioridade_estoque"
OPCOES = "prioridade_opcoes"
TAGS = (".cd", ".ci", ".dv", ".pi", ".ra", ".sa", ".sp")
MSG_FORA = "Só produto simples com o mesmo número em outra tag."
MSG_TAG = "Escolha uma tag de venda: .ci, .dv, .pi, .ra, .sa ou .sp."
MSG_PROPRIA = "Escolha uma tag diferente da deste produto."
_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0551_produto_regras_prioridade.py"

# (sku, formato, situação, estoque) do cadastro de mentira (`products`).
_PRODUTOS = (
    # O exemplo do pedido.
    ("dg054.ci", "S", "A", 117),
    ("dg054.sp", "S", "A", 155),
    ("dg054.ra", "S", "I", 40),  # inativo: não é opção (alvo inativo)
    ("dg054.us", "S", "A", 3),  # .us não é tag de envio: fora
    ("dg053.ci", "S", "A", 30),
    ("dg053.sp", "S", "A", 0),  # estoque 0 também aparece
    ("dg053.pi", "E", "A", 9),  # formato E (kit no Bling): não é opção (alvo kit)
    ("dg010.pi", "S", "A", 5),
    ("dg010.sp", "S", "A", 16),
    ("a020.pi", "S", "A", 50),
    ("dg010.pi+a020.pi", "E", "A", 5),
    ("dg019.ra", "S", "A", 40),
    ("dg019.sp", "S", "A", 55),
    ("a019.ci", "S", "A", 11),
    ("a019.pi", "S", "A", 12),
    ("a019.ra", "S", "A", 13),
    ("a019.sp", "S", "A", 14),
    ("a019.cd", "S", "A", 999),  # .cd não é tag de venda: nunca aparece
    ("z2826", "S", "A", 7),
    ("dg050.ci", "S", "A", 8),
    ("dg050.sp", "S", "A", 6),
    # Formato vazio conta como simples (o do produto recém-importado, convenção do Estoque).
    ("dg060.ci", None, "A", 1),
    ("dg060.sp", None, "A", 2),
    # O próprio produto excluído (fora do cadastro) e o inativo (pode ter; a lista mostra null).
    ("dg070.ci", "S", "E", 1),
    ("dg070.sp", "S", "A", 1),
    ("dg071.ci", "S", "I", 1),
    ("dg071.sp", "S", "A", 21),
    # Situação vazia conta como ativa (02/12/2026, como o Controle de Estoque): no alvo, no próprio
    # produto e nos dois (o recém-importado do Bling, com formato e situação vazios).
    ("dg080.ci", "S", "A", 3),
    ("dg080.sp", "S", None, 4),
    ("dg081.ci", "S", None, 5),
    ("dg081.sp", "S", "A", 6),
    ("dg082.ci", None, None, 7),
    ("dg082.sp", None, None, 0),
)


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    """A lista "Tag de envio" (de hoje: .cd .ci .pi .ra .sa .sp), uma Cor, um administrador, quem só
    vê e o cadastro de mentira, com o dg054.sp repetido (outro dono, maiúscula, inativo)."""
    admin = await make_user(role=UserRole.ADMIN)
    leitor = await make_user(permissions={"tabela_precos_produtos": {"view": True}})
    dono = await make_user()
    outro_dono = await make_user()
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    tipo_cor = ProdutoCadastroTipo(nome="Cor", chave=CHAVE_COR)
    db.add_all([tag, tipo_cor])
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in TAGS)
    branca = ProdutoCadastro(tipo_id=tipo_cor.id, nome="Branca")
    db.add(branca)
    db.add_all(
        Product(user_id=dono.id, sku=s, name=f"Produto {s}", formato=f, situacao=sit, stock=e)
        for s, f, sit, e in _PRODUTOS
    )
    db.add(
        Product(
            user_id=outro_dono.id,
            sku=" DG054.SP ",
            name="Repetido",
            formato="S",
            situacao="I",
            stock=999,
        )
    )
    await db.commit()
    await db.execute(
        text(
            f'CREATE TABLE IF NOT EXISTS "{TEST_SCHEMA}".pricing_product_variant ('
            " pricing_product_id uuid NOT NULL, segment_id uuid, variant_norm text NOT NULL,"
            " vlen int NOT NULL)"
        )
    )
    await db.execute(text(f'DELETE FROM "{TEST_SCHEMA}".pricing_product_variant'))
    await db.commit()
    return SimpleNamespace(admin=admin, leitor=leitor, dono=dono, branca=branca)


async def _get(client: AsyncClient, sku: str) -> dict:
    r = await client.get(f"{ROTA}/{sku}")
    assert r.status_code == 200, r.text
    return r.json()


async def _put(client: AsyncClient, sku: str, corpo: dict):
    return await client.put(f"{ROTA}/{sku}", json=corpo)


async def _guardada(db: AsyncSession, base: str) -> str | None:
    regra = await db.get(ProdutoRegra, base, populate_existing=True)
    return regra.prioridade_estoque if regra is not None else None


def _op(tag: str, sku: str, estoque: int | None, ativo: bool = True) -> dict:
    return {"tag": tag, "sku": sku, "estoque": estoque, "ativo": ativo}


def _recusa(r, code: str, message: str) -> None:
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == {"code": code, "message": message}


# ================================================================ leitura (GET)


async def test_exemplo_do_pedido_as_opcoes(client, auth_as, cena):
    auth_as(cena.admin)
    esperado = {
        "dg054.ci": [_op(".sp", "dg054.sp", 155)],
        "dg054.sp": [_op(".ci", "dg054.ci", 117)],
        "dg053.ci": [_op(".sp", "dg053.sp", 0)],
        "dg010.pi": [_op(".sp", "dg010.sp", 16)],
        "dg019.ra": [_op(".sp", "dg019.sp", 55)],
        "a019.ci": [
            _op(".pi", "a019.pi", 12),
            _op(".ra", "a019.ra", 13),
            _op(".sp", "a019.sp", 14),
        ],
        # O do dono: dg050.ci só pode ir para .sp (não existe dg050.ra).
        "dg050.ci": [_op(".sp", "dg050.sp", 6)],
        # Formato vazio conta como simples.
        "dg060.ci": [_op(".sp", "dg060.sp", 2)],
        # Sem outra tag: pode ter, mas não há opção.
        "a020.pi": [],
    }
    for sku, opcoes in esperado.items():
        d = await _get(client, sku)
        assert d[CAMPO] is None, sku
        assert d[OPCOES] == opcoes, sku


async def test_vazias_fora_do_produto_simples_com_tag_de_venda(client, auth_as, cena, db):
    """a019.cd (.cd não é de venda), z2826 (sem tag), o kit, .us (nem é tag de envio), código fora
    do cadastro e produto excluído: null e lista vazia — mesmo com prioridade guardada no número."""
    auth_as(cena.admin)
    assert (await _put(client, "a019.ci", {CAMPO: "sp"})).status_code == 200
    assert (await _put(client, "dg010.pi", {CAMPO: "sp"})).status_code == 200
    assert (await _put(client, "dg054.ci", {CAMPO: "sp"})).status_code == 200
    for sku in ("a019.cd", "z2826", "dg010.pi+a020.pi", "dg054.us", "dg099.ci", "dg070.ci"):
        d = await _get(client, sku)
        assert (d[CAMPO], d[OPCOES]) == (None, []), sku
    # O que estava guardado no número continua (a019.cd não apaga nada).
    assert await _guardada(db, "a019") == "sp"


async def test_codigo_repetido_sai_uma_vez_e_maiuscula_nao_importa(client, auth_as, cena, db):
    """O dg054.sp tem duas linhas (" DG054.SP " de outro dono, inativa): sai uma vez só, a ativa,
    com o estoque dela. O endereço em maiúscula vale igual."""
    auth_as(cena.admin)
    d = await _get(client, "DG054.CI")
    assert d[OPCOES] == [_op(".sp", "dg054.sp", 155)]
    # Duas linhas ATIVAS do mesmo código (maiúscula diferente): uma opção só.
    db.add(
        Product(user_id=cena.admin.id, sku="A019.PI", name="Repetido", formato="S", situacao="A")
    )
    await db.commit()
    tags = [o["tag"] for o in (await _get(client, "a019.ci"))[OPCOES]]
    assert tags == [".pi", ".ra", ".sp"]


async def test_situacao_vazia_conta_como_ativa_no_get_no_put_e_na_lista(client, auth_as, cena, db):
    """02/12/2026: a situação vazia (o produto recém-importado do Bling) conta como ativa, como no
    Controle de Estoque e como o formato vazio conta como simples — a mesma regra nas opções, na
    conferência do PUT e na lista. Antes o dg080.sp aparecia no Estoque mas o PUT dizia "Não há
    dg080.sp ativo no Estoque.", e o dg081.ci com .sp guardada mostrava null na lista."""
    auth_as(cena.admin)
    # O alvo com situação vazia é opção e aceita o PUT.
    assert (await _get(client, "dg080.ci"))[OPCOES] == [_op(".sp", "dg080.sp", 4)]
    r = await _put(client, "dg080.ci", {CAMPO: "sp"})
    assert r.status_code == 200, r.text
    assert await _guardada(db, "dg080") == "sp"
    # O próprio produto com situação vazia: o GET e a lista mostram o mesmo valor.
    assert (await _get(client, "dg081.ci"))[OPCOES] == [_op(".sp", "dg081.sp", 6)]
    assert (await _put(client, "dg081.ci", {CAMPO: ".SP"})).status_code == 200
    assert (await _get(client, "dg081.ci"))[CAMPO] == "sp"
    # Os dois vazios (formato e situação): opção pelos dois lados, estoque 0 também.
    assert (await _get(client, "dg082.ci"))[OPCOES] == [_op(".sp", "dg082.sp", 0)]
    assert (await _get(client, "dg082.sp"))[OPCOES] == [_op(".ci", "dg082.ci", 7)]
    assert (await _put(client, "dg082.sp", {CAMPO: "ci"})).status_code == 200
    corpo = {"produtos": [{"sku": s} for s in ("dg080.ci", "dg081.ci", "dg082.sp", "dg082.ci")]}
    r = await client.post(f"{ROTA}/lista", json=corpo)
    assert r.status_code == 200, r.text
    p = r.json()["produtos"]
    assert {s: p[s][CAMPO] for s in p} == {
        "dg080.ci": "sp",
        "dg081.ci": "sp",  # situação vazia: não é inativo
        "dg082.sp": "ci",
        "dg082.ci": None,  # a própria tag
    }
    # Situação I continua inativa: o mesmo alvo inativado sai das opções e o PUT recusa.
    await db.execute(update(Product).where(Product.sku == "dg080.sp").values(situacao="I"))
    await db.commit()
    assert (await _get(client, "dg080.ci"))[OPCOES] == [_op(".sp", "dg080.sp", None, ativo=False)]
    _recusa(
        await _put(client, "dg080.ci", {CAMPO: "sp"}),
        "prioridade_sem_ativo",
        "Não há dg080.sp ativo no Estoque.",
    )


# ================================================================ gravação (PUT)


async def test_sp_ponto_sp_e_maiuscula_guardam_sp_null_e_vazio_tiram(client, auth_as, cena, db):
    auth_as(cena.admin)
    # Sem registro: tirar o que não existe não cria nada (como a Cor).
    for vazio in (None, "", "  "):
        r = await _put(client, "dg054.ci", {CAMPO: vazio})
        assert r.status_code == 200, r.text
        assert r.json()[CAMPO] is None
    assert await db.get(ProdutoRegra, "dg054") is None
    for valor in ("sp", ".sp", "SP", " .Sp "):
        r = await _put(client, "dg054.ci", {CAMPO: valor})
        assert r.status_code == 200, (valor, r.text)
        # A resposta já traz o gravado.
        assert r.json()[CAMPO] == "sp", valor
        assert r.json()[OPCOES] == [_op(".sp", "dg054.sp", 155)], valor
        assert await _guardada(db, "dg054") == "sp", valor
        assert (await _get(client, "dg054.ci"))[CAMPO] == "sp", valor
        for vazio in (None, ""):
            r = await _put(client, "dg054.ci", {CAMPO: vazio})
            assert r.status_code == 200, r.text
            assert r.json()[CAMPO] is None
            # O registro fica (como a Cor), com a coluna vazia.
            regra = await db.get(ProdutoRegra, "dg054", populate_existing=True)
            assert regra is not None and regra.prioridade_estoque is None
            assert (await _put(client, "dg054.ci", {CAMPO: valor})).status_code == 200
    # Pelo outro lado do número, a tag de lá.
    r = await _put(client, "dg054.sp", {CAMPO: "CI"})
    assert r.status_code == 200 and r.json()[CAMPO] == "ci"
    assert await _guardada(db, "dg054") == "ci"


async def test_tag_com_estoque_zero_pode(client, auth_as, cena, db):
    auth_as(cena.admin)
    r = await _put(client, "dg053.ci", {CAMPO: "sp"})
    assert r.status_code == 200, r.text
    assert r.json()[CAMPO] == "sp"
    assert r.json()[OPCOES] == [_op(".sp", "dg053.sp", 0)]
    assert await _guardada(db, "dg053") == "sp"


async def test_recusa_fora_do_produto_simples(client, auth_as, cena, db):
    auth_as(cena.admin)
    assert (await _put(client, "a019.ci", {CAMPO: "sp"})).status_code == 200
    for sku in ("a019.cd", "z2826", "dg010.pi+a020.pi", "dg054.us", "dg099.ci", "dg070.ci"):
        for valor in ("sp", "ci", None, ""):
            r = await _put(client, sku, {CAMPO: valor})
            _recusa(r, "prioridade_fora", MSG_FORA)
    # Nada gravado: o a019 continua com .sp (o null no a019.cd não apagou) e o resto sem registro.
    assert await _guardada(db, "a019") == "sp"
    for base in ("z2826", "dg010+a020", "dg054.us", "dg099", "dg070"):
        assert await db.get(ProdutoRegra, base) is None, base


async def test_recusa_o_que_nao_e_tag_de_venda(client, auth_as, cena, db):
    auth_as(cena.admin)
    ruins = ("cd", ".cd", "us", "xx", "s", ".", "..sp", "sp.", "s p", 5, True, ["sp"], {"t": 1})
    for ruim in ruins:
        r = await _put(client, "dg054.ci", {CAMPO: ruim})
        _recusa(r, "prioridade_tag_invalida", MSG_TAG)
    assert await db.get(ProdutoRegra, "dg054") is None


async def test_recusa_a_tag_do_proprio_produto(client, auth_as, cena, db):
    auth_as(cena.admin)
    casos = (("dg054.ci", "ci"), ("dg054.ci", ".CI"), ("dg054.sp", "sp"), ("a019.ra", "ra"))
    for sku, valor in casos:
        r = await _put(client, sku, {CAMPO: valor})
        _recusa(r, "prioridade_tag_do_produto", MSG_PROPRIA)
    assert await db.get(ProdutoRegra, "dg054") is None
    assert await db.get(ProdutoRegra, "a019") is None


async def test_recusa_tag_sem_produto_simples_e_ativo(client, auth_as, cena, db):
    """Alvo inativo (dg054.ra), alvo kit (dg053.pi, formato E), tag que não existe no número
    (dg050.ra, o exemplo do dono) e alvo excluído (dg070.ci, visto do dg070.sp)."""
    auth_as(cena.admin)
    casos = (
        ("dg054.ci", "ra", "dg054.ra"),
        ("dg053.ci", "pi", "dg053.pi"),
        ("dg050.ci", "ra", "dg050.ra"),
        ("dg050.ci", ".PI", "dg050.pi"),
        ("dg070.sp", "ci", "dg070.ci"),
        ("a020.pi", "sp", "a020.sp"),
    )
    for sku, valor, alvo in casos:
        r = await _put(client, sku, {CAMPO: valor})
        _recusa(r, "prioridade_sem_ativo", f"Não há {alvo} ativo no Estoque.")
    for base in ("dg054", "dg053", "dg050", "dg070", "a020"):
        assert await db.get(ProdutoRegra, base) is None, base


async def test_recusa_nao_grava_o_outro_campo_do_mesmo_put(client, auth_as, cena, db):
    auth_as(cena.admin)
    for valor in ("ra", "ci", "xx"):
        r = await _put(client, "dg054.ci", {CAMPO: valor, "cor_id": str(cena.branca.id)})
        assert r.status_code == 400, valor
    assert await db.get(ProdutoRegra, "dg054") is None
    r = await _put(client, "a019.cd", {CAMPO: "sp", "cor_id": str(cena.branca.id)})
    assert r.status_code == 400
    assert await db.get(ProdutoRegra, "a019") is None


async def test_vale_para_o_numero_inteiro_a019(client, auth_as, cena, db):
    """Item 2: .sp gravada no a019.ci vale também no a019.pi e no a019.ra; no a019.sp (a própria
    tag) é null; o a019.cd segue vazio."""
    auth_as(cena.admin)
    r = await _put(client, "a019.ci", {CAMPO: "sp"})
    assert r.status_code == 200 and r.json()["sku_base"] == "a019"
    assert await _guardada(db, "a019") == "sp"
    for sku in ("a019.pi", "A019.RA"):
        assert (await _get(client, sku))[CAMPO] == "sp", sku
    sp = await _get(client, "a019.sp")
    assert sp[CAMPO] is None
    assert [o["tag"] for o in sp[OPCOES]] == [".ci", ".pi", ".ra"]
    assert ((await _get(client, "a019.cd"))[CAMPO], (await _get(client, "a019.cd"))[OPCOES]) == (
        None,
        [],
    )
    # Trocar pelo a019.ra: vale para todos de novo.
    assert (await _put(client, "a019.ra", {CAMPO: "pi"})).status_code == 200
    assert (await _get(client, "a019.ci"))[CAMPO] == "pi"
    assert (await _get(client, "a019.pi"))[CAMPO] is None


async def test_tag_guardada_que_ficou_inativa_so_desmarca(client, auth_as, cena, db):
    auth_as(cena.admin)
    assert (await _put(client, "dg019.ra", {CAMPO: "sp"})).status_code == 200
    # O dg019.sp foi inativado: a guardada segue nas opções, ativo false e estoque null.
    await db.execute(update(Product).where(Product.sku == "dg019.sp").values(situacao="I"))
    await db.commit()
    d = await _get(client, "dg019.ra")
    assert d[CAMPO] == "sp"
    assert d[OPCOES] == [_op(".sp", "dg019.sp", None, ativo=False)]
    # Não dá para escolher de novo; dá para desmarcar.
    _recusa(
        await _put(client, "dg019.ra", {CAMPO: "sp"}),
        "prioridade_sem_ativo",
        "Não há dg019.sp ativo no Estoque.",
    )
    assert await _guardada(db, "dg019") == "sp"
    r = await _put(client, "dg019.ra", {CAMPO: None})
    assert r.status_code == 200, r.text
    assert (r.json()[CAMPO], r.json()[OPCOES]) == (None, [])
    assert await _guardada(db, "dg019") is None
    # Código trocado (o a019.pi virou outro código): a guardada segue, inativa, entre as outras.
    assert (await _put(client, "a019.ci", {CAMPO: "pi"})).status_code == 200
    await db.execute(update(Product).where(Product.sku == "a019.pi").values(sku="a019x.pi"))
    await db.commit()
    d = await _get(client, "a019.ci")
    assert d[CAMPO] == "pi"
    assert d[OPCOES] == [
        _op(".pi", "a019.pi", None, ativo=False),
        _op(".ra", "a019.ra", 13),
        _op(".sp", "a019.sp", 14),
    ]


async def test_kit_nao_herda_da_peca(client, auth_as, cena, db):
    auth_as(cena.admin)
    assert (await _put(client, "dg010.pi", {CAMPO: "sp"})).status_code == 200
    kit = await _get(client, "dg010.pi+a020.pi")
    assert (kit[CAMPO], kit[OPCOES]) == (None, [])
    assert (await _get(client, "dg010.sp"))[CAMPO] is None  # a própria tag
    assert await db.get(ProdutoRegra, "dg010+a020") is None


async def test_put_de_outro_campo_nao_mexe(client, auth_as, cena, db):
    auth_as(cena.admin)
    assert (await _put(client, "dg054.ci", {CAMPO: "sp"})).status_code == 200
    # Sem a chave, nada muda.
    r = await _put(client, "dg054.ci", {"cor_id": str(cena.branca.id), "margem_min": 0.1})
    assert r.status_code == 200, r.text
    assert (r.json()[CAMPO], r.json()["cor"]) == ("sp", "Branca")
    assert await _guardada(db, "dg054") == "sp"
    assert (await _put(client, "dg054.ci", {"produto_modelo_fabricante": "X1"})).status_code == 200
    assert await _guardada(db, "dg054") == "sp"
    # E a prioridade não mexe nos outros.
    d = (await _put(client, "dg054.ci", {CAMPO: None})).json()
    assert (d[CAMPO], d["cor"], d["margem_min"], d["produto_modelo_fabricante"]) == (
        None,
        "Branca",
        0.1,
        "X1",
    )
    # Chave parecida continua recusada.
    for chave in ("prioridade", "prioridade_opcoes", "Prioridade de estoque"):
        r = await _put(client, "dg054.ci", {chave: "sp"})
        assert r.status_code == 400 and r.json()["detail"]["code"] == "campo_desconhecido", chave


async def test_so_o_administrador_grava_e_quem_ve_le(client, auth_as, cena, db):
    auth_as(cena.admin)
    assert (await _put(client, "dg054.ci", {CAMPO: "sp"})).status_code == 200
    auth_as(cena.leitor)
    d = await _get(client, "dg054.ci")
    assert (d[CAMPO], d[OPCOES], d["pode_editar"]) == (
        "sp",
        [_op(".sp", "dg054.sp", 155)],
        False,
    )
    for valor in ("ci", None, ""):
        assert (await _put(client, "dg054.sp", {CAMPO: valor})).status_code == 403
    assert (await _put(client, "a019.ci", {CAMPO: "sp"})).status_code == 403
    assert await _guardada(db, "dg054") == "sp"
    assert await db.get(ProdutoRegra, "a019") is None


# ================================================================ lista


async def test_lista_mostra_pela_regra_e_null_no_kit_inativo_e_propria_tag(
    client, auth_as, cena, db, monkeypatch
):
    auth_as(cena.admin)
    for sku, valor in (
        ("dg054.ci", "sp"),
        ("a019.ci", "sp"),
        ("dg010.pi", "sp"),
        ("dg071.ci", "sp"),  # o próprio inativo pode ter (o cadastro mostra)
    ):
        assert (await _put(client, sku, {CAMPO: valor})).status_code == 200, sku
    assert (await _get(client, "dg071.ci"))[CAMPO] == "sp"
    leituras: list[set[str]] = []
    original = pprio._do_cadastro

    async def _conta(session, codigos):
        leituras.append(set(codigos))
        return await original(session, codigos)

    monkeypatch.setattr(pprio, "_do_cadastro", _conta)
    skus = [
        "dg054.ci",
        "DG054.CI",
        "dg054.sp",
        "a019.ci",
        "a019.pi",
        "a019.ra",
        "a019.sp",
        "a019.cd",
        "dg010.pi",
        "dg010.pi+a020.pi",
        "dg071.ci",
        "z2826",
        "dg053.ci",
    ]
    r = await client.post(f"{ROTA}/lista", json={"produtos": [{"sku": s} for s in skus]})
    assert r.status_code == 200, r.text
    p = r.json()["produtos"]
    assert {s: p[s][CAMPO] for s in skus} == {
        "dg054.ci": "sp",
        "DG054.CI": "sp",
        "dg054.sp": None,  # a própria tag
        "a019.ci": "sp",
        "a019.pi": "sp",
        "a019.ra": "sp",
        "a019.sp": None,
        "a019.cd": None,
        "dg010.pi": "sp",
        "dg010.pi+a020.pi": None,  # o kit não herda
        "dg071.ci": None,  # inativo
        "z2826": None,
        "dg053.ci": None,  # nada guardado
    }
    # Uma leitura só para a lista inteira (só dos códigos com prioridade guardada).
    assert len(leituras) == 1
    assert leituras[0] == {"dg054.ci", "a019.ci", "a019.pi", "a019.ra", "dg010.pi", "dg071.ci"}
    # Só acrescenta: os campos de antes continuam.
    for campo in ("sku_base", "cor", "margem_min", "categoria_venda", "duimp_tem", "china"):
        assert campo in p["dg054.ci"], campo
    # Sem nada guardado, nenhuma leitura de products.
    leituras.clear()
    corpo = {"produtos": [{"sku": "dg053.ci"}, {"sku": "z2826"}]}
    r = await client.post(f"{ROTA}/lista", json=corpo)
    assert r.status_code == 200
    assert r.json()["produtos"]["dg053.ci"][CAMPO] is None
    assert leituras == []


# ================================================================ Histórico


async def test_historico_mostra_prioridade_de_estoque(client, db: AsyncSession, cena):
    token, _, _ = issue_session_token(sub=cena.admin.open_id, role=cena.admin.role.value)
    client.cookies.set(get_settings().cookie_name, token)
    assert (await _put(client, "a019.ci", {CAMPO: ".SP"})).status_code == 200
    assert (await _put(client, "a019.ci", {CAMPO: ""})).status_code == 200
    alteracoes = (
        (
            await db.execute(
                select(HistoricoAlteracao)
                .where(HistoricoAlteracao.tabela == "produto_regras")
                .order_by(HistoricoAlteracao.id)
            )
        )
        .scalars()
        .all()
    )
    assert [a.operacao for a in alteracoes] == ["I", "U"]
    fk = await leitura.nomes_de_fk(db, alteracoes)
    criou = next(c for c in leitura.campos(alteracoes[0], fk) if c["campo"] == CAMPO)
    assert criou["nome"] == "Prioridade de estoque" and criou["depois"] == "sp"
    mudou = next(c for c in leitura.campos(alteracoes[1], fk) if c["campo"] == CAMPO)
    assert mudou == {"campo": CAMPO, "nome": "Prioridade de estoque", "antes": "sp", "depois": "—"}
    assert alteracoes[1].rotulo == "a019"
    assert nomes.nome_campo(CAMPO) == "Prioridade de estoque"


# ================================================================ regras puras


def test_tags_de_venda_sao_lotes_de_venda_cruzados_com_a_tag_de_envio():
    assert pprio.tags_de_venda(TAGS) == [".ci", ".pi", ".ra", ".sa", ".sp"]
    # Sem a .sa no cadastro, a mensagem acompanha; tag sem ponto ou estranha não conta.
    assert pprio.tags_de_venda([".ci", ".sp", ".cd", "ra", ".us", ".mala"]) == [".ci", ".sp"]
    assert pprio.msg_tag_invalida([".ci", ".sp"]) == "Escolha uma tag de venda: .ci ou .sp."
    # M-463: e o .dv, só como destino.
    assert pprio.tags_de_prioridade(TAGS) == [".ci", ".dv", ".pi", ".ra", ".sa", ".sp"]
    assert pprio.msg_tag_invalida(pprio.tags_de_prioridade(TAGS)) == MSG_TAG
    # O CHECK do banco são os LOTES_DE_PRIORIDADE, A–Z.
    assert modelo_regras.PRIORIDADE_ESTOQUE_TAGS == tuple(sorted(LOTES_DE_PRIORIDADE))
    vendas = pprio.tags_de_venda(TAGS)
    assert pprio.partir(" DG054.CI ", TAGS, vendas) == pprio.Codigo("dg054", ".ci")
    assert pprio.partir("b001.12.sp", TAGS, vendas) == pprio.Codigo("b001.12", ".sp")
    for fora in ("a019.cd", "dg010.dv", "z2826", "dg010.pi+a020.pi", "dg054.us", "", None, ".sp"):
        assert pprio.partir(fora, TAGS, vendas) is None, fora


# ================================================================ migration 0551


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0551", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_0551_depois_da_0547_e_uma_ponta_so():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    mod = _carregar()
    assert mod.revision == "0551_produto_regras_prioridade"
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    # Uma ponta só: com duas, o `alembic upgrade head` do deploy recusa (a 0550 da M-273 também sai
    # da 0547: a que for ao ar por último é reencadeada na outra).
    assert len(script.get_heads()) == 1
    # A 0547 (a última do main em 02/12) fica ABAIXO da 0551: direto hoje, ou pela 0550 se a 0551
    # for reencadeada nela (02/12/2026) — o teste não precisa mudar em nenhum dos dois sentidos.
    abaixo = {r.revision for r in script.iterate_revisions(mod.revision, "base")}
    assert "0547_estoque_saidas" in abaixo
    assert mod.down_revision in abaixo and mod.down_revision != mod.revision
    assert mod.TAMANHO == modelo_regras.PRIORIDADE_ESTOQUE_MAX == 2
    # O 'dv' do modelo é da 0569 (M-463).
    antes = modelo_regras.CHECK_PRIORIDADE_ESTOQUE.replace("'dv', ", "")
    assert mod.CHECK_PRIORIDADE_ESTOQUE == antes


async def _estrutura(db: AsyncSession, schema: str) -> dict:
    """A coluna e o CHECK da prioridade em produto_regras (sem o schema)."""
    p = {"s": schema, "c": CAMPO}
    colunas = (
        await db.execute(
            text(
                "SELECT column_name, udt_name, character_maximum_length, is_nullable,"
                " column_default FROM information_schema.columns WHERE table_schema = :s"
                " AND table_name = 'produto_regras' AND column_name = :c"
            ),
            p,
        )
    ).all()
    restricoes = (
        await db.execute(
            text(
                "SELECT co.conname, pg_get_constraintdef(co.oid), co.convalidated"
                " FROM pg_constraint co JOIN pg_class cl ON cl.oid = co.conrelid"
                " JOIN pg_namespace n ON n.oid = cl.relnamespace"
                " WHERE n.nspname = :s AND cl.relname = 'produto_regras'"
                " AND co.conname LIKE '%' || :c || '%' ORDER BY co.conname"
            ),
            p,
        )
    ).all()
    return {"colunas": [tuple(r) for r in colunas], "restricoes": [tuple(r) for r in restricoes]}


async def _passo(db: AsyncSession, mod, nome: str) -> None:
    def _rodar(conn) -> None:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mod, nome)()

    conn = await db.connection()
    await conn.run_sync(_rodar)
    await db.commit()


async def test_migration_0551_sobe_igual_ao_modelo_vazia_validada_e_desce(db: AsyncSession):
    mod = _carregar()
    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0551"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    await db.execute(
        text(
            f'CREATE TABLE "{rascunho}".produto_regras'
            f' (LIKE "{modelo}".produto_regras INCLUDING ALL)'
        )
    )
    # A tabela como estava na 0547 (o DROP COLUMN leva o CHECK junto).
    await db.execute(text(f'ALTER TABLE "{rascunho}".produto_regras DROP COLUMN {CAMPO}'))
    await db.execute(
        text(
            f'INSERT INTO "{rascunho}".produto_regras (sku_base, duimp_padrao, modelo)'
            " VALUES ('a019', 'x', 'M2')"
        )
    )
    await db.commit()
    mod.SCHEMA = rascunho
    tabela = f'"{rascunho}".produto_regras'
    try:
        assert (await _estrutura(db, rascunho)) == {"colunas": [], "restricoes": []}
        await _passo(db, mod, "upgrade")
        feito = await _estrutura(db, rascunho)
        assert feito["colunas"] == [(CAMPO, "varchar", 2, "YES", None)]
        assert [(n, v) for n, _, v in feito["restricoes"]] == [
            ("ck_produto_regras_prioridade_estoque", True)
        ]
        # Igual ao modelo (o create_all dos testes), com o CHECK já validado. O 'dv' é da 0569.
        do_modelo = await _estrutura(db, modelo)
        do_modelo["restricoes"] = [
            (n, re.sub(r"'dv'::[a-z ]+, ", "", d), v) for n, d, v in do_modelo["restricoes"]
        ]
        assert feito == do_modelo
        # Sem carga: a linha de antes fica sem prioridade e o resto igual.
        assert (
            await db.execute(text(f"SELECT sku_base, duimp_padrao, modelo, {CAMPO} FROM {tabela}"))
        ).all() == [("a019", "x", "M2", None)]
        for boa in ("ci", "pi", "ra", "sa", "sp"):
            await db.execute(text(f"UPDATE {tabela} SET {CAMPO} = :v"), {"v": boa})
            await db.commit()
        await db.execute(text(f"UPDATE {tabela} SET {CAMPO} = NULL"))
        await db.commit()
        for ruim in ("cd", "us", "SP", ".s", "s", ""):
            with pytest.raises(Exception, match="ck_produto_regras_prioridade_estoque"):
                await db.execute(text(f"UPDATE {tabela} SET {CAMPO} = :v"), {"v": ruim})
            await db.rollback()
        with pytest.raises(Exception, match="too long"):
            await db.execute(text(f"UPDATE {tabela} SET {CAMPO} = :v"), {"v": ".sp"})
        await db.rollback()
        await db.execute(text(f"UPDATE {tabela} SET {CAMPO} = 'sp'"))
        await db.commit()
        await _passo(db, mod, "downgrade")
        assert (await _estrutura(db, rascunho)) == {"colunas": [], "restricoes": []}
        assert (
            await db.execute(text(f"SELECT sku_base, duimp_padrao, modelo FROM {tabela}"))
        ).all() == [("a019", "x", "M2")]
        await _passo(db, mod, "upgrade")
        assert await _estrutura(db, rascunho) == feito
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
