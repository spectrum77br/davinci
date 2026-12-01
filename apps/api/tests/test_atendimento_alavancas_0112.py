"""As três alavancas que o dono escolheu em 01/12/2026 (o agente parado em ~30%).

1. "Liberar o simples": a resposta só de cortesia não fica presa pelo andamento aberto (chamado,
   devolução, reclamação); na medida da mala e no "o que é o anúncio", o anúncio vale como fonte
   da afirmação do verificador.
3. "Defeito como a equipe": o aparelho e o defeito, ou o passo simples, primeiro; o reset que avisa
   que apaga os dados sai (sem o aviso, continua só pessoa).

(A 2, o Mercado Livre de "observar" para responder, é configuração das lojas — sem código.)
Todos PUROS: nenhum chama o modelo.
"""

from __future__ import annotations

from typing import Any

import pytest

from app.services.atendimento import ia, validador
from app.services.atendimento.agente import checagens, custo, prompt, verificador
from app.services.atendimento.constantes import MODO_AUTO, RASCUNHO_PENDENTE
from tests.test_atendimento_agente_verificador import _veredito

# ─────────────── 1a. a cortesia com o andamento aberto ───────────────

ANDAMENTO = [
    "pedido com chamado ou devolução",
    "reclamação ou devolução aberta na plataforma",
    checagens.MOTIVO_EM_ANDAMENTO,
]


def _conferida(texto: str, motivos: list[str], categoria: str = "agradecimento") -> Any:
    return ia.SaidaConferida(
        texto=texto,
        categoria=categoria,
        precisa_humano=True,
        motivos=list(motivos),
        erros=[],
        status=RASCUNHO_PENDENTE,
        sem_auto=list(motivos),
    )


@pytest.mark.parametrize(
    "texto",
    [
        "Por nada! Qualquer coisa, estamos à disposição.",
        "De nada, nós que agradecemos!",
        "Bom dia! Tudo bem?",
        "Sentimos muito pelo transtorno.",
        # 01/12: as que a equipe mandou igual e o detector antigo não via
        "Nós que agradecemos! Se precisar de algo mais, é só chamar por aqui.",
        "Que bom que você está satisfeito com o aparelho! Agradecemos a atenção. Se precisar de"
        " algo, é só chamar por este chat.",
        "Claro, podemos ajudar, sim! Conte por aqui o que você precisa.",
        "Como podemos ajudar você?",
    ],
)
@pytest.mark.parametrize("motivo", ANDAMENTO)
def test_a_cortesia_nao_fica_presa_pelo_andamento(texto, motivo):
    s = checagens.separar_avisos(
        _conferida(texto, [motivo]), modo=MODO_AUTO, pessoa_do_modelo=False
    )
    assert s.motivos == [] and s.sem_auto == [] and not s.precisa_humano
    assert motivo in s.avisos


@pytest.mark.parametrize(
    "texto",
    [
        "Por nada! O seu reembolso já foi aprovado.",
        "Bom dia! A devolução está em análise pela Shopee.",
        "De nada! Assim que o produto chegar, liberamos o estorno.",
        "Que bom que o reembolso saiu! Qualquer coisa, estamos à disposição.",
        "Olá! A sua solicitação de devolução está aberta. Como podemos ajudar?",
    ],
)
def test_o_texto_que_fala_do_andamento_continua_preso(texto):
    s = checagens.separar_avisos(
        _conferida(texto, ANDAMENTO), modo=MODO_AUTO, pessoa_do_modelo=False
    )
    assert s.precisa_humano and set(ANDAMENTO) <= set(s.motivos)


def test_a_cortesia_so_solta_o_andamento_nao_o_resto():
    duro = "palavra de alerta na conversa (procon)"
    s = checagens.separar_avisos(
        _conferida("Por nada!", [ANDAMENTO[0], duro]), modo=MODO_AUTO, pessoa_do_modelo=False
    )
    assert s.motivos == [duro] and s.precisa_humano


def test_a_cortesia_no_copiloto_nao_muda():
    c = _conferida("Por nada!", [ANDAMENTO[0]])
    assert checagens.separar_avisos(c, modo="copiloto", pessoa_do_modelo=False) is c


def test_a_escolha_pessoa_do_modelo_continua_valendo():
    s = checagens.separar_avisos(
        _conferida("Por nada!", [ANDAMENTO[0]]), modo=MODO_AUTO, pessoa_do_modelo=True
    )
    assert s.precisa_humano


# ─────────────── 1b. o anúncio como fonte na mala e no "o que é o anúncio" ───────────────

DO_ANUNCIO = ["pedido", "espec:58252691738", "ficha:58252691738"]


def _nao(afirmacao: str) -> verificador.Resultado:
    v = _veredito(
        ok_para_envio_automatico=False, motivos=["o motivo"], afirma_sem_lastro=[afirmacao]
    )
    return verificador.Resultado(
        ok=False, veredito=verificador.Veredito(**v), pediu=True, uso=custo.Uso(custo_usd=0.002)
    )


@pytest.mark.parametrize(
    ("categoria", "afirmacao"),
    [
        ("espec_mala", "a mala de 20 polegadas mede 55 x 35 x 23 cm"),
        ("espec_mala", "as rodinhas giram 360 graus"),
        ("o_que_e_o_anuncio", "este anúncio reúne os modelos C3, C6 e C51"),
    ],
)
def test_na_mala_e_no_anuncio_o_anuncio_vale_como_fonte(categoria, afirmacao):
    r = verificador.so_o_perigoso_segura(
        _nao(afirmacao), evidencias=DO_ANUNCIO, categoria=categoria
    )
    assert r.ok and r.ressalva_afirmacoes == (afirmacao,)


@pytest.mark.parametrize("categoria", ["espec_celular", "opiniao_recomendacao", None])
def test_nos_outros_assuntos_o_anuncio_sozinho_continua_segurando(categoria):
    r = verificador.so_o_perigoso_segura(
        _nao("tem carregamento sem fio"), evidencias=DO_ANUNCIO, categoria=categoria
    )
    assert not r.ok


def test_a_afirmacao_do_pedido_continua_segurando_na_mala():
    r = verificador.so_o_perigoso_segura(
        _nao("o seu pedido já foi enviado"), evidencias=DO_ANUNCIO, categoria="espec_mala"
    )
    assert not r.ok


def test_sem_o_anuncio_citado_a_mala_continua_segurando():
    r = verificador.so_o_perigoso_segura(
        _nao("as rodinhas giram 360 graus"), evidencias=["pedido"], categoria="espec_mala"
    )
    assert not r.ok


def test_a_caracteristica_fora_do_anuncio_continua_pedindo_a_equipe():
    r = verificador.so_o_perigoso_segura(
        _nao("as rodinhas giram 360 graus"),
        evidencias=DO_ANUNCIO,
        categoria="espec_mala",
        checagens_feitas=[checagens.CARACTERISTICA_FORA_DO_ANUNCIO],
    )
    assert not r.ok


# ─────────────── 3. o defeito como a equipe ───────────────


@pytest.mark.parametrize(
    "texto",
    [
        "Se já reiniciou, faça a restauração de fábrica. Antes, faça o backup: ela apaga os dados.",
        "Pode fazer um reset de fábrica, mas salve as suas fotos antes, porque apaga tudo.",
        "Tente formatar o aparelho; os dados serão apagados, então faça uma cópia de segurança.",
    ],
)
def test_o_reset_com_o_aviso_dos_dados_sai(texto):
    assert validador.sugere_reset(texto)
    assert not validador.sugere_reset_sem_aviso(texto)


@pytest.mark.parametrize(
    "texto",
    [
        "sugiro fazer um reset de fabrica no aparelho!",
        "Faça a restauração de fábrica pelo menu Configurações.",
    ],
)
def test_o_reset_sem_o_aviso_continua_so_pessoa(texto):
    assert validador.sugere_reset_sem_aviso(texto)


def test_sem_reset_nada_muda():
    assert not validador.sugere_reset_sem_aviso("Reinicie o aparelho e veja se volta ao normal.")


def test_a_orientacao_do_defeito_e_a_da_equipe():
    texto = prompt.ORIENTACAO["defeito"]
    assert "sem o aparelho ou o que acontece, pergunte só isso" in texto
    assert "backup antes" in texto
    assert "Não diagnostique nem sugira reset" not in texto
