"""Conferência — M-432 (04/12/2026): a Observação e o centro de custo de cada conta da lista.

  • em dia (lida na última rodada pronta, ou hoje) = null; sem Ads na coleta = "Sem conta de Ads";
  • fora do dia = "Atualizado em dd/mm/aaaa" (Brasília) ou "Nunca atualizado", com o motivo da
    última falha só se ela veio depois da última leitura; desmarcada sem falha = "conta fora da
    conferência";
  • a leitura diária da Shopee vale como rodada; a carga do passado, não; o Resumo não muda;
  • a leitura diária sem rodada (robô do Mac) que falhou tira a conta do dia;
  • a observação que a pessoa escreve fica como está.
Só dados FALSOS.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import UUID

import pytest

from app.models import (
    ConferenciaShopeeColeta,
    ConferenciaShopeeConta,
    ConferenciaShopeeExecucao,
    UserRole,
)
from app.routers import marketing_conferencia as mc
from app.services.conferencia_shopee import periodos
from app.services.conferencia_shopee.contas_lidas import Situacao, situacao_das_contas
from app.services.conferencia_shopee.observacao import observacao_da_conta
from tests.test_conferencia_m423 import _loja
from tests.test_conferencia_shopee_fila import semear_contas

pytestmark = pytest.mark.asyncio

API = "/api/marketing/conferencia-shopee"
# Sexta 04/12/2026, 12:00 em Brasília; a última rodada foi na quarta, 02/12.
AGORA = datetime(2026, 12, 4, 15, tzinfo=UTC)
SEGUNDA = datetime(2026, 11, 30, 17, tzinfo=UTC)
QUARTA = datetime(2026, 12, 2, 17, tzinfo=UTC)
QUINTA = datetime(2026, 12, 3, 17, tzinfo=UTC)

VERIFICACAO = "a Shopee abriu uma tela de verificação no meio da coleta"
DESLOGADA = "loja deslogada e o perfil não tem usuário e senha preenchidos — entre manualmente"


@pytest.fixture(scope="module", autouse=True)
def _monta_router():
    from app.main import app

    if not any(getattr(r, "path", "").startswith(API) for r in app.routes):
        app.include_router(mc.router)


@pytest.fixture
async def admin(make_user, auth_as, monkeypatch):
    monkeypatch.setattr(mc, "_agora", lambda: AGORA)
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    return u


async def _contas(db, *nomes: str) -> dict[str, ConferenciaShopeeConta]:
    return await semear_contas(db, tuple((f"k-{n}", n, "celular", True, 0) for n in nomes))


async def _rodada(
    db, quando: datetime, coletas: dict, *, dias: tuple[str, str] | None = None, status="pronto"
) -> None:
    """Uma rodada com {conta: (status, erro[, dados])}; `dias` = leitura só destes dias."""
    ex = ConferenciaShopeeExecucao(
        plataforma=next(iter(coletas)).plataforma,
        tipo="parcial",
        origem="agenda",
        semanas=[dict(zip(("inicio", "fim"), dias, strict=True))]
        if dias
        else periodos.semanas("semanal", quando.date()),
        afiliados_ate=quando.date(),
        esperar_afiliados_ate=quando,
        corte=quando,
        prazo=quando,
        status=status,
        criado_em=quando,
    )
    db.add(ex)
    await db.flush()
    for conta, (situacao, erro, *dados) in coletas.items():
        db.add(
            ConferenciaShopeeColeta(
                execucao_id=ex.id,
                conta_id=conta.id,
                nome=conta.nome,
                grupo=conta.grupo,
                status=situacao,
                erro=erro,
                dados=dados[0] if dados else None,
                concluido_em=quando,
            )
        )
    await db.commit()


async def _lista(client, plataforma="shopee") -> dict[str, str | None]:
    """{conta: observação} como a tela recebe."""
    r = await client.get(f"{API}/contas?plataforma={plataforma}&sem_cadastro=true")
    assert r.status_code == 200, r.text
    return {c["nome"]: c["observacao_coleta"] for c in r.json()}


# ───────────────────────────────────────────────────────────── o texto


@pytest.mark.parametrize(
    ("falha", "erro", "motivo"),
    [
        ("deslogada", DESLOGADA, "conta deslogada no perfil"),
        # O robô diz "deslogada" de vários jeitos; até sem texto.
        ("deslogada", "a Shopee pediu código/verificação no login", "conta deslogada no perfil"),
        ("deslogada", None, "conta deslogada no perfil"),
        (
            "erro",
            "AdsPower não abriu o perfil: AdsPower: Profile does not exist (code -1)",
            "o perfil não existe no AdsPower",
        ),
        (
            "sem_automacao",
            "o perfil não aceita automação (núcleo Firefox?): Protocol error",
            "o perfil é Firefox e o robô não abre",
        ),
        ("bloqueada", VERIFICACAO, "a Shopee abriu uma tela de verificação"),
        ("bloqueada", "a Shopee recusou (HTTP 403)", "a Shopee recusou (HTTP 403)"),
        # O que faltou por dia só aparece quando não há outro motivo.
        ("erro", "a página não abriu · Por dia: 02/12, Ads: sem resposta", "a página não abriu"),
        ("erro", "Por dia: 02/12, Ads: sem resposta", "02/12, Ads: sem resposta"),
        ("erro", "x" * 81, "x" * 80),
        ("erro", "a loja do Bling não tem pedido", "erro na leitura"),
        ("erro", "pedido a fulano@exemplo.com", "erro na leitura"),
        ("erro", "item 123456 recusado", "erro na leitura"),
        # Passou das 80 letras: o que ficou de fora também conta.
        ("erro", "x" * 80 + " 123456", "erro na leitura"),
        ("erro", "item 12345 recusado", "item 12345 recusado"),
        ("erro", None, None),
    ],
)
async def test_motivo(falha, erro, motivo):
    esperado = f"Nunca atualizado — {motivo}" if motivo else "Nunca atualizado"
    assert observacao_da_conta(Situacao(falha=falha, motivo=erro), True) == esperado
    # Falha nova vale mais que a caixinha desmarcada.
    assert observacao_da_conta(Situacao(falha=falha, motivo=erro), False) == esperado


# ───────────────────────────────────────────────────────────── a lista


async def test_em_dia_fora_do_dia_e_nunca(client, db, admin):
    c = await _contas(db, "Aguiar", "Vita", "Fiore", "Kia", "Eron", "Luno", "Nova")
    # 23:30 de 29/11 em Brasília: em UTC já é dia 30.
    await _rodada(db, datetime(2026, 11, 30, 2, 30, tzinfo=UTC), {c["Fiore"]: ("ok", None)})
    await _rodada(
        db,
        SEGUNDA,
        {
            # Falha antes da leitura não é motivo.
            c["Aguiar"]: ("deslogada", DESLOGADA),
            c["Kia"]: ("ok", None),
            c["Eron"]: ("erro", "outra coisa"),
        },
    )
    await _rodada(
        db,
        QUARTA,
        {
            c["Aguiar"]: ("ok", None),
            c["Vita"]: ("parcial", "1 de 25 partes sem dados — ver avisos"),
            c["Fiore"]: ("deslogada", DESLOGADA),
            c["Eron"]: ("bloqueada", VERIFICACAO),
            c["Luno"]: ("erro", None),
        },
    )
    # Rodada cancelada não diz nada.
    await _rodada(db, QUINTA, {c["Aguiar"]: ("erro", "x")}, status="cancelado")
    assert await _lista(client) == {
        "Aguiar": None,
        "Vita": None,
        "Fiore": "Atualizado em 29/11/2026 — conta deslogada no perfil",
        "Kia": "Atualizado em 30/11/2026",
        "Eron": "Nunca atualizado — a Shopee abriu uma tela de verificação",
        "Luno": "Nunca atualizado",
        "Nova": "Nunca atualizado",
    }


async def test_leitura_diaria_da_shopee(client, db, admin):
    c = await _contas(db, "Aguiar", "Fiore", "Eron", "Vita")
    await _rodada(db, SEGUNDA, {c["Fiore"]: ("ok", None), c["Aguiar"]: ("ok", None)})
    await _rodada(
        db,
        QUARTA,
        {
            c["Aguiar"]: ("deslogada", DESLOGADA),
            c["Fiore"]: ("bloqueada", VERIFICACAO),
            c["Vita"]: ("ok", None),
        },
    )
    await _rodada(
        db,
        QUINTA,
        {
            c["Aguiar"]: ("ok", None),
            c["Fiore"]: ("deslogada", DESLOGADA),
            c["Eron"]: ("deslogada", DESLOGADA),
            c["Vita"]: ("deslogada", DESLOGADA),
        },
        dias=("2026-12-02", "2026-12-02"),
    )
    # A carga do passado não conta, nem quando dá certo.
    carga = {c["Eron"]: ("ok", None), c["Fiore"]: ("expirada", "não coletada até o prazo")}
    await _rodada(db, AGORA, carga, dias=("2026-08-01", "2026-12-03"))
    assert await _lista(client) == {
        "Aguiar": None,
        "Fiore": "Atualizado em 30/11/2026 — conta deslogada no perfil",
        "Eron": "Nunca atualizado — conta deslogada no perfil",
        "Vita": "Atualizado em 02/12/2026 — conta deslogada no perfil",
    }
    # O Resumo continua só com as rodadas.
    ids = {conta.id: nome for nome, conta in c.items()}
    do_resumo = await situacao_das_contas(db, "shopee", list(ids), date(2026, 12, 4))
    assert {ids[i]: (s.lida_em, s.em_dia, s.motivo) for i, s in do_resumo.items()} == {
        "Aguiar": (SEGUNDA, False, DESLOGADA),
        "Fiore": (SEGUNDA, False, VERIFICACAO),
        "Vita": (QUARTA, True, None),
    }


async def test_lida_hoje_e_em_dia(client, db, admin):
    c = await _contas(db, "Vita", "Kia")
    await _rodada(db, QUARTA, {c["Vita"]: ("deslogada", DESLOGADA), c["Kia"]: ("ok", None)})
    hoje = datetime(2026, 12, 4, 14, tzinfo=UTC)
    await _rodada(db, hoje, {c["Vita"]: ("ok", None)}, status="coletando")
    assert await _lista(client) == {"Vita": None, "Kia": None}


async def test_desmarcada_e_a_observacao_da_pessoa(client, db, admin):
    c = await _contas(db, "Vita", "Kia")
    r = await client.put(
        f"{API}/contas/{c['Vita'].id}", json={"ativo": False, "observacao": "perfil novo"}
    )
    # A tela troca a linha por esta: o texto vem junto.
    assert (r.json()["observacao"], r.json()["observacao_coleta"]) == (
        "perfil novo",
        "Nunca atualizado — conta fora da conferência",
    )
    await _rodada(db, SEGUNDA, {c["Vita"]: ("ok", None), c["Kia"]: ("ok", None)})
    assert await _lista(client) == {"Vita": None, "Kia": None}
    await _rodada(db, QUARTA, {c["Kia"]: ("ok", None)})
    assert await _lista(client) == {
        "Vita": "Atualizado em 30/11/2026 — conta fora da conferência",
        "Kia": None,
    }
    await db.refresh(c["Vita"])
    assert c["Vita"].observacao == "perfil novo"


async def test_centros_e_sem_conta_de_ads(client, db, admin):
    for nome in ("Atlas", "Fiore"):
        await _loja(db, admin, "ml", nome, "Eletro", "Celular", bling=nome)
    await _loja(db, admin, "ml", "Forpaper", "Mala", bling="3")
    r = (await client.get(f"{API}/contas?plataforma=ml")).json()
    assert {c["nome"]: c["centros_custo"] for c in r} == {
        "Atlas": ["Celular", "Eletro"],
        "Fiore": ["Celular", "Eletro"],
        "Forpaper": ["Mala"],
    }
    contas = {c["nome"]: await db.get(ConferenciaShopeeConta, UUID(c["id"])) for c in r}
    sem_ads = {"versao": 1, "sem_ads": True, "semanas": []}
    await _rodada(
        db,
        SEGUNDA,
        {contas["Atlas"]: ("ok", None, sem_ads), contas["Fiore"]: ("ok", None, sem_ads)},
    )
    com_ads = {**sem_ads, "sem_ads": False}
    await _rodada(
        db,
        QUARTA,
        {contas["Atlas"]: ("ok", None, sem_ads), contas["Forpaper"]: ("ok", None, com_ads)},
    )
    assert await _lista(client, "ml") == {
        "Atlas": "Sem conta de Ads",
        "Fiore": "Atualizado em 30/11/2026",
        "Forpaper": None,
    }


async def test_leitura_diaria_sem_rodada(client, db, admin):
    """A do robô do Mac (leituras.py), com as contas da foto 9."""
    for nome in ("Kia", "Nexus", "Poofy", "VR"):
        await _loja(db, admin, "amazon", nome, "Mala", bling=nome)
    r = (await client.get(f"{API}/contas?plataforma=amazon")).json()
    c = {x["nome"]: await db.get(ConferenciaShopeeConta, UUID(x["id"])) for x in r}

    def diaria(nome: str, quando: datetime, status: str, erro=None, **dados) -> None:
        dia = quando.date()
        db.add(
            ConferenciaShopeeColeta(
                leitura="diaria", conta_id=c[nome].id, nome=nome, grupo="mala", de=dia, ate=dia,
                status=status, erro=erro, concluido_em=quando, dados=dados,
            )
        )

    diaria("Poofy", datetime(2026, 11, 29, 11, tzinfo=UTC), "ok")
    sem_pedido = ("erro", "Vendas: a loja do Bling 1 não tem nenhum pedido")
    lidas = {c[nome]: ("ok", None) for nome in ("Kia", "Poofy", "VR")}
    await _rodada(db, QUARTA, {**lidas, c["Nexus"]: sem_pedido})
    diaria("Kia", QUINTA, "ok")
    diaria("VR", QUINTA, "ok", sem_ads=True)
    # A falha mais nova é o motivo, seja da rodada, seja da leitura.
    for nome in ("Nexus", "Poofy"):
        diaria(nome, QUINTA, "deslogada", "faça o login no perfil")
    await db.commit()
    assert await _lista(client, "amazon") == {
        "Kia": None,
        "Nexus": "Nunca atualizado — conta deslogada no perfil",
        "Poofy": "Atualizado em 29/11/2026 — conta deslogada no perfil",
        "VR": "Sem conta de Ads",
    }


async def test_conta_sem_cadastro_e_tiktok(client, db, admin, make_user, auth_as):
    await _loja(db, admin, "amazon", "Atlas", "Celular", cadastro=False)
    await _loja(db, admin, "tiktok", "Mini", "Celular", "Eletro", bling="31", cadastro=False)
    assert await _lista(client, "amazon") == {
        "Atlas": "Nunca atualizado — conta fora da conferência"
    }
    (mini,) = (await client.get(f"{API}/contas?plataforma=tiktok&sem_cadastro=true")).json()
    assert (mini["centros_custo"], mini["observacao_coleta"]) == (
        ["Celular", "Eletro"],
        "Nunca atualizado — conta fora da conferência",
    )
    auth_as(await make_user(role=UserRole.USER, permissions={}))
    assert (await client.get(f"{API}/contas?plataforma=tiktok")).status_code == 403


async def test_conta_fora_da_aba_contas_fica_sem_centro(client, db, admin):
    await _contas(db, "Vita")
    (vita,) = (await client.get(f"{API}/contas")).json()
    assert (vita["centros_custo"], vita["observacao_coleta"]) == ([], "Nunca atualizado")
