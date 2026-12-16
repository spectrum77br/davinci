"""M-979 (Prévia 173, Parte A1; Eduardo 16/12/2026: "troque a coluna tipo em contas por centro de
custo"): a lista dos centros de custo da coluna "Centro de custo" de Cadastros › Contas › Contas e o
nome da coluna na janela do grupo.

Cobre:
- GET /api/pricing/store-info-centros devolve [{slug, nome}] dos centros de Cadastros › Centro de
  custo que têm raiz em Segmentos (os marcados em Vendas), na ordem de `centros_custo.listar`
  (Celular, Eletro, Mala e os novos de A a Z); slug = o da raiz, nome = o do centro; o centro sem
  raiz (Insumos) e a raiz que não é centro (o Catálogo antigo) não vêm;
- pede só `lojas_info` ver (a do GET /store-info): quem não tem `cadastro_produtos` (que o GET
  /api/centros-custo pede) recebe a lista; sem `lojas_info`, 403; sem login, 401;
- o centro novo entra na lista assim que marcam Vendas no cadastro (a raiz nasce) e sai quando
  desmarcam; o slug é o mesmo que o POST /store-info/{id}/department grava e o `departments` da
  lista de contas devolve;
- o endereço novo não briga com /store-info nem com as rotas por id;
- acesso_colunas: a coluna `departments` da Contas se chama "Centro de custo"; a chave é a mesma,
  e o grupo que já a desligava continua valendo.
Só dados FALSOS.
"""

from __future__ import annotations

import pytest

from app.models import CentroCusto, Segment, UserRole
from app.services import acesso_colunas

pytestmark = pytest.mark.asyncio

ROTA = "/api/pricing/store-info-centros"
VER_CONTAS = {"lojas_info": {"view": True}}


@pytest.fixture
async def base(db):
    """Celular, Mala e Eletro (fixos, com raiz), o Catálogo antigo (raiz sem centro), Insumos
    (centro sem raiz) e dois centros novos marcados em Vendas (com raiz), fora da ordem A–Z."""
    raizes = {
        slug: Segment(name=nome, slug=slug, sort_order=i)
        for i, (nome, slug) in enumerate(
            (
                ("Celular", "celular"),
                ("Mala", "mala"),
                ("Eletro", "eletro"),
                ("Catálogo", "catalogo"),
                ("Contas Brinquedos", "brinquedos"),
                ("Contas Abacate", "abacate"),
            )
        )
    }
    db.add_all(raizes.values())
    await db.flush()
    db.add_all(
        [
            CentroCusto(nome=n, segment_id=raizes[s].id, fixo=True, tabela_precos=True)
            for n, s in (("Mala", "mala"), ("Celular", "celular"), ("Eletro", "eletro"))
        ]
        + [
            CentroCusto(nome="Insumos", fixo=False, tabela_precos=False),
            CentroCusto(nome="Brinquedos", segment_id=raizes["brinquedos"].id, tabela_precos=True),
            CentroCusto(nome="Abacate", segment_id=raizes["abacate"].id, tabela_precos=True),
        ]
    )
    await db.commit()
    return raizes


ESPERADA = [
    {"slug": "celular", "nome": "Celular"},
    {"slug": "eletro", "nome": "Eletro"},
    {"slug": "mala", "nome": "Mala"},
    {"slug": "abacate", "nome": "Abacate"},
    {"slug": "brinquedos", "nome": "Brinquedos"},
]


async def test_lista_na_ordem_sem_insumos_e_sem_o_catalogo(client, make_user, auth_as, base):
    auth_as(await make_user(role=UserRole.ADMIN))
    r = await client.get(ROTA)
    assert r.status_code == 200, r.text
    assert r.json() == ESPERADA
    nomes = [c["nome"] for c in r.json()]
    assert "Insumos" not in nomes, "centro sem raiz não vira coluna na Vendas"
    assert "Catálogo" not in nomes, "raiz que não é centro de custo não vem"


async def test_quem_ve_contas_sem_cadastro_produtos_recebe_a_lista(
    client, make_user, auth_as, base
):
    auth_as(await make_user(permissions=VER_CONTAS))
    r = await client.get(ROTA)
    assert r.status_code == 200, r.text
    assert r.json() == ESPERADA
    # O motivo da rota nova: o GET /api/centros-custo pede cadastro_produtos.
    assert (await client.get("/api/centros-custo")).status_code == 403
    # O GET /store-info (a mesma permissão) também abre.
    assert (await client.get("/api/pricing/store-info")).status_code == 200


async def test_sem_lojas_info_recusa(client, make_user, auth_as, base):
    auth_as(await make_user(permissions={"cadastro_produtos": {"view": True}}))
    assert (await client.get(ROTA)).status_code == 403
    auth_as(await make_user(permissions={"lojas_info": {"view": False, "edit": True}}))
    assert (await client.get(ROTA)).status_code == 403


async def test_sem_login_recusa(client, base):
    assert (await client.get(ROTA)).status_code == 401


async def test_sem_centros_lista_vazia(client, make_user, auth_as):
    auth_as(await make_user(permissions=VER_CONTAS))
    r = await client.get(ROTA)
    assert r.status_code == 200, r.text
    assert r.json() == []


async def test_centro_novo_entra_ao_marcar_vendas_e_sai_ao_desmarcar(
    client, db, make_user, auth_as, base
):
    """M-153: marcar "Tabela de Preços" (Vendas) no cadastro cria a raiz; aí o centro entra na lista
    com o slug dela. Desmarcar (sem uso) apaga a raiz e ele sai."""
    auth_as(await make_user(role=UserRole.ADMIN))
    novo = await client.post("/api/centros-custo", json={"nome": "Ferramentas"})
    assert novo.status_code in (200, 201), novo.text
    cid = novo.json()["id"]
    assert "Ferramentas" not in [c["nome"] for c in (await client.get(ROTA)).json()]

    r = await client.patch(f"/api/centros-custo/{cid}/tabela-precos", json={"tabela_precos": True})
    assert r.status_code == 200, r.text
    raiz = await db.get(Segment, r.json()["segment_id"])
    lista = (await client.get(ROTA)).json()
    assert lista[-1] == {"slug": raiz.slug, "nome": "Ferramentas"}, "os novos de A a Z, depois"
    assert [c["nome"] for c in lista] == [
        "Celular",
        "Eletro",
        "Mala",
        "Abacate",
        "Brinquedos",
        "Ferramentas",
    ]

    r = await client.patch(f"/api/centros-custo/{cid}/tabela-precos", json={"tabela_precos": False})
    assert r.status_code == 200, r.text
    assert "Ferramentas" not in [c["nome"] for c in (await client.get(ROTA)).json()]


async def test_o_slug_da_lista_e_o_que_a_conta_grava(client, make_user, auth_as, base):
    """O menu da célula manda o slug da lista; a conta passa a ter esse slug em `departments`
    (conta só de cadastro, "site": sem criar conta na Vendas)."""
    auth_as(await make_user(role=UserRole.ADMIN))
    criada = await client.post(
        "/api/pricing/store-info", json={"platform": "site", "account_name": "Loja falsa"}
    )
    assert criada.status_code == 201, criada.text
    sid = criada.json()["id"]
    slugs = [c["slug"] for c in (await client.get(ROTA)).json()]
    for slug in ("brinquedos", "eletro"):
        assert slug in slugs
        r = await client.post(
            f"/api/pricing/store-info/{sid}/department", json={"department": slug}
        )
        assert r.status_code == 200, r.text
    conta = next(c for c in (await client.get("/api/pricing/store-info")).json() if c["id"] == sid)
    assert conta["departments"] == ["brinquedos", "eletro"]
    assert set(conta["departments"]) <= set(slugs)
    # Desmarcar continua igual.
    r = await client.delete(f"/api/pricing/store-info/{sid}/department/brinquedos")
    assert r.status_code in (200, 204), r.text
    conta = next(c for c in (await client.get("/api/pricing/store-info")).json() if c["id"] == sid)
    assert conta["departments"] == ["eletro"]


async def test_endereco_nao_briga_com_as_rotas_por_id(client, make_user, auth_as, base):
    auth_as(await make_user(role=UserRole.ADMIN))
    # A rota por id continua respondendo pelo id (um id que não é UUID não vira a lista).
    r = await client.get("/api/pricing/store-info/store-info-centros/password")
    assert r.status_code == 422, r.text
    assert (await client.get(ROTA)).json() == ESPERADA


async def test_coluna_da_contas_se_chama_centro_de_custo():
    contas = acesso_colunas.POR_CHAVE["contas"]
    coluna = next(c for c in contas.colunas if c.chave == "departments")
    assert coluna.rotulo == "Centro de custo"
    assert coluna.campos == (), "o dado continua na resposta (a tela só esconde)"
    assert not any(c.rotulo == "Tipo" for c in contas.colunas)
    # Como a janela do grupo recebe.
    tela = next(t for t in acesso_colunas.para_a_tela() if t["chave"] == "contas")
    esperada = {"chave": "departments", "rotulo": "Centro de custo", "servidor": False}
    assert esperada in tela["colunas"]
    # O grupo que já desligava a coluna (pela chave) continua valendo.
    gravado = {"contas": {"ocultas": ["departments"], "sem_layout": False}}
    assert acesso_colunas.desconhecidas(gravado) == []
    assert acesso_colunas.limpar(gravado, VER_CONTAS) == gravado
