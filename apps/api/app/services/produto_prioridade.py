"""Prioridade de estoque NO PRODUTO (M-292, migration 0551): quem pode ter, opções e conferência.

Pedido do dono (02/12/2026, aprovado com fotos na Prévia 78): "Somente autorizar, colocar
prioridade quando o produto for de composição simples e tiver um similar a ele com uma tag
diferente no final. E só vai poder colocar a prioridade para a tag que existir diferente dele."
(dg050.ci só pode ir para .sp: não existe dg050.ra.)

Guardada em `produto_regras.prioridade_estoque` pelo `sku_base` (a tag SEM o ponto: "sp"): vale
para o número inteiro — .sp gravada no a019.ci vale também no a019.pi e no a019.ra.

* TAG DE VENDA = as tags da lista "Tag de envio" de Cadastros › Produtos (services/sku_tag_envio)
  cujo lote está em LOTES_DE_VENDA (services/estoque_familia: ci, pi, ra, sa, sp) — hoje .ci .pi .ra
  .sa .sp; o .cd fica fora (e o .us nem é tag de envio).
* TAG DE PRIORIDADE (M-463, 04/12/2026) = as de venda e o .dv, que só entra como DESTINO: o dg010.ci
  pode ir para o .dv; o dg010.dv não tem prioridade própria, como o .cd.
* QUEM PODE TER: produto SIMPLES — código sem "+", no cadastro (`products`, sem contar a linha
  excluída, situação E) com formato S ou vazio (a convenção do Estoque,
  routers/estoque._active_simple_product_clauses: o formato vazio é o do produto recém-importado) —
  com uma tag de venda no fim. No resto (kit, z2826 sem tag, .us, .cd, código fora do cadastro):
  `prioridade_estoque` null e `prioridade_opcoes` []. O kit NÃO herda da peça (a chave dele é
  outra, dg010+a020, e a rota nunca deixa gravar nela).
* ATIVO = situação A ou vazia (02/12/2026): a mesma convenção do formato vazio acima e do Controle
  de Estoque — o produto que o Estoque mostra como ativo vale como ativo aqui também, nas opções,
  na conferência do PUT e na lista. Situação I (inativo) e E (excluído) não são ativos.
* AS OPÇÕES: as OUTRAS tags de prioridade em que o número existe simples e ATIVO, A–Z:
  {tag: ".sp", sku: "dg054.sp" (o código como está no cadastro), estoque: 155 (`products.stock`, o
  disponível do Estoque; 0 também aparece), ativo: true}. Sem diferenciar maiúscula; código repetido
  em `products` (dois donos, maiúscula diferente) sai uma vez só. A tag GUARDADA que ficou sem
  produto ativo (inativado, código trocado) continua nas opções com ativo false e estoque null, só
  para desmarcar.
* O VALOR: a tag guardada ("sp"); null sem registro e no produto que já é da tag (dg054.sp com .sp
  guardada no dg054).
* A GRAVAÇÃO (`conferir`, do PUT): "sp", ".sp" ou "SP" guardam "sp"; null ou "" tiram. Tag com 0 em
  estoque pode. Recusas (`PrioridadeRecusadaError`, a rota devolve 400 no formato `_erro` e nada é
  gravado), nesta ordem: produto fora da regra acima ("Só produto simples com o mesmo número em
  outra tag.", também para null: no a019.cd o null apagaria a do a019.ci); não é tag de prioridade
  ("Escolha uma tag de venda: .ci, .dv, .pi, .ra, .sa ou .sp."); a tag do próprio produto ("Escolha
  uma tag diferente da deste produto."); sem produto simples e ativo nela ("Não há dg054.ra ativo no
  Estoque." — também a guardada que ficou inativa: ela só sai).
* A LISTA (`da_lista`): o valor de cada código pela mesma regra, e null no produto que não está
  ativo; no máximo UMA leitura de `products` para a lista inteira (nenhuma quando nada está
  guardado).

M-293 (02/12/2026, "Robô da prioridade (servidor)"): é ESTA a prioridade que troca o item do pedido
Em aberto — o robô (services/prioridade_estoque._mapa_prioridades), as sugestões de troca do
Atendimento e a cópia do ERP (erp_local/reference.sql, "priorities") leem `produto_regras.
prioridade_estoque` pelo número sem a tag. A da linha da Tabela de Preços
(`pricing_products.prioridade_estoque`) fica parada no banco: o PATCH da Tabela que a manda recebe
400 `prioridade_pelo_estoque` (CODE_PELO_ESTOQUE / MSG_PELO_ESTOQUE, abaixo) e o produto novo não a
grava. A carga única das linhas que tinham (scripts/prioridade_produto_carga_m293) passou para cá o
que a Tabela dizia. Nenhuma rotina move ou copia `produto_regras` de um número para outro
(02/12/2026): a troca de tag (M-46, mesmo número) leva a prioridade junto por ter a mesma chave, e o
Copiar produto (services/produto_copiar, número novo) não copia nada desta tabela.

M-356 (03/12/2026): esta prioridade é o 1º da regra geral do número. O 2º em diante e as regras por
dia e horário moram em services/produto_prioridade_regras; o que está aqui não mudou.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Product
from app.models.produto_regras import PRIORIDADE_ESTOQUE_TAGS
from app.services.estoque_familia import LOTES_DE_PRIORIDADE, LOTES_DE_VENDA
from app.services.sku_tag_envio import tag_do_sku, tags_de_envio

MSG_FORA = "Só produto simples com o mesmo número em outra tag."
MSG_TAG_DO_PRODUTO = "Escolha uma tag diferente da deste produto."

# M-293 (02/12/2026): a recusa do PATCH da Tabela de Preços com `prioridade_estoque`
# (routers/pricing, no molde do certificacao_id da M-69).
CODE_PELO_ESTOQUE = "prioridade_pelo_estoque"
MSG_PELO_ESTOQUE = "A prioridade agora é escolhida no Estoque, dentro do produto. Nada foi gravado."

CODE_FORA = "prioridade_fora"
CODE_TAG_INVALIDA = "prioridade_tag_invalida"
CODE_TAG_DO_PRODUTO = "prioridade_tag_do_produto"
CODE_SEM_ATIVO = "prioridade_sem_ativo"


class PrioridadeRecusadaError(Exception):
    """A prioridade pedida não pode ser gravada (`code` e `mensagem` vão para a tela)."""

    def __init__(self, code: str, mensagem: str):
        super().__init__(mensagem)
        self.code = code
        self.mensagem = mensagem


def tags_de_venda(tags: Iterable[str]) -> list[str]:
    """As tags de venda (com o ponto), A–Z: as da lista "Tag de envio" cujo lote está em
    LOTES_DE_VENDA. Com a lista de hoje: .ci .pi .ra .sa .sp."""
    return sorted({t for t in tags if t.startswith(".") and t[1:] in LOTES_DE_VENDA})


def tags_de_prioridade(tags: Iterable[str]) -> list[str]:
    """Para onde a prioridade pode mandar (com o ponto), A–Z: as de venda e o .dv, se estiverem na
    lista "Tag de envio" e no CHECK do banco."""
    aceitas = LOTES_DE_PRIORIDADE.intersection(PRIORIDADE_ESTOQUE_TAGS)
    return sorted({t for t in tags if t.startswith(".") and t[1:] in aceitas})


def msg_tag_invalida(destinos: Sequence[str]) -> str:
    """ "Escolha uma tag de venda: .ci, .dv, .pi, .ra, .sa ou .sp." (as de prioridade de agora)."""
    if not destinos:
        return "Escolha uma tag de venda."
    lista = destinos[0] if len(destinos) == 1 else f"{', '.join(destinos[:-1])} ou {destinos[-1]}"
    return f"Escolha uma tag de venda: {lista}."


@dataclass(frozen=True)
class Codigo:
    """O código do produto partido: o número (minúsculo, sem a tag) e a tag de venda do fim."""

    numero: str
    tag: str  # ".ci"

    def com(self, tag: str) -> str:
        return self.numero + tag


def partir(sku: str | None, tags: Sequence[str], vendas: Sequence[str]) -> Codigo | None:
    """O número e a tag de venda do código (sem diferenciar maiúscula), ou None quando o código não
    pode ter prioridade pelo nome: kit ("+"), sem tag (z2826), tag que não é de venda (.cd)."""
    s = (sku or "").strip().lower()
    if not s or "+" in s:
        return None
    tag = tag_do_sku(s, list(tags))
    if tag is None or tag not in vendas:
        return None
    return Codigo(numero=s[: -len(tag)], tag=tag)


@dataclass(frozen=True)
class _Linha:
    """Um código no cadastro (`products`)."""

    sku: str  # como está no cadastro, sem os espaços das pontas
    simples: bool  # formato S ou vazio
    ativo: bool  # situação A ou vazia
    excluido: bool  # situação E
    estoque: int  # products.stock

    @property
    def opcao(self) -> bool:
        """Serve de opção: simples e ativo."""
        return self.simples and self.ativo

    @property
    def pode_ter(self) -> bool:
        """O próprio produto pode ter prioridade: simples e no cadastro (não excluído)."""
        return self.simples and not self.excluido


def _peso(linha: _Linha) -> tuple[bool, bool, bool]:
    return (linha.opcao, linha.pode_ter, linha.ativo)


async def _do_cadastro(session: AsyncSession, codigos: set[str]) -> dict[str, _Linha]:
    """UMA leitura de `products` para todos os códigos (minúsculos): código → a linha que vale. Com
    código repetido (dois donos ou maiúscula diferente), vale a simples e ativa; entre iguais, a
    mais recente."""
    if not codigos:
        return {}
    chave = func.lower(func.btrim(Product.sku))
    linhas = (
        await session.execute(
            select(chave, Product.sku, Product.formato, Product.situacao, Product.stock)
            .where(chave.in_(sorted(codigos)))
            .order_by(Product.updated_at.desc(), Product.id)
        )
    ).all()
    out: dict[str, _Linha] = {}
    for codigo, sku, formato, situacao, estoque in linhas:
        sit = (situacao or "").strip().upper()
        nova = _Linha(
            sku=(sku or "").strip(),
            simples=(formato or "").strip().upper() in ("", "S"),
            # 02/12/2026: situação vazia conta como ativa, como o formato vazio conta como simples
            # (routers/estoque._active_simple_product_clauses): o Controle de Estoque mostra esse
            # produto, então ele vira opção, aceita o PUT e aparece na lista.
            ativo=sit in ("", "A"),
            excluido=sit == "E",
            estoque=int(estoque or 0),
        )
        atual = out.get(codigo)
        if atual is None or _peso(nova) > _peso(atual):
            out[codigo] = nova
    return out


@dataclass(frozen=True)
class Opcao:
    tag: str  # ".sp"
    sku: str  # "dg054.sp"
    estoque: int | None  # None na guardada sem produto ativo
    ativo: bool

    def out(self) -> dict:
        return {"tag": self.tag, "sku": self.sku, "estoque": self.estoque, "ativo": self.ativo}


@dataclass(frozen=True)
class Prioridade:
    """O que o cadastro mostra: o valor ("sp" ou None) e as opções (A–Z)."""

    valor: str | None = None
    opcoes: tuple[Opcao, ...] = ()

    def campos(self) -> dict:
        """Os campos do GET/PUT de um produto: `prioridade_estoque` e `prioridade_opcoes`."""
        return {
            "prioridade_estoque": self.valor,
            "prioridade_opcoes": [o.out() for o in self.opcoes],
        }


async def do_produto(
    session: AsyncSession,
    sku: str,
    guardada: str | None,
    tags: Sequence[str] | None = None,
) -> Prioridade:
    """A Prioridade de estoque de um produto para o cadastro: `guardada` = a de `produto_regras`
    (pelo sku_base; None sem registro). Uma leitura de `products` (nenhuma fora da regra pelo
    nome)."""
    lista_tags = list(tags) if tags is not None else await tags_de_envio(session)
    cod = partir(sku, lista_tags, tags_de_venda(lista_tags))
    if cod is None:
        return Prioridade()
    destinos = tags_de_prioridade(lista_tags)
    cadastro = await _do_cadastro(session, {cod.com(t) for t in destinos})
    proprio = cadastro.get(cod.com(cod.tag))
    if proprio is None or not proprio.pode_ter:
        return Prioridade()
    opcoes = [
        Opcao(tag=t, sku=linha.sku, estoque=linha.estoque, ativo=True)
        for t in destinos
        if t != cod.tag and (linha := cadastro.get(cod.com(t))) is not None and linha.opcao
    ]
    tag_guardada = f".{guardada}" if guardada else None
    if tag_guardada is None or tag_guardada == cod.tag:
        return Prioridade(None, tuple(opcoes))
    if all(o.tag != tag_guardada for o in opcoes):
        # A guardada ficou sem produto simples e ativo: continua, só para desmarcar.
        opcoes.append(Opcao(tag=tag_guardada, sku=cod.com(tag_guardada), estoque=None, ativo=False))
        opcoes.sort(key=lambda o: o.tag)
    return Prioridade(guardada, tuple(opcoes))


def tag_pedida(valor: str) -> str:
    """ "sp", ".sp", " SP " → ".sp" (um ponto só na frente; o resto fica como veio)."""
    s = valor.strip().lower()
    return s if s.startswith(".") else f".{s}"


async def disponivel_por_tag(
    session: AsyncSession, numero: str, destinos: Sequence[str]
) -> dict[str, int]:
    """As tags (`destinos`) em que o número existe simples e ativo, A–Z, com o disponível dele."""
    cadastro = await _do_cadastro(session, {numero + t for t in destinos})
    return {
        t: linha.estoque
        for t in sorted(destinos)
        if (linha := cadastro.get(numero + t)) is not None and linha.opcao
    }


def exigir_tag_de_venda(tag: str | None, destinos: Sequence[str]) -> str:
    """A tag pedida (".sp") é das de prioridade; senão, `PrioridadeRecusadaError`."""
    if tag is None or tag not in destinos:
        raise PrioridadeRecusadaError(CODE_TAG_INVALIDA, msg_tag_invalida(destinos))
    return tag


def exigir_ativo(codigo: str, ativo: bool) -> None:
    """O código existe simples e ativo no cadastro; senão, `PrioridadeRecusadaError`."""
    if not ativo:
        raise PrioridadeRecusadaError(CODE_SEM_ATIVO, f"Não há {codigo} ativo no Estoque.")


async def conferir(session: AsyncSession, sku: str, valor: object) -> str | None:
    """A prioridade que o PUT grava ("sp"; None = sem prioridade), ou `PrioridadeRecusadaError`
    (nada é gravado). Ver as recusas, na ordem, no topo do módulo."""
    tags = await tags_de_envio(session)
    destinos = tags_de_prioridade(tags)
    cod = partir(sku, tags, tags_de_venda(tags))
    cadastro = await _do_cadastro(session, {cod.com(t) for t in destinos}) if cod else {}
    proprio = cadastro.get(cod.com(cod.tag)) if cod else None
    if cod is None or proprio is None or not proprio.pode_ter:
        raise PrioridadeRecusadaError(CODE_FORA, MSG_FORA)
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        return None
    tag = exigir_tag_de_venda(tag_pedida(valor) if isinstance(valor, str) else None, destinos)
    if tag == cod.tag:
        raise PrioridadeRecusadaError(CODE_TAG_DO_PRODUTO, MSG_TAG_DO_PRODUTO)
    alvo = cadastro.get(cod.com(tag))
    exigir_ativo(cod.com(tag), alvo is not None and alvo.opcao)
    return tag[1:]


async def da_lista(
    session: AsyncSession,
    itens: Sequence[tuple[str, str | None]],
    tags: Sequence[str],
) -> dict[str, str]:
    """A Prioridade de estoque que a LISTA mostra: {código como veio: "sp"} só dos que têm (os
    outros: null). `itens` = (código, a guardada no sku_base dele). A regra do cadastro (produto
    simples com tag de venda; null no produto que já é da tag) e null no produto que não está
    ativo. No máximo UMA leitura de `products` para a lista inteira; nenhuma sem nada guardado."""
    vendas = tags_de_venda(tags)
    candidatos: dict[str, tuple[str, str]] = {}
    for sku, guardada in itens:
        if not guardada:
            continue
        cod = partir(sku, tags, vendas)
        if cod is None or f".{guardada}" == cod.tag:
            continue
        candidatos[sku] = (cod.com(cod.tag), guardada)
    if not candidatos:
        return {}
    cadastro = await _do_cadastro(session, {codigo for codigo, _ in candidatos.values()})
    return {
        sku: guardada
        for sku, (codigo, guardada) in candidatos.items()
        if (linha := cadastro.get(codigo)) is not None and linha.opcao
    }
