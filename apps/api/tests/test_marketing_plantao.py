"""O fluxo de marketing sem gente no meio (Marco, 18/12/2026): "ele sobe e o outro aprova".

Três peças, cada uma com a trava dela:

1. A PORTA DAS AGÊNCIAS ACEITA A DIGITAL. `PORTAL_TOKENS` com `sha256=<hex>:OpenBot`: a senha
   nasce no computador do OpenBot e o servidor só guarda o sha256. A digital enviada no lugar da
   senha não abre, e o token em claro das agências continua valendo igual.
2. O PLANTÃO ACHA OS PENDENTES SOZINHO. `/api/marketing/plantao/pendentes`, com a senha da porta
   dos gerentes e a área Marketing: os vídeos sem decisão, de todas as equipes, por marca, e o
   arquivo para assistir.
3. O PLANTÃO APROVA 1 POR MARCA EM CADA HORÁRIO. Só o gerente listado, só quando o robô ficaria
   sem vídeo, só na janela, só o que está pendente; pela mesma aprovação da tela; e aparece no
   Histórico e na linha como o plantão do OpenBot, com a nota e o motivo.

A regra do Marco (18/12/2026): "só fazer essa parada de aprovação caso seja umas 11:50 assim, né,
11:45, e nenhum vídeo tenha sido aprovado pra postagem ainda". Os quatro casos dela têm nome:
`test_fora_da_janela_nao_aprova`, `test_vaga_ja_preenchida_nao_aprova`,
`test_primeira_aprovacao_na_janela` e `test_segunda_aprovacao_na_mesma_janela_nao_aprova`.
"""

from __future__ import annotations

import asyncio
import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import (
    GerenteAgente,
    HistoricoAlteracao,
    HistoricoEvento,
    Marca,
    MarketingCreative,
    MarketingCreativeFile,
    MarketingLegendaModelo,
    MarketingPostagem,
    MarketingPostagemMetrica,
    PricingProduct,
    RedeSocial,
    Segment,
    UserRole,
)
from app.routers import marketing_creatives, marketing_plantao, portal_criativos
from app.services.marketing import plantao
from app.services.marketing.postagens import BRT
from app.services.mega_fotos import MegaError

PORTAL = "/api/portal"
PLANTAO = "/api/marketing/plantao"

TOK_A = "tok-agencia-a-0123456789"
SENHA_OPENBOT = "5e" * 32  # como a que o criar_senha.py sorteia (64 hexadecimais)
DIGITAL_OPENBOT = hashlib.sha256(SENHA_OPENBOT.encode()).hexdigest()

SENHA_GERENTE = "c" * 64
GERENTE = "Gerente de marketing"
MOTIVO = "Gancho forte nos 3 primeiros segundos e a mala igual à foto do produto."
NOTA = 17
QUEM = f"Plantão do OpenBot ({GERENTE})"


@pytest.fixture(scope="module", autouse=True)
def _monta_routers():
    """`app/main.py` só inclui os routers de Marketing com `enable_marketing` ligado; sem isto
    as chamadas daqui virariam 404 e o arquivo passaria sem provar nada."""
    from app.main import app

    for modulo in (marketing_creatives, portal_criativos, marketing_plantao):
        if not any(getattr(r, "path", "").startswith(modulo.router.prefix) for r in app.routes):
            app.include_router(modulo.router)


@pytest.fixture(autouse=True)
def _ambiente(tmp_path, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "uploads_dir", str(tmp_path))
    monkeypatch.setattr(s, "portal_tokens", f"{TOK_A}:alpha,sha256={DIGITAL_OPENBOT}:OpenBot")
    monkeypatch.setattr(s, "marketing_plantao_gerentes", GERENTE)
    monkeypatch.setattr(s, "marketing_plantao_marcas", "uranyx,poofy")
    monkeypatch.setattr(s, "marketing_plantao_abre_min", 20)
    monkeypatch.setattr(s, "marketing_plantao_equipe_propria", "")
    monkeypatch.setattr(s, "marketing_postagem_atraso_max_min", 360)


class _Mega:
    """O sidecar do MEGA de mentira: anota o que subiria e pode falhar."""

    def __init__(self) -> None:
        self.envios: list[dict] = []
        self.falhar = False

    async def request(self, metodo: str, caminho: str, **kw):
        await asyncio.sleep(0.05)  # dá tempo de um segundo pedido chegar na trava
        if caminho == "/upload":
            if self.falhar:
                raise MegaError("sem conexão com o MEGA")
            self.envios.append(
                {"dest": kw["data"]["dest"], "nomes": [f[1][0] for f in kw["files"]]}
            )
            return {}
        return {"fotos": 7, "videos": len(self.envios)}


@pytest.fixture(autouse=True)
def mega(monkeypatch) -> _Mega:
    m = _Mega()
    monkeypatch.setattr(marketing_creatives, "sidecar_request", m.request)
    return m


@pytest.fixture
def relogio(monkeypatch):
    """Escolhe a hora do plantão (Brasília), no dia de hoje."""

    def _as(hora: int, minuto: int) -> datetime:
        quando = datetime.now(BRT).replace(hour=hora, minute=minuto, second=0, microsecond=0)
        monkeypatch.setattr(plantao, "_agora", lambda: quando)
        return quando

    return _as


def _h(senha: str = SENHA_GERENTE) -> dict[str, str]:
    return {"X-Gerente-Token": senha}


async def _gerente(
    db: AsyncSession,
    *,
    nome: str = GERENTE,
    senha: str = SENHA_GERENTE,
    areas: tuple[str, ...] = ("marketing",),
) -> GerenteAgente:
    g = GerenteAgente(
        nome=nome,
        areas=list(areas),
        token_hash=hashlib.sha256(senha.encode()).hexdigest(),
        last_used_at=datetime.now(UTC),
    )
    db.add(g)
    await db.commit()
    return g


async def _marca(db: AsyncSession, nome: str, slug: str, *, com_conta: bool = True) -> Marca:
    m = Marca(nome=nome, slug=slug)
    db.add(m)
    await db.flush()
    if com_conta:
        # A grade de produção: 12:00 e 18:40 (início 12, intervalo de 400 minutos, 2 por dia).
        db.add(
            RedeSocial(
                marca_id=m.id, plataforma="tiktok", conta=f"tt-{slug}", ativo=True,
                adspower_user_id="k1h9eqn7", postagem_auto=True, postagem_hora_inicio=12,
                postagem_max_dia=2, postagem_intervalo_min=400,
            )
        )
    await db.commit()
    return m


async def _conta(db: AsyncSession, marca: Marca) -> RedeSocial:
    return (
        await db.execute(select(RedeSocial).where(RedeSocial.marca_id == marca.id))
    ).scalar_one()


async def _produto(db: AsyncSession, make_user, *, sku: str = "b060", pasta: str | None = "ok"):
    dono = await make_user()
    seg = Segment(name=f"malas {sku}", slug=f"malas-{sku}", sort_order=0)
    db.add(seg)
    await db.flush()
    p = PricingProduct(
        user_id=dono.id, segment_id=seg.id, sku=sku, name=f"Mala {sku}",
        fotos_path=f"/Marcas/Charlots/{sku}" if pasta else None,
    )
    db.add(p)
    await db.commit()
    return p


async def _video(
    db: AsyncSession,
    marca: Marca | None,
    *,
    nome: str,
    equipe: str | None = "alpha",
    sku: str | None = "b060.20",
    aprovado: bool | None = None,
    legenda: str | None = "A mala que abre caminho.",
    dias: float = 0,
    mime: str = "video/mp4",
) -> tuple[MarketingCreative, MarketingCreativeFile]:
    c = MarketingCreative(
        modelo=nome, marca=marca.slug if marca else None, marca_id=marca.id if marca else None,
        sku=sku, equipe=equipe, aprovado=aprovado, legenda=legenda,
    )
    c.created_at = datetime.now(UTC) - timedelta(days=dias)
    db.add(c)
    await db.flush()
    rel = f"creatives/{c.id}/{nome}.mp4"
    caminho = Path(get_settings().uploads_dir) / rel
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_bytes(b"\x00\x00\x00\x18ftypmp42" + nome.encode())
    f = MarketingCreativeFile(
        creative_id=c.id, file_name=f"{nome}.mp4", file_mime=mime, file_rel=rel,
        file_size=caminho.stat().st_size, sha256=hashlib.sha256(caminho.read_bytes()).hexdigest(),
    )
    db.add(f)
    await db.commit()
    return c, f


async def _ver(db: AsyncSession, c: MarketingCreative) -> MarketingCreative:
    await db.refresh(c)
    return c


async def _eventos(db: AsyncSession) -> list[HistoricoEvento]:
    return list(
        (
            await db.execute(
                select(HistoricoEvento)
                .where(HistoricoEvento.rota == plantao.ROTA_APROVAR)
                .order_by(HistoricoEvento.id)
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )


async def _aprovar(client: AsyncClient, c: MarketingCreative, senha: str = SENHA_GERENTE):
    return await client.post(
        f"{PLANTAO}/aprovar",
        headers=_h(senha),
        json={"creative_id": str(c.id), "motivo": MOTIVO, "nota": NOTA},
    )


@pytest.fixture
async def cenario(db: AsyncSession, make_user, relogio):
    """Charlots com a conta no automático (12:00 e 18:40), produto com pasta, o gerente listado,
    11:50 no relógio e nenhum vídeo aprovado: é a hora de o plantão agir."""
    await _gerente(db)
    marca = await _marca(db, "charlots", "poofy")
    await _produto(db, make_user)
    relogio(11, 50)
    return marca


# ============================================================ 1. a porta das agências com digital


async def test_senha_da_digital_abre_a_porta_como_a_equipe_dela(client: AsyncClient):
    r = await client.get(f"{PORTAL}/criativos", headers={"X-Portal-Token": SENHA_OPENBOT})
    assert r.status_code == 200, r.text
    assert r.json() == {"equipe": "OpenBot", "criativos": []}


async def test_a_digital_no_lugar_da_senha_nao_abre(client: AsyncClient):
    """Quem leu o `.env` do servidor tem a digital, não a senha."""
    for tentativa in (DIGITAL_OPENBOT, f"sha256={DIGITAL_OPENBOT}", DIGITAL_OPENBOT.upper()):
        r = await client.get(f"{PORTAL}/criativos", headers={"X-Portal-Token": tentativa})
        assert r.status_code == 401, tentativa
        assert r.json()["detail"] == {"code": "portal_nao_autorizado"}


async def test_o_token_das_agencias_continua_igual(client: AsyncClient, monkeypatch):
    r = await client.get(f"{PORTAL}/criativos", headers={"X-Portal-Token": TOK_A})
    assert r.status_code == 200
    assert r.json()["equipe"] == "alpha"
    # o sha256 do token em claro não vira uma segunda senha da agência
    digital_do_a = hashlib.sha256(TOK_A.encode()).hexdigest()
    for tentativa in (digital_do_a, f"sha256={digital_do_a}", "chute", ""):
        r = await client.get(f"{PORTAL}/criativos", headers={"X-Portal-Token": tentativa})
        assert r.status_code == 401, tentativa
    # só a forma antiga na configuração: nada muda para ela
    monkeypatch.setattr(get_settings(), "portal_tokens", f"{TOK_A}:alpha")
    assert (
        await client.get(f"{PORTAL}/criativos", headers={"X-Portal-Token": TOK_A})
    ).status_code == 200
    assert (
        await client.get(f"{PORTAL}/criativos", headers={"X-Portal-Token": SENHA_OPENBOT})
    ).status_code == 401


async def test_digital_em_maiusculas_vale_e_linha_torta_nao_vira_senha(
    client: AsyncClient, monkeypatch
):
    monkeypatch.setattr(
        get_settings(),
        "portal_tokens",
        f"SHA256={DIGITAL_OPENBOT.upper()}:OpenBot, sha256=abc123:Torta, sha256=:Vazia",
    )
    r = await client.get(f"{PORTAL}/criativos", headers={"X-Portal-Token": SENHA_OPENBOT})
    assert r.status_code == 200
    assert r.json()["equipe"] == "OpenBot"
    # `sha256=abc123` não tem os 64 dígitos: não abre nem como digital, nem como texto em claro
    for tentativa in ("sha256=abc123", "abc123", "sha256="):
        r = await client.get(f"{PORTAL}/criativos", headers={"X-Portal-Token": tentativa})
        assert r.status_code == 401, tentativa
    assert portal_criativos.equipes_dos_tokens() == ["OpenBot"]


async def test_a_equipe_da_digital_entra_na_lista_de_equipes_sem_a_digital():
    assert portal_criativos.equipes_dos_tokens() == ["alpha", "OpenBot"]
    assert DIGITAL_OPENBOT not in "".join(portal_criativos.equipes_dos_tokens())


async def test_so_a_digital_configurada_e_nenhuma_senha_e_401(client: AsyncClient, monkeypatch):
    monkeypatch.setattr(get_settings(), "portal_tokens", f"sha256={DIGITAL_OPENBOT}:OpenBot")
    assert (await client.get(f"{PORTAL}/criativos")).status_code == 401
    # com acento a conta da digital não derruba a porta (401, não 500)
    for torta in ("senha com acento é".encode(), "é".encode("latin-1")):
        r = await client.get(f"{PORTAL}/criativos", headers={"X-Portal-Token": torta})
        assert r.status_code == 401, torta


async def test_a_equipe_openbot_entrega_o_video_e_ele_nasce_pendente(
    client: AsyncClient, db: AsyncSession
):
    await _marca(db, "charlots", "poofy")
    r = await client.post(
        f"{PORTAL}/criativos/proposta",
        headers={"X-Portal-Token": SENHA_OPENBOT},
        data={"titulo": "Com Licença", "marca": "poofy", "sku": "b060.20"},
        files={"files": ("com_licenca.mp4", b"\x00\x00\x00\x18ftypmp42" + b"x" * 64, "video/mp4")},
    )
    assert r.status_code == 200, r.text
    assert r.json()["aprovado"] is None
    linha = await db.get(MarketingCreative, UUID(r.json()["id"]))
    assert (linha.equipe, linha.aprovado, linha.sku) == ("OpenBot", None, "b060.20")
    # a outra agência não vê a entrega da OpenBot
    outra = await client.get(f"{PORTAL}/criativos", headers={"X-Portal-Token": TOK_A})
    assert outra.json()["criativos"] == []


# ============================================================ 2. os pendentes


async def test_as_rotas_do_plantao_pedem_a_senha_do_gerente_com_a_area_marketing(
    client: AsyncClient, db: AsyncSession, cenario
):
    c, f = await _video(db, cenario, nome="pendente")
    await _gerente(db, nome="Gerente de pedidos", senha="d" * 64, areas=("pedidos", "estoque"))
    leituras = ("/estado", "/pendentes", f"/pendentes/{c.id}/arquivo/{f.id}")
    for rota in leituras:
        assert (await client.get(f"{PLANTAO}{rota}")).status_code == 401, rota
        # nem a senha do portal das agências, nem a de um gerente de outra área
        for cabecalho in ({"X-Portal-Token": SENHA_OPENBOT}, {"X-Gerente-Token": SENHA_OPENBOT}):
            assert (await client.get(f"{PLANTAO}{rota}", headers=cabecalho)).status_code == 401
        r = await client.get(f"{PLANTAO}{rota}", headers=_h("d" * 64))
        assert r.status_code == 403, rota
        assert r.json()["detail"] == {"code": "area_nao_permitida"}
        assert (await client.get(f"{PLANTAO}{rota}", headers=_h())).status_code == 200, rota
    corpo = {"creative_id": str(c.id), "motivo": MOTIVO, "nota": NOTA}
    assert (await client.post(f"{PLANTAO}/aprovar", json=corpo)).status_code == 401
    r = await client.post(f"{PLANTAO}/aprovar", headers=_h("d" * 64), json=corpo)
    assert r.status_code == 403
    assert (await _ver(db, c)).aprovado is None


async def test_gerente_revogado_nao_entra(client: AsyncClient, db: AsyncSession, cenario):
    g = (await db.execute(select(GerenteAgente))).scalar_one()
    g.revoked_at = datetime.now(UTC)
    await db.commit()
    assert (await client.get(f"{PLANTAO}/pendentes", headers=_h())).status_code == 401


async def test_pendentes_de_todas_as_equipes_por_marca(
    client: AsyncClient, db: AsyncSession, cenario, make_user
):
    uranyx = await _marca(db, "Uranyx", "uranyx")
    fora = await _marca(db, "Outra Marca", "outra", com_conta=False)
    a, fa = await _video(db, cenario, nome="da-alpha", equipe="alpha", dias=2)
    b, _ = await _video(db, cenario, nome="da-beta", equipe="beta", dias=1)
    o, _ = await _video(db, cenario, nome="da-openbot", equipe="OpenBot")
    u, _ = await _video(db, uranyx, nome="da-uranyx", equipe=None, sku="f109.ra")
    await _video(db, cenario, nome="aprovado", aprovado=True)
    await _video(db, cenario, nome="recusado", aprovado=False)
    await _video(db, cenario, nome="so-imagem", mime="image/png")
    await _video(db, fora, nome="de-marca-fora-do-plantao")
    await _video(db, None, nome="sem-marca")

    r = await client.get(f"{PLANTAO}/pendentes", headers=_h())
    assert r.status_code == 200, r.text
    marcas = {m["slug"]: m for m in r.json()["marcas"]}
    assert list(marcas) == ["uranyx", "poofy"]  # a ordem da configuração
    charlots = marcas["poofy"]
    assert (charlots["marca"], charlots["pendentes"]) == ("charlots", 3)
    assert [i["id"] for i in charlots["itens"]] == [str(o.id), str(b.id), str(a.id)]  # novos antes
    assert [i["equipe"] for i in charlots["itens"]] == ["OpenBot", "beta", "alpha"]
    assert [i["id"] for i in marcas["uranyx"]["itens"]] == [str(u.id)]

    item = charlots["itens"][-1]
    assert item["titulo"] == "da-alpha"
    assert item["sku"] == "b060.20"
    assert item["dias_esperando"] == 2
    assert (item["pode"], item["impedimentos"]) == (True, [])
    video = item["videos"][0]
    assert video["id"] == str(fa.id)
    assert video["sha256"] == fa.sha256
    assert video["baixar"] == f"{PLANTAO}/pendentes/{a.id}/arquivo/{fa.id}"
    # o da Uranyx não tem produto na Tabela de Preços: a aprovação recusaria, e a lista já diz
    assert marcas["uranyx"]["itens"][0]["impedimentos"] == ["produto_nao_encontrado"]
    assert marcas["uranyx"]["itens"][0]["pode"] is False
    # nada do disco do servidor, nem a legenda interna
    assert "file_rel" not in r.text and "creatives/" not in r.text.replace("/pendentes/", "")
    assert "A mala que abre caminho" not in r.text


async def test_pendentes_de_uma_marca_pelo_slug_ou_pelo_nome_e_do_mais_antigo(
    client: AsyncClient, db: AsyncSession, cenario
):
    a, _ = await _video(db, cenario, nome="antigo", dias=9)
    b, _ = await _video(db, cenario, nome="meio", dias=3)
    c, _ = await _video(db, cenario, nome="novo")
    for marca in ("poofy", "charlots", "CHARLOTS"):
        r = await client.get(f"{PLANTAO}/pendentes", headers=_h(), params={"marca": marca})
        assert r.status_code == 200, marca
        assert [m["slug"] for m in r.json()["marcas"]] == ["poofy"]
    r = await client.get(
        f"{PLANTAO}/pendentes",
        headers=_h(),
        params={"marca": "poofy", "ordem": "antigos", "limite": 2},
    )
    bloco = r.json()["marcas"][0]
    assert [i["id"] for i in bloco["itens"]] == [str(a.id), str(b.id)]
    assert bloco["pendentes"] == 3
    r = await client.get(
        f"{PLANTAO}/pendentes", headers=_h(), params={"marca": "poofy", "offset": 2}
    )
    assert [i["id"] for i in r.json()["marcas"][0]["itens"]] == [str(a.id)]
    r = await client.get(f"{PLANTAO}/pendentes", headers=_h(), params={"marca": "outra"})
    assert r.status_code == 404
    assert r.json()["detail"] == {"code": "marca_fora_do_plantao"}


async def test_linha_com_mais_de_um_video_fica_para_pessoa(
    client: AsyncClient, db: AsyncSession, cenario, mega
):
    """A aprovação é da linha e o robô posta um arquivo por vaga: com dois vídeos sairia também
    o que ninguém julgou."""
    c, f = await _video(db, cenario, nome="dois-videos")
    rel = f"creatives/{c.id}/segundo.mp4"
    caminho = Path(get_settings().uploads_dir) / rel
    caminho.write_bytes(b"\x00\x00\x00\x18ftypmp42segundo")
    db.add(
        MarketingCreativeFile(
            creative_id=c.id, file_name="segundo.mp4", file_mime="video/mp4", file_rel=rel,
            file_size=caminho.stat().st_size,
            sha256=hashlib.sha256(caminho.read_bytes()).hexdigest(),
        )
    )
    await db.commit()
    r = await client.get(f"{PLANTAO}/pendentes", headers=_h(), params={"marca": "poofy"})
    item = next(i for i in r.json()["marcas"][0]["itens"] if i["id"] == str(c.id))
    assert item["impedimentos"] == ["mais_de_um_video"] and item["pode"] is False
    r = await _aprovar(client, c)
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == {"code": "com_impedimento", "impedimentos": ["mais_de_um_video"]}
    assert (await _ver(db, c)).aprovado is None and mega.envios == []


async def test_marca_ocupada_por_outra_aprovacao_nao_espera(
    client: AsyncClient, db: AsyncSession, cenario, mega
):
    """Enquanto uma aprovação da marca envia o vídeo ao MEGA, a segunda é recusada na hora."""
    c, _ = await _video(db, cenario, nome="espera")
    from app.db import SessionLocal

    async with SessionLocal() as outra:
        assert await plantao.travar_marca(outra, cenario.id) is True
        r = await _aprovar(client, c)
        assert r.status_code == 409, r.text
        assert r.json()["detail"] == {"code": "aprovacao_em_andamento"}
        await outra.rollback()
    assert (await _ver(db, c)).aprovado is None and mega.envios == []
    assert (await _aprovar(client, c)).status_code == 200


async def test_o_que_impede_cada_pendente(
    client: AsyncClient, db: AsyncSession, cenario, monkeypatch
):
    sem_sku, _ = await _video(db, cenario, nome="sem-sku", sku=None)
    sem_legenda, _ = await _video(db, cenario, nome="sem-legenda", legenda=None)
    sumiu, f = await _video(db, cenario, nome="sumiu")
    (Path(get_settings().uploads_dir) / f.file_rel).unlink()
    da_casa, _ = await _video(db, cenario, nome="da-casa", equipe="OpenBot")

    async def impedimentos() -> dict[str, list[str]]:
        r = await client.get(f"{PLANTAO}/pendentes", headers=_h(), params={"marca": "poofy"})
        return {i["id"]: i["impedimentos"] for i in r.json()["marcas"][0]["itens"]}

    achado = await impedimentos()
    assert achado[str(sem_sku.id)] == ["sem_sku"]
    assert achado[str(sem_legenda.id)] == ["sem_legenda"]
    assert achado[str(sumiu.id)] == ["arquivo_sumiu"]
    assert achado[str(da_casa.id)] == []  # sem a barreira ligada, o da OpenBot pode
    # com um modelo de legenda da marca, o vídeo sem legenda própria passa
    db.add(MarketingLegendaModelo(marca_id=cenario.id, texto="Charlots: {{ produto }}"))
    await db.commit()
    assert (await impedimentos())[str(sem_legenda.id)] == []
    # a barreira "quem fez não aprova", quando o Marco ligar
    monkeypatch.setattr(get_settings(), "marketing_plantao_equipe_propria", "openbot")
    assert (await impedimentos())[str(da_casa.id)] == ["video_da_propria_equipe"]


async def test_baixar_o_video_so_do_que_esta_pendente(
    client: AsyncClient, db: AsyncSession, cenario
):
    fora = await _marca(db, "Outra Marca", "outra", com_conta=False)
    c, f = await _video(db, cenario, nome="pendente")
    aprovado, fa = await _video(db, cenario, nome="aprovado", aprovado=True)
    de_fora, ff = await _video(db, fora, nome="de-fora")

    r = await client.get(f"{PLANTAO}/pendentes/{c.id}/arquivo/{f.id}", headers=_h())
    assert r.status_code == 200
    assert r.content == (Path(get_settings().uploads_dir) / f.file_rel).read_bytes()
    assert r.headers["content-type"] == "video/mp4"
    assert r.headers["content-disposition"].startswith("attachment")
    outros = ((aprovado.id, fa.id), (de_fora.id, ff.id), (c.id, fa.id), (uuid4(), f.id))
    for linha, arquivo in outros:
        r = await client.get(f"{PLANTAO}/pendentes/{linha}/arquivo/{arquivo}", headers=_h())
        assert r.status_code == 404, (linha, arquivo)
        assert r.json()["detail"] == {"code": "nao_encontrado"}


async def test_estado_diz_o_horario_a_janela_e_quem_aprova(
    client: AsyncClient, db: AsyncSession, cenario, relogio
):
    await _marca(db, "Uranyx", "uranyx", com_conta=False)
    await _video(db, cenario, nome="pendente")
    hoje = datetime.now(BRT).replace(second=0, microsecond=0)

    r = await client.get(f"{PLANTAO}/estado", headers=_h())
    assert r.status_code == 200, r.text
    assert (r.json()["gerente"], r.json()["aprova"]) == (GERENTE, True)
    marcas = {m["slug"]: m for m in r.json()["marcas"]}
    assert marcas["uranyx"]["motivo"] == "sem_conta_automatica"
    charlots = marcas["poofy"]
    assert (charlots["pode"], charlots["motivo"], charlots["pendentes"]) == (True, "falta_video", 1)
    assert (charlots["vaga_vazia"], charlots["janela_aberta"]) == (True, True)
    assert charlots["horario"] == hoje.replace(hour=12, minute=0).isoformat()
    assert charlots["abre"] == hoje.replace(hour=11, minute=40).isoformat()
    assert charlots["rodada_do_robo"] == hoje.replace(hour=12, minute=2).isoformat()
    assert charlots["frase"] == (
        "Falta vídeo para o horário das 12:00; o plantão pode aprovar das 11:40 até a rodada do "
        "robô, às 12:02."
    )
    assert charlots["contas"] == [
        {
            "plataforma": "tiktok",
            "conta": "tt-poofy",
            "horario": charlots["horario"],
            "tem_video": False,
            "por_sorteio": False,
        }
    ]
    relogio(11, 30)
    antes = (await client.get(f"{PLANTAO}/estado", headers=_h())).json()["marcas"][-1]
    assert (antes["pode"], antes["motivo"]) == (False, "fora_da_janela")
    assert (antes["vaga_vazia"], antes["janela_aberta"]) == (True, False)
    # a mesma resposta vem junto dos pendentes, e nenhuma das duas leituras aprova nada
    relogio(11, 50)
    bloco = (await client.get(f"{PLANTAO}/pendentes", headers=_h())).json()
    assert bloco["aprova"] is True
    assert bloco["marcas"][-1]["plantao"] == charlots
    assert [i["titulo"] for i in bloco["marcas"][-1]["itens"]] == ["pendente"]
    assert (await db.execute(select(MarketingCreative.aprovado))).scalars().all() == [None]


async def test_vaga_preenchida_aparece_na_leitura(
    client: AsyncClient, db: AsyncSession, cenario
):
    await _video(db, cenario, nome="aprovado-por-pessoa", aprovado=True, dias=3)
    await _video(db, cenario, nome="pendente")
    estado = (await client.get(f"{PLANTAO}/estado", headers=_h())).json()["marcas"][-1]
    assert (estado["pode"], estado["motivo"]) == (False, "fila_tem_video")
    assert (estado["vaga_vazia"], estado["janela_aberta"]) == (False, True)
    assert estado["frase"] == "Não precisa: já há vídeo aprovado esperando para sair."
    assert estado["contas"][0]["tem_video"] is True


# ============================================================ 3. a aprovação pelo plantão


async def test_primeira_aprovacao_na_janela(
    client: AsyncClient, db: AsyncSession, cenario, mega
):
    c, f = await _video(db, cenario, nome="com-licenca", equipe="OpenBot")
    g = (await db.execute(select(GerenteAgente))).scalar_one()

    r = await _aprovar(client, c)
    assert r.status_code == 200, r.text
    saida = r.json()
    hoje = datetime.now(BRT).replace(hour=12, minute=0, second=0, microsecond=0)
    assert saida["aprovado"] is True
    assert (saida["aprovado_por"], saida["nota"]) == (QUEM, NOTA)
    assert saida["rodada_do_robo"] == hoje.replace(minute=2).isoformat()
    assert (saida["id"], saida["marca"], saida["horario"]) == (str(c.id), "poofy", hoje.isoformat())
    assert saida["enviados_ao_mega"] == 1
    assert saida["proximo_em"] == ["tiktok:tt-poofy"]
    assert "pushed_dest" not in saida and "/Marcas/" not in r.text

    # a mesma aprovação da tela: foi ao MEGA, na pasta do produto, e a linha ficou com o V
    assert mega.envios == [{"dest": "/Marcas/Charlots/b060", "nomes": ["com-licenca.mp4"]}]
    linha = await _ver(db, c)
    assert linha.aprovado is True
    assert linha.pushed_at is not None
    assert linha.pushed_dest == "/Marcas/Charlots/b060"
    # na tela: quem aprovou, a nota e o porquê
    assert linha.feedback == (
        f"Aprovado pelo plantão do OpenBot para o horário das 12:00. Nota 17. {MOTIVO}"
    )
    assert linha.feedback_em is not None
    produto = (await db.execute(select(PricingProduct))).scalar_one()
    await db.refresh(produto)
    assert produto.fotos_count == 7

    # o Histórico: quem, por quê e o que mudou
    (evento,) = await _eventos(db)
    assert (evento.ator_nome, evento.ator_id, evento.via) == (QUEM, None, "gerente")
    assert evento.criado_em is not None
    assert (evento.metodo, evento.rota, evento.status) == ("POST", plantao.ROTA_APROVAR, 200)
    assert evento.acao == "aprovou vídeo pelo plantão de marketing"
    assert evento.tela == "Marketing"
    assert evento.corpo == {
        "_motivo_do_gerente": MOTIVO,
        "nota": NOTA,
        "gerente": GERENTE,
        "creative_id": str(c.id),
        "marca": "poofy",
        "marca_id": str(cenario.id),
        "horario": hoje.isoformat(),
    }
    alteracoes = (
        (
            await db.execute(
                select(HistoricoAlteracao).where(HistoricoAlteracao.req_id == evento.req_id)
            )
        )
        .scalars()
        .all()
    )
    assert evento.n_alteracoes == len(alteracoes) >= 1
    da_linha = [a for a in alteracoes if a.tabela == "marketing_creatives"]
    assert da_linha and all(a.operacao == "U" and a.ator_id == g.id for a in da_linha)
    assert any(a.registro_id == str(c.id) for a in da_linha)


async def test_segunda_aprovacao_na_mesma_janela_nao_aprova(
    client: AsyncClient, db: AsyncSession, cenario, mega
):
    a, _ = await _video(db, cenario, nome="primeiro")
    b, _ = await _video(db, cenario, nome="segundo")
    assert (await _aprovar(client, a)).status_code == 200
    r = await _aprovar(client, b)
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["code"] == "fila_tem_video"
    assert r.json()["detail"]["frase"] == "Não precisa: já há vídeo aprovado esperando para sair."
    assert (await _ver(db, b)).aprovado is None
    assert len(mega.envios) == 1
    assert len(await _eventos(db)) == 1


async def test_dois_pedidos_ao_mesmo_tempo_aprovam_um_so(
    client: AsyncClient, db: AsyncSession, cenario, mega
):
    a, _ = await _video(db, cenario, nome="primeiro")
    b, _ = await _video(db, cenario, nome="segundo")
    respostas = await asyncio.gather(_aprovar(client, a), _aprovar(client, b))
    assert sorted(r.status_code for r in respostas) == [200, 409], [r.text for r in respostas]
    recusado = next(r for r in respostas if r.status_code == 409)
    # o segundo ou chega com a marca ocupada (não espera o envio ao MEGA) ou já acha a fila cheia
    assert recusado.json()["detail"]["code"] in {"aprovacao_em_andamento", "fila_tem_video"}
    assert [(await _ver(db, x)).aprovado for x in (a, b)].count(True) == 1
    assert len(mega.envios) == 1
    assert len(await _eventos(db)) == 1


async def test_cada_marca_recebe_o_seu(client: AsyncClient, db: AsyncSession, cenario, make_user):
    uranyx = await _marca(db, "Uranyx", "uranyx")
    await _produto(db, make_user, sku="f109")
    da_charlots, _ = await _video(db, cenario, nome="mala")
    da_uranyx, _ = await _video(db, uranyx, nome="celular", sku="f109.ra")
    for linha in (da_charlots, da_uranyx):
        r = await _aprovar(client, linha)
        assert r.status_code == 200, r.text
    assert [e.corpo["marca"] for e in await _eventos(db)] == ["poofy", "uranyx"]


async def test_vaga_ja_preenchida_nao_aprova(
    client: AsyncClient, db: AsyncSession, cenario, mega
):
    """"Nenhum vídeo tenha sido aprovado pra postagem ainda": o aprovado que ainda não saiu,
    mesmo de dias atrás, preenche a vaga. Não importa quem aprovou nem quando."""
    await _video(db, cenario, nome="aprovado-por-pessoa", aprovado=True, dias=4)
    c, _ = await _video(db, cenario, nome="pendente")
    r = await _aprovar(client, c)
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "fila_tem_video"
    assert (await _ver(db, c)).aprovado is None
    assert mega.envios == [] and await _eventos(db) == []


async def test_aprovado_que_sumiu_do_disco_nao_segura_o_plantao(
    client: AsyncClient, db: AsyncSession, cenario
):
    """O robô pula o vídeo que sumiu do disco: para ele a fila está vazia, e para o plantão
    também."""
    _, perdido = await _video(db, cenario, nome="aprovado-e-perdido", aprovado=True, dias=1)
    (Path(get_settings().uploads_dir) / perdido.file_rel).unlink()
    c, _ = await _video(db, cenario, nome="pendente")
    estado = (await client.get(f"{PLANTAO}/estado", headers=_h())).json()["marcas"][-1]
    assert (estado["motivo"], estado["contas"][0]["tem_video"]) == ("falta_video", False)
    assert (await _aprovar(client, c)).status_code == 200


async def test_fora_da_janela_nao_aprova(
    client: AsyncClient, db: AsyncSession, cenario, relogio, mega
):
    """Só perto da vaga: de 20 minutos antes até a rodada do robô que a atende (12:02)."""
    c, _ = await _video(db, cenario, nome="pendente")
    hoje = datetime.now(BRT).replace(second=0, microsecond=0)
    relogio(11, 39)
    r = await _aprovar(client, c)
    assert r.status_code == 409
    assert r.json()["detail"] == {
        "code": "fora_da_janela",
        "frase": (
            "Fora da janela: o horário das 12:00 só aceita aprovação das 11:40 até a rodada do "
            "robô, às 12:02."
        ),
        "marca": "poofy",
        "horario": hoje.replace(hour=12, minute=0).isoformat(),
        "abre": hoje.replace(hour=11, minute=40).isoformat(),
        "rodada_do_robo": hoje.replace(hour=12, minute=2).isoformat(),
    }
    # de manhã cedo e depois que o robô rodou: a resposta aponta a próxima janela
    for hora, minuto, vaga, abre in ((8, 0, "12:00", "11:40"), (12, 2, "18:40", "18:20")):
        relogio(hora, minuto)
        r = await _aprovar(client, c)
        assert (r.status_code, r.json()["detail"]["code"]) == (409, "fora_da_janela"), hora
        assert r.json()["detail"]["horario"][11:16] == vaga
        assert r.json()["detail"]["abre"][11:16] == abre
    relogio(19, 2)  # a última rodada do dia já passou
    r = await _aprovar(client, c)
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "fora_da_janela")
    assert (await _ver(db, c)).aprovado is None
    assert mega.envios == [] and await _eventos(db) == []


@pytest.mark.parametrize("hora,minuto", [(11, 40), (11, 45), (11, 50), (12, 1)])
async def test_dentro_da_janela_aprova(
    client: AsyncClient, db: AsyncSession, cenario, relogio, hora, minuto
):
    c, _ = await _video(db, cenario, nome="pendente")
    relogio(hora, minuto)
    r = await _aprovar(client, c)
    assert r.status_code == 200, r.text
    assert r.json()["horario"][11:16] == "12:00"


async def test_a_janela_vem_da_grade_e_da_rodada_do_robo():
    """Sem tabela de horários no plantão: a vaga é da grade do robô e a janela fecha no minuto
    em que o cron dele roda."""
    from app.services.marketing import autopostagem
    from app.worker import WorkerSettings

    cron = {c.name: c for c in WorkerSettings.cron_jobs}["cron:marketing_autopostagem"]
    assert cron.minute == {autopostagem.MINUTO_DA_RODADA} == {2}
    dia = datetime.now(BRT).replace(second=0, microsecond=0)
    for vaga, abre, rodada in (
        ((12, 0), (11, 40), (12, 2)),
        ((18, 40), (18, 20), (19, 2)),
        ((9, 2), (8, 42), (9, 2)),  # a vaga no minuto da rodada sai nela mesma
    ):
        h = dia.replace(hour=vaga[0], minute=vaga[1])
        assert plantao.janela_da_vaga(h) == (
            dia.replace(hour=abre[0], minute=abre[1]),
            dia.replace(hour=rodada[0], minute=rodada[1]),
        )


async def test_as_18_45_vale_a_vaga_das_18_40_mesmo_com_a_das_12_ainda_livre(
    client: AsyncClient, db: AsyncSession, cenario, relogio, monkeypatch
):
    """Com o atraso tolerado maior, o robô ainda preencheria a vaga das 12:00 à noite. A janela
    que vale para o plantão é a da vaga de agora."""
    monkeypatch.setattr(get_settings(), "marketing_postagem_atraso_max_min", 480)
    c, _ = await _video(db, cenario, nome="pendente")
    relogio(18, 45)
    r = await _aprovar(client, c)
    assert r.status_code == 200, r.text
    assert r.json()["horario"][11:16] == "18:40"
    assert r.json()["rodada_do_robo"][11:16] == "19:02"


async def test_o_segundo_horario_do_dia_tem_a_sua_aprovacao(
    client: AsyncClient, db: AsyncSession, cenario, relogio
):
    """12:00 e 18:40: o que o plantão aprovou de manhã saiu, e às 18:45 falta vídeo de novo."""
    manha, fm = await _video(db, cenario, nome="manha")
    tarde, _ = await _video(db, cenario, nome="tarde")
    assert (await _aprovar(client, manha)).status_code == 200
    conta = await _conta(db, cenario)
    hoje = datetime.now(BRT).replace(second=0, microsecond=0)
    db.add(
        MarketingPostagem(
            creative_id=manha.id, file_id=fm.id, rede_social_id=conta.id, plataforma="tiktok",
            conta=conta.conta, status="publicado", publicado_em=hoje.replace(hour=12, minute=4),
        )
    )
    await db.commit()

    relogio(15, 0)  # o das 12:00 já saiu e a janela das 18:40 ainda não abriu
    r = await _aprovar(client, tarde)
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "fora_da_janela")
    assert r.json()["detail"]["abre"] == hoje.replace(hour=18, minute=20).isoformat()

    relogio(18, 45)  # o robô roda às 19:02: ainda dá tempo
    r = await _aprovar(client, tarde)
    assert r.status_code == 200, r.text
    assert r.json()["horario"] == hoje.replace(hour=18, minute=40).isoformat()
    assert [e.corpo["horario"][11:16] for e in await _eventos(db)] == ["12:00", "18:40"]


async def test_postagem_cancelada_nao_abre_uma_segunda_aprovacao_no_mesmo_horario(
    client: AsyncClient, db: AsyncSession, cenario
):
    """O vídeo que o plantão aprovou foi agendado e uma pessoa cancelou a postagem: a fila fica
    vazia de novo, mas o plantão não põe outro no lugar. Quem decide é gente."""
    a, fa = await _video(db, cenario, nome="primeiro")
    b, _ = await _video(db, cenario, nome="segundo")
    assert (await _aprovar(client, a)).status_code == 200
    conta = await _conta(db, cenario)
    db.add(
        MarketingPostagem(
            creative_id=a.id, file_id=fa.id, rede_social_id=conta.id, plataforma="tiktok",
            conta=conta.conta, status="cancelado",
        )
    )
    await db.commit()
    estado = (await client.get(f"{PLANTAO}/estado", headers=_h())).json()["marcas"][-1]
    # para o robô a vaga está vazia; a leitura já avisa que o plantão não aprova outro nela
    assert (estado["vaga_vazia"], estado["janela_aberta"]) == (True, True)
    assert (estado["pode"], estado["motivo"]) == (False, "ja_aprovou_neste_horario")
    r = await _aprovar(client, b)
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "ja_aprovou_neste_horario"
    assert r.json()["detail"]["frase"] == (
        "O plantão já aprovou um vídeo desta marca para o horário das 12:00."
    )
    assert (await _ver(db, b)).aprovado is None


async def test_so_aprova_o_que_esta_pendente(
    client: AsyncClient, db: AsyncSession, cenario, mega
):
    fora = await _marca(db, "Outra Marca", "outra")
    recusado, _ = await _video(db, cenario, nome="recusado", aprovado=False)
    de_fora, _ = await _video(db, fora, nome="de-fora")
    so_imagem, _ = await _video(db, cenario, nome="imagem", mime="image/png")
    for linha in (recusado, de_fora, so_imagem):
        r = await _aprovar(client, linha)
        assert r.status_code == 404, linha.modelo
        assert r.json()["detail"] == {"code": "nao_esta_pendente"}
    r = await client.post(
        f"{PLANTAO}/aprovar",
        headers=_h(),
        json={"creative_id": str(uuid4()), "motivo": MOTIVO, "nota": NOTA},
    )
    assert r.status_code == 404
    assert (await _ver(db, recusado)).aprovado is False  # o não de uma pessoa continua não
    assert (await _ver(db, de_fora)).aprovado is None
    assert mega.envios == [] and await _eventos(db) == []


async def test_a_recusa_de_uma_pessoa_no_mesmo_instante_vale(db: AsyncSession, cenario):
    """A linha é lida de novo, e travada, antes da decisão."""
    import app.db as banco

    c, _ = await _video(db, cenario, nome="pendente")
    async with banco.SessionLocal() as do_plantao:
        achado = await plantao.candidato(do_plantao, c.id)
        assert achado is not None and achado[0].aprovado is None
        linha = await db.get(MarketingCreative, c.id)
        linha.aprovado = False  # a pessoa recusou enquanto o plantão olhava
        await db.commit()
        assert await plantao.candidato(do_plantao, c.id, travar=True) is None


async def test_com_impedimento_nao_aprova_e_diz_qual(
    client: AsyncClient, db: AsyncSession, cenario, mega, monkeypatch
):
    sem_sku, _ = await _video(db, cenario, nome="sem-sku", sku=None)
    r = await _aprovar(client, sem_sku)
    assert r.status_code == 409
    assert r.json()["detail"] == {"code": "com_impedimento", "impedimentos": ["sem_sku"]}

    da_casa, _ = await _video(db, cenario, nome="da-casa", equipe="OpenBot")
    monkeypatch.setattr(get_settings(), "marketing_plantao_equipe_propria", "OpenBot")
    r = await _aprovar(client, da_casa)
    assert r.status_code == 409
    assert r.json()["detail"]["impedimentos"] == ["video_da_propria_equipe"]
    for linha in (sem_sku, da_casa):
        assert (await _ver(db, linha)).aprovado is None
    assert mega.envios == [] and await _eventos(db) == []


async def test_se_o_mega_falha_nada_fica_gravado(
    client: AsyncClient, db: AsyncSession, cenario, mega
):
    c, _ = await _video(db, cenario, nome="pendente")
    mega.falhar = True
    r = await _aprovar(client, c)
    assert r.status_code == 502
    assert r.json()["detail"]["code"] == "mega_error"
    linha = await _ver(db, c)
    assert (linha.aprovado, linha.pushed_at, linha.feedback) == (None, None, None)
    assert await _eventos(db) == []
    assert (await db.execute(select(HistoricoAlteracao))).first() is None
    # e a marca continua podendo receber a aprovação quando o MEGA voltar
    mega.falhar = False
    assert (await _aprovar(client, c)).status_code == 200


async def test_desligado_por_padrao_e_so_o_gerente_listado_aprova(
    client: AsyncClient, db: AsyncSession, cenario, mega, monkeypatch
):
    assert get_settings().__class__.model_fields["marketing_plantao_gerentes"].default == ""
    c, _ = await _video(db, cenario, nome="pendente")
    await _gerente(db, nome="Gerentão", senha="e" * 64, areas=("marketing", "pedidos"))

    # outro gerente com a área Marketing lê, e não aprova
    r = await _aprovar(client, c, senha="e" * 64)
    assert r.status_code == 403
    assert r.json()["detail"] == {"code": "plantao_desligado"}
    assert (await client.get(f"{PLANTAO}/estado", headers=_h("e" * 64))).json()["aprova"] is False

    # sem nome nenhum na configuração, nem o gerente de marketing
    monkeypatch.setattr(get_settings(), "marketing_plantao_gerentes", "")
    r = await _aprovar(client, c)
    assert r.status_code == 403
    assert (await client.get(f"{PLANTAO}/pendentes", headers=_h())).status_code == 200
    assert (await _ver(db, c)).aprovado is None
    assert mega.envios == [] and await _eventos(db) == []

    listados = f" outro , {GERENTE.upper()} "
    monkeypatch.setattr(get_settings(), "marketing_plantao_gerentes", listados)
    assert (await _aprovar(client, c)).status_code == 200


async def test_o_motivo_e_a_nota_sao_obrigatorios(
    client: AsyncClient, db: AsyncSession, cenario
):
    c, _ = await _video(db, cenario, nome="pendente")
    for motivo in (None, "", "   ", "curto", "x" * 501):
        corpo = {"creative_id": str(c.id), "nota": NOTA}
        corpo |= {} if motivo is None else {"motivo": motivo}
        r = await client.post(f"{PLANTAO}/aprovar", headers=_h(), json=corpo)
        assert r.status_code == 422, motivo
    for nota in (None, "alta", -1, 101):
        corpo = {"creative_id": str(c.id), "motivo": MOTIVO}
        corpo |= {} if nota is None else {"nota": nota}
        r = await client.post(f"{PLANTAO}/aprovar", headers=_h(), json=corpo)
        assert r.status_code == 422, nota
    assert (await _ver(db, c)).aprovado is None
    # nota quebrada aparece com vírgula no recado
    r = await client.post(
        f"{PLANTAO}/aprovar",
        headers=_h(),
        json={"creative_id": str(c.id), "motivo": MOTIVO, "nota": 16.5},
    )
    assert r.status_code == 200, r.text
    assert "Nota 16,5." in (await _ver(db, c)).feedback


async def test_sem_conta_no_automatico_o_plantao_nao_aprova(
    client: AsyncClient, db: AsyncSession, make_user, relogio
):
    await _gerente(db)
    marca = await _marca(db, "charlots", "poofy", com_conta=False)
    await _produto(db, make_user)
    relogio(11, 50)
    c, _ = await _video(db, marca, nome="pendente")
    r = await _aprovar(client, c)
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "sem_conta_automatica")


async def test_ele_sobe_e_o_outro_aprova(client: AsyncClient, db: AsyncSession, cenario, mega):
    """O caminho inteiro: a equipe OpenBot entrega pela porta das agências, com a senha da
    digital, e o gerente do plantão acha, baixa e aprova com a senha da porta dos gerentes."""
    video = b"\x00\x00\x00\x18ftypmp42" + b"com licenca" * 20
    r = await client.post(
        f"{PORTAL}/criativos/proposta",
        headers={"X-Portal-Token": SENHA_OPENBOT},
        data={"titulo": "Com Licença", "marca": "poofy", "sku": "b060.20"},
        files={"files": ("com_licenca.mp4", video, "video/mp4")},
    )
    assert r.status_code == 200, r.text
    db.add(MarketingLegendaModelo(marca_id=cenario.id, texto="Charlots: {{ produto }}"))
    await db.commit()

    pendentes = (await client.get(f"{PLANTAO}/pendentes", headers=_h())).json()["marcas"][-1]
    (item,) = pendentes["itens"]
    assert (item["id"], item["equipe"], item["pode"]) == (r.json()["id"], "OpenBot", True)
    baixado = await client.get(item["videos"][0]["baixar"], headers=_h())
    assert baixado.content == video

    r = await client.post(
        f"{PLANTAO}/aprovar",
        headers=_h(),
        json={"creative_id": item["id"], "motivo": MOTIVO, "nota": NOTA},
    )
    assert r.status_code == 200, r.text
    linha = await db.get(MarketingCreative, UUID(item["id"]))
    await db.refresh(linha)
    assert linha.aprovado is True
    assert mega.envios[0]["dest"] == "/Marcas/Charlots/b060"
    # a equipe vê no portal dela que foi aprovado, e por quem
    meu = (
        await client.get(f"{PORTAL}/criativos", headers={"X-Portal-Token": SENHA_OPENBOT})
    ).json()["criativos"][0]
    assert meu["aprovado"] is True
    assert meu["feedback"].startswith("Aprovado pelo plantão do OpenBot")


# ============================================================ o que cada vídeo rendeu


async def test_desempenho_por_video_e_por_conta(client: AsyncClient, db: AsyncSession, cenario):
    fora = await _marca(db, "Outra Marca", "outra")
    conta = await _conta(db, cenario)
    agora = datetime.now(UTC).replace(microsecond=0)
    postado, fp = await _video(db, cenario, nome="postado", aprovado=True, equipe="OpenBot")
    sem_leitura, fs = await _video(db, cenario, nome="sem-leitura", aprovado=True)
    cancelado, fc = await _video(db, cenario, nome="cancelado", aprovado=True)
    de_fora, ff = await _video(db, fora, nome="de-fora", aprovado=True)

    def postagem(c, f, rede, status="publicado", horas=48) -> MarketingPostagem:
        p = MarketingPostagem(
            creative_id=c.id, file_id=f.id, rede_social_id=rede.id, plataforma=rede.plataforma,
            conta=rede.conta, status=status, publicado_em=agora - timedelta(hours=horas),
            post_url="https://www.tiktok.com/@tt-poofy/video/1",
        )
        db.add(p)
        return p

    p1 = postagem(postado, fp, conta)
    postagem(sem_leitura, fs, conta, horas=2)
    postagem(cancelado, fc, conta, status="cancelado")
    postagem(de_fora, ff, await _conta(db, fora))
    await db.flush()
    for dias_atras, views in ((1, 400), (0, 950)):
        db.add(
            MarketingPostagemMetrica(
                postagem_id=p1.id, dia=agora - timedelta(days=dias_atras), plataforma="tiktok",
                conta=conta.conta, marca_id=cenario.id, views=views, curtidas=views // 10,
                compartilhamentos=7, lido_em=agora - timedelta(days=dias_atras),
            )
        )
    await db.commit()

    r = await client.get(f"{PLANTAO}/desempenho", headers=_h(), params={"marca": "charlots"})
    assert r.status_code == 200, r.text
    (bloco,) = r.json()["marcas"]
    assert (bloco["slug"], bloco["dias"]) == ("poofy", 30)
    novo, antigo = bloco["postagens"]  # da postagem mais recente para a mais antiga
    assert (novo["titulo"], novo["views"], novo["lido_em"], novo["idade_horas"]) == (
        "sem-leitura", None, None, None,
    )
    assert antigo == {
        "creative_id": str(postado.id),
        "arquivo_id": str(fp.id),
        "titulo": "postado",
        "sku": "b060.20",
        "equipe": "OpenBot",
        "tipo_conteudo": "historia",
        "plataforma": "tiktok",
        "conta": "tt-poofy",
        "publicado_em": (agora - timedelta(hours=48)).isoformat(),
        "link": "https://www.tiktok.com/@tt-poofy/video/1",
        "lido_em": agora.isoformat(),
        "idade_horas": 48.0,
        "views": 950,  # o último retrato, acumulado
        "curtidas": 95,
        "comentarios": None,
        "compartilhamentos": 7,
        "salvamentos": None,
        "alcance": None,
    }
    assert (await client.get(f"{PLANTAO}/desempenho")).status_code == 401
    r = await client.get(f"{PLANTAO}/desempenho", headers=_h(), params={"marca": "outra"})
    assert r.status_code == 404


# ============================================================ a aprovação da tela, sem mudança


@pytest.fixture
async def admin(make_user, auth_as):
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    return u


async def test_a_aprovacao_da_tela_continua_a_mesma(
    client: AsyncClient, db: AsyncSession, admin, make_user, mega
):
    """`aprovar_creative` foi dividida para o plantão usar a mesma regra: as recusas, o envio ao
    MEGA e a resposta do clique do administrador não mudaram."""
    marca = await _marca(db, "charlots", "poofy")
    api = "/api/marketing/creatives"

    sem_sku, _ = await _video(db, marca, nome="sem-sku", sku=None)
    r = await client.post(f"{api}/{sem_sku.id}/aprovar", json={"aprovado": True})
    assert (r.status_code, r.json()["detail"]) == (400, {"code": "sem_sku"})

    c, _ = await _video(db, marca, nome="video")
    r = await client.post(f"{api}/{c.id}/aprovar", json={"aprovado": True})
    assert (r.status_code, r.json()["detail"]) == (404, {"code": "produto_nao_encontrado"})

    produto = await _produto(db, make_user, pasta=None)
    r = await client.post(f"{api}/{c.id}/aprovar", json={"aprovado": True})
    assert (r.status_code, r.json()["detail"]) == (400, {"code": "produto_sem_pasta"})

    produto.fotos_path = "/Marcas/Charlots/b060"
    await db.commit()
    r = await client.post(f"{api}/{c.id}/aprovar", json={"aprovado": True, "feedback": "ótimo"})
    assert r.status_code == 200, r.text
    saida = r.json()
    assert (saida["aprovado"], saida["feedback"], saida["enviados"]) == (True, "ótimo", 1)
    assert (saida["pushed_dest"], saida["fotos_count"]) == ("/Marcas/Charlots/b060", 7)
    assert mega.envios == [{"dest": "/Marcas/Charlots/b060", "nomes": ["video.mp4"]}]
    # de novo: já foi ao MEGA, só garante o V
    r = await client.post(f"{api}/{c.id}/aprovar", json={"aprovado": True})
    assert r.status_code == 200 and len(mega.envios) == 1
    r = await client.post(f"{api}/{c.id}/aprovar", json={"aprovado": False, "feedback": "refazer"})
    assert (r.json()["aprovado"], r.json()["feedback"]) == (False, "refazer")
    # o clique da pessoa não passa pelas travas do plantão nem pelo registro dele
    assert await _eventos(db) == []
