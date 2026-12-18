"""15/12/2026: o reembolso lançado por Pedidos › Reembolsos (tabela `reembolsos`, origem "tela")
desconta da Conciliação, do `bling_orders.reembolso` e da tela Margem — sem contar em dobro o que é
cópia da tabela antiga, o custo da Manutenção, o que a plataforma paga pelo extrato e a linha antiga
que foi excluída e lançada de novo (o caso real do pedido 309978)."""

# Identificadores SQL fixos do teste (o schema); valores são parametrizados.
# ruff: noqa: S608

from __future__ import annotations

import asyncio
import importlib.util
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import func, select, text

from app import db as app_db
from app.config import get_settings
from app.models import (
    BlingOrder,
    Company,
    ConciliacaoLoja,
    ConciliacaoMovimento,
    ConciliacaoPedido,
    Integration,
    Refund,
    Store,
    StoreInfo,
    UserRole,
)
from app.models.enums import IntegrationPlatform, Marketplace
from app.models.reembolso import Reembolso
from app.security.cipher import encrypt_json
from app.services import erp_acesso, verificar_margem
from app.services import reembolsos as regras
from app.services.conciliacao_calculo import recalcular_loja
from app.services.reembolso_sync import (
    muda_a_conta,
    reembolsos_que_contam,
    sync_reembolso_for_pedido,
)

ROTA = "/api/pedidos-venda/reembolsos"
AGORA = datetime(2026, 12, 15, 12, tzinfo=UTC)
LOJA_BLING = "204000077"
_MIGRATION = (
    Path(__file__).resolve().parent.parent / "alembic/versions/0657_reembolso_novo_na_margem.py"
)

# pedido → o que SAI dele (o "reembolso" da Conciliação: positivo = saiu), pelas linhas de `casos`.
ESPERADO = {
    "400001": "50.00",  # só a tela nova
    "400002": "20.00",  # só a antiga, com a cópia migrada na nova
    "400003": "91.20",  # a antiga excluída na tela nova e lançada de novo
    "400004": "0.00",  # a antiga excluída, sem lançar de novo
    "400005": "30.00",  # o custo da Manutenção: na antiga e na linha do lançamento
    "400006": "0.00",  # a receber da plataforma e o chamado: vêm pelo extrato
    "400007": "12.00",  # só o frete/prejuízo da antiga não desconta; o Cliente do Atendimento sim
    "400008": "70.00",  # a antiga viva MAIS uma nova: são dois reembolsos
    "400009": "0.00",  # a da tela marcada como excluída
}
# O que vai para bling_orders.reembolso (com o sinal das tabelas): das antigas, só as conferidas.
NO_PEDIDO = {
    "400001": -50.0,
    "400002": -20.0,
    "400003": -91.2,
    "400004": 0.0,
    "400005": 0.0,
    "400006": 0.0,
    "400007": 0.0,
    "400008": -30.0,
    "400009": 0.0,
}


def _antiga(db, numero, reembolso=None, prejuizo=None, *, conferido=False, excluida=False, **kw):
    """Uma linha da tabela antiga e as cópias dela na nova, como `espelhar_antigos` grava."""
    r = Refund(
        id=uuid.uuid4(),
        pedido_bling=numero,
        conta="Jlas",
        reembolso=reembolso,
        prejuizo=prejuizo,
        conferido=conferido,
        tipo=kw.pop("tipo", "Cliente"),
    )
    db.add(r)
    for parte in regras.partes_do_antigo(prejuizo, reembolso):
        db.add(
            Reembolso(
                pedido_interno=numero,
                valor=parte.valor,
                origem=kw.get("origem", "migrado"),
                origem_ref=regras.ref_do_antigo(r.id, parte.nome),
                excluido_em=AGORA if excluida else None,
            )
        )
    return r


def _nova(db, numero, valor, origem="tela", **kw):
    db.add(Reembolso(pedido_interno=numero, valor=Decimal(valor), origem=origem, **kw))


@pytest.fixture
async def casos(db, make_user):
    """Nove pedidos da Shopee, todos recebidos (200,00 com custo de 100,00): sem reembolso, sobram
    100,00 em cada."""
    dono = await make_user()
    integ = Integration(
        user_id=dono.id,
        platform=IntegrationPlatform.SHOPEE,
        name="Jlas",
        status="active",
        credentials=encrypt_json({}),
    )
    db.add(integ)
    await db.flush()
    db.add(
        StoreInfo(
            user_id=dono.id, platform="shopee", account_name="Jlas", bling_store_id=LOJA_BLING
        )
    )
    # M-1107: a conta do reembolso leva a empresa da loja do pedido (pelo nº da loja no Bling).
    empresa = Company(razao_social="EMPRESA EXEMPLO M1107 LTDA", apelido="exemplo-m1107")
    db.add(empresa)
    await db.flush()
    db.add(
        Store(
            company_id=empresa.id,
            marketplace=Marketplace.SHOPEE,
            bling_store_id=int(LOJA_BLING),
        )
    )
    loja = ConciliacaoLoja(
        integration_id=integ.id,
        platform=IntegrationPlatform.SHOPEE,
        conta="Jlas",
        inicio=date(2026, 12, 1),
    )
    db.add(loja)
    for i, numero in enumerate(sorted(ESPERADO)):
        db.add(
            BlingOrder(
                bling_id=9000 + i,
                numero=numero,
                numeroloja=f"2612{numero}XYZ",
                data=datetime(2026, 12, 2, 12, tzinfo=UTC),
                total=Decimal("200"),
                totalprodutos=Decimal("200"),
                situacao="Atendido",
                loja=LOJA_BLING,
                item_index=0,
                preco_custo=100.0,
                item_quantidade=1,
                item_codigo="i222.sa",
            )
        )
        db.add(
            ConciliacaoMovimento(
                integration_id=integ.id,
                platform=IntegrationPlatform.SHOPEE,
                origem="shopee_carteira",
                id_externo=f"renda-{numero}",
                data=datetime(2026, 12, 10, 12, tzinfo=UTC),
                tipo="liberacao",
                credito=Decimal("200"),
                pedido_marketplace=f"2612{numero}XYZ",
            )
        )
    _nova(db, "400001", "-50")
    _antiga(db, "400002", -20.0, conferido=True)
    _antiga(db, "400003", -91.2, excluida=True)
    _nova(db, "400003", "-91.20")
    _antiga(db, "400004", -91.2, conferido=True, excluida=True)
    _antiga(db, "400005", -30.0, 30.0, tipo="Manutenção")
    _nova(db, "400005", "-30", "manutencao", lancamento_id=uuid.uuid4(), origem_ref="devolucao:x")
    _nova(db, "400006", "65")
    _nova(db, "400006", "65", "chamado", origem_ref="chamado:x:y")
    _antiga(db, "400007", None, 47.5, tipo="Logistica", origem="automatico")
    _antiga(db, "400007", -12.0, origem="automatico")
    _antiga(db, "400008", -40.0)
    _nova(db, "400008", "-30")
    _nova(db, "400009", "-15", excluido_em=AGORA)
    await db.commit()
    return loja


async def test_a_conciliacao_desconta_cada_reembolso_uma_vez(db, casos):
    await recalcular_loja(db, casos, agora=AGORA)
    await db.commit()
    pedidos = {p.pedido_bling: p for p in (await db.execute(select(ConciliacaoPedido))).scalars()}
    assert {n: str(p.reembolso) for n, p in pedidos.items()} == ESPERADO
    assert {n: p.recebido for n, p in pedidos.items()} == dict.fromkeys(ESPERADO, Decimal("200"))
    assert {n: p.sobrou for n, p in pedidos.items()} == {
        n: Decimal("100") - Decimal(v) for n, v in ESPERADO.items()
    }
    assert pedidos["400001"].margem == Decimal("0.5")


async def test_o_pedido_guarda_a_soma_e_a_antiga_so_conta_conferida(db, casos):
    for numero in NO_PEDIDO:
        await sync_reembolso_for_pedido(db, numero)
    await db.commit()
    gravado = dict((await db.execute(select(BlingOrder.numero, BlingOrder.reembolso))).all())
    assert gravado == pytest.approx(NO_PEDIDO)


async def test_o_que_muda_a_conta(db, casos):
    linhas = (await db.execute(select(Reembolso))).scalars().all()
    mudam = sorted((r.pedido_interno, r.origem, float(r.valor)) for r in linhas if muda_a_conta(r))
    assert mudam == [
        ("400001", "tela", -50.0),
        ("400002", "migrado", -20.0),
        ("400003", "migrado", -91.2),
        ("400003", "tela", -91.2),
        ("400004", "migrado", -91.2),
        ("400005", "migrado", -30.0),
        ("400007", "automatico", -12.0),
        ("400008", "migrado", -40.0),
        ("400008", "tela", -30.0),
        ("400009", "tela", -15.0),
    ]


# ------------------------------------------------------------------ a tela


@pytest.fixture
async def relidos(monkeypatch, make_user, auth_as):
    """Administrador no ERP; devolve os pedidos que a tela Margem releu."""
    u = await make_user(role=UserRole.ADMIN, email="harry@davinci-test.com")
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({u.email}))
    auth_as(u)
    numeros: list[str] = []

    async def _reler(_session, *, pedido_bling):
        numeros.append(pedido_bling)

    monkeypatch.setattr(verificar_margem, "refresh_silent", _reler)

    async def _reler_um(_session, pedido_bling):
        numeros.append(pedido_bling)
        return 1

    monkeypatch.setattr(verificar_margem, "refresh_for_pedido", _reler_um)
    return numeros


async def _no_pedido(db, numero) -> float:
    return await db.scalar(
        select(func.max(BlingOrder.reembolso))
        .where(BlingOrder.numero == numero)
        .execution_options(populate_existing=True)
    )


async def test_incluir_e_estornar_mudam_o_pedido_na_hora(client, db, casos, relidos):
    corpo = {"pedido": "2612400004XYZ", "situacao_id": None, "valor": "-80,00"}
    r = await client.post(ROTA, json=corpo)
    assert r.status_code == 201, r.text
    assert (await _no_pedido(db, "400004"), relidos) == (-80.0, ["400004"])
    # A receber da plataforma: entra na lista, mas não mexe na conta do pedido.
    positivo = await client.post(ROTA, json={**corpo, "valor": "25,00"})
    assert positivo.status_code == 201
    assert (await _no_pedido(db, "400004"), relidos) == (-80.0, ["400004"])
    # O Estornar da janela devolve o pedido ao que era.
    assert (await client.delete(f"{ROTA}/{r.json()['id']}")).status_code == 204
    assert (await _no_pedido(db, "400004"), relidos) == (0.0, ["400004", "400004"])


async def test_dois_ao_mesmo_tempo_somam_os_dois(db, casos):
    """O segundo espera o primeiro gravar e soma com ele (antes ficava só o último)."""
    async with app_db.SessionLocal() as a, app_db.SessionLocal() as b:
        _nova(a, "400004", "-50.00")
        await a.flush()
        await sync_reembolso_for_pedido(a, "400004")
        _nova(b, "400004", "-30.00")
        await b.flush()
        segundo = asyncio.create_task(sync_reembolso_for_pedido(b, "400004"))
        await asyncio.sleep(0.3)
        assert not segundo.done(), "espera o primeiro"
        await a.commit()
        await segundo
        await b.commit()
    assert await _no_pedido(db, "400004") == -80.0


async def test_com_a_conta_desconta_e_o_envio_repetido_nao_rele(client, db, casos, relidos):
    corpo = {
        "pedido": "2612400004XYZ",
        "situacao_id": None,
        "valor": "-80,00",
        "observacoes": "Devolveu a peça",
        "conta": {
            "vencimento": regras.hoje().isoformat(),
            "fornecedor_novo": "Cliente Exemplo",
            "pagamento": {
                "tipo_pessoa": "PF",
                "documento": "529.982.247-25",
                "forma_pagamento": "pix",
                "chave_pix": "cliente@exemplo.com",
            },
        },
    }
    envio = {"Idempotency-Key": str(uuid.uuid4())}
    for _ in range(2):
        r = await client.post(ROTA, json=corpo, headers=envio)
        assert r.status_code == 201, r.text
    assert (await _no_pedido(db, "400004"), relidos) == (-80.0, ["400004"])
    # Estornar só a CONTA não apaga o reembolso: ele segue descontando, à espera de outra conta.
    assert (await client.delete(f"{ROTA}/{r.json()['id']}/conta")).status_code == 200
    contam = reembolsos_que_contam(["400004"]).subquery()
    assert await db.scalar(select(func.sum(contam.c.valor))) == Decimal("-80.00")


async def test_a_lixeira_tira_o_desconto_da_linha_antiga(client, db, casos, relidos):
    """O caminho do 309978: excluir a antiga na tela nova e lançar de novo, com uma conta só."""
    await sync_reembolso_for_pedido(db, "400002")
    frete, antiga = (
        (
            await db.execute(
                select(Reembolso.id)
                .where(Reembolso.origem_ref.is_not(None))
                .where(
                    (Reembolso.pedido_interno == "400002")
                    | Reembolso.origem_ref.like("%:prejuizo")
                    & (Reembolso.pedido_interno == "400007")
                )
                .order_by(Reembolso.pedido_interno.desc())
            )
        )
        .scalars()
        .all()
    )
    await db.commit()
    assert await _no_pedido(db, "400002") == -20.0
    # A antiga finalizada não sai pela lixeira; esta é a antiga ainda em aberto.
    lote = await client.post(f"{ROTA}/excluir-varios", json={"ids": [str(antiga), str(frete)]})
    assert sorted(lote.json()["excluidos"]) == sorted([str(antiga), str(frete)])
    assert (await _no_pedido(db, "400002"), relidos) == (0.0, ["400002"])  # o frete não descontava
    corpo = {"pedido": "400002", "situacao_id": None, "valor": "-20,00"}
    assert (await client.post(ROTA, json=corpo)).status_code == 201
    assert await _no_pedido(db, "400002") == -20.0
    await recalcular_loja(db, casos, agora=AGORA)
    reembolso = select(ConciliacaoPedido.reembolso).where(
        ConciliacaoPedido.pedido_bling == "400002"
    )
    assert await db.scalar(reembolso) == Decimal("20.00")


# ------------------------------------------------------------------ a tela Margem (migration 0657)


def _migration():
    spec = importlib.util.spec_from_file_location("migration_0657", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.SCHEMA = get_settings().database_schema
    return mod


async def test_a_margem_soma_os_mesmos_reembolsos(db, casos):
    """O trecho da soma igual ao das views de produção, num esqueleto delas: depois da 0657,
    `ajustes` é a regra do Python, pedido a pedido; o prejuízo não muda; desfazer volta o texto."""
    mod = _migration()
    esquema = f'"{mod.SCHEMA}"'
    corpo = f"""
        SELECT j.numero AS pedido_bling, ra.prejuizo_total,
               COALESCE(ra.reembolso_total, 0::numeric) * j.item_proportion AS ajustes
          FROM (SELECT b.numero AS pedido_bling, b.numero, 1::numeric AS item_proportion, b.bling_id
                  FROM {esquema}.bling_orders b) j
          LEFT JOIN LATERAL (
                SELECT COALESCE(sum(r.prejuizo), 0::double precision)::numeric AS prejuizo_total,
                       COALESCE(sum(r.reembolso), 0::double precision)::numeric AS reembolso_total
                  FROM {esquema}.refunds r
                 WHERE r.pedido_bling = j.pedido_bling) ra ON true"""

    async def definicoes() -> list[str]:
        linhas = [
            await db.scalar(text(f"SELECT pg_get_viewdef('{esquema}.{v}'::regclass, true)"))
            for v in mod.VIEWS
        ]
        f = text(f"SELECT pg_get_functiondef('{esquema}.{mod.FUNCOES[0]}'::regproc)")
        return [*linhas, await db.scalar(f)]

    async def rodar(funcao) -> None:
        def _rodar(conn):
            with Operations.context(MigrationContext.configure(conn)):
                funcao()

        await (await db.connection()).run_sync(_rodar)

    async def ajustes(de: str) -> dict[str, Decimal]:
        return dict((await db.execute(text(f"SELECT pedido_bling, ajustes FROM {de}"))).all())

    for view in mod.VIEWS:
        await db.execute(text(f"CREATE VIEW {esquema}.{view} AS {corpo}"))
    await db.execute(
        text(
            f"CREATE FUNCTION {esquema}.{mod.FUNCOES[0]}(p_bling_id bigint)"
            f" RETURNS SETOF {esquema}.{mod.VIEWS[1]} LANGUAGE sql STABLE"
            f" AS $f$ {corpo} WHERE j.bling_id = p_bling_id $f$"
        )
    )
    antes = await definicoes()
    assert (await ajustes(f"{esquema}.{mod.VIEWS[0]}"))["400001"] == 0  # o defeito

    await rodar(mod.upgrade)
    contam = reembolsos_que_contam(list(ESPERADO)).subquery()
    pelo_python = {n: Decimal("0") for n in ESPERADO} | dict(
        (
            await db.execute(
                select(contam.c.pedido, func.sum(contam.c.valor)).group_by(contam.c.pedido)
            )
        ).all()
    )
    assert pelo_python == {n: -Decimal(v) for n, v in ESPERADO.items()}
    for view in mod.VIEWS:
        assert await ajustes(f"{esquema}.{view}") == pelo_python
    um = f"{esquema}.{mod.FUNCOES[0]}(9000)"
    assert await ajustes(um) == {"400001": Decimal("-50")}
    prejuizo = text(
        f"SELECT prejuizo_total FROM {esquema}.{mod.VIEWS[0]} WHERE pedido_bling = '400007'"
    )
    assert await db.scalar(prejuizo) == Decimal("47.5")

    await rodar(mod.downgrade)
    assert await definicoes() == antes
    assert await db.scalar(text(f"SELECT to_regclass('{esquema}.{mod.CONTAM}')")) is None
    await db.rollback()


def test_a_0657_para_se_o_texto_mudou():
    mod = _migration()
    with pytest.raises(RuntimeError, match="0 de 1"):
        mod._trocar("x", "SELECT 1", True)
    soma = "COALESCE(sum(r.reembolso), 0::double precision)::numeric AS reembolso_total"
    with pytest.raises(RuntimeError, match="2 de 1"):
        mod._trocar("x", f"{soma}, {soma}", True)


# ------------------------------------------------------------------ o acerto dos que já existiam


async def test_o_acerto_dos_que_ja_existiam(db, casos, relidos, capsys):
    from scripts import reembolsos_recalcular as acerto

    await acerto.main(gravar=False)
    assert "5 pedido(s) a acertar (simulação)" in capsys.readouterr().out
    assert (await _no_pedido(db, "400001"), relidos) == (0.0, [])
    await db.rollback()
    await acerto.main(gravar=True)
    alvo = ["400001", "400003", "400004", "400008", "400009"]
    assert relidos == alvo
    assert [await _no_pedido(db, n) for n in alvo] == pytest.approx([NO_PEDIDO[n] for n in alvo])
