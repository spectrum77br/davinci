"""M-355 (03/12/2026): a consulta com que o ERP lê a lista "Tag de envio" (erp_local/tags_envio.py)
é a mesma lista de services/sku_tag_envio.tags_de_envio, lida no banco de teste. Só leitura."""

from __future__ import annotations

import json

from sqlalchemy.ext.asyncio import AsyncSession

from app.erp_local import tags_envio
from app.erp_local.core import LocalERP
from app.erp_local.numero import numero
from app.models.produto_cadastro import CHAVE_TAG_ENVIO, ProdutoCadastro, ProdutoCadastroTipo
from app.services.sku_tag_envio import tags_de_envio
from tests.conftest import TEST_SCHEMA


async def test_o_erp_le_a_mesma_lista_do_davinci(db: AsyncSession, tmp_path):
    async def ler():
        sql = tags_envio.TAGS_SQL.replace("davinci.", f'"{TEST_SCHEMA}".')
        connection = await db.connection()
        valor = (await connection.exec_driver_sql(sql)).scalar_one()
        return json.loads(valor) if isinstance(valor, str) else valor  # bling_mirror.read_local

    assert await ler() == []
    tag = ProdutoCadastroTipo(nome="Tag de envio", chave=CHAVE_TAG_ENVIO)
    outra = ProdutoCadastroTipo(nome="Cor", chave="cor")
    db.add_all([tag, outra])
    await db.flush()
    db.add_all(ProdutoCadastro(tipo_id=tag.id, nome=n) for n in (".ci", ".SP", ".ra"))
    db.add(ProdutoCadastro(tipo_id=outra.id, nome=".cor"))
    await db.commit()
    nomes = await ler()
    erp = LocalERP(tmp_path / "m355.sqlite3")
    tags_envio.atualizar(erp, lambda _sql: nomes)
    with erp.connection() as con:
        lidas = tags_envio.lidas(con)
    assert list(lidas) == await tags_de_envio(db) == [".ci", ".ra", ".sp"]
    assert numero("dg054.sp+a003.SP", lidas) == "dg054+a003"
