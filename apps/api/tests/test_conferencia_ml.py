"""Leitor do preço vivo no Mercado Livre (Conferência de preços, 02/11/2026).

O ML é SIMULADO (`_request` falso): nenhuma chamada de verdade.

11/12/2026: o ML recusa o bloco (`GET /items?ids=`) com 403 "ResourceDeprecated"
— o cliente lê um a um (`GET /items/{id}`) e a conta NÃO vira "sem acesso".
"""

from __future__ import annotations

import time
import uuid
from decimal import Decimal
from typing import Any

import httpx
import pytest

from app.models import IntegrationPlatform, ProductLink
from app.services.marketplaces import ml as ml_mod
from app.services.pricing import conferencia_ml
from app.services.pricing.conferencia_leitores import LEITORES, LeituraAnuncio


def _vinculo(mlb: str, variacao: str | None = None, *, tipo: str | None = None) -> ProductLink:
    return ProductLink(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        product_id=uuid.uuid4(),
        integration_id=uuid.uuid4(),
        platform=IntegrationPlatform.ML,
        external_id=mlb,
        variation_id=variacao,
        listing_type=tipo,
    )


def _item(mlb: str, **campos: Any) -> dict[str, Any]:
    return {
        "id": mlb,
        "price": 100,
        "original_price": None,
        "status": "active",
        "variations": [],
        **campos,
    }


# O corpo do 403 medido em produção em 11/12/2026 (o bloco desativado para o app).
BLOCO_DESATIVADO = {
    "error": "ResourceDeprecated",
    "message": "Resource deprecated - client no longer allowed to consume this resource",
    "status": 403,
}
NAO_ACHADO = {"message": "Item not found", "error": "not_found", "status": 404}
RECUSADO = {"message": "forbidden", "error": "forbidden", "status": 403}


class MLFalso(ml_mod.MercadoLivreClient):
    """O cliente de VERDADE com o `_request` falso. O bloco (`GET /items?ids=`)
    devolve os anúncios cadastrados e 404 para os outros; o um a um
    (`GET /items/{id}`), o anúncio ou 404."""

    def __init__(self) -> None:
        super().__init__({"access_token": "tok", "expires_at": int(time.time()) + 3600})
        self.anuncios: dict[str, dict] = {}
        self.chamadas: list[dict[str, Any]] = []
        # Resposta fixa (status) da chamada N (0, 1, ...).
        self.status_da_chamada: dict[int, int] = {}
        self.sem_rede_na_chamada: set[int] = set()
        # O bloco recusado como desativado: True = sempre; ou as idas ao bloco
        # (0 = a primeira) em que o ML recusa.
        self.bloco_desativado: bool | set[int] = False
        self.idas_ao_bloco = 0
        # Um a um: o status do anúncio (sem isto, 200 se cadastrado, senão 404).
        self.status_do_anuncio: dict[str, int] = {}

    def do_bloco(self) -> list[dict[str, Any]]:
        return [c for c in self.chamadas if c["path"] == "/items"]

    def do_um_a_um(self) -> list[str]:
        return [c["path"].removeprefix("/items/") for c in self.chamadas if c["path"] != "/items"]

    async def _request(self, method: str, path: str, *, params=None, json=None):
        n = len(self.chamadas)
        self.chamadas.append({"method": method, "path": path, "params": dict(params or {})})
        req = httpx.Request(method, f"https://ml.falso{path}")
        if n in self.sem_rede_na_chamada:
            raise httpx.ConnectError("sem rede", request=req)
        if n in self.status_da_chamada:
            return httpx.Response(self.status_da_chamada[n], json={"message": "x"}, request=req)
        if path != "/items":
            mlb = path.removeprefix("/items/")
            status = self.status_do_anuncio.get(mlb) or (200 if mlb in self.anuncios else 404)
            if status == 200:
                return httpx.Response(200, json=self.anuncios[mlb], request=req)
            corpo_do_erro = NAO_ACHADO if status == 404 else RECUSADO
            return httpx.Response(status, json=corpo_do_erro, request=req)
        ida, self.idas_ao_bloco = self.idas_ao_bloco, self.idas_ao_bloco + 1
        if self.bloco_desativado is True or (
            isinstance(self.bloco_desativado, set) and ida in self.bloco_desativado
        ):
            return httpx.Response(403, json=BLOCO_DESATIVADO, request=req)
        corpo = []
        for mlb in params["ids"].split(","):
            if mlb in self.anuncios:
                corpo.append({"code": 200, "body": self.anuncios[mlb]})
            else:
                corpo.append(
                    {
                        "code": 404,
                        "body": {"message": f"Item with id {mlb} not found", "error": "not_found"},
                    }
                )
        return httpx.Response(200, json=corpo, request=req)


@pytest.fixture(autouse=True)
def _um_a_um_sem_pausa(monkeypatch):
    """A pausa do um a um (o ritmo de verdade) não serve para nada aqui."""
    monkeypatch.setattr(ml_mod, "UM_A_UM_PAUSA_S", 0)


async def _ler(ml: MLFalso, vinculos: list[ProductLink]) -> dict[uuid.UUID, LeituraAnuncio]:
    return await conferencia_ml.ler_precos_ml(ml, vinculos)


def test_leitor_registrado_para_o_ml():
    assert LEITORES["ml"] is conferencia_ml.ler_precos_ml


@pytest.mark.asyncio
async def test_preco_do_anuncio_sem_variacao_e_status():
    ml = MLFalso()
    ml.anuncios["MLB1"] = _item("MLB1", price=59)
    ml.anuncios["MLB2"] = _item("MLB2", price=99.9, status="paused")
    v1, v2 = _vinculo("MLB1"), _vinculo("MLB2")
    out = await _ler(ml, [v1, v2])
    assert out[v1.id] == LeituraAnuncio(preco=Decimal("59.00"), ativo=True)
    # M-324: pausado sem sub_status não é "só sem estoque".
    assert out[v2.id] == LeituraAnuncio(
        preco=Decimal("99.90"),
        ativo=False,
        sem_estoque=False,
        sem_estoque_porque="status paused, sub_status vazio",
    )
    # Uma chamada só, com os campos que a conferência usa.
    assert ml.chamadas == [
        {
            "method": "GET",
            "path": "/items",
            "params": {"ids": "MLB1,MLB2", "attributes": conferencia_ml.CAMPOS},
        }
    ]


@pytest.mark.asyncio
async def test_preco_da_variacao_do_vinculo_e_variacao_que_sumiu():
    """O envio grava o MESMO preço em todas as variações: vale a do vínculo; se
    ela não existe mais, o preço do anúncio (com o aviso)."""
    ml = MLFalso()
    ml.anuncios["MLB1"] = _item(
        "MLB1",
        price=80,
        variations=[{"id": 111, "price": 80}, {"id": 222, "price": 85}],
    )
    com_var = _vinculo("MLB1", "222")
    sumiu = _vinculo("MLB1", "999")
    out = await _ler(ml, [com_var, sumiu])
    assert out[com_var.id].preco == Decimal("85.00")
    assert out[com_var.id].motivo is None
    assert out[sumiu.id].preco == Decimal("80.00")
    assert out[sumiu.id].motivo == conferencia_ml.MOTIVO_VARIACAO_SUMIU
    # O mesmo anúncio em dois vínculos: lido uma vez.
    assert ml.chamadas[0]["params"]["ids"] == "MLB1"


@pytest.mark.asyncio
async def test_promocao_compara_o_preco_original():
    ml = MLFalso()
    ml.anuncios["MLB1"] = _item("MLB1", price=89, original_price=99)
    ml.anuncios["MLB2"] = _item(
        "MLB2", price=70, original_price=90, variations=[{"id": 5, "price": 70}]
    )
    # original_price igual ao preço: não é promoção.
    ml.anuncios["MLB3"] = _item("MLB3", price=50, original_price=50)
    v1, v2, v3 = _vinculo("MLB1"), _vinculo("MLB2", "5"), _vinculo("MLB3")
    out = await _ler(ml, [v1, v2, v3])
    assert out[v1.id] == LeituraAnuncio(
        preco=Decimal("99.00"),
        preco_promocional=Decimal("89.00"),
        ativo=True,
        motivo="em promoção",
    )
    assert (out[v2.id].preco, out[v2.id].preco_promocional) == (Decimal("90.00"), Decimal("70.00"))
    assert out[v3.id] == LeituraAnuncio(preco=Decimal("50.00"), ativo=True)


@pytest.mark.asyncio
async def test_anuncio_que_nao_voltou_e_sem_preco():
    ml = MLFalso()
    ml.anuncios["MLB2"] = _item("MLB2", price=None)
    sumido, sem_preco, sem_id = _vinculo("MLB1"), _vinculo("MLB2"), _vinculo("  ")
    out = await _ler(ml, [sumido, sem_preco, sem_id])
    assert out[sumido.id] == LeituraAnuncio(preco=None, motivo="anúncio não encontrado")
    assert out[sem_preco.id].preco is None
    assert out[sem_preco.id].motivo == conferencia_ml.MOTIVO_SEM_PRECO
    assert out[sem_id.id].motivo == "anúncio não encontrado"
    assert ml.chamadas[0]["params"]["ids"] == "MLB1,MLB2"


@pytest.mark.parametrize("status", [401, 403])
@pytest.mark.asyncio
async def test_acesso_recusado_levanta(status: int):
    ml = MLFalso()
    ml.status_da_chamada[0] = status
    with pytest.raises(conferencia_ml.AcessoRecusadoError, match=str(status)):
        await _ler(ml, [_vinculo("MLB1")])


@pytest.mark.asyncio
async def test_de_20_em_20_e_erro_num_lote_marca_so_o_lote():
    ml = MLFalso()
    vinculos = [_vinculo(f"MLB{i}") for i in range(45)]
    for v in vinculos:
        ml.anuncios[v.external_id] = _item(v.external_id, price=10)
    ml.status_da_chamada[1] = 500  # o 2º lote (MLB20..MLB39)
    ml.sem_rede_na_chamada.add(2)  # o 3º lote (MLB40..MLB44)
    out = await _ler(ml, vinculos)
    assert [len(c["params"]["ids"].split(",")) for c in ml.chamadas] == [20, 20, 5]
    for i, v in enumerate(vinculos):
        if i < 20:
            assert out[v.id].preco == Decimal("10.00"), i
        else:
            assert out[v.id] == LeituraAnuncio(preco=None, motivo="erro ao ler"), i


@pytest.mark.asyncio
async def test_corpo_invalido_vira_erro_ao_ler():
    class CorpoQuebrado(MLFalso):
        async def _request(self, method, path, *, params=None, json=None):
            self.chamadas.append({"params": params})
            return httpx.Response(
                200, content=b"<html>", request=httpx.Request(method, "https://ml.falso")
            )

    ml = CorpoQuebrado()
    v = _vinculo("MLB1")
    out = await _ler(ml, [v])
    assert out[v.id] == LeituraAnuncio(preco=None, motivo="erro ao ler")


def test_leitura_do_item_sem_status():
    assert conferencia_ml.leitura_do_item({"price": 10}, None) == LeituraAnuncio(
        preco=Decimal("10.00")
    )


@pytest.mark.asyncio
async def test_anuncio_encerrado_ou_moderado_nao_confere():
    """O envio pula sem gravar (ml_item_closed / ml_item_forbidden): o preço
    congelado daria um (!) que nenhum envio corrige."""
    ml = MLFalso()
    ml.anuncios["MLB1"] = _item("MLB1", price=199, status="closed", sub_status=["deleted"])
    ml.anuncios["MLB2"] = _item("MLB2", price=199, status="under_review", sub_status=["forbidden"])
    ml.anuncios["MLB3"] = _item(
        "MLB3", price=199, status="under_review", sub_status=["waiting_for_patch"]
    )
    encerrado, moderado, em_revisao = _vinculo("MLB1"), _vinculo("MLB2"), _vinculo("MLB3")
    out = await _ler(ml, [encerrado, moderado, em_revisao])
    assert out[encerrado.id] == LeituraAnuncio(
        preco=None,
        ativo=False,
        motivo="anúncio encerrado — o envio pula",
        sem_estoque=False,
        sem_estoque_porque="status closed, sub_status deleted",
    )
    assert out[moderado.id] == LeituraAnuncio(
        preco=None,
        ativo=False,
        motivo="removido por moderação — o envio pula",
        sem_estoque=False,
        sem_estoque_porque="status under_review, sub_status forbidden",
    )
    # Em revisão sem moderação o envio grava: confere.
    assert out[em_revisao.id] == LeituraAnuncio(
        preco=Decimal("199.00"),
        ativo=False,
        sem_estoque=False,
        sem_estoque_porque="status under_review, sub_status waiting_for_patch",
    )
    # Os campos do multiget trazem o que a decisão usa.
    campos = ml.chamadas[0]["params"]["attributes"].split(",")
    assert {"status", "sub_status", "listing_type_id"} <= set(campos)
    # sub_status em texto solto também vale.
    solto = {"price": 10, "status": "under_review", "sub_status": "forbidden"}
    assert conferencia_ml.leitura_do_item(solto, None).preco is None


@pytest.mark.asyncio
async def test_tipo_trocado_no_ml_nao_confere_como_no_envio():
    """O resolvedor só põe na célula o vínculo do tipo da conta; se o anúncio
    vivo é de outro tipo, o envio pula (`_conferir_tipo_ml`)."""
    ml = MLFalso()
    ml.anuncios["MLB1"] = _item("MLB1", price=99, listing_type_id="gold_pro")
    # gold_premium é o nome antigo do gold_pro: o mesmo tipo.
    ml.anuncios["MLB2"] = _item("MLB2", price=99, listing_type_id="gold_premium")
    ml.anuncios["MLB3"] = _item("MLB3", price=99, listing_type_id="gold_pro")
    trocado = _vinculo("MLB1", tipo="gold_special")
    mesmo_tipo = _vinculo("MLB2", tipo="gold_pro")
    sem_tipo = _vinculo("MLB3")
    out = await _ler(ml, [trocado, mesmo_tipo, sem_tipo])
    assert out[trocado.id].preco is None
    assert "premium" in out[trocado.id].motivo and "clássico" in out[trocado.id].motivo
    assert out[mesmo_tipo.id].preco == Decimal("99.00")
    # Sem tipo no vínculo não há o que conferir (como o envio sem tipo na conta).
    assert out[sem_tipo.id].preco == Decimal("99.00")


@pytest.mark.asyncio
async def test_pausado_so_por_falta_de_estoque():
    """M-324: fora de `active`, `sem_estoque` True só pausado com o sub_status
    exatamente ["out_of_stock"]; o resto é False. Ativo ou sem status: sem a
    chave (None). Preço, ativo e motivo ficam como eram."""
    ml = MLFalso()
    ml.anuncios["MLB1"] = _item("MLB1", price=59, status="paused", sub_status=["out_of_stock"])
    ml.anuncios["MLB2"] = _item("MLB2", price=59, status="paused", sub_status=[])
    ml.anuncios["MLB3"] = _item("MLB3", price=59, status="paused", sub_status=["paused_by_seller"])
    ml.anuncios["MLB4"] = _item(
        "MLB4", price=59, status="paused", sub_status=["out_of_stock", "paused_by_seller"]
    )
    ml.anuncios["MLB5"] = _item("MLB5", price=59, status="closed", sub_status=["out_of_stock"])
    ml.anuncios["MLB6"] = _item("MLB6", price=59, status="active", sub_status=["out_of_stock"])
    vs = {mlb: _vinculo(mlb) for mlb in ("MLB1", "MLB2", "MLB3", "MLB4", "MLB5", "MLB6")}
    out = await _ler(ml, list(vs.values()))

    assert out[vs["MLB1"].id] == LeituraAnuncio(
        preco=Decimal("59.00"), ativo=False, sem_estoque=True
    )
    for mlb in ("MLB2", "MLB3", "MLB4"):
        leitura = out[vs[mlb].id]
        assert (leitura.preco, leitura.ativo, leitura.motivo) == (Decimal("59.00"), False, None)
        assert leitura.sem_estoque is False, mlb
        assert leitura.sem_estoque_porque.startswith("status paused"), mlb
    encerrado = out[vs["MLB5"].id]
    assert (encerrado.preco, encerrado.ativo) == (None, False)
    assert encerrado.motivo == conferencia_ml.MOTIVO_ENCERRADO
    assert encerrado.sem_estoque is False
    assert out[vs["MLB6"].id] == LeituraAnuncio(preco=Decimal("59.00"), ativo=True)
    # O sub_status já vem no multiget (nenhum campo a mais).
    assert "sub_status" in conferencia_ml.CAMPOS.split(",")
    assert len(ml.chamadas) == 1
    # Sem status: sem a chave.
    assert conferencia_ml.leitura_do_item({"price": 10}, None).sem_estoque is None


# ─────────── 11/12/2026: o bloco recusado como desativado → um a um ───────────


@pytest.mark.asyncio
async def test_bloco_desativado_le_um_a_um_e_a_conta_nao_fica_sem_acesso():
    """Eram 786 células com "o Mercado Livre recusou o acesso da conta (403)":
    o 403 "ResourceDeprecated" do bloco não é a conta — lê um a um."""
    ml = MLFalso()
    ml.bloco_desativado = True
    ml.anuncios["MLB1"] = _item("MLB1", price=59)
    ml.anuncios["MLB2"] = _item(
        "MLB2", price=80, variations=[{"id": 111, "price": 80}, {"id": 222, "price": 85}]
    )
    ml.anuncios["MLB3"] = _item("MLB3", price=89, original_price=99)
    v1, v2, v3 = _vinculo("MLB1"), _vinculo("MLB2", "222"), _vinculo("MLB3")
    out = await _ler(ml, [v1, v2, v3])  # não levanta AcessoRecusadoError
    assert out[v1.id] == LeituraAnuncio(preco=Decimal("59.00"), ativo=True)
    assert out[v2.id] == LeituraAnuncio(preco=Decimal("85.00"), ativo=True)
    assert out[v3.id] == LeituraAnuncio(
        preco=Decimal("99.00"),
        preco_promocional=Decimal("89.00"),
        ativo=True,
        motivo="em promoção",
    )
    # 1 ida ao bloco (recusada) + 1 por anúncio, com os MESMOS campos; só GET.
    assert ml.chamadas == [
        {
            "method": "GET",
            "path": "/items",
            "params": {"ids": "MLB1,MLB2,MLB3", "attributes": conferencia_ml.CAMPOS},
        },
        *[
            {
                "method": "GET",
                "path": f"/items/{mlb}",
                "params": {"attributes": conferencia_ml.CAMPOS},
            }
            for mlb in ("MLB1", "MLB2", "MLB3")
        ],
    ]


@pytest.mark.asyncio
async def test_um_a_um_misto_o_erro_e_so_do_anuncio():
    """200, 404 e 403 num anúncio só: lido, "não encontrado" e "erro ao ler" —
    e a conta segue com acesso."""
    ml = MLFalso()
    ml.bloco_desativado = True
    ml.anuncios["MLB1"] = _item("MLB1", price=59)
    ml.anuncios["MLB3"] = _item("MLB3", price=70)
    ml.status_do_anuncio["MLB3"] = 403
    lido, sumido, recusado = _vinculo("MLB1"), _vinculo("MLB2"), _vinculo("MLB3")
    outro_do_recusado = _vinculo("MLB3", "5")
    out = await _ler(ml, [lido, sumido, recusado, outro_do_recusado])
    assert out[lido.id] == LeituraAnuncio(preco=Decimal("59.00"), ativo=True)
    assert out[sumido.id] == LeituraAnuncio(preco=None, motivo=conferencia_ml.MOTIVO_NAO_ENCONTRADO)
    assert out[recusado.id] == LeituraAnuncio(preco=None, motivo=conferencia_ml.MOTIVO_ERRO_AO_LER)
    assert out[outro_do_recusado.id] == out[recusado.id]
    assert ml.do_um_a_um() == ["MLB1", "MLB2", "MLB3"]


@pytest.mark.parametrize("status", [401, 403])
@pytest.mark.asyncio
async def test_todos_recusados_no_um_a_um_e_a_conta_sem_acesso(status: int):
    ml = MLFalso()
    ml.bloco_desativado = True
    vinculos = [_vinculo(f"MLB{i}") for i in range(3)]
    for v in vinculos:
        ml.anuncios[v.external_id] = _item(v.external_id)
        ml.status_do_anuncio[v.external_id] = status
    with pytest.raises(conferencia_ml.AcessoRecusadoError, match=str(status)):
        await _ler(ml, vinculos)
    assert len(ml.do_um_a_um()) == 3


@pytest.mark.parametrize(
    "corpo",
    [
        b'{"message":"forbidden","error":"forbidden","status":403}',
        b'{"message":"invalid access token","error":"not_found","status":401,"cause":[]}',
        b'{"message":"At least one policy returned UNAUTHORIZED.","code":"PA_UNAUTHORIZED_RESULT"}',
        b"<html><body>403 ERROR - The request could not be satisfied (CloudFront)</body></html>",
        b"",
        b'["forbidden"]',
        b'{"error":{"x":1},"message":null}',
    ],
)
@pytest.mark.asyncio
async def test_403_de_outro_tipo_no_bloco_e_a_conta_sem_acesso_como_sempre(corpo: bytes):
    """Token, permissão, conta ou IP bloqueado (corpo que nem JSON é): continua
    "o Mercado Livre recusou o acesso da conta" e NÃO vai ao um a um."""

    class Recusa(MLFalso):
        async def _request(self, method, path, *, params=None, json=None):
            self.chamadas.append({"method": method, "path": path, "params": dict(params or {})})
            return httpx.Response(
                403, content=corpo, request=httpx.Request(method, f"https://ml.falso{path}")
            )

    ml = Recusa()
    with pytest.raises(conferencia_ml.AcessoRecusadoError, match="403"):
        await _ler(ml, [_vinculo("MLB1"), _vinculo("MLB2")])
    assert [c["path"] for c in ml.chamadas] == ["/items"]


@pytest.mark.asyncio
async def test_recusa_intermitente_so_o_lote_recusado_vai_um_a_um():
    """O medido: a mesma conta responde 200 e, na chamada seguinte, 403."""
    ml = MLFalso()
    ml.bloco_desativado = {1}  # só o 2º lote (MLB20..MLB39)
    vinculos = [_vinculo(f"MLB{i}") for i in range(45)]
    for i, v in enumerate(vinculos):
        ml.anuncios[v.external_id] = _item(v.external_id, price=10 + i)
    out = await _ler(ml, vinculos)
    for i, v in enumerate(vinculos):
        assert out[v.id] == LeituraAnuncio(preco=Decimal(10 + i), ativo=True), i
    assert [len(c["params"]["ids"].split(",")) for c in ml.do_bloco()] == [20, 20, 5]
    assert ml.do_um_a_um() == [f"MLB{i}" for i in range(20, 40)]
    assert len(ml.chamadas) == 3 + 20


@pytest.mark.asyncio
async def test_um_a_um_que_falha_inteiro_sem_recusa_e_erro_ao_ler_so_no_lote():
    """Sem rede (ou 5xx) em todos os anúncios do lote: "erro ao ler" neles, sem
    derrubar a conta — como o bloco que falha."""
    ml = MLFalso()
    ml.bloco_desativado = {0}
    vinculos = [_vinculo(f"MLB{i}") for i in range(22)]
    for v in vinculos:
        ml.anuncios[v.external_id] = _item(v.external_id, price=10)
    ml.sem_rede_na_chamada = set(range(1, 21))  # os 20 do 1º lote, um a um
    out = await _ler(ml, vinculos)
    for i, v in enumerate(vinculos):
        if i < 20:
            assert out[v.id] == LeituraAnuncio(preco=None, motivo="erro ao ler"), i
        else:
            assert out[v.id].preco == Decimal("10.00"), i


@pytest.mark.parametrize(
    ("total", "recusados", "bloco_desativado"),
    [
        # O último lote tem 1 anúncio só, e o ML recusa esse um.
        (21, {"MLB20"}, True),
        # O último lote (5 anúncios) recusado inteiro.
        (25, {f"MLB{i}" for i in range(20, 25)}, True),
        # O 1º lote veio pelo bloco (200); o 2º, um a um, recusado inteiro.
        (22, {"MLB20", "MLB21"}, {1}),
    ],
)
@pytest.mark.asyncio
async def test_lote_recusado_inteiro_depois_que_a_conta_respondeu_e_so_dele(
    total: int, recusados: set[str], bloco_desativado: bool | set[int]
):
    """A recusa de todos os anúncios do lote no um a um é a conta — a não ser
    que a conta já tenha respondido nesta leitura: aí é só daqueles anúncios
    ("erro ao ler") e os já lidos ficam. Antes, um anúncio recusado sozinho no
    último lote levava a conta inteira (e o preço de todos) junto."""
    ml = MLFalso()
    ml.bloco_desativado = bloco_desativado
    vinculos = [_vinculo(f"MLB{i}") for i in range(total)]
    for v in vinculos:
        ml.anuncios[v.external_id] = _item(v.external_id, price=10)
        if v.external_id in recusados:
            ml.status_do_anuncio[v.external_id] = 403
    out = await _ler(ml, vinculos)  # não levanta AcessoRecusadoError
    for v in vinculos:
        if v.external_id in recusados:
            assert out[v.id] == LeituraAnuncio(preco=None, motivo=conferencia_ml.MOTIVO_ERRO_AO_LER)
        else:
            assert out[v.id] == LeituraAnuncio(preco=Decimal("10.00"), ativo=True), v.external_id


@pytest.mark.asyncio
async def test_primeiro_lote_recusado_inteiro_continua_sendo_a_conta():
    """O lote de 20 recusado inteiro logo no começo (a conta ainda não
    respondeu): a conta sem acesso, como antes — mesmo com os anúncios de
    depois que o ML aceitaria."""
    ml = MLFalso()
    ml.bloco_desativado = True
    vinculos = [_vinculo(f"MLB{i}") for i in range(25)]
    for i, v in enumerate(vinculos):
        ml.anuncios[v.external_id] = _item(v.external_id, price=10)
        if i < 20:
            ml.status_do_anuncio[v.external_id] = 403
    with pytest.raises(conferencia_ml.AcessoRecusadoError, match="403"):
        await _ler(ml, vinculos)
    assert len(ml.do_um_a_um()) == 20


@pytest.mark.parametrize("status", [401, 403])
@pytest.mark.asyncio
async def test_bloco_recusado_de_verdade_no_meio_continua_sendo_a_conta(status: int):
    """A conta já respondeu (1º lote) e o ML passa a recusar o BLOCO com uma
    recusa que NÃO é "desativado" (token revogado, conta ou IP bloqueado no
    meio da leitura): é a conta, como sempre — a folga do "já respondeu" vale
    só para a recusa que veio do um a um."""
    ml = MLFalso()
    vinculos = [_vinculo(f"MLB{i}") for i in range(25)]
    for v in vinculos:
        ml.anuncios[v.external_id] = _item(v.external_id, price=10)
    ml.status_da_chamada[1] = status  # o bloco do 2º lote
    with pytest.raises(conferencia_ml.AcessoRecusadoError, match=str(status)):
        await _ler(ml, vinculos)
    assert [c["path"] for c in ml.chamadas] == ["/items", "/items"]  # sem um a um


@pytest.mark.asyncio
async def test_lote_que_falhou_sem_resposta_nao_conta_como_a_conta_respondeu():
    """O 1º lote sem rede (ninguém respondeu) não prova que a conta tem acesso:
    o 2º recusado inteiro continua sendo a conta."""
    ml = MLFalso()
    ml.bloco_desativado = True
    vinculos = [_vinculo(f"MLB{i}") for i in range(22)]
    for v in vinculos:
        ml.anuncios[v.external_id] = _item(v.external_id, price=10)
    ml.sem_rede_na_chamada = set(range(1, 21))  # os 20 do 1º lote, um a um
    ml.status_do_anuncio.update({"MLB20": 403, "MLB21": 403})
    with pytest.raises(conferencia_ml.AcessoRecusadoError, match="403"):
        await _ler(ml, vinculos)


# ───────────── 12/12/2026: a conta que perde o acesso no meio da leitura ─────────────


@pytest.mark.asyncio
async def test_dois_lotes_seguidos_recusados_inteiros_e_a_conta():
    """A conta respondeu no 1º lote e perdeu o acesso: o 2º lote recusado
    inteiro ainda pode ser só daqueles anúncios, mas o 3º seguido é a conta —
    levanta, em vez de chamar o resto anúncio por anúncio (eram 100 chamadas e
    a conta "conferida" com "erro ao ler" em 80)."""
    ml = MLFalso()
    ml.bloco_desativado = True
    vinculos = [_vinculo(f"MLB{i}") for i in range(100)]
    for i, v in enumerate(vinculos):
        ml.anuncios[v.external_id] = _item(v.external_id, price=10)
        if i >= 20:
            ml.status_do_anuncio[v.external_id] = 403
    with pytest.raises(conferencia_ml.AcessoRecusadoError, match="403"):
        await _ler(ml, vinculos)
    assert len(ml.do_um_a_um()) == 60  # 3 lotes, e não os 100


@pytest.mark.asyncio
async def test_lote_recusado_entre_lotes_bons_continua_so_dele():
    """Um lote recusado inteiro entre lotes que respondem não é a conta (só
    dois SEGUIDOS são)."""
    ml = MLFalso()
    ml.bloco_desativado = True
    vinculos = [_vinculo(f"MLB{i}") for i in range(61)]
    for i, v in enumerate(vinculos):
        ml.anuncios[v.external_id] = _item(v.external_id, price=10)
        if 20 <= i < 40 or i == 60:
            ml.status_do_anuncio[v.external_id] = 403
    out = await _ler(ml, vinculos)  # não levanta
    for i, v in enumerate(vinculos):
        esperado = (
            LeituraAnuncio(preco=None, motivo=conferencia_ml.MOTIVO_ERRO_AO_LER)
            if 20 <= i < 40 or i == 60
            else LeituraAnuncio(preco=Decimal("10.00"), ativo=True)
        )
        assert out[v.id] == esperado, i


@pytest.mark.asyncio
async def test_401_no_um_a_um_depois_que_a_conta_respondeu_e_a_conta():
    """O 401 que voltou depois de o cliente renovar o token não é de um anúncio:
    é a conta, mesmo que ela já tenha respondido (a folga é só do 403)."""
    ml = MLFalso()
    ml.bloco_desativado = True
    vinculos = [_vinculo(f"MLB{i}") for i in range(21)]
    for v in vinculos:
        ml.anuncios[v.external_id] = _item(v.external_id, price=10)
    ml.status_do_anuncio["MLB20"] = 401
    with pytest.raises(conferencia_ml.AcessoRecusadoError, match="401"):
        await _ler(ml, vinculos)
