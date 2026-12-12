"""M-760 (11/12/2026): o nome da conta na Conciliação vem de Cadastros › Contas.

Regra do dono: "o certo é mostrar a plataforma pela cadastro → conta"; a conta que chegou e não
existe mais no DaVinci está arquivada, e os dados ficam. GET /api/conciliacao/lojas passa a trazer
`nome` = o account_name da Conta (ativa ou arquivada), sem o "(plataforma)": "Atlas (shopee)" vira
"jlas". A Conta é achada pela integração da loja (nome + plataforma, sem maiúscula nem espaço;
mercadolivre = ml) ou, na âncora da Temu, pelo código da loja do Bling (como na M-759). A chave
(`conta`), os dados, o ?loja= e as rotas não mudam; loja que não casa fica com o nome de hoje.
"""

from __future__ import annotations

import time
from datetime import UTC, date, datetime

from sqlalchemy import select

from app.models import ConciliacaoLoja, Integration, IntegrationPlatform, StoreInfo
from app.security.cipher import encrypt_json


async def _integracao(db, dono, plataforma, nome, *, ancora=False) -> Integration:
    integ = Integration(
        user_id=dono.id,
        platform=plataforma,
        name=nome,
        status="ancora" if ancora else "active",
        credentials=b""
        if ancora
        else encrypt_json({"access_token": "tok", "expires_at": int(time.time()) + 3600}),
        archived_at=datetime(2026, 11, 17, tzinfo=UTC) if ancora else None,
    )
    db.add(integ)
    await db.flush()
    return integ


async def _loja(db, dono, plataforma, nome_integ, conta, *, ancora=False, bling_loja=None):
    integ = await _integracao(db, dono, plataforma, nome_integ, ancora=ancora)
    loja = ConciliacaoLoja(
        integration_id=integ.id,
        platform=plataforma,
        conta=conta,
        inicio=date(2026, 10, 24),
        modo_extrato="upload" if ancora else "api",
        bling_loja=bling_loja,
    )
    db.add(loja)
    await db.flush()
    return loja


def _conta(dono, plataforma, nome, *, arquivada=False, codigo=None) -> StoreInfo:
    return StoreInfo(
        user_id=dono.id,
        platform=plataforma,
        account_name=nome,
        bling_store_id=codigo,
        archived_at=datetime(2026, 12, 1, tzinfo=UTC) if arquivada else None,
    )


async def _cenario(db, make_user):
    dono = await make_user()
    shopee, ml, temu = IntegrationPlatform.SHOPEE, IntegrationPlatform.ML, IntegrationPlatform.TEMU
    # o exemplo do pedido: a integração 8355795c foi renomeada para "Jlas" e é a conta "jlas"
    await _loja(db, dono, shopee, "Jlas", "Atlas (shopee)")
    # integração com espaço na frente; a Conta está arquivada (os dados ficam, o nome também)
    await _loja(db, dono, ml, " barbosa", "barbosa (ml)")
    # Conta gravada com a plataforma "mercadolivre"
    await _loja(db, dono, ml, "Poofy", "Poofy (ml)")
    # a âncora da Temu: sem nome pra casar, vale o código da loja do Bling
    await _loja(
        db, dono, temu, "eron (temu) · só conciliação", "eron (temu)", ancora=True,
        bling_loja="206288707",
    )
    # nenhuma Conta casa: fica o nome de hoje
    await _loja(db, dono, shopee, "Minas", "Minas")
    # Conta com o mesmo nome em OUTRA plataforma não vale
    await _loja(db, dono, ml, "kfa", "kfa (ml)")
    # a ativa vale antes da arquivada
    await _loja(db, dono, shopee, "Vita", "Vita (shopee)")
    # duas Contas ativas com nomes diferentes que dão a mesma chave: não se adivinha
    await _loja(db, dono, shopee, "mega", "mega (shopee)")
    db.add_all(
        [
            _conta(dono, "shopee", "jlas"),
            _conta(dono, "ml", "barbosa", arquivada=True),
            _conta(dono, "mercadolivre", "poofy"),
            _conta(dono, "temu", "eron", codigo="206288707"),
            _conta(dono, "temu", "barbosa", codigo="205925390"),
            _conta(dono, "shopee", "kfa"),
            _conta(dono, "shopee", "vita antiga", arquivada=True),
            _conta(dono, "shopee", "VITA", arquivada=True),
            _conta(dono, "shopee", "Vita "),
            _conta(dono, "shopee", "Mega"),
            _conta(dono, "shopee", "mega"),
        ]
    )
    await db.commit()


async def test_lojas_trazem_o_nome_de_cadastros_contas(db, make_user, auth_as, client):
    await _cenario(db, make_user)
    auth_as(await make_user(permissions={"conciliacao": {"view": True}}))

    r = await client.get("/api/conciliacao/lojas")
    assert r.status_code == 200, r.text
    nomes = {x["conta"]: x["nome"] for x in r.json()["lojas"]}
    assert nomes == {
        "Atlas (shopee)": "jlas",
        "barbosa (ml)": "barbosa",
        "Poofy (ml)": "poofy",
        "eron (temu)": "eron",
        "Minas": "Minas",
        "kfa (ml)": "kfa (ml)",
        "Vita (shopee)": "Vita",
        "mega (shopee)": "mega (shopee)",
    }


async def test_a_chave_e_os_dados_da_loja_nao_mudam(db, make_user, auth_as, client):
    await _cenario(db, make_user)
    auth_as(await make_user(permissions={"conciliacao": {"view": True}}))

    r = await client.get("/api/conciliacao/lojas")
    loja = next(x for x in r.json()["lojas"] if x["nome"] == "jlas")
    # a chave continua o nome de hoje (filtro, ?loja=, links do Vigia, /lojas/{conta})
    assert loja["conta"] == "Atlas (shopee)" and loja["platform"] == "shopee"
    integ = (
        await db.execute(select(Integration).where(Integration.name == "Jlas"))
    ).scalar_one()
    assert loja["integration_id"] == str(integ.id)
    # a URL antiga continua abrindo a loja
    r2 = await client.get("/api/conciliacao/pedidos", params={"loja": "Atlas (shopee)"})
    assert r2.status_code == 200, r2.text
    # nada gravado muda: as lojas continuam com o nome de hoje e nenhuma some
    contas = sorted((await db.execute(select(ConciliacaoLoja.conta))).scalars().all())
    assert contas == sorted(
        [
            "Atlas (shopee)",
            "barbosa (ml)",
            "Poofy (ml)",
            "eron (temu)",
            "Minas",
            "kfa (ml)",
            "Vita (shopee)",
            "mega (shopee)",
        ]
    )
    assert len(r.json()["lojas"]) == 8


async def test_sem_conta_nenhuma_o_nome_e_o_de_hoje(db, make_user, auth_as, client):
    dono = await make_user()
    await _loja(db, dono, IntegrationPlatform.ML, "jlas2", "jlas2")
    await db.commit()
    auth_as(await make_user(permissions={"conciliacao": {"view": True}}))

    r = await client.get("/api/conciliacao/lojas")
    assert [(x["conta"], x["nome"]) for x in r.json()["lojas"]] == [("jlas2", "jlas2")]
