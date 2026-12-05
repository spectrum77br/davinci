"""Tabela de Preços › Tarefas e Resumo (M-218/M-221, 01/12/2026): as regras que as rotas
(`routers/pricing_tarefas.py`) e o disparo do worker dividem.

- Contas de uma tarefa: as do departamento, de uma das plataformas escolhidas, que ainda
  existem e não estão arquivadas, como a aba Contas as mostra (sem a coluna de catálogo e
  com o par Clássico/Premium do ML numa conta só, a do Clássico). A conta arquivada ou
  excluída depois de escolhida fica de fora (`contas_da_tarefa`), em silêncio.
- Equipe da conta: a MESMA régua da coluna Equipe da aba Contas
  (`routers/pricing._equipes_das_contas`, reaproveitada por import tardio como em
  services/pricing/conferencia.py), escrita como o número da equipe: 1/2/3 (a equipe de
  vendas 101/102/103) — o mesmo número do `users.commercial_team` e do rótulo "1 / 2".
- Validação de criar e editar (M-218 item 3): `aplicar`, que levanta `TarefaInvalidaError` com
  a frase curta que a rota devolve em 422.
- Resumo: quem vê cada linha (`equipes_que_ve`: a equipe GRAVADA na linha contra
  `users.sales_teams`, como a aba Contas), o aviso do sino da linha (`chave_aviso_melhoria`,
  `da_equipe_que_veem`, `tirar_aviso_da_melhoria`), a linha nova do disparo
  (`linha_do_resumo`) e a limpeza dos 180 dias (`apagar_resumo_antigo`).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, select, true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.deps.team_scope import numero_da_equipe
from app.models import (
    Alert,
    AlertType,
    PricingAccount,
    PricingPlatform,
    PricingTarefa,
    PricingTarefaResumo,
    Segment,
    User,
    UserRole,
    UserStatus,
)
from app.models.pricing import CANAL_KIT
from app.models.pricing_tarefa import (
    COBRANCA_USUARIO,
    TIPOS_COBRANCA,
    VEZES_GRAVAVEIS,
    VEZES_POR_DIA,
)
from app.schemas.pricing_tarefas import (
    ContaDaTarefaOut,
    EquipeDaCobranca,
    PlataformaOpcao,
    ResumoOut,
    TarefaOut,
    TarefasOpcoesOut,
    UsuarioDaCobrancaOut,
)
from app.services.threema import threema_id_valido

# Os dias do Resumo e do disparo são os de Brasília.
SP_TZ = ZoneInfo("America/Sao_Paulo")

# O rótulo de cada plataforma, o mesmo da Tabela de Preços (pages/pricing/[tab].vue, PLATFORMS).
ROTULO_PLATAFORMA: dict[str, str] = {
    PricingPlatform.ALIEXPRESS.value: "AliExpress",
    PricingPlatform.AMAZON.value: "Amazon",
    PricingPlatform.CARREFOUR.value: "Carrefour",
    PricingPlatform.MAGALU.value: "Magalu",
    PricingPlatform.ML.value: "ML",
    PricingPlatform.NETSHOES.value: "Netshoes",
    PricingPlatform.SHEIN.value: "Shein",
    PricingPlatform.SHOPEE.value: "Shopee",
    PricingPlatform.TEMU.value: "Temu",
    PricingPlatform.TIKTOK.value: "TikTok",
}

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


class TarefaInvalidaError(ValueError):
    """Pedido de criar/editar fora das regras da M-218 (a rota devolve 422 com a frase)."""

    def __init__(self, mensagem: str) -> None:
        super().__init__(mensagem)
        self.mensagem = mensagem


# ------------------------------------------------------------------ rótulos e equipes


def rotulo_plataforma(valor: object) -> str:
    """'mercadolivre' → 'ML'; valor fora da lista volta como veio."""
    v = getattr(valor, "value", valor)
    return ROTULO_PLATAFORMA.get(str(v), str(v))


def numero_da_equipe_da_conta(sales_team: int) -> int:
    """A equipe de vendas da loja (101/102/103) → o número que a coluna Equipe mostra (1/2/3).
    Código fora das três fica como está (a coluna também o mostra assim: "Equipe N" → "N")."""
    numero = numero_da_equipe(sales_team)
    return numero if numero is not None else sales_team


def rotulo_equipes(numeros: Iterable[int] | None) -> str | None:
    """[1] → "1"; [1, 2] → "1 / 2"; vazio → None (a tela escreve "—")."""
    lista = sorted(set(numeros or ()))
    return " / ".join(str(n) for n in lista) or None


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
    """Uma conta que a tarefa alcança, com as equipes de AGORA (1/2/3; vazia = sem equipe)."""

    id: UUID
    nome: str
    plataforma: str
    equipes: tuple[int, ...] = ()

    @property
    def equipe(self) -> str | None:
        return rotulo_equipes(self.equipes)

    def out(self) -> ContaDaTarefaOut:
        return ContaDaTarefaOut(
            id=self.id, nome=self.nome, plataforma=self.plataforma, equipe=self.equipe
        )


def _chave_conta(c: ContaDaTarefa) -> tuple[str, str]:
    return (rotulo_plataforma(c.plataforma).lower(), c.nome.lower())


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
    from app.routers.pricing import _exclude_archived_accounts  # tardio, ver acima

    stmt = select(PricingAccount).where(
        PricingAccount.segment_id == segment_id, PricingAccount.canal == CANAL_KIT
    )
    linhas = _sem_a_metade_premium(
        (await session.execute(_exclude_archived_accounts(stmt))).scalars().all()
    )
    equipes = await equipes_das_contas(session, linhas)
    contas = [
        ContaDaTarefa(
            id=c.id,
            nome=c.name,
            plataforma=getattr(c.platform, "value", c.platform),
            equipes=equipes.get(c.id, ()),
        )
        for c in linhas
    ]
    return sorted(contas, key=_chave_conta)


def contas_da_tarefa(
    tarefa: PricingTarefa, do_departamento: Sequence[ContaDaTarefa]
) -> list[ContaDaTarefa]:
    """As contas da tarefa que ainda valem: escolhidas, entre as do departamento da tarefa
    (`contas_do_departamento(session, tarefa.segment_id)`) e de uma das plataformas dela.
    A arquivada, a excluída e a que mudou de plataforma ou de departamento ficam de fora.
    É esta lista que a tela mostra e que o disparo cobra."""
    ids = set(tarefa.conta_ids or ())
    plataformas = set(tarefa.plataformas or ())
    return [c for c in do_departamento if c.id in ids and c.plataforma in plataformas]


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
    return u.name or u.email


async def usuarios_com_threema(session: AsyncSession) -> list[User]:
    """Os usuários que a Cobrança oferece e que recebem (ativos, com Threema válido), A–Z
    pelo nome."""
    rows = (await session.execute(select(User).where(com_threema()))).scalars().all()
    return sorted(
        (u for u in rows if threema_valido(u)), key=lambda u: (nome_do_usuario(u) or "").lower()
    )


def usuarios_por_equipe(usuarios: Sequence[User]) -> dict[int, list[User]]:
    """Quem recebe a parte de cada equipe no tipo "equipe" (M-220): os usuários com Threema
    (`usuarios_com_threema`) por `users.commercial_team` (1/2/3, o mesmo número da Equipe da
    conta), em ordem numérica e, dentro da equipe, A–Z. Usuário sem equipe não recebe."""
    por_equipe: dict[int, list[User]] = {}
    for u in usuarios:
        if u.commercial_team is not None:
            por_equipe.setdefault(u.commercial_team, []).append(u)
    return {
        n: sorted(lista, key=lambda u: (nome_do_usuario(u) or "").lower())
        for n, lista in sorted(por_equipe.items())
    }


def equipes_da_cobranca(usuarios: Sequence[User]) -> list[EquipeDaCobranca]:
    """O rodapé do menu Cobrança: os nomes de `usuarios_por_equipe`."""
    return [
        EquipeDaCobranca(equipe=n, nomes=[nome_do_usuario(u) or "" for u in lista])
        for n, lista in usuarios_por_equipe(usuarios).items()
    ]


# ------------------------------------------------------------------ validação (M-218 item 3)


def _plataformas(valores: Iterable[Any] | None) -> list[str]:
    validas = {p.value for p in PricingPlatform}
    saida: set[str] = set()
    for v in valores or ():
        valor = str(getattr(v, "value", v)).strip().lower()
        if valor not in validas:
            raise TarefaInvalidaError("Plataforma inválida.")
        saida.add(valor)
    return sorted(saida, key=lambda v: rotulo_plataforma(v).lower())


async def _departamento_valido(session: AsyncSession, segment_id: UUID) -> None:
    raiz = (
        await session.execute(
            select(Segment.id).where(Segment.id == segment_id, Segment.parent_id.is_(None))
        )
    ).scalar_one_or_none()
    if raiz is None:
        raise TarefaInvalidaError("Centro de custo inválido.")


async def _usuario_valido(session: AsyncSession, user_id: UUID | None) -> None:
    if user_id is None:
        raise TarefaInvalidaError("Escolha o usuário da cobrança.")
    u = (
        await session.execute(select(User).where(User.id == user_id, com_threema()))
    ).scalar_one_or_none()
    if u is None or not threema_valido(u):
        raise TarefaInvalidaError("O usuário da cobrança precisa estar ativo e com Threema.")


async def _motivo_da_conta_fora(session: AsyncSession, conta_id: UUID, segment_id: UUID) -> str:
    """Por que a conta não está entre as que a tarefa pode escolher."""
    from app.routers.pricing import _exclude_archived_accounts  # tardio, ver acima

    conta = await session.get(PricingAccount, conta_id)
    if conta is None or conta.canal != CANAL_KIT:
        return "Conta não encontrada."
    if conta.segment_id != segment_id:
        return "Conta de outro centro de custo."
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
) -> None:
    """Confere `dados` (os campos enviados no corpo) e grava em `tarefa`; nada é gravado
    no banco aqui (o commit é da rota, que na edição trava a linha antes). Levanta
    `TarefaInvalidaError` na primeira regra quebrada.

    Regras (M-218 item 3 e M-345): tarefa não vazia; vezes por dia enviada só 1, 2, 3, 4, 6 ou
    8 (`VEZES_GRAVAVEIS`; o 12x/24x já gravado passa só regravando o mesmo valor, e a edição
    que não manda as vezes não esbarra nele); dia da semana null ou 0 a 6 (inteiro) e, na
    tarefa como fica, preenchido só com 1 vez por dia; cobrança só "plataforma", "equipe" ou
    "usuario"; no "usuario", o usuário ativo e com Threema; cada conta das plataformas
    escolhidas, do departamento da tarefa e não arquivada. Tirar uma plataforma (sem mandar
    as contas) tira as contas dela. Na edição só se confere o que veio: mudar o texto não
    esbarra no usuário que perdeu o Threema. Nova tarefa: tudo é conferido e `segment_id` tem
    de ser um departamento (raiz).

    Trocar a frequência na edição (vezes ou dia: diária ↔ semanal, outro dia, outras vezes)
    nunca dispara para trás (M-345 item 7): `ultimo_disparo_em` passa ao maior entre o atual
    e o último horário já vencido da frequência nova (sem olhar o fim de semana; nunca
    recua), e vale o próximo horário. Regravar a mesma frequência não mexe."""
    frequencia_antes = (tarefa.vezes_por_dia, tarefa.dia_da_semana)
    if nova:
        await _departamento_valido(session, tarefa.segment_id)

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

    # Cobrança: o tipo final e o usuário (só no tipo "usuario").
    mexeu_cobranca = nova or "cobranca_tipo" in dados or "cobranca_usuario_id" in dados
    if mexeu_cobranca:
        tipo = dados.get("cobranca_tipo", None if nova else tarefa.cobranca_tipo)
        if tipo not in TIPOS_COBRANCA:
            raise TarefaInvalidaError("Cobrança inválida.")
        if tipo == COBRANCA_USUARIO:
            usuario = dados.get("cobranca_usuario_id", None if nova else tarefa.cobranca_usuario_id)
            await _usuario_valido(session, usuario)
        else:
            usuario = None
        tarefa.cobranca_tipo = tipo
        tarefa.cobranca_usuario_id = usuario

    # Plataformas e contas.
    if nova or "plataformas" in dados:
        tarefa.plataformas = _plataformas(dados.get("plataformas"))
    plataformas = set(tarefa.plataformas or ())
    if nova or "conta_ids" in dados:
        pedidas = list(dict.fromkeys(dados.get("conta_ids") or ()))
        if pedidas:
            validas = {c.id: c for c in await contas_do_departamento(session, tarefa.segment_id)}
            for conta_id in pedidas:
                conta = validas.get(conta_id)
                if conta is None:
                    raise TarefaInvalidaError(
                        await _motivo_da_conta_fora(session, conta_id, tarefa.segment_id)
                    )
                if conta.plataforma not in plataformas:
                    raise TarefaInvalidaError("Conta fora das plataformas escolhidas.")
        tarefa.conta_ids = pedidas
    elif "plataformas" in dados and tarefa.conta_ids:
        # Tirar uma plataforma tira as contas dela na mesma gravação (e a conta que nem
        # existe mais sai junto).
        plataforma_de = dict(
            (
                await session.execute(
                    select(PricingAccount.id, PricingAccount.platform).where(
                        PricingAccount.id.in_(list(tarefa.conta_ids))
                    )
                )
            ).all()
        )
        tarefa.conta_ids = [
            cid
            for cid in tarefa.conta_ids
            if cid in plataforma_de
            and getattr(plataforma_de[cid], "value", plataforma_de[cid]) in plataformas
        ]

    if not nova and (tarefa.vezes_por_dia, tarefa.dia_da_semana) != frequencia_antes:
        _nao_disparar_para_tras(tarefa, agora or datetime.now(UTC))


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
    plataforma e nome, com a equipe da coluna Equipe da aba Contas."""
    por_departamento: dict[UUID, list[ContaDaTarefa]] = {}
    for t in tarefas:
        if t.segment_id not in por_departamento:
            por_departamento[t.segment_id] = await contas_do_departamento(session, t.segment_id)
    ids_pessoas = {
        uid for t in tarefas for uid in (t.criado_por, t.cobranca_usuario_id) if uid is not None
    }
    pessoas: dict[UUID, User] = {}
    if ids_pessoas:
        pessoas = {
            u.id: u
            for u in (
                await session.execute(select(User).where(User.id.in_(list(ids_pessoas))))
            ).scalars()
        }
    saida: list[TarefaOut] = []
    for t in tarefas:
        cobrado = pessoas.get(t.cobranca_usuario_id) if t.cobranca_usuario_id else None
        plataformas = sorted(t.plataformas or (), key=lambda v: rotulo_plataforma(v).lower())
        saida.append(
            TarefaOut(
                id=t.id,
                segment_id=t.segment_id,
                plataformas=plataformas,
                contas=[c.out() for c in contas_da_tarefa(t, por_departamento[t.segment_id])],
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
                ativo=t.ativo,
                criado_em=t.criado_em,
                criado_por_nome=nome_do_usuario(pessoas.get(t.criado_por))
                if t.criado_por
                else None,
                ultimo_disparo_em=t.ultimo_disparo_em,
            )
        )
    saida.sort(
        key=lambda o: (
            ", ".join(rotulo_plataforma(p) for p in o.plataformas).lower(),
            o.tarefa.lower(),
        )
    )
    return saida


async def opcoes(
    session: AsyncSession, segment_id: UUID, *, com_usuarios: bool = True
) -> TarefasOpcoesOut:
    """O que os menus da tela oferecem: as plataformas que têm conta no departamento (A–Z
    pelo rótulo), as contas (`contas_do_departamento`), os usuários com Threema (A–Z) e
    quem recebe por equipe (`equipes_da_cobranca`). As plataformas e as contas também dão
    o "Todas (N)" das células a quem só vê; `com_usuarios=False` (quem não é administrador,
    que não abre o menu Cobrança) vem sem usuários e sem equipes."""
    contas = await contas_do_departamento(session, segment_id)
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
    return _equipes_do_usuario(user)


def _equipes_do_usuario(user: User) -> set[int]:
    """`users.sales_teams` (101/102/103) → os números das equipes (1/2/3)."""
    return {
        numero_da_equipe_da_conta(int(t))
        for t in (user.sales_teams or [])
        if str(t).lstrip("-").isdigit()
    }


async def da_equipe_que_veem(session: AsyncSession, equipes: Iterable[int]) -> list[User]:
    """Quem, sem ser administrador, recebe o aviso "Escreva a melhoria" de uma linha das
    `equipes` (1/2/3) — "a equipe da conta" da M-221 item 4: ativo, com o ver da Tabela de
    Preços (sem ele a rota do Resumo recusa e a linha não abre) e com uma das equipes da
    linha em `users.sales_teams` (a cerca do Resumo, `equipes_que_ve`: quem recebe sempre vê
    a linha). Quem não tem equipe vê o Resumo inteiro, mas não é da equipe da conta: não
    recebe. Linha sem equipe: ninguém daqui (só os administradores). A–Z pelo nome."""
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
        ver = (u.permissions or {}).get("tabela_precos") or {}
        if isinstance(ver, dict) and ver.get("view") and _equipes_do_usuario(u) & alvo:
            saida.append(u)
    return sorted(saida, key=lambda u: (nome_do_usuario(u) or "").lower())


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
    return ResumoOut(
        id=linha.id,
        lote_id=linha.lote_id,
        tarefa_id=linha.tarefa_id,
        conta_id=linha.conta_id,
        plataforma=linha.plataforma,
        conta=linha.conta,
        equipe=rotulo_equipes(linha.equipes),
        tarefa=linha.tarefa,
        executada_em=linha.executada_em,
        modo=linha.modo,
        resumo=linha.resumo,
        erro=linha.erro,
        erro_detalhe=linha.erro_detalhe,
        melhoria=linha.melhoria,
        melhoria_por_nome=linha.melhoria_por_nome,
        melhoria_em=linha.melhoria_em,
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
    """A linha do Resumo de UMA conta num disparo, com a foto da hora (departamento,
    plataforma, nome da conta, texto da tarefa e equipes 1/2/3). `executada_em` é o
    horário do disparo, o MESMO para todas as contas do lote (a ordem da tela depende
    disso). `modo` = o tipo de cobrança da tarefa, se não vier. Não grava: quem chama
    faz `session.add` e o commit."""
    return PricingTarefaResumo(
        lote_id=lote_id,
        tarefa_id=tarefa.id,
        conta_id=conta.id,
        segment_id=tarefa.segment_id,
        plataforma=conta.plataforma,
        conta=conta.nome,
        tarefa=tarefa.tarefa,
        equipes=list(conta.equipes),
        executada_em=executada_em,
        modo=modo or tarefa.cobranca_tipo,
        resumo=resumo,
        erro=erro,
        erro_detalhe=erro_detalhe,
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
