"""O plantão de aprovação: o robô de postagem não fica sem vídeo no horário.

Marco, 16/12/2026: "todo 12 e 19 ele posta um vídeo, só que às vezes tem algum problema de
aprovação que acaba esquecendo [...] se até umas 11:45 ninguém aprovou um vídeo lá em marketing ele
vai lá e aprova 1 para cada marca, uranyx e charlots, e às 18:45 ali também".

"Ele" é o gerente de marketing do OpenBot. Medido em produção no mesmo dia: a fila da Charlots
estava vazia em todas as redes, o segundo horário dela quase nunca saía e em 4 dos 21 dias
anteriores não saiu vídeo nenhum. As rotas estão em routers/marketing_plantao.py.

O QUE O SERVIDOR GARANTE, sem depender de o agente lembrar:

1. SÓ QUANDO FALTA. O plantão só aprova se alguma conta automática da marca ficaria sem vídeo no
   próximo horário da grade. Quem diz isso é o próprio robô (`autopostagem.horarios_do_dia`,
   `_ja_ocupados`, `proximo_criativo`): as duas respostas não têm como divergir. Se uma pessoa já
   aprovou um vídeo que ainda não saiu, a fila tem vídeo e o plantão não aprova.
2. SÓ PERTO DO HORÁRIO. Marco, 18/12/2026: "só fazer essa parada de aprovação caso seja umas
   11:50 assim, né, 11:45". A janela abre `marketing_plantao_abre_min` minutos antes do horário
   (antes disso quem escolhe é gente) e fecha na rodada do robô que atende aquela vaga: 11:40 a
   12:01 e 18:20 a 19:01. Não há tabela de horários aqui: a vaga vem da grade do robô e o fim da
   janela, do minuto em que ele roda.
3. UM POR MARCA EM CADA HORÁRIO. Aprovado um, a fila deixa de estar vazia e o segundo pedido é
   recusado. Se o vídeo aprovado sair da fila sem ir ao ar (postagem cancelada ou que falhou), o
   registro da aprovação ainda recusa um segundo no mesmo horário. Dois pedidos ao mesmo tempo
   esperam um pelo outro (trava do banco por marca).
4. SÓ O QUE ESTÁ PENDENTE. O que uma pessoa recusou continua recusado; o que já foi aprovado não
   é tocado. A linha é travada antes da decisão: a recusa de uma pessoa no mesmo instante vale.
5. É A MESMA APROVAÇÃO DA TELA. Quem aprova é `marketing_creatives.decidir`, com as mesmas
   exigências (código do produto, pasta no MEGA) e o mesmo envio. Não existe um segundo caminho
   de aprovar.
6. FICA DITO. Cada aprovação fica no Histórico como "Plantão do OpenBot (<gerente>)", com o
   horário, a nota e o motivo que o agente mandou, gravada na MESMA transação da aprovação (sem
   registro, não aprova). A linha recebe o recado "Aprovado pelo plantão do OpenBot [...]", com a
   nota e o motivo, para quem abrir Marketing › Criativos ver por que o vídeo foi aprovado.
7. A LEITURA E A APROVAÇÃO SÃO A MESMA PERGUNTA. `estado_da_marca` responde "a vaga está vazia? a
   janela está aberta? o plantão já aprovou nela?" sem gravar nada; a rota de aprovar chama a
   mesma função de novo, com a marca travada.

Desligado por padrão: sem nome em `MARKETING_PLANTAO_GERENTES`, ninguém aprova por aqui.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import structlog
from fastapi import HTTPException
from sqlalchemy import and_, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.historico import nomes as nomes_do_historico
from app.historico.contexto import MARCAR_TRANSACAO
from app.historico.leitura import congelar
from app.historico.mascara import limpar_texto
from app.models import (
    GerenteAgente,
    HistoricoAlteracao,
    HistoricoEvento,
    Marca,
    MarketingCreative,
    MarketingCreativeFile,
    MarketingLegendaModelo,
    MarketingPersonagem,
    MarketingPostagem,
    MarketingPostagemMetrica,
    MarketingRoteiro,
    RedeSocial,
)
from app.models.marketing_postagem import STATUS_PUBLICADO
from app.models.marketing_roteiro import MarketingRoteiroPersonagem
from app.services import gerente_porta
from app.services.marketing import autopostagem
from app.services.marketing.postagens import BRT, motivo_do_arquivo

logger = structlog.get_logger()

# Por que a marca pode ou não receber uma aprovação do plantão agora.
FALTA_VIDEO = "falta_video"
FILA_TEM_VIDEO = "fila_tem_video"
FORA_DA_JANELA = "fora_da_janela"
JA_APROVOU = "ja_aprovou_neste_horario"
SEM_HORARIO = "sem_horario_hoje"
SEM_CONTA = "sem_conta_automatica"

MAX_CANDIDATOS = 40
TEXTO_DO_ROTEIRO = 4000  # letras do roteiro que vão junto do candidato
TITULO_MAX = 200

# O registro no Histórico. O endereço fica gravado em cada evento e é por ele que o plantão sabe
# que já aprovou naquele horário: se a rota mudar de lugar, o valor daqui continua o mesmo.
ROTA_APROVAR = "/api/marketing/plantao/aprovar"
ACAO = "aprovou vídeo pelo plantão de marketing"
VIA = "gerente"  # o mesmo `via` do gerente da API toda (services/gerente_api.VIA)
# Quem aparece no Histórico e na linha. No OpenBot quem julga é um agente juiz e quem chama o
# DaVinci é o gerente de marketing, com a senha dele: o nome do gerente vai junto.
NOME_DO_PLANTAO = "Plantão do OpenBot"


def _agora() -> datetime:
    """A hora do servidor (os testes trocam esta função para escolher o horário)."""
    return datetime.now(UTC)


def _lista(bruto: str | None) -> list[str]:
    return [p.strip().lower() for p in (bruto or "").split(",") if p.strip()]


def gerentes_do_plantao() -> set[str]:
    """Os nomes (os do cadastro dos gerentes do OpenBot) de quem pode aprovar. Vazio = ninguém."""
    return set(_lista(get_settings().marketing_plantao_gerentes))


def slugs_do_plantao() -> list[str]:
    return _lista(get_settings().marketing_plantao_marcas)


def pode_aprovar(nome_do_gerente: str) -> bool:
    return (nome_do_gerente or "").strip().lower() in gerentes_do_plantao()


async def marcas_do_plantao(session: AsyncSession) -> list[Marca]:
    slugs = slugs_do_plantao()
    if not slugs:
        return []
    marcas = (
        (await session.execute(select(Marca).where(func.lower(Marca.slug).in_(slugs))))
        .scalars()
        .all()
    )
    return sorted(marcas, key=lambda m: slugs.index((m.slug or "").lower()))


async def marca_do_plantao(session: AsyncSession, qual: str) -> Marca | None:
    """Pelo slug ou pelo nome de exibição (a Charlots tem o slug `poofy`)."""
    alvo = (qual or "").strip().lower()
    if not alvo:
        return None
    for m in await marcas_do_plantao(session):
        if alvo in ((m.slug or "").lower(), (m.nome or "").strip().lower(), str(m.id)):
            return m
    return None


# ------------------------------------------------------------------ a vaga e a janela


@dataclass
class Conta:
    rede: RedeSocial
    # A vaga do plantão nesta conta: a que está com a janela aberta agora; sem nenhuma, a próxima
    # a abrir (ou a última que passou).
    horario: datetime | None
    janela_aberta: bool
    tem_video: bool | None  # o robô tem o que postar nesta conta (None: sorteio, não se pergunta)
    por_sorteio: bool  # Shopee Vídeo: não conta para "falta vídeo"

    @property
    def falta(self) -> bool:
        return self.horario is not None and self.tem_video is False and not self.por_sorteio


@dataclass
class Estado:
    marca: Marca
    contas: list[Conta] = field(default_factory=list)
    horario: datetime | None = None  # a vaga da grade do robô (12:00, 18:40)
    abre: datetime | None = None  # a janela abre aqui...
    rodada: datetime | None = None  # ...e fecha quando o robô roda para esta vaga (12:02, 19:02)
    vaga_vazia: bool = False  # alguma conta automática ficaria sem vídeo neste horário
    janela_aberta: bool = False
    motivo: str = SEM_CONTA

    @property
    def pode(self) -> bool:
        return self.motivo == FALTA_VIDEO


def janela_da_vaga(horario: datetime) -> tuple[datetime, datetime]:
    """(abre, rodada): de `marketing_plantao_abre_min` antes do horário até a rodada do robô que
    atende a vaga, sem incluí-la. Com o robô no minuto 2: 12:00 → 11:40 a 12:01; 18:40 → 18:20 a
    19:01. Os horários vêm da grade do robô (`horarios_do_dia`) e do minuto da rodada dele
    (`autopostagem.MINUTO_DA_RODADA`): não há outra tabela de horários."""
    antes = timedelta(minutes=max(0, get_settings().marketing_plantao_abre_min))
    return horario - antes, autopostagem.rodada_que_atende(horario)


def _aberta(horario: datetime, agora: datetime) -> bool:
    abre, rodada = janela_da_vaga(horario)
    return abre <= agora < rodada


def _vagas_livres(grade: list[datetime], ocupados: int, agora: datetime, atraso: timedelta):
    """As vagas de hoje que o robô ainda preencheria (a mesma conta de `rodada`).

    A grade é sequencial: os `ocupados` primeiros horários já saíram. Das livres, a que venceu há
    mais que o atraso tolerado o robô não preenche mais.
    """
    piso = agora - atraso
    return [h for h in grade[ocupados:] if h >= piso]


def _vaga_do_plantao(livres: list[datetime], agora: datetime) -> tuple[datetime | None, bool]:
    """(a vaga, a janela dela está aberta): a que está na janela agora; sem nenhuma, a próxima a
    abrir, para a resposta dizer quando; sem nenhuma, a última que passou."""
    for h in livres:
        if _aberta(h, agora):
            return h, True
    proxima = next((h for h in livres if agora < janela_da_vaga(h)[0]), None)
    return proxima or (livres[-1] if livres else None), False


async def _tem_o_que_postar(session: AsyncSession, rede: RedeSocial) -> bool:
    """A VAGA ESTÁ PREENCHIDA nesta conta: o robô tem vídeo aprovado esperando para sair nela.

    Marco, 18/12/2026: o plantão só aprova se "nenhum vídeo tenha sido aprovado pra postagem
    ainda". A leitura é a do robô, não "alguém clicou em aprovar hoje": conta o aprovado, de
    qualquer dia, que ainda não saiu nesta conta (`proximo_criativo`, com os `_candidatos` e o "já
    saiu" dele). Se o certo virar "ninguém aprovou hoje", a troca é só nesta função.

    Como a `rodada`, pula o vídeo que sumiu do disco e tenta o seguinte, até
    `MAX_PULOS_POR_CONTA`: aprovado que o robô não consegue postar não segura o plantão. As outras
    recusas do robô (legenda, vídeo usado em outra marca) só aparecem quando ele agenda, e aqui
    não são previstas.
    """
    pulados: set[UUID] = set()
    while True:
        achado = await autopostagem.proximo_criativo(session, rede, excluir=pulados)
        if achado is None:
            return False
        if motivo_do_arquivo(achado[1]) is None:
            return True
        if len(pulados) >= autopostagem.MAX_PULOS_POR_CONTA:
            return False
        pulados.add(achado[1].id)


async def estado_da_marca(
    session: AsyncSession, marca: Marca, *, agora: datetime | None = None
) -> Estado:
    """A pergunta do plantão, só de leitura: a vaga desta marca está vazia agora, e a janela está
    aberta? A rota de aprovar faz a mesma pergunta de novo, com a marca travada."""
    agora = (agora or _agora()).astimezone(BRT)
    settings = get_settings()
    atraso = timedelta(minutes=settings.marketing_postagem_atraso_max_min)
    est = Estado(marca=marca)
    for rede in await autopostagem.contas_ligadas(session, marca_id=marca.id):
        sorteio = autopostagem.por_sorteio(rede)
        grade = autopostagem.horarios_do_dia(rede, settings, agora=agora)
        ocupados = await autopostagem._ja_ocupados(session, rede, agora)
        horario, aberta = _vaga_do_plantao(_vagas_livres(grade, ocupados, agora, atraso), agora)
        est.contas.append(
            Conta(
                rede=rede,
                horario=horario,
                janela_aberta=aberta,
                # A conta de sorteio (Shopee Vídeo) não entra na pergunta: lá o próximo vídeo
                # custa conferência de anúncio e ffprobe por candidato, e a resposta não é usada.
                tem_video=None if sorteio else await _tem_o_que_postar(session, rede),
                por_sorteio=sorteio,
            )
        )
    est.contas.sort(key=lambda c: ((c.rede.plataforma or ""), (c.rede.conta or "")))
    contam = [c for c in est.contas if not c.por_sorteio]
    if not contam:
        est.motivo = SEM_CONTA
        return est
    em_jogo = [c for c in contam if c.horario is not None]
    if not em_jogo:
        est.motivo = SEM_HORARIO
        return est
    faltando = [c for c in em_jogo if c.falta]
    abertas = [c for c in faltando if c.janela_aberta]
    # O horário da resposta: o da conta sem vídeo com a janela aberta; sem nenhuma, o mais cedo
    # entre as sem vídeo; sem nenhuma, o mais cedo em jogo (só para dizer qual é o próximo).
    est.horario = min(c.horario for c in (abertas or faltando or em_jogo))
    est.abre, est.rodada = janela_da_vaga(est.horario)
    est.vaga_vazia = bool(faltando)
    est.janela_aberta = _aberta(est.horario, agora)
    if not faltando:
        est.motivo = FILA_TEM_VIDEO
    elif not abertas:
        est.motivo = FORA_DA_JANELA
    elif await ja_aprovou_no_horario(session, marca.id, est.horario):
        est.motivo = JA_APROVOU
    else:
        est.motivo = FALTA_VIDEO
    return est


async def estado(session: AsyncSession, *, agora: datetime | None = None) -> list[Estado]:
    agora = agora or _agora()
    return [
        await estado_da_marca(session, m, agora=agora) for m in await marcas_do_plantao(session)
    ]


def _hora(quando: datetime | None) -> str | None:
    return quando.isoformat() if quando else None


def frase(est: Estado) -> str:
    """O motivo em uma frase, para o relatório do agente."""
    if est.horario is None or est.abre is None or est.rodada is None:
        return {
            SEM_HORARIO: "Hoje o robô não tem mais horário para preencher nesta marca.",
        }.get(est.motivo, "A marca não tem conta com a publicação automática ligada.")
    vaga = f"{est.horario:%H:%M}"
    janela = f"das {est.abre:%H:%M} até a rodada do robô, às {est.rodada:%H:%M}"
    return {
        FALTA_VIDEO: f"Falta vídeo para o horário das {vaga}; o plantão pode aprovar {janela}.",
        FILA_TEM_VIDEO: "Não precisa: já há vídeo aprovado esperando para sair.",
        FORA_DA_JANELA: f"Fora da janela: o horário das {vaga} só aceita aprovação {janela}.",
        JA_APROVOU: f"O plantão já aprovou um vídeo desta marca para o horário das {vaga}.",
    }[est.motivo]


def estado_out(est: Estado, pendentes_da_marca: int) -> dict[str, Any]:
    return {
        "marca": est.marca.nome,
        "slug": est.marca.slug,
        # Tudo junto: a vaga está vazia, a janela está aberta e o plantão ainda não aprovou nela.
        "pode": est.pode,
        "motivo": est.motivo,
        "frase": frase(est),
        "vaga_vazia": est.vaga_vazia,
        "janela_aberta": est.janela_aberta,
        "horario": _hora(est.horario),
        "abre": _hora(est.abre),
        "rodada_do_robo": _hora(est.rodada),
        "pendentes": pendentes_da_marca,
        "contas": [
            {
                "plataforma": c.rede.plataforma,
                "conta": c.rede.conta,
                "horario": _hora(c.horario),
                "tem_video": c.tem_video,
                "por_sorteio": c.por_sorteio,
            }
            for c in est.contas
        ],
    }


# ------------------------------------------------------------------ os pendentes


def _com_video():
    return (
        select(MarketingCreativeFile.creative_id)
        .where(MarketingCreativeFile.file_mime.ilike("video/%"))
        .distinct()
    )


def _pendente_da_marca(marca_id: UUID) -> list:
    """O WHERE do candidato, num lugar só: a lista, a contagem, os bytes e a aprovação usam este."""
    return [
        MarketingCreative.marca_id == marca_id,
        MarketingCreative.aprovado.is_(None),
        MarketingCreative.id.in_(_com_video()),
    ]


async def pendentes(session: AsyncSession, marca_id: UUID) -> int:
    """Quantas linhas da marca esperam decisão e têm vídeo."""
    return (
        await session.execute(
            select(func.count())
            .select_from(MarketingCreative)
            .where(*_pendente_da_marca(marca_id))
        )
    ).scalar_one()


def videos_de(row: MarketingCreative) -> list[MarketingCreativeFile]:
    return [f for f in row.files if (f.file_mime or "").lower().startswith("video/")]


async def _tem_legenda(session: AsyncSession, marca_id: UUID) -> bool:
    return (
        await session.execute(
            select(MarketingLegendaModelo.id)
            .where(
                MarketingLegendaModelo.marca_id == marca_id,
                MarketingLegendaModelo.ativo.is_(True),
            )
            .limit(1)
        )
    ).first() is not None


async def impedimentos(
    session: AsyncSession, row: MarketingCreative, *, marca_tem_legenda: bool | None = None
) -> list[str]:
    """O que faria a aprovação falhar ou o robô pular o vídeo. Vazio = pode.

    As exigências da aprovação vêm de `marketing_creatives.exigencias_do_envio` (a própria função
    que a aprovação roda); as do robô, de `postagens.motivo_do_arquivo` e da legenda
    (`sem_legenda`). Conferidas ANTES de o agente gastar tempo assistindo.
    """
    # Aqui dentro: o router de criativos carrega os serviços de marketing ao ser importado.
    from app.routers.marketing_creatives import exigencias_do_envio

    achados: list[str] = []
    propria = (get_settings().marketing_plantao_equipe_propria or "").strip().lower()
    if propria and (row.equipe or "").strip().lower() == propria:
        # Quem fez o vídeo não é quem aprova: o que esta equipe entregou espera uma pessoa.
        achados.append("video_da_propria_equipe")
    videos = videos_de(row)
    if not videos:
        achados.append("sem_video")
    elif len(videos) > 1:
        # A aprovação é da linha inteira e o robô posta um arquivo por vaga: com dois vídeos na
        # linha sairia também o que o juiz não assistiu, nas vagas seguintes. Fica para pessoa.
        achados.append("mais_de_um_video")
    for motivo in dict.fromkeys(filter(None, map(motivo_do_arquivo, videos))):
        achados.append(motivo)
    if row.pushed_at is None:  # já enviado ao MEGA uma vez: a aprovação só devolve o V
        try:
            await exigencias_do_envio(session, row)
        except HTTPException as e:
            codigo = e.detail.get("code") if isinstance(e.detail, dict) else None
            if codigo and codigo not in achados:
                achados.append(codigo)
    if marca_tem_legenda is None and row.marca_id is not None:
        marca_tem_legenda = await _tem_legenda(session, row.marca_id)
    if not (row.legenda or "").strip() and not marca_tem_legenda:
        achados.append("sem_legenda")
    return achados


async def _elenco(session: AsyncSession, roteiro_ids: list[UUID]) -> dict[UUID, list[str]]:
    if not roteiro_ids:
        return {}
    linhas = (
        await session.execute(
            select(MarketingRoteiroPersonagem.roteiro_id, MarketingPersonagem.nome)
            .join(
                MarketingPersonagem,
                MarketingPersonagem.id == MarketingRoteiroPersonagem.personagem_id,
            )
            .where(MarketingRoteiroPersonagem.roteiro_id.in_(roteiro_ids))
            .order_by(MarketingPersonagem.nome)
        )
    ).all()
    elenco: dict[UUID, list[str]] = {}
    for roteiro_id, nome in linhas:
        elenco.setdefault(roteiro_id, []).append(nome)
    return elenco


def _arquivo_out(row: MarketingCreative, f: MarketingCreativeFile) -> dict[str, Any]:
    # `file_rel` fica de fora: é caminho no disco do servidor.
    return {
        "id": str(f.id),
        "nome": f.file_name,
        "mime": f.file_mime,
        "tamanho": f.file_size,
        "sha256": f.sha256,
        "duracao_s": float(f.duracao_s) if f.duracao_s is not None else None,
        "largura": f.largura,
        "altura": f.altura,
        "ia_modelo": f.ia_modelo,
        "enviado_em": f.created_at.isoformat() if f.created_at else None,
        # Onde baixar para assistir, com a mesma senha.
        "baixar": f"/api/marketing/plantao/pendentes/{row.id}/arquivo/{f.id}",
    }


def _texto(valor: str | None, limite: int) -> str | None:
    # Quem lê é um programa de fora: o texto livre sai mascarado e cortado, como na porta dos
    # gerentes. `campos=False`: roteiro é instrução ("cena: ..."), não "campo: valor" de pessoa.
    return gerente_porta.texto_livre(valor, limite, campos=False)


async def candidatos(
    session: AsyncSession,
    marca: Marca,
    *,
    limite: int = 12,
    offset: int = 0,
    antigos_primeiro: bool = False,
) -> dict[str, Any]:
    """Os vídeos da marca que esperam decisão, de TODAS as equipes. Do mais novo para o mais
    antigo (ou o contrário, com `antigos_primeiro`)."""
    limite = max(1, min(MAX_CANDIDATOS, limite))
    offset = max(0, offset)
    data = MarketingCreative.created_at
    linhas = (
        (
            await session.execute(
                select(MarketingCreative)
                .where(*_pendente_da_marca(marca.id))
                .order_by(data.asc() if antigos_primeiro else data.desc(), MarketingCreative.id)
                .limit(limite)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    elenco = await _elenco(session, [r.roteiro_id for r in linhas if r.roteiro_id])
    tem_legenda = await _tem_legenda(session, marca.id)
    agora = datetime.now(UTC)
    itens = []
    for row in linhas:
        roteiro = row.roteiro_ref
        impede = await impedimentos(session, row, marca_tem_legenda=tem_legenda)
        idade = (agora - row.created_at).total_seconds() if row.created_at else None
        itens.append(
            {
                "id": str(row.id),
                "titulo": _texto((roteiro.titulo if roteiro else None) or row.modelo, TITULO_MAX),
                "equipe": row.equipe,
                "tipo_conteudo": row.tipo_conteudo,
                "sku": row.sku,
                "enviado_em": row.created_at.isoformat() if row.created_at else None,
                "idade_horas": round(idade / 3600, 1) if idade is not None else None,
                "dias_esperando": int(idade // 86400) if idade is not None else None,
                "personagens": elenco.get(row.roteiro_id, []) if row.roteiro_id else [],
                "roteiro": {
                    "id": str(roteiro.id),
                    "titulo": _texto(roteiro.titulo, TITULO_MAX),
                    "texto": _texto(roteiro.texto or "", TEXTO_DO_ROTEIRO),
                    "cortado": len(roteiro.texto or "") > TEXTO_DO_ROTEIRO,
                }
                if roteiro
                else None,
                "videos": [_arquivo_out(row, f) for f in videos_de(row)],
                "pode": not impede,
                "impedimentos": impede,
            }
        )
    return {
        "marca": marca.nome,
        "slug": marca.slug,
        "pendentes": await pendentes(session, marca.id),
        "offset": offset,
        "itens": itens,
    }


async def candidato(
    session: AsyncSession, creative_id: UUID, *, travar: bool = False
) -> tuple[MarketingCreative, Marca] | None:
    """A linha pendente de uma marca do plantão, com o MESMO WHERE da lista; None para todo o
    resto (aprovada, recusada, sem vídeo, de outra marca, inexistente).

    `travar`: lê de novo do banco e segura a linha até o fim da transação. A decisão que uma
    pessoa gravou um instante antes aparece aqui, e a que ela gravar depois espera e vale.
    """
    marcas = {m.id: m for m in await marcas_do_plantao(session)}
    if not marcas:
        return None
    consulta = select(MarketingCreative).where(
        MarketingCreative.id == creative_id,
        MarketingCreative.marca_id.in_(marcas),
        MarketingCreative.aprovado.is_(None),
        MarketingCreative.id.in_(_com_video()),
    )
    if travar:
        consulta = consulta.with_for_update(of=MarketingCreative).execution_options(
            populate_existing=True
        )
    row = (await session.execute(consulta)).scalar_one_or_none()
    return (row, marcas[row.marca_id]) if row is not None else None


# ------------------------------------------------------------------ a aprovação e o registro


async def travar_marca(session: AsyncSession, marca_id: UUID) -> bool:
    """Um pedido de aprovação por marca de cada vez; solta no commit (o da própria aprovação).

    Não espera: a aprovação segura a trava enquanto o vídeo sobe para o MEGA, e pedidos repetidos
    parados nela ocupariam as conexões do banco. Quem chega com a marca ocupada recebe False.
    """
    return bool(
        (
            await session.execute(
                text("SELECT pg_try_advisory_xact_lock(hashtext(:chave))"),
                {"chave": f"mkt_plantao:{marca_id}"},
            )
        ).scalar()
    )


async def ja_aprovou_no_horario(session: AsyncSession, marca_id: UUID, horario: datetime) -> bool:
    """O plantão já aprovou um vídeo desta marca para este horário (pelo registro no Histórico).

    Quase sempre a fila responde antes (`fila_tem_video`). Isto cobre o vídeo aprovado que saiu
    da fila sem ir ao ar (postagem cancelada por uma pessoa, ou que falhou): o plantão não põe
    outro no lugar dele; quem decide é gente.
    """
    return (
        await session.execute(
            select(HistoricoEvento.id)
            .where(
                # Só para a consulta andar pelo índice de data; o horário é de hoje.
                HistoricoEvento.criado_em >= horario - timedelta(days=1),
                HistoricoEvento.rota == ROTA_APROVAR,
                HistoricoEvento.status == 200,
                HistoricoEvento.corpo["marca_id"].astext == str(marca_id),
                HistoricoEvento.corpo["horario"].astext == horario.isoformat(),
            )
            .limit(1)
        )
    ).first() is not None


def _nota(nota: float) -> str:
    return f"{nota:g}".replace(".", ",")


def quem(agente: GerenteAgente) -> str:
    """O nome com que a aprovação aparece: o plantão, e o gerente que chamou com a senha dele."""
    return f"{NOME_DO_PLANTAO} ({agente.nome})"


def recado(horario: datetime, nota: float, motivo: str) -> str:
    """O que fica escrito na linha, para quem abre Marketing › Criativos ver quem aprovou e por
    quê. É o recado da aprovação de sempre: a equipe que fez o vídeo também lê no portal dela,
    então o motivo tem de falar só deste vídeo."""
    return (
        f"Aprovado pelo plantão do OpenBot para o horário das {horario:%H:%M}. "
        f"Nota {_nota(nota)}. {limpar_texto(motivo)}"
    )


async def abrir_registro(
    session: AsyncSession,
    *,
    req_id: UUID,
    agente: GerenteAgente,
    row: MarketingCreative,
    marca: Marca,
    horario: datetime,
    motivo: str,
    nota: float,
    ip: str | None = None,
) -> None:
    """O evento do Histórico, na transação da aprovação: os dois são gravados juntos ou nenhum.

    Daqui até o commit o gatilho do Histórico guarda o antes e o depois de cada linha mudada.
    Quem aparece é o plantão (`quem`), sem `ator_id`, como o "Sistema" de `historico/sistema.py`:
    a aprovação não é de uma pessoa do cadastro, nem quando o gerente que chamou tem usuário.
    `historico_alteracao.ator_id` não tem chave estrangeira e recebe o id do gerente.
    """
    await session.execute(MARCAR_TRANSACAO, {"ator": str(agente.id), "req": str(req_id)})
    session.add(
        HistoricoEvento(
            req_id=req_id,
            ator_id=None,
            ator_nome=quem(agente),
            via=VIA,
            metodo="POST",
            rota=ROTA_APROVAR,
            caminho=ROTA_APROVAR,
            tela=nomes_do_historico.tela_da_api(ROTA_APROVAR),
            acao=ACAO,
            status=200,
            ip=ip,
            corpo={
                "_motivo_do_gerente": limpar_texto(motivo),
                "nota": nota,
                "gerente": agente.nome,
                "creative_id": str(row.id),
                "marca": marca.slug,
                "marca_id": str(marca.id),
                "horario": horario.isoformat(),
            },
            n_alteracoes=0,
        )
    )


async def fechar_registro(session: AsyncSession, req_id: UUID) -> None:
    """Depois do commit da aprovação: quantas linhas mudaram e o nome delas, para a busca do
    Histórico. Se falhar, o evento (quem, quando, por quê) já está gravado."""
    try:
        evento = (
            await session.execute(select(HistoricoEvento).where(HistoricoEvento.req_id == req_id))
        ).scalar_one_or_none()
        if evento is None:
            return
        evento.n_alteracoes = (
            await session.execute(
                select(func.count())
                .select_from(HistoricoAlteracao)
                .where(HistoricoAlteracao.req_id == req_id)
            )
        ).scalar_one()
        evento.itens_texto = await congelar(session, req_id) or None
        await session.commit()
    except Exception as e:  # noqa: BLE001 - o Histórico nunca derruba o pedido
        await session.rollback()
        logger.warning("plantao_registro_incompleto", erro=type(e).__name__, req=str(req_id))


async def proximo_em(session: AsyncSession, est: Estado, creative_id: UUID) -> list[str]:
    """As contas em que o vídeo aprovado é o próximo que o robô vai postar."""
    contas = []
    for c in est.contas:
        if c.por_sorteio:
            continue
        achado = await autopostagem.proximo_criativo(session, c.rede)
        if achado is not None and achado[0].id == creative_id:
            contas.append(f"{c.rede.plataforma}:{c.rede.conta}")
    return contas


# ------------------------------------------------------------------ o que cada vídeo rendeu


async def desempenho(
    session: AsyncSession, marca: Marca, *, dias: int = 30, limite: int = 200
) -> dict[str, Any]:
    """O resultado de cada vídeo postado da marca, por criativo e por conta: o último retrato
    lido das métricas (números acumulados), a data da postagem e a idade do vídeo na leitura.

    Marco, 18/12/2026: "tem que aprender, continuar evoluindo, ver o que dá certo". Só lê: os
    números são os que o coletor de métricas já grava, um retrato por dia por postagem. Rede que
    não entrega um número (o Instagram sem a permissão de insights) vem com ele vazio.
    """
    desde = datetime.now(UTC) - timedelta(days=dias)
    m = MarketingPostagemMetrica
    ultimo = (
        select(m.postagem_id, func.max(m.dia).label("dia"))
        .where(m.erro.is_(None))
        .group_by(m.postagem_id)
        .subquery()
    )
    linhas = (
        await session.execute(
            select(MarketingPostagem, MarketingCreative, MarketingRoteiro.titulo, m)
            .join(MarketingCreative, MarketingCreative.id == MarketingPostagem.creative_id)
            .outerjoin(MarketingRoteiro, MarketingRoteiro.id == MarketingCreative.roteiro_id)
            .outerjoin(ultimo, ultimo.c.postagem_id == MarketingPostagem.id)
            .outerjoin(m, and_(m.postagem_id == MarketingPostagem.id, m.dia == ultimo.c.dia))
            .where(
                MarketingCreative.marca_id == marca.id,
                MarketingPostagem.status == STATUS_PUBLICADO,
                MarketingPostagem.publicado_em >= desde,
            )
            .order_by(MarketingPostagem.publicado_em.desc(), MarketingPostagem.id)
            .limit(max(1, min(500, limite)))
        )
    ).all()
    itens = []
    for post, criativo, titulo, metrica in linhas:
        lido = metrica.lido_em if metrica is not None else None
        idade = (lido - post.publicado_em).total_seconds() if lido and post.publicado_em else None
        itens.append(
            {
                "creative_id": str(criativo.id),
                "arquivo_id": str(post.file_id),
                "titulo": _texto(titulo or criativo.modelo, TITULO_MAX),
                "sku": criativo.sku,
                "equipe": criativo.equipe,
                "tipo_conteudo": criativo.tipo_conteudo,
                "plataforma": post.plataforma,
                "conta": post.conta,
                "publicado_em": _hora(post.publicado_em),
                "link": gerente_porta.link_publico(post.post_url),
                "lido_em": _hora(lido),
                "idade_horas": round(idade / 3600, 1) if idade is not None else None,
                **{
                    campo: getattr(metrica, campo) if metrica is not None else None
                    for campo in (
                        "views",
                        "curtidas",
                        "comentarios",
                        "compartilhamentos",
                        "salvamentos",
                        "alcance",
                    )
                },
            }
        )
    return {"marca": marca.nome, "slug": marca.slug, "dias": dias, "postagens": itens}
