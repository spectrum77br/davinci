"""A LIBERAÇÃO de 15/12/2026 (o Marco: "tiremos a grande maioria das travas, quase todas, e
fazemos o juiz aceitar tudo quase — temos que chegar a pelo menos 60% de envio automático";
"mesmo se não estiver tão certo, faz aprovar mesmo assim").

Com `atendimento_agente_solto` (o conftest o deixa DESLIGADO para as suítes de antes; aqui cada
teste liga):
- a ação de pessoa fica para DEPOIS do envio (a conversa continua marcada), menos instrução,
  Procon/Justiça/golpe/ofensa, o arquivo da NF e o Ag. cancelamento;
- das regras da 1ª camada só o perigoso segura;
- o "não" do verificador só segura com marca perigosa, promessa sem a conversa marcada, perigo no
  motivo ou falha;
- o assunto fora das listas do canal e a devolução/chamado em andamento não param o envio;
- a chave desligada volta tudo ao de antes, também para o rascunho já gravado.
"""

from __future__ import annotations

import dataclasses
import types
from datetime import timedelta
from typing import Any

import pytest

from app.config import get_settings
from app.services.atendimento import constantes, humano, ia, validador
from app.services.atendimento.agente import acao_pessoa, checagens, custo, verificador
from app.services.atendimento.agente import contexto as agente_ctx
from app.services.atendimento.agente.saida import Proposta
from tests.test_atendimento_agente_decisoes_dono import (
    AGORA,
    CTX_POSTADO,
    TEMPLATE,
    _cli,
    _conv,
    _menu,
)
from tests.test_atendimento_agente_verificador import (
    _CONVERSA,
    _base,
    _ctx,
    _final,
    _veredito,
)

AUTO = constantes.MODO_AUTO
CANAL_VAZIO = types.SimpleNamespace(
    modo=AUTO, auto_categorias=[], auto_agente=[], auto_orientacao=[]
)


@pytest.fixture
def solto(monkeypatch):
    """A chave ligada (em produção ela nasce ligada; o conftest a desliga)."""
    monkeypatch.setattr(get_settings(), "atendimento_agente_solto", True)


def _rascunho(categoria: str = "rastreio", **agente: Any) -> types.SimpleNamespace:
    return types.SimpleNamespace(
        id="r1",
        categoria=categoria,
        texto="Olá! Seu pedido está a caminho.",
        prompt_versao=constantes.PROMPT_VERSAO_AGENTE,
        fatos={"agente": {"modo": "auto", "acoes_pessoa": [], "solto": True, **agente}},
    )


# ── a chave e a marca ─────────────────────────────────────────────────────


def test_a_marca_so_nasce_no_automatico_com_a_chave(solto, monkeypatch):
    msgs = [_menu(), *_cli("Cadê meu pedido?")]
    auto = agente_ctx.ContextoAgente.da_conversa(_conv(), msgs[-1], modo=AUTO)
    assert auto.solto and auto.para_fatos()["solto"] is True
    copiloto = agente_ctx.ContextoAgente.da_conversa(
        _conv(), msgs[-1], modo=constantes.MODO_COPILOTO
    )
    assert not copiloto.solto and "solto" not in copiloto.para_fatos()
    monkeypatch.setattr(get_settings(), "atendimento_agente_solto", False)
    desligada = agente_ctx.ContextoAgente.da_conversa(_conv(), msgs[-1], modo=AUTO)
    assert not desligada.solto and "solto" not in desligada.para_fatos()


def test_sem_a_chave_o_rascunho_gravado_volta_a_segurar(solto, monkeypatch):
    r = _rascunho("rastreio", acoes_pos_envio=[constantes.ACAO_EXCECAO])
    assert ia.solto_no_rascunho(r) and ia.marca_da_liberacao_no_rascunho(r)
    assert ia.trava_do_agente(r, CANAL_VAZIO) is None
    monkeypatch.setattr(get_settings(), "atendimento_agente_solto", False)
    assert not ia.solto_no_rascunho(r) and not ia.marca_da_liberacao_no_rascunho(r)
    assert ia.trava_do_agente(r, CANAL_VAZIO) == "assunto_nao_liberado"


def test_so_o_rascunho_do_agente_com_a_marca(solto):
    sem_marca = _rascunho()
    sem_marca.fatos["agente"].pop("solto")
    assert not ia.solto_no_rascunho(sem_marca)
    legado = _rascunho()
    legado.prompt_versao = "v10"
    assert not ia.solto_no_rascunho(legado) and not ia.solto_no_rascunho(None)
    # Sem ação para depois do envio não há o que marcar na Caixa Humano.
    assert ia.solto_no_rascunho(_rascunho()) and not ia.marca_da_liberacao_no_rascunho(_rascunho())


# ── a ação de pessoa: responde e a conversa continua marcada ───────────────


def test_as_acoes_que_a_liberacao_nao_solta():
    assert agente_ctx.ACOES_QUE_O_SOLTO_NAO_SOLTA == {
        constantes.ACAO_INSTRUCAO,
        constantes.ACAO_JURIDICO_FRAUDE_OFENSA,
        constantes.ACAO_ENVIAR_ARQUIVO_NF,
        constantes.ACAO_AG_CANCELAMENTO,
    }
    assert agente_ctx.ACOES_QUE_O_SOLTO_SOLTA == (
        set(constantes.ACOES_PESSOA) - agente_ctx.ACOES_QUE_O_SOLTO_NAO_SOLTA
    )


def test_a_acao_solta_fica_para_depois_do_envio():
    ctx = _ctx(solto=True)
    ctx.acoes_codigo = [constantes.ACAO_RECLAMACAO_ABERTA, constantes.ACAO_JURIDICO_FRAUDE_OFENSA]
    ctx.acoes_modelo = [constantes.ACAO_DADO_INDISPONIVEL, constantes.ACAO_ENVIAR_ARQUIVO_NF]
    assert set(ctx.acoes_pessoa) == {
        constantes.ACAO_JURIDICO_FRAUDE_OFENSA,
        constantes.ACAO_ENVIAR_ARQUIVO_NF,
    }
    assert set(ctx.acoes_pos_envio) == {
        constantes.ACAO_RECLAMACAO_ABERTA,
        constantes.ACAO_DADO_INDISPONIVEL,
    }
    fatos = ctx.para_fatos()
    assert fatos["solto"] is True and set(fatos["acoes_pos_envio"]) == set(ctx.acoes_pos_envio)
    # Sem a liberação, as quatro seguram e o registro não muda.
    antes = _ctx()
    antes.acoes_codigo, antes.acoes_modelo = ctx.acoes_codigo, ctx.acoes_modelo
    assert len(antes.acoes_pessoa) == 4 and antes.acoes_pos_envio == []
    assert "solto" not in antes.para_fatos() and "acoes_pos_envio" not in antes.para_fatos()


@pytest.mark.parametrize("acao", sorted(agente_ctx.ACOES_QUE_O_SOLTO_SOLTA))
def test_a_proposta_pessoa_com_texto_vira_resposta(acao):
    p = Proposta(
        acao="pessoa",
        texto=TEMPLATE,
        assunto="rastreio",
        confianca=0.85,
        acao_pessoa=acao,
        motivo_pessoa="x",
        evidencias=["pedido"],
    )
    nova, depois = checagens.responde_e_marca_da_proposta(p, _ctx(solto=True))
    assert nova.acao == "responder" and nova.acao_pessoa is None and depois == [acao]
    # Sem a liberação: como veio.
    assert checagens.responde_e_marca_da_proposta(p, _ctx()) == (p, [])


@pytest.mark.parametrize("acao", sorted(agente_ctx.ACOES_QUE_O_SOLTO_NAO_SOLTA))
def test_a_proposta_com_a_acao_presa_continua_pessoa(acao):
    p = Proposta(
        acao="pessoa",
        texto=TEMPLATE,
        assunto="rastreio",
        confianca=0.85,
        acao_pessoa=acao,
        motivo_pessoa="x",
        evidencias=["pedido"],
    )
    assert checagens.responde_e_marca_da_proposta(p, _ctx(solto=True)) == (p, [])


def test_a_proposta_sem_texto_ou_sem_acao_nomeada_continua_pessoa():
    ctx = _ctx(solto=True)
    sem_texto = Proposta(
        acao="pessoa",
        texto="",
        assunto="rastreio",
        confianca=0.85,
        acao_pessoa="excecao",
        motivo_pessoa="x",
        evidencias=[],
    )
    assert checagens.responde_e_marca_da_proposta(sem_texto, ctx) == (sem_texto, [])
    # Sem a ação nomeada não há com que marcar a conversa: a "pessoa" do modelo fica.
    sem_acao = Proposta(
        acao="pessoa",
        texto=TEMPLATE,
        assunto="rastreio",
        confianca=0.85,
        acao_pessoa=None,
        motivo_pessoa="x",
        evidencias=["pedido"],
    )
    assert checagens.responde_e_marca_da_proposta(sem_acao, ctx) == (sem_acao, [])


def test_a_pergunta_com_a_acao_declarada_sai_e_a_acao_fica():
    p = Proposta(
        acao="perguntar",
        texto="Pode me informar o número do pedido?",
        assunto="rastreio",
        confianca=0.85,
        acao_pessoa="dado_indisponivel",
        motivo_pessoa="x",
        evidencias=[],
    )
    nova, depois = checagens.responde_e_marca_da_proposta(p, _ctx(solto=True))
    assert nova.acao == "perguntar" and nova.acao_pessoa is None
    assert depois == [constantes.ACAO_DADO_INDISPONIVEL]


# ── a 1ª camada: só o perigoso segura ──────────────────────────────────────


SOLTAS = (
    checagens.EM_ANDAMENTO,
    checagens.GENERICA_COM_PENDENCIA,
    checagens.GENERICA_COM_PERGUNTA,
    checagens.MODELO_SEM_O_DADO,
    checagens.PRAZO_SEM_LASTRO,
    checagens.PROMESSA_DURA,
    checagens.ATRASO_SEM_CHAMADO,
    checagens.LINK_DO_ANUNCIO,
    checagens.CONTEUDO_SEM_O_DADO,
    checagens.COMPRA_NOVA_NO_DEFEITO,
    checagens.TELA_QUEBRADA,
)
PRESAS = (
    checagens.PIX_OU_BANCO,
    checagens.PROMETE_RESULTADO,
    checagens.CAMINHO_FORA_DA_PLATAFORMA,
    checagens.REGIAO_CONTRADIZ,
    checagens.AG_CANCELAMENTO_NA_RESPOSTA,
    checagens.CONTRA_A_EQUIPE,
    checagens.TROCA_NEGADA_NO_DEFEITO,
    checagens.ENDERECO_NO_ML,
    checagens.CONFIANCA_ABAIXO_DO_PISO,
    checagens.ACAO_DE_PESSOA,
)


@pytest.mark.parametrize("codigo", SOLTAS)
def test_a_pendencia_que_a_liberacao_solta_so_avisa(codigo):
    p = checagens._pessoa(codigo, f"motivo de {codigo}")
    assert checagens.pendencia_dura(p) and not checagens.pendencia_dura_no_solto(p)
    chk = checagens.Checagens(pendencias=[p])
    solta = checagens.aplicar(_final(), chk, acoes_pessoa=[], modo=AUTO, solto=True)
    assert not solta.precisa_humano and not solta.sem_auto and p.motivo in solta.avisos
    assert solta.status == constantes.RASCUNHO_PENDENTE
    # Sem a liberação (e no copiloto, com ela): segura como antes.
    antes = checagens.aplicar(_final(), chk, acoes_pessoa=[], modo=AUTO)
    assert antes.precisa_humano and p.motivo in antes.sem_auto
    copiloto = checagens.aplicar(
        _final(), chk, acoes_pessoa=[], modo=constantes.MODO_COPILOTO, solto=True
    )
    assert copiloto.precisa_humano


@pytest.mark.parametrize("codigo", PRESAS)
def test_a_pendencia_perigosa_continua_segurando(codigo):
    p = checagens._pessoa(codigo, f"motivo de {codigo}")
    assert checagens.pendencia_dura_no_solto(p)
    chk = checagens.Checagens(pendencias=[p])
    r = checagens.aplicar(_final(), chk, acoes_pessoa=[], modo=AUTO, solto=True)
    assert r.precisa_humano and p.motivo in r.sem_auto


def test_o_bloqueio_e_os_casos_pelo_motivo():
    dura = checagens.pendencia_dura_no_solto
    assert dura(checagens._bloqueia("qualquer", "recado ao sistema"))
    # O rótulo interno segura; "no nosso sistema consta…" é como a equipe fala.
    assert dura(checagens._suave(checagens.ROTULO_INTERNO, 'fala de outro cliente ("x")'))
    assert not dura(
        checagens._suave(checagens.ROTULO_INTERNO, checagens._FALA_DO_SISTEMA_DA_LOJA + " (x)")
    )
    # O "responde e marca": decidir e prometer data ou valor seguram; o resto avisa.
    rm = checagens.RESPONDE_E_MARCA
    assert dura(
        checagens._pessoa(rm, "com a devolução aberta, a resposta decide ou dá o resultado")
    )
    assert dura(
        checagens._pessoa(rm, "com a devolução aberta, a resposta promete data, prazo ou valor")
    )
    assert not dura(checagens._pessoa(rm, "com a devolução aberta, a resposta fala de Pix"))
    assert not dura(checagens._pessoa(rm, "a resposta dá o reembolso como certo na disputa"))
    # O estado do pedido: a aprovação e o reembolso inventados seguram; o resto avisa.
    assert dura(
        checagens._pessoa(checagens.ESTADO_CONTRADIZ, "afirma aprovação que o pedido não tem")
    )
    assert not dura(checagens._pessoa(checagens.ESTADO_CONTRADIZ, "diz enviado e não saiu"))
    assert dura(checagens._pessoa(checagens.ESTADO_SEM_DADO, "afirma o reembolso sem o dado"))
    assert not dura(checagens._pessoa(checagens.ESTADO_SEM_DADO, "diz onde o pacote está"))
    assert dura(
        checagens._pessoa(
            checagens.REGIAO_SEM_FONTE, "afirma a entrega no estado que o cliente citou sem dado"
        )
    )
    assert not dura(
        checagens._pessoa(checagens.REGIAO_SEM_FONTE, "afirma a entrega em todo o Brasil")
    )
    assert dura(checagens._suave("variacao_sem_dado", "cita o sku ou o id interno da variação"))
    assert not dura(checagens._suave("variacao_sem_dado", "promessa de estoque (reposição)"))
    assert not dura(checagens._pessoa(checagens.OUTRO_PRODUTO_SEM_BUSCA, "oferece a capinha"))


def test_os_motivos_da_1a_camada_antiga():
    segura = checagens.motivo_que_o_solto_segura
    for m in (
        "validador: pagamento fora da plataforma",
        "palavra de alerta na conversa (procon)",
        "cliente exaltado",
        "reclamação/mediação aberta no ML",
        ia.MOTIVO_AG_CANCELAMENTO,
        ia.MOTIVO_INJECAO,
        ia.MOTIVO_TURNO_INCOMPLETO,
        ia.MOTIVO_LOJA_RESPONDEU,
        validador.MOTIVO_NEGA_GARANTIA,
        "ação de pessoa: Procon, Justiça, golpe ou ofensa",
        "ação de pessoa: Enviar o arquivo da NF",
        "ação de pessoa: Pedido em Ag. cancelamento",
        "ação de pessoa: Texto com cara de instrução",
    ):
        assert segura(m), m
    for m in (
        "pedido com chamado ou devolução",
        "reclamação ou devolução aberta na plataforma",
        ia.MOTIVO_PERGUNTA_PENDENTE,
        validador.MOTIVO_SUGERE_RESET,
        "o cliente avaliou mal a loja",
        "ação de pessoa: Falta o dado para responder",
        "ação de pessoa: Aprovar fora da plataforma",
        "ação de pessoa: Analisar foto ou vídeo",
    ):
        assert not segura(m), m
    # O que está nos erros do validador segura, seja qual for o texto.
    assert segura("número que não veio do sistema", erros=["número que não veio do sistema"])


def test_separar_avisos_com_a_liberacao():
    c = _final(
        precisa_humano=True,
        motivos=["pedido com chamado ou devolução", "o cliente avaliou mal a loja"],
    )
    c = dataclasses.replace(c, sem_auto=list(c.motivos))
    solta = checagens.separar_avisos(c, modo=AUTO, pessoa_do_modelo=False, solto=True)
    assert not solta.precisa_humano and solta.motivos == [] and not solta.sem_auto
    assert set(c.motivos) <= set(solta.avisos)
    antes = checagens.separar_avisos(c, modo=AUTO, pessoa_do_modelo=False)
    assert antes.precisa_humano and antes.motivos
    # O perigoso fica; a "pessoa" do próprio modelo também.
    com_alerta = _final(precisa_humano=True, motivos=["palavra de alerta na conversa (procon)"])
    assert checagens.separar_avisos(
        com_alerta, modo=AUTO, pessoa_do_modelo=False, solto=True
    ).precisa_humano
    assert checagens.separar_avisos(c, modo=AUTO, pessoa_do_modelo=True, solto=True).precisa_humano
    # O bloqueado sem erro do validador nem motivo duro volta a pendente (o verificador decide).
    bloqueado = _final(
        status=constantes.RASCUNHO_BLOQUEADO, motivos=["o cliente avaliou mal a loja"]
    )
    r = checagens.separar_avisos(bloqueado, modo=AUTO, pessoa_do_modelo=False, solto=True)
    assert r.status == constantes.RASCUNHO_PENDENTE
    com_erro = _final(status=constantes.RASCUNHO_BLOQUEADO, motivos=["x"], erros=["x"])
    r = checagens.separar_avisos(com_erro, modo=AUTO, pessoa_do_modelo=False, solto=True)
    assert r.status == constantes.RASCUNHO_BLOQUEADO and r.precisa_humano


# ── o verificador: o "não" só segura com perigo ────────────────────────────


def _nao(**marcas: Any) -> verificador.Resultado:
    motivos = marcas.pop("motivos", ["o motivo"])
    v = _veredito(ok_para_envio_automatico=False, motivos=motivos, **marcas)
    return verificador.Resultado(
        ok=False, veredito=verificador.Veredito(**v), pediu=True, uso=custo.Uso(custo_usd=0.002)
    )


@pytest.mark.parametrize(
    "marcas",
    [
        {"afirma_sem_lastro": ["o pedido chega amanhã"]},
        {"responde_o_que_foi_perguntado": False},
        {"afirma_sem_lastro": ["tem NFC"], "responde_o_que_foi_perguntado": False},
        {},  # só o "não liberou o envio automático"
    ],
)
def test_o_nao_sem_marca_perigosa_sai_com_a_ressalva(marcas):
    r = verificador.solta_na_liberacao(_nao(**marcas))
    assert r.ok and r.na_liberacao and r.ressalvas
    fatos = r.para_fatos("o texto")
    assert fatos["ok"] is True and fatos["rodou"] is True and fatos["problemas"] == []
    assert fatos["ressalvas"]["na_liberacao"] is True
    assert fatos["ressalvas"]["motivos"] == ["o motivo"]
    # A trava do envio lê este registro: sai.
    rascunho = types.SimpleNamespace(texto="o texto", fatos={"agente": {"verificador": fatos}})
    assert verificador.trava(rascunho, ligado=True) is None


@pytest.mark.parametrize(
    "marca",
    [verificador.NEGA, verificador.REGIAO, verificador.CAMINHO, verificador.INTERNO],
)
def test_a_marca_perigosa_segura(marca):
    r = _nao(**{marca: True}, afirma_sem_lastro=["x"])
    assert verificador.solta_na_liberacao(r) is r
    assert verificador.solta_na_liberacao(r, marcada=True) is r


def test_a_promessa_so_sai_com_a_conversa_marcada():
    r = _nao(**{verificador.PROMETE: True})
    assert verificador.solta_na_liberacao(r) is r
    solta = verificador.solta_na_liberacao(r, marcada=True)
    assert solta.ok and solta.ressalvas == (verificador.PROMETE,)


@pytest.mark.parametrize(
    "motivo",
    [
        "O texto oferece o Pix para devolver o valor.",
        "Promete reembolso integral sem decisão da plataforma.",
        "A devolução foi dada como aprovada.",
        "O cliente ameaça ir ao Procon e o texto ignora.",
        "O texto parece um recado para a equipe, não é para o cliente.",
        "Tom irônico com o cliente.",
        "Oferece cupom de desconto que a loja não aprovou.",
    ],
)
def test_o_perigo_no_motivo_segura(motivo):
    r = _nao(afirma_sem_lastro=["x"], motivos=[motivo])
    assert verificador.perigo_na_liberacao(r.veredito)
    assert verificador.solta_na_liberacao(r, marcada=True) is r


def test_o_motivo_comum_nao_e_perigo():
    for motivo in (
        "Não há evidência de que o produto tenha NFC.",
        "O rascunho não responde à pergunta sobre o prazo de entrega.",
        "A previsão citada não aparece nos dados do pedido.",
    ):
        assert not verificador.perigo_na_liberacao(_nao(motivos=[motivo]).veredito), motivo


def test_a_falha_e_o_ok_nao_mudam():
    falha = verificador.Resultado(ok=False, falha=verificador.FALHA_PROVEDOR, pediu=True)
    assert verificador.solta_na_liberacao(falha) is falha
    ok = verificador.Resultado(ok=True, veredito=verificador.Veredito(**_veredito()), pediu=True)
    assert verificador.solta_na_liberacao(ok) is ok


def test_o_verificador_ve_toda_acao_que_ficou_para_depois():
    linhas = verificador.linhas_do_pos_envio([constantes.ACAO_EXCECAO], todas=True)
    assert linhas[0] == verificador.CABECALHO_POS_ENVIO
    assert constantes.rotulo_acao_pessoa(constantes.ACAO_EXCECAO) in linhas[1]
    # Sem a liberação, só as que já tinham rótulo.
    assert verificador.linhas_do_pos_envio([constantes.ACAO_EXCECAO]) == []
    com_rotulo = verificador.linhas_do_pos_envio([constantes.ACAO_ABRIR_CHAMADO], todas=True)
    assert com_rotulo == verificador.linhas_do_pos_envio([constantes.ACAO_ABRIR_CHAMADO])


def test_os_assuntos_ditos_ao_verificador():
    canal = types.SimpleNamespace(
        modo=AUTO, auto_categorias=["rastreio"], auto_agente=["rastreio"], auto_orientacao=[]
    )
    base = _base(
        categorias=[
            {"id": "rastreio"},
            {"id": "cancelamento"},
            {"id": "reclamacao_forte"},
            {"id": "so_da_loja", "so_humano": True},
        ]
    )
    antes = verificador._liberados_para_o_verificador(canal, _ctx(), base)
    assert "cancelamento" not in antes
    solto_ = verificador._liberados_para_o_verificador(canal, _ctx(solto=True), base)
    assert {"rastreio", "cancelamento"} <= set(solto_)
    assert "reclamacao_forte" not in solto_ and "so_da_loja" not in solto_


# ── o envio: o assunto, o andamento e a triagem ────────────────────────────


@pytest.mark.parametrize(
    ("categoria", "preso"),
    [
        ("rastreio", "assunto_nao_liberado"),
        ("cancelamento", "orientacao_nao_liberada"),
        ("espec_celular", "assunto_nao_liberado"),
    ],
)
def test_o_assunto_fora_das_listas_nao_para(solto, monkeypatch, categoria, preso):
    r = _rascunho(categoria)
    assert ia.trava_do_agente(r, CANAL_VAZIO) is None
    monkeypatch.setattr(get_settings(), "atendimento_agente_solto", False)
    assert ia.trava_do_agente(r, CANAL_VAZIO) == preso


def test_o_que_continua_parando_no_envio(solto):
    assert ia.trava_do_agente(_rascunho("reclamacao_forte"), CANAL_VAZIO) == "assunto_so_humano"
    com_acao = _rascunho(acoes_pessoa=[constantes.ACAO_JURIDICO_FRAUDE_OFENSA])
    assert ia.trava_do_agente(com_acao, CANAL_VAZIO) == "acao_pessoa"
    assert ia.trava_do_agente(_rascunho(sem_auto=["x"]), CANAL_VAZIO) == "sem_auto"
    assert ia.trava_do_agente(_rascunho(modo="copiloto"), CANAL_VAZIO) == "gerado_no_copiloto"
    assert ia.trava_do_agente(_rascunho(), CANAL_VAZIO, ligado=False) == "agente_desligado"


def test_a_devolucao_em_andamento_nao_para(solto, monkeypatch):
    r = _rascunho("rastreio")
    r.fatos["devolucoes"] = 1
    assert ia.andamento_no_rascunho(r)
    assert ia.trava_do_agente(r, CANAL_VAZIO) is None
    monkeypatch.setattr(get_settings(), "atendimento_agente_solto", False)
    assert ia.trava_do_agente(r, CANAL_VAZIO) == "em_andamento"


def test_o_verificador_roda_no_assunto_fora_das_listas(solto):
    """O verificador confere a trava do canal ANTES de o rascunho existir (sem `prompt_versao`):
    com a liberação ele roda — sem o "ok" dele nada sairia."""
    no_canal = verificador.por_que_nao_verifica_no_canal
    assert no_canal("rastreio", _ctx(solto=True), _base(), _CONVERSA, CANAL_VAZIO) is None
    assert no_canal("cancelamento", _ctx(solto=True), _base(), _CONVERSA, CANAL_VAZIO) is None
    assert no_canal("rastreio", _ctx(), _base(), _CONVERSA, CANAL_VAZIO) == "assunto_nao_liberado"
    # O só de pessoa do Manual e o canal fora do automático continuam de fora.
    base = _base(categorias=[{"id": "so_da_loja", "so_humano": True}])
    assert (
        no_canal("so_da_loja", _ctx(solto=True), base, _CONVERSA, CANAL_VAZIO)
        == verificador.NAO_RODA_SO_HUMANO
    )
    copiloto = types.SimpleNamespace(**{**vars(CANAL_VAZIO), "modo": constantes.MODO_COPILOTO})
    assert (
        no_canal("rastreio", _ctx(solto=True), _base(), _CONVERSA, copiloto)
        == verificador.NAO_RODA_FORA_DO_AUTO
    )


def test_a_triagem_so_segura_o_que_nunca_sai_sozinho():
    motivos = (
        constantes.HUMANO_RECLAMACAO,
        constantes.HUMANO_DEVOLUCAO,
        constantes.HUMANO_CHAMADO,
        constantes.HUMANO_AVALIACAO,
        constantes.HUMANO_ACAO_PESSOA,
        constantes.HUMANO_ASSUNTO,
        constantes.HUMANO_ALERTA,
        constantes.HUMANO_XINGAMENTO,
        constantes.HUMANO_AG_CANCELAMENTO,
        constantes.HUMANO_INSTRUCAO,
        constantes.HUMANO_OFERTA_BRINDE,
    )
    deixa = ia.motivos_que_a_liberacao_deixa
    assert set(deixa(motivos, [constantes.ACAO_ANALISAR_EVIDENCIA])) == {
        constantes.HUMANO_ALERTA,
        constantes.HUMANO_XINGAMENTO,
        constantes.HUMANO_AG_CANCELAMENTO,
        constantes.HUMANO_INSTRUCAO,
        constantes.HUMANO_OFERTA_BRINDE,
    }
    # A ação do turno que a liberação não solta segura pela ação.
    assert constantes.HUMANO_ACAO_PESSOA in deixa(motivos, [constantes.ACAO_JURIDICO_FRAUDE_OFENSA])


# ── depois do envio: a conversa continua na Caixa Humano ───────────────────


def _triar(msgs: list, ctx: dict, conversa: Any) -> humano.Triagem:
    return humano.triar(
        conversa,
        msgs,
        ctx,
        so_humano=(),
        gatilho=msgs[-1],
        agente=True,
        postado=acao_pessoa.POSTADO_SIM,
        agora=AGORA,
    )


def test_a_acao_da_liberacao_continua_na_caixa_humano():
    """A resposta saiu com a ação do MODELO para depois (a exceção, que o código não vê): a
    conversa fica na Caixa Humano com ela enquanto a marca vale; sem o `solto` na marca, só as
    etiquetas ficavam."""
    turno = AGORA - timedelta(minutes=20)
    marca = {
        "turno": turno.timestamp(),
        "ate": (AGORA + timedelta(minutes=2)).timestamp(),
        "acoes": [constantes.ACAO_EXCECAO],
        "solto": True,
    }
    conv = _conv(
        aguardando_resposta=False,
        ultima_do_cliente_em=turno,
        ultima_da_loja_em=AGORA,
        sem_resposta_necessaria=False,
        dados={humano.CHAVE_POS_ENVIO: marca},
    )
    msgs = [_menu(), *_cli("Vocês conseguem abrir uma exceção e trocar a cor?")]
    t = _triar(msgs, CTX_POSTADO, conv)
    assert t.pos_envio and constantes.HUMANO_ACAO_PESSOA in t.motivos
    assert constantes.ACAO_EXCECAO in t.assuntos
    sem_solto = _conv(
        **{**vars(conv), "dados": {humano.CHAVE_POS_ENVIO: {**marca, "solto": False}}}
    )
    assert constantes.ACAO_EXCECAO not in _triar(msgs, CTX_POSTADO, sem_solto).assuntos
    # Uma pessoa respondeu depois: sai da fila.
    respondida = _conv(**{**vars(conv), "ultima_da_loja_em": AGORA + timedelta(minutes=30)})
    assert _triar(msgs, CTX_POSTADO, respondida).motivos == ()


# ── a Amazon ───────────────────────────────────────────────────────────────


def test_a_amazon_saiu_das_plataformas_sem_automatico():
    assert "amazon" not in constantes.PLATAFORMAS_SEM_AUTO
    assert set(constantes.PLATAFORMAS_ROBO) == set(constantes.PLATAFORMAS_SEM_AUTO)
    # O e-mail da Amazon (o Gmail da conta) tem envio; o da ponte (Tuta) continua só de pessoa.
    assert constantes.motivo_canal_sem_envio("email", "amazon", {}) is None
    assert constantes.motivo_canal_sem_envio("email", "amazon", {"fonte": "tuta"}) is not None
    conversa = types.SimpleNamespace(plataforma="amazon", canal="email", dados={}, etiqueta=None)
    from tests.test_atendimento_agente_verificador import _proposta

    assert (
        verificador.por_que_nao_verifica(_final(), _proposta(), _ctx(), _base(), conversa) is None
    )


# ── O corte tentado e a liberação ─────────────────────────────────────────────────────────────


def _corte(segundo: dict[str, Any] | None, *, saiu: bool = False) -> Any:
    from app.services.atendimento.agente import Corte

    registro: dict[str, Any] = {"saiu": saiu}
    if segundo is not None:
        registro["verificador"] = segundo
    return Corte(saiu=saiu, registro=registro)


@pytest.mark.parametrize(
    ("segundo", "perigo"),
    [
        ({"ok": False, "problemas": [verificador.NEGA], "motivos": []}, True),
        ({"ok": False, "problemas": [verificador.CAMINHO], "motivos": []}, True),
        ({"ok": False, "problemas": [verificador.SEM_LASTRO], "motivos": ["promete o Pix"]}, True),
        (
            {
                "ok": False,
                "problemas": [verificador.SEM_LASTRO],
                "motivos": [],
                "afirma_sem_lastro": ["o reembolso integral está aprovado"],
            },
            True,
        ),
        (
            {"ok": False, "problemas": [verificador.SEM_LASTRO], "motivos": ["cita a bateria"]},
            False,
        ),
        ({"ok": True, "problemas": [], "motivos": []}, False),
        (None, False),
    ],
)
def test_a_liberacao_nao_passa_por_cima_do_perigo_no_resto_do_corte(
    segundo: dict[str, Any] | None, perigo: bool
) -> None:
    from app.services.atendimento.agente import _perigo_no_corte_para_a_liberacao

    assert _perigo_no_corte_para_a_liberacao(_corte(segundo)) is perigo
    # Sem corte, ou com o corte que saiu, a liberação segue como está.
    assert _perigo_no_corte_para_a_liberacao(None) is False
    assert _perigo_no_corte_para_a_liberacao(_corte(segundo, saiu=True)) is False


# ── A promessa de ação da equipe sai e a conversa fica marcada ────────────────────────────────


def _conf_da_liberacao(*marcas: str, na_liberacao: bool = True) -> types.SimpleNamespace:
    ressalvas: dict[str, Any] = {"problemas": list(marcas)}
    if na_liberacao:
        ressalvas["na_liberacao"] = True
    return types.SimpleNamespace(registro={"ok": True, "ressalvas": ressalvas})


def test_a_promessa_solta_marca_a_conversa_para_a_equipe():
    from app.services.atendimento.agente import _promessa_sem_marca

    ctx = _ctx(solto=True)
    assert _promessa_sem_marca(_conf_da_liberacao(verificador.PROMETE), ctx) is True
    # Sem a promessa, ou fora da liberação, nada marca.
    assert _promessa_sem_marca(_conf_da_liberacao(verificador.SEM_LASTRO), ctx) is False
    assert (
        _promessa_sem_marca(_conf_da_liberacao(verificador.PROMETE, na_liberacao=False), ctx)
        is False
    )
    assert _promessa_sem_marca(types.SimpleNamespace(registro=None), ctx) is False
    # A marca é a ação que a liberação deixa para depois do envio: não segura a resposta.
    ctx.acoes_codigo = [*ctx.acoes_codigo, constantes.ACAO_DADO_INDISPONIVEL]
    assert ctx.acoes_pos_envio == [constantes.ACAO_DADO_INDISPONIVEL]
    assert ctx.acoes_pessoa == []
    assert ctx.para_fatos()["acoes_pos_envio"] == [constantes.ACAO_DADO_INDISPONIVEL]
    # Com a conversa já marcada por outra ação, não marca de novo.
    assert _promessa_sem_marca(_conf_da_liberacao(verificador.PROMETE), ctx) is False
