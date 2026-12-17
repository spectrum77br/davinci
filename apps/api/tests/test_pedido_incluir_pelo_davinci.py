"""11/12/2026 — o "Incluir" do painel do pedido entra pelo DaVinci (nada na conta de origem).

O Marco, com o pedido 313791 na tela: "não tá dando pra add produto … tá aparecendo .pi também ao
invés de só o código; tem que adicionar e entrar se tiver no estoque, e esse tem 20 em pi". A conta
de origem recusava o PUT pelo saldo DELA ("Não é possível integrar o estoque…").

O que estes testes seguram (`services/pedido_alteracoes._incluir_pelo_davinci`):

- nada é escrito na conta de origem (o `update_order` aqui é um erro) e o saldo não vem dela;
- o item fica em `pedido_item_local` com o NÚMERO do produto (dg1016+a001, sem o armazém), entra
  no espelho a 0,01 com o pino Aprovado e o total da venda não muda;
- entra quando ALGUM armazém tem saldo no Estoque do DaVinci; sem saldo, sem leitura, produto fora
  ou já no pedido = recusa, com nada gravado;
- o aviso do pedido (que reescreve o espelho pelo que a conta devolve) não tira o item nem o pino;
- a busca do Incluir traz um resultado por produto, com o código sem o armazém;
- a lixeira do item incluído tira daqui, sem PUT e sem passar valor.
"""

# ruff: noqa: F811 — `harry` e `_ambiente` são fixtures importadas do arquivo irmão
from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import select

from app.erp_local.numero import numero as numero_sem_tag
from app.erp_local.numero import tags_da_lista
from app.models import BlingOrder, PedidoItemLocal, Product
from app.models.margem_audit import MargemAudit
from app.services import pedido_alteracoes as svc
from app.services import saldo_lojas_erp
from tests.test_pedido_alteracoes_incluir_tirar import (  # noqa: F401 — fixtures do arquivo irmão
    AZUL,
    ESPELHO_ANTES,
    ITEM_ID,
    NUMERO,
    ROSA,
    URL,
    PedidoFalso,
    _ambiente,
    _aviso_do_pedido,
    _cenario,
    _chave_do_upsert,
    _espelho,
    _incluir,
    _linhas,
    _tirar,
    harry,
)

TAGS = [".cd", ".ci", ".dv", ".pi", ".ra", ".sp"]
KIT = "dg1016+a001"
KIT_PI, KIT_SP = "dg1016.pi+a001.pi", "dg1016.sp+a001.sp"
NOME_KIT = "Uranyx P1 4+256 Roxo + Fone"
# O Estoque do DaVinci: o kit tem 20 no .pi e nada no .sp; as malas do pedido também estão lá.
SALDOS = {KIT_PI: 20, KIT_SP: 0, AZUL: 98, ROSA: 130, "dg1031.pi+a001.pi": 0}


class ContaSoLeitura(PedidoFalso):
    """O pedido na conta de origem: só leitura. Escrever lá é o defeito que este arquivo segura."""

    async def update_order(self, bling_id, body):
        raise AssertionError("o Incluir pelo DaVinci não escreve na conta de origem")

    async def find_active_product_by_sku(self, sku, *, estrito=False):
        raise AssertionError("o saldo do Incluir vem do Estoque do DaVinci, não da conta")


def _leitura(saldos: dict[str, int] | None = None, *, completa=True, inativos=()):
    """A leitura do Estoque como o ERP a devolve (`saldo_lojas_erp.montar_leitura`), em Ligado."""
    if not completa:
        return saldo_lojas_erp.montar_leitura(None, None, saldo_lojas_erp.LIGADO)
    saldos = SALDOS if saldos is None else saldos
    tags = tags_da_lista(",".join(TAGS))
    somas: dict[str, int] = {}
    for sku, n in saldos.items():
        somas[numero_sem_tag(sku, tags)] = somas.get(numero_sem_tag(sku, tags), 0) + n
    corpo = {
        "chave": saldo_lojas_erp.LIGADO,
        "efetivo": saldo_lojas_erp.LIGADO,
        "tags": TAGS,
        "produtos": len(saldos),
        "numeros": somas,
        "saldos": {
            sku: {
                "disponivel": n,
                "fisico": n,
                "reservado": 0,
                "ativo": sku not in inativos,
                "numero": numero_sem_tag(sku, tags),
                "armazem": next((t for t in tags if sku.endswith(t)), None),
                "venda": somas[numero_sem_tag(sku, tags)],
                "kit": "+" in sku,
            }
            for sku, n in saldos.items()
        },
    }
    return saldo_lojas_erp.montar_leitura(corpo, None)


def _estoque(monkeypatch, leitura) -> None:
    async def _ler():
        return leitura

    monkeypatch.setattr(svc, "_ler_estoque", _ler)


@pytest.fixture(autouse=True)
def _pelo_davinci(monkeypatch, _ambiente):
    monkeypatch.setattr(svc, "_incluir_pelo_bling", lambda: False)
    _estoque(monkeypatch, _leitura())


async def _kits(db, dono) -> None:
    """O kit no cadastro como ele está hoje: um registro por armazém, com o armazém no código."""
    for sku, stock in ((KIT_PI, 20), (KIT_SP, 0)):
        db.add(
            Product(
                user_id=dono.id,
                sku=sku,
                name=NOME_KIT,
                stock=stock,
                situacao="A",
                formato="E",
                bling_cost_price=Decimal("700"),
            )
        )
    await db.commit()


async def _montar(db, monkeypatch, dono) -> ContaSoLeitura:
    await _cenario(db, monkeypatch, dono)
    await _kits(db, dono)
    conta = ContaSoLeitura()

    async def _b(session):
        return conta

    monkeypatch.setattr(svc, "_cliente_bling", _b)
    return conta


async def _locais(db) -> list[PedidoItemLocal]:
    return list((await db.execute(select(PedidoItemLocal))).scalars().all())


def test_a_chave_de_fabrica_e_pelo_davinci():
    from app.config import Settings

    assert Settings.model_fields["pedidos_incluir_pelo_bling"].default is False


@pytest.mark.parametrize("pedido_na_tela", [KIT, KIT_PI, "DG1016+A001"])
async def test_incluir_entra_pelo_davinci_com_o_numero_e_o_total_nao_muda(
    client,
    db,
    harry,
    monkeypatch,
    pedido_na_tela,
):
    conta = await _montar(db, monkeypatch, harry)
    antes = dict(conta.order)

    r = await _incluir(client, pedido_na_tela)
    assert r.status_code == 201, r.text
    corpo = r.json()

    # Só o GET do pedido: nenhum PUT, nenhuma leitura de produto ou saldo na conta de origem.
    assert conta.ordem() == ["GET"]
    assert conta.order == antes

    a = corpo["alteracao"]
    assert a["tipo"] == "produto_incluido"
    assert a["texto"] == f"Produto incluído: {NOME_KIT} ({KIT}) · Qtd 1 · 0,01"
    assert (a["usuario"], a["sku_depois"], a["nome_depois"]) == ("harry potter", KIT, NOME_KIT)
    assert corpo["aviso"] is None
    assert corpo["incluidos"] == [KIT]

    # O item do DaVinci: o NÚMERO do produto, sem o armazém, a 0,01, com a decisão da Margem.
    (local,) = await _locais(db)
    assert (local.item_codigo, local.origem, local.numero) == (KIT, "pedidos_incluir", NUMERO)
    assert (local.quantidade, local.valor, local.produto_id) == (1, Decimal("0.01"), None)
    assert (local.pino, local.pino_por, local.criado_por) == ("Aprovado", harry.id, harry.id)
    assert local.removido_em is None

    # O espelho: a linha nova no fim, Aprovada no nome de quem clicou; Produtos +0,01, total igual.
    assert await _espelho(db) == [
        (0, ITEM_ID[AZUL], AZUL, 1, Decimal("248.00"), Decimal("546.01"), Decimal("543.00"), None),
        (1, ITEM_ID[ROSA], ROSA, 1, Decimal("298.00"), Decimal("546.01"), Decimal("543.00"), None),
        (2, None, KIT, 1, Decimal("0.01"), Decimal("546.01"), Decimal("543.00"), "Aprovado"),
    ]
    nova = (await db.execute(select(BlingOrder).where(BlingOrder.item_codigo == KIT))).scalar_one()
    assert (nova.aprovado_por, nova.verificado, nova.item_descricao) == (harry.id, True, NOME_KIT)
    trilha = (await db.execute(select(MargemAudit))).scalar_one()
    assert (trilha.acao, trilha.sku, trilha.valor_novo, trilha.origem, trilha.mudado_por) == (
        "status",
        KIT,
        "Aprovado",
        "pedidos2_incluir",
        harry.id,
    )
    (linha,) = await _linhas(db)
    assert linha.dados["pelo_davinci"] is True
    assert (linha.dados["desconto_antes"], linha.dados["desconto_depois"]) == (3.0, 3.0)
    assert linha.dados["produto_id_depois"] is None


async def test_o_aviso_do_pedido_nao_tira_o_incluido_nem_o_pino(
    client,
    db,
    harry,
    monkeypatch,
):
    conta = await _montar(db, monkeypatch, harry)
    assert (await _incluir(client, KIT)).status_code == 201
    depois = await _espelho(db)

    # A conta de origem não conhece o item: o aviso reescreve o espelho pelo que ELA devolve.
    await _aviso_do_pedido(conta.order)
    await _aviso_do_pedido(conta.order)
    assert await _espelho(db) == depois
    assert [codigo for _i, _id, codigo, *_ in depois] == [AZUL, ROSA, KIT]


async def test_o_mesmo_clique_nao_inclui_duas_vezes(client, db, harry, monkeypatch):
    await _montar(db, monkeypatch, harry)
    chave = "11111111-2222-4333-8444-555555555555"
    r1 = await _incluir(client, KIT, chave=chave)
    r2 = await _incluir(client, KIT, chave=chave)
    assert (r1.status_code, r2.status_code) == (201, 201)
    assert r1.json()["alteracao"]["id"] == r2.json()["alteracao"]["id"]
    assert len(await _locais(db)) == 1 and len(await _linhas(db)) == 1
    # Outro clique (outra chave): já está no pedido.
    r3 = await _incluir(client, KIT_PI)
    assert (r3.status_code, r3.json()["detail"]["code"]) == (409, "ja_no_pedido")
    assert r3.json()["detail"]["message"] == f"{KIT} já está neste pedido."


@pytest.mark.parametrize(
    ("sku", "leitura", "codigo", "mensagem"),
    [
        # Nenhum armazém com saldo no Estoque do DaVinci.
        (KIT, {KIT_PI: 0, KIT_SP: 0}, "sem_estoque", f"Sem estoque disponível de {KIT} agora."),
        # O saldo é de um registro inativo no Estoque.
        (KIT, "inativo", "produto_invalido", None),
        # Produto que o Estoque não tem.
        ("zz999", None, "produto_invalido", None),
        # A mala já está no pedido (com o código que o pedido tem).
        (AZUL, None, "ja_no_pedido", f"{AZUL} já está neste pedido."),
        # O Estoque não respondeu inteiro: ninguém decide.
        (KIT, "incompleta", "indisponivel", None),
    ],
)
async def test_incluir_recusa_e_nada_e_gravado(
    client,
    db,
    harry,
    monkeypatch,
    sku,
    leitura,
    codigo,
    mensagem,
):
    conta = await _montar(db, monkeypatch, harry)
    if leitura == "incompleta":
        _estoque(monkeypatch, _leitura(completa=False))
    elif leitura == "inativo":
        _estoque(monkeypatch, _leitura({KIT_PI: 20}, inativos=(KIT_PI,)))
    elif leitura is not None:
        _estoque(monkeypatch, _leitura({**SALDOS, **leitura}))

    r = await _incluir(client, sku)
    assert r.status_code == 409, r.text
    detalhe = r.json()["detail"]
    assert detalhe["code"] == codigo
    if mensagem:
        assert detalhe["message"] == mensagem
    assert conta.puts() == []
    assert await _locais(db) == [] and await _linhas(db) == []
    assert await _espelho(db) == ESPELHO_ANTES


async def test_estoque_sem_resposta_e_indisponivel(client, db, harry, monkeypatch):
    await _montar(db, monkeypatch, harry)

    async def _cai():
        raise RuntimeError("o Estoque não respondeu")

    monkeypatch.setattr(svc, "_ler_estoque", _cai)
    r = await _incluir(client, KIT)
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "indisponivel")
    assert await _locais(db) == []


async def test_a_busca_do_incluir_traz_o_numero_sem_o_armazem(
    client,
    db,
    harry,
    monkeypatch,
):
    await _montar(db, monkeypatch, harry)
    rota = f"{URL}/produtos-com-estoque"

    # Um resultado por produto (dois armazéns no cadastro), o código sem o armazém, o saldo do
    # Estoque. Acha pelo número, pelo código de um armazém e pelo nome.
    esperado = [{"sku": KIT, "nome": NOME_KIT, "disponivel": 20}]
    for q in ("dg1016", "dg1016+a001", "DG1016.PI", "roxo + fone"):
        d = (await client.get(rota, params={"q": q, "incluir": "1"})).json()
        assert d == {"itens": esperado, "total": 1}, q

    # O que já está no pedido fica de fora, com ou sem o armazém no código.
    for sem in (KIT, KIT_PI):
        d = (await client.get(rota, params={"q": "dg1016", "incluir": "1", "sem": sem})).json()
        assert d == {"itens": [], "total": 0}

    # Sem saldo em nenhum armazém não aparece; com saldo em dois, a soma.
    _estoque(monkeypatch, _leitura({**SALDOS, KIT_PI: 0}))
    assert (await client.get(rota, params={"q": "dg1016", "incluir": "1"})).json()["total"] == 0
    _estoque(monkeypatch, _leitura({**SALDOS, KIT_SP: 3}))
    d = (await client.get(rota, params={"q": "dg1016", "incluir": "1"})).json()
    assert d["itens"] == [{"sku": KIT, "nome": NOME_KIT, "disponivel": 23}]

    # A busca do "Alterar" (sem `incluir`) é a mesma: o número, sem o armazém.
    d = (await client.get(rota, params={"q": "dg1016"})).json()
    assert [x["sku"] for x in d["itens"]] == [KIT]

    # Estoque sem leitura inteira: a busca do Incluir não lista nada (a tela avisa e tenta de novo).
    _estoque(monkeypatch, _leitura(completa=False))
    r = await client.get(rota, params={"q": "dg1016", "incluir": "1"})
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "indisponivel")


async def test_a_lixeira_do_incluido_tira_pelo_davinci_sem_passar_valor(
    client,
    db,
    harry,
    monkeypatch,
    _ambiente,
):
    conta = await _montar(db, monkeypatch, harry)
    assert (await _incluir(client, KIT)).status_code == 201

    r = await _tirar(client, KIT, AZUL)
    assert r.status_code == 201, r.text
    corpo = r.json()
    a = corpo["alteracao"]
    assert a["tipo"] == "produto_removido"
    assert a["texto"] == (
        f"Produto tirado: {NOME_KIT} ({KIT}) · Qtd 1 · 0,01; o total da venda não mudou"
    )
    assert corpo["incluidos"] == []

    # Nenhum PUT; o item sai daqui e o espelho volta a ser o do pedido da conta.
    assert conta.puts() == []
    (local,) = await _locais(db)
    assert local.removido_em is not None
    assert await _espelho(db) == ESPELHO_ANTES
    tipos = sorted(x.tipo for x in await _linhas(db))
    assert tipos == ["produto_incluido", "produto_removido"]
    # O aviso do pedido depois não traz o item de volta.
    await _aviso_do_pedido(conta.order)
    assert await _espelho(db) == ESPELHO_ANTES
    # E dá para incluir de novo.
    assert (await _incluir(client, KIT)).status_code == 201
    assert [x.removido_em is None for x in await _locais(db)] == [False, True]


async def test_saldo_do_numero_puro():
    leitura = _leitura({KIT_PI: 20, KIT_SP: -2, "a019.ci": 5})
    assert svc.saldo_do_numero(leitura, KIT, []) == (True, 20, 20)
    assert svc.saldo_do_numero(leitura, "a019", []) == (True, 5, 5)
    assert svc.saldo_do_numero(leitura, "zz999", []) == (False, 0, 0)
    # Estoque de venda desligado: o Estoque não manda saldo nenhum; vale o cadastro.
    desligado = saldo_lojas_erp.montar_leitura(
        {"chave": "desligada", "efetivo": "desligada", "saldos": {}}, None
    )

    class _Reg:
        def __init__(self, stock, situacao="A"):
            self.stock, self.situacao = stock, situacao

    assert svc.saldo_do_numero(desligado, KIT, [_Reg(4), _Reg(9, "I"), _Reg(1)]) == (True, 4, 5)
    assert svc.saldo_do_numero(desligado, KIT, [_Reg(9, "I")]) == (False, 0, 0)


async def test_a_busca_poe_o_codigo_digitado_primeiro(client, db, harry, monkeypatch):
    """17/12/2026 (Eduardo: o "bp003" sozinho não aparecia no Incluir): os 9 kits que levam o
    produto vêm antes dele no A–Z do nome e ele caía fora dos 8. O código igual ao digitado vem
    primeiro, depois os que começam por ele, depois o resto A–Z."""
    await _montar(db, monkeypatch, harry)
    saldos = dict(SALDOS)
    sozinho, prefixo = "zz777.pi", "zz7770.pi"
    db.add(Product(user_id=harry.id, sku=sozinho, name="Mochila - Bege", stock=5, situacao="A"))
    db.add(Product(user_id=harry.id, sku=prefixo, name="Zebra Teste", stock=5, situacao="A"))
    saldos[sozinho] = saldos[prefixo] = 5
    for i in range(9):
        sku = f"aa10{i}.pi+zz777.pi"
        db.add(Product(user_id=harry.id, sku=sku, name=f"Kit Malas {i}", stock=5, situacao="A"))
        saldos[sku] = 5
    await db.commit()
    _estoque(monkeypatch, _leitura(saldos))

    d = (
        await client.get(f"{URL}/produtos-com-estoque", params={"q": "ZZ777", "incluir": "1"})
    ).json()
    assert d["total"] == 11
    assert len(d["itens"]) == svc.BUSCA_MAXIMO
    assert [x["sku"] for x in d["itens"][:3]] == ["zz777", "zz7770", "aa100+zz777"]
    assert d["itens"][0] == {"sku": "zz777", "nome": "Mochila - Bege", "disponivel": 5}
    # O resto continua A–Z pelo nome.
    nomes = [x["nome"] for x in d["itens"][2:]]
    assert nomes == sorted(nomes)
