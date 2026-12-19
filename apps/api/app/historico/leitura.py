"""Transforma as linhas cruas do gatilho no que o Eduardo lê.

"pricing_overrides U {price_override: 1299 → 1249}" vira "alterou Preço da
célula · dg053 · ML kia · Preço manual: R$ 1.299,00 → R$ 1.249,00".

O NOME do item (dg053 · ML kia) é resolvido e CONGELADO quando o evento é
gravado (`congelar`): se o produto for apagado ou renomeado depois, o
histórico continua dizendo o que era na hora — e a busca acha pelo SKU.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.historico import nomes
from app.models.base import Base
from app.services.dias_semana import texto_dias
from app.services.pricing.posicoes import CAMPOS_FRETE, CAMPOS_MARGEM

BRT = ZoneInfo("America/Sao_Paulo")

# Coluna que dá nome à linha de outra tabela.
ROTULOS = (
    "sku", "apelido", "nome", "name", "account_name", "titulo", "numero", "codigo",
    "razao_social", "slug", "label", "pedido_bling", "pedido_marketplace",
    "apelido_override", "tarefa", "email",
    # Zap (Onda 4): o número do WhatsApp é chamado pelo nome da barra.
    "nome_na_barra",
    # M-438: o banco da conta e da cota do Consórcio.
    "banco",
)

# Quais chaves compõem o NOME do item, por tabela, em ordem. Tabela fora
# daqui usa só o próprio rótulo (sku, apelido, nome…) — pegar toda FK dava
# "kia · heisenberg" (responsável) ou "conta · segmento · loja · segmento".
ITEM_FKS: dict[str, tuple[str, ...]] = {
    "pricing_overrides": ("pricing_product_id", "pricing_account_id"),
    "historico_acesso": ("user_id",),
    "product_links": ("product_id",),
    "segment_special_dates": ("segment_id",),
    "chamado_mensagem": ("chamado_id",),
    "stores": ("company_id",),
    # M-2 (17/11/2026): a margem própria não tem id/sku; o nome vem do produto.
    "pricing_conferencia_margem_produto": ("pricing_product_id",),
    # M-12 (18/11/2026): o Ads é da conta (e do produto nela).
    "pricing_ads_conta": ("pricing_account_id",),
    "pricing_ads_produto": ("pricing_product_id", "pricing_account_id"),
    # M-172 (29/11/2026, migration 0532): a transição não tem nome; vale o das duas situações
    # ("Em aberto · Atendido").
    "pedido_transicoes": ("origem_situacao_id", "destino_situacao_id"),
    # M-361 (03/12/2026): a cidade da tag não tem id/nome; o item é a tag (".cd").
    "produto_tag_cidades": ("produto_cadastro_id",),
    # M-869 (14/12/2026): o fornecedor da tag, igual (o item é a tag).
    "produto_tag_fornecedores": ("produto_cadastro_id",),
    # M-357 (03/12/2026, migration 0557): o Flex é da conta.
    "store_info_flex": ("store_info_id",),
    # M-1112 (18/12/2026, migration 0710): o botão Flex é da tag (".cd").
    "flex_tag_desligada": ("tag_id",),
}

COM_ERRO = "terminou com erro"

# Guardados como fração (0,125) e digitados como porcentagem (12,5%).
PERCENTUAIS = {
    "commission", "min_margin", *CAMPOS_MARGEM,
    # M-74: Margem mín e piso da Condição especial do produto (Produtos 2), em fração.
    "margem_min", "piso",
}
DINHEIRO = {
    "price_override", "bling_cost_price", "valorbase", "taxacomissao", "custofrete",
    "reembolso", "prejuizo", "preco_catalogo", "custo_bling", "gasto_dia",
    *(f"cost_kit{i}" for i in range(1, 9)), *CAMPOS_FRETE,
}
# "valor" só é dinheiro onde se sabe que é.
DINHEIRO_TABELA = {("margem_saldo_manual", "valor")}
# M-518/M-525/M-530 (06/12/2026): os interruptores Compras e Vendas do Produtos 2 (com o padrão do
# número sem registro), com "Sim"/"Não" como na ficha ("Compras (interruptor): Não → Sim").
INTERRUPTORES = {("produto_regras", "compras"): False, ("produto_regras", "vendas"): True}
# Permissões: o JSON guarda view/edit/delete.
_ACOES_PERMISSAO = {"view": "ver", "edit": "editar", "delete": "excluir"}


# --- ID do Threema: nunca inteiro na tela (tarefa 16) ----------------------------
# O gatilho guarda a linha como ela é (o contato externo com o ID, o Threema
# do usuário, a lista do Informar). Quem lê o Histórico vê só o começo — o
# mesmo das outras telas (`threema_envios.mascara`, 2 letras). Vale também
# para o corpo do pedido guardado (POST de um contato, PATCH do usuário).
COLUNAS_THREEMA = frozenset({"threema", "threema_id", "threema_recipients", "destinatario_id"})
COLUNAS_THREEMA_POR_TABELA = frozenset({("threema_informar_config", "recipients")})
CHAVES_THREEMA_CORPO = COLUNAS_THREEMA | {"recipients"}
_ID_THREEMA = re.compile(r"(?<![A-Za-z0-9*])(?:\*[A-Z0-9]{7}|[A-Z0-9]{8})(?![A-Za-z0-9])")


def _mascara_id(m: re.Match) -> str:
    return f"{m.group(0)[:2]}••••••"


def sem_ids_threema(v: Any) -> Any:
    """O valor com todo ID do Threema trocado pelo começo (texto, lista ou JSON)."""
    if isinstance(v, str):
        return _ID_THREEMA.sub(_mascara_id, v)
    if isinstance(v, list):
        return [sem_ids_threema(x) for x in v]
    if isinstance(v, dict) and not _e_marcador(v):
        return {k: sem_ids_threema(x) for k, x in v.items()}
    return v


def e_coluna_threema(tabela: str | None, campo: str) -> bool:
    return campo in COLUNAS_THREEMA or (tabela, campo) in COLUNAS_THREEMA_POR_TABELA


def corpo_sem_ids_threema(corpo: Any) -> Any:
    """O corpo guardado do pedido, com o ID do Threema mascarado nas chaves
    que o carregam (em qualquer profundidade)."""
    if isinstance(corpo, dict):
        return {
            k: sem_ids_threema(v) if k in CHAVES_THREEMA_CORPO else corpo_sem_ids_threema(v)
            for k, v in corpo.items()
        }
    if isinstance(corpo, list):
        return [corpo_sem_ids_threema(x) for x in corpo]
    return corpo


def sem_codigo(valor: Any) -> Any:
    """O que sai do Histórico (em qualquer profundidade), sem o código dos links que abrem algo sem
    login: "/api/aprovar/***" (nomes.LINK_SEM_LOGIN)."""
    if isinstance(valor, str):
        return nomes.LINK_SEM_LOGIN.sub(r"\1***", valor) if "/api/" in valor else valor
    if isinstance(valor, dict):
        return {k: sem_codigo(v) for k, v in valor.items()}
    if isinstance(valor, list):
        return [sem_codigo(v) for v in valor]
    return valor


def _tabela_meta(tabela: str):
    return Base.metadata.tables.get(f"{Base.metadata.schema}.{tabela}")


# Tabela que saiu do código mas tem registros no Histórico: coluna -> tabela de destino, para o
# nome continuar aparecendo no lugar do id. M-499 (05/12/2026): a Condição Especial do segmento.
FKS_SEM_MODELO: dict[str, dict[str, str]] = {
    "segment_special_dates": {"segment_id": "segments"},
}


# Coluna sem FK no banco que guarda o id de uma tabela com nome: coluna -> tabela, para o Histórico
# mostrar o nome. M-833 (13/12/2026): a Situação de Pedidos › Reembolsos (id do situacao_bling).
FKS_SEM_CHAVE: dict[str, dict[str, str]] = {
    "reembolsos": {"situacao_id": "situacao_bling"},
    # M-1115 (19/12/2026, migration 0711): o grupo de antes da categoria financeira (outra
    # categoria) ficou guardado sem a FK; os eventos antigos continuam com o nome.
    "financeiro_categorias": {"parent_id": "financeiro_categorias"},
}


def fks(tabela: str) -> dict[str, Any]:
    """coluna -> Table de destino, para toda FK cujo destino tem nome."""
    t = _tabela_meta(tabela)
    if t is None:
        destinos = FKS_SEM_MODELO.get(tabela, {}).items()
        return {c: d for c, n in destinos if (d := _tabela_meta(n)) is not None}
    extras = FKS_SEM_CHAVE.get(tabela, {}).items()
    saida = {c: d for c, n in extras if (d := _tabela_meta(n)) is not None}
    for fk in t.foreign_keys:
        destino = fk.column.table
        if any(c in destino.c for c in ROTULOS):
            saida[fk.parent.name] = destino
    return saida


def _chave(pk, v):
    try:
        return UUID(str(v)) if str(pk.type).upper() == "UUID" else int(v)
    except (ValueError, TypeError):
        return None


async def nomes_de_fk(session, alteracoes) -> dict:
    """{(tabela_destino, id): nome}. Linha apagada ou fora do alcance cai no
    último rótulo que o próprio Histórico viu dela (ex. o produto excluído no
    mesmo pedido, cuja cascata levou os preços)."""
    pedidos: dict[Any, set] = {}
    for a in alteracoes:
        for col, destino in fks(a.tabela).items():
            for fonte in (a.ident or {}, a.antes or {}, a.depois or {}):
                v = fonte.get(col)
                if isinstance(v, (str, int)) and not isinstance(v, bool) and v != "":
                    pedidos.setdefault(destino, set()).add(v)
    achados: dict = {}
    for destino, ids in pedidos.items():
        pk = destino.c.get("id")
        if pk is None:
            continue
        coluna = next(destino.c[c] for c in ROTULOS if c in destino.c)
        chaves = [c for c in (_chave(pk, v) for v in ids) if c is not None]
        if chaves:
            for r in await session.execute(select(pk, coluna).where(pk.in_(chaves))):
                if r[1] not in (None, ""):
                    achados[(destino.name, str(r[0]))] = str(r[1])
        faltam = [str(v) for v in ids if (destino.name, str(v)) not in achados]
        if faltam:
            from app.models import HistoricoAlteracao as HA  # noqa: N817

            q = (
                select(HA.registro_id, HA.rotulo)
                .where(HA.tabela == destino.name, HA.registro_id.in_(faltam), HA.rotulo.is_not(None))
                .order_by(HA.id.desc())
            )
            for rid, rot in await session.execute(q):
                achados.setdefault((destino.name, rid), rot)
    return achados


def item(a, fk_nomes: dict) -> str:
    partes = []
    alvo = fks(a.tabela)
    for col in ITEM_FKS.get(a.tabela, ()):
        v = (a.ident or {}).get(col)
        destino = alvo.get(col)
        if v is not None and destino is not None:
            nome = fk_nomes.get((destino.name, str(v)))
            if nome:
                partes.append(nome)
    if a.rotulo:
        partes.insert(0, a.rotulo)
    if partes:
        return " · ".join(partes)
    return f"#{str(a.registro_id)[:8]}" if a.registro_id else ""


# --- formatação ----------------------------------------------------------------

_ISO_DATA_HORA = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}")
_ISO_DATA = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _numero(v: float, casas_max: int = 4) -> str:
    txt = f"{v:,.{casas_max}f}".rstrip("0").rstrip(".") if not float(v).is_integer() else f"{int(v):,}"
    return txt.replace(",", "X").replace(".", ",").replace("X", ".")


def e_codigo(k: str) -> bool:
    return k == "id" or k.endswith("_id") or k in ("numero", "codigo", "bling_id", "pedido")


def _regra_de_prioridade(v: Any, campo: str | None) -> str | None:
    """M-356: as colunas de produto_prioridade_regras como na tela ("Seg a Sex", "11:59",
    ".sp, .ci"); None = vale o formato comum."""
    if campo == "dias" and isinstance(v, list):
        return texto_dias(v)
    if campo == "tags" and isinstance(v, list):
        return ", ".join(f".{t}" for t in v)
    if campo in ("hora_inicio", "hora_fim") and isinstance(v, str):
        return v[:5]
    if campo == "tipo":
        return {"geral": "regra geral", "especifica": "regra específica"}.get(v)
    return None


def fmt(v: Any, campo: str | None = None, tabela: str | None = None) -> str:
    if v is None:
        return "—"
    if tabela == "produto_prioridade_regras" and (t := _regra_de_prioridade(v, campo)):
        return t
    if isinstance(v, dict):
        if v.get("_oculto"):
            return "(oculta)"
        if v.get("_arquivo"):
            kb = max(1, round((v.get("bytes") or 0) / 1024))
            return f"arquivo ({kb} KB)"
        if v.get("_longo"):
            return "(texto longo)"
    if isinstance(v, bool):
        if (tabela, campo) in INTERRUPTORES:
            return "Sim" if v else "Não"  # M-518/M-525: como o interruptor da ficha
        return "sim" if v else "não"
    if isinstance(v, (int, float)):
        if campo and e_codigo(campo) and isinstance(v, int):
            return str(v)
        if campo in PERCENTUAIS:
            return _numero(v * 100, 2) + "%"
        if campo in DINHEIRO or (tabela, campo) in DINHEIRO_TABELA:
            return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        return _numero(v)
    if isinstance(v, str):
        if v == "":
            return "(vazio)"
        if _ISO_DATA_HORA.match(v):
            try:
                d = datetime.fromisoformat(v.replace("Z", "+00:00"))
                if d.tzinfo is not None:
                    d = d.astimezone(BRT)
                return d.strftime("%d/%m/%Y %H:%M")
            except ValueError:
                return v
        if _ISO_DATA.match(v):
            try:
                return date.fromisoformat(v).strftime("%d/%m/%Y")
            except ValueError:
                return v
        return v
    return json.dumps(v, ensure_ascii=False)[:500]


def _e_marcador(v) -> bool:
    return isinstance(v, dict) and any(k in v for k in ("_oculto", "_arquivo", "_longo"))


def _folhas(v: Any, prefixo: tuple = ()) -> dict[tuple, Any]:
    if isinstance(v, dict) and not _e_marcador(v):
        saida = {}
        for k, x in v.items():
            saida.update(_folhas(x, (*prefixo, str(k))))
        return saida
    return {prefixo: v}


def campos(a, fk_nomes: dict) -> list[dict]:
    alvo = fks(a.tabela)
    chaves = list(dict.fromkeys([*(a.antes or {}).keys(), *(a.depois or {}).keys()]))
    saida = []
    for k in chaves:
        antes = (a.antes or {}).get(k)
        depois = (a.depois or {}).get(k)
        if e_coluna_threema(a.tabela, k):
            ma, md = sem_ids_threema(antes), sem_ids_threema(depois)
            fa = fmt(ma, k, a.tabela) if a.operacao != "I" else None
            fd = fmt(md, k, a.tabela) if a.operacao != "D" else None
            if a.operacao == "U" and fa == fd and antes != depois:
                # ID trocado com o mesmo começo: não pode parecer "nada mudou"
                fd = f"{fd} (outro ID)"
            saida.append(
                {"campo": k, "nome": nomes.nome_campo(k, a.tabela), "antes": fa, "depois": fd}
            )
            continue

        # JSON (ex. permissões): só as sub-chaves que mudaram, uma por linha.
        if (
            a.operacao == "U" and isinstance(antes, dict) and isinstance(depois, dict)
            and not _e_marcador(antes) and not _e_marcador(depois)
        ):
            fa, fd = _folhas(antes), _folhas(depois)
            linhas = []
            for caminho in sorted(set(fa) | set(fd)):
                va, vd = fa.get(caminho), fd.get(caminho)
                # ausente e "não" são a mesma coisa numa permissão; 1 == True
                if va in (None, False) and vd in (None, False):
                    continue
                if va == vd:
                    continue
                rotulo = " › ".join(_ACOES_PERMISSAO.get(p, p.replace("_", " ")) for p in caminho)
                linhas.append({
                    "campo": f"{k}.{'.'.join(caminho)}",
                    "nome": f"{nomes.nome_campo(k, a.tabela)} › {rotulo}",
                    "antes": fmt(va),
                    "depois": fmt(vd),
                    # primeiro o que mudou de um valor para outro
                    "_ordem": 0 if va is not None and vd is not None else 1,
                })
            linhas.sort(key=lambda x: x["_ordem"])
            for linha in linhas:
                linha.pop("_ordem")
            saida.extend(linhas)
            continue

        def rotular(v, k=k):
            if k in alvo and v is not None and not isinstance(v, dict):
                nome = fk_nomes.get((alvo[k].name, str(v)))
                if nome:
                    return nome
            return fmt(v, k, a.tabela)

        antes_txt = rotular(antes) if a.operacao != "I" else None
        depois_txt = rotular(depois) if a.operacao != "D" else None
        if a.operacao == "I" and (a.tabela, k) in INTERRUPTORES and isinstance(depois, bool):
            # M-530 (06/12/2026): o 1º registro do número nasce com o padrão (Vendas Sim, Compras
            # Não): "Sim (padrão)". Ligado/desligado pela pessoa no 1º registro, a troca a partir do
            # padrão ("Compras (interruptor): Não → Sim").
            # M-530, revisão (06/12/2026): era "(padrão de produto novo)", mas o registro nasce
            # no 1º PUT de QUALQUER campo (a Margem de um produto antigo também), não quando o
            # produto nasce (Incluir, Copiar, o ERP e o estoque não gravam registro): dizer
            # "produto novo" ali enganava.
            padrao = INTERRUPTORES[(a.tabela, k)]
            if depois == padrao:
                depois_txt = f"{depois_txt} (padrão)"
            else:
                antes_txt = fmt(padrao, k, a.tabela)
        saida.append({
            "campo": k,
            "nome": nomes.nome_campo(k, a.tabela),
            "antes": antes_txt,
            "depois": depois_txt,
        })
    return saida


def alteracao_out(a, fk_nomes: dict) -> dict:
    if a.operacao == "X":
        nome_item = a.rotulo or ""
    else:
        nome_item = getattr(a, "item", None) or item(a, fk_nomes)
    return {
        "id": a.id,
        "tabela": a.tabela,
        "entidade": nomes.nome_tabela(a.tabela),
        "operacao": a.operacao,
        "verbo": nomes.VERBOS.get(a.operacao, "alterou"),
        "item": nome_item,
        "campos": campos(a, fk_nomes) if a.operacao != "X" else [],
        "vezes": 1,
    }


def o_que_fez(acao: str | None, operacao: str | None, tabela: str | None) -> str:
    """O que a pessoa fez: a frase do evento ou, sem ela, a primeira alteração ("alterou preço da
    célula"). É também o tipo do filtro da Ação (historico/lista.py)."""
    if acao:
        return nomes.frase_de_hoje(acao)
    if not operacao:
        return "ação"
    return f"{nomes.VERBOS.get(operacao, 'alterou')} {nomes.nome_tabela(tabela).lower()}"


def texto_da_acao(e, operacao: str | None, tabela: str | None, nome_item: str | None) -> str:
    """A coluna Ação, igual na tela e no Excel. `operacao`, `tabela` e `nome_item` são da primeira
    alteração do evento."""
    partes = [o_que_fez(e.acao, operacao, tabela), nome_item or e.itens_texto]
    mais = e.n_alteracoes - 1
    if mais > 0:
        partes.append(f"+{mais} {'alteração' if mais == 1 else 'alterações'}")
    if e.status >= 400:
        partes.append(COM_ERRO)
    return sem_codigo(" · ".join(p for p in partes if p))


def agrupar(saidas: list[dict]) -> list[dict]:
    """Iguais em sequência viram uma só com "vezes" (pedido do Bling com 3
    itens mudando igual aparecia 3 vezes)."""
    grupos: list[dict] = []
    for s in saidas:
        chave = (s["tabela"], s["operacao"], s["item"], json.dumps(s["campos"], sort_keys=True))
        if grupos and grupos[-1]["_chave"] == chave:
            grupos[-1]["vezes"] += 1
            continue
        grupos.append({**s, "_chave": chave})
    for g in grupos:
        g.pop("_chave")
    return grupos


async def congelar(session, req_id) -> str:
    """Resolve e grava o nome de cada item do pedido (coluna `item`) e devolve
    o texto de busca do evento."""
    from app.models import HistoricoAlteracao as HA  # noqa: N817

    linhas = (
        (await session.execute(select(HA).where(HA.req_id == req_id).order_by(HA.id)))
        .scalars()
        .all()
    )
    fk_nomes = await nomes_de_fk(session, linhas)
    vistos: list[str] = []
    for a in linhas:
        if a.operacao == "X":
            continue
        nome_item = item(a, fk_nomes)
        a.item = nome_item or None
        if nome_item and nome_item not in vistos:
            vistos.append(nome_item)
    return " | ".join(vistos)[:4000]


# Parâmetro do endereço (ou chave do corpo) → tabela, para dar nome ao item
# de uma ação que não muda o banco ("viu a senha da loja kia").
PARAMETROS_TABELA = {
    "store_info_id": "store_info",
    "marca_id": "marcas",
    "rede_id": "redes_sociais",
    "faturador_id": "nf_faturador",
    "company_id": "companies",
    "cert_id": "company_certificates",
    "product_id": "products",
    "logistica_id": "logistica",
    "status_id": "logistica_status",
    "pricing_product_id": "pricing_products",
    "pricing_account_id": "pricing_accounts",
    "banco_id": "bancos",
    # Admin › Celulares (09/12/2026): o nome do celular.
    "celular_id": "celulares",
    # Zap (Onda 4): o app, a conta e o número da tela "Números do WhatsApp". O
    # contato NÃO (a exclusão LGPD não pode escrever o nome dele no Histórico).
    "app_ref": "atendimento_zap_apps",
    "conta_ref": "atendimento_zap_contas",
    "numero_ref": "atendimento_zap_numeros",
}


async def nomes_da_acao(session, params: dict, corpo) -> str | None:
    pares: list[tuple[str, Any]] = [(k, v) for k, v in (params or {}).items()]
    if isinstance(corpo, dict):
        pares += [(k, v) for k, v in corpo.items() if k in PARAMETROS_TABELA]
    elif isinstance(corpo, list):  # envio em lote: [{pricing_product_id, …}, …]
        for x in corpo[:20]:
            if isinstance(x, dict):
                pares += [(k, v) for k, v in x.items() if k in PARAMETROS_TABELA]
    vistos: list[str] = []
    for k, v in pares:
        t = _tabela_meta(PARAMETROS_TABELA.get(k, ""))
        if t is None or "id" not in t.c:
            continue
        coluna = next((t.c[c] for c in ROTULOS if c in t.c), None)
        chave = _chave(t.c["id"], v)
        if coluna is None or chave is None:
            continue
        nome = (await session.execute(select(coluna).where(t.c["id"] == chave))).scalar_one_or_none()
        if nome and str(nome) not in vistos:
            vistos.append(str(nome))
    return " · ".join(vistos)[:1000] or None
