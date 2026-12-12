"""M-769 (11/12/2026): Vendas › Tarefas e Resumo seguem o cadastro de Plataforma (M-756).

O código gravado continua o da Vendas ("mercadolivre" para o "ml" do cadastro); só o NOME vem
do cadastro. A validação das Tarefas aceita qualquer plataforma do cadastro que esteja na Vendas
(sem o Site) e as já gravadas na própria tarefa; fora disso, "Plataforma inválida.".

O cadastro é simulado trocando `plataformas_do_cadastro` (o que a base M-756 lê do banco): estes
testes não dependem da tabela nem do banco.
"""

from __future__ import annotations

from typing import Any

import pytest

from app.services import precos_tarefas as svc
from app.services import store_departments as sd

ONZE = [
    ("ml", "ML"),
    ("shopee", "Shopee"),
    ("amazon", "Amazon"),
    ("aliexpress", "AliExpress"),
    ("temu", "Temu"),
    ("tiktok", "TikTok"),
    ("shein", "Shein"),
    ("magalu", "Magalu"),
    ("carrefour", "Carrefour"),
    ("netshoes", "Netshoes"),
    ("site", "Site"),
]
DEZ_DA_VENDAS = [
    "mercadolivre",
    "shopee",
    "amazon",
    "aliexpress",
    "temu",
    "tiktok",
    "shein",
    "magalu",
    "carrefour",
    "netshoes",
]
# O que está gravado hoje nas tarefas de produção (SELECT de 11/12/2026, só leitura).
GRAVADAS_EM_PRODUCAO = [
    "aliexpress",
    "amazon",
    "carrefour",
    "magalu",
    "mercadolivre",
    "shein",
    "shopee",
    "temu",
    "tiktok",
]


def _cadastro(pares: list[tuple[str, str]]) -> list[dict[str, Any]]:
    return [
        {"codigo": c, "nome": n, "ordem": i + 1, "simbolo": ""} for i, (c, n) in enumerate(pares)
    ]


@pytest.fixture
def cadastro(monkeypatch: pytest.MonkeyPatch):
    """Troca a leitura do cadastro; devolve a função que põe a lista da vez."""
    atual: dict[str, list[dict[str, Any]]] = {"lista": _cadastro(ONZE)}

    async def ler(session: Any = None) -> list[dict[str, Any]]:
        return list(atual["lista"])

    monkeypatch.setattr(sd, "plataformas_do_cadastro", ler)
    monkeypatch.setattr(sd, "_cadastro_lido", None)

    def por(pares: list[tuple[str, str]]) -> None:
        atual["lista"] = _cadastro(pares)

    return por


async def test_sem_leitura_os_nomes_de_hoje(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sd, "_cadastro_lido", None)
    assert svc.rotulo_plataforma("mercadolivre") == "ML"
    assert svc.rotulo_plataforma("aliexpress") == "AliExpress"
    assert svc.rotulo_plataforma("tiktok") == "TikTok"
    assert svc.rotulo_plataforma("xyz") == "xyz", "fora do cadastro: o próprio código"
    assert sd.plataformas_da_vendas() == DEZ_DA_VENDAS, "a reserva, sem o Site"


async def test_as_dez_de_hoje_na_ordem_do_cadastro_sem_o_site(cadastro) -> None:
    assert await sd.ler_plataformas_da_vendas() == DEZ_DA_VENDAS
    assert "site" not in sd.plataformas_da_vendas()
    for codigo, nome in ONZE[:-1]:
        assert svc.rotulo_plataforma(sd.codigo_na_vendas(codigo)) == nome


async def test_renomear_o_ml_muda_o_nome_e_nao_o_codigo(cadastro) -> None:
    cadastro([("ml", "Mercado Livre"), *ONZE[1:]])
    await sd.ler_plataformas_da_vendas()
    assert svc.rotulo_plataforma("mercadolivre") == "Mercado Livre"
    assert sd.nome_na_vendas("mercadolivre") == "Mercado Livre"
    assert "mercadolivre" in sd.plataformas_da_vendas()
    # A tarefa continua gravando "mercadolivre".
    assert svc._plataformas(["mercadolivre", "shopee"]) == ["mercadolivre", "shopee"]
    # A ordem das plataformas da tarefa segue o nome ("Mercado Livre" < "Shopee").
    assert svc._plataformas(["shopee", "mercadolivre"]) == ["mercadolivre", "shopee"]


async def test_validacao_aceita_o_que_esta_gravado_hoje(cadastro) -> None:
    await sd.ler_plataformas_da_vendas()
    assert sorted(svc._plataformas(GRAVADAS_EM_PRODUCAO)) == sorted(GRAVADAS_EM_PRODUCAO)
    assert sorted(svc._plataformas(DEZ_DA_VENDAS)) == sorted(DEZ_DA_VENDAS)
    # Maiúscula e espaço, como antes.
    assert svc._plataformas([" Shopee "]) == ["shopee"]


async def test_plataforma_nova_do_cadastro_grava(cadastro) -> None:
    cadastro([*ONZE[:2], ("kabum", "KaBuM"), *ONZE[2:]])
    await sd.ler_plataformas_da_vendas()
    assert sd.plataformas_da_vendas()[:3] == ["mercadolivre", "shopee", "kabum"]
    assert svc._plataformas(["kabum", "amazon"]) == ["amazon", "kabum"]
    assert svc.rotulo_plataforma("kabum") == "KaBuM"


async def test_fora_do_cadastro_continua_recusado(cadastro) -> None:
    await sd.ler_plataformas_da_vendas()
    for ruim in ("xyz", "site", "ml", ""):
        with pytest.raises(svc.TarefaInvalidaError, match="Plataforma inválida."):
            svc._plataformas([ruim])


async def test_a_ja_gravada_na_tarefa_continua_aceita(cadastro) -> None:
    # Netshoes saiu do cadastro: a tarefa que já tem Netshoes continua editável; a nova não.
    cadastro([p for p in ONZE if p[0] != "netshoes"])
    await sd.ler_plataformas_da_vendas()
    assert svc._plataformas(["netshoes", "shopee"], ["netshoes"]) == ["netshoes", "shopee"]
    with pytest.raises(svc.TarefaInvalidaError, match="Plataforma inválida."):
        svc._plataformas(["netshoes"])


async def test_leitura_vazia_fica_a_reserva(cadastro) -> None:
    cadastro([])
    assert await sd.ler_plataformas_da_vendas() == DEZ_DA_VENDAS
    assert svc.rotulo_plataforma("mercadolivre") == "ML"


# Revisão (12/12): a leitura da base é num SAVEPOINT, que grava antes o que estiver pendente.
# Na edição, o cadastro é lido ANTES de mexer na tarefa: nada pendente na hora da leitura.
from tests.test_precos_tarefas import _criar, cenario  # noqa: E402, F401


async def test_editar_le_o_cadastro_antes_de_mexer_na_tarefa(
    client,
    auth_as,
    cenario,  # noqa: F811
    monkeypatch,
) -> None:
    auth_as(cenario["admin"])
    criada = await _criar(client, cenario)
    pendentes: list[int] = []
    original = sd.plataformas_do_cadastro

    async def ler(session=None, *a, **kw):
        pendentes.append(len(session.dirty) + len(session.new) if session is not None else -1)
        return await original(session, *a, **kw)

    monkeypatch.setattr(sd, "plataformas_do_cadastro", ler)
    r = await client.patch(
        f"/api/pricing/tarefas/{criada['id']}",
        json={"tarefa": "Conferir de novo", "vezes_por_dia": 2, "plataformas": ["amazon"]},
    )
    assert r.status_code == 200, r.text
    assert (r.json()["tarefa"], r.json()["vezes_por_dia"]) == ("Conferir de novo", 2)
    assert pendentes and pendentes[0] == 0, pendentes
