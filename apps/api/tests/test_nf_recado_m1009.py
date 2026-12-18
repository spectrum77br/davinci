"""M-1009 (Prévia 177, Fase 1, item 5): o recado da nota ("Sem estoque — saldo negativo: …",
"restrição") gravado no DaVinci, em nf_faturamento.recado e recado_em.

- gravar_recado não mexe no updated_at nem nos status: o recuperador ("processando"), a "nota em
  emissão" e a marca velha do Atendimento ("sem_estoque") leem a mesma hora de antes.
- a linha nova nasce sem status (o pedido segue candidato).
- o painel do Faturamento NF só traz o recado com a troca ligada (BLING_API_BASE); desligada, a
  linha é a de antes, com as mesmas chaves.
- a migração 0688 (nasceu 0686; vem depois da 0687 da Manutenção, que já está na produção) sobe
  e desce sem tocar nas linhas, e o alembic fica com uma cabeça só.
Os testes do sweep e do botão (recusa e aceite do 83955, restrições, chave desligada e falha do
recado) estão em test_nf_auto_enfileirar.py e test_nf_command.py.
"""

from __future__ import annotations

import importlib.util
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from httpx import AsyncClient
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import (
    BlingOrder,
    NfFaturador,
    NfFaturamento,
    StoreInfo,
    User,
    UserRole,
    UserStatus,
)
from app.models.base import Base
from app.services import nf_auto_enfileirar

RAIZ_API = Path(__file__).parents[1]
ARQUIVO_0688 = RAIZ_API / "alembic/versions/0688_nf_faturamento_recado.py"
ANTES = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def admin(db: AsyncSession) -> User:
    email = f"m1009-{uuid.uuid4().hex[:6]}@davinci-test.com"
    u = User(open_id=f"email:{email}", email=email, role=UserRole.ADMIN, status=UserStatus.ACTIVE)
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


async def _linha(db: AsyncSession, numero: str, **campos) -> None:
    db.add(NfFaturamento(pedido_bling=numero, **campos))
    await db.commit()
    # A hora da marca de antes, como o sweep deixou.
    await db.execute(
        update(NfFaturamento)
        .where(NfFaturamento.pedido_bling == numero)
        .values(updated_at=ANTES, created_at=ANTES)
    )
    await db.commit()


async def _ler(db: AsyncSession, numero: str) -> NfFaturamento | None:
    db.expire_all()
    return (
        await db.execute(select(NfFaturamento).where(NfFaturamento.pedido_bling == numero))
    ).scalar_one_or_none()


@pytest.mark.asyncio
async def test_gravar_recado_nao_mexe_no_updated_at_nem_nos_status(db: AsyncSession):
    await _linha(db, "900001", status_faturamento="processando")
    await _linha(
        db, "900002", status_faturamento="sem_estoque",
        erro_faturamento="Aguardando Cancelamento — saldo negativo: x1",
        status_etiqueta="ok",
    )
    await nf_auto_enfileirar.gravar_recado(
        db,
        {
            "900001": "Sem estoque — saldo negativo: x1",
            "900002": "Sem estoque — saldo negativo: x1",
            "900003": "restrição",
        },
    )
    await db.commit()

    proc = await _ler(db, "900001")
    assert proc.status_faturamento == "processando" and proc.updated_at == ANTES
    assert proc.recado == "Sem estoque — saldo negativo: x1" and proc.recado_em > ANTES
    marca = await _ler(db, "900002")
    primeiro = marca.recado_em
    assert marca.updated_at == ANTES and marca.created_at == ANTES
    assert (marca.status_faturamento, marca.erro_faturamento, marca.status_etiqueta) == (
        "sem_estoque", "Aguardando Cancelamento — saldo negativo: x1", "ok",
    )
    nova = await _ler(db, "900003")
    assert nova.recado == "restrição"
    assert (nova.status_faturamento, nova.erro_faturamento) == (None, None)
    assert (nova.status_etiqueta, nova.status_impressao) == (None, None)

    # O recado seguinte troca o de antes (o último é o que vale), ainda sem tocar no updated_at.
    await nf_auto_enfileirar.gravar_recado(db, {"900002": "restrição"})
    await db.commit()
    marca = await _ler(db, "900002")
    assert marca.recado == "restrição" and marca.recado_em >= primeiro
    assert marca.updated_at == ANTES
    await nf_auto_enfileirar.gravar_recado(db, {})  # nada a gravar: nem consulta


@pytest.mark.asyncio
async def test_recuperador_e_nota_em_emissao_leem_a_mesma_hora(db: AsyncSession):
    """O "processando" de 20 min atrás segue sendo "nota em emissão" pela mesma hora."""
    from app.services import pedido_situacao_manual

    recente = datetime.now(UTC) - timedelta(minutes=20)
    db.add(NfFaturamento(pedido_bling="900010", status_faturamento="processando"))
    await db.commit()
    await db.execute(
        update(NfFaturamento)
        .where(NfFaturamento.pedido_bling == "900010")
        .values(updated_at=recente)
    )
    await db.commit()
    antes = await pedido_situacao_manual._nota_em_emissao(db, "900010")
    await nf_auto_enfileirar.gravar_recado(db, {"900010": "restrição"})
    await db.commit()
    assert await pedido_situacao_manual._nota_em_emissao(db, "900010") == antes
    assert (await _ler(db, "900010")).updated_at == recente


@pytest.mark.asyncio
async def test_escrever_observacoes_grava_o_recado_antes_do_bling(db: AsyncSession, monkeypatch):
    """O recado vai ao DaVinci mesmo sem cliente do Bling (antes da linha que desiste)."""
    from app.services import nf_emissao_gerar

    async def _sem_bling(_s):
        return None

    monkeypatch.setattr(nf_emissao_gerar, "_bling_client_opt", _sem_bling)
    await nf_auto_enfileirar.escrever_observacoes(
        db, {"900020": "restrição"}, evento="nf_restricao_observacao"
    )
    await db.commit()
    assert (await _ler(db, "900020")).recado == "restrição"


@pytest.mark.asyncio
async def test_linha_presa_o_recado_desiste_em_2s_e_a_session_segue(db: AsyncSession, monkeypatch):
    """Outra transação segura a linha do pedido (o botão manual, o Enfileirar): o recado espera
    no máximo 2 s, desiste só com log e o resto (Bling, 83955) segue; o limite de espera da
    transação volta ao de antes."""
    import time

    from structlog.testing import capture_logs

    from app.services import nf_emissao_gerar
    from tests import conftest

    async def _sem_bling(_s):
        return None

    monkeypatch.setattr(nf_emissao_gerar, "_bling_client_opt", _sem_bling)
    await _linha(db, "900030", status_faturamento="processando")
    antes = await db.scalar(text("SELECT current_setting('lock_timeout')"))
    async with conftest._test_session() as outra:
        await outra.execute(
            select(NfFaturamento).where(NfFaturamento.pedido_bling == "900030").with_for_update()
        )
        inicio = time.monotonic()
        with capture_logs() as logs:
            await nf_auto_enfileirar.escrever_observacoes(
                db, {"900030": "restrição"}, evento="nf_restricao_observacao"
            )
        demorou = time.monotonic() - inicio
        await outra.rollback()
    assert 1.5 < demorou < 4, demorou
    assert [e["event"] for e in logs] == [
        "nf_restricao_observacao_recado_falhou",
        "nf_restricao_observacao_sem_bling",
    ]
    assert await db.scalar(text("SELECT current_setting('lock_timeout')")) == antes
    await db.commit()
    linha = await _ler(db, "900030")
    assert (linha.recado, linha.status_faturamento) == (None, "processando")
    assert linha.updated_at == ANTES
    # Sem a linha presa, grava e o limite também volta ao de antes.
    await nf_auto_enfileirar.escrever_observacoes(
        db, {"900030": "restrição"}, evento="nf_restricao_observacao"
    )
    assert await db.scalar(text("SELECT current_setting('lock_timeout')")) == antes
    await db.commit()
    assert (await _ler(db, "900030")).recado == "restrição"


# ─────────────────────────────────────────────── o painel do Faturamento NF


async def _painel(db: AsyncSession, admin: User) -> None:
    fat = NfFaturador(nome="bling m1009", modo="bling")
    db.add(fat)
    await db.flush()
    db.add(StoreInfo(user_id=admin.id, platform="shopee", account_name="kfa",
                     bling_store_id="910001", nf_faturador_id=fat.id))
    for numero in ("910010", "910011"):
        db.add(BlingOrder(bling_id=int(numero), numero=numero, loja="910001", situacao="6",
                          data=datetime.now(UTC) - timedelta(days=1), item_index=0,
                          item_codigo="b1", item_quantidade=1, itemvalor=10))
    await db.commit()
    await nf_auto_enfileirar.gravar_recado(db, {"910010": "Sem estoque — saldo negativo: b1"})
    await db.commit()


@pytest.mark.asyncio
async def test_painel_sem_a_troca_nao_traz_o_recado_e_a_linha_e_a_de_antes(
    db: AsyncSession, client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    from tests.test_nf_faturamento_m807 import CHAVES_DE_ANTES

    auth_as(admin)
    await _painel(db, admin)
    assert not get_settings().bling_api_base
    r = await client.get("/api/nf-cadastro/faturamento")
    assert r.status_code == 200, r.text
    linhas = {x["pedido_bling"]: x for x in r.json()}
    assert set(linhas) == {"910010", "910011"}
    for linha in linhas.values():
        assert set(linha) == CHAVES_DE_ANTES, "o JSON fica igual ao de hoje"
    # O selo e a dica: o pedido com recado e sem status segue "pendente" sem texto.
    assert linhas["910010"]["status_faturamento"] == "pendente"
    assert linhas["910010"]["erro_faturamento"] is None
    hoje = (datetime.now(UTC) - timedelta(days=1)).date().isoformat()
    r = await client.get(
        "/api/nf-cadastro/faturamento", params={"por": "compra", "de": hoje, "ate": hoje}
    )
    assert r.status_code == 200 and all("recado" not in x for x in r.json())


@pytest.mark.asyncio
async def test_painel_com_a_troca_traz_o_recado(
    db: AsyncSession, client: AsyncClient, admin: User,
    auth_as: Callable[[User | None], None], monkeypatch: pytest.MonkeyPatch,
):
    auth_as(admin)
    await _painel(db, admin)
    monkeypatch.setattr(get_settings(), "bling_api_base", "http://erp:8765/api/erp-local/bling/v3")
    r = await client.get("/api/nf-cadastro/faturamento")
    assert r.status_code == 200, r.text
    linhas = {x["pedido_bling"]: x for x in r.json()}
    assert linhas["910010"]["recado"] == "Sem estoque — saldo negativo: b1"
    assert linhas["910011"]["recado"] is None
    assert linhas["910010"]["status_faturamento"] == "pendente"


# ─────────────────────────────────────────────── a migração 0688


def _carregar(arquivo: Path, nome: str):
    spec = importlib.util.spec_from_file_location(nome, arquivo)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _rodar(db, mod, passo: str) -> None:
    def rodar(conexao):
        with Operations.context(MigrationContext.configure(conexao)):
            getattr(mod, passo)()

    await (await db.connection()).run_sync(rodar)
    await db.commit()


def test_migration_0688_vem_depois_da_0687_e_fica_uma_cabeca_so():
    """A 0687 (Pedidos › Manutenção, M-1015) já está no banco da produção: a do recado vem depois
    dela. Se ficasse em cima da 0682 (como nasceu, 0686), seriam duas cabeças e o publicar_frente
    parava; e pendurar a 0687 nela faria o banco, já na 0687, dar a 0686 como feita sem as
    colunas. 18/12/2026: a produção já está na 0697 (fila M-1033..M-1092); a cadeia da Prévia 177
    vem depois dela (0697 → 0683 → 0684 → 0685 → 0688), e a 0688 era a cabeça. Depois veio a 0699
    (Categoria financeira, M-1093) em cima dela: a 0688 segue na corrente única, abaixo da
    cabeça."""
    mod = _carregar(ARQUIVO_0688, "m0688")
    assert (mod.revision, mod.down_revision) == (
        "0688_nf_faturamento_recado",
        "0685_pedido_nota_linha",
    )
    cfg = Config(str(RAIZ_API / "alembic.ini"))
    cfg.set_main_option("script_location", str(RAIZ_API / "alembic"))
    roteiro = ScriptDirectory.from_config(cfg)
    assert len(roteiro.get_heads()) == 1, roteiro.get_heads()
    caminho = [r.revision for r in roteiro.iterate_revisions(roteiro.get_current_head(), "base")]
    assert "0688_nf_faturamento_recado" in caminho
    assert caminho.index("0688_nf_faturamento_recado") < caminho.index("0697_devolucao_sem_troca_sku")
    assert caminho.index("0697_devolucao_sem_troca_sku") < caminho.index("0687_pedidos_manutencao")
    assert not (RAIZ_API / "alembic/versions/0686_nf_faturamento_recado.py").exists()


@pytest.mark.asyncio
async def test_migration_0688_sobe_e_desce(db: AsyncSession):
    """A 0688 cria as 2 colunas (iguais ao model); a linha de antes fica NULL nas duas; o downgrade
    tira só elas (a marca continua) e o upgrade as põe de volta."""
    mod = _carregar(ARQUIVO_0688, "m0688")
    mod.SCHEMA = Base.metadata.schema
    await _linha(db, "920001", status_faturamento="sem_estoque", erro_faturamento="x")
    colunas = text(
        "SELECT column_name, data_type, is_nullable, column_default"
        " FROM information_schema.columns WHERE table_schema = :s"
        " AND table_name = 'nf_faturamento' AND column_name = ANY(:c) ORDER BY column_name"
    )
    args = {"s": Base.metadata.schema, "c": ["recado", "recado_em"]}
    do_model = (await db.execute(colunas, args)).all()
    assert do_model == [
        ("recado", "text", "YES", None),
        ("recado_em", "timestamp with time zone", "YES", None),
    ]
    tabela = f'"{Base.metadata.schema}".nf_faturamento'
    await _rodar(db, mod, "downgrade")
    try:
        assert (await db.execute(colunas, args)).all() == []
        fica = await db.scalar(
            text(f"SELECT status_faturamento FROM {tabela} WHERE pedido_bling = '920001'")  # noqa: S608
        )
        assert fica == "sem_estoque"
    finally:
        await _rodar(db, mod, "upgrade")
    assert (await db.execute(colunas, args)).all() == do_model
    sql = f"SELECT recado, recado_em, updated_at FROM {tabela} WHERE pedido_bling = '920001'"  # noqa: S608
    assert tuple((await db.execute(text(sql))).one()) == (None, None, ANTES)
