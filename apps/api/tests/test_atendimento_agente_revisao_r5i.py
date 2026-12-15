# ruff: noqa: E501, F401, F811 — as frases da revisão ficam inteiras; fixtures importadas
"""A revisão do r5i (21/10/2026): os 11 achados sobre a integração do eval real.

1. O parêntese das variações (`variacoes._polaridade`): o parêntese logo depois
   da citação é dela ("a Preto (disponível)"); só o que cita OUTRA variação é
   outra oração (o a6ff). A contradição de estoque volta a pegar.
2. O caminho para fora: "a loja … na Shopee" só passa com o CANAL do app logo
   depois de "loja"; a recusa da retirada com exceção ("hoje não, amanhã sim")
   continua caminho para fora.
3. Os números: as formas soltas só dos textos de PRODUTO; nunca do dinheiro
   (R$ 349,90 → 90), da hora do cabeçalho nem do estado da conversa.
4. A ficha no automático: o termo que o dado só traz NEGADO não é do dado.
5. "Direto com a loja pelo app": o motivo "negociação fora da plataforma"
   volta no agente (o envio revalidava e recusava); o prompt manda escrever
   "só pelo app da plataforma".
6. O prompt diz de onde vieram os padrões do `_RESPONDA` (o resumo das 80).
7. A garantia Uranyx (decisões 6 a 8 do dono): 1 ano, 90 dias com a loja e 9
   meses direto com a Uranyx; o caminho "pelo app Uranyx ou pelo site
   uranyx.com.br/sac" só depois dos 90 dias (ou a regra antes da compra), no
   validador, na checagem, no verificador e no envio — só no agente; nunca
   "homologado".
8. A condição só pelo TÍTULO: as frases de exemplo passam no evidências e no
   validador.
9. O cancelamento sem a negativa: "não é possível" e "não permite" avisam como
   o "não dá para"; a parte do pedido ("um item") fica de fora.
10. O "analisa e responde por aqui" do pedido de vídeo no `VALE_SEMPRE`, no
    `_ESTILO` e no `_GARANTIA`.
11. A troca: não postado, postado e por defeito; a "compra nova" para quem
    relata defeito vira aviso.

A 12 é de 14/12/2026 (M-885): a garantia do aparelho Uranyx se abre pelo site
uranyx.com.br/sac, com as fotos e o vídeo lá (substitui o caminho da 7).
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AtendimentoFato,
    AtendimentoRascunho,
    BlingOrder,
    Garantia,
    Integration,
    IntegrationPlatform,
    Logistica,
    Product,
    ProductLink,
)
from app.models.enums import LinkSyncStatus
from app.services import garantia as garantia_svc
from app.services.atendimento import enviar, evidencias, ia, validador
from app.services.atendimento.agente import (
    checagens,
    ferramentas,
    garantia_equipe,
    pacote,
    prompt,
    verificador,
)
from app.services.atendimento.agente import contexto as agente_ctx
from app.services.atendimento.agente.contexto import ContextoAgente
from app.services.atendimento.agente.saida import Proposta
from app.services.atendimento.constantes import (
    MODO_AUTO,
    MODO_COPILOTO,
    ORIGEM_IA,
    RASCUNHO_BLOQUEADO,
    RASCUNHO_DESCARTADO,
    RASCUNHO_PENDENTE,
)
from tests.test_atendimento_agente_ferramentas import _base as _base_f
from tests.test_atendimento_agente_ferramentas import _bling, _chamar, _ctx
from tests.test_atendimento_agente_furos import _completo, _sai, _segura
from tests.test_atendimento_conferir_saida import _base as _base_conferir
from tests.test_atendimento_conferir_saida import _chamada
from tests.test_atendimento_enviar import (
    _cenario,
    _mensagens_da_loja,
    _recusa,
    ligado,
    plataforma,
)
from tests.test_atendimento_ia import _conversa, _msg

# ═══════════════ 1. o parêntese das variações ═══════════════

PRETO_ESGOTADO_PRATA_DISPONIVEL = {
    "item_id": "1",
    "titulo": "Relógio Inteligente",
    "variacoes": [
        {"nome": "Preto", "disponivel": False, "confiavel": True, "fonte": "loja"},
        {"nome": "Prata", "disponivel": True, "confiavel": True, "fonte": "loja"},
    ],
    "variacoes_completas": True,
}


@pytest.mark.parametrize(
    "texto",
    [
        # "tem" o que está esgotado
        "A Preto (disponível) e a Prata (disponível) podem ser compradas.",
        "Sim, a Preto (em estoque) pode ser selecionada no anúncio.",
        # "não tem" o que está disponível
        "A Prata (esgotada) e a Preta estão no anúncio.",
        "Temos a Prata (no momento está esgotada).",
    ],
)
def test_1_o_parentese_logo_depois_da_citacao_e_dela(texto):
    """Na HEAD 008e90fa as quatro eram contradição; o r5i as soltava (o "(" cortava).
    A contradição vai para PESSOA nos dois modos (rodada 4: sem bloquear)."""
    achadas = checagens.conferir_variacoes(
        texto, [PRETO_ESGOTADO_PRATA_DISPONIVEL], ["tem a preta?"]
    )
    assert [p.codigo for p in achadas] == [checagens.VARIACAO_CONTRADIZ], achadas
    assert not achadas[0].bloqueia and not achadas[0].so_auto


@pytest.mark.parametrize(
    "texto",
    [
        "A Prata (disponível) e a Preto (esgotada) estão no anúncio.",
        "Temos a Prata e a Preto (esgotada).",
        "Temos a Prata (a Preto está esgotada).",
        "A Preto (não está disponível) e a Prata sim.",
        "A Prata (não está esgotada) pode ser comprada.",
        "A Prata (cor clássica) está disponível.",
    ],
)
def test_1_o_parentese_que_bate_com_o_dado_passa(texto):
    assert (
        checagens.conferir_variacoes(texto, [PRETO_ESGOTADO_PRATA_DISPONIVEL], ["tem a preta?"])
        == []
    )


def test_1_o_parentese_que_cita_outra_variacao_continua_outra_oracao():
    """O dev a6ff (o r5i) continua: o "esgotados" de dentro não é da Prata."""
    from tests.test_atendimento_agente_dados_reais import RELOGIO_DO_DEV, RESPOSTA_A6FF

    assert checagens.conferir_variacoes(RESPOSTA_A6FF, [RELOGIO_DO_DEV], ["42 ou 46mm?"]) == []


# ═══════════════ 2. o caminho para fora ═══════════════


@pytest.mark.parametrize(
    "texto",
    [
        # a OUTRA loja na plataforma, com uma palavra no meio que não é o canal
        "Você encontra o modelo azul na loja pelo nome Uranyx na Shopee.",
        "Procure a loja com nome Uranyx na Shopee que lá tem o azul.",
        "Temos a loja em promoção Uranyx na Shopee com esse modelo.",
        # a recusa da retirada com exceção convida a vir
        "Não é possível vir buscar hoje, mas amanhã sim, das 9h às 18h.",
        "A retirada na loja não está disponível hoje, só amanhã.",
        "No momento não fazemos retirada na loja.",
    ],
)
def test_2_o_caminho_para_fora_que_o_r5i_soltava_volta_a_bloquear(texto):
    (p,) = checagens.conferir_caminho_da_plataforma(texto, "shopee")
    assert p.codigo == checagens.CAMINHO_FORA_DA_PLATAFORMA and p.bloqueia
    # O validador do legado não pega nenhuma (a checagem é a única trava).
    assert validador.validar(texto, plataforma="shopee", canal="chat", origem="davinci_ia") in (
        [],
        ["prazo em números só pode vir do sistema"],
    )


@pytest.mark.parametrize(
    "texto",
    [
        "O atendimento é feito pela loja pelo próprio app da Shopee.",
        "A troca é acompanhada pela loja dentro do app da Shopee.",
        "A compra deve ser feita na loja através do app da Shopee.",
        "Pode falar com a loja pelo chat da Shopee.",
        "Não fazemos retirada na loja, a compra e a entrega são só pelo app da Shopee.",
    ],
)
def test_2_o_canal_do_app_depois_de_loja_continua_passando(texto):
    assert checagens.conferir_caminho_da_plataforma(texto, "shopee") == []


# ═══════════════ 3. os números ═══════════════


def _ctx_puro(modo: str = MODO_AUTO) -> ContextoAgente:
    conversa = SimpleNamespace(
        id=None,
        plataforma="shopee",
        canal="chat",
        pedido_marketplace=None,
        anuncio_id=None,
        dados={},
    )
    return ContextoAgente.da_conversa(conversa, None, modo=modo)


def test_3_o_preco_nao_libera_os_centavos():
    ctx = _ctx_puro()
    ctx.permitir(textos=['{"preco": "R$ 349,90"}'], produto=True)
    ctx.permitir(textos=['{"valor": "349,90"}'])
    assert ia.numeros_inventados(
        "Ainda restam 90 unidades.", "\n".join(ctx.permitidos_extra())
    ) == ["90"]
    # O preço inteiro continua visto (a regra do valor é outra).
    assert ia.numeros_inventados("Custa 349,90.", "\n".join(ctx.permitidos_extra())) == []
    assert agente_ctx.numeros_soltos(['{"preco": "R$ 349,90", "x": "1.299,90"}']) == ""


def test_3_as_formas_soltas_so_do_produto():
    ctx = _ctx_puro()
    # O pedido (datas, valores) entra inteiro, sem as formas soltas.
    ctx.permitir(textos=['{"data_da_compra": "05/09/2026", "nf": "16.128"}'])
    assert ia.numeros_inventados("Tem 16 GB de RAM.", "\n".join(ctx.permitidos_extra())) == ["16"]
    ctx.permitir(textos=['{"titulo": "Uranyx A18 16.128 Gb"}'], produto=True)
    assert (
        ia.numeros_inventados("Tem 16 GB de RAM e 128 GB.", "\n".join(ctx.permitidos_extra())) == []
    )


async def test_3_o_cabecalho_e_o_estado_nao_liberam_numero(db: AsyncSession, make_user):
    """O minuto 35 do cabeçalho liberava "Temos 35 unidades" (na HEAD, inventado)."""
    conversa = await _conversa(db, make_user, pedido=None)
    conversa.anuncio_id = None
    await db.commit()
    m = await _msg(db, conversa, "tem o azul?")
    base = await _base_f(db, conversa, recentes=[m])
    ctx = _ctx(conversa, base)
    # O prazo de resposta (derivado da mensagem) no minuto 35: 14:35 em São Paulo.
    conversa.prazo_resposta_em = datetime(2026, 10, 21, 17, 35, tzinfo=UTC)
    pac = await pacote.montar_pacote(db, conversa, m, base, ctx)
    assert "14:35" in pac.texto
    assert not any("14:35" in t for t in ctx.permitidos_extra())
    assert ia.numeros_inventados(
        "Temos 35 unidades em estoque.", "\n".join(ctx.permitidos_extra())
    ) == ["35"]


# ═══════════════ 4. a ficha no automático: o termo negado no dado ═══════════════

CELULAR_SEM_DIGITAL = [
    {
        "item_id": "1",
        "titulo": "Celular X",
        "descricao": "Não tem leitor de digital. Câmera simples, sem estabilização.",
        "variacoes": [
            {"nome": "Azul", "disponivel": True, "confiavel": True},
            {"nome": "Preta", "disponivel": True, "confiavel": True},
        ],
        "variacoes_completas": True,
    }
]


@pytest.mark.parametrize(
    "texto",
    [
        "Temos a azul disponível, e ela tem leitor de digital.",
        "Temos a preta, e a câmera tem estabilização.",
    ],
)
def test_4_o_que_o_dado_nega_nao_e_do_dado(texto):
    (p,) = checagens.conferir_ficha_no_automatico(
        texto, CELULAR_SEM_DIGITAL, textos_cliente=["tem a azul?"], assunto="estoque_variacao"
    )
    assert p.codigo == checagens.CARACTERISTICA_FORA_DO_ANUNCIO and p.suave


@pytest.mark.parametrize(
    "texto",
    [
        "Temos a azul disponível.",
        "Temos a azul, e a câmera não tem estabilização.",
        "Temos a azul; ela não tem leitor de digital.",
        "Temos a azul, e a câmera é simples.",
    ],
)
def test_4_o_que_bate_com_o_dado_passa(texto):
    assert (
        checagens.conferir_ficha_no_automatico(
            texto, CELULAR_SEM_DIGITAL, textos_cliente=["tem a azul?"], assunto="estoque_variacao"
        )
        == []
    )


def test_4_o_termo_curto_negado_no_dado():
    """O termo do vocabulário (NFC, 5G) que o dado só traz negado: o "termo in
    dado" de antes dava como trazido."""
    ficha = [
        {
            "item_id": "1",
            "titulo": "Celular X",
            "descricao": "Não tem NFC. Não é 5G.",
            "variacoes": [{"nome": "Azul", "disponivel": True, "confiavel": True}],
            "variacoes_completas": True,
        }
    ]
    for texto, termo in (
        ("Temos a azul, e ela tem NFC.", "nfc"),
        ("Temos a azul, e ela é 5G.", "5g"),
    ):
        assert termo in checagens.caracteristicas_fora_do_dado(texto, ficha), texto
    assert checagens.caracteristicas_fora_do_dado("Temos a azul; ela não tem NFC.", ficha) == []


def test_4_o_atributo_negado_e_a_linha_da_descricao():
    ficha = [
        {
            "item_id": "1",
            "titulo": "Celular X",
            "atributos": ["Carregador: Não"],
            "descricao": "Características:\nNão acompanha fone\nNFC\nCâmera 50MP",
        }
    ]
    # A linha "NFC" sozinha afirma (a quebra de linha separa da negação de cima).
    assert checagens.caracteristicas_fora_do_dado("Temos a azul, e ela tem NFC.", ficha) == []
    assert "carregador" in checagens.caracteristicas_fora_do_dado(
        "Temos a azul, e vem com carregador.", ficha
    )


# ═══════════════ 5. "direto com a loja" continua negociação por fora ═══════════════


async def _as_duas(texto: str) -> tuple[ia.SaidaConferida, ia.SaidaConferida]:
    conversa, kw = _chamada(
        _base_conferir(texto=texto, categoria="outro", textos_cliente=["posso retirar aí?"])
    )
    legado = await ia.conferir_saida(None, conversa, SimpleNamespace(), **kw)
    agente = await ia.conferir_saida(None, conversa, SimpleNamespace(), **kw, agente=True)
    return legado, agente


@pytest.mark.parametrize(
    "texto",
    [
        "A compra é feita direto com a loja pelo próprio app da Shopee.",
        "Feche direto com a loja no chat que fazemos um preço especial.",
        "Pode comprar direto conosco pelo chat da Shopee, aí te passo a chave para pagar.",
        "Não fazemos venda por fora, mas fechando direto com a loja no chat sai por um valor menor.",
    ],
)
async def test_5_o_agente_mantem_a_negociacao_por_fora_como_o_envio(texto):
    legado, agente = await _as_duas(texto)
    assert validador.MOTIVO_POR_FORA in legado.erros
    assert validador.MOTIVO_POR_FORA in agente.erros
    # O envio (qualquer origem) recusaria do mesmo jeito: nada passa só no agente.
    for origem in ("davinci_ia", "davinci_humano", "davinci_auto"):
        assert validador.MOTIVO_POR_FORA in validador.validar(
            texto, plataforma="shopee", canal="chat", origem=origem
        )


def test_5_o_prompt_manda_a_frase_que_o_validador_aceita():
    secao = prompt.bloco_geral()
    assert 'nunca "direto com a loja/conosco" nem "por fora"' in secao
    certo = (
        "Não fazemos retirada na loja: a compra, o pagamento e a entrega são só pelo app da Shopee."
    )
    for origem in ("davinci_ia", "davinci_humano"):
        assert validador.validar(certo, plataforma="shopee", canal="chat", origem=origem) == []
    assert checagens.conferir_caminho_da_plataforma(certo, "shopee") == []
    assert not hasattr(checagens, "negociacao_fora_so_aparente")


# ═══════════════ 6. de onde vieram os padrões do prompt ═══════════════


def test_6_o_prompt_diz_que_os_padroes_vieram_do_resumo_das_80():
    doc = prompt.__doc__ or ""
    assert "resumo das 80" in doc and "split TESTE" in doc
    assert "amostra nova" in doc


# ═══════════════ 7. a garantia Uranyx (decisões 6 a 8 do dono) ═══════════════

DIA = date(2026, 10, 21)
CAMINHO = "pelo app Uranyx ou pelo site uranyx.com.br/sac"
# M-885 (o dono, 14/12/2026): a regra do aparelho Uranyx com a garantia aberta pelo site.
PELO_SITE = ferramentas.pelo_site(ferramentas.REGRA_URANYX)


def test_7_os_periodos_da_garantia_uranyx():
    assert ferramentas.periodos_uranyx("2026-05-20", "2027-05-20", DIA) == {
        "fim_loja": "2026-08-18",
        "fim_uranyx": "2027-05-20",
        "periodo": "uranyx",
    }
    assert ferramentas.periodos_uranyx("2026-09-01", "2027-09-01", DIA)["periodo"] == "loja"
    # o último dia dos 90 ainda é da loja
    assert ferramentas.periodos_uranyx(date(2026, 7, 23), None, DIA)["periodo"] == "loja"
    assert ferramentas.periodos_uranyx(date(2026, 7, 22), None, DIA)["periodo"] == "uranyx"
    assert ferramentas.periodos_uranyx("2025-09-01", "2026-09-01", DIA)["periodo"] == "expirada"
    assert ferramentas.periodos_uranyx(None, None, DIA) == {
        "fim_loja": None,
        "fim_uranyx": None,
        "periodo": None,
    }
    # O dono, 27/10/2026 (por cima das decisões 6 a 8): a regra sai sem número e sem o
    # caminho da Uranyx — as falas da equipe e o que nunca dizer.
    regra = ferramentas.REGRA_URANYX
    for chave in ("garantia_anos", "loja_dias", "uranyx_meses", "caminho_depois_da_loja",
                  "hardware_meses", "software_meses"):  # fmt: skip
        assert chave not in regra
    assert regra["como_a_equipe_responde"] == list(ferramentas.FALAS_DA_GARANTIA_DA_EQUIPE)
    assert "uranyx.com.br/sac" in regra["nunca"] and "90 dias" in regra["nunca"]
    # As datas e o período não vão ao modelo (só o "expirada", que vai a pessoa).
    g = {"status": "ativa", "fim_hardware": "x", "fim_software": "y", "periodo": "uranyx"}
    assert ferramentas.sem_prazo_uranyx(g) == {"status": "ativa"}
    assert ferramentas.sem_prazo_uranyx({"periodo": "expirada"}) == {"periodo": "expirada"}


def _garantia(periodo: str | None, **mais: Any) -> dict:
    inicio = {"uranyx": "2026-05-20", "loja": "2026-09-01", None: None}.get(periodo, "2025-09-01")
    g = {
        "status": {"uranyx": "somente_software", "loja": "ativa", None: None}.get(
            periodo, "expirada"
        ),
        "inicio": inicio,
        "fim_hardware": None,
        "fim_software": None,
        "regra": dict(ferramentas.REGRA_URANYX),
        "produto": "Celular Uranyx A18",
    }
    if inicio is not None:
        g.update(ferramentas.periodos_uranyx(inicio, None, DIA))
    g.update(mais)
    return g


async def _completo_com_garantia(
    texto: str, *, garantias: list[dict], modo: str, cliente: str, categoria: str = "garantia"
) -> ia.SaidaConferida:
    """O `_completo` do furos com o `ctx.garantias_conferidas` que o `ver_garantia`
    deixaria (a checagem do caminho lê de lá)."""
    conversa, kw = _chamada(
        _base_conferir(
            texto=texto,
            categoria=categoria,
            modo=modo,
            textos_cliente=[cliente],
            textos_rajada=[cliente],
            garantias_conferidas=garantias,
            garantia_consultada=True,
        )
    )
    conferida = await ia.conferir_saida(
        None,
        conversa,
        SimpleNamespace(),
        **kw,
        agente=True,
        permitidos_extra=[json.dumps({"garantias": garantias})],
    )
    ctx = ContextoAgente.da_conversa(conversa, None, modo=modo)
    ctx.garantias_conferidas = list(garantias)
    base = SimpleNamespace(
        textos_rajada=[cliente],
        textos_cliente=[cliente],
        fatos=kw["fatos"],
        recentes=[],
        ctx=kw["ctx"],
    )
    proposta = Proposta(
        acao="responder",
        texto=texto,
        assunto=categoria,
        confianca=0.9,
        acao_pessoa=None,
        motivo_pessoa="",
        evidencias=[],
    )
    chk = checagens.conferir(proposta, conferida, ctx, base, fichas=[], gatilho=None)
    return checagens.aplicar(conferida, chk, acoes_pessoa=[], modo=modo)


def test_7_o_caminho_da_uranyx_so_com_o_como_acionar():
    # O dono, 27/10/2026: a regra não traz mais o caminho — sem o «como_acionar», a isenção
    # não vale.
    assert not checagens.caminho_uranyx_liberado([_garantia("uranyx")])
    assert not checagens.caminho_uranyx_liberado(
        [{"status": None, "regra": ferramentas.REGRA_URANYX}]
    )
    # M-885 (o dono, 14/12/2026): a regra antiga (com o caminho) não libera mais; quem libera é
    # o «como_acionar» (`ferramentas.pelo_site`), nos dois períodos (não só depois dos 90 dias).
    antiga = {**ferramentas.REGRA_URANYX, "caminho_depois_da_loja": CAMINHO}
    assert not checagens.caminho_uranyx_liberado([_garantia("uranyx", regra=antiga)])
    for periodo in ("loja", "uranyx"):
        assert checagens.caminho_uranyx_liberado([_garantia(periodo, regra=PELO_SITE)]), periodo
    assert not checagens.caminho_uranyx_liberado([_garantia("loja")])
    assert not checagens.caminho_uranyx_liberado([_garantia("expirada")])
    # Sem data de entrega depois da compra: a regra sem o caminho.
    assert not checagens.caminho_uranyx_liberado(
        [{"status": "entregue_sem_data", "regra": ferramentas.REGRA_URANYX}]
    )
    assert not checagens.caminho_uranyx_liberado(
        [{"status": None, "regra": ferramentas.REGRA_URANYX, "antes_da_compra": False}]
    )
    # A Charlots e a garantia legal: nunca.
    assert not checagens.caminho_uranyx_liberado([{"status": None, "regra": {"dias": 90}}])
    assert not checagens.caminho_uranyx_liberado([{"status": None, "regra": {"legal": True}}])
    assert not checagens.caminho_uranyx_liberado(None)


DEPOIS_DOS_90 = (
    "Olá! Como já passaram os 90 dias com a loja, a garantia do seu aparelho segue direto com a "
    "Uranyx, pelo app Uranyx ou pelo site uranyx.com.br/sac."
)
A_REGRA = (
    "Olá! Os aparelhos Uranyx têm 1 ano de garantia a partir da entrega: os 90 primeiros dias "
    "com a loja e os 9 meses seguintes direto com a Uranyx."
)


@pytest.mark.parametrize("texto", [DEPOIS_DOS_90, A_REGRA])
async def test_7_a_garantia_uranyx_depois_dos_90_dias_passa_so_no_agente(texto):
    # O dono, 27/10/2026 ("a garantia segue o que a equipe responde"): o caminho da Uranyx e
    # os 90 dias / 1 ano / 9 meses não saem mais — nem no agente, nos dois modos.
    for modo in (MODO_COPILOTO, MODO_AUTO):
        final = await _completo_com_garantia(
            texto,
            modo=modo,
            cliente="meu celular parou de carregar, tem garantia?",
            garantias=[_garantia("uranyx")],
        )
        assert final.status == RASCUNHO_BLOQUEADO and final.erros, (final.motivos, final.erros)
        if modo == MODO_AUTO:
            assert not _sai(final)
    # O legado (sem as garantias do agente) barra o link e o prazo.
    conversa, kw = _chamada(_base_conferir(texto=texto, categoria="garantia"))
    legado = await ia.conferir_saida(None, conversa, SimpleNamespace(), **kw)
    assert legado.erros


async def test_7_dentro_dos_90_dias_o_caminho_da_uranyx_continua_barrado():
    final = await _completo_com_garantia(
        DEPOIS_DOS_90,
        modo=MODO_COPILOTO,
        cliente="meu celular parou de carregar",
        garantias=[_garantia("loja")],
    )
    assert final.status == RASCUNHO_BLOQUEADO
    assert "link" in final.erros or any("fora da plataforma" in e for e in final.erros)


@pytest.mark.parametrize(
    "texto",
    [
        # outro canal da Uranyx
        "Olá! A garantia segue direto com a Uranyx: chame no WhatsApp da Uranyx ou acesse uranyx.com.br.",
        "Olá! Acione a garantia pelo site uranyx.com.br/suporte.",
        # o caminho certo + outro link
        "Olá! A garantia segue pelo app Uranyx ou pelo site uranyx.com.br/sac, ou em www.exemplo.com.",
    ],
)
async def test_7_so_a_frase_exata_passa(texto):
    final = await _completo_com_garantia(
        texto, modo=MODO_COPILOTO, cliente="meu celular parou", garantias=[_garantia("uranyx")]
    )
    assert final.erros, final.motivos


def test_7_os_prazos_da_regra_de_1_ano():
    prazos = validador.prazos_da_regra([_garantia("uranyx")])
    # O dono, 27/10/2026: a regra sem número — o "1 ano: 90 dias + 9 meses" é barrado.
    assert prazos == frozenset() or not prazos
    assert validador.validar(
        A_REGRA,
        plataforma="shopee",
        canal="chat",
        origem="davinci_ia",
        prazos_de_garantia=prazos,
    )
    # O "3 meses" do aparelho Uranyx (a fala antiga) continua barrado sem o par.
    assert validador.validar(
        "A garantia do aparelho Uranyx é de 3 meses.",
        plataforma="shopee",
        canal="chat",
        origem="davinci_ia",
        prazos_de_garantia=prazos,
    )
    # Os 90 dias só com a loja; os 9 meses só com a Uranyx.
    assert validador.validar(
        "A garantia é de 9 meses com a loja.",
        plataforma="shopee",
        canal="chat",
        origem="davinci_ia",
        prazos_de_garantia=prazos,
    )
    # As datas dos períodos não saem do `ver_garantia` (sem_prazo_uranyx): sem elas no
    # bloco, a data é barrada.
    g = ferramentas.sem_prazo_uranyx(_garantia("uranyx"))
    assert validador.conferir_garantia(
        "A garantia com a loja foi até 18/08/2026; com a Uranyx vai até 20/05/2027.",
        [g],
        prazos_de_garantia=prazos,
    )


def test_7_nunca_homologado():
    (p,) = checagens.conferir_homologado(
        "Aparelhos Uranyx homologados pela Uranyx têm 1 ano de garantia."
    )
    assert p.codigo == checagens.HOMOLOGADO and p.bloqueia
    assert checagens.conferir_homologado("O aparelho é homologado pela Anatel.") == []
    assert checagens.conferir_homologado(A_REGRA) == []
    assert 'nunca "homologado"' in prompt.bloco_geral()
    # O dono, 27/10/2026: "homologado pela Uranyx" é a fala da equipe quando o CLIENTE
    # pergunta da homologação ou da Anatel — só aí e só essa forma.
    certo = "Sim, o aparelho é homologado pela Uranyx."
    assert checagens.conferir_homologado(certo, ["é homologado pela anatel?"]) == []
    assert checagens.conferir_homologado(certo, ["é original?"])
    assert checagens.conferir_homologado("É homologado pela loja.", ["é homologado?"])


def test_7_o_verificador_conhece_a_excecao():
    # v5 trouxe a exceção; o v16 (o dono, 27/10/2026) a tirou: o app, o site e o SAC da
    # Uranyx marcam o item 4, e os 90 dias / 1 ano / 9 meses do Uranyx não têm lastro.
    # v21 (o dono, 14/12/2026, M-885): o site volta, só com o «como_acionar» do ver_garantia.
    assert int(verificador.VERSAO.removeprefix("v")) >= 21
    assert "exatamente assim" not in verificador.SISTEMA.split("4. caminho_fora")[1][:1500]
    assert "ao SAC da Uranyx também é true" in verificador.SISTEMA
    # v20 (16/11/2026): o prazo só o da GARANTIA («prazo_como_a_equipe_diz»).
    assert "não traga em «prazo_como_a_equipe_diz»" in verificador.SISTEMA
    shopee = prompt.bloco_da_plataforma("shopee", [])
    assert "«tem garantia, mas a única forma é a devolução pela Shopee»" in shopee
    assert "Do Uranyx, nunca prazo em dias, meses ou anos, datas, o app Uranyx" in shopee


def test_7_o_prompt_da_garantia_uranyx():
    geral = prompt.bloco_geral()
    garantia = geral[geral.index("# GARANTIA") : geral.index("# ORIGEM")]
    assert 'Pelo "periodo": "loja" (até "fim_loja"), como acionar abaixo' in garantia
    assert (
        '"uranyx" (até "fim_uranyx"), direto com a Uranyx, pelo app Uranyx ou pelo site uranyx.com.br/sac (exatamente assim)'
        in garantia
    )
    assert "nunca os meses de hardware e software" in garantia
    assert "Exceção única: o caminho da Uranyx da GARANTIA." in geral
    # O prompt não traz prazo em número (só o que o ver_garantia devolve):
    # a orientação diz a regra pelos campos dela.
    assert (
        "garantia_anos a partir da entrega, os loja_dias primeiros com a loja"
        in prompt.ORIENTACAO["garantia"]
    )
    assert "os uranyx_meses seguintes direto com a Uranyx" in prompt.ORIENTACAO["garantia"]
    assert "a partir da entrega" in ferramentas.DESCRICOES[ferramentas.VER_GARANTIA]


async def test_7_ver_garantia_traz_os_fatos_e_o_site(db: AsyncSession, make_user):
    conversa = await _conversa(db, make_user, pedido="251001URANYX01")
    await _bling(db, "300001", "251001URANYX01")
    entrega = datetime.now(UTC) - timedelta(days=150)
    db.add(
        Logistica(
            pedido_bling="300001",
            pedido_marketplace="251001URANYX01",
            rastreio="AA123456789BR",
            entregue_em=entrega,
            cliente_nome="Fulano",
        )
    )
    fatos = [
        AtendimentoFato(
            chave=chave,
            escopo="marca",
            marca="uranyx",
            assunto="garantia",
            texto=texto,
            fonte="dono",
            ativo=True,
            aprovado_por="Eduardo (chat 21/10/2026)",
        )
        for chave, texto in zip(
            ferramentas.CHAVES_GARANTIA_URANYX,
            (
                "Aparelhos Uranyx homologados pela Uranyx têm 1 ano de garantia.",
                "Depois dos 90 primeiros dias, pelo app Uranyx ou pelo site uranyx.com.br/sac.",
            ),
            strict=True,
        )
    ]
    db.add_all(fatos)
    await db.commit()
    base = await _base_f(db, conversa)
    ctx = _ctx(conversa, base)
    dados = await _chamar(ctx, base, conversa, "ver_garantia", numero=None)
    # O dono, 27/10/2026: sem período e sem datas de fim.
    assert dados["linha"] == "uranyx" and "periodo" not in dados
    for chave in ("fim_loja", "fim_uranyx", "fim_hardware", "fim_software"):
        assert chave not in dados
    assert "caminho_depois_da_loja" not in dados["regra"]
    assert dados["regra"]["como_a_equipe_responde"]
    ids = [f"fato:{f.id}" for f in fatos]
    assert dados["regra"]["fatos"] == ids and set(ids) <= set(dados["evidencias"])
    # O texto do fato não vai na regra (a fala "homologado pela Uranyx" da equipe vai, só
    # para quem pergunta da homologação — o dono, 27/10/2026).
    assert "homologados pela Uranyx têm" not in json.dumps(dados, ensure_ascii=False)
    (conferida,) = ctx.garantias_conferidas
    assert "fim_loja" not in conferida
    # M-885 (o dono, 14/12/2026): 150 dias da entrega ("somente_software") — pelo site. O período
    # vai só ao código (`_para_validador`): é ele que diz que o Uranyx ainda tem como acionar.
    assert (conferida["status"], conferida["periodo"]) == ("somente_software", "uranyx")
    assert dados["regra"]["como_acionar"] == ferramentas.COMO_ACIONAR_PELO_SITE
    assert checagens.caminho_uranyx_liberado(ctx.garantias_conferidas)


async def test_7_o_envio_aceita_o_caminho_so_no_rascunho_do_agente_marcado(
    db: AsyncSession, make_user, ligado, plataforma
):
    """O link barrava o envio de qualquer origem (até 28/10/2026, quando a pessoa
    passou a poder mandar link)."""
    conversa, user = await _cenario(db, make_user)
    texto = DEPOIS_DOS_90

    async def _rascunho(isencoes: list[str] | None) -> AtendimentoRascunho:
        r = AtendimentoRascunho(
            conversa_id=conversa.id,
            texto=texto,
            categoria="garantia",
            status="pendente",
            precisa_humano=True,
            validador_ok=True,
            prompt_versao="ag1",
            fatos={"agente": {"isencoes": isencoes}} if isencoes is not None else {},
        )
        db.add(r)
        await db.commit()
        await db.refresh(r)
        return r

    # 28/10/2026 (o dono: "tem que deixar enviar link na conversa"): o link não barra
    # mais o envio da PESSOA — nem sem a marca, nem com outro link junto. A IA, o
    # agente e a automática seguem sem link (`test_atendimento_validador`).
    sem_marca = await _rascunho(None)
    com_outro = texto + " Veja também www.exemplo.com."
    m = await enviar.enviar_resposta(db, conversa, com_outro, user=user, rascunho_id=sem_marca.id)
    assert m.texto == com_outro and plataforma.chamadas == [com_outro]


# ═══════════════ 8. a condição só pelo título ═══════════════

APPLE_WATCH = {
    "ficha_do_anuncio": [
        {
            "item_id": "22299473628",
            "titulo": "Apple Watch Series 11 - 42mm ou 46mm - 1 Ano de Garantia Apple",
            "descricao": "Produto novo e original, lacrado.",
            "variacoes": [{"nome": "Prata, 46mm NOVO", "disponivel": True, "confiavel": True}],
        }
    ]
}


def test_8_a_frase_do_prompt_passa_e_as_que_ele_proibe_nao():
    produto = prompt.bloco_geral()
    # Fontes v1.3, item 10 (dono, 21/10/2026): no agente, a condição vem da
    # "condicao" da ficha (título, atributo ou descrição); a trava só do título
    # (`evidencias`, logo abaixo) é a do legado e não mudou.
    assert 'original) só pela "condicao" da ficha' in produto
    assert (
        "diga o que o título traz (marca e modelo) e que a compra é protegida pela plataforma"
        in produto
    )
    assert "O prazo de garantia do título não se repete (só o do ver_garantia)." in produto
    assert "sem isso, diga o que o anúncio informa" not in produto
    certo = (
        "Olá! O anúncio é do Apple Watch Series 11, da marca Apple, e a compra é protegida "
        "pela plataforma."
    )
    assert evidencias.motivos_sem_evidencia(certo, APPLE_WATCH) == []
    assert validador.validar(certo, plataforma="shopee", canal="chat", origem="davinci_ia") == []
    # O que o prompt de antes empurrava (cc95, a0ce): condição fora do título…
    assert evidencias.motivos_sem_evidencia(
        "O anúncio informa que o relógio é novo e original.", APPLE_WATCH
    )
    # …e o prazo de garantia do título.
    assert validador.validar(
        "O anúncio informa 1 ano de garantia Apple.",
        plataforma="shopee",
        canal="chat",
        origem="davinci_ia",
    )


# ═══════════════ 9. o cancelamento sem a negativa ═══════════════

CANCELAMENTO_PROPOSTO = (
    "Olá! Como o pedido já foi enviado, para cancelar agora o caminho é a devolução: ao receber, "
    "peça a devolução ou o reembolso em Minhas compras > o pedido; a Shopee analisa e devolve "
    "pela mesma forma de pagamento."
)


@pytest.mark.parametrize(
    "texto",
    [
        "Como o pedido já foi enviado, a Shopee não permite cancelar um pedido já enviado.",
        "Não é possível cancelar o pedido, pois ele já foi enviado.",
        "O pedido já foi enviado, então não é mais possível cancelar.",
        "Não há como cancelar o pedido agora.",
        "O cancelamento não é mais possível.",
        "Não dá mais para cancelar o pedido.",
    ],
)
def test_9_a_negativa_formal_e_a_da_plataforma_avisam_como_o_nao_da(texto):
    (p,) = checagens.conferir_cancelar_pela_loja(texto)
    assert p.codigo == checagens.CANCELAR_PELA_LOJA and p.suave
    assert "para cancelar agora o caminho é a devolução" in p.motivo


@pytest.mark.parametrize(
    "texto",
    [
        CANCELAMENTO_PROPOSTO,
        "O pedido já foi postado com a mala e os 2 cadeados, então não é possível cancelar um item agora.",
        "Não é possível cancelar só o cadeado.",
        "Você não precisa cancelar o pedido.",
    ],
)
def test_9_a_orientacao_proposta_e_a_parte_do_pedido_passam(texto):
    assert checagens.conferir_cancelar_pela_loja(texto) == []


async def test_9_a_orientacao_proposta_sai_sozinha():
    postado = {"numero": "{numero_pedido}", "postado": "sim", "enviado": True}
    final = await _completo(
        CANCELAMENTO_PROPOSTO,
        categoria="cancelamento",
        modo=MODO_AUTO,
        cliente="quero cancelar",
        pedido=postado,
    )
    assert _sai(final), (final.motivos, final.sem_auto)
    o = prompt.ORIENTACAO["cancelamento"]
    assert "para cancelar agora o caminho é a devolução" in o
    assert "não permite cancelar um pedido já enviado" not in o


# ═══════════════ 10. a exceção do pedido de vídeo ═══════════════


def test_10_a_excecao_do_analisa_e_responde_nos_tres_lugares():
    assert "fora o 'a nossa equipe analisa e responde por aqui' de quem pede vídeo e fotos" in (
        prompt.VALE_SEMPRE
    )
    assert "se alguém precisa agir ou decidir agora (a régua)" in prompt.VALE_SEMPRE
    assert "se a próxima etapa depende de alguém" not in prompt.VALE_SEMPRE
    geral = prompt.bloco_geral()
    estilo = geral[geral.index("# ESTILO") : geral.index("# OS <dados>")]
    assert '(fora o "analisa e responde por aqui" do pedido de vídeo e fotos)' in estilo
    garantia = geral[geral.index("# GARANTIA") : geral.index("# ORIGEM")]
    assert "No rascunho de pessoa, sem a última oração." in garantia
    assert "Se a próxima etapa depende de" not in geral


# ═══════════════ 11. a troca: não postado, postado e por defeito ═══════════════


def test_11_a_troca_separada_por_postado_e_por_defeito():
    o = prompt.ORIENTACAO["troca_devolucao"]
    assert "não postado e quer outra variação ou modelo, excecao" in o
    assert "postado, a devolução deste pedido ao receber" in o
    assert "por defeito ou avaria, a orientação do defeito (vídeo e fotos), nunca compra nova" in o


@pytest.mark.parametrize(
    ("cliente", "texto"),
    [
        (
            "quero trocar, veio com defeito",
            "Olá! É só devolver pelo app e fazer uma compra nova do modelo.",
        ),
        (
            "a tela veio trincada, quero trocar",
            "Olá! Pode pedir a devolução e comprar de novo no anúncio.",
        ),
        ("o celular não liga, quero outro", "Olá! Faça um novo pedido e devolva este pelo app."),
    ],
)
def test_11_compra_nova_para_quem_relata_defeito_e_aviso(cliente, texto):
    (p,) = checagens.conferir_compra_nova_no_defeito(texto, textos_cliente=[cliente])
    assert p.codigo == checagens.COMPRA_NOVA_NO_DEFEITO and p.suave


@pytest.mark.parametrize(
    ("cliente", "texto"),
    [
        # a troca de modelo sem defeito (postado): a compra nova é a orientação
        (
            "quero trocar pelo azul",
            "Olá! A troca segue pela devolução deste pedido no app, e o azul é uma compra nova.",
        ),
        # o defeito com a orientação certa
        (
            "quero trocar, veio com defeito",
            "Sinto muito! Pode mandar por aqui um vídeo curto e fotos? A equipe analisa e responde por aqui, e troca, devolução ou reembolso seguem depois da análise.",
        ),
    ],
)
def test_11_o_que_nao_e_compra_nova_no_defeito_passa(cliente, texto):
    assert checagens.conferir_compra_nova_no_defeito(texto, textos_cliente=[cliente]) == []


# ═══════════════ 12. a garantia do Uranyx pelo site (M-885, o dono, 14/12/2026) ═══════════════
#
# "Quando o cliente precisar abrir a garantia, eles devem fazer o procedimento pelo site e colocar
# todas as fotos lá." Só o aparelho Uranyx, depois da compra, dentro da garantia e fora da Amazon:
# o `ver_garantia` troca a regra por `ferramentas.pelo_site` e o «como_acionar» dela é o lastro do
# site na 1ª camada, no verificador e no envio. O resto segue a decisão de 27/10/2026.

SITE_DO_DONO = (
    "Sentimos muito pelo transtorno! Para abrir a garantia, faça pelo site uranyx.com.br/sac e "
    "mande lá as fotos e o vídeo do problema."
)
RELATO = "meu celular parou de funcionar"
APARELHO = "Celular Uranyx A18 Pro Max S5"


@pytest.fixture
def _em_outubro(monkeypatch):
    """O dia da conta da garantia parado em `DIA` (o teste não muda com o calendário)."""
    monkeypatch.setattr(ferramentas, "_hoje", lambda ctx: DIA)
    monkeypatch.setattr(ferramentas.garantia_svc, "hoje", lambda: DIA)


async def _com_pedido(
    db: AsyncSession,
    make_user,
    *,
    plataforma: str = "shopee",
    canal: str = "chat",
    dias_da_entrega: int | None = 30,
    situacao: str = "9",
    item: tuple = (APARELHO, "dg089.ci", 1),
    outros: tuple = (),
    registro: bool = False,
) -> tuple[dict, ContextoAgente]:
    """O `ver_garantia` de um pedido (inventado) entregue há N dias, em cada plataforma."""
    conversa = await _conversa(
        db,
        make_user,
        plataforma=plataforma,
        canal=canal,
        platform=IntegrationPlatform(plataforma),
        pedido="251001URANYX01",
        comprador_nome="Fulano",
    )
    await _bling(
        db,
        "300001",
        "251001URANYX01",
        itens=(item, *((nome, sku, 1) for nome, sku, _valor in outros)),
        situacao=situacao,
    )
    for i, (_nome, _sku, valor) in enumerate(outros, start=1):
        await db.execute(
            update(BlingOrder)
            .where(BlingOrder.numero == "300001", BlingOrder.item_index == i)
            .values(itemvalor=valor)
        )
    entrega = (
        datetime(DIA.year, DIA.month, DIA.day, 15, tzinfo=UTC) - timedelta(days=dias_da_entrega)
        if dias_da_entrega is not None
        else None
    )
    if registro:
        g = Garantia(
            pedido_bling="300001",
            pedido_marketplace="251001URANYX01",
            loja="L1",
            nf_numero="1",
            nf_serie="1",
            cliente_nome="Fulano",
            cpf="00000000000",
            criado_por=(await make_user()).id,
            itens=[
                {"descricao": nome, "sku": sku, "quantidade": 1} for nome, sku, _ in (item, *outros)
            ],
        )
        garantia_svc.aplicar_entrega(g, garantia_svc.Entrega(entrega, "shopee"))
        db.add(g)
    elif entrega is not None:
        db.add(
            Logistica(
                pedido_bling="300001",
                pedido_marketplace="251001URANYX01",
                rastreio="AA123456789BR",
                entregue_em=entrega,
                cliente_nome="Fulano",
            )
        )
    await db.commit()
    base = await _base_f(db, conversa, textos=[RELATO])
    ctx = _ctx(conversa, base)
    return await _chamar(ctx, base, conversa, "ver_garantia", numero=None), ctx


async def _sem_pedido(
    db: AsyncSession,
    make_user,
    *,
    plataforma: str = "shopee",
    canal: str = "chat",
    textos: list[str] | None = None,
    produtos: tuple = ((APARELHO, "dg089.ci"),),
) -> tuple[dict, ContextoAgente]:
    """O `ver_garantia` de uma conversa com o anúncio e sem o pedido achado."""
    conversa = await _conversa(
        db,
        make_user,
        plataforma=plataforma,
        canal=canal,
        platform=IntegrationPlatform(plataforma),
        pedido=None,
        comprador_nome="Fulano",
    )
    conversa.anuncio_id = "MLB900900900" if plataforma == "ml" else "900900900"
    conversa.anuncio_titulo = None
    integ = await db.get(Integration, conversa.integration_id)
    for nome, sku in produtos:
        produto = Product(user_id=integ.user_id, sku=sku, name=nome, stock=5)
        db.add(produto)
        await db.flush()
        db.add(
            ProductLink(
                user_id=integ.user_id,
                product_id=produto.id,
                integration_id=integ.id,
                platform=IntegrationPlatform(plataforma),
                external_id=conversa.anuncio_id,
                external_sku=sku,
                listing_title=nome,
                stock=5,
                last_sync_status=LinkSyncStatus.OK,
            )
        )
    await db.commit()
    base = await _base_f(db, conversa, textos=[RELATO] if textos is None else textos)
    ctx = _ctx(conversa, base)
    return await _chamar(ctx, base, conversa, "ver_garantia", numero=None), ctx


def _do_codigo(periodo: str) -> dict:
    """A garantia com o site como o `ver_garantia` a deixa em `garantias_conferidas`: sem as datas
    de fim, e com o período só para o código (o modelo não o lê)."""
    g = _garantia(periodo, regra=PELO_SITE)
    return ferramentas._para_validador(ferramentas.sem_prazo_uranyx(g), g["periodo"])


async def _sai_com_o_site(ctx: ContextoAgente) -> None:
    """A frase do dono, com a garantia que o `ver_garantia` deixou, sai limpa nos 2 modos."""
    for modo in (MODO_COPILOTO, MODO_AUTO):
        final = await _completo_com_garantia(
            SITE_DO_DONO,
            modo=modo,
            cliente=RELATO,
            garantias=ctx.garantias_conferidas,
            categoria="defeito",
        )
        assert final.status == RASCUNHO_PENDENTE and not final.erros, final.erros
        assert _sai(final), (modo, final.motivos, final.avisos)


def _manda_ao_site(dados: dict, ctx: ContextoAgente) -> bool:
    """A regra que o modelo lê e a isenção do código dizem o mesmo (nunca uma sem a outra)."""
    regras = [g["regra"] for g in dados.get("garantias") or ()] or [dados["regra"]]
    no_modelo = any(r.get("como_acionar") for r in regras)
    assert no_modelo == checagens.caminho_uranyx_liberado(ctx.garantias_conferidas)
    return no_modelo


# ── A regra ──


@pytest.mark.parametrize("com_prazo", [False, True])
def test_12_pelo_site_troca_so_a_fala_do_defeito_e_o_nunca(com_prazo):
    entrada = dict(ferramentas.REGRA_URANYX)
    if com_prazo:
        classe = next(iter(garantia_equipe.PRAZOS_DA_REGRA))
        entrada = garantia_equipe.com_o_prazo(entrada, classe, "A18")
        assert entrada["nunca"] == garantia_equipe.NUNCA_COM_O_PRAZO
    antes = json.loads(json.dumps(entrada))
    regra = ferramentas.pelo_site(entrada)

    assert entrada == antes, "a regra de entrada não muda"
    assert regra["como_acionar"] == ferramentas.COMO_ACIONAR_PELO_SITE
    falas, de_antes = regra["como_a_equipe_responde"], entrada["como_a_equipe_responde"]
    assert falas[1] == ferramentas.DEFEITO_PELO_SITE
    assert [falas[0], *falas[2:]] == [de_antes[0], *de_antes[2:]]
    # A IA não lê mais, em lugar nenhum da regra, o pedido de vídeo no chat.
    assert "Consegue mandar um vídeo" not in json.dumps(regra, ensure_ascii=False)
    # O `nunca` deixa de proibir o site e proíbe os outros canais; o app Uranyx segue proibido.
    assert "uranyx.com.br" not in regra["nunca"] and "SAC da Uranyx" not in regra["nunca"]
    assert "outro site, telefone, e-mail ou WhatsApp da Uranyx" in regra["nunca"]
    assert "o app Uranyx" in regra["nunca"]
    # O resto (o prazo como a equipe diz, os números dele) fica como veio.
    mexidas = {"como_acionar", "como_a_equipe_responde", "nunca"}
    assert {k: v for k, v in regra.items() if k not in mexidas} == {
        k: v for k, v in entrada.items() if k not in mexidas
    }


def test_12_os_textos_novos_nao_trazem_numero():
    """Todo número que a IA lê vira número permitido (o `furos`): os textos novos, nenhum."""
    for texto in (
        ferramentas.COMO_ACIONAR_PELO_SITE,
        ferramentas.DEFEITO_PELO_SITE,
        prompt.GARANTIA_URANYX_PELO_SITE,
        ferramentas.POR_CIMA_DA_REGRA["garantia"],
        ferramentas.POR_CIMA_DA_REGRA["defeito"],
    ):
        assert not any(c.isdigit() for c in texto), texto


# ── Onde libera e onde não libera ──


@pytest.mark.parametrize("plataforma", ["shopee", "ml", "tiktok"])
@pytest.mark.parametrize("dias, status", [(30, "ativa"), (150, "somente_software")])
async def test_12_dentro_da_garantia_vai_ao_site(
    db: AsyncSession, make_user, _em_outubro, plataforma, dias, status
):
    dados, ctx = await _com_pedido(db, make_user, plataforma=plataforma, dias_da_entrega=dias)
    assert (dados["linha"], dados["status"]) == ("uranyx", status)
    assert _manda_ao_site(dados, ctx)
    # O período é só do código: o modelo continua sem ele (o dono, 27/10/2026).
    assert "periodo" not in dados
    await _sai_com_o_site(ctx)


async def test_12_entregue_sem_data_vai_ao_site(db: AsyncSession, make_user, _em_outubro):
    dados, ctx = await _com_pedido(db, make_user, dias_da_entrega=None, situacao="83953")
    assert dados["status"] == "entregue_sem_data"
    assert _manda_ao_site(dados, ctx)
    await _sai_com_o_site(ctx)


@pytest.mark.parametrize(
    "dias, status, site",
    [(30, "ativa", True), (150, "somente_software", True), (420, "expirada", False)],
)
async def test_12_a_garantia_registrada_no_painel_segue_o_status_dela(
    db: AsyncSession, make_user, _em_outubro, dias, status, site
):
    dados, ctx = await _com_pedido(db, make_user, dias_da_entrega=dias, registro=True)
    (item,) = dados["garantias"]
    assert dados["garantia_registrada"] is True and item["status"] == status
    assert _manda_ao_site(dados, ctx) is site
    assert "periodo" not in item or item["periodo"] == "expirada"
    if site:
        await _sai_com_o_site(ctx)
    else:
        assert item["regra"] == ferramentas.REGRA_URANYX


@pytest.mark.parametrize("plataforma", ["shopee", "ml", "tiktok"])
async def test_12_sem_o_pedido_achado_depois_da_compra_vai_ao_site(
    db: AsyncSession, make_user, plataforma
):
    dados, ctx = await _sem_pedido(db, make_user, plataforma=plataforma)
    assert dados["sem_pedido"] is True and dados["linha"] == "uranyx"
    assert _manda_ao_site(dados, ctx)
    await _sai_com_o_site(ctx)


async def test_12_vencida_e_a_caminho_como_hoje(db: AsyncSession, make_user, _em_outubro):
    dados, ctx = await _com_pedido(db, make_user, dias_da_entrega=420)
    assert dados["status"] == "expirada" and not _manda_ao_site(dados, ctx)
    assert dados["regra"] == ferramentas.REGRA_URANYX


async def test_12_aguardando_a_entrega_como_hoje(db: AsyncSession, make_user, _em_outubro):
    dados, ctx = await _com_pedido(db, make_user, dias_da_entrega=None, situacao="15")
    assert dados["status"] == "aguardando_entrega" and not _manda_ao_site(dados, ctx)
    assert dados["regra"] == ferramentas.REGRA_URANYX


async def test_12_amazon_como_hoje(db: AsyncSession, make_user, _em_outubro):
    """A Amazon proíbe link na mensagem ao comprador — com o pedido, com o registro e sem."""
    dados, ctx = await _com_pedido(db, make_user, plataforma="amazon", canal="email")
    assert (dados["linha"], dados["status"]) == ("uranyx", "ativa")
    assert not _manda_ao_site(dados, ctx) and dados["regra"] == ferramentas.REGRA_URANYX


async def test_12_amazon_no_painel_e_sem_pedido_como_hoje(db: AsyncSession, make_user, _em_outubro):
    dados, ctx = await _com_pedido(db, make_user, plataforma="amazon", canal="email", registro=True)
    assert not _manda_ao_site(dados, ctx)
    sem, ctx2 = await _sem_pedido(db, make_user, plataforma="amazon", canal="email")
    assert not sem.get("regra") or not _manda_ao_site(sem, ctx2)


@pytest.mark.parametrize("plataforma", ["shopee", "ml"])
async def test_12_pergunta_publica_como_hoje(db: AsyncSession, make_user, plataforma):
    # A pergunta PÚBLICA do anúncio, mesmo de quem já comprou.
    publica, ctx = await _sem_pedido(
        db, make_user, plataforma=plataforma, canal="pergunta", textos=["comprei e parou, e agora?"]
    )
    assert publica["regra"] == ferramentas.REGRA_URANYX and not _manda_ao_site(publica, ctx)


@pytest.mark.parametrize(
    "texto",
    ["esse aparelho tem garantia?", "tenho uma dúvida, esse celular tem garantia?"],
)
async def test_12_antes_da_compra_como_hoje(db: AsyncSession, make_user, texto):
    dados, ctx = await _sem_pedido(db, make_user, textos=[texto])
    assert dados["regra"] == ferramentas.REGRA_URANYX and not _manda_ao_site(dados, ctx)


@pytest.mark.parametrize(
    "item, linha",
    [
        (("Mala de Bordo Charlots 20 ABS Preta", "b1234", 1), "charlots"),
        (("Apple Watch SE 40mm", "aw-se-40", 1), "outra"),
    ],
)
async def test_12_as_outras_marcas_seguem_com_as_fotos_no_chat(
    db: AsyncSession, make_user, _em_outubro, item, linha
):
    dados, ctx = await _com_pedido(db, make_user, item=item)
    assert dados["linha"] == linha and dados["regra"] == ferramentas.REGRA_LEGAL
    assert not _manda_ao_site(dados, ctx)
    sem, ctx2 = await _sem_pedido(db, make_user, produtos=((item[0], item[1]),))
    assert not _manda_ao_site(sem, ctx2)
    # O pedido de vídeo e fotos no chat sai como hoje; o site do Uranyx continua barrado.
    pede = "Sentimos muito pelo transtorno! Consegue mandar um vídeo curto e fotos por aqui?"
    for modo in (MODO_COPILOTO, MODO_AUTO):
        aqui = await _completo_com_garantia(
            pede, modo=modo, cliente=RELATO, garantias=[dict(dados)], categoria="defeito"
        )
        assert aqui.status == RASCUNHO_PENDENTE and not aqui.erros, (modo, aqui.motivos)
        site = await _completo_com_garantia(
            SITE_DO_DONO, modo=modo, cliente=RELATO, garantias=[dict(dados)], categoria="defeito"
        )
        assert site.status == RASCUNHO_BLOQUEADO and "link" in site.erros, (modo, site.motivos)


# ── O pedido com Uranyx e outra marca (a mala com o brinde, 15/12/2026) ──

MALA = ("Mala de Bordo Charlots 20 ABS Preta", "b1234", 1)
MALA_DE_OUTRA = ("Mala de Viagem Média Azul", "mv-20", 1)
TAG = ("Uranyx Tag Rastreador", "a019.ci")
CASE = ("Case Uranyx A18", "a018.ci")


@pytest.mark.parametrize("registro", [False, True], ids=["calculo", "painel"])
@pytest.mark.parametrize(
    "item, outros",
    [
        # o brinde da mala (R$ 0,01) e o mesmo acessório comprado
        (MALA_DE_OUTRA, ((*TAG, 0.01),)),
        (MALA_DE_OUTRA, ((*TAG, 99),)),
        (MALA, ((*TAG, 0.01),)),
        # o celular e a mala no mesmo pedido
        ((APARELHO, "dg089.ci", 1), ((MALA_DE_OUTRA[0], MALA_DE_OUTRA[1], 300),)),
        ((APARELHO, "dg089.ci", 1), ((*TAG, 0.01), (MALA[0], MALA[1], 300))),
    ],
    ids=["mala_brinde", "mala_tag", "charlots_brinde", "celular_mala", "celular_brinde_mala"],
)
async def test_13_com_outra_marca_no_pedido_vale_a_regra_de_antes(
    db: AsyncSession, make_user, _em_outubro, item, outros, registro
):
    """A garantia da mala não se abre no site da Uranyx: com qualquer item de outra marca, nada
    do pedido vai ao site."""
    dados, ctx = await _com_pedido(db, make_user, item=item, outros=outros, registro=registro)
    assert dados["garantia_registrada"] is registro
    assert not _manda_ao_site(dados, ctx)
    (g,) = dados["garantias"] if registro else (dados,)
    if registro or g["linha"] == "uranyx":
        # A regra de 27/10/2026, como antes da M-885.
        assert g["status"] == "ativa" and g["regra"] == ferramentas.REGRA_URANYX
    assert not checagens.caminho_uranyx_liberado(ctx.garantias_conferidas)
    assert all("periodo" not in c for c in ctx.garantias_conferidas)


@pytest.mark.parametrize("registro", [False, True], ids=["calculo", "painel"])
@pytest.mark.parametrize(
    "outros",
    [
        ((*CASE, 49.9),),
        ((*TAG, 0.01),),
        # o brinde não conta, de qualquer marca
        (("Chaveiro Charlots", "a075.ci", 0.01),),
        # o fone avulso, com a marca só no nome
        (("Fone com fio Uranyx UFF001 AVULSO", "z0217.ci", 19.9), (*TAG, 0.01)),
    ],
    ids=["case", "brinde", "brinde_de_outra", "fone_avulso"],
)
async def test_13_so_com_uranyx_no_pedido_continua_indo_ao_site(
    db: AsyncSession, make_user, _em_outubro, outros, registro
):
    dados, ctx = await _com_pedido(db, make_user, outros=outros, registro=registro)
    assert _manda_ao_site(dados, ctx)
    await _sai_com_o_site(ctx)
    # O sinal é só do código: nada dele chega ao modelo.
    assert "so_uranyx" not in json.dumps(dados, default=str)


async def test_13_a_mala_sozinha_continua_como_hoje(db: AsyncSession, make_user, _em_outubro):
    dados, ctx = await _com_pedido(db, make_user, item=MALA)
    assert dados["linha"] == "charlots" and dados["regra"] == ferramentas.REGRA_LEGAL
    assert not _manda_ao_site(dados, ctx)


async def test_13_o_registro_sem_o_pedido_no_espelho_vale_pelos_itens_dele(
    db: AsyncSession, make_user
):
    autor = (await make_user()).id

    async def _registro(numero: str, *itens: tuple[str, str]) -> int:
        g = Garantia(
            pedido_bling=numero,
            nf_numero=numero,
            nf_serie="1",
            cliente_nome="Fulano",
            cpf="00000000000",
            criado_por=autor,
            itens=[{"descricao": nome, "sku": sku, "quantidade": 1} for nome, sku in itens],
        )
        db.add(g)
        await db.flush()
        return g.id

    celular = await _registro("300101", (APARELHO, "dg089.ci"), CASE)
    com_mala = await _registro("300102", (MALA[0], MALA[1]), TAG)
    vazio = await _registro("300103")
    assert await ferramentas._registros_so_uranyx(db, [celular, com_mala, vazio, None]) == {celular}


@pytest.mark.parametrize(
    "itens, esperado",
    [
        ([("dg089.ci", "Celular Uranyx", 900)], True),
        ([("a019.ci", "Uranyx Tag", 99)], True),
        ([("a019.ci", "Uranyx Tag", 0.01)], False),
        ([("b1", "Mala Charlots para Uranyx", 300)], False),
        ([("a036.ci", "Balança de mala", 30), ("dg089.ci", "Celular", 900)], False),
        ([], False),
        ([(None, None, None)], False),
    ],
)
def test_13_todos_uranyx(itens, esperado):
    assert ferramentas.todos_uranyx(itens) is esperado


# ── A 1ª camada, nos dois modos ──

RESPOSTAS_PELO_SITE = [
    SITE_DO_DONO,
    "Olá! Sentimos muito pelo transtorno. Qual é o defeito que apareceu? Para abrir a garantia, "
    "faça pelo site uranyx.com.br/sac e mande lá as fotos e o vídeo do problema.",
    "Para abrir a garantia do seu aparelho, acesse o site uranyx.com.br/sac e envie por lá as "
    "fotos e o vídeo do problema.",
    "A garantia se abre direto com a Uranyx, pelo site https://www.uranyx.com.br/sac, com as "
    "fotos e o vídeo lá.",
    # As mesmas palavras em outra ordem (as de hoje, trocando o "por aqui" pelo site).
    "Para abrir a garantia, faça pelo site uranyx.com.br/sac e mande lá esse vídeo e as fotos do "
    "problema.",
    "A garantia é aberta no site uranyx.com.br/sac. Mande as fotos e o vídeo por lá, por favor.",
    "Para abrir a garantia, faça pelo site uranyx.com.br/sac e envie lá o vídeo e as fotos; a "
    "equipe analisa e responde por lá.",
    # Os outros jeitos de chamar o mesmo endereço (15/12/2026).
    "Para abrir a garantia, use o site da Uranyx: uranyx.com.br/sac e mande lá as fotos e o vídeo.",
    "Para abrir a garantia, faça no site oficial uranyx.com.br/sac e mande lá as fotos e o vídeo.",
    "A garantia se abre através do site uranyx.com.br/sac, com as fotos e o vídeo lá.",
    "Para abrir a garantia, faça pelo site: uranyx.com.br/sac. Mande lá as fotos e o vídeo.",
    "Para abrir a garantia, acesse uranyx.com.br/sac e mande lá as fotos e o vídeo do problema.",
    'Para abrir a garantia, faça pelo site "uranyx.com.br/sac" e mande lá as fotos e o vídeo.',
    "Para abrir a garantia, use o site oficial da Uranyx (uranyx.com.br/sac) e mande lá as fotos.",
    "Se a devolução já não aparece no app, acesse uranyx.com.br/sac e mande lá as fotos e o vídeo.",
]


@pytest.mark.parametrize("modo", [MODO_COPILOTO, MODO_AUTO])
@pytest.mark.parametrize("periodo", ["loja", "uranyx"])
@pytest.mark.parametrize("categoria", ["defeito", "garantia"])
@pytest.mark.parametrize("texto", RESPOSTAS_PELO_SITE)
async def test_12_a_resposta_com_o_site_sai(texto, categoria, periodo, modo):
    final = await _completo_com_garantia(
        texto,
        modo=modo,
        cliente=RELATO,
        garantias=[_do_codigo(periodo)],
        categoria=categoria,
    )
    assert final.status == RASCUNHO_PENDENTE and not final.erros, (final.motivos, final.erros)
    assert _sai(final), (final.motivos, final.avisos)
    # A mesma resposta sem o «como_acionar» (a regra de 27/10/2026) continua barrada.
    sem = await _completo_com_garantia(
        texto, modo=modo, cliente=RELATO, garantias=[_garantia(periodo)], categoria=categoria
    )
    assert sem.status == RASCUNHO_BLOQUEADO and "link" in sem.erros, (sem.motivos, sem.erros)


@pytest.mark.parametrize("modo", [MODO_COPILOTO, MODO_AUTO])
@pytest.mark.parametrize(
    "texto",
    [
        # outro endereço da Uranyx
        "Para abrir a garantia, faça pelo site uranyx.com.br/suporte e mande lá as fotos.",
        "Para abrir a garantia, faça pelo site uranyx.com.br/sac/outro e mande lá as fotos.",
        "Para abrir a garantia, faça pelo site uranyx.com.br/sac?x=abc e mande lá as fotos.",
        "Para abrir a garantia, faça pelo site uranyx.com.br e mande lá as fotos.",
        "Para abrir a garantia, faça pelo site uranyx.com.br/sac.php e mande lá as fotos.",
        # o app Uranyx e os outros canais, mesmo com o site certo junto
        "Para abrir a garantia, faça pelo app Uranyx ou pelo site uranyx.com.br/sac.",
        "Para abrir a garantia, baixe o app oficial da Uranyx ou faça pelo site uranyx.com.br/sac.",
        "Para abrir a garantia, faça pelo site uranyx.com.br/sac ou pelo e-mail da Uranyx.",
        "Para abrir a garantia, faça pelo site uranyx.com.br/sac ou ligue para o telefone da Uranyx.",
        "Para abrir a garantia, faça pelo app ou pelo site uranyx.com.br/sac.",
        "Para abrir a garantia, use o app ou acesse uranyx.com.br/sac.",
        "Para abrir a garantia, faça pelo app, pelo site uranyx.com.br/sac.",
        "Para abrir a garantia, faça pelo telefone ou site da Uranyx: uranyx.com.br/sac.",
        "Para abrir a garantia, acesse uranyx.com.br/sac ou faça pelo app da Uranyx.",
        "Para abrir a garantia, acesse uranyx.com.br/sac ou pelo e-mail.",
        "Para abrir a garantia, acesse uranyx.com.br/sac ou ligue para a Uranyx.",
        "Para abrir a garantia, acesse uranyx.com.br/sac ou mande um e-mail para a Uranyx.",
        # os jeitos novos de chamar, com outro endereço
        "Para abrir a garantia, acesse uranyx.com.br e mande lá as fotos.",
        "Para abrir a garantia, use o site da Uranyx: uranyx.com.br/suporte.",
        "Para abrir a garantia, use o site oficial (uranyx.com.br/sac/app).",
        'Para abrir a garantia, faça pelo site "uranyx.com.br/sac?x=1".',
        "Para abrir a garantia, faça pelo siteuranyx.com.br/sac e mande lá as fotos.",
        "Para abrir a garantia, acesse www.lojauranyx.com.br/sac e mande lá as fotos.",
        # o site certo e mais um link
        f"{SITE_DO_DONO} Veja também www.exemplo.com.",
        # o site certo e o WhatsApp
        "Para abrir a garantia, faça pelo site uranyx.com.br/sac ou chame no WhatsApp da Uranyx.",
    ],
)
async def test_12_outro_canal_da_uranyx_continua_barrado(texto, modo):
    final = await _completo_com_garantia(
        texto,
        modo=modo,
        cliente=RELATO,
        garantias=[_do_codigo("loja")],
        categoria="defeito",
    )
    assert final.erros and _segura(final), (final.status, final.motivos)


@pytest.mark.parametrize("modo", [MODO_COPILOTO, MODO_AUTO])
@pytest.mark.parametrize(
    "garantia",
    [
        _garantia("expirada", regra=PELO_SITE),
        _garantia(None, regra=PELO_SITE, status="aguardando_entrega"),
    ],
    ids=["vencida", "a_caminho"],
)
async def test_12_vencida_ou_a_caminho_o_site_barra_mesmo_com_a_chave(garantia, modo):
    """O código não depende só de o `ver_garantia` não pôr a chave."""
    final = await _completo_com_garantia(
        SITE_DO_DONO, modo=modo, cliente=RELATO, garantias=[garantia], categoria="defeito"
    )
    assert final.status == RASCUNHO_BLOQUEADO and "link" in final.erros, final.motivos


SITE = "Para abrir a garantia, faça pelo site uranyx.com.br/sac"


def test_12_as_fotos_la_valem_como_as_por_aqui_so_com_o_site():
    """O "mande lá as fotos" não é entrega em todo lugar; o "mandamos lá" continua sendo."""
    lido = checagens.com_as_fotos_do_site(SITE_DO_DONO)
    assert "mande por aqui as fotos e o vídeo" in lido and "uranyx" not in lido
    for fim in (", com as fotos e o vídeo lá.", ". Mande as fotos e o vídeo por lá."):
        assert " por aqui." in checagens.com_as_fotos_do_site(SITE + fim), fim
    # Sem a frase do site (ou com o app Uranyx), o texto como veio.
    for texto in (
        "Mande lá as fotos do problema.",
        "Faça pelo app Uranyx ou pelo site uranyx.com.br/sac e mande lá as fotos.",
    ):
        assert checagens.com_as_fotos_do_site(texto) == texto
    # O "lá" da entrega, na frase das fotos ou em outra, não é tocado.
    for entrega in ("Sim, mandamos lá!", "Com as fotos e o vídeo, dá para mandar lá sim."):
        lido = checagens.com_as_fotos_do_site(f"{entrega} {SITE}.")
        assert entrega in lido
    for entrega in (
        "; a loja manda lá outro aparelho.",
        ", a gente envia lá sim.",
        ", com as fotos e o vídeo, dá para mandar lá sim.",
    ):
        assert "por aqui" not in checagens.com_as_fotos_do_site(SITE + entrega), entrega
    assert checagens.conferir_regiao("Sim, mandamos lá!", [], None)


@pytest.mark.parametrize("modo", [MODO_COPILOTO, MODO_AUTO])
@pytest.mark.parametrize(
    "texto",
    [
        "Sentimos muito pelo transtorno! Consegue mandar um vídeo curto e fotos por aqui?",
        "Qual seria o defeito? Consegue mandar um vídeo?",
        f"{SITE} ou mande as fotos e o vídeo por aqui mesmo.",
    ],
)
async def test_12_pedir_as_fotos_no_chat_com_o_site_ganha_aviso(texto, modo):
    """O pedido do dono: do Uranyx na garantia, as fotos não se pedem por aqui. O aviso leva o
    rascunho ao verificador (automático) ou à pessoa (copiloto); a resposta da equipe de antes,
    que o banco sugere, também passa por ele."""
    final = await _completo_com_garantia(
        texto, modo=modo, cliente=RELATO, garantias=[_do_codigo("loja")], categoria="defeito"
    )
    assert checagens.MOTIVO_FOTOS_NO_CHAT_COM_O_SITE in final.avisos, (final.motivos, final.avisos)
    # Sem o «como_acionar», com outra marca junto ou em outro assunto: nada muda.
    for garantias, assunto in (
        ([_garantia("loja")], "defeito"),
        ([{"status": None, "regra": ferramentas.REGRA_LEGAL}], "defeito"),
        ([_do_codigo("loja"), {"status": None, "regra": ferramentas.REGRA_LEGAL}], "defeito"),
        ([_do_codigo("loja")], "item_errado"),
        ([], "defeito"),
    ):
        assert not checagens.conferir_fotos_no_chat(texto, garantias, assunto=assunto)


@pytest.mark.parametrize(
    "texto",
    [
        f"{SITE_DO_DONO} A equipe analisa e responde por aqui.",
        "Não mande as fotos por aqui: faça pelo site uranyx.com.br/sac.",
        "Enquanto o app oferece a devolução, peça a devolução pelo app e anexe lá as fotos.",
        f"Recebemos as fotos por aqui. {SITE}.",
        "Qual é o defeito que apareceu?",
    ],
)
def test_12_o_aviso_das_fotos_nao_pega_a_resposta_certa(texto):
    assert not checagens.conferir_fotos_no_chat(texto, [_do_codigo("loja")], assunto="defeito")


def test_12_a_tela_quebrada_nao_vai_ao_site():
    """A garantia não cobre a tela quebrada: mandar ao site é a mesma oferta do pedir vídeo."""
    for texto in (SITE_DO_DONO, f"{SITE}.", f"{SITE}, com as fotos e o vídeo lá."):
        (p,) = checagens.conferir_tela_quebrada(
            texto, acao="responder", textos_cliente=["a tela trincou, tem garantia?"]
        )
        assert p.codigo == checagens.TELA_QUEBRADA, texto
        assert not checagens.conferir_tela_quebrada(
            texto, acao="responder", textos_cliente=[RELATO]
        )


@pytest.mark.parametrize(
    "texto, comprou",
    [
        (RELATO, True),
        ("meu uranyx não liga", True),
        ("o aparelho veio com defeito", True),
        ("como aciono a garantia do meu aparelho?", True),
        ("comprei e se der defeito, como faço?", True),
        # Antes da compra: o léxico largo (`depois_da_compra`) diz que já comprou.
        ("tenho uma dúvida, esse celular tem garantia?", False),
        ("meu celular quebrou, quero comprar esse", False),
        ("pedi informação ontem, tem garantia?", False),
        ("se parou de funcionar, como faço com a garantia?", False),
        ("faz 2 dias que to namorando esse celular", False),
        ("não comprei ainda, tem garantia?", False),
    ],
)
def test_12_sem_pedido_so_vai_ao_site_quem_ja_comprou(texto, comprou):
    conversa = SimpleNamespace(canal="chat", pedido_marketplace=None)
    base = SimpleNamespace(textos_cliente=[texto], ctx=None, recentes=[])
    assert ferramentas.ja_comprou(conversa, base) is comprou


# ── O envio ──


@pytest.mark.parametrize(
    "plataforma, platform",
    [
        ("shopee", IntegrationPlatform.SHOPEE),
        ("ml", IntegrationPlatform.ML),
        ("tiktok", IntegrationPlatform.TIKTOK),
    ],
)
async def test_12_o_envio_da_ia_aceita_o_site_so_com_a_marca(
    db: AsyncSession, make_user, plataforma, platform
):
    """O aprovado e o automático passam pelo mesmo portão (a origem da IA)."""
    conversa = await _conversa(db, make_user, plataforma=plataforma, platform=platform)

    async def _rascunho(isencoes: list[str]) -> AtendimentoRascunho:
        r = AtendimentoRascunho(
            conversa_id=conversa.id,
            texto=SITE_DO_DONO,
            categoria="defeito",
            status="pendente",
            precisa_humano=False,
            validador_ok=True,
            prompt_versao="ag1",
            fatos={"agente": {"isencoes": isencoes}},
        )
        db.add(r)
        await db.commit()
        await db.refresh(r)
        return r

    async def _envio(texto: str, r: AtendimentoRascunho) -> str:
        try:
            return enviar._preparar_texto(texto, conversa=conversa, origem=ORIGEM_IA)
        except enviar.EnvioRecusado as recusa:
            return await enviar._texto_com_isencao_do_agente(
                db, conversa, texto, origem=ORIGEM_IA, rascunho_id=r.id, recusa=recusa
            )

    marcado = await _rascunho([checagens.ISENCAO_CAMINHO_URANYX])
    assert await _envio(SITE_DO_DONO, marcado) == SITE_DO_DONO
    for texto in (
        SITE_DO_DONO.replace("/sac", "/suporte"),
        f"{SITE_DO_DONO} Veja também www.exemplo.com.",
        SITE_DO_DONO.replace("pelo site", "pelo app Uranyx ou pelo site"),
    ):
        with pytest.raises(enviar.EnvioRecusado):
            await _envio(texto, marcado)
    # O mesmo texto num rascunho do agente sem a marca: barra (um pendente por conversa).
    marcado.status = RASCUNHO_DESCARTADO
    await db.commit()
    with pytest.raises(enviar.EnvioRecusado):
        await _envio(SITE_DO_DONO, await _rascunho([]))


# ── O que a IA lê ──


@pytest.mark.parametrize("plataforma", ["shopee", "ml", "tiktok", "amazon", "magalu"])
def test_12_a_orientacao_e_o_bloco_da_plataforma_mandam_ao_site(plataforma):
    for assunto in ("garantia", "defeito"):
        orientacao = prompt.orientacao_do_assunto(assunto, plataforma)
        assert orientacao and orientacao.endswith(prompt.GARANTIA_URANYX_PELO_SITE), assunto
    # Só esses dois assuntos.
    for assunto in prompt.ORIENTACAO:
        if assunto not in ("garantia", "defeito"):
            assert "uranyx.com.br/sac" not in (
                prompt.orientacao_do_assunto(assunto, plataforma) or ""
            )
    bloco = prompt.bloco_da_plataforma(plataforma, [])
    assert bloco.count(prompt.GARANTIA_URANYX_PELO_SITE) == 1
    # O site só vale com a chave: é o que segura a Amazon, a vencida e o antes da compra.
    assert "com «como_acionar»" in prompt.GARANTIA_URANYX_PELO_SITE


def test_12_a_shopee_e_a_regra_por_cima():
    shopee = prompt.bloco_da_plataforma("shopee", [])
    assert "o vídeo ou, com «como_acionar», o site" in shopee
    assert "o app Uranyx nem outro canal" in shopee
    garantia = ferramentas.POR_CIMA_DA_REGRA["garantia"]
    assert "Garantia vencida: pessoa" in garantia and "salvo com «como_acionar»" in garantia
    defeito = ferramentas.POR_CIMA_DA_REGRA["defeito"]
    assert "com «como_acionar» na regra do ver_garantia, a garantia se abre pelo site" in defeito
    assert "sem ele, peça vídeo curto e fotos por aqui" in defeito


def test_12_o_verificador_so_aceita_o_site_com_o_como_acionar():
    sistema = " ".join(verificador.SISTEMA.split())
    caminho = sistema.split("4. caminho_fora")[1].split("5. revela_dado_interno")[0]
    assert "quando a GARANTIA das EVIDÊNCIAS traz «como_acionar»" in caminho
    assert "Sem «como_acionar» esse site marca" in caminho
    assert "ao SAC da Uranyx também é true" in caminho
    assert "sem «como_acionar» na GARANTIA das EVIDÊNCIAS, o site uranyx.com.br/sac" in sistema
    (defeito,) = [f for f in verificador.FRASES_PADRAO_GARANTIA_SHOPEE if "Defeito relatado" in f]
    assert "com «como_acionar» na GARANTIA" in defeito and "das outras marcas" in defeito
