#!/usr/bin/env python3
"""Ficha anti-loop de um chamado: diz se o gerente pode insistir, tem que mudar ou parar.

Só lê. Entra o JSON do caso (o que `davinci_chamados.py caso --id …` ou
`pendentes` imprime: lista de casos ou um caso só, com `mensagens`), sai a ficha:

    python3 ferramentas/davinci_chamados.py caso --id <chamado_id> > tmp/caso.json
    python3 ferramentas/ficha_caso.py tmp/caso.json            # texto
    python3 ferramentas/ficha_caso.py tmp/caso.json --json     # para programa
    python3 ferramentas/ficha_caso.py tmp/caso.json --texto "rascunho da réplica"

Com `--texto` confere também se o rascunho é igual a algo que já mandamos.

Veredito (o mais forte ganha):
  PARE    a plataforma deu decisão final, bloqueou o canal ou reclamou de insistência,
          ou estouramos o limite de tentativas: não escrever de novo; fechar o caso
          como perdido/encerrado ou passar para uma pessoa com o resumo.
  ESPERE  há prazo prometido pela plataforma ainda correndo: não cobrar antes dele.
  MUDE    já pedimos a mesma coisa e a resposta veio igual: só segue com argumento
          novo, prova nova ou canal novo (nunca o mesmo texto).
  LIVRE   pode agir, com texto novo.

Sem biblioteca de fora. Limites no topo do arquivo (ver ANTI-LOOP.md).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from datetime import datetime, timedelta, timezone

# Limites (ANTI-LOOP.md, seção "Números")
MAX_MESMO_PEDIDO = 2  # vezes que o MESMO pedido pode ir à plataforma
MAX_SEM_NOVIDADE = 3  # nossas mensagens seguidas sem fato novo da plataforma
MAX_DEPOIS_DA_FINAL = 1  # contestações depois de uma decisão final (o recurso formal)
MAX_PROTOCOLOS = 2  # protocolos/tickets diferentes para o mesmo problema
MAX_ANALISES_IGUAIS = 3  # análises seguidas com a mesma classe (rodada girando em falso)
ANALISES_EM_FALSO = (15, 3)  # ≥ 15 análises e ≥ 3× as nossas mensagens: reanalisa sem agir
IGUAL = 0.6  # semelhança (0–1) a partir da qual dois textos são "o mesmo"

FINAL = re.compile(
    r"decis[aã]o (foi )?mantida|mantivemos a decis|revis[aã]o (j[aá] )?(foi )?conclu[ií]da|"
    r"n[aã]o (consigo|[eé] poss[ií]vel|ser[aá] poss[ií]vel|podemos) (abrir|reabrir|reanalisar|revisar)|"
    r"decis[aã]o (e|é) (final|definitiva)|decis[aã]o final|n[aã]o cabe (mais )?(recurso|revis)|"
    r"caso (foi )?(encerrado|finalizado) (e|,)? ?n[aã]o|j[aá] foi analisad[oa] (e|,) ?(a decis|n[aã]o)",
    re.I,
)
# "não há decisão final", "aguardando a decisão final", "até a decisão final": a
# plataforma está dizendo que a decisão AINDA NÃO saiu. Não conta como final
# (achado do gerente na 1ª leitura, 14/12/2026: 309043 e 311007).
AINDA_NAO = re.compile(
    r"(n[aã]o (h[aá]|existe|temos|tem|consta|saiu)|sem|ainda n[aã]o|aguard\w+|at[eé]|antes d[ae]|"
    r"prazo (para|de)|enquanto n[aã]o|assim que)( [\w]+){0,3} ?$"
    # "ainda não consigo abrir um recurso", "no momento não é possível reabrir":
    # é um "por enquanto", não um "nunca" (311007, 10/12/2026).
    r"|\b(ainda|no momento|por enquanto|por ora|neste momento),? ?$",
    re.I,
)


def _decisao_final(texto: str) -> bool:
    """A mensagem traz uma decisão final de verdade (e não a falta dela)?"""
    for m in FINAL.finditer(texto or ""):
        if not AINDA_NAO.search(texto[max(0, m.start() - 40) : m.start()]):
            return True
    return False


CANAL_BLOQUEADO = re.compile(
    r"abriu v[aá]rios casos|desativamos temporariamente|j[aá] tem perguntas ativas|"
    r"lembretes (est[aã]o )?muito frequentes|muitas solicita[cç][oõ]es|aguarde o retorno do (caso|ticket) (j[aá] )?aberto",
    re.I,
)
PRAZO = re.compile(
    r"(?:em|dentro de|prazo de|no prazo de)?\s*at[eé]\s*(\d{1,3})\s*(dias?\s*[uú]teis|dias?|horas?|h\b)|"
    r"(?:prazo de|em|dentro de)\s*(\d{1,3})\s*(dias?\s*[uú]teis|dias?|horas?|h\b)",
    re.I,
)
PROTOCOLO = re.compile(
    r"(?:protocolo|ticket|caso|consulta|solicita[cç][aã]o)\s*(?:n[ºo°.]*|#|de n[uú]mero)?\s*:?\s*([A-Z]{0,4}\d{7,})",
    re.I,
)
CLASSE = re.compile(r"\[([a-z0-9_]+)\]")
NOSSAS = {"replica", "replica_auto", "abertura", "resposta"}


def _quando(v: str | None) -> datetime | None:
    if not v:
        return None
    # o Python 3.9 do Mac só aceita fração de 3 ou 6 casas: a fração sai
    try:
        d = datetime.fromisoformat(re.sub(r"\.\d+", "", str(v).replace("Z", "+00:00")))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _limpo(t: str) -> list[str]:
    t = unicodedata.normalize("NFKD", t or "")
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    t = re.sub(r"https?://\S+", " ", t)
    t = re.sub(r"[^a-z ]+", " ", t)  # números (pedido, valor, data) não contam: muda o caso, não o pedido
    return [p for p in t.split() if len(p) > 2]


def _trios(t: str) -> set[tuple[str, ...]]:
    p = _limpo(t)
    if len(p) < 3:
        return {tuple(p)} if p else set()
    return {tuple(p[i : i + 3]) for i in range(len(p) - 2)}


def parecido(a: str, b: str) -> float:
    """0–1. Conta quanto do texto menor está dentro do maior (réplica que só
    acrescenta uma frase a um texto já mandado continua sendo o mesmo pedido)."""
    ta, tb = _trios(a), _trios(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / min(len(ta), len(tb))


def _grupos(msgs: list[dict]) -> list[list[dict]]:
    grupos: list[list[dict]] = []
    for m in msgs:
        for g in grupos:
            if parecido(g[0]["texto"], m["texto"]) >= IGUAL:
                g.append(m)
                break
        else:
            grupos.append([m])
    return sorted(grupos, key=len, reverse=True)


def _prazo_ate(m: dict) -> datetime | None:
    achado = PRAZO.search(m["texto"] or "")
    quando = m.get("_em")
    if not achado or quando is None:
        return None
    n = int(achado.group(1) or achado.group(3))
    un = (achado.group(2) or achado.group(4) or "").lower()
    if un.startswith("h"):
        return quando + timedelta(hours=n)
    if "teis" in un:  # dias úteis: pula sábado e domingo
        d, falta = quando, n
        while falta:
            d += timedelta(days=1)
            if d.weekday() < 5:
                falta -= 1
        return d
    return quando + timedelta(days=n)


def ficha(caso: dict, rascunho: str | None = None, agora: datetime | None = None) -> dict:
    agora = agora or datetime.now(timezone.utc)
    msgs = []
    for m in caso.get("mensagens") or []:
        m = dict(m, texto=m.get("texto") or "", _em=_quando(m.get("created_at")))
        msgs.append(m)
    msgs.sort(key=lambda m: m["_em"] or agora)

    enviadas = [m for m in msgs if m.get("direcao") == "enviada" and m.get("tipo") in NOSSAS]
    foram = [m for m in enviadas if m.get("status") != "falhou"]
    falharam = [m for m in enviadas if m.get("status") == "falhou"]
    recebidas = [m for m in msgs if m.get("direcao") == "recebida" and _limpo(m["texto"])]
    # Só as análises do gerente contam como rodada dele. As da IA antiga chegam marcadas com `vale_como`
    # (`ler_casos.marcar_antigas`): as voltas dela não fazem o caso começar em MUDE na troca de guarda.
    todas_analises = [m for m in msgs if m.get("tipo") == "analise"]
    analises = [m for m in todas_analises if not m.get("vale_como")]
    instrucoes = [m for m in msgs if m.get("tipo") == "instrucao"]

    g_nossas = _grupos(foram)
    g_delas = _grupos(recebidas)
    mesmo_pedido = len(g_nossas[0]) if g_nossas else 0
    mesma_resposta = len(g_delas[0]) if g_delas else 0

    # nossas mensagens desde a última resposta DIFERENTE da plataforma (fato novo)
    sem_novidade = 0
    ultima_nova = None
    vistos: list[str] = []
    for m in msgs:
        if m in recebidas:
            if not any(parecido(v, m["texto"]) >= IGUAL for v in vistos):
                ultima_nova, sem_novidade = m, 0
            vistos.append(m["texto"])
        elif m in foram:
            sem_novidade += 1

    finais = [m for m in recebidas if _decisao_final(m["texto"])]
    bloqueios = [m for m in recebidas if CANAL_BLOQUEADO.search(m["texto"])]
    depois_da_final = (
        sum(1 for m in foram if m["_em"] and finais[0]["_em"] and m["_em"] > finais[0]["_em"])
        if finais
        else 0
    )
    protocolos = sorted({p.upper() for m in msgs for p in PROTOCOLO.findall(m["texto"])})

    prazo = None
    for m in reversed(recebidas[-6:]):
        ate = _prazo_ate(m)
        if ate:
            prazo = {"ate": ate, "dito_em": m["_em"]}
            break
    prazo_correndo = bool(prazo and prazo["ate"] > agora)

    classes = [c.group(1) for m in analises if (c := CLASSE.search(m["texto"]))]
    iguais_no_fim = 0
    for c in reversed(classes):
        if classes and c == classes[-1]:
            iguais_no_fim += 1
        else:
            break
    perfil_em_uso = sum(1 for c in classes if "perfil_em_uso" in c)

    rascunho_igual = None
    if rascunho:
        melhor = max(foram, key=lambda m: parecido(m["texto"], rascunho), default=None)
        if melhor is not None and parecido(melhor["texto"], rascunho) >= IGUAL:
            rascunho_igual = {
                "parecido": round(parecido(melhor["texto"], rascunho), 2),
                "com_a_de": melhor["_em"].strftime("%d/%m") if melhor["_em"] else "?",
            }

    motivos: list[str] = []
    veredito = "LIVRE"
    if mesmo_pedido > MAX_MESMO_PEDIDO and mesma_resposta >= 2:
        veredito = "MUDE"
        motivos.append(
            f"o mesmo pedido já foi {mesmo_pedido}× e a plataforma respondeu igual {mesma_resposta}×"
        )
    elif mesmo_pedido > MAX_MESMO_PEDIDO:
        veredito = "MUDE"
        motivos.append(f"o mesmo pedido já foi {mesmo_pedido}× (limite {MAX_MESMO_PEDIDO})")
    if sem_novidade >= MAX_SEM_NOVIDADE:
        veredito = "MUDE"
        motivos.append(f"{sem_novidade} mensagens nossas seguidas sem fato novo da plataforma")
    if iguais_no_fim >= MAX_ANALISES_IGUAIS:
        veredito = "MUDE"
        motivos.append(f"{iguais_no_fim} rodadas seguidas na mesma situação ({classes[-1]})")
    if len(analises) >= ANALISES_EM_FALSO[0] and len(analises) >= ANALISES_EM_FALSO[1] * max(1, len(foram)):
        veredito = "MUDE"
        motivos.append(
            f"{len(analises)} análises para {len(foram)} mensagens nossas: a rodada gira em falso "
            "(marcar retorno com data em vez de reanalisar)"
        )
    if rascunho_igual:
        veredito = "MUDE"
        motivos.append(
            f"o rascunho é {int(rascunho_igual['parecido'] * 100)}% igual à mensagem de "
            f"{rascunho_igual['com_a_de']}: reescreva com argumento novo"
        )
    if prazo_correndo:
        veredito = "ESPERE"
        motivos.append(f"a plataforma deu prazo até {prazo['ate'].strftime('%d/%m %H:%M')} (UTC): não cobrar antes")
    if len(protocolos) > MAX_PROTOCOLOS:
        motivos.append(
            f"{len(protocolos)} protocolos para o mesmo problema: não abrir outro; citar o primeiro ({protocolos[0]})"
        )
        if veredito == "LIVRE":
            veredito = "MUDE"
    if finais and depois_da_final >= MAX_DEPOIS_DA_FINAL:
        veredito = "PARE"
        motivos.append(
            f"decisão final em {finais[0]['_em'].strftime('%d/%m') if finais[0]['_em'] else '?'} "
            f"e já contestamos {depois_da_final}× depois dela: esperar a resposta do recurso; "
            "se vier negativa, fechar como perdido"
        )
    elif finais:
        motivos.append(
            f"há decisão final ({finais[0]['_em'].strftime('%d/%m') if finais[0]['_em'] else '?'}): "
            "resta UMA contestação, pelo recurso formal e com prova nova"
        )
    if bloqueios:
        veredito = "PARE"
        motivos.append("a plataforma bloqueou o canal ou reclamou de insistência: parar neste canal")

    criado = _quando(caso.get("created_at"))
    return {
        "chamado_id": caso.get("chamado_id"),
        "pedido_bling": caso.get("pedido_bling"),
        "plataforma": caso.get("plataforma"),
        "veredito": veredito,
        "motivos": motivos,
        "dias_aberto": (agora - criado).days if criado else None,
        "nossas_mensagens": len(foram),
        "nossas_que_falharam": len(falharam),
        "respostas_da_plataforma": len(recebidas),
        "analises": len(analises),
        "analises_da_ia_antiga": len(todas_analises) - len(analises),
        "instrucoes_de_pessoa": len(instrucoes),
        "mesmo_pedido_vezes": mesmo_pedido,
        "mesma_resposta_vezes": mesma_resposta,
        "sem_novidade": sem_novidade,
        "ultima_novidade_em": ultima_nova["_em"].isoformat() if ultima_nova and ultima_nova["_em"] else None,
        "decisao_final": bool(finais),
        "contestacoes_depois_da_final": depois_da_final,
        "canal_bloqueado": bool(bloqueios),
        "protocolos": protocolos,
        "prazo_ate": prazo["ate"].isoformat() if prazo else None,
        "prazo_correndo": prazo_correndo,
        "analises_iguais_no_fim": iguais_no_fim,
        "perfil_em_uso_vezes": perfil_em_uso,
        "rascunho_igual": rascunho_igual,
    }


def _texto(f: dict) -> str:
    linhas = [
        f"CHAMADO {f['pedido_bling'] or f['chamado_id']} ({f['plataforma']}): {f['veredito']}",
        *[f"  - {m}" for m in f["motivos"]],
        f"  aberto há {f['dias_aberto']} dias · nossas {f['nossas_mensagens']}"
        f" (+{f['nossas_que_falharam']} que não saíram) · da plataforma {f['respostas_da_plataforma']}"
        f" · análises {f['analises']}"
        + (f" (+{f['analises_da_ia_antiga']} da IA antiga, fora da conta)" if f.get("analises_da_ia_antiga") else "")
        + f" · pedidos de pessoa {f['instrucoes_de_pessoa']}",
        f"  mesmo pedido {f['mesmo_pedido_vezes']}× · mesma resposta {f['mesma_resposta_vezes']}×"
        f" · sem novidade há {f['sem_novidade']} mensagens nossas",
    ]
    if f["protocolos"]:
        linhas.append(f"  protocolos: {', '.join(f['protocolos'][:6])}")
    if f["perfil_em_uso_vezes"]:
        linhas.append(f"  'perfil em uso' {f['perfil_em_uso_vezes']}× (≥ 2 rodadas seguidas = perfil preso: avisar pessoa)")
    return "\n".join(linhas)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("arquivo", nargs="?", help="JSON do caso (sem arquivo: entrada padrão)")
    p.add_argument("--texto", help="rascunho da réplica, para conferir se repete")
    p.add_argument("--json", action="store_true")
    a = p.parse_args()
    bruto = open(a.arquivo).read() if a.arquivo else sys.stdin.read()  # noqa: SIM115
    try:
        dados = json.loads(bruto)
    except ValueError as e:
        sys.exit(f"JSON inválido: {e}")
    if isinstance(dados, dict):
        dados = dados.get("chamados") or [dados]
    fichas = [ficha(c, a.texto) for c in dados]
    if a.json:
        print(json.dumps(fichas, ensure_ascii=False, indent=1))
    else:
        print("\n\n".join(_texto(f) for f in fichas))


if __name__ == "__main__":
    main()
