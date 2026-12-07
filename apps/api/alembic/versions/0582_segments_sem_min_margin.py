"""Segmento sem a Margem Mín (M-537): cópia, view do pedido sem ela e DROP

Pedido M-537 (dono, 05/12/2026 16:10, com a foto da aba Segmentos): "O que vai ser excluído é a
tabela cadastro -->segmentos. Me expressei errado. pode excluir essa tabela". Lido como: sai a
Margem Mín da categoria (`segments.min_margin`, em fração: 0,18 = 18%), que só a aba Segmentos
editava e que deixou de decidir a margem do pedido na M-506 (a mínima da Margem é a "Margem
mínima" da conta em Vendas › Contas, M-497, que FICA). A tabela `segments` fica: é o cadastro de
Categoria de venda.

O QUE FAZ, nesta ordem, numa transação só:
(a) trava a ESCRITA em `segments` (SHARE: ninguém grava entre a cópia e o DROP; a leitura
    continua) e cria a cópia `segments_backup_m537_20261206` com id, parent_id, name e min_margin
    de TODOS os segmentos (com e sem margem). Se a cópia já existir, para e avisa: nunca
    sobrescreve;
(b) recria `vw_bling_pedidos` (CREATE OR REPLACE) com AS MESMAS colunas, tipos e ordem: o texto é
    o da view no banco (pg_get_viewdef), do qual saem SÓ os dois termos que leem
    segments.min_margin — o da categoria (leaf.min_margin) e o da Queima de estoque para código
    "z" (qz.min_margin) —, nas duas expressões (min_margin e margin_floor_diff), e a busca da
    Queima pelo nome (o LEFT JOIN … qz). Fica:
        min_margin        = COALESCE(pr.margem_min, 0.09)::numeric(6,4)
        margin_floor_diff = margem − COALESCE(pr.margem_min, 0.09)
    (o valor do produto, Produtos 2, e o 9%). O resto do texto não muda. Se o texto não tiver
    exatamente os 2 termos e a 1 busca esperados, PARA (RuntimeError) e nada muda;
(c) apaga `segments.min_margin` (RESTRICT, sem CASCADE: se ainda houver algo no banco que dependa
    dela, o banco recusa e nada muda).

QUEM HERDA DA VIEW não precisa ser recriado: vw_conciliacao_margens_marketplace(_all) e as funções
conciliacao_margens_for_bling_id e refunds_freight_for_pedido leem vw_bling_pedidos.min_margin e
margin_floor_diff pelo nome, e as colunas continuam lá, com o mesmo tipo e a mesma posição (o
CREATE OR REPLACE mantém dono, permissões e dependentes). A cópia `verificar_margem` (SELECT v.*
da vw_conciliacao_margens_marketplace) continua com as mesmas colunas. Os valores de
margem_minima, bling_margem_vs_minima e marketplace_margem_vs_minima dela passam a vir sem a da
categoria (o item de categoria com 18% passa a 9% ou ao valor do produto) a cada releitura; nada
os lê (M-506: a tela Margem, o robô, o Informar, o Vigia, o Atendimento e o Excel usam
routers/margens._MARGEM_MINIMA_SQL). NÃO mexe em produto_condicoes_especiais.piso,
segment_special_dates.min_margin, produto_regras.margem_min, pricing_accounts.margem_minima_pct
nem no resto de `segments`.

ORDEM NO AR: primeiro o código da M-537 (modelo Segment e schemas sem min_margin; Produtos 2 sem a
margem herdada), só com ele rodando esta migration. Na ordem contrária, todo SELECT da linha
inteira de `segments` (Tabela de Preços, Produtos, Categoria de venda…) pede coluna que não existe
e dá erro 500. E só depois dos pedidos da margem no ar (M-497 e M-506) e da aba Segmentos fora
(M-496: sem apps/web/pages/admin/segments.vue).

Esperado na produção (leitura de 05/12/2026 16:18 e de 06/12/2026): 27 segmentos, 16 com Margem
Mín (3 de Celular 18%, 4 de Eletro 25%, 4 de Mala 20% e 5 do Catálogo, 7% a 15%). Conferir ANTES
e DEPOIS do upgrade:
    SELECT count(*), count(min_margin) FROM davinci.segments;          -- antes: 27 | 16
    SELECT count(*), count(min_margin)
      FROM davinci.segments_backup_m537_20261206;                         -- depois: 27 | 16
    SELECT count(*) FROM information_schema.columns
     WHERE table_schema = 'davinci' AND table_name = 'segments'
       AND column_name = 'min_margin';                                            -- depois: 0

`SET LOCAL lock_timeout = '5s'` como na 0552: `segments` e a view são lidas a toda hora; se
algo as segurar por mais de 5 s, a migration desiste sem mudar nada (nem a cópia fica) e é só
rodar de novo.

DOWNGRADE: recria a coluna (NUMERIC(6,4), vazia, agora no fim da tabela), devolve os valores da
cópia pelo id e volta a view ao texto de antes (os dois termos e a busca da Queima de volta, no
mesmo lugar). Segmento criado depois do upgrade fica sem margem. A cópia continua no banco (para
subir de novo, ela tem de ser apagada à mão antes, depois de conferida). Sem a cópia, o downgrade
para com erro e nada muda.

Revision ID: 0582_segments_sem_min_margin
Revises: 0581_origem_fiscal
Create Date: 2026-12-06
"""

# ruff: noqa: S608 — SQL montado só com nomes fixos desta migration (schema), sem entrada de fora
import re
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0582_segments_sem_min_margin"
# Reencadeada em 06/12/2026 (noite) sobre a head do ar: a 0585 (M-543) e a 0586 (M-549) entraram
# antes. O número fica 0582 (as três desta frente já estavam numeradas); a ordem é a do encadeamento.
# Se outra migration entrar antes, quem publicar depois reencadeia.
down_revision: str | None = "0586_produto_regras_vendas_queima"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"

TABELA = "segments"
COLUNA = "min_margin"
COPIA = "segments_backup_m537_20261206"
VIEW = "vw_bling_pedidos"
_JA_EXISTE = (
    f"M-537: a cópia {COPIA} já existe. Confira e apague à mão antes de rodar esta migration de"
    " novo (ela nunca sobrescreve a cópia)."
)
_SEM_COPIA = f"M-537 (downgrade): a cópia {COPIA} não existe; sem ela a coluna não volta."

# ------------------------------------------------------------------ o texto da view
# pg_get_viewdef(…, true) devolve o texto "bonito" (o da produção em 06/12/2026, igual ao da 0516);
# os padrões aceitam também a forma sem "pretty" (parênteses a mais) e o nome com schema.

# O termo da categoria + o da Queima de estoque, dentro do COALESCE (aparece 2 vezes: na coluna
# min_margin e na margin_floor_diff).
_TERMOS_ANTIGOS = re.compile(
    r"COALESCE\(pr\.margem_min,\s*leaf\.min_margin,\s*"
    r"CASE\s+WHEN\s+\(?lower\(wm\.item_codigo\)\s*~~\s*'z%'::text\)?\s+THEN\s+qz\.min_margin\s+"
    r"ELSE\s+NULL::numeric\s+END,\s*0\.09\)"
)
_TERMOS_NOVOS = "COALESCE(pr.margem_min, 0.09)"
# Para o downgrade: o COALESCE sem os dois termos (2 vezes) volta a tê-los.
_SEM_TERMOS = re.compile(r"COALESCE\(pr\.margem_min,\s*0\.09\)")
_COM_TERMOS = (
    "COALESCE(pr.margem_min, leaf.min_margin, CASE WHEN lower(wm.item_codigo) ~~ 'z%'::text"
    " THEN qz.min_margin ELSE NULL::numeric END, 0.09)"
)
# A busca da Queima de estoque pelo nome (1 vez), com o espaço antes dela.
_BUSCA_QUEIMA = re.compile(
    r"\s*LEFT\s+JOIN\s+\(\s*SELECT\s+s2\.min_margin\s+FROM\s+(?:\"?\w+\"?\.)?segments\s+s2\s+"
    r"WHERE\s+lower\(\(?s2\.name\)?(?:::text)?\)\s*=\s*'queima de estoque'::text\s+"
    r"LIMIT\s+1\)\s+qz\s+ON\s+true"
)
# Onde a busca volta no downgrade: logo depois do JOIN da raiz (1 vez), como era.
_JOIN_RAIZ = re.compile(
    r"LEFT\s+JOIN\s+(?:\"?\w+\"?\.)?segments\s+root\s+ON\s+\(*root\.id\s*=\s*leaf\.parent_id\)*"
)
# O que não pode sobrar depois do upgrade (só o nome da coluna de saída, "AS min_margin", fica).
_LEITURA_DA_COLUNA = re.compile(r"\b(?:leaf|qz|s2|root)\.min_margin\b|\bqz\.")


def _sem_a_minima_do_segmento(texto: str) -> str:
    """O texto da view sem os dois termos e sem a busca da Queima. Para (RuntimeError) se não
    achar exatamente 2 termos e 1 busca, ou se algo ainda ler segments.min_margin."""
    novo, n_termos = _TERMOS_ANTIGOS.subn(_TERMOS_NOVOS, texto)
    novo, n_busca = _BUSCA_QUEIMA.subn("", novo)
    if n_termos != 2 or n_busca != 1 or _LEITURA_DA_COLUNA.search(novo):
        raise RuntimeError(
            f"0582: {VIEW} não tem o trecho esperado da Margem Mín do segmento (termos "
            f"{n_termos} de 2, busca da Queima {n_busca} de 1). Nada foi mudado; confira a "
            "definição."
        )
    return novo


def _com_a_minima_do_segmento(texto: str) -> str:
    """O inverso: os dois termos e a busca da Queima de volta, no mesmo lugar."""
    if _LEITURA_DA_COLUNA.search(texto):
        raise RuntimeError(f"0582 (downgrade): {VIEW} já lê segments.min_margin; nada mudado.")
    busca = (
        "\n     LEFT JOIN ( SELECT s2.min_margin"
        f'\n           FROM "{SCHEMA}".segments s2'
        "\n          WHERE lower(s2.name::text) = 'queima de estoque'::text"
        "\n         LIMIT 1) qz ON true"
    )
    novo, n_termos = _SEM_TERMOS.subn(_COM_TERMOS, texto)
    novo, n_raiz = _JOIN_RAIZ.subn(lambda m: m.group(0) + busca, novo)
    if n_termos != 2 or n_raiz != 1:
        raise RuntimeError(
            f"0582 (downgrade): {VIEW} não tem o trecho esperado (COALESCE {n_termos} de 2, JOIN "
            f"da raiz {n_raiz} de 1). Nada foi mudado; confira a definição."
        )
    return novo


def _trocar_view(subir: bool) -> None:
    bind = op.get_bind()
    qual = f'"{SCHEMA}".{VIEW}'
    if bind.execute(sa.text("SELECT to_regclass(:q)"), {"q": qual}).scalar() is None:
        print(f"0582: view {qual} não existe; pulada.")
        return
    texto = bind.execute(
        sa.text("SELECT pg_get_viewdef(to_regclass(:q), true)"), {"q": qual}
    ).scalar_one()
    trocar = _sem_a_minima_do_segmento if subir else _com_a_minima_do_segmento
    corpo = trocar(texto).rstrip().rstrip(";")
    # Mesmas colunas, mesmo tipo, mesma ordem: CREATE OR REPLACE mantém dono, permissões e quem
    # depende dela. Texto do próprio banco, mandado como está (sem o text() do SQLAlchemy, que
    # leria um ":palavra" dentro de um literal como parâmetro).
    bind.exec_driver_sql(f"CREATE OR REPLACE VIEW {qual} AS {corpo}")


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    # (a) Ninguém grava em segments até o fim (a leitura continua); a cópia nunca sobrescreve.
    op.execute(f'LOCK TABLE "{SCHEMA}".{TABELA} IN SHARE MODE')
    op.execute(
        f"""
        DO $$
        BEGIN
          IF to_regclass('"{SCHEMA}".{COPIA}') IS NOT NULL THEN
            RAISE EXCEPTION '{_JA_EXISTE}';
          END IF;
        END $$
        """
    )
    op.execute(
        f'CREATE TABLE "{SCHEMA}".{COPIA} AS'
        f' SELECT id, parent_id, name, {COLUNA} FROM "{SCHEMA}".{TABELA}'
    )
    op.execute(
        f'COMMENT ON TABLE "{SCHEMA}".{COPIA} IS'
        " 'M-537 (06/12/2026): a Margem Mín (min_margin, em fração) de todos os segmentos antes"
        " de a coluna sair de segments (migration 0582). O downgrade devolve daqui.'"
    )
    # (b) A view do pedido sem os dois termos e sem a busca da Queima.
    _trocar_view(subir=True)
    # (c) A coluna, sem CASCADE: se algo ainda depender dela, o banco recusa e nada muda.
    op.execute(f'ALTER TABLE "{SCHEMA}".{TABELA} DROP COLUMN {COLUNA} RESTRICT')


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    op.execute(
        f"""
        DO $$
        BEGIN
          IF to_regclass('"{SCHEMA}".{COPIA}') IS NULL THEN
            RAISE EXCEPTION '{_SEM_COPIA}';
          END IF;
        END $$
        """
    )
    op.add_column(TABELA, sa.Column(COLUNA, sa.Numeric(6, 4), nullable=True), schema=SCHEMA)
    op.execute(
        f'UPDATE "{SCHEMA}".{TABELA} AS s SET {COLUNA} = c.{COLUNA}'
        f' FROM "{SCHEMA}".{COPIA} AS c WHERE c.id = s.id'
    )
    # A view volta a ler a coluna (que já voltou, com os valores).
    _trocar_view(subir=False)
