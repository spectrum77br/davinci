"""Landing zone da etiqueta transformada (item 4 da Fase 3b).

A aba Controle de Estoque → Pedidos ganha o flag `etiqueta_disponivel` por
pedido e um endpoint que serve o blob (autenticado por cookie/sessão). O botão
"Imprimir Etiqueta" só habilita quando existe blob pro pedido. A etapa de
transformação (visualização) grava em nf_etiqueta_arquivo; aqui só provamos
que a leitura/serving funciona e é gated por permissão.
"""
from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import date

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BlingOrder, User, UserRole, UserStatus
from app.models.nf import NfEtiquetaArquivo
from app.services.nf_etiqueta_declaracao import (
    ItemDeclaracao,
    ler_declaracao,
    total_declaracao,
)
from tests.declaracao_sintetica import declaracao_upseller

# As listas do Controle de Estoque pedidas como o operador: ver conftest.tela_antiga_aberta.
pytestmark = pytest.mark.usefixtures("tela_antiga_aberta")

PERM_VIEW = {"controle_estoque": {"view": True, "edit": False, "delete": False}}

# PDF mínimo (header, sem páginas) — o resize falha e o serve DEGRADA pro blob
# original byte-a-byte (prova do fail-safe do redimensionamento).
_PDF_BYTES = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj<</Type/Catalog>>endobj\n"

# Tamanho da etiqueta térmica que o serve entrega (104,23 × 152,4 mm em pt).
_ETQ_W = round(104.23 * 72 / 25.4, 1)  # 295.4
_ETQ_H = round(152.4 * 72 / 25.4, 1)  # 432.0


@pytest_asyncio.fixture
async def admin_view(db: AsyncSession) -> User:
    u = User(
        open_id=f"email:et-{uuid.uuid4().hex[:6]}@davinci-test.com",
        email=f"et-{uuid.uuid4().hex[:6]}@davinci-test.com",
        role=UserRole.ADMIN,
        status=UserStatus.ACTIVE,
        permissions=PERM_VIEW,
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


@pytest_asyncio.fixture
async def dois_pedidos(db: AsyncSession) -> None:
    """Dois pedidos enviados no mesmo dia; só um tem etiqueta transformada."""
    d = date(2026, 5, 28)
    db.add_all([
        BlingOrder(
            bling_id=920001, numero="920001", item_codigo="sku-com",
            item_index=0, situacao="15", em_andamento_data=d,
        ),
        BlingOrder(
            bling_id=920002, numero="920002", item_codigo="sku-sem",
            item_index=0, situacao="15", em_andamento_data=d,
        ),
    ])
    db.add(NfEtiquetaArquivo(
        pedido_bling="920001",
        filename="etiqueta_920001.pdf",
        content_type="application/pdf",
        size_bytes=len(_PDF_BYTES),
        blob=_PDF_BYTES,
    ))
    await db.commit()


@pytest.mark.asyncio
async def test_pedidos_flag_etiqueta_disponivel(
    client: AsyncClient, admin_view: User,
    auth_as: Callable[[User | None], None], dois_pedidos: None,
):
    """A lista marca etiqueta_disponivel=True só pro pedido que tem blob."""
    auth_as(admin_view)
    r = await client.get(
        "/api/estoque/pedidos?data_inicio=2026-05-28&data_fim=2026-05-28"
    )
    assert r.status_code == 200, r.text
    by_numero = {p["pedido_bling"]: p for p in r.json()["data"]}
    assert by_numero["920001"]["etiqueta_disponivel"] is True
    assert by_numero["920002"]["etiqueta_disponivel"] is False
    # o horário de chegada acompanha o flag (é o created_at da linha)
    assert by_numero["920001"]["etiqueta_em"]
    assert by_numero["920002"]["etiqueta_em"] is None


@pytest.mark.asyncio
async def test_serve_etiqueta_blob(
    client: AsyncClient, admin_view: User,
    auth_as: Callable[[User | None], None], dois_pedidos: None,
):
    """PDF que o fitz não redimensiona (sem páginas) degrada pro blob exato,
    com content-type + inline disposition — mesmo com itens no Bling (a
    reescrita da declaração falha calada e devolve o blob)."""
    auth_as(admin_view)
    r = await client.get("/api/estoque/pedidos/920001/etiqueta")
    assert r.status_code == 200, r.text
    assert r.content == _PDF_BYTES
    assert r.headers["content-type"].startswith("application/pdf")
    assert "etiqueta_920001.pdf" in r.headers.get("content-disposition", "")


@pytest.mark.asyncio
async def test_serve_etiqueta_404(
    client: AsyncClient, admin_view: User,
    auth_as: Callable[[User | None], None], dois_pedidos: None,
):
    """Pedido sem etiqueta transformada → 404 (a etapa de visualização não
    rodou pra ele)."""
    auth_as(admin_view)
    r = await client.get("/api/estoque/pedidos/920002/etiqueta")
    assert r.status_code == 404, r.text
    assert r.json()["detail"] == "nf_etiqueta_nao_encontrada"


@pytest.mark.asyncio
async def test_etiqueta_requer_permissao(
    client: AsyncClient, db: AsyncSession,
    auth_as: Callable[[User | None], None], dois_pedidos: None,
):
    """Usuário sem controle_estoque.view não serve a etiqueta (403)."""
    outsider = User(
        open_id=f"email:out-{uuid.uuid4().hex[:6]}@davinci-test.com",
        email=f"out-{uuid.uuid4().hex[:6]}@davinci-test.com",
        role=UserRole.USER,
        status=UserStatus.ACTIVE,
        permissions={},
    )
    db.add(outsider)
    await db.commit()
    await db.refresh(outsider)
    auth_as(outsider)
    r = await client.get("/api/estoque/pedidos/920001/etiqueta")
    assert r.status_code == 403, r.text


def _pdf(*textos: str) -> bytes:
    """PDF com uma página por texto (marca por página pra rastrear ordem)."""
    import fitz  # PyMuPDF

    doc = fitz.open()
    for txt in textos:
        page = doc.new_page(width=300, height=442)
        page.insert_text((20, 20), txt, fontsize=10, fontname="helv")
    return doc.tobytes()


def _paginas_texto(pdf_bytes: bytes) -> list[str]:
    import fitz

    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    return [p.get_text().strip() for p in doc]


def _paginas_tamanho(pdf_bytes: bytes) -> list[tuple[float, float]]:
    import fitz

    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    return [(round(p.rect.width, 1), round(p.rect.height, 1)) for p in doc]


@pytest.mark.asyncio
async def test_serve_junta_etiqueta_com_nf(
    client: AsyncClient, db: AsyncSession, admin_view: User,
    auth_as: Callable[[User | None], None],
):
    """Fluxo correios/ML: quando há nf_pdf, o serve devolve etiqueta + NF juntadas
    (etiqueta primeiro, no tamanho térmico; NF depois, no tamanho original)."""
    db.add(BlingOrder(
        bling_id=920003, numero="920003", item_codigo="sku-c",
        item_index=0, situacao="15", em_andamento_data=date(2026, 5, 28),
    ))
    db.add(NfEtiquetaArquivo(
        pedido_bling="920003",
        filename="etiqueta_920003.pdf",
        content_type="application/pdf",
        size_bytes=1,
        blob=_pdf("ETIQUETA"),
        nf_pdf=_pdf("NOTA FISCAL"),
        nf_size_bytes=1,
    ))
    await db.commit()

    auth_as(admin_view)
    r = await client.get("/api/estoque/pedidos/920003/etiqueta")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/pdf")
    assert _paginas_texto(r.content) == ["ETIQUETA", "NOTA FISCAL"]
    # etiqueta redimensionada; NF fica no tamanho original (300×442 do fixture)
    assert _paginas_tamanho(r.content) == [(_ETQ_W, _ETQ_H), (300.0, 442.0)]


@pytest.mark.asyncio
async def test_serve_sem_nf_so_etiqueta(
    client: AsyncClient, db: AsyncSession, admin_view: User,
    auth_as: Callable[[User | None], None],
):
    """Sem nf_pdf (fluxo agência) o serve devolve só a etiqueta, redimensionada
    pro tamanho de impressão (104,23×152,4mm)."""
    etq = _pdf("ETIQUETA")
    db.add(BlingOrder(
        bling_id=920004, numero="920004", item_codigo="sku-a",
        item_index=0, situacao="15", em_andamento_data=date(2026, 5, 28),
    ))
    db.add(NfEtiquetaArquivo(
        pedido_bling="920004",
        filename="etiqueta_920004.pdf",
        content_type="application/pdf",
        size_bytes=len(etq),
        blob=etq,
    ))
    await db.commit()

    auth_as(admin_view)
    r = await client.get("/api/estoque/pedidos/920004/etiqueta")
    assert r.status_code == 200, r.text
    assert _paginas_texto(r.content) == ["ETIQUETA"]
    assert _paginas_tamanho(r.content) == [(_ETQ_W, _ETQ_H)]


@pytest.mark.asyncio
async def test_serve_so_nf_sem_etiqueta_404(
    client: AsyncClient, db: AsyncSession, admin_view: User,
    auth_as: Callable[[User | None], None],
):
    """A NF chegou antes da etiqueta (blob vazio) → 404, não há o que colar."""
    db.add(BlingOrder(
        bling_id=920005, numero="920005", item_codigo="sku-n",
        item_index=0, situacao="15", em_andamento_data=date(2026, 5, 28),
    ))
    db.add(NfEtiquetaArquivo(
        pedido_bling="920005",
        filename="etiqueta_920005.pdf",
        content_type="application/pdf",
        size_bytes=0,
        blob=b"",
        nf_pdf=_pdf("NOTA FISCAL"),
        nf_size_bytes=1,
    ))
    await db.commit()

    auth_as(admin_view)
    r = await client.get("/api/estoque/pedidos/920005/etiqueta")
    assert r.status_code == 404, r.text
    assert r.json()["detail"] == "nf_etiqueta_nao_encontrada"


@pytest_asyncio.fixture
async def tres_com_etiqueta(db: AsyncSession) -> None:
    """Três pedidos com etiqueta; o do meio é do fluxo correios (tem NF)."""
    d = date(2026, 5, 29)
    for n, extra in (
        ("930001", {}),
        ("930002", {"nf_pdf": _pdf("NOTA 2"), "nf_size_bytes": 1}),
        ("930003", {}),
    ):
        db.add(BlingOrder(
            bling_id=int(n), numero=n, item_codigo=f"sku-{n}",
            item_index=0, situacao="15", em_andamento_data=d,
        ))
        db.add(NfEtiquetaArquivo(
            pedido_bling=n,
            filename=f"etiqueta_{n}.pdf",
            content_type="application/pdf",
            size_bytes=1,
            blob=_pdf(f"ETIQUETA {n[-1]}"),
            **extra,
        ))
    await db.commit()


@pytest.mark.asyncio
async def test_lote_junta_na_ordem_da_selecao(
    client: AsyncClient, admin_view: User,
    auth_as: Callable[[User | None], None], tres_com_etiqueta: None,
):
    """O PDF do lote sai na ordem enviada e embute a NF de quem é correios."""
    auth_as(admin_view)
    r = await client.post(
        "/api/estoque/pedidos/etiquetas",
        json={"pedidos": ["930003", "930002", "930001"]},
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/pdf")
    assert r.headers["x-etiquetas-total"] == "3"
    assert _paginas_texto(r.content) == [
        "ETIQUETA 3", "ETIQUETA 2", "NOTA 2", "ETIQUETA 1",
    ]
    # etiquetas no tamanho térmico; a NF (página 3) fica no tamanho original
    assert _paginas_tamanho(r.content) == [
        (_ETQ_W, _ETQ_H), (_ETQ_W, _ETQ_H), (300.0, 442.0), (_ETQ_W, _ETQ_H),
    ]


@pytest.mark.asyncio
async def test_lote_carimba_impressao_e_expoe_na_lista(
    client: AsyncClient, admin_view: User,
    auth_as: Callable[[User | None], None], tres_com_etiqueta: None,
):
    """Imprimir o lote carimba `impressa_em` e a lista passa a mostrar — é o
    sinal que evita o operador imprimir o mesmo pedido duas vezes."""
    auth_as(admin_view)
    lista = "/api/estoque/pedidos?data_inicio=2026-05-29&data_fim=2026-05-29"
    antes = {p["pedido_bling"]: p for p in (await client.get(lista)).json()["data"]}
    assert antes["930001"]["etiqueta_impressa_em"] is None

    r = await client.post(
        "/api/estoque/pedidos/etiquetas", json={"pedidos": ["930001"]}
    )
    assert r.status_code == 200, r.text

    depois = {p["pedido_bling"]: p for p in (await client.get(lista)).json()["data"]}
    carimbo = depois["930001"]["etiqueta_impressa_em"]
    assert carimbo
    # Quem não entrou no lote continua sem carimbo.
    assert depois["930002"]["etiqueta_impressa_em"] is None

    # Reimprimir NÃO reescreve a data da primeira impressão.
    await client.post("/api/estoque/pedidos/etiquetas", json={"pedidos": ["930001"]})
    de_novo = {p["pedido_bling"]: p for p in (await client.get(lista)).json()["data"]}
    assert de_novo["930001"]["etiqueta_impressa_em"] == carimbo


@pytest.mark.asyncio
async def test_lote_ignora_sem_etiqueta_e_404_quando_nenhum(
    client: AsyncClient, admin_view: User,
    auth_as: Callable[[User | None], None], tres_com_etiqueta: None,
):
    """Pedido sem etiqueta é pulado; só 404 quando nenhum selecionado tem."""
    auth_as(admin_view)
    r = await client.post(
        "/api/estoque/pedidos/etiquetas",
        json={"pedidos": ["930001", "inexistente"]},
    )
    assert r.status_code == 200, r.text
    assert r.headers["x-etiquetas-total"] == "1"

    r = await client.post(
        "/api/estoque/pedidos/etiquetas", json={"pedidos": ["inexistente"]}
    )
    assert r.status_code == 404, r.text
    assert r.json()["detail"] == "nf_etiqueta_nao_encontrada"


@pytest.mark.asyncio
async def test_serve_individual_tambem_carimba(
    client: AsyncClient, admin_view: User,
    auth_as: Callable[[User | None], None], tres_com_etiqueta: None,
):
    """Abrir a etiqueta pelo botão de sempre também conta como impressão."""
    auth_as(admin_view)
    assert (await client.get("/api/estoque/pedidos/930003/etiqueta")).status_code == 200
    lista = "/api/estoque/pedidos?data_inicio=2026-05-29&data_fim=2026-05-29"
    rows = {p["pedido_bling"]: p for p in (await client.get(lista)).json()["data"]}
    assert rows["930003"]["etiqueta_impressa_em"]


@pytest_asyncio.fixture
async def pedido_dividido(db: AsyncSession) -> None:
    """Pedido que sai de dois armazéns (caso do 292860) + um de armazém único.

    A etiqueta é sempre servida INTEIRA — a tela só avisa "estoque
    compartilhado" antes de imprimir o dividido.
    """
    d = date(2026, 5, 30)
    for i, sku in enumerate(("a055.sa", "dg053.ci+a001.ci")):
        db.add(BlingOrder(
            bling_id=940001, numero="940001", item_codigo=sku,
            item_index=i, situacao="15", em_andamento_data=d,
        ))
    db.add(BlingOrder(
        bling_id=940002, numero="940002", item_codigo="a060.sa",
        item_index=0, situacao="15", em_andamento_data=d,
    ))
    etiqueta = _pdf("ETIQUETA DIVIDIDA")
    db.add(NfEtiquetaArquivo(
        pedido_bling="940001",
        filename="etiqueta_940001.pdf",
        content_type="application/pdf",
        size_bytes=len(etiqueta),
        blob=etiqueta,
    ))
    await db.commit()


@pytest_asyncio.fixture
async def user_sa(db: AsyncSession) -> User:
    """Operador cercado no armazém SA."""
    u = User(
        open_id=f"email:sa-{uuid.uuid4().hex[:6]}@davinci-test.com",
        email=f"sa-{uuid.uuid4().hex[:6]}@davinci-test.com",
        role=UserRole.USER,
        status=UserStatus.ACTIVE,
        permissions=PERM_VIEW,
        stock_tags=["sa"],
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


@pytest.mark.asyncio
async def test_lista_marca_estoque_compartilhado(
    client: AsyncClient, admin_view: User,
    auth_as: Callable[[User | None], None], pedido_dividido: None,
):
    """Pedido com itens de 2+ armazéns vem com estoque_compartilhado=True."""
    auth_as(admin_view)
    r = await client.get(
        "/api/estoque/pedidos?data_inicio=2026-05-30&data_fim=2026-05-30"
    )
    assert r.status_code == 200, r.text
    by_numero = {p["pedido_bling"]: p for p in r.json()["data"]}
    assert by_numero["940001"]["estoque_compartilhado"] is True
    assert by_numero["940002"]["estoque_compartilhado"] is False


@pytest.mark.asyncio
async def test_flag_compartilhado_ignora_a_cerca_de_tag(
    client: AsyncClient, user_sa: User,
    auth_as: Callable[[User | None], None], pedido_dividido: None,
):
    """O operador cercado só vê o próprio item, mas o aviso considera o pedido
    inteiro — senão quem despacha do SA nunca saberia da divisão."""
    auth_as(user_sa)
    r = await client.get(
        "/api/estoque/pedidos?data_inicio=2026-05-30&data_fim=2026-05-30"
    )
    assert r.status_code == 200, r.text
    rows = [p for p in r.json()["data"] if p["pedido_bling"] == "940001"]
    assert rows, "operador do SA deveria ver o item dele"
    assert all(p["sku"] == "a055.sa" for p in rows)
    assert all(p["estoque_compartilhado"] is True for p in rows)


@pytest.mark.asyncio
async def test_nega_etiqueta_inteira_ao_operador_com_apenas_uma_tag(
    client: AsyncClient, user_sa: User,
    auth_as: Callable[[User | None], None], pedido_dividido: None,
):
    """Só um operador que cobre o pacote inteiro pode baixar sua etiqueta."""
    auth_as(user_sa)
    r = await client.get("/api/estoque/pedidos/940001/etiqueta")
    assert r.status_code == 403, r.text
    assert r.json()["detail"]["pedidos"] == ["940001"]


@pytest.mark.asyncio
async def test_consulta_nao_carimba_primeira_impressao(
    client: AsyncClient, admin_view: User,
    auth_as: Callable[[User | None], None], dois_pedidos: None, db: AsyncSession,
):
    """A aba Notas Fiscais abre a etiqueta só pra conferir (?carimbar=false):
    não pode marcar "primeira impressão" e fazer a coluna ao lado mentir. Pelo
    Controle de Estoque, onde a pessoa imprime de verdade, continua carimbando."""
    auth_as(admin_view)

    r = await client.get("/api/estoque/pedidos/920001/etiqueta?carimbar=false")
    assert r.status_code == 200
    row = (
        await db.execute(
            select(NfEtiquetaArquivo).where(NfEtiquetaArquivo.pedido_bling == "920001")
        )
    ).scalar_one()
    await db.refresh(row)
    assert row.impressa_em is None

    assert (await client.get("/api/estoque/pedidos/920001/etiqueta")).status_code == 200
    await db.refresh(row)
    assert row.impressa_em is not None


# --- Declaração de conteúdo com os itens do pedido no Bling (06/11/2026) ----
#
# Na impressão, a tabela "IDENTIFICAÇÃO DOS BENS" do blob guardado é alinhada
# com os itens ATUAIS do pedido no espelho do Bling (troca feita depois da
# subida). Só a cópia que vai pra impressora muda: o blob fica como está.

# Declaração do anúncio: 1 linha de kit com SKU velho (caso 306622).
_DECL_ANUNCIO = declaracao_upseller(
    [("b026.18.24", ["Kit 2 Malas de Viagem", "18 e 24 Polegadas"], ["M3 Prata"], 1)]
)


def _texto(pdf: bytes) -> str:
    """Texto do PDF inteiro com as quebras de linha viradas espaço (a descrição
    quebra dentro da célula)."""
    import fitz

    return " ".join(" ".join(p.get_text().split()) for p in fitz.open(stream=pdf, filetype="pdf"))


async def _blob_no_banco(db: AsyncSession, pedido: str) -> bytes:
    """A coluna direto do banco (sem expire_all: o User do auth_as é da mesma
    sessão e expirar ele quebra a requisição seguinte)."""
    return (
        await db.execute(
            select(NfEtiquetaArquivo.blob).where(NfEtiquetaArquivo.pedido_bling == pedido)
        )
    ).scalar_one()


@pytest_asyncio.fixture
async def pedido_trocado(db: AsyncSession) -> None:
    """950001: no Bling o kit virou 2 itens (versão viva, bling_id 950011); a
    versão excluída (reimportado) ainda tem o SKU velho e não pode contar.
    950002: pedido fake (de propósito) com a mesma declaração do anúncio."""
    d = date(2026, 6, 2)
    db.add_all([
        BlingOrder(
            bling_id=950010, numero="950001", item_codigo="b036.24",
            item_descricao="Mala Antiga - Roxo", item_quantidade=1,
            item_index=0, situacao="excluido", em_andamento_data=d,
        ),
        BlingOrder(
            bling_id=950011, numero="950001", item_codigo="b026.18",
            item_descricao="Mala Chanfrada M3 tamanho 18 - Prata (DT - PPDT802 - DT01) AVULSO",
            item_quantidade=1, item_index=0, situacao="15", em_andamento_data=d,
        ),
        BlingOrder(
            bling_id=950011, numero="950001", item_codigo="b027.24",
            item_descricao="Mala Chanfrada M3 tamanho 24 - Branca", item_quantidade=2,
            item_index=1, situacao="15", em_andamento_data=d,
        ),
        BlingOrder(
            bling_id=950012, numero="950002", item_codigo="fake.fake",
            item_descricao="Fake CD", item_quantidade=1,
            item_index=0, situacao="15", em_andamento_data=d,
        ),
    ])
    for n in ("950001", "950002"):
        db.add(NfEtiquetaArquivo(
            pedido_bling=n, filename=f"etiqueta_{n}.pdf", content_type="application/pdf",
            size_bytes=len(_DECL_ANUNCIO), blob=_DECL_ANUNCIO,
        ))
    await db.commit()


def _assert_declaracao_do_bling(pdf: bytes) -> None:
    txt = _texto(pdf)
    assert "b026.18" in txt and "b027.24" in txt
    assert "Mala Chanfrada M3 tamanho 18" in txt and "Prata" in txt and "Branca" in txt
    for velho in ("b026.18.24", "b036.24", "Kit 2 Malas", "PPDT802", "AVULSO"):
        assert velho not in txt
    # a tabela continua legível depois do redimensionamento da impressão
    assert ler_declaracao(pdf) == [
        ItemDeclaracao("b026.18", "Mala Chanfrada M3 tamanho 18", "Prata", 1),
        ItemDeclaracao("b027.24", "Mala Chanfrada M3 tamanho 24", "Branca", 2),
    ]
    assert total_declaracao(pdf) == 3


@pytest.mark.asyncio
async def test_serve_declaracao_com_o_item_do_bling_sem_gravar(
    client: AsyncClient, db: AsyncSession, admin_view: User,
    auth_as: Callable[[User | None], None], pedido_trocado: None,
):
    auth_as(admin_view)
    r = await client.get("/api/estoque/pedidos/950001/etiqueta")
    assert r.status_code == 200, r.text
    _assert_declaracao_do_bling(r.content)
    assert _paginas_tamanho(r.content) == [(_ETQ_W, _ETQ_H)] * 2
    assert "Total" in _texto(r.content)
    # o blob guardado NÃO muda (só a cópia impressa)
    assert await _blob_no_banco(db, "950001") == _DECL_ANUNCIO
    # carimbar=false continua só consultando, com a declaração alinhada
    r2 = await client.get("/api/estoque/pedidos/950001/etiqueta?carimbar=false")
    assert r2.status_code == 200
    _assert_declaracao_do_bling(r2.content)


@pytest.mark.asyncio
async def test_lote_declaracao_com_o_item_do_bling_sem_gravar(
    client: AsyncClient, db: AsyncSession, admin_view: User,
    auth_as: Callable[[User | None], None], pedido_trocado: None,
):
    auth_as(admin_view)
    r = await client.post(
        "/api/estoque/pedidos/etiquetas", json={"pedidos": ["950001", "950002"]}
    )
    assert r.status_code == 200, r.text
    assert r.headers["x-etiquetas-total"] == "2"
    import fitz

    doc = fitz.open(stream=r.content, filetype="pdf")
    assert doc.page_count == 4
    primeiro = fitz.open()
    primeiro.insert_pdf(doc, from_page=0, to_page=1)
    _assert_declaracao_do_bling(primeiro.tobytes())
    # o fake mantém a declaração do marketplace
    fake_txt = doc[3].get_text()
    assert "b026.18.24" in fake_txt and "fake" not in fake_txt
    assert await _blob_no_banco(db, "950001") == _DECL_ANUNCIO
    assert await _blob_no_banco(db, "950002") == _DECL_ANUNCIO


@pytest.mark.asyncio
async def test_pedido_fake_mantem_a_declaracao_do_marketplace(
    client: AsyncClient, admin_view: User,
    auth_as: Callable[[User | None], None], pedido_trocado: None,
):
    auth_as(admin_view)
    r = await client.get("/api/estoque/pedidos/950002/etiqueta")
    assert r.status_code == 200, r.text
    txt = _texto(r.content)
    assert "b026.18.24" in txt and "Kit 2 Malas" in txt
    assert "fake" not in txt.lower()


@pytest.mark.asyncio
async def test_operador_com_as_duas_tags_imprime_declaracao_com_todos_os_itens(
    client: AsyncClient, db: AsyncSession, user_sa: User,
    auth_as: Callable[[User | None], None],
):
    """O operador autorizado nos dois armazéns imprime a declaração integral."""
    user_sa.stock_tags = ["sa", "ci"]
    d = date(2026, 6, 3)
    for i, (sku, desc) in enumerate((
        ("a055.sa", "Cadeado TSA - Preto"),
        ("dg053.ci+a001.ci", "Uranyx A17 Pro Max 12.128 - Laranja + Fone"),
    )):
        db.add(BlingOrder(
            bling_id=950021, numero="950021", item_codigo=sku, item_descricao=desc,
            item_quantidade=1, item_index=i, situacao="15", em_andamento_data=d,
        ))
    db.add(NfEtiquetaArquivo(
        pedido_bling="950021", filename="etiqueta_950021.pdf",
        content_type="application/pdf", size_bytes=len(_DECL_ANUNCIO), blob=_DECL_ANUNCIO,
    ))
    await db.commit()
    auth_as(user_sa)
    r = await client.get("/api/estoque/pedidos/950021/etiqueta")
    assert r.status_code == 200, r.text
    assert ler_declaracao(r.content) == [
        ItemDeclaracao("a055.sa", "Cadeado TSA", "Preto", 1),
        ItemDeclaracao("dg053.ci+a001.ci", "Uranyx A17 Pro Max 12.128", "Laranja + Fone", 1),
    ]


async def _consulta_que_aborta(session: AsyncSession, numeros) -> dict:
    """Erro de BANCO de verdade: aborta a transação (sem o savepoint, o
    carimbo `impressa_em` depois daria InFailedSQLTransaction)."""
    from sqlalchemy import text

    await session.execute(text("SELECT 1/0"))
    return {}


async def _consulta_que_levanta(session: AsyncSession, numeros) -> dict:
    raise RuntimeError("consulta dos itens falhou")


async def _impressa_em(db: AsyncSession, pedido: str):
    return (
        await db.execute(
            select(NfEtiquetaArquivo.impressa_em).where(NfEtiquetaArquivo.pedido_bling == pedido)
        )
    ).scalar_one()


@pytest.mark.asyncio
@pytest.mark.parametrize("falha", [_consulta_que_aborta, _consulta_que_levanta])
async def test_impressao_sai_quando_a_busca_dos_itens_falha(
    client: AsyncClient, db: AsyncSession, admin_view: User,
    auth_as: Callable[[User | None], None], pedido_trocado: None,
    monkeypatch: pytest.MonkeyPatch, falha,
):
    """A consulta nova dos itens não derruba a impressão (unitária nem lote):
    falhou = imprime a declaração como está e o carimbo continua valendo."""
    from app.services import nf_etiqueta_itens

    monkeypatch.setattr(nf_etiqueta_itens, "itens_dos_pedidos", falha)
    auth_as(admin_view)
    r = await client.get("/api/estoque/pedidos/950001/etiqueta")
    assert r.status_code == 200, r.text
    assert [i.sku for i in ler_declaracao(r.content)] == ["b026.18.24"]  # a do anúncio
    assert await _impressa_em(db, "950001") is not None
    r = await client.post(
        "/api/estoque/pedidos/etiquetas", json={"pedidos": ["950001", "950002"]}
    )
    assert r.status_code == 200, r.text
    assert r.headers["x-etiquetas-total"] == "2"
    assert await _impressa_em(db, "950002") is not None
    assert await _blob_no_banco(db, "950001") == _DECL_ANUNCIO


# --- Rodapé de picking da Shopee com os itens do Bling (09/11/2026) ---------
#
# Na impressão, o rodapé que já está no blob é realinhado com os itens ATUAIS
# do Bling; etiqueta da Shopee guardada SEM rodapé (subida entre 04/08 e
# 09/11, quando o transform só apagava) ganha um. Só a cópia impressa muda.


def _etiqueta_shopee_antiga() -> bytes:
    """Blob como as subidas de 04/08 a 09/11 deixaram: transformado, sem rodapé."""
    from app.services.nf_etiqueta_transform import transformar_etiqueta
    from tests.declaracao_sintetica import etiqueta_shopee

    return transformar_etiqueta(etiqueta_shopee([("dg054.ci+a001.ci", 1)]))


def _etiqueta_shopee_com_rodape(sku_rodape: str) -> bytes:
    """Blob subido já com a regra nova (rodapé nosso com `sku_rodape`)."""
    from app.services.nf_etiqueta_picking import escrever_picking, ler_picking
    from app.services.nf_etiqueta_transform import transformar_etiqueta
    from tests.declaracao_sintetica import etiqueta_shopee

    raw = etiqueta_shopee([("dg054.ci+a001.ci", 1)], ref="UP2NYY000501")
    novo, st, _ = escrever_picking(
        transformar_etiqueta(raw), [ItemDeclaracao(sku_rodape, "", "", 1)], ler_picking(raw)
    )
    assert st == "ok"
    return novo


async def _seed_shopee(
    db: AsyncSession, dono: User, numero: str, blob: bytes, *,
    plataforma: str | None = "shopee", numeroloja: str = "261107AB12CD34",
    itens: tuple[tuple[str, str, int], ...] = (
        ("dg054.sp+a001.sp", "Uranyx A17 Pro Max 12.128 - Branco + Fone", 1),
    ),
    nf_pdf: bytes | None = None,
) -> None:
    from app.models import StoreInfo

    loja = f"95{numero}"
    if plataforma is not None:
        db.add(StoreInfo(
            user_id=dono.id, platform=plataforma, account_name=f"loja-{numero}",
            bling_store_id=loja,
        ))
    for i, (sku, desc, q) in enumerate(itens):
        db.add(BlingOrder(
            bling_id=int(numero), numero=numero, numeroloja=numeroloja, loja=loja,
            item_codigo=sku, item_descricao=desc, item_quantidade=q, item_index=i,
            situacao="15", em_andamento_data=date(2026, 11, 9),
        ))
    db.add(NfEtiquetaArquivo(
        pedido_bling=numero, filename=f"etiqueta_{numero}.pdf",
        content_type="application/pdf", size_bytes=len(blob), blob=blob,
        nf_pdf=nf_pdf, nf_size_bytes=len(nf_pdf) if nf_pdf else None,
    ))
    await db.commit()


@pytest.mark.asyncio
async def test_impressao_shopee_antiga_ganha_rodape_sem_gravar(
    client: AsyncClient, db: AsyncSession, admin_view: User,
    auth_as: Callable[[User | None], None],
):
    from app.services.nf_etiqueta_picking import ler_picking

    blob = _etiqueta_shopee_antiga()
    assert ler_picking(blob) is None
    await _seed_shopee(db, admin_view, "960001", blob, itens=(
        ("dg054.sp+a001.sp", "Uranyx A17 Pro Max 12.128 - Branco + Fone", 1),
        ("a003.pi", "Fone U9 - Branco", 2),
    ))
    auth_as(admin_view)
    r = await client.get("/api/estoque/pedidos/960001/etiqueta")
    assert r.status_code == 200, r.text
    rodape = ler_picking(r.content)
    assert rodape is not None
    assert rodape.itens == (("dg054.sp+a001.sp", 1), ("a003.pi", 2))
    assert rodape.cabecalho == "SKU: 2; Total Items: 3"  # sem #ref/Deadline (perdidos)
    # a declaração saiu junto com os mesmos itens, e o blob NÃO muda
    assert [i.sku for i in ler_declaracao(r.content)] == ["dg054.sp+a001.sp", "a003.pi"]
    assert await _blob_no_banco(db, "960001") == blob


@pytest.mark.asyncio
async def test_impressao_shopee_pelo_formato_do_numero_quando_a_loja_nao_esta_cadastrada(
    client: AsyncClient, db: AsyncSession, admin_view: User,
    auth_as: Callable[[User | None], None],
):
    from app.services.nf_etiqueta_picking import ler_picking

    await _seed_shopee(db, admin_view, "960002", _etiqueta_shopee_antiga(), plataforma=None)
    auth_as(admin_view)
    r = await client.get("/api/estoque/pedidos/960002/etiqueta")
    assert r.status_code == 200, r.text
    assert ler_picking(r.content).itens == (("dg054.sp+a001.sp", 1),)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("plataforma", "numeroloja"),
    [("ml", "2000012345678901"), (None, "2000012345678901")],
)
async def test_impressao_nao_shopee_nao_cria_rodape(
    client: AsyncClient, db: AsyncSession, admin_view: User,
    auth_as: Callable[[User | None], None], plataforma, numeroloja,
):
    """Loja do ML (ou nº sem formato conhecido): a etiqueta sem rodapé sai
    sem rodapé. (TikTok/Amazon/Carrefour ganham o rodapé livre: 12/11.)"""
    from app.services.nf_etiqueta_picking import ler_picking

    numero = "960003" if plataforma else "960004"
    await _seed_shopee(
        db, admin_view, numero, _etiqueta_shopee_antiga(),
        plataforma=plataforma, numeroloja=numeroloja,
    )
    auth_as(admin_view)
    r = await client.get(f"/api/estoque/pedidos/{numero}/etiqueta")
    assert r.status_code == 200, r.text
    assert ler_picking(r.content) is None
    assert "Total Items" not in _texto(r.content)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("plataforma", "numeroloja"),
    [("tiktok", "579876543210987654"), (None, "702-1234567-1234567")],
)
async def test_impressao_tiktok_amazon_ganham_rodape_livre_sem_gravar(
    client: AsyncClient, db: AsyncSession, admin_view: User,
    auth_as: Callable[[User | None], None], plataforma, numeroloja,
):
    """12/11/2026: TikTok (pela loja) e Amazon (pelo formato do nº) ganham o
    rodapé de picking na faixa em branco do pé, só na cópia impressa."""
    numero = "960012" if plataforma else "960013"
    blob = _etiqueta_shopee_antiga()
    await _seed_shopee(
        db, admin_view, numero, blob, plataforma=plataforma, numeroloja=numeroloja,
    )
    auth_as(admin_view)
    r = await client.get(f"/api/estoque/pedidos/{numero}/etiqueta")
    assert r.status_code == 200, r.text
    texto = _texto(r.content)
    assert "SKU: 1; Total Items: 1" in texto
    assert "dg054.sp+a001.sp" in texto
    assert "Deadline" not in texto
    assert await _blob_no_banco(db, numero) == blob


@pytest.mark.asyncio
async def test_impressao_realinha_o_rodape_com_a_troca_depois_da_subida(
    client: AsyncClient, db: AsyncSession, admin_view: User,
    auth_as: Callable[[User | None], None],
):
    """Subiu com dg054.ci; depois o Bling trocou pra dg054.sp: a cópia
    impressa sai com o SKU novo e mantém o #ref/Deadline; o blob fica."""
    from app.services.nf_etiqueta_picking import ler_picking

    blob = _etiqueta_shopee_com_rodape("dg054.ci+a001.ci")
    await _seed_shopee(db, admin_view, "960005", blob)
    auth_as(admin_view)
    r = await client.get("/api/estoque/pedidos/960005/etiqueta")
    assert r.status_code == 200, r.text
    rodape = ler_picking(r.content)
    assert rodape.itens == (("dg054.sp+a001.sp", 1),)
    assert rodape.ref == "UP2NYY000501" and rodape.deadline == "09/11/2026"
    assert "dg054.ci" not in _texto(r.content)
    assert await _blob_no_banco(db, "960005") == blob


@pytest.mark.asyncio
async def test_impressao_lote_rodape_e_nf_juntada_intocada(
    client: AsyncClient, db: AsyncSession, admin_view: User,
    auth_as: Callable[[User | None], None],
):
    """O lote mantém a NF e aplica o rodapé e os SKUs de cada pedido."""
    import fitz

    from app.services.nf_etiqueta_picking import ler_picking

    nf = _pdf("NOTA FISCAL 1%")
    antiga = _etiqueta_shopee_antiga()
    await _seed_shopee(db, admin_view, "960006", antiga, nf_pdf=nf)
    await _seed_shopee(
        db, admin_view, "960007", antiga, plataforma="tiktok", numeroloja="579876543210987600",
        itens=(("capa.azul", "Capa azul", 2),),
    )
    await _seed_shopee(
        db, admin_view, "960009", antiga, plataforma="ml", numeroloja="2000012345678901"
    )
    auth_as(admin_view)
    r = await client.post(
        "/api/estoque/pedidos/etiquetas", json={"pedidos": ["960006", "960007", "960009"]}
    )
    assert r.status_code == 200, r.text
    doc = fitz.open(stream=r.content, filetype="pdf")
    assert doc.page_count == 7  # duas páginas por pedido e a NF do primeiro
    primeira = fitz.open()
    primeira.insert_pdf(doc, from_page=0, to_page=1)
    assert ler_picking(primeira.tobytes()).itens == (("dg054.sp+a001.sp", 1),)
    assert doc[2].get_text().strip() == "NOTA FISCAL 1%"
    assert (round(doc[2].rect.width, 1), round(doc[2].rect.height, 1)) == (300.0, 442.0)
    segunda = fitz.open()
    segunda.insert_pdf(doc, from_page=3, to_page=4)
    rodape_tiktok = ler_picking(segunda.tobytes())
    assert rodape_tiktok is not None
    assert rodape_tiktok.itens == (("capa.azul", 2),)
    assert rodape_tiktok.deadline is None
    terceira = fitz.open()
    terceira.insert_pdf(doc, from_page=5, to_page=6)
    assert ler_picking(terceira.tobytes()) is None
    assert await _blob_no_banco(db, "960006") == antiga
    assert await _blob_no_banco(db, "960007") == antiga
    assert await _blob_no_banco(db, "960009") == antiga


@pytest.mark.asyncio
async def test_impressao_sai_quando_a_busca_da_plataforma_falha(
    client: AsyncClient, db: AsyncSession, admin_view: User,
    auth_as: Callable[[User | None], None], monkeypatch: pytest.MonkeyPatch,
):
    """A consulta da plataforma nunca derruba a impressão: falhou = a etiqueta
    antiga sai sem rodapé (como antes), o carimbo continua valendo."""
    from app.services import nf_etiqueta_itens
    from app.services.nf_etiqueta_picking import ler_picking

    await _seed_shopee(db, admin_view, "960008", _etiqueta_shopee_antiga())

    class _Quebra:
        def __getattr__(self, _nome):
            raise RuntimeError("store_info indisponível")

    monkeypatch.setattr(nf_etiqueta_itens, "StoreInfo", _Quebra())
    auth_as(admin_view)
    r = await client.get("/api/estoque/pedidos/960008/etiqueta")
    assert r.status_code == 200, r.text
    assert ler_picking(r.content) is None
    assert [i.sku for i in ler_declaracao(r.content)] == ["dg054.sp+a001.sp"]
    assert await _impressa_em(db, "960008") is not None


@pytest.mark.asyncio
async def test_impressao_shopee_que_nunca_teve_rodape_continua_sem(
    client: AsyncClient, db: AsyncSession, admin_view: User,
    auth_as: Callable[[User | None], None],
):
    """Layout da Shopee que o Upseller imprime SEM rodapé (DANFE no pé, PAC):
    o transform não apagou nada ali e a impressão não inventa rodapé."""
    from app.services.nf_etiqueta_picking import ler_picking
    from app.services.nf_etiqueta_transform import transformar_etiqueta
    from tests.declaracao_sintetica import etiqueta_shopee

    blob = transformar_etiqueta(etiqueta_shopee(None))
    await _seed_shopee(db, admin_view, "960009", blob)
    auth_as(admin_view)
    r = await client.get("/api/estoque/pedidos/960009/etiqueta")
    assert r.status_code == 200, r.text
    assert ler_picking(r.content) is None
    assert "Total Items" not in _texto(r.content)
    assert [i.sku for i in ler_declaracao(r.content)] == ["dg054.sp+a001.sp"]
    assert await _blob_no_banco(db, "960009") == blob


@pytest.mark.asyncio
async def test_impressao_bling_inverteu_a_ordem_rodape_na_ordem_da_declaracao(
    client: AsyncClient, db: AsyncSession, admin_view: User,
    auth_as: Callable[[User | None], None],
):
    """Subiu com [A, B]; depois o Bling inverteu pra [B, A]. A declaração não
    reescreve (só a ordem mudou) e o rodapé também não: o '1.'/'2.' do
    rodapé bate com o Nº da tabela no papel impresso."""
    from app.services.nf_etiqueta_declaracao import formatar_item, reescrever_declaracao
    from app.services.nf_etiqueta_picking import escrever_picking, ler_picking
    from app.services.nf_etiqueta_transform import transformar_etiqueta
    from tests.declaracao_sintetica import etiqueta_shopee

    a = ("dg062.pi+a003.pi", "Uranyx A17 Pro Max 12.128 - Branco + Fone", 1)
    b = ("b005.8", "Mala Chanfrada M3 tamanho 18 - Prata", 2)
    itens = [formatar_item(*a), formatar_item(*b)]
    raw = etiqueta_shopee([("dg062.pi+a003.pi", 1)], ref="UP2NYY000510")
    t, st_d, _ = reescrever_declaracao(transformar_etiqueta(raw), itens)
    blob, st, _ = escrever_picking(t, itens, ler_picking(raw))
    assert (st_d, st) == ("ok", "ok")
    await _seed_shopee(db, admin_view, "960010", blob, itens=(b, a))  # Bling: [B, A]
    auth_as(admin_view)
    r = await client.get("/api/estoque/pedidos/960010/etiqueta")
    assert r.status_code == 200, r.text
    decl = [(i.sku, i.quantidade) for i in ler_declaracao(r.content)]
    rodape = ler_picking(r.content)
    assert decl == list(rodape.itens) == [("dg062.pi+a003.pi", 1), ("b005.8", 2)]
    assert rodape.ref == "UP2NYY000510"
    assert await _blob_no_banco(db, "960010") == blob


def test_impressao_nao_shopee_sem_rodape_nem_tenta_escrever(monkeypatch: pytest.MonkeyPatch):
    """ML/Temu (sem rodapé, não é Shopee nem plataforma do rodapé livre): sai
    na hora, sem ler a página de novo — a impressão em lote roda dentro do
    endpoint async."""
    from app.routers import estoque as estoque_router
    from app.services.nf_etiqueta_transform import transformar_etiqueta
    from tests.declaracao_sintetica import sem_declaracao

    def _nao_chame(*_a, **_k):
        raise AssertionError("escrever_picking não devia rodar")

    monkeypatch.setattr(estoque_router, "escrever_picking", _nao_chame)
    monkeypatch.setattr(estoque_router, "escrever_picking_livre", _nao_chame)
    blob = transformar_etiqueta(sem_declaracao())
    itens = [ItemDeclaracao("b027.24", "Mala", "Branca", 1)]
    assert estoque_router._picking_para_impressao(blob, "960011", itens, shopee=False) is blob
