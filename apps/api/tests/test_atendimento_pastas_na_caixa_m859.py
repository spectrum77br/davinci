# ruff: noqa: F401, F811, S608 — fixtures compartilhadas da ponte e das rotas; SQL do rascunho
"""M-859 (E, Harry 13/12/2026, Prévia 152): as pastas MARCADAS debaixo da conta na Caixa.

O dono (13/12): "Toda vez que uma pasta estiver ticada, ela aparece debaixo da conta" — no lugar
dos 4 grupos fixos (Problemas · Envios · Devolução · Informativo). A marca é
`mail_folders.na_caixa`, gravada pela caixinha de "Suas pastas" (PATCH
/api/atendimento/email/pastas/{id}, só administrador).

O que não pode falhar:
  • a carga da 0641: na "Principal — Tuta" só o nome EXATO (*problemas, devoluçoes, envio,
    informativo); nas outras caixas os nomes que os grupos procuravam; netshoes e contabilidade
    fora; rodar 2x não muda nada; a bkp guarda o de antes; o downgrade tira a coluna (a bkp fica);
  • a pasta recriada pelo Tuta (chave nova, mesmo nome) herda a marca; renomear mantém a marca
    com o nome novo; a apagada no Tuta (sumida) sai da Caixa;
  • o mesmo nome em duas caixas = UMA linha que soma as duas; a ordem A–Z do Tuta ("*" antes das
    letras); nenhuma marcada = nenhuma linha (não volta aos 4 grupos);
  • PATCH: só administrador; só a caixinha não mexe em revisada/categoria; pasta do sistema 422;
  • a soma de uma pasta em todas as contas não passa do número dela (o e-mail sem conta não conta);
  • "Suas pastas" diz o `pasta_id` e o `na_caixa` de cada pasta pessoal.
"""

from __future__ import annotations

import asyncio
import importlib.util
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import select, text

from app.models import Base, MailFolder, UserRole
from app.models.mail_atendimento import MailMessageMeta
from app.schemas.mail_v2 import SyncIn
from app.services import mail_v2
from app.services.mail_atendimento import barra_lojas, carga_na_caixa_1412, indice, pastas
from tests.test_atendimento_email_lojas import EMAIL, _pasta, _por_loja, _resposta
from tests.test_atendimento_separa_email import URL, _ids
from tests.test_atendimento_separa_email import admin as admin
from tests.test_atendimento_separa_email import quem_le as quem_le
from tests.test_atendimento_separa_email_ui import _historico
from tests.test_mail_bridge_sync import BASE_FOLDERS, account, reconcile, snapshot
from tests.test_mail_ponte import AGORA, _caixa, _config, cena, entrar, rodar

_RAIZ = Path(__file__).resolve().parent.parent
_MIGRATION = _RAIZ / "alembic" / "versions" / "0641_atendimento_pastas_na_caixa.py"
REVISAO = "0641_atendimento_pastas_na_caixa"
DOWN = "0638_pricing_resumo_melhoria_equipe"
MAIL = "/api/mail/mailboxes"


def _carregar():
    spec = importlib.util.spec_from_file_location("migration_0641", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _mover(db, conversa_id, folder: MailFolder) -> None:
    """Os e-mails da conversa na pasta (como o dono faz no Tuta)."""
    for meta in (
        await db.execute(select(MailMessageMeta).where(MailMessageMeta.conversa_id == conversa_id))
    ).scalars():
        meta.folder_id = folder.id
    await db.commit()


async def _patch(client, pasta_id, **corpo):
    return await client.patch(f"{EMAIL}/pastas/{pasta_id}", json=corpo)


async def _relida(db, pasta: MailFolder) -> MailFolder:
    return (
        await db.execute(
            select(MailFolder)
            .where(MailFolder.id == pasta.id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


# ── A migration 0641 e a carga ──────────────────────────────────────────────


def test_0641_uma_ponta_so():
    mod = _carregar()
    assert (mod.revision, mod.down_revision) == (REVISAO, DOWN)
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(_RAIZ / "alembic"))
    roteiro = ScriptDirectory.from_config(cfg)
    pontas = roteiro.get_heads()
    # Uma ponta só; a 0641 está na fila (outra pode vir por cima dela, como a 0635 da M-834).
    assert len(pontas) == 1, pontas
    assert REVISAO in {r.revision for r in roteiro.iterate_revisions(pontas[0], "base")}


def test_carga_pura_a_principal_e_o_nome_exato():
    e, d = carga_na_caixa_1412.e_principal, carga_na_caixa_1412.deve_marcar
    for label in ("Principal — Tuta", "principal - tuta", "PRINCIPAL – Tuta", " Principal—Tuta "):
        assert e(label), label
    for label in ("Geral — Tuta", "Principal", "Principal — Gmail", None):
        assert not e(label), label
    principal = "Principal — Tuta"
    for nome in ("*problemas", "devoluçoes", "envio", "informativo"):
        assert d(principal, nome), nome
    # Na Principal é o nome EXATO: os parecidos ficam de fora.
    for nome in ("problemas", "Envio", "devolucoes", "Devoluções", "netshoes", "contabilidade"):
        assert not d(principal, nome), nome
    # Nas outras caixas, os nomes que os grupos fixos procuravam (sem acento nem maiúsculas).
    for nome in ("problemas", "Problemas", "devoluçoes", "Devoluções", "devolucoes", " ENVIO "):
        assert d("Geral — Tuta", nome), nome
    assert d("Geral — Tuta", "Informativo")
    for nome in ("netshoes", "contabilidade", "envios", "envio erro", "*problemas", "problema"):
        assert not d("Geral — Tuta", nome), nome


@pytest.mark.asyncio
async def test_0641_carga_marca_roda_de_novo_sem_mudar_desce_e_sobe(db, capsys):
    mod = _carregar()
    rascunho = f"{Base.metadata.schema}_m0641"
    caixas = f'"{rascunho}".mail_mailboxes'
    folders = f'"{rascunho}".mail_folders'
    bkp = f'"{rascunho}".mail_folders_na_caixa_bkp_1412'
    await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
    await db.execute(text(f'CREATE SCHEMA "{rascunho}"'))
    await db.execute(text(f"CREATE TABLE {caixas} (id uuid PRIMARY KEY, label text NOT NULL)"))
    await db.execute(
        text(
            f"CREATE TABLE {folders} (id uuid PRIMARY KEY, mailbox_id uuid NOT NULL, "
            "nome text NOT NULL, sumiu_em timestamptz)"
        )
    )
    principal, geral = uuid.uuid4(), uuid.uuid4()
    await db.execute(
        text(f"INSERT INTO {caixas} VALUES (:p, 'Principal — Tuta'), (:g, 'Geral — Tuta')"),
        {"p": principal, "g": geral},
    )
    ids: dict[tuple[str, str], uuid.UUID] = {}
    agora = datetime.now(UTC)
    # (caixa, nome, sumida) — a Principal como está em produção (SELECT de 13/12 22:55).
    pastas_ = [
        ("p", "*problemas", False),
        ("p", "devoluçoes", False),
        ("p", "envio", False),
        ("p", "informativo", False),
        ("p", "contabilidade", False),
        ("p", "problemas", True),
        ("p", "envio erro", True),
        ("p", "Envio", False),
        ("p", "netshoes", False),
        ("g", "Problemas", False),
        ("g", "Devoluções", False),
        ("g", "envio", False),
        ("g", "informativo", False),
        ("g", "netshoes", False),
        ("g", "contabilidade", False),
        ("g", "*problemas", False),
        ("g", "devolucoes", True),
    ]
    for cx, nome, sumida in pastas_:
        fid = uuid.uuid4()
        ids[(cx, nome)] = fid
        await db.execute(
            text(f"INSERT INTO {folders} VALUES (:i, :m, :n, :s)"),
            {
                "i": fid,
                "m": principal if cx == "p" else geral,
                "n": nome,
                "s": agora if sumida else None,
            },
        )
    await db.commit()
    esperadas = {
        ids[k]
        for k in (
            ("p", "*problemas"),
            ("p", "devoluçoes"),
            ("p", "envio"),
            ("p", "informativo"),
            ("g", "Problemas"),
            ("g", "Devoluções"),
            ("g", "envio"),
            ("g", "informativo"),
        )
    }

    def _rodar(conn, passo: str) -> None:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, passo)()

    async def _passo(passo: str) -> None:
        conn = await db.connection()
        await conn.run_sync(_rodar, passo)
        await db.commit()

    async def _marcadas() -> set[uuid.UUID]:
        return set((await db.execute(text(f"SELECT id FROM {folders} WHERE na_caixa"))).scalars())

    async def _bkp() -> dict[uuid.UUID, bool]:
        return dict((await db.execute(text(f"SELECT folder_id, na_caixa_antes FROM {bkp}"))).all())

    mod.SCHEMA = rascunho
    try:
        await _passo("upgrade")
        assert await _marcadas() == esperadas
        assert await _bkp() == dict.fromkeys(esperadas, False)
        out = capsys.readouterr().out
        assert "[0641] pastas na Caixa: 0 -> 8 (8 marcada(s) agora)" in out
        assert "[0641]   marcada: Principal — Tuta › *problemas" in out
        assert "netshoes" not in out and "contabilidade" not in out

        # Rodar de novo: nada muda (nem a bkp).
        conn = await db.connection()
        r = await conn.run_sync(carga_na_caixa_1412.executar, rascunho)
        await db.commit()
        assert (r["antes"], r["depois"], r["marcadas"]) == (8, 8, [])
        assert await _marcadas() == esperadas
        assert len(await _bkp()) == 8

        # A coluna nasce false para quem chega depois (a pasta nova não é marcada pela carga).
        nova = uuid.uuid4()
        await db.execute(
            text(f"INSERT INTO {folders} (id, mailbox_id, nome) VALUES (:i, :m, 'vendas')"),
            {"i": nova, "m": geral},
        )
        await db.commit()
        assert nova not in await _marcadas()

        # Downgrade: a coluna sai, a bkp fica.
        await _passo("downgrade")
        colunas = set(
            (
                await db.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema = :s AND table_name = 'mail_folders'"
                    ),
                    {"s": rascunho},
                )
            ).scalars()
        )
        assert "na_caixa" not in colunas
        assert len(await _bkp()) == 8

        # Sobe de novo: marca as mesmas; a bkp não duplica.
        await _passo("upgrade")
        assert await _marcadas() == esperadas
        assert len(await _bkp()) == 8
    finally:
        await db.rollback()
        await db.execute(text(f'DROP SCHEMA IF EXISTS "{rascunho}" CASCADE'))
        await db.commit()


@pytest.mark.asyncio
async def test_carga_na_base_de_verdade(db, cena, capsys):
    """A carga com as tabelas de verdade (as colunas do model), a Principal e uma caixa comum."""
    s = Base.metadata.schema
    principal = _caixa(cena.dono, "Principal — Tuta", "principal@tuta.com", [], "t" * 36)
    db.add(principal)
    await db.flush()
    criadas = {}
    for caixa, nome in (
        (principal, "*problemas"),
        (principal, "problemas"),
        (principal, "contabilidade"),
        (cena.geral, "Devoluções"),
        (cena.geral, "netshoes"),
    ):
        criadas[(caixa.label, nome)] = await _pasta(db, cena, nome, caixa=caixa, na_caixa=False)
    await db.commit()
    try:
        conn = await db.connection()
        r = await conn.run_sync(carga_na_caixa_1412.executar, s)
        await db.commit()
        assert sorted(r["marcadas"]) == [
            ("Geral — Tuta", "Devoluções"),
            ("Principal — Tuta", "*problemas"),
        ]
        marcadas = {
            (p.mailbox_id, p.nome)
            for p in (
                await db.execute(
                    select(MailFolder)
                    .where(MailFolder.na_caixa.is_(True))
                    .execution_options(populate_existing=True)
                )
            ).scalars()
        }
        assert marcadas == {(principal.id, "*problemas"), (cena.geral.id, "Devoluções")}
    finally:
        await db.execute(text(f'DROP TABLE IF EXISTS "{s}".mail_folders_na_caixa_bkp_1412'))
        await db.commit()


# ── A marca acompanha a pasta ───────────────────────────────────────────────


async def test_pasta_recriada_herda_a_marca_e_renomear_mantem(db, cena):
    marcada = await _pasta(db, cena, "Problemas", na_caixa=True)
    marcada.sumiu_em = AGORA
    await db.commit()
    # O Tuta recriou a pasta (chave nova, o mesmo nome com outra grafia): herda a marca.
    nova, _ = await pastas.garantir(
        db,
        cena.geral.id,
        pastas.PastaDoEmail(chave="k-nova", nome="problemas", caminho="problemas", tipo_tuta="0"),
    )
    assert nova.na_caixa is True
    # Outro nome, ou o mesmo nome noutra caixa: nasce desmarcada.
    outra, _ = await pastas.garantir(
        db,
        cena.geral.id,
        pastas.PastaDoEmail(
            chave="k-outra", nome="problema ml", caminho="problema ml", tipo_tuta="0"
        ),
    )
    na_goslin, _ = await pastas.garantir(
        db,
        cena.goslin.id,
        pastas.PastaDoEmail(chave="k-g", nome="problemas", caminho="problemas", tipo_tuta="0"),
    )
    assert (outra.na_caixa, na_goslin.na_caixa) == (False, False)
    await db.commit()

    # Pelo conector v2 (a lista inteira de pastas): a nova com o nome marcado herda; renomear
    # (a chave não muda) mantém a marca com o nome novo.
    envio = await _pasta(db, cena, "envio", na_caixa=True)
    await db.commit()
    body = SyncIn.model_validate(
        {
            "instance": "instancia-m859-1",
            "folders": [
                {"key": "k-nova", "name": "problemas", "path": "problemas", "kind": 0},
                {"key": "envio", "name": "envios ml", "path": "envios ml", "kind": 0},
                {"key": "k-inf", "name": "Informativo", "path": "Informativo", "kind": 0},
                {"key": "k-dev", "name": "Problemas", "path": "x/Problemas", "kind": 0},
            ],
            "folders_complete": False,
        }
    )
    await mail_v2._sincronizar_pastas(db, cena.geral.id, body, datetime.now(UTC))
    await db.commit()
    envio = await _relida(db, envio)
    assert (envio.nome, envio.na_caixa) == ("envios ml", True)
    por_chave = {
        p.chave: p
        for p in (
            await db.execute(
                select(MailFolder)
                .where(MailFolder.mailbox_id == cena.geral.id)
                .execution_options(populate_existing=True)
            )
        ).scalars()
    }
    assert por_chave["k-dev"].na_caixa is True  # o mesmo nome (de outra pasta) marcado
    assert por_chave["k-inf"].na_caixa is False
    barra = await barra_lojas.pastas_da_barra(db)
    assert [(p.chave, p.nome) for p in barra.lista] == [
        ("envios ml", "envios ml"),
        ("problemas", "problemas"),
    ]
    # A linha "problemas": as ativas marcadas (a recriada e a k-dev) e a sumida de antes.
    linha = {p.chave: p for p in barra.lista}["problemas"]
    assert set(linha.ids) == {por_chave["k-nova"].id, por_chave["k-dev"].id, marcada.id}


@pytest.mark.parametrize("simultanea", [True, False])
async def test_pasta_vazia_renomeada_nao_reativa_marca_historica(db, client, account, simultanea):
    antiga = MailFolder(
        mailbox_id=account["id"],
        chave="destino",
        nome="destino",
        tipo_tuta="0",
        na_caixa=True,
        sumiu_em=None if simultanea else AGORA,
    )
    db.add(antiga)
    await db.commit()
    for segundo, nome in enumerate(("vazia", "destino")):
        folders = [*BASE_FOLDERS, {"id": "empty", "name": nome, "kind": "custom"}]
        if simultanea and segundo == 0:
            folders.append({"id": "replaced", "name": "destino", "kind": "custom"})
        r = await reconcile(
            client, account, snapshot(folders=folders, messages=[], seconds=segundo)
        )
        assert r.status_code == 200
        await db.refresh(antiga)
        assert antiga.na_caixa is (segundo == 0)
    assert antiga.sumiu_em is None
    assert "destino" not in (await barra_lojas.pastas_da_barra(db)).por_grupo


async def test_pasta_apagada_no_tuta_sai_da_caixa(db, cena, client, admin):
    inf = await _pasta(db, cena, "informativo", na_caixa=True)
    await db.commit()
    assert [g["chave"] for g in (await _resposta(client))["grupos_na_barra"]] == ["informativo"]
    inf.sumiu_em = AGORA
    await db.commit()
    r = await _resposta(client)
    assert r["grupos_na_barra"] == [] and r["pastas_na_barra"] == []
    r = await client.get(
        f"{EMAIL}/lojas/emails", params={"grupo": "informativo", "integration_id": str(cena.ml.id)}
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "grupo_email_invalido"


# ── As linhas debaixo da conta ──────────────────────────────────────────────


async def test_mesmo_nome_em_duas_caixas_e_uma_linha_que_soma(db, cena, client, admin):
    h = await _historico(db, cena)
    na_geral = await _pasta(db, cena, "problemas", na_caixa=True)
    await db.commit()
    na_goslin = await _pasta(db, cena, "Problemas", caixa=cena.goslin, na_caixa=True)
    await db.commit()
    # A da Geral é a mais antiga (o nome da linha é o dela).
    await db.execute(
        text(
            f'UPDATE "{Base.metadata.schema}".mail_folders'
            " SET created_at = now() + interval '1 hour' WHERE id = :i"
        ),
        {"i": na_goslin.id},
    )
    await db.commit()
    await _mover(db, h["ml"], na_geral)
    await _mover(db, h["oliveira"], na_goslin)
    r = await _resposta(client)
    assert r["grupos_na_barra"] == [
        {
            "chave": "problemas",
            # O nome exato da pasta ativa mais antiga.
            "rotulo": "problemas",
            "pastas": ["problemas"],
            "status": "so_contar",
            "ids": [str(na_geral.id), str(na_goslin.id)],
        }
    ]
    assert r["pastas_na_barra"] == [
        {
            "chave": "problemas",
            "nome": "problemas",
            "ids": [str(na_geral.id), str(na_goslin.id)],
            "status": "so_contar",
        }
    ]
    lojas = {(i["integration_id"] or i["store_info_id"]): i for i in r["por_loja"]}
    assert lojas[str(cena.ml.id)]["grupos"] == {
        "problemas": {"emails": 1, "abertas": 1, "aguardando": 0, "total": 1}
    }
    assert lojas[str(cena.oliveira_ml.id)]["grupos"]["problemas"]["emails"] == 1
    assert lojas[str(cena.shopee.id)]["grupos"] == {
        "problemas": {"emails": 0, "abertas": 0, "aguardando": 0, "total": 0}
    }

    def ids(loja):
        return _ids(
            client,
            caixa="email",
            filtro="todas",
            integration_id=str(loja.id),
            grupo_email="problemas",
        )

    assert await ids(cena.ml) == {h["ml"]}
    assert await ids(cena.oliveira_ml) == {h["oliveira"]}


async def test_ordem_do_tuta_asterisco_antes_das_letras(db, cena, client, admin):
    for nome in ("informativo", "envio", "Ávila", "*problemas", "Bancos", "_pendentes"):
        await _pasta(db, cena, nome, na_caixa=True)
    # A desmarcada não aparece.
    await _pasta(db, cena, "devoluçoes", na_caixa=False)
    await db.commit()
    r = await _resposta(client)
    esperado = ["*problemas", "_pendentes", "Ávila", "Bancos", "envio", "informativo"]
    assert [g["rotulo"] for g in r["grupos_na_barra"]] == esperado
    assert [p["nome"] for p in r["pastas_na_barra"]] == esperado
    assert [p["chave"] for p in r["pastas_na_barra"]] == [
        "*problemas",
        "_pendentes",
        "avila",
        "bancos",
        "envio",
        "informativo",
    ]
    for item in r["por_loja"]:
        assert list(item["grupos"]) == [p["chave"] for p in r["pastas_na_barra"]]
    # A chave com o asterisco serve de grupo nas listas.
    r = await client.get(
        f"{EMAIL}/lojas/emails", params={"grupo": "*problemas", "integration_id": str(cena.ml.id)}
    )
    assert r.status_code == 200, r.text


async def test_nenhuma_marcada_nenhuma_linha(db, cena, client, admin):
    h = await _historico(db, cena)
    # As pastas com os nomes de antes, DESMARCADAS: não voltam os 4 grupos fixos.
    for nome in ("problemas", "envio", "devoluçoes", "informativo"):
        await _pasta(db, cena, nome, na_caixa=False)
    await db.commit()
    r = await _resposta(client)
    assert r["grupos_na_barra"] == [] and r["pastas_na_barra"] == []
    assert r["por_loja"] and all(i["grupos"] == {} for i in r["por_loja"])
    for grupo in ("problemas", "envios"):
        r = await client.get(
            f"{URL}/conversas",
            params={"caixa": "email", "grupo_email": grupo, "integration_id": str(cena.ml.id)},
        )
        assert r.status_code == 422 and r.json()["detail"]["code"] == "grupo_email_invalido"
        r = await client.get(
            f"{EMAIL}/lojas/emails", params={"grupo": grupo, "integration_id": str(cena.ml.id)}
        )
        assert r.status_code == 422
    # O resto da aba continua (admin).
    assert h["ml"] in await _ids(client, caixa="email", filtro="todas")


# ── A caixinha (PATCH) ──────────────────────────────────────────────────────


async def test_caixinha_so_de_admin(db, cena, client, auth_as, make_user):
    pasta = await _pasta(db, cena, "vendas ml", na_caixa=False)
    await db.commit()
    # Quem não é administrador (com ou sem a permissão de mexer na aba): 403.
    for perms in (None, {"atendimento_email_operacao": {"view": True, "edit": True}}):
        auth_as(await make_user(role=UserRole.USER, permissions=perms or {}))
        r = await _patch(client, pasta.id, na_caixa=True)
        assert r.status_code == 403, r.text
    assert (await _relida(db, pasta)).na_caixa is False
    auth_as(cena.dono)
    r = await _patch(client, pasta.id, na_caixa=True)
    assert r.status_code == 200, r.text
    assert r.json()["na_caixa"] is True
    assert (await _relida(db, pasta)).na_caixa is True
    # A lista de pastas da aba diz a marca de cada uma.
    lista = (await client.get(f"{EMAIL}/pastas")).json()["itens"]
    assert {i["id"]: i["na_caixa"] for i in lista}[str(pasta.id)] is True
    assert all(isinstance(i["na_caixa"], bool) for i in lista)


async def test_marca_recusa_pasta_em_renomeacao_ou_ja_sumida(db, cena, client, admin):
    pasta = await _pasta(db, cena, "anterior", na_caixa=False)
    await db.commit()
    # A reconciliação segura esta linha até publicar o novo catálogo.
    await db.scalar(select(MailFolder).where(MailFolder.id == pasta.id).with_for_update())
    async with asyncio.timeout(3):
        r = await _patch(client, pasta.id, na_caixa=True)
    assert r.status_code == 409
    pasta.sumiu_em = AGORA
    await db.commit()
    r = await _patch(client, pasta.id, na_caixa=True)
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "pasta_em_atualizacao_ou_removida"
    assert (await _relida(db, pasta)).na_caixa is False
    assert (await _patch(client, uuid.uuid4(), na_caixa=True)).status_code == 404


async def test_so_a_caixinha_nao_mexe_em_revisada_nem_categoria(db, cena, client, admin):
    pasta = await _pasta(db, cena, "vendas ml", categoria="informativo", na_caixa=False)
    pasta.revisada = False
    await db.commit()
    antes = await _relida(db, pasta)
    de = (antes.ler, antes.categoria, antes.categoria_por, antes.categoria_em, antes.revisada)
    for valor in (True, False, True):
        r = await _patch(client, pasta.id, na_caixa=valor)
        assert r.status_code == 200, r.text
        corpo = r.json()
        assert corpo["na_caixa"] is valor and corpo["relidos"] == 0
        assert (corpo["revisada"], corpo["categoria"], corpo["ler"]) == (
            False,
            "informativo",
            de[0],
        )
        depois = await _relida(db, pasta)
        assert depois.na_caixa is valor
        assert (
            depois.ler,
            depois.categoria,
            depois.categoria_por,
            depois.categoria_em,
            depois.revisada,
        ) == de
    # Junto com outro campo: o caminho de sempre (revisada) e a marca, as duas coisas.
    r = await _patch(client, pasta.id, na_caixa=False, ignorar=False)
    assert r.status_code == 200, r.text
    assert r.json()["na_caixa"] is False and r.json()["revisada"] is True
    # null não mexe na marca.
    r = await _patch(client, pasta.id, na_caixa=True)
    r = await _patch(client, pasta.id, na_caixa=None)
    assert r.status_code == 200 and r.json()["na_caixa"] is True


async def test_pasta_do_sistema_nao_tem_caixinha(db, cena, client, admin):
    entrada = MailFolder(
        mailbox_id=cena.geral.id,
        chave="INBOX",
        nome="INBOX",
        caminho="INBOX",
        tipo_tuta="1",
        ler="corpo",
    )
    db.add(entrada)
    await db.commit()
    r = await _patch(client, entrada.id, na_caixa=True)
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "na_caixa_em_pasta_do_sistema"
    assert (await _relida(db, entrada)).na_caixa is False
    # Desmarcar (o que não está marcado) não dá erro.
    r = await _patch(client, entrada.id, na_caixa=False)
    assert r.status_code == 200 and r.json()["na_caixa"] is False


# ── Os números e "Suas pastas" ──────────────────────────────────────────────


async def test_soma_da_pasta_nas_contas_nao_passa_do_numero_dela(db, cena, client, admin):
    envio = await _pasta(db, cena, "envio", categoria="informativo", na_caixa=True)
    await _pasta(db, cena, "vendas ml", na_caixa=False)
    await db.commit()
    ml = {"de": "avisos@mercadolivre.com.br"}
    await entrar(db, cena.geral, pasta="envio", para=["21max@tuta.com"], **ml, assunto="Postado")
    await entrar(db, cena.geral, pasta="envio", para=["16tr@tuta.com"], **ml, assunto="Postado 2")
    # O e-mail SEM conta (o alias não é de loja nenhuma): fica na pasta, fora das contas.
    await entrar(
        db, cena.geral, pasta="envio", para=["hans21@tuta.com"], de="fulano@gmail.com", assunto="Oi"
    )
    await entrar(db, cena.geral, pasta="vendas ml", para=["21max@tuta.com"], assunto="Venda")
    await rodar(db)
    await indice.rodar(db)
    await db.commit()

    suas = await client.get(f"{MAIL}/{cena.geral.id}/pastas")
    assert suas.status_code == 200, suas.text
    itens = {p["nome"]: p for p in suas.json()["pastas"]}
    assert itens["envio"]["quantidade"] == 3
    assert (itens["envio"]["pasta_id"], itens["envio"]["na_caixa"]) == (str(envio.id), True)
    vendas = await db.scalar(
        select(MailFolder).where(
            MailFolder.mailbox_id == cena.geral.id, MailFolder.chave == "vendas ml"
        )
    )
    assert (itens["vendas ml"]["pasta_id"], itens["vendas ml"]["na_caixa"]) == (
        str(vendas.id),
        False,
    )
    for item in suas.json()["pastas"]:
        assert set(item) >= {"pasta_id", "na_caixa"}
        if item["tipo"] != "pessoal":
            assert (item["pasta_id"], item["na_caixa"]) == (None, False), item

    lojas = await _por_loja(client)
    soma = sum(i["grupos"]["envio"]["emails"] for i in lojas.values())
    assert soma == 2 <= itens["envio"]["quantidade"]
    assert lojas[str(cena.ml.id)]["grupos"]["envio"]["emails"] == 1

    # A caixinha de "Suas pastas" grava pelo `pasta_id`: desmarcou, sumiu das contas.
    r = await _patch(client, itens["envio"]["pasta_id"], na_caixa=False)
    assert r.status_code == 200
    suas = (await client.get(f"{MAIL}/{cena.geral.id}/pastas")).json()
    assert {p["nome"]: p["na_caixa"] for p in suas["pastas"]}["envio"] is False
    assert all(i["grupos"] == {} for i in (await _por_loja(client)).values())


async def test_suas_pastas_sem_ponte_nao_tem_caixinha(db, cena, client, admin):
    sem_ponte = _caixa(cena.dono, "Sem ponte — Tuta", "semponte@tuta.com", [], "s" * 36)
    db.add(sem_ponte)
    await db.commit()
    await entrar(db, sem_ponte, pasta="vendas", para=["semponte@tuta.com"])
    await entrar(db, sem_ponte, pasta="INBOX", para=["semponte@tuta.com"])
    suas = await client.get(f"{MAIL}/{sem_ponte.id}/pastas")
    assert suas.status_code == 200, suas.text
    itens = {p["nome"]: p for p in suas.json()["pastas"]}
    assert itens["vendas"]["tipo"] == "pessoal"
    assert (itens["vendas"]["pasta_id"], itens["vendas"]["na_caixa"]) == (None, False)
    assert (itens["Entrada"]["pasta_id"], itens["Entrada"]["na_caixa"]) == (None, False)
