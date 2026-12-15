"""M-877 (14/12/2026): GET /api/garantias/sac/{id}/emails — os e-mails trocados com o cliente
de cada formulário da aba Garantia do Atendimento, de qualquer caixa e pasta gravada.

- acesso: o da lista (403 para quem não lê o Atendimento, 404 fora do escopo, 403
  `sem_acesso_emails` para quem não lê a conversa do caso);
- junta, sem repetir, (a) a conversa do formulário, (b) as outras do cliente e (c) o que está sem
  conversa (o protocolo no assunto, ou o cliente em De/Para/Cc/Reply-To);
- esconde de todos a lixeira local e o duplicado; de quem não é admin, o privado e o de segurança,
  pelo estado da ponte e pelo selo do índice.

Todos os nomes, endereços e assuntos daqui são inventados.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.models import UserRole
from app.models.atendimento import AtendimentoConversa
from app.models.garantia import GarantiaSac
from app.models.mail import MailMailbox, MailMessage
from app.models.mail_admin import MailLixeira
from app.models.mail_atendimento import MailCaixaIndice, MailMessageMeta
from app.security.cipher import encrypt_json
from app.services import garantia_emails, mail_central
from app.services.atendimento import acesso, escopo
from tests.conftest import _make_user
from tests.lojas_da_pessoa import dar_lojas
from tests.test_garantia_sac_rotas import _caso, _garantia
from tests.test_garantias_router import _loja_padrao

pytestmark = pytest.mark.asyncio

CLIENTE = "maria@example.com"  # o e-mail do `_formulario` dos testes do SAC
OUTRO = "joana@example.com"
SAC = "sac@uranyx.com.br"
PROTOCOLO = "US-26-0101"
LE = {"atendimento": {"view": True}}


@pytest.fixture
def make_user(db):
    """Quem não é admin vem só com a loja "L1" (a da garantia do caso): escopo restrito."""

    async def _f(**kwargs):
        u = await _make_user(db, **kwargs)
        if u.role != UserRole.ADMIN:
            _integ, ficha = await _loja_padrao(db)
            await dar_lojas(db, u, escopo.chave(escopo.FICHA, ficha.id))
        return u

    return _f


@pytest.fixture
async def caixas(db):
    """Duas caixas (a geral das lojas e a particular de outra pessoa)."""
    feitas = []
    for rotulo, principal, aliases in (
        ("Geral", "geral@tuta.com", [SAC]),
        ("Particular", "dono@tuta.com", []),
    ):
        dono = await _make_user(db, role=UserRole.ADMIN)
        caixa = MailMailbox(
            owner_user_id=dono.id,
            label=rotulo,
            config_enc=encrypt_json({"address": principal, "aliases": aliases}),
            agent_token_hash=mail_central.token_hash(uuid.uuid4().hex),
        )
        db.add(caixa)
        feitas.append(caixa)
    await db.commit()
    return feitas


class Correio:
    """Grava e-mails inventados no jeito da Central, da ponte e do índice."""

    def __init__(self, db, caixa, base):
        self.db, self.caixa, self.base = db, caixa, base

    async def __call__(
        self,
        assunto,
        *,
        de=CLIENTE,
        para=SAC,
        horas=1.0,
        enviado=False,
        conversa=None,
        estado=None,
        motivo=None,
        protocolo=None,
        selo="site",
        seguranca=False,
        pasta="INBOX",
        caixa=None,
        mensagem_id=None,
        anexos=0,
        **conteudo,
    ) -> str:
        """`estado=None` = sem meta (a ponte não leu); `selo=None` = sem índice."""
        caixa = caixa or self.caixa
        quando = self.base + timedelta(hours=horas)
        bruto = conteudo.pop("bruto", None)
        msg = MailMessage(
            mailbox_id=caixa.id,
            source_id=uuid.uuid4().hex,
            direction="sent" if enviado else "inbound",
            received_at=quando,
            attachment_count=anexos,
            content_enc=bruto
            or encrypt_json(
                {
                    "from_address": de,
                    "from_name": "Nome Inventado",
                    "to": [para],
                    "subject": assunto,
                    "text": "Texto inventado.",
                    "folder": "Sent" if enviado else pasta,
                    "message_id": f"<{uuid.uuid4().hex}@teste>",
                    **conteudo,
                }
            ),
        )
        self.db.add(msg)
        await self.db.flush()
        if estado is not None:
            self.db.add(
                MailMessageMeta(
                    message_id=msg.id,
                    mailbox_id=caixa.id,
                    estado=estado,
                    motivo=motivo,
                    protocolo=protocolo,
                    conversa_id=conversa,
                    mensagem_id=mensagem_id,
                )
            )
        if selo is not None:
            self.db.add(
                MailCaixaIndice(
                    message_id=msg.id,
                    mailbox_id=caixa.id,
                    recebido_em=quando,
                    pasta_chave="s1",
                    pasta_tipo="1",
                    seguranca=seguranca,
                    selo=selo,
                    marca_id=uuid.uuid4() if selo == "site" else None,
                    fonte_em=quando,
                    base="teste",
                    regras_versao=1,
                )
            )
        await self.db.commit()
        return str(msg.id)


@pytest.fixture
async def caso(db):
    return await _caso(db, await _garantia(db))


@pytest.fixture
async def correio(db, caixas, caso):
    return Correio(db, caixas[0], caso.recebido_em)


async def _conversa(db, externo, *, comprador=None, clientes=None):
    mail = {"marca": "uranyx"}
    if clientes is not None:
        mail["clientes"] = clientes
    c = AtendimentoConversa(
        plataforma="site",
        canal="email",
        externo_id=externo,
        comprador_id=comprador,
        dados={"mail": mail},
    )
    db.add(c)
    await db.commit()
    return c.id


async def _emails(client, caso_id):
    r = await client.get(f"/api/garantias/sac/{caso_id}/emails")
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["total"] == len(corpo["itens"])
    return corpo["itens"]


async def _assuntos(client, caso_id):
    return [i["assunto"] for i in await _emails(client, caso_id)]


# ── Juntar sem repetir ───────────────────────────────────────────────────────


async def test_junta_a_conversa_as_outras_e_o_sem_conversa(
    client, db, caso, correio, make_user, auth_as
):
    """a, b e c do mais novo para o mais antigo, cada e-mail uma vez só."""
    do_fio = {"estado": "gravado", "conversa": caso.conversa_id}
    form = await correio(
        f"[{PROTOCOLO}] SAC", de="nao-responda@envio.exemplo.com.br", horas=0,
        mensagem_id=caso.mensagem_id, pasta="INBOX/*uranyx", anexos=2, **do_fio,
    )  # fmt: skip
    await correio(f"Re: [{PROTOCOLO}] SAC", horas=1, **do_fio)
    # b: a conversa em que ele é o comprador e a que juntou o e-mail dele — mesmo antigas.
    pelo_comprador = await _conversa(db, "mail-fio:1", comprador=CLIENTE)
    await correio("Dúvida antes da compra", horas=-900, estado="gravado", conversa=pelo_comprador)
    pela_lista = await _conversa(db, "mail-fio:2", comprador=OUTRO, clientes=[OUTRO, CLIENTE])
    await correio("Chamado que juntou os dois", horas=2, estado="sem_loja", conversa=pela_lista)
    # c: sem conversa. O enviado do SAC entra pelo Para (a ponte não grava o protocolo nele)…
    enviado = {"de": SAC, "enviado": True}
    fora_do_fio = {"estado": "ignorado", "motivo": "enviado_sem_conversa"}
    await correio("Sobre o seu aparelho", para=CLIENTE.upper(), horas=3, **enviado, **fora_do_fio)
    # …ou pelo protocolo no assunto, mesmo para outro endereço; e o que a ponte nem leu.
    await correio(f"RES: [{PROTOCOLO}]", para="filho@example.com", horas=4, **enviado)
    await correio("Cópia para ele", de=OUTRO, para=SAC, cc=[f"Maria <{CLIENTE}>"], horas=5)
    await correio("Responder para ele", de=OUTRO, reply_to=CLIENTE, horas=6)
    await correio("Do cliente, na pasta que só conta", horas=7, estado="ignorado",
                  motivo="pasta_so_contar")  # fmt: skip

    auth_as(await make_user(role=UserRole.ADMIN))
    itens = await _emails(client, caso.id)
    assert [i["assunto"] for i in itens] == [
        "Do cliente, na pasta que só conta",
        "Responder para ele",
        "Cópia para ele",
        f"RES: [{PROTOCOLO}]",
        "Sobre o seu aparelho",
        "Chamado que juntou os dois",
        f"Re: [{PROTOCOLO}] SAC",
        f"[{PROTOCOLO}] SAC",
        "Dúvida antes da compra",
    ]
    assert len({i["id"] for i in itens}) == len(itens)
    assert set(itens[0]) == {
        "id", "recebido_em", "direcao", "de", "de_nome", "assunto", "pasta", "tem_anexos",
    }  # fmt: skip
    do_form = next(i for i in itens if i["id"] == form)
    assert (do_form["direcao"], do_form["pasta"], do_form["tem_anexos"]) == (
        "inbound", "*uranyx", True,
    )  # fmt: skip
    assert do_form["de"] == "nao-responda@envio.exemplo.com.br"
    assert do_form["de_nome"] == "Nome Inventado"
    resposta = next(i for i in itens if i["assunto"] == "Sobre o seu aparelho")
    assert (resposta["direcao"], resposta["de"], resposta["pasta"], resposta["tem_anexos"]) == (
        "sent", SAC, "Enviados", False,
    )  # fmt: skip


async def test_nao_traz_email_de_outra_pessoa(client, db, caso, correio, make_user, auth_as):
    await correio("O formulário", horas=0, estado="gravado", conversa=caso.conversa_id)
    alheia = await _conversa(db, "mail-protocolo:US-26-0101:outra", comprador=OUTRO)
    # O mesmo protocolo mandado por outra cliente abre outra conversa: não é dele.
    await correio(f"[{PROTOCOLO}] SAC", de=OUTRO, horas=1, estado="gravado", conversa=alheia,
                  protocolo=PROTOCOLO)  # fmt: skip
    # Sem conversa: nem pelo `meta.protocolo`, nem por protocolo parecido ou de outro caso.
    await correio("Sem o número", de=OUTRO, horas=2, estado="ignorado", protocolo=PROTOCOLO)
    await correio("[US-26-01012] SAC", de=OUTRO, horas=3)
    await correio("[US-26-0102] SAC", de=OUTRO, horas=4)
    await correio("Endereço parecido", de=f"x{CLIENTE}", horas=5)
    # Sem conversa, de mais de um dia antes do formulário.
    await correio("Antigo demais", horas=-24.1)
    await correio("Na véspera", horas=-23.9)
    auth_as(await make_user(role=UserRole.ADMIN))
    assert await _assuntos(client, caso.id) == ["O formulário", "Na véspera"]


async def test_a_copia_do_mesmo_email_entra_uma_vez(
    client, caso, caixas, correio, make_user, auth_as
):
    """O duplicado que a ponte marcou fica fora; a cópia que ela não marca (sem conversa, em
    outra caixa ou pasta) também: fica a da conversa e, senão, a enviada."""
    mid = {"message_id": "<form@teste>"}
    do_fio = {"estado": "gravado", "conversa": caso.conversa_id}
    form = await correio(f"[{PROTOCOLO}] SAC", horas=0, mensagem_id=caso.mensagem_id, **mid,
                         **do_fio)  # fmt: skip
    await correio(f"[{PROTOCOLO}] SAC", horas=0.1, enviado=True, **mid)
    await correio(f"[{PROTOCOLO}] SAC", horas=0.2, caixa=caixas[1], estado="duplicado")
    resposta = {"de": SAC, "para": CLIENTE, "message_id": "<resposta@teste>"}
    await correio("A resposta", horas=1.1, caixa=caixas[1], **resposta)
    saiu = await correio("A resposta", horas=1, enviado=True, **resposta)
    # Sem Message-ID não há como dizer que é cópia: os dois ficam.
    await correio("Sem id", horas=2, message_id="")
    await correio("Sem id", horas=3, message_id="")
    auth_as(await make_user(role=UserRole.ADMIN))
    itens = await _emails(client, caso.id)
    assert [i["assunto"] for i in itens] == ["Sem id", "Sem id", "A resposta", f"[{PROTOCOLO}] SAC"]
    assert [i["id"] for i in itens[2:]] == [saiu, form]


async def test_assunto_com_link_de_acesso_e_o_email_que_nao_abre(
    client, caso, correio, make_user, auth_as
):
    do_fio = {"estado": "gravado", "conversa": caso.conversa_id}
    link = "https://loja.exemplo.com/reset-password?token=abc123"
    await correio(f"Redefinir senha {link}", horas=1, text="Para trocar a senha.", **do_fio)
    await correio("", horas=2, bruto=b"0123456789ab-estragado", **do_fio)
    await correio("", horas=3, bruto=b"0123456789ab-estragado")  # sem conversa: não é de ninguém
    auth_as(await make_user(role=UserRole.ADMIN))
    estragado, com_link = await _emails(client, caso.id)
    assert (estragado["assunto"], estragado["de"]) == ("(não foi possível ler)", None)
    assert "abc123" not in com_link["assunto"] and com_link["assunto"].startswith("Redefinir senha")


# ── O que se esconde ─────────────────────────────────────────────────────────


async def test_lixeira_e_duplicado_fora_para_todos(client, db, caso, correio, make_user, auth_as):
    await correio("O formulário", horas=0, estado="gravado", conversa=caso.conversa_id)
    na_lixeira = await correio("Excluído no DaVinci", horas=1)
    db.add(MailLixeira(message_id=uuid.UUID(na_lixeira), excluido_em=datetime.now(UTC)))
    restaurado = await correio("Restaurado", horas=2)
    db.add(MailLixeira(message_id=uuid.UUID(restaurado), excluido_em=None))
    await db.commit()
    await correio("Cópia de outra caixa", horas=3, estado="duplicado")
    for quem in ({"role": UserRole.ADMIN}, {"permissions": LE}):
        auth_as(await make_user(**quem))
        assert await _assuntos(client, caso.id) == ["Restaurado", "O formulário"]


async def test_privado_e_seguranca_fora_para_quem_nao_e_admin(
    client, caso, caixas, correio, make_user, auth_as
):
    """O admin vê tudo; os outros, só o que é das lojas e dos sites: nem o que a ponte marcou,
    nem o que ela não chegou a marcar e o índice sabe, nem o que ninguém leu ainda."""
    await correio("O formulário", horas=0, estado="gravado", conversa=caso.conversa_id, selo=None)
    pessoal = {"caixa": caixas[1], "selo": "privado"}
    escondidos = [
        ("Privado pela ponte", {"estado": "privado", "motivo": "nao_e_alias_de_loja", **pessoal}),
        ("Segurança pela ponte", {"estado": "seguranca", "motivo": "codigo_ou_acesso"}),
        # A ponte parou antes da regra de segurança: só o índice sabe.
        ("Código em pasta que só conta", {"estado": "ignorado", "motivo": "pasta_so_contar",
                                          "seguranca": True}),
        ("Privado sem passar pela ponte", pessoal),
        ("Privado em pasta que só conta", {"estado": "ignorado", "motivo": "pasta_so_contar",
                                           **pessoal}),
        ("Ninguém leu ainda", {"selo": None}),
    ]  # fmt: skip
    visiveis = [
        ("De site", {"estado": "ignorado", "motivo": "enviado_sem_conversa"}),
        ("De loja sem ficha", {"selo": "sem_loja"}),
        # A ponte leu depois da regra de segurança e disse que não é: vale ela.
        ("A ponte liberou", {"estado": "ignorado", "motivo": "enviado_sem_conversa",
                             "seguranca": True}),
    ]  # fmt: skip
    for n, (assunto, como) in enumerate([*escondidos, *visiveis]):
        await correio(assunto, horas=n + 1, **como)
    auth_as(await make_user(role=UserRole.ADMIN))
    do_admin = await _assuntos(client, caso.id)
    assert set(do_admin) == {a for a, _ in [*escondidos, *visiveis]} | {"O formulário"}
    auth_as(await make_user(permissions=LE))
    assert await _assuntos(client, caso.id) == [
        "A ponte liberou", "De loja sem ficha", "De site", "O formulário",
    ]  # fmt: skip


async def test_privado_e_seguranca_na_conversa_tambem_ficam_fora(
    client, caso, correio, make_user, auth_as
):
    do_fio = {"conversa": caso.conversa_id}
    await correio("O formulário", horas=0, estado="gravado", **do_fio)
    await correio("Privado", horas=1, estado="privado", **do_fio)
    await correio("Segurança", horas=2, estado="seguranca", **do_fio)
    auth_as(await make_user(permissions=LE))
    assert await _assuntos(client, caso.id) == ["O formulário"]
    auth_as(await make_user(role=UserRole.ADMIN))
    assert await _assuntos(client, caso.id) == ["Segurança", "Privado", "O formulário"]


async def test_quem_ve_a_linha_ve_os_mesmos_emails_do_admin(
    client, db, caso, correio, make_user, auth_as
):
    """Sem recorte por conversa nem por loja: a conversa do site não tem loja, e a outra do
    cliente pode ser de uma loja que não é da pessoa."""
    await correio("O formulário", horas=0, estado="gravado", conversa=caso.conversa_id)
    outra = await _conversa(db, "mail-fio:9", comprador=CLIENTE)
    await correio("De outra loja", horas=1, estado="gravado", conversa=outra)
    await correio("A resposta", de=SAC, para=CLIENTE, horas=2, enviado=True, estado="ignorado",
                  motivo="enviado_sem_conversa")  # fmt: skip
    auth_as(await make_user(role=UserRole.ADMIN))
    do_admin = await _emails(client, caso.id)
    assert len(do_admin) == 3
    auth_as(await make_user(permissions=LE))
    linhas = (await client.get("/api/garantias/sac/formularios")).json()["itens"]
    assert [i["id"] for i in linhas] == [caso.id]
    assert await _emails(client, caso.id) == do_admin


async def test_endereco_nosso_no_formulario_nao_traz_os_outros_clientes(
    client, db, caso, correio, make_user, auth_as
):
    """Quem digita sac@ (ou um "não responda") no formulário não é achado por esse endereço:
    ele está em todos os e-mails de todos os clientes. Vale só a conversa e o protocolo."""
    await correio("O formulário", horas=0, estado="gravado", conversa=caso.conversa_id)
    await correio("De outra cliente", de=OUTRO, para=SAC, horas=1)
    await correio("Aviso", de="noreply@example.com", horas=2)
    await correio(f"Re: [{PROTOCOLO}]", de=OUTRO, horas=3)
    auth_as(await make_user(role=UserRole.ADMIN))
    for digitado in (f" {SAC.upper()} ", "noreply@example.com", "não tenho", "", None):
        k = await db.get(GarantiaSac, caso.id)
        k.campos = {**k.campos, "email": digitado}
        await db.commit()
        assert await _assuntos(client, caso.id) == [f"Re: [{PROTOCOLO}]", "O formulário"], digitado
    k.campos = {**k.campos, "email": f"  {CLIENTE.title()} "}
    await db.commit()
    await correio("Do cliente", horas=4)
    assert (await _assuntos(client, caso.id))[0] == "Do cliente"


# ── Os limites ───────────────────────────────────────────────────────────────


async def test_os_enviados_sao_lidos_antes_do_limite(
    client, caso, correio, make_user, auth_as, monkeypatch
):
    """Em produção o limite de leitura cobre ~6 dias de recebidos: a resposta do SAC não some."""
    monkeypatch.setattr(garantia_emails, "SEM_CONVERSA_MAX", 4)
    monkeypatch.setattr(garantia_emails, "LOTE", 3)
    await correio("A resposta", de=SAC, para=CLIENTE, horas=1, enviado=True)
    await correio("Recebido antigo", horas=2)
    for n in range(3):
        await correio(f"Recebido {n}", horas=3 + n)
    auth_as(await make_user(role=UserRole.ADMIN))
    assert await _assuntos(client, caso.id) == [
        "Recebido 2", "Recebido 1", "Recebido 0", "A resposta",
    ]  # fmt: skip


async def test_no_maximo_200_do_mais_novo(client, caso, correio, make_user, auth_as, monkeypatch):
    assert (garantia_emails.ITENS_MAX, garantia_emails.SEM_CONVERSA_MAX) == (200, 2000)
    monkeypatch.setattr(garantia_emails, "ITENS_MAX", 3)
    for n in range(3):
        await correio(f"Na conversa {n}", horas=n, estado="gravado", conversa=caso.conversa_id)
        await correio(f"Sem conversa {n}", horas=n + 0.5)
    auth_as(await make_user(role=UserRole.ADMIN))
    assert await _assuntos(client, caso.id) == ["Sem conversa 2", "Na conversa 2", "Sem conversa 1"]


# ── O acesso ─────────────────────────────────────────────────────────────────


async def _recusa(client, caso_id):
    r = await client.get(f"/api/garantias/sac/{caso_id}/emails")
    assert "itens" not in r.json()
    return r.status_code, r.json()["detail"]["code"]


async def test_fora_do_escopo_404(client, db, caso, correio, make_user, auth_as):
    de_outra_loja = await _caso(
        db, await _garantia(db, "600002", loja="L9"), protocolo="US-26-0102"
    )
    sem_venda = await _caso(db, protocolo="US-26-0103")
    for k in (de_outra_loja, sem_venda):
        await correio("O formulário", horas=0, estado="gravado", conversa=k.conversa_id)
    auth_as(await make_user(permissions=LE))
    for k in (de_outra_loja.id, sem_venda.id, 999_999):
        assert await _recusa(client, k) == (404, "sac_nao_encontrado")
    auth_as(await make_user(role=UserRole.ADMIN))
    assert len(await _emails(client, de_outra_loja.id)) == 1
    assert len(await _emails(client, sem_venda.id)) == 1
    assert await _recusa(client, 999_999) == (404, "sac_nao_encontrado")


async def test_quem_nao_le_o_atendimento_403(
    client, caso, correio, make_user, auth_as, monkeypatch
):
    await correio("O formulário", horas=0, estado="gravado", conversa=caso.conversa_id)
    auth_as(await make_user(permissions=LE))
    monkeypatch.setattr(acesso, "pode_ver", lambda _u: False)
    assert await _recusa(client, caso.id) == (403, "forbidden")


async def test_sem_a_conversa_do_caso_403(client, db, caso, correio, make_user, auth_as):
    """Outra pessoa escreveu no protocolo e ninguém decidiu ainda: a mesma trava do Resumo do
    SAC. Confirmado, abre."""
    await correio("O formulário", horas=0, estado="gravado", conversa=caso.conversa_id)
    conv = await db.get(AtendimentoConversa, caso.conversa_id)
    conv.dados = {"mail": {**conv.dados["mail"], "clientes": [CLIENTE, OUTRO]}}
    await db.commit()
    for quem in ({"role": UserRole.ADMIN}, {"permissions": LE}):
        auth_as(await make_user(**quem))
        assert await _recusa(client, caso.id) == (403, "sem_acesso_emails")
    k = await db.get(GarantiaSac, caso.id)
    k.confirmado_em = datetime.now(UTC)
    await db.commit()
    assert await _assuntos(client, caso.id) == ["O formulário"]


async def test_so_leitura(client, db, caso, correio, make_user, auth_as):
    await correio("O formulário", horas=0, estado="gravado", conversa=caso.conversa_id)
    await correio("Sem passar pela ponte", horas=1, selo=None)
    auth_as(await make_user(role=UserRole.ADMIN))

    async def retrato():
        contas = []
        for tabela in (MailMessageMeta, MailCaixaIndice, AtendimentoConversa, GarantiaSac):
            contas.append(await db.scalar(select(func.count()).select_from(tabela)))
        contas.append(await db.scalar(select(func.max(MailMessage.updated_at))))
        contas.append(await db.scalar(select(func.max(AtendimentoConversa.updated_at))))
        return contas

    antes = await retrato()
    assert len(await _emails(client, caso.id)) == 2
    assert await retrato() == antes
