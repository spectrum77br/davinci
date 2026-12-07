"""O Disponível do ERP em LOTE, por código e por número (M-549, 06/12/2026).

Uma leitura só (GET /api/erp-local/estoque-consulta?situacao=todas, pela rede interna, como a
Consulta do Estoque) traz o Disponível de cada código do ERP: o mesmo número da coluna Estoque do
Produtos 2 e do painel do produto (erp_local/stock_consult → core.available_total = Físico −
Reservado dos depósitos que contam no total — geral, retornos…; kit = o que as peças montam). Os
ativos E os inativos; nunca os excluídos nem os serviços.

Quem usa:
  * a regra da queima de estoque (services/vendas_queima, M-549): o Disponível do NÚMERO;
  * a coluna Estoque da tela Vendas (M-548) pode ler daqui o Disponível de cada código
    (`ler_saldos`) e somar pela mesma ligação número/tag (`por_numero`).

O NÚMERO é a chave do interruptor Vendas (`produto_regras.sku_base`): o código sem a tag de envio,
em minúsculas, pela lista "Tag de envio" de Cadastros (services/produto_regras.base_valida) —
z2832 e z2832.sp são o número z2832; b001.12.sp é b001.12 (tamanho não é tag); o kit tem o dele.

DISPONÍVEL DO NÚMERO (`DisponivelNumero.total`):
  * a soma dos códigos SIMPLES do número (ativos ou não, de qualquer tag, todos os depósitos do
    total); número só de kit Composto: a soma dos kits dele. Nunca soma kit e peça juntos.
  * Desconhecido = o ERP não sabe o saldo do código ("—" no painel; ex.: estoque ainda não
    conferido na origem). Saldo 0, mesmo sem movimentação nenhuma, é 0 (conhecido). Com algum
    código desconhecido: se os conhecidos somam > 0, vale essa soma (> 0); senão, o número todo é
    desconhecido (None).
  * Disponível negativo (o Reservado da M-540 acima do Físico) entra como está.
ERP sem resposta, resposta que não dá para ler ou ERP de antes da M-549 (sem os inativos):
`ErpSemRespostaError` — quem chama não decide nada com um número velho ou pela metade.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from app.services import estoque_movimentacao as mov
from app.services.produto_composicao import ordem_natural
from app.services.produto_regras import base_valida

ROTA = "/api/erp-local/estoque-consulta"
# O ERP com a M-549 responde "situacoes": "todas" (erp_local/stock_consult.TODAS).
TODAS = "todas"
PARAMS = {"situacao": TODAS}
SITUACOES = {"active": True, "inactive": False}
EXCLUIDO = "deleted"


class ErpSemRespostaError(Exception):
    """O Disponível do ERP não pôde ser lido inteiro (fora do ar, resposta ruim, ERP antigo)."""


@dataclass(frozen=True)
class SaldoCodigo:
    """Um código do ERP: `disponivel` None = desconhecido ("—")."""

    sku: str
    kit: bool
    ativo: bool
    disponivel: Decimal | None


def numero_texto(d: Decimal | None) -> str:
    """O número para gente: 1782, -1, 0,5; desconhecido = "—"."""
    if d is None:
        return "—"
    if d == d.to_integral_value():
        return str(int(d))
    return format(d.normalize(), "f").replace(".", ",")


@dataclass(frozen=True)
class DisponivelNumero:
    """O Disponível de um número: `partes` = (código, Disponível) que entram na soma (os Simples;
    só kit: os kits), em ordem natural; `kit` = o número só tem kit."""

    numero: str
    kit: bool
    partes: tuple[tuple[str, Decimal | None], ...]

    @property
    def desconhecidos(self) -> tuple[str, ...]:
        return tuple(s for s, d in self.partes if d is None)

    @property
    def conhecido(self) -> Decimal:
        return sum((d for _, d in self.partes if d is not None), Decimal(0))

    @property
    def total(self) -> Decimal | None:
        """O Disponível do número; None = desconhecido (não decide nada)."""
        if not self.partes:
            return None
        if self.desconhecidos and self.conhecido <= 0:
            return None
        return self.conhecido

    @property
    def texto(self) -> str:
        """ "z2815 0" ou "a001.cd 200 + a001.ci 414 = 614" (desconhecido: "—")."""
        partes = " + ".join(f"{s} {numero_texto(d)}" for s, d in self.partes)
        if len(self.partes) == 1:
            return partes
        return f"{partes} = {numero_texto(self.total)}"


def _decimal(v: object) -> Decimal | None:
    if v is None:
        return None
    try:
        d = Decimal(str(v))
    except (InvalidOperation, TypeError, ValueError):
        raise ErpSemRespostaError(f"O ERP mandou um Disponível que não é número: {v!r}.") from None
    if not d.is_finite():
        raise ErpSemRespostaError(f"O ERP mandou um Disponível que não é número: {v!r}.")
    return d


def ler_resposta(dados: object) -> list[SaldoCodigo]:
    """A resposta do ERP → os saldos. PURA. Sem a marca "todas" (ERP de antes da M-549, que só
    manda os ativos) ou com algo que não dá para ler: ErpSemRespostaError. O excluído fica fora;
    uma situação que não conhecemos (nem ativo, nem inativo, nem excluído) entra como DESCONHECIDA
    (Disponível None): tirar o código da soma faria o número parecer sem peça."""
    if not isinstance(dados, dict) or dados.get("situacoes") != TODAS:
        raise ErpSemRespostaError(
            "O ERP respondeu sem os produtos inativos (o serviço erp é de antes da M-549: refazer "
            "o contêiner erp)."
        )
    produtos = dados.get("produtos")
    if not isinstance(produtos, list):
        raise ErpSemRespostaError("O ERP respondeu sem a lista de produtos.")
    out: list[SaldoCodigo] = []
    for p in produtos:
        if not isinstance(p, dict) or not isinstance(p.get("sku"), str):
            raise ErpSemRespostaError("O ERP respondeu um produto sem código.")
        situacao = p.get("situacao")
        if situacao == EXCLUIDO:
            continue  # excluído (o ERP já não manda)
        conhecida = situacao in SITUACOES
        out.append(
            SaldoCodigo(
                sku=p["sku"].strip(),
                kit=p.get("kit") is True,
                ativo=SITUACOES.get(situacao, False),
                # Situação que não conhecemos: o saldo dela não decide nada (nem conta 0).
                disponivel=_decimal(p.get("disponivel")) if conhecida else None,
            )
        )
    return out


async def ler_saldos() -> list[SaldoCodigo]:
    """O Disponível de todos os códigos do ERP, numa leitura (só leitura). ErpSemRespostaError: o
    ERP não respondeu, ou respondeu o que não dá para usar."""
    try:
        dados = await mov.ler_erp(ROTA, PARAMS)
    except mov.ErpForaError:
        raise ErpSemRespostaError("O ERP não respondeu ao Disponível dos produtos.") from None
    return ler_resposta(dados)


def por_numero(saldos: Iterable[SaldoCodigo], tags: Sequence[str]) -> dict[str, DisponivelNumero]:
    """O Disponível de cada número (a chave do interruptor Vendas). PURA. Código que não serve de
    chave (base_valida None) fica fora."""
    grupos: dict[str, list[SaldoCodigo]] = defaultdict(list)
    for s in saldos:
        base = base_valida(s.sku, tags)
        if base:
            grupos[base].append(s)
    out: dict[str, DisponivelNumero] = {}
    for numero, codigos in grupos.items():
        simples = [c for c in codigos if not c.kit]
        usar = simples or codigos
        out[numero] = DisponivelNumero(
            numero=numero,
            kit=not simples,
            partes=tuple(
                (c.sku, c.disponivel) for c in sorted(usar, key=lambda c: ordem_natural(c.sku))
            ),
        )
    return out
