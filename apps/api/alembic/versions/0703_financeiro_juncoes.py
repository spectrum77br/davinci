"""Financeiro › Regra de lançamento: a tabela das 7 junções e a Empresa pagadora/compradora (M-1105)

Pedido do dono (Financeiro passo 3, 18/12/2026). Cada junção (uma tela que lança conta no
Financeiro) ganha a sua regra: o valor (só as 3 que têm), a empresa, a categoria, o centro de custo
e, na DUIMP, o parceiro. As junções ainda lançam como antes (pedidos seguintes); a regra do valor da
Devolução, da Manutenção e da Conferência passa a ser lida e gravada aqui.

ESTRUTURA (só aditiva):
- `financeiro_juncoes` (nova): chave PK (comissao, compras, conferencia, devolucao, duimp,
  manutencao, reembolsos), nome, regra JSONB, empresa_origem (fixa por junção), empresa_padrao_id,
  categoria_id, categoria_receber_id, centro_custo_id, parceiro_id (todas FK RESTRICT),
  atualizado_por e timestamps. CHECKs: a chave e a empresa_origem que valem (o par fixo); a
  empresa_padrao_id só na Devolução e na Manutenção; a categoria_receber_id só nos Reembolsos; o
  parceiro_id só na DUIMP. O gatilho do Histórico já aqui.
- `company_id` (FK companies, RESTRICT, com índice), opcional, em `equipes` (Empresa pagadora),
  `produto_tag_fornecedores` (Empresa pagadora da Tag de envio) e `import_lotes` (Empresa
  compradora). Nenhum UPDATE nessas três: ficam vazias.

DADOS (a carga única, marcada "Sistema" no Histórico: o gatilho grava as 7 linhas e um evento
junta as 7):
- regra: Devolução e Manutenção de `configuracoes_seguras` "financeiro_regras:<tabela>" (sem linha,
  os padrões de services/financeiro_regras: R$ 12,00 por pedido; 30 dias, R$ 10,00 e R$ 10,00),
  campo a campo; Conferência de "financeiro_regras:conferencia" ({} sem linha); as outras {}.
  `configuracoes_seguras` fica como está (o código de antes lê dali).
- categorias pelo nome (sem diferenciar maiúscula); a sem grupo só de raiz (parent_id IS NULL), a
  "Grupo › Nome" com o grupo de raiz: Comissão = Bonificação; Compras e DUIMP = Compras › IMPORTADO;
  Conferência = Folha › ENVIOS; Devolução = Folha › PGTO; Manutenção = Conserto; Reembolsos =
  Reembolso Cliente (pagar) e Vendas em marketplace (receber). Não achou: vazia, sem erro (o log
  diz quais).
- empresa, centro e parceiro vazios.

TRAVA: `SET LOCAL lock_timeout = '5s'` (ALTER TABLE em equipes, produto_tag_fornecedores e
import_lotes e as chaves novas). Se estourar, nada mudou; é só rodar de novo.

DOWNGRADE: recusa (e nada muda) se alguém já gravou uma junção (`atualizado_por` preenchido: a regra
gravada depois da carga só está aqui) ou se uma equipe, tag ou lote já tem empresa; sem isso, tira
tudo (a regra de antes continua em `configuracoes_seguras`).

Revision ID: 0703_financeiro_juncoes
Revises: 0702_financeiro_contas_campos
Create Date: 2026-12-18
"""

# ruff: noqa: S608 — SQL montado só com o schema e nomes fixos deste arquivo
import json
from collections.abc import Sequence
from decimal import Decimal, InvalidOperation
from uuid import UUID, uuid4

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0703_financeiro_juncoes"
down_revision: str | None = "0702_financeiro_contas_campos"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
TABELA = "financeiro_juncoes"
ATOR_SISTEMA = str(UUID(int=0))  # o "Sistema" do Histórico (app/historico/sistema.py)

# Cópia de app/models/financeiro_juncoes.JUNCOES (a migration não importa o app): chave -> (nome,
# empresa_origem). O teste confere que são iguais.
JUNCOES: dict[str, tuple[str, str]] = {
    "comissao": ("Comissão", "equipe"),
    "compras": ("Compras", "lote"),
    "conferencia": ("Conferência", "tag"),
    "devolucao": ("Devolução", "escolher"),
    "duimp": ("DUIMP", "lote"),
    "manutencao": ("Manutenção", "escolher"),
    "reembolsos": ("Reembolsos", "loja_do_pedido"),
}
EMPRESA_ORIGENS = ("equipe", "lote", "tag", "escolher", "loja_do_pedido")
# As categorias da carga: (grupo de raiz ou None, nome). Cópia do pedido do dono.
CATEGORIAS: dict[str, tuple[str | None, str]] = {
    "comissao": (None, "Bonificação"),
    "compras": ("Compras", "IMPORTADO"),
    "conferencia": ("Folha", "ENVIOS"),
    "devolucao": ("Folha", "PGTO"),
    "duimp": ("Compras", "IMPORTADO"),
    "manutencao": (None, "Conserto"),
    "reembolsos": (None, "Reembolso Cliente"),
}
CATEGORIAS_RECEBER: dict[str, tuple[str | None, str]] = {
    "reembolsos": (None, "Vendas em marketplace"),
}
# Os padrões de app/services/financeiro_regras.TABELAS (o dinheiro em texto, como ela grava).
PADROES: dict[str, dict[str, object]] = {
    "devolucao": {"valor_pedido": "12.00"},
    "manutencao": {"prazo_dias": 30, "no_prazo": "10.00", "fora_prazo": "10.00"},
}
CHAVE_REGRA = "financeiro_regras:"
# As três tabelas que ganham a empresa: (tabela, nome da empresa na tela).
COM_EMPRESA: tuple[tuple[str, str], ...] = (
    ("equipes", "Empresa pagadora"),
    ("produto_tag_fornecedores", "Empresa pagadora"),
    ("import_lotes", "Empresa compradora"),
)
FKS: tuple[tuple[str, str], ...] = (
    ("empresa_padrao_id", "companies"),
    ("categoria_id", "financeiro_categorias"),
    ("categoria_receber_id", "financeiro_categorias"),
    ("centro_custo_id", "centros_custo"),
    ("parceiro_id", "financeiro_agentes"),
)


def _t(tabela: str) -> str:
    return f'"{SCHEMA}".{tabela}'


def _lista(valores) -> str:
    return ", ".join(f"'{v}'" for v in valores)


def _gatilho(tabela: str) -> str:
    return (
        f'CREATE TRIGGER historico_captura AFTER INSERT OR UPDATE OR DELETE ON "{SCHEMA}".{tabela}'
        " FOR EACH ROW WHEN (coalesce(current_setting('davinci.ator', true), '') <> '')"
        f' EXECUTE FUNCTION "{SCHEMA}".historico_captura()'
    )


def _dinheiro(v: object) -> str | None:
    """O dinheiro guardado ("10.00", 10 ou 10.5) como texto de 2 casas; None se não for dinheiro."""
    if isinstance(v, bool) or not isinstance(v, int | float | str):
        return None
    try:
        d = Decimal(str(v).strip())
    except InvalidOperation:
        return None
    if not d.is_finite() or d < 0 or d != d.quantize(Decimal("0.01")):
        return None
    return str(d.quantize(Decimal("0.01")))


def _dias(v: object) -> int | None:
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= 3650:
        return None
    return v


def regra_da_carga(chave: str, guardada: dict | None) -> dict:
    """A regra que a carga grava: na Devolução e na Manutenção, o padrão com o que estiver guardado
    por cima, campo a campo (o campo torto fica no padrão, como services/financeiro_regras.ler faria
    se pudesse ler); na Conferência, o guardado como está; nas outras, {}."""
    if chave in PADROES:
        regra = dict(PADROES[chave])
        for campo, v in (guardada or {}).items():
            if campo not in regra:
                continue
            certo = _dias(v) if campo == "prazo_dias" else _dinheiro(v)
            if certo is not None:
                regra[campo] = certo
        return regra
    if chave == "conferencia":
        return dict(guardada or {})
    return {}


def _categoria(conn: sa.Connection, grupo: str | None, nome: str) -> UUID | None:
    """A categoria pelo nome (sem diferenciar maiúscula): sem grupo, só a de raiz; com grupo, a de
    dentro do grupo de raiz com aquele nome. None se não achar."""
    if grupo is None:
        q = (
            f"SELECT id FROM {_t('financeiro_categorias')}"
            " WHERE parent_id IS NULL AND lower(nome) = lower(:nome)"
        )
        return conn.execute(sa.text(q), {"nome": nome}).scalar()
    q = (
        f"SELECT c.id FROM {_t('financeiro_categorias')} c"
        f" JOIN {_t('financeiro_categorias')} g ON g.id = c.parent_id"
        " WHERE g.parent_id IS NULL AND lower(g.nome) = lower(:grupo)"
        " AND lower(c.nome) = lower(:nome)"
    )
    return conn.execute(sa.text(q), {"grupo": grupo, "nome": nome}).scalar()


def _evento(conn: sa.Connection, req_id: str) -> None:
    """O evento "Sistema" com as 7 linhas que o gatilho guardou (como a 0700)."""
    n = conn.execute(
        sa.text(f"SELECT count(*) FROM {_t('historico_alteracao')} WHERE req_id = :req"),
        {"req": req_id},
    ).scalar_one()
    if not n:
        return
    conn.execute(
        sa.text(
            f"INSERT INTO {_t('historico_evento')}"
            " (req_id, ator_id, ator_nome, via, metodo, rota, caminho, tela, acao, status,"
            " n_alteracoes, itens_texto)"
            " VALUES (:req, NULL, 'Sistema', 'sistema', 'POST', '/api/financeiro/juncoes',"
            " '/api/financeiro/juncoes', 'Cadastros › Financeiro › Regra de lançamento', :acao,"
            " 200, :n, :itens)"
        ),
        {
            "req": req_id,
            "acao": "criou as 7 regras de lançamento (migração 0703)",
            "n": n,
            "itens": "7 regras de lançamento",
        },
    )


def carga(conn: sa.Connection) -> list[dict]:
    """As 7 linhas da carga (só lê): [{chave, nome, regra, empresa_origem, categoria_id,
    categoria_receber_id}]. A simulação na produção roda os mesmos SELECTs."""
    guardadas = {
        chave.removeprefix(CHAVE_REGRA): detalhe
        for chave, detalhe in conn.execute(
            sa.text(
                f"SELECT chave, detalhe FROM {_t('configuracoes_seguras')} WHERE chave IN :chaves"
            ).bindparams(sa.bindparam("chaves", expanding=True)),
            {"chaves": [CHAVE_REGRA + c for c in ("devolucao", "manutencao", "conferencia")]},
        )
    }
    linhas = []
    for chave, (nome, origem) in JUNCOES.items():
        receber = CATEGORIAS_RECEBER.get(chave)
        linhas.append(
            {
                "chave": chave,
                "nome": nome,
                "regra": regra_da_carga(chave, guardadas.get(chave)),
                "empresa_origem": origem,
                "categoria_id": _categoria(conn, *CATEGORIAS[chave]),
                "categoria_receber_id": _categoria(conn, *receber) if receber else None,
            }
        )
    return linhas


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        TABELA,
        sa.Column("chave", sa.Text(), nullable=False),
        sa.Column("nome", sa.Text(), nullable=False),
        sa.Column(
            "regra",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("empresa_origem", sa.Text(), nullable=False),
        *(sa.Column(c, postgresql.UUID(as_uuid=True), nullable=True) for c, _ in FKS),
        sa.Column("atualizado_por", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(f"chave IN ({_lista(JUNCOES)})", name=op.f(f"ck_{TABELA}_chave_valida")),
        sa.CheckConstraint(
            f"empresa_origem IN ({_lista(EMPRESA_ORIGENS)})",
            name=op.f(f"ck_{TABELA}_empresa_origem_valida"),
        ),
        sa.CheckConstraint(
            " OR ".join(
                f"(chave = '{c}' AND empresa_origem = '{o}')" for c, (_n, o) in JUNCOES.items()
            ),
            name=op.f(f"ck_{TABELA}_empresa_origem_da_juncao"),
        ),
        sa.CheckConstraint(
            "empresa_padrao_id IS NULL OR chave IN ('devolucao', 'manutencao')",
            name=op.f(f"ck_{TABELA}_empresa_padrao_so_escolher"),
        ),
        sa.CheckConstraint(
            "categoria_receber_id IS NULL OR chave IN ('reembolsos')",
            name=op.f(f"ck_{TABELA}_categoria_receber_so_reembolsos"),
        ),
        sa.CheckConstraint(
            "parceiro_id IS NULL OR chave IN ('duimp')", name=op.f(f"ck_{TABELA}_parceiro_so_duimp")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(regra) = 'object'", name=op.f(f"ck_{TABELA}_regra_objeto")
        ),
        *(
            sa.ForeignKeyConstraint(
                [coluna],
                [f"{SCHEMA}.{alvo}.id"],
                name=op.f(f"fk_{TABELA}_{coluna}_{alvo}"),
                ondelete="RESTRICT",
            )
            for coluna, alvo in FKS
        ),
        sa.PrimaryKeyConstraint("chave", name=op.f(f"pk_{TABELA}")),
        schema=SCHEMA,
    )
    op.execute(_gatilho(TABELA))
    for tabela, _rotulo in COM_EMPRESA:
        op.add_column(
            tabela,
            sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=True),
            schema=SCHEMA,
        )
        op.create_foreign_key(
            op.f(f"fk_{tabela}_company_id_companies"),
            tabela,
            "companies",
            ["company_id"],
            ["id"],
            source_schema=SCHEMA,
            referent_schema=SCHEMA,
            ondelete="RESTRICT",
        )
        op.create_index(f"ix_{tabela}_company_id", tabela, ["company_id"], schema=SCHEMA)

    # A carga, marcada "Sistema": o gatilho do Histórico grava as 7 linhas.
    conn = op.get_bind()
    linhas = carga(conn)
    req_id = str(uuid4())
    conn.execute(
        sa.text(
            "SELECT set_config('davinci.ator', :ator, true), set_config('davinci.req', :req, true)"
        ),
        {"ator": ATOR_SISTEMA, "req": req_id},
    )
    for linha in linhas:
        conn.execute(
            sa.text(
                f"INSERT INTO {_t(TABELA)} (chave, nome, regra, empresa_origem, categoria_id,"
                " categoria_receber_id) VALUES (:chave, :nome, CAST(:regra AS jsonb),"
                " :empresa_origem, :categoria_id, :categoria_receber_id)"
            ),
            {**linha, "regra": json.dumps(linha["regra"])},
        )
    _evento(conn, req_id)
    conn.execute(
        sa.text("SELECT set_config('davinci.ator', '', true), set_config('davinci.req', '', true)")
    )
    sem = [
        linha["chave"]
        for linha in linhas
        if linha["categoria_id"] is None
        or (linha["chave"] in CATEGORIAS_RECEBER and linha["categoria_receber_id"] is None)
    ]
    faltam = ", ".join(sem) or "nenhuma"
    print(f"[0703] 7 regras de lançamento criadas; categoria não achada em: {faltam}")


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    conn = op.get_bind()
    gravadas = conn.execute(
        sa.text(f"SELECT count(*) FROM {_t(TABELA)} WHERE atualizado_por IS NOT NULL")
    ).scalar_one()
    com_empresa = {
        tabela: conn.execute(
            sa.text(f"SELECT count(*) FROM {_t(tabela)} WHERE company_id IS NOT NULL")
        ).scalar_one()
        for tabela, _rotulo in COM_EMPRESA
    }
    if gravadas or any(com_empresa.values()):
        partes = (
            [f"{gravadas} regra(s) de lançamento gravada(s) depois da carga"] if gravadas else []
        )
        partes += [f"{n} linha(s) de {t} com empresa" for t, n in com_empresa.items() if n]
        raise RuntimeError(f"[0703] não desce: {'; '.join(partes)}. Nada feito.")
    for tabela, _rotulo in reversed(COM_EMPRESA):
        op.drop_index(f"ix_{tabela}_company_id", table_name=tabela, schema=SCHEMA)
        op.drop_constraint(
            op.f(f"fk_{tabela}_company_id_companies"), tabela, type_="foreignkey", schema=SCHEMA
        )
        op.drop_column(tabela, "company_id", schema=SCHEMA)
    op.drop_table(TABELA, schema=SCHEMA)
