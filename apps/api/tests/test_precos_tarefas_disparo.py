"""Tabela de Preços › Tarefas: o disparo nos horários, a cobrança pelo Threema dividida por
equipe (M-220) e a gravação do Resumo com o aviso "Escreva a melhoria" (M-221 itens 2 e 4).

O cenário é o da M-218 (`tests/test_precos_tarefas.cenario`): Celular com as 5 contas Amazon
atlas, kia, nexus, vortan e VR (kia e vortan na equipe 1; atlas, nexus e VR na equipe 2);
heisenberg (admin) e londres na equipe 1, israel na 2, marrocos na 3, todos com Threema;
paris (equipe 2) sem Threema; antigo (equipe 1) suspenso. O aviso "Escreva a melhoria" vai só
aos administradores (o sino deles, escopo "adm"). M-823 (Eduardo 12/12/2026): o Gerente é só do
administrador; até 12/12 ia também, pessoal, a quem via a Tabela de Preços com a equipe da linha
em `sales_teams`: londres e "so tabela" (equipe 1), israel (equipe 2), marrocos (equipe 3).

Nenhum teste manda mensagem de verdade: o `ThreemaClient` é trocado por um falso que só
anota (e nunca pode receber a lista vazia).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app import db as _db
from app.config import get_settings
from app.models import (
    Alert,
    AlertType,
    PricingAccount,
    PricingPlatform,
    PricingTarefa,
    PricingTarefaCentro,
    PricingTarefaResumo,
    StoreInfo,
    User,
)
from app.services import alertas_cerca, threema, threema_envios
from app.services import precos_tarefas as svc
from app.services import precos_tarefas_disparo as disparo
from app.services.precos_tarefas import SP_TZ
from app.services.threema_catalogo import CATALOGO, K
from tests.test_precos_tarefas import TAREFA, cenario  # noqa: F401 — o fixture do cenário
from tests.test_threema_resolver import semeado

CINCO = ("atlas", "kia", "nexus", "vortan", "VR")
ID = {
    "admin": "HEISEN01",  # heisenberg
    "londres": "LONDRE01",
    "israel": "ISRAEL01",
    "marrocos": "MARROC01",
}


def sp(dia: int, hora: int, minuto: int = 0, mes: int = 12) -> datetime:
    """Um instante de Brasília em 2026 (01/12/2026 é terça-feira)."""
    return datetime(2026, mes, dia, hora, minuto, tzinfo=SP_TZ)


class _Threema:
    """O falso do `ThreemaClient`: anota (contexto, texto, destinos) de cada `send_to_all`.
    `falham`: IDs que voltam em `failed`; `erro`: exceção levantada (configuração/rede)."""

    envios: list[tuple[str | None, str, list[str]]] = []
    falham: set[str] = set()
    erro: Exception | None = None

    def __init__(self, *, contexto=None):
        self.contexto = contexto
        self.canal = contexto
        self.secret = ""

    async def send_to_all(self, text, destinos):
        _Threema.envios.append((self.contexto, text, list(destinos or [])))
        if _Threema.erro is not None:
            raise _Threema.erro
        return {
            "sent": [d for d in destinos if d not in _Threema.falham],
            "failed": [d for d in destinos if d in _Threema.falham],
        }


@pytest.fixture(autouse=True)
def threema_falso(monkeypatch):
    _Threema.envios, _Threema.falham, _Threema.erro = [], set(), None
    threema_envios.limpar_cache()
    monkeypatch.setattr(threema, "ThreemaClient", _Threema)
    # A lista padrão do servidor tem gente: a lista vazia NUNCA pode cair nela.
    monkeypatch.setattr(get_settings(), "threema_recipients", "TSTZ0009")
    yield _Threema
    # Nenhum envio com a lista vazia nem para a lista padrão.
    assert all(destinos for _, _, destinos in _Threema.envios)
    assert all("TSTZ0009" not in destinos for _, _, destinos in _Threema.envios)
    threema_envios.limpar_cache()


@pytest_asyncio.fixture
async def c(db: AsyncSession, cenario) -> dict[str, Any]:  # noqa: F811
    """O cenário com os IDs do Threema de 8 letras e uma conta Amazon sem equipe ("solta")."""
    for nome, rid in ID.items():
        u = await db.get(User, cenario[nome].id)
        u.threema = rid
    admin = cenario["admin"]
    loja = StoreInfo(user_id=admin.id, platform="amazon", account_name="solta", sales_team=None)
    db.add(loja)
    await db.flush()
    solta = PricingAccount(
        user_id=admin.id,
        name="solta",
        platform=PricingPlatform.AMAZON,
        segment_id=cenario["celular"].id,
        commission=Decimal("0.14"),
        store_info_id=loja.id,
    )
    db.add(solta)
    await db.commit()
    cenario["contas"]["solta"] = solta
    return cenario


async def _tarefa(
    db: AsyncSession,
    c: dict,
    *,
    contas: tuple[str, ...] = CINCO,
    plataformas: tuple[str, ...] = ("amazon",),
    tipo: str = "equipe",
    usuario: User | None = None,
    vezes: int = 1,
    fim_de_semana: bool = False,
    criado_em: datetime | None = None,
    texto: str = TAREFA,
) -> PricingTarefa:
    t = PricingTarefa(
        segment_id=c["celular"].id,
        plataformas=list(plataformas),
        conta_ids=[c["contas"][n].id for n in contas],
        tarefa=texto,
        vezes_por_dia=vezes,
        fim_de_semana=fim_de_semana,
        cobranca_tipo=tipo,
        cobranca_usuario_id=usuario.id if usuario else None,
        criado_em=criado_em or sp(30, 8, mes=11),
    )
    db.add(t)
    await db.commit()
    return t


async def _linhas(db: AsyncSession) -> dict[str, PricingTarefaResumo]:
    await db.commit()  # o que o disparo gravou em outras sessões
    stmt = select(PricingTarefaResumo).execution_options(populate_existing=True)
    return {r.conta: r for r in (await db.execute(stmt)).scalars().all()}


async def _alertas(db: AsyncSession, tipo: AlertType | None = None) -> list[Alert]:
    await db.commit()
    stmt = (
        select(Alert)
        .order_by(Alert.created_at, Alert.dedupe_key)
        .execution_options(populate_existing=True)
    )
    if tipo is not None:
        stmt = stmt.where(Alert.type == tipo)
    return list((await db.execute(stmt)).scalars().all())


async def _ultimo(db: AsyncSession, t: PricingTarefa) -> datetime | None:
    await db.commit()
    return (await db.get(PricingTarefa, t.id, populate_existing=True)).ultimo_disparo_em


def _mensagens() -> dict[tuple[str, ...], str]:
    """Texto de cada envio, por destinatário (um por vez)."""
    return {tuple(d): texto for _, texto, d in _Threema.envios}


# ------------------------------------------------------------------ horários (M-220 item 1)


def test_horarios_do_dia_a_partir_das_9():
    assert disparo.horas_do_dia(1) == [9]
    assert disparo.horas_do_dia(2) == [9, 21]
    assert disparo.horas_do_dia(3) == [9, 17, 1]
    assert disparo.horas_do_dia(6) == [9, 13, 17, 21, 1, 5]
    assert disparo.horas_do_dia(24) == [*range(9, 24), *range(0, 9)]
    with pytest.raises(ValueError):
        disparo.horas_do_dia(5)


def _t(vezes=1, *, fim_de_semana=False, criado_em=None, ultimo=None) -> SimpleNamespace:
    return SimpleNamespace(
        vezes_por_dia=vezes,
        fim_de_semana=fim_de_semana,
        criado_em=criado_em or sp(1, 0, mes=11),
        ultimo_disparo_em=ultimo,
    )


def test_horario_mais_recente_ja_vencido():
    alvo = disparo.horario_a_disparar
    # 1x: às 09:00; antes das 09:00, o de ontem
    assert alvo(_t(1), sp(1, 9, 2)) == sp(1, 9)
    assert alvo(_t(1), sp(1, 8, 59)) == sp(30, 9, mes=11)
    # 2x: 09:00 e 21:00
    assert alvo(_t(2), sp(1, 20, 59)) == sp(1, 9)
    assert alvo(_t(2), sp(1, 21, 3)) == sp(1, 21)
    assert alvo(_t(2), sp(2, 3)) == sp(1, 21)
    # 6x: 09, 13, 17, 21, 01 e 05
    assert alvo(_t(6), sp(1, 13)) == sp(1, 13)
    assert alvo(_t(6), sp(2, 0, 30)) == sp(1, 21)
    assert alvo(_t(6), sp(2, 2, 10)) == sp(2, 1)
    assert alvo(_t(6), sp(2, 8, 59)) == sp(2, 5)
    # 24x: toda hora cheia
    assert alvo(_t(24), sp(1, 14, 59)) == sp(1, 14)
    assert alvo(_t(24), sp(2, 0, 0)) == sp(2, 0)
    # Horário de Brasília, mesmo com o relógio em UTC (12:05 UTC = 09:05 BRT)
    assert alvo(_t(1), datetime(2026, 12, 1, 12, 5, tzinfo=UTC)) == sp(1, 9)


def test_nao_repete_e_nao_faz_fila_de_atrasados():
    alvo = disparo.horario_a_disparar
    assert alvo(_t(1, ultimo=sp(1, 9)), sp(1, 9, 5)) is None
    assert alvo(_t(2, ultimo=sp(1, 9)), sp(1, 21, 5)) == sp(1, 21)
    # Worker parado de segunda 09:00 a quarta 10:00: só o de quarta (o de terça se perde).
    assert alvo(_t(1, ultimo=sp(30, 9, mes=11)), sp(2, 10)) == sp(2, 9)
    # Trocou de 2x para 1x às 22:00 (o último foi 21:00): o 09:00 de hoje não volta.
    assert alvo(_t(1, ultimo=sp(1, 21)), sp(1, 22)) is None


def test_criada_depois_do_horario_comeca_no_proximo():
    alvo = disparo.horario_a_disparar
    criada = sp(1, 15)
    assert alvo(_t(1, criado_em=criada), sp(1, 15, 5)) is None
    assert alvo(_t(1, criado_em=criada), sp(2, 8)) is None
    assert alvo(_t(1, criado_em=criada), sp(2, 9)) == sp(2, 9)
    # 6x criada às 15:00: o próximo é o das 17:00
    assert alvo(_t(6, criado_em=criada), sp(1, 16)) is None
    assert alvo(_t(6, criado_em=criada), sp(1, 17, 1)) == sp(1, 17)


def test_sem_fim_de_semana_nada_no_sabado_e_no_domingo():
    alvo = disparo.horario_a_disparar
    # 05/12 é sábado, 06/12 domingo, 07/12 segunda.
    assert alvo(_t(1), sp(4, 9, 5)) == sp(4, 9)  # sexta
    assert alvo(_t(1), sp(5, 9, 5)) is None
    assert alvo(_t(1), sp(6, 9, 5)) is None
    assert alvo(_t(1), sp(7, 9, 5)) == sp(7, 9)
    # 6x: o 21:00 de sexta sai; o 01:00 e o 05:00 de sábado (data de sábado) não
    assert alvo(_t(6), sp(4, 21, 1)) == sp(4, 21)
    assert alvo(_t(6), sp(5, 1, 1)) is None
    assert alvo(_t(6), sp(5, 5, 1)) is None
    assert alvo(_t(6), sp(6, 23, 59)) is None
    # o 01:00 de segunda sai
    assert alvo(_t(6), sp(7, 1, 1)) == sp(7, 1)
    # Domingo 23:00 não puxa o 21:00 de sexta (sem fila de atrasados)
    assert alvo(_t(6, ultimo=sp(4, 17)), sp(6, 23)) is None
    # Com fim de semana, sábado e domingo saem
    assert alvo(_t(1, fim_de_semana=True), sp(5, 9, 5)) == sp(5, 9)
    assert alvo(_t(6, fim_de_semana=True), sp(5, 1, 1)) == sp(5, 1)
    assert alvo(_t(1, fim_de_semana=True), sp(6, 9, 5)) == sp(6, 9)


# ------------------------------------------------------------------ o disparo


@pytest.mark.asyncio
async def test_plataforma_so_grava_o_ultimo_disparo_e_nao_repete(db: AsyncSession, c):
    t = await _tarefa(db, c, tipo="plataforma")
    out = await disparo.disparar(sp(1, 9, 2))
    assert out == {
        "disparadas": 1,
        "plataforma": 1,
        "cobradas": 0,
        "desligadas": 0,
        "informativos": 0,  # M-504
        "falhas": 0,
    }
    assert await _ultimo(db, t) == sp(1, 9)
    # O tique seguinte (e um worker que reiniciou) não manda de novo.
    assert (await disparo.disparar(sp(1, 9, 7)))["disparadas"] == 0
    assert (await disparo.disparar(sp(1, 9, 2)))["disparadas"] == 0
    # Sem mensagem, sem Resumo, sem sino.
    assert _Threema.envios == []
    assert await _linhas(db) == {}
    assert await _alertas(db) == []


@pytest.mark.asyncio
async def test_criada_depois_do_horario_e_inativa_nao_disparam(db: AsyncSession, c):
    nova = await _tarefa(db, c, tipo="plataforma", criado_em=sp(1, 15))
    parada = await _tarefa(db, c, tipo="plataforma")
    parada.ativo = False
    await db.commit()
    assert (await disparo.disparar(sp(1, 15, 5)))["disparadas"] == 0
    assert (await disparo.disparar(sp(2, 9, 1)))["disparadas"] == 1
    assert await _ultimo(db, nova) == sp(2, 9)
    assert await _ultimo(db, parada) is None


@pytest.mark.asyncio
async def test_linha_presa_por_outro_worker_fica_com_ele(db: AsyncSession, c):
    """FOR UPDATE SKIP LOCKED: enquanto outro worker segura a linha, este passa reto (sem
    esperar e sem mandar); depois que o outro gravou o horário, também não repete."""
    t = await _tarefa(db, c)
    async with _db.SessionLocal() as outro:
        await outro.execute(
            text("SELECT id FROM pricing_tarefas WHERE id = :id FOR UPDATE"), {"id": t.id}
        )
        assert (await disparo.disparar(sp(1, 9, 1)))["disparadas"] == 0
        await outro.execute(
            text("UPDATE pricing_tarefas SET ultimo_disparo_em = :h WHERE id = :id"),
            {"h": sp(1, 9), "id": t.id},
        )
        await outro.commit()
    assert (await disparo.disparar(sp(1, 9, 2)))["disparadas"] == 0
    assert _Threema.envios == []


@pytest.mark.asyncio
async def test_horario_e_gravado_antes_de_mandar(db: AsyncSession, c, monkeypatch):
    """O envio que quebra no meio (o processo caiu) não volta no tique seguinte."""
    t = await _tarefa(db, c)
    cobrar = disparo.cobrar

    async def cai(*a, **kw):
        raise RuntimeError("caiu no meio")

    monkeypatch.setattr(disparo, "cobrar", cai)
    out = await disparo.disparar(sp(1, 9, 1))
    assert (out["disparadas"], out["falhas"]) == (1, 1)
    assert await _ultimo(db, t) == sp(1, 9)
    monkeypatch.setattr(disparo, "cobrar", cobrar)
    assert (await disparo.disparar(sp(1, 9, 6)))["disparadas"] == 0
    assert _Threema.envios == []


@pytest.mark.asyncio
async def test_uma_tarefa_que_quebra_nao_derruba_as_outras(db: AsyncSession, c, monkeypatch):
    ruim = await _tarefa(db, c, contas=("kia",), texto="Ruim")
    await _tarefa(db, c, contas=("atlas",), texto="Boa")
    cobrar = disparo.cobrar

    async def talvez_quebre(tarefa, **kw):
        if tarefa.id == ruim.id:
            raise RuntimeError("quebrou")
        return await cobrar(tarefa, **kw)

    monkeypatch.setattr(disparo, "cobrar", talvez_quebre)
    out = await disparo.disparar(sp(1, 9, 1))
    assert (out["disparadas"], out["cobradas"], out["falhas"]) == (2, 1, 1)
    assert list(await _linhas(db)) == ["atlas"]


# ------------------------------------------------------------------ cobrança (M-220 item 3)


@pytest.mark.asyncio
async def test_equipe_das_contas_o_exemplo_do_pedido(db: AsyncSession, c):
    """Celular, Amazon, as 5 contas, 1x sem fim de semana, "Threema · equipe das contas"."""
    t = await _tarefa(db, c)
    out = await disparo.disparar(sp(1, 9, 1))
    assert out["cobradas"] == 1
    # Um destinatário por vez, pelo remetente do catálogo.
    assert {ctx for ctx, _, _ in _Threema.envios} == {CATALOGO[K.TABELA_PRECOS_TAREFA].remetente}
    equipe1 = f"Tarefa: {TAREFA}\n\nEquipe 1 · Amazon: kia, vortan"
    equipe2 = f"Tarefa: {TAREFA}\n\nEquipe 2 · Amazon: atlas, nexus, VR"
    assert _mensagens() == {
        ("HEISEN01",): equipe1,
        ("LONDRE01",): equipe1,
        ("ISRAEL01",): equipe2,
    }  # marrocos (equipe 3) nada; paris (sem Threema) e antigo (suspenso) fora

    linhas = await _linhas(db)
    assert set(linhas) == set(CINCO)
    assert len({x.lote_id for x in linhas.values()}) == 1
    assert {x.executada_em for x in linhas.values()} == {sp(1, 9, 1)}
    for nome in ("kia", "vortan"):
        assert linhas[nome].resumo == "Cobrança enviada à Equipe 1 (heisenberg, londres)"
        assert linhas[nome].equipes == [1]
    for nome in ("atlas", "nexus", "VR"):
        assert linhas[nome].resumo == "Cobrança enviada à Equipe 2 (israel)"
        assert linhas[nome].equipes == [2]
    for x in linhas.values():
        assert (x.erro, x.erro_detalhe, x.modo, x.tarefa_id) == (False, None, "equipe", t.id)
        assert (x.plataforma, x.tarefa, x.segment_id) == ("amazon", TAREFA, c["celular"].id)
    assert await _alertas(db) == []


@pytest.mark.asyncio
async def test_o_nome_da_equipe_e_o_do_cadastro(db: AsyncSession, c):
    """M-943: a mensagem, o Resumo e o "ninguém da …" levam o Nome lido no disparo; quem recebe e
    a ordem (pelo número) não mudam."""
    await db.execute(text("UPDATE equipes SET nome = 'Londres' WHERE id = 102"))
    await db.execute(text("UPDATE equipes SET nome = 'Zona Sul' WHERE id = 101"))
    await db.commit()
    await _tarefa(db, c)
    await disparo.disparar(sp(1, 9, 1))
    equipe1 = f"Tarefa: {TAREFA}\n\nZona Sul · Amazon: kia, vortan"
    equipe2 = f"Tarefa: {TAREFA}\n\nLondres · Amazon: atlas, nexus, VR"
    assert _mensagens() == {
        ("HEISEN01",): equipe1,
        ("LONDRE01",): equipe1,
        ("ISRAEL01",): equipe2,
    }
    linhas = await _linhas(db)
    assert linhas["kia"].resumo == "Cobrança enviada à Zona Sul (heisenberg, londres)"
    assert linhas["atlas"].resumo == "Cobrança enviada à Londres (israel)"
    assert (linhas["kia"].equipes, linhas["atlas"].equipes) == ([1], [2])


def test_o_nome_da_equipe_nas_linhas_e_o_numero_fora_do_cadastro():
    """Com o centro no meio e sem a lista (ou com o número fora dela), o texto de antes."""
    contas = [
        svc.ContaDaTarefa(
            id=uuid.uuid4(), nome="kia", plataforma="amazon", equipes=(2, 1, 7), centro="Celular"
        ),
        svc.ContaDaTarefa(id=uuid.uuid4(), nome="solta", plataforma="amazon", equipes=()),
    ]
    cadastro = [
        {"id": 102, "numero": 2, "nome": "Aurora"},
        {"id": 101, "numero": 1, "nome": "Londres"},
    ]
    assert disparo.linhas_da_cobranca(contas, cadastro=cadastro) == [
        "Londres · Amazon: kia",
        "Aurora · Amazon: kia",
        "Equipe 7 · Amazon: kia",
        "Equipe — · Amazon: solta",
    ]
    assert disparo.linhas_da_cobranca(contas, com_centro=True, cadastro=cadastro)[0] == (
        "Londres · Celular · Amazon: kia"
    )
    assert disparo.linhas_da_cobranca(contas)[:2] == [
        "Equipe 1 · Amazon: kia",
        "Equipe 2 · Amazon: kia",
    ]
    parte = disparo._Parte("7", contas, "", [], equipe=7, recebeu=["israel"])
    assert parte.enviada() == "à equipe 7 (israel)"


@pytest.mark.asyncio
async def test_usuario_escolhido_recebe_uma_mensagem_com_todas_as_linhas(db: AsyncSession, c):
    await _tarefa(db, c, contas=(*CINCO, "solta"), tipo="usuario", usuario=c["admin"])
    await disparo.disparar(sp(1, 9, 1))
    assert _mensagens() == {
        ("HEISEN01",): (
            f"Tarefa: {TAREFA}\n"
            "\n"
            "Equipe 1 · Amazon: kia, vortan\n"
            "Equipe 2 · Amazon: atlas, nexus, VR\n"
            "Equipe — · Amazon: solta"
        )
    }
    linhas = await _linhas(db)
    assert {x.resumo for x in linhas.values()} == {"Cobrança enviada a heisenberg"}
    assert {(x.erro, x.modo) for x in linhas.values()} == {(False, "usuario")}
    assert linhas["solta"].equipes == []
    assert await _alertas(db) == []


@pytest.mark.asyncio
async def test_conta_sem_equipe_vai_ao_sino_dos_administradores(db: AsyncSession, c):
    t = await _tarefa(db, c, contas=("kia", "solta"))
    await disparo.disparar(sp(1, 9, 1))
    # Só a equipe 1 recebe, só com a conta dela; "solta" não vai a ninguém pelo Threema.
    assert set(_mensagens().values()) == {f"Tarefa: {TAREFA}\n\nEquipe 1 · Amazon: kia"}
    linhas = await _linhas(db)
    assert linhas["kia"].erro is False
    solta = linhas["solta"]
    assert (solta.resumo, solta.erro) == ("Não cobrada: conta sem equipe", True)

    (sino,) = await _alertas(db, AlertType.GENERIC)
    assert sino.escopo == "adm"
    assert sino.title == "Threema: ninguém recebe 'Vendas › Tarefas'"
    assert sino.message == (
        f"Não cobrada: conta sem equipe\nTarefa: {TAREFA}\n\nEquipe — · Amazon: solta"
    )
    assert sino.payload["tarefa_id"] == str(t.id)
    (aviso,) = await _alertas(db, AlertType.TABELA_PRECOS_MELHORIA)
    assert (aviso.escopo, aviso.equipe) == ("adm", None)
    assert aviso.dedupe_key == svc.chave_aviso_melhoria(solta.id)


@pytest.mark.asyncio
async def test_equipe_sem_threema_nao_chama_o_envio(db: AsyncSession, c):
    """Ninguém da equipe 2 com Threema válido: nada vai ao Threema (a lista vazia cairia na
    padrão do servidor), só o sino dos administradores; as 3 contas ficam "Não cobrada"."""
    israel = await db.get(User, c["israel"].id)
    israel.threema = "X"  # inválido (e o paris, também da equipe 2, não tem)
    await db.commit()
    await _tarefa(db, c, vezes=2)
    await disparo.disparar(sp(1, 9, 1))
    assert {d for _, _, ds in _Threema.envios for d in ds} == {"HEISEN01", "LONDRE01"}
    linhas = await _linhas(db)
    for nome in ("atlas", "nexus", "VR"):
        assert linhas[nome].resumo == "Não cobrada: ninguém da Equipe 2 tem Threema"
        assert linhas[nome].erro is True
    assert linhas["kia"].erro is False
    (sino,) = await _alertas(db, AlertType.GENERIC)
    assert sino.escopo == "adm"
    assert sino.message.startswith("Não cobrada: ninguém da Equipe 2 tem Threema\nTarefa: ")
    assert "Equipe 2 · Amazon: atlas, nexus, VR" in sino.message
    avisos = await _alertas(db, AlertType.TABELA_PRECOS_MELHORIA)
    # Por linha: só o dos administradores.
    # M-823 (Eduardo 12/12/2026): o Gerente é só do administrador
    # (até 12/12 ia também o pessoal do israel, equipe 2 com o ver da Tabela).
    assert sorted((a.conta, a.escopo, str(a.user_id)) for a in avisos) == sorted(
        (conta, "adm", "None") for conta in ("atlas", "nexus", "VR")
    )
    # O sino "ninguém recebe" é um por tarefa, equipe e dia: o disparo das 21:00 não repete
    # (o aviso "Escreva a melhoria" é por linha: mais 3 linhas, 3 avisos).
    await disparo.disparar(sp(1, 21, 1))
    assert len(await _alertas(db, AlertType.GENERIC)) == 1
    assert len(await _alertas(db, AlertType.TABELA_PRECOS_MELHORIA)) == 6


@pytest.mark.asyncio
async def test_usuario_sem_threema_so_o_sino(db: AsyncSession, c):
    await _tarefa(db, c, contas=("kia",), tipo="usuario", usuario=c["admin"])
    admin = await db.get(User, c["admin"].id)
    admin.threema = None  # perdeu o Threema depois de escolhido
    await db.commit()
    await disparo.disparar(sp(1, 9, 1))
    assert _Threema.envios == []
    linha = (await _linhas(db))["kia"]
    assert (linha.resumo, linha.erro) == ("Não cobrada: heisenberg sem Threema", True)
    (sino,) = await _alertas(db, AlertType.GENERIC)
    assert sino.message.startswith("Não cobrada: heisenberg sem Threema\n")


@pytest.mark.asyncio
async def test_conta_arquivada_fica_de_fora_e_sem_contas_nada(db: AsyncSession, c):
    t = await _tarefa(db, c, contas=("kia", "velha"))
    await disparo.disparar(sp(1, 9, 1))
    assert list(await _linhas(db)) == ["kia"]
    # Tarefa sem nenhuma conta que valha: nada a cobrar, mas o horário é gravado.
    vazia = await _tarefa(db, c, contas=("velha",))
    _Threema.envios.clear()
    assert (await disparo.disparar(sp(2, 9, 1)))["cobradas"] == 2
    assert {tuple(d) for _, _, d in _Threema.envios} == {("HEISEN01",), ("LONDRE01",)}
    assert await _ultimo(db, vazia) == sp(2, 9)
    assert t is not None


@pytest.mark.asyncio
async def test_desligado_no_cadastro_nao_manda_e_o_resumo_mostra_o_erro(db: AsyncSession, c):
    """Desligado em Cadastros › Envios Threema: nenhuma mensagem (o `forcar_para` passaria
    por cima do Ligado), e o disparo fica no Resumo, uma linha por conta, "Não cobrada" com
    erro "Sim" (a configuração), como pede a M-221 item 2."""
    await semeado(db, K.TABELA_PRECOS_TAREFA, ativo=False)
    t = await _tarefa(db, c, contas=("kia", "atlas"))
    plataforma = await _tarefa(db, c, tipo="plataforma")
    out = await disparo.disparar(sp(1, 9, 1))
    assert (out["desligadas"], out["plataforma"], out["cobradas"]) == (1, 1, 0)
    assert _Threema.envios == []
    linhas = await _linhas(db)
    assert set(linhas) == {"kia", "atlas"}
    for x in linhas.values():
        assert (x.resumo, x.erro, x.tarefa_id) == (
            "Não cobrada: envio desligado em Cadastros › Threema",
            True,
            t.id,
        )
    # O pedido da melhoria vai (kia: ADM; atlas: ADM); o "ninguém recebe" não (não falta Threema
    # a ninguém).
    # M-823 (Eduardo 12/12/2026): o Gerente é só do administrador
    # (até 12/12 iam também londres e "so tabela" na kia e israel na atlas: 5).
    avisos = await _alertas(db, AlertType.TABELA_PRECOS_MELHORIA)
    assert sorted((a.conta, a.escopo, str(a.user_id)) for a in avisos) == [
        ("atlas", "adm", "None"),
        ("kia", "adm", "None"),
    ]
    assert await _alertas(db, AlertType.GENERIC) == []
    for x in (t, plataforma):
        assert await _ultimo(db, x) == sp(1, 9)


# ------------------------------------------------------------------ Resumo e aviso (M-221)


@pytest.mark.asyncio
async def test_envio_ao_israel_falha_o_exemplo_do_resumo(db: AsyncSession, c):
    _Threema.falham = {"ISRAEL01"}
    await _tarefa(db, c)
    await disparo.disparar(sp(1, 9, 1))
    linhas = await _linhas(db)
    for nome in ("kia", "vortan"):
        assert linhas[nome].resumo == "Cobrança enviada à Equipe 1 (heisenberg, londres)"
        assert linhas[nome].erro is False
    for nome in ("atlas", "nexus", "VR"):
        x = linhas[nome]
        assert (x.resumo, x.erro) == ("Não cobrada: o envio pelo Threema falhou", True)
        assert x.erro_detalhe == "não recebeu: israel"

    # O aviso: uma vez por linha com erro, só para os administradores (um aviso ADM).
    # M-823 (Eduardo 12/12/2026): o Gerente é só do administrador
    # (até 12/12 ia também à equipe GRAVADA (2) — o israel, num aviso pessoal, com a mesma chave).
    avisos = await _alertas(db, AlertType.TABELA_PRECOS_MELHORIA)
    assert sorted(a.dedupe_key for a in avisos) == sorted(
        svc.chave_aviso_melhoria(linhas[n].id) for n in ("atlas", "nexus", "VR")
    )
    atlas = [a for a in avisos if a.conta == "atlas"]
    assert sorted((a.escopo, str(a.user_id)) for a in atlas) == [("adm", "None")]
    for a in atlas:
        assert a.title == "Escreva a melhoria"
        assert a.message == f"Amazon · atlas · {TAREFA}"
        assert (a.equipe, a.integration_id, a.plataforma) == (None, None, "amazon")
        assert a.payload["link"] == "/pricing/resumo?dept=celular"
        assert a.payload["resumo_id"] == str(linhas["atlas"].id)
    # O sino "ninguém recebe" é só de quem não tem Threema: o envio que falhou não acende.
    assert await _alertas(db, AlertType.GENERIC) == []

    async def ve(u: User) -> list[str]:
        u = await db.get(User, u.id)
        clausula = await alertas_cerca.clausula_visivel(db, u)
        rows = await db.execute(
            select(Alert.conta).where(clausula, Alert.type == AlertType.TABELA_PRECOS_MELHORIA)
        )
        return sorted(rows.scalars())

    assert await ve(c["admin"]) == ["VR", "atlas", "nexus"]  # um de cada
    # M-823 (Eduardo 12/12/2026): o Gerente é só do administrador:
    # o israel, da equipe da linha, não vê mais o aviso (até 12/12 via).
    assert await ve(c["israel"]) == []
    assert await ve(c["londres"]) == []
    # Sem equipe e sem acesso à Tabela de Preços: o aviso de equipe ele veria; este, não.
    tag = uuid.uuid4().hex[:6]
    fora = User(open_id=f"email:fora-{tag}@davinci-test.com", email=f"fora-{tag}@davinci-test.com")
    db.add(fora)
    await db.commit()
    assert await ve(fora) == []
    # Sem equipe, com a Tabela (paris): vê o Resumo inteiro, mas não é da equipe da conta.
    assert await ve(c["sem_threema"]) == []

    # Uma vez por erro: gravar o aviso de novo não duplica.
    assert await disparo.avisar_melhoria(db, linhas["atlas"], departamento="celular") == 0
    await db.commit()
    assert len(await _alertas(db, AlertType.TABELA_PRECOS_MELHORIA)) == 3


@pytest.mark.asyncio
async def test_melhoria_escrita_tira_o_aviso_do_sino(
    db: AsyncSession, c, client: AsyncClient, auth_as
):
    _Threema.falham = {"ISRAEL01"}
    await _tarefa(db, c, contas=("atlas",))
    await disparo.disparar(sp(1, 9, 1))
    linha = (await _linhas(db))["atlas"]
    # M-823 (Eduardo 12/12/2026): o Gerente é só do administrador:
    # só o ADM (até 12/12, ADM e israel).
    assert len(await _alertas(db, AlertType.TABELA_PRECOS_MELHORIA)) == 1
    # O israel, da equipe da linha, não escreve mais a melhoria (até 12/12 escrevia): 403, e o
    # aviso fica.
    auth_as(c["israel"])
    r = await client.patch(
        f"/api/pricing/resumo/{linha.id}/melhoria", json={"melhoria": "Conferir o Threema"}
    )
    assert (r.status_code, r.json()["detail"]) == (403, {"code": "admin_only"})
    assert len(await _alertas(db, AlertType.TABELA_PRECOS_MELHORIA)) == 1
    auth_as(c["admin"])
    r = await client.patch(
        f"/api/pricing/resumo/{linha.id}/melhoria", json={"melhoria": "Conferir o Threema"}
    )
    assert r.status_code == 200, r.text
    assert await _alertas(db, AlertType.TABELA_PRECOS_MELHORIA) == []


@pytest.mark.asyncio
async def test_alguem_da_equipe_nao_recebeu_e_erro(db: AsyncSession, c):
    _Threema.falham = {"HEISEN01"}
    await _tarefa(db, c, contas=("kia",))
    await disparo.disparar(sp(1, 9, 1))
    kia = (await _linhas(db))["kia"]
    assert kia.resumo == "Cobrança enviada à Equipe 1 (londres)"
    assert (kia.erro, kia.erro_detalhe) == (True, "não recebeu: heisenberg")
    # Só o dos administradores.
    # M-823 (Eduardo 12/12/2026): o Gerente é só do administrador
    # (até 12/12 iam também, pessoais, a equipe 1 que via a Tabela de Preços: londres e
    # "so tabela", com ou sem Threema).
    avisos = await _alertas(db, AlertType.TABELA_PRECOS_MELHORIA)
    assert sorted((a.conta, a.escopo, str(a.user_id)) for a in avisos) == [
        ("kia", "adm", "None")
    ]


@pytest.mark.asyncio
async def test_envio_quebrado_configuracao_ou_rede(db: AsyncSession, c):
    _Threema.erro = threema.ThreemaConfigError("threema_gateway_id_missing")
    await _tarefa(db, c, contas=("kia", "atlas"))
    await disparo.disparar(sp(1, 9, 1))
    linhas = await _linhas(db)
    for x in linhas.values():
        assert (x.resumo, x.erro) == ("Não cobrada: o envio pelo Threema falhou", True)
        assert "threema_gateway_id_missing" in x.erro_detalhe
    # kia: ADM; atlas: ADM.
    # M-823 (Eduardo 12/12/2026): o Gerente é só do administrador
    # (até 12/12 iam também londres e "so tabela" na kia e israel na atlas: 5).
    avisos = await _alertas(db, AlertType.TABELA_PRECOS_MELHORIA)
    assert sorted((a.conta, a.escopo) for a in avisos) == [("atlas", "adm"), ("kia", "adm")]


@pytest.mark.asyncio
async def test_conta_de_duas_equipes_vai_nas_duas_e_avisa_uma_vez_cada(db: AsyncSession, c):
    from app.models import Integration, IntegrationPlatform
    from app.security.cipher import encrypt_json

    integ = Integration(
        user_id=c["admin"].id,
        platform=IntegrationPlatform.AMAZON,
        name="kia",
        credentials=encrypt_json({"access_token": "x"}),
    )
    db.add(integ)
    await db.flush()
    db.add(
        StoreInfo(
            user_id=c["admin"].id,
            platform="amazon",
            account_name="kia2",
            sales_team=102,
            integration_id=integ.id,
        )
    )
    conta = await db.get(PricingAccount, c["contas"]["kia"].id)
    conta.integration_id = integ.id
    await db.commit()
    _Threema.falham = {"ISRAEL01"}
    await _tarefa(db, c, contas=("kia",))
    await disparo.disparar(sp(1, 9, 1))
    assert _mensagens() == {
        ("HEISEN01",): f"Tarefa: {TAREFA}\n\nEquipe 1 · Amazon: kia",
        ("LONDRE01",): f"Tarefa: {TAREFA}\n\nEquipe 1 · Amazon: kia",
        ("ISRAEL01",): f"Tarefa: {TAREFA}\n\nEquipe 2 · Amazon: kia",
    }
    kia = (await _linhas(db))["kia"]
    assert kia.equipes == [1, 2]
    assert kia.resumo == "Cobrança enviada à Equipe 1 (heisenberg, londres)"
    assert (kia.erro, kia.erro_detalhe) == (True, "não recebeu: israel")
    # Uma vez por erro: o dos administradores (o admin vê um só).
    # M-823 (Eduardo 12/12/2026): o Gerente é só do administrador
    # (até 12/12 ia também um para cada pessoa das duas equipes que via a linha: londres,
    # "so tabela" e israel).
    avisos = await _alertas(db, AlertType.TABELA_PRECOS_MELHORIA)
    assert {a.dedupe_key for a in avisos} == {svc.chave_aviso_melhoria(kia.id)}
    assert sorted((a.escopo, str(a.user_id)) for a in avisos) == [("adm", "None")]
    admin = await db.get(User, c["admin"].id)
    assert await alertas_cerca.contar_nao_lidos(db, admin) == 1


@pytest.mark.asyncio
async def test_gravar_resultados_uma_conta_nao_desfaz_as_outras(db: AsyncSession, c):
    """O ponto de gravação dos robôs de "Direto na plataforma": cada conta isolada."""
    t = await _tarefa(db, c, tipo="plataforma")
    contas = {x.nome: x for x in await svc.contas_do_departamento(db, c["celular"].id)}
    fantasma = svc.ContaDaTarefa(id=uuid.uuid4(), nome="fantasma", plataforma="amazon")
    quando = sp(1, 9, 1)
    gravadas = await disparo.gravar_resultados(
        t,
        executada_em=quando,
        resultados=[
            disparo.ResultadoDaConta(contas["kia"], True, "Preço corrigido"),
            disparo.ResultadoDaConta(fantasma, True, "não grava (conta que não existe)"),
            disparo.ResultadoDaConta(contas["atlas"], False, "Anúncio pausado", "http 500"),
        ],
    )
    assert [g.conta for g in gravadas] == ["kia", "atlas"]
    linhas = await _linhas(db)
    assert set(linhas) == {"kia", "atlas"}
    assert linhas["kia"].lote_id == linhas["atlas"].lote_id
    assert (linhas["kia"].modo, linhas["kia"].resumo, linhas["kia"].erro) == (
        "plataforma",
        "Preço corrigido",
        False,
    )
    assert (linhas["atlas"].erro, linhas["atlas"].erro_detalhe) == (True, "http 500")
    # M-823 (Eduardo 12/12/2026): o Gerente é só do administrador
    # (até 12/12 ia também o pessoal do israel, equipe 2).
    avisos = await _alertas(db, AlertType.TABELA_PRECOS_MELHORIA)
    assert sorted((a.conta, a.escopo, str(a.user_id)) for a in avisos) == [
        ("atlas", "adm", "None"),
    ]


# ------------------------------------------------------------------ um item por linha (M-346)

# O exemplo do pedido (03/12, Celular, tarefa ads), gravado numa linha só.
ADS = (
    "ads 1.ativar de acordo com % estipulado para todos os produtos estipulados "
    "2.excluir de produtos que nao existem "
    "3.verificar se esta dentro do % proposto de gasto, se tiver verificar se aumentar o "
    "valor a gastar vai aumentar as vendas."
)
ADS_ITENS = [
    "ads",
    "1. ativar de acordo com % estipulado para todos os produtos estipulados",
    "2. excluir de produtos que nao existem",
    "3. verificar se esta dentro do % proposto de gasto, se tiver verificar se aumentar o "
    "valor a gastar vai aumentar as vendas.",
]
ADS_TEXTO = "Tarefa: " + "\n".join(ADS_ITENS)


def test_itens_da_tarefa_numa_linha_so():
    itens = disparo.itens_da_tarefa
    assert itens(ADS) == ADS_ITENS
    assert itens(
        "cupom 1.fazer cupom de 10%, limitado a R$3,00, refazer 15 dias antes do fim"
    ) == ["cupom", "1. fazer cupom de 10%, limitado a R$3,00, refazer 15 dias antes do fim"]
    # Sem números: o texto inteiro.
    assert itens(TAREFA) == [TAREFA]
    # Começa pelo número.
    assert itens("1.ativar 2.excluir") == ["1. ativar", "2. excluir"]
    # Números que não são itens ficam no texto.
    for texto in (
        "subir 2.5% o preço",
        "limitado a R$3,00",
        "vender 1.000 unidades",
        "conferir até 03.12.2026",
        "fazer 2. revisão sem o primeiro",
    ):
        assert itens(texto) == [texto]
    assert itens("ads 2.5% 1.000 R$3,00 03.12.2026 1.ativar 2.excluir") == [
        "ads 2.5% 1.000 R$3,00 03.12.2026",
        "1. ativar",
        "2. excluir",
    ]
    # Fora de ordem: só quebra no esperado.
    assert itens("x 2.a 1.b 3.c") == ["x 2.a", "1. b 3.c"]
    # De 1 a 10.
    lista = "lista " + " ".join(f"{n}.item{n}" for n in range(1, 11))
    assert itens(lista) == ["lista", *(f"{n}. item{n}" for n in range(1, 11))]
    # "1.ativar", "1. ativar" e "1.   ativar" saem iguais.
    assert itens("1.ativar") == itens("1. ativar") == itens("1.   ativar") == ["1. ativar"]


def test_itens_da_tarefa_com_quebras():
    itens = disparo.itens_da_tarefa
    assert itens("ads\n1.ativar\r\n\r\n   2. excluir   \r3.verificar\n\n") == [
        "ads",
        "1. ativar",
        "2. excluir",
        "3. verificar",
    ]
    # Com quebra, cada linha é um item: nada é quebrado por dentro.
    assert itens("ads 1.a 2.b\nfim") == ["ads 1.a 2.b", "fim"]
    assert itens("2.5% de desconto\n1.000 peças") == ["2.5% de desconto", "1.000 peças"]
    # Vazio: nada.
    assert itens("") == []
    assert itens(" \n \r\n ") == []


def test_texto_da_cobranca_uma_linha_em_branco_antes_das_equipes():
    contas = [
        svc.ContaDaTarefa(id=uuid.uuid4(), nome="kia", plataforma="amazon", equipes=(1,)),
        svc.ContaDaTarefa(id=uuid.uuid4(), nome="atlas", plataforma="amazon", equipes=(2,)),
    ]
    assert disparo.texto_da_cobranca(ADS, contas) == (
        f"{ADS_TEXTO}\n\nEquipe 1 · Amazon: kia\nEquipe 2 · Amazon: atlas"
    )
    assert disparo.texto_da_cobranca(ADS, contas, equipe=2) == (
        f"{ADS_TEXTO}\n\nEquipe 2 · Amazon: atlas"
    )
    assert disparo.texto_da_cobranca("1.ativar", contas, equipe=1) == (
        "Tarefa: 1. ativar\n\nEquipe 1 · Amazon: kia"
    )
    # Só espaços: a mensagem de antes (sem a linha em branco).
    vazio = " " * 2
    assert disparo.texto_da_cobranca(vazio, contas, equipe=1) == (
        f"Tarefa: {vazio}\nEquipe 1 · Amazon: kia"
    )


def test_tarefa_numa_linha_no_sino():
    numa = disparo.tarefa_numa_linha
    assert numa("ads\n1. ativar\r\n\r\n  2. excluir") == "ads 1. ativar 2. excluir"
    assert numa("a \r b") == "a b"
    # Sem quebra: idêntico (não separa nem põe espaço depois do número).
    assert numa("ads 1.ativar  2.excluir") == "ads 1.ativar  2.excluir"
    assert numa(TAREFA) == TAREFA


@pytest.mark.asyncio
async def test_cobranca_por_equipe_um_item_por_linha(db: AsyncSession, c):
    await _tarefa(db, c, texto=ADS)
    await disparo.disparar(sp(1, 9, 1))
    equipe1 = f"{ADS_TEXTO}\n\nEquipe 1 · Amazon: kia, vortan"
    equipe2 = f"{ADS_TEXTO}\n\nEquipe 2 · Amazon: atlas, nexus, VR"
    assert _mensagens() == {
        ("HEISEN01",): equipe1,
        ("LONDRE01",): equipe1,
        ("ISRAEL01",): equipe2,
    }
    for msg in _mensagens().values():
        # Uma linha em branco só, logo antes da primeira linha de equipe.
        assert msg.count("\n\n") == 1
        assert msg.split("\n\n")[1].startswith("Equipe ")
    # O Resumo guarda o texto como foi gravado.
    assert {x.tarefa for x in (await _linhas(db)).values()} == {ADS}


@pytest.mark.asyncio
async def test_cobranca_de_um_usuario_um_item_por_linha(db: AsyncSession, c):
    await _tarefa(
        db, c, contas=(*CINCO, "solta"), tipo="usuario", usuario=c["admin"], texto=ADS
    )
    await disparo.disparar(sp(1, 9, 1))
    assert _mensagens() == {
        ("HEISEN01",): (
            f"{ADS_TEXTO}\n"
            "\n"
            "Equipe 1 · Amazon: kia, vortan\n"
            "Equipe 2 · Amazon: atlas, nexus, VR\n"
            "Equipe — · Amazon: solta"
        )
    }


@pytest.mark.asyncio
async def test_tarefa_com_quebra_resumo_igual_e_sino_numa_linha(db: AsyncSession, c):
    texto = "ads\n1. ativar\r\n2.excluir"
    _Threema.falham = {"ISRAEL01"}
    await _tarefa(db, c, contas=("atlas",), texto=texto)
    await disparo.disparar(sp(1, 9, 1))
    assert _mensagens() == {
        ("ISRAEL01",): "Tarefa: ads\n1. ativar\n2. excluir\n\nEquipe 2 · Amazon: atlas"
    }
    linha = (await _linhas(db))["atlas"]
    assert linha.tarefa == texto  # a cópia do Resumo, com as quebras
    avisos = await _alertas(db, AlertType.TABELA_PRECOS_MELHORIA)
    # M-823 (Eduardo 12/12/2026): o Gerente é só do administrador
    # (até 12/12: ADM e israel).
    assert len(avisos) == 1
    for a in avisos:
        assert a.message == "Amazon · atlas · ads 1. ativar 2.excluir"
        assert a.dedupe_key == svc.chave_aviso_melhoria(linha.id)


@pytest.mark.asyncio
async def test_separacao_com_erro_sai_a_mensagem_de_antes(db: AsyncSession, c, monkeypatch):
    def quebra(texto):
        raise RuntimeError("quebrou")

    monkeypatch.setattr(disparo, "itens_da_tarefa", quebra)
    await _tarefa(db, c, contas=("kia",), texto="ads 1.ativar 2.excluir")
    out = await disparo.disparar(sp(1, 9, 1))
    assert (out["cobradas"], out["falhas"]) == (1, 0)
    antes = "Tarefa: ads 1.ativar 2.excluir\nEquipe 1 · Amazon: kia"
    assert _mensagens() == {("HEISEN01",): antes, ("LONDRE01",): antes}
    assert (await _linhas(db))["kia"].erro is False


def test_o_worker_confere_a_cada_5_minutos():
    from app import worker

    por_nome = {c.name: c for c in worker.WorkerSettings.cron_jobs}
    tique = por_nome["cron:precos_tarefas_disparo"]
    assert tique.minute == {0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55}
    assert tique.run_at_startup is False
    assert "cron:precos_resumo_limpeza" in por_nome


# ------------------------------------------------------------------ centros de custo (M-501)
#
# A tarefa com mais de um centro: a cobrança usa as contas de todos e cita o centro; com um
# centro só, o texto é o de antes, letra por letra. A linha do Resumo vai para o centro da CONTA
# e o link do sino também.


@pytest_asyncio.fixture
async def ce(db: AsyncSession, c) -> dict[str, Any]:
    """O cenário do disparo com contas também no Eletro, nas MESMAS lojas das do Celular (como
    na produção): kia (equipe 1), atlas (equipe 2) e solta (sem equipe), além da eletro1
    (equipe 1)."""

    def conta(nome: str, base: str) -> PricingAccount:
        return PricingAccount(
            user_id=c["admin"].id,
            name=nome,
            platform=PricingPlatform.AMAZON,
            segment_id=c["eletro"].id,
            commission=Decimal("0.14"),
            store_info_id=c["contas"][base].store_info_id,
        )

    novas = {"kia_e": conta("kia", "kia"), "atlas_e": conta("atlas", "atlas")}
    novas["solta_e"] = conta("solta", "solta")
    db.add_all(novas.values())
    await db.commit()
    c["contas"].update(novas)
    return c


async def _tarefa_nos_centros(
    db: AsyncSession, c: dict, centros: tuple[str, ...] = ("celular", "eletro"), **kw
) -> PricingTarefa:
    """A tarefa de `_tarefa` (segment_id = Celular, o primeiro A–Z) com os centros gravados."""
    t = await _tarefa(db, c, **kw)
    db.add_all(PricingTarefaCentro(tarefa_id=t.id, segment_id=c[n].id) for n in centros)
    await db.commit()
    return t


async def _linhas_por_centro(db: AsyncSession) -> dict[tuple[str, str], PricingTarefaResumo]:
    """As linhas do Resumo por (conta, slug do centro gravado): a kia do Celular e a do Eletro
    têm o mesmo nome."""
    await db.commit()
    from app.models import Segment

    slug = dict((await db.execute(select(Segment.id, Segment.slug))).all())
    stmt = select(PricingTarefaResumo).execution_options(populate_existing=True)
    return {(r.conta, slug.get(r.segment_id)): r for r in (await db.execute(stmt)).scalars()}


@pytest.mark.asyncio
async def test_m501_cobranca_com_dois_centros_cita_o_centro(db: AsyncSession, ce):
    """(e) Celular e Eletro: as contas dos dois, e o nome do centro em cada linha."""
    c = ce
    await _tarefa_nos_centros(
        db, c, contas=("kia", "vortan", "atlas", "kia_e", "atlas_e", "eletro1")
    )
    out = await disparo.disparar(sp(1, 9, 1))
    assert (out["cobradas"], out["falhas"]) == (1, 0)
    equipe1 = (
        f"Tarefa: {TAREFA}\n\n"
        "Equipe 1 · Celular · Amazon: kia, vortan\n"
        "Equipe 1 · Eletro · Amazon: eletro1, kia"
    )
    equipe2 = (
        f"Tarefa: {TAREFA}\n\nEquipe 2 · Celular · Amazon: atlas\nEquipe 2 · Eletro · Amazon: atlas"
    )
    assert _mensagens() == {
        ("HEISEN01",): equipe1,
        ("LONDRE01",): equipe1,
        ("ISRAEL01",): equipe2,
    }
    linhas = await _linhas_por_centro(db)
    assert set(linhas) == {
        ("kia", "celular"),
        ("vortan", "celular"),
        ("atlas", "celular"),
        ("kia", "eletro"),
        ("atlas", "eletro"),
        ("eletro1", "eletro"),
    }
    assert len({x.lote_id for x in linhas.values()}) == 1
    assert linhas[("kia", "eletro")].resumo == "Cobrança enviada à Equipe 1 (heisenberg, londres)"
    assert linhas[("atlas", "eletro")].resumo == "Cobrança enviada à Equipe 2 (israel)"
    assert {x.erro for x in linhas.values()} == {False}


@pytest.mark.asyncio
async def test_m501_usuario_escolhido_com_dois_centros_e_duas_plataformas(db: AsyncSession, ce):
    """Uma mensagem só, para o usuário: equipe, centro e plataforma, cada um A–Z."""
    c = ce
    await _tarefa_nos_centros(
        db,
        c,
        contas=("kia", "mega", "atlas", "kia_e", "solta_e"),
        plataformas=("amazon", "shopee"),
        tipo="usuario",
        usuario=c["admin"],
    )
    await disparo.disparar(sp(1, 9, 1))
    assert _mensagens() == {
        ("HEISEN01",): (
            f"Tarefa: {TAREFA}\n"
            "\n"
            "Equipe 1 · Celular · Amazon: kia\n"
            "Equipe 1 · Celular · Shopee: mega\n"
            "Equipe 1 · Eletro · Amazon: kia\n"
            "Equipe 2 · Celular · Amazon: atlas\n"
            "Equipe — · Eletro · Amazon: solta"
        )
    }


@pytest.mark.asyncio
async def test_m501_um_centro_texto_igual_ao_de_hoje(
    db: AsyncSession, ce, client: AsyncClient, auth_as
):
    """(e) Com UM centro, a mensagem é a de antes da M-501, letra por letra — com a tarefa
    criada pela rota (centro gravado em pricing_tarefa_centros) e com a de `segment_ids`."""
    c = ce
    auth_as(c["admin"])
    for corpo in (
        {"segment_id": str(c["celular"].id)},
        {"segment_ids": [str(c["celular"].id)]},
    ):
        r = await client.post(
            "/api/pricing/tarefas",
            json={
                **corpo,
                "plataformas": ["amazon"],
                "conta_ids": [str(c["contas"][n].id) for n in (*CINCO, "solta")],
                "tarefa": TAREFA,
                "vezes_por_dia": 1,
                "cobranca_tipo": "usuario" if "segment_ids" in corpo else "equipe",
                "cobranca_usuario_id": str(c["admin"].id) if "segment_ids" in corpo else None,
            },
        )
        assert r.status_code == 201, r.text
    await db.execute(text("UPDATE pricing_tarefas SET criado_em = :q"), {"q": sp(30, 8, mes=11)})
    await db.commit()
    await disparo.disparar(sp(1, 9, 1))
    # As mesmas frases de `test_equipe_das_contas_o_exemplo_do_pedido` e de
    # `test_usuario_escolhido_recebe_uma_mensagem_com_todas_as_linhas` (antes da M-501).
    por_texto = sorted(t for _, t, _ in _Threema.envios)
    assert por_texto == sorted(
        [
            "Tarefa: Corrigir os anúncios com pendência no DaVinci\n\n"
            "Equipe 1 · Amazon: kia, vortan",
            "Tarefa: Corrigir os anúncios com pendência no DaVinci\n\n"
            "Equipe 1 · Amazon: kia, vortan",
            "Tarefa: Corrigir os anúncios com pendência no DaVinci\n\n"
            "Equipe 2 · Amazon: atlas, nexus, VR",
            "Tarefa: Corrigir os anúncios com pendência no DaVinci\n"
            "\n"
            "Equipe 1 · Amazon: kia, vortan\n"
            "Equipe 2 · Amazon: atlas, nexus, VR\n"
            "Equipe — · Amazon: solta",
        ]
    )
    # O texto sem centro, com as contas que já sabem o centro delas: igual ao de antes.
    contas = await svc.contas_dos_centros(db, [c["celular"].id])
    assert all(x.centro == "Celular" for x in contas)
    sem_centro = [
        svc.ContaDaTarefa(id=x.id, nome=x.nome, plataforma=x.plataforma, equipes=x.equipes)
        for x in contas
    ]
    assert disparo.texto_da_cobranca(TAREFA, contas) == disparo.texto_da_cobranca(
        TAREFA, sem_centro
    )


@pytest.mark.asyncio
async def test_m501_resumo_e_sino_no_centro_da_conta(
    db: AsyncSession, ce, client: AsyncClient, auth_as
):
    """(f) Cada linha nova no centro da SUA conta (não o da tarefa) e o link do sino com o
    centro da conta; a linha antiga não muda."""
    c = ce
    israel = await db.get(User, c["israel"].id)
    israel.threema = "X"  # a equipe 2 fica sem ninguém com Threema
    antiga = PricingTarefaResumo(
        lote_id=uuid.uuid4(),
        conta_id=c["contas"]["atlas_e"].id,
        segment_id=c["celular"].id,  # como o código de antes gravava: o centro da tarefa
        plataforma="amazon",
        conta="atlas",
        tarefa=TAREFA,
        equipes=[2],
        executada_em=sp(30, 9, mes=11),
        modo="equipe",
        resumo="Cobrança enviada à equipe 2 (israel)",
    )
    db.add(antiga)
    await db.commit()
    t = await _tarefa_nos_centros(db, c, contas=("atlas", "kia_e", "atlas_e", "solta_e"))
    await disparo.disparar(sp(1, 9, 1))

    linhas = await _linhas_por_centro(db)
    novas = {k: v for k, v in linhas.items() if v.id != antiga.id}
    assert set(novas) == {
        ("atlas", "celular"),
        ("kia", "eletro"),
        ("atlas", "eletro"),
        ("solta", "eletro"),
    }
    assert {k: (v.segment_id, v.tarefa_id) for k, v in novas.items()} == {
        ("atlas", "celular"): (c["celular"].id, t.id),
        ("kia", "eletro"): (c["eletro"].id, t.id),
        ("atlas", "eletro"): (c["eletro"].id, t.id),
        ("solta", "eletro"): (c["eletro"].id, t.id),
    }
    # A linha antiga fica onde estava.
    velha = await db.get(PricingTarefaResumo, antiga.id, populate_existing=True)
    assert velha.segment_id == c["celular"].id

    # O aviso "Escreva a melhoria": o link no centro da conta da linha.
    slug_da_linha = {str(v.id): k[1] for k, v in novas.items()}
    avisos = await _alertas(db, AlertType.TABELA_PRECOS_MELHORIA)
    assert {a.payload["resumo_id"] for a in avisos} == {
        str(novas[k].id) for k in (("atlas", "celular"), ("atlas", "eletro"), ("solta", "eletro"))
    }
    for a in avisos:
        assert a.payload["link"] == f"/pricing/resumo?dept={slug_da_linha[a.payload['resumo_id']]}"
    # O sino "ninguém recebe": a parte só do Eletro (solta) vai ao Eletro; a da equipe 2, com
    # contas dos dois centros, vai ao primeiro da tarefa (Celular).
    sinos = {a.dedupe_key.rsplit(":", 1)[1]: a for a in await _alertas(db, AlertType.GENERIC)}
    assert set(sinos) == {"2", "sem_equipe"}
    assert sinos["sem_equipe"].payload["link"] == "/pricing/resumo?dept=eletro"
    assert sinos["2"].payload["link"] == "/pricing/resumo?dept=celular"
    assert "Equipe 2 · Celular · Amazon: atlas\nEquipe 2 · Eletro · Amazon: atlas" in (
        sinos["2"].message
    )

    # A rota do Resumo filtra pelo centro gravado: cada linha no Resumo do centro dela.
    auth_as(c["admin"])

    async def resumo(dept: str) -> list[tuple[str, str]]:
        r = await client.get("/api/pricing/resumo", params={"dept": dept})
        assert r.status_code == 200, r.text
        return sorted((x["conta"], x["executada_em"][:10]) for x in r.json()["linhas"])

    hoje = "2026-12-01"
    assert await resumo("eletro") == [("atlas", hoje), ("kia", hoje), ("solta", hoje)]
    assert await resumo("celular") == [("atlas", "2026-11-30"), ("atlas", hoje)]
