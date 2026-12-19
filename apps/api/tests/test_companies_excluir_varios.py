"""M-569 (Harry 06/12/2026, pedido do dono): Cadastros › Empresas exclui as empresas marcadas pela
lixeira da barra (a peça comum da M-550: services/excluir_varios.py). A rota de lote
POST /api/companies/excluir-varios faz, em CADA empresa, a MESMA exclusão do DELETE de hoje:

- a senha extra da tela (sem a chave: 401 empresas_locked) e a permissão `empresa`/excluir (sem
  ela: 403 para o pedido inteiro, nada sai);
- cada empresa sai inteira, com as contas (stores) e os vínculos de Cadastros (cadastros_stores),
  ou não sai: a que tem banco cadastrado (FK RESTRICT; hoje o DELETE dá erro 500) volta recusada
  com o motivo, e o que já tinha sido apagado dela volta (rollback daquela empresa);
- o que não existe (já saiu, id que não é de empresa) volta "Não encontrado.";
- não é tudo ou nada: a recusa de uma não segura as outras; até 1.000 de uma vez (acima, recusa
  todas sem apagar nenhuma);
- a rota não tem o "só conferir" (a confirmação de hoje não mostra contagem): o pedido com ele é
  recusado e nada sai.

Só empresas de teste, criadas e apagadas pelo próprio teste no banco descartável.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.main import app
from app.models import Cadastro, CadastroStore, Company, Store, UserRole
from app.models.banco import Banco
from app.models.company_certificate import CompanyCertificate
from app.models.enums import CadastroTipo, Marketplace
from app.routers import companies as rota_empresas
from app.security.cipher import encrypt_bytes
from app.security.senha_extra import require_empresas_unlock
from app.services.excluir_varios import LIMITE, MOTIVO_LIMITE, MOTIVO_SEM_CONFERENCIA
from tests.cadastro_conta_financeira import ligacoes

URL = "/api/companies/excluir-varios"


async def _empresa(db, apelido: str) -> Company:
    c = Company(razao_social=f"{apelido} LTDA", apelido=apelido)
    db.add(c)
    await db.commit()
    await db.refresh(c)
    return c


async def _conta_com_vinculo(db, empresa: Company) -> tuple[Store, Cadastro]:
    """Uma conta de teste sem integração (nada sincroniza) e um cadastro ligado a ela."""
    s = Store(company_id=empresa.id, marketplace=Marketplace.ML)
    cad = Cadastro(tipo=CadastroTipo.FONE, codigo=f"119{uuid.uuid4().int % 10**8:08d}")
    db.add_all([s, cad])
    await db.flush()
    db.add(CadastroStore(cadastro_id=cad.id, store_id=s.id))
    await db.commit()
    return s, cad


async def _banco(db, empresa: Company) -> None:
    db.add(
        Banco(
            company_id=empresa.id,
            banco="Banco de teste",
            agencia="0001",
            conta="12345-6",
            nome="teste · banco",
            **await ligacoes(db, "Banco de teste"),  # M-1118
        )
    )
    await db.commit()


async def _existe(db, modelo, **filtro) -> int:
    q = select(func.count()).select_from(modelo)
    for k, v in filtro.items():
        q = q.where(getattr(modelo, k) == v)
    return (await db.execute(q)).scalar_one()


@pytest.fixture
async def admin(make_user, auth_as):
    u = await make_user(role=UserRole.ADMIN)
    auth_as(u)
    return u


# ---------------------------------------------------------------- (d)/(f) as marcadas saem


async def test_duas_saem_com_as_contas_e_os_vinculos(client, db, admin):
    um = await _empresa(db, "TESTE LOTE 1")
    dois = await _empresa(db, "TESTE LOTE 2")
    outra = await _empresa(db, "TESTE FICA")
    s, cad = await _conta_com_vinculo(db, um)
    db.add(
        CompanyCertificate(
            company_id=um.id, filename="x.pfx", size_bytes=1, blob=encrypt_bytes(b"x")
        )
    )
    await db.commit()

    r = await client.post(URL, json={"ids": [str(um.id), str(dois.id)]})
    assert r.status_code == 200, r.text
    assert r.json() == {"excluidos": [str(um.id), str(dois.id)], "recusados": [], "notas": []}

    assert await _existe(db, Company, id=um.id) == 0
    assert await _existe(db, Company, id=dois.id) == 0
    # As contas e os vínculos da empresa saem junto (como no DELETE de hoje); o cadastro do
    # telefone continua (só o vínculo sai).
    assert await _existe(db, Store, id=s.id) == 0
    assert await _existe(db, CadastroStore, cadastro_id=cad.id) == 0
    assert await _existe(db, Cadastro, id=cad.id) == 1
    assert await _existe(db, CompanyCertificate, company_id=um.id) == 0
    # A que não foi marcada fica.
    assert await _existe(db, Company, id=outra.id) == 1


# ---------------------------------------------------------------- válidas + recusadas


async def test_validas_saem_e_as_recusadas_voltam_com_o_motivo(client, db, admin):
    sai = await _empresa(db, "TESTE LOTE SAI")
    presa = await _empresa(db, "TESTE LOTE BANCO")
    await _banco(db, presa)
    s, cad = await _conta_com_vinculo(db, presa)
    sumida = str(uuid.uuid4())

    r = await client.post(URL, json={"ids": [str(presa.id), str(sai.id), sumida, "abc"]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["excluidos"] == [str(sai.id)]
    assert body["recusados"] == [
        {"id": str(presa.id), "nome": "TESTE LOTE BANCO", "motivo": "Tem banco cadastrado."},
        {"id": sumida, "nome": sumida, "motivo": "Não encontrado."},
        {"id": "abc", "nome": "abc", "motivo": "Não encontrado."},
    ]
    assert await _existe(db, Company, id=sai.id) == 0
    # A recusada sai inteira ou não sai: a empresa, a conta, o vínculo e o banco continuam.
    assert await _existe(db, Company, id=presa.id) == 1
    assert await _existe(db, Store, id=s.id) == 1
    assert await _existe(db, CadastroStore, cadastro_id=cad.id, store_id=s.id) == 1
    assert await _existe(db, Banco, company_id=presa.id) == 1


async def test_recusa_no_meio_nao_segura_as_seguintes(client, db, admin):
    presa = await _empresa(db, "TESTE LOTE A")
    await _banco(db, presa)
    depois = await _empresa(db, "TESTE LOTE B")
    await _conta_com_vinculo(db, depois)

    r = await client.post(URL, json={"ids": [str(presa.id), str(depois.id)]})
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == [str(depois.id)]
    assert [x["id"] for x in r.json()["recusados"]] == [str(presa.id)]
    assert await _existe(db, Company, id=depois.id) == 0
    assert await _existe(db, Store, company_id=depois.id) == 0


async def test_repetido_conta_uma_vez(client, db, admin):
    um = await _empresa(db, "TESTE LOTE 1")
    r = await client.post(URL, json={"ids": [str(um.id), str(um.id), ""]})
    assert r.status_code == 200, r.text
    assert r.json() == {"excluidos": [str(um.id)], "recusados": [], "notas": []}


# ---------------------------------------------------------------- limite de 1.000


async def test_mil_e_um_ids_recusa_tudo_e_nada_sai(client, db, admin):
    um = await _empresa(db, "TESTE LOTE 1")
    ids = [str(um.id)] + [str(uuid.uuid4()) for _ in range(LIMITE)]
    r = await client.post(URL, json={"ids": ids})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["excluidos"] == []
    assert len(body["recusados"]) == LIMITE + 1
    assert {x["motivo"] for x in body["recusados"]} == {MOTIVO_LIMITE}
    assert await _existe(db, Company, id=um.id) == 1


# ---------------------------------------------------------------- permissão e senha extra


async def test_sem_permissao_de_excluir_a_rota_recusa_e_nada_sai(client, db, make_user, auth_as):
    um = await _empresa(db, "TESTE LOTE 1")
    # Vê e edita Empresas, mas não exclui (usuário de teste do próprio teste).
    u = await make_user(
        role=UserRole.USER, permissions={"empresa": {"view": True, "edit": True, "delete": False}}
    )
    auth_as(u)
    r = await client.post(URL, json={"ids": [str(um.id)]})
    assert r.status_code == 403
    assert r.json()["detail"]["code"] == "forbidden"
    assert await _existe(db, Company, id=um.id) == 1
    # O DELETE de hoje recusa do mesmo jeito.
    assert (await client.delete(f"/api/companies/{um.id}")).status_code == 403


async def test_com_a_permissao_de_excluir_quem_nao_e_admin_exclui(client, db, make_user, auth_as):
    um = await _empresa(db, "TESTE LOTE 1")
    u = await make_user(role=UserRole.USER, permissions={"empresa": {"view": True, "delete": True}})
    auth_as(u)
    r = await client.post(URL, json={"ids": [str(um.id)]})
    assert r.status_code == 200, r.text
    assert r.json()["excluidos"] == [str(um.id)]


async def test_sem_a_senha_extra_a_rota_recusa_e_nada_sai(client, db, admin):
    um = await _empresa(db, "TESTE LOTE 1")
    app.dependency_overrides.pop(require_empresas_unlock, None)
    r = await client.post(URL, json={"ids": [str(um.id)]})
    assert r.status_code == 401
    assert r.json()["detail"]["code"] == "empresas_locked"
    assert await _existe(db, Company, id=um.id) == 1


# ---------------------------------------------------------------- sem "só conferir"


async def test_so_conferir_e_recusado_e_nada_sai(client, db, admin):
    um = await _empresa(db, "TESTE LOTE 1")
    r = await client.post(URL, json={"ids": [str(um.id)], "so_conferir": True})
    assert r.status_code == 400
    assert r.json()["detail"] == MOTIVO_SEM_CONFERENCIA
    assert await _existe(db, Company, id=um.id) == 1


# ---------------------------------------------------------------- o DELETE de hoje não muda


async def test_delete_de_um_continua_igual(client, db, admin):
    um = await _empresa(db, "TESTE LOTE 1")
    s, cad = await _conta_com_vinculo(db, um)
    r = await client.delete(f"/api/companies/{um.id}")
    assert r.status_code == 204
    assert await _existe(db, Company, id=um.id) == 0
    assert await _existe(db, Store, id=s.id) == 0
    assert await _existe(db, CadastroStore, cadastro_id=cad.id) == 0
    r = await client.delete(f"/api/companies/{um.id}")
    assert r.status_code == 404
    assert r.json()["detail"] == {"code": "company_not_found"}


async def test_delete_de_empresa_com_banco_segue_sem_apagar(client, db, admin):
    presa = await _empresa(db, "TESTE LOTE BANCO")
    await _banco(db, presa)
    # Hoje: o banco barra a exclusão (erro do servidor); nada sai.
    with pytest.raises(IntegrityError):
        await client.delete(f"/api/companies/{presa.id}")
    assert await _existe(db, Company, id=presa.id) == 1


# ---------------------------------------------------------------- o motivo de cada trava


class _CausaError(Exception):
    def __init__(self, sqlstate: str, constraint_name: str | None) -> None:
        super().__init__("erro do banco")
        self.sqlstate = sqlstate
        self.constraint_name = constraint_name


def _erro(sqlstate: str, trava: str | None) -> IntegrityError:
    orig = Exception("orig")
    orig.__cause__ = _CausaError(sqlstate, trava)
    return IntegrityError("DELETE", {}, orig)


def test_motivo_de_cada_trava():
    m = rota_empresas._motivo_presa
    # ON DELETE RESTRICT responde 23001; a FK comum (NO ACTION), 23503.
    assert m(_erro("23001", "fk_bancos_company_id_companies")) == "Tem banco cadastrado."
    assert m(_erro("23503", "fk_bancos_company_id_companies")) == "Tem banco cadastrado."
    assert m(_erro("23503", "fk_nfse_emissao_company_id_companies")) == (
        "Tem nota de serviço emitida."
    )
    assert m(_erro("23503", "fk_compra_pedido_company_id_companies")) == "Tem compra lançada."
    assert m(_erro("23503", "fk_outra_coisa")) == "Está ligada a outro cadastro."
    # Outro erro do banco não vira motivo: segue como erro (a peça recusa com a frase comum).
    assert m(_erro("23505", "uq_x")) is None
