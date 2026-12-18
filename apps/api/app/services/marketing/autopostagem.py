"""O robô que escolhe o vídeo e a hora sozinho (Eduardo, 24/09/2026).

"tem posts por dia e intervalo, mas onde boto que horas ele começa?"

A pergunta expôs que a seção "Publicação automática" prometia mais do que
entregava: `postagem_max_dia` e `postagem_intervalo_min` eram GUARDA-CORPOS —
recusavam agendamento apertado demais — e nada mais. Quem escolhia o vídeo e a
hora era sempre uma pessoa. As 14 postagens que existiam em produção tinham
todas `origem = manual`.

Este módulo é a peça que faltava. Com a conta configurada (interruptor ligado +
hora de início), ele monta a grade do dia:

    18h de início, intervalo 60, teto 2  →  um às 18h, outro às 19h

REGRA DE ESCOLHA: o criativo aprovado MAIS RECENTE que ainda não saiu naquela
conta. Escolhida pelo Eduardo — "tacamos do mais recente". Continua sendo o
padrão, mas desde 25/09/2026 dá pra passar um vídeo na frente: "eu ia querer
um video mais antigo rodasse antes". O criativo com `fila_posicao` preenchida
fura a fila (o menor primeiro) e só depois vem o resto, do mais recente pro
mais antigo. A ordem mora em `ordem_da_fila()`, que o robô e a tela "Fila do
robô" usam juntos — a tela não pode mostrar uma ordem e o robô seguir outra.

SHOPEE VÍDEO É SORTEIO (Eduardo, 16/11/2026). As lojas de celular (ATLAS,
Atv, Mega — todas Uranyx) tiram do MESMO monte de vídeos aprovados, e um vídeo
só pode sair UMA vez na Shopee, em qualquer loja. Com a fila fixa, todas as
lojas disputavam os mesmos vídeos mais recentes, na mesma ordem, e o acervo
antigo só sairia quando a produção parasse. Lá o robô SORTEIA
(`proximo_criativo`) — sorteio PURO no monte inteiro, por criativo ("randomiza";
`fila_posicao` não vale na Shopee) — e as lojas trocam de vez a cada rodada.
Nas outras redes nada muda.

ELE AGENDA, NÃO PUBLICA. Cria a postagem em `agendado`, que aparece na tela e
dá pra cancelar antes de sair; o publicador que já existe faz o resto. Duas
razões: nada acontece invisível, e a lógica de publicar não vira duas cópias
que divergem — foi exatamente isso que quebrou o modal do TikTok em 23/09.

E ele passa pelo `agendar()` de sempre, com as MESMAS guardas do clique
humano: criativo aprovado, arquivo no disco, conta ativa, teto do dia,
intervalo, nada em voo pro mesmo vídeo. Um robô que pula as guardas do humano
é um robô que publica o que o humano não deixaria.
"""

from __future__ import annotations

import asyncio
import random
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import (
    MarketingCreative,
    MarketingCreativeFile,
    MarketingPostagem,
    RedeSocial,
)
from app.models.marketing_roteiro import TIPO_PRODUTO
from app.services.marketing import shopee_video_anuncio as _anuncio_shopee
from app.services.marketing.postagens import (
    BRT,
    PLATAFORMA_SHOPEE,
    PLATAFORMAS_SUPORTADAS,
    STATUS_OCUPA_CONTA,
    RoboError,
    _espacamento_min,
    _teto_dia,
    agendar,
    motivo_do_arquivo,
)
from app.services.marketing.shopee_video_anuncio import (
    MOTIVOS_DO_VIDEO as MOTIVOS_DO_VIDEO_SHOPEE,
)
from app.services.marketing.shopee_video_anuncio import motivo_do_video_na_loja

logger = structlog.get_logger()

# O sorteio da Shopee Vídeo. `SystemRandom` porque não há semente pra guardar
# nem pra reproduzir: o worker reiniciado não repete a mesma sequência de
# vídeos. Os testes trocam este objeto por um `random.Random(semente)`.
_sorteio: random.Random = random.SystemRandom()

# O minuto de cada hora em que a `rodada` roda: o cron `marketing_autopostagem` do worker lê
# daqui. A vaga das 12:00 sai na rodada das 12:02 e a das 18:40, na das 19:02.
MINUTO_DA_RODADA = 2


def rodada_que_atende(horario: datetime) -> datetime:
    """A primeira rodada do robô que já encontra esta vaga chegada (12:00 → 12:02, 18:40 → 19:02).

    É onde o plantão de aprovação fecha a janela (services/marketing/plantao.py): o que for
    aprovado até ali sai nesta rodada.
    """
    rodada = horario.replace(minute=MINUTO_DA_RODADA, second=0, microsecond=0)
    return rodada if rodada >= horario else rodada + timedelta(hours=1)


async def contas_ligadas(
    session: AsyncSession, *, marca_id: UUID | None = None
) -> list[RedeSocial]:
    """Contas onde o robô tem permissão de publicar sozinho.

    Exige as DUAS coisas: o interruptor ligado E a hora preenchida. O
    interruptor sozinho não basta porque, até hoje, ele significava outra coisa
    ("pode executar o que foi agendado à mão") — e há contas com ele ligado por
    esse motivo. Tratar essas como autorizadas faria o robô começar a publicar
    sozinho no dia do deploy, em conta que ninguém pediu.

    `marca_id` restringe a uma marca (a tela da fila); sem ele, todas (a rodada).
    """
    stmt = select(RedeSocial).where(
        RedeSocial.ativo.is_(True),
        RedeSocial.postagem_auto.is_(True),
        RedeSocial.postagem_hora_inicio.isnot(None),
    )
    if marca_id is not None:
        stmt = stmt.where(RedeSocial.marca_id == marca_id)
    return list((await session.execute(stmt)).scalars().all())


def horarios_do_dia(rede: RedeSocial, settings, *, agora: datetime) -> list[datetime]:
    """A grade de horários de hoje para esta conta.

    18h de início, 60 de intervalo, teto 2 → [18:00, 19:00].

    A grade é do dia CORRENTE em Brasília e não atravessa a meia-noite: o post
    que não coube hoje não vira madrugada de amanhã sozinho. Se a conta pedir
    mais posts do que cabem entre a hora de início e o fim do dia, os que não
    couberem simplesmente não saem — silêncio é melhor que post às 3h.
    """
    hoje = agora.astimezone(BRT).replace(
        hour=int(rede.postagem_hora_inicio or 0), minute=0, second=0, microsecond=0
    )
    passo = timedelta(minutes=max(1, _espacamento_min(rede, settings)))
    grade = []
    for i in range(max(0, _teto_dia(rede, settings))):
        quando = hoje + passo * i
        if quando.date() != hoje.date():
            break
        grade.append(quando)
    return grade


async def _ja_ocupados(session: AsyncSession, rede: RedeSocial, dia: datetime) -> int:
    """Quantos posts esta conta já tem no dia (agendados, em voo ou no ar).

    Conta o que OCUPA a conta, não só o publicado: postagem agendada pelo robô
    de manhã tem que impedir a rodada da tarde de agendar por cima. Cancelado e
    falhou não contam — ali está provado que não saiu.
    """
    ini = dia.astimezone(BRT).replace(hour=0, minute=0, second=0, microsecond=0)
    return (
        await session.execute(
            select(func.count())
            .select_from(MarketingPostagem)
            .where(
                MarketingPostagem.rede_social_id == rede.id,
                MarketingPostagem.status.in_(STATUS_OCUPA_CONTA),
                func.coalesce(
                    MarketingPostagem.agendado_para, MarketingPostagem.publicado_em,
                    MarketingPostagem.created_at,
                )
                >= ini,
                func.coalesce(
                    MarketingPostagem.agendado_para, MarketingPostagem.publicado_em,
                    MarketingPostagem.created_at,
                )
                < ini + timedelta(days=1),
            )
        )
    ).scalar_one()


def ordem_da_fila() -> tuple:
    """A ordem em que o robô tira os vídeos da fila — UMA fonte só.

    Usada por `proximo_criativo` (o robô) e por `fila` (a tela "Fila do
    robô"). Se cada lado tivesse o seu ORDER BY, bastava alguém mexer num pra
    tela prometer um vídeo e o robô postar outro.

      1. `fila_posicao` ASC, NULLS LAST — quem o Eduardo passou na frente sai
         primeiro, o menor antes; NULL é a ordem normal e vem depois de todos.
      2. o criativo mais recente — o "tacamos do mais recente" de sempre.
      3. dentro do criativo, o arquivo mais recente (a linha aceita vários).

    Os `id` no fim só desempatam data igual: sem eles o Postgres pode
    devolver empates em ordem diferente a cada consulta, e a tela e o robô
    discordariam justo no empate. O `id` do criativo antes do arquivo mantém
    os vídeos de uma mesma linha juntos na fila.
    """
    return (
        MarketingCreative.fila_posicao.asc().nulls_last(),
        MarketingCreative.created_at.desc(),
        MarketingCreative.id.desc(),
        MarketingCreativeFile.created_at.desc(),
        MarketingCreativeFile.id.desc(),
    )


def _candidatos(marca_id: UUID) -> list:
    """O que PODE entrar na fila da marca — o robô e a tela usam o mesmo."""
    return [
        MarketingCreative.marca_id == marca_id,
        MarketingCreative.aprovado.is_(True),
        MarketingCreativeFile.file_rel.isnot(None),
        # SÓ VÍDEO. O upload aceita imagem e PDF (a linha do criativo
        # guarda referência, arte, carrossel), e sem este filtro o
        # robô escolheria o JPG mais recente e tentaria publicá-lo
        # como Reel. O modal manual já pré-seleciona vídeo; aqui não
        # havia ninguém pra pré-selecionar.
        MarketingCreativeFile.file_mime.ilike("video/%"),
    ]


def por_sorteio(rede: RedeSocial) -> bool:
    """A conta tira o vídeo por SORTEIO (Shopee Vídeo) em vez da fila fixa.

    Eduardo, 16/11/2026: as lojas de celular da Uranyx dividem o mesmo acervo
    e o vídeo não pode repetir na Shopee — na ordem fixa todas disputavam os
    mesmos vídeos mais recentes. Nas outras redes a fila continua valendo.
    """
    return (rede.plataforma or "").strip().lower() == PLATAFORMA_SHOPEE


def _ja_na_shopee():
    """Condição SQL: o vídeo deste arquivo já está (ou pode estar) em alguma
    conta de Shopee Vídeo — correlacionada com o `MarketingCreativeFile` da
    consulta de fora.

    "Nunca o mesmo vídeo duas vezes na Shopee" (Eduardo, 16/11/2026) vale pra
    TODAS as contas: outra loja, a própria loja e loja já apagada. A regra
    (mesmo arquivo, mesmo `sha256` não vazio ou mesmo CRIATIVO; em voo, no ar,
    em dúvida ou com upload/post feito) mora em `shopee_video_anuncio.
    ja_na_shopee` — a MESMA que a conferência por loja usa, pra o sorteio e o
    `agendar` nunca discordarem. Na PRÓPRIA conta, cancelado/falhou sem upload
    já tiram o criativo inteiro da vez pelo `saiu` do `proximo_criativo`.

    `NOT EXISTS` e não `NOT IN`: com `NOT IN`, um único NULL na subconsulta
    faz a condição valer NULL pra todo mundo e a fila inteira some calada.
    """
    return _anuncio_shopee.ja_na_shopee(
        MarketingCreativeFile.id, MarketingCreativeFile.creative_id, MarketingCreativeFile.sha256
    )


# Recusas da conferência por loja que são do ARQUIVO (outro arquivo do mesmo
# criativo pode servir). As outras (anúncio, SKU, já na Shopee) valem pro
# criativo inteiro: o sorteio passa direto pro próximo criativo.
_MOTIVOS_DO_ARQUIVO_SHOPEE = frozenset(
    {
        _anuncio_shopee.FORA_DA_DURACAO,
        _anuncio_shopee.RESOLUCAO_BAIXA,
        _anuncio_shopee.FORMATO,
        _anuncio_shopee.ILEGIVEL,
        _anuncio_shopee.GRANDE_DEMAIS,
    }
)


async def proximo_criativo(
    session: AsyncSession,
    rede: RedeSocial,
    *,
    excluir: set[UUID] | frozenset[UUID] = frozenset(),
) -> tuple[MarketingCreative, MarketingCreativeFile] | None:
    """O primeiro da fila da marca que ainda não saiu nesta conta.

    Sem ninguém mexer na fila, é o aprovado MAIS RECENTE — "tacamos do mais
    recente", escolha do Eduardo. Consequência que vale saber: um criativo
    novo fura a fila dos antigos, e um vídeo antigo que nunca saiu pode nunca
    sair se a produção não parar. Era exatamente isso que ele queria poder
    contornar (25/09/2026): o criativo com `fila_posicao` sai antes, em
    qualquer conta onde ainda não saiu. Ver `ordem_da_fila()`.

    "Já saiu nesta conta" é por ARQUIVO, não por criativo: a linha do criativo
    aceita vários vídeos, e cada um é uma publicação diferente. E é POR
    CONTA: o vídeo que furou a fila e já saiu no TikTok continua na frente no
    Instagram até sair lá — e no TikTok o robô volta ao mais recente.

    `excluir` são arquivos que a rodada já viu serem recusados NESTA conta
    por motivo do próprio vídeo (ver `MOTIVOS_DO_VIDEO`): pula pro seguinte.

    Na Shopee Vídeo não é "o primeiro": é SORTEIO puro, por criativo, que
    ignora `fila_posicao` (ver `por_sorteio`); lá "já saiu nesta conta" é por
    CRIATIVO (qualquer arquivo dele com postagem nesta loja tira todos) e
    `excluir` tira o criativo inteiro do arquivo recusado.
    """
    if rede.marca_id is None:
        return None
    # QUALQUER postagem deste arquivo nesta conta, em qualquer estado, tira o
    # arquivo da fila do robô. Sem filtro de status DE PROPÓSITO.
    #
    # A tentação é reusar `STATUS_OCUPA_CONTA`, que é a lista do teto diário —
    # e foi o que eu fiz primeiro. Mas ela exclui `cancelado` e `falhou`, com
    # razão (ali está provado que não saiu, então não devem segurar vaga). Pro
    # ROBÔ a pergunta é outra, e as duas respostas divergem justo onde dói:
    #
    #   cancelado  uma PESSOA disse não pra este vídeo nesta conta. Repropor
    #              uma hora depois transforma o "não" dela num "sim"
    #              automático — e no ar não tem desfazer.
    #   falhou     pode ter falhado COM container criado na Meta, ou seja, o
    #              vídeo talvez tenha saído. É exatamente o estado em que o
    #              botão de retentar humano se RECUSA a agir
    #              ("postagem_precisa_conferir_na_meta"), porque retentar ali
    #              duplica o Reel. O robô entraria por uma porta onde essa
    #              guarda não existe.
    #
    # Retomar o que falhou é decisão de gente, no botão de retentar, que sabe
    # conferir a conta antes. O robô só propõe o que nunca foi tentado.
    #
    # Na Shopee Vídeo o "já tentado aqui" é por CRIATIVO (um criativo = um
    # vídeo lá): o "não" que uma pessoa deu à v1 nesta loja vale pra v2, que é
    # o mesmo vídeo. Nas outras redes cada arquivo é uma publicação diferente.
    if por_sorteio(rede):
        saiu = MarketingCreative.id.notin_(
            select(MarketingPostagem.creative_id).where(
                MarketingPostagem.rede_social_id == rede.id
            )
        )
    else:
        saiu = MarketingCreativeFile.id.notin_(
            select(MarketingPostagem.file_id).where(MarketingPostagem.rede_social_id == rede.id)
        )
    filtros = [*_candidatos(rede.marca_id), saiu]
    if excluir and not por_sorteio(rede):
        filtros.append(MarketingCreativeFile.id.notin_(list(excluir)))
    stmt = (
        select(MarketingCreative, MarketingCreativeFile)
        .join(MarketingCreativeFile, MarketingCreativeFile.creative_id == MarketingCreative.id)
        .where(*filtros)
    )
    if por_sorteio(rede):
        # Shopee Vídeo (Eduardo, 16/11/2026): SORTEIO entre os aprovados da
        # marca que nunca saíram na Shopee — em loja NENHUMA (`_ja_na_shopee`).
        # Esse corte vai no SQL, antes das conferências por vídeo: cada uma
        # custa consulta de anúncio e ffprobe, e o acervo já usado só cresce.
        #
        # O monte é a lista INTEIRA (sem `limit`): cortar em 200 pela data e
        # sortear dentro deixaria o vídeo antigo fora do sorteio pra sempre —
        # o vício que o sorteio veio tirar. A ordem do SQL é fixa (criativo
        # pelo id; dentro dele, o arquivo mais novo primeiro), pra o embaralho
        # ser reproduzível com semente nos testes; quem decide é o `_sorteio`
        # (e não `ORDER BY random()`, que não dá pra semear).
        #
        # Sorteio PURO ("randomiza"): `fila_posicao` não vale aqui — nenhum
        # grupo sai antes do resto. E o sorteio é por CRIATIVO, não por
        # arquivo: um criativo = um vídeo na Shopee, e o criativo com três
        # arquivos não pode ter três vezes a chance do de um. Sorteado o
        # criativo, vai o arquivo MAIS NOVO dele que a loja aceita (a versão
        # que substituiu as antigas; a antiga só se a nova não serve, ex.:
        # formato).
        #
        # Boa parte do monte não serve pra ESTA loja (sem anúncio dela, SKU
        # que cai em dois anúncios, formato): sai o primeiro, na ordem
        # sorteada, que a loja aceita — mesma função que o `agendar` roda,
        # então não há dois critérios. Pular um por rodada esbarraria no teto
        # de pulos (`MAX_PULOS_POR_CONTA`) antes de chegar a um vídeo bom.
        linhas = (
            await session.execute(
                stmt.where(~_ja_na_shopee()).order_by(
                    MarketingCreative.id,
                    MarketingCreativeFile.created_at.desc(),
                    MarketingCreativeFile.id.desc(),
                )
            )
        ).all()
        # O `excluir` da rodada (o `agendar` recusou um arquivo por motivo do
        # vídeo — legenda, outra marca…) tira o CRIATIVO inteiro da vez: o
        # arquivo antigo dele seria a mesma recusa, e ainda ganharia outra
        # chance no sorteio.
        fora = {c.id for c, f in linhas if f.id in excluir}
        por_criativo: dict[UUID, list[tuple[MarketingCreative, MarketingCreativeFile]]] = {}
        for c, f in linhas:
            if c.id not in fora:
                por_criativo.setdefault(c.id, []).append((c, f))
        monte = list(por_criativo.values())
        _sorteio.shuffle(monte)
        for arquivos in monte:
            for criativo, arquivo in arquivos:  # do mais novo pro mais antigo
                if motivo_do_arquivo(arquivo):
                    continue
                motivo = await motivo_do_video_na_loja(session, criativo, arquivo, rede)
                if motivo is None:
                    return criativo, arquivo
                if motivo not in _MOTIVOS_DO_ARQUIVO_SHOPEE:
                    break  # vale pro criativo inteiro: próximo sorteado
        return None
    linha = (await session.execute(stmt.order_by(*ordem_da_fila()).limit(1))).first()
    return (linha[0], linha[1]) if linha else None


@dataclass
class ItemFila:
    criativo: MarketingCreative
    arquivo: MarketingCreativeFile
    # As contas onde este vídeo AINDA não saiu (nem foi tentado).
    pendente_em: list[RedeSocial]
    # Por que o robô vai PULAR este arquivo em toda conta ("arquivo_sumiu",
    # "sem_arquivo"), ou None. A posição continua a dele — quem decide tirar
    # da fila é gente —, mas a tela avisa em vez de prometer um vídeo que
    # não vai sair.
    bloqueado: str | None = None


async def contas_da_fila(session: AsyncSession, marca_id: UUID) -> list[RedeSocial]:
    """As contas contra as quais a fila da marca é medida.

    As do robô, quando existem — é a fila DELE. Sem nenhuma conta com o robô
    ligado, caem as contas ativas das plataformas que o robô sabe publicar:
    a marca que ainda não ligou o robô também precisa ver e arrumar a fila
    ANTES de ligar, senão o primeiro dia sai na ordem que ninguém escolheu.
    """
    contas = await contas_ligadas(session, marca_id=marca_id)
    if not contas:
        contas = list(
            (
                await session.execute(
                    select(RedeSocial).where(
                        RedeSocial.marca_id == marca_id,
                        RedeSocial.ativo.is_(True),
                        RedeSocial.plataforma.in_(PLATAFORMAS_SUPORTADAS),
                    )
                )
            )
            .scalars()
            .all()
        )
    return sorted(contas, key=lambda r: (r.plataforma, (r.conta or "").lower(), str(r.id)))


async def fila(
    session: AsyncSession, marca_id: UUID, *, so_priorizados: bool = False
) -> list[ItemFila]:
    """A fila do robô para a marca, na ordem em que ele vai tirar.

    Um item por ARQUIVO de vídeo que ainda não saiu em pelo menos uma das
    `contas_da_fila`. Mesmos candidatos e mesma ordem do `proximo_criativo`;
    "já saiu" também igual — qualquer postagem, em qualquer estado (na conta
    de Shopee, de qualquer arquivo do mesmo criativo).

    Conta de Shopee Vídeo não segue esta ordem (nem `fila_posicao`): lá é
    sorteio puro (`por_sorteio`), e a conta aparece em `pendente_em` como
    "pode ser sorteado aqui" — o monte do sorteio, sem posição. A tela marca
    essas contas como sorteio.

    `so_priorizados` corta nos que furaram a fila: é o que a listagem precisa
    pra numerar o selo "#n na fila" sem carregar a fila inteira.
    """
    contas = await contas_da_fila(session, marca_id)
    if not contas:
        return []
    stmt = (
        select(MarketingCreative, MarketingCreativeFile)
        .join(MarketingCreativeFile, MarketingCreativeFile.creative_id == MarketingCreative.id)
        .where(*_candidatos(marca_id))
        .order_by(*ordem_da_fila())
    )
    if so_priorizados:
        stmt = stmt.where(MarketingCreative.fila_posicao.isnot(None))
    linhas = (await session.execute(stmt)).all()
    if not linhas:
        return []
    saiu = {
        (fid, rid)
        for fid, rid in (
            await session.execute(
                select(MarketingPostagem.file_id, MarketingPostagem.rede_social_id).where(
                    MarketingPostagem.rede_social_id.in_([c.id for c in contas]),
                    MarketingPostagem.file_id.in_([f.id for _c, f in linhas]),
                )
            )
        ).all()
    }
    # Na conta de Shopee o "já saiu" é por CRIATIVO, como no `proximo_criativo`:
    # a linha de qualquer arquivo dele nesta loja tira TODOS os arquivos dele
    # da espera dela.
    lojas_shopee = [c.id for c in contas if por_sorteio(c)]
    saiu_criativo: set[tuple[UUID, UUID]] = set()
    if lojas_shopee:
        saiu_criativo = set(
            (
                await session.execute(
                    select(MarketingPostagem.creative_id, MarketingPostagem.rede_social_id).where(
                        MarketingPostagem.rede_social_id.in_(lojas_shopee),
                        MarketingPostagem.creative_id.in_(list({c.id for c, _f in linhas})),
                    )
                )
            )
            .tuples()
            .all()
        )
    tem_shopee = bool(lojas_shopee)
    # O vídeo que já está numa loja da Shopee (qualquer uma, ou o mesmo
    # conteúdo em outro arquivo) não espera mais loja NENHUMA da Shopee: é a
    # mesma condição que tira o arquivo do sorteio do robô (`_ja_na_shopee`).
    # Sem ela a tela seguiria prometendo pra ATLAS o vídeo que já saiu na Atv.
    na_shopee: set[UUID] = set()
    if tem_shopee:
        na_shopee = set(
            (
                await session.execute(
                    select(MarketingCreativeFile.id).where(
                        MarketingCreativeFile.id.in_([f.id for _c, f in linhas]),
                        _ja_na_shopee(),
                    )
                )
            )
            .scalars()
            .all()
        )
        # O ffprobe de cada arquivo ANTES do laço, 4 de cada vez: o resultado
        # fica no cache do `sondar_video` (por caminho+tamanho+mtime), e o
        # laço abaixo só lê de lá. Sem isto a primeira carga da tela rodaria
        # um ffprobe por vídeo, um atrás do outro.
        trava = asyncio.Semaphore(4)

        async def _sonda(arquivo: MarketingCreativeFile) -> None:
            async with trava:
                await _anuncio_shopee.sondar_video(_anuncio_shopee.caminho_do_arquivo(arquivo))

        await asyncio.gather(
            *(_sonda(f) for _c, f in linhas if (f.file_rel or "").strip() and f.id not in na_shopee)
        )
    itens = []
    # (criativo, conta de Shopee) que já têm o arquivo que o sorteio levaria.
    shopee_com_arquivo: set[tuple[UUID, UUID]] = set()
    for criativo, arquivo in linhas:
        bloqueado = motivo_do_arquivo(arquivo)
        pendente = []
        for c in contas:
            if (arquivo.id, c.id) in saiu:
                continue
            if not por_sorteio(c):
                pendente.append(c)
                continue
            # Conta de Shopee Vídeo só "espera" o vídeo que a loja dela aceita
            # — anúncio com estoque E o formato: é a MESMA conferência do robô
            # (`proximo_criativo`). Sem o formato aqui, o vídeo que o robô
            # pula voltava pra "Fila do robô" como pendente na Shopee — a
            # promessa falsa que esta tela existe pra não fazer. E, como o
            # sorteio é por criativo e leva o arquivo MAIS NOVO que serve, só
            # esse arquivo espera a loja: a versão antiga não aparece como se
            # também fosse sair (dentro do criativo a fila já vem do mais novo).
            if (
                arquivo.id in na_shopee
                or (criativo.id, c.id) in saiu_criativo
                or (criativo.id, c.id) in shopee_com_arquivo
            ):
                continue
            if await motivo_do_video_na_loja(session, criativo, arquivo, c) is None:
                pendente.append(c)
                if not bloqueado:  # o robô pula o que sumiu do disco
                    shopee_com_arquivo.add((criativo.id, c.id))
        if pendente:
            itens.append(ItemFila(criativo, arquivo, pendente, bloqueado))
    return itens


def posicoes_efetivas(itens: list[ItemFila]) -> dict[UUID, int]:
    """criativo → 1, 2, 3… entre os que furaram a fila E ainda têm onde sair.

    O número gravado em `fila_posicao` é só chave de ordem: o vídeo que furou
    a fila e já saiu em todas as contas continua com o número dele no banco.
    Mostrar esse número cru deixava o selo "#1 na fila" num vídeo que saiu
    semana passada — e o de verdade aparecia como "#2". A tela recebe a
    posição que o robô de fato vai seguir.

    Só conta quem ainda espera conta de fila FIXA: o sorteio da Shopee ignora
    a prioridade, e o vídeo que só falta sair na Shopee não "vem antes" de
    ninguém — numerá-lo empurraria o #1 de verdade pra #2 de novo.
    """
    out: dict[UUID, int] = {}
    for it in itens:
        if it.criativo.fila_posicao is None or it.criativo.id in out:
            continue
        if any(not por_sorteio(c) for c in it.pendente_em):
            out[it.criativo.id] = len(out) + 1
    return out


# Recusas do `agendar()` que dizem respeito AO VÍDEO, não à conta: outro vídeo
# pode sair na mesma vaga. `sem_legenda` e `legenda_template_invalido` entram
# porque a legenda pode vir do próprio criativo (ou do produto dele) — mas
# também podem ser da marca inteira (biblioteca vazia ou variação quebrada), e
# aí TODO vídeo seria recusado: por isso o teto de pulos abaixo.
MOTIVOS_DO_VIDEO = frozenset({
    "sem_arquivo",
    "arquivo_sumiu",
    "sem_legenda",
    "legenda_template_invalido",
    "video_ja_usado_em_outra_marca",
    # Shopee Vídeo (08/10/2026): sem anúncio na loja, só kit, sem estoque,
    # SKU ambíguo, duração/resolução/codec, o vídeo já numa outra loja.
    *MOTIVOS_DO_VIDEO_SHOPEE,
})
# Quantos vídeos recusados a rodada pula numa conta antes de desistir dela.
# Sem teto, uma marca sem legenda cadastrada faria a rodada tentar a fila
# inteira, vídeo por vídeo, a cada passada.
MAX_PULOS_POR_CONTA = 5


def _opcoes_do_robo(rede: RedeSocial, criativo: MarketingCreative) -> dict[str, bool]:
    """No Instagram, o tipo do vídeo decide se o Reel entra na grade do perfil.

    Eduardo, 03/11/2026 (Charlots e Uranyx, as contas de Instagram no
    automático): vídeo de PRODUTO vai também para o feed; HISTÓRIA fica só na
    aba Reels (`share_to_feed=false`). O tipo vem da ideia que o vídeo cumpre
    (`tipo_conteudo`, migration 0444) e, sem tipo, é história.
    Só Instagram: nas outras redes a opção não existe e viajaria morta.
    """
    if (rede.plataforma or "").strip().lower() == "instagram":
        return {"share_to_feed": criativo.tipo_conteudo == TIPO_PRODUTO}
    return {}


def _vez_das_contas(contas: list[RedeSocial]) -> list[RedeSocial]:
    """A ordem da rodada: as contas de Shopee Vídeo trocam de lugar ENTRE SI.

    As lojas da Shopee tiram do MESMO monte e o vídeo que uma pega some do
    sorteio das outras (`_ja_na_shopee`). Na mesma ordem toda rodada, a
    primeira loja teria sempre a primeira escolha — e, com poucos vídeos que
    servem em mais de uma loja, as últimas ficariam sem nada. Sorteada a vez,
    ninguém é sempre o primeiro.

    As outras contas ficam exatamente onde estavam: na fila fixa, cada conta
    tem o seu "já saiu", e a ordem entre elas não muda o que cada uma pega.
    A ordem por id ANTES do embaralho só deixa o sorteio reproduzível com
    semente (testes) — `contas_ligadas` não tem ORDER BY.
    """
    shopee = sorted((c for c in contas if por_sorteio(c)), key=lambda c: str(c.id))
    if len(shopee) < 2:
        return contas
    _sorteio.shuffle(shopee)
    vez = iter(shopee)
    return [next(vez) if por_sorteio(c) else c for c in contas]


async def rodada(session: AsyncSession, *, agora: datetime | None = None) -> dict[str, int]:
    """Uma passada: agenda o que couber na grade de hoje de cada conta."""
    agora = agora or datetime.now(UTC)
    settings = get_settings()
    r = {"contas": 0, "agendadas": 0, "sem_criativo": 0, "recusadas": 0}

    for rede in _vez_das_contas(await contas_ligadas(session)):
        r["contas"] += 1
        # Quais vagas da grade de hoje JÁ CHEGARAM — todas, sem janela.
        agora_brt = agora.astimezone(BRT)
        chegaram = [h for h in horarios_do_dia(rede, settings, agora=agora) if h <= agora_brt]
        if not chegaram:
            continue
        # As que chegaram mas ainda não foram preenchidas. A grade é
        # sequencial: os `ocupados` primeiros horários são os que já saíram,
        # então a próxima vaga livre é a de índice `ocupados`.
        #
        # A PRIMEIRA versão disto filtrava a grade pela janela de atraso ANTES
        # de subtrair os ocupados — e com a configuração real do Eduardo (12h e
        # 19h, intervalo de 7 horas) o post das 19h nunca saía. Às 19h a vaga
        # das 12h já estava fora da janela de 6h, sobrava só a das 19h, e ela
        # era subtraída do post das 12h: 1 − 1 = 0. Com intervalo curto as
        # duas vagas cabem na janela e o erro não aparece — por isso os testes
        # passavam. Pego por simulação do dia inteiro antes de ligar.
        ocupados = await _ja_ocupados(session, rede, agora)
        livres = chegaram[ocupados:]
        # E só as que chegaram HÁ POUCO. O teto de atraso é o mesmo do
        # promotor de agendadas: preencher "8" às 20h não pode despejar os
        # posts das 08h, 09h… nos minutos seguintes, fora da janela que a
        # pessoa acabou de escolher.
        piso = agora_brt - timedelta(minutes=settings.marketing_postagem_atraso_max_min)
        cabem = len([h for h in livres if h >= piso])
        agendadas_aqui = 0
        pulados: set[UUID] = set()
        while agendadas_aqui < cabem:
            achado = await proximo_criativo(session, rede, excluir=pulados)
            if achado is None:
                r["sem_criativo"] += 1
                break
            criativo, arquivo = achado
            # Guardado antes: a recusa `postagem_em_voo` vem de um rollback,
            # que expira os objetos da sessão.
            arquivo_id = arquivo.id
            try:
                # Sem `agendado_para`: publica no próximo ciclo. O horário da
                # grade já passou — marcar hora no passado seria pedir pro
                # promotor tratar como atraso e mandar pra `revisar`.
                await agendar(
                    session,
                    creative=criativo,
                    file=arquivo,
                    redes=[rede],
                    opcoes=_opcoes_do_robo(rede, criativo),
                    user_id=None,
                    # Ele se IDENTIFICA, em vez de deixar o agendar() deduzir
                    # pela hora. Sem isto ele passava por clique humano e as
                    # guardas que existem só pro robô não disparavam — a pior
                    # delas, `sem_legenda`, deixava sair Reel sem legenda.
                    automatico=True,
                    # E a postagem nasce marcada como dele: é por `origem` que
                    # o publicador decide reexaminar o interruptor na hora de
                    # publicar. Gravada como `manual`, desligar não segurava.
                    origem="robo",
                )
                r["agendadas"] += 1
                agendadas_aqui += 1
            except RoboError as e:
                # As guardas do humano valendo pro robô: teto, intervalo, vídeo
                # em voo. Não é erro — é o sistema funcionando.
                logger.info(
                    "autopostagem_recusada",
                    conta=rede.conta,
                    motivo=str(e),
                    file=str(arquivo_id),
                )
                r["recusadas"] += 1
                # Recusa que é DO VÍDEO (sumiu do disco, sem legenda…) pula só
                # ele nesta conta e tenta o seguinte. Com `break` aqui, o vídeo
                # que alguém passou na frente e sumiu do disco travava a conta
                # pra sempre: `fila_posicao` o devolve primeiro toda rodada, ao
                # contrário do "mais recente", que um vídeo novo desbanca.
                # Recusa da CONTA (teto, intervalo, token…) para a conta.
                if e.code in MOTIVOS_DO_VIDEO and len(pulados) < MAX_PULOS_POR_CONTA:
                    pulados.add(arquivo_id)
                    continue
                break
    if any(r.values()):
        logger.info("autopostagem_rodada", **r)
    return r
