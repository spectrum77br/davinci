"""M-988 (Prévia 157, Parte B; 16/12/2026): a Cotação de Compras em lista.

- `cotacao_itens` (migration 0681): cada linha é um produto de um fornecedor, igual em Celular,
  Eletro e Mala. A migration copia a matriz do Eletro e da Mala (uma linha por célula preenchida,
  o produto sem célula vira uma linha só com o nome) e cadastra o fabricante que falta como
  Fornecedor, em minúsculas (M-985); a matriz antiga fica guardada; o Celular começa vazio.
- Rotas: GET/POST/PATCH/DELETE /api/importacao/cotacao-itens e POST /{id}/usar-fator (a conta do
  Simulador da Parte A; o preço base não muda).
- A cerca dos centros de custo (M-982) vale para as rotas novas.
Só dados de teste; o Banco Central é de mentira (nenhum teste chama o BCB).
"""

from __future__ import annotations

import importlib.util
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import func, select, text

from app.models import (
    CotacaoFabricante,
    CotacaoItem,
    CotacaoProduto,
    CotacaoValor,
    ImportCotacaoParams,
    ImportProduct,
    UserRole,
)
from app.models.base import Base
from app.models.financeiro_contas import FinanceiroAgente
from app.services import compras_simulador as cs
from tests.test_centros_custo_usuario_m982 import FORA, _ids, _pessoa, cena  # noqa: F401

pytestmark = pytest.mark.asyncio

VER = {"importacao": {"view": True}}
EDITAR = {"importacao": {"view": True, "edit": True}}
TUDO = {"importacao": {"view": True, "edit": True, "delete": True}}
URL = "/api/importacao/cotacao-itens"


@pytest_asyncio.fixture(autouse=True)
async def bcb(monkeypatch):
    """O Banco Central de mentira: o PTAX de 16/12/2026 (5,7691)."""
    chamadas: list[date] = []

    async def falso(dia: date):
        chamadas.append(dia)
        return (Decimal("5.7691"), date(2026, 12, 16))

    monkeypatch.setattr(cs, "baixar_ptax", falso)
    monkeypatch.setattr(cs, "hoje", lambda: date(2026, 12, 16))
    return chamadas


@pytest.fixture(autouse=True)
def sem_mega(monkeypatch):
    """O "Usar fator" sobe o PDF para o MEGA (Parte C, M-989): aqui, um MEGA de mentira que
    só guarda o que recebeu (os testes das Fotos estão em test_cotacao_fotos_m989)."""
    enviados: list[str] = []

    async def falso(method, path, *, data=None, files=None, **_kw):
        assert path == "/upload"
        enviados.extend(f"{data['dest']}/{nome}" for _campo, (nome, _fh, _ct) in files)
        return {"uploaded": len(files)}

    monkeypatch.setattr("app.services.cotacao_fotos.sidecar_request", falso)
    return enviados


@pytest_asyncio.fixture
async def matriz_limpa(db):
    """A matriz antiga não está na limpeza do conftest: este teste começa e termina sem ela."""

    async def apagar():
        for tabela in ("cotacao_valores", "cotacao_produtos", "cotacao_fabricantes"):
            await db.execute(text(f"DELETE FROM {tabela}"))  # noqa: S608
        await db.commit()

    await apagar()
    yield
    await apagar()


async def _fornecedor(db, nome: str, papel: str = "fornecedor") -> FinanceiroAgente:
    f = FinanceiroAgente(papel=papel, nome=nome)
    db.add(f)
    await db.commit()
    return f


async def _item(db, **kw) -> CotacaoItem:
    kw.setdefault("categoria", "eletro")
    kw.setdefault("produto", "airfryer vidro UAF001 M1 110/220v")
    row = CotacaoItem(**kw)
    db.add(row)
    await db.commit()
    return row


# ─────────────────────────────────────────────── a migration 0681 (a matriz de 16/12)

# As linhas da matriz de produção em 16/12 (só leitura): (categoria, ordem, produto, células por
# fabricante: {fabricante: (capacidade, valor_real, valor_usd)}).
ELETRO_FABS = ["tywit", "anbolife", "suplas", "ningbo lonwe enviroment technology "]
MALA_FABS = ["dtlugagge", "omaska"]
MATRIZ = [
    ("eletro", 0, "airfryer vidro UAF001 M1 110/220v", {"anbolife": ("2270", "240.00", "19.30")}),
    ("eletro", 1, "airfryer barbecue UAF002 M1 110/220v", {"tywit": ("800", "490.00", "42.70")}),
    ("eletro", 2, "sluchie USL001 M1 110/220v", {"tywit": ("880", "840.00", "73.00")}),
    ("eletro", 3, "smart cooking UCO001 M1 110/220v", {"suplas": ("640", "2200.00", "199.00")}),
    ("eletro", 4, "Cafeteira Expresso  UCM001 M1 110/220v", {}),
    ("eletro", 5, "Cafeteira Expresso  UCM001 M2 110/220v", {"anbolife": ("1000", None, "68.80")}),
    (
        "eletro",
        6,
        "purificador",
        {"ningbo lonwe enviroment technology ": ("500", None, "185.00")},
    ),
    (
        "eletro",
        7,
        "purificador filtro pct",
        {"ningbo lonwe enviroment technology ": (None, None, "6.50")},
    ),
    (
        "eletro",
        8,
        "purificador filtro ro",
        {"ningbo lonwe enviroment technology ": (None, None, "9.50")},
    ),
    ("mala", 1, "kit 8 silicone", {"omaska": (None, "5.00", "0.30")}),
    ("mala", 9, "mala 20 ABS", {"dtlugagge": ("1336", "115.00", "8.70")}),
    (
        "mala",
        12,
        "mala 20 PP",
        {"dtlugagge": ("1336", "127.00", "9.20"), "omaska": ("1.336 pcs", "135.00", "10.00")},
    ),
    ("mala", 13, "", {}),  # linha vazia da matriz: não vira linha
    ("mala", 14, "célula vazia", {"omaska": ("", None, None)}),  # célula sem nada = sem célula
]


async def _semear_matriz(db) -> None:
    fabs: dict[tuple[str, str], CotacaoFabricante] = {}
    for cat, nomes in (("eletro", ELETRO_FABS), ("mala", MALA_FABS)):
        for i, nome in enumerate(nomes):
            fabs[(cat, nome)] = CotacaoFabricante(categoria=cat, nome=nome, ordem=i)
    # Um fabricante do Celular (o Celular começa vazio: não é copiado).
    db.add(CotacaoFabricante(categoria="celular", nome="xiaomi", ordem=0))
    db.add_all(fabs.values())
    await db.flush()
    for cat, ordem, nome, celulas in MATRIZ:
        p = CotacaoProduto(categoria=cat, nome=nome, ordem=ordem)
        db.add(p)
        await db.flush()
        for fab, (cap, real, usd) in celulas.items():
            db.add(
                CotacaoValor(
                    fabricante_id=fabs[(cat, fab)].id,
                    produto_id=p.id,
                    capacidade=cap,
                    valor_real=None if real is None else Decimal(real),
                    valor_usd=None if usd is None else Decimal(usd),
                )
            )
    await db.commit()


ARQUIVO_0681 = Path(__file__).parents[1] / "alembic/versions/0681_cotacao_lista.py"


def _carregar(arquivo: Path, nome: str):
    spec = importlib.util.spec_from_file_location(nome, arquivo)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _rodar(db, mod, passo: str) -> None:
    def rodar(conexao):
        with Operations.context(MigrationContext.configure(conexao)):
            getattr(mod, passo)()

    await (await db.connection()).run_sync(rodar)
    await db.commit()


async def _linhas_copiadas(db):
    q = (
        select(
            CotacaoItem.categoria,
            CotacaoItem.produto,
            FinanceiroAgente.nome,
            CotacaoItem.moq,
            CotacaoItem.valor_usd,
            CotacaoItem.valor_brl,
        )
        .outerjoin(FinanceiroAgente, FinanceiroAgente.id == CotacaoItem.fornecedor_id)
        .order_by(CotacaoItem.categoria, CotacaoItem.ordem)
    )
    return [tuple(r) for r in (await db.execute(q)).all()]


ESPERADO = [
    ("eletro", "airfryer vidro UAF001 M1 110/220v", "anbolife", 2270, Decimal("19.30"),
     Decimal("240.00")),
    ("eletro", "airfryer barbecue UAF002 M1 110/220v", "TyWit", 800, Decimal("42.70"),
     Decimal("490.00")),
    ("eletro", "sluchie USL001 M1 110/220v", "TyWit", 880, Decimal("73.00"), Decimal("840.00")),
    ("eletro", "smart cooking UCO001 M1 110/220v", "suplas", 640, Decimal("199.00"),
     Decimal("2200.00")),
    ("eletro", "Cafeteira Expresso UCM001 M1 110/220v", None, None, None, None),
    ("eletro", "Cafeteira Expresso UCM001 M2 110/220v", "anbolife", 1000, Decimal("68.80"), None),
    ("eletro", "purificador", "ningbo lonwe enviroment technology", 500, Decimal("185.00"), None),
    ("eletro", "purificador filtro pct", "ningbo lonwe enviroment technology", None,
     Decimal("6.50"), None),
    ("eletro", "purificador filtro ro", "ningbo lonwe enviroment technology", None,
     Decimal("9.50"), None),
    ("mala", "kit 8 silicone", "omaska", None, Decimal("0.30"), Decimal("5.00")),
    ("mala", "mala 20 ABS", "dtlugagge", 1336, Decimal("8.70"), Decimal("115.00")),
    ("mala", "mala 20 PP", "dtlugagge", 1336, Decimal("9.20"), Decimal("127.00")),
    ("mala", "mala 20 PP", "omaska", 1336, Decimal("10.00"), Decimal("135.00")),
    ("mala", "célula vazia", None, None, None, None),
]  # fmt: skip


async def test_migration_0681_copia_a_matriz_e_cadastra_os_fornecedores(
    db, make_user, matriz_limpa
):
    mod = _carregar(ARQUIVO_0681, "m0681")
    assert (mod.revision, mod.down_revision) == ("0681_cotacao_lista", "0680_compras_simulador")
    mod.SCHEMA = Base.metadata.schema
    dono = await make_user(role=UserRole.ADMIN)
    dono.name = "Harry Potter"
    # Já cadastrado com outra grafia: é o mesmo (sem acento/maiúscula/espaço sobrando).
    tywit = await _fornecedor(db, "TyWit")
    await _fornecedor(db, "dtlugágge", papel="cliente")  # cliente não conta
    await _semear_matriz(db)
    colunas = text(
        "SELECT column_name, data_type, is_nullable, column_default"
        " FROM information_schema.columns WHERE table_schema = :s"
        " AND table_name = 'cotacao_itens' ORDER BY column_name"
    )
    indices = text(
        "SELECT indexname FROM pg_indexes WHERE schemaname = :s AND tablename = 'cotacao_itens'"
        " ORDER BY 1"
    )
    s = {"s": Base.metadata.schema}
    do_model = ((await db.execute(colunas, s)).all(), (await db.execute(indices, s)).all())
    await _rodar(db, mod, "downgrade")
    assert (await db.execute(colunas, s)).all() == []
    await _rodar(db, mod, "upgrade")
    assert ((await db.execute(colunas, s)).all(), (await db.execute(indices, s)).all()) == (
        do_model
    )

    assert await _linhas_copiadas(db) == ESPERADO
    # O Celular começa vazio; todas com o usuário do dono.
    assert await db.scalar(
        select(func.count()).where(CotacaoItem.categoria == "celular")
    ) == 0  # fmt: skip
    criadores = set((await db.execute(select(CotacaoItem.criado_por))).scalars())
    assert criadores == {dono.id}
    # Os que faltavam: cadastrados só com o nome, em minúsculas e sem o espaço sobrando.
    novos = (
        await db.execute(
            select(FinanceiroAgente.nome, FinanceiroAgente.papel, FinanceiroAgente.documento)
            .where(FinanceiroAgente.origem == "cotacao_m988")
            .order_by(FinanceiroAgente.nome)
        )
    ).all()
    assert novos == [
        ("anbolife", "fornecedor", None),
        ("dtlugagge", "fornecedor", None),
        ("ningbo lonwe enviroment technology", "fornecedor", None),
        ("omaska", "fornecedor", None),
        ("suplas", "fornecedor", None),
    ]
    assert (await db.get(FinanceiroAgente, tywit.id)).origem is None
    # A matriz antiga fica guardada.
    assert await db.scalar(select(func.count()).select_from(CotacaoValor)) == 13
    assert await db.scalar(select(func.count()).select_from(CotacaoProduto)) == len(MATRIZ)

    # De novo (depois de um downgrade): acha os fornecedores pelo nome, não repete.
    await _rodar(db, mod, "downgrade")
    await _rodar(db, mod, "upgrade")
    assert await _linhas_copiadas(db) == ESPERADO
    assert (
        await db.scalar(select(func.count()).where(FinanceiroAgente.origem == "cotacao_m988"))
    ) == 5


async def test_moq_so_os_digitos():
    mod = _carregar(ARQUIVO_0681, "m0681b")
    assert mod.moq_da_capacidade("2270") == 2270
    assert mod.moq_da_capacidade("1.336 pcs") == 1336
    assert mod.moq_da_capacidade("1,336 PCS") == 1336
    assert mod.moq_da_capacidade("500 peças") == 500
    assert mod.moq_da_capacidade("tamanho M") is None
    assert mod.moq_da_capacidade(None) is None
    assert mod.moq_da_capacidade("9" * 20) is None
    # Texto livre não vira número (antes: "20cm" → 20, "20-24 pol" → 2024): vai para a Descrição.
    for texto in ("20cm", "20-24 pol", "1x40HQ 2.270", "8 peças grandes"):
        assert mod.moq_da_capacidade(texto) is None, texto
    assert mod.descricao_da_capacidade(" 20-24  pol ") == "Capacidade: 20-24 pol"
    assert mod.descricao_da_capacidade("1.336 pcs") is None
    assert mod.descricao_da_capacidade("") is None
    assert mod.chave_do_nome("  Ningbo  LÔNWE ") == "ningbo lonwe"


# ─────────────────────────────────────────────── as rotas


async def test_lista_inclui_muda_e_exclui(db, client, make_user, auth_as):
    u = await make_user(permissions=TUDO)
    u.name = "eduardo"
    await db.commit()
    anbo = await _fornecedor(db, "anbolife")
    cliente = await _fornecedor(db, "loja x", papel="cliente")
    a = await _item(db, fornecedor_id=anbo.id, moq=2270, valor_usd=Decimal("19.30"), ordem=0)
    await _item(db, categoria="mala", produto="mala 20 PP", ordem=0)
    auth_as(u)

    r = await client.get(URL, params={"categoria": "eletro"})
    assert r.status_code == 200, r.text
    (linha,) = r.json()
    assert (linha["produto"], linha["fornecedor_nome"], linha["moq"], linha["valor_usd"]) == (
        "airfryer vidro UAF001 M1 110/220v",
        "anbolife",
        2270,
        19.3,
    )
    assert (linha["fator"], linha["arquivos"], linha["simulador_proprio"]) == (None, 0, {})

    # Incluir: no fim, com quem criou; o produto pode nascer vazio.
    r = await client.post(URL, json={"categoria": "eletro"})
    assert r.status_code == 201, r.text
    novo = r.json()
    assert (novo["produto"], novo["criado_por_nome"], novo["fornecedor_nome"]) == (
        "",
        "eduardo",
        None,
    )
    # M-1099 (18/12/2026): o Cliente virou Parceiro (vale); o que não existe é recusado.
    r = await client.post(
        URL, json={"categoria": "eletro", "fornecedor_id": "00000000-0000-4000-8000-000000000999"}
    )
    assert r.json()["detail"] == {
        "code": "fornecedor_invalido",
        "message": "Escolha um parceiro do cadastro.",
    }
    assert r.status_code == 422
    assert (await db.get(FinanceiroAgente, cliente.id)).papel == "cliente"

    # Mudar na linha.
    r = await client.patch(
        f"{URL}/{novo['id']}",
        json={
            "produto": "  sluchie USL001  ",
            "descricao": "liquidificador de vidro",
            "moq": 880,
            "valor_usd": "73.00",
            "valor_brl": 840,
            "fornecedor_id": str(anbo.id),
        },
    )
    assert r.status_code == 200, r.text
    assert (r.json()["produto"], r.json()["valor_brl"], r.json()["fornecedor_nome"]) == (
        "sluchie USL001",
        840.0,
        "anbolife",
    )
    r = await client.patch(f"{URL}/{novo['id']}", json={"fornecedor_id": None, "produto": None})
    assert (r.json()["fornecedor_id"], r.json()["produto"]) == (None, "")
    for corpo in ({"fator": 2}, {"categoria": "mala"}, {"moq": -1}, {"valor_usd": -1}):
        r = await client.patch(f"{URL}/{novo['id']}", json=corpo)
        assert r.status_code == 422, corpo

    r = await client.get(URL, params={"categoria": "eletro"})
    assert [x["id"] for x in r.json()] == [str(a.id), novo["id"]]

    # Excluir: sai da lista, a linha continua no banco.
    assert (await client.delete(f"{URL}/{novo['id']}")).status_code == 204
    r = await client.get(URL, params={"categoria": "eletro"})
    assert [x["id"] for x in r.json()] == [str(a.id)]
    guardada = await db.get(CotacaoItem, novo["id"], populate_existing=True)
    assert guardada.excluido_em is not None and guardada.excluido_por == u.id
    assert (await client.patch(f"{URL}/{novo['id']}", json={"moq": 1})).status_code == 404
    assert (await client.delete(f"{URL}/{novo['id']}")).status_code == 404


async def test_quem_so_ve_nao_muda(db, client, make_user, auth_as):
    a = await _item(db, valor_usd=Decimal("19.30"), moq=2270)
    u = await make_user(permissions=VER)
    auth_as(u)
    assert (await client.get(URL, params={"categoria": "eletro"})).status_code == 200
    assert (await client.post(URL, json={"categoria": "eletro"})).status_code == 403
    assert (await client.patch(f"{URL}/{a.id}", json={"moq": 1})).status_code == 403
    assert (await client.delete(f"{URL}/{a.id}")).status_code == 403
    r = await client.post(f"{URL}/{a.id}/usar-fator", json={"quantidade": 10})
    assert r.status_code == 403
    # Editar sem Excluir: muda a linha, mas a lixeira é da caixinha Excluir.
    auth_as(await make_user(permissions=EDITAR))
    assert (await client.patch(f"{URL}/{a.id}", json={"moq": 1})).status_code == 200
    assert (await client.delete(f"{URL}/{a.id}")).status_code == 403


async def test_usar_fator_grava_o_fator_e_nao_mexe_no_preco_base(db, client, make_user, auth_as):
    """Airfryer vidro, anbolife, US$ 19,30, MOQ 2.270, câmbio 5,70 → fator 2,03, chega por
    R$ 223,84; o preço base R$ 240,00 não muda."""
    a = await _item(db, valor_usd=Decimal("19.30"), valor_brl=Decimal("240.00"), moq=1000, ordem=0)
    u = await make_user(permissions=EDITAR)
    auth_as(u)
    r = await client.post(
        f"{URL}/{a.id}/usar-fator",
        json={"quantidade": 2270, "proprio": {"cambio": 5.70, "frete_seguro_usd": 6500}},
    )
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert round(corpo["calculo"]["fator"], 2) == 2.03
    assert corpo["calculo"]["valor_unidade_brl"] == 223.84
    item = corpo["item"]
    assert (item["fator"], item["valor_brl"], item["moq"], item["valor_usd"]) == (
        2.0347,
        240.0,
        2270,
        19.3,
    )
    # Só o que difere do Simulador (o frete igual ao dele não fica).
    assert item["simulador_proprio"] == {"cambio": 5.7}
    row = await db.get(CotacaoItem, a.id, populate_existing=True)
    assert row.fator == Decimal("2.0347") and row.valor_brl == Decimal("240.00")
    # O PDF da simulação foi para as Fotos da linha (Parte C).
    assert corpo["pdf"]["ok"] and item["arquivos"] == 1

    # Sem o câmbio próprio: o do dia (PTAX 5,7691); o câmbio igual ao do dia também não fica.
    r = await client.post(
        f"{URL}/{a.id}/usar-fator", json={"quantidade": 2270, "proprio": {"cambio": 5.7691}}
    )
    assert r.json()["item"]["simulador_proprio"] == {}
    assert r.json()["calculo"]["cambio"] == 5.7691

    # Outro Valor USD na janela: vale e fica na linha.
    r = await client.post(f"{URL}/{a.id}/usar-fator", json={"quantidade": 2270, "valor_usd": 20})
    assert r.json()["item"]["valor_usd"] == 20.0

    sem_usd = await _item(db, produto="sem preço", ordem=1)
    r = await client.post(f"{URL}/{sem_usd.id}/usar-fator", json={"quantidade": 10})
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "sem_valor_usd")
    r = await client.post(
        f"{URL}/{a.id}/usar-fator", json={"quantidade": 10, "proprio": {"nada": 1}}
    )
    assert r.status_code == 422
    r = await client.post(f"{URL}/{a.id}/usar-fator", json={"quantidade": 0})
    assert r.status_code == 422
    # US$ 0,01 × 1: o fator passaria de 1 milhão (a coluna é Numeric 10,4) → 422, nada gravado.
    r = await client.post(f"{URL}/{a.id}/usar-fator", json={"quantidade": 1, "valor_usd": 0.01})
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "fator_fora")
    row = await db.get(CotacaoItem, a.id, populate_existing=True)
    assert (row.valor_usd, row.moq) == (Decimal("20.00"), 2270)


async def test_sem_cambio_do_dia_pede_o_cambio(db, client, make_user, auth_as, monkeypatch):
    async def fora(dia):
        return None

    monkeypatch.setattr(cs, "baixar_ptax", fora)
    a = await _item(db, valor_usd=Decimal("19.30"))
    u = await make_user(permissions=EDITAR)
    auth_as(u)
    r = await client.post(f"{URL}/{a.id}/usar-fator", json={"quantidade": 2270})
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "sem_cambio")
    assert (await db.get(CotacaoItem, a.id, populate_existing=True)).fator is None


async def test_celular_comeca_vazio_e_nada_de_compras_muda(db, client, make_user, auth_as):
    """O Celular: a Cotação nova começa vazia; os produtos de hoje continuam em import_products
    (com Valor USD, Valor R$ e frete) e os parâmetros antigos ficam guardados."""
    p = ImportProduct(
        categoria="celular",
        sku="dg900",
        valor_usd=Decimal("100"),
        valor_brl_realizado=Decimal("600"),
        frete_type="regular",
    )
    params = ImportCotacaoParams(categoria="celular", taxa_cambio=Decimal("5.10"))
    db.add_all([p, params])
    await db.commit()
    admin = await make_user(role=UserRole.ADMIN)
    auth_as(admin)
    assert (await client.get(URL, params={"categoria": "celular"})).json() == []
    r = await client.post(URL, json={"categoria": "celular", "produto": "redmi 15"})
    assert r.status_code == 201
    await db.refresh(p)
    await db.refresh(params)
    assert (p.valor_usd, p.valor_brl_realizado, p.frete_type) == (
        Decimal("100.00"),
        Decimal("600.00"),
        "regular",
    )
    assert params.taxa_cambio == Decimal("5.10")


async def test_cerca_dos_centros_nas_rotas_novas(
    db,
    client,
    make_user,
    auth_as,
    cena,  # noqa: F811
):
    eletro = await _item(db, valor_usd=Decimal("19.30"))
    mala = await _item(db, categoria="mala", produto="mala 20 PP", valor_usd=Decimal("9.20"))
    marrocos = await _pessoa(db, make_user, _ids(cena, "mala"), EDITAR)
    auth_as(marrocos)
    r = await client.get(URL, params={"categoria": "eletro"})
    assert (r.status_code, r.json()) == (403, FORA)
    assert (await client.get(URL)).status_code == 200  # o padrão da rota é Mala
    r = await client.post(URL, json={"categoria": "eletro"})
    assert (r.status_code, r.json()) == (403, FORA)
    assert (await client.patch(f"{URL}/{eletro.id}", json={"moq": 1})).status_code == 403
    assert (await client.delete(f"{URL}/{eletro.id}")).status_code == 403
    r = await client.post(f"{URL}/{eletro.id}/usar-fator", json={"quantidade": 10})
    assert r.status_code == 403
    # O da Mala, sim.
    assert (await client.patch(f"{URL}/{mala.id}", json={"moq": 900})).status_code == 200
    r = await client.post(URL, json={"categoria": "mala", "produto": "mala 24 PP"})
    assert r.status_code == 201
    r = await client.get(URL, params={"categoria": "mala"})
    assert [x["produto"] for x in r.json()] == ["mala 20 PP", "mala 24 PP"]
