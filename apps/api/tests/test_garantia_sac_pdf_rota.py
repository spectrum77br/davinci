# ruff: noqa: F811 — as fixtures importadas
"""M-901 (15/12/2026): GET /api/garantias/sac/{id}/pdf?partes=historico|laudo|tudo.

- acesso: o de /emails (403 para quem não lê o Atendimento, 404 fora do escopo, 403
  `sem_acesso_emails`); o e-mail privado não sai para quem não é admin;
- laudo: só o salvo (409 `sem_laudo`); o rascunho não imprime;
- só leitura, fora o "consultou" no log da garantia; sem venda, nem isso.

Todos os nomes, endereços e textos daqui são inventados."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.models import GarantiaLog, UserRole
from app.models.atendimento import AtendimentoConversa, AtendimentoMensagem
from app.models.garantia import GarantiaSac
from app.models.mail import MailMessage
from app.models.mail_atendimento import MailMessageMeta
from app.models.marca import Marca, MarcaEmail
from app.routers import garantias as rota
from app.services.atendimento import acesso
from tests.test_garantia_emails_m877 import (  # noqa: F401 — as fixtures
    CLIENTE,
    LE,
    OUTRO,
    PROTOCOLO,
    SAC,
    caixas,
    caso,
    correio,
    make_user,
)
from tests.test_garantia_sac_pdf import _corrido, _logo, _paginas
from tests.test_garantia_sac_rotas import _caso, _garantia

pytestmark = pytest.mark.asyncio

LAUDO = "LAUDO TÉCNICO DE GARANTIA\n\nConector refeito — o aparelho funciona."


async def _pdf(client, caso_id, partes="historico"):
    r = await client.get(f"/api/garantias/sac/{caso_id}/pdf", params={"partes": partes})
    assert r.status_code == 200, r.text
    return r


async def _recusa(client, caso_id, partes="historico"):
    r = await client.get(f"/api/garantias/sac/{caso_id}/pdf", params={"partes": partes})
    return r.status_code, r.json()["detail"]["code"]


async def _com_laudo(db, caso_id, *, status="salvo", texto=LAUDO, gerado=True):
    k = await db.get(GarantiaSac, caso_id)
    k.laudo_tecnico, k.laudo_status = texto, status
    k.laudo_gerado_em = datetime(2026, 12, 14, 18, 2, tzinfo=UTC) if gerado else None
    await db.commit()


async def _consultas(db):
    q = select(GarantiaLog.detalhe).where(GarantiaLog.acao == "consultou").order_by(GarantiaLog.id)
    return list(await db.scalars(q))


async def test_historico_com_a_venda(client, db, caso, correio, make_user, auth_as, monkeypatch):
    pedidos = []

    async def estoque(_session, vendas, *, ve_custo):
        pedidos.append(ve_custo)
        return {
            g.id: {"estoque_descricao": "Uranyx T8 Preto", "estoque_custo": 123.45} for g in vendas
        }

    monkeypatch.setattr(rota, "_estoque_das_vendas", estoque)
    k = await db.get(GarantiaSac, caso.id)
    k.custo = Decimal("123.45")
    await db.commit()
    do_fio = {"estado": "gravado", "conversa": caso.conversa_id}
    await correio(
        "O formulário", de="nao-responda@envio.exemplo.com.br", horas=0,
        mensagem_id=caso.mensagem_id, text="CPF cru do formulário", **do_fio,
    )  # fmt: skip
    await correio("Re", horas=2, text=f"Meu e-mail é {CLIENTE}. Segue a foto.", **do_fio)
    await correio("Resposta", de=SAC, para=CLIENTE, horas=1, enviado=True, text="Olá, Maria.")
    auth_as(await make_user(role=UserRole.ADMIN))

    r = await _pdf(client, caso.id)
    assert r.headers["content-type"] == "application/pdf"
    nome = f"garantia_{PROTOCOLO}_historico.pdf"
    assert r.headers["content-disposition"] == f'inline; filename="{nome}"'
    assert r.headers["cache-control"] == "private, no-store"
    assert r.headers["x-content-type-options"] == "nosniff"

    texto = _corrido(r.content)
    assert "Produto Uranyx T8 Preto Pedido" in texto and "MKT600001" in texto
    ordem = [
        texto.index(t)
        for t in (
            "Site · formulário do SAC",
            "SAC → Cliente Olá, Maria.",
            "Cliente → SAC Meu e-mail",
        )
    ]
    assert ordem == sorted(ordem)
    assert "Segue a foto." in texto
    for fora in ("CPF cru", CLIENTE, "123,45", "123.45", "Laudo técnico"):
        assert fora not in texto, fora
    assert pedidos == [False]  # o custo do Estoque nem é pedido
    assert await _consultas(db) == [f"imprimiu PDF (historico) {PROTOCOLO}"]


async def test_sem_o_estoque_fica_o_produto_da_lista(
    client,
    caso,
    correio,
    make_user,
    auth_as,
    monkeypatch,
):
    async def estoque(_session, vendas, *, ve_custo):
        return {g.id: {"estoque_descricao": None} for g in vendas}

    async def lista(_session, garantias):
        return {g.id: ("Uranyx T8 da lista", None, None) for g in garantias}

    monkeypatch.setattr(rota, "_estoque_das_vendas", estoque)
    monkeypatch.setattr(rota, "_produtos_das_vendas", lista)
    auth_as(await make_user(role=UserRole.ADMIN))
    assert "Produto Uranyx T8 da lista" in _corrido((await _pdf(client, caso.id)).content)


async def test_sem_venda_imprime_o_historico_e_nao_grava_log(
    client,
    db,
    caixas,
    make_user,
    auth_as,
):
    sem_venda = await _caso(db, protocolo="US-26-0103")
    auth_as(await make_user(role=UserRole.ADMIN))
    texto = _corrido((await _pdf(client, sem_venda.id)).content)
    assert "Pedido venda não reconhecida" in texto
    assert await _recusa(client, sem_venda.id, "laudo") == (409, "sem_laudo")
    assert await _consultas(db) == []


async def test_laudo_so_o_salvo(client, db, caso, correio, make_user, auth_as):
    auth_as(await make_user(role=UserRole.ADMIN))
    for status, texto in ((None, None), ("rascunho", LAUDO), ("salvo", "  "), ("salvo", None)):
        await _com_laudo(db, caso.id, status=status, texto=texto)
        for partes in ("laudo", "tudo"):
            r = await client.get(f"/api/garantias/sac/{caso.id}/pdf", params={"partes": partes})
            assert r.status_code == 409, (status, texto)
            assert r.json()["detail"] == {
                "code": "sem_laudo",
                "message": "Este caso ainda não tem laudo salvo.",
            }
        assert "Laudo" not in _corrido((await _pdf(client, caso.id)).content)
    await _com_laudo(db, caso.id)
    r = await _pdf(client, caso.id, "laudo")
    assert f'filename="garantia_{PROTOCOLO}_laudo.pdf"' in r.headers["content-disposition"]
    texto = _corrido(r.content)
    assert "Conector refeito — o aparelho funciona." in texto
    assert "Feito pelo Agente do Atendimento em 14/12/2026 15:02" in texto
    assert "Histórico" not in texto
    r = await _pdf(client, caso.id, "tudo")
    assert f'filename="garantia_{PROTOCOLO}_tudo.pdf"' in r.headers["content-disposition"]
    paginas = _paginas(r.content)
    assert "Histórico do atendimento" in paginas[0] and "Laudo técnico de garantia" in paginas[-1]
    assert (await _consultas(db))[-2:] == [
        f"imprimiu PDF (laudo) {PROTOCOLO}",
        f"imprimiu PDF (tudo) {PROTOCOLO}",
    ]
    # Escrito pela pessoa: sem a linha do Agente.
    await _com_laudo(db, caso.id, gerado=False)
    assert "Feito pelo" not in _corrido((await _pdf(client, caso.id, "laudo")).content)


async def test_partes_de_fora_422(client, caso, make_user, auth_as):
    auth_as(await make_user(role=UserRole.ADMIN))
    for params in ({"partes": "custo"}, {"partes": ""}, {}):
        r = await client.get(f"/api/garantias/sac/{caso.id}/pdf", params=params)
        assert r.status_code == 422, params


async def test_acesso_o_mesmo_dos_emails(
    client,
    db,
    caso,
    correio,
    make_user,
    auth_as,
    monkeypatch,
):
    de_outra_loja = await _caso(
        db, await _garantia(db, "600002", loja="L9"), protocolo="US-26-0102"
    )
    sem_venda = await _caso(db, protocolo="US-26-0103")
    auth_as(await make_user(permissions=LE))
    for k in (de_outra_loja.id, sem_venda.id, 999_999):
        assert await _recusa(client, k) == (404, "sac_nao_encontrado")
    assert (await _pdf(client, caso.id)).content.startswith(b"%PDF")

    # Outra pessoa escreveu no protocolo e ninguém decidiu ainda.
    conv = await db.get(AtendimentoConversa, caso.conversa_id)
    conv.dados = {"mail": {**conv.dados["mail"], "clientes": [CLIENTE, OUTRO]}}
    await db.commit()
    antes = await _consultas(db)
    for partes in ("historico", "laudo", "tudo"):  # antes do 409: não diz se há laudo
        assert await _recusa(client, caso.id, partes) == (403, "sem_acesso_emails")
    monkeypatch.setattr(acesso, "ve_garantia", lambda _u: False)
    assert await _recusa(client, caso.id) == (403, "forbidden")
    assert await _consultas(db) == antes


async def test_email_privado_nao_sai_para_quem_nao_e_admin(
    client,
    caso,
    correio,
    make_user,
    auth_as,
):
    do_fio = {"conversa": caso.conversa_id}
    await correio("Comum", horas=1, estado="gravado", text="Texto da equipe.", **do_fio)
    await correio("Privado", horas=2, estado="privado", text="Texto privado.", **do_fio)
    auth_as(await make_user(permissions=LE))
    texto = _corrido((await _pdf(client, caso.id)).content)
    assert "Texto da equipe." in texto and "Texto privado." not in texto
    auth_as(await make_user(role=UserRole.ADMIN))
    assert "Texto privado." in _corrido((await _pdf(client, caso.id)).content)


async def test_marca_pela_letra_do_protocolo(client, db, caso, make_user, auth_as):
    """A Charlots é `charlots-park` no protocolo; o nome, o logo e o e-mail estão na `poofy`."""
    dela, assina = (
        Marca(slug="charlots-park", nome="charlots park"),
        Marca(slug="poofy", nome="charlots"),
    )
    uranyx = Marca(slug="uranyx", nome="uranyx", logo=b"nao e imagem", logo_mime="image/png")
    db.add_all([dela, assina, uranyx])
    await db.flush()
    db.add_all(
        [
            MarcaEmail(marca_id=assina.id, tipo="sac", email="sac@charlots.com.br"),
            MarcaEmail(marca_id=assina.id, tipo="admin", email="admin@charlots.com.br"),
            MarcaEmail(marca_id=uranyx.id, tipo="sac", email=SAC),
        ]
    )
    await db.commit()
    charlots = await _caso(db, protocolo="CS-26-0104")
    locagil = await _caso(db, protocolo="LS-26-0105")
    auth_as(await make_user(role=UserRole.ADMIN))

    texto = _corrido((await _pdf(client, charlots.id)).content)
    assert "CHARLOTS SAC · sac@charlots.com.br" in texto and "PARK" not in texto
    # O logo ilegível não derruba: fica o nome.
    assert f"URANYX SAC · {SAC}" in _corrido((await _pdf(client, caso.id)).content)
    # A marca fora do cadastro ainda sai com o nome.
    assert "LOCAGIL SAC LS-26-0105" in _corrido((await _pdf(client, locagil.id)).content)
    assina.logo, assina.logo_mime = _logo(), "image/png"
    await db.commit()
    texto = _corrido((await _pdf(client, charlots.id)).content)
    assert "CHARLOTS" not in texto and "SAC · sac@charlots.com.br" in texto


async def test_so_grava_o_log(client, db, caso, correio, make_user, auth_as):
    await correio("Oi", horas=1, estado="gravado", conversa=caso.conversa_id)
    await _com_laudo(db, caso.id)
    auth_as(await make_user(role=UserRole.ADMIN))

    async def retrato():
        tabelas = (MailMessage, MailMessageMeta, AtendimentoConversa, AtendimentoMensagem)
        contas = [await db.scalar(select(func.count()).select_from(t)) for t in tabelas]
        for coluna in (
            MailMessage.updated_at,
            AtendimentoConversa.updated_at,
            GarantiaSac.updated_at,
        ):
            contas.append(await db.scalar(select(func.max(coluna))))
        return contas

    antes = await retrato()
    await _pdf(client, caso.id, "tudo")
    assert await retrato() == antes
    assert len(await _consultas(db)) == 1
