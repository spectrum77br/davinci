"""M-531 (06/12/2026): os kits com "+" no código que estão Simples viram Composto (roteiro
app/erp_local/kits_composto_m531.py).

Banco SQLite temporário, sem rede: os pedidos e o Bling de agora vêm de arquivos (--pedidos-json,
--bling-agora-json). O saldo dos produtos é posto como o robô copiava do Bling até 03/12
(stock.mirror, "Espelho do Bling") e a cópia guardada (bling_mirror_stock); o kit Simples com "+"
de antes da trava é gravado direto na tabela, como a carga do Bling fez.
"""

import io
import json
import sqlite3
from decimal import Decimal
from uuid import uuid4

import pytest

from app.erp_local import bling_mirror, estoque_proprio
from app.erp_local import kits_composto_m531 as m
from app.erp_local.core import ERPError

MALA = "b110.20+a075+bp003+a076"
MALA2 = "b098.20+a075+bp003+a076"
CEL = "dg1029.pi+a003.pi+a004.pi"
COPIADO_EM = "2026-12-03 13:08:38.123+00"
# (Estoque, Reservado) como a última cópia do Bling (os kits = o menor das peças).
PECAS = {
    "a075": (20, 2),
    "bp003": (20, 1),
    "a076": (15, 4),
    "b110.20": (13, 2),
    "b098.20": (8, 1),
    "dg1029.pi": (30, 0),
    "a003.pi": (9, 0),
    "a004.pi": (12, 0),
}
KITS = {MALA: (13, 2), MALA2: (8, 1), CEL: (15, 6)}


@pytest.fixture(autouse=True)
def ponte(monkeypatch):
    """O saldo de teste é posto com a ponte ligada (stock.mirror); o roteiro roda com ela cortada,
    como na produção (ERP_ESTOQUE_PONTE=0)."""
    monkeypatch.delenv(estoque_proprio.ENV, raising=False)


def cortar(monkeypatch):
    monkeypatch.setenv(estoque_proprio.ENV, "0")


def legacy(erp, sku, name="Kit marcado como Simples"):
    with erp.connection() as db:
        db.execute("INSERT INTO products VALUES (?,?,?,?)", (sku, name, "simple", "[]"))


def part(erp, sku):
    erp.command(str(uuid4()), "product.create", {"sku": sku, "name": "Peça " + sku})


def espelho(erp, sku, physical, reserved, copia=True):
    """O saldo como o robô copiava do Bling (stock.mirror) e a cópia guardada dele."""
    erp.command(
        str(uuid4()),
        "stock.mirror",
        {"sku": sku, "physical": str(physical), "reserved": str(reserved)},
    )
    if copia:
        with erp.connection() as db:
            db.executescript(bling_mirror.SCHEMA)
            db.execute(
                "INSERT OR REPLACE INTO bling_mirror_stock VALUES (?,?,?,?)",
                (sku, str(physical - reserved), str(reserved), COPIADO_EM),
            )


def cenario(erp, kits=KITS):
    for sku, (fis, res) in PECAS.items():
        part(erp, sku)
        espelho(erp, sku, fis, res)
    for sku, (fis, res) in kits.items():
        legacy(erp, sku)
        espelho(erp, sku, fis, res)


def agora_igual(erp):
    """O Bling de agora igual à última cópia."""
    with erp.connection() as db:
        return [
            {"sku": r["sku"], "disponivel": r["available"], "reservado": r["reserved"]}
            for r in db.execute("SELECT sku,available,reserved FROM bling_mirror_stock")
        ]


def pedido(numero, situacao, *itens, data="2026-12-05"):
    return {
        "numero": numero,
        "data": data,
        "situacao": situacao,
        "itens": [{"sku": s, "quantidade": str(q)} for s, q in itens],
    }


def rodar(tmp_path, erp, *extra, pedidos=(), agora=None):
    arquivo_p = tmp_path / f"pedidos-{uuid4().hex}.json"
    arquivo_p.write_text(json.dumps(list(pedidos)), encoding="utf-8")
    arquivo_a = tmp_path / f"agora-{uuid4().hex}.json"
    arquivo_a.write_text(
        json.dumps(agora if agora is not None else agora_igual(erp)), encoding="utf-8"
    )
    argv = [
        "--database",
        str(erp.database),
        "--pedidos-json",
        str(arquivo_p),
        "--bling-agora-json",
        str(arquivo_a),
        *extra,
    ]
    out = io.StringIO()
    code = m.rodar(m._argumentos(argv), out)
    return code, out.getvalue()


def saldo(erp, sku):
    with erp.connection() as db:
        row = db.execute(
            "SELECT physical,reserved FROM balances WHERE sku=? AND depot='geral'", (sku,)
        ).fetchone()
    return (Decimal(row[0]), Decimal(row[1])) if row else None


def produto(erp, sku):
    with erp.connection() as db:
        row = db.execute("SELECT kind,components FROM products WHERE sku=?", (sku,)).fetchone()
        est = db.execute(
            "SELECT version,data FROM product_structures WHERE sku=?", (sku,)
        ).fetchone()
        hist = db.execute(
            "SELECT version,data FROM product_structure_history WHERE sku=? ORDER BY version",
            (sku,),
        ).fetchall()
    return {
        "kind": row["kind"],
        "components": json.loads(row["components"] or "[]"),
        "versao": est["version"] if est else 0,
        "estrutura": json.loads(est["data"]) if est else None,
        "historico": [(h["version"], json.loads(h["data"]).get("reason")) for h in hist],
    }


def foto(erp):
    """Tudo que o roteiro poderia mudar (para conferir que a simulação não muda nada)."""
    with erp.connection() as db:
        return [
            db.execute(f"SELECT count(*) FROM {t}").fetchone()[0]  # noqa: S608
            for t in ("events", "movements", "product_structures", "movement_orders")
        ] + [
            [tuple(r) for r in db.execute("SELECT sku,kind FROM products ORDER BY sku")],
            [tuple(r) for r in db.execute("SELECT * FROM balances ORDER BY sku,depot")],
        ]


def links(erp, sku):
    with erp.connection() as db:
        return [
            dict(r)
            for r in db.execute(
                "SELECT o.number,o.quantity,o.source,o.note,o.who,m.physical_delta "
                "FROM movement_orders o JOIN movements m ON m.id=o.movement_id WHERE m.sku=? "
                "ORDER BY o.rowid",
                (sku,),
            )
        ]


# ---- a regra do dono


def test_a_regra_acha_o_mais_e_os_tamanhos_em_sequencia_inclusive_inativo(erp):
    assert m.pela_regra(MALA) and m.pela_regra("b020.12.20") and m.pela_regra(CEL)
    assert not m.pela_regra("b020.20") and not m.pela_regra("dg1029.pi")
    assert m.pecas_do_codigo("b020.12.20") == {"b020.12": 1, "b020.20": 1}
    assert m.pecas_do_codigo("b049.8.12.20.24+a075") == {
        "b049.8": 1,
        "b049.12": 1,
        "b049.20": 1,
        "b049.24": 1,
        "a075": 1,
    }
    assert m.pecas_do_codigo("x1+x1+x2") == {"x1": 2, "x2": 1}
    assert m.tag_do_codigo(CEL) == ".pi" and m.tag_do_codigo(MALA) == ".cd"
    cenario(erp)
    legacy(erp, "zz1.pi+zz2.pi", "Inativo com +")
    erp.command(
        str(uuid4()),
        "product.update",
        {"sku": "zz1.pi+zz2.pi", "version": 0, "data": {"status": "inactive"}},
    )
    legacy(erp, "b020.12.20", "Duas malas")
    db = m.abrir_leitura(erp.database)
    try:
        base = m.ler_base(db)
        achados = m.candidatos(db, base)
        assert base.situacao(db, "zz1.pi+zz2.pi") == "inactive"
    finally:
        db.close()
    assert achados == sorted([MALA, MALA2, CEL, "zz1.pi+zz2.pi", "b020.12.20"])
    assert "demo.kit" not in achados  # Composto não entra


# ---- simular


def test_simular_mostra_o_plano_e_nao_grava_nada(tmp_path, erp, monkeypatch):
    cenario(erp)
    cortar(monkeypatch)
    antes = foto(erp)
    pedidos = [
        pedido("9001", "6", (MALA, 1)),
        pedido("9002", "9", (MALA, 1), data="2026-11-20"),
        pedido("9003", "83955", (MALA2, 1)),
        pedido("9004", "12", (CEL, 1)),
        pedido("9005", "21", ("b110.20", 1)),
    ]
    code, texto = rodar(tmp_path, erp, pedidos=pedidos)
    assert code == 0
    assert foto(erp) == antes
    assert "SIMULAÇÃO: nada foi gravado" in texto
    assert f"== {MALA} — Mala, ativo, do pedido" in texto
    assert f'c) Saída 13 (obs. "{m.OBS_SAIDA}") → Estoque 0' in texto
    assert "d) Formato Composto, Estrutura v0 → v1: 1 b110.20 + 1 a075 + 1 bp003 + 1 a076" in texto
    # item a): situação de cada pedido
    assert "pedido 9001 · 05/12/2026 · Em aberto (em aberto)" in texto
    assert "pedido 9002 · 20/11/2026" in texto and "(faturado/saiu)" in texto
    assert "(a cancelar)" in texto and "(cancelado)" in texto
    assert "pedido 9002 · 20/11/2026" in texto and "→ não refaz" in texto
    assert (
        "dg1029.pi (.pi): Reservado no ERP 0 · pedidos em aberto pedem 0 · na leitura também "
        "0 faturados/saíram e 1 cancelados"
    ) in texto
    # o banco aberto para a simulação recusa escrita
    db = m.abrir_leitura(erp.database)
    try:
        with pytest.raises(sqlite3.OperationalError):
            db.execute("UPDATE products SET kind='kit' WHERE sku=?", (MALA,))
    finally:
        db.close()


def test_sem_o_davinci_a_simulacao_usa_a_copia_do_erp_e_o_gravar_para(tmp_path, erp, monkeypatch):
    cenario(erp)

    def falhou(sql):
        raise ERPError("source_unavailable", "Não foi possível ler o espelho do Bling.", 502)

    monkeypatch.setattr(bling_mirror, "read_local", falhou)
    argv = ["--database", str(erp.database)]
    out = io.StringIO()
    assert m.rodar(m._argumentos(argv), out) == 0
    assert "ATENÇÃO: o DaVinci não respondeu" in out.getvalue()
    antes = foto(erp)
    with pytest.raises(m.M531Error, match="Não li os pedidos do DaVinci"):
        m.rodar(m._argumentos([*argv, "--gravar"]), io.StringIO())
    assert foto(erp) == antes
    assert m.main([*argv, "--gravar"]) == 1


# ---- gravar


def test_gravar_mala_e_celular_viram_composto_sem_pedido_do_kit(tmp_path, erp, monkeypatch):
    cenario(erp)
    cortar(monkeypatch)
    pecas_antes = {s: saldo(erp, s) for s in PECAS}
    code, texto = rodar(tmp_path, erp, "--gravar", "--quem", "Fulano")
    assert code == 0, texto
    for sku, pecas in (
        (MALA, ["b110.20", "a075", "bp003", "a076"]),
        (MALA2, ["b098.20", "a075", "bp003", "a076"]),
        (CEL, ["dg1029.pi", "a003.pi", "a004.pi"]),
    ):
        p = produto(erp, sku)
        assert p["kind"] == "kit"
        assert [(c["sku"], Decimal(c["quantity"])) for c in p["estrutura"]["components"]] == [
            (x, Decimal(1)) for x in pecas
        ]
        assert sorted(c["sku"] for c in p["components"]) == sorted(pecas)
        assert p["versao"] == 1
        assert p["historico"] == [(0, ""), (1, "Troca de Formato pela ficha")]
        assert saldo(erp, sku) == (0, 0)
    # A Saída de cada kit, com o número S, a observação e quem.
    saida = links(erp, MALA)
    assert len(saida) == 1
    assert saida[0]["source"] == "saida" and saida[0]["number"].startswith("S")
    assert saida[0]["quantity"] == "13" and Decimal(saida[0]["physical_delta"]) == -13
    assert saida[0]["note"] == m.OBS_SAIDA and saida[0]["who"] == "Fulano"
    assert links(erp, CEL)[0]["quantity"] == "15"
    # Sem pedido do kit: as peças não mudam (nem Estoque nem Reservado).
    assert {s: saldo(erp, s) for s in PECAS} == pecas_antes
    # O Reservado tirado do kit fica no razão, com quem.
    with erp.connection() as db:
        tirado = db.execute(
            "SELECT m.reserved_delta,m.reason,e.actor,e.kind FROM movements m JOIN events e "
            "ON e.operation_key=m.operation_key WHERE m.sku=? AND m.reason=?",
            (CEL, m.MOTIVO_TIRAR),
        ).fetchone()
        copia = db.execute(f"SELECT sku,passos FROM {m.COPIA} ORDER BY id").fetchall()  # noqa: S608
        proprio = db.execute(
            "SELECT 1 FROM catalog_own_fields WHERE sku=? AND field='structure'", (MALA,)
        ).fetchone()
    assert Decimal(tirado["reserved_delta"]) == -6
    assert tirado["actor"] == "Fulano" and tirado["kind"] == m.EVENTO_RESERVA
    # Malas primeiro, na ordem do pedido; uma linha de cópia por código.
    assert [r["sku"] for r in copia] == [MALA, MALA2, CEL]
    assert proprio  # a leitura do Bling não troca mais as peças
    # Rodar de novo não refaz nada.
    code, texto = rodar(tmp_path, erp, "--gravar")
    assert texto.count("pulado — já é Composto") == 3
    assert {s: saldo(erp, s) for s in PECAS} == pecas_antes


def test_pedido_em_aberto_do_kit_reserva_so_o_que_falta_e_nao_repete(tmp_path, erp, monkeypatch):
    cenario(erp)
    cortar(monkeypatch)
    pedidos = [
        # em aberto com o kit: a075 tem 2 reservados e só 9010 e 9011 pedem a075 (2) → já
        # coberto; a076 tem 4 e pedem 2 → coberto; bp003 tem 1 e pedem 2 → falta 1 (vai no 9010:
        # b110 vem antes de b098 no pedido); b110.20 tem 2, pedem 1 (9010) + 1 (9012 sozinho) →
        # coberto; b098.20 tem 1 e pedem 1 → coberto.
        pedido("9010", "6", (MALA, 1), data="2026-12-04"),
        pedido("9011", "21", (MALA2, 1), data="2026-12-05"),
        pedido("9012", "21", ("b110.20", 1)),
        # o celular: o kit tinha 6 reservados (o Bling segurava no kit); nas peças, 0 → reserva
        pedido("9013", "83965", (CEL, 2)),
        # não refaz: faturado, cancelado, aguardando cancelamento
        pedido("9014", "9", (MALA, 1)),
        pedido("9015", "12", (MALA, 1)),
        pedido("9016", "83955", (CEL, 1)),
    ]
    code, texto = rodar(tmp_path, erp, "--gravar", pedidos=pedidos)
    assert code == 0, texto
    assert saldo(erp, "a075") == (20, 2)
    assert saldo(erp, "a076") == (15, 4)
    assert saldo(erp, "bp003") == (20, 2)  # +1 (a parte que faltava)
    assert saldo(erp, "b110.20") == (13, 2)
    assert saldo(erp, "b098.20") == (8, 1)
    assert saldo(erp, "dg1029.pi") == (30, 2)
    assert saldo(erp, "a003.pi") == (9, 2)
    assert saldo(erp, "a004.pi") == (12, 2)
    with erp.connection() as db:
        refeitas = [
            (json.loads(r["payload"])["pedido"], json.loads(r["payload"])["sku"])
            for r in db.execute(
                "SELECT payload FROM events WHERE kind=? AND operation_key LIKE '%:e:%' "
                "ORDER BY rowid",
                (m.EVENTO_RESERVA,),
            )
        ]
    assert sorted(refeitas) == sorted(
        [("9010", "bp003"), ("9013", "dg1029.pi"), ("9013", "a003.pi"), ("9013", "a004.pi")]
    )
    assert not any(p in {"9014", "9015", "9016"} for p, _ in refeitas)
    # De novo: os códigos já são Composto e nada é reservado outra vez.
    rodar(tmp_path, erp, "--gravar", pedidos=pedidos)
    assert saldo(erp, "bp003") == (20, 2) and saldo(erp, "a003.pi") == (9, 2)


def test_dois_kits_no_mesmo_pedido_reservam_a_peca_de_cada_um(erp):
    """Nunca a mesma peça duas vezes para o mesmo pedido e o mesmo kit; dois kits que levam a
    mesma peça no mesmo pedido pedem uma de cada."""
    cenario(erp)
    pedidos = m._normalizar_pedidos([pedido("9020", "6", (MALA, 1), (MALA2, 1))])
    db = m.abrir_leitura(erp.database)
    try:
        base = m.ler_base(db)
        planos = m.planejar(db, base, pedidos, None, [MALA, MALA2])
        # a075 tem 2 reservados e o pedido pede 2: coberto; bp003 tem 1, pede 2: 1 novo, no
        # primeiro código da ordem do pedido (b110 vem antes de b098)
        novas = [(p.sku, x) for p in planos for x in p.novas]
        assert novas == [(MALA, ("9020", "bp003", Decimal(1)))]
        cobertas = {(p.sku, c[1]) for p in planos for c in p.cobertas}
        assert (MALA2, "bp003") in cobertas and (MALA, "a075") in cobertas
        assert planos[0].pecas_depois["bp003"] == 2 and planos[1].pecas_antes["bp003"] == 2
        # Já refeita por uma rodada que não foi desfeita (a peça já tem a reserva): não refaz.
        base.saldos["bp003"] = (Decimal(20), Decimal(2))
        feitos = {("9020", MALA, "bp003")}
        planos = m.planejar(db, base, pedidos, None, [MALA, MALA2], feitos=feitos)
        assert not [x for p in planos for x in p.novas]
        assert ("9020", "bp003", Decimal(1), "já refeita antes") in planos[0].cobertas
    finally:
        db.close()


# ---- quando para


def test_para_o_codigo_com_kits_montados_ou_lancamento_e_segue_os_outros(
    tmp_path, erp, monkeypatch
):
    kits = {**KITS, "b071.20+a075+bp003+a076": (5, 0), "b113.20+a075+bp003+a076": (3, 0)}
    cenario(erp, kits)
    for sku in ("b071.20", "b113.20"):
        part(erp, sku)
        espelho(erp, sku, 3, 0)
    # b071: a cópia do Bling mostra 5 kits e a mala só 3 → kits montados?
    # MALA2: no Bling de agora o kit passa do que as peças dão.
    agora = [r if r["sku"] != MALA2 else {**r, "disponivel": "50"} for r in agora_igual(erp)]
    # b113: Entrada lançada no ERP no kit depois da cópia (com a ponte cortada).
    cortar(monkeypatch)
    erp.command(
        str(uuid4()),
        "stock.own.post",
        {"sku": "b113.20+a075+bp003+a076", "type": "E", "quantity": 1, "note": "teste"},
    )
    code, texto = rodar(tmp_path, erp, "--gravar", agora=agora)
    assert code == 0
    assert produto(erp, MALA)["kind"] == "kit" and produto(erp, CEL)["kind"] == "kit"
    for sku, frase in (
        ("b071.20+a075+bp003+a076", "kits montados? na última cópia do Bling"),
        (MALA2, "kits montados? no Bling agora o kit tem 50 disponíveis"),
        ("b113.20+a075+bp003+a076", "há lançamento feito no ERP no kit depois da cópia"),
    ):
        assert produto(erp, sku)["kind"] == "simple", sku
        assert frase in texto
    assert saldo(erp, "b071.20+a075+bp003+a076") == (5, 0)
    assert saldo(erp, MALA2) == (8, 1)
    assert saldo(erp, "b113.20+a075+bp003+a076") == (4, 0)


def test_para_com_peca_inativa_e_os_de_fora_do_pedido_so_com_incluir_outros(
    tmp_path, erp, monkeypatch
):
    cenario(erp, {MALA: (13, 2)})
    # como os dg1052: inativo, peça inativa
    part(erp, "dg1052.pi")
    espelho(erp, "dg1052.pi", 3, 3)
    erp.command(
        str(uuid4()),
        "product.update",
        {"sku": "dg1052.pi", "version": 0, "data": {"status": "inactive"}},
    )
    legacy(erp, "dg1052.pi+a003.pi")
    espelho(erp, "dg1052.pi+a003.pi", 81, 0)
    # fora do pedido e em ordem: tamanhos em sequência
    for sku in ("b020.12", "b020.20"):
        part(erp, sku)
        espelho(erp, sku, 4, 0)
    legacy(erp, "b020.12.20")
    espelho(erp, "b020.12.20", 4, 0)
    cortar(monkeypatch)
    code, texto = rodar(tmp_path, erp, "--gravar")
    assert "a peça dg1052.pi está inativa" in texto
    assert "FORA do pedido (achado pela regra)" in texto
    assert produto(erp, MALA)["kind"] == "kit"
    assert produto(erp, "b020.12.20")["kind"] == "simple"  # fora do pedido: não grava
    code, texto = rodar(tmp_path, erp, "--gravar", "--incluir-outros")
    assert produto(erp, "dg1052.pi+a003.pi")["kind"] == "simple"  # parou
    assert saldo(erp, "dg1052.pi+a003.pi") == (81, 0)
    p = produto(erp, "b020.12.20")
    assert p["kind"] == "kit"
    assert [c["sku"] for c in p["estrutura"]["components"]] == ["b020.12", "b020.20"]


def test_para_quando_o_comando_do_erp_pede_a_parte_com_tamanhos_inteira(tmp_path, erp, monkeypatch):
    """O product.to_kit pede cada parte do "+" inteira: "b049.8.12.20" cadastrado também é
    pedido inteiro, e a Estrutura daqui o divide por tamanho → a simulação já para (antes, o
    --gravar parava a rodada no meio com a recusa do ERP)."""
    kit = "b049.8.12.20+a075"
    for sku in ("b049.8", "b049.12", "b049.20", "a075", "b049.8.12.20"):
        part(erp, sku)
        espelho(erp, sku, 4, 0)
    legacy(erp, kit)
    espelho(erp, kit, 4, 0)
    cortar(monkeypatch)
    code, texto = rodar(tmp_path, erp, "--codigo", kit, "--gravar")
    assert code == 0, texto
    assert "o comando do ERP pede a peça b049.8.12.20 inteira" in texto
    assert f"{kit}: PARADO" in texto
    assert produto(erp, kit)["kind"] == "simple" and saldo(erp, kit) == (4, 0)


def test_recusa_do_erp_no_meio_nomeia_o_codigo_e_so_ele_volta(tmp_path, erp, monkeypatch):
    """Um código recusado no meio do --gravar: a transação dele volta inteira, os de antes ficam e
    a saída diz qual código parou (antes só "Parei: <frase do ERP>", sem o código)."""
    cenario(erp)
    cortar(monkeypatch)
    original = m._conferir_gravado

    def recusa_no_celular(plano, antes, depois):
        if plano.sku == CEL:
            raise ERPError("insufficient_stock", "Saldo livre insuficiente para a003.pi.", 409)
        return original(plano, antes, depois)

    monkeypatch.setattr(m, "_conferir_gravado", recusa_no_celular)
    code, texto = rodar(tmp_path, erp, "--gravar")
    assert code == 1
    assert f"{CEL}: NÃO GRAVADO — Saldo livre insuficiente para a003.pi." in texto
    assert produto(erp, MALA)["kind"] == "kit" and produto(erp, MALA2)["kind"] == "kit"
    assert produto(erp, CEL)["kind"] == "simple" and saldo(erp, CEL) == (15, 6)
    assert links(erp, CEL) == []
    with erp.connection() as db:
        copia = [r[0] for r in db.execute(f"SELECT sku FROM {m.COPIA} ORDER BY id")]  # noqa: S608
    assert copia == [MALA, MALA2]


# ---- desfazer


def test_desfazer_volta_como_antes_e_gravar_de_novo_funciona(tmp_path, erp, monkeypatch):
    cenario(erp)
    cortar(monkeypatch)
    pedidos = [pedido("9013", "6", (CEL, 2))]
    pecas_antes = {s: saldo(erp, s) for s in PECAS}
    kits_antes = {s: saldo(erp, s) for s in KITS}
    rodar(tmp_path, erp, "--gravar", pedidos=pedidos)
    assert saldo(erp, "a003.pi") == (9, 2)
    # simular o desfazer não muda nada
    antes = foto(erp)
    code, texto = rodar(tmp_path, erp, "--desfazer")
    assert foto(erp) == antes and "DESFAZER (simulação)" in texto
    assert f"== {CEL}" in texto and "tira 2 reservado de a003.pi (pedido 9013)" in texto
    code, texto = rodar(tmp_path, erp, "--desfazer", "--gravar")
    assert code == 0 and texto.count(": DESFEITO") == 3, texto
    assert {s: saldo(erp, s) for s in PECAS} == pecas_antes
    assert {s: saldo(erp, s) for s in KITS} == kits_antes
    for sku in KITS:
        p = produto(erp, sku)
        assert p["kind"] == "simple" and p["components"] == []
        assert p["versao"] == 2 and p["estrutura"]["mode"] == "physical"
        assert [v for v, _ in p["historico"]] == [0, 1, 2]
    entrada = links(erp, MALA)[-1]
    assert entrada["source"] == "entrada" and entrada["quantity"] == "13"
    assert entrada["note"].startswith("M-531 desfeito: volta o saldo de antes (S")
    with erp.connection() as db:
        assert (
            db.execute(
                f"SELECT count(*) FROM {m.COPIA} WHERE desfeito_em IS NULL"  # noqa: S608
            ).fetchone()[0]
            == 0
        )
        assert not db.execute(
            "SELECT 1 FROM catalog_own_fields WHERE sku=? AND field='structure'", (MALA,)
        ).fetchone()
    # nada mais a desfazer; gravar de novo refaz (Estrutura v3) e a reserva do pedido volta
    code, texto = rodar(tmp_path, erp, "--desfazer")
    assert "Nada a desfazer" in texto
    code, texto = rodar(tmp_path, erp, "--gravar", pedidos=pedidos)
    assert code == 0, texto
    assert produto(erp, CEL)["kind"] == "kit" and produto(erp, CEL)["versao"] == 3
    assert saldo(erp, "a003.pi") == (9, 2) and saldo(erp, CEL) == (0, 0)


def test_desfazer_nao_mexe_no_que_mudou_depois(tmp_path, erp, monkeypatch):
    cenario(erp, {CEL: (15, 6)})
    cortar(monkeypatch)
    pedidos = [pedido("9013", "6", (CEL, 2))]
    rodar(tmp_path, erp, "--gravar", pedidos=pedidos)
    # a reserva posta na peça já saiu (o pedido foi faturado e a reserva tirada à mão)
    with erp.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        m._evento_reserva(erp, db, "teste:baixa", "a003.pi", Decimal(-2), "teste", "teste")
        db.commit()
    code, texto = rodar(tmp_path, erp, "--desfazer", "--gravar")
    assert "NÃO dá: a peça a003.pi não tem mais as 2 reservadas pela M-531" in texto
    assert produto(erp, CEL)["kind"] == "kit"


def test_desfazer_nao_tenta_voltar_saldo_negativo(tmp_path, erp, monkeypatch):
    """Saldo de antes negativo (o passo c foi Entrada): a Saída do Estoque não deixa negativo, então
    a simulação do desfazer já diz que não dá (antes, o --gravar parava com a recusa da Saída)."""
    cenario(erp, {MALA: (13, 2)})
    cortar(monkeypatch)
    rodar(tmp_path, erp, "--gravar")
    with erp.connection() as db:
        row = db.execute(f"SELECT id,passos FROM {m.COPIA}").fetchone()  # noqa: S608
        passos = json.loads(row["passos"])
        passos["c"]["tipo"] = "E"
        db.execute(
            f"UPDATE {m.COPIA} SET passos=? WHERE id=?",  # noqa: S608
            (json.dumps(passos), row["id"]),
        )
    code, texto = rodar(tmp_path, erp, "--desfazer", "--gravar")
    assert code == 0, texto
    assert "o saldo de antes era negativo (-13)" in texto and ": NÃO DESFEITO" in texto
    assert produto(erp, MALA)["kind"] == "kit" and saldo(erp, MALA) == (0, 0)


def test_desfazer_recusado_com_a_m540_gravada_e_volta_quando_ela_e_desfeita(
    tmp_path, erp, monkeypatch
):
    """M-540: com a reserva pelos pedidos gravada (ou pela metade), devolver a reserva ao código do
    kit contaria em dobro com as peças; o desfazer para com o motivo, sem mexer em nada. Desfeita a
    M-540, ele volta a valer. (O caminho inteiro, com o roteiro da M-540, fica em
    test_reserva_pedidos_m540.)"""
    cenario(erp, {CEL: (15, 6)})
    cortar(monkeypatch)
    rodar(tmp_path, erp, "--gravar", pedidos=[pedido("9013", "6", (CEL, 2))])
    vazio = sqlite3.connect(":memory:")
    assert not m.m540_gravada(vazio)  # ERP de antes da M-540 (sem a tabela): não trava
    vazio.close()
    for estado in ("gravando", "gravada"):
        with erp.connection() as db:
            db.execute(f"DELETE FROM {m.COPIA_M540}")  # noqa: S608
            db.execute(
                f"INSERT INTO {m.COPIA_M540}(gravacao,feito_em,quem,estado,calculo,antes,alvo) "  # noqa: S608
                "VALUES ('g1','2026-12-07T09:00:00+00:00','teste',?,'{}','{}','{}')",
                (estado,),
            )
        antes = foto(erp)
        code, texto = rodar(tmp_path, erp, "--desfazer")
        assert f"NÃO dá: {m.MOTIVO_M540}" in texto, texto
        code, texto = rodar(tmp_path, erp, "--desfazer", "--gravar")
        assert f": NÃO DESFEITO — {m.MOTIVO_M540}" in texto, texto
        assert foto(erp) == antes and produto(erp, CEL)["kind"] == "kit"
    with erp.connection() as db:
        db.execute(f"UPDATE {m.COPIA_M540} SET estado='desfeita'")  # noqa: S608
    code, texto = rodar(tmp_path, erp, "--desfazer", "--gravar")
    assert code == 0 and texto.count(": DESFEITO") == 1, texto
    assert produto(erp, CEL)["kind"] == "simple" and saldo(erp, CEL) == (15, 6)


def test_gravar_recusado_com_a_m540_gravada(tmp_path, erp, monkeypatch):
    """Revisão da M-540 (06/12): com a reserva pelos pedidos gravada, uma rodada nova da M-531
    tiraria do código a reserva que é dos pedidos e a poria nas peças por fora do livro (presa nas
    peças). O --gravar para antes de tudo; a simulação avisa; o gravar_codigo também recusa (a
    M-540 gravada entre a simulação e o código). Desfeita a M-540, grava."""
    cenario(erp, {CEL: (15, 6)})
    cortar(monkeypatch)
    pedidos = [pedido("9013", "6", (CEL, 2))]
    with erp.connection() as db:
        db.execute(
            f"INSERT INTO {m.COPIA_M540}(gravacao,feito_em,quem,estado,calculo,antes,alvo) "  # noqa: S608
            "VALUES ('g1','2026-12-07T09:00:00+00:00','teste','gravada','{}','{}','{}')"
        )
    antes = foto(erp)
    code, texto = rodar(tmp_path, erp, pedidos=pedidos)
    assert code == 0 and f"AVISO: o --gravar para: {m.MOTIVO_GRAVAR_M540}." in texto, texto
    code, texto = rodar(tmp_path, erp, "--gravar", pedidos=pedidos)
    assert code == 1 and f"Parei: {m.MOTIVO_GRAVAR_M540}. Nada foi gravado." in texto, texto
    assert "GRAVANDO" not in texto
    assert foto(erp) == antes and produto(erp, CEL)["kind"] == "simple"
    # O gravar_codigo confere de novo, dentro da transação do código.
    with erp.connection() as db:
        db.execute("BEGIN")
        base = m.ler_base(db)
        lidos = m._normalizar_pedidos(pedidos)
        (plano,) = [
            p for p in m.planejar(db, base, lidos, None, [CEL], {CEL}, set()) if p.sku == CEL
        ]
        db.rollback()
    with pytest.raises(m.M531Error) as recusa:
        m.gravar_codigo(erp, plano, lidos, None, [CEL], {CEL}, "r1", "teste")
    assert str(recusa.value) == m.MOTIVO_GRAVAR_M540
    assert foto(erp) == antes
    with erp.connection() as db:
        db.execute(f"UPDATE {m.COPIA_M540} SET estado='desfeita'")  # noqa: S608
    code, texto = rodar(tmp_path, erp, "--gravar", pedidos=pedidos)
    assert code == 0 and produto(erp, CEL)["kind"] == "kit", texto


# ---- linha de comando


def test_main_so_o_codigo_escolhido_e_codigo_fora_da_regra_para(tmp_path, erp, monkeypatch, capsys):
    cenario(erp)
    cortar(monkeypatch)
    arquivo_p = tmp_path / "p.json"
    arquivo_p.write_text("[]", encoding="utf-8")
    arquivo_a = tmp_path / "a.json"
    arquivo_a.write_text(json.dumps(agora_igual(erp)), encoding="utf-8")
    base = [
        "--database",
        str(erp.database),
        "--pedidos-json",
        str(arquivo_p),
        "--bling-agora-json",
        str(arquivo_a),
    ]
    assert m.main([*base, "--codigo", MALA2.upper(), "--gravar"]) == 0
    assert produto(erp, MALA2)["kind"] == "kit"
    assert produto(erp, MALA)["kind"] == "simple" and produto(erp, CEL)["kind"] == "simple"
    assert m.main([*base, "--codigo", "demo.aparelho"]) == 1
    assert "Parei: demo.aparelho não é um dos códigos da M-531" in capsys.readouterr().err
    assert m.main(["--database", str(tmp_path / "nao-existe.sqlite3")]) == 1
    assert not (tmp_path / "nao-existe.sqlite3").exists()
