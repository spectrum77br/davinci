"""Pedidos › Envios Melhor Envio: o caminho da etiqueta do envio próprio (13/12/2026).

O mesmo caminho que o Eduardo faz no Bling (memória `amazon_kia_envio_proprio`): logística Melhor
Envio com SEDEX, objeto de postagem 15 × 15 × 15 cm, 0,500 kg, valor declarado R$ 1.000, gerar a
etiqueta, comprar (gasta o saldo do Melhor Envio) e o rastreio volta para o pedido. Aqui, pela API
do Melhor Envio (https://docs.melhorenvio.com.br), em etapas que a tela mostra uma a uma:

  1. Preencher   o formulário nasce do pedido (destinatário, produtos) e do remetente padrão, com a
                 caixa e o valor acima. A nota é só informação: o envio vai como o do Bling, não
                 comercial e sem ela.
  2. Cotar       POST /api/v2/me/shipment/calculate, só o serviço escolhido (SEDEX = 2). Não gasta.
  3. Autorizar   o frete cotado tem que caber no frete PROJETADO, que é o frete lançado no pedido
                 (`frete_projetado`); cabendo, libera. Fora dele (ou sem projetado), só o
                 administrador autoriza, e fica escrito que foi ele.
  4. Carrinho    POST /api/v2/me/cart (o "gerar etiqueta" do Bling). Não gasta; sai com DELETE.
  5. Comprar     POST /api/v2/me/shipment/checkout. GASTA o saldo da carteira do Melhor Envio: a
                 tela pede confirmação com o valor, e o servidor confere que é o mesmo do carrinho.
  6. Gerar       POST /api/v2/me/shipment/generate (logo depois da compra).
  7. Imprimir    POST /api/v2/me/shipment/print → o link do PDF da etiqueta.
  8. Rastreio    POST /api/v2/me/shipment/tracking → o código dos Correios, gravado no envio e no
                 caso da Logística do pedido (o painel "Envio do pedido" já o mostra).
  Cancelar       antes da compra, tira do carrinho; depois, POST /api/v2/me/shipment/cancel (o
                 Melhor Envio devolve o valor à carteira em até 12 h, se a etiqueta não foi
                 postada).

Ambiente: com `MELHOR_ENVIO_SANDBOX=true` tudo vai para o sandbox (saldo de mentira de R$ 10.000) e
só o token do `.env` vale (o do painel da Conciliação é de produção). Sem sandbox, o token do painel
(Conciliação › Amazon › Melhor Envio) e, sem ele, o do `.env`.

Este módulo tem a parte PURA (montar os corpos, ler as respostas, decidir a autorização e as ações
de cada etapa), o CLIENTE das rotas de etiqueta e as leituras do banco do pedido.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlsplit

import httpx
import structlog
from sqlalchemy import Text, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.services import melhor_envio as me
from app.services.conciliacao_melhor_envio import etiquetas

logger = structlog.get_logger()

# ─── O padrão de sempre (Eduardo, 13/12/2026) ────────────────────────────────────────────────────
SERVICO_SEDEX = 2
SERVICO_PAC = 1
SERVICOS = {SERVICO_SEDEX: "SEDEX - Correios", SERVICO_PAC: "PAC - Correios"}
PADRAO_ALTURA = 15
PADRAO_LARGURA = 15
PADRAO_COMPRIMENTO = 15
PADRAO_PESO = Decimal("0.500")
PADRAO_VALOR_DECLARADO = Decimal("1000.00")
# Limites do formulário (a caixa do SEDEX vai até 100 cm por lado e 30 kg).
MAX_LADO_CM = 100
MAX_PESO_KG = Decimal("30")
MAX_VALOR_DECLARADO = Decimal("50000")

# ─── As etapas, na ordem da tela ─────────────────────────────────────────────────────────────────
RASCUNHO = "rascunho"
COTADO = "cotado"
AUTORIZADO = "autorizado"
NO_CARRINHO = "no_carrinho"
COMPRADO = "comprado"
ETIQUETA_GERADA = "etiqueta_gerada"
IMPRESSA = "impressa"
POSTADO = "postado"
CANCELADO = "cancelado"
ETAPAS: tuple[tuple[str, str], ...] = (
    (RASCUNHO, "Preenchido"),
    (COTADO, "Cotado"),
    (AUTORIZADO, "Autorizado"),
    (NO_CARRINHO, "No carrinho"),
    (COMPRADO, "Comprado"),
    (ETIQUETA_GERADA, "Etiqueta gerada"),
    (IMPRESSA, "Impressa"),
    (POSTADO, "Rastreio"),
)
ORDEM = {s: i for i, (s, _) in enumerate(ETAPAS)}
NOMES = {**dict(ETAPAS), CANCELADO: "Cancelado"}

# Motivos da autorização (gravados em `autorizacao_motivo`).
DENTRO = "dentro_do_projetado"
ACIMA_ADMIN = "acima_do_projetado_pelo_administrador"
SEM_PROJETADO_ADMIN = "sem_projetado_pelo_administrador"
MOTIVOS = {
    DENTRO: "O frete cabe no frete projetado.",
    ACIMA_ADMIN: "O frete passou do projetado; o administrador autorizou.",
    SEM_PROJETADO_ADMIN: "Sem frete projetado; o administrador autorizou.",
}

_UA = "DaVinci Envios (contato@davinci)"
_DIGITOS = re.compile(r"\D+")
_CHAVE_NF = re.compile(r"^\d{44}$")
# A chave impressa na DANFE. O "(?=" deixa tentar cada começo: sem ele, um número de 4 dígitos na
# linha de cima (o nº da nota) entraria como 1º grupo e a chave de verdade seria pulada.
_CHAVE_IMPRESSA = re.compile(r"(?<!\d)(?=(\d{4}(?:[\s.]{0,2}\d{4}){10})(?!\d))")
_UFS_IBGE = frozenset(
    "11 12 13 14 15 16 17 21 22 23 24 25 26 27 28 29 31 32 33 35 41 42 43 50 51 52 53".split()
)
_ME_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")
_RASTREIO_CORREIOS = re.compile(r"[A-Z]{2}\d{9}BR")
UFS = frozenset(
    "AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO".split()
)


class EtapaError(Exception):
    """A etapa não pode andar agora (a tela mostra a mensagem)."""

    def __init__(self, code: str, message: str, status: int = 409) -> None:
        self.code = code
        self.message = message
        self.status = status
        super().__init__(message)


class SemRespostaError(me.MelhorEnvioApiError):
    """O Melhor Envio não respondeu (demora, rede): não dá para saber se a chamada valeu."""


def so_digitos(valor: object) -> str:
    return _DIGITOS.sub("", str(valor or ""))


def dec(valor: object) -> Decimal | None:
    if valor is None or valor == "":
        return None
    try:
        d = Decimal(str(valor).replace(",", "."))
    except (InvalidOperation, ValueError):
        return None
    return d if d.is_finite() else None


def reais(valor: Decimal | None) -> Decimal | None:
    return None if valor is None else valor.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def em_reais(valor: object) -> str:
    """1741.49 → "R$ 1.741,49" (as mensagens e o histórico que a pessoa lê)."""
    texto = f"{reais(dec(valor) or Decimal(0)):,.2f}"
    return "R$ " + texto.translate(str.maketrans(",.", ".,"))


def agora() -> datetime:
    return datetime.now(UTC)


# ─── Formulário: o que falta ─────────────────────────────────────────────────────────────────────
CAMPOS_ENDERECO = (
    ("name", "Nome"),
    ("postal_code", "CEP"),
    ("address", "Endereço"),
    ("number", "Número"),
    ("district", "Bairro"),
    ("city", "Cidade"),
    ("state_abbr", "UF"),
)


def faltas_endereco(dados: Mapping[str, Any] | None, *, quem: str) -> list[str]:
    """Os campos obrigatórios do Melhor Envio vazios ou errados (o nome do campo na tela)."""
    d = dict(dados or {})
    faltas = [
        f"{quem}: {nome}" for campo, nome in CAMPOS_ENDERECO if not str(d.get(campo) or "").strip()
    ]
    cep = so_digitos(d.get("postal_code"))
    if cep and len(cep) != 8:
        faltas.append(f"{quem}: CEP com 8 números")
    uf = str(d.get("state_abbr") or "").strip().upper()
    if uf and uf not in UFS:
        faltas.append(f"{quem}: UF válida")
    doc = so_digitos(d.get("document")) or so_digitos(d.get("company_document"))
    if len(doc) not in (11, 14):
        faltas.append(f"{quem}: CPF ou CNPJ")
    return faltas


def faltas_envio(envio: Any) -> list[str]:
    """Tudo o que impede o carrinho: os endereços e os produtos (a declaração do envio não
    comercial sai deles). A nota não entra: o envio vai como o do Bling (`corpo_carrinho`)."""
    faltas = faltas_endereco(envio.destinatario, quem="Destinatário")
    faltas += faltas_endereco(envio.remetente, quem="Remetente")
    if not envio.produtos:
        faltas.append("Produtos")
    return faltas


def faltas_caixa(altura: Any, largura: Any, comprimento: Any, peso: Any, valor: Any) -> list[str]:
    faltas: list[str] = []
    for nome, lado in (("Altura", altura), ("Largura", largura), ("Comprimento", comprimento)):
        n = dec(lado)
        if n is None or n <= 0 or n > MAX_LADO_CM or n != n.to_integral_value():
            faltas.append(f"{nome} (cm inteiro, 1 a {MAX_LADO_CM})")
    p = dec(peso)
    if p is None or p <= 0 or p > MAX_PESO_KG:
        faltas.append(f"Peso (kg, até {MAX_PESO_KG})")
    v = dec(valor)
    if v is None or v < 0 or v > MAX_VALOR_DECLARADO:
        faltas.append("Valor declarado")
    return faltas


def correios_rs(servico_id: Any, destinatario: Mapping[str, Any] | None) -> str | None:
    """Regra do Eduardo (22/10/2026): nada pelos Correios para o Rio Grande do Sul. A frase para a
    tela quando o destino é o RS (pela UF ou pelo CEP, 90000 a 99999); None = pode."""
    if int(servico_id or 0) not in SERVICOS:
        return None
    d = dict(destinatario or {})
    cep = so_digitos(d.get("postal_code"))
    no_rs = str(d.get("state_abbr") or "").strip().upper() == "RS" or (
        len(cep) == 8 and cep[0] == "9"
    )
    if not no_rs:
        return None
    return "Nada vai pelos Correios para o Rio Grande do Sul (regra da empresa): não dá para fazer."


# ─── Corpos das chamadas ─────────────────────────────────────────────────────────────────────────
def corpo_cotacao(envio: Any) -> dict[str, Any]:
    """POST /shipment/calculate com a caixa do envio como UM produto (o seguro é o valor declarado)
    e só o serviço escolhido."""
    return {
        "from": {"postal_code": so_digitos((envio.remetente or {}).get("postal_code"))},
        "to": {"postal_code": so_digitos((envio.destinatario or {}).get("postal_code"))},
        "products": [
            {
                "id": "caixa",
                "width": int(envio.largura),
                "height": int(envio.altura),
                "length": int(envio.comprimento),
                "weight": float(envio.peso),
                "insurance_value": float(envio.valor_declarado),
                "quantity": 1,
            }
        ],
        "options": {"receipt": False, "own_hand": False},
        "services": str(int(envio.servico_id)),
    }


def _endereco(d: Mapping[str, Any]) -> dict[str, Any]:
    doc = so_digitos(d.get("document"))
    cnpj = so_digitos(d.get("company_document"))
    if not cnpj and len(doc) == 14:
        doc, cnpj = "", doc
    out = {
        "name": str(d.get("name") or "").strip()[:100],
        "phone": so_digitos(d.get("phone")) or None,
        "email": str(d.get("email") or "").strip() or None,
        "document": doc or None,
        "company_document": cnpj or None,
        "state_register": str(d.get("state_register") or "").strip() or None,
        "address": str(d.get("address") or "").strip()[:150],
        "complement": str(d.get("complement") or "").strip()[:100] or None,
        "number": str(d.get("number") or "").strip()[:20] or "S/N",
        "district": str(d.get("district") or "").strip()[:100],
        "city": str(d.get("city") or "").strip()[:100],
        "state_abbr": str(d.get("state_abbr") or "").strip().upper()[:2],
        "country_id": "BR",
        "postal_code": so_digitos(d.get("postal_code")),
    }
    return {k: v for k, v in out.items() if v is not None}


def _remetente(d: Mapping[str, Any] | None) -> dict[str, Any]:
    """O remetente como o Bling manda: um documento só (o CPF e, sem ele, o CNPJ) e sem inscrição
    estadual (o Melhor Envio não a aceita no envio não comercial)."""
    d = dict(d or {})
    doc = so_digitos(d.get("document")) or so_digitos(d.get("company_document"))
    return _endereco({**d, "document": doc, "company_document": "", "state_register": ""})


def corpo_carrinho(envio: Any) -> dict[str, Any]:
    """POST /api/v2/me/cart: um volume (o Correios não aceita vários num pedido), o seguro = valor
    declarado e, como o Bling faz ("com base igual a do bling", dono, 14/12/2026; visto em 3 envios
    da kia), envio NÃO comercial, sem a nota: `invoice` nem aparece. As tags dizem de qual pedido é
    a etiqueta, no mesmo formato que o Bling grava: é por elas que a Conciliação acha o frete pago
    (conciliacao_melhor_envio.etiquetas) e os Chamados do Melhor Envio acham o pedido."""
    produtos = [
        {
            "name": str(p.get("name") or "Produto")[:100],
            "quantity": str(max(1, int(dec(p.get("quantity")) or 1))),
            "unitary_value": str(reais(dec(p.get("unitary_value")) or Decimal("0"))),
        }
        for p in (envio.produtos or [])
    ]
    tags = [{"tag": str(envio.pedido_bling), "url": "mi:reference_code"}]
    if envio.pedido_marketplace:
        tags.append({"tag": str(envio.pedido_marketplace), "url": "mi:marketplace_code"})
    return {
        "service": int(envio.servico_id),
        "from": _remetente(envio.remetente),
        "to": _endereco(envio.destinatario or {}),
        "products": produtos,
        "volumes": [
            {
                "height": int(envio.altura),
                "width": int(envio.largura),
                "length": int(envio.comprimento),
                "weight": float(envio.peso),
            }
        ],
        "options": {
            "insurance_value": float(envio.valor_declarado),
            "receipt": False,
            "own_hand": False,
            "reverse": False,
            "non_commercial": True,
            "platform": "DaVinci",
            "tags": tags,
        },
    }


# ─── Leitura das respostas ───────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class CotacaoServico:
    preco: Decimal
    prazo_dias: int | None
    nome: str


def cotacao_do_servico(payload: object, servico_id: int) -> CotacaoServico:
    """A cotação do serviço pedido na resposta do /calculate; erro do ME vira EtapaError."""
    itens = payload if isinstance(payload, list) else [payload] if isinstance(payload, dict) else []
    for item in itens:
        if not isinstance(item, dict):
            continue
        try:
            sid = int(item.get("id"))
        except (TypeError, ValueError):
            continue
        if sid != int(servico_id):
            continue
        if item.get("error"):
            raise EtapaError("cotacao_recusada", f"O Melhor Envio não cotou: {item['error']}", 422)
        preco = dec(item.get("custom_price")) or dec(item.get("price"))
        if preco is None or preco <= 0:
            raise EtapaError("cotacao_sem_preco", "O Melhor Envio não devolveu o preço.", 422)
        prazo = item.get("custom_delivery_time") or item.get("delivery_time")
        if isinstance(prazo, dict):
            prazo = prazo.get("max") or prazo.get("days")
        try:
            prazo_dias = int(prazo) if prazo is not None else None
        except (TypeError, ValueError):
            prazo_dias = None
        empresa = item.get("company") if isinstance(item.get("company"), dict) else {}
        nome = " - ".join(
            x for x in (str(item.get("name") or ""), str(empresa.get("name") or "")) if x
        )
        return CotacaoServico(
            preco=reais(preco), prazo_dias=prazo_dias, nome=nome or SERVICOS.get(sid, str(sid))
        )
    raise EtapaError("cotacao_sem_servico", "O Melhor Envio não devolveu este serviço.", 422)


def ler_carrinho(payload: object) -> tuple[str, str | None, Decimal | None]:
    if not isinstance(payload, dict) or not _ME_ID.match(str(payload.get("id") or "")):
        raise EtapaError("carrinho_sem_id", "O Melhor Envio não devolveu o envio do carrinho.", 502)
    return (
        str(payload["id"]),
        (str(payload.get("protocol") or "") or None),
        reais(dec(payload.get("price"))),
    )


def ler_compra(payload: object, me_id: str) -> str | None:
    """O id da compra, conferindo que o envio está nela. Sem o envio na compra → EtapaError."""
    compra = payload.get("purchase") if isinstance(payload, dict) else None
    if not isinstance(compra, dict):
        raise EtapaError("compra_sem_resposta", "O Melhor Envio não confirmou a compra.", 502)
    pedidos = compra.get("orders") if isinstance(compra.get("orders"), list) else []
    if pedidos and not any(isinstance(o, dict) and str(o.get("id")) == me_id for o in pedidos):
        raise EtapaError("compra_sem_envio", "A compra do Melhor Envio não trouxe este envio.", 502)
    return str(compra.get("id") or "") or None


def ler_por_envio(payload: object, me_id: str) -> dict[str, Any]:
    """As respostas do generate/tracking/cancel vêm por id do envio."""
    if isinstance(payload, dict) and isinstance(payload.get(me_id), dict):
        return payload[me_id]
    return {}


# ─── A consulta da etiqueta (o que o Melhor Envio sabe dela) ─────────────────────────────────────
@dataclass(frozen=True)
class SituacaoNoMe:
    """None em `paga` = não deu para saber; `existe` False = o Melhor Envio não tem a etiqueta."""

    paga: bool | None = None
    gerada: bool = False
    cancelada: bool = False
    existe: bool | None = None


_STATUS_PAGOS = frozenset(
    {"released", "generated", "posted", "delivered", "undelivered", "not_delivered", "suspended"}
)
_JA_PAGA = re.compile(r"já\s+fo(?:i|ram)\s+pag", re.IGNORECASE)


def ler_situacao(payload: object, me_id: str) -> SituacaoNoMe:
    """GET /api/v2/me/orders/{id}: paga (tem `paid_at` ou um status de depois do pagamento),
    gerada e cancelada. Outro envio ou resposta estranha → não deu para saber."""
    if not isinstance(payload, dict) or str(payload.get("id") or "") != me_id:
        return SituacaoNoMe()
    status = str(payload.get("status") or "").strip().lower()
    paga: bool | None = None
    if payload.get("paid_at") or status in _STATUS_PAGOS:
        paga = True
    elif status == "pending":
        paga = False
    return SituacaoNoMe(
        paga=paga,
        gerada=bool(payload.get("generated_at")),
        cancelada=bool(payload.get("canceled_at")) or status in ("canceled", "cancelled"),
        existe=True,
    )


def mensagem_do_me(corpo: object) -> str:
    """A mensagem de erro do Melhor Envio, curta (o corpo vem em formatos diferentes)."""
    if isinstance(corpo, dict):
        frase = next(
            (
                v.strip()
                for v in (corpo.get("message"), corpo.get("error"))
                if isinstance(v, str) and v.strip()
            ),
            "",
        )
        erros = corpo.get("errors") or corpo.get("error")
        motivos = ""
        if isinstance(erros, dict):
            partes = []
            for k, v in erros.items():
                txt = v[0] if isinstance(v, list) and v else v
                partes.append(f"{k}: {txt}")
            motivos = "; ".join(partes)
        if frase or motivos:
            # O motivo de verdade vem em `errors` ("The given data was invalid." sozinho não diz).
            return (f"{frase} ({motivos})" if frase and motivos else frase or motivos)[:300]
    if isinstance(corpo, str) and corpo.strip():
        return corpo.strip()[:300]
    return "sem mensagem"


def texto_da_falha(exc: Exception) -> str:
    """A falha da chamada na frase que a tela mostra."""
    if isinstance(exc, SemRespostaError):
        return "O Melhor Envio não respondeu a tempo."
    if isinstance(exc, me.MelhorEnvioApiError):
        return f"O Melhor Envio recusou ({exc.status}): {exc.body}"
    return getattr(exc, "message", None) or type(exc).__name__


# ─── Autorização ─────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Decisao:
    libera: bool
    motivo: str  # DENTRO | ACIMA_ADMIN | SEM_PROJETADO_ADMIN | acima_do_projetado | sem_projetado
    texto: str


def decidir_autorizacao(
    frete: Decimal | None, projetado: Decimal | None, *, administrador: bool, forcar: bool
) -> Decisao:
    """A regra da NF "próprio": cabe no projetado → libera. Fora dele, só o administrador que
    pediu para autorizar assim mesmo (`forcar`)."""
    if frete is None:
        return Decisao(False, "sem_cotacao", "Cote o frete antes de autorizar.")
    if projetado is not None and frete <= projetado:
        return Decisao(True, DENTRO, MOTIVOS[DENTRO])
    motivo_admin = ACIMA_ADMIN if projetado is not None else SEM_PROJETADO_ADMIN
    if administrador and forcar:
        return Decisao(True, motivo_admin, MOTIVOS[motivo_admin])
    if projetado is None:
        return Decisao(
            False,
            "sem_projetado",
            "O pedido não tem frete lançado para comparar: só o administrador autoriza.",
        )
    return Decisao(
        False,
        "acima_do_projetado",
        f"O frete ({em_reais(frete)}) passou do projetado ({em_reais(projetado)}): "
        "só o administrador autoriza.",
    )


# ─── O que a tela pode fazer em cada etapa ───────────────────────────────────────────────────────
def acoes(envio: Any | None) -> list[str]:
    """As ações possíveis agora (a tela mostra só estes botões; o servidor confere de novo)."""
    if envio is None:
        return ["salvar", "cotar"]
    s = envio.status
    if s == CANCELADO:
        return []
    out: list[str] = []
    if s in (RASCUNHO, COTADO, AUTORIZADO):
        out += ["salvar", "cotar"]
    if s == COTADO:
        out.append("autorizar")
    if s == AUTORIZADO:
        out.append("carrinho")
    if s == NO_CARRINHO:
        out.append("comprar")
    if s == COMPRADO:
        out.append("gerar")
    if s in (ETIQUETA_GERADA, IMPRESSA, POSTADO):
        out += ["imprimir", "rastreio"]
    # Com o rastreio (que já vem no Imprimir) também: quem sabe se a etiqueta foi postada é o
    # Melhor Envio, e ele recusa.
    out.append("cancelar")
    return out


def exigir(envio: Any | None, acao: str) -> None:
    if acao not in acoes(envio):
        nome = NOMES.get(getattr(envio, "status", RASCUNHO), "")
        raise EtapaError(
            "etapa_fora_de_ordem",
            f"Não dá para {ACOES_NOMES.get(acao, acao)} com o envio em “{nome}”.",
        )


ACOES_NOMES = {
    "salvar": "salvar",
    "cotar": "cotar",
    "autorizar": "autorizar",
    "carrinho": "pôr no carrinho",
    "comprar": "comprar a etiqueta",
    "gerar": "gerar a etiqueta",
    "imprimir": "imprimir",
    "rastreio": "buscar o rastreio",
    "cancelar": "cancelar",
}


def registrar(envio: Any, etapa: str, quem: str | None, detalhe: str | None = None) -> None:
    historico = list(envio.historico or [])
    historico.append(
        {
            "etapa": etapa,
            "quando": agora().replace(microsecond=0).isoformat(),
            "quem": quem or "—",
            **({"detalhe": detalhe[:300]} if detalhe else {}),
        }
    )
    envio.historico = historico[-60:]


# ─── Cliente das rotas de etiqueta ───────────────────────────────────────────────────────────────
class MelhorEnvioEtiquetas:
    """As chamadas da etiqueta. `transport` só nos testes (httpx.MockTransport)."""

    def __init__(
        self, token: str, *, sandbox: bool, transport: httpx.AsyncBaseTransport | None = None
    ):
        self.token = (token or "").strip()
        self.sandbox = sandbox
        self.transport = transport

    @property
    def ambiente(self) -> str:
        return "sandbox" if self.sandbox else "producao"

    @property
    def base_url(self) -> str:
        return me.ME_BASE_SANDBOX if self.sandbox else me.ME_BASE_PROD

    async def _pedir(self, metodo: str, caminho: str, corpo: Any = None) -> Any:
        if not self.token:
            raise me.MelhorEnvioConfigError("melhor_envio_token_missing")
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": _UA,
        }
        try:
            async with httpx.AsyncClient(timeout=40, transport=self.transport) as cli:
                r = await cli.request(
                    metodo, f"{self.base_url}{caminho}", headers=headers, json=corpo
                )
        except httpx.HTTPError as exc:
            logger.warning("melhor_envio_sem_resposta", caminho=caminho, erro=type(exc).__name__)
            raise SemRespostaError(0, type(exc).__name__) from exc
        try:
            dados: Any = r.json() if r.content else {}
        except ValueError:
            dados = r.text[:500]
        if r.status_code // 100 != 2:
            logger.warning("melhor_envio_etiqueta_falhou", caminho=caminho, status=r.status_code)
            raise me.MelhorEnvioApiError(r.status_code, mensagem_do_me(dados))
        return dados

    async def cotar(self, corpo: dict) -> Any:
        return await self._pedir("POST", "/api/v2/me/shipment/calculate", corpo)

    async def carrinho(self, corpo: dict) -> Any:
        return await self._pedir("POST", "/api/v2/me/cart", corpo)

    async def tirar_do_carrinho(self, me_id: str) -> Any:
        return await self._pedir("DELETE", f"/api/v2/me/cart/{me_id}")

    async def comprar(self, me_id: str) -> Any:
        return await self._pedir("POST", "/api/v2/me/shipment/checkout", {"orders": [me_id]})

    async def situacao(self, me_id: str) -> SituacaoNoMe:
        """O que o Melhor Envio diz da etiqueta agora (só leitura). Nunca levanta."""
        try:
            return ler_situacao(await self._pedir("GET", f"/api/v2/me/orders/{me_id}"), me_id)
        except me.MelhorEnvioApiError as exc:
            return SituacaoNoMe(existe=False if exc.status == 404 else None)
        except me.MelhorEnvioConfigError:
            return SituacaoNoMe()

    async def comprar_conferindo(self, me_id: str) -> tuple[str | None, bool]:
        """Compra e devolve (id da compra, se foi preciso conferir). Se o Melhor Envio demora,
        dá erro ou responde estranho, o dinheiro pode já ter saído: pergunta a ele antes de dizer
        que falhou. Paga → vale como comprada. Sem como saber → EtapaError "compra_incerta"."""
        try:
            return ler_compra(await self.comprar(me_id), me_id), False
        except (me.MelhorEnvioApiError, EtapaError) as exc:
            visto = await self.situacao(me_id)
            if visto.cancelada:
                raise EtapaError(
                    "compra_cancelada",
                    "Esta etiqueta está cancelada no Melhor Envio: cancele este envio aqui e "
                    "faça outro.",
                    409,
                ) from exc
            if visto.paga or (
                visto.paga is None
                and isinstance(exc, me.MelhorEnvioApiError)
                and _JA_PAGA.search(str(exc.body))
            ):
                return None, True
            recusa_clara = isinstance(exc, me.MelhorEnvioApiError) and 400 <= exc.status < 500
            if visto.paga is None and not recusa_clara:
                raise EtapaError(
                    "compra_incerta",
                    f"{texto_da_falha(exc)} Não deu para saber se a compra entrou. Clique em "
                    "Comprar de novo daqui a pouco: se ela já entrou, o Melhor Envio não cobra "
                    "outra vez. Não compre esta etiqueta por outro lugar.",
                    502,
                ) from exc
            raise

    async def gerar_conferindo(self, me_id: str) -> None:
        """Gera a etiqueta; se a resposta for ruim, vale o que o Melhor Envio mostra dela."""
        try:
            r = ler_por_envio(await self.gerar(me_id), me_id)
            if r and r.get("status") is False:
                raise EtapaError(
                    "melhor_envio_erro",
                    f"O Melhor Envio não gerou a etiqueta: {r.get('message') or 'sem mensagem'}",
                    502,
                )
        except (me.MelhorEnvioApiError, EtapaError):
            if not (await self.situacao(me_id)).gerada:
                raise

    async def cancelar_conferindo(self, me_id: str, descricao: str) -> None:
        """Cancela a etiqueta comprada. Só vale com a confirmação: `canceled: true` na resposta ou
        a etiqueta cancelada no Melhor Envio. Dar por cancelada a que continua valendo deixaria
        comprar outra."""
        try:
            r = ler_por_envio(await self.cancelar(me_id, descricao), me_id)
            if not r or r.get("canceled") is not True:
                raise EtapaError(
                    "melhor_envio_erro",
                    "O Melhor Envio não confirmou o cancelamento (a etiqueta pode já ter sido "
                    "postada): ela continua valendo.",
                    502,
                )
        except (me.MelhorEnvioApiError, EtapaError):
            if not (await self.situacao(me_id)).cancelada:
                raise

    async def gerar(self, me_id: str) -> Any:
        return await self._pedir("POST", "/api/v2/me/shipment/generate", {"orders": [me_id]})

    async def imprimir(self, me_id: str) -> Any:
        # "public": o link abre sem entrar no Melhor Envio (quem imprime não tem o login de lá).
        return await self._pedir(
            "POST", "/api/v2/me/shipment/print", {"mode": "public", "orders": [me_id]}
        )

    async def baixar_pdf(self, me_id: str) -> bytes:
        """O PDF da etiqueta (GET /api/v2/me/imprimir/pdf/{id}, "Impressão de etiquetas em
        arquivo"): a resposta é o link do arquivo (ou o próprio PDF); o arquivo é baixado SEM o
        token (o link é de outro servidor). Não sendo um PDF → MelhorEnvioApiError."""
        if not self.token:
            raise me.MelhorEnvioConfigError("melhor_envio_token_missing")
        headers = {"Authorization": f"Bearer {self.token}", "User-Agent": _UA}
        async with httpx.AsyncClient(
            timeout=40, transport=self.transport, follow_redirects=True
        ) as cli:
            r = await cli.get(f"{self.base_url}/api/v2/me/imprimir/pdf/{me_id}", headers=headers)
            if r.status_code // 100 != 2:
                logger.warning("melhor_envio_pdf_falhou", status=r.status_code)
                raise me.MelhorEnvioApiError(r.status_code, mensagem_do_me(_json_ou_texto(r)))
            if not r.content.startswith(b"%PDF"):
                link = link_do_arquivo(_json_ou_texto(r))
                if not link:
                    raise me.MelhorEnvioApiError(r.status_code, "a resposta não trouxe o arquivo")
                r = await cli.get(link, headers={"User-Agent": _UA})
                if r.status_code // 100 != 2:
                    raise me.MelhorEnvioApiError(r.status_code, "o arquivo da etiqueta não abriu")
        if not r.content.startswith(b"%PDF") or len(r.content) > MAX_PDF_BYTES:
            raise me.MelhorEnvioApiError(r.status_code, "o arquivo da etiqueta não é um PDF")
        return r.content

    async def envio_do_bling(self) -> dict[str, Any] | None:
        """O envio mais recente da conta que o Bling criou (só leitura), ou None. A lista vem do
        mais novo para o mais velho, 10 por página."""
        for pagina in range(1, PAGINAS_DO_BLING + 1):
            corpo = await self._pedir("GET", f"/api/v2/me/orders?page={pagina}")
            envios = corpo.get("data") if isinstance(corpo, dict) else None
            if not isinstance(envios, list):
                raise EtapaError(
                    "melhor_envio_erro", "O Melhor Envio não devolveu a lista dos envios.", 502
                )
            if not envios:
                return None
            dele = [e for e in envios if isinstance(e, dict) and do_bling(e)]
            if dele:
                return max(dele, key=lambda e: str(e.get("created_at") or ""))
        return None

    async def saldo(self) -> Decimal:
        """O saldo da carteira do Melhor Envio (GET /api/v2/me/balance, só leitura):
        {"balance": 408.78, "reserved": 0, "debts": 0} (visto em produção, 14/12/2026)."""
        corpo = await self._pedir("GET", "/api/v2/me/balance")
        valor = dec(corpo.get("balance")) if isinstance(corpo, dict) else None
        if valor is None:
            raise EtapaError("melhor_envio_erro", "O Melhor Envio não devolveu o saldo.", 502)
        return reais(valor)

    async def rastrear(self, me_id: str) -> Any:
        return await self._pedir("POST", "/api/v2/me/shipment/tracking", {"orders": [me_id]})

    async def cancelar(self, me_id: str, descricao: str) -> Any:
        return await self._pedir(
            "POST",
            "/api/v2/me/shipment/cancel",
            {"order": {"id": me_id, "reason_id": "2", "description": descricao[:200]}},
        )


MAX_PDF_BYTES = 8 * 1024 * 1024
# Até onde procurar, na lista do Melhor Envio, um envio feito pelo Bling (100 envios).
PAGINAS_DO_BLING = 10


def do_bling(envio: Mapping[str, Any]) -> bool:
    """O envio foi criado pelo Bling: a etiqueta `mi:reference_link` aponta para o bling.com.br. A
    conta tem envios de outras lojas e feitos no site, com outros remetentes. Cancelado não vale."""
    if envio.get("canceled_at") or str(envio.get("status") or "").lower() == "canceled":
        return False
    link = etiquetas(dict(envio)).get("mi:reference_link") or ""
    try:
        host = urlsplit(link if "://" in link else f"https://{link}").hostname or ""
    except ValueError:
        return False
    return host == "bling.com.br" or host.endswith(".bling.com.br")


def remetente_do_envio(envio: Mapping[str, Any]) -> dict[str, str]:
    """O `from` de um envio do Melhor Envio com os nomes dos campos do formulário: lá o número é
    `location_number` e a cidade pode vir como texto ou dentro de um objeto, com a UF."""
    d = dict(envio.get("from") or {}) if isinstance(envio.get("from"), Mapping) else {}
    cidade, uf = d.get("city"), d.get("state_abbr")
    if isinstance(cidade, Mapping):
        estado = cidade.get("state")
        uf = uf or (estado.get("state_abbr") if isinstance(estado, Mapping) else None)
        cidade = cidade.get("city") or cidade.get("name")
    fone = so_digitos(d.get("phone"))
    cep = so_digitos(d.get("postal_code"))
    return limpar_endereco(
        {
            **d,
            "number": d.get("location_number") or d.get("number"),
            "city": cidade,
            "state_abbr": uf,
            "document": so_digitos(d.get("document")) or so_digitos(d.get("company_document")),
            "company_document": "",
            "state_register": "",
            "phone": fone[2:] if len(fone) > 11 and fone.startswith("55") else fone,
            "postal_code": cep.zfill(8) if cep else "",
        }
    )


def _json_ou_texto(r: httpx.Response) -> Any:
    try:
        return r.json() if r.content else {}
    except ValueError:
        return r.text[:500]


def link_do_arquivo(dados: Any) -> str | None:
    """O link do arquivo na resposta do "imprimir em arquivo": em produção vem numa LISTA com um
    link por envio (["https://…pdf"], visto em 14/12/2026 na 1ª etiqueta de verdade, 314361);
    também texto puro ou {"url": …}. Pedimos um envio por vez: lista com outro tamanho não serve.
    Só https."""
    if isinstance(dados, list):
        dados = dados[0] if len(dados) == 1 else None
    if isinstance(dados, dict):
        dados = dados.get("url") or dados.get("link")
    link = str(dados or "").strip().strip('"')
    return link if link.startswith("https://") else None


def codigo_correios(resposta: Mapping[str, Any]) -> str | None:
    """O rastreio dos Correios na resposta do tracking (`tracking`, senão
    `melhorenvio_tracking`). O código do próprio Melhor Envio ("ME…") não serve: nem o 17track
    nem a Amazon o conhecem."""
    for campo in ("tracking", "melhorenvio_tracking"):
        codigo = str(resposta.get(campo) or "").strip().upper()
        if _RASTREIO_CORREIOS.fullmatch(codigo):
            return codigo
    return None


# Os testes trocam por um MockTransport (nenhuma chamada de verdade sai deles).
TRANSPORTE_DE_TESTE: httpx.AsyncBaseTransport | None = None


async def cliente(session: AsyncSession) -> MelhorEnvioEtiquetas:
    """O cliente do ambiente configurado. Sandbox: só o token do `.env`. Produção: o do painel da
    Conciliação e, sem ele, o do `.env`. Sem token → MelhorEnvioConfigError (na hora de chamar)."""
    s = get_settings()
    if s.melhor_envio_sandbox:
        return MelhorEnvioEtiquetas(
            s.melhor_envio_token or "", sandbox=True, transport=TRANSPORTE_DE_TESTE
        )
    token, _ = await me.token_do_painel(session)
    return MelhorEnvioEtiquetas(
        token or s.melhor_envio_token or "", sandbox=False, transport=TRANSPORTE_DE_TESTE
    )


def ambiente_configurado() -> str:
    return "sandbox" if get_settings().melhor_envio_sandbox else "producao"


# ─── Leituras do banco do pedido ─────────────────────────────────────────────────────────────────
@dataclass
class Pedido:
    numero: str
    pedido_marketplace: str | None
    data: datetime | None
    situacao: str | None
    store_info_id: Any
    conta: str | None
    plataforma: str | None
    destinatario: dict[str, Any]
    documento: str | None
    produtos: list[dict[str, Any]]
    skus: list[str]
    total: Decimal | None
    frete_lancado: Decimal | None


async def ler_pedido(session: AsyncSession, numero: str) -> Pedido | None:
    """O pedido (uma linha por item no espelho do Bling): conta, destinatário e produtos."""
    from app.models import BlingOrder, SituacaoBling, StoreInfo

    linhas = (
        await session.execute(
            select(
                BlingOrder,
                StoreInfo.id,
                StoreInfo.account_name,
                StoreInfo.platform,
                SituacaoBling.nome,
            )
            .outerjoin(StoreInfo, StoreInfo.bling_store_id == BlingOrder.loja)
            .outerjoin(SituacaoBling, cast(SituacaoBling.id, Text) == BlingOrder.situacao)
            .where(BlingOrder.numero == numero, BlingOrder.situacao.is_distinct_from("excluido"))
            .order_by(BlingOrder.item_index, StoreInfo.archived_at.is_(None).desc())
        )
    ).all()
    if not linhas:
        return None
    bo, si_id, conta, plataforma, situacao = linhas[0]
    vistos: set[Any] = set()
    produtos: list[dict[str, Any]] = []
    skus: list[str] = []
    for linha in linhas:
        b = linha[0]
        if b.item_index in vistos:
            continue
        vistos.add(b.item_index)
        qtd = int(b.item_quantidade or 1)
        valor = dec(b.itemvalor) or Decimal("0")
        produtos.append(
            {
                "name": (b.item_descricao or b.item_codigo or "Produto")[:100],
                "quantity": max(1, qtd),
                "unitary_value": str(reais(valor)),
            }
        )
        if b.item_codigo:
            skus.append(str(b.item_codigo))
    doc = so_digitos(bo.documento_destinatario)
    destinatario = {
        "name": (bo.nome_destinatario or "").strip(),
        "document": doc if len(doc) == 11 else "",
        "company_document": doc if len(doc) == 14 else "",
        "postal_code": so_digitos(bo.cep_destino),
        "address": (bo.endereco_destino or "").strip(),
        "number": (bo.numero_destino or "").strip(),
        "complement": (bo.complemento_destino or "").strip(),
        "district": (bo.bairro_destino or "").strip(),
        "city": (bo.cidade_destino or "").strip(),
        "state_abbr": (bo.uf_destino or "").strip().upper(),
        "phone": "",
        "email": "",
    }
    return Pedido(
        numero=numero,
        pedido_marketplace=(bo.numeroloja or "").strip() or None,
        data=bo.data,
        situacao=situacao,
        store_info_id=si_id,
        conta=conta,
        plataforma=plataforma,
        destinatario=destinatario,
        documento=doc or None,
        produtos=produtos,
        skus=skus,
        total=reais(dec(bo.total)),
        frete_lancado=reais(dec(bo.custofrete)),
    )


@dataclass(frozen=True)
class NotaDoPedido:
    chave: str
    numero: str | None
    emitente: str | None
    # Achada só pelo CPF/CNPJ do cliente: pode ser a nota de outra compra dele.
    pelo_documento: bool = False


async def nota_do_pedido(session: AsyncSession, pedido: Pedido) -> NotaDoPedido | None:
    """A NF do pedido nas notas espelhadas das contas de emissão (Pós Vendas): primeiro pelo nº do
    pedido na plataforma no complemento (como o Pós Vendas casa), depois a DANFE guardada do próprio
    pedido e, por último, pelo CPF/CNPJ do cliente emitida a partir do dia do pedido (pode ser de
    outra compra dele). Só nota com chave e não cancelada."""
    from app.models import BlingNota, BlingNotaEmitida

    base = (
        select(
            BlingNotaEmitida.chave_acesso,
            BlingNotaEmitida.numero,
            BlingNota.emitente,
        )
        .join(BlingNota, BlingNota.id == BlingNotaEmitida.conta_id)
        .where(
            BlingNotaEmitida.chave_acesso.is_not(None),
            func.length(BlingNotaEmitida.chave_acesso) == 44,
            BlingNotaEmitida.situacao.is_distinct_from(2),  # 2 = cancelada no Bling
        )
        .order_by(BlingNotaEmitida.data_emissao.desc().nulls_last())
        .limit(1)
    )
    linha = None
    if pedido.pedido_marketplace:
        linha = (
            await session.execute(
                base.where(BlingNotaEmitida.complemento == pedido.pedido_marketplace)
            )
        ).first()
    if linha is None:
        da_danfe = await nota_da_danfe(session, pedido.numero)
        if da_danfe is not None:
            return da_danfe
    pelo_documento = linha is None
    if linha is None and pedido.documento:
        desde = (pedido.data or agora()) - timedelta(days=1)
        linha = (
            await session.execute(
                base.where(
                    BlingNotaEmitida.cpf_dest == pedido.documento,
                    BlingNotaEmitida.data_emissao >= desde.replace(tzinfo=None),
                )
            )
        ).first()
    if linha is None:
        return None
    return NotaDoPedido(
        chave=linha[0],
        numero=linha[1],
        emitente=linha[2],
        pelo_documento=pelo_documento,
    )


def chave_valida(chave: str) -> bool:
    """44 números de uma NF-e: estado e mês que existem, modelo 55 e o dígito verificador certo
    (módulo 11)."""
    if not _CHAVE_NF.match(chave) or chave[20:22] != "55":
        return False
    if chave[:2] not in _UFS_IBGE or not "01" <= chave[4:6] <= "12":
        return False
    soma = sum(int(d) * (2 + i % 8) for i, d in enumerate(reversed(chave[:43])))
    resto = soma % 11
    return int(chave[43]) == (0 if resto < 2 else 11 - resto)


def chave_no_texto(texto: str) -> str | None:
    """A chave de acesso impressa na DANFE: 44 números, inteiros ou em 11 grupos de 4
    ("3526 1267 …"). Fica a 1ª que é chave de NF-e válida; número vizinho (nº da nota, CNPJ,
    telefone) que se junte à chave não passa na conferência do estado, do mês e do dígito."""
    for achado in _CHAVE_IMPRESSA.finditer(texto or ""):
        chave = _DIGITOS.sub("", achado.group(1))
        if chave_valida(chave):
            return chave
    return None


async def nota_da_danfe(session: AsyncSession, numero: str) -> NotaDoPedido | None:
    """14/12: a cópia das notas do Bling (Pós Vendas) parou em 18/11 e não tem a conta do 104;
    a DANFE simplificada que a rotina sobe pro DaVinci (`nf_etiqueta_arquivo.nf_pdf`) tem a
    chave impressa. Dela saem o nº da nota e o CNPJ do emitente (estão dentro da chave)."""
    from app.models import NfEtiquetaArquivo

    pdf = (
        await session.execute(
            select(NfEtiquetaArquivo.nf_pdf).where(NfEtiquetaArquivo.pedido_bling == numero)
        )
    ).scalar_one_or_none()
    if not pdf:
        return None
    try:
        import pymupdf

        with pymupdf.open(stream=pdf, filetype="pdf") as doc:
            texto = "\n".join(pagina.get_text() for pagina in doc)
    except Exception as e:  # noqa: BLE001 — PDF que não abre = sem chave (só informação na tela)
        logger.warning("melhor_envio_danfe_ilegivel", pedido=numero, erro=str(e)[:120])
        return None
    chave = chave_no_texto(texto)
    if chave is None:
        return None
    cnpj = chave[6:20]
    return NotaDoPedido(
        chave=chave,
        numero=str(int(chave[25:34])),
        emitente=f"CNPJ {cnpj[:2]}.{cnpj[2:5]}.{cnpj[5:8]}/{cnpj[8:12]}-{cnpj[12:]}, lida da DANFE",
    )


def frete_projetado(pedido: Pedido) -> tuple[Decimal | None, str | None]:
    """O frete projetado do envio próprio: o "Frete lançado" do pedido (o `custoFrete` do Bling, o
    mesmo do Raio-X da Margem), que já muda por estado. Escolha do Eduardo em 14/12/2026: na Tabela
    de Preços o frete do Celular na Amazon é R$ 0,00 e o painel nunca achava o projetado."""
    if pedido.frete_lancado is None or pedido.frete_lancado <= 0:
        return None, "O pedido está sem frete lançado: não há frete projetado para comparar."
    return pedido.frete_lancado, None


async def remetente_padrao(session: AsyncSession) -> dict[str, Any]:
    """O remetente dos envios: um só para todas as contas, como no Bling, seja qual for a empresa
    da nota (dono, 14/12/2026). Vazio quando ninguém cadastrou."""
    from app.models import MelhorEnvioRemetente

    row = await session.get(MelhorEnvioRemetente, "padrao")
    return dict(row.dados or {}) if row is not None else {}


async def envio_vivo(session: AsyncSession, numero: str) -> Any | None:
    from app.models import MelhorEnvioEnvio

    return (
        await session.execute(
            select(MelhorEnvioEnvio).where(
                MelhorEnvioEnvio.pedido_bling == numero, MelhorEnvioEnvio.cancelado_em.is_(None)
            )
        )
    ).scalar_one_or_none()


def limpar_endereco(dados: Mapping[str, Any] | None) -> dict[str, str]:
    """Só os campos conhecidos, em texto, aparados (o que a tela manda e o que fica gravado)."""
    campos = (
        "name",
        "document",
        "company_document",
        "state_register",
        "phone",
        "email",
        "postal_code",
        "address",
        "number",
        "complement",
        "district",
        "city",
        "state_abbr",
    )
    d = dict(dados or {})
    out = {c: str(d.get(c) or "").strip()[:150] for c in campos}
    out["postal_code"] = so_digitos(out["postal_code"])
    out["document"] = so_digitos(out["document"])
    out["company_document"] = so_digitos(out["company_document"])
    out["phone"] = so_digitos(out["phone"])
    out["state_abbr"] = out["state_abbr"].upper()[:2]
    return out


def numeros_unicos(numeros: Sequence[str]) -> list[str]:
    return sorted({n.strip() for n in numeros if re.fullmatch(r"[0-9]{1,20}", n.strip() or "")})
