"""A API da tela `/atendimento`.

- permissão `atendimento` (view lê, edit responde, delete apaga) e escopo
  por equipe pela loja da conversa;
- a fila com filtros e paginação por `antes_de`, misturando as DMs do
  Instagram (só leitura);
- o detalhe traz mensagens, sugestão, pedido e se dá para enviar AGORA;
- responder: trava → 409, texto reprovado → 422, simulador → 200;
- modo `auto` (e as categorias que saem sozinhas) só admin liga;
- manual (regras), respostas prontas (modelos), sincronizar e métricas.

Validador, contexto e IA são de outros lotes: entram falsos, pelo contrato.
"""

from __future__ import annotations

import sys
import types
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import worker_pool
from app.config import get_settings
from app.models import (
    AtendimentoAutomacaoRegistro,
    AtendimentoAvaliacao,
    AtendimentoCanal,
    AtendimentoConversa,
    AtendimentoMensagem,
    AtendimentoPedidoComprador,
    AtendimentoRascunho,
    BlingOrder,
    DmConversa,
    DmMensagem,
    Integration,
    IntegrationPlatform,
    User,
    UserRole,
)
from app.models.pricing import StoreInfo
from app.redis_client import redis
from app.routers import atendimento as rota
from app.security.cipher import encrypt_json
from app.services.atendimento import contexto, gravar, ia, validador
from app.services.atendimento.constantes import (
    MOTIVO_AFILIADO_SO_PESSOA,
    MOTIVO_TUTA_SEM_ENVIO,
    MOTIVO_ZAP_SEM_ENVIO,
)

URL = "/api/atendimento"
AGORA = datetime.now(UTC)
# M-959 (16/12/2026): a Caixa do Atendimento pelo grupo.
PODE_TUDO = {"atendimento": {"view": True, "edit": True}, "atendimento_caixa": {"view": True}}


# ─────────────── falsos (contratos dos outros lotes) ───────────────


@pytest.fixture(autouse=True)
def _permissao_fina(monkeypatch):
    """A caixa está SÓ ADMIN por enquanto (rota.SO_ADMIN, 30/09/2026). Os
    testes daqui usam não-admin com o recurso `atendimento` porque cobrem a
    permissão fina (view/edit/delete, equipe, `auto` só admin), que volta a
    valer quando a caixa abrir para a equipe. A trava de admin tem os testes
    dela em test_atendimento_so_admin.py."""
    monkeypatch.setattr(rota, "SO_ADMIN", False)


@pytest.fixture(autouse=True)
def _cerebro_falso(monkeypatch):
    def normalizar(texto: str, *, plataforma: str, canal: str) -> str:
        return " ".join((texto or "").split())

    def validar(texto: str, *, plataforma: str, canal: str, origem: str) -> list[str]:
        return ["Contato fora da loja (WhatsApp)."] if "whatsapp" in texto.lower() else (
            [] if texto.strip() else ["Resposta vazia."]
        )

    async def contexto_da_conversa(session, conversa):
        return {
            "pedido": {"numero": "123", "numeroloja": conversa.pedido_marketplace},
            "logistica": None,
            "chamados": [],
            "devolucoes": [],
        }

    monkeypatch.setattr(validador, "normalizar", normalizar)
    monkeypatch.setattr(validador, "validar", validar)
    monkeypatch.setattr(contexto, "contexto_da_conversa", contexto_da_conversa)


@pytest.fixture(autouse=True)
def _chaves(monkeypatch):
    s = get_settings()
    for nome in (
        "atendimento_leitura_ativa",
        "atendimento_envio_ativo",
        "atendimento_ia_ativa",
        "atendimento_auto_ativo",
        "atendimento_alerta_prazos",
        "atendimento_simulador",
    ):
        monkeypatch.setattr(s, nome, False)
    return s


@pytest.fixture
async def pessoa(make_user, auth_as) -> User:
    u = await make_user(permissions=PODE_TUDO)
    auth_as(u)
    return u


@pytest.fixture
def manual_sem_conflito(monkeypatch):
    """O `manual.py` falso (outro lote), pelo contrato: nada bate com nada.

    Os testes daqui são do CRUD e da trava do automático; a conferência de
    conflito tem os seus em test_atendimento_parte2_api.py.
    """
    modulo = types.ModuleType(rota._MANUAL)

    async def conflitos_da_regra(session, regra_dados, ignorar_id=None):
        return []

    async def conflitos_existentes(session):
        return []

    async def categorias_ativas(session):
        return [{"id": c, "nome": c} for c in ("rastreio", "outro")]

    modulo.conflitos_da_regra = conflitos_da_regra
    modulo.conflitos_existentes = conflitos_existentes
    modulo.categorias_ativas = categorias_ativas
    monkeypatch.setitem(sys.modules, rota._MANUAL, modulo)
    return modulo


# ─────────────── fábrica ───────────────


async def _loja(
    db: AsyncSession, dono: User, nome: str = "kfa", modo: str = "observar"
) -> tuple[Integration, AtendimentoCanal]:
    integ = Integration(
        user_id=dono.id,
        platform=IntegrationPlatform.SHOPEE,
        name=nome,
        credentials=encrypt_json({"access_token": "t"}),
    )
    db.add(integ)
    await db.flush()
    canal = AtendimentoCanal(
        integration_id=integ.id, plataforma="shopee", canal="chat", modo=modo, status="ok"
    )
    db.add(canal)
    await db.commit()
    return integ, canal


async def _conversa(
    db: AsyncSession,
    integ: Integration,
    canal: AtendimentoCanal,
    externo_id: str,
    *,
    cliente_ha: timedelta,
    loja_ha: timedelta | None = None,
    pedido: str | None = None,
    nome: str = "Comprador",
) -> AtendimentoConversa:
    conversa, _ = await gravar.upsert_conversa(
        db,
        canal=canal,
        integration=integ,
        plataforma="shopee",
        canal_nome="chat",
        externo_id=externo_id,
        pedido_marketplace=pedido,
        comprador_nome=nome,
    )
    await gravar.gravar_mensagem(
        db,
        conversa,
        externo_id=f"{externo_id}-c",
        autor="cliente",
        texto=f"pergunta {externo_id}",
        enviada_em=AGORA - cliente_ha,
    )
    if loja_ha is not None:
        await gravar.gravar_mensagem(
            db,
            conversa,
            externo_id=f"{externo_id}-l",
            autor="loja",
            texto=f"resposta {externo_id}",
            enviada_em=AGORA - loja_ha,
        )
    await db.commit()
    return conversa


async def _rascunho(db: AsyncSession, conversa: AtendimentoConversa, **campos):
    r = AtendimentoRascunho(
        conversa_id=conversa.id,
        texto=campos.pop("texto", "Seu pedido saiu hoje."),
        categoria="rastreio",
        confianca=0.9,
        precisa_humano=False,
        **campos,
    )
    db.add(r)
    await db.commit()
    await db.refresh(r)
    return r


async def _fila(db, make_user):
    """Cinco conversas da Shopee (SLA 12 h), uma em cada situação da fila."""
    dono = await make_user()
    integ, canal = await _loja(db, dono)
    fila = {
        "respondida": await _conversa(
            db, integ, canal, "D", cliente_ha=timedelta(hours=1), loja_ha=timedelta(minutes=30)
        ),
        "aguardando": await _conversa(db, integ, canal, "A", cliente_ha=timedelta(hours=3)),
        "vencendo": await _conversa(db, integ, canal, "C", cliente_ha=timedelta(hours=11)),
        "vencida": await _conversa(
            db, integ, canal, "B", cliente_ha=timedelta(hours=13), pedido="250925XYZ"
        ),
        "fechada": await _conversa(db, integ, canal, "E", cliente_ha=timedelta(hours=5)),
    }
    fila["fechada"].situacao = "fechada"
    await gravar.recalcular_conversa(db, fila["fechada"])
    await db.commit()
    await _rascunho(db, fila["aguardando"])
    return integ, canal, fila


def _ids(resposta) -> list[str]:
    return [i["id"] for i in resposta.json()["itens"]]


# ─────────────── permissão ───────────────


async def test_sem_permissao_e_403(client, make_user, auth_as, db):
    auth_as(await make_user())
    r = await client.get(f"{URL}/conversas")
    assert r.status_code == 403
    assert r.json()["detail"]["resource"] == "atendimento"

    auth_as(await make_user(permissions={"atendimento": {"view": True}}))
    assert (await client.get(f"{URL}/conversas")).status_code == 200
    r = await client.post(f"{URL}/conversas/{uuid4()}/responder", json={"texto": "oi"})
    assert r.status_code == 403
    r = await client.post(f"{URL}/regras", json={"quando": "a", "faca": "b"})
    assert r.status_code == 403


# ─────────────── lista ───────────────


async def test_menu_filtrar_e_bolinha_de_pendentes(client, db, make_user, pessoa):
    """01/10/2026: Todas / Falta responder + menu Filtrar, como o Duoke.

    "automatica" = esperando, mas só a resposta automática falou depois do
    comprador; pré/pós-venda pelo canal e pelo pedido; e a bolinha
    (`pendentes`) conta as mensagens do comprador desde a última resposta de
    verdade — a automática não zera.
    """
    integ, canal, fila = await _fila(db, make_user)
    ids = {k: str(v.id) for k, v in fila.items()}
    f = await _conversa(db, integ, canal, "F", cliente_ha=timedelta(minutes=40))
    await gravar.gravar_mensagem(
        db, f, externo_id="F-c2", autor="cliente", texto="alô?",
        enviada_em=AGORA - timedelta(minutes=35),
    )
    await gravar.gravar_mensagem(
        db, f, externo_id="F-auto", autor="loja",
        texto="Olá, a sua mensagem foi recebida. Há mais mensagens neste momento",
        enviada_em=AGORA - timedelta(minutes=25),
    )
    await db.commit()
    ids["auto"] = str(f.id)

    async def filtro(nome: str) -> list[str]:
        resposta = await client.get(f"{URL}/conversas", params={"filtro": nome})
        assert resposta.status_code == 200
        return _ids(resposta)

    assert await filtro("automatica") == [ids["auto"]]
    # Desde 14/10/2026 o "Falta responder" é o do Duoke (`pendente.py`): a
    # resposta automática responde — e a conversa não está não lida. A FILA
    # continua esperando (o filtro "automatica" acima é dela).
    assert ids["auto"] not in await filtro("aguardando")
    assert await filtro("pre_venda") == [
        ids["auto"], ids["respondida"], ids["aguardando"], ids["vencendo"]
    ]
    assert await filtro("pos_venda") == [ids["vencida"]]

    itens = {i["id"]: i for i in (await client.get(f"{URL}/conversas")).json()["itens"]}
    assert itens[ids["auto"]]["pendentes"] == 2
    assert itens[ids["auto"]]["nao_lidas"] == 0  # o "não lida" da plataforma zerou
    assert itens[ids["aguardando"]]["pendentes"] == 1
    assert itens[ids["respondida"]]["pendentes"] == 0
    detalhe = (await client.get(f"{URL}/conversas/{ids['auto']}")).json()
    assert detalhe["conversa"]["pendentes"] == 2


async def test_lista_filtros_e_paginacao(client, db, make_user, pessoa):
    _integ, _canal, fila = await _fila(db, make_user)
    ids = {k: str(v.id) for k, v in fila.items()}

    r = await client.get(f"{URL}/conversas")
    assert r.status_code == 200
    # Mais recente primeiro; a fechada (resolvida) sai de "todas".
    assert _ids(r) == [ids["respondida"], ids["aguardando"], ids["vencendo"], ids["vencida"]]
    assert r.json()["proximo"] is None
    item = r.json()["itens"][1]
    assert item["tem_rascunho"] is True
    assert item["aguardando_resposta"] is True
    assert item["somente_leitura"] is False
    assert item["ultima_mensagem_resumo"] == "pergunta A"

    async def filtro(nome: str) -> list[str]:
        resposta = await client.get(f"{URL}/conversas", params={"filtro": nome})
        assert resposta.status_code == 200
        return _ids(resposta)

    # "Falta responder" pelo PRAZO mais curto (01/10/2026), não pela recência.
    assert await filtro("aguardando") == [ids["vencida"], ids["vencendo"], ids["aguardando"]]
    assert await filtro("vencendo") == [ids["vencendo"]]
    assert await filtro("vencidas") == [ids["vencida"]]
    assert await filtro("com_rascunho") == [ids["aguardando"]]
    assert await filtro("fechadas") == [ids["fechada"]]
    assert await filtro("minhas") == []

    r = await client.get(f"{URL}/conversas", params={"q": "250925xyz"})
    assert _ids(r) == [ids["vencida"]]
    r = await client.get(f"{URL}/conversas", params={"plataforma": "ml"})
    assert _ids(r) == []

    # Paginação por `antes_de`.
    r1 = await client.get(f"{URL}/conversas", params={"limite": 2})
    assert _ids(r1) == [ids["respondida"], ids["aguardando"]]
    proximo = r1.json()["proximo"]
    assert proximo is not None
    r2 = await client.get(f"{URL}/conversas", params={"limite": 2, "antes_de": proximo})
    assert _ids(r2) == [ids["vencendo"], ids["vencida"]]
    assert r2.json()["proximo"] is None

    # "Falta responder": a página seguinte vem pelo cursor do PRAZO.
    p1 = await client.get(f"{URL}/conversas", params={"filtro": "aguardando", "limite": 2})
    assert _ids(p1) == [ids["vencida"], ids["vencendo"]]
    cursor = p1.json()["proximo"]
    assert cursor.startswith("prazo:") and cursor.endswith(f"|{ids['vencendo']}")
    p2 = await client.get(
        f"{URL}/conversas", params={"filtro": "aguardando", "limite": 2, "antes_de": cursor}
    )
    assert (_ids(p2), p2.json()["proximo"]) == ([ids["aguardando"]], None)
    # Cursor da outra ordem (ou lixo) não vira página errada: 422.
    for errado in (proximo, "prazo:lixo|x", "prazo:", "ontem"):
        r = await client.get(
            f"{URL}/conversas",
            params={"filtro": "aguardando" if errado == proximo else "todas", "antes_de": errado},
        )
        assert (r.status_code, r.json()["detail"]["code"]) == (422, "cursor_invalido"), errado

    r = await client.get(f"{URL}/conversas", params={"filtro": "qualquer"})
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "filtro_invalido")


async def test_paginacao_nao_parte_empate_de_horario(client, db, make_user, pessoa):
    """Relógio em segundos: duas conversas no mesmo segundo não podem se perder no corte."""
    dono = await make_user()
    integ, canal = await _loja(db, dono)
    x = await _conversa(db, integ, canal, "X", cliente_ha=timedelta(hours=1))
    y = await _conversa(db, integ, canal, "Y", cliente_ha=timedelta(hours=2))
    z = await _conversa(db, integ, canal, "Z", cliente_ha=timedelta(hours=2))
    assert y.ultima_mensagem_em == z.ultima_mensagem_em

    r1 = await client.get(f"{URL}/conversas", params={"limite": 2})
    assert _ids(r1) == [str(x.id)]
    r2 = await client.get(
        f"{URL}/conversas", params={"limite": 2, "antes_de": r1.json()["proximo"]}
    )
    assert sorted(_ids(r2)) == sorted([str(y.id), str(z.id)])
    assert r2.json()["proximo"] is None


# ─────────────── detalhe ───────────────


async def test_detalhe_traz_a_barrada_com_texto_para_a_caixa(
    client, db, make_user, pessoa, _chaves
):
    """16/11/2026 (o Eduardo: "se tivesse sido barrado, escrever a sugestão ali pelo menos na
    mensagem pra se corrigir, arrumar e anotar no banco"): a BARRADA com texto vem para a caixa
    de resposta (a tela a escreve na mensagem); a barrada sem texto, não."""
    _integ, _canal, fila = await _fila(db, make_user)
    c = fila["aguardando"]
    rascunho = (
        await db.execute(
            select(AtendimentoRascunho).where(AtendimentoRascunho.conversa_id == c.id)
        )
    ).scalar_one()
    rascunho.status, rascunho.texto = "bloqueado", None
    await db.commit()
    assert (await client.get(f"{URL}/conversas/{c.id}")).json()["rascunho"] is None
    rascunho.texto = "Seu pedido saiu hoje."
    await db.commit()
    d = (await client.get(f"{URL}/conversas/{c.id}")).json()
    assert (d["rascunho"]["texto"], d["rascunho"]["status"]) == (
        "Seu pedido saiu hoje.",
        "bloqueado",
    )
    # A pessoa manda a partir dela: conta como o envio da sugestão (o par e o banco).
    from app.services.atendimento import enviar

    m = AtendimentoMensagem(
        conversa_id=c.id,
        externo_id="envio-da-barrada",
        autor="loja",
        origem="davinci_humano",
        tipo="texto",
        texto="Seu pedido saiu hoje.",
        enviada_em=datetime.now(UTC),
        status="enviada",
    )
    db.add(m)
    await db.flush()
    await enviar._avaliar_rascunho(
        db,
        c,
        m,
        rascunho=rascunho,
        texto_digitado="Seu pedido saiu hoje.",
        user=pessoa,
        origem="davinci_humano",
    )
    await db.commit()
    av = (await db.execute(select(AtendimentoAvaliacao))).scalar_one()
    assert av.acao == "enviou_igual" and av.rascunho_id == rascunho.id
    assert rascunho.status == "enviado"


async def test_detalhe_com_rascunho_contexto_e_envio(client, db, make_user, pessoa, _chaves):
    _integ, canal, fila = await _fila(db, make_user)
    c = fila["aguardando"]

    r = await client.get(f"{URL}/conversas/{c.id}")
    assert r.status_code == 200
    d = r.json()
    assert d["conversa"]["id"] == str(c.id)
    assert d["conversa"]["comprador_nome"] == "Comprador"
    assert [m["texto"] for m in d["mensagens"]] == ["pergunta A"]
    assert d["mensagens"][0]["autor"] == "cliente"
    assert d["mensagens"][0]["autor_nome"] == "Comprador"
    assert d["rascunho"]["texto"] == "Seu pedido saiu hoje."
    assert d["contexto"]["pedido"]["numero"] == "123"
    assert d["envio"] == {
        "pode_enviar": False,
        "motivo": "O envio pelo DaVinci está desligado (ATENDIMENTO_ENVIO_ATIVO).",
        "codigo": "envio_desligado",
        "limite_caracteres": 1000,
        "modo": "observar",
        "sla_horas": 12,
        "modo_observacao": True,
        # Só a reclamação do ML tem destinos (28/10/2026).
        "destinos": [],
    }

    _chaves.atendimento_envio_ativo = True
    d = (await client.get(f"{URL}/conversas/{c.id}")).json()
    assert (d["envio"]["pode_enviar"], d["envio"]["codigo"]) == (False, "canal_em_observacao")
    assert d["envio"]["modo_observacao"] is True

    canal.modo = "humano"
    await db.commit()
    d = (await client.get(f"{URL}/conversas/{c.id}")).json()
    assert d["envio"]["pode_enviar"] is True
    assert d["envio"]["modo"] == "humano"
    assert d["envio"]["modo_observacao"] is False

    assert (await client.get(f"{URL}/conversas/{uuid4()}")).status_code == 404
    assert (await client.get(f"{URL}/conversas/lixo")).status_code == 404


async def test_contexto_que_falha_nao_esconde_a_conversa(
    client, db, make_user, pessoa, monkeypatch
):
    _integ, _canal, fila = await _fila(db, make_user)

    async def quebra(session, conversa):
        raise RuntimeError("bling fora do ar")

    monkeypatch.setattr(contexto, "contexto_da_conversa", quebra)
    r = await client.get(f"{URL}/conversas/{fila['vencida'].id}")
    assert r.status_code == 200
    # As mesmas chaves do contexto vazio de verdade (inclusive `nota_fiscal`):
    # a tela não precisa distinguir "sem pedido" de "o contexto falhou".
    assert r.json()["contexto"] == contexto.vazio() == {
        "pedido": None,
        "logistica": None,
        "chamados": [],
        "devolucoes": [],
        "nota_fiscal": None,
        "outras_perguntas": [],
        "reclamacoes": [],
        "avaliacoes": [],
    }


# ─────────────── responder ───────────────


async def test_responder_409_422_e_200(client, db, make_user, pessoa, _chaves):
    _integ, canal, fila = await _fila(db, make_user)
    c = fila["aguardando"]
    url = f"{URL}/conversas/{c.id}/responder"

    r = await client.post(url, json={"texto": "Seu pedido saiu."})
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "envio_desligado"

    _chaves.atendimento_envio_ativo = True
    _chaves.atendimento_simulador = True
    r = await client.post(url, json={"texto": "Seu pedido saiu."})
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "canal_em_observacao")

    canal.modo = "humano"
    await db.commit()
    r = await client.post(url, json={"texto": "me chama no whatsapp"})
    assert r.status_code == 422
    assert r.json()["detail"] == {
        "code": "texto_invalido",
        "detail": ["Contato fora da loja (WhatsApp)."],
    }

    rascunho = (
        await db.execute(
            select(AtendimentoRascunho).where(AtendimentoRascunho.conversa_id == c.id)
        )
    ).scalar_one()
    r = await client.post(
        url, json={"texto": "Seu pedido saiu hoje.", "rascunho_id": str(rascunho.id)}
    )
    assert r.status_code == 200
    m = r.json()["mensagem"]
    assert (m["status"], m["autor"], m["origem"]) == ("enviada", "loja", "davinci_humano")
    assert m["autor_nome"] == "—"
    assert m["texto"] == "Seu pedido saiu hoje."

    d = (await client.get(f"{URL}/conversas/{c.id}")).json()
    assert d["conversa"]["aguardando_resposta"] is False
    assert d["rascunho"] is None
    assert [x["autor"] for x in d["mensagens"]] == ["cliente", "loja"]
    av = (await db.execute(select(AtendimentoAvaliacao))).scalar_one()
    assert av.acao == "enviou_igual"


# ─────────────── PATCH conversa ───────────────


async def test_patch_conversa(client, db, make_user, pessoa):
    _integ, _canal, fila = await _fila(db, make_user)
    url = f"{URL}/conversas/{fila['aguardando'].id}"

    r = await client.patch(url, json={"atribuido_a": str(pessoa.id), "ia_pausada": True})
    assert r.status_code == 200
    c = r.json()["conversa"]
    assert (c["atribuido_a"], c["atribuido_a_nome"], c["ia_pausada"]) == (
        str(pessoa.id),
        "—",
        True,
    )
    r = await client.get(f"{URL}/conversas", params={"filtro": "minhas"})
    assert _ids(r) == [str(fila["aguardando"].id)]

    c = (await client.patch(url, json={"situacao": "fechada"})).json()["conversa"]
    assert (c["situacao"], c["aguardando_resposta"], c["prazo_resposta_em"]) == (
        "fechada",
        False,
        None,
    )
    c = (await client.patch(url, json={"situacao": "aberta"})).json()["conversa"]
    assert (c["situacao"], c["aguardando_resposta"]) == ("aberta", True)

    c = (await client.patch(url, json={"sem_resposta_necessaria": True})).json()["conversa"]
    assert (c["sem_resposta_necessaria"], c["aguardando_resposta"]) == (True, False)

    c = (await client.patch(url, json={"atribuido_a": None})).json()["conversa"]
    assert c["atribuido_a"] is None
    r = await client.patch(url, json={"atribuido_a": str(uuid4())})
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "usuario_inexistente")


# ─────────────── sugestão: pedir, descartar, avaliar ───────────────


async def test_pedir_rascunho(client, db, make_user, pessoa, _chaves, monkeypatch):
    _integ, _canal, fila = await _fila(db, make_user)
    c = fila["vencida"]
    url = f"{URL}/conversas/{c.id}/rascunho"

    r = await client.post(url)
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "ia_desligada")

    async def gerar(session, conversa, *, forcar=False):
        assert forcar is True
        r = AtendimentoRascunho(conversa_id=conversa.id, texto="Sugestão.", categoria="outro")
        session.add(r)
        await session.flush()
        return r

    monkeypatch.setattr(ia, "gerar_rascunho", gerar)
    _chaves.atendimento_ia_ativa = True
    r = await client.post(url)
    assert r.status_code == 200
    assert r.json()["rascunho"]["texto"] == "Sugestão."
    assert r.json()["motivo"] is None

    # Sem sugestão, a tela recebe o PORQUÊ (TELA-12), não só `rascunho: null`.
    async def nada(session, conversa, *, forcar=False):
        return None

    async def motivo(session, conversa):
        return "provedor_falhou"

    monkeypatch.setattr(ia, "gerar_rascunho", nada)
    monkeypatch.setattr(ia, "motivo_sem_rascunho", motivo)
    r = await client.post(url)
    assert r.status_code == 200
    assert r.json() == {"rascunho": None, "motivo": "provedor_falhou"}


async def test_descartar_e_avaliar(client, db, make_user, pessoa):
    _integ, _canal, fila = await _fila(db, make_user)
    r_pend = (
        await db.execute(
            select(AtendimentoRascunho).where(
                AtendimentoRascunho.conversa_id == fila["aguardando"].id
            )
        )
    ).scalar_one()

    # Pendente também se avalia (modo observação: nada sai pelo DaVinci) —
    # com a ação `observou`, que nunca vira exemplo para a IA.
    r = await client.post(f"{URL}/rascunhos/{r_pend.id}/avaliacao", json={"nota": "ok"})
    assert r.status_code == 200
    assert (r.json()["avaliacao"]["acao"], r.json()["avaliacao"]["nota"]) == ("observou", "ok")

    r = await client.post(
        f"{URL}/rascunhos/{r_pend.id}/descartar", json={"motivo": "prometeu prazo"}
    )
    assert r.status_code == 200
    assert r.json()["rascunho"]["status"] == "descartado"
    r = await client.post(f"{URL}/rascunhos/{r_pend.id}/descartar", json={"motivo": "de novo"})
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "rascunho_nao_pendente")

    r = await client.post(
        f"{URL}/rascunhos/{r_pend.id}/avaliacao",
        json={"nota": "erro", "correcao": "Nunca prometa prazo."},
    )
    assert r.status_code == 200
    av = r.json()["avaliacao"]
    assert (av["acao"], av["motivo"], av["nota"], av["correcao"]) == (
        "descartou",
        "prometeu prazo",
        "erro",
        "Nunca prometa prazo.",
    )

    # Sugestão enviada pelo automático (sem avaliação): a nota da pessoa cria a linha.
    auto = await _rascunho(db, fila["respondida"], status="enviado")
    r = await client.post(f"{URL}/rascunhos/{auto.id}/avaliacao", json={"nota": "ok"})
    assert r.status_code == 200
    assert (r.json()["avaliacao"]["acao"], r.json()["avaliacao"]["nota"]) == ("enviou_igual", "ok")

    r = await client.post(f"{URL}/rascunhos/{uuid4()}/avaliacao", json={"nota": "ok"})
    assert r.status_code == 404


# ─────────────── canais ───────────────


async def test_canal_modo_auto_so_admin(client, db, make_user, auth_as, pessoa):
    _integ, canal = await _loja(db, await make_user())
    url = f"{URL}/canais/{canal.id}"

    r = await client.patch(url, json={"modo": "humano"})
    assert (r.status_code, r.json()["modo"]) == (200, "humano")
    r = await client.patch(url, json={"modo": "auto"})
    assert (r.status_code, r.json()["detail"]["code"]) == (403, "so_admin")
    r = await client.patch(url, json={"auto_categorias": ["rastreio"]})
    assert (r.status_code, r.json()["detail"]["code"]) == (403, "so_admin")
    r = await client.patch(url, json={"modo": "qualquer"})
    assert r.status_code == 422

    auth_as(await make_user(role=UserRole.ADMIN))
    r = await client.patch(url, json={"modo": "auto", "auto_categorias": ["reembolso"]})
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "categoria_so_humano")
    r = await client.patch(
        url, json={"modo": "auto", "auto_categorias": ["nota_fiscal", "rastreio", "rastreio"]}
    )
    assert r.status_code == 200
    assert (r.json()["modo"], r.json()["auto_categorias"]) == ("auto", ["rastreio", "nota_fiscal"])

    # Não-admin pode DESLIGAR o automático.
    auth_as(pessoa)
    r = await client.patch(url, json={"modo": "copiloto"})
    assert (r.status_code, r.json()["modo"]) == (200, "copiloto")

    lista = (await client.get(f"{URL}/canais")).json()
    assert [(c["conta"], c["sla_horas"], c["limite_caracteres"]) for c in lista] == [
        ("kfa", 12, 1000)
    ]


# ─────────────── manual e respostas prontas ───────────────


async def test_regras_crud(client, make_user, auth_as, pessoa, manual_sem_conflito):
    r = await client.post(
        f"{URL}/regras",
        json={"quando": "perguntar do rastreio", "faca": "mande o {rastreio}", "plataforma": "ml"},
    )
    assert r.status_code == 201
    regra = r.json()
    assert (regra["plataforma"], regra["canal"], regra["ativa"]) == ("ml", None, True)
    assert regra["updated_at"] is not None
    # Sem tipo/categoria/prioridade (tela antiga): regra geral, como antes da parte 2.
    assert (regra["tipo"], regra["categoria"], regra["prioridade"], regra["em_conflito"]) == (
        "categoria",
        None,
        100,
        False,
    )

    r = await client.post(
        f"{URL}/regras", json={"quando": "x", "faca": "y", "plataforma": "ml", "canal": "chat"}
    )
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "canal_invalido")
    r = await client.post(f"{URL}/regras", json={"quando": "x", "faca": "y", "plataforma": "ebay"})
    assert r.status_code == 422

    r = await client.patch(
        f"{URL}/regras/{regra['id']}", json={"ativa": False, "plataforma": None}
    )
    assert (r.json()["ativa"], r.json()["plataforma"]) == (False, None)
    r = await client.patch(f"{URL}/regras/{regra['id']}", json={"quando": "  "})
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "quando_vazio")
    assert [x["id"] for x in (await client.get(f"{URL}/regras")).json()["regras"]] == [
        regra["id"]
    ]

    # Apagar exige `delete`.
    r = await client.delete(f"{URL}/regras/{regra['id']}")
    assert r.status_code == 403
    auth_as(await make_user(permissions={"atendimento": {"view": True, "delete": True}}))
    assert (await client.delete(f"{URL}/regras/{regra['id']}")).status_code == 204
    assert (await client.get(f"{URL}/regras")).json() == {"regras": [], "conflitos": []}


async def test_regras_dizem_quem_mexeu_por_ultimo(
    client, db, make_user, auth_as, manual_sem_conflito
):
    """O Manual do agente (13/11/2026) mostra "editada por Fulano em 12/11": o nome de quem
    criou ou mexeu por último (`atualizado_por`) vem no POST, no PATCH e no GET /regras."""
    from app.models.atendimento import AtendimentoRegra

    ana = await make_user(permissions=PODE_TUDO)
    ana.name = "Ana Inventada"
    await db.commit()
    auth_as(ana)
    criada = (
        await client.post(f"{URL}/regras", json={"quando": "q", "faca": "f", "categoria": "outro"})
    ).json()
    assert criada["atualizado_por_nome"] == "Ana Inventada"
    bia = await make_user(permissions=PODE_TUDO)  # sem nome no cadastro: "—", nunca o e-mail
    auth_as(bia)
    r = await client.patch(f"{URL}/regras/{criada['id']}", json={"faca": "outro texto"})
    assert r.status_code == 200 and r.json()["atualizado_por_nome"] == "—"
    # A regra sem autor (o importador do manual base): sem nome.
    db.add(AtendimentoRegra(quando="a", faca="b", categoria="rastreio"))
    await db.commit()
    lista = (await client.get(f"{URL}/regras")).json()["regras"]
    assert [(x["id"] == criada["id"], x["atualizado_por_nome"]) for x in lista] == [
        (True, "—"),
        (False, None),
    ]
    assert all(x["updated_at"] for x in lista)


async def test_modelos_crud(client, make_user, auth_as, pessoa):
    geral = (
        await client.post(f"{URL}/modelos", json={"titulo": "Obrigado", "texto": "Obrigado!"})
    ).json()
    shopee = (
        await client.post(
            f"{URL}/modelos",
            json={"titulo": "Prazo", "texto": "Envio em até 2 dias úteis.", "plataforma": "shopee",
                  "canal": "chat", "ordem": -1},
        )
    ).json()
    await client.post(
        f"{URL}/modelos", json={"titulo": "ML", "texto": "Olá!", "plataforma": "ml"}
    )

    todos = (await client.get(f"{URL}/modelos")).json()
    assert [m["titulo"] for m in todos] == ["Prazo", "ML", "Obrigado"]
    da_shopee = (await client.get(f"{URL}/modelos", params={"plataforma": "shopee"})).json()
    assert [m["id"] for m in da_shopee] == [shopee["id"], geral["id"]]

    r = await client.patch(f"{URL}/modelos/{geral['id']}", json={"ativo": False, "ordem": 5})
    assert (r.json()["ativo"], r.json()["ordem"]) == (False, 5)
    assert (await client.delete(f"{URL}/modelos/{geral['id']}")).status_code == 403
    auth_as(await make_user(permissions={"atendimento": {"view": True, "delete": True}}))
    assert (await client.delete(f"{URL}/modelos/{geral['id']}")).status_code == 204


# ─────────────── Instagram (só leitura) ───────────────


async def _dm(db: AsyncSession) -> DmConversa:
    c = DmConversa(conta="charlots_br", participante_id="178414", participante_nome="Maria")
    db.add(c)
    await db.flush()
    db.add_all(
        [
            DmMensagem(
                conversa_id=c.id,
                mid="m1",
                direcao="recebida",
                texto="tem na cor azul?",
                ocorrido_em=AGORA - timedelta(hours=2),
            ),
            # O que o robô TERIA dito (modo seco) não aparece.
            DmMensagem(
                conversa_id=c.id,
                direcao="enviada",
                texto="resposta seca",
                status="seco",
                ocorrido_em=AGORA - timedelta(minutes=110),
            ),
        ]
    )
    await db.commit()
    return c


async def test_instagram_aparece_so_leitura(client, db, make_user, pessoa):
    _integ, _canal, fila = await _fila(db, make_user)
    dm = await _dm(db)
    ig = f"ig:{dm.id}"

    r = await client.get(f"{URL}/conversas")
    ids = _ids(r)
    # Entre a respondida (30 min) e a aguardando (3 h), pela última mensagem (2 h).
    assert ids[:3] == [str(fila["respondida"].id), ig, str(fila["aguardando"].id)]
    item = next(i for i in r.json()["itens"] if i["id"] == ig)
    assert (item["plataforma"], item["somente_leitura"], item["aguardando_resposta"]) == (
        "instagram",
        True,
        True,
    )
    assert item["ultima_mensagem_resumo"] == "tem na cor azul?"
    assert _ids(await client.get(f"{URL}/conversas", params={"plataforma": "instagram"})) == [ig]
    assert _ids(await client.get(f"{URL}/conversas", params={"filtro": "com_rascunho"})) == [
        str(fila["aguardando"].id)
    ]

    d = (await client.get(f"{URL}/conversas/{ig}")).json()
    assert [m["texto"] for m in d["mensagens"]] == ["tem na cor azul?"]
    # A tela manda o id com encodeURIComponent (`ig%3A...`): chega igual.
    assert (await client.get(f"{URL}/conversas/ig%3A{dm.id}")).json()["conversa"]["id"] == ig
    assert d["envio"]["pode_enviar"] is False
    assert d["envio"]["codigo"] == "somente_leitura"
    assert d["conversa"]["comprador_id"] == "178414"

    r = await client.post(f"{URL}/conversas/{ig}/responder", json={"texto": "Temos sim!"})
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "somente_leitura")
    r = await client.patch(f"{URL}/conversas/{ig}", json={"situacao": "fechada"})
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "somente_leitura")

    # "Falta responder" pelo prazo: a DM (24 h desde a mensagem de 2 h atrás)
    # entra depois das da Shopee (12 h), em qualquer página.
    fila_prazo = [str(fila[k].id) for k in ("vencida", "vencendo", "aguardando")] + [ig]
    assert _ids(await client.get(f"{URL}/conversas", params={"filtro": "aguardando"})) == (
        fila_prazo
    )
    p1 = await client.get(f"{URL}/conversas", params={"filtro": "aguardando", "limite": 3})
    assert _ids(p1) == fila_prazo[:3]
    p2 = await client.get(
        f"{URL}/conversas",
        params={"filtro": "aguardando", "limite": 3, "antes_de": p1.json()["proximo"]},
    )
    assert (_ids(p2), p2.json()["proximo"]) == ([ig], None)
    # DM não tem etiqueta: some dos filtros por etiqueta.
    for params in ({"filtro": "pre_venda"}, {"etiqueta": "pre_venda"}):
        assert ig not in _ids(await client.get(f"{URL}/conversas", params=params)), params

    resumo = (await client.get(f"{URL}/resumo")).json()
    assert {
        "plataforma": "instagram",
        "aguardando": 1,
        "vencendo": 0,
        "vencidas": 0,
        "a_conferir": 0,
        "nao_lidas": 0,
        # 02/10/2026: o Direct é Mídia (RF7) — a DM não silenciada conta nela.
        "etiquetas": {"midia": 1},
        # (13/10/2026: o "E-mail sem vínculo" e os chips do site saíram do
        # /resumo com o e-mail — `separa_email`; os números: /email/contagens.)
        # 09/10/2026: a Caixa Humano — o Direct (sem IA) nunca entra nela.
        "humano": 0,
        # 14/10/2026: o número do Duoke — o Direct não tem o não lido da
        # plataforma, conta 1 por conversa esperando.
        "nao_lidas_duoke": 1,
        # 29/10/2026: o chat de afiliado é só da Shopee.
        "afiliados": 0,
        # 06/11/2026: a oferta do brinde é da Shopee e do TikTok.
        "aguardando_pagamento": 0,
        # 13/11/2026: "Precisa de ação" — o Direct (sem IA) não tem triagem.
        "precisa_acao": 0,
    } in resumo["plataformas"]


# ─────────────── escopo por equipe ───────────────


async def test_equipe_so_ve_as_proprias_lojas(client, db, make_user, auth_as):
    dono = await make_user()
    integ_a, canal_a = await _loja(db, dono, "loja-a")
    integ_b, canal_b = await _loja(db, dono, "loja-b")
    conv_a = await _conversa(db, integ_a, canal_a, "a1", cliente_ha=timedelta(hours=1))
    conv_b = await _conversa(db, integ_b, canal_b, "b1", cliente_ha=timedelta(hours=2))
    await _dm(db)
    db.add(
        StoreInfo(user_id=dono.id, platform="shopee", account_name="loja-a",
                  sales_team=101, integration_id=integ_a.id)
    )
    await db.commit()
    membro = await make_user(permissions=PODE_TUDO)
    membro.sales_teams = [101]
    await db.commit()
    auth_as(membro)

    assert _ids(await client.get(f"{URL}/conversas")) == [str(conv_a.id)]
    assert (await client.get(f"{URL}/conversas/{conv_b.id}")).status_code == 404
    assert [c["id"] for c in (await client.get(f"{URL}/canais")).json()] == [str(canal_a.id)]
    r = await client.post(f"{URL}/conversas/{conv_b.id}/responder", json={"texto": "oi"})
    assert r.status_code == 404
    resumo = (await client.get(f"{URL}/resumo")).json()
    assert [lj["conta"] for lj in resumo["lojas"]] == ["loja-a"]
    assert all(p["plataforma"] != "instagram" for p in resumo["plataformas"])


# ─────────────── resumo, sincronizar, métricas ───────────────


async def test_resumo(client, db, make_user, pessoa, _chaves):
    await _fila(db, make_user)
    _chaves.atendimento_simulador = True
    r = (await client.get(f"{URL}/resumo")).json()
    shopee = next(p for p in r["plataformas"] if p["plataforma"] == "shopee")
    assert (shopee["aguardando"], shopee["vencendo"], shopee["vencidas"]) == (3, 1, 1)
    assert {p["plataforma"] for p in r["plataformas"]} >= {"shopee", "ml", "tiktok", "amazon"}
    (loja,) = r["lojas"]
    assert (loja["conta"], loja["aguardando"], loja["vencidas"]) == ("kfa", 3, 1)
    assert [c["plataforma"] for c in r["canais"]] == ["shopee"]
    assert r["flags"]["simulador"] is True
    assert r["flags"]["envio_ativo"] is False


async def test_sincronizar_throttle_e_fila(client, pessoa, _chaves, monkeypatch):
    await redis.delete(rota.CHAVE_SINCRONIZAR)
    r = await client.post(f"{URL}/sincronizar")
    assert r.json() == {"enfileirado": False, "motivo": "leitura_desligada"}

    enfileirados: list[str] = []

    class _Pool:
        async def enqueue_job(self, nome, *args, **kwargs):
            enfileirados.append(nome)

    async def pool():
        return _Pool()

    monkeypatch.setattr(worker_pool, "get_arq_pool", pool)
    _chaves.atendimento_leitura_ativa = True
    try:
        assert (await client.post(f"{URL}/sincronizar")).json() == {
            "enfileirado": True,
            "motivo": None,
        }
        assert (await client.post(f"{URL}/sincronizar")).json() == {
            "enfileirado": False,
            "motivo": "recente",
        }
    finally:
        await redis.delete(rota.CHAVE_SINCRONIZAR)
    assert enfileirados == ["atendimento_sincronizar"]


async def test_metricas_basicas(client, db, make_user, pessoa):
    dono = await make_user()
    integ, canal = await _loja(db, dono)
    c = await _conversa(
        db, integ, canal, "m1", cliente_ha=timedelta(minutes=100), loja_ha=timedelta(minutes=70)
    )
    # Segundo turno do cliente, ainda no prazo e sem resposta: não conta no %.
    await gravar.gravar_mensagem(
        db,
        c,
        externo_id="m1-c2",
        autor="cliente",
        texto="e agora?",
        enviada_em=AGORA - timedelta(minutes=60),
    )
    await gravar.gravar_mensagem(
        db,
        c,
        externo_id="m1-c3",
        autor="cliente",
        texto="alô?",
        enviada_em=AGORA - timedelta(minutes=50),
    )
    r1 = await _rascunho(db, c, status="editado")
    db.add(AtendimentoAvaliacao(rascunho_id=r1.id, acao="editou", texto_final="x"))
    await db.commit()

    m = (await client.get(f"{URL}/metricas", params={"dias": 7})).json()
    assert m["dias"] == 7
    (loja,) = m["lojas"]
    assert (loja["conta"], loja["plataforma"]) == ("kfa", "shopee")
    assert (loja["recebidas"], loja["respondidas"]) == (2, 1)
    assert loja["mediana_primeira_resposta_min"] == pytest.approx(30.0, abs=0.2)
    assert loja["p90_primeira_resposta_min"] == pytest.approx(30.0, abs=0.2)
    assert loja["pct_no_prazo"] == 100.0
    assert m["ia"] == {
        "rascunhos": 1,
        "enviou_igual": 0,
        "editou": 1,
        "descartou": 0,
        "escreveu_do_zero": 0,
        "nota_ok": 0,
        "nota_erro": 0,
    }


# ─────────────── revisão de 25/09 ───────────────


async def test_envio_a_conferir_filtro_resumo_e_conferir(client, db, make_user, pessoa):
    """Resposta nossa em `revisar` (timeout, envio interrompido) conta como
    resposta — a conversa sai da fila para ninguém responder por cima —, mas
    tem que aparecer em algum lugar: selo, filtro "A conferir", contador. A
    pessoa confere na plataforma e diz se saiu."""
    _integ, _canal, fila = await _fila(db, make_user)
    c = fila["aguardando"]
    revisar = AtendimentoMensagem(
        conversa_id=c.id, autor="loja", origem="davinci_humano", texto="Seu pedido saiu.",
        status="revisar", erro="timeout",
    )
    db.add(revisar)
    await gravar.recalcular_conversa(db, c)
    await db.commit()
    assert c.aguardando_resposta is False

    r = await client.get(f"{URL}/conversas", params={"filtro": "a_conferir"})
    assert _ids(r) == [str(c.id)]
    assert r.json()["itens"][0]["envio_a_conferir"] is True
    todas = {i["id"]: i for i in (await client.get(f"{URL}/conversas")).json()["itens"]}
    assert todas[str(fila["vencida"].id)]["envio_a_conferir"] is False
    resumo = (await client.get(f"{URL}/resumo")).json()
    assert resumo["a_conferir"] == 1
    shopee = next(p for p in resumo["plataformas"] if p["plataforma"] == "shopee")
    assert shopee["a_conferir"] == 1
    d = (await client.get(f"{URL}/conversas/{c.id}")).json()
    assert d["conversa"]["envio_a_conferir"] is True

    # Não saiu: falhou, e a conversa volta para a fila.
    r = await client.post(f"{URL}/mensagens/{revisar.id}/conferir", json={"saiu": False})
    assert r.status_code == 200
    corpo = r.json()
    assert corpo["mensagem"]["status"] == "falhou"
    assert corpo["conversa"]["aguardando_resposta"] is True
    assert corpo["conversa"]["envio_a_conferir"] is False
    # Já conferida: não confere de novo.
    r = await client.post(f"{URL}/mensagens/{revisar.id}/conferir", json={"saiu": True})
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "mensagem_nao_revisar")

    # Saiu: vira enviada e a conversa segue respondida.
    outra = AtendimentoMensagem(
        conversa_id=c.id, autor="loja", origem="davinci_ia", texto="Já saiu.", status="revisar"
    )
    db.add(outra)
    await db.commit()
    corpo = (
        await client.post(f"{URL}/mensagens/{outra.id}/conferir", json={"saiu": True})
    ).json()
    assert corpo["mensagem"]["status"] == "enviada"
    assert corpo["conversa"]["aguardando_resposta"] is False
    await db.refresh(outra)
    assert outra.payload["conferido"]["saiu"] is True
    assert (await client.get(f"{URL}/resumo")).json()["a_conferir"] == 0

    r = await client.post(f"{URL}/mensagens/{uuid4()}/conferir", json={"saiu": True})
    assert r.status_code == 404


async def test_conferir_exige_edit_e_escopo(client, db, make_user, auth_as):
    dono = await make_user()
    integ, canal = await _loja(db, dono)
    c = await _conversa(db, integ, canal, "X", cliente_ha=timedelta(hours=1))
    m = AtendimentoMensagem(
        conversa_id=c.id, autor="loja", origem="davinci_humano", texto="oi", status="revisar"
    )
    db.add(m)
    await db.commit()
    auth_as(await make_user(permissions={"atendimento": {"view": True}}))
    r = await client.post(f"{URL}/mensagens/{m.id}/conferir", json={"saiu": True})
    assert r.status_code == 403


async def test_detalhe_aposenta_envio_preso(client, db, make_user, pessoa):
    """Envio morto no meio (deploy) com a leitura desligada: o detalhe o
    aposenta (vira `revisar`, "A conferir") em vez de mostrar "enviando…"
    para sempre com a caixa travada."""
    _integ, _canal, fila = await _fila(db, make_user)
    c = fila["aguardando"]
    preso = AtendimentoMensagem(
        conversa_id=c.id, autor="loja", origem="davinci_humano", texto="Olá", status="enviando"
    )
    db.add(preso)
    await db.commit()
    await db.execute(
        update(AtendimentoMensagem)
        .where(AtendimentoMensagem.id == preso.id)
        .values(created_at=AGORA - timedelta(hours=2))
    )
    await db.commit()
    d = (await client.get(f"{URL}/conversas/{c.id}")).json()
    loja = [m for m in d["mensagens"] if m["autor"] == "loja"]
    assert [(m["status"], m["erro"]) for m in loja] == [("revisar", "envio_interrompido")]
    assert d["conversa"]["envio_a_conferir"] is True


async def test_responder_com_ultima_vista_devolve_conversa_mudou(
    client, db, make_user, pessoa, _chaves
):
    _chaves.atendimento_envio_ativo = True
    _chaves.atendimento_simulador = True
    _integ, canal, fila = await _fila(db, make_user)
    canal.modo = "humano"
    await db.commit()
    c = fila["respondida"]  # a loja respondeu DEPOIS da pergunta do cliente
    vista = (
        await db.execute(
            select(AtendimentoMensagem).where(
                AtendimentoMensagem.conversa_id == c.id, AtendimentoMensagem.autor == "cliente"
            )
        )
    ).scalar_one()
    url = f"{URL}/conversas/{c.id}/responder"
    r = await client.post(url, json={"texto": "Oi!", "ultima_vista_id": str(vista.id)})
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "conversa_mudou")
    assert "fora do DaVinci" in r.json()["detail"]["detail"]
    r = await client.post(
        url, json={"texto": "Oi!", "ultima_vista_id": str(vista.id), "confirmar": True}
    )
    assert r.status_code == 200


async def test_patch_conversa_ocupada_pelo_sync_e_409(
    client, db, make_user, pessoa, monkeypatch
):
    import app.db as _db

    monkeypatch.setattr(gravar, "ESPERA_TRAVA_TELA", "300ms")
    _integ, _canal, fila = await _fila(db, make_user)
    c = fila["aguardando"]
    async with _db.SessionLocal() as sync_s:
        x = await sync_s.get(AtendimentoConversa, c.id)
        x.nao_lidas = 9
        await sync_s.flush()  # a rodada do sync segura a linha
        r = await client.patch(f"{URL}/conversas/{c.id}", json={"situacao": "fechada"})
        assert (r.status_code, r.json()["detail"]["code"]) == (409, "conversa_ocupada")
        await sync_s.rollback()
    r = await client.patch(f"{URL}/conversas/{c.id}", json={"situacao": "fechada"})
    assert r.status_code == 200


async def _amazon(db: AsyncSession, dono: User, nome: str, **kw) -> Integration:
    integ = Integration(
        user_id=dono.id,
        platform=IntegrationPlatform.AMAZON,
        name=nome,
        credentials=encrypt_json({"refresh_token": "t"}),
        **kw,
    )
    db.add(integ)
    await db.commit()
    return integ


async def test_amazon_sem_conta_escolher_a_conta(client, db, make_user, pessoa, _chaves):
    """O e-mail da Amazon que não disse a conta: a tela pede para escolher, e a
    conversa passa a ter loja (e canal) — e a poder ser respondida."""
    _chaves.atendimento_envio_ativo = True
    dono = await make_user()
    lyra = await _amazon(db, dono, "lyra")
    arquivada = await _amazon(db, dono, "velha", archived_at=AGORA)
    shopee, _canal = await _loja(db, dono, "kfa")
    c, _ = await gravar.upsert_conversa(
        db, canal=None, integration=None, plataforma="amazon", canal_nome="email",
        externo_id="<thread-1@marketplace.amazon.com.br>", conta="(conta não identificada)",
    )
    await gravar.gravar_mensagem(
        db, c, externo_id="<m1>", autor="cliente", texto="Cadê meu pedido?",
        enviada_em=AGORA - timedelta(hours=1),
    )
    await db.commit()

    d = (await client.get(f"{URL}/conversas/{c.id}")).json()
    assert d["envio"]["codigo"] == "sem_integracao"
    assert d["envio"]["motivo"] == "Escolha de qual conta Amazon é esta conversa."
    assert d["envio"]["modo"] is None

    url = f"{URL}/conversas/{c.id}"
    for integ, esperado in ((arquivada, 422), (shopee, 422)):
        r = await client.patch(url, json={"integration_id": str(integ.id)})
        assert (r.status_code, r.json()["detail"]["code"]) == (esperado, "integracao_invalida")
    r = await client.patch(url, json={"integration_id": str(lyra.id)})
    assert r.status_code == 200
    conv = r.json()["conversa"]
    assert (conv["integration_id"], conv["conta"]) == (str(lyra.id), "lyra")
    await db.refresh(c)
    canal = await db.get(AtendimentoCanal, c.canal_id)
    assert (canal.integration_id, canal.canal, canal.modo) == (lyra.id, "email", "observar")
    d = (await client.get(url)).json()
    assert (d["envio"]["codigo"], d["envio"]["modo"]) == ("canal_em_observacao", "observar")

    # Conversa que JÁ tem loja: a loja não se troca por aqui.
    r = await client.patch(url, json={"integration_id": str(lyra.id)})
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "integracao_fixa")


async def test_email_do_tuta_e_zap_mostram_a_trava_na_tela(
    client, db, make_user, pessoa, _chaves
):
    """05/10/2026: o envio do e-mail do Tuta e do Zap ainda não existe no
    DaVinci. A tela recebe o código `canal_sem_envio` com a FRASE (sem tradução
    própria na tela: ela mostra a do backend), fora do modo observação (a IA
    não os pega, o Duoke não lê o Tuta); responder e "Sugerir" dão 409 — com
    tudo ligado e a loja em `humano`."""
    _chaves.atendimento_envio_ativo = True
    _chaves.atendimento_ia_ativa = True
    dono = await make_user()
    integ, canal = await _loja(db, dono, modo="humano")
    contatos = []
    for canal_nome, dados, frase in (
        ("email", {"fonte": "tuta"}, MOTIVO_TUTA_SEM_ENVIO),
        ("zap", None, MOTIVO_ZAP_SEM_ENVIO),
    ):
        c, _ = await gravar.upsert_conversa(
            db,
            canal=canal,
            integration=integ,
            plataforma="shopee",
            canal_nome=canal_nome,
            externo_id=f"{canal_nome}-1",
            comprador_id="contato@exemplo.com",
            dados=dados,
        )
        await gravar.gravar_mensagem(
            db, c, externo_id=f"{canal_nome}-c", autor="cliente", texto="cadê?",
            enviada_em=AGORA - timedelta(hours=1),
        )
        contatos.append((c, frase))
    # O e-mail do Tuta de uma venda Amazon sem conta: a trava, não "escolha a conta".
    amz, _ = await gravar.upsert_conversa(
        db, canal=None, integration=None, plataforma="amazon", canal_nome="email",
        externo_id="tuta-amz", comprador_id="contato@exemplo.com", dados={"fonte": "tuta"},
    )
    await db.commit()
    contatos.append((amz, MOTIVO_TUTA_SEM_ENVIO))

    for c, frase in contatos:
        d = (await client.get(f"{URL}/conversas/{c.id}")).json()
        assert d["envio"]["pode_enviar"] is False
        assert (d["envio"]["codigo"], d["envio"]["motivo"]) == ("canal_sem_envio", frase)
        assert d["envio"]["modo_observacao"] is False
        r = await client.post(f"{URL}/conversas/{c.id}/responder", json={"texto": "Saiu."})
        assert r.status_code == 409
        assert r.json()["detail"] == {"code": "canal_sem_envio", "detail": frase}
        r = await client.post(f"{URL}/conversas/{c.id}/rascunho")
        assert r.status_code == 409
        assert r.json()["detail"] == {"code": "canal_sem_envio", "detail": frase}

    # Envio desligado (produção hoje): a tela continua dizendo o porquê de verdade.
    _chaves.atendimento_envio_ativo = False
    c, frase = contatos[0]
    d = (await client.get(f"{URL}/conversas/{c.id}")).json()
    assert (d["envio"]["codigo"], d["envio"]["motivo"]) == ("canal_sem_envio", frase)
    assert d["envio"]["modo_observacao"] is False


async def test_chat_de_afiliado_na_lista_no_filtro_no_resumo_e_a_pessoa_responde(
    client, db, make_user, pessoa, _chaves
):
    """29/10/2026, o dono: "afiliados não tá dando pra ver no comunicador e no
    duoke dá, queria que desse pra ver ali também". O chat de afiliado da
    Shopee aparece como qualquer conversa (com o selo), tem o filtro
    `afiliado` e o número dele no /resumo, conta no número da loja e no
    "Falta responder" pela bolinha, e a PESSOA responde — a IA não sugere."""
    _chaves.atendimento_envio_ativo = True
    _chaves.atendimento_simulador = True
    _chaves.atendimento_ia_ativa = True
    dono = await make_user()
    integ, canal = await _loja(db, dono, modo="humano")
    comprador = await _conversa(db, integ, canal, "C1", cliente_ha=timedelta(hours=2))
    af, _ = await gravar.upsert_conversa(
        db,
        canal=canal,
        integration=integ,
        plataforma="shopee",
        canal_nome="chat",
        externo_id="379920374879551489",
        comprador_id="777",
        comprador_nome="criador_teste",
        dados={"afiliado": True},
    )
    # A fala do afiliado é `sistema` com o `from_id` dele (`shopee.py`).
    await gravar.gravar_mensagem(
        db, af, externo_id="af-1", autor="sistema", texto="quero divulgar",
        enviada_em=AGORA - timedelta(hours=1), payload={"from_id": 777},
    )
    await db.commit()

    todas = (await client.get(f"{URL}/conversas")).json()["itens"]
    assert {i["id"]: i["afiliado"] for i in todas} == {
        str(comprador.id): False,
        str(af.id): True,
    }
    so_afiliado = (await client.get(f"{URL}/conversas?filtro=afiliado")).json()["itens"]
    assert [(i["id"], i["numero_duoke"], i["falta_responder"]) for i in so_afiliado] == [
        (str(af.id), 1, True)
    ]
    falta = _ids(await client.get(f"{URL}/conversas?filtro=aguardando"))
    assert str(af.id) in falta and str(comprador.id) in falta
    r = (await client.get(f"{URL}/resumo")).json()
    shopee = next(p for p in r["plataformas"] if p["plataforma"] == "shopee")
    (loja,) = r["lojas"]
    assert (r["afiliados"], shopee["afiliados"], loja["afiliados"]) == (1, 1, 1)
    assert loja["nao_lidas_duoke"] == 2, "o afiliado soma no número da loja, como no Duoke"
    # O menu do robô do Duoke chega depois (revisão de 29/10/2026: a única da
    # loja depois do afiliado em 9 dos 16 chats de produção) e alguém zerou as
    # não lidas sem responder (o `visto_em`; até 15/11/2026, abrir também
    # gravava): a bolinha some, o "Falta responder" fica até a PESSOA
    # responder — e a fila de verdade continua sem ele.
    await gravar.gravar_mensagem(
        db, af, externo_id="af-robo", autor="loja",
        texto="Olá, por favor selecione sua dúvida e logo te atenderemos: 1 - Entrega",
        enviada_em=AGORA - timedelta(minutes=30),
    )
    af.visto_em = datetime.now(UTC)
    await db.commit()
    (linha,) = (await client.get(f"{URL}/conversas?filtro=afiliado")).json()["itens"]
    assert (linha["numero_duoke"], linha["falta_responder"]) == (0, True)
    assert linha["aguardando_resposta"] is False
    assert str(af.id) in _ids(await client.get(f"{URL}/conversas?filtro=aguardando"))
    # Fechado sai do filtro (e do número do filtro), como em "todas".
    af.situacao = "fechada"
    await db.commit()
    assert _ids(await client.get(f"{URL}/conversas?filtro=afiliado")) == []
    assert (await client.get(f"{URL}/resumo")).json()["afiliados"] == 0
    af.situacao = "aberta"
    await db.commit()

    d = (await client.get(f"{URL}/conversas/{af.id}")).json()
    assert d["conversa"]["afiliado"] is True
    assert d["envio"]["pode_enviar"] is True
    assert d["envio"]["modo_observacao"] is False
    # A IA nunca entra no chat de afiliado.
    r = await client.post(f"{URL}/conversas/{af.id}/rascunho")
    assert r.status_code == 409
    assert r.json()["detail"] == {"code": "canal_sem_envio", "detail": MOTIVO_AFILIADO_SO_PESSOA}
    r = await client.post(
        f"{URL}/conversas/{af.id}/responder", json={"texto": "Oi! Pode divulgar sim."}
    )
    assert r.status_code == 200
    m = r.json()["mensagem"]
    assert (m["status"], m["autor"], m["origem"]) == ("enviada", "loja", "davinci_humano")
    # A pessoa respondeu: sai do "Falta responder".
    assert str(af.id) not in _ids(await client.get(f"{URL}/conversas?filtro=aguardando"))
    (linha,) = (await client.get(f"{URL}/conversas?filtro=afiliado")).json()["itens"]
    assert linha["falta_responder"] is False


async def test_regra_que_vale_para_loja_no_auto_so_admin(
    client, db, make_user, auth_as, pessoa, manual_sem_conflito
):
    """O manual entra no prompt das lojas no automático, que só admin liga:
    quem não é admin não muda o que sai sozinho."""
    dono = await make_user()
    _integ, canal = await _loja(db, dono, modo="auto")
    # Regra de outra plataforma (sem loja no auto): quem tem edit pode.
    r = await client.post(f"{URL}/regras", json={"quando": "a", "faca": "b", "plataforma": "ml"})
    assert r.status_code == 201
    ml = r.json()
    # Geral ou da Shopee: vale para a loja no auto — só admin.
    for corpo in (
        {"quando": "a", "faca": "b"},
        {"quando": "a", "faca": "b", "plataforma": "shopee"},
    ):
        r = await client.post(f"{URL}/regras", json=corpo)
        assert (r.status_code, r.json()["detail"]["code"]) == (403, "so_admin")
    # Inativa não entra no prompt: pode criar; ATIVAR é que é só admin.
    r = await client.post(f"{URL}/regras", json={"quando": "a", "faca": "b", "ativa": False})
    assert r.status_code == 201
    inativa = r.json()
    r = await client.patch(f"{URL}/regras/{inativa['id']}", json={"ativa": True})
    assert (r.status_code, r.json()["detail"]["code"]) == (403, "so_admin")
    # Levar a regra do ML para todas as plataformas também não.
    r = await client.patch(f"{URL}/regras/{ml['id']}", json={"plataforma": None})
    assert (r.status_code, r.json()["detail"]["code"]) == (403, "so_admin")

    admin = await make_user(role=UserRole.ADMIN)
    auth_as(admin)
    r = await client.post(f"{URL}/regras", json={"quando": "a", "faca": "b"})
    assert r.status_code == 201
    geral = r.json()
    # Apagar a regra que vale para o auto: só admin (quem não é não tira trava).
    auth_as(await make_user(permissions={"atendimento": {"view": True, "delete": True}}))
    r = await client.delete(f"{URL}/regras/{geral['id']}")
    assert (r.status_code, r.json()["detail"]["code"]) == (403, "so_admin")
    # Loja sai do auto: volta a ser de quem tem edit.
    canal.modo = "copiloto"
    await db.commit()
    assert (await client.delete(f"{URL}/regras/{geral['id']}")).status_code == 204


async def test_metricas_contam_vencida_e_ignoram_nao_precisa_de_resposta(
    client, db, make_user, pessoa
):
    """`pct_no_prazo` é a métrica dos 80 h da Amazon: turno vencido sem
    resposta DESCONTA; "não precisa de resposta" (o "obrigado") não conta."""
    dono = await make_user()
    integ, canal = await _loja(db, dono)
    # 1 turno respondido no prazo (30 min).
    await _conversa(
        db, integ, canal, "ok", cliente_ha=timedelta(minutes=100), loja_ha=timedelta(minutes=70)
    )
    # 1 turno vencido sem resposta (Shopee: 12 h).
    await _conversa(db, integ, canal, "vencida", cliente_ha=timedelta(hours=13))
    m = (await client.get(f"{URL}/metricas", params={"dias": 7})).json()
    (loja,) = m["lojas"]
    assert (loja["recebidas"], loja["respondidas"], loja["pct_no_prazo"]) == (2, 1, 50.0)

    # "Não precisa de resposta" num turno vencido: sai da conta.
    obrigado = await _conversa(db, integ, canal, "obrigado", cliente_ha=timedelta(hours=14))
    obrigado.sem_resposta_necessaria = True
    await gravar.recalcular_conversa(db, obrigado)
    await db.commit()
    (loja,) = (await client.get(f"{URL}/metricas", params={"dias": 7})).json()["lojas"]
    assert (loja["recebidas"], loja["pct_no_prazo"]) == (2, 50.0)


async def test_metricas_nao_contam_mensagem_automatica_como_resposta(
    client, db, make_user, pessoa
):
    """O robô do Duoke responde em 1 min e a equipe em 46: a primeira resposta
    é a da equipe (a régua da fila "Falta responder"). A senha da devolução,
    que o DaVinci manda sozinho, também não é resposta (05/10/2026). Nem a
    campanha que começa pelo usuário ("fulano já segue nossa loja aqui"), a
    figurinha 0007 da campanha e o cartão que a Shopee põe na conversa (pelo
    payload) — a figurinha que a PESSOA manda continua sendo resposta."""
    dono = await make_user()
    integ, canal = await _loja(db, dono)

    async def _loja_fala(
        conversa, sufixo: str, texto: str, ha: timedelta, payload: dict | None = None
    ) -> None:
        await gravar.gravar_mensagem(
            db,
            conversa,
            externo_id=f"{conversa.externo_id}-{sufixo}",
            autor="loja",
            texto=texto,
            enviada_em=AGORA - ha,
            tipo="texto" if payload is None else "outro",
            payload=payload,
        )

    def _figurinha(sticker_id: str) -> dict:
        return {
            "source": "openapi",
            "message_type": "sticker",
            "content": {"sticker_id": sticker_id, "sticker_package_id": "br_shoppito"},
        }

    # Robô em 1 min, campanhas em 1–3 min, a equipe em 46 min.
    c1 = await _conversa(db, integ, canal, "robo", cliente_ha=timedelta(minutes=100))
    await _loja_fala(
        c1, "r", "Olá, por favor selecione sua dúvida e logo um atendente irá te responder",
        timedelta(minutes=99),
    )
    await _loja_fala(
        c1, "u", "_fulana.123 já segue nossa loja aqui na Shopee? Seguindo você ganha",
        timedelta(minutes=99),
    )
    await _loja_fala(
        c1, "k", "Ficou alguma dúvida sobre o produto? Estou aqui pra te ajudar",
        timedelta(minutes=98),
    )
    await _loja_fala(c1, "f", "[Figurinha]", timedelta(minutes=98), _figurinha("0007"))
    await _loja_fala(
        c1, "v", "[Cupom]", timedelta(minutes=97),
        {"source": "server", "message_type": "voucher", "content": {"voucher_id": 1}},
    )
    await _loja_fala(c1, "e", "Oi! Já conferi: a mala tem 2 rodinhas.", timedelta(minutes=54))
    # A figurinha de PESSOA (0012) é resposta: 10 min.
    c3 = await _conversa(db, integ, canal, "figurinha", cliente_ha=timedelta(minutes=30))
    await _loja_fala(c3, "f", "[Figurinha]", timedelta(minutes=20), _figurinha("0012"))
    # Só a senha da devolução depois do cliente, há 13 h: turno VENCIDO sem resposta.
    c2 = await _conversa(db, integ, canal, "senha", cliente_ha=timedelta(hours=13))
    await _loja_fala(
        c2,
        "s",
        "Olá! Aqui é a loja kfa. Recebemos de volta a mala do pedido 250930AB, mas o "
        "cadeado está travado no segredo que você definiu.",
        timedelta(hours=12, minutes=50),
    )
    await db.commit()

    (loja,) = (await client.get(f"{URL}/metricas", params={"dias": 7})).json()["lojas"]
    assert (loja["recebidas"], loja["respondidas"]) == (3, 2)
    assert loja["mediana_primeira_resposta_min"] == pytest.approx(28.0, abs=0.2)
    assert loja["p90_primeira_resposta_min"] == pytest.approx(46.0, abs=0.2)
    # Para baixo (16/11/2026): 2 de 3 = 66,66…% vira 66,6 (nunca a meta sem ter batido).
    assert loja["pct_no_prazo"] == pytest.approx(66.6, abs=0.01)


async def test_metricas_com_mais_de_32767_conversas(client, db, make_user, pessoa):
    """O asyncpg aceita no máximo 32.767 parâmetros: a lista de ids das
    conversas do período (90 dias, todas as lojas) virava 500."""
    await db.execute(
        text(
            "INSERT INTO atendimento_conversas (id, plataforma, canal, externo_id, conta,"
            " situacao, nao_lidas, aguardando_resposta, sem_resposta_necessaria, ia_pausada,"
            " dados, ultima_mensagem_em, created_at, updated_at)"
            " SELECT gen_random_uuid(), 'amazon', 'email', 'x' || g, 'massa', 'aberta', 0,"
            " false, false, false, '{}'::jsonb, now(), now(), now()"
            " FROM generate_series(1, 33000) g"
        )
    )
    await db.commit()
    r = await client.get(f"{URL}/metricas", params={"dias": 90})
    assert r.status_code == 200


async def test_filtro_aguardando_pagamento_so_a_oferta_sem_pagamento(
    client, db, make_user, pessoa
):
    """06/11/2026, o dono: "da pra botar um filtro a mais ali em filtros aguardando
    pagamento pra gente ver essas". Entra quem recebeu a oferta do brinde e segue sem
    pagar; o número do filtro vem no /resumo, pela mesma régua."""
    dono = await make_user()
    integ, canal = await _loja(db, dono, modo="humano")

    async def caso(nome, *, estado="enviado", status="UNPAID", dias=0, automacao="shopee"):
        pedido = f"P{nome}"
        c = await _conversa(db, integ, canal, nome, cliente_ha=timedelta(hours=2), pedido=pedido)
        db.add(
            AtendimentoPedidoComprador(
                integration_id=integ.id,
                plataforma="shopee",
                comprador_id=nome,
                pedido=pedido,
                status=status,
                criado_em=datetime.now(UTC) - timedelta(days=dias, hours=4),
            )
        )
        if estado:
            db.add(
                AtendimentoAutomacaoRegistro(
                    automacao=f"{automacao}_nao_pago_brinde",
                    integration_id=integ.id,
                    plataforma="shopee",
                    alvo="pedido",
                    chave=f"pedido:{pedido}",
                    pedido=pedido,
                    conversa_id=c.id,
                    devido_em=datetime.now(UTC),
                    estado=estado,
                )
            )
        await db.commit()
        return c

    espera = await caso("espera")
    incerta = await caso("incerta", estado="revisar")
    do_tiktok = await caso("tiktok", automacao="tiktok")
    await caso("sem_oferta", estado=None)
    await caso("pulada", estado="pulado")
    await caso("pagou_indice", status="PROCESSED")
    await caso("cancelou", status="CANCELLED")
    await caso("velho", dias=4)
    no_bling = await caso("no_bling")
    db.add(
        BlingOrder(
            bling_id=991,
            item_index=0,
            numero="1",
            numeroloja="Pno_bling",
            situacao="6",
            loja="7302",
            item_codigo="dg002.sp",
            item_quantidade=1,
            itemvalor=909,
            data=datetime.now(UTC),
        )
    )
    await db.commit()

    esperados = {str(espera.id), str(incerta.id), str(do_tiktok.id)}
    assert set(_ids(await client.get(f"{URL}/conversas?filtro=aguardando_pagamento"))) == esperados
    r = (await client.get(f"{URL}/resumo")).json()
    shopee = next(p for p in r["plataformas"] if p["plataforma"] == "shopee")
    (loja,) = r["lojas"]
    assert (r["aguardando_pagamento"], shopee["aguardando_pagamento"]) == (3, 3)
    assert loja["aguardando_pagamento"] == 3
    assert str(no_bling.id) in _ids(await client.get(f"{URL}/conversas"))

    # Fechada sai do filtro e do número, como em "todas".
    espera.situacao = "fechada"
    await db.commit()
    assert set(_ids(await client.get(f"{URL}/conversas?filtro=aguardando_pagamento"))) == (
        esperados - {str(espera.id)}
    )
    assert (await client.get(f"{URL}/resumo")).json()["aguardando_pagamento"] == 2


async def test_busca_acha_a_reclamacao_do_ml_pelo_pack_e_pela_order(client, db, make_user, pessoa):
    """06/11/2026, o dono: o nº do pack (o do Bling e o do ML) não achava a reclamação, que
    guarda a order em `pedido_marketplace`."""
    dono = await make_user()
    integ, canal = await _loja(db, dono, modo="humano")
    conversa, _ = await gravar.upsert_conversa(
        db,
        canal=canal,
        integration=integ,
        plataforma="ml",
        canal_nome="reclamacao",
        externo_id="5606787505",
        pedido_marketplace="2000000000007656",
        comprador_nome="Comprador",
        dados={"pack_id": "2000000000000301", "order_id": "2000000000007656"},
    )
    # O chat do carrinho guarda só o pack: os pedidos vêm no retrato.
    chat, _ = await gravar.upsert_conversa(
        db,
        canal=canal,
        integration=integ,
        plataforma="ml",
        canal_nome="pos_venda",
        externo_id="2000000000000001",
        pedido_marketplace="2000000000000001",
        comprador_nome="Comprador",
        dados={
            "pack_id": "2000000000000001",
            "pedido_mkt": {"pedido": "2000000000000001", "pedidos": ["2000011", "2000022"]},
        },
    )
    # O retrato antigo, ainda sem `pedidos`: a order está em `pedido`.
    antigo, _ = await gravar.upsert_conversa(
        db,
        canal=canal,
        integration=integ,
        plataforma="ml",
        canal_nome="pos_venda",
        externo_id="2000000000000002",
        pedido_marketplace="2000000000000002",
        comprador_nome="Comprador",
        dados={"pack_id": "2000000000000002", "pedido_mkt": {"pedido": "2000033"}},
    )
    await db.commit()

    for numero in ("2000000000000301", "2000000000007656"):
        assert _ids(await client.get(f"{URL}/conversas?filtro=todas&q={numero}")) == [
            str(conversa.id)
        ]
    for numero in ("2000011", "2000022", "2000000000000001"):
        assert _ids(await client.get(f"{URL}/conversas?filtro=todas&q={numero}")) == [str(chat.id)]
    assert _ids(await client.get(f"{URL}/conversas?filtro=todas&q=2000033")) == [str(antigo.id)]
    assert _ids(await client.get(f"{URL}/conversas?filtro=todas&q=2000000000000302")) == []

