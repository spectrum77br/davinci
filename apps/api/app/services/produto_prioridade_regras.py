"""Regras de prioridade POR PRODUTO (M-356, migration 0555): a geral, com a ordem das tags, e as
específicas, por dia e horário.

Pedido do dono (03/12/2026): "Em prioridade, precisamos criar regras. Uma regra geral que define a
prioridade por tag de envio ou regras específicas que definam horários e dias." O robô da prioridade
só troca por elas com a chave em "ativo" (M-367); em "observar" ele registra o que mudariam (M-360,
services/prioridade_regras_robo) e quem troca é `produto_regras.prioridade_estoque`.

* O NÚMERO: as regras valem para o código em todas as tags (a019.cd = a019.ci), pela mesma chave da
  Prioridade (`produto_regras.sku_base`). O kit mostra as do número da 1ª peça, só para ler.
* A GERAL: o 1º é a própria `produto_regras.prioridade_estoque` (a de hoje já entra, sem carga); do
  2º em diante, a linha `geral` de `produto_prioridade_regras`. Se a Prioridade de hoje muda por
  fora (o menu do cadastro), a leitura usa a nova e tira a repetida; sem ela, a geral é vazia.
* AS ESPECÍFICAS: dias (0 = segunda), das/às (hora de São Paulo; as duas pontas contam) e uma tag.
  Duas do mesmo número nunca se cruzam.
* AS OPÇÕES: as tags (services/produto_prioridade.tags_de_prioridade) em que o número existe
  simples e ativo, A–Z, com o disponível do DaVinci. A guardada que ficou de fora (inativada, tag
  que saiu do cadastro) continua, com `ativo` false, só para tirar.
* A GRAVAÇÃO (`gravar`): tudo ou nada, só a linha que mudou (a regra que não mudou e a tag que já
  estava na geral passam, mesmo inativadas depois). As recusas vêm em `PrioridadeRecusadaError`,
  com as frases da tela; a versão velha, em `RegrasMudaramError`. Duas pessoas no mesmo número: uma
  trava por número e a `versao` (o resumo do que a tela leu, também com o 1º).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import time
from itertools import combinations
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import ProdutoPrioridadeRegra, ProdutoRegra
from app.models.produto_regras import PRIORIDADE_REGRA_ESPECIFICA, PRIORIDADE_REGRA_GERAL
from app.services import produto_prioridade as pprio
from app.services import produto_regras as svc
from app.services.dias_semana import texto_dias
from app.services.produto_prioridade import PrioridadeRecusadaError
from app.services.sku_tag_envio import tags_de_envio

MOTIVO_KIT = "kit"
MOTIVO_SEM_OUTRA_TAG = "sem_outra_tag"
MOTIVO_SO_ADMIN = "so_admin"

CODE_FORMATO = "regras_invalidas"
CODE_REPETIDA = "regra_tag_repetida"
CODE_SEM_TAG = "regra_sem_tag"
CODE_SEM_DIA = "regra_sem_dia"
CODE_HORARIO = "regra_horario_invalido"
CODE_FIM_ANTES = "regra_fim_antes"
CODE_CRUZAM = "regras_se_cruzam"
CODE_MUDARAM = "regras_mudaram"

MSG_FORMATO = "Regras em formato que não existe aqui."
MSG_SEM_TAG = "Escolha a tag de envio da regra."
MSG_SEM_DIA = "Escolha pelo menos um dia da semana."
MSG_HORARIO = "Horário inválido."
MSG_FIM_ANTES = "O fim vem antes do início. Para passar da meia-noite, faça duas regras."
MSG_MUDARAM = "As regras mudaram. Confira e clique em Fechar de novo."

# Mais que isso no mesmo número não é regra de gente (e o cruzamento compara duas a duas).
ESPECIFICAS_MAX = 100

_HORA = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")


class RegrasMudaramError(Exception):
    """A versão mandada é velha: alguém mudou as regras (ou o 1º) depois da leitura."""


@dataclass(frozen=True)
class Especifica:
    """Uma regra específica. `tag` com o ponto (".sp")."""

    dias: tuple[int, ...]
    de: time
    ate: time
    tag: str
    id: UUID | None = None

    @property
    def conteudo(self) -> tuple:
        return (self.dias, self.de, self.ate, self.tag)

    @property
    def ordem(self) -> tuple:
        """Por dia e hora (o primeiro dia da regra, o início)."""
        return (self.dias[0], self.de, self.ate, self.dias, self.tag)

    def cruza(self, outra: Especifica) -> bool:
        """Dia em comum e horário que se cruza; as pontas contam (11:59 e 11:59 se cruzam)."""
        return (
            bool(set(self.dias) & set(outra.dias)) and self.de <= outra.ate and outra.de <= self.ate
        )

    def texto(self) -> str:
        """ "Seg a Sex 00:00–11:59" """
        return f"{texto_dias(self.dias)} {_hm(self.de)}–{_hm(self.ate)}"

    def out(self) -> dict:
        return {
            "id": str(self.id) if self.id is not None else None,
            "dias": list(self.dias),
            "de": _hm(self.de),
            "ate": _hm(self.ate),
            "tag": self.tag,
        }


@dataclass(frozen=True)
class Regras:
    """As regras de um número como valem agora (as tags com o ponto)."""

    geral: tuple[str, ...] = ()
    especificas: tuple[Especifica, ...] = ()

    @property
    def tags(self) -> set[str]:
        return {*self.geral, *(e.tag for e in self.especificas)}

    def versao(self) -> str:
        """O resumo do que a tela mostra: muda com o 1º, com a ordem e com cada específica."""
        conteudo = json.dumps([list(self.geral), [e.out() for e in self.especificas]])
        return hashlib.sha256(conteudo.encode()).hexdigest()[:16]


def _hm(h: time) -> str:
    return h.strftime("%H:%M")


def geral_de(primeira: str | None, demais: Sequence[str]) -> tuple[str, ...]:
    """A regra geral: o 1º (`produto_regras.prioridade_estoque`, "sp") e as gravadas do 2º em
    diante, sem a repetida. Sem 1º, vazia."""
    if not primeira:
        return ()
    return tuple(f".{t}" for t in dict.fromkeys([primeira, *demais]))


def _de_linhas(primeira: str | None, linhas: Sequence[ProdutoPrioridadeRegra]) -> Regras:
    demais: Sequence[str] = ()
    especificas = []
    for r in linhas:
        if r.tipo == PRIORIDADE_REGRA_GERAL:
            demais = r.tags
        else:
            assert r.dias and r.hora_inicio is not None and r.hora_fim is not None
            dias = tuple(sorted(set(r.dias)))
            especificas.append(
                Especifica(dias, r.hora_inicio, r.hora_fim, f".{r.tags[0]}", id=r.id)
            )
    return Regras(geral_de(primeira, demais), tuple(sorted(especificas, key=lambda e: e.ordem)))


async def _linhas(session: AsyncSession, base: str) -> list[ProdutoPrioridadeRegra]:
    return list(
        (
            await session.execute(
                select(ProdutoPrioridadeRegra)
                .where(ProdutoPrioridadeRegra.sku_base == base)
                .execution_options(populate_existing=True)
            )
        ).scalars()
    )


@dataclass(frozen=True)
class Numero:
    """O número a que as regras pertencem: o do código, ou o da 1ª peça do kit."""

    base: str
    kit: bool


def numero_do(sku: str, tags: Sequence[str]) -> Numero | None:
    """None quando o código não serve de chave (vazio, "a++b", ".ra")."""
    base = svc.base_valida(sku, tags)
    if base is None:
        return None
    return Numero(base.split("+")[0], "+" in base)


def _sem_outra_tag(ativas: dict[str, int], regras: Regras) -> bool:
    """Menos de duas tags de prioridade e nada guardado (mala, eletro, sem tag, .us)."""
    return len(ativas) < 2 and not regras.tags


async def ler(session: AsyncSession, numero: Numero, tags: Sequence[str], *, admin: bool) -> dict:
    """O que a tela lê (GET e resposta do PUT)."""
    primeira = (
        await session.execute(
            select(ProdutoRegra.prioridade_estoque).where(ProdutoRegra.sku_base == numero.base)
        )
    ).scalar_one_or_none()
    regras = _de_linhas(primeira, await _linhas(session, numero.base))
    ativas = await pprio.disponivel_por_tag(session, numero.base, pprio.tags_de_prioridade(tags))
    fora = _sem_outra_tag(ativas, regras)
    motivo = (
        MOTIVO_KIT
        if numero.kit
        else MOTIVO_SEM_OUTRA_TAG
        if fora
        else None
        if admin
        else MOTIVO_SO_ADMIN
    )
    return {
        "sku_base": numero.base,
        "pode_editar": motivo is None,
        "motivo": motivo,
        "versao": regras.versao(),
        "modo": get_settings().prioridade_regras,
        "opcoes": [
            {"tag": t, "ativo": t in ativas, "disponivel": ativas.get(t)}
            for t in ([] if fora else sorted({*ativas, *regras.tags}))
        ],
        "geral": list(regras.geral),
        "especificas": [e.out() for e in regras.especificas],
    }


# --------------------------------------------------------------- a gravação


def _formato(mensagem: str = MSG_FORMATO) -> PrioridadeRecusadaError:
    return PrioridadeRecusadaError(CODE_FORMATO, mensagem)


def _tag(v: object) -> str | None:
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if not isinstance(v, str):
        raise _formato()
    return pprio.tag_pedida(v)


def _hora(v: object) -> time:
    m = _HORA.fullmatch(v.strip()) if isinstance(v, str) else None
    if m is None:
        raise PrioridadeRecusadaError(CODE_HORARIO, MSG_HORARIO)
    return time(int(m[1]), int(m[2]))


def _dias(v: object) -> tuple[int, ...]:
    if v is None or v == []:
        raise PrioridadeRecusadaError(CODE_SEM_DIA, MSG_SEM_DIA)
    if not isinstance(v, list) or any(
        isinstance(d, bool) or not isinstance(d, int) or not 0 <= d <= 6 for d in v
    ):
        raise _formato()
    return tuple(sorted(set(v)))


def _geral_pedida(v: object) -> tuple[str, ...]:
    if not isinstance(v, list):
        raise _formato()
    tags = []
    for item in v:
        tag = _tag(item)
        if tag is None:
            raise _formato()
        if tag in tags:
            raise PrioridadeRecusadaError(
                CODE_REPETIDA, f"A tag {tag} está duas vezes na regra geral."
            )
        tags.append(tag)
    return tuple(tags)


def _especifica_pedida(v: object) -> Especifica:
    """Uma específica como a pessoa montou: a tag, os dias, o horário e o fim, nessa ordem."""
    if not isinstance(v, dict):
        raise _formato()
    tag = _tag(v.get("tag"))
    if tag is None:
        raise PrioridadeRecusadaError(CODE_SEM_TAG, MSG_SEM_TAG)
    dias = _dias(v.get("dias"))
    de, ate = _hora(v.get("de")), _hora(v.get("ate"))
    if ate < de:
        raise PrioridadeRecusadaError(CODE_FIM_ANTES, MSG_FIM_ANTES)
    ident = v.get("id")
    if ident is None:
        return Especifica(dias, de, ate, tag)
    uid = svc.uuid_ou_none(ident) if isinstance(ident, str) else None
    if uid is None:
        raise _formato()
    return Especifica(dias, de, ate, tag, id=uid)


def _especificas_pedidas(v: object) -> list[Especifica]:
    if not isinstance(v, list):
        raise _formato()
    if len(v) > ESPECIFICAS_MAX:
        raise _formato(f"São no máximo {ESPECIFICAS_MAX} regras específicas.")
    return [_especifica_pedida(x) for x in v]


def _casar(
    pedidas: Sequence[Especifica], guardadas: Sequence[Especifica]
) -> tuple[list[tuple[Especifica, Especifica | None]], list[Especifica]]:
    """Cada pedida com a guardada dela (pelo id; sem id, a de conteúdo igual) e as guardadas que
    saem. Id que não é deste número, ou repetido, é versão velha."""
    livres = {e.id: e for e in guardadas}
    pares: list[tuple[Especifica, Especifica | None]] = []
    for p in pedidas:
        atual = livres.pop(p.id, None) if p.id is not None else None
        if p.id is not None and atual is None:
            raise RegrasMudaramError
        pares.append((p, atual))
    for i, (p, atual) in enumerate(pares):
        if atual is None:
            igual = next((g for g in livres.values() if g.conteudo == p.conteudo), None)
            if igual is not None:
                pares[i] = (p, livres.pop(igual.id))
    return pares, list(livres.values())


async def _travar(session: AsyncSession, base: str) -> ProdutoRegra | None:
    """Uma gravação por vez no mesmo número (até o commit): a trava das regras e a linha de
    `produto_regras`, que o PUT do cadastro também escreve. Devolve essa linha, relida."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"produto_prioridade_regras:{base}"},
    )
    return (
        await session.execute(
            select(ProdutoRegra)
            .where(ProdutoRegra.sku_base == base)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def gravar(
    session: AsyncSession,
    numero: Numero,
    tags: Sequence[str],
    *,
    geral: object,
    especificas: object,
    versao: object,
    ator: UUID,
) -> bool:
    """Grava o que a tela mandou (as duas listas inteiras). Devolve se mudou alguma coisa; NÃO faz
    commit. Com recusa, quem chama desfaz a transação: nada fica gravado."""
    if numero.kit:
        raise PrioridadeRecusadaError(pprio.CODE_FORA, pprio.MSG_FORA)
    regra = await _travar(session, numero.base)
    linhas = await _linhas(session, numero.base)
    primeira = regra.prioridade_estoque if regra is not None else None
    atuais = _de_linhas(primeira, linhas)
    if versao != atuais.versao():
        raise RegrasMudaramError
    destinos = pprio.tags_de_prioridade(tags)
    ativas = await pprio.disponivel_por_tag(session, numero.base, destinos)
    if _sem_outra_tag(ativas, atuais):
        raise PrioridadeRecusadaError(pprio.CODE_FORA, pprio.MSG_FORA)

    def conferir(tag: str) -> None:
        """Tag de prioridade com o número simples e ativo nela."""
        pprio.exigir_tag_de_venda(tag, destinos)
        pprio.exigir_ativo(numero.base + tag, tag in ativas)

    nova_geral = _geral_pedida(geral)
    if nova_geral[:1] != atuais.geral[:1]:
        for tag in nova_geral[:1]:
            conferir(tag)
    for tag in nova_geral[1:]:
        if tag not in atuais.geral:  # a que já estava passa, mesmo inativada depois
            conferir(tag)
    pares, saem = _casar(_especificas_pedidas(especificas), atuais.especificas)
    for pedida, atual in pares:
        if atual is None or atual.conteudo != pedida.conteudo:
            conferir(pedida.tag)
    for a, b in combinations(sorted((p for p, _ in pares), key=lambda e: e.ordem), 2):
        if a.cruza(b):
            raise PrioridadeRecusadaError(
                CODE_CRUZAM, f"Duas regras se cruzam: {a.texto()} e {b.texto()}."
            )

    mudou = False
    if nova_geral[:1] != atuais.geral[:1]:
        valor = nova_geral[0][1:] if nova_geral else None
        mudou |= svc.gravar_campos(session, numero.base, regra, {"prioridade_estoque": valor}, ator)
    por_id = {r.id: r for r in linhas}
    linha_geral = next((r for r in linhas if r.tipo == PRIORIDADE_REGRA_GERAL), None)
    demais = [t[1:] for t in nova_geral[1:]]
    # Contra o que está GUARDADO, não contra o que a tela mostra: com o 1º trocado pelo menu do
    # cadastro, a leitura esconde tags que voltariam sozinhas com o próximo 1º.
    if demais != (linha_geral.tags if linha_geral is not None else []):
        mudou |= await _por(
            session,
            linha_geral,
            ator,
            {"tags": demais} if demais else None,
            base=numero.base,
            tipo=PRIORIDADE_REGRA_GERAL,
        )
    for guardada in saem:
        assert guardada.id is not None
        mudou |= await _por(session, por_id[guardada.id], ator, None)
    for pedida, atual in pares:
        if atual is not None and atual.conteudo == pedida.conteudo:
            continue
        mudou |= await _por(
            session,
            por_id[atual.id] if atual is not None and atual.id is not None else None,
            ator,
            {
                "dias": list(pedida.dias),
                "hora_inicio": pedida.de,
                "hora_fim": pedida.ate,
                "tags": [pedida.tag[1:]],
            },
            base=numero.base,
            tipo=PRIORIDADE_REGRA_ESPECIFICA,
        )
    await session.flush()
    return mudou


async def _por(
    session: AsyncSession,
    linha: ProdutoPrioridadeRegra | None,
    ator: UUID,
    valores: dict | None,
    *,
    base: str = "",
    tipo: str = "",
) -> bool:
    """Cria, muda ou apaga (`valores` None) uma linha de `produto_prioridade_regras`."""
    if valores is None:
        if linha is None:
            return False
        await session.delete(linha)
        return True
    if linha is None:
        session.add(
            ProdutoPrioridadeRegra(sku_base=base, tipo=tipo, atualizado_por=ator, **valores)
        )
        return True
    for k, v in valores.items():
        setattr(linha, k, v)
    linha.atualizado_por = ator
    linha.atualizado_em = func.now()
    return True


async def numero_da_rota(session: AsyncSession, sku: str) -> tuple[Numero | None, list[str]]:
    """O número do endereço e a lista "Tag de envio" lida uma vez só."""
    tags = await tags_de_envio(session)
    return numero_do(sku, tags), tags
