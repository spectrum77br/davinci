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

import asyncio
import json
import re
from collections import Counter
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field, replace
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
    excluido = ldc.texto_excluida(m)
    if excluido and m.acao in (ldc.DESATIVAR, ldc.REAPROVEITAR):
        # M-617: "desativada: produto excluído na tabela de produtos (z2828)" e
        # "Kit 3 esvaziado: produto excluído na tabela de produtos (…)"; a linha reativada pelo
        # acerto com o Kit N que esvazia (o Kit N pendente) diz as duas coisas.
        reativada = m.acao == ldc.REAPROVEITAR and m.linha is not None and not m.linha.ativa
        partes = ["linha reativada"] if reativada else []
        partes += [excluido, veio] if veio else [excluido]
        return f"{MOTIVO}: {'; '.join(partes)}"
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
    lido = await _ler_e_planejar(session, produtos, juntar=juntar)
    return lido.plano, lido.pendencias, lido.linhas, lido.raiz_de


@dataclass
class _Lido:
    plano: ldc.Plano
    pendencias: list[str]
    linhas: list[ldc.LinhaHoje]
    raiz_de: dict
    # M-617: os códigos pedidos (minúsculos) → o número deles; e os códigos de cada um desses
    # números (para dizer qual continua ativo).
    numero_do_codigo: dict[str, str] = field(default_factory=dict)
    codigos_do_numero: dict[str, list[ldc.Codigo]] = field(default_factory=dict)
    # M-617: os códigos do Kit N pendente (minúsculos) que o cadastro tem → o número deles; e os
    # números com algum código no CSV (para saber se o pendente voltou ou sumiu do CSV).
    numero_do_pendente: dict[str, str] = field(default_factory=dict)
    numeros_no_csv: set[str] = field(default_factory=set)


def _minusculos(codigos: Collection[str]) -> set[str]:
    return {c.strip().lower() for c in codigos if c and c.strip()}


async def _ler_e_planejar(
    session: AsyncSession,
    produtos: Sequence[leitura.ProdutoErp],
    *,
    juntar: bool | None = None,
    excluir: Collection[str] = (),
    rede: bool | None = None,
    kits_pendentes: Collection[str] = (),
) -> _Lido:
    """O `planejar`, com o que a M-617 precisa. `excluir` = códigos excluídos agora (com a tag,
    sem diferenciar maiúscula): a linha que sai por eles sai mesmo protegida e o Kit N deles
    esvazia (só o que está "deleted" no cadastro conta). Com a chave
    vendas_linhas_rede_produto_excluido (M-617 item 3, a rede de segurança do ciclo de 5 min),
    TODO número excluído tira a linha (o Kit N, não); `rede` = a chave nesta leitura (a limpeza
    única da M-617, scripts/vendas_excluidos_limpeza_m617.py). `kits_pendentes` = códigos já
    pedidos pela ação (CHAVE_KITS_PENDENTES): o Kit N deles esvazia quando a linha do aparelho
    puder (ativa, sem a trava da Descrição); a linha, não (só o Kit N)."""
    raiz_de, _, _ = await leitura.segmentos(session)
    linhas, _ = await leitura.ler_linhas(session, raiz_de)
    # M-584: com a chave ligada, o Produto modelo sai da regra (itens 1, 3, 4 e 6).
    if juntar is None:
        juntar = bool(get_settings().vendas_linhas_sem_produto_modelo)
    codigos = await leitura.carregar_codigos(session, produtos)
    resultado = ldc.agrupar(codigos, sem_modelo=juntar)
    alvo = _minusculos(excluir)
    numero_do_codigo = {
        c.codigo.strip().lower(): c.numero for c in codigos if c.codigo.strip().lower() in alvo
    }
    pedidos = set(numero_do_codigo.values())
    pendentes = _minusculos(kits_pendentes)
    numero_do_pendente = {
        c.codigo.strip().lower(): c.numero for c in codigos if c.codigo.strip().lower() in pendentes
    }
    olhados = pedidos | set(numero_do_pendente.values())
    codigos_do_numero: dict[str, list[ldc.Codigo]] = {}
    for c in codigos:
        if c.numero in olhados:
            codigos_do_numero.setdefault(c.numero, []).append(c)
    kits_excluidos = pedidos & resultado.excluidos
    por_exclusao = set(kits_excluidos)
    kits_excluidos |= set(numero_do_pendente.values()) & resultado.excluidos
    if rede is None:
        rede = bool(get_settings().vendas_linhas_rede_produto_excluido)
    if rede:
        por_exclusao |= resultado.excluidos
    exclusao = {"por_exclusao": por_exclusao, "kits_excluidos": kits_excluidos}
    plano = ldc.planejar(resultado, linhas, reativar=True, juntar=juntar, **exclusao)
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
            **exclusao,
        )
    acerto, pendencias = ldc.plano_do_acerto(plano)
    if juntar:
        # M-584 item 5: o que a linha que sai tem diferente da que fica (no log do acerto e no
        # Histórico dela).
        await leitura.preencher_diferencas(session, acerto)
        pendencias += ldc.diferencas_das_juntadas(acerto)
    return _Lido(
        acerto,
        pendencias,
        linhas,
        raiz_de,
        numero_do_codigo,
        codigos_do_numero,
        numero_do_pendente,
        {c.numero for c in codigos},
    )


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
    pendentes = await kits_pendentes()
    lido = await _ler_e_planejar(session, produtos, kits_pendentes=pendentes)
    plano, pendencias = lido.plano, lido.pendencias
    if plano.paradas:
        await session.rollback()
        return ResultadoAcerto(PARADO, pendencias=pendencias)
    if not plano.gravam:
        await session.rollback()
        r = ResultadoAcerto(EM_DIA, pendencias=pendencias)
    else:
        r = await _travar_e_gravar(session, plano, lido.linhas, lido.raiz_de, pendencias)
    if pendentes and r.situacao in (EM_DIA, ACERTADO):
        await tirar_kits_pendentes(kits_resolvidos(lido, pendentes))
    return r


async def _travar_e_gravar(
    session: AsyncSession,
    plano: ldc.Plano,
    linhas: Sequence[ldc.LinhaHoje],
    raiz_de: dict,
    pendencias: list[str],
) -> ResultadoAcerto:
    """A trava (uma gravação de linhas por vez), a conferência de que nada mudou desde a leitura
    e a gravação, numa transação: commit no fim, rollback em qualquer saída antes."""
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


# --------------------------------------------------------------- M-617: produto excluído

# A volta da ação que não pôde gravar (outra gravação de linhas, as linhas mudaram, o ERP não
# respondeu) tenta de novo algumas vezes; depois fica para o ciclo de 5 min (a rede de segurança).
TENTA_DE_NOVO = (OCUPADO, MUDOU, ERP_FORA)
TENTATIVAS = 6
ESPERA_TENTATIVA_S = 10.0
# Não começa outra tentativa depois disto (o job tem 600 s: cada tentativa lê o CSV do ERP, até
# 120 s, e planeja). O que não deu volta para o vigia e, o Kit N, para o acerto (pendente).
PRAZO_TENTATIVAS_S = 300.0

# M-617: os códigos pedidos pela ação cujo Kit N ainda pode ter de esvaziar (a linha do aparelho
# inativa, na queima, travada pela Descrição ou a ação que não gravou): o acerto de 5 min (e o
# pedido no fim da ação) esvazia quando a linha puder e tira daqui o que ficou resolvido. Só a
# ação põe código aqui: o Kit N de um kit excluído antes da M-617 nunca esvazia sozinho.
CHAVE_KITS_PENDENTES = "vendas:linhas_acerto:kits_excluidos"
VALIDADE_KITS_PENDENTES_S = 90 * 24 * 3600


async def kits_pendentes() -> set[str]:
    """Os códigos do Kit N pendente (minúsculos). Redis fora do ar: nenhum (fica para a volta
    seguinte)."""
    try:
        from app.redis_client import redis

        brutos = await redis.smembers(CHAVE_KITS_PENDENTES)
    except Exception as e:  # noqa: BLE001
        logger.warning("vendas_linhas_kits_pendentes_ler_falhou", erro=type(e).__name__)
        return set()
    return {(b.decode() if isinstance(b, bytes) else str(b)).strip().lower() for b in brutos}


async def guardar_kits_pendentes(codigos: Collection[str]) -> None:
    alvo = _minusculos(codigos)
    if not alvo:
        return
    try:
        from app.redis_client import redis

        await redis.sadd(CHAVE_KITS_PENDENTES, *sorted(alvo))
        await redis.expire(CHAVE_KITS_PENDENTES, VALIDADE_KITS_PENDENTES_S)
    except Exception as e:  # noqa: BLE001 — a ação segue; a linha, a rede de segurança tira
        logger.warning("vendas_linhas_kits_pendentes_guardar_falhou", erro=type(e).__name__)


async def tirar_kits_pendentes(codigos: Collection[str]) -> None:
    if not codigos:
        return
    try:
        from app.redis_client import redis

        await redis.srem(CHAVE_KITS_PENDENTES, *sorted(codigos))
    except Exception as e:  # noqa: BLE001
        logger.warning("vendas_linhas_kits_pendentes_tirar_falhou", erro=type(e).__name__)


def kits_resolvidos(lido: _Lido, pendentes: Collection[str]) -> set[str]:
    """M-617: dos códigos pendentes, os que não precisam mais esperar (depois de uma volta que
    gravou ou estava em dia). PURA. Sai o código que: voltou a ativo/inativo (o número está no CSV
    e não está excluído); é de um número excluído que não é Composto "Kit 2".."Kit 8"; tem outro
    Kit N ativo na linha do aparelho (a coluna é dele); ou cuja coluna Kit N, depois desta volta,
    está vazia. Fica o que falta no CSV (CSV cortado), o do aparelho sem linha agora (fora da
    Vendas, na queima) e o da linha travada pela Descrição."""
    res = lido.plano.resultado
    por_grupo = {id(m.grupo): m for m in lido.plano.mudancas if m.grupo is not None}
    gi_do_numero = {n: gi for gi, g in enumerate(res.grupos) for n in g.numeros}
    out: set[str] = set()
    for codigo in _minusculos(pendentes):
        numero = lido.numero_do_pendente.get(codigo)
        if numero is None:
            continue  # fora do CSV: espera
        if numero not in res.excluidos:
            if numero in lido.numeros_no_csv:
                out.add(codigo)  # restaurado
            continue
        par = res.kit_excluido.get(numero)
        if par is None:
            if not ldc.kit_n(numero, lido.codigos_do_numero.get(numero, [])):
                out.add(codigo)  # excluído, mas não é Kit 2..8
            continue  # Kit N de um aparelho sem linha agora: espera
        aparelho, n_kit = par
        gi = gi_do_numero.get(aparelho)
        if gi is None:
            continue
        g = res.grupos[gi]
        if n_kit in g.kits:
            out.add(codigo)
            continue
        m = por_grupo.get(id(g))
        if m is None:
            continue  # travada pela Descrição (fora do plano do acerto)
        coluna = f"cost_kit{n_kit}"
        if coluna in m.novos:
            depois = m.novos[coluna]
        else:
            base = m.linha if m.linha is not None else m.origem
            depois = ldc._valor_hoje(base, coluna) if base is not None else None
        if depois is None:
            out.add(codigo)
    return out


_ANUNCIOS = re.compile(r"anúncio ativo \((\d+)\)")


def _anuncios_ativos(motivos: Sequence[str]) -> int:
    """O nº de anúncios ativos da proteção da linha (leitura.ler_protecoes: "anúncio ativo (N)")."""
    for x in motivos:
        achou = _ANUNCIOS.search(x)
        if achou:
            return int(achou.group(1))
    return 0


def so_da_exclusao(plano: ldc.Plano) -> ldc.Plano:
    """M-617 item 2: do plano, SÓ o que a exclusão faz — as linhas que saem por ela (mesmo
    protegidas) e as colunas Kit N que esvaziam (a linha fica com o resto como está; o acerto
    pedido no fim faz o resto). Linha inativa nunca volta por aqui. PURA."""
    mudancas: list[ldc.Mudanca] = []
    for m in plano.mudancas:
        if m.linha is None or not m.linha.ativa:
            continue
        if m.acao == ldc.DESATIVAR and m.excluidos:
            mudancas.append(m)
        elif m.acao == ldc.REAPROVEITAR and m.kits_esvaziados:
            kits = {k: ns for k, ns in m.kits_esvaziados.items() if f"cost_kit{k}" in m.novos}
            if kits:
                novos = {f"cost_kit{k}": None for k in kits}
                mudancas.append(replace(m, novos=novos, vieram={}, kits_esvaziados=kits))
    return ldc.Plano(
        plano.resultado,
        plano.linhas,
        mudancas=mudancas,
        antes=plano.antes,
        depois=plano.depois,
    )


async def acertar_excluidos(
    session: AsyncSession,
    codigos: Collection[str],
    produtos: Sequence[leitura.ProdutoErp] | None = None,
) -> ResultadoAcerto:
    """M-617 item 2: logo depois de um product.delete que deu certo (o job
    produtos_excluidos_no_erp). Refaz o planejar com o cadastro de agora (código que não está
    "deleted" é ignorado), desativa — mesmo protegidas — só as linhas que saem por esses códigos,
    esvazia as colunas Kit N deles e grava o Histórico, numa transação. Linha já inativa conta
    como feita: de novo com os mesmos códigos, nada a fazer. No fim, pede o acerto (`pedir`).
    Faz o commit (ou o rollback)."""
    if not _minusculos(codigos):
        return ResultadoAcerto(EM_DIA)
    if not await ligadas(session):
        await session.rollback()
        return ResultadoAcerto(DESLIGADO)
    # O Kit N que esta volta não conseguir esvaziar (a linha do aparelho fora agora, a trava, o
    # ERP fora) o acerto de 5 min esvazia quando puder; o que não for Kit N ele tira na 1ª volta.
    await guardar_kits_pendentes(codigos)
    if produtos is None:
        try:
            produtos = leitura.ler_produtos_csv(await leitura.buscar_produtos_do_erp())
        except leitura.CadastroErpError as e:
            await session.rollback()
            return ResultadoAcerto(ERP_FORA, pendencias=[str(e)])
    lido = await _ler_e_planejar(session, produtos, excluir=codigos)
    so = so_da_exclusao(lido.plano)
    if not so.gravam:
        await session.rollback()
        r = ResultadoAcerto(EM_DIA)
    else:
        r = await _travar_e_gravar(session, so, lido.linhas, lido.raiz_de, [])
    if r.situacao not in TENTA_DE_NOVO:
        await pedir(session)
    return r


async def acertar_excluidos_com_espera(codigos: Collection[str]) -> ResultadoAcerto:
    """`acertar_excluidos` numa sessão própria, tentando de novo (TENTATIVAS, ESPERA_TENTATIVA_S)
    enquanto outra gravação de linhas ocupa a trava, as linhas mudam no meio ou o ERP não
    responde. O que não der fica para o ciclo de 5 min. Nenhuma tentativa começa depois de
    PRAZO_TENTATIVAS_S (o job é cortado em 600 s)."""
    from app.db import session_scope

    inicio = asyncio.get_running_loop().time()
    r = ResultadoAcerto(DESLIGADO)
    for tentativa in range(TENTATIVAS):
        if tentativa:
            if asyncio.get_running_loop().time() - inicio + ESPERA_TENTATIVA_S > PRAZO_TENTATIVAS_S:
                break
            await asyncio.sleep(ESPERA_TENTATIVA_S)
        async with session_scope() as s:
            r = await acertar_excluidos(s, codigos)
        if r.situacao not in TENTA_DE_NOVO:
            break
    return r


def _texto_continua_ativo(numero: str, codigos: Sequence[ldc.Codigo]) -> str:
    ativos = sorted((c.codigo for c in codigos if c.ativo), key=ldc.ordem_natural)
    if not ativos:
        return f"Continua: {numero} ainda tem outro código no cadastro"
    return f"Continua: {numero} ainda tem {', '.join(ativos)} ativo"


async def previa_exclusao(
    session: AsyncSession,
    codigos: Sequence[str],
    produtos: Sequence[leitura.ProdutoErp] | None = None,
) -> dict:
    """M-617 item 1: o que a exclusão destes códigos faria na tela Vendas — SÓ LEITURA. Recebe os
    códigos como no cadastro (com a tag; ex.: dg1021.pi, dg1021.pi+a001.pi), marca esses como
    "deleted" no cadastro lido agora e chama o mesmo planejar da ação. Devolve:

    * `saem`: as linhas que saem (id, departamento, Descrição, códigos, Categoria de venda e nº de
      anúncios ativos);
    * `continuam`: as que ficam com outros códigos ("Continua com …") ou porque o número ainda tem
      outro código ativo (a regra é por número);
    * `kits`: no Celular, a coluna Kit N (Kit 2 a Kit 8) que fica vazia (o kit excluído era o único
      Kit N da linha). O Kit 1 nunca muda;
    * `linhas`: uma por código pedido e linha, com `acao` e o `texto` da janela da lixeira;
    * `ligado`: False antes da carga da M-526 (a exclusão não mexe na Vendas; tudo vazio).

    Levanta leitura.CadastroErpError quando o cadastro do ERP não pôde ser lido."""
    alvo = _minusculos(codigos)
    vazio: dict = {"ligado": True, "saem": [], "continuam": [], "kits": [], "linhas": []}
    if not alvo:
        return vazio
    if not await ligadas(session):
        # Antes da carga da M-526 (ou depois do --desfazer) a exclusão não mexe na Vendas.
        return {**vazio, "ligado": False}
    if produtos is None:
        produtos = leitura.ler_produtos_csv(await leitura.buscar_produtos_do_erp())
    marcados = [
        replace(p, situacao="deleted") if p.sku.strip().lower() in alvo else p for p in produtos
    ]
    lido = await _ler_e_planejar(session, marcados, excluir=alvo)
    _, _, nome_seg = await leitura.segmentos(session)
    plano = lido.plano
    por_id = {x.id: x for x in lido.linhas}
    da_chave = plano.da_chave()

    def _linha(linha: ldc.LinhaHoje, m: ldc.Mudanca | None) -> dict:
        return {
            "id": str(linha.id),
            "departamento": linha.departamento,
            "descricao": linha.name,
            "codigos": linha.sku,
            "categoria": nome_seg.get(linha.segment_id) if linha.segment_id else None,
            "anuncios_ativos": _anuncios_ativos(m.motivos) if m is not None else 0,
        }

    saem: dict[str, dict] = {}
    continuam: dict[str, dict] = {}
    kits: dict[tuple[str, int], dict] = {}
    linhas: list[dict] = []
    vistos: set[str] = set()
    for bruto in codigos:
        codigo = (bruto or "").strip()
        chave_codigo = codigo.lower()
        numero = lido.numero_do_codigo.get(chave_codigo)
        if numero is None or chave_codigo in vistos:
            continue
        vistos.add(chave_codigo)
        alvos = _alvos_da_previa(plano, da_chave, numero, lido.codigos_do_numero.get(numero, []))
        for lid, acao, texto, extra in alvos:
            linha = por_id.get(lid)
            if linha is None:
                continue
            m = da_chave.get(str(lid))
            info = _linha(linha, m if acao == "sai" else None)
            if acao == "sai":
                saem.setdefault(info["id"], info)
            elif acao in ("continua_ativo", "continua_com"):
                continuam.setdefault(info["id"], {**info, "texto": texto})
            elif acao == "kit_vazio":
                kit = kits.setdefault((info["id"], extra["kit"]), {**info, **extra, "numeros": []})
                if numero not in kit["numeros"]:
                    kit["numeros"].append(numero)
            linhas.append(
                {
                    "codigo": codigo,
                    "numero": numero,
                    "linha": info,
                    "acao": acao,
                    "texto": texto,
                    **extra,
                }
            )
    return {
        "ligado": True,
        "saem": list(saem.values()),
        "continuam": list(continuam.values()),
        "kits": list(kits.values()),
        "linhas": linhas,
    }


def _alvos_da_previa(
    plano: ldc.Plano,
    da_chave: dict[str, ldc.Mudanca],
    numero: str,
    do_numero: Sequence[ldc.Codigo],
) -> list[tuple[UUID, str, str, dict]]:
    """As linhas de hoje que o número pedido toca e o que acontece com cada uma: (id, ação,
    texto, extra). Ações: sai, continua_ativo, continua_com, kit_vazio, kit_continua e
    kit_ja_vazio. "sai" = qualquer saída da linha pelo plano (a da exclusão, a sem produto e a
    juntada da M-584) ou a linha que fica sem nenhum código vivo (a rede de segurança tira)."""
    res = plano.resultado
    alvos: list[tuple[UUID, str, str, dict]] = []
    kit = res.kit_excluido.get(numero) if numero in res.excluidos else None
    if kit is not None:
        aparelho, n_kit = kit
        m = da_chave.get(plano.depois.get(aparelho, ""))
        if m is not None and m.linha is not None:
            extra = {"kit": n_kit}
            outros = m.grupo.kits.get(n_kit, []) if m.grupo is not None else []
            if numero in m.kits_esvaziados.get(n_kit, []):
                alvos.append((m.linha.id, "kit_vazio", f"Coluna Kit {n_kit} fica vazia", extra))
            elif outros:
                texto = f"Continua: a linha tem outro Kit {n_kit} ({', '.join(outros)})"
                alvos.append((m.linha.id, "kit_continua", texto, extra))
            else:
                texto = f"Coluna Kit {n_kit} já está vazia"
                alvos.append((m.linha.id, "kit_ja_vazio", texto, extra))
    ids = list(plano.antes.get(numero, ()))
    if not ids and kit is None and numero in res.kit_do_aparelho:
        # Composto "Kit N" ainda ativo: a linha dele é a do aparelho.
        m = da_chave.get(plano.depois.get(numero, ""))
        if m is not None and m.linha is not None:
            ids = [m.linha.id]
    elif not ids and kit is None and numero not in res.excluidos:
        # Composto "Kit N" que fica só com código inativo: a coluna fica como está (não esvazia:
        # o número não foi excluído inteiro).
        for _, n_kit in ldc.kit_n(numero, do_numero):
            m = da_chave.get(plano.depois.get(numero.split("+", 1)[0], ""))
            if m is not None and m.linha is not None:
                texto = (
                    f"Continua: a coluna Kit {n_kit} fica como está ({numero} ainda tem código"
                    " inativo no cadastro)"
                )
                alvos.append((m.linha.id, "kit_continua", texto, {"kit": n_kit}))
    for lid in ids:
        m = da_chave.get(str(lid))
        if m is not None and m.acao == ldc.DESATIVAR:
            texto = "Sai da tabela"
            fica = [da_chave[k] for k in m.juntada_em if k in da_chave]
            if fica:
                texto += f" (os códigos ficam em “{fica[0].valor('name')}”)"
            alvos.append((lid, "sai", texto, {}))
            continue
        if m is not None:
            depois = ldc.pecas_da_linha(m.valor("sku"))
        else:  # linha que o acerto deixa como está (congelada pela Descrição)
            depois = []
        fica_na_linha = m is None or numero in depois or m.acao in (ldc.PROTEGIDA, ldc.SEGURADA)
        if numero not in res.excluidos and fica_na_linha:
            alvos.append((lid, "continua_ativo", _texto_continua_ativo(numero, do_numero), {}))
            continue
        # O número sai da linha: excluído inteiro ou só com código inativo (a linha fica com os
        # outros números).
        restam = [c for c in depois if c not in res.excluidos]
        if m is not None and m.acao in (ldc.PROTEGIDA, ldc.SEGURADA):
            # Protegida por um código que não está excluído (inativo, fora do CSV): fica.
            restam = restam or [c for c in depois if c != numero]
            texto = f"Continua com {', '.join(restam)}" if restam else "Continua"
            alvos.append((lid, "continua_com", texto, {"restam": restam}))
        elif restam or m is None:
            texto = f"Continua com {', '.join(restam)}" if restam else "Continua"
            alvos.append((lid, "continua_com", texto, {"restam": restam}))
        else:
            alvos.append((lid, "sai", "Sai da tabela", {}))
    return alvos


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
