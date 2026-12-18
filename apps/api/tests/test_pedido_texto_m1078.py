"""O pedido em texto (Prévia 185, lote 2, M-1078, 17/12/2026): nome da plataforma + nº na
plataforma; sem ele, o nº de hoje; sem nenhum, "—"."""

from __future__ import annotations

from app.models.enums import IntegrationPlatform
from app.services.pedido_texto import pedido_rotulo
from app.services.plataformas import RESERVA_PLATAFORMAS

CADASTRO = [
    {"codigo": "ml", "nome": "Mercado Livre", "ordem": 1, "simbolo": ""},
    {"codigo": "shopee", "nome": "Shopee", "ordem": 2, "simbolo": ""},
]


def test_com_o_numero_da_plataforma_vai_o_nome_do_cadastro():
    assert pedido_rotulo("shopee", "2612162AWPSD54", "314711", CADASTRO) == "Shopee 2612162AWPSD54"
    # "mercadolivre" e "Shopee" viram o código do cadastro
    assert pedido_rotulo("mercadolivre", " 2000015873341921 ", "1", CADASTRO) == (
        "Mercado Livre 2000015873341921"
    )
    assert pedido_rotulo("Shopee", "X1", None, CADASTRO) == "Shopee X1"
    # membro do enum: o valor
    assert pedido_rotulo(IntegrationPlatform.SHOPEE, "X2", "9", CADASTRO) == "Shopee X2"


def test_a_reserva_e_fora_do_cadastro_o_texto_como_veio():
    assert pedido_rotulo("tiktok", "5859", "292357", RESERVA_PLATAFORMAS) == "TikTok 5859"
    assert pedido_rotulo("lojinha", "A1", "1", CADASTRO) == "lojinha A1"


def test_sem_plataforma_so_o_numero_e_sem_numero_o_de_hoje():
    assert pedido_rotulo(None, "2612162AWPSD54", "314711") == "2612162AWPSD54"
    assert pedido_rotulo("", "2612162AWPSD54", "314711") == "2612162AWPSD54"
    assert pedido_rotulo("shopee", None, "314711", CADASTRO) == "314711"
    assert pedido_rotulo("shopee", "  ", " 313800 ", CADASTRO) == "313800"
    assert pedido_rotulo("shopee", None, None, CADASTRO) == "—"
    assert pedido_rotulo(None, "", "") == "—"
