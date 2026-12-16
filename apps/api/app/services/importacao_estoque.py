"""Importação × Estoque: os produtos da Importação vêm do Estoque (M-270, 02/12/2026).

Pedido do dono (02/12/2026, aprovado com fotos na Prévia 75): "Os produtos vão vir da tabela de
estoque". Antes, GET /api/importacao/products trazia uma linha por registro de `import_products`,
com nome e código digitados, e produto novo só entrava pelo "Criar produto".

As regras, item a item do pedido:

1. LINHA = numeração (o código sem a tag de envio, `produto_regras.sku_base`) que tem produto do
   Estoque (`products`) SIMPLES e ATIVO — as regras de services/pricing/estoque_linha: sem "+" nem
   formato 'E'; situação 'A' ou vazia — com o Compras = Sim (M-519; antes, a Condição "Novo") e o
   Centro de custo (o escolhido no produto; vazio, o herdado) do departamento (Celular, Eletro ou
   Mala). Código da linha: o da linha, se é um desses; senão o primeiro que não é .sp (A–Z); por
   fim, o .sp (`escolher`).
2. Condição, centro, cor, Produto modelo e China: `produto_regras.lista`, UMA chamada por leitura
   com todos os simples ativos, sem o escopo de quem abriu (a rota pede só importacao.view). A
   linha da Tabela de Preços e a categoria — que no Estoque a tela do ERP manda para
   POST /api/produto-regras/lista — são achadas aqui, no servidor, com as regras do ERP:
   `linha_do_codigo` (= erp_local/price_table._line_code sobre a mesma cópia das linhas, em ordem
   de id) e a categoria = o nome em `product_categories` do `products.category` (como
   nf_emissao_gerar._PRODUTOS_SEGMENTO_SQL e services/departamento).
3. A linha que FALTA NASCE SOZINHA (`sincronizar_linhas`), ao ler a lista ou a contagem: grava em
   `import_products` a que falta no departamento (categoria, sku, modelo_bling = o nome, custo_bling
   = o custo; o resto no padrão; sem linha na aba Kit). Trava (advisory lock da transação) só
   quando falta linha; dentro dela as linhas são lidas de novo; numeração comparada sem maiúscula e
   sem espaços; INSERT … ON CONFLICT DO NOTHING (sem alvo): duas pessoas abrindo juntas não
   duplicam nem dão erro. Falhou: vai para o registro e a lista sai assim mesmo. Fica no Histórico
   como "Sistema" (app/historico/sistema). Nada vai ao Bling.
4. A linha gravada só SAI DA RESPOSTA COM CERTEZA (`fica_na_resposta`): o número tem Compras =
   Não ou é kit (M-519); a numeração existe no Estoque sem nenhum simples ativo; ou, em todos os
   simples ativos dela, o centro está preenchido e é de outro departamento (a Condição deixou de
   contar na M-519). Centro em branco, não achado (excluído conta como não existir), erro na
   leitura ou quantidade em lote aberto: fica. Nada é apagado (nem linha nem quantidade): volta
   quando o produto volta.
5. TROCA DE CÓDIGO: a linha cujo código não existe mais no Estoque (nem inativo; excluído conta
   como não existir), com outro simples ativo da mesma numeração que não seja .sp, passa a ter esse
   código, se nenhuma outra linha o usa. A mesma linha: id, quantidades, valores e destinos
   escolhidos ficam. O `updated_at` fica o mesmo: a DUIMP da nota escolhe, entre as linhas da mesma
   base, a mais recente (nf_emissao_gerar._DUIMP_BASE_SQL) — trocar o código não pode mudar qual.
   Revisão de 02/12/2026 (`pode_trocar` e `duimp_igual`):
   - "Não existe MAIS" = existiu e saiu. Código que a pessoa digitou e que ainda não está no Bling
     ("Criar produto", SKU editado na célula) NÃO é trocado: só troca com sinal de que o código
     existiu no Estoque — o id do Bling da linha é o de um produto da mesma numeração (o Bling
     trocou o código e manteve o id: dg088.pi, dg089.pi, dg101.ra na cópia de 18/11), o código
     está no Estoque como excluído ('E'), a linha foi criada no Bling pela Importação ('sent') ou
     tem quantidade em algum lote (dg087.pi no AG299). E nunca troca: linha com o "Enviar pro
     Bling" na fila ou com erro ('pending'/'error'); linha criada ou mudada nos últimos
     `TROCA_ESPERA`; linha cujo código atual foi posto por uma PESSOA (Histórico: "Criar produto"
     ou SKU mudado) e que não foi criada no Bling depois disso. Fora disso, a tela só mostra o
     código do Estoque em `codigo_estoque`, sem regravar o sku.
   - A DUIMP que a nota e a etiqueta leem da Importação (pelo SKU exato e pela base) tem de sair
     igual para o código antigo e para o novo; se mudaria, não troca e fica no registro
     ("importacao_troca_bloqueada_duimp") para a equipe resolver.
   - O id do Bling: o Bling, ao trocar o código, mantém o id — o da linha passa a ser o do
     produto do código novo (o mais recente, se houver mais de um), e o "Enviar pro Bling" segue
     pulando ("já enviado") em vez de criar no Bling um código que já existe; a entrada de
     estoque do lote (services/import_lote_bling_stock) usa esse id. Sem o id do produto novo, o
     da linha fica vazio e o `bling_sync_status` também (não fica "Enviado" sem id).
6. Campos novos da resposta (`campos_do_estoque`; vazio = null): codigo_estoque (sem produto, o
   sku), nome_estoque (Product.name; sem produto, modelo_bling), cor (a do Estoque, só na
   resposta), china (a da lista), produto_modelo, produto_modelo_fabricante (o da M-250 pelo
   sku_base; M-514: só o gravado, vazio = null) e centro_custo.
7. GET /api/importacao/categoria-counts conta as mesmas linhas (`fica_na_resposta`).

A leitura do Estoque (`vista_do_estoque`) fica guardada 60 s no processo (a tela relê a cada 60 s
e pede a lista e a contagem juntas): o que muda no Estoque aparece em até 60 s. As linhas da
Importação nunca vêm do guardado: são lidas a cada pedido.

M-519 (06/12/2026), pedido do dono (05/12/2026): "Só vai aparecer na planilha de compras os
produtos com flag de compra marcados com sim e de composição simples." O interruptor Compras da
M-518 (`produto_regras.compras`, pela chave sku_base: todas as tags do número juntas; sem registro
= Não) entra no lugar da Condição "Novo", que deixa de contar:
- item 1: a linha NASCE com Compras = Sim no número, o número não é kit (a regra da M-518,
  services/produto_compras_vendas.kits: código com "+" ou Composto no cadastro) e o centro do
  departamento. Salvado com Compras = Sim nasce; Insumos não tem aba (não nasce em nenhuma). Código
  da linha: `escolher`, como antes (uma linha por número);
- item 4: Compras = Não (ou kit) SAI da resposta e da contagem. Exceção: com quantidade em lote
  aberto fica, com a dica `DICA_COMPRAS_DESLIGADO` (`dica_da_linha`), até o lote fechar. O resto
  do item 4 fica como era (só o centro preenchido e de outro departamento tira; a Condição não
  conta mais). Nada é apagado: a linha volta igual (mesmo id, DUIMP, NCM e quantidades) quando o
  Compras é ligado de novo — e não nasce outra, porque a numeração já tem linha no departamento.
Compras e kit são lidos com o Estoque (`VistaEstoque.compras`), duas consultas a mais por leitura.
O PUT do Compras no Produtos 2 limpa o guardado (routers/produto_regras): a tela vê a troca na
próxima leitura, sem esperar os 60 s. Revisão: a leitura que estava no meio quando o PUT limpou
(`vista_do_estoque`) lê de novo e não guarda a vista de antes do PUT.

M-615 (07/12/2026), pedido do dono: "Toda vez que um produto é apagado da tabela de produtos, ele
deve automaticamente ser apagado da tabela de compras". Excluir no Estoque › Produtos (lixeira ou
API, product.delete) só marca "deleted" no cadastro do ERP; a cópia `products` só mudava na leitura
diária. Agora:
- a SITUAÇÃO vem também do cadastro do ERP, pela MESMA leitura do acerto da Vendas (o CSV de
  produtos, services/pricing/linhas_do_cadastro_leitura; `situacoes_do_erp`), a cada leitura da
  vista (60 s). Só o "deleted" conta (`excluidos_do_erp`): o código marcado assim vale como excluído
  ('E') — sai dos simples ativos e do que existe; os outros dados e a regra do Inativo continuam os
  da cópia. Código que o cadastro não traz, ou leitura que falha: como antes;
- item 4: o NÚMERO com todos os códigos (os da cópia e os do cadastro) marcados "deleted" sai da
  resposta e da contagem (`VistaEstoque.numeros_excluidos`) — o "só excluído: fica" vale só quando
  o cadastro não confirma. Com quantidade em lote aberto, fica até o lote fechar. Nada é apagado:
  religado no cadastro (e com o Compras = Sim), volta a mesma linha;
- a prévia da lixeira (POST /api/importacao/previa-exclusao, só leitura): `efeito_da_exclusao`
  sobre a vista como ficaria sem os códigos (`depois_de_excluir`).

CUSTO PELO ESTOQUE (11/12/2026), pedido do Marco com a tela: "ao mudar o custo de um produto na
tabela de estoque, as cafeteiras não atualizaram na tabela de compras, sendo que era para elas
estarem coligadas entre si, e o mesmo deve ir também para a tabela de vendas". A Vendas já seguia
(o acerto da linha põe o Custo do cadastro no kit 1); a Compras guardava o custo do Bling
(`products.bling_cost_price`, pelo cron diário e a cada envio do produto), que o Custo mudado no
Estoque › Produtos nunca alcança (o Bling só é consultado). Agora o `custo_bling` da linha é o
Custo do Estoque › Produtos:
- vem do cadastro do ERP, pela MESMA leitura (`custos_do_erp`: o `cost_price` do código exato da
  linha, com a tag — o número que a coluna Custo da lista mostra e que a Vendas usa);
- a linha que diverge é acertada ao ler a lista ou a contagem (`Plano.custos`, junto dos itens 3 e
  5, na mesma trava), em até 60 s (o guardado da vista), como "Sistema" no Histórico; o
  `updated_at` fica o mesmo, como na troca de código (a DUIMP da base não muda de dona);
- a linha que nasce já nasce com ele; código que o cadastro não traz (ou cadastro não lido): fica
  o custo que a linha tem (na que nasce, o da cópia `products`);
- o Bling não regrava mais o custo da Compras (saíram o repasse do cron diário,
  product_cost_sync, e o do envio do produto, sync_orchestrator): senão os dois se desfaziam.

M-969 (16/12/2026), pedido do dono: "porque nao esta aparecendo o modelo dos purificador?". O
Estoque › Incluir (M-741) grava no ERP e no `produto_regras`, nunca na cópia `products`: o produto
novo ficava na Compras sem Produto modelo, centro e cor, e a linha dele não nascia. Agora o código
que está no cadastro do ERP e NÃO está na cópia também entra na vista (`so_no_cadastro`, pela mesma
leitura do CSV da M-615), se é simples e ativo lá (`simples_no_cadastro`): nome, custo e categoria
do cadastro, sem id do Bling, e os `dados` da mesma `produto_regras.lista`. Tudo o que vale para os
da cópia (a linha que nasce, o Compras, o excluído que sai) vale para ele. O código que está na
cópia, em qualquer situação, continua só por ela. Cadastro não lido: como antes. Nada é gravado na
cópia nem vai ao Bling, e a coluna Estoque (services/pricing/estoque_linha) não muda.
"""

from __future__ import annotations

import asyncio
import time
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import Row, Text, cast, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.historico import sistema as historico_sistema
from app.models import (
    HistoricoAlteracao,
    ImportLote,
    ImportLoteItem,
    ImportProduct,
    PricingProduct,
    Product,
    ProductCategory,
    ProdutoCadastro,
    ProdutoRegra,
)
from app.services import produto_compras_vendas as pcv
from app.services import produto_regras as pregras
from app.services.pricing.estoque_linha import produto_ativo, produto_simples
from app.services.sku_tag_envio import tag_do_sku, tags_de_envio

if TYPE_CHECKING:  # o linhas_do_cadastro_leitura importa este módulo
    from app.services.pricing.linhas_do_cadastro_leitura import ProdutoErp

logger = structlog.get_logger()

# Categoria da Importação → nome do Centro de custo do departamento (Cadastros › Centro de custo).
DEPARTAMENTOS: dict[str, str] = {"celular": "Celular", "eletro": "Eletro", "mala": "Mala"}
# M-519: a dica da linha com Compras = Não (ou kit) que fica por ter quantidade em lote aberto.
DICA_COMPRAS_DESLIGADO = "Compras desligado; fica até o lote fechar"
TAG_SP = ".sp"
CACHE_SEGUNDOS = 60.0
# Tamanhos das colunas de import_products (sem migration): código maior não nasce (fica no
# registro); nome maior é cortado (a resposta mostra o nome inteiro em nome_estoque).
SKU_MAX_IMPORTACAO = 50
NOME_MAX_IMPORTACAO = 100
_CUSTO_TETO = Decimal("100000000")  # custo_bling é Numeric(10, 2)
_CENTAVO = Decimal("0.01")
_SITUACAO_EXCLUIDO = "E"
# M-615: a situação do código excluído no cadastro do ERP (coluna Situação do CSV de produtos) e
# quanto a leitura dele pode esperar (a tela relê a cada 60 s; passou disso, fica como antes).
SITUACAO_EXCLUIDO_ERP = "deleted"
TIMEOUT_SITUACAO_ERP = 15.0
# M-969: o Formato do produto simples no cadastro do ERP (os outros: "kit" = Composto, "service").
TIPO_SIMPLES_ERP = "simple"
# M-615 item 6: o que a prévia da lixeira diz que acontece com a linha da Compras.
EFEITO_SAI = "Sai da tabela"
EFEITO_LOTE = "Continua até o lote fechar"
EFEITO_CONTINUA = "Continua com {codigo}"
_SP_FUSO = ZoneInfo("America/Sao_Paulo")
# O evento do Histórico fica com a rota da lista (é a leitura que dispara a gravação).
ROTA_LISTA = "/api/importacao/products"
_TRAVA = text("SELECT pg_advisory_xact_lock(hashtext(:chave))")
# Troca de código (item 5, revisão de 02/12/2026): linha criada ou mudada há menos que isto não é
# trocada (a pessoa pode ter acabado de digitar o código; a leitura do Estoque fica 60 s guardada
# e o produto que o "Enviar pro Bling" acabou de criar ainda pode não estar nela).
TROCA_ESPERA = timedelta(days=3)
# "Enviar pro Bling" na fila ou com erro: o código é o que a pessoa quer criar no Bling.
_STATUS_SEM_TROCA = ("pending", "error")
_STATUS_ENVIADO = "sent"


def _norm(texto: object) -> str:
    """Para comparar nomes (Condição, Centro de custo): sem acento, maiúscula e espaços sobrando."""
    sem = "".join(
        c for c in unicodedata.normalize("NFD", str(texto or "")) if unicodedata.category(c) != "Mn"
    )
    return " ".join(sem.casefold().split())


def _vazio(v: object) -> str | None:
    texto = str(v).strip() if v is not None else ""
    return texto or None


# --------------------------------------------------------------- o produto do Estoque


@dataclass
class ProdutoEstoque:
    """Um produto simples e ativo do Estoque, com o que a `lista()` devolveu dele (`dados`; None =
    não lido: a leitura falhou ou o código não serve de chave)."""

    sku: str
    nome: str
    custo: Decimal
    dados: dict | None = None
    # O id do Bling do produto (`products.bling_product_id`; código repetido: o do mais recente).
    bling_id: int | None = None

    @property
    def chave(self) -> str:
        return self.sku.lower()

    @property
    def e_sp(self) -> bool:
        return self.chave.endswith(TAG_SP)

    @property
    def centro(self) -> str | None:
        """O Centro de custo que vale no produto: o escolhido; vazio, o herdado."""
        return centro_do_produto(self.dados)

    def do_centro(self, categoria: str) -> bool:
        """Item 1: o centro do departamento (lido). O Compras é do número: `BaseEstoque`. M-519: a
        Condição deixou de contar (antes, só a "Novo" nascia)."""
        return self.dados is not None and _norm(self.centro) == _norm(DEPARTAMENTOS.get(categoria))

    def de_outro(self, categoria: str) -> bool:
        """Item 4: com certeza não é do departamento — centro preenchido e de outro. Em branco ou
        não lido: não dá para ter certeza. M-519: a Condição deixou de contar."""
        if self.dados is None:
            return False
        centro = _norm(self.centro)
        return bool(centro) and centro != _norm(DEPARTAMENTOS.get(categoria))


def centro_do_produto(dados: dict | None) -> str | None:
    """O Centro de custo de um produto pelo que `produto_regras.lista` devolveu dele: o escolhido
    (`centro_custo`); vazio, o herdado (`centro_custo_herdado`: a linha da Tabela de Preços ou a
    categoria). A conta única do centro do produto na Importação (M-270 e o resumo dos lotes)."""
    if not dados:
        return None
    return _vazio(dados.get("centro_custo")) or _vazio(dados.get("centro_custo_herdado"))


def escolher(produtos: Sequence[ProdutoEstoque]) -> ProdutoEstoque | None:
    """Item 1: o primeiro (A–Z) que não é .sp; por fim, o .sp. `produtos` já vem em A–Z."""
    return next((p for p in produtos if not p.e_sp), None) or (produtos[0] if produtos else None)


@dataclass
class BaseEstoque:
    """Uma numeração que existe no Estoque (algum produto não excluído) e os simples ativos dela,
    em A–Z (vazio = existe, mas sem simples ativo)."""

    base: str
    simples: list[ProdutoEstoque] = field(default_factory=list)
    # Os ids do Bling de todos os produtos não excluídos da numeração (ativos ou não, simples ou
    # não): o sinal de que o código da linha da Importação foi trocado no Bling (item 5).
    bling_ids: set[int] = field(default_factory=set)
    # M-519: o Compras do número ligado e o número não é kit (`VistaEstoque.compras`).
    compras: bool = False

    def produto_da_linha(self, sku: str | None) -> ProdutoEstoque | None:
        """O produto que a linha mostra: o do código dela, se é simples ativo; senão `escolher`."""
        chave = str(sku or "").strip().lower()
        return next((p for p in self.simples if p.chave == chave), None) or escolher(self.simples)

    def do_departamento(self, categoria: str) -> list[ProdutoEstoque]:
        """Item 1: os simples ativos que fazem a linha nascer — M-519: só com o Compras do número
        ligado (e não kit), e o centro do departamento."""
        if not self.compras:
            return []
        return [p for p in self.simples if p.do_centro(categoria)]


@dataclass
class VistaEstoque:
    """O Estoque como a Importação precisa, lido de uma vez (guardado 60 s)."""

    tags: list[str]
    bases: dict[str, BaseEstoque]
    # Códigos (minúsculos, sem espaços em volta) que existem: ativos e inativos; excluído não.
    existentes: frozenset[str]
    # sku_base → Produto modelo fabricante (M-250), só os preenchidos.
    fabricantes: dict[str, str]
    # A `lista()` respondeu (False: condição e centro desconhecidos — nada nasce nem sai por eles).
    lida: bool
    # Códigos (minúsculos) que estão no Estoque só como excluídos ('E'): existiram e saíram.
    excluidos: frozenset[str] = frozenset()
    # M-519: os números (sku_base) com o Compras ligado que não são kit — os únicos que ficam na
    # tela Compras (fora a linha com quantidade em lote aberto). Sem registro = Não.
    compras: frozenset[str] = frozenset()
    # M-615: os números (sku_base) com TODOS os códigos marcados "deleted" no cadastro do ERP
    # (`excluidos_do_erp`): saem da tela Compras (fora a linha com quantidade em lote aberto).
    numeros_excluidos: frozenset[str] = frozenset()
    # M-673: {código (minúsculo, sem espaços em volta): products.name do cadastro do ERP, como
    # gravado} — a Descrição do Estoque › Produtos. None = o cadastro do ERP não foi lido.
    nomes_erp: dict[str, str] | None = None
    # M-673: {sku_base: nome da Cor do cadastro (produto_regras.cor_id)} — a Cor que o Estoque ›
    # Produtos mostra (a da `produto_regras.lista`). None = a leitura falhou.
    cores: dict[str, str] | None = None
    # 11/12/2026: {código (minúsculo, sem espaços em volta): Custo do cadastro do ERP} — o Custo
    # que o Estoque › Produtos mostra (`custos_do_erp`). None = o cadastro do ERP não foi lido.
    custos_erp: dict[str, Decimal] | None = None

    def base_de(self, sku: str | None) -> str:
        return pregras.sku_base(sku, self.tags)

    def custo_de(self, sku: str | None) -> Decimal | None:
        """11/12/2026: o Custo do Estoque › Produtos do código exato (com a tag), em centavos,
        como cabe em custo_bling. None = não dá para saber (cadastro do ERP não lido ou sem o
        código) ou não cabe na coluna: a linha fica com o custo que tem."""
        if self.custos_erp is None:
            return None
        custo = self.custos_erp.get(str(sku or "").strip().lower())
        if custo is None:
            return None
        try:
            valor = Decimal(custo).quantize(_CENTAVO)
        except (InvalidOperation, TypeError, ValueError):
            return None
        return valor if valor.is_finite() and 0 <= valor < _CUSTO_TETO else None

    def da_linha(self, sku: str | None) -> BaseEstoque | None:
        return self.bases.get(self.base_de(sku))

    def compras_da_linha(self, sku: str | None) -> bool:
        """M-519: o Compras do número da linha (o código sem a tag) ligado e o número não é kit."""
        return self.base_de(sku) in self.compras


# --------------------------------------------------------------- linha e categoria no servidor


def indice_de_linhas(linhas: Iterable[Sequence[object]]) -> dict[str, str]:
    """{código minúsculo: id da linha da Tabela de Preços}, como o ERP monta o dele
    (erp_local/price_table.index): cada código da coluna SKU da linha, separados por vírgula. Cada
    linha = (id, sku) ou (id, sku, ativa); sem o `ativa`, ativa (como o ERP com a cópia de antes
    da M-526). As linhas vêm em ordem de id (a cópia que o ERP recebe, erp_local/reference.sql, é
    ORDER BY id). M-526: a linha ATIVA que lista o código vence; a inativa (ficou sem produto e
    guarda os códigos antigos) só vale para o código que nenhuma ativa lista. Entre linhas do mesmo
    tipo, código listado em duas, a última vence — como no ERP."""
    out: dict[str, str] = {}
    inativas: dict[str, str] = {}
    for linha in linhas:
        linha_id, sku = linha[0], linha[1]
        alvo = out if len(linha) < 3 or linha[2] is not False else inativas
        for codigo in str(sku or "").split(","):
            c = codigo.strip().lower()
            if c:
                alvo[c] = str(linha_id)
    for c, linha_id in inativas.items():
        out.setdefault(c, linha_id)
    return out


def linha_do_codigo(indice: dict[str, str], sku: str | None) -> str | None:
    """O `pricing_id` que o ERP acha para o código (erp_local/price_table._line_code e for_sku): o
    código inteiro (linha de kit), o código antes do "+" (tamanho da mala b005.20, voltagem do
    Eletro uaf001m1.110) ou a família (dg053.sp → dg053). Nenhuma = None (sem linha)."""
    inteiro = str(sku or "").strip().lower()
    for codigo in (inteiro, inteiro.split("+")[0].strip()):
        if codigo in indice:
            return indice[codigo]
    familia = str(sku or "").split("+")[0].split(".")[0].strip().lower()
    return indice.get(familia)


async def ler_indice_de_linhas(session: AsyncSession) -> dict[str, str]:
    """`indice_de_linhas` com as linhas lidas agora, como a cópia do ERP (erp_local/reference.sql:
    todas, com o is_active, em ordem de id). M-526: a linha desativada guarda os códigos antigos —
    a ativa que tem o código vence (senão o servidor acharia outra linha que a do ERP: centro
    herdado, fotos e certificado da linha velha); só o código que nenhuma ativa tem fica com a
    inativa, como no ERP (o produto que saiu de venda continua com o EAN, a garantia e as fotos)."""
    linhas = select(PricingProduct.id, PricingProduct.sku, PricingProduct.is_active).order_by(
        PricingProduct.id
    )
    return indice_de_linhas((await session.execute(linhas)).all())


def _categoria_do_produto():
    """A categoria do produto pelo nome (o do ERP): product_categories do `products.category`."""
    return cast(ProductCategory.bling_category_id, Text) == func.btrim(Product.category)


async def itens_no_servidor(session: AsyncSession, skus: Iterable[str]) -> list[pregras.ItemLista]:
    """Os itens da `produto_regras.lista` para quem só tem os códigos: a linha da Tabela de Preços
    e a categoria achadas aqui, com as mesmas regras da leitura da Importação. Código em mais de um
    produto (um por dono): vale a categoria do mais recente não excluído. Duas consultas, qualquer
    que seja o número de códigos."""
    codigos = sorted({s.strip() for s in skus if s and s.strip()})
    if not codigos:
        return []
    indice = await ler_indice_de_linhas(session)
    chave = func.lower(func.btrim(Product.sku))
    categorias: dict[str, str | None] = {}
    for sku_l, nome in (
        await session.execute(
            select(chave, ProductCategory.name)
            .outerjoin(ProductCategory, _categoria_do_produto())
            .where(
                chave.in_(sorted({c.lower() for c in codigos})),
                func.upper(func.coalesce(func.btrim(Product.situacao), "")) != _SITUACAO_EXCLUIDO,
            )
            .order_by(chave, Product.updated_at.desc())
        )
    ).all():
        categorias.setdefault(sku_l, nome)
    return [
        pregras.ItemLista(c, linha_do_codigo(indice, c), _vazio(categorias.get(c.lower())))
        for c in codigos
    ]


async def centros_de_custo(session: AsyncSession, skus: Iterable[str]) -> dict[str, str | None]:
    """{código (como veio, sem espaços em volta): Centro de custo do produto} — o escolhido; vazio,
    o herdado (`centro_do_produto`), com a linha e a categoria achadas no servidor
    (`itens_no_servidor`) e UMA chamada da `produto_regras.lista`, sem o escopo de quem pede. Para
    quem precisa do centro de vários códigos de uma vez (o resumo dos lotes, M-272). Código que não
    serve de chave fica com None."""
    itens = await itens_no_servidor(session, skus)
    if not itens:
        return {}
    dados, _ignorados = await pregras.lista(session, itens, datetime.now(_SP_FUSO).date())
    return {i.sku: centro_do_produto(dados.get(i.sku)) for i in itens}


# --------------------------------------------------------------- a leitura do Estoque


def _custo(estoque: Decimal | None, bling: Decimal | None, manual: Decimal | None) -> Decimal:
    """O custo do produto: o do Estoque › Produtos (o cadastro do ERP, 11/12/2026); o cadastro não
    traz o código (ou não foi lido): o da cópia — o do Bling (`bling_cost_price`, o que o "Enviar
    pro Bling" da Importação grava); sem ele, o `cost_price`; sem nenhum, 0."""
    for v in (estoque, bling, manual):
        if v is not None:
            return Decimal(v)
    return Decimal("0")


def _custo_coluna(custo: Decimal) -> Decimal:
    """O custo como cabe em custo_bling (centavos, até 99.999.999,99); fora disso, 0."""
    try:
        valor = Decimal(custo).quantize(_CENTAVO)
    except (InvalidOperation, TypeError, ValueError):
        return Decimal("0.00")
    return valor if valor.is_finite() and abs(valor) < _CUSTO_TETO else Decimal("0.00")


async def situacoes_do_erp() -> list | None:
    """M-615: o cadastro do ERP (Estoque › Produtos) pela MESMA leitura do acerto da Vendas — o CSV
    de produtos (services/pricing/linhas_do_cadastro_leitura: `buscar_produtos_do_erp` e
    `ler_produtos_csv`) —, aqui só para a situação de cada código. None = a leitura falhou ou passou
    de TIMEOUT_SITUACAO_ERP (fica no registro): a tela fica como antes da M-615."""
    # Lazy: o linhas_do_cadastro_leitura importa este módulo.
    from app.services.pricing import linhas_do_cadastro_leitura as leitura

    try:
        texto = await asyncio.wait_for(leitura.buscar_produtos_do_erp(), TIMEOUT_SITUACAO_ERP)
        return leitura.ler_produtos_csv(texto)
    except Exception as e:  # noqa: BLE001 — sem o cadastro: a lista fica como antes
        logger.warning(
            "importacao_situacao_erp_falhou", err=type(e).__name__, msg=str(e)[:200]
        )
        return None


def excluidos_do_erp(
    cadastro: Sequence | None, copia: Iterable[str], tags: Sequence[str]
) -> tuple[frozenset[str], frozenset[str]]:
    """M-615 (PURA): (códigos, números) excluídos no cadastro do ERP.

    Código (minúsculo, sem espaços em volta): marcado "deleted" e sem outro registro não excluído
    com o mesmo código. Número (sku_base): TODOS os códigos dele — os da cópia `products` (`copia`,
    excluídos ou não) e os do cadastro — marcados "deleted". Código que o cadastro não traz não é
    excluído por aqui (vale a regra de antes). Sem o cadastro (None: a leitura falhou): nada."""
    if not cadastro:
        return frozenset(), frozenset()
    vivos: set[str] = set()
    apagados: set[str] = set()
    for p in cadastro:
        chave = str(p.sku or "").strip().lower()
        if chave:
            (apagados if p.situacao == SITUACAO_EXCLUIDO_ERP else vivos).add(chave)
    apagados -= vivos
    if not apagados:
        return frozenset(), frozenset()
    por_numero: dict[str, set[str]] = {}
    for codigo in (*copia, *(p.sku for p in cadastro)):
        chave = str(codigo or "").strip().lower()
        if chave:
            por_numero.setdefault(pregras.sku_base(chave, tags), set()).add(chave)
    numeros = frozenset(b for b, codigos in por_numero.items() if codigos <= apagados)
    return frozenset(apagados), numeros


def nomes_do_erp(cadastro: Sequence | None) -> dict[str, str] | None:
    """M-673 (PURA): {código (minúsculo, sem espaços em volta): nome} do cadastro do ERP — o
    `products.name` como gravado, a Descrição que o Estoque › Produtos mostra. Código em mais de um
    registro: vale o não excluído. None = o cadastro não foi lido (a tela fica como antes)."""
    if cadastro is None:
        return None
    vivos: dict[str, str] = {}
    apagados: dict[str, str] = {}
    for p in cadastro:
        chave = str(p.sku or "").strip().lower()
        if chave:
            (apagados if p.situacao == SITUACAO_EXCLUIDO_ERP else vivos).setdefault(
                chave, str(p.nome or "")
            )
    return {**apagados, **vivos}


def custos_do_erp(cadastro: Sequence | None) -> dict[str, Decimal] | None:
    """11/12/2026 (PURA): {código (minúsculo, sem espaços em volta): Custo} do cadastro do ERP — o
    `cost_price`, o número da coluna Custo do Estoque › Produtos (o mesmo que o acerto da Vendas
    põe no kit 1 da linha). Só os registros não excluídos e com custo; código em mais de um: o
    primeiro. O código que não está aqui fica com o custo que a linha da Compras já tem. None = o
    cadastro não foi lido."""
    if cadastro is None:
        return None
    custos: dict[str, Decimal] = {}
    for p in cadastro:
        chave = str(p.sku or "").strip().lower()
        custo = getattr(p, "custo", None)
        if chave and p.situacao != SITUACAO_EXCLUIDO_ERP and custo is not None:
            custos.setdefault(chave, Decimal(custo))
    return custos


def so_no_cadastro(cadastro: Sequence | None, copia: Iterable[str | None]) -> dict[str, ProdutoErp]:
    """M-969 (PURA): {código (minúsculo, sem espaços em volta): o produto} dos códigos do cadastro
    do ERP que não estão na cópia `products` (`copia`: os códigos dela, em qualquer situação), sem
    os excluídos. Código em mais de um registro: o primeiro, como em `nomes_do_erp` e
    `custos_do_erp`. Sem o cadastro (None: a leitura falhou): nenhum, como antes."""
    na_copia = {str(c or "").strip().lower() for c in copia}
    fora: dict[str, ProdutoErp] = {}
    for p in cadastro or ():
        chave = str(p.sku or "").strip().lower()
        if chave and chave not in na_copia and p.situacao != SITUACAO_EXCLUIDO_ERP:
            fora.setdefault(chave, p)
    return fora


def simples_no_cadastro(p: ProdutoErp) -> bool:
    """M-969 (PURA): as regras do simples ativo (`produto_simples` e `produto_ativo`) num produto do
    cadastro do ERP: Formato Simples (não é Composto nem Serviço), sem "+" e ativo."""
    return p.tipo == TIPO_SIMPLES_ERP and p.ativo and produto_simples(p.sku, None)


async def cores_do_cadastro(session: AsyncSession) -> dict[str, str] | None:
    """M-673: {sku_base: nome da Cor} de todos os produtos com Cor no cadastro — a mesma conta da
    `produto_regras.lista` (`produto_regras.cor_id` → o nome em Cadastros), numa consulta só para a
    lista inteira. None = a leitura falhou (fica no registro; a tela mostra a Cor de antes)."""
    try:
        async with session.begin_nested():
            linhas = (
                await session.execute(
                    select(ProdutoRegra.sku_base, ProdutoCadastro.nome).join(
                        ProdutoCadastro, ProdutoCadastro.id == ProdutoRegra.cor_id
                    )
                )
            ).all()
    except Exception as e:  # noqa: BLE001 — sem a Cor do cadastro: a lista sai como antes
        logger.warning("importacao_cores_cadastro_falhou", err=type(e).__name__, msg=str(e)[:200])
        return None
    return {base: nome or "" for base, nome in linhas}


def codigo_sem_tag(codigo: str | None, tags: Sequence[str]) -> str:
    """M-673 (PURA): o código como o Estoque › Produtos mostra — cada peça sem a tag de envio do
    fim, com as letras como o código escreve (a regra do `numeroEscrito` da lista do Estoque,
    erp_local/static/product-number.js): a019.cd → a019; b007.8, uaf002m1.110 e dg019.ra (o .ra
    não é tag) ficam iguais. `tags` = a lista "Tag de envio" de Cadastros (`tags_de_envio`)."""
    lista = list(tags)
    pecas = []
    for peca in str(codigo or "").split("+"):
        texto = peca.strip()
        tag = tag_do_sku(texto, lista)
        pecas.append(texto[: -len(tag)] if tag else texto)
    return "+".join(pecas)


def campos_do_cadastro(vista: VistaEstoque | None, codigo: str | None) -> dict:
    """M-673: Descrição, Código e Cor da linha da Compras como o Estoque › Produtos mostra, pelo
    código exato com a tag (`codigo` = o `codigo_estoque` da linha), sem nenhuma leitura aqui (tudo
    vem da vista, lida uma vez para a lista toda).

    - `descricao`: o `products.name` do cadastro do ERP, como gravado;
    - `codigo`: o código sem a tag de envio (`codigo_sem_tag`);
    - `cor_cadastro`: a Cor do cadastro (`produto_regras`); sem cor, "".
    None em cada campo = não deu para saber (sem a vista, sem o código, o cadastro do ERP não lido
    ou sem esse código, a leitura das cores falhou): a tela mostra o valor de antes só nele."""
    texto = str(codigo or "").strip()
    if vista is None or not texto:
        return {"descricao": None, "codigo": None, "cor_cadastro": None}
    return {
        "descricao": vista.nomes_erp.get(texto.lower()) if vista.nomes_erp is not None else None,
        "codigo": codigo_sem_tag(texto, vista.tags),
        "cor_cadastro": (
            vista.cores.get(vista.base_de(texto), "") if vista.cores is not None else None
        ),
    }


async def _montar_vista(session: AsyncSession) -> VistaEstoque:
    tags = await tags_de_envio(session)
    linhas = (
        await session.execute(
            select(
                Product.sku,
                Product.name,
                Product.situacao,
                Product.formato,
                Product.bling_cost_price,
                Product.cost_price,
                ProductCategory.name.label("categoria"),
                Product.updated_at,
                Product.bling_product_id,
            ).outerjoin(ProductCategory, _categoria_do_produto())
        )
    ).all()
    # M-615: o "deleted" do cadastro do ERP vale na hora (a cópia só muda na leitura diária).
    # M-673: a mesma leitura dá a Descrição de cada código (`nomes_do_erp`).
    cadastro = await situacoes_do_erp()
    excluidos_erp, numeros_excluidos = excluidos_do_erp(
        cadastro, (r.sku for r in linhas if r.sku), tags
    )
    # 11/12/2026: e o Custo de cada código (`custos_do_erp`), o que a linha da Compras segue.
    custos_erp = custos_do_erp(cadastro)
    nomes_erp = nomes_do_erp(cadastro)
    existentes: set[str] = set()
    excluidos: set[str] = set()
    bases: dict[str, BaseEstoque] = {}
    # Código repetido (um produto por dono): vale o mais recente.
    simples: dict[str, Row] = {}
    for r in linhas:
        sku = (r.sku or "").strip()
        if not sku:
            continue
        na_copia = (r.situacao or "").strip().upper() == _SITUACAO_EXCLUIDO
        if na_copia or sku.lower() in excluidos_erp:
            excluidos.add(sku.lower())  # excluído conta como não existir (mas existiu)
            continue
        chave = sku.lower()
        existentes.add(chave)
        base = pregras.sku_base(sku, tags)
        bases.setdefault(base, BaseEstoque(base))
        if r.bling_product_id is not None:
            bases[base].bling_ids.add(int(r.bling_product_id))
        if produto_ativo(r.situacao) and produto_simples(chave, r.formato):
            atual = simples.get(chave)
            if atual is None or r.updated_at > atual.updated_at:
                simples[chave] = r
    # M-969: e os que o cadastro do ERP tem e a cópia não (o Estoque › Incluir não grava nela).
    simples_erp: dict[str, ProdutoErp] = {}
    for chave, p in so_no_cadastro(cadastro, (r.sku for r in linhas)).items():
        # Está no Estoque, mesmo inativo: a linha da Compras com este código não é trocada (item 5).
        existentes.add(chave)
        if simples_no_cadastro(p):
            simples_erp[chave] = p
            base = pregras.sku_base(p.sku, tags)
            bases.setdefault(base, BaseEstoque(base))

    indice = await ler_indice_de_linhas(session)
    itens = [
        pregras.ItemLista(r.sku.strip(), linha_do_codigo(indice, r.sku), _vazio(r.categoria))
        for r in simples.values()
    ]
    itens += [
        pregras.ItemLista(p.sku.strip(), linha_do_codigo(indice, p.sku), _vazio(p.categoria))
        for p in simples_erp.values()
    ]
    dados: dict[str, dict] = {}
    lida = True
    if itens:
        try:
            # Savepoint: a lista que falha dentro do banco não derruba o resto da leitura.
            async with session.begin_nested():
                dados, _ignorados = await pregras.lista(
                    session, itens, datetime.now(_SP_FUSO).date()
                )
        except Exception as e:  # noqa: BLE001 — erro na leitura: as linhas ficam como estão
            logger.warning(
                "importacao_estoque_lista_falhou", err=type(e).__name__, msg=str(e)[:200]
            )
            dados, lida = {}, False

    fabricantes = {
        base: texto.strip()
        for base, texto in (
            await session.execute(
                select(ProdutoRegra.sku_base, ProdutoRegra.produto_modelo_fabricante).where(
                    ProdutoRegra.produto_modelo_fabricante.is_not(None)
                )
            )
        ).all()
        if texto and texto.strip()
    }
    # M-519: o interruptor Compras da M-518 (sem registro = Não) e o kit pela regra dela ("+" ou
    # Composto no cadastro, `pcv.kits`): kit nunca fica, mesmo com o Compras gravado ligado.
    ligados = set(
        (
            await session.execute(select(ProdutoRegra.sku_base).where(ProdutoRegra.compras))
        ).scalars()
    )
    compras = frozenset(ligados - await pcv.kits(session, ligados)) if ligados else frozenset()
    for base_estoque in bases.values():
        base_estoque.compras = base_estoque.base in compras
    produtos: dict[str, ProdutoEstoque] = {}
    for chave, r in simples.items():
        sku = r.sku.strip()
        produtos[chave] = ProdutoEstoque(
            sku=sku,
            nome=(r.name or "").strip(),
            custo=_custo((custos_erp or {}).get(chave), r.bling_cost_price, r.cost_price),
            dados=dados.get(sku),
            bling_id=int(r.bling_product_id) if r.bling_product_id is not None else None,
        )
    for chave, p in simples_erp.items():  # M-969: nome e custo do cadastro, sem id do Bling
        sku = p.sku.strip()
        produtos[chave] = ProdutoEstoque(
            sku=sku,
            nome=(nomes_erp or {}).get(chave, "").strip(),
            custo=_custo((custos_erp or {}).get(chave), None, None),
            dados=dados.get(sku),
        )
    for chave in sorted(produtos):
        produto = produtos[chave]
        bases[pregras.sku_base(produto.sku, tags)].simples.append(produto)
    return VistaEstoque(
        tags,
        bases,
        frozenset(existentes),
        fabricantes,
        lida,
        excluidos=frozenset(excluidos - existentes),
        compras=compras,
        numeros_excluidos=numeros_excluidos,
        nomes_erp=nomes_erp,
        cores=await cores_do_cadastro(session),
        custos_erp=custos_erp,
    )


_CACHE: dict[str, tuple[float, VistaEstoque]] = {}
# Trocas que a DUIMP bloqueou e já foram para o registro neste processo (uma vez cada, não a cada
# leitura de 60 s).
_TROCAS_AVISADAS: set[tuple[UUID, str, str]] = set()
# Revisão M-519: quantas vezes o guardado foi limpo (`limpar_cache`, o PUT do Compras depois de
# gravar). A leitura que começou antes de uma limpeza leu o Compras de antes: lê de novo e não
# guarda o que leu (`vista_do_estoque`).
_LIMPEZAS = 0


def limpar_cache() -> None:
    global _LIMPEZAS
    _LIMPEZAS += 1
    _CACHE.clear()
    _TROCAS_AVISADAS.clear()


async def vista_do_estoque(session: AsyncSession) -> VistaEstoque | None:
    """O Estoque lido (guardado 60 s por processo). None = a leitura falhou: a Importação responde
    como antes da M-270 (todas as linhas, nada nasce, nada sai). Leitura com a `lista()` falhando
    não é guardada (a próxima tenta de novo).

    Revisão M-519: o guardado pode ser limpo no meio da leitura (o PUT do Compras grava enquanto
    esta leitura pergunta ao ERP sobre kits, até 3 s). Aí a leitura é refeita uma vez (lê o
    Compras novo: a linha do número desligado não nasce) e só é guardada se nenhuma limpeza veio
    no meio dela — a vista de antes do PUT nunca fica guardada."""
    chave = get_settings().database_schema
    guardada = _CACHE.get(chave)
    if guardada is not None and time.monotonic() - guardada[0] < CACHE_SEGUNDOS:
        return guardada[1]
    for _vez in range(2):
        limpezas, agora = _LIMPEZAS, time.monotonic()
        try:
            async with session.begin_nested():
                vista = await _montar_vista(session)
        except Exception as e:  # noqa: BLE001 — erro na leitura: a lista sai como estava
            logger.warning(
                "importacao_estoque_leitura_falhou", err=type(e).__name__, msg=str(e)[:200]
            )
            return None
        if limpezas == _LIMPEZAS:
            break  # nenhuma limpeza no meio: a leitura vale
    if vista.lida and limpezas == _LIMPEZAS:
        _CACHE[chave] = (agora, vista)
    return vista


# --------------------------------------------------------------- quem fica na resposta


async def com_quantidade_em_lote_aberto(session: AsyncSession) -> set[UUID]:
    """As linhas da Importação com quantidade (≠ 0) em algum lote aberto: essas sempre ficam."""
    return set(
        (
            await session.execute(
                select(ImportLoteItem.product_id)
                .join(ImportLote, ImportLote.id == ImportLoteItem.lote_id)
                .where(ImportLote.fechamento.is_(None), ImportLoteItem.quantidade != 0)
                .distinct()
            )
        ).scalars()
    )


def fica_na_resposta(
    vista: VistaEstoque | None, categoria: str, sku: str | None, com_quantidade_aberta: bool
) -> bool:
    """Item 4: a linha gravada só sai da lista (e da contagem) com certeza. M-519: Compras = Não
    (sem registro) ou kit sai; com quantidade em lote aberto fica (com a dica, `dica_da_linha`).
    M-615: o número com todos os códigos excluídos no cadastro do ERP sai."""
    if com_quantidade_aberta or vista is None:
        return True
    if not vista.compras_da_linha(sku):
        return False  # M-519: Compras desligado no número (ou kit)
    if vista.base_de(sku) in vista.numeros_excluidos:
        return False  # M-615: todos os códigos do número excluídos no cadastro do ERP
    base = vista.da_linha(sku)
    if base is None:
        # Não achado no Estoque (ou só excluído na cópia, sem o cadastro do ERP confirmar): fica.
        return True
    if not base.simples:
        return False  # a numeração existe no Estoque sem nenhum simples ativo
    if not vista.lida:
        return True  # erro na leitura da condição e do centro: fica
    return not all(p.de_outro(categoria) for p in base.simples)


def dica_da_linha(
    vista: VistaEstoque | None, sku: str | None, com_quantidade_aberta: bool
) -> str | None:
    """M-519: a dica da linha que só fica por ter quantidade em lote aberto, com o Compras do
    número desligado (ou kit): `DICA_COMPRAS_DESLIGADO`. Nas outras, None. Com o lote fechado (ou a
    quantidade zerada), a linha sai; ligado o Compras, fica sem a dica."""
    if not com_quantidade_aberta or vista is None or vista.compras_da_linha(sku):
        return None
    return DICA_COMPRAS_DESLIGADO


def depois_de_excluir(vista: VistaEstoque, codigos: Iterable[str]) -> VistaEstoque:
    """M-615 item 6 (PURA, só na memória): a vista como fica se os `codigos` forem excluídos no
    Estoque › Produtos — saem dos simples ativos e do que existe; o número que fica sem nenhum
    código no Estoque passa a ser excluído."""
    apagar = {str(c or "").strip().lower() for c in codigos} - {""}
    bases = dict(vista.bases)
    numeros = set(vista.numeros_excluidos)
    for numero in {vista.base_de(c) for c in apagar}:
        base = bases.get(numero)
        if base is None:
            numeros.add(numero)  # nenhum outro código do número no Estoque
            continue
        bases[numero] = replace(base, simples=[p for p in base.simples if p.chave not in apagar])
    return replace(
        vista,
        bases=bases,
        existentes=vista.existentes - apagar,
        excluidos=vista.excluidos | apagar,
        numeros_excluidos=frozenset(numeros),
    )


def efeito_da_exclusao(
    vista: VistaEstoque,
    categoria: str,
    sku: str | None,
    codigos: Iterable[str],
    com_quantidade_aberta: bool,
) -> str | None:
    """M-615 item 6: o que acontece com a linha da Compras (`sku` na `categoria`) se os `codigos`
    forem excluídos: EFEITO_LOTE (quantidade em lote aberto), EFEITO_SAI ou "Continua com <o
    código que a linha passa a mostrar>". None = a linha não está na Compras hoje."""
    if not fica_na_resposta(vista, categoria, sku, com_quantidade_aberta):
        return None
    if com_quantidade_aberta:
        return EFEITO_LOTE
    depois = depois_de_excluir(vista, codigos)
    if not fica_na_resposta(depois, categoria, sku, False):
        return EFEITO_SAI
    base = depois.da_linha(sku)
    produto = base.produto_da_linha(sku) if base is not None else None
    return EFEITO_CONTINUA.format(codigo=produto.sku if produto is not None else _vazio(sku))


def campos_do_estoque(
    vista: VistaEstoque | None,
    sku: str | None,
    modelo_bling: str | None,
) -> dict:
    """Item 6: os campos novos da linha (vazio = None). M-514: o Produto modelo fabricante é só o
    gravado (vazio = None, "—" na tela), sem o modelo da China no lugar."""
    base = vista.base_de(sku) if vista is not None else None
    estoque = vista.bases.get(base) if vista is not None else None
    produto = estoque.produto_da_linha(sku) if estoque is not None else None
    dados = (produto.dados if produto is not None else None) or {}
    china = dados.get("china") or None
    fabricante = vista.fabricantes.get(base) if vista is not None and base else None
    return {
        "codigo_estoque": produto.sku if produto is not None else _vazio(sku),
        "nome_estoque": _vazio(produto.nome) if produto is not None else _vazio(modelo_bling),
        "cor": _vazio(dados.get("cor")),
        "china": china,
        "produto_modelo": _vazio(dados.get("produto_modelo")),
        "produto_modelo_fabricante": fabricante,
        "centro_custo": produto.centro if produto is not None else None,
    }


# --------------------------------------------------------------- a linha que nasce e a troca


@dataclass(frozen=True)
class LinhaGravada:
    """Uma linha de `import_products` com o que a criação e a troca de código precisam (de TODOS
    os departamentos: a DUIMP da nota lê a Importação inteira)."""

    id: UUID
    categoria: str
    sku: str
    duimp: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    bling_product_id: int | None = None
    bling_sync_status: str | None = None
    bling_sync_done_at: datetime | None = None
    # 11/12/2026: o custo gravado na linha (o que o `Plano.custos` compara com o do Estoque).
    custo_bling: Decimal | None = None

    @property
    def chave(self) -> str:
        return str(self.sku or "").strip().lower()


@dataclass(frozen=True)
class Custo:
    """11/12/2026: a linha `id` (de código `sku`) passa do custo `de` para `para`, o Custo que o
    Estoque › Produtos mostra para esse código."""

    id: UUID
    sku: str
    de: Decimal | None
    para: Decimal


@dataclass(frozen=True)
class Troca:
    """Item 5: a linha `id` passa de `antigo` para `novo`, com o id do Bling do produto novo
    (None = não se sabe: o id e o status do "Enviar pro Bling" ficam vazios). `updated_at` é o
    lido: se alguém mexeu na linha depois, a troca não é gravada."""

    id: UUID
    antigo: str
    novo: str
    bling_product_id: int | None
    updated_at: datetime | None


@dataclass
class SinaisDaTroca:
    """O que a troca de código consulta fora da linha, só para as candidatas (item 5)."""

    # Linhas com quantidade (≠ 0) em algum lote, aberto ou fechado.
    em_lote: set[UUID] = field(default_factory=set)
    # Linhas cujo código ATUAL foi posto por uma pessoa (Histórico: "Criar produto" ou SKU mudado)
    # → quando.
    digitado_em: dict[UUID, datetime] = field(default_factory=dict)
    # A leitura do Histórico falhou: não dá para saber quem digitou — nenhuma troca.
    historico_lido: bool = True


@dataclass
class Plano:
    # Linhas a criar (valores do INSERT), trocas de código e, desde 11/12/2026, os custos que
    # passam a ser o do Estoque › Produtos.
    criar: list[dict] = field(default_factory=list)
    trocar: list[Troca] = field(default_factory=list)
    custos: list[Custo] = field(default_factory=list)

    @property
    def vazio(self) -> bool:
        return not self.criar and not self.trocar and not self.custos


def _alvo_da_troca(
    vista: VistaEstoque, linha: LinhaGravada, categorias: Sequence[str], usados: set[str]
) -> ProdutoEstoque | None:
    """O produto para onde a linha iria (item 5): o código dela não existe no Estoque e há outro
    simples ativo da numeração que não é .sp, livre e que cabe na coluna. Senão, None."""
    chave = linha.chave
    if linha.categoria not in categorias or not chave or chave in vista.existentes:
        return None
    base = vista.da_linha(linha.sku)
    novo = next((p for p in base.simples if not p.e_sp), None) if base is not None else None
    if novo is None or novo.chave in usados or len(novo.sku) > SKU_MAX_IMPORTACAO:
        return None  # sem outro, ou o código já é de outra linha: fica como está
    return novo


def candidatas_a_troca(
    vista: VistaEstoque, linhas: Sequence[LinhaGravada], categorias: Sequence[str]
) -> dict[UUID, str]:
    """{id: código de hoje} das linhas que podem ser trocadas — só para estas os sinais
    (lote e Histórico) são consultados."""
    usados = {linha.chave for linha in linhas}
    return {
        linha.id: linha.chave
        for linha in linhas
        if _alvo_da_troca(vista, linha, categorias, usados) is not None
    }


def pode_trocar(
    vista: VistaEstoque, linha: LinhaGravada, sinais: SinaisDaTroca | None, agora: datetime
) -> bool:
    """Item 5, revisão de 02/12/2026: o código da linha EXISTIU no Estoque e saiu — não é um
    código que a pessoa digitou e que ainda não está no Bling (ver o topo)."""
    if sinais is None or not sinais.historico_lido:
        return False
    if (linha.bling_sync_status or "").strip().lower() in _STATUS_SEM_TROCA:
        return False  # "Enviar pro Bling" na fila ou com erro
    recente = agora - TROCA_ESPERA
    if any(t is not None and t > recente for t in (linha.created_at, linha.updated_at)):
        return False  # criada ou mudada há pouco
    digitado = sinais.digitado_em.get(linha.id)
    if digitado is not None and not (
        linha.bling_sync_done_at is not None and linha.bling_sync_done_at > digitado
    ):
        return False  # a pessoa pôs este código e ele não foi criado no Bling depois
    base = vista.da_linha(linha.sku)
    return (
        (
            linha.bling_product_id is not None
            and base is not None
            and int(linha.bling_product_id) in base.bling_ids
        )
        or linha.chave in vista.excluidos
        or (linha.bling_sync_status or "").strip().lower() == _STATUS_ENVIADO
        or linha.id in sinais.em_lote
    )


# A DUIMP que a nota e a etiqueta leem da Importação (nf_emissao_gerar._duimp_da_importacao),
# refeita aqui sobre as linhas lidas: SKU exato (lower(trim(sku))); sem ele, a base (antes do 1º
# ponto); entre várias, a de `updated_at` mais recente. Empate: todas as candidatas (o banco
# escolheria qualquer uma) — a troca só passa se o conjunto não muda.


def _pg_chave(sku: str | None) -> str:
    return str(sku or "").strip(" ").lower()  # trim() do Postgres tira só espaços


def _pg_duimp(duimp: str | None) -> str | None:
    texto = str(duimp).strip(" ") if duimp is not None else ""
    return texto or None


def _mais_recentes(linhas: Sequence[LinhaGravada]) -> frozenset[str]:
    if not linhas:
        return frozenset()
    piso = datetime.min.replace(tzinfo=UTC)
    topo = max(linha.updated_at or piso for linha in linhas)
    return frozenset(
        d
        for linha in linhas
        if (linha.updated_at or piso) == topo and (d := _pg_duimp(linha.duimp))
    )


def _duimp_da_base(linhas: Sequence[LinhaGravada], base: str) -> frozenset[str]:
    if not base:
        return frozenset()
    return _mais_recentes(
        [
            linha
            for linha in linhas
            if _pg_duimp(linha.duimp) and _pg_chave(linha.sku).split(".", 1)[0] == base
        ]
    )


def duimp_lida(linhas: Sequence[LinhaGravada], codigo: str) -> frozenset[str]:
    """A DUIMP que a nota lê da Importação para `codigo` (vazio = nenhuma)."""
    chave = _pg_chave(codigo)
    exato = [linha for linha in linhas if _pg_duimp(linha.duimp) and _pg_chave(linha.sku) == chave]
    if exato:
        return _mais_recentes(exato)
    return _duimp_da_base(linhas, chave.split(".", 1)[0])


def duimp_igual(linhas: Sequence[LinhaGravada], linha: LinhaGravada, novo: str) -> bool:
    """A troca `linha` → `novo` deixa a DUIMP da nota igual? Conferido no código antigo, no novo e
    nas bases dos dois (os outros códigos não mudam: a linha fica na mesma base, com a mesma DUIMP
    e o mesmo `updated_at`). Linha sem DUIMP não entra na leitura da nota: sempre igual."""
    if not _pg_duimp(linha.duimp):
        return True
    depois = [replace(x, sku=novo) if x.id == linha.id else x for x in linhas]
    for codigo in {linha.sku, novo}:
        if duimp_lida(linhas, codigo) != duimp_lida(depois, codigo):
            return False
    for base in {_pg_chave(linha.sku).split(".", 1)[0], _pg_chave(novo).split(".", 1)[0]}:
        if _duimp_da_base(linhas, base) != _duimp_da_base(depois, base):
            return False
    return True


def planejar(
    vista: VistaEstoque,
    linhas: Sequence[LinhaGravada],
    categorias: Sequence[str],
    sinais: SinaisDaTroca | None = None,
    agora: datetime | None = None,
) -> Plano:
    """O que gravar, a partir das linhas de hoje de TODOS os departamentos. Sem `sinais`, nenhuma
    troca (só as criações)."""
    agora = agora or datetime.now(UTC)
    plano = Plano()
    usados = {linha.chave for linha in linhas}
    bases_do_departamento: dict[str, set[str]] = {}
    for linha in linhas:
        bases_do_departamento.setdefault(linha.categoria, set()).add(vista.base_de(linha.sku))

    # Item 5: código que existiu no Estoque e saiu → o simples ativo da numeração que não é .sp.
    estado = list(linhas)  # as linhas com as trocas já aceitas (a DUIMP é conferida em cima dele)
    for linha in sorted(linhas, key=lambda x: (x.chave, str(x.id))):
        novo = _alvo_da_troca(vista, linha, categorias, usados)
        if novo is None or not pode_trocar(vista, linha, sinais, agora):
            continue
        if not duimp_igual(estado, linha, novo.sku):
            aviso = (linha.id, linha.sku, novo.sku)
            if aviso not in _TROCAS_AVISADAS:
                _TROCAS_AVISADAS.add(aviso)
                logger.warning(
                    "importacao_troca_bloqueada_duimp",
                    id=str(linha.id),
                    de=linha.sku,
                    para=novo.sku,
                    categoria=linha.categoria,
                )
            continue
        usados.add(novo.chave)
        estado = [replace(x, sku=novo.sku) if x.id == linha.id else x for x in estado]
        plano.trocar.append(Troca(linha.id, linha.sku, novo.sku, novo.bling_id, linha.updated_at))

    # 11/12/2026: o Custo da linha é o do Estoque › Produtos, pelo código exato (já com a troca
    # acima). Código que o cadastro do ERP não traz: fica o custo da linha.
    for linha in sorted(estado, key=lambda x: (x.chave, str(x.id))):
        if linha.categoria not in categorias:
            continue
        alvo = vista.custo_de(linha.sku)
        if alvo is not None and alvo != linha.custo_bling:
            plano.custos.append(Custo(linha.id, linha.sku, linha.custo_bling, alvo))

    # Item 3: a numeração do departamento sem linha nele → a linha nasce.
    for cat in categorias:
        ja_tem = bases_do_departamento.get(cat, set())
        for base in sorted(vista.bases):
            if base in ja_tem:
                continue
            produto = escolher(vista.bases[base].do_departamento(cat))
            if produto is None:
                continue
            if len(produto.sku) > SKU_MAX_IMPORTACAO:
                logger.warning(
                    "importacao_linha_codigo_longo", sku=produto.sku[:120], categoria=cat
                )
                continue
            plano.criar.append(
                {
                    "id": uuid4(),
                    "categoria": cat,
                    "sku": produto.sku,
                    "modelo_bling": produto.nome[:NOME_MAX_IMPORTACAO].rstrip() or None,
                    "custo_bling": _custo_coluna(produto.custo),
                    "frete_type": "regular",
                }
            )
    return plano


async def _linhas_gravadas(session: AsyncSession) -> list[LinhaGravada]:
    return [
        LinhaGravada(*r)
        for r in (
            await session.execute(
                select(
                    ImportProduct.id,
                    ImportProduct.categoria,
                    ImportProduct.sku,
                    ImportProduct.duimp,
                    ImportProduct.created_at,
                    ImportProduct.updated_at,
                    ImportProduct.bling_product_id,
                    ImportProduct.bling_sync_status,
                    ImportProduct.bling_sync_done_at,
                    ImportProduct.custo_bling,
                )
            )
        ).all()
    ]


async def _codigos_postos_por_pessoa(
    session: AsyncSession, ids: Sequence[UUID]
) -> list[tuple[str, datetime, str | None]]:
    """(id da linha, quando, código) da ÚLTIMA vez que uma pessoa pôs o código nas linhas `ids`
    — "Criar produto" (I) ou SKU mudado (U com "sku" no depois). O Histórico guarda só o que
    pessoas mudam (o Sistema, com o ator zero, não conta); índice (tabela, registro_id)."""
    ha = HistoricoAlteracao
    return [
        (r[0], r[1], r[2])
        for r in (
            await session.execute(
                select(ha.registro_id, ha.criado_em, ha.depois["sku"].astext)
                .where(
                    ha.tabela == ImportProduct.__tablename__,
                    ha.registro_id.in_([str(i) for i in ids]),
                    ha.ator_id.is_not(None),
                    ha.ator_id != historico_sistema.ATOR_SISTEMA,
                    ha.operacao.in_(("I", "U")),
                    ha.depois.has_key("sku"),
                )
                .order_by(ha.registro_id, ha.criado_em.desc(), ha.id.desc())
                .distinct(ha.registro_id)
            )
        ).all()
    ]


async def _sinais_da_troca(session: AsyncSession, candidatas: dict[UUID, str]) -> SinaisDaTroca:
    """Os sinais do item 5 para as candidatas: quantidade em algum lote e quem pôs o código de
    hoje (`_codigos_postos_por_pessoa`). Leitura do Histórico que falha: nenhuma troca nesta
    leitura (as linhas que faltam nascem assim mesmo)."""
    ids = sorted(candidatas, key=str)
    em_lote = set(
        (
            await session.execute(
                select(ImportLoteItem.product_id)
                .where(ImportLoteItem.product_id.in_(ids), ImportLoteItem.quantidade != 0)
                .distinct()
            )
        ).scalars()
    )
    try:
        async with session.begin_nested():
            linhas = await _codigos_postos_por_pessoa(session, ids)
    except Exception as e:  # noqa: BLE001 — sem o Histórico, não troca (cria assim mesmo)
        logger.warning("importacao_troca_historico_falhou", err=type(e).__name__, msg=str(e)[:200])
        return SinaisDaTroca(em_lote=em_lote, historico_lido=False)
    digitado_em: dict[UUID, datetime] = {}
    for registro_id, criado_em, sku in linhas:
        try:
            linha_id = UUID(str(registro_id))
        except ValueError:
            continue
        if sku is not None and sku.strip().lower() == candidatas.get(linha_id):
            digitado_em[linha_id] = criado_em
    return SinaisDaTroca(em_lote=em_lote, digitado_em=digitado_em)


async def _planejar_agora(
    session: AsyncSession, vista: VistaEstoque, categorias: Sequence[str]
) -> Plano:
    """`planejar` com as linhas lidas agora e, só se houver candidata à troca, os sinais dela."""
    linhas = await _linhas_gravadas(session)
    candidatas = candidatas_a_troca(vista, linhas, categorias)
    sinais = await _sinais_da_troca(session, candidatas) if candidatas else None
    return planejar(vista, linhas, categorias, sinais)


def _acao(criadas: int, trocadas: int, custos: int = 0) -> str:
    partes = []
    if criadas:
        partes.append(
            "criou a linha de Compras pelo Estoque"
            if criadas == 1
            else f"criou {criadas} linhas de Compras pelo Estoque"
        )
    if trocadas:
        partes.append(
            "trocou o código de uma linha de Compras pelo do Estoque"
            if trocadas == 1
            else f"trocou o código de {trocadas} linhas de Compras pelo do Estoque"
        )
    if custos:
        partes.append(
            "acertou o Custo de uma linha de Compras pelo do Estoque"
            if custos == 1
            else f"acertou o Custo de {custos} linhas de Compras pelo do Estoque"
        )
    return " e ".join(partes)


async def _gravar(session: AsyncSession, plano: Plano) -> tuple[int, int]:
    req_id = uuid4()
    await historico_sistema.marcar(session, req_id)
    criadas: list = []
    if plano.criar:
        criadas = (
            await session.execute(
                pg_insert(ImportProduct)
                .values(plano.criar)
                .on_conflict_do_nothing()
                .returning(ImportProduct.categoria, ImportProduct.sku)
            )
        ).all()
    trocadas = 0
    for t in plano.trocar:
        # O updated_at fica o mesmo (ver item 5 no topo): a DUIMP da base não muda de dona.
        # O id do Bling passa a ser o do produto do código novo (o Bling mantém o id ao trocar o
        # código); sem ele, vazio — e o status do "Enviar pro Bling" também (não fica "Enviado"
        # sem id).
        valores: dict = {
            "sku": t.novo,
            "bling_product_id": t.bling_product_id,
            "updated_at": ImportProduct.updated_at,
        }
        if t.bling_product_id is None:
            valores["bling_sync_status"] = None
        condicoes = [
            ImportProduct.id == t.id,
            func.lower(func.btrim(ImportProduct.sku)) == t.antigo.strip().lower(),
            # Ninguém mexeu na linha nem pediu o "Enviar pro Bling" desde a leitura.
            or_(
                ImportProduct.bling_sync_status.is_(None),
                func.lower(ImportProduct.bling_sync_status).not_in(_STATUS_SEM_TROCA),
            ),
        ]
        if t.updated_at is not None:
            condicoes.append(ImportProduct.updated_at == t.updated_at)
        r = await session.execute(
            update(ImportProduct)
            .where(*condicoes)
            .values(**valores)
            .execution_options(synchronize_session=False)
        )
        if r.rowcount:
            trocadas += 1
            logger.info(
                "importacao_codigo_trocado",
                id=str(t.id),
                de=t.antigo,
                para=t.novo,
                bling_product_id=t.bling_product_id,
            )
    acertados: list[Custo] = []
    for c in plano.custos:
        # O updated_at fica o mesmo, como na troca de código: a DUIMP da base não muda de dona.
        # Só grava se o código ainda é o lido (a troca acima pode não ter passado) e o custo
        # ainda diverge.
        r = await session.execute(
            update(ImportProduct)
            .where(
                ImportProduct.id == c.id,
                func.lower(func.btrim(ImportProduct.sku)) == c.sku.strip().lower(),
                ImportProduct.custo_bling.is_distinct_from(c.para),
            )
            .values(custo_bling=c.para, updated_at=ImportProduct.updated_at)
            .execution_options(synchronize_session=False)
        )
        if r.rowcount:
            acertados.append(c)
    if criadas or trocadas or acertados:
        await historico_sistema.registrar(
            session,
            req_id,
            metodo="GET",
            rota=ROTA_LISTA,
            acao=_acao(len(criadas), trocadas, len(acertados)),
        )
    await historico_sistema.desmarcar(session)
    if acertados:
        logger.info(
            "importacao_custos_pelo_estoque",
            n=len(acertados),
            linhas=[f"{c.sku}: {c.de} → {c.para}" for c in acertados][:50],
        )
    if criadas:
        logger.info(
            "importacao_linhas_criadas",
            n=len(criadas),
            linhas=[f"{c}:{s}" for c, s in criadas][:50],
        )
    return len(criadas), trocadas


def chave_da_trava() -> str:
    """A chave do advisory lock de quem grava linhas da Importação pelo Estoque (a tela, M-521)."""
    return f"{get_settings().database_schema}.importacao_linhas_do_estoque"


async def sincronizar_na_transacao(
    session: AsyncSession, vista: VistaEstoque, categorias: Sequence[str]
) -> tuple[int, int] | None:
    """Itens 3 e 5 DENTRO da transação de quem chama: sem commit e sem engolir erro. Devolve
    (criadas, trocadas); None = nada a fazer (nem trava nem grava). A tela chama por
    `sincronizar_linhas`; o roteiro da M-521 (scripts/compras_refazer_m521), que apaga as linhas e
    as recria pela regra na mesma transação, chama direto."""
    cats = [c for c in categorias if c in DEPARTAMENTOS]
    if (await _planejar_agora(session, vista, cats)).vazio:
        return None
    async with session.begin_nested():
        await session.execute(_TRAVA, {"chave": chave_da_trava()})
        # Com a trava: lidas de novo (quem abriu junto já pode ter gravado).
        plano = await _planejar_agora(session, vista, cats)
        if plano.vazio:
            return 0, 0
        return await _gravar(session, plano)


async def sincronizar_linhas(
    session: AsyncSession, vista: VistaEstoque | None, categorias: Sequence[str]
) -> None:
    """Itens 3 e 5: cria as linhas que faltam nos `categorias` e troca os códigos que saíram do
    Estoque. Sem nada a fazer, nem trava nem grava. Qualquer erro vai para o registro e desfaz só
    isto (a lista sai assim mesmo, com as linhas de antes)."""
    if vista is None:
        return
    cats = [c for c in categorias if c in DEPARTAMENTOS]
    try:
        if await sincronizar_na_transacao(session, vista, cats) is None:
            return
        await session.commit()
    except Exception as e:  # noqa: BLE001 — falhou: registra e a lista sai
        logger.warning(
            "importacao_linhas_estoque_falhou",
            err=type(e).__name__,
            msg=str(e)[:300],
            categorias=cats,
        )
        await session.rollback()
