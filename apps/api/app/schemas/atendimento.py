"""Contratos da tela `/atendimento` (routers/atendimento.py).

Os ids de conversa e de mensagem são TEXTO, não UUID: a mesma lista mostra as
conversas do marketplace (`<uuid>`) e as DMs do Instagram (`ig:<uuid>`, só
leitura), e a tela não precisa saber de onde cada uma veio para abrir.

Os valores de modo, categoria, plataforma e canal são validados contra
`services/atendimento/constantes.py` — o mesmo vocabulário do banco. A
categoria da REGRA do manual é a exceção: a lista oficial mora na tabela
`atendimento_categorias` (o manual base importado), então aqui só se confere
o formato e o router confere se ela existe.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.services.atendimento.constantes import (
    CANAIS_POR_PLATAFORMA,
    MODOS,
    PLATAFORMAS_CAIXA,
    PRIORIDADE_REGRA_PADRAO,
    SITES,
    TIPO_REGRA_CATEGORIA,
    TIPOS_REGRA,
)

# Mesmo formato dos ids de `constantes.CATEGORIAS` e da coluna String(32).
_FORMATO_CATEGORIA = re.compile(r"^[a-z0-9_]{1,32}$")


def _texto_opcional(valor: str | None) -> str | None:
    if valor is None:
        return None
    valor = valor.strip()
    return valor or None


def _plataforma(valor: str | None) -> str | None:
    """Vazio/"todas" = vale para todas; senão uma plataforma da caixa (Temu e
    AliExpress, lidas pelo robô, inclusive: a regra do manual vale para a
    sugestão da IA delas)."""
    v = (valor or "").strip().lower()
    if v in ("", "todas"):
        return None
    if v not in PLATAFORMAS_CAIXA:
        raise ValueError(f"plataforma desconhecida: {v}")
    return v


def _canal(valor: str | None) -> str | None:
    v = (valor or "").strip().lower()
    if v in ("", "todos"):
        return None
    canais = {c for cs in CANAIS_POR_PLATAFORMA.values() for c in cs}
    if v not in canais:
        raise ValueError(f"canal desconhecido: {v}")
    return v


def _tipo_regra(valor: str | None) -> str | None:
    """Tipo da regra do manual (P7), um de `constantes.TIPOS_REGRA`.

    `seguranca` vale para toda mensagem e vem PRIMEIRO no prompt;
    `categoria` só entra quando a mensagem foi classificada naquele assunto
    (sem assunto = geral); `estilo` (tom, assinatura) vem por último. Só as
    de `categoria` podem bater umas com as outras.
    """
    if valor is None:
        return None
    v = str(valor).strip().lower()
    if v not in TIPOS_REGRA:
        raise ValueError(f"tipo de regra desconhecido: {v[:40]}")
    return v


def _categoria(valor: str | None) -> str | None:
    """Vazio/"geral" = regra geral (vale para qualquer assunto); senão um id de categoria.

    Só o formato: se a categoria EXISTE (e está ativa) quem confere é o
    router, contra a tabela do manual base (`manual.categorias_ativas`).
    """
    v = (valor or "").strip().lower()
    if v in ("", "geral", "todas"):
        return None
    if not _FORMATO_CATEGORIA.match(v):
        raise ValueError(f"categoria inválida: {v[:40]}")
    return v


# ── Conversa ──────────────────────────────────────────────────────────────


class HumanoOut(BaseModel):
    """Por que a conversa está na Caixa Humano (09/10/2026; `services/atendimento/humano`).

    `motivos` = os códigos (`constantes.ORDEM_HUMANO`), do mais importante
    para o menos — o chip da lista mostra o primeiro; `rotulos` = como a tela
    escreve cada um (mesma ordem). `assuntos` = os assuntos só de pessoa que
    o cliente citou (motivo `assunto`), com o nome em `assuntos_rotulos`. Só
    códigos e rótulos fixos: nada do texto do comprador nem do motivo que o
    modelo escreveu (esse fica no painel da sugestão).
    """

    motivos: list[str] = Field(default_factory=list)
    rotulos: list[str] = Field(default_factory=list)
    assuntos: list[str] = Field(default_factory=list)
    assuntos_rotulos: list[str] = Field(default_factory=list)
    # A conversa está na Caixa Humano (a loja num dos modos dela — 14/10/2026,
    # `humano.LojasDaCaixa.tem`). False = precisa de pessoa, mas a loja está
    # fora dos modos (em Observar, o Duoke responde): o chip só informa.
    na_caixa: bool = True
    # D1 (23/10/2026, "responde e marca"): a IA já respondeu o cliente e a ação
    # (aprovar/recusar a devolução na plataforma) continua com a pessoa.
    pos_envio: bool = False


class EmailResumoOut(BaseModel):
    """O e-mail da linha, só na conversa de E-MAIL da ponte (13/10/2026: a lista
    da aba E-mail, `?caixa=email`). Do `dados.mail` da conversa — nada do texto.

    `protocolo`/`tipo`/`tipo_rotulo`/`marca` = o chamado do site (RF6; tipo =
    sac | atacado | duvidas); `alias` = o endereço da loja que recebeu;
    `destaque` = veio de pasta de problema/reclamação.
    """

    protocolo: str | None = None
    tipo: str | None = None
    tipo_rotulo: str | None = None
    marca: str | None = None
    alias: str | None = None
    destaque: bool = False
    tipo_email: str | None = None
    tipo_email_inferido: bool = False
    caso_id: str | None = None


class ConversaResumoOut(BaseModel):
    """Uma linha da lista (marketplace ou Instagram)."""

    id: str
    plataforma: str
    canal: str
    conta: str | None = None
    integration_id: UUID | None = None
    comprador_nome: str | None = None
    # URL da foto que a API de chat entregou (Shopee/TikTok); None = a tela
    # mostra as iniciais (ML, Amazon, Instagram).
    comprador_avatar: str | None = None
    pedido_marketplace: str | None = None
    anuncio_titulo: str | None = None
    ultima_mensagem_em: datetime | None = None
    ultima_mensagem_resumo: str | None = None
    # texto | imagem | produto | pedido | outro — a prévia "[Pedido]",
    # "[Produto]", "[Imagem]" da lista, como no Duoke. None = sem mensagem.
    ultima_mensagem_tipo: str | None = None
    ultima_autor: str | None = None
    # O turno (14/10/2026): a última mensagem do cliente — ou a criação, sem
    # ela. A ordem da Caixa Humano (a mais nova em cima) e o cursor dela.
    # None no Direct do Instagram.
    turno_em: datetime | None = None
    aguardando_resposta: bool = False
    prazo_resposta_em: datetime | None = None
    situacao: str
    nao_lidas: int = 0
    # "Visto no DaVinci" (15/10/2026, migration 0399): até onde uma pessoa
    # que mexe viu a conversa na tela (POST /visto ou /lida — a chegada da
    # mensagem mais nova que a tela mostrava). O número da Caixa só conta a
    # mensagem do comprador que chegou depois dele; a tela relê o /resumo
    # quando ele muda. None = ninguém abriu (e no Direct).
    visto_em: datetime | None = None
    # Nas filas de e-mail, a chegada mais recente é o limite do POST /visto.
    # O horário de envio (`ultima_mensagem_em`) pode ser antigo numa importação.
    # None nos outros canais; ler não resolve nem fecha a conversa.
    email_visto_ate: datetime | None = None
    email_lido: bool | None = None
    # Uma migração conferida inicia um controle próprio de leitura. O ID
    # impede que um POST da tela anterior consuma mensagens da nova base.
    notificacoes_migracao_id: str | None = None
    notificacoes_visto_em: datetime | None = None
    # No "Falta responder" da Caixa, IGUAL AO DUOKE (14/10/2026,
    # `services/atendimento/pendente.py`): o comprador por último (qualquer
    # mensagem da loja responde, até a automática) ou não lida no chat da
    # Shopee/TikTok; onde a plataforma diz de quem é a vez, a fila. A tela
    # marca a linha (negrito, bolinha) por ele. A fila de verdade (a IA, o
    # prazo) continua `aguardando_resposta`. Também a conversa do número com
    # bolinha (`numero_duoke` > 0): o chat desde 28/10/2026 e a reclamação do
    # ML desde 03/11/2026 (`pendente.falta_responder_na_caixa`).
    falta_responder: bool = False
    # Mensagens do comprador desde a última resposta de verdade (a bolinha
    # da Caixa Humano).
    pendentes: int = 0
    # O número DESTA conversa na Caixa (15/10/2026, `pendente.nao_lidas_duoke`
    # por linha — a mesma régua do número da loja, com o "visto no DaVinci"):
    # a bolinha da linha na Caixa, com ou sem a marca do "Falta responder";
    # a soma das linhas de uma loja é o número dela. None fora do número
    # (avaliação, reclamação da Shopee/TikTok… — a bolinha de antes). A
    # reclamação do ML tem número desde 15/10/2026 (`pendente.do_numero`: o
    # Duoke a junta ao pack e conta o mediador).
    numero_duoke: int | None = None
    tem_rascunho: bool = False
    atribuido_a: UUID | None = None
    atribuido_a_nome: str | None = None
    ia_pausada: bool = False
    sem_resposta_necessaria: bool = False
    # Comentário das redes com pergunta ainda sem resposta da marca (RF7,
    # 02/10/2026): selo "pergunta" e frente da fila no Mídia/"Falta responder".
    eh_pergunta: bool = False
    # Chat de AFILIADO da Shopee (15/10/2026, `dados.afiliado`): o selo
    # "Afiliado" na lista — conta no número da Caixa e, desde 29/10/2026, a
    # PESSOA responde por aqui (a IA e as automações nunca).
    afiliado: bool = False
    somente_leitura: bool = False
    # Há resposta NOSSA em `revisar` (timeout, envio interrompido): pode ter
    # saído ou não. Continua contando como resposta (não se responde por
    # cima), mas alguém precisa conferir na plataforma — filtro "A conferir".
    envio_a_conferir: bool = False
    # Etiqueta = status atual (RF1, 01/10/2026; `services/atendimento/
    # etiqueta`): pre_venda | pos_venda | reclamacao | devolucao |
    # ag_cancelamento (constantes.ETIQUETAS). None = ainda não calculada (e
    # sempre no Instagram). `etiquetas_secundarias` = as outras abertas ao
    # mesmo tempo, da mais urgente para a menos (o indicador pequeno);
    # `etiqueta_manual` = um atendente trocou à mão (vale até o próximo
    # acontecimento automático).
    etiqueta: str | None = None
    etiqueta_desde: datetime | None = None
    etiquetas_secundarias: list[str] = Field(default_factory=list)
    etiqueta_manual: bool = False
    # Avaliação de venda PENDENTE ligada à conversa (RF8, 02/10/2026): a pior
    # nota (1–5) — o selo "AVALIAÇÃO ★★" da lista; 1–3 em destaque. Só vem
    # quando a etiqueta (ou o indicador) é `avaliacao`; senão None.
    avaliacao_estrelas: int | None = None
    # A conta do cadastro Redes Sociais (02/10/2026): no Direct do Instagram
    # (`dm_conversas.rede_social_id`) — a barra de lojas separa por conta.
    # None nas outras.
    rede_social_id: UUID | None = None
    # Caixa Humano (09/10/2026): a conversa está nela AGORA (falta responder
    # e a IA não pode) — com os motivos. None = não está (vem também na Caixa
    # normal: o chip âmbar da linha).
    humano: HumanoOut | None = None
    # Só na conversa de e-mail da ponte (a lista da aba E-mail); None nas outras.
    email: EmailResumoOut | None = None


class CopiaAmazonOut(BaseModel):
    """Uma cópia do Seller Central que empatou entre esta e outra conversa do
    mesmo pedido/nome (`amazon_email.copias_a_conferir`).

    `texto` é o que a LOJA escreveu no Seller Central (a pessoa confere se
    responde esta conversa). `outras` = quantas outras conversas ela pode ter
    respondido. `pode_escolher` = dá para gravar com 1 clique ("Esta foi a
    respondida" / "Não foi esta"); a marca de antes de 08/10/2026 só avisa
    até a leitura seguinte reavaliá-la.
    """

    message_id: str
    em: datetime
    texto: str | None = None
    pedido: str | None = None
    outras: int = 0
    pode_escolher: bool = False


class ConversaOut(ConversaResumoOut):
    """A conversa aberta: a linha da lista + o que só o detalhe precisa."""

    comprador_id: str | None = None
    anuncio_id: str | None = None
    bloqueio_motivo: str | None = None
    pode_enviar_ate: datetime | None = None
    # Amazon: os links do rodapé do e-mail do comprador, que o leitor da caixa
    # (`services/atendimento/amazon_email.py`) guarda em `conversa.dados`.
    # Campos soltos, não o `dados` inteiro: a tela só precisa destes, e o
    # `dados` carrega pedido, anúncio e reclamação à toa. Só saem se forem o
    # https do próprio Seller Central (vieram de e-mail, texto de fora);
    # qualquer outra coisa — ou outra plataforma — sai None.
    # - `amazon_link_sem_resposta`: o "Não é necessária resposta" da Amazon,
    #   já assinado, do e-mail MAIS NOVO do comprador. Quem abre é a pessoa,
    #   numa aba nova (abrir marca o caso como resolvido na Amazon);
    # - `amazon_link_caso` / `amazon_caso_id`: o botão "Abrir no Seller
    #   Central" (a tela monta o link pelo id quando só ele existe).
    amazon_link_sem_resposta: str | None = None
    amazon_link_caso: str | None = None
    amazon_caso_id: str | None = None
    # - `amazon_copia_a_conferir_em`: a Central respondeu alguém com este nome
    #   (a cópia da resposta empatou entre duas ou mais conversas, e nenhuma
    #   saiu da fila). Só enquanto esta aguarda e nenhuma pergunta mais nova
    #   chegou: a tela pede para conferir no Seller Central.
    amazon_copia_a_conferir_em: datetime | None = None
    # - `amazon_copias_a_conferir`: essas cópias, inteiras (08/10/2026), para a
    #   escolha de 1 clique (POST /conversas/{id}/amazon-copia). Mesma regra
    #   de quando aparecem; a mais nova por último.
    amazon_copias_a_conferir: list[CopiaAmazonOut] = Field(default_factory=list)
    # A conversa de e-mail que a PONTE da Central criou (`dados.fonte='tuta'` +
    # `dados.mail`, 08/10/2026): só nela a tela responde pela fila da Central.
    # A da Amazon que veio pelo Gmail (canal email também) fica False.
    email_da_ponte: bool = False


class ListaConversasOut(BaseModel):
    itens: list[ConversaResumoOut]
    # Cursor da página seguinte (volta em `antes_de`); None = fim. Opaco para
    # a tela: na ordem por recência é a `ultima_mensagem_em` (ISO) do último
    # item; na aba "Falta responder" (ordem pelo prazo mais curto,
    # 01/10/2026) é `prazo:<prazo ISO ou vazio>|<id>`; na Caixa Humano (pelo
    # turno, o mais novo em cima — 14/10/2026), `turno:<turno ISO>|<id>`.
    proximo: str | None = None


class CitadaOut(BaseModel):
    """A mensagem que esta CITA — o "responder" da plataforma (17/11/2026).

    O dono: no Duoke dava para ver em qual mala o comprador respondeu; aqui não.
    Montada por `services/atendimento/citacao.py` (Shopee `payload.quoted_msg`;
    Zap `payload.zap.contexto_wamid`). A tela desenha o bloco em cima do balão.
    """

    # O id da citada na plataforma (o `message_id` da Shopee, o wamid do Zap).
    externo_id: str
    # A nossa linha da citada na MESMA conversa (o clique rola até ela); None =
    # não está gravada aqui.
    mensagem_id: str | None = None
    # "loja" | "cliente" (None = não se sabe).
    autor: str | None = None
    # texto | imagem | video | produto | pedido | outro
    tipo: str = "outro"
    # Até 200 caracteres (o texto, a legenda, o título do anúncio, "Pedido nº").
    texto: str | None = None
    # A miniatura (https da plataforma ou a nossa cópia do Zap, caminho relativo).
    imagem_url: str | None = None


class MensagemOut(BaseModel):
    id: str
    autor: str
    origem: str
    # Nome de quem da equipe enviou (davinci_humano) ou do comprador.
    autor_nome: str | None = None
    tipo: str
    texto: str | None = None
    anexos: list[Any] = Field(default_factory=list)
    enviada_em: datetime | None = None
    status: str
    erro: str | None = None
    # "Saiu" pelo simulador (só local): não chegou a ninguém. Vem do que o
    # envio gravou, não da chave de hoje — com a Amazon na exceção do
    # simulador, a resposta dela CHEGA ao comprador (a tela avisa pelo campo).
    simulado: bool = False
    # E-mail (08/10/2026, a ponte da Central de e-mail): o resumo do e-mail
    # desta mensagem (pasta, alias, assunto já protegido, suspeito, anexos) —
    # o cartão pede o resto a GET /api/atendimento/email/conversas/{id}/emails.
    # Na nossa resposta pela fila da Central: de, para, assunto e o status do job.
    email: dict[str, Any] | None = None
    # A fala do AFILIADO no chat de afiliado da Shopee (15/10/2026): gravada
    # como `sistema` (não abre a vez na fila), mas é gente — a tela desenha o
    # balão dele à esquerda, com "Afiliado · <nome>" (`autor_nome`).
    do_afiliado: bool = False
    # Zap (26/10/2026, Onda 2 — docs/zap/desenho.md §5.6 item 7): os tiques da
    # nossa resposta. `entrega` = o maior status que a Meta mandou pelo webhook
    # (`payload.zap.entrega`: sent · delivered · read · played · failed);
    # `entrega_erro` = a frase do erro da Meta (`zap_erros`), para o balão
    # que não saiu; `retida_pela_meta` = o envio voltou
    # `held_for_quality_assessment` (`payload.envio.zap.message_status`).
    entrega: str | None = None
    entrega_erro: str | None = None
    retida_pela_meta: bool = False
    # Reclamação do ML (28/10/2026): a quem a fala da LOJA foi — "comprador"
    # ou "mediador" (o `receiver_role` gravado em `payload.para`).
    para: str | None = None
    # O "apagar" (03/11/2026, o "Retirar" do Duoke): até quando o botão vale
    # nesta mensagem — calculado, sem coluna (`apagar.pode_apagar_ate`). None =
    # não aparece (não é nossa, não é Shopee, passou o prazo...). A tela não
    # fixa plataforma nem prazo: lê daqui.
    pode_apagar_ate: datetime | None = None
    # A mensagem da loja APAGADA na plataforma (pelo botão ou por fora, no
    # Duoke): `falhou` com `ERRO_APAGADA`. O balão troca o "não saiu" pelo
    # selo "apagada — o comprador não vê mais" e não oferece "tentar de novo".
    apagada: bool = False
    # A mensagem citada pelo "responder" (17/11/2026, `CitadaOut`). None = não cita.
    citada: CitadaOut | None = None


class ApagarOut(BaseModel):
    """POST /mensagens/{id}/apagar: a mensagem marcada e a conversa recalculada."""

    mensagem: MensagemOut
    conversa: ConversaOut
    # A apagada era da IA: a IA pausou nesta conversa (a tela avisa).
    ia_pausada: bool = False


class AcaoPessoaOut(BaseModel):
    """Uma ação de pessoa da régua do agente (spec 6.3): o código e como a tela escreve."""

    codigo: str
    rotulo: str


class AgenteResumoOut(BaseModel):
    """O rastro ENXUTO do agente (Claude) num rascunho dele (20/10/2026).

    Só o que a pessoa precisa para confiar (ou não) na sugestão: as
    ferramentas que ele consultou, na ordem da 1ª consulta e sem repetir
    (`ver_pedido`, `ver_anuncio`...), e as ações de pessoa que ele (ou o
    código) marcou. Nada dos argumentos nem do resultado das ferramentas.
    """

    ferramentas: list[str] = Field(default_factory=list)
    # As ferramentas que falharam (dado indisponível, fora do escopo).
    ferramentas_com_erro: list[str] = Field(default_factory=list)
    acoes_pessoa: list[AcaoPessoaOut] = Field(default_factory=list)
    # responder | perguntar | pessoa (None = parou antes da proposta).
    acao: str | None = None
    # Por que o laço parou (`agente.PARADA_*`): fim, prazo, recusa...
    parada: str | None = None
    # Rodada 4 (21/10/2026): os avisos das regras SUAVES da camada
    # determinística (`fatos.agente.avisos`) que o motivo ainda não diz — a
    # sugestão fica (no copiloto), mas a pessoa confere o ponto antes de enviar.
    avisos: list[str] = Field(default_factory=list)


class AprovacaoOut(BaseModel):
    """A régua do assunto no canal (13/11/2026, `regua.py`): a aprovação da EQUIPE nas
    últimas decisões sobre o rascunho daquele assunto — nunca a certeza do modelo."""

    tipo: str
    decisoes: int
    acertos: int
    fracao: float
    limiar: float
    liberado: bool
    escopo: str


class RascunhoOut(BaseModel):
    id: UUID
    texto: str | None = None
    categoria: str | None = None
    confianca: float | None = None
    precisa_humano: bool = True
    motivo: str | None = None
    validador_erros: list[Any] = Field(default_factory=list)
    status: str
    created_at: datetime | None = None
    # Ela responde o turno ATUAL (o gatilho na última mensagem do cliente ou
    # depois — `humano.sugestao_do_turno`, 14/10/2026)? False = o cliente
    # escreveu de novo depois: a tela não põe o selo "precisa de pessoa"
    # (a Caixa Humano não conta com ela). None = não calculado (a tela trata
    # como do turno).
    do_turno_atual: bool | None = None
    # Só no rascunho do AGENTE (`prompt_versao="ag1"`, 20/10/2026): o que ele
    # consultou e as ações de pessoa. None = rascunho do legado.
    agente: AgenteResumoOut | None = None
    # A LINHA DA DÚVIDA (13/11/2026, `services/atendimento/duvida.py`): por que não saiu
    # sozinho, em uma frase (a última decisão do portão). None = sem decisão gravada.
    duvida: str | None = None
    # A aprovação da equipe no assunto (só com a régua ligada; None = sem régua).
    aprovacao: AprovacaoOut | None = None


class DestinoOut(BaseModel):
    """Um destino da mensagem na reclamação: `comprador` ou `mediador`."""

    chave: str
    rotulo: str


class EnvioOut(BaseModel):
    """Se a pessoa pode responder AGORA — as mesmas travas do envio."""

    pode_enviar: bool
    # Texto para a faixa da tela; `codigo` é o estável (mesmo da recusa).
    motivo: str | None = None
    codigo: str | None = None
    limite_caracteres: int
    # None = não há loja por trás (Amazon sem conta identificada): não existe
    # modo a mostrar — a tela pede para escolher a conta.
    modo: str | None = None
    sla_horas: int
    # Canal em `observar` OU envio desligado: quem responde é o Duoke/Seller
    # Center, e a tela troca a caixa de envio pelo painel "O que a IA
    # responderia" (o primeiro teste em produção é só observando).
    modo_observacao: bool = False
    # Reclamação do ML (28/10/2026): para quem a loja pode escrever AGORA, na
    # ordem (o primeiro é o padrão da caixa). Vazio fora da reclamação.
    destinos: list[DestinoOut] = Field(default_factory=list)


class AvaliacaoResumoOut(BaseModel):
    """O 👍/👎 que a pessoa deu à sugestão (e a correção, quando errou)."""

    nota: str | None = None
    correcao: str | None = None
    # A nota é de OUTRA pessoa (não de quem está vendo). Na fase de
    # observação, quem só lê não a troca (409 `avaliacao_de_outra_pessoa`) e
    # a tela mostra só o selo.
    de_outra_pessoa: bool = False


class RespostaRealOut(BaseModel):
    """A primeira resposta da LOJA depois da mensagem que a sugestão responde.

    Qualquer origem (Duoke/Seller Center, equipe pelo DaVinci): é o outro
    lado do "IA × equipe". `mensagem_id` é para a tela pôr a comparação logo
    abaixo da resposta real.
    """

    mensagem_id: str
    texto: str | None = None
    enviada_em: datetime | None = None
    origem: str


class SugestaoOut(BaseModel):
    """Uma sugestão da IA que NÃO saiu pelo DaVinci (o que a IA teria respondido)."""

    id: UUID
    texto: str | None = None
    categoria: str | None = None
    confianca: float | None = None
    # pendente | substituido | bloqueado | descartado
    status: str
    created_at: datetime | None = None
    precisa_humano: bool = True
    validador_erros: list[Any] = Field(default_factory=list)
    # A mensagem do cliente que ela responde (None = a mensagem sumiu).
    mensagem_gatilho_id: str | None = None
    avaliacao: AvaliacaoResumoOut | None = None
    resposta_real: RespostaRealOut | None = None
    # Responde o turno ATUAL da conversa (como no `RascunhoOut`, 14/10/2026)?
    # O selo "precisa de pessoa" do painel só vale para ela.
    do_turno_atual: bool | None = None


class EtiquetaHistoricoOut(BaseModel):
    """Uma mudança de etiqueta da conversa — o que a linha do tempo mostra (RF1).

    "de Pós-venda para Reclamação" + o porquê. `por_user_id` None = sistema
    (o motor); preenchido = troca à mão (`por_nome` = quem trocou).
    """

    id: UUID
    de: str | None = None
    para: str
    # Os rótulos da tela ("Pós-venda", "Ag. cancelamento"), para quem só mostra.
    de_rotulo: str | None = None
    para_rotulo: str
    motivo: str | None = None
    por_user_id: UUID | None = None
    por_nome: str | None = None
    em: datetime | None = None


class ConversaDetalheOut(BaseModel):
    conversa: ConversaOut
    mensagens: list[MensagemOut]
    rascunho: RascunhoOut | None = None
    # O formato de `contexto.contexto_da_conversa` (pedido, logística,
    # chamados, devoluções) — livre aqui, quem fixa é o serviço.
    contexto: dict[str, Any] = Field(default_factory=dict)
    envio: EnvioOut
    # Retrato do pedido NA PLATAFORMA (`conversa.dados["pedido_mkt"]`, feito
    # por services/atendimento/enriquecer.py) — o painel "Pedido" do Duoke.
    # Livre aqui: quem fixa o formato é o enriquecimento (spec 2.3).
    pedido_mkt: dict[str, Any] | None = None
    # Cartão do anúncio da pergunta do ML (`conversa.dados["produto"]`).
    produto: dict[str, Any] | None = None
    # Sugestões da IA que não saíram pelo DaVinci, da mais velha para a mais
    # nova, cada uma com a resposta real ao lado (modo observação).
    sugestoes: list[SugestaoOut] = Field(default_factory=list)
    # Cartão "Cliente" do topo do painel da direita (parte 2, P5), feito por
    # `services/atendimento/cliente.py::cartao_cliente`: desde quando compra,
    # compras e total gasto, devoluções/cancelamentos, avaliações, perguntas
    # antes de comprar, `sinais` (recorrente, avaliou_mal, reclamacao_aberta,
    # ja_pediu_devolucao, primeira_compra) e a `linha_do_tempo`. Livre aqui
    # (quem fixa o formato é o serviço); {} = sem dado (ou o serviço falhou —
    # o cartão nunca esconde a conversa).
    cliente: dict[str, Any] = Field(default_factory=dict)
    # O botão "atualizar" do painel Pedido tem o que fazer? Leitura ligada,
    # plataforma com retrato (Shopee/ML), loja conectada e canal não
    # desligado — os mesmos portões do POST /pedido/atualizar. False = a tela
    # esconde o botão em vez de mostrar o 409.
    pedido_atualizavel: bool = False
    # A tela marca a conversa como LIDA ao abrir (POST /conversas/{id}/lida,
    # 14/10/2026)? Quem vê mexe na caixa, a loja está num modo em que o
    # DaVinci responde (nunca `observar`), o envio está ligado, a plataforma
    # tem "lida" (chat da Shopee e da TikTok, pós-venda do ML) e há não lidas
    # — as mesmas travas da rota (`services/atendimento/lida.py`). Sem ele, a
    # tela chama o POST /conversas/{id}/visto (15/10/2026: só o "visto no
    # DaVinci", em qualquer modo, sem ir à plataforma); o /lida grava o visto
    # também.
    marcar_lida: bool = False
    # Até onde esta tela mostra a conversa (15/10/2026, `lida.visto_ate`): a
    # chegada (`created_at`) da mensagem mais nova de `mensagens`. A tela
    # devolve no POST /visto ou /lida (`{"ate": ...}`) — o "visto no DaVinci"
    # fica nele, e a mensagem que chegou depois (a tela não mostrou) conta.
    visto_ate: datetime | None = None
    # As mudanças de etiqueta da conversa, da mais antiga para a mais nova
    # (`etiqueta.historico_da_conversa`) — a linha do tempo da etiqueta.
    etiqueta_historico: list[EtiquetaHistoricoOut] = Field(default_factory=list)


class PedidoAtualizarOut(BaseModel):
    """Resultado do botão "atualizar" do painel Pedido."""

    pedido_mkt: dict[str, Any] | None = None
    produto: dict[str, Any] | None = None
    # False = o retrato não mudou agora; o painel continua com o que já tinha.
    atualizado: bool = False
    # Por que não atualizou: `recente` (clique repetido dentro de 60 s — nem
    # foi à loja), `limite` (teto do minuto por loja ou por pessoa — nem foi
    # à loja), `sem_alteracao` (foi, e o enriquecimento não renovou: API sem
    # resposta útil ou nada a buscar), `falhou` (erro ao falar com a loja).
    motivo: str | None = None


class BlingDaCompraOut(BaseModel):
    """A linha do Bling de uma das outras compras do comprador (06/11/2026)."""

    numero: str
    situacao_id: str | None = None
    # O mesmo texto do painel do pedido (`situacao_bling.nome`).
    situacao: str | None = None
    link: str | None = None
    # Os SKUs dos itens (`bling_orders.item_codigo`): a busca da lista casa neles, na tela.
    skus: list[str] = Field(default_factory=list)


class LinkPlataformaOut(BaseModel):
    url: str
    rotulo: str


class OutraCompraOut(BaseModel):
    """Uma das outras compras do comprador, como está no índice e no espelho do Bling."""

    pedido: str
    status: str | None = None
    status_texto: str | None = None
    criado_em: datetime | None = None
    total: float | None = None
    itens_resumo: str | None = None
    bling: BlingDaCompraOut | None = None
    link_plataforma: LinkPlataformaOut | None = None


class OutrasComprasOut(BaseModel):
    """As outras compras do comprador na loja (só Shopee e TikTok), a mais nova primeiro."""

    itens: list[OutraCompraOut] = Field(default_factory=list)


class RetratosDasComprasIn(BaseModel):
    pedidos: list[str] = Field(default_factory=list, max_length=200)


class RetratosDasComprasOut(BaseModel):
    """{pedido: retrato}: o que não veio fica de fora e o cartão segue com o do índice."""

    retratos: dict[str, dict[str, Any]] = Field(default_factory=dict)


class CompraAtualizadaOut(BaseModel):
    """Resultado do "atualizar" do cartão de uma das outras compras."""

    retrato: dict[str, Any] | None = None
    item: OutraCompraOut | None = None
    atualizado: bool = False
    # Os mesmos do `PedidoAtualizarOut`: `recente`, `limite`, `sem_alteracao`, `falhou`.
    motivo: str | None = None


class ConversaUnicaOut(BaseModel):
    conversa: ConversaOut


class EtiquetaIn(BaseModel):
    """Troca à mão da etiqueta (POST /conversas/{id}/etiqueta).

    Vale até o próximo acontecimento automático; escolher a mesma etiqueta
    que o motor dá = voltar ao automático. `motivo` (opcional) vai para a
    linha do tempo, depois de "Trocada à mão".
    """

    etiqueta: str = Field(min_length=1, max_length=24)
    motivo: str | None = Field(default=None, max_length=200)


class EtiquetaTrocaOut(BaseModel):
    conversa: ConversaOut
    etiqueta_historico: list[EtiquetaHistoricoOut] = Field(default_factory=list)


class ResponderIn(BaseModel):
    # Sem `min_length`: texto vazio é recusa do VALIDADOR (`texto_invalido`,
    # com o motivo em português), não um 422 genérico do pydantic.
    texto: str = Field(max_length=10_000)
    rascunho_id: UUID | None = None
    # A última mensagem que a pessoa viu na tela. Se a loja respondeu depois
    # dela (outra pessoa, a IA, o Duoke), o envio volta 409 `conversa_mudou`
    # — duas pessoas na mesma conversa não mandam duas respostas. Vazio = não
    # confere (tela antiga).
    ultima_vista_id: UUID | None = None
    # "Vi que mudou, envie mesmo assim" (depois do `conversa_mudou`).
    confirmar: bool = False
    # E-mail (08/10/2026): "enviar mesmo assim" para o remetente "não
    # responder" (409 `remetente_nao_responde`) — separado do `confirmar`, que
    # é o da conversa que mudou; e qual e-mail responder (o id da Central; sem
    # ele, o mais novo que não é nosso).
    confirmar_nao_responde: bool = False
    mail_message_id: UUID | None = None
    # Reclamação do ML (28/10/2026): a quem vai — "comprador" ou "mediador".
    # Vazio = o primeiro que o ML libera agora. Fora da reclamação, ignorado.
    para: Literal["comprador", "mediador"] | None = None


class ResponderOut(BaseModel):
    mensagem: MensagemOut


class ConversaPatch(BaseModel):
    """Só os campos enviados mudam. `atribuido_a: null` desatribui.

    `integration_id` só vale para a conversa da Amazon que chegou SEM conta
    identificada (o e-mail não disse de qual das contas era): a pessoa
    escolhe a conta Amazon, e a conversa passa a poder ser respondida.

    `ate` (16/11/2026, opcional): o `visto_ate` do detalhe que a tela
    mostrava (a chegada da mensagem mais nova). No "Não precisa de resposta"
    e no "Fechar" de uma conversa do número, vira o corte `processado_ate`
    (nunca depois do relógio do banco); sem ele, a chegada da mensagem mais
    nova da conversa. No "Não precisa", chegou fala do comprador depois dele:
    409 `chegou_mensagem`, nada muda. A tela antiga não manda (e campo a mais
    é ignorado).
    """

    atribuido_a: UUID | None = None
    ia_pausada: bool | None = None
    situacao: Literal["aberta", "fechada"] | None = None
    sem_resposta_necessaria: bool | None = None
    integration_id: UUID | None = None
    ate: datetime | None = None


class CopiaAmazonIn(BaseModel):
    """A pessoa conferiu no Seller Central a cópia que empatou: foi (ou não) a
    resposta DESTA conversa (POST /conversas/{id}/amazon-copia)."""

    message_id: str = Field(min_length=1, max_length=255)
    foi_esta: bool


class ConferirIn(BaseModel):
    """A pessoa conferiu na plataforma a resposta em `revisar`: saiu ou não saiu."""

    saiu: bool


class ConferirOut(BaseModel):
    mensagem: MensagemOut
    conversa: ConversaOut


class RascunhoUnicoOut(BaseModel):
    rascunho: RascunhoOut | None = None
    # Só no POST /conversas/{id}/rascunho sem sugestão: por que não veio
    # (sem_chave, provedor_falhou, conversa_fechada, conversa_bloqueada,
    # ia_pausada, sem_mensagem_do_cliente). A tela traduz o código. Exceção:
    # o limite do provedor vem como FRASE (`ia.MOTIVO_LIMITE_PROVEDOR`, "limite
    # do provedor (tente de novo em 1 min)"), e a conta sem crédito também
    # (`ia.motivo_sem_credito`: "A IA está sem crédito no provedor (OpenAI) —
    # adicione créditos ou troque a chave") — a tela mostra como veio o motivo
    # que não conhece. O canal com o agente (20/10/2026) também manda FRASE:
    # o prazo da tela estourado ("a IA não terminou, tente de novo") e o teto
    # de gasto do agente atingido no meio.
    motivo: str | None = None


# ── Avaliação da sugestão ─────────────────────────────────────────────────


class DescartarIn(BaseModel):
    """Por que a sugestão não serve — é o material da revisão do manual."""

    motivo: str = Field(min_length=1, max_length=2000)

    _limpa = field_validator("motivo", mode="before")(_texto_opcional)


class AvaliacaoIn(BaseModel):
    nota: Literal["ok", "erro"]
    correcao: str | None = Field(default=None, max_length=4000)

    _limpa = field_validator("correcao", mode="before")(_texto_opcional)


class AvaliacaoOut(BaseModel):
    id: UUID
    rascunho_id: UUID
    acao: str
    texto_final: str | None = None
    similaridade: float | None = None
    motivo: str | None = None
    nota: str | None = None
    correcao: str | None = None
    # Ver AvaliacaoResumoOut.de_outra_pessoa.
    de_outra_pessoa: bool = False


class AvaliacaoUnicaOut(BaseModel):
    avaliacao: AvaliacaoOut


# ── Canal ─────────────────────────────────────────────────────────────────


class CanalOut(BaseModel):
    id: UUID
    # None = loja do robô do Mac mini (Temu/AliExpress: sem integração).
    integration_id: UUID | None = None
    # O perfil do AdsPower que o robô mantém aberto nessa loja.
    robo_perfil_id: str | None = None
    # Canal EXTERNO (0362): "site:charlots", "rede:instagram:<ig_user_id>"…
    # e a conta do cadastro Redes Sociais (só nas redes).
    externo_ref: str | None = None
    rede_social_id: UUID | None = None
    plataforma: str
    canal: str
    # Nome da LOJA (apelido da loja ligada à integração, sem o prefixo da
    # plataforma: "Shopee Marquezini" → "Marquezini", como no Duoke); sem
    # loja ligada, o nome da integração (`lojas.nome_da_loja`).
    conta: str | None = None
    # O nome da integração, para quem configura distinguir as conexões.
    integracao: str | None = None
    modo: str
    status: str
    nao_lidas_plataforma: int | None = None
    ultimo_ok_em: datetime | None = None
    ultimo_erro_em: datetime | None = None
    ultimo_erro: str | None = None
    auto_categorias: list[str] = Field(default_factory=list)
    sla_horas: int
    limite_caracteres: int
    # O AGENTE (Claude) responde neste canal no lugar da IA de hoje (o botão
    # "Agente (Claude)", só admin — 20/10/2026). Só vale com a chave Claude no
    # servidor (`agente_config.agente_ligado`).
    agente: bool = False
    # Os assuntos de ORIENTAÇÃO (`constantes.ASSUNTOS_ORIENTACAO`) que o
    # rascunho do agente pode mandar sozinho neste canal (no Automático).
    auto_orientacao: list[str] = Field(default_factory=list)
    # Os OUTROS assuntos (de `auto_categorias`) em que o rascunho do agente
    # pode sair sozinho (decisão 8: o dono marca depois do eval).
    auto_agente: list[str] = Field(default_factory=list)
    # O botão do agente aparece neste canal: há chave Claude no servidor
    # (`agente_config.chave_do_agente`; a chave nunca sai daqui) e a
    # plataforma é uma das do agente (Shopee, ML, TikTok, Amazon).
    agente_disponivel: bool = False
    # Comentários do Instagram (28/10/2026): a resposta automática, em
    # público, de quem pede a continuação do Reels em série — desde quando
    # está ligada (None = desligada) e se a caixa pode ter (só admin liga).
    auto_continuacao_desde: datetime | None = None
    auto_continuacao_disponivel: bool = False


class CanalPatch(BaseModel):
    modo: str | None = None
    auto_categorias: list[str] | None = None
    # O botão "Agente (Claude)" e os assuntos de orientação que saem sozinhos
    # (20/10/2026): só admin; quem confere a lista é o router.
    agente: bool | None = None
    auto_orientacao: list[str] | None = None
    auto_agente: list[str] | None = None
    # A resposta automática da continuação (só comentário do Instagram, só admin).
    auto_continuacao: bool | None = None

    @field_validator("modo")
    @classmethod
    def _modo_valido(cls, v: str | None) -> str | None:
        if v is not None and v not in MODOS:
            raise ValueError(f"modo desconhecido: {v}")
        return v

    @field_validator("auto_orientacao", "auto_agente")
    @classmethod
    def _orientacao_valida(cls, v: list[str] | None) -> list[str] | None:
        """Só o formato e sem repetição; se o assunto é de orientação (e se o
        canal tem o agente) quem confere é o router."""
        if v is None:
            return None
        invalidas = [c for c in v if not _FORMATO_CATEGORIA.match(c)]
        if invalidas:
            raise ValueError(f"assunto inválido: {', '.join(c[:40] for c in invalidas)}")
        return list(dict.fromkeys(v))

    @field_validator("auto_categorias")
    @classmethod
    def _categorias_validas(cls, v: list[str] | None) -> list[str] | None:
        """Só o formato e sem repetição. Se o assunto EXISTE quem confere é o
        router, contra o manual base (`manual.categorias_ativas`, que cai em
        `constantes.CATEGORIAS` com a tabela vazia) — e é lá também que a
        lista ganha a ordem do manual (o JSONB compara igual entre edições)."""
        if v is None:
            return None
        invalidas = [c for c in v if not _FORMATO_CATEGORIA.match(c)]
        if invalidas:
            raise ValueError(f"categoria inválida: {', '.join(c[:40] for c in invalidas)}")
        return list(dict.fromkeys(v))


# ── Manual (regras) e respostas prontas (modelos) ─────────────────────────


class RegraIn(BaseModel):
    """QUANDO acontecer isto → FAÇA aquilo. Plataforma/canal vazios = todas.

    `categoria` só tem efeito no tipo `categoria` (vazia = geral): nos tipos
    `seguranca` e `estilo` a regra vale para toda mensagem, e o router a
    grava sem categoria.
    """

    quando: str = Field(min_length=1, max_length=2000)
    faca: str = Field(min_length=1, max_length=4000)
    plataforma: str | None = None
    canal: str | None = None
    ativa: bool = True
    tipo: str = TIPO_REGRA_CATEGORIA
    categoria: str | None = None
    # Menor = mais importante (vem antes no prompt, dentro do mesmo tipo).
    prioridade: int = Field(default=PRIORIDADE_REGRA_PADRAO, ge=0, le=10_000)

    _limpa = field_validator("quando", "faca", mode="before")(_texto_opcional)
    _plat = field_validator("plataforma", mode="before")(_plataforma)
    _can = field_validator("canal", mode="before")(_canal)
    _cat = field_validator("categoria", mode="before")(_categoria)

    @field_validator("tipo", mode="before")
    @classmethod
    def _tipo_valido(cls, v: str | None) -> str:
        # `null`/vazio = o padrão (tela antiga, que não manda o tipo).
        return _tipo_regra(v) if v not in (None, "") else TIPO_REGRA_CATEGORIA


class RegraPatch(BaseModel):
    quando: str | None = Field(default=None, min_length=1, max_length=2000)
    faca: str | None = Field(default=None, min_length=1, max_length=4000)
    # `null` explícito = passa a valer para todas.
    plataforma: str | None = None
    canal: str | None = None
    ativa: bool | None = None
    tipo: str | None = None
    # `null` explícito = passa a ser geral (qualquer assunto).
    categoria: str | None = None
    prioridade: int | None = Field(default=None, ge=0, le=10_000)

    _limpa = field_validator("quando", "faca", mode="before")(_texto_opcional)
    _plat = field_validator("plataforma", mode="before")(_plataforma)
    _can = field_validator("canal", mode="before")(_canal)
    _cat = field_validator("categoria", mode="before")(_categoria)
    _tip = field_validator("tipo", mode="before")(_tipo_regra)


class RegraOut(BaseModel):
    id: UUID
    quando: str
    faca: str
    plataforma: str | None = None
    canal: str | None = None
    ativa: bool
    tipo: str = TIPO_REGRA_CATEGORIA
    categoria: str | None = None
    prioridade: int = PRIORIDADE_REGRA_PADRAO
    updated_at: datetime | None = None
    # Quem mexeu por último (o nome de `atualizado_por`; a tela do Manual do agente mostra
    # "editada por Fulano em 12/11"). None = regra sem autor (o importador do manual base).
    atualizado_por_nome: str | None = None
    # As regras ATIVAS com que esta bate (mesmo assunto, plataforma e canal)
    # — a tela pinta de vermelho (GET /regras e a resposta do PATCH). Vêm de
    # antes da trava (manual importado, regra criada antes da parte 2): a
    # API não deixa nascer conflito novo, mas não apaga o que já existe.
    em_conflito: bool = False
    conflita_com: list[UUID] = Field(default_factory=list)


class ListaRegrasOut(BaseModel):
    """GET /regras: as regras e os conflitos que já existem entre elas.

    `conflitos` é o que `manual.conflitos_existentes` devolve (quem fixa o
    formato é o serviço); cada regra também traz `conflita_com` já resolvido.
    """

    regras: list[RegraOut]
    conflitos: list[dict[str, Any]] = Field(default_factory=list)


class CategoriaOut(BaseModel):
    """Um assunto da taxonomia oficial (tabela `atendimento_categorias`).

    Tabela vazia (manual base ainda não importado) = `constantes.CATEGORIAS`
    (nome e descrição de `constantes.CATEGORIAS_INFO`). `extra="ignore"`: o
    serviço pode mandar mais campos sem quebrar a tela.
    """

    model_config = ConfigDict(extra="ignore")

    id: str
    nome: str | None = None
    descricao: str | None = None
    exemplos: list[Any] = Field(default_factory=list)
    # Assunto em que a IA pode sugerir, mas quem envia é sempre pessoa.
    so_humano: bool = False
    # Lacunas que o código preenche nesse assunto ({rastreio}, {nf_numero}...).
    lacunas: list[Any] = Field(default_factory=list)
    ordem: int | None = None


class ModeloIn(BaseModel):
    titulo: str = Field(min_length=1, max_length=200)
    texto: str = Field(min_length=1, max_length=4000)
    plataforma: str | None = None
    canal: str | None = None
    # Assunto da resposta pronta (manual base, P7); vazio = qualquer assunto.
    # Se EXISTE no manual, quem confere é o router (422 categoria_invalida).
    categoria: str | None = None
    ativo: bool = True
    ordem: int = 0
    # A equipe (101/102/103) ou vazio = para todos (03/11/2026). Só quem mexe
    # na caixa escolhe; a de quem é de equipe nasce com a equipe dele (router).
    equipe: int | None = None

    _limpa = field_validator("titulo", "texto", mode="before")(_texto_opcional)
    _plat = field_validator("plataforma", mode="before")(_plataforma)
    _can = field_validator("canal", mode="before")(_canal)
    _cat = field_validator("categoria", mode="before")(_categoria)


class ModeloPatch(BaseModel):
    titulo: str | None = Field(default=None, min_length=1, max_length=200)
    texto: str | None = Field(default=None, min_length=1, max_length=4000)
    plataforma: str | None = None
    canal: str | None = None
    # `null` explícito = passa a valer para qualquer assunto.
    categoria: str | None = None
    ativo: bool | None = None
    ordem: int | None = None
    # `null` explícito = passa a valer para todos (só quem mexe na caixa).
    equipe: int | None = None

    _limpa = field_validator("titulo", "texto", mode="before")(_texto_opcional)
    _plat = field_validator("plataforma", mode="before")(_plataforma)
    _can = field_validator("canal", mode="before")(_canal)
    _cat = field_validator("categoria", mode="before")(_categoria)


class ModeloOut(BaseModel):
    id: UUID
    titulo: str
    texto: str
    plataforma: str | None = None
    canal: str | None = None
    categoria: str | None = None
    ativo: bool
    ordem: int
    # NULL = para todos; senão a equipe dona e o nome dela ("Londres").
    equipe: int | None = None
    equipe_nome: str | None = None
    # Quem pediu a lista pode editar/apagar esta? (a própria equipe ou admin;
    # a "para todos" só o admin).
    pode_editar: bool = False
    # Cada equipe desativa a "para todos" só para ela (05/11/2026). `ativo` acima é o
    # do admin, que vale para todos. `desativada_na_equipe` = para quem pediu;
    # `desativada_equipes` = os nomes (o admin vê todas; os outros, só a dele).
    desativada_na_equipe: bool = False
    desativada_equipes: list[str] = Field(default_factory=list)
    pode_desativar: bool = False


class ModeloNaEquipeIn(BaseModel):
    ativo: bool


class EquipeModelo(BaseModel):
    numero: int
    nome: str


class ModelosEquipesOut(BaseModel):
    """As equipes do formulário e do filtro da aba Respostas prontas.

    `todas` = quem mexe na caixa (escolhe a equipe ou "para todos" e mexe em
    qualquer uma); `minhas` = as equipes de quem pediu (a resposta nova dele
    nasce com elas). Ninguém nas duas = só lê."""

    equipes: list[EquipeModelo]
    minhas: list[int]
    todas: bool


# ── Fatos da loja do agente (aprovação na aba do Manual, 20/10/2026) ──────


class FatoOut(BaseModel):
    """Um fato de `atendimento_fatos` para a lista de aprovação (spec 5.2).

    `estado`: `candidato` (espera o dono), `ativo` (o agente usa) ou
    `reprovado` (alguém decidiu que não — fica guardado, com quem e quando,
    para a mesma correção não voltar como candidata).
    """

    id: int
    chave: str | None = None
    escopo: str
    plataforma: str | None = None
    integration_id: UUID | None = None
    # O nome da LOJA do escopo `loja`/`anuncio` (como na Caixa).
    loja: str | None = None
    item_id: str | None = None
    product_id: UUID | None = None
    # O nome do produto do escopo `produto` (o cadastro do DaVinci).
    produto: str | None = None
    sku: str | None = None
    marca: str | None = None
    # O assunto em que o fato vale (None = qualquer assunto).
    assunto: str | None = None
    texto: str
    fonte: str
    referencia: str | None = None
    # A conversa de onde a correção saiu (fonte `correcao`): a tela abre.
    conversa_id: UUID | None = None
    ativo: bool
    estado: Literal["candidato", "ativo", "reprovado"]
    # Ativo com `valido_ate` no passado: não vale mais.
    vencido: bool = False
    aprovado_por: str | None = None
    aprovado_em: datetime | None = None
    valido_ate: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ListaFatosOut(BaseModel):
    fatos: list[FatoOut]
    # Quantos há em cada estado (com os outros filtros): os números das abas.
    contagem: dict[str, int] = Field(default_factory=dict)


class FatoAprovarIn(BaseModel):
    """Aprovar um fato — com o texto corrigido antes, se vier."""

    texto: str | None = Field(default=None, min_length=1, max_length=2000)

    _limpa = field_validator("texto", mode="before")(_texto_opcional)


# O "Novo fato" (21/10/2026): o que cada escopo EXIGE e o que ele ainda aceita
# como recorte (`agente.fatos_loja._recorte`: plataforma e loja preenchidas
# recortam em qualquer escopo — o fato da marca só da Shopee não vale no ML).
# O CHECK `ck_atendimento_fatos_escopo_preenchido` é a mesma regra no banco.
_ROTULO_CAMPO_FATO = {
    "plataforma": "plataforma",
    "marca": "marca",
    "integration_id": "loja",
    "item_id": "anúncio",
}
_ROTULO_ESCOPO_NOVO = {
    "global": "todas as lojas",
    "plataforma": "uma plataforma",
    "marca": "uma marca",
    "loja": "uma loja",
    "anuncio": "um anúncio",
}
_CAMPOS_DO_ESCOPO_NOVO: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "global": (frozenset(), frozenset()),
    "plataforma": (frozenset({"plataforma"}), frozenset({"plataforma"})),
    "marca": (frozenset({"marca"}), frozenset({"marca", "plataforma"})),
    "loja": (frozenset({"integration_id"}), frozenset({"integration_id", "plataforma"})),
    "anuncio": (
        frozenset({"plataforma", "item_id"}),
        frozenset({"plataforma", "item_id", "integration_id"}),
    ),
}


class FatoNovoIn(BaseModel):
    """Um fato novo escrito pelo ADMIN na aba do Manual (21/10/2026).

    Nasce aprovado por quem criou (fonte `dono`); com `ativo=false`, nasce
    candidato, para aprovar depois. `assunto` vazio = qualquer assunto; se ele
    EXISTE no manual quem confere é o router (422 `categoria_invalida`), como
    na regra. Cada escopo exige o seu campo (`plataforma`, `marca`, a loja ou
    o anúncio) e recusa o que não é dele.
    """

    texto: str = Field(min_length=10, max_length=1000)
    assunto: str | None = None
    escopo: Literal["global", "plataforma", "marca", "loja", "anuncio"] = "global"
    plataforma: str | None = None
    marca: str | None = None
    integration_id: UUID | None = None
    item_id: str | None = Field(default=None, max_length=64)
    ativo: bool = True

    _limpa = field_validator("texto", "item_id", mode="before")(_texto_opcional)
    _plat = field_validator("plataforma", mode="before")(_plataforma)
    _cat = field_validator("assunto", mode="before")(_categoria)

    @field_validator("marca", mode="before")
    @classmethod
    def _marca_valida(cls, v: str | None) -> str | None:
        """As marcas dos sites (`constantes.SITES`: "charlots", "uranyx")."""
        m = str(v or "").strip().lower()
        if not m:
            return None
        if m not in SITES:
            raise ValueError(f"marca desconhecida: {m[:40]}")
        return m

    @model_validator(mode="after")
    def _escopo_preenchido(self) -> FatoNovoIn:
        exige, aceita = _CAMPOS_DO_ESCOPO_NOVO[self.escopo]
        onde = _ROTULO_ESCOPO_NOVO[self.escopo]
        faltam = [c for c in sorted(exige) if getattr(self, c) is None]
        if faltam:
            nomes = ", ".join(_ROTULO_CAMPO_FATO[c] for c in faltam)
            raise ValueError(f"o fato que vale para {onde} precisa de: {nomes}")
        sobram = [c for c in _ROTULO_CAMPO_FATO if c not in aceita and getattr(self, c) is not None]
        if sobram:
            nomes = ", ".join(_ROTULO_CAMPO_FATO[c] for c in sobram)
            raise ValueError(f"o fato que vale para {onde} não usa: {nomes}")
        return self


# ── Resumo, sincronização e métricas ──────────────────────────────────────


class PlataformaResumoOut(BaseModel):
    plataforma: str
    # O "Falta responder" da Caixa (`pendente.falta_responder_na_caixa`): o
    # número da aba "Falta responder" — conversas de chat (14/10/2026: sem a
    # avaliação, a reclamação, o carrinho e os comentários) e, desde
    # 03/11/2026, a reclamação do ML que está na bolinha.
    aguardando: int
    vencendo: int
    vencidas: int
    # O número do DUOKE — o "não lida" do Duoke (15/10/2026,
    # `pendente.nao_lidas_duoke`; o nome do campo ficou): nas conversas de
    # chat esperando resposta com o comprador nas últimas 24 h, as mensagens
    # dele depois da última resposta de PESSOA da loja ou da última vez que
    # alguém abriu a conversa no DaVinci (`visto_em`); o Direct, 1 por
    # conversa esperando na janela de 24 h da Meta — o menu de plataformas, a
    # barra de lojas e a aba Caixa.
    nao_lidas_duoke: int = 0
    # Conversas com resposta nossa em `revisar` (ver `envio_a_conferir`).
    a_conferir: int = 0
    # Soma das não lidas das lojas da plataforma (o número da plataforma).
    nao_lidas: int = 0
    # Conversas NÃO fechadas por etiqueta (`constantes.ETIQUETAS`) — os
    # números do menu Filtrar. A ainda não calculada conta pela regra de
    # pré/pós-venda (a mesma do filtro).
    etiquetas: dict[str, int] = Field(default_factory=dict)
    # (13/10/2026: o "E-mail sem vínculo" e os chamados dos sites saíram
    # daqui com o e-mail — os números deles: GET /api/atendimento/email/contagens.)
    # Na Caixa Humano (09/10/2026): falta responder e a IA não pode.
    humano: int = 0
    # Chats de AFILIADO da Shopee NÃO fechados (29/10/2026, o dono: "afiliados
    # não tá dando pra ver no comunicador e no duoke dá") — o número do filtro
    # "Afiliados" do menu Filtrar (`filtro=afiliado`).
    afiliados: int = 0
    # A oferta do brinde sem pagamento (06/11/2026): `filtro=aguardando_pagamento`.
    aguardando_pagamento: int = 0
    # "Precisa de ação" (13/11/2026): o número do filtro `filtro=acao` (`precisa_acao.py`).
    precisa_acao: int = 0


class LojaResumoOut(BaseModel):
    """Uma linha da barra de lojas (como a do Duoke): toda loja conectada, até com zero."""

    integration_id: UUID | None = None
    # Loja do robô do Mac mini (Temu/AliExpress, sem integração): o id do
    # canal dela, que filtra a lista (`/conversas?canal_id=`).
    canal_id: UUID | None = None
    # Site (02/10/2026): a origem externa da linha ("site:charlots"), que
    # filtra a lista (`/conversas?externo_ref=`) — todas as caixas do site.
    externo_ref: str | None = None
    # Conta de rede social (Instagram/Facebook, 02/10/2026): a linha junta o
    # Direct e os comentários da MESMA conta e filtra a lista
    # (`/conversas?rede_social_id=`).
    rede_social_id: UUID | None = None
    # Quantas das `aguardando` são do Direct (o resto, comentários) — title.
    direct_aguardando: int = 0
    # Quantas conversas de Direct a conta tem (qualquer situação): a tela
    # deixa a linha ACESA quando a conta tem Direct, mesmo com a caixa de
    # comentários sem permissão (o Direct é outra leitura e continua).
    direct_total: int = 0
    plataforma: str
    # Nome da LOJA ("Marquezini", não "Shopee Marquezini" nem o apelido da
    # integração) — o mesmo que o Duoke mostra (`lojas.nome_da_loja`).
    conta: str | None = None
    # O nome da integração, para o `title` (quem tem duas conexões na mesma loja).
    integracao: str | None = None
    # Soma de `conversa.nao_lidas` — o número que a PLATAFORMA dá (o mesmo
    # do Duoke). O DaVinci só marca como lido quando a pessoa que mexe ABRE a
    # conversa de uma loja em que ele responde (14/10/2026, `atendimento/lida.py`).
    nao_lidas: int = 0
    # O "Falta responder" da loja (ver PlataformaResumoOut).
    aguardando: int
    vencidas: int
    # O número do Duoke da loja — a bolinha da barra (ver PlataformaResumoOut).
    nao_lidas_duoke: int = 0
    # O pior estado entre os canais da loja (parado > sessao_caiu >
    # sem_escopo > erro > desligado > novo > ok): a loja que não está sendo
    # lida aparece apagada na barra. `parado` = o robô do Mac mini sem sinal
    # (Temu/AliExpress). None = conversas sem canal (loja desconectada,
    # Amazon sem conta).
    status_canal: str | None = None
    # O porquê, para o `title` da barra (texto de operação, sem dado pessoal).
    status_motivo: str | None = None
    # Conversas NÃO fechadas da loja por etiqueta (ver PlataformaResumoOut).
    etiquetas: dict[str, int] = Field(default_factory=dict)
    # Chats de afiliado não fechados da loja (ver PlataformaResumoOut).
    afiliados: int = 0
    # A oferta do brinde sem pagamento (06/11/2026): `filtro=aguardando_pagamento`.
    aguardando_pagamento: int = 0
    # "Precisa de ação" da loja (ver PlataformaResumoOut).
    precisa_acao: int = 0
    # Na Caixa Humano (ver PlataformaResumoOut).
    humano: int = 0
    # M-855 (S): a conta do Cadastros › Contas desta loja (integration_id; senão plataforma + nome
    # loja ou da integração). None = "Sem conta" (marketplace) ou origem externa (site/rede/zap).
    store_info_id: UUID | None = None


class ContaAtendimentoOut(BaseModel):
    """M-855 (S): uma conta do Cadastros › Contas (ativa ou arquivada), mesmo sem conversa."""

    id: UUID
    account_name: str | None = None
    plataforma: str
    sales_team: int | None = None
    # M-926: o Nome da equipe em Cadastros › Venda › Equipe (None: sem equipe ou fora do cadastro).
    equipe_nome: str | None = None
    arquivada: bool = False
    nao_lidas_duoke: int = 0


class RedeAtendimentoOut(BaseModel):
    """M-855 (S): uma rede de uma marca com a flag Atendimento das redes."""

    marca_id: UUID
    marca: str
    rede: str
    rede_nome: str
    simbolo: str | None = None
    # A conta da rede que filtra a lista (a lida; sem nenhuma lida, a primeira).
    rede_social_id: UUID | None = None
    rede_social_ids: list[UUID] = Field(default_factory=list)
    ligado: bool = False
    nao_lidas_duoke: int = 0


class SiteAtendimentoOut(BaseModel):
    """M-855 (S): um e-mail da lista das marcas com a flag Atendimento dos sites."""

    email: str
    marca_id: UUID
    marca: str
    caixa: str | None = None
    ligado: bool = False
    externo_ref: str | None = None
    nao_lidas_duoke: int = 0


class ZapAtendimentoOut(BaseModel):
    """M-855 (S): um dos telefones do Zap (os 36 do Celular)."""

    id: UUID | None = None
    telefone: str
    final: str
    nome: str | None = None
    simbolo: str | None = None
    marca_logo_url: str | None = None
    marca_logo_fundo: str | None = None
    ligado: bool = False
    canal_id: UUID | None = None
    # A origem que filtra a lista ("zap:<phone_number_id>"), como a linha da barra de hoje.
    externo_ref: str | None = None
    nao_lidas_duoke: int = 0


class FlagsOut(BaseModel):
    leitura_ativa: bool
    envio_ativo: bool
    ia_ativa: bool
    auto_ativo: bool
    simulador: bool
    # Plataformas que ESCAPAM do simulador (`atendimento_simulador_exceto`,
    # normalizado como no envio): o que se responde nelas CHEGA ao comprador.
    # Vazio sem o simulador.
    simulador_exceto: list[str] = Field(default_factory=list)
    # O aviso de prazo no sino (M-20, 23/11/2026; era `alerta_telegram`).
    alerta_prazos: bool
    # A triagem da Caixa Humano está rodando (`atendimento_humano_ativa` E a
    # leitura). Desligada, a Caixa Humano só mostra as de IA pausada.
    humano_ativa: bool = False
    # Os modos de loja que a Caixa Humano mostra (14/10/2026: só `auto`, a
    # decisão do dono — `humano.modos_da_caixa`); None = toda loja ("todos").
    humano_modos: list[str] | None = None
    # Há chave Claude no servidor (`agente_config.chave_do_agente`, 20/10/2026):
    # o botão "Agente (Claude)" dos canais aparece. Só o sim/não — a chave
    # nunca sai do servidor.
    agente_disponivel: bool = False
    # O servidor transcreve o áudio do microfone da conversa (M-891, 14/12/2026):
    # há modelo e chave (`transcricao.disponivel`). Só o sim/não; falso, a tela
    # usa o reconhecimento de voz do navegador, onde houver.
    transcricao_disponivel: bool = False
    # Zap (WhatsApp Cloud API, 19/10/2026 — docs/zap/desenho.md §8.1): as
    # chaves EFETIVAS. `zap_leitura_ativa` = `atendimento_leitura_ativa` E
    # `atendimento_zap_leitura_ativa` (o worker processa o que o webhook
    # guardou); `zap_envio_ativo` = o freio único (`atendimento_envio_ativo`) E
    # `atendimento_zap_envio_ativo` — o botão de cada número e o modo do canal
    # ainda valem por cima (Onda 2). As duas nascem False.
    zap_leitura_ativa: bool = False
    zap_envio_ativo: bool = False


class LeituraParadaOut(BaseModel):
    """Uma linha da faixa "lojas sem ler" da Caixa (05/10/2026) — o retrato de
    agora de `services/vigia_leitura_atendimento.leitura_parada`."""

    # `loja:<integration_id>` | `canal:<id>` | `rodada:<nome>` | `geral:lojas` | `geral:robo`
    chave: str
    # `loja` (inclui a do robô, o site e a conta de rede), `geral` (a leitura
    # inteira parada) ou `rodada` (reclamações/avaliações).
    tipo: str
    # O código da plataforma; "interno" na geral e nas rodadas.
    plataforma: str
    loja: str
    # Curto, para a faixa ("sem permissão", "sessão caiu no AdsPower"…).
    motivo: str
    # O que fazer (o title da faixa).
    acao: str
    # A última leitura boa; sem nenhuma (`nunca_leu`), desde quando deveria
    # estar lendo.
    desde: datetime | None = None
    nunca_leu: bool = False
    minutos: int
    limite_min: int
    integration_id: UUID | None = None
    canal_id: UUID | None = None
    # As caixas paradas, quando a loja tem mais de uma (ML, Magalu).
    caixas: list[str] = Field(default_factory=list)
    # O erro de operação da caixa (código/HTTP), quando há.
    detalhe: str | None = None


class ResumoOut(BaseModel):
    plataformas: list[PlataformaResumoOut]
    # Total do filtro "A conferir" (todas as plataformas).
    a_conferir: int = 0
    # Conversas NÃO fechadas por etiqueta, somando as plataformas.
    etiquetas: dict[str, int] = Field(default_factory=dict)
    # A Caixa Humano somando as plataformas (o número da aba).
    humano: int = 0
    # O número do Duoke somando as plataformas (o número da aba Caixa).
    nao_lidas_duoke: int = 0
    # Chats de afiliado não fechados, somando as plataformas (29/10/2026).
    afiliados: int = 0
    # A oferta do brinde sem pagamento (06/11/2026): `filtro=aguardando_pagamento`.
    aguardando_pagamento: int = 0
    # "Precisa de ação" (13/11/2026), somando as plataformas: `filtro=acao`.
    precisa_acao: int = 0
    lojas: list[LojaResumoOut]
    canais: list[CanalOut]
    flags: FlagsOut
    # Lojas/canais sem ler além do limite de cada leitura (05/10/2026): a
    # faixa vermelha da Caixa e a marca da aba "Lojas e modo". Vazio = tudo
    # lendo (ou nada a vigiar).
    leitura_parada: list[LeituraParadaOut] = Field(default_factory=list)
    # ---- M-855 (S, Prévia 152): a Caixa por origem. Só acrescenta (nada acima muda).
    contas: list[ContaAtendimentoOut] = Field(default_factory=list)
    nao_lidas_arquivadas: int = 0
    redes: list[RedeAtendimentoOut] = Field(default_factory=list)
    sites: list[SiteAtendimentoOut] = Field(default_factory=list)
    whatsapp: list[ZapAtendimentoOut] = Field(default_factory=list)


class SincronizarOut(BaseModel):
    enfileirado: bool
    # Por que não enfileirou: `recente` (clique repetido) ou `leitura_desligada`.
    motivo: str | None = None


class MetricaLojaOut(BaseModel):
    integration_id: UUID | None = None
    conta: str | None = None
    plataforma: str
    # Vezes que o cliente falou e passou a esperar (uma "vez" junta as
    # mensagens seguidas dele, até a loja responder).
    recebidas: int
    respondidas: int
    mediana_primeira_resposta_min: float | None = None
    p90_primeira_resposta_min: float | None = None
    # % respondidas dentro do prazo da plataforma, sobre as que já se
    # decidiram (respondidas + as sem resposta com prazo vencido).
    pct_no_prazo: float | None = None


class MetricaIaOut(BaseModel):
    rascunhos: int
    enviou_igual: int
    editou: int
    descartou: int
    escreveu_do_zero: int
    # 👍/👎 dados pela pessoa no período (inclusive no modo observação, em que
    # nada sai pelo DaVinci): é a nota do teste "IA × equipe".
    nota_ok: int = 0
    nota_erro: int = 0


class MetricasOut(BaseModel):
    dias: int
    lojas: list[MetricaLojaOut]
    ia: MetricaIaOut
