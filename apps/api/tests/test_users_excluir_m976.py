"""M-976 (Prévia 172, 4 de 6, 16/12/2026): a lixeira de Cadastros › Usuários APAGA o usuário.

POST /api/users/excluir-varios (a peça da M-550), GET /api/users/excluir-varios/previa e o DELETE
/api/users/{id}. Quem não tem nada ligado sai do banco (o nome fica livre; o que era só dele vai
junto; SET NULL vira NULL e o Histórico continua com o nome). Quem tem tarefa, garantia, Imobilizado
ou dado do negócio em nome dele (produto, integração…) é recusado com o motivo e nada muda; o
próprio, administrador, sistema e gerente do OpenBot também. Só usuários criados pelo teste.
"""

import importlib.util
import json
import sqlite3
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import func, select, text

from app.config import get_settings
from app.deps.auth import require_admin
from app.erp_local import quem_fez as erp_quem_fez
from app.erp_local import reference as erp_reference
from app.main import app
from app.models import (
    Garantia,
    HistoricoAlteracao,
    HistoricoEvento,
    Integration,
    IntegrationPlatform,
    NfCatalogoMala,
    Product,
    SenhaTrava,
    StockCheck,
    Tarefa,
    User,
    UserRole,
)
from app.models.base import Base
from app.models.imobilizado import Imobilizado
from app.models.user import LOGIN_DE_GERENTE, UsuarioExcluido
from app.security.jwt import issue_session_token
from app.services import apagar_usuario, quem_fez

URL = "/api/users/excluir-varios"
PREVIA = "/api/users/excluir-varios/previa"


async def _pessoa(db, make_user, nome: str, **kw) -> User:
    u = await make_user(email=f"{nome}-{uuid.uuid4().hex[:6]}@davinci-test.com", **kw)
    u.name = nome
    await db.commit()
    return u


async def _admin(db, make_user, auth_as) -> User:
    eu = await _pessoa(db, make_user, f"chefe-{uuid.uuid4().hex[:6]}", role=UserRole.ADMIN)
    auth_as(eu)
    app.dependency_overrides.pop(require_admin, None)  # a permissão de verdade
    return eu


async def _existe(db, *ids) -> list[bool]:
    achados = set(
        (await db.execute(select(User.id).where(User.id.in_(ids)))).scalars().all()
    )
    return [i in achados for i in ids]


async def _foto(db):
    """Os usuários inteiros: nada pode mudar quando a rota recusa."""
    return (
        await db.execute(select(*User.__table__.columns).order_by(User.id))
    ).all()


def _logar(client, user) -> None:
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


@pytest.mark.asyncio
async def test_sem_nada_ligado_sai_do_banco_e_o_nome_fica_livre(db, client, make_user, auth_as):
    eu = await _admin(db, make_user, auth_as)
    a = await _pessoa(db, make_user, "cairo")
    # Só dele (vai junto) e o que ele fez (SET NULL, com o nome guardado).
    db.add(SenhaTrava(user_id=a.id))
    evento = HistoricoEvento(
        req_id=uuid.uuid4(), ator_id=a.id, ator_nome="cairo", metodo="PATCH",
        rota="/api/x", caminho="/api/x", status=200,
    )
    db.add(evento)
    await db.commit()
    assert (await client.get(PREVIA, params={"ids": str(a.id)})).json() == {
        "itens": [{"id": str(a.id), "nome": "cairo", "pode": True, "motivo": None}]
    }
    r = await client.post(URL, json={"ids": [str(a.id)]})
    assert r.status_code == 200, r.text
    assert r.json() == {"excluidos": [str(a.id)], "recusados": [], "notas": []}
    assert await _existe(db, a.id, eu.id) == [False, True]
    assert await db.scalar(select(func.count()).where(SenhaTrava.user_id == a.id)) == 0
    await db.refresh(evento)
    assert (evento.ator_id, evento.ator_nome) == (None, "cairo"), "o Histórico guarda o nome"
    # O nome fica livre.
    r = await client.post("/api/users", json={"name": "cairo", "password": "ab12"})
    assert r.status_code == 201, r.text


@pytest.mark.asyncio
async def test_o_delete_tambem_apaga(db, client, make_user, auth_as):
    await _admin(db, make_user, auth_as)
    a = await _pessoa(db, make_user, "londres")
    assert (await client.delete(f"/api/users/{a.id}")).status_code == 204
    assert await _existe(db, a.id) == [False]
    r = await client.delete(f"/api/users/{a.id}")
    assert (r.status_code, r.json()["detail"]["code"]) == (404, "user_not_found")


@pytest.mark.asyncio
async def test_quem_tem_dados_e_recusado_com_o_motivo_e_nada_muda(db, client, make_user, auth_as):
    eu = await _admin(db, make_user, auth_as)
    tarefa = await _pessoa(db, make_user, "tarefeiro")
    garantia = await _pessoa(db, make_user, "garantidor")
    imob = await _pessoa(db, make_user, "imobiliario")
    produto = await _pessoa(db, make_user, "vendedor")
    livre = await _pessoa(db, make_user, "livre")
    for _ in range(3):
        db.add(Tarefa(responsavel_id=tarefa.id, data_inicio=date(2026, 12, 16), tarefa="t"))
    db.add_all(
        [
            Garantia(
                pedido_bling="1", nf_numero="1", cliente_nome="Cliente Falso",
                cpf="00000000000", criado_por=garantia.id, atualizado_por=garantia.id,
            ),
            Imobilizado(
                numero="T976-1", descricao="Item", valor=Decimal("1.00"),
                responsavel_id=imob.id, criado_por=eu.id,
            ),
            Product(user_id=produto.id, sku="T976-A", name="Produto A"),
            Product(user_id=produto.id, sku="T976-B", name="Produto B"),
            Integration(
                user_id=produto.id, platform=IntegrationPlatform.BLING, name="Conta Falsa",
                credentials=b"x",
            ),
        ]
    )
    await db.commit()
    ids = [str(x.id) for x in (tarefa, garantia, imob, produto, livre)]
    antes = await _foto(db)
    esperados = {
        str(tarefa.id): "Responde por 3 tarefas.",
        str(garantia.id): "Aparece em 1 garantia.",
        str(imob.id): "Aparece em 1 item do Imobilizado.",
        str(produto.id): "Tem em nome dele: 2 produtos, 1 integração.",
    }

    # A prévia: por usuário, pode ou o motivo; nada muda.
    r = await client.get(PREVIA, params={"ids": ",".join(ids)})
    assert {x["id"]: (x["pode"], x["motivo"]) for x in r.json()["itens"]} == {
        **{i: (False, m) for i, m in esperados.items()},
        str(livre.id): (True, None),
    }
    # O "só conferir" do POST diz o mesmo, sem apagar.
    r = await client.post(URL, json={"ids": ids, "so_conferir": True})
    assert r.json()["detalhes"] == {str(livre.id): "pode excluir"}
    assert {x["id"]: x["motivo"] for x in r.json()["recusados"]} == esperados
    assert await _foto(db) == antes

    # Excluir: só o livre sai; os outros voltam com o motivo, inteiros.
    r = await client.post(URL, json={"ids": ids})
    assert r.json()["excluidos"] == [str(livre.id)]
    assert {x["id"]: x["motivo"] for x in r.json()["recusados"]} == esperados
    assert await _existe(db, tarefa.id, garantia.id, imob.id, produto.id, livre.id) == [
        True, True, True, True, False,
    ]
    n_produtos = select(func.count()).where(Product.user_id == produto.id)
    assert await db.scalar(n_produtos) == 2, "nada sumiu junto"


@pytest.mark.asyncio
async def test_conferencias_que_nao_contam_saem_junto_m991(db, client, make_user, auth_as):
    """M-991 (dono, 17/12/2026: "excluir usuario africa", "Apagar junto"): as marcas de conferido
    que não contam na Conferência (tela antiga, seções Pedidos e Envios, e as desmarcadas) saem
    junto com a pessoa. A marca de Conferido da seção Estoque, que a Conferência por armazém e o
    Financeiro contam, continua segurando, como antes; quem tem produto continua recusado."""
    await _admin(db, make_user, auth_as)
    conferente = await _pessoa(db, make_user, "conferente")
    conferente.disabled_at = datetime(2026, 8, 4, 12, tzinfo=UTC)  # inativa, como a do pedido
    desmarcada = await _pessoa(db, make_user, "desmarcada")
    operador = await _pessoa(db, make_user, "operador-991")
    vendedor = await _pessoa(db, make_user, "vendedor-991")
    outro = await _pessoa(db, make_user, "outro-991")
    dia = date(2026, 8, 5)

    def marca(quem: User, section: str = "estoque", conferido: bool = True) -> StockCheck:
        return StockCheck(
            user_id=quem.id, section=section, reference_id=f"T991-{section}", reference_date=dia,
            conferido=conferido, saldo_virtual=3, reserved=0,
        )

    db.add_all(
        [
            # Como as 3 da africa em produção: seção Pedidos, desmarcadas.
            marca(conferente, "pedido", False),
            marca(conferente, "envio"),
            marca(conferente, "estoque", False),
            marca(desmarcada, "estoque", False),
            marca(operador),  # a que a Conferência conta
            marca(vendedor),
            Product(user_id=vendedor.id, sku="T991-P", name="Produto"),
            marca(outro, "pedido", False),  # o mesmo código e dia, de outra pessoa: fica
        ]
    )
    await db.commit()

    def marcas_de(quem: User):
        return select(func.count()).select_from(StockCheck).where(StockCheck.user_id == quem.id)

    # A prévia: só quem tem a marca que conta (ou outra coisa) fica.
    ids = [str(x.id) for x in (conferente, desmarcada, operador, vendedor)]
    r = await client.get(PREVIA, params={"ids": ",".join(ids)})
    assert {x["id"]: (x["pode"], x["motivo"]) for x in r.json()["itens"]} == {
        str(conferente.id): (True, None),
        str(desmarcada.id): (True, None),
        str(operador.id): (False, "Tem em nome dele: 1 conferência de estoque."),
        str(vendedor.id): (False, "Tem em nome dele: 1 produto, 1 conferência de estoque."),
    }
    assert await db.scalar(marcas_de(conferente)) == 3, "a prévia não apaga"

    # Excluir pela lixeira: as duas saem com as marcas; operador e vendedor ficam inteiros.
    r = await client.post(URL, json={"ids": ids})
    assert r.status_code == 200, r.text
    assert sorted(r.json()["excluidos"]) == sorted([str(conferente.id), str(desmarcada.id)])
    assert {x["id"]: x["motivo"] for x in r.json()["recusados"]} == {
        str(operador.id): "Tem em nome dele: 1 conferência de estoque.",
        str(vendedor.id): "Tem em nome dele: 1 produto, 1 conferência de estoque.",
    }
    assert await _existe(db, conferente.id, desmarcada.id, operador.id, vendedor.id, outro.id) == [
        False, False, True, True, True,
    ]
    for quem, n in ((conferente, 0), (desmarcada, 0), (operador, 1), (vendedor, 1), (outro, 1)):
        assert await db.scalar(marcas_de(quem)) == n, quem.name
    # O DELETE recusa do mesmo jeito.
    r = await client.delete(f"/api/users/{operador.id}")
    assert (r.status_code, r.json()["detail"]["mensagem"]) == (
        409, "Tem em nome dele: 1 conferência de estoque."
    )

    # A chave vai junto; só as linhas de SEGURA_SO seguram (com a frase de sempre).
    (ch,) = [c for c in await apagar_usuario.chaves(db) if c.tabela == "stock_checks"]
    assert ch.regra == "c" and not apagar_usuario.segura(ch)
    assert "stock_checks" in apagar_usuario.LEVA_JUNTO
    assert set(apagar_usuario.SEGURA_SO) == {"stock_checks"}
    assert "stock_checks" in apagar_usuario.GRUPOS


@pytest.mark.asyncio
async def test_proprio_administrador_sistema_e_gerente_ficam(db, client, make_user, auth_as):
    eu = await _admin(db, make_user, auth_as)
    outro_admin = await _pessoa(db, make_user, "outro-adm", role=UserRole.ADMIN)
    gerente = await _pessoa(db, make_user, "gerentao")
    gerente.open_id = f"{LOGIN_DE_GERENTE}{uuid.uuid4().hex[:6]}"
    sistema = await _pessoa(db, make_user, "robo")
    sistema.open_id = f"system:{uuid.uuid4().hex[:6]}"
    await db.commit()
    nao_existe = uuid.uuid4()
    ids = [str(x) for x in (eu.id, outro_admin.id, gerente.id, sistema.id, nao_existe)]
    antes = await _foto(db)
    r = await client.post(URL, json={"ids": ids})
    assert r.json()["excluidos"] == []
    assert [x["motivo"] for x in r.json()["recusados"]] == [
        apagar_usuario.MSG_PROPRIO,
        apagar_usuario.MSG_ADMIN,
        apagar_usuario.MSG_GERENTE,
        apagar_usuario.MSG_SISTEMA,
        apagar_usuario.MSG_NAO_ENCONTRADO,
    ]
    assert await _foto(db) == antes
    r = await client.delete(f"/api/users/{eu.id}")
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "cannot_delete_self")
    r = await client.delete(f"/api/users/{outro_admin.id}")
    assert (r.status_code, r.json()["detail"]["mensagem"]) == (409, apagar_usuario.MSG_ADMIN)


@pytest.mark.asyncio
async def test_so_administrador(db, client, make_user, auth_as):
    comum = await make_user()
    alvo = await _pessoa(db, make_user, "alvo")
    auth_as(comum)
    app.dependency_overrides.pop(require_admin, None)
    assert (await client.post(URL, json={"ids": [str(alvo.id)]})).status_code == 403
    assert (await client.get(PREVIA, params={"ids": str(alvo.id)})).status_code == 403
    assert (await client.delete(f"/api/users/{alvo.id}")).status_code == 403
    assert await _existe(db, alvo.id) == [True]


@pytest.mark.asyncio
async def test_o_historico_registra_quem_apagou_com_o_nome(db, client, make_user):
    """Pelo login de verdade: a linha apagada vira uma alteração 'D' do Histórico, do
    administrador, com o nome da pessoa."""
    eu = await _pessoa(db, make_user, f"chefe-{uuid.uuid4().hex[:6]}", role=UserRole.ADMIN)
    _logar(client, eu)
    a = await _pessoa(db, make_user, "tokyo")
    r = await client.post(URL, json={"ids": [str(a.id)]})
    assert r.json()["excluidos"] == [str(a.id)], r.text
    linhas = (
        await db.execute(
            select(HistoricoAlteracao).where(
                HistoricoAlteracao.tabela == "users",
                HistoricoAlteracao.operacao == "D",
                HistoricoAlteracao.registro_id == str(a.id),
            )
        )
    ).scalars().all()
    assert len(linhas) == 1
    assert linhas[0].ator_id == eu.id
    assert linhas[0].antes["name"] == "tokyo"


@pytest.mark.asyncio
async def test_a_lista_das_chaves_bate_com_o_texto(db):
    """As chaves para users.id que seguram (RESTRICT, sem ON DELETE e CASCADE do negócio) e as que
    vão junto, lidas do banco de teste (o model)."""
    chaves = await apagar_usuario.chaves(db)
    seguram = {c.tabela for c in chaves if apagar_usuario.segura(c)}
    assert {
        "tarefas", "garantias", "garantia_atendimentos", "garantia_log", "imobilizado",
        "imobilizado_historico", "mail_mailboxes", "mail_outbox", "products", "integrations",
        "store_info", "listings", "background_jobs", "oauth_states", "pricing_push_idempotency",
    } <= seguram
    vao = {c.tabela for c in chaves if c.regra == "c" and not apagar_usuario.segura(c)}
    assert vao <= apagar_usuario.LEVA_JUNTO
    assert {"acesso_grupo_membros", "user_settings", "senha_travas", "historico_acesso"} <= vao
    # Toda tabela que segura tem a frase dela (nenhuma cai no "linha em <tabela>").
    sem_frase = {
        t for t in seguram if apagar_usuario.GRUPO_DA_TABELA.get(t, t) not in apagar_usuario.GRUPOS
    }
    assert sem_frase == set()


@pytest.mark.asyncio
async def test_reativar_o_inativo_pelo_status_tira_o_disabled_at(db, client, make_user, auth_as):
    """Revisão da junção: a lista mostra o "Inativo" (disabled_at) e a janela dele troca o Status.
    Ativo de novo = sem disabled_at (senão continua "Inativo" e fora das escolhas de usuário);
    Suspenso mantém; o gerente do OpenBot não muda por aqui."""
    await _admin(db, make_user, auth_as)
    a = await _pessoa(db, make_user, "reativada")
    b = await _pessoa(db, make_user, "segue-fora")
    r = await client.post("/api/users/desabilitar-varios", json={"ids": [str(a.id), str(b.id)]})
    assert r.json()["desabilitados"] == [str(a.id), str(b.id)], r.text

    r = await client.patch(f"/api/users/{a.id}", json={"status": "active"})
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["disabled_at"]) == ("active", None)
    r = await client.patch(f"/api/users/{b.id}", json={"status": "suspended"})
    assert r.status_code == 200 and r.json()["disabled_at"] is not None
    lista = (await client.get("/api/users", params={"per_page": 200})).json()["items"]
    assert {u["name"] for u in lista} >= {"reativada"}
    assert "segue-fora" not in {u["name"] for u in lista}

    g = await _pessoa(db, make_user, "gerente-revogado")
    g.open_id = f"{LOGIN_DE_GERENTE}{uuid.uuid4().hex[:6]}"
    g.disabled_at = datetime.now(UTC)
    await db.commit()
    r = await client.patch(f"/api/users/{g.id}", json={"status": "active"})
    await db.refresh(g)
    assert g.disabled_at is not None, "o gerente tem a reativação dele"


@pytest.mark.asyncio
async def test_o_gerente_revogado_nao_volta_como_inativo(db, client, make_user, auth_as):
    """Revisão da junção: com os desabilitados (a lista da tela), o gerente do OpenBot revogado fica
    de fora (a lixeira não o tira); o ativo continua; a pessoa desabilitada aparece."""
    await _admin(db, make_user, auth_as)
    ativo = await _pessoa(db, make_user, "gerente-ativo")
    revogado = await _pessoa(db, make_user, "gerente-revogado")
    pessoa = await _pessoa(db, make_user, "pessoa-inativa")
    for g in (ativo, revogado):
        g.open_id = f"{LOGIN_DE_GERENTE}{uuid.uuid4().hex[:6]}"
    revogado.disabled_at = pessoa.disabled_at = datetime.now(UTC)
    await db.commit()
    r = await client.get("/api/users", params={"per_page": 200, "include_disabled": "true"})
    nomes = {u["name"] for u in r.json()["items"]}
    assert {"gerente-ativo", "pessoa-inativa"} <= nomes
    assert "gerente-revogado" not in nomes


@pytest.mark.asyncio
async def test_no_lote_cada_excluido_tem_a_linha_d_com_o_nome(db, client, make_user):
    """Revisão da junção: o teto do gatilho (200 por pedido) não pode tirar a linha 'D' de quem sai
    depois. A tem 250 malas (SET NULL, com gatilho); B não tem nada: os dois saem e o Histórico tem
    a 'D' de cada um, do administrador, com o nome."""
    eu = await _pessoa(db, make_user, f"chefe-{uuid.uuid4().hex[:6]}", role=UserRole.ADMIN)
    _logar(client, eu)
    a = await _pessoa(db, make_user, "muitas-malas")
    b = await _pessoa(db, make_user, "sem-nada")
    db.add_all(
        NfCatalogoMala(modelo=f"T976-{i}", valor=Decimal("1.00"), created_by=a.id)
        for i in range(250)
    )
    await db.commit()
    r = await client.post(URL, json={"ids": [str(a.id), str(b.id)]})
    assert r.json()["excluidos"] == [str(a.id), str(b.id)], r.text
    linhas = (
        await db.execute(
            select(HistoricoAlteracao).where(
                HistoricoAlteracao.tabela == "users",
                HistoricoAlteracao.operacao == "D",
                HistoricoAlteracao.registro_id.in_([str(a.id), str(b.id)]),
            )
        )
    ).scalars().all()
    assert {x.registro_id: (x.rotulo, x.ator_id) for x in linhas} == {
        str(a.id): ("muitas-malas", eu.id),
        str(b.id): ("sem-nada", eu.id),
    }
    assert len({x.req_id for x in linhas}) == 1, "o mesmo pedido"
    assert next(x for x in linhas if x.registro_id == str(b.id)).antes["name"] == "sem-nada"
    # O evento do lote conta a linha nova (o itens_texto tem o nome dos dois).
    evento = await db.scalar(
        select(HistoricoEvento).where(HistoricoEvento.req_id == linhas[0].req_id)
    )
    assert "sem-nada" in (evento.itens_texto or "") and "muitas-malas" in (evento.itens_texto or "")


# ───────────────────── o nome de quem saiu, pela chave (0678; revisão da junção, 16/12/2026)


def _erp_com(linhas: list[dict]) -> sqlite3.Connection:
    """A cópia `usuarios` do ERP, como o ReferenceStore a guarda (reference_rows)."""
    erp = sqlite3.connect(":memory:")
    erp.execute("CREATE TABLE reference_rows (kind TEXT, data TEXT)")
    erp.executemany(
        "INSERT INTO reference_rows VALUES ('usuarios', ?)", [(json.dumps(x),) for x in linhas]
    )
    return erp


@pytest.mark.asyncio
async def test_quem_sai_continua_com_o_nome_no_erp_e_no_davinci(db, client, make_user, auth_as):
    """O ERP e o DaVinci guardam a CHAVE de quem lançou (e-mail, "usuario:<id>", id) e mostram o
    nome; excluída a pessoa, o nome vem da `usuarios_excluidos`. Quem está no cadastro vale
    primeiro (o e-mail de quem saiu, dado a outra pessoa)."""
    await _admin(db, make_user, auth_as)
    a = await _pessoa(db, make_user, "lancadora")
    b = await _pessoa(db, make_user, "sem-email")
    email_a = a.email
    b.email, b.open_id = None, f"usuario:{b.id}"
    await db.commit()
    r = await client.post(URL, json={"ids": [str(a.id), str(b.id)]})
    assert r.json()["excluidos"] == [str(a.id), str(b.id)], r.text
    guardados = {
        x.id: (x.open_id, x.email, x.nome)
        for x in (await db.execute(select(UsuarioExcluido))).scalars()
    }
    assert guardados == {
        a.id: (f"email:{email_a}", email_a, "lancadora"),
        b.id: (f"usuario:{b.id}", None, "sem-email"),
    }

    # DaVinci (a ficha do pedido, as movimentações de Estoque).
    chaves = [email_a, f"usuario:{b.id}", str(a.id), "x@ninguem.com"]
    nomes = await quem_fez.nomes_por_chave(db, chaves)
    assert nomes == {email_a: "lancadora", f"usuario:{b.id}": "sem-email", str(a.id): "lancadora"}
    assert quem_fez.traduzir("x@ninguem.com", nomes) == "—"

    # ERP: a cópia `usuarios` leva os dois no fim, inativos; o tradutor dá o nome.
    excluidos = await erp_reference.excluidos_of(db)
    assert excluidos == [
        {"id": str(a.id), "open_id": f"email:{email_a}", "email": email_a, "nome": "lancadora",
         "ativo": False},
        {"id": str(b.id), "open_id": f"usuario:{b.id}", "email": "", "nome": "sem-email",
         "ativo": False},
    ]
    erp = _erp_com(erp_reference.com_excluidos({"usuarios": []}, excluidos)["usuarios"])
    quem = erp_quem_fez.tradutor(erp)
    assert [quem(email_a), quem(f"usuario:{b.id}"), quem("x@ninguem.com")] == [
        "lancadora", "sem-email", "—",
    ]
    assert erp_quem_fez.pessoas(erp) == [], "quem saiu não é escolhido de novo"

    # O e-mail de quem saiu, dado a outra pessoa: vale quem está no cadastro.
    nova = await make_user(email=email_a)
    nova.name = "nova-dona"
    await db.commit()
    assert (await quem_fez.nomes_por_chave(db, [email_a]))[email_a] == "nova-dona"
    assert [x["nome"] for x in await erp_reference.excluidos_of(db)] == ["sem-email"]


@pytest.mark.asyncio
async def test_migration_0678_e_a_lixeira_antes_dela(db, client, make_user, auth_as):
    """A 0678 cria a `usuarios_excluidos` igual ao model e o downgrade a tira. Antes dela (o código
    novo no ar primeiro), a lixeira recusa com o motivo e nada sai; o nome pela chave e a cópia do
    ERP seguem sem quebrar."""
    mod = _carregar(ARQUIVO_0678, "m0678")
    mod.SCHEMA = Base.metadata.schema
    await _admin(db, make_user, auth_as)
    a = await _pessoa(db, make_user, "espera")
    colunas = text(
        "SELECT column_name, data_type, is_nullable FROM information_schema.columns"
        " WHERE table_schema = :s AND table_name = 'usuarios_excluidos' ORDER BY column_name"
    )
    do_model = (await db.execute(colunas, {"s": Base.metadata.schema})).all()
    await _rodar(db, mod, "downgrade")
    try:
        r = await client.post(URL, json={"ids": [str(a.id)]})
        assert [x["motivo"] for x in r.json()["recusados"]] == [apagar_usuario.MSG_SEM_0678]
        assert await _existe(db, a.id) == [True]
        assert await quem_fez.nomes_por_chave(db, ["x@ninguem.com"]) == {}
        assert await erp_reference.excluidos_of(db) == []
    finally:
        await _rodar(db, mod, "upgrade")
    assert (await db.execute(colunas, {"s": Base.metadata.schema})).all() == do_model
    assert len(do_model) == 5
    r = await client.post(URL, json={"ids": [str(a.id)]})
    assert r.json()["excluidos"] == [str(a.id)], r.text


ARQUIVO_0678 = Path(__file__).parents[1] / "alembic/versions/0678_usuarios_excluidos.py"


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
