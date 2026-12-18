"""M-863 (14/12/2026, Prévia 153, parte B de 5) — Pedidos › Manutenção › "Finalizar manutenção": a
Condição obrigatória, Novo, Salvado ou Sucata.

* Novo: a peça volta para o PRÓPRIO código, no armazém escolhido, sem criar z (REGRA SEM TAG: o
  armazém vai à parte; nada cria código com tag);
* Sucata: um z novo com a Condição Salvado, a Categoria de venda Avulso do centro e o nome
  terminando em " SUCATA";
* Salvado: igual à M-838 (os testes dele seguem em test_manutencao_finalizar_m838).

O ERP é o de verdade, com a base na forma de hoje (um produto por número, o saldo por armazém:
migrar_sem_armazem). O Bling é de mentira e nada pode chegar nele. Só dados FALSOS.
"""

# ruff: noqa: F811
from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select

from app.erp_local import armazem, migrar_sem_armazem
from app.models import Devolution, ProdutoRegra, ProdutoRegraCondicao, Segment
from app.models.produto_cadastro import ProdutoCadastro
from app.services import devolucao_erp, devolution_delete, garantia_resumo
from app.services import devolucao_produto_novo as novo_svc
from app.services import manutencao_finalizar as mf
from tests.test_manutencao_finalizar_m838 import (  # noqa: F401 — as fixtures
    ROTA,
    TAGS,
    _da_previa,
    _EntradaFalha,
    _finalizar,
    _lanc,
    _linha,
    _no_erp,
    _pedido,
    _regra,
    _sem_bling,
    _situacao,
    _tag_id,
    _versao,
    cena,
    erp,
)

pytestmark = pytest.mark.asyncio

HOJE = mf._br(mf.dia(datetime.now(UTC)))
CELULAR = [".ci", ".pi", ".ra", ".sp"]
# 18/12/2026: o Salvado e a Sucata do celular também com o .dv (o Novo, não).
CELULAR_Z = [".ci", ".dv", ".pi", ".ra", ".sp"]


@pytest_asyncio.fixture
async def estoque(db, cena, erp):
    """O Estoque na forma de hoje: dg010 ativo no .pi e no .sp, excluído no .ci; dg040 ativo no .pi
    e inativo no .sp; dg1022 excluído em todos; a003 (acessório) ativo no .pi; a mala b030.18
    excluída e a b031.18 ativa; z0399 ativo, z0398 excluído; z0397, um z antigo com armazém no
    Estoque, ativo no .pi e inativo no .sp; o kit de malas b040.18.20 inativo."""
    _no_erp(erp, "dg040.pi", "Uranyx Dois", "900")
    _no_erp(erp, "dg040.sp", "Uranyx Dois", "900", situacao="inactive")
    _no_erp(erp, "a003.pi", "Fone", "30")
    _no_erp(erp, "b031.18", "Mala Boa", "80")
    _no_erp(erp, "b040.18", "Mala 18", "80")
    _no_erp(erp, "b040.20", "Mala 20", "90")
    erp.command(
        "c-kit",
        "product.create",
        {
            "sku": "b040.18.20",
            "name": "Kit Malas",
            "kind": "kit",
            "price": "100",
            "components": [
                {"sku": "b040.18", "quantity": "1"},
                {"sku": "b040.20", "quantity": "1"},
            ],
        },
    )
    erp.command(
        "ina-kit",
        "product.batch",
        {
            "items": [{"sku": "b040.18.20", "version": _versao(erp, "b040.18.20")}],
            "status": "inactive",
        },
    )
    _no_erp(erp, "z0397.pi", "Uranyx z com armazém SALVADO", "300")
    _no_erp(erp, "z0397.sp", "Uranyx z com armazém SALVADO", "300", situacao="inactive")
    with erp.connection() as con:
        con.execute(
            "CREATE TABLE IF NOT EXISTS envio_tags (id INTEGER PRIMARY KEY CHECK(id=1),"
            " nomes TEXT NOT NULL, lida_em TEXT NOT NULL)"
        )
        con.execute(
            "INSERT OR REPLACE INTO envio_tags VALUES (1,?,'agora')", (json.dumps(list(TAGS)),)
        )
        # As malas na categoria Mala (o dublê da M-838 põe tudo em Celular).
        con.execute("UPDATE own_product_categories SET category_id='c2' WHERE sku LIKE 'b%'")
        # O dg023.ra da cena da M-838 (o mesmo número com e sem tag) não existe na forma de hoje.
        con.execute("PRAGMA foreign_keys=OFF")
        for (tabela,) in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall():
            if any(c[1] == "sku" for c in con.execute(f"PRAGMA table_info({tabela})")):
                con.execute(f"DELETE FROM {tabela} WHERE sku='dg023.ra'")  # noqa: S608
        con.commit()
        con.execute("BEGIN IMMEDIATE")
        migrar_sem_armazem.aplicar(con, migrar_sem_armazem.plano(con), "agora")
        con.commit()
        assert armazem.nova(con)
    return erp


def _saldos(base, sku: str) -> dict[str, int]:
    """{depósito: unidades} do produto."""
    with base.connection() as con:
        return {
            d: int(float(q))
            for d, q in con.execute("SELECT depot, physical FROM balances WHERE sku=?", (sku,))
            if float(q)
        }


def _armazens(base, sku: str) -> dict[str, str]:
    with base.connection() as con:
        return dict(
            con.execute("SELECT depot, status FROM produto_armazens WHERE sku=?", (sku,)).fetchall()
        )


def _cadastros(base) -> list[str]:
    with base.connection() as con:
        return sorted(r[0] for r in con.execute("SELECT sku FROM products"))


async def _previa(client, row) -> dict:
    r = await client.get(f"{ROTA}/{row.id}/finalizar")
    assert r.status_code == 200, r.text
    return r.json()


# ================================================================ a janela


async def test_previa_as_3_condicoes_com_os_textos_da_fila(client, db, cena, estoque, auth_as):
    await _pedido(db)
    row = await _lanc(db, "dg010.sp")
    antes = _cadastros(estoque)
    auth_as(cena.harry)

    p = await _previa(client, row)

    assert [c["condicao"] for c in p["condicoes"]] == ["Novo", "Salvado", "Sucata"]
    assert p["condicao"] is None, "nada vem marcado: a pessoa escolhe"
    textos = [c["texto"] for c in p["condicoes"]]
    assert textos == [
        "Volta para o dg010 · Uranyx F105 12.64 - Preto · Novo · Entrada de 1 unidade no armazém "
        "escolhido (não cria z)",
        "Cria o z0400 · Uranyx F105 12.64 - Preto · Salvado, Ativo, Vendas Sim, sem kits · Entrada "
        "de 1 unidade no armazém escolhido",
        "Cria o z0400 · Uranyx F105 12.64 - Preto SUCATA · Salvado, Categoria de venda Avulso, "
        "Ativo, Vendas Sim, sem kits · Entrada de 1 unidade no armazém escolhido. Na Vendas: sem "
        "exigência de preço.",
    ]
    for c in p["condicoes"]:
        esperados = CELULAR if c["condicao"] == "Novo" else CELULAR_Z
        assert [a["armazem"] for a in c["armazens"]] == esperados, c["condicao"]
        assert (c["armazem"], c["erro"], c["aviso"], c["faltam"]) == (".sp", None, None, [])
    # Nada gravado, e nenhum texto cita o Bling, a Devolução ou um código com tag.
    assert _cadastros(estoque) == antes and await _regra(db, "z0400") is None
    tudo = json.dumps(p["condicoes"], ensure_ascii=False).lower()
    assert not any(x in tudo for x in ("bling", "devolu", "dg010.", "z0400."))


async def test_sem_condicao_ou_com_outra_e_422_e_nada_grava(client, db, cena, estoque, auth_as):
    await _pedido(db)
    row = await _lanc(db, "dg010.pi")
    auth_as(cena.harry)
    for condicao in (None, "", "Usado", "Extraviado"):
        r = await _finalizar(client, row, condicao=condicao, armazem=".pi")
        assert r.status_code == 422, r.text
        assert r.json()["detail"]["message"] == "Escolha a condição: Novo, Salvado ou Sucata."
    # O armazém continua obrigatório nas 3, e celular nunca vai para o .cd (o .dv: só no Salvado e
    # na Sucata, desde 18/12/2026).
    for condicao in mf.CONDICOES:
        for arm, code in ((None, "armazem_invalido"), (".cd", "armazem_celular")):
            r = await _finalizar(client, row, condicao=condicao, armazem=arm)
            assert (r.status_code, r.json()["detail"]["code"]) == (422, code), (condicao, r.text)
    assert (await _linha(db, row)).manutencao_finalizada_em is None
    assert await _regra(db, "z0400") is None
    assert _saldos(estoque, "dg010") == {}


# ================================================================ Novo


async def test_novo_volta_ao_proprio_codigo_no_armazem_escolhido(
    client, db, cena, estoque, auth_as
):
    await _pedido(db)
    row = await _lanc(db, "dg010.pi", quantidade=2)
    antes = _cadastros(estoque)
    auth_as(cena.harry)

    r = await _finalizar(client, row, condicao="Novo", armazem=".sp")

    assert r.status_code == 200, r.text
    j = r.json()
    assert (j["condicao"], j["codigo"], j["armazem"]) == ("Novo", "dg010", "sp")
    assert (j["estoque_status"], j["tentar_de_novo"]) == ("ok", False)
    assert j["resumo"] == f"Resolvido em {HOJE} · volta ao dg010 · armazém sp"
    assert j["mensagem"] == (
        "Finalizado: volta ao dg010 · armazém sp. O pedido passa para Resolvido."
    )
    # A entrada no mesmo produto, só no armazém escolhido; nenhum código novo, nem z nem com tag.
    assert _saldos(estoque, "dg010") == {".sp": 2}
    assert _cadastros(estoque) == antes
    assert await _regra(db, "z0400") is None
    row = await _linha(db, row)
    assert (row.manutencao_destino, row.estoque_destino_sku, row.estoque_mov_sku) == (
        "Novo",
        "dg010",
        "dg010",
    )
    assert (row.peca_armazem, row.estoque_mov_qty, row.peca_situacao_id) == (".sp", 2, 545902)
    assert row.estoque_conferir_action == mf.MARCA_DAVINCI
    _sem_bling(cena)

    # Repetir (outra aba, com outra condição): o estado gravado, sem entrada nem z a mais.
    r = await _finalizar(
        client,
        row,
        chave={"Idempotency-Key": "outra-aba-0002"},
        condicao="Salvado",
        armazem=".pi",
    )
    assert r.status_code == 200
    assert r.json()["mensagem"].endswith(
        "A condição ficou a da primeira vez: Novo. O armazém ficou o da primeira vez: sp."
    )
    assert _saldos(estoque, "dg010") == {".sp": 2} and _cadastros(estoque) == antes

    # A lista e a janela dizem o destino; a lixeira não apaga a peça que já está no estoque.
    item = next(i for i in (await client.get(ROTA)).json()["itens"] if i["id"] == str(row.id))
    assert item["finalizado_resumo"] == f"Resolvido em {HOJE} · volta ao dg010 · armazém sp"
    p = await _previa(client, row)
    assert (p["condicoes"], p["condicao"], p["finalizado"]["codigo"]) == ([], "Novo", "dg010")
    with pytest.raises(devolution_delete.FinalizadaNaManutencaoError) as e:
        await devolution_delete.excluir_lancamento(db, row)
    assert "voltou ao dg010" in e.value.message


async def test_novo_abre_o_armazem_que_o_produto_ainda_nao_tem(client, db, cena, estoque, auth_as):
    """O .ra nunca existiu e o .ci foi excluído: a Entrada do Estoque abre o armazém do MESMO
    produto. O .sp do dg040, inativo, não é oferecido nem aceito."""
    await _pedido(db)
    row = await _lanc(db, "dg010.pi")
    auth_as(cena.harry)
    r = await _finalizar(client, row, condicao="Novo", armazem=".ra")
    assert r.status_code == 200, r.text
    assert _saldos(estoque, "dg010") == {".ra": 1}
    assert _armazens(estoque, "dg010")[".ra"] == "active"

    outro = await _lanc(db, "dg040.pi", pedido="313501")
    novo = _da_previa(await _previa(client, outro), "Novo")
    assert [a["armazem"] for a in novo["armazens"]] == [".ci", ".pi", ".ra"]
    r = await _finalizar(client, outro, condicao="Novo", armazem=".sp")
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "armazem_invalido")
    assert _saldos(estoque, "dg040") == {}


async def test_novo_do_acessorio_e_da_mala(client, db, cena, estoque, auth_as):
    await _pedido(db)
    fone = await _lanc(db, "a003.pi")
    auth_as(cena.harry)
    novo = _da_previa(await _previa(client, fone), "Novo")
    assert [a["armazem"] for a in novo["armazens"]] == CELULAR
    r = await _finalizar(client, fone, condicao="Novo", armazem=".ci")
    assert r.status_code == 200, r.text
    assert _saldos(estoque, "a003") == {".ci": 1}

    # A mala não tem armazém: o saldo é do próprio código, no cd.
    mala = await _lanc(db, "b031.18", pedido="313502")
    novo = _da_previa(await _previa(client, mala), "Novo")
    assert ([a["nome"] for a in novo["armazens"]], novo["armazem"]) == (["cd"], ".cd")
    r = await _finalizar(client, mala, condicao="Novo", armazem=".pi")
    assert r.status_code == 422, r.text
    r = await _finalizar(client, mala, condicao="Novo", armazem=".cd")
    assert r.status_code == 200, r.text
    assert r.json()["resumo"].endswith("volta ao b031.18 · armazém cd")
    assert sum(_saldos(estoque, "b031.18").values()) == 1


async def test_novo_da_mala_excluida_volta_ativa_com_vendas_sim(client, db, cena, estoque, auth_as):
    """A regra da parte B (M-834): o código sem armazém, inativo ou excluído, volta ativo."""
    await _pedido(db)
    db.add(ProdutoRegra(sku_base="b030.18", vendas=False))
    row = await _lanc(db, "b030.18")
    auth_as(cena.harry)
    novo = _da_previa(await _previa(client, row), "Novo")
    assert novo["aviso"] == (
        "O b030.18 está excluído no Estoque: ao finalizar ele volta ativo, com Vendas Sim."
    )
    assert _situacao(estoque, "b030.18") == "deleted", "a prévia não mexe"
    r = await _finalizar(client, row, condicao="Novo", armazem=".cd")
    assert r.status_code == 200, r.text
    assert _situacao(estoque, "b030.18") == "active"
    assert sum(_saldos(estoque, "b030.18").values()) == 1
    assert (await _regra(db, "b030.18")).vendas is True


async def test_novo_do_z_entra_no_proprio_z(client, db, cena, estoque, auth_as):
    """A peça que já é z: o Novo dá entrada no próprio z (não cria outro). O armazém do z é a Tag
    de envio dele; com unidades, ele não muda de armazém."""
    await _pedido(db)
    row = await _lanc(db, "z0399")
    antes = _cadastros(estoque)
    auth_as(cena.harry)
    p = await _previa(client, row)
    assert _da_previa(p, "Novo")["texto"].startswith("Volta para o z0399 · ")
    assert _da_previa(p, "Salvado")["codigo"] == "z0400"
    r = await _finalizar(client, row, condicao="Novo", armazem=".ra")
    assert r.status_code == 200, r.text
    assert r.json()["resumo"].endswith("volta ao z0399 · armazém ra")
    assert sum(_saldos(estoque, "z0399").values()) == 1
    assert _cadastros(estoque) == antes and await _regra(db, "z0400") is None
    assert (await _regra(db, "z0399")).tag_envio_id == await _tag_id(db, ".ra")

    outra = await _lanc(db, "z0399", pedido="313503")
    novo = _da_previa(await _previa(client, outra), "Novo")
    assert ([a["armazem"] for a in novo["armazens"]], novo["armazem"]) == ([".ra"], ".ra")
    r = await _finalizar(client, outra, condicao="Novo", armazem=".pi")
    assert r.status_code == 422, r.text
    assert (await _regra(db, "z0399")).tag_envio_id == await _tag_id(db, ".ra")


async def test_novo_do_z_com_armazem_no_estoque_entra_no_armazem(
    client, db, cena, estoque, auth_as
):
    """O z antigo que tem armazém no Estoque (a Entrada no z sozinho é recusada: "Escolha o
    armazém"): a peça entra no armazém escolhido, sem prender a linha no Tentar de novo."""
    await _pedido(db)
    row = await _lanc(db, "z0397.pi")
    antes = _cadastros(estoque)
    auth_as(cena.harry)
    novo = _da_previa(await _previa(client, row), "Novo")
    assert (novo["codigo"], novo["erro"], novo["armazem"]) == ("z0397", None, ".pi")
    oferecidos = [a["armazem"] for a in novo["armazens"]]
    assert ".pi" in oferecidos and ".sp" not in oferecidos, "o .sp está inativo"
    r = await _finalizar(client, row, condicao="Novo", armazem=".pi")
    assert r.status_code == 200, r.text
    assert (r.json()["tentar_de_novo"], r.json()["resumo"]) == (
        False,
        f"Resolvido em {HOJE} · volta ao z0397 · armazém pi",
    )
    assert _saldos(estoque, "z0397") == {".pi": 1}
    assert _cadastros(estoque) == antes


async def test_o_z_que_o_estoque_recusa_nao_prende_a_peca(
    client, db, cena, estoque, auth_as, monkeypatch
):
    """O Estoque recusa a entrada no z sozinho: a janela diz antes e nada é gravado."""
    await _pedido(db)
    row = await _lanc(db, "z0399")

    async def _recusa(codigos):
        return dict.fromkeys(codigos, "Escolha o armazém.")

    monkeypatch.setattr(mf, "_recusas_da_entrada", _recusa)
    auth_as(cena.harry)
    novo = _da_previa(await _previa(client, row), "Novo")
    assert novo["erro"] == ("O Estoque não aceita a entrada no z0399: escolha Salvado ou Sucata.")
    r = await _finalizar(client, row, condicao="Novo", armazem=".pi")
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "novo_indisponivel"), r.text
    assert (await _linha(db, row)).manutencao_finalizada_em is None


async def test_quando_o_novo_nao_serve_a_janela_diz_por_que(client, db, cena, estoque, auth_as):
    await _pedido(db)
    auth_as(cena.harry)
    antes = _cadastros(estoque)
    for i, (sku, motivo) in enumerate(
        (
            ("dg999.pi", "O dg999 não tem cadastro no Estoque: cadastre o produto ou escolha"),
            ("dg1022.pi", "O dg1022 está excluído no Estoque: ative em Estoque › Produtos ou"),
            ("dg010.pi+a003.pi", "O dg010+a003 é um kit e não tem estoque próprio: escolha"),
            ("b040.18.20", "O b040.18.20 é um kit e não tem estoque próprio: escolha"),
        )
    ):
        row = await _lanc(db, sku, pedido=f"31360{i}")
        novo = _da_previa(await _previa(client, row), "Novo")
        assert novo["erro"].startswith(motivo), novo
        assert (novo["texto"], novo["armazens"], novo["aviso"]) == (None, [], None)
        r = await _finalizar(client, row, condicao="Novo", armazem=".pi")
        assert (r.status_code, r.json()["detail"]["code"]) == (409, "novo_indisponivel"), r.text
        assert r.json()["detail"]["message"] == novo["erro"]
        assert (await _linha(db, row)).manutencao_finalizada_em is None
    assert _cadastros(estoque) == antes
    assert _armazens(estoque, "dg1022") == {".pi": "deleted", ".sp": "deleted"}
    assert _situacao(estoque, "b040.18.20") == "inactive", "o kit parado não volta ativo"


async def test_novo_nao_da_outra_entrada_a_peca_que_a_parte_b_ja_lancou(
    client, db, cena, estoque, auth_as
):
    await _pedido(db)
    row = await _lanc(db, "dg010.pi", peca_entrada_sku="dg010.sp")
    auth_as(cena.harry)
    p = await _previa(client, row)
    assert _da_previa(p, "Novo")["erro"] == (
        "Esta peça já entrou no Estoque (dg010): não entra de novo."
    )
    r = await _finalizar(client, row, condicao="Novo", armazem=".pi")
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "novo_indisponivel"), r.text
    assert _saldos(estoque, "dg010") == {}


async def test_novo_do_z_de_celular_que_esta_no_dv_diz_o_motivo(
    client, db, cena, estoque, auth_as, monkeypatch
):
    await _pedido(db)
    row = await _lanc(db, "z0399")
    regra = await _regra(db, "z0399")
    regra.tag_envio_id = await _tag_id(db, ".dv")
    await db.commit()

    async def _tem(_codigo):
        return 1

    monkeypatch.setattr(mf, "_unidades_no_estoque", _tem)
    auth_as(cena.harry)
    assert _da_previa(await _previa(client, row), "Novo")["erro"] == (
        "O z0399 está no dv, e celular não vai para lá: acerte a Tag de envio dele ou escolha "
        "Salvado ou Sucata."
    )


async def test_novo_que_falhou_tenta_de_novo_sem_dobrar(
    client, db, cena, estoque, auth_as, monkeypatch
):
    await _pedido(db)
    row = await _lanc(db, "dg010.pi")
    falha = _EntradaFalha(devolucao_erp._TRANSPORTE_ERP)
    monkeypatch.setattr(devolucao_erp, "_TRANSPORTE_ERP", falha)
    auth_as(cena.harry)

    r = await _finalizar(client, row, condicao="Novo", armazem=".sp")
    assert r.status_code == 200, r.text
    j = r.json()
    assert (j["tentar_de_novo"], j["finalizado"], j["condicao"]) == (True, None, "Novo")
    assert "A entrada no dg010 não terminou" in j["resumo"]
    assert _saldos(estoque, "dg010") == {}
    # A janela reabre só com o que foi escolhido.
    p = await _previa(client, row)
    assert (p["condicao"], len(p["condicoes"]), p["tentar_de_novo"]) == ("Novo", 1, True)
    assert _da_previa(p, "Novo")["armazem"] == ".sp"
    assert _da_previa(p, "Novo")["texto"].startswith("Volta para o dg010 · ")

    falha.falhar = False
    for i in range(3):
        r = await _finalizar(
            client, row, chave={"Idempotency-Key": f"tela-m863-100{i}"}, condicao=None
        )
        assert r.status_code == 200, r.text
        assert r.json()["tentar_de_novo"] is False
    assert _saldos(estoque, "dg010") == {".sp": 1}
    assert falha.entradas == 1
    assert await _regra(db, "z0400") is None


async def test_estoque_sem_responder_o_conferir_nao_grava(
    client, db, cena, estoque, auth_as, monkeypatch
):
    await _pedido(db)
    row = await _lanc(db, "dg010.pi")
    base = devolucao_erp._TRANSPORTE_ERP

    class _Fora(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            if request.url.path.endswith("/entradas/conferir"):
                raise httpx.ConnectError("fora", request=request)
            return await base.handle_async_request(request)

    monkeypatch.setattr(devolucao_erp, "_TRANSPORTE_ERP", _Fora())
    auth_as(cena.harry)
    p = await _previa(client, row)
    assert _da_previa(p, "Novo")["erro"] == mf.MSG_ESTOQUE_FORA
    assert _da_previa(p, "Salvado")["erro"] is None
    r = await _finalizar(client, row, condicao="Novo", armazem=".pi")
    assert (r.status_code, r.json()["detail"]["code"]) == (503, "estoque_fora")
    assert (await _linha(db, row)).manutencao_finalizada_em is None


async def test_dois_posts_com_condicoes_diferentes_vale_um_so(client, db, cena, estoque, auth_as):
    await _pedido(db)
    row = await _lanc(db, "dg010.pi")
    auth_as(cena.harry)
    a, b = await asyncio.gather(
        _finalizar(client, row, condicao="Novo", armazem=".pi"),
        _finalizar(
            client,
            row,
            chave={"Idempotency-Key": "outra-aba-0002"},
            condicao="Sucata",
            armazem=".sp",
        ),
    )
    assert {a.status_code, b.status_code} == {200}
    assert a.json()["codigo"] == b.json()["codigo"]
    total = sum(_saldos(estoque, "dg010").values()) + sum(_saldos(estoque, "z0400").values())
    assert total == 1, "uma peça, uma entrada"


# ================================================================ Sucata


async def test_sucata_cria_o_z_salvado_com_categoria_avulso_e_nome_sucata(
    client, db, cena, estoque, auth_as
):
    await _pedido(db)
    row = await _lanc(db, "dg010.pi")
    auth_as(cena.harry)

    r = await _finalizar(client, row, condicao="Sucata", armazem=".sp", campos={})

    assert r.status_code == 200, r.text
    j = r.json()
    assert (j["condicao"], j["codigo"], j["armazem"]) == ("Sucata", "z0400", "sp")
    assert j["resumo"] == f"Resolvido em {HOJE}. z0400 criado (Sucata) · entrada no armazém sp"
    assert j["mensagem"] == "Finalizado: z0400 criado (Sucata). O pedido passa para Resolvido."
    with estoque.connection() as con:
        nome, tipo = con.execute("SELECT name, kind FROM products WHERE sku='z0400'").fetchone()
    assert (nome, tipo) == ("Uranyx F105 12.64 - Preto SUCATA", "simple")
    assert _situacao(estoque, "z0400") == "active"
    assert sum(_saldos(estoque, "z0400").values()) == 1 and _saldos(estoque, "dg010") == {}
    assert not any(s.startswith("z0400.") for s in _cadastros(estoque))
    # As 3 marcas da linha SUCATA (M-864): Condição Salvado, Categoria Avulso e o nome.
    regra = await _regra(db, "z0400")
    assert (regra.vendas, regra.tag_envio_id) == (True, await _tag_id(db, ".sp"))
    categoria = await db.get(Segment, regra.categoria_venda_id)
    assert (categoria.name, categoria.parent_id) == (
        "avulso",
        cena.centros["Celular"].segment_id,
    )
    condicoes = (
        await db.scalars(
            select(ProdutoCadastro.nome)
            .join(ProdutoRegraCondicao, ProdutoRegraCondicao.condicao_id == ProdutoCadastro.id)
            .where(ProdutoRegraCondicao.sku_base == "z0400")
        )
    ).all()
    assert condicoes == ["Salvado"]
    row = await _linha(db, row)
    assert (row.manutencao_destino, row.estoque_destino_sku) == ("Sucata", "z0400")
    _sem_bling(cena)


async def test_sucata_que_falhou_refaz_com_o_mesmo_nome(
    client, db, cena, estoque, auth_as, monkeypatch
):
    await _pedido(db)
    row = await _lanc(db, "dg010.pi")
    falha = _EntradaFalha(devolucao_erp._TRANSPORTE_ERP)
    monkeypatch.setattr(devolucao_erp, "_TRANSPORTE_ERP", falha)
    auth_as(cena.harry)
    r = await _finalizar(client, row, condicao="Sucata", armazem=".sp")
    assert r.json()["tentar_de_novo"] is True
    p = await _previa(client, row)
    assert (p["condicao"], len(p["condicoes"])) == ("Sucata", 1)
    assert " SUCATA · Salvado, Categoria de venda Avulso" in _da_previa(p, "Sucata")["texto"]
    falha.falhar = False
    r = await _finalizar(
        client, row, chave={"Idempotency-Key": "tela-m863-2001"}, condicao="Sucata"
    )
    assert (r.json()["tentar_de_novo"], r.json()["condicao"]) == (False, "Sucata")
    with estoque.connection() as con:
        nome = con.execute("SELECT name FROM products WHERE sku='z0400'").fetchone()[0]
    assert nome == "Uranyx F105 12.64 - Preto SUCATA"
    assert sum(_saldos(estoque, "z0400").values()) == 1


async def test_sucata_sem_categoria_avulso_no_centro_pergunta(client, db, cena, estoque, auth_as):
    """O centro sem a Categoria de venda "avulso" ativa: só a Sucata pergunta o Centro de custo; o
    Salvado segue igual."""
    avulso = await db.scalar(
        select(Segment).where(
            Segment.name == "avulso", Segment.parent_id == cena.centros["Celular"].segment_id
        )
    )
    avulso.active = False
    await db.commit()
    await _pedido(db)
    row = await _lanc(db, "dg010.pi")
    auth_as(cena.harry)
    p = await _previa(client, row)
    assert _da_previa(p, "Salvado")["faltam"] == []
    assert [f["campo"] for f in _da_previa(p, "Sucata")["faltam"]] == ["centro_custo"]
    r = await _finalizar(client, row, condicao="Sucata", armazem=".pi")
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "faltam_campos")
    assert '"avulso"' in r.json()["detail"]["message"]
    assert await _regra(db, "z0400") is None


async def test_nome_do_salvado_tira_o_sucata_da_origem():
    """O z da Sucata que depois foi consertado: o z novo não nasce com SUCATA no nome."""
    for nome, esperado in (
        ("Uranyx S7 SUCATA", "Uranyx S7"),
        ("Uranyx S7 SALVADO SUCATA", "Uranyx S7"),
        ("Uranyx S7 SUCATA AVULSO", "Uranyx S7"),
        ("Uranyx S7 SALVADO", "Uranyx S7"),
        ("Uranyx Sucatão", "Uranyx Sucatão"),
        ("", None),
        (None, None),
    ):
        assert mf.nome_do_z(nome, mf.SALVADO) == esperado, nome


async def test_nome_de_sucata_puro():
    for nome, esperado in (
        ("Uranyx S7 32.256", "Uranyx S7 32.256 SUCATA"),
        ("Uranyx S7 32.256 SALVADO", "Uranyx S7 32.256 SUCATA"),
        ("Uranyx S7 AVULSO", "Uranyx S7 SUCATA"),
        ("Uranyx S7 SUCATA", "Uranyx S7 SUCATA"),
        ("Uranyx S7 SUCATA SUCATA", "Uranyx S7 SUCATA"),
        ("Uranyx S7 salvado sucata", "Uranyx S7 SUCATA"),
        ("SUCATA", None),
        ("", None),
        (None, None),
    ):
        assert mf.nome_de_sucata(nome) == esperado, nome
    longo = mf.nome_de_sucata("x" * 200)
    assert len(longo) == novo_svc.NOME_MAX and longo.endswith(" SUCATA")


# ================================================================ o Resumo de Garantia


async def test_sucata_nova_nao_e_perda_no_resumo_de_garantia():
    """A Sucata do Finalizar (com z e entrada) não conta como perdido; a antiga continua."""

    def _d(**kw):
        return SimpleNamespace(
            **{
                "pedido_bling": "1",
                "sku": "dg010",
                "condicao_produto": "Manutenção",
                "manutencao": True,
                "manutencao_destino": "Sucata",
                "estoque_conferir_action": None,
                "custo_produto": 100,
                "custo_manutencao": 50,
                "prazo": None,
                "created_at": datetime(2026, 12, 1, tzinfo=UTC),
                **kw,
            }
        )

    def _desfecho(d):
        return garantia_resumo.desfecho([d], "sku:dg010", {}, datetime.now(UTC).date())

    assert _desfecho(_d()).situacao == "perdido"
    assert _desfecho(_d(estoque_conferir_action="conferir")).situacao == "perdido"
    nova = _desfecho(_d(estoque_conferir_action=mf.MARCA_DAVINCI))
    assert (nova.situacao, nova.condicao) == ("consertado", "Sucata")
    assert _desfecho(_d(manutencao_destino="Novo")).situacao == "consertado"


async def test_o_resumo_de_garantia_le_a_marca_do_finalizar(client, db, cena, estoque, auth_as):
    await _pedido(db)
    row = await _lanc(db, "dg010.pi")
    auth_as(cena.harry)
    assert (await _finalizar(client, row, condicao="Sucata", armazem=".sp")).status_code == 200
    lidas = await garantia_resumo._devolucoes(db, {"313500"})
    assert [garantia_resumo.sucata_no_estoque(d) for d in lidas["313500"]] == [True]


# ================================================================ a lista continua igual


async def test_linha_antiga_de_sucata_e_novo_continua_com_a_dica_de_antes():
    def _d(destino):
        return Devolution(
            conta="x",
            condicao_produto="Manutenção",
            quantidade=1,
            sku="dg010.pi",
            manutencao_destino=destino,
            manutencao_finalizada_em=datetime(2026, 12, 9, 15, tzinfo=UTC),
            created_at=datetime(2026, 12, 1, tzinfo=UTC),
            updated_at=datetime(2026, 12, 9, 15, tzinfo=UTC),
        )

    assert mf.resumo(_d("Novo"), list(TAGS), {}, criado=False) == (
        "Resolvido em 09/12/2026. dg010 voltou Novo ao armazém pi"
    )
    assert not mf.novo_aqui(_d("Novo"))
