"""A porta de leitura dos gerentes do OpenBot: de quem é cada coisa, a máscara e as consultas.

Eduardo, 14/12/2026: porta de leitura dos gerentes do OpenBot. Cada gerente (um agente) lê o que é
das áreas dele: as ocorrências e os robôs da Ouvidoria, os trabalhos que falharam, os alertas do
sino e as Tarefas e o Resumo do Gerente. Só lê: nada aqui grava (nem o `sincronizar_catalogo` da
Ouvidoria, que a tela chama, porque ele escreve no banco). As rotas, com a senha de cada um, estão
em routers/gerente_agente.py; o cadastro das senhas, em routers/gerentes_openbot.py.

Três vocabulários de área viram um só, o do Gerente (models/pricing_tarefa.AREAS) mais `sistema`:

- a Ouvidoria tem as áreas DELA, e "contas" lá é a API das lojas, não o Financeiro › Contas: por
  isso o mapa é pela CHAVE do robô (`AREA_DO_ROBO`), nunca pela área do catálogo;
- o trabalho (background_jobs) não tem área: vai pelo tipo (`AREA_DO_JOB`);
- o alerta também não tem: vai pela tarefa, pela linha do Resumo ou pelo começo da `dedupe_key`
  (`AREA_DO_ALERTA`).

O que não tem dono cai em `sistema`, que só existe aqui: não há aba dela no Gerente, então as
Tarefas e o Resumo dela vêm vazios.

Quem lê é um programa de fora, então todo texto livre passa por `mascarar` e por um corte. Não é a
`dm_ia.mascarar`: aquela troca o pedido do ML (16 dígitos) por [CARTAO], número de 8 dígitos por
[CEP] e de 10 por [TELEFONE], e o gerente precisa do número do pedido inteiro.
"""

from __future__ import annotations

import asyncio
import re
import unicodedata
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import Text, and_, cast, func, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Alert,
    AlertaLeitura,
    AlertType,
    BackgroundJob,
    BackgroundJobStatus,
    BackgroundJobType,
    Integration,
    OuvidoriaOcorrencia,
    OuvidoriaRobo,
    OuvidoriaRodada,
    PricingTarefa,
    PricingTarefaResumo,
)
from app.models.alert import ESCOPO_ADM, ESCOPO_EQUIPE, ESCOPO_PESSOAL
from app.models.pricing_tarefa import (
    AREA_ATENDIMENTO,
    AREA_CHAMADOS,
    AREA_CONCILIACAO,
    AREA_CONTAS,
    AREA_ESTOQUE,
    AREA_JURIDICO,
    AREA_MARKETING,
    AREA_PEDIDOS,
    AREA_VENDAS,
    AREAS,
    COBRANCA_PLATAFORMA,
)
from app.services import alertas_cerca, gerente_robo, gerentes, ouvidoria, precos_tarefas

SP = ZoneInfo("America/Sao_Paulo")

# ------------------------------------------------------------------ as áreas

# Só da porta: a infraestrutura e o que não tem dono.
AREA_SISTEMA = "sistema"
AREAS_DA_PORTA: tuple[str, ...] = (*AREAS, AREA_SISTEMA)

# Robô da Ouvidoria (a chave de `ouvidoria.ROBOS`) → a área do Gerente. O robô sem entrada cai em
# `sistema`; tests/test_gerente_porta.py falha se um robô novo ficar fora daqui.
AREA_DO_ROBO: Mapping[str, str] = {
    "vigia_ingest_bling": AREA_PEDIDOS,
    "vigia_etiquetas": AREA_PEDIDOS,
    "vigia_nota_cheia": AREA_PEDIDOS,
    "vigia_correios": AREA_PEDIDOS,
    "vigia_robo_melhorenvio": AREA_PEDIDOS,
    "vigia_margem": AREA_PEDIDOS,
    "vigia_flex": AREA_ESTOQUE,
    "vigia_robo_leitura": AREA_CHAMADOS,
    "chamado_frete_ml": AREA_CHAMADOS,
    "vigia_conciliacao": AREA_CONCILIACAO,
    "vigia_marketing_comandos": AREA_MARKETING,
    "robo_juridico": AREA_JURIDICO,
    # A API das contas de marketplace e do Bling (a "contas" da Ouvidoria).
    "vigia_credenciais": AREA_SISTEMA,
    "denuncia_relatorio_threema": AREA_SISTEMA,
}

# Tipo do trabalho → a área. O tipo sem entrada cai em `sistema`.
AREA_DO_JOB: Mapping[str, str] = {
    BackgroundJobType.INGEST_BLING_ORDER: AREA_PEDIDOS,
    BackgroundJobType.EXPORT_NOTAS_FISCAIS: AREA_PEDIDOS,
    BackgroundJobType.PUSH_PRICES_BATCH: AREA_VENDAS,
    BackgroundJobType.SYNC_BLING_COSTS: AREA_VENDAS,
    BackgroundJobType.CONFERIR_PRECOS: AREA_VENDAS,
    BackgroundJobType.AUDIT: AREA_VENDAS,
    BackgroundJobType.IMPORT_LISTINGS: AREA_VENDAS,
    BackgroundJobType.REFRESH_BLING_STOCK: AREA_ESTOQUE,
    BackgroundJobType.SYNC_PRODUCT: AREA_ESTOQUE,
    BackgroundJobType.SYNC_ALL: AREA_ESTOQUE,
    BackgroundJobType.BACKFILL_ML_STOCK: AREA_ESTOQUE,
    BackgroundJobType.AUTO_LINK: AREA_ESTOQUE,
    BackgroundJobType.AUTO_IMPORT_LINK: AREA_ESTOQUE,
    BackgroundJobType.IMPORT_BLING_PRODUCTS: AREA_ESTOQUE,
}

PREFIXO_JOB = "sync_failure:job:"
PREFIXO_CEP = "nf_cep_loja:"
PREFIXO_DM = "dm_alerta_silencio:"
PREFIXO_THREEMA = "threema_ninguem:"
PREFIXO_MUDANCA = "mudanca:"

# O começo da `dedupe_key` do alerta → a área. Levantado em 14/12/2026 com grep de `emit_alert(` e
# `avisar_administradores(` em app/. Vale o primeiro que casa (o do trabalho vem antes do anúncio).
# Fora daqui ficam os que só existem como aviso PESSOAL, que a porta não mostra: estoque_entrada:,
# estoque_saida:, estoque_transferencia:, produto_troca_tag:, devolucao_situacao_manual:,
# devolucao_exclusao_*: e devolucao_refund_revisar:. A chave que não está aqui cai em `sistema`.
AREA_DO_ALERTA: tuple[tuple[str, str], ...] = (
    # --- vendas
    ("listing_banned:", AREA_VENDAS),  # sync_orchestrator: anúncio banido
    ("requires_review:", AREA_VENDAS),  # sync_orchestrator: anúncio em revisão
    # sync_failure:<vínculo> (sync_orchestrator): o envio de UM anúncio falhou de vez. O
    # sync_failure:job:<id> (worker.failed_jobs_alert_scan) sai antes, pela área do trabalho.
    ("sync_failure:", AREA_VENDAS),
    ("pricing_confirmacao:", AREA_VENDAS),  # pricing_confirmacao_amazon: preço não aplicado
    ("preco_lote:", AREA_VENDAS),  # pricing/batch: o relatório do envio de preços
    # --- estoque
    ("low_stock:", AREA_ESTOQUE),  # worker: estoque baixo
    ("m540_reserva", AREA_ESTOQUE),  # reserva_pedidos_alerta: m540_reserva: e m540_reserva_falta:
    ("estoque_venda_", AREA_ESTOQUE),  # saldo_lojas_erp: _envios_perdidos, _incompleta, _motores
    ("prioridade_regras_nao_lidas:", AREA_ESTOQUE),  # prioridade_regras_robo
    ("flex_sem_sp:", AREA_ESTOQUE),  # prioridade_estoque: pedido Flex sem peça no lote
    ("flex_tag_em_uso:", AREA_ESTOQUE),  # flex_tag_em_uso: a tag da conta
    # --- pedidos
    ("nf_parada:", AREA_PEDIDOS),  # nf_segurar_duimp_ncm: nota parada sem NCM ou DUIMP
    (PREFIXO_CEP, AREA_PEDIDOS),  # cep_loja: NF segurada por CEP (sem a mensagem, ver abaixo)
    ("nf_falta_duimp_ncm:", AREA_PEDIDOS),  # nf_falta_duimp_ncm: a regra não rodou / mínimo
    ("ml_agenda_", AREA_PEDIDOS),  # ml_agenda_envio: ml_agenda_mudou: e ml_agenda_sem_leitura:
    ("logistica_vigia:", AREA_PEDIDOS),  # worker: a leitura da Logística parou
    ("pedido_transicao_fora:", AREA_PEDIDOS),  # pedido_situacao_historico: troca fora do quadro
    # --- marketing
    ("mkt_", AREA_MARKETING),  # marketing: _credito_baixo, _acos_alto, _falhas, _agente_credito
    ("shopee_ads_cooldown:", AREA_MARKETING),  # marketing/shopee_sync: pausa dos Ads
    (alertas_cerca.PREFIXO_INSUMO, AREA_MARKETING),  # Cadastros › Marketing › Insumos
    ("rede_social_token:", AREA_MARKETING),  # Cadastros › Marketing › Marcas x redes sociais
    # --- contas
    (alertas_cerca.PREFIXO_VENCIMENTO, AREA_CONTAS),  # Financeiro › Contas › Pagar
    # --- atendimento
    ("zap:", AREA_ATENDIMENTO),  # atendimento/zap_saude: os números do WhatsApp
    (PREFIXO_DM, AREA_ATENDIMENTO),  # dm_alerta: avisos de DM silenciados na hora
    # --- sistema (sem dono entre as áreas; escritos para ficar claro que foram vistos)
    ("erro_conta:", AREA_SISTEMA),  # sync_orchestrator: conta sem acesso (como o vigia_credenciais)
    ("daily_sync:", AREA_SISTEMA),  # worker: sync diário concluído
    (PREFIXO_MUDANCA, AREA_SISTEMA),  # sistema_mudancas
    ("webhook_meta_sig_fail:", AREA_SISTEMA),  # worker
    ("webhook_bling_sig_fail:", AREA_SISTEMA),  # worker
    (PREFIXO_THREEMA, AREA_SISTEMA),  # threema_envios: ninguém recebe um aviso
)
# precos_tarefa_ninguem:, precos_tarefa_informativo:, precos_tarefa_cobranca: e precos_resumo: não
# estão na lista: a área vem da tarefa ou da linha do Resumo do payload (`area_do_alerta`).

# O tipo do alerta sem chave conhecida (os de antes das chaves de hoje).
AREA_DO_TIPO: Mapping[str, str] = {
    AlertType.LOW_STOCK: AREA_ESTOQUE,
    AlertType.LISTING_BANNED: AREA_VENDAS,
    AlertType.REQUIRES_REVIEW: AREA_VENDAS,
}
# O aviso do agente de atendimento (atendimento/agente/custo) sai sem chave e sem payload: só o
# título diz de quem é. O do envio sensível, a mesma coisa (atendimento/alertas_sensiveis).
TITULOS_DO_ATENDIMENTO = ("Agente de atendimento", "Atendimento")


def rotulo_da_area(area: str) -> str:
    regra = gerentes.REGRAS.get(area)
    return regra.nome if regra else "Sistema"


def areas_em_ordem(areas: Iterable[str]) -> list[str]:
    """As que existem, sem repetir, na ordem de `AREAS_DA_PORTA`."""
    pedidas = set(areas)
    return [a for a in AREAS_DA_PORTA if a in pedidas]


def areas_out(areas: Iterable[str]) -> list[dict[str, str]]:
    return [{"chave": a, "rotulo": rotulo_da_area(a)} for a in areas]


def area_do_robo(chave: str) -> str:
    return AREA_DO_ROBO.get(chave, AREA_SISTEMA)


def area_do_job(tipo: str | None) -> str:
    return AREA_DO_JOB.get(tipo or "", AREA_SISTEMA)


# ------------------------------------------------------------------ a máscara

OCULTO = "[oculto]"
_CORTE_ANTES = 20_000  # texto maior que isto nem entra na máscara (nada aqui chega perto)

_EMAIL = re.compile(r"(?<![\w.+%-])[\w.+%-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63})+")
_CPF = re.compile(r"(?<![\w.-])\d{3}\.?\d{3}\.?\d{3}-\d{2}(?![\w-])")
_CPF_LIMPO = re.compile(r"(?<![\w.-])\d{11}(?![\w-])")
# Com a barra; o alfanumérico (de julho/2026) tem o mesmo desenho.
_CNPJ = re.compile(
    r"(?<![\w.-])(?:\d{2}\.?\d{3}\.?\d{3}|[0-9A-Z]{2}\.[0-9A-Z]{3}\.[0-9A-Z]{3})"
    r"/[0-9A-Z]{4}-?\d{2}(?![\w-])"
)
_TELEFONES = (
    re.compile(r"(?<!\w)\+55[\s.-]?\(?\d{2}\)?[\s.-]?9?\d{4}[\s.-]?\d{4}(?!\d)"),
    re.compile(r"\(\d{2}\)\s?9?\d{4}[\s.-]?\d{4}(?![\w-])"),
    # Com hífen: com o DDD na frente, celular (9xxxx-xxxx) ou fixo (2 a 5; "2025-2026" são anos).
    re.compile(r"(?<![\w./-])\d{2}\s9?\d{4}-\d{4}(?![\w/-])"),
    re.compile(r"(?<![\w./-])9\d{4}-\d{4}(?![\w/-])"),
    re.compile(r"(?<![\w./-])(?!20\d\d-20\d\d)[2-5]\d{3}-\d{4}(?![\w/-])"),
)
# Depois da palavra vale até sem formato, mas só o que tem tamanho de telefone (8 a 13 dígitos):
# "celular 2000018123456789" é o pedido do ML de um celular, não um número.
_DEPOIS_DE_TELEFONE = re.compile(
    r"(?i)(?<![^\W\d_])(tel|telefones?|fones?|whats|whatsapp|celular)"
    r"(\.?\s*(?:n[ºo°]\.?\s*)?[:=]?\s*)(\+?\(?\d(?:[\s().-]{0,2}\d){7,12})(?![\d]|[.-]\d)"
)
# O que tem o mesmo tamanho e não é telefone: o NCM (8517.13.00, o do celular) e a data com hora.
_NCM_OU_DATA = re.compile(
    r"(?:\d{4}\.\d{2}\.\d{2}|\d{4}-\d{2}-\d{2}|\d{2}[.-]\d{2}[.-]\d{4})(?!\d)"
)
_CEP = re.compile(r"(?<![\w.-])(?:\d{5}|\d{2}\.\d{3})-\d{3}(?![\w-])")
# O erro do banco traz a linha inteira: os valores do INSERT (SQLAlchemy) e a linha recusada (PG).
_PARAMETROS = re.compile(r"\[parameters:.*", re.S)
_LINHA_RECUSADA = re.compile(r"Failing row contains \(.*?(?:\)\.(?=\s|$)|$)", re.S)
_VALOR_RECUSADO = re.compile(r"input_value=.*?(?=, input_type=|$)", re.S)  # pydantic
# Senha ou token num endereço ou num erro de API: não é dado de cliente, mas também não sai.
_SEGREDO = re.compile(
    r"(?i)(?<![^\W_])((?:access_|refresh_)?token|senha|password|secret|api_?key|authorization)"
    r"(\\*[\"']?\s*[:=]\s*\\*[\"']?(?:bearer\s+)?)(?=[^\s\"',;&]{0,300}\d)[^\s\"',;&\\]{8,}"
)

# "campo": "valor", campo=valor e campo: valor, com até duas palavras depois do campo
# ("Endereço de entrega: …", "Nome completo: …").
_CAMPO = re.compile(
    r"(?<![\wÀ-ÿ])(?P<chave>[^\W\d][\w.\-]{0,60})"
    r"(?P<resto>\s+(?:completo|social|d[aeo]s?\s+[^\W\d_]{3,15}))?"
    r"(?P<sep>\\*[\"']?\s*(?:=>|[:=])\s*)"
)
# Um código sozinho (o número do pedido, da NF): letras sem acento, números e hífen, com número.
_CODIGO = re.compile(r"#?(?=[A-Za-z-]*\d)[A-Za-z0-9-]+(?=[\s,;.)·|]|$)")
_ASPAS = re.compile(r"\\*[\"']")
_PARTES_DA_CHAVE = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")
_CAMPOS_PESSOAIS = frozenset(
    "nome sobrenome cliente comprador compradora buyer recipient receiver customer address"
    " logradouro rua bairro complemento telefone phone whatsapp email cpf cnpj documento cep zip"
    " zipcode reu autor autora".split()
)
_COMECOS_PESSOAIS = ("destinat", "endere")
# "nome da loja", "nome_produto": o nome não é de gente.
_NOME_DE_COISA = frozenset(
    "loja conta produto robo sku plataforma arquivo marca anuncio empresa".split()
)
_CAMPOS_DE_ENDERECO = frozenset("address logradouro rua".split())
_SEM_VALOR = frozenset(("", "-", "—", "null", "none", "nan", "true", "false", "vazio", "n/a"))
_FIM_DO_VALOR = re.compile(r"[,;·|\n\r)}\]&\"]|\s—\s|(?<=[^\W\d_]{3})\.(?=\s)")
# O endereço tem vírgula e ponto dentro: só acaba em outro separador ou num campo novo.
_FIM_DO_ENDERECO = re.compile(
    r"[;·|\n\r}\]&\"]|\s—\s|,(?=\s*\\*[\"']?[^\W\d][\w.\-]{1,30}\\*[\"']?\s*[:=])"
)


def _sem_acento(texto: str) -> str:
    base = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in base if not unicodedata.combining(c))


def _palavras(chave: str) -> set[str]:
    """ "buyer_name", "shippingAddress", "Endereço" → as palavras, minúsculas e sem acento."""
    limpa = _sem_acento(chave).replace("e-mail", "email").replace("E-mail", "email")
    return {p.lower() for p in _PARTES_DA_CHAVE.findall(limpa)}


def campo_pessoal(chave: str) -> bool:
    """O nome do campo diz que o valor é de uma pessoa (nome, documento, contato, endereço)?"""
    palavras = _palavras(chave)
    achadas = palavras & _CAMPOS_PESSOAIS
    if achadas == {"nome"} and palavras & _NOME_DE_COISA:
        return False
    return bool(achadas) or any(p.startswith(_COMECOS_PESSOAIS) for p in palavras)


def _fim_do_bloco(texto: str, i: int) -> int:
    """O fim do {…}, […] ou (…) que começa em `i` (o texto cortado no meio: até o fim)."""
    fundo = 0
    for j in range(i, len(texto)):
        if texto[j] in "{[(":
            fundo += 1
        elif texto[j] in "}])":
            fundo -= 1
            if fundo == 0:
                return j + 1
    return len(texto)


def _valor_do_campo(texto: str, i: int, *, endereco: bool) -> tuple[int, int]:
    """(começo, fim) do valor que começa em `i`: entre aspas (sem elas), um bloco, ou o texto solto
    até o próximo separador."""
    aspas = _ASPAS.match(texto, i)
    if aspas:
        marca = aspas.group()
        j = aspas.end()
        while (fim := texto.find(marca, j)) >= 0:
            if len(marca) > 1 or texto[fim - 1] != "\\":
                return aspas.end(), fim
            j = fim + 1
        return aspas.end(), len(texto)
    if i < len(texto) and texto[i] in "{[(":
        return i, _fim_do_bloco(texto, i)
    achado = (_FIM_DO_ENDERECO if endereco else _FIM_DO_VALOR).search(texto, i)
    return i, achado.start() if achado else len(texto)


def _esconder_campos(texto: str) -> str:
    """Os valores dos campos de pessoa, em texto tipo JSON ou "campo: valor"."""
    saida: list[str] = []
    feito = 0
    while m := _CAMPO.search(texto, feito):
        saida.append(texto[feito : m.end()])
        feito = m.end()
        campo = m["chave"] + (m["resto"] or "")
        if not campo_pessoal(campo):
            continue
        if not campo_pessoal(m["chave"]) and _CODIGO.match(texto, feito):
            continue  # "pedido do cliente: 2000018123456789"
        palavras = _palavras(campo)
        endereco = bool(palavras & _CAMPOS_DE_ENDERECO) or any(
            p.startswith("endere") for p in palavras
        )
        inicio, fim = _valor_do_campo(texto, feito, endereco=endereco)
        valor = texto[inicio:fim]
        if valor.strip().lower() in _SEM_VALOR:
            continue
        # O espaço do fim fica: "cliente: Fulano · NF 12" → "cliente: [oculto] · NF 12".
        sobra = valor[len(valor.rstrip()) :]
        saida.append(f"{texto[feito:inicio]}{OCULTO}{sobra}")
        feito = fim
    return "".join(saida) + texto[feito:]


def cpf_valido(digitos: str) -> bool:
    """Os 11 dígitos batem com os dois verificadores (o número repetido não é CPF)?"""
    if len(digitos) != 11 or len(set(digitos)) == 1:
        return False
    numeros = [int(d) for d in digitos]
    for n in (9, 10):
        soma = sum(numeros[i] * (n + 1 - i) for i in range(n))
        if (soma * 10) % 11 % 10 != numeros[n]:
            return False
    return True


def _so_digitos(texto: str) -> str:
    return "".join(c for c in texto if c.isdigit())


def _guardados(manter: Collection[Any]) -> set[str]:
    """Os números da linha que a máscara não toca: o pedido e os números dentro da chave."""
    saida: set[str] = set()
    for m in manter:
        if m is None or isinstance(m, bool):
            continue
        saida.add(str(m))
        saida.update(re.findall(r"\d{6,}", str(m)))
    return saida


def mascarar(texto: str, *, manter: Collection[Any] = (), campos: bool = True) -> str:
    """Esconde o dado de pessoa e deixa inteiros o pedido, a NF e a chave de 44 dígitos.

    `manter`: o pedido e a chave da linha. O número solto igual a um deles nunca some, nem se os
    dígitos baterem com um CPF (o CPF com ponto e traço some sempre). `campos=False`: sem a regra do
    "campo: valor", para o texto da Tarefa do Gerente, que é instrução ("3. endereço: conferir o
    número") e não dado."""
    guardados = _guardados(manter)
    texto = texto[:_CORTE_ANTES]
    texto = _PARAMETROS.sub("[parâmetros ocultos]", texto)
    texto = _LINHA_RECUSADA.sub("Failing row contains [oculto]", texto)
    texto = _VALOR_RECUSADO.sub(f"input_value={OCULTO}", texto)
    texto = _SEGREDO.sub(rf"\1\2{OCULTO}", texto)
    if campos:
        texto = _esconder_campos(texto)

    def cpf_solto(m: re.Match[str]) -> str:
        return "[cpf]" if cpf_valido(m.group()) and m.group() not in guardados else m.group()

    def telefone_dito(m: re.Match[str]) -> str:
        numero = _so_digitos(m[3])
        if numero in guardados or _NCM_OU_DATA.match(m[3]):
            return m.group()
        # "Celular" é também o produto e o centro de custo: sem o DDD, só o que tem cara de celular.
        if m[1].lower() == "celular" and len(numero) < 10 and not re.fullmatch(r"9\d{8}", numero):
            return m.group()
        return f"{m[1]}{m[2]}[telefone]"

    texto = _EMAIL.sub("[e-mail]", texto)
    texto = _CNPJ.sub("[cnpj]", texto)
    texto = _CPF.sub("[cpf]", texto)
    texto = _DEPOIS_DE_TELEFONE.sub(telefone_dito, texto)
    for padrao in _TELEFONES:
        texto = padrao.sub("[telefone]", texto)
    texto = _CEP.sub("[cep]", texto)
    return _CPF_LIMPO.sub(cpf_solto, texto)


def texto_livre(
    valor: Any, limite: int, *, manter: Collection[Any] = (), campos: bool = True
) -> str | None:
    """O texto que sai pela porta: mascarado e depois cortado (o contrário deixaria meio CPF)."""
    if valor is None:
        return None
    limpo = mascarar(str(valor), manter=manter, campos=campos).strip()
    return limpo if len(limpo) <= limite else limpo[: limite - 1].rstrip() + "…"


def link_publico(valor: Any) -> str | None:
    """O link da linha: só tira e-mail (as outras regras quebrariam o número do pedido nele)."""
    return _EMAIL.sub("[e-mail]", str(valor))[:500] if valor else None


# As chaves de `dados` que não saem nem com valor simples: gente da loja, cliente e quem reabriu.
_DADO_FORA = re.compile(
    r"nome|cpf|cnpj|endere|address|telefone|phone|whats|e-?mail|comprador|buyer|cliente|customer"
    r"|destinat|recipient|usuario|senha|token|(?:^|_)(?:cep|reu|autor|user|por)(?:$|_)",
    re.I,
)
# As chaves de `dados` cujo valor é número de pedido, de objeto ou de caso: a máscara não mexe.
_DADO_DE_PEDIDO = re.compile(r"pedido|pack|numero|bling_id|rastreio|solicitacao|external_id", re.I)
TETO_DADOS = 20


def _numero_de_pedido(chave: str, valor: Any) -> bool:
    return bool(_DADO_DE_PEDIDO.search(chave)) and isinstance(valor, str | int)


def dados_publicos(
    dados: Any, *, manter: Collection[Any] = (), teto: int = TETO_DADOS
) -> dict[str, Any]:
    """Os extras da linha: só número, sim/não e texto curto, sem campo de pessoa e até `teto`."""
    if not isinstance(dados, Mapping):
        return {}
    saida: dict[str, Any] = {}
    for chave, valor in dados.items():
        if len(saida) >= teto:
            break
        if _DADO_FORA.search(_sem_acento(chave)) or campo_pessoal(chave):
            continue
        if isinstance(valor, bool | int | float):
            saida[chave] = valor
        elif isinstance(valor, str):
            seus = (*manter, valor) if _numero_de_pedido(chave, valor) else manter
            saida[chave] = texto_livre(valor, 200, manter=seus)
    return saida


# Os nomes de funcionário que o disparo das tarefas escreve nos textos dele
# (precos_tarefas_disparo: `_Parte.enviada`, `_motivo_do_usuario`, `_resultado_da_conta`).
_DE_FUNCIONARIO: tuple[tuple[re.Pattern[str], str], ...] = (
    # O nome pode ter parêntese ("Ana (SP)"): a lista acaba na outra equipe ou no fim da linha.
    (re.compile(r"(à equipe \d+) \(.*?(?= e à equipe \d+ \(|$)", re.M), r"\1"),
    (re.compile(r"(Cobrança enviada) a [^\n;]+"), r"\1 ao usuário da tarefa"),
    (re.compile(r"(não recebeu): [^\n;]+"), r"\1: parte de quem recebe"),
    # "… para Ana, Bia (SP) (ReadTimeout: …)": fica o erro, quando dá para saber que é um.
    (
        re.compile(r"(o envio pelo Threema falhou) para .+?(?= \([A-Z]\w+: |$)", re.M),
        r"\1",
    ),
    (
        re.compile(
            r"(^|[:;]\s*)[^:;\n]+? (é usuário do sistema|está desativado|está suspenso"
            r"|está pendente|sem Threema|com Threema inválido)(?=$|[\s;).])",
            re.M,
        ),
        r"\1o usuário da tarefa \2",
    ),
    # A tarefa da Contas (precos_tarefas.linhas_da_contas): os fornecedores e clientes pelo nome.
    (re.compile(r"^(Agente): .+$", re.M), rf"\1: {OCULTO}"),
    # pricing/batch: o relatório do envio de preços começa com quem enviou.
    (re.compile(r"^Enviado por: .*\n?", re.M), ""),
)


# Os alertas que esses textos montam (nos outros, "X está desativado" é de uma conta, não de gente).
_ALERTA_COM_FUNCIONARIO = ("precos_tarefa_", "preco_lote:")


def sem_funcionario(texto: str | None) -> str | None:
    """Tira o nome do funcionário dos textos que o próprio DaVinci monta."""
    if not texto:
        return texto
    for padrao, troca in _DE_FUNCIONARIO:
        texto = padrao.sub(troca, texto)
    return texto


def tipo_do_erro(erro: str | None) -> str | None:
    """O tipo do erro de um trabalho, sem o texto: o código fixo inteiro ("orphan_no_heartbeat",
    "platform_not_supported:temu") ou só a classe da exceção ("IntegrityError: …"). O texto livre
    sem classe vira "outro"."""
    limpo = (erro or "").strip()
    if not limpo:
        return None
    if re.fullmatch(r"[a-z][a-z0-9_]{0,60}(?::[a-z0-9_-]{1,40})?", limpo):
        return limpo
    classe = re.match(r"(?:[a-z_]+\.)*([A-Z][A-Za-z0-9_]{2,80})(?=\s*[:(]|$)", limpo)
    return classe.group(1) if classe else "outro"


async def _fora_do_laco[T](
    montar: Callable[[T], dict[str, Any]], linhas: Sequence[T]
) -> list[dict[str, Any]]:
    """Os itens da resposta, montados fora do laço de eventos: mascarar centenas de textos leva mais
    de meio segundo, e a API é um processo só. `montar` só lê o que já veio do banco."""
    return await asyncio.to_thread(lambda: [montar(linha) for linha in linhas])


# ------------------------------------------------------------------ as datas


def _data(quando: datetime | None) -> str | None:
    """ISO com fuso, na hora de Brasília (a da operação: quem lê não precisa converter)."""
    return quando.astimezone(SP).isoformat() if quando else None


def agora_iso() -> str:
    return datetime.now(SP).isoformat()


# ------------------------------------------------------------------ os robôs (Ouvidoria)

# O ID do Threema (8 letras e números): o erro do Relatório da Denúncia é a lista de quem falhou.
_ID_THREEMA = re.compile(r"'[0-9A-Z*][0-9A-Z]{7}'")
_ROBO_COM_ID = "denuncia_relatorio_threema"


async def robos_das_areas(session: AsyncSession, areas: Collection[str]) -> list[OuvidoriaRobo]:
    """Os robôs das áreas, pelo nome. Só lê: o robô que está no código e ainda não tem linha (o
    worker cria quando sobe) vem montado na hora, sem entrar na sessão. A linha do robô excluído do
    código (M-1021) fica de fora, com as ocorrências dele: é só histórico da Ouvidoria."""
    linhas = {
        r.chave: r
        for r in (await session.execute(select(OuvidoriaRobo))).scalars().all()
        if r.chave in ouvidoria.ROBOS
    }
    for d in ouvidoria.ROBOS.values():
        if d.chave not in linhas:
            linhas[d.chave] = OuvidoriaRobo(
                chave=d.chave,
                nome=d.nome,
                descricao=d.descricao,
                cadencia_texto=d.cadencia_texto,
                modo=d.modo_padrao,
                config=dict(d.config_padrao),
            )
    das_areas = [r for r in linhas.values() if area_do_robo(r.chave) in areas]
    return sorted(das_areas, key=lambda r: (r.nome or "").casefold())


def _texto_do_robo(chave: str, valor: str | None, limite: int) -> str | None:
    if valor and chave == _ROBO_COM_ID:
        valor = _ID_THREEMA.sub("'[threema]'", valor)
    return texto_livre(valor, limite)


def _robo_out(robo: OuvidoriaRobo, contagens: Mapping[str, Any], agora: datetime) -> dict[str, Any]:
    c = contagens.get(robo.chave) or {}
    return {
        "chave": robo.chave,
        "nome": robo.nome,
        "descricao": robo.descricao,
        "area": area_do_robo(robo.chave),
        "modo": robo.modo,
        "cadencia": robo.cadencia_texto,
        "saude": ouvidoria.saude(robo, agora),
        "arquivado": robo.arquivado_em is not None,
        "ultima_rodada_em": _data(robo.ultima_rodada_em),
        "ultima_rodada_ok": robo.ultima_rodada_ok,
        "ultima_rodada_resumo": _texto_do_robo(robo.chave, robo.ultima_rodada_resumo, 500),
        "ultima_falha_em": _data(robo.ultima_falha_em),
        "ultima_falha_erro": _texto_do_robo(robo.chave, robo.ultima_falha_erro, 500),
        "abertas": c.get("abertas", 0),
        "abertas_pessoa": c.get("abertas_pessoa", 0),
        "rodadas_hoje": c.get("rodadas_hoje", 0),
        "rodadas_hoje_ok": c.get("rodadas_hoje_ok", 0),
    }


async def listar_robos(session: AsyncSession, areas: Collection[str]) -> dict[str, Any]:
    agora = datetime.now(UTC)
    contagens = await ouvidoria.contagens_por_robo(session, agora)
    robos = await robos_das_areas(session, areas)
    return {"itens": [_robo_out(r, contagens, agora) for r in robos]}


async def detalhe_do_robo(
    session: AsyncSession, areas: Collection[str], chave: str
) -> dict[str, Any] | None:
    """O robô e as últimas 20 rodadas, ou None se ele não é das áreas (ou não existe)."""
    robo = next((r for r in await robos_das_areas(session, areas) if r.chave == chave), None)
    if robo is None:
        return None
    agora = datetime.now(UTC)
    contagens = await ouvidoria.contagens_por_robo(session, agora)
    rodadas = (
        (
            await session.execute(
                select(OuvidoriaRodada)
                .where(OuvidoriaRodada.robo_chave == chave)
                .order_by(OuvidoriaRodada.iniciada_em.desc())
                .limit(20)
            )
        )
        .scalars()
        .all()
    )
    return {
        "robo": _robo_out(robo, contagens, agora),
        "rodadas": [
            {
                "iniciada_em": _data(r.iniciada_em),
                "terminada_em": _data(r.terminada_em),
                "ok": r.ok,
                "resumo": _texto_do_robo(chave, r.resumo, 500),
                "contadores": dados_publicos(r.contadores, teto=40),
                "erro": _texto_do_robo(chave, r.erro, 500),
            }
            for r in rodadas
        ],
    }


# ------------------------------------------------------------------ as ocorrências

# O Robô Jurídico chama o processo sem caso e sem pedido pelo nome do RÉU (robo_juridico._rotulo),
# no começo do título ("Fulano: Jusbrasil falhou — …") e no detalhe ("Processo 123 (Fulano). …"). O
# número do processo fica em `dados.numero`: dá para achar o processo sem o nome.
_ROTULO_SEM_NOME = ("Caso ", "pedido ", "processo ")
_REU_NO_DETALHE = re.compile(r"Processo [^(\n]*\((.+?)\)(?:\. Tentativa | ficou de fora )", re.S)


def _sem_reu(titulo: str, detalhe: str | None) -> tuple[str, str | None]:
    """O título e o detalhe do processo, sem o nome do réu. O robô corta o título em 200 letras: com
    réu comprido, o ": Jusbrasil …" some e o título é todo nome. O detalhe vem inteiro."""
    if titulo.startswith(_ROTULO_SEM_NOME):
        return titulo, detalhe
    nome, marca, resto = titulo.partition(": Jusbrasil")
    if detalhe:
        if achado := _REU_NO_DETALHE.match(detalhe):
            nome = achado[1]
        elif not marca:
            return OCULTO, OCULTO  # não dá para dizer onde o nome acaba
        detalhe = detalhe.replace(nome, OCULTO)
    return f"{OCULTO}{marca}{resto}", detalhe


def _ocorrencia_out(o: OuvidoriaOcorrencia, nomes: Mapping[str, str]) -> dict[str, Any]:
    # O pedido, a chave e os outros números de pedido da linha (o id do Bling tem 11 dígitos, como
    # um CPF).
    extras = o.dados if isinstance(o.dados, Mapping) else {}
    manter = (o.pedido, o.chave, *(v for k, v in extras.items() if _numero_de_pedido(k, v)))
    titulo, detalhe = o.titulo, o.detalhe
    if o.robo_chave == "robo_juridico" and o.chave.startswith("jusbrasil:"):
        titulo, detalhe = _sem_reu(titulo, detalhe)
    return {
        "id": o.id,
        "robo": o.robo_chave,
        "robo_nome": nomes.get(o.robo_chave),
        "area": area_do_robo(o.robo_chave),
        "chave": o.chave,
        "plataforma": o.plataforma,
        "conta": o.conta,
        "pedido": o.pedido,
        "titulo": texto_livre(titulo, 200, manter=manter),
        # O Vigia de Nota Cheia lista até 400 pedidos (umas 3.300 letras).
        "detalhe": texto_livre(detalhe, 4000, manter=manter),
        "acao": texto_livre(o.acao, 500, manter=manter),
        "link": link_publico(o.link),
        "severidade": o.severidade,
        "precisa_pessoa": o.precisa_pessoa,
        "aberta_em": _data(o.aberta_em),
        "ultima_vista_em": _data(o.ultima_vista_em),
        "avisada_em": _data(o.avisada_em),
        "fechada_em": _data(o.fechada_em),
        "fechamento": o.fechamento,
        "dados": dados_publicos(o.dados, manter=manter),
    }


async def listar_ocorrencias(
    session: AsyncSession,
    areas: Collection[str],
    *,
    status: str = "abertas",
    robo: str | None = None,
    precisa_pessoa: bool | None = None,
    dias: int = 7,
    limit: int = 100,
) -> dict[str, Any] | None:
    """As ocorrências dos robôs das áreas, com os filtros e a ordem da tela (routers/ouvidoria:
    abertas antes, as que precisam de pessoa antes, as mais novas antes; `dias` só vale para as
    fechadas). `abertas` e `abertas_pessoa` contam todos os robôs das áreas pedidas, sem seguir os
    outros filtros. None = o robô pedido não é dessas áreas."""
    Oc = OuvidoriaOcorrencia  # noqa: N806
    nomes = {r.chave: r.nome for r in await robos_das_areas(session, areas)}
    if robo and robo not in nomes:
        return None
    das_areas = Oc.robo_chave.in_(sorted(nomes))
    conds = [Oc.robo_chave == robo if robo else das_areas]
    if precisa_pessoa is not None:
        conds.append(Oc.precisa_pessoa.is_(precisa_pessoa))
    corte = datetime.now(UTC) - timedelta(days=dias)
    if status == "abertas":
        conds.append(Oc.fechada_em.is_(None))
    elif status == "fechadas":
        conds.append(Oc.fechada_em >= corte)
    else:
        conds.append(or_(Oc.fechada_em.is_(None), Oc.fechada_em >= corte))
    total = (await session.execute(select(func.count()).select_from(Oc).where(*conds))).scalar_one()
    abertas, pessoa = (
        await session.execute(
            select(func.count(), func.count().filter(Oc.precisa_pessoa.is_(True)))
            .select_from(Oc)
            .where(das_areas, Oc.fechada_em.is_(None))
        )
    ).one()
    linhas = (
        (
            await session.execute(
                select(Oc)
                .where(*conds)
                .order_by(
                    Oc.fechada_em.is_not(None),
                    Oc.precisa_pessoa.desc(),
                    Oc.aberta_em.desc(),
                    Oc.id,
                )
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    return {
        "total": total,
        "cortado": total > len(linhas),
        "abertas": abertas,
        "abertas_pessoa": pessoa,
        "itens": await _fora_do_laco(lambda o: _ocorrencia_out(o, nomes), linhas),
    }


# ------------------------------------------------------------------ os trabalhos que falharam


def _inteiro(valor: str | None) -> int:
    return int(valor) if valor and valor.isdigit() else 0


def _job_out(j: Any) -> dict[str, Any]:
    return {
        "id": j.id,
        "type": j.type,
        "area": area_do_job(j.type),
        "trigger": texto_livre(j.trigger or j.event or j.type, 80),
        "erro_tipo": tipo_do_erro(j.error),
        "erro": texto_livre(j.error, 500, manter=(j.bling_id,)),
        "started_at": _data(j.started_at),
        "finished_at": _data(j.finished_at),
        "total": j.total,
        "processed": j.processed,
        "tentativas": _inteiro(j.tentativas),
    }


async def jobs_falhos(
    session: AsyncSession, areas: Collection[str], *, horas: int = 24, limit: int = 50
) -> dict[str, Any]:
    """Os `background_jobs` que terminaram em falha na janela, do mais novo para o mais velho. Do
    payload saem só o gatilho e as tentativas da repescagem; o resultado e os detalhes, nunca.
    O pedido do webhook que falhou volta à fila sozinho (worker.ingest_orders_retry_sweep, até 8
    vezes): some daqui e, se falhar de novo, aparece com mais uma tentativa."""
    J = BackgroundJob  # noqa: N806
    # O tipo como texto: o que o código ainda não conhece também entra, na área `sistema`.
    tipo = cast(J.type, Text)
    seus = tipo.in_([str(t) for t, area in AREA_DO_JOB.items() if area in areas])
    if AREA_SISTEMA in areas:
        seus = or_(seus, tipo.not_in([str(t) for t in AREA_DO_JOB]))
    linhas = (
        await session.execute(
            select(
                J.id,
                tipo.label("type"),
                J.error,
                J.started_at,
                J.finished_at,
                J.total,
                J.processed,
                J.payload["trigger"].astext.label("trigger"),
                J.payload["event"].astext.label("event"),
                J.payload["sweep_attempts"].astext.label("tentativas"),
                J.payload["bling_order_id"].astext.label("bling_id"),
            )
            .where(
                J.status == BackgroundJobStatus.FAILED,
                seus,
                J.finished_at >= datetime.now(UTC) - timedelta(hours=horas),
            )
            .order_by(J.finished_at.desc(), J.id)
            .limit(limit + 1)
        )
    ).all()
    return {
        "cortado": len(linhas) > limit,
        "itens": await _fora_do_laco(_job_out, linhas[:limit]),
    }


# ------------------------------------------------------------------ os alertas do sino

# A área é decidida fora do banco, então a leitura é em páginas deste tamanho, dos mais novos para
# os mais velhos, até juntar o que foi pedido ou acabar o prazo: a enxurrada de uma área não esconde
# o alerta de outra.
PAGINA_ALERTAS = 3000


def _uuid(valor: str | None) -> UUID | None:
    try:
        return UUID(valor) if valor else None
    except ValueError:
        return None


async def _areas_do_gerente(
    session: AsyncSession, linhas: Sequence[Any]
) -> tuple[dict[UUID, str], dict[UUID, str]]:
    """(linha do Resumo → área, tarefa → área) dos alertas que apontam para uma delas."""
    resumos = {i for a in linhas if (i := _uuid(a.resumo_id))}
    tarefas = {i for a in linhas if (i := _uuid(a.tarefa_id))}
    R, T = PricingTarefaResumo, PricingTarefa  # noqa: N806
    do_resumo = (
        dict((await session.execute(select(R.id, R.area).where(R.id.in_(resumos)))).all())
        if resumos
        else {}
    )
    da_tarefa = (
        dict((await session.execute(select(T.id, T.area).where(T.id.in_(tarefas)))).all())
        if tarefas
        else {}
    )
    return do_resumo, da_tarefa


def _area_do_link(link: str | None) -> str | None:
    """A área pelo link do Resumo (a linha e a tarefa já foram apagadas)."""
    if not link:
        return None
    if link.startswith("/pricing/resumo"):
        return AREA_VENDAS
    return next((a for a, destino in gerentes.LINKS_DO_RESUMO.items() if link == destino), None)


def area_do_alerta(
    a: Any,
    do_resumo: Mapping[UUID, str] | None = None,
    da_tarefa: Mapping[UUID, str] | None = None,
) -> str:
    """De quem é o alerta: a tarefa ou a linha do Resumo do payload, o trabalho que falhou, o
    começo da `dedupe_key` e, sem chave, o que o payload, o título ou o tipo dizem."""
    chave = a.dedupe_key or ""
    if a.resumo_id or a.tarefa_id or chave.startswith("precos_"):
        return (
            (do_resumo or {}).get(_uuid(a.resumo_id))
            or (da_tarefa or {}).get(_uuid(a.tarefa_id))
            or _area_do_link(a.link)
            or AREA_SISTEMA
        )
    if chave.startswith(PREFIXO_JOB):
        return area_do_job(a.job_type)
    for prefixo, area in AREA_DO_ALERTA:
        if chave.startswith(prefixo):
            return area
    if a.dm is not None or a.prazos is not None or a.title.startswith(TITULOS_DO_ATENDIMENTO):
        return AREA_ATENDIMENTO
    return AREA_DO_TIPO.get(a.type, AREA_SISTEMA)


def _alerta_out(a: Any, area: str) -> dict[str, Any]:
    chave = a.dedupe_key or ""
    titulo, mensagem, link = a.title, a.message, a.link
    if chave.startswith(alertas_cerca.PREFIXO_VENCIMENTO):
        # A mesma troca da tela (routers/alerts._saida): o aviso aparece antes da senha financeira.
        titulo = alertas_cerca.TITULO_VENCIMENTO
        mensagem, link = alertas_cerca.MENSAGEM_VENCIMENTO, None
    elif a.dm is not None or chave.startswith((PREFIXO_CEP, PREFIXO_DM)):
        mensagem = None  # o texto do cliente (DM) e o CEP da entrega
    elif chave.startswith(PREFIXO_JOB):
        mensagem = tipo_do_erro(a.job_erro)  # o texto está em /jobs-falhos, mascarado
    elif chave.startswith(PREFIXO_THREEMA) and mensagem:
        # Entre parênteses vêm os motivos, um por pessoa ou contato (`threema_envios.avisos`).
        mensagem = mensagem.partition(" (")[0]
    elif chave.startswith(PREFIXO_MUDANCA):
        # O título cita os aprovadores pelo nome (sistema_mudancas).
        titulo = re.sub(r"(espera o clique) .+", r"\1 de quem aprova", titulo)
    if chave.startswith(_ALERTA_COM_FUNCIONARIO):
        titulo, mensagem = sem_funcionario(titulo), sem_funcionario(mensagem)
    manter = (a.pedido_bling, a.numeroloja, a.bling_id, a.numero)
    return {
        "id": a.id,
        "created_at": _data(a.created_at),
        "severity": a.severity.value,
        "type": a.type.value,
        "tipo": alertas_cerca.tipo_do_alerta(a.type, a.dedupe_key),
        "title": texto_livre(titulo, 300, manter=manter),
        "message": texto_livre(mensagem, 1500, manter=manter),
        "plataforma": a.plataforma,
        "conta": a.conta,
        "link": link_publico(link),
        "area": area,
        "lido": a.leituras > 0,
        "leituras": int(a.leituras),
    }


async def listar_alertas(
    session: AsyncSession,
    areas: Collection[str],
    *,
    dias: int = 7,
    so_nao_lidos: bool = True,
    limit: int = 100,
) -> dict[str, Any]:
    """Os alertas do sino das áreas: os dos administradores e os das equipes e, dos pessoais, só o
    "Escreva a melhoria" (no Estoque e na Pedidos ele é uma cópia por administrador do ERP).

    O mesmo aviso com mais de um destinatário (a `dedupe_key` é a mesma) sai uma vez. O agente não é
    uma pessoa do DaVinci, então "lido" = alguém da casa leu qualquer cópia, e `leituras` = quantas
    leituras. O payload não é lido inteiro: só os campos nomeados aqui."""
    P = Alert.payload  # noqa: N806
    grupo = func.coalesce(Alert.dedupe_key, cast(Alert.id, Text))
    leituras = (
        select(func.count())
        .select_from(AlertaLeitura)
        .where(AlertaLeitura.alert_id == Alert.id)
        .correlate(Alert)
        .scalar_subquery()
    )
    base = (
        select(
            Alert.id,
            Alert.created_at,
            Alert.severity,
            Alert.type,
            Alert.title,
            Alert.message,
            Alert.dedupe_key,
            Alert.plataforma,
            func.coalesce(Integration.name, Alert.conta).label("conta"),
            *(
                P[campo].astext.label(nome)
                for nome, campo in (
                    ("link", "link"),
                    ("resumo_id", "resumo_id"),
                    ("tarefa_id", "tarefa_id"),
                    ("job_type", "job_type"),
                    ("job_erro", "error"),
                    ("dm", "dm"),
                    ("prazos", "atendimento_prazos"),
                    ("pedido_bling", "pedido_bling"),
                    ("numeroloja", "numeroloja"),
                    ("bling_id", "bling_id"),
                    ("numero", "numero"),
                )
            ),
            func.sum(leituras).over(partition_by=grupo).label("leituras"),
            func.row_number()
            .over(partition_by=grupo, order_by=(Alert.created_at.desc(), Alert.id.desc()))
            .label("copia"),
        )
        .outerjoin(Integration, Integration.id == Alert.integration_id)
        .where(
            Alert.created_at >= datetime.now(UTC) - timedelta(days=dias),
            Alert.duplicado_de.is_(None),
            or_(
                Alert.escopo.in_((ESCOPO_ADM, ESCOPO_EQUIPE)),
                and_(
                    Alert.escopo == ESCOPO_PESSOAL,
                    Alert.type == AlertType.TABELA_PRECOS_MELHORIA,
                ),
            ),
        )
        .subquery()
    )
    consulta = select(base).where(base.c.copia == 1)
    if so_nao_lidos:
        consulta = consulta.where(base.c.leituras == 0)
    consulta = consulta.order_by(base.c.created_at.desc(), base.c.id.desc()).limit(PAGINA_ALERTAS)
    das_areas: list[tuple[Any, str]] = []
    pagina = consulta
    while len(das_areas) <= limit:
        linhas = (await session.execute(pagina)).all()
        do_resumo, da_tarefa = await _areas_do_gerente(session, linhas)
        com_area = ((a, area_do_alerta(a, do_resumo, da_tarefa)) for a in linhas)
        das_areas += [(a, area) for a, area in com_area if area in areas]
        if len(linhas) < PAGINA_ALERTAS:
            break
        ultimo = linhas[-1]
        pagina = consulta.where(
            tuple_(base.c.created_at, base.c.id) < tuple_(ultimo.created_at, ultimo.id)
        )
    return {
        "cortado": len(das_areas) > limit,
        "itens": await _fora_do_laco(lambda x: _alerta_out(*x), das_areas[:limit]),
    }


# ------------------------------------------------------------------ o Gerente: Tarefas e Resumo


async def listar_tarefas(
    session: AsyncSession, areas: Collection[str], *, inativas: bool = False
) -> dict[str, Any]:
    """As tarefas do Gerente das áreas, com o texto já separado em itens (a conta de sempre:
    `gerente_robo.titulo_e_itens`). Sem a pessoa da cobrança, a do informativo e quem criou."""
    consulta = select(PricingTarefa).where(PricingTarefa.area.in_(sorted(areas)))
    if not inativas:
        consulta = consulta.where(PricingTarefa.ativo.is_(True))
    tarefas = (await session.execute(consulta)).scalars().all()
    centros = await precos_tarefas.centros_das_tarefas(session, tarefas)
    todas = await precos_tarefas.contas_dos_centros(
        session, {c for lista in centros.values() for c in lista}
    )
    itens = []
    for t in tarefas:
        seus = set(centros.get(t.id) or ())
        contas = precos_tarefas.contas_da_tarefa(t, [c for c in todas if c.segment_id in seus])
        titulo, partes = gerente_robo.titulo_e_itens(t.tarefa)
        itens.append(
            {
                "id": t.id,
                "area": t.area,
                "tarefa": texto_livre(t.tarefa, 8000, campos=False),
                "titulo": texto_livre(titulo, 300, campos=False),
                "itens": [
                    {"n": n, "texto": texto_livre(texto, 2000, campos=False)} for n, texto in partes
                ],
                "tipo": gerente_robo.tipo_da_tarefa(t.tarefa),
                "plataformas": sorted(t.plataformas or ()),
                # A mesma loja em dois centros (Celular e Eletro) é uma só para quem lê.
                "contas": [
                    {"nome": nome, "plataforma": plataforma}
                    for nome, plataforma in dict.fromkeys((c.nome, c.plataforma) for c in contas)
                ],
                "vezes_por_dia": t.vezes_por_dia,
                "dia_da_semana": t.dia_da_semana,
                "fim_de_semana": t.fim_de_semana,
                "cobranca_tipo": t.cobranca_tipo,
                "ativo": t.ativo,
                "ultimo_disparo_em": _data(t.ultimo_disparo_em),
            }
        )
    itens.sort(key=lambda i: (AREAS.index(i["area"]), i["tarefa"].casefold(), str(i["id"])))
    return {"itens": itens}


def _resumo_out(r: PricingTarefaResumo) -> dict[str, Any]:
    resumo, detalhe = r.resumo, r.erro_detalhe
    # Só a cobrança da equipe e a do usuário citam gente; a da plataforma é o texto do robô.
    if r.modo != COBRANCA_PLATAFORMA:
        resumo, detalhe = sem_funcionario(resumo), sem_funcionario(detalhe)
    return {
        "id": r.id,
        "area": r.area,
        "executada_em": _data(r.executada_em),
        "plataforma": r.plataforma,
        "conta": r.conta,
        "tarefa_id": r.tarefa_id,
        "tarefa": texto_livre(r.tarefa, 2000, campos=False),
        "modo": r.modo,
        "resumo": texto_livre(resumo, 4000),
        "erro": r.erro,
        "erro_detalhe": texto_livre(detalhe, 1000),
        # A orientação da pessoa é instrução, como a tarefa ("Endereço: conferir o CEP").
        "melhoria_equipe": texto_livre(r.melhoria_equipe, 4000, campos=False),
        "melhoria_equipe_em": _data(r.melhoria_equipe_em),
    }


async def listar_resumo(
    session: AsyncSession,
    areas: Collection[str],
    *,
    dias: int = 3,
    so_erro: bool = False,
    limit: int = 300,
) -> dict[str, Any]:
    """As linhas do Resumo das áreas, na ordem da tela. Contas, Valuation, Compras, Jurídico e
    Marketing nunca gravam aqui (precos_tarefas_disparo): vazio nelas não quer dizer "tudo certo".
    A Melhoria da equipe (a orientação para o gerente) vai junto, sem quem escreveu."""
    R = PricingTarefaResumo  # noqa: N806
    consulta = select(R).where(
        R.area.in_(sorted(areas)), R.executada_em >= datetime.now(UTC) - timedelta(days=dias)
    )
    if so_erro:
        consulta = consulta.where(R.erro.is_(True))
    linhas = (
        (
            await session.execute(
                consulta.order_by(*precos_tarefas.ordem_do_resumo()).limit(limit + 1)
            )
        )
        .scalars()
        .all()
    )
    return {
        "cortado": len(linhas) > limit,
        "itens": await _fora_do_laco(_resumo_out, linhas[:limit]),
    }
