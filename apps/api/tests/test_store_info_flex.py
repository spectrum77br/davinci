# ruff: noqa: S608 — o schema é o do teste (conftest), não do usuário.
"""Cadastros › Contas, coluna Flex (M-357, 03/12/2026, migration 0557).

- A rota de Contas grava e devolve `flex_tag` (".sp" ou null): só ML e Shopee, só tag de Cadastros
  › Tag de envio, só administrador; renomear a tag acompanha; os campos "em uso" não são tocados.
- A tag no Flex de alguma conta (escolhida ou em uso, arquivada também) não sai nem muda de tipo.
- O Histórico mostra quem mudou, de e para, com a conta e a tag pelo nome.
- Sem a tabela no banco: a lista sai sem `flex_tag`, o PATCH e a lixeira da tag ficam como antes.
- A migration cria a tabela igual ao model; a carga do EXEMPLO não troca o já escolhido.
"""

from __future__ import annotations

import asyncio
import importlib.util
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import select, text, update

from app.config import get_settings
from app.historico import leitura
from app.historico.contexto import MARCAR_TRANSACAO
from app.models import (
    HistoricoAlteracao,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    StoreInfo,
    StoreInfoFlex,
    UserRole,
)
from app.models.base import Base
from app.security.jwt import issue_session_token
from app.services import produto_cadastros as svc
from app.services import store_info_flex as flex
from scripts import store_info_flex_carga_m357 as carga

pytestmark = pytest.mark.asyncio

SCHEMA = get_settings().database_schema
URL = "/api/pricing/store-info"
VER = {"lojas_info": {"view": True, "edit": True, "delete": True}}


class Cenario:
    admin = None
    tags: dict[str, uuid.UUID]
    tipos: dict[str, uuid.UUID]
    contas: dict[str, uuid.UUID]


@pytest.fixture
async def c(db, make_user, auth_as, monkeypatch) -> Cenario:
    async def erp(tags=None):  # ninguém termina com a tag: a lixeira não pede confirmação
        return {"categories": {}, "tags": dict.fromkeys(tags or [], 0)}

    monkeypatch.setattr(svc, "uso_no_erp", erp)
    x = Cenario()
    x.admin = await make_user(role=UserRole.ADMIN, permissions=VER)
    auth_as(x.admin)
    tipos = {
        "tag": ProdutoCadastroTipo(nome="Tag de envio", chave="tag_envio"),
        "livre": ProdutoCadastroTipo(nome="Outro"),
    }
    db.add_all(tipos.values())
    await db.flush()
    tags = {n: ProdutoCadastro(tipo_id=tipos["tag"].id, nome=n) for n in (".cd", ".sp", ".ra")}
    contas = {
        "ml": StoreInfo(user_id=x.admin.id, platform="ml", account_name="atlas"),
        "ml2": StoreInfo(user_id=x.admin.id, platform="mercadolivre", account_name="kfa"),
        "shopee": StoreInfo(user_id=x.admin.id, platform="shopee", account_name="atlas"),
        "amazon": StoreInfo(user_id=x.admin.id, platform="amazon", account_name="nexus"),
    }
    db.add_all([*tags.values(), *contas.values()])
    await db.commit()
    x.tags = {n: t.id for n, t in tags.items()}
    x.tipos = {n: t.id for n, t in tipos.items()}
    x.contas = {n: s.id for n, s in contas.items()}
    return x


async def _patch(client, c: Cenario, conta: str, **corpo):
    return await client.patch(f"{URL}/{c.contas[conta]}", json=corpo)


async def _lista(client, arquivadas: bool = False) -> dict[str, dict]:
    r = await client.get(URL, params={"archived": arquivadas})
    assert r.status_code == 200, r.text
    return {x["id"]: x for x in r.json()}


async def _linhas(db) -> dict[uuid.UUID, uuid.UUID | None]:
    q = select(StoreInfoFlex.store_info_id, StoreInfoFlex.flex_tag_id)
    return dict((await db.execute(q)).tuples().all())


# ================================================================ a rota de Contas


async def test_escolhe_troca_e_desmarca(client, db, c):
    assert {x["flex_tag"] for x in (await _lista(client)).values()} == {None}
    assert await _linhas(db) == {}
    for tag in (".sp", ".cd", None, ".sp"):
        r = await _patch(client, c, "ml", flex_tag=tag)
        assert r.status_code == 200, r.text
        assert r.json()["flex_tag"] == tag
        assert (await _lista(client))[str(c.contas["ml"])]["flex_tag"] == tag
    # o ML da conta criada na tela ("mercadolivre") e a Shopee também têm Flex
    for conta in ("ml2", "shopee"):
        assert (await _patch(client, c, conta, flex_tag=".cd")).json()["flex_tag"] == ".cd"
    # mexer em outro campo não apaga; renomear a tag acompanha
    assert (await _patch(client, c, "ml", observation="oi")).json()["flex_tag"] == ".sp"
    r = await client.patch(
        f"/api/produto-cadastros/{c.tags['.sp']}", json={"nome": ".sb", "confirmar": True}
    )
    assert r.status_code == 200, r.text
    assert (await _lista(client))[str(c.contas["ml"])]["flex_tag"] == ".sb"
    # desmarcar o que nunca foi marcado não cria linha
    assert (await client.post(URL, json={"platform": "ml"})).json()["flex_tag"] is None
    antes = await _linhas(db)
    nova = next(i for i in await _lista(client) if uuid.UUID(i) not in c.contas.values())
    assert (await client.patch(f"{URL}/{nova}", json={"flex_tag": None})).status_code == 200
    assert await _linhas(db) == antes


async def test_recusas(client, db, c, make_user, auth_as):
    assert (await _patch(client, c, "ml", flex_tag=".sp")).status_code == 200
    for conta, tag, code in (
        ("ml", ".xx", "tag_fora_do_cadastro"),
        ("ml", "", "tag_fora_do_cadastro"),
        ("amazon", ".sp", "plataforma_sem_flex"),
        ("amazon", None, "plataforma_sem_flex"),
    ):
        r = await _patch(client, c, conta, flex_tag=tag, observation="não grava")
        assert (r.status_code, r.json()["detail"]["code"]) == (422, code)
    # categoria e outros cadastros não são tag de envio
    db.add(ProdutoCadastro(tipo_id=c.tipos["livre"], nome="Azul"))
    await db.commit()
    assert (await _patch(client, c, "ml", flex_tag="Azul")).status_code == 422
    lista = await _lista(client)
    assert lista[str(c.contas["ml"])]["flex_tag"] == ".sp"
    assert {x["observation"] for x in lista.values()} == {None}
    # só administrador grava; quem só vê lê a coluna
    auth_as(await make_user(permissions=VER))
    assert (await _patch(client, c, "ml", flex_tag=".cd")).status_code == 403
    auth_as(c.admin)
    assert await _linhas(db) == {c.contas["ml"]: c.tags[".sp"]}


async def test_em_uso_e_do_robo_e_a_conta_leva_a_linha(client, db, c):
    quando = datetime(2026, 12, 1, 12, tzinfo=UTC)
    db.add(
        StoreInfoFlex(
            store_info_id=c.contas["ml"],
            tag_em_uso=".ra",
            cidade_em_uso="São Bernardo do Campo",
            em_uso_desde=quando,
        )
    )
    await db.commit()
    q = select(StoreInfoFlex.tag_em_uso, StoreInfoFlex.cidade_em_uso, StoreInfoFlex.em_uso_desde)
    # A tela só tira de uso, com "—" (M-370).
    for tag, em_uso in [(".sp", (".ra", "São Bernardo do Campo", quando)), (None, (None,) * 3)]:
        assert (await _patch(client, c, "ml", flex_tag=tag)).json()["flex_tag"] == tag
        assert (await db.execute(q)).tuples().all() == [em_uso]
    assert (await client.delete(f"{URL}/{c.contas['ml']}")).status_code == 204
    assert await _linhas(db) == {}


async def test_conta_que_sai_do_flex_perde_a_escolha(client, db, c):
    """Na Amazon a coluna é "—" sem clique: a escolha que ficasse prenderia a tag para sempre."""
    assert (await _patch(client, c, "shopee", flex_tag=".cd")).status_code == 200
    assert (await _patch(client, c, "shopee", platform="mercadolivre")).json()["flex_tag"] == ".cd"
    assert (await _patch(client, c, "shopee", platform="amazon")).json()["flex_tag"] is None
    assert await _linhas(db) == {c.contas["shopee"]: None}


# ================================================================ excluir a tag de envio


async def _tag_url(c: Cenario, tag: str) -> str:
    return f"/api/produto-cadastros/{c.tags[tag]}"


async def test_tag_no_flex_nao_sai(client, db, c):
    url = await _tag_url(c, ".cd")
    esperado = (
        "A tag .cd está no Flex de 1 conta: ML kfa. Troque em Cadastros › Contas antes de excluir."
    )
    assert (await _patch(client, c, "ml2", flex_tag=".cd")).status_code == 200
    r = await client.get(f"{url}/uso")
    assert (r.json()["bloqueia"], r.json()["mensagem"]) == (True, esperado)
    for tentativa in (
        client.delete(f"{url}?confirmar=true"),
        client.patch(url, json={"tipo_id": str(c.tipos["livre"]), "confirmar": True}),
    ):
        r = await tentativa
        assert r.status_code == 409, r.text
        assert r.json()["detail"] == {"code": "tag_no_flex", "mensagem": esperado}
    # a arquivada e a "em uso" (com ou sem o ponto) também seguram
    assert (await _patch(client, c, "ml2", flex_tag=None)).status_code == 200
    await db.execute(
        update(StoreInfo)
        .where(StoreInfo.id == c.contas["shopee"])
        .values(archived_at=datetime.now(UTC))
    )
    db.add(StoreInfoFlex(store_info_id=c.contas["shopee"], flex_tag_id=c.tags[".cd"]))
    db.add(StoreInfoFlex(store_info_id=c.contas["ml"], tag_em_uso="CD"))
    await db.commit()
    detalhe = (await client.delete(f"{url}?confirmar=true")).json()["detail"]
    assert detalhe["mensagem"].startswith(
        "A tag .cd está no Flex de 2 contas: ML atlas e Shopee atlas. Troque"
    )
    # sem uso, sai
    assert (await client.delete(await _tag_url(c, ".ra"))).status_code == 204


async def test_a_corrida_da_lixeira_quem_segura_e_o_banco(client, db, c, monkeypatch):
    db.add(StoreInfoFlex(store_info_id=c.contas["ml"], flex_tag_id=c.tags[".cd"]))
    await db.commit()
    de_verdade, vezes = flex.contas_com_a_tag, []

    async def ninguem_na_1a(*args):
        vezes.append(1)
        return [] if len(vezes) == 1 else await de_verdade(*args)

    monkeypatch.setattr(flex, "contas_com_a_tag", ninguem_na_1a)
    r = await client.delete(await _tag_url(c, ".cd"))
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["code"] == "tag_no_flex"
    assert "de 1 conta: ML atlas." in r.json()["detail"]["mensagem"]

    # a conta foi desmarcada logo depois de o banco barrar: a releitura não acha ninguém
    async def ninguem(*args):
        return []

    monkeypatch.setattr(flex, "contas_com_a_tag", ninguem)
    r = await client.delete(await _tag_url(c, ".cd"))
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == {
        "code": "tag_no_flex",
        "mensagem": "A tag .cd acabou de ser usada no Flex de uma conta. Tente de novo.",
    }


async def test_trocar_o_tipo_prende_a_tag_e_a_escolha_espera(client, db, c, monkeypatch):
    """A escolha chega depois da conferência da troca de tipo e antes do commit dela."""
    escolha: list[asyncio.Task] = []

    async def erp(tags=None):
        escolha.append(asyncio.create_task(_patch(client, c, "ml", flex_tag=".ra")))
        await asyncio.wait(escolha, timeout=0.5)
        return {"categories": {}, "tags": {}}

    monkeypatch.setattr(svc, "uso_no_erp", erp)
    r = await client.patch(await _tag_url(c, ".ra"), json={"tipo_id": str(c.tipos["livre"])})
    assert r.status_code == 200, r.text
    r = await escolha[0]
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "tag_fora_do_cadastro")
    assert await _linhas(db) == {}


async def test_trocar_o_tipo_espera_a_escolha_em_andamento(client, db, c):
    db.add(StoreInfoFlex(store_info_id=c.contas["ml"], flex_tag_id=c.tags[".ra"]))
    await db.flush()  # escolheu, mas ainda não gravou
    troca = asyncio.create_task(
        client.patch(await _tag_url(c, ".ra"), json={"tipo_id": str(c.tipos["livre"])})
    )
    await asyncio.wait([troca], timeout=0.5)
    await db.commit()
    r = await troca
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["code"] == "tag_no_flex"


async def test_outro_cadastro_preso_no_flex_tambem_recusa(client, db, c):
    """A conta que ficou com um nome que não é mais tag de envio: 409 com a conta, e não erro."""
    db.add(StoreInfoFlex(store_info_id=c.contas["ml"], flex_tag_id=c.tags[".ra"]))
    tag = update(ProdutoCadastro).where(ProdutoCadastro.id == c.tags[".ra"])
    await db.execute(tag.values(tipo_id=c.tipos["livre"]))
    await db.commit()
    r = await client.delete(f"{await _tag_url(c, '.ra')}?confirmar=true")
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["code"] == "tag_no_flex"
    assert "de 1 conta: ML atlas." in r.json()["detail"]["mensagem"]


async def test_mensagem_ate_5_contas_e_mais_n():
    fim = " Troque em Cadastros › Contas antes de excluir."
    cd = ["ML forpaper", "ML kfa", "ML marquezini", "ML poofy"]
    assert flex.mensagem_em_uso(".cd", cd) == (
        "A tag .cd está no Flex de 4 contas: ML forpaper, ML kfa, ML marquezini e ML poofy." + fim
    )
    assert flex.mensagem_em_uso(".sp", list("abcde")).endswith("5 contas: a, b, c, d e e." + fim)
    assert flex.mensagem_em_uso(".sp", list("abcdfgh")).endswith(
        "7 contas: a, b, c, d, f e mais 2." + fim
    )


# ================================================================ Histórico


async def _historico(db) -> list[dict]:
    q = select(HistoricoAlteracao).where(HistoricoAlteracao.tabela == "store_info_flex")
    linhas = (await db.execute(q.order_by(HistoricoAlteracao.id))).scalars().all()
    nomes = await leitura.nomes_de_fk(db, linhas)
    return [leitura.alteracao_out(a, nomes) | {"ator": a.ator_id} for a in linhas]


async def test_historico_mostra_quem_de_e_para(client, db, c, auth_as):
    """Pelo login de verdade (cookie): é o caminho que diz ao Histórico quem é."""
    auth_as(None)
    token, _, _ = issue_session_token(sub=c.admin.open_id, role=c.admin.role.value)
    client.cookies.set(get_settings().cookie_name, token)
    for tag in (".sp", ".cd", None):
        r = await _patch(client, c, "ml", flex_tag=tag, observation=f"obs {tag}")
        assert r.status_code == 200, r.text
    saida = await _historico(db)
    assert [(a["verbo"], a["entidade"], a["item"]) for a in saida] == [
        ("alterou", "Flex da conta (Cadastros › Contas)", "atlas")
    ] * 3
    assert {str(a["ator"]) for a in saida} == {str(c.admin.id)}
    assert [[(x["nome"], x["antes"], x["depois"]) for x in a["campos"]] for a in saida] == [
        [("Flex (tag de envio)", "—", ".sp")],
        [("Flex (tag de envio)", ".sp", ".cd")],
        [("Flex (tag de envio)", ".cd", "—")],
    ]
    # o resto do mesmo PATCH continua no Histórico (a 1ª escolha não o desliga)
    obs = select(HistoricoAlteracao.depois).where(HistoricoAlteracao.tabela == "store_info")
    assert [d["observation"] for d in (await db.execute(obs)).scalars()] == [
        "obs .sp",
        "obs .cd",
        "obs None",
    ]


async def test_historico_da_linha_criada_e_apagada_tambem_e_legivel(db, c):
    marca = {"ator": str(c.admin.id), "req": str(uuid.uuid4())}
    await db.execute(MARCAR_TRANSACAO, marca)
    db.add(StoreInfoFlex(store_info_id=c.contas["ml"], flex_tag_id=c.tags[".sp"]))
    await db.flush()
    await db.execute(text(f'DELETE FROM "{SCHEMA}".store_info_flex'))
    await db.commit()
    criou, excluiu = await _historico(db)
    assert (criou["verbo"], criou["item"]) == ("criou", "atlas")
    assert {(x["nome"], x["depois"]) for x in criou["campos"]} == {
        ("Conta", "atlas"),
        ("Flex (tag de envio)", ".sp"),
    }
    assert (excluiu["verbo"], excluiu["item"]) == ("excluiu", "atlas")


# ================================================================ o código no ar sem a tabela


async def test_sem_a_tabela_tudo_como_antes(client, db, c):
    await db.execute(text(f'ALTER TABLE "{SCHEMA}".store_info_flex RENAME TO sem_flex'))
    await db.commit()
    try:
        assert not any("flex_tag" in x for x in (await _lista(client)).values())
        r = await _patch(client, c, "ml", flex_tag=".sp", observation="grava")
        assert r.status_code == 200, r.text
        assert "flex_tag" not in r.json() and r.json()["observation"] == "grava"
        assert (await _patch(client, c, "amazon", flex_tag=".sp")).status_code == 200
        assert (await _patch(client, c, "shopee", platform="amazon")).status_code == 200
        r = await client.post(URL, json={"platform": "ml", "account_name": "nova"})
        assert r.status_code == 201 and "flex_tag" not in r.json()
        url = await _tag_url(c, ".ra")
        assert (await client.get(f"{url}/uso")).json()["bloqueia"] is False
        assert (await client.delete(url)).status_code == 204
        assert (await client.delete(f"{URL}/{c.contas['ml']}")).status_code == 204
        falas: list[str] = []
        assert await carga.rodar(db, gravar=True, saida=falas.append) is None
        assert "migration 0557" in falas[0]
    finally:
        await db.rollback()
        await db.execute(text(f'ALTER TABLE "{SCHEMA}".sem_flex RENAME TO store_info_flex'))
        await db.commit()


# ================================================================ a carga do EXEMPLO (item 10)


async def test_carga_do_exemplo(client, db, c):
    # atlas do ML já escolhida na tela; kfa desmarcada na tela; as outras 12 do EXEMPLO criadas.
    assert (await _patch(client, c, "ml", flex_tag=".ra")).status_code == 200
    for tag in (".sp", None):
        assert (await _patch(client, c, "ml2", flex_tag=tag)).status_code == 200
    dono = c.admin.id
    novas = [
        ("ml", "Fiore "),
        ("ml", "forpaper"),
        ("ml", "marquezini"),
        ("ml", "poofy bp"),  # não é a "poofy"
        ("shopee", "atv"),
        ("shopee", "barbosa"),
        ("shopee", "fiore"),
        ("shopee", "mega"),
        ("shopee", "Victor  Mei"),
        ("shopee", "vita"),
        ("shopee", "mini"),
        ("shopee", "mini"),  # repetida
        ("amazon", "poofy"),
    ]
    db.add_all([StoreInfo(user_id=dono, platform=p, account_name=n) for p, n in novas])
    db.add(
        StoreInfo(
            user_id=dono, platform="shopee", account_name="atv", archived_at=datetime.now(UTC)
        )
    )
    await db.commit()
    antes = await _linhas(db)
    plano = await carga.rodar(db, gravar=False, saida=lambda _: None)
    assert await _linhas(db) == antes  # conferir não grava
    assert [(r, t) for r, t, _c, _t in plano.gravar] == [
        ("ML fiore", ".sp"),
        ("ML forpaper", ".cd"),
        ("ML marquezini", ".cd"),
        ("Shopee atlas", ".sp"),
        ("Shopee atv", ".sp"),
        ("Shopee barbosa", ".sp"),
        ("Shopee fiore", ".sp"),
        ("Shopee mega", ".sp"),
        ("Shopee victor mei", ".sp"),
        ("Shopee vita", ".sp"),
    ]
    assert plano.ja_tem == ["ML atlas: .ra (o EXEMPLO diz .sp)", "ML kfa: — (o EXEMPLO diz .cd)"]
    assert plano.nao_grava == [
        "ML poofy → .cd: conta não achada",
        "Shopee mini → .sp: 2 contas com esse nome",
    ]
    falas: list[str] = []
    await carga.rodar(db, gravar=True, saida=falas.append)
    assert falas[-1] == "\nGravado: 10 contas."
    depois = await _linhas(db)
    assert len(depois) == 12 and antes.items() <= depois.items()
    assert depois[c.contas["shopee"]] == c.tags[".sp"]
    # outra vez: nada
    plano = await carga.rodar(db, gravar=True, saida=falas.append)
    assert plano.gravar == [] and len(plano.ja_tem) == 12
    assert await _linhas(db) == depois


async def test_carga_confere_por_padrao_e_tem_as_14_contas():
    assert sum(len(x) for x in carga.EXEMPLO.values()) == 14
    assert carga._argumentos([]).gravar is False
    assert carga._argumentos(["conferir"]).gravar is False
    assert carga._argumentos(["--gravar"]).gravar and carga._argumentos(["gravar"]).gravar


# ================================================================ migration 0557


async def _catalogo(db, schema: str) -> dict[str, list]:
    consultas = {
        "colunas": "SELECT column_name, udt_name, is_nullable, column_default "
        "FROM information_schema.columns WHERE table_schema = :s "
        "AND table_name = 'store_info_flex' ORDER BY 1",
        "constraints": "SELECT co.conname, pg_get_constraintdef(co.oid) FROM pg_constraint co "
        "JOIN pg_class cl ON cl.oid = co.conrelid JOIN pg_namespace n ON n.oid = cl.relnamespace "
        "WHERE n.nspname = :s AND cl.relname = 'store_info_flex' ORDER BY 1",
        "indices": "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = :s "
        "AND tablename = 'store_info_flex' ORDER BY 1",
    }
    saida = {}
    for nome, sql in consultas.items():
        linhas = (await db.execute(text(sql), {"s": schema})).all()
        saida[nome] = [tuple(str(v).replace(f"{schema}.", "") for v in x) for x in linhas]
    return saida


async def test_0557_cria_igual_ao_model_e_desce(db):
    raiz = Path(__file__).resolve().parent.parent
    caminho = raiz / "alembic" / "versions" / "0557_store_info_flex.py"
    spec = importlib.util.spec_from_file_location("migration_0557", caminho)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.revision == "0557_store_info_flex"
    assert mod.down_revision == "0556_tag_envio_cidade"
    cfg = Config(str(raiz / "alembic.ini"))
    cfg.set_main_option("script_location", str(raiz / "alembic"))
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1

    def rodar(conn, passo: str) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, passo)()

    modelo = Base.metadata.schema
    r = f"{modelo}_m0557"
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{r}"'))
    for tabela in ("store_info", "produto_cadastros"):
        await db.execute(text(f'CREATE TABLE "{r}".{tabela} (id uuid PRIMARY KEY)'))
    await db.commit()
    mod.SCHEMA = r
    try:
        for _ in range(2):  # sobe, desce e sobe de novo
            await (await db.connection()).run_sync(rodar, "upgrade")
            await db.commit()
            da_migration = await _catalogo(db, r)
            assert len(da_migration["colunas"]) == 5
            assert da_migration == await _catalogo(db, modelo)
            vazia = await db.execute(text(f'SELECT count(*) FROM "{r}".store_info_flex'))
            assert vazia.scalar_one() == 0
            await (await db.connection()).run_sync(rodar, "downgrade")
            await db.commit()
            assert (await _catalogo(db, r))["colunas"] == []
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{r}" CASCADE'))
        await db.commit()
