# ruff: noqa: S608 — SQL só com o nome fixo do schema (sem entrada de fora)
"""A carga da M-859 (E, Harry 13/12/2026, Prévia 152) — roda UMA vez, dentro da migration 0641.

O dono (13/12): "Deixar ticado as pastas, problemas, envios, devolução e informativo." A carga
marca `mail_folders.na_caixa` (a pasta aparece debaixo da conta na Caixa):
- na caixa "Principal — Tuta": as pastas ATIVAS de nome EXATO `*problemas`, `devoluçoes`, `envio`
  e `informativo` (hoje 5.665, 334, 2.796 e 539 e-mails);
- nas OUTRAS caixas: as ativas com os nomes que os grupos fixos de antes procuravam (problemas,
  devoluçoes, devolucoes, devoluções, envio, informativo — sem acento e sem diferenciar
  maiúsculas, a régua de `barra_lojas.normalizar`), para nada sumir.
A netshoes NÃO (sai do Problemas); as outras pastas e as novas nascem desmarcadas.

Liberada pelo "publique" do Eduardo (13/12 21:40) nas condições da noite (sessoes_1412.md):
(a) rodar de novo não muda nada (só marca quem está desmarcada);
(b) o valor de antes de cada pasta marcada vai para `mail_folders_na_caixa_bkp_1412` (desfazer =
    `UPDATE mail_folders SET na_caixa = b.na_caixa_antes FROM a bkp`);
(c) o log mostra quantas marcadas antes e depois, e quais;
(d) nada é apagado.

Funções síncronas (a migration roda com `op.get_bind()`); o teste chama com `conn.run_sync`.
"""

from __future__ import annotations

import unicodedata
from typing import Any

import sqlalchemy as sa

# A caixa principal (o label, comparado sem maiúsculas e com hífen ou travessão).
PRINCIPAL = "principal - tuta"
# Na Principal: o nome EXATO (como o Tuta escreve; o asterisco faz parte).
NOMES_DA_PRINCIPAL = ("*problemas", "devoluçoes", "envio", "informativo")
# Nas outras caixas: os nomes que os grupos fixos procuravam (sem acento, minúsculos).
NOMES_NAS_OUTRAS = ("problemas", "devolucoes", "envio", "informativo")


def _normalizar(texto: str | None) -> str:
    """Sem acento, minúsculo, os espaços juntados (a mesma de `barra_lojas.normalizar`)."""
    sem = "".join(
        c for c in unicodedata.normalize("NFKD", texto or "") if not unicodedata.combining(c)
    )
    return " ".join(sem.split()).casefold()


def e_principal(label: str | None) -> bool:
    """A caixa "Principal — Tuta" (travessão, meia-risca ou hífen; sem maiúsculas). PURA."""
    t = (label or "").replace("—", "-").replace("–", "-")
    return " ".join(t.replace("-", " - ").split()).casefold() == PRINCIPAL


def deve_marcar(label: str | None, nome: str | None) -> bool:
    """A pasta (ativa) desta caixa entra na carga? PURA."""
    if e_principal(label):
        exato = unicodedata.normalize("NFC", nome or "")
        return exato in {unicodedata.normalize("NFC", n) for n in NOMES_DA_PRINCIPAL}
    return _normalizar(nome) in NOMES_NAS_OUTRAS


def executar(conn: sa.Connection, schema: str) -> dict[str, Any]:
    """Marca as pastas da carga; devolve o antes/depois e quais (caixa, nome)."""
    s = schema
    conn.execute(
        sa.text(
            f'CREATE TABLE IF NOT EXISTS "{s}".mail_folders_na_caixa_bkp_1412 ('
            " folder_id uuid PRIMARY KEY,"
            " na_caixa_antes boolean NOT NULL,"
            " marcado_em timestamptz NOT NULL DEFAULT now())"
        )
    )
    linhas = conn.execute(
        sa.text(
            f"SELECT f.id, f.nome, f.na_caixa, f.sumiu_em IS NULL AS ativa, mb.label"
            f' FROM "{s}".mail_folders f JOIN "{s}".mail_mailboxes mb ON mb.id = f.mailbox_id'
            " ORDER BY mb.label, f.nome, f.id"
        )
    ).all()
    antes = sum(1 for _i, _n, marcada, _a, _l in linhas if marcada)
    alvo = [
        (fid, label, nome)
        for fid, nome, marcada, ativa, label in linhas
        if ativa and not marcada and deve_marcar(label, nome)
    ]
    if alvo:
        ids = [str(fid) for fid, _l, _n in alvo]
        conn.execute(
            sa.text(
                f'INSERT INTO "{s}".mail_folders_na_caixa_bkp_1412 (folder_id, na_caixa_antes)'
                " SELECT unnest(CAST(CAST(:ids AS text[]) AS uuid[])), false"
                " ON CONFLICT (folder_id) DO NOTHING"
            ),
            {"ids": ids},
        )
        conn.execute(
            sa.text(
                f'UPDATE "{s}".mail_folders SET na_caixa = true'
                " WHERE id = ANY(CAST(CAST(:ids AS text[]) AS uuid[])) AND na_caixa IS false"
            ),
            {"ids": ids},
        )
    depois = conn.execute(
        sa.text(f'SELECT count(*) FROM "{s}".mail_folders WHERE na_caixa')
    ).scalar_one()
    return {
        "antes": antes,
        "depois": int(depois),
        "marcadas": [(label, nome) for _f, label, nome in alvo],
    }


def imprimir(resultado: dict[str, Any]) -> None:
    print(  # noqa: T201 — o log da migration
        f"[0641] pastas na Caixa: {resultado['antes']} -> {resultado['depois']}"
        f" ({len(resultado['marcadas'])} marcada(s) agora)"
    )
    for label, nome in resultado["marcadas"]:
        print(f"[0641]   marcada: {label} › {nome}")  # noqa: T201
