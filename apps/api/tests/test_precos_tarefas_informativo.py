"""Tabela de Preços › Tarefas: a cobrança "nenhuma" e o Informativo (M-504, 05/12/2026).

Pedido M-504 do dono: cobrança e informativo separados, cada um podendo ser ninguém — "Eu posso
ter cobrança para a plataforma informativo ao Harry Potter". O Informativo é um aviso pelo
Threema SEM cobrança: no horário da tarefa, uma vez por horário, com o texto da cobrança e a
linha "Informativo, sem cobrança" antes de "Tarefa: …"; não grava linha no Resumo; a falha vai
só ao sino dos administradores, com a palavra "informativo".

O cenário é o do disparo (`tests/test_precos_tarefas_disparo.c`): Celular com as 5 contas Amazon
(kia e vortan na equipe 1; atlas, nexus e VR na equipe 2) e a "solta" (sem equipe); heisenberg
(admin) e londres na equipe 1, israel na 2, marrocos na 3, todos com Threema; paris sem Threema;
antigo suspenso. Nenhuma mensagem de verdade: o `ThreemaClient` é o falso do disparo (que nunca
recebe a lista vazia). Os casos (a)–(j) são os TESTES do pedido; o (k), a 0574, fica em
`test_precos_tarefas_informativo_migration.py`.
"""

# Os fixtures do cenário e do disparo vêm por import (como o disparo faz com o `cenario`).
# ruff: noqa: F811
from __future__ import annotations

import uuid
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AlertType, PricingTarefa, User
from app.services import precos_tarefas_disparo as disparo
from app.services import threema_envios
from app.services.threema_catalogo import CATALOGO, K
from tests.test_precos_tarefas import (  # noqa: F401 — o fixture do cenário
    TAREFA,
    _corpo,
    _criar,
    _pessoa,
    _quantas,
    cenario,
)
from tests.test_precos_tarefas_disparo import (  # noqa: F401 — fixtures (o falso é autouse)
    CINCO,
    _alertas,
    _linhas,
    _tarefa,
    _tarefa_nos_centros,
    _Threema,
    _ultimo,
    c,
    ce,
    sp,
    threema_falso,
)
from tests.test_threema_resolver import semeado

INFO = "Informativo, sem cobrança"
# As linhas de todas as contas (`SEIS`) na mensagem a um usuário, como a cobrança de hoje.
TODAS = (
    "\n\nEquipe 1 · Amazon: kia, vortan"
    "\nEquipe 2 · Amazon: atlas, nexus, VR"
    "\nEquipe — · Amazon: solta"
)
SEIS = (*CINCO, "solta")


async def _tarefa_info(
    db: AsyncSession,
    c: dict,
    *,
    informativo: str = "nenhum",
    informado: User | None = None,
    **kw: Any,
) -> PricingTarefa:
    """A tarefa de `_tarefa` (do disparo) com o Informativo gravado."""
    t = await _tarefa(db, c, **kw)
    t.informativo_tipo = informativo
    t.informativo_usuario_id = informado.id if informado is not None else None
    await db.commit()
    return t


def _envios() -> list[tuple[str, str]]:
    """(destinatário, texto) de cada envio, em ordem (um destinatário por vez)."""
    return [(d, texto) for _, texto, ds in _Threema.envios for d in ds]


def _sinos_do_informativo(alertas) -> list:
    return [a for a in alertas if a.dedupe_key.startswith("precos_tarefa_informativo:")]


# ------------------------------------------------------------------ disparo (a)–(f), (i), (j)


@pytest.mark.asyncio
async def test_m504_a_plataforma_e_informativo_a_um_usuario_uma_vez_por_horario(
    db: AsyncSession, c
):
    """(a) Plataforma + informativo ao londres: uma mensagem só, para ele, que começa com
    "Informativo, sem cobrança", com todas as contas; o worker rodado duas vezes não repete;
    nada no Resumo nem no sino. O horário seguinte sai de novo."""
    t = await _tarefa_info(
        db, c, contas=SEIS, tipo="plataforma", informativo="usuario", informado=c["londres"]
    )
    out = await disparo.disparar(sp(1, 9, 1))
    assert (out["disparadas"], out["plataforma"], out["informativos"], out["falhas"]) == (
        1,
        1,
        1,
        0,
    )
    esperado = f"{INFO}\nTarefa: {TAREFA}{TODAS}"
    assert _envios() == [("LONDRE01", esperado)]
    assert _envios()[0][1].startswith("Informativo, sem cobrança\nTarefa: ")
    # Pelo envio da cobrança (Cadastros › Envios Threema, "Tabela de Preços › Tarefas").
    assert {ctx for ctx, _, _ in _Threema.envios} == {CATALOGO[K.TABELA_PRECOS_TAREFA].remetente}
    # O worker rodado de novo no mesmo horário (e um que reiniciou): nada.
    assert (await disparo.disparar(sp(1, 9, 6)))["disparadas"] == 0
    assert (await disparo.disparar(sp(1, 9, 1)))["disparadas"] == 0
    assert len(_Threema.envios) == 1
    assert await _ultimo(db, t) == sp(1, 9)
    assert await _linhas(db) == {}
    assert await _alertas(db) == []
    # Uma vez por horário: o do dia seguinte sai.
    await disparo.disparar(sp(2, 9, 1))
    assert _envios() == [("LONDRE01", esperado), ("LONDRE01", esperado)]
    assert await _linhas(db) == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("desligado", [False, True])
async def test_m504_b_c_sem_informativo_nada_sai_nem_com_o_envio_desligado(
    db: AsyncSession, c, desligado
):
    """(b) Plataforma + nenhum e (c) nenhuma + nenhum: nada sai, nada no Resumo nem no sino —
    também com o envio desligado (a cobrança "nenhuma" não grava "Não cobrada")."""
    if desligado:
        await semeado(db, K.TABELA_PRECOS_TAREFA, ativo=False)
        threema_envios.limpar_cache()
    plataforma = await _tarefa_info(db, c, contas=SEIS, tipo="plataforma")
    nenhuma = await _tarefa_info(db, c, contas=SEIS, tipo="nenhuma")
    out = await disparo.disparar(sp(1, 9, 1))
    assert out == {
        "disparadas": 2,
        "plataforma": 1,
        "cobradas": 0,
        "desligadas": 0,
        "informativos": 0,
        "falhas": 0,
    }
    assert _Threema.envios == []
    assert await _linhas(db) == {}
    assert await _alertas(db) == []
    # O horário é gravado nas duas (não repete).
    for t in (plataforma, nenhuma):
        assert await _ultimo(db, t) == sp(1, 9)


@pytest.mark.asyncio
async def test_m504_d_cobranca_a_um_usuario_e_informativo_por_equipe(db: AsyncSession, c):
    """(d) Cobrança ao heisenberg + informativo por equipe: ele é cobrado como hoje (uma
    mensagem com todas as contas, Resumo "Cobrança enviada a heisenberg") e cada equipe é
    avisada só com as suas contas. A conta sem equipe não tem para quem ir no informativo: vai
    ao sino dos administradores, com o motivo e a palavra "informativo".

    O "não repetir" do pedido vale para o mesmo usuário nos dois e Equipes nos dois: aqui o
    heisenberg, que é da equipe 1, recebe também o informativo da equipe 1."""
    t = await _tarefa_info(
        db, c, contas=SEIS, tipo="usuario", usuario=c["admin"], informativo="equipe"
    )
    out = await disparo.disparar(sp(1, 9, 1))
    assert (out["cobradas"], out["informativos"], out["falhas"]) == (1, 1, 0)
    cobranca = f"Tarefa: {TAREFA}{TODAS}"
    info1 = f"{INFO}\nTarefa: {TAREFA}\n\nEquipe 1 · Amazon: kia, vortan"
    info2 = f"{INFO}\nTarefa: {TAREFA}\n\nEquipe 2 · Amazon: atlas, nexus, VR"
    assert sorted(_envios()) == sorted(
        [
            ("HEISEN01", cobranca),
            ("HEISEN01", info1),
            ("LONDRE01", info1),
            ("ISRAEL01", info2),
        ]
    )  # marrocos (equipe 3) nada: a tarefa não tem conta da equipe 3

    # O Resumo é só da cobrança, como hoje.
    linhas = await _linhas(db)
    assert set(linhas) == set(SEIS)
    assert {(x.resumo, x.erro, x.modo) for x in linhas.values()} == {
        ("Cobrança enviada a heisenberg", False, "usuario")
    }
    assert await _alertas(db, AlertType.TABELA_PRECOS_MELHORIA) == []
    # A "solta" (sem equipe) no informativo: só o sino dos administradores.
    (sino,) = await _alertas(db, AlertType.GENERIC)
    assert sino.escopo == "adm"
    assert "informativo" in sino.title
    assert sino.message == (
        f"Informativo não enviado: conta sem equipe\n{INFO}\nTarefa: {TAREFA}\n\n"
        "Equipe — · Amazon: solta"
    )
    assert sino.payload["tarefa_id"] == str(t.id)
    assert sino.payload["link"] == "/pricing/resumo?dept=celular"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("quem", "motivo"),
    [
        ("suspenso", "antigo está suspenso"),
        ("sem_threema", "paris sem Threema"),
        (None, "sem usuário do informativo"),  # a pessoa foi apagada (FK SET NULL)
    ],
)
async def test_m504_e_informativo_a_quem_nao_recebe_vai_ao_sino_uma_vez_por_horario(
    db: AsyncSession, c, quem, motivo
):
    """(e) Informativo a usuário inativo, sem Threema ou apagado: nada sai, nada no Resumo; o
    sino dos administradores com o motivo e a palavra "informativo", uma vez por horário."""
    informado = c[quem] if quem else None
    t = await _tarefa_info(
        db,
        c,
        contas=("kia",),
        tipo="plataforma",
        informativo="usuario",
        informado=informado,
        vezes=2,
    )
    await disparo.disparar(sp(1, 9, 1))
    await disparo.disparar(sp(1, 9, 6))
    assert _Threema.envios == []
    assert await _linhas(db) == {}
    sinos = await _alertas(db)
    assert len(sinos) == 1
    (sino,) = sinos
    assert (sino.type, sino.escopo) == (AlertType.GENERIC, "adm")
    assert sino.title == "Threema: informativo de 'Vendas › Tarefas' não chegou"
    assert sino.message == (
        f"Informativo não enviado: {motivo}\n{INFO}\nTarefa: {TAREFA}\n\nEquipe 1 · Amazon: kia"
    )
    assert sino.payload["informativo"] is True
    assert sino.payload["tarefa_id"] == str(t.id)
    # Uma vez por horário: o das 21:00 acende outro.
    await disparo.disparar(sp(1, 21, 1))
    assert len(await _alertas(db, AlertType.GENERIC)) == 2
    assert await _linhas(db) == {}


@pytest.mark.asyncio
async def test_m504_informativo_equipe_sem_threema_e_envio_que_falha(db: AsyncSession, c):
    """A falha do informativo por equipe vai ao sino, parte a parte: a equipe sem ninguém com
    Threema e o envio que falhou (com quem não recebeu). A equipe que recebeu, não."""
    israel = await db.get(User, c["israel"].id)
    israel.threema = "X"  # a equipe 2 fica sem ninguém com Threema válido
    await db.commit()
    _Threema.falham = {"LONDRE01"}
    await _tarefa_info(db, c, contas=CINCO, tipo="nenhuma", informativo="equipe")
    await disparo.disparar(sp(1, 9, 1))
    assert sorted(d for d, _ in _envios()) == ["HEISEN01", "LONDRE01"]
    sinos = {a.dedupe_key.rsplit(":", 1)[1]: a for a in await _alertas(db, AlertType.GENERIC)}
    assert set(sinos) == {"1", "2"}
    assert sinos["1"].message.startswith(
        f"Informativo não enviado: o envio pelo Threema falhou para londres\n{INFO}\n"
    )
    assert sinos["2"].message.startswith(
        f"Informativo não enviado: ninguém da Equipe 2 tem Threema\n{INFO}\n"
    )
    assert "Equipe 2 · Amazon: atlas, nexus, VR" in sinos["2"].message
    assert await _linhas(db) == {}
    assert await _alertas(db, AlertType.TABELA_PRECOS_MELHORIA) == []


@pytest.mark.asyncio
async def test_m943_o_informativo_leva_o_nome_da_equipe(db: AsyncSession, c):
    """M-943: na mensagem e no sino, o Nome do cadastro lido no disparo."""
    await db.execute(text("UPDATE equipes SET nome = 'Norte' WHERE id = 101"))
    await db.execute(text("UPDATE equipes SET nome = 'Londres' WHERE id = 102"))
    israel = await db.get(User, c["israel"].id)
    israel.threema = "X"
    await db.commit()
    await _tarefa_info(db, c, contas=CINCO, tipo="nenhuma", informativo="equipe")
    await disparo.disparar(sp(1, 9, 1))
    info1 = f"{INFO}\nTarefa: {TAREFA}\n\nNorte · Amazon: kia, vortan"
    assert sorted(_envios()) == [("HEISEN01", info1), ("LONDRE01", info1)]
    (sino,) = await _alertas(db, AlertType.GENERIC)
    assert sino.message == (
        f"Informativo não enviado: ninguém da Londres tem Threema\n{INFO}\nTarefa: {TAREFA}"
        "\n\nLondres · Amazon: atlas, nexus, VR"
    )


@pytest.mark.asyncio
async def test_m504_f_envio_desligado_nem_cobranca_nem_informativo(db: AsyncSession, c):
    """(f) Desligado em Cadastros › Envios Threema: nenhuma mensagem. A cobrança fica no Resumo
    como hoje ("Não cobrada", erro "Sim"); o informativo não sai, sem sino."""
    await semeado(db, K.TABELA_PRECOS_TAREFA, ativo=False)
    threema_envios.limpar_cache()
    cobrada = await _tarefa_info(
        db, c, contas=("kia",), tipo="equipe", informativo="usuario", informado=c["marrocos"]
    )
    so_informa = await _tarefa_info(db, c, contas=CINCO, tipo="plataforma", informativo="equipe")
    out = await disparo.disparar(sp(1, 9, 1))
    assert (out["desligadas"], out["plataforma"], out["informativos"]) == (1, 1, 0)
    assert _Threema.envios == []
    linhas = await _linhas(db)
    assert set(linhas) == {"kia"}
    assert (linhas["kia"].resumo, linhas["kia"].erro) == (
        "Não cobrada: envio desligado em Cadastros › Threema",
        True,
    )
    assert await _alertas(db, AlertType.GENERIC) == []
    for t in (cobrada, so_informa):
        assert await _ultimo(db, t) == sp(1, 9)


@pytest.mark.asyncio
async def test_m504_i_quem_ja_e_cobrado_com_as_mesmas_contas_nao_recebe_o_informativo(
    db: AsyncSession, c
):
    """(i) O mesmo usuário nos dois: uma mensagem só (a cobrança). Equipes nos dois: só as da
    cobrança. Cobrança por Equipes e informativo a um usuário da equipe 1: ele recebe o
    informativo com todas as contas."""
    await _tarefa_info(
        db,
        c,
        contas=SEIS,
        tipo="usuario",
        usuario=c["admin"],
        informativo="usuario",
        informado=c["admin"],
        texto="mesmo usuario",
    )
    await _tarefa_info(
        db, c, contas=("kia", "atlas"), tipo="equipe", informativo="equipe", texto="equipes"
    )
    out = await disparo.disparar(sp(1, 9, 1))
    assert (out["cobradas"], out["informativos"]) == (2, 0)
    assert sorted(_envios()) == sorted(
        [
            ("HEISEN01", f"Tarefa: mesmo usuario{TODAS}"),
            ("HEISEN01", "Tarefa: equipes\n\nEquipe 1 · Amazon: kia"),
            ("LONDRE01", "Tarefa: equipes\n\nEquipe 1 · Amazon: kia"),
            ("ISRAEL01", "Tarefa: equipes\n\nEquipe 2 · Amazon: atlas"),
        ]
    )
    assert not any(texto.startswith(INFO) for _, texto in _envios())

    # Cobrança por Equipes + informativo ao londres (equipe 1): cobrado com a kia e avisado com
    # a kia e a atlas.
    _Threema.envios.clear()
    await _tarefa_info(
        db,
        c,
        contas=("kia", "atlas"),
        tipo="equipe",
        informativo="usuario",
        informado=c["londres"],
        texto="mista",
    )
    out = await disparo.disparar(sp(2, 9, 1))
    assert out["informativos"] == 1
    assert ("LONDRE01", "Tarefa: mista\n\nEquipe 1 · Amazon: kia") in _envios()
    assert (
        "LONDRE01",
        f"{INFO}\nTarefa: mista\n\nEquipe 1 · Amazon: kia\nEquipe 2 · Amazon: atlas",
    ) in _envios()


@pytest.mark.asyncio
async def test_m504_cobrado_e_informado_apagados_o_informativo_vai_ao_sino(db: AsyncSession, c):
    """Revisão de 05/12/2026: cobrança a um usuário e informativo a OUTRO; os dois apagados (a FK
    põe NULL nas duas colunas). Vazio nos dois não é "o mesmo usuário": além do sino da cobrança
    ("sem usuário da cobrança"), o do informativo acende com "sem usuário do informativo" (item
    4 do pedido). Antes, None == None pulava o informativo calado."""
    cobrado = _pessoa("cobrado", threema="COBRAD01", comercial=1)
    informado = _pessoa("informado", threema="INFORM01", comercial=1)
    db.add_all([cobrado, informado])
    await db.commit()
    t = await _tarefa_info(
        db,
        c,
        contas=("kia",),
        tipo="usuario",
        usuario=cobrado,
        informativo="usuario",
        informado=informado,
    )
    await db.execute(
        text("DELETE FROM users WHERE id IN (:a, :b)"), {"a": cobrado.id, "b": informado.id}
    )
    await db.commit()
    lida = (
        await db.execute(
            select(PricingTarefa.cobranca_usuario_id, PricingTarefa.informativo_usuario_id).where(
                PricingTarefa.id == t.id
            )
        )
    ).one()
    assert tuple(lida) == (None, None)

    out = await disparo.disparar(sp(1, 9, 1))
    assert out["informativos"] == 1
    assert _Threema.envios == []
    sinos = await _alertas(db, AlertType.GENERIC)
    assert sorted(a.dedupe_key.split(":", 1)[0] for a in sinos) == [
        "precos_tarefa_informativo",
        "precos_tarefa_ninguem",
    ]
    (sino,) = _sinos_do_informativo(sinos)
    assert sino.message == (
        f"Informativo não enviado: sem usuário do informativo\n{INFO}\nTarefa: {TAREFA}"
        "\n\nEquipe 1 · Amazon: kia"
    )
    # A cobrança segue como hoje: "Não cobrada: sem usuário da cobrança" no Resumo.
    assert (await _linhas(db))["kia"].resumo == "Não cobrada: sem usuário da cobrança"


@pytest.mark.asyncio
async def test_m504_j_tarefa_com_dois_centros_informa_as_contas_dos_dois(db: AsyncSession, ce):
    """(j) Celular e Eletro (M-501): o informativo leva as contas dos dois, com o centro na
    linha — ao usuário (todas) e por equipe (as de cada uma)."""
    c = ce
    contas = ("kia", "vortan", "atlas", "kia_e", "atlas_e", "eletro1")
    await _tarefa_nos_centros(db, c, contas=contas, tipo="plataforma", texto="ao usuario")
    await _tarefa_nos_centros(db, c, contas=contas, tipo="nenhuma", texto="por equipe")
    tarefas = {t.tarefa: t for t in (await db.execute(select(PricingTarefa))).scalars().all()}
    tarefas["ao usuario"].informativo_tipo = "usuario"
    tarefas["ao usuario"].informativo_usuario_id = c["marrocos"].id
    tarefas["por equipe"].informativo_tipo = "equipe"
    await db.commit()

    out = await disparo.disparar(sp(1, 9, 1))
    assert (out["informativos"], out["falhas"]) == (2, 0)
    equipe1 = "Equipe 1 · Celular · Amazon: kia, vortan\nEquipe 1 · Eletro · Amazon: eletro1, kia"
    equipe2 = "Equipe 2 · Celular · Amazon: atlas\nEquipe 2 · Eletro · Amazon: atlas"
    assert sorted(_envios()) == sorted(
        [
            ("MARROC01", f"{INFO}\nTarefa: ao usuario\n\n{equipe1}\n{equipe2}"),
            ("HEISEN01", f"{INFO}\nTarefa: por equipe\n\n{equipe1}"),
            ("LONDRE01", f"{INFO}\nTarefa: por equipe\n\n{equipe1}"),
            ("ISRAEL01", f"{INFO}\nTarefa: por equipe\n\n{equipe2}"),
        ]
    )
    assert await _linhas(db) == {}
    assert await _alertas(db) == []


@pytest.mark.asyncio
async def test_m504_informativo_que_quebra_nao_derruba_a_cobranca_nem_as_outras(
    db: AsyncSession, c, monkeypatch
):
    """O informativo é à parte: o que quebra conta como falha, a cobrança da mesma tarefa sai e
    a outra tarefa também é avisada."""
    ruim = await _tarefa_info(
        db, c, contas=("kia",), tipo="equipe", informativo="usuario", informado=c["marrocos"]
    )
    await _tarefa_info(
        db, c, contas=("atlas",), tipo="plataforma", informativo="usuario", informado=c["marrocos"]
    )
    informar = disparo.informar

    async def talvez_quebre(tarefa, **kw):
        if tarefa.id == ruim.id:
            raise RuntimeError("quebrou")
        return await informar(tarefa, **kw)

    monkeypatch.setattr(disparo, "informar", talvez_quebre)
    out = await disparo.disparar(sp(1, 9, 1))
    assert (out["cobradas"], out["informativos"], out["falhas"]) == (1, 1, 1)
    assert sorted(_envios()) == sorted(
        [
            ("HEISEN01", f"Tarefa: {TAREFA}\n\nEquipe 1 · Amazon: kia"),
            ("LONDRE01", f"Tarefa: {TAREFA}\n\nEquipe 1 · Amazon: kia"),
            ("MARROC01", f"{INFO}\nTarefa: {TAREFA}\n\nEquipe 2 · Amazon: atlas"),
        ]
    )
    assert list(await _linhas(db)) == ["kia"]


def test_m504_nao_repetir_so_nos_dois_casos_do_pedido():
    from types import SimpleNamespace

    a, b = uuid.uuid4(), uuid.uuid4()

    def t(cob, cob_u, inf, inf_u):
        return SimpleNamespace(
            cobranca_tipo=cob,
            cobranca_usuario_id=cob_u,
            informativo_tipo=inf,
            informativo_usuario_id=inf_u,
        )

    repete = disparo.informativo_repete_a_cobranca
    assert repete(t("equipe", None, "equipe", None))
    assert repete(t("usuario", a, "usuario", a))
    assert not repete(t("usuario", a, "usuario", b))
    # Revisão de 05/12/2026: usuário vazio nos dois (pessoas apagadas) não é "o mesmo".
    assert not repete(t("usuario", None, "usuario", None))
    assert not repete(t("equipe", None, "usuario", a))
    assert not repete(t("usuario", a, "equipe", None))
    for cob in ("plataforma", "nenhuma"):
        assert not repete(t(cob, None, "equipe", None))
        assert not repete(t(cob, None, "usuario", a))
    assert not repete(t("equipe", None, "nenhum", None))


def test_m504_texto_do_informativo_e_o_da_cobranca_com_a_linha_antes():
    from app.services.precos_tarefas import ContaDaTarefa

    contas = [
        ContaDaTarefa(id=uuid.uuid4(), nome="kia", plataforma="amazon", equipes=(1,)),
        ContaDaTarefa(id=uuid.uuid4(), nome="atlas", plataforma="amazon", equipes=(2,)),
    ]
    texto = "ads 1.ativar 2.excluir"
    for kw in ({}, {"equipe": 2}, {"com_centro": True}):
        assert disparo.texto_do_informativo(texto, contas, **kw) == (
            f"{INFO}\n" + disparo.texto_da_cobranca(texto, contas, **kw)
        )


def test_m504_catalogo_threema_cobranca_e_informativo():
    d = CATALOGO[K.TABELA_PRECOS_TAREFA]
    assert d.nome == "Vendas › Tarefas"  # o liga/desliga é o mesmo
    assert d.descricao.startswith("Cobrança e informativo das tarefas da tela Vendas")


def test_m504_historico_nomes_do_informativo():
    from app.historico.nomes import nome_campo

    assert nome_campo("informativo_tipo") == "Informativo"
    assert nome_campo("informativo_usuario_id") == "Usuário do informativo"


# ------------------------------------------------------------------ API (g), (h)


@pytest.mark.asyncio
async def test_m504_g_post_no_formato_de_hoje_grava_nenhum(
    client: AsyncClient, auth_as, cenario, db: AsyncSession
):
    """(g) O POST da tela de hoje (sem o informativo) grava "nenhum"; a lista devolve os campos
    novos. A cobrança "nenhuma" grava (com o usuário vazio, mesmo mandado)."""
    c = cenario
    auth_as(c["admin"])
    criada = await _criar(client, c)
    assert (
        criada["informativo_tipo"],
        criada["informativo_usuario_id"],
        criada["informativo_usuario"],
    ) == ("nenhum", None, None)
    guardada = await db.get(PricingTarefa, uuid.UUID(criada["id"]))
    await db.refresh(guardada)
    assert (guardada.informativo_tipo, guardada.informativo_usuario_id) == ("nenhum", None)
    assert guardada.cobranca_tipo == "equipe"
    (lida,) = (await client.get("/api/pricing/tarefas")).json()
    assert (lida["informativo_tipo"], lida["informativo_usuario"]) == ("nenhum", None)

    # Null também é "nenhum" na tarefa nova.
    criada = await _criar(client, c, informativo_tipo=None, tarefa="null")
    assert criada["informativo_tipo"] == "nenhum"

    # Cobrança "nenhuma" + informativo a um usuário.
    criada = await _criar(
        client,
        c,
        tarefa="sem cobrança",
        cobranca_tipo="nenhuma",
        cobranca_usuario_id=str(c["israel"].id),
        informativo_tipo="usuario",
        informativo_usuario_id=str(c["londres"].id),
    )
    assert (criada["cobranca_tipo"], criada["cobranca_usuario"]) == ("nenhuma", None)
    assert criada["informativo_tipo"] == "usuario"
    assert criada["informativo_usuario_id"] == str(c["londres"].id)
    assert criada["informativo_usuario"] == {"id": str(c["londres"].id), "nome": "londres"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("mudanca", "frase"),
    [
        ({"informativo_tipo": "todos"}, "Informativo inválido."),
        ({"informativo_tipo": "nenhuma"}, "Informativo inválido."),  # o da cobrança, não
        ({"informativo_tipo": "plataforma"}, "Informativo inválido."),
        ({"informativo_tipo": "usuario"}, "Escolha o usuário do informativo."),
        (
            {"informativo_tipo": "usuario", "informativo_usuario_id": "sem_threema"},
            "O usuário do informativo precisa estar ativo e com Threema.",
        ),
        (
            {"informativo_tipo": "usuario", "informativo_usuario_id": "suspenso"},
            "O usuário do informativo precisa estar ativo e com Threema.",
        ),
        ({"cobranca_tipo": "nenhum"}, "Cobrança inválida."),  # o do informativo, não
    ],
)
async def test_m504_recusas_do_informativo_nao_gravam_nada(
    client: AsyncClient, auth_as, cenario, db: AsyncSession, mudanca, frase
):
    c = cenario
    auth_as(c["admin"])
    corpo = _corpo(c)
    for campo, valor in mudanca.items():
        corpo[campo] = str(c[valor].id) if campo == "informativo_usuario_id" else valor
    r = await client.post("/api/pricing/tarefas", json=corpo)
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == frase
    assert await _quantas(db) == 0


@pytest.mark.asyncio
async def test_m504_h_patch_para_nenhuma_ou_equipe_limpa_o_usuario(
    client: AsyncClient, auth_as, cenario, db: AsyncSession
):
    """(h) Tipo diferente de "usuario" limpa o usuário, na cobrança e no informativo; PATCH sem
    o campo não mexe; recusa não muda nada."""
    c = cenario
    auth_as(c["admin"])
    criada = await _criar(
        client,
        c,
        cobranca_tipo="usuario",
        cobranca_usuario_id=str(c["israel"].id),
        informativo_tipo="usuario",
        informativo_usuario_id=str(c["londres"].id),
    )
    url = f"/api/pricing/tarefas/{criada['id']}"

    async def guardada() -> tuple:
        t = await db.get(PricingTarefa, uuid.UUID(criada["id"]), populate_existing=True)
        return (
            t.cobranca_tipo,
            t.cobranca_usuario_id,
            t.informativo_tipo,
            t.informativo_usuario_id,
        )

    # Sem os campos: não mexe.
    r = await client.patch(url, json={"tarefa": "outra"})
    assert r.status_code == 200, r.text
    assert await guardada() == ("usuario", c["israel"].id, "usuario", c["londres"].id)

    # Cobrança "nenhuma": o usuário da cobrança sai; o informativo fica.
    r = await client.patch(url, json={"cobranca_tipo": "nenhuma"})
    assert r.status_code == 200, r.text
    assert (r.json()["cobranca_tipo"], r.json()["cobranca_usuario"]) == ("nenhuma", None)
    assert r.json()["informativo_usuario"] == {"id": str(c["londres"].id), "nome": "londres"}
    assert await guardada() == ("nenhuma", None, "usuario", c["londres"].id)

    # Informativo "equipe" (mesmo mandando um usuário): o usuário do informativo sai.
    r = await client.patch(
        url, json={"informativo_tipo": "equipe", "informativo_usuario_id": str(c["londres"].id)}
    )
    assert r.status_code == 200, r.text
    assert (r.json()["informativo_tipo"], r.json()["informativo_usuario_id"]) == ("equipe", None)
    assert await guardada() == ("nenhuma", None, "equipe", None)

    # De volta a um usuário: só com o usuário válido; a recusa não muda nada.
    r = await client.patch(url, json={"informativo_tipo": "usuario"})
    assert (r.status_code, r.json()["detail"]) == (422, "Escolha o usuário do informativo.")
    r = await client.patch(url, json={"informativo_tipo": None})
    assert (r.status_code, r.json()["detail"]) == (422, "Informativo inválido.")
    assert await guardada() == ("nenhuma", None, "equipe", None)
    r = await client.patch(
        url, json={"informativo_tipo": "usuario", "informativo_usuario_id": str(c["marrocos"].id)}
    )
    assert r.status_code == 200, r.text
    # Só o usuário, com o tipo "usuario" já gravado.
    r = await client.patch(url, json={"informativo_usuario_id": str(c["israel"].id)})
    assert r.status_code == 200, r.text
    assert await guardada() == ("nenhuma", None, "usuario", c["israel"].id)

    # Informativo "nenhum" e cobrança "equipe": tudo vazio.
    r = await client.patch(url, json={"informativo_tipo": "nenhum", "cobranca_tipo": "equipe"})
    assert r.status_code == 200, r.text
    assert await guardada() == ("equipe", None, "nenhum", None)


@pytest.mark.asyncio
async def test_m504_usuario_do_informativo_apagado_fica_vazio(
    client: AsyncClient, auth_as, cenario, db: AsyncSession
):
    """A FK é SET NULL: a pessoa apagada não trava nada; a tarefa fica com o tipo "usuario"
    sem usuário (a tela mostra "—"; o disparo avisa o sino, ver o teste (e))."""
    c = cenario
    auth_as(c["admin"])
    sai = _pessoa("sai", threema="SAIXXX01", comercial=1)
    db.add(sai)
    await db.commit()
    criada = await _criar(client, c, informativo_tipo="usuario", informativo_usuario_id=str(sai.id))
    await db.execute(text("DELETE FROM users WHERE id = :i"), {"i": sai.id})
    await db.commit()
    (lida,) = (await client.get("/api/pricing/tarefas")).json()
    assert lida["id"] == criada["id"]
    assert (
        lida["informativo_tipo"],
        lida["informativo_usuario_id"],
        lida["informativo_usuario"],
    ) == ("usuario", None, None)
