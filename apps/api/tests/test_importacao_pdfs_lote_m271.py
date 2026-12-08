"""M-271 (02/12/2026): Importação (servidor) — anexar o PDF da Simulação no lote e apagar o PDF
da DUIMP ou da Simulação (usa a coluna que já existe, import_lotes.simulacao_pdf; sem banco).

No molde de test_simulacao_lote_di.py:
- POST /lotes/{id}/simulacao anexa (campo "file", só PDF, não vazio, até 8 MB, importacao.edit)
  e responde o lote; anexar outro troca; recusado, o que estava fica. Recusas:
  simulacao_pdf_tipo_invalido, simulacao_pdf_vazio e simulacao_pdf_grande (as da DI não mudam).
- DELETE /lotes/{id}/simulacao-pdf e /lotes/{id}/di-pdf apagam só aquele arquivo e respondem o
  lote; apagar duas vezes (ou lote sem arquivo) dá a mesma resposta; lote inexistente, 404.
- Os GET continuam (importacao.view), sem cache no navegador; o PDF antigo (Financeiro, ML27)
  abre; apagado, o GET responde o 404 de sempre.
- tem_di_pdf/tem_simulacao_pdf mudam na hora, na resposta e no GET /lotes; listar não carrega
  o conteúdo dos PDFs.
- Apagar a DUIMP não muda número, pagamento, datas, Resumo, itens nem a Simulação; nada vai ao
  Bling; a financeiro_simulacao e a rota antiga do Financeiro ficam iguais.
- 3 departamentos, aberto e fechado; o Histórico guarda só o tamanho do arquivo.
Só dados FALSOS; nenhuma rede.
"""

from __future__ import annotations

import json
import re
import unicodedata
import uuid
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from urllib.parse import quote, unquote

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import event, select, text
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.config import get_settings
from app.models import (
    FinanceiroSimulacao,
    HistoricoAlteracao,
    HistoricoEvento,
    ImportLote,
    ImportLoteItem,
    ImportProduct,
    ImportResumo,
    User,
    UserRole,
)
from app.security.jwt import issue_session_token
from tests.test_importacao_estoque_m270 import _cadastro_do_erp_fora  # noqa: F401 — sem ERP

API = "/api/importacao"
OITO_MB = 8 * 1024 * 1024

PERM = {
    "importacao": {"view": True, "edit": True, "delete": True},
    "financeiro_simulacao": {"view": True, "edit": True, "delete": True},
}


def _pdf(marca: str, tamanho: int | None = None) -> bytes:
    """Um PDF falso com uma marca para reconhecer qual é qual."""
    base = f"%PDF-1.4\n% {marca}\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n".encode()
    if tamanho is None:
        return base
    return base + b"0" * (tamanho - len(base))


@pytest_asyncio.fixture
async def editor(make_user) -> User:
    return await make_user(role=UserRole.ADMIN, permissions=PERM)


async def _lote(db: AsyncSession, **kw: object) -> ImportLote:
    dados: dict[str, object] = {
        "categoria": "mala", "nome": f"T{uuid.uuid4().hex[:5]}", "abertura": date(2026, 8, 1),
    }
    dados.update(kw)
    lt = ImportLote(id=uuid.uuid4(), **dados)
    db.add(lt)
    await db.commit()
    await db.refresh(lt)
    return lt


async def _anexar_sim(client: AsyncClient, lote_id, conteudo: bytes, tipo="application/pdf",
                      nome="simulacao.pdf"):
    return await client.post(
        f"{API}/lotes/{lote_id}/simulacao", files={"file": (nome, conteudo, tipo)},
    )


async def _do_get_lotes(client: AsyncClient, lote: ImportLote) -> dict:
    r = await client.get(f"{API}/lotes", params={"categoria": lote.categoria})
    assert r.status_code == 200, r.text
    [item] = [x for x in r.json() if x["id"] == str(lote.id)]
    return item


async def _no_banco(db: AsyncSession, lote_id) -> ImportLote:
    return (
        await db.execute(
            select(ImportLote).where(ImportLote.id == lote_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


class _Comandos:
    """Os comandos SQL mandados ao banco durante o bloco."""

    def __init__(self) -> None:
        self.sql: list[str] = []

    def __enter__(self):
        event.listen(_db.engine.sync_engine, "before_cursor_execute", self._guarda)
        return self

    def __exit__(self, *exc):
        event.remove(_db.engine.sync_engine, "before_cursor_execute", self._guarda)

    def _guarda(self, conn, cursor, statement, *args, **kwargs) -> None:
        self.sql.append(statement)

    def escritas(self) -> list[str]:
        return [
            s for s in self.sql
            if s.lstrip().split(None, 1)[0].upper() in {"INSERT", "UPDATE", "DELETE"}
        ]


def _colunas_do_update(sql: str) -> set[str]:
    m = re.match(r"\s*UPDATE\s+(?:\S+\.)?import_lotes\s+SET\s+(.*?)\s+WHERE", sql, re.S | re.I)
    assert m, sql
    return {p.split("=", 1)[0].strip() for p in m.group(1).split(",")}


# ─── Simulação: anexa, abre, troca e apaga ─────────────────────────────────


@pytest.mark.asyncio
async def test_simulacao_anexa_abre_troca_e_apaga(
    db: AsyncSession, client: AsyncClient,
    auth_as: Callable[[User | None], None], editor: User,
):
    """Como o AG299 (Celular, aberto, sem arquivo): um PDF de 1 MB deixa tem_simulacao_pdf =
    true; o GET abre (sem cache); outro troca; o DELETE deixa false e o GET volta ao 404."""
    auth_as(editor)
    lt = await _lote(db, categoria="celular", nome="AG299", taxa=Decimal("5"),
                     frete_pct=Decimal("0.1"), adicional=Decimal("0"))
    assert (await _do_get_lotes(client, lt))["tem_simulacao_pdf"] is False

    um_mb = _pdf("primeira", 1024 * 1024)
    r = await _anexar_sim(client, lt.id, um_mb)
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["id"] == str(lt.id)
    assert corpo["tem_simulacao_pdf"] is True
    assert corpo["tem_di_pdf"] is False
    # A mesma resposta do GET /lotes (o lote), já com o flag novo.
    assert await _do_get_lotes(client, lt) == corpo

    g = await client.get(f"{API}/lotes/{lt.id}/simulacao-pdf")
    assert g.status_code == 200
    assert g.content == um_mb
    assert g.headers["content-type"] == "application/pdf"
    assert g.headers["cache-control"] == "no-store"
    assert 'filename="simulacao_AG299.pdf"' in g.headers["content-disposition"]

    # Anexar outro troca (um por lote).
    outro = _pdf("segunda")
    r = await _anexar_sim(client, lt.id, outro, nome="outra.pdf")
    assert r.status_code == 200, r.text
    g = await client.get(f"{API}/lotes/{lt.id}/simulacao-pdf")
    assert g.content == outro
    assert (await _no_banco(db, lt.id)).simulacao_pdf == outro

    # Apaga: coluna vazia, flag false na resposta e no GET /lotes; o GET responde o de sempre.
    d = await client.delete(f"{API}/lotes/{lt.id}/simulacao-pdf")
    assert d.status_code == 200, d.text
    assert d.json()["tem_simulacao_pdf"] is False
    assert (await _do_get_lotes(client, lt))["tem_simulacao_pdf"] is False
    assert (await _no_banco(db, lt.id)).simulacao_pdf is None
    g = await client.get(f"{API}/lotes/{lt.id}/simulacao-pdf")
    assert g.status_code == 404
    assert g.json()["detail"]["code"] == "simulacao_pdf_nao_encontrado"


@pytest.mark.asyncio
async def test_pdf_antigo_do_financeiro_abre_troca_apaga_e_a_rota_antiga_fica_igual(
    db: AsyncSession, client: AsyncClient,
    auth_as: Callable[[User | None], None], editor: User,
):
    """Como o ML27: o PDF gravado pela antiga Financeiro › Simulação continua abrindo; outro
    POST troca; o DELETE deixa false. A financeiro_simulacao e a rota anexar-lote ficam iguais:
    apagar no lote não apaga lá."""
    auth_as(editor)
    lt = await _lote(db, categoria="mala", nome="ML27", fechamento=date(2026, 9, 1),
                     realizado=Decimal("100.00"))
    sim = FinanceiroSimulacao(
        id=uuid.uuid4(), lote_id=lt.id, cliente="Cliente Teste", data=date(2026, 8, 1),
        taxa_cambio=Decimal("5.0"), frete_seguro_usd=Decimal("1000"),
        valor_unitario_usd=Decimal("10"), quantidade=100, aliquota_ii=Decimal("0.16"),
    )
    db.add(sim)
    await db.commit()
    r = await client.post(f"/api/financeiro/simulacao/{sim.id}/anexar-lote")
    assert r.status_code == 200, r.text
    antigo = (await _no_banco(db, lt.id)).simulacao_pdf
    assert antigo is not None and antigo.startswith(b"%PDF")

    assert (await _do_get_lotes(client, lt))["tem_simulacao_pdf"] is True
    g = await client.get(f"{API}/lotes/{lt.id}/simulacao-pdf")
    assert g.status_code == 200
    assert g.content == antigo

    novo = _pdf("trocado no lote")
    r = await _anexar_sim(client, lt.id, novo)
    assert r.status_code == 200, r.text
    assert (await client.get(f"{API}/lotes/{lt.id}/simulacao-pdf")).content == novo

    d = await client.delete(f"{API}/lotes/{lt.id}/simulacao-pdf")
    assert d.status_code == 200, d.text
    assert d.json()["tem_simulacao_pdf"] is False

    # A simulação do Financeiro continua lá, com o PDF dela e a rota de anexar.
    ainda = (
        await db.execute(
            select(FinanceiroSimulacao).where(FinanceiroSimulacao.id == sim.id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert ainda.lote_id == lt.id
    r = await client.get(f"/api/financeiro/simulacao/{sim.id}/pdf")
    assert r.status_code == 200
    assert r.content.startswith(b"%PDF")
    r = await client.post(f"/api/financeiro/simulacao/{sim.id}/anexar-lote")
    assert r.status_code == 200, r.text
    assert (await _do_get_lotes(client, lt))["tem_simulacao_pdf"] is True


# ─── DUIMP: apagar sem mudar número, pagamento e o resto ───────────────────


@pytest.mark.asyncio
async def test_apagar_duimp_mantem_numero_pagamento_datas_resumo_itens_e_simulacao(
    db: AsyncSession, client: AsyncClient,
    auth_as: Callable[[User | None], None], editor: User,
):
    """Como o EL02 (Eletro, fechado, 26BR0002129910-3, com PDF e pagamento lançado): o DELETE
    …/di-pdf deixa tem_di_pdf = false; o número, o pagamento, as datas, o Resumo, os itens e o
    PDF da Simulação ficam. Só o import_lotes muda (o arquivo e o nome dele): nada vai ao
    Bling."""
    auth_as(editor)
    pagamento = {
        "status": "ok", "erro": None, "valor_total": "1000.00", "parcelas": 2,
        "periodo": "mensal", "primeiro_vencimento": "2026-08-10",
        "lancado_em": "2026-08-01T12:00:00+00:00", "bling_ids": [9001, 9002],
    }
    sim_pdf = _pdf("simulacao do EL02")
    lt = await _lote(
        db, categoria="eletro", nome="EL02", abertura=date(2026, 3, 1),
        fechamento=date(2026, 9, 11), realizado=Decimal("384286.53"),
        di_numero="26BR0002129910-3", di_pdf=_pdf("duimp do EL02"),
        di_pdf_filename="duimp_el02.pdf", di_pagamento=pagamento, simulacao_pdf=sim_pdf,
    )
    prod = ImportProduct(categoria="eletro", sku="uaf001.ci", modelo_bling="Airfryer",
                         custo_bling=Decimal("490.00"))
    db.add(prod)
    await db.flush()
    db.add(ImportLoteItem(lote_id=lt.id, product_id=prod.id, quantidade=800))
    db.add(ImportResumo(categoria="eletro", data=date(2026, 9, 11), lote_id=lt.id,
                        lote_nome="EL02", saldo=Decimal("7713.47")))
    await db.commit()

    antes = await _do_get_lotes(client, lt)
    assert antes["tem_di_pdf"] is True and antes["tem_simulacao_pdf"] is True

    import app.services.nf_emissao_gerar as gerar

    chamou_bling: list[object] = []

    async def _nao_pode(*a, **k):
        chamou_bling.append((a, k))
        raise AssertionError("não pode chamar o Bling")

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(gerar, "_bling_client_opt", _nao_pode)
        with _Comandos() as com:
            d = await client.delete(f"{API}/lotes/{lt.id}/di-pdf")
    assert d.status_code == 200, d.text
    assert chamou_bling == []
    [update] = com.escritas()
    assert _colunas_do_update(update) <= {"di_pdf", "di_pdf_filename", "updated_at"}
    assert {"di_pdf", "di_pdf_filename"} <= _colunas_do_update(update)

    depois = d.json()
    assert depois["tem_di_pdf"] is False
    # Todo o resto da resposta igual (número, pagamento, datas, contas, Simulação).
    assert {k: v for k, v in depois.items() if k != "tem_di_pdf"} == {
        k: v for k, v in antes.items() if k != "tem_di_pdf"
    }
    assert depois["di_numero"] == "26BR0002129910-3"
    assert depois["di_pagamento"] == pagamento
    assert await _do_get_lotes(client, lt) == depois

    banco = await _no_banco(db, lt.id)
    assert banco.di_pdf is None and banco.di_pdf_filename is None
    assert banco.simulacao_pdf == sim_pdf
    assert (banco.abertura, banco.fechamento) == (date(2026, 3, 1), date(2026, 9, 11))
    resumo = (await db.execute(
        select(ImportResumo).where(ImportResumo.lote_id == lt.id)
        .execution_options(populate_existing=True)
    )).scalars().all()
    assert [(x.lote_nome, x.saldo) for x in resumo] == [("EL02", Decimal("7713.47"))]
    item = (await db.execute(
        select(ImportLoteItem).where(ImportLoteItem.lote_id == lt.id)
        .execution_options(populate_existing=True)
    )).scalar_one()
    assert item.quantidade == 800

    g = await client.get(f"{API}/lotes/{lt.id}/di-pdf")
    assert g.status_code == 404
    assert g.json()["detail"]["code"] == "di_pdf_nao_encontrado"
    # O PDF da Simulação continua abrindo.
    assert (await client.get(f"{API}/lotes/{lt.id}/simulacao-pdf")).content == sim_pdf


@pytest.mark.asyncio
async def test_apagar_a_simulacao_nao_muda_a_duimp(
    db: AsyncSession, client: AsyncClient,
    auth_as: Callable[[User | None], None], editor: User,
):
    auth_as(editor)
    di = _pdf("duimp")
    lt = await _lote(db, di_numero="26/1", di_pdf=di, di_pdf_filename="duimp.pdf",
                     simulacao_pdf=_pdf("sim"))
    with _Comandos() as com:
        d = await client.delete(f"{API}/lotes/{lt.id}/simulacao-pdf")
    assert d.status_code == 200, d.text
    assert (d.json()["tem_simulacao_pdf"], d.json()["tem_di_pdf"]) == (False, True)
    [update] = com.escritas()
    assert _colunas_do_update(update) <= {"simulacao_pdf", "updated_at"}
    g = await client.get(f"{API}/lotes/{lt.id}/di-pdf")
    assert g.status_code == 200
    assert g.content == di
    assert 'filename="duimp.pdf"' in g.headers["content-disposition"]
    assert g.headers["cache-control"] == "no-store"
    # Anexar a Simulação também não mexe na DUIMP.
    r = await _anexar_sim(client, lt.id, _pdf("sim nova"))
    assert r.status_code == 200
    banco = await _no_banco(db, lt.id)
    assert (banco.di_pdf, banco.di_pdf_filename, banco.di_numero) == (di, "duimp.pdf", "26/1")


@pytest.mark.asyncio
async def test_apagar_duas_vezes_e_lote_sem_arquivo_mesma_resposta_sem_gravar(
    db: AsyncSession, client: AsyncClient,
    auth_as: Callable[[User | None], None], editor: User,
):
    auth_as(editor)
    lt = await _lote(db, di_pdf=_pdf("d"), di_pdf_filename="d.pdf", simulacao_pdf=_pdf("s"))
    for rota in ("simulacao-pdf", "di-pdf"):
        primeira = await client.delete(f"{API}/lotes/{lt.id}/{rota}")
        assert primeira.status_code == 200, primeira.text
        with _Comandos() as com:
            segunda = await client.delete(f"{API}/lotes/{lt.id}/{rota}")
        assert segunda.status_code == 200, segunda.text
        assert segunda.json() == primeira.json()
        # Sem arquivo, nada é gravado.
        assert com.escritas() == []
    corpo = segunda.json()
    assert (corpo["tem_simulacao_pdf"], corpo["tem_di_pdf"]) == (False, False)

    vazio = await _lote(db)
    for rota in ("simulacao-pdf", "di-pdf"):
        r = await client.delete(f"{API}/lotes/{vazio.id}/{rota}")
        assert r.status_code == 200, r.text
        assert r.json() == await _do_get_lotes(client, vazio)


# ─── recusas ───────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_recusas_da_simulacao_e_o_que_estava_fica(
    db: AsyncSession, client: AsyncClient,
    auth_as: Callable[[User | None], None], editor: User,
):
    auth_as(editor)
    estava = _pdf("estava")
    lt = await _lote(db, simulacao_pdf=estava)

    r = await _anexar_sim(client, lt.id, b"nao sou pdf", tipo="text/plain", nome="s.txt")
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "simulacao_pdf_tipo_invalido"

    r = await _anexar_sim(client, lt.id, b"")
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "simulacao_pdf_vazio"

    r = await _anexar_sim(client, lt.id, _pdf("grande", OITO_MB + 1))
    assert r.status_code == 413
    assert r.json()["detail"]["code"] == "simulacao_pdf_grande"

    # Exatamente 8 MB passa.
    assert (await _no_banco(db, lt.id)).simulacao_pdf == estava
    no_teto = _pdf("8 MB", OITO_MB)
    r = await _anexar_sim(client, lt.id, no_teto)
    assert r.status_code == 200, r.text
    assert (await client.get(f"{API}/lotes/{lt.id}/simulacao-pdf")).content == no_teto


@pytest.mark.asyncio
async def test_recusas_da_duimp_com_os_codigos_de_sempre_e_o_que_estava_fica(
    db: AsyncSession, client: AsyncClient,
    auth_as: Callable[[User | None], None], editor: User,
):
    auth_as(editor)
    estava = _pdf("duimp que estava")
    lt = await _lote(db, di_pdf=estava, di_pdf_filename="estava.pdf")
    casos = [
        (("d.txt", b"nao sou pdf", "text/plain"), 400, "di_pdf_tipo_invalido"),
        (("d.pdf", b"", "application/pdf"), 400, "di_pdf_vazio"),
        (("d.pdf", _pdf("grande", OITO_MB + 1), "application/pdf"), 413, "di_pdf_grande"),
    ]
    for arquivo, codigo_http, codigo in casos:
        r = await client.post(f"{API}/lotes/{lt.id}/di", files={"file": arquivo})
        assert r.status_code == codigo_http, r.text
        assert r.json()["detail"]["code"] == codigo
    banco = await _no_banco(db, lt.id)
    assert (banco.di_pdf, banco.di_pdf_filename) == (estava, "estava.pdf")
    assert banco.simulacao_pdf is None


# ─── permissões e lote inexistente ─────────────────────────────────────────


@pytest.mark.asyncio
async def test_so_importacao_view_abre_e_nao_anexa_nem_apaga(
    db: AsyncSession, client: AsyncClient,
    auth_as: Callable[[User | None], None], make_user,
):
    sim, di = _pdf("sim"), _pdf("di")
    lt = await _lote(db, simulacao_pdf=sim, di_pdf=di, di_pdf_filename="di.pdf")
    leitor = await make_user(permissions={"importacao": {"view": True}})
    auth_as(leitor)
    assert (await client.get(f"{API}/lotes/{lt.id}/simulacao-pdf")).content == sim
    assert (await client.get(f"{API}/lotes/{lt.id}/di-pdf")).content == di
    for r in (
        await _anexar_sim(client, lt.id, _pdf("outro")),
        await client.delete(f"{API}/lotes/{lt.id}/simulacao-pdf"),
        await client.delete(f"{API}/lotes/{lt.id}/di-pdf"),
    ):
        assert r.status_code == 403, r.text
    banco = await _no_banco(db, lt.id)
    assert (banco.simulacao_pdf, banco.di_pdf) == (sim, di)

    sem = await make_user(permissions={"financeiro_simulacao": {"view": True}})
    auth_as(sem)
    for metodo, rota in (
        ("get", "simulacao-pdf"), ("get", "di-pdf"),
        ("delete", "simulacao-pdf"), ("delete", "di-pdf"),
    ):
        r = await getattr(client, metodo)(f"{API}/lotes/{lt.id}/{rota}")
        assert r.status_code == 403, (metodo, rota)
    assert (await _anexar_sim(client, lt.id, _pdf("x"))).status_code == 403

    auth_as(None)
    for metodo, rota in (("delete", "simulacao-pdf"), ("delete", "di-pdf")):
        r = await getattr(client, metodo)(f"{API}/lotes/{lt.id}/{rota}")
        assert r.status_code in (401, 403), rota
    assert (await _anexar_sim(client, lt.id, _pdf("x"))).status_code in (401, 403)


@pytest.mark.asyncio
async def test_lote_inexistente_como_nas_outras_rotas_do_lote(
    client: AsyncClient, auth_as: Callable[[User | None], None], editor: User,
):
    auth_as(editor)
    fantasma = uuid.uuid4()
    for r in (
        await _anexar_sim(client, fantasma, _pdf("x")),
        await client.delete(f"{API}/lotes/{fantasma}/simulacao-pdf"),
        await client.delete(f"{API}/lotes/{fantasma}/di-pdf"),
        await client.get(f"{API}/lotes/{fantasma}/simulacao-pdf"),
    ):
        assert r.status_code == 404, r.text
        assert r.json()["detail"]["code"] == "lote_not_found"


# ─── 3 departamentos, aberto e fechado ─────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("categoria", ["celular", "eletro", "mala"])
@pytest.mark.parametrize("fechado", [False, True])
async def test_tres_departamentos_aberto_e_fechado(
    db: AsyncSession, client: AsyncClient,
    auth_as: Callable[[User | None], None], editor: User,
    categoria: str, fechado: bool,
):
    auth_as(editor)
    lt = await _lote(db, categoria=categoria, fechamento=date(2026, 9, 1) if fechado else None,
                     di_pdf=_pdf("di"), di_pdf_filename="di.pdf")
    r = await _anexar_sim(client, lt.id, _pdf(f"sim {categoria}"))
    assert r.status_code == 200, r.text
    assert (r.json()["tem_simulacao_pdf"], r.json()["tem_di_pdf"]) == (True, True)
    assert r.json()["is_aberto"] is (not fechado)
    d = await client.delete(f"{API}/lotes/{lt.id}/di-pdf")
    assert d.status_code == 200, d.text
    assert (d.json()["tem_simulacao_pdf"], d.json()["tem_di_pdf"]) == (True, False)
    item = await _do_get_lotes(client, lt)
    assert (item["tem_simulacao_pdf"], item["tem_di_pdf"]) == (True, False)
    if not fechado:
        r = await client.get(f"{API}/lote-ativo", params={"categoria": categoria})
        assert r.status_code == 200
        assert (r.json()["tem_simulacao_pdf"], r.json()["tem_di_pdf"]) == (True, False)
    d = await client.delete(f"{API}/lotes/{lt.id}/simulacao-pdf")
    assert d.status_code == 200, d.text
    assert (d.json()["tem_simulacao_pdf"], d.json()["tem_di_pdf"]) == (False, False)


# ─── listar não carrega o conteúdo dos PDFs ────────────────────────────────


@pytest.mark.asyncio
async def test_listar_lotes_nao_carrega_o_conteudo_dos_pdfs(
    db: AsyncSession, client: AsyncClient,
    auth_as: Callable[[User | None], None], editor: User,
):
    """GET /lotes, GET /lote-ativo e GET /lotes/resumo: só se tem ou não tem. A aba Frete (o lote
    vem uma vez por item) também não lê os PDFs."""
    auth_as(editor)
    com_os_dois = await _lote(db, categoria="mala", nome="M1", simulacao_pdf=_pdf("s"),
                              di_pdf=_pdf("d"), di_pdf_filename="d.pdf")
    so_di = await _lote(db, categoria="mala", nome="M2", di_pdf=_pdf("d2"))
    nenhum = await _lote(db, categoria="mala", nome="M3")
    ativo = await _lote(db, categoria="eletro", nome="E1", simulacao_pdf=_pdf("e"))
    celular = await _lote(db, categoria="celular", nome="AG1", frete_pct=Decimal("0.16"),
                          simulacao_pdf=_pdf("c"), di_pdf=_pdf("cd"))
    prods = [
        ImportProduct(categoria="celular", sku=f"dg05{i}.ci", modelo_bling=f"Celular {i}",
                      custo_bling=Decimal("100.00"))
        for i in range(2)
    ]
    db.add_all(prods)
    await db.flush()
    db.add_all(
        ImportLoteItem(lote_id=celular.id, product_id=p.id, quantidade=10,
                       valor_usd=Decimal("50"))
        for p in prods
    )
    await db.commit()

    with _Comandos() as com:
        lista = (await client.get(f"{API}/lotes", params={"categoria": "mala"})).json()
        ativo_r = (await client.get(f"{API}/lote-ativo", params={"categoria": "eletro"})).json()
        resumo = (await client.get(f"{API}/lotes/resumo")).json()
        frete = await client.get(f"{API}/frete", params={"categoria": "celular"})
    assert frete.status_code == 200, frete.text
    assert [x["lote_nome"] for x in frete.json()["rows"]] == ["AG1", "AG1"]

    flags = {x["id"]: (x["tem_simulacao_pdf"], x["tem_di_pdf"]) for x in lista}
    assert flags == {
        str(com_os_dois.id): (True, True),
        str(so_di.id): (False, True),
        str(nenhum.id): (False, False),
    }
    assert (ativo_r["id"], ativo_r["tem_simulacao_pdf"], ativo_r["tem_di_pdf"]) == (
        str(ativo.id), True, False,
    )
    flags_resumo = {x["id"]: (x["tem_simulacao_pdf"], x["tem_di_pdf"]) for x in resumo["items"]}
    assert flags_resumo[str(ativo.id)] == (True, False)
    assert {k: flags_resumo[k] for k in flags} == flags

    lidas = [s for s in com.sql if "import_lotes" in s]
    assert lidas
    for sql in lidas:
        for coluna in ("simulacao_pdf", "di_pdf"):
            citada = len(re.findall(rf"import_lotes\.{coluna}\b", sql))
            assert citada == len(re.findall(rf"import_lotes\.{coluna} IS NOT NULL", sql)), sql
    assert com.escritas() == []


@pytest.mark.asyncio
async def test_lista_de_produtos_nao_carrega_o_conteudo_dos_pdfs(
    db: AsyncSession, client: AsyncClient,
    auth_as: Callable[[User | None], None], editor: User,
):
    """O GET /products (a tela relê sozinha a cada 60 s) traz o lote uma vez por item: os PDFs
    dele (Simulação e DUIMP, até 8 MB cada) não são lidos. As contas do lote (quantidade e
    custo realizado) continuam saindo dele."""
    auth_as(editor)
    lt = await _lote(db, categoria="celular", nome="ML25", taxa=Decimal("5"),
                     frete_pct=Decimal("0"), adicional=Decimal("0"),
                     simulacao_pdf=_pdf("sim", 4096), di_pdf=_pdf("duimp", 4096),
                     di_pdf_filename="duimp.pdf")
    prods = [
        ImportProduct(categoria="celular", sku=f"dg09{i}.ci", modelo_bling=f"Celular {i}",
                      custo_bling=Decimal("100.00"))
        for i in range(3)
    ]
    db.add_all(prods)
    await db.flush()
    db.add_all(
        ImportLoteItem(lote_id=lt.id, product_id=p.id, quantidade=10, valor_usd=Decimal("20"))
        for p in prods
    )
    await db.commit()

    with _Comandos() as com:
        r = await client.get(f"{API}/products", params={"categoria": "celular"})
    assert r.status_code == 200, r.text
    por_sku = {x["sku"]: x for x in r.json()}
    for p in prods:
        assert por_sku[p.sku]["lote_quantidades"] == {str(lt.id): 10}
        assert Decimal(por_sku[p.sku]["custo_realizado"]) == Decimal("100")

    lidas = [s for s in com.sql if "import_lotes" in s]
    assert lidas
    for sql in lidas:
        for coluna in ("simulacao_pdf", "di_pdf"):
            citada = len(re.findall(rf"import_lotes\.{coluna}\b", sql))
            assert citada == len(re.findall(rf"import_lotes\.{coluna} IS NOT NULL", sql)), sql


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("nome", "ascii_"),
    [
        ("DUIMP – EL02.pdf", "DUIMP_EL02.pdf"),
        # Como o Mac grava: "ç" e "ã" com o acento separado da letra.
        (unicodedata.normalize("NFD", "DUIMP Importação.pdf"), "DUIMP_Importacao.pdf"),
    ],
)
async def test_pdf_da_duimp_abre_com_nome_fora_do_latin1(
    db: AsyncSession, client: AsyncClient,
    auth_as: Callable[[User | None], None], editor: User, nome: str, ascii_: str,
):
    """O nome original do arquivo ia direto no Content-Disposition, que só aceita latin-1: com
    travessão ou acento decomposto o GET dava 500 e a janela do PDF não abria. Agora abre, com o
    nome em ASCII em filename e o nome inteiro em filename*=UTF-8''. O nome gravado não muda."""
    auth_as(editor)
    lt = await _lote(db, categoria="eletro", nome="EL02", di_numero="26/9")
    di = _pdf("duimp el02")
    r = await client.post(
        f"{API}/lotes/{lt.id}/di", files={"file": (nome, di, "application/pdf")},
    )
    assert r.status_code == 200, r.text
    assert r.json()["tem_di_pdf"] is True
    assert (await _no_banco(db, lt.id)).di_pdf_filename == nome

    g = await client.get(f"{API}/lotes/{lt.id}/di-pdf")
    assert g.status_code == 200, g.text
    assert g.content == di
    assert g.headers["content-type"] == "application/pdf"
    assert g.headers["cache-control"] == "no-store"
    cabecalho = g.headers["content-disposition"]
    assert cabecalho == (
        f"attachment; filename=\"{ascii_}\"; filename*=UTF-8''{quote(nome, safe='')}"
    )
    assert unquote(cabecalho.split("filename*=UTF-8''", 1)[1]) == nome


# ─── Histórico: o conteúdo do PDF nunca vai para lá ────────────────────────


def _logar(client: AsyncClient, user: User) -> None:
    """Login de verdade (cookie): é o caminho que diz ao Histórico quem é a pessoa."""
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


@pytest.mark.asyncio
async def test_historico_guarda_so_o_tamanho_do_pdf(
    db: AsyncSession, client: AsyncClient, editor: User,
):
    _logar(client, editor)
    lt = await _lote(db, categoria="celular", nome="AGHIST")
    marca = "CONTEUDO-SECRETO-M271"
    pdf = _pdf(marca, 4096)

    r = await _anexar_sim(client, lt.id, pdf)
    assert r.status_code == 200, r.text
    r = await client.delete(f"{API}/lotes/{lt.id}/simulacao-pdf")
    assert r.status_code == 200, r.text

    alteracoes = (
        await db.execute(
            select(HistoricoAlteracao)
            .where(HistoricoAlteracao.tabela == "import_lotes",
                   HistoricoAlteracao.registro_id == str(lt.id))
            .order_by(HistoricoAlteracao.id)
            .execution_options(populate_existing=True)
        )
    ).scalars().all()
    anexou, apagou = [a for a in alteracoes if a.operacao == "U"]
    assert anexou.depois["simulacao_pdf"] == {"_arquivo": True, "bytes": len(pdf)}
    assert anexou.antes["simulacao_pdf"] is None
    assert apagou.antes["simulacao_pdf"] == {"_arquivo": True, "bytes": len(pdf)}
    assert apagou.depois["simulacao_pdf"] is None

    # Em nenhum lugar do Histórico (alterações e eventos) aparece o conteúdo, nem em hex.
    tudo = json.dumps(
        [
            (a.antes, a.depois, a.ident, a.rotulo, a.item)
            for a in (await db.execute(select(HistoricoAlteracao))).scalars().all()
        ]
        + [
            e.corpo
            for e in (
                await db.execute(
                    select(HistoricoEvento).execution_options(populate_existing=True)
                )
            ).scalars().all()
        ],
        default=str,
    )
    assert marca not in tudo
    assert marca.encode().hex() not in tudo
    bruto = (await db.execute(text("SELECT count(*) FROM historico_alteracao"))).scalar_one()
    assert bruto >= 2
