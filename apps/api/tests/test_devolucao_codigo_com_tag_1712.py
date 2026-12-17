# ruff: noqa: F811 — as fixtures da cena da parte B entram por import e voltam como parâmetro
"""17/12/2026 (Eduardo: "verifique isso para mim a003 tem estoque").

Na janela "Devolução do pedido N" (Pedidos › Devolução), o fone a003 (vendido a003.ci) em Resolvido
no armazém pi era recusado com "O a003 não tem cadastro no Estoque. Nada foi gravado.", com a
janela mostrando o saldo dele em ci, pi, ra e sp. O Estoque de produção não tem o registro sem tag
do a003: o saldo de cada armazém mora no registro com a tag (a003.cd, .ci, .dv, .pi, .ra, .sp
ativos; a003.sa excluído), a REGRA SEM TAG de 10/12 (as tags saem do código só depois da
conversão). O Salvar conferia o número sozinho ("a003") em vez do registro que RECEBE a Entrada
(codigo_da_entrada: a003 + .pi = a003.pi, que existe e está ativo). Todo celular (dg) e acessório
que ainda mora nos registros com tag caía nessa recusa.

A regra agora (devolucao_pecas.destino_da_entrada, como o ERP faz na Entrada):
  * o registro do armazém escolhido existe e está ativo: entra nele;
  * ele está parado (inativo ou excluído): recusa só nesse armazém (registro com tag nunca é
    reabilitado), com "escolha outro armazém" quando outro serve;
  * ele não existe: vale o código sem tag (ativo entra; parado volta ativo antes, como sempre); sem
    o código sem tag, o número ativo em outro armazém basta: o ERP abre o armazém na Entrada
    (erp_local/produto_novo.a_abrir); todo parado: recusa; nada: sem cadastro;
  * mala, eletro e z: a Entrada no próprio código, como sempre.

Usa a cena da parte B (Estoque e Bling de mentira: nada sai para fora). Só dados FALSOS.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
import pytest_asyncio

from app.models import BlingOrder
from app.services import devolucao_pecas as dp
from app.services import pedido_manutencao as pm
from tests.test_devolucao_pecas_m834 import (  # noqa: F401 — as fixtures da cena da parte B
    AMAZON,
    EXCLUIDO,
    TAGS,
    _chaves,
    _get,
    _linhas,
    _no_estoque,
    _salvar,
    _situacao,
    cena,
    visao,
)

pytestmark = pytest.mark.asyncio

# O pedido do texto (Shopee, o fone vendido a003.ci) e um kit celular + fone, os dois só com tag.
FONE = ("910011", "2612019FAKE0001", "a003.ci")
KIT = ("910012", "2612019FAKE0002", "dg090.ci+a003.ci")


def _parado(sku: str, *, excluido: bool = True) -> pm.NoEstoque:
    return _no_estoque(sku, ativo=False, excluido=excluido)


def _como_em_producao(estoque: dict) -> dict:
    """O a003 como o Estoque de produção tem hoje: sem o registro sem tag, um registro com tag
    ativo por armazém e o a003.sa (fora da lista de armazéns) excluído."""
    estoque = dict(estoque)
    estoque.pop("a003", None)
    for t in TAGS:
        estoque[f"a003{t}"] = _no_estoque(f"a003{t}")
    estoque["a003.sa"] = _parado("a003.sa")
    # A dg090 só mora no ci e no pi (a Entrada em outro armazém abre o armazém no ERP).
    estoque["dg090.ci"] = _no_estoque("dg090.ci")
    estoque["dg090.pi"] = _no_estoque("dg090.pi")
    return estoque


@pytest_asyncio.fixture
async def pedidos(db, cena):
    agora = datetime.now(UTC)
    for bid, (numero, mkt, sku) in enumerate((FONE, KIT), start=11):
        db.add(
            BlingOrder(
                id=uuid4(),
                numero=numero,
                numeroloja=mkt,
                bling_id=7700 + bid,
                situacao="83957",
                data=agora - timedelta(days=3),
                item_index=0,
                item_codigo=sku,
                item_descricao=f"Produto {sku}",
                item_quantidade=1,
            )
        )
    await db.commit()
    cena.leituras["estoque"] = _como_em_producao(cena.leituras["estoque"])
    return cena


def _corpo(previa: dict, responsavel, pecas: dict[str, dict]) -> dict:
    chaves = _chaves(previa)
    return {
        "responsavel_id": str(responsavel),
        "chegou": True,
        "video": None,
        "pecas": [{"chave": chaves[c], **x} for c, x in pecas.items()],
    }


def _resolvido(armazem: str) -> dict:
    return {"situacao_id": dp.RESOLVIDO, "armazem": armazem}


# ================================================================ o caso do texto


async def test_a003_so_com_tag_resolvido_no_pi_entra_no_a003_pi(pedidos, client, db):
    cena = pedidos
    numero = FONE[0]
    previa = (await _get(client, cena.harry, numero)).json()
    assert previa["pecas"][0]["codigo"] == "a003"
    r = await _salvar(
        client, cena.harry, numero, _corpo(previa, cena.ana_id, {"a003": _resolvido(".pi")})
    )
    # Antes: 409 "O a003 não tem cadastro no Estoque. Nada foi gravado."
    assert r.status_code == 200, r.text
    assert r.json()["situacao"] == {"id": dp.RESOLVIDO, "nome": "Resolvido"}
    # A Entrada vai ao registro que mora no pi (o a003 no armazém pi); nada volta ativo.
    assert cena.erp.entradas == [("a003.pi", 1, f"Devolução pedido {numero}")]
    assert cena.reabilitados == []
    (linha,) = await _linhas(db, numero)
    assert linha.peca_entrada_sku == "a003.pi" and linha.peca_armazem == ".pi"
    assert dp.detalhe_da_peca(linha) == "+1 no .pi"


async def test_kit_celular_e_fone_so_com_tag(pedidos, client, db):
    """O kit dg090.ci+a003.ci (celular e fone, os dois só com tag): cada peça entra no registro
    do armazém escolhido; o armazém que a dg090 ainda não tem (sp) abre na Entrada (o ERP abre)."""
    cena = pedidos
    numero = KIT[0]
    previa = (await _get(client, cena.harry, numero)).json()
    assert [p["codigo"] for p in previa["pecas"]] == ["dg090", "a003"]
    assert [p["estoque"] for p in previa["pecas"]] == ["ativo", "ativo"]
    corpo = _corpo(previa, cena.ana_id, {"dg090": _resolvido(".sp"), "a003": _resolvido(".ci")})
    r = await _salvar(client, cena.harry, numero, corpo)
    assert r.status_code == 200, r.text
    obs = f"Devolução pedido {numero}"
    assert cena.erp.entradas == [("dg090.sp", 1, obs), ("a003.ci", 1, obs)]
    assert cena.reabilitados == []


async def test_previa_do_a003_so_com_tag(pedidos, client):
    cena = pedidos
    peca = (await _get(client, cena.harry, FONE[0])).json()["pecas"][0]
    # A janela: o a003 está ativo no Estoque (nos armazéns), sem aviso; os armazéns do celular,
    # com o Disponível de cada registro (o a003.sa, fora da lista de armazéns, não aparece).
    assert peca["estoque"] == "ativo" and peca["aviso"] is None
    arms = {a["armazem"]: a["disponivel"] for a in peca["armazens"]}
    assert set(arms) == {".ci", ".pi", ".ra", ".sp"} and arms[".pi"] == 5


# ================================================================ o armazém parado


async def test_armazem_com_registro_parado_recusa_so_nele(pedidos, client, db):
    cena = pedidos
    numero = FONE[0]
    cena.leituras["estoque"]["a003.ra"] = _parado("a003.ra")
    previa = (await _get(client, cena.harry, numero)).json()
    peca = previa["pecas"][0]
    assert peca["estoque"] == "ativo"
    assert peca["aviso"] == (
        "a003.ra está parado no Estoque e tem tag no código: o Resolvido não entra nesse armazém"
    )
    r = await _salvar(
        client, cena.harry, numero, _corpo(previa, cena.ana_id, {"a003": _resolvido(".ra")})
    )
    assert r.status_code == 409, r.text
    det = r.json()["detail"]
    assert det["code"] == "codigo_com_tag"
    assert det["message"] == (
        "O a003.ra está parado no Estoque e tem tag no código: não dá para reabilitar. "
        "Escolha outro armazém ou ajuste no Estoque antes de salvar. Nada foi gravado."
    )
    assert cena.erp.entradas == [] and cena.reabilitados == []
    assert await _linhas(db, numero) == [] and await _situacao(db, numero) == "83957"
    # Outro armazém do mesmo número entra (o a003.sa excluído, fora da lista, não atrapalha).
    r = await _salvar(
        client,
        cena.harry,
        numero,
        _corpo(previa, cena.ana_id, {"a003": _resolvido(".sp")}),
        chave="outra",
    )
    assert r.status_code == 200, r.text
    assert cena.erp.entradas == [("a003.sp", 1, f"Devolução pedido {numero}")]


async def test_numero_so_com_tag_todo_parado_recusa_em_todo_armazem(pedidos, client, db):
    cena = pedidos
    numero = FONE[0]
    estoque = cena.leituras["estoque"]
    for k in [k for k in estoque if k.startswith("a003.")]:
        estoque[k] = _parado(k, excluido=k != "a003.pi")
    # Sem os registros do ci (o armazém ainda não foi aberto): o ERP recusaria abrir.
    estoque.pop("a003.ci")
    previa = (await _get(client, cena.harry, numero)).json()
    peca = previa["pecas"][0]
    assert peca["estoque"] == "sem_cadastro"
    # O aviso de sempre (o primeiro registro parado da lista de armazéns).
    assert peca["aviso"] == (
        "a003.cd está parado no Estoque e tem tag no código: não volta pelo Resolvido."
    )
    for arm, parado in ((".ci", "a003.cd"), (".pi", "a003.pi"), (".ra", "a003.ra")):
        r = await _salvar(
            client, cena.harry, numero, _corpo(previa, cena.ana_id, {"a003": _resolvido(arm)})
        )
        assert r.status_code == 409, r.text
        det = r.json()["detail"]
        assert det["code"] == "codigo_com_tag" and det["message"].startswith(
            f"O {parado} está parado"
        )
        assert "Escolha outro armazém" not in det["message"]
    assert cena.erp.entradas == [] and cena.reabilitados == []


async def test_sem_nada_no_estoque_continua_sem_cadastro(pedidos, client, db):
    cena = pedidos
    numero = FONE[0]
    for k in [k for k in cena.leituras["estoque"] if k.startswith("a003")]:
        cena.leituras["estoque"].pop(k)
    previa = (await _get(client, cena.harry, numero)).json()
    assert previa["pecas"][0]["estoque"] == "sem_cadastro" and previa["pecas"][0]["aviso"] is None
    r = await _salvar(
        client, cena.harry, numero, _corpo(previa, cena.ana_id, {"a003": _resolvido(".pi")})
    )
    assert r.status_code == 409
    det = r.json()["detail"]
    assert det["code"] == "sem_cadastro"
    assert det["message"] == "O a003 não tem cadastro no Estoque. Nada foi gravado."
    assert cena.erp.entradas == []


# ================================================================ o painel (parte E): uma peça


async def test_painel_peca_so_com_tag_para_resolvido(pedidos, client, db):
    """A peça salva em Perdimento (de fábrica) vira Resolvido pelo painel: a mesma conferência."""
    cena = pedidos
    numero = FONE[0]
    previa = (await _get(client, cena.harry, numero)).json()
    corpo = _corpo(previa, cena.ana_id, {"a003": {"situacao_id": dp.PERDIMENTO, "fabrica": True}})
    r = await _salvar(client, cena.harry, numero, corpo)
    assert r.status_code == 200, r.text
    (linha,) = await _linhas(db, numero)
    rec = await dp.gravar_peca(
        db,
        numero,
        str(linha.id),
        situacao_id=dp.RESOLVIDO,
        armazem=".ci",
        usuario_id=cena.harry_id,
        usuario_nome="harry",
        confirmar=True,
    )
    assert rec["peca"]["situacao"]["id"] == dp.RESOLVIDO
    assert cena.erp.entradas == [("a003.ci", 1, f"Devolução pedido {numero}")]
    (linha,) = await _linhas(db, numero)
    assert linha.peca_entrada_sku == "a003.ci"


# ================================================================ o que não muda


async def test_codigo_sem_tag_e_mala_seguem_como_antes(pedidos, client, db):
    """O produto com o código sem tag (dg078 excluído volta ativo; a entrada no armazém) e a mala
    (no próprio código, no .cd) não mudam."""
    cena = pedidos
    previa = (await _get(client, cena.harry, EXCLUIDO[0])).json()
    assert previa["pecas"][0]["estoque"] == "excluido"
    r = await _salvar(
        client, cena.harry, EXCLUIDO[0], _corpo(previa, cena.ana_id, {"dg078": _resolvido(".pi")})
    )
    assert r.status_code == 200, r.text
    assert cena.reabilitados == ["dg078"]
    previa = (await _get(client, cena.harry, AMAZON[0])).json()
    corpo = _corpo(
        previa,
        cena.ana_id,
        {c: _resolvido(".cd") for c in ("b098.16", "b098.20", "b098.24")},
    )
    r = await _salvar(client, cena.harry, AMAZON[0], corpo)
    assert r.status_code == 200, r.text
    assert [e[0] for e in cena.erp.entradas] == ["dg078.pi", "b098.16", "b098.20", "b098.24"]


# ================================================================ a regra, pura


def _est(*registros: tuple[str, str]) -> dict[str, pm.NoEstoque]:
    out = {}
    for sku, estado in registros:
        out[sku] = (
            _no_estoque(sku) if estado == "ativo" else _parado(sku, excluido=estado == "excluido")
        )
    return out


@pytest.mark.parametrize(
    ("codigo", "armazem", "centro", "registros", "esperado"),
    [
        # Só com tag: o registro do armazém ativo entra; parado, recusa nele.
        ("a003", ".pi", None, [("a003.pi", "ativo")], ("a003.pi", "entra", None)),
        (
            "a003",
            ".ra",
            None,
            [("a003.pi", "ativo"), ("a003.ra", "excluido")],
            ("a003.ra", "parado", "a003.ra"),
        ),
        (
            "a003",
            ".ra",
            None,
            [("a003.pi", "ativo"), ("a003.ra", "inativo")],
            ("a003.ra", "parado", "a003.ra"),
        ),
        # O armazém que o número ainda não tem abre na Entrada (há um ativo em outro armazém).
        (
            "a003",
            ".ci",
            None,
            [("a003.pi", "ativo"), ("a003.ra", "excluido")],
            ("a003.ci", "entra", None),
        ),
        # Todo parado e o armazém sem registro: recusa pelo registro parado.
        ("a003", ".ci", None, [("a003.pi", "inativo")], ("a003.ci", "parado", "a003.pi")),
        # Nada no Estoque.
        ("a003", ".pi", None, [], ("a003.pi", "sem_cadastro", None)),
        # O código sem tag (a conversão já feita): como sempre.
        ("dg010", ".pi", None, [("dg010", "ativo")], ("dg010.pi", "entra", None)),
        ("dg010", ".pi", None, [("dg010", "inativo")], ("dg010.pi", "reabilita", None)),
        ("dg010", ".pi", None, [("dg010", "excluido")], ("dg010.pi", "reabilita", None)),
        # Mala, eletro e z: o próprio código; o registro com tag não conta.
        ("b098.16", ".cd", "Mala", [("b098.16", "ativo")], ("b098.16", "entra", None)),
        ("b098.16", ".cd", "Mala", [("b098.16", "excluido")], ("b098.16", "reabilita", None)),
        ("uaf001", ".cd", "Eletro", [("uaf001.cd", "ativo")], ("uaf001", "sem_cadastro", None)),
        ("z0391", "geral", None, [("z0391", "ativo")], ("z0391", "entra", None)),
    ],
)
async def test_destino_da_entrada(codigo, armazem, centro, registros, esperado):
    assert dp.destino_da_entrada(codigo, armazem, centro, _est(*registros), TAGS) == esperado
