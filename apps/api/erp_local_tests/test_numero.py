"""M-354 (03/12/2026): o número do produto é o mesmo no servidor (erp_local/numero.py) e na tela
(static/product-number.js, numeroDoCodigo): os casos de numero_casos.json valem nos dois
(numero.cjs lê o mesmo arquivo)."""

import json
from pathlib import Path

from app.erp_local.numero import numero, tags_da_lista

CASOS = json.loads(Path(__file__).with_name("numero_casos.json").read_text(encoding="utf-8"))


def test_numero_do_servidor_com_os_casos_da_tela():
    for lista in CASOS:
        tags = tags_da_lista(",".join(lista["tags"]))
        for codigo, esperado in lista["casos"]:
            assert numero(codigo, tags) == esperado, (codigo, lista["tags"])
