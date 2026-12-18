"""17/12/2026 — a busca do Alterar/Incluir também acha o código que só o Estoque do DaVinci tem.

O ERP abre um registro novo do produto num armazém (dg053.pi, dg054.pi, dg087.pi das devoluções de
17/12; os kits dg053.pi+a001.pi…) ou um número inteiro (uwp001m1.110…) sem ganhar linha em
`products` (a cópia do Bling). A busca (`pedido_alteracoes.buscar_pelo_numero`) montava os produtos
só pela cópia: digitar o código do armazém novo não achava nada, o número que só o ERP tem nunca
aparecia e o número com todos os registros inativos na cópia sumia mesmo com saldo no ERP.

O que estes testes seguram:

- o código ATIVO do Estoque que a cópia não tem entra no número dele: a busca acha pelo código
  (dg1016.ra acha o dg1016+a001; uwp001 acha o uwp001m1.110), com o saldo do Estoque;
- o nome: o da cópia do número (também inativo), senão o do Estoque, senão o próprio código — o
  Estoque fora para o nome não vira erro;
- o código inativo no Estoque não entra; o do pedido (`sem`) fica de fora;
- os números que a cópia já tinha saem iguais (mesmas linhas, nomes e saldos, na mesma ordem);
- Estoque de venda Desligado: a busca de sempre (nenhum código do ERP); leitura incompleta: a
  recusa `indisponivel` de sempre;
- o código digitado com o armazém (zz777.pi) põe o produto sozinho primeiro (a regra do bp003);
- a cerca do centro de custo vale igual: o número que só o Estoque tem, sem centro, some para
  quem tem cerca e aparece para o administrador.

Nada é gravado na cópia nem na conta de origem (a conta daqui é só leitura). Só dados de teste.
"""

# ruff: noqa: F811 — fixtures importadas dos arquivos irmãos
from __future__ import annotations

import uuid
from types import SimpleNamespace

from sqlalchemy import func, select

from app.main import app
from app.models import BlingOrder, PedidoAjusteLocal, Product, ProductCategory
from app.routers import pedido_alteracoes as rotas
from app.services import pedido_alteracoes as svc
from app.services import saldo_lojas_erp
from tests.test_centros_custo_usuario_m982 import _ids, _pessoa, cena  # noqa: F401
from tests.test_pedido_alteracoes_incluir_tirar import (  # noqa: F401
    AZUL,
    NOME,
    NUMERO,
    ROSA,
    _chave_do_upsert,
)
from tests.test_pedido_incluir_pelo_davinci import (  # noqa: F401
    KIT,
    KIT_PI,
    NOME_KIT,
    SALDOS,
    URL,
    _ambiente,
    _estoque,
    _incluir,
    _leitura,
    _locais,
    _montar,
    _pelo_davinci,
    harry,
)

ROTA = f"{URL}/produtos-com-estoque"
# Só no Estoque (nenhuma linha na cópia): um armazém novo do kit (sem saldo, para o kit sair igual
# ao de hoje), um número inteiro com saldo, um sem saldo, um inativo e um que a cópia tem inativo.
SO_NO_ESTOQUE = {
    "dg1016.ra+a001.ra": 0,
    "uwp001m1.110": 3,
    "uwp001m1.220": 0,
    "zz900.pi": 5,
    "dg2000.pi": 4,
    "nn100.pi": 6,
}
INATIVOS = ("zz900.pi",)
NOME_INATIVO = "Celular Inativo na Cópia"


def _nomes(monkeypatch, nomes: dict[str, str] | None = None, *, cai: bool = False) -> list:
    """O nome no Estoque (`pedidos_estoque_catalogo.por_sku`); devolve os códigos pedidos."""
    pedidos: list[list[str]] = []

    async def _ler(codigos):
        pedidos.append(list(codigos))
        if cai:
            raise RuntimeError("estoque fora")
        return {
            c: {"sku": c, "nome": n, "disponivel": None}
            for c, n in (nomes or {}).items()
            if c in codigos
        }

    monkeypatch.setattr(svc, "_nomes_no_estoque", _ler)
    return pedidos


async def _cena(db, monkeypatch, dono):
    conta = await _montar(db, monkeypatch, dono)
    # O dg2000 na cópia só inativo (o código de outro armazém).
    db.add(Product(user_id=dono.id, sku="dg2000.sp", name=NOME_INATIVO, stock=0, situacao="I"))
    await db.commit()
    _estoque(monkeypatch, _leitura({**SALDOS, **SO_NO_ESTOQUE}, inativos=INATIVOS))
    return conta


async def _busca(client, q: str, **params) -> dict:
    r = await client.get(ROTA, params={"q": q, "incluir": "1", **params})
    assert r.status_code == 200, r.text
    return r.json()


async def _copia(db) -> list[tuple]:
    linhas = await db.execute(
        select(Product.sku, Product.name, Product.stock, Product.situacao).order_by(Product.sku)
    )
    return [tuple(x) for x in linhas.all()]


async def test_acha_o_codigo_que_so_o_estoque_tem(client, db, harry, monkeypatch):
    conta = await _cena(db, monkeypatch, harry)
    pedidos = _nomes(monkeypatch, {"uwp001m1.110": "Carregador Uranyx 110V", "nn100.pi": "Nome X"})
    copia_antes = await _copia(db)

    # O armazém novo de um número da cópia: acha o número, igual ao de hoje (nome e saldo).
    for q in ("dg1016.ra", "DG1016.RA+A001", "dg1016"):
        assert await _busca(client, q) == {
            "itens": [{"sku": KIT, "nome": NOME_KIT, "disponivel": 20}],
            "total": 1,
        }, q
    assert pedidos == []  # o nome é o da cópia: o Estoque nem é lido

    # O número que só o Estoque tem: acha pelo código, com o nome e o saldo do Estoque; o código
    # sem saldo não aparece.
    assert await _busca(client, "uwp001") == {
        "itens": [{"sku": "uwp001m1.110", "nome": "Carregador Uranyx 110V", "disponivel": 3}],
        "total": 1,
    }
    assert pedidos[-1] == ["uwp001m1.110"]

    # O número que a cópia só tem inativo: o nome é o da cópia (o Estoque não é lido para ele).
    antes = len(pedidos)
    assert await _busca(client, "dg2000.pi") == {
        "itens": [{"sku": "dg2000", "nome": NOME_INATIVO, "disponivel": 4}],
        "total": 1,
    }
    assert len(pedidos) == antes

    # Sem nome na cópia: o do Estoque (pelo número, sem o armazém).
    d = await _busca(client, "nn100")
    assert d["itens"] == [{"sku": "nn100", "nome": "Nome X", "disponivel": 6}]

    # Inativo no Estoque: não aparece, nem pelo código.
    for q in ("zz900", "zz900.pi"):
        assert await _busca(client, q) == {"itens": [], "total": 0}, q

    # O que já está no pedido fica de fora, com ou sem o armazém.
    for sem in ("uwp001m1.110", "nn100", "nn100.pi"):
        q = sem.split(".")[0]
        assert (await _busca(client, q, sem=sem))["total"] == 0, sem

    # A busca do "Alterar" (sem `incluir`) é a mesma.
    r = await client.get(ROTA, params={"q": "uwp001"})
    assert [x["sku"] for x in r.json()["itens"]] == ["uwp001m1.110"]

    # Nada gravado na cópia nem na conta de origem.
    assert await _copia(db) == copia_antes
    assert conta.puts() == []


async def test_o_estoque_fora_para_o_nome_mostra_o_codigo(client, db, harry, monkeypatch):
    await _cena(db, monkeypatch, harry)
    pedidos = _nomes(monkeypatch, cai=True)
    assert await _busca(client, "uwp001m1") == {
        "itens": [{"sku": "uwp001m1.110", "nome": "uwp001m1.110", "disponivel": 3}],
        "total": 1,
    }
    assert pedidos == [["uwp001m1.110"]]
    # O Estoque sem o código (nome ausente ou vazio): o código também.
    _nomes(monkeypatch, {"uwp001m1.110": "  "})
    assert (await _busca(client, "uwp001"))["itens"][0]["nome"] == "uwp001m1.110"


async def test_os_numeros_da_copia_saem_iguais(client, db, harry, monkeypatch):
    """Os mesmos termos com a leitura de hoje e com os códigos que só o Estoque tem: os números
    da cópia saem com as mesmas linhas, nomes, saldos e ordem; só os novos se somam."""
    await _cena(db, monkeypatch, harry)
    _nomes(monkeypatch, {"uwp001m1.110": "Carregador", "nn100.pi": "Nome X"})
    copia = {
        saldo_lojas_erp.numero_do_codigo(s, _leitura().tags)
        for (s,) in (await db.execute(select(Product.sku).where(Product.situacao == "A"))).all()
    }
    termos = ("dg1016", "a001", "b0", "mala", "uranyx", "1", ".", "+", "dg")
    hoje: dict[str, dict] = {}
    _estoque(monkeypatch, _leitura(SALDOS))
    for q in termos:
        hoje[q] = await _busca(client, q)
    _estoque(monkeypatch, _leitura({**SALDOS, **SO_NO_ESTOQUE}, inativos=INATIVOS))
    novos = set()
    for q in termos:
        d = await _busca(client, q)
        assert [x for x in d["itens"] if x["sku"] in copia] == hoje[q]["itens"], q
        novos |= {x["sku"] for x in d["itens"] if x["sku"] not in copia}
        assert d["total"] >= hoje[q]["total"], q
    assert novos <= {"uwp001m1.110", "dg2000", "nn100"}


async def test_estoque_desligado_e_incompleto_como_hoje(client, db, harry, monkeypatch):
    await _cena(db, monkeypatch, harry)
    pedidos = _nomes(monkeypatch)
    # Desligado: o Estoque não manda código nenhum (nem a lista de tags); a busca é a da cópia,
    # como hoje: o código inteiro e o saldo do cadastro.
    desligado = saldo_lojas_erp.montar_leitura(
        {"chave": "desligada", "efetivo": "desligada", "saldos": {}}, None
    )
    _estoque(monkeypatch, desligado)
    assert (await _busca(client, "uwp001"))["total"] == 0
    assert (await _busca(client, "dg2000"))["total"] == 0
    d = await _busca(client, "dg1016")
    assert d["itens"] == [{"sku": "dg1016.pi+a001.pi", "nome": NOME_KIT, "disponivel": 20}]
    assert pedidos == []
    # Incompleta: a recusa de sempre.
    _estoque(monkeypatch, _leitura(completa=False))
    r = await client.get(ROTA, params={"q": "uwp001", "incluir": "1"})
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "indisponivel")


async def test_o_numero_achado_entra_no_pedido(client, db, harry, monkeypatch):
    """O que a busca mostra o Incluir aceita (o saldo do Estoque), sem gravar na cópia."""
    conta = await _cena(db, monkeypatch, harry)
    _nomes(monkeypatch)
    copia_antes = await _copia(db)
    assert [x["sku"] for x in (await _busca(client, "uwp001"))["itens"]] == ["uwp001m1.110"]
    r = await _incluir(client, "uwp001m1.110")
    assert r.status_code == 201, r.text
    assert conta.puts() == []
    assert await _copia(db) == copia_antes


def test_grupos_da_busca_puro():
    class _Reg:
        def __init__(self, sku, name="N"):
            self.sku, self.name = sku, name

    leitura = _leitura({**SALDOS, **SO_NO_ESTOQUE}, inativos=INATIVOS)
    linhas = [_Reg("dg1016.pi+a001.pi"), _Reg(" DG1016.SP+A001.SP "), _Reg("b007.20")]
    grupos, so = svc.grupos_da_busca(linhas, leitura, {"nn100"})
    assert {n: [r.sku for r in rs] for n, rs in grupos.items()} == {
        KIT: ["dg1016.pi+a001.pi", " DG1016.SP+A001.SP "],
        "b007.20": ["b007.20"],
    }
    # Os códigos da cópia (com outra caixa) não se repetem; o inativo e o do pedido ficam fora.
    assert so == {
        KIT: ["dg1016.ra+a001.ra"],
        "uwp001m1.110": ["uwp001m1.110"],
        "uwp001m1.220": ["uwp001m1.220"],
        "dg2000": ["dg2000.pi"],
        "dg1031+a001": ["dg1031.pi+a001.pi"],
        "b017.24": ["b017.24"],
    }
    # Desligado: nenhum código do Estoque.
    desligado = saldo_lojas_erp.montar_leitura(
        {"chave": "desligada", "efetivo": "desligada", "saldos": {}}, None
    )
    assert svc.grupos_da_busca(linhas, desligado, set())[1] == {}


async def test_o_codigo_com_o_armazem_poe_o_produto_sozinho_primeiro(
    client, db, harry, monkeypatch
):
    """A regra do bp003 (17/12) também com o armazém digitado: zz777.pi traz o zz777 sozinho
    antes dos 9 kits que o levam (no A–Z do nome ele caía fora dos 8)."""
    await _montar(db, monkeypatch, harry)
    saldos = dict(SALDOS)
    db.add(Product(user_id=harry.id, sku="zz777.pi", name="Mochila - Bege", stock=5, situacao="A"))
    saldos["zz777.pi"] = 5
    for i in range(9):
        sku = f"aa10{i}.pi+zz777.pi"
        db.add(Product(user_id=harry.id, sku=sku, name=f"Kit Malas {i}", stock=5, situacao="A"))
        saldos[sku] = 5
    await db.commit()
    _estoque(monkeypatch, _leitura(saldos))
    for q in ("zz777.pi", "ZZ777"):
        d = await _busca(client, q)
        assert d["total"] == 10, q
        assert d["itens"][0] == {"sku": "zz777", "nome": "Mochila - Bege", "disponivel": 5}, q
        nomes = [x["nome"] for x in d["itens"][1:]]
        assert nomes == sorted(nomes), q


async def test_a_cerca_do_centro_vale_igual(client, db, make_user, monkeypatch, cena):
    """O número que só o Estoque tem e não tem centro (nenhuma linha da cópia nem da Vendas) some
    para quem tem cerca; o armazém novo de um número de Mala aparece para quem tem Mala."""
    db.add(ProductCategory(bling_category_id=777, name="Mala"))
    db.add(Product(user_id=cena.admin.id, sku="mm500.cd", name="Mala Teste", category="777",
                   stock=1, situacao="A"))  # fmt: skip
    await db.commit()
    _estoque(monkeypatch, _leitura({"mm500.cd": 1, "mm500.pi": 3, "uwp001m1.110": 3}))
    _nomes(monkeypatch, {"uwp001m1.110": "Carregador"})
    rota = "/api/pedidos-venda/123/produtos-com-estoque"

    def como(u):
        monkeypatch.setitem(app.dependency_overrides, rotas._quem_altera, lambda: u)

    async def skus(q):
        r = await client.get(rota, params={"q": q, "incluir": "1"})
        assert r.status_code == 200, r.text
        return [x["sku"] for x in r.json()["itens"]], r.json()["total"]

    como(await _pessoa(db, make_user, _ids(cena, "mala")))
    assert await skus("mm500.pi") == (["mm500"], 1)
    assert await skus("uwp001") == ([], 0)
    como(await _pessoa(db, make_user, _ids(cena, "celular")))
    assert await skus("mm500.pi") == ([], 0)
    assert await skus("uwp001") == ([], 0)
    for u in (cena.admin, await _pessoa(db, make_user, None)):
        como(u)
        assert await skus("mm500.pi") == (["mm500"], 1)
        assert await skus("uwp001") == (["uwp001m1.110"], 1)
    # A cópia não ganhou linha.
    n = await db.scalar(select(func.count()).select_from(Product))
    assert n == 1


# ── a revisão: o Alterar e o Incluir gravam o nome que a busca mostrou ────────────────────────
#
# A busca oferece o número que só o Estoque tem com o nome do Estoque, mas o Alterar tirava o nome
# só da cópia: vinha None, a troca guardada ficava sem descrição (`pedido_ajustes_locais._trocar`
# só troca a descrição quando ela vem) e o espelho seguia com o código novo e o NOME DO PRODUTO
# QUE SAIU. O Incluir gravava o código no lugar do nome. Agora os dois gravam o nome da cópia do
# número, senão o do Estoque, senão o próprio código; o número que tem registro ativo na cópia
# sai como hoje (o Estoque nem é lido para o nome).


async def _trocar(client, antes, depois):
    return await client.post(
        f"{URL}/trocar-produto",
        json={"sku_antes": antes, "sku_depois": depois},
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )


async def _descricoes(db) -> list[tuple]:
    linhas = await db.execute(
        select(BlingOrder.item_codigo, BlingOrder.item_descricao)
        .where(BlingOrder.numero == NUMERO)
        .order_by(BlingOrder.item_index)
    )
    return [tuple(x) for x in linhas.all()]


async def _ajustes(db) -> list[PedidoAjusteLocal]:
    linhas = await db.execute(select(PedidoAjusteLocal).order_by(PedidoAjusteLocal.id))
    return list(linhas.scalars().all())


async def test_o_alterar_para_o_numero_so_do_estoque_grava_o_nome_dele(
    client, db, harry, monkeypatch
):
    conta = await _cena(db, monkeypatch, harry)
    pedidos = _nomes(monkeypatch, {"uwp001m1.110": "Carregador Uranyx 110V"})
    copia_antes = await _copia(db)
    busca = await _busca(client, "uwp001")
    assert busca["itens"][0]["nome"] == "Carregador Uranyx 110V"

    r = await _trocar(client, ROSA, "uwp001m1.110")
    assert r.status_code == 201, r.text
    a = r.json()["alteracao"]
    assert a["texto"] == (
        f"Produto trocado: {NOME[ROSA]} ({ROSA}) → Carregador Uranyx 110V (uwp001m1.110)"
    )
    assert (a["sku_depois"], a["nome_depois"]) == ("uwp001m1.110", "Carregador Uranyx 110V")
    (ajuste,) = await _ajustes(db)
    assert (ajuste.codigo, ajuste.codigo_novo) == (ROSA, "uwp001m1.110")
    assert ajuste.descricao_nova == "Carregador Uranyx 110V"
    # O espelho: o código novo com o nome dele (não o da mala que saiu).
    assert await _descricoes(db) == [
        (AZUL, NOME[AZUL]),
        ("uwp001m1.110", "Carregador Uranyx 110V"),
    ]
    assert pedidos[-1] == ["uwp001m1.110"]
    assert conta.puts() == []
    assert await _copia(db) == copia_antes


async def test_o_alterar_sem_o_nome_do_estoque_grava_o_codigo(client, db, harry, monkeypatch):
    """O Estoque fora para o nome (ou sem nome): o código, como a busca mostrou — nunca o nome
    do produto que saiu."""
    await _cena(db, monkeypatch, harry)
    _nomes(monkeypatch, cai=True)
    r = await _trocar(client, ROSA, "uwp001m1.110")
    assert r.status_code == 201, r.text
    a = r.json()["alteracao"]
    assert a["texto"] == f"Produto trocado: {NOME[ROSA]} ({ROSA}) → uwp001m1.110"
    assert a["nome_depois"] is None
    (ajuste,) = await _ajustes(db)
    assert ajuste.descricao_nova == "uwp001m1.110"
    assert await _descricoes(db) == [(AZUL, NOME[AZUL]), ("uwp001m1.110", "uwp001m1.110")]


async def test_o_alterar_para_o_numero_da_copia_sai_como_hoje(client, db, harry, monkeypatch):
    """O número com registro na cópia: o nome dela, sem ler o Estoque (ativo: o kit; só
    inativo: o dg2000)."""
    await _cena(db, monkeypatch, harry)
    pedidos = _nomes(monkeypatch, {"dg2000.pi": "Outro Nome", KIT_PI: "Outro Nome"})
    assert (await _trocar(client, ROSA, KIT)).status_code == 201
    assert (await _trocar(client, AZUL, "dg2000.pi")).status_code == 201
    assert [x.descricao_nova for x in await _ajustes(db)] == [NOME_KIT, NOME_INATIVO]
    assert await _descricoes(db) == [("dg2000", NOME_INATIVO), (KIT, NOME_KIT)]
    assert pedidos == []


async def test_o_incluir_e_o_alterar_do_incluido_gravam_o_nome_do_estoque(
    client, db, harry, monkeypatch
):
    conta = await _cena(db, monkeypatch, harry)
    _nomes(monkeypatch, {"uwp001m1.110": "Carregador Uranyx 110V", "nn100.pi": "Nome X"})
    copia_antes = await _copia(db)
    r = await _incluir(client, "uwp001m1.110")
    assert r.status_code == 201, r.text
    assert r.json()["alteracao"]["nome_depois"] == "Carregador Uranyx 110V"
    (local,) = await _locais(db)
    assert (local.item_codigo, local.descricao) == ("uwp001m1.110", "Carregador Uranyx 110V")
    # O item que o Incluir pôs, trocado por outro número que só o Estoque tem: a linha dele.
    r = await _trocar(client, "uwp001m1.110", "nn100")
    assert r.status_code == 201, r.text
    assert r.json()["alteracao"]["nome_depois"] == "Nome X"
    db.expire_all()  # a rota gravou em outra sessão
    (local,) = await _locais(db)
    assert (local.item_codigo, local.descricao) == ("nn100", "Nome X")
    assert (await _descricoes(db))[-1] == ("nn100", "Nome X")
    assert conta.puts() == []
    assert await _copia(db) == copia_antes


async def test_o_nome_para_gravar(monkeypatch):
    """A cópia primeiro; o Estoque só para o número sem registro ativo na cópia (os códigos
    ativos dele); Desligado (nenhum código do Estoque): o Estoque não é lido."""
    pedidos = _nomes(monkeypatch, {"uwp001m1.110": "Carregador", "dg2000.pi": "Do Estoque"})
    ligado = _leitura({**SALDOS, **SO_NO_ESTOQUE}, inativos=INATIVOS)

    def reg(sku, name, situacao="A"):
        return SimpleNamespace(sku=sku, name=name, situacao=situacao)

    nome = svc._nome_para_gravar
    assert await nome(ligado, KIT, [reg(KIT_PI, f" {NOME_KIT} ")]) == NOME_KIT
    assert await nome(ligado, "dg2000", [reg("dg2000.sp", NOME_INATIVO, "I")]) == NOME_INATIVO
    assert pedidos == []
    # Registro ativo na cópia sem nome: como hoje (None; quem chama grava o código).
    assert await nome(ligado, "dg2000", [reg("dg2000.sp", " ", "A")]) is None
    assert pedidos == []
    # Só inativo e sem nome, ou nada na cópia: o Estoque.
    assert await nome(ligado, "dg2000", [reg("dg2000.sp", "", "I")]) == "Do Estoque"
    assert await nome(ligado, "uwp001m1.110", []) == "Carregador"
    assert pedidos == [["dg2000.pi"], ["uwp001m1.110"]]
    # O inativo no Estoque não é lido; número sem código nenhum: None sem leitura.
    assert await nome(ligado, "zz900", []) is None
    assert await nome(ligado, "naoexiste", []) is None
    assert len(pedidos) == 2
    # O Estoque fora: None, sem erro.
    _nomes(monkeypatch, cai=True)
    assert await nome(ligado, "uwp001m1.110", []) is None
    # Desligado: nenhum código do Estoque para ler.
    pedidos = _nomes(monkeypatch, {"uwp001m1.110": "Carregador"})
    desligado = saldo_lojas_erp.montar_leitura(
        {"chave": "desligada", "efetivo": "desligada", "saldos": {}}, None
    )
    assert await nome(desligado, "uwp001m1.110", []) is None
    assert pedidos == []
