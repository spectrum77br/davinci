"""M-540 + M-544 (06/12/2026): o Reservado do ERP calculado pelos pedidos do DaVinci (núcleo e
motor, app/erp_local/reserva_pedidos.py).

O DaVinci entra por um leitor falso (`Davinci`) que responde à leitura do motor como a consulta de
`sql_rodada` responderia: o histórico M-173 depois do cursor (com a situação anterior de cada linha
e a cópia das caixinhas, `acoes_previstas`, como a M-543 grava), o quadro de 29/11 com as caixinhas
de reserva da carga da M-543 (`QUADRO_M543`: 3 Lançar, 13 Retornar, 22 vazias) e os pedidos do
alvo, com as linhas inteiras só dos que estão no `replay`. O marco da carga da M-543 fica antes de
todas as linhas (salvo nos testes da janela). A consulta de verdade fica em
tests/test_reserva_pedidos_sql.py.
"""

import ast
import copy
import json
import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest

from app.erp_local import estoque_proprio, release
from app.erp_local import reserva_pedidos as rp
from app.erp_local.core import ERPError


def _transicoes_iniciais():
    """As 38 linhas de app/models/pedido_situacao.py lidas do texto: o ERP não importa nada do
    DaVinci (nem nos testes: test_core confere que app.db/app.config ficam fora)."""
    fonte = Path(__file__).parents[1] / "app" / "models" / "pedido_situacao.py"
    for no in ast.parse(fonte.read_text()).body:
        if isinstance(no, ast.AnnAssign) and getattr(no.target, "id", "") == "TRANSICOES_INICIAIS":
            return ast.literal_eval(no.value)
    raise AssertionError("TRANSICOES_INICIAIS sumiu de app/models/pedido_situacao.py")


TRANSICOES_INICIAIS = _transicoes_iniciais()

# A carga da M-543 (scripts/pedido_transicoes_reserva_carga_m543.py): destino Em aberto → Lançar
# reserva; senão Estornar ou Lançar estoque → Retornar reserva; senão as duas vazias.
QUADRO_M543 = [
    {
        "de": o,
        "para": d,
        "retornar": d != 6 and (ee or le),
        "lancar": d == 6,
        "ee": ee,
        "le": le,
        "ativa": ativa,
    }
    for o, d, _ec, ee, le, ativa in TRANSICOES_INICIAIS
]
NOMES = {str(k): v for k, v in rp.NOMES.items() if k != "excluido"}
INICIO = "2026-11-30T02:10:02+00:00"
MARCO = "2026-12-07T07:30:00.123456+00:00"  # a carga da M-543: antes do relógio do DaVinci falso
T0 = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)  # antes das 10:50 UTC: sem relatório do dia
G = "20261207T090000-teste1"
TAGS = [".cd", ".sp", ".us", ".ra"]
COPIA = object()  # a cópia que a M-543 grava com a troca (o padrão do DaVinci falso)
ANTIGA = object()  # a cópia de antes da M-543 (sem as chaves novas; Inativa = JSON null)


def iso(momento):
    return momento.astimezone(UTC).isoformat()


class Davinci:
    """O DaVinci de mentira: bling_orders (um pedido por bling_id, itens pelas colunas), o
    histórico M-173 (com a cópia das caixinhas) e o quadro, respondendo como sql_rodada e
    sql_correcao."""

    def __init__(self, quadro=None):
        self.quadro = copy.deepcopy(QUADRO_M543 if quadro is None else quadro)
        self.linhas, self.pedidos = [], {}
        self.relogio = datetime(2026, 12, 7, 8, 0, tzinfo=UTC)
        self.leituras = []
        self.antes_de_responder = None

    def _passo(self):
        self.relogio += timedelta(seconds=1)
        return iso(self.relogio)

    def linha_do_quadro(self, de, para):
        return next(
            (x for x in self.quadro if (str(x["de"]), str(x["para"])) == (str(de), str(para))),
            None,
        )

    def marcar(self, de, para, **caixinhas):
        """Muda (ou cria, Ativa) a linha de → para do quadro, como a tela da M-543."""
        linha = self.linha_do_quadro(de, para)
        if linha is None:
            linha = {"de": de, "para": para, "retornar": False, "lancar": False, "ee": False}
            linha.update(le=False, ativa=True)
            self.quadro.append(linha)
        linha.update(caixinhas)

    def copia(self, de, para, acoes):
        """O `acoes_previstas` que o histórico grava (pedido_situacao_historico._conferir)."""
        if acoes is not COPIA and acoes is not ANTIGA:
            return acoes
        t = self.linha_do_quadro(de, para) if de is not None else None
        if t is None or (acoes is ANTIGA and not t["ativa"]):
            return None
        out = {
            "transicao_id": f"t-{de}-{para}",
            "estornar_contas": False,
            "estornar_estoque": bool(t["ee"]),
            "lancar_estoque": bool(t["le"]),
            "estado": "nao_executada",
        }
        if acoes is COPIA:
            out.update(
                lancar_contas=False,
                retornar_reserva=bool(t["retornar"]),
                lancar_reserva=bool(t["lancar"]),
                linha_ativa=bool(t["ativa"]),
            )
        return out

    def pedido(self, bid, situacao="6", itens=(("a1", 1),), numero=None, criado_em=None):
        self.pedidos[bid] = {
            "bling_id": bid,
            "numero": numero or str(bid),
            "situacao": str(situacao),
            "criado_em": criado_em or self._passo(),
            "atualizado_em": self._passo(),
            "itens": [{"codigo": c, "quantidade": q} for c, q in itens] or None,
        }
        return bid

    def itens(self, bid, *itens):
        self.pedidos[bid]["itens"] = [{"codigo": c, "quantidade": q} for c, q in itens]
        self.pedidos[bid]["atualizado_em"] = self._passo()

    def troca(self, bid, de, para, *, situacao=True, acoes=COPIA, quando=None):
        linha = {
            "id": len(self.linhas) + 1,
            "bling_id": bid,
            "numero": self.pedidos[bid]["numero"],
            "de_id": de,
            "para_id": para,
            "quando": quando or self._passo(),
            "origem": "fora",
            "fora_da_tabela": False,
            "acoes_previstas": self.copia(de, para, acoes),
        }
        self.linhas.append(linha)
        if situacao:
            self.pedidos[bid]["situacao"] = str(para)
        return linha["id"]

    def _ordem(self, bid):
        return sorted(
            (x for x in self.linhas if x["bling_id"] == bid), key=lambda x: (x["quando"], x["id"])
        )

    def _anterior(self, linha):
        antes = [
            x
            for x in self._ordem(linha["bling_id"])
            if (x["quando"], x["id"]) < (linha["quando"], linha["id"])
        ]
        return antes[-1]["para_id"] if antes else None

    def _quadro(self):
        return [
            {k: x[k] for k in ("de", "para", "retornar", "lancar", "ativa")} for x in self.quadro
        ]

    def __call__(self, sql):
        self.leituras.append(sql)
        if self.antes_de_responder:
            self.antes_de_responder()
        if sql.startswith(rp.MARCA_CORRECAO):
            return self.correcao()
        desde = int(re.search(r"x\.id > (\d+)", sql).group(1))
        vivas, replay = (
            {int(x) for x in grupo.split(",") if x}
            for grupo in re.findall(r"unnest\('\{([\d,]*)\}'::bigint\[\]\)", sql)
        )
        h = [
            {**x, "anterior_para": self._anterior(x)}
            for x in sorted(self.linhas, key=lambda x: x["id"])
            if x["id"] > desde
        ][: rp.LIMITE_LEITURA]
        alvo = (
            {x["bling_id"] for x in h}
            | vivas
            | replay
            | {b for b, p in self.pedidos.items() if p["situacao"] in ("6", "21", "83962")}
        )
        pedidos = []
        for bid in sorted(alvo):
            p = self.pedidos.get(bid)
            if not p:
                continue
            minhas = self._ordem(bid)
            pedidos.append(
                {
                    **p,
                    "primeiro": {"id": minhas[0]["id"], "de": minhas[0]["de_id"]}
                    if minhas
                    else None,
                    "ultimo": {
                        "id": minhas[-1]["id"],
                        "para": minhas[-1]["para_id"],
                        "quando": minhas[-1]["quando"],
                    }
                    if minhas
                    else None,
                    "linhas": [
                        {
                            "id": x["id"],
                            "de": x["de_id"],
                            "para": x["para_id"],
                            "quando": x["quando"],
                            "acoes_previstas": x["acoes_previstas"],
                        }
                        for x in minhas
                    ]
                    if bid in replay
                    else None,
                }
            )
        return {
            "agora": iso(self.relogio),
            "maior_id": max((x["id"] for x in self.linhas), default=0),
            "inicio_historico": INICIO,
            "historico": h,
            "quadro": self._quadro(),
            "nomes": NOMES,
            "pedidos": pedidos,
        }

    def correcao(self):
        com_linha = {x["bling_id"] for x in self.linhas}
        return {
            "agora": iso(self.relogio),
            "maior_id": max((x["id"] for x in self.linhas), default=0),
            "inicio_historico": INICIO,
            "historico": [
                {
                    "id": x["id"],
                    "bling_id": x["bling_id"],
                    "numero": x["numero"],
                    "de": x["de_id"],
                    "para": x["para_id"],
                    "quando": x["quando"],
                    "acoes_previstas": x["acoes_previstas"],
                }
                for x in sorted(self.linhas, key=lambda x: (x["quando"], x["id"]))
            ],
            "quadro": [
                {k: x[k] for k in ("de", "para", "retornar", "lancar", "ee", "le", "ativa")}
                for x in self.quadro
            ],
            "nomes": NOMES,
            "pedidos": [
                p
                for b, p in sorted(self.pedidos.items())
                if b in com_linha or p["situacao"] in ("6", "21", "83962")
            ],
        }


# --------------------------------------------------------------- ajudantes


def produto(erp, sku, fisico=0):
    erp.command(str(uuid4()), "product.create", {"sku": sku, "name": "Peça " + sku})
    if fisico:
        erp.command(
            str(uuid4()),
            "stock.own.post",
            {"sku": sku, "type": "E", "quantity": fisico, "note": None},
        )


def kit(erp, sku, *partes):
    erp.command(
        str(uuid4()),
        "product.create",
        {
            "sku": sku,
            "name": "Kit " + sku,
            "kind": "kit",
            "components": [{"sku": s, "quantity": str(q)} for s, q in partes],
        },
    )


def estrutura(erp, sku, *partes):
    with erp.connection() as db:
        versao = db.execute("SELECT version FROM product_structures WHERE sku=?", (sku,)).fetchone()
    erp.command(
        str(uuid4()),
        "product.structure.save",
        {
            "sku": sku,
            "version": versao[0] if versao else 0,
            "reason": "Composição nova",
            "components": [{"sku": s, "quantity": str(q)} for s, q in partes],
        },
    )


def ligar(erp, g=G, cursor=0, marco=MARCO):
    with erp.connection() as db:
        db.execute(
            "UPDATE reserva_pedidos_meta SET estado='ligada',gravacao=?,cursor=?,mudou_em=?,"
            "mudou_por='teste',carga_m543_em=? WHERE id=1",
            (g, cursor, iso(T0), marco),
        )
        db.execute(
            "INSERT OR IGNORE INTO reserva_pedidos_copia_m540(gravacao,feito_em,quem,estado,"
            "calculo,antes,alvo) VALUES (?,?,'teste','gravada','{}','{}','{}')",
            (g, iso(T0)),
        )


def rodar(erp, dv, agora=T0, bling=None):
    """Uma rodada. 07/12/2026 (M-592, revisão 3): com `bling`, antes dela a leitura do Bling da
    fila que a rodada anterior deixou (na produção é o fio próprio, service_loop.reserva_bling_loop,
    a cada minuto; a rodada nunca chama o Bling). O resumo dessa leitura vem em r["bling"]."""
    lidas = rp.ler_fila_no_bling(erp, bling, agora) if bling is not None else None
    r = rp.rodada(erp, dv, agora=agora, schema="davinci")
    if lidas:
        r["bling"] = lidas
    return r


def saldo(erp, sku):
    with erp.connection() as db:
        return erp.balance(db, sku, "geral")


def reservado(erp, sku):
    return saldo(erp, sku)[1]


def reservas(erp, sku):
    """Os movimentos só de reserva do código: (Reservado ±, motivo)."""
    with erp.connection() as db:
        return [
            (Decimal(r[0]), r[1])
            for r in db.execute(
                "SELECT reserved_delta,reason FROM movements WHERE sku=? "
                "AND CAST(physical_delta AS REAL)=0 AND CAST(reserved_delta AS REAL)<>0 "
                "ORDER BY id",
                (sku,),
            )
        ]


def eventos(erp, bid=None):
    with erp.connection() as db:
        sql = "SELECT * FROM reserva_pedidos_eventos"
        args = ()
        if bid is not None:
            sql += " WHERE bling_id=?"
            args = (bid,)
        return [dict(r) for r in db.execute(sql + " ORDER BY id", args)]


def livro(erp, bid):
    with erp.connection() as db:
        return rp._livro(db, bid)


def meta(erp):
    with erp.connection() as db:
        return rp.meta(db)


def pecas(erp, bid):
    with erp.connection() as db:
        return {k: str(v) for k, v in rp._pecas_vivas(db, bid).items()}


def pendente(erp, bid):
    with erp.connection() as db:
        row = db.execute(
            "SELECT * FROM reserva_pedidos_pendentes WHERE bling_id=?", (bid,)
        ).fetchone()
    return dict(row) if row else None


def segurar_agora(erp, bid, numero=None, agora=T0):
    """Um pedido segurado com a tentativa vencida (força o refazer pelo histórico inteiro)."""
    with erp.connection() as db:
        db.execute(
            "INSERT INTO reserva_pedidos_pendentes VALUES (?,?,?,'historico',NULL,1,?,?,?,'teste')",
            (G, bid, numero or str(bid), iso(agora), iso(agora), iso(agora)),
        )


def desejado(erp, dv, marco=MARCO):
    with erp.connection() as db:
        return rp.livro_desejado(db, dv(rp.sql_correcao("davinci")), marco=marco)


@pytest.fixture
def cena(erp):
    produto(erp, "a1", 5)
    produto(erp, "a2", 5)
    ligar(erp)
    return Davinci()


# --------------------------------------------------------------- os 4 testes da M-540


def test_novo_em_aberto_reserva_em_digitacao_mantem_em_andamento_tira(erp, cena):
    dv = cena
    dv.pedido(1001, "6", numero="312001")
    rodar(erp, dv)
    assert reservado(erp, "a1") == 1
    assert reservas(erp, "a1") == [(1, "Reserva pedido 312001")]
    dv.troca(1001, 6, 21)  # as duas caixinhas vazias: continua
    rodar(erp, dv)
    assert reservado(erp, "a1") == 1 and len(reservas(erp, "a1")) == 1
    dv.troca(1001, 21, 15)  # Retornar reserva
    rodar(erp, dv)
    assert reservado(erp, "a1") == 0
    assert reservas(erp, "a1")[-1] == (
        -1,
        "Reserva pedido 312001 saiu: Em digitação → Em andamento",
    )
    assert livro(erp, 1001)["estado"] == "saiu"
    assert saldo(erp, "a1")[0] == 5  # o Físico não muda
    ultimo = eventos(erp, 1001)[-1]
    assert (ultimo["fonte"], json.loads(ultimo["caixinhas"])) == (
        "copia",
        {"retornar": True, "lancar": False, "linha_ativa": True},
    )


def test_aguardando_cancelamento_tira_atendido_nao_mexe_volta_ao_em_aberto(erp, cena):
    dv = cena
    dv.pedido(1002, "6")
    rodar(erp, dv)
    assert reservado(erp, "a1") == 1
    dv.troca(1002, 6, 83955)  # Retornar
    rodar(erp, dv)
    assert reservado(erp, "a1") == 0
    assert (
        reservas(erp, "a1")[-1][1]
        == "Reserva pedido 1002 saiu: Em aberto → Aguardando Cancelamento"
    )
    dv.troca(1002, 83955, 9)  # Retornar, sem viva
    rodar(erp, dv)
    assert reservado(erp, "a1") == 0 and len(reservas(erp, "a1")) == 2
    assert eventos(erp, 1002)[-1]["efeito"] == "sem_viva"
    dv.troca(1002, 9, 6)  # Lançar reserva
    rodar(erp, dv)
    assert reservado(erp, "a1") == 1
    assert reservas(erp, "a1")[-1] == (1, "Reserva pedido 1002")


def test_kit_composto_reserva_nas_pecas(erp, cena):
    produto(erp, "dg108.ci", 3)
    produto(erp, "a003.ci", 3)
    kit(erp, "dg108.ci+a003.ci", ("dg108.ci", 1), ("a003.ci", 1))
    dv = cena
    dv.pedido(1003, "6", itens=(("dg108.ci+a003.ci", 1),))
    rodar(erp, dv)
    assert reservado(erp, "dg108.ci") == 1 and reservado(erp, "a003.ci") == 1
    with erp.connection() as db:
        assert not db.execute("SELECT 1 FROM balances WHERE sku='dg108.ci+a003.ci'").fetchone()
    item = livro(erp, 1003)["itens"][0]
    assert item["tipo"] == "kit" and item["resultado"] == "pecas"
    assert item["pecas"] == [
        {"sku": "a003.ci", "quantidade": "1"},
        {"sku": "dg108.ci", "quantidade": "1"},
    ]


def test_saida_manual_recusa_acima_do_disponivel_novo(erp, cena):
    produto(erp, "b8", 8)
    dv = cena
    dv.pedido(1004, "6", itens=(("b8", 3),))
    rodar(erp, dv)
    with pytest.raises(ERPError) as recusa:
        erp.command(
            str(uuid4()), "stock.own.post", {"sku": "b8", "type": "S", "quantity": 6, "note": None}
        )
    assert recusa.value.message == "Só há 5 disponíveis."
    dv.pedido(1005, "6", itens=(("b8", 10),))
    rodar(erp, dv)
    assert saldo(erp, "b8") == (8, 13)
    with pytest.raises(ERPError) as recusa:
        erp.command(
            str(uuid4()), "stock.own.post", {"sku": "b8", "type": "S", "quantity": 1, "note": None}
        )
    assert recusa.value.message == "Só há 0 disponíveis."


# --------------------------------------------------------------- os 4 testes da M-544


def test_m544_em_digitacao_mantem_em_andamento_tira(erp, cena):
    dv = cena
    dv.pedido(1101, "6")
    rodar(erp, dv)
    dv.troca(1101, 6, 21)
    rodar(erp, dv)
    assert reservado(erp, "a1") == 1
    dv.troca(1101, 21, 15)
    rodar(erp, dv)
    assert reservado(erp, "a1") == 0
    # Regra f: com Lançar estoque marcado e Retornar reserva vazia, a reserva continua.
    dv.marcar(21, 15, retornar=False, le=True)
    dv.pedido(1102, "6", itens=(("a2", 1),))
    rodar(erp, dv)
    dv.troca(1102, 6, 21)
    dv.troca(1102, 21, 15)
    rodar(erp, dv)
    assert reservado(erp, "a2") == 1 and livro(erp, 1102)["estado"] == "viva"
    assert eventos(erp, 1102)[-1]["efeito"] == "nada"


def test_m544_aguardando_cancelamento_tira_atendido_volta_a_1(erp, cena):
    dv = cena
    dv.pedido(1103, "6")
    rodar(erp, dv)
    dv.troca(1103, 6, 83955)
    dv.troca(1103, 83955, 9)
    rodar(erp, dv)
    assert reservado(erp, "a1") == 0
    dv.troca(1103, 9, 6)  # Lançar marcada, Retornar vazia
    rodar(erp, dv)
    assert reservado(erp, "a1") == 1
    # Com viva antes do 9→6 (reservou por outro caminho): termina com 1, não 2 (renasce).
    dv.marcar(6, 9, retornar=False)  # a linha 6→9 sem caixinha: a reserva continua em Atendido
    dv.pedido(1104, "6", itens=(("a2", 1),))
    rodar(erp, dv)
    dv.troca(1104, 6, 9)
    rodar(erp, dv)
    assert reservado(erp, "a2") == 1
    dv.troca(1104, 9, 6)
    rodar(erp, dv)
    assert reservado(erp, "a2") == 1
    assert reservas(erp, "a2") == [
        (1, "Reserva pedido 1104"),
        (-1, "Reserva pedido 1104 saiu: Atendido → Em aberto"),
        (1, "Reserva pedido 1104"),
    ]
    assert eventos(erp, 1104)[-1]["efeito"] == "renasce"


def test_m544_desmarcar_retornar_vale_para_as_seguintes_e_nao_mexe_na_gravada(erp, cena):
    dv = cena
    dv.pedido(1105, "6")  # A
    dv.pedido(1106, "6", itens=(("a2", 1),))  # B
    rodar(erp, dv)
    dv.troca(1105, 6, 21)
    dv.troca(1105, 21, 15)  # cópia com Retornar
    rodar(erp, dv)
    assert reservado(erp, "a1") == 0
    gravado = [e for e in eventos(erp, 1105) if e["hist_id"]][-1]
    dv.marcar(21, 15, retornar=False)  # desmarca no quadro
    dv.troca(1106, 6, 21)
    dv.troca(1106, 21, 15)  # cópia vazia: continua
    rodar(erp, dv)
    assert reservado(erp, "a2") == 1
    # O refazer de A (segurado à força) dá "sai" de novo pela cópia dele: nada muda.
    segurar_agora(erp, 1105)
    r = rodar(erp, dv)
    assert r["refeitos"] == 1 and pendente(erp, 1105) is None
    assert reservado(erp, "a1") == 0 and len(reservas(erp, "a1")) == 2
    assert [e for e in eventos(erp, 1105) if e["hist_id"] == gravado["hist_id"]] == [gravado]
    # A correção (simulação) também: A sem reserva, B viva.
    d = desejado(erp, dv)
    assert (d["pedidos"][1105]["viva"], d["pedidos"][1106]["viva"]) == (False, True)


def test_m544_as_duas_marcadas_termina_com_1(erp, cena):
    dv = cena
    dv.marcar(6, 83957, retornar=True, lancar=True)
    dv.marcar(15, 83957, retornar=True, lancar=True)
    dv.pedido(1107, "6")
    rodar(erp, dv)
    dv.troca(1107, 6, 83957)  # com viva: Retornar e depois Lançar
    rodar(erp, dv)
    assert reservado(erp, "a1") == 1
    assert reservas(erp, "a1") == [
        (1, "Reserva pedido 1107"),
        (-1, "Reserva pedido 1107 saiu: Em aberto → Aguardando Devolução"),
        (1, "Reserva pedido 1107"),
    ]
    dv.pedido(1108, "15", itens=(("a2", 1),))
    dv.troca(1108, 15, 83957)  # sem viva: só o +1
    r = rodar(erp, dv)
    assert reservas(erp, "a2") == [(1, "Reserva pedido 1108")]
    assert r["listas"]["vivas_fora"] == []  # regra g: 83957 é destino de linha com Lançar
    dados = rp.relatorio_do_dia(erp, "2026-12-07", agora=T0)
    assert dados["vivas_fora"] == [] and "83957" in dados["vivas_permitidas"]


# --------------------------------------------------------------- as regras (puras)


def test_paridade_com_a_carga_da_m543():
    q = rp.quadro_de(QUADRO_M543)
    assert len(q) == 38
    assert sum(x.lancar for x in q.values()) == 3
    assert sum(x.retornar for x in q.values()) == 13
    assert sum(not x.lancar and not x.retornar for x in q.values()) == 22
    assert rp.efeito_da_troca(9, 6, q).acao == "nasce"  # (a)
    assert rp.efeito_da_troca(6, 83955, q).acao == "sai"  # (b)
    assert rp.efeito_da_troca(6, 21, q).acao == "nada"  # (c)
    assert q[("6", "9")].ativa is False and rp.efeito_da_troca(6, 9, q).acao == "sai"  # (d)
    assert rp.efeito_da_linha(False, False) == "nada"
    assert rp.efeito_da_linha(True, False) == "sai"
    assert rp.efeito_da_linha(False, True) == "nasce"
    assert rp.efeito_da_linha(True, True) == "nasce"  # Retornar e depois Lançar: termina com 1
    assert rp.vivas_ok(q) == {"6", "21", "83962"}
    assert rp.sem_lancar(q) is False


def test_regra_d_nova_pelo_menor_caminho_unico():
    q = rp.quadro_de(QUADRO_M543)
    e = rp.efeito_da_troca(9, 21, q)  # o exemplo do dono
    assert (e.acao, e.fonte, e.caminho) == ("nasce", "caminho", ("9", "6", "21"))
    e = rp.efeito_da_troca(12, 83953, q)
    assert (e.acao, e.caminho) == ("sai", ("12", "9", "6", "83953"))
    assert [p["efeito"] for p in e.passos] == ["nada", "nasce", "sai"]
    assert rp.texto_do_efeito("12", "83953", e, rp.NOMES) == (
        "Cancelado → Entregue (pelo quadro: Cancelado → Atendido → Em aberto → Entregue)"
    )
    e = rp.efeito_da_troca(15, 12, q)  # 15→21 (Inativa) →12, sem passar por Em aberto
    assert (e.acao, e.caminho) == ("sai", ("15", "21", "12"))
    e = rp.efeito_da_troca(84677, 83956, q)  # caminho único sem caixinha: continua sem alerta
    assert (e.acao, e.fonte, len(e.caminho)) == ("nada", "caminho", 4)
    e = rp.efeito_da_troca(6, 83957, q)  # 2 menores: continua + alerta
    assert (e.acao, e.fonte, len(e.caminhos)) == ("alerta", "sem_caminho", 2)
    assert len(rp.efeito_da_troca(21, 9, q).caminhos) == 3
    assert rp.efeito_da_troca(21, 83960, q).acao == "alerta"  # 2 menores, resultados diferentes
    e = rp.efeito_da_troca(12, 6, q)
    assert (e.acao, e.caminho) == ("nasce", ("12", "9", "6"))
    e = rp.efeito_da_troca(84686, 6, q)  # Golpe: fora do quadro, destino Em aberto
    assert (e.acao, e.fonte, e.caminhos) == ("nasce", "sem_caminho", ())
    assert rp.efeito_da_troca(84686, 83953, q).acao == "alerta"
    assert rp.caminho_unico(9, 21, q) == ["9", "6", "21"]
    assert rp.caminho_unico(6, 83957, q) is None
    # A linha do caminho com a caixinha mudada no quadro: o caminho usa o valor novo (15→21 sai,
    # 21→12 agora com Lançar: renasce).
    mudado = {**q, ("21", "12"): rp.Linha(False, True)}
    assert rp.efeito_da_troca(15, 12, mudado).acao == "nasce"


def test_regra_d_nos_118_pares_do_quadro():
    q = rp.quadro_de(QUADRO_M543)
    sits = sorted({x for par in q for x in par}, key=int)
    contagem = {"unico": 0, "alerta": 0, "nasce_sem_caminho": 0}
    for de in sits:
        for para in sits:
            if de == para or (de, para) in q:
                continue
            e = rp.efeito_da_troca(de, para, q)
            if e.fonte == "caminho":
                contagem["unico"] += 1
            elif e.acao == "alerta":
                contagem["alerta"] += 1
            else:
                contagem["nasce_sem_caminho"] += 1
    assert contagem == {"unico": 81, "alerta": 37, "nasce_sem_caminho": 0}


def test_autolaco_e_de_nulo():
    q = rp.quadro_de([*QUADRO_M543, {"de": 9, "para": 9, "retornar": True, "ativa": True}])
    assert rp.efeito_da_troca(9, 9, q).acao == "nada"  # D31: mesmo com linha X→X
    assert rp.efeito_da_troca(6, 6, q).fonte == "autolaco"
    assert rp.efeito_da_troca(None, 6, q).acao == "nasce"
    assert rp.efeito_da_troca(None, 15, q).acao == "nada"


def test_compor_a_troca_perdida_com_a_linha():
    nasce, sai, nada = rp.Efeito("nasce"), rp.Efeito("sai"), rp.Efeito("nada")
    alerta = rp.Efeito("alerta", fonte="sem_caminho")
    assert rp.compor([nasce, nada]).acao == "nasce"
    assert rp.compor([sai, nasce]).acao == "nasce"
    assert rp.compor([nasce, sai]).acao == "sai"
    assert rp.compor([nada]).acao == "nada"
    assert rp.compor([alerta]).acao == "alerta"
    final = rp.compor([sai, alerta])
    assert (final.acao, final.alerta) == ("sai", True)


def test_caixinhas_da_troca_copia_derivada_janela_e_sem_copia():
    def linha(para, acoes, quando="2026-12-07T08:00:00+00:00", de=6):
        return {"id": 1, "de": de, "para": para, "quando": quando, "acoes_previstas": acoes}

    nova = {"retornar_reserva": True, "lancar_reserva": False, "linha_ativa": False}
    c = rp.caixinhas_da_troca(linha(9, nova), MARCO)
    assert (c.retornar, c.lancar, c.linha_ativa, c.fonte) == (True, False, False, "copia")
    # Cópia antiga (antes da M-543): a regra derivada do que a linha guardou.
    c = rp.caixinhas_da_troca(linha(15, {"estornar_estoque": False, "lancar_estoque": True}), MARCO)
    assert (c.retornar, c.lancar, c.fonte, c.janela) == (True, False, "derivada", False)
    c = rp.caixinhas_da_troca(linha(6, {"estornar_estoque": True}, de=9), MARCO)
    assert (c.retornar, c.lancar) == (False, True)  # destino Em aberto vence
    c = rp.caixinhas_da_troca(linha(21, {"estornar_estoque": False, "lancar_estoque": False}), None)
    assert (c.retornar, c.lancar) == (False, False)
    # Janela 0585 → carga: chaves novas vazias antes do marco = ignoradas (derivada, nasce).
    vazia = {"retornar_reserva": False, "lancar_reserva": False, "estornar_estoque": True}
    antes = linha(6, vazia, quando="2026-12-07T07:30:00.123455+00:00", de=9)
    c = rp.caixinhas_da_troca(antes, MARCO)
    assert (c.lancar, c.fonte, c.janela) == (True, "derivada", True)
    depois = linha(6, vazia, quando="2026-12-07T07:30:00.123456+00:00", de=9)
    c = rp.caixinhas_da_troca(depois, MARCO)
    assert (c.lancar, c.fonte) == (False, "copia")
    assert rp.caixinhas_da_troca(depois, None).fonte == "derivada"  # sem marco: todas antigas
    # Sem cópia: JSON null, SQL NULL e o texto "null" chegam como None (quadro atual).
    assert rp.caixinhas_da_troca(linha(9, None), MARCO) is None
    assert rp.caixinhas_da_troca(linha(9, "null"), MARCO) is None
    q = rp.quadro_de(QUADRO_M543)
    e = rp.efeito_da_troca(6, 9, q, rp.caixinhas_da_troca(linha(9, None), MARCO))
    assert (e.acao, e.fonte) == ("sai", "quadro")


def test_replay_do_pedido_partida_regra_e_e_copia():
    q = rp.quadro_de(QUADRO_M543)
    antigo = {"situacao": "21", "criado_em": "2026-11-01T00:00:00+00:00"}
    novo = {"situacao": "21", "criado_em": "2026-12-05T00:00:00+00:00"}
    assert rp.replay_pedido(antigo, [], q, INICIO)["viva"] is True  # partida 21 de antes
    # 07/12/2026: criado depois do histórico e lido já em Em digitação parte vivo, como no Bling
    # (até então a regra e, D3, só deixava partir vivo em Em aberto).
    assert rp.replay_pedido(novo, [], q, INICIO)["viva"] is True
    fora = {"situacao": "15", "criado_em": "2026-12-05T00:00:00+00:00"}
    assert rp.replay_pedido(fora, [], q, INICIO)["viva"] is False  # fora de 6, 21 e 83962
    chegou_em_21 = [{"id": 9, "de": 21, "para": 83962, "quando": "2026-12-05T10:00:00+00:00"}]
    assert rp.replay_pedido(novo, chegou_em_21, q, INICIO, MARCO)["viva"] is True
    linhas = [
        {"id": 1, "de": 6, "para": 15, "quando": "2026-12-05T10:00:00+00:00"},
        {"id": 2, "de": 9, "para": 6, "quando": "2026-12-05T11:00:00+00:00"},
    ]
    r = rp.replay_pedido(novo, linhas, q, INICIO, MARCO)
    assert r["viva"] is True and r["perdidas"] == 1 and r["situacao"] == "6"
    perdida = r["linhas"][1]["perdida"]  # 15→9 pelo caminho único 15→83960→9 (sai)
    assert (perdida["efeito"], perdida["fonte"]) == ("sai", "caminho")
    assert perdida["caminho"]["caminho"] == ["15", "83960", "9"]
    assert [c["hist_id"] for c in r["caminhos"]] == [2]
    # A cópia de cada linha vence o quadro atual (a linha 6→15 gravada sem Retornar).
    sem_retornar = {
        "estornar_estoque": False,
        "lancar_estoque": True,
        "retornar_reserva": False,
        "lancar_reserva": False,
        "linha_ativa": True,
    }
    linhas = [
        {
            "id": 3,
            "de": 6,
            "para": 15,
            "quando": "2026-12-07T09:00:00+00:00",
            "acoes_previstas": sem_retornar,
        }
    ]
    em_aberto = {"situacao": "15", "criado_em": "2026-11-01T00:00:00+00:00"}
    r = rp.replay_pedido(em_aberto, linhas, q, INICIO, MARCO)
    assert r["viva"] is True and r["linhas"][0]["fonte"] == "copia"
    assert rp.replay_pedido(em_aberto, linhas, q, INICIO, None)["viva"] is False  # derivada


def test_a_regra_antiga_so_para_comparar():
    q, antigo = rp.quadro_de(QUADRO_M543), rp.quadro_antigo_de(QUADRO_M543)
    pedido = {"situacao": "6", "criado_em": "2026-12-05T00:00:00+00:00"}
    casos = [
        [(6, 21), (21, 15)],
        [(6, 83955), (83955, 9), (9, 6)],
        [(6, 21), (21, 6)],
        [(9, 21)],
    ]
    for trocas in casos:
        linhas = [
            {"id": i, "de": de, "para": para, "quando": f"2026-12-06T10:00:0{i}+00:00"}
            for i, (de, para) in enumerate(trocas, 1)
        ]
        nova = rp.replay_pedido(pedido, linhas, q, INICIO)["viva"]
        assert rp.replay_antigo(pedido, linhas, antigo, INICIO) == nova, trocas
    # Em aberto → Ag. Devolução sem linha: a antiga tirava; a nova continua (2 menores).
    linhas = [{"id": 1, "de": 6, "para": 83957, "quando": "2026-12-06T10:00:00+00:00"}]
    assert rp.replay_antigo(pedido, linhas, antigo, INICIO) is False
    assert rp.replay_pedido(pedido, linhas, q, INICIO)["viva"] is True


# --------------------------------------------------------------- a cópia das caixinhas no motor


def test_copia_antiga_e_janela_no_motor(erp, cena):
    dv = cena
    dv.pedido(1120, "9", criado_em="2026-12-05T00:00:00+00:00")
    vazia = {"retornar_reserva": False, "lancar_reserva": False, "estornar_estoque": True}
    dv.troca(1120, 9, 6, acoes=vazia, quando="2026-12-07T07:00:00+00:00")  # janela: nasce
    rodar(erp, dv)
    assert reservado(erp, "a1") == 1
    assert (eventos(erp, 1120)[-1]["fonte"], eventos(erp, 1120)[-1]["efeito"]) == (
        "derivada",
        "nasce",
    )
    dv.pedido(1121, "9", itens=(("a2", 1),), criado_em="2026-12-05T00:00:00+00:00")
    dv.troca(1121, 9, 6, acoes=vazia)  # a mesma cópia vazia depois do marco: vale (nada)
    rodar(erp, dv)
    assert reservado(erp, "a2") == 0 and eventos(erp, 1121)[-1]["fonte"] == "copia"
    dv.troca(1120, 6, 15, acoes=ANTIGA)  # cópia antiga com Lançar estoque: sai
    rodar(erp, dv)
    assert reservado(erp, "a1") == 0 and eventos(erp, 1120)[-1]["fonte"] == "derivada"


def test_sem_copia_decide_pelo_quadro_atual_e_inativa_com_copia(erp, cena):
    dv = cena
    dv.pedido(1122, "6")
    rodar(erp, dv)
    dv.troca(1122, 6, 9, acoes=None)  # Inativa antes da M-543 (JSON null): quadro atual, sai
    rodar(erp, dv)
    assert reservado(erp, "a1") == 0 and eventos(erp, 1122)[-1]["fonte"] == "quadro"
    dv.pedido(1123, "6", itens=(("a2", 1),))
    rodar(erp, dv)
    dv.troca(1123, 6, 9)  # Inativa depois da M-543: cópia com linha_ativa false
    rodar(erp, dv)
    ultimo = eventos(erp, 1123)[-1]
    assert reservado(erp, "a2") == 0 and ultimo["fonte"] == "copia"
    assert json.loads(ultimo["caixinhas"])["linha_ativa"] is False


def test_troca_perdida_e_acerto_usam_o_quadro_atual(erp, cena):
    dv = cena
    dv.pedido(1124, "6")
    rodar(erp, dv)
    dv.troca(1124, 6, 21)
    rodar(erp, dv)
    dv.marcar(21, 15, retornar=False)
    dv.pedidos[1124]["situacao"] = "15"  # sem linha: acerto em 15 min pelo quadro atual
    rodar(erp, dv, T0)
    rodar(erp, dv, T0 + timedelta(minutes=16))
    assert reservado(erp, "a1") == 1  # 21→15 sem Retornar agora: continua
    ultimo = eventos(erp, 1124)[-1]
    assert (ultimo["origem"], ultimo["fonte"], ultimo["efeito"]) == (
        "conferencia",
        "quadro",
        "nada",
    )


def test_lancar_em_destino_que_nao_e_em_aberto_e_a_regra_g(erp, cena):
    dv = cena
    dv.marcar(15, 83957, lancar=True)
    dv.pedido(1125, "15")
    dv.troca(1125, 15, 83957)
    r = rodar(erp, dv)
    assert reservado(erp, "a1") == 1 and r["listas"]["vivas_fora"] == []
    assert r["quadro"]["lancar_em"] == ["6", "83957"]
    dv.marcar(15, 83957, lancar=False)  # tirando a caixinha, a viva que ficou lá é listada
    r = rodar(erp, dv)
    assert [x["bling_id"] for x in r["listas"]["vivas_fora"]] == [1125]


def test_x_para_em_aberto_sem_lancar_nao_nasce_e_quadro_sem_lancar(erp, cena):
    dv = cena
    dv.marcar(83955, 6, lancar=False)
    dv.pedido(1126, "83955")
    dv.troca(1126, 83955, 6)  # a caixinha manda, não o destino
    rodar(erp, dv)
    rodar(erp, dv, T0 + timedelta(minutes=20))
    assert reservado(erp, "a1") == 0 and livro(erp, 1126) is None
    for linha in dv.quadro:
        linha["lancar"] = False
    dv.pedido(1127, "6", itens=(("a2", 1),))  # o pedido novo em Em aberto ainda nasce
    r = rodar(erp, dv, T0 + timedelta(minutes=21))
    assert r["avisos"] == [rp.QUADRO_SEM_LANCAR] and reservado(erp, "a2") == 1
    dados = rp.relatorio_do_dia(erp, "2026-12-07", agora=T0 + timedelta(minutes=22))
    assert dados["quadro_sem_lancar"] is True and rp.QUADRO_SEM_LANCAR in dados["texto"]
    leitura = dv.correcao()
    assert "grave a carga da M-543 antes" in " ".join(rp.motivos_da_leitura(leitura, MARCO))


# --------------------------------------------------------------- dobro, renascer e idempotência


def test_autolaco_6_6_nao_grava_e_21_6_renasce_com_saida_e_entrada(erp, cena):
    dv = cena
    dv.pedido(1010, "6", numero="1010")
    rodar(erp, dv)
    dv.troca(1010, 6, 6)
    rodar(erp, dv)
    assert reservado(erp, "a1") == 1 and len(reservas(erp, "a1")) == 1
    ultimo = eventos(erp, 1010)[-1]
    assert (ultimo["efeito"], ultimo["fonte"]) == ("nada", "autolaco")
    dv.troca(1010, 6, 21)
    dv.troca(1010, 21, 6)
    rodar(erp, dv)
    assert reservado(erp, "a1") == 1
    assert reservas(erp, "a1")[1:] == [
        (-1, "Reserva pedido 1010 saiu: Em digitação → Em aberto"),
        (1, "Reserva pedido 1010"),
    ]
    assert eventos(erp, 1010)[-1]["efeito"] == "renasce"


def test_6_6_sem_viva_continua_sem_reserva(erp, cena):
    dv = cena
    dv.pedido(1009, "6")
    rodar(erp, dv)
    dv.troca(1009, 6, 15)
    dv.troca(1009, 15, 6, acoes={"retornar_reserva": False, "lancar_reserva": False})
    dv.troca(1009, 6, 6)
    rodar(erp, dv)
    assert reservado(erp, "a1") == 0 and livro(erp, 1009)["estado"] == "saiu"


def test_a_mesma_linha_lida_de_novo_nao_aplica_duas_vezes(erp, cena):
    dv = cena
    dv.pedido(1011, "6")
    dv.troca(1011, 6, 21)
    rodar(erp, dv)
    rodar(erp, dv)  # a sobreposição de 500 lê a mesma linha
    assert reservado(erp, "a1") == 1 and len(reservas(erp, "a1")) == 1
    with erp.connection() as db:  # falha depois do commit e antes do cursor
        db.execute("UPDATE reserva_pedidos_meta SET cursor=0")
    r = rodar(erp, dv)
    assert r["comandos"] == 0 and reservado(erp, "a1") == 1


def test_a_sobreposicao_ja_feita_nao_toma_a_trava_do_saldo(erp, cena, monkeypatch):
    """Revisão (06/12): as linhas da sobreposição que já têm evento nesta gravação são puladas
    antes do `decidir` (sem trava do saldo nem BEGIN IMMEDIATE); a linha nova é decidida."""
    dv = cena
    dv.pedido(1012, "6")
    dv.troca(1012, 6, 21)
    dv.troca(1012, 21, 6)
    rodar(erp, dv)
    decididas = []
    original = rp._Rodada.decidir

    def decidir(self, bling_id, numero, passo, montar, **kw):
        decididas.append((passo, kw.get("desde_hist")))
        return original(self, bling_id, numero, passo, montar, **kw)

    monkeypatch.setattr(rp._Rodada, "decidir", decidir)
    nova = dv.troca(1012, 6, 15)
    r = rodar(erp, dv)
    assert [d for d in decididas if d[0] == "historico"] == [("historico", nova)]
    assert (r["ja_feitas"], r["linhas"]) == (2, 1)
    assert reservado(erp, "a1") == 0
    with erp.connection() as db:  # o cursor voltou: as linhas lidas de novo continuam puladas
        db.execute("UPDATE reserva_pedidos_meta SET cursor=0")
    decididas.clear()
    r = rodar(erp, dv)
    assert [d for d in decididas if d[0] == "historico"] == [] and r["ja_feitas"] == 3
    assert r["comandos"] == 0 and reservado(erp, "a1") == 0


def test_a_mesma_chave_da_operacao_devolve_replayed(erp, cena):
    payload = rp._payload(
        G,
        1012,
        "1012",
        "nasce",
        0,
        [{"codigo": "a1", "quantidade": 1}],
        {"origem": "novo", "de": None, "para": "6", "texto": "pedido novo em Em aberto"},
    )
    chave = rp._chave(G, 1012, 0, "nasce", "novo")
    primeiro = erp.command(chave, "stock.reserva.pedido", payload, actor=rp.ATOR)
    segundo = erp.command(chave, "stock.reserva.pedido", payload, actor=rp.ATOR)
    assert primeiro["efeito"] == "nasce" and segundo["replayed"] is True
    assert reservado(erp, "a1") == 1


def test_comandos_de_reserva_tem_sempre_fisico_zero(erp, cena):
    dv = cena
    dv.pedido(1013, "6", itens=(("a1", 2), ("a2", 1)))
    rodar(erp, dv)
    dv.troca(1013, 6, 15)
    rodar(erp, dv)
    with erp.connection() as db:
        fisicos = [
            Decimal(r[0])
            for r in db.execute(
                "SELECT m.physical_delta FROM movements m JOIN events e "
                "ON e.operation_key=m.operation_key WHERE e.kind LIKE 'stock.reserva.%'"
            )
        ]
    assert fisicos and all(f == 0 for f in fisicos)


# --------------------------------------------------------------- kits, itens e códigos


def test_kit_sai_das_pecas_do_nascer_mesmo_com_a_estrutura_trocada(erp, cena):
    for s in ("p1", "p2", "p3"):
        produto(erp, s, 4)
    kit(erp, "k1", ("p1", 1), ("p2", 1))
    dv = cena
    dv.pedido(1020, "6", itens=(("k1", 1),))
    rodar(erp, dv)
    estrutura(erp, "k1", ("p1", 1), ("p3", 1))
    dv.troca(1020, 6, 15)
    rodar(erp, dv)
    assert [reservado(erp, s) for s in ("p1", "p2", "p3")] == [0, 0, 0]
    assert reservas(erp, "p3") == []
    assert reservas(erp, "p2")[-1][0] == -1


def test_refaz_item_a_item_mantem_as_pecas_do_nascer(erp, cena):
    for s in ("p1", "p2", "p3", "dg054.ci", "dg054.sp"):
        produto(erp, s, 4)
    kit(erp, "k1", ("p1", 1), ("p2", 1))
    dv = cena
    dv.pedido(1021, "6", itens=(("k1", 1), ("dg054.ci", 1)), numero="312854")
    rodar(erp, dv)
    estrutura(erp, "k1", ("p1", 1), ("p3", 1))
    dv.itens(1021, ("k1", 1), ("dg054.sp", 1))  # a Prioridade troca a tag
    r = rodar(erp, dv)
    assert r["itens"] == 1
    assert reservas(erp, "dg054.ci")[-1] == (
        -1,
        "Reserva pedido 312854 saiu: dg054.ci → dg054.sp",
    )
    assert reservas(erp, "dg054.sp") == [(1, "Reserva pedido 312854")]
    assert pecas(erp, 1021) == {"dg054.sp": "1", "p1": "1", "p2": "1"}
    assert len(reservas(erp, "p1")) == 1 and reservas(erp, "p3") == []
    rodar(erp, dv)  # sem mudança: nada
    assert len(reservas(erp, "dg054.sp")) == 1


def test_itens_de_pedido_sem_reserva_viva_mudando_nao_fazem_nada(erp, cena):
    dv = cena
    dv.pedido(1022, "6")
    rodar(erp, dv)
    dv.troca(1022, 6, 15)
    rodar(erp, dv)
    antes = reservas(erp, "a2")
    dv.itens(1022, ("a2", 3))
    rodar(erp, dv)
    assert reservas(erp, "a2") == antes == [] and reservado(erp, "a2") == 0


def test_codigo_inexistente_vai_para_a_lista_e_reserva_quando_passa_a_existir(erp, cena):
    dv = cena
    dv.pedido(1023, "6", itens=(("x404", 1), ("a1", 1)))
    rodar(erp, dv)
    item = livro(erp, 1023)["itens"][0]
    assert item["resultado"] == "nao_encontrado"
    assert pecas(erp, 1023) == {"a1": "1"}
    produto(erp, "x404", 1)
    r = rodar(erp, dv)
    assert r["itens"] == 1 and reservado(erp, "x404") == 1
    assert len(reservas(erp, "a1")) == 1  # o item que já reservava não mexe
    assert eventos(erp, 1023)[-1]["origem"] == "codigo"


def test_maiuscula_diferente_nao_casa_e_da_a_dica(erp, cena):
    dv = cena
    dv.pedido(1024, "6", itens=(("A1", 1),))
    rodar(erp, dv)
    item = livro(erp, 1024)["itens"][0]
    assert (item["resultado"], item["dica"]) == ("nao_encontrado", "a1")
    assert reservado(erp, "a1") == 0


def test_quantidade_zero_ignora_so_o_item(erp, cena):
    dv = cena
    dv.pedido(1025, "6", itens=(("a1", 0), ("a2", 1), ("a1", None)))
    rodar(erp, dv)
    itens = livro(erp, 1025)["itens"]
    assert [i["resultado"] for i in itens] == ["quantidade", "pecas", "quantidade"]
    assert reservado(erp, "a1") == 0 and reservado(erp, "a2") == 1


def test_mesma_peca_duas_vezes_no_pedido_vira_uma_linha_somada(erp, cena):
    for s in ("a075", "b1"):
        produto(erp, s, 9)
    kit(erp, "m1", ("b1", 1), ("a075", 1))
    dv = cena
    dv.pedido(1026, "6", itens=(("m1", 2), ("a075", 1)))
    rodar(erp, dv)
    assert pecas(erp, 1026) == {"a075": "3", "b1": "2"}
    assert reservas(erp, "a075") == [(3, "Reserva pedido 1026")]


def test_peca_em_conferencia_nao_reserva_e_liberar_nunca_e_barrado(erp, cena):
    produto(erp, "p9", 3)

    def origem(estado):
        with erp.connection() as db:
            db.execute(
                "INSERT OR REPLACE INTO catalog_origin VALUES (?,?)",
                (
                    "p9",
                    json.dumps({"catalog_state": estado, "stock_state": "known", "sellable": True}),
                ),
            )

    origem("review")
    dv = cena
    dv.pedido(1027, "6", itens=(("p9", 1),))
    rodar(erp, dv)
    assert livro(erp, 1027)["itens"][0]["resultado"] == "conferencia"
    assert reservado(erp, "p9") == 0
    origem("ready")
    rodar(erp, dv)
    assert reservado(erp, "p9") == 1
    origem("review")  # a peça viva entra em conferência: o sair tira mesmo assim
    dv.troca(1027, 6, 15)
    rodar(erp, dv)
    assert reservado(erp, "p9") == 0 and pendente(erp, 1027) is None


def test_tag_trocada_no_erp_leva_a_reserva_junto(erp, cena):
    produto(erp, "c100", 3)
    dv = cena
    dv.pedido(1028, "6", itens=(("c100", 1),))
    rodar(erp, dv)
    feito = erp.command(
        str(uuid4()), "product.retag", {"skus": ["c100"], "tag": "us", "tags": TAGS}
    )
    assert feito["ok"] == 1
    assert pecas(erp, 1028) == {"c100.us": "1"} and reservado(erp, "c100.us") == 1
    dv.troca(1028, 6, 15)
    rodar(erp, dv)
    assert reservado(erp, "c100.us") == 0
    assert reservas(erp, "c100.us")[-1] == (
        -1,
        "Reserva pedido 1028 saiu: Em aberto → Em andamento",
    )
    dv.pedido(1029, "6", itens=(("c100", 1),))  # pedido novo com o código antigo
    rodar(erp, dv)
    assert livro(erp, 1029)["itens"][0]["resultado"] == "nao_encontrado"


def test_tag_trocada_no_erp_e_depois_os_itens_mudam_nao_dobra_nem_prende(erp, cena):
    """Revisão (06/12): a troca de tag leva também a peça guardada no JSON dos itens do livro; o
    refazer item a item depois dela tira e põe no código novo (nunca no antigo, que não existe)."""

    def invariante():
        with erp.connection() as db:
            return rp.invariante(db)

    produto(erp, "c100", 3)
    produto(erp, "c200", 3)
    dv = cena
    dv.pedido(1150, "6", itens=(("c100", 1), ("a2", 1)))
    dv.pedido(1151, "6", itens=(("c200", 1), ("a2", 1)))
    rodar(erp, dv)
    for sku in ("c100", "c200"):
        erp.command(str(uuid4()), "product.retag", {"skus": [sku], "tag": "us", "tags": TAGS})
    assert livro(erp, 1150)["itens"][0] == {
        "codigo": "c100",  # o código do item é o do Bling (fica como foi vendido)
        "quantidade": "1",
        "tipo": "simples",
        "resultado": "pecas",
        "pecas": [{"sku": "c100.us", "quantidade": "1"}],
    }
    # a) a Prioridade passa o item do pedido para o código novo: sai e entra no mesmo, sem dobrar
    dv.itens(1150, ("c100.us", 1), ("a2", 1))
    # b) outro item do pedido muda: o item com o código antigo fica com a peça nova
    dv.itens(1151, ("c200", 1))
    rodar(erp, dv)
    assert pecas(erp, 1150) == {"a2": "1", "c100.us": "1"} and reservado(erp, "c100.us") == 1
    assert pecas(erp, 1151) == {"c200.us": "1"} and reservado(erp, "c200.us") == 1
    assert reservas(erp, "c100.us")[-2:] == [
        (-1, "Reserva pedido 1150 saiu: c100 → c100.us"),
        (1, "Reserva pedido 1150"),
    ]
    assert invariante() == []
    dv.troca(1150, 6, 15)
    dv.troca(1151, 6, 15)
    rodar(erp, dv)
    assert reservado(erp, "c100.us") == 0 and reservado(erp, "c200.us") == 0
    assert reservado(erp, "a2") == 0 and invariante() == []


class _Anotada:
    """A conexão do ERP anotando cada consulta (sql, parâmetros)."""

    def __init__(self, db):
        self.db, self.feitas = db, []

    def execute(self, sql, params=()):
        self.feitas.append((sql, params))
        return self.db.execute(sql, params)


def test_troca_de_codigo_acha_os_pedidos_pelo_indice_das_pecas(erp, cena, monkeypatch):
    """Revisão (06/12): na troca de código (move_code: até 200 códigos numa transação de escrita),
    os pedidos com a peça são achados pelo índice de reserva_pedidos_pecas (que o laço das tabelas
    com `sku` já passou para o código novo), sem varrer o JSON do livro inteiro; o resultado é o
    mesmo."""
    original, planos = rp.trocar_codigo, []

    def anotando(db, old, new):
        anotada = _Anotada(db)
        mudou = original(anotada, old, new)
        for sql, params in anotada.feitas:
            if sql.lstrip().upper().startswith("SELECT"):
                planos.extend(r[3] for r in db.execute("EXPLAIN QUERY PLAN " + sql, params))
        return mudou

    produto(erp, "c300", 3)
    dv = cena
    dv.pedido(1152, "6", itens=(("c300", 1), ("a2", 1)))
    dv.pedido(1153, "6", itens=(("a2", 1),))
    rodar(erp, dv)
    monkeypatch.setattr(rp, "trocar_codigo", anotando)
    erp.command(str(uuid4()), "product.retag", {"skus": ["c300"], "tag": "us", "tags": TAGS})
    assert livro(erp, 1152)["itens"][0]["pecas"] == [{"sku": "c300.us", "quantidade": "1"}]
    assert livro(erp, 1153)["itens"][0]["pecas"] == [{"sku": "a2", "quantidade": "1"}]
    assert pecas(erp, 1152) == {"a2": "1", "c300.us": "1"} and reservado(erp, "c300.us") == 1
    assert planos and not [p for p in planos if p.startswith("SCAN")], planos
    assert any("reserva_pedidos_pecas_sku" in p for p in planos), planos


# --------------------------------------------------------------- troca perdida e acerto


def test_troca_perdida_no_historico_e_aplicada_antes_da_linha(erp, cena):
    dv = cena
    dv.pedido(1030, "6")
    rodar(erp, dv)
    assert reservado(erp, "a1") == 1
    dv.troca(1030, 15, 83953)  # a 6→15 se perdeu (disjuntor)
    rodar(erp, dv)
    assert reservado(erp, "a1") == 0
    motivo = reservas(erp, "a1")[-1][1]
    assert motivo == (
        "Reserva pedido 1030 saiu: Em aberto → Entregue (troca perdida: Em aberto → Em andamento,"
        " achada em Em andamento → Entregue)"
    )
    ultimo = eventos(erp, 1030)[-1]
    perdida = json.loads(ultimo["perdida"])
    assert (perdida["de"], perdida["efeito"], perdida["fonte"]) == ("6", "sai", "quadro")
    assert ultimo["efeito"] == "sai"


def test_troca_perdida_sem_livro_pelo_anterior_do_historico(erp, cena):
    dv = cena
    dv.pedido(1031, "15")
    dv.troca(1031, 15, 9)
    dv.troca(1031, 21, 83953)  # perdida 9→21 = 9→6→21: viva; depois 21→83953 sem caixinha
    r = rodar(erp, dv)
    assert reservado(erp, "a1") == 1
    assert [x["bling_id"] for x in r["listas"]["vivas_fora"]] == [1031]


def test_regra_d_com_o_caminho_no_motivo_e_no_evento(erp, cena):
    dv = cena
    dv.pedido(1032, "9", criado_em="2026-12-05T00:00:00+00:00")
    dv.troca(1032, 9, 21)  # o exemplo do dono: Atendido → Em digitação = 9→6→21, viva
    rodar(erp, dv)
    assert reservado(erp, "a1") == 1
    ultimo = eventos(erp, 1032)[-1]
    caminho = json.loads(ultimo["caminho"])
    assert (ultimo["fonte"], caminho["caminho"]) == ("caminho", ["9", "6", "21"])
    assert [p["efeito"] for p in caminho["passos"]] == ["nasce", "nada"]
    dv.troca(1032, 21, 9)  # 3 menores: continua + alerta
    rodar(erp, dv)
    dv.troca(1032, 9, 12, acoes=None)  # sem linha: 9→6→12, sai, com o caminho no motivo
    rodar(erp, dv)
    assert reservado(erp, "a1") == 0
    assert "(pelo quadro: Atendido → Em aberto → Cancelado)" in reservas(erp, "a1")[-1][1]
    agora = datetime.now(UTC)  # os eventos têm a hora de verdade (erp.now)
    dados = rp.relatorio_do_dia(erp, agora.date().isoformat(), agora=agora)
    assert [x["bling_id"] for x in dados["trocas_caminho"]] == [1032, 1032]
    assert [x["bling_id"] for x in dados["trocas_alerta"]] == [1032]


def test_regra_d_sem_caminho_unico_continua_e_alerta(erp, cena):
    dv = cena
    dv.pedido(1034, "21", criado_em="2026-11-01T00:00:00+00:00")
    dv.troca(1034, 21, 6)
    rodar(erp, dv)
    assert reservado(erp, "a1") == 1
    dv.troca(1034, 6, 83957)  # 2 menores (antes: saía): continua + alerta
    r = rodar(erp, dv)
    assert reservado(erp, "a1") == 1
    assert livro(erp, 1034)["alerta"].startswith("fora do quadro: Em aberto → Aguardando Devolução")
    assert eventos(erp, 1034)[-1]["efeito"] == "alerta"
    assert [a["bling_id"] for a in r["listas"]["alertas"]] == [1034]
    dv.pedido(1035, "84677", itens=(("a2", 1),))
    dv.troca(1035, 84677, 83956)  # Manutenção → Perdimento: caminho único sem caixinha
    rodar(erp, dv)
    ultimo = eventos(erp, 1035)[-1]
    assert (ultimo["efeito"], ultimo["fonte"]) == ("nada", "caminho")


def test_inativa_com_caixinha_sai_e_sem_viva_nao_mexe(erp, cena):
    dv = cena
    dv.pedido(1036, "6")
    rodar(erp, dv)
    dv.troca(1036, 6, 9)  # Inativa, Retornar
    rodar(erp, dv)
    assert reservado(erp, "a1") == 0
    dv.pedido(1037, "15")
    dv.troca(1037, 15, 21)  # Inativa, Retornar, sem viva
    rodar(erp, dv)
    assert reservado(erp, "a1") == 0 and eventos(erp, 1037)[-1]["efeito"] == "sem_viva"


def test_pedido_novo_ja_em_digitacao_reserva_como_no_bling(erp, cena):
    """07/12/2026 (Marco: "corrige as reservas"): 312983 e 312988 chegaram ao DaVinci já em Em
    digitação, sem troca no histórico; o Bling segurava o estoque deles e aqui não nascia nada (a
    regra e, D3, só fazia nascer em Em aberto): o Disponível saía 1 acima do Bling."""
    dv = cena
    dv.pedido(1040, "21")  # novo já em Em digitação, sem linha no histórico
    rodar(erp, dv)
    linha = livro(erp, 1040)
    assert reservado(erp, "a1") == 1 and linha["estado"] == "viva"
    assert (linha["nasceu_origem"], linha["situacao"]) == ("novo", "21")
    assert linha["nasceu_troca"] == "pedido novo já em Em digitação"
    rodar(erp, dv)  # a rodada seguinte não nasce de novo
    assert reservado(erp, "a1") == 1
    dv.troca(1040, 21, 6)  # volta para Em aberto: continua 1, nunca em dobro
    rodar(erp, dv)
    assert reservado(erp, "a1") == 1
    dv.pedido(1042, "15")  # novo fora de Em aberto, Em digitação e Verificar Cancelamento
    rodar(erp, dv)
    assert reservado(erp, "a1") == 1 and livro(erp, 1042) is None
    dv.pedido(1043, "21", itens=(("a2", 2),))
    dv.troca(1043, 21, 12)  # 1ª linha de pedido não visto, já em digitação: nasce e sai
    rodar(erp, dv)
    assert reservado(erp, "a2") == 0 and livro(erp, 1043) is None
    dv.pedido(1044, "21", itens=(("a2", 3),))
    dv.troca(1044, 21, 83953)  # 1ª linha de pedido não visto, sem caixinha: nasceu em digitação
    rodar(erp, dv)
    assert reservado(erp, "a2") == 3 and livro(erp, 1044)["nasceu_origem"] == "novo"
    dv.pedido(1041, "6", itens=(("a2", 1),))
    dv.troca(1041, 6, 21)  # 1ª linha de pedido não visto: nasceu em Em aberto
    rodar(erp, dv)
    assert reservado(erp, "a2") == 4 and livro(erp, 1041)["nasceu_origem"] == "novo"


def test_acerto_pela_situacao_do_davinci_em_15_minutos(erp, cena):
    dv = cena
    dv.pedido(1050, "6")
    rodar(erp, dv)
    dv.troca(1050, 6, 9)
    rodar(erp, dv)
    assert reservado(erp, "a1") == 0
    dv.pedidos[1050]["situacao"] = "6"  # a 9→6 da Margem pulada pelo disjuntor
    rodar(erp, dv, T0)
    rodar(erp, dv, T0 + timedelta(minutes=10))
    assert reservado(erp, "a1") == 0
    r = rodar(erp, dv, T0 + timedelta(minutes=16))
    assert r["acertos"] == 1 and reservado(erp, "a1") == 1
    ultimo = eventos(erp, 1050)[-1]
    assert (ultimo["origem"], ultimo["efeito"]) == ("conferencia", "nasce")
    rodar(erp, dv, T0 + timedelta(minutes=40))
    assert len(reservas(erp, "a1")) == 3
    with erp.connection() as db:
        assert not db.execute("SELECT 1 FROM reserva_pedidos_divergencias").fetchone()


def test_acerto_tira_a_reserva_de_quem_saiu_de_em_aberto_sem_linha(erp, cena):
    dv = cena
    dv.pedido(1051, "6")
    rodar(erp, dv)
    dv.pedidos[1051]["situacao"] = "15"  # UPDATE direto da NF (sem linha no histórico)
    rodar(erp, dv, T0)
    assert reservado(erp, "a1") == 1
    rodar(erp, dv, T0 + timedelta(minutes=15, seconds=1))
    assert reservado(erp, "a1") == 0
    assert "pela situação do DaVinci" in reservas(erp, "a1")[-1][1]


def test_linha_que_chega_antes_dos_15_minutos_decide(erp, cena):
    dv = cena
    dv.pedido(1052, "6")
    rodar(erp, dv)
    dv.pedidos[1052]["situacao"] = "15"
    rodar(erp, dv, T0)
    dv.troca(1052, 6, 15)
    rodar(erp, dv, T0 + timedelta(minutes=5))
    rodar(erp, dv, T0 + timedelta(minutes=20))
    assert reservado(erp, "a1") == 0
    assert [e["origem"] for e in eventos(erp, 1052)] == ["novo", "historico"]


def test_sem_situacao_e_sumido_com_reserva_viva_vao_para_a_lista(erp, cena):
    """07/12/2026 (M-592): o excluído agora solta (test_m592_*); sem situação no espelho e sumido há
    menos de 24 h só vão para a lista."""
    dv = cena
    dv.pedido(1053, "6")
    rodar(erp, dv)
    dv.pedidos[1053]["situacao"] = None
    r = rodar(erp, dv, T0 + timedelta(hours=1))
    assert reservado(erp, "a1") == 1 and r["listas"]["excluidos"] == [1053]
    del dv.pedidos[1053]
    r = rodar(erp, dv, T0 + timedelta(hours=2))
    assert reservado(erp, "a1") == 1 and r["listas"]["sumidos"] == [1053]


# --------------------------------------------------------------- falha e refazer (D14)


def test_falha_segura_o_pedido_e_o_replay_refaz_pelo_historico_inteiro(erp, cena, monkeypatch):
    dv = cena
    dv.pedido(1060, "6")
    rodar(erp, dv)
    dv.troca(1060, 6, 9)
    rodar(erp, dv)
    assert reservado(erp, "a1") == 0
    original, falhas = erp.move, {"n": 1}

    def move(*args, **kwargs):
        if falhas["n"] and args[5] > 0:
            falhas["n"] -= 1
            raise ERPError("teste", "falha de teste")
        return original(*args, **kwargs)

    monkeypatch.setattr(erp, "move", move)
    dv.troca(1060, 9, 6)
    dv.troca(1060, 6, 21)
    dv.troca(1060, 21, 15)
    dv.pedido(1061, "6", itens=(("a2", 1),))  # outro pedido segue
    r = rodar(erp, dv, T0)
    assert r["segurados"] == 1 and r["seguradas_puladas"] == 2
    assert reservado(erp, "a1") == 0 and reservado(erp, "a2") == 1
    assert meta(erp)["cursor"] == 4
    p = pendente(erp, 1060)
    assert (p["tentativas"], p["desde_hist"], p["passo"]) == (1, 2, "historico")
    rodar(erp, dv, T0 + timedelta(seconds=30))  # ainda não venceu
    assert pendente(erp, 1060)["tentativas"] == 1
    r = rodar(erp, dv, T0 + timedelta(seconds=61))
    assert r["refeitos"] == 1 and pendente(erp, 1060) is None
    assert reservado(erp, "a1") == 0 and len(reservas(erp, "a1")) == 2
    replay = [e["hist_id"] for e in eventos(erp, 1060) if e["efeito"] == "replay"]
    assert replay == [2, 3, 4]


def test_falha_sem_limite_espera_dobrando_ate_uma_hora_e_entra_no_relatorio(erp, cena, monkeypatch):
    dv = cena
    original = erp.move

    def move(*args, **kwargs):
        if args[2] == "a2":
            raise ERPError("teste", "falha de teste")
        return original(*args, **kwargs)

    monkeypatch.setattr(erp, "move", move)
    dv.pedido(1062, "6", itens=(("a2", 1),))
    agora, esperas = T0, []
    for _ in range(8):
        rodar(erp, dv, agora)
        p = pendente(erp, 1062)
        proxima = datetime.fromisoformat(p["proxima_em"])
        esperas.append(int((proxima - agora).total_seconds()))
        agora = proxima
    assert esperas == [60, 120, 240, 480, 960, 1920, 3600, 3600]
    assert pendente(erp, 1062)["tentativas"] == 8
    dados = rp.relatorio_do_dia(erp, "2026-12-07", agora=agora)
    assert [x["bling_id"] for x in dados["esperando_refazer"]] == [1062]
    assert "1 pedidos esperando refazer" in dados["texto"]
    assert rp.refazer_agora(erp, agora) == 1
    monkeypatch.setattr(erp, "move", original)
    rodar(erp, dv, agora)
    assert pendente(erp, 1062) is None and reservado(erp, "a2") == 1


def test_pedido_sem_livro_segurado_duas_vezes_nao_esbarra_na_chave(erp, cena):
    dv = cena
    dv.pedido(1063, "15")
    dv.troca(1063, 15, 83953)
    rodar(erp, dv)
    segurar_agora(erp, 1063)
    assert rodar(erp, dv)["refeitos"] == 1
    dv.troca(1063, 83953, 83957)
    rodar(erp, dv)
    segurar_agora(erp, 1063, agora=T0 + timedelta(minutes=1))
    r = rodar(erp, dv, T0 + timedelta(minutes=1))
    assert r["refeitos"] == 1 and pendente(erp, 1063) is None


# --------------------------------------------------------------- a chave e as travas


def test_chave_desligada_ou_pausada_nao_faz_nada(erp):
    produto(erp, "a1", 5)
    dv = Davinci()
    dv.pedido(1070, "6")
    assert rodar(erp, dv) == {"em": iso(T0), "estado": "desligada"}
    assert dv.leituras == [] and eventos(erp) == []
    ligar(erp)
    with erp.connection() as db:
        db.execute("UPDATE reserva_pedidos_meta SET estado='pausada'")
    assert rodar(erp, dv)["estado"] == "pausada"
    assert dv.leituras == [] and reservado(erp, "a1") == 0 and meta(erp)["cursor"] == 0
    payload = rp._payload(G, 1070, "1070", "nasce", 0, [], {"origem": "novo", "para": "6"})
    with pytest.raises(ERPError) as recusa:
        erp.command("x1", "stock.reserva.pedido", payload)
    assert recusa.value.code == "reserva_desligada"
    with erp.connection() as db:
        db.execute("UPDATE reserva_pedidos_meta SET estado='ligada'")
    outra = {**payload, "gravacao": "outra"}
    with pytest.raises(ERPError) as recusa:
        erp.command("x2", "stock.reserva.pedido", outra)
    assert recusa.value.code == "reserva_desligada"


def test_leitura_sem_as_caixinhas_da_m543_nao_decide_nada(erp, cena):
    dv = cena
    dv.pedido(1074, "6")
    dv._quadro = lambda: []
    with pytest.raises(ERPError):
        rodar(erp, dv)
    dv._quadro = lambda: [{"de": 6, "para": 9, "ee": False, "le": True, "ativa": False}]
    with pytest.raises(ERPError) as recusa:
        rodar(erp, dv)
    assert "M-543" in recusa.value.message
    assert reservado(erp, "a1") == 0 and eventos(erp) == [] and meta(erp)["cursor"] == 0


def test_duas_rodadas_ao_mesmo_tempo_a_segunda_pula(erp, cena):
    dv = cena
    dv.pedido(1071, "6")
    with rp.trava_da_rodada(erp):
        assert rodar(erp, dv)["estado"] == "ocupada"
    assert dv.leituras == [] and reservado(erp, "a1") == 0
    with rp.trava_da_rodada(erp), pytest.raises(rp.RodadaOcupadaError):
        with rp.trava_da_rodada(erp, esperar=0.1):
            pass


def test_desfazer_no_meio_da_rodada_nao_e_religado_pelo_fim_dela(erp, cena):
    dv = cena
    dv.pedido(1072, "6")
    dv.troca(1072, 6, 21)

    def desfaz():
        with erp.connection() as db:
            db.execute("UPDATE reserva_pedidos_meta SET estado='desligada'")

    dv.antes_de_responder = desfaz
    rodar(erp, dv)
    m = meta(erp)
    assert m["estado"] == "desligada" and m["cursor"] == 0 and reservado(erp, "a1") == 0


def test_loja_trocada_para_o_erp_nao_pausa_mais_o_motor(erp, cena):
    """Era a D10 (pausar: a venda da loja reservava sozinha). Desde pedido_estoque.py o pedido
    próprio não reserva com o motor ligado; pausado, ninguém reservava (07/12/2026)."""
    with erp.connection() as db:
        colunas = [r[1] for r in db.execute("PRAGMA table_info(ingest_accounts)")]
        valores = {"channel": "ml", "store": "c", "enabled": 1, "authority": "own", "failures": 0}
        db.execute(
            f"INSERT INTO ingest_accounts({','.join(colunas)}) "  # noqa: S608
            f"VALUES ({','.join('?' * len(colunas))})",
            [valores.get(c, "2026-12-07") for c in colunas],
        )
    dv = cena
    dv.pedido(1073, "6")
    r = rodar(erp, dv)
    assert r["estado"] == "ligada" and "pausada" not in r
    assert meta(erp)["estado"] == "ligada" and reservado(erp, "a1") == 1


def test_comando_de_reserva_nunca_pela_porta_http(tmp_path):
    from fastapi.testclient import TestClient

    from app.erp_local.api import create_app

    with TestClient(create_app(tmp_path / "api.sqlite3"), base_url="http://127.0.0.1:8765") as c:
        for kind in rp.COMMANDS:
            r = c.post(
                "/api/erp-local/commands",
                json={"operation_key": str(uuid4()), "kind": kind, "payload": {}},
                headers={"X-ERP-Local": "1"},
            )
            assert (r.status_code, r.json()["code"]) == (403, "comando_interno"), kind


# --------------------------------------------------------------- Disponível negativo e release


def test_disponivel_negativo_e_o_release_sem_achado(erp, cena):
    produto(erp, "z0", 0)
    dv = cena
    dv.pedido(1080, "6", itens=(("z0", 1),))
    rodar(erp, dv)
    produto_z = next(p for p in erp.snapshot()["products"] if p["sku"] == "z0")
    geral = next(b for b in produto_z["balances"] if b["depot"] == "geral")
    assert (geral["physical"], geral["reserved"], geral["available"]) == ("0", "1", "-1")
    achados = set(release.inspect_database(erp.database)["issues"])
    assert (
        not {"negative_reservation", "stock_ledger_mismatch", "reserva_pedidos_mismatch"} & achados
    )
    with erp.connection() as db:
        db.execute("DELETE FROM reserva_pedidos_pecas WHERE sku='z0'")
    assert "reserva_pedidos_mismatch" in release.inspect_database(erp.database)["issues"]


def test_release_sem_achado_com_a_chave_desligada(erp):
    with erp.connection() as db:
        db.execute(
            "INSERT INTO reserva_pedidos(bling_id,numero,estado,itens,atualizado_em) "
            "VALUES (1,'1','viva','[]','x')"
        )
        db.execute("INSERT INTO reserva_pedidos_pecas VALUES (1,'demo.fone','9')")
    assert "reserva_pedidos_mismatch" not in release.inspect_database(erp.database)["issues"]
    ligar(erp)
    assert "reserva_pedidos_mismatch" in release.inspect_database(erp.database)["issues"]


# --------------------------------------------------------------- relatório do dia


def test_relatorio_do_dia_sai_uma_vez_depois_das_10h50(erp, cena):
    produto(erp, "z1", 0)
    dv = cena
    dv.pedido(1090, "6", itens=(("a1", 2), ("z1", 1), ("x9", 1)))
    rodar(erp, dv)
    with erp.connection() as db:
        db.execute(
            "UPDATE reserva_pedidos_copia_m540 SET antes=? WHERE gravacao=?",
            (json.dumps({"a1": ["5", "4"]}), G),
        )
    assert rodar(erp, dv, T0 + timedelta(hours=1, minutes=49)).get("relatorio") is None
    r = rodar(erp, dv, T0 + timedelta(hours=1, minutes=51))
    assert r["relatorio"]["dia"] == "2026-12-07"
    assert rodar(erp, dv, T0 + timedelta(hours=2)).get("relatorio") is None
    with erp.connection() as db:
        estado, dados = rp.relatorio_guardado(db, "2026-12-07")
    assert estado == "ligada"
    assert dados["reservado"]["antes"] == "4" and dados["reservado"]["depois"] == "3"
    assert {m["codigo"] for m in dados["mudaram"]} == {"a1", "z1"}
    assert [n["codigo"] for n in dados["nao_encontrados"]] == ["x9"]
    assert [d["codigo"] for d in dados["disponivel_negativo"]] == ["z1"]
    assert dados["por_situacao"]["6"]["pedidos"] == 1
    assert dados["vivas_permitidas"] == ["6", "21", "83962"]
    assert dados["quadro"]["lancar"] == 3 and dados["quadro_sem_lancar"] is False
    assert dados["texto"].startswith("Reserva pelos pedidos (ERP) 07/12: Reservado 4 → 3")
    arquivo = erp.database.parent / "reserva-pedidos-2026-12-07.json"
    assert json.loads(arquivo.read_text(encoding="utf-8"))["dia"] == "2026-12-07"
    # No dia seguinte o "antes" é a foto deste.
    amanha = rp.relatorio_do_dia(erp, "2026-12-08", agora=T0 + timedelta(days=1, hours=2))
    assert amanha["reservado"]["antes"] == "3" and amanha["mudaram_total"] == 0


def test_relatorio_com_a_chave_pausada_e_nada_com_ela_desligada(erp, cena):
    with erp.connection() as db:
        db.execute("UPDATE reserva_pedidos_meta SET estado='pausada'")
    r = rodar(erp, cena, T0 + timedelta(hours=2))
    assert "motor pausado desde" in r["relatorio"]["texto"]
    with erp.connection() as db:
        db.execute("UPDATE reserva_pedidos_meta SET estado='desligada',relatorio_dia=NULL")
    assert rp.relatorio_do_dia(erp, "2026-12-09") is None


# --------------------------------------------------------------- a API da correção (parte B)


def test_ler_a_carga_da_m543_e_os_motivos_da_leitura():
    perguntas = []

    def leitor(colunas, copia, marco):
        def reader(sql):
            perguntas.append(sql)
            if "information_schema" in sql:
                return {"colunas": colunas, "copia": copia}
            return {"marco": marco, "linhas": 38, "sem_marco": 0, "desfeita": False}

        return reader

    carga = rp.ler_carga_m543(leitor(True, True, MARCO), "davinci")
    assert carga["marco"] == "2026-12-07T07:30:00.123456+00:00" and carga["linhas"] == 38
    assert len(perguntas) == 2 and rp.COPIA_M543 in perguntas[1]
    perguntas.clear()
    carga = rp.ler_carga_m543(leitor(False, False, None), "davinci")
    assert (carga["colunas"], carga["copia"], carga["marco"]) == (False, False, None)
    assert len(perguntas) == 1
    leitura = Davinci().correcao()
    assert rp.motivos_da_leitura(leitura, MARCO) == []
    assert rp.motivos_da_leitura(leitura, MARCO, colunas=False) == [
        "o quadro não tem Retornar/Lançar reserva: publique a M-543 antes"
    ]
    assert "falta o marco" in rp.motivos_da_leitura(leitura, None)[0]
    assert "depois desta leitura" in rp.motivos_da_leitura(leitura, "2026-12-08T00:00:00Z")[0]


def test_correcao_grava_substitui_o_parado_e_desfaz(erp, monkeypatch):
    monkeypatch.delenv(estoque_proprio.ENV, raising=False)
    produto(erp, "a1")
    produto(erp, "a2")
    erp.command(str(uuid4()), "stock.mirror", {"sku": "a1", "physical": "5", "reserved": "2"})
    erp.command(str(uuid4()), "stock.mirror", {"sku": "a2", "physical": "5", "reserved": "3"})
    monkeypatch.setenv(estoque_proprio.ENV, "0")
    dv = Davinci()
    dv.pedido(1, "6", criado_em="2026-11-01T00:00:00+00:00")
    dv.pedido(2, "6", itens=(("a2", 1),))
    dv.troca(2, 6, 15)
    dv.pedido(3, "21", criado_em="2026-11-01T00:00:00+00:00", numero="303")
    dv.pedido(4, "21", itens=(("a2", 5),))  # criado depois do histórico, já em 21: parte vivo
    dv.pedido(5, "6", itens=(("a2", 1),), criado_em="2026-11-01T00:00:00+00:00")
    dv.troca(5, 6, 83957)  # sem linha, 2 menores: continua (a regra antiga tirava)
    with erp.connection() as db:
        assert rp.motivos_para_nao_gravar(db) == []
    d = desejado(erp, dv)
    assert {b: p["viva"] for b, p in d["pedidos"].items()} == {
        1: True,
        2: False,
        3: True,
        4: True,
        5: True,
    }
    assert d["alvo"]["a1"] == 2 and d["alvo"]["a2"] == 6
    assert "demo.kit" not in d["alvo"]
    assert d["calculo"]["carga_m543_em"] == MARCO
    assert d["caixinhas"]["por_fonte"] == {"copia": 1, "sem_caminho": 1}
    assert [x["pedido"] for x in d["regra_d"]["alertas"]] == ["5"]
    assert d["regra_antiga"]["mudam"] == [
        {"bling_id": 5, "pedido": "5", "situacao": "83957", "antiga": "sem reserva", "nova": "viva"}
    ]
    g = rp.nova_gravacao(T0)
    with rp.trava_da_rodada(erp, esperar=5):
        rp.gravar_livro(erp, g, d, "teste")
        feitos = rp.gravar_lotes(erp, g, "teste")
        rp.ligar_gravacao(erp, g, d["calculo"], "teste")
        resumo = rp.rodada(erp, dv, trava_tomada=True, agora=T0, schema="davinci")
    assert feitos == {"codigos": 2, "zerados": 2, "linhas": 4}
    assert resumo["comandos"] == 0  # as mesmas linhas não somam
    assert saldo(erp, "a1") == (5, 2) and saldo(erp, "a2") == (5, 6)
    assert [r for r in reservas(erp, "a1") if r[1] != "Espelho do Bling"] == [
        (-2, "M-540: tira o Reservado parado (era 2)"),
        (1, "Reserva pedido 1"),
        (1, "Reserva pedido 303"),
    ]
    m = meta(erp)
    assert (m["estado"], m["carga_m543_em"]) == ("ligada", MARCO)
    evento = next(e for e in eventos(erp, 2) if e["origem"] == "correcao")
    assert (evento["efeito"], evento["fonte"]) == ("sai", "copia")
    with erp.connection() as db:
        assert rp.invariante(db) == []
        assert rp.motivos_para_nao_gravar(db)
    # Dias de motor e uma Saída de outro no meio: o desfazer preserva o que outros gravaram.
    dv.troca(1, 6, 15)
    rodar(erp, dv)
    erp.command(
        str(uuid4()), "stock.own.post", {"sku": "a1", "type": "S", "quantity": 1, "note": None}
    )
    with rp.trava_da_rodada(erp, esperar=5):
        plano = rp.desfazer_gravacao(erp, "teste")
        assert plano["estado"] == "simulado"
        feito = rp.desfazer_gravacao(erp, "teste", gravar=True)
    assert feito["estado"] == "desfeito"
    assert saldo(erp, "a1") == (4, 2) and saldo(erp, "a2") == (5, 3)
    assert meta(erp)["estado"] == "desligada"
    assert livro(erp, 1)["estado"] == "desfeita" and pecas(erp, 3) == {}
    # Gravar de novo funciona (gravação nova: sem conflito de hist_id nem de chave).
    d = desejado(erp, dv)
    g2 = rp.nova_gravacao(T0 + timedelta(hours=1))
    with rp.trava_da_rodada(erp, esperar=5):
        rp.gravar_livro(erp, g2, d, "teste")
        rp.gravar_lotes(erp, g2, "teste")
        rp.ligar_gravacao(erp, g2, d["calculo"], "teste")
    assert saldo(erp, "a1") == (4, 1) and meta(erp)["gravacao"] == g2


def test_ligar_sem_o_marco_da_carga_da_m543_para(erp, monkeypatch):
    monkeypatch.setenv(estoque_proprio.ENV, "0")
    dv = Davinci()
    d = desejado(erp, dv, marco=None)
    assert d["calculo"]["carga_m543_em"] is None and "sem o marco" in d["avisos"][0]
    g = rp.nova_gravacao(T0)
    with rp.trava_da_rodada(erp, esperar=5):
        rp.gravar_livro(erp, g, d, "teste")
        rp.gravar_lotes(erp, g, "teste")
        with pytest.raises(ERPError) as recusa:
            rp.ligar_gravacao(erp, g, d["calculo"], "teste")
    assert "marco da carga da M-543" in recusa.value.message
    assert meta(erp)["estado"] == "desligada"


def test_pausar_e_retomar_so_nos_estados_certos(erp):
    with pytest.raises(ERPError):
        rp.pausar(erp, "teste")
    ligar(erp)
    assert rp.pausar(erp, "teste") == {"estado": "pausada"}
    assert rp.retomar(erp, "teste") == {"estado": "ligada"}
    with pytest.raises(ERPError):
        rp.retomar(erp, "teste")
    with erp.connection() as db:
        db.execute("UPDATE reserva_pedidos_meta SET estado='pausada'")
        db.execute("UPDATE reserva_pedidos_copia_m540 SET estado='desfeita'")
    with pytest.raises(ERPError):
        rp.retomar(erp, "teste")


def test_correcao_recusa_sem_a_chave_desligada_e_produto_que_nao_e_simples(erp):
    with pytest.raises(ERPError) as recusa:
        erp.command(
            "k1",
            "stock.reserva.ajuste",
            {"sku": "demo.kit", "alvo": "0", "motivo": "x", "gravacao": G},
        )
    assert recusa.value.code == "reserva_simples"
    ligar(erp)
    with pytest.raises(ERPError) as recusa:
        erp.command(
            "k2",
            "stock.reserva.ajuste",
            {"sku": "demo.fone", "alvo": "0", "motivo": "x", "gravacao": G},
        )
    assert recusa.value.code == "reserva_ligada"


def test_desfazer_pula_o_codigo_que_virou_composto_e_o_de_soma_zero(erp, cena):
    """Revisão (06/12): um código com movimento da gravação que deixou de ser Simples (a M-508, o
    to_kit) não para o desfazer para sempre; o de soma 0 nem é tocado. Os outros voltam."""
    dv = cena
    produto(erp, "k1")
    produto(erp, "k3")
    produto(erp, "k4")
    dv.pedido(1160, "6", itens=(("k3", 1),))
    dv.pedido(1161, "6", itens=(("a1", 2), ("k4", 1)))
    dv.pedido(1162, "6", itens=(("a2", 1),))
    rodar(erp, dv)
    dv.troca(1160, 6, 15)
    dv.troca(1162, 6, 15)
    rodar(erp, dv)
    assert reservado(erp, "k3") == 0 and reservado(erp, "a2") == 0
    # Outro tira a reserva do k4 por fora (como o passo b da M-531): a soma da gravação fica +1.
    with erp.connection() as db:
        db.execute("UPDATE reserva_pedidos_meta SET estado='desligada' WHERE id=1")
    erp.command(
        str(uuid4()),
        "stock.reserva.ajuste",
        {"sku": "k4", "alvo": "0", "motivo": "outro", "gravacao": "outra"},
    )
    with erp.connection() as db:
        db.execute("UPDATE reserva_pedidos_meta SET estado='ligada' WHERE id=1")
    for sku in ("k3", "k4"):
        erp.command(
            str(uuid4()),
            "product.to_kit",
            {"sku": sku, "version": 0, "components": [{"sku": "k1", "quantity": "1"}]},
        )
    with erp.connection() as db:
        plano = {x["codigo"]: x["pula"] for x in rp.plano_desfazer(db, G)}
    assert plano == {"a1": None, "a2": "nada", "k3": "nada", "k4": "nao_simples"}
    with rp.trava_da_rodada(erp, esperar=5):
        feito = rp.desfazer_gravacao(erp, "teste", gravacao=G, gravar=True)
    assert feito["estado"] == "desfeito"
    assert [x["codigo"] for x in feito["voltaram"]] == ["a1"]
    assert feito["nao_simples"] == [{"codigo": "k4", "da_gravacao": "1"}]
    assert reservado(erp, "a1") == 0 and meta(erp)["estado"] == "desligada"
    assert livro(erp, 1161)["estado"] == "desfeita" and pecas(erp, 1161) == {}
    with erp.connection() as db:
        copia = db.execute(
            "SELECT estado FROM reserva_pedidos_copia_m540 WHERE gravacao=?", (G,)
        ).fetchone()
    assert copia["estado"] == "desfeita"


def test_viva_fora_vai_com_a_ultima_troca_na_correcao_e_no_refazer(erp, cena):
    """Revisão (06/12): a reserva viva fora de 6/21/83962 vai "com a troca que a deixou" (a última
    do histórico), não com a do nascer (aqui, a partida)."""
    dv = cena
    dv.pedido(1170, "21", criado_em="2026-11-01T00:00:00+00:00")  # partida 21: viva
    dv.troca(1170, 21, 83953)  # Em digitação → Entregue: as duas vazias, continua viva
    quando = dv.linhas[-1]["quando"]
    d = desejado(erp, dv)
    p = d["pedidos"][1170]
    assert p["viva"] is True and p["troca"] == "partida: Em digitação"
    assert (p["ultima_troca"], p["ultima_em"]) == ("Em digitação → Entregue", quando)
    # O refazer de um pedido segurado grava no livro a última troca, não o texto do refazer.
    segurar_agora(erp, 1170)
    r = rodar(erp, dv)
    assert reservado(erp, "a1") == 1 and r["refeitos"] == 1
    lv = livro(erp, 1170)
    assert lv["nasceu_troca"] == "refeito pelo histórico do pedido: partida: Em digitação"
    assert (lv["ultima_troca"], lv["ultima_troca_em"]) == ("Em digitação → Entregue", quando)
    assert lv["ultima_hist"] == dv.linhas[-1]["id"]
    assert r["listas"]["vivas_fora"] == [
        {
            "bling_id": 1170,
            "numero": "1170",
            "situacao": "83953",
            "troca": "Em digitação → Entregue",
            "quando": quando,
        }
    ]


def test_refazer_grava_a_ultima_troca_e_o_id_da_mesma_linha(erp, cena):
    """Revisão (06/12): no refazer de um pedido segurado, `ultima_hist` é o id da linha que deu
    `ultima_troca` e `ultima_troca_em` (a última por quando), mesmo quando outra linha do pedido
    tem id maior e quando menor."""
    dv = cena
    dv.pedido(1171, "83953", criado_em="2026-11-01T00:00:00+00:00")
    tarde, cedo = "2026-12-07T08:30:00+00:00", "2026-12-07T08:10:00+00:00"
    ultima = dv.troca(1171, 21, 83953, quando=tarde)  # id menor, a última por quando
    primeira = dv.troca(1171, 6, 21, quando=cedo, situacao=False)  # id maior, quando menor
    assert primeira > ultima
    segurar_agora(erp, 1171)
    r = rodar(erp, dv)
    assert r["refeitos"] == 1 and reservado(erp, "a1") == 1  # partida Em aberto: viva
    lv = livro(erp, 1171)
    assert (lv["ultima_troca"], lv["ultima_troca_em"], lv["ultima_hist"]) == (
        "Em digitação → Entregue",
        tarde,
        ultima,
    )


def test_pedido_fake_trocado_por_fake_fake_solta_o_produto_de_verdade(erp, cena):
    """Pedido fake (Marco, 07/12): a equipe tira o produto do pedido e deixa o fake.fake no lugar.
    A reserva do produto de verdade sai na leitura seguinte e o pedido segue segurando só o
    fake.fake, até a saída. Tirado o item sem nada no lugar, a reserva sai inteira."""
    produto(erp, "fake.fake", 50)
    dv = cena
    dv.pedido(1090, "6", itens=(("a1", 2),), numero="312900")
    rodar(erp, dv)
    assert reservado(erp, "a1") == 2
    dv.itens(1090, ("fake.fake", 1))
    assert rodar(erp, dv)["itens"] == 1
    assert reservado(erp, "a1") == 0 and reservado(erp, "fake.fake") == 1
    assert reservas(erp, "a1")[-1] == (-2, "Reserva pedido 312900 saiu: a1 → fake.fake")
    assert pecas(erp, 1090) == {"fake.fake": "1"}
    assert saldo(erp, "a1")[0] == 5  # o Físico do produto de verdade não mexe
    dv.troca(1090, 6, 21)
    dv.troca(1090, 21, 15)  # o pedido segue: a etiqueta e a saída
    rodar(erp, dv)
    assert reservado(erp, "fake.fake") == 0 and reservado(erp, "a1") == 0
    # Outro pedido fake, com o item tirado sem nada no lugar.
    dv.pedido(1091, "6", itens=(("a2", 1),), numero="312901")
    rodar(erp, dv)
    dv.itens(1091)
    rodar(erp, dv)
    assert reservado(erp, "a2") == 0 and pecas(erp, 1091) == {}
    assert reservas(erp, "a2")[-1] == (-1, "Reserva pedido 312901 saiu: a2 → item tirado do pedido")


def test_pedido_fake_sem_produto_pelo_davinci_solta_a_reserva_em_6_e_21(erp, cena):
    """17/12/2026: a lixeira do único produto grava só no DaVinci. O espelho fica com a linha do
    pedido sem item (o código nulo) e a leitura traz `itens` nulo (o json_agg do FILTER sem
    linha): a reserva sai inteira, em Em aberto e em Em digitação, e o Físico não mexe."""
    dv = cena
    dv.pedido(1095, "6", itens=(("a1", 2),), numero="900100")
    dv.pedido(1096, "21", itens=(("a1", 1), ("a2", 1)), numero="900101")
    rodar(erp, dv)
    assert (reservado(erp, "a1"), reservado(erp, "a2")) == (3, 1)
    for bid in (1095, 1096):
        dv.itens(bid)
        dv.pedidos[bid]["itens"] = None
    assert rodar(erp, dv)["itens"] == 2
    assert (reservado(erp, "a1"), reservado(erp, "a2")) == (0, 0)
    assert pecas(erp, 1095) == {} and pecas(erp, 1096) == {}
    saiu = "Reserva pedido 900101 saiu: a1, a2 → item tirado do pedido"
    assert reservas(erp, "a2")[-1] == (-1, saiu)
    assert (saldo(erp, "a1")[0], saldo(erp, "a2")[0]) == (5, 5)
    # Nada a refazer na leitura seguinte; a saída do pedido sem produto não mexe em nada.
    assert rodar(erp, dv)["itens"] == 0
    dv.troca(1096, 21, 15)
    rodar(erp, dv)
    assert (reservado(erp, "a1"), reservado(erp, "a2")) == (0, 0)


# --------------------------------------------------------------- soltar à mão (07/12/2026)


def test_soltar_a_mao_a_reserva_presa_de_pedido_que_a_origem_nao_segura(erp, cena, capsys):
    """07/12/2026 (Marco: "corrige as reservas"): 15 pedidos velhos, abertos só no espelho do
    DaVinci (excluídos ou cancelados no Bling), seguravam 31 peças aqui."""
    from app.erp_local import reserva_pedidos_soltar as soltar

    dv = cena
    antigo = "2025-09-10T00:00:00+00:00"
    dv.pedido(1900, "21", itens=(("a1", 2),), criado_em=antigo, numero="214902")
    dv.pedido(1901, "6", itens=(("a2", 1),), numero="274318")
    dv.pedido(1902, "6", itens=(("a2", 1),), numero="313000")  # vivo de verdade: fica
    rodar(erp, dv)
    assert reservado(erp, "a1") == 2 and reservado(erp, "a2") == 2
    motivo = "não existe mais no Bling"
    # Sem gravar: só o plano.
    r = soltar.soltar(erp, "214902, 274318,999999", motivo, "Marco")
    assert (r["gravado"], r["soltam"], r["pecas"]) == (False, 2, "3")
    assert [(i["numero"], i["solta"]) for i in r["pedidos"]] == [
        ("214902", True),
        ("274318", True),
        ("999999", False),
    ]
    assert r["pedidos"][0]["pecas"] == {"a1": "2"}
    assert reservado(erp, "a1") == 2 and reservado(erp, "a2") == 2
    # Gravando: saem as duas, o pedido vivo de verdade fica.
    r = soltar.soltar(erp, ["214902", "274318", "999999"], motivo, "Marco", gravar=True)
    assert (r["gravado"], r["soltam"], r["pecas"]) == (True, 2, "3")
    assert r["recusados"] == [] and r["invariante"] == []
    assert reservado(erp, "a1") == 0 and reservado(erp, "a2") == 1
    texto = "não existe mais no Bling (solta à mão por Marco)"
    linha = livro(erp, 1900)
    assert (linha["estado"], linha["situacao"]) == ("saiu", "21")  # a situação conhecida fica
    assert (linha["saiu_origem"], linha["saiu_troca"]) == ("conferencia", texto)
    assert reservas(erp, "a1")[-1] == (-2, "Reserva pedido 214902 saiu: " + texto)
    assert pecas(erp, 1900) == {} and pecas(erp, 1902) == {"a2": "1"}
    # O espelho continua parado: o motor não faz nascer de novo, nem pelos 15 min da conferência.
    for minutos in (1, 20, 40):
        rodar(erp, dv, agora=T0 + timedelta(minutes=minutos))
    assert reservado(erp, "a1") == 0 and reservado(erp, "a2") == 1
    assert livro(erp, 1900)["estado"] == "saiu"
    # De novo: nada a soltar.
    r = soltar.soltar(erp, "214902", motivo, "Marco", gravar=True)
    assert r["soltam"] == 0 and "sem reserva viva" in r["pedidos"][0]["porque"]
    # O espelho acerta depois (Cancelado): o motor segue a troca sem erro e sem mexer no saldo.
    dv.troca(1901, 6, 12)
    rodar(erp, dv, agora=T0 + timedelta(minutes=41))
    assert reservado(erp, "a2") == 1 and pendente(erp, 1901) is None
    # Pela linha de comando, sem --gravar, só mostra.
    args = ["--database", str(erp.database), "--pedidos", "313000", "--motivo", motivo]
    assert soltar.main([*args, "--quem", "Marco"]) == 0
    assert json.loads(capsys.readouterr().out)["pecas"] == "1"
    assert reservado(erp, "a2") == 1


def test_soltar_a_mao_recusa_sem_motivo_sem_pedido_e_com_a_chave_fora_de_ligada(erp, cena):
    from app.erp_local import reserva_pedidos_soltar as soltar

    dv = cena
    dv.pedido(1910, "6", numero="274350")
    rodar(erp, dv)
    for pedidos, motivo, quem in (("", "m", "q"), ("274350", " ", "q"), ("274350", "m", "")):
        with pytest.raises(ERPError):
            soltar.soltar(erp, pedidos, motivo, quem, gravar=True)
    rp.pausar(erp, "teste")
    with pytest.raises(ERPError) as recusa:
        soltar.soltar(erp, "274350", "cancelado no Bling", "Marco", gravar=True)
    assert recusa.value.code == "reserva_desligada"
    assert reservado(erp, "a1") == 1 and livro(erp, 1910)["estado"] == "viva"


# --------------------------------------------------------------- pedido que não existe mais (M-592)

# 07/12/2026 (M-592), pedido do dono: "não precisa mexer no bling, só excluir do davinci". A reserva
# do pedido que não existe mais sai pelo próprio motor, só com a ausência confirmada.
SOLTA_216692 = (Decimal(-1), "Reserva solta: pedido 216692 não existe mais")
ANTIGO = "2025-09-16T16:22:10+00:00"  # o 216692: 15/09/2025, parado em Em digitação


class Bling:
    """O Bling de mentira atrás do bling_shadow_probe (o mesmo formato da leitura de verdade):
    `tem` = os pedidos que o Bling tem (200); os outros respondem 404 com o corpo do Bling;
    `status` troca a resposta de um pedido (429, 503...); `estado` simula o probe sem leitura
    (token_expired é o 401, provider_unavailable é a rede); `erro` a leitura que nem chegou."""

    def __init__(self, tem=(), *, status=None, estado="read_ok", erro=None, corpo404=None):
        self.tem, self.status, self.estado, self.erro = set(tem), dict(status or {}), estado, erro
        self.corpo404 = corpo404 or {
            "error": {"type": "RESOURCE_NOT_FOUND", "message": "Recurso não encontrado"}
        }
        self.lidos = []

    def __call__(self, request):
        from app.erp_local import bling_shadow_probe

        caminhos = [c["path"] for c in request["calls"]]
        self.lidos.append(caminhos)
        if self.erro:
            raise self.erro
        if self.estado != "read_ok":
            return bling_shadow_probe.report(self.estado)
        resultados = []
        for caminho in caminhos:
            bid = int(caminho.rsplit("/", 1)[1])
            status = self.status.get(bid) or (200 if bid in self.tem else 404)
            corpo = {"data": {"id": bid}} if status == 200 else {"error": {"type": "X"}}
            if status == 404:
                corpo = self.corpo404
            resultados.append({"status": status, "body": corpo})
        return bling_shadow_probe.report("read_ok", resultados)


def lido_no_bling(erp, bid):
    with erp.connection() as db:
        row = db.execute("SELECT * FROM reserva_pedidos_bling WHERE bling_id=?", (bid,)).fetchone()
    return dict(row) if row else None


def fila(erp):
    """07/12/2026 (M-592, revisão 2): os pedidos que a rodada deixou para ler no Bling."""
    with erp.connection() as db:
        return [
            r[0] for r in db.execute("SELECT bling_id FROM reserva_pedidos_bling_fila ORDER BY 1")
        ]


@pytest.fixture
def malas(erp, cena):
    """O b027.24 do caso: 1 no físico, reservado pelo 216692 (que o Bling não tem mais)."""
    produto(erp, "b027.24", 1)
    return cena


def test_m592_excluido_no_espelho_solta_a_reserva_com_a_linha_no_historico(erp, malas):
    dv = malas
    dv.pedido(1950, "21", itens=(("b027.24", 1),), numero="216692", criado_em=ANTIGO)
    dv.pedido(1951, "6", numero="313000")  # vivo de verdade: fica
    rodar(erp, dv)
    assert reservado(erp, "b027.24") == 1 and reservado(erp, "a1") == 1
    dv.pedidos[1950]["situacao"] = "excluido"  # webhook pedido.exclusao do Bling
    r = rodar(erp, dv, T0 + timedelta(minutes=1))
    assert reservado(erp, "b027.24") == 0 and reservado(erp, "a1") == 1
    assert reservas(erp, "b027.24")[-1] == SOLTA_216692
    assert r["soltos"] == 1 and r["listas"]["excluidos"] == []
    assert r["listas"]["soltos"] == [
        {"bling_id": 1950, "numero": "216692", "porque": rp.PORQUE_EXCLUIDO}
    ]
    linha = livro(erp, 1950)
    assert (linha["estado"], linha["situacao"]) == ("saiu", "excluido")
    assert (linha["saiu_origem"], linha["saiu_troca"]) == (
        "conferencia",
        "não existe mais: excluído no Bling (o espelho do DaVinci marcou excluído)",
    )
    evento = eventos(erp, 1950)[-1]
    assert (evento["origem"], evento["efeito"], evento["fonte"]) == (
        "conferencia",
        "sai",
        "ausente",
    )
    with erp.connection() as db:
        assert rp.invariante(db) == []
    # As rodadas seguintes não mexem de novo; o físico fica (a Saída manual é da pessoa).
    for minutos in (2, 20, 60):
        rodar(erp, dv, T0 + timedelta(minutes=minutos))
    assert len(reservas(erp, "b027.24")) == 2 and saldo(erp, "b027.24")[0] == 1


def test_m592_sumido_do_espelho_solta_so_com_24_horas_seguidas(erp, malas):
    # 07/12/2026 (M-592, revisão): o Bling fora do ar (rede) o tempo todo. Ele é perguntado e não
    # responde; só a regra das 24 h decide (sem leitor nenhum, as 24 h esperam o Bling).
    fora = Bling(estado="provider_unavailable")
    dv = malas
    dv.pedido(1955, "21", itens=(("b027.24", 1),), numero="216692", criado_em=ANTIGO)
    dv.pedido(1956, "6", numero="313000")  # a contraprova: sem ela o Bling nem é chamado
    rodar(erp, dv)
    guardado = dv.pedidos.pop(1955)
    r = rodar(erp, dv, T0 + timedelta(minutes=1), bling=fora)
    assert r["listas"]["sumidos"] == [1955] and r["listas"]["divergencias"] == 0
    # Volta ao espelho antes das 24 h e some de novo: as 24 h começam outra vez.
    dv.pedidos[1955] = guardado
    rodar(erp, dv, T0 + timedelta(hours=12), bling=fora)
    del dv.pedidos[1955]
    rodar(erp, dv, T0 + timedelta(hours=13), bling=fora)
    r = rodar(erp, dv, T0 + timedelta(hours=25), bling=fora)
    assert reservado(erp, "b027.24") == 1 and r["soltos"] == 0
    assert r["listas"]["sumidos"] == [1955]
    r = rodar(erp, dv, T0 + timedelta(hours=36, minutes=59), bling=fora)
    assert reservado(erp, "b027.24") == 1
    r = rodar(erp, dv, T0 + timedelta(hours=37), bling=fora)
    assert reservado(erp, "b027.24") == 0 and r["soltos"] == 1 and r["listas"]["sumidos"] == []
    assert reservas(erp, "b027.24")[-1] == SOLTA_216692
    linha = livro(erp, 1955)
    assert linha["situacao"] == "21"  # a situação conhecida fica
    # T0 + 13 h = 22:00 UTC de 07/12 = 19:00 em Brasília.
    assert (
        linha["saiu_troca"]
        == "não existe mais: sumido do espelho do DaVinci desde 07/12/2026 19:00"
    )
    with erp.connection() as db:
        assert not db.execute("SELECT 1 FROM reserva_pedidos_divergencias").fetchone()


def test_m592_muitos_sumidos_de_uma_vez_nao_soltam_pelas_24_horas(erp, cena, monkeypatch):
    monkeypatch.setattr(rp, "SUMIDOS_DEMAIS", 2)
    dv = cena
    for bid in (1956, 1957, 1958):
        dv.pedido(bid, "6")
    rodar(erp, dv)
    dv.pedidos.clear()  # leitura do espelho com defeito, não três pedidos apagados
    rodar(erp, dv, T0 + timedelta(minutes=1))
    r = rodar(erp, dv, T0 + timedelta(hours=25))
    assert reservado(erp, "a1") == 3 and r["soltos"] == 0
    assert "nenhum solta pelas 24 h" in r["avisos"][-1]


def test_m592_parado_ha_30_dias_com_404_no_bling_solta_e_o_que_existe_segue_a_regra(erp, malas):
    dv = malas
    dv.pedido(1960, "21", itens=(("b027.24", 1),), numero="216692", criado_em=ANTIGO)
    dv.pedido(1961, "21", itens=(("a2", 1),), numero="216700", criado_em=ANTIGO)
    dv.pedido(1962, "6", numero="313000")  # novo: nunca é lido, é a contraprova
    rodar(erp, dv)  # 07/12/2026 (M-592, revisão 2): a rodada deixa os dois parados na fila
    assert fila(erp) == [1960, 1961]
    bling = Bling(tem={1961, 1962})
    r = rodar(erp, dv, T0 + timedelta(minutes=1), bling=bling)  # lê a fila antes da rodada
    assert bling.lidos == [["/pedidos/vendas/1962", "/pedidos/vendas/1960", "/pedidos/vendas/1961"]]
    assert r["bling"] == {"lidos": 2, "existem": 1, "nao_existem": 1, "falharam": 0}
    assert (
        reservado(erp, "b027.24") == 0 and reservado(erp, "a2") == 1 and reservado(erp, "a1") == 1
    )
    assert reservas(erp, "b027.24")[-1] == SOLTA_216692
    # 09:01 UTC = 06:01 em Brasília.
    assert (
        livro(erp, 1960)["saiu_troca"]
        == "não existe mais: o Bling respondeu 404 em 07/12/2026 06:01"
    )
    assert lido_no_bling(erp, 1960)["resposta"] == "404"
    assert lido_no_bling(erp, 1961)["resposta"] == "200"
    # O que o Bling tem só é lido de novo depois de 24 h: a rodada das 24 h põe na fila e a
    # leitura vem antes da rodada seguinte.
    rodar(erp, dv, T0 + timedelta(hours=23), bling=bling)
    assert len(bling.lidos) == 1 and fila(erp) == []
    rodar(erp, dv, T0 + timedelta(hours=24, minutes=2), bling=bling)
    assert len(bling.lidos) == 1 and fila(erp) == [1961]
    rodar(erp, dv, T0 + timedelta(hours=24, minutes=3), bling=bling)
    assert bling.lidos[-1] == ["/pedidos/vendas/1962", "/pedidos/vendas/1961"]
    assert reservado(erp, "a2") == 1 and fila(erp) == []
    # O pedido que existe no Bling segue a regra de hoje: a troca do quadro tira a reserva.
    dv.troca(1961, 21, 15)
    rodar(erp, dv, T0 + timedelta(hours=24, minutes=4), bling=bling)
    assert reservado(erp, "a2") == 0
    assert reservas(erp, "a2")[-1] == (
        -1,
        "Reserva pedido 216700 saiu: Em digitação → Em andamento",
    )


def test_m592_sumido_com_404_no_bling_solta_antes_das_24_horas(erp, malas):
    dv = malas
    dv.pedido(1965, "21", itens=(("b027.24", 1),), numero="216692")
    dv.pedido(1966, "6", numero="313000")
    rodar(erp, dv)
    del dv.pedidos[1965]
    bling = Bling(tem={1966})
    # 07/12/2026 (M-592, revisão 2): a rodada que vê o sumiço só o põe na fila; a seguinte lê o
    # Bling antes, fora da trava, e solta pelo 404 guardado.
    r = rodar(erp, dv, T0 + timedelta(minutes=1), bling=bling)
    assert bling.lidos == [] and fila(erp) == [1965] and reservado(erp, "b027.24") == 1
    r = rodar(erp, dv, T0 + timedelta(minutes=2), bling=bling)
    assert bling.lidos == [["/pedidos/vendas/1966", "/pedidos/vendas/1965"]]
    assert reservado(erp, "b027.24") == 0 and r["soltos"] == 1 and fila(erp) == []
    assert reservas(erp, "b027.24")[-1] == SOLTA_216692


def test_m592_sumido_que_o_bling_tem_nao_solta_nem_com_24_horas(erp, malas):
    dv = malas
    dv.pedido(1967, "21", itens=(("b027.24", 1),), numero="216692")
    dv.pedido(1968, "6", numero="313000")
    rodar(erp, dv)
    del dv.pedidos[1967]
    bling = Bling(tem={1967, 1968})
    rodar(erp, dv, T0 + timedelta(minutes=1), bling=bling)  # sumiu: vai para a fila
    rodar(erp, dv, T0 + timedelta(minutes=2), bling=bling)  # lido antes da rodada: 200
    assert lido_no_bling(erp, 1967)["resposta"] == "200"
    r = rodar(erp, dv, T0 + timedelta(hours=24, minutes=2))  # sem leitor: só a regra das 24 h
    assert reservado(erp, "b027.24") == 1 and r["soltos"] == 0 and r["listas"]["sumidos"] == [1967]


@pytest.mark.parametrize(
    "falha",
    [
        lambda: Bling(estado="token_expired"),  # o 401
        lambda: Bling(tem={1941}, status={1940: 429}),  # depois das 3 esperas
        lambda: Bling(tem={1941}, status={1940: 503}),
        lambda: Bling(erro=OSError("leitura indisponível")),  # rede, SSH
    ],
)
def test_m592_sumido_que_o_bling_tem_nao_solta_quando_a_releitura_falha(
    erp, malas, monkeypatch, falha
):
    """07/12/2026 (M-592, revisão): o 200 depois do sumiço basta. A releitura das 24 h que falha não
    apaga a última resposta boa, e as 24 h do sumiço não soltam o pedido que o Bling disse ter."""
    from app.erp_local import bling_payables

    monkeypatch.setattr(bling_payables, "_wait", lambda segundos: None)
    dv = malas
    dv.pedido(1940, "21", itens=(("b027.24", 1),), numero="216692")
    dv.pedido(1941, "6", numero="313000")  # a contraprova
    rodar(erp, dv)
    del dv.pedidos[1940]
    tem = Bling(tem={1940, 1941})
    rodar(erp, dv, T0 + timedelta(minutes=1), bling=tem)  # sumiu: vai para a fila
    rodar(erp, dv, T0 + timedelta(minutes=2), bling=tem)  # lido antes da rodada: 200
    assert lido_no_bling(erp, 1940)["resposta"] == "200"
    leitor = falha()
    for minutos in (24 * 60 + 2, 24 * 60 + 3, 25 * 60 + 3, 48 * 60):
        r = rodar(erp, dv, T0 + timedelta(minutes=minutos), bling=leitor)
        assert reservado(erp, "b027.24") == 1 and r["soltos"] == 0
    assert leitor.lidos  # a releitura foi feita e falhou
    lido = lido_no_bling(erp, 1940)
    assert lido["resposta"] == "200" and lido["lido_em"] == (T0 + timedelta(minutes=2)).isoformat()
    assert lido["falha"].startswith("falhou: ")
    # Sem leitor (a rodada na hora da M-540) também não.
    r = rodar(erp, dv, T0 + timedelta(hours=48, minutes=1))
    assert reservado(erp, "b027.24") == 1 and r["soltos"] == 0
    # O Bling volta e diz que não tem mais: aí solta, pelo 404 (a rodada das 49 h pede a
    # releitura e a seguinte lê antes).
    voltou = Bling(tem={1941})
    r = rodar(erp, dv, T0 + timedelta(hours=49, minutes=1), bling=voltou)
    assert reservado(erp, "b027.24") == 1 and r["soltos"] == 0 and fila(erp) == [1940]
    r = rodar(erp, dv, T0 + timedelta(hours=49, minutes=2), bling=voltou)
    assert reservado(erp, "b027.24") == 0 and r["soltos"] == 1
    assert livro(erp, 1940)["saiu_troca"].startswith("não existe mais: o Bling respondeu 404 em ")


def test_m592_sumido_com_24_horas_le_o_bling_antes_de_soltar(erp, malas):
    """07/12/2026 (M-592, revisão): o 200 lido pouco antes do sumiço não conta e a releitura dele só
    vence perto das 24 h. Na rodada em que as 24 h fecham, o motor pede a leitura no Bling e não
    solta; desde a revisão 2 a leitura vem antes da rodada seguinte, fora da trava."""
    dv = malas
    dv.pedido(1942, "21", itens=(("b027.24", 1),), numero="216692", criado_em=ANTIGO)
    dv.pedido(1943, "21", itens=(("a2", 1),), numero="216700", criado_em=ANTIGO)
    dv.pedido(1944, "6", numero="313000")  # a contraprova
    rodar(erp, dv)
    bling = Bling(tem={1942, 1943, 1944})
    rodar(erp, dv, T0 + timedelta(minutes=1), bling=bling)  # parados há 30 dias: 200
    del dv.pedidos[1942], dv.pedidos[1943]
    rodar(erp, dv, T0 + timedelta(minutes=2), bling=bling)  # sumiram: o 200 é de antes
    assert len(bling.lidos) == 1
    bling.tem.discard(1943)  # o 216700 o Bling não tem mais; o 216692 tem
    r = rodar(erp, dv, T0 + timedelta(hours=24, minutes=3), bling=bling)
    assert len(bling.lidos) == 1 and fila(erp) == [1942, 1943]
    assert reservado(erp, "b027.24") == 1 and reservado(erp, "a2") == 1 and r["soltos"] == 0
    r = rodar(erp, dv, T0 + timedelta(hours=24, minutes=4), bling=bling)
    assert bling.lidos[-1] == [
        "/pedidos/vendas/1944",
        "/pedidos/vendas/1942",
        "/pedidos/vendas/1943",
    ]
    assert reservado(erp, "b027.24") == 1 and reservado(erp, "a2") == 0 and r["soltos"] == 1
    assert livro(erp, 1943)["saiu_troca"].startswith("não existe mais: o Bling respondeu 404 em ")
    # O 200 depois do sumiço basta, com ou sem leitor.
    for horas, leitor in ((30, None), (49, bling)):
        r = rodar(erp, dv, T0 + timedelta(hours=horas), bling=leitor)
        assert reservado(erp, "b027.24") == 1 and r["soltos"] == 0


def test_m592_sem_contraprova_o_bling_nem_e_chamado_e_nada_fica_guardado(erp):
    bling = Bling(tem={1})
    assert rp.ler_no_bling(bling, [5], None) == {5: rp.SEM_CONTRAPROVA} and bling.lidos == []
    with erp.connection() as db:
        rp.gravar_leituras(db, {5: rp.SEM_CONTRAPROVA, 6: "falhou: http_503"}, {}, T0)
    assert lido_no_bling(erp, 5) is None
    assert lido_no_bling(erp, 6)["falha"] == "falhou: http_503"


def test_m592_sem_leitor_as_24_horas_esperam_o_bling_ser_perguntado(erp, malas):
    """07/12/2026 (M-592, revisão): a rodada sem leitor (a da hora da M-540) não solta pelas 24 h o
    sumido que o Bling não foi perguntado depois do sumiço; a seguinte, com o leitor, pergunta. A
    falha (rede, 401, 429, 5xx) não solta por si: com o Bling perguntado e sem 200 desde o sumiço,
    vale a regra das 24 h, como antes. Revisão 2: a pergunta vem antes da rodada (fora da trava),
    então a rodada que pergunta já decide com a resposta guardada."""
    dv = malas
    dv.pedido(1945, "21", itens=(("b027.24", 1),), numero="216692")
    dv.pedido(1946, "6", numero="313000")
    rodar(erp, dv)
    del dv.pedidos[1945]
    rodar(erp, dv, T0 + timedelta(minutes=1))  # sem leitor: sumido, sem leitura
    r = rodar(erp, dv, T0 + timedelta(hours=24, minutes=2))
    assert reservado(erp, "b027.24") == 1 and r["soltos"] == 0 and fila(erp) == [1945]
    fora = Bling(estado="token_expired")
    r = rodar(erp, dv, T0 + timedelta(hours=24, minutes=3), bling=fora)
    assert len(fora.lidos) == 1 and r["bling"]["falha"] == "falhou: token_expired"
    assert reservado(erp, "b027.24") == 0 and r["soltos"] == 1
    assert livro(erp, 1945)["saiu_troca"] == (
        "não existe mais: sumido do espelho do DaVinci desde 07/12/2026 06:01"
    )


@pytest.mark.parametrize(
    ("bling", "resposta"),
    [
        (lambda: Bling(tem={1971}, status={1970: 503}), "falhou: http_503"),
        (lambda: Bling(tem={1971}, status={1970: 500}), "falhou: http_500"),
        (lambda: Bling(tem={1971}, status={1970: 401}), "falhou: http_401"),
        (lambda: Bling(estado="token_expired"), "falhou: token_expired"),  # o 401 no probe
        (lambda: Bling(tem={1971}, status={1970: 429}), "falhou: http_429"),
        (lambda: Bling(estado="provider_unavailable"), "falhou: provider_unavailable"),  # rede
        (lambda: Bling(erro=OSError("leitura indisponível")), "falhou: OSError"),  # SSH
        (lambda: Bling(tem=()), "falhou: contraprova 404"),  # 404 para tudo: rota errada
        (lambda: Bling(tem={1971}, corpo404={"message": "Not Found"}), "falhou: 404 sem"),
    ],
)
def test_m592_rede_401_429_5xx_e_404_sem_contraprova_nunca_soltam(
    erp, malas, monkeypatch, bling, resposta
):
    from app.erp_local import bling_payables

    monkeypatch.setattr(bling_payables, "_wait", lambda segundos: None)
    dv = malas
    dv.pedido(1970, "21", itens=(("b027.24", 1),), numero="216692", criado_em=ANTIGO)
    dv.pedido(1971, "6", numero="313000")
    rodar(erp, dv)
    leitor = bling()
    r = rodar(erp, dv, T0 + timedelta(minutes=1), bling=leitor)
    assert reservado(erp, "b027.24") == 1 and r["soltos"] == 0
    assert r["bling"]["falharam"] == 1 and r["bling"]["falha"].startswith(resposta)
    # 07/12/2026 (M-592, revisão): a falha fica na coluna dela; a resposta do Bling fica vazia.
    lido = lido_no_bling(erp, 1970)
    assert lido["falha"].startswith(resposta) and lido["resposta"] is None
    assert livro(erp, 1970)["estado"] == "viva"
    # A falha é lida de novo depois de 1 h, não a cada rodada.
    lidas = len(leitor.lidos)
    rodar(erp, dv, T0 + timedelta(minutes=30), bling=leitor)
    assert len(leitor.lidos) == lidas
    rodar(erp, dv, T0 + timedelta(hours=1, minutes=2), bling=leitor)  # vai para a fila
    assert len(leitor.lidos) == lidas and fila(erp) == [1970]
    rodar(erp, dv, T0 + timedelta(hours=1, minutes=3), bling=leitor)  # lido antes da rodada
    assert len(leitor.lidos) > lidas and reservado(erp, "b027.24") == 1


def proprio(erp, bling_id, sku="b027.24"):
    """Um pedido próprio do ERP com o id do Bling, como a troca de sistema copia (cutover: o
    order.import e o compat_ids 'order' com o id de lá). Devolve o id do pedido no ERP."""
    criado = erp.command(
        str(uuid4()),
        "order.import",
        {
            "channel": "local",
            "store": "demo",
            "external_id": f"LOJA-{bling_id}",
            "depot": "geral",
            "items": [{"sku": sku, "quantity": "1", "unit_price": "10.00"}],
        },
    )
    with erp.connection() as db:
        db.execute(
            "INSERT INTO compat_ids VALUES ('order',?,?) ON CONFLICT(kind,local_id) "
            "DO UPDATE SET numeric_id=excluded.numeric_id",
            (criado["id"], bling_id),
        )
    return criado["id"]


def test_m592_pedido_novo_e_pedido_proprio_do_erp_nunca_sao_lidos_no_bling(erp, malas):
    """07/12/2026 (M-592, revisão 2): o pedido próprio do ERP (aqui o copiado do Bling na troca de
    sistema, com o id de lá) nunca é lido no Bling e não solta pelas 24 h de sumido do espelho:
    sumido 48 h, com o ERP tendo o pedido, a reserva fica. Excluído no ERP (lixeira), solta."""
    dv = malas
    dv.pedido(1975, "6", numero="313000")  # novo
    dv.pedido(1976, "21", itens=(("b027.24", 1),), numero="9000001", criado_em=ANTIGO)
    local = proprio(erp, 1976)
    rodar(erp, dv)
    assert fila(erp) == []  # parado há 30 dias, mas próprio: não vai para a fila do Bling
    bling = Bling(tem={1975})
    r = rodar(erp, dv, T0 + timedelta(minutes=1), bling=bling)
    assert bling.lidos == [] and "bling" not in r
    assert reservado(erp, "b027.24") == 1
    # Sumido do espelho 48 h e o ERP tem o pedido: não solta (nem as 24 h, nem o Bling).
    del dv.pedidos[1976]
    for minutos in (2, 24 * 60 + 3, 48 * 60 + 3):
        r = rodar(erp, dv, T0 + timedelta(minutes=minutos), bling=bling)
        assert reservado(erp, "b027.24") == 1 and r["soltos"] == 0
        assert r["listas"]["sumidos"] == [1976]
    assert bling.lidos == [] and fila(erp) == [] and livro(erp, 1976)["estado"] == "viva"
    # Uma resposta 404 guardada de antes da troca de sistema também não vale para ele.
    with erp.connection() as db:
        rp.gravar_leituras(db, {1976: "404"}, {1976: "9000001"}, T0)
    r = rodar(erp, dv, T0 + timedelta(hours=48, minutes=4), bling=bling)
    assert reservado(erp, "b027.24") == 1 and r["soltos"] == 0
    # Cancelado no ERP e levado para a lixeira do ERP: aí o próprio ERP diz que não existe mais.
    erp.command(str(uuid4()), "order.cancel", {"id": local})
    erp.command(str(uuid4()), "order.discard", {"id": local, "reason": "teste"})
    r = rodar(erp, dv, T0 + timedelta(hours=48, minutes=5), bling=bling)
    assert reservado(erp, "b027.24") == 0 and r["soltos"] == 1 and bling.lidos == []
    assert reservas(erp, "b027.24")[-1] == (
        Decimal(-1),
        "Reserva solta: pedido 9000001 não existe mais",
    )
    assert livro(erp, 1976)["saiu_troca"] == "não existe mais: " + rp.PORQUE_ERP_LIXEIRA
    with erp.connection() as db:
        assert rp.invariante(db) == []


def test_m592_pedido_proprio_no_espelho_solta_so_pelo_erp(erp, malas):
    """07/12/2026 (M-592, revisão 2): o pedido próprio ainda no espelho (parado, sem leitura no
    Bling) solta só quando o ERP não tem mais o pedido; o que o ERP tem fica."""
    dv = malas
    dv.pedido(1977, "21", itens=(("b027.24", 1),), numero="9000002", criado_em=ANTIGO)
    dv.pedido(1978, "21", itens=(("a2", 1),), numero="9000003", criado_em=ANTIGO)
    dv.pedido(1979, "6", numero="313000")
    proprio(erp, 1977)
    rodar(erp, dv)
    assert reservado(erp, "b027.24") == 1 and reservado(erp, "a2") == 1
    with erp.connection() as db:  # o compat_ids sem o pedido na tabela de pedidos do ERP
        db.execute("INSERT INTO compat_ids VALUES ('order','pedido-que-sumiu',1978)")
    r = rodar(erp, dv, T0 + timedelta(minutes=1), bling=Bling(tem={1979}))
    assert reservado(erp, "b027.24") == 1 and reservado(erp, "a2") == 0
    assert livro(erp, 1977)["estado"] == "viva" and livro(erp, 1978)["estado"] == "saiu"
    assert livro(erp, 1978)["saiu_troca"] == "não existe mais: " + rp.PORQUE_ERP_SEM
    assert "bling" not in r and fila(erp) == []


def test_m592_pedido_proprio_vivo_no_erp_nao_solta_pelo_excluido_do_espelho(erp, malas):
    """07/12/2026 (M-592, revisão 3): o pedido próprio copiado do Bling na troca de sistema fica
    com o id de lá. Se alguém apaga a cópia velha no Bling depois da troca, o webhook
    pedido.exclusao marca "excluido" no espelho; mas o ERP tem o pedido vivo, e o ERP nunca manda
    exclusão. A reserva fica; só solta quando o próprio ERP diz que o pedido não existe mais."""
    dv = malas
    dv.pedido(1990, "21", itens=(("b027.24", 1),), numero="9000004", criado_em=ANTIGO)
    dv.pedido(1991, "6", numero="313000")
    local = proprio(erp, 1990)
    rodar(erp, dv)
    assert reservado(erp, "b027.24") == 1
    dv.pedidos[1990]["situacao"] = "excluido"  # a cópia velha apagada no Bling
    bling = Bling(tem={1991})
    for minutos in (1, 2, 24 * 60 + 3):
        r = rodar(erp, dv, T0 + timedelta(minutes=minutos), bling=bling)
        assert reservado(erp, "b027.24") == 1 and r["soltos"] == 0
    assert livro(erp, 1990)["estado"] == "viva" and bling.lidos == [] and fila(erp) == []
    with erp.connection() as db:
        assert rp.proprios_fora_do_erp(db) == {}
    # Cancelado no ERP e levado para a lixeira do ERP: aí solta, pelo ERP.
    erp.command(str(uuid4()), "order.cancel", {"id": local})
    erp.command(str(uuid4()), "order.discard", {"id": local, "reason": "teste"})
    r = rodar(erp, dv, T0 + timedelta(hours=24, minutes=4), bling=bling)
    assert reservado(erp, "b027.24") == 0 and r["soltos"] == 1
    assert livro(erp, 1990)["saiu_troca"] == "não existe mais: " + rp.PORQUE_ERP_LIXEIRA
    with erp.connection() as db:
        assert rp.invariante(db) == []


class _SemParar:
    """O `stop` dos laços do erp_worker nos testes: nunca para e não dorme."""

    def is_set(self):
        return False

    def wait(self, segundos):
        return None


def test_m592_o_fio_da_rodada_nunca_le_o_bling(erp, malas, monkeypatch):
    """07/12/2026 (M-592, revisão 3): na produção a rodada roda num fio só
    (service_loop.reserva_loop, "rodada-de-reserva"). Com o Bling lento, esse fio não espera por
    ele: lê o DaVinci e dá a reserva ao pedido novo sem nunca chamar o Bling. A fila fica para o
    fio da leitura do Bling."""
    import time

    from app.erp_local import bling_mirror, service_loop

    monkeypatch.setattr(bling_mirror, "prune_changes", lambda erp: None)
    dv = malas
    dv.pedido(1930, "21", itens=(("b027.24", 1),), numero="216692", criado_em=ANTIGO)
    dv.pedido(1931, "6", numero="313000")  # a contraprova
    rodar(erp, dv)
    assert fila(erp) == [1930]
    ordem, bling = [], Bling(tem={1931})

    def lento(request):  # o Bling demorando 1,5 s
        ordem.append("bling")
        time.sleep(1.5)
        return bling(request)

    monkeypatch.setattr(rp, "leitor_bling", lento)
    dv.antes_de_responder = lambda: ordem.append("davinci")
    dv.pedido(1932, "6", itens=(("a2", 1),), numero="313001")  # o pedido novo
    agora = T0 + timedelta(minutes=1)
    service_loop.reserva_loop(
        None, 60, reader=dv, erp=erp, stop=_SemParar(), rounds=2, clock=lambda: agora
    )
    assert ordem and set(ordem) == {"davinci"} and bling.lidos == []
    assert reservado(erp, "a2") == 1 and reservado(erp, "b027.24") == 1
    assert fila(erp) == [1930]
    # Quem lê a fila é o fio da leitura do Bling, com o leitor só GET de sempre (leitor_bling).
    bling.tem.add(1932)  # a contraprova agora é o pedido novo
    service_loop.reserva_bling_loop(
        None, 60, erp=erp, stop=_SemParar(), rounds=1, clock=lambda: agora
    )
    assert ordem[-1] == "bling" and len(bling.lidos) == 1 and fila(erp) == []
    assert lido_no_bling(erp, 1930)["resposta"] == "404"


def test_m592_bling_lento_ou_fora_nao_segura_a_rodada(erp, malas, monkeypatch):
    """07/12/2026 (M-592, revisão 3): os dois fios de verdade do erp_worker. O fio da leitura do
    Bling (service_loop.reserva_bling_loop) fica parado no 429 (as esperas do bling_payables); no
    meio da espera o fio da rodada (service_loop.reserva_loop, um fio só, como na produção) roda
    inteiro e o pedido novo ganha a reserva. A leitura que falha não solta nada, o Bling fora não
    para a rodada, e só o 404 (ausência confirmada) solta."""
    import threading

    from app.erp_local import bling_mirror, bling_payables, service_loop

    monkeypatch.setattr(bling_mirror, "prune_changes", lambda erp: None)
    dv = malas
    dv.pedido(1930, "21", itens=(("b027.24", 1),), numero="216692", criado_em=ANTIGO)
    dv.pedido(1931, "6", numero="313000")  # a contraprova
    rodar(erp, dv)
    assert fila(erp) == [1930]

    def fio_da_rodada(quando):
        service_loop.reserva_loop(
            None, 60, reader=dv, erp=erp, stop=_SemParar(), rounds=1, clock=lambda: quando
        )

    def fio_do_bling(bling, quando):
        service_loop.reserva_bling_loop(
            None, 60, bling=bling, erp=erp, stop=_SemParar(), rounds=1, clock=lambda: quando
        )

    esperando, libera, trava_livre = threading.Event(), threading.Event(), []

    def espera(segundos):
        # A espera do 429 acontece com a trava da rodada livre.
        try:
            with rp.trava_da_rodada(erp):
                trava_livre.append(True)
        except rp.RodadaOcupadaError:
            trava_livre.append(False)
        esperando.set()
        libera.wait(30)

    monkeypatch.setattr(bling_payables, "_wait", espera)
    em429 = Bling(tem={1931}, status={1930: 429})
    agora = T0 + timedelta(minutes=1)
    fio = threading.Thread(target=fio_do_bling, args=(em429, agora))
    fio.start()
    try:
        assert esperando.wait(30)
        # No meio da espera do Bling: chega um pedido novo e o fio da rodada roda inteiro.
        dv.pedido(1932, "6", itens=(("a2", 1),), numero="313001")
        fio_da_rodada(agora)
        assert reservado(erp, "a2") == 1 and reservado(erp, "b027.24") == 1
        assert fio.is_alive() and len(em429.lidos) == 1  # o Bling ainda na espera do 429
        # Outra leitura do Bling não entra enquanto esta está em curso (trava_do_bling).
        outro = Bling(tem={1930, 1931})
        fio_do_bling(outro, agora)
        assert outro.lidos == []
    finally:
        libera.set()
        fio.join(30)
    assert not fio.is_alive() and trava_livre == [True, True, True]
    assert lido_no_bling(erp, 1930)["falha"] == "falhou: http_429" and fila(erp) == []
    fio_da_rodada(agora + timedelta(seconds=30))
    assert reservado(erp, "b027.24") == 1 and livro(erp, 1930)["estado"] == "viva"
    # O Bling fora (a leitura nem chega): a rodada segue e nada solta.
    fora = Bling(erro=OSError("leitura indisponível"))
    fio_da_rodada(T0 + timedelta(hours=1, minutes=2))  # vai para a fila de novo
    assert fila(erp) == [1930]
    fio_do_bling(fora, T0 + timedelta(hours=1, minutes=3))
    assert fora.lidos and lido_no_bling(erp, 1930)["falha"] == "falhou: OSError"
    fio_da_rodada(T0 + timedelta(hours=1, minutes=4))
    assert reservado(erp, "b027.24") == 1 and livro(erp, 1930)["estado"] == "viva"
    # O Bling responde que não tem o pedido (404 com a contraprova): aí solta.
    nao_tem = Bling(tem={1931, 1932})
    fio_da_rodada(T0 + timedelta(hours=2, minutes=4))  # vai para a fila
    fio_do_bling(nao_tem, T0 + timedelta(hours=2, minutes=5))
    assert lido_no_bling(erp, 1930)["resposta"] == "404"
    fio_da_rodada(T0 + timedelta(hours=2, minutes=6))
    assert reservado(erp, "b027.24") == 0 and reservado(erp, "a2") == 1
    assert reservas(erp, "b027.24")[-1] == SOLTA_216692


def test_m592_relatorio_do_dia_conta_as_reservas_soltas(erp, malas):
    dv = malas
    dv.pedido(1985, "21", itens=(("b027.24", 1),), numero="216692", criado_em=ANTIGO)
    rodar(erp, dv)
    dv.pedidos[1985]["situacao"] = "excluido"
    rodar(erp, dv, T0 + timedelta(minutes=1))
    r = rodar(erp, dv, T0 + timedelta(hours=2))
    dados = rp.relatorio_do_dia(erp, "2026-12-07", agora=T0 + timedelta(hours=2))
    assert r["relatorio"]["dia"] == "2026-12-07"
    assert [(s["numero"], s["porque"]) for s in dados["soltos"]] == [
        ("216692", "não existe mais: " + rp.PORQUE_EXCLUIDO)
    ]
    assert dados["acertos"] == []
    assert "1 reservas soltas de pedidos que não existem mais" in dados["texto"]


def test_m592_soltar_um_pedido_so_confere_no_bling(erp, malas, capsys):
    """O 216692 depois da publicação: o script solta só o que o Bling confirma que não tem."""
    from app.erp_local import reserva_pedidos_soltar as soltar

    dv = malas
    dv.pedido(1990, "21", itens=(("b027.24", 1),), numero="216692", criado_em=ANTIGO)
    dv.pedido(1991, "6", itens=(("a2", 1),), numero="274326")  # o Bling tem (200)
    dv.pedido(1992, "6", numero="313000")  # a contraprova
    rodar(erp, dv)
    bling = Bling(tem={1991, 1992})
    # Sem gravar: lê no Bling e só mostra.
    r = soltar.soltar(erp, "216692,274326", None, "Marco", nao_existe=True, bling=bling)
    assert bling.lidos == [["/pedidos/vendas/1992", "/pedidos/vendas/1990", "/pedidos/vendas/1991"]]
    assert (r["gravado"], r["soltam"], r["pecas"]) == (False, 1, "1")
    assert [(i["numero"], i["solta"], i.get("bling")) for i in r["pedidos"]] == [
        ("216692", True, "404"),
        ("274326", False, "200"),
    ]
    assert "o Bling tem o pedido" in r["pedidos"][1]["porque"]
    assert reservado(erp, "b027.24") == 1 and lido_no_bling(erp, 1990) is None
    # Gravando.
    r = soltar.soltar(
        erp, ["216692", "274326"], None, "Marco", gravar=True, nao_existe=True, bling=bling
    )
    assert (r["gravado"], r["soltam"], r["recusados"], r["invariante"]) == (True, 1, [], [])
    assert reservado(erp, "b027.24") == 0 and reservado(erp, "a2") == 1
    assert reservas(erp, "b027.24")[-1] == SOLTA_216692
    assert livro(erp, 1990)["saiu_troca"].startswith(
        "não existe mais: o Bling respondeu 404 em "
    ) and livro(erp, 1990)["saiu_troca"].endswith("(solta à mão por Marco)")
    assert eventos(erp, 1990)[-1]["fonte"] == "ausente"
    assert lido_no_bling(erp, 1990)["resposta"] == "404"
    # Bling fora do ar: não solta e diz o porquê.
    r = soltar.soltar(
        erp, "274326", None, "Marco", gravar=True, nao_existe=True, bling=Bling(erro=OSError())
    )
    assert (
        r["soltam"] == 0
        and "sem confirmação do Bling (falhou: OSError)" in r["pedidos"][0]["porque"]
    )
    assert reservado(erp, "a2") == 1
    # Pela linha de comando: sem --motivo só com --nao-existe.
    base = ["--database", str(erp.database), "--pedidos", "274326", "--quem", "Marco"]
    assert soltar.main(base) == 2
    assert soltar.main([*base, "--nao-existe"], bling=bling) == 0
    assert json.loads(capsys.readouterr().out)["soltam"] == 0


# 07/12/2026 (M-592, revisão 4): o 404 guardado só vale se foi lido DEPOIS do último sinal de vida
# do pedido (a última troca no histórico/livro e a última atualização do espelho). Antes, um 404
# errado uma vez soltava a reserva e, a cada vez que o pedido renascia, ele era solto de novo.


def test_m592_404_vale_so_se_lido_depois_do_ultimo_sinal_de_vida():
    lido = {"resposta": "404", "lido_em": iso(T0), "falha": None, "falhou_em": None}
    assert rp._sem_404_velho(lido, T0 - timedelta(seconds=1)) == (lido, False)
    assert rp._sem_404_velho(lido, None) == (lido, False)  # sem sinal de vida nenhum
    ok = dict(lido, resposta="200")
    assert rp._sem_404_velho(ok, T0 + timedelta(hours=1)) == (ok, False)  # o 200 não muda
    # Lido na mesma hora ou antes do sinal de vida: a resposta sai e o pedido é lido de novo já.
    for vida in (T0, T0 + timedelta(minutes=1)):
        sem, velho = rp._sem_404_velho(lido, vida)
        assert velho and (sem["resposta"], sem["lido_em"]) == (None, None)
        assert rp._precisa_ler(sem, T0 + timedelta(minutes=2))
    assert lido["resposta"] == "404"  # nada muda no que veio da tabela
    # A falha de depois do sinal de vida fica (espera RELER_FALHA); a de antes sai.
    falhou = dict(lido, falha="falhou: http_503", falhou_em=iso(T0 + timedelta(minutes=2)))
    sem, velho = rp._sem_404_velho(falhou, T0 + timedelta(minutes=1))
    assert velho and sem["falha"] == "falhou: http_503"
    assert not rp._precisa_ler(sem, T0 + timedelta(minutes=30))
    assert rp._precisa_ler(sem, T0 + timedelta(minutes=62))
    sem, velho = rp._sem_404_velho(falhou, T0 + timedelta(minutes=3))
    assert velho and sem["falhou_em"] is None and rp._precisa_ler(sem, T0 + timedelta(minutes=4))
    # O sinal de vida: o mais novo entre o livro, o histórico e o espelho.
    pedido = {
        "ultimo": {"quando": iso(T0 + timedelta(minutes=1))},
        "atualizado_em": iso(T0 + timedelta(minutes=2)),
    }
    assert rp._vida({"ultima_troca_em": iso(T0)}, pedido) == T0 + timedelta(minutes=2)
    assert rp._vida({"ultima_troca_em": iso(T0 + timedelta(minutes=3))}, pedido) == (
        T0 + timedelta(minutes=3)
    )
    assert rp._vida({"ultima_troca_em": None}) is None


def _404_errado_e_renasce(erp, dv, bid, contraprova):
    """O 404 errado (com a contraprova 200) solta a reserva às 09:01; o pedido renasce às 09:05 (Em
    aberto → Aguardando Cancelamento → Em aberto, trocas que só vêm do Bling) e a rodada das 09:06
    o vê. Devolve o resumo dessa rodada."""
    dv.pedido(bid, "6", itens=(("b027.24", 1),), numero="216692", criado_em=ANTIGO)
    dv.pedido(contraprova, "6", numero="313000")
    rodar(erp, dv)  # parado há 30 dias: vai para a fila
    assert fila(erp) == [bid]
    r = rodar(erp, dv, T0 + timedelta(minutes=1), bling=Bling(tem={contraprova}))
    assert reservado(erp, "b027.24") == 0 and r["soltos"] == 1
    assert lido_no_bling(erp, bid)["lido_em"] == iso(T0 + timedelta(minutes=1))
    dv.relogio = T0 + timedelta(minutes=5)
    dv.troca(bid, 6, 83955)  # Retornar reserva, sem viva
    dv.troca(bid, 83955, 6)  # Lançar reserva: nasce de novo
    return rodar(erp, dv, T0 + timedelta(minutes=6))


def test_m592_404_antigo_nao_solta_o_pedido_que_renasce_e_volta_para_a_fila(erp, malas):
    dv = malas
    r = _404_errado_e_renasce(erp, dv, 2001, 2002)
    # Antes da revisão 4 o 404 das 09:01 soltava de novo nesta mesma rodada.
    assert reservado(erp, "b027.24") == 1 and r["soltos"] == 0
    assert livro(erp, 2001)["estado"] == "viva"
    assert r["bling_404_velhos"] == [2001] and fila(erp) == [2001]
    assert [x[1] for x in reservas(erp, "b027.24")] == [
        "Reserva pedido 216692",
        "Reserva solta: pedido 216692 não existe mais",
        "Reserva pedido 216692",
    ]
    # Rodadas sem leitor não soltam pelo 404 velho: o pedido segue na fila.
    r = rodar(erp, dv, T0 + timedelta(minutes=7))
    assert reservado(erp, "b027.24") == 1 and r["soltos"] == 0 and fila(erp) == [2001]
    # A releitura diz que o Bling tem o pedido: a reserva fica e a fila esvazia.
    bling = Bling(tem={2001, 2002})
    r = rodar(erp, dv, T0 + timedelta(minutes=8), bling=bling)
    assert bling.lidos == [["/pedidos/vendas/2002", "/pedidos/vendas/2001"]]
    assert reservado(erp, "b027.24") == 1 and r["soltos"] == 0 and fila(erp) == []
    assert lido_no_bling(erp, 2001)["resposta"] == "200"
    assert "bling_404_velhos" not in r


def test_m592_404_lido_depois_da_ultima_troca_solta(erp, malas):
    dv = malas
    _404_errado_e_renasce(erp, dv, 2003, 2004)
    assert reservado(erp, "b027.24") == 1 and fila(erp) == [2003]
    # A releitura, depois das trocas das 09:05, diz 404 de novo: esse vale e solta.
    r = rodar(erp, dv, T0 + timedelta(minutes=7), bling=Bling(tem={2004}))
    assert reservado(erp, "b027.24") == 0 and r["soltos"] == 1 and fila(erp) == []
    assert reservas(erp, "b027.24")[-1] == SOLTA_216692
    # 09:07 UTC = 06:07 em Brasília.
    assert (
        livro(erp, 2003)["saiu_troca"]
        == "não existe mais: o Bling respondeu 404 em 07/12/2026 06:07"
    )


def test_m592_404_antes_do_espelho_atualizado_nao_solta(erp, malas):
    dv = malas
    dv.pedido(2005, "21", itens=(("b027.24", 1),), numero="216692", criado_em=ANTIGO)
    dv.pedido(2006, "6", numero="313000")
    rodar(erp, dv)
    bling = Bling(tem={2006})
    lido = T0 + timedelta(minutes=1)
    assert rp.ler_fila_no_bling(erp, bling, lido)["nao_existem"] == 1
    # O espelho do pedido é atualizado depois da leitura (o Bling mandou o pedido de novo), sem
    # troca de situação.
    dv.pedidos[2005]["atualizado_em"] = iso(lido + timedelta(seconds=30))
    r = rodar(erp, dv, lido + timedelta(minutes=1))
    assert reservado(erp, "b027.24") == 1 and r["soltos"] == 0
    assert r["bling_404_velhos"] == [2005] and fila(erp) == [2005]
    # O 404 lido depois da atualização vale.
    r = rodar(erp, dv, lido + timedelta(minutes=2), bling=bling)
    assert reservado(erp, "b027.24") == 0 and r["soltos"] == 1
    assert reservas(erp, "b027.24")[-1] == SOLTA_216692


def test_m592_sumido_com_404_antigo_nao_solta_depois_de_renascer(erp, malas):
    dv = malas
    _404_errado_e_renasce(erp, dv, 2007, 2008)
    assert reservado(erp, "b027.24") == 1 and fila(erp) == [2007]
    del dv.pedidos[2007]  # some do espelho antes da releitura: só o livro tem a troca das 09:05
    r = rodar(erp, dv, T0 + timedelta(minutes=7))
    assert reservado(erp, "b027.24") == 1 and r["soltos"] == 0
    assert r["listas"]["sumidos"] == [2007] and r["bling_404_velhos"] == [2007]
    assert fila(erp) == [2007]
    # A releitura diz 404 depois da troca: aí solta, antes das 24 h.
    r = rodar(erp, dv, T0 + timedelta(minutes=8), bling=Bling(tem={2008}))
    assert reservado(erp, "b027.24") == 0 and r["soltos"] == 1 and r["listas"]["sumidos"] == []
