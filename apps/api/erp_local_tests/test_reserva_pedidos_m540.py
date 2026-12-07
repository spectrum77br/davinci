"""M-540 + M-544 (06/12/2026): a correção única do Reservado pelos pedidos (roteiro
app/erp_local/reserva_pedidos_m540.py): simular, --gravar, --desfazer, --pausar, --retomar,
--refazer-agora, e as travas do desfazer da M-531 e da M-534.

Banco SQLite temporário, sem rede. O DaVinci é o leitor falso de test_reserva_pedidos (`Davinci`:
o histórico M-173 com a cópia das caixinhas, o quadro com a carga da M-543 e os pedidos), com o
catálogo da M-543 por cima (`Leitor`: as colunas da 0585 e a cópia da carga com o marco). O saldo
parado é posto como o robô copiava do Bling até 03/12 (stock.mirror, com a ponte ligada); o roteiro
roda com a ponte cortada (ERP_ESTOQUE_PONTE=0), como na produção.
"""

import copy
import io
import json
import re
import sqlite3
from decimal import Decimal
from uuid import uuid4

import pytest
import test_kits_composto_m531 as t531
from test_reserva_pedidos import (
    MARCO,
    QUADRO_M543,
    T0,
    TAGS,
    Davinci,
    livro,
    meta,
    pecas,
    produto,
    reservado,
    reservas,
    saldo,
)

from app.erp_local import c17_dividido_m534 as m534
from app.erp_local import estoque_proprio, release
from app.erp_local import kits_composto_m531 as m531
from app.erp_local import reserva_pedidos as rp
from app.erp_local import reserva_pedidos_m540 as m
from app.erp_local.core import ERPError

ANTIGO = "2026-11-01T00:00:00+00:00"  # criado antes do histórico M-173 (30/11 02:10 UTC)


class Leitor:
    """O DaVinci falso com o catálogo da M-543: `sql_carga_m543` (as colunas da 0585 e se a cópia da
    carga existe) e `sql_marco_m543` (o marco, gravado_em da cópia). `depois_da_correcao` roda uma
    vez, logo depois da leitura da correção (uma troca entre o cálculo e a rodada na hora)."""

    def __init__(self, dv, *, colunas=True, copia=True, marco=MARCO, sem_marco=0, desfeita=False):
        self.dv = dv
        self.colunas, self.copia, self.marco = colunas, copia, marco
        self.sem_marco, self.desfeita = sem_marco, desfeita
        self.depois_da_correcao = None
        self.perguntas = []

    def __call__(self, sql):
        self.perguntas.append(sql)
        if "information_schema" in sql:
            return {"colunas": self.colunas, "copia": self.copia}
        if rp.COPIA_M543 in sql:
            return {
                "marco": self.marco,
                "linhas": 38,
                "sem_marco": self.sem_marco,
                "desfeita": self.desfeita,
            }
        resposta = copy.deepcopy(self.dv(sql))  # a troca de depois não muda o que já foi lido
        if sql.startswith(rp.MARCA_CORRECAO) and self.depois_da_correcao:
            acao, self.depois_da_correcao = self.depois_da_correcao, None
            acao()
        return resposta


@pytest.fixture(autouse=True)
def ponte(monkeypatch):
    """O saldo parado é posto com a ponte ligada (stock.mirror); o roteiro roda com ela cortada."""
    monkeypatch.delenv(estoque_proprio.ENV, raising=False)


def cortar(monkeypatch):
    monkeypatch.setenv(estoque_proprio.ENV, "0")


def espelho(erp, sku, fisico, reservado_):
    erp.command(
        str(uuid4()),
        "stock.mirror",
        {"sku": sku, "physical": str(fisico), "reserved": str(reservado_)},
    )


def rodar(erp, leitor, *extra):
    out = io.StringIO()
    args = m._argumentos(["--database", str(erp.database), *extra])
    code = m.rodar(args, out, reader=leitor, schema="davinci", agora=T0)
    return code, out.getvalue()


def contagem(erp):
    with erp.connection() as db:
        return {
            t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0]  # noqa: S608
            for t in (
                "events",
                "movements",
                "reserva_pedidos",
                "reserva_pedidos_eventos",
                "reserva_pedidos_copia_m540",
            )
        }


def copia(erp):
    with erp.connection() as db:
        row = db.execute(
            "SELECT * FROM reserva_pedidos_copia_m540 ORDER BY id DESC LIMIT 1"
        ).fetchone()
    return dict(row) if row else None


def sem_espelho(erp, sku):
    return [r for r in reservas(erp, sku) if r[1] != "Espelho do Bling"]


# --------------------------------------------------------------- simular


def test_simular_nao_grava_e_mostra_o_relatorio(tmp_path, erp, monkeypatch):
    produto(erp, "a1")
    produto(erp, "a2")
    produto(erp, "b9", 1)
    espelho(erp, "a1", 5, 2)
    cortar(monkeypatch)
    with erp.connection() as db:  # kit e serviço com linha em balances, como na produção
        db.execute("INSERT INTO balances VALUES ('demo.kit','geral','0','0')")
        db.execute("INSERT INTO products VALUES ('s1','Serviço','service','[]')")
        db.execute("INSERT INTO balances VALUES ('s1','geral','0','0')")
    dv = Davinci()
    dv.pedido(1, "6", itens=(("a1", 1),), criado_em=ANTIGO, numero="301")
    dv.pedido(2, "21", itens=(("a1", 2),), criado_em=ANTIGO, numero="302")  # partida igual
    dv.pedido(3, "15", itens=(("a2", 5),), numero="303")  # criado depois, fora de 6, 21 e 83962
    dv.pedido(4, "6", itens=(("a2", 1),), numero="304")
    dv.troca(4, 6, 15)  # Retornar reserva: saiu
    dv.pedido(5, "83962", itens=(("b9", 2), ("x.us", 1)), criado_em=ANTIGO, numero="305")
    dv.pedido(6, "6", itens=(("demo.kit", 1), ("s1", 1)), numero="306")
    antes = contagem(erp)
    saida = tmp_path / "rel.json"
    code, texto = rodar(erp, Leitor(dv), "--saida", str(saida))
    assert code == 0, texto
    assert contagem(erp) == antes and meta(erp)["estado"] == "desligada"
    assert saldo(erp, "a1") == (5, 2)
    assert "SIMULAÇÃO (nada é gravado)" in texto
    assert "SIMULAÇÃO: nada foi gravado" in texto
    assert (
        "1) Reservado dos Simples: antes 2 → depois 7 (4 pedidos reservam, 7 unidades nas peças)"
        in texto
    )
    assert "x.us: 1 pedido (305), 1 unidade" in texto
    assert "pedido 306: s1 × 1 — serviço" in texto
    assert "b9: Estoque 1, Reservado 2, Disponível -1" in texto
    assert "b9: 1 → -1" in texto  # a consulta dos vendedores (D21)
    assert "o desfazer da M-531 fica bloqueado" in texto
    assert "15) Caixinhas usadas (M-544), linhas por fonte: cópia: 1" in texto
    assert f"marco da carga da M-543: {MARCO} — cópia da carga" in texto
    assert "16) Comparação com a regra antiga (Estornar/Lançar estoque): 0 pedidos mudam" in texto
    assert "O --gravar pode rodar (nada o impede agora)." in texto
    rel = json.loads(saida.read_text(encoding="utf-8"))
    # antes e alvo só dos Simples: kit e serviço com linha em balances ficam fora
    assert rel["alvo"] == {"a1": "3", "b9": "2", "demo.aparelho": "1", "demo.fone": "1"}
    assert {"demo.kit", "s1"}.isdisjoint(c["codigo"] for c in rel["mudaram"])
    assert sorted(v["pedido"] for v in rel["vivos"]) == ["301", "302", "305", "306"]
    assert rel["movimentos"] == {"zera": 1, "linhas": 5, "codigos": 4}
    assert rel["marco"] == MARCO and rel["chave"] == "desligada"


def test_simular_de_arquivo_e_sem_o_marco_avisa(tmp_path, erp, monkeypatch):
    produto(erp, "a1")
    cortar(monkeypatch)
    dv = Davinci()
    dv.pedido(1, "6", itens=(("a1", 1),), numero="401")
    dv.troca(1, 6, 15)
    arquivo = tmp_path / "davinci.json"
    arquivo.write_text(json.dumps({"leitura": dv.correcao()}), encoding="utf-8")
    code, texto = rodar(erp, None, "--davinci-json", str(arquivo))
    assert code == 0, texto
    assert "arquivo " + str(arquivo) in texto
    assert "SEM MARCO (todas pela regra derivada)" in texto
    assert "sem o marco da carga da M-543" in texto
    assert "15) Caixinhas usadas (M-544), linhas por fonte: derivada: 1" in texto
    assert "O --gravar PARARIA agora:" in texto and "falta o marco da carga da M-543" in texto
    # A cópia da carga gravada sem marco (o carimbo falhou): diz o que fazer.
    code, texto = rodar(erp, Leitor(dv, marco=None, sem_marco=38))
    assert "a carga da M-543 está gravada sem marco" in texto
    # --carga-m543-em diferente do marco da cópia: vale o da cópia.
    code, texto = rodar(erp, Leitor(dv), "--carga-m543-em", "2026-12-07T07:00:00Z")
    assert "--carga-m543-em 2026-12-07T07:00:00+00:00 ignorado" in texto
    # --davinci-json só simula.
    with pytest.raises(m.M540Error):
        rodar(erp, None, "--davinci-json", str(arquivo), "--gravar")
    assert m.main(["--database", str(erp.database), "--davinci-json", str(arquivo), "--gravar"])
    assert meta(erp)["estado"] == "desligada"


def test_lista_cortada_na_tela_so_diz_que_vai_no_json_com_saida(tmp_path, erp, monkeypatch):
    """Revisão (06/12): sem --saida a simulação não grava JSON; a lista cortada na tela manda usar
    --saida, em vez de dizer que a lista inteira vai no JSON."""
    produto(erp, "a1")
    produto(erp, "a2")
    cortar(monkeypatch)
    monkeypatch.setattr(m, "NA_TELA", 1)
    dv = Davinci()
    dv.pedido(1, "6", itens=(("a1", 1),), criado_em=ANTIGO, numero="601")
    dv.pedido(2, "21", itens=(("a2", 2),), criado_em=ANTIGO, numero="602")
    code, texto = rodar(erp, Leitor(dv))
    assert code == 0, texto
    assert "… e mais 1 (use --saida para a lista inteira)" in texto
    assert "vai no JSON" not in texto and "Relatório JSON" not in texto
    saida = tmp_path / "rel.json"
    code, texto = rodar(erp, Leitor(dv), "--saida", str(saida))
    assert code == 0 and saida.exists()
    assert "… e mais 1 (a lista inteira vai no JSON)" in texto and "use --saida" not in texto


# --------------------------------------------------------------- gravar


def test_gravar_substitui_o_parado_e_grava_uma_linha_por_pedido_e_peca(erp, monkeypatch):
    produto(erp, "a1")
    produto(erp, "a2")
    espelho(erp, "a1", 10, 8)  # parado sem pedido
    espelho(erp, "a2", 5, 1)
    cortar(monkeypatch)
    dv = Davinci()
    dv.pedido(1, "6", itens=(("a2", 1),), criado_em=ANTIGO, numero="401")
    dv.pedido(2, "21", itens=(("a2", 2),), criado_em=ANTIGO, numero="402")
    code, texto = rodar(erp, Leitor(dv), "--gravar")
    assert code == 0, texto
    assert "GRAVAR (recalculado agora)" in texto
    assert "C) chave LIGADA" in texto
    assert saldo(erp, "a1") == (10, 0) and saldo(erp, "a2") == (5, 3)
    assert sem_espelho(erp, "a1") == [(-8, "M-540: tira o Reservado parado (era 8)")]
    assert sem_espelho(erp, "a2") == [
        (-1, "M-540: tira o Reservado parado (era 1)"),
        (1, "Reserva pedido 401"),
        (2, "Reserva pedido 402"),
    ]
    with erp.connection() as db:
        numeros = sorted(
            json.loads(r[0])["numero"]
            for r in db.execute("SELECT payload FROM events WHERE kind='stock.reserva.correcao'")
        )
    assert numeros == ["401", "402"]  # o "V" de cada pedido no Histórico do produto
    m_ = meta(erp)
    assert (m_["estado"], m_["carga_m543_em"]) == ("ligada", MARCO)
    assert copia(erp)["estado"] == "gravada"
    arquivos = list(erp.database.parent.glob("reserva-m540-*.json"))
    assert len(arquivos) == 1
    rel = json.loads(arquivos[0].read_text(encoding="utf-8"))
    assert rel["gravacao"]["id"] == m_["gravacao"]
    assert rel["gravacao"]["lotes"] == {"codigos": 2, "zerados": 2, "linhas": 2}
    achados = set(release.inspect_database(erp.database)["issues"])
    assert not {"stock_ledger_mismatch", "reserva_pedidos_mismatch"} & achados
    # Segundo --gravar: para, sem gravar nada.
    antes = contagem(erp)
    code, texto = rodar(erp, Leitor(dv), "--gravar")
    assert code == 1 and "Parei: a reserva pelos pedidos já está ligada" in texto
    assert "Nada foi gravado." in texto
    assert meta(erp)["gravacao"] == m_["gravacao"] and contagem(erp) == antes


def test_trocas_depois_do_calculo_a_rodada_na_hora_aplica(erp, monkeypatch):
    produto(erp, "a2", 9)
    cortar(monkeypatch)
    dv = Davinci()
    dv.pedido(1, "6", itens=(("a2", 1),), criado_em=ANTIGO, numero="401")
    dv.pedido(2, "21", itens=(("a2", 2),), criado_em=ANTIGO, numero="402")
    leitor = Leitor(dv)

    def depois():
        dv.troca(1, 6, 15)  # Retornar reserva: sai
        dv.pedido(9, "6", itens=(("a2", 4),), numero="409")  # pedido novo lido em Em aberto

    leitor.depois_da_correcao = depois
    code, texto = rodar(erp, leitor, "--gravar")
    assert code == 0, texto
    assert "Rodada na hora (trocas desde o cálculo): 1 linha lida, 2 comandos" in texto
    assert reservado(erp, "a2") == 6
    assert sem_espelho(erp, "a2")[-2:] == [
        (-1, "Reserva pedido 401 saiu: Em aberto → Em andamento"),
        (4, "Reserva pedido 409"),
    ]
    assert livro(erp, 1)["estado"] == "saiu" and livro(erp, 9)["estado"] == "viva"
    assert "ATENÇÃO" not in texto


def test_gravar_para_sem_a_m543_sem_lancar_sem_marco_ou_com_a_ponte(erp, monkeypatch):
    produto(erp, "a1", 3)
    dv = Davinci()
    dv.pedido(1, "6", itens=(("a1", 1),), numero="401")
    antes = contagem(erp)
    # Ponte ligada.
    code, texto = rodar(erp, Leitor(dv), "--gravar")
    assert code == 1 and "a ponte do Estoque com o Bling está ligada" in texto
    cortar(monkeypatch)
    # Sem as colunas da 0585: nem a leitura da correção é feita.
    leitor = Leitor(dv, colunas=False, copia=False)
    code, texto = rodar(erp, leitor, "--gravar")
    assert code == 1 and "publique a M-543 antes" in texto and "Nada foi gravado" in texto
    assert len(leitor.perguntas) == 1
    code, texto = rodar(erp, Leitor(dv, colunas=False, copia=False))
    assert code == 1 and "Parei: o quadro não tem Retornar/Lançar reserva" in texto
    # Quadro sem nenhuma Lançar reserva (a carga da M-543 não foi gravada).
    sem = Davinci(quadro=[{**x, "lancar": False} for x in QUADRO_M543])
    sem.pedido(1, "6", itens=(("a1", 1),), numero="401")
    code, texto = rodar(erp, Leitor(sem), "--gravar")
    assert code == 1 and "grave a carga da M-543 antes" in texto
    code, texto = rodar(erp, Leitor(sem))
    assert code == 0 and rp.QUADRO_SEM_LANCAR in texto and "O --gravar PARARIA" in texto
    # Sem o marco da carga, ou com ele depois da leitura.
    code, texto = rodar(erp, Leitor(dv, copia=False, marco=None), "--gravar")
    assert code == 1 and "falta o marco da carga da M-543" in texto
    code, texto = rodar(erp, Leitor(dv, marco="2026-12-08T00:00:00Z"), "--gravar")
    assert code == 1 and "depois desta leitura do DaVinci" in texto
    assert contagem(erp) == antes and meta(erp)["estado"] == "desligada"
    # O marco pelo parâmetro (a carga sem a cópia legível): grava.
    code, texto = rodar(
        erp, Leitor(dv, copia=False, marco=None), "--gravar", "--carga-m543-em", MARCO
    )
    assert code == 0, texto
    assert meta(erp)["carga_m543_em"] == MARCO and reservado(erp, "a1") == 1


def test_davinci_que_nao_responde_para_sem_gravar(erp, monkeypatch):
    cortar(monkeypatch)

    def mudo(sql):
        raise ERPError("source_unavailable", "Não foi possível ler o espelho do Bling.", 502)

    with pytest.raises(m.M540Error) as parou:
        rodar(erp, mudo, "--gravar")
    assert "O DaVinci não respondeu" in str(parou.value) and "nada foi gravado" in str(parou.value)
    assert meta(erp)["estado"] == "desligada"
    assert m.main(["--database", str(erp.database.parent / "nao-existe.sqlite3")]) == 1
    assert not (erp.database.parent / "nao-existe.sqlite3").exists()


def test_davinci_que_falha_diz_o_tipo_do_erro_e_nunca_o_texto(erp, monkeypatch):
    """Revisão (06/12): a falha da leitura do Postgres diz o tipo do erro, de fora para dentro (o
    SQLAlchemy guarda o do driver em `orig`), para separar rede, permissão e tempo; nunca o texto
    (pode trazer dado ou senha)."""
    import asyncio

    from app.erp_local.bling_mirror import OwnReader

    class InsufficientPrivilegeError(Exception):
        pass

    class OperationalError(Exception):
        def __init__(self, orig):
            super().__init__("conexão com senha=segredo")
            self.orig = orig

    async def negado(_sql):
        raise OperationalError(InsufficientPrivilegeError("permission denied: senha=segredo"))

    async def lento(_sql):
        await asyncio.sleep(5)

    cortar(monkeypatch)
    leitor = OwnReader(0.1, nome=m.APLICACAO)
    monkeypatch.setattr(leitor, "reset", lambda: None)
    try:
        monkeypatch.setattr(leitor, "_read", negado)
        with pytest.raises(m.M540Error) as parou:
            rodar(erp, leitor)
        assert "(OperationalError/InsufficientPrivilegeError)" in str(parou.value)
        assert "segredo" not in str(parou.value) and "nada foi gravado" in str(parou.value)
        monkeypatch.setattr(leitor, "_read", lento)
        with pytest.raises(ERPError) as falhou:
            leitor("SELECT 1")
        assert falhou.value.message == "Não foi possível ler o espelho do Bling (TimeoutError)."
    finally:
        leitor.loop.close()


def test_gravar_para_num_erp_sem_as_tabelas_da_m540_sem_criar_nada(erp, monkeypatch):
    """Revisão (06/12): o --gravar num ERP ainda não refeito com a M-540 para antes de abrir o banco
    para escrita (que criaria as tabelas e seguiria com o erp_worker antigo, sem o motor): nada é
    criado nem gravado e o DaVinci nem é lido. Idem com as tabelas e sem a linha da chave (quem a
    cria é o ERP novo ao abrir o banco: o erp_worker no boot)."""
    produto(erp, "a1", 3)
    cortar(monkeypatch)
    dv = Davinci()
    dv.pedido(1, "6", itens=(("a1", 1),), criado_em=ANTIGO, numero="401")
    parei = "Parei: o ERP ainda não tem as tabelas da M-540: publique o ERP (erp_up.sh) antes"

    def movimentos():
        with erp.connection() as db:
            return db.execute("SELECT count(*) FROM movements").fetchone()[0]

    # Com as tabelas e sem a linha da chave.
    with erp.connection() as db:
        db.execute("DELETE FROM reserva_pedidos_meta")
    antes = contagem(erp)
    leitor = Leitor(dv)
    code, texto = rodar(erp, leitor, "--gravar")
    assert code == 1 and parei in texto and "Nada foi gravado." in texto
    assert leitor.perguntas == [] and contagem(erp) == antes
    with erp.connection() as db:
        assert db.execute("SELECT count(*) FROM reserva_pedidos_meta").fetchone()[0] == 0
    code, texto = rodar(erp, Leitor(dv))
    assert code == 0 and "O --gravar PARARIA agora:" in texto and "tabelas da M-540" in texto
    # Sem as tabelas (a imagem do ERP de antes da M-540).
    with erp.connection() as db:
        for tabela in (
            "reserva_pedidos_pecas",
            "reserva_pedidos",
            "reserva_pedidos_eventos",
            "reserva_pedidos_pendentes",
            "reserva_pedidos_divergencias",
            "reserva_pedidos_copia_m540",
            "reserva_pedidos_relatorios",
            "reserva_pedidos_meta",
        ):
            db.execute(f"DROP TABLE {tabela}")
    antes = movimentos()
    leitor = Leitor(dv)
    code, texto = rodar(erp, leitor, "--gravar")
    assert code == 1 and parei in texto and "Nada foi gravado." in texto
    assert leitor.perguntas == [] and movimentos() == antes
    db = m.abrir_leitura(erp.database)
    try:
        assert not m.tem_m540(db) and not rp._tabelas(db) & {"reserva_pedidos_meta"}
    finally:
        db.close()
    code, texto = rodar(erp, Leitor(dv))
    assert code == 0 and "O --gravar PARARIA agora:" in texto and "tabelas da M-540" in texto
    # Um arquivo que não é o banco do ERP: para sem criar nada nele.
    outro = erp.database.parent / "outro.sqlite3"
    sqlite3.connect(outro).close()
    assert m.main(["--database", str(outro), "--gravar"]) == 1
    with sqlite3.connect(outro) as db:
        assert db.execute("SELECT count(*) FROM sqlite_master").fetchone()[0] == 0


def test_viva_fora_no_relatorio_e_no_livro_com_a_troca_que_a_deixou(erp, monkeypatch):
    """Revisão (06/12): item 9 e o livro gravado (`ultima_troca`, que o relatório do dia lê) com a
    última troca do histórico (Em digitação → Entregue), não com a partida do nascer."""
    produto(erp, "a1", 5)
    cortar(monkeypatch)
    dv = Davinci()
    dv.pedido(1, "21", criado_em=ANTIGO, numero="601")
    dv.troca(1, 21, 83953)  # as duas vazias: continua viva, agora em Entregue
    quando = dv.linhas[-1]["quando"]
    code, texto = rodar(erp, Leitor(dv))
    assert code == 0, texto
    assert f"pedido 601 em Entregue (83953): Em digitação → Entregue ({quando})" in texto
    assert rodar(erp, Leitor(dv), "--gravar")[0] == 0
    lv = livro(erp, 1)
    assert lv["nasceu_troca"] == "partida: Em digitação"
    assert (lv["ultima_troca"], lv["ultima_troca_em"]) == ("Em digitação → Entregue", quando)


# --------------------------------------------------------------- desfazer, regravar, operações


def test_gravacao_pela_metade_desfaz_e_grava_de_novo(erp, monkeypatch):
    for sku in ("a1", "a2", "a3"):
        produto(erp, sku)
        espelho(erp, sku, 5, 1)
    cortar(monkeypatch)
    dv = Davinci()
    for i, sku in enumerate(("a1", "a2", "a3"), start=1):
        dv.pedido(i, "6", itens=((sku, 2),), criado_em=ANTIGO, numero=f"40{i}")
    falhar = {"a2"}
    original = rp._comando_correcao

    def correcao(erp_, db, key, p):
        if p["sku"] in falhar:
            raise ERPError("teste", "falha de teste")
        return original(erp_, db, key, p)

    monkeypatch.setattr(rp, "_comando_correcao", correcao)
    code, texto = rodar(erp, Leitor(dv), "--gravar", "--lote", "1")
    assert code == 1
    assert "Parei no código a2: falha de teste" in texto and "PELA METADE" in texto
    assert meta(erp)["estado"] == "desligada" and copia(erp)["estado"] == "gravando"
    assert saldo(erp, "a1") == (5, 2) and saldo(erp, "a2") == (5, 1)  # o lote 2 voltou inteiro
    code, texto = rodar(erp, Leitor(dv), "--gravar")
    assert code == 1 and "ficou pela metade: rode --desfazer --gravar" in texto
    code, texto = rodar(erp, None, "--desfazer")
    assert code == 0 and "DESFAZER (simulação: nada é desfeito)" in texto
    assert "Códigos com movimento da gravação: 1" in texto
    assert "a1: Reservado agora 2 → volta a 1 (a gravação lançou +1)" in texto
    assert saldo(erp, "a1") == (5, 2)
    code, texto = rodar(erp, None, "--desfazer", "--gravar")
    assert code == 0 and "DESFEITO: 1 código;" in texto
    assert [saldo(erp, s) for s in ("a1", "a2", "a3")] == [(5, 1)] * 3
    assert copia(erp)["estado"] == "desfeita" and livro(erp, 1)["estado"] == "desfeita"
    # Gravar de novo funciona (gravação nova: sem IntegrityError de hist_id nem chave repetida).
    falhar.clear()
    code, texto = rodar(erp, Leitor(dv), "--gravar")
    assert code == 0, texto
    assert [saldo(erp, s) for s in ("a1", "a2", "a3")] == [(5, 2)] * 3
    assert meta(erp)["estado"] == "ligada"


def test_desfazer_depois_de_dias_de_motor_e_tag_trocada(erp, monkeypatch):
    produto(erp, "c1")
    produto(erp, "c2")
    espelho(erp, "c1", 6, 2)  # parado
    espelho(erp, "c2", 6, 0)
    cortar(monkeypatch)
    dv = Davinci()
    dv.pedido(1, "6", itens=(("c1", 1),), criado_em=ANTIGO, numero="501")
    dv.pedido(2, "6", itens=(("c2", 1),), criado_em=ANTIGO, numero="502")
    leitor = Leitor(dv)
    assert rodar(erp, leitor, "--gravar")[0] == 0
    assert saldo(erp, "c1") == (6, 1) and saldo(erp, "c2") == (6, 1)
    # Dias de motor: o 502 sai; a tag de uma peça reservada é trocada no ERP; uma Saída no meio.
    dv.troca(2, 6, 15)
    rp.rodada(erp, leitor, agora=T0, schema="davinci")
    assert reservado(erp, "c2") == 0
    feito = erp.command(str(uuid4()), "product.retag", {"skus": ["c1"], "tag": "us", "tags": TAGS})
    assert feito["ok"] == 1 and pecas(erp, 1) == {"c1.us": "1"}
    erp.command(
        str(uuid4()), "stock.own.post", {"sku": "c1.us", "type": "S", "quantity": 2, "note": None}
    )
    code, texto = rodar(erp, None, "--desfazer", "--gravar")
    assert code == 0, texto
    # O c2 entrou e saiu (soma 0): fica como está, sem comando (revisão de 06/12). O texto é neutro:
    # a soma 0 também vem do parado tirado que se anula com a reserva lançada.
    assert "c2: a gravação somou 0 nele: nada a voltar, fica 0" in texto
    assert "DESFEITO: 1 código;" in texto
    # O código novo volta ao Reservado de antes (2); o que outros gravaram fica (a Saída).
    assert saldo(erp, "c1.us") == (4, 2) and saldo(erp, "c2") == (6, 0)
    assert meta(erp)["estado"] == "desligada"
    assert livro(erp, 1)["estado"] == "desfeita" and pecas(erp, 1) == {}
    code, texto = rodar(erp, None, "--retomar")
    assert code == 1 and "Parei: só retoma com a reserva pausada (está desligada)" in texto
    code, texto = rodar(erp, None, "--desfazer")
    assert "Nada a desfazer: nenhuma gravação da M-540 sem desfazer." in texto


def test_pausar_retomar_e_refazer_agora(erp, monkeypatch):
    produto(erp, "a1", 3)
    cortar(monkeypatch)
    code, texto = rodar(erp, None, "--pausar")
    assert code == 1 and "Parei: só pausa com a reserva ligada (está desligada)" in texto
    dv = Davinci()
    dv.pedido(1, "6", itens=(("a1", 1),), numero="401")
    assert rodar(erp, Leitor(dv), "--gravar")[0] == 0
    code, texto = rodar(erp, None, "--pausar")
    assert code == 0 and "PAUSADA" in texto and meta(erp)["estado"] == "pausada"
    code, texto = rodar(erp, None, "--retomar")
    assert code == 0 and "LIGADA de novo" in texto and meta(erp)["estado"] == "ligada"
    with erp.connection() as db:
        db.execute(
            "INSERT INTO reserva_pedidos_pendentes VALUES (?,1,'401','historico',NULL,3,?,?,?,'x')",
            (
                meta(erp)["gravacao"],
                "2026-12-07T09:00:00+00:00",
                "2026-12-07T09:00:00+00:00",
                "2026-12-08T09:00:00+00:00",
            ),
        )
    code, texto = rodar(erp, None, "--refazer-agora")
    assert code == 0 and "1 pedido segurado vai tentar de novo" in texto
    with pytest.raises(SystemExit):
        m._argumentos(["--database", str(erp.database), "--pausar", "--gravar"])
    with pytest.raises(SystemExit):
        m._argumentos(["--database", str(erp.database), "--pausar", "--desfazer"])


# --------------------------------------------------------------- M-531 e M-534


def test_m531_desfazer_recusado_depois_da_m540_e_volta_depois_do_desfazer(
    tmp_path, erp, monkeypatch
):
    t531.cenario(erp, {t531.CEL: (15, 6)})
    cortar(monkeypatch)
    pedidos = [t531.pedido("9013", "6", (t531.CEL, 2))]
    assert t531.rodar(tmp_path, erp, "--gravar", pedidos=pedidos)[0] == 0
    partes = ("dg1029.pi", "a003.pi", "a004.pi")
    depois_m531 = {s: saldo(erp, s) for s in partes}
    assert depois_m531["a003.pi"] == (9, 2)
    dv = Davinci()
    dv.pedido(9013, "6", itens=((t531.CEL, 2),), criado_em=ANTIGO, numero="9013")
    code, texto = rodar(erp, Leitor(dv), "--gravar")
    assert code == 0, texto
    assert {s: saldo(erp, s)[1] for s in partes} == dict.fromkeys(partes, 2)
    with erp.connection() as db:
        assert m531.conferir_desfazer(db, {"sku": t531.CEL, "passos": {}}) == [m531.MOTIVO_M540]
    code, texto = t531.rodar(tmp_path, erp, "--desfazer")
    assert f"== {t531.CEL}" in texto
    assert "NÃO dá: a reserva pelos pedidos (M-540) foi gravada depois" in texto
    code, texto = t531.rodar(tmp_path, erp, "--desfazer", "--gravar")
    assert ": NÃO DESFEITO" in texto and t531.produto(erp, t531.CEL)["kind"] == "kit"
    # Desfeita a M-540, o desfazer da M-531 volta a valer (e é coerente).
    assert rodar(erp, None, "--desfazer", "--gravar")[0] == 0
    assert {s: saldo(erp, s) for s in partes} == depois_m531
    code, texto = t531.rodar(tmp_path, erp, "--desfazer", "--gravar")
    assert code == 0 and ": DESFEITO" in texto, texto
    assert t531.produto(erp, t531.CEL)["kind"] == "simple" and saldo(erp, t531.CEL) == (15, 6)


def test_m534_desfazer_para_com_reserva_de_pedido_e_diz_por_que(erp, monkeypatch):
    produto(erp, "dg117.ci", 5)
    cortar(monkeypatch)
    dv = Davinci()
    dv.pedido(24001, "6", itens=(("dg117.ci", 1),), numero="312635")
    code, texto = rodar(erp, Leitor(dv))
    assert "hoje: 312635 com dg117.ci ×1" in texto  # o AVISO da simulação (item 14)
    assert rodar(erp, Leitor(dv), "--gravar")[0] == 0
    copia_m534 = {
        "passos": json.dumps({"estoque": [], "criar": [{"sku": "dg117.ci"}], "renomear": []})
    }
    with erp.connection() as db:
        plano = m534.planejar_desfazer(db, copia_m534)
    assert plano["parar"][0] == (
        "dg117.ci tem reserva de pedido aberto (M-540: 312635); desfaça a M-540 antes ou espere "
        "esses pedidos saírem"
    )
    assert rodar(erp, None, "--desfazer", "--gravar")[0] == 0
    with erp.connection() as db:
        plano = m534.planejar_desfazer(db, copia_m534)
    # A reserva de pedido saiu; os movimentos dela seguem na lista de lançamentos (regra antiga).
    assert not any("reserva de pedido aberto" in motivo for motivo in plano["parar"])
    assert m534.reservas_de_pedido(sqlite3.connect(":memory:"), ["dg117.ci"]) == []  # ERP antigo


def test_texto_do_motivo_da_m534_com_varios_codigos():
    reservas_ = [("dg117.ci", "312635", Decimal(1)), ("dg118.ci", "312700", Decimal(2))]
    assert m534.motivo_reserva_m540(reservas_) == (
        "dg117.ci, dg118.ci têm reserva de pedido aberto (M-540: 312635, 312700); desfaça a M-540 "
        "antes ou espere esses pedidos saírem"
    )


def test_o_cabecalho_da_os_dois_comandos_da_producao_sem_build():
    """Revisão (06/12): os comandos do cabeçalho são os da produção (o compose com os dois -f, -T e
    </dev/null no contêiner avulso; --saida no docker exec), e nenhum com --build."""
    texto = " ".join(m.__doc__.replace("\\\n", " ").split())
    comandos = re.findall(r"docker (?:exec|compose) -.*?</dev/null", texto)
    assert comandos == [
        "docker exec -w /app davinci-erp_worker-1 uv run --no-sync python -m "
        "app.erp_local.reserva_pedidos_m540 --database /var/lib/davinci-erp/erp.sqlite3 "
        "--saida /tmp/simulacao-m540.json </dev/null",
        "docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile erp run --rm "
        "--no-deps -T erp_worker uv run --no-sync python -m app.erp_local.reserva_pedidos_m540 "
        "--database /var/lib/davinci-erp/erp.sqlite3 [--gravar] </dev/null",
    ]
    assert "--build" not in " ".join(comandos)


def test_pausar_retomar_refazer_num_erp_sem_as_tabelas_da_m540_nao_criam_nada(erp, monkeypatch):
    """Revisão final (06/12): --pausar, --retomar e --refazer-agora abriam o LocalERP direto e, num
    ERP ainda não refeito com a M-540, criavam as tabelas e a linha da chave, abrindo a trava do
    --gravar com o erp_worker antigo. Agora param antes, só lendo, e o --gravar continua parado."""
    produto(erp, "a1", 3)
    cortar(monkeypatch)
    dv = Davinci()
    with erp.connection() as db:
        for tabela in (
            "reserva_pedidos_pecas",
            "reserva_pedidos",
            "reserva_pedidos_eventos",
            "reserva_pedidos_pendentes",
            "reserva_pedidos_divergencias",
            "reserva_pedidos_copia_m540",
            "reserva_pedidos_relatorios",
            "reserva_pedidos_meta",
        ):
            db.execute(f"DROP TABLE {tabela}")
    for opcao in ("--pausar", "--retomar", "--refazer-agora"):
        code, texto = rodar(erp, Leitor(dv), opcao)
        assert code == 1, (opcao, texto)
        assert (
            "Parei: o ERP ainda não tem as tabelas da M-540: publique o ERP (erp_up.sh) antes."
            in texto
        )
        assert "Nada foi gravado." in texto
        db = m.abrir_leitura(erp.database)
        try:
            assert not m.tem_m540(db) and "reserva_pedidos_meta" not in rp._tabelas(db), opcao
        finally:
            db.close()
    leitor = Leitor(dv)
    code, texto = rodar(erp, leitor, "--gravar")
    assert code == 1 and "publique o ERP (erp_up.sh) antes do --gravar" in texto
    assert leitor.perguntas == []


def test_gravar_que_para_salva_o_json_quando_ha_saida(erp, monkeypatch, tmp_path):
    """Revisão final (06/12): o --gravar que para pelos motivos dizia "use --saida para a lista
    inteira" mesmo com --saida. Com --saida, a lista diz que vai no JSON e o JSON é salvo."""
    produto(erp, "a1", 3)
    cortar(monkeypatch)
    dv = Davinci()
    dv.pedido(1, "6", itens=(("a1", 1),), criado_em=ANTIGO, numero="401")
    with erp.connection() as db:
        db.execute("UPDATE reserva_pedidos_meta SET estado='ligada' WHERE id=1")
    saida = tmp_path / "parou.json"
    code, texto = rodar(erp, Leitor(dv), "--gravar", "--saida", str(saida))
    assert code == 1 and "Nada foi gravado." in texto
    assert "use --saida para a lista inteira" not in texto
    assert saida.exists() and f"Relatório JSON: {saida}" in texto
