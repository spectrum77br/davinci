"""M-174 — liberar o pedido segurado DIRETO de Aguardando Cancelamento (83955) para Em aberto (6).

A função única (`services/liberacao_em_aberto.liberar_para_em_aberto`) com um Bling FALSO (nada sai
daqui), nos casos do pedido (item 8) e da segurança (item 4):

- direta aceita = 1 troca ([6]);
- direta recusada = relê e, ainda em 83955, faz 9 e 6 ([6, 9, 6]), com o código e o texto da
  recusa no log;
- "A venda possui a mesma situação" ao pedir 6 = feito;
- erro na direta e a releitura já em 6 = terminou (sem outro PATCH);
- erro na direta e outra situação na releitura = não mexe e registra;
- releitura que falha = o erro da direta sobe (quem chama não muda nada);
- chave desligada (PEDIDO_LIBERACAO_DIRETA=false) = [9, 6], sem tentar a direta;
- o andamento diz em qual passo parou (a troca do Atendimento e a aba Margem usam isto).

Os três lugares que liberam (Robô da Margem, Aprovar da aba Margem e do celular, troca do
Atendimento) estão nos testes de cada um (`test_margem_reavaliar_reprovados.py`,
`test_aprovar_margem.py`, `test_margem_auto_hold.py`, `test_atendimento_troca*.py`).
"""

from __future__ import annotations

import httpx
import pytest
from structlog.testing import capture_logs

from app.config import get_settings
from app.services import liberacao_em_aberto as lib

pytestmark = pytest.mark.asyncio

RECUSA = (
    '{"error":{"type":"VALIDATION_ERROR",'
    '"description":"Não há transições definidas para esta entidade"}}'
)
RECUSA_CAMPO = (
    '{"error":{"type":"VALIDATION_ERROR","message":"Erro","fields":[{"code":51,'
    '"msg":"Transição de situação inválida"}]}}'
)


def _http(status: int, corpo: str) -> httpx.HTTPStatusError:
    req = httpx.Request("PATCH", "https://bling.test/pedidos/vendas/1/situacoes/6")
    resp = httpx.Response(status, request=req, text=corpo)
    return httpx.HTTPStatusError(str(status), request=req, response=resp)


class BlingFalso:
    """`situacao` = onde o pedido está; `recusa_direta` recusa 83955 → 6 com `corpo`;
    `falha_em` = passos que caem (rede); `leitura` força o que a releitura vê."""

    def __init__(
        self,
        *,
        situacao: int = 83955,
        recusa_direta: bool = False,
        corpo: str = RECUSA,
        falha_em: set[int] | None = None,
        leitura: int | None = None,
        leitura_falha: bool = False,
    ) -> None:
        self.situacao = situacao
        self.recusa_direta = recusa_direta
        self.corpo = corpo
        self.falha_em = falha_em or set()
        self.leitura = leitura
        self.leitura_falha = leitura_falha
        self.patches: list[int] = []
        self.gets = 0

    async def update_order_situacao(self, bling_id: int, situacao_id: int) -> bool:
        self.patches.append(situacao_id)
        if situacao_id in self.falha_em:
            raise httpx.ReadTimeout("o Bling não respondeu")
        if self.recusa_direta and situacao_id == 6 and self.situacao == 83955:
            raise _http(400, self.corpo)
        if self.situacao == situacao_id:
            return False
        self.situacao = situacao_id
        return True

    async def get_order(self, bling_id: int) -> dict:
        self.gets += 1
        if self.leitura_falha:
            raise httpx.ConnectError("fora do ar")
        sit = self.leitura if self.leitura is not None else self.situacao
        return {"id": bling_id, "situacao": {"id": sit}}


@pytest.fixture
def chave(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "pedido_liberacao_direta", True)
    return s


def _eventos(logs) -> list[dict]:
    return [e for e in logs if e.get("event") == "pedido_liberacao_em_aberto"]


async def test_a_chave_vem_ligada():
    from app.config import Settings

    assert Settings.model_fields["pedido_liberacao_direta"].default is True


async def test_direta_aceita_e_uma_troca_so(chave):
    b = BlingFalso()
    with capture_logs() as logs:
        r = await lib.liberar_para_em_aberto(b, 1, pedido="311214", origem="teste")
    assert b.patches == [6] and b.gets == 0
    assert (r.ok, r.caminho, r.resultado) == (True, "direto", "liberado")
    [ev] = _eventos(logs)
    assert (ev["pedido"], ev["caminho"], ev["resultado"], ev["origem"]) == (
        "311214",
        "direto",
        "liberado",
        "teste",
    )


async def test_direta_recusada_rele_e_faz_9_e_6(chave):
    b = BlingFalso(recusa_direta=True)
    andamento = lib.Andamento()
    vistos: list[str] = []

    async def _no_atendido() -> None:
        vistos.append("9")

    with capture_logs() as logs:
        r = await lib.liberar_para_em_aberto(
            b,
            1,
            pedido="306636",
            origem="teste",
            andamento=andamento,
            ao_passar_por_atendido=_no_atendido,
        )
    assert b.patches == [6, 9, 6] and b.gets == 1
    assert (r.ok, r.caminho, r.resultado) == (True, "dois passos", "liberado")
    assert (r.recusa_http, r.recusa_texto) == (
        400,
        "Não há transições definidas para esta entidade",
    )
    assert andamento.passou_por_atendido is True and vistos == ["9"]
    assert andamento.feitos == [9, 6]
    [ev] = _eventos(logs)
    assert (ev["caminho"], ev["http"], ev["bling"]) == (
        "dois passos",
        400,
        "Não há transições definidas para esta entidade",
    )
    assert b.situacao == 6


async def test_o_texto_da_recusa_e_o_do_primeiro_campo(chave):
    b = BlingFalso(recusa_direta=True, corpo=RECUSA_CAMPO)
    r = await lib.liberar_para_em_aberto(b, 1, origem="teste")
    assert (r.recusa_http, r.recusa_texto) == (400, "Transição de situação inválida")


async def test_mesma_situacao_ao_pedir_6_e_feito(chave):
    b = BlingFalso(situacao=6)  # o update_order_situacao de verdade devolve False
    r = await lib.liberar_para_em_aberto(b, 1, origem="teste")
    assert b.patches == [6] and b.gets == 0
    assert (r.ok, r.caminho, r.resultado) == (True, "direto", "ja_em_aberto")


async def test_erro_na_direta_e_ja_em_6_terminou(chave):
    b = BlingFalso(falha_em={6}, leitura=6)
    r = await lib.liberar_para_em_aberto(b, 1, origem="teste")
    assert b.patches == [6] and b.gets == 1  # nenhum outro PATCH
    assert (r.ok, r.caminho, r.resultado) == (True, "direto", "liberado")


async def test_erro_na_direta_e_outra_situacao_nao_mexe_e_registra(chave):
    b = BlingFalso(recusa_direta=True, leitura=12)
    with capture_logs() as logs:
        r = await lib.liberar_para_em_aberto(b, 1, pedido="1", origem="teste")
    assert b.patches == [6] and b.gets == 1
    assert (r.ok, r.resultado, r.situacao_lida) == (False, "outra_situacao", "12")
    [ev] = _eventos(logs)
    assert (ev["resultado"], ev["situacao_lida"], ev["http"]) == ("outra_situacao", "12", 400)


async def test_atendido_na_releitura_tambem_nao_mexe(chave):
    """Só 6 (terminou) e 83955 (dois passos) seguem; o resto, nem o 9, é tocado."""
    b = BlingFalso(recusa_direta=True, leitura=9)
    r = await lib.liberar_para_em_aberto(b, 1, origem="teste")
    assert b.patches == [6] and (r.ok, r.situacao_lida) == (False, "9")


async def test_releitura_que_falha_sobe_o_erro_da_direta(chave):
    b = BlingFalso(recusa_direta=True, leitura_falha=True)
    andamento = lib.Andamento()
    with pytest.raises(httpx.HTTPStatusError):
        await lib.liberar_para_em_aberto(b, 1, origem="teste", andamento=andamento)
    assert b.patches == [6] and andamento.passo == 6 and andamento.passou_por_atendido is False


async def test_dois_passos_que_caem_no_9_dizem_o_passo(chave):
    b = BlingFalso(recusa_direta=True, falha_em={9})
    andamento = lib.Andamento()
    with pytest.raises(httpx.ReadTimeout):
        await lib.liberar_para_em_aberto(b, 1, origem="teste", andamento=andamento)
    assert b.patches == [6, 9]
    assert (andamento.passo, andamento.passou_por_atendido) == (9, False)


async def test_dois_passos_que_caem_no_6_ficam_em_atendido(chave):
    class CaiNoSegundo6(BlingFalso):
        async def update_order_situacao(self, bling_id, situacao_id):
            if situacao_id == 6 and self.patches.count(6) == 1 and self.situacao == 9:
                self.patches.append(6)
                raise httpx.ReadTimeout("caiu")
            return await super().update_order_situacao(bling_id, situacao_id)

    b = CaiNoSegundo6(recusa_direta=True)
    andamento = lib.Andamento()
    with pytest.raises(httpx.ReadTimeout):
        await lib.liberar_para_em_aberto(b, 1, origem="teste", andamento=andamento)
    assert b.patches == [6, 9, 6] and b.situacao == 9
    assert (andamento.passo, andamento.passou_por_atendido) == (6, True)


async def test_chave_desligada_volta_aos_dois_passos(monkeypatch):
    monkeypatch.setattr(get_settings(), "pedido_liberacao_direta", False)
    b = BlingFalso()
    with capture_logs() as logs:
        r = await lib.liberar_para_em_aberto(b, 1, origem="teste")
    assert b.patches == [9, 6] and b.gets == 0
    assert (r.ok, r.caminho) == (True, "dois passos")
    [ev] = _eventos(logs)
    assert ev["motivo"] == "chave desligada"
    assert lib.passos_previstos() == "83955 → 9 → 6"


async def test_passos_previstos_com_a_chave_ligada(chave):
    assert lib.passos_previstos() == "83955 → 6 (recusada a direta: 83955 → 9 → 6)"
