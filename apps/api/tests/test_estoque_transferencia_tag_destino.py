"""Produtos 2 › estoque › "Transferir" com a tag de destino (M-232, 02/12/2026).

A linha pode trazer `tag_destino` (".sp", "sp" ou ".SP"): o servidor monta o destino com a mesma
numeração (a001.cd + .sp = a001.sp), aceita um produto por vez e grava a observação "cd --> sp"
na transferência e no extrato. Recusas não lançam nada e não citam o Bling. Sem `tag_destino`
(Controle de Estoque) nada muda — os testes de sempre estão em test_estoque_transferencia.py."""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    EstoqueTransferencia,
    Product,
    ProdutoCadastro,
    ProdutoCadastroTipo,
    UserRole,
)
from app.models.produto_cadastro import CHAVE_TAG_ENVIO
from app.services import devolution_stock_return as dsr

pytestmark = pytest.mark.asyncio

URL = "/api/estoque/transferencias"
# .sa fica FORA do cadastro de propósito (a001.sa = produto sem tag do cadastro).
TAGS = (".cd", ".pi", ".sp", ".us")


class FakeBling:
    def __init__(self, saldos: dict[int, tuple[int, int]]):
        self.saldos = saldos
        self.lancamentos: list[tuple[int, int, str, str | None]] = []

    async def _request(self, method, path, *, params=None, json=None):
        assert (method, path) == ("GET", "/estoques/saldos")
        ids = [int(v) for k, v in params if k == "idsProdutos[]"]
        data = [
            {
                "produto": {"id": i},
                "saldoFisicoTotal": self.saldos[i][0],
                "saldoVirtualTotal": self.saldos[i][1],
            }
            for i in ids
            if i in self.saldos
        ]
        return httpx.Response(200, json={"data": data}, request=httpx.Request(method, "http://x"))

    async def update_stock_by_id(self, pid, qty, *, operation, observacao=None, **_kw):
        self.lancamentos.append((int(pid), int(qty), operation, observacao))
        return {}


@pytest.fixture
async def cenario(db: AsyncSession, make_user):
    dono = await make_user()
    tipo = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    db.add(tipo)
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tipo.id, nome=t) for t in TAGS)
    # sku → (id no Bling, situação, formato)
    skus = {
        "a001.cd": (880501, "A", "S"),
        "a001.sp": (880502, "A", "S"),
        "a001.sa": (880503, "A", "S"),
        "a002.cd": (880504, "A", "S"),  # a002.us não existe
        "a003.cd": (880505, "A", "S"),
        "a003.us": (880506, "I", "S"),  # inativo: não recebe
        "a004.cd": (880507, "I", "S"),  # inativo: não transfere
        "a004.sp": (880508, "A", "S"),
        "dg053.cd+a001.cd": (880509, "A", "E"),
    }
    db.add_all(
        Product(
            user_id=dono.id,
            sku=sku,
            name=f"Produto {sku}",
            situacao=sit,
            formato=fmt,
            bling_product_id=bid,
            bling_cost_price=Decimal("10"),
        )
        for sku, (bid, sit, fmt) in skus.items()
    )
    await db.commit()


@pytest.fixture
def bling(monkeypatch):
    fake = FakeBling(
        {880501: (200, 200), 880502: (209, 209), 880503: (5, 5), 880504: (5, 5), 880505: (5, 5)}
    )

    async def _client(_session):
        return fake

    monkeypatch.setattr(dsr, "_get_bling_client", _client)
    return fake


@pytest.fixture
async def admin(db: AsyncSession, make_user, auth_as: Callable):
    u = await make_user(role=UserRole.ADMIN)
    u.name = "heisenberg"
    await db.commit()
    auth_as(u)
    return u


def _linha(origem="a001.cd", tag: str | None = ".sp", quantidade=10, destino=None) -> dict:
    linha: dict = {"origem": origem, "quantidade": quantidade, "tag_destino": tag}
    if destino is not None:
        linha["destino"] = destino
    return linha


async def _n_transferencias(db: AsyncSession) -> int:
    return (
        await db.execute(select(func.count()).select_from(EstoqueTransferencia))
    ).scalar_one()


async def test_aceita_ponto_sp_sp_e_maiuscula(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    for i, tag in enumerate((".sp", "sp", ".SP")):
        r = await client.post(f"{URL}/conferir", json={"linhas": [_linha(tag=tag)]})
        assert r.status_code == 200, r.text
        linha = r.json()["linhas"][0]
        assert linha["erros"] == []
        assert linha["destino"] == "a001.sp"
        assert linha["tag_destino"] == ".sp"
        assert linha["troca_produto"] is False

        r = await client.post(
            URL,
            json={"linhas": [_linha(tag=tag, quantidade=1)]},
            headers={"Idempotency-Key": f"chave-tag-grafia-{i}"},
        )
        assert r.status_code == 200, r.text
        assert r.json()["estado"] == "ok"
        assert r.json()["linhas"][0]["destino"] == "a001.sp"
    assert [(p, q, op) for p, q, op, _o in bling.lancamentos] == [
        (880501, 1, "S"),
        (880502, 1, "E"),
    ] * 3


async def test_exemplo_do_pedido_saida_e_entrada_com_cd_sp(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    """a001.cd para a001.sp, 10 com ".sp": saída 10 e entrada 10, as duas "cd --> sp"."""
    r = await client.post(
        URL, json={"linhas": [_linha()]}, headers={"Idempotency-Key": "chave-tag-exemplo"}
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["observacao"] == "cd --> sp"
    assert [(p, q, op) for p, q, op, _o in bling.lancamentos] == [
        (880501, 10, "S"),
        (880502, 10, "E"),
    ]
    esperado = (
        f"Transferência DaVinci #{body['numero']}: a001.cd -> a001.sp (10)"
        " · heisenberg · cd --> sp"
    )
    assert [o for _p, _q, _op, o in bling.lancamentos] == [esperado, esperado]
    t = (await db.execute(select(EstoqueTransferencia))).scalar_one()
    assert t.observacao == "cd --> sp"


async def test_destino_opcional_e_se_vier_tem_de_ser_o_mesmo(
    client: AsyncClient, cenario, bling, admin
):
    r = await client.post(f"{URL}/conferir", json={"linhas": [_linha(destino="A001.SP")]})
    assert r.json()["linhas"][0]["erros"] == []
    r = await client.post(f"{URL}/conferir", json={"linhas": [_linha(destino="a001.us")]})
    assert r.json()["linhas"][0]["erros"] == ["Com a tag .sp, o destino é a001.sp, não a001.us."]
    assert bling.lancamentos == []


@pytest.mark.parametrize(
    ("observacao", "esperada"),
    [
        (None, "cd --> sp"),
        ("   ", "cd --> sp"),
        ("cd --> sp lote 3", "cd --> sp lote 3"),
        ("lote 3", "cd --> sp · lote 3"),
    ],
)
async def test_observacao_com_o_par_de_tags(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin, observacao, esperada
):
    r = await client.post(
        URL,
        json={"linhas": [_linha(quantidade=2)], "observacao": observacao},
        headers={"Idempotency-Key": "chave-tag-observacao"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["observacao"] == esperada
    assert bling.lancamentos[0][3].endswith(f" · {esperada}")


async def test_observacao_ate_500_letras(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    # "cd --> sp · " (12) + 488 = 500: passa.
    r = await client.post(
        URL,
        json={"linhas": [_linha(quantidade=1)], "observacao": "x" * 488},
        headers={"Idempotency-Key": "chave-tag-obs-500"},
    )
    assert r.status_code == 200, r.text
    assert len(r.json()["observacao"]) == 500
    n = await _n_transferencias(db)
    lancados = len(bling.lancamentos)
    for i, texto in enumerate(("x" * 489, "y" * 600)):
        r = await client.post(
            URL,
            json={"linhas": [_linha(quantidade=1)], "observacao": texto},
            headers={"Idempotency-Key": f"chave-tag-obs-longa-{i}"},
        )
        assert r.status_code == 422, r.text
        assert r.json()["detail"]["linhas"][0]["erros"] == [
            "A observação pode ter até 500 letras."
        ]
    assert await _n_transferencias(db) == n
    assert len(bling.lancamentos) == lancados


@pytest.mark.parametrize(
    ("linha", "erro"),
    [
        (_linha(tag=""), "Escolha a tag de destino."),
        (_linha(tag=" . "), "Escolha a tag de destino."),
        (_linha(tag=".xx"), "A tag .xx não está no cadastro."),
        (_linha(tag=".cd"), "O produto já está na tag .cd. Escolha outra."),
        (_linha(origem="a001.sa"), "A tag de a001.sa não está no cadastro."),
        # Regra sem tag de armazém (10/12/2026): sem mandar copiar o produto.
        (
            _linha(origem="a002.cd", tag=".us"),
            "Não existe a002.us: esse armazém não tem o produto.",
        ),
        (_linha(origem="a003.cd", tag=".us"), "a003.us não pode receber estoque."),
        (_linha(origem="a004.cd"), "a004.cd não pode transferir estoque."),
        (
            _linha(origem="dg053.cd+a001.cd"),
            "dg053.cd+a001.cd é kit: kit não tem estoque próprio, transfira as peças.",
        ),
        (_linha(quantidade=0), "Quantidade precisa ser um número inteiro maior que zero."),
        (_linha(quantidade=300), "a001.cd tem 200 disponível e a transferência pede 300."),
    ],
)
async def test_recusas_nao_lancam_nada(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin, linha, erro
):
    r = await client.post(f"{URL}/conferir", json={"linhas": [linha]})
    assert r.status_code == 200, r.text
    assert r.json()["linhas"][0]["erros"] == [erro]
    assert "Bling" not in erro

    r = await client.post(
        URL, json={"linhas": [linha]}, headers={"Idempotency-Key": "chave-tag-recusa"}
    )
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["linhas"][0]["erros"] == [erro]
    assert bling.lancamentos == []
    assert await _n_transferencias(db) == 0


async def test_um_produto_por_vez(client: AsyncClient, db: AsyncSession, cenario, bling, admin):
    corpo = {"linhas": [_linha(quantidade=1), _linha(origem="a002.cd", quantidade=1)]}
    r = await client.post(f"{URL}/conferir", json=corpo)
    assert [x["erros"] for x in r.json()["linhas"]] == [["Transfira um produto por vez."]] * 2
    r = await client.post(URL, json=corpo, headers={"Idempotency-Key": "chave-tag-duas"})
    assert r.status_code == 422
    assert bling.lancamentos == []
    assert await _n_transferencias(db) == 0


async def test_repeticao_e_uma_transferencia_so(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    h = {"Idempotency-Key": "chave-tag-repetida"}
    r1 = await client.post(URL, json={"linhas": [_linha()]}, headers=h)
    r2 = await client.post(URL, json={"linhas": [_linha()]}, headers=h)
    assert r1.status_code == r2.status_code == 200
    assert r1.json()["numero"] == r2.json()["numero"]
    assert len(bling.lancamentos) == 2
    assert await _n_transferencias(db) == 1


async def test_so_admin(client: AsyncClient, make_user, auth_as: Callable, cenario, bling):
    auth_as(await make_user(role=UserRole.USER))
    assert (
        await client.post(f"{URL}/conferir", json={"linhas": [_linha()]})
    ).status_code == 403
    r = await client.post(
        URL, json={"linhas": [_linha()]}, headers={"Idempotency-Key": "chave-tag-nao-admin"}
    )
    assert r.status_code == 403
    assert bling.lancamentos == []


async def test_sem_tag_destino_continua_igual(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin
):
    # tag_destino null = como antes: destino obrigatório, observação como veio, limite 500.
    sem = {"origem": "a001.cd", "destino": "a001.sp", "quantidade": 1, "tag_destino": None}
    r = await client.post(f"{URL}/conferir", json={"linhas": [sem]})
    assert r.json()["linhas"][0]["erros"] == []
    r = await client.post(
        f"{URL}/conferir", json={"linhas": [{"origem": "a001.cd", "quantidade": 1}]}
    )
    assert r.status_code == 422
    r = await client.post(
        URL,
        json={"linhas": [sem], "observacao": "x" * 501},
        headers={"Idempotency-Key": "chave-sem-tag-longa"},
    )
    assert r.status_code == 422
    assert bling.lancamentos == []
    r = await client.post(
        URL,
        json={"linhas": [sem], "observacao": "lote 3"},
        headers={"Idempotency-Key": "chave-sem-tag-ok"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["observacao"] == "lote 3"
    # Mais de uma linha sem tag_destino continua aceita.
    r = await client.post(
        f"{URL}/conferir",
        json={"linhas": [sem, {"origem": "a002.cd", "destino": "a001.sp", "quantidade": 1}]},
    )
    assert [x["erros"] for x in r.json()["linhas"]] == [[], []]


async def test_saldo_que_nao_deu_para_ler_nao_cita_o_bling(
    client: AsyncClient, db: AsyncSession, cenario, bling, admin, monkeypatch
):
    """A leitura do saldo com erro (e a falta da integração) com tag_destino: nada é lançado e a
    frase não cita o Bling. Sem tag_destino (Controle de Estoque), a de sempre."""

    async def fora(*_a, **_kw):
        raise httpx.ReadTimeout("sem resposta")

    monkeypatch.setattr(bling, "_request", fora)
    r = await client.post(f"{URL}/conferir", json={"linhas": [_linha()]})
    assert (r.status_code, r.json()["detail"]["message"]) == (
        502,
        "Não deu para ler o saldo agora. Tente de novo.",
    )
    r = await client.post(
        URL, json={"linhas": [_linha()]}, headers={"Idempotency-Key": "chave-tag-sem-saldo"}
    )
    assert (r.status_code, r.json()["detail"]["message"]) == (
        502,
        "Não deu para ler o saldo agora. Nada foi lançado.",
    )
    sem = {"origem": "a001.cd", "destino": "a001.sp", "quantidade": 1}
    r = await client.post(f"{URL}/conferir", json={"linhas": [sem]})
    antes = "Não deu para ler o saldo no Bling agora. Tente de novo."
    assert r.json()["detail"]["message"] == antes  # sem tag_destino: a de sempre

    async def sem_integracao(_session):
        return None

    monkeypatch.setattr(dsr, "_get_bling_client", sem_integracao)
    r = await client.post(f"{URL}/conferir", json={"linhas": [_linha()]})
    assert (r.status_code, r.json()["detail"]["message"]) == (
        503,
        "Não deu para ler o saldo agora. Tente de novo.",
    )
    r = await client.post(
        URL, json={"linhas": [_linha()]}, headers={"Idempotency-Key": "chave-tag-sem-integ"}
    )
    assert (r.status_code, r.json()["detail"]["message"]) == (
        503,
        "Não deu para ler o saldo agora. Nada foi lançado.",
    )
    r = await client.post(f"{URL}/conferir", json={"linhas": [sem]})
    assert r.json()["detail"]["message"] == "Bling não conectado."
    assert bling.lancamentos == []
    assert await _n_transferencias(db) == 0
