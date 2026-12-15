"""O botão "NF" na conversa do caso do SAC (M-906, 15/12/2026).

O que estes testes seguram:

- a NF sai da venda ligada a ESTA conversa e só no CPF de quem mandou o
  formulário (o nº longo da plataforma liga sem olhar o CPF, e o nº do Bling se
  repete entre as lojas);
- quem não vê a loja da venda, ou o caso sem venda, recebe a frase de quem não
  tem pedido; só o administrador lê que a venda não foi reconhecida;
- sem CPF válido, ou com outra pessoa no protocolo, quem confere é a pessoa;
- quem só vê o site não baixa a NF; a resposta marca a chave da NF mandada;
- sem o escopo (o agente, o Zap) e na conversa que tem pedido, nada muda.

Postgres local e HTTP em processo; nenhum e-mail sai. Dados inventados.
"""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID

import pytest
from sqlalchemy import select

from app.deps.team_scope import TeamScope
from app.models import AtendimentoConversa, AtendimentoMensagem, GarantiaSac, UserRole
from app.services import garantia_sac as sac
from app.services.atendimento import danfe, escopo, painel
from tests.lojas_da_pessoa import dar_lojas
from tests.test_atendimento_danfe import AGORA, _nota, _pedido
from tests.test_atendimento_email_sites import BREVO_U, _com_os_enderecos_do_site, _pastas_dos_sites
from tests.test_atendimento_sites_pessoa import RESPONDE, VE
from tests.test_garantia_sac import _formulario
from tests.test_garantia_sac_rotas import _garantia
from tests.test_garantias_router import _loja_padrao
from tests.test_mail_ponte import _config, cena, entrar, meta_de, rodar  # noqa: F401
from tests.test_mail_responder import _jobs, _ligar_envio
from tests.test_mail_responder_anexo import PDF, _anexar

pytestmark = pytest.mark.lojas_por_pessoa

URL = "/api/atendimento"
CPF = "52998224725"  # o do `_formulario`
OUTRO_CPF = "11144477735"
CHAVE = "7" * 44
DE_HOJE = "A conversa não tem pedido ligado no Bling"
TUDO = TeamScope(unrestricted=True)


async def _caso(db, mundo, g=None, *, protocolo="US-26-0009", **formulario):
    """O formulário do SAC que entrou pela ponte e o caso dele, com a venda `g`."""
    texto = _formulario(protocolo=protocolo, **formulario)
    mid = await entrar(
        db,
        mundo.geral,
        pasta="*uranyx",
        de=BREVO_U,
        para=["sac@uranyx.com.br"],
        reply_to="maria@example.com",
        assunto=f"[{protocolo}] SAC — T8 — Maria",
        corpo=texto,
    )
    await rodar(db)
    conversa = await db.get(AtendimentoConversa, (await meta_de(db, mid)).conversa_id)
    db.add(
        GarantiaSac(
            conversa_id=conversa.id,
            protocolo=protocolo,
            recebido_em=AGORA,
            campos=sac.campos_do_formulario(texto),
            garantia_id=g.id if g else None,
            vinculo="pedido" if g else None,
        )
    )
    await db.commit()
    return conversa


@pytest.fixture
async def sites(db, cena):  # noqa: F811
    await _com_os_enderecos_do_site(db, cena)
    await _pastas_dos_sites(db, cena)
    await _ligar_envio(db, cena.geral)
    return cena


@pytest.fixture
def pessoa(db, make_user, auth_as):
    """Quem não é admin, dos sites; com a loja "L1" (a da venda) ou sem ela."""

    async def _f(permissoes=RESPONDE, *, loja=True):
        u = await make_user(role=UserRole.USER, permissions=permissoes)
        if loja:
            integ, ficha = await _loja_padrao(db)
            await dar_lojas(db, u, integ, escopo.chave(escopo.FICHA, ficha.id))
        auth_as(u)
        return u

    return _f


async def _erro(client, conversa) -> tuple[str, str]:
    """O `code` e a frase do GET /nf (404); o painel diz a MESMA frase, sem número."""
    r = await client.get(f"{URL}/conversas/{conversa.id}/nf")
    assert r.status_code == 404, r.text
    assert not {"x-nf-numero", "x-nf-chave"} & set(r.headers)
    d = r.json()["detail"]
    p = await client.get(f"{URL}/conversas/{conversa.id}/painel")
    assert p.status_code == 200, p.text
    foto = p.json()["envio_foto"]
    assert (foto["nf_numero"], foto["nf_motivo"]) == (None, d["detail"])
    return d["code"], d["detail"]


async def _numero(client, conversa) -> str:
    r = await client.get(f"{URL}/conversas/{conversa.id}/nf")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == PDF and r.content.startswith(b"%PDF-")
    foto = (await client.get(f"{URL}/conversas/{conversa.id}/painel")).json()["envio_foto"]
    assert foto["pode"] is True, foto
    assert (foto["nf_numero"], foto["nf_motivo"]) == (r.headers["x-nf-numero"], None)
    return r.headers["x-nf-numero"]


# ─────────────── a NF da venda ligada ───────────────


@pytest.mark.parametrize("admin", [True, False])
async def test_a_nf_da_venda_ligada_no_cpf_do_formulario(db, sites, client, auth_as, pessoa, admin):
    g = await _garantia(db)
    await _nota(db, g.pedido_bling, "2611", "1000.00", chave=CHAVE, destinatario_doc=CPF)
    conversa = await _caso(db, sites, g)
    if admin:
        auth_as(sites.dono)
    else:
        await pessoa()
    assert await _numero(client, conversa) == "2611"
    r = await client.get(f"{URL}/conversas/{conversa.id}/nf")
    assert r.headers["x-nf-chave"] == CHAVE and r.headers["cache-control"] == "no-store"

    # A pessoa anexa e responde: a mensagem guarda a chave da NF que foi.
    r = await _anexar(
        client, conversa.id, [("NF_2611.pdf", r.content, PDF)], "Segue a NF.", nf_chave=CHAVE
    )
    assert r.status_code == 200, r.text
    m = await db.get(AtendimentoMensagem, UUID(r.json()["mensagem"]["id"]))
    assert m.payload["nf"] == {"chave": CHAVE, "automatica": False}
    assert len(await _jobs(db)) == 1


async def test_a_nf_em_outro_cpf_nunca_sai(db, sites, client, auth_as):
    """A venda ligada pelo nº longo, com a NF no nome de outra pessoa (ou sem o CPF lido)."""
    g = await _garantia(db)
    await _nota(db, g.pedido_bling, "2611", "1000.00", chave="1" * 44, destinatario_doc=OUTRO_CPF)
    await _nota(db, g.pedido_bling, "2612", "1000.00", chave="2" * 44, destinatario_doc=None)
    conversa = await _caso(db, sites, g)
    auth_as(sites.dono)
    assert await _erro(client, conversa) == (
        "nf_outro_cpf",
        f"A NF do pedido {g.pedido_bling} não está no CPF do formulário. Confira no Bling e "
        "anexe pelo botão Anexar.",
    )
    # A de embalagem no CPF certo não vale; a cheia no CPF certo sai, mesmo mais velha.
    await _nota(db, g.pedido_bling, "2613", "10.00", chave="3" * 44, destinatario_doc=CPF)
    assert (await _erro(client, conversa))[0] == "nf_outro_cpf"
    await _nota(
        db,
        g.pedido_bling,
        "2600",
        "1000.00",
        chave="4" * 44,
        quando=AGORA - timedelta(days=9),
        destinatario_doc=CPF,
    )
    assert await _numero(client, conversa) == "2600"


async def test_sem_nf_ou_cancelado_a_frase_e_a_de_sempre(db, sites, client, auth_as):
    auth_as(sites.dono)
    g = await _garantia(db)
    conversa = await _caso(db, sites, g)
    code, frase = await _erro(client, conversa)
    assert code == "nf_nao_chegou" and g.pedido_bling in frase
    cancelada = await _garantia(db, "600002", situacao="12")
    await _nota(db, "600002", "2614", "1000.00", chave=CHAVE, destinatario_doc=CPF)
    conversa = await _caso(db, sites, cancelada, protocolo="US-26-0010")
    assert (await _erro(client, conversa))[0] == "nf_pedido_cancelado"


# ─────────────── de quem é a venda, e quem pode ver ───────────────


async def test_sem_a_venda_so_o_admin_le_que_ela_nao_foi_reconhecida(
    db, sites, client, auth_as, pessoa
):
    conversa = await _caso(db, sites)
    auth_as(sites.dono)
    assert await _erro(client, conversa) == (
        "nf_sem_pedido",
        "A venda deste caso não foi reconhecida; vincule a venda para anexar a NF.",
    )
    await pessoa()
    code, frase = await _erro(client, conversa)
    assert code == "nf_sem_pedido" and frase.startswith(DE_HOJE)


@pytest.mark.parametrize("loja", ["L9", None])
async def test_a_venda_de_loja_que_a_pessoa_nao_ve(db, sites, client, auth_as, pessoa, loja):
    """A pessoa do site responde o chamado, mas a venda é de loja fora das dela (ou sem loja)."""
    g = await _garantia(db, loja=loja)
    await _nota(db, g.pedido_bling, "2611", "1000.00", chave=CHAVE, destinatario_doc=CPF)
    conversa = await _caso(db, sites, g)
    await pessoa()
    code, frase = await _erro(client, conversa)
    assert code == "nf_sem_pedido" and frase.startswith(DE_HOJE)
    assert g.pedido_bling not in frase
    auth_as(sites.dono)
    assert await _numero(client, conversa) == "2611"


async def test_sem_loja_nenhuma_a_venda_nao_aparece(db, sites, client, pessoa):
    g = await _garantia(db)
    await _nota(db, g.pedido_bling, "2611", "1000.00", chave=CHAVE, destinatario_doc=CPF)
    conversa = await _caso(db, sites, g)
    await pessoa(loja=False)
    code, frase = await _erro(client, conversa)
    assert code == "nf_sem_pedido" and frase.startswith(DE_HOJE)


async def test_quem_so_ve_o_site_nao_baixa_a_nf(db, sites, client, pessoa):
    g = await _garantia(db)
    await _nota(db, g.pedido_bling, "2611", "1000.00", chave=CHAVE, destinatario_doc=CPF)
    conversa = await _caso(db, sites, g)
    await pessoa(VE)
    r = await client.get(f"{URL}/conversas/{conversa.id}/nf")
    assert r.status_code == 403 and r.json()["detail"]["code"] == "somente_leitura"
    foto = (await client.get(f"{URL}/conversas/{conversa.id}/painel")).json()["envio_foto"]
    assert foto["pode"] is False and foto["nf_numero"] is None
    await pessoa({})
    assert (await client.get(f"{URL}/conversas/{conversa.id}/nf")).status_code in (403, 404)


# ─────────────── o CPF e quem escreveu ───────────────


@pytest.mark.parametrize("cpf", ["—", "529.982.247-26"])
async def test_sem_cpf_valido_no_formulario(db, sites, client, auth_as, cpf):
    g = await _garantia(db)
    await _nota(db, g.pedido_bling, "2611", "1000.00", chave=CHAVE, destinatario_doc=CPF)
    conversa = await _caso(db, sites, g, cpf=cpf)
    auth_as(sites.dono)
    assert await _erro(client, conversa) == (
        "nf_sem_cpf",
        "O formulário não tem CPF válido para conferir a NF. Anexe pelo botão Anexar.",
    )


@pytest.mark.parametrize(
    "mail",
    [
        *({"alertas": [a]} for a in sorted(sac.ALERTAS_DE_OUTRA_PESSOA)),
        {"clientes": ["maria@example.com", "outra@example.com"]},
    ],
)
async def test_outra_pessoa_no_protocolo(db, sites, client, auth_as, mail):
    g = await _garantia(db)
    await _nota(db, g.pedido_bling, "2611", "1000.00", chave=CHAVE, destinatario_doc=CPF)
    conversa = await _caso(db, sites, g)
    conversa.dados = {**conversa.dados, "mail": {**conversa.dados["mail"], **mail}}
    await db.commit()
    auth_as(sites.dono)
    assert await _erro(client, conversa) == (
        "nf_outra_pessoa",
        "Outra pessoa escreveu neste protocolo. Confira para quem vai e anexe pelo botão Anexar.",
    )


# ─────────────── o que não muda ───────────────


async def test_a_nf_de_um_caso_nao_vai_para_o_outro(db, sites, client, auth_as):
    g = await _garantia(db)
    await _nota(db, g.pedido_bling, "2611", "1000.00", chave=CHAVE, destinatario_doc=CPF)
    com = await _caso(db, sites, g)
    sem = await _caso(db, sites, protocolo="US-26-0010")
    auth_as(sites.dono)
    assert await _numero(client, com) == "2611"
    assert (await _erro(client, sem))[0] == "nf_sem_pedido"
    # A conversa do site sem caso nenhum: a frase de hoje, até para o administrador.
    await db.delete(await db.scalar(select(GarantiaSac).where(GarantiaSac.conversa_id == com.id)))
    await db.commit()
    code, frase = await _erro(client, com)
    assert code == "nf_sem_pedido" and frase.startswith(DE_HOJE)


async def test_sem_o_escopo_e_a_de_sempre(db, sites):
    """O agente e o Zap (sem escopo) não passam a achar a venda do caso."""
    g = await _garantia(db)
    await _nota(db, g.pedido_bling, "2611", "1000.00", chave=CHAVE, destinatario_doc=CPF)
    conversa = await _caso(db, sites, g)
    for busca in (danfe.nf_da_conversa, danfe.nf_para_anexar):
        with pytest.raises(danfe.NfIndisponivel) as e:
            await busca(db, conversa)
        assert e.value.code == "nf_sem_pedido" and e.value.detail.startswith(DE_HOJE)
    s = await painel.situacao_da_foto(db, conversa)
    assert s["nf_numero"] is None and s["nf_motivo"].startswith(DE_HOJE)
    assert (await danfe.nf_para_anexar(db, conversa, escopo=TUDO)).numero == "2611"


async def test_a_conversa_com_pedido_usa_so_o_pedido_dela(db, sites, monkeypatch):
    """Com pedido na conversa, o caso não entra: nem quando a NF do pedido dela falta."""
    g = await _garantia(db)
    await _nota(db, g.pedido_bling, "2611", "1000.00", chave=CHAVE, destinatario_doc=CPF)
    conversa = await _caso(db, sites, g)
    await _pedido(db, "900201", "MKT900201", "300.00")

    async def _o_dela(_session, _conversa):
        return "900201"

    monkeypatch.setattr(danfe, "_pedido_bling_da_conversa", _o_dela)
    with pytest.raises(danfe.NfIndisponivel) as e:
        await danfe.nf_para_anexar(db, conversa, escopo=TUDO)
    assert e.value.code == "nf_nao_chegou" and "900201" in e.value.detail
    # A da conversa não pede CPF (como hoje).
    await _nota(db, "900201", "31", "300.00", chave="8" * 44, destinatario_doc=OUTRO_CPF)
    assert (await danfe.nf_para_anexar(db, conversa, escopo=TUDO)).numero == "31"
