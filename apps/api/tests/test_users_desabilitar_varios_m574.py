"""M-574 (Harry 06/12/2026, pedido do dono; regra 18, a peça da M-550): Configurações › Usuários,
a lixeira dos marcados DESABILITA (não apaga). POST /api/users/desabilitar-varios.

Cada marcado passa pela MESMA função do "excluir" de hoje (o DELETE /api/users/{id}):
- só administrador (quem não é: 403, nenhum usuário muda);
- desabilita como hoje (`disabled_at` + suspenso), nunca apaga; sai da lista; o que já estava
  desabilitado passa com a nota (hoje o DELETE responde 204 sem mexer);
- as travas por usuário: o próprio logado é recusado ("Você não pode desabilitar o próprio
  usuário.") e os outros seguem; o último administrador ativo é recusado; quem responde por itens
  ativos do Imobilizado é recusado com o motivo (a transferência é na janela da pessoa) — nunca
  "sem transferir" por padrão; o que não existe é recusado;
- um usuário com erro no meio volta inteiro (nada dele fica gravado) e os outros seguem;
- até 1.000 de uma vez: 1.001 recusa todos sem mexer em nenhum;
- o "só conferir" (a mesma URL, `so_conferir`): a tela não tem detalhe por usuário, então a rota
  recusa sem ler nem gravar nada (nunca desabilita ao abrir a janela);
- o Histórico fica como hoje (o gatilho da tabela, da pessoa), também no que passa depois de um
  recusado (a pessoa é relida depois de cada rollback).
Só usuários criados pelo próprio teste (banco de teste).
"""

import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import delete, select

from app.config import get_settings
from app.deps.auth import require_admin
from app.main import app
from app.models import HistoricoAlteracao, User, UserRole, UserStatus
from app.models.imobilizado import Imobilizado
from app.routers import users as rota_users
from app.security.jwt import issue_session_token
from app.services.excluir_varios import (
    LIMITE,
    MOTIVO_FALHA,
    MOTIVO_LIMITE,
    MOTIVO_SEM_CONFERENCIA,
)

URL = "/api/users/desabilitar-varios"


async def _admin(make_user, auth_as, **kw) -> User:
    eu = await make_user(role=UserRole.ADMIN, **kw)
    auth_as(eu)
    app.dependency_overrides.pop(require_admin, None)  # a permissão de verdade
    return eu


async def _teste(make_user, n: int, **kw) -> User:
    return await make_user(email=f"teste{n}-{uuid.uuid4().hex[:6]}@davinci-test.com", **kw)


async def _relidos(db, *ids) -> dict[str, User]:
    linhas = (
        (
            await db.execute(
                select(User).where(User.id.in_(ids)).execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    return {str(x.id): x for x in linhas}


async def _foto(db):
    """Os usuários inteiros (e o Imobilizado): nada pode mudar quando a rota recusa."""
    return {
        m.__name__: (
            await db.execute(
                select(*m.__table__.columns).order_by(*m.__table__.primary_key.columns)
            )
        ).all()
        for m in (User, Imobilizado)
    }


def _ativo(u: User) -> bool:
    return u.disabled_at is None and u.status == UserStatus.ACTIVE


async def _na_lista(client) -> set[str]:
    return {x["id"] for x in (await client.get("/api/users?per_page=200")).json()["items"]}


# ─────────────────────────────────────────── desabilitar, como o "excluir" de hoje


@pytest.mark.asyncio
async def test_desabilita_os_marcados_como_o_excluir_de_hoje(db, client, make_user, auth_as):
    await _admin(make_user, auth_as)
    t1, t2, t3 = [await _teste(make_user, n) for n in (1, 2, 3)]
    a, b = str(t1.id), str(t2.id)
    assert {a, b} <= await _na_lista(client)

    r = await client.post(URL, json={"ids": [a, b]})
    assert r.status_code == 200, r.text
    assert r.json() == {"desabilitados": [a, b], "recusados": [], "notas": []}

    us = await _relidos(db, t1.id, t2.id, t3.id)
    assert set(us) == {a, b, str(t3.id)}, "nada é apagado"
    for i in (a, b):
        assert us[i].disabled_at is not None and us[i].status == UserStatus.SUSPENDED
    assert _ativo(us[str(t3.id)]), "o não marcado não muda"
    # Saem da lista (como hoje) e voltam com include_disabled, suspensos.
    lista = await _na_lista(client)
    assert not {a, b} & lista and str(t3.id) in lista
    todos = {
        x["id"]: x
        for x in (await client.get("/api/users?per_page=200&include_disabled=true")).json()["items"]
    }
    assert todos[a]["status"] == "suspended" and todos[a]["disabled_at"]


@pytest.mark.asyncio
async def test_o_logado_marcado_e_recusado_e_os_outros_seguem(db, client, make_user, auth_as):
    """(h) Logado como o admin de teste: ele e o teste3 marcados; ele é recusado com o motivo (a
    mesma trava do excluir de hoje) e o teste3 é desabilitado."""
    eu = await _admin(make_user, auth_as)
    t3 = await _teste(make_user, 3)
    a, b = str(eu.id), str(t3.id)

    r = await client.post(URL, json={"ids": [a, b]})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["desabilitados"] == [b]
    assert corpo["recusados"] == [
        {"id": a, "nome": "—", "motivo": "Você não pode desabilitar o próprio usuário."}
    ]
    us = await _relidos(db, eu.id, t3.id)
    assert _ativo(us[a]), "ninguém se tranca fora"
    assert us[b].disabled_at is not None


@pytest.mark.asyncio
async def test_quem_responde_pelo_imobilizado_e_recusado_e_os_outros_seguem(
    db, client, make_user, auth_as
):
    """A trava do Imobilizado (RN08) por usuário: hoje o excluir abre a janela de transferência;
    nas marcadas o usuário é recusado com o motivo (nunca "sem transferir" por padrão), segue
    ativo, com os itens; o outro passa."""
    eu = await _admin(make_user, auth_as)
    t1, t2 = await _teste(make_user, 1), await _teste(make_user, 2)
    db.add_all(
        [
            Imobilizado(
                numero=f"T574-{n}",
                descricao=f"Item de teste {n}",
                valor=Decimal("10.00"),
                responsavel_id=t1.id,
                criado_por=eu.id,
            )
            for n in (1, 2)
        ]
    )
    await db.commit()
    a, b = str(t1.id), str(t2.id)

    r = await client.post(URL, json={"ids": [a, b], "confirmados": [a], "vistos": {a: "x"}})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["desabilitados"] == [b]
    assert corpo["recusados"] == [
        {
            "id": a,
            "nome": "—",
            "motivo": "Responde por 2 itens ativos do Imobilizado: transfira antes de desabilitar "
            "(na janela da pessoa, ao trocar o Status).",
        }
    ]
    us = await _relidos(db, t1.id, t2.id)
    assert _ativo(us[a])
    assert us[b].disabled_at is not None
    itens = (
        (
            await db.execute(
                select(Imobilizado.responsavel_id).where(Imobilizado.numero.like("T574-%"))
            )
        )
        .scalars()
        .all()
    )
    assert itens == [t1.id, t1.id], "os itens não mudam de dono"


@pytest.mark.asyncio
async def test_ultimo_administrador_e_recusado(db, client, make_user, auth_as, monkeypatch):
    """A trava do último administrador ativo vale em cada usuário (pelo login, ela não é
    alcançável — quem desabilita é administrador e não pode se desabilitar —, então o teste finge
    que só sobraria ele)."""
    await _admin(make_user, auth_as)
    outro = await make_user(role=UserRole.ADMIN)
    comum = await _teste(make_user, 1)

    async def nenhum_sobra(session, exclude_id=None):
        return 0

    monkeypatch.setattr(rota_users, "_count_active_admins", nenhum_sobra)
    r = await client.post(URL, json={"ids": [str(outro.id), str(comum.id)]})
    assert r.status_code == 200, r.text
    assert r.json()["desabilitados"] == [str(comum.id)]
    assert r.json()["recusados"] == [
        {
            "id": str(outro.id),
            "nome": "—",
            "motivo": "É o último administrador ativo: não pode ser desabilitado.",
        }
    ]
    us = await _relidos(db, outro.id)
    assert _ativo(us[str(outro.id)])


@pytest.mark.asyncio
async def test_inexistente_ou_ja_desabilitado(db, client, make_user, auth_as):
    """O que não existe é recusado; o que já estava desabilitado passa com a nota (hoje o
    excluir responde sem mexer). O "id" que não é de usuário também é recusado."""
    await _admin(make_user, auth_as)
    t1 = await _teste(make_user, 1)
    velho = await _teste(make_user, 2, status=UserStatus.SUSPENDED)
    quando = datetime(2026, 1, 2, tzinfo=UTC)
    velho.disabled_at = quando
    await db.commit()
    sumido, torto = str(uuid.uuid4()), "nao-e-id"

    r = await client.post(URL, json={"ids": [sumido, str(velho.id), torto, str(t1.id)]})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["desabilitados"] == [str(velho.id), str(t1.id)]
    assert corpo["notas"] == [
        {"id": str(velho.id), "nome": "—", "motivo": "já estava desabilitado"}
    ]
    assert corpo["recusados"] == [
        {"id": sumido, "nome": sumido, "motivo": "Usuário não encontrado (já saiu da lista?)."},
        {"id": torto, "nome": torto, "motivo": "Não encontrado."},
    ]
    us = await _relidos(db, velho.id)
    assert us[str(velho.id)].disabled_at == quando, "o já desabilitado não muda"


@pytest.mark.asyncio
async def test_usuario_com_erro_no_meio_volta_inteiro(db, client, make_user, auth_as, monkeypatch):
    """O usuário que falha depois de começar não fica pela metade; o outro passa."""
    await _admin(make_user, auth_as)
    t1, t2 = await _teste(make_user, 1), await _teste(make_user, 2)
    a, b = str(t1.id), str(t2.id)
    original = rota_users._avisar_imobilizado

    async def falha_no_a(session, u, ignorar):
        await original(session, u, ignorar)
        if str(u.id) == a:
            u.disabled_at = datetime.now(UTC)  # já mexeu…
            u.name = "pela metade"
            raise RuntimeError("caiu no meio")  # …e caiu antes do commit

    monkeypatch.setattr(rota_users, "_avisar_imobilizado", falha_no_a)
    r = await client.post(URL, json={"ids": [a, b]})
    assert r.status_code == 200, r.text
    assert r.json()["desabilitados"] == [b]
    assert r.json()["recusados"] == [{"id": a, "nome": "—", "motivo": MOTIVO_FALHA}]
    us = await _relidos(db, t1.id, t2.id)
    assert _ativo(us[a]) and us[a].name is None, "o recusado volta inteiro"
    assert us[b].disabled_at is not None


# ─────────────────────────────────────────── quem pode, quantos, o "só conferir"


@pytest.mark.asyncio
@pytest.mark.parametrize("papel", ["comum", "sem_acesso"])
async def test_quem_nao_e_administrador_e_recusado(db, client, make_user, auth_as, papel):
    """(e) teste5 (comum, sem permissão de desabilitar) manda direto ao servidor com o teste1:
    recusado inteiro; o teste1 segue ativo."""
    await make_user(role=UserRole.ADMIN)
    t1 = await _teste(make_user, 1)
    t5 = await _teste(
        make_user,
        5,
        permissions={"produtos": {"view": True, "edit": True, "delete": True}}
        if papel == "comum"
        else None,
    )
    auth_as(t5)
    assert require_admin not in app.dependency_overrides
    antes = await _foto(db)

    r = await client.post(URL, json={"ids": [str(t1.id)]})
    assert r.status_code == 403, r.text
    assert r.json()["detail"]["code"] == "admin_only"
    assert await _foto(db) == antes
    assert _ativo((await _relidos(db, t1.id))[str(t1.id)])


@pytest.mark.asyncio
async def test_mil_e_um_recusa_todos_sem_mexer(db, client, make_user, auth_as):
    await _admin(make_user, auth_as)
    t1 = await _teste(make_user, 1)
    ids = [str(t1.id), *(str(uuid.uuid4()) for _ in range(LIMITE))]
    antes = await _foto(db)

    r = await client.post(URL, json={"ids": ids})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["desabilitados"] == []
    assert len(corpo["recusados"]) == LIMITE + 1
    assert {x["motivo"] for x in corpo["recusados"]} == {MOTIVO_LIMITE}
    assert await _foto(db) == antes


@pytest.mark.asyncio
async def test_so_conferir_nao_desabilita_ninguem(db, client, make_user, auth_as):
    """A consulta "só conferir" usa a MESMA URL do Desabilitar. A tela de Usuários não tem
    detalhe por usuário: a rota recusa a consulta (a frase da peça) e ninguém muda — nem com os
    ids "confirmados"."""
    await _admin(make_user, auth_as)
    t1, t2 = await _teste(make_user, 1), await _teste(make_user, 2)
    ids = [str(t1.id), str(t2.id)]
    antes = await _foto(db)

    r = await client.post(
        URL, json={"ids": ids, "so_conferir": True, "confirmados": ids, "vistos": {}}
    )
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == MOTIVO_SEM_CONFERENCIA
    assert await _foto(db) == antes
    us = await _relidos(db, t1.id, t2.id)
    assert all(_ativo(u) for u in us.values())


# ─────────────────────────────────────────── o excluir de hoje e o Histórico


@pytest.mark.asyncio
async def test_o_delete_agora_apaga(db, client, make_user, auth_as):
    """M-976 (16/12/2026): o DELETE deixou de desabilitar e APAGA (services/apagar_usuario); o
    Desabilitar das marcadas continua aqui. O próprio (409), o inexistente (404) e o Imobilizado
    (409 com o motivo, mesmo com o `ignorar_imobilizado` de antes); sem o item, sai do banco."""
    eu = await _admin(make_user, auth_as)
    t1 = await _teste(make_user, 1)
    r = await client.delete(f"/api/users/{eu.id}")
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "cannot_delete_self")
    r = await client.delete(f"/api/users/{uuid.uuid4()}")
    assert (r.status_code, r.json()["detail"]["code"]) == (404, "user_not_found")
    db.add(
        Imobilizado(
            numero="T574-9",
            descricao="Item",
            valor=Decimal("1.00"),
            responsavel_id=t1.id,
            criado_por=eu.id,
        )
    )
    await db.commit()
    for params in ({}, {"ignorar_imobilizado": "true"}):
        r = await client.delete(f"/api/users/{t1.id}", params=params)
        assert (r.status_code, r.json()["detail"]) == (
            409,
            {"code": "tem_dados", "mensagem": "Aparece em 1 item do Imobilizado."},
        )
        assert _ativo((await _relidos(db, t1.id))[str(t1.id)])
    await db.execute(delete(Imobilizado).where(Imobilizado.numero == "T574-9"))
    await db.commit()
    assert (await client.delete(f"/api/users/{t1.id}")).status_code == 204
    assert await _relidos(db, t1.id) == {}


def _logar(client, user) -> None:
    token, _, _ = issue_session_token(sub=user.open_id, role=user.role.value)
    client.cookies.set(get_settings().cookie_name, token)


async def _alteracoes(db) -> list[HistoricoAlteracao]:
    q = (
        select(HistoricoAlteracao)
        .where(HistoricoAlteracao.tabela == "users", HistoricoAlteracao.operacao == "U")
        .order_by(HistoricoAlteracao.id)
        .execution_options(populate_existing=True)
    )
    return (await db.execute(q)).scalars().all()


@pytest.mark.asyncio
async def test_recusado_no_comeco_nao_atrapalha_e_o_historico_e_da_pessoa(db, client, make_user):
    """Pelo login de verdade (a pessoa lida na mesma sessão do lote): o 1º marcado é ela mesma
    (recusado, rollback); os dois seguintes passam e o Histórico de cada um é da pessoa, como o
    excluir de hoje."""
    eu = await make_user(role=UserRole.ADMIN)
    _logar(client, eu)
    t1, t2 = await _teste(make_user, 1), await _teste(make_user, 2)
    a, b = str(t1.id), str(t2.id)
    antes = len(await _alteracoes(db))

    r = await client.post(URL, json={"ids": [str(eu.id), a, b]})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["desabilitados"] == [a, b]
    assert [x["id"] for x in corpo["recusados"]] == [str(eu.id)]

    novas = (await _alteracoes(db))[antes:]
    assert sorted(x.registro_id for x in novas) == sorted([a, b]), "só os desabilitados"
    assert {x.ator_id for x in novas} == {eu.id}
