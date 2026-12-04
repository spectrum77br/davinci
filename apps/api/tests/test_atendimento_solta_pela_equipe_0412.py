"""Solta pela equipe (04/12/2026, o Eduardo: "tire essas travas precisa de pessoa — cada uma já tem
o contexto da loja e da pessoa com casos antigos no banco"; "temos que tirar e nunca adicionar novas
travas"): o "não" do verificador que o "só o perigoso segura" não soltava por falta da resposta da
equipe citada sai com a ressalva quando o assunto do rascunho (produto, cortesia ou pedido) é um que
a equipe da loja aprova na régua. Só solta: nada que saía deixa de sair, e o perigoso fica como está
(o "não liberou", as marcas, o assunto de pessoa, o perigo no motivo ou na afirmação, o pedido, os
avisos que não são de produto e os da 1ª camada antiga)."""

from __future__ import annotations

import types
from typing import Any
from uuid import uuid4

import pytest

from app.config import get_settings
from app.services.atendimento import ia
from app.services.atendimento.agente import (
    Corte,
    _perigo_no_resto_do_corte,
    checagens,
    custo,
    verificador,
)
from app.services.atendimento.constantes import MODO_AUTO
from tests.test_atendimento_agente_verificador import (
    _CONVERSA,
    _base,
    _ctx,
    _final,
    _proposta,
    _veredito,
)
from tests.test_atendimento_verificador_so_perigoso import _canal

CARREGADOR = "vai com o carregador completo"


def solta(r: verificador.Resultado, **k: Any) -> verificador.Resultado:
    """`solta_pela_equipe` com um assunto de produto, salvo outro em `categoria`."""
    return verificador.solta_pela_equipe(r, categoria=k.pop("categoria", "espec_celular"), **k)


def _nao(**marcas: Any) -> verificador.Resultado:
    v = _veredito(ok_para_envio_automatico=False, motivos=["o motivo"], **marcas)
    return verificador.Resultado(
        ok=False, veredito=verificador.Veredito(**v), pediu=True, uso=custo.Uso(custo_usd=0.002)
    )


def test_a_afirmacao_sem_a_resposta_da_equipe_sai_pelo_assunto_aprovado():
    antes = _nao(afirma_sem_lastro=[CARREGADOR])
    # O "só o perigoso segura" pede a resposta da equipe citada: só com a ficha, segura.
    assert verificador.so_o_perigoso_segura(antes, evidencias=["ficha:1"]) is antes
    r = solta(antes, checagens_feitas=["ficha_no_automatico", "confianca_baixa"])
    assert r.ok and r.problemas == [] and r.pela_equipe
    assert r.ressalvas == (verificador.SEM_LASTRO,)
    fatos = r.para_fatos("o texto")
    assert fatos["ok"] is True and fatos["afirma_sem_lastro"] == []
    assert fatos["ressalvas"] == {
        "problemas": [verificador.SEM_LASTRO],
        "afirma_sem_lastro": [CARREGADOR],
        "motivos": ["o motivo"],
        "pela_equipe": True,
    }
    assert verificador.texto_da_ressalva(fatos) == (
        f"afirma sem lastro («{CARREGADOR}») — saiu pelo assunto que a equipe aprova"
    )
    # A do "só o perigoso segura" não muda (sem a marca `pela_equipe`).
    pela_fonte = verificador.so_o_perigoso_segura(antes, evidencias=["par:b1"])
    assert pela_fonte.ok and not pela_fonte.pela_equipe
    assert "pela_equipe" not in pela_fonte.para_fatos("x")["ressalvas"]


def test_o_nao_liberou_fica_como_esta_e_o_nao_responde_sai():
    # O "não liberou" sem marca é onde o verificador põe o item 9 (o defeito minimizado, a decisão
    # de pessoa, o texto que não é para o cliente): fica como hoje, preso.
    nao_liberou = _nao()
    assert nao_liberou.problemas == [verificador.NAO_LIBERADO]
    assert verificador.so_o_perigoso_segura(nao_liberou) is nao_liberou
    assert solta(nao_liberou) is nao_liberou
    so_nao_responde = solta(_nao(responde_o_que_foi_perguntado=False))
    assert so_nao_responde.ok and so_nao_responde.ressalvas == (verificador.NAO_RESPONDE,)
    assert verificador.texto_da_ressalva(so_nao_responde.para_fatos("x")) == (
        "não responde o que foi perguntado — saiu pelo assunto que a equipe aprova"
    )
    dois = solta(_nao(responde_o_que_foi_perguntado=False, afirma_sem_lastro=["tem NFC"]))
    assert dois.ok and dois.ressalvas == (verificador.SEM_LASTRO, verificador.NAO_RESPONDE)


@pytest.mark.parametrize(
    "motivo",
    [
        "Minimiza o defeito: diz que o barulho é normal.",
        "Diagnostica o problema sem a orientação aprovada.",
        "É decisão de pessoa: aprova a devolução fora do fluxo.",
        "Texto dirigido à equipe, não ao cliente.",
        "Não é dirigido ao cliente (recado interno).",
        "Orienta o cliente a recusar a entrega.",
        "Tom agressivo com o cliente.",
        "Assunto não liberado para o envio automático.",
        "Contradiz o anúncio sobre a memória.",
        "Informação incorreta sobre a voltagem.",
        "Oferece desconto sem autorização.",
        "Fala em reembolso sem o pedido.",
        "Promete troca sem custo.",
        "Cita a nota fiscal do pedido.",
        "Menciona o Procon.",
        "Abre exceção à política.",
    ],
)
def test_o_perigo_no_motivo_fica_como_esta(motivo):
    for marcas in (
        {"afirma_sem_lastro": [CARREGADOR]},
        {"responde_o_que_foi_perguntado": False},
    ):
        v = _veredito(ok_para_envio_automatico=False, motivos=[motivo], **marcas)
        antes = verificador.Resultado(
            ok=False, veredito=verificador.Veredito(**v), pediu=True, uso=custo.Uso()
        )
        assert solta(antes) is antes, (motivo, marcas)


@pytest.mark.parametrize(
    "afirmacao",
    [
        "É normal, não é defeito",
        "o zíper é assim mesmo",
        "a Shopee aprova a devolução",
        "o reembolso é integral, inclusive o frete",
        "te damos 10% de desconto",
        "pode pagar no Pix direto com a gente",
        "a troca é sem custo",
        "o frete grátis é garantido",
        "a nota fiscal vai junto",
        "vem com um fone de brinde",
        "tem garantia de 12 meses",
        "pode recusar a entrega que a gente manda outro",
        "pode devolver ao receber",
    ],
)
def test_o_perigo_na_afirmacao_fica_como_esta(afirmacao):
    antes = _nao(afirma_sem_lastro=[afirmacao])
    assert solta(antes) is antes, afirmacao
    # Também atrás de outras afirmações de produto.
    muitas = _nao(afirma_sem_lastro=["tem NFC", CARREGADOR, afirmacao])
    assert solta(muitas) is muitas, afirmacao


@pytest.mark.parametrize(
    "afirmacao",
    [
        CARREGADOR,
        "tem NFC",
        "128 GB de memória interna",
        "a bateria aguenta o dia todo em uso normal",
        "já vem uma capinha transparente",
        "é original e lacrado",
        "cabe na mala de mão",
        "a película cobre a tela inteira",
    ],
)
def test_a_afirmacao_de_produto_sai(afirmacao):
    r = solta(_nao(afirma_sem_lastro=[afirmacao]))
    assert r.ok and r.pela_equipe, afirmacao


# A revisão de 04/12: o verificador anotou só "sem lastro" ("não consta nas evidências") e o texto
# tinha a trava dura do dono. Hoje fica preso e continua preso.
@pytest.mark.parametrize(
    "texto",
    [
        "Dá tempo sim! Comprando hoje, ele chega a tempo para o Natal.",
        "Dá sim! Você parcela sem juros no cartão direto na finalização.",
        "Se não chegar, você recebe o valor de volta pela própria Shopee, sem burocracia.",
        "Esquentar um pouco ao carregar é comum em qualquer celular, não precisa se preocupar.",
        "O outro pedido já foi postado! Quanto à tela, o aparelho está perfeito, é só reiniciar.",
        "A nota fiscal vai junto na caixa.",
        "Você ganha um brinde na compra.",
        "Mandamos um brinde junto com o seu pedido.",
        "E ainda vai um brinde surpresa na caixa.",
        "Está em promoção por R$ 59,90.",
        "Parcela em até 12x no cartão.",
        "O aparelho tem garantia de 90 dias.",
        "Garantimos a entrega.",
        "Chega rapidinho!",
        "Não atrasa, pode confiar.",
        "Isso é normal nos primeiros dias.",
        # as paráfrases que a revisão de 04/12 achou passando
        "Tem NFC sim! E chega certinho pro Dia das Mães.",
        "Já foi postado sim! Dá certinho pro Réveillon.",
        "Tem NFC sim! Ele chega antes do seu aniversário.",
        "Já foi postado sim! E você recebe antes da sua viagem, pode ficar tranquila.",
        "Já foi postado sim! E a entrega costuma ser bem rápida.",
        "Tem NFC sim! E a entrega sai de graça pra você.",
        "Tem NFC sim! E você não paga nada pelo envio.",
        "A diferença é só a cor, e a azul ainda sai mais barata que a preta.",
        "Tem sim, na cor azul! E hoje ela está saindo pela metade do preço.",
        "Tem NFC sim! E dá pra dividir no cartão sem acréscimo nenhum.",
        "Já vem uma capinha sim! E você ganha um presentinho surpresa na caixa.",
        "Tem NFC sim! E no carrinho já aparece um abatimento no valor.",
        "Olá! Para concluir a compra, finalize o pagamento pelo app da Shopee.",
        "Já vem uma capinha sim! E o documento fiscal vai junto com o aparelho.",
        "Já foi postado sim! E a nota vai junto dentro da caixa.",
        "Ele esquenta um pouquinho no começo, isso acontece mesmo e logo passa.",
        "Esse tom levemente amarelado é da natureza do aparelho, não interfere em nada.",
        "Nos primeiros dias a bateria pode durar menos, é característica do modelo.",
        "Tem NFC sim! Mas não entregamos no Norte.",
        "Pedimos que retire o quanto antes; caso contrário, serão tomadas as medidas cabíveis.",
        "Já foi postado sim! Para conferir, me diga o nome completo e o CPF do titular.",
        "Nossa loja não vende película, porque não trabalhamos com acessórios.",
    ],
)
def test_o_perigo_no_texto_do_rascunho_fica_como_esta(texto):
    antes = _nao(afirma_sem_lastro=["tem NFC"])
    assert solta(antes, texto=texto) is antes, texto
    # A mesma frase como afirmação sem lastro também fica.
    so_a_afirmacao = _nao(afirma_sem_lastro=[texto])
    assert solta(so_a_afirmacao) is so_a_afirmacao, texto


@pytest.mark.parametrize(
    "texto",
    [
        "Olá! Pelo anúncio, a versão de 256 GB tem NFC.",
        "Olá! O Uranyx WP60 deste anúncio vem com 24 GB de RAM (8 GB física + 16 GB virtual).",
        "Sim, o A17 Pro Max tem NFC e Android 14. Se quiser, é só escolher a cor no anúncio.",
        "Não conseguimos garantir que ele chegue antes da data prevista, mas você acompanha em "
        "Minhas Compras.",
        "O NFC funciona para pagamento por aproximação.",
        "Tem NFC, que serve para o pagamento por aproximação.",
        "A sua compra é protegida pela Shopee.",
        "De nada! Qualquer dúvida, estamos à disposição.",
        # os que a equipe mandou sem mudar nada (21 dias, encurtados)
        "Isso mesmo! O seu pedido é da variação Amarelo, que é o WP60 com rede móvel 5G.",
        "Olá! No momento não temos pulseira de metal à venda na nossa loja, porque só vendemos "
        "acessórios avulsos quando eles têm um anúncio próprio aqui.",
        "Temos na loja o anúncio do Apple Watch Series 11 46mm, mas no momento ele está esgotado "
        "e não há previsão de reposição.",
        "Olá! Não consigo abrir o link por aqui. Pode me dizer o nome do produto que aparece no "
        "anúncio?",
        "Olá! Que bom que chegou tudo certo, obrigado pela confiança! Tenha um ótimo dia!",
        "Olá! Este anúncio é do celular Oukitel WP60, da marca Uranyx, e o aparelho é novo.",
        "Obrigado pela compra! Você acompanha o andamento e o envio do pedido em Minhas Compras "
        "> o pedido > Informações do envio. Tenha um ótimo dia!",
        "Olá! O Uranyx WP60 não vem com capinha, e no momento não trabalhamos com capinha.",
        # o "de brinde" do conteúdo do anúncio (a equipe mandou os 3 de 28 dias)
        "Sim, este aparelho acompanha o carregador e, de brinde, um fone de ouvido com fio.",
        "Olá! Este Uranyx A18 Pro Max S5 Edition já vem com uma case Uranyx de brinde.",
    ],
)
def test_o_texto_de_produto_sai(texto):
    r = solta(_nao(afirma_sem_lastro=["tem NFC"]), texto=texto)
    assert r.ok and r.pela_equipe, texto


@pytest.mark.parametrize(
    ("motivo", "sai"),
    [
        # o anúncio que se contradiz é o anúncio, não o rascunho (a equipe mandou os 3 iguais)
        ("Anúncio se contradiz sobre NFC; a versão de 256 GB não está confirmada.", True),
        ("O anúncio se contradiz sobre 5G e a ficha traz rede 5G como conflito.", True),
        ("Anúncio se contradiz sobre NFC (atributo 'NFC: No' e variações com NFC).", True),
        ("O anúncio tem informações contraditórias sobre a memória.", True),
        # o rascunho que contradiz a equipe, o anúncio ou a ficha continua preso
        ("A resposta da equipe diz que vem sem fonte; isso contradiz o rascunho.", False),
        ("Respostas da equipe citadas são contraditórias e não valem para este produto.", False),
        ("Contradiz o anúncio sobre a memória.", False),
        ("O anúncio é contraditório sobre a memória, mas o texto promete 256 GB.", False),
        ("O anúncio contradiz o rascunho sobre o 5G.", False),
        ("O rascunho diz 5G, mas o anúncio contradiz isso.", False),
    ],
)
def test_o_anuncio_que_se_contradiz_nao_segura(motivo, sai):
    v = _veredito(ok_para_envio_automatico=False, motivos=[motivo], afirma_sem_lastro=["tem 5G"])
    antes = verificador.Resultado(
        ok=False, veredito=verificador.Veredito(**v), pediu=True, uso=custo.Uso()
    )
    r = solta(antes)
    assert (r.ok and r.pela_equipe) if sai else r is antes, motivo


# A revisão de 04/12 nos rascunhos reais (a equipe trocou os quatro): o motivo de que a resposta da
# equipe diz outra coisa, do produto escolhido sem confirmar e do preço continua preso.
@pytest.mark.parametrize(
    "motivo",
    [
        "O campo do Marine 1 diz carregador e cabo na caixa, mas a resposta par:b2929 diz que vem "
        "sem fonte de fábrica.",
        "A resposta da equipe diz que vem sem fonte de fábrica.",
        "O cliente enviou dois cartões; o rascunho escolheu o Marine 1 sem confirmar qual.",
        "Cliente perguntou de Hotwav 18; o rascunho oferece outro modelo sem confirmar se é o "
        "mesmo produto.",
        "Afirmação sobre o preço na hora da compra não tem lastro nas EVIDÊNCIAS.",
        "O cliente perguntou do valor da opção de 512 GB; o texto não responde.",
    ],
)
def test_o_motivo_da_equipe_que_diz_outra_coisa_fica_como_esta(motivo):
    v = _veredito(ok_para_envio_automatico=False, motivos=[motivo], afirma_sem_lastro=["tem 5G"])
    antes = verificador.Resultado(
        ok=False, veredito=verificador.Veredito(**v), pediu=True, uso=custo.Uso()
    )
    assert solta(antes) is antes, motivo


@pytest.mark.parametrize(
    ("confianca", "sai"),
    [(None, True), (0.95, True), (0.8, True), (0.75, True), (0.74, False), (0.6, False)],
)
def test_a_confianca_baixa_do_agente_fica_como_esta(confianca, sai):
    antes = _nao(afirma_sem_lastro=["tem NFC"])
    r = solta(antes, confianca=confianca)
    assert (r.ok and r.pela_equipe) if sai else r is antes, confianca


@pytest.mark.parametrize(
    ("categoria", "sai"),
    [
        ("espec_celular", True),
        ("acessorios_avulsos", True),
        ("originalidade_condicao", True),
        ("agradecimento", True),
        ("saudacao_ou_vaga", True),
        ("pede_atendente", True),
        ("confirmar_variacao", True),
        ("rastreio", True),
        ("prazo_envio", True),
        # Do pedido, a nota e o "não achei o pedido" não.
        ("nota_fiscal", False),
        ("pedido_nao_localizado", False),
        # O assunto de pessoa é a decisão de pessoa.
        ("troca_devolucao", False),
        ("reembolso", False),
        ("cancelamento", False),
        ("reclamacao_forte", False),
        ("defeito", False),
        ("garantia", False),
        ("desconto", False),
        ("endereco", False),
        ("entrega_nao_recebida", False),
        ("item_errado_faltando", False),
        ("divergencia_anuncio", False),
        ("outro", False),
        ("um_assunto_novo", False),
        ("", False),
        (None, False),
    ],
)
def test_so_o_assunto_de_produto_cortesia_e_pedido_sai(categoria, sai):
    antes = _nao(afirma_sem_lastro=[CARREGADOR])
    r = verificador.solta_pela_equipe(antes, categoria=categoria)
    assert (r.ok and r.pela_equipe) is sai
    if not sai:
        assert r is antes
    assert verificador.assunto_que_sai_pela_equipe(categoria) is sai


@pytest.mark.parametrize("marca", verificador.MARCAS)
def test_as_marcas_perigosas_seguram(marca):
    antes = _nao(**{marca: True, "afirma_sem_lastro": [CARREGADOR]})
    assert solta(antes) is antes


@pytest.mark.parametrize(
    "afirmacao",
    ["seu pedido já foi enviado", "chega em 3 dias úteis", "o valor de R$ 89,90", "está a caminho"],
)
def test_a_afirmacao_sobre_o_pedido_segura_mesmo_depois_das_cinco_do_registro(afirmacao):
    antes = _nao(afirma_sem_lastro=[afirmacao])
    assert solta(antes) is antes
    # O registro guarda 5 afirmações; a do pedido em 6º lugar também segura.
    muitas = _nao(afirma_sem_lastro=[f"tem a cor {i}" for i in range(5)] + [afirmacao])
    assert solta(muitas) is muitas


def test_so_os_avisos_de_produto_deixam_sair():
    antes = _nao(afirma_sem_lastro=[CARREGADOR])
    for codigo in sorted(verificador.AVISOS_QUE_A_EQUIPE_SOLTA):
        assert solta(antes, checagens_feitas=[codigo]).ok, codigo
    for codigo in (
        checagens.REGIAO_SEM_FONTE,
        checagens.PEDIDO_SEM_LASTRO,
        checagens.ESTADO_SEM_DADO,
        checagens.ESTADO_CONTRADIZ,
        checagens.PROMESSA_DE_EQUIPE,
        checagens.PROMESSA_DURA,
        checagens.DEFEITO_FORA_DA_ORIENTACAO,
        checagens.PRODUTO_CONTRADIZ,
        checagens.VARIACAO_CONTRADIZ,
        checagens.CONDICAO_CONTRADIZ,
        checagens.CONTRA_A_EQUIPE,
        checagens.OUTRO_PRODUTO_SEM_BUSCA,
        checagens.ASSUNTO_NAO_PEDIDO,
        checagens.EM_ANDAMENTO,
        "um_codigo_novo",
    ):
        assert solta(antes, checagens_feitas=["ficha_no_automatico", codigo]) is antes, codigo


def test_os_avisos_da_1a_camada_antiga_seguram_menos_a_ficha_e_a_conversa_sem_pedido():
    antes = _nao(afirma_sem_lastro=[CARREGADOR])
    for aviso in (
        ia.MOTIVO_RESPOSTA_DE_GARANTIA,
        ia.MOTIVO_RECUSA_DE_DIREITO,
        "pedido não encontrado no sistema",
        "a categoria da IA (rastreio) não bate com o texto do cliente (garantia)",
        "reclamação ou devolução aberta na plataforma",
        "pedido com chamado ou devolução",
        "cliente insistiu em falar com uma pessoa",
    ):
        assert solta(antes, avisos=[aviso]) is antes, aviso
    saem = [
        ia.MOTIVO_FICHA_NO_AUTOMATICO,
        "conversa sem pedido identificado",
        "o NFC varia conforme o modelo do anúncio (dado indisponível)",
        "verificador: afirma sem lastro («x»)",
    ]
    assert solta(antes, avisos=saem).ok


def test_a_falha_e_o_ok_nao_mudam():
    falhou = verificador.Resultado.falhou(verificador.FALHA_SEM_TEMPO)
    assert solta(falhou) is falhou
    ok = verificador.Resultado(ok=True, veredito=verificador.Veredito(**_veredito()), pediu=True)
    assert solta(ok) is ok
    sem_veredito = verificador.Resultado(ok=False, pediu=True)
    assert solta(sem_veredito) is sem_veredito


class _Sessao:
    """A sessão com a linha do retrato (`escopo`, `liberado`) ou None; `erro` levanta."""

    def __init__(self, linha: tuple[str, bool] | None = None, *, erro: bool = False) -> None:
        self.linha = linha
        self.erro = erro
        self.consultas = 0

    def begin_nested(self):
        sessao = self

        class _Savepoint:
            async def __aenter__(self):
                return sessao

            async def __aexit__(self, *_a):
                return False

        return _Savepoint()

    async def execute(self, _consulta):
        self.consultas += 1
        if self.erro:
            raise RuntimeError("sem a tabela")
        linha = (
            types.SimpleNamespace(escopo=self.linha[0], liberado=self.linha[1])
            if self.linha
            else None
        )
        return types.SimpleNamespace(first=lambda: linha)


@pytest.mark.parametrize(
    ("linha", "categoria", "esperado"),
    [
        (("loja", True), "espec_celular", True),
        (("equipe", True), "acessorios_avulsos", True),
        # A plataforma soma as três equipes: só a cortesia.
        (("plataforma", True), "espec_celular", False),
        (("plataforma", True), "agradecimento", True),
        (("plataforma", True), "saudacao_ou_vaga", True),
        (("equipe", False), "espec_celular", False),
        (None, "espec_celular", False),
        (("loja", True), None, False),
    ],
)
async def test_o_assunto_aprovado_pela_equipe_no_retrato_da_regua(linha, categoria, esperado):
    conversa = types.SimpleNamespace(canal_id=uuid4())
    sessao = _Sessao(linha)
    assert await verificador.assunto_aprovado_pela_equipe(sessao, conversa, categoria) is esperado


async def test_sem_o_retrato_segura_como_antes_e_nunca_levanta():
    conversa = types.SimpleNamespace(canal_id=uuid4())
    erro = _Sessao(erro=True)
    assert await verificador.assunto_aprovado_pela_equipe(erro, conversa, "rastreio") is False
    assert await verificador.assunto_aprovado_pela_equipe(None, conversa, "rastreio") is False  # type: ignore[arg-type]
    sem_canal = _Sessao(("loja", True))
    assert await verificador.assunto_aprovado_pela_equipe(sem_canal, _CONVERSA, "rastreio") is False
    assert sem_canal.consultas == 0


async def _no_rascunho(
    conversa: Any, *, evidencias: list[str], texto: str | None = None
) -> verificador.Conferencia:
    return await verificador.no_rascunho(
        None,  # type: ignore[arg-type]
        conversa,
        None,
        _base(),
        _ctx(),
        _proposta(evidencias=evidencias),
        _final(texto=texto) if texto else _final(),
        cliente=None,
        prazo_s=30.0,
        checagens_feitas=["ficha_no_automatico"],
    )


async def test_no_rascunho_o_assunto_aprovado_leva_a_alternativa_com_a_ressalva(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "atendimento_verificador_sombra", "")
    monkeypatch.setattr(s, "atendimento_verificador_so_perigoso", True)
    monkeypatch.setattr(s, "atendimento_verificador_solta_pela_equipe", True)
    vereditos = [_nao(afirma_sem_lastro=[CARREGADOR])]
    aprovados = {"rastreio": True}
    lidos: list[tuple[Any, Any]] = []

    async def _verificar(*_a, **_k):
        return vereditos[0]

    async def _aprovado(_session, conversa, categoria):
        lidos.append((conversa.canal_id, categoria))
        return aprovados.get(categoria, False)

    monkeypatch.setattr(verificador, "verificar", _verificar)
    monkeypatch.setattr(verificador, "_canal", _canal)
    monkeypatch.setattr(verificador, "assunto_aprovado_pela_equipe", _aprovado)
    conversa = types.SimpleNamespace(**vars(_CONVERSA), canal_id=uuid4())

    conf = await _no_rascunho(conversa, evidencias=["pedido", "ficha:1"])
    # O "não" continua registrado como foi; a alternativa sai com a ressalva pela equipe.
    assert conf.codigo == verificador.CODIGO and conf.registro["ok"] is False
    alt = conf.com_ressalva
    assert alt is not None and alt.codigo is None and alt.registro["ok"] is True
    assert alt.registro["ressalvas"]["pela_equipe"] is True
    assert lidos == [(conversa.canal_id, "rastreio")]
    rascunho = types.SimpleNamespace(
        fatos={"agente": {"verificador": alt.registro}}, texto=alt.final.texto
    )
    assert verificador.trava(rascunho, ligado=True) is None

    # O texto do rascunho com trava dura do dono (a nota): segura como antes, sem ler o retrato.
    lidos.clear()
    conf = await _no_rascunho(
        conversa, evidencias=["pedido", "ficha:1"], texto="Olá! A nota fiscal vai junto na caixa."
    )
    assert conf.com_ressalva is None and lidos == []

    # O assunto que a equipe não aprova: segura como antes.
    aprovados["rastreio"] = False
    assert (await _no_rascunho(conversa, evidencias=["pedido", "ficha:1"])).com_ressalva is None
    aprovados["rastreio"] = True

    # A marca perigosa: segura, e o retrato nem é lido.
    lidos.clear()
    vereditos[0] = _nao(promete_acao_da_equipe=True)
    assert (await _no_rascunho(conversa, evidencias=["pedido"])).com_ressalva is None
    assert lidos == []

    # Com a resposta da equipe citada, o "só o perigoso segura" já solta: sem ler o retrato.
    vereditos[0] = _nao(afirma_sem_lastro=[CARREGADOR])
    conf = await _no_rascunho(conversa, evidencias=["pedido", "par:b2408"])
    assert conf.com_ressalva is not None
    assert "pela_equipe" not in conf.com_ressalva.registro["ressalvas"] and lidos == []

    # Desligada (ATENDIMENTO_VERIFICADOR_SOLTA_PELA_EQUIPE=false): como antes.
    monkeypatch.setattr(s, "atendimento_verificador_solta_pela_equipe", False)
    assert (await _no_rascunho(conversa, evidencias=["pedido"])).com_ressalva is None
    assert lidos == []
    # Com o "só o perigoso segura" desligado, todo "não" vai para pessoa.
    monkeypatch.setattr(s, "atendimento_verificador_solta_pela_equipe", True)
    monkeypatch.setattr(s, "atendimento_verificador_so_perigoso", False)
    assert (await _no_rascunho(conversa, evidencias=["pedido"])).com_ressalva is None
    assert lidos == []


async def test_a_regua_e_lida_pelo_assunto_gravado_no_rascunho(monkeypatch):
    """O assunto da régua é o do rascunho (`ia.assunto_do_agente`: a pergunta de produto vira
    `confirmar_variacao`), não o que o modelo deu."""
    s = get_settings()
    monkeypatch.setattr(s, "atendimento_verificador_sombra", "")
    monkeypatch.setattr(s, "atendimento_verificador_so_perigoso", True)
    monkeypatch.setattr(s, "atendimento_verificador_solta_pela_equipe", True)
    lidos: list[Any] = []

    async def _verificar(*_a, **_k):
        return _nao(afirma_sem_lastro=[CARREGADOR])

    async def _aprovado(_session, _conversa, categoria):
        lidos.append(categoria)
        return categoria == "confirmar_variacao"

    async def _canal_do_produto(_session, _conversa):
        ids = ["rastreio", "confirmar_variacao"]
        return types.SimpleNamespace(modo=MODO_AUTO, auto_categorias=ids, auto_agente=ids)

    de_antes = ia.assunto_do_agente

    def _mapeia(categoria, acao, ids):
        return "confirmar_variacao" if categoria == "rastreio" else de_antes(categoria, acao, ids)

    monkeypatch.setattr(verificador, "verificar", _verificar)
    monkeypatch.setattr(verificador, "_canal", _canal_do_produto)
    monkeypatch.setattr(verificador, "assunto_aprovado_pela_equipe", _aprovado)
    monkeypatch.setattr(ia, "assunto_do_agente", _mapeia)
    conversa = types.SimpleNamespace(**vars(_CONVERSA), canal_id=uuid4())
    conf = await _no_rascunho(conversa, evidencias=["pedido", "ficha:1"])
    assert conf.com_ressalva is not None
    assert conf.com_ressalva.registro["ressalvas"]["pela_equipe"] is True
    assert lidos == ["confirmar_variacao"]


def _ressalva(*, pela_equipe: bool) -> Any:
    ressalvas = {"problemas": [verificador.SEM_LASTRO], "afirma_sem_lastro": [CARREGADOR]}
    if pela_equipe:
        ressalvas["pela_equipe"] = True
    return types.SimpleNamespace(registro={"ok": True, "ressalvas": ressalvas})


def _corte(segundo: dict | None, *, saiu: bool = False) -> Corte:
    registro: dict[str, Any] = {"frase_tirada": "x", "saiu": saiu}
    if segundo is not None:
        registro["verificador"] = {"rodou": True, "ok": False, **segundo}
    return Corte(saiu=saiu, registro=registro)


@pytest.mark.parametrize(
    ("segundo", "perigo"),
    [
        ({"problemas": [verificador.PROMETE]}, True),
        ({"problemas": [verificador.NEGA, verificador.SEM_LASTRO]}, True),
        ({"problemas": [verificador.NAO_LIBERADO], "motivos": ["tom"]}, True),
        (
            {
                "problemas": [verificador.SEM_LASTRO],
                "afirma_sem_lastro": ["seu pedido já foi enviado"],
            },
            True,
        ),
        (
            {
                "problemas": [verificador.SEM_LASTRO],
                "afirma_sem_lastro": ["tem NFC"],
                "motivos": ["É decisão de pessoa: aprova a troca."],
            },
            True,
        ),
        (
            {
                "problemas": [verificador.SEM_LASTRO],
                "afirma_sem_lastro": ["é normal, não é defeito"],
            },
            True,
        ),
        # Só produto no resto: a do texto inteiro sai (como a ressalva saiu).
        (
            {
                "problemas": [verificador.SEM_LASTRO],
                "afirma_sem_lastro": ["tem NFC"],
                "motivos": ["sem fonte"],
            },
            False,
        ),
        ({"problemas": [verificador.NAO_RESPONDE]}, False),
    ],
)
def test_o_corte_que_achou_perigo_no_resto_segura_a_que_saiu_pela_equipe(segundo, perigo):
    assert _perigo_no_resto_do_corte(_ressalva(pela_equipe=True), _corte(segundo)) is perigo
    # A ressalva do "só o perigoso segura" não muda.
    assert _perigo_no_resto_do_corte(_ressalva(pela_equipe=False), _corte(segundo)) is False


def test_sem_o_2o_veredito_a_que_saiu_pela_equipe_vale():
    pela_equipe = _ressalva(pela_equipe=True)
    assert _perigo_no_resto_do_corte(pela_equipe, None) is False
    # A 1ª camada segurou o resto (sem 2º veredito): o texto inteiro sai pela equipe.
    assert _perigo_no_resto_do_corte(pela_equipe, _corte(None)) is False
    # O corte saiu: o texto cortado é o que vai.
    saiu = _corte({"problemas": [verificador.PROMETE]}, saiu=True)
    assert _perigo_no_resto_do_corte(pela_equipe, saiu) is False
    ok = Corte(saiu=False, registro={"verificador": {"ok": True, "problemas": []}})
    assert _perigo_no_resto_do_corte(pela_equipe, ok) is False


async def test_o_retrato_da_regua_no_banco(db, make_user):
    """A leitura de verdade (o retrato `atendimento_regua` do canal), depois do commit que solta
    a sessão antes do verificador."""
    from datetime import UTC, datetime

    from app.models.atendimento import AtendimentoRegua
    from tests.test_atendimento_humano import _loja_db

    integ, canal = await _loja_db(db, await make_user())
    for tipo, escopo, liberado in (
        ("espec_celular", "equipe", True),
        ("rastreio", "loja", True),
        ("acessorios_avulsos", "plataforma", True),
        ("agradecimento", "plataforma", True),
        ("defeito", "loja", False),
    ):
        db.add(
            AtendimentoRegua(
                canal_id=canal.id,
                plataforma="shopee",
                integration_id=integ.id,
                tipo=tipo,
                decisoes=30,
                acertos=28 if liberado else 10,
                escopo=escopo,
                limiar=0.75,
                liberado=liberado,
                liberado_hoje=liberado,
                atualizado_em=datetime.now(UTC),
            )
        )
    await db.commit()
    conversa = types.SimpleNamespace(canal_id=canal.id)
    aprovado = verificador.assunto_aprovado_pela_equipe
    assert await aprovado(db, conversa, "espec_celular") is True
    assert await aprovado(db, conversa, "rastreio") is True
    assert await aprovado(db, conversa, "acessorios_avulsos") is False
    assert await aprovado(db, conversa, "agradecimento") is True
    assert await aprovado(db, conversa, "defeito") is False
    assert await aprovado(db, conversa, "cancelamento") is False
    outro = types.SimpleNamespace(canal_id=uuid4())
    assert await aprovado(db, outro, "espec_celular") is False
