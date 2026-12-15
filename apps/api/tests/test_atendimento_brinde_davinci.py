"""O brinde entra PELO DAVINCI, sem o PUT no pedido do Bling (o Marco, 11/12/2026).

"O estoque também é em Estoque no DaVinci, o pedido é em Pedidos no DaVinci; alterar tem que
alterar no DaVinci e mostrar que alterou, não tem mais Bling." O caso que abriu isto: o pedido
313862 (dg057+a001, sem armazém no código) teve o PUT do brinde recusado pelo Bling e ficou sem
o AirTag em todo lugar.

O Bling aqui é FALSO e só é LIDO: qualquer PUT derruba o teste. O Estoque é uma leitura falsa do
ERP (`brinde._ler_estoque`). O que estes testes seguram:

- o brinde é escrito só com o NÚMERO (a019, a075), sem o armazém no código (o Marco, 11/12: "era
  só pra escrever a019… o brinde vai vir do mesmo armazém do pedido"): de onde ele sai é a reserva
  do Estoque que decide (o item sem armazém segue o do produto principal do pedido,
  `erp_local/reserva_pedidos.seguir_principal`, coberto em erp_local_tests/test_pedido_sem_armazem);
  aqui só se confere que algum registro do número tem saldo; sem nenhum, recusa e nada é gravado;
- o item fica em `pedido_item_local`, entra no espelho (a linha e o `itens` que o Estoque lê) com
  o pino Aprovado só nele, e ganha a linha em Pedidos, o estado e a nota;
- o espelho MANTÉM o item nas leituras seguintes da conta (situação 6 e depois);
- a leitura incompleta do Estoque recusa e passa sozinha; o Estoque de venda desligado decide
  pelo cadastro; o espelho que falha fica `incerto` e a tentativa seguinte só refaz o espelho.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select, text, update

from app.config import get_settings
from app.models import (
    AtendimentoBrinde,
    BlingOrder,
    PedidoItemArmazem,
    PedidoItemLocal,
    Product,
)
from app.models.pedido_situacao import TIPO_PRODUTO_INCLUIDO, PedidoAlteracao
from app.services import bling_orders, pedido_itens_locais, saldo_lojas_erp
from app.services.atendimento import brinde, brinde_auto, painel
from tests.test_atendimento_brinde import (  # noqa: F401 — a fixture _chave_do_upsert
    BLING_ID,
    NUMERO,
    PEDIDO,
    BlingFalso,
    _cenario,
    _chave_do_upsert,
    _ligar,
    _nop,
    _notas,
)
from tests.test_atendimento_brinde_auto import RedisFalso
from tests.test_margem_relida_na_hora_m889 import REFRESH_DE_VERDADE, funcao_da_margem, retrato

MIGRATION = Path(__file__).resolve().parents[1] / "alembic/versions/0613_pedido_item_local.py"
TAGS = [".cd", ".ci", ".dv", ".pi", ".ra", ".sp"]


class BlingSoLeitura(BlingFalso):
    """O pedido na conta: só leitura. Escrever lá é o defeito que este arquivo segura."""

    async def update_order(self, bling_id, body):
        raise AssertionError("o brinde pelo DaVinci não escreve no Bling")

    async def find_active_product_by_sku(self, sku, *, estrito=False):
        raise AssertionError("o saldo do brinde vem do Estoque do DaVinci, não do Bling")


def _sem_armazem(codigo="dg057+a001"):
    return [
        {
            "id": 11,
            "codigo": codigo,
            "descricao": "Uranyx A17 + capa",
            "quantidade": 1,
            "valor": 909.0,
            "produto": {"id": 0},
        }
    ]


def _leitura(saldos: dict[str, int] | None = None, *, completa=True, ligada=True):
    """A leitura do Estoque como o ERP a devolve (`saldo_lojas_erp.montar_leitura`)."""
    if not completa:
        return saldo_lojas_erp.montar_leitura(None, None, saldo_lojas_erp.OBSERVAR)
    if not ligada:
        return saldo_lojas_erp.montar_leitura(
            {"chave": "desligado", "efetivo": "desligado", "saldos": {}}, None
        )
    numeros = {"a019.cd": 2598, "a019.ci": 97, "a019.sp": 97, "a075": 4901, **(saldos or {})}
    corpo = {
        "chave": "observar",
        "efetivo": "observar",
        "tags": TAGS,
        "produtos": len(numeros),
        "numeros": {},
        "saldos": {
            sku: {
                "disponivel": n,
                "fisico": n,
                "reservado": 0,
                "ativo": True,
                "numero": sku.split(".")[0],
                "armazem": f".{sku.split('.')[1]}" if "." in sku else None,
                "venda": n,
                "kit": False,
            }
            for sku, n in numeros.items()
        },
    }
    return saldo_lojas_erp.montar_leitura(corpo, None)


@pytest.fixture(autouse=True)
def _ambiente(monkeypatch):
    monkeypatch.setattr(painel, "invalidar_observacoes", _nop)
    retratos: list = []

    async def _retrato(session, **kw):
        retratos.append(kw)

    monkeypatch.setattr(brinde.verificar_margem, "refresh_silent", _retrato)
    monkeypatch.setattr(get_settings(), "atendimento_usuarios", "")
    assert brinde._pelo_bling() is False  # o de fábrica
    return retratos


def _estoque(monkeypatch, leitura):
    async def _ler():
        return leitura

    monkeypatch.setattr(brinde, "_ler_estoque", _ler)


async def _armazem(db, armazem: str, codigo="dg057+a001"):
    db.add(PedidoItemArmazem(bling_id=BLING_ID, item_codigo=codigo, armazem=armazem))
    await db.commit()


async def _espelho(db):
    db.expire_all()
    return (
        (
            await db.execute(
                select(BlingOrder)
                .where(BlingOrder.bling_id == BLING_ID)
                .order_by(BlingOrder.item_index)
            )
        )
        .scalars()
        .all()
    )


async def _estado(db, integ_id):
    db.expire_all()
    return (
        await db.execute(
            select(AtendimentoBrinde).where(
                AtendimentoBrinde.integration_id == integ_id, AtendimentoBrinde.pedido == PEDIDO
            )
        )
    ).scalar_one_or_none()


async def _locais(db):
    db.expire_all()
    return (await db.execute(select(PedidoItemLocal))).scalars().all()


# ─────────────── a pura ───────────────


def test_com_os_itens_soma_aos_produtos_e_nao_repete():
    pedido = {"total": 899.0, "totalProdutos": 899.0, "itens": [{"codigo": "dg057+a001"}]}
    item = {"codigo": "a019.ci", "quantidade": 1, "valor": 0.01, "local": "x1"}
    depois = pedido_itens_locais.com_os_itens(pedido, [item])
    assert [i["codigo"] for i in depois["itens"]] == ["dg057+a001", "a019.ci"]
    assert depois["totalProdutos"] == 899.01 and depois["total"] == 899.0
    # O pedido de quem chamou não muda.
    assert len(pedido["itens"]) == 1 and pedido["totalProdutos"] == 899.0
    # Já está lá (a mesma marca): não entra de novo, nem soma de novo.
    de_novo = pedido_itens_locais.com_os_itens(depois, [item])
    assert len(de_novo["itens"]) == 2 and de_novo["totalProdutos"] == 899.01


# ─────────────── adicionar ───────────────


async def test_brinde_entra_so_com_o_numero_sem_put(db, make_user, monkeypatch):
    """O caso do pedido 313862: dg057+a001 ganha `a019` (sem armazém), e nada vai ao Bling."""
    dono, integ, c = await _cenario(
        db, make_user, resumo="1x Uranyx A17", itens=(("dg057+a001", 1),)
    )
    c_id, integ_id, dono_id = c.id, integ.id, dono.id
    db.add(
        Product(user_id=dono_id, sku="a019.ci", name="AirTag CI", stock=97, bling_product_id=9019)
    )
    await _armazem(db, ".ci")
    bling = BlingSoLeitura(_sem_armazem())
    _ligar(monkeypatch, bling)
    _estoque(monkeypatch, _leitura())

    r = await brinde.adicionar(db, integ_id, PEDIDO, None)

    assert r["ok"] is True and r["estado"] == "adicionado" and r["sku"] == "a019"
    assert set(bling.chamadas) == {"get"}
    linhas = await _espelho(db)
    assert [x.item_codigo for x in linhas] == ["dg057+a001", "a019"]
    assert [x.item_quantidade for x in linhas] == [1, 1]
    assert float(linhas[1].itemvalor) == 0.01 and linhas[1].item_descricao == "AirTag CI"
    # Só a linha do brinde nasce aprovada; sem pessoa, sem autor.
    assert [x.status for x in linhas] == [None, "Aprovado"]
    assert linhas[1].aprovado_por is None
    # O `itens` do pedido é o que a reserva do Estoque lê: o brinde está nele, em todas as linhas.
    for x in linhas:
        assert [i["codigo"] for i in x.itens] == ["dg057+a001", "a019"]
        assert float(x.total) == 899.0 and float(x.totalprodutos) == 899.01
    # Como o item da loja que chega sem armazém: sem o id de produto de armazém nenhum.
    assert "produto" not in linhas[0].itens[1]
    [local] = await _locais(db)
    assert local.item_codigo == "a019" and local.bling_id == BLING_ID
    assert local.numero == NUMERO and float(local.valor) == 0.01 and local.produto_id is None
    assert local.origem == "atendimento_brinde" and local.pino == "Aprovado"
    # A tela Pedidos: a linha "Brinde incluído".
    [alt] = (
        (await db.execute(select(PedidoAlteracao).where(PedidoAlteracao.numero == NUMERO)))
        .scalars()
        .all()
    )
    assert alt.tipo == TIPO_PRODUTO_INCLUIDO and alt.sku_depois == "a019"
    assert alt.nome_depois == "AirTag CI" and alt.dados["origem"] == "atendimento_brinde"
    assert alt.dados["automatico"] is True and "produto_id_depois" not in alt.dados
    assert alt.texto == "Brinde incluído (oferta do não pago): AirTag CI (a019) · Qtd 1 · 0,01"
    notas = await _notas(db, c_id)
    assert any("a019 (automático" in n for n in notas) and not any("a019." in n for n in notas)
    linha = await _estado(db, integ_id)
    assert linha.estado == "adicionado" and linha.sku == "a019" and linha.erro is None


@pytest.mark.parametrize("por_clique", [False, True])
async def test_o_brinde_refaz_o_retrato_da_margem_por_inteiro(
    db, make_user, monkeypatch, _ambiente, por_clique
):
    """M-889: o automático e o do clique relêem também o pedido que já tem linha decidida."""
    dono, integ, _ = await _cenario(db, make_user, itens=(("dg057+a001", 1),))
    _ligar(monkeypatch, BlingSoLeitura(_sem_armazem()))
    _estoque(monkeypatch, _leitura())
    r = await brinde.adicionar(db, integ.id, PEDIDO, dono if por_clique else None)
    assert r["ok"] is True
    assert _ambiente == [{"pedido_bling": NUMERO, "forcar": True}]


async def test_o_brinde_aparece_na_margem_na_hora(db, make_user, monkeypatch):
    """M-889, com a releitura de verdade: no pedido já Aprovado por pessoa, a linha do brinde está
    na Margem assim que ele entra, Aprovada; a outra guarda a decisão dela."""
    dono, integ, _ = await _cenario(db, make_user, itens=(("dg057+a001", 1),))
    integ_id, dono_id = integ.id, dono.id
    await db.execute(update(BlingOrder).values(status="Aprovado", aprovado_por=dono_id))
    await db.commit()
    _ligar(monkeypatch, BlingSoLeitura(_sem_armazem()))
    _estoque(monkeypatch, _leitura())
    monkeypatch.setattr(brinde.verificar_margem, "refresh_silent", REFRESH_DE_VERDADE)
    async with funcao_da_margem(db):
        await brinde.verificar_margem.refresh_for_pedido(db, NUMERO, forcar=True)
        assert set(await retrato(db, NUMERO)) == {"dg057+a001"}
        assert (await brinde.adicionar(db, integ_id, PEDIDO, None))["ok"] is True
        agora = await retrato(db, NUMERO)
    assert {sku: x[1:] for sku, x in agora.items()} == {
        "dg057+a001": ("Aprovado", dono_id),
        "a019": ("Aprovado", dono_id),
    }


async def test_espelho_mantem_o_brinde_nas_leituras_seguintes(db, make_user, monkeypatch):
    """A conta não conhece o brinde: cada leitura dela reescreve o espelho, e o brinde fica."""
    dono, integ, _ = await _cenario(db, make_user, itens=(("dg057+a001", 1),))
    await _armazem(db, ".ci")
    bling = BlingSoLeitura(_sem_armazem())
    _ligar(monkeypatch, bling)
    _estoque(monkeypatch, _leitura())
    dono_id = dono.id
    await brinde.adicionar(db, integ.id, PEDIDO, dono)
    antes = {x.item_index: x.id for x in await _espelho(db)}

    # A mesma situação (6: regrava tudo) e depois outra (21, 15: itens iguais, só a situação).
    for situacao in (6, 21, 15):
        bling.order["situacao"] = {"id": situacao, "valor": 0}
        assert [i["codigo"] for i in bling.order["itens"]] == ["dg057+a001"]
        await bling_orders.upsert_order(db, bling.order)
        await db.commit()
        linhas = await _espelho(db)
        assert [x.item_codigo for x in linhas] == ["dg057+a001", "a019"]
        assert {x.situacao for x in linhas} == {str(situacao)}
        assert [x.status for x in linhas] == [None, "Aprovado"]
        assert linhas[1].aprovado_por == dono_id
        assert {x.item_index: x.id for x in linhas} == antes
    assert len(await _locais(db)) == 1


async def test_linha_do_brinde_que_some_volta_com_o_pino(db, make_user, monkeypatch):
    """Uma gravação antiga apagou a linha do brinde: a leitura seguinte a recria já aprovada."""
    dono, integ, _ = await _cenario(db, make_user, itens=(("dg057+a001", 1),))
    await _armazem(db, ".ci")
    bling = BlingSoLeitura(_sem_armazem())
    _ligar(monkeypatch, bling)
    _estoque(monkeypatch, _leitura())
    await brinde.adicionar(db, integ.id, PEDIDO, None)
    await db.execute(text("DELETE FROM bling_orders WHERE item_codigo = 'a019'"))
    await db.commit()

    bling.order["situacao"] = {"id": 21, "valor": 0}
    await bling_orders.upsert_order(db, bling.order)
    await db.commit()
    linhas = await _espelho(db)
    assert [x.item_codigo for x in linhas] == ["dg057+a001", "a019"]
    assert [x.status for x in linhas] == [None, "Aprovado"]


async def test_item_removido_sai_do_espelho(db, make_user, monkeypatch):
    dono, integ, _ = await _cenario(db, make_user, itens=(("dg057+a001", 1),))
    await _armazem(db, ".ci")
    bling = BlingSoLeitura(_sem_armazem())
    _ligar(monkeypatch, bling)
    _estoque(monkeypatch, _leitura())
    await brinde.adicionar(db, integ.id, PEDIDO, None)
    [local] = await _locais(db)
    await pedido_itens_locais.remover(db, local)
    await bling_orders.upsert_order(db, bling.order)
    await db.commit()
    linhas = await _espelho(db)
    assert [x.item_codigo for x in linhas] == ["dg057+a001"]
    assert [i["codigo"] for i in linhas[0].itens] == ["dg057+a001"]


async def test_pedido_com_armazem_no_codigo_tambem_ganha_o_numero(db, make_user, monkeypatch):
    """Anúncio antigo (dg002.sp): o brinde é `a019` do mesmo jeito; a reserva o põe no ".sp"."""
    dono, integ, _ = await _cenario(db, make_user)
    bling = BlingSoLeitura()
    _ligar(monkeypatch, bling)
    _estoque(monkeypatch, _leitura())
    dono_id = dono.id
    r = await brinde.adicionar(db, integ.id, PEDIDO, dono)
    assert r["sku"] == "a019" and "put" not in bling.chamadas
    linhas = await _espelho(db)
    assert [x.item_codigo for x in linhas] == ["dg002.sp", "a019"]
    assert linhas[1].aprovado_por == dono_id


async def test_sem_saldo_no_armazem_do_pedido_entra_assim_mesmo(db, make_user, monkeypatch):
    """Sem AirTag no armazém do celular, mas com em outro: entra, e a reserva o deixa no de maior
    Disponível (a regra do Estoque para o item que não cabe no armazém do principal)."""
    dono, integ, _ = await _cenario(db, make_user, itens=(("dg057+a001", 1),))
    await _armazem(db, ".ci")
    _ligar(monkeypatch, BlingSoLeitura(_sem_armazem()))
    _estoque(monkeypatch, _leitura({"a019.ci": 0}))
    r = await brinde.adicionar(db, integ.id, PEDIDO, None)
    assert r["sku"] == "a019"


async def test_nao_depende_da_escolha_da_reserva(db, make_user, monkeypatch):
    """A reserva ainda não leu o pedido (sem linha em pedido_item_armazem): o número igual."""
    dono, integ, _ = await _cenario(db, make_user, itens=(("dg057+a001", 1),))
    _ligar(monkeypatch, BlingSoLeitura(_sem_armazem()))
    _estoque(monkeypatch, _leitura())
    r = await brinde.adicionar(db, integ.id, PEDIDO, None)
    assert r["sku"] == "a019"
    assert [x.item_codigo for x in await _espelho(db)] == ["dg057+a001", "a019"]


async def test_sem_saldo_nenhum_recusa_e_nada_fica(db, make_user, monkeypatch):
    dono, integ, _ = await _cenario(db, make_user, itens=(("dg057+a001", 1),))
    await _armazem(db, ".ci")
    _ligar(monkeypatch, BlingSoLeitura(_sem_armazem()))
    # A capa de iPhone (a019.us) tem saldo e não é o brinde: não conta.
    _estoque(monkeypatch, _leitura({"a019.ci": 0, "a019.cd": 0, "a019.sp": 0, "a019.us": 50}))
    integ_id = integ.id
    with pytest.raises(brinde.BrindeRecusado) as e:
        await brinde.adicionar(db, integ_id, PEDIDO, None)
    await db.rollback()
    assert e.value.code == "sem_saldo" and "Estoque" in e.value.detail
    assert await _locais(db) == [] and await _estado(db, integ_id) is None
    assert [x.item_codigo for x in await _espelho(db)] == ["dg057+a001"]


async def test_estoque_sem_resposta_recusa_e_o_automatico_volta(db, make_user, monkeypatch):
    dono, integ, _ = await _cenario(db, make_user, itens=(("dg057+a001", 1),))
    await _armazem(db, ".ci")
    _ligar(monkeypatch, BlingSoLeitura(_sem_armazem()))
    _estoque(monkeypatch, _leitura(completa=False))
    with pytest.raises(brinde.BrindeRecusado) as e:
        await brinde.adicionar(db, integ.id, PEDIDO, None)
    await db.rollback()
    assert e.value.code == "estoque_indisponivel"
    assert "estoque_indisponivel" in brinde_auto.ESPERAS
    assert await _locais(db) == []


async def test_estoque_de_venda_desligado_decide_pelo_cadastro(db, make_user, monkeypatch):
    """Com a chave em Desligado o Estoque não manda saldo: vale o `products.stock` do DaVinci."""
    dono, integ, _ = await _cenario(db, make_user, itens=(("dg057+a001", 1),))
    db.add(Product(user_id=dono.id, sku="a019.ci", name="AirTag CI", stock=0))
    db.add(Product(user_id=dono.id, sku="a019.cd", name="AirTag CD", stock=5))
    await _armazem(db, ".ci")
    _ligar(monkeypatch, BlingSoLeitura(_sem_armazem()))
    _estoque(monkeypatch, _leitura(ligada=False))
    r = await brinde.adicionar(db, integ.id, PEDIDO, None)
    assert r["sku"] == "a019"
    # O nome sai sempre do mesmo registro do cadastro (o primeiro ativo pelo código).
    assert (await _espelho(db))[1].item_descricao == "AirTag CD"


async def test_desligado_sem_saldo_no_cadastro_recusa(db, make_user, monkeypatch):
    """Só a capa de iPhone (a019.us) e um registro inativo têm saldo: não é o brinde."""
    dono, integ, _ = await _cenario(db, make_user, itens=(("dg057+a001", 1),))
    db.add(Product(user_id=dono.id, sku="a019.ci", name="AirTag CI", stock=0))
    db.add(Product(user_id=dono.id, sku="a019.sp", name="AirTag SP", stock=7, situacao="I"))
    db.add(Product(user_id=dono.id, sku="a019.us", name="Capa iPhone", stock=9))
    _ligar(monkeypatch, BlingSoLeitura(_sem_armazem()))
    _estoque(monkeypatch, _leitura(ligada=False))
    with pytest.raises(brinde.BrindeRecusado) as e:
        await brinde.adicionar(db, integ.id, PEDIDO, None)
    await db.rollback()
    assert e.value.code == "sem_saldo" and await _locais(db) == []


async def test_chaveiro_da_mala(db, make_user, monkeypatch):
    dono, integ, _ = await _cenario(
        db, make_user, resumo="1x Mala de Viagem G", itens=(("b008.18.24", 1),)
    )
    bling = BlingSoLeitura(_sem_armazem("b008.18.24"))
    _ligar(monkeypatch, bling)
    _estoque(monkeypatch, _leitura())
    r = await brinde.adicionar(db, integ.id, PEDIDO, None)
    assert r["sku"] == "a075" and "put" not in bling.chamadas
    assert [x.item_codigo for x in await _espelho(db)] == ["b008.18.24", "a075"]


async def test_segunda_vez_nao_repete(db, make_user, monkeypatch):
    dono, integ, _ = await _cenario(db, make_user, itens=(("dg057+a001", 1),))
    await _armazem(db, ".ci")
    _ligar(monkeypatch, BlingSoLeitura(_sem_armazem()))
    _estoque(monkeypatch, _leitura())
    integ_id = integ.id
    await brinde.adicionar(db, integ_id, PEDIDO, None)
    r = await brinde.adicionar(db, integ_id, PEDIDO, dono)
    assert r["ok"] is True and r["ja_estava"] is True
    assert len(await _locais(db)) == 1 and len(await _espelho(db)) == 2


async def test_espelho_que_falha_fica_incerto_e_a_seguinte_so_refaz(db, make_user, monkeypatch):
    dono, integ, _ = await _cenario(db, make_user, itens=(("dg057+a001", 1),))
    integ_id = integ.id
    await _armazem(db, ".ci")
    _ligar(monkeypatch, BlingSoLeitura(_sem_armazem()))
    leituras = []

    async def _ler():
        leituras.append(1)
        return _leitura()

    monkeypatch.setattr(brinde, "_ler_estoque", _ler)
    de_verdade = bling_orders.upsert_order

    async def _quebra(*a, **kw):
        raise RuntimeError("espelho fora")

    monkeypatch.setattr(brinde.bling_orders_svc, "upsert_order", _quebra)
    r = await brinde.adicionar(db, integ_id, PEDIDO, None)
    assert r["ok"] is False and r["estado"] == "incerto"
    assert len(await _locais(db)) == 1 and len(await _espelho(db)) == 1

    monkeypatch.setattr(brinde.bling_orders_svc, "upsert_order", de_verdade)
    r = await brinde.adicionar(db, integ_id, PEDIDO, None)
    assert r["ok"] is True and r["estado"] == "adicionado" and r["sku"] == "a019"
    assert len(await _locais(db)) == 1
    assert [x.item_codigo for x in await _espelho(db)] == ["dg057+a001", "a019"]
    # A segunda não escolhe de novo: o item já estava guardado.
    assert len(leituras) == 1


async def test_brinde_guardado_com_armazem_segue_como_esta(db, make_user, monkeypatch):
    """O brinde escrito antes desta mudança (a019.ci, o do pedido 313862): a tentativa seguinte só
    refaz o espelho com o código guardado. Não nasce um segundo brinde sem armazém."""
    dono, integ, _ = await _cenario(db, make_user, itens=(("dg057+a001", 1),))
    integ_id = integ.id
    await pedido_itens_locais.incluir(
        db,
        bling_id=BLING_ID,
        numero=NUMERO,
        codigo="a019.ci",
        descricao="AirTag CI",
        valor=0.01,
        origem=brinde.ORIGEM_LOCAL,
        pino="Aprovado",
    )
    await db.commit()
    _ligar(monkeypatch, BlingSoLeitura(_sem_armazem()))
    _estoque(monkeypatch, _leitura())
    r = await brinde.adicionar(db, integ_id, PEDIDO, None)
    assert r["ok"] is True and r["sku"] == "a019.ci" and r["ja_estava"] is True
    assert [x.item_codigo for x in await _locais(db)] == ["a019.ci"]
    assert [x.item_codigo for x in await _espelho(db)] == ["dg057+a001", "a019.ci"]
    assert (await _estado(db, integ_id)).sku == "a019.ci"


def test_painel_sugere_o_numero(monkeypatch):
    """O que o painel mostra antes do clique: o número; o lote só no caminho do Bling (reserva)."""
    itens = [{"sku": "dg002.sp"}]
    assert brinde._sugestao("airtag", itens) == "a019"
    assert brinde._sugestao("chaveiro", [{"sku": "b008.18.24"}]) == "a075"
    assert brinde._sugestao(None, itens) is None
    monkeypatch.setattr(brinde, "_pelo_bling", lambda: True)
    assert brinde._sugestao("airtag", itens) == "a019.sp"


async def test_brinde_que_ja_esta_na_conta_nao_ganha_outro(db, make_user, monkeypatch):
    """Posto à mão (ou pelo PUT de antes): só marca, sem item local."""
    dono, integ, _ = await _cenario(db, make_user)
    bling = BlingSoLeitura()
    bling.order["itens"].append(
        {"id": 12, "codigo": "a019.sp", "descricao": "AirTag", "quantidade": 1, "valor": 0.01}
    )
    _ligar(monkeypatch, bling)
    _estoque(monkeypatch, _leitura())
    r = await brinde.adicionar(db, integ.id, PEDIDO, dono)
    assert r["ok"] is True and r["ja_estava"] is True and r["sku"] == "a019.sp"
    assert await _locais(db) == []
    assert [x.item_codigo for x in await _espelho(db)] == ["dg002.sp", "a019.sp"]


async def test_travas_de_sempre_recusam_sem_gravar(db, make_user, monkeypatch):
    dono, integ, _ = await _cenario(db, make_user, itens=(("dg057+a001", 1),))
    await _armazem(db, ".ci")
    _estoque(monkeypatch, _leitura())
    integ_id = integ.id
    _ligar(monkeypatch, BlingSoLeitura(_sem_armazem(), situacao=21))
    with pytest.raises(brinde.BrindeRecusado) as e:
        await brinde.adicionar(db, integ_id, PEDIDO, None)
    await db.rollback()
    assert e.value.code == "situacao_mudou"
    _ligar(monkeypatch, BlingSoLeitura(_sem_armazem(), nf=555))
    with pytest.raises(brinde.BrindeRecusado) as e:
        await brinde.adicionar(db, integ_id, PEDIDO, None)
    await db.rollback()
    assert e.value.code == "nf_emitida"
    assert await _locais(db) == []


async def test_pedido_sem_item_local_grava_como_sempre(db, make_user):
    """O espelho de quem não tem item local: igual ao que a conta devolveu."""
    await _cenario(db, make_user)
    bling = BlingFalso()
    await bling_orders.upsert_order(db, bling.order)
    await db.commit()
    linhas = await _espelho(db)
    assert [x.item_codigo for x in linhas] == ["dg002.sp"]
    assert float(linhas[0].totalprodutos) == 899.0
    assert [i["codigo"] for i in linhas[0].itens] == ["dg002.sp"]


# ─────────────── o automático ───────────────


class RedisComApagar(RedisFalso):
    async def delete(self, chave):
        self._vivo()
        self.dados.pop(chave, None)


async def test_robo_volta_ao_pedido_que_o_bling_recusou(db, make_user, monkeypatch):
    """O pedido 313862: o robô tentou pelo Bling, foi recusado e deixou à pessoa. Com o brinde
    entrando pelo DaVinci, a rodada seguinte volta a ele e põe o brinde, sem ninguém clicar."""
    _, integ, c = await _cenario(db, make_user, itens=(("dg057+a001", 1),))
    c_id = c.id
    await _armazem(db, ".ci")
    redis = RedisComApagar()
    monkeypatch.setattr(brinde_auto, "redis", redis)
    monkeypatch.setattr(get_settings(), "atendimento_brinde_auto", True)

    # Ontem: o caminho de antes, e o Bling recusa o PUT.
    monkeypatch.setattr(brinde, "_pelo_bling", lambda: True)
    recusa = BlingFalso(_sem_armazem())
    recusa.falha_put = "4xx"
    _ligar(monkeypatch, recusa)
    resumo = await brinde_auto.rodada()
    assert resumo["deixados"] == 1 and resumo["codigos"] == {"bling_recusou": 1}
    assert (await brinde_auto.rodada())["pulados"] == {"da_pessoa": 1}
    assert len(await _notas(db, c_id)) == 1

    # Hoje: pelo DaVinci. A marca de ontem não vale mais.
    monkeypatch.setattr(brinde, "_pelo_bling", lambda: False)
    _ligar(monkeypatch, BlingSoLeitura(_sem_armazem()))
    _estoque(monkeypatch, _leitura())
    resumo = await brinde_auto.rodada()
    assert resumo["adicionados"] == 1 and resumo["deixados"] == 0
    assert [x.item_codigo for x in await _espelho(db)] == ["dg057+a001", "a019"]
    assert redis.chaves("fim") == []
    notas = await _notas(db, c_id)
    assert len(notas) == 2 and "Brinde adicionado" in notas[-1] and "a019 (" in notas[-1]
    # Feito: a rodada seguinte não tem mais o que tentar.
    assert (await brinde_auto.rodada())["tentados"] == 0


def test_so_caduca_o_motivo_que_era_do_bling(monkeypatch):
    assert brinde_auto._caducou("bling_recusou") and brinde_auto._caducou(b"incerto_esgotado")
    # Quem decidiu foi outra coisa (a NF saiu, o rastreio, a Margem): segue com a pessoa.
    assert not brinde_auto._caducou("nf_emitida") and not brinde_auto._caducou("rastreio")
    monkeypatch.setattr(brinde, "_pelo_bling", lambda: True)
    assert not brinde_auto._caducou("bling_recusou")


# ─────────────── a migration ───────────────


async def test_migration_sobe_e_desce(db):
    spec = importlib.util.spec_from_file_location("migration_0613", MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.revision == "0613_pedido_item_local"
    assert mod.down_revision == "0612_pricing_tarefas_contas"
    schema = get_settings().database_schema
    mod.SCHEMA = schema

    async def existe() -> bool:
        return bool(
            await db.scalar(
                text(
                    "SELECT 1 FROM information_schema.tables"
                    " WHERE table_schema = :s AND table_name = 'pedido_item_local'"
                ),
                {"s": schema},
            )
        )

    def _rodar(conn, funcao):
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            funcao()

    novo = (
        "INSERT INTO pedido_item_local (id, bling_id, item_codigo, valor, origem)"
        " VALUES (gen_random_uuid(), 1, 'a019.ci', 0.01, 'atendimento_brinde')"
    )
    conn = await db.connection()
    assert await existe()
    await conn.run_sync(_rodar, mod.downgrade)
    assert not await existe()
    await conn.run_sync(_rodar, mod.upgrade)
    assert await existe()
    await db.commit()
    # Um código por origem em cada pedido, entre os vivos; o removido libera o lugar.
    await db.execute(text(novo))
    await db.commit()
    with pytest.raises(Exception, match="uq_pedido_item_local_vivo"):
        await db.execute(text(novo))
    await db.rollback()
    await db.execute(text("UPDATE pedido_item_local SET removido_em = now()"))
    await db.execute(text(novo))
    await db.execute(text("DELETE FROM pedido_item_local"))
    await db.commit()
