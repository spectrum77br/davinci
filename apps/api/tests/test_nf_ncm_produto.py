"""M-278 (02/12/2026): "NCM do produto" no faturador (NF › Cadastros › Faturador).

Pedido do dono: "Como o faturador usa essas duas informações [DUIMP e NCM], eles devem buscar essas
informações dentro do produto." Só o NCM; liga faturador por faturador, com o ok do contador.

Cobre a lista TESTES do pedido:
- vazio e "importacao" IGUAIS A HOJE: as linhas da nota (NfLinha) são as do motor com o item sem
  NCM (o de antes), a planilha sai igual, nenhum header novo, o comando ao robô leva o NCM padrão, e
  o NCM do produto nem é lido;
- "produto": com NCM (8517.13.00), sem NCM (o padrão + aviso) e sem padrão (vazio + aviso); a tag
  (dg053.sp = dg053.ci); o kit com e sem NCM próprio (nunca o da peça); o código fixo do faturador
  (a001: o NCM é o do produto vendido); duas linhas com NCM diferentes; os avisos (planilha,
  Enfileirar), sem travar;
- "produto" aceito e outros 422; faturador novo nasce em "NCM padrão (fixo)";
- a conferência: Excel A–Z dos ativos (simples e kits), "—" no vazio, Igual/Diferente/Sem NCM no
  produto pelos números; não grava; 403 para quem não é administrador; 404.
O exemplo do pedido: dg053.sp sai 8517.13.00; o eletro sem NCM e o kit dg115.sp+a003.sp+a004.sp
saem 4202.12.10 com o aviso. Só dados FALSOS; nenhuma rede, nenhuma nota de verdade.
"""

from __future__ import annotations

import base64
import csv
import io
import json
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import AsyncClient
from openpyxl import load_workbook
from sqlalchemy import delete, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs

from app.config import get_settings
from app.models import (
    BlingOrder,
    NfCommand,
    NfFaturador,
    NfFaturamento,
    Product,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    ProdutoRegra,
    StoreInfo,
    User,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.services import nf_emissao, nf_emissao_gerar, nf_ncm
from app.services.nf_emissao import ItemPedido
from app.services.nf_recuperar import run_recuperar_nf
from app.services.nf_relatorio import COLUNAS

pytestmark = pytest.mark.asyncio

TAGS = (".cd", ".ci", ".pi", ".ra", ".sa", ".sp")
PADRAO = "4202.12.10"
_TOKEN = "nf-agent-test-token-m278"  # noqa: S105 — token falso do teste
_TODAS = ["shopee", "tiktok", "temu", "ml", "amazon"]
_SEM_NCM = "uaf001m1.110 sem NCM no produto: saiu com o NCM padrão."
_KIT_SEM = "dg115.sp+a003.sp+a004.sp sem NCM no produto: saiu com o NCM padrão."


@pytest_asyncio.fixture
async def cena(db: AsyncSession, make_user):
    """Tags de envio, o NCM de alguns produtos (produto_regras) e um faturador por loja."""
    admin = await make_user(role=UserRole.ADMIN)
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tag)
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=t) for t in TAGS)
    db.add_all(
        [
            ProdutoRegra(sku_base="dg053", ncm="85171300"),  # o exemplo do pedido
            ProdutoRegra(sku_base="b001.20", ncm="39232110"),  # outro NCM (duas linhas)
            ProdutoRegra(sku_base="a001", ncm="99999999"),  # o código fixo: nunca vale
            ProdutoRegra(sku_base="dg115", ncm="85171231"),  # a peça: nunca vale no kit
            ProdutoRegra(sku_base="dg120+a003", ncm="85176299"),  # kit com NCM próprio
            ProdutoRegra(sku_base="b002", ncm="42021210"),  # igual ao padrão (conferência)
            ProdutoRegra(sku_base="dg200", duimp_padrao="duimp x"),  # registro sem NCM
        ]
    )
    fats = {
        "padrao": NfFaturador(nome="bling avulso", modo="bling", nf_cheia=True,
                              sku_fonte="principal", nome_fonte="produto", ncm=PADRAO),
        "importacao": NfFaturador(nome="bling importacao", modo="bling", nf_cheia=True,
                                  sku_fonte="principal", nome_fonte="produto", ncm=PADRAO,
                                  ncm_fonte="importacao"),
        "produto": NfFaturador(nome="bling produto", modo="bling", nf_cheia=True,
                               sku_fonte="principal", nome_fonte="produto", ncm=PADRAO,
                               ncm_fonte="produto", ads_power="perfil-P", usuario="user-p"),
        "fixo": NfFaturador(nome="bling exclusivo", modo="bling", nf_cheia=False,
                            percentual="0.1", sku_fonte="a001", nome_fonte="embalagem",
                            ncm=PADRAO, ncm_fonte="produto"),
        "sem_padrao": NfFaturador(nome="upseller 2%", modo="upseller", nf_cheia=False,
                                  percentual="2", ncm=None, ncm_fonte="produto"),
        # sem padrão e sem a escolha: a linha fica sem NCM, como hoje (nunca o do produto)
        "vazio": NfFaturador(nome="bling sem ncm", modo="bling", nf_cheia=True,
                             sku_fonte="principal", nome_fonte="produto", ncm=None),
    }
    db.add_all(fats.values())
    await db.flush()
    lojas = {}
    for i, (chave, f) in enumerate(fats.items()):
        lojas[chave] = str(978000 + i)
        db.add(StoreInfo(user_id=admin.id, platform="amazon", account_name=f"l-{chave}",
                         bling_store_id=lojas[chave], nf_faturador_id=f.id))
    await db.commit()
    return SimpleNamespace(admin=admin, fats=fats, lojas=lojas)


async def _pedido(db: AsyncSession, numero: str, loja: str, skus: list[str]) -> None:
    for i, sku in enumerate(skus):
        db.add(
            BlingOrder(
                numero=numero,
                data=datetime(2026, 12, 2, tzinfo=UTC),
                loja=loja,
                situacao="15",
                item_index=i,
                item_codigo=sku,
                item_descricao=f"Produto {sku}",
                item_quantidade=1,
                itemvalor=100 + i,
                nome_destinatario="Cleso Menezes",
                cep_destino="30570050",
                endereco_destino="Rua Emídio Beruto",
                numero_destino="30",
                bairro_destino="Cinquentenário",
                cidade_destino="Belo Horizonte",
                uf_destino="MG",
            )
        )
    await db.commit()


async def _montar(db: AsyncSession, numeros: list[str]) -> dict:
    montados, pulados, _ = await nf_emissao_gerar._montar_pedidos(db, numeros)
    assert pulados == []
    return {m.numero: m for m in montados}


def _linhas_de_hoje(f: NfFaturador, skus: list[str]) -> list:
    """O motor como era: o item sem NCM e a regra sem `ncm_fonte`."""
    antiga = SimpleNamespace(nf_cheia=f.nf_cheia, percentual=f.percentual,
                             sku_fonte=f.sku_fonte, nome_fonte=f.nome_fonte, ncm=f.ncm)
    return nf_emissao.transformar_pedido(
        antiga,
        [ItemPedido(sku=s, nome=f"Produto {s}", quantidade=1,
                    valor_unitario=Decimal(100 + i), ncm=None) for i, s in enumerate(skus)],
    )


def _csv(conteudo: bytes) -> list[list[str]]:
    return list(csv.reader(io.StringIO(conteudo.decode("utf-8-sig")), delimiter=";"))


# ================================================================ desligado = igual a hoje


async def test_vazio_e_importacao_iguais_a_hoje_sem_ler_o_ncm_do_produto(
    db: AsyncSession, client: AsyncClient, cena, auth_as: Callable[[User | None], None],
    monkeypatch: pytest.MonkeyPatch,
):
    async def _nao_le(*_a, **_k):
        raise AssertionError("sem 'produto' o NCM do produto não é lido")

    monkeypatch.setattr(nf_ncm, "ncm_por_sku", _nao_le)
    auth_as(cena.admin)
    skus = ["dg053.sp", "uaf001m1.110", "dg115.sp+a003.sp+a004.sp"]
    await _pedido(db, "978101", cena.lojas["padrao"], skus)
    await _pedido(db, "978102", cena.lojas["importacao"], skus)

    m = await _montar(db, ["978101", "978102"])
    for numero, chave in (("978101", "padrao"), ("978102", "importacao")):
        assert m[numero].linhas == _linhas_de_hoje(cena.fats[chave], skus), chave
        assert [ln.ncm for ln in m[numero].linhas] == [PADRAO] * 3  # o do produto não entra
        assert m[numero].avisos == []

    # A planilha e os headers: os de sempre (nenhum aviso).
    r = await client.post("/api/nf-cadastro/faturamento/gerar-planilha",
                          json={"numeros": ["978101", "978102"]})
    assert r.status_code == 200, r.text
    assert "x-pedidos-avisos" not in r.headers
    assert "x-pedidos-avisos-detalhe" not in r.headers
    assert r.headers["access-control-expose-headers"] == (
        "Content-Disposition, X-Pedidos-Ok, X-Pedidos-Pulados, X-Pedidos-Pulados-Detalhe"
    )
    assert _csv(r.content)[0] == COLUNAS  # a planilha não ganha coluna

    # O comando ao robô: a mesma planilha e o NCM padrão do faturador, como hoje.
    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    r = await client.post("/api/nf-cadastro/faturamento/enfileirar", json={"numeros": ["978101"]})
    assert r.status_code == 200, r.text
    assert r.json()["avisos"] == [] and r.json()["pulados"] == []
    r = await client.post("/api/nf-cadastro/agent/lease", json={"limit": 5, "plataformas": _TODAS},
                          headers={"X-Agent-Token": _TOKEN})
    (cmd,) = r.json()["commands"]
    assert cmd["ncm"] == PADRAO
    planilha = (await nf_emissao_gerar.gerar_planilha(db, ["978101"])).csv
    assert base64.b64decode(cmd["planilha_b64"]) == planilha


# ================================================================ "NCM do produto"


async def test_produto_ncm_por_linha_tag_kit_e_avisos(
    db: AsyncSession, cena, monkeypatch: pytest.MonkeyPatch
):
    await _pedido(db, "978201", cena.lojas["produto"],
                  ["dg053.sp", "b001.20.sp", "uaf001m1.110"])  # duas linhas com NCM diferentes
    await _pedido(db, "978202", cena.lojas["produto"],
                  ["dg053.ci", "dg115.sp+a003.sp+a004.sp", "dg120.sp+a003.sp", "uaf001m1.110"])
    leituras = []
    original = nf_ncm.ncm_por_sku

    async def _contando(session, skus):
        skus = list(skus)
        leituras.append(skus)
        return await original(session, skus)

    monkeypatch.setattr(nf_ncm, "ncm_por_sku", _contando)

    m = await _montar(db, ["978201", "978202"])
    assert len(leituras) == 1 and len(leituras[0]) == 7  # em lote: uma leitura para os 2 pedidos
    assert [ln.ncm for ln in m["978201"].linhas] == ["8517.13.00", "3923.21.10", PADRAO]
    # a tag não muda o produto (dg053.ci = dg053.sp); o kit sem NCM próprio sai com o padrão
    # (nunca o da peça dg115, 8517.12.31); o kit com NCM próprio sai com o dele.
    assert [ln.ncm for ln in m["978202"].linhas] == ["8517.13.00", PADRAO, "8517.62.99", PADRAO]
    assert [ln.sku for ln in m["978202"].linhas][:2] == ["dg053.ci", "dg115.sp+a003.sp+a004.sp"]
    assert m["978201"].avisos == [_SEM_NCM]
    assert m["978202"].avisos == [_KIT_SEM, _SEM_NCM]
    # O resultado leva os avisos no formato dos pulados (um campo só com os da DUIMP, M-284): um
    # por pedido e motivo, na ordem dos pedidos.
    res = await nf_emissao_gerar.gerar_por_faturador(db, ["978201", "978202"])
    assert res.avisos == [
        nf_emissao_gerar.PedidoPulado("978201", _SEM_NCM),
        nf_emissao_gerar.PedidoPulado("978202", _KIT_SEM),
        nf_emissao_gerar.PedidoPulado("978202", _SEM_NCM),
    ]
    assert res.pulados == [] and len(res.blocos) == 1


async def test_produto_com_codigo_fixo_usa_o_ncm_do_produto_vendido(db: AsyncSession, cena):
    await _pedido(db, "978301", cena.lojas["fixo"], ["dg053.sp", "uaf001m1.110"])
    m = await _montar(db, ["978301"])
    linhas = m["978301"].linhas
    assert [ln.sku for ln in linhas] == ["a001", "a001"]  # o SKU fixo continua
    assert [ln.ncm for ln in linhas] == ["8517.13.00", PADRAO]  # nunca o do a001 (9999.99.99)
    assert m["978301"].avisos == [_SEM_NCM]


async def test_produto_sem_ncm_padrao(db: AsyncSession, cena):
    await _pedido(db, "978401", cena.lojas["sem_padrao"], ["dg053.sp", "uaf001m1.110", "dg200.sp"])
    m = await _montar(db, ["978401"])
    assert [ln.ncm for ln in m["978401"].linhas] == ["8517.13.00", None, None]
    assert m["978401"].avisos == [
        "uaf001m1.110 sem NCM no produto e no faturador.",
        "dg200.sp sem NCM no produto e no faturador.",  # registro do produto sem NCM
    ]


async def test_so_o_faturador_ligado_muda(db: AsyncSession, cena):
    """Na mesma emissão, o faturador sem a escolha segue igual a hoje."""
    skus = ["dg053.sp", "uaf001m1.110"]
    await _pedido(db, "978501", cena.lojas["padrao"], skus)
    await _pedido(db, "978502", cena.lojas["produto"], skus)
    await _pedido(db, "978503", cena.lojas["vazio"], skus)
    m = await _montar(db, ["978501", "978502", "978503"])
    assert m["978501"].linhas == _linhas_de_hoje(cena.fats["padrao"], skus)
    assert m["978503"].linhas == _linhas_de_hoje(cena.fats["vazio"], skus)
    assert [ln.ncm for ln in m["978503"].linhas] == [None, None]
    assert m["978501"].avisos == m["978503"].avisos == []
    assert [ln.ncm for ln in m["978502"].linhas] == ["8517.13.00", PADRAO]


async def test_avisos_na_planilha_e_no_enfileirar_sem_travar(
    db: AsyncSession, client: AsyncClient, cena, auth_as: Callable[[User | None], None],
    monkeypatch: pytest.MonkeyPatch,
):
    auth_as(cena.admin)
    await _pedido(db, "978601", cena.lojas["produto"], ["uaf001m1.110", "dg053.sp"])
    await _pedido(db, "978602", cena.lojas["produto"], ["dg115.sp+a003.sp+a004.sp"])

    r = await client.post("/api/nf-cadastro/faturamento/gerar-planilha",
                          json={"numeros": ["978601", "978602"]})
    assert r.status_code == 200, r.text
    assert r.headers["x-pedidos-ok"] == "2" and r.headers["x-pedidos-pulados"] == "0"
    assert r.headers["x-pedidos-avisos"] == "2"
    detalhe = json.loads(base64.b64decode(r.headers["x-pedidos-avisos-detalhe"]))
    # O formato dos pulados, {numero, motivo}, o mesmo dos avisos da DUIMP (M-284).
    esperado = [
        {"numero": "978601", "motivo": _SEM_NCM},
        {"numero": "978602", "motivo": _KIT_SEM},
    ]
    assert detalhe == esperado
    assert "X-Pedidos-Avisos-Detalhe" in r.headers["access-control-expose-headers"]
    linhas = _csv(r.content)
    assert linhas[0] == COLUNAS and len(linhas) == 4  # os 3 itens saíram

    monkeypatch.setattr(get_settings(), "nf_agent_token", _TOKEN)
    r = await client.post("/api/nf-cadastro/faturamento/enfileirar",
                          json={"numeros": ["978601", "978602"]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["pedidos_ok"], body["pulados"]) == (2, [])
    assert body["avisos"] == esperado
    assert len((await db.execute(select(NfCommand))).scalars().all()) == 1
    # O comando ao robô: o mesmo formato, com o NCM padrão do faturador (item 7 é da equipe).
    r = await client.post("/api/nf-cadastro/agent/lease", json={"limit": 5, "plataformas": _TODAS},
                          headers={"X-Agent-Token": _TOKEN})
    (cmd,) = r.json()["commands"]
    assert cmd["ncm"] == PADRAO and cmd["usuario"] == "user-p"


async def test_recuperacao_de_orfaos_avisa_no_log_sem_travar(db: AsyncSession, cena):
    """O pedido órfão regerado pelo recuperador: com "NCM do produto", o aviso vai ao log e o pedido
    volta à fila; sem a escolha, nenhum aviso (como hoje)."""
    await _pedido(db, "978701", cena.lojas["produto"], ["uaf001m1.110", "dg053.sp"])
    await _pedido(db, "978702", cena.lojas["padrao"], ["uaf001m1.110"])
    db.add_all(NfFaturamento(pedido_bling=n, status_faturamento="processando")
               for n in ("978701", "978702"))
    await db.commit()

    with capture_logs() as logs:
        summary = await run_recuperar_nf()
    assert summary["orfaos_faturamento"] == 2
    avisos = [ln for ln in logs if ln["event"] == "nf_recuperar_orfao_aviso"]
    assert [(ln["numero"], ln["motivo"]) for ln in avisos] == [("978701", _SEM_NCM)]
    assert not [ln for ln in logs if ln["event"] == "nf_recuperar_orfao_pulado"]
    db.expire_all()
    cmds = (await db.execute(select(NfCommand))).scalars().all()
    assert sorted(n for c in cmds for n in c.numeros) == ["978701", "978702"]
    assert {c.status for c in cmds} == {"pending"}

    # Sem ninguém em "produto": nenhum aviso no log.
    await db.execute(delete(NfCommand))
    await db.execute(
        update(NfFaturador).where(NfFaturador.ncm_fonte == "produto").values(ncm_fonte=None)
    )
    await db.commit()
    with capture_logs() as logs:
        summary = await run_recuperar_nf()
    assert summary["orfaos_faturamento"] == 2  # regerou os dois de novo
    assert not [ln for ln in logs if ln["event"] == "nf_recuperar_orfao_aviso"]


# ================================================================ o cadastro


async def test_ncm_fonte_produto_aceito_outros_422_e_novo_nasce_padrao(
    db: AsyncSession, client: AsyncClient, cena, auth_as: Callable[[User | None], None]
):
    auth_as(cena.admin)
    r = await client.post("/api/nf-cadastro/faturadores",
                          json={"nome": "novo", "modo": "bling", "ncm": PADRAO})
    assert r.status_code == 201, r.text
    novo = r.json()
    assert novo["ncm_fonte"] is None  # nasce em "NCM padrão (fixo)"
    rota = f"/api/nf-cadastro/faturadores/{novo['id']}"

    r = await client.patch(rota, json={"ncm_fonte": "produto"})
    assert r.status_code == 200, r.text
    assert (r.json()["ncm_fonte"], r.json()["ncm"]) == ("produto", PADRAO)
    for ruim in ("Produto", "produtos", "fixo", "erp"):
        r = await client.patch(rota, json={"ncm_fonte": ruim})
        assert r.status_code == 422, ruim
        assert r.json()["detail"]["code"] == "invalid_ncm_fonte"
    f = await db.get(NfFaturador, uuid.UUID(novo["id"]), populate_existing=True)
    assert f.ncm_fonte == "produto"  # o 422 não gravou
    r = await client.patch(rota, json={"nome": "novo 2"})  # sem a chave, fica
    assert r.json()["ncm_fonte"] == "produto"
    r = await client.patch(rota, json={"ncm_fonte": "importacao"})
    assert r.json()["ncm_fonte"] == "importacao"  # continua aceito, como está
    for padrao in ("padrao", "", None):
        r = await client.patch(rota, json={"ncm_fonte": padrao})
        assert r.status_code == 200 and r.json()["ncm_fonte"] is None, padrao
    r = await client.post("/api/nf-cadastro/faturadores",
                          json={"nome": "já ligado", "modo": "bling", "ncm_fonte": "produto"})
    assert r.status_code == 201 and r.json()["ncm_fonte"] == "produto"
    r = await client.post("/api/nf-cadastro/faturadores",
                          json={"nome": "ruim", "modo": "bling", "ncm_fonte": "xyz"})
    assert r.status_code == 422


# ================================================================ a conferência


async def _produtos(db: AsyncSession, admin: User) -> None:
    def p(sku: str, nome: str, situacao: str | None = "A", formato: str | None = "S"):
        return Product(user_id=admin.id, sku=sku, name=nome, situacao=situacao, formato=formato)

    db.add_all(
        [
            p("dg053.sp", "Celular DG053"),
            p("dg053.ci", "Celular DG053 (ci)", situacao=None),  # vazia = ativo
            p("uaf001m1.110", "Airfryer"),
            p("dg115.sp+a003.sp+a004.sp", "Kit DG115", formato="E"),
            p("b002.12.18", "Kit de malas", formato="E"),  # kit sem "+": o NCM dele
            p("B001.20.sp", "Mala 20", situacao="I"),  # inativo: fora
            p("z9", "Excluído", situacao="E"),  # excluído: fora
            p("a019.cd", "   "),  # descrição vazia
        ]
    )
    db.add(ProdutoRegra(sku_base="b002.12.18", ncm="42021210"))
    await db.commit()


async def _estado(db: AsyncSession) -> list:
    out = []
    for tabela in ("produto_regras", "products", "nf_faturador", "store_info"):
        rows = (await db.execute(text(f"SELECT * FROM {tabela} ORDER BY 1"))).all()  # noqa: S608
        out.append([tuple(r) for r in rows])
    return out


async def test_conferencia_excel_a_z_dos_ativos_e_nao_grava(
    db: AsyncSession, client: AsyncClient, cena, auth_as: Callable[[User | None], None]
):
    auth_as(cena.admin)
    await _produtos(db, cena.admin)
    antes = await _estado(db)

    f = cena.fats["padrao"]
    r = await client.get(f"/api/nf-cadastro/faturadores/{f.id}/conferencia-ncm")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == nf_ncm.XLSX_MEDIA
    assert 'filename="conferencia_ncm_bling_avulso.xlsx"' in r.headers["content-disposition"]
    ws = load_workbook(io.BytesIO(r.content)).active
    linhas = [tuple(c.value for c in row) for row in ws.iter_rows()]
    assert linhas[0] == (
        "Código", "Descrição", "NCM padrão", "NCM do produto", "NCM que sairia", "Situação"
    )
    assert linhas[1:] == [
        ("a019.cd", "—", PADRAO, "—", PADRAO, "Sem NCM no produto"),
        ("b002.12.18", "Kit de malas", PADRAO, "4202.12.10", "4202.12.10", "Igual"),
        ("dg053.ci", "Celular DG053 (ci)", PADRAO, "8517.13.00", "8517.13.00", "Diferente"),
        ("dg053.sp", "Celular DG053", PADRAO, "8517.13.00", "8517.13.00", "Diferente"),
        ("dg115.sp+a003.sp+a004.sp", "Kit DG115", PADRAO, "—", PADRAO, "Sem NCM no produto"),
        ("uaf001m1.110", "Airfryer", PADRAO, "—", PADRAO, "Sem NCM no produto"),
    ]
    # Sem NCM padrão: "—" e o do produto, quando tem.
    r = await client.get(
        f"/api/nf-cadastro/faturadores/{cena.fats['sem_padrao'].id}/conferencia-ncm"
    )
    ws = load_workbook(io.BytesIO(r.content)).active
    por_codigo = {row[0].value: tuple(c.value for c in row) for row in ws.iter_rows(min_row=2)}
    assert por_codigo["dg053.sp"][2:] == ("—", "8517.13.00", "8517.13.00", "Diferente")
    assert por_codigo["uaf001m1.110"][2:] == ("—", "—", "—", "Sem NCM no produto")

    assert await _estado(db) == antes  # só leitura


async def test_conferencia_so_administrador_e_404(
    db: AsyncSession, client: AsyncClient, cena, make_user,
    auth_as: Callable[[User | None], None],
):
    quem_edita = await make_user(
        permissions={"nf_faturador": {"view": True, "edit": True, "delete": True}}
    )
    auth_as(quem_edita)
    rota = f"/api/nf-cadastro/faturadores/{cena.fats['padrao'].id}/conferencia-ncm"
    r = await client.get(rota)
    assert r.status_code == 403
    assert r.json()["detail"]["code"] == "admin_only"
    assert (await client.get("/api/nf-cadastro/faturadores")).status_code == 200  # a tela segue

    auth_as(cena.admin)
    r = await client.get(f"/api/nf-cadastro/faturadores/{uuid.uuid4()}/conferencia-ncm")
    assert r.status_code == 404


# ================================================================ a regra (sem banco)


def test_situacao_compara_so_os_numeros():
    assert nf_ncm.situacao("4202.12.10", "42021210") == "Igual"
    assert nf_ncm.situacao("4202 12 10", "4202.12.10") == "Igual"
    assert nf_ncm.situacao("4202.12.10", "85171300") == "Diferente"
    assert nf_ncm.situacao(None, "85171300") == "Diferente"
    assert nf_ncm.situacao("4202.12.10", None) == "Sem NCM no produto"
    assert nf_ncm.aviso("x1", " ") == "x1 sem NCM no produto e no faturador."
    assert nf_ncm.aviso("", PADRAO) == "— sem NCM no produto: saiu com o NCM padrão."
    assert nf_ncm.nome_arquivo("Upseller 70% — Mala") == "conferencia_ncm_upseller_70_mala.xlsx"
