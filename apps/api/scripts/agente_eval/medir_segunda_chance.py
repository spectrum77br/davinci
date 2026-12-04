"""SÓ LEITURA: o que a 2ª chance do agente fez (`fatos.agente.segunda_chance`, 04/12/2026).

Na sombra (`atendimento_agente_segunda_chance = "sombra"`) a resposta nova NÃO sai: fica gravado
o que sairia, para comparar com o que a equipe mandou no lugar antes de ligar de verdade.

    docker exec -w /app davinci-api-1 python -m scripts.agente_eval.medir_segunda_chance \
        --desde 2026-12-04T15:00:00-03:00 [--textos]

Sem `--textos` saem só as contagens. Com ele, uma linha JSON por resposta que passaria (ou que
saiu): o texto de antes, o novo, a reclamação do verificador e o que a equipe mandou — números
longos e e-mails mascarados.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
from collections import Counter
from datetime import datetime

from sqlalchemy import select, text

from app.db import session_scope
from app.models.atendimento import AtendimentoAvaliacao, AtendimentoJulgamento, AtendimentoRascunho

_NUM = re.compile(r"\d{5,}")
_MAIL = re.compile(r"\S+@\S+")


def _m(valor: object, teto: int = 700) -> str:
    plano = " ".join(str(valor or "").split())
    return _MAIL.sub("[email]", _NUM.sub("[n]", plano))[:teto]


def _resultado(sc: dict) -> str:
    if sc.get("saiu"):
        return "SAIU"
    if sc.get("sairia"):
        return "SAIRIA (sombra)"
    return "ficou: " + str(sc.get("porque"))


async def medir(desde: datetime, textos: bool) -> None:
    async with session_scope() as s:
        await s.execute(text("set local max_parallel_workers_per_gather = 0"))
        motivo = AtendimentoRascunho.fatos["auto_envio"]["motivo"].astext
        todos = (
            await s.execute(
                select(
                    AtendimentoRascunho.id,
                    motivo.label("motivo"),
                    AtendimentoRascunho.fatos["agente"]["segunda_chance"],
                )
                .where(
                    AtendimentoRascunho.created_at >= desde,
                    AtendimentoRascunho.fatos.has_key("agente"),
                )
                .order_by(AtendimentoRascunho.created_at)
            )
        ).all()
        com = [r for r in todos if isinstance(r[2], dict)]
        ids = [r.id for r in com]
        linhas, avals, julgs = [], {}, {}
        if ids:
            linhas = (
                await s.execute(
                    select(
                        AtendimentoRascunho.id,
                        AtendimentoRascunho.created_at,
                        AtendimentoRascunho.categoria,
                        AtendimentoRascunho.status,
                    ).where(AtendimentoRascunho.id.in_(ids))
                )
            ).all()
            avals = {
                r.rascunho_id: (r.acao, r.texto_final)
                for r in (
                    await s.execute(
                        select(
                            AtendimentoAvaliacao.rascunho_id,
                            AtendimentoAvaliacao.acao,
                            AtendimentoAvaliacao.texto_final,
                        ).where(AtendimentoAvaliacao.rascunho_id.in_(ids))
                    )
                ).all()
            }
            julgs = {
                r.rascunho_id: r.julgamento
                for r in (
                    await s.execute(
                        select(
                            AtendimentoJulgamento.rascunho_id, AtendimentoJulgamento.julgamento
                        ).where(AtendimentoJulgamento.rascunho_id.in_(ids))
                    )
                ).all()
            }
        await s.rollback()
    enviados = sum(1 for r in todos if r.motivo == "enviado")
    print(
        f"desde {desde.isoformat()}: rascunhos do agente={len(todos)} "
        f"enviados sozinhos={enviados} ({100 * enviados / max(1, len(todos)):.1f}%) "
        f"com 2ª chance={len(com)}"
    )
    por_id = {r.id: r for r in linhas}
    contagem: Counter = Counter()
    passaram: Counter = Counter()
    for r in com:
        sc = r[2]
        contagem[(sc.get("modo"), _resultado(sc))] += 1
        if sc.get("saiu") or sc.get("sairia"):
            acao, _texto = avals.get(r.id, (None, None))
            linha = por_id.get(r.id)
            passaram[(linha.categoria if linha else None, acao, julgs.get(r.id))] += 1
    for chave, n in sorted(contagem.items(), key=lambda kv: -kv[1]):
        print(f"  {n:4d}  {chave}")
    if passaram:
        print("as que passaram, por assunto / o que a equipe fez / julgamento:")
        for chave, n in sorted(passaram.items(), key=lambda kv: -kv[1]):
            print(f"  {n:4d}  {chave}")
    if not textos:
        return
    for r in com:
        sc = r[2]
        if not (sc.get("saiu") or sc.get("sairia")):
            continue
        linha = por_id.get(r.id)
        acao, texto_final = avals.get(r.id, (None, None))
        antes = sc.get("verificador_antes") or {}
        print(
            json.dumps(
                {
                    "id": str(r.id)[:8],
                    "quando": linha.created_at.isoformat()[:16] if linha else None,
                    "assunto": linha.categoria if linha else None,
                    "resultado": _resultado(sc),
                    "decisao_do_rascunho": r.motivo,
                    "problemas": sc.get("problemas"),
                    "com_ressalva": sc.get("com_ressalva"),
                    "antes": _m(sc.get("texto_antes")),
                    "nova": _m(sc.get("texto_novo")),
                    "reclamacao": [_m(x, 300) for x in (antes.get("motivos") or [])[:3]],
                    "sem_lastro": [_m(x, 200) for x in (antes.get("afirma_sem_lastro") or [])[:3]],
                    "equipe_fez": acao,
                    "equipe_mandou": _m(texto_final),
                    "julgamento": julgs.get(r.id),
                },
                ensure_ascii=False,
            )
        )


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--desde", required=True, help="ISO com fuso, ex.: 2026-12-04T15:00:00-03:00")
    p.add_argument("--textos", action="store_true", help="imprime os textos (mascarados)")
    a = p.parse_args()
    desde = datetime.fromisoformat(a.desde)
    if desde.tzinfo is None:
        raise SystemExit("--desde precisa do fuso (ex.: -03:00)")
    asyncio.run(medir(desde, a.textos))


if __name__ == "__main__":
    main()
