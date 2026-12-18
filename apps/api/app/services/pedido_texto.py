"""O pedido em TEXTO para a pessoa (Prévia 185, lote 2, aprovada pelo dono em 17/12/2026).

Regra: NOME da plataforma (o do cadastro, services/plataformas) + nº NA PLATAFORMA
("Shopee 2612162AWPSD54"); sem o nº da plataforma, o nº que o pedido já tem, sem a palavra Bling
("314711"); sem nenhum, "—". Só o que APARECE muda: as chaves internas (agrupamento, dedup, links)
seguem pelo pedido_bling.
"""

from __future__ import annotations

from typing import Any

from app.services.plataformas import nome_da_plataforma

SEM_PEDIDO = "—"


def _txt(valor: Any) -> str:
    if valor is None:
        return ""
    return str(getattr(valor, "value", valor)).strip()


def pedido_rotulo(
    plataforma: Any, numero_plataforma: Any, numero_hoje: Any, plataformas=None
) -> str:
    """ "Shopee 2612162AWPSD54"; sem o nº da plataforma, "314711"; sem nenhum, "—".

    O nome vem do cadastro de Plataforma ("mercadolivre"/"Shopee" viram o código); fora do
    cadastro, o texto como veio; sem plataforma, só o nº. `plataformas` = a lista já lida
    (`plataformas_do_cadastro`); sem ela, a última leitura deste processo (ou a reserva)."""
    mk = _txt(numero_plataforma)
    if mk:
        codigo = _txt(plataforma)
        nome = nome_da_plataforma(codigo, plataformas).strip() if codigo else ""
        return f"{nome} {mk}" if nome else mk
    return _txt(numero_hoje) or SEM_PEDIDO
