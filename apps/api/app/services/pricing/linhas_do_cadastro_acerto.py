"""M-526 item 7 (06/12/2026) — a linha da tela Vendas se acerta sozinha pelo cadastro.

Pedido do dono (05/12/2026): "Não teremos mais a criação de produtos isolados. Os produtos vão sair
apenas da tabela de estoque." Depois da carga (scripts/vendas_linhas_carga_m526), a linha se acerta
sozinha quando muda Vendas, Situação, Descrição, Produto modelo, Custo, Condição, Categoria de
venda, Centro de custo ou Composição, o custo de um Composto "Kit N" (o cost_kitN acompanha), ou o
produto é criado/excluído. A linha mantém o id enquanto tiver códigos; o código que vai para linha
nova sai no Histórico com "de onde veio".

A MESMA REGRA da carga (services/pricing/linhas_do_cadastro: `agrupar` + `planejar`), lida do
mesmo jeito (services/pricing/linhas_do_cadastro_leitura). O acerto é IDEMPOTENTE: com o cadastro
igual às linhas, não grava nada. Como boa parte do cadastro mora no ERP (SQLite) e não avisa o
Postgres, ele roda:
  (a) logo depois das gravações do DaVinci que mudam esses campos (PUT /api/produto-regras/{sku}
      com um dos CAMPOS_DA_LINHA → `pedir`: um job na fila da tela, `vendas_linhas_acerto`, uns
      segundos depois, um só para a rajada de cliques);
  (b) a cada 5 min no worker (cron `vendas_linhas_ciclo` desde a M-549: a queima de estoque e,
      logo depois, este acerto), que pega também o que mudou no ERP.

O QUE ELE NUNCA FAZ SOZINHO (fica como está e vira pendência — `ultimo`, para a tela e o registro):
  * desativar linha protegida (anúncio ativo, preço fixado ou cartão da Conferência) — menos a da
    queima de estoque (M-549 item 7): a linha cujos números foram todos desligados pela regra da
    queima (services/vendas_queima, a marca produto_regras.vendas_desligado_pelo_sistema_em) é
    desativada mesmo protegida, e volta (o mesmo id) quando a regra os religa;
  * resolver "número com mais de uma Descrição": as linhas ligadas a ele ficam como estão
    (linhas_do_cadastro.plano_do_acerto).
Além disso: reativa (o mesmo id) a linha que ficou sem códigos e foi desativada, quando os códigos
dela voltam (`planejar(reativar=True)`); nunca apaga linha.

SÓ DEPOIS DA CARGA: `ligadas` = existe a cópia da carga (pricing_products_backup_m526_*) e o último
passo nela foi um --gravar, não um --desfazer. Antes disso (e depois de um --desfazer) o acerto não
faz nada e a criação manual de linha (POST/import/DELETE de /api/pricing/products e o robô de kits
de mala) continua como era — a mesma marca liga e desliga as três coisas juntas.

GRAVAR (só quando há o que mudar), numa transação: trava do acerto (advisory, uma volta por vez;
a carga e o desfazer também pegam), trava as linhas (FOR UPDATE) e relê — mudou desde a leitura:
nada grava (a próxima volta refaz); depois grava como a carga (reaproveitada/reativada = o mesmo
id, com os dados dela; nova, com o que herda da linha de origem — preço de catálogo, certificado,
EAN, pasta do MEGA…, linhas_do_cadastro.HERDADOS; desativada), com um evento do Histórico por
linha, como sistema.
"""

# ruff: noqa: S608 — o SQL montado só usa o schema da configuração e o nome da cópia conferido por
# regex, nunca texto de fora.

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import structlog
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.historico import sistema as historico_sistema
from app.models import PricingGarantiaPrazo, PricingProduct, ProdutoRegra
from app.services.pricing import linhas_do_cadastro as ldc
from app.services.pricing import linhas_do_cadastro_leitura as leitura

logger = structlog.get_logger()

PREFIXO_COPIA = "pricing_products_backup_m526_"
_COPIA = re.compile(re.escape(PREFIXO_COPIA) + r"\d{8}")
# A trava (pg_advisory_xact_lock(hashtext(TRAVA))) que põe uma gravação de linhas por vez: o
# acerto, a carga e o desfazer da carga.
TRAVA = "vendas_linhas_do_cadastro_m526"
ESPERA_TRAVA = "10s"

# Itens 8 e 9: a recusa da criação manual (rotas e robô de kits de mala).
CODE_SEM_CRIACAO = "linhas_do_cadastro"
MSG_SEM_CRIACAO = "As linhas de Vendas nascem do cadastro do produto (Estoque › Produtos 2)."
# Item 9 (kits só leitura): depois da carga, o PATCH da linha (grade da tela Vendas e sub-aba
# Produtos) recusa (409, a mesma recusa) MUDAR o que vem do cadastro — o acerto desfaria em até 5
# minutos. O mesmo valor que já está gravado passa (não é mudança); o resto da linha (Catálogo,
# EAN, MEGA, Garantia…) continua livre.
CAMPOS_SO_DO_CADASTRO = (
    "sku",
    "name",
    "segment_id",
    "is_active",
    *(f"cost_kit{k}" for k in ldc.KITS),
)


def campos_do_cadastro_que_mudam(pedido: dict, gravado: object) -> list[str]:
    """Os campos de CAMPOS_SO_DO_CADASTRO que o PATCH (`pedido`, já com o segment_id resolvido)
    muda na linha `gravado` (cost_kit em centavos: 640 = 640,00). PURA."""
    out = []
    for c in CAMPOS_SO_DO_CADASTRO:
        if c not in pedido:
            continue
        novo, atual = pedido[c], getattr(gravado, c)
        igual = (
            ldc.centavos(novo) == ldc.centavos(atual) if c.startswith("cost_kit") else novo == atual
        )
        if not igual:
            out.append(c)
    return out


MOTIVO = "Acerto da linha de Vendas pelo cadastro (M-526)"
# Quem mudou o prazo na vigência da garantia (pricing_garantia_prazo) quando foi a carga, o
# desfazer ou o acerto sozinho (como o "Sistema (certificado do produto)" das Certificações).
ROTULO_GARANTIA = "Sistema (cadastro do produto)"

# O job (fila da tela e cron do worker) e o pedido depois de uma gravação no cadastro.
JOB = "vendas_linhas_acerto"
JOB_ID_PEDIDO = "vendas_linhas_acerto_pedido"
ESPERA_PEDIDO = timedelta(seconds=15)
# Os campos do PUT /api/produto-regras/{sku} que mudam a linha (Descrição = o título limpo, que
# tira a Cor e a Condição do nome; o resto, a regra do item 1 e a Garantia do item 4).
CAMPOS_DA_LINHA = frozenset(
    {
        "vendas",
        "centro_custo_id",
        "categoria_venda_id",
        "produto_modelo_id",
        "composicao_id",
        "condicao_ids",
        "condicao_marcar",
        "condicao_desmarcar",
        "cor_id",
        "garantia_meses",
    }
)

# O resultado da última volta, para a tela (sub-aba Produtos) e o registro. Redis: um dia.
CHAVE_ULTIMO = "vendas:linhas_acerto:ultimo"
VALIDADE_ULTIMO_S = 24 * 3600

# Situação da volta.
DESLIGADO = "desligado"  # a carga não foi gravada (ou foi desfeita): nada roda
ERP_FORA = "erp_fora"  # o CSV do ERP não veio: tenta na próxima volta
OCUPADO = "ocupado"  # outra gravação de linhas em andamento
MUDOU = "mudou"  # as linhas mudaram entre a leitura e a trava: a próxima volta refaz
PARADO = "parado"  # chave única/ordem: nada gravado (pendência)
EM_DIA = "em_dia"  # nada a mudar
ACERTADO = "acertado"  # gravou


@dataclass
class ResultadoAcerto:
    situacao: str
    feito: Counter = field(default_factory=Counter)
    pendencias: list[str] = field(default_factory=list)
    em: datetime = field(default_factory=lambda: datetime.now(UTC))

    def como_dict(self) -> dict:
        return {
            "situacao": self.situacao,
            "feito": dict(self.feito),
            "pendencias": list(self.pendencias),
            "em": self.em.isoformat(),
        }


def _q(nome: str) -> str:
    return '"' + nome.replace('"', '""') + '"'


async def ligadas(session: AsyncSession) -> bool:
    """A carga da M-526 está gravada (e não desfeita)? O último passo nas cópias
    pricing_products_backup_m526_* foi um --gravar (linha com ação, guardada depois do último
    desfazer). Só leitura."""
    schema = get_settings().database_schema
    nomes = (
        await session.execute(
            text(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = :s "
                "AND table_name LIKE :p"
            ),
            {"s": schema, "p": PREFIXO_COPIA + "%"},
        )
    ).scalars()
    gravado: datetime | None = None
    desfeito: datetime | None = None
    for nome in nomes:
        if not _COPIA.fullmatch(nome):
            continue
        g, d = (
            await session.execute(
                text(
                    "SELECT max(guardado_em) FILTER (WHERE acao <> ''), max(desfeito_em) "
                    f"FROM {_q(schema)}.{_q(nome)}"
                )
            )
        ).one()
        if g is not None and (gravado is None or g > gravado):
            gravado = g
        if d is not None and (desfeito is None or d > desfeito):
            desfeito = d
    return gravado is not None and (desfeito is None or gravado > desfeito)


async def registrar_garantia(
    session: AsyncSession, linha_id: UUID, antes: int | None, depois: int | None
) -> bool:
    """A mudança do prazo da garantia de uma linha QUE JÁ EXISTIA vira uma vigência
    (pricing_garantia_prazo), como o PATCH da tela faz (services/garantia_prazo: "o caminho único
    de toda mudança do prazo"). Sem ela, a redução nunca valeria (o valor da linha fora da última
    vigência "vale desde agora" a cada conta) e, na linha sem vigência, valeria desde sempre
    (encurtaria garantias já vendidas). O recálculo das garantias fica com a volta diária
    (garantia_prazo.aplicar_prazos). Linha nova não precisa (nasce com o prazo). NÃO commita."""
    if antes == depois:
        return False
    await session.execute(
        PricingGarantiaPrazo.__table__.insert().values(
            pricing_product_id=linha_id,
            meses=depois,
            meses_anterior=antes,
            user_id=None,
            user_nome=ROTULO_GARANTIA,
        )
    )
    return True


# --------------------------------------------------------------- o acerto


def _acao_historico(m: ldc.Mudanca, plano: ldc.Plano | None = None) -> str:
    veio = ldc.texto_veio_de(m)
    if m.juntada_em and plano is not None and m.acao in (ldc.DESATIVAR, ldc.REDUZIR):
        # M-584 item 4: "juntada em <id> (Produto modelo saiu da regra)".
        return f"{MOTIVO}: {ldc.texto_juntada(m, plano)}"
    if m.acao == ldc.CRIAR:
        base = f"{MOTIVO}: linha nova"
    elif m.acao == ldc.DESATIVAR:
        if ldc.MOTIVO_QUEIMA in m.motivos:
            # M-549 item 7: a proteção não segura a linha da queima de estoque.
            outros = [x for x in m.motivos if x != ldc.MOTIVO_QUEIMA]
            mesmo = f"; mesmo com {'; '.join(outros)}" if outros else ""
            return f"{MOTIVO}: linha desativada ({ldc.MOTIVO_QUEIMA}{mesmo})"
        return f"{MOTIVO}: linha desativada (nenhum produto do cadastro ficou nela)"
    elif m.linha is not None and not m.linha.ativa:
        base = f"{MOTIVO}: linha reativada"
    else:
        return f"{MOTIVO}: {veio}" if veio else MOTIVO
    return f"{base}; {veio}" if veio else base


def _relevantes(
    anuncios: Sequence[tuple[UUID, str, str | None, str]], codigos: set[str]
) -> list[tuple[UUID, str, str | None, str]]:
    """Os anúncios que PODEM casar com estes códigos: o mesmo começo (antes do 1º "." ou "+").
    Todo casamento (sku_match) compara pelo menos esse pedaço; o resto nem é testado."""

    def _comeco(s: str) -> str:
        return s.strip().lower().split("+", 1)[0].split(".", 1)[0]

    comecos = {_comeco(c) for c in codigos}
    return [a for a in anuncios if _comeco(a[3]) in comecos]


async def _protecoes(
    session: AsyncSession, candidatas: Sequence[ldc.LinhaHoje]
) -> dict[UUID, list[str]]:
    """As proteções (anúncio ativo, preço fixado, cartão da Conferência) das linhas que ficariam
    sem grupo — só quando há alguma: a leitura dos anúncios é a mais pesada."""
    lt = await leitura.ler_tudo(session)
    codigos = {c for linha in candidatas for c in linha.codigos}
    lt.anuncios = _relevantes(lt.anuncios, codigos)
    motivos = await leitura.ler_protecoes(session, lt, leitura.anuncios_antes(lt))
    ids = {linha.id for linha in candidatas}
    return {k: v for k, v in motivos.items() if k in ids}


async def numeros_da_queima(session: AsyncSession) -> set[str]:
    """M-549: os números com o Vendas desligado pela regra da queima de estoque (a marca)."""
    return set(
        (
            await session.execute(
                select(ProdutoRegra.sku_base).where(
                    ProdutoRegra.vendas.is_(False),
                    ProdutoRegra.vendas_desligado_pelo_sistema_em.is_not(None),
                )
            )
        ).scalars()
    )


async def planejar(
    session: AsyncSession,
    produtos: Sequence[leitura.ProdutoErp],
    *,
    juntar: bool | None = None,
) -> tuple[ldc.Plano, list[str], list[ldc.LinhaHoje], dict]:
    """Lê (só leitura) e aplica a regra: (plano do acerto, pendências, linhas lidas, raiz_de).
    `juntar` (M-584): sem ele, a chave vendas_linhas_sem_produto_modelo; a simulação da M-584
    (scripts/vendas_linhas_carga_m526 --m584) passa True com a chave desligada."""
    raiz_de, _, _ = await leitura.segmentos(session)
    linhas, _ = await leitura.ler_linhas(session, raiz_de)
    # M-584: com a chave ligada, o Produto modelo sai da regra (itens 1, 3, 4 e 6).
    if juntar is None:
        juntar = bool(get_settings().vendas_linhas_sem_produto_modelo)
    resultado = ldc.agrupar(await leitura.carregar_codigos(session, produtos), sem_modelo=juntar)
    plano = ldc.planejar(resultado, linhas, reativar=True, juntar=juntar)
    sem_grupo = [m.linha for m in plano.com(ldc.DESATIVAR) if m.linha is not None]
    if sem_grupo:
        protecoes = await _protecoes(session, sem_grupo)
        # M-549 item 7: a linha da queima de estoque sai mesmo protegida.
        liberadas = ldc.linhas_da_queima(plano, await numeros_da_queima(session))
        plano = ldc.planejar(
            resultado,
            linhas,
            protecoes=protecoes,
            reativar=True,
            liberadas=liberadas,
            juntar=juntar,
        )
    acerto, pendencias = ldc.plano_do_acerto(plano)
    if juntar:
        # M-584 item 5: o que a linha que sai tem diferente da que fica (no log do acerto e no
        # Histórico dela).
        await leitura.preencher_diferencas(session, acerto)
        pendencias += ldc.diferencas_das_juntadas(acerto)
    return acerto, pendencias, linhas, raiz_de


async def _gravar(
    session: AsyncSession, plano: ldc.Plano, linhas: Sequence[ldc.LinhaHoje]
) -> Counter:
    donos = ldc.dono_por_departamento(linhas)
    t = PricingProduct.__table__
    feito: Counter = Counter()
    for m in ldc.ordem_de_gravar(plano):
        req_id = uuid4()
        await historico_sistema.marcar(session, req_id)
        if m.acao == ldc.CRIAR:
            dono = donos.get(m.departamento)
            if dono is None:
                raise ValueError(f"sem dono para a linha nova de {m.departamento}")
            novo_id = uuid4()
            # department vazio (NULL, como o POST da tela e a carga).
            await session.execute(t.insert().values(id=novo_id, user_id=dono, **m.novos))
            m.chave_nova = str(novo_id)
            metodo, rota = "POST", "/api/pricing/products"
            chave = ldc.CRIAR
        else:
            assert m.linha is not None
            await session.execute(
                t.update().where(t.c.id == m.linha.id).values(**m.novos, updated_at=func.now())
            )
            if "garantia_meses" in m.novos and await registrar_garantia(
                session, m.linha.id, m.linha.garantia_meses, m.novos["garantia_meses"]
            ):
                feito["vigências da garantia"] += 1
            metodo, rota = "PATCH", f"/api/pricing/products/{m.linha.id}"
            reativada = m.acao == ldc.REAPROVEITAR and not m.linha.ativa
            chave = "reativada" if reativada else m.acao
        feito[chave] += 1
        feito["eventos no Histórico"] += bool(
            await historico_sistema.registrar(
                session, req_id, metodo=metodo, rota=rota, acao=_acao_historico(m, plano)
            )
        )
    await historico_sistema.desmarcar(session)
    return feito


async def acertar(
    session: AsyncSession, produtos: Sequence[leitura.ProdutoErp] | None = None
) -> ResultadoAcerto:
    """Uma volta do acerto. `produtos` = o cadastro do ERP (sem ele, pede ao serviço erp). Faz o
    commit (ou o rollback) dele; quem chama só guarda o resultado (`guardar_ultimo`)."""
    if not await ligadas(session):
        await session.rollback()
        return ResultadoAcerto(DESLIGADO)
    if produtos is None:
        try:
            produtos = leitura.ler_produtos_csv(await leitura.buscar_produtos_do_erp())
        except leitura.CadastroErpError as e:
            await session.rollback()
            return ResultadoAcerto(ERP_FORA, pendencias=[str(e)])
    plano, pendencias, linhas, raiz_de = await planejar(session, produtos)
    if plano.paradas:
        await session.rollback()
        return ResultadoAcerto(PARADO, pendencias=pendencias)
    if not plano.gravam:
        await session.rollback()
        return ResultadoAcerto(EM_DIA, pendencias=pendencias)
    try:
        pegou = (
            await session.execute(
                text("SELECT pg_try_advisory_xact_lock(hashtext(:k))"), {"k": TRAVA}
            )
        ).scalar_one()
        if not pegou:
            await session.rollback()
            return ResultadoAcerto(OCUPADO, pendencias=pendencias)
        await session.execute(text(f"SET LOCAL lock_timeout = '{ESPERA_TRAVA}'"))
        agora, _ = await leitura.ler_linhas(session, raiz_de, travar=True)
        if {x.id: x for x in agora} != {x.id: x for x in linhas} or not await ligadas(session):
            await session.rollback()
            return ResultadoAcerto(MUDOU, pendencias=pendencias)
        feito = await _gravar(session, plano, linhas)
    except Exception:
        await session.rollback()
        raise
    await session.commit()
    return ResultadoAcerto(ACERTADO, feito=feito, pendencias=pendencias)


# --------------------------------------------------------------- o pedido e o último resultado


async def pedir(session: AsyncSession) -> bool:
    """Depois de uma gravação no cadastro (item 7a): um acerto na fila da tela daqui a uns
    segundos (um só para a rajada: o mesmo id de job). Só com a carga gravada. Fila fora do ar:
    só registra (o cron de 5 min acerta). True = pediu."""
    if not await ligadas(session):
        return False
    try:
        from app.worker_pool import get_arq_ui_pool

        pool = await get_arq_ui_pool()
        await pool.enqueue_job(JOB, _job_id=JOB_ID_PEDIDO, _defer_by=ESPERA_PEDIDO)
    except Exception as e:  # noqa: BLE001 — a gravação do cadastro já foi; o cron acerta
        logger.warning("vendas_linhas_acerto_pedido_falhou", erro=type(e).__name__)
        return False
    return True


async def guardar_ultimo(r: ResultadoAcerto) -> None:
    """Guarda o resultado da volta (para a tela). Redis fora do ar: só registra."""
    if r.situacao == DESLIGADO:
        return
    try:
        from app.redis_client import redis

        await redis.set(CHAVE_ULTIMO, json.dumps(r.como_dict()), ex=VALIDADE_ULTIMO_S)
    except Exception as e:  # noqa: BLE001
        logger.warning("vendas_linhas_acerto_guardar_falhou", erro=type(e).__name__)


async def ultimo() -> dict | None:
    """O resultado da última volta (None = nenhuma no último dia, ou Redis fora do ar)."""
    try:
        from app.redis_client import redis

        bruto = await redis.get(CHAVE_ULTIMO)
    except Exception as e:  # noqa: BLE001
        logger.warning("vendas_linhas_acerto_ler_falhou", erro=type(e).__name__)
        return None
    if not bruto:
        return None
    try:
        dados = json.loads(bruto)
    except ValueError:
        return None
    return dados if isinstance(dados, dict) else None
