"""M-579 (Harry 06/12/2026): Cadastros › Categoria de venda exclui várias de uma vez (a peça da
M-550), com UM destino para os produtos das em uso — services/categorias_venda_lote.py e a rota
POST /api/produto-cadastros/categorias-venda/excluir-varios.

Os TESTES do pedido, no lado do servidor (só categorias e produtos criados aqui):
(b) "teste A" e "teste B" incluídas pela rota de hoje, sem uso, saem juntas ("Não transferir");
(c) "teste C" (em uso: 1 produto) e "teste D" (sem uso) com "Não transferir": D sai, C é recusada
    com "em uso: 1 produto" e o produto continua nela;
(d) o detalhe de C: "1 produto", o centro, o aviso de hoje e o menu (as outras ativas do Celular,
    sem C, sem Eletro e Mala); com destino "teste E": o produto vai para E com a margem e o frete
    COMO HOJE (o mesmo resultado do DELETE de um item, conferido lado a lado) e a frase "1 produto
    foi para teste E.";
(h) não administrador: o servidor recusa (403 admin_only), nada sai;
(i) E (em uso) com destino E, inexistente ou inativo: recusada; o produto segue em E;
(j) Histórico: o lote grava o mesmo que o DELETE de hoje; o "só conferir" não grava nada.
E o contrato da peça: válidas + recusadas (a recusa no meio não derruba as outras), limite de
1.000, destino de outro centro, destino entre os marcados, o uso que mudou desde a janela, a em uso
sem a janela, a trava de hoje (em uso sem outra ativa no centro) e o produto inativo contando.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select, update

from app.config import get_settings
from app.models import (
    CentroCusto,
    HistoricoAlteracao,
    PricingAccount,
    PricingPlatform,
    PricingProduct,
    Product,
    Segment,
    UserRole,
)
from app.security.jwt import issue_session_token
from app.services.excluir_varios import MOTIVO_LIMITE

pytestmark = pytest.mark.asyncio

D = Decimal
ROTA = "/api/produto-cadastros/categorias-venda"
LOTE = f"{ROTA}/excluir-varios"
CELULAR = ["regular", "robusto", "teste C", "teste D", "teste E"]
ELETRO = ["airfryer", "teste F"]
MALA = ["mala bordo", "frasqueira"]


@pytest.fixture
async def cena(db, make_user):
    """Celular (regular, robusto, teste C, teste D, teste E), Eletro (airfryer, teste F) e Mala
    (mala bordo, frasqueira), com os centros de custo apontando para as raízes; o produto de teste
    1 (ativo) em C e o 2 em F; uma conta do Celular com margem/frete diferentes em cada coluna."""
    admin = await make_user(role=UserRole.ADMIN)
    raizes: dict[str, Segment] = {}
    folhas: dict[str, Segment] = {}
    for ordem, (nome, filhas) in enumerate(
        (("Celular", CELULAR), ("Eletro", ELETRO), ("Mala", MALA))
    ):
        raiz = Segment(name=nome, slug=nome.lower(), sort_order=ordem)
        db.add(raiz)
        await db.flush()
        db.add(CentroCusto(nome=nome, segment_id=raiz.id, fixo=True))
        raizes[nome] = raiz
        for i, filha in enumerate(filhas):
            s = Segment(
                parent_id=raiz.id, name=filha, slug=f"{nome.lower()}-{i}", sort_order=i, active=True
            )
            db.add(s)
            folhas[filha] = s
    await db.flush()
    p1 = PricingProduct(
        user_id=admin.id,
        sku="tst001",
        name="produto teste 1",
        segment_id=folhas["teste C"].id,
        cost_kit1=D("100"),
    )
    p2 = PricingProduct(
        user_id=admin.id,
        sku="tst002",
        name="produto teste 2",
        segment_id=folhas["teste F"].id,
        cost_kit1=D("50"),
    )
    conta = PricingAccount(
        user_id=admin.id,
        name="Shopee teste",
        platform=PricingPlatform.SHOPEE,
        segment_id=raizes["Celular"].id,
        commission=D("0.20"),
        margem_minima_pct=D("25"),
        **_colunas(CELULAR, folhas),
    )
    db.add_all([p1, p2, conta])
    await db.commit()
    return {"admin": admin, "raizes": raizes, "folhas": folhas, "p1": p1, "p2": p2, "conta": conta}


def _colunas(nomes: list[str], folhas: dict[str, Segment]) -> dict:
    """margin/shipping/slot de cada posição, diferentes em cada coluna (0,31 / 11, 0,32 / 12…)."""
    campos: dict = {}
    for n, nome in enumerate(nomes, start=1):
        campos[f"margin{n}"] = D(f"0.{30 + n}")
        campos[f"shipping{n}"] = D(str(10 + n))
        campos[f"slot{n}_segment_id"] = folhas[nome].id
    return campos


async def _filhas(db, raiz: Segment) -> list[str]:
    linhas = (
        await db.execute(
            select(Segment)
            .where(Segment.parent_id == raiz.id)
            .order_by(Segment.sort_order)
            .execution_options(populate_existing=True)
        )
    ).scalars()
    return [s.name for s in linhas]


async def _segmento_de(db, modelo, id_):
    obj = (
        await db.execute(
            select(modelo).where(modelo.id == id_).execution_options(populate_existing=True)
        )
    ).scalar_one()
    return obj.segment_id


async def _conta(db, conta_id) -> PricingAccount:
    return (
        await db.execute(
            select(PricingAccount)
            .where(PricingAccount.id == conta_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


def _ids(*segs: Segment) -> list[str]:
    return [str(s.id) for s in segs]


async def _conferir(client, *segs: Segment) -> dict:
    r = await client.post(LOTE, json={"ids": _ids(*segs), "so_conferir": True})
    assert r.status_code == 200, r.text
    return r.json()


async def _lote(client, segs, destino=None, vistos: dict | None = None) -> dict:
    """O que a janela manda: os ids, o destino e os detalhes que ela mostrou (vistos)."""
    vistos = vistos or {}
    corpo = {
        "ids": _ids(*segs),
        "destino_id": str(destino.id) if isinstance(destino, Segment) else destino,
        "confirmados": list(vistos),
        "vistos": vistos,
    }
    r = await client.post(LOTE, json=corpo)
    assert r.status_code == 200, r.text
    return r.json()


async def _janela_e_lote(client, segs, destino=None) -> dict:
    """Como a tela: o "só conferir" primeiro e o lote com o que a janela mostrou."""
    conf = await _conferir(client, *segs)
    vistos = {i: d["texto"] for i, d in conf["detalhes"].items()}
    return await _lote(client, segs, destino, vistos)


# ============================================================ (b) incluir e excluir sem uso


async def test_b_incluidas_sem_uso_saem_juntas(client, db, auth_as, cena):
    auth_as(cena["admin"])
    centro = (
        await db.execute(select(CentroCusto).where(CentroCusto.nome == "Celular"))
    ).scalar_one()
    novas = []
    for nome in ("teste A", "teste B"):
        r = await client.post(ROTA, json={"centro_custo_id": str(centro.id), "nome": nome})
        assert r.status_code == 201, r.text
        novas.append(await db.get(Segment, r.json()["id"]))
    conf = await _conferir(client, *novas)
    assert conf["recusados"] == []
    for s in novas:
        d = conf["detalhes"][str(s.id)]
        assert (d["texto"], d["centro_custo"], d["em_uso"], d["destinos"]) == (
            "sem uso",
            "Celular",
            False,
            [],
        )
    # O "só conferir" não apaga nada.
    assert await _filhas(db, cena["raizes"]["Celular"]) == [*CELULAR, "teste A", "teste B"]

    r = await _janela_e_lote(client, novas)  # "Não transferir"
    assert sorted(r["excluidos"]) == sorted(_ids(*novas))
    assert r["recusados"] == []
    assert "mensagem" not in r  # nada foi transferido
    assert await _filhas(db, cena["raizes"]["Celular"]) == CELULAR


# ============================================================ (c) Não transferir


async def test_c_nao_transferir_em_uso_recusada_sem_uso_sai(client, db, auth_as, cena):
    auth_as(cena["admin"])
    f = cena["folhas"]
    r = await _janela_e_lote(client, [f["teste C"], f["teste D"]])
    assert r["excluidos"] == [str(f["teste D"].id)]
    assert r["recusados"] == [
        {"id": str(f["teste C"].id), "nome": "Celular › teste C", "motivo": "em uso: 1 produto"}
    ]
    assert "teste C" in await _filhas(db, cena["raizes"]["Celular"])
    assert "teste D" not in await _filhas(db, cena["raizes"]["Celular"])
    assert await _segmento_de(db, PricingProduct, cena["p1"].id) == f["teste C"].id


# ============================================================ (d) com destino, como hoje


async def test_d_detalhe_de_c_e_o_menu(client, db, auth_as, cena):
    auth_as(cena["admin"])
    f = cena["folhas"]
    # O produto da tela Produtos antiga não trava (vai junto), como hoje.
    db.add(
        Product(user_id=cena["admin"].id, sku="tst001.sp", name="velho", segment_id=f["teste C"].id)
    )
    await db.commit()
    d = (await _conferir(client, f["teste C"]))["detalhes"][str(f["teste C"].id)]
    assert d["texto"] == "1 produto"
    assert (d["centro_custo"], d["centro_id"]) == ("Celular", str(cena["raizes"]["Celular"].id))
    assert (d["em_uso"], d["produtos"], d["contas"], d["produtos_tela_produtos"]) == (True, 1, 0, 1)
    # O aviso de hoje (o quadro vermelho da lixeira) e a mesma contagem do GET /uso de hoje.
    hoje = (await client.get(f"{ROTA}/{f['teste C'].id}/uso")).json()
    assert (
        d["mensagem"]
        == hoje["mensagem"]
        == (
            "“teste C” (Celular) está em uso: 1 produto da tela Vendas. Escolha para qual "
            "categoria de venda ele vai antes de excluir."
        )
    )
    assert d["produtos"] == hoje["produtos"]
    # O menu: as outras ATIVAS do Celular (com E, sem C, sem Eletro e Mala), na ordem das colunas.
    assert [x["nome"] for x in d["destinos"]] == ["regular", "robusto", "teste D", "teste E"]
    assert [x["nome"] for x in d["destinos"]] == [x["nome"] for x in hoje["destinos"]]
    # A do meio: as seguintes andam uma posição (a confirmação de hoje).
    assert d["sobem"] == ["teste D", "teste E"] and d["contas_centro"] == 1


async def test_d_com_destino_transfere_como_o_delete_de_hoje(client, db, auth_as, make_user):
    """O mesmo cenário em dois centros iguais: no Celular pelo lote (destino E), no Eletro pelo
    DELETE de hoje (destino E). Produto, colunas da conta, posições e Custo total ficam iguais."""
    admin = await make_user(role=UserRole.ADMIN)
    auth_as(admin)
    cenas = {}
    for ordem, nome in enumerate(("Celular", "Eletro")):
        raiz = Segment(name=nome, slug=nome.lower(), sort_order=ordem)
        db.add(raiz)
        await db.flush()
        db.add(CentroCusto(nome=nome, segment_id=raiz.id, fixo=True))
        folhas = {}
        for i, filha in enumerate(CELULAR):
            s = Segment(parent_id=raiz.id, name=filha, slug=f"{nome}-{i}", sort_order=i)
            db.add(s)
            folhas[filha] = s
        await db.flush()
        prod = PricingProduct(
            user_id=admin.id,
            sku=f"{nome}1",
            name="produto teste 1",
            segment_id=folhas["teste C"].id,
            cost_kit1=D("100"),
        )
        conta = PricingAccount(
            user_id=admin.id,
            name=f"Shopee {nome}",
            platform=PricingPlatform.SHOPEE,
            segment_id=raiz.id,
            commission=D("0.20"),
            margem_minima_pct=D("25"),
            **_colunas(CELULAR, folhas),
        )
        db.add_all([prod, conta])
        cenas[nome] = (raiz, folhas, prod, conta)
    await db.commit()

    raiz, folhas, prod, conta = cenas["Celular"]
    r = await _janela_e_lote(client, [folhas["teste C"]], destino=folhas["teste E"])
    assert r["excluidos"] == [str(folhas["teste C"].id)] and r["recusados"] == []
    assert r["mensagem"] == "1 produto foi para teste E."

    eraiz, efolhas, eprod, econta = cenas["Eletro"]
    h = await client.delete(
        f"{ROTA}/{efolhas['teste C'].id}", params={"destino_id": str(efolhas["teste E"].id)}
    )
    assert h.status_code == 204, h.text

    async def estado(raiz, folhas, prod, conta):
        nomes = {s.id: s.name for s in folhas.values()}
        c = await _conta(db, conta.id)
        colunas = [
            (
                getattr(c, f"margin{n}"),
                getattr(c, f"shipping{n}"),
                nomes.get(getattr(c, f"slot{n}_segment_id")),
            )
            for n in range(1, 11)
        ]
        return (
            await _filhas(db, raiz),
            nomes[await _segmento_de(db, PricingProduct, prod.id)],
            colunas,
            c.custo_total_pct,
        )

    lote = await estado(*cenas["Celular"])
    hoje = await estado(*cenas["Eletro"])
    assert lote == hoje
    filhas, destino, colunas, _custo = lote
    assert filhas == ["regular", "robusto", "teste D", "teste E"]
    assert destino == "teste E"
    # D e E andaram uma posição levando a margem e o frete de cada conta (M-91, como hoje).
    assert colunas[2:5] == [
        (D("0.34"), D("14"), "teste D"),
        (D("0.35"), D("15"), "teste E"),
        (None, None, None),
    ]


# ============================================================ destinos que não valem


async def test_destino_de_outro_centro_recusado_com_o_motivo(client, db, auth_as, cena):
    """C (Celular) e F (Eletro) em uso com o destino E (Celular): C transfere e sai; F é recusada
    com a frase de hoje e o produto 2 fica nela."""
    auth_as(cena["admin"])
    f = cena["folhas"]
    r = await _janela_e_lote(client, [f["teste C"], f["teste F"]], destino=f["teste E"])
    assert r["excluidos"] == [str(f["teste C"].id)]
    assert r["recusados"] == [
        {
            "id": str(f["teste F"].id),
            "nome": "Eletro › teste F",
            "motivo": "Escolha outra categoria de venda ativa de Eletro para receber os produtos "
            "e as contas de “teste F”.",
        }
    ]
    assert r["mensagem"] == "1 produto foi para teste E."
    assert await _segmento_de(db, PricingProduct, cena["p1"].id) == f["teste E"].id
    assert await _segmento_de(db, PricingProduct, cena["p2"].id) == f["teste F"].id


async def test_i_destino_ela_mesma_inexistente_ou_inativo(client, db, auth_as, cena):
    """(i) E (em uso) com destino E, inexistente ou inativo: recusada; o produto segue em E."""
    auth_as(cena["admin"])
    f = cena["folhas"]
    p1 = cena["p1"]
    await db.execute(
        update(PricingProduct).where(PricingProduct.id == p1.id).values(segment_id=f["teste E"].id)
    )
    await db.commit()
    inativa = await db.get(Segment, f["frasqueira"].id)
    inativa.active = False
    await db.commit()
    for destino in (f["teste E"], str(uuid4()), f["frasqueira"], f["teste D"]):
        if destino is f["teste D"]:
            seg = await db.get(Segment, f["teste D"].id)
            seg.active = False
            await db.commit()
        r = await _janela_e_lote(client, [f["teste E"]], destino=destino)
        assert r["excluidos"] == [], destino
        assert len(r["recusados"]) == 1 and r["recusados"][0]["id"] == str(f["teste E"].id)
        assert "mensagem" not in r
        assert await _segmento_de(db, PricingProduct, p1.id) == f["teste E"].id
    assert "teste E" in await _filhas(db, cena["raizes"]["Celular"])


async def test_destino_entre_os_marcados_nada_transfere(client, db, auth_as, cena):
    """C (em uso) e D (sem uso) com o destino D: C recusada (nada transferido); D sai."""
    auth_as(cena["admin"])
    f = cena["folhas"]
    r = await _janela_e_lote(client, [f["teste C"], f["teste D"]], destino=f["teste D"])
    assert r["excluidos"] == [str(f["teste D"].id)]
    assert r["recusados"][0]["id"] == str(f["teste C"].id)
    assert r["recusados"][0]["motivo"] == (
        "O destino escolhido também está marcado para sair: nada foi transferido."
    )
    assert await _segmento_de(db, PricingProduct, cena["p1"].id) == f["teste C"].id


async def test_destino_marcado_escrito_de_outro_jeito(client, db, auth_as, cena):
    """O id do destino marcado em maiúsculas é a MESMA categoria: C (em uso) é recusada e nada é
    transferido para E, que também está marcada (revisão)."""
    auth_as(cena["admin"])
    f = cena["folhas"]
    ids = [str(f["teste C"].id), str(f["teste E"].id).upper()]
    conf = await client.post(LOTE, json={"ids": ids, "so_conferir": True})
    vistos = {i: d["texto"] for i, d in conf.json()["detalhes"].items()}
    assert len(vistos) == 2
    r = await client.post(
        LOTE,
        json={
            "ids": ids,
            "destino_id": str(f["teste E"].id),
            "confirmados": list(vistos),
            "vistos": vistos,
        },
    )
    r = r.json()
    motivos = {x["id"]: x["motivo"] for x in r["recusados"]}
    assert motivos[ids[0]] == (
        "O destino escolhido também está marcado para sair: nada foi transferido."
    )
    assert "mensagem" not in r
    assert await _segmento_de(db, PricingProduct, cena["p1"].id) == f["teste C"].id


# ============================================================ a janela e o mesmo número


async def test_uso_que_mudou_desde_a_janela_recusa(client, db, auth_as, cena):
    """A janela mostrou "1 produto"; entrou outro antes do Excluir: recusada (o número da janela
    e o da exclusão são o mesmo) e nada é transferido. Sem a janela (vistos vazio), nada sai: a
    em uso não transfere e a sem uso não sai sem a confirmação de hoje (revisão)."""
    auth_as(cena["admin"])
    f = cena["folhas"]
    conf = await _conferir(client, f["teste C"])
    vistos = {i: d["texto"] for i, d in conf["detalhes"].items()}
    db.add(
        PricingProduct(
            user_id=cena["admin"].id, sku="tst003", name="outro", segment_id=f["teste C"].id
        )
    )
    await db.commit()
    r = await _lote(client, [f["teste C"]], f["teste E"], vistos)
    assert r["excluidos"] == []
    assert r["recusados"][0]["motivo"] == (
        "O uso mudou desde a conferência (agora: 2 produtos). Abra a janela de novo."
    )
    r = await _lote(client, [f["teste C"], f["teste D"]], f["teste E"], {})
    assert r["excluidos"] == []
    assert {x["id"]: x["motivo"] for x in r["recusados"]} == {
        str(f["teste C"].id): "Confira o uso antes de transferir: abra a janela de novo.",
        str(f["teste D"].id): "Confira antes de excluir: abra a janela de novo.",
    }
    assert await _segmento_de(db, PricingProduct, cena["p1"].id) == f["teste C"].id
    assert await _filhas(db, cena["raizes"]["Celular"]) == CELULAR


async def test_sem_uso_que_a_janela_nao_conferiu_nao_sai(client, db, auth_as, cena):
    """A janela mostrou o detalhe de D, mas a consulta de "regular" (sem uso, a 1ª: as outras
    andariam uma posição) não deu: ela vai marcada e listada, sem ir em `confirmados`. A
    confirmação de hoje dela (as colunas que andam) não foi mostrada: recusada e nada anda; D, que a
    janela conferiu, sai."""
    auth_as(cena["admin"])
    f = cena["folhas"]
    conf = await _conferir(client, f["teste D"])
    vistos = {i: d["texto"] for i, d in conf["detalhes"].items()}
    r = await _lote(client, [f["regular"], f["teste D"]], None, vistos)
    assert r["excluidos"] == [str(f["teste D"].id)]
    assert r["recusados"] == [
        {
            "id": str(f["regular"].id),
            "nome": "Celular › regular",
            "motivo": "Confira antes de excluir: abra a janela de novo.",
        }
    ]
    assert await _filhas(db, cena["raizes"]["Celular"]) == [
        "regular",
        "robusto",
        "teste C",
        "teste E",
    ]
    c = await _conta(db, cena["conta"].id)
    assert (c.margin1, c.margin2) == (D("0.31"), D("0.32"))


async def test_produto_inativo_conta_como_hoje(client, db, auth_as, cena):
    """Inativos contam (o uso de hoje conta toda linha da tela Vendas, ativa ou não): a linha
    do produto que foi para Excluídos fica inativa e continua contando."""
    auth_as(cena["admin"])
    f = cena["folhas"]
    db.add(
        PricingProduct(
            user_id=cena["admin"].id,
            sku="tst009",
            name="inativo",
            segment_id=f["teste D"].id,
            is_active=False,
        )
    )
    await db.commit()
    d = (await _conferir(client, f["teste D"]))["detalhes"][str(f["teste D"].id)]
    assert (d["texto"], d["em_uso"]) == ("1 produto", True)
    r = await _janela_e_lote(client, [f["teste D"]])
    assert r["recusados"][0]["motivo"] == "em uso: 1 produto"


async def test_trava_de_hoje_em_uso_sem_outra_ativa(client, db, auth_as, cena):
    """F em uso e o airfryer inativo: hoje a lixeira já barra (sem para onde mandar). A janela
    mostra a frase de hoje e o lote recusa com ela."""
    auth_as(cena["admin"])
    f = cena["folhas"]
    seg = await db.get(Segment, f["airfryer"].id)
    seg.active = False
    await db.commit()
    frase = (
        "“teste F” (Eletro) está em uso: 1 produto da tela Vendas, e não há outra categoria de "
        "venda ativa em Eletro para recebê-los."
    )
    conf = await _conferir(client, f["teste F"])
    assert conf["detalhes"] == {}
    assert conf["recusados"][0]["motivo"] == frase
    r = await _lote(client, [f["teste F"]])
    assert r["recusados"][0]["motivo"] == frase


# ============================================================ contrato da peça


async def test_lote_com_inexistentes_e_validas(client, db, auth_as, cena):
    """Válidas + recusadas: a raiz, um id que não existe e um texto qualquer são recusados; a
    recusa no meio não derruba as outras."""
    auth_as(cena["admin"])
    f = cena["folhas"]
    ids = [
        str(f["teste D"].id),
        str(cena["raizes"]["Celular"].id),
        str(uuid4()),
        "lixo",
        str(f["teste C"].id),
        str(f["frasqueira"].id),
    ]
    conf = await client.post(LOTE, json={"ids": ids, "so_conferir": True})
    vistos = {i: d["texto"] for i, d in conf.json()["detalhes"].items()}
    r = await client.post(LOTE, json={"ids": ids, "confirmados": list(vistos), "vistos": vistos})
    assert r.status_code == 200, r.text
    r = r.json()
    assert sorted(r["excluidos"]) == sorted([str(f["teste D"].id), str(f["frasqueira"].id)])
    motivos = {x["id"]: x["motivo"] for x in r["recusados"]}
    assert motivos[ids[1]] == motivos[ids[2]] == "Categoria de venda não encontrada."
    assert motivos[ids[3]] == "Não encontrado."
    assert motivos[ids[4]] == "em uso: 1 produto"


async def test_limite_de_1000(client, db, auth_as, cena):
    auth_as(cena["admin"])
    f = cena["folhas"]
    ids = [str(f["teste D"].id), *(str(uuid4()) for _ in range(1000))]
    r = await client.post(LOTE, json={"ids": ids})
    assert r.status_code == 200
    r = r.json()
    assert r["excluidos"] == [] and len(r["recusados"]) == 1001
    assert {x["motivo"] for x in r["recusados"]} == {MOTIVO_LIMITE}
    assert "teste D" in await _filhas(db, cena["raizes"]["Celular"])
    conf = await client.post(LOTE, json={"ids": ids, "so_conferir": True})
    assert conf.json()["detalhes"] == {} and len(conf.json()["recusados"]) == 1001


async def test_h_nao_administrador_recusado(client, db, auth_as, make_user, cena):
    auth_as(
        await make_user(
            permissions={"cadastro_produtos": {"view": True, "edit": True, "delete": True}}
        )
    )
    f = cena["folhas"]
    for corpo in (
        {"ids": _ids(f["teste D"]), "so_conferir": True},
        {"ids": _ids(f["teste D"], f["teste C"]), "destino_id": str(f["teste E"].id)},
    ):
        r = await client.post(LOTE, json=corpo)
        assert r.status_code == 403, r.text
        assert r.json()["detail"]["code"] == "admin_only"
    assert await _filhas(db, cena["raizes"]["Celular"]) == CELULAR


# ============================================================ (j) Histórico


async def _historico(db) -> list[tuple[str, str]]:
    linhas = (
        await db.execute(select(HistoricoAlteracao).order_by(HistoricoAlteracao.id))
    ).scalars()
    return sorted({(a.tabela, a.operacao) for a in linhas})


async def test_j_historico_igual_ao_delete_de_hoje(client, db, cena):
    """Com a sessão de verdade (o Histórico só marca a pessoa logada): o DELETE de hoje de E (a
    última, sem uso) e o lote de D (agora a última, sem uso) gravam as mesmas tabelas; o "só
    conferir" não grava nada."""
    admin = cena["admin"]
    token, _, _ = issue_session_token(sub=admin.open_id, role=admin.role.value)
    client.cookies.set(get_settings().cookie_name, token)
    f = cena["folhas"]

    await _conferir(client, f["teste C"], f["teste D"], f["teste E"])
    assert await _historico(db) == []

    r = await client.delete(f"{ROTA}/{f['teste E'].id}")
    assert r.status_code == 204, r.text
    hoje = await _historico(db)
    assert ("segments", "D") in hoje
    await db.execute(HistoricoAlteracao.__table__.delete())
    await db.commit()

    r = await _janela_e_lote(client, [f["teste D"]])  # a última, sem uso, como E
    assert r["excluidos"] == [str(f["teste D"].id)]
    assert await _historico(db) == hoje
    await db.execute(HistoricoAlteracao.__table__.delete())
    await db.commit()

    # Com transferência: as mesmas tabelas do DELETE com destino.
    r = await _janela_e_lote(client, [f["teste C"]], destino=f["robusto"])
    assert r["excluidos"] == [str(f["teste C"].id)]
    com_destino = await _historico(db)
    assert ("segments", "D") in com_destino and ("pricing_products", "U") in com_destino


# ============================================================ a posição de agora, não a do começo


async def test_lote_rele_o_centro_antes_de_cada_item(db, cena):
    """O lote anda um item depois do outro na MESMA sessão, que não expira no commit: a posição
    de cada categoria tem de ser a de AGORA, e não pode depender de a sessão ainda guardar (ou
    não) as categorias lidas antes. Aqui a sessão do lote ainda tem o Celular lido quando outra
    pessoa exclui "regular" (a 1ª; as seguintes sobem uma posição). "teste D" sai da coluna dela
    de agora: a margem e o frete de E andam para o lugar de D, como no DELETE de hoje (com a
    posição velha, a margem de D ficava, a de E sumia e E ficava numa posição a mais)."""
    from app import db as _db
    from app.services import categorias_venda as cv
    from app.services import categorias_venda_lote as cv_lote

    f = cena["folhas"]
    celular = cena["raizes"]["Celular"]
    d = str(f["teste D"].id)
    async with _db.SessionLocal() as lote:
        # As categorias do Celular já lidas e ainda guardadas na sessão do lote.
        ja_lidas = await cv.filhas(lote, celular.id)
        async with _db.SessionLocal() as outra:
            await cv_lote.excluir_uma(outra, f["regular"].id, None)
            await outra.commit()
        r = await cv_lote.excluir_varias(
            lote, cv_lote.LoteVendaIn(ids=[d], confirmados=[d], vistos={d: "sem uso"})
        )
        assert len(ja_lidas) == 5
    assert r["excluidos"] == [d] and r["recusados"] == []
    assert await _filhas(db, celular) == ["robusto", "teste C", "teste E"]
    posicoes = {
        s.name: s.sort_order
        for s in (
            await db.execute(
                select(Segment)
                .where(Segment.parent_id == celular.id)
                .execution_options(populate_existing=True)
            )
        ).scalars()
    }
    assert posicoes == {"robusto": 0, "teste C": 1, "teste E": 2}
    c = await _conta(db, cena["conta"].id)
    assert [(getattr(c, f"margin{n}"), getattr(c, f"shipping{n}")) for n in range(1, 6)] == [
        (D("0.32"), D("12")),
        (D("0.33"), D("13")),
        (D("0.35"), D("15")),
        (None, None),
        (None, None),
    ]
