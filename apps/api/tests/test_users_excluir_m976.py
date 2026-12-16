"""M-976 (Prévia 172, 4 de 6, 16/12/2026): a lixeira de Cadastros › Usuários APAGA o usuário.

POST /api/users/excluir-varios (a peça da M-550), GET /api/users/excluir-varios/previa e o DELETE
/api/users/{id}. Quem não tem nada ligado sai do banco (o nome fica livre; o que era só dele vai
junto; SET NULL vira NULL e o Histórico continua com o nome). Quem tem tarefa, garantia, Imobilizado
ou dado do negócio em nome dele (produto, integração…) é recusado com o motivo e nada muda; o
próprio, administrador, sistema e gerente do OpenBot também. Só usuários criados pelo teste.
"""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.config import get_settings
from app.deps.auth import require_admin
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
    Tarefa,
    User,
    UserRole,
)
from app.models.imobilizado import Imobilizado
from app.models.user import LOGIN_DE_GERENTE
from app.security.jwt import issue_session_token
from app.services import apagar_usuario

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
    evento = await db.scalar(select(HistoricoEvento).where(HistoricoEvento.req_id == linhas[0].req_id))
    assert "sem-nada" in (evento.itens_texto or "") and "muitas-malas" in (evento.itens_texto or "")
