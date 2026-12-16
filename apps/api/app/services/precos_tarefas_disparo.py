"""Tabela de Preços › Tarefas: o disparo nos horários e a cobrança pelo Threema (M-220) e a
gravação do Resumo com o aviso "Escreva a melhoria" (M-221 itens 2 e 4), 01/12/2026.

Disparo (`disparar`, chamado pelo worker a cada 5 min):
- Diária: horários = 09:00 + k × (24 ÷ vezes por dia), k = 0 … vezes − 1, no horário
  de Brasília (1x = 09:00; 2x = 09:00 e 21:00; 6x = 09:00, 13:00, 17:00, 21:00, 01:00 e
  05:00). Feriado não muda nada.
- 1x por semana (M-345, `dia_da_semana` preenchido): só no dia escolhido (data de Brasília),
  às 09:00. O fim de semana fica gravado e não vale nela (sábado e domingo saem). Servidor
  fora no dia: sai quando voltar, uma vez, só a mais recente (até 7 dias atrás).
- Sai só o horário mais recente já vencido que ainda não saiu (sem fila de atrasados), e só
  se ele não for anterior à criação da tarefa (1x criada às 15:00: começa às 09:00 do dia
  seguinte). Sem fim de semana, o horário cuja data de Brasília é sábado ou domingo não sai
  (no 6x, também o 01:00 e o 05:00 de sábado; o de segunda sai).
- Não repete: o horário vai para `ultimo_disparo_em` ANTES do envio, na mesma transação do
  SELECT … FOR UPDATE SKIP LOCKED (dois workers ou um reinício não mandam duas vezes; um
  envio que cair no meio não volta).
- Uma tarefa que quebra não derruba as outras.

"Direto na plataforma": o sistema faz sozinho, sem cobrar ninguém. Cada tipo de tarefa
automática é um robô à parte (pedido próprio, depois); aqui só se grava o último disparo,
sem mensagem e sem linha no Resumo. O robô grava o que fez, conta a conta, em
`gravar_resultados`.

Cobrança pelo Threema, sempre dividida por equipe (a Equipe da conta é a da coluna Equipe da
aba Contas; conta arquivada ou excluída fica de fora):
- "Equipe das contas": uma mensagem por equipe, para os usuários ATIVOS com Threema válido
  da equipe (as Equipes do bloco Contas da pessoa, `users.sales_teams`, M-977), só com as contas
  dela. A conta sem Equipe não tem para quem ir: a linha dela vai ao sino dos administradores.
- Um usuário escolhido: uma mensagem só, para ele, com todas as linhas.
- Texto: "Tarefa: <texto>" e uma linha por equipe e plataforma ("Equipe 1 · Amazon: kia,
  vortan"; sem Equipe, "Equipe — · …"), com o Nome da equipe em Cadastros › Venda › Equipe
  (M-943: lido no disparo; número fora do cadastro, "Equipe N"). Equipes em ordem numérica;
  plataformas e contas A–Z. A conta com duas equipes entra na linha de cada uma. Desde a M-346,
  o texto da tarefa sai um item por linha (`itens_da_tarefa`) e uma linha em branco antes das
  equipes; o texto gravado não muda.
- Centros de custo (M-501, 05/12/2026): a cobrança usa as contas de TODOS os centros da
  tarefa. Com mais de um centro, o nome do centro vai na linha: "Equipe 1 · Celular · Amazon:
  kia, vortan" (equipe, centro e plataforma, nessa ordem, cada um A–Z). Com um centro só, o
  texto é o de antes, letra por letra.
- Sai por `threema_envios.enviar(K.TABELA_PRECOS_TAREFA, …)` (Cadastros › Envios Threema,
  "Tabela de Preços › Tarefas") com `forcar_para` = quem recebe, um destinatário por vez.
  NUNCA com a lista vazia: o `send_to_all([])` cai no THREEMA_RECIPIENTS do servidor
  (services/threema.py) e iria a outras pessoas, parecendo sucesso. Sem ninguém com
  Threema válido, só o sino dos administradores. Desligado no Cadastro (o `forcar_para`
  passaria por cima do Ligado), não sai mensagem: as contas entram no Resumo como "Não
  cobrada", com erro "Sim" (configuração).

Resumo (M-221 item 2): em cada disparo de cobrança, uma linha por conta (o mesmo lote e a
mesma hora), com a foto da hora. "Cobrança enviada à <Nome da equipe> (nomes)" ou "Cobrança enviada
a <usuário>", erro "Não". Erro "Sim" se alguém não recebeu, se o envio quebrou
(configuração ou rede) ou se ninguém tem Threema; sem ninguém que recebeu, o resumo é
"Não cobrada: <motivo>".

Aviso (M-221 item 4): uma vez por linha com erro (`chave_aviso_melhoria`), só para quem vê a
linha. Desde a M-823 (Eduardo 12/12/2026: o Gerente é só do administrador), só administradores:
o aviso dos administradores (o sino de todos eles) ou, na área de tela restrita (o Estoque e a
Pedidos), um pessoal para cada administrador do ERP. Até 12/12 ia também, pessoal, a cada um da
equipe GRAVADA na linha que via a Tabela de Preços (`da_equipe_que_veem`). "Escreva a melhoria",
com plataforma, conta e tarefa (numa linha só, `tarefa_numa_linha`), e o link do
Resumo no centro da linha — desde a M-501, o centro da CONTA. Sai do sino quando a melhoria é
escrita (rota do Resumo).

Cobrança "nenhuma" e Informativo (M-504, 05/12/2026, migration 0574):
- Cobrança "nenhuma": só o último disparo é gravado — nenhuma mensagem, nada no Resumo nem no
  sino, nem com o envio desligado.
- Informativo (`informar`): no horário da tarefa, seja qual for a cobrança, um aviso pelo Threema
  SEM cobrança. "equipe": uma mensagem por equipe das contas, como a cobrança por equipe;
  "usuario": uma só, para ele, com todas as contas. Texto = o da cobrança (com o centro quando a
  tarefa tem mais de um, M-501), com a linha "Informativo, sem cobrança" antes de "Tarefa: …".
  Sai uma vez por horário (a mesma reserva da cobrança), pelo mesmo liga/desliga
  (`K.TABELA_PRECOS_TAREFA`; desligado, não sai). Não grava linha no Resumo (o Resumo mede só a
  cobrança). A falha (usuário inativo, sem Threema ou apagado, conta sem equipe, equipe sem
  Threema, envio que falhou) vai só ao sino dos administradores, uma vez por horário, com o
  motivo e a palavra "informativo".
- Não repete (`informativo_repete_a_cobranca`): quem já recebe a cobrança com as mesmas contas
  não recebe o informativo — Equipes nos dois, ou o mesmo usuário nos dois (usuário vazio nos
  dois, por pessoas apagadas, não conta: o informativo vai ao sino). Cobrança por Equipes e
  informativo a um usuário: ele recebe o informativo com todas as contas.

Contas (M-728, 10/12/2026; `_disparar_da_contas`): a tarefa da Financeiro › Contas › Gerente não tem
conta nem equipe. A cobrança "usuario" manda UMA mensagem ao usuário ("Tarefa: …" e, no lugar das
linhas das contas, "Centro de custo: …" — só se houver — e "Agente: …"); o Informativo "usuario",
a mesma com "Informativo, sem cobrança" antes (o "não repetir" vale). Pelo mesmo liga/desliga
(`K.TABELA_PRECOS_TAREFA`; desligado, nada sai). NADA grava no Resumo (como a Marketing, M-722);
a falha vai ao sino dos administradores, uma vez por horário, com o link do Gerente da Contas.
Qualquer equipe ou "Direto na plataforma" gravado numa tarefa da Contas (fora do CHECK) é
ignorado: a cobrança da Contas nunca chega à equipe de vendas.

Valuation e Compras (M-801, 11/12/2026; `AREAS_COMO_CONTAS`): o caminho da Contas, sem as linhas
"Centro de custo" e "Agente" (as tarefas delas não têm): a mensagem é só a "Tarefa: …". Nada no
Resumo; a falha vai ao sino com o link do Gerente da tela.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from typing import Any
from uuid import UUID, uuid4

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import db as _db
from app.models import (
    AlertSeverity,
    AlertType,
    PricingPlatform,
    PricingTarefa,
    PricingTarefaResumo,
    Segment,
    User,
    UserStatus,
)
from app.models.alert import ESCOPO_ADM, ESCOPO_PESSOAL
from app.models.pricing_tarefa import (
    AGENTE_TODOS,
    AREA_CONTAS,
    AREA_VENDAS,
    AREAS_COMO_CONTAS,
    AREAS_SEM_CENTRO,
    COBRANCA_EQUIPE,
    COBRANCA_NENHUMA,
    COBRANCA_PLATAFORMA,
    COBRANCA_USUARIO,
    COBRANCAS_DA_CONTAS,
    INFORMATIVO_EQUIPE,
    INFORMATIVO_NENHUM,
    INFORMATIVO_USUARIO,
    INFORMATIVOS_DA_CONTAS,
    VEZES_POR_DIA,
)
from app.services import gerentes, threema, threema_envios
from app.services.alerts import emit_alert
from app.services.equipes import equipes_do_cadastro, nome_pelo_numero
from app.services.precos_tarefas import (
    SP_TZ,
    ContaDaTarefa,
    administradores_que_veem,
    centros_das_tarefas,
    chave_aviso_melhoria,
    contas_da_tarefa,
    contas_dos_centros,
    linha_do_resumo,
    linhas_da_contas,
    marcas_por_id,
    nome_da_rede,
    nome_do_usuario,
    redes_da_tarefa,
    rotulo_plataforma,
    usuarios_com_threema,
    usuarios_por_equipe,
)
from app.services.store_departments import ler_plataformas_da_vendas
from app.services.threema_catalogo import CATALOGO, K

logger = structlog.get_logger()

# O primeiro horário do dia de toda tarefa (M-220 item 1).
HORA_INICIAL = 9
# O título do aviso do sino pedindo a melhoria (M-221 item 4).
TITULO_AVISO_MELHORIA = "Escreva a melhoria"
# Motivos do "Não cobrada: <motivo>" do Resumo.
MOTIVO_FALHOU = "o envio pelo Threema falhou"
MOTIVO_SEM_EQUIPE = "conta sem equipe"
MOTIVO_SEM_USUARIO = "sem usuário da cobrança"
MOTIVO_DESLIGADO = "envio desligado em Cadastros › Threema"
# O Informativo (M-504): a linha antes de "Tarefa: …" e o motivo do usuário apagado.
LINHA_INFORMATIVO = "Informativo, sem cobrança"
MOTIVO_SEM_USUARIO_INFORMATIVO = "sem usuário do informativo"


# ------------------------------------------------------------------ horários (M-220 item 1)


def horas_do_dia(vezes_por_dia: int) -> list[int]:
    """As horas cheias da tarefa, na ordem do dia dela, a partir das 09:00:
    1x → [9]; 2x → [9, 21]; 6x → [9, 13, 17, 21, 1, 5]; 24x → todas."""
    if vezes_por_dia not in VEZES_POR_DIA:
        raise ValueError(f"vezes por dia fora da lista: {vezes_por_dia}")
    passo = 24 // vezes_por_dia
    return [(HORA_INICIAL + k * passo) % 24 for k in range(vezes_por_dia)]


def ultimo_horario(vezes_por_dia: int, agora: datetime) -> datetime:
    """O horário da tarefa mais recente que já venceu (<= agora), em Brasília."""
    local = agora.astimezone(SP_TZ)
    horas = sorted(set(horas_do_dia(vezes_por_dia)), reverse=True)
    for dias in (0, 1):
        dia = local.date() - timedelta(days=dias)
        for hora in horas:
            horario = datetime.combine(dia, time(hora), tzinfo=SP_TZ)
            if horario <= local:
                return horario
    raise RuntimeError("sem horário vencido nas últimas 24 h")  # o 09:00 de ontem sempre venceu


def ultimo_horario_semanal(dia_da_semana: int, agora: datetime) -> datetime:
    """1x por semana (M-345): o 09:00 de Brasília mais recente já vencido (<= agora) no dia
    escolhido (0 = segunda … 6 = domingo, o `date.weekday()` da data de Brasília), procurado
    em hoje e nos 7 dias anteriores."""
    local = agora.astimezone(SP_TZ)
    for dias in range(8):
        dia = local.date() - timedelta(days=dias)
        if dia.weekday() != dia_da_semana:
            continue
        horario = datetime.combine(dia, time(HORA_INICIAL), tzinfo=SP_TZ)
        if horario <= local:
            return horario
    raise ValueError(f"dia da semana fora de 0 a 6: {dia_da_semana}")


def ultimo_horario_da_frequencia(
    vezes_por_dia: int, dia_da_semana: int | None, agora: datetime
) -> datetime:
    """O horário mais recente já vencido da frequência: a semanal (dia preenchido, sempre 1x:
    a validação garante; o número de vezes não conta nela) ou a diária."""
    if dia_da_semana is not None:
        return ultimo_horario_semanal(dia_da_semana, agora)
    return ultimo_horario(vezes_por_dia, agora)


def horario_a_disparar(tarefa: Any, agora: datetime) -> datetime | None:
    """O horário que a tarefa dispara agora, ou None. Só o mais recente já vencido (sem fila
    de atrasados), que ainda não saiu (`ultimo_disparo_em`), não anterior à criação e — na
    diária sem fim de semana — cuja data de Brasília não é sábado nem domingo. Na semanal o
    fim de semana não vale (M-345)."""
    dia = getattr(tarefa, "dia_da_semana", None)
    alvo = ultimo_horario_da_frequencia(tarefa.vezes_por_dia, dia, agora)
    if dia is None and not tarefa.fim_de_semana and alvo.weekday() >= 5:
        return None
    if tarefa.criado_em is not None and alvo < tarefa.criado_em:
        return None
    if tarefa.ultimo_disparo_em is not None and alvo <= tarefa.ultimo_disparo_em:
        return None
    return alvo


# ------------------------------------------------------------------ o disparo


@dataclass(frozen=True)
class TarefaDoDisparo:
    """A tarefa como estava na hora do disparo, fora da sessão que a reservou (o envio e a
    gravação correm depois do commit da reserva). `segment_ids` (M-501): os centros da
    tarefa, A–Z pelo nome; vazio = só o `segment_id` (`centros`). M-504: o Informativo
    (`informativo_tipo` e o usuário)."""

    id: UUID
    # M-722: None na tarefa sem centro (Marketing).
    segment_id: UUID | None
    plataformas: tuple[str, ...]
    conta_ids: tuple[UUID, ...]
    tarefa: str
    cobranca_tipo: str
    cobranca_usuario_id: UUID | None
    segment_ids: tuple[UUID, ...] = ()
    informativo_tipo: str = INFORMATIVO_NENHUM
    informativo_usuario_id: UUID | None = None
    # M-718: de qual Gerente é a tarefa (a linha do Resumo e o link do sino seguem a área).
    area: str = AREA_VENDAS
    # M-722: a Marketing — as marcas (ids) e as redes (códigos) da mensagem do Informativo.
    marca_ids: tuple[UUID, ...] = ()
    redes: tuple[str, ...] = ()
    # M-728: a Contas — os centros do cadastro (ids) e o Agente (tipo e ids) da mensagem.
    centro_custo_ids: tuple[UUID, ...] = ()
    agente_tipo: str = AGENTE_TODOS
    agente_ids: tuple[UUID, ...] = ()

    @property
    def centros(self) -> tuple[UUID, ...]:
        if self.segment_ids:
            return self.segment_ids
        return (self.segment_id,) if self.segment_id is not None else ()

    @classmethod
    def de(cls, t: PricingTarefa, centros: Iterable[UUID] = ()) -> TarefaDoDisparo:
        return cls(
            id=t.id,
            segment_id=t.segment_id,
            plataformas=tuple(t.plataformas or ()),
            conta_ids=tuple(t.conta_ids or ()),
            tarefa=t.tarefa,
            cobranca_tipo=t.cobranca_tipo,
            cobranca_usuario_id=t.cobranca_usuario_id,
            segment_ids=tuple(centros),
            informativo_tipo=t.informativo_tipo or INFORMATIVO_NENHUM,
            informativo_usuario_id=t.informativo_usuario_id,
            area=t.area or AREA_VENDAS,
            marca_ids=tuple(t.marca_ids or ()),
            redes=tuple(t.redes or ()),
            centro_custo_ids=tuple(t.centro_custo_ids or ()),
            agente_tipo=t.agente_tipo or AGENTE_TODOS,
            agente_ids=tuple(t.agente_ids or ()),
        )


async def _reservar(agora: datetime) -> list[tuple[TarefaDoDisparo, datetime]]:
    """Grava o horário de cada tarefa ativa que vence agora em `ultimo_disparo_em` e
    devolve quem disparar. Uma transação só, com FOR UPDATE SKIP LOCKED: a linha que outro
    worker está reservando fica com ele, e a que ele já reservou sai com o horário gravado
    (`horario_a_disparar` devolve None). O commit vem ANTES de qualquer envio."""
    vencidas: list[tuple[PricingTarefa, datetime]] = []
    async with _db.session_scope() as s:
        tarefas = (
            (
                await s.execute(
                    select(PricingTarefa)
                    .where(PricingTarefa.ativo.is_(True))
                    .order_by(PricingTarefa.criado_em, PricingTarefa.id)
                    .with_for_update(skip_locked=True)
                )
            )
            .scalars()
            .all()
        )
        for t in tarefas:
            try:
                alvo = horario_a_disparar(t, agora)
            except Exception:  # noqa: BLE001 — uma tarefa não derruba as outras
                logger.exception("precos_tarefa_horario_falhou", tarefa=str(t.id))
                continue
            if alvo is None:
                continue
            t.ultimo_disparo_em = alvo
            vencidas.append((t, alvo))
        # Os centros (M-501) na mesma transação da reserva: a edição que troca os centros
        # segura a linha da tarefa (FOR UPDATE), e a tarefa presa nem chega aqui.
        centros = await centros_das_tarefas(s, [t for t, _ in vencidas]) if vencidas else {}
        reservadas = [(TarefaDoDisparo.de(t, centros.get(t.id, ())), alvo) for t, alvo in vencidas]
    return reservadas


async def disparar(agora: datetime | None = None) -> dict[str, int]:
    """Uma passada do worker (a cada 5 min). Devolve os contadores para o log.

    M-504: depois da cobrança (seja qual for, mesmo a que quebrou), o Informativo da tarefa
    (`informar`), à parte: o Informativo que quebra também não derruba as outras."""
    agora = agora or datetime.now(UTC)
    reservadas = await _reservar(agora)
    if reservadas:
        # M-769: os nomes do cadastro de Plataforma ("ML · conta · …"), lidos uma vez por passada.
        await ler_plataformas_da_vendas()
    out = {
        "disparadas": len(reservadas),
        "plataforma": 0,
        "cobradas": 0,
        "desligadas": 0,
        "informativos": 0,
        "falhas": 0,
    }
    ligado: bool | None = None

    async def envio_ligado() -> bool:
        # O Ligado de Cadastros › Envios Threema, lido uma vez por passada.
        nonlocal ligado
        if ligado is None:
            ligado = await threema_envios.ativo(K.TABELA_PRECOS_TAREFA)
        return ligado

    for tarefa, alvo in reservadas:
        if tarefa.area in AREAS_COMO_CONTAS:
            # M-728: a Contas tem o caminho dela (sem conta, sem equipe, sem Resumo). M-801: a
            # Valuation e a Compras também.
            await _disparar_da_contas(tarefa, alvo, out, envio_ligado)
            continue
        try:
            if tarefa.cobranca_tipo == COBRANCA_NENHUMA:
                # M-504: ninguém cobra — nenhuma mensagem, nada no Resumo nem no sino (nem
                # com o envio desligado). O informativo, se houver, sai abaixo.
                logger.info(
                    "precos_tarefa_sem_cobranca", tarefa=str(tarefa.id), horario=alvo.isoformat()
                )
            elif tarefa.cobranca_tipo == COBRANCA_PLATAFORMA:
                # Direto na plataforma: sem mensagem e sem linha no Resumo (cada tarefa
                # automática é um robô próprio, que grava em `gravar_resultados`). Não pula o
                # informativo (M-504).
                out["plataforma"] += 1
                logger.info(
                    "precos_tarefa_plataforma", tarefa=str(tarefa.id), horario=alvo.isoformat()
                )
            elif not await envio_ligado():
                out["desligadas"] += 1
                logger.info(
                    "precos_tarefa_threema_desligado",
                    tarefa=str(tarefa.id),
                    horario=alvo.isoformat(),
                )
                await cobrar(tarefa, alvo=alvo, executada_em=agora, desligado=True)
            else:
                await cobrar(tarefa, alvo=alvo, executada_em=agora)
                out["cobradas"] += 1
        except Exception:  # noqa: BLE001 — uma tarefa não derruba as outras
            out["falhas"] += 1
            logger.exception("precos_tarefa_disparo_falhou", tarefa=str(tarefa.id))

        if tarefa.informativo_tipo == INFORMATIVO_NENHUM or informativo_repete_a_cobranca(tarefa):
            continue
        try:
            if not await envio_ligado():
                # Desligado = não sai (sem Resumo e sem sino).
                logger.info(
                    "precos_tarefa_informativo_desligado",
                    tarefa=str(tarefa.id),
                    horario=alvo.isoformat(),
                )
                continue
            await informar(tarefa, alvo=alvo)
            out["informativos"] += 1
        except Exception:  # noqa: BLE001 — uma tarefa não derruba as outras
            out["falhas"] += 1
            logger.exception("precos_tarefa_informativo_falhou", tarefa=str(tarefa.id))
    return out


# ------------------------------------------------------------------ a cobrança (M-220 item 3)

_TODAS = object()


def linhas_da_cobranca(
    contas: Sequence[ContaDaTarefa],
    *,
    equipe: Any = _TODAS,
    com_centro: bool = False,
    cadastro: Sequence[Mapping[str, Any]] = (),
) -> list[str]:
    """Uma linha por equipe e plataforma: "Equipe 1 · Amazon: kia, vortan" (sem Equipe,
    "Equipe — · …"). Equipes em ordem numérica (sem Equipe por último), plataformas e
    contas A–Z. A conta com duas equipes entra na linha de cada uma. `equipe`: só as linhas
    dela (a mensagem de uma equipe).

    `com_centro` (M-501: a tarefa com mais de um centro de custo): uma linha por equipe,
    centro e plataforma, com o nome do centro no meio — "Equipe 1 · Celular · Amazon: kia,
    vortan"; centros A–Z dentro da equipe. Sem ele, as linhas de antes, letra por letra.

    `cadastro` (M-943: a lista de `equipes_do_cadastro`): "Equipe 1" vira o Nome da equipe. Sem
    ela, ou com o número fora dela, "Equipe N"; a ordem segue pelo número."""
    grupos: dict[tuple[int | None, str, str], list[str]] = {}
    for c in contas:
        centro = (c.centro or "—") if com_centro else ""
        for n in c.equipes or (None,):
            if equipe is not _TODAS and n != equipe:
                continue
            grupos.setdefault((n, centro, rotulo_plataforma(c.plataforma)), []).append(c.nome)

    def ordem(chave: tuple[int | None, str, str]) -> tuple[bool, int, str, str]:
        n, centro, plataforma = chave
        return (n is None, n or 0, centro.casefold(), plataforma.casefold())

    def nome(n: int | None) -> str:
        return "Equipe —" if n is None else nome_pelo_numero(n, cadastro) or f"Equipe {n}"

    return [
        f"{nome(n)} · "
        + (f"{centro} · " if com_centro else "")
        + f"{plataforma}: "
        + ", ".join(sorted(nomes, key=str.casefold))
        for (n, centro, plataforma), nomes in sorted(grupos.items(), key=lambda kv: ordem(kv[0]))
    ]


# Quebra de linha do texto da tarefa: \r\n, \r ou \n (M-346).
_QUEBRA = re.compile(r"\r\n|\r|\n")
# Um número de item no meio de uma linha só: "1." (sem zero na frente), no início ou depois
# de espaço, e o ponto não seguido de dígito ("2.5%", "1.000" e "03.12.2026" ficam).
_NUMERO_DO_ITEM = re.compile(r"(?<!\S)([1-9][0-9]*)\.(?![0-9])")
# A linha que começa com número e ponto (sem dígito depois do ponto) e os espaços depois.
_COMECA_COM_NUMERO = re.compile(r"([0-9]+)\.(?![0-9])\s*")


def _separar_numeros(linha: str) -> list[str]:
    """Uma linha só: quebra antes de cada número de item que é o esperado (1, depois 2,
    3…). Os fora de ordem ficam no texto: "x 2.a 1.b 3.c" → ["x 2.a", "1.b 3.c"]."""
    cortes: list[int] = []
    esperado = 1
    for m in _NUMERO_DO_ITEM.finditer(linha):
        if int(m.group(1)) == esperado:
            cortes.append(m.start())
            esperado += 1
    limites = [0, *cortes, len(linha)]
    pedacos = [linha[a:b].strip() for a, b in zip(limites, limites[1:], strict=False)]
    return [p for p in pedacos if p]


def _espaco_depois_do_numero(linha: str) -> str:
    """A linha que começa com número e ponto sai com um espaço só: "1.ativar" e
    "1.   ativar" → "1. ativar". Nenhuma outra letra muda."""
    m = _COMECA_COM_NUMERO.match(linha)
    if m is None:
        return linha
    resto = linha[m.end() :]
    return f"{m.group(1)}. {resto}" if resto else f"{m.group(1)}."


def itens_da_tarefa(texto: str) -> list[str]:
    """O texto da tarefa em linhas, só para a mensagem do Threema (M-346); o texto gravado
    não muda. Sem banco.

    - Quebra = \\n, \\r\\n ou \\r. Saem os espaços das pontas de cada linha e as linhas vazias.
    - Sobrou mais de uma linha: cada linha é um item (nada é quebrado por dentro).
    - Sobrou uma linha só: quebra antes de "1.", "2.", "3."… na ordem (`_separar_numeros`).
    - A linha que começa com número e ponto sai com um espaço só ("1.ativar" → "1. ativar").
    Texto vazio: lista vazia."""
    linhas = [x.strip() for x in _QUEBRA.split(texto or "")]
    linhas = [x for x in linhas if x]
    if len(linhas) == 1:
        linhas = _separar_numeros(linhas[0])
    return [_espaco_depois_do_numero(x) for x in linhas]


def tarefa_numa_linha(texto: str) -> str:
    """O texto da tarefa no sino ("plataforma · conta · tarefa", M-346): cada sequência de
    quebras, com os espaços em volta, vira um espaço. Sem quebra, o texto como está (não
    separa nem põe espaço depois do número)."""
    if not isinstance(texto, str) or not _QUEBRA.search(texto):
        return texto
    return re.sub(r"\s*[\r\n]+\s*", " ", texto).strip()


def texto_da_cobranca(
    tarefa: str,
    contas: Sequence[ContaDaTarefa],
    *,
    equipe: Any = _TODAS,
    com_centro: bool = False,
    cadastro: Sequence[Mapping[str, Any]] = (),
) -> str:
    """A mensagem: "Tarefa: " e o primeiro item de `itens_da_tarefa`, os outros itens embaixo
    (um por linha), uma linha em branco e as linhas de `linhas_da_cobranca` (`com_centro`:
    com o nome do centro, M-501; `cadastro`: com o Nome da equipe, M-943). Se a separação quebrar
    ou não sobrar nada, a mensagem de antes: "Tarefa: <texto>" e as linhas, sem a linha em branco
    (nunca derruba o disparo)."""
    linhas = linhas_da_cobranca(contas, equipe=equipe, com_centro=com_centro, cadastro=cadastro)
    try:
        itens = itens_da_tarefa(tarefa)
    except Exception as exc:  # noqa: BLE001 — a separação nunca derruba o disparo
        logger.warning("precos_tarefa_itens_falhou", erro=type(exc).__name__)
        itens = []
    if not itens:
        return "\n".join([f"Tarefa: {tarefa}", *linhas])
    return "\n".join([f"Tarefa: {itens[0]}", *itens[1:], *([""] if linhas else []), *linhas])


def texto_do_informativo(
    tarefa: str,
    contas: Sequence[ContaDaTarefa],
    *,
    equipe: Any = _TODAS,
    com_centro: bool = False,
    cadastro: Sequence[Mapping[str, Any]] = (),
) -> str:
    """M-504: a mensagem do Informativo — a da cobrança (`texto_da_cobranca`, letra por letra,
    com o centro quando a tarefa tem mais de um), com a linha "Informativo, sem cobrança" antes
    de "Tarefa: …"."""
    cobranca = texto_da_cobranca(
        tarefa, contas, equipe=equipe, com_centro=com_centro, cadastro=cadastro
    )
    return f"{LINHA_INFORMATIVO}\n{cobranca}"


@dataclass
class _Parte:
    """Uma mensagem da cobrança: a de uma equipe, a das contas sem Equipe (vai ao sino dos
    administradores) ou a do usuário escolhido. Depois do envio, quem recebeu e quem não."""

    # "1", "2"… (a equipe), "sem_equipe" ou "usuario": a parte na chave do sino.
    chave: str
    contas: list[ContaDaTarefa]
    texto: str
    para: list[User]
    equipe: int | None = None
    # M-943: o Nome da equipe no cadastro (None: sem equipe ou número fora dele).
    nome_equipe: str | None = None
    # Por que ninguém recebeu (o "Não cobrada: <motivo>").
    motivo: str | None = None
    recebeu: list[str] = field(default_factory=list)
    falhou: list[str] = field(default_factory=list)
    detalhe: str | None = None

    def enviada(self) -> str:
        """O pedaço do "Cobrança enviada …" desta parte."""
        if self.equipe is not None:
            equipe = self.nome_equipe or f"equipe {self.equipe}"
            return f"à {equipe} ({', '.join(self.recebeu)})"
        return f"a {', '.join(self.recebeu)}"


def _motivo_do_usuario(u: User) -> str:
    """Por que o usuário escolhido não recebe — as frases de Cadastros › Envios Threema
    (`threema_envios._motivo_usuario`)."""
    nome = nome_do_usuario(u) or "?"
    if (u.open_id or "").startswith("system:"):
        return f"{nome} é usuário do sistema"
    if u.disabled_at is not None:
        return f"{nome} está desativado"
    if u.status != UserStatus.ACTIVE:
        return (
            f"{nome} está suspenso" if u.status == UserStatus.SUSPENDED else f"{nome} está pendente"
        )
    if not (u.threema or "").strip():
        return f"{nome} sem Threema"
    return f"{nome} com Threema inválido"


def _com_centro(tarefa: Any) -> bool:
    """M-501: a tarefa com mais de um centro de custo cita o centro na cobrança."""
    return len(getattr(tarefa, "centros", ()) or ()) > 1


def _partes(
    tarefa: TarefaDoDisparo,
    contas: Sequence[ContaDaTarefa],
    com_threema: Sequence[User],
    escolhido: User | None,
    *,
    por_usuario: bool,
    texto: Any = texto_da_cobranca,
    motivo_sem_usuario: str = MOTIVO_SEM_USUARIO,
    cadastro: Sequence[Mapping[str, Any]] = (),
) -> list[_Parte]:
    """As mensagens de um disparo: uma só para o `escolhido` (`por_usuario`) ou uma por equipe
    das contas (mais a das contas sem Equipe, que vai ao sino). `texto`: `texto_da_cobranca`
    ou, no Informativo (M-504), `texto_do_informativo`. `cadastro`: as equipes lidas no disparo,
    para o Nome delas (M-943)."""
    com_centro = _com_centro(tarefa)
    if por_usuario:
        mensagem = texto(tarefa.tarefa, contas, com_centro=com_centro, cadastro=cadastro)
        if escolhido is None:
            return [_Parte("usuario", list(contas), mensagem, [], motivo=motivo_sem_usuario)]
        if escolhido.id not in {u.id for u in com_threema}:
            motivo = _motivo_do_usuario(escolhido)
            return [_Parte("usuario", list(contas), mensagem, [], motivo=motivo)]
        return [_Parte("usuario", list(contas), mensagem, [escolhido])]

    por_equipe = usuarios_por_equipe(com_threema)
    partes: list[_Parte] = []
    for n in sorted({n for c in contas for n in c.equipes}):
        dela = [c for c in contas if n in c.equipes]
        para = por_equipe.get(n, [])
        nome = nome_pelo_numero(n, cadastro)
        partes.append(
            _Parte(
                str(n),
                dela,
                texto(tarefa.tarefa, dela, equipe=n, com_centro=com_centro, cadastro=cadastro),
                list(para),
                equipe=n,
                nome_equipe=nome,
                motivo=None if para else f"ninguém da {nome or f'equipe {n}'} tem Threema",
            )
        )
    sem_equipe = [c for c in contas if not c.equipes]
    if sem_equipe:
        partes.append(
            _Parte(
                "sem_equipe",
                sem_equipe,
                texto(tarefa.tarefa, sem_equipe, com_centro=com_centro, cadastro=cadastro),
                [],
                motivo=MOTIVO_SEM_EQUIPE,
            )
        )
    return partes


def _partes_da_cobranca(
    tarefa: TarefaDoDisparo,
    contas: Sequence[ContaDaTarefa],
    com_threema: Sequence[User],
    cobrado: User | None,
    cadastro: Sequence[Mapping[str, Any]] = (),
) -> list[_Parte]:
    return _partes(
        tarefa,
        contas,
        com_threema,
        cobrado,
        por_usuario=tarefa.cobranca_tipo == COBRANCA_USUARIO,
        cadastro=cadastro,
    )


def _partes_do_informativo(
    tarefa: TarefaDoDisparo,
    contas: Sequence[ContaDaTarefa],
    com_threema: Sequence[User],
    informado: User | None,
    cadastro: Sequence[Mapping[str, Any]] = (),
) -> list[_Parte]:
    """M-504: as mensagens do Informativo, com as mesmas regras da cobrança."""
    return _partes(
        tarefa,
        contas,
        com_threema,
        informado,
        por_usuario=tarefa.informativo_tipo == INFORMATIVO_USUARIO,
        texto=texto_do_informativo,
        motivo_sem_usuario=MOTIVO_SEM_USUARIO_INFORMATIVO,
        cadastro=cadastro,
    )


async def _mandar(parte: _Parte, *, evento: str = "precos_tarefa_cobranca") -> None:
    """Manda a mensagem da parte a quem recebe, um destinatário por vez (o erro de um não
    impede os outros), e anota quem recebeu. Nunca com a lista vazia."""
    nome_por_id: dict[str, str] = {}
    for u in parte.para:
        for rid in threema.parse_recipients(u.threema)[:1]:
            nome_por_id.setdefault(rid, nome_do_usuario(u) or rid)
    ids = list(nome_por_id)
    if not ids:
        # Lista vazia cairia no THREEMA_RECIPIENTS do servidor (outras pessoas).
        parte.motivo = parte.motivo or MOTIVO_FALHOU
        return
    try:
        r = await threema_envios.enviar(
            K.TABELA_PRECOS_TAREFA,
            parte.texto,
            origem="automatico",
            forcar_para=ids,
            um_por_vez=True,
        )
    except Exception as exc:  # noqa: BLE001 — o envio quebrado vira erro no Resumo
        r = {"sent": [], "failed": ids, "erro": f"{type(exc).__name__}: {exc}"[:200]}
    enviados = set(r.get("sent") or [])
    parte.recebeu = [nome_por_id[i] for i in ids if i in enviados]
    parte.falhou = [nome_por_id[i] for i in ids if i not in enviados]
    parte.detalhe = r.get("erro") or None
    if not parte.recebeu:
        parte.motivo = MOTIVO_FALHOU
    logger.info(
        evento,
        equipe=parte.equipe,
        recebeu=len(parte.recebeu),
        falhou=len(parte.falhou),
    )


def _resultado_da_conta(conta: ContaDaTarefa, partes: Sequence[_Parte]) -> ResultadoDaConta:
    """A linha do Resumo de uma conta, pelas partes que a levaram."""
    dela = [p for p in partes if any(c.id == conta.id for c in p.contas)]
    enviadas = [p for p in dela if p.recebeu]
    if enviadas:
        resumo = "Cobrança enviada " + " e ".join(p.enviada() for p in enviadas)
    else:
        resumo = "Não cobrada: " + "; ".join(p.motivo or MOTIVO_FALHOU for p in dela)
    problemas: list[str] = []
    for p in dela:
        if p.falhou:
            problemas.append(f"não recebeu: {', '.join(p.falhou)}")
        elif not p.recebeu and enviadas:
            problemas.append(f"não cobrada: {p.motivo}")
        if p.detalhe:
            problemas.append(p.detalhe)
    ok = bool(dela) and all(p.recebeu and not p.falhou for p in dela)
    return ResultadoDaConta(conta=conta, ok=ok, resumo=resumo, detalhe="; ".join(problemas) or None)


def _centro_da_parte(parte: _Parte, tarefa: Any) -> UUID | None:
    """O centro do link do sino de uma parte (M-501): o das contas dela, se for um só; se a
    parte junta contas de mais de um centro, o primeiro da tarefa (A–Z, o `segment_id`)."""
    dela = {c.segment_id for c in parte.contas if c.segment_id is not None}
    return next(iter(dela)) if len(dela) == 1 else tarefa.segment_id


async def _avisar_quem_nao_tem_threema(
    tarefa: TarefaDoDisparo,
    partes: Sequence[_Parte],
    alvo: datetime,
    slugs: Mapping[UUID | None, str | None],
) -> None:
    """A parte que não teve para quem ir (equipe sem ninguém com Threema válido, usuário sem
    Threema, conta sem Equipe) vai ao sino dos administradores, com o título do sino do
    Cadastro (`threema_envios._sino_ninguem`) e a cobrança que não saiu. Uma vez por tarefa,
    parte e dia. Melhor esforço: o sino nunca derruba o disparo. O link do Resumo vai no
    centro das contas da parte (`_centro_da_parte`, M-501)."""
    nome = CATALOGO[K.TABELA_PRECOS_TAREFA].nome
    dia = alvo.astimezone(SP_TZ).strftime("%Y%m%d")
    for p in partes:
        if p.para:
            continue
        departamento = slugs.get(_centro_da_parte(p, tarefa))
        try:
            async with _db.session_scope() as s:
                await emit_alert(
                    s,
                    type=AlertType.GENERIC,
                    severity=AlertSeverity.ERROR,
                    title=f"Threema: ninguém recebe '{nome}'",
                    message=f"Não cobrada: {p.motivo}\n{p.texto}",
                    payload={
                        "chave": K.TABELA_PRECOS_TAREFA,
                        "tarefa_id": str(tarefa.id),
                        "link": link_do_resumo(departamento, getattr(tarefa, "area", None)),
                    },
                    dedupe_key=f"precos_tarefa_ninguem:{tarefa.id}:{dia}:{p.chave}",
                    escopo=ESCOPO_ADM,
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "precos_tarefa_sino_ninguem_falhou", tarefa=str(tarefa.id), erro=type(exc).__name__
            )


async def cobrar(
    tarefa: TarefaDoDisparo, *, alvo: datetime, executada_em: datetime, desligado: bool = False
) -> list[PricingTarefaResumo]:
    """A cobrança de um horário (tipos "equipe" e "usuario"): manda as mensagens, acende o
    sino dos administradores para o que não teve para quem ir e grava o Resumo. Tarefa sem
    nenhuma conta que ainda valha: nada a cobrar (sem mensagem e sem linha). `desligado`
    (o envio desligado no Cadastro): não manda nada e grava cada conta como "Não cobrada"
    (`MOTIVO_DESLIGADO`), com erro "Sim".

    M-501: as contas são as de todos os centros da tarefa (`TarefaDoDisparo.centros`)."""
    async with _db.session_scope() as s:
        contas = contas_da_tarefa(tarefa, await contas_dos_centros(s, tarefa.centros))
        com_threema = await usuarios_com_threema(s)
        cadastro = await equipes_do_cadastro(s)  # M-943: o Nome das equipes na mensagem
        cobrado = None
        if tarefa.cobranca_tipo == COBRANCA_USUARIO and tarefa.cobranca_usuario_id is not None:
            cobrado = await s.get(User, tarefa.cobranca_usuario_id)
        slugs = await slugs_dos_centros(
            s, [tarefa.segment_id, *tarefa.centros, *(c.segment_id for c in contas)]
        )
    if not contas:
        logger.info("precos_tarefa_sem_contas", tarefa=str(tarefa.id))
        return []
    if desligado:
        return await gravar_resultados(
            tarefa,
            executada_em=executada_em,
            resultados=[
                ResultadoDaConta(c, ok=False, resumo=f"Não cobrada: {MOTIVO_DESLIGADO}")
                for c in contas
            ],
            slugs=slugs,
        )
    partes = _partes_da_cobranca(tarefa, contas, com_threema, cobrado, cadastro)
    for p in partes:
        if p.para:
            await _mandar(p)
    await _avisar_quem_nao_tem_threema(tarefa, partes, alvo, slugs)
    return await gravar_resultados(
        tarefa,
        executada_em=executada_em,
        resultados=[_resultado_da_conta(c, partes) for c in contas],
        slugs=slugs,
    )


# ------------------------------------------------------------------ o Informativo (M-504)


def informativo_repete_a_cobranca(tarefa: Any) -> bool:
    """M-504, "não repetir": quem já recebe a cobrança com as mesmas contas não recebe o
    informativo — Equipes nos dois (cada equipe já recebe a cobrança com as contas dela), ou o
    mesmo usuário nos dois (já recebe a cobrança com todas). Cobrança por Equipes e informativo
    a um usuário: ele recebe o informativo com todas as contas (aqui é False).

    Usuário vazio nos dois (as duas pessoas apagadas: a FK põe NULL) NÃO é o mesmo usuário
    (M-504, revisão de 05/12/2026): o informativo segue para `informar`, que leva "sem usuário
    do informativo" ao sino, como o item 4 do pedido manda."""
    if tarefa.informativo_tipo == INFORMATIVO_EQUIPE:
        return tarefa.cobranca_tipo == COBRANCA_EQUIPE
    if tarefa.informativo_tipo == INFORMATIVO_USUARIO:
        return (
            tarefa.cobranca_tipo == COBRANCA_USUARIO
            and tarefa.informativo_usuario_id is not None
            and tarefa.informativo_usuario_id == tarefa.cobranca_usuario_id
        )
    return False


def _falha_do_informativo(parte: _Parte) -> str | None:
    """Por que a parte do Informativo não chegou a todos (None = chegou): o motivo de ninguém
    receber (como na cobrança) ou quem não recebeu."""
    if parte.para and parte.recebeu and not parte.falhou:
        return None
    if parte.falhou:
        motivo = f"{MOTIVO_FALHOU} para {', '.join(parte.falhou)}"
    else:
        motivo = parte.motivo or MOTIVO_FALHOU
    return f"{motivo} ({parte.detalhe})" if parte.detalhe else motivo


async def _avisar_falha_do_informativo(
    tarefa: TarefaDoDisparo,
    partes: Sequence[_Parte],
    alvo: datetime,
    slugs: Mapping[UUID | None, str | None],
    *,
    cobranca: bool = False,
) -> None:
    """A falha do Informativo vai só ao sino dos administradores (sem Resumo, sem o aviso
    "Escreva a melhoria"), uma vez por tarefa, parte e HORÁRIO, com o motivo e a palavra
    "informativo" (no título e na mensagem). Melhor esforço: o sino nunca derruba o disparo.
    O link do Resumo vai no centro das contas da parte (`_centro_da_parte`, M-501).

    `cobranca` (M-728, a cobrança da Contas, que não grava no Resumo): o mesmo sino, com a palavra
    "cobrança" no lugar de "informativo"."""
    nome = CATALOGO[K.TABELA_PRECOS_TAREFA].nome
    horario = alvo.astimezone(SP_TZ).strftime("%Y%m%d%H%M")
    oque = "cobrança" if cobranca else "informativo"
    for p in partes:
        motivo = _falha_do_informativo(p)
        if motivo is None:
            continue
        departamento = slugs.get(_centro_da_parte(p, tarefa))
        try:
            async with _db.session_scope() as s:
                await emit_alert(
                    s,
                    type=AlertType.GENERIC,
                    severity=AlertSeverity.ERROR,
                    title=f"Threema: {oque} de '{nome}' não chegou",
                    message=f"{oque.capitalize()} não enviad{'a' if cobranca else 'o'}: "
                    f"{motivo}\n{p.texto}",
                    payload={
                        "chave": K.TABELA_PRECOS_TAREFA,
                        "tarefa_id": str(tarefa.id),
                        ("cobranca" if cobranca else "informativo"): True,
                        "link": link_do_resumo(departamento, getattr(tarefa, "area", None)),
                    },
                    dedupe_key=(
                        f"precos_tarefa_{'cobranca' if cobranca else 'informativo'}:"
                        f"{tarefa.id}:{horario}:{p.chave}"
                    ),
                    escopo=ESCOPO_ADM,
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "precos_tarefa_sino_informativo_falhou",
                tarefa=str(tarefa.id),
                erro=type(exc).__name__,
            )


def texto_sem_centro(tarefa: str, linhas: Sequence[str], *, informativo: bool = True) -> str:
    """M-722/M-728: a mensagem da área sem centro: a linha "Informativo, sem cobrança" (só no
    Informativo), a tarefa como na cobrança (`texto_da_cobranca` sem contas), uma linha em branco e,
    no lugar das linhas das contas, as `linhas` da área (Marcas/Redes sociais na Marketing; Centro
    de custo/Agente na Contas)."""
    corpo = texto_da_cobranca(tarefa, [])
    return "\n".join(
        [*([LINHA_INFORMATIVO] if informativo else []), corpo, *([""] if linhas else []), *linhas]
    )


def texto_do_informativo_sem_centro(
    tarefa: str, marcas: Sequence[str], redes: Sequence[str]
) -> str:
    """M-722: a mensagem do Informativo da área sem centro (a Marketing): a linha "Informativo,
    sem cobrança", a tarefa como na cobrança (`texto_da_cobranca` sem contas) e, no lugar das
    linhas das contas, "Marcas: …" e "Redes sociais: …"."""
    linhas = [
        *([f"Marcas: {', '.join(marcas)}"] if marcas else []),
        *([f"Redes sociais: {', '.join(redes)}"] if redes else []),
    ]
    return texto_sem_centro(tarefa, linhas)


async def _texto_da_marketing(session: AsyncSession, tarefa: TarefaDoDisparo) -> str:
    """M-722: o Informativo da Marketing, com as marcas (A–Z) e as redes."""
    nomes = await marcas_por_id(session, tarefa.marca_ids)
    marcas = sorted(
        (nomes[m] for m in dict.fromkeys(tarefa.marca_ids) if m in nomes), key=str.casefold
    )
    # Na ordem das colunas (a gravada pode vir em outra), só as que existem.
    redes = [nome_da_rede(r) for r in redes_da_tarefa(tarefa)]
    return texto_do_informativo_sem_centro(tarefa.tarefa, marcas, redes)


async def _linhas_como_contas(session: AsyncSession, tarefa: TarefaDoDisparo) -> list[str]:
    """As linhas da mensagem no lugar das contas: na Contas, "Centro de custo" e "Agente" (M-728);
    na Valuation e na Compras (M-801), nenhuma (as tarefas delas não têm centro nem Agente)."""
    if tarefa.area == AREA_CONTAS:
        return await linhas_da_contas(session, tarefa)
    return []


async def _informar_sem_centro(tarefa: TarefaDoDisparo, *, alvo: datetime) -> list[_Parte]:
    """M-722: o Informativo da área sem centro (a Marketing): uma mensagem só, ao usuário do
    Informativo (lá não há equipe da conta), com as marcas e as redes; o que não chegou vai ao
    sino dos administradores, como nas outras. Não grava no Resumo. M-728: a Contas, o mesmo, com
    "Centro de custo: …" e "Agente: …" (`linhas_da_contas`)."""
    async with _db.session_scope() as s:
        com_threema = await usuarios_com_threema(s)
        informado = None
        if tarefa.informativo_usuario_id is not None:
            informado = await s.get(User, tarefa.informativo_usuario_id)
        if tarefa.area in AREAS_COMO_CONTAS:
            texto = texto_sem_centro(tarefa.tarefa, await _linhas_como_contas(s, tarefa))
        else:
            texto = await _texto_da_marketing(s, tarefa)
    partes = _partes(
        tarefa,
        [],
        com_threema,
        informado,
        por_usuario=True,
        texto=lambda *_a, **_k: texto,
        motivo_sem_usuario=MOTIVO_SEM_USUARIO_INFORMATIVO,
    )
    for p in partes:
        if p.para:
            await _mandar(p, evento="precos_tarefa_informativo")
    await _avisar_falha_do_informativo(tarefa, partes, alvo, {})
    return partes


async def cobrar_da_contas(tarefa: TarefaDoDisparo, *, alvo: datetime) -> list[_Parte]:
    """M-728: a cobrança "usuario" da Contas — UMA mensagem ao usuário da cobrança: "Tarefa: …" e,
    no lugar das linhas das contas, "Centro de custo: …" (só se houver) e "Agente: …". Não grava
    no Resumo (P7, como a Marketing). O que não chegou (usuário inativo, sem Threema ou apagado,
    envio que falhou) vai ao sino dos administradores, uma vez por horário, com a palavra
    "cobrança" e o link do Gerente da Contas. Quem chama já conferiu o liga/desliga."""
    async with _db.session_scope() as s:
        com_threema = await usuarios_com_threema(s)
        cobrado = None
        if tarefa.cobranca_usuario_id is not None:
            cobrado = await s.get(User, tarefa.cobranca_usuario_id)
        texto = texto_sem_centro(
            tarefa.tarefa, await _linhas_como_contas(s, tarefa), informativo=False
        )
    partes = _partes(
        tarefa,
        [],
        com_threema,
        cobrado,
        por_usuario=True,
        texto=lambda *_a, **_k: texto,
    )
    for p in partes:
        if p.para:
            await _mandar(p)
    await _avisar_falha_do_informativo(tarefa, partes, alvo, {}, cobranca=True)
    return partes


async def _disparar_da_contas(
    tarefa: TarefaDoDisparo, alvo: datetime, out: dict[str, int], envio_ligado: Any
) -> None:
    """M-728: um horário da tarefa da Contas. A cobrança só no tipo "usuario" (`cobrar_da_contas`)
    e o Informativo só no "usuario" (`informar`; o "não repetir" vale); "nenhuma"/"nenhum" não
    mandam nada. Equipe ou "Direto na plataforma" gravados (fora do CHECK) são IGNORADOS: nada vai
    à equipe de vendas. Desligado no Cadastro: nada sai (sem Resumo e sem sino). Nunca grava no
    Resumo. Cada passo que quebra não derruba as outras tarefas."""
    cobra = tarefa.cobranca_tipo == COBRANCA_USUARIO
    informa = tarefa.informativo_tipo == INFORMATIVO_USUARIO and not informativo_repete_a_cobranca(
        tarefa
    )
    fora = (
        tarefa.cobranca_tipo not in COBRANCAS_DA_CONTAS
        or tarefa.informativo_tipo not in INFORMATIVOS_DA_CONTAS
    )
    if fora:
        logger.warning(
            "precos_tarefa_contas_observacao_ignorada",
            tarefa=str(tarefa.id),
            cobranca=tarefa.cobranca_tipo,
            informativo=tarefa.informativo_tipo,
        )
    if not cobra and not informa:
        logger.info("precos_tarefa_sem_cobranca", tarefa=str(tarefa.id), horario=alvo.isoformat())
        return
    try:
        ligado = await envio_ligado()
    except Exception:  # noqa: BLE001 — uma tarefa não derruba as outras
        out["falhas"] += 1
        logger.exception("precos_tarefa_disparo_falhou", tarefa=str(tarefa.id))
        return
    if not ligado:
        out["desligadas"] += 1 if cobra else 0
        logger.info(
            "precos_tarefa_threema_desligado", tarefa=str(tarefa.id), horario=alvo.isoformat()
        )
        return
    if cobra:
        try:
            await cobrar_da_contas(tarefa, alvo=alvo)
            out["cobradas"] += 1
        except Exception:  # noqa: BLE001 — uma tarefa não derruba as outras
            out["falhas"] += 1
            logger.exception("precos_tarefa_disparo_falhou", tarefa=str(tarefa.id))
    if informa:
        try:
            await informar(tarefa, alvo=alvo)
            out["informativos"] += 1
        except Exception:  # noqa: BLE001 — uma tarefa não derruba as outras
            out["falhas"] += 1
            logger.exception("precos_tarefa_informativo_falhou", tarefa=str(tarefa.id))


async def informar(tarefa: TarefaDoDisparo, *, alvo: datetime) -> list[_Parte]:
    """O Informativo de um horário (M-504): manda as mensagens ("equipe": uma por equipe das
    contas; "usuario": uma só, com todas) e leva ao sino dos administradores o que não chegou.
    Não grava linha no Resumo. Tarefa sem nenhuma conta que ainda valha: nada a informar. Quem
    chama já conferiu o liga/desliga e o "não repetir" (`informativo_repete_a_cobranca`).
    Devolve as partes (para o log e os testes). M-722: a área sem centro (a Marketing) tem o
    caminho dela (`_informar_sem_centro`)."""
    if tarefa.area in AREAS_SEM_CENTRO:
        return await _informar_sem_centro(tarefa, alvo=alvo)
    async with _db.session_scope() as s:
        contas = contas_da_tarefa(tarefa, await contas_dos_centros(s, tarefa.centros))
        com_threema = await usuarios_com_threema(s)
        cadastro = await equipes_do_cadastro(s)  # M-943: o Nome das equipes na mensagem
        informado = None
        if (
            tarefa.informativo_tipo == INFORMATIVO_USUARIO
            and tarefa.informativo_usuario_id is not None
        ):
            informado = await s.get(User, tarefa.informativo_usuario_id)
        slugs = await slugs_dos_centros(
            s, [tarefa.segment_id, *tarefa.centros, *(c.segment_id for c in contas)]
        )
    if not contas:
        logger.info("precos_tarefa_informativo_sem_contas", tarefa=str(tarefa.id))
        return []
    partes = _partes_do_informativo(tarefa, contas, com_threema, informado, cadastro)
    for p in partes:
        if p.para:
            await _mandar(p, evento="precos_tarefa_informativo")
    await _avisar_falha_do_informativo(tarefa, partes, alvo, slugs)
    return partes


# ------------------------------------------------------------------ Resumo (M-221 itens 2 e 4)


@dataclass(frozen=True)
class ResultadoDaConta:
    """O que aconteceu com UMA conta num disparo: `ok` (erro "Não") ou não (erro "Sim"), a
    frase do Resumo e, no erro, o detalhe. É o que cada robô de "Direto na plataforma"
    devolve por conta."""

    conta: ContaDaTarefa
    ok: bool
    resumo: str
    detalhe: str | None = None


async def slug_do_departamento(session: AsyncSession, segment_id: UUID | None) -> str | None:
    """O `?dept=` da Tabela de Preços: o slug do departamento (celular, eletro, mala)."""
    if segment_id is None:
        return None
    return (
        await session.execute(select(Segment.slug).where(Segment.id == segment_id))
    ).scalar_one_or_none()


async def slugs_dos_centros(
    session: AsyncSession, ids: Iterable[UUID | None]
) -> dict[UUID | None, str | None]:
    """Centro → o slug do `?dept=` (`slug_do_departamento` de vários, numa leitura só)."""
    lista = list({i for i in ids if i is not None})
    if not lista:
        return {}
    rows = await session.execute(select(Segment.id, Segment.slug).where(Segment.id.in_(lista)))
    return {r.id: r.slug for r in rows}


def link_do_resumo(departamento: str | None, area: str | None = AREA_VENDAS) -> str:
    """O link do sino para o Resumo. Vendas: a sub-aba do centro (`?dept=`), como antes. M-718:
    o das outras áreas leva ao Resumo do Gerente da tela (`gerentes.link_do_resumo`)."""
    if area and area != AREA_VENDAS:
        return gerentes.link_do_resumo(area)
    return f"/pricing/resumo?dept={departamento}" if departamento else "/pricing/resumo"


def _plataforma_do_sino(plataforma: str) -> str:
    """A plataforma como o sino a guarda (a da integração: o ML é 'ml')."""
    return "ml" if plataforma == PricingPlatform.ML.value else plataforma


async def avisar_melhoria(
    session: AsyncSession, linha: PricingTarefaResumo, *, departamento: str | None
) -> int:
    """O aviso "Escreva a melhoria" de uma linha com erro (M-221 item 4), na sessão de quem
    chama. M-823 (Eduardo 12/12/2026: o Gerente inteiro é só do administrador): só
    administradores — o aviso dos administradores (ADM) ou, na área de tela restrita (o Estoque
    e a Pedidos, `gerentes.aviso_so_quem_ve`), um pessoal para cada administrador que abre a
    tela (os do ERP). Até 12/12 ia também a cada um da equipe GRAVADA na linha que via o Resumo
    (`da_equipe_que_veem`), que agora não abre mais o Resumo. Uma vez por erro: a mesma chave
    (`chave_aviso_melhoria`) em todos. Cada aviso num savepoint: nunca levanta nem desfaz a
    linha. Devolve quantos avisos novos entraram."""
    chave = chave_aviso_melhoria(linha.id)
    # M-718: área de tela restrita (o Estoque e a Pedidos, do ERP): só os administradores que
    # abrem a tela, um aviso pessoal para cada. As outras: o sino de todos os administradores.
    # Se a leitura falhar, o sino de todos os administradores, como antes.
    area = linha.area or AREA_VENDAS
    ve = None if area == AREA_VENDAS else gerentes.ve_o_resumo_da_linha(area)
    so_quem_ve = ve is not None and gerentes.aviso_so_quem_ve(area)
    alvos: list[tuple[str, UUID | None]] = []
    try:
        async with session.begin_nested():
            admins = await administradores_que_veem(session, ve) if so_quem_ve and ve else []
        alvos = [(ESCOPO_PESSOAL, u.id) for u in admins] if so_quem_ve else [(ESCOPO_ADM, None)]
    except Exception as exc:  # noqa: BLE001 — sem a lista do ERP, fica o de todos os administradores
        alvos = [(ESCOPO_ADM, None)]
        logger.warning(
            "precos_resumo_aviso_equipe_falhou", resumo=str(linha.id), erro=type(exc).__name__
        )
    novos = 0
    for escopo, user_id in alvos:
        try:
            async with session.begin_nested():
                a = await emit_alert(
                    session,
                    type=AlertType.TABELA_PRECOS_MELHORIA,
                    severity=AlertSeverity.WARNING,
                    title=TITULO_AVISO_MELHORIA,
                    message=(
                        f"{gerentes.no_aviso(area)}"
                        f"{rotulo_plataforma(linha.plataforma)} · {linha.conta} · "
                        f"{tarefa_numa_linha(linha.tarefa)}"
                    ),
                    payload={
                        "resumo_id": str(linha.id),
                        "tarefa_id": str(linha.tarefa_id) if linha.tarefa_id else None,
                        "link": link_do_resumo(departamento, linha.area),
                    },
                    dedupe_key=chave,
                    escopo=escopo,
                    user_id=user_id,
                    plataforma=_plataforma_do_sino(linha.plataforma),
                    conta=linha.conta,
                )
            novos += 1 if a is not None else 0
        except Exception as exc:  # noqa: BLE001 — o aviso nunca desfaz a linha
            logger.warning(
                "precos_resumo_aviso_falhou", resumo=str(linha.id), erro=type(exc).__name__
            )
    return novos


async def gravar_resultados(
    tarefa: Any,
    *,
    executada_em: datetime,
    resultados: Sequence[ResultadoDaConta],
    lote_id: UUID | None = None,
    slugs: Mapping[UUID | None, str | None] | None = None,
) -> list[PricingTarefaResumo]:
    """O ponto de gravação do Resumo (M-221 item 2): uma linha por conta do disparo, com o
    mesmo lote e a mesma hora (`executada_em`), a foto da hora (`linha_do_resumo`) e, na
    linha com erro, o aviso "Escreva a melhoria". É o que a cobrança usa e o que cada robô
    de "Direto na plataforma" vai usar, devolvendo por conta ok/erro e a frase.

    Cada conta numa transação só dela (molde `Rodada` de services/ouvidoria.py, mas por
    conta): a que quebra na gravação fica de fora e não desfaz as outras. `tarefa`: a
    `PricingTarefa` ou a `TarefaDoDisparo`. M-501: o link do aviso vai no centro gravado na
    linha (o da CONTA); `slugs` = centro → slug do `?dept=` já lido (lido do banco se não
    vier). Devolve as linhas gravadas."""
    lote = lote_id or uuid4()
    centros_das_linhas = [
        r.conta.segment_id if r.conta.segment_id is not None else tarefa.segment_id
        for r in resultados
    ]
    if slugs is None or any(c not in slugs for c in centros_das_linhas):
        async with _db.session_scope() as s:
            slugs = {**(slugs or {}), **await slugs_dos_centros(s, centros_das_linhas)}
    gravadas: list[PricingTarefaResumo] = []
    for r in resultados:
        try:
            async with _db.session_scope() as s:
                linha = linha_do_resumo(
                    lote_id=lote,
                    tarefa=tarefa,
                    conta=r.conta,
                    executada_em=executada_em,
                    resumo=r.resumo,
                    erro=not r.ok,
                    erro_detalhe=None if r.ok else r.detalhe,
                )
                s.add(linha)
                await s.flush()
                if linha.erro:
                    await avisar_melhoria(s, linha, departamento=slugs.get(linha.segment_id))
            gravadas.append(linha)
        except Exception:  # noqa: BLE001 — uma conta não desfaz as outras
            logger.exception(
                "precos_resumo_gravar_falhou", tarefa=str(tarefa.id), conta=str(r.conta.id)
            )
    return gravadas
