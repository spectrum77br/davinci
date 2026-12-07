"""M-561 (Harry 06/12/2026, pedido do dono, regra 18): Marketing › Roteiros e Personagens
excluem vários de uma vez, com a peça comum da M-550 (services/excluir_varios).

POST /api/marketing/roteiros/excluir-varios e /api/marketing/personagens/excluir-varios: cada id
passa pela MESMA exclusão do DELETE de um só de hoje (a permissão `edit` de Criativos, o recorte
por equipe, a trava das versões de agência) e com os mesmos efeitos; não é tudo ou nada; o
recusado volta com a frase que a tela já mostrava; até 1.000 de uma vez; sem "só conferir" (a
janela não tem detalhe por item). O Histórico registra pelo gatilho, como no DELETE de hoje.

Só linhas criadas aqui; os arquivos vão para uma pasta temporária.
"""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import (
    HistoricoAlteracao,
    MarketingCreative,
    MarketingPersonagem,
    MarketingPersonagemArquivo,
    MarketingRoteiro,
    MarketingRoteiroPersonagem,
    UserRole,
)
from app.security.jwt import issue_session_token

PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 200
MP3 = b"ID3\x03\x00\x00\x00" + b"\x00" * 400
R = "/api/marketing/roteiros"
P = "/api/marketing/personagens"
LOTE_R = f"{R}/excluir-varios"
LOTE_P = f"{P}/excluir-varios"
LIMITE = "Mais de 1.000 de uma vez. Marque menos e tente de novo."


@pytest.fixture(autouse=True)
def _uploads(monkeypatch, tmp_path):
    """As referências, as fotos e as vozes vão para uma pasta do teste."""
    monkeypatch.setattr(get_settings(), "uploads_dir", str(tmp_path))
    return tmp_path


@pytest.fixture
async def admin(make_user, auth_as):
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    return u


async def _roteiro(client: AsyncClient, titulo: str, **extra) -> dict:
    r = await client.post(R, json={"titulo": titulo, **extra})
    assert r.status_code == 200, r.text
    return r.json()


async def _com_referencia(client: AsyncClient, rot: dict) -> None:
    r = await client.post(
        f"{R}/{rot['id']}/referencia", files={"files": ("p.png", PNG, "image/png")}
    )
    assert r.status_code == 200, r.text


async def _personagem(client: AsyncClient, nome: str) -> dict:
    r = await client.post(P, json={"nome": nome})
    assert r.status_code == 200, r.text
    return r.json()


async def _com_foto_e_voz(client: AsyncClient, p: dict) -> None:
    foto = await client.post(
        f"{P}/{p['id']}/arquivo", files={"files": ("rosto.png", PNG, "image/png")}
    )
    assert foto.status_code == 200, foto.text
    voz = await client.post(
        f"{P}/{p['id']}/arquivo?tipo=voz", files={"files": ("voz.mp3", MP3, "audio/mpeg")}
    )
    assert voz.status_code == 200, voz.text


async def _criar(client: AsyncClient, rota: str) -> dict:
    """Um roteiro ou um personagem de teste, conforme a rota de lote."""
    if rota == LOTE_R:
        return await _roteiro(client, "ZZTESTE-0612-1")
    return await _personagem(client, "ZZTESTE-0612-P")


async def _existe(db: AsyncSession, modelo, id_: str) -> bool:
    q = select(func.count()).select_from(modelo).where(modelo.id == UUID(id_))
    return bool((await db.execute(q)).scalar_one())


async def _versao_de(db: AsyncSession, ideia: dict, versao: dict) -> None:
    linha = await db.get(MarketingRoteiro, UUID(versao["id"]))
    linha.origem_id = UUID(ideia["id"])
    await db.commit()


# ─────────────── roteiros ───────────────


async def test_roteiros_validos_saem_e_o_recusado_volta_com_o_motivo(
    client: AsyncClient, db: AsyncSession, admin, _uploads
):
    """(d) 2 que passam, 1 com versão de agência (a trava de hoje) e 1 que não existe mais:
    "2 excluídos" e os recusados com a frase de hoje; os efeitos de hoje nos que saíram."""
    a = await _roteiro(client, "ZZTESTE-0612-1")
    b = await _roteiro(client, "ZZTESTE-0612-2")
    ideia = await _roteiro(client, "ZZTESTE-0612-ideia")
    versao = await _roteiro(client, "ZZTESTE-0612-ideia")
    await _versao_de(db, ideia, versao)
    await _com_referencia(client, a)
    await _com_referencia(client, ideia)
    criativo = (await client.post("/api/marketing/creatives", json={"modelo": "video 30s"})).json()
    await client.patch(f"/api/marketing/creatives/{criativo['id']}", json={"roteiro_id": a["id"]})
    sumido = str(uuid4())

    r = await client.post(LOTE_R, json={"ids": [a["id"], ideia["id"], b["id"], sumido]})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["excluidos"] == [a["id"], b["id"]]
    motivos = {x["id"]: (x["nome"], x["motivo"]) for x in d["recusados"]}
    assert motivos == {
        ideia["id"]: (
            "ZZTESTE-0612-ideia",
            "1 versão(ões) de agência saíram deste roteiro. "
            "Apague as versões primeiro, ou deixe a ideia no lugar.",
        ),
        sumido: (sumido, "Esse roteiro não existe mais."),
    }
    # Os que saíram: fora do banco e sem a pasta das referências; o criativo fica (SET NULL).
    assert not await _existe(db, MarketingRoteiro, a["id"])
    assert not await _existe(db, MarketingRoteiro, b["id"])
    assert not (_uploads / "roteiro_refs" / a["id"]).exists()
    c = (
        await db.execute(
            select(MarketingCreative)
            .where(MarketingCreative.id == UUID(criativo["id"]))
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert c.roteiro_id is None, "o criativo ligado continua, sem o roteiro"
    # O recusado fica inteiro: no banco, com a versão e com a referência no disco.
    assert await _existe(db, MarketingRoteiro, ideia["id"])
    assert await _existe(db, MarketingRoteiro, versao["id"])
    assert (_uploads / "roteiro_refs" / ideia["id"]).exists()


async def test_versao_antes_da_ideia_no_mesmo_lote_sai_como_hoje(
    client: AsyncClient, db: AsyncSession, admin
):
    """Cada item é conferido na hora dele, como dois DELETE seguidos: a versão que sai antes
    destrava a ideia (a lista mostra a versão, mais nova, em cima); na ordem contrária, a ideia
    volta recusada e a versão sai."""
    ideia = await _roteiro(client, "ZZTESTE-0612-ideia")
    versao = await _roteiro(client, "ZZTESTE-0612-ideia")
    await _versao_de(db, ideia, versao)
    r = await client.post(LOTE_R, json={"ids": [versao["id"], ideia["id"]]})
    assert r.json()["excluidos"] == [versao["id"], ideia["id"]]
    assert r.json()["recusados"] == []

    ideia = await _roteiro(client, "ZZTESTE-0612-ideia2")
    versao = await _roteiro(client, "ZZTESTE-0612-ideia2")
    await _versao_de(db, ideia, versao)
    r = await client.post(LOTE_R, json={"ids": [ideia["id"], versao["id"]]})
    assert r.json()["excluidos"] == [versao["id"]]
    assert [x["id"] for x in r.json()["recusados"]] == [ideia["id"]]


async def test_roteiro_leva_so_o_que_o_delete_de_hoje_leva(
    client: AsyncClient, db: AsyncSession, admin
):
    """O personagem ligado ao roteiro continua (sai só o elo)."""
    rot = await _roteiro(client, "ZZTESTE-0612-1")
    p = await _personagem(client, "ZZTESTE-0612-P")
    await client.post(f"{R}/{rot['id']}/personagem", json={"personagem_id": p["id"]})
    r = await client.post(LOTE_R, json={"ids": [rot["id"]]})
    assert r.json()["excluidos"] == [rot["id"]]
    assert await _existe(db, MarketingPersonagem, p["id"])
    elos = select(func.count()).select_from(MarketingRoteiroPersonagem)
    assert (await db.execute(elos)).scalar_one() == 0


async def test_roteiro_de_outra_equipe_e_recusado_como_no_delete(
    client: AsyncClient, db: AsyncSession, make_user, auth_as
):
    """O recorte por equipe de hoje, item por item: quem é da alpha exclui o da alpha e o de
    todos; o da beta volta recusado com a frase de hoje (sem o título, que ele nem enxerga)."""
    dono = await make_user(role=UserRole.ADMIN)
    auth_as(dono)
    da_alpha = await _roteiro(client, "ZZTESTE-alpha", equipe_destino="alpha")
    da_beta = await _roteiro(client, "ZZTESTE-beta", equipe_destino="beta")
    de_todos = await _roteiro(client, "ZZTESTE-todos")

    restrito = await make_user(
        role=UserRole.USER, permissions={"marketing_criativos": {"view": True, "edit": True}}
    )
    restrito.marketing_teams = ["alpha"]
    await db.commit()
    auth_as(restrito)

    # O DELETE de hoje recusa o da beta...
    um = await client.delete(f"{R}/{da_beta['id']}")
    assert (um.status_code, um.json()["detail"]["code"]) == (403, "fora_da_sua_equipe")
    # ... e o lote também, no mesmo item.
    r = await client.post(LOTE_R, json={"ids": [da_alpha["id"], da_beta["id"], de_todos["id"]]})
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == [da_alpha["id"], de_todos["id"]]
    assert r.json()["recusados"] == [
        {
            "id": da_beta["id"],
            "nome": da_beta["id"],
            "motivo": "Esse roteiro é de outra equipe de marketing.",
        }
    ]
    assert await _existe(db, MarketingRoteiro, da_beta["id"])


# ─────────────── personagens ───────────────


async def test_personagens_saem_com_so_o_que_o_delete_de_hoje_leva(
    client: AsyncClient, db: AsyncSession, admin, _uploads
):
    """Sai junto só: as fotos e a voz dele (registro e pasta) e o elo com os roteiros; o roteiro
    fica, o pedido de personagem fica (sem o apontador); o outro personagem fica intacto."""
    from app.models.marketing_personagem_requisicao import MarketingPersonagemRequisicao

    p1 = await _personagem(client, "ZZTESTE-0612-P")
    p2 = await _personagem(client, "ZZTESTE-0612-P2")
    fica = await _personagem(client, "ZZTESTE-0612-fica")
    for p in (p1, fica):
        await _com_foto_e_voz(client, p)
    rot = await _roteiro(client, "ZZTESTE-0612-1")
    await client.post(f"{R}/{rot['id']}/personagem", json={"personagem_id": p1["id"]})
    await client.post(f"{R}/{rot['id']}/personagem", json={"personagem_id": fica["id"]})
    pedido = MarketingPersonagemRequisicao(
        nome="ZZTESTE pedido",
        origem_imagem="gerada",
        origem_voz="licenciada",
        equipe="alpha",
        status="aprovada",
        personagem_id=UUID(p1["id"]),
    )
    db.add(pedido)
    await db.commit()
    sumido = str(uuid4())

    r = await client.post(LOTE_P, json={"ids": [p1["id"], sumido, p2["id"]]})
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == [p1["id"], p2["id"]]
    assert r.json()["recusados"] == [
        {"id": sumido, "nome": sumido, "motivo": "Esse personagem não existe mais."}
    ]

    assert not await _existe(db, MarketingPersonagem, p1["id"])
    assert not await _existe(db, MarketingPersonagem, p2["id"])
    arquivos = select(MarketingPersonagemArquivo.personagem_id)
    assert {str(x) for x in (await db.execute(arquivos)).scalars()} == {fica["id"]}
    assert not (_uploads / "personagens" / p1["id"]).exists()
    assert (_uploads / "personagens" / fica["id"]).exists(), "a pasta do outro fica"
    # O roteiro fica, só com o personagem que não saiu.
    lista = (await client.get(R)).json()
    assert [x["nome"] for x in next(x for x in lista if x["id"] == rot["id"])["personagens"]] == [
        "ZZTESTE-0612-fica"
    ]
    await db.refresh(pedido)
    assert pedido.personagem_id is None, "o pedido fica, sem o apontador"


# ─────────────── as regras da peça ───────────────


@pytest.mark.parametrize("rota", [LOTE_R, LOTE_P])
async def test_acima_de_mil_recusa_todos_sem_apagar(
    client: AsyncClient, db: AsyncSession, admin, rota: str
):
    """(e) 1.001 ids: todos recusados, nenhum apagado (nem o que existe)."""
    criado = await _criar(client, rota)
    ids = [criado["id"]] + [str(uuid4()) for _ in range(1000)]
    r = await client.post(rota, json={"ids": ids})
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == []
    assert len(r.json()["recusados"]) == 1001
    assert {x["motivo"] for x in r.json()["recusados"]} == {LIMITE}
    modelo = MarketingRoteiro if rota == LOTE_R else MarketingPersonagem
    assert await _existe(db, modelo, criado["id"])


@pytest.mark.parametrize("rota", [LOTE_R, LOTE_P])
async def test_so_conferir_nao_apaga(client: AsyncClient, db: AsyncSession, admin, rota: str):
    """A janela não tem detalhe por item; o "só conferir" é recusado sem apagar nada."""
    criado = await _criar(client, rota)
    r = await client.post(rota, json={"ids": [criado["id"]], "so_conferir": True})
    assert r.status_code == 400
    modelo = MarketingRoteiro if rota == LOTE_R else MarketingPersonagem
    assert await _existe(db, modelo, criado["id"])


@pytest.mark.parametrize(
    "permissoes",
    [{}, {"marketing_criativos": {"view": True}}],
    ids=["sem_criativos", "so_ver"],
)
@pytest.mark.parametrize("rota", [LOTE_R, LOTE_P])
async def test_sem_permissao_de_editar_recusa(
    client: AsyncClient, db: AsyncSession, make_user, auth_as, rota: str, permissoes: dict
):
    """(g) A permissão de hoje do DELETE (`edit` de Criativos): sem ela, 403 e nada sai."""
    dono = await make_user(role=UserRole.ADMIN)
    auth_as(dono)
    criado = await _criar(client, rota)
    alguem = await make_user(role=UserRole.USER, permissions=permissoes)
    auth_as(alguem)
    r = await client.post(rota, json={"ids": [criado["id"]]})
    assert r.status_code == 403
    assert r.json()["detail"]["code"] == "forbidden"
    modelo = MarketingRoteiro if rota == LOTE_R else MarketingPersonagem
    assert await _existe(db, modelo, criado["id"])


@pytest.mark.parametrize("rota", [LOTE_R, LOTE_P])
async def test_nao_administrador_que_edita_exclui(
    client: AsyncClient, db: AsyncSession, make_user, auth_as, rota: str
):
    """(i) "Só administrador" não entra: quem edita Criativos hoje exclui pelo lote."""
    quem = await make_user(
        role=UserRole.USER, permissions={"marketing_criativos": {"view": True, "edit": True}}
    )
    auth_as(quem)
    criado = await _criar(client, rota)
    r = await client.post(rota, json={"ids": [criado["id"]]})
    assert r.json()["excluidos"] == [criado["id"]]


# ─────────────── Histórico: como o DELETE de hoje ───────────────


def _logar(client: AsyncClient, user) -> None:
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


async def _apagados(db: AsyncSession, tabela: str) -> dict[str, object]:
    q = (
        select(HistoricoAlteracao)
        .where(HistoricoAlteracao.tabela == tabela, HistoricoAlteracao.operacao == "D")
        .execution_options(populate_existing=True)
    )
    return {x.registro_id: x.ator_id for x in (await db.execute(q)).scalars()}


async def test_historico_registra_como_o_delete_de_hoje(
    client: AsyncClient, db: AsyncSession, make_user
):
    """O DELETE de hoje registra a exclusão (o gatilho do banco, com quem fez). O lote registra
    cada um que saiu do mesmo jeito, e nada do recusado."""
    eu = await make_user(role=UserRole.ADMIN)
    _logar(client, eu)
    um = await _roteiro(client, "ZZTESTE-0612-um")
    a = await _roteiro(client, "ZZTESTE-0612-1")
    b = await _roteiro(client, "ZZTESTE-0612-2")
    ideia = await _roteiro(client, "ZZTESTE-0612-ideia")
    versao = await _roteiro(client, "ZZTESTE-0612-ideia")
    await _versao_de(db, ideia, versao)
    p = await _personagem(client, "ZZTESTE-0612-P")

    assert (await client.delete(f"{R}/{um['id']}")).status_code == 200
    antes = await _apagados(db, "marketing_roteiros")
    assert antes.get(um["id"]) == eu.id, "o DELETE de hoje registra"

    r = await client.post(LOTE_R, json={"ids": [a["id"], ideia["id"], b["id"]]})
    assert r.json()["excluidos"] == [a["id"], b["id"]]
    depois = await _apagados(db, "marketing_roteiros")
    assert depois.get(a["id"]) == eu.id
    assert depois.get(b["id"]) == eu.id
    assert ideia["id"] not in depois, "o recusado não registra exclusão"

    r = await client.post(LOTE_P, json={"ids": [p["id"]]})
    assert r.json()["excluidos"] == [p["id"]]
    assert (await _apagados(db, "marketing_personagens")).get(p["id"]) == eu.id
