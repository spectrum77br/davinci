"""Login de loja para o Gerente de Chamados (Marco, 15/12/2026: "Sim, faz").

Quando a sessão da loja cai no perfil do AdsPower, o gerente pede o usuário e a senha que já
estão na tela Lojas. Os freios ficam no servidor: só o cérebro do gerente, só plataforma liberada
(Temu; no mesmo dia Shopee, TikTok e Mercado Livre: "e ml tambem"),
login do cadastro que caiba na tela, uma entrega por loja por dia, e cada entrega registrada em
`chamado_login_usos` (sem a senha)."""

from __future__ import annotations

import hashlib

import pytest
from sqlalchemy import select

from app.models import Chamado, ChamadoCerebro, ChamadoLoginUso, StoreInfo
from app.security.cipher import encrypt

pytestmark = pytest.mark.asyncio

_LEGADO = "tok-nf-legado"  # noqa: S105
_GERENTE = "cerebro_gerente_login"  # noqa: S105
_IA = "cerebro_ia_de_chamado_login"  # noqa: S105
_H = {"X-Agent-Token": _GERENTE}
_URL = "/api/chamados/agent/login-loja"
_SENHA = "segredo-de-teste"  # noqa: S105
_BARBOSA = {"plataforma": "temu", "perfil": "115"}
_POOFY = {"plataforma": "tiktok", "perfil": "81"}  # cadastro só com a parte antes do @
_VITA = {"plataforma": "shopee", "perfil": "70"}  # idem


@pytest.fixture
async def cenario(db, make_user, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "nf_agent_token", _LEGADO)
    dono = await make_user()
    db.add_all(
        [
            ChamadoCerebro(
                nome="Gerente de Chamados",
                token_hash=hashlib.sha256(_GERENTE.encode()).hexdigest(),
                ligada=False,
            ),
            ChamadoCerebro(
                nome="IA de Chamado",
                token_hash=hashlib.sha256(_IA.encode()).hexdigest(),
                ligada=True,
            ),
        ]
    )

    def loja(plataforma, conta, perfil, *, usuario="5511900000000", senha=_SENHA):
        s = StoreInfo(
            user_id=dono.id,
            platform=plataforma,
            account_name=conta,
            server=perfil,
            email=usuario,
            password_enc=encrypt(senha) if senha else None,
        )
        db.add(s)
        return s

    def chamado(pedido, plataforma, conta, *, resolvido=False):
        db.add(
            Chamado(
                pedido_bling=pedido,
                plataforma=plataforma,
                origem="devolucao",
                conta=conta,
                resolvido=resolvido,
            )
        )

    barbosa = loja("temu", "barbosa", "115")
    loja("temu", "eron", "126")  # sem chamado aberto
    loja("temu", "atv", "138", senha=None)  # sem senha gravada
    loja("temu", "jlas", "143")
    loja("Temu", "jlas b", "143")  # mesmo perfil em duas lojas: ambígua
    loja("shopee", "vita", "70", usuario="vitaloja")
    loja("tiktok", "poofy", "81", usuario="poofyloja")  # a parte antes do @: poofyloja@tuta.com
    loja("shopee", "sac", "71", usuario="sac@marca")  # e-mail sem o fim do domínio
    loja("tiktok", "inova", "82", usuario="loja@exemplo.com")
    loja("mercadolivre", "marquezini", "90", usuario="MARQUEZINI01")
    loja("amazon", "kia", "95")  # plataforma ainda fechada
    chamado("910001", "Temu", "Temu Barbosa")
    chamado("910002", "temu", "eron", resolvido=True)
    chamado("910003", "temu", "atv")
    chamado("910004", "temu", "jlas")
    chamado("910005", "shopee", "Shopee Vita")
    chamado("910006", "tiktok", "TikTok Poofy")
    chamado("910007", "TikTok", "inova")
    chamado("910008", "Mercado Livre", "ML Marquezini")
    chamado("910009", "amazon", "kia")
    chamado("910010", "shopee", "Shopee Sac")
    await db.commit()
    return {"barbosa": barbosa}


async def test_entrega_o_login_uma_vez_por_dia_e_registra(client, db, cenario):
    r = await client.post(_URL, json={"plataforma": "Temu", "perfil": "115"}, headers=_H)
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["usuario"] == "5511900000000"
    assert corpo["senha"] == _SENHA
    assert (corpo["plataforma"], corpo["perfil"], corpo["conta"]) == ("temu", "115", "barbosa")
    assert r.headers["cache-control"] == "no-store"

    usos = (await db.execute(select(ChamadoLoginUso))).scalars().all()
    assert len(usos) == 1
    uso = usos[0]
    assert str(uso.id) == corpo["uso_id"]
    assert uso.store_info_id == cenario["barbosa"].id
    assert (uso.cerebro_nome, uso.plataforma, uso.perfil, uso.conta) == (
        "Gerente de Chamados", "temu", "115", "barbosa",
    )
    assert uso.resultado is None
    # A senha não fica em lugar nenhum do registro.
    assert _SENHA not in repr({c.name: getattr(uso, c.name) for c in uso.__table__.columns})

    # O que a ferramenta contou depois fica no mesmo registro; só quem pediu grava.
    r = await client.post(
        f"{_URL}/resultado",
        json={"uso_id": corpo["uso_id"], "resultado": "pede_codigo"},
        headers={"X-Agent-Token": _IA},
    )
    assert r.status_code == 404, r.text
    feito = {"uso_id": corpo["uso_id"], "resultado": "pede_codigo"}
    r = await client.post(f"{_URL}/resultado", json=feito, headers=_H)
    assert r.status_code == 200, r.text
    await db.refresh(uso)
    assert uso.resultado == "pede_codigo"
    r = await client.post(
        f"{_URL}/resultado", json={"uso_id": corpo["uso_id"], "resultado": "inventado"}, headers=_H
    )
    assert r.status_code == 422

    # Segunda vez no mesmo dia: recusa, sem senha e sem registro novo.
    r = await client.post(_URL, json={"plataforma": "temu", "perfil": "115"}, headers=_H)
    assert r.status_code == 429, r.text
    assert r.json()["detail"]["code"] == "login_ja_tentado_hoje"
    assert _SENHA not in r.text
    assert len((await db.execute(select(ChamadoLoginUso))).scalars().all()) == 1


@pytest.mark.parametrize(
    ("corpo", "cabecalho", "status", "codigo"),
    [
        (_BARBOSA, {}, 401, "chamados_agent_unauthorized"),
        (_BARBOSA, {"X-Agent-Token": _LEGADO}, 403, "cerebro_sem_cadastro"),
        (_BARBOSA, {"X-Agent-Token": _IA}, 403, "login_so_do_gerente"),
        ({"plataforma": "amazon", "perfil": "95"}, _H, 403, "login_plataforma_fechada"),
        # "sac@marca": não dá para saber o e-mail inteiro; nem entrega nem gasta a tentativa
        ({"plataforma": "shopee", "perfil": "71"}, _H, 409, "loja_login_incompleto"),
        ({"plataforma": "temu", "perfil": "999"}, _H, 404, "loja_nao_encontrada"),
        ({"plataforma": "temu", "perfil": "143"}, _H, 409, "loja_ambigua"),
        ({"plataforma": "temu", "perfil": "138"}, _H, 404, "loja_sem_login"),
    ],
)
async def test_recusa_sem_entregar_senha(client, db, cenario, corpo, cabecalho, status, codigo):
    r = await client.post(_URL, json=corpo, headers=cabecalho)
    assert r.status_code == status, r.text
    assert r.json()["detail"]["code"] == codigo
    assert _SENHA not in r.text
    assert (await db.execute(select(ChamadoLoginUso))).scalars().all() == []


async def test_loja_sem_chamado_aberto_tambem_recebe(client, db, cenario):
    """Marco, 15/12/2026 ("Sim, tira e sobe"): a Shopee Oliveira não tinha chamado aberto e o
    gerente não pôde refazer o login que o gerente da loja pediu. A trava saiu; as outras ficam."""
    r = await client.post(_URL, json={"plataforma": "temu", "perfil": "126"}, headers=_H)
    assert r.status_code == 200, r.text
    assert (r.json()["conta"], r.json()["senha"]) == ("eron", _SENHA)
    usos = (await db.execute(select(ChamadoLoginUso))).scalars().all()
    assert [(u.conta, u.cerebro_nome) for u in usos] == [("eron", "Gerente de Chamados")]
    # continua valendo uma entrega por loja por dia
    r = await client.post(_URL, json={"plataforma": "temu", "perfil": "126"}, headers=_H)
    assert r.status_code == 429 and r.json()["detail"]["code"] == "login_ja_tentado_hoje"
    assert _SENHA not in r.text


async def test_perfil_tem_de_ser_numero(client, cenario):
    r = await client.post(_URL, json={"plataforma": "temu", "perfil": "115 or 1=1"}, headers=_H)
    assert r.status_code == 422


@pytest.mark.parametrize(
    ("corpo", "plataforma", "usuario"),
    [
        # Marco, 15/12: o cadastro guarda a parte antes do @; o login é o e-mail do Tuta
        (
            {"plataforma": "Shopee", "perfil": "70", "tela_pede": "qualquer"},
            "shopee",
            "vitaloja@tuta.com",
        ),
        ({**_VITA, "tela_pede": "email_ou_telefone"}, "shopee", "vitaloja@tuta.com"),
        ({**_POOFY, "tela_pede": "telefone"}, "tiktok", "poofyloja@tuta.com"),
        ({**_POOFY, "tela_pede": "email"}, "tiktok", "poofyloja@tuta.com"),
        # e-mail numa tela que abriu em telefone: a ferramenta troca o modo, então entrega
        (
            {"plataforma": "tiktok", "perfil": "82", "tela_pede": "telefone"},
            "tiktok",
            "loja@exemplo.com",
        ),
        # a loja lembrou a conta e só pede a senha (sem caixa de usuário)
        ({"plataforma": "tiktok", "perfil": "81"}, "tiktok", "poofyloja@tuta.com"),
        ({"plataforma": "Mercado Livre", "perfil": "90"}, "ml", "marquezini01@tuta.com"),
        (
            {"plataforma": "ml", "perfil": "90", "tela_pede": "email_ou_telefone"},
            "ml",
            "marquezini01@tuta.com",
        ),
    ],
)
async def test_plataformas_liberadas_em_15_12(client, db, cenario, corpo, plataforma, usuario):
    r = await client.post(_URL, json=corpo, headers=_H)
    assert r.status_code == 200, r.text
    assert (r.json()["plataforma"], r.json()["usuario"]) == (plataforma, usuario)
    usos = (await db.execute(select(ChamadoLoginUso))).scalars().all()
    assert [u.plataforma for u in usos] == [plataforma]
    # o resultado novo da ferramenta (parou sem digitar) cabe no registro
    feito = {"uso_id": r.json()["uso_id"], "resultado": "usuario_nao_cabe"}
    assert (await client.post(f"{_URL}/resultado", json=feito, headers=_H)).status_code == 200


async def test_tela_pede_so_aceita_os_valores_da_ferramenta(client, cenario):
    corpo = {"plataforma": "tiktok", "perfil": "82", "tela_pede": "senha"}
    assert (await client.post(_URL, json=corpo, headers=_H)).status_code == 422
