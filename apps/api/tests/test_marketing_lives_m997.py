"""M-997 (Prévia 177, 17/12/2026): Lives — link do MEGA pelo gravador, números e horários à mão
sem apagar o que veio da plataforma, produtos Simples do Estoque e a migração 0682.

Só dados de mentira: o Estoque é um CSV escrito aqui (o serviço erp não é chamado) e os links do
MEGA são inventados.
"""

from __future__ import annotations

import asyncio
import importlib.util
import inspect
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text

from app.config import get_settings
from app.models import MarketingLive
from app.models.base import Base
from app.models.produto_cadastro import CHAVE_TAG_ENVIO, ProdutoCadastro, ProdutoCadastroTipo
from app.models.user import UserRole
from app.routers import marketing_lives as rota
from app.services import lives_produtos as lprod

API = "/api/marketing/lives"
TOKEN = "token-do-gravador-de-teste"  # noqa: S105
MEGA = "https://mega.nz/file/AbCdEfGh#" + "k" * 43
MEGA_2 = "https://mega.nz/file/ZyXwVuTs#" + "q" * 43
MEGA_PASTA = "https://mega.nz/folder/AbCdEfGh#" + "k" * 22
MEGA_SEM_CHAVE = "https://mega.nz/file/AbCdEfGh"
SHOPEE = "https://live.shopee.com.br/share?from=live&session=997"

CABECALHO = (
    "Código;Descrição;Tipo;Situação;Unidade;Custo inicial;GTIN;GTIN tributário;Peso bruto;"
    "Largura cm;Altura cm;Profundidade cm;Categoria;NCM;Origem"
)
PRODUTOS = [
    ("dg082.sp", "Mala de Mentira Azul 20", "simple", "active"),
    ("dg017", "Ácido Fictício Escova", "simple", "active"),
    ("dg050", "Kit de Mentira", "kit", "active"),
    ("dg060+dg061", "Par de Mentira", "kit", "active"),
    ("dg070", "Simples com Peças", "simple", "active"),
    ("dg080", "Inativo de Mentira", "simple", "inactive"),
    ("dg090", "Excluído de Mentira", "simple", "deleted"),
    *[(f"zz1{i:02d}", f"Produto Teste {i:02d}", "simple", "") for i in range(10)],
]
ESTRUTURA = (
    "Código;Descrição;Tipo de estoque;Componente;Quantidade\ndg070;Simples com Peças;;a001;1\n"
)


def _csv(produtos) -> str:
    linhas = [CABECALHO] + [
        f"{sku};{nome};{tipo};{sit};UN;10;;;;;;;Mala;;0" for sku, nome, tipo, sit in produtos
    ]
    return "\n".join(linhas) + "\n"


@pytest.fixture(scope="module", autouse=True)
def _monta_router():
    from app.main import app

    if not any(getattr(r, "path", "").startswith(API) for r in app.routes):
        app.include_router(rota.router)


@pytest.fixture
def token(monkeypatch):
    monkeypatch.setattr(get_settings(), "marketing_agent_token", TOKEN)
    return {"X-Agent-Token": TOKEN}


@pytest.fixture
def estoque(monkeypatch, db):
    """O Estoque de mentira: `estado["produtos"]` é a lista; `estado["fora"]` derruba o ERP."""
    estado = {"produtos": list(PRODUTOS), "fora": False, "chamadas": 0}

    async def buscar_csvs(transport=None):
        estado["chamadas"] += 1
        if estado["fora"]:
            raise lprod.CadastroErpError("ERP fora (teste)")
        return _csv(estado["produtos"]), ESTRUTURA

    async def preparar():
        tipo = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
        db.add(tipo)
        await db.flush()
        db.add_all(ProdutoCadastro(tipo_id=tipo.id, nome=t) for t in (".sp", ".cd"))
        await db.commit()

    monkeypatch.setattr(lprod, "buscar_csvs", buscar_csvs)
    lprod.esquecer()
    estado["preparar"] = preparar
    yield estado
    lprod.esquecer()


async def _admin(make_user, auth_as):
    admin = await make_user(role=UserRole.ADMIN)
    auth_as(admin)
    return admin


async def _criar(client, **campos):
    r = await client.post(API, json={"link": SHOPEE, **campos})
    assert r.status_code == 201, r.text
    return r.json()


# ─────────────────────────────────────────────── a migração 0682

ARQUIVO_0682 = Path(__file__).parents[1] / "alembic/versions/0682_lives_mega_produtos.py"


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


async def test_migration_0682_sobe_e_desce(db, make_user, auth_as, client):
    """A 0682 cria as 4 colunas (iguais ao model), depois da 0681; a live de antes fica NULL nas
    quatro; o downgrade tira só elas (a live continua) e o upgrade as põe de volta."""
    mod = _carregar(ARQUIVO_0682, "m0682")
    assert (mod.revision, mod.down_revision) == ("0682_lives_mega_produtos", "0681_cotacao_lista")
    mod.SCHEMA = Base.metadata.schema
    await _admin(make_user, auth_as)
    live = await _criar(client, produtos="Mala ABS 28")
    # M-1033: o apresentador saiu da API; a coluna ficou no banco (o downgrade não mexe nela).
    tabela = f'"{Base.metadata.schema}".marketing_lives'
    await db.execute(
        text(f"UPDATE {tabela} SET apresentador = 'Antes' WHERE id = :i"),  # noqa: S608
        {"i": live["id"]},
    )
    await db.commit()
    colunas = text(
        "SELECT column_name, data_type, is_nullable, column_default"
        " FROM information_schema.columns WHERE table_schema = :s"
        " AND table_name = 'marketing_lives' AND column_name = ANY(:c) ORDER BY column_name"
    )
    novas = ["link_mega", "metricas_manual", "produtos_codigos", "produtos_descricoes"]
    args = {"s": Base.metadata.schema, "c": novas}
    do_model = (await db.execute(colunas, args)).all()
    assert do_model == [
        ("link_mega", "text", "YES", None),
        ("metricas_manual", "jsonb", "YES", None),
        ("produtos_codigos", "jsonb", "YES", None),
        ("produtos_descricoes", "jsonb", "YES", None),
    ]
    await _rodar(db, mod, "downgrade")
    try:
        assert (await db.execute(colunas, args)).all() == []
        fica = await db.scalar(
            text(f"SELECT apresentador FROM {tabela} WHERE id = :i"),  # noqa: S608
            {"i": live["id"]},
        )
        assert fica == "Antes"
    finally:
        await _rodar(db, mod, "upgrade")
    assert (await db.execute(colunas, args)).all() == do_model
    campos = "link_mega, metricas_manual, produtos_codigos, produtos_descricoes, produtos"
    sql = f"SELECT {campos} FROM {tabela} WHERE id = :i"  # noqa: S608
    linha = (await db.execute(text(sql), {"i": live["id"]})).one()
    assert tuple(linha) == (None, None, None, None, "Mala ABS 28")


# ─────────────────────────────────────────────── o link do MEGA


async def test_link_mega_pela_janela(db, make_user, auth_as, client):
    await _admin(make_user, auth_as)
    for ruim, code in (
        ("https://drive.google.com/file/d/x", "video_link_nao_mega"),
        (MEGA_SEM_CHAVE, "video_link_sem_chave"),
        (MEGA_PASTA, "video_link_pasta_mega"),
    ):
        r = await client.post(API, json={"link": SHOPEE, "link_mega": ruim})
        assert r.status_code == 422 and r.json()["detail"]["code"] == code, ruim
    live = await _criar(client, link_mega=MEGA.removeprefix("https://"))
    assert live["link_mega"] == MEGA, "guardado com https://"
    assert "link_mega" not in live["da_plataforma"], "o colado à mão a pessoa ainda troca"
    r = await client.patch(f"{API}/{live['id']}", json={"link_mega": MEGA_2})
    assert r.status_code == 200 and r.json()["link_mega"] == MEGA_2
    r = await client.patch(f"{API}/{live['id']}", json={"link_mega": ""})
    assert r.status_code == 200 and r.json()["link_mega"] is None
    row = await db.get(MarketingLive, live["id"])
    await db.refresh(row)
    assert row.metricas_manual is None


async def test_link_mega_pelo_gravador_e_a_janela_nao_troca(db, make_user, auth_as, client, token):
    await _admin(make_user, auth_as)
    live = await _criar(client, link_mega=MEGA)  # colado à mão antes
    url = f"{API}/robo/{live['id']}/estado"
    r = await client.post(url, headers=token, json={"status": "gravando", "link_mega": "x"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "video_link_nao_mega"
    corpo = {"status": "gravando", "inicio_em": "2026-12-17T20:00:00Z"}
    assert (await client.post(url, headers=token, json=corpo)).status_code == 200
    gravada = {"status": "gravada", "fim_em": "2026-12-17T21:00:00Z", "duracao_s": 3600}
    assert (await client.post(url, headers=token, json=gravada)).status_code == 200
    # Gravada é final, mas o link do MEGA chega depois: grava só o link, sem mudar o status.
    r = await client.post(url, headers=token, json={"status": "gravada", "link_mega": MEGA_2})
    assert r.status_code == 200
    row = await db.get(MarketingLive, live["id"])
    await db.refresh(row)
    assert (row.status, row.link_mega, row.duracao_s) == ("gravada", MEGA_2, 3600)
    # Sem o link, a gravada continua final.
    assert (await client.post(url, headers=token, json={"status": "gravada"})).status_code == 409
    assert (
        await client.post(url, headers=token, json={"status": "gravando", "link_mega": MEGA})
    ).status_code == 409
    # Na janela: travado ("veio do gravador"); o mesmo link passa, outro não.
    lista = (await client.get(API)).json()
    out = next(x for x in lista if x["id"] == live["id"])
    assert "link_mega" in out["da_plataforma"]
    r = await client.patch(f"{API}/{live['id']}", json={"link_mega": MEGA})
    assert r.status_code == 409 and r.json()["detail"] == {
        "code": "veio_do_gravador",
        "campo": "link_mega",
    }
    r = await client.patch(f"{API}/{live['id']}", json={"link_mega": MEGA_2, "observacao": "ok"})
    assert r.status_code == 200 and r.json()["observacao"] == "ok"


# ─────────────────────────────────────────────── números e horários à mão


async def test_numeros_a_mao_e_o_robo_nao_apaga(db, make_user, auth_as, client, token):
    """Shopee: o robô grava sem métricas; a pessoa preenche; o robô manda métricas depois e não
    apaga o manual; o que ele manda com valor vence e trava."""
    await _admin(make_user, auth_as)
    live = await _criar(client)
    url = f"{API}/robo/{live['id']}/estado"
    corpo = {"status": "gravando", "inicio_em": "2026-12-17T20:00:00Z"}
    assert (await client.post(url, headers=token, json=corpo)).status_code == 200
    gravada = {"status": "gravada", "fim_em": "2026-12-17T21:30:00Z", "duracao_s": 5400}
    assert (await client.post(url, headers=token, json=gravada)).status_code == 200

    r = await client.patch(
        f"{API}/{live['id']}",
        json={"espectadores_media": 120, "total_espectadores": 1500, "seguidores_ganhos": 7},
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["metricas"] == {
        "espectadores_media": 120,
        "total_espectadores": 1500,
        "seguidores_ganhos": 7,
    }
    assert set(out["da_plataforma"]) == {"inicio_em", "fim_em", "duracao_s"}
    # Número negativo ou quebrado: recusado pelo formato.
    r = await client.patch(f"{API}/{live['id']}", json={"espectadores_media": -1})
    assert r.status_code == 422
    # O horário que o robô deu não muda pela janela.
    r = await client.patch(f"{API}/{live['id']}", json={"inicio_em": "2026-12-17T19:00:00Z"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "veio_da_plataforma"
    r = await client.patch(f"{API}/{live['id']}", json={"inicio_em": "2026-12-17T20:00:00Z"})
    assert r.status_code == 200, "o mesmo valor passa"

    # Na gravada, o robô não volta (só o link do MEGA entra depois).
    r = await client.post(
        url, headers=token, json={"status": "gravando", "metricas": {"curtidas": 9}}
    )
    assert r.status_code == 409, "gravada continua final para o resto"
    # Numa live gravando, o robô manda métricas: as chaves que ele não manda ficam as manuais.
    live2 = await _criar(client)
    url2 = f"{API}/robo/{live2['id']}/estado"
    r = await client.patch(
        f"{API}/{live2['id']}", json={"espectadores_media": 50, "seguidores_ganhos": 3}
    )
    assert r.status_code == 200
    metricas = {"espectadores_pico": 80, "espectadores_media": None, "curtidas": 4}
    r = await client.post(url2, headers=token, json={"status": "gravando", "metricas": metricas})
    assert r.status_code == 200
    row = await db.get(MarketingLive, live2["id"])
    await db.refresh(row)
    assert row.metricas == {
        "espectadores_pico": 80,
        "espectadores_media": 50,
        "curtidas": 4,
        "seguidores_ganhos": 3,
    }
    # A chave que o robô manda com valor vence e passa a ser "da plataforma".
    metricas = {"espectadores_pico": 90, "espectadores_media": 61}
    r = await client.post(url2, headers=token, json={"status": "gravando", "metricas": metricas})
    assert r.status_code == 200
    out = next(x for x in (await client.get(API)).json() if x["id"] == live2["id"])
    assert out["metricas"]["espectadores_media"] == 61
    assert out["metricas"]["seguidores_ganhos"] == 3
    assert "espectadores_media" in out["da_plataforma"]
    assert "seguidores_ganhos" not in out["da_plataforma"]
    r = await client.patch(f"{API}/{live2['id']}", json={"espectadores_media": 70})
    assert r.status_code == 409 and r.json()["detail"] == {
        "code": "veio_da_plataforma",
        "campo": "espectadores_media",
    }
    r = await client.patch(f"{API}/{live2['id']}", json={"espectadores_media": None})
    assert r.status_code == 409, "apagar o que o robô deu também não"
    r = await client.patch(f"{API}/{live2['id']}", json={"seguidores_ganhos": 5})
    assert r.status_code == 200 and r.json()["metricas"]["seguidores_ganhos"] == 5
    # Apagar o número à mão tira ele de metricas e de metricas_manual.
    r = await client.patch(f"{API}/{live2['id']}", json={"seguidores_ganhos": None})
    assert r.status_code == 200 and "seguidores_ganhos" not in r.json()["metricas"]

    # Revisão: o número à mão que o robô substituiu não volta quando o robô manda vazio depois.
    live3 = await _criar(client)
    url3 = f"{API}/robo/{live3['id']}/estado"
    r = await client.patch(f"{API}/{live3['id']}", json={"total_espectadores": 300})
    assert r.status_code == 200
    metricas = {"total_espectadores": 1500}
    r = await client.post(url3, headers=token, json={"status": "gravando", "metricas": metricas})
    assert r.status_code == 200
    metricas = {"total_espectadores": None, "curtidas": 2}
    r = await client.post(url3, headers=token, json={"status": "gravando", "metricas": metricas})
    assert r.status_code == 200
    row = await db.get(MarketingLive, live3["id"])
    await db.refresh(row)
    assert row.metricas == {"total_espectadores": None, "curtidas": 2}, "o 300 não volta"
    assert row.metricas_manual is None


async def test_horarios_a_mao_e_duracao(db, make_user, auth_as, client, token):
    await _admin(make_user, auth_as)
    r = await client.post(
        API,
        json={
            "link": SHOPEE,
            "inicio_em": "2026-12-17T21:00:00Z",
            "fim_em": "2026-12-17T20:00:00Z",
        },
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "fim_antes_do_inicio"
    # Sem fuso, é horário de São Paulo.
    live = await _criar(client, inicio_em="2026-12-17T20:00:00", fim_em="2026-12-17T21:45:30")
    assert live["inicio_em"].startswith("2026-12-17T23:00:00")
    assert live["duracao_s"] == 6330, "duracao_s = fim − início"
    assert live["da_plataforma"] == []
    r = await client.patch(f"{API}/{live['id']}", json={"fim_em": "2026-12-17T19:00:00"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "fim_antes_do_inicio"
    r = await client.patch(f"{API}/{live['id']}", json={"fim_em": None})
    assert r.status_code == 200 and r.json()["duracao_s"] is None
    r = await client.patch(f"{API}/{live['id']}", json={"fim_em": "2026-12-17T20:30:00-03:00"})
    assert r.status_code == 200 and r.json()["duracao_s"] == 1800
    # O início escrito à mão não vai ao gravador (para ele, a live ainda não começou).
    pend = (await client.get(f"{API}/robo/pendentes", headers=token)).json()
    assert next(x for x in pend if x["id"] == live["id"])["inicio_em"] is None
    # O robô começa: o início dele vence; a duração segue a conta (o robô não deu duração).
    url = f"{API}/robo/{live['id']}/estado"
    corpo = {"status": "gravando", "inicio_em": "2026-12-17T23:10:00Z"}
    assert (await client.post(url, headers=token, json=corpo)).status_code == 200
    row = await db.get(MarketingLive, live["id"])
    await db.refresh(row)
    assert row.inicio_em == datetime(2026, 12, 17, 23, 10, tzinfo=UTC)
    assert row.duracao_s == 1200
    pend = (await client.get(f"{API}/robo/pendentes", headers=token)).json()
    assert next(x for x in pend if x["id"] == live["id"])["inicio_em"].startswith(
        "2026-12-17T23:10"
    )
    # A duração que o robô dá vence a conta.
    gravada = {"status": "gravada", "duracao_s": 999}
    assert (await client.post(url, headers=token, json=gravada)).status_code == 200
    out = next(x for x in (await client.get(API)).json() if x["id"] == live["id"])
    assert out["duracao_s"] == 999
    assert {"inicio_em", "duracao_s"} <= set(out["da_plataforma"])
    assert "fim_em" not in out["da_plataforma"], "o fim à mão a pessoa ainda troca"


async def test_horarios_revisao(db, make_user, auth_as, client, token):
    """Revisão: o horário sem fuso que o robô manda não derruba a rota (500) quando há horário à
    mão (vale UTC, como o banco já guardava); a janela compara Início e Fim até o minuto."""
    await _admin(make_user, auth_as)
    live = await _criar(client, fim_em="2026-12-17T21:00:00")
    url = f"{API}/robo/{live['id']}/estado"
    corpo = {"status": "gravando", "inicio_em": "2026-12-17T23:20:00"}
    r = await client.post(url, headers=token, json=corpo)
    assert r.status_code == 200, r.text
    row = await db.get(MarketingLive, live["id"])
    await db.refresh(row)
    assert row.inicio_em == datetime(2026, 12, 17, 23, 20, tzinfo=UTC)
    assert row.duracao_s == 2400, "21:00 SP (00:00 UTC) − 23:20 UTC"
    # Início da plataforma com segundos; o Fim à mão no mesmo minuto passa.
    live = await _criar(client)
    url = f"{API}/robo/{live['id']}/estado"
    corpo = {"status": "gravando", "inicio_em": "2026-12-17T23:00:35Z"}
    assert (await client.post(url, headers=token, json=corpo)).status_code == 200
    r = await client.patch(f"{API}/{live['id']}", json={"fim_em": "2026-12-17T20:00:00"})
    assert r.status_code == 200, r.text
    assert r.json()["duracao_s"] == 0
    r = await client.patch(f"{API}/{live['id']}", json={"fim_em": "2026-12-17T19:59:00"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "fim_antes_do_inicio"


async def test_live_so_do_robo_como_antes(db, make_user, auth_as, client, token):
    """Sem nada à mão, o robô grava como antes (métricas inteiras dele, a duração dele)."""
    await _admin(make_user, auth_as)
    live = await _criar(client)
    url = f"{API}/robo/{live['id']}/estado"
    corpo = {"status": "gravando", "inicio_em": "2026-12-17T20:00:00Z", "metricas": {"a": 1}}
    assert (await client.post(url, headers=token, json=corpo)).status_code == 200
    corpo = {"status": "gravada", "fim_em": "2026-12-17T21:00:00Z", "metricas": {"b": None}}
    assert (await client.post(url, headers=token, json=corpo)).status_code == 200
    row = await db.get(MarketingLive, live["id"])
    await db.refresh(row)
    assert row.metricas == {"b": None} and row.duracao_s is None
    assert row.metricas_manual is None and row.link_mega is None


# ─────────────────────────────────────────────── produtos do Estoque


async def test_busca_de_produtos(db, make_user, auth_as, client, estoque):
    await estoque["preparar"]()
    leitor = await make_user(permissions={"marketing_lives": {"view": True}})
    auth_as(leitor)
    assert (await client.get(f"{API}/produtos", params={"q": "mala"})).status_code == 403
    editor = await make_user(permissions={"marketing_lives": {"view": True, "edit": True}})
    auth_as(editor)
    r = await client.get(f"{API}/produtos", params={"q": "mala"})
    assert r.status_code == 200
    assert r.json() == [{"codigo": "dg082", "descricao": "Mala de Mentira Azul 20"}]
    # Sem acento, pelo código, só Simples ativos, um por número sem a tag.
    acido = [{"codigo": "dg017", "descricao": "Ácido Fictício Escova"}]
    assert (await client.get(f"{API}/produtos", params={"q": "acido ficticio"})).json() == acido
    assert (await client.get(f"{API}/produtos", params={"q": "DG017"})).json() == acido
    for fora in ("kit de mentira", "par de mentira", "com peças", "inativo", "excluído"):
        assert (await client.get(f"{API}/produtos", params={"q": fora})).json() == [], fora
    # Até 8, A–Z pela Descrição.
    r = (await client.get(f"{API}/produtos", params={"q": "teste"})).json()
    assert [x["descricao"] for x in r] == [f"Produto Teste {i:02d}" for i in range(8)]
    tudo = (await client.get(f"{API}/produtos")).json()
    assert [x["codigo"] for x in tudo][:2] == ["dg017", "dg082"]
    # O código colado com a tag acha o produto (revisão).
    mala = [{"codigo": "dg082", "descricao": "Mala de Mentira Azul 20"}]
    assert (await client.get(f"{API}/produtos", params={"q": "DG082.sp"})).json() == mala
    assert estoque["chamadas"] == 1, "guardado por 60 s"
    lprod.esquecer()
    estoque["fora"] = True
    r = await client.get(f"{API}/produtos", params={"q": "mala"})
    assert r.status_code == 503 and r.json()["detail"]["code"] == "estoque_fora_do_ar"


async def test_tag_sem_ponto_e_uma_leitura_por_vez(db, make_user, auth_as, client, estoque):
    """Revisão: da lista "Tag de envio" só valem as que começam com ponto (como o ERP): um nome
    solto ("4") não junta dg054 e dg05. Com o guardado vencido, as buscas que chegam juntas fazem
    uma leitura só do Estoque."""
    await estoque["preparar"]()
    sql = f"SELECT id FROM {Base.metadata.schema}.produto_cadastro_tipos WHERE chave = :c"  # noqa: S608
    tipo = (await db.execute(text(sql), {"c": CHAVE_TAG_ENVIO})).scalar_one()
    db.add(ProdutoCadastro(tipo_id=tipo, nome="4"))
    await db.commit()
    estoque["produtos"] += [
        ("dg054", "Quatro de Mentira", "simple", "active"),
        ("dg05", "Cinco de Mentira", "simple", "active"),
    ]
    await _admin(make_user, auth_as)
    r = (await client.get(f"{API}/produtos", params={"q": "de mentira dg05"})).json()
    assert r == [
        {"codigo": "dg05", "descricao": "Cinco de Mentira"},
        {"codigo": "dg054", "descricao": "Quatro de Mentira"},
    ]
    assert estoque["chamadas"] == 1
    lprod.esquecer()
    respostas = await asyncio.gather(
        *(client.get(f"{API}/produtos", params={"q": q}) for q in ("m", "ma", "mal", "mala"))
    )
    assert [x.status_code for x in respostas] == [200] * 4
    assert estoque["chamadas"] == 2, "as quatro letras, uma leitura"


async def test_produtos_da_live(db, make_user, auth_as, client, estoque):
    await estoque["preparar"]()
    await _admin(make_user, auth_as)
    for codigo, code in (
        ("dg050", "produto_nao_simples"),  # Kit
        ("dg060+dg061", "produto_nao_simples"),  # com "+"
        ("dg070", "produto_nao_simples"),  # Simples com peças (estrutura)
        ("dg080", "produto_nao_simples"),  # inativo
        ("dg090", "produto_nao_encontrado"),  # excluído
        ("dg999", "produto_nao_encontrado"),  # não existe
    ):
        r = await client.post(API, json={"link": SHOPEE, "produtos_codigos": ["dg017", codigo]})
        assert r.status_code == 422, codigo
        assert r.json()["detail"] == {"code": code, "codigo": codigo}
    live = await _criar(
        client, produtos_codigos=["DG082.sp", "dg017", "dg082"], produtos="texto de antes"
    )
    assert live["produtos_codigos"] == ["dg082", "dg017"], "sem a tag, sem repetir, na ordem"
    assert live["produtos_lista"] == [
        {"codigo": "dg082", "descricao": "Mala de Mentira Azul 20"},
        {"codigo": "dg017", "descricao": "Ácido Fictício Escova"},
    ]
    assert live["produtos"] == "texto de antes", "o texto antigo fica"
    # O produto muda de nome e outro é excluído no Estoque: a live mostra o que foi escolhido, e
    # salvar a live de novo (sem produto novo) nem pergunta ao Estoque.
    lprod.esquecer()
    estoque["fora"] = True
    r = await client.patch(
        f"{API}/{live['id']}", json={"observacao": "x", "produtos_codigos": ["dg082", "dg017"]}
    )
    assert r.status_code == 200 and r.json()["produtos_lista"] == live["produtos_lista"]
    # Produto novo com o Estoque fora: 503, nada muda.
    r = await client.patch(f"{API}/{live['id']}", json={"produtos_codigos": ["zz100"]})
    assert r.status_code == 503 and r.json()["detail"]["code"] == "estoque_fora_do_ar"
    lprod.esquecer()
    estoque["fora"] = False
    estoque["produtos"] = [p for p in PRODUTOS if p[0] != "dg017"]
    r = await client.patch(f"{API}/{live['id']}", json={"produtos_codigos": ["dg017", "zz100"]})
    assert r.status_code == 200
    assert r.json()["produtos_lista"] == [
        {"codigo": "dg017", "descricao": "Ácido Fictício Escova"},
        {"codigo": "zz100", "descricao": "Produto Teste 00"},
    ]
    # Tirar todos.
    r = await client.patch(f"{API}/{live['id']}", json={"produtos_codigos": []})
    assert r.status_code == 200
    assert (r.json()["produtos_codigos"], r.json()["produtos_lista"]) == ([], [])
    # A live antiga (sem produto escolhido) vem com as listas vazias.
    antiga = await _criar(client, produtos="Mala ABS 28")
    assert (antiga["produtos_codigos"], antiga["produtos_lista"]) == ([], [])


# ─────────────────────────────────────────────── a lista


async def test_lista_mostra_500_por_padrao(db, make_user, auth_as, client):
    await _admin(make_user, auth_as)
    assert inspect.signature(rota.listar).parameters["limit"].default == 500
    base = datetime(2026, 1, 1, tzinfo=UTC)
    db.add_all(
        MarketingLive(
            plataforma="tiktok",
            link=f"https://www.tiktok.com/@mentira{i}/live",
            status="gravada",
            created_at=base + timedelta(minutes=i),
        )
        for i in range(501)
    )
    await db.commit()
    lista = (await client.get(API)).json()
    assert len(lista) == 500
    assert lista[0]["link"].endswith("@mentira500/live"), "a mais nova primeiro"
    assert len((await client.get(API, params={"limit": 1000})).json()) == 501
