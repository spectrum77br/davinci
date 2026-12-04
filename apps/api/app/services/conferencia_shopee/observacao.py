"""A Observação de cada conta na lista da Conferência (M-432, 04/12/2026)."""

from __future__ import annotations

import re

from app.services.conferencia_shopee import fila
from app.services.conferencia_shopee.contas_lidas import Situacao
from app.services.conferencia_shopee.periodos import no_fuso

# O mesmo status vem com textos diferentes do robô.
_DO_STATUS = {
    "deslogada": "conta deslogada no perfil",
    "sem_automacao": "o perfil é Firefox e o robô não abre",
}
_DO_ERRO = (
    (re.compile("profile does not exist", re.I), "o perfil não existe no AdsPower"),
    (re.compile("Shopee .*verificação"), "a Shopee abriu uma tela de verificação"),
)
# Id, e-mail e o nome do Bling não vão para a tela.
_NAO_MOSTRAR = re.compile(r"bling|@|\d{6}", re.I)


def _motivo(situacao: Situacao | None, marcada: bool) -> str | None:
    if situacao is None or situacao.falha is None:
        return None if marcada else "conta fora da conferência"
    if situacao.falha in _DO_STATUS:
        return _DO_STATUS[situacao.falha]
    # O que faltou por dia vem no fim do erro; só aparece se não há outro motivo.
    erro, _, por_dia = (situacao.motivo or "").partition(fila.POR_DIA)
    erro = erro.rstrip(" ·") or por_dia
    for padrao, texto in _DO_ERRO:
        if padrao.search(erro):
            return texto
    return "erro na leitura" if _NAO_MOSTRAR.search(erro) else erro[:80].rstrip()


def observacao_da_conta(situacao: Situacao | None, marcada: bool) -> str | None:
    """O texto da Observação; None = em dia. `situacao` None = sem coleta nenhuma."""
    if situacao is not None and situacao.em_dia:
        return "Sem conta de Ads" if situacao.sem_ads else None
    texto = "Nunca atualizado"
    if situacao is not None and situacao.lida_em is not None:
        texto = f"Atualizado em {no_fuso(situacao.lida_em):%d/%m/%Y}"
    motivo = _motivo(situacao, marcada)
    return f"{texto} — {motivo}" if motivo else texto
