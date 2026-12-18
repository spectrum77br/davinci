"""M-865 (Prévia 153, parte D, 14/12/2026): as regras do Financeiro por tabela, editáveis na tela.

"Essa funcionalidade de contas vai ter em outras tabelas": cada tabela que lança uma conta a pagar
pelo botão Financeiro tem a regra dela, um campo por linha do mapa `TABELAS`:
- "manutencao" (Pedidos › Manutenção): prazo de 30 dias; no prazo + R$ 10,00, fora − R$ 10,00;
- "devolucao" (Pedidos › Devolução, M-867): R$ 12,00 por pedido.
Tabela nova = uma linha no mapa. A Conferência do Estoque (M-870), com um valor por armazém, tem a
regra e a janela dela (services/conferencia_financeiro), guardadas do mesmo jeito.

Guardado em `configuracoes_seguras` (como o % do imposto do Consórcio, M-804): a chave
"financeiro_regras:<tabela>", a regra no `detalhe` (o dinheiro em texto, "10.00", para o JSON
guardar o número exato), nada cifrado. Sem a linha vale o padrão daqui; ler não grava. O Histórico é
o do gatilho da tabela. A rota (routers/financeiro_regras.py) é só do administrador e faz o
commit.

M-1105 (Financeiro fase 3, 18/12/2026): a regra mora na Regra de lançamento (`financeiro_juncoes`,
coluna `regra` da junção com a mesma chave; services/financeiro_juncoes). As rotas de antes
respondem igual. Sem a tabela no banco (o código sobe antes da migration 0703), lê e grava em
`configuracoes_seguras`, como antes.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ConfiguracaoSegura, User
from app.services import financeiro_juncoes as juncoes
from app.services.financeiro_lancar import recusa
from app.services.quem_fez import nome_do_usuario

CHAVE = "financeiro_regras:"
DIAS_MAX = 3650
DINHEIRO_MAX = Decimal("99999999.99")
CENTAVO = Decimal("0.01")


def _dias(valor: Any, rotulo: str) -> int:
    """Um inteiro de 1 a 3.650 (30 ou 30.0; nunca "30", 1,5 nem verdadeiro/falso)."""
    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)
    if isinstance(valor, bool) or not isinstance(valor, int) or not 1 <= valor <= DIAS_MAX:
        raise recusa("regra_invalida", f"{rotulo}: digite um número inteiro de 1 a 3650.", 422)
    return valor


def _dinheiro(valor: Any, rotulo: str) -> Decimal:
    """Zero ou mais, com até 2 casas (10, 10.5 ou "10.00"). O sinal é da conta, não do valor."""
    erro = recusa("regra_invalida", f"{rotulo}: digite um valor em R$, zero ou mais.", 422)
    if isinstance(valor, bool) or not isinstance(valor, int | float | str | Decimal):
        raise erro
    try:
        d = Decimal(str(valor).strip())
        if not d.is_finite() or not 0 <= d <= DINHEIRO_MAX or d != d.quantize(CENTAVO):
            raise erro
    except InvalidOperation:
        raise erro from None
    return abs(d).quantize(CENTAVO)


@dataclass(frozen=True)
class Campo:
    rotulo: str
    padrao: Any
    conferir: Callable[[Any, str], Any]


TABELAS: Mapping[str, Mapping[str, Campo]] = {
    "manutencao": {
        "prazo_dias": Campo("Prazo (dias)", 30, _dias),
        "no_prazo": Campo("No prazo", Decimal("10.00"), _dinheiro),
        "fora_prazo": Campo("Fora do prazo", Decimal("10.00"), _dinheiro),
    },
    "devolucao": {
        "valor_pedido": Campo("Valor por pedido", Decimal("12.00"), _dinheiro),
    },
}


def _campos(tabela: str) -> Mapping[str, Campo]:
    campos = TABELAS.get(tabela)
    if campos is None:
        raise recusa("tabela_desconhecida", "Esta tabela não tem regra do Financeiro.", 404)
    return campos


def padrao(tabela: str) -> dict[str, Any]:
    return {k: c.padrao for k, c in _campos(tabela).items()}


def _para_json(v: Any) -> Any:
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, Mapping):
        return {k: _para_json(x) for k, x in v.items()}
    return v


def para_guardar(regra: Mapping[str, Any]) -> dict[str, Any]:
    """M-1105: a regra como fica gravada (o dinheiro em texto, "10.00")."""
    return _para_json(regra)


def para_tela(v: Any) -> Any:
    """A regra como vai no JSON da resposta: o dinheiro como número (10.0)."""
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, Mapping):
        return {k: para_tela(x) for k, x in v.items()}
    return v


def de_guardada(tabela: str, guardada: Mapping[str, Any]) -> dict[str, Any]:
    """A regra que vale a partir da guardada: campo a campo; o que faltar, o padrão."""
    return {
        k: c.conferir(guardada[k], c.rotulo) if k in guardada else c.padrao
        for k, c in _campos(tabela).items()
    }


async def ler(session: AsyncSession, tabela: str) -> dict[str, Any]:
    """A regra que vale agora: a gravada, campo a campo; o que faltar, o padrão. M-1105: a da
    Regra de lançamento (sem a tabela no banco, a de `configuracoes_seguras`)."""
    _campos(tabela)
    guardada = await juncoes.regra_guardada(session, tabela)
    if guardada is None:
        row = await session.get(ConfiguracaoSegura, CHAVE + tabela, populate_existing=True)
        guardada = (row.detalhe or {}) if row is not None else {}
    return de_guardada(tabela, guardada)


def conferir(tabela: str, corpo: Any) -> dict[str, Any]:
    """A regra inteira conferida (todos os campos, nenhum a mais). M-1105: também o PATCH da Regra
    de lançamento."""
    campos = _campos(tabela)
    if not isinstance(corpo, Mapping):
        raise recusa("regra_invalida", "Mande os campos da regra.", 422)
    if sobra := sorted(str(k) for k in corpo if k not in campos):
        raise recusa("regra_invalida", f"Campo que não é desta regra: {', '.join(sobra)}.", 422)
    if faltam := [c.rotulo for k, c in campos.items() if corpo.get(k) is None]:
        raise recusa("regra_invalida", f"Preencha: {', '.join(faltam)}.", 422)
    return {k: c.conferir(corpo[k], c.rotulo) for k, c in campos.items()}


async def gravar(session: AsyncSession, tabela: str, corpo: Any, quem: User) -> dict[str, Any]:
    """Confere todos os campos e grava a regra inteira. SEM commit (a rota fecha). Duas pessoas ao
    mesmo tempo, a primeira vez da tabela: uma espera a outra e vale a última (ON CONFLICT).
    M-1105: na Regra de lançamento (sem a tabela no banco, em `configuracoes_seguras`)."""
    regra = conferir(tabela, corpo)
    if await juncoes.tabela_existe(session):
        await juncoes.gravar_regra(session, tabela, _para_json(regra), nome_do_usuario(quem))
        return regra
    novo = {"detalhe": _para_json(regra), "atualizado_por": nome_do_usuario(quem)}
    await session.execute(
        insert(ConfiguracaoSegura)
        .values(chave=CHAVE + tabela, valor=b"", **novo)
        .on_conflict_do_update(
            index_elements=[ConfiguracaoSegura.chave], set_={**novo, "updated_at": func.now()}
        )
    )
    return regra
