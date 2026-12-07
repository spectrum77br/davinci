"""M-557 (Harry 06/12/2026, pedido do dono, regra 18): Cadastros › Legendas exclui várias
variações de uma vez, com a peça comum da M-550 (services/excluir_varios).

POST /api/marketing/legendas/excluir-varios recebe os ids marcados E a marca da tela. Em cada id:
é variação DESSA marca (de outra marca ou que não existe: recusada), não é o padrão da marca ("o
padrão não sai por aqui") e, passando, é a MESMA exclusão do DELETE de hoje (a mesma permissão,
`edit` de Criativos; os mesmos efeitos: a postagem fica com o texto e perde só o vínculo). Não é
tudo ou nada; o recusado volta com o motivo; até 1.000 de uma vez; sem "só conferir". O
Histórico registra pelo gatilho, como no DELETE de hoje. O DELETE de hoje continua.

Só linhas criadas aqui, num banco de teste; nada de legenda real.
"""

from __future__ import annotations

import uuid
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import (
    HistoricoAlteracao,
    Marca,
    MarketingCreative,
    MarketingCreativeFile,
    MarketingLegendaModelo,
    MarketingPostagem,
    Product,
    User,
    UserRole,
)
from app.security.jwt import issue_session_token

pytestmark = pytest.mark.asyncio

API = "/api/marketing/legendas"
LOTE = f"{API}/excluir-varios"
LIMITE = "Mais de 1.000 de uma vez. Marque menos e tente de novo."
SUMIU = "Essa variação não existe mais."
OUTRA_MARCA = "É de outra marca."
PADRAO = "O padrão não sai por aqui: abra o padrão da marca para excluir."


@pytest.fixture(scope="module", autouse=True)
def _monta_router():
    """Os routers de Marketing só entram com `enable_marketing` (desligado no teste)."""
    from app.main import app
    from app.routers import marketing_legendas

    if not any(getattr(r, "path", "").startswith(API) for r in app.routes):
        app.include_router(marketing_legendas.router)


@pytest.fixture(autouse=True)
async def _limpa(db: AsyncSession):
    yield
    for tabela in (MarketingLegendaModelo, MarketingCreative):
        for linha in (await db.execute(select(tabela))).scalars().all():
            await db.delete(linha)
    await db.commit()


# ─────────────────────────────────────────────── sementes (todas "TESTE")


async def _marca(db: AsyncSession, nome: str) -> Marca:
    m = Marca(nome=nome, slug=f"{nome.lower().replace(' ', '-')}-{uuid.uuid4().hex[:6]}")
    db.add(m)
    await db.commit()
    await db.refresh(m)
    return m


async def _produto(db: AsyncSession, user: User, nome: str = "TESTE Cafeteira") -> Product:
    p = Product(
        user_id=user.id, sku=f"teste-{uuid.uuid4().hex[:8]}", name=nome, stock=0, min_stock=0
    )
    db.add(p)
    await db.commit()
    await db.refresh(p)
    return p


async def _legenda(
    db: AsyncSession, marca: Marca, texto: str, produto: Product | None = None
) -> str:
    m = MarketingLegendaModelo(
        marca_id=marca.id, product_id=produto.id if produto else None, texto=texto
    )
    db.add(m)
    await db.commit()
    await db.refresh(m)
    return str(m.id)


async def _existe(db: AsyncSession, id_: str) -> bool:
    q = (
        select(func.count())
        .select_from(MarketingLegendaModelo)
        .where(MarketingLegendaModelo.id == UUID(id_))
    )
    return bool((await db.execute(q)).scalar_one())


async def _quem_edita(make_user, auth_as) -> User:
    """Quem edita Criativos (não é administrador): a permissão de hoje do DELETE."""
    u = await make_user(
        role=UserRole.USER, permissions={"marketing_criativos": {"view": True, "edit": True}}
    )
    auth_as(u)
    return u


def _motivos(r) -> dict[str, tuple[str, str]]:
    return {x["id"]: (x["nome"], x["motivo"]) for x in r.json()["recusados"]}


# ─────────────────────────────────────────────── o lote


async def test_validas_saem_e_as_recusadas_voltam_com_o_motivo(
    client: AsyncClient, db: AsyncSession, make_user, auth_as
):
    """(d) Duas variações da marca saem; o padrão, a de outra marca, a que não existe e o id torto
    voltam recusados com o motivo, e ficam no banco. A recusa de uma não para as outras."""
    eu = await _quem_edita(make_user, auth_as)
    marca = await _marca(db, "TESTE Marca")
    outra = await _marca(db, "TESTE Outra")
    produto = await _produto(db, eu)
    v1 = await _legenda(db, marca, "TESTE 1 {{ produto }} na {{ marca }}", produto)
    v2 = await _legenda(db, marca, "TESTE 2", produto)
    padrao = await _legenda(db, marca, "TESTE padrão da marca")
    de_outra = await _legenda(db, outra, "TESTE de outra marca", produto)
    sumida = str(uuid.uuid4())

    r = await client.post(
        LOTE,
        json={
            "marca_id": str(marca.id),
            "ids": [padrao, v1, sumida, de_outra, "nao-e-id", v2],
        },
    )
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["excluidos"] == [v1, v2]
    assert corpo["notas"] == []
    assert _motivos(r) == {
        padrao: ("TESTE padrão da marca", PADRAO),
        sumida: (sumida, SUMIU),
        de_outra: ("TESTE de outra marca", OUTRA_MARCA),
        "nao-e-id": ("nao-e-id", SUMIU),
    }
    assert not await _existe(db, v1)
    assert not await _existe(db, v2)
    assert await _existe(db, padrao), "o padrão fica"
    assert await _existe(db, de_outra), "a de outra marca fica"


async def test_lote_com_as_tres_so_a_variacao_sai(
    client: AsyncClient, db: AsyncSession, make_user, auth_as
):
    """(h) Variação TESTE, padrão TESTE e variação TESTE de outra marca: só a variação sai; as
    outras duas são recusadas com o motivo."""
    eu = await _quem_edita(make_user, auth_as)
    marca = await _marca(db, "TESTE 12paxion")
    outra = await _marca(db, "TESTE Outra")
    produto = await _produto(db, eu)
    variacao = await _legenda(db, marca, "TESTE variação", produto)
    padrao = await _legenda(db, marca, "TESTE padrão")
    de_outra = await _legenda(db, outra, "TESTE variação de outra marca", produto)

    r = await client.post(
        LOTE, json={"marca_id": str(marca.id), "ids": [variacao, padrao, de_outra]}
    )
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == [variacao]
    assert _motivos(r) == {
        padrao: ("TESTE padrão", PADRAO),
        de_outra: ("TESTE variação de outra marca", OUTRA_MARCA),
    }
    assert not await _existe(db, variacao)
    assert await _existe(db, padrao)
    assert await _existe(db, de_outra)


async def test_a_marca_e_a_da_tela_nao_a_da_variacao(
    client: AsyncClient, db: AsyncSession, make_user, auth_as
):
    """Mandando a outra marca, a variação dela sai e a da primeira é que vira "outra marca"."""
    eu = await _quem_edita(make_user, auth_as)
    marca = await _marca(db, "TESTE Marca")
    outra = await _marca(db, "TESTE Outra")
    produto = await _produto(db, eu)
    da_marca = await _legenda(db, marca, "TESTE da marca", produto)
    de_outra = await _legenda(db, outra, "TESTE da outra", produto)

    r = await client.post(LOTE, json={"marca_id": str(outra.id), "ids": [da_marca, de_outra]})
    assert r.json()["excluidos"] == [de_outra]
    assert _motivos(r) == {da_marca: ("TESTE da marca", OUTRA_MARCA)}
    assert await _existe(db, da_marca)


async def test_nome_e_o_texto_ate_60_letras(
    client: AsyncClient, db: AsyncSession, make_user, auth_as
):
    """O nome do recusado é o texto da variação numa linha, até 60 letras."""
    await _quem_edita(make_user, auth_as)
    marca = await _marca(db, "TESTE Marca")
    longo = "TESTE " + "palavra " * 20
    padrao = await _legenda(db, marca, f"{longo}\n\nfim")
    r = await client.post(LOTE, json={"marca_id": str(marca.id), "ids": [padrao]})
    nome = r.json()["recusados"][0]["nome"]
    assert nome == " ".join(longo.split())[:60] + "…"
    assert "\n" not in nome


async def test_os_efeitos_sao_os_do_delete_de_hoje(
    client: AsyncClient, db: AsyncSession, make_user, auth_as
):
    """A postagem que usou a variação fica, com o texto publicado; perde só o vínculo (SET NULL),
    como no DELETE de um item."""
    eu = await _quem_edita(make_user, auth_as)
    marca = await _marca(db, "TESTE Marca")
    produto = await _produto(db, eu)
    variacao = await _legenda(db, marca, "TESTE usada num post", produto)
    c = MarketingCreative(modelo="TESTE video", marca=marca.slug, marca_id=marca.id, aprovado=True)
    db.add(c)
    await db.flush()
    f = MarketingCreativeFile(
        creative_id=c.id, file_name="v.mp4", file_mime="video/mp4", file_rel=f"c/{c.id}/v.mp4"
    )
    db.add(f)
    await db.flush()
    post = MarketingPostagem(
        creative_id=c.id,
        file_id=f.id,
        plataforma="instagram",
        legenda="TESTE usada num post (publicada)",
        legenda_modelo_id=UUID(variacao),
    )
    db.add(post)
    await db.commit()
    post_id = post.id

    r = await client.post(LOTE, json={"marca_id": str(marca.id), "ids": [variacao]})
    assert r.json()["excluidos"] == [variacao]
    p = (
        await db.execute(
            select(MarketingPostagem)
            .where(MarketingPostagem.id == post_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert p.legenda == "TESTE usada num post (publicada)", "o texto publicado fica"
    assert p.legenda_modelo_id is None


# ─────────────────────────────────────────────── as regras da peça


async def test_acima_de_mil_recusa_todas_sem_apagar(
    client: AsyncClient, db: AsyncSession, make_user, auth_as
):
    """(e) 1.001 ids: todos recusados, nenhum apagado (nem a variação que existe)."""
    eu = await _quem_edita(make_user, auth_as)
    marca = await _marca(db, "TESTE Marca")
    produto = await _produto(db, eu)
    variacao = await _legenda(db, marca, "TESTE 1", produto)
    ids = [variacao] + [str(uuid.uuid4()) for _ in range(1000)]
    r = await client.post(LOTE, json={"marca_id": str(marca.id), "ids": ids})
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == []
    assert len(r.json()["recusados"]) == 1001
    assert {x["motivo"] for x in r.json()["recusados"]} == {LIMITE}
    assert await _existe(db, variacao)


async def test_mil_de_uma_vez_passa(client: AsyncClient, db: AsyncSession, make_user, auth_as):
    """1.000 é o limite e ainda vale: a variação sai, os 999 que não existem são recusados."""
    eu = await _quem_edita(make_user, auth_as)
    marca = await _marca(db, "TESTE Marca")
    produto = await _produto(db, eu)
    variacao = await _legenda(db, marca, "TESTE 1", produto)
    ids = [variacao] + [str(uuid.uuid4()) for _ in range(999)]
    r = await client.post(LOTE, json={"marca_id": str(marca.id), "ids": ids})
    assert r.json()["excluidos"] == [variacao]
    assert {x["motivo"] for x in r.json()["recusados"]} == {SUMIU}


async def test_so_conferir_nao_apaga(client: AsyncClient, db: AsyncSession, make_user, auth_as):
    """A janela não tem detalhe por item: o "só conferir" é recusado e nada sai."""
    eu = await _quem_edita(make_user, auth_as)
    marca = await _marca(db, "TESTE Marca")
    produto = await _produto(db, eu)
    variacao = await _legenda(db, marca, "TESTE 1", produto)
    r = await client.post(
        LOTE, json={"marca_id": str(marca.id), "ids": [variacao], "so_conferir": True}
    )
    assert r.status_code == 400
    assert await _existe(db, variacao)


async def test_sem_a_marca_recusa(client: AsyncClient, db: AsyncSession, make_user, auth_as):
    """A marca é obrigatória: sem ela, nada sai."""
    eu = await _quem_edita(make_user, auth_as)
    marca = await _marca(db, "TESTE Marca")
    produto = await _produto(db, eu)
    variacao = await _legenda(db, marca, "TESTE 1", produto)
    r = await client.post(LOTE, json={"ids": [variacao]})
    assert r.status_code == 422
    assert await _existe(db, variacao)


@pytest.mark.parametrize(
    "permissoes",
    [{}, {"marketing_criativos": {"view": True}}],
    ids=["sem_criativos", "so_ver"],
)
async def test_sem_permissao_de_editar_recusa(
    client: AsyncClient, db: AsyncSession, make_user, auth_as, permissoes: dict
):
    """(g) A permissão de hoje do DELETE (`edit` de Criativos): sem ela, 403 e nada sai."""
    dono = await make_user(role=UserRole.ADMIN)
    marca = await _marca(db, "TESTE Marca")
    produto = await _produto(db, dono)
    variacao = await _legenda(db, marca, "TESTE 1", produto)
    auth_as(await make_user(role=UserRole.USER, permissions=permissoes))
    r = await client.post(LOTE, json={"marca_id": str(marca.id), "ids": [variacao]})
    assert r.status_code == 403
    assert r.json()["detail"]["code"] == "forbidden"
    # O DELETE de hoje recusa do mesmo jeito.
    assert (await client.delete(f"{API}/{variacao}")).status_code == 403
    assert await _existe(db, variacao)


async def test_administrador_exclui(client: AsyncClient, db: AsyncSession, make_user, auth_as):
    """O administrador (que hoje exclui pelo DELETE) também exclui pelo lote."""
    adm = await make_user(role=UserRole.ADMIN)
    auth_as(adm)
    marca = await _marca(db, "TESTE Marca")
    produto = await _produto(db, adm)
    variacao = await _legenda(db, marca, "TESTE 1", produto)
    r = await client.post(LOTE, json={"marca_id": str(marca.id), "ids": [variacao]})
    assert r.json()["excluidos"] == [variacao]


async def test_delete_de_hoje_continua(client: AsyncClient, db: AsyncSession, make_user, auth_as):
    """O DELETE de um item continua igual: apaga a variação e também o padrão da marca (é por
    ele que a edição do padrão exclui)."""
    eu = await _quem_edita(make_user, auth_as)
    marca = await _marca(db, "TESTE Marca")
    produto = await _produto(db, eu)
    variacao = await _legenda(db, marca, "TESTE 1", produto)
    padrao = await _legenda(db, marca, "TESTE padrão")
    for id_ in (variacao, padrao):
        r = await client.delete(f"{API}/{id_}")
        assert (r.status_code, r.json()) == (200, {"status": "deleted"})
        assert not await _existe(db, id_)
    r = await client.delete(f"{API}/{variacao}")
    assert (r.status_code, r.json()["detail"]["code"]) == (404, "legenda_modelo_not_found")


# ─────────────────────────────────────────────── Histórico: como o DELETE de hoje


def _logar(client: AsyncClient, user: User) -> None:
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


async def _apagados(db: AsyncSession) -> dict[str, object]:
    q = (
        select(HistoricoAlteracao)
        .where(
            HistoricoAlteracao.tabela == "marketing_legenda_modelos",
            HistoricoAlteracao.operacao == "D",
        )
        .execution_options(populate_existing=True)
    )
    return {x.registro_id: x.ator_id for x in (await db.execute(q)).scalars()}


async def test_historico_registra_como_o_delete_de_hoje(
    client: AsyncClient, db: AsyncSession, make_user
):
    """O DELETE de hoje registra a exclusão (o gatilho do banco, com quem fez). O lote registra
    cada uma que saiu do mesmo jeito, e nada das recusadas."""
    eu = await make_user(
        role=UserRole.USER, permissions={"marketing_criativos": {"view": True, "edit": True}}
    )
    _logar(client, eu)
    marca = await _marca(db, "TESTE Marca")
    produto = await _produto(db, eu)
    uma = await _legenda(db, marca, "TESTE pelo DELETE", produto)
    a = await _legenda(db, marca, "TESTE 1", produto)
    b = await _legenda(db, marca, "TESTE 2", produto)
    padrao = await _legenda(db, marca, "TESTE padrão")

    assert (await client.delete(f"{API}/{uma}")).status_code == 200
    assert (await _apagados(db)).get(uma) == eu.id, "o DELETE de hoje registra"

    r = await client.post(LOTE, json={"marca_id": str(marca.id), "ids": [a, padrao, b]})
    assert r.json()["excluidos"] == [a, b]
    depois = await _apagados(db)
    assert depois.get(a) == eu.id
    assert depois.get(b) == eu.id
    assert padrao not in depois, "a recusada não registra exclusão"
