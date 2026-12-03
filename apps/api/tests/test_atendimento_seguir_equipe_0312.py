"""Seguir o que a equipe arrumou (03/12/2026).

O Eduardo: "a gente tem que basicamente dar o recurso para o agente seguir as respostas que estão
travadas, o que foi arrumado pela equipe, e de jeito NENHUM adicionar mais travas nele, que acaba
cancelando várias respostas". Só soltam (a régua que só solta está em
`test_atendimento_juiz_edicao.py`):

1. O fecho de cortesia ("Por nada! Qualquer coisa, estamos à disposição.") que diz o mesmo que a
   resposta da equipe no banco ("mesma"/"serve") não fica preso pelo chamado aberto
   (`checagens.DURAS_QUE_O_BANCO_SOLTA`); o texto que fala de algo, o "ok/sim" depois da oferta e
   as regras de texto continuam duras (a revisão de 03/12/2026: o banco lê só o turno do cliente).
2. Sem o banco, a cortesia continua como antes: a 1ª camada segura e a conferência com o banco
   roda (é ela que solta a devolução e o chamado na triagem da Caixa Humano).
3. O "ok, obrigada" depois da promessa ou da espera da loja não é o "sim" a uma oferta — mas a
   loja que perguntou, ofereceu, deu escolha ou falou de pessoa, mesmo sem "?", continua segurando.
4. A conferência com o banco depois do verificador também roda no assunto que está nas listas do
   canal mas o portão do assunto prende (fora do `auto_agente`).

Todos PUROS: nenhum chama o modelo.
"""

from __future__ import annotations

import asyncio
import itertools
import types
from typing import Any

import pytest

from app.services.atendimento import ia
from app.services.atendimento.agente import checagens, confere_banco, verificador
from app.services.atendimento.constantes import (
    MODO_AUTO,
    MODO_COPILOTO,
    PROMPT_VERSAO_AGENTE,
    RASCUNHO_PENDENTE,
)
from tests.test_atendimento_agente_pacote import _cliente, _loja
from tests.test_atendimento_agente_verificador import _CONVERSA, _base, _ctx

CORTESIA = "Por nada! Qualquer coisa, estamos à disposição."
ORIENTACAO = "Olá! O chamado segue em análise com a transportadora."
# Os falsos "só cortesia" que a revisão de 03/12/2026 achou (`so_cortesia_no_rascunho` aceita).
AFIRMA_COM_CORTESIA = [
    "Que bom, o crédito volta para o seu cartão.",
    "Que bom, assim que o produto chegar aqui você recebe tudo de volta!",
    "Ficamos felizes em informar que não será necessário devolver o produto.",
    "Que bom, a Shopee já aprovou!",
    "Que bom, já está tudo resolvido!",
    "Claro, podemos ajudar, sim!",
]


def _conferida(texto: str = CORTESIA, categoria: str = "agradecimento") -> Any:
    return ia.SaidaConferida(
        texto=texto,
        categoria=categoria,
        precisa_humano=False,
        motivos=[],
        erros=[],
        status=RASCUNHO_PENDENTE,
    )


def _aplicar(pendencias: list, *, texto: str = CORTESIA, modo: str = MODO_AUTO, **kw: Any):
    return checagens.aplicar(
        _conferida(texto),
        checagens.Checagens(pendencias=list(pendencias)),
        acoes_pessoa=[],
        modo=modo,
        **kw,
    )


def _segura(final: Any) -> bool:
    return bool(final.precisa_humano or final.sem_auto or final.erros)


ANDAMENTO = checagens._pessoa(checagens.EM_ANDAMENTO, checagens.MOTIVO_EM_ANDAMENTO)
APOS_OFERTA = checagens._suave(
    checagens.GENERICA_APOS_OFERTA, checagens.MOTIVO_GENERICA_APOS_OFERTA
)


# ─────────────── 1. o fecho de cortesia que bateu com o banco ───────────────


@pytest.mark.parametrize(
    "texto",
    [
        CORTESIA,
        "De nada, nós que agradecemos!",
        "Bom dia! Tudo bem?",
        "Nós que agradecemos! Se precisar de algo mais, é só chamar por aqui.",
    ],
)
def test_o_banco_solta_o_fecho_de_cortesia_com_o_chamado_aberto(texto):
    assert checagens.so_fecho_de_cortesia(texto)
    # Sem o banco, como antes: segura (e a conferência com o banco roda).
    assert _segura(_aplicar([ANDAMENTO], texto=texto))
    solto = _aplicar([ANDAMENTO], texto=texto, banco=True)
    assert not _segura(solto)
    # Vira aviso: a pessoa e o verificador leem.
    assert checagens.MOTIVO_EM_ANDAMENTO in solto.avisos


@pytest.mark.parametrize(
    "texto",
    [
        ORIENTACAO,
        "Por nada! A devolução já foi aprovada e o reembolso sai em 2 dias.",
        "Olá! Pode acompanhar pelo app, em Minhas compras.",
        *AFIRMA_COM_CORTESIA,
    ],
)
def test_o_texto_que_fala_de_algo_continua_preso_mesmo_com_o_banco(texto):
    # A conferência com o banco lê só o turno do cliente: não vê o chamado aberto.
    assert not checagens.so_fecho_de_cortesia(texto)
    assert _segura(_aplicar([ANDAMENTO], texto=texto, banco=True))


def test_o_banco_nao_solta_o_ok_depois_da_oferta():
    # "Quer que eu cancele?" → "sim" → "Combinado!": o banco não vê a oferta da loja.
    for texto in (CORTESIA, "Combinado! Qualquer coisa, é só chamar por aqui.", ORIENTACAO):
        assert _segura(_aplicar([APOS_OFERTA], texto=texto, banco=True))
        assert _segura(_aplicar([ANDAMENTO, APOS_OFERTA], texto=texto, banco=True))


# As regras de TEXTO continuam duras com o banco (o Eduardo: Pix, promessa, Ag. cancelamento, o
# que a equipe diz do produto, a região, a recusa da troca no defeito).
DURAS_COM_O_BANCO = sorted(checagens.DURAS - checagens.DURAS_QUE_O_BANCO_SOLTA)


@pytest.mark.parametrize("codigo", DURAS_COM_O_BANCO)
def test_o_banco_nao_solta_as_outras_duras(codigo):
    p = checagens._pessoa(codigo, f"motivo {codigo}")
    assert _segura(_aplicar([p], texto=CORTESIA, banco=True))
    assert _segura(_aplicar([p, ANDAMENTO], texto=CORTESIA, banco=True))


def test_o_banco_solta_so_o_andamento():
    assert checagens.DURAS_QUE_O_BANCO_SOLTA == {checagens.EM_ANDAMENTO}
    for codigo in (
        checagens.GENERICA_APOS_OFERTA,
        checagens.PIX_OU_BANCO,
        checagens.PROMETE_RESULTADO,
        checagens.CONTRA_A_EQUIPE,
        checagens.AG_CANCELAMENTO_NA_RESPOSTA,
        checagens.REGIAO_CONTRADIZ,
        checagens.TROCA_NEGADA_NO_DEFEITO,
        checagens.CAMINHO_FORA_DA_PLATAFORMA,
        checagens.ACAO_DE_PESSOA,
        "verificador",
    ):
        assert codigo in checagens.DURAS and codigo not in checagens.DURAS_QUE_O_BANCO_SOLTA


def test_o_responde_e_marca_duro_continua_com_o_banco():
    duro = checagens._pessoa(
        checagens.RESPONDE_E_MARCA,
        "com a devolução aberta, a resposta dá o reembolso como certo na disputa — pessoa",
    )
    assert _segura(_aplicar([duro, ANDAMENTO], texto=CORTESIA, banco=True))


def test_no_copiloto_o_banco_nao_muda_nada():
    for p in (ANDAMENTO, APOS_OFERTA):
        antes = _aplicar([p], texto=CORTESIA, modo=MODO_COPILOTO)
        depois = _aplicar([p], texto=CORTESIA, modo=MODO_COPILOTO, banco=True)
        assert antes == depois


def test_so_solta_nunca_prende():
    """Toda combinação de pendências, textos, modos e virada: com o banco, o que saía continua
    saindo, e o que segurava só diminui (sem o banco, é o de antes de 03/12/2026)."""
    amostra = [
        ANDAMENTO,
        APOS_OFERTA,
        checagens._pessoa(checagens.PIX_OU_BANCO, checagens.MOTIVO_PIX_OU_BANCO),
        checagens._pessoa(checagens.CONTRA_A_EQUIPE, "diz o 5G 'sim', mas a equipe diz 'não'"),
        checagens._suave(checagens.ASSUNTO_DE_PRODUTO, "assunto de produto"),
        checagens._bloqueia(checagens.ROTULO_INTERNO, "rótulo interno"),
    ]
    textos = (CORTESIA, ORIENTACAO, AFIRMA_COM_CORTESIA[0])
    for n in range(len(amostra) + 1):
        for combo in itertools.combinations(amostra, n):
            for texto, modo, virada in itertools.product(
                textos, (MODO_AUTO, MODO_COPILOTO), (False, True)
            ):
                antes = _aplicar(list(combo), texto=texto, modo=modo, virada=virada)
                depois = _aplicar(list(combo), texto=texto, modo=modo, virada=virada, banco=True)
                assert set(depois.sem_auto) <= set(antes.sem_auto)
                assert set(depois.motivos) <= set(antes.motivos)
                assert set(depois.erros) <= set(antes.erros)
                assert depois.precisa_humano <= antes.precisa_humano
                assert depois.status == antes.status or not depois.erros


def _ctx_do_banco(veredito: str | None, *, bateu: str | None = "par:b12", id_: str = "par:b12"):
    registro = {"id": id_, "veredito": veredito} if veredito else None
    return types.SimpleNamespace(banco_bateu=bateu, banco_confere=registro)


def test_seguiu_a_equipe_so_com_o_texto_conferido():
    assert confere_banco.seguiu_a_equipe(_ctx_do_banco("mesma"))
    assert confere_banco.seguiu_a_equipe(_ctx_do_banco("serve"))
    # O padrão do tipo (a opção B e o "pelo tipo") não confere o texto: não conta.
    assert not confere_banco.seguiu_a_equipe(_ctx_do_banco("padrao"))
    assert not confere_banco.seguiu_a_equipe(_ctx_do_banco("diferente", bateu=None))
    assert not confere_banco.seguiu_a_equipe(_ctx_do_banco("mesma", bateu=None))
    assert not confere_banco.seguiu_a_equipe(_ctx_do_banco("mesma", id_="par:b99"))
    assert not confere_banco.seguiu_a_equipe(_ctx_do_banco(None))
    assert not confere_banco.seguiu_a_equipe(types.SimpleNamespace())


# ─────────────── 2. sem o banco, a cortesia como antes ───────────────


def _rascunho(texto: str | None, **fatos: Any) -> Any:
    kw = {"texto": texto} if texto is not None else {}
    return types.SimpleNamespace(
        categoria="agradecimento",
        prompt_versao=PROMPT_VERSAO_AGENTE,
        fatos={"agente": {"acoes_pessoa": [], "checagens": []}, **fatos},
        **kw,
    )


CANAL = types.SimpleNamespace(
    modo=MODO_AUTO,
    auto_categorias=["agradecimento", "rastreio"],
    auto_agente=["agradecimento", "rastreio"],
    auto_orientacao=[],
)


def test_sem_o_banco_a_cortesia_continua_presa_pelo_andamento():
    # A 1ª camada segura: é o que leva à conferência com o banco (`solta_a_pessoa`), a única que
    # solta a devolução e o chamado na triagem da Caixa Humano (a revisão de 03/12/2026).
    assert _segura(_aplicar([ANDAMENTO], texto=CORTESIA))
    assert _segura(_aplicar([ANDAMENTO], texto=CORTESIA, virada=True))
    for fatos in ({"chamados_abertos": 1}, {"devolucoes": 1}):
        assert ia.trava_do_agente(_rascunho(CORTESIA, **fatos), CANAL) == "em_andamento"
    assert ia.trava_do_agente(_rascunho(CORTESIA), CANAL, etiquetas={"devolucao"}) == "em_andamento"


def test_o_verificador_le_o_texto_que_o_envio_le(monkeypatch):
    """A conferência do canal antes do verificador passa o texto do rascunho à trava do envio (o
    texto igual ao do banco): sem ele, o verificador não rodava no rascunho que o envio soltaria."""
    vistos: list[str | None] = []

    def _trava(rascunho: Any, *_a: Any, **_k: Any) -> None:
        vistos.append(getattr(rascunho, "texto", None))

    monkeypatch.setattr(ia, "trava_do_agente", _trava)
    no_canal = verificador.por_que_nao_verifica_no_canal
    assert no_canal("agradecimento", _ctx(), _base(), _CONVERSA, CANAL, texto=CORTESIA) is None
    assert no_canal("agradecimento", _ctx(), _base(), _CONVERSA, CANAL) is None
    assert vistos == [CORTESIA, None]


# ─────────────── 3. o "ok, obrigada" depois da promessa da loja ───────────────

PROMESSA = "Vamos verificar com a transportadora e te retornamos em até 24 horas."
ESPERA = "Aguarde, por favor, que estamos verificando com a transportadora."
PERGUNTA = "Quer que eu te passe as cores disponíveis?"
OFERECE_PESSOA = "Posso chamar um atendente da nossa equipe para continuar?"
# A oferta sem "?" (a revisão de 03/12/2026): o "ok, obrigada" pode ser o "sim".
OFERTAS_SEM_INTERROGACAO = [
    "Posso abrir a troca pra você.",
    "Podemos enviar outra cor se preferir.",
    "Se quiser, podemos trocar por outra cor.",
    "Se preferir, posso abrir a troca pra você.",
    "Caso prefira, podemos fazer o reembolso.",
    "Podemos fazer a troca por outro modelo, se preferir.",
    "Se preferir, a gente cancela o pedido. Aguarde que vamos verificar.",
    "Você prefere a troca ou o reembolso. Vamos verificar e retornamos.",
    "Vamos verificar e te retornamos. Se preferir falar com uma pessoa da equipe, é só avisar.",
    "A gente cancela o pedido e você compra de novo.",
    "Vamos verificar e te retornamos. Algo mais?",
]


def _apos(loja: str, *cliente: str, assunto: str = "agradecimento") -> list[str]:
    recentes = [
        _cliente("meu pedido não chegou", 60),
        _loja(loja, 10),
        *(_cliente(t, 1) for t in cliente),
    ]
    return [
        p.codigo for p in checagens.conferir_generica_apos_oferta(assunto, recentes, recentes[-1])
    ]


@pytest.mark.parametrize("loja", [PROMESSA, ESPERA])
@pytest.mark.parametrize(
    "cliente",
    [
        ("Ok, obrigada!",),
        ("Obrigado",),
        ("valeu",),
        ("ok", "obrigada"),
        ("Agradeço",),
        ("Combinado, obrigada!",),
    ],
)
def test_o_obrigado_depois_da_promessa_nao_segura(loja, cliente):
    assert _apos(loja, *cliente) == []


@pytest.mark.parametrize("loja", [PROMESSA, ESPERA])
@pytest.mark.parametrize(
    "cliente", [("ok",), ("sim",), ("Por favor, obrigada",), ("sim", "obrigada")]
)
def test_o_ok_sem_agradecer_e_o_sim_continuam_segurando(loja, cliente):
    assert _apos(loja, *cliente) == [checagens.GENERICA_APOS_OFERTA]


@pytest.mark.parametrize("loja", [PERGUNTA, OFERECE_PESSOA, *OFERTAS_SEM_INTERROGACAO])
@pytest.mark.parametrize(
    "cliente",
    [
        ("Ok, obrigada!",),
        ("Obrigado",),
        ("ok", "obrigada"),
        ("Combinado, obrigada!",),
        ("Perfeito, obrigada",),
        ("Beleza, obrigado",),
    ],
)
def test_depois_da_pergunta_ou_da_oferta_o_obrigado_continua_segurando(loja, cliente):
    # O "ok, obrigada" depois de "quer que eu te passe as cores?" ou de "posso abrir a troca pra
    # você." pode ser o "sim".
    assert _apos(loja, *cliente) == [checagens.GENERICA_APOS_OFERTA]


def test_o_obrigado_so_vale_nos_assuntos_genericos():
    assert _apos(PROMESSA, "Ok, obrigada!", assunto="rastreio") == []
    assert _apos(PROMESSA, "ok", assunto="rastreio") == []


# ─────────────── 4. a conferência com o banco e o portão do assunto ───────────────


class _Sessao:
    def __init__(self, canal: Any) -> None:
        self.canal = canal

    async def get(self, _modelo: Any, _id: Any) -> Any:
        return self.canal


def _ctx_do_canal(**fatos: Any) -> Any:
    agente = {"modo": MODO_AUTO, "pistas_orientacao": [], "pistas_turno": [], **fatos}
    return types.SimpleNamespace(canal_id=7, para_fatos=lambda: dict(agente))


def _ja_sai(canal: Any, categoria: str, ctx: Any | None = None) -> bool:
    return asyncio.run(
        confere_banco._assunto_ja_sai(_Sessao(canal), ctx or _ctx_do_canal(), categoria)
    )


def test_o_banco_confere_o_assunto_que_o_portao_prende_nas_listas():
    canal = types.SimpleNamespace(
        modo=MODO_AUTO,
        auto_categorias=["agradecimento", "rastreio", "prazo_entrega"],
        auto_agente=["agradecimento"],
        auto_orientacao=[],
    )
    # Nas listas e o portão deixa: não precisa conferir (como antes).
    assert _ja_sai(canal, "agradecimento")
    # Nas listas mas fora do `auto_agente`: o portão prende — confere (o banco pode soltar).
    assert ia.trava_do_agente(_rascunho(CORTESIA), canal) is None
    r = _rascunho(CORTESIA)
    r.categoria = "rastreio"
    assert ia.trava_do_agente(r, canal) == "assunto_nao_liberado_agente"
    assert not ia.assunto_sai_sem_o_banco(r, canal)
    assert not _ja_sai(canal, "rastreio")
    # Fora das listas: confere (como antes).
    assert not _ja_sai(canal, "reembolso")
    # Na dúvida (os fatos do agente quebram), confere.

    def _quebra() -> dict:
        raise RuntimeError("sem fatos")

    assert not _ja_sai(
        canal, "agradecimento", types.SimpleNamespace(canal_id=7, para_fatos=_quebra)
    )


def test_o_banco_so_confere_mais_que_antes():
    """`_assunto_ja_sai` só diz "já sai" onde a de antes dizia (nas listas): nunca deixa de
    conferir o que conferia — só soltar."""
    assuntos = ["agradecimento", "rastreio", "prazo_entrega", "reembolso", "defeito"]
    for cats, agente in itertools.product(
        itertools.combinations(assuntos, 2), itertools.combinations(assuntos, 1)
    ):
        canal = types.SimpleNamespace(
            modo=MODO_AUTO,
            auto_categorias=list(cats),
            auto_agente=[a for a in agente if a in cats],
            auto_orientacao=[],
        )
        for categoria in assuntos:
            if _ja_sai(canal, categoria):
                assert categoria in cats
