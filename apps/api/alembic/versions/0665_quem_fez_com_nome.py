"""Quem fez: o e-mail de usuário que ficou gravado como texto vira o nome da pessoa (M-958)

Pedido do dono (15/12/2026): "as alterações do sistema, que aparecia o e-mail do usuário, agora
aparece o nome do usuário". Desde a M-953 o que é gravado já sai com o nome; esta migration acerta,
uma vez só, o que ficou gravado antes com o e-mail (a pessoa estava sem nome, ou o caminho gravava
só o e-mail).

O QUE FAZ, numa transação só, nas colunas de QUEM FEZ da lista abaixo e em mais nenhuma:
(a) o valor igual a um `users.email` (sem diferenciar maiúscula nem espaço nas pontas) vira o
    `users.name` aparado; pessoa sem nome vira "—";
(b) nas frases do sistema ("vinculado ao pedido N por fulano", "Devoluções (fulano)", "tirada do
    robô por fulano"), troca só o pedaço que é o e-mail, e só no lugar de quem fez. O endereço de
    uma caixa no meio da frase não muda, mesmo quando é igual ao e-mail de um usuário;
(c) guarda em `quem_fez_email_antigo`, linha por linha, o valor de antes e o de depois.

NÃO TOCA: `users`, as listas de acesso, Integrações › Histórico (lê o nome pelo id), o ERP (traduz
na leitura), login de ferramenta (`nf_faturador.usuario`), e-mail de cliente, de loja, de fornecedor
ou de caixa, e e-mail que não é de nenhum usuário.

`SET LOCAL lock_timeout = '5s'`: se uma linha estiver presa, desiste sem mudar nada; é só rodar de
novo. A saída diz só quantas linhas mudaram em cada coluna, nunca o e-mail.

DOWNGRADE: devolve o valor de antes onde o de depois ainda está lá (o que alguém mudou depois fica)
e apaga a cópia.

Revision ID: 0665_quem_fez_com_nome
Revises: 0664_comissao_pagamentos
Create Date: 2026-12-15
"""

# ruff: noqa: S608 — SQL montado só com os nomes fixos desta migration, sem entrada de fora
import json
import re
from collections.abc import Callable, Sequence
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision: str = "0665_quem_fez_com_nome"
down_revision: str | None = "0664_comissao_pagamentos"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Constante de módulo: o teste troca pelo schema de teste.
SCHEMA = "davinci"
COPIA = "quem_fez_email_antigo"
SEM_NOME = "—"

# Colunas de texto com quem fez: o valor inteiro é a pessoa (ou uma frase curta com ela).
COLUNAS: dict[str, tuple[str, ...]] = {
    # Conciliação
    "conciliacao_pedidos": ("conferido_por", "etapa_por", "custo_zerado_por"),
    "conciliacao_movimentos": ("vinculado_por",),
    "conciliacao_dias": ("fechado_por", "reaberto_por", "reaberto_motivo"),
    "conciliacao_rateios": ("criado_por", "desfeito_por"),
    "conciliacao_rateio_origens": ("vinculado_por_anterior",),
    # Ouvidoria
    "ouvidoria_robos": ("modo_alterado_por", "arquivado_por"),
    "ouvidoria_ocorrencias": ("fechada_por",),
    # Cadastros › Threema
    "threema_envio": ("ativo_alterado_por",),
    "threema_envio_destinatario": ("criado_por",),
    "threema_cadastro_estado": ("alterado_por",),
    "threema_envio_registro": ("ator_nome",),
    # Jurídico e Denúncia
    "juridico_processos": ("criado_por", "atualizado_por"),
    "juridico_movimentacoes": ("criado_por",),
    "juridico_pedidos": ("pedido_por",),
    "juridico_leituras": ("por",),
    "denuncia_anexos": ("enviado_por",),
    "denuncia_casos_extra": ("status_manual_por", "atualizado_por"),
    "denuncia_juridico_pastas": ("pedido_por", "envio_pedido_por"),
    "denuncia_relatorios": ("lido_por",),
    "denuncia_robo_agenda": ("atualizado_por",),
    "denuncia_robo_comandos": ("pedido_por",),
    "denuncia_robo_config": ("atualizado_por",),
    "denuncia_robo_tratadas": ("tratada_por",),
    # Atendimento, Chamados e Garantia
    "atendimento_fatos": ("aprovado_por",),
    "atendimento_trocas": ("criado_por_nome",),
    "chamado_mensagem": ("autor_nome", "excluida_por"),
    "chamado_revisoes": ("autor_nome",),
    "chamado_revisao_dias": ("fechado_por_nome",),
    "chamados": ("revisao_por_nome",),
    # garantia_log fica de fora: só aceita linha nova (gatilho garantia_log_so_insercao), e uma linha
    # com e-mail derrubaria a subida inteira. Em 16/12/2026 nenhuma tinha.
    "pricing_garantia_prazo": ("user_nome",),
    # Estoque e pedidos
    "estoque_entradas": ("criado_por_nome",),
    "estoque_saidas": ("criado_por_nome",),
    "estoque_transferencias": ("criado_por_nome",),
    "estoque_transferencia_linhas": ("resolvido_manual",),
    "produto_trocas_tag": ("criado_por_nome",),
    "produto_copias": ("criado_por_nome",),
    "pedido_alteracoes": ("usuario_nome",),
    "pedido_situacao_historico": ("usuario_nome",),
    "melhor_envio_envios": ("autorizado_por", "comprado_por", "cancelado_por"),
    "melhor_envio_remetentes": ("atualizado_por",),
    # Vendas, Marketing, Compras e Configurações
    "pricing_tarefas_resumo": ("melhoria_por_nome", "melhoria_equipe_por_nome"),
    "conferencia_shopee_execucao": ("criado_por",),
    "compra_pedido": ("emissao_erro",),
    "reembolso_virada": ("por",),
    "configuracoes_seguras": ("atualizado_por",),  # o "por" do token do Melhor Envio é este
}
# Fora daqui porque não ficam no banco: o IP Celular (o link vive no Redis e vence em minutos).

# Textos do sistema: só as linhas que o sistema escreveu, e só o pedaço de quem fez.
FRASES: dict[str, tuple[str, str]] = {
    "chamado_mensagem": ("texto", "tipo = 'sistema'"),
    "atendimento_mensagens": ("texto", "autor = 'sistema'"),
}

# JSON: a chave que guarda a pessoa, ou None = as frases de dentro.
JSONS: dict[str, tuple[str, str | None]] = {
    "mail_message_meta": ("alertas", None),
    "atendimento_trocas": ("passos", None),
    "alerts": ("payload", "atribuida_por"),
}

# O lugar de quem fez nas frases do sistema; o e-mail vem logo depois.
_QUEM_NA_FRASE = re.compile(
    r"(?P<antes>\bpor |Devoluções \(|devolução por peça \(|cobrado refeito \(|pelo DaVinci \("
    r"|conseguiu entregar \()"
    r"(?P<email>[^\s@()<>,;:\"]+@[\w-]+(?:\.[\w-]+)+)"
)


def _trocar_frase(valor: str, nomes: dict[str, str]) -> str:
    """Só o pedaço de quem fez, dentro de uma frase do sistema; o resto fica como está."""
    return _QUEM_NA_FRASE.sub(
        lambda m: m["antes"] + nomes.get(m["email"].lower(), m["email"]), valor
    )


def _trocar(valor: str, nomes: dict[str, str]) -> str:
    """A coluna de quem fez: o valor inteiro, ou a frase curta com a pessoa."""
    inteiro = nomes.get(valor.strip().lower())
    return _trocar_frase(valor, nomes) if inteiro is None else inteiro


def _trocar_json(valor: Any, nomes: dict[str, str], chave: str | None) -> Any:
    if isinstance(valor, dict):
        if chave is not None:
            quem = valor.get(chave)
            return {**valor, chave: _trocar(quem, nomes)} if isinstance(quem, str) else valor
        return {k: _trocar_json(v, nomes, None) for k, v in valor.items()}
    if isinstance(valor, list):
        return [_trocar_json(v, nomes, chave) for v in valor]
    # Um texto solto igual a um e-mail é um endereço (a caixa, o cliente): só a frase muda.
    return _trocar_frase(valor, nomes) if isinstance(valor, str) and chave is None else valor


def _catalogo(bind, tabela: str) -> tuple[list[tuple[str, str]], dict[str, int | None]]:
    """(chave primária com o tipo, {coluna: tamanho máximo}) da tabela; vazio se ela não existe."""
    colunas = bind.execute(
        sa.text(
            "SELECT a.attname, format_type(a.atttypid, NULL), a.atttypmod,"
            "       COALESCE(a.attnum = ANY(i.indkey), false)"
            "  FROM pg_attribute a"
            "  LEFT JOIN pg_index i ON i.indrelid = a.attrelid AND i.indisprimary"
            " WHERE a.attrelid = to_regclass(:t) AND a.attnum > 0 AND NOT a.attisdropped"
        ),
        {"t": f'"{SCHEMA}".{tabela}'},
    ).all()
    chave = [(nome, tipo) for nome, tipo, _mod, pk in colunas if pk]
    tamanhos = {
        nome: mod - 4 if tipo == "character varying" and mod > 4 else None
        for nome, tipo, mod, _pk in colunas
    }
    return chave, tamanhos


def _onde(chave: list[tuple[str, str]]) -> str:
    return " AND ".join(
        f'"{nome}" = CAST(CAST(:k{i} AS text) AS {tipo})' for i, (nome, tipo) in enumerate(chave)
    )


def _acertar(
    bind, tabela: str, coluna: str, filtro: str, trocar: Callable[[str], str], *, e_json: bool
) -> int:
    chave, tamanhos = _catalogo(bind, tabela)
    if coluna not in tamanhos or not chave:
        print(f"0665: {tabela}.{coluna} não existe; pulada.")
        return 0
    qual = f'"{SCHEMA}".{tabela}'
    chaves = ", ".join(f'CAST("{nome}" AS text)' for nome, _ in chave)
    tipo = "jsonb" if e_json else "text"
    linhas = bind.execute(
        sa.text(
            f'SELECT CAST("{coluna}" AS text), {chaves} FROM {qual}'
            f" WHERE CAST(\"{coluna}\" AS text) LIKE '%@%' AND {filtro}"
        )
    ).all()
    n = 0
    for antigo, *ids in linhas:
        novo = trocar(antigo)
        if novo == antigo:
            continue
        if (limite := tamanhos[coluna]) is not None:
            novo = novo[:limite]
        pk = {f"k{i}": v for i, v in enumerate(ids)}
        mudou = bind.execute(
            sa.text(
                f'UPDATE {qual} SET "{coluna}" = CAST(CAST(:novo AS text) AS {tipo})'
                f' WHERE {_onde(chave)} AND CAST("{coluna}" AS text) = :antigo'
            ),
            {"novo": novo, "antigo": antigo, **pk},
        ).rowcount
        if mudou != 1:
            continue
        bind.execute(
            sa.text(
                f'INSERT INTO "{SCHEMA}".{COPIA} (tabela, coluna, chave, antes, depois)'
                " VALUES (:t, :c, CAST(CAST(:k AS text) AS jsonb), :antes, :depois)"
            ),
            {
                "t": tabela,
                "c": coluna,
                "antes": antigo,
                "depois": novo,
                "k": json.dumps(dict(zip([nome for nome, _ in chave], ids, strict=True))),
            },
        )
        n += 1
    if n:
        print(f"0665: {tabela}.{coluna}: {n} com o nome no lugar do e-mail.")
    return n


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        COPIA,
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("tabela", sa.Text(), nullable=False),
        sa.Column("coluna", sa.Text(), nullable=False),
        sa.Column("chave", JSONB(), nullable=False),
        sa.Column("antes", sa.Text(), nullable=False),
        sa.Column("depois", sa.Text(), nullable=False),
        sa.Column(
            "trocado_em", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        schema=SCHEMA,
        comment="M-958: o valor de antes de cada e-mail trocado pelo nome, para poder desfazer.",
    )
    bind = op.get_bind()
    # Dois cadastros com o mesmo e-mail (só a maiúscula muda): vale o que tem nome.
    nomes: dict[str, str] = {}
    for email, nome in bind.execute(
        sa.text(
            f"SELECT lower(btrim(email)), btrim(COALESCE(name, '')) FROM \"{SCHEMA}\".users"
            " WHERE email LIKE '%@%' ORDER BY created_at, id"
        )
    ):
        if nome or email not in nomes:
            nomes[email] = nome or SEM_NOME

    def coluna_inteira(valor: str) -> str:
        return _trocar(valor, nomes)

    def frase(valor: str) -> str:
        return _trocar_frase(valor, nomes)

    def em_json(chave: str | None) -> Callable[[str], str]:
        def trocar(valor: str) -> str:
            antes = json.loads(valor)
            depois = _trocar_json(antes, nomes, chave)
            return valor if depois == antes else json.dumps(depois, ensure_ascii=False)

        return trocar

    for tabela, colunas in COLUNAS.items():
        for coluna in colunas:
            _acertar(bind, tabela, coluna, "true", coluna_inteira, e_json=False)
    for tabela, (coluna, filtro) in FRASES.items():
        _acertar(bind, tabela, coluna, filtro, frase, e_json=False)
    for tabela, (coluna, chave) in JSONS.items():
        _acertar(bind, tabela, coluna, "true", em_json(chave), e_json=True)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # ver o upgrade
    bind = op.get_bind()
    copias = bind.execute(
        sa.text(
            f"SELECT tabela, coluna, CAST(chave AS text), antes, depois"
            f' FROM "{SCHEMA}".{COPIA} ORDER BY id DESC'
        )
    ).all()
    jsons = {(tabela, coluna) for tabela, (coluna, _chave) in JSONS.items()}
    for tabela, coluna, chave_txt, antes, depois in copias:
        chave, _tamanhos = _catalogo(bind, tabela)
        ids = json.loads(chave_txt)
        tipo = "jsonb" if (tabela, coluna) in jsons else "text"
        bind.execute(
            sa.text(
                f'UPDATE "{SCHEMA}".{tabela} SET "{coluna}" = CAST(CAST(:antes AS text) AS {tipo})'
                f' WHERE {_onde(chave)} AND "{coluna}" = CAST(CAST(:depois AS text) AS {tipo})'
            ),
            {"antes": antes, "depois": depois}
            | {f"k{i}": ids[nome] for i, (nome, _tipo) in enumerate(chave)},
        )
    op.drop_table(COPIA, schema=SCHEMA)
