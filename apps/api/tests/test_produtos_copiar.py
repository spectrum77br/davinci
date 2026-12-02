"""Produtos 2 › Incluir › Copiar produto (M-230, 02/12/2026): a cópia com outra tag de envio.

Prévia que não grava; criação com Idempotency-Key; código novo peça por peça; recusas com o texto
da tela (sem citar o Bling); simples e kit (com e sem peça faltando, e o "simples" com peças);
nunca duas vezes (trava por código, "enviando" antes de mandar, sem resposta procura o código, a
mesma chave devolve o mesmo resultado ou continua); custos das peças regravados; avisos. O Bling é
sempre falso aqui."""

from __future__ import annotations

import asyncio
import copy
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as _db
from app.models import (
    BlingKitComponent,
    PricingProduct,
    Product,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    Segment,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.models.produto_copia import ProdutoCopia
from app.services import produto_copiar as svc

pytestmark = pytest.mark.asyncio

URL = "/api/produtos-copiar"
PREVIA = f"{URL}/previa"
# .sa fica FORA do cadastro de propósito (a001.sa = produto sem tag do cadastro).
TAGS = (".cd", ".ci", ".pi", ".ra", ".sp", ".us")
CHAVE = "chave-da-tela-0001"
POST_URL = "https://api.bling.com.br/Api/v3/produtos"


class FakeBling:
    """O "Bling" de mentira. `produtos` = número → cadastro (como o GET /produtos/{id} devolve).
    Criar um kit zera o custo das peças (o que o Bling faz)."""

    def __init__(self) -> None:
        self.produtos: dict[int, dict] = {}
        self.proximo = 990001
        self.chamadas: list[tuple] = []
        self.posts: list[dict] = []
        self.consulta_falha: set[str] = set()
        # código cuja consulta passa a falhar depois de ele ser mandado (sem resposta e sem volta)
        self.consulta_falha_depois: set[str] = set()
        # quantas vezes o "só o fornecedor" responde 500 antes de dar certo
        self.fornecedor_falha = 0
        self.get_falha: set[int] = set()
        # código → fila de "recusa" | "duvida_criou" | "duvida_nao_criou"
        self.post_falha: dict[str, list[str]] = {}
        # número → quantas vezes o custo falha antes de dar certo
        self.custo_falha: dict[int, int] = {}
        self.estruturas: list[tuple[int, dict]] = []
        # M-244 (prévia sem tag): a consulta de vários códigos numa só falha / demora (s).
        self.varios_falha = False
        self.atraso = 0.0

    def add(
        self,
        pid: int,
        codigo: str,
        *,
        nome: str | None = None,
        situacao: str = "A",
        formato: str = "S",
        tipo: str = "P",
        preco: float = 99.9,
        categoria: int = 555,
        fornecedor: int | None = 77,
        custo: float | None = 20.0,
        ncm: str = "85183000",
        componentes: list[tuple[int, float]] | None = None,
    ) -> None:
        raw: dict = {
            "id": pid,
            "codigo": codigo,
            "nome": nome or f"Produto {codigo.split('.')[0]}",
            "situacao": situacao,
            "formato": formato,
            "tipo": tipo,
            "preco": preco,
            "categoria": {"id": categoria},
            "tributacao": {"ncm": ncm},
            "gtin": "7908000000001",
            "pesoBruto": 0.5,
            "descricaoCurta": "não copiar",
        }
        if fornecedor:
            raw["fornecedor"] = {"contato": {"id": fornecedor}, "precoCusto": custo}
        if componentes:
            raw["estrutura"] = {
                "tipoEstoque": "V",
                "lancamentoEstoque": "M",
                "componentes": [{"produto": {"id": c}, "quantidade": q} for c, q in componentes],
            }
        self.produtos[pid] = raw

    def custo(self, pid: int) -> float | None:
        return ((self.produtos[pid].get("fornecedor") or {}).get("precoCusto")) or None

    def com_codigo(self, codigo: str) -> list[int]:
        return [p for p, r in self.produtos.items() if r["codigo"].lower() == codigo.lower()]

    async def get_product(self, pid):
        self.chamadas.append(("GET", pid))
        if pid in self.get_falha:
            raise httpx.ReadTimeout("bling fora")
        if pid not in self.produtos:
            raise httpx.HTTPStatusError(
                "404",
                request=httpx.Request("GET", POST_URL),
                response=httpx.Response(404, request=httpx.Request("GET", POST_URL)),
            )
        return copy.deepcopy(self.produtos[pid])

    async def produtos_com_codigo(self, codigo):
        self.chamadas.append(("consulta", codigo))
        if codigo.lower() in self.consulta_falha:
            raise RuntimeError("bling fora")
        return [
            {"id": pid, "codigo": r["codigo"], "situacao": r["situacao"]}
            for pid, r in self.produtos.items()
            if r["codigo"].lower() == codigo.lower()
        ]

    async def produtos_com_codigos(self, codigos):
        self.chamadas.append(("varios", sorted(c.lower() for c in codigos)))
        if self.atraso:
            await asyncio.sleep(self.atraso)
        if self.varios_falha:
            raise RuntimeError("bling_filtro_codigos_ignorado")
        out: dict[str, list[dict]] = {c.lower(): [] for c in codigos}
        for c in codigos:
            if c.lower() in self.consulta_falha:
                raise RuntimeError("bling fora")
            out[c.lower()] = [
                {"id": pid, "codigo": r["codigo"], "situacao": r["situacao"]}
                for pid, r in self.produtos.items()
                if r["codigo"].lower() == c.lower()
            ]
        return out

    def _criar(self, body: dict) -> int:
        pid = self.proximo
        self.proximo += 1
        raw = {"id": pid, **copy.deepcopy(body)}
        self.produtos[pid] = raw
        for c in (body.get("estrutura") or {}).get("componentes") or []:
            peca = self.produtos.get(int(c["produto"]["id"]))
            if peca and peca.get("fornecedor"):
                peca["fornecedor"]["precoCusto"] = 0  # o Bling zera o custo da peça do kit
        return pid

    async def _request(self, method, path, *, params=None, json=None, repetir_503=True):
        self.chamadas.append((method, path))
        if (method, path) == ("POST", "/produtos/fornecedores"):
            # Só o fornecedor (a origem sem custo): o custo fica como está.
            assert set(json) == {"idProduto", "idContato"}, json
            self.chamadas.append(("fornecedor", json["idProduto"], json["idContato"]))
            req = httpx.Request("POST", POST_URL + "/fornecedores")
            if self.fornecedor_falha > 0:
                self.fornecedor_falha -= 1
                return httpx.Response(500, request=req, json={})
            raw = self.produtos[json["idProduto"]]
            raw["fornecedor"] = {"contato": {"id": json["idContato"]}, "precoCusto": None}
            return httpx.Response(201, request=req, json={"data": {"id": 1}})
        assert (method, path) == ("POST", "/produtos"), f"chamada inesperada: {method} {path}"
        assert repetir_503 is False, "criar nunca repete 503 às cegas"
        self.posts.append(copy.deepcopy(json))
        if json["codigo"].lower() in self.consulta_falha_depois:
            self.consulta_falha.add(json["codigo"].lower())
        req = httpx.Request("POST", POST_URL)
        fila = self.post_falha.get(json["codigo"].lower())
        if fila:
            modo = fila.pop(0)
            if modo == "recusa":
                return httpx.Response(
                    400, request=req, json={"error": {"description": "Campo inválido"}}
                )
            if modo == "duvida_criou":
                self._criar(json)
                raise httpx.ReadTimeout("sem resposta")
            raise httpx.ReadTimeout("sem resposta")
        pid = self._criar(json)
        return httpx.Response(201, request=req, json={"data": {"id": pid}})

    async def link_supplier_to_product(self, *, product_id, supplier_id, cost_price):
        self.chamadas.append(("custo", product_id, supplier_id, cost_price))
        if self.custo_falha.get(product_id, 0) > 0:
            self.custo_falha[product_id] -= 1
            raise httpx.ReadTimeout("custo")
        raw = self.produtos[product_id]
        raw["fornecedor"] = {"contato": {"id": supplier_id}, "precoCusto": cost_price}
        return {}

    async def update_product_estrutura(self, *, product_id, estrutura):
        self.chamadas.append(("estrutura", product_id))
        self.estruturas.append((product_id, copy.deepcopy(estrutura)))
        self.produtos[product_id]["estrutura"] = copy.deepcopy(estrutura)
        return {}

    def criados(self) -> list[str]:
        return [b["codigo"] for b in self.posts]


@pytest.fixture(autouse=True)
async def _limpa(db: AsyncSession):
    """produto_copias e bling_kit_components não estão no _wipe do conftest."""

    async def limpar():
        await db.execute(delete(ProdutoCopia))
        await db.execute(delete(BlingKitComponent))
        await db.commit()

    await limpar()
    yield
    await limpar()


# DaVinci: sku → (número, situação, formato)
DAVINCI = {
    "a001.cd": (880001, "A", "S"),
    "a001.ci": (880002, "A", "S"),
    "a001.pi": (880003, "A", "S"),
    "a001.ra": (880004, "I", "S"),  # já existe (inativo)
    "a001.sp": (880005, "A", "S"),
    "a001.sa": (880006, "A", "S"),  # tag fora do cadastro
    "dg002.pi": (880010, "A", "S"),
    "dg002.pi+a001.pi": (880011, "A", "E"),
    "dg003.pi": (880012, "A", "S"),
    "dg003.ra": (880013, "A", "S"),
    "dg003.pi+a001.pi": (880014, "A", "S"),  # "simples" com peças no Bling
    "b001.24": (880020, "A", "S"),  # mala (sem tag)
    "a005.cd": (880030, "I", "S"),
    "a006.cd": (None, "A", "S"),
    "x9.cd": (880040, "A", "S"),  # serviço no Bling
}


@pytest.fixture
async def dono(db: AsyncSession, make_user):
    return await make_user()


@pytest.fixture
async def cenario(db: AsyncSession, dono):
    tipo = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tipo)
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tipo.id, nome=t) for t in TAGS)
    db.add_all(
        Product(
            user_id=dono.id,
            sku=sku,
            name=f"Produto {sku}",
            situacao=sit,
            formato=fmt,
            bling_product_id=bid,
            bling_cost_price=Decimal("10"),
        )
        for sku, (bid, sit, fmt) in DAVINCI.items()
    )
    # Tabela de Preços: a família dg002/dg003 (celular) e a mala b001.24 (código inteiro).
    celular, mala = Segment(name="Celular", slug="celular"), Segment(name="Mala", slug="mala")
    db.add_all([celular, mala])
    await db.flush()
    db.add_all(
        [
            PricingProduct(
                user_id=dono.id, name="Celular DG", sku="dg002,dg003", segment_id=celular.id
            ),
            PricingProduct(
                user_id=dono.id, name="Mala B001 24", sku="b001.24,b002.24", segment_id=mala.id
            ),
        ]
    )
    await db.commit()


@pytest.fixture
def bling(monkeypatch, dono):
    fake = FakeBling()
    fake.add(880001, "a001.cd", nome="Uranyx Fone com fio UFF001", custo=20.0)
    fake.add(880002, "a001.ci", nome="Uranyx Fone com fio UFF001")
    fake.add(880003, "a001.pi", nome="Uranyx Fone com fio UFF001", custo=21.5)
    fake.add(880004, "a001.ra", situacao="I")
    fake.add(880005, "a001.sp")
    fake.add(880006, "a001.sa")
    fake.add(880010, "dg002.pi", nome="Celular DG002", custo=300.0)
    fake.add(
        880011,
        "dg002.pi+a001.pi",
        nome="Kit DG002 com fone",
        formato="E",
        custo=320.0,
        componentes=[(880010, 1), (880003, 1)],
    )
    fake.add(880012, "dg003.pi", nome="Celular DG003", custo=400.0)
    fake.add(880013, "dg003.ra", nome="Celular DG003", custo=410.0)
    fake.add(
        880014,
        "dg003.pi+a001.pi",
        nome="Kit DG003",
        formato="S",
        custo=420.0,
        componentes=[(880012, 1), (880003, 2)],
    )
    fake.add(880020, "b001.24", nome="Mala Lisa 24", custo=150.0)
    fake.add(880030, "a005.cd", situacao="I")
    fake.add(880040, "x9.cd", tipo="S")

    dono_id = dono.id  # lido agora: o teste expira a sessão (expire_all)

    async def _conexao(_session):
        return svc.Conexao(client=fake, user_id=dono_id, integration_id=None)

    monkeypatch.setattr(svc, "obter_conexao", _conexao)
    return fake


@pytest.fixture
async def admin(db: AsyncSession, make_user, auth_as: Callable):
    u = await make_user(role=UserRole.ADMIN)
    u.name = "heisenberg"
    await db.commit()
    db.expunge(u)  # fora da sessão do teste: o expire_all dos testes não o apaga
    auth_as(u)
    return u


async def _copiar(client: AsyncClient, sku: str, tag: str, chave: str = CHAVE):
    return await client.post(URL, json={"sku": sku, "tag": tag}, headers={"Idempotency-Key": chave})


async def _copia(db: AsyncSession, chave: str = CHAVE) -> ProdutoCopia | None:
    db.expire_all()
    return (
        await db.execute(select(ProdutoCopia).where(ProdutoCopia.idem_key == chave))
    ).scalar_one_or_none()


async def _produto(db: AsyncSession, sku: str) -> Product | None:
    db.expire_all()
    return (
        await db.execute(select(Product).where(func.lower(Product.sku) == sku.lower()))
    ).scalar_one_or_none()


async def _produto_ativo(db: AsyncSession, sku: str) -> Product:
    db.expire_all()
    return (
        await db.execute(
            select(Product).where(func.lower(Product.sku) == sku.lower(), Product.situacao == "A")
        )
    ).scalar_one()


def _msg(r) -> str:
    return r.json()["detail"]["message"]


# ── Prévia ────────────────────────────────────────────────────────────────


async def test_previa_sem_tag_lista_as_tags_e_nao_grava(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    r = await client.post(PREVIA, json={"sku": "A001.CD"})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["sku"] == "a001.cd" and corpo["prazo_min"] == 15
    assert corpo["tags"] == [
        {"tag": ".cd", "codigo": "a001.cd", "situacao": "tag de hoje"},
        {"tag": ".ci", "codigo": "a001.ci", "situacao": "já existe"},
        {"tag": ".pi", "codigo": "a001.pi", "situacao": "já existe"},
        {"tag": ".ra", "codigo": "a001.ra", "situacao": "já existe"},  # inativo conta
        {"tag": ".sp", "codigo": "a001.sp", "situacao": "já existe"},
        {"tag": ".us", "codigo": "a001.us", "situacao": "livre"},
    ]
    assert "codigo" not in corpo and "pecas" not in corpo
    # M-244 item 5: sem tag, só a linha inativa (a001.ra) é conferida no cadastro, numa consulta.
    assert bling.chamadas == [("varios", ["a001.ra"])]


async def test_previa_com_tag_confere_e_nao_grava(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    antes = (await db.execute(select(func.count()).select_from(Product))).scalar_one()
    r = await client.post(PREVIA, json={"sku": "a001.cd", "tag": "us"})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert (corpo["tag"], corpo["codigo"], corpo["kit"]) == (".us", "a001.us", False)
    assert "pecas" not in corpo and corpo["avisos"] == []  # pecas só no kit
    # Kit: a composição com a nova tag.
    r = await client.post(PREVIA, json={"sku": "dg002.pi+a001.pi", "tag": ".cd"})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["codigo"] == "dg002.cd+a001.cd" and corpo["kit"] is True
    assert corpo["pecas"] == [
        {"hoje": "dg002.pi", "nova": "dg002.cd", "quantidade": 1, "existe": False},
        {"hoje": "a001.pi", "nova": "a001.cd", "quantidade": 1, "existe": True},
    ]
    assert bling.posts == []
    assert not any(c[0] in ("custo", "estrutura") for c in bling.chamadas)
    assert await _copia(db) is None
    depois = (await db.execute(select(func.count()).select_from(Product))).scalar_one()
    assert depois == antes


async def test_nao_administrador_recebe_403(
    client: AsyncClient, db: AsyncSession, cenario, bling, make_user, auth_as
):
    auth_as(await make_user())
    assert (await client.post(PREVIA, json={"sku": "a001.cd"})).status_code == 403
    assert (await _copiar(client, "a001.cd", ".us")).status_code == 403
    assert bling.chamadas == []


# ── Simples ───────────────────────────────────────────────────────────────


async def test_simples_cria_com_os_dados_da_origem(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    r = await _copiar(client, "a001.cd", ".us")
    assert r.status_code == 200, r.text
    assert r.json() == {"codigo": "a001.us", "pecas_criadas": [], "avisos": [], "prazo_min": 15}
    assert len(bling.posts) == 1
    body = bling.posts[0]
    assert body == {
        "nome": "Uranyx Fone com fio UFF001",
        "codigo": "a001.us",
        "tipo": "P",
        "situacao": "A",
        "formato": "S",
        "preco": 99.9,
        "categoria": {"id": 555},
        "tributacao": {"ncm": "85183000"},
    }  # sem GTIN, peso, descrição, estoque
    novo = bling.com_codigo("a001.us")[0]
    assert bling.custo(novo) == 20.0  # o custo da origem, com o fornecedor dela
    assert ("custo", novo, 77, 20.0) in bling.chamadas
    p = await _produto(db, "a001.us")
    assert p is not None and p.bling_product_id == novo
    assert (p.situacao, p.formato, p.name) == ("A", "S", "Uranyx Fone com fio UFF001")
    assert p.bling_cost_price == Decimal("20") and p.category == "555"
    c = await _copia(db)
    assert c.estado == "pronta" and c.concluido_em is not None
    assert c.criado_por_nome == "heisenberg" and c.origem_bling_id == 880001
    assert [p["estado"] for p in c.codigos] == ["ok"]


# ── Kit ───────────────────────────────────────────────────────────────────


async def test_kit_com_peca_faltando_cria_a_peca_e_depois_o_kit(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    custo_a001_cd = bling.custo(880001)
    r = await _copiar(client, "dg002.pi+a001.pi", ".cd")
    assert r.status_code == 200, r.text
    assert r.json() == {
        "codigo": "dg002.cd+a001.cd",
        "pecas_criadas": ["dg002.cd"],
        "avisos": [],
        "prazo_min": 15,
    }
    assert bling.criados() == ["dg002.cd", "dg002.cd+a001.cd"]
    peca = bling.com_codigo("dg002.cd")[0]
    kit = bling.com_codigo("dg002.cd+a001.cd")[0]
    assert bling.posts[0]["nome"] == "Celular DG002" and bling.posts[0]["formato"] == "S"
    est = bling.posts[1]["estrutura"]
    assert bling.posts[1]["formato"] == "E" and bling.posts[1]["nome"] == "Kit DG002 com fone"
    assert est["componentes"] == [
        {"produto": {"id": peca}, "quantidade": 1.0},
        {"produto": {"id": 880001}, "quantidade": 1.0},
    ]
    assert (est["tipoEstoque"], est["lancamentoEstoque"]) == ("V", "M")
    # O custo das peças é regravado depois do kit (o Bling zera): igual ao de antes.
    assert bling.custo(880001) == custo_a001_cd
    assert bling.custo(peca) == 300.0
    assert bling.custo(kit) == 320.0
    # DaVinci: a peça e o kit com o número; a composição do kit novo para o ERP.
    assert (await _produto(db, "dg002.cd")).bling_product_id == peca
    pk = await _produto(db, "dg002.cd+a001.cd")
    assert pk.bling_product_id == kit and pk.formato == "E"
    comps = (
        await db.execute(
            select(BlingKitComponent.component_bling_product_id, BlingKitComponent.quantidade)
            .where(BlingKitComponent.kit_bling_product_id == kit)
            .order_by(BlingKitComponent.component_bling_product_id)
        )
    ).all()
    assert sorted(comps) == sorted([(peca, Decimal("1")), (880001, Decimal("1"))])


async def test_kit_sem_peca_faltando_cria_so_o_kit(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    bling.add(880050, "dg002.cd", nome="Celular DG002", custo=305.0)
    db.add(
        Product(
            user_id=(await _produto(db, "a001.cd")).user_id,
            sku="dg002.cd",
            name="Celular DG002",
            situacao="A",
            formato="S",
            bling_product_id=880050,
        )
    )
    await db.commit()
    r = await client.post(PREVIA, json={"sku": "dg002.pi+a001.pi", "tag": ".cd"})
    assert [p["existe"] for p in r.json()["pecas"]] == [True, True]
    r = await _copiar(client, "dg002.pi+a001.pi", ".cd")
    assert r.status_code == 200, r.text
    assert r.json()["pecas_criadas"] == []
    assert bling.criados() == ["dg002.cd+a001.cd"]
    assert bling.custo(880050) == 305.0 and bling.custo(880001) == 20.0


async def test_simples_com_pecas_e_copiado_como_kit(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    """dg003.pi+a001.pi está simples no DaVinci, mas tem composição: peça por peça."""
    # a001.ra existe só inativo: a peça nova não serve.
    r = await _copiar(client, "dg003.pi+a001.pi", ".ra")
    assert (r.status_code, _msg(r)) == (422, "a001.ra está inativo.")
    r = await client.post(PREVIA, json={"sku": "dg003.pi+a001.pi", "tag": ".cd"})
    assert r.status_code == 200, r.text
    assert r.json()["pecas"] == [
        {"hoje": "dg003.pi", "nova": "dg003.cd", "quantidade": 1, "existe": False},
        {"hoje": "a001.pi", "nova": "a001.cd", "quantidade": 2, "existe": True},
    ]
    r = await _copiar(client, "dg003.pi+a001.pi", ".cd", chave="chave-simples-pecas")
    assert r.status_code == 200, r.text
    assert r.json()["codigo"] == "dg003.cd+a001.cd"
    assert bling.posts[-1]["formato"] == "E"
    assert bling.posts[-1]["estrutura"]["componentes"][1]["quantidade"] == 2.0


# ── Recusas ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("sku", "tag", "status", "msg"),
    [
        ("a001.cd", ".ci", 409, "Já existe a001.ci."),
        ("a001.cd", ".ra", 409, "Já existe a001.ra (inativo)."),
        ("a001.cd", ".cd", 422, "O produto já está na tag .cd. Escolha outra."),
        ("a001.cd", ".xx", 422, "A tag .xx não está no cadastro."),
        ("a001.sa", ".us", 422, "A tag de a001.sa não está no cadastro."),
        ("a005.cd", ".us", 422, "a005.cd está inativo."),
        ("a006.cd", ".us", 422, "a006.cd não tem número."),
        ("x9.cd", ".us", 422, "x9.cd é serviço."),
        ("zz.cd", ".us", 422, "Não existe zz.cd."),
    ],
)
async def test_recusas_com_o_texto_da_tela(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin, sku, tag, status, msg
):
    for r in (
        await client.post(PREVIA, json={"sku": sku, "tag": tag}),
        await _copiar(client, sku, tag),
    ):
        assert r.status_code == status, r.text
        assert _msg(r) == msg
        assert "bling" not in _msg(r).lower()
    assert bling.posts == []
    assert await _copia(db) is None


async def test_codigo_ja_usado_gemeo(client: AsyncClient, db: AsyncSession, cenario, bling, admin):
    # Gêmeo (só maiúscula/espaço): conta, com a grafia de lá. (Só excluído: M-244, cria — ver
    # test_produtos_copiar_excluido.py.)
    bling.add(880061, "A001.US", situacao="A")
    r = await _copiar(client, "a001.cd", ".us", chave="chave-gemeo-0001")
    assert (r.status_code, _msg(r)) == (409, "Já existe A001.US.")
    assert bling.posts == []


async def test_pecas_recusadas(client: AsyncClient, db: AsyncSession, cenario, bling, admin):
    # Peça que é kit.
    bling.add(880070, "dg004.pi", formato="E", componentes=[(880003, 1)])
    bling.add(880071, "dg004.pi+a001.pi", formato="E", componentes=[(880070, 1), (880003, 1)])
    # Peça repetida.
    bling.add(880072, "dg005.pi+a001.pi", formato="E", componentes=[(880003, 1), (880003, 1)])
    # Código com "+" que não bate com a composição.
    bling.add(880073, "dg006.pi+a002.pi", formato="E", componentes=[(880010, 1), (880003, 1)])
    # Nova peça só inativa / sem número (só excluída: M-244, "será criada").
    bling.add(880074, "dg007.pi")
    bling.add(880075, "dg007.pi+a001.pi", formato="E", componentes=[(880074, 1), (880003, 1)])
    bling.add(880076, "dg007.us", situacao="I")
    bling.add(880077, "dg008.pi")
    bling.add(880078, "dg008.pi+a001.pi", formato="E", componentes=[(880077, 1), (880003, 1)])
    # Combo com "+" que no cadastro é simples, sem composição (o ERP trata como kit).
    bling.add(880079, "dg010.pi+a001.pi", formato="S")
    dono = (await _produto(db, "a001.cd")).user_id
    for sku, bid in (
        ("dg004.pi+a001.pi", 880071),
        ("dg005.pi+a001.pi", 880072),
        ("dg006.pi+a002.pi", 880073),
        ("dg007.pi+a001.pi", 880075),
        ("dg008.pi+a001.pi", 880078),
        ("dg010.pi+a001.pi", 880079),
    ):
        db.add(
            Product(
                user_id=dono, sku=sku, name=sku, situacao="A", formato="E", bling_product_id=bid
            )
        )
    db.add(Product(user_id=dono, sku="dg008.us", name="x", situacao="A", bling_product_id=None))
    await db.commit()
    casos = {
        "dg004.pi+a001.pi": "A peça dg004.pi é kit.",
        "dg005.pi+a001.pi": "A peça a001.pi está repetida.",
        "dg006.pi+a002.pi": "O código dg006.pi+a002.pi não bate com a composição.",
        "dg007.pi+a001.pi": "dg007.us está inativo.",
        "dg008.pi+a001.pi": "dg008.us não tem número.",
        "dg010.pi+a001.pi": "O código dg010.pi+a001.pi não bate com a composição.",
    }
    for sku, msg in casos.items():
        r = await client.post(PREVIA, json={"sku": sku, "tag": ".us"})
        assert r.status_code == 422, (sku, r.text)
        assert _msg(r) == msg, sku
    assert bling.posts == []


async def test_codigo_que_repete_um_excluido_le_a_origem_pelo_numero_e_a_peca_ativa(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    """a001.cd também existe excluído (outro número), no DaVinci e no cadastro: a origem é lida
    pelo número do ativo e, como peça nova do kit, vale a ativa."""
    bling.add(880099, "a001.cd", nome="Fone excluído", situacao="E", custo=1.0)
    db.add(
        Product(
            user_id=(await _produto_ativo(db, "a001.cd")).user_id,
            sku="a001.cd",
            name="Fone excluído",
            situacao="E",
            bling_product_id=880099,
        )
    )
    await db.commit()
    r = await _copiar(client, "a001.cd", ".us")
    assert r.status_code == 200, r.text
    assert bling.posts[-1]["nome"] == "Uranyx Fone com fio UFF001"
    assert ("GET", 880099) not in bling.chamadas
    r = await _copiar(client, "dg002.pi+a001.pi", ".cd", chave="chave-gemeo-excl")
    assert r.status_code == 200, r.text
    assert r.json()["pecas_criadas"] == ["dg002.cd"]
    comps = bling.posts[-1]["estrutura"]["componentes"]
    assert comps[1] == {"produto": {"id": 880001}, "quantidade": 1.0}
    assert bling.custo(880001) == 20.0 and bling.custo(880099) == 1.0


async def test_consulta_com_erro_nunca_vira_nao_existe(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    bling.consulta_falha.add("a001.us")
    for r in (
        await client.post(PREVIA, json={"sku": "a001.cd", "tag": ".us"}),
        await _copiar(client, "a001.cd", ".us"),
    ):
        assert (r.status_code, _msg(r)) == (409, "Não consegui conferir agora. Tente de novo.")
    bling.consulta_falha.clear()
    bling.get_falha.add(880001)  # a origem lida pelo número
    r = await _copiar(client, "a001.cd", ".us", chave="chave-get-falha-1")
    assert (r.status_code, _msg(r)) == (409, "Não consegui conferir agora. Tente de novo.")
    assert bling.posts == []


async def test_idempotency_key_obrigatoria(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    r = await client.post(URL, json={"sku": "a001.cd", "tag": ".us"})
    assert r.status_code == 422 and _msg(r) == "Chave da tela ausente."
    assert bling.posts == []


# ── Nunca duas vezes ──────────────────────────────────────────────────────


async def test_mesma_chave_devolve_o_mesmo_resultado(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    r1 = await _copiar(client, "dg002.pi+a001.pi", ".cd")
    assert r1.status_code == 200, r1.text
    n = len(bling.chamadas)
    r2 = await _copiar(client, "dg002.pi+a001.pi", ".cd")
    assert r2.status_code == 200 and r2.json() == r1.json()
    assert len(bling.chamadas) == n  # nada no Bling
    # A mesma chave com outro produto ou tag: recusa.
    r3 = await _copiar(client, "dg002.pi+a001.pi", ".us")
    assert (r3.status_code, _msg(r3)) == (
        409,
        "Esta janela já fez outra cópia. Feche e abra de novo.",
    )
    assert r3.json()["detail"]["code"] == "idempotency_conflito"


async def test_rodando_responde_ainda_sendo_feita(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    # Outra cópia (outra chave) segura a trava do código a001.us (numa conexão só dela).
    db.add(
        ProdutoCopia(
            idem_key="chave-rodando-01",
            origem_sku="a001.cd",
            tag=".us",
            codigo="a001.us",
            estado="rodando",
        )
    )
    await db.commit()
    trava = await _db.engine.connect()
    await trava.execute(text("SELECT pg_advisory_lock(hashtext('produto_copia:a001.us'))"))
    try:
        r = await _copiar(client, "a001.cd", ".us")
        assert (r.status_code, _msg(r)) == (409, "A cópia ainda está sendo feita. Tente de novo.")
        assert r.json()["detail"]["code"] == "em_andamento"
        # A mesma chave enquanto roda.
        r = await _copiar(client, "a001.cd", ".us", chave="chave-rodando-01")
        assert (r.status_code, _msg(r)) == (409, "A cópia ainda está sendo feita. Tente de novo.")
    finally:
        await trava.close()
    assert bling.posts == []


async def test_processo_caiu_no_meio_a_mesma_chave_continua(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin, monkeypatch
):
    """O processo cai depois de criar a peça (a cópia fica "rodando", a trava solta): a mesma
    chave continua sem criar a peça de novo."""
    original = svc._Execucao.gravar_custo
    caiu = {"vez": 0}

    async def cai_uma_vez(self, *a, **kw):
        if caiu["vez"] == 0:
            caiu["vez"] += 1
            raise RuntimeError("o processo caiu")
        return await original(self, *a, **kw)

    monkeypatch.setattr(svc._Execucao, "gravar_custo", cai_uma_vez)
    with pytest.raises(RuntimeError):
        await _copiar(client, "dg002.pi+a001.pi", ".cd")
    c = await _copia(db)
    assert c.estado == "rodando" and c.codigos[0]["estado"] == "ok"
    r = await _copiar(client, "dg002.pi+a001.pi", ".cd")
    assert r.status_code == 200, r.text
    assert bling.criados() == ["dg002.cd", "dg002.cd+a001.cd"]
    assert r.json()["pecas_criadas"] == ["dg002.cd"]
    assert bling.custo(bling.com_codigo("dg002.cd")[0]) == 300.0


async def test_sem_resposta_mas_criou_usa_o_que_surgiu(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    bling.post_falha["a001.us"] = ["duvida_criou"]
    r = await _copiar(client, "a001.cd", ".us")
    assert r.status_code == 200, r.text
    assert len(bling.posts) == 1 and len(bling.com_codigo("a001.us")) == 1
    assert (await _produto(db, "a001.us")).bling_product_id == bling.com_codigo("a001.us")[0]


async def test_sem_resposta_e_nao_criou_espera_e_nao_manda_duas_vezes(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    bling.post_falha["a001.us"] = ["duvida_nao_criou"]
    r = await _copiar(client, "a001.cd", ".us")
    assert (r.status_code, _msg(r)) == (409, "A cópia ainda está sendo feita. Tente de novo.")
    c = await _copia(db)
    assert c.estado == "parada" and c.codigos[0]["estado"] == "enviando"
    # Logo depois, a mesma chave: ainda pode aparecer → não manda de novo.
    r = await _copiar(client, "a001.cd", ".us")
    assert r.status_code == 409 and len(bling.posts) == 1
    # Outra chave também não manda (a dúvida é do código).
    r = await _copiar(client, "a001.cd", ".us", chave="chave-outra-0001")
    assert (r.status_code, _msg(r)) == (409, "A cópia ainda está sendo feita. Tente de novo.")
    assert len(bling.posts) == 1
    # Passou o tempo e não apareceu: a mesma chave manda de novo, uma vez.
    c = await _copia(db)
    passos = [dict(p) for p in c.codigos]
    passos[0]["enviado_em"] = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
    c.codigos = passos
    await db.commit()
    r = await _copiar(client, "a001.cd", ".us")
    assert r.status_code == 200, r.text
    assert len(bling.posts) == 2 and len(bling.com_codigo("a001.us")) == 1


async def test_falha_no_meio_para_e_a_mesma_chave_continua(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    bling.post_falha["dg002.cd+a001.cd"] = ["recusa"]
    r = await _copiar(client, "dg002.pi+a001.pi", ".cd")
    assert r.status_code == 409, r.text
    assert _msg(r) == (
        "O kit não foi criado. Criado: dg002.cd. Falta: dg002.cd+a001.cd. Confira no catálogo."
    )
    # Não apaga: a peça fica, no Bling e no DaVinci.
    assert len(bling.com_codigo("dg002.cd")) == 1
    assert await _produto(db, "dg002.cd") is not None
    c = await _copia(db)
    assert c.estado == "parada" and c.falhas and c.mensagem == _msg(r)
    # A mesma chave continua: só o kit.
    r = await _copiar(client, "dg002.pi+a001.pi", ".cd")
    assert r.status_code == 200, r.text
    assert r.json()["pecas_criadas"] == ["dg002.cd"]
    assert bling.criados() == ["dg002.cd", "dg002.cd+a001.cd", "dg002.cd+a001.cd"]
    assert len(bling.com_codigo("dg002.cd")) == 1 and len(bling.com_codigo("dg002.cd+a001.cd")) == 1
    # Outra chave (a tela fechou e abriu): a peça já existe, então só o kit — que já existe agora.
    r = await _copiar(client, "dg002.pi+a001.pi", ".cd", chave="chave-depois-001")
    assert (r.status_code, _msg(r)) == (409, "Já existe dg002.cd+a001.cd.")


async def test_falha_antes_de_criar_qualquer_coisa(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    bling.post_falha["a001.us"] = ["recusa"]
    r = await _copiar(client, "a001.cd", ".us")
    assert (r.status_code, _msg(r)) == (409, "A cópia não foi criada. Tente de novo.")
    bling.post_falha["dg002.cd"] = ["recusa"]
    r = await _copiar(client, "dg002.pi+a001.pi", ".cd", chave="chave-kit-falha1")
    assert (
        _msg(r) == "O kit não foi criado. Falta: dg002.cd, dg002.cd+a001.cd. Confira no catálogo."
    )


async def test_custo_que_falha_tenta_de_novo_e_depois_so_avisa(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    bling.custo_falha[880001] = 1  # a001.cd: falha uma vez e dá certo na segunda
    r = await _copiar(client, "dg002.pi+a001.pi", ".cd")
    assert r.status_code == 200 and r.json()["avisos"] == []
    assert bling.custo(880001) == 20.0
    # Falha sempre: a cópia fica pronta e avisa.
    bling.produtos[880001]["fornecedor"]["precoCusto"] = 20.0
    bling.custo_falha[880001] = 9
    bling.add(880080, "dg009.pi", nome="Celular DG009")
    bling.add(880081, "dg009.pi+a001.cd", formato="E", componentes=[(880080, 1), (880001, 1)])
    db.add(
        Product(
            user_id=(await _produto(db, "a001.cd")).user_id,
            sku="dg009.pi+a001.cd",
            name="Kit",
            situacao="A",
            formato="E",
            bling_product_id=880081,
        )
    )
    await db.commit()
    r = await _copiar(client, "dg009.pi+a001.cd", ".cd", chave="chave-custo-0002")
    assert r.status_code == 200, r.text
    assert r.json()["avisos"] == ["O custo de a001.cd não foi gravado. Confira no catálogo."]
    c = await _copia(db, "chave-custo-0002")
    assert c.estado == "pronta" and any(f["oque"] == "custo" for f in c.falhas)


# ── Avisos ────────────────────────────────────────────────────────────────


async def test_mala_sem_linha_e_peca_com_outro_nome(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    r = await client.post(PREVIA, json={"sku": "b001.24", "tag": ".cd"})
    assert r.status_code == 200, r.text
    assert r.json()["codigo"] == "b001.24.cd"
    assert r.json()["avisos"] == ["b001.24.cd sem linha na Tabela de Preços."]
    r = await _copiar(client, "b001.24", ".cd")
    assert r.status_code == 200, r.text
    assert r.json()["avisos"] == ["b001.24.cd sem linha na Tabela de Preços."]
    # Celular: a cópia acha a linha da família, sem aviso. Peça que já existe com outro nome.
    bling.produtos[880001]["nome"] = "Fone antigo"
    r = await client.post(PREVIA, json={"sku": "dg002.pi+a001.pi", "tag": ".cd"})
    assert r.json()["avisos"] == ["a001.cd já existe com outro nome: Fone antigo."]


async def test_origem_com_fornecedor_e_sem_custo_copia_o_fornecedor(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    """M-230 item 4: o fornecedor da origem vai para a cópia mesmo sem custo (o kit novo e a peça
    criada também); a peça que já existia não é religada. Se não der, fica no registro."""
    bling.produtos[880001]["fornecedor"]["precoCusto"] = None  # a001.cd sem custo
    r = await _copiar(client, "a001.cd", ".us")
    assert r.status_code == 200, r.text
    assert r.json()["avisos"] == []
    novo = bling.com_codigo("a001.us")[0]
    assert ("fornecedor", novo, 77) in bling.chamadas
    assert bling.produtos[novo]["fornecedor"]["contato"]["id"] == 77
    assert not any(c[0] == "custo" for c in bling.chamadas)
    # Kit: a peça nova (dg002.cd, sem custo) leva o fornecedor; a001.cd (já existia) não.
    bling.produtos[880010]["fornecedor"]["precoCusto"] = None
    r = await _copiar(client, "dg002.pi+a001.pi", ".cd", chave="chave-forn-kit-01")
    assert r.status_code == 200, r.text
    peca, kit = bling.com_codigo("dg002.cd")[0], bling.com_codigo("dg002.cd+a001.cd")[0]
    assert [c for c in bling.chamadas if c[0] == "fornecedor"] == [
        ("fornecedor", novo, 77),
        ("fornecedor", peca, 77),
    ]
    assert bling.custo(kit) == 320.0
    # Não deu (duas vezes): a cópia fica pronta, sem frase nova na tela, e a falha no registro.
    bling.fornecedor_falha = 2
    db.add(
        Product(
            user_id=(await _produto(db, "a001.cd")).user_id,
            sku="a007.cd",
            name="Fone A007",
            situacao="A",
            formato="S",
            bling_product_id=880090,
        )
    )
    await db.commit()
    bling.add(880090, "a007.cd", custo=None)
    r = await _copiar(client, "a007.cd", ".us", chave="chave-forn-falha2")
    assert r.status_code == 200, r.text
    assert r.json()["avisos"] == []
    c = await _copia(db, "chave-forn-falha2")
    assert c.estado == "pronta" and [f["oque"] for f in c.falhas] == ["fornecedor"]


async def test_kit_em_duvida_com_consulta_com_erro_e_outra_chave_termina_a_mesma_copia(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    """O POST do kit fica sem resposta (o kit surgiu) e a consulta do código falha na volta: a
    resposta é "ainda sendo feita", nunca "O kit não foi criado". Outra chave (a janela fechou e
    abriu) termina AQUELA cópia: adota o kit, grava a composição e regrava o custo das peças."""
    bling.post_falha["dg002.cd+a001.cd"] = ["duvida_criou"]
    bling.consulta_falha_depois.add("dg002.cd+a001.cd")
    r = await _copiar(client, "dg002.pi+a001.pi", ".cd")
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "em_andamento")
    r = await _copiar(client, "dg002.pi+a001.pi", ".cd")
    assert (r.status_code, _msg(r)) == (409, "A cópia ainda está sendo feita. Tente de novo.")
    assert r.json()["detail"]["code"] == "em_andamento"
    c = await _copia(db)
    assert c.estado == "parada" and [p["estado"] for p in c.codigos] == ["ok", "enviando"]
    kit = bling.com_codigo("dg002.cd+a001.cd")
    assert len(kit) == 1 and bling.custo(880001) is None  # o kit zerou o custo de a001.cd
    bling.consulta_falha.clear()
    r = await _copiar(client, "dg002.pi+a001.pi", ".cd", chave="chave-outra-janela")
    assert r.status_code == 200, r.text
    assert r.json() == {
        "codigo": "dg002.cd+a001.cd",
        "pecas_criadas": ["dg002.cd"],
        "avisos": [],
        "prazo_min": 15,
    }
    assert bling.criados() == ["dg002.cd", "dg002.cd+a001.cd"]  # nada mandado de novo
    assert bling.custo(880001) == 20.0 and bling.custo(kit[0]) == 320.0
    assert (await _produto(db, "dg002.cd+a001.cd")).bling_product_id == kit[0]
    n = (
        await db.execute(
            select(func.count())
            .select_from(BlingKitComponent)
            .where(BlingKitComponent.kit_bling_product_id == kit[0])
        )
    ).scalar_one()
    assert n == 2
    assert (await _copia(db)).estado == "pronta"
    assert await _copia(db, "chave-outra-janela") is None


async def test_simples_em_duvida_outra_chave_termina_a_mesma_copia(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    bling.post_falha["a001.us"] = ["duvida_criou"]
    bling.consulta_falha_depois.add("a001.us")
    r = await _copiar(client, "a001.cd", ".us")
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "em_andamento")
    novo = bling.com_codigo("a001.us")[0]
    assert bling.custo(novo) is None and await _produto(db, "a001.us") is None
    bling.consulta_falha.clear()
    r = await _copiar(client, "A001.CD", "us", chave="chave-outra-janela")
    assert r.status_code == 200, r.text
    assert r.json()["codigo"] == "a001.us" and len(bling.posts) == 1
    assert bling.custo(novo) == 20.0 and ("custo", novo, 77, 20.0) in bling.chamadas
    assert (await _produto(db, "a001.us")).bling_product_id == novo
    assert (await _copia(db)).estado == "pronta"
    # Pronta, não há o que terminar: outra chave confere de novo (texto da M-244: ativo sem
    # "(ativo)").
    r = await _copiar(client, "a001.cd", ".us", chave="chave-mais-uma-001")
    assert (r.status_code, _msg(r)) == (409, "Já existe a001.us.")
