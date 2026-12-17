"""Físico pelos pedidos (07/12/2026): a Saída do Estoque do ERP feita pelos pedidos do DaVinci
(app/erp_local/baixa_pedidos.py).

O DaVinci entra por um leitor falso (`Davinci`) que responde às duas leituras do motor (`sql_inicio`
e `sql_rodada`) como o Postgres responderia: o histórico M-173 com a cópia das caixinhas do quadro
de 29/11 (Lançar e Estornar estoque), os pedidos com os itens e, de cada um, a última troca com
efeito antes do corte e a situação em que entrou no histórico.
"""

import ast
import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest

from app.erp_local import baixa_pedidos as bp
from app.erp_local import movement_report
from app.erp_local.core import ERPError


def _transicoes_iniciais():
    fonte = Path(__file__).parents[1] / "app" / "models" / "pedido_situacao.py"
    for no in ast.parse(fonte.read_text()).body:
        if isinstance(no, ast.AnnAssign) and getattr(no.target, "id", "") == "TRANSICOES_INICIAIS":
            return ast.literal_eval(no.value)
    raise AssertionError("TRANSICOES_INICIAIS sumiu de app/models/pedido_situacao.py")


# {(de, para): (estornar estoque, lançar estoque)}
QUADRO = {(str(o), str(d)): (ee, le) for o, d, _ec, ee, le, _a in _transicoes_iniciais()}
NOMES = {"6": "Em aberto", "9": "Atendido", "12": "Cancelado", "15": "Em andamento"}
NOMES |= {"21": "Em digitação", "83955": "Aguardando Cancelamento"}
CORTE = datetime(2026, 12, 3, 13, 26, 23, tzinfo=UTC)
COPIA = object()


def iso(momento):
    return momento.astimezone(UTC).isoformat()


class Davinci:
    def __init__(self):
        self.linhas, self.pedidos, self.sem_registro, self.leituras = [], {}, [], []
        self.alteracoes = []
        self.relogio = CORTE + timedelta(hours=1)

    def pedido(self, bling_id, numero, *itens):
        self.pedidos[bling_id] = {
            "bling_id": bling_id,
            "numero": str(numero),
            "situacao": "6",
            "itens": [{"codigo": c, "quantidade": q} for c, q in itens],
        }

    def troca(self, bling_id, de, para, *, quando=None, acoes=COPIA):
        """Uma linha do histórico, com a cópia das caixinhas que o quadro tem para de → para."""
        if quando is None:
            self.relogio += timedelta(minutes=1)
            quando = self.relogio
        if acoes is COPIA:
            linha = QUADRO.get((str(de), str(para)))
            acoes = linha and {"estornar_estoque": linha[0], "lancar_estoque": linha[1]}
        self.linhas.append(
            {
                "id": len(self.linhas) + 1,
                "bling_id": bling_id,
                "numero": self.pedidos[bling_id]["numero"] if bling_id in self.pedidos else "?",
                "de_id": str(de),
                "para_id": str(para),
                "quando": iso(quando),
                "acoes": acoes,
            }
        )
        if bling_id in self.pedidos:
            self.pedidos[bling_id]["situacao"] = str(para)
        return len(self.linhas)

    def altera(self, bling_id, *itens, quando=None):
        """O Alterar, o Incluir ou o Tirar do pedido (11/12/2026): os itens passam a ser estes e
        fica uma linha em pedido_alteracoes."""
        if quando is None:
            self.relogio += timedelta(minutes=1)
            quando = self.relogio
        self.pedidos[bling_id]["itens"] = [{"codigo": c, "quantidade": q} for c, q in itens]
        self.alteracoes.append(
            {"id": len(self.alteracoes) + 1, "bling_id": bling_id, "quando": quando}
        )
        return len(self.alteracoes)

    def _alterados(self, sql):
        """Como o `sql_alterados`: a última alteração de cada pedido, se veio depois do corte e
        depois do último Lançar estoque dele; os itens são os de agora."""
        corte = datetime.fromisoformat(re.search(r"x\.quando >= '([^']+)'", sql).group(1))
        saida = []
        for bling_id in sorted({a["bling_id"] for a in self.alteracoes}):
            lancou = [
                datetime.fromisoformat(x["quando"])
                for x in self.linhas
                if x["bling_id"] == bling_id and (x["acoes"] or {}).get("lancar_estoque")
            ]
            depois = [
                a
                for a in self.alteracoes
                if a["bling_id"] == bling_id
                and a["quando"] >= corte
                and lancou
                and a["quando"] > max(lancou)
            ]
            if depois and bling_id in self.pedidos:
                saida.append(
                    {
                        **self.pedidos[bling_id],
                        "alt_id": max(a["id"] for a in depois),
                        "quando": iso(max(a["quando"] for a in depois)),
                    }
                )
        return {"alterados": sorted(saida, key=lambda x: x["quando"])}

    @staticmethod
    def _efeito(linha):
        acoes = linha["acoes"] or {}
        return bool(acoes.get("lancar_estoque") or acoes.get("estornar_estoque"))

    def __call__(self, sql):
        self.leituras.append(sql)
        maior = len(self.linhas)
        if sql.startswith(bp.MARCA + " inicio"):
            corte = datetime.fromisoformat(re.search(r"quando < '([^']+)'", sql).group(1))
            antes = [x["id"] for x in self.linhas if datetime.fromisoformat(x["quando"]) < corte]
            return {"inicio": max(antes, default=0), "maior_id": maior}
        if sql.startswith(bp.MARCA + " alterados"):
            return self._alterados(sql)
        campos = re.search(r"rodada cursor=(\d+) inicio=(\d+) pend=(\S*) \*/", sql)
        cursor, inicio = int(campos.group(1)), int(campos.group(2))
        pend = dict(tuple(map(int, par.split(":"))) for par in campos.group(3).split(";") if par)
        lote = [x for x in self.linhas if x["id"] > cursor][: bp.LIMITE_LEITURA]
        escolhidas = [
            x
            for x in self.linhas
            if self._efeito(x)
            and (x in lote or (x["bling_id"] in pend and pend[x["bling_id"]] <= x["id"] <= cursor))
        ]
        pedidos = []
        for bling_id in sorted({x["bling_id"] for x in escolhidas}):
            if bling_id not in self.pedidos:
                continue
            dele = [x for x in self.linhas if x["bling_id"] == bling_id]
            antes = [x for x in dele if x["id"] <= inicio and self._efeito(x)]
            pedidos.append(
                {
                    **self.pedidos[bling_id],
                    "antes_efeito": bool(antes[-1]["acoes"]["lancar_estoque"]) if antes else None,
                    "primeiro_de": dele[0]["de_id"] if dele else None,
                }
            )
        return {
            "agora": iso(self.relogio),
            "maior_id": maior,
            "ate": max((x["id"] for x in lote), default=cursor),
            "lidas": len(lote),
            "historico": [
                {
                    **{k: x[k] for k in ("id", "bling_id", "numero", "de_id", "para_id", "quando")},
                    "lancar": bool(x["acoes"].get("lancar_estoque")),
                    "estornar": bool(x["acoes"].get("estornar_estoque")),
                }
                for x in escolhidas
            ],
            "nomes": NOMES,
            "pedidos": pedidos,
            "sem_registro": self.sem_registro,
        }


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


def saldo(erp, sku):
    with erp.connection() as db:
        return erp.balance(db, sku, "geral")


def fisico(erp, sku):
    return saldo(erp, sku)[0]


def livro(erp, bling_id):
    with erp.connection() as db:
        row = db.execute("SELECT * FROM baixa_pedidos WHERE bling_id=?", (bling_id,)).fetchone()
        return dict(row) if row else None


def segurados(erp):
    with erp.connection() as db:
        return {
            row["bling_id"]: dict(row)
            for row in db.execute("SELECT * FROM baixa_pedidos_pendentes")
        }


def vinculos(erp, sku):
    with erp.connection() as db:
        return [
            (row["number"], row["quantity"], row["source"], Decimal(row["physical_delta"]))
            for row in db.execute(
                "SELECT o.*,m.physical_delta FROM movement_orders o JOIN movements m "
                "ON m.id=o.movement_id WHERE m.sku=? AND o.who=? ORDER BY m.id",
                (sku, bp.QUEM),
            )
        ]


@pytest.fixture
def cena(erp, monkeypatch):
    """A ponte do Estoque cortada (como em produção), três peças com saldo e um kit Composto,
    todos no armazém .ci; a peça dg1 existe também no .cd."""
    monkeypatch.setenv("ERP_ESTOQUE_PONTE", "0")
    produto(erp, "dg1.ci", 10)
    produto(erp, "dg1.cd", 50)
    produto(erp, "a3.ci", 10)
    produto(erp, "a19.ci", 10)
    kit(erp, "dg1.ci+a3.ci+a19.ci", ("dg1.ci", 1), ("a3.ci", 1), ("a19.ci", 1))
    return Davinci()


def ligar(erp, dv):
    return bp.ligar(erp, dv, "teste", desde=iso(CORTE), schema="davinci")


def rodar(erp, dv):
    return bp.rodada(erp, dv, schema="davinci")


# ------------------------------------------------------------------------------- a regra


def test_nasce_desligado_e_nao_le_nem_grava(erp, cena):
    dv = cena
    dv.pedido(1, 500, ("dg1.ci", 2))
    dv.troca(1, 21, 15)
    assert rodar(erp, dv) == {"estado": "desligada"}
    assert dv.leituras == [] and fisico(erp, "dg1.ci") == 10


def test_pedido_que_sai_baixa_o_fisico_no_codigo_com_a_tag_e_avisa_a_movimentacao(erp, cena):
    dv = cena
    ligar(erp, dv)
    dv.pedido(1, 500, ("dg1.ci", 2))
    dv.troca(1, 6, 21)  # Em aberto → Em digitação: nenhuma caixinha de estoque
    assert rodar(erp, dv)["baixas"] == 0 and fisico(erp, "dg1.ci") == 10
    saiu = CORTE + timedelta(days=1, hours=2)
    dv.troca(1, 21, 15, quando=saiu)  # Em digitação → Em andamento: Lançar estoque
    resumo = rodar(erp, dv)
    assert (resumo["baixas"], resumo["voltas"], resumo["segurados"]) == (1, 0, 0)
    assert fisico(erp, "dg1.ci") == 8
    assert fisico(erp, "dg1.cd") == 50  # o outro armazém não é tocado
    assert saldo(erp, "dg1.ci")[1] == 0  # nem o Reservado (M-540)
    assert vinculos(erp, "dg1.ci") == [("500", "2", "envio", Decimal(-2))]
    assert livro(erp, 1)["estado"] == "baixada"
    # A Movimentação: a saída no dia da troca (não no da gravação) e o pedido em Pedidos enviados.
    dia = saiu.astimezone(movement_report.BRASILIA).date().isoformat()
    with erp.connection() as db:
        lista = movement_report.summary(db, dia, dia)["produtos"]
        enviados = movement_report.shipped_orders(db, dia, dia)["produtos"]
        detalhe = movement_report.postings(db, "dg1.ci", dia, dia)["lancamentos"]
    assert next(p for p in lista if p["sku"] == "dg1.ci")["saida"] == "2"
    assert enviados == [{"sku": "dg1.ci", "pedidos": [{"numero": "500", "dias": [dia]}]}]
    assert detalhe[0]["fisico"] == "-2" and detalhe[0]["vinculos"][0]["origem"] == "envio"
    assert detalhe[0]["vinculos"][0]["observacao"] == "Em digitação → Em andamento"


def test_kit_composto_baixa_as_pecas_do_armazem_do_pedido(erp, cena):
    dv = cena
    ligar(erp, dv)
    dv.pedido(1, 501, ("dg1.ci+a3.ci+a19.ci", 2))
    dv.troca(1, 21, 15)
    assert rodar(erp, dv)["baixas"] == 1
    assert [fisico(erp, s) for s in ("dg1.ci", "a3.ci", "a19.ci")] == [8, 8, 8]
    assert fisico(erp, "dg1.cd") == 50
    assert vinculos(erp, "a19.ci") == [("501", "2", "envio", Decimal(-2))]


def test_estorno_devolve_o_que_o_pedido_baixou_e_so_isso(erp, cena):
    dv = cena
    ligar(erp, dv)
    dv.pedido(1, 502, ("dg1.ci", 3))
    dv.troca(1, 6, 83955)  # Estornar estoque num pedido que não baixou: nada
    assert rodar(erp, dv)["sem_efeito"] == 1 and fisico(erp, "dg1.ci") == 10
    dv.troca(1, 83955, 9)  # Aguardando Cancelamento → Atendido: Lançar estoque
    rodar(erp, dv)
    assert fisico(erp, "dg1.ci") == 7
    dv.pedidos[1]["itens"] = [{"codigo": "a3.ci", "quantidade": 9}]  # o item mudou depois
    dv.troca(1, 9, 6)  # Atendido → Em aberto: Estornar estoque
    resumo = rodar(erp, dv)
    assert resumo["voltas"] == 1
    assert fisico(erp, "dg1.ci") == 10 and fisico(erp, "a3.ci") == 10
    assert livro(erp, 1)["estado"] == "voltou"
    assert vinculos(erp, "dg1.ci")[-1] == ("502", "3", "estorno", Decimal(3))
    # No detalhe da Movimentação a volta sai como entrada explicada, com o pedido.
    with erp.connection() as db:
        entradas = [
            v
            for lanc in movement_report.postings(db, "dg1.ci", "2026-12-01", "2026-12-31")[
                "lancamentos"
            ]
            for v in lanc["vinculos"]
            if Decimal(lanc["fisico"]) > 0
        ]
    assert entradas[-1]["origem"] == "entrada"
    assert entradas[-1]["observacao"].startswith("Estorno do pedido 502")
    # Sai de novo: baixa os itens de agora.
    dv.troca(1, 6, 15)
    rodar(erp, dv)
    assert fisico(erp, "a3.ci") == 1 and fisico(erp, "dg1.ci") == 10


def test_lancar_duas_vezes_baixa_uma_so(erp, cena):
    dv = cena
    ligar(erp, dv)
    dv.pedido(1, 503, ("dg1.ci", 1))
    dv.troca(1, 21, 15)
    dv.troca(1, 6, 15)
    resumo = rodar(erp, dv)
    assert (resumo["baixas"], resumo["sem_efeito"]) == (1, 1)
    assert fisico(erp, "dg1.ci") == 9


def test_troca_sem_linha_no_quadro_nao_mexe_no_estoque(erp, cena):
    dv = cena
    ligar(erp, dv)
    dv.pedido(1, 504, ("dg1.ci", 1))
    dv.troca(1, 12, 83953, acoes=None)  # fora da tabela: sem cópia
    resumo = rodar(erp, dv)
    assert (resumo["lidas"], resumo["baixas"], resumo["voltas"]) == (1, 0, 0)
    assert fisico(erp, "dg1.ci") == 10


def test_pedido_que_saiu_antes_do_corte_nao_baixa_de_novo_e_o_estorno_devolve(erp, cena):
    dv = cena
    dv.pedido(1, 505, ("dg1.ci", 2))  # saiu antes do corte, com troca no histórico
    dv.troca(1, 21, 15, quando=CORTE - timedelta(hours=3))
    dv.pedido(2, 506, ("a3.ci", 1))  # entrou no histórico já em Em andamento (saiu antes dele)
    dv.troca(2, 15, 83953, quando=CORTE - timedelta(hours=2))
    dv.pedido(3, 507, ("a19.ci", 4))  # ainda Em digitação no corte
    dv.troca(3, 6, 21, quando=CORTE - timedelta(hours=1))
    assert ligar(erp, dv)["cursor"] == 3
    assert rodar(erp, dv)["lidas"] == 0 and fisico(erp, "dg1.ci") == 10
    dv.troca(1, 15, 21)  # Em andamento → Em digitação: Estornar estoque
    dv.troca(3, 21, 15)
    resumo = rodar(erp, dv)
    assert (resumo["voltas"], resumo["baixas"]) == (1, 1)
    assert fisico(erp, "dg1.ci") == 12  # o Físico copiado do Bling já vinha sem as 2
    assert fisico(erp, "a19.ci") == 6
    dv.troca(1, 21, 15)
    rodar(erp, dv)
    assert fisico(erp, "dg1.ci") == 10
    assert bp.antes_do_corte(dv(bp.sql_rodada("davinci", 3, 3, iso(CORTE)))["pedidos"][0])


def test_pedido_reaberto_lancar_e_estornar_juntos_nao_lancam_nada(erp, cena):
    """Aguardando Cancelamento → Atendido → Em aberto no mesmo minuto (o caminho que reabre o
    pedido): o pedido não saiu, nem precisa de saldo."""
    dv = cena
    ligar(erp, dv)
    dv.pedido(1, 560, ("dg1.ci", 99))  # não haveria saldo
    dv.troca(1, 6, 83955)
    dv.troca(1, 83955, 9)
    dv.troca(1, 9, 6)
    resumo = rodar(erp, dv)
    assert (resumo["anuladas"], resumo["baixas"], resumo["voltas"], resumo["segurados"]) == (
        1,
        0,
        0,
        0,
    )
    assert fisico(erp, "dg1.ci") == 10 and livro(erp, 1) is None
    with erp.connection() as db:
        mine = db.execute("SELECT count(*) FROM movement_orders WHERE who=?", (bp.QUEM,))
        assert mine.fetchone()[0] == 0
    # Em rodadas separadas (a leitura caiu entre as duas trocas): sai e volta, o saldo é o mesmo.
    dv.pedido(2, 561, ("a3.ci", 2))
    dv.troca(2, 83955, 9)
    assert rodar(erp, dv)["baixas"] == 1 and fisico(erp, "a3.ci") == 8
    dv.troca(2, 9, 6)
    assert rodar(erp, dv)["voltas"] == 1 and fisico(erp, "a3.ci") == 10


def test_estorno_logo_depois_de_lancar_num_pedido_ja_baixado_devolve(erp, cena):
    dv = cena
    ligar(erp, dv)
    dv.pedido(1, 562, ("dg1.ci", 2))
    dv.troca(1, 21, 15)
    rodar(erp, dv)
    assert fisico(erp, "dg1.ci") == 8
    dv.troca(1, 6, 15)  # Lançar de novo (já baixado: nada) e o Estornar logo atrás
    dv.troca(1, 15, 21)
    resumo = rodar(erp, dv)
    assert (resumo["anuladas"], resumo["sem_efeito"], resumo["voltas"]) == (0, 1, 1)
    assert fisico(erp, "dg1.ci") == 10


def test_pedido_de_troca_item_negativo_entra_e_item_zero_nao_conta(erp, cena):
    dv = cena
    ligar(erp, dv)
    dv.pedido(1, 563, ("dg1.ci", 3), ("a3.ci", -4), ("a19.ci", 0))
    saiu = CORTE + timedelta(days=1)
    dv.troca(1, 6, 83953, quando=saiu)  # Em aberto → Entregue: Lançar estoque
    assert rodar(erp, dv)["baixas"] == 1
    assert [fisico(erp, s) for s in ("dg1.ci", "a3.ci", "a19.ci")] == [7, 14, 10]
    assert vinculos(erp, "a3.ci") == [("563", "4", "envio", Decimal(4))]
    dia = saiu.astimezone(movement_report.BRASILIA).date().isoformat()
    with erp.connection() as db:
        entrada = movement_report.postings(db, "a3.ci", dia, dia)["lancamentos"][0]["vinculos"][0]
        enviados = movement_report.shipped_orders(db, dia, dia)["produtos"]
    assert (entrada["origem"], entrada["observacao"][:24]) == (
        "entrada",
        "Entrada pelo pedido 563 ",
    )
    assert [p["sku"] for p in enviados] == ["dg1.ci"]  # só o que saiu entra em Pedidos enviados
    # O estorno desfaz os dois lados.
    dv.troca(1, 83953, 12, acoes={"estornar_estoque": True, "lancar_estoque": False})
    assert rodar(erp, dv)["voltas"] == 1
    assert [fisico(erp, s) for s in ("dg1.ci", "a3.ci")] == [10, 10]


# ------------------------------------------------------------------------------- o que segura


def test_sem_saldo_segura_o_pedido_os_outros_seguem_e_a_entrada_solta_na_ordem(erp, cena):
    dv = cena
    ligar(erp, dv)
    dv.pedido(1, 510, ("dg1.ci", 11))  # só há 10
    dv.pedido(2, 511, ("a3.ci", 1))
    dv.troca(1, 21, 15)
    dv.troca(2, 21, 15)
    resumo = rodar(erp, dv)
    assert (resumo["baixas"], resumo["segurados"]) == (1, 1)
    assert fisico(erp, "dg1.ci") == 10 and fisico(erp, "a3.ci") == 9
    assert segurados(erp)[1]["erro"] == "insufficient_stock"
    # O estorno do pedido segurado espera atrás da baixa dele (senão a baixa entraria sozinha).
    dv.troca(1, 15, 21, quando=dv.relogio + timedelta(hours=2))
    resumo = rodar(erp, dv)
    assert (resumo["voltas"], resumo["segurados"]) == (0, 1) and fisico(erp, "dg1.ci") == 10
    assert segurados(erp)[1]["tentativas"] == 2
    produto(erp, "extra.ci")  # outro lançamento qualquer não solta
    erp.command(
        str(uuid4()), "stock.own.post", {"sku": "dg1.ci", "type": "E", "quantity": 5, "note": None}
    )
    resumo = rodar(erp, dv)
    assert (resumo["baixas"], resumo["voltas"], resumo["segurados"], resumo["soltos"]) == (
        1,
        1,
        0,
        1,
    )
    assert fisico(erp, "dg1.ci") == 15 and segurados(erp) == {}
    assert livro(erp, 1)["estado"] == "voltou"


def test_pedido_segurado_que_volta_logo_e_solto_sem_lancar(erp, cena):
    dv = cena
    ligar(erp, dv)
    dv.pedido(1, 514, ("dg1.ci", 11))
    dv.troca(1, 21, 15)
    assert rodar(erp, dv)["segurados"] == 1
    dv.troca(1, 15, 21)  # voltou em seguida: nada a lançar
    resumo = rodar(erp, dv)
    assert (resumo["anuladas"], resumo["segurados"], resumo["soltos"]) == (1, 0, 1)
    assert fisico(erp, "dg1.ci") == 10


def test_codigo_que_o_estoque_nao_tem_segura_com_o_motivo(erp, cena):
    dv = cena
    ligar(erp, dv)
    dv.pedido(1, 512, ("dg1.ci", 1), ("a0xx.us", 1))
    dv.troca(1, 21, 15)
    assert rodar(erp, dv)["segurados"] == 1
    assert fisico(erp, "dg1.ci") == 10  # o pedido inteiro espera, nenhuma peça sai pela metade
    pendente = segurados(erp)[1]
    assert pendente["erro"] == "baixa_item" and "a0xx.us" in pendente["mensagem"]
    produto(erp, "a0xx.us", 3)
    assert rodar(erp, dv)["baixas"] == 1 and fisico(erp, "a0xx.us") == 2


def test_codigo_so_diferente_nas_maiusculas_e_o_do_erp(erp, cena):
    dv = cena
    produto(erp, "zABS-07.ci", 4)
    ligar(erp, dv)
    dv.pedido(1, 513, ("zabs-07.ci", 1))
    dv.troca(1, 21, 15)
    assert rodar(erp, dv)["baixas"] == 1 and fisico(erp, "zABS-07.ci") == 3


# ------------------------------------------------------------------------------- a chave


def test_rodada_repetida_nao_lanca_duas_vezes(erp, cena):
    dv = cena
    ligar(erp, dv)
    dv.pedido(1, 520, ("dg1.ci", 1))
    dv.troca(1, 21, 15)
    rodar(erp, dv)
    with erp.connection() as db:  # como se a rodada tivesse caído antes de guardar o cursor
        db.execute("UPDATE baixa_pedidos_meta SET cursor=0")
    dv.pedidos[1]["itens"] = [{"codigo": "dg1.ci", "quantidade": 7}]
    resumo = rodar(erp, dv)
    assert (resumo["baixas"], resumo["cursor"]) == (0, 1) and fisico(erp, "dg1.ci") == 9


def test_ponte_ligada_recusa_ligar_e_para_a_rodada(erp, cena, monkeypatch):
    dv = cena
    ligar(erp, dv)
    dv.pedido(1, 521, ("dg1.ci", 1))
    dv.troca(1, 21, 15)
    monkeypatch.delenv("ERP_ESTOQUE_PONTE")
    assert rodar(erp, dv)["parada"] == bp.PONTE_LIGADA and fisico(erp, "dg1.ci") == 10
    bp.desligar(erp, "teste")
    with pytest.raises(ERPError) as recusa:
        bp.ligar(erp, dv, "teste")
    assert recusa.value.code == "baixa_ponte"


def test_desligar_para_e_retomar_segue_do_cursor(erp, cena):
    dv = cena
    ligar(erp, dv)
    dv.pedido(1, 522, ("dg1.ci", 1))
    dv.troca(1, 21, 15)
    bp.desligar(erp, "teste")
    assert rodar(erp, dv) == {"estado": "desligada"} and fisico(erp, "dg1.ci") == 10
    with pytest.raises(ERPError) as recusa:
        ligar(erp, dv)  # com --desde e gravação aberta
    assert recusa.value.code == "baixa_gravacao"
    assert bp.ligar(erp, dv, "teste")["estado"] == "ligada"
    assert rodar(erp, dv)["baixas"] == 1 and fisico(erp, "dg1.ci") == 9


def test_simular_faz_a_mesma_conta_sem_gravar(erp, cena):
    dv = cena
    dv.pedido(9, 529, ("dg1.ci", 1))
    dv.troca(9, 21, 15, quando=CORTE - timedelta(hours=1))  # antes do corte: fora
    dv.pedido(1, 530, ("dg1.ci+a3.ci+a19.ci", 1))
    dv.pedido(2, 531, ("dg1.ci", 20))  # não cabe
    dv.pedido(3, 532, ("a3.ci", 2))
    dv.troca(1, 21, 15)
    dv.troca(2, 21, 15)
    dv.troca(3, 83955, 9)
    dv.troca(3, 9, 6, quando=dv.relogio + timedelta(minutes=10))
    dv.pedido(4, 533, ("a19.ci", 1))  # reaberto: Lançar e Estornar no mesmo minuto se anulam
    dv.troca(4, 83955, 9)
    dv.troca(4, 9, 6)
    antes = {s: fisico(erp, s) for s in ("dg1.ci", "a3.ci", "a19.ci")}
    conta = bp.simular(erp.database, dv, iso(CORTE), schema="davinci")
    assert {s: fisico(erp, s) for s in antes} == antes  # nada gravado
    with erp.connection() as db:
        assert bp.meta(db)["estado"] == "desligada"
    assert (conta["inicio"], conta["baixas"], conta["voltas"], conta["anuladas"]) == (1, 2, 1, 1)
    assert (conta["unidades_que_saem"], conta["unidades_que_entram"]) == ("5", "2")
    assert [s["numero"] for s in conta["segurados"]] == ["531"]
    assert conta["por_codigo"]["a3.ci"] == {"saida": "3", "entrada": "2", "fisico_depois": "9"}
    assert conta["por_codigo"]["a19.ci"] == {"saida": "1", "entrada": "0", "fisico_depois": "9"}
    assert set(conta["por_tag"]) == {"(sem tag de envio)"}  # a lista de tags ainda não foi lida
    # A gravação de verdade chega aos mesmos saldos.
    ligar(erp, dv)
    rodar(erp, dv)
    for sku, linha in conta["por_codigo"].items():
        assert str(fisico(erp, sku).normalize()) == linha["fisico_depois"], sku


def test_desfazer_devolve_tudo_e_zera_a_chave(erp, cena):
    dv = cena
    ligar(erp, dv)
    dv.pedido(1, 540, ("dg1.ci+a3.ci+a19.ci", 2))
    dv.pedido(2, 541, ("dg1.ci", 1))
    dv.troca(1, 21, 15)
    dv.troca(2, 21, 15)
    dv.troca(2, 15, 21, quando=dv.relogio + timedelta(minutes=10))
    rodar(erp, dv)
    assert [fisico(erp, s) for s in ("dg1.ci", "a3.ci")] == [8, 8]
    with pytest.raises(ERPError):
        bp.desfazer(erp, "teste", gravar=True)  # ligada: desligue antes
    bp.desligar(erp, "teste")
    plano = bp.desfazer(erp, "teste")
    assert (plano["pedidos"], plano["devolve"], plano["gravado"]) == (2, "6", False)
    assert fisico(erp, "dg1.ci") == 8
    assert bp.desfazer(erp, "teste", gravar=True)["gravado"] is True
    assert [fisico(erp, s) for s in ("dg1.ci", "a3.ci", "a19.ci")] == [10, 10, 10]
    assert livro(erp, 1) is None and vinculos(erp, "dg1.ci") == []
    with erp.connection() as db:
        m = bp.meta(db)
    assert (m["estado"], m["gravacao"], m["cursor"]) == ("desligada", None, 0)


def test_comando_da_baixa_nunca_pela_porta_http(tmp_path):
    from fastapi.testclient import TestClient

    from app.erp_local.api import create_app

    with TestClient(create_app(tmp_path / "api.sqlite3"), base_url="http://127.0.0.1:8765") as c:
        for kind in bp.COMMANDS:
            r = c.post(
                "/api/erp-local/commands",
                json={"operation_key": str(uuid4()), "kind": kind, "payload": {}},
                headers={"X-ERP-Local": "1"},
            )
            assert (r.status_code, r.json()["code"]) == (403, "comando_interno"), kind


def test_o_laco_do_robo_roda_e_segue_depois_de_uma_falha(erp, cena, monkeypatch):
    from app.erp_local import service_loop

    # Sem o schema das settings: o ERP não importa nada do DaVinci nos testes (test_core).
    monkeypatch.setattr(bp, "_schema", lambda: "davinci")
    dv = cena
    ligar(erp, dv)
    dv.pedido(1, 550, ("dg1.ci", 1))
    dv.troca(1, 21, 15)
    falhas = []

    def leitor(sql):
        if not falhas:
            falhas.append(1)
            raise ERPError("source_unavailable", "fora", 502)
        return dv(sql)

    class Para:
        def is_set(self):
            return False

        def wait(self, _segundos):
            return False

    service_loop.baixa_loop(erp.database, 0, reader=leitor, stop=Para(), erp=erp, rounds=2)
    assert fisico(erp, "dg1.ci") == 9


def test_pedido_fake_baixa_o_fake_fake_e_nao_o_produto_de_verdade(erp, cena):
    """Pedido fake (Marco, 07/12): com o produto trocado por fake.fake antes da saída, o Físico
    que sai é o do fake.fake; o produto de verdade fica como estava. Pedido que ficou sem item
    nenhum sai sem baixar nada e sem ficar segurado."""
    produto(erp, "fake.fake", 50)
    dv = cena
    ligar(erp, dv)
    dv.pedido(1, 600, ("dg1.ci", 1))
    dv.pedidos[1]["itens"] = [{"codigo": "fake.fake", "quantidade": 1}]  # a troca da equipe
    dv.troca(1, 6, 21)
    dv.troca(1, 21, 15)  # Lançar estoque
    resumo = rodar(erp, dv)
    assert (resumo["baixas"], resumo["segurados"]) == (1, 0)
    assert fisico(erp, "fake.fake") == 49 and fisico(erp, "dg1.ci") == 10
    assert vinculos(erp, "fake.fake") == [("600", "1", "envio", Decimal(-1))]
    dv.pedido(2, 601)
    dv.troca(2, 6, 21)
    dv.troca(2, 21, 15)
    resumo = rodar(erp, dv)
    assert resumo["segurados"] == 0 and segurados(erp) == {}
    assert [fisico(erp, s) for s in ("fake.fake", "dg1.ci", "a3.ci")] == [49, 10, 10]



# ---------------------------------------------------- o produto alterado depois da saída (11/12)


def test_produto_trocado_depois_da_saida_devolve_o_antigo_e_baixa_o_novo(erp, cena):
    """Marco, 11/12/2026: alterar, incluir e tirar produto do pedido "em qualquer etapa sem
    travas". Depois da saída, o Físico acompanha: o que saiu do pedido volta e o que entrou sai."""
    dv = cena
    ligar(erp, dv)
    dv.pedido(1, 700, ("dg1.ci", 2))
    dv.troca(1, 21, 15)
    assert rodar(erp, dv)["baixas"] == 1 and fisico(erp, "dg1.ci") == 8
    quando = dv.relogio + timedelta(hours=3)
    dv.altera(1, ("a3.ci", 2), quando=quando)
    resumo = rodar(erp, dv)
    assert (resumo["acertos"], resumo["acertos_segurados"]) == (1, [])
    assert "acertos_erro" not in resumo
    assert (fisico(erp, "dg1.ci"), fisico(erp, "a3.ci")) == (10, 8)
    assert vinculos(erp, "dg1.ci") == [
        ("700", "2", "envio", Decimal(-2)),
        ("700", "2", "estorno", Decimal(2)),
    ]
    assert vinculos(erp, "a3.ci") == [("700", "2", "envio", Decimal(-2))]
    guardado = livro(erp, 1)
    assert guardado["estado"] == "baixada"
    assert (guardado["pecas"], guardado["itens"]) == (
        '{"a3.ci":"2"}',
        '[{"codigo":"a3.ci","quantidade":2}]',
    )
    # A Movimentação põe o acerto na hora da alteração, com o motivo do pedido.
    with erp.connection() as db:
        movimentos = [
            (row["sku"], row["reason"], row["created_at"])
            for row in db.execute(
                "SELECT sku,reason,created_at FROM movements WHERE reason LIKE ? ORDER BY sku",
                ("%produto alterado",),
            )
        ]
    assert movimentos == [
        ("a3.ci", "Pedido 700: produto alterado", iso(quando)),
        ("dg1.ci", "Pedido 700: produto alterado", iso(quando)),
    ]
    # A rodada seguinte não repete; o estorno do pedido devolve o que ele tem agora.
    assert rodar(erp, dv)["acertos"] == 0
    assert (fisico(erp, "dg1.ci"), fisico(erp, "a3.ci")) == (10, 8)
    dv.troca(1, 15, 21)  # Em andamento → Em digitação: Estornar estoque
    assert rodar(erp, dv)["voltas"] == 1
    assert (fisico(erp, "dg1.ci"), fisico(erp, "a3.ci")) == (10, 10)


def test_incluir_e_tirar_depois_da_saida_so_mexem_na_linha_que_mudou(erp, cena):
    dv = cena
    ligar(erp, dv)
    dv.pedido(1, 701, ("dg1.ci", 1), ("a3.ci", 1))
    dv.troca(1, 21, 15)
    rodar(erp, dv)
    assert [fisico(erp, s) for s in ("dg1.ci", "a3.ci", "a19.ci")] == [9, 9, 10]
    dv.altera(1, ("dg1.ci", 1), ("a3.ci", 1), ("a19.ci", 1))  # Incluir
    assert rodar(erp, dv)["acertos"] == 1
    assert [fisico(erp, s) for s in ("dg1.ci", "a3.ci", "a19.ci")] == [9, 9, 9]
    assert vinculos(erp, "dg1.ci") == [("701", "1", "envio", Decimal(-1))]  # a linha que ficou
    dv.altera(1, ("dg1.ci", 1), ("a19.ci", 1))  # Tirar
    assert rodar(erp, dv)["acertos"] == 1
    assert [fisico(erp, s) for s in ("dg1.ci", "a3.ci", "a19.ci")] == [9, 10, 9]
    assert vinculos(erp, "a3.ci") == [
        ("701", "1", "envio", Decimal(-1)),
        ("701", "1", "estorno", Decimal(1)),
    ]
    assert livro(erp, 1)["pecas"] == '{"a19.ci":"1","dg1.ci":"1"}'


def test_kit_trocado_por_outro_com_a_mesma_peca_so_mexe_na_diferenca(erp, cena):
    dv = cena
    ligar(erp, dv)
    kit(erp, "dg1.ci+a3.ci", ("dg1.ci", 1), ("a3.ci", 1))
    dv.pedido(1, 702, ("dg1.ci+a3.ci+a19.ci", 1))
    dv.troca(1, 21, 15)
    rodar(erp, dv)
    assert [fisico(erp, s) for s in ("dg1.ci", "a3.ci", "a19.ci")] == [9, 9, 9]
    dv.altera(1, ("dg1.ci+a3.ci", 1))
    assert rodar(erp, dv)["acertos"] == 1
    assert [fisico(erp, s) for s in ("dg1.ci", "a3.ci", "a19.ci")] == [9, 9, 10]
    assert vinculos(erp, "dg1.ci") == [("702", "1", "envio", Decimal(-1))]
    assert vinculos(erp, "a19.ci") == [
        ("702", "1", "envio", Decimal(-1)),
        ("702", "1", "estorno", Decimal(1)),
    ]


def test_acerto_sem_saldo_do_novo_nao_grava_nada_e_tenta_de_novo(erp, cena):
    dv = cena
    ligar(erp, dv)
    produto(erp, "x9.ci")  # existe, sem saldo
    dv.pedido(1, 703, ("dg1.ci", 1))
    dv.pedido(2, 704, ("dg1.ci", 1))
    dv.troca(1, 21, 15)
    dv.troca(2, 21, 15)
    rodar(erp, dv)
    dv.altera(1, ("x9.ci", 1))
    dv.altera(2, ("naotem.ci", 1))  # código que o Estoque não tem
    resumo = rodar(erp, dv)
    assert resumo["acertos"] == 0 and len(resumo["acertos_segurados"]) == 2
    assert resumo["acertos_segurados"][0].startswith("703: ")
    assert resumo["acertos_segurados"][1].startswith("704: naotem.ci")
    assert (fisico(erp, "dg1.ci"), fisico(erp, "x9.ci")) == (8, 0)  # nada voltou nem saiu
    assert livro(erp, 1)["pecas"] == '{"dg1.ci":"1"}' and segurados(erp) == {}
    erp.command(
        str(uuid4()), "stock.own.post", {"sku": "x9.ci", "type": "E", "quantity": 3, "note": None}
    )
    resumo = rodar(erp, dv)
    assert resumo["acertos"] == 1 and len(resumo["acertos_segurados"]) == 1
    assert (fisico(erp, "dg1.ci"), fisico(erp, "x9.ci")) == (9, 2)


def test_alteracao_antes_da_saida_ou_em_pedido_que_nao_esta_baixado_nao_acerta(erp, cena):
    dv = cena
    ligar(erp, dv)
    dv.pedido(1, 705, ("dg1.ci", 1))
    dv.altera(1, ("a3.ci", 1))  # antes de sair: a baixa já sai com o item de agora
    dv.troca(1, 21, 15)
    resumo = rodar(erp, dv)
    assert (resumo["baixas"], resumo["acertos"]) == (1, 0)
    assert (fisico(erp, "dg1.ci"), fisico(erp, "a3.ci")) == (10, 9)
    dv.pedido(2, 706, ("dg1.ci", 1))
    dv.troca(2, 21, 15)
    rodar(erp, dv)
    dv.troca(2, 15, 21)  # estornado: o livro diz "voltou"
    rodar(erp, dv)
    dv.altera(2, ("a19.ci", 1))
    assert rodar(erp, dv)["acertos"] == 0
    assert (fisico(erp, "dg1.ci"), fisico(erp, "a19.ci")) == (10, 10)
    # A mesma alteração lida de novo com os itens iguais aos do livro: nada.
    dv.pedido(3, 707, ("dg1.ci", 1))
    dv.troca(3, 21, 15)
    rodar(erp, dv)
    dv.altera(3, ("dg1.ci", 1))
    assert rodar(erp, dv)["acertos"] == 0 and fisico(erp, "dg1.ci") == 9


def test_pedido_fake_sem_produto_depois_da_saida_devolve_todas_as_pecas(erp, cena):
    """17/12/2026 (Eduardo: "quando clicamos em excluir, ele sai e fica zerado no pedido porque e
    fake e volta para o estoque normal"): a lixeira do único produto depois da saída, com o pedido
    já Entregue (o acerto não olha a situação). O espelho do DaVinci fica com a linha do pedido
    sem item e a leitura traz `itens` nulo (o json_agg do FILTER sem linha): tudo o que o pedido
    baixou volta ao Físico como estorno, com o motivo do acerto, e o livro fica sem peça."""
    dv = cena
    ligar(erp, dv)
    dv.pedido(1, 710, ("dg1.ci+a3.ci+a19.ci", 1), ("dg1.ci", 2))
    dv.troca(1, 21, 15)
    assert rodar(erp, dv)["baixas"] == 1
    assert [fisico(erp, s) for s in ("dg1.ci", "a3.ci", "a19.ci")] == [7, 9, 9]
    dv.troca(1, 15, 83953)  # Em andamento → Entregue: nenhuma caixinha de estoque
    rodar(erp, dv)
    assert livro(erp, 1)["estado"] == "baixada"
    # A conta do acerto com o pedido sem item: nenhuma peça fica fora do Físico.
    with erp.connection() as db:
        assert bp.planejar_acerto(db, bp._livro(db, 1), [], 1) == {}
        assert bp.planejar_acerto(db, bp._livro(db, 1), None, 1) == {}
    quando = dv.relogio + timedelta(hours=2)
    dv.altera(1, quando=quando)
    dv.pedidos[1]["itens"] = None
    resumo = rodar(erp, dv)
    assert (resumo["acertos"], resumo["acertos_segurados"]) == (1, [])
    assert [fisico(erp, s) for s in ("dg1.ci", "a3.ci", "a19.ci")] == [10, 10, 10]
    assert fisico(erp, "dg1.cd") == 50
    assert vinculos(erp, "dg1.ci") == [
        ("710", "3", "envio", Decimal(-3)),
        ("710", "3", "estorno", Decimal(3)),
    ]
    assert vinculos(erp, "a19.ci")[-1] == ("710", "1", "estorno", Decimal(1))
    guardado = livro(erp, 1)
    assert (guardado["estado"], guardado["pecas"], guardado["itens"]) == ("baixada", "{}", "[]")
    with erp.connection() as db:
        motivos = {
            row["reason"]
            for row in db.execute(
                "SELECT reason FROM movements WHERE reason LIKE ?", ("%produto alterado",)
            )
        }
    assert motivos == {"Pedido 710: produto alterado"}
    # A rodada seguinte não devolve de novo; um estorno depois não tem o que devolver.
    assert rodar(erp, dv)["acertos"] == 0
    dv.troca(1, 83953, 21)
    rodar(erp, dv)
    assert [fisico(erp, s) for s in ("dg1.ci", "a3.ci", "a19.ci")] == [10, 10, 10]


def test_leitura_dos_alterados_que_falha_nao_para_a_rodada_das_trocas(erp, cena):
    dv = cena
    ligar(erp, dv)
    dv.pedido(1, 708, ("dg1.ci", 1))
    dv.troca(1, 21, 15)
    dv._alterados = lambda sql: (_ for _ in ()).throw(RuntimeError("sem a tabela"))
    resumo = rodar(erp, dv)
    assert (resumo["baixas"], resumo["acertos"], resumo["acertos_erro"]) == (1, 0, "RuntimeError")
    assert fisico(erp, "dg1.ci") == 9


def test_sql_dos_alterados_le_so_o_davinci_e_so_as_alteracoes_de_produto():
    sql = bp.sql_alterados("davinci", iso(CORTE))
    assert sql.startswith(bp.MARCA + " alterados */ SELECT ")
    assert '"davinci".pedido_alteracoes' in sql and "'produto_removido_pendente'" not in sql
    assert "x.tipo IN ('produto_trocado','produto_incluido','produto_removido')" in sql
    assert "lancar_estoque" in sql and f"LIMIT {bp.LIMITE_ALTERADOS}" in sql
    assert not re.search(r"\b(insert|update|delete)\b", sql, re.I)


def test_comando_do_acerto_so_pelo_proprio_erp_e_com_a_chave_ligada(erp, cena):
    dv = cena
    with pytest.raises(ERPError) as recusa:
        erp.command(
            str(uuid4()),
            "stock.baixa.acerto",
            {"gravacao": "x", "bling_id": 1, "numero": "1", "quando": iso(CORTE), "itens": []},
        )
    assert recusa.value.code == "baixa_desligada"
    assert "stock.baixa.acerto" in bp.COMMANDS and "stock.baixa.acerto" in bp.SEM_PREVIA
    ligar(erp, dv)
    with pytest.raises(ERPError) as recusa:
        erp.command(str(uuid4()), "stock.baixa.acerto", {"gravacao": "x", "outro": 1})
    assert recusa.value.code == "baixa_campos"

