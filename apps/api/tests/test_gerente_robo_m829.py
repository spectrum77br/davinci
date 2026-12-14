"""M-829 (Prévia 151, 13/12/2026): o robô do Gerente confere CADA item numerado de CADA tarefa.

Pedido do dono: o Erro traz os erros de TODOS os itens ("1) … 2) …"), uma linha por plataforma e
conta como hoje; o item que não dá para conferir vira "N) não consegui conferir: …"; o robô NÃO
escreve mais na Melhoria e LÊ a Melhoria da equipe (M-828) da mesma tarefa, plataforma e conta;
cada tarefa na frequência dela; linhas excluídas não quebram nada; não muda anúncio, preço, conta
nem as tarefas.

Os textos das tarefas e das linhas do tarefas.md são os de produção (13/12/2026), sem e-mail e
sem perfil de loja.
"""

# ruff: noqa: F811, E501 — os textos das tarefas e do tarefas.md são os de produção, inteiros
from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import PricingAccount, PricingTarefa, PricingTarefaCentro, PricingTarefaResumo
from app.models.pricing import PricingPlatform
from app.services import gerente_robo as robo
from tests.test_precos_tarefas import cenario  # noqa: F401

DIA = date(2026, 12, 13)  # um domingo (weekday 6)
AGORA = datetime(2026, 12, 13, 13, 30, tzinfo=UTC)  # 10:30 de Brasília

ADS = (
    "ads 1. ativar de acordo com % estipulado para todos os produtos estipulados 2. fazer ads dos "
    "produtos novos 3. excluir ads de produtos que nao existem mais 4. verificar se esta dentro "
    "do % proposto de gasto, se tiver verificar se aumentar o valor a gastar vai aumentar as vendas."
)
AFILIADOS = (
    "afiliados 1. ativar de acordo com % estipulado para todos os produtos estipulados 2. excluir "
    "de produtos que nao existem 3. quando incluir produto novo enviar mensagem ao afiliados "
    "informando 4. aos 5 afiliados que mais vendem no dia, envie mensagem parabenizando o desempenho"
)
ANUNCIO = (
    "anuncio 1. qualidade do anuncio, resolva pendencia fotos, videos faltando, 2. melhore as "
    "descriçoes de acordo com as perguntas e respostas, a melhoria sempre deve abranger todos os "
    "anuncios do produto"
)
AVALIACAO = (
    "avaliaçao 1. responder avaliaçao de 4 e 5 estrelas agradescendo 2.responder avaliaçao de 1 a "
    "3 estrelas falando que vamos analisar para melhor atender"
)
CUPOM = "cupom 1.fazer cupom de 10%, limitado a R$3,00, refazer 15 dias antes de finalisar"
FRETE = "frete 1.shopee express habilitar"
RELAMPAGO = (
    "oferta relampago 1. fazer oferta relampago diariamente com o valor de desconto estipulado ate "
    "20 produtos por oferta, os que mais tem estoque, com 3 de estoque reserva"
)
DESCONTO = (
    "desconto 1.se o produto nao tiver oferta oferta relampago, utlize o % de desconto em "
    "campanha de desconto"
)

FICHA = """# mega · Shopee

- Dados de: 13/12/2026 20:16
- Departamentos: Celular, Eletro
- Foto, vídeo e código de barras: lidos, ver anuncios.csv
"""
TAREFAS_MD = """# Tarefas da loja · shopee-mega

Conferido em 13/12/2026 20:17.

## AVISAR
- Afiliados: Não consegui ver os afiliados em 13/12: a loja está deslogada. Uma pessoa precisa olhar
- Anúncios pagos: 0 campanhas por produto ligadas (9 no total). Em 7 dias gastou R$ 214 e vendeu R$ 6355 (3.4%)
- Avaliações: 13 de 4 ou 5 estrelas com alguma ressalva no texto: uma pessoa lê e responde

## NÃO DÁ POR AQUI
- Anúncios pagos: eletro: pode gastar 6%; o DaVinci não recebe o gasto desta loja

## certo
- Cupom: Cupom de 10% até R$ 3 em moedas vale até 04/07
- Oferta relâmpago: Relâmpago de hoje no ar com 75 variações
- Avaliações: 1 a 3 estrelas: o DaVinci responde sozinho
- Desconhecida: linha de uma tarefa que o robô não conhece
"""
PENDENCIAS = [
    ["Celular", "Cartão vermelho", 9, ""],
    ["Celular", "Código de barras", 5, ""],
    ["Celular", "Vídeo", 2, ""],
    ["Eletro", "Frete", 1, "Ative o Shopee Xpress na central do vendedor"],
]


def _pacote(**kw: Any) -> dict[str, Any]:
    x = {
        "slug": "shopee-mega",
        "plataforma": "shopee",
        "loja": "mega",
        "dia": DIA.isoformat(),
        "ficha": FICHA,
        "tarefas_md": TAREFAS_MD,
        "pendencias": PENDENCIAS,
    }
    x.update(kw)
    return x


def _loja(**kw: Any) -> robo.Loja:
    return robo.loja_dos_dados(_pacote(**kw))


def _erro(texto: str, departamento: str = "Celular", **kw: Any) -> str | None:
    return robo.texto_do_erro(robo.conferir_tarefa(texto, _loja(**kw), departamento))


# ------------------------------------------------------------------ a tarefa em itens


def test_titulo_itens_e_tipo_das_tarefas_de_producao():
    titulo, itens = robo.titulo_e_itens(ANUNCIO)
    assert titulo == "anuncio"
    assert [n for n, _t in itens] == [1, 2]
    assert itens[0][1] == "qualidade do anuncio, resolva pendencia fotos, videos faltando"
    assert robo.titulo_e_itens(FRETE) == ("frete", [(1, "shopee express habilitar")])
    # Sem número: um item só, o texto inteiro.
    assert robo.titulo_e_itens("conferir o estoque") == ("", [(1, "conferir o estoque")])
    tipos = {
        ADS: robo.ADS,
        AFILIADOS: robo.AFILIADOS,
        ANUNCIO: robo.ANUNCIO,
        AVALIACAO: robo.AVALIACAO,
        CUPOM: robo.CUPOM,
        FRETE: robo.FRETE,
        RELAMPAGO: robo.RELAMPAGO,
        DESCONTO: robo.DESCONTO,
        "uma tarefa nova 1. x": None,
    }
    for texto, tipo in tipos.items():
        assert robo.tipo_da_tarefa(texto) == tipo, texto


def test_le_a_ficha_o_tarefas_md_e_as_pendencias():
    loja = _loja()
    assert (loja.dados_de_hoje, loja.conferido_hoje, loja.midia_lida) == (True, True, True)
    assert loja.pendencias["celular"] == {"Cartão vermelho": 9, "Código de barras": 5, "Vídeo": 2}
    assert loja.frete == {"eletro": "Ative o Shopee Xpress na central do vendedor"}
    secoes = [(x.secao, x.tipo, x.departamento) for x in loja.linhas]
    assert (robo.NAO_DA, robo.ADS, "eletro") in secoes
    assert all(x.tipo is not None for x in loja.linhas)  # a desconhecida fica de fora
    assert len(loja.linhas) == 7
    velha = _loja(ficha=FICHA.replace("13/12/2026", "12/12/2026"))
    assert (velha.dados_de_hoje, velha.conferido_hoje) == (False, True)
    sem_midia = _loja(ficha=FICHA + "- Foto, vídeo e código de barras: AINDA NÃO LIDOS\n")
    assert sem_midia.midia_lida is False


# ------------------------------------------------------------------ item por item


def test_anuncio_confere_o_item_1_e_diz_que_nao_conferiu_o_2():
    assert _erro(ANUNCIO) == (
        "1) qualidade do anuncio: 9 cartão vermelho, 5 sem código de barras, 2 sem vídeo "
        "2) não consegui conferir: as perguntas e respostas dos anúncios ainda não são lidas"
    )
    # Sem pendência no centro: o item 1 está certo e sai do Erro; o 2 continua.
    assert _erro(ANUNCIO, "Eletro") == (
        "2) não consegui conferir: as perguntas e respostas dos anúncios ainda não são lidas"
    )
    # Mídia não lida: dito junto (com pendência) ou no lugar (sem).
    ficha = FICHA + "- AINDA NÃO LIDOS\n"
    assert "(foto, vídeo e código de barras ainda não lidos)" in _erro(ANUNCIO, ficha=ficha)
    assert _erro(ANUNCIO, "Eletro", ficha=ficha).startswith(
        "1) não consegui conferir: foto, vídeo e código de barras ainda não lidos 2)"
    )


def test_frete_pela_pendencia_do_centro():
    assert _erro(FRETE, "Eletro") == (
        "1) shopee express habilitar: Ative o Shopee Xpress na central do vendedor"
    )
    assert _erro(FRETE, "Celular") is None  # tudo certo: nenhuma linha
    # Revisão: uma linha de frete no tarefas.md só vale se ele for de hoje (o de ontem não vira
    # erro de hoje); a pendência do dia continua valendo.
    com_linha = TAREFAS_MD.replace("## AVISAR", "## AVISAR\n- Frete: frete grátis desligado")
    assert "frete grátis desligado" in (_erro(FRETE, "Celular", tarefas_md=com_linha) or "")
    velho = com_linha.replace("Conferido em 13/12/2026", "Conferido em 12/12/2026")
    assert _erro(FRETE, "Celular", tarefas_md=velho) is None
    assert _erro(FRETE, "Eletro", tarefas_md=velho).startswith("1) shopee express habilitar")


def test_ads_cada_item_e_a_linha_do_centro():
    assert _erro(ADS) == (
        "1) ativar de acordo com % estipulado…: 0 campanhas por produto ligadas (9 no total). "
        "Em 7 dias gastou R$ 214 e vendeu R$ 6355 (3.4%) "
        "2) não consegui conferir: o DaVinci ainda não lê quais produtos novos estão sem "
        "anúncio pago "
        "3) não consegui conferir: o DaVinci ainda não lê os anúncios pagos de produtos que não "
        "existem mais "
        "4) verificar se esta dentro do %…: 0 campanhas por produto ligadas (9 no total). "
        "Em 7 dias gastou R$ 214 e vendeu R$ 6355 (3.4%)"
    )
    # A linha "eletro: …" (NÃO DÁ) só vale no Eletro — e o AVISAR ainda pesa mais.
    eletro = robo.conferir_tarefa(ADS, _loja(), "Eletro")
    assert eletro[3].situacao == robo.ERRO
    so_nao_da = TAREFAS_MD.replace("- Anúncios pagos: 0 campanhas", "- Outra: 0 campanhas")
    item4 = robo.conferir_tarefa(ADS, _loja(tarefas_md=so_nao_da), "Eletro")[3]
    assert (item4.situacao, item4.detalhe) == (
        robo.NAO_CONFERIDO,
        "pode gastar 6%; o DaVinci não recebe o gasto desta loja",
    )
    item1 = robo.conferir_tarefa(ADS, _loja(tarefas_md=so_nao_da), "Celular")[0]
    assert (item1.situacao, item1.detalhe) == (robo.NAO_CONFERIDO, robo.MOTIVO_SEM_LINHA)


def test_afiliados_avaliacao_cupom_relampago_e_desconto():
    assert _erro(AFILIADOS).startswith(
        "1) ativar de acordo com % estipulado…: Não consegui ver os afiliados em 13/12"
    )
    assert "3) não consegui conferir: o DaVinci não sabe se a mensagem aos afiliados" in _erro(
        AFILIADOS
    )
    # A de 4 ou 5 estrelas vai ao item 1; o item 2 (1 a 3) está certo.
    assert _erro(AVALIACAO) == (
        "1) responder avaliaçao de 4 e 5…: 13 de 4 ou 5 estrelas com alguma ressalva no "
        "texto: uma pessoa lê e responde"
    )
    assert _erro(CUPOM) is None
    assert _erro(RELAMPAGO) is None
    # Sem nenhuma linha do tipo: não conferido, com o motivo.
    assert _erro(DESCONTO) == f"1) não consegui conferir: {robo.MOTIVO_SEM_LINHA}"
    # A linha geral (sem estrela) vale para os dois itens da avaliação.
    geral = TAREFAS_MD.replace(
        "- Avaliações: 13 de 4 ou 5", "- Avaliações: A loja pediu o quebra-cabeça; 13 de 4 ou 5"
    ).replace("13 de 4 ou 5 estrelas com", "várias com")
    itens = robo.conferir_tarefa(AVALIACAO, _loja(tarefas_md=geral), "Celular")
    assert [i.situacao for i in itens] == [robo.ERRO, robo.ERRO]


def test_tarefas_md_velho_e_tarefa_desconhecida():
    velho = TAREFAS_MD.replace("Conferido em 13/12/2026", "Conferido em 12/12/2026")
    assert (
        _erro(CUPOM, tarefas_md=velho) == f"1) não consegui conferir: {robo.MOTIVO_TAREFAS_VELHO}"
    )
    assert _erro("limpar a vitrine 1. tirar o velho 2. pôr o novo") == (
        f"1) não consegui conferir: {robo.MOTIVO_TIPO} 2) não consegui conferir: {robo.MOTIVO_TIPO}"
    )


# ------------------------------------------------------------------ a frequência


def test_cada_tarefa_na_frequencia_dela():
    # DIA é domingo: as diárias daqui têm a caixinha "Fim de semana" (sem ela, o teste de baixo).
    diaria = PricingTarefa(vezes_por_dia=1, dia_da_semana=None, fim_de_semana=True)
    duas = PricingTarefa(vezes_por_dia=2, dia_da_semana=None, fim_de_semana=True)
    domingo = PricingTarefa(vezes_por_dia=1, dia_da_semana=6)
    sabado = PricingTarefa(vezes_por_dia=1, dia_da_semana=5)
    assert robo.devida(diaria, DIA, 1, 0)
    assert not robo.devida(diaria, DIA, 1, 1)
    assert not robo.devida(diaria, DIA, 2, 1)
    assert robo.devida(diaria, DIA, 2, 0), "a de 1x que não rodou de manhã roda à noite"
    assert robo.devida(duas, DIA, 1, 0) and not robo.devida(duas, DIA, 1, 1)
    assert robo.devida(duas, DIA, 2, 1) and not robo.devida(duas, DIA, 2, 2)
    assert robo.devida(domingo, DIA, 1, 0) and not robo.devida(domingo, DIA, 2, 1)
    assert not robo.devida(sabado, DIA, 1, 0)
    # Sem a caixinha "Fim de semana": a diária não roda no sábado nem no domingo (como o disparo);
    # a semanal roda no dia dela mesmo sem a caixinha.
    util = PricingTarefa(vezes_por_dia=1, dia_da_semana=None, fim_de_semana=False)
    assert not robo.devida(util, DIA, 1, 0)
    assert not robo.devida(util, date(2026, 12, 12), 1, 0)
    assert robo.devida(util, date(2026, 12, 14), 1, 0)
    assert robo.devida(util, date(2026, 12, 11), 2, 0)
    domingo.fim_de_semana = False
    assert robo.devida(domingo, DIA, 1, 0)
    assert robo.rodada_da_hora(datetime(2026, 12, 13, 10, 30)) == 1
    assert robo.rodada_da_hora(datetime(2026, 12, 13, 21, 30)) == 2


# ------------------------------------------------------------------ a rodada no banco


async def _tarefa(db: AsyncSession, c: dict, texto: str, contas: list, **kw: Any) -> PricingTarefa:
    t = PricingTarefa(
        segment_id=c["celular"].id,
        plataformas=kw.pop("plataformas", ["shopee"]),
        conta_ids=[x.id for x in contas],
        tarefa=texto,
        vezes_por_dia=kw.pop("vezes", 1),
        # DIA é domingo: a diária só roda com a caixinha "Fim de semana" (o teste da frequência)
        fim_de_semana=kw.pop("fim_de_semana", True),
        cobranca_tipo="nenhuma",
        **kw,
    )
    db.add(t)
    await db.flush()
    db.add_all(
        PricingTarefaCentro(tarefa_id=t.id, segment_id=s.id) for s in (c["celular"], c["eletro"])
    )
    await db.commit()
    return t


@pytest.fixture
async def mega_eletro(db: AsyncSession, cenario) -> PricingAccount:
    c = cenario
    conta = PricingAccount(
        user_id=c["admin"].id,
        name="mega",
        platform=PricingPlatform.SHOPEE,
        segment_id=c["eletro"].id,
        commission=Decimal("0.14"),
    )
    db.add(conta)
    await db.commit()
    return conta


async def _resumo(db: AsyncSession) -> list[PricingTarefaResumo]:
    stmt = select(PricingTarefaResumo).execution_options(populate_existing=True)
    return list((await db.execute(stmt)).scalars().all())


@pytest.mark.asyncio
async def test_rodada_grava_uma_linha_por_conta_sem_melhoria(
    db: AsyncSession, cenario, mega_eletro
):
    c = cenario
    mega = c["contas"]["mega"]
    anuncio = await _tarefa(db, c, ANUNCIO, [mega, mega_eletro])
    frete = await _tarefa(db, c, FRETE, [mega, mega_eletro])
    cupom = await _tarefa(db, c, CUPOM, [mega, mega_eletro])
    # Outra plataforma e a semanal de sábado: não rodam nesta loja hoje.
    await _tarefa(db, c, DESCONTO, [c["contas"]["atlas"]], plataformas=["amazon"])
    sabado = await _tarefa(db, c, AFILIADOS, [mega], dia_da_semana=5)
    # Revisão: a tarefa desligada (ativo=False) não roda, como no disparo.
    await _tarefa(db, c, AVALIACAO, [mega, mega_eletro], ativo=False)
    tarefas_antes = (await db.execute(select(func.count()).select_from(PricingTarefa))).scalar()

    res = await robo.rodar(db, [_pacote()], agora=AGORA, rodada=1)
    await db.commit()
    linhas = await _resumo(db)
    por = {(r.tarefa_id, r.conta_id): r for r in linhas}
    # anuncio: Celular (item 1 com erro + item 2) e Eletro (só o item 2); frete: só o Eletro.
    # cupom: certo nos dois → nenhuma linha.
    assert set(por) == {
        (anuncio.id, mega.id),
        (anuncio.id, mega_eletro.id),
        (frete.id, mega_eletro.id),
    }
    linha = por[(anuncio.id, mega.id)]
    assert linha.resumo.startswith("1) qualidade do anuncio: 9 cartão vermelho")
    assert (linha.erro, linha.modo, linha.area, linha.plataforma, linha.conta) == (
        True,
        "plataforma",
        "vendas",
        "shopee",
        "mega",
    )
    assert linha.segment_id == c["celular"].id
    assert por[(anuncio.id, mega_eletro.id)].segment_id == c["eletro"].id
    # Não escreve na Melhoria (nem na antiga, nem na da equipe).
    assert all(r.melhoria is None and r.melhoria_equipe is None for r in linhas)
    assert {r.lote_id for r in linhas} == {robo.lote(DIA, "shopee-mega", 1)}
    assert res.feitas == {"shopee-mega": {str(anuncio.id): 1, str(frete.id): 1, str(cupom.id): 1}}
    assert str(sabado.id) not in res.feitas["shopee-mega"]
    # As tarefas não mudam.
    assert (await db.execute(select(func.count()).select_from(PricingTarefa))).scalar() == (
        tarefas_antes
    )

    # A mesma rodada de novo: não duplica.
    res = await robo.rodar(db, [_pacote()], agora=AGORA, rodada=1)
    await db.commit()
    assert res.ja_foi == ["shopee-mega"] and len(await _resumo(db)) == 3
    # A rodada 2 com as feitas: nada de 1x roda de novo.
    feitas = {"shopee-mega": {str(anuncio.id): 1, str(frete.id): 1, str(cupom.id): 1}}
    res = await robo.rodar(db, [_pacote()], agora=AGORA, rodada=2, feitas=feitas)
    await db.commit()
    assert res.feitas == {} and len(await _resumo(db)) == 3


@pytest.mark.asyncio
async def test_le_a_melhoria_da_equipe_e_aguenta_linha_excluida(
    db: AsyncSession, cenario, mega_eletro
):
    c = cenario
    mega = c["contas"]["mega"]
    anuncio = await _tarefa(db, c, ANUNCIO, [mega, mega_eletro])
    frete = await _tarefa(db, c, FRETE, [mega, mega_eletro])
    await robo.rodar(db, [_pacote()], agora=AGORA, rodada=1)
    await db.commit()
    linhas = {(r.tarefa_id, r.conta_id): r for r in await _resumo(db)}
    # A equipe orienta na linha do anúncio (Celular) e exclui a do frete (Eletro).
    linhas[(anuncio.id, mega.id)].melhoria_equipe = "Comece pelos cartões vermelhos"
    linhas[(anuncio.id, mega.id)].melhoria_equipe_em = AGORA
    await db.delete(linhas[(frete.id, mega_eletro.id)])
    # Uma linha antiga (antes da M-829), sem tarefa ligada, com orientação no Eletro.
    db.add(
        PricingTarefaResumo(
            lote_id=uuid.uuid4(),
            conta_id=mega_eletro.id,
            segment_id=c["eletro"].id,
            plataforma="shopee",
            conta="mega",
            tarefa="anuncio",
            equipes=[],
            executada_em=AGORA,
            modo="plataforma",
            resumo="velho",
            erro=True,
            melhoria="texto antigo do robô",
            melhoria_equipe="No Eletro, só os vídeos",
            melhoria_equipe_em=AGORA,
        )
    )
    await db.commit()

    amanha = date(2026, 12, 14)
    res = await robo.rodar(
        db,
        [_pacote(dia=amanha.isoformat(), ficha=FICHA.replace("13/12", "14/12"))],
        agora=AGORA,
        rodada=1,
    )
    await db.commit()
    assert sorted(res.orientacoes["shopee-mega"], key=lambda o: o["centro"]) == [
        {"tarefa": "anuncio", "centro": "Celular", "orientacao": "Comece pelos cartões vermelhos"},
        {"tarefa": "anuncio", "centro": "Eletro", "orientacao": "No Eletro, só os vídeos"},
    ]
    # O erro do frete continua: volta na rodada seguinte (a linha excluída não atrapalha).
    novas = [r for r in await _resumo(db) if r.lote_id == robo.lote(amanha, "shopee-mega", 1)]
    assert (frete.id, mega_eletro.id) in {(r.tarefa_id, r.conta_id) for r in novas}
    # As linhas antigas ficam como estavam.
    velha = next(r for r in await _resumo(db) if r.resumo == "velho")
    assert velha.melhoria == "texto antigo do robô"


@pytest.mark.asyncio
async def test_loja_sem_nada_de_hoje_fica_para_depois(db: AsyncSession, cenario):
    c = cenario
    await _tarefa(db, c, ANUNCIO, [c["contas"]["mega"]])
    velho = _pacote(
        ficha=FICHA.replace("13/12/2026", "12/12/2026"),
        tarefas_md=TAREFAS_MD.replace("13/12/2026", "12/12/2026"),
    )
    res = await robo.rodar(db, [velho], agora=AGORA, rodada=1)
    assert res.avisos == [f"FORA shopee-mega: {robo.MOTIVO_DADOS_VELHOS}"]
    assert res.feitas == {} and res.linhas == []


@pytest.mark.asyncio
async def test_a_chamados_roda_com_todo_item_nao_conferido(db: AsyncSession, cenario):
    """M-830: o robô roda também as tarefas da Chamados (com plataformas e contas, como a Vendas).
    Ainda não sabe conferir nenhuma: cada item sai "N) não consegui conferir: …" (regra 4 da
    M-829), na área da Chamados, uma linha por conta; o título "anuncio" não vira a conferência da
    Vendas. A orientação da equipe da Chamados volta como na Vendas."""
    c = cenario
    mega = c["contas"]["mega"]
    chamados = await _tarefa(
        db,
        c,
        "anuncio 1. responder os chamados em 24h 2. cobrar a plataforma",
        [mega],
        area="chamados",
    )
    vendas = await _tarefa(db, c, CUPOM, [mega])
    res = await robo.rodar(db, [_pacote()], agora=AGORA, rodada=1)
    await db.commit()
    linhas = [r for r in await _resumo(db) if r.tarefa_id == chamados.id]
    assert [(r.area, r.conta, r.plataforma, r.erro) for r in linhas] == [
        ("chamados", "mega", "shopee", True)
    ]
    assert linhas[0].resumo == (
        f"1) não consegui conferir: {robo.MOTIVO_TIPO} 2) não consegui conferir: {robo.MOTIVO_TIPO}"
    )
    assert linhas[0].melhoria is None and linhas[0].melhoria_equipe is None
    assert res.feitas["shopee-mega"] == {str(chamados.id): 1, str(vendas.id): 1}
    # A equipe orienta na linha da Chamados: volta na rodada seguinte, para o orientacao.md.
    linhas[0].melhoria_equipe = "Primeiro os chamados da Shopee"
    await db.commit()
    amanha = date(2026, 12, 14)
    res = await robo.rodar(
        db,
        [_pacote(dia=amanha.isoformat(), ficha=FICHA.replace("13/12", "14/12"))],
        agora=AGORA,
        rodada=1,
    )
    await db.commit()
    assert {
        "tarefa": "anuncio",
        "centro": "Celular",
        "orientacao": "Primeiro os chamados da Shopee",
    } in (res.orientacoes["shopee-mega"])
