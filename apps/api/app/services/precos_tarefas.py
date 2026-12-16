"""Tabela de Preços › Tarefas e Resumo (M-218/M-221, 01/12/2026): as regras que as rotas
(`routers/pricing_tarefas.py`) e o disparo do worker dividem.

- Contas de uma tarefa: as do departamento, de uma das plataformas escolhidas, que ainda
  existem e não estão arquivadas, como a aba Contas as mostra (sem a coluna de catálogo e
  com o par Clássico/Premium do ML numa conta só, a do Clássico). A conta arquivada ou
  excluída depois de escolhida fica de fora (`contas_da_tarefa`), em silêncio.
- Equipe da conta: a MESMA régua da coluna Equipe da aba Contas
  (`routers/pricing._equipes_das_contas`, reaproveitada por import tardio como em
  services/pricing/conferencia.py), escrita como o número da equipe: 1/2/3 (a equipe de
  vendas 101/102/103) — o mesmo número do rótulo "1 / 2". A pessoa recebe a parte das Equipes do
  bloco Contas da janela dela (`users.sales_teams`, M-977: `usuarios_por_equipe`).
- Validação de criar e editar (M-218 item 3): `aplicar`, que levanta `TarefaInvalidaError` com
  a frase curta que a rota devolve em 422.
- Resumo: quem vê cada linha (`equipes_que_ve`: a equipe GRAVADA na linha contra
  `users.sales_teams`, como a aba Contas), o aviso do sino da linha (`chave_aviso_melhoria`,
  `da_equipe_que_veem`, `tirar_aviso_da_melhoria`), a linha nova do disparo
  (`linha_do_resumo`) e a limpeza dos 180 dias (`apagar_resumo_antigo`).
- Centros de custo (M-501, 05/12/2026, migration 0573): a tarefa tem um ou mais
  (`pricing_tarefa_centros`, `centros_das_tarefas`). As contas que ela alcança são a união das
  contas de cada centro (`contas_dos_centros`: `contas_do_departamento` de cada um, juntas); a
  conta de fora deles é recusada e, ao tirar um centro, as contas dele saem. O
  `pricing_tarefas.segment_id` fica só para compatibilidade: o primeiro centro, A–Z pelo nome.
  A linha nova do Resumo grava o centro da CONTA.
- Cobrança "nenhuma" e Informativo (M-504, 05/12/2026, migration 0574): `aplicar` aceita a
  cobrança "nenhuma" e confere o informativo com as mesmas regras e frases da cobrança ("do
  informativo"); tipo diferente de "usuario" limpa o usuário, nos dois.
- Contas (M-728, 10/12/2026, migration 0612): a tarefa da Financeiro › Contas › Gerente não tem o
  centro da Vendas, plataforma nem conta; tem os centros de custo do CADASTRO (`centro_custo_ids`,
  vários, opcional) e o Agente (`agente_tipo` e `agente_ids`, de Cadastros › Financeiro ›
  Fornecedor / Cliente). A Observação é Cobrança Nenhuma/Usuário e Informativo Nenhum/Usuário.
  O texto do Agente (a coluna, o Resumo e o disparo) é `rotulo_do_agente`.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import and_, delete, exists, func, not_, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.deps.team_scope import nome_da_equipe, numero_da_equipe
from app.models import (
    Alert,
    AlertType,
    CentroCusto,
    Marca,
    PricingAccount,
    PricingTarefa,
    PricingTarefaCentro,
    PricingTarefaResumo,
    Segment,
    User,
    UserRole,
    UserStatus,
)
from app.models.financeiro_contas import FinanceiroAgente
from app.models.pricing import CANAL_KIT
from app.models.pricing_tarefa import (
    AGENTE_CLIENTE,
    AGENTE_FORNECEDOR,
    AGENTE_TODOS,
    AREA_CONTAS,
    AREA_MARKETING,
    AREA_VENDAS,
    AREAS_COMO_CONTAS,
    AREAS_SEM_CENTRO,
    COBRANCA_NENHUMA,
    COBRANCA_USUARIO,
    COBRANCAS_DA_CONTAS,
    INFORMATIVO_NENHUM,
    INFORMATIVO_USUARIO,
    TIPOS_AGENTE,
    TIPOS_COBRANCA,
    TIPOS_INFORMATIVO,
    VEZES_GRAVAVEIS,
    VEZES_POR_DIA,
)
from app.schemas.pricing_tarefas import (
    AgenteDaTarefaOut,
    CentroDaTarefaOut,
    ContaDaTarefaOut,
    EquipeDaCobranca,
    EquipeDoResumoOut,
    MarcaDaTarefaOut,
    PlataformaOpcao,
    ResumoOut,
    TarefaOut,
    TarefasOpcoesOut,
    UsuarioDaCobrancaOut,
)
from app.services import quem_fez
from app.services.equipes import equipe_de_vendas, equipes_do_cadastro
from app.services.store_departments import (
    ler_plataformas_da_vendas,
    nome_na_vendas,
    plataformas_da_vendas,
)
from app.services.threema import threema_id_valido

# Os dias do Resumo e do disparo são os de Brasília.
SP_TZ = ZoneInfo("America/Sao_Paulo")

# M-769 (11/12/2026): o rótulo de cada plataforma é o Nome do cadastro de Plataforma (M-756), pela
# troca da Vendas (store_departments.nome_na_vendas: 'mercadolivre' → o nome do ml). A lista fica em
# memória: as rotas e o disparo leem o cadastro uma vez (ler_plataformas_da_vendas) e o
# rotulo_plataforma, síncrono, roda por linha sem banco.

# O Resumo devolve no máximo tantas linhas (as mais novas); o resto fica para o filtro de data.
TETO_RESUMO = 5000
# Quanto tempo o Resumo guarda (M-221 item 1).
DIAS_DO_RESUMO = 180
# Começo da chave do aviso "Escreva a melhoria" (`chave_aviso_melhoria`).
PREFIXO_AVISO_MELHORIA = "precos_resumo:"


# As frases do 422 da Frequência (M-345).
FRASE_VEZES = "Vezes por dia: 1, 2, 3, 4, 6 ou 8."
FRASE_DIA = "Dia da semana: 0 (segunda) a 6 (domingo)."
FRASE_SEMANAL_1X = "1x por semana: vezes por dia tem de ser 1."
# As frases do 422 dos centros de custo (M-501). "Centro de custo inválido." é a de antes
# (`_centros_validos`, a mesma régua do departamento da tarefa); "Conta de outro centro de
# custo." é a da M-500 (`_motivo_da_conta_fora`).
FRASE_SEM_CENTRO = "Escolha pelo menos um centro de custo."
FRASE_CENTRO_INVALIDO = "Centro de custo inválido."
FRASE_CONTA_OUTRO_CENTRO = "Conta de outro centro de custo."

# M-722 (10/12/2026): a Marketing. As redes sociais das colunas, na ordem e com o nome da tela
# (apps/web/lib/redesSociais.ts; os códigos de `redes_sociais.plataforma`). Enquanto o cadastro
# Redes sociais (M-720) não estiver no ar, são estas 6.
REDES_DA_MARKETING: tuple[tuple[str, str], ...] = (
    ("instagram", "Instagram"),
    ("facebook", "Facebook"),
    ("twitter", "X (Twitter)"),
    ("tiktok", "TikTok"),
    ("youtube", "YouTube"),
    ("shopee", "Shopee Vídeo"),
)
FRASE_SEM_MARCA = "Escolha pelo menos uma marca."
FRASE_MARCA_INVALIDA = "Marca inválida."
FRASE_SEM_REDE = "Escolha pelo menos uma rede social."
FRASE_REDE_INVALIDA = "Rede social inválida."
FRASE_SO_NA_MARKETING = "Marcas e redes sociais são só da Marketing."
FRASE_SEM_CENTRO_NA_AREA = "Esta área não tem centro de custo, plataforma nem conta."
FRASE_SEM_COBRANCA_NA_AREA = "Esta área não tem cobrança: só o Informativo."
FRASE_INFORMATIVO_DA_AREA = "Informativo: Nenhum ou um usuário."

# M-728 (10/12/2026): a Contas (Financeiro › Contas › Gerente).
FRASE_SO_NA_CONTAS = "Centro de custo e Agente: só na Contas."
FRASE_CONTAS_SEM_PLATAFORMA = (
    "Na Contas não há plataforma nem conta, e o centro de custo é o do cadastro Centro de custo."
)
FRASE_COBRANCA_DA_CONTAS = "Na Contas, a cobrança é Nenhuma ou um usuário."
# M-801 (11/12/2026): a Valuation e a Compras (como a Contas, sem o centro do cadastro e o Agente).
FRASE_COBRANCA_DA_AREA = "Nesta área, a cobrança é Nenhuma ou um usuário."
FRASE_CENTRO_CUSTO_INVALIDO = "Centro de custo não encontrado. Atualize e escolha de novo."
FRASE_AGENTE_TIPO_INVALIDO = "Tipo de agente inválido."
FRASE_AGENTE_INVALIDO = "Agente não encontrado. Atualize e escolha de novo."
FRASE_AGENTE_DE_OUTRO_TIPO: dict[str, str] = {
    AGENTE_FORNECEDOR: "Só fornecedores: marque só nomes de Cadastros › Financeiro › Fornecedor.",
    AGENTE_CLIENTE: "Só clientes: marque só nomes de Cadastros › Financeiro › Cliente.",
}
# O texto da coluna Agente sem nenhum nome marcado (vale para todos os agentes do tipo) e o de
# cada marcado que saiu do cadastro (nunca vira "Todos": `rotulo_do_agente`).
ROTULO_DO_TIPO_DE_AGENTE: dict[str, str] = {
    AGENTE_TODOS: "Todos",
    AGENTE_FORNECEDOR: "Fornecedores",
    AGENTE_CLIENTE: "Clientes",
}
AGENTE_EXCLUIDO = "(agente excluído)"


class TarefaInvalidaError(ValueError):
    """Pedido de criar/editar fora das regras da M-218 (a rota devolve 422 com a frase)."""

    def __init__(self, mensagem: str) -> None:
        super().__init__(mensagem)
        self.mensagem = mensagem


# ------------------------------------------------------------------ rótulos e equipes


def rotulo_plataforma(valor: object) -> str:
    """'mercadolivre' → o Nome do ml no cadastro ('ML'); valor fora do cadastro volta como veio."""
    v = getattr(valor, "value", valor)
    return nome_na_vendas(str(v))


def numero_da_equipe_da_conta(sales_team: int) -> int:
    """A equipe de vendas da loja (101/102/103) → o número que a coluna Equipe mostra (1/2/3).
    Código fora das três fica como está (a coluna também o mostra assim: "Equipe N" → "N")."""
    numero = numero_da_equipe(sales_team)
    return numero if numero is not None else sales_team


def rotulo_equipes(numeros: Iterable[int] | None) -> str | None:
    """[1] → "1"; [1, 2] → "1 / 2"; vazio → None (a tela escreve "—")."""
    lista = sorted(set(numeros or ()))
    return " / ".join(str(n) for n in lista) or None


def nome_da_equipe_do_numero(numero: int) -> str | None:
    """1 → o Nome da equipe no cadastro (a última leitura: quem responde lê antes). Número fora do
    cadastro (equipe excluída) → None: nunca o "Equipe N" de reserva de `nome_da_equipe`."""
    codigo = equipe_de_vendas(numero)
    return nome_da_equipe(codigo) if codigo is not None else None


async def equipes_das_contas(
    session: AsyncSession, contas: Sequence[PricingAccount]
) -> dict[UUID, tuple[int, ...]]:
    """Conta → números das equipes (1/2/3), pela régua da coluna Equipe da aba Contas
    (`routers/pricing._equipes_das_contas`). Conta sem equipe não entra no dicionário."""
    from app.routers.pricing import _equipes_das_contas  # tardio: o router importa muito

    por_conta = await _equipes_das_contas(session, list(contas))
    return {
        conta_id: tuple(sorted({numero_da_equipe_da_conta(n) for n in numeros}))
        for conta_id, numeros in por_conta.items()
        if numeros
    }


# ------------------------------------------------------------------ contas


@dataclass(frozen=True)
class ContaDaTarefa:
    """Uma conta que a tarefa alcança, com as equipes de AGORA (1/2/3; vazia = sem equipe).
    M-501: `segment_id` e `centro` = o centro de custo da conta (`pricing_accounts.segment_id`
    e o nome dele); vazios só na conta montada à mão (um robô ou um teste)."""

    id: UUID
    nome: str
    plataforma: str
    equipes: tuple[int, ...] = ()
    segment_id: UUID | None = None
    centro: str | None = None

    @property
    def equipe(self) -> str | None:
        return rotulo_equipes(self.equipes)

    def out(self) -> ContaDaTarefaOut:
        return ContaDaTarefaOut(
            id=self.id,
            nome=self.nome,
            plataforma=self.plataforma,
            equipe=self.equipe,
            segment_id=self.segment_id,
        )


def _chave_conta(c: ContaDaTarefa) -> tuple[str, str, str]:
    # Plataforma e nome, A–Z; o centro só desempata (a mesma conta em dois centros, M-501).
    return (rotulo_plataforma(c.plataforma).lower(), c.nome.lower(), (c.centro or "").casefold())


def _ordem_tipo_ml(conta: PricingAccount) -> int:
    """Clássico antes do Premium (a mesma ordem de `ordemTipo` da tela)."""
    tipo = (conta.listing_type or "").lower()
    if "classico" in tipo or "clássico" in tipo:
        return 0
    if "premium" in tipo:
        return 1
    return 2


def _sem_a_metade_premium(contas: Sequence[PricingAccount]) -> list[PricingAccount]:
    """O par Clássico/Premium do ML (M-53, `par_id`) é UMA conta na aba Contas (a do
    Clássico, onde a tela grava); a do Premium sai. Par incompleto fica como está."""
    por_par: dict[UUID, list[PricingAccount]] = {}
    for c in contas:
        if c.par_id is not None:
            por_par.setdefault(c.par_id, []).append(c)
    fora: set[UUID] = set()
    for linhas in por_par.values():
        if len(linhas) >= 2:
            linhas.sort(key=_ordem_tipo_ml)
            fora.update(c.id for c in linhas[1:])
    return [c for c in contas if c.id not in fora]


async def contas_do_departamento(session: AsyncSession, segment_id: UUID) -> list[ContaDaTarefa]:
    """As contas que uma tarefa do departamento pode escolher: do departamento, sem loja ou
    integração arquivada (a mesma régua do `/accounts`: `_exclude_archived_accounts`), sem
    a coluna de catálogo e com o par do ML numa conta só — as contas da aba Contas (Celular
    em 01/12/2026: 37 em 9 plataformas). SEM a cerca de equipe: a tarefa é do departamento
    inteiro. Ordem: plataforma (rótulo) e nome, A–Z."""
    return await contas_dos_centros(session, [segment_id])


async def contas_dos_centros(session: AsyncSession, centros: Iterable[UUID]) -> list[ContaDaTarefa]:
    """M-501: as contas de TODOS os centros marcados — as de `contas_do_departamento` de
    cada centro, juntas (uma leitura só; o par Clássico/Premium do ML é tirado dentro de cada
    centro, como antes). A mesma conta da loja em dois centros são duas contas (uma de cada
    centro, cada uma com o seu `segment_id`): Celular + Eletro em Amazon, ML, Shopee e TikTok
    davam 60 em 05/12/2026 (30 de cada). Ordem: plataforma (rótulo), nome e centro, A–Z."""
    from app.routers.pricing import _exclude_archived_accounts  # tardio, ver acima

    ids = list(dict.fromkeys(centros))
    if not ids:
        return []
    stmt = select(PricingAccount).where(
        PricingAccount.segment_id.in_(ids), PricingAccount.canal == CANAL_KIT
    )
    por_centro: dict[UUID, list[PricingAccount]] = {}
    for c in (await session.execute(_exclude_archived_accounts(stmt))).scalars().all():
        por_centro.setdefault(c.segment_id, []).append(c)
    linhas = [c for lista in por_centro.values() for c in _sem_a_metade_premium(lista)]
    equipes = await equipes_das_contas(session, linhas)
    nomes = await nomes_dos_centros(session, ids)
    contas = [
        ContaDaTarefa(
            id=c.id,
            nome=c.name,
            plataforma=getattr(c.platform, "value", c.platform),
            equipes=equipes.get(c.id, ()),
            segment_id=c.segment_id,
            centro=nomes.get(c.segment_id),
        )
        for c in linhas
    ]
    return sorted(contas, key=_chave_conta)


def contas_da_tarefa(tarefa: Any, dos_centros: Sequence[ContaDaTarefa]) -> list[ContaDaTarefa]:
    """As contas da tarefa que ainda valem: escolhidas, entre as dos centros da tarefa
    (`contas_dos_centros(session, <centros da tarefa>)`; antes da M-501, as do departamento)
    e de uma das plataformas dela. A arquivada, a excluída e a que mudou de plataforma ou
    foi para um centro fora da tarefa ficam de fora. É esta lista que a tela mostra e que o
    disparo cobra."""
    ids = set(tarefa.conta_ids or ())
    plataformas = set(tarefa.plataformas or ())
    return [c for c in dos_centros if c.id in ids and c.plataforma in plataformas]


# ------------------------------------------------------------------ centros de custo (M-501)


async def nomes_dos_centros(session: AsyncSession, ids: Iterable[UUID]) -> dict[UUID, str]:
    """Centro → nome (`segments.name`)."""
    lista = list(dict.fromkeys(ids))
    if not lista:
        return {}
    rows = await session.execute(select(Segment.id, Segment.name).where(Segment.id.in_(lista)))
    return {r.id: r.name or "" for r in rows}


def em_ordem_de_nome(ids: Iterable[UUID], nomes: dict[UUID, str]) -> list[UUID]:
    """Os centros A–Z pelo nome (sem repetir); o id desempata."""
    return sorted(dict.fromkeys(ids), key=lambda i: (nomes.get(i, "").casefold(), str(i)))


async def centros_das_tarefas(
    session: AsyncSession, tarefas: Sequence[Any]
) -> dict[UUID, list[UUID]]:
    """Tarefa → os centros dela, A–Z pelo nome: as linhas de `pricing_tarefa_centros`. A
    tarefa sem nenhuma linha (gravada direto no banco, ou pelo código de antes da M-501
    depois da 0573) vale com o `segment_id` dela como centro único. Duas leituras, para
    qualquer número de tarefas."""
    ids = [t.id for t in tarefas if t.id is not None]
    por_tarefa: dict[UUID, list[UUID]] = {}
    if ids:
        rows = await session.execute(
            select(PricingTarefaCentro.tarefa_id, PricingTarefaCentro.segment_id).where(
                PricingTarefaCentro.tarefa_id.in_(ids)
            )
        )
        for tarefa_id, segment_id in rows:
            por_tarefa.setdefault(tarefa_id, []).append(segment_id)
    for t in tarefas:
        if not por_tarefa.get(t.id) and t.segment_id is not None:
            por_tarefa[t.id] = [t.segment_id]
    nomes = await nomes_dos_centros(session, {s for lista in por_tarefa.values() for s in lista})
    return {tid: em_ordem_de_nome(lista, nomes) for tid, lista in por_tarefa.items()}


async def centros_da_tarefa(session: AsyncSession, tarefa: Any) -> list[UUID]:
    """Os centros de UMA tarefa (`centros_das_tarefas`). A tarefa ainda sem id (em memória):
    só o `segment_id`."""
    if tarefa.id is None:
        return [tarefa.segment_id] if tarefa.segment_id is not None else []
    return (await centros_das_tarefas(session, [tarefa])).get(tarefa.id, [])


def clausula_tarefas_do_centro(segment_id: UUID) -> ColumnElement[bool]:
    """O WHERE das tarefas que têm o centro entre os seus (a lista `?dept=`), com a mesma
    régua de `centros_das_tarefas`: a linha em `pricing_tarefa_centros` ou, na tarefa sem
    nenhuma linha, o `segment_id`."""
    alguma = exists().where(PricingTarefaCentro.tarefa_id == PricingTarefa.id)
    deste = exists().where(
        PricingTarefaCentro.tarefa_id == PricingTarefa.id,
        PricingTarefaCentro.segment_id == segment_id,
    )
    return or_(deste, and_(not_(alguma), PricingTarefa.segment_id == segment_id))


async def gravar_centros(session: AsyncSession, tarefa_id: UUID, centros: Sequence[UUID]) -> None:
    """Deixa em `pricing_tarefa_centros` exatamente os `centros` da tarefa (tira os que
    saíram, põe os novos). A tarefa já tem de estar no banco (flush); não faz commit."""
    atuais = set(
        (
            await session.execute(
                select(PricingTarefaCentro.segment_id).where(
                    PricingTarefaCentro.tarefa_id == tarefa_id
                )
            )
        ).scalars()
    )
    novos = list(dict.fromkeys(centros))
    saem = atuais - set(novos)
    if saem:
        await session.execute(
            delete(PricingTarefaCentro).where(
                PricingTarefaCentro.tarefa_id == tarefa_id,
                PricingTarefaCentro.segment_id.in_(list(saem)),
            )
        )
    for segment_id in novos:
        if segment_id not in atuais:
            session.add(PricingTarefaCentro(tarefa_id=tarefa_id, segment_id=segment_id))
    await session.flush()


# ------------------------------------------------------------------ usuários da cobrança


def com_threema() -> ColumnElement[bool]:
    """O WHERE de quem pode receber a cobrança pelo Threema: ativo, com o Threema preenchido,
    sem usuário de sistema — a régua de `services/threema.diretorio` para os usuários. O
    formato do ID (`threema.threema_id_valido`) é conferido depois, em Python
    (`threema_valido`)."""
    return (
        User.threema.is_not(None)
        & (func.trim(User.threema) != "")
        & (User.status == UserStatus.ACTIVE)
        & User.disabled_at.is_(None)
        & User.open_id.notlike("system:%")
    )


def threema_valido(u: User) -> bool:
    """O ID do Threema no formato certo — a mesma régua do disparo e de Cadastros › Envios
    Threema (`threema_envios._usuario_valido`): quem o menu oferece é quem recebe."""
    return threema_id_valido(u.threema)


def nome_do_usuario(u: User | None) -> str | None:
    if u is None:
        return None
    return quem_fez.nome_do_usuario(u)


async def usuarios_com_threema(session: AsyncSession) -> list[User]:
    """Os usuários que a Cobrança oferece e que recebem (ativos, com Threema válido), A–Z
    pelo nome."""
    rows = (await session.execute(select(User).where(com_threema()))).scalars().all()
    return sorted(
        (u for u in rows if threema_valido(u)), key=lambda u: (nome_do_usuario(u) or "").lower()
    )


def usuarios_por_equipe(usuarios: Sequence[User]) -> dict[int, list[User]]:
    """Quem recebe a parte de cada equipe no tipo "equipe" (M-220): os usuários com Threema
    (`usuarios_com_threema`) pelas Equipes do bloco Contas da janela deles (`users.sales_teams`,
    101/102/103 → o número 1/2/3 da Equipe da conta, pelo cadastro de equipes: quem chama lê o
    cadastro antes), em ordem numérica e, dentro da equipe, A–Z. Desde a M-977 (16/12/2026), no
    lugar da Equipe única que saiu: quem tem várias equipes recebe a parte de cada uma; sem equipe
    (ou só com código solto, 201 ou 10001, que não é equipe) não recebe."""
    por_equipe: dict[int, list[User]] = {}
    for u in usuarios:
        numeros = {numero_da_equipe(c) for c in u.sales_teams or ()} - {None}
        for n in numeros:
            por_equipe.setdefault(n, []).append(u)
    return {
        n: sorted(lista, key=lambda u: (nome_do_usuario(u) or "").lower())
        for n, lista in sorted(por_equipe.items())
    }


def equipes_da_cobranca(usuarios: Sequence[User]) -> list[EquipeDaCobranca]:
    """O rodapé do menu Cobrança: os nomes de `usuarios_por_equipe` e o Nome de cada equipe no
    cadastro (M-932; a última leitura: `opcoes` lê antes)."""
    return [
        EquipeDaCobranca(
            equipe=n,
            nome=nome_da_equipe_do_numero(n),
            nomes=[nome_do_usuario(u) or "" for u in lista],
        )
        for n, lista in usuarios_por_equipe(usuarios).items()
    ]


# ------------------------------------------------------------------ validação (M-218 item 3)


def _plataformas(
    valores: Iterable[Any] | None, ja_gravadas: Iterable[Any] | None = None
) -> list[str]:
    # M-769: aceita qualquer plataforma do cadastro que esteja na Vendas (a lista lida em
    # `aplicar`) e as já gravadas na tarefa (nada some se sair do cadastro depois); fora disso,
    # "Plataforma inválida." como antes. Grava o código da Vendas.
    validas = set(plataformas_da_vendas()) | {str(v) for v in ja_gravadas or ()}
    saida: set[str] = set()
    for v in valores or ():
        valor = str(getattr(v, "value", v)).strip().lower()
        if valor not in validas:
            raise TarefaInvalidaError("Plataforma inválida.")
        saida.add(valor)
    return sorted(saida, key=lambda v: rotulo_plataforma(v).lower())


def _centros_do_corpo(dados: dict[str, Any]) -> list[Any] | None:
    """Os centros pedidos no corpo (M-501): `segment_ids` ou, sem ele, o `segment_id` sozinho
    como lista de um. None = o corpo não fala de centro (a edição que não mexe nele); lista
    vazia = falou, mas sem nenhum (null ou [])."""
    if dados.get("segment_ids") is not None:
        return list(dados["segment_ids"])
    if dados.get("segment_id") is not None:
        return [dados["segment_id"]]
    if "segment_ids" in dados or "segment_id" in dados:
        return []
    return None


async def _centros_validos(session: AsyncSession, pedidos: Sequence[Any]) -> list[UUID]:
    """Confere os centros pedidos e os devolve A–Z pelo nome, sem repetir (o repetido conta
    uma vez). Pelo menos um; cada um tem de ser uma raiz de `segments` (a régua de antes,
    `_departamento_valido`: Celular, Eletro, Mala — o filho, não)."""
    ids = list(dict.fromkeys(pedidos))
    if not ids:
        raise TarefaInvalidaError(FRASE_SEM_CENTRO)
    rows = (
        await session.execute(
            select(Segment.id, Segment.name).where(Segment.id.in_(ids), Segment.parent_id.is_(None))
        )
    ).all()
    if len(rows) != len(ids):
        raise TarefaInvalidaError(FRASE_CENTRO_INVALIDO)
    return em_ordem_de_nome(ids, {r.id: r.name or "" for r in rows})


async def _usuario_valido(
    session: AsyncSession, user_id: UUID | None, de: str = "da cobrança"
) -> None:
    """O usuário escolhido recebe pelo Threema (ativo, com Threema válido). `de`: "da cobrança"
    ou, no Informativo (M-504), "do informativo" — as mesmas frases."""
    if user_id is None:
        raise TarefaInvalidaError(f"Escolha o usuário {de}.")
    u = (
        await session.execute(select(User).where(User.id == user_id, com_threema()))
    ).scalar_one_or_none()
    if u is None or not threema_valido(u):
        raise TarefaInvalidaError(f"O usuário {de} precisa estar ativo e com Threema.")


async def _motivo_da_conta_fora(
    session: AsyncSession, conta_id: UUID, centros: Sequence[UUID]
) -> str:
    """Por que a conta não está entre as que a tarefa pode escolher (M-501: as dos centros
    marcados, todos)."""
    from app.routers.pricing import _exclude_archived_accounts  # tardio, ver acima

    conta = await session.get(PricingAccount, conta_id)
    if conta is None or conta.canal != CANAL_KIT:
        return "Conta não encontrada."
    if conta.segment_id not in set(centros):
        return FRASE_CONTA_OUTRO_CENTRO
    viva = (
        await session.execute(
            _exclude_archived_accounts(
                select(PricingAccount.id).where(PricingAccount.id == conta_id)
            )
        )
    ).first()
    if viva is None:
        return "Conta arquivada."
    return "Conta não encontrada."  # a metade Premium do par do ML


def _dia_valido(dia: Any) -> bool:
    """0 a 6, inteiro de verdade: "3", 3.0 e true não passam (sem conversão automática)."""
    return type(dia) is int and 0 <= dia <= 6


async def aplicar(
    session: AsyncSession,
    tarefa: PricingTarefa,
    dados: dict[str, Any],
    *,
    nova: bool,
    agora: datetime | None = None,
) -> list[UUID] | None:
    """Confere `dados` (os campos enviados no corpo) e grava em `tarefa`; nada é gravado
    no banco aqui (o commit é da rota, que na edição trava a linha antes). Levanta
    `TarefaInvalidaError` na primeira regra quebrada.

    Centros de custo (M-501): devolve os centros novos (A–Z pelo nome), que a rota grava em
    `pricing_tarefa_centros` (`gravar_centros`) depois do flush da tarefa, ou None quando o
    corpo não fala de centro (a edição que não mexe neles). Nova tarefa: `segment_ids` ou o
    `segment_id` sozinho; pelo menos um, cada um uma raiz. `tarefa.segment_id` passa ao
    primeiro da lista. As contas valem se forem de um dos centros (todos juntos); tirar um
    centro (sem mandar as contas) tira as contas dele na mesma gravação.

    Regras (M-218 item 3 e M-345): tarefa não vazia; vezes por dia enviada só 1, 2, 3, 4, 6 ou
    8 (`VEZES_GRAVAVEIS`; o 12x/24x já gravado passa só regravando o mesmo valor, e a edição
    que não manda as vezes não esbarra nele); dia da semana null ou 0 a 6 (inteiro) e, na
    tarefa como fica, preenchido só com 1 vez por dia; cobrança só "plataforma", "equipe",
    "usuario" ou "nenhuma" (M-504); no "usuario", o usuário ativo e com Threema; o informativo
    (M-504) só "nenhum" (o padrão da tarefa nova), "equipe" ou "usuario", com as mesmas regras
    do usuário; fora do "usuario", o usuário fica vazio, nos dois; cada conta das plataformas
    escolhidas, de um dos centros da tarefa e não arquivada. Tirar uma plataforma (sem mandar
    as contas) tira as contas dela. Na edição só se confere o que veio: mudar o texto não
    esbarra no usuário que perdeu o Threema. Nova tarefa: tudo é conferido.

    Trocar a frequência na edição (vezes ou dia: diária ↔ semanal, outro dia, outras vezes)
    nunca dispara para trás (M-345 item 7): `ultimo_disparo_em` passa ao maior entre o atual
    e o último horário já vencido da frequência nova (sem olhar o fim de semana; nunca
    recua), e vale o próximo horário. Regravar a mesma frequência não mexe.

    M-728 (a Contas): sem o centro da Vendas, plataforma e conta; os centros do cadastro e o Agente
    (`_aplicar_centros_e_agentes`); a cobrança só "nenhuma" ou "usuario" (obrigatória na tarefa
    nova, como na Vendas) e o informativo só "nenhum" ou "usuario". As outras áreas recusam centro
    do cadastro, agentes e tipo diferente de "todos" (`FRASE_SO_NA_CONTAS`).

    M-801 (a Valuation e a Compras, `AREAS_COMO_CONTAS`): como a Contas, sem centro nenhum (nem o
    do cadastro) e sem o Agente: a cobrança só "nenhuma" ou "usuario" (`FRASE_COBRANCA_DA_AREA`) e
    o informativo só "nenhum" ou "usuario"; sem marcas e redes (da Marketing)."""
    # M-769: a lista do cadastro de Plataforma, lida ANTES de mexer na tarefa (a leitura da base é
    # num SAVEPOINT, que grava antes o que estiver pendente na sessão).
    if nova or "plataformas" in dados:
        await ler_plataformas_da_vendas(session)
    frequencia_antes = (tarefa.vezes_por_dia, tarefa.dia_da_semana)
    # M-722: a área sem centro (a Marketing) não tem centro, plataforma, conta nem cobrança; a
    # Marketing tem as marcas e as redes sociais. As outras áreas (a Contas, M-728, também) não
    # aceitam marcas nem redes. M-728: a Contas tem a cobrança (Nenhuma ou um usuário).
    area = tarefa.area or AREA_VENDAS
    sem_centro = area in AREAS_SEM_CENTRO
    contas_area = area == AREA_CONTAS
    # M-801: a cobrança Nenhuma/Usuário da Contas também na Valuation e na Compras.
    como_contas = area in AREAS_COMO_CONTAS
    centros_pedidos = _centros_do_corpo(dados)
    centros_novos: list[UUID] | None = None
    if sem_centro:
        _recusar_o_que_a_area_nao_tem(dados, area)
        if nova:
            tarefa.segment_id = None
            tarefa.plataformas = []
            tarefa.conta_ids = []
            if not como_contas:
                tarefa.cobranca_tipo = COBRANCA_NENHUMA
                tarefa.cobranca_usuario_id = None
    if area == AREA_MARKETING:
        await _aplicar_marcas_e_redes(session, tarefa, dados, nova=nova)
    elif dados.get("marca_ids") or dados.get("redes"):
        raise TarefaInvalidaError(FRASE_SO_NA_MARKETING)
    # M-728: o centro do cadastro e o Agente, só na Contas.
    if contas_area:
        await _aplicar_centros_e_agentes(session, tarefa, dados, nova=nova)
    elif _fala_de_centro_ou_agente(dados):
        raise TarefaInvalidaError(FRASE_SO_NA_CONTAS)
    if not sem_centro and (nova or centros_pedidos is not None):
        centros_novos = await _centros_validos(session, centros_pedidos or [])
        # Só para compatibilidade (a tela de antes e quem lê a coluna): o primeiro A–Z.
        tarefa.segment_id = centros_novos[0]

    if nova or "tarefa" in dados:
        texto = (dados.get("tarefa") or "").strip()
        if not texto:
            raise TarefaInvalidaError("Descreva a tarefa.")
        tarefa.tarefa = texto

    if nova or "vezes_por_dia" in dados:
        vezes = dados.get("vezes_por_dia")
        regravada = (
            not nova
            and vezes in VEZES_POR_DIA
            and not isinstance(vezes, bool)
            and vezes == tarefa.vezes_por_dia
        )
        if isinstance(vezes, bool) or (vezes not in VEZES_GRAVAVEIS and not regravada):
            raise TarefaInvalidaError(FRASE_VEZES)
        tarefa.vezes_por_dia = vezes

    if nova or "dia_da_semana" in dados:
        dia = dados.get("dia_da_semana")
        if dia is not None and not _dia_valido(dia):
            raise TarefaInvalidaError(FRASE_DIA)
        tarefa.dia_da_semana = dia
    if (
        (nova or "vezes_por_dia" in dados or "dia_da_semana" in dados)
        and tarefa.dia_da_semana is not None
        and tarefa.vezes_por_dia != 1
    ):
        raise TarefaInvalidaError(FRASE_SEMANAL_1X)

    if dados.get("fim_de_semana") is not None:
        tarefa.fim_de_semana = bool(dados["fim_de_semana"])
    elif nova:
        tarefa.fim_de_semana = False

    if not nova and dados.get("ativo") is not None:
        tarefa.ativo = bool(dados["ativo"])

    # Cobrança: o tipo final e o usuário (só no tipo "usuario"). M-722: a Marketing fica sempre
    # "nenhuma" (acima). M-728: a Contas, só "nenhuma" ou "usuario".
    mexeu_cobranca = nova or "cobranca_tipo" in dados or "cobranca_usuario_id" in dados
    if mexeu_cobranca and (not sem_centro or como_contas):
        tipo = dados.get("cobranca_tipo", None if nova else tarefa.cobranca_tipo)
        if tipo not in TIPOS_COBRANCA:
            raise TarefaInvalidaError("Cobrança inválida.")
        if como_contas and tipo not in COBRANCAS_DA_CONTAS:
            raise TarefaInvalidaError(
                FRASE_COBRANCA_DA_CONTAS if contas_area else FRASE_COBRANCA_DA_AREA
            )
        if tipo == COBRANCA_USUARIO:
            usuario = dados.get("cobranca_usuario_id", None if nova else tarefa.cobranca_usuario_id)
            await _usuario_valido(session, usuario)
        else:
            usuario = None
        tarefa.cobranca_tipo = tipo
        tarefa.cobranca_usuario_id = usuario

    # Informativo (M-504): as mesmas regras da cobrança, com "do informativo". Tarefa nova sem
    # o campo (ou com null): "nenhum".
    if nova or "informativo_tipo" in dados or "informativo_usuario_id" in dados:
        if nova:
            tipo = dados.get("informativo_tipo") or INFORMATIVO_NENHUM
        else:
            tipo = dados.get("informativo_tipo", tarefa.informativo_tipo)
        if tipo not in TIPOS_INFORMATIVO:
            raise TarefaInvalidaError("Informativo inválido.")
        if sem_centro and tipo not in (INFORMATIVO_NENHUM, INFORMATIVO_USUARIO):
            # M-722: sem conta não há equipe da conta: Nenhum ou um usuário.
            raise TarefaInvalidaError(FRASE_INFORMATIVO_DA_AREA)
        if tipo == INFORMATIVO_USUARIO:
            usuario = dados.get(
                "informativo_usuario_id", None if nova else tarefa.informativo_usuario_id
            )
            await _usuario_valido(session, usuario, "do informativo")
        else:
            usuario = None
        tarefa.informativo_tipo = tipo
        tarefa.informativo_usuario_id = usuario

    # Plataformas e contas (M-722: a área sem centro não tem; ficaram vazias acima).
    if sem_centro:
        pass
    elif nova or "plataformas" in dados:
        tarefa.plataformas = _plataformas(dados.get("plataformas"), tarefa.plataformas)
    plataformas = set(tarefa.plataformas or ())
    if sem_centro:
        pass
    elif nova or "conta_ids" in dados:
        pedidas = list(dict.fromkeys(dados.get("conta_ids") or ()))
        if pedidas:
            centros = (
                centros_novos
                if centros_novos is not None
                else await centros_da_tarefa(session, tarefa)
            )
            validas = {c.id: c for c in await contas_dos_centros(session, centros)}
            for conta_id in pedidas:
                conta = validas.get(conta_id)
                if conta is None:
                    raise TarefaInvalidaError(
                        await _motivo_da_conta_fora(session, conta_id, centros)
                    )
                if conta.plataforma not in plataformas:
                    raise TarefaInvalidaError("Conta fora das plataformas escolhidas.")
        tarefa.conta_ids = pedidas
    elif ("plataformas" in dados or centros_novos is not None) and tarefa.conta_ids:
        # Tirar uma plataforma tira as contas dela na mesma gravação; tirar um centro (M-501),
        # as contas dele. A conta que nem existe mais sai junto.
        da_conta = {
            r.id: (getattr(r.platform, "value", r.platform), r.segment_id)
            for r in (
                await session.execute(
                    select(
                        PricingAccount.id, PricingAccount.platform, PricingAccount.segment_id
                    ).where(PricingAccount.id.in_(list(tarefa.conta_ids)))
                )
            ).all()
        }
        olhar_plataforma = "plataformas" in dados
        centros_ficam = set(centros_novos) if centros_novos is not None else None
        tarefa.conta_ids = [
            cid
            for cid in tarefa.conta_ids
            if cid in da_conta
            and (not olhar_plataforma or da_conta[cid][0] in plataformas)
            and (centros_ficam is None or da_conta[cid][1] in centros_ficam)
        ]

    if not nova and (tarefa.vezes_por_dia, tarefa.dia_da_semana) != frequencia_antes:
        _nao_disparar_para_tras(tarefa, agora or datetime.now(UTC))
    return centros_novos


def _recusar_o_que_a_area_nao_tem(dados: dict[str, Any], area: str = AREA_MARKETING) -> None:
    """M-722: a área sem centro (a Marketing) recusa centro, plataforma e conta (preenchidos) e a
    cobrança que não é "nenhuma" (vazios e "nenhuma" passam: a tela manda o corpo de sempre).

    M-728: a Contas recusa o centro da Vendas, a plataforma e a conta com a frase dela (o centro
    dela é o do cadastro); a cobrança dela é conferida em `aplicar` (Nenhuma ou um usuário).

    M-801: a Valuation e a Compras recusam centro, plataforma e conta com a frase da área sem
    centro; a cobrança delas é conferida em `aplicar`, como a da Contas."""
    if (
        dados.get("segment_id")
        or dados.get("segment_ids")
        or dados.get("plataformas")
        or dados.get("conta_ids")
    ):
        raise TarefaInvalidaError(
            FRASE_CONTAS_SEM_PLATAFORMA if area == AREA_CONTAS else FRASE_SEM_CENTRO_NA_AREA
        )
    if area in AREAS_COMO_CONTAS:
        return
    tipo = dados.get("cobranca_tipo")
    if (tipo is not None and tipo != COBRANCA_NENHUMA) or dados.get("cobranca_usuario_id"):
        raise TarefaInvalidaError(FRASE_SEM_COBRANCA_NA_AREA)


async def _aplicar_marcas_e_redes(
    session: AsyncSession, tarefa: PricingTarefa, dados: dict[str, Any], *, nova: bool
) -> None:
    """M-722: as marcas (pelo menos uma, cada uma de Cadastros › Marcas e ativa; a desativada só
    fica se já estava na tarefa; o repetido conta uma vez) e as redes sociais (pelo menos uma,
    dos códigos de `REDES_DA_MARKETING`, gravadas na ordem das colunas). Na edição, só o que
    veio."""
    if nova or "marca_ids" in dados:
        pedidas = list(dict.fromkeys(dados.get("marca_ids") or ()))
        if not pedidas:
            raise TarefaInvalidaError(FRASE_SEM_MARCA)
        ativas = {
            r.id: bool(r.ativo)
            for r in await session.execute(
                select(Marca.id, Marca.ativo).where(Marca.id.in_(pedidas))
            )
        }
        ja_tinha = set() if nova else set(tarefa.marca_ids or ())
        if len(ativas) != len(pedidas) or any(not ativas[m] and m not in ja_tinha for m in pedidas):
            raise TarefaInvalidaError(FRASE_MARCA_INVALIDA)
        tarefa.marca_ids = pedidas
    if nova or "redes" in dados:
        codigos = [c for c, _ in REDES_DA_MARKETING]
        pedidas_r = {str(r).strip().lower() for r in dados.get("redes") or ()}
        if not pedidas_r:
            raise TarefaInvalidaError(FRASE_SEM_REDE)
        if not pedidas_r <= set(codigos):
            raise TarefaInvalidaError(FRASE_REDE_INVALIDA)
        tarefa.redes = [c for c in codigos if c in pedidas_r]


def _fala_de_centro_ou_agente(dados: dict[str, Any]) -> bool:
    """M-728: o corpo pede centro do cadastro, agentes ou um tipo de agente diferente de "todos"
    (vazios, null e "todos" passam: é o padrão das outras áreas)."""
    tipo = dados.get("agente_tipo")
    return bool(
        dados.get("centro_custo_ids")
        or dados.get("agente_ids")
        or (tipo is not None and tipo != AGENTE_TODOS)
    )


_TRAVA_LEVE = {"read": True, "key_share": True}


async def _aplicar_centros_e_agentes(
    session: AsyncSession, tarefa: PricingTarefa, dados: dict[str, Any], *, nova: bool
) -> None:
    """M-728: os centros de custo do CADASTRO (opcionais, vários; cada um existe em
    `centros_custo`; o repetido conta uma vez; [] vale) e o Agente: o tipo (`TIPOS_AGENTE`; a
    tarefa nova sem ele fica "todos"; null na edição não mexe) e os agentes marcados (cada um
    existe em `financeiro_agentes` e, no tipo "fornecedor" ou "cliente", é desse papel; o repetido
    conta uma vez; [] = todos os do tipo). A edição que troca o tipo sem mandar os agentes tira os
    que não cabem no tipo novo. Na edição, só o que veio.

    Os centros e os agentes escolhidos ficam travados (FOR KEY SHARE) até o fim da gravação, como
    em Financeiro › Contas: a exclusão do cadastro ao mesmo tempo espera e depois vê a tarefa (409
    "em uso"), ou vem antes e aqui dá a recusa."""
    if nova:
        tarefa.centro_custo_ids = []
        tarefa.agente_tipo = AGENTE_TODOS
        tarefa.agente_ids = []
    if "centro_custo_ids" in dados:
        pedidos = list(dict.fromkeys(dados.get("centro_custo_ids") or ()))
        if pedidos:
            existem = set(
                (
                    await session.execute(
                        select(CentroCusto.id)
                        .where(CentroCusto.id.in_(pedidos))
                        .with_for_update(**_TRAVA_LEVE)
                    )
                ).scalars()
            )
            if len(existem) != len(pedidos):
                raise TarefaInvalidaError(FRASE_CENTRO_CUSTO_INVALIDO)
        tarefa.centro_custo_ids = pedidos

    tipo_antes = tarefa.agente_tipo or AGENTE_TODOS
    if dados.get("agente_tipo") is not None:
        if dados["agente_tipo"] not in TIPOS_AGENTE:
            raise TarefaInvalidaError(FRASE_AGENTE_TIPO_INVALIDO)
        tarefa.agente_tipo = dados["agente_tipo"]
    tipo = tarefa.agente_tipo or AGENTE_TODOS

    if "agente_ids" in dados:
        pedidos = list(dict.fromkeys(dados.get("agente_ids") or ()))
        if pedidos:
            papeis = {
                r.id: r.papel
                for r in await session.execute(
                    select(FinanceiroAgente.id, FinanceiroAgente.papel)
                    .where(FinanceiroAgente.id.in_(pedidos))
                    .with_for_update(**_TRAVA_LEVE)
                )
            }
            if len(papeis) != len(pedidos):
                raise TarefaInvalidaError(FRASE_AGENTE_INVALIDO)
            if tipo != AGENTE_TODOS and any(papeis[a] != tipo for a in pedidos):
                raise TarefaInvalidaError(FRASE_AGENTE_DE_OUTRO_TIPO[tipo])
        tarefa.agente_ids = pedidos
    elif tipo != tipo_antes and tipo != AGENTE_TODOS and tarefa.agente_ids:
        # Trocou o tipo sem mandar os agentes: ficam só os do papel novo (o que nem existe mais
        # sai junto).
        papeis = {
            r.id: r.papel
            for r in await session.execute(
                select(FinanceiroAgente.id, FinanceiroAgente.papel).where(
                    FinanceiroAgente.id.in_(list(tarefa.agente_ids))
                )
            )
        }
        tarefa.agente_ids = [a for a in tarefa.agente_ids if papeis.get(a) == tipo]


def rotulo_do_agente(tipo: str | None, ids: Iterable[UUID] | None, nomes: dict[UUID, str]) -> str:
    """M-728: o texto da coluna Agente (a tela, o Resumo e o disparo). Sem nenhum id gravado, o do
    tipo: "Todos", "Fornecedores" ou "Clientes". Com ids, os nomes dos que existem (A–Z, ", ") e
    "(agente excluído)" para cada um que saiu do cadastro — NUNCA o rótulo do tipo (excluir o único
    marcado não pode virar "Todos")."""
    lista = list(dict.fromkeys(ids or ()))
    if not lista:
        return ROTULO_DO_TIPO_DE_AGENTE.get(
            tipo or AGENTE_TODOS, ROTULO_DO_TIPO_DE_AGENTE[AGENTE_TODOS]
        )
    existem = sorted((nomes[a] for a in lista if a in nomes), key=str.casefold)
    sumiram = [AGENTE_EXCLUIDO for a in lista if a not in nomes]
    return ", ".join([*existem, *sumiram])


async def agentes_por_id(
    session: AsyncSession, ids: Iterable[UUID]
) -> dict[UUID, AgenteDaTarefaOut]:
    """M-728: agente → (nome e papel de hoje), de Cadastros › Financeiro. O excluído não volta."""
    lista = list(dict.fromkeys(ids))
    if not lista:
        return {}
    rows = await session.execute(
        select(FinanceiroAgente.id, FinanceiroAgente.nome, FinanceiroAgente.papel).where(
            FinanceiroAgente.id.in_(lista)
        )
    )
    return {r.id: AgenteDaTarefaOut(id=r.id, nome=r.nome or "", papel=r.papel) for r in rows}


def agentes_da_tarefa(
    tarefa: Any, agentes: dict[UUID, AgenteDaTarefaOut]
) -> list[AgenteDaTarefaOut]:
    """M-728: os agentes marcados na tarefa que ainda existem, A–Z pelo nome."""
    marcados = [agentes[a] for a in dict.fromkeys(tarefa.agente_ids or ()) if a in agentes]
    return sorted(marcados, key=lambda a: (a.nome.casefold(), str(a.id)))


async def centros_do_cadastro(session: AsyncSession) -> list[CentroDaTarefaOut]:
    """M-728: os centros de Cadastros › Centro de custo, na ordem do cadastro (Celular, Eletro,
    Mala e depois os novos por nome: `services/centros_custo.listar`)."""
    from app.services.centros_custo import listar  # tardio: o cadastro importa muito

    return [CentroDaTarefaOut(id=c.id, nome=c.nome or "") for c, _raiz in await listar(session)]


def centros_da_tarefa_contas(
    tarefa: Any, centros: Sequence[CentroDaTarefaOut]
) -> list[CentroDaTarefaOut]:
    """M-728: os centros do cadastro marcados na tarefa que ainda existem, na ordem do cadastro."""
    marcados = set(tarefa.centro_custo_ids or ())
    return [c for c in centros if c.id in marcados]


async def linhas_da_contas(session: AsyncSession, tarefa: Any) -> list[str]:
    """M-728: as linhas da mensagem da tarefa da Contas (cobrança e informativo): "Centro de custo:
    …" (só se houver um que ainda existe; os nomes na ordem do cadastro) e "Agente: …" (o texto da
    coluna, `rotulo_do_agente`)."""
    centros = (
        centros_da_tarefa_contas(tarefa, await centros_do_cadastro(session))
        if tarefa.centro_custo_ids
        else []
    )
    agentes = await agentes_por_id(session, tarefa.agente_ids or ())
    nomes = {a: x.nome for a, x in agentes.items()}
    agente = rotulo_do_agente(tarefa.agente_tipo, tarefa.agente_ids, nomes)
    return [
        *([f"Centro de custo: {', '.join(c.nome for c in centros)}"] if centros else []),
        f"Agente: {agente}",
    ]


async def marcas_por_id(session: AsyncSession, ids: Iterable[UUID]) -> dict[UUID, str]:
    """M-722: marca → o nome de hoje (Cadastros › Marcas). A apagada não volta."""
    lista = list(dict.fromkeys(ids))
    if not lista:
        return {}
    rows = await session.execute(select(Marca.id, Marca.nome).where(Marca.id.in_(lista)))
    return {r.id: r.nome or "" for r in rows}


def marcas_da_tarefa(tarefa: Any, nomes: dict[UUID, str]) -> list[MarcaDaTarefaOut]:
    """As marcas da tarefa que ainda existem, A–Z pelo nome."""
    marcas = [
        MarcaDaTarefaOut(id=m, nome=nomes[m])
        for m in dict.fromkeys(tarefa.marca_ids or ())
        if m in nomes
    ]
    return sorted(marcas, key=lambda m: (m.nome.casefold(), str(m.id)))


def redes_da_tarefa(tarefa: Any) -> list[str]:
    """As redes da tarefa que existem, na ordem das colunas."""
    tem = set(tarefa.redes or ())
    return [c for c, _ in REDES_DA_MARKETING if c in tem]


def nome_da_rede(codigo: str) -> str:
    return dict(REDES_DA_MARKETING).get(codigo, codigo)


def _nao_disparar_para_tras(tarefa: PricingTarefa, agora: datetime) -> None:
    """A frequência mudou (M-345 item 7): o último horário já vencido da nova conta como
    disparado, para nada sair para trás; `ultimo_disparo_em` nunca recua."""
    # tardio: o disparo importa este módulo
    from app.services.precos_tarefas_disparo import ultimo_horario_da_frequencia

    vencido = ultimo_horario_da_frequencia(tarefa.vezes_por_dia, tarefa.dia_da_semana, agora)
    atual = tarefa.ultimo_disparo_em
    tarefa.ultimo_disparo_em = vencido if atual is None or vencido > atual else atual


# ------------------------------------------------------------------ o que a tela recebe


async def tarefas_out(session: AsyncSession, tarefas: Sequence[PricingTarefa]) -> list[TarefaOut]:
    """As tarefas como a tela recebe (TarefaOut), ordenadas pelo rótulo das plataformas e
    depois pela tarefa, A–Z. Contas: só as que ainda valem (`contas_da_tarefa`), por
    plataforma e nome, com a equipe da coluna Equipe da aba Contas. M-501: `segment_ids` =
    os centros da tarefa (A–Z pelo nome) e as contas são as de todos eles; o `segment_id` é o
    gravado na tarefa (a tela de antes). Uma leitura de contas para todas as tarefas."""
    await ler_plataformas_da_vendas(session)  # M-769: os nomes do cadastro, lidos uma vez
    centros = await centros_das_tarefas(session, tarefas)
    todas_as_contas = await contas_dos_centros(
        session, {s for lista in centros.values() for s in lista}
    )
    ids_pessoas = {
        uid
        for t in tarefas
        for uid in (t.criado_por, t.cobranca_usuario_id, t.informativo_usuario_id)
        if uid is not None
    }
    pessoas: dict[UUID, User] = {}
    if ids_pessoas:
        pessoas = {
            u.id: u
            for u in (
                await session.execute(select(User).where(User.id.in_(list(ids_pessoas))))
            ).scalars()
        }
    # M-722: os nomes das marcas da Marketing (uma leitura para todas).
    nomes_marcas = await marcas_por_id(session, {m for t in tarefas for m in t.marca_ids or ()})
    # M-728: os centros do cadastro e os agentes da Contas (uma leitura de cada, só se alguma
    # tarefa os marca).
    centros_cadastro = (
        await centros_do_cadastro(session) if any(t.centro_custo_ids for t in tarefas) else []
    )
    agentes = await agentes_por_id(session, {a for t in tarefas for a in t.agente_ids or ()})
    saida: list[TarefaOut] = []
    for t in tarefas:
        cobrado = pessoas.get(t.cobranca_usuario_id) if t.cobranca_usuario_id else None
        informado = pessoas.get(t.informativo_usuario_id) if t.informativo_usuario_id else None
        plataformas = sorted(t.plataformas or (), key=lambda v: rotulo_plataforma(v).lower())
        # M-722: a tarefa sem centro (Marketing) vem com a lista vazia.
        seus = centros.get(t.id) or ([t.segment_id] if t.segment_id is not None else [])
        deles = set(seus)
        dos_centros = [c for c in todas_as_contas if c.segment_id in deles]
        saida.append(
            TarefaOut(
                id=t.id,
                segment_id=t.segment_id,
                segment_ids=seus,
                plataformas=plataformas,
                contas=[c.out() for c in contas_da_tarefa(t, dos_centros)],
                tarefa=t.tarefa,
                vezes_por_dia=t.vezes_por_dia,
                fim_de_semana=t.fim_de_semana,
                dia_da_semana=t.dia_da_semana,
                cobranca_tipo=t.cobranca_tipo,
                cobranca_usuario=(
                    UsuarioDaCobrancaOut(id=cobrado.id, nome=nome_do_usuario(cobrado) or "")
                    if cobrado is not None
                    else None
                ),
                informativo_tipo=t.informativo_tipo or INFORMATIVO_NENHUM,
                informativo_usuario_id=t.informativo_usuario_id,
                informativo_usuario=(
                    UsuarioDaCobrancaOut(id=informado.id, nome=nome_do_usuario(informado) or "")
                    if informado is not None
                    else None
                ),
                ativo=t.ativo,
                criado_em=t.criado_em,
                criado_por_nome=nome_do_usuario(pessoas.get(t.criado_por))
                if t.criado_por
                else None,
                ultimo_disparo_em=t.ultimo_disparo_em,
                area=t.area or AREA_VENDAS,
                marcas=marcas_da_tarefa(t, nomes_marcas),
                redes=redes_da_tarefa(t),
                centro_custo_ids=list(t.centro_custo_ids or ()),
                centros_custo=centros_da_tarefa_contas(t, centros_cadastro),
                agente_tipo=t.agente_tipo or AGENTE_TODOS,
                agente_ids=list(t.agente_ids or ()),
                agentes=agentes_da_tarefa(t, agentes),
            )
        )
    saida.sort(
        key=lambda o: (
            ", ".join(rotulo_plataforma(p) for p in o.plataformas).lower(),
            o.tarefa.lower(),
        )
    )
    return saida


async def opcoes_sem_centro(
    session: AsyncSession, area: str, *, com_usuarios: bool = True
) -> TarefasOpcoesOut:
    """M-722: as opções da área sem centro (a Marketing): sem plataformas, contas e equipes; as
    marcas ATIVAS de Cadastros › Marcas (A–Z; quem vê a Marketing não lê /api/marcas) e as redes
    sociais (na ordem das colunas); os usuários com Threema só para o administrador (o menu do
    Informativo é dele).

    M-728 (a Contas): sem marcas e redes; os centros de Cadastros › Centro de custo (na ordem do
    cadastro) e os agentes de Cadastros › Financeiro › Fornecedor e Cliente (A–Z pelo nome)."""
    marcas: list[MarcaDaTarefaOut] = []
    redes: list[PlataformaOpcao] = []
    centros: list[CentroDaTarefaOut] = []
    agentes: list[AgenteDaTarefaOut] = []
    if area == AREA_CONTAS:
        centros = await centros_do_cadastro(session)
        agentes = [
            AgenteDaTarefaOut(id=r.id, nome=r.nome or "", papel=r.papel)
            for r in await session.execute(
                select(FinanceiroAgente.id, FinanceiroAgente.nome, FinanceiroAgente.papel).order_by(
                    func.lower(FinanceiroAgente.nome), FinanceiroAgente.papel, FinanceiroAgente.id
                )
            )
        ]
    if area == AREA_MARKETING:
        rows = await session.execute(
            select(Marca.id, Marca.nome).where(Marca.ativo.is_(True)).order_by(Marca.nome)
        )
        marcas = sorted(
            (MarcaDaTarefaOut(id=r.id, nome=r.nome or "") for r in rows),
            key=lambda m: (m.nome.casefold(), str(m.id)),
        )
        redes = [PlataformaOpcao(valor=c, rotulo=n) for c, n in REDES_DA_MARKETING]
    usuarios = await usuarios_com_threema(session) if com_usuarios else []
    return TarefasOpcoesOut(
        plataformas=[],
        contas=[],
        usuarios=[UsuarioDaCobrancaOut(id=u.id, nome=nome_do_usuario(u) or "") for u in usuarios],
        equipes=[],
        marcas=marcas,
        redes=redes,
        centros_custo=centros,
        agentes=agentes,
    )


async def marcas_e_redes_das_linhas(
    session: AsyncSession, linhas: Sequence[PricingTarefaResumo]
) -> dict[UUID, tuple[list[str], list[str]]]:
    """M-722: tarefa → (os nomes das marcas, os códigos das redes) de hoje, para as linhas do
    Resumo da Marketing (a linha não guarda; a tarefa apagada fica sem)."""
    ids = list({linha.tarefa_id for linha in linhas if linha.tarefa_id is not None})
    if not ids:
        return {}
    tarefas = (
        (await session.execute(select(PricingTarefa).where(PricingTarefa.id.in_(ids))))
        .scalars()
        .all()
    )
    nomes = await marcas_por_id(session, {m for t in tarefas for m in t.marca_ids or ()})
    return {
        t.id: ([m.nome for m in marcas_da_tarefa(t, nomes)], redes_da_tarefa(t)) for t in tarefas
    }


async def centro_e_agente_das_linhas(
    session: AsyncSession, linhas: Sequence[PricingTarefaResumo]
) -> dict[UUID, tuple[str | None, str]]:
    """M-728: tarefa → (os centros do cadastro, ", ", ou None; o texto do Agente) de hoje, para as
    linhas do Resumo da Contas (a linha não guarda; a tarefa apagada fica sem)."""
    ids = list({linha.tarefa_id for linha in linhas if linha.tarefa_id is not None})
    if not ids:
        return {}
    tarefas = (
        (await session.execute(select(PricingTarefa).where(PricingTarefa.id.in_(ids))))
        .scalars()
        .all()
    )
    centros = await centros_do_cadastro(session) if any(t.centro_custo_ids for t in tarefas) else []
    agentes = await agentes_por_id(session, {a for t in tarefas for a in t.agente_ids or ()})
    nomes = {a: x.nome for a, x in agentes.items()}
    out: dict[UUID, tuple[str | None, str]] = {}
    for t in tarefas:
        seus = ", ".join(c.nome for c in centros_da_tarefa_contas(t, centros))
        out[t.id] = (seus or None, rotulo_do_agente(t.agente_tipo, t.agente_ids, nomes))
    return out


async def opcoes(
    session: AsyncSession, centros: UUID | Sequence[UUID], *, com_usuarios: bool = True
) -> TarefasOpcoesOut:
    """O que os menus da tela oferecem: as plataformas que têm conta no departamento (A–Z
    pelo rótulo), as contas (`contas_do_departamento`), os usuários com Threema (A–Z) e
    quem recebe por equipe (`equipes_da_cobranca`). As plataformas e as contas também dão
    o "Todas (N)" das células a quem só vê; `com_usuarios=False` (quem não é administrador,
    que não abre o menu Cobrança) vem sem usuários e sem equipes. M-501: com mais de um
    centro, a união das contas deles (`contas_dos_centros`), cada uma com o seu centro."""
    lista = [centros] if isinstance(centros, UUID) else list(centros)
    await ler_plataformas_da_vendas(session)  # M-769: os nomes do cadastro, lidos uma vez
    await equipes_do_cadastro(session)  # M-932: e os das equipes (o rodapé da Cobrança)
    contas = await contas_dos_centros(session, lista)
    plataformas = sorted({c.plataforma for c in contas}, key=lambda v: rotulo_plataforma(v).lower())
    usuarios = await usuarios_com_threema(session) if com_usuarios else []
    return TarefasOpcoesOut(
        plataformas=[PlataformaOpcao(valor=p, rotulo=rotulo_plataforma(p)) for p in plataformas],
        contas=[c.out() for c in contas],
        usuarios=[UsuarioDaCobrancaOut(id=u.id, nome=nome_do_usuario(u) or "") for u in usuarios],
        equipes=equipes_da_cobranca(usuarios),
    )


# ------------------------------------------------------------------ Resumo (M-221)


async def equipes_que_ve(session: AsyncSession, user: User) -> set[int] | None:
    """As equipes (1/2/3) das linhas do Resumo que `user` vê; None = todas. A régua da aba
    Contas (`routers/pricing._escopo_precos`): administrador, quem tem
    `tabela_precos_todas_contas` e quem não tem equipe veem tudo; quem tem equipe vê só as
    linhas cuja equipe GRAVADA no disparo é uma das suas (`users.sales_teams`). Linha sem
    equipe: só quem vê tudo."""
    from app.routers.pricing import _escopo_precos  # tardio, ver acima

    if user.role == UserRole.ADMIN:
        return None
    if (await _escopo_precos(session, user)).unrestricted:
        return None
    await equipes_do_cadastro(session)  # M-917: os nomes e os números de agora
    return _equipes_do_usuario(user)


def _equipes_do_usuario(user: User) -> set[int]:
    """`users.sales_teams` (101/102/103) → os números das equipes (1/2/3)."""
    return {
        numero_da_equipe_da_conta(int(t))
        for t in (user.sales_teams or [])
        if str(t).lstrip("-").isdigit()
    }


async def da_equipe_que_veem(
    session: AsyncSession, equipes: Iterable[int], *, ve: Callable[[User], bool] | None = None
) -> list[User]:
    """Quem, sem ser administrador, recebe o aviso "Escreva a melhoria" de uma linha das
    `equipes` (1/2/3) — "a equipe da conta" da M-221 item 4: ativo, com o ver da Tabela de
    Preços (sem ele a rota do Resumo recusa e a linha não abre) e com uma das equipes da
    linha em `users.sales_teams` (a cerca do Resumo, `equipes_que_ve`: quem recebe sempre vê
    a linha). Quem não tem equipe vê o Resumo inteiro, mas não é da equipe da conta: não
    recebe. Linha sem equipe: ninguém daqui (só os administradores). A–Z pelo nome.

    M-718: `ve` = quem abre o Resumo da área da linha (`gerentes.ve_o_resumo_da_linha`); sem ele,
    a Vendas de antes (o ver da Tabela de Preços)."""
    alvo = set(equipes)
    if not alvo:
        return []
    rows = (
        await session.execute(
            select(User).where(
                User.role != UserRole.ADMIN,
                User.status == UserStatus.ACTIVE,
                User.disabled_at.is_(None),
                User.open_id.notlike("system:%"),
                User.sales_teams.is_not(None),
            )
        )
    ).scalars()
    saida = []
    for u in rows:
        if ve is None:
            ver = (u.permissions or {}).get("tabela_precos") or {}
            pode = isinstance(ver, dict) and bool(ver.get("view"))
        else:
            pode = bool(ve(u))
        if pode and _equipes_do_usuario(u) & alvo:
            saida.append(u)
    return sorted(saida, key=lambda u: (nome_do_usuario(u) or "").lower())


async def administradores_que_veem(session: AsyncSession, ve: Callable[[User], bool]) -> list[User]:
    """M-718: os administradores ativos que abrem a tela da área (`ve`): o aviso "Escreva a
    melhoria" de uma área de tela restrita (o Estoque, do ERP) vai a cada um deles, e não ao sino
    de todos os administradores (o de fora do ERP levaria 403 no link). A–Z pelo nome."""
    rows = (
        await session.execute(
            select(User).where(
                User.role == UserRole.ADMIN,
                User.status == UserStatus.ACTIVE,
                User.disabled_at.is_(None),
                User.open_id.notlike("system:%"),
            )
        )
    ).scalars()
    return sorted((u for u in rows if ve(u)), key=lambda u: (nome_do_usuario(u) or "").lower())


def clausula_resumo_visivel(equipes: set[int] | None) -> ColumnElement[bool]:
    """O WHERE das linhas do Resumo que a pessoa vê (`equipes_que_ve`)."""
    if equipes is None:
        return true()
    if not equipes:
        return PricingTarefaResumo.id.is_(None)  # ninguém: nenhuma linha
    return PricingTarefaResumo.equipes.overlap(sorted(equipes))


def dia_de_brasilia(d: date) -> datetime:
    """Meia-noite de Brasília do dia `d` (aware)."""
    return datetime.combine(d, time.min, tzinfo=SP_TZ)


def clausula_periodo(de: date | None, ate: date | None) -> ColumnElement[bool]:
    """De … até (dias de Brasília, os dois inclusive). Sem nenhum, tudo."""
    conds: list[ColumnElement[bool]] = []
    if de is not None:
        conds.append(PricingTarefaResumo.executada_em >= dia_de_brasilia(de))
    if ate is not None:
        conds.append(PricingTarefaResumo.executada_em < dia_de_brasilia(ate + timedelta(days=1)))
    if not conds:
        return true()
    out = conds[0]
    for c in conds[1:]:
        out = out & c
    return out


def ordem_do_resumo() -> list:
    """Mais novas primeiro; no mesmo disparo (lote), plataforma e conta A–Z. As plataformas
    ficam A–Z pelo valor, que dá a mesma ordem do rótulo (mercadolivre/ML entre Magalu e
    Netshoes)."""
    return [
        PricingTarefaResumo.executada_em.desc(),
        PricingTarefaResumo.lote_id,
        PricingTarefaResumo.plataforma,
        func.lower(PricingTarefaResumo.conta),
        PricingTarefaResumo.id,
    ]


def resumo_out(linha: PricingTarefaResumo) -> ResumoOut:
    """A linha para a tela. O Nome das equipes é o da última leitura do cadastro: quem chama lê
    antes (`equipes_do_cadastro`, M-928); o gravado na linha são só os números."""
    return ResumoOut(
        id=linha.id,
        lote_id=linha.lote_id,
        tarefa_id=linha.tarefa_id,
        conta_id=linha.conta_id,
        plataforma=linha.plataforma,
        conta=linha.conta,
        equipe=rotulo_equipes(linha.equipes),
        equipes=[
            EquipeDoResumoOut(numero=n, nome=nome_da_equipe_do_numero(n))
            for n in sorted(set(linha.equipes or ()))
        ],
        tarefa=linha.tarefa,
        executada_em=linha.executada_em,
        modo=linha.modo,
        resumo=linha.resumo,
        erro=linha.erro,
        erro_detalhe=linha.erro_detalhe,
        melhoria=linha.melhoria,
        melhoria_por_nome=linha.melhoria_por_nome,
        melhoria_em=linha.melhoria_em,
        melhoria_equipe=linha.melhoria_equipe,
        melhoria_equipe_por_nome=linha.melhoria_equipe_por_nome,
        melhoria_equipe_em=linha.melhoria_equipe_em,
        area=linha.area or AREA_VENDAS,
    )


def linha_do_resumo(
    *,
    lote_id: UUID,
    tarefa: PricingTarefa,
    conta: ContaDaTarefa,
    executada_em: datetime,
    resumo: str | None,
    erro: bool,
    erro_detalhe: str | None = None,
    modo: str | None = None,
) -> PricingTarefaResumo:
    """A linha do Resumo de UMA conta num disparo, com a foto da hora (centro de custo,
    plataforma, nome da conta, texto da tarefa e equipes 1/2/3). `executada_em` é o
    horário do disparo, o MESMO para todas as contas do lote (a ordem da tela depende
    disso). `modo` = o tipo de cobrança da tarefa, se não vier. Não grava: quem chama
    faz `session.add` e o commit.

    M-501 (05/12/2026): o centro gravado é o da CONTA (`pricing_accounts.segment_id`), não o
    da tarefa — a tarefa com Celular e Eletro põe cada linha no Resumo do centro da conta. Só
    a conta montada à mão, sem centro, fica com o da tarefa."""
    return PricingTarefaResumo(
        lote_id=lote_id,
        tarefa_id=tarefa.id,
        conta_id=conta.id,
        segment_id=conta.segment_id if conta.segment_id is not None else tarefa.segment_id,
        plataforma=conta.plataforma,
        conta=conta.nome,
        tarefa=tarefa.tarefa,
        equipes=list(conta.equipes),
        executada_em=executada_em,
        modo=modo or tarefa.cobranca_tipo,
        resumo=resumo,
        erro=erro,
        erro_detalhe=erro_detalhe,
        # M-718: a área da tarefa (a `TarefaDoDisparo` de antes da 0604 não tem: Vendas).
        area=getattr(tarefa, "area", None) or AREA_VENDAS,
    )


def chave_aviso_melhoria(resumo_id: UUID) -> str:
    """A `dedupe_key` do aviso "Escreva a melhoria" de uma linha do Resumo (uma vez por
    erro): a mesma no aviso dos administradores e no de cada pessoa da equipe (o índice
    único é por pessoa e chave)."""
    return f"{PREFIXO_AVISO_MELHORIA}{resumo_id}"


async def tirar_aviso_da_melhoria(session: AsyncSession, resumo_id: UUID) -> int:
    """Tira do sino o aviso "Escreva a melhoria" da linha (a melhoria foi escrita), o dos
    administradores e o de cada pessoa: apaga os alertas (as leituras vão junto, CASCADE).
    Não faz commit. Devolve quantos saíram."""
    res = await session.execute(
        delete(Alert).where(
            Alert.type == AlertType.TABELA_PRECOS_MELHORIA,
            Alert.dedupe_key == chave_aviso_melhoria(resumo_id),
        )
    )
    return res.rowcount or 0


async def apagar_resumo_antigo(
    session: AsyncSession, *, agora: datetime | None = None, dias: int = DIAS_DO_RESUMO
) -> int:
    """Apaga as linhas do Resumo com mais de `dias` (180) e os avisos "Escreva a melhoria"
    da mesma idade que ainda estiverem no sino (o aviso nasce no disparo da linha; a
    limpeza dos 60 dias do `alerts_cleanup` não o leva: ele só sai do sino quando a
    melhoria é escrita ou aqui). Não faz commit. Devolve quantas linhas saíram. Para o
    worker."""
    limite = (agora or datetime.now(UTC)) - timedelta(days=dias)
    await session.execute(
        delete(Alert).where(
            Alert.type == AlertType.TABELA_PRECOS_MELHORIA, Alert.created_at < limite
        )
    )
    res = await session.execute(
        delete(PricingTarefaResumo).where(PricingTarefaResumo.executada_em < limite)
    )
    return res.rowcount or 0
