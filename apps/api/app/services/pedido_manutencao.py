"""Pedidos › subaba Manutenção (M-694 + M-703, Prévia 130 Parte B, aprovada em 09/12/2026).

A lista dos lançamentos da Devolução com condição Manutenção (`devolutions`), uma linha por
lançamento, com o técnico ou já de volta: a peça com o técnico
(`devolucao_painel.manutencao_pendente`) ou já finalizada (o destino escolhido, Novo / Usado /
Sucata). Sem o corte de 180 dias da subaba Pedidos. Técnico, Serviço e Valor são gravados no MESMO
lançamento (`tecnico`, `servico`, `custo_manutencao`): os mesmos campos da Devolução e do
Reembolso. Mudou de condição na Devolução, sai da lista.

Aqui ficam as contas da lista, sem rota (routers/pedido_manutencao.py):

* O cadastro de Técnico (Cadastros › Pedidos, P-683 / Prévia 129) AINDA NÃO EXISTE:
  `tecnicos_do_cadastro` é o ÚNICO lugar que o lê e devolve a lista vazia. O de Serviço existe
  desde a M-832 (13/12/2026, Cadastros › Pedidos › Serviços, tabela `pedido_servicos`, com Nome e
  Valor máximo, sem centro de custo): `servicos_do_cadastro` é o ÚNICO lugar que o lê; a tela e a
  gravação leem daqui. `maximo_do_servico` e `frase_maximo` são o teto de cada serviço.
* Código e Custo pelo Estoque (`codigo_e_custo`, PURA). A fonte de "ativo no Estoque" e do custo
  é o cadastro do ERP (Estoque › Produtos) pela MESMA leitura do acerto da Vendas (M-526) e da
  Importação: o CSV de produtos do ERP (services/pricing/linhas_do_cadastro_leitura:
  `buscar_produtos_do_erp` e `ler_produtos_csv`), com a Situação e o Custo ("Custo inicial" = o
  cost_price, o que a coluna Custo do Estoque mostra). Uma leitura por lista, nunca uma por código.
  O CÓDIGO é SEMPRE o sem a tag de envio, peça a peça (importacao_estoque.codigo_sem_tag: dg053.sp
  → dg053; o kit dg023.ci+a004.ci → dg023+a004), também sem a leitura do Estoque (10/12/2026, a
  ideia nova: o produto não tem armazém no código; o armazém só importa na entrada e na baixa).
  O CUSTO é do produto (o número), não do armazém:
    a) o produto sem a tag ativo no Estoque: o custo dele × quantidade;
    b) senão, um registro com a tag do MESMO número ativo, onde o saldo de cada armazém mora hoje:
       o do código do lançamento e, depois, o de cada armazém (`registro_do_armazem`, na ordem
       das tags; também com o lançamento sem tag): o custo do primeiro ativo × quantidade;
    c) nenhum ativo: o `custo_produto` gravado no lançamento, como está ("dg053 está inativo no
       Estoque" só quando nenhum registro do número está ativo).
  a e b nunca usam o custo_produto. Sem a leitura do Estoque: o Custo "—" com o motivo na dica
  (nunca um número velho ou o da Devolução no lugar).
* O número e o armazém (`armazem_do_codigo`, `registro_do_armazem`, `no_armazem`, PURAS): o ÚNICO
  lugar que traduz número + armazém no código em que o saldo do armazém mora hoje (o registro com
  a tag); a lista e o Novo do Finalizar (services/manutencao_finalizar) usam os daqui.
* O centro de custo da peça, para o Serviço (só os serviços dele): o do cadastro do produto (M-515,
  importacao_estoque.centros_de_custo); sem cadastro, pelo começo do código (dg/z/a Celular,
  b Mala, uaf Eletro); sem centro, todos os serviços.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.pedido_servico import PedidoServico
from app.services.importacao_estoque import codigo_sem_tag
from app.services.pedido_transicoes import chave_az
from app.services.sku_tag_envio import tag_do_sku

logger = structlog.get_logger(__name__)

CONDICAO_MANUTENCAO = "Manutenção"
# M-838: a peça da parte B (M-834) em Manutenção (`devolutions.peca_situacao_id`).
SITUACAO_MANUTENCAO = 84677
# A leitura do Estoque inteiro (o CSV do ERP) não segura a lista mais que isto.
TIMEOUT_ESTOQUE = 15.0
# O Valor do conserto: o que cabe num número da tela (99.999.999,99).
VALOR_MAX = 99_999_999.99
NOME_MAX = 120
SEM_ESTOQUE = "Não foi possível ler o Estoque agora."
DICA_ATIVO = "Custo do produto no Estoque"
_CENTAVO = Decimal("0.01")
# Sem o cadastro do produto: o centro pelo começo do código (a regra da Prévia 130).
_CENTRO_PELO_COMECO = (
    ("uaf", "Eletro"),
    ("dg", "Celular"),
    ("z", "Celular"),
    ("a", "Celular"),
    ("b", "Mala"),
)


# --------------------------------------------------------------- os cadastros (Técnico: P-683, não
# feito; Serviço: M-832)


@dataclass(frozen=True)
class ServicoDoCadastro:
    nome: str
    # None = vale para todo centro de custo. Desde a M-832 o cadastro não tem centro: sempre None.
    centro: str | None = None
    # O Valor máximo do cadastro (> 0, 2 casas); None só em quem monta a lista à mão (testes).
    valor_maximo: Decimal | None = None


async def tecnicos_do_cadastro(session: AsyncSession) -> list[str]:
    """Os nomes do cadastro de Técnico (Cadastros › Pedidos › Técnico, P-683), A–Z. O cadastro
    ainda não existe: lista vazia (a tela mostra "Nenhum técnico cadastrado ainda…"). O ÚNICO
    lugar que o lê: a lista e a gravação (que só aceita nome daqui ou o que já está escrito)."""
    del session
    return []


async def servicos_do_cadastro(session: AsyncSession) -> list[ServicoDoCadastro]:
    """Os serviços de Cadastros › Pedidos › Serviços (M-832, tabela `pedido_servicos`), A–Z sem
    diferenciar maiúscula, cada um com o Valor máximo e sem centro (vale para todo centro de
    custo). Cadastro vazio = lista vazia. O ÚNICO lugar que o lê."""
    linhas = (
        await session.execute(
            select(PedidoServico.nome, PedidoServico.valor_maximo).order_by(
                func.lower(PedidoServico.nome), PedidoServico.id
            )
        )
    ).all()
    servicos = [
        ServicoDoCadastro(nome=nome, centro=None, valor_maximo=Decimal(str(maximo)))
        for nome, maximo in linhas
    ]
    # A–Z sem acento e sem maiúscula (o banco ordena byte a byte; casefold sozinho também põe
    # "Árvore" depois de "Troca").
    return sorted(servicos, key=lambda s: chave_az(s.nome))


def _chave_servico(nome: str | None) -> str:
    return (nome or "").strip().casefold()


def maximo_do_servico(servicos: Iterable[ServicoDoCadastro], nome: str | None) -> Decimal | None:
    """O Valor máximo do serviço pelo nome (sem diferenciar maiúscula nem espaço nas pontas);
    None = o nome não está no cadastro (ou está sem máximo)."""
    alvo = _chave_servico(nome)
    if not alvo:
        return None
    for s in servicos:
        if _chave_servico(s.nome) == alvo:
            return s.valor_maximo
    return None


def frase_maximo(nome: str, maximo: Decimal | float) -> str:
    """A recusa do valor acima do teto: "Limpeza: máximo R$ 40,00"."""
    d = Decimal(str(maximo)).quantize(_CENTAVO, ROUND_HALF_UP)
    inteiro, _, cent = f"{abs(d):.2f}".partition(".")
    grupos: list[str] = []
    while len(inteiro) > 3:
        grupos.insert(0, inteiro[-3:])
        inteiro = inteiro[:-3]
    grupos.insert(0, inteiro)
    return f"{nome}: máximo R$ {'.'.join(grupos)},{cent}"


def servicos_do_centro(servicos: Iterable[ServicoDoCadastro], centro: str | None) -> list[str]:
    """Os nomes que valem para a peça: os do centro dela (e os sem centro); sem centro, todos."""
    alvo = (centro or "").strip().casefold()

    def vale(s: ServicoDoCadastro) -> bool:
        dele = (s.centro or "").strip().casefold()
        return not alvo or not dele or dele == alvo

    return sorted({s.nome for s in servicos if vale(s)}, key=str.casefold)


def centro_pelo_codigo(sku: str | None) -> str | None:
    s = (sku or "").strip().lower()
    for comeco, centro in _CENTRO_PELO_COMECO:
        if s.startswith(comeco):
            return centro
    return None


async def centros_das_pecas(session: AsyncSession, skus: Iterable[str]) -> dict[str, str | None]:
    """{código: centro de custo}: o do cadastro do produto; sem ele, pelo começo do código. A
    leitura do cadastro que falhar não derruba a lista (fica a regra do começo do código)."""
    codigos = sorted({(s or "").strip() for s in skus if (s or "").strip()})
    do_cadastro: Mapping[str, str | None] = {}
    if codigos:
        try:
            from app.services.importacao_estoque import centros_de_custo

            async with session.begin_nested():
                do_cadastro = await centros_de_custo(session, codigos)
        except Exception as e:  # noqa: BLE001 — sem o cadastro, a regra do começo do código
            logger.warning("pedido_manutencao.centros_falhou", erro=type(e).__name__)
    return {c: (do_cadastro.get(c) or centro_pelo_codigo(c)) for c in codigos}


# --------------------------------------------------------------- M-838: a linha e os serviços


def com_o_tecnico(d: Any) -> bool:
    """A peça está em Manutenção (com o técnico): a linha antiga pela condição (sem situação por
    peça); a peça da parte B pela situação dela (84677)."""
    sit = getattr(d, "peca_situacao_id", None)
    if sit is not None:
        return sit == SITUACAO_MANUTENCAO
    return (getattr(d, "condicao_produto", None) or "").strip() == CONDICAO_MANUTENCAO


def na_lista(d: Any) -> bool:
    """A linha é da lista da Manutenção: com o técnico, a antiga pela condição (também depois de
    finalizada) ou a peça já finalizada por aqui (Resolvido com a data de finalizada)."""
    if (getattr(d, "condicao_produto", None) or "").strip() == CONDICAO_MANUTENCAO:
        return True
    if com_o_tecnico(d):
        return True
    return (
        getattr(d, "peca_situacao_id", None) is not None
        and getattr(d, "manutencao_finalizada_em", None) is not None
    )


def servicos_travados(d: Any) -> bool:
    """A peça da parte B que já saiu da Manutenção (finalizada por aqui: Resolvido). Os serviços
    dela não mudam mais: com a peça fora da Manutenção o valor a cobrar refeito seria 0 e o
    chamado (parte C) tiraria a peça da cobrança. A linha antiga (sem situação por peça) segue
    editável como antes (M-695)."""
    sit = getattr(d, "peca_situacao_id", None)
    return sit is not None and sit != SITUACAO_MANUTENCAO


def filtro_da_lista() -> Any:
    """O mesmo `na_lista`, para a consulta da lista (SQL)."""
    from sqlalchemy import and_, func, or_

    from app.models import Devolution

    return or_(
        func.btrim(Devolution.condicao_produto) == CONDICAO_MANUTENCAO,
        Devolution.peca_situacao_id == SITUACAO_MANUTENCAO,
        and_(
            Devolution.peca_situacao_id.isnot(None),
            Devolution.manutencao_finalizada_em.isnot(None),
        ),
    )


@dataclass(frozen=True)
class ServicoLancado:
    nome: str
    valor: float | None
    maximo: float | None  # o do cadastro agora; None = fora do cadastro (nome antigo)


def servicos_lancados(d: Any, cadastro: Sequence[ServicoDoCadastro]) -> list[ServicoLancado]:
    """Os serviços da peça (`peca_servicos` da parte B: [{nome, valor}]), com o máximo do cadastro
    agora. A linha antiga sem a lista: o Serviço escrito (um só) com o Valor dela, como estava."""
    lista = getattr(d, "peca_servicos", None)
    if isinstance(lista, list) and lista:
        itens = [
            (str(s.get("nome") or "").strip(), s.get("valor"))
            for s in lista
            if isinstance(s, dict) and str(s.get("nome") or "").strip()
        ]
    else:
        nome = (getattr(d, "servico", None) or "").strip()
        itens = [(nome, getattr(d, "custo_manutencao", None))] if nome else []
    out = []
    for nome, valor in itens:
        maximo = maximo_do_servico(cadastro, nome)
        out.append(
            ServicoLancado(
                nome=nome,
                valor=None if valor is None else round(float(valor), 2),
                maximo=None if maximo is None else float(maximo),
            )
        )
    return out


# --------------------------------------------------------------- o Estoque (cadastro do ERP)


@dataclass(frozen=True)
class NoEstoque:
    ativo: bool
    excluido: bool
    custo: Decimal | None
    # M-695: o nome (a Descrição do cadastro) e o código como está no Estoque, para a janela
    # "Finalizar manutenção" (services/manutencao_finalizar).
    nome: str | None = None
    sku: str | None = None


def _ordem(p: NoEstoque) -> int:
    return 0 if p.ativo else 2 if p.excluido else 1


def indice_do_estoque(produtos: Iterable[Any]) -> dict[str, NoEstoque]:
    """PURA. {código minúsculo: NoEstoque} dos produtos do CSV do ERP (`ProdutoErp`). Código em
    mais de um registro: vale o ativo; senão o inativo; o excluído por último."""
    out: dict[str, NoEstoque] = {}
    for p in produtos:
        chave = str(p.sku or "").strip().lower()
        if not chave:
            continue
        novo = NoEstoque(
            ativo=p.ativo,
            excluido=p.excluido,
            custo=p.custo,
            nome=(p.nome or "").strip() or None,
            sku=str(p.sku).strip(),
        )
        velho = out.get(chave)
        if velho is None or _ordem(novo) < _ordem(velho):
            out[chave] = novo
    return out


async def ler_estoque() -> dict[str, NoEstoque] | None:
    """O cadastro do ERP numa leitura (o CSV de produtos). None = não deu para ler (fora do ar,
    lento demais, CSV sem as colunas): a lista mostra o Custo "—" com o motivo."""
    from app.services.pricing import linhas_do_cadastro_leitura as leitura

    try:
        texto = await asyncio.wait_for(leitura.buscar_produtos_do_erp(), TIMEOUT_ESTOQUE)
        return indice_do_estoque(leitura.ler_produtos_csv(texto))
    except Exception as e:  # noqa: BLE001 — sem o Estoque: o Custo fica "—" com o motivo
        logger.warning("pedido_manutencao.estoque_falhou", erro=type(e).__name__, msg=str(e)[:200])
        return None


# --------------------------------------------------------------- o número e o armazém


def armazem_do_codigo(sku: str | None, tags: Sequence[str]) -> str | None:
    """PURA. O armazém em que o código conta hoje, a tag de envio do fim: ".pi" de dg010.pi. No
    kit, a que as peças COM tag têm (o acessório sem tag não conta, como no estoque_familia.
    chave_familia): ".ci" de dg023.ci+a004.ci e de dg077.ci+a001. O "kit misturado" (peças com
    tags diferentes): as tags delas na ordem das peças, juntas por "+" (".ci+.pi" de
    dg088.ci+a003.pi). Nenhuma peça com tag (dg010, b030.18, z0391): None."""
    lista = list(tags)
    achadas = [t for peca in (sku or "").split("+") if (t := tag_do_sku(peca, lista))]
    if not achadas:
        return None
    return achadas[0] if len(set(achadas)) == 1 else "+".join(achadas)


def registro_do_armazem(numero: str, armazem: str | None, molde: str | None = None) -> str:
    """PURA. O código em que o saldo de um número (o código sem a tag, `codigo_sem_tag`) mora num
    armazém (a tag de envio, ".pi"). É o ÚNICO lugar dessa tradução. Hoje o saldo de cada armazém
    mora num registro próprio, o número com a tag no fim das peças: dg010 + .pi → dg010.pi;
    dg023+a004 + .ci → dg023.ci+a004.ci. Com o `molde` (o código vendido, de que o número saiu), a
    tag vai só nas peças que têm tag nele (o acessório sem tag fica sem, como no estoque_familia.
    irmaos): dg077+a001 + .sp, molde dg077.ci+a001 → dg077.sp+a001; molde sem tag nenhuma: todas.
    O armazém do kit misturado (".ci+.pi", armazem_do_codigo) põe uma tag em cada peça com tag, na
    ordem: dg088+a003 + .ci+.pi → dg088.ci+a003.pi. Sem armazém ("" ou None): o próprio número (o
    produto sem tag, b030.18).
    MUDA quando o estoque por armazém passar a morar no mesmo número: aí devolve o próprio número
    e o armazém vai junto da entrada."""
    if not armazem:
        return numero
    pecas = numero.split("+")
    moldes = [m.strip() for m in (molde or "").split("+")]
    com_tag = (
        [len(m) > len(p.strip()) for m, p in zip(moldes, pecas, strict=True)]
        if molde and len(moldes) == len(pecas)
        else []
    )
    if not any(com_tag):
        com_tag = [True] * len(pecas)
    partes = armazem.split("+")
    if len(partes) == 1:
        partes *= sum(com_tag)
    if len(partes) != sum(com_tag):
        raise ValueError(f"O armazém {armazem} não cabe nas peças de {numero}.")
    fila = iter(partes)
    return "+".join(p + next(fila) if t else p for p, t in zip(pecas, com_tag, strict=True))


def no_armazem(
    numero: str, armazem: str | None, molde: str | None, estoque: Mapping[str, NoEstoque]
) -> NoEstoque | None:
    """PURA. O registro do número no armazém, no Estoque (registro_do_armazem): pelo molde (o
    código vendido) e, sem ele, com a tag em todas as peças (dg077.sp+a001.sp); o ativo primeiro,
    senão o que existir. None = o número não tem registro nesse armazém."""
    candidatos = [registro_do_armazem(numero, armazem, molde)]
    if "+" not in (armazem or ""):
        candidatos.append(registro_do_armazem(numero, armazem))
    achados = [
        p for c in dict.fromkeys(c.lower() for c in candidatos) if (p := estoque.get(c)) is not None
    ]
    return next((p for p in achados if p.ativo), achados[0] if achados else None)


@dataclass(frozen=True)
class CodigoCusto:
    codigo: str | None
    custo: float | None
    custo_dica: str | None
    caso: str  # "produto" | "armazem" | "devolucao" | "sem_leitura"


def brl(valor: Decimal | float) -> str:
    """1234.5 → "1.234,50"."""
    q = Decimal(str(valor)).quantize(_CENTAVO, rounding=ROUND_HALF_UP)
    inteiro, centavos = f"{abs(q):.2f}".split(".")
    grupos = f"{int(inteiro):,}".replace(",", ".")
    return f"{'-' if q < 0 else ''}{grupos},{centavos}"


def _vezes(unitario: Decimal | None, quantidade: int) -> float | None:
    if unitario is None:
        return None
    return float((Decimal(unitario) * quantidade).quantize(_CENTAVO, rounding=ROUND_HALF_UP))


def codigo_e_custo(
    sku: str | None,
    quantidade: int | None,
    custo_produto: float | None,
    estoque: Mapping[str, NoEstoque] | None,
    tags: Sequence[str],
) -> CodigoCusto:
    """PURA. O Código (sempre sem a tag de envio) e o Custo da linha (ver o começo do arquivo).
    `tags`: a lista Tag de envio de Cadastros (sku_tag_envio.tags_de_envio)."""
    codigo = (sku or "").strip()
    qtd = max(1, int(quantidade or 1))
    gravado = None if custo_produto is None else round(float(custo_produto), 2)
    if not codigo:
        dica = "Sem código no lançamento: custo gravado na Devolução"
        return CodigoCusto(None, gravado, dica, "devolucao")
    sem = codigo_sem_tag(codigo, tags)
    if estoque is None:
        return CodigoCusto(sem, None, SEM_ESTOQUE, "sem_leitura")

    def com_unidades(dica: str, unitario: Decimal | None) -> str:
        if qtd == 1 or unitario is None:
            return dica
        return f"{dica} · {qtd} unidades de {brl(unitario)}"

    # O produto sem a tag; senão, um registro com a tag do mesmo número, onde o saldo de cada
    # armazém mora hoje: o do código do lançamento e, depois, o de cada armazém, na ordem das tags
    # (também com o lançamento sem tag). O custo é do produto: a dica não fala de armazém.
    registros: list[tuple[str, NoEstoque | None]] = [("produto", estoque.get(sem.lower()))]
    if sem.lower() != codigo.lower():
        registros.append(("armazem", estoque.get(codigo.lower())))
    registros += [("armazem", no_armazem(sem, t, codigo, estoque)) for t in sorted(tags)]
    for caso, p in registros:
        if p is not None and p.ativo:
            return CodigoCusto(sem, _vezes(p.custo, qtd), com_unidades(DICA_ATIVO, p.custo), caso)
    if any(p is not None and not p.excluido for _c, p in registros):
        motivo = "está inativo no Estoque"
    else:
        motivo = "não tem cadastro no Estoque"
    return CodigoCusto(sem, gravado, f"{sem} {motivo}: custo gravado na Devolução", "devolucao")


def descricao_do_estoque(
    sku: str | None, estoque: Mapping[str, NoEstoque] | None, tags: Sequence[str]
) -> str | None:
    """PURA. M-784: a Descrição do produto no cadastro do Estoque para a coluna Descrição da
    Manutenção, achada pelo número do código (o código sem a tag de envio; o kit pelo kit:
    dg023.ci+a004.ci → dg023+a004). Os mesmos registros do Custo, na mesma ordem (o produto sem a
    tag; o código do lançamento; o de cada armazém, na ordem das tags): o ativo primeiro, senão o
    inativo. O excluído não conta. None = sem cadastro (ou sem a leitura do Estoque): a lista
    mostra o texto escrito na Devolução, nunca vazio."""
    codigo = (sku or "").strip()
    if not codigo or estoque is None:
        return None
    sem = codigo_sem_tag(codigo, tags)
    registros = [estoque.get(sem.lower()), estoque.get(codigo.lower())]
    registros += [no_armazem(sem, t, codigo, estoque) for t in sorted(tags)]
    com_nome = [p for p in registros if p is not None and not p.excluido and p.nome]
    achado = next((p for p in com_nome if p.ativo), com_nome[0] if com_nome else None)
    return achado.nome if achado else None


# --------------------------------------------------------------- o Valor e os nomes gravados


def nome_gravado(valor: str | None) -> str | None:
    """O nome como vai para o lançamento: sem espaços em volta; vazio = None ("—")."""
    t = (valor or "").strip()
    return t or None


def valor_gravado(valor: float | None) -> float | None:
    """O Valor do conserto como vai para o `custo_manutencao`: em centavos; None apaga."""
    if valor is None:
        return None
    return float(Decimal(str(valor)).quantize(_CENTAVO, rounding=ROUND_HALF_UP))
