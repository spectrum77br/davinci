"""A trava dos três nomes de Condição (30/11/2026): Avulso, Novo e Salvado.

O sistema passa a procurar essas três condições pelo NOME (services/produto_condicao): a Devolução
marca sozinha e as telas perguntam "é avulso? é salvado?". Por isso, em Cadastros › Produtos
(routers/produto_cadastros):

- renomear, excluir ou trocar de tipo uma das três é recusado (409 `condicao_nome_fixo`), com ou
  sem produto usando, com a frase que explica; a lixeira já avisa antes (GET /uso `bloqueia`);
- só a grafia pode mudar ("Avulso" → "AVULSO"): a chave continua a mesma;
- nenhuma OUTRA condição passa a ter um dos três nomes com outra grafia ("Avulsó": 409
  `condicao_nome_reservado`);
- criar, renomear e excluir as outras condições continua liberado; e um nome igual em outro tipo
  (a cor "Novo") não tem trava nenhuma.
Só dados FALSOS; nenhuma rede.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ProdutoCadastro, ProdutoCadastroTipo, ProdutoRegraCondicao, UserRole
from app.models.produto_cadastro import (
    CHAVE_CATEGORIA,
    CHAVE_CONDICAO,
    CHAVE_COR,
    CHAVE_TAG_ENVIO,
)
from app.services import produto_condicao as pc

CADS = "/api/produto-cadastros"
TAGS = (".cd", ".ci", ".pi", ".ra", ".sa", ".sp")
FIXAS = ("Avulso", "Novo", "Salvado")


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user, auth_as):
    """Os tipos de Cadastros › Produtos, com a Condição da 0522 (Avulso, Novo e Salvado) e a
    administradora já autenticada."""
    admin = await make_user(role=UserRole.ADMIN)
    cat = ProdutoCadastroTipo(nome="Categoria", chave=CHAVE_CATEGORIA)
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    cor = ProdutoCadastroTipo(nome="Cor", chave=CHAVE_COR)
    cond = ProdutoCadastroTipo(nome="Condição", chave=CHAVE_CONDICAO)
    db.add_all([cat, tag, cor, cond])
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in TAGS)
    fixas = {n: ProdutoCadastro(tipo_id=cond.id, nome=n) for n in FIXAS}
    db.add_all(fixas.values())
    await db.commit()
    auth_as(admin)
    return SimpleNamespace(admin=admin, tipo_cor=cor, tipo_cond=cond, fixas=fixas)


async def _nomes(db: AsyncSession, tipo: ProdutoCadastroTipo) -> list[str]:
    return sorted(
        (
            await db.execute(
                select(ProdutoCadastro.nome)
                .where(ProdutoCadastro.tipo_id == tipo.id)
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )


def _recusa_fixa(r, nome: str) -> None:
    assert r.status_code == 409, r.text
    detalhe = r.json()["detail"]
    assert detalhe["code"] == "condicao_nome_fixo"
    # A frase explica, em português, que o sistema usa esse nome.
    assert detalhe["mensagem"].startswith(
        f"A condição “{nome}” não pode ser renomeada nem excluída: o sistema usa"
    )
    assert "o sistema usa esta condição pelo nome" in detalhe["mensagem"]
    assert "crie uma condição nova" in detalhe["mensagem"]


# ================================================================ as três não mudam


@pytest.mark.parametrize("nome", FIXAS)
async def test_renomear_uma_das_tres_e_recusado(client, db: AsyncSession, cena, nome):
    r = await client.patch(f"{CADS}/{cena.fixas[nome].id}", json={"nome": "Unitário"})
    _recusa_fixa(r, nome)
    # Trocar uma pela outra também não (nem chega no "nome repetido").
    outra = next(n for n in FIXAS if n != nome)
    _recusa_fixa(await client.patch(f"{CADS}/{cena.fixas[nome].id}", json={"nome": outra}), nome)
    assert await _nomes(db, cena.tipo_cond) == ["Avulso", "Novo", "Salvado"]


@pytest.mark.parametrize("nome", FIXAS)
async def test_excluir_uma_das_tres_e_recusado_sem_uso_e_com_uso(
    client, db: AsyncSession, cena, nome
):
    url = f"{CADS}/{cena.fixas[nome].id}"
    # Sem nenhum produto usando.
    _recusa_fixa(await client.delete(url), nome)
    _recusa_fixa(await client.delete(f"{url}?confirmar=true"), nome)
    # Com produto usando: a mesma recusa (não adianta desmarcar nos produtos antes).
    db.add(ProdutoRegraCondicao(sku_base="z0001", condicao_id=cena.fixas[nome].id))
    await db.commit()
    _recusa_fixa(await client.delete(url), nome)
    assert await _nomes(db, cena.tipo_cond) == ["Avulso", "Novo", "Salvado"]
    assert (await db.execute(select(ProdutoRegraCondicao.sku_base))).scalars().all() == ["z0001"]


async def test_trocar_o_tipo_de_uma_das_tres_e_recusado(client, db: AsyncSession, cena):
    for corpo in (
        {"tipo_id": str(cena.tipo_cor.id)},
        {"tipo_id": str(cena.tipo_cor.id), "confirmar": True},
        {"tipo_id": str(cena.tipo_cor.id), "nome": "Avulso claro"},
    ):
        r = await client.patch(f"{CADS}/{cena.fixas['Avulso'].id}", json=corpo)
        _recusa_fixa(r, "Avulso")
    assert await _nomes(db, cena.tipo_cond) == ["Avulso", "Novo", "Salvado"]
    assert await _nomes(db, cena.tipo_cor) == []


async def test_so_a_grafia_pode_mudar_e_a_chave_continua(client, db: AsyncSession, cena):
    for grafia in ("AVULSO", "avulso", "Avulso"):
        r = await client.patch(f"{CADS}/{cena.fixas['Avulso'].id}", json={"nome": grafia})
        assert r.status_code == 200, r.text
        assert r.json()["nome"] == grafia
    r = await client.patch(f"{CADS}/{cena.fixas['Salvado'].id}", json={"nome": "SALVADO"})
    assert r.status_code == 200, r.text
    assert await _nomes(db, cena.tipo_cond) == ["Avulso", "Novo", "SALVADO"]
    # O sistema continua achando as três pela chave: a escrita marca com a grafia nova (uma por
    # produto desde a M-201).
    for i, chave in enumerate(pc.CHAVES):
        m = await pc.marcar_condicao(db, f"z010{i}.sp", chave, None)
        assert m.marcadas == (chave,) and m.sem_cadastro == ()
    await db.commit()
    leitor = await pc.carregar_leitor(db)
    assert [leitor.condicoes(f"z010{i}") for i in range(3)] == [frozenset({c}) for c in pc.CHAVES]
    # Continua travada depois de mudar a grafia.
    _recusa_fixa(
        await client.patch(f"{CADS}/{cena.fixas['Salvado'].id}", json={"nome": "Usado"}), "SALVADO"
    )


async def test_a_lixeira_ja_avisa_antes_pelo_uso(client, db: AsyncSession, cena):
    uso = (await client.get(f"{CADS}/{cena.fixas['Novo'].id}/uso")).json()
    assert uso["regra"] == "condicao" and uso["bloqueia"] is True and uso["produtos"] == 0
    assert uso["mensagem"].startswith("A condição “Novo” não pode ser renomeada nem excluída")
    db.add(ProdutoRegraCondicao(sku_base="z0001", condicao_id=cena.fixas["Novo"].id))
    db.add(ProdutoRegraCondicao(sku_base="z0002", condicao_id=cena.fixas["Novo"].id))
    await db.commit()
    uso = (await client.get(f"{CADS}/{cena.fixas['Novo'].id}/uso")).json()
    assert (uso["produtos"], uso["bloqueia"]) == (2, True)
    assert "o sistema usa esta condição pelo nome" in uso["mensagem"]


# ================================================================ as outras continuam livres


async def test_criar_renomear_e_excluir_outras_condicoes_continua_liberado(
    client, db: AsyncSession, cena
):
    r = await client.post(CADS, json={"tipo_id": str(cena.tipo_cond.id), "nome": "Vitrine"})
    assert r.status_code == 201, r.text
    vitrine = r.json()["id"]
    r = await client.post(CADS, json={"tipo_id": str(cena.tipo_cond.id), "nome": "Usado"})
    assert r.status_code == 201, r.text
    usado = r.json()["id"]
    # Nomes que só contêm a palavra não são os três.
    r = await client.post(CADS, json={"tipo_id": str(cena.tipo_cond.id), "nome": "Novo na caixa"})
    assert r.status_code == 201, r.text
    assert (await client.get(f"{CADS}/{vitrine}/uso")).json()["bloqueia"] is False
    r = await client.patch(f"{CADS}/{vitrine}", json={"nome": "Mostruário"})
    assert r.status_code == 200 and r.json()["nome"] == "Mostruário"
    assert (await client.delete(f"{CADS}/{vitrine}")).status_code == 204
    assert (await client.delete(f"{CADS}/{usado}")).status_code == 204
    assert await _nomes(db, cena.tipo_cond) == ["Avulso", "Novo", "Novo na caixa", "Salvado"]
    nomes = [c["nome"] for c in (await client.get(f"{CADS}/condicoes")).json()["condicoes"]]
    assert nomes == ["Avulso", "Novo", "Novo na caixa", "Salvado"]


async def test_nenhuma_outra_vira_uma_das_tres_com_outra_grafia(client, db: AsyncSession, cena):
    # Igual sem olhar maiúsculas: a regra de sempre (nome repetido).
    r = await client.post(CADS, json={"tipo_id": str(cena.tipo_cond.id), "nome": "avulso"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "nome_repetido"
    # Com acento o índice único não vê: a trava recusa.
    r = await client.post(CADS, json={"tipo_id": str(cena.tipo_cond.id), "nome": "Avulsó"})
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["code"] == "condicao_nome_reservado"
    assert r.json()["detail"]["mensagem"] == (
        "Já existe a condição “Avulso”, que o sistema usa pelo nome; escolha outro nome."
    )
    r = await client.post(CADS, json={"tipo_id": str(cena.tipo_cond.id), "nome": "Vitrine"})
    vitrine = r.json()["id"]
    r = await client.patch(f"{CADS}/{vitrine}", json={"nome": "Sálvado"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "condicao_nome_reservado"
    r = await client.patch(f"{CADS}/{vitrine}", json={"nome": "Novo"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "nome_repetido"
    assert await _nomes(db, cena.tipo_cond) == ["Avulso", "Novo", "Salvado", "Vitrine"]


async def test_num_banco_sem_as_tres_a_primeira_pode_ser_criada(client, db: AsyncSession, cena):
    """Banco sem a carga da 0522 (ou tipo recém-criado): incluir "Avulso" não é recusado — a
    trava só segura o nome que já existe."""
    await db.execute(
        ProdutoCadastro.__table__.delete().where(ProdutoCadastro.tipo_id == cena.tipo_cond.id)
    )
    await db.commit()
    r = await client.post(CADS, json={"tipo_id": str(cena.tipo_cond.id), "nome": "Avulso"})
    assert r.status_code == 201, r.text
    # E a partir daí ela já é uma das três.
    _recusa_fixa(await client.delete(f"{CADS}/{r.json()['id']}"), "Avulso")


async def test_o_mesmo_nome_em_outro_tipo_nao_tem_trava(client, db: AsyncSession, cena):
    r = await client.post(CADS, json={"tipo_id": str(cena.tipo_cor.id), "nome": "Novo"})
    assert r.status_code == 201, r.text
    cor = r.json()["id"]
    assert (await client.get(f"{CADS}/{cor}/uso")).json()["bloqueia"] is False
    r = await client.patch(f"{CADS}/{cor}", json={"nome": "Salvado"})
    assert r.status_code == 200, r.text
    assert (await client.delete(f"{CADS}/{cor}")).status_code == 204
    # Uma cor que vira Condição com o nome de uma das três (outra grafia) é recusada.
    r = await client.post(CADS, json={"tipo_id": str(cena.tipo_cor.id), "nome": "Nôvo"})
    r = await client.patch(f"{CADS}/{r.json()['id']}", json={"tipo_id": str(cena.tipo_cond.id)})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "condicao_nome_reservado"
    assert await _nomes(db, cena.tipo_cor) == ["Nôvo"]


async def test_quem_nao_e_administrador_continua_sem_mexer(client, cena, make_user, auth_as):
    auth_as(await make_user(permissions={"cadastro_produtos": {"view": True, "edit": True}}))
    r = await client.patch(f"{CADS}/{cena.fixas['Avulso'].id}", json={"nome": "AVULSO"})
    assert r.status_code == 403
    assert (await client.delete(f"{CADS}/{cena.fixas['Avulso'].id}")).status_code == 403
