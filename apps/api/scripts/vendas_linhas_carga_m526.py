"""M-526 — as linhas da tela Vendas passam a nascer do cadastro (Produtos 2), mantendo o id das
linhas de hoje. Migração das linhas: SIMULA por padrão (06/12/2026).

Pedido do dono (05/12/2026): "Se o produto tiver a mesma descrição, o mesmo custo, a mesma condição
e a mesma categoria de venda, ele mostra um único produto (só muda a cor)." Base: P-522 e P-524.

A REGRA (itens 1–4) e o CASAMENTO (item 5) estão em services/pricing/linhas_do_cadastro (funções
puras: `agrupar` e `planejar`). Aqui: ler o cadastro e as linhas, mostrar o que muda (item 6) e, com
--gravar, gravar.

DE ONDE VEM CADA CAMPO (o que o Produtos 2 mostra):
  * Código, Nome, Formato (Tipo kit = Composto), Situação, Categoria e Custo: o CSV de produtos do
    ERP, pedido ao serviço erp pela rede interna (GET /api/erp-local/products.csv,
    settings.erp_interno_url — a mesma leitura da M-513) ou lido de --produtos-csv. Custo = a
    coluna "Custo inicial" (o cost_price, o que a coluna Custo da lista mostra).
  * Centro de custo, Cor, Condição, Produto modelo, Composição, Categoria de venda, Garantia e
    Vendas: produto_regras.lista (a função da lista do Produtos 2), com a linha achada como o ERP
    acha (importacao_estoque.linha_do_codigo). A Categoria de venda e a Garantia são as do produto
    desde a carga da M-525: sem ela gravada o roteiro PARA.
  * Descrição: o texto gravado no cadastro, como está (desde 09/12/2026; antes, o título limpo da
    lista — linhas_do_cadastro_leitura.descricao_do_cadastro).

SIMULAR (o padrão): conexão com default_transaction_read_only=on (o banco recusa qualquer escrita).
Por departamento: linhas antes/depois (com o que o Excel de 05/12 esperava), o de-para, os códigos
que mudam de linha, os cost_kit que mudam, os códigos em duas linhas, o preço por código e conta
antes × depois (toda diferença), os anúncios ativos que ficam sem linha ou trocam de linha e, à
parte, as linhas que seriam desativadas COM anúncio ativo, preço fixado ou cartão da Conferência —
essas NÃO são desativadas sem --desativar-protegidas. Número com mais de uma Descrição: PARADO
(lista; nada é gravado). --csv grava tudo (uma linha por diferença, ";", para o Excel).
"Anúncio ativo" = vínculo vivo (sem morto_desde) e não encerrado nem inativo.

GRAVAR (--gravar), numa transação só (ou entra tudo, ou nada):
  a) trava TODAS as linhas de pricing_products (FOR UPDATE, na ordem do id) e relê: se alguma mudou
     desde a leitura, para (nada gravado; rode de novo);
  b) CÓPIA COMPLETA de pricing_products em pricing_products_backup_m526_<AAAAMMDD> (cada linha
     inteira em jsonb e o que a carga fez com ela; "backup" no nome = fora do gatilho do Histórico);
  c) grava: reaproveitada (o mesmo id: troca sku, name, segment_id, garantia_meses, cost_kit*), nova
     (dono = o mais comum das linhas do departamento; department vazio, como o POST da tela; herda
     da linha de onde vieram mais números do grupo o preço de catálogo, o certificado, o "no
     catálogo", a prioridade antiga, o EAN e a pasta do MEGA de fotos e embalagens, com as
     contagens — linhas_do_cadastro.HERDADOS) e desativada (is_active falso; nunca apaga);
  d) Histórico como sistema, um evento por linha, com a ação "Carga das linhas de Vendas pelo
     cadastro (M-526)" e, quando um código muda de linha, de onde ele veio;
  e) commit.
  A cópia gravada é a CHAVE da parte 2 (item 7–9): a partir dela o acerto sozinho da linha
  (worker a cada 5 min + logo depois de mudar o produto no Produtos 2) passa a valer, a tela Vendas
  e o robô de kits deixam de criar linha e o POST/importar/excluir de linha recusam. O --desfazer
  desliga tudo isso de novo (vale a última ação: carga gravada ou desfeita). Carga, desfazer e
  acerto usam a mesma trava (pg_advisory_xact_lock) e nunca rodam juntos.

DESFAZER (--desfazer; com --gravar desfaz), pela cópia, da mais nova para a mais velha: a linha
que está como a carga deixou NAS COLUNAS DA CARGA volta ao que era (sku, name, segment_id,
garantia_meses, cost_kit*, is_active; o resto da linha — contagem do MEGA, EAN, Catálogo — fica
como está); a linha que a carga criou é apagada se nada pendurou nela e ninguém digitou nada nela
depois (senão, desativada e listada) — o que ela herdou da origem (EAN, pasta do MEGA…) foi a
carga que gravou, e o que o MEGA regrava em toda linha da pasta (as contagens, todo dia, e a
caixa — embalagens_path/url — quando a pasta de embalagens aparece, some ou recebe arquivo por
qualquer linha da pasta) não conta; pasta de fotos ou EAN trocados depois contam; a que alguém
mexeu depois nas colunas da carga NÃO é mexida (listada). A
garantia que muda (na carga e no desfazer) vira vigência (pricing_garantia_prazo), como no PATCH
da tela. Histórico: "Desfeito — …".

Uso (contêiner avulso da API, que aguenta publicação):
    cd /opt/davinci && docker compose -f docker-compose.yml -f docker-compose.prod.yml \\
      run --rm --no-deps -T api python -m scripts.vendas_linhas_carga_m526
  --simular                  só mostra (o padrão)
  --gravar                   grava (com a cópia antes)
  --desativar-protegidas     desativa também as linhas com anúncio/preço fixado/Conferência
  --desfazer                 mostra o que voltaria; com --gravar, desfaz
  --copia NOME               a cópia do desfazer (sem ela, a única que existe)
  --produtos-csv ARQ         o CSV de produtos do ERP (sem ele, pede ao serviço erp)
  --csv ARQ                  grava também tudo em CSV (";", para o Excel)
  --tudo                     mostra as listas inteiras no terminal (sem ele, as primeiras)
  --m584                     SIMULA a M-584 (07/12/2026: o Produto modelo sai da regra da linha;
                             a chave VENDAS_LINHAS_SEM_PRODUTO_MODELO desligada) — o mesmo acerto
                             com a chave ligada: linhas antes/depois, de-para (a que fica ← as que
                             saem), preço por grupo e conta, códigos em duas linhas, o item 5, os
                             pares que só a Categoria separa e a volta (desligar). Nunca grava.
"""

# ruff: noqa: T201, S608 — a saída é o terminal; o SQL montado só usa o schema da configuração e
# o nome fixo da cópia (conferido por regex), nunca texto de fora.

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.db as _db
from app.config import get_settings
from app.historico import sistema as historico_sistema
from app.historico.sql import TETO_POR_PEDIDO
from app.models import PricingAccount, PricingProduct
from app.models.pricing import CANAL_CATALOGO
from app.services.pricing import linhas_do_cadastro as ldc
from app.services.pricing import linhas_do_cadastro_acerto as acerto_svc
from app.services.pricing import linhas_do_cadastro_leitura as leitura_svc
from app.services.pricing.calc import calculate
from app.services.pricing.estoque_linha import pecas_da_linha
from app.services.pricing.linhas_do_cadastro_acerto import (
    PREFIXO_COPIA,
    TRAVA,
    registrar_garantia,
)
from app.services.produto_composicao import ordem_natural
from scripts.produto_fabricante_carga_m513 import CargaError, buscar_produtos_do_erp

MOTIVO = "Carga das linhas de Vendas pelo cadastro (M-526)"
MOTIVO_DESFAZER = f"Desfeito — {MOTIVO}"
POR_EVENTO = TETO_POR_PEDIDO  # linhas por evento do Histórico no desfazer
ESPERA_TRAVA = "10s"
# O Excel de 05/12 (Prévia 102), para comparar com o "depois".
ESPERADO = {"celular": "60 (+1)", "mala": "177", "eletro": "14"}
NOMES = {"celular": "Celular", "mala": "Mala", "eletro": "Eletro"}
MOSTRAR = 40  # itens por lista no terminal (sem --tudo)

# As seções da saída (também a coluna "Seção" do CSV).
S_DEPARA = "de-para"
S_MUDAM = "código muda de linha"
S_SAEM = "código sai da tela Vendas"
S_DUAS = "código em duas linhas hoje"
S_CUSTO_KIT = "cost_kit muda"
S_PRECO = "preço muda"
S_ANUNCIO_SEM = "anúncio ativo fica sem linha"
S_ANUNCIO_TROCA = "anúncio ativo troca de linha"
S_PROTEGIDA = "linha protegida (não desativo sem ok)"
S_LISTA = "lista"
S_FORA = "fora da tela Vendas"
S_PARADA = "PARADA"
# As linhas que ficam ativas depois (a reduzida é da M-584).
ATIVAS_DEPOIS = (ldc.REAPROVEITAR, ldc.CRIAR, ldc.PROTEGIDA, ldc.SEGURADA, ldc.REDUZIR)


# --------------------------------------------------------------- a leitura (o cadastro e as linhas)

# A leitura mora em services/pricing/linhas_do_cadastro_leitura (o acerto sozinho da linha, item 7,
# lê igual); os nomes ficam aqui também, como antes.
ProdutoErp = leitura_svc.ProdutoErp
Leitura = leitura_svc.Leitura
carregar_codigos = leitura_svc.carregar_codigos
ler_tudo = leitura_svc.ler_tudo
anuncios_antes = leitura_svc.anuncios_antes
ler_protecoes = leitura_svc.ler_protecoes
_ler_linhas = leitura_svc.ler_linhas


def ler_produtos_csv(texto: str) -> list[ProdutoErp]:
    """O CSV de produtos do ERP (";", UTF-8, com ou sem BOM) → os produtos, com o Custo ("Custo
    inicial"). Sem as colunas Código, Descrição, Tipo e Situação: `CargaError`."""
    try:
        return leitura_svc.ler_produtos_csv(texto)
    except leitura_svc.CadastroErpError as e:
        raise CargaError(str(e)) from e


# --------------------------------------------------------------- o que muda (item 6)


@dataclass
class Item:
    """Uma linha da saída e do CSV."""

    departamento: str
    secao: str
    codigos: str = ""
    antes: str = ""
    depois: str = ""
    conta: str = ""
    valor_antes: str = ""
    valor_depois: str = ""
    detalhe: str = ""

    def texto(self) -> str:
        partes = [p for p in (self.codigos, self.conta) if p]
        miolo = f"{self.antes} → {self.depois}" if (self.antes or self.depois) else ""
        valores = (
            f"{self.valor_antes} → {self.valor_depois}"
            if (self.valor_antes or self.valor_depois)
            else ""
        )
        return "  " + " | ".join([*partes, *(x for x in (miolo, valores, self.detalhe) if x)])


@dataclass
class Relatorio:
    plano: ldc.Plano
    itens: list[Item] = field(default_factory=list)
    contagens: dict[str, dict[str, int]] = field(default_factory=dict)

    def de(self, dept: str, secao: str) -> list[Item]:
        return [i for i in self.itens if i.departamento == dept and i.secao == secao]


def _brl(v: Decimal | None) -> str:
    return "—" if v is None else f"{Decimal(v):.2f}".replace(".", ",")


def _nome_hoje(leitura: Leitura, lid: UUID) -> str:
    """O nome da linha como está hoje."""
    return f"“{leitura.linha(lid).name}”"


def _nome(leitura: Leitura, plano: ldc.Plano, chave: str | None) -> str:
    """O nome da linha depois da carga (a nova, com "(nova)")."""
    if chave is None:
        return "(sem linha)"
    m = plano.da_chave().get(chave)
    if m is not None and m.acao in (ldc.REAPROVEITAR, ldc.CRIAR):
        return f"“{m.valor('name')}”" + (" (nova)" if m.acao == ldc.CRIAR else "")
    try:
        return f"“{leitura.linha(UUID(chave)).name}”"
    except (ValueError, StopIteration):
        return chave


def _rotulo_conta(c: PricingAccount) -> str:
    return f"{c.name} (kit {c.kit_number or 1}{', catálogo' if c.canal == CANAL_CATALOGO else ''})"


def _produto_depois(m: ldc.Mudanca, leitura: Leitura) -> SimpleNamespace:
    """A linha depois, para o cálculo do preço. O preço de catálogo: o da linha reaproveitada;
    na linha nova, o que ela herda da origem (sem origem, nenhum: as colunas de catálogo ficam
    "—")."""
    return SimpleNamespace(
        **{f"cost_kit{k}": m.valor(f"cost_kit{k}") for k in ldc.KITS},
        preco_catalogo=m.valor("preco_catalogo"),
    )


def _produto_antes(linha: ldc.LinhaHoje, leitura: Leitura) -> SimpleNamespace:
    return SimpleNamespace(
        **{f"cost_kit{k}": linha.custos[k - 1] for k in ldc.KITS},
        preco_catalogo=linha.preco_catalogo,
    )


def _ean_curto(ean: str | None) -> str:
    """O EAN da linha, curto: "EAN 7908855913182"; o separado por código ("dg052: 7908…, dg053:
    7908…") vira "EAN de 2 códigos"; sem EAN, "EAN —"."""
    texto = (ean or "").strip()
    if not texto:
        return "EAN —"
    if ":" in texto:
        n = sum(1 for parte in texto.split(",") if parte.partition(":")[2].strip())
        return f"EAN de {n} código{'s' if n != 1 else ''}"
    return f"EAN {texto if len(texto) <= 20 else texto[:19] + '…'}"


def texto_herda(m: ldc.Mudanca, leitura: Leitura) -> str:
    """O que a linha nova herda da origem (curto): "herda da origem: preço catálogo 1290,00,
    certificado Anatel 01234-22, pasta do MEGA Malas/P8 Sinal, EAN 7908000000001" (+ ", no
    catálogo" e ", prioridade sp" quando a origem tem)."""
    if m.acao != ldc.CRIAR or m.origem is None:
        return ""
    cert = m.valor("certificacao_id")
    partes = [
        f"preço catálogo {_brl(m.valor('preco_catalogo'))}",
        f"certificado {leitura.certificados.get(cert, 'sem nome') if cert else '—'}",
        f"pasta do MEGA {(m.valor('fotos_path') or '').strip() or '—'}",
        _ean_curto(m.valor("ean")),
    ]
    if m.valor("in_catalog"):
        partes.append("no catálogo")
    if m.valor("prioridade_estoque"):
        partes.append(f"prioridade {m.valor('prioridade_estoque')}")
    return "herda da origem: " + ", ".join(partes)


def _preco(conta: PricingAccount, produto, override, tipo, leitura: Leitura) -> Decimal | None:
    base = leitura.contas_por_id.get(conta.conta_base_id) if conta.canal == CANAL_CATALOGO else None
    return calculate(conta, produto, override, tipo, conta_base=base).price


def montar_relatorio(
    plano: ldc.Plano, leitura: Leitura, antes_anuncios: Mapping[str, list[tuple[int, list[str]]]]
) -> Relatorio:
    rel = Relatorio(plano)
    res = plano.resultado
    add = rel.itens.append
    por_id = {linha.id: linha for linha in leitura.linhas}
    for p in plano.paradas:
        add(Item("", S_PARADA, detalhe=p))
    for rotulo, linhas in res.listas.items():
        for t in linhas:
            add(Item("", S_LISTA, antes=rotulo, detalhe=t))
    fora_por_motivo: dict[str, list[str]] = defaultdict(list)
    for numero, motivo in res.fora.items():
        if motivo != ldc.FORA_INATIVO:
            fora_por_motivo[motivo].append(numero)
    for motivo, nums in sorted(fora_por_motivo.items()):
        nums.sort(key=ordem_natural)
        add(Item("", S_FORA, codigos=", ".join(nums), detalhe=f"{motivo} ({len(nums)})"))

    for d in ldc.DEPARTAMENTOS:
        muds = [m for m in plano.mudancas if m.departamento == d]
        conta = Counter(m.acao for m in muds)
        antes_n = sum(1 for linha in leitura.linhas if linha.ativa and linha.departamento == d)
        depois_n = sum(conta[a] for a in ATIVAS_DEPOIS)
        rel.contagens[d] = {"antes": antes_n, "depois": depois_n, **conta}
        # De-para.
        for m in sorted(muds, key=lambda m: (m.acao, m.valor("name") or "")):
            if m.acao == ldc.REAPROVEITAR:
                partes = []
                for col in ldc.COLUNAS:
                    if col in m.novos and col not in ("is_active",):
                        partes.append(_mudou(col, m, leitura))
                add(
                    Item(
                        d,
                        S_DEPARA,
                        antes=f"[{ldc.REAPROVEITAR}] {m.linha.id} {m.linha.rotulo}",
                        depois=f"“{m.valor('name')}” [{m.valor('sku')}]",
                        detalhe="; ".join(p for p in partes if p) or "sem mudança",
                    )
                )
            elif m.acao == ldc.CRIAR:
                origem = f"origem {m.origem.id} {m.origem.rotulo}" if m.origem else "sem origem"
                herda = texto_herda(m, leitura)
                add(
                    Item(
                        d,
                        S_DEPARA,
                        antes=f"[{ldc.CRIAR}]",
                        depois=f"“{m.valor('name')}” [{m.valor('sku')}]",
                        detalhe=(
                            f"{leitura.nome_seg.get(m.valor('segment_id'), '?')}; custo "
                            f"{_brl(m.valor('cost_kit1'))}; garantia {m.valor('garantia_meses')}; "
                            f"{origem}" + (f"; {herda}" if herda else "")
                        ),
                    )
                )
            else:
                add(
                    Item(
                        d,
                        S_PROTEGIDA if m.acao == ldc.PROTEGIDA else S_DEPARA,
                        antes=f"[{m.acao}] {m.linha.id} {m.linha.rotulo}",
                        detalhe="; ".join(m.motivos),
                    )
                )
            if m.acao == ldc.REAPROVEITAR:
                for k in ldc.KITS:
                    col = f"cost_kit{k}"
                    if col in m.novos:
                        add(
                            Item(
                                d,
                                S_CUSTO_KIT,
                                antes=f"“{m.linha.name}”",
                                depois=f"“{m.valor('name')}”",
                                conta=f"kit {k}",
                                valor_antes=_brl(m.linha.custos[k - 1]),
                                valor_depois=_brl(m.novos[col]),
                            )
                        )
        # Códigos que mudam de linha / saem / em duas linhas.
        for numero in sorted(plano.antes, key=ordem_natural):
            ids = plano.antes[numero]
            if not any(por_id[i].departamento == d for i in ids):
                continue
            depois = plano.depois.get(numero)
            antes_txt = " e ".join(_nome_hoje(leitura, i) for i in ids)
            if len(ids) > 1:
                add(
                    Item(
                        d,
                        S_DUAS,
                        codigos=numero,
                        antes=antes_txt,
                        depois=_nome(leitura, plano, depois),
                    )
                )
            if depois is None:
                add(
                    Item(
                        d,
                        S_SAEM,
                        codigos=numero,
                        antes=antes_txt,
                        depois="(sem linha)",
                        detalhe=res.fora.get(numero, ""),
                    )
                )
            elif {str(i) for i in ids} != {depois}:
                add(
                    Item(
                        d,
                        S_MUDAM,
                        codigos=numero,
                        antes=antes_txt,
                        depois=_nome(leitura, plano, depois),
                    )
                )
        for m in muds:
            if m.acao != ldc.REAPROVEITAR and m.acao != ldc.DESATIVAR:
                continue
            fica = set(pecas_da_linha(m.valor("sku"))) if m.acao == ldc.REAPROVEITAR else set()
            for c in sorted(m.linha.codigos - fica, key=ordem_natural):
                if c in plano.antes or c in plano.depois:
                    continue  # número do cadastro: já saiu acima
                add(
                    Item(
                        d,
                        S_SAEM,
                        codigos=c,
                        antes=f"“{m.linha.name}”",
                        depois="(sem linha)",
                        detalhe="código da linha que não está no cadastro",
                    )
                )
        for numero in sorted(plano.depois, key=ordem_natural):
            if numero in plano.antes or numero not in res.numeros:
                continue
            if res.numeros[numero].principal.departamento != d:
                continue
            if numero in res.kit_do_aparelho:
                continue
            add(
                Item(
                    d,
                    S_MUDAM,
                    codigos=numero,
                    antes="(sem linha)",
                    depois=_nome(leitura, plano, plano.depois[numero]),
                )
            )
        _precos(rel, d, leitura)
        _anuncios(rel, d, leitura, antes_anuncios.get(d, []))
    return rel


def _mudou(col: str, m: ldc.Mudanca, leitura: Leitura) -> str:
    antes = ldc._valor_hoje(m.linha, col)
    depois = m.novos[col]
    if col == "segment_id":
        return (
            f"Categoria de venda {leitura.nome_seg.get(antes, '—')} → "
            f"{leitura.nome_seg.get(depois, '—')}"
        )
    if col.startswith("cost_kit"):
        return f"{col} {_brl(antes)} → {_brl(depois)}"
    if col == "garantia_meses":
        return f"garantia {antes} → {depois}"
    if col == "sku":
        a, b = set(pecas_da_linha(antes)), set(pecas_da_linha(depois))
        sai, entra = sorted(a - b, key=ordem_natural), sorted(b - a, key=ordem_natural)
        if not sai and not entra:
            return "sku só no formato"
        return "sku " + "; ".join(
            x
            for x in (
                f"entram {', '.join(entra)}" if entra else "",
                f"saem {', '.join(sai)}" if sai else "",
            )
            if x
        )
    if col == "name":
        return f"nome “{antes}” → “{depois}”"
    return f"{col} {antes} → {depois}"


def _precos(rel: Relatorio, d: str, leitura: Leitura) -> None:
    """Preço por código e conta antes × depois: os números que andam juntos (mesma linha antes e
    mesma depois) num item por conta com diferença."""
    plano = rel.plano
    mud = plano.da_chave()
    pares: dict[tuple[UUID | None, str], list[str]] = defaultdict(list)
    for m in plano.mudancas:
        if m.grupo is None or m.departamento != d:
            continue
        for numero in m.grupo.numeros:
            for b in plano.antes.get(numero) or [None]:
                pares[(b, m.chave)].append(numero)
    contas = leitura.contas.get(d, [])
    for (b, chave), nums in sorted(pares.items(), key=lambda kv: ordem_natural(kv[1][0])):
        m = mud[chave]
        depois = _produto_depois(m, leitura)
        tipo_depois = leitura.tipo_de.get(m.valor("segment_id"))
        linha_antes = leitura.linha(b) if b is not None else None
        antes = _produto_antes(linha_antes, leitura) if linha_antes is not None else None
        tipo_antes = leitura.tipo_de.get(linha_antes.segment_id) if linha_antes else None
        for conta in contas:
            pa = (
                _preco(conta, antes, leitura.overrides.get((b, conta.id)), tipo_antes, leitura)
                if antes is not None
                else None
            )
            ovr = leitura.overrides.get((m.linha.id, conta.id)) if m.linha is not None else None
            pd = _preco(conta, depois, ovr, tipo_depois, leitura)
            if pa != pd:
                rel.itens.append(
                    Item(
                        d,
                        S_PRECO,
                        codigos=", ".join(nums),
                        antes=_nome_hoje(leitura, b) if b else "(sem linha)",
                        depois=_nome(leitura, plano, chave),
                        conta=_rotulo_conta(conta),
                        valor_antes=_brl(pa),
                        valor_depois=_brl(pd),
                    )
                )


def _anuncios(
    rel: Relatorio, d: str, leitura: Leitura, antes: Sequence[tuple[int, list[str]]]
) -> None:
    plano = rel.plano
    depois_idx = ldc.IndiceLinhas(
        d,
        [
            (m.chave, pecas_da_linha(m.valor("sku")))
            for m in plano.mudancas
            if m.departamento == d and m.acao != ldc.DESATIVAR
        ]
        # As congeladas do acerto (M-584) ficam como estão, com os códigos de hoje.
        + [(str(x.id), x.codigos) for x in fora_do_plano(plano) if x.departamento == d],
    )
    conta_da_integ: dict[UUID, str] = {}
    for c in leitura.contas.get(d, []):
        if c.integration_id is not None:
            conta_da_integ.setdefault(c.integration_id, c.name)
    for n, linhas_antes in antes:
        if not linhas_antes:
            continue
        integ, anuncio, variacao, sku = leitura.anuncios[n]
        linhas_depois = depois_idx.anuncio(sku)
        if set(linhas_antes) == set(linhas_depois):
            continue
        rel.itens.append(
            Item(
                d,
                S_ANUNCIO_SEM if not linhas_depois else S_ANUNCIO_TROCA,
                codigos=sku,
                conta=f"{conta_da_integ.get(integ, integ)} {anuncio}"
                + (f"/{variacao}" if variacao else ""),
                antes=" e ".join(_nome_hoje(leitura, UUID(k)) for k in linhas_antes),
                depois=" e ".join(_nome(leitura, plano, k) for k in linhas_depois) or "(sem linha)",
            )
        )


def _mostrar(itens: Sequence[Item], tudo: bool, saida: Callable[[str], None]) -> None:
    for i in itens if tudo else itens[:MOSTRAR]:
        saida(i.texto())
    if not tudo and len(itens) > MOSTRAR:
        saida(f"  … e mais {len(itens) - MOSTRAR} (todas com --tudo ou no --csv)")


# As seções longas saem juntas no terminal: um item por par "linha antes → linha depois" (com as
# contas/anúncios de exemplo); o CSV leva uma linha por diferença.
_JUNTAR: dict[str, tuple[Callable[[Item], str], Callable[[Item], str]]] = {
    S_PRECO: (
        lambda i: f"{i.codigos} | {i.antes} → {i.depois}",
        lambda i: f"{i.conta} {i.valor_antes} → {i.valor_depois}",
    ),
    S_ANUNCIO_SEM: (lambda i: f"{i.antes} → {i.depois}", lambda i: f"{i.codigos} ({i.conta})"),
    S_ANUNCIO_TROCA: (lambda i: f"{i.antes} → {i.depois}", lambda i: f"{i.codigos} ({i.conta})"),
}
EXEMPLOS = 3


def _juntar(secao: str, itens: Sequence[Item], tudo: bool) -> list[Item]:
    chave, exemplo = _JUNTAR[secao]
    grupos: dict[str, list[Item]] = {}
    for i in itens:
        grupos.setdefault(chave(i), []).append(i)
    out = []
    for k, its in grupos.items():
        mostra = its if tudo else its[:EXEMPLOS]
        texto = "; ".join(exemplo(i) for i in mostra) + (" …" if len(its) > len(mostra) else "")
        out.append(Item("", secao, codigos=k, detalhe=f"{len(its)}: {texto}"))
    return out


def imprimir(
    rel: Relatorio,
    *,
    gravar: bool,
    desativar_protegidas: bool = False,
    tudo: bool = False,
    saida: Callable[[str], None] = print,
) -> None:
    saida(
        "M-526 — linhas da tela Vendas pelo cadastro: GRAVANDO (com a cópia antes)"
        if gravar
        else "M-526 — linhas da tela Vendas pelo cadastro: SIMULAÇÃO, nada é gravado "
        "(para gravar, --gravar)"
    )
    if desativar_protegidas:
        saida("  (--desativar-protegidas: as linhas com anúncio/preço fixado/Conferência também)")
    paradas = [i for i in rel.itens if i.secao == S_PARADA]
    if paradas:
        saida(f"\nPARADO — {len(paradas)} caso(s); nada pode ser gravado até resolver:")
        _mostrar(paradas, True, saida)
    saida("\nResumo (linhas ativas):")
    for d in ldc.DEPARTAMENTOS:
        c = rel.contagens.get(d, {})
        saida(
            f"  {NOMES[d]}: hoje {c.get('antes', 0)} → depois {c.get('depois', 0)} (o Excel de "
            f"05/12 esperava {ESPERADO[d]}) — reaproveitadas {c.get(ldc.REAPROVEITAR, 0)}, novas "
            f"{c.get(ldc.CRIAR, 0)}, desativadas {c.get(ldc.DESATIVAR, 0)}, protegidas "
            f"{c.get(ldc.PROTEGIDA, 0)}, seguras {c.get(ldc.SEGURADA, 0)}"
        )
    secoes = (
        (S_DEPARA, "De-para das linhas"),
        (S_MUDAM, "Códigos que mudam de linha"),
        (S_SAEM, "Códigos que saem da tela Vendas"),
        (S_CUSTO_KIT, "cost_kit que mudam"),
        (S_DUAS, "Códigos em duas linhas hoje (ficam só na do grupo)"),
        (S_PRECO, "Preço por código e conta, antes × depois (só as diferenças)"),
        (S_ANUNCIO_SEM, "Anúncios ativos que ficam sem linha"),
        (S_ANUNCIO_TROCA, "Anúncios ativos que trocam de linha"),
        (
            S_PROTEGIDA,
            "Linhas que seriam desativadas COM anúncio ativo, preço fixado ou cartão da "
            "Conferência (NÃO desativo sem --desativar-protegidas)",
        ),
    )
    for d in ldc.DEPARTAMENTOS:
        saida(f"\n==================== {NOMES[d]} ====================")
        for secao, titulo in secoes:
            itens = rel.de(d, secao)
            if secao in _JUNTAR and itens:
                juntos = _juntar(secao, itens, tudo)
                saida(f"\n{titulo}: {len(itens)} (em {len(juntos)} grupos)")
                _mostrar(juntos, tudo, saida)
                continue
            saida(f"\n{titulo}: {len(itens)}")
            _mostrar(itens, tudo, saida)
    listas = [i for i in rel.itens if i.secao == S_LISTA]
    saida("\n==================== Listas (todos os departamentos) ====================")
    for rotulo in dict.fromkeys(i.antes for i in listas):
        doms = [Item("", S_LISTA, detalhe=i.detalhe) for i in listas if i.antes == rotulo]
        saida(f"\n{rotulo}: {len(doms)}")
        _mostrar(doms, tudo, saida)
    fora = [i for i in rel.itens if i.secao == S_FORA]
    saida("\nFora da tela Vendas (não criam nem desativam linha):")
    for i in fora:
        saida(f"  {i.detalhe}: {i.codigos}")


def escrever_csv(rel: Relatorio, caminho: str) -> None:
    with open(caminho, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(
            [
                "Departamento",
                "Seção",
                "Códigos",
                "Antes",
                "Depois",
                "Conta",
                "Valor antes",
                "Valor depois",
                "Detalhe",
            ]
        )
        for i in rel.itens:
            w.writerow(
                [
                    NOMES.get(i.departamento, ""),
                    i.secao,
                    i.codigos,
                    i.antes,
                    i.depois,
                    i.conta,
                    i.valor_antes,
                    i.valor_depois,
                    i.detalhe,
                ]
            )


# --------------------------------------------------------------- simular / gravar


def _engine_so_leitura(nome: str = "simular", *, isolation_level: str | None = None):
    """A conexão da SIMULAÇÃO: o banco recusa qualquer escrita (default_transaction_read_only).
    `isolation_level` (M-584: REPEATABLE READ) = todas as leituras veem a mesma foto do banco."""
    s = get_settings()
    extra = {"isolation_level": isolation_level} if isolation_level else {}
    return create_async_engine(
        s.database_url,
        pool_size=1,
        max_overflow=0,
        **extra,
        connect_args={
            "server_settings": {
                "application_name": f"{s.app_name}-m526-{nome}",
                "default_transaction_read_only": "on",
            }
        },
    )


def _q(nome: str) -> str:
    return '"' + nome.replace('"', '""') + '"'


def tabela_da_copia(dia: date | None = None) -> str:
    nome = PREFIXO_COPIA + (dia or date.today()).strftime("%Y%m%d")
    assert re.fullmatch(r"[a-z0-9_]+", nome)
    return nome


def _copia_sql(tabela: str) -> str:
    if not re.fullmatch(re.escape(PREFIXO_COPIA) + r"\d{8}", tabela):
        raise CargaError(f"“{tabela}” não é uma cópia desta carga ({PREFIXO_COPIA}AAAAMMDD).")
    return f"{_q(get_settings().database_schema)}.{_q(tabela)}"


def _tabela_linhas() -> str:
    return f"{_q(get_settings().database_schema)}.pricing_products"


_CRIAR_COPIA = (
    "CREATE TABLE IF NOT EXISTS {alvo} ("
    "id bigserial PRIMARY KEY, linha_id uuid NOT NULL, acao text NOT NULL, grupo text, "
    "linha_antes jsonb, linha_deixada jsonb, "
    "guardado_em timestamptz NOT NULL DEFAULT now(), desfeito_em timestamptz)"
)
_T = PricingProduct.__table__


async def planejar_tudo(
    session: AsyncSession,
    produtos: Sequence[ProdutoErp],
    *,
    desativar_protegidas: bool = False,
) -> tuple[ldc.Plano, Leitura, Relatorio]:
    """Lê (só leitura), aplica a regra e monta o que mostrar."""
    leitura = await ler_tudo(session)
    codigos = await carregar_codigos(session, produtos)
    resultado = ldc.agrupar(codigos)
    antes = anuncios_antes(leitura)
    protecoes = await ler_protecoes(session, leitura, antes)
    plano = ldc.planejar(
        resultado, leitura.linhas, protecoes=protecoes, desativar_protegidas=desativar_protegidas
    )
    if not leitura.carga_m525:
        plano.paradas.append(
            "a carga de Vendas da M-525 não está gravada: a Categoria de venda e a Garantia ainda "
            "não são as do produto"
        )
    try:
        ldc.ordem_de_gravar(plano)
    except ValueError as e:
        plano.paradas.append(str(e))
    return plano, leitura, montar_relatorio(plano, leitura, antes)


def _acao_historico(m: ldc.Mudanca) -> str:
    veio = ldc.texto_veio_de(m)
    if m.acao == ldc.CRIAR:
        return f"{MOTIVO}: linha nova" + (f"; {veio}" if veio else "")
    if m.acao == ldc.DESATIVAR:
        return f"{MOTIVO}: linha desativada (nenhum produto do cadastro ficou nela)"
    return f"{MOTIVO}: {veio}" if veio else MOTIVO


async def gravar(
    session: AsyncSession, plano: ldc.Plano, leitura: Leitura, *, dia: date | None = None
) -> Counter:
    """(a)…(d): trava e confere, guarda a cópia completa, grava com o Histórico. NÃO faz commit."""
    await session.execute(text(f"SET LOCAL lock_timeout = '{ESPERA_TRAVA}'"))
    # Uma gravação de linhas por vez: a carga, o desfazer e o acerto sozinho (item 7).
    await session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": TRAVA})
    agora, _ = await _ler_linhas(session, leitura.raiz_de, travar=True)
    if {x.id: x for x in agora} != {x.id: x for x in leitura.linhas}:
        raise CargaError(
            "As linhas da tela Vendas mudaram entre a leitura e a trava. Nada foi gravado: rode de "
            "novo."
        )
    tabela = tabela_da_copia(dia)
    copia = _copia_sql(tabela)
    await session.execute(text(_CRIAR_COPIA.format(alvo=copia)))
    da_linha = {m.linha.id: m for m in plano.gravam if m.linha is not None}
    todas = (
        await session.execute(
            text(f"SELECT p.id, to_jsonb(p)::text FROM {_tabela_linhas()} p ORDER BY p.id")
        )
    ).all()
    await session.execute(
        text(
            f"INSERT INTO {copia} (linha_id, acao, grupo, linha_antes) "
            "VALUES (:linha_id, :acao, :grupo, CAST(:antes AS jsonb))"
        ),
        [
            {
                "linha_id": lid,
                "acao": da_linha[lid].acao if lid in da_linha else "",
                "grupo": (
                    da_linha[lid].grupo.sku
                    if lid in da_linha and da_linha[lid].grupo is not None
                    else None
                ),
                "antes": antes,
            }
            for lid, antes in todas
        ],
    )
    donos = ldc.dono_por_departamento(leitura.linhas)
    feito: Counter = Counter()
    for m in ldc.ordem_de_gravar(plano):
        req_id = uuid4()
        await historico_sistema.marcar(session, req_id)
        if m.acao == ldc.CRIAR:
            dono = donos.get(m.departamento)
            if dono is None:
                raise CargaError(f"Sem dono para a linha nova de {m.departamento}. Nada gravado.")
            novo_id = uuid4()
            # department fica vazio (NULL, como o POST da tela): sem citar a coluna, nem o tipo.
            await session.execute(_T.insert().values(id=novo_id, user_id=dono, **m.novos))
            await session.execute(
                text(
                    f"INSERT INTO {copia} (linha_id, acao, grupo) VALUES (:linha_id, :acao, :grupo)"
                ),
                {"linha_id": novo_id, "acao": ldc.CRIAR, "grupo": m.grupo.sku if m.grupo else None},
            )
            m.chave_nova = str(novo_id)
            metodo, rota = "POST", "/api/pricing/products"
        else:
            assert m.linha is not None
            await session.execute(
                _T.update().where(_T.c.id == m.linha.id).values(**m.novos, updated_at=func.now())
            )
            # A garantia que muda vira vigência (pricing_garantia_prazo), como no PATCH da tela.
            if "garantia_meses" in m.novos and await registrar_garantia(
                session, m.linha.id, m.linha.garantia_meses, m.novos["garantia_meses"]
            ):
                feito["vigências da garantia"] += 1
            metodo, rota = "PATCH", f"/api/pricing/products/{m.linha.id}"
        feito[m.acao] += 1
        feito["eventos no Histórico"] += bool(
            await historico_sistema.registrar(
                session, req_id, metodo=metodo, rota=rota, acao=_acao_historico(m)
            )
        )
    await historico_sistema.desmarcar(session)
    await session.execute(
        text(
            f"UPDATE {copia} c SET linha_deixada = to_jsonb(p) - 'updated_at' "
            f"FROM {_tabela_linhas()} p WHERE p.id = c.linha_id AND c.guardado_em = now() "
            "AND c.acao <> '' AND c.desfeito_em IS NULL"
        )
    )
    feito["linhas na cópia"] = len(todas)
    return feito


async def rodar(
    session: AsyncSession,
    produtos: Sequence[ProdutoErp],
    *,
    gravar_: bool,
    desativar_protegidas: bool = False,
    saida: Callable[[str], None] = print,
    dia: date | None = None,
    csv_saida: str | None = None,
    tudo: bool = False,
) -> tuple[ldc.Plano, Counter]:
    """Planeja, mostra e — só com `gravar_` e sem parada — grava num commit só."""
    plano, leitura, rel = await planejar_tudo(
        session, produtos, desativar_protegidas=desativar_protegidas
    )
    imprimir(rel, gravar=gravar_, desativar_protegidas=desativar_protegidas, tudo=tudo, saida=saida)
    if csv_saida:
        escrever_csv(rel, csv_saida)
        saida(f"\nTudo em CSV: {csv_saida}")
    feito: Counter = Counter()
    if not gravar_:
        await session.rollback()
        if plano.paradas:
            fim = "PARADO: resolva os casos acima antes de gravar."
        elif not plano.gravam:
            fim = "As linhas já estão como o cadastro: nada a gravar."
        else:
            fim = "Para gravar: --gravar"
        saida(f"\nSIMULAÇÃO — nada foi gravado. {fim}")
        return plano, feito
    if plano.paradas:
        await session.rollback()
        saida("\nPARADO — nada foi gravado: resolva os casos acima e rode de novo.")
        return plano, feito
    if not plano.gravam:
        await session.rollback()
        saida("\nNada a gravar (as linhas já estão como o cadastro): nenhuma cópia criada.")
        return plano, feito
    try:
        feito = await gravar(session, plano, leitura, dia=dia)
    except Exception:
        await session.rollback()
        raise
    await session.commit()
    saida(f"\nGravado. Cópia completa das linhas em {tabela_da_copia(dia)}.")
    for nome, n in feito.items():
        saida(f"  {nome}: {n}")
    return plano, feito


# --------------------------------------------------------------- desfazer


APAGAR, DEVOLVER, DESLIGAR, JA_FOI = (
    "apagar",
    "devolver",
    "desativar (tem coisa pendurada)",
    "já foi",
)
_VOLTAM = ("sku", "name", "segment_id", "garantia_meses", *(f"cost_kit{k}" for k in ldc.KITS))
# As colunas que a carga grava. "Alguém mexeu depois" = mudou UMA DESTAS: o resto da linha muda
# todo dia por robô (a recontagem do MEGA grava midias_contadas_em de toda linha com pasta às
# 07h25; o custo do Bling, bling_cost_price) e pela tela (EAN, Catálogo) sem tirar a linha do
# desfazer — senão, um dia depois da carga, nenhuma linha com pasta do MEGA voltava.
_DA_CARGA = (*_VOLTAM, "is_active")
# Na linha NOVA, "alguém mexeu depois" olha a linha inteira (o que ela herdou da origem — EAN,
# pasta do MEGA… — foi a carga que gravou: está na `deixada`), MENOS o que o MEGA regrava em TODA
# linha da mesma pasta de fotos (a linha nova herda a pasta: sem isto, um dia depois da carga
# nenhuma linha nova seria apagada): as contagens (robô das 07h25, services/mega_midias._aplicar)
# e a caixa — embalagens_path/embalagens_url, que o robô iguala ao que o MEGA tem (pasta de
# embalagens que nasce ou some) e que o envio de embalagem por QUALQUER linha da pasta grava em
# todas (routers/pricing_mega). A caixa fica no MEGA e na linha de origem (mesma pasta): apagar a
# nova não perde nada. Pasta de fotos ou EAN trocados depois contam.
_RECONTAGEM_DO_MEGA = (
    "fotos_count",
    "videos_count",
    "embalagens_count",
    "midias_contadas_em",
    "embalagens_path",
    "embalagens_url",
)


def _como_a_carga_deixou(atual: Mapping, deixada: Mapping) -> bool:
    return all(atual.get(c) == deixada.get(c) for c in _DA_CARGA)


def _nova_como_a_carga_deixou(atual: Mapping, deixada: Mapping) -> bool:
    """A linha nova inteira está como a carga deixou (fora a recontagem do MEGA)?"""
    chaves = (set(atual) | set(deixada)) - set(_RECONTAGEM_DO_MEGA)
    return all(atual.get(c) == deixada.get(c) for c in chaves)


@dataclass
class Volta:
    id: int
    linha_id: UUID
    acao_carga: str
    antes: dict | None
    deixada: dict | None
    acao: str = ""
    detalhe: str = ""
    nome: str = ""


async def copias_existentes(session: AsyncSession) -> list[str]:
    nomes = (
        await session.execute(
            text(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = :s "
                "AND table_name LIKE :p ORDER BY table_name"
            ),
            {"s": get_settings().database_schema, "p": PREFIXO_COPIA + "%"},
        )
    ).scalars()
    return [n for n in nomes if re.fullmatch(re.escape(PREFIXO_COPIA) + r"\d{8}", n)]


def planejar_desfazer(
    voltas: Sequence[Volta], atuais: Mapping[UUID, dict | None], penduradas: set[UUID]
) -> None:
    """O que fazer com cada linha da cópia (da mais nova para a mais velha), sobre o estado de
    agora (`atuais`: linha → to_jsonb sem updated_at, ou None), atualizando-o a cada passo. PURA."""
    estado = dict(atuais)
    for v in voltas:
        atual = estado.get(v.linha_id)
        v.nome = (atual or v.deixada or {}).get("name", "")
        if atual is None:
            if v.acao_carga == ldc.CRIAR:
                v.acao, v.detalhe = JA_FOI, "a linha que a carga criou já não existe"
            else:
                v.detalhe = "a linha não existe mais: não mexo"
            continue
        if v.deixada is None or not _como_a_carga_deixou(atual, v.deixada):
            v.detalhe = "alguém mexeu na linha depois da carga: não mexo"
            continue
        if v.acao_carga == ldc.CRIAR:
            # Linha nova em que alguém digitou algo (EAN, Catálogo, pasta do MEGA…) ou com coisa
            # pendurada: desativa e guarda; apagar só a que está inteira como a carga deixou. O que
            # ela herdou da origem (preço de catálogo, certificado, EAN, pasta do MEGA…) foi a
            # própria carga que gravou: está na `deixada` e não conta como "digitou"; a recontagem
            # do MEGA também não (`_nova_como_a_carga_deixou`).
            if v.linha_id in penduradas or not _nova_como_a_carga_deixou(atual, v.deixada):
                v.acao = DESLIGAR
                v.detalhe = (
                    "a linha nova já tem preço/conferência/Ads/fotos ou dado digitado: desativo, "
                    "não apago"
                )
                estado[v.linha_id] = {**atual, "is_active": False}
            else:
                v.acao = APAGAR
                estado[v.linha_id] = None
            continue
        v.acao = DEVOLVER
        novo = dict(atual)
        for col in (*_VOLTAM, "is_active"):
            novo[col] = (v.antes or {}).get(col)
        estado[v.linha_id] = novo


async def _penduradas(session: AsyncSession, ids: Sequence[UUID]) -> set[UUID]:
    """As linhas com alguma coisa pendurada (qualquer tabela com chave para pricing_products)."""
    if not ids:
        return set()
    schema = get_settings().database_schema
    fks = (
        await session.execute(
            text(
                "SELECT n.nspname, r.relname, a.attname FROM pg_constraint c "
                "JOIN pg_class r ON r.oid = c.conrelid "
                "JOIN pg_namespace n ON n.oid = r.relnamespace "
                "JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1] "
                "WHERE c.contype = 'f' AND c.confrelid = CAST(:alvo AS regclass)"
            ),
            {"alvo": f"{_q(schema)}.pricing_products"},
        )
    ).all()
    out: set[UUID] = set()
    for esquema, tabela, coluna in fks:
        achados = await session.execute(
            text(
                f"SELECT DISTINCT {_q(coluna)} FROM {_q(esquema)}.{_q(tabela)} "
                f"WHERE {_q(coluna)} = ANY(CAST(:ids AS uuid[]))"
            ),
            {"ids": [str(i) for i in ids]},
        )
        out |= {UUID(str(x)) for x in achados.scalars() if x is not None}
    return out


async def _atuais(session: AsyncSession, ids: Sequence[UUID], travar: bool) -> dict[UUID, dict]:
    if not ids:
        return {}
    if travar:
        await session.execute(text(f"SET LOCAL lock_timeout = '{ESPERA_TRAVA}'"))
        # Uma gravação de linhas por vez: a carga, o desfazer e o acerto sozinho (item 7).
        await session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": TRAVA})
        await session.execute(
            select(_T.c.id).where(_T.c.id.in_(ids)).order_by(_T.c.id).with_for_update()
        )
    linhas = await session.execute(
        text(
            f"SELECT p.id, (to_jsonb(p) - 'updated_at')::text FROM {_tabela_linhas()} p "
            "WHERE p.id = ANY(CAST(:ids AS uuid[]))"
        ),
        {"ids": [str(i) for i in ids]},
    )
    return {UUID(str(i)): json.loads(j) for i, j in linhas.all()}


def _valor_coluna(col: str, v):
    if v is None:
        return None
    if col.startswith("cost_kit"):
        return Decimal(str(v))
    if col == "segment_id":
        return UUID(str(v))
    return v


async def desfazer(
    session: AsyncSession,
    *,
    gravar_: bool,
    copia: str | None = None,
    saida: Callable[[str], None] = print,
) -> tuple[list[Volta], Counter]:
    """Desfaz a carga pela cópia (sem `gravar_`, só mostra). Um commit só, no fim."""
    feito: Counter = Counter()
    existentes = await copias_existentes(session)
    if copia is None:
        if len(existentes) != 1:
            await session.rollback()
            saida(
                "Nada a desfazer: não achei nenhuma cópia desta carga."
                if not existentes
                else "Há mais de uma cópia desta carga; escolha uma com --copia: "
                + ", ".join(existentes)
            )
            return [], feito
        copia = existentes[0]
    elif copia not in existentes:
        await session.rollback()
        saida(f"Nada a desfazer: não achei a cópia {copia}.")
        return [], feito
    alvo = _copia_sql(copia)
    saida(
        f"M-526 — DESFAZER pela cópia {copia}: "
        + (
            "DESFAZENDO"
            if gravar_
            else "SIMULAÇÃO, nada é gravado (para desfazer, --desfazer --gravar)"
        )
    )
    linhas = (
        await session.execute(
            text(
                f"SELECT id, linha_id, acao, linha_antes::text, linha_deixada::text FROM {alvo} "
                "WHERE desfeito_em IS NULL AND acao <> '' ORDER BY guardado_em DESC, id DESC"
            )
        )
    ).all()
    voltas = [
        Volta(
            i,
            UUID(str(lid)),
            acao,
            json.loads(a) if a is not None else None,
            json.loads(dj) if dj is not None else None,
        )
        for i, lid, acao, a, dj in linhas
    ]
    ids = sorted({v.linha_id for v in voltas}, key=str)
    atuais = await _atuais(session, ids, travar=gravar_)
    criadas = [v.linha_id for v in voltas if v.acao_carga == ldc.CRIAR]
    planejar_desfazer(voltas, atuais, await _penduradas(session, criadas))
    saida("\nLinha | O que a carga fez | O que volta")
    for v in voltas:
        saida(
            f"  {v.linha_id} “{v.nome}” | {v.acao_carga} | {v.acao or 'NÃO mexo'}"
            + (f" — {v.detalhe}" if v.detalhe else "")
        )
    acoes = Counter(v.acao for v in voltas)
    saida("\nContagens:")
    for chave_acao, nome in (
        (DEVOLVER, "linhas que voltam ao que eram"),
        (APAGAR, "linhas novas apagadas"),
        (DESLIGAR, "linhas novas com coisa pendurada (desativadas)"),
        (JA_FOI, "linhas novas que já não existem"),
        ("", "NÃO mexo (alguém mexeu depois)"),
    ):
        saida(f"  {nome}: {acoes[chave_acao]}")
    if not gravar_:
        await session.rollback()
        saida("\nSIMULAÇÃO — nada foi desfeito. Para desfazer: --desfazer --gravar")
        return voltas, feito
    feitas = [v for v in voltas if v.acao]
    # A chave única: as devolvidas na ordem que não bate no meio do caminho.
    devolver = {str(v.linha_id): v for v in feitas if v.acao == DEVOLVER}
    try:
        ordem = ldc.ordenar_trocas(
            [
                (
                    k,
                    (atuais.get(v.linha_id) or {}).get("user_id"),
                    (atuais.get(v.linha_id) or {}).get("department"),
                    (atuais.get(v.linha_id) or {}).get("sku"),
                    (v.antes or {}).get("sku"),
                )
                for k, v in devolver.items()
            ]
        )
    except ValueError as e:
        await session.rollback()
        raise CargaError(f"Não dá para desfazer em ordem: {e}. Nada foi desfeito.") from e
    em_ordem = [v for v in feitas if v.acao != DEVOLVER] + [devolver[k] for k in ordem]
    partes = [em_ordem[i : i + POR_EVENTO] for i in range(0, len(em_ordem), max(1, POR_EVENTO))]
    for n, parte in enumerate(partes, start=1):
        req_id = uuid4()
        await historico_sistema.marcar(session, req_id)
        for v in parte:
            if v.acao == APAGAR:
                await session.execute(_T.delete().where(_T.c.id == v.linha_id))
            elif v.acao == DESLIGAR:
                await session.execute(
                    _T.update()
                    .where(_T.c.id == v.linha_id)
                    .values(is_active=False, updated_at=func.now())
                )
            elif v.acao == DEVOLVER:
                antes = v.antes or {}
                valores = {c: _valor_coluna(c, antes.get(c)) for c in _VOLTAM}
                valores["is_active"] = bool(antes.get("is_active", True))
                await session.execute(
                    _T.update()
                    .where(_T.c.id == v.linha_id)
                    .values(**valores, updated_at=func.now())
                )
                # A garantia que volta vira vigência, como na carga.
                if await registrar_garantia(
                    session,
                    v.linha_id,
                    (atuais.get(v.linha_id) or {}).get("garantia_meses"),
                    valores["garantia_meses"],
                ):
                    feito["vigências da garantia"] += 1
            await session.execute(
                text(f"UPDATE {alvo} SET desfeito_em = now() WHERE id = :id"), {"id": v.id}
            )
            feito[v.acao] += 1
        feito["eventos no Histórico"] += bool(
            await historico_sistema.registrar(
                session,
                req_id,
                metodo="PATCH",
                rota="/api/pricing/products",
                acao=MOTIVO_DESFAZER
                if len(partes) == 1
                else f"{MOTIVO_DESFAZER} (parte {n} de {len(partes)})",
            )
        )
    await historico_sistema.desmarcar(session)
    await session.commit()
    saida(
        f"\nDesfeito ({len(feitas)} linhas). A cópia {copia} fica, com essas linhas marcadas como "
        "desfeitas."
    )
    return voltas, feito


# --------------------------------------------------------------- linha de comando


# --------------------------------------------------------------- M-584: a simulação (nunca grava)

# 07/12/2026 08:27 (o pedido), para comparar.
ESPERADO_M584 = {
    "mala": "174 → 76 (35 grupos de 133 linhas; saem 98, todas protegidas; 1.085 pares iguais)",
    "celular": "56",
    "eletro": "14",
}
FUSO = ZoneInfo("America/Sao_Paulo")
S4_JUNTA = "M-584 juntada (fica ← saem)"
S4_REDUZ = "M-584 reduzida (protegida com código fora)"
S4_PRECO = "M-584 preço do grupo por conta diferente"
S4_DUAS = "M-584 código em duas linhas ativas"
S4_DIF = "M-584 item 5 (diferente da que fica)"
S4_CATEG = "M-584 só a Categoria de venda separa"
S4_VOLTA = "M-584 volta (desligar)"
S4_VOLTA_MUDA = "M-584 volta: código em linha diferente de hoje"
S4_PEND = "M-584 pendência do acerto"


def _criada(linha: ldc.LinhaHoje | None) -> str:
    if linha is None or linha.criada_em is None:
        return "sem data"
    return linha.criada_em.astimezone(FUSO).strftime("%d/%m/%Y")


def _curto(lid: UUID | str) -> str:
    return str(lid)[:8]


def _preco_hoje(conta: PricingAccount, linha: ldc.LinhaHoje, leitura: Leitura) -> Decimal | None:
    return _preco(
        conta,
        _produto_antes(linha, leitura),
        leitura.overrides.get((linha.id, conta.id)),
        leitura.tipo_de.get(linha.segment_id),
        leitura,
    )


def _preco_depois(conta: PricingAccount, m: ldc.Mudanca, leitura: Leitura) -> Decimal | None:
    ovr = leitura.overrides.get((m.linha.id, conta.id)) if m.linha is not None else None
    return _preco(
        conta,
        _produto_depois(m, leitura),
        ovr,
        leitura.tipo_de.get(m.valor("segment_id")),
        leitura,
    )


def fora_do_plano(plano: ldc.Plano) -> list[ldc.LinhaHoje]:
    """As linhas ativas que o plano não traz (as congeladas do acerto, `plano_do_acerto`): ficam
    como estão. Na carga (plano inteiro) não há nenhuma."""
    no_plano = {m.linha.id for m in plano.mudancas if m.linha is not None}
    return [
        x
        for x in plano.linhas
        if x.ativa and x.departamento in ldc.DEPARTAMENTOS and x.id not in no_plano
    ]


def planejar_volta(
    plano: ldc.Plano,
    codigos: Sequence[ldc.Codigo],
    protecoes: Mapping[UUID, Sequence[str]],
) -> tuple[ldc.Plano, list[str]]:
    """Item 9: a chave desligada DEPOIS de gravar o plano — o acerto (com o Produto modelo na
    regra) sobre as linhas como o plano as deixaria (`ldc.aplicar`). PURA."""
    depois = ldc.aplicar(plano)
    res = ldc.agrupar(codigos)
    pv = ldc.planejar(res, depois, reativar=True)
    if pv.com(ldc.DESATIVAR):
        pv = ldc.planejar(res, depois, protecoes=protecoes, reativar=True)
    return ldc.plano_do_acerto(pv)


def montar_m584(
    plano: ldc.Plano,
    leitura: Leitura,
    pendencias: Sequence[str],
    volta: ldc.Plano,
) -> Relatorio:
    """O que a M-584 (item 8) pede para mostrar, por departamento."""
    rel = Relatorio(plano)
    add = rel.itens.append
    por_chave = plano.da_chave()
    saem_de: dict[str, list[ldc.Mudanca]] = defaultdict(list)
    for m in plano.mudancas:
        if m.acao == ldc.DESATIVAR and m.juntada_em:
            saem_de[m.juntada_em[0]].append(m)
    hoje_ativas = Counter(
        x.departamento for x in leitura.linhas if x.ativa and x.departamento in ldc.DEPARTAMENTOS
    )
    # As congeladas (número com mais de uma Descrição) ficam fora do plano do acerto, mas
    # continuam ativas: entram no "depois" e no "na volta".
    congeladas = Counter(x.departamento for x in fora_do_plano(plano))
    volta_ativas = Counter(m.departamento for m in volta.mudancas if m.acao in ATIVAS_DEPOIS)
    volta_ativas.update(x.departamento for x in fora_do_plano(volta))
    vchave = volta.da_chave()
    for d in ldc.DEPARTAMENTOS:
        muds = [m for m in plano.mudancas if m.departamento == d]
        acoes = Counter(m.acao for m in muds)
        juntadas = [m for m in muds if m.acao == ldc.DESATIVAR and m.juntada_em]
        grupos = [k for k in saem_de if k in por_chave and por_chave[k].departamento == d]
        c = {
            "antes": hoje_ativas[d],
            "depois": sum(acoes[a] for a in ATIVAS_DEPOIS) + congeladas[d],
            "congeladas (ficam como estão)": congeladas[d],
            "grupos com juntada": len(grupos),
            "linhas nesses grupos": len(grupos) + len(juntadas),
            "saem (juntadas)": len(juntadas),
            "saem protegidas": sum(1 for m in juntadas if m.motivos),
            "reduzidas": acoes[ldc.REDUZIR],
            "na volta": volta_ativas[d],
            "na volta: linhas novas": sum(
                1 for m in volta.mudancas if m.acao == ldc.CRIAR and m.departamento == d
            ),
            "na volta: saíram e não voltam": sum(
                1
                for m in juntadas
                if getattr(vchave.get(m.chave), "acao", None) != ldc.REAPROVEITAR
            ),
            # A reduzida perdeu os códigos juntados: na volta ela não casa com o grupo dela (o
            # grupo ganha linha nova) — o preço fixado e o Ads continuam na reduzida.
            "na volta: reduzidas que não voltam ao grupo": sum(
                1
                for m in muds
                if m.acao == ldc.REDUZIR and getattr(vchave.get(m.chave), "grupo", None) is None
            ),
            **{f"[{a}]": n for a, n in acoes.items()},
        }
        contas = leitura.contas.get(d, [])
        pares = iguais = 0
        for chave in sorted(grupos, key=lambda k: por_chave[k].valor("name") or ""):
            fica = por_chave[chave]
            saem = sorted(saem_de[chave], key=lambda m: str(m.chave))
            add(
                Item(
                    d,
                    S4_JUNTA,
                    codigos=fica.valor("sku"),
                    antes=" + ".join(
                        f"{m.chave} “{m.linha.name}” ({_criada(m.linha)}"
                        + (f"; {'; '.join(m.motivos)}" if m.motivos else "")
                        + ")"
                        for m in saem
                    ),
                    depois=f"{fica.chave} “{fica.valor('name')}” ({_criada(fica.linha)}) FICA",
                    detalhe=f"{len(saem) + 1} linhas → 1; "
                    f"{len(pecas_da_linha(fica.valor('sku')))} códigos",
                )
            )
            linhas = [x.linha for x in [fica, *saem] if x.linha is not None]
            for conta in contas:
                hoje = [_preco_hoje(conta, x, leitura) for x in linhas]
                depois = _preco_depois(conta, fica, leitura)
                pares += 1
                if len({*hoje, depois}) == 1:
                    iguais += 1
                    continue
                add(
                    Item(
                        d,
                        S4_PRECO,
                        codigos=f"“{fica.valor('name')}”",
                        conta=_rotulo_conta(conta),
                        antes=" / ".join(
                            f"{_curto(x.id)} {_brl(p)}" for x, p in zip(linhas, hoje, strict=True)
                        ),
                        depois=_brl(depois),
                    )
                )
        c["pares grupo × conta"] = pares
        c["pares com o mesmo preço"] = iguais
        rel.contagens[d] = c
        for m in muds:
            if m.acao != ldc.REDUZIR:
                continue
            add(
                Item(
                    d,
                    S4_REDUZ,
                    codigos=m.valor("sku"),
                    antes=f"{m.chave} {m.linha.rotulo}",
                    depois=" e ".join(f"{k} “{por_chave[k].valor('name')}”" for k in m.juntada_em),
                    detalhe="; ".join(m.motivos),
                )
            )
        # Volta (item 9): a linha que ficou com o grupo — com o que ela fica e quem disputava.
        for chave in grupos:
            fica = por_chave[chave]
            if fica.linha is None:
                continue
            mv = vchave.get(str(fica.linha.id))
            cods = set(pecas_da_linha(fica.valor("sku")))
            disputa: Counter = Counter()
            for g in volta.resultado.grupos:
                if g.departamento == d:
                    n = len(cods & set(g.numeros))
                    if n:
                        disputa[(g.produto_modelo or "sem modelo", g.nome)] += n
            fica_com = (
                f"fica com “{mv.grupo.nome}” modelo {mv.grupo.produto_modelo or '—'} "
                f"({len(mv.grupo.numeros)} códigos)"
                if mv is not None and mv.grupo is not None
                else f"fica {mv.acao if mv else 'como está'}"
            )
            voltam = [
                f"{_curto(x.linha.id)} ({x.grupo.produto_modelo or '—'})"
                for x in volta.mudancas
                if x.grupo is not None
                and x.linha is not None
                and not x.linha.ativa
                and x.linha.id in {s.linha.id for s in saem_de[chave]}
            ]
            add(
                Item(
                    d,
                    S4_VOLTA,
                    codigos=f"{fica.linha.id} “{fica.valor('name')}”",
                    antes="disputavam: "
                    + ", ".join(
                        f"{mod} ({n})"
                        for (mod, _), n in sorted(disputa.items(), key=lambda kv: (-kv[1], kv[0]))
                    ),
                    depois=fica_com,
                    detalhe=("voltam " + ", ".join(voltam)) if voltam else "",
                )
            )
        for numero in sorted(plano.antes, key=ordem_natural):
            hoje_ids = {str(i) for i in plano.antes[numero]}
            if leitura.linha(plano.antes[numero][0]).departamento != d:
                continue
            na_volta = volta.depois.get(numero)
            if na_volta is not None and na_volta not in hoje_ids:
                add(
                    Item(
                        d,
                        S4_VOLTA_MUDA,
                        codigos=numero,
                        antes=" e ".join(
                            f"{_curto(i)} {_nome_hoje(leitura, UUID(i))}" for i in hoje_ids
                        ),
                        depois=f"{_curto(na_volta)} {_nome(leitura, volta, na_volta)}",
                    )
                )
    for t in plano.avisos:
        add(Item("", S4_DUAS, detalhe=t))
    for t in ldc.diferencas_das_juntadas(plano):
        add(Item("", S4_DIF, detalhe=t))
    for t in plano.resultado.listas.get(ldc.L_SO_CATEGORIA, []):
        add(Item("", S4_CATEG, detalhe=t))
    ja = (ldc.P_DUAS_LINHAS, ldc.P_JUNTADA_DIFERENTE, ldc.P_REDUZIDA_BATE)
    for t in pendencias:
        if not t.startswith(ja):
            add(Item("", S4_PEND, detalhe=t))
    return rel


def imprimir_m584(
    rel: Relatorio, rel526: Relatorio, *, tudo: bool, saida: Callable[[str], None] = print
) -> None:
    saida(
        "M-584 — o Produto modelo sai da regra da linha (itens 1, 3 e 4): SIMULAÇÃO, nada é "
        "gravado (a chave VENDAS_LINHAS_SEM_PRODUTO_MODELO continua desligada)"
    )
    paradas = rel.plano.paradas
    if paradas:
        saida(f"\nPARADO — {len(paradas)} caso(s) (o acerto não gravaria nada):")
        for p in paradas:
            saida(f"  {p}")
    saida("\nResumo (linhas ativas):")
    for d in ldc.DEPARTAMENTOS:
        c = rel.contagens.get(d, {})
        saida(
            f"  {NOMES[d]}: hoje {c.get('antes', 0)} → depois {c.get('depois', 0)} "
            f"(esperado {ESPERADO_M584[d]})"
        )
        saida("    " + "; ".join(f"{k} {v}" for k, v in c.items() if k not in ("antes", "depois")))
    secoes_dept = (
        (S4_JUNTA, "De-para (a que FICA ← as que saem, com o que fica guardado nelas)"),
        (S4_REDUZ, "Protegidas reduzidas aos códigos que nenhuma outra linha tem"),
        (S4_PRECO, "Preço do grupo por conta: linhas com preço diferente (o resto é igual)"),
        (S4_VOLTA, "Volta (item 9): a que ficou, ao desligar"),
        (S4_VOLTA_MUDA, "Volta: códigos que não voltam para a linha de hoje"),
    )
    secoes_526 = (
        (S_PRECO, "Preço por código e conta, antes × depois (só as diferenças)"),
        (S_SAEM, "Códigos que saem da tela Vendas"),
        (S_ANUNCIO_SEM, "Anúncios ativos que ficam sem linha"),
        (S_ANUNCIO_TROCA, "Anúncios ativos que trocam de linha (passam para a que fica)"),
    )
    for d in ldc.DEPARTAMENTOS:
        saida(f"\n==================== {NOMES[d]} ====================")
        for secao, titulo in secoes_dept:
            itens = rel.de(d, secao)
            saida(f"\n{titulo}: {len(itens)}")
            _mostrar(itens, tudo, saida)
        for secao, titulo in secoes_526:
            itens = rel526.de(d, secao)
            if secao in _JUNTAR and itens:
                juntos = _juntar(secao, itens, tudo)
                saida(f"\n{titulo}: {len(itens)} (em {len(juntos)} grupos)")
                _mostrar(juntos, tudo, saida)
                continue
            saida(f"\n{titulo}: {len(itens)}")
            _mostrar(itens, tudo, saida)
    saida("\n==================== Todos os departamentos ====================")
    for secao, titulo in (
        (S4_DUAS, "Códigos em duas linhas ativas no fim (item 6)"),
        (S4_DIF, "Item 5: a que sai com algo diferente da que fica"),
        (S4_CATEG, "Pares que só a Categoria de venda separa"),
        (S4_PEND, "Pendências do acerto"),
    ):
        itens = [i for i in rel.itens if i.secao == secao]
        saida(f"\n{titulo}: {len(itens)}")
        _mostrar(itens, tudo, saida)


async def simular_m584(
    session: AsyncSession,
    produtos: Sequence[ProdutoErp],
    *,
    saida: Callable[[str], None] = print,
    tudo: bool = False,
    csv_saida: str | None = None,
) -> ldc.Plano:
    """M-584 item 8: o acerto como ficaria com a chave ligada (o mesmo `planejar` do acerto, com
    `juntar=True`), o que a M-526 já mostra (preço por código e conta, anúncios) e a volta. Só
    leitura: quem chama passa a sessão do `_engine_so_leitura` (com REPEATABLE READ: o acerto de 5
    em 5 min e as pessoas podem gravar no meio das leituras, e "antes" e "depois" têm de bater)."""
    plano, pendencias, _, _ = await acerto_svc.planejar(session, produtos, juntar=True)
    leitura = await ler_tudo(session)
    antes = anuncios_antes(leitura)
    protecoes = await ler_protecoes(session, leitura, antes)
    volta, _ = planejar_volta(plano, await carregar_codigos(session, produtos), protecoes)
    rel = montar_m584(plano, leitura, pendencias, volta)
    rel526 = montar_relatorio(plano, leitura, antes)
    imprimir_m584(rel, rel526, tudo=tudo, saida=saida)
    if csv_saida:
        tudo_junto = Relatorio(plano, itens=[*rel.itens, *rel526.itens])
        escrever_csv(tudo_junto, csv_saida)
        saida(f"\nTudo em CSV: {csv_saida}")
    await session.rollback()
    saida("\nSIMULAÇÃO — nada foi gravado; a chave continua desligada.")
    return plano


def _argumentos(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="vendas_linhas_carga_m526",
        description="M-526: as linhas da tela Vendas pelo cadastro (simula por padrão).",
    )
    modo = p.add_mutually_exclusive_group()
    modo.add_argument("--simular", action="store_true", help="só mostra (o padrão)")
    modo.add_argument("--gravar", action="store_true", help="grava, com a cópia completa antes")
    p.add_argument(
        "--desativar-protegidas",
        action="store_true",
        help="desativa também as linhas com anúncio ativo, preço fixado ou cartão da Conferência",
    )
    p.add_argument("--desfazer", action="store_true", help="desfaz pela cópia (com --gravar)")
    p.add_argument("--copia", help="a tabela da cópia do desfazer (pricing_products_backup_m526_…)")
    p.add_argument("--produtos-csv", help="o CSV de produtos do ERP (sem ele, pede ao serviço erp)")
    p.add_argument("--csv", help="grava também tudo em CSV neste arquivo")
    p.add_argument("--tudo", action="store_true", help="listas inteiras no terminal")
    p.add_argument(
        "--m584",
        action="store_true",
        help="simula a M-584 (o Produto modelo fora da regra da linha); nunca grava",
    )
    return p.parse_args(argv)


async def _produtos(args: argparse.Namespace) -> list[ProdutoErp]:
    if args.produtos_csv:
        texto = Path(args.produtos_csv).read_bytes().decode("utf-8-sig")
    else:
        texto = await buscar_produtos_do_erp()
    return ler_produtos_csv(texto)


async def _rodar(args: argparse.Namespace) -> int:
    try:
        if args.m584:
            if args.gravar or args.desfazer or args.desativar_protegidas:
                print(
                    "--m584 só simula: sem --gravar, --desfazer ou --desativar-protegidas "
                    "(quem grava é o acerto, com a chave ligada).",
                    file=sys.stderr,
                )
                return 2
            produtos = await _produtos(args)
            engine = _engine_so_leitura("m584", isolation_level="REPEATABLE READ")
            try:
                async with async_sessionmaker(engine, expire_on_commit=False)() as session:
                    plano = await simular_m584(
                        session, produtos, tudo=args.tudo, csv_saida=args.csv
                    )
            finally:
                await engine.dispose()
            return 3 if plano.paradas else 0
        if args.desfazer:
            if args.gravar:
                async with _db.SessionLocal() as session:
                    await desfazer(session, gravar_=True, copia=args.copia)
                return 0
            engine = _engine_so_leitura("desfazer")
            try:
                async with async_sessionmaker(engine, expire_on_commit=False)() as session:
                    await desfazer(session, gravar_=False, copia=args.copia)
            finally:
                await engine.dispose()
            return 0
        produtos = await _produtos(args)
        opcoes = {
            "desativar_protegidas": args.desativar_protegidas,
            "csv_saida": args.csv,
            "tudo": args.tudo,
        }
        if args.gravar:
            async with _db.SessionLocal() as session:
                plano, _ = await rodar(session, produtos, gravar_=True, **opcoes)
            return 3 if plano.paradas else 0
        engine = _engine_so_leitura()
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as session:
                plano, _ = await rodar(session, produtos, gravar_=False, **opcoes)
        finally:
            await engine.dispose()
        return 3 if plano.paradas else 0
    except CargaError as e:
        print(str(e), file=sys.stderr)
        return 2


def main(argv: list[str] | None = None) -> int:
    return asyncio.run(_rodar(_argumentos(argv)))


if __name__ == "__main__":
    sys.exit(main())
