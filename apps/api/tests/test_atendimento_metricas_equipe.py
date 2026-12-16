"""As MÉTRICAS POR EQUIPE e a análise do dia (13/11/2026, `metricas_equipe.py`).

O Eduardo: "em métricas ... por equipe e não mais por loja; traz as %; faz o agente 1 vez
por dia trazer uma análise geral". A equipe é a da CONTA (M-925, 15/12/2026: a Equipe de
Cadastros › Contas, com o Nome do cadastro), não mais a da pessoa; a aprovação é a conta da
régua (igual/forma sobre as decisões julgadas); "saiu sozinho" = origem davinci_ia; "pela
equipe" = davinci_humano.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AtendimentoAvaliacao, AtendimentoCanal, AtendimentoRascunho, UserRole
from app.models.atendimento import AtendimentoJulgamento
from app.models.atendimento_lojas_pessoa import AtendimentoLojaPessoa
from app.models.pricing import StoreInfo
from app.services import equipes as equipes_svc
from app.services.atendimento import constantes, escopo, gravar, metricas_equipe
from tests.test_atendimento_ia import _conversa

AGORA = datetime.now(UTC)


async def _julgamento(db: AsyncSession, conversa, julgamento: str, *, tipo: str = "rastreio"):
    r = AtendimentoRascunho(conversa_id=conversa.id, texto="x", categoria=tipo, status="editado")
    db.add(r)
    await db.flush()
    a = AtendimentoAvaliacao(rascunho_id=r.id, acao="editou", texto_final="y")
    db.add(a)
    await db.flush()
    db.add(
        AtendimentoJulgamento(
            avaliacao_id=a.id,
            rascunho_id=r.id,
            plataforma=conversa.plataforma,
            integration_id=conversa.integration_id,
            tipo=tipo,
            julgamento=julgamento,
            motivo="mudou o prazo" if julgamento == "conteudo" else None,
            pelo_codigo=True,
            decidido_em=AGORA - timedelta(hours=2),
        )
    )
    await db.commit()


async def _envio(db: AsyncSession, conversa, origem: str, n: str):
    await gravar.gravar_mensagem(
        db,
        conversa,
        externo_id=f"{conversa.externo_id}-{n}",
        autor="loja",
        texto="Olá, Maria Souza! Seu pedido saiu.",
        enviada_em=AGORA - timedelta(hours=1),
        origem=origem,
    )
    await db.commit()


def _ficha(dono, conversa, equipe: int | None) -> StoreInfo:
    """A conta em Cadastros › Contas, com a Equipe dela."""
    return StoreInfo(
        user_id=dono.id,
        platform="shopee",
        account_name=f"loja {conversa.externo_id}",
        integration_id=conversa.integration_id,
        sales_team=equipe,
    )


async def _cenario(db: AsyncSession, make_user):
    londres = await make_user()
    londres.name = "londres"
    londres.sales_teams = [101]
    # O login da empresa (16/11/2026: "cairo sa", as lojas todas, sem equipe de vendas).
    empresa = await make_user()
    empresa.name = "cairo sa"
    loja_a = await _conversa(db, make_user, externo_id="a1", comprador_nome="Maria Souza")
    loja_b = await _conversa(db, make_user, externo_id="b1", comprador_nome="Maria Souza")
    db.add(
        AtendimentoLojaPessoa(user_id=londres.id, chave=escopo.chave("i", loja_a.integration_id))
    )
    for loja in (loja_a, loja_b):
        db.add(
            AtendimentoLojaPessoa(user_id=empresa.id, chave=escopo.chave("i", loja.integration_id))
        )
    # M-925: quem dá a equipe é a conta (Cadastros › Contas). A loja B fica sem equipe.
    db.add(_ficha(londres, loja_a, 101))
    db.add(_ficha(londres, loja_b, None))
    await db.commit()
    for j in ("igual", "igual", "forma", "conteudo", "so_saudacao"):
        await _julgamento(db, loja_a, j)
    await _julgamento(db, loja_b, "outra_acao", tipo="garantia")
    await _envio(db, loja_a, constantes.ORIGEM_IA, "ia1")
    await _envio(db, loja_a, constantes.ORIGEM_HUMANO, "eq1")
    # A resposta por fora do DaVinci (Duoke, a central da plataforma) conta nas respostas.
    await _envio(db, loja_a, constantes.ORIGEM_EXTERNO, "ex1")
    await _envio(db, loja_b, constantes.ORIGEM_HUMANO, "eq2")
    return londres, loja_a, loja_b


async def test_resumo_por_equipe_e_por_loja(db: AsyncSession, make_user):
    _londres, loja_a, loja_b = await _cenario(db, make_user)
    r = await metricas_equipe.resumo(db, dias=7, agora=AGORA)
    # Só a equipe que tem conta: a da loja A. O login da empresa não é equipe.
    assert [e["equipe"] for e in r["equipes"]] == ["Equipe 1"]
    (equipe,) = r["equipes"]
    # A loja A: 4 decisões (a saudação fica fora), 3 acertos (igual, igual, forma).
    assert (equipe["lojas"], equipe["decisoes"], equipe["acertos"]) == (1, 4, 3)
    assert equipe["aprovacao"] == 0.75
    assert (equipe["ia_enviou"], equipe["equipe_enviou"]) == (1, 1)
    # 16/11/2026: das 3 respostas da loja no chat, 1 saiu sozinha; 1 foi por fora.
    assert (equipe["respostas"], equipe["fora"], equipe["pct_sozinho"]) == (3, 1, 0.3333)
    lojas = {x["integration_id"]: x for x in r["lojas"]}
    assert lojas[str(loja_a.integration_id)]["equipe"] == "Equipe 1"
    sem_equipe = lojas[str(loja_b.integration_id)]
    assert sem_equipe["equipe"] is None and sem_equipe["aprovacao"] == 0.0
    assert r["sem_equipe"]["lojas"] == 1 and r["sem_equipe"]["respostas"] == 1
    assert r["total"]["decisoes"] == 5 and r["total"]["acertos"] == 3
    assert r["total"]["respostas"] == 4 and r["total"]["pct_sozinho"] == 0.25
    # Sem os turnos (a análise do dia), nada de tempo.
    assert equipe["tempo_medio_min"] is None and equipe["pct_no_prazo"] is None


async def test_a_equipe_e_a_da_conta_e_nao_a_da_pessoa(db: AsyncSession, make_user):
    """M-925: a pessoa da equipe com a loja dela em `atendimento_lojas_pessoa` não dá equipe à
    conta; a conta de outra equipe conta nela mesmo com a pessoa errada."""
    _londres, loja_a, loja_b = await _cenario(db, make_user)
    await db.execute(update(StoreInfo).values(sales_team=None))
    await db.commit()
    r = await metricas_equipe.resumo(db, dias=7, agora=AGORA)
    assert r["equipes"] == []
    assert {x["equipe"] for x in r["lojas"]} == {None}
    assert r["sem_equipe"]["lojas"] == 2
    assert r["sem_equipe"]["respostas"] == r["total"]["respostas"] == 4
    # A loja A (da pessoa de Londres) está em Cadastros › Contas na equipe 103: é dela.
    await db.execute(
        update(StoreInfo)
        .where(StoreInfo.integration_id == loja_a.integration_id)
        .values(sales_team=103)
    )
    await db.commit()
    r = await metricas_equipe.resumo(db, dias=7, agora=AGORA)
    assert [(e["equipe"], e["lojas"], e["respostas"]) for e in r["equipes"]] == [("Equipe 3", 1, 3)]
    assert {x["integration_id"]: x["equipe"] for x in r["lojas"]} == {
        str(loja_a.integration_id): "Equipe 3",
        str(loja_b.integration_id): None,
    }


async def test_as_equipes_do_cadastro_em_ordem_do_nome(db: AsyncSession, make_user, equipe_4):
    """A–Z com o número pelo valor (Equipe 2 antes da Equipe 10), sem equipe no fim; a equipe
    nova entra e a que não tem conta não aparece. A análise do dia lê as mesmas."""
    londres, loja_a, loja_b = await _cenario(db, make_user)
    await db.execute(text("UPDATE equipes SET nome = 'Equipe 10' WHERE id = 101"))
    loja_c = await _conversa(db, make_user, externo_id="c1")
    db.add(_ficha(londres, loja_c, equipe_4))
    loja_d = await _conversa(db, make_user, externo_id="d1")
    db.add(_ficha(londres, loja_d, 102))
    await db.commit()
    # Cinco respostas na B (sem equipe): nem assim ela passa na frente de uma com equipe.
    for n in range(5):
        await _envio(db, loja_b, constantes.ORIGEM_HUMANO, f"mais{n}")
    await _envio(db, loja_c, constantes.ORIGEM_HUMANO, "eq1")
    await _envio(db, loja_d, constantes.ORIGEM_HUMANO, "eq1")
    equipes_svc._ultima = None
    equipes_svc._atualizar_mapas(equipes_svc.RESERVA_EQUIPES)
    r = await metricas_equipe.resumo(db, dias=7, agora=AGORA)
    assert [e["equipe"] for e in r["equipes"]] == ["Equipe 2", "Equipe 4", "Equipe 10"]
    assert [x["equipe"] for x in r["lojas"]] == ["Equipe 2", "Equipe 4", "Equipe 10", None]
    assert [x["integration_id"] for x in r["lojas"]] == [
        str(x.integration_id) for x in (loja_d, loja_c, loja_a, loja_b)
    ]
    dados = await metricas_equipe.dados_da_analise(db, agora=AGORA)
    assert dados["semana"]["equipes"] == r["equipes"]


async def test_a_divisao_pela_pessoa_fica_so_para_a_regua(db: AsyncSession, make_user, equipe_4):
    """`equipes()` (a régua do envio sozinho) segue pela pessoa, com a lista e o Nome do
    cadastro: a pessoa da 104 entra; o login da empresa e o código solto, não."""
    londres, loja_a, loja_b = await _cenario(db, make_user)
    for codigos in ([equipe_4], [201, 10001]):
        u = await make_user()
        u.sales_teams = codigos
        db.add(AtendimentoLojaPessoa(user_id=u.id, chave=escopo.chave("i", loja_b.integration_id)))
    await db.commit()
    equipes_svc._ultima = None
    equipes_svc._atualizar_mapas(equipes_svc.RESERVA_EQUIPES)
    times = await metricas_equipe.equipes(db)
    assert [(t.numero, t.nome, t.integration_ids) for t in times] == [
        (101, "Equipe 1", {loja_a.integration_id}),
        (104, "Equipe 4", {loja_b.integration_id}),
    ]


async def test_o_tempo_medio_e_o_no_prazo_vem_dos_turnos(db: AsyncSession, make_user):
    _londres, loja_a, loja_b = await _cenario(db, make_user)
    turnos = {
        (loja_a.integration_id, "shopee", None): {
            "tempos": [10.0, 50.0],
            "no_prazo": 1,
            "vencidas": 1,
        },
        (loja_b.integration_id, "shopee", None): {"tempos": [6.0], "no_prazo": 1, "vencidas": 0},
        # A loja do robô (sem integração) não é de equipe nem de loja.
        (None, "temu", uuid4()): {"tempos": [999.0], "no_prazo": 0, "vencidas": 0},
    }
    r = await metricas_equipe.resumo(
        db,
        dias=7,
        agora=AGORA,
        turnos=turnos,
        nomes_das_lojas={loja_a.integration_id: "Kia"},
    )
    (equipe,) = r["equipes"]
    # A média de TODAS as esperas da equipe (não a mediana): (10 + 50) / 2.
    assert (equipe["respondidas"], equipe["tempo_medio_min"]) == (2, 30.0)
    # No prazo sobre as decididas: 1 de (2 respondidas + 1 vencida).
    assert equipe["pct_no_prazo"] == 33.3
    lojas = {x["integration_id"]: x for x in r["lojas"]}
    assert lojas[str(loja_a.integration_id)]["loja"] == "Kia"
    assert r["sem_equipe"]["tempo_medio_min"] == 6.0
    # A do robô fica fora até do total (não é loja de equipe nenhuma).
    assert r["total"]["respondidas"] == 3


async def test_a_rota_das_equipes_traz_o_tempo(db: AsyncSession, make_user, client, auth_as):
    _londres, loja_a, loja_b = await _cenario(db, make_user)
    await _agente_no_auto(db, loja_a)
    admin = await make_user(role=UserRole.ADMIN)
    auth_as(admin)
    resp = await client.get("/api/atendimento/metricas/equipes?dias=7")
    assert resp.status_code == 200, resp.text
    corpo = resp.json()
    assert [e["equipe"] for e in corpo["equipes"]] == ["Equipe 1"]
    assert {"sem_equipe", "lojas", "total"} <= set(corpo)
    assert {"pct_sozinho", "tempo_medio_min", "pct_no_prazo", "respostas"} <= set(corpo["total"])
    # 15/12/2026: a rota liga o filtro — só a conta do agente no automático (a loja A); a
    # loja B (copiloto) fica de fora das linhas e do total, e vem contada no `contas_fora`.
    assert [x["integration_id"] for x in corpo["lojas"]] == [str(loja_a.integration_id)]
    assert str(loja_b.integration_id) not in {x["integration_id"] for x in corpo["lojas"]}
    assert corpo["contas_fora"] == 1
    assert (corpo["total"]["respostas"], corpo["total"]["decisoes"]) == (3, 4)


# ── Só as contas em que o agente responde sozinho (15/12/2026) ────────────────────
#
# O Marco: "não contar Carrefour e o que não responde automático pelo agente". A aba Métricas
# conta só a conta com pelo menos um canal em `auto` com o agente ligado; a análise do dia
# (o `resumo` sem o `so_agente_auto`) segue com as lojas todas.

_CONTAGENS = (
    "decisoes",
    "acertos",
    "ia_enviou",
    "equipe_enviou",
    "respostas",
    "fora",
    "respondidas",
    "tempo_soma_min",
    "no_prazo",
    "vencidas",
)


async def _agente_no_auto(db: AsyncSession, *conversas, modo: str = constantes.MODO_AUTO):
    """O canal de cada conversa em `modo` com o "Agente (Claude)" ligado."""
    for conversa in conversas:
        canal = await db.get(AtendimentoCanal, conversa.canal_id)
        canal.modo, canal.agente = modo, True
    await db.commit()


async def test_so_as_contas_em_que_o_agente_responde_sozinho(db: AsyncSession, make_user):
    _londres, loja_a, loja_b = await _cenario(db, make_user)
    # A loja A (Londres): o chat em auto com o agente — entra. A loja B fica em copiloto.
    await _agente_no_auto(db, loja_a)
    # Auto SEM o agente (o legado manda sozinho): não é o agente respondendo — sai.
    so_auto = await _conversa(db, make_user, externo_id="c1", modo=constantes.MODO_AUTO)
    await _envio(db, so_auto, constantes.ORIGEM_IA, "ia1")
    # O agente ligado, mas o canal só observando (o Carrefour de hoje) — sai.
    observa = await _conversa(db, make_user, externo_id="d1", modo=constantes.MODO_OBSERVAR)
    await _agente_no_auto(db, observa, modo=constantes.MODO_OBSERVAR)
    await _envio(db, observa, constantes.ORIGEM_HUMANO, "eq1")
    # Basta UM canal: o chat observando e outro canal da mesma conta em auto com o agente.
    dois = await _conversa(db, make_user, externo_id="e1", modo=constantes.MODO_OBSERVAR)
    db.add(
        AtendimentoCanal(
            integration_id=dois.integration_id,
            plataforma="shopee",
            canal="pergunta",
            modo=constantes.MODO_AUTO,
            agente=True,
        )
    )
    await db.commit()
    await _envio(db, dois, constantes.ORIGEM_IA, "ia1")
    await _envio(db, dois, constantes.ORIGEM_HUMANO, "eq1")
    # A decisão sem integração (a loja do robô, o site): hoje soma no total; com o filtro, sai.
    await _julgamento(db, loja_a, "igual")
    solta = (
        await db.scalars(
            select(AtendimentoJulgamento).order_by(AtendimentoJulgamento.id.desc()).limit(1)
        )
    ).one()
    solta.integration_id = None
    await db.commit()
    turnos = {
        (loja_a.integration_id, "shopee", None): {
            "tempos": [10.0, 50.0],
            "no_prazo": 1,
            "vencidas": 1,
        },
        (loja_b.integration_id, "shopee", None): {"tempos": [6.0], "no_prazo": 1, "vencidas": 0},
        (dois.integration_id, "shopee", None): {"tempos": [4.0], "no_prazo": 1, "vencidas": 0},
        (None, "temu", uuid4()): {"tempos": [999.0], "no_prazo": 0, "vencidas": 0},
    }

    r = await metricas_equipe.resumo(db, dias=7, agora=AGORA, turnos=turnos, so_agente_auto=True)

    lojas = {x["integration_id"]: x for x in r["lojas"]}
    assert set(lojas) == {str(loja_a.integration_id), str(dois.integration_id)}
    # As três que tinham números e saíram: a copiloto, a auto sem agente e a que só observa.
    assert r["contas_fora"] == 3
    # O total é a soma das linhas que sobraram (a decisão sem integração não entra).
    for chave in _CONTAGENS:
        assert r["total"][chave] == sum(x[chave] for x in r["lojas"]), chave
    assert (r["total"]["decisoes"], r["total"]["acertos"]) == (4, 3)
    # A: 3 respostas (1 da IA); a de dois canais: 2 (1 da IA).
    assert (r["total"]["respostas"], r["total"]["ia_enviou"]) == (5, 2)
    assert r["total"]["pct_sozinho"] == 0.4
    assert (r["total"]["respondidas"], r["total"]["tempo_soma_min"]) == (3, 64.0)
    # As equipes e o "sem equipe" contam as mesmas contas.
    (equipe,) = r["equipes"]
    assert (equipe["equipe"], equipe["lojas"], equipe["respostas"]) == ("Equipe 1", 1, 3)
    assert (r["sem_equipe"]["lojas"], r["sem_equipe"]["respostas"]) == (1, 2)
    for chave in _CONTAGENS:
        assert r["total"][chave] == equipe[chave] + r["sem_equipe"][chave], chave


async def test_sem_o_filtro_o_resumo_e_o_de_sempre(db: AsyncSession, make_user):
    _londres, loja_a, loja_b = await _cenario(db, make_user)
    await _agente_no_auto(db, loja_a)
    r = await metricas_equipe.resumo(db, dias=7, agora=AGORA)
    # As mesmas chaves, na mesma ordem, e nada do `contas_fora`.
    assert list(r) == ["dias", "equipes", "sem_equipe", "lojas", "total"]
    assert r == await metricas_equipe.resumo(db, dias=7, agora=AGORA, so_agente_auto=False)
    # As lojas todas, com ou sem o agente no automático (os números do primeiro teste).
    assert {x["integration_id"] for x in r["lojas"]} == {
        str(loja_a.integration_id),
        str(loja_b.integration_id),
    }
    assert (r["equipes"][0]["lojas"], r["sem_equipe"]["lojas"]) == (1, 1)
    assert (r["total"]["decisoes"], r["total"]["acertos"], r["total"]["respostas"]) == (5, 3, 4)
    # A análise do dia não liga o filtro: a loja B (copiloto) continua na conta.
    dados = await metricas_equipe.dados_da_analise(db, agora=AGORA)
    assert dados["semana"]["total"] == r["total"]
    assert dados["semana"]["equipes"] == r["equipes"]


async def test_sem_conta_do_agente_no_automatico_a_tela_fica_vazia(db: AsyncSession, make_user):
    await _cenario(db, make_user)
    r = await metricas_equipe.resumo(db, dias=7, agora=AGORA, so_agente_auto=True)
    assert r["lojas"] == [] and r["contas_fora"] == 2
    assert (r["total"]["respostas"], r["total"]["decisoes"]) == (0, 0)
    assert r["total"]["pct_sozinho"] is None
    # A equipe continua na lista, sem loja que a tela conte.
    assert [(e["equipe"], e["lojas"], e["respostas"]) for e in r["equipes"]] == [("Equipe 1", 0, 0)]
    assert r["sem_equipe"]["lojas"] == 0


class _ClienteFalso:
    def __init__(self):
        self.messages = self
        self.pedidos: list[dict] = []

    async def create(self, **kwargs):
        self.pedidos.append(kwargs)
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text="Ontem a IA acertou 75% em londres.")],
            stop_reason="end_turn",
            model=kwargs["model"],
            usage=SimpleNamespace(
                input_tokens=900,
                output_tokens=120,
                cache_read_input_tokens=0,
                cache_creation_input_tokens=0,
            ),
        )


async def test_a_analise_do_dia_vai_para_o_redis_sem_texto_de_cliente(db: AsyncSession, make_user):
    await _cenario(db, make_user)
    cliente = _ClienteFalso()
    analise = await metricas_equipe.gerar_analise(
        db, cliente=cliente, modelo="claude-opus-5-5", agora=AGORA
    )
    assert analise is not None and analise["texto"].startswith("Ontem a IA acertou")
    (pedido,) = cliente.pedidos
    corpo = json.dumps(pedido, ensure_ascii=False, default=str)
    # Só números, assuntos e os motivos curtos do juiz — nada do que o cliente escreveu.
    assert "Maria" not in corpo and "Seu pedido saiu" not in corpo
    assert "mudou o prazo" in corpo
    assert not {"temperature", "top_p", "top_k", "thinking"} & set(pedido)
    assert (await metricas_equipe.ultima_analise())["texto"] == analise["texto"]


# ── O "Não precisa de resposta" conta como resposta no tempo (16/11/2026) ──────────


async def _cliente(db: AsyncSession, conversa, n: str, quando: datetime):
    await gravar.gravar_mensagem(
        db,
        conversa,
        externo_id=f"{conversa.externo_id}-c{n}",
        autor="cliente",
        texto="Olá",
        enviada_em=quando,
        origem=constantes.ORIGEM_CLIENTE,
    )
    await db.commit()


async def test_o_clique_sem_resposta_fecha_a_espera_na_hora(db: AsyncSession, make_user):
    from app.deps.team_scope import TeamScope
    from app.routers import atendimento as rota

    t0 = AGORA - timedelta(hours=5)
    # A hora do clique na COLUNA `sem_resposta_em` (0487, 16/11/2026), pelo mesmo `gravar` do
    # PATCH — em `dados`, a releitura do sync com um retrato velho a apagava.
    marcada = await _conversa(db, make_user, externo_id="sr1", comprador_nome="Maria Souza")
    await _cliente(db, marcada, "1", t0)
    gravar.guardar_hora_do_clique(marcada, t0 + timedelta(minutes=30))
    marcada.sem_resposta_necessaria = True
    # A espera fechada no clique e uma nova, depois dele, respondida pela loja.
    outra = await _conversa(db, make_user, externo_id="sr2", comprador_nome="Maria Souza")
    await _cliente(db, outra, "1", t0)
    gravar.guardar_hora_do_clique(outra, t0 + timedelta(minutes=10))
    # A chave velha em `dados` (de antes da 0487) não vale mais: a espera fica aberta.
    velha = await _conversa(db, make_user, externo_id="sr3", comprador_nome="Maria Souza")
    await _cliente(db, velha, "1", t0)
    velha.dados = {
        **(velha.dados or {}),
        "sem_resposta_em": (t0 + timedelta(minutes=5)).isoformat(),
    }
    await db.commit()
    await _cliente(db, outra, "2", t0 + timedelta(minutes=60))
    await gravar.gravar_mensagem(
        db,
        outra,
        externo_id=f"{outra.externo_id}-l1",
        autor="loja",
        texto="Bom dia! Como posso ajudar?",
        enviada_em=t0 + timedelta(minutes=90),
        origem=constantes.ORIGEM_HUMANO,
    )
    await db.commit()

    turnos = await rota._turnos_das_lojas(
        db, TeamScope(unrestricted=True), AGORA - timedelta(days=1), AGORA
    )
    por_loja = {k[0]: v for k, v in turnos.items()}
    a = por_loja[marcada.integration_id]
    assert (a["tempos"], a["recebidas"], a["vencidas"]) == ([30.0], 1, 0)
    b = por_loja[outra.integration_id]
    assert sorted(b["tempos"]) == [10.0, 30.0] and b["vencidas"] == 0
    c = por_loja[velha.integration_id]
    assert (c["tempos"], c["recebidas"], c["vencidas"]) == ([], 1, 0), "a chave de `dados` não vale"
