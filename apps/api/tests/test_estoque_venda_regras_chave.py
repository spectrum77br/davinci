"""A trava das regras novas da Prioridade e do Flex (11/12/2026): ESTOQUE_VENDA_PRIORIDADE_FLEX.

O Estoque de venda foi ligado em 11/12 08:27, antes de a M-707 ser publicada. Sem esta trava, a
publicação ligaria na hora o Flex dos anúncios pela regra nova (liga com 1, desliga com 0, sem
aprovação). A chave nasce "desligado": o Flex fica letra por letra como antes, em qualquer posição
do Estoque de venda — e os testes de sempre do Flex (tests/test_flex_*.py, sem mudança) provam isso.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from app.config import get_settings
from app.services import flex_config, flex_motor
from app.services import saldo_lojas_erp as svc


@pytest.fixture(autouse=True)
def _limpo():
    flex_config.limpar_cache()
    yield
    flex_config.limpar_cache()


def _chave(monkeypatch, valor):
    monkeypatch.setattr(get_settings(), "estoque_venda_prioridade_flex", valor)


def test_a_chave_nasce_desligada():
    assert type(get_settings()).model_fields["estoque_venda_prioridade_flex"].default == "desligado"


@pytest.mark.parametrize(
    ("chave", "posicao", "vale"),
    [
        ("desligado", svc.LIGADO, svc.DESLIGADO),
        ("desligado", svc.OBSERVAR, svc.DESLIGADO),
        ("desligado", svc.DESLIGADO, svc.DESLIGADO),
        ("qualquer coisa", svc.LIGADO, svc.DESLIGADO),
        ("", svc.LIGADO, svc.DESLIGADO),
        ("observar", svc.LIGADO, svc.OBSERVAR),
        ("observar", svc.OBSERVAR, svc.OBSERVAR),
        ("observar", svc.DESLIGADO, svc.DESLIGADO),
        ("ligado", svc.LIGADO, svc.LIGADO),
        ("LIGADO ", svc.OBSERVAR, svc.OBSERVAR),
        ("ligado", svc.DESLIGADO, svc.DESLIGADO),
    ],
)
def test_a_posicao_que_vale_para_o_flex(monkeypatch, chave, posicao, vale):
    _chave(monkeypatch, chave)
    assert svc.com_regras(posicao) == vale


@pytest.mark.asyncio
async def test_desligada_com_o_estoque_de_venda_ligado_o_flex_fica_como_antes(monkeypatch):
    """Produção hoje: Estoque de venda Ligado, Flex em ativo com "Aprovar sozinho", tag por conta em
    observar. Com a chave desligada nada disso muda."""
    _chave(monkeypatch, "desligado")
    monkeypatch.setattr(get_settings(), "flex_tag_por_conta", "observar")
    estado = AsyncMock(return_value=svc.LIGADO)
    erp = AsyncMock(side_effect=AssertionError("não lê o ERP"))
    with patch.object(svc, "estado", estado), patch.object(svc, "ler_erp", erp):
        assert await flex_config.carregar_estoque_venda() == flex_config.ESTOQUE_DESLIGADO
        assert await svc.estado_regras() == svc.DESLIGADO
        leitura = await svc.ler_saldos_regras()
        assert leitura.estado == svc.DESLIGADO and not leitura.completa
        # A tag por conta é a do .env, letra por letra (Ligado a poria em "ativo").
        assert flex_config.tag_por_conta() == "observar"
        # A aprovação continua (item 6 só com a chave em "ligado").
        assert flex_config.sem_aprovacao() is False
        # A regra de sempre (n_liga/n_desliga do .env), não a do Estoque (1 e 1).
        cfg = flex_motor.ConfigFlex.das_configuracoes()
        assert (cfg.n_liga, cfg.n_desliga) == (
            get_settings().flex_n_liga,
            get_settings().flex_n_desliga,
        )
        # Ninguém lê o Estoque para o Flex: nem para registrar.
        assert await flex_motor.estoque_para_registrar() is None
    estado.assert_not_awaited()  # nem o Redis é lido
    erp.assert_not_awaited()


@pytest.mark.asyncio
async def test_desligada_a_rodada_do_minuto_nao_chama_o_flex(monkeypatch):
    """O gancho do Flex na hora (M-707 item 5) não roda com a chave desligada, mesmo com a leitura
    completa em Ligado."""
    _chave(monkeypatch, "desligado")
    leitura = svc.Leitura(estado=svc.LIGADO, chave=svc.LIGADO, completa=True, produtos=1)
    gancho = AsyncMock()
    with (
        patch.object(svc, "estado", AsyncMock(return_value=svc.LIGADO)),
        patch.object(svc, "ler_erp", AsyncMock(return_value={"chave": "ligada"})),
        patch.object(svc, "montar_leitura", lambda *a, **k: leitura),
        patch.object(svc, "_contagem_anterior", AsyncMock(return_value=None)),
        patch.object(svc, "_guardar", AsyncMock()),
        patch.object(svc, "_mudou_de_posicao", AsyncMock()),
        patch.object(svc, "_ligado", AsyncMock(return_value={"estado": svc.LIGADO})),
        patch.object(flex_motor, "estoque_no_minuto", gancho),
        patch("app.redis_client.redis.set", AsyncMock()),
    ):
        assert (await svc.rodada(object()))["estado"] == svc.LIGADO
    gancho.assert_not_awaited()


@pytest.mark.asyncio
async def test_em_observar_o_flex_so_registra(monkeypatch):
    """Chave em "observar" com o Estoque de venda Ligado: o Flex vê "observar" (só registra) e a
    aprovação continua; o gancho do minuto recebe a leitura em Observar (não põe nada na fila)."""
    _chave(monkeypatch, "observar")
    with patch.object(svc, "estado", AsyncMock(return_value=svc.LIGADO)):
        assert await flex_config.carregar_estoque_venda() == flex_config.ESTOQUE_OBSERVAR
    assert flex_config.sem_aprovacao() is False
    leitura = svc.Leitura(estado=svc.LIGADO, completa=True, produtos=1)
    assert svc.leitura_com_regras(leitura).estado == svc.OBSERVAR
    assert leitura.estado == svc.LIGADO  # a leitura da trava da NF (M-708) não muda


@pytest.mark.asyncio
async def test_ligada_vale_a_posicao_do_estoque_de_venda(monkeypatch):
    _chave(monkeypatch, "ligado")
    with patch.object(svc, "estado", AsyncMock(return_value=svc.LIGADO)):
        assert await flex_config.carregar_estoque_venda() == flex_config.ESTOQUE_LIGADO
    assert flex_config.sem_aprovacao() is True
    assert flex_config.tag_por_conta() == flex_config.TAG_ATIVO
