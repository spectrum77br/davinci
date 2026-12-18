"""M-1008 (Prévia 177, Fase 1, item 4): a nota lê o comprador e o endereço que o DaVinci guarda
(o ERP próprio, pela venda achada pelo número da plataforma) e, até a troca, só compara.

- BLING_API_BASE vazio (hoje): a planilha sai IGUAL, byte a byte, sem esperar o ERP; a comparação
  roda depois, em segundo plano, e a diferença vai ao log "nf_destinatario_divergente" com o nome
  dos campos, sem valores.
- BLING_API_BASE preenchido (a troca): o DaVinci vem primeiro, em dois blocos inteiros (comprador;
  endereço). O bloco que o DaVinci não tem fica com o get_order e a bling_orders.
- ERP fora, lento, recusando ou mandando lixo: a nota sai como hoje, sem atraso além de 5 s.
- A venda só vale com a plataforma do pedido (o mesmo número em outra plataforma não entra).

Nomes, documentos e endereços são inventados.
"""

from __future__ import annotations

import asyncio
import csv
import io
import time
import uuid
from datetime import UTC, datetime
from urllib.parse import urlsplit

import httpx
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs

from app.config import get_settings
from app.models import BlingOrder, NfFaturador, StoreInfo, User, UserRole, UserStatus
from app.services import nf_emissao_gerar as g
from app.services import pedidos_consulta
from app.services.nf_emissao_gerar import _comprador_davinci as comprador_davinci_de_verdade
from app.services.nf_relatorio import COLUNAS

LOJA = "940101"
ERP_LIGADO = "http://erp:8765/api/erp-local/bling/v3"
DOC_BLING, DOC_DV = "11122233396", "52998224725"


@pytest.fixture(autouse=True)
def _a_leitura_de_verdade(monkeypatch: pytest.MonkeyPatch) -> None:
    """O conftest troca a leitura por vazio; aqui vale a de verdade (o ERP é o transporte)."""
    monkeypatch.setattr(g, "_comprador_davinci", comprador_davinci_de_verdade)
    monkeypatch.setattr(get_settings(), "nf_duimp_so_produto", False)


@pytest_asyncio.fixture
async def admin(db: AsyncSession) -> User:
    email = f"adm-{uuid.uuid4().hex[:6]}@davinci-test.com"
    u = User(open_id=f"email:{email}", email=email, role=UserRole.ADMIN, status=UserStatus.ACTIVE)
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


class _BlingFalso:
    """O get_order do Bling: comprador e etiqueta inventados."""

    def __init__(self) -> None:
        self.chamadas: list[int] = []

    async def get_order(self, bling_id: int) -> dict:
        self.chamadas.append(bling_id)
        return {
            "contato": {"nome": "Comprador Bling", "numeroDocumento": DOC_BLING, "tipoPessoa": "F"},
            "transporte": {
                "etiqueta": {
                    "nome": "Recebedor Bling",
                    "endereco": "Rua do Bling",
                    "numero": "11",
                    "complemento": "Casa 2",
                    "bairro": "Bairro Bling",
                    "municipio": "Campinas",
                    "uf": "SP",
                    "cep": "13010-000",
                }
            },
        }


async def _async(v: object) -> object:
    return v


async def _comparacao_de_hoje() -> None:
    """Espera a comparação que a montagem deixou rodando em segundo plano (chave desligada)."""
    pendentes = list(g._EM_SEGUNDO_PLANO)
    if pendentes:
        await asyncio.gather(*pendentes)


async def _pedido(db: AsyncSession, admin: User, numero: str, numeroloja: str) -> None:
    fat = NfFaturador(
        nome=f"bling {numero}", modo="bling", nf_cheia=True, sku_fonte="principal",
        nome_fonte="produto",
    )
    db.add(fat)
    await db.flush()
    db.add(StoreInfo(user_id=admin.id, platform="shopee", account_name=f"c{numero}",
                     bling_store_id=f"{LOJA}{numero[-1]}", nf_faturador_id=fat.id))
    db.add(BlingOrder(
        numero=numero, bling_id=int(numero), numeroloja=numeroloja,
        data=datetime(2026, 12, 17, tzinfo=UTC), loja=f"{LOJA}{numero[-1]}", situacao="15",
        item_index=0, item_codigo="demo.aparelho", item_descricao="Aparelho", item_quantidade=1,
        itemvalor=100, nome_destinatario="Comprador Copia", documento_destinatario=DOC_BLING,
        cep_destino="13010000", endereco_destino="Rua da Copia", numero_destino="5",
        bairro_destino="Centro", cidade_destino="Campinas", uf_destino="SP",
    ))
    await db.commit()


def _venda(**trocas: object) -> dict:
    venda = {
        "state": "found",
        "channel": "shopee",
        "store": "loja-x",
        "ready": True,
        "manual": False,
        "missing": [],
        "buyer": {"name": "Comprador DaVinci", "document": DOC_DV},
        "recipient": {
            "name": "Recebedor DaVinci",
            "street": "Avenida DaVinci",
            "number": "200",
            "complement": "",
            "district": "Vila DaVinci",
            "city": "Sorocaba",
            "state": "SP",
            "postal_code": "18010000",
            "phone": "15999990000",
        },
    }
    venda.update(trocas)
    return venda


def _erp_responde(vendas: dict, chamadas: list | None = None) -> httpx.MockTransport:
    def responder(request: httpx.Request) -> httpx.Response:
        import json

        corpo = json.loads(request.content)
        if chamadas is not None:
            chamadas.append(corpo["numbers"])
        return httpx.Response(
            200,
            json={"sales": {n: vendas.get(n, {"state": "not_found"}) for n in corpo["numbers"]}},
        )

    return httpx.MockTransport(responder)


def _linhas(csv_bytes: bytes) -> list[list[str]]:
    return list(csv.reader(io.StringIO(csv_bytes.decode("utf-8-sig")), delimiter=";"))


def _col(linha: list[str], nome: str) -> str:
    return linha[COLUNAS.index(nome)]


async def _planilha(db, monkeypatch, transporte) -> bytes:
    monkeypatch.setattr(pedidos_consulta, "_TRANSPORTE_ERP", transporte)
    res = await g.gerar_planilha(db, ["7101", "7102"])
    assert res.pedidos_ok == ["7101", "7102"], res.pulados
    return res.csv


@pytest.mark.asyncio
async def test_hoje_a_planilha_sai_igual_e_a_diferenca_so_vai_ao_log(db, admin, monkeypatch):
    await _pedido(db, admin, "7101", "S7101")
    await _pedido(db, admin, "7102", "S7102")
    bling = _BlingFalso()
    monkeypatch.setattr(g, "_bling_client_opt", lambda _s: _async(bling))
    assert not get_settings().bling_api_base

    sem_davinci = await _planilha(db, monkeypatch, _erp_responde({}))
    await _comparacao_de_hoje()
    with capture_logs() as logs:
        com_davinci = await _planilha(
            db, monkeypatch, _erp_responde({"S7101": _venda(), "S7102": _venda()})
        )
        await _comparacao_de_hoje()
    assert com_davinci == sem_davinci, "com a chave desligada a nota sai igual"
    linha = _linhas(com_davinci)[1]
    assert _col(linha, "Nome Comprador") == "Comprador Bling"
    assert _col(linha, "Endereço Entrega") == "Rua do Bling"
    divergentes = [e for e in logs if e["event"] == "nf_destinatario_divergente"]
    assert [e["numero"] for e in divergentes] == ["7101", "7102"]
    assert set(divergentes[0]["campos"]) == {
        "documento", "nome_destinatario", "endereco_destino", "numero_destino",
        "complemento_destino", "bairro_destino", "cidade_destino", "cep_destino",
    }
    # Só o nome dos campos e o número do pedido: nenhum CPF, nome ou endereço no log.
    texto = repr(logs)
    for valor in ("Comprador DaVinci", DOC_DV, "Avenida DaVinci", "18010000", "Sorocaba"):
        assert valor not in texto
    resumo = next(e for e in logs if e["event"] == "nf_comprador_davinci")
    assert resumo["com_comprador"] == 2 and resumo["com_endereco"] == 2


@pytest.mark.asyncio
async def test_hoje_o_davinci_igual_ao_bling_nao_vira_divergencia(db, admin, monkeypatch):
    await _pedido(db, admin, "7101", "S7101")
    await _pedido(db, admin, "7102", "S7102")
    monkeypatch.setattr(g, "_bling_client_opt", lambda _s: _async(_BlingFalso()))
    igual = _venda(
        buyer={"name": "COMPRADOR  BLING", "document": "111.222.333-96"},
        recipient={
            "street": "Rua do Bling", "number": "11", "complement": "Casa 2",
            "district": "Bairro Bling", "city": "Campinas", "state": "SP",
            "postal_code": "13010000",
        },
    )
    with capture_logs() as logs:
        await _planilha(db, monkeypatch, _erp_responde({"S7101": igual}))
        await _comparacao_de_hoje()
    assert not [e for e in logs if e["event"] == "nf_destinatario_divergente"]
    assert next(e for e in logs if e["event"] == "nf_comprador_davinci")["com_comprador"] == 1


@pytest.mark.asyncio
async def test_com_a_troca_o_davinci_vem_primeiro_por_bloco(db, admin, monkeypatch):
    await _pedido(db, admin, "7101", "S7101")
    await _pedido(db, admin, "7102", "S7102")
    monkeypatch.setattr(g, "_bling_client_opt", lambda _s: _async(_BlingFalso()))
    monkeypatch.setattr(get_settings(), "bling_api_base", ERP_LIGADO)
    so_comprador = _venda(recipient={**_venda()["recipient"], "street": "Av. D*****"})
    so_endereco = _venda(buyer={"name": "Empresa DaVinci", "document": "1234567890"})
    linhas = _linhas(await _planilha(
        db, monkeypatch, _erp_responde({"S7101": so_comprador, "S7102": so_endereco})
    ))
    um = next(r for r in linhas[1:] if _col(r, "Número pedido") == "7101")
    dois = next(r for r in linhas[1:] if _col(r, "Número pedido") == "7102")
    # 7101: o comprador do DaVinci; o endereço escondido pela loja não entra: fica o do Bling.
    assert _col(um, "Nome Comprador") == "Comprador DaVinci"
    assert _col(um, "CPF/CNPJ Comprador") == DOC_DV
    assert _col(um, "Endereço Entrega") == "Rua do Bling"
    assert _col(um, "Complemento Entrega") == "Casa 2"
    # 7102: documento de 10 números não é comprador; o endereço do DaVinci vem inteiro, até o
    # complemento vazio (nunca mistura o complemento do Bling com a rua do DaVinci).
    assert _col(dois, "Nome Comprador") == "Comprador Bling"
    assert _col(dois, "CPF/CNPJ Comprador") == DOC_BLING
    assert _col(dois, "Endereço Entrega") == "Avenida DaVinci"
    assert _col(dois, "Número Entrega") == "200"
    assert _col(dois, "Complemento Entrega") == ""
    assert _col(dois, "Bairro Entrega") == "Vila DaVinci"
    assert _col(dois, "Cidade Entrega") == "Sorocaba"
    assert _col(dois, "CEP Entrega") == "18010000"


@pytest.mark.asyncio
async def test_com_a_troca_o_tipo_de_pessoa_vem_do_documento(monkeypatch):
    monkeypatch.setattr(get_settings(), "bling_api_base", ERP_LIGADO)
    base = {"numero": "1", "data": None, "documento": DOC_BLING, "tipo_pessoa": "F"}
    cnpj = g._blocos_do_davinci(
        _venda(buyer={"name": "Empresa", "document": "11.222.333/0001-81"}), "shopee"
    )
    info = await g._montar_info(None, dict(base), None, cnpj)
    assert (info.documento, info.tipo_pessoa) == ("11222333000181", "J")
    cpf = g._blocos_do_davinci(_venda(), "shopee")
    info = await g._montar_info(None, dict(base), None, cpf)
    assert (info.documento, info.tipo_pessoa) == (DOC_DV, "F")


def test_o_que_nao_entra_da_leitura_do_davinci():
    def blocos(venda, plataforma="shopee"):
        return g._blocos_do_davinci(venda, plataforma)

    assert blocos(_venda()).keys() == {"comprador", "endereco"}
    assert blocos(_venda(), " Shopee ").keys() == {"comprador", "endereco"}
    assert blocos(_venda(ready=False)) == {}
    assert blocos({"state": "ambiguous", "accounts": 2}) == {}
    assert blocos({"state": "not_found"}) == {}
    assert blocos("lixo") == {}
    # O mesmo número numa venda de outra plataforma (ou sem canal, ou pedido sem plataforma).
    assert blocos(_venda(channel="ml")) == {}
    assert blocos(_venda(channel=None)) == {}
    assert blocos(_venda(), None) == {}
    assert blocos(_venda(buyer={"name": "Jo** Si***", "document": DOC_DV})).keys() == {"endereco"}
    assert blocos(_venda(buyer={"name": "", "document": DOC_DV})).keys() == {"endereco"}
    sem_cep = _venda(recipient={**_venda()["recipient"], "postal_code": ""})
    assert blocos(sem_cep).keys() == {"comprador"}
    curto = _venda(recipient={**_venda()["recipient"], "district": "X", "postal_code": "18010-000"})
    endereco = blocos(curto)["endereco"]
    assert endereco["bairro_destino"] == g.BAIRRO_SEM_NOME and endereco["cep_destino"] == "18010000"


@pytest.mark.asyncio
@pytest.mark.parametrize("como", ["fora", "503", "recusa", "lixo", "lento"])
async def test_erp_com_problema_a_nota_sai_como_hoje(db, admin, monkeypatch, como):
    await _pedido(db, admin, "7101", "S7101")
    await _pedido(db, admin, "7102", "S7102")
    monkeypatch.setattr(g, "_bling_client_opt", lambda _s: _async(_BlingFalso()))
    monkeypatch.setattr(get_settings(), "bling_api_base", ERP_LIGADO)
    monkeypatch.setattr(g, "_TEMPO_COMPRADOR", 0.3)
    hoje = await _planilha(db, monkeypatch, _erp_responde({}))

    async def lento(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(3)
        return httpx.Response(200, json={"sales": {"S7101": _venda()}})

    def resposta(request: httpx.Request) -> httpx.Response:
        if como == "fora":
            raise httpx.ConnectError("sem rede", request=request)
        if como == "503":
            return httpx.Response(503, json={"code": "x"})
        if como == "recusa":
            return httpx.Response(409, json={"code": "consulta", "message": "Modo consulta"})
        return httpx.Response(200, text="<html>não é json</html>")

    transporte = httpx.MockTransport(lento if como == "lento" else resposta)
    inicio = time.monotonic()
    with capture_logs() as logs:
        csv_bytes = await _planilha(db, monkeypatch, transporte)
    assert time.monotonic() - inicio < 2.5, "o tempo máximo da leitura segura a nota"
    assert csv_bytes == hoje
    assert [e for e in logs if e["event"] == "nf_comprador_davinci_fora"]


@pytest.mark.asyncio
async def test_mais_de_200_pedidos_vao_em_chamadas_de_200():
    chamadas: list[list[str]] = []
    from unittest.mock import patch

    pedidos = [(f"N{n}", "shopee") for n in range(450)] + [("N7", "SHOPEE"), ("", "x"), (None, "x")]
    transporte = _erp_responde({"N7": _venda()}, chamadas)
    with patch.object(pedidos_consulta, "_TRANSPORTE_ERP", transporte):
        lidos = await comprador_davinci_de_verdade(pedidos)
    assert [len(c) for c in chamadas] == [200, 200, 50]
    assert set(lidos) == {("N7", "shopee")}
    assert lidos[("N7", "shopee")].keys() == {"comprador", "endereco"}
    assert await comprador_davinci_de_verdade([("", "shopee"), (None, None)]) == {}


@pytest.mark.asyncio
async def test_com_a_troca_a_correcao_feita_no_erp_vale_de_ponta_a_ponta(
    db, admin, monkeypatch, tmp_path
):
    """O ERP de verdade (base SQLite temporária) atrás do portão, como na produção: a venda S7101
    com a leitura da loja e a correção feita na janela; a S7102 sem leitura (fica o Bling)."""
    import importlib.util
    from pathlib import Path

    from app.erp_local import recipient_capture
    from app.erp_local.api import create_app

    spec = importlib.util.spec_from_file_location(
        "exemplo_m1008",
        Path(__file__).resolve().parents[1] / "erp_local_tests" / "test_store_sales_lista.py",
    )
    exemplo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(exemplo)

    monkeypatch.setenv("ERP_ALLOWED_HOSTS", urlsplit(get_settings().erp_interno_url).hostname or "")
    monkeypatch.setenv("ERP_TRUST_PROXY", "1")
    monkeypatch.setenv("ERP_CONSULTA", "1")
    app = create_app(tmp_path / "erp.sqlite3")
    erp = app.state.erp
    erp.command("seed", "demo.seed", {})
    exemplo.account(erp, "shopee", "loja-x", "loja x")
    exemplo.sale(erp, "shopee", "loja-x", "S7101", "READY_TO_SHIP", [("demo.aparelho", 1)])
    exemplo.sale(erp, "shopee", "loja-x", "S7102", "READY_TO_SHIP", [("demo.aparelho", 1)])
    exemplo.buyer(erp, "shopee", "loja-x", "S7101", "Comprador da Loja", "01310100")
    recipient_capture.correct(
        erp, "shopee", "loja-x", "S7101", {"buyer": {"name": "Comprador Corrigido"}}, "Marco"
    )

    await _pedido(db, admin, "7101", "S7101")
    await _pedido(db, admin, "7102", "S7102")
    monkeypatch.setattr(g, "_bling_client_opt", lambda _s: _async(_BlingFalso()))
    hoje = await _planilha(db, monkeypatch, httpx.ASGITransport(app=app))
    linha_hoje = next(r for r in _linhas(hoje)[1:] if _col(r, "Número pedido") == "7101")
    assert _col(linha_hoje, "Nome Comprador") == "Comprador Bling"

    monkeypatch.setattr(get_settings(), "bling_api_base", ERP_LIGADO)
    linhas = _linhas(await _planilha(db, monkeypatch, httpx.ASGITransport(app=app)))
    um = next(r for r in linhas[1:] if _col(r, "Número pedido") == "7101")
    dois = next(r for r in linhas[1:] if _col(r, "Número pedido") == "7102")
    assert _col(um, "Nome Comprador") == "Comprador Corrigido"
    assert _col(um, "CPF/CNPJ Comprador") == "12345678909"
    assert _col(um, "Endereço Entrega") == "Rua Augusta"
    assert _col(um, "CEP Entrega") == "01310100"
    assert _col(dois, "Nome Comprador") == "Comprador Bling"
    assert _col(dois, "Endereço Entrega") == "Rua do Bling"


@pytest.mark.asyncio
async def test_hoje_a_nota_nao_espera_o_erp(db, admin, monkeypatch):
    """Chave desligada e ERP lento (3 s, dentro dos 5 s): a planilha sai na hora, igual; a
    comparação termina depois, em segundo plano, e só então vai ao log."""
    await _pedido(db, admin, "7101", "S7101")
    await _pedido(db, admin, "7102", "S7102")
    monkeypatch.setattr(g, "_bling_client_opt", lambda _s: _async(_BlingFalso()))
    hoje = await _planilha(db, monkeypatch, _erp_responde({}))
    await _comparacao_de_hoje()

    async def lento(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(3)
        return httpx.Response(200, json={"sales": {"S7101": _venda(), "S7102": _venda()}})

    with capture_logs() as logs:
        inicio = time.monotonic()
        csv_bytes = await _planilha(db, monkeypatch, httpx.MockTransport(lento))
        demorou = time.monotonic() - inicio
        assert not [e for e in logs if e["event"] == "nf_destinatario_divergente"]
        await _comparacao_de_hoje()
    assert demorou < 1.5, "a nota não espera a comparação"
    assert csv_bytes == hoje
    assert len([e for e in logs if e["event"] == "nf_destinatario_divergente"]) == 2


@pytest.mark.asyncio
async def test_com_a_troca_a_venda_de_outra_plataforma_nao_entra(db, admin, monkeypatch):
    """O pedido é da Shopee e o ERP acha o mesmo número numa venda do Mercado Livre: a nota fica
    com o Bling, como hoje."""
    await _pedido(db, admin, "7101", "S7101")
    await _pedido(db, admin, "7102", "S7102")
    monkeypatch.setattr(g, "_bling_client_opt", lambda _s: _async(_BlingFalso()))
    hoje = await _planilha(db, monkeypatch, _erp_responde({}))
    await _comparacao_de_hoje()
    monkeypatch.setattr(get_settings(), "bling_api_base", ERP_LIGADO)
    do_ml = {"S7101": _venda(channel="ml"), "S7102": _venda(channel="ml")}
    outra = await _planilha(db, monkeypatch, _erp_responde(do_ml))
    assert outra == hoje
