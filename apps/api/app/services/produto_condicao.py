"""Cor e Condição (Avulso / Novo / Salvado) do produto pelo CAMPO, num lugar só (30/11/2026).

Pedido do Eduardo: a tela "Produtos 2" passa a valer em paralelo com o Bling (o Bling continua
mandando no cadastro e no nome do produto), e a COR e a marca AVULSO/SALVADO deixam de depender do
TÍTULO: moram nos campos que já existem —

  • Cor      = `produto_regras.cor_id` → `produto_cadastros` (tipo de chave 'cor', M-107);
  • Condição = `produto_regra_condicoes` (sku_base × condicao_id, M-122), com os três nomes que
    nascem com o tipo de chave 'condicao': Avulso, Novo e Salvado.

A chave é sempre o `sku_base` (o código sem a tag de envio, `produto_regras.sku_base`): dg019.ra
e dg019.sp dividem a Cor e a Condição; o kit (dg019.ra+a020.ra → dg019+a020) tem as suas.

O que mora aqui:

* `chave_da_condicao(nome)` — as três condições têm chave FIXA ('avulso', 'novo', 'salvado'),
  reconhecida pelo NOME do cadastro normalizado (sem acento, minúsculas, sem espaços nas pontas).
  Por isso esses três nomes não trocam nem saem (routers/produto_cadastros, 409
  `condicao_nome_fixo`); outras condições continuam livres e não têm chave.

* `carregar_leitor(session)` → `LeitorProduto`: lido UMA vez por operação (três consultas, nunca
  uma por produto) e perguntado quantas vezes for preciso: `condicoes(sku)`, `marcado(sku)`,
  `cor(sku)`, `eh_avulso(sku, nome)` e `eh_salvado(sku, nome)`. Desde a M-195 também
  `nomes(sku)`: os nomes marcados, A–Z, como o Produtos 2 mostra (a coluna Condição da Tabela de
  Preços usa este; ele NÃO olha o título, porque a lista do Produtos 2 também não olha).

  REGRA DE TRANSIÇÃO (enquanto os campos não estão todos preenchidos — no dia em que isto foi ao
  ar a Condição tinha 0 linhas em produção):
    - SE o produto tem ALGUMA condição marcada (qualquer uma, também as criadas na tela), vale o
      campo: é avulso só se "Avulso" está marcado, é salvado só se "Salvado" está marcado — o
      título não é olhado;
    - SE não tem nenhuma, vale a regra pelo nome (`condicao_pelo_nome`): SALVADO ou AVARIAD*
      (avariado, avariada…) = Salvado; AVULSO = Avulso; palavra inteira, sem diferenciar
      maiúsculas. M-201 (30/11/2026): com AVULSO E SALVADO/AVARIAD* no nome é SÓ Salvado ("não
      existe condição avulso salvado"); "Novo" nunca sai do nome.

* `ler_titulo(nome, cores)` — leitor PURO do título do Bling (a mesma regra conferida contra os
  2.374 produtos ativos em 30/11): o título sem a cor e sem AVULSO/SALVADO, a cor (o nome oficial
  da lista ou None) e os dois sinais. Nunca trata como cor o que não está na lista.

* `gravar_condicoes` — M-201 (30/11/2026): a gravação da Condição do PUT /api/produto-regras/{sku}
  (routers/produto_regras), num lugar só, para a rota e para as cargas: UMA condição só por produto
  (ou nenhuma). Trava o produto (pela chave) enquanto confere e grava; a lista inteira com mais de
  uma, ou marcar uma por cima de outra que continua, é recusada (`CondicaoUmaSoError`, "Escolha uma
  condição só."). Desmarcar sempre pode (o produto que ainda tem duas, de antes, sai delas assim).

* `marcar_condicao` e `gravar_cor_se_vazia` — a escrita das cargas e da Devolução, IDEMPOTENTE, com
  os mesmos comandos do PUT e as mesmas conferências (a condição tem de ser do tipo Condição; a
  cor, do tipo Cor). Só ACRESCENTAM: nenhuma condição é desmarcada nem trocada (produto que já tem
  OUTRA condição fica como está, `motivo="ja_tem_outra"`) e nenhuma cor é trocada. NÃO fazem
  commit — quem chama decide.
  O Histórico é o gatilho do banco: registra sozinho quando a gravação acontece dentro do pedido
  de uma pessoa (a transação já vem marcada, historico/banco.py); rodando por script ou robô não
  há pedido, então fica só o `criado_por`/`atualizado_por` (o `ator`, que pode ser None).

* `marcar_produto_criado` — o que a Devolução faz quando cria um código novo
  (services/devolution_stock_return): marca Avulso — ou, desde a M-201, SÓ Salvado quando voltou
  como usado OU quando o produto original já é salvado (o nome do código novo diz "AVULSO
  SALVADO", que pela regra do nome é Salvado) — e copia a Cor do produto original.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import delete, func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ProdutoCadastro, ProdutoCadastroTipo, ProdutoRegra, ProdutoRegraCondicao
from app.models.produto_cadastro import CHAVE_CONDICAO, CHAVE_COR
from app.services.produto_cadastros import ordem as ordem_nome
from app.services.produto_regras import base_valida, sku_base
from app.services.sku_tag_envio import tags_de_envio

# --------------------------------------------------------------- as três chaves fixas

CHAVE_AVULSO = "avulso"
CHAVE_NOVO = "novo"
CHAVE_SALVADO = "salvado"
CHAVES = (CHAVE_AVULSO, CHAVE_NOVO, CHAVE_SALVADO)
# Como os três nascem escritos (migration 0522); só para mensagem.
NOMES_FIXOS = {CHAVE_AVULSO: "Avulso", CHAVE_NOVO: "Novo", CHAVE_SALVADO: "Salvado"}


def normalizar(texto: str | None) -> str:
    """Sem acento, minúsculas, sem espaços nas pontas (e um espaço só entre as palavras)."""
    sem_acento = "".join(
        c for c in unicodedata.normalize("NFKD", texto or "") if not unicodedata.combining(c)
    )
    return " ".join(sem_acento.casefold().split())


def chave_da_condicao(nome: str | None) -> str | None:
    """'avulso', 'novo' ou 'salvado' quando o NOME do cadastro é um dos três (sem olhar acento,
    maiúsculas nem espaços nas pontas); qualquer outro nome → None."""
    k = normalizar(nome)
    return k if k in CHAVES else None


# --------------------------------------------------------------- a regra pelo nome

_RE_AVULSO = re.compile(r"\bAVULSO\b", re.IGNORECASE)
_RE_SALVADO = re.compile(r"\b(?:SALVADO|AVARIAD\w*)\b", re.IGNORECASE)


def nome_tem_avulso(nome: str | None) -> bool:
    """Só a PALAVRA AVULSO (inteira, em qualquer lugar do nome, sem diferenciar maiúsculas). Não é a
    regra: "… AVULSO SALVADO" tem a palavra e é Salvado (`condicao_pelo_nome`)."""
    return bool(_RE_AVULSO.search(nome or ""))


def nome_diz_salvado(nome: str | None) -> bool:
    """A palavra SALVADO ou AVARIAD* (avariado, avariada…), inteira, sem diferenciar maiúsculas."""
    return bool(_RE_SALVADO.search(nome or ""))


def nome_diz_avulso(nome: str | None) -> bool:
    """O nome diz Avulso: a palavra AVULSO SEM SALVADO/AVARIAD* (M-201, 30/11/2026: com as duas
    palavras o produto é só Salvado)."""
    return nome_tem_avulso(nome) and not nome_diz_salvado(nome)


def condicao_pelo_nome(nome: str | None) -> str | None:
    """A condição que o NOME diz, uma só (M-201): SALVADO ou AVARIAD* → 'salvado' (também com
    AVULSO junto: "AVULSO SALVADO" é Salvado); só AVULSO → 'avulso'; nenhuma das palavras → None.
    "Novo" nunca sai do nome."""
    if nome_diz_salvado(nome):
        return CHAVE_SALVADO
    if nome_tem_avulso(nome):
        return CHAVE_AVULSO
    return None


# --------------------------------------------------------------- o leitor (campo)


@dataclass(frozen=True)
class LeitorProduto:
    """A Cor e a Condição de todos os produtos, lidas de uma vez (`carregar_leitor`).

    Tudo pela chave `sku_base`: perguntar por dg019.ra ou por dg019.sp dá a mesma resposta."""

    tags: tuple[str, ...]
    # sku_base → as chaves fixas marcadas (só 'avulso'/'novo'/'salvado').
    chaves_por_base: Mapping[str, frozenset[str]]
    # sku_base com ALGUMA condição marcada (também as criadas na tela, que não têm chave).
    marcados: frozenset[str]
    # sku_base → o nome da cor de agora.
    cor_por_base: Mapping[str, str]
    # M-195 (30/11/2026): sku_base → os NOMES de todas as condições marcadas (também as criadas
    # na tela), A–Z como o Produtos 2 mostra (`condicao_nomes` do POST /api/produto-regras/lista).
    # Vem da MESMA consulta das condições: o leitor continua com três consultas.
    nomes_por_base: Mapping[str, tuple[str, ...]] = field(default_factory=dict)

    def base(self, sku: str | None) -> str:
        """A chave do produto (o código sem a tag de envio, em minúsculas)."""
        return sku_base(sku, self.tags)

    def condicoes(self, sku: str | None) -> frozenset[str]:
        """As chaves fixas marcadas no produto; vazio se nenhuma das três está marcada."""
        return self.chaves_por_base.get(self.base(sku), frozenset())

    def marcado(self, sku: str | None) -> bool:
        """O produto tem alguma condição marcada? (é o que decide entre o campo e o título)"""
        return self.base(sku) in self.marcados

    def nomes(self, sku: str | None) -> tuple[str, ...]:
        """Os nomes das condições marcadas no produto, A–Z (só o CAMPO, como o Produtos 2: o
        título não entra); vazio = nenhuma."""
        return self.nomes_por_base.get(self.base(sku), ())

    def cor(self, sku: str | None) -> str | None:
        """O nome da cor do produto no campo, ou None (nada vem do título)."""
        return self.cor_por_base.get(self.base(sku))

    def eh_avulso(self, sku: str | None, nome: str | None = None) -> bool:
        """Avulso? Com condição marcada vale o campo; sem nenhuma, o `nome` (AVULSO sem
        SALVADO/AVARIAD*: com as duas palavras é só Salvado, M-201)."""
        if self.marcado(sku):
            return CHAVE_AVULSO in self.condicoes(sku)
        return nome_diz_avulso(nome)

    def eh_salvado(self, sku: str | None, nome: str | None = None) -> bool:
        """Salvado? Com condição marcada vale o campo; sem nenhuma, SALVADO/AVARIAD* no `nome`."""
        if self.marcado(sku):
            return CHAVE_SALVADO in self.condicoes(sku)
        return nome_diz_salvado(nome)


async def carregar_leitor(
    session: AsyncSession,
    skus: Iterable[str] | None = None,
    *,
    tags: Sequence[str] | None = None,
) -> LeitorProduto:
    """O leitor de uma operação: TRÊS consultas (a lista de tags, as condições marcadas e as
    cores), não importa quantos produtos. `skus` restringe a leitura a esses códigos (pela chave);
    sem ele, lê todos — as duas tabelas são pequenas (uma linha por produto com valor). `tags` =
    a lista de tags que quem chama JÁ leu (`Cadastros.tags`): não é consultada de novo."""
    tags = tuple(tags) if tags is not None else tuple(await tags_de_envio(session))
    bases = None if skus is None else sorted({b for s in skus if (b := sku_base(s, tags))})
    if bases is not None and not bases:
        return LeitorProduto(tags, {}, frozenset(), {})

    q_cond = (
        select(ProdutoRegraCondicao.sku_base, ProdutoCadastro.nome, ProdutoCadastroTipo.chave)
        .join(ProdutoCadastro, ProdutoCadastro.id == ProdutoRegraCondicao.condicao_id)
        .join(ProdutoCadastroTipo, ProdutoCadastroTipo.id == ProdutoCadastro.tipo_id)
    )
    q_cor = select(ProdutoRegra.sku_base, ProdutoCadastro.nome).join(
        ProdutoCadastro, ProdutoCadastro.id == ProdutoRegra.cor_id
    )
    if bases is not None:
        q_cond = q_cond.where(ProdutoRegraCondicao.sku_base.in_(bases))
        q_cor = q_cor.where(ProdutoRegra.sku_base.in_(bases))

    chaves: dict[str, set[str]] = {}
    marcados: set[str] = set()
    nomes: dict[str, list[str]] = {}
    for base, nome, tipo_chave in (await session.execute(q_cond)).all():
        marcados.add(base)
        nomes.setdefault(base, []).append(nome)
        chave = chave_da_condicao(nome) if tipo_chave == CHAVE_CONDICAO else None
        if chave:
            chaves.setdefault(base, set()).add(chave)
    cores = dict((await session.execute(q_cor)).tuples().all())
    return LeitorProduto(
        tags,
        {b: frozenset(c) for b, c in chaves.items()},
        frozenset(marcados),
        cores,
        {b: tuple(sorted(n, key=ordem_nome)) for b, n in nomes.items()},
    )


async def nomes_das_condicoes(session: AsyncSession) -> list[str]:
    """M-195: os nomes do tipo Condição de Cadastros › Produtos (Avulso, Novo, Salvado e os
    criados na tela), A–Z como o Produtos 2 ordena. Uma consulta; só leitura."""
    nomes = (
        await session.execute(
            select(ProdutoCadastro.nome)
            .join(ProdutoCadastroTipo, ProdutoCadastroTipo.id == ProdutoCadastro.tipo_id)
            .where(ProdutoCadastroTipo.chave == CHAVE_CONDICAO)
        )
    ).scalars()
    return sorted({n for n in nomes if (n or "").strip()}, key=ordem_nome)


# --------------------------------------------------------------- o leitor de título (puro)

# Jeitos de escrever a cor que aparecem nos títulos (feminino, sem acento, apelido) → o nome
# oficial. Só valem quando o nome oficial está na lista de cores recebida.
VARIANTES_COR: dict[str, str] = {
    "branca": "Branco",
    "preta": "Preto",
    "amarela": "Amarelo",
    "vermelha": "Vermelho",
    "roxa": "Roxo",
    "dourada": "Dourado",
    "prateada": "Prata",
    "prateado": "Prata",
    "rose": "Rose Gold",
    "rosa gold": "Rose Gold",
    "rose-gold": "Rose Gold",
    "azul indigo": "Azul Índigo",
    "azul petroleo": "Azul Petróleo",
    "cinza escura": "Cinza Escuro",
    "verde escura": "Verde Escuro",
    "azul marinho": "Azul Escuro",
    "champagne": "Champanhe",
    "grafite": "Cinza Escuro",
}

# "… AVULSO", "… AVULSO SALVADO AVULSO SALVADO", "… - USADO - AVULSO": a(s) marca(s) do FIM.
_RE_COND_FIM = re.compile(r"(\s+(USADO\s*-\s*)?(AVULSO|SALVADO|AVARIADO))+\s*$", re.IGNORECASE)
# O parêntese do fornecedor no fim: "… (DT - DTLG014 - DT14)".
_RE_PARENTESE_FIM = re.compile(r"\s*\([^()]*\)\s*$")


@dataclass(frozen=True)
class CoresDoTitulo:
    """A lista oficial de cores pronta para ler títulos (`preparar_cores`): nome normalizado →
    nome oficial (com as variantes) e a ordem de procura, a mais comprida primeiro ("azul escuro"
    antes de "azul")."""

    mapa: Mapping[str, str]
    ordem: tuple[str, ...]


def preparar_cores(cores: Iterable[str]) -> CoresDoTitulo:
    """`cores` = os nomes do tipo "Cor" de Cadastros › Produtos. Quem lê muitos títulos prepara
    uma vez e passa o resultado a `ler_titulo`."""
    oficiais = [c for c in cores if normalizar(c)]
    mapa = {normalizar(c): c for c in oficiais}
    for variante, oficial in VARIANTES_COR.items():
        if oficial in oficiais:
            mapa.setdefault(normalizar(variante), oficial)
    return CoresDoTitulo(mapa, tuple(sorted(mapa, key=lambda k: (-len(k), k))))


@dataclass(frozen=True)
class TituloLido:
    """O que `ler_titulo` tira de um título.

    `limpo` = o título sem a cor e sem AVULSO/SALVADO (o parêntese do fornecedor volta no fim);
    `cor` = o nome OFICIAL da cor, ou None; `cor_texto` = como a cor estava escrita ("Branca");
    `avulso` / `salvado` = as marcas do fim do título."""

    limpo: str
    cor: str | None
    cor_texto: str
    avulso: bool
    salvado: bool


def ler_titulo(nome: str | None, cores: Iterable[str] | CoresDoTitulo) -> TituloLido:
    """Lê o título de um produto do Bling.

    1. Do FIM saem, quantas vezes vierem, AVULSO / SALVADO / AVARIADO ("… AVULSO SALVADO AVULSO
       SALVADO") e UM parêntese de fornecedor ("… (DT - DTLG014 - DT14) AVULSO SALVADO"), que é
       devolvido no fim do título limpo.
    2. A cor é procurada só na parte ANTES do primeiro " + " (o brinde não tem cor):
       - o que vem depois do ÚLTIMO " - ", se for uma cor da lista ("… 12.128 - Vermelho");
       - senão a(s) última(s) palavra(s), se forem uma cor da lista, a mais comprida primeiro
         ("Uranyx C2 4+256 Roxo"; "… Cinza Escuro" antes de "Escuro").
       Variantes ("Branca") viram o nome oficial ("Branco"). O que não está na lista NUNCA é cor:
       "Lote ABS zABS-03 - 2 Mala 28 + …" e "Bobina Stretch 50cmx0,25 micras - 3kg" ficam sem.
    """
    lista = cores if isinstance(cores, CoresDoTitulo) else preparar_cores(cores)
    t = " ".join((nome or "").split())
    avulso = salvado = False
    parentese = ""
    for _ in range(4):  # "… (fornecedor) AVULSO SALVADO" ou "… AVULSO (fornecedor)"
        m = _RE_COND_FIM.search(t)
        if m:
            trecho = m.group(0).upper()
            avulso = avulso or "AVULSO" in trecho
            salvado = salvado or "SALVADO" in trecho or "AVARIADO" in trecho
            t = t[: m.start()].rstrip()
            continue
        m = _RE_PARENTESE_FIM.search(t)
        if m and not parentese:
            parentese = m.group(0).strip()
            t = t[: m.start()].rstrip()
            continue
        break

    principal, sep, resto = t.partition(" + ")
    cor: str | None = None
    cor_texto = ""
    if " - " in principal:
        antes, _, depois = principal.rpartition(" - ")
        if normalizar(depois) in lista.mapa:
            cor, cor_texto, principal = lista.mapa[normalizar(depois)], depois, antes.rstrip()
    if cor is None:
        n = normalizar(principal)
        for k in lista.ordem:
            if n.endswith(" " + k):
                palavras = len(k.split())
                partes = principal.split(" ")
                cor_texto = " ".join(partes[-palavras:])
                cor = lista.mapa[k]
                principal = " ".join(partes[:-palavras]).rstrip(" -")
                break
    limpo = principal + (sep + resto if sep else "") + ((" " + parentese) if parentese else "")
    return TituloLido(" ".join(limpo.split()), cor, cor_texto, avulso, salvado)


# --------------------------------------------------------------- a escrita


@dataclass(frozen=True)
class Cadastros:
    """O que a escrita confere, lido de uma vez (`carregar_cadastros`): a lista de tags (para a
    chave), o id de cada uma das três condições e as cores oficiais."""

    tags: tuple[str, ...]
    # chave fixa → id do cadastro do tipo Condição com esse nome (só as que existem).
    condicao_ids: Mapping[str, UUID]
    # nome normalizado → (id, nome oficial) das cores do tipo Cor.
    cores: Mapping[str, tuple[UUID, str]]

    def nomes_das_cores(self) -> list[str]:
        return [nome for _, nome in self.cores.values()]


async def carregar_cadastros(session: AsyncSession) -> Cadastros:
    """Duas consultas: a lista de tags e os nomes dos tipos Condição e Cor. Quem grava muitos
    produtos (a carga) lê uma vez e passa em `cadastros=`."""
    tags = tuple(await tags_de_envio(session))
    linhas = (
        await session.execute(
            select(
                ProdutoCadastroTipo.chave,
                ProdutoCadastro.id,
                ProdutoCadastro.nome,
            )
            .join(ProdutoCadastroTipo, ProdutoCadastroTipo.id == ProdutoCadastro.tipo_id)
            .where(ProdutoCadastroTipo.chave.in_((CHAVE_CONDICAO, CHAVE_COR)))
            # O mais antigo primeiro: se um dia houver dois nomes com a mesma chave (a trava de
            # Cadastros › Produtos não deixa), vale sempre o mesmo.
            .order_by(ProdutoCadastro.created_at, ProdutoCadastro.id)
        )
    ).all()
    condicao_ids: dict[str, UUID] = {}
    cores: dict[str, tuple[UUID, str]] = {}
    for tipo_chave, cad_id, nome in linhas:
        if tipo_chave == CHAVE_CONDICAO:
            chave = chave_da_condicao(nome)
            if chave:
                condicao_ids.setdefault(chave, cad_id)
        elif normalizar(nome):
            cores.setdefault(normalizar(nome), (cad_id, nome))
    return Cadastros(tags, condicao_ids, cores)


# M-201 (30/11/2026): uma condição só por produto (ou nenhuma).
MSG_UMA_SO = "Escolha uma condição só."
MOTIVO_JA_TEM_OUTRA = "ja_tem_outra"


class CondicaoUmaSoError(ValueError):
    """O pedido deixaria o produto com mais de uma condição (M-201)."""

    def __init__(self) -> None:
        super().__init__(MSG_UMA_SO)


async def travar_condicoes(session: AsyncSession, base: str) -> None:
    """Trava a Condição do produto (pela chave) até o fim da transação: duas gravações ao mesmo
    tempo no mesmo produto (dois cliques, a tela e a Devolução) esperam uma pela outra, e a
    conferência de "uma só" vale até o commit."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"produto_regra_condicoes:{base}"},
    )


async def condicoes_marcadas(session: AsyncSession, base: str) -> set[UUID]:
    """Os ids das condições marcadas no produto (pela chave), lidos agora."""
    return set(
        (
            await session.execute(
                select(ProdutoRegraCondicao.condicao_id).where(
                    ProdutoRegraCondicao.sku_base == base
                )
            )
        ).scalars()
    )


async def gravar_condicoes(
    session: AsyncSession,
    base: str,
    *,
    ator: UUID | None,
    lista: set[UUID] | None = None,
    marcar: UUID | None = None,
    desmarcar: UUID | None = None,
) -> bool:
    """A gravação da Condição do PUT /api/produto-regras/{sku} (M-201): a `lista` inteira (zero ou
    uma) OU uma marca (`marcar`) e/ou uma desmarca (`desmarcar`). Devolve se gravou alguma coisa.

    UMA SÓ: a lista com mais de uma, ou marcar uma nova enquanto outra continua marcada, levanta
    `CondicaoUmaSoError` (nada gravado; quem chama desfaz a transação). Desmarcar sempre pode — o
    produto que ainda tem duas (de antes da M-201) sai delas desmarcando ou trocando pela lista.
    Marcar a que já está marcada não grava nada. Os ids já vêm conferidos (tipo Condição) por quem
    chama. `ator` vai em `criado_por` da linha nova. NÃO faz commit. O Histórico registra quando a
    transação é de uma pessoa (o gatilho do banco); numa carga, não."""
    if lista is not None and len(lista) > 1:
        raise CondicaoUmaSoError
    await travar_condicoes(session, base)
    atuais = await condicoes_marcadas(session, base)
    if lista is not None:
        a_marcar, a_tirar = lista - atuais, atuais - lista
    else:
        a_tirar = {desmarcar} & atuais if desmarcar is not None else set()
        a_marcar = {marcar} - atuais if marcar is not None else set()
        if a_marcar and len((atuais - a_tirar) | a_marcar) > 1:
            raise CondicaoUmaSoError
    gravou = False
    if a_tirar:
        r = await session.execute(
            delete(ProdutoRegraCondicao).where(
                ProdutoRegraCondicao.sku_base == base,
                ProdutoRegraCondicao.condicao_id.in_(a_tirar),
            )
        )
        gravou = bool(r.rowcount)
    for condicao_id in sorted(a_marcar, key=str):
        r = await session.execute(
            pg_insert(ProdutoRegraCondicao)
            .values(sku_base=base, condicao_id=condicao_id, criado_por=ator)
            .on_conflict_do_nothing()
        )
        gravou = gravou or bool(r.rowcount)
    return gravou


@dataclass(frozen=True)
class Marcacao:
    """O resultado de `marcar_condicao`. `marcadas` = a que entrou AGORA; `ja_tinha` = a que já
    estava (nada gravado); `sem_cadastro` = a chave pedida sem o nome em Cadastros › Produtos (nada
    gravado); `motivo` = por que nada foi feito (None = fez): "codigo_invalido" ou, desde a M-201,
    "ja_tem_outra" (o produto já tem OUTRA condição; uma só por produto, a que está fica)."""

    sku_base: str | None
    marcadas: tuple[str, ...] = ()
    ja_tinha: tuple[str, ...] = ()
    sem_cadastro: tuple[str, ...] = ()
    motivo: str | None = None

    @property
    def gravou(self) -> bool:
        return bool(self.marcadas)


async def marcar_condicao(
    session: AsyncSession,
    sku: str | None,
    chave: str,
    ator: UUID | None,
    *,
    cadastros: Cadastros | None = None,
) -> Marcacao:
    """Marca no produto (pela chave `sku_base`) a condição pedida ('avulso', 'novo' ou 'salvado')
    SE ele ainda não tem nenhuma (M-201: uma só por produto). SÓ ACRESCENTA: a que já está fica —
    a mesma (`ja_tinha`) ou outra (`motivo="ja_tem_outra"`, nada gravado); nada é desmarcado. Com a
    mesma trava do PUT /api/produto-regras/{sku} (`gravar_condicoes`).

    `ator` = o id da pessoa (vai em `criado_por`) ou None. NÃO faz commit. Código que não serve de
    chave (vazio, peça vazia) → `motivo="codigo_invalido"`. Chave que não é uma das três →
    ValueError (erro de quem chamou)."""
    if chave not in CHAVES:
        raise ValueError(f"condição sem chave fixa: {chave}")
    cad = cadastros or await carregar_cadastros(session)
    base = base_valida(sku, cad.tags)
    if base is None:
        return Marcacao(None, motivo="codigo_invalido")
    condicao_id = cad.condicao_ids.get(chave)
    if condicao_id is None:
        return Marcacao(base, sem_cadastro=(chave,))
    await travar_condicoes(session, base)
    atuais = await condicoes_marcadas(session, base)
    if condicao_id in atuais:
        return Marcacao(base, ja_tinha=(chave,))
    if atuais:
        return Marcacao(base, motivo=MOTIVO_JA_TEM_OUTRA)
    await session.execute(
        pg_insert(ProdutoRegraCondicao)
        .values(sku_base=base, condicao_id=condicao_id, criado_por=ator)
        .on_conflict_do_nothing()
    )
    return Marcacao(base, marcadas=(chave,))


# Os motivos de `gravar_cor_se_vazia`.
COR_GRAVADA = "gravada"
COR_JA_TEM = "ja_tem_cor"
COR_FORA_DA_LISTA = "cor_fora_da_lista"
COR_SEM_NOME = "sem_cor"
COR_CODIGO_INVALIDO = "codigo_invalido"


@dataclass(frozen=True)
class CorGravada:
    """O resultado de `gravar_cor_se_vazia`. `gravou` só com `motivo == "gravada"`; `cor` = o nome
    oficial gravado ou, em "ja_tem_cor", a cor que o produto já tinha (e que ficou)."""

    gravou: bool
    motivo: str
    sku_base: str | None = None
    cor: str | None = None


async def gravar_cor_se_vazia(
    session: AsyncSession,
    sku: str | None,
    cor_nome: str | None,
    ator: UUID | None,
    *,
    cadastros: Cadastros | None = None,
) -> CorGravada:
    """Grava a Cor do produto (pela chave `sku_base`) SÓ se ele ainda não tem cor: cor existente
    nunca é trocada (`motivo="ja_tem_cor"`). `cor_nome` tem de ser um nome da lista oficial (tipo
    "Cor" de Cadastros › Produtos; sem olhar acento/maiúsculas): o que não está na lista é
    ignorado (`motivo="cor_fora_da_lista"`), nunca vira cor nova.

    Um comando só no banco (insere a linha do produto ou preenche a cor vazia; duas gravações ao
    mesmo tempo não se atropelam). `ator` vai em `atualizado_por`. NÃO faz commit."""
    cad = cadastros or await carregar_cadastros(session)
    base = base_valida(sku, cad.tags)
    if base is None:
        return CorGravada(False, COR_CODIGO_INVALIDO)
    if not normalizar(cor_nome):
        return CorGravada(False, COR_SEM_NOME, base)
    achada = cad.cores.get(normalizar(cor_nome))
    if achada is None:
        return CorGravada(False, COR_FORA_DA_LISTA, base)
    cor_id, oficial = achada
    r = await session.execute(
        pg_insert(ProdutoRegra)
        .values(sku_base=base, cor_id=cor_id, atualizado_por=ator)
        .on_conflict_do_update(
            index_elements=[ProdutoRegra.sku_base],
            set_={"cor_id": cor_id, "atualizado_por": ator, "atualizado_em": func.now()},
            where=ProdutoRegra.cor_id.is_(None),
        )
    )
    # A linha lida de novo: o comando acima não passa pelo objeto que a sessão talvez já tenha.
    regra = await session.get(ProdutoRegra, base, populate_existing=True)
    if r.rowcount:
        return CorGravada(True, COR_GRAVADA, base, oficial)
    atual = (
        await session.get(ProdutoCadastro, regra.cor_id)
        if regra is not None and regra.cor_id is not None
        else None
    )
    return CorGravada(False, COR_JA_TEM, base, atual.nome if atual is not None else None)


# --------------------------------------------------------------- a Devolução cria um código


@dataclass(frozen=True)
class ProdutoCriadoMarcado:
    """O que `marcar_produto_criado` fez. `mesma_chave` = o código novo é só outra tag do MESMO
    produto (x001.ra → x001.sp): nada foi marcado, porque marcaria o produto inteiro.
    `salvado_do_original` = o Salvado entrou porque o produto ORIGINAL já é salvado (não porque a
    unidade voltou como usada)."""

    sku_base: str | None
    marcacao: Marcacao | None = None
    cor: CorGravada | None = None
    mesma_chave: bool = False
    salvado_do_original: bool = False


async def marcar_produto_criado(
    session: AsyncSession,
    sku_novo: str,
    sku_original: str | None,
    *,
    salvado: bool,
    ator: UUID | None,
    nome_original: str | None = None,
    cadastros: Cadastros | None = None,
) -> ProdutoCriadoMarcado:
    """A Devolução acabou de criar `sku_novo` (z0093, z0093.sp…) para a unidade que voltou de
    `sku_original`: marca a Condição do código novo — UMA só (M-201, 30/11/2026): Salvado ou, se
    não, Avulso — e copia a Cor do produto original, se ele tem cor no campo e o novo não.

    Salvado (no lugar do Avulso; antes da M-201 eram os dois) quando a unidade voltou como usada
    (`salvado`) OU quando o produto ORIGINAL já é salvado: a devolução "Novo" de um z salvado
    continua sendo um salvado (e o nome do código novo, clonado do original, continua dizendo
    SALVADO — o campo não pode desmentir o nome que a própria devolução escreveu; "AVULSO
    SALVADO" no nome é Salvado). O original é lido pela REGRA DE TRANSIÇÃO de sempre
    (`LeitorProduto.eh_salvado`): com alguma condição marcada vale o campo dele; sem nenhuma, a
    palavra SALVADO/AVARIAD* em `nome_original` (o nome que o código novo clonou).

    Tudo pela chave `sku_base`. Quando o código novo tem a MESMA chave do original (o modal antigo
    que cria `base.<tag de envio>`: x001.ra → x001.sp) é o mesmo produto em outra tag: NADA é
    marcado (marcar Avulso ali marcaria todas as tags do produto de linha) e a Cor já é a mesma.
    NÃO faz commit; quem chama decide (e segura a falha: isto nunca pode derrubar a volta ao
    estoque)."""
    cad = cadastros or await carregar_cadastros(session)
    base_novo = base_valida(sku_novo, cad.tags)
    if base_novo is None:
        return ProdutoCriadoMarcado(None, Marcacao(None, motivo="codigo_invalido"))
    base_original = sku_base(sku_original, cad.tags) if (sku_original or "").strip() else ""
    if base_original == base_novo:
        return ProdutoCriadoMarcado(base_novo, mesma_chave=True)
    # O original (a Condição e a Cor dele), lido uma vez; sem código de original só há o nome.
    original = (
        await carregar_leitor(session, [sku_original], tags=cad.tags) if base_original else None
    )
    do_original = not salvado and (
        original.eh_salvado(sku_original, nome_original)
        if original is not None
        else nome_diz_salvado(nome_original)
    )
    chave = CHAVE_SALVADO if salvado or do_original else CHAVE_AVULSO
    marcacao = await marcar_condicao(session, sku_novo, chave, ator, cadastros=cad)
    cor: CorGravada | None = None
    nome_cor = original.cor(sku_original) if original is not None else None
    if nome_cor:
        cor = await gravar_cor_se_vazia(session, sku_novo, nome_cor, ator, cadastros=cad)
    return ProdutoCriadoMarcado(base_novo, marcacao, cor, salvado_do_original=do_original)
