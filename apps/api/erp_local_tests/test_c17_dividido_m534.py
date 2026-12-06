"""M-534 (06/12/2026): o Uranyx C17 dividido em 6.9 e 6.52 (roteiro
app/erp_local/c17_dividido_m534.py), a parte do Produtos 2 (ERP).

Banco SQLite temporário, sem rede: o que o DaVinci tem (a cópia do Bling, as regras do produto)
vem de um arquivo (--davinci-json), e o DaVinci não é gravado. O saldo é posto como o robô copiava
do Bling até 03/12 (stock.mirror, com a ponte ligada); o roteiro roda com a ponte cortada
(ERP_ESTOQUE_PONTE=0), como na produção.
"""

# ruff: noqa: S608 — o nome da tabela da cópia é fixo (m.COPIA).
import io
import json
import sqlite3
from decimal import Decimal
from uuid import uuid4

import pytest

from app.erp_local import c17_dividido_m534 as m
from app.erp_local import estoque_proprio, product_details, product_tax

CORES = {"dg106": "Azul", "dg107": "Laranja", "dg108": "Prata"}
NOME_KIT = {
    "a001": "Fone",
    "a003": "Fone U9",
    "a004": "Relógio",
    "a003+a004": "Fone U9 + Relógio",
    "a004+a019": "Relógio + Tag",
    "a003+a019": "Fone + Tag",
    "a020": "Óculos",
    "a003+a019+a020": "Óculos + Fone + Tag",
}
# O Estoque do pedido (05/12) e o das peças; a003.ci com 2 reservados (a cópia congelada).
SALDOS = {
    **m.HOJE,
    "a001.ci": 300,
    "a003.ci": 102,
    "a004.ci": 89,
    "a019.ci": 97,
    "a020.ci": 68,
    "a001.sp": 10,
    "a003.sp": 10,
    "a004.sp": 10,
    "a019.sp": 10,
    "a020.sp": 10,
}
RESERVAS = {"a003.ci": 2}
EAN = "7894900011517"
NCM = "85171300"


@pytest.fixture(autouse=True)
def ponte(monkeypatch):
    """O saldo de teste é posto com a ponte ligada (stock.mirror); o roteiro roda com ela
    cortada, como na produção."""
    monkeypatch.delenv(estoque_proprio.ENV, raising=False)


def cortar(monkeypatch):
    monkeypatch.setenv(estoque_proprio.ENV, "0")


def nome(par, *, novo=False, comeco=m.NOME_ANTES):
    comeco = m.NOME_652 if novo else comeco
    resto = f" + {NOME_KIT['+'.join(par.acessorios)]}" if par.kit else ""
    return f"{comeco} - {par.cor}{resto}"


def cmd(erp, kind, payload):
    return erp.command(f"t:{uuid4().hex}", kind, payload, "teste")


def versao(erp, sku):
    with erp.connection() as db:
        return product_details.details(db, sku)["version"]


def cenario(erp, *, saldos=SALDOS, reservas=RESERVAS):
    """As peças, os 6 aparelhos 6.9 (com EAN, NCM, medidas e categoria) e os 48 kits 6.9."""
    cmd(erp, "category.save", {"data": {"name": "Celular"}})
    with erp.connection() as db:
        categoria = db.execute("SELECT id FROM own_categories WHERE name='Celular'").fetchone()[0]
    for sku in sorted(k for k in saldos if k.startswith("a")):
        cmd(erp, "product.create", {"sku": sku, "name": "Peça " + sku, "cost_price": "10"})
    for par in m.pares():
        if par.kit:
            continue
        for tag in m.TAGS:
            sku = par.codigo(tag)
            cmd(erp, "product.create", {"sku": sku, "name": nome(par), "cost_price": "635"})
            cmd(
                erp,
                "product.update",
                {
                    "sku": sku,
                    "version": versao(erp, sku),
                    "data": {"gtin": EAN, "unit": "UN", "gross_weight_kg": "0.45"},
                    "tax": {"version": 0, "data": {"ncm": NCM}, "reason": "teste"},
                    "category": {"version": 0, "category_id": categoria},
                },
            )
    for sku, fisico in saldos.items():
        cmd(
            erp,
            "stock.mirror",
            {"sku": sku, "physical": str(fisico), "reserved": str(reservas.get(sku, 0))},
        )
    for par in m.pares():
        if not par.kit:
            continue
        for tag in m.TAGS:
            cmd(
                erp,
                "product.create",
                {
                    "sku": par.codigo(tag),
                    "name": nome(par),
                    "kind": "kit",
                    "cost_price": "700",
                    "components": [{"sku": s, "quantity": "1"} for s in par.codigo(tag).split("+")],
                },
            )
    return categoria


def davinci(*, sem=(), estoque_652=199, nomes=None):
    """O DaVinci de um arquivo: os 54 códigos 6.52 na cópia do Bling (número 900000+), com o
    dg117.ci com 199 e 1 reservado (o pedido 312635), sem regras."""
    produtos = []
    for i, par_tag in enumerate((p, t) for p in m.pares() for t in m.TAGS):
        par, tag = par_tag
        cod = par.codigo(tag, novo=True)
        if cod in sem:
            continue
        produtos.append(
            {
                "id": str(uuid4()),
                "sku": cod,
                "name": (nomes or {}).get(cod, nome(par, novo=True)),
                "formato": "E" if par.kit else "S",
                "situacao": "A",
                "bling_product_id": str(900000 + i),
                "stock": str(estoque_652) if cod == "dg117.ci" else "0",
                "reserved_stock": "1" if cod == "dg117.ci" else "0",
                "updated_at": "2026-12-05 10:00:00.5+00",
            }
        )
    return {
        "produtos": produtos,
        "regras": {},
        "condicoes": [],
        "certificados": [],
        "sem_certificado": [],
        "condicoes_especiais": [],
        "midias": [],
        "prioridade_regras": [],
        "linhas": [],
        "nomes": {},
        "carga": None,
        "pedidos": [
            {
                "numero": "312635",
                "data": "2026-12-05",
                "situacao": "6",
                "sku": "dg117.ci",
                "quantidade": "1",
            }
        ],
    }


def rodar(tmp_path, erp, *extra, dados=None):
    arquivo = tmp_path / f"davinci-{uuid4().hex}.json"
    arquivo.write_text(json.dumps(dados if dados is not None else davinci()), encoding="utf-8")
    argv = ["--database", str(erp.database), "--davinci-json", str(arquivo), *extra]
    out = io.StringIO()
    code = m.rodar(m._argumentos(argv), out)
    return code, out.getvalue()


def fotos(erp):
    with erp.connection() as db:
        db.execute("BEGIN")
        return m.ler_erp(db)


def contagem(erp):
    with erp.connection() as db:
        return {
            t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
            for t in ("events", "movements", "products", "catalog_origin", "product_details")
        }


def foto(erp, sku):
    return fotos(erp)[sku]


def movimentacao(erp):
    """A Movimentação do Estoque: (código, quantidade, número, observação, quem)."""
    with erp.connection() as db:
        return [
            (r["sku"], r["physical_delta"], r["number"][0], r["note"], r["who"])
            for r in db.execute(
                "SELECT m.sku, m.physical_delta, o.number, o.note, o.who FROM movement_orders o"
                " JOIN movements m ON m.id = o.movement_id ORDER BY m.id"
            )
        ]


def test_simula_mostra_tudo_e_nao_grava(tmp_path, erp, monkeypatch):
    cenario(erp)
    cortar(monkeypatch)
    antes = contagem(erp)
    code, saida = rodar(tmp_path, erp)
    assert code == 0
    assert "SIMULAÇÃO (nada é gravado)" in saida
    assert "Conferências OK: pode seguir." in saida
    assert "2) RENOMEAR para 6.9 (54 códigos do Produtos 2):" in saida
    assert "3) CRIAR 6 códigos Simples" in saida and "4) CRIAR 48 códigos Composto" in saida
    assert "pedidos em aberto com código 6.52: 312635 de 2026-12-05 (dg117.ci x1)" in saida
    assert "dg117.ci no Bling: 1 reservado" in saida
    assert "Saída de 199 do dg108.ci: 291 → 92" in saida
    assert "Entrada de 199 no dg117.ci: 0 → 199" in saida
    assert "Kits sem produto no Bling (ficam sem número): nenhum" in saida
    # O previsto: o kit 6.52 com o fone U9 é o menor das peças (dg117.ci 199, a003.ci 102 − 2).
    depois = saida.split("6) DEPOIS (previsto):")[1]
    linha = next(x for x in depois.splitlines() if x.strip().startswith("dg117.ci+a003.ci "))
    assert '6.52" 16.128 - Prata + Fone U9' in linha and ".ci 102 (disp. 100" in linha
    assert "SIMULAÇÃO: nada foi gravado. Para gravar: --gravar." in saida
    assert contagem(erp) == antes
    assert foto(erp, "dg106.ci").nome == "Uranyx C17 16.128 - Azul"


def test_grava_renomeia_cria_copiando_e_lanca_o_estoque(tmp_path, erp, monkeypatch):
    categoria = cenario(erp)
    cortar(monkeypatch)
    antes = fotos(erp)
    code, saida = rodar(tmp_path, erp, "--gravar", "--quem", "Fulano")
    assert code == 0, saida
    assert "ERP: GRAVADO — 54 nomes, 54 códigos novos." in saida
    assert "DaVinci: não gravado (lido de arquivo)." in saida
    agora = fotos(erp)
    # 2) os 54 do 6.9: só o começo do nome; o resto igual (EAN, custo, peças, saldo).
    for par in m.pares():
        for tag in m.TAGS:
            v = agora[par.codigo(tag)]
            assert v.nome == nome(par, comeco=m.NOME_69)
            a = antes[par.codigo(tag)]
            assert (v.tipo, v.pecas, v.custo, v.gtin, v.situacao) == (
                a.tipo,
                a.pecas,
                a.custo,
                a.gtin,
                a.situacao,
            )
    # 3/4) os 54 do 6.52: nome, formato, custo, peças trocando só o aparelho, sem EAN, número.
    numeros = {p["sku"]: p["bling_product_id"] for p in davinci()["produtos"]}
    for par in m.pares():
        for tag in m.TAGS:
            n, v = agora[par.codigo(tag, novo=True)], agora[par.codigo(tag)]
            assert n.existe and n.situacao == "active"
            assert n.nome == nome(par, novo=True)
            assert (n.tipo, n.custo) == (v.tipo, v.custo)
            assert n.gtin == ""
            assert {p["sku"] for p in n.pecas} == (
                set(par.pecas(tag, novo=True)) if par.kit else set()
            )
            assert n.origem["bling_product_id"] == numeros[n.sku]
            assert n.origem["stock_state"] == ("derived" if par.kit else "known")
            assert n.origem["source_updated_at"] == "2026-12-05T10:00:00.500000+00:00"
            assert (n.categoria, n.medidas, n.fiscal["ncm"]) == (
                v.categoria,
                v.medidas,
                v.fiscal["ncm"],
            )
    assert agora["dg117.ci"].categoria == categoria and agora["dg117.ci"].fiscal["ncm"] == NCM
    assert agora["dg106.ci"].gtin == EAN  # o EAN do 6.9 não muda
    # 5) o estoque: dg108.ci 92 + dg117.ci 199 = 291; dg116/dg118 zerados; dg106/dg107 iguais.
    s = {k: (agora[k].fisico, agora[k].reservado) for k in m.HOJE}
    assert s == {
        "dg106.ci": ("146", "0"),
        "dg107.ci": ("181", "0"),
        "dg108.ci": ("92", "0"),
        "dg106.sp": ("3", "0"),
        "dg107.sp": ("5", "0"),
        "dg108.sp": ("5", "0"),
    }
    assert agora["dg117.ci"].fisico == "199" and agora["dg117.ci"].disponivel == "199"
    for sku in ("dg116.ci", "dg116.sp", "dg118.ci", "dg118.sp", "dg117.sp"):
        assert agora[sku].fisico == "0"
    # O kit 6.52 com o fone U9 sai das peças (a003.ci: 102, 2 reservados).
    assert (agora["dg117.ci+a003.ci"].estoque, agora["dg117.ci+a003.ci"].disponivel) == (
        "102",
        "100",
    )
    assert agora["dg108.ci+a003.ci"].estoque == "92"
    # A Movimentação: S e E com a observação e quem fez.
    assert movimentacao(erp) == [
        ("dg108.ci", "-199", "S", m.OBS, "Fulano"),
        ("dg117.ci", "199", "E", m.OBS, "Fulano"),
    ]
    with erp.connection() as db:
        quem = {
            r[0] for r in db.execute("SELECT actor FROM events WHERE operation_key LIKE 'm534:%'")
        }
        assert quem == {"Fulano"}
        copia = db.execute(f"SELECT * FROM {m.COPIA}").fetchall()
        assert len(copia) == 1 and copia[0]["desfeito_em"] is None
        passos = json.loads(copia[0]["passos"])
        assert len(passos["renomear"]) == 54 and len(passos["criar"]) == 54
        assert [p["tipo"] for p in passos["estoque"]] == ["S", "E"]
        assert json.loads(copia[0]["antes"])["dg106.ci"]["nome"] == "Uranyx C17 16.128 - Azul"
        # A ficha fiscal do 6.52 tem o histórico "Clonado de".
        assert product_tax.details(db, "dg118.ci")["data"]["ncm"] == NCM
    assert "6) DEPOIS (gravado):" in saida


def test_simula_avisa_as_linhas_que_nascem_na_tela_compras(tmp_path, erp, monkeypatch):
    """Revisão: a tela Compras MUDA (o Compras = Sim copiado faz a linha do 6.52 nascer
    sozinha); a simulação lista as linhas de hoje e as que nascem (`prever_compras`)."""
    cenario(erp)
    cortar(monkeypatch)
    dados = davinci()
    dados["compras"] = {
        "linhas": [["celular", "dg106.ci"], ["celular", "dg107.ci"], ["celular", "dg108.ci"]],
        "nascem": [
            {
                "categoria": "celular",
                "sku": c,
                "nome": f'Uranyx C17 6.52" 16.128 - {cor}',
                "custo": "635.00",
            }
            for c, cor in (("dg116.ci", "Laranja"), ("dg117.ci", "Prata"), ("dg118.ci", "Azul"))
        ],
    }
    code, saida = rodar(tmp_path, erp, dados=dados)
    assert code == 0
    compras = saida.split("Tela Compras (MUDA")[1].split("5) ESTOQUE")[0]
    assert "hoje: Celular dg106.ci, Celular dg107.ci, Celular dg108.ci" in compras
    assert "Nascem 3 linhas (as do 6.9 não mudam):" in compras
    assert "Celular  dg117.ci   'Uranyx C17 6.52\" 16.128 - Prata' custo 635,00" in compras
    assert "nada muda na Importação" not in saida.lower()
    # Sem a leitura do DaVinci (arquivo sem a previsão) ou com erro nela: diz, e não esconde.
    assert "não lida (DaVinci de arquivo)" in rodar(tmp_path, erp)[1]
    dados["compras"] = {"erro": "RuntimeError: leitura caiu"}
    assert (
        "NÃO CONSEGUI PREVER: RuntimeError: leitura caiu." in rodar(tmp_path, erp, dados=dados)[1]
    )
    # O texto do roteiro (o que a equipe lê antes de gravar) não diz mais que a Importação não muda.
    assert "TELA COMPRAS (a Importação) MUDA" in m.__doc__
    assert "Importação, outros produtos" not in m.__doc__


def test_rodar_de_novo_nao_refaz(tmp_path, erp, monkeypatch):
    cenario(erp)
    cortar(monkeypatch)
    assert rodar(tmp_path, erp, "--gravar")[0] == 0
    antes = contagem(erp)
    code, saida = rodar(tmp_path, erp)
    assert code == 0 and "O ERP JÁ ESTÁ GRAVADO pela M-534" in saida
    code, saida = rodar(tmp_path, erp, "--gravar")
    assert code == 0 and "ERP: já estava gravado" in saida
    assert contagem(erp) == antes


def test_desfazer_volta_o_estoque_exclui_os_novos_e_os_nomes(tmp_path, erp, monkeypatch):
    cenario(erp)
    cortar(monkeypatch)
    assert rodar(tmp_path, erp, "--gravar")[0] == 0
    # Alguém muda o nome de um kit 6.9 depois: fica como está.
    cmd(
        erp,
        "product.update",
        {
            "sku": "dg106.ci+a001.ci",
            "version": versao(erp, "dg106.ci+a001.ci"),
            "data": {"name": "Outro nome"},
        },
    )
    code, saida = rodar(tmp_path, erp, "--desfazer")
    assert code == 0 and "SIMULAÇÃO: nada foi desfeito" in saida
    assert "Excluir 54 códigos 6.52" in saida
    assert "fica (mexido depois): dg106.ci+a001.ci: nome agora 'Outro nome'" in saida
    assert foto(erp, "dg117.ci").fisico == "199"
    code, saida = rodar(tmp_path, erp, "--desfazer", "--gravar")
    assert code == 0, saida
    agora = fotos(erp)
    assert (agora["dg108.ci"].fisico, agora["dg117.ci"].fisico) == ("291", "0")
    assert all(agora[c].situacao == "deleted" for c in m.codigos_novos())
    assert agora["dg106.ci"].nome == "Uranyx C17 16.128 - Azul"
    assert agora["dg106.ci+a001.ci"].nome == "Outro nome"
    with erp.connection() as db:
        assert db.execute(f"SELECT desfeito_em FROM {m.COPIA}").fetchone()[0]
    # De novo: nada a desfazer; gravar outra vez para (os 6.52 existem, Excluídos).
    assert "nada a desfazer" in rodar(tmp_path, erp, "--desfazer")[1]
    code, saida = rodar(tmp_path, erp, "--gravar")
    assert code == 1 and "dg118.ci já existe no Produtos 2 (deleted)" in saida


@pytest.mark.parametrize(
    ("fisico", "reservado", "frase"),
    [
        (150, 0, "dg108.ci: Estoque 150, reservado 0, disponível 150"),
        (291, 100, "dg108.ci: Estoque 291, reservado 100, disponível 191"),
    ],
)
def test_para_sem_saldo_para_a_saida(tmp_path, erp, monkeypatch, fisico, reservado, frase):
    cenario(
        erp, saldos={**SALDOS, "dg108.ci": fisico}, reservas={**RESERVAS, "dg108.ci": reservado}
    )
    cortar(monkeypatch)
    antes = contagem(erp)
    code, saida = rodar(tmp_path, erp, "--gravar")
    assert code == 1
    assert frase in saida and "PAROU: nada foi gravado" in saida
    assert contagem(erp) == antes


def test_para_quando_o_codigo_novo_ja_existe(tmp_path, erp, monkeypatch):
    cenario(erp)
    cmd(erp, "product.create", {"sku": "dg117.sp", "name": "já existe"})
    cortar(monkeypatch)
    antes = contagem(erp)
    code, saida = rodar(tmp_path, erp, "--gravar")
    assert code == 1 and "dg117.sp já existe no Produtos 2 (active): 'já existe'." in saida
    assert contagem(erp) == antes


def test_para_sem_o_aparelho_652_ou_com_outro_nome_la_fora(tmp_path, erp, monkeypatch):
    cenario(erp)
    cortar(monkeypatch)
    code, saida = rodar(tmp_path, erp, "--gravar", dados=davinci(sem={"dg118.sp"}))
    assert code == 1 and "dg118.sp não existe no Bling (cópia do DaVinci)." in saida
    code, saida = rodar(
        tmp_path, erp, "--gravar", dados=davinci(nomes={"dg116.ci": "Uranyx C17 16.128 - Laranja"})
    )
    assert code == 1 and "dg116.ci: no Bling o nome não é o 6.52" in saida
    assert foto(erp, "dg116.ci").existe is False


def test_para_com_nome_fora_do_esperado_e_com_a_ponte_ligada(tmp_path, erp, monkeypatch):
    cenario(erp)
    cmd(
        erp,
        "product.update",
        {"sku": "dg107.sp", "version": versao(erp, "dg107.sp"), "data": {"name": "C17 laranja"}},
    )
    code, saida = rodar(tmp_path, erp, "--gravar")  # ponte ligada (sem ERP_ESTOQUE_PONTE=0)
    assert code == 1
    assert "dg107.sp: nome fora do esperado: 'C17 laranja'." in saida
    assert "ainda é copiado de fora (ERP_ESTOQUE_PONTE não é 0)" in saida


def test_para_quando_o_numero_ja_e_de_outro_codigo(tmp_path, erp, monkeypatch):
    cenario(erp)
    cortar(monkeypatch)
    numero = next(p for p in davinci()["produtos"] if p["sku"] == "dg116.sp")["bling_product_id"]
    with erp.connection() as db:
        db.execute(
            "INSERT INTO catalog_origin VALUES (?,?)",
            (
                "a001.ci",
                json.dumps(
                    {
                        "bling_product_id": numero,
                        "catalog_state": "ready",
                        "sellable": True,
                        "stock_state": "known",
                    }
                ),
            ),
        )
    code, saida = rodar(tmp_path, erp, "--gravar")
    assert code == 1 and f"dg116.sp: o número do Bling {numero} já é do a001.ci" in saida


def test_kit_sem_produto_la_fora_nasce_sem_numero(tmp_path, erp, monkeypatch):
    cenario(erp)
    cortar(monkeypatch)
    code, saida = rodar(tmp_path, erp, "--gravar", dados=davinci(sem={"dg118.sp+a020.sp"}))
    assert code == 0, saida
    assert "Kits sem produto no Bling (ficam sem número): dg118.sp+a020.sp" in saida
    kit = foto(erp, "dg118.sp+a020.sp")
    assert kit.existe and kit.origem is None and kit.estoque == "0"


def test_erro_no_meio_nao_grava_nada(tmp_path, erp, monkeypatch):
    cenario(erp)
    cortar(monkeypatch)
    antes = contagem(erp)

    def quebra(*a, **k):
        raise m.M534Error("teste: quebrou depois de lançar")

    monkeypatch.setattr(m, "_conferir_gravado", quebra)
    code, saida = rodar(tmp_path, erp, "--gravar")
    assert code == 1 and "ERP: PAROU, nada foi gravado no ERP — teste: quebrou" in saida
    assert contagem(erp) == antes
    assert foto(erp, "dg108.ci").fisico == "291" and not foto(erp, "dg117.ci").existe
    assert foto(erp, "dg106.ci").nome == "Uranyx C17 16.128 - Azul"


def test_desfazer_para_se_o_652_ja_saiu(tmp_path, erp, monkeypatch):
    cenario(erp)
    cortar(monkeypatch)
    assert rodar(tmp_path, erp, "--gravar")[0] == 0
    cmd(erp, "stock.own.post", {"sku": "dg117.ci", "type": "S", "quantity": 10, "note": "venda"})
    code, saida = rodar(tmp_path, erp, "--desfazer", "--gravar")
    assert code == 1
    assert "dg117.ci tem 189 disponíveis" in saida
    assert "Houve lançamento nos códigos 6.52 depois da M-534: dg117.ci -10/0" in saida
    assert foto(erp, "dg117.ci").fisico == "189" and foto(erp, "dg108.ci").fisico == "92"


def test_desfazer_para_com_reserva_de_pedido_da_m540_e_diz_por_que(tmp_path, erp, monkeypatch):
    """M-540: um pedido aberto reservando o dg117.ci (o 312635, hoje) pelo livro da reserva pelos
    pedidos: o desfazer para com o motivo claro, sem mexer em nada; o pedido saiu, ele volta."""
    cenario(erp)
    cortar(monkeypatch)
    assert rodar(tmp_path, erp, "--gravar")[0] == 0
    assert m.reservas_de_pedido(sqlite3.connect(":memory:"), ["dg117.ci"]) == []  # ERP antigo
    with erp.connection() as db:
        db.execute(
            "INSERT INTO reserva_pedidos(bling_id,numero,estado,itens,atualizado_em)"
            " VALUES (24001,'312635','viva','[]','2026-12-07T09:00:00+00:00')"
        )
        db.execute("INSERT INTO reserva_pedidos_pecas VALUES (24001,'dg117.ci','1')")
    motivo = (
        "dg117.ci tem reserva de pedido aberto (M-540: 312635); desfaça a M-540 antes ou espere "
        "esses pedidos saírem"
    )
    antes = contagem(erp)
    code, saida = rodar(tmp_path, erp, "--desfazer")
    assert motivo in saida, saida
    code, saida = rodar(tmp_path, erp, "--desfazer", "--gravar")
    assert code == 1 and motivo in saida
    assert contagem(erp) == antes and foto(erp, "dg117.ci").fisico == "199"
    with erp.connection() as db:
        db.execute("UPDATE reserva_pedidos SET estado='saiu' WHERE bling_id=24001")
    code, saida = rodar(tmp_path, erp, "--desfazer", "--gravar")
    assert code == 0 and "reserva de pedido aberto" not in saida, saida
    assert foto(erp, "dg117.ci").fisico == "0"


def test_plano_do_davinci_copia_menos_o_ean_e_para_se_o_652_ja_tem():
    regra = {"sku_base": "dg106", "ean": "789", "compras": True, "garantia_meses": 12}
    dados = {
        "regras": {"dg106": regra},
        "condicoes": [{"sku_base": "dg106", "condicao_id": "c1", "nome": "Novo"}],
        "certificados": [
            {"sku": "dg106", "suprimento_id": "s1", "produto": "smartphone", "modelo": "USM003"}
        ],
        "sem_certificado": ["dg107"],
    }
    plano = m.planejar_davinci(dados)
    assert not plano.paradas
    por_numero = {p.novo: (r, c, cert, sem) for p, r, c, cert, sem in plano.numeros}
    assert len(por_numero) == 27
    assert por_numero["dg118"][0] is regra and por_numero["dg118"][2]["suprimento_id"] == "s1"
    assert por_numero["dg116"][3] is True and por_numero["dg118+a003"][2] is None
    assert any("dg108 não tem regras do produto" in a for a in plano.avisos)
    dados["regras"]["dg118"] = {"sku_base": "dg118"}
    dados["certificados"].append({"sku": "dg117", "suprimento_id": "s2"})
    plano = m.planejar_davinci(dados)
    assert "DaVinci: dg118 já tem regras do produto." in plano.paradas
    assert "DaVinci: dg117 já tem certificado." in plano.paradas
    assert m.planejar_davinci({**dados, "carga": "copia_x"}).paradas == []


def test_nomes_e_codigos():
    assert m.nome_69("Uranyx C17 16.128 - Azul + Fone U9", "Azul") == (
        'Uranyx C17 6.9" 16.128 - Azul + Fone U9'
    )
    assert m.nome_69('Uranyx C17 6.9" 16.128 - Azul', "Azul") == 'Uranyx C17 6.9" 16.128 - Azul'
    assert m.nome_69("Uranyx C17 16.128 - Azulão", "Azul") is None
    assert m.nome_652('Uranyx C17 6.9" 16.128 - Prata + Óculos') == (
        'Uranyx C17 6.52" 16.128 - Prata + Óculos'
    )
    assert len(m.codigos_velhos()) == len(set(m.codigos_novos())) == 54
    assert "dg117.ci+a003.ci+a019.ci+a020.ci" in m.codigos_novos()
    assert Decimal(m.CUSTO) == Decimal("635")
