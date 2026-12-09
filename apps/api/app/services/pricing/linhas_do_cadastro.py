"""M-526 (06/12/2026) — as linhas da tela Vendas nascem do cadastro (Produtos 2).

Pedido do dono (05/12/2026): "Se o produto tiver a mesma descrição, o mesmo custo, a mesma condição
e a mesma categoria de venda, ele mostra um único produto (só muda a cor)." "Não teremos mais a
criação de produtos isolados. Os produtos vão sair apenas da tabela de estoque." Aprovou o Produto
modelo na regra e o kit 1 = custo do cadastro.

Aqui ficam só as REGRAS, em funções PURAS (sem banco, sem rede): quem chama lê o cadastro e as
linhas de hoje uma vez e passa para cá. O roteiro da migração (scripts/vendas_linhas_carga_m526) é o
primeiro a usar; o acerto sozinho da linha (item 7) usa as mesmas.

A UNIDADE é o NÚMERO do Produtos 2 (a chave `produto_regras.sku_base`: o código sem a tag de envio
de cada peça, minúsculo — dg052.pi → dg052; b001.12.sp → b001.12; uaf001m1.110 fica). Os códigos do
mesmo número (as tags) são uma linha só do Produtos 2: vale o 1º código ATIVO (ordem natural), como
a lista e o Excel. O número entra quando tem código ativo.

REGRA DA LINHA (`agrupar`), itens 1–4 do pedido:
  1. Entram os números ativos com Vendas = Sim e Centro de custo Celular, Mala ou Eletro (o
     departamento da tela Vendas é a raiz do centro). Linha = mesmos departamento + Descrição +
     Produto modelo + Custo + Condição + Categoria de venda, Simples separado de Composto. M-584
     (07/12/2026, atrás da chave config.vendas_linhas_sem_produto_modelo, `sem_modelo`): o Produto
     modelo SAI — mesma Descrição, Custo, Condição e Categoria de venda = uma linha, mesmo com
     modelos diferentes ("Mala tamanho 24" M1/M2/M4/M5/M6 a 140 = uma linha).
     Composto = Formato Composto (Tipo kit no ERP) OU número com "+". Descrição letra a letra
     (maiúscula e acento contam, como o Excel de 05/12 contou; só os espaços repetidos não): as que
     só diferem em maiúscula/acento ficam em linhas separadas e saem na lista. Custo = o do
     Produtos 2 (o do código que ele mostra); tags do mesmo número com custo diferente: vale esse
     e sai na lista.
  2. Celular: o Composto com Composição "Kit 2" a "Kit 8" não vira linha: o custo dele vai para o
     cost_kitN da linha do aparelho (o número antes do "+"); cores com custos diferentes → o maior,
     listado. Sem Composto do kit N: o cost_kitN fica como hoje. cost_kit1 = Custo do Simples; o
     Composto "Kit 1" (aparelho + a001) não vira linha nem muda o cost_kit1. Composto sem "Kit N"
     (ex.: dg1056+a019): linha própria, listado.
  3. Mala e Eletro: o Composto é linha própria pela mesma regra; kit 1 = Custo.
  4. name = Descrição; segment_id = Categoria de venda do produto; garantia_meses = a do produto
     (nenhum com garantia: fica a da linha; garantias diferentes no grupo: a mais comum, listado);
     sku = os números do grupo separados por vírgula, em ordem natural (como hoje: Celular sem tag,
     Mala com o tamanho, Eletro com a voltagem — o número já é assim).
  Fora (listados, não criam nem desativam linha): Insumos, sem centro, centro sem tela Vendas, sem
  Categoria de venda. Número com mais de uma Descrição entre as tags ativas → PARADA (as que só
  diferem em maiúscula/acento não param: vale a do código que o Produtos 2 mostra, e saem na lista).

CASAMENTO (`planejar`), item 5: cada número do grupo é comparado com os códigos de cada linha ATIVA
de hoje do mesmo departamento, após o corte de services/pricing/sku_match (o mais específico vence,
`casa_pelo_codigo`; na Mala o código inteiro); número com "+" compara inteiro. Cada linha vai para
um grupo só e cada grupo fica com uma linha só: os pares com mais números em comum primeiro (empate:
mesma Condição e Categoria de venda, depois o menor id da linha). Linha reaproveitada mantém o id
(e tudo que pendura nele); troca sku, name, segment_id, garantia_meses e cost_kit*. Grupo sem linha:
linha nova, que herda da linha de onde vieram mais números do grupo (`_origem`) o preço de
catálogo, o certificado, o "no catálogo", a prioridade antiga, o EAN e a pasta do MEGA (fotos e
embalagens, com as contagens) (HERDADOS). Linha sem grupo:
desativada (is_active falso, nunca apagada) — MENOS a que tem anúncio ativo, preço fixado ou
cartão da Conferência (`protecoes`, só com `desativar_protegidas`) e a que tem número de
Insumos/sem centro (nunca).

M-584 (`planejar(juntar=True)`, a mesma chave): (3) a linha que fica com o grupo é a de mais
números em comum → mesma Condição e Categoria → a MAIS ANTIGA (created_at, `criada_em`) → o menor
id (a escolha do grupo de cada linha não muda); (4) a linha sem grupo que tem TODOS os códigos em
linhas que ficam é desativada na mesma rodada MESMO protegida, guardando os códigos (o Histórico diz
"juntada em <id> (Produto modelo saiu da regra)"; preço fixado, Ads, margem própria e Conferência
ficam nela; os anúncios casam pelo código e passam para a que fica); com algum código fora de
linha que fica (saiu do cadastro, Vendas = Não), a protegida fica ativa SÓ com esses (REDUZIR,
pendência) e a sem proteção é desativada; (6) nenhum código em duas linhas ativas no fim: a
reduzida perde o código que outra linha tem; o resto vira aviso. Desligar a chave volta: o acerto
reativa (`_reativar`) as linhas desativadas, com o mesmo id e os códigos que guardaram.

ACERTO SOZINHO (item 7, `planejar(..., reativar=True)` + `plano_do_acerto`): a mesma regra, com
duas diferenças. (a) Grupo que ficou sem linha ativa volta para a linha INATIVA do mesmo
departamento que tem mais números em comum (o mesmo id, a mesma pasta do MEGA) antes de criar
uma nova. (b) Número com mais de uma Descrição NÃO para tudo: só as linhas ligadas a ele (o
componente: grupos e linhas que dividem números) ficam como estão, e o resto é acertado; a linha
protegida nunca é desativada sozinha — MENOS a da queima de estoque (M-549 item 7,
`linhas_da_queima`: todos os números dela desligados pela regra da queima), que sai mesmo com
anúncio ativo, preço fixado ou cartão da Conferência. O que ficou de fora vira pendência (texto
para a tela e o log). Quem lê o banco e grava é services/pricing/linhas_do_cadastro_acerto.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from uuid import NAMESPACE_URL, UUID, uuid5

from app.services.estoque_movimentacao import titulo_norm
from app.services.pricing.estoque_linha import pecas_da_linha
from app.services.pricing.sku_match import (
    casa_pelo_codigo,
    sku_casa_no_departamento,
    sku_prefixes,
)
from app.services.produto_composicao import ordem_natural

DEPARTAMENTOS = ("celular", "mala", "eletro")
KITS = tuple(range(1, 9))  # cost_kit1..cost_kit8
_KIT_N = re.compile(r"^kit\s*(\d+)$")
_CENTAVO = Decimal("0.01")

# Por que um número ficou fora da tela Vendas.
FORA_INATIVO = "inativo"
FORA_VENDAS = "Vendas = Não"
FORA_INSUMOS = "Insumos"
FORA_SEM_CENTRO = "sem Centro de custo"
FORA_OUTRO_CENTRO = "centro sem tela Vendas"
FORA_SEM_CATEGORIA = "sem Categoria de venda"
FORA_KIT_SEM_APARELHO = "Composto Kit N sem a linha do aparelho"
# Os que seguram a linha de hoje (item 6: "não criar nem desativar linha").
FORA_SEGURA_LINHA = (FORA_INSUMOS, FORA_SEM_CENTRO)

# As listas do item 6 (rótulo → linhas de texto).
L_CUSTO_TAGS = "Tags do mesmo número com custo diferente (vale o do código que o Produtos 2 mostra)"
L_FORMATO_TAGS = (
    "Tags do mesmo número com Formato diferente (vale o do código que o Produtos 2 mostra)"
)
L_MAIS_SIMPLES = 'Código com "+" marcado como Simples (conta como Composto)'
L_KIT1 = 'Composto "Kit 1" (não vira linha nem muda o cost_kit1)'
L_KIT_CUSTOS = "cost_kitN com cores de custos diferentes (vale o maior)"
L_COMPOSTO_SEM_KIT = 'Composto do Celular sem "Kit N" (linha própria)'
L_KIT_SEM_APARELHO = "Composto Kit N cujo aparelho não tem linha (não vira linha)"
L_GARANTIA = "Garantias diferentes no mesmo grupo (vale a mais comum)"
L_SEM_CUSTO = "Sem custo no Produtos 2 (kit 1 fica como hoje)"
L_TAGS_MAIUSCULA = (
    "Tags do mesmo número com Descrição diferente só em maiúscula/acento (vale a do código que o "
    "Produtos 2 mostra)"
)
L_QUASE_IGUAIS = (
    "Linhas separadas só por maiúscula/acento na Descrição (acertar o cadastro junta as duas)"
)
# M-584: com o Produto modelo fora da regra, os grupos que só a Categoria de venda separa.
L_SO_CATEGORIA = "Linhas separadas só pela Categoria de venda"


def centavos(v: Decimal | float | int | str | None) -> Decimal | None:
    """O valor em reais com 2 casas (None fica None)."""
    if v is None:
        return None
    return Decimal(str(v)).quantize(_CENTAVO, ROUND_HALF_UP)


def _brl(v: Decimal | None) -> str:
    return "—" if v is None else f"{v:.2f}".replace(".", ",")


def descricao_chave(descricao: str | None) -> str:
    """A Descrição para comparar: a mesma, letra a letra (maiúscula e acento contam, como o Excel
    de 05/12 contou), só sem os espaços repetidos e os das pontas."""
    return " ".join(str(descricao or "").split())


def kit_da_composicao(nome: str | None) -> int | None:
    """ "Kit 3" → 3 (sem olhar maiúscula, acento e espaços); outro nome → None."""
    m = _KIT_N.match(titulo_norm(nome))
    return int(m.group(1)) if m else None


def departamento_do_centro(centro: str | None, raiz: str | None) -> str | None:
    """O departamento da tela Vendas do Centro de custo: a raiz dele (slug), se for uma das três;
    sem raiz, o próprio nome (Celular/Mala/Eletro)."""
    for candidato in (raiz, centro):
        d = titulo_norm(candidato)
        if d in DEPARTAMENTOS:
            return d
    return None


# --------------------------------------------------------------- o cadastro


@dataclass(frozen=True)
class Codigo:
    """Um código do Produtos 2 com o que a regra olha. `departamento` = celular/mala/eletro pelo
    Centro de custo (None = fora da tela Vendas); `kit` = Formato Composto (Tipo kit no ERP);
    `descricao` = a Descrição gravada no cadastro (até 09/12/2026, o título limpo); `condicao` =
    as condições, A–Z."""

    codigo: str
    numero: str
    ativo: bool = True
    kit: bool = False
    vendas: bool = True
    centro: str | None = None
    departamento: str | None = None
    descricao: str = ""
    produto_modelo: str | None = None
    custo: Decimal | None = None
    condicao: tuple[str, ...] = ()
    categoria_id: UUID | None = None
    categoria: str | None = None
    composicao: str | None = None
    garantia_meses: int | None = None
    # M-617: situação "deleted" no cadastro do ERP (o inativo comum fica False). Só o código que
    # está no CSV conta: o que falta nele não é excluído.
    excluido: bool = False

    @property
    def composto(self) -> bool:
        return self.kit or "+" in self.numero


@dataclass(frozen=True)
class Numero:
    """Uma linha do Produtos 2: o número, o código que ele mostra (`principal`, o 1º ativo) e os
    códigos ativos dele."""

    numero: str
    principal: Codigo
    ativos: tuple[Codigo, ...]

    @property
    def composto(self) -> bool:
        return self.principal.composto


@dataclass
class Grupo:
    """Uma linha da tela Vendas pela regra. `garantia_meses` None = fica a da linha; `custos_kit`
    = os cost_kit2..8 que vêm dos Compostos "Kit N" (Celular; o que não está aqui fica como hoje);
    `kits` = os números desses Compostos, por N."""

    departamento: str
    composto: bool
    nome: str
    segment_id: UUID
    categoria: str | None
    condicao: tuple[str, ...]
    produto_modelo: str | None
    custo: Decimal | None
    numeros: list[str]
    garantia_meses: int | None = None
    custos_kit: dict[int, Decimal] = field(default_factory=dict)
    kits: dict[int, list[str]] = field(default_factory=dict)

    @property
    def sku(self) -> str:
        return ",".join(self.numeros)

    @property
    def chave_condicao(self) -> frozenset[str]:
        return frozenset(titulo_norm(c) for c in self.condicao)

    @property
    def rotulo(self) -> str:
        return f"{self.nome} [{self.sku}]"


@dataclass
class Resultado:
    grupos: list[Grupo] = field(default_factory=list)
    paradas: list[str] = field(default_factory=list)
    # Os números das paradas (mais de uma Descrição): o acerto sozinho deixa as linhas deles como
    # estão (`plano_do_acerto`).
    numeros_parados: set[str] = field(default_factory=set)
    listas: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    # número → por que ficou fora (ver FORA_*)
    fora: dict[str, str] = field(default_factory=dict)
    # Celular: Composto "Kit N" → (número do aparelho, N) — o preço dele é o da linha do aparelho.
    kit_do_aparelho: dict[str, tuple[str, int]] = field(default_factory=dict)
    numeros: dict[str, Numero] = field(default_factory=dict)
    # M-617: os números com TODOS os códigos do CSV "deleted" (excluídos na tabela de produtos);
    # e, no Celular, o Composto "Kit 2".."Kit 8" excluído → (número do aparelho, N), só quando o
    # aparelho tem linha (grupo Simples).
    excluidos: set[str] = field(default_factory=set)
    kit_excluido: dict[str, tuple[str, int]] = field(default_factory=dict)

    def grupo_do_numero(self) -> dict[str, Grupo]:
        return {n: g for g in self.grupos for n in g.numeros}

    def por_departamento(self, dept: str) -> list[Grupo]:
        return [g for g in self.grupos if g.departamento == dept]


def _chave(n: Numero, sem_modelo: bool = False) -> tuple:
    """A chave da linha. A Descrição fica SEMPRE na posição 2 e a Categoria de venda na última
    (a lista das quase iguais e a das separadas só pela Categoria contam com isso). `sem_modelo`
    (M-584): sem o Produto modelo."""
    p = n.principal
    modelo = () if sem_modelo else (titulo_norm(p.produto_modelo),)
    return (
        p.departamento,
        n.composto,
        descricao_chave(p.descricao),
        *modelo,
        centavos(p.custo),
        tuple(sorted(titulo_norm(c) for c in p.condicao)),
        p.categoria_id,
    )


def _modelos(nums: Sequence[Numero]) -> str | None:
    """Os Produtos modelo do grupo, sem repetir, na ordem dos números (M-584: vários)."""
    vistos = dict.fromkeys(
        " ".join(str(n.principal.produto_modelo).split())
        for n in nums
        if n.principal.produto_modelo and str(n.principal.produto_modelo).strip()
    )
    return " / ".join(vistos) or None


def _garantia(valores: Sequence[int]) -> tuple[int | None, bool]:
    """(a mais comum — empate: a maior; se havia mais de uma)."""
    if not valores:
        return None, False
    contagem = Counter(valores)
    melhor = max(contagem.items(), key=lambda kv: (kv[1], kv[0]))[0]
    return melhor, len(contagem) > 1


def agrupar(codigos: Iterable[Codigo], *, sem_modelo: bool = False) -> Resultado:
    """A regra da linha (itens 1–4) sobre o cadastro inteiro. PURA. `sem_modelo` (M-584, a chave
    config.vendas_linhas_sem_produto_modelo): o Produto modelo fora da chave."""
    r = Resultado()
    kits_excluidos: list[tuple[str, int]] = []
    por_numero: dict[str, list[Codigo]] = defaultdict(list)
    for c in codigos:
        por_numero[c.numero].append(c)

    for numero in sorted(por_numero, key=ordem_natural):
        ativos = tuple(
            sorted(
                (c for c in por_numero[numero] if c.ativo), key=lambda c: ordem_natural(c.codigo)
            )
        )
        if not ativos:
            r.fora[numero] = FORA_INATIVO
            if all(c.excluido for c in por_numero[numero]):
                r.excluidos.add(numero)
                kits_excluidos.extend(kit_n(numero, por_numero[numero]))
            continue
        num = Numero(numero, ativos[0], ativos)
        p = num.principal
        descricoes = {descricao_chave(c.descricao) for c in ativos}
        if len({titulo_norm(x) for x in descricoes}) > 1:
            r.paradas.append(
                f"{numero}: " + " × ".join(f"{c.codigo} “{c.descricao}”" for c in ativos)
            )
            r.numeros_parados.add(numero)
        elif len(descricoes) > 1:
            r.listas[L_TAGS_MAIUSCULA].append(
                f"{numero}: "
                + " × ".join(f"{c.codigo} “{c.descricao}”" for c in ativos)
                + f" → “{p.descricao}”"
            )
        if not p.vendas:
            r.fora[numero] = FORA_VENDAS
            continue
        if p.departamento is None:
            centro = titulo_norm(p.centro)
            r.fora[numero] = (
                FORA_SEM_CENTRO
                if not centro
                else FORA_INSUMOS
                if centro == "insumos"
                else f"{FORA_OUTRO_CENTRO} ({p.centro})"
            )
            continue
        if p.categoria_id is None:
            r.fora[numero] = FORA_SEM_CATEGORIA
            continue
        r.numeros[numero] = num
        if len({centavos(c.custo) for c in ativos}) > 1:
            r.listas[L_CUSTO_TAGS].append(
                f"{numero}: "
                + ", ".join(f"{c.codigo} {_brl(centavos(c.custo))}" for c in ativos)
                + f" → {_brl(centavos(p.custo))}"
            )
        if len({c.kit for c in ativos}) > 1:
            r.listas[L_FORMATO_TAGS].append(
                f"{numero}: "
                + ", ".join(f"{c.codigo} ({'Composto' if c.kit else 'Simples'})" for c in ativos)
            )
        if "+" in numero and not p.kit:
            r.listas[L_MAIS_SIMPLES].append(f"{numero} ({p.descricao})")
        if p.custo is None:
            r.listas[L_SEM_CUSTO].append(f"{numero} ({p.descricao})")

    # Celular: os Compostos "Kit N" saem do agrupamento (vão para a linha do aparelho).
    kits: list[tuple[Numero, int]] = []
    juntos: dict[tuple, list[Numero]] = {}
    for num in r.numeros.values():
        p = num.principal
        if p.departamento == "celular" and num.composto:
            n_kit = kit_da_composicao(p.composicao)
            if n_kit is not None and n_kit in KITS:
                kits.append((num, n_kit))
                continue
            r.listas[L_COMPOSTO_SEM_KIT].append(
                f"{num.numero} ({p.descricao}; composição: {p.composicao or 'nenhuma'})"
            )
        juntos.setdefault(_chave(num, sem_modelo), []).append(num)

    grupo_da_chave: dict[tuple, Grupo] = {}
    for chave_grupo, nums in juntos.items():
        nums.sort(key=lambda n: ordem_natural(n.numero))
        p = nums[0].principal
        garantia, varias = _garantia(
            [n.principal.garantia_meses for n in nums if n.principal.garantia_meses is not None]
        )
        g = Grupo(
            departamento=p.departamento or "",
            composto=nums[0].composto,
            nome=" ".join(p.descricao.split())[:512],
            segment_id=p.categoria_id,  # type: ignore[arg-type] — só entra com categoria
            categoria=p.categoria,
            condicao=p.condicao,
            produto_modelo=_modelos(nums) if sem_modelo else p.produto_modelo,
            custo=centavos(p.custo),
            numeros=[n.numero for n in nums],
            garantia_meses=garantia,
        )
        if varias:
            r.listas[L_GARANTIA].append(
                f"{g.rotulo}: "
                + ", ".join(f"{n.numero} {n.principal.garantia_meses}" for n in nums)
                + f" → {garantia}"
            )
        r.grupos.append(g)
        grupo_da_chave[chave_grupo] = g
    r.grupos.sort(key=lambda g: (DEPARTAMENTOS.index(g.departamento), ordem_natural(g.numeros[0])))
    quase: dict[tuple, list[Grupo]] = defaultdict(list)
    for chave, g in grupo_da_chave.items():
        quase[(*chave[:2], titulo_norm(chave[2]), *chave[3:])].append(g)
    for gs in quase.values():
        if len(gs) > 1:
            r.listas[L_QUASE_IGUAIS].append(" × ".join(g.rotulo for g in gs))
    if sem_modelo:
        # M-584: os grupos que só a Categoria de venda (a última da chave) separa.
        so_categoria: dict[tuple, list[Grupo]] = defaultdict(list)
        for chave, g in grupo_da_chave.items():
            so_categoria[chave[:-1]].append(g)
        for gs in so_categoria.values():
            if len(gs) > 1:
                r.listas[L_SO_CATEGORIA].append(
                    " × ".join(f"{g.rotulo} ({g.categoria or 'sem nome'})" for g in gs)
                )

    do_numero = r.grupo_do_numero()
    for num, n_kit in sorted(kits, key=lambda k: ordem_natural(k[0].numero)):
        aparelho = num.numero.split("+", 1)[0]
        g = do_numero.get(aparelho)
        if g is None or g.composto:
            r.fora[num.numero] = FORA_KIT_SEM_APARELHO
            r.listas[L_KIT_SEM_APARELHO].append(
                f"{num.numero} (Kit {n_kit}; aparelho {aparelho} sem linha)"
            )
            continue
        r.kit_do_aparelho[num.numero] = (aparelho, n_kit)
        if n_kit == 1:
            r.listas[L_KIT1].append(
                f"{num.numero} {_brl(centavos(num.principal.custo))} (linha {g.nome})"
            )
            continue
        g.kits.setdefault(n_kit, []).append(num.numero)
    for g in r.grupos:
        for n_kit, nums_kit in sorted(g.kits.items()):
            custos = {n: centavos(r.numeros[n].principal.custo) for n in nums_kit}
            validos = [c for c in custos.values() if c is not None]
            if not validos:
                continue
            g.custos_kit[n_kit] = max(validos)
            if len(set(validos)) > 1:
                r.listas[L_KIT_CUSTOS].append(
                    f"{g.rotulo} kit {n_kit}: "
                    + ", ".join(f"{n} {_brl(c)}" for n, c in custos.items())
                    + f" → {_brl(g.custos_kit[n_kit])}"
                )
    for numero, n_kit in kits_excluidos:
        aparelho = numero.split("+", 1)[0]
        g = do_numero.get(aparelho)
        if g is not None and not g.composto and g.departamento == "celular":
            r.kit_excluido[numero] = (aparelho, n_kit)
    return r


def kit_n(numero: str, codigos: Sequence[Codigo]) -> list[tuple[str, int]]:
    """M-617: o número é um Composto "Kit 2".."Kit 8" (a composição do 1º código que a tem)?
    [(número, N)] ou []. O Kit 1 nunca: o cost_kit1 é o custo do aparelho."""
    for c in sorted(codigos, key=lambda c: ordem_natural(c.codigo)):
        if c.composto and c.composicao:
            n_kit = kit_da_composicao(c.composicao)
            return [(numero, n_kit)] if n_kit is not None and n_kit in KITS[1:] else []
    return []


# --------------------------------------------------------------- as linhas de hoje e o casamento


@dataclass(frozen=True)
class LinhaHoje:
    """Uma linha de pricing_products como está. `departamento` = a raiz do segmento (slug);
    `custos` = cost_kit1..cost_kit8; `department` = a coluna antiga (entra na chave única). Os
    HERDADOS (preço de catálogo, certificado, "no catálogo", prioridade antiga, EAN e a pasta do
    MEGA) são o que a linha NOVA copia da linha de onde veio (`_origem`). As contagens do MEGA
    ficam fora da comparação (`compare=False`): o robô do MEGA as regrava todo dia (07h25) e isso
    não é "a linha mudou entre a leitura e a trava" da carga e do acerto."""

    id: UUID
    departamento: str | None
    sku: str
    name: str
    segment_id: UUID | None
    garantia_meses: int | None = None
    custos: tuple[Decimal | None, ...] = (Decimal("0"),) + (None,) * 7
    ativa: bool = True
    user_id: UUID | None = None
    department: str | None = None
    preco_catalogo: Decimal | None = None
    certificacao_id: UUID | None = None
    in_catalog: bool = False
    prioridade_estoque: str | None = None
    ean: str | None = None
    fotos_url: str | None = None
    fotos_path: str | None = None
    fotos_count: int | None = field(default=None, compare=False)
    videos_count: int | None = field(default=None, compare=False)
    embalagens_url: str | None = None
    embalagens_path: str | None = None
    embalagens_count: int | None = field(default=None, compare=False)
    # M-584 item 3: quando a linha nasceu (created_at) — no empate, fica a mais antiga. Fora da
    # comparação: nunca muda, e a linha nova do plano não tem.
    criada_em: datetime | None = field(default=None, compare=False)
    # M-584 item 9: a linha foi desativada pela junção da M-584 (o Histórico do sistema tem
    # "juntada em … (Produto modelo saiu da regra)" nela). Só essa conta no desempate da volta: com
    # a chave nunca ligada, nenhuma linha tem a marca e o casamento é o de sempre.
    juntada: bool = field(default=False, compare=False)

    @property
    def codigos(self) -> frozenset[str]:
        return frozenset(pecas_da_linha(self.sku))

    @property
    def rotulo(self) -> str:
        return f"“{self.name}” [{self.sku}]"


def numero_casa(
    numero: str, departamento: str, codigos: Collection[str], outras: Collection[str]
) -> bool:
    """O número é desta linha? Após o corte de sku_match (o mais específico vence; sem disputa, o
    código antes do ponto) no Celular e no Eletro; na Mala e com "+", o código inteiro."""
    n = numero.strip().lower()
    if not n:
        return False
    if "+" in n or departamento == "mala":
        return n in codigos
    bases = {c.split(".", 1)[0] for c in codigos}
    return casa_pelo_codigo(n, sku_full_set=codigos, sku_base_set=bases, skus_outras_linhas=outras)


class IndiceLinhas:
    """As linhas de um departamento (chave → códigos) para achar, rápido, as que casam com um número
    (`numeros`, item 5) ou com o SKU de um anúncio (`anuncio`, a regra do envio,
    `sku_casa_no_departamento`). Só olha as candidatas (algum pedaço do código ou o código antes
    do ponto em comum) — o resultado é o mesmo de testar todas."""

    def __init__(self, departamento: str, linhas: Iterable[tuple[str, Collection[str]]]) -> None:
        self.departamento = departamento
        self.codigos: dict[str, frozenset[str]] = {k: frozenset(c) for k, c in linhas}
        self._por_codigo: dict[str, set[str]] = defaultdict(set)
        self._por_base: dict[str, set[str]] = defaultdict(set)
        todos: Counter = Counter()
        for chave, cods in self.codigos.items():
            for c in cods:
                self._por_codigo[c].add(chave)
                self._por_base[c.split(".", 1)[0]].add(chave)
                todos[c] += 1
        self.outras: dict[str, frozenset[str]] = {
            chave: frozenset(c for c in todos if todos[c] > (c in cods))
            for chave, cods in self.codigos.items()
        }
        self._bases = {k: frozenset(c.split(".", 1)[0] for c in v) for k, v in self.codigos.items()}

    def _candidatas(self, sku: str) -> set[str]:
        out: set[str] = set()
        for pedaco in sku_prefixes(sku):
            out |= self._por_codigo.get(pedaco, set())
        out |= self._por_base.get(sku.split("+", 1)[0].split(".", 1)[0], set())
        return out

    def numeros(self, numero: str) -> list[str]:
        n = numero.strip().lower()
        return sorted(
            k
            for k in self._candidatas(n)
            if numero_casa(n, self.departamento, self.codigos[k], self.outras[k])
        )

    def anuncio(self, sku: str | None) -> list[str]:
        s = (sku or "").strip().lower()
        if not s:
            return []
        return sorted(
            k
            for k in self._candidatas(s)
            if sku_casa_no_departamento(
                s,
                dept=self.departamento,
                sku_full_set=set(self.codigos[k]),
                sku_base_set=set(self._bases[k]),
                skus_outras_linhas=self.outras[k],
            )
        )


REAPROVEITAR = "reaproveitada"
CRIAR = "criada"
DESATIVAR = "desativada"
PROTEGIDA = "protegida (não desativo sem ok)"
SEGURADA = "segura por Insumos/sem centro (não desativo)"
# M-584 item 4: a protegida que tem algum código fora das linhas que ficam fica ativa SÓ com
# esses códigos (pendência).
REDUZIR = "reduzida (fica só com os códigos que nenhuma outra linha tem)"
MOTIVO_JUNTADA = "Produto modelo saiu da regra"
# M-617: a linha que sai e o Kit N que esvazia porque o produto foi excluído no cadastro.
MOTIVO_EXCLUIDO = "produto excluído na tabela de produtos"
COLUNAS = (
    "sku",
    "name",
    "segment_id",
    "garantia_meses",
    *(f"cost_kit{k}" for k in KITS),
    "is_active",
)
# M-526 (fechamento): a linha NOVA nasce com estes campos da linha de onde vieram mais números do
# grupo (`_origem`) — o custo das colunas de catálogo (calc.py usa o preco_catalogo da linha), o
# certificado, o "no catálogo", a prioridade antiga, o EAN e a pasta do MEGA (fotos e embalagens,
# com as contagens). Os códigos que vão para a linha nova mostravam o EAN e as fotos/embalagens da
# linha de origem (cadastro do produto, ERP, portal das agências, sites, reserva de EAN do
# Produtos 2); sem herdar, perderiam as fotos até alguém ligar a pasta à mão, e a carga de EAN da
# M-529 (o EAN da linha copiado para os códigos dela) não acharia o deles. NÃO vai
# midias_contadas_em (a nova nasce "nunca contada"; o robô do MEGA conta às 07h25). Sem origem,
# vazios (como o POST da tela). A linha reaproveitada ou reativada (o mesmo id) fica com os dela:
# só COLUNAS mudam.
HERDADOS = (
    "preco_catalogo",
    "certificacao_id",
    "in_catalog",
    "prioridade_estoque",
    "ean",
    "fotos_url",
    "fotos_path",
    "fotos_count",
    "videos_count",
    "embalagens_url",
    "embalagens_path",
    "embalagens_count",
)


@dataclass
class Mudanca:
    """O que acontece com uma linha. `novos` = os valores de COLUNAS depois (CRIAR: todos, mais os
    HERDADOS da `origem` quando há; os outros: só os que mudam). `vieram` = número → linhas de
    onde veio (só os que mudam de linha)."""

    acao: str
    linha: LinhaHoje | None = None
    grupo: Grupo | None = None
    novos: dict = field(default_factory=dict)
    origem: LinhaHoje | None = None
    comuns: int = 0
    vieram: dict[str, list[LinhaHoje]] = field(default_factory=dict)
    motivos: list[str] = field(default_factory=list)
    chave_nova: str = ""  # CRIAR: a chave da linha nova no plano ("nova:N")
    # M-584 item 4: as linhas que ficam com os códigos desta (DESATIVAR/REDUZIR), a de mais
    # códigos primeiro.
    juntada_em: list[str] = field(default_factory=list)
    # M-584 item 5: o que ficou guardado nela diferente da que fica, por conta (preço fixado,
    # margem própria, Ads) — quem lê o banco preenche (linhas_do_cadastro_leitura).
    diferencas: list[str] = field(default_factory=list)
    # M-617: DESATIVAR porque o produto foi excluído no cadastro — os códigos da linha (sem a tag,
    # como a tela); e, na linha que fica, cost_kitN que esvazia → os Compostos "Kit N" excluídos.
    excluidos: list[str] = field(default_factory=list)
    kits_esvaziados: dict[int, list[str]] = field(default_factory=dict)

    @property
    def chave(self) -> str:
        return str(self.linha.id) if self.linha is not None else self.chave_nova

    @property
    def departamento(self) -> str:
        if self.grupo is not None:
            return self.grupo.departamento
        return (self.linha.departamento if self.linha is not None else "") or ""

    def valor(self, coluna: str):
        """O valor da coluna depois (o novo ou, sem mudança, o de hoje)."""
        if coluna in self.novos:
            return self.novos[coluna]
        if self.linha is None:
            return None
        return _valor_hoje(self.linha, coluna)


def _valor_hoje(linha: LinhaHoje, coluna: str):
    if coluna.startswith("cost_kit"):
        return linha.custos[int(coluna[8:]) - 1]
    if coluna == "is_active":
        return linha.ativa
    return getattr(linha, coluna)


@dataclass
class Plano:
    resultado: Resultado
    linhas: list[LinhaHoje]
    mudancas: list[Mudanca] = field(default_factory=list)
    # número → ids das linhas ativas de hoje que o têm (mesmo departamento ou qualquer um, se fora)
    antes: dict[str, list[UUID]] = field(default_factory=dict)
    # número → chave da linha depois (id ou "nova:N"); fora da tela Vendas: ausente
    depois: dict[str, str] = field(default_factory=dict)
    paradas: list[str] = field(default_factory=list)
    # M-584 item 6: código em duas linhas ativas no fim que o plano não resolveu (aviso).
    avisos: list[str] = field(default_factory=list)

    def com(self, acao: str) -> list[Mudanca]:
        return [m for m in self.mudancas if m.acao == acao]

    @property
    def gravam(self) -> list[Mudanca]:
        """As que mexem no banco: linha nova, linha que muda, reduzida e desativada."""
        return [
            m
            for m in self.mudancas
            if m.acao in (CRIAR, DESATIVAR, REDUZIR) or (m.acao == REAPROVEITAR and m.novos)
        ]

    def da_chave(self) -> dict[str, Mudanca]:
        return {m.chave: m for m in self.mudancas}


def dono_por_departamento(linhas: Sequence[LinhaHoje]) -> dict[str, UUID]:
    """O dono (user_id) mais comum das linhas de cada departamento (empate: o menor id); quem não
    tem linha fica com o mais comum de todas. A linha nova nasce com ele (o POST grava quem
    criou)."""

    def _mais_comum(ids: Iterable[UUID | None]) -> UUID | None:
        c = Counter(i for i in ids if i is not None)
        return min(c, key=lambda i: (-c[i], str(i))) if c else None

    geral = _mais_comum(linha.user_id for linha in linhas)
    out: dict[str, UUID] = {}
    for d in DEPARTAMENTOS:
        dono = _mais_comum(linha.user_id for linha in linhas if linha.departamento == d) or geral
        if dono is not None:
            out[d] = dono
    return out


def planejar(
    resultado: Resultado,
    linhas: Sequence[LinhaHoje],
    *,
    protecoes: Mapping[UUID, Sequence[str]] | None = None,
    desativar_protegidas: bool = False,
    reativar: bool = False,
    liberadas: Collection[UUID] = frozenset(),
    juntar: bool = False,
    por_exclusao: Collection[str] = frozenset(),
    kits_excluidos: Collection[str] = frozenset(),
) -> Plano:
    """O casamento do item 5 e o que muda em cada linha. PURA. `protecoes` = linha → motivos
    (anúncio ativo, preço fixado, cartão da Conferência). `reativar` (o acerto sozinho, item 7): o
    grupo que não achou linha ATIVA casa, pela mesma regra, com uma linha INATIVA do departamento
    (a que ficou sem códigos e foi desativada) — ela volta (o mesmo id, com o que pendura nela) em
    vez de nascer outra. A carga (item 5) não reativa: linha inativa não entra no casamento.
    `liberadas` (M-549 item 7, `linhas_da_queima`): as linhas que ficaram sem produto porque a
    regra da queima de estoque desligou os números delas — desativadas mesmo com proteção (a
    proteção vai junto nos motivos, com MOTIVO_QUEIMA). `juntar` (M-584, a chave
    config.vendas_linhas_sem_produto_modelo, com `agrupar(sem_modelo=True)`): o empate vai para a
    linha mais antiga (item 3), a linha sem grupo com todos os códigos nas linhas que ficam sai
    mesmo protegida e a protegida com códigos de fora fica só com eles (item 4), e o código em
    duas linhas ativas no fim é conferido (item 6). `por_exclusao` (M-617): números excluídos no
    cadastro que tiram a linha — a linha sem grupo com TODOS os códigos excluídos
    (`resultado.excluidos`) e algum deles aqui sai mesmo protegida (`excluida`). `kits_excluidos`
    (M-617): Compostos "Kit 2".."Kit 8" excluídos — a coluna cost_kitN da linha do aparelho fica
    vazia quando a linha não tem outro Kit N ativo."""
    protecoes = protecoes or {}
    plano = Plano(resultado, list(linhas), paradas=list(resultado.paradas))
    ativas = [linha for linha in linhas if linha.ativa and linha.departamento in DEPARTAMENTOS]
    por_dept: dict[str, list[LinhaHoje]] = defaultdict(list)
    for linha in ativas:
        por_dept[linha.departamento or ""].append(linha)
    indices = {
        d: IndiceLinhas(d, [(str(linha.id), linha.codigos) for linha in ls])
        for d, ls in por_dept.items()
    }

    def _linhas_do(numero: str, depts: Iterable[str]) -> list[UUID]:
        return [UUID(k) for d in depts if d in indices for k in indices[d].numeros(numero)]

    # Antes: cada número do cadastro (no grupo, kit do aparelho ou fora) → as linhas de hoje.
    for numero in [*resultado.numeros, *resultado.fora]:
        num = resultado.numeros.get(numero)
        dept = num.principal.departamento if num is not None else None
        ids = _linhas_do(numero, [dept] if dept else DEPARTAMENTOS)
        if ids:
            plano.antes[numero] = ids

    # A condição da linha de hoje: a dos números do cadastro que ela tem.
    condicao_da_linha: dict[UUID, frozenset[str]] = defaultdict(frozenset)
    for numero, ids in plano.antes.items():
        num = resultado.numeros.get(numero)
        if num is None:
            continue
        for i in ids:
            condicao_da_linha[i] = condicao_da_linha[i] | {
                titulo_norm(c) for c in num.principal.condicao
            }

    # Os pares (linha, grupo) com números em comum; os de mais em comum primeiro.
    por_id = {linha.id: linha for linha in ativas}
    pares: list[tuple] = []
    comuns: dict[tuple[UUID, int], int] = {}
    # M-584 item 9 (a volta): a linha empatada entre grupos fica com o que NÃO tem linha juntada
    # pela M-584 esperando por ele (a que saiu volta com o mesmo id, `_reativar`). Só no acerto
    # (`reativar`) e só com linha marcada `juntada` — sem ela (chave nunca ligada), como antes.
    dona_inativa = _grupos_com_dona_inativa(resultado, linhas) if reativar else set()
    for gi, g in enumerate(resultado.grupos):
        contagem: Counter = Counter()
        for numero in g.numeros:
            contagem.update(
                i for i in plano.antes.get(numero, ()) if por_id[i].departamento == g.departamento
            )
        for lid, n in contagem.items():
            linha = por_id[lid]
            mesma = (condicao_da_linha[lid] == g.chave_condicao) + (
                linha.segment_id == g.segment_id
            )
            comuns[(lid, gi)] = n
            # M-584 item 3: no empate, a mais antiga antes do menor id.
            idade = (_antiguidade(linha),) if juntar else ()
            pares.append((-n, -mesma, *idade, str(lid), gi in dona_inativa, gi, lid))
    pares.sort()
    linha_do_grupo: dict[int, UUID] = {}
    grupo_da_linha: dict[UUID, int] = {}
    for *_, gi, lid in pares:
        if gi in linha_do_grupo or lid in grupo_da_linha:
            continue
        linha_do_grupo[gi] = lid
        grupo_da_linha[lid] = gi
    reaproveitavel = dict(por_id)
    if reativar:
        _reativar(resultado, linhas, linha_do_grupo, grupo_da_linha, comuns, reaproveitavel)

    vazios = _kits_que_esvaziam(resultado, kits_excluidos)
    novas = 0
    for gi, g in enumerate(resultado.grupos):
        lid = linha_do_grupo.get(gi)
        if lid is not None:
            m = Mudanca(REAPROVEITAR, linha=reaproveitavel[lid], grupo=g, comuns=comuns[(lid, gi)])
        else:
            novas += 1
            origem = _origem(g, plano.antes, por_id)
            m = Mudanca(CRIAR, grupo=g, origem=origem, chave_nova=f"nova:{novas}")
        vz = vazios.get(gi, {})
        m.novos = _valores(m, vz)
        base = m.linha if m.linha is not None else m.origem
        m.kits_esvaziados = {
            k: ns
            for k, ns in sorted(vz.items())
            if base is not None and _valor_hoje(base, f"cost_kit{k}") is not None
        }
        plano.mudancas.append(m)
        for numero in g.numeros:
            plano.depois[numero] = m.chave
    for numero, (aparelho, _) in resultado.kit_do_aparelho.items():
        if aparelho in plano.depois:
            plano.depois[numero] = plano.depois[aparelho]

    seguras = defaultdict(list)
    for numero, motivo in resultado.fora.items():
        if motivo in FORA_SEGURA_LINHA:
            for i in plano.antes.get(numero, ()):
                seguras[i].append(f"{numero} ({motivo})")
    # M-584 item 4: as linhas que ficam com os grupos (para saber se os códigos da linha sem
    # grupo já estão numa linha que fica).
    ficam = _codigos_das_que_ficam(plano.mudancas) if juntar else {}
    numeros_da_linha: dict[UUID, set[str]] = defaultdict(set)
    for numero, ids in plano.antes.items():
        for i in ids:
            numeros_da_linha[i].add(numero)
    for linha in sorted(ativas, key=lambda x: str(x.id)):
        if linha.id in grupo_da_linha:
            continue
        protegida = bool(protecoes.get(linha.id)) and not desativar_protegidas
        excluidos = excluida(
            linha, numeros_da_linha.get(linha.id, set()), resultado.excluidos, por_exclusao
        )
        if seguras.get(linha.id):
            m = Mudanca(SEGURADA, linha=linha, motivos=seguras[linha.id])
        elif excluidos:
            # M-617: o produto foi excluído no cadastro — sai mesmo protegida.
            m = Mudanca(
                DESATIVAR,
                linha=linha,
                novos={"is_active": False},
                motivos=list(protecoes.get(linha.id, ())),
                excluidos=excluidos,
            )
        elif juntar and linha.id not in liberadas:
            m = _sem_grupo_juntando(linha, plano, ficam, protecoes, protegida)
        elif protegida and linha.id not in liberadas:
            m = Mudanca(PROTEGIDA, linha=linha, motivos=list(protecoes[linha.id]))
        else:
            m = Mudanca(DESATIVAR, linha=linha, novos={"is_active": False})
            m.motivos = list(protecoes.get(linha.id, ()))
            if linha.id in liberadas:
                m.motivos.append(MOTIVO_QUEIMA)
        plano.mudancas.append(m)
        if m.acao != DESATIVAR:
            for c in pecas_da_linha(m.valor("sku")):
                plano.depois.setdefault(c, m.chave)

    # O que ficou de fora (inativo, Vendas = Não…) só sai da tela Vendas se nenhuma linha de depois
    # o tem pelo mesmo corte (ex.: a001.sa inativo continua casando com a linha do a001).
    finais: dict[str, list[tuple[str, frozenset[str]]]] = defaultdict(list)
    for m in plano.mudancas:
        if m.acao != DESATIVAR:
            finais[m.departamento].append((m.chave, frozenset(pecas_da_linha(m.valor("sku")))))
    depois_idx = {d: IndiceLinhas(d, ls) for d, ls in finais.items()}
    for numero, ids in plano.antes.items():
        if numero in plano.depois:
            continue
        for d in dict.fromkeys(por_id[i].departamento or "" for i in ids):
            achadas = depois_idx[d].numeros(numero) if d in depois_idx else []
            if achadas:
                plano.depois[numero] = achadas[0]
                break

    # De onde veio cada número que muda de linha (o Histórico diz).
    for m in plano.mudancas:
        if m.grupo is None:
            continue
        for numero in m.grupo.numeros:
            de = [por_id[i] for i in plano.antes.get(numero, ()) if str(i) != m.chave]
            if de:
                m.vieram[numero] = de
    if juntar:
        _conferir_duas_linhas(plano)
    _conferir_chave_unica(plano)
    return plano


# --------------------------------------------------------------- M-617 (produto excluído)


def excluida(
    linha: LinhaHoje,
    numeros: Collection[str],
    excluidos: Collection[str],
    por_exclusao: Collection[str],
) -> list[str]:
    """M-617: os códigos da linha (sem a tag), se ela sai porque o produto foi excluído; [] se não.
    Sai quando TODOS os códigos dela e todos os números do cadastro que casam com ela estão
    excluídos (`excluidos` = só os do CSV com todos os códigos "deleted"; o que falta no CSV não
    conta e a linha fica como antes) e algum está em `por_exclusao`. PURA."""
    codigos = linha.codigos
    if not por_exclusao or not codigos or not numeros:
        return []
    exc = set(excluidos)
    if not (codigos <= exc and set(numeros) <= exc):
        return []
    if not (codigos | set(numeros)) & set(por_exclusao):
        return []
    return sorted(codigos, key=ordem_natural)


def _kits_que_esvaziam(
    resultado: Resultado, kits_excluidos: Collection[str]
) -> dict[int, dict[int, list[str]]]:
    """M-617: grupo (índice) → N → os Compostos "Kit N" excluídos cuja coluna cost_kitN fica
    vazia: o grupo do aparelho não tem outro "Kit N" ativo (Kit 2 a Kit 8)."""
    if not kits_excluidos:
        return {}
    gi_do_numero = {n: gi for gi, g in enumerate(resultado.grupos) for n in g.numeros}
    out: dict[int, dict[int, list[str]]] = defaultdict(lambda: defaultdict(list))
    for numero in sorted(set(kits_excluidos), key=ordem_natural):
        par = resultado.kit_excluido.get(numero)
        if par is None:
            continue
        aparelho, n_kit = par
        gi = gi_do_numero.get(aparelho)
        if gi is None or n_kit in resultado.grupos[gi].kits:
            continue
        out[gi][n_kit].append(numero)
    return {gi: dict(v) for gi, v in out.items()}


def texto_excluida(m: Mudanca) -> str:
    """M-617: a frase do Histórico da linha que sai / do Kit N que esvazia."""
    partes = []
    if m.excluidos:
        partes.append(f"desativada: {MOTIVO_EXCLUIDO} ({', '.join(m.excluidos)})")
    for k, numeros in sorted(m.kits_esvaziados.items()):
        if f"cost_kit{k}" in m.novos:
            partes.append(f"Kit {k} esvaziado: {MOTIVO_EXCLUIDO} ({', '.join(numeros)})")
    return "; ".join(partes)


# --------------------------------------------------------------- M-584 (o Produto modelo sai)


def _grupos_com_dona_inativa(resultado: Resultado, linhas: Sequence[LinhaHoje]) -> set[int]:
    """Os grupos (índice) com número numa linha INATIVA juntada pela M-584 (`juntada`), do mesmo
    departamento (pelo mesmo corte). Inativa por outro motivo (a carga da M-526, sem códigos…) não
    conta: o empate fica como sempre foi."""
    por_dept: dict[str, list[tuple[str, frozenset[str]]]] = defaultdict(list)
    for x in linhas:
        if not x.ativa and x.juntada and x.departamento in DEPARTAMENTOS:
            por_dept[x.departamento or ""].append((str(x.id), x.codigos))
    if not por_dept:
        return set()
    indices = {d: IndiceLinhas(d, ls) for d, ls in por_dept.items()}
    return {
        gi
        for gi, g in enumerate(resultado.grupos)
        if g.departamento in indices and any(indices[g.departamento].numeros(n) for n in g.numeros)
    }


def _antiguidade(linha: LinhaHoje) -> tuple:
    """A ordem da mais antiga (sem data: depois de todas)."""
    return (linha.criada_em is None, linha.criada_em)


def _codigos_das_que_ficam(mudancas: Sequence[Mudanca]) -> dict[str, dict[str, list[str]]]:
    """Por departamento, código (o texto do sku depois) → as linhas que ficam com um grupo
    (reaproveitada, reativada ou nova)."""
    out: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for m in mudancas:
        if m.grupo is not None:
            for c in pecas_da_linha(m.valor("sku")):
                out[m.departamento][c].append(m.chave)
    return out


def _sem_grupo_juntando(
    linha: LinhaHoje,
    plano: Plano,
    ficam: Mapping[str, IndiceLinhas],
    protecoes: Mapping[UUID, Sequence[str]],
    protegida: bool,
) -> Mudanca:
    """M-584 item 4: a linha sem grupo. Todos os códigos dela numa linha que fica → desativada,
    MESMO protegida (juntada; guarda os códigos). Algum código fora: protegida fica só com esses
    (REDUZIR, pendência); sem proteção, desativada. Nenhum código numa linha que fica: como antes
    (protegida fica, PROTEGIDA; sem proteção, desativada). O código é "de uma linha que fica" se
    está LITERALMENTE no sku dela, ou se é número de um grupo (ou, no Celular, o Composto "Kit N"
    do aparelho, que vai para o cost_kitN dela) — pelo `plano.depois`. Nunca pelo corte do código
    base: "uaf001m1.2l" fora do cadastro não é da linha "uaf001m1.4l" (o anúncio do pote de 2,5 L
    receberia o preço do de 4 L); a linha fica protegida, como antes."""
    idx = ficam.get(linha.departamento or "", {})
    chaves_grupo = {m.chave for m in plano.mudancas if m.grupo is not None}
    destinos: Counter = Counter()
    sobram: list[str] = []
    for c in sorted(linha.codigos, key=ordem_natural):
        achadas = list(idx.get(c, ()))
        if not achadas and plano.depois.get(c) in chaves_grupo:
            achadas = [plano.depois[c]]
        if achadas:
            destinos[achadas[0]] += 1
        else:
            sobram.append(c)
    motivos = list(protecoes.get(linha.id, ()))
    if not destinos:
        if protegida:
            return Mudanca(PROTEGIDA, linha=linha, motivos=motivos)
        return Mudanca(DESATIVAR, linha=linha, novos={"is_active": False}, motivos=motivos)
    juntada_em = [k for k, _ in sorted(destinos.items(), key=lambda kv: (-kv[1], kv[0]))]
    if sobram and protegida:
        return Mudanca(
            REDUZIR,
            linha=linha,
            novos={"sku": ",".join(sobram)},
            motivos=motivos,
            juntada_em=juntada_em,
        )
    return Mudanca(
        DESATIVAR, linha=linha, novos={"is_active": False}, motivos=motivos, juntada_em=juntada_em
    )


def _conferir_duas_linhas(plano: Plano) -> None:
    """M-584 item 6: nenhum código em duas linhas ativas no fim — fica só na do grupo dele. A
    reduzida perde o código que outra linha (não reduzida) também tem (vazia, é desativada); a
    SEGURADA (Insumos, sem Centro de custo) perde o que a linha de um grupo tem (vira reduzida,
    nunca vazia). A reduzida cujo sku novo bateria na chave única (user_id, sku, department) com
    outra linha volta a ser como era (protegida/segurada, com aviso) — senão o acerto inteiro
    pararia. O que sobra (protegida, duas reduzidas) vira aviso. Termina: cada volta tira um código
    de uma linha que nunca ganha código, ou devolve de vez uma reduzida (`voltou`)."""
    era = {m.chave: m.acao for m in plano.mudancas}
    voltou: set[str] = set()
    while _tirar_um_codigo_repetido(plano, voltou) or _desfazer_reduzida_que_bate(
        plano, era, voltou
    ):
        pass
    for (dept, codigo), ms in sorted(_linhas_de_cada_codigo(plano).items()):
        if len(ms) > 1:
            plano.avisos.append(
                f"{P_DUAS_LINHAS}: {codigo} ({dept}) — "
                + " e ".join(f"{_rotulo_depois(m)} [{m.acao}]" for m in ms)
            )


def _tirar_um_codigo_repetido(plano: Plano, voltou: Collection[str]) -> bool:
    """O 1º código em duas linhas ativas que dá para tirar de alguma: fica na do grupo (ou na que
    não é reduzida) e sai das outras. True se tirou."""
    for (_, codigo), ms in sorted(_linhas_de_cada_codigo(plano).items()):
        if len(ms) < 2:
            continue
        do_grupo = [m for m in ms if m.grupo is not None]
        fixas = [m for m in ms if m.acao != REDUZIR]
        fica = (do_grupo or fixas or [None])[0]
        if fica is None:
            continue
        tirar = [
            m
            for m in ms
            if m is not fica
            and m.chave not in voltou
            and (
                m.acao == REDUZIR
                or (m.acao == SEGURADA and do_grupo and len(pecas_da_linha(m.valor("sku"))) > 1)
            )
        ]
        if not tirar:
            continue
        for m in tirar:
            resto = [c for c in pecas_da_linha(m.valor("sku")) if c != codigo]
            if resto:
                m.acao = REDUZIR
                m.novos = {"sku": ",".join(resto)}
            else:
                m.acao = DESATIVAR
                m.novos = {"is_active": False}
            if fica.chave not in m.juntada_em:
                m.juntada_em.append(fica.chave)
            if plano.depois.get(codigo) == m.chave:
                plano.depois[codigo] = fica.chave
        return True
    return False


def _desfazer_reduzida_que_bate(plano: Plano, era: Mapping[str, str], voltou: set[str]) -> bool:
    """A 1ª reduzida cujo sku novo bate na chave única com outra linha (ativa ou não) volta a ser
    como era, com aviso. True se devolveu uma."""
    na_carga = {m.linha.id for m in plano.mudancas if m.linha is not None}
    chaves: Counter = Counter(
        (m.linha.user_id, m.valor("sku"), m.linha.department)
        for m in plano.mudancas
        if m.linha is not None and m.linha.department is not None
    )
    chaves.update(
        (x.user_id, x.sku, x.department)
        for x in plano.linhas
        if x.id not in na_carga and x.department is not None
    )
    for m in sorted(plano.com(REDUZIR), key=lambda x: x.chave):
        assert m.linha is not None
        if m.chave in voltou or m.linha.department is None:
            continue
        novo = m.valor("sku")
        if chaves[(m.linha.user_id, novo, m.linha.department)] < 2:
            continue
        m.acao = era[m.chave] if era[m.chave] in (PROTEGIDA, SEGURADA) else PROTEGIDA
        m.novos = {}
        m.juntada_em = []
        voltou.add(m.chave)
        plano.avisos.append(
            f"{P_REDUZIDA_BATE}: {m.linha.rotulo} continua com todos os códigos — o sku {novo} "
            "já é de outra linha do mesmo dono e departamento"
        )
        return True
    return False


def _rotulo_depois(m: Mudanca) -> str:
    """A linha como fica (nome e sku depois)."""
    nova = " (nova)" if m.linha is None else ""
    return f"“{m.valor('name')}” [{m.valor('sku')}]{nova}"


def _linhas_de_cada_codigo(plano: Plano) -> dict[tuple[str, str], list[Mudanca]]:
    """(departamento, código) → as linhas ativas no fim que o têm (pelo texto do sku)."""
    out: dict[tuple[str, str], list[Mudanca]] = defaultdict(list)
    for m in plano.mudancas:
        if m.acao == DESATIVAR:
            continue
        for c in pecas_da_linha(m.valor("sku")):
            out[(m.departamento, c)].append(m)
    return out


def diferencas_da_juntada(sai: LinhaHoje, fica: Mudanca) -> list[str]:
    """M-584 item 5 (o que a linha que sai tem diferente da que fica, do que mora na linha):
    preço de catálogo, "no catálogo", pasta do MEGA, garantia e certificado. Preço fixado,
    margem própria e Ads (por conta) a simulação compara à parte. PURA."""

    def _depois(coluna: str):
        if coluna in fica.novos:
            return fica.novos[coluna]
        return _valor_hoje(fica.linha, coluna) if fica.linha is not None else None

    out = []
    for coluna, rotulo in (
        ("preco_catalogo", "preço de catálogo"),
        ("in_catalog", "no catálogo"),
        ("fotos_path", "pasta do MEGA"),
        ("garantia_meses", "garantia"),
        ("certificacao_id", "certificado"),
    ):
        a, b = _valor_hoje(sai, coluna), _depois(coluna)
        if coluna == "preco_catalogo":
            a, b = centavos(a), centavos(b)
        if a != b:
            out.append(f"{rotulo}: {a if a is not None else '—'} × {b if b is not None else '—'}")
    return out


def pares_da_juntada(plano: Plano) -> list[tuple[Mudanca, Mudanca]]:
    """(a que sai ou é reduzida, a que fica com mais códigos dela) de cada linha juntada."""
    por_chave = plano.da_chave()
    return [
        (m, por_chave[m.juntada_em[0]])
        for m in plano.mudancas
        if m.juntada_em and m.acao in (DESATIVAR, REDUZIR) and m.juntada_em[0] in por_chave
    ]


def _onde(plano: Plano, chave: str) -> str:
    m = plano.da_chave().get(chave)
    if m is None or m.linha is None:
        nome = m.valor("name") if m is not None else chave
        return f"“{nome}” (linha nova)"
    return f"{m.linha.id} “{m.valor('name')}”"


def texto_juntada(m: Mudanca, plano: Plano) -> str:
    """A frase do Histórico da linha que sai (M-584 item 4): "linha desativada, juntada em <id>
    “nome” (Produto modelo saiu da regra)", com as proteções que ficam nela e o que ela tem
    diferente da que fica (item 5)."""
    onde = " e ".join(_onde(plano, k) for k in m.juntada_em)
    if m.acao == REDUZIR:
        texto = (
            f"linha reduzida a {m.valor('sku')} (os códigos que nenhuma outra linha tem); o resto "
            f"juntado em {onde} ({MOTIVO_JUNTADA})"
        )
    else:
        texto = f"linha desativada, juntada em {onde} ({MOTIVO_JUNTADA})"
    if m.motivos:
        texto += f"; ficam nela: {'; '.join(m.motivos)}"
    por_chave = plano.da_chave()
    fica = por_chave.get(m.juntada_em[0]) if m.juntada_em else None
    difs = [*(diferencas_da_juntada(m.linha, fica) if fica and m.linha else []), *m.diferencas]
    if difs:
        texto += f"; diferente da que fica: {'; '.join(difs)}"
    return texto


def diferencas_das_juntadas(plano: Plano) -> list[str]:
    """M-584 item 5, para o log: as juntadas com algo diferente da que fica."""
    out = []
    for sai, fica in pares_da_juntada(plano):
        assert sai.linha is not None
        difs = [*diferencas_da_juntada(sai.linha, fica), *sai.diferencas]
        if difs:
            out.append(
                f"{P_JUNTADA_DIFERENTE}: {sai.linha.rotulo} → {_rotulo_mudanca(fica)} — "
                + "; ".join(difs)
            )
    return out


def aplicar(plano: Plano) -> list[LinhaHoje]:
    """As linhas como ficariam depois de gravar o plano (para simular a VOLTA, item 9): a de
    hoje com os valores novos; a nova com um id de mentira estável (pela chave do plano). PURA."""
    out: list[LinhaHoje] = []
    mexidas: set[UUID] = set()
    for m in plano.mudancas:
        base = m.linha
        if base is None:
            base = LinhaHoje(
                id=uuid5(NAMESPACE_URL, f"m584:{m.chave}"),
                departamento=m.departamento,
                sku="",
                name="",
                segment_id=None,
                user_id=m.origem.user_id if m.origem is not None else None,
            )
        else:
            mexidas.add(base.id)
        campos: dict = {}
        for coluna, valor in m.novos.items():
            if coluna.startswith("cost_kit"):
                custos = list(campos.get("custos", base.custos))
                custos[int(coluna[8:]) - 1] = valor
                campos["custos"] = tuple(custos)
            elif coluna == "is_active":
                campos["ativa"] = bool(valor)
                if not valor and m.juntada_em:
                    # O Histórico da gravação diria "juntada em …" (a marca da volta).
                    campos["juntada"] = True
            elif hasattr(base, coluna):
                campos[coluna] = valor
        out.append(replace(base, **campos))
    out += [linha for linha in plano.linhas if linha.id not in mexidas]
    return sorted(out, key=lambda x: str(x.id))


# M-549 item 7: a linha que ficou sem produto porque a regra da queima de estoque desligou os
# números dela sai mesmo com anúncio ativo, preço fixado ou cartão da Conferência (decisão do
# dono: queima não vira pendência). Desativada, nunca apagada: quando a peça volta e a regra religa
# o número, a MESMA linha volta (`_reativar`), com os preços, o preço fixado, os vínculos e os
# cartões.
MOTIVO_QUEIMA = "queima de estoque sem Disponível (M-549)"


def linhas_da_queima(plano: Plano, queima: Collection[str]) -> set[UUID]:
    """As linhas sem grupo (que o plano desativaria ou seguraria por proteção) cujos números do
    cadastro foram TODOS desligados pela regra da queima (`queima` = os números com a marca
    produto_regras.vendas_desligado_pelo_sistema_em). Linha com algum número que saiu por outro
    motivo (Vendas desligado à mão, inativo…) não entra: a proteção dela continua. PURA."""
    if not queima:
        return set()
    numeros: dict[UUID, set[str]] = defaultdict(set)
    for numero, ids in plano.antes.items():
        for i in ids:
            numeros[i].add(numero)
    marcados = set(queima)
    return {
        m.linha.id
        for m in plano.mudancas
        if m.acao in (DESATIVAR, PROTEGIDA)
        and m.linha is not None
        and numeros.get(m.linha.id)
        and numeros[m.linha.id] <= marcados
    }


def _reativar(
    resultado: Resultado,
    linhas: Sequence[LinhaHoje],
    linha_do_grupo: dict[int, UUID],
    grupo_da_linha: dict[UUID, int],
    comuns: dict[tuple[UUID, int], int],
    reaproveitavel: dict[UUID, LinhaHoje],
) -> None:
    """Os grupos sem linha ativa contra as linhas INATIVAS do mesmo departamento, pelo mesmo
    corte e a mesma ordem (mais números em comum; empate: o menor id). Atualiza os dicionários."""
    inativas = [x for x in linhas if not x.ativa and x.departamento in DEPARTAMENTOS]
    if not inativas:
        return
    por_dept: dict[str, list[LinhaHoje]] = defaultdict(list)
    for linha in inativas:
        por_dept[linha.departamento or ""].append(linha)
        reaproveitavel[linha.id] = linha
    indices = {
        d: IndiceLinhas(d, [(str(x.id), x.codigos) for x in ls]) for d, ls in por_dept.items()
    }
    pares: list[tuple] = []
    for gi, g in enumerate(resultado.grupos):
        if gi in linha_do_grupo or g.departamento not in indices:
            continue
        contagem: Counter = Counter()
        for numero in g.numeros:
            contagem.update(UUID(k) for k in indices[g.departamento].numeros(numero))
        for lid, n in contagem.items():
            comuns[(lid, gi)] = n
            pares.append((-n, str(lid), gi, lid))
    for _, _, gi, lid in sorted(pares):
        if gi in linha_do_grupo or lid in grupo_da_linha:
            continue
        linha_do_grupo[gi] = lid
        grupo_da_linha[lid] = gi


def _origem(
    g: Grupo, antes: Mapping[str, list[UUID]], por_id: Mapping[UUID, LinhaHoje]
) -> LinhaHoje | None:
    """A linha de hoje de onde vieram mais números do grupo (empate: o menor id)."""
    c: Counter = Counter()
    for numero in g.numeros:
        c.update(i for i in antes.get(numero, ()) if por_id[i].departamento == g.departamento)
    if not c:
        return None
    return por_id[min(c, key=lambda i: (-c[i], str(i)))]


def _valores(m: Mudanca, vazios: Collection[int] = ()) -> dict:
    """Os valores do grupo na linha: CRIAR = todos (e os HERDADOS da origem, se há); REAPROVEITAR
    = só os que mudam (os HERDADOS nunca: a linha fica com os dela). `vazios` (M-617): os N cujo
    cost_kitN fica vazio (o Composto "Kit N" excluído era o único da linha)."""
    g = m.grupo
    assert g is not None
    base = m.linha if m.linha is not None else m.origem

    def _hoje(coluna: str):
        return _valor_hoje(base, coluna) if base is not None else None

    if m.linha is not None and set(pecas_da_linha(m.linha.sku)) == set(g.numeros):
        sku = m.linha.sku  # os mesmos códigos: o texto fica (", " do Eletro, a ordem)
    else:
        sku = g.sku
    valores: dict = {
        "sku": sku,
        "name": g.nome,
        "segment_id": g.segment_id,
        "garantia_meses": g.garantia_meses
        if g.garantia_meses is not None
        else _hoje("garantia_meses"),
        "cost_kit1": g.custo if g.custo is not None else (_hoje("cost_kit1") or Decimal("0")),
        "is_active": True,
    }
    for k in KITS[1:]:
        coluna = f"cost_kit{k}"
        if k in g.custos_kit:
            valores[coluna] = g.custos_kit[k]
        else:
            valores[coluna] = None if k in vazios else _hoje(coluna)
    if m.linha is None:
        if m.origem is not None:
            valores.update({c: _valor_hoje(m.origem, c) for c in HERDADOS})
        return valores
    return {c: v for c, v in valores.items() if not _igual(c, v, _valor_hoje(m.linha, c))}


def _igual(coluna: str, a, b) -> bool:
    if coluna.startswith("cost_kit"):
        return centavos(a) == centavos(b)
    return a == b


def _conferir_chave_unica(plano: Plano) -> None:
    """A chave única (user_id, sku, department) depois: só a linha com department preenchido
    disputa (NULL nunca repete). Duas linhas com a mesma chave no fim → parada."""
    vistos: dict[tuple, str] = {}
    na_carga = {m.linha.id for m in plano.mudancas if m.linha is not None}
    finais = [
        (m.linha.id, m.linha.user_id, m.valor("sku"), m.linha.department)
        for m in plano.mudancas
        if m.linha is not None
    ] + [
        (linha.id, linha.user_id, linha.sku, linha.department)
        for linha in plano.linhas
        if linha.id not in na_carga
    ]
    for lid, dono, sku, dept in finais:
        if dept is None:
            continue
        chave = (dono, sku, dept)
        if chave in vistos:
            plano.paradas.append(
                f"o sku “{sku}” ficaria em duas linhas do mesmo dono e departamento "
                f"({vistos[chave]} e {lid})"
            )
        vistos[chave] = str(lid)


def ordenar_trocas(trocas: Sequence[tuple[str, object, object, str, str]]) -> list[str]:
    """A ordem de gravar trocas de sku sem bater na chave única (user_id, sku, department) no meio
    do caminho: `trocas` = (chave, dono, department, sku de hoje, sku depois). A que fica com o sku
    que outra ainda tem vai depois dela; department vazio nunca disputa. Ciclo → ValueError."""
    pendentes = list(trocas)
    atual = {(d, s, dep): k for k, d, dep, s, _ in pendentes if dep is not None}
    ordem: list[str] = []

    def _livre(t: tuple[str, object, object, str, str]) -> bool:
        k, dono, dep, sku_hoje, sku_novo = t
        return dep is None or sku_novo == sku_hoje or atual.get((dono, sku_novo, dep), k) == k

    while pendentes:
        livre = next((t for t in pendentes if _livre(t)), None)
        if livre is None:
            raise ValueError("troca de sku em ciclo entre linhas do mesmo dono e departamento")
        pendentes.remove(livre)
        k, dono, dep, sku_hoje, sku_novo = livre
        ordem.append(k)
        if dep is not None:
            atual.pop((dono, sku_hoje, dep), None)
            atual[(dono, sku_novo, dep)] = k
    return ordem


def ordem_de_gravar(plano: Plano) -> list[Mudanca]:
    """As mudanças do plano na ordem de gravar: as linhas de hoje por `ordenar_trocas`, depois as
    novas (department vazio: nunca disputam)."""
    por_chave = {m.chave: m for m in plano.gravam}
    trocas = [
        (m.chave, m.linha.user_id, m.linha.department, m.linha.sku, m.valor("sku"))
        for m in plano.gravam
        if m.linha is not None
    ]
    return [por_chave[k] for k in ordenar_trocas(trocas)] + [
        m for m in plano.gravam if m.linha is None
    ]


def texto_veio_de(m: Mudanca) -> str:
    """A frase do Histórico: de onde veio cada número que mudou de linha."""
    partes = []
    for numero in sorted(m.vieram, key=ordem_natural):
        partes.append(
            f"{numero} veio de " + " e ".join(f"“{linha.name}”" for linha in m.vieram[numero])
        )
    return "; ".join(partes)


# --------------------------------------------------------------- o acerto sozinho (item 7)


def _rotulo_mudanca(m: Mudanca) -> str:
    if m.linha is not None:
        return m.linha.rotulo
    return f"“{m.valor('name')}” [{m.valor('sku')}] (nova)"


def plano_do_acerto(plano: Plano) -> tuple[Plano, list[str]]:
    """O plano do acerto sozinho da linha (item 7): o mesmo `planejar` (com `reativar`), menos o
    que o acerto NUNCA faz sozinho, e as pendências (texto para a tela e o registro). PURA.

    * Número com mais de uma Descrição: não resolve. As linhas ligadas a ele — a linha de hoje que
      o tem, a do grupo para onde iria e, pelos números em comum, tudo que anda junto com essas
      (os componentes do casamento) — ficam como estão; o resto do cadastro acerta.
    * Linha protegida (anúncio ativo, preço fixado, cartão da Conferência) que ficou sem produto:
      não desativa (já vem PROTEGIDA de `planejar` sem `desativar_protegidas`); vira pendência.
    * O que sobra é conferido de novo (chave única, ordem de gravar): parada aqui = nada grava.
    """
    res = plano.resultado
    pai: dict[str, str] = {}

    def raiz(x: str) -> str:
        pai.setdefault(x, x)
        while pai[x] != x:
            pai[x] = pai[pai[x]]
            x = pai[x]
        return x

    def unir(a: str, b: str) -> None:
        pai[raiz(a)] = raiz(b)

    for m in plano.mudancas:
        raiz(m.chave)
        # M-584: a que sai juntada anda com a que fica (fica congelada junto, nunca aponta para
        # uma linha fora do plano do acerto).
        for k in m.juntada_em:
            unir(m.chave, k)
        if m.grupo is None:
            continue
        numeros = [*m.grupo.numeros, *(n for ns in m.grupo.kits.values() for n in ns)]
        for numero in numeros:
            for lid in plano.antes.get(numero, ()):
                unir(m.chave, str(lid))
    sementes: set[str] = set()
    for numero in res.numeros_parados:
        sementes.update(str(i) for i in plano.antes.get(numero, ()))
        if numero in plano.depois:
            sementes.add(plano.depois[numero])
    presas = {raiz(s) for s in sementes}
    congeladas = {m.chave for m in plano.mudancas if raiz(m.chave) in presas}

    pendencias = [f"{P_DUAS_DESCRICOES}: {p}" for p in res.paradas]
    gravariam = {m.chave for m in plano.gravam}
    for m in plano.mudancas:
        if m.chave in congeladas and m.chave in gravariam:
            pendencias.append(f"{P_FICOU}: {_rotulo_mudanca(m)}")
    for m in plano.com(PROTEGIDA):
        assert m.linha is not None
        pendencias.append(f"{P_PROTEGIDA}: {m.linha.rotulo} — {'; '.join(m.motivos)}")
    for m in plano.com(REDUZIR):  # M-584 item 4
        if m.chave in congeladas:
            continue
        assert m.linha is not None
        pendencias.append(
            f"{P_REDUZIDA}: {m.linha.rotulo} fica só com {m.valor('sku')} — {'; '.join(m.motivos)}"
        )
    pendencias += plano.avisos  # M-584 item 6 (já começam com P_DUAS_LINHAS/P_REDUZIDA_BATE)
    acerto = Plano(
        res,
        plano.linhas,
        mudancas=[m for m in plano.mudancas if m.chave not in congeladas],
        antes=plano.antes,
        depois=plano.depois,
        avisos=list(plano.avisos),
    )
    _conferir_chave_unica(acerto)
    try:
        ordem_de_gravar(acerto)
    except ValueError as e:
        acerto.paradas.append(str(e))
    pendencias += [f"{P_NADA}: {p}" for p in acerto.paradas]
    return acerto, pendencias


# As pendências do acerto sozinho (o começo de cada texto).
P_DUAS_DESCRICOES = "Número com mais de uma Descrição (acerte o cadastro)"
P_FICOU = "Linha que ficou como está até acertar a Descrição"
P_PROTEGIDA = "Linha sem produto do cadastro que NÃO desativo sozinho"
P_NADA = "Nada foi acertado nesta volta"
# M-584 (chave vendas_linhas_sem_produto_modelo ligada)
P_REDUZIDA = "Linha juntada que ficou só com os códigos que nenhuma outra tem"
P_REDUZIDA_BATE = "Linha que não pôde ficar só com os códigos dela (o sku já existe)"
P_DUAS_LINHAS = "Código em duas linhas ativas da tela Vendas"
P_JUNTADA_DIFERENTE = "Linha juntada com algo diferente da que fica"
