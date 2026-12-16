"""M-917 (Prévia 165 S2, 15/12/2026): o servidor lê nomes e números das equipes do cadastro.

- `equipes_do_cadastro`: A–Z (número pelo valor), a última leitura e a reserva das três; leitura
  que falha não estraga a transação de quem chamou;
- os mapas são atualizados no lugar: quem importou `NOMES_EQUIPES` pelo nome vê a lista nova;
- `nome_da_equipe`, `equipe_de_vendas` e `numero_da_equipe` respondem pelo cadastro; 201 e 10001
  não são equipe;
- as telas mostram o nome novo depois de renomear (chamados, estoque, notas, faturamento, preços,
  alertas, respostas prontas e Métricas) e a equipe nova entra no que cada pessoa vê.
"""

from __future__ import annotations

import subprocess
import sys

import pytest
from sqlalchemy import delete, select, update

from app.deps import team_scope
from app.models import Equipe, StoreInfo, User, UserRole
from app.routers import atendimento as rota_atendimento
from app.routers import pricing as rota_pricing
from app.services import alertas_cerca, erp_acesso, estoque_anuncios, pedidos_consulta
from app.services import equipes as svc
from app.services.atendimento import respostas_prontas

TRES = [{"id": 100 + n, "numero": n, "nome": f"Equipe {n}"} for n in (1, 2, 3)]


async def _incluir(db, numero: int, nome: str) -> None:
    db.add(Equipe(id=100 + numero, numero=numero, nome=nome))
    await db.commit()


async def _renomear(db, codigo: int, nome: str) -> None:
    await db.execute(update(Equipe).where(Equipe.id == codigo).values(nome=nome))
    await db.commit()


def test_a_reserva_e_a_da_migration():
    assert [dict(e) for e in svc.RESERVA_EQUIPES] == TRES
    assert svc.NOMES_EQUIPES == {101: "Equipe 1", 102: "Equipe 2", 103: "Equipe 3"}
    # O mesmo objeto em todo lugar que importou pelo nome.
    for modulo in (team_scope, rota_atendimento, alertas_cerca, respostas_prontas):
        assert modulo.NOMES_EQUIPES is svc.NOMES_EQUIPES
    assert team_scope.numero_da_equipe is svc.numero_da_equipe
    assert team_scope.nome_da_equipe is svc.nome_da_equipe


def test_a_z_sem_acento_nem_maiuscula_e_com_o_numero_pelo_valor():
    nomes = ["Equipe 10", "norte", "Équipe 2", "Equipe 1", "Ação", "acre", "7", "", None]
    assert sorted(nomes, key=svc.chave_da_equipe) == [
        "",
        None,
        "7",
        "Ação",
        "acre",
        "Equipe 1",
        "Équipe 2",
        "Equipe 10",
        "norte",
    ]


async def test_le_o_cadastro_em_a_z_e_converte_a_equipe_nova(db):
    assert svc.equipe_de_vendas(4) is None and svc.numero_da_equipe(104) is None
    await _incluir(db, 4, "Norte")
    await _incluir(db, 10, "Equipe 10")
    lista = await svc.equipes_do_cadastro(db)
    assert [e["nome"] for e in lista] == ["Equipe 1", "Equipe 2", "Equipe 3", "Equipe 10", "Norte"]
    assert lista[-1] == {"id": 104, "numero": 4, "nome": "Norte"}
    assert svc.equipe_de_vendas(4) == 104 and svc.numero_da_equipe(104) == 4
    # Os códigos soltos do cairo não são equipe, nem None.
    for codigo in (201, 10001, None):
        assert svc.numero_da_equipe(codigo) is None
        assert svc.equipe_de_vendas(codigo) is None
    assert svc.nome_da_equipe(104) == "Norte"
    assert svc.nome_da_equipe(201) == "Equipe 201"
    assert svc.nome_da_equipe(201, "—") == "—"
    # Quem recebe a lista pode mexer nela sem estragar a guardada.
    lista[0]["nome"] = "x"
    assert (await svc.equipes_do_cadastro(db))[0]["nome"] == "Equipe 1"


async def test_renomear_e_excluir_chegam_a_quem_importou_pelo_nome(db):
    nomes = rota_atendimento.NOMES_EQUIPES
    await _renomear(db, 102, "Norte")
    await svc.equipes_do_cadastro(db)
    assert nomes[102] == "Norte" and alertas_cerca.NOMES_EQUIPES[102] == "Norte"
    await db.execute(delete(Equipe).where(Equipe.id == 103))
    await db.commit()
    await svc.equipes_do_cadastro(db)
    assert sorted(nomes) == [101, 102] and nomes is svc.NOMES_EQUIPES
    assert svc.equipe_de_vendas(3) is None and not respostas_prontas.equipe_valida(103)


async def test_cadastro_vazio_vale_a_reserva_ou_a_ultima(db):
    await db.execute(delete(Equipe))
    await db.commit()
    assert await svc.equipes_do_cadastro(db) == TRES
    await _incluir(db, 4, "Norte")
    assert [e["id"] for e in await svc.equipes_do_cadastro(db)] == [104]
    await db.execute(delete(Equipe))
    await db.commit()
    assert [e["id"] for e in await svc.equipes_do_cadastro(db)] == [104]
    assert svc.NOMES_EQUIPES == {104: "Norte"}


async def test_leitura_que_falha_nao_estraga_a_transacao(db, monkeypatch, make_user):
    async def _quebra(session):
        await session.execute(select(Equipe.id, Equipe.nome).where(Equipe.nome == 1 / 0))

    async def _quebra_no_banco(session):
        from sqlalchemy import text

        await session.execute(text("SELECT * FROM tabela_que_nao_existe"))

    quem = (await make_user()).id
    for leitura in (_quebra, _quebra_no_banco):
        monkeypatch.setattr(svc, "_ler", leitura)
        db.add(Equipe(id=104, numero=4, nome="Norte"))  # pendente, de quem chamou
        assert await svc.equipes_do_cadastro(db) == TRES
        # A transação segue de pé, com o que já estava nela.
        assert (await db.execute(select(User.id).where(User.id == quem))).scalar_one() == quem
        assert (await db.execute(select(Equipe.id).where(Equipe.id == 104))).scalar_one() == 104
        await db.rollback()


async def test_sem_sessao_abre_uma_e_sem_banco_vale_a_reserva(db, monkeypatch):
    await _renomear(db, 101, "Sul")
    assert "Sul" in [e["nome"] for e in await svc.equipes_do_cadastro()]

    import app.db as banco

    def _fora():
        raise OSError("sem banco")

    monkeypatch.setattr(banco, "SessionLocal", _fora)
    assert "Sul" in [e["nome"] for e in await svc.equipes_do_cadastro()]  # a última leitura
    monkeypatch.setattr(svc, "_ultima", None)
    assert await svc.equipes_do_cadastro() == TRES


def test_o_erp_importa_sem_o_model():
    """O ERP usa este módulo e não lê o cadastro: importar não pode trazer os models."""
    codigo = (
        "import sys; import app.services.equipes as e; "
        "assert e.numero_da_equipe(102) == 2; "
        "print(sorted(m for m in sys.modules if m.startswith(('app.models', 'sqlalchemy'))))"
    )
    r = subprocess.run([sys.executable, "-c", codigo], capture_output=True, text=True)  # noqa: S603
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "[]"


# ------------------------------------------------------------------ quem lê


def _loja(dono, sales_team: int | None, conta: str, **k) -> StoreInfo:
    numero = None if sales_team is None else sales_team - 100
    return StoreInfo(
        user_id=dono.id,
        platform="Shopee",
        account_name=conta,
        sales_team=sales_team,
        commercial_team=numero if numero in (1, 2, 3) else None,
        **k,
    )


async def test_o_nome_novo_aparece_nas_telas(client, db, make_user, auth_as):
    admin = await make_user(role=UserRole.ADMIN)
    db.add_all([_loja(admin, 101, "aurora"), _loja(admin, 102, "bravo")])
    await db.commit()
    auth_as(admin)

    async def nomes() -> list[str]:
        r = await client.get("/api/faturamento")
        assert r.status_code == 200, r.text
        return [e["nome"] for e in r.json()["equipes"]]

    assert await nomes() == ["Equipe 1", "Equipe 2"]
    await _renomear(db, 102, "Norte")
    assert await nomes() == ["Equipe 1", "Norte"]
    assert rota_pricing._rotulo_equipe(102) == "Norte"
    assert rota_pricing._rotulo_equipe(999) == "Equipe 999"


async def test_a_equipe_nova_vale_na_cerca_e_no_me(client, db, make_user, auth_as):
    """A pessoa da 104: lê os pedidos e os anúncios da equipe 4 e mexe no pedido como as três."""
    await _incluir(db, 4, "Norte")
    pessoa = await make_user(
        permissions={"erp_pedidos": {"view": True}, "produtos": {"view": True}}
    )
    pessoa.sales_teams = [104]
    pessoa.stock_tags = ["celular"]
    await db.commit()
    assert not erp_acesso.das_equipes_de_venda(pessoa)  # este processo ainda não leu
    cerca = await estoque_anuncios.cerca_da_pessoa(db, pessoa)
    assert cerca is not None and cerca.equipes == frozenset({"4"})
    assert pedidos_consulta._equipes(pessoa) == ["4"]

    svc._ultima = None
    svc._atualizar_mapas(svc.RESERVA_EQUIPES)
    auth_as(pessoa)
    r = await client.get("/api/auth/me")
    assert r.status_code == 200, r.text
    assert r.json()["erp_pedido_produtos"] is erp_acesso.ve_pedidos(pessoa)
    assert erp_acesso.das_equipes_de_venda(pessoa)


async def test_alertas_e_respostas_prontas_leem_o_cadastro(client, db, make_user, auth_as):
    await _incluir(db, 4, "Norte")
    admin = await make_user(role=UserRole.ADMIN)
    assert await alertas_cerca.opcoes_de_equipe(db, admin) == [
        "adm",
        "101",
        "102",
        "103",
        "104",
        "pessoal",
    ]
    svc._ultima = None
    svc._atualizar_mapas(svc.RESERVA_EQUIPES)
    auth_as(admin)
    corpo = {"titulo": "Prazo", "texto": "Olá, chega amanhã.", "equipe": 104}
    r = await client.post("/api/atendimento/modelos", json=corpo)
    assert r.status_code == 201, r.text
    assert (r.json()["equipe"], r.json()["equipe_nome"]) == (104, "Norte")
    await _renomear(db, 104, "Sul")
    r = await client.get("/api/atendimento/modelos")
    assert [m["equipe_nome"] for m in r.json()] == ["Sul"]
    r = await client.post("/api/atendimento/modelos", json={**corpo, "equipe": 201})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "equipe_invalida"


@pytest.mark.parametrize("codigo", [201, 10001])
def test_codigo_solto_nao_e_equipe(codigo):
    assert not respostas_prontas.equipe_valida(codigo)
    assert svc.nome_da_equipe(codigo) == f"Equipe {codigo}"
