"""Código de rastreio impresso na etiqueta (Anjun da Temu, Shein) guardado com ela — 01/12/2026.

A câmera da bancada abre o pedido pelo código de barras da etiqueta. Faltavam a Temu
sem API (Anjun, `AJ` + 15) e a Shein (`GC` + 16): o DaVinci não guardava esses
códigos. Agora a subida da etiqueta grava `nf_etiqueta_arquivo.rastreio_impresso`
(lote e por pedido), a 0541 cria a coluna igual ao model e o
`scripts/etiqueta_rastreio_backfill` preenche as etiquetas que já estavam no banco.
"""

# ruff: noqa: S608
from __future__ import annotations

import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from httpx import AsyncClient
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Base, NfEtiquetaArquivo, StoreInfo, User
from app.services import nf_etiqueta_codigo as cod
from scripts import etiqueta_rastreio_backfill as backfill
from tests import test_nf_etiqueta_temu as _temu
from tests.declaracao_sintetica import etiqueta_shopee
from tests.test_nf_etiqueta_temu import (
    _CHAVE,
    _RASTREIO,
    _anjun,
    _FakeBling,
    _linhas_anjun,
    _lojas,
    _lote,
    _pdf,
    _pedido,
    _upload,
)

# As mesmas fixtures do teste da Temu (admin, Bling falso com o token do agente).
admin = _temu.admin
fake_bling = _temu.fake_bling

_GC = "GC1234567890123456"
_LOJA_SHEIN = "205925399"


def _linhas_shein(codigo: str = _GC) -> list[str]:
    """Etiqueta do pacote da Shein (sintética: só o que importa aqui)."""
    return [
        "SHEIN",
        "DESTINATÁRIO",
        "Fulana De Tal",
        "CEP: 01001-000",
        codigo,
        "REMETENTE",
        "Loja Origem XYZ",
    ]


# --- puro -----------------------------------------------------------------------------


def test_le_o_codigo_da_anjun_e_o_da_shein():
    assert cod.codigo_no_texto("\n".join(_linhas_anjun())) == _RASTREIO
    assert cod.codigo_no_texto("\n".join(_linhas_shein())) == _GC
    assert cod.codigo_no_pdf(_anjun()) == _RASTREIO
    assert cod.codigo_no_pdf(_pdf([_linhas_shein()])) == _GC


def test_nao_casa_pedaco_de_outro_codigo():
    # o "Pedido: AJ" + 13 da Anjun (o mesmo código cortado), a chave de 44,
    # AJ/GC dentro de token maior
    assert cod.codigos_no_texto("Pedido: AJ2611111626917") == []
    assert cod.codigos_no_texto(_CHAVE) == []
    assert cod.codigos_no_texto("XAJ261111162691701") == []
    assert cod.codigos_no_texto("AJ2611111626917019") == []
    assert cod.codigos_no_texto("GC12345678901234567") == []
    assert cod.codigos_no_texto("PK-GC1234567890123456X") == []


def test_dois_codigos_diferentes_nao_decide():
    texto = "\n".join(_linhas_anjun() + _linhas_anjun(rastreio="AJ261111162691702"))
    assert len(cod.codigos_no_texto(texto)) == 2
    assert cod.codigo_no_texto(texto) is None
    # o mesmo código duas vezes (etiqueta + declaração com "Código de Rastreamento") é um só
    assert cod.codigo_no_texto(f"{_RASTREIO}\nCódigo de Rastreamento: {_RASTREIO}") == _RASTREIO


def test_pdf_que_nao_abre_e_sem_codigo():
    assert cod.codigo_no_pdf(b"isto nao e pdf") is None
    assert cod.codigo_no_pdf(None) is None
    assert cod.codigo_no_pdf(etiqueta_shopee()) is None


# --- subida da etiqueta ------------------------------------------------------------------


async def _linha(db: AsyncSession, numero: str) -> NfEtiquetaArquivo:
    db.expire_all()
    return (
        await db.execute(select(NfEtiquetaArquivo).where(NfEtiquetaArquivo.pedido_bling == numero))
    ).scalar_one()


@pytest.mark.asyncio
async def test_lote_da_anjun_grava_o_codigo_no_pedido(
    db: AsyncSession, client: AsyncClient, admin: User, fake_bling: _FakeBling
):
    await _lojas(db, admin)
    db.add(_pedido("309001"))
    await db.commit()
    body = await _lote(client, _anjun())
    assert body["casadas"] == ["309001"]
    assert (await _linha(db, "309001")).rastreio_impresso == _RASTREIO


@pytest.mark.asyncio
async def test_upload_por_pedido_grava_anjun_e_shein_e_regrava(
    db: AsyncSession, client: AsyncClient, admin: User, fake_bling: _FakeBling
):
    await _lojas(db, admin)
    db.add(
        StoreInfo(
            user_id=admin.id, platform="shein", account_name="kia", bling_store_id=_LOJA_SHEIN
        )
    )
    db.add(_pedido("309001"))
    db.add(_pedido("309050", loja=_LOJA_SHEIN, numeroloja="GSH1234567890"))
    await db.commit()

    await _upload(client, "309001", _anjun())
    assert (await _linha(db, "309001")).rastreio_impresso == _RASTREIO
    await _upload(client, "309050", _pdf([_linhas_shein()]))
    assert (await _linha(db, "309050")).rastreio_impresso == _GC
    # etiqueta nova do mesmo pedido sem o código (reimpressão por outra
    # transportadora): o código velho sai
    await _upload(client, "309050", etiqueta_shopee())
    assert (await _linha(db, "309050")).rastreio_impresso is None


@pytest.mark.asyncio
async def test_etiqueta_da_shopee_fica_sem_codigo(
    db: AsyncSession, client: AsyncClient, admin: User, fake_bling: _FakeBling
):
    await _lojas(db, admin)
    db.add(_pedido("309030", loja="205925391", numeroloja="251127AAAA0030"))
    await db.commit()
    await _upload(client, "309030", etiqueta_shopee())
    assert (await _linha(db, "309030")).rastreio_impresso is None


# --- backfill das etiquetas que já estavam no banco ---------------------------------------


@pytest.mark.asyncio
async def test_backfill_seco_conta_e_gravar_preenche_so_temu_e_shein(
    db: AsyncSession, client: AsyncClient, admin: User, fake_bling: _FakeBling
):
    await _lojas(db, admin)
    db.add(
        StoreInfo(
            user_id=admin.id, platform="shein", account_name="kia", bling_store_id=_LOJA_SHEIN
        )
    )
    db.add(_pedido("309001"))
    db.add(_pedido("309050", loja=_LOJA_SHEIN, numeroloja="GSH1234567890"))
    db.add(_pedido("309030", loja="205925391", numeroloja="251127AAAA0030"))  # Shopee
    db.add(_pedido("309040"))  # Temu antiga (fora da janela)
    await db.commit()
    for numero, pdf in (
        ("309001", _anjun()),
        ("309050", _pdf([_linhas_shein()])),
        # código numa etiqueta da Shopee: fica de fora sem --todas
        ("309030", _pdf([_linhas_anjun(rastreio="AJ999999999999999")])),
        ("309040", _anjun(rastreio="AJ261111162691799")),
    ):
        await _upload(client, numero, pdf)
    # como se tivessem subido antes da 0541: coluna vazia
    await db.execute(update(NfEtiquetaArquivo).values(rastreio_impresso=None))
    velho = datetime.now(UTC) - timedelta(days=30)
    await db.execute(
        text(
            f'UPDATE "{Base.metadata.schema}".nf_etiqueta_arquivo'
            " SET created_at = :v, updated_at = :v WHERE pedido_bling = '309040'"
        ),
        {"v": velho},
    )
    await db.commit()

    seco = await backfill.preencher(db, gravar=False)
    assert seco == {
        "etiquetas_lidas": 2,
        "com_codigo": 2,
        "anjun": 1,
        "shein": 1,
        "sem_codigo": 0,
        "gravadas": 0,
    }
    assert (await _linha(db, "309001")).rastreio_impresso is None  # seco não grava

    antes = (await _linha(db, "309001")).updated_at
    feito = await backfill.preencher(db, gravar=True)
    assert feito["gravadas"] == 2
    l1 = await _linha(db, "309001")
    # o updated_at anda: a câmera busca o pedido de novo
    assert l1.rastreio_impresso == _RASTREIO and l1.updated_at >= antes
    assert (await _linha(db, "309050")).rastreio_impresso == _GC
    assert (await _linha(db, "309030")).rastreio_impresso is None
    assert (await _linha(db, "309040")).rastreio_impresso is None
    # retomável: rodar de novo não acha mais nada; --todas pega a da Shopee; --dias 60 a antiga
    assert (await backfill.preencher(db, gravar=True))["etiquetas_lidas"] == 0
    assert (await backfill.preencher(db, gravar=True, todas=True))["gravadas"] == 1
    assert (await backfill.preencher(db, gravar=True, dias=60))["gravadas"] == 1


def test_backfill_argumentos():
    a = backfill._argumentos([])
    assert (a.gravar, a.dias, a.todas, a.lote) == (False, 7, False, 100)
    with pytest.raises(SystemExit):
        backfill._argumentos(["--dias", "0"])


# --- migration 0541 ------------------------------------------------------------------------

_MIGRATION = (
    Path(__file__).resolve().parent.parent
    / "alembic"
    / "versions"
    / "0541_etiqueta_rastreio_impresso.py"
)


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0541", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _colunas(db: AsyncSession, schema: str) -> list[tuple]:
    return [
        tuple(r)
        for r in (
            await db.execute(
                text(
                    "SELECT column_name, udt_name, is_nullable, column_default "
                    "FROM information_schema.columns WHERE table_schema = :s "
                    "AND table_name = 'nf_etiqueta_arquivo' AND column_name = 'rastreio_impresso'"
                ),
                {"s": schema},
            )
        ).all()
    ]


@pytest.mark.asyncio
async def test_0541_cria_a_coluna_igual_ao_model_e_desce(db: AsyncSession):
    mod = _carregar()
    assert mod.revision == "0541_etiqueta_rastreio_impresso"
    assert mod.down_revision == "0540_produto_cadastros_nome_por_tipo"

    modelo = Base.metadata.schema
    rascunho = f"{modelo}_m0541"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    # a tabela como era antes da 0541 (só o que importa aqui)
    await db.execute(
        text(f'CREATE TABLE "{rascunho}".nf_etiqueta_arquivo (pedido_bling text PRIMARY KEY)')
    )
    await db.commit()

    def _rodar(conn, passo: str) -> None:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mod, passo)()

    mod.SCHEMA = rascunho
    try:
        conn = await db.connection()
        await conn.run_sync(_rodar, "upgrade")
        await db.commit()
        feitas = await _colunas(db, rascunho)
        assert feitas == [("rastreio_impresso", "text", "YES", None)]
        assert feitas == await _colunas(db, modelo)

        conn = await db.connection()
        await conn.run_sync(_rodar, "downgrade")
        await db.commit()
        assert await _colunas(db, rascunho) == []
    finally:
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()
