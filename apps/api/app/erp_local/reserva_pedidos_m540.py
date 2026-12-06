"""M-540 + M-544 (06/12/2026) — Estoque (ERP) › Reservado: a CORREÇÃO ÚNICA do Reservado pelos
pedidos do DaVinci (simula, grava, desfaz). O núcleo e o motor estão em reserva_pedidos.py; o
desenho em relatorios/mudancas_06dez/m540/desenho_m540.md (seções 5 e 5.5).

PEDIDO DO DONO (M-540, respostas da M-538): "A reserva de estoque é feita no momento que o pedido
chega ao DaVinci, no caso, status em aberto." Correção única: "Recalcular e SUBSTITUIR o Reservado
de todos os Simples (não somar sobre o número parado nem sobre o que a M-531 gravou), gravando a
reserva de cada pedido." M-544: a reserva segue as caixinhas Lançar reserva e Retornar reserva do
quadro de transições (M-543), pela cópia gravada com cada troca (a partir do marco da carga da
M-543; antes dele, a regra derivada do que a troca guardou).

O QUE FAZ:
  * SIMULAR (o padrão): o banco do ERP é aberto SÓ PARA LEITURA (mode=ro e query_only) e o DaVinci
    numa transação READ ONLY (a mesma conexão do motor, bling_mirror.OwnReader). Para cada pedido
    com histórico M-173 ou em Em aberto, Em digitação ou Verificar Cancelamento, refaz o histórico
    inteiro dele (reserva_pedidos.replay_pedido, a mesma função do motor) e, se a reserva fica viva,
    abre os itens de agora em peças (kit Composto pela Estrutura de agora). O Reservado de cada
    Simples passa a ser a soma das peças vivas. Imprime o relatório (itens 1 a 16 da seção 5.2):
    soma antes e depois, produtos que mudam, as 20 maiores diferenças, pedidos por situação e por
    partida, códigos não encontrados, itens ignorados, Disponível negativo, reserva viva fora de Em
    aberto/Em digitação/Verificar Cancelamento e dos destinos com Lançar reserva, trocas da regra
    d, pedidos parados há mais de 30 dias, os movimentos que a gravação fará, a consulta dos
    vendedores (Estoque › Produtos), os AVISOS, as caixinhas usadas e a comparação com a regra
    antiga. Nada é gravado.
  * --gravar: PARA antes de abrir o banco para escrita (nem lê o DaVinci) se o ERP ainda não foi
    refeito com a M-540 (sem as tabelas dela ou sem a linha da chave, que nascem quando o erp e o
    erp_worker refeitos pelo erp_up.sh abrem o banco; --pausar, --retomar e --refazer-agora param
    do mesmo jeito, para não criá-las). Toma a trava da rodada da reserva (esperando até 2 min;
    o motor não roda no meio),
    lê o DaVinci de novo e recalcula; PARA, sem gravar nada, se a chave não está desligada, se há
    gravação pela metade ou gravada, se há loja trocada para o ERP, se a ponte do Estoque com o
    Bling está ligada, se o quadro não tem as colunas da M-543 (0585), se nenhuma linha tem Lançar
    reserva (a carga da M-543 não foi gravada) ou sem o marco da carga da M-543 (a coluna
    gravado_em da cópia pedido_transicoes_backup_m543_20261206, ou --carga-m543-em). Depois grava:
    A) o livro (uma linha por pedido vivo, com as peças de cada item) e a cópia para o desfazer;
    B) em lotes de 25 códigos, "M-540: tira o Reservado parado (era X)" e uma linha "Reserva pedido
    N" por pedido e peça (o Histórico do produto mostra cada pedido); C) liga a chave e confere que
    o Reservado de cada Simples = a soma das peças vivas; e roda NA HORA uma rodada do motor (as
    trocas gravadas depois da leitura). Daí em diante, a thread do erp_worker segue sozinha.
  * --desfazer (simula) / --desfazer --gravar: desliga a chave e, em lotes, cada código com
    movimento da gravação volta a "Reservado atual − o que a gravação lançou" (o que outros gravaram
    no meio fica; o que ficaria negativo vai a 0 e é listado); o livro fica 'desfeita'.
  * --pausar (só de ligada), --retomar (só de pausada, com a gravação gravada), --refazer-agora (os
    pedidos segurados tentam de novo na próxima rodada).

AVISOS (vão no relatório): depois de gravar, o DESFAZER DA M-531 FICA BLOQUEADO (deixa de valer:
devolveria a reserva ao código do kit e contaria em dobro com as peças; kits_composto_m531 recusa
enquanto a M-540 não for desfeita), e o --gravar da M-531 também (tiraria do código a reserva dos
pedidos e a poria nas peças por fora do livro); o desfazer da M-534 fica bloqueado enquanto
dg117.ci, dg108.ci ou os códigos criados por ela tiverem reserva de pedido aberto
(c17_dividido_m534 diz por quê); estornos de devolução de código z reservado esperam a reserva
sair.

Nada é escrito no Bling nem no DaVinci: o DaVinci só é lido (READ ONLY).

Uso, no servidor (em /opt/davinci), depois do ERP refeito com a M-540 (/root/deploys/erp_up.sh).
Nunca com --build: roda a imagem que o erp_up.sh fez.
  SIMULA no contêiner que está rodando (o JSON fica no /tmp do contêiner):
    docker exec -w /app davinci-erp_worker-1 uv run --no-sync python -m \\
        app.erp_local.reserva_pedidos_m540 --database /var/lib/davinci-erp/erp.sqlite3 \\
        --saida /tmp/simulacao-m540.json </dev/null
  SIMULA ou GRAVA num contêiner avulso (o --gravar e o --desfazer --gravar, sempre assim: o docker
  exec morre se outra publicação refizer o contêiner):
    docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile erp run --rm \\
        --no-deps -T erp_worker uv run --no-sync python -m app.erp_local.reserva_pedidos_m540 \\
        --database /var/lib/davinci-erp/erp.sqlite3 [--gravar] </dev/null
  --gravar                 grava: livro + zera o parado + 1 linha por pedido×peça + liga a chave +
                           rodada na hora
  --desfazer               mostra o que voltaria; com --gravar, tira o que a M-540 lançou e desliga
  --pausar                 só de 'ligada' → 'pausada' (o motor para; o Reservado fica)
  --retomar                só de 'pausada' e com a gravação 'gravada' → 'ligada'
  --refazer-agora          os pedidos segurados tentam de novo na próxima rodada
  --carga-m543-em ISO      marco da carga da M-543, se a cópia da carga não o tiver
  --quem NOME              quem aparece na Movimentação (padrão "M-540 (equipe)")
  --saida ARQ              relatório JSON (no --gravar, o padrão é a pasta do banco:
                           reserva-m540-{gravacao}.json)
  --davinci-json ARQ       a leitura do DaVinci de um arquivo (só simula; testes)
"""

# ruff: noqa: T201 — a saída é o terminal.

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from app.erp_local import reserva_pedidos as rp
from app.erp_local.core import ERPError, LocalERP, available_total, text

ATOR = "M-540 (equipe)"
LOTE = 25
LEITURA_SEGUNDOS = 60.0
PARADOS_DIAS = 30
EXEMPLOS_CONSULTA = 5
NA_TELA = 20  # linhas de cada lista no terminal (a lista inteira vai no JSON, quando há um)
APLICACAO = "erp-reserva-m540"
AVISO_M531 = (
    "depois de gravar, o desfazer da M-531 fica bloqueado (deixa de valer: devolveria a reserva ao "
    "código do kit e contaria em dobro com as peças), e uma rodada nova da M-531 (--gravar) também "
    "(tiraria do código a reserva dos pedidos e a poria nas peças por fora do livro); para "
    "usá-los, desfaça a M-540 antes"
)
AVISO_DEVOLUCAO = "estornos de devolução de código z reservado esperam a reserva sair"
RESULTADO_PT = {
    "quantidade": "quantidade zero, negativa ou ilegível",
    "servico": "serviço",
    "estrutura": "kit com a Estrutura com erro",
    "conferencia": "peça em conferência",
    "sem_codigo": "sem código",
}
FONTE_PT = {
    "copia": "cópia",
    "derivada": "derivada",
    "quadro": "quadro atual",
    "caminho": "caminho único",
    "sem_caminho": "sem caminho único",
    "autolaco": "autolaço",
    "sem_de": "sem situação de antes",
    "novo": "pedido novo",
}
EFEITO_PT = {"nasce": "nasce", "sai": "sai", "nada": "continua"}


class M540Error(RuntimeError):
    """Uma conferência do roteiro que para tudo (nada foi gravado)."""

    @property
    def message(self) -> str:
        return str(self)


# --------------------------------------------------------------- pequenos


def _parei(mensagem) -> str:
    """As recusas do núcleo já começam com "Parei:"; as outras ganham."""
    mensagem = str(mensagem)
    return mensagem if mensagem.startswith("Parei") else f"Parei: {mensagem}"


def n(valor) -> str:
    return rp._qtd(valor) if valor is not None else "—"


def _q(quantos, um, varios) -> str:
    """'1 pedido', '3 pedidos' (quantos pode vir como texto: "1")."""
    return f"{quantos} {um if str(quantos) == '1' else varios}"


def _sinal(valor) -> str:
    d = Decimal(valor)
    return ("+" if d > 0 else "") + rp._qtd(d)


def _json(valor):
    if isinstance(valor, Decimal):
        return rp._qtd(valor)
    if isinstance(valor, (set, frozenset)):
        return sorted(valor, key=str)
    if hasattr(valor, "json"):
        return valor.json()
    raise TypeError(f"{type(valor).__name__} não vai para o JSON")


def _dumps(valor) -> str:
    return json.dumps(valor, ensure_ascii=False, indent=1, default=_json)


def _nome(sit, nomes) -> str:
    return f"{rp.nome_da_situacao(sit, nomes)} ({sit})" if sit else "sem situação"


# --------------------------------------------------------------- a leitura


def abrir_leitura(path) -> sqlite3.Connection:
    """O banco do ERP só para leitura: mode=ro (o arquivo é aberto sem escrita) e query_only."""
    from app.erp_local import release

    db = release.connect(path)
    db.execute("PRAGMA query_only=ON")
    if db.execute("PRAGMA query_only").fetchone()[0] != 1:
        db.close()
        raise M540Error("Não consegui abrir o banco só para leitura.")
    if not {"erp_local_meta", "products", "balances", "movements"} <= rp._tabelas(db):
        db.close()
        raise M540Error("Este arquivo não é o banco do ERP.")
    return db


def tem_m540(db) -> bool:
    """O ERP já foi refeito com a M-540 (as tabelas da reserva pelos pedidos existem)."""
    return {
        "reserva_pedidos_meta",
        "reserva_pedidos",
        "reserva_pedidos_pecas",
        "reserva_pedidos_copia_m540",
    } <= rp._tabelas(db)


SEM_M540 = "o ERP ainda não tem as tabelas da M-540: publique o ERP (erp_up.sh) antes do --gravar"
SEM_M540_OPERACAO = "o ERP ainda não tem as tabelas da M-540: publique o ERP (erp_up.sh) antes"


def _pronta_so_lendo(path) -> bool:
    """m540_pronta com o banco aberto só para leitura (não cria nada)."""
    db = abrir_leitura(path)
    try:
        return m540_pronta(db)
    finally:
        db.close()


def m540_pronta(db) -> bool:
    """As tabelas da M-540 e a linha da chave (reserva_pedidos_meta id=1). Nascem juntas no SCHEMA,
    quando qualquer código com a M-540 abre o banco para escrita (o erp e o erp_worker refeitos
    pelo erp_up.sh). Por isso nenhum comando deste roteiro abre o LocalERP sem antes conferir isto
    só para leitura: senão ele mesmo criaria as tabelas e abriria a trava do --gravar com o
    erp_worker antigo (sem o motor)."""
    return (
        tem_m540(db)
        and db.execute("SELECT 1 FROM reserva_pedidos_meta WHERE id=1").fetchone() is not None
    )


def _carga_da_leitura(leitura) -> dict:
    """Sem o catálogo (leitura de arquivo sem "carga_m543"): as colunas pela própria leitura."""
    quadro = (leitura or {}).get("quadro") or []
    colunas = bool(quadro) and all(
        isinstance(x, dict) and {"retornar", "lancar"} <= set(x) for x in quadro
    )
    return {
        "colunas": colunas,
        "copia": False,
        "marco": None,
        "linhas": 0,
        "sem_marco": 0,
        "desfeita": False,
    }


def _conferir_leitura(leitura) -> dict:
    if isinstance(leitura, str):
        leitura = json.loads(leitura)
    if not isinstance(leitura, dict) or not all(
        isinstance(leitura.get(k), list) for k in ("historico", "quadro", "pedidos")
    ):
        raise M540Error("A leitura do DaVinci veio incompleta: nada foi gravado. Rode de novo.")
    return leitura


def ler_davinci(args, reader, schema) -> tuple[dict, dict | None, str]:
    """(carga da M-543, leitura de sql_correcao ou None sem as colunas da 0585, de onde veio)."""
    if args.davinci_json:
        dados = json.loads(Path(args.davinci_json).read_text(encoding="utf-8"))
        leitura = dados.get("leitura") if "leitura" in dados else dados
        leitura = {k: v for k, v in leitura.items() if k != "carga_m543"}
        carga = dados.get("carga_m543") or _carga_da_leitura(leitura)
        return carga, _conferir_leitura(leitura), f"arquivo {args.davinci_json}"
    fonte = "DaVinci (banco, só leitura)"
    try:
        carga = rp.ler_carga_m543(reader, schema)
        if not carga["colunas"]:
            return carga, None, fonte
        leitura = reader(rp.sql_correcao(schema))
    except ERPError as erro:
        motivo = erro.message.rstrip(".")  # com o tipo do erro (bling_mirror.OwnReader)
        raise M540Error(
            f"O DaVinci não respondeu ({motivo}): nada foi gravado. Rode de novo."
        ) from None
    return carga, _conferir_leitura(leitura), fonte


def marco_da_carga(carga, informado) -> tuple[str | None, str | None, list[str]]:
    """O marco da carga da M-543 (D30): o da cópia da carga (gravado_em) vale; sem ele, o
    --carga-m543-em. Devolve (marco ISO ou None, de onde veio, avisos)."""
    avisos = []
    escrito = None
    if informado:
        escrito = rp._instante(informado)
        if escrito is None:
            raise M540Error(f"--carga-m543-em inválido ({informado}): use AAAA-MM-DDTHH:MM:SSZ.")
    registro = rp._instante(carga.get("marco"))
    if carga.get("desfeita"):
        avisos.append(
            "a carga da M-543 foi desfeita (as caixinhas voltaram ao de antes da carga): confira "
            "o quadro antes de gravar"
        )
    if registro is not None:
        if escrito is not None and escrito != registro:
            avisos.append(
                f"--carga-m543-em {escrito.isoformat()} ignorado: vale o marco da cópia da carga "
                f"({registro.isoformat()})"
            )
        return registro.isoformat(), f"cópia da carga ({rp.COPIA_M543}, gravado_em)", avisos
    if escrito is not None:
        return escrito.isoformat(), "--carga-m543-em", avisos
    if carga.get("copia") and carga.get("sem_marco"):
        avisos.append(
            "a carga da M-543 está gravada sem marco: rode o --gravar da carga de novo (ele só "
            "carimba o marco) ou passe --carga-m543-em"
        )
    elif not carga.get("copia"):
        avisos.append(f"a cópia da carga da M-543 ({rp.COPIA_M543}) não existe")
    return None, None, avisos


# --------------------------------------------------------------- o relatório (item 5.2)


class _SoLeitura:
    """O cálculo do Disponível que a consulta dos vendedores mostra (stock_consult:
    LocalERP.balances e available_total), sem abrir o ERP para escrita."""

    balance = staticmethod(LocalERP.balance)
    origin = staticmethod(LocalERP.origin)
    balances = LocalERP.balances


def consulta_dos_vendedores(db, codigos, alvo, saldos) -> list[dict]:
    """Estoque › Produtos (consulta, não-admin; D21): o Disponível de cada Simples antes e depois,
    como o vendedor vai ver (a soma dos depósitos que contam no total; só o depósito geral muda)."""
    from app.erp_local.deposits import snapshot

    depositos = snapshot(db)
    leitor = _SoLeitura()
    out = []
    for sku in codigos:
        produto = {"sku": sku, "kind": "simple", "components": []}
        linhas = leitor.balances(db, produto, depositos)
        antes = available_total(linhas)
        conta = any(b["depot"] == rp.DEPOT and b.get("in_total") is not False for b in linhas)
        delta = Decimal(alvo.get(sku, 0)) - saldos.get(sku, (Decimal(0), Decimal(0)))[1]
        depois = antes - delta if antes is not None and conta else antes
        out.append({"codigo": sku, "antes": antes, "depois": depois})
    return out


def _codigos_m534(db) -> set[str]:
    from app.erp_local import c17_dividido_m534 as m534

    codigos = {m534.SAIDA_DE, m534.ENTRADA_EM}
    copia = m534.ultima_copia(db)
    if copia:
        codigos |= {p["sku"] for p in json.loads(copia["passos"]).get("criar") or []}
    return codigos


def _copia_m531(db) -> int:
    from app.erp_local import kits_composto_m531 as m531

    if m531.COPIA not in rp._tabelas(db):
        return 0
    return db.execute(
        f"SELECT count(DISTINCT sku) FROM {m531.COPIA} WHERE desfeito_em IS NULL"  # noqa: S608
    ).fetchone()[0]


def _unidades(itens) -> Decimal:
    return sum((rp._quantidade(i.get("quantidade")) or Decimal(0) for i in itens or []), Decimal(0))


def relatorio(db, desejado, *, carga, marco, fonte_marco, avisos_marco, fonte) -> dict:
    """Os itens 1 a 16 da seção 5.2 (o mesmo texto vai na RESPOSTA do pedido)."""
    nomes = desejado["nomes"]
    saldos = desejado["antes"]
    alvo = desejado["alvo"]
    vivos = desejado["vivos"]
    calculo = desejado["calculo"]
    # Item 9: a viva fora de 6/21/83962 vai "com a troca que a deixou", a última do histórico (não
    # a do nascer).
    pedidos = [
        {
            "bling_id": p["bling_id"],
            "numero": p["numero"],
            "situacao": p["situacao"],
            "itens": p["itens"],
            "troca": p["ultima_troca"],
            "quando": p["ultima_em"],
        }
        for p in vivos
    ]
    resumo = rp.resumo_reserva(
        db,
        antes={c: r for c, (_f, r) in saldos.items()},
        depois=alvo,
        pedidos=pedidos,
        nomes=nomes,
        vivas=desejado["vivas_ok"],
    )
    # 5) por partida
    partidas = Counter(
        ("com histórico" if p["com_historico"] else "sem histórico", p["partida"]) for p in vivos
    )
    # 10) regra d
    caminhos = defaultdict(lambda: {"vezes": 0, "pedidos": []})
    for c in desejado["regra_d"]["caminhos"]:
        g = caminhos[(c["texto"], c["efeito"])]
        g["vezes"] += 1
        g["pedidos"].append(c["pedido"])
    # 11) parados há mais de 30 dias
    agora = rp._instante(calculo["agora"])
    limite = agora - timedelta(days=PARADOS_DIAS) if agora else None
    parados = []
    for p in vivos:
        ultima = max(
            [rp._instante(p.get("criado_em")) or rp._MINIMO]
            + [rp._instante(x.get("quando")) or rp._MINIMO for x in p["linhas"]]
        )
        if limite is not None and ultima < limite:
            parados.append(
                {
                    "pedido": p["numero"],
                    "situacao": p["situacao"],
                    "desde": ultima.isoformat() if ultima > rp._MINIMO else None,
                    "unidades": _unidades(p["itens"]),
                }
            )
    # 12) movimentos da gravação
    zera = sorted(c for c, (_f, r) in saldos.items() if r != 0)
    pares = {(p["bling_id"], sku) for p in vivos for sku in rp.somar(p["itens"])}
    codigos = set(zera) | {sku for _b, sku in pares}
    # 13) consulta dos vendedores: os do item 8 e 5 exemplos dos que mais mudam
    negativos = [x["codigo"] for x in resumo["disponivel_negativo"]]
    exemplos = [x["codigo"] for x in resumo["mudaram"] if x["codigo"] not in negativos]
    consulta = consulta_dos_vendedores(db, negativos + exemplos[:EXEMPLOS_CONSULTA], alvo, saldos)
    # 14) avisos: M-534 e devolução de z
    m534 = _codigos_m534(db)
    na_m534 = [
        {"pedido": p["numero"], "codigo": sku, "quantidade": q}
        for p in vivos
        for sku, q in rp.somar(p["itens"]).items()
        if sku in m534
    ]
    z = sorted(c for c, q in alvo.items() if q > 0 and c.lower().startswith("z"))
    caixinhas = dict(desejado["caixinhas"])
    caixinhas["fonte_do_marco"] = fonte_marco
    return {
        "leitura": {
            "fonte": fonte,
            "agora": calculo["agora"],
            "maior_id": calculo["maior_id"],
            "inicio_historico": calculo["inicio_historico"],
            "linhas": calculo["linhas"],
            "pedidos": calculo["pedidos"],
            "vivos": calculo["vivos"],
        },
        "carga_m543": carga,
        "marco": marco,
        "chave": rp.meta(db)["estado"],
        **resumo,
        "partidas": [
            {"historico": h, "partida": s, "nome": rp.nome_da_situacao(s, nomes), "pedidos": q}
            for (h, s), q in sorted(partidas.items(), key=lambda x: (x[0][0], -x[1]))
        ],
        "regra_d": {
            "alertas": desejado["regra_d"]["alertas"],
            "caminhos": [
                {"texto": t, "efeito": e, **g}
                for (t, e), g in sorted(caminhos.items(), key=lambda x: -x[1]["vezes"])
            ],
        },
        "parados": {
            "pedidos": len(parados),
            "unidades": sum((x["unidades"] for x in parados), Decimal(0)),
            "por_situacao": dict(Counter(x["situacao"] for x in parados)),
            "lista": parados,
        },
        "movimentos": {"zera": len(zera), "linhas": len(pares), "codigos": len(codigos)},
        "consulta": consulta,
        "avisos_fixos": {
            "m531": _copia_m531(db),
            "m534": na_m534,
            "z": z,
        },
        "caixinhas": caixinhas,
        "regra_antiga": desejado["regra_antiga"],
        "avisos": avisos_marco + desejado["avisos"],
        "fora_dos_simples": desejado["fora_dos_simples"],
        "alvo": {c: q for c, q in alvo.items() if q != 0},
        "vivos": [
            {
                "bling_id": p["bling_id"],
                "pedido": p["numero"],
                "situacao": p["situacao"],
                "partida": p["partida"],
                "troca": p["troca"],
                "quando": p["quando"],
                "pecas": rp.somar(p["itens"]),
            }
            for p in vivos
        ],
    }


def _lista(linhas, out, vazio="nenhum", *, com_json=False) -> None:
    """Até NA_TELA linhas; o resto, só contado: a lista inteira vai no JSON quando há um (--saida
    na simulação; o do --gravar), e sem ele a dica é o --saida."""
    linhas = list(linhas)
    if not linhas:
        print(f"     {vazio}", file=out)
    for linha in linhas[:NA_TELA]:
        print(f"     {linha}", file=out)
    if len(linhas) > NA_TELA:
        onde = "a lista inteira vai no JSON" if com_json else "use --saida para a lista inteira"
        print(f"     … e mais {len(linhas) - NA_TELA} ({onde})", file=out)


def imprimir(rel, nomes, out=None, *, com_json=False) -> None:
    r = rel["reservado"]
    print(
        f"1) Reservado dos Simples: antes {r['antes']} → depois {r['depois']} "
        f"({_q(r['pedidos'], 'pedido reserva', 'pedidos reservam')}, "
        f"{_q(r['unidades'], 'unidade', 'unidades')} nas peças)",
        file=out,
    )
    print(f"2) Produtos que mudam: {rel['mudaram_total']}", file=out)
    print(f"3) As {rp.MAIORES} maiores diferenças:", file=out)
    _lista(
        (
            f"{x['codigo']}: {x['antes']} → {x['depois']} ({_sinal(x['diferenca'])})"
            for x in rel["maiores"]
        ),
        out,
        com_json=com_json,
    )
    print("4) Pedidos que reservam, por situação:", file=out)
    _lista(
        (
            f"{g['nome']} ({s}): {_q(g['pedidos'], 'pedido', 'pedidos')}, "
            f"{_q(g['unidades'], 'unidade', 'unidades')}"
            for s, g in sorted(rel["por_situacao"].items(), key=lambda x: rp._ordem_sit(x[0]))
        ),
        out,
        com_json=com_json,
    )
    print("5) Pedidos que reservam, pela partida:", file=out)
    _lista(
        (
            f"{x['historico']}, partida {x['nome']} ({x['partida']}): "
            f"{_q(x['pedidos'], 'pedido', 'pedidos')}"
            for x in rel["partidas"]
        ),
        out,
        com_json=com_json,
    )
    print(f"6) Códigos não encontrados no Produtos 2: {len(rel['nao_encontrados'])}", file=out)
    _lista(
        (
            f"{x['codigo']}: {_q(len(x['pedidos']), 'pedido', 'pedidos')} "
            f"({', '.join(x['pedidos'][:5])}"
            + ("…" if len(x["pedidos"]) > 5 else "")
            + f"), {_q(x['unidades'], 'unidade', 'unidades')}"
            + (f" — existe como {x['dica']}" if x.get("dica") else "")
            for x in rel["nao_encontrados"]
        ),
        out,
        com_json=com_json,
    )
    por_resultado = Counter(x["resultado"] for x in rel["ignorados"])
    print(
        f"7) Itens ignorados: {len(rel['ignorados'])}"
        + (
            " ("
            + ", ".join(f"{RESULTADO_PT.get(k, k)}: {v}" for k, v in sorted(por_resultado.items()))
            + ")"
            if por_resultado
            else ""
        ),
        file=out,
    )
    _lista(
        (
            f"pedido {x['pedido']}: {x['codigo'] or '(sem código)'} × {x['quantidade']} — "
            f"{RESULTADO_PT.get(x['resultado'], x['resultado'])}"
            + (f" ({x['detalhe']})" if x.get("detalhe") else "")
            for x in rel["ignorados"]
        ),
        out,
        com_json=com_json,
    )
    print(f"8) Disponível negativo depois: {len(rel['disponivel_negativo'])}", file=out)
    _lista(
        (
            f"{x['codigo']}: Estoque {x['estoque']}, Reservado {x['reservado']}, "
            f"Disponível {x['disponivel']}"
            for x in rel["disponivel_negativo"]
        ),
        out,
        com_json=com_json,
    )
    print(
        "9) Reserva viva fora de Em aberto, Em digitação, Verificar Cancelamento e dos destinos "
        f"com Lançar reserva: {len(rel['vivas_fora'])}",
        file=out,
    )
    _lista(
        (
            f"pedido {x['pedido']} em {x['nome']} ({x['situacao']}): {x['troca'] or '—'}"
            + (f" ({x['quando']})" if x.get("quando") else "")
            for x in rel["vivas_fora"]
        ),
        out,
        com_json=com_json,
    )
    d = rel["regra_d"]
    print(
        f"10) Trocas sem linha no quadro (regra d): {len(d['alertas'])} no alerta (a reserva "
        f"continua); {sum(c['vezes'] for c in d['caminhos'])} resolvidas pelo caminho único",
        file=out,
    )
    _lista(
        (f"alerta: pedido {a['pedido']}: {a['texto']}" for a in d["alertas"]),
        out,
        com_json=com_json,
        vazio="nenhuma no alerta",
    )
    _lista(
        (
            f"{c['vezes']}× {c['texto']} — " + EFEITO_PT.get(c["efeito"], c["efeito"])
            for c in d["caminhos"]
        ),
        out,
        com_json=com_json,
        vazio="nenhuma pelo caminho único",
    )
    p = rel["parados"]
    print(
        f"11) Pedidos parados há mais de {PARADOS_DIAS} dias que entram: "
        f"{_q(p['pedidos'], 'pedido', 'pedidos')}, {_q(n(p['unidades']), 'unidade', 'unidades')}"
        + (
            " ("
            + ", ".join(
                f"{rp.nome_da_situacao(s, nomes)}: {q}"
                for s, q in sorted(p["por_situacao"].items(), key=lambda x: rp._ordem_sit(x[0]))
            )
            + ")"
            if p["por_situacao"]
            else ""
        ),
        file=out,
    )
    mv = rel["movimentos"]
    print(
        f'12) Movimentos que a gravação fará: {mv["zera"]} "M-540: tira o Reservado parado" e '
        f'{mv["linhas"]} linhas "Reserva pedido N" (em {mv["codigos"]} códigos)',
        file=out,
    )
    print(
        "13) Estoque › Produtos (consulta dos vendedores), Disponível antes → depois "
        "(os do item 8 e exemplos):",
        file=out,
    )
    _lista(
        (f"{x['codigo']}: {n(x['antes'])} → {n(x['depois'])}" for x in rel["consulta"]),
        out,
        com_json=com_json,
    )
    print("14) AVISOS:", file=out)
    av = rel["avisos_fixos"]
    print(
        f"     - {AVISO_M531}"
        + (f" (a cópia da M-531 tem {av['m531']} códigos sem desfazer)" if av["m531"] else ""),
        file=out,
    )
    hoje = ", ".join(f"{x['pedido']} com {x['codigo']} ×{n(x['quantidade'])}" for x in av["m534"])
    print(
        "     - o desfazer da M-534 fica bloqueado enquanto dg117.ci, dg108.ci ou os códigos "
        "criados por ela tiverem reserva de pedido aberto (hoje: "
        + (hoje or "nenhum")
        + "); desfaça a M-540 antes",
        file=out,
    )
    print(
        f"     - {AVISO_DEVOLUCAO}"
        + (f" (hoje: {len(av['z'])} códigos z reservados)" if av["z"] else ""),
        file=out,
    )
    cx = rel["caixinhas"]
    print(
        "15) Caixinhas usadas (M-544), linhas por fonte: "
        + (
            ", ".join(f"{FONTE_PT.get(k, k)}: {v}" for k, v in sorted(cx["por_fonte"].items()))
            or "nenhuma"
        ),
        file=out,
    )
    print(
        f"     marco da carga da M-543: {cx['marco'] or 'SEM MARCO (todas pela regra derivada)'}"
        + (f" — {cx['fonte_do_marco']}" if cx.get("fonte_do_marco") else ""),
        file=out,
    )
    print(
        f"     gravadas antes do marco com as chaves novas (janela 0585 → carga, cópia vazia "
        f"ignorada): {len(cx['janela'])}",
        file=out,
    )
    print(f"     cópia diferente do quadro atual: {len(cx['difere_do_quadro'])}", file=out)
    _lista(
        (
            f"pedido {x['pedido']} {x['par']}: cópia {x['copia']}, quadro {x['quadro']}"
            for x in cx["difere_do_quadro"]
        ),
        out,
        com_json=com_json,
    )
    print("     primeiras trocas depois do marco:", file=out)
    _lista(
        (
            f"{x['quando']} {rp._seta(x['de'], x['para'], nomes)}: "
            f"{FONTE_PT.get(x['fonte'], x['fonte'])} "
            + json.dumps(x["caixinhas"], ensure_ascii=False)
            for x in cx["primeiras_depois_do_marco"]
        ),
        out,
        com_json=com_json,
    )
    ra = rel["regra_antiga"]
    print(
        "16) Comparação com a regra antiga (Estornar/Lançar estoque): "
        + (
            _q(len(ra["mudam"]), "pedido muda", "pedidos mudam")
            if ra["comparou"]
            else "não comparada"
        ),
        file=out,
    )
    _lista(
        (
            f"pedido {x['pedido']} ({_nome(x['situacao'], nomes)}): antiga {x['antiga']} → "
            f"nova {x['nova']}"
            for x in ra["mudam"]
        ),
        out,
        com_json=com_json,
        vazio="nenhum muda",
    )
    if rel["avisos"] or rel["fora_dos_simples"]:
        print("Avisos do cálculo:", file=out)
        for aviso in rel["avisos"]:
            print(f"   - {aviso}", file=out)
        if rel["fora_dos_simples"]:
            print(
                "   - peças que não são Simples no cadastro (ficam fora): "
                + ", ".join(sorted(rel["fora_dos_simples"])),
                file=out,
            )


def _cabecalho(titulo, rel, args, out) -> None:
    lido = rel["leitura"]
    print(f"M-540 + M-544 — Reservado do ERP calculado pelos pedidos: {titulo}", file=out)
    print(f"Lido em {lido['agora']} ({lido['fonte']}); ERP: {args.database} (só leitura)", file=out)
    print(
        f"Histórico M-173: {lido['linhas']} linhas (maior id {lido['maior_id']}, desde "
        f"{lido['inicio_historico'] or '—'}); pedidos lidos: {lido['pedidos']}, com reserva: "
        f"{lido['vivos']}",
        file=out,
    )
    print(f"Chave da reserva pelos pedidos agora: {rel['chave']}", file=out)
    print("", file=out)


def _salvar(rel, caminho, out) -> None:
    if not caminho:
        return
    try:
        Path(caminho).write_text(_dumps(rel), encoding="utf-8")
    except OSError as erro:
        print(f"Relatório JSON NÃO salvo em {caminho}: {erro}", file=out)
        return
    print(f"Relatório JSON: {caminho}", file=out)


# --------------------------------------------------------------- simular e gravar


def calcular(args, reader, schema, path) -> tuple[dict | None, dict | None, list[str]]:
    """Lê o DaVinci e o ERP (só leitura) e monta o relatório. Devolve (relatório, desejado,
    motivos para o --gravar parar); sem as colunas da M-543, (None, None, motivos)."""
    carga, leitura, fonte = ler_davinci(args, reader, schema)
    if leitura is None:
        return None, None, rp.motivos_da_leitura(None, None, colunas=False)
    marco, fonte_marco, avisos_marco = marco_da_carga(carga, args.carga_m543_em)
    db = abrir_leitura(path)
    try:
        db.execute("BEGIN")
        desejado = rp.livro_desejado(db, leitura, marco=marco)
        rel = relatorio(
            db,
            desejado,
            carga=carga,
            marco=marco,
            fonte_marco=fonte_marco,
            avisos_marco=avisos_marco,
            fonte=fonte,
        )
        motivos = rp.motivos_para_nao_gravar(db) if m540_pronta(db) else [SEM_M540]
    finally:
        db.close()
    motivos += rp.motivos_da_leitura(leitura, marco, colunas=True)
    rel["motivos"] = motivos
    return rel, desejado, motivos


def simular(args, out, reader, schema) -> int:
    path = Path(args.database).resolve(strict=True)
    rel, desejado, motivos = calcular(args, reader, schema, path)
    if rel is None:
        print(f"Parei: {'; '.join(motivos)}.", file=out)
        return 1
    _cabecalho("SIMULAÇÃO (nada é gravado)", rel, args, out)
    imprimir(rel, desejado["nomes"], out, com_json=bool(args.saida))
    print("", file=out)
    if motivos:
        print("O --gravar PARARIA agora:", file=out)
        for motivo in motivos:
            print(f"   - {motivo}", file=out)
    else:
        print("O --gravar pode rodar (nada o impede agora).", file=out)
    _salvar(rel, args.saida, out)
    print("", file=out)
    print("SIMULAÇÃO: nada foi gravado. Para gravar, rode de novo com --gravar.", file=out)
    return 0


def _resumo_da_rodada(r) -> str:
    if r.get("estado") != "ligada" or "lidas" not in r:
        return f"estado {r.get('estado')}" + (f" ({r['pausada']})" if r.get("pausada") else "")
    efeitos = ", ".join(f"{k}: {v}" for k, v in sorted((r.get("efeitos") or {}).items()))
    return (
        _q(r.get("lidas", 0), "linha lida", "linhas lidas")
        + ", "
        + _q(r.get("comandos", 0), "comando", "comandos")
        + (f" ({efeitos})" if efeitos else "")
        + f", novos {r.get('novos', 0)}, itens mudados {r.get('itens', 0)}, segurados "
        f"{r.get('segurados', 0)}; cursor {r.get('cursor')}"
    )


def gravar(args, out, quem, reader, schema, agora) -> int:
    if args.davinci_json:
        raise M540Error("--davinci-json só serve para simular: o --gravar lê o DaVinci na hora.")
    path = Path(args.database).resolve(strict=True)  # nunca cria um banco novo
    # Antes de abrir para escrita (LocalERP cria as tabelas que faltam): num ERP ainda não refeito
    # com a M-540, o erp_worker antigo não roda o motor e a reserva gravada ficaria parada.
    if not _pronta_so_lendo(path):
        print(f"Parei: {SEM_M540}. Nada foi gravado.", file=out)
        return 1
    erp = LocalERP(path)
    with rp.trava_da_rodada(erp, rp.TRAVA_ESPERA):
        rel, desejado, motivos = calcular(args, reader, schema, path)
        if rel is None:
            print(f"Parei: {'; '.join(motivos)}. Nada foi gravado.", file=out)
            return 1
        _cabecalho("GRAVAR (recalculado agora)", rel, args, out)
        # Parando aqui (motivos), o JSON só sai com --saida; daqui em diante, sempre (o padrão na
        # pasta do banco).
        imprimir(rel, desejado["nomes"], out, com_json=not motivos or bool(args.saida))
        print("", file=out)
        if motivos:
            _salvar(rel, args.saida, out)
            print(f"Parei: {'; '.join(motivos)}. Nada foi gravado.", file=out)
            return 1
        g = rp.nova_gravacao(agora)
        saida = args.saida or str(path.parent / f"reserva-m540-{g}.json")
        rel["gravacao"] = {"id": g, "quem": quem}
        print(f"GRAVANDO (gravação {g}, quem: {quem})", file=out)
        try:
            a = rp.gravar_livro(erp, g, desejado, quem)
        except ERPError as erro:
            print(f"{erro.message} Nada foi gravado.", file=out)
            rel["gravacao"]["parou"] = erro.message
            _salvar(rel, saida, out)
            return 1
        print(
            f"A) livro: {a['pedidos']} pedidos com reserva, {a['eventos']} trocas do histórico "
            "marcadas como feitas",
            file=out,
        )
        with erp.connection() as db:
            total = len(rp.codigos_da_gravacao(db))

        def ao_lote(feitos):
            print(f"   lote gravado: {len(feitos)}/{total} códigos", file=out)

        try:
            b = rp.gravar_lotes(erp, g, quem, lote=args.lote, ao_lote=ao_lote)
        except ERPError as erro:
            print(f"{erro.message}", file=out)
            print(
                "   A gravação ficou PELA METADE (os lotes de antes ficam; a chave continua "
                "desligada): rode --desfazer --gravar e grave de novo.",
                file=out,
            )
            rel["gravacao"]["parou"] = erro.message
            _salvar(rel, saida, out)
            return 1
        rel["gravacao"]["lotes"] = b
        print(
            f'B) {b["codigos"]} códigos: {b["zerados"]} "tira o Reservado parado" e '
            f'{b["linhas"]} linhas "Reserva pedido N"',
            file=out,
        )
        try:
            rp.ligar_gravacao(erp, g, desejado["calculo"], quem)
        except ERPError as erro:
            print(f"{erro.message}", file=out)
            print(
                "   Nada foi ligado (a gravação ficou pela metade): rode --desfazer --gravar e "
                "grave de novo.",
                file=out,
            )
            rel["gravacao"]["parou"] = erro.message
            _salvar(rel, saida, out)
            return 1
        print(f"C) chave LIGADA (gravação {g}); o Reservado bate com o livro", file=out)
        try:
            resumo = rp.rodada(erp, reader, trava_tomada=True, agora=agora, schema=schema)
        except Exception as erro:  # noqa: BLE001 - a gravação já está feita; o motor recupera
            mensagem = getattr(erro, "message", None) or type(erro).__name__
            print(
                f"Rodada na hora NÃO rodou ({mensagem}): a chave está ligada e a thread do "
                "erp_worker aplica as trocas na próxima passada.",
                file=out,
            )
            rel["gravacao"]["rodada"] = {"erro": mensagem}
        else:
            print(f"Rodada na hora (trocas desde o cálculo): {_resumo_da_rodada(resumo)}", file=out)
            rel["gravacao"]["rodada"] = resumo
        with erp.connection() as db:
            diferencas = rp.invariante(db)
        if diferencas:
            print(
                "ATENÇÃO, Reservado fora do livro: "
                + ", ".join(f"{d['codigo']} ({d['livro']} × {d['reservado']})" for d in diferencas),
                file=out,
            )
        rel["gravacao"]["livro_x_saldo"] = diferencas
    _salvar(rel, saida, out)
    print(
        "Pronto. A thread do erp_worker segue sozinha (a cada 60 s). Para voltar: --desfazer "
        "--gravar.",
        file=out,
    )
    return 0


# --------------------------------------------------------------- desfazer e operações


def desfazer(args, out, quem) -> int:
    path = Path(args.database).resolve(strict=True)
    db = abrir_leitura(path)
    try:
        db.execute("BEGIN")
        if not tem_m540(db):
            print("Nada a desfazer: o ERP não tem as tabelas da M-540.", file=out)
            return 0
        copia = rp.gravacao_atual(db)
        chave = rp.meta(db)["estado"]
        plano = rp.plano_desfazer(db, copia["gravacao"]) if copia else []
        vivos = db.execute("SELECT count(*) FROM reserva_pedidos WHERE estado='viva'").fetchone()[0]
    finally:
        db.close()
    print("M-540 — DESFAZER" + ("" if args.gravar else " (simulação: nada é desfeito)"), file=out)
    if not copia:
        print("Nada a desfazer: nenhuma gravação da M-540 sem desfazer.", file=out)
        return 0
    print(
        f"Gravação {copia['gravacao']} (feita em {copia['feito_em']} por {copia['quem']}, "
        f"{copia['estado']}); chave agora: {chave}",
        file=out,
    )
    print(f"Códigos com movimento da gravação: {len(plano)}", file=out)
    for x in plano:
        if x.get("pula") == "nada":
            print(
                f"   {x['codigo']}: a gravação somou 0 nele: nada a voltar, fica {x['atual']}",
                file=out,
            )
        elif x.get("pula") == "nao_simples":
            print(
                f"   {x['codigo']}: não é mais Simples (virou Composto, serviço ou foi excluído): "
                f"fica {x['atual']}; a gravação lançou {_sinal(x['da_gravacao'])} nele, confira "
                "à mão",
                file=out,
            )
        else:
            print(
                f"   {x['codigo']}: Reservado agora {x['atual']} → volta a {x['volta']} (a "
                f"gravação lançou {_sinal(x['da_gravacao'])})"
                + (" — ficaria negativo: vai a 0" if x["negativo"] else ""),
                file=out,
            )
    soma_atual = sum((Decimal(x["atual"]) for x in plano), Decimal(0))
    soma_volta = sum((Decimal(x["volta"]) for x in plano), Decimal(0))
    print(f"Reservado somado desses códigos: {n(soma_atual)} → {n(soma_volta)}", file=out)
    print(f"Pedidos com reserva viva no livro (ficam 'desfeita'): {vivos}", file=out)
    print("Depois: a chave fica desligada e o desfazer da M-531 volta a valer.", file=out)
    if not args.gravar:
        print("", file=out)
        print("SIMULAÇÃO: nada foi desfeito. Para desfazer: --desfazer --gravar.", file=out)
        return 0
    erp = LocalERP(path)
    print("", file=out)
    print(f"DESFAZENDO (quem: {quem})", file=out)
    with rp.trava_da_rodada(erp, rp.TRAVA_ESPERA):
        try:
            r = rp.desfazer_gravacao(
                erp, quem, gravacao=copia["gravacao"], gravar=True, lote=args.lote
            )
        except ERPError as erro:
            print(f"{erro.message}", file=out)
            print(
                "   A chave já está desligada; os lotes de antes ficam. Rode --desfazer --gravar "
                "de novo (o que já voltou não muda).",
                file=out,
            )
            return 1
    for x in r["voltaram"]:
        print(f"   {x['codigo']}: {x['antes']} → {x['volta']}", file=out)
    if r["zerados"]:
        print("   ficaram em 0 (a conta daria negativo): " + ", ".join(r["zerados"]), file=out)
    if r.get("nao_simples"):
        print(
            "   não são mais Simples (nada voltou neles; confira à mão): "
            + ", ".join(
                f"{x['codigo']} (a gravação lançou {_sinal(x['da_gravacao'])})"
                for x in r["nao_simples"]
            ),
            file=out,
        )
    _salvar(r, args.saida, out)
    voltaram = _q(len(r["voltaram"]), "código", "códigos")
    print(f"DESFEITO: {voltaram}; chave desligada; livro 'desfeita'.", file=out)
    return 0


def operacao(args, out, quem) -> int:
    """--pausar, --retomar e --refazer-agora, com a trava da rodada tomada (nunca no meio de
    uma rodada)."""
    path = Path(args.database).resolve(strict=True)
    # Como no --gravar: abrir o LocalERP num ERP ainda não refeito criaria as tabelas da M-540 e
    # abriria a trava do --gravar com o erp_worker antigo.
    if not _pronta_so_lendo(path):
        print(f"Parei: {SEM_M540_OPERACAO}. Nada foi gravado.", file=out)
        return 1
    erp = LocalERP(path)
    try:
        with rp.trava_da_rodada(erp, rp.TRAVA_ESPERA):
            if args.pausar:
                rp.pausar(erp, quem)
                print(
                    "Reserva pelos pedidos PAUSADA: o motor para; o Reservado fica como está; se "
                    "a ponte voltar, o espelho copia só o Estoque. Para voltar: --retomar.",
                    file=out,
                )
            elif args.retomar:
                rp.retomar(erp, quem)
                with erp.connection() as db:
                    cursor = rp.meta(db)["cursor"]
                print(
                    "Reserva pelos pedidos LIGADA de novo: o motor recupera a partir do cursor "
                    f"{cursor}.",
                    file=out,
                )
            else:
                quantos = rp.refazer_agora(erp)
                print(
                    _q(quantos, "pedido segurado vai", "pedidos segurados vão")
                    + " tentar de novo na próxima rodada.",
                    file=out,
                )
    except ERPError as erro:
        print(_parei(erro.message), file=out)
        return 1
    return 0


# --------------------------------------------------------------- a linha de comando


def _argumentos(argv=None):
    p = argparse.ArgumentParser(
        description="M-540 + M-544: Reservado do ERP calculado pelos pedidos (simula)"
    )
    p.add_argument("--database", required=True, type=Path)
    p.add_argument("--gravar", action="store_true", help="grava (sem isto, só mostra)")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--desfazer", action="store_true", help="desfaz a gravação (com --gravar)")
    g.add_argument("--pausar", action="store_true", help="só de ligada para pausada")
    g.add_argument("--retomar", action="store_true", help="só de pausada para ligada")
    g.add_argument("--refazer-agora", action="store_true", help="segurados tentam de novo já")
    p.add_argument("--carga-m543-em", help="marco da carga da M-543 (ISO), se a cópia não tiver")
    p.add_argument("--quem", default=ATOR, help="quem aparece na Movimentação")
    p.add_argument("--saida", help="relatório JSON")
    p.add_argument("--davinci-json", help="a leitura do DaVinci de um arquivo (só simula)")
    p.add_argument("--lote", type=int, default=LOTE, help=argparse.SUPPRESS)
    args = p.parse_args(argv)
    if args.gravar and (args.pausar or args.retomar or args.refazer_agora):
        p.error("--pausar, --retomar e --refazer-agora rodam sozinhos, sem --gravar")
    if args.lote < 1:
        p.error("--lote precisa ser 1 ou mais")
    return args


def rodar(args, out=None, *, reader=None, schema=None, agora=None) -> int:
    """`reader(sql)` devolve o JSON da consulta (testes); sem ele, a conexão READ ONLY do motor
    (bling_mirror.OwnReader) com o schema do settings."""
    quem = text(args.quem, "quem", 120)
    if args.desfazer:
        return desfazer(args, out, quem)
    if args.pausar or args.retomar or args.refazer_agora:
        return operacao(args, out, quem)
    proprio = None
    if reader is None and not args.davinci_json:
        from app.erp_local.bling_mirror import OwnReader

        reader = proprio = OwnReader(LEITURA_SEGUNDOS, nome=APLICACAO)
    if reader is not None and schema is None:
        schema = rp._schema()
    try:
        if args.gravar:
            return gravar(args, out, quem, reader, schema, agora)
        return simular(args, out, reader, schema)
    finally:
        if proprio is not None:
            proprio.reset()
            if proprio.loop is not None:
                proprio.loop.close()


def main(argv=None) -> int:
    args = _argumentos(argv)
    try:
        return rodar(args)
    except (M540Error, ERPError, FileNotFoundError, sqlite3.Error) as error:
        print(_parei(getattr(error, "message", None) or error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
