"""Pedidos › Envios Melhor Envio (13/12/2026): a etiqueta do envio próprio pela API do Melhor Envio
(`routers/melhor_envio_envios.py`, `services/melhor_envio_fluxo.py`, migração 0645).

NADA sai daqui: o Melhor Envio é um MockTransport do httpx (`fx.TRANSPORTE_DE_TESTE`) que anota cada
chamada e responde como a documentação oficial (docs.melhorenvio.com.br) mostra. O ambiente é o
sandbox com um token de mentira; o frete projetado é o lançado no pedido (35,00 em `pedidos`).
"""

from __future__ import annotations

import importlib.util
import json
import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import fitz
import httpx
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs

from app.config import get_settings
from app.models import (
    Base,
    BlingNota,
    BlingNotaEmitida,
    BlingOrder,
    Logistica,
    MelhorEnvioEnvio,
    MelhorEnvioRemetente,
    NfEtiquetaArquivo,
    NfFaturamento,
    SituacaoBling,
    StoreInfo,
    UserRole,
)
from app.routers import melhor_envio_envios as rota
from app.services import (
    acesso_grupos,
    chamados_melhor_envio,
    conciliacao_melhor_envio,
    erp_acesso,
    nf_emissao_gerar,
    pedidos_consulta,
)
from app.services import melhor_envio as me
from app.services import melhor_envio_amazon as amz
from app.services import melhor_envio_fluxo as fx

ROTA = "/api/pedidos-venda/melhor-envio"
NUM = "312500"  # Amazon kia, envio próprio
NUM_DBA = "312501"  # Amazon kia, DBA (Agência): não entra
MK = "701-0952121-6741844"
MK_DBA = "702-1752389-4434656"
CHAVE = "35261267568697000172550010000026171000026170"
ME_ID = "9a7c4c1e-1111-4222-8333-444455556666"
SANDBOX = "https://sandbox.melhorenvio.com.br"
# Onde o "imprimir em arquivo" deixa o PDF (na produção, um link do S3 do Melhor Envio).
ARQUIVO = "https://arquivos-de-mentira.s3.amazonaws.com"


def _pdf(texto: str, largura: float = 283, altura: float = 425) -> bytes:
    doc = fitz.open()
    doc.new_page(width=largura, height=altura).insert_text((20, 40), texto)
    return doc.tobytes()


ETIQUETA_PDF = _pdf("ETIQUETA DE MENTIRA SEDEX")
DANFE_PDF = _pdf("DANFE DE MENTIRA SIMPLIFICADA", 612, 792)
_MIGRATION = Path(__file__).resolve().parents[1] / "alembic/versions/0645_melhor_envio_envios.py"

# Como no Bling: um CPF (de mentira), sem CNPJ nem inscrição estadual.
REMETENTE = {
    "name": "Coworking de Teste",
    "document": "11144477735",
    "phone": "11999990000",
    "email": "envios@teste.com",
    "postal_code": "01310100",
    "address": "Av Paulista",
    "number": "1000",
    "complement": "",
    "district": "Bela Vista",
    "city": "São Paulo",
    "state_abbr": "SP",
}


# ─── O Melhor Envio de mentira ───────────────────────────────────────────────────────────────────
class MelhorEnvioFalso:
    """Anota cada chamada e responde como a doc; `respostas[caminho] = (status, corpo)` troca."""

    def __init__(self) -> None:
        self.chamadas: list[tuple[str, str, dict, dict]] = []
        self.respostas: dict[str, tuple[int, object]] = {}
        # As páginas da lista de envios da conta (GET /api/v2/me/orders?page=N).
        self.paginas: list[list[dict]] = []

    def caminhos(self) -> list[str]:
        return [c[1] for c in self.chamadas]

    def corpo(self, caminho: str) -> dict:
        return next(c[2] for c in self.chamadas if c[1] == caminho)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        caminho = request.url.path
        corpo = json.loads(request.content) if request.content else {}
        self.chamadas.append((request.method, caminho, corpo, dict(request.headers)))
        assert str(request.url).startswith((SANDBOX, ARQUIVO)), "só o sandbox nos testes"
        if caminho in self.respostas:
            status, dados = self.respostas[caminho]
            if isinstance(dados, Exception):  # o Melhor Envio que não responde
                raise dados
            if isinstance(dados, bytes):
                return httpx.Response(status, content=dados)
            return httpx.Response(status, json=dados)
        if str(request.url).startswith(ARQUIVO):
            return httpx.Response(200, content=ETIQUETA_PDF)
        if caminho == f"/api/v2/me/imprimir/pdf/{ME_ID}":
            # A doc: a resposta é o link do arquivo, como texto JSON.
            return httpx.Response(200, json=f"{ARQUIVO}/etiqueta.pdf")
        if caminho == "/api/v2/me/orders":
            n = int(request.url.params["page"])
            dados = self.paginas[n - 1] if n <= len(self.paginas) else []
            return httpx.Response(200, json={"current_page": n, "data": dados})
        if caminho == "/api/v2/me/shipment/calculate":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 2,
                        "name": "SEDEX",
                        "price": "29.90",
                        "custom_price": "28.90",
                        "delivery_time": 2,
                        "custom_delivery_time": 3,
                        "company": {"id": 1, "name": "Correios"},
                    }
                ],
            )
        if caminho == "/api/v2/me/cart":
            return httpx.Response(
                201,
                json={
                    "id": ME_ID,
                    "protocol": "ORD-202612000001",
                    "price": 28.9,
                    "status": "pending",
                },
            )
        if caminho == "/api/v2/me/shipment/checkout":
            return httpx.Response(
                200,
                json={
                    "purchase": {
                        "id": "pur-1",
                        "protocol": "PUR-1",
                        "status": "paid",
                        "orders": [{"id": ME_ID, "status": "released"}],
                    }
                },
            )
        if caminho == "/api/v2/me/shipment/generate":
            return httpx.Response(
                200, json={ME_ID: {"status": True, "message": "Envio gerado com sucesso"}}
            )
        if caminho == "/api/v2/me/shipment/print":
            return httpx.Response(200, json={"url": f"{SANDBOX}/imprimir/abc123"})
        if caminho == "/api/v2/me/shipment/tracking":
            return httpx.Response(
                200, json={ME_ID: {"id": ME_ID, "status": "posted", "tracking": "AD123456789BR"}}
            )
        if caminho == "/api/v2/me/shipment/cancel":
            return httpx.Response(200, json={ME_ID: {"canceled": True}})
        if caminho == f"/api/v2/me/cart/{ME_ID}" and request.method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(404, json={"message": "rota de mentira não conhecida"})


@pytest.fixture(autouse=True)
def sandbox(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "melhor_envio_sandbox", True)
    monkeypatch.setattr(s, "melhor_envio_token", "tok-sandbox-de-mentira")


@pytest.fixture
def me_falso(monkeypatch) -> MelhorEnvioFalso:
    falso = MelhorEnvioFalso()
    monkeypatch.setattr(fx, "TRANSPORTE_DE_TESTE", httpx.MockTransport(falso))
    return falso


async def _frete_lancado(db: AsyncSession, valor: str | None) -> None:
    """O frete lançado no pedido (35,00 na fixture `pedidos`) é o frete projetado do envio."""
    pedido = (await db.execute(select(BlingOrder).where(BlingOrder.numero == NUM))).scalar_one()
    pedido.custofrete = None if valor is None else Decimal(valor)
    await db.commit()


@pytest.fixture
async def harry(make_user, auth_as, monkeypatch):
    """Administrador que abre o Pedidos inteiro."""
    u = await make_user(role=UserRole.ADMIN, email="harry-me@davinci-test.com")
    u.name = "harry potter"
    monkeypatch.setattr(erp_acesso, "usuarios_liberados", lambda: frozenset({u.email}))
    auth_as(u)
    return u


def _perms(**caixas) -> dict:
    """O Pedidos de consulta (todas as tags) + as caixinhas pedidas, como os grupos gravam."""
    p = {
        "erp_pedidos": {"view": True, "edit": False, "delete": False},
        "controle_estoque_pedidos_todas_tags": True,
    }
    for recurso, acoes in caixas.items():
        p[recurso] = {a: a in acoes for a in ("view", "edit", "delete")}
    return p


@pytest.fixture
def pessoa(make_user, auth_as):
    async def _f(**caixas):
        u = await make_user(role=UserRole.USER, permissions=_perms(**caixas))
        # M-950: o nome não se repete, e há teste com duas destas pessoas.
        u.name = f"operador {u.email}"
        auth_as(u)
        return u

    return _f


@pytest.fixture
async def pedidos(db: AsyncSession, harry):
    agora = datetime.now(UTC)
    if await db.get(SituacaoBling, 6) is None:
        db.add(SituacaoBling(id=6, nome="Em aberto"))
    db.add(
        StoreInfo(user_id=harry.id, platform="amazon", account_name="kia", bling_store_id="9301")
    )
    comum = dict(  # noqa: C408 (os campos do BlingOrder, como palavras)
        loja="9301",
        situacao="6",
        data=agora - timedelta(days=1),
        nome_destinatario="JONATHAN BURGOS BARRETO",
        documento_destinatario="12345678909",
        cep_destino="20040-020",
        endereco_destino="Rua da Assembleia",
        numero_destino="10",
        complemento_destino="sala 2",
        bairro_destino="Centro",
        cidade_destino="Rio de Janeiro",
        uf_destino="rj",
        total=1741.49,
        custofrete=35.0,
    )
    db.add_all(
        [
            BlingOrder(
                bling_id=1,
                numero=NUM,
                numeroloja=MK,
                item_index=0,
                item_codigo="dg1021.pi",
                item_descricao="Celular X 256GB",
                item_quantidade=1,
                itemvalor=1741.49,
                **comum,
            ),
            BlingOrder(
                bling_id=2,
                numero=NUM_DBA,
                numeroloja=MK_DBA,
                item_index=0,
                item_codigo="dg1021.pi",
                item_descricao="Celular X 256GB",
                item_quantidade=1,
                itemvalor=1741.49,
                **comum,
            ),
            Logistica(
                pedido_bling=NUM,
                pedido_marketplace=MK,
                plataforma="Amazon",
                conta="kia",
                amazon_canal="proprio",
                servico_envio="Std Dom 9",
            ),
            Logistica(
                pedido_bling=NUM_DBA,
                pedido_marketplace=MK_DBA,
                plataforma="Amazon",
                conta="kia",
                amazon_canal="dba",
            ),
        ]
    )
    conta = BlingNota(
        nome=f"emissao-me-{uuid4().hex[:8]}",
        client_id="c",
        basic_auth_b64="b",
        cnpj="67.568.697/0001-72",
        emitente="COMERCIAL TESTE",
    )
    db.add(conta)
    await db.flush()
    db.add(
        BlingNotaEmitida(
            conta_id=conta.id,
            bling_id=555,
            numero="2617",
            situacao=6,
            complemento=MK,
            chave_acesso=CHAVE,
            cpf_dest="12345678909",
            data_emissao=datetime.now().replace(microsecond=0),
        )
    )
    db.add(MelhorEnvioRemetente(chave="padrao", dados=dict(REMETENTE), atualizado_por="teste"))
    await db.commit()
    conta_id = conta.id
    yield
    # As contas de emissão não estão na limpeza do conftest (as notas saem junto, CASCADE).
    await db.rollback()
    await db.execute(text("DELETE FROM bling_notas WHERE id = :i"), {"i": conta_id})
    await db.commit()


async def _envio(db: AsyncSession) -> MelhorEnvioEnvio:
    """O envio como está no banco (a sessão é a mesma da rota: sem expirar o resto)."""
    return (
        await db.execute(
            select(MelhorEnvioEnvio)
            .where(MelhorEnvioEnvio.pedido_bling == NUM)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


async def _salvar(client, **mudar):
    d = (await client.get(f"{ROTA}/{NUM}")).json()["sugestao"]
    corpo = {
        k: d[k]
        for k in (
            "servico_id",
            "altura",
            "largura",
            "comprimento",
            "peso",
            "valor_declarado",
            "destinatario",
            "remetente",
            "produtos",
            "nf_chave",
        )
    }
    corpo.update(mudar)
    return await client.put(f"{ROTA}/{NUM}", json=corpo)


async def _ate(client, etapa: str):
    """Leva o envio do pedido até a etapa pedida (pelas rotas, como a tela)."""
    r = await _salvar(client)
    assert r.status_code == 200, r.text
    passos = ["cotar", "autorizar", "carrinho", "comprar"]
    for passo in passos[: passos.index(etapa) + 1] if etapa in passos else []:
        corpo = {"valor": "28.90"} if passo == "comprar" else {}
        r = await client.post(f"{ROTA}/{NUM}/{passo}", json=corpo)
        assert r.status_code == 200, r.text
    return r


# ─── A lista e o formulário ──────────────────────────────────────────────────────────────────────
async def test_lista_so_tem_o_envio_proprio(client, pedidos, me_falso):
    r = await client.get(ROTA)
    assert r.status_code == 200, r.text
    d = r.json()
    assert [p["numero"] for p in d["pedidos"]] == [NUM]
    p = d["pedidos"][0]
    assert p["pedido_marketplace"] == MK and p["conta"] == "kia" and p["situacao"] == "Em aberto"
    assert p["envio"] is None and p["rastreio_logistica"] is None
    assert d["ambiente"] == "sandbox" and d["token"] is True
    assert [e["chave"] for e in d["etapas"]][:4] == [
        "rascunho",
        "cotado",
        "autorizado",
        "no_carrinho",
    ]
    assert d["pode"] == {
        "ver": True,
        "editar": True,
        "excluir": True,
        "comprar": True,
        "autorizar_acima": True,
    }
    assert me_falso.chamadas == []  # a lista não chama o Melhor Envio


async def test_a_fazer_esconde_quem_ja_tem_rastreio(client, db, pedidos):
    caso = (await db.execute(select(Logistica).where(Logistica.pedido_bling == NUM))).scalar_one()
    caso.rastreio = "AD000000001BR"
    await db.commit()
    assert (await client.get(ROTA)).json()["pedidos"] == []
    todos = (await client.get(ROTA, params={"filtro": "todos"})).json()["pedidos"]
    assert [(p["numero"], p["rastreio_logistica"]) for p in todos] == [(NUM, "AD000000001BR")]


async def test_formulario_nasce_com_o_padrao_de_sempre(client, pedidos):
    r = await client.get(f"{ROTA}/{NUM}")
    assert r.status_code == 200, r.text
    d = r.json()
    s = d["sugestao"]
    assert (s["servico_id"], s["servico_nome"]) == (2, "SEDEX - Correios")
    assert (s["altura"], s["largura"], s["comprimento"]) == (15, 15, 15)
    assert (s["peso"], s["valor_declarado"]) == ("0.500", "1000.00")
    assert s["destinatario"]["name"] == "JONATHAN BURGOS BARRETO"
    assert s["destinatario"]["postal_code"] == "20040020"
    assert s["destinatario"]["state_abbr"] == "RJ"
    assert s["destinatario"]["document"] == "12345678909"
    assert s["remetente"]["document"] == "11144477735"
    assert s["nf_chave"] == CHAVE and s["nf_numero"] == "2617"
    assert s["nf_pelo_documento"] is False
    assert s["frete_projetado"] == "35.00"
    assert s["produtos"] == [{"name": "Celular X 256GB", "quantity": 1, "unitary_value": "1741.49"}]
    assert s["avisos"] == []
    assert d["pedido"]["envio_modo"] == "proprio" and d["pedido"]["envio_nome"] == "Envio próprio"
    assert d["envio"] is None and d["acoes"] == ["salvar", "cotar"]


async def test_a_nota_e_so_informacao_e_nao_vira_aviso(client, db, pedidos):
    """O remetente é um só e a nota é de qualquer uma das empresas: isso é o normal, não avisa. Sem
    nota nenhuma, também não."""
    row = await db.get(MelhorEnvioRemetente, "padrao")
    row.dados = {**REMETENTE, "document": "", "company_document": "11222333000181"}
    await db.commit()
    s = (await client.get(f"{ROTA}/{NUM}")).json()["sugestao"]
    assert s["avisos"] == [] and s["nf_numero"] == "2617"
    await db.execute(text("DELETE FROM bling_notas_emitidas"))
    await db.commit()
    s = (await client.get(f"{ROTA}/{NUM}")).json()["sugestao"]
    assert (s["nf_chave"], s["nf_numero"], s["avisos"]) == ("", None, [])


async def test_o_remetente_e_um_so_para_todas_as_contas(client, db, pedidos):
    conta = (
        await db.execute(select(StoreInfo.id).where(StoreInfo.bling_store_id == "9301"))
    ).scalar_one()
    db.add(MelhorEnvioRemetente(chave=str(conta), dados={**REMETENTE, "name": "Da conta"}))
    await db.commit()
    s = (await client.get(f"{ROTA}/{NUM}")).json()["sugestao"]
    assert s["remetente"]["name"] == REMETENTE["name"]


# ─── A chave da NF lida da DANFE guardada (14/12/2026) ───────────────────────────────────────────
CHAVE_DANFE = "35261267568697000172550010000014441000014443"


def _com_dv(chave43: str) -> str:
    soma = sum(int(d) * (2 + i % 8) for i, d in enumerate(reversed(chave43)))
    return chave43 + str(0 if soma % 11 < 2 else 11 - soma % 11)


def _em_grupos(chave: str) -> str:
    return " ".join(chave[i : i + 4] for i in range(0, 44, 4))


def test_chave_no_texto():
    chave = _com_dv(CHAVE_DANFE[:43])
    grupos = _em_grupos(chave)
    assert fx.chave_no_texto(f"CHAVE DE ACESSO\n{grupos}\nProtocolo 135260001234567") == chave
    assert fx.chave_no_texto(f"x {chave} y") == chave
    # O nº da nota (4 dígitos) na linha de cima, ou um grupo depois, não esconde a chave.
    assert fx.chave_no_texto(f"NF-e\n1444\n{grupos}\n2026") == chave
    assert fx.chave_no_texto(f"0001 1444\n{grupos}") == chave
    # Dígito errado, outro modelo (65), mês ou estado que não existe, número maior: não é chave.
    errada = chave[:43] + str((int(chave[43]) + 1) % 10)
    assert fx.chave_no_texto(_em_grupos(errada)) is None
    for trocada in (
        chave[:20] + "65" + chave[22:43],
        chave[:4] + "13" + chave[6:43],
        "99" + chave[2:43],
    ):
        assert fx.chave_no_texto(_em_grupos(_com_dv(trocada))) is None
    assert fx.chave_no_texto("9" + chave) is None and fx.chave_no_texto(chave + "9") is None
    assert fx.chave_no_texto("") is None and fx.chave_no_texto("Sem chave 1234") is None


async def test_a_nota_vem_da_danfe_guardada(client, db, pedidos):
    """A cópia das notas do Bling não tem a nota: a chave sai da DANFE do próprio pedido, antes da
    busca pelo CPF (que pode ser a nota de outra compra do mesmo cliente)."""
    chave = _com_dv(CHAVE_DANFE[:43])
    await db.execute(text("UPDATE bling_notas_emitidas SET complemento = 'outro pedido'"))
    s = None
    db.add(
        NfEtiquetaArquivo(
            pedido_bling=NUM,
            filename=f"nf_{NUM}.pdf",
            content_type="application/pdf",
            size_bytes=0,
            blob=b"",
            nf_pdf=_pdf(f"DANFE SIMPLIFICADA\nNF-e\n1444\n{_em_grupos(chave)}", 612, 792),
            nf_size_bytes=10,
        )
    )
    await db.commit()
    s = (await client.get(f"{ROTA}/{NUM}")).json()["sugestao"]
    assert (s["nf_chave"], s["nf_numero"]) == (chave, "1444")
    assert s["nf_emitente"] == "CNPJ 67.568.697/0001-72, lida da DANFE"
    assert s["avisos"] == []
    # PDF que não abre ou sem chave: cai na busca pelo CPF, como antes.
    for pdf in (b"nao e pdf", DANFE_PDF):
        await db.execute(text("UPDATE nf_etiqueta_arquivo SET nf_pdf = :p"), {"p": pdf})
        await db.commit()
        s = (await client.get(f"{ROTA}/{NUM}")).json()["sugestao"]
        assert s["nf_chave"] == CHAVE
        assert s["nf_pelo_documento"] is True and s["avisos"] == []


def test_a_conciliacao_acha_o_pedido_pelas_tags_do_carrinho():
    """O frete pago entra na Conciliação (e os Chamados do ME acham o pedido) pelas tags: as que o
    DaVinci manda têm que casar como as do Bling."""

    def envio(**kw):
        base = {"servico_id": 2, "altura": 15, "largura": 15, "comprimento": 15, "produtos": []}
        base |= {"peso": Decimal("0.5"), "valor_declarado": Decimal(1000), "nf_chave": CHAVE}
        return SimpleNamespace(**base, remetente={}, destinatario={}, pedido_bling=NUM, **kw)

    def no_me(corpo):
        return {
            "id": ME_ID,
            "status": "released",
            "paid_at": "2026-12-14 09:00:00",
            "price": 28.9,
            "tags": corpo["options"]["tags"],
        }

    visto = no_me(fx.corpo_carrinho(envio(pedido_marketplace=MK)))
    frete = conciliacao_melhor_envio.envio_para_frete(visto)
    assert (frete["pedido_bling"], frete["pedido_marketplace"]) == (NUM, MK)
    assert frete["frete_pago"] == Decimal("28.9")
    assert chamados_melhor_envio._tag(visto, "mi:reference_code") == NUM
    sem_mk = conciliacao_melhor_envio.envio_para_frete(
        no_me(fx.corpo_carrinho(envio(pedido_marketplace=None)))
    )
    assert (sem_mk["pedido_bling"], sem_mk["pedido_marketplace"]) == (NUM, None)


# ─── O caminho inteiro (sandbox de mentira) ──────────────────────────────────────────────────────
async def test_caminho_inteiro_ate_o_rastreio_no_pedido(client, db, pedidos, me_falso):
    r = await _salvar(client)
    assert r.status_code == 200, r.text
    assert r.json()["envio"]["status"] == "rascunho"
    assert r.json()["envio"]["acoes"] == ["salvar", "cotar", "cancelar"]

    r = await client.post(f"{ROTA}/{NUM}/cotar")
    assert r.status_code == 200, r.text
    e = r.json()["envio"]
    assert (e["status"], e["frete_cotado"], e["prazo_dias"], e["frete_projetado"]) == (
        "cotado",
        "28.90",
        3,
        "35.00",
    )
    cot = me_falso.corpo("/api/v2/me/shipment/calculate")
    assert cot["services"] == "2"
    assert cot["from"] == {"postal_code": "01310100"} and cot["to"] == {"postal_code": "20040020"}
    assert cot["products"] == [
        {
            "id": "caixa",
            "width": 15,
            "height": 15,
            "length": 15,
            "weight": 0.5,
            "insurance_value": 1000.0,
            "quantity": 1,
        }
    ]

    r = await client.post(f"{ROTA}/{NUM}/autorizar", json={})
    assert r.status_code == 200, r.text
    e = r.json()["envio"]
    assert (e["status"], e["autorizacao_motivo"], e["autorizado_por"]) == (
        "autorizado",
        "dentro_do_projetado",
        "harry potter",
    )

    r = await client.post(f"{ROTA}/{NUM}/carrinho")
    assert r.status_code == 200, r.text
    e = r.json()["envio"]
    assert (e["status"], e["me_id"], e["me_protocolo"], e["me_preco"]) == (
        "no_carrinho",
        ME_ID,
        "ORD-202612000001",
        "28.90",
    )
    assert e["valor_a_pagar"] == "28.90" and e["acoes"] == ["comprar", "cancelar"]
    cart = me_falso.corpo("/api/v2/me/cart")
    assert cart["service"] == 2
    assert cart["volumes"] == [{"height": 15, "width": 15, "length": 15, "weight": 0.5}]
    # Como o Bling manda (3 envios da kia, 14/12/2026): não comercial, sem a nota, seguro de 1.000,
    # sem aviso de recebimento, mão própria nem reversa. O dicionário inteiro: nada a mais.
    assert cart["options"] == {
        "insurance_value": 1000.0,
        "receipt": False,
        "own_hand": False,
        "reverse": False,
        "non_commercial": True,
        "platform": "DaVinci",
        "tags": [
            {"tag": NUM, "url": "mi:reference_code"},
            {"tag": MK, "url": "mi:marketplace_code"},
        ],
    }
    assert CHAVE not in json.dumps(cart)
    assert cart["from"] == {
        "name": "Coworking de Teste",
        "phone": "11999990000",
        "email": "envios@teste.com",
        "document": "11144477735",
        "address": "Av Paulista",
        "number": "1000",
        "district": "Bela Vista",
        "city": "São Paulo",
        "state_abbr": "SP",
        "country_id": "BR",
        "postal_code": "01310100",
    }
    assert cart["to"]["document"] == "12345678909" and cart["to"]["state_abbr"] == "RJ"
    assert cart["to"]["country_id"] == "BR"
    assert cart["products"] == [
        {"name": "Celular X 256GB", "quantity": "1", "unitary_value": "1741.49"}
    ]

    r = await client.post(f"{ROTA}/{NUM}/comprar", json={"valor": "28.90"})
    assert r.status_code == 200, r.text
    e = r.json()["envio"]
    # A compra já gera a etiqueta logo em seguida.
    assert (e["status"], e["comprado_por"]) == ("etiqueta_gerada", "harry potter")
    assert me_falso.corpo("/api/v2/me/shipment/checkout") == {"orders": [ME_ID]}
    assert me_falso.corpo("/api/v2/me/shipment/generate") == {"orders": [ME_ID]}

    r = await client.post(f"{ROTA}/{NUM}/imprimir")
    assert r.status_code == 200, r.text
    d = r.json()
    e = d["envio"]
    assert e["etiqueta_url"] == f"{SANDBOX}/imprimir/abc123"
    assert me_falso.corpo("/api/v2/me/shipment/print") == {"mode": "public", "orders": [ME_ID]}
    # Na mesma hora: o PDF guardado no DaVinci (para sair com a DANFE) e o rastreio.
    assert d["etiqueta_davinci"] == {"guardada": True, "danfe": False, "impressa_em": None}
    assert e["etiqueta_guardada_em"]
    arquivo = (
        await db.execute(select(NfEtiquetaArquivo).where(NfEtiquetaArquivo.pedido_bling == NUM))
    ).scalar_one()
    assert arquivo.blob == ETIQUETA_PDF and arquivo.nf_pdf is None
    assert (e["status"], e["rastreio"]) == ("postado", "AD123456789BR")
    caso = (await db.execute(select(Logistica).where(Logistica.pedido_bling == NUM))).scalar_one()
    await db.refresh(caso)
    assert caso.rastreio == "AD123456789BR"
    # Sandbox: a Amazon nunca é avisada (o rastreio é de mentira); fica escrito, sem o botão.
    assert d["amazon"] == {
        "avisado_em": None,
        "aviso": "Envio de teste (sandbox): a Amazon não é avisada.",
        "pode_avisar": False,
    }

    etapas = [h["etapa"] for h in e["historico"]]
    assert etapas == [
        "criado",
        "cotado",
        "autorizado",
        "no carrinho",
        "comprado",
        "etiqueta gerada",
        "impressa",
        "etiqueta guardada",
        "rastreio",
        "rastreio no pedido",
        "Amazon não avisada",
    ]
    # Toda chamada foi ao sandbox, com o token do .env e o User-Agent com contato; o arquivo do
    # PDF (outro servidor) foi baixado SEM o token.
    for _m, caminho, _corpo, headers in me_falso.chamadas:
        assert "contato" in headers["user-agent"]
        if caminho == "/etiqueta.pdf":
            assert "authorization" not in headers
        else:
            assert headers["authorization"] == "Bearer tok-sandbox-de-mentira"
    assert "/etiqueta.pdf" in me_falso.caminhos()
    assert me_falso.caminhos().count("/api/v2/me/shipment/checkout") == 1


async def test_rastreio_nao_troca_o_que_a_logistica_ja_tem(client, db, pedidos, me_falso):
    await _ate(client, "comprar")
    caso = (await db.execute(select(Logistica).where(Logistica.pedido_bling == NUM))).scalar_one()
    caso.rastreio = "AE999999999BR"
    await db.commit()
    e = (await client.post(f"{ROTA}/{NUM}/rastreio")).json()["envio"]
    assert e["rastreio"] == "AD123456789BR"
    no_pedido = next(h for h in e["historico"] if h["etapa"] == "rastreio no pedido")
    assert "não trocado" in no_pedido["detalhe"]
    await db.refresh(caso)
    assert caso.rastreio == "AE999999999BR"


async def test_rastreio_que_ainda_nao_saiu(client, pedidos, me_falso):
    await _ate(client, "comprar")
    me_falso.respostas["/api/v2/me/shipment/tracking"] = (
        200,
        {ME_ID: {"id": ME_ID, "tracking": None}},
    )
    e = (await client.post(f"{ROTA}/{NUM}/rastreio")).json()["envio"]
    assert e["status"] == "etiqueta_gerada" and e["rastreio"] is None
    assert e["erro"] == "O Melhor Envio ainda não tem o rastreio dos Correios deste envio."


async def test_codigo_do_proprio_melhor_envio_nao_e_rastreio(client, db, pedidos, me_falso):
    """O "ME…BR" do Melhor Envio não é dos Correios: nem a Logística nem a Amazon o recebem."""
    await _ate(client, "comprar")
    me_falso.respostas["/api/v2/me/shipment/tracking"] = (
        200,
        {
            ME_ID: {
                "id": ME_ID,
                "tracking": "ME23002OWZ7BR",
                "melhorenvio_tracking": "ME23002OWZ7BR",
            }
        },
    )
    e = (await client.post(f"{ROTA}/{NUM}/rastreio")).json()["envio"]
    assert e["rastreio"] is None and e["status"] == "etiqueta_gerada"
    caso = (await db.execute(select(Logistica).where(Logistica.pedido_bling == NUM))).scalar_one()
    await db.refresh(caso)
    assert caso.rastreio is None


# ─── A etiqueta guardada no DaVinci, com a DANFE simplificada (14/12/2026) ───────────────────────
def _danfe_ja_subiu(db: AsyncSession) -> None:
    """Como o `/agent/nf` deixa a linha quando a DANFE chega antes da etiqueta: blob vazio."""
    db.add(
        NfEtiquetaArquivo(
            pedido_bling=NUM,
            filename=f"nf_{NUM}.pdf",
            content_type="application/pdf",
            size_bytes=0,
            blob=b"",
            nf_pdf=DANFE_PDF,
            nf_size_bytes=len(DANFE_PDF),
        )
    )


async def test_imprimir_guarda_a_etiqueta_e_sai_com_a_danfe(client, db, pedidos, me_falso):
    _danfe_ja_subiu(db)
    await db.commit()
    await _ate(client, "comprar")
    d = (await client.post(f"{ROTA}/{NUM}/imprimir")).json()
    assert d["etiqueta_davinci"] == {"guardada": True, "danfe": True, "impressa_em": None}
    guardada = next(h for h in d["envio"]["historico"] if h["etapa"] == "etiqueta guardada")
    assert guardada["detalhe"] == "com a DANFE simplificada"

    r = await client.get(f"{ROTA}/{NUM}/etiqueta")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["cache-control"].startswith("no-store")
    doc = fitz.open(stream=r.content, filetype="pdf")
    textos = [pagina.get_text() for pagina in doc]
    assert len(textos) == 2
    assert "ETIQUETA DE MENTIRA" in textos[0] and "DANFE DE MENTIRA" in textos[1]

    arquivo = (
        await db.execute(
            select(NfEtiquetaArquivo)
            .where(NfEtiquetaArquivo.pedido_bling == NUM)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    # A DANFE ficou; a etiqueta entrou como veio do Melhor Envio. Abrir pelo painel não carimba a
    # impressão: quem imprime é o pessoal (o filtro "não impressa" do Controle de Estoque).
    assert arquivo.nf_pdf == DANFE_PDF and arquivo.blob == ETIQUETA_PDF
    assert arquivo.impressa_em is None
    assert arquivo.filename == f"etiqueta_{MK}.pdf"  # M-1072: o nº do pedido na plataforma
    d = (await client.get(f"{ROTA}/{NUM}")).json()
    assert d["etiqueta_davinci"]["impressa_em"] is None


# ─── Imprimir → Em digitação, para o pessoal imprimir (Eduardo, 14/12/2026) ─────────────────────
class BlingFalso:
    def __init__(self) -> None:
        self.trocas: list[tuple[int, int]] = []
        self.falha: Exception | None = None

    async def update_order_situacao(self, bling_id: int, situacao: int) -> None:
        self.trocas.append((bling_id, situacao))
        if self.falha:
            raise self.falha


@pytest.fixture
async def bling(db: AsyncSession, monkeypatch) -> BlingFalso:
    falso = BlingFalso()

    async def _cliente(_session):
        return falso

    monkeypatch.setattr(nf_emissao_gerar, "_bling_client_opt", _cliente)
    if await db.get(SituacaoBling, 21) is None:
        db.add(SituacaoBling(id=21, nome="Em digitação"))
        await db.commit()
    return falso


async def _situacao(db: AsyncSession) -> str:
    return (
        await db.execute(select(BlingOrder.situacao).where(BlingOrder.numero == NUM))
    ).scalar_one()


async def test_imprimir_passa_o_pedido_para_em_digitacao(
    client, db, pedidos, me_falso, amazon, bling
):
    _danfe_ja_subiu(db)
    await db.commit()
    await _ate(client, "comprar")
    await _producao(db)
    assert bling.trocas == []  # comprar não muda a situação
    d = (await client.post(f"{ROTA}/{NUM}/imprimir")).json()
    assert d["pessoal"] == {"mudou": True, "aviso": None}
    assert bling.trocas == [(1, 21)] and await _situacao(db) == "21"
    assert d["pedido"]["situacao"] == "Em digitação"
    assert "em digitação" in [h["etapa"] for h in d["envio"]["historico"]]
    fat = (
        await db.execute(select(NfFaturamento).where(NfFaturamento.pedido_bling == NUM))
    ).scalar_one()
    assert fat.status_etiqueta == "ok"
    # O pessoal vê a etiqueta pronta e ainda não impressa, mesmo depois de abrir pelo painel.
    assert (await client.get(f"{ROTA}/{NUM}/etiqueta")).status_code == 200
    x = (await client.post("/api/pedidos-venda/expedicao", json={"numeros": [NUM]})).json()
    x = x["pedidos"][NUM]
    assert x["etiqueta_em"] and x["impressa_em"] is None and x["nao_imprime"] is None
    # Imprimir de novo não mexe outra vez.
    d = (await client.post(f"{ROTA}/{NUM}/imprimir")).json()
    assert d["pessoal"] == {"mudou": False, "aviso": None} and len(bling.trocas) == 1


async def test_sem_a_danfe_o_pedido_espera_em_aberto(client, db, pedidos, me_falso, amazon, bling):
    await _ate(client, "comprar")
    await _producao(db)
    d = (await client.post(f"{ROTA}/{NUM}/imprimir")).json()
    assert d["etiqueta_davinci"]["guardada"] is True and d["pessoal"]["mudou"] is False
    assert "DANFE simplificada ainda não chegou" in d["pessoal"]["aviso"]
    assert bling.trocas == [] and await _situacao(db) == "6"
    # A DANFE chegou: Imprimir de novo leva.
    arquivo = (
        await db.execute(select(NfEtiquetaArquivo).where(NfEtiquetaArquivo.pedido_bling == NUM))
    ).scalar_one()
    arquivo.nf_pdf, arquivo.nf_size_bytes = DANFE_PDF, len(DANFE_PDF)
    await db.commit()
    d = (await client.post(f"{ROTA}/{NUM}/imprimir")).json()
    assert d["pessoal"] == {"mudou": True, "aviso": None} and await _situacao(db) == "21"


async def test_pedido_fora_de_em_aberto_nao_muda(client, db, pedidos, me_falso, amazon, bling):
    _danfe_ja_subiu(db)
    await db.commit()
    await _ate(client, "comprar")
    await _producao(db)
    pedido = (await db.execute(select(BlingOrder).where(BlingOrder.numero == NUM))).scalar_one()
    pedido.situacao = "9"
    if await db.get(SituacaoBling, 9) is None:
        db.add(SituacaoBling(id=9, nome="Atendido"))
    await db.commit()
    d = (await client.post(f"{ROTA}/{NUM}/imprimir")).json()
    assert d["pessoal"]["mudou"] is False and "“Atendido”" in d["pessoal"]["aviso"]
    assert bling.trocas == [] and await _situacao(db) == "9"


async def test_o_bling_recusa_e_a_etiqueta_fica_guardada(
    client, db, pedidos, me_falso, amazon, bling
):
    _danfe_ja_subiu(db)
    await db.commit()
    await _ate(client, "comprar")
    await _producao(db)
    bling.falha = httpx.ReadTimeout("sem resposta")
    r = await client.post(f"{ROTA}/{NUM}/imprimir")
    d = r.json()
    assert r.status_code == 200 and d["etiqueta_davinci"]["guardada"] is True
    assert d["pessoal"]["mudou"] is False and "não aceitou" in d["pessoal"]["aviso"]
    assert await _situacao(db) == "6"
    bling.falha = None
    d = (await client.post(f"{ROTA}/{NUM}/imprimir")).json()
    assert d["pessoal"] == {"mudou": True, "aviso": None} and await _situacao(db) == "21"


async def test_envio_de_teste_e_etiqueta_nao_guardada_nao_mudam_o_pedido(
    client, db, pedidos, me_falso, amazon, bling
):
    _danfe_ja_subiu(db)
    await db.commit()
    await _ate(client, "comprar")
    d = (await client.post(f"{ROTA}/{NUM}/imprimir")).json()  # sandbox
    assert d["etiqueta_davinci"]["guardada"] is True and d["pessoal"] is None
    await _producao(db)
    me_falso.respostas[f"/api/v2/me/imprimir/pdf/{ME_ID}"] = (200, [])
    d = (await client.post(f"{ROTA}/{NUM}/imprimir")).json()
    assert d["pessoal"] is None
    assert bling.trocas == [] and await _situacao(db) == "6"


# ─── O saldo da conta (Eduardo, 14/12/2026) ─────────────────────────────────────────────────────
async def test_saldo_da_conta(client, pedidos, pessoa, me_falso):
    me_falso.respostas["/api/v2/me/balance"] = (
        200,
        {"balance": 408.78, "reserved": 0, "debts": 0},
    )
    r = await client.get(f"{ROTA}/saldo")
    assert r.status_code == 200 and r.json() == {"saldo": "408.78", "ambiente": "sandbox"}
    assert [c[:2] for c in me_falso.chamadas] == [("GET", "/api/v2/me/balance")]
    me_falso.respostas["/api/v2/me/balance"] = (200, {"balance": 0})
    assert (await client.get(f"{ROTA}/saldo")).json()["saldo"] == "0.00"
    me_falso.respostas["/api/v2/me/balance"] = (200, [])
    r = await client.get(f"{ROTA}/saldo")
    assert r.status_code == 502 and "saldo" in r.json()["detail"]["message"]
    me_falso.respostas["/api/v2/me/balance"] = (200, httpx.ReadTimeout("nada"))
    assert (await client.get(f"{ROTA}/saldo")).status_code == 502
    # Só quem compra vê o saldo.
    await pessoa(melhor_envio=("view", "edit"))
    assert (await client.get(f"{ROTA}/saldo")).status_code == 403
    await pessoa(melhor_envio=("view", "edit"), melhor_envio_comprar=("edit",))
    me_falso.respostas["/api/v2/me/balance"] = (200, {"balance": 5})
    assert (await client.get(f"{ROTA}/saldo")).json()["saldo"] == "5.00"


async def test_pdf_direto_tambem_serve(client, db, pedidos, me_falso):
    me_falso.respostas[f"/api/v2/me/imprimir/pdf/{ME_ID}"] = (200, ETIQUETA_PDF)
    await _ate(client, "comprar")
    d = (await client.post(f"{ROTA}/{NUM}/imprimir")).json()
    assert d["etiqueta_davinci"]["guardada"] is True
    assert "/etiqueta.pdf" not in me_falso.caminhos()


async def test_o_link_do_pdf_dentro_de_uma_lista(client, db, pedidos, me_falso):
    """Como a produção responde (314361, 14/12/2026): ["https://…pdf"], e não o link solto. A
    etiqueta fica guardada e o "Imprimir" abre a do DaVinci, não a página do Melhor Envio."""
    me_falso.respostas[f"/api/v2/me/imprimir/pdf/{ME_ID}"] = (200, [f"{ARQUIVO}/etiqueta.pdf"])
    await _ate(client, "comprar")
    d = (await client.post(f"{ROTA}/{NUM}/imprimir")).json()
    assert d["etiqueta_davinci"]["guardada"] is True and d["envio"]["etiqueta_guardada_em"]
    assert "/etiqueta.pdf" in me_falso.caminhos()
    r = await client.get(f"{ROTA}/{NUM}/etiqueta")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"


@pytest.mark.parametrize(
    ("resposta", "mensagem"),
    [
        (
            {f"/api/v2/me/imprimir/pdf/{ME_ID}": (422, {"message": "No Sandbox só Jadlog"})},
            "Jadlog",
        ),
        (
            {f"/api/v2/me/imprimir/pdf/{ME_ID}": (200, "http://inseguro.example/x.pdf")},
            "a resposta não trouxe o arquivo",
        ),
        ({"/etiqueta.pdf": (200, b"<html>entre no Melhor Envio</html>")}, "não é um PDF"),
        ({"/etiqueta.pdf": (403, b"AccessDenied")}, "o arquivo da etiqueta não abriu"),
    ],
)
async def test_sem_o_pdf_fica_o_link(client, db, pedidos, me_falso, resposta, mensagem):
    me_falso.respostas.update(resposta)
    await _ate(client, "comprar")
    r = await client.post(f"{ROTA}/{NUM}/imprimir")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["envio"]["etiqueta_url"] == f"{SANDBOX}/imprimir/abc123"
    assert d["etiqueta_davinci"]["guardada"] is False and not d["envio"]["etiqueta_guardada_em"]
    falha = next(h for h in d["envio"]["historico"] if h["etapa"] == "etiqueta não guardada")
    assert mensagem in falha["detalhe"]
    # O rastreio vem mesmo assim.
    assert d["envio"]["rastreio"] == "AD123456789BR"
    r = await client.get(f"{ROTA}/{NUM}/etiqueta")
    assert r.status_code == 404
    assert r.json()["detail"]["message"] == "A etiqueta ainda não está guardada no DaVinci."


async def test_etiqueta_de_quem_so_ve_nao_carimba(client, db, pedidos, pessoa):
    _danfe_ja_subiu(db)
    await db.flush()
    arquivo = (
        await db.execute(select(NfEtiquetaArquivo).where(NfEtiquetaArquivo.pedido_bling == NUM))
    ).scalar_one()
    arquivo.blob, arquivo.size_bytes = ETIQUETA_PDF, len(ETIQUETA_PDF)
    await db.commit()
    await pessoa(melhor_envio="view")
    r = await client.get(f"{ROTA}/{NUM}/etiqueta")
    assert r.status_code == 200
    await db.refresh(arquivo)
    assert arquivo.impressa_em is None
    await pessoa()
    assert (await client.get(f"{ROTA}/{NUM}/etiqueta")).status_code == 403


async def test_pedido_cancelado_nao_imprime_a_etiqueta(client, db, pedidos, me_falso):
    await _ate(client, "comprar")
    await client.post(f"{ROTA}/{NUM}/imprimir")
    pedido = (await db.execute(select(BlingOrder).where(BlingOrder.numero == NUM))).scalar_one()
    pedido.situacao = "12"
    await db.commit()
    r = await client.get(f"{ROTA}/{NUM}/etiqueta")
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "pedido_cancelado"


# ─── O aviso à Amazon de que o pedido saiu (14/12/2026) ──────────────────────────────────────────
class AmazonFalsa:
    """A SP-API de mentira: anota as chamadas; o pedido, os itens e a resposta do POST mudam."""

    def __init__(self) -> None:
        self.chamadas: list[tuple[str, str, object]] = []
        self.pedido: dict = {
            "AmazonOrderId": MK,
            "FulfillmentChannel": "MFN",
            "OrderStatus": "Unshipped",
            "ShipServiceLevel": "Std Dom 9",
        }
        self.itens: list[dict] = [
            {"OrderItemId": "11122233344455", "QuantityOrdered": 1, "QuantityShipped": 0}
        ]
        self.post: tuple[int, object] = (204, None)

    def posts(self) -> list[tuple[str, str, object]]:
        return [c for c in self.chamadas if c[0] == "POST"]

    async def _request(self, metodo, caminho, *, params=None, json=None):
        self.chamadas.append((metodo, caminho, json))
        req = httpx.Request(metodo, f"https://sellingpartnerapi-na.amazon.com{caminho}")
        if metodo == "GET" and caminho.endswith("/orderItems"):
            return httpx.Response(200, json={"payload": {"OrderItems": self.itens}}, request=req)
        if metodo == "GET":
            return httpx.Response(200, json={"payload": self.pedido}, request=req)
        status, corpo = self.post
        if corpo is None:
            return httpx.Response(status, request=req)
        return httpx.Response(status, json=corpo, request=req)


@pytest.fixture
def amazon(monkeypatch) -> AmazonFalsa:
    """O servidor de verdade (fora do sandbox) e a conta kia com a SP-API de mentira."""
    falsa = AmazonFalsa()
    monkeypatch.setattr(amz, "liberado", lambda: (True, None))

    async def _cliente(session, conta):
        assert conta == "kia"
        return falsa

    monkeypatch.setattr(rota, "_cliente_amazon", _cliente)
    return falsa


async def _producao(db: AsyncSession) -> None:
    """O envio comprado na produção (os testes compram no sandbox)."""
    envio = await _envio(db)
    envio.ambiente = "producao"
    await db.commit()


async def test_com_o_rastreio_o_davinci_avisa_a_amazon(client, db, pedidos, me_falso, amazon):
    await _ate(client, "comprar")
    await _producao(db)
    d = (await client.post(f"{ROTA}/{NUM}/imprimir")).json()
    assert d["amazon"]["avisado_em"] and d["amazon"]["pode_avisar"] is False
    assert d["amazon"]["aviso"] == "Amazon avisada: Correios, SEDEX, AD123456789BR."
    assert [c[:2] for c in amazon.chamadas] == [
        ("GET", f"/orders/v0/orders/{MK}"),
        ("GET", f"/orders/v0/orders/{MK}/orderItems"),
        ("POST", f"/orders/v0/orders/{MK}/shipmentConfirmation"),
    ]
    corpo = amazon.posts()[0][2]
    assert corpo["marketplaceId"] == "A2Q3Y263D00KWC"
    pacote = corpo["packageDetail"]
    assert {k: pacote[k] for k in pacote if k != "shipDate"} == {
        "packageReferenceId": "1",
        "carrierCode": "Correios",
        "carrierName": "Correios",
        "shippingMethod": "SEDEX",
        "trackingNumber": "AD123456789BR",
        "orderItems": [{"orderItemId": "11122233344455", "quantity": 1}],
    }
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", pacote["shipDate"])
    assert "Amazon avisada" in [h["etapa"] for h in d["envio"]["historico"]]
    # Imprimir de novo, buscar rastreio e o botão não avisam duas vezes.
    await client.post(f"{ROTA}/{NUM}/imprimir")
    await client.post(f"{ROTA}/{NUM}/rastreio")
    assert (await client.post(f"{ROTA}/{NUM}/avisar-amazon")).status_code == 200
    assert len(amazon.posts()) == 1


async def test_amazon_ja_enviado_nao_manda_e_o_botao_tenta_de_novo(
    client, db, pedidos, me_falso, amazon
):
    amazon.pedido["OrderStatus"] = "Shipped"
    await _ate(client, "comprar")
    await _producao(db)
    d = (await client.post(f"{ROTA}/{NUM}/imprimir")).json()
    assert d["amazon"] == {
        "avisado_em": None,
        "aviso": "A Amazon já mostra o pedido como enviado: nada foi mandado.",
        "pode_avisar": True,
    }
    assert amazon.posts() == []
    amazon.pedido["OrderStatus"] = "Unshipped"
    d = (await client.post(f"{ROTA}/{NUM}/avisar-amazon")).json()
    assert d["amazon"]["avisado_em"] and len(amazon.posts()) == 1


@pytest.mark.parametrize(
    ("mexer", "aviso"),
    [
        (
            lambda a: a.pedido.update(EasyShipShipmentStatus="PendingPickUp"),
            "Pedido Easy Ship (a Amazon coleta): nada foi mandado.",
        ),
        (
            lambda a: a.pedido.update(OrderStatus="Canceled"),
            "O pedido está “Canceled” na Amazon: nada foi mandado.",
        ),
        (
            lambda a: a.pedido.update(FulfillmentChannel="AFN"),
            "Pedido enviado pela própria Amazon: nada a avisar.",
        ),
        (
            lambda a: a.pedido.update(AmazonOrderId="999-0000000-0000000"),
            "A Amazon devolveu outro pedido: nada foi mandado.",
        ),
        (
            lambda a: setattr(a, "itens", [{"OrderItemId": "", "QuantityOrdered": 1}]),
            "Não deu para ler os itens do pedido: nada foi mandado.",
        ),
        (
            lambda a: setattr(
                a, "post", (400, {"errors": [{"code": "InvalidInput", "message": "Rastreio ruim"}]})
            ),
            "A Amazon recusou o aviso (400): Rastreio ruim",
        ),
    ],
)
async def test_amazon_nao_avisada_fica_escrito(client, db, pedidos, me_falso, amazon, mexer, aviso):
    mexer(amazon)
    await _ate(client, "comprar")
    await _producao(db)
    d = (await client.post(f"{ROTA}/{NUM}/imprimir")).json()
    assert d["amazon"] == {"avisado_em": None, "aviso": aviso, "pode_avisar": True}
    assert d["envio"]["status"] == "postado"
    ultimo = [h for h in d["envio"]["historico"] if h["etapa"] == "Amazon não avisada"][-1]
    assert ultimo["detalhe"] == aviso
    if "recusou" not in aviso:
        assert amazon.posts() == []


async def test_conta_sem_integracao_amazon(client, db, pedidos, me_falso, monkeypatch):
    monkeypatch.setattr(amz, "liberado", lambda: (True, None))
    await _ate(client, "comprar")
    await _producao(db)
    d = (await client.post(f"{ROTA}/{NUM}/imprimir")).json()
    assert d["amazon"]["aviso"] == "A conta kia não tem a integração da Amazon no DaVinci."


async def test_avisar_amazon_quem_pode_e_quando(client, db, pedidos, me_falso, amazon, pessoa):
    r = await client.post(f"{ROTA}/{NUM}/avisar-amazon")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "sem_aviso"
    await _ate(client, "comprar")
    r = await client.post(f"{ROTA}/{NUM}/avisar-amazon")
    assert r.status_code == 409  # ainda sem rastreio
    await pessoa(melhor_envio="view")
    assert (await client.post(f"{ROTA}/{NUM}/avisar-amazon")).status_code == 403
    assert amazon.chamadas == []


def test_liberado(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "melhor_envio_sandbox", False)
    monkeypatch.setattr(s, "env", "production")
    monkeypatch.setattr(s, "melhor_envio_avisar_amazon", True)
    assert amz.liberado() == (True, None)
    monkeypatch.setattr(s, "env", "development")
    assert amz.liberado() == (False, "Só o servidor do DaVinci avisa a Amazon.")
    monkeypatch.setattr(s, "melhor_envio_sandbox", True)
    assert amz.liberado()[1] == "Envio de teste (sandbox): a Amazon não é avisada."
    monkeypatch.setattr(s, "melhor_envio_avisar_amazon", False)
    assert "desligado" in amz.liberado()[1]


def test_itens_a_enviar():
    assert amz.itens_a_enviar(
        {
            "OrderItems": [
                {"OrderItemId": "1", "QuantityOrdered": 2, "QuantityShipped": 1},
                {"OrderItemId": "2", "QuantityOrdered": 1, "QuantityShipped": 1},
                {"OrderItemId": "3", "QuantityOrdered": "3"},
            ]
        }
    ) == [{"orderItemId": "1", "quantity": 1}, {"orderItemId": "3", "quantity": 3}]
    assert amz.itens_a_enviar({"OrderItems": [{"OrderItemId": "1"}]}) is None
    assert amz.itens_a_enviar({"NextToken": "x", "OrderItems": []}) is None
    assert amz.itens_a_enviar({"OrderItems": []}) is None


async def test_avisar_confere_antes_e_espera_o_429():
    falsa = AmazonFalsa()
    esperas: list[float] = []

    async def _dormir(s: float) -> None:
        esperas.append(s)

    quando = datetime(2026, 12, 14, 15, 30, 5, tzinfo=UTC)
    a = await amz.avisar(falsa, "123", "AD123456789BR", quando, dormir=_dormir)
    assert (a.codigo, a.ok) == ("pedido_invalido", False)
    a = await amz.avisar(falsa, MK, "ME23002OWZ7BR", quando, dormir=_dormir)
    assert a.codigo == "rastreio_invalido" and falsa.chamadas == []

    original = falsa._request
    vezes = {"n": 0}

    async def _com_429(metodo, caminho, **kw):
        if metodo == "POST" and vezes["n"] < 1:
            vezes["n"] += 1
            return httpx.Response(429, request=httpx.Request(metodo, "https://x" + caminho))
        return await original(metodo, caminho, **kw)

    falsa._request = _com_429
    a = await amz.avisar(falsa, MK, "ad123456789br", quando, dormir=_dormir)
    assert a.ok and esperas == [2.0]
    assert falsa.posts()[0][2]["packageDetail"]["shipDate"] == "2026-12-14T15:30:05Z"
    assert falsa.posts()[0][2]["packageDetail"]["trackingNumber"] == "AD123456789BR"


def test_link_do_arquivo_e_codigo_correios():
    assert fx.link_do_arquivo("https://s3/x.pdf") == "https://s3/x.pdf"
    assert fx.link_do_arquivo({"url": "https://s3/y.pdf"}) == "https://s3/y.pdf"
    assert fx.link_do_arquivo(["https://s3/z.pdf"]) == "https://s3/z.pdf"
    assert fx.link_do_arquivo([{"url": "https://s3/w.pdf"}]) == "https://s3/w.pdf"
    assert fx.link_do_arquivo(["https://s3/a.pdf", "https://s3/b.pdf"]) is None
    assert fx.link_do_arquivo(["http://s3/x.pdf"]) is None and fx.link_do_arquivo([]) is None
    assert fx.link_do_arquivo("http://s3/x.pdf") is None
    assert fx.link_do_arquivo({}) is None
    assert fx.codigo_correios({"tracking": "ad123456789br"}) == "AD123456789BR"
    assert fx.codigo_correios({"tracking": "ME23002OWZ7BR"}) is None
    assert (
        fx.codigo_correios({"tracking": "ME23002OWZ7BR", "melhorenvio_tracking": "AE1234567890BR"})
        is None
    )
    assert (
        fx.codigo_correios({"tracking": None, "melhorenvio_tracking": "AE123456789BR"})
        == "AE123456789BR"
    )


# ─── Autorizar: a regra do frete projetado ───────────────────────────────────────────────────────
async def test_acima_do_projetado_so_o_administrador(client, db, pedidos, me_falso, pessoa):
    await _frete_lancado(db, "20.00")
    await _salvar(client)
    await client.post(f"{ROTA}/{NUM}/cotar")
    r = await client.post(f"{ROTA}/{NUM}/autorizar", json={})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "acima_do_projetado"
    assert (
        "R$ 28,90" in r.json()["detail"]["message"] and "R$ 20,00" in r.json()["detail"]["message"]
    )
    # Quem edita mas não é administrador não força.
    await pessoa(melhor_envio="view edit delete")
    r = await client.post(f"{ROTA}/{NUM}/autorizar", json={"forcar": True})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "acima_do_projetado"


async def test_administrador_autoriza_acima_e_fica_escrito(client, db, pedidos, me_falso):
    await _frete_lancado(db, "20.00")
    await _salvar(client)
    await client.post(f"{ROTA}/{NUM}/cotar")
    r = await client.post(f"{ROTA}/{NUM}/autorizar", json={"forcar": True})
    assert r.status_code == 200, r.text
    e = r.json()["envio"]
    assert e["autorizacao_motivo"] == "acima_do_projetado_pelo_administrador"
    assert e["autorizacao_texto"] == "O frete passou do projetado; o administrador autorizou."


@pytest.mark.parametrize("lancado", [None, "0.00"])
async def test_sem_projetado_so_o_administrador(client, db, pedidos, me_falso, lancado):
    await _frete_lancado(db, lancado)
    s = (await client.get(f"{ROTA}/{NUM}")).json()["sugestao"]
    assert s["frete_projetado"] is None
    assert s["avisos"] == ["O pedido está sem frete lançado: não há frete projetado para comparar."]
    await _salvar(client)
    await client.post(f"{ROTA}/{NUM}/cotar")
    r = await client.post(f"{ROTA}/{NUM}/autorizar", json={})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "sem_projetado"
    r = await client.post(f"{ROTA}/{NUM}/autorizar", json={"forcar": True})
    assert r.json()["envio"]["autorizacao_motivo"] == "sem_projetado_pelo_administrador"


async def test_o_projetado_e_o_frete_lancado_no_pedido(client, db, pedidos, me_falso):
    """14/12/2026, Eduardo: o frete projetado é o lançado no pedido (o 314038: R$ 82,79, que o
    Bling manda com a cauda de um float), não o da Tabela de Preços."""
    await _frete_lancado(db, "82.7900000000000062527760746888816356658935546875")
    s = (await client.get(f"{ROTA}/{NUM}")).json()["sugestao"]
    assert s["frete_projetado"] == "82.79" and s["avisos"] == []
    await _salvar(client)
    e = (await client.post(f"{ROTA}/{NUM}/cotar")).json()["envio"]
    assert e["frete_projetado"] == "82.79"
    assert "projetado R$ 82,79" in e["historico"][-1]["detalhe"]
    e = (await client.post(f"{ROTA}/{NUM}/autorizar", json={})).json()["envio"]
    assert e["autorizacao_motivo"] == "dentro_do_projetado"
    assert e["autorizacao_texto"] == "O frete cabe no frete projetado."


# ─── Comprar: só com a caixinha, com o valor certo e uma vez só ──────────────────────────────────
async def test_comprar_confere_o_valor_e_nao_chama_o_melhor_envio(client, pedidos, me_falso):
    await _ate(client, "carrinho")
    r = await client.post(f"{ROTA}/{NUM}/comprar", json={"valor": "27.00"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "valor_mudou"
    assert "R$ 28,90" in r.json()["detail"]["message"]
    assert "/api/v2/me/shipment/checkout" not in me_falso.caminhos()


async def test_comprar_de_novo_nao_compra_duas_vezes(client, pedidos, me_falso):
    await _ate(client, "comprar")
    r = await client.post(f"{ROTA}/{NUM}/comprar", json={"valor": "28.90"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "etapa_fora_de_ordem"
    assert me_falso.caminhos().count("/api/v2/me/shipment/checkout") == 1


async def test_etapa_fora_de_ordem(client, pedidos, me_falso):
    await _salvar(client)
    r = await client.post(f"{ROTA}/{NUM}/comprar", json={"valor": "28.90"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "etapa_fora_de_ordem"
    r = await client.post(f"{ROTA}/{NUM}/carrinho")
    assert r.status_code == 409
    r = await client.post(f"{ROTA}/{NUM}/autorizar", json={})
    assert r.status_code == 409
    assert me_falso.chamadas == []


async def test_compra_que_o_melhor_envio_recusa_fica_no_carrinho(client, db, pedidos, me_falso):
    await _ate(client, "carrinho")
    me_falso.respostas["/api/v2/me/shipment/checkout"] = (422, {"message": "Saldo insuficiente"})
    r = await client.post(f"{ROTA}/{NUM}/comprar", json={"valor": "28.90"})
    assert r.status_code == 502 and "Saldo insuficiente" in r.json()["detail"]["message"]
    e = await _envio(db)
    assert (e.status, e.erro_etapa) == ("no_carrinho", "comprar") and "Saldo insuficiente" in e.erro
    assert e.comprado_em is None


SEM_RESPOSTA = (0, httpx.ReadTimeout("demorou"))
CHECKOUT = "/api/v2/me/shipment/checkout"
NO_ME = f"/api/v2/me/orders/{ME_ID}"
PAGA = {"id": ME_ID, "status": "released", "paid_at": "2026-12-14 09:00:00", "generated_at": None}
PENDENTE = {"id": ME_ID, "status": "pending", "paid_at": None}


async def test_compra_sem_resposta_mas_paga_vale_como_comprada(client, db, pedidos, me_falso):
    """O Melhor Envio debitou e a resposta se perdeu: o DaVinci pergunta a ele e segue."""
    await _ate(client, "carrinho")
    me_falso.respostas[CHECKOUT] = SEM_RESPOSTA
    me_falso.respostas[NO_ME] = (200, PAGA)
    r = await client.post(f"{ROTA}/{NUM}/comprar", json={"valor": "28.90"})
    assert r.status_code == 200, r.text
    e = r.json()["envio"]
    assert e["status"] == "etiqueta_gerada" and e["erro"] is None and e["comprado_em"]
    comprado = next(h for h in e["historico"] if h["etapa"] == "comprado")
    assert "confirmou que está paga" in comprado["detalhe"]
    assert me_falso.caminhos().count(CHECKOUT) == 1


async def test_compra_incerta_avisa_e_o_segundo_clique_reconhece(client, db, pedidos, me_falso):
    await _ate(client, "carrinho")
    me_falso.respostas[CHECKOUT] = SEM_RESPOSTA
    me_falso.respostas[NO_ME] = SEM_RESPOSTA
    r = await client.post(f"{ROTA}/{NUM}/comprar", json={"valor": "28.90"})
    assert r.status_code == 502 and r.json()["detail"]["code"] == "compra_incerta"
    assert "Não deu para saber se a compra entrou" in r.json()["detail"]["message"]
    e = await _envio(db)
    assert e.status == "no_carrinho" and e.comprado_em is None
    # Enquanto não se sabe, o Cancelar não passa por cima (abriria caminho para outra etiqueta).
    r = await client.post(f"{ROTA}/{NUM}/cancelar", json={})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "compra_incerta"
    assert "DELETE" not in [c[0] for c in me_falso.chamadas]
    # De novo: já estava paga; o Melhor Envio recusa cobrar outra vez e o DaVinci reconhece, mesmo
    # sem conseguir consultar.
    me_falso.respostas[CHECKOUT] = (
        422,
        {
            "message": "The given data was invalid.",
            "errors": {"orders": ["Existe uma ou mais orders que já foram pagas."]},
        },
    )
    r = await client.post(f"{ROTA}/{NUM}/comprar", json={"valor": "28.90"})
    assert r.status_code == 200, r.text
    assert r.json()["envio"]["status"] == "etiqueta_gerada"


async def test_compra_sem_resposta_e_nao_paga_fica_no_carrinho(client, db, pedidos, me_falso):
    await _ate(client, "carrinho")
    me_falso.respostas[CHECKOUT] = SEM_RESPOSTA
    me_falso.respostas[NO_ME] = (200, PENDENTE)
    r = await client.post(f"{ROTA}/{NUM}/comprar", json={"valor": "28.90"})
    assert r.status_code == 502
    assert "não respondeu a tempo. Tente de novo" in r.json()["detail"]["message"]
    assert (await _envio(db)).status == "no_carrinho"
    r = await client.post(f"{ROTA}/{NUM}/cancelar", json={})
    assert r.status_code == 200 and ("DELETE", f"/api/v2/me/cart/{ME_ID}") in [
        (c[0], c[1]) for c in me_falso.chamadas
    ]


async def test_cancelar_no_carrinho_nao_esconde_etiqueta_paga(client, db, pedidos, me_falso):
    await _ate(client, "carrinho")
    me_falso.respostas[NO_ME] = (200, PAGA)
    r = await client.post(f"{ROTA}/{NUM}/cancelar", json={})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "ja_comprada"
    assert "DELETE" not in [c[0] for c in me_falso.chamadas]
    e = await _envio(db)
    assert e.status == "comprado" and e.comprado_em is not None and e.cancelado_em is None
    # Cancelar de novo pede o estorno, como qualquer etiqueta comprada.
    r = await client.post(f"{ROTA}/{NUM}/cancelar", json={})
    assert r.status_code == 200 and "/api/v2/me/shipment/cancel" in me_falso.caminhos()


async def test_cancelar_o_que_ja_saiu_do_carrinho_no_site(client, db, pedidos, me_falso):
    await _ate(client, "carrinho")
    sumiu = (404, {"message": "No query results for model [App\\Order]."})
    me_falso.respostas[NO_ME] = sumiu
    me_falso.respostas[f"/api/v2/me/cart/{ME_ID}"] = (400, sumiu[1])
    r = await client.post(f"{ROTA}/{NUM}/cancelar", json={})
    assert r.status_code == 200, r.text
    # Com o DELETE que falha, a frase aparece e o envio continua no carrinho.
    await _ate(client, "carrinho")
    me_falso.respostas[NO_ME] = (200, PENDENTE)
    me_falso.respostas[f"/api/v2/me/cart/{ME_ID}"] = SEM_RESPOSTA
    r = await client.post(f"{ROTA}/{NUM}/cancelar", json={})
    assert r.status_code == 502 and "não respondeu a tempo" in r.json()["detail"]["message"]
    assert (await client.get(f"{ROTA}/{NUM}")).json()["envio"]["status"] == "no_carrinho"


@pytest.mark.parametrize("no_me", ["sem resposta", "situação que não conheço"])
async def test_cancelar_no_carrinho_sem_saber_se_esta_paga_nao_cancela(
    client, db, pedidos, me_falso, no_me
):
    """Mesmo sem compra tentada aqui (a marca pode não ter sido gravada: o servidor reiniciou no
    meio da compra)."""
    await _ate(client, "carrinho")
    assert (await _envio(db)).erro_etapa is None
    me_falso.respostas[NO_ME] = (
        SEM_RESPOSTA if no_me == "sem resposta" else (200, {"id": ME_ID, "status": "xpto"})
    )
    r = await client.post(f"{ROTA}/{NUM}/cancelar", json={})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "compra_incerta"
    assert "DELETE" not in [c[0] for c in me_falso.chamadas]
    assert (await _envio(db)).status == "no_carrinho"


@pytest.mark.parametrize(
    "resposta", [{}, [], {ME_ID: {}}, {ME_ID: {"canceled": False}}, {ME_ID: {"canceled": "sim"}}]
)
async def test_cancelar_so_vale_com_a_confirmacao(client, db, pedidos, me_falso, resposta):
    """Resposta vazia ou estranha não é "cancelada": a etiqueta pode continuar valendo, e o
    DaVinci deixaria comprar outra."""
    await _ate(client, "comprar")
    me_falso.respostas["/api/v2/me/shipment/cancel"] = (200, resposta)
    me_falso.respostas[NO_ME] = (200, PAGA)
    r = await client.post(f"{ROTA}/{NUM}/cancelar", json={})
    assert r.status_code == 502 and "continua valendo" in r.json()["detail"]["message"]
    e = await _envio(db)
    assert e.status == "etiqueta_gerada" and e.cancelado_em is None
    # O Melhor Envio mostra cancelada: aí vale.
    me_falso.respostas[NO_ME] = (200, {**PAGA, "canceled_at": "2026-12-14 09:05:00"})
    assert (await client.post(f"{ROTA}/{NUM}/cancelar", json={})).status_code == 200


@pytest.mark.parametrize(
    ("situacao", "code", "nome"),
    [
        ("12", "pedido_cancelado", "Cancelado"),
        ("83955", "pedido_aguardando_cancelamento", "Aguardando cancelamento"),
    ],
)
async def test_pedido_cancelado_nao_vai_ao_carrinho_nem_compra(
    client, db, pedidos, me_falso, situacao, code, nome
):
    async def situar(valor: str) -> None:
        await db.execute(
            text("UPDATE bling_orders SET situacao = :s WHERE numero = :n"), {"s": valor, "n": NUM}
        )
        await db.commit()

    await _ate(client, "autorizar")
    await situar(situacao)
    r = await client.post(f"{ROTA}/{NUM}/carrinho")
    assert r.status_code == 409 and r.json()["detail"]["code"] == code
    assert f"“{nome}”: não dá para comprar" in r.json()["detail"]["message"]
    assert "/api/v2/me/cart" not in me_falso.caminhos()
    avisos = (await client.get(f"{ROTA}/{NUM}")).json()["sugestao"]["avisos"]
    assert any(nome in a for a in avisos)
    await situar("6")
    assert (await client.post(f"{ROTA}/{NUM}/carrinho")).status_code == 200
    await situar(situacao)
    r = await client.post(f"{ROTA}/{NUM}/comprar", json={"valor": "28.90"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == code
    assert CHECKOUT not in me_falso.caminhos()
    # Desistir continua podendo.
    assert (await client.post(f"{ROTA}/{NUM}/cancelar", json={})).status_code == 200


async def test_gerar_e_cancelar_sem_resposta_valem_o_que_o_me_mostra(client, db, pedidos, me_falso):
    me_falso.respostas["/api/v2/me/shipment/generate"] = SEM_RESPOSTA
    e = (await _ate(client, "comprar")).json()["envio"]
    assert e["status"] == "comprado" and "não respondeu a tempo" in e["erro"]
    me_falso.respostas[NO_ME] = (200, {**PAGA, "generated_at": "2026-12-14 09:01:00"})
    e = (await client.post(f"{ROTA}/{NUM}/gerar")).json()["envio"]
    assert e["status"] == "etiqueta_gerada" and e["erro"] is None
    me_falso.respostas["/api/v2/me/shipment/cancel"] = SEM_RESPOSTA
    r = await client.post(f"{ROTA}/{NUM}/cancelar", json={})
    assert r.status_code == 502 and (await _envio(db)).status == "etiqueta_gerada"
    me_falso.respostas[NO_ME] = (200, {**PAGA, "canceled_at": "2026-12-14 09:05:00"})
    r = await client.post(f"{ROTA}/{NUM}/cancelar", json={})
    assert r.status_code == 200, r.text
    assert (await db.execute(select(MelhorEnvioEnvio.status))).scalar_one() == "cancelado"


@pytest.mark.parametrize("passo", ["cotar", "carrinho", "imprimir", "rastreio"])
async def test_sem_resposta_vira_frase_e_nao_erro_500(client, db, pedidos, me_falso, passo):
    caminho = {
        "cotar": "/api/v2/me/shipment/calculate",
        "carrinho": "/api/v2/me/cart",
        "imprimir": "/api/v2/me/shipment/print",
        "rastreio": "/api/v2/me/shipment/tracking",
    }[passo]
    await _ate(client, {"cotar": "salvar", "carrinho": "autorizar"}.get(passo, "comprar"))
    me_falso.respostas[caminho] = SEM_RESPOSTA
    r = await client.post(f"{ROTA}/{NUM}/{passo}")
    assert r.status_code == 502 and "não respondeu a tempo" in r.json()["detail"]["message"]
    assert "não respondeu a tempo" in (await _envio(db)).erro


async def test_mais_caro_que_o_autorizado_so_o_administrador_compra(
    client, db, pedidos, pessoa, me_falso, harry, auth_as
):
    me_falso.respostas["/api/v2/me/cart"] = (
        201,
        {"id": ME_ID, "protocol": "ORD-1", "price": 41.5, "status": "pending"},
    )
    await _ate(client, "carrinho")
    await pessoa(melhor_envio=("view", "edit"), melhor_envio_comprar=("edit",))
    r = await client.post(f"{ROTA}/{NUM}/comprar", json={"valor": "41.50"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "acima_do_autorizado"
    assert CHECKOUT not in me_falso.caminhos()
    auth_as(harry)
    r = await client.post(f"{ROTA}/{NUM}/comprar", json={"valor": "41.50"})
    assert r.status_code == 200, r.text


# ─── Nada pelos Correios para o RS (regra do Eduardo, 22/10/2026) ────────────────────────────────
async def test_rs_nao_cota_nem_compra(client, db, pedidos, me_falso, harry):
    await db.execute(text("UPDATE bling_orders SET uf_destino = 'RS', cep_destino = '95270-000'"))
    await db.commit()
    s = (await client.get(f"{ROTA}/{NUM}")).json()["sugestao"]
    assert any("Rio Grande do Sul" in a for a in s["avisos"])
    assert (await _salvar(client)).status_code == 200
    r = await client.post(f"{ROTA}/{NUM}/cotar")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "correios_rs"
    # Um envio que já estivesse no carrinho também não é comprado (nem pelo administrador).
    e = await _envio(db)
    e.status, e.me_id, e.me_preco = "no_carrinho", ME_ID, Decimal("28.90")
    await db.commit()
    await db.refresh(harry)
    r = await client.post(f"{ROTA}/{NUM}/comprar", json={"valor": "28.90"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "correios_rs"
    assert me_falso.chamadas == []


def test_correios_rs():
    assert fx.correios_rs(2, {"state_abbr": "rs"}) and fx.correios_rs(1, {"state_abbr": "RS"})
    # UF errada no pedido: o CEP do RS (90000 a 99999) também barra.
    assert fx.correios_rs(2, {"state_abbr": "SC", "postal_code": "90010-000"})
    assert fx.correios_rs(2, {"state_abbr": "SC", "postal_code": "88010-000"}) is None
    assert fx.correios_rs(2, {}) is None and fx.correios_rs(2, None) is None


def test_ler_situacao():
    assert fx.ler_situacao(PAGA, ME_ID) == fx.SituacaoNoMe(paga=True, existe=True)
    assert fx.ler_situacao(PENDENTE, ME_ID) == fx.SituacaoNoMe(paga=False, existe=True)
    assert fx.ler_situacao({**PAGA, "id": "outro"}, ME_ID) == fx.SituacaoNoMe()
    assert fx.ler_situacao({"id": ME_ID, "status": "novo"}, ME_ID).paga is None
    assert fx.ler_situacao(["x"], ME_ID) == fx.SituacaoNoMe()
    assert fx.ler_situacao({"id": ME_ID, "status": "canceled"}, ME_ID).cancelada is True


async def test_geracao_que_falha_deixa_o_botao_gerar(client, db, pedidos, me_falso):
    me_falso.respostas["/api/v2/me/shipment/generate"] = (
        200,
        {ME_ID: {"status": False, "message": "aguarde"}},
    )
    r = await _ate(client, "comprar")
    e = r.json()["envio"]
    assert (
        e["status"] == "comprado"
        and e["acoes"] == ["gerar", "cancelar"]
        and e["erro_etapa"] == "gerar"
    )
    del me_falso.respostas["/api/v2/me/shipment/generate"]
    e = (await client.post(f"{ROTA}/{NUM}/gerar")).json()["envio"]
    assert e["status"] == "etiqueta_gerada" and e["erro"] is None


# ─── Erros do Melhor Envio e do formulário ───────────────────────────────────────────────────────
async def test_carrinho_recusado_guarda_a_mensagem(client, db, pedidos, me_falso):
    await _ate(client, "autorizar")
    me_falso.respostas["/api/v2/me/cart"] = (
        422,
        {"message": "The given data was invalid.", "errors": {"to.document": ["CPF inválido"]}},
    )
    r = await client.post(f"{ROTA}/{NUM}/carrinho")
    assert r.status_code == 502
    e = await _envio(db)
    assert e.status == "autorizado" and e.erro_etapa == "carrinho"
    assert "The given data was invalid. (to.document: CPF inválido)" in e.erro


async def test_carrinho_sem_o_remetente_nao_chama(client, db, pedidos, me_falso, harry):
    await _ate(client, "autorizar")
    e = await _envio(db)
    e.remetente = {**REMETENTE, "document": "", "name": ""}
    await db.commit()
    await db.refresh(harry)  # a sessão do teste é a da rota: o commit expirou quem está logado
    r = await client.post(f"{ROTA}/{NUM}/carrinho")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "formulario_incompleto"
    msg = r.json()["detail"]["message"]
    assert msg == "Falta preencher: Remetente: Nome, Remetente: CPF ou CNPJ"
    assert "/api/v2/me/cart" not in me_falso.caminhos()


async def test_pedido_sem_nota_chega_ate_comprar(client, db, pedidos, me_falso):
    await db.execute(text("DELETE FROM bling_notas_emitidas"))
    await db.commit()
    e = (await _ate(client, "comprar")).json()["envio"]
    assert (e["status"], e["nf_chave"]) == ("etiqueta_gerada", None)
    opcoes = me_falso.corpo("/api/v2/me/cart")["options"]
    assert opcoes["non_commercial"] is True and "invoice" not in opcoes


def test_remetente_vai_com_um_documento_so():
    """O gravado com CPF, CNPJ e inscrição (de antes) vai como o do Bling: só o CPF."""
    tudo = {**REMETENTE, "company_document": "67568697000172", "state_register": "123456789110"}
    r = fx._remetente(tudo)
    assert r["document"] == "11144477735"
    assert "company_document" not in r and "state_register" not in r
    r = fx._remetente({**tudo, "document": ""})
    assert r["company_document"] == "67568697000172"
    assert "document" not in r and "state_register" not in r


async def test_sem_token(client, pedidos, me_falso, monkeypatch):
    monkeypatch.setattr(get_settings(), "melhor_envio_token", "")
    await _salvar(client)
    r = await client.post(f"{ROTA}/{NUM}/cotar")
    assert r.status_code == 400 and r.json()["detail"]["code"] == "melhor_envio_token_missing"
    assert (await client.get(ROTA)).json()["token"] is False
    assert me_falso.chamadas == []


async def test_cotacao_que_nao_atende(client, db, pedidos, me_falso):
    me_falso.respostas["/api/v2/me/shipment/calculate"] = (
        200,
        [{"id": 2, "name": "SEDEX", "error": "Serviço indisponível para o trecho."}],
    )
    await _salvar(client)
    r = await client.post(f"{ROTA}/{NUM}/cotar")
    assert r.status_code == 422 and "indisponível" in r.json()["detail"]["message"]
    assert (await _envio(db)).status == "rascunho"


async def test_caixa_invalida_e_servico_invalido(client, pedidos):
    r = await _salvar(client, altura=0, peso="40")
    assert (
        r.status_code == 422
        and "Altura" in r.json()["detail"]["message"]
        and "Peso" in r.json()["detail"]["message"]
    )
    r = await _salvar(client, servico_id=99)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "servico_invalido"


async def test_mudar_a_caixa_depois_de_cotar_pede_cotar_de_novo(client, pedidos, me_falso):
    await _ate(client, "autorizar")
    r = await _salvar(client, peso="0.800")
    e = r.json()["envio"]
    assert (e["status"], e["frete_cotado"], e["autorizado_em"]) == ("rascunho", None, None)
    assert e["peso"] == "0.800"


async def test_mudar_so_o_telefone_nao_perde_a_cotacao(client, pedidos, me_falso):
    await _ate(client, "cotar")
    d = (await client.get(f"{ROTA}/{NUM}")).json()["sugestao"]
    r = await _salvar(client, destinatario={**d["destinatario"], "phone": "21988887777"})
    assert r.json()["envio"]["status"] == "cotado"


async def test_remetente_padrao_gravado_pelo_formulario(client, db, pedidos):
    novo = {**REMETENTE, "number": "2000"}
    r = await _salvar(client, remetente=novo, remetente_padrao=True)
    assert r.status_code == 200
    row = await db.get(MelhorEnvioRemetente, "padrao")
    await db.refresh(row)
    assert row.dados["number"] == "2000"
    r = await client.get(f"{ROTA}/remetente")
    assert r.json()["dados"]["number"] == "2000" and r.json()["faltas"] == []


async def test_put_remetente(client, pedidos):
    r = await client.put(f"{ROTA}/remetente", json={"dados": {"name": "X", "postal_code": "123"}})
    assert r.status_code == 200
    faltas = r.json()["faltas"]
    assert "Remetente: CEP com 8 números" in faltas and "Remetente: Endereço" in faltas


# ─── "Usar o mesmo do Bling": o remetente do último envio que o Bling criou (14/12/2026) ─────────
DO_BLING = {
    "name": "Coworking de Teste",
    "phone": "551100000000",
    "email": "envios@teste.com",
    "document": "11144477735",
    "company_document": None,
    "state_register": None,
    "postal_code": "1310100",
    "address": "Av Paulista",
    "location_number": "555",
    "complement": "Sala 1",
    "district": "Bela Vista",
    "city": {"id": 1, "city": "São Paulo", "state": {"state_abbr": "SP"}},
    "country_id": "BR",
}


def _do_me(numero: str, criado: str, de: dict, link: str | None, *, trocado=False, **mais) -> dict:
    """Um envio na lista do Melhor Envio. O par da etiqueta vem nos dois sentidos."""
    tags = [{"tag": "mi:reference_code", "url": numero}]
    if link:
        par = {"tag": "mi:reference_link", "url": link}
        tags.append({"tag": par["url"], "url": par["tag"]} if trocado else par)
    return {"id": numero, "status": "posted", "created_at": criado, "from": de, "tags": tags} | mais


BLING = "https://www.bling.com.br/vendas.php#edit/1"
OUTRO = {**DO_BLING, "name": "Outra loja", "document": "12345678909"}


async def test_remetente_do_bling_no_meio_de_outros(client, db, pedidos, me_falso):
    me_falso.paginas = [
        [
            _do_me("900", "2026-12-14 09:00:00", OUTRO, None),  # feito no site
            _do_me("901", "2026-12-14 08:00:00", OUTRO, "https://outraloja.com.br/pedido/1"),
            # Um endereço que só parece o do Bling, e um do Bling que foi cancelado.
            _do_me("902", "2026-12-14 07:00:00", OUTRO, "https://bling.com.br.golpe.com/1"),
            _do_me("903", "2026-12-14 06:00:00", OUTRO, BLING, status="canceled"),
        ],
        [
            _do_me("313960", "2026-12-12 09:20:00", DO_BLING, BLING, trocado=True),
            _do_me("312101", "2026-12-03 09:20:00", OUTRO, BLING),
        ],
        [_do_me("311479", "2026-12-01 09:20:00", OUTRO, BLING)],
    ]
    with capture_logs() as logs:
        r = await client.get(f"{ROTA}/remetente/bling")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["dados"] == {
        "name": "Coworking de Teste",
        "document": "11144477735",
        "company_document": "",
        "state_register": "",
        "phone": "1100000000",
        "email": "envios@teste.com",
        "postal_code": "01310100",
        "address": "Av Paulista",
        "number": "555",
        "complement": "Sala 1",
        "district": "Bela Vista",
        "city": "São Paulo",
        "state_abbr": "SP",
    }
    assert d["faltas"] == [] and d["pedido"] == "313960" and d["criado_em"] == "2026-12-12 09:20:00"
    # Parou na página em que achou, só com GET, e nada foi gravado nem foi para o registro.
    assert [c[:2] for c in me_falso.chamadas] == [("GET", "/api/v2/me/orders")] * 2
    row = await db.get(MelhorEnvioRemetente, "padrao")
    await db.refresh(row)
    assert row.dados == REMETENTE
    assert "11144477735" not in json.dumps(logs, default=str)
    # O que veio passa no carrinho como está (é só gravar).
    assert fx.faltas_endereco(d["dados"], quem="Remetente") == []


async def test_remetente_do_bling_cidade_em_texto():
    envio = {"from": {**DO_BLING, "city": "Piracicaba", "state_abbr": "sp", "phone": "1934000000"}}
    d = fx.remetente_do_envio(envio)
    assert (d["city"], d["state_abbr"], d["phone"]) == ("Piracicaba", "SP", "1934000000")
    assert not any(fx.remetente_do_envio({}).values())


async def test_remetente_do_bling_sem_nenhum_do_bling(client, pedidos, me_falso):
    for paginas in ([], [[_do_me("900", "2026-12-14 09:00:00", OUTRO, None)]]):
        me_falso.paginas = paginas
        r = await client.get(f"{ROTA}/remetente/bling")
        assert r.status_code == 404
        assert r.json()["detail"]["code"] == "remetente_do_bling_nao_achado"
        assert "nenhum envio recente criado pelo Bling" in r.json()["detail"]["message"]
    # A conta com muitos envios de outras lojas: para de procurar, não lê a vida inteira.
    me_falso.chamadas.clear()
    me_falso.paginas = [[_do_me("900", "2026-12-14 09:00:00", OUTRO, None)]] * 50
    assert (await client.get(f"{ROTA}/remetente/bling")).status_code == 404
    assert len(me_falso.chamadas) == fx.PAGINAS_DO_BLING


async def test_remetente_do_bling_com_o_melhor_envio_fora_do_ar(
    client, pedidos, me_falso, monkeypatch
):
    for status, corpo, frase in (
        (200, httpx.ReadTimeout("demorou"), "não respondeu a tempo"),
        (503, {"message": "Service Unavailable"}, "recusou (503)"),
        (200, ["outra coisa"], "não devolveu a lista dos envios"),
    ):
        me_falso.respostas["/api/v2/me/orders"] = (status, corpo)
        r = await client.get(f"{ROTA}/remetente/bling")
        assert r.status_code == 502 and frase in r.json()["detail"]["message"], r.text
    monkeypatch.setattr(get_settings(), "melhor_envio_token", "")
    r = await client.get(f"{ROTA}/remetente/bling")
    assert r.status_code == 400 and r.json()["detail"]["code"] == "melhor_envio_token_missing"


async def test_remetente_do_bling_pede_a_permissao_editar(client, pedidos, pessoa, me_falso):
    me_falso.paginas = [[_do_me("313960", "2026-12-12 09:20:00", DO_BLING, BLING)]]
    for caixas, espera in (
        ({}, 403),
        ({"melhor_envio": "view"}, 403),
        ({"melhor_envio": "view", "melhor_envio_comprar": "view edit"}, 403),
        ({"melhor_envio": "view edit"}, 200),
    ):
        await pessoa(**caixas)
        r = await client.get(f"{ROTA}/remetente/bling")
        assert r.status_code == espera, (caixas, r.text)
    assert len(me_falso.chamadas) == 1  # sem a permissão, nem pergunta


# ─── O PDF do envio não comercial com a página da declaração ─────────────────────────────────────
async def test_pdf_com_a_declaracao_sai_inteiro_com_a_danfe(client, db, pedidos, me_falso):
    """O Melhor Envio pode mandar a declaração de conteúdo numa 2ª página: ela é guardada e
    impressa como veio, entre a etiqueta e a DANFE."""
    doc = fitz.open()
    doc.new_page(width=283, height=425).insert_text((20, 40), "ETIQUETA DE MENTIRA SEDEX")
    pagina = doc.new_page(width=595, height=842)
    for i, linha in enumerate(
        ("DECLARAÇÃO DE CONTEÚDO", "IDENTIFICAÇÃO DOS BENS", "1 Celular X 256GB", "CHAVE DC-e 1")
    ):
        pagina.insert_text((40, 60 + 20 * i), linha)
    pdf = doc.tobytes()
    me_falso.respostas["/etiqueta.pdf"] = (200, pdf)
    await _ate(client, "comprar")
    r = await client.post(f"{ROTA}/{NUM}/imprimir")
    assert r.json()["etiqueta_davinci"]["guardada"] is True
    arquivo = (
        await db.execute(select(NfEtiquetaArquivo).where(NfEtiquetaArquivo.pedido_bling == NUM))
    ).scalar_one()
    assert arquivo.blob == pdf
    arquivo.nf_pdf, arquivo.nf_size_bytes = DANFE_PDF, len(DANFE_PDF)
    await db.commit()
    r = await client.get(f"{ROTA}/{NUM}/etiqueta")
    assert r.status_code == 200, r.text
    with fitz.open(stream=r.content, filetype="pdf") as saida:
        textos = [p.get_text() for p in saida]
    assert len(textos) == 3
    assert "ETIQUETA DE MENTIRA" in textos[0] and "DANFE DE MENTIRA" in textos[2]
    assert "1 Celular X 256GB" in textos[1] and "CHAVE DC-e 1" in textos[1]


# ─── Cancelar ────────────────────────────────────────────────────────────────────────────────────
async def test_cancelar_no_carrinho_tira_do_carrinho_e_deixa_fazer_outro(
    client, db, pedidos, me_falso
):
    await _ate(client, "carrinho")
    r = await client.post(f"{ROTA}/{NUM}/cancelar", json={"motivo": "endereço errado"})
    assert r.status_code == 200, r.text
    assert ("DELETE", f"/api/v2/me/cart/{ME_ID}") in [(c[0], c[1]) for c in me_falso.chamadas]
    assert r.json()["envio"] is None  # não há envio vivo
    r = await _salvar(client)
    assert r.status_code == 200 and r.json()["envio"]["status"] == "rascunho"
    linhas = (
        (await db.execute(select(MelhorEnvioEnvio.status).order_by(MelhorEnvioEnvio.created_at)))
        .scalars()
        .all()
    )
    assert linhas == ["cancelado", "rascunho"]


async def test_cancelar_depois_de_comprar_pede_o_estorno(client, db, pedidos, me_falso):
    await _ate(client, "comprar")
    r = await client.post(f"{ROTA}/{NUM}/cancelar", json={})
    assert r.status_code == 200, r.text
    corpo = me_falso.corpo("/api/v2/me/shipment/cancel")
    assert corpo == {
        "order": {"id": ME_ID, "reason_id": "2", "description": "Cancelado no DaVinci"}
    }
    e = (await db.execute(select(MelhorEnvioEnvio))).scalar_one()
    assert e.status == "cancelado" and "12 h" in e.historico[-1]["detalhe"]


@pytest.mark.parametrize("com_danfe", [True, False])
async def test_cancelar_depois_de_impressa_recolhe_a_etiqueta(
    client, db, pedidos, me_falso, com_danfe
):
    """O Imprimir já traz o rastreio, antes de a caixa ir aos Correios: o cliente desistiu ou o
    endereço estava errado. Quem sabe se foi postada é o Melhor Envio. Cancelada, ninguém mais
    imprime a etiqueta nem segue o rastreio dela; a DANFE fica."""
    if com_danfe:
        _danfe_ja_subiu(db)
        await db.commit()
    await _ate(client, "comprar")
    assert (await client.post(f"{ROTA}/{NUM}/imprimir")).json()["envio"]["status"] == "postado"

    async def rastreio() -> str | None:
        return (
            await db.execute(select(Logistica.rastreio).where(Logistica.pedido_bling == NUM))
        ).scalar_one()

    assert await rastreio() == "AD123456789BR"
    # Já postada: o Melhor Envio recusa e nada muda aqui.
    me_falso.respostas["/api/v2/me/shipment/cancel"] = (200, {ME_ID: {"canceled": False}})
    me_falso.respostas[NO_ME] = (200, {**PAGA, "status": "posted"})
    assert (await client.post(f"{ROTA}/{NUM}/cancelar", json={})).status_code == 502
    assert await rastreio() == "AD123456789BR"
    assert (await client.get(f"{ROTA}/{NUM}/etiqueta")).status_code == 200

    del me_falso.respostas["/api/v2/me/shipment/cancel"]
    r = await client.post(f"{ROTA}/{NUM}/cancelar", json={})
    assert r.status_code == 200, r.text
    assert await rastreio() is None
    assert (await client.get(f"{ROTA}/{NUM}/etiqueta")).status_code == 404
    linha = (
        await db.execute(
            select(NfEtiquetaArquivo.size_bytes, NfEtiquetaArquivo.nf_size_bytes).where(
                NfEtiquetaArquivo.pedido_bling == NUM
            )
        )
    ).first()
    assert (linha is not None) is com_danfe
    assert r.json()["etiqueta_davinci"] == {
        "guardada": False,
        "danfe": com_danfe,
        "impressa_em": None,
    }
    # O pedido volta para a lista do que falta fazer.
    assert [p["numero"] for p in (await client.get(ROTA)).json()["pedidos"]] == [NUM]
    # E outra etiqueta pode ser feita, com a DANFE de antes.
    await _ate(client, "comprar")
    d = (await client.post(f"{ROTA}/{NUM}/imprimir")).json()
    assert d["etiqueta_davinci"]["guardada"] is True
    assert d["etiqueta_davinci"]["danfe"] is com_danfe


async def test_cancelar_nao_mexe_no_rastreio_de_outra_etiqueta(client, db, pedidos, me_falso):
    await db.execute(
        text("UPDATE logistica SET rastreio = 'AE999999999BR' WHERE pedido_bling = :n"), {"n": NUM}
    )
    await db.commit()
    await _ate(client, "carrinho")
    r = await client.post(f"{ROTA}/{NUM}/comprar", json={"valor": "28.90", "mesmo_assim": True})
    assert r.status_code == 200, r.text
    await client.post(f"{ROTA}/{NUM}/imprimir")
    assert (await client.post(f"{ROTA}/{NUM}/cancelar", json={})).status_code == 200
    visto = await db.execute(select(Logistica.rastreio).where(Logistica.pedido_bling == NUM))
    assert visto.scalar_one() == "AE999999999BR"


# ─── Quem pode (o cadastro de grupos) ────────────────────────────────────────────────────────────
async def test_sem_a_caixinha_nao_ve(client, pedidos, pessoa):
    await pessoa()
    assert (await client.get(ROTA)).status_code == 403
    assert (await client.get(f"{ROTA}/{NUM}")).status_code == 403


async def test_ver_ve_mas_nao_mexe(client, pedidos, pessoa, me_falso):
    await pessoa(melhor_envio="view")
    r = await client.get(ROTA)
    assert r.status_code == 200
    assert r.json()["pode"] == {
        "ver": True,
        "editar": False,
        "excluir": False,
        "comprar": False,
        "autorizar_acima": False,
    }
    assert (await _salvar(client)).status_code == 403
    assert (await client.put(f"{ROTA}/remetente", json={"dados": {}})).status_code == 403


async def test_editar_faz_as_etapas_mas_comprar_e_outra_caixinha(client, pedidos, pessoa, me_falso):
    await pessoa(melhor_envio="view edit")
    await _ate(client, "carrinho")
    r = await client.post(f"{ROTA}/{NUM}/comprar", json={"valor": "28.90"})
    assert r.status_code == 403 and "comprar" in r.json()["detail"]["message"]
    assert (await client.post(f"{ROTA}/{NUM}/cancelar", json={})).status_code == 403
    assert "/api/v2/me/shipment/checkout" not in me_falso.caminhos()


async def test_com_a_caixinha_de_comprar_compra(client, pedidos, pessoa, me_falso):
    u = await pessoa(melhor_envio="view edit", melhor_envio_comprar="view edit")
    await _ate(client, "comprar")
    assert me_falso.caminhos().count("/api/v2/me/shipment/checkout") == 1
    assert u.name.startswith("operador")


async def test_fora_da_cerca_nao_abre(client, pedidos, pessoa, monkeypatch):
    await pessoa(melhor_envio="view edit")

    async def _nenhum(session, user, numeros):
        return []

    monkeypatch.setattr(pedidos_consulta, "numeros_na_cerca", _nenhum)
    assert (await client.get(f"{ROTA}/{NUM}")).status_code == 404
    assert (await client.get(ROTA)).json()["pedidos"] == []
    assert (await client.put(f"{ROTA}/{NUM}", json={})).status_code == 404


async def test_admin_de_fora_do_erp_nao_ve(client, pedidos, make_user, auth_as):
    u = await make_user(role=UserRole.ADMIN, email="outro-admin@davinci-test.com")
    auth_as(u)
    assert (await client.get(ROTA)).status_code == 403


async def test_o_acesso_vem_do_grupo_do_cadastro(
    client, db, pedidos, harry, make_user, auth_as, me_falso
):
    """De ponta a ponta: o grupo criado no cadastro e a pessoa posta nele mandam no painel."""
    u = await make_user(
        role=UserRole.USER, permissions={"controle_estoque_pedidos_todas_tags": True}
    )

    async def entrar_em(*grupos: dict) -> None:
        auth_as(harry)
        ids = []
        for permissoes in grupos:
            r = await client.post(
                "/api/acesso/grupos",
                json={"nome": f"ME {uuid4().hex[:8]}", "permissoes": permissoes},
            )
            assert r.status_code == 201, r.text
            ids.append(r.json()["id"])
        r = await client.put(f"/api/users/{u.id}/grupos", json={"grupo_ids": ids})
        assert r.status_code == 200, r.text
        await db.refresh(u)
        auth_as(u)

    ver, editar = {"view": True}, {"view": True, "edit": True}
    await entrar_em({"erp_pedidos": ver})
    assert (await client.get(ROTA)).status_code == 403
    await entrar_em({"erp_pedidos": ver, "melhor_envio": editar})
    assert (await client.get(ROTA)).json()["pode"]["comprar"] is False
    await _ate(client, "carrinho")
    r = await client.post(f"{ROTA}/{NUM}/comprar", json={"valor": "28.90"})
    assert r.status_code == 403
    # Comprar num segundo grupo: vale a soma dos dois.
    await entrar_em({"erp_pedidos": ver, "melhor_envio": editar}, {"melhor_envio_comprar": editar})
    r = await client.post(f"{ROTA}/{NUM}/comprar", json={"valor": "28.90"})
    assert r.status_code == 200, r.text
    # Fora dos grupos, o Melhor Envio do painel fecha.
    await entrar_em()
    assert (await client.get(ROTA)).status_code == 403


@pytest.mark.parametrize(
    ("situacao", "nome"), [("12", "Cancelado"), ("83955", "Aguardando cancelamento")]
)
async def test_pedido_em_cancelamento_nao_imprime_nem_avisa_a_amazon(
    client, db, pedidos, me_falso, amazon, situacao, nome
):
    """Comprada e depois o cliente cancelou: nem a etiqueta nem o link do Melhor Envio saem, e a
    Amazon não é avisada (achado da revisão de 14/12/2026). Cancelar continua podendo."""

    async def situar(valor: str) -> None:
        await db.execute(
            text("UPDATE bling_orders SET situacao = :s WHERE numero = :n"), {"s": valor, "n": NUM}
        )
        await db.commit()

    await _ate(client, "comprar")
    await _producao(db)
    await situar(situacao)
    r = await client.post(f"{ROTA}/{NUM}/imprimir")
    assert r.status_code == 409 and f"“{nome}”" in r.json()["detail"]["message"]
    assert "/api/v2/me/shipment/print" not in me_falso.caminhos()
    assert amazon.posts() == []
    d = (await client.get(f"{ROTA}/{NUM}")).json()
    assert nome in d["pedido"]["preso"] and "imprimir" not in d["acoes"]
    assert "cancelar" in d["acoes"]
    # O rastreio pode vir (a etiqueta existe), mas sem o aviso; o botão também não avisa.
    r = await client.post(f"{ROTA}/{NUM}/rastreio")
    assert r.status_code == 200 and r.json()["envio"]["rastreio"]
    assert "a Amazon não é avisada" in r.json()["amazon"]["aviso"]
    assert r.json()["amazon"]["pode_avisar"] is False
    r = await client.post(f"{ROTA}/{NUM}/avisar-amazon")
    assert r.status_code == 409 and "a Amazon não é avisada" in r.json()["detail"]["message"]
    assert amazon.posts() == []
    # O cliente desistiu de cancelar: volta tudo.
    await situar("6")
    r = await client.post(f"{ROTA}/{NUM}/imprimir")
    assert r.status_code == 200 and r.json()["envio"]["etiqueta_url"]
    assert r.json()["pedido"]["preso"] is None and r.json()["amazon"]["pode_avisar"] is True
    assert (await client.post(f"{ROTA}/{NUM}/avisar-amazon")).status_code == 200
    assert len(amazon.posts()) == 1
    # Impressa e só então em cancelamento: o link do Melhor Envio some da ficha.
    await situar(situacao)
    d = (await client.get(f"{ROTA}/{NUM}")).json()
    assert d["envio"]["etiqueta_url"] is None
    assert (await client.post(f"{ROTA}/{NUM}/cancelar", json={})).status_code == 200


@pytest.mark.parametrize("com_danfe", [False, True])
async def test_cancelar_nao_tira_a_etiqueta_de_outra_origem(
    client, db, pedidos, me_falso, com_danfe
):
    """A etiqueta que subiu por outro caminho depois do Imprimir fica na mesma linha e com o mesmo
    nome (routers/nf.py): cancelar este envio não pode apagá-la."""
    if com_danfe:
        _danfe_ja_subiu(db)
        await db.commit()
    await _ate(client, "comprar")
    await client.post(f"{ROTA}/{NUM}/imprimir")
    await db.execute(
        text("UPDATE nf_etiqueta_arquivo SET blob = :b, size_bytes = 10 WHERE pedido_bling = :n"),
        {"b": b"%PDF-OUTRA", "n": NUM},
    )
    await db.commit()
    assert (await client.post(f"{ROTA}/{NUM}/cancelar", json={})).status_code == 200
    historico = (await db.execute(text("SELECT historico FROM melhor_envio_envios"))).scalar_one()
    assert "etiqueta mantida" in [h["etapa"] for h in historico]
    visto = await db.execute(
        text("SELECT blob FROM nf_etiqueta_arquivo WHERE pedido_bling = :n"), {"n": NUM}
    )
    assert visto.scalar_one() == b"%PDF-OUTRA"


@pytest.mark.parametrize("o_que", ["rastreio", "etiqueta", "plataforma"])
async def test_comprar_confere_na_hora_se_ja_tem_etiqueta(
    client, db, pedidos, me_falso, monkeypatch, o_que
):
    """Com a ficha aberta aqui, alguém compra pelo Bling: o DaVinci não paga a segunda sem a pessoa
    ler o aviso (só então o clique vale)."""
    await _ate(client, "carrinho")
    if o_que == "rastreio":
        caso = (
            await db.execute(select(Logistica).where(Logistica.pedido_bling == NUM))
        ).scalar_one()
        caso.rastreio = "AE123456789BR"
        frase = "A Logística já tem o rastreio AE123456789BR"
    elif o_que == "etiqueta":
        pdf = _pdf("do Bling")
        db.add(
            NfEtiquetaArquivo(
                pedido_bling=NUM,
                filename=f"{NUM}.pdf",
                content_type="application/pdf",
                size_bytes=len(pdf),
                blob=pdf,
            )
        )
        frase = "Já existe uma etiqueta guardada no DaVinci"
    else:

        async def pela_plataforma(*a, **k):
            return {NUM: {"modo": "dba", "nome": "DBA"}}

        monkeypatch.setattr(rota.pedido_logistica, "_envios", pela_plataforma)
        frase = "não é de envio próprio (DBA)"
    await db.commit()
    r = await client.post(f"{ROTA}/{NUM}/comprar", json={"valor": "28.90"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "ja_tem_etiqueta"
    assert frase in r.json()["detail"]["message"]
    assert "Nada foi comprado" in r.json()["detail"]["message"]
    assert CHECKOUT not in me_falso.caminhos()
    r = await client.post(f"{ROTA}/{NUM}/comprar", json={"valor": "28.90", "mesmo_assim": True})
    assert r.status_code == 200, r.text
    assert me_falso.caminhos().count(CHECKOUT) == 1


def test_caixinhas_no_cadastro_de_grupos():
    """As duas linhas novas estão no cadastro de grupos e no front (useCan.ts), mesmo nome."""
    assert {"melhor_envio", "melhor_envio_comprar"} <= set(acesso_grupos.TELAS)
    ts = (Path(__file__).resolve().parents[2] / "web/composables/useCan.ts").read_text()
    for nome in ("melhor_envio", "melhor_envio_comprar"):
        assert f"| '{nome}'" in ts and f"'{nome}'," in ts and f"  {nome}:" in ts


# ─── Peças puras ─────────────────────────────────────────────────────────────────────────────────
def test_decidir_autorizacao():
    d = fx.decidir_autorizacao
    assert d(Decimal("10"), Decimal("10"), administrador=False, forcar=False).motivo == fx.DENTRO
    assert not d(Decimal("10.01"), Decimal("10"), administrador=True, forcar=False).libera
    assert (
        d(Decimal("10.01"), Decimal("10"), administrador=True, forcar=True).motivo == fx.ACIMA_ADMIN
    )
    assert d(Decimal("5"), None, administrador=True, forcar=True).motivo == fx.SEM_PROJETADO_ADMIN
    assert d(None, Decimal("10"), administrador=True, forcar=True).motivo == "sem_cotacao"
    # Os valores como a pessoa lê.
    assert (
        "(R$ 1.028,90)"
        in d(Decimal("1028.90"), Decimal("35"), administrador=False, forcar=False).texto
    )


def test_acoes_por_etapa():
    def a(status):
        return fx.acoes(SimpleNamespace(status=status))

    assert fx.acoes(None) == ["salvar", "cotar"]
    assert a("cotado") == ["salvar", "cotar", "autorizar", "cancelar"]
    assert a("no_carrinho") == ["comprar", "cancelar"]
    assert a("etiqueta_gerada") == ["imprimir", "rastreio", "cancelar"]
    assert a("postado") == ["imprimir", "rastreio", "cancelar"]
    assert a("cancelado") == []


def test_cotacao_do_servico():
    assert fx.cotacao_do_servico(
        [
            {"id": 1, "price": "10"},
            {
                "id": 2,
                "price": "20.5",
                "delivery_time": {"max": 4},
                "company": {"name": "Correios"},
                "name": "SEDEX",
            },
        ],
        2,
    ) == fx.CotacaoServico(preco=Decimal("20.50"), prazo_dias=4, nome="SEDEX - Correios")
    with pytest.raises(fx.EtapaError, match="não devolveu este serviço"):
        fx.cotacao_do_servico([{"id": 1, "price": "10"}], 2)
    with pytest.raises(fx.EtapaError, match="não devolveu o preço"):
        fx.cotacao_do_servico([{"id": 2, "price": None}], 2)


def test_ler_compra_confere_o_envio():
    with pytest.raises(fx.EtapaError, match="não trouxe este envio"):
        fx.ler_compra({"purchase": {"id": "p", "orders": [{"id": "outro"}]}}, ME_ID)
    with pytest.raises(fx.EtapaError, match="não confirmou"):
        fx.ler_compra({"message": "?"}, ME_ID)


def test_mensagem_do_me():
    assert (
        fx.mensagem_do_me({"errors": {"to.document": ["CPF inválido"]}})
        == "to.document: CPF inválido"
    )
    assert (
        fx.mensagem_do_me({"message": "Saldo insuficiente", "errors": {}}) == "Saldo insuficiente"
    )
    assert fx.mensagem_do_me("texto") == "texto"
    assert fx.mensagem_do_me(None) == "sem mensagem"


def test_endereco_cnpj_vai_para_company_document():
    e = fx._endereco({"document": "67.568.697/0001-72", "name": "X"})
    assert (
        e["company_document"] == "67568697000172" and "document" not in e and e["number"] == "S/N"
    )


async def test_cliente_de_producao_usa_o_token_do_painel(db, monkeypatch):
    monkeypatch.setattr(get_settings(), "melhor_envio_sandbox", False)
    await me.guardar_token_do_painel(db, "tok-do-painel", por="teste")
    await db.commit()
    cli = await fx.cliente(db)
    assert (cli.ambiente, cli.token, cli.base_url) == ("producao", "tok-do-painel", me.ME_BASE_PROD)
    monkeypatch.setattr(get_settings(), "melhor_envio_sandbox", True)
    cli = await fx.cliente(db)
    assert (cli.ambiente, cli.token) == ("sandbox", "tok-sandbox-de-mentira")
    await db.execute(text("DELETE FROM configuracoes_seguras"))
    await db.commit()


# ─── Migração ────────────────────────────────────────────────────────────────────────────────────
async def test_migracao_0645_igual_ao_modelo(db: AsyncSession, harry):
    spec = importlib.util.spec_from_file_location("m0645", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.SCHEMA = modelo = Base.metadata.schema

    async def _passo(nome: str) -> None:
        def _rodar(conn) -> None:
            with Operations.context(MigrationContext.configure(conn)):
                getattr(mod, nome)()

        await (await db.connection()).run_sync(_rodar)

    async def _estrutura() -> tuple:
        saida = []
        for tabela in ("melhor_envio_envios", "melhor_envio_remetentes"):
            colunas = await db.execute(
                text(
                    "SELECT column_name, udt_name, is_nullable, column_default"
                    " FROM information_schema.columns WHERE table_schema = :s"
                    " AND table_name = :t ORDER BY 1"
                ),
                {"s": modelo, "t": tabela},
            )
            travas = await db.execute(
                text(
                    "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint"
                    " WHERE contype <> 'n'"
                    " AND conrelid = CAST(:t AS regclass) ORDER BY 1"
                ),
                {"t": tabela},
            )
            indices = await db.execute(
                text(
                    "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = :s"
                    " AND tablename = :t ORDER BY 1"
                ),
                {"s": modelo, "t": tabela},
            )
            saida.append((colunas.all(), travas.all(), indices.all()))
        return tuple(saida)

    do_modelo = await _estrutura()
    db.add(MelhorEnvioEnvio(pedido_bling="1", historico=[]))
    await db.flush()
    with pytest.raises(RuntimeError, match="1 envio"):
        await _passo("downgrade")
    await db.rollback()
    await _passo("downgrade")
    await _passo("upgrade")
    depois = await _estrutura()
    for (c1, t1, i1), (c2, t2, i2) in zip(depois, do_modelo, strict=True):
        assert set(c1) ^ set(c2) == set()
        assert set(t1) ^ set(t2) == set()
        assert set(i1) ^ set(i2) == set()
    await db.commit()


async def test_um_envio_vivo_por_pedido(db: AsyncSession):
    db.add(MelhorEnvioEnvio(pedido_bling="77", historico=[]))
    await db.commit()
    db.add(MelhorEnvioEnvio(pedido_bling="77", historico=[]))
    with pytest.raises(Exception, match="uq_melhor_envio_envios_pedido_vivo"):
        await db.commit()
    await db.rollback()
    db.add(
        MelhorEnvioEnvio(
            pedido_bling="77", historico=[], cancelado_em=datetime.now(UTC), status="cancelado"
        )
    )
    await db.commit()
