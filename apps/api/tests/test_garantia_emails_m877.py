"""M-877 (14/12/2026): GET /api/garantias/sac/{id}/emails — os e-mails trocados com o cliente
de cada formulário da aba Garantia do Atendimento, de qualquer caixa e pasta gravada.

- acesso: o da lista (403 para quem não lê o Atendimento, 404 fora do escopo, 403
  `sem_acesso_emails` para quem não lê a conversa do caso);
- junta, sem repetir, (a) a conversa do formulário, (b) as outras do cliente e (c) o que está sem
  conversa (o protocolo no assunto, ou o cliente em De/Para/Cc/Reply-To);
- esconde de todos a lixeira local e o duplicado; de quem não é admin, o privado e o de segurança,
  pelo estado da ponte e pelo selo do índice.

M-899 (15/12/2026): os e-mails vêm do mais antigo para o mais novo, com o texto (sem a citação) e
os anexos de cada um; GET …/emails/{id} abre um inteiro; e o arquivo de qualquer e-mail do caso
abre em GET …/anexos/{id}.

Todos os nomes, endereços e assuntos daqui são inventados.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.models import UserRole
from app.models.atendimento import AtendimentoConversa, AtendimentoMensagem
from app.models.garantia import GarantiaLog, GarantiaSac
from app.models.mail import MailAttachment, MailMailbox, MailMessage
from app.models.mail_admin import MailLixeira
from app.models.mail_atendimento import MailCaixaIndice, MailMessageMeta
from app.routers import garantias as rotas
from app.security.cipher import encrypt_bytes, encrypt_json
from app.services import garantia_emails, garantia_laudo, mail_central
from app.services.atendimento import acesso, escopo
from app.services.mail_atendimento import chamados, constantes, ponte
from tests.conftest import _make_user
from tests.lojas_da_pessoa import dar_lojas
from tests.test_garantia_sac import _formulario
from tests.test_garantia_sac_pdf import _corrido
from tests.test_garantia_sac_rotas import ATENDENTE, _caso, _garantia
from tests.test_garantias_router import _loja_padrao

pytestmark = pytest.mark.asyncio

CLIENTE = "maria@example.com"  # o e-mail do `_formulario` dos testes do SAC
OUTRO = "joana@example.com"
SAC = "sac@uranyx.com.br"
PROTOCOLO = "US-26-0101"
LE = {"atendimento": {"view": True}, "atendimento_caixa": {"view": True}}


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

    async def arquivo(self, mensagem, nome, tipo="image/jpeg", corpo=b"conteudo") -> str:
        a = MailAttachment(
            message_id=uuid.UUID(mensagem),
            metadata_enc=encrypt_json({"filename": nome, "content_type": tipo}),
            content_enc=encrypt_bytes(corpo),
            size=len(corpo),
        )
        self.db.add(a)
        await self.db.commit()
        return str(a.id)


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
    """a, b e c do mais antigo para o mais novo, cada e-mail uma vez só."""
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
        "Dúvida antes da compra",
        f"[{PROTOCOLO}] SAC",
        f"Re: [{PROTOCOLO}] SAC",
        "Chamado que juntou os dois",
        "Sobre o seu aparelho",
        f"RES: [{PROTOCOLO}]",
        "Cópia para ele",
        "Responder para ele",
        "Do cliente, na pasta que só conta",
    ]
    assert len({i["id"] for i in itens}) == len(itens)
    assert set(itens[0]) == {
        "id", "recebido_em", "direcao", "de", "de_nome", "assunto", "pasta", "tem_anexos",
        "texto", "anexos", "formulario", "de_terceiro",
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
    assert await _assuntos(client, caso.id) == ["Na véspera", "O formulário"]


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
    assert [i["assunto"] for i in itens] == [f"[{PROTOCOLO}] SAC", "A resposta", "Sem id", "Sem id"]
    assert [i["id"] for i in itens[:2]] == [form, saiu]


async def test_assunto_com_link_de_acesso_e_o_email_que_nao_abre(
    client, caso, correio, make_user, auth_as
):
    do_fio = {"estado": "gravado", "conversa": caso.conversa_id}
    link = "https://loja.exemplo.com/reset-password?token=abc123"
    await correio(f"Redefinir senha {link}", horas=1, text="Para trocar a senha.", **do_fio)
    await correio("", horas=2, bruto=b"0123456789ab-estragado", **do_fio)
    await correio("", horas=3, bruto=b"0123456789ab-estragado")  # sem conversa: não é de ninguém
    auth_as(await make_user(role=UserRole.ADMIN))
    com_link, estragado = await _emails(client, caso.id)
    assert (estragado["assunto"], estragado["de"]) == ("(não foi possível ler)", None)
    assert (estragado["texto"], estragado["anexos"], estragado["formulario"]) == (None, [], False)
    assert "abc123" not in com_link["assunto"] and com_link["assunto"].startswith("Redefinir senha")


# ── O texto, os anexos e o formulário (M-899) ────────────────────────────────


async def test_texto_como_na_mensagem_da_caixa(client, caso, correio, make_user, auth_as):
    """Sem a citação, sem o link de acesso e sem a senha; cortado em 20.000 com o aviso."""
    do_fio = {"estado": "gravado", "conversa": caso.conversa_id}
    citacao = "Em seg., 12 de out. de 2026 às 10:00, SAC <sac@uranyx.com.br> escreveu:\n> Olá, Ana"
    await correio("Citado", horas=1, text=f"Segue a foto do aparelho.\n\n{citacao}", **do_fio)
    link = "https://loja.exemplo.com/reset-password?token=abc123"
    await correio("Acesso", horas=2, text=f"Sua senha é Segredo99\nEntre em {link}", **do_fio)
    await correio("Comprido", horas=3, text="a" * 30_000, **do_fio)
    await correio(
        "Página", horas=4, text="<html><body><p>Bom <b>dia</b></p></body></html>", **do_fio
    )
    # O do SAC sem conversa (a resposta da equipe que a ponte só conta) traz o texto igual.
    await correio("A resposta", de=SAC, para=CLIENTE, horas=5, enviado=True, estado="ignorado",
                  motivo="enviado_sem_conversa", text="Pode nos enviar o aparelho.")  # fmt: skip
    for quem in ({"role": UserRole.ADMIN}, {"permissions": LE}):
        auth_as(await make_user(**quem))
        textos = {i["assunto"]: i["texto"] for i in await _emails(client, caso.id)}
        assert textos["Citado"] == "Segue a foto do aparelho."
        assert "abc123" not in textos["Acesso"] and "Segredo99" not in textos["Acesso"]
        assert textos["Acesso"].startswith("Sua senha é")
        assert len(textos["Comprido"]) <= constantes.TEXTO_NA_CONVERSA_MAX == 20_000
        assert textos["Comprido"].endswith(ponte._TEXTO_CORTADO)
        assert textos["Página"] == "Bom dia"
        assert textos["A resposta"] == "Pode nos enviar o aparelho."


async def test_so_o_formulario_do_caso_vem_marcado_e_sem_texto(
    client, db, caso, correio, make_user, auth_as
):
    """O formulário tem CPF e endereço: a tela o mostra como cartão."""
    do_fio = {"estado": "gravado", "conversa": caso.conversa_id}
    segredo = "Endereço: Rua Inventada, 10"
    form = await correio("O formulário", horas=0, mensagem_id=caso.mensagem_id, text=segredo,
                         anexos=1, **do_fio)  # fmt: skip
    foto = await correio.arquivo(form, "foto.jpg")
    outra = AtendimentoMensagem(
        conversa_id=caso.conversa_id, autor="cliente", origem="cliente", texto="Oi"
    )
    db.add(outra)
    await db.flush()
    await correio("Outro do fio", horas=1, mensagem_id=outra.id, **do_fio)
    auth_as(await make_user(role=UserRole.ADMIN))
    itens = await _emails(client, caso.id)
    assert [(i["assunto"], i["formulario"], i["texto"]) for i in itens] == [
        ("O formulário", True, None),
        ("Outro do fio", False, "Texto inventado."),
    ]
    assert [a["id"] for a in itens[0]["anexos"]] == [foto]
    inteiro = await _um(client, caso.id, form)
    assert (inteiro["formulario"], inteiro["texto"], inteiro["links_removidos"]) == (True, None, 0)
    assert [a["nome"] for a in inteiro["anexos"]] == ["foto.jpg"]


async def test_o_formulario_de_outro_caso_do_cliente_vem_sem_os_dados_dele(
    client, db, caso, correio, make_user, auth_as
):
    """O cliente com dois formulários: o outro não é o cartão deste caso, e também tem CPF e
    endereço. Vale com o caso aberto, antes de o robô abrir o caso e na cópia sem conversa."""
    cru = _formulario(protocolo="US-26-0150")
    assert "529.982.247-25" in cru and "Rua das Flores, 10" in cru
    outro = await _caso(db, protocolo="US-26-0150")
    conv = await db.get(AtendimentoConversa, outro.conversa_id)
    conv.comprador_id = CLIENTE
    nova = AtendimentoMensagem(
        conversa_id=outro.conversa_id, autor="cliente", origem="cliente", texto="Oi"
    )
    db.add(nova)
    await db.commit()
    do_outro = {"estado": "gravado", "conversa": outro.conversa_id}
    com_caso = await correio("Com caso", horas=1, mensagem_id=outro.mensagem_id, anexos=1,
                             text=f"Novo chamado\n{cru}", **do_outro)  # fmt: skip
    foto = await correio.arquivo(com_caso, "foto.jpg")
    sem_caso = await correio("Sem caso ainda", horas=2, mensagem_id=nova.id,
                             text=f"\n{cru}", **do_outro)  # fmt: skip
    copia = await correio("A cópia", horas=3, estado="ignorado", text=cru)
    cita = "Abri o formulário SAC de Produto no site e ninguém respondeu."
    await correio("Quem cita", horas=4, text=cita, **do_outro)
    auth_as(await make_user(role=UserRole.ADMIN))
    frase = garantia_emails.OUTRO_FORMULARIO
    itens = await _emails(client, caso.id)
    assert [(i["assunto"], i["formulario"], i["texto"]) for i in itens] == [
        ("Com caso", False, frase),
        ("Sem caso ainda", False, frase),
        ("A cópia", False, frase),
        ("Quem cita", False, cita),
    ]
    assert [a["id"] for a in itens[0]["anexos"]] == [foto]
    for id_ in (com_caso, sem_caso, copia):
        inteiro = await _um(client, caso.id, id_)
        assert (inteiro["formulario"], inteiro["texto"], inteiro["links_removidos"]) == (
            False, frase, 0,
        )  # fmt: skip
    # No caso dele, é o cartão.
    assert [(i["assunto"], i["formulario"], i["texto"]) for i in await _emails(client, outro.id)][
        0
    ] == ("Com caso", True, None)


async def test_depois_de_agrupar_o_caso_reconhece_o_proprio_formulario(
    client, db, caso, correio, make_user, auth_as
):
    """O Agrupar da Caixa leva os e-mails do 2º chamado para a conversa do 1º, e a do caso fica: o
    formulário do 2º continua sendo o cartão dele, e o do 1º, sem CPF e endereço."""
    outro = await _caso(db, await _garantia(db, "600002"), protocolo="US-26-0150")
    convs = []
    for k in (caso, outro):
        conv = await db.get(AtendimentoConversa, k.conversa_id)
        conv.comprador_id = CLIENTE
        conv.dados = {**conv.dados, "fonte": ponte.FONTE_TUTA}
        convs.append(conv)
        cru = _formulario(protocolo=k.protocolo)
        await correio(f"[{k.protocolo}] SAC", horas=k.id, estado="gravado", conversa=conv.id,
                      mensagem_id=k.mensagem_id, text=cru)  # fmt: skip
    admin = await make_user(role=UserRole.ADMIN)
    await chamados.agrupar(db, convs[1], convs[0], admin)
    await db.commit()
    ids = {k.id: k.protocolo for k in (caso, outro)}
    frase = garantia_emails.OUTRO_FORMULARIO
    auth_as(admin)
    for caso_id, protocolo in ids.items():
        itens = await _emails(client, caso_id)
        assert {i["assunto"]: (i["formulario"], i["texto"]) for i in itens} == {
            f"[{p}] SAC": (True, None) if p == protocolo else (False, frase) for p in ids.values()
        }
        for i in itens:
            inteiro = await _um(client, caso_id, i["id"])
            assert (inteiro["formulario"], inteiro["texto"]) == (i["formulario"], i["texto"])


async def test_o_formulario_que_nao_abre_continua_marcado(
    client, caso, correio, make_user, auth_as
):
    form = await correio("", horas=0, estado="gravado", conversa=caso.conversa_id,
                         mensagem_id=caso.mensagem_id, bruto=b"0123456789ab-estragado")  # fmt: skip
    auth_as(await make_user(role=UserRole.ADMIN))
    [item] = await _emails(client, caso.id)
    assert (item["formulario"], item["texto"], item["de"]) == (True, None, None)
    inteiro = await _um(client, caso.id, form)
    assert (inteiro["assunto"], inteiro["texto"], inteiro["para"]) == (
        "(não foi possível ler)", None, [],
    )  # fmt: skip


async def test_um_email_que_nao_se_le_nao_para_a_lista(
    client, caso, correio, make_user, auth_as, monkeypatch
):
    """Abriu, mas o corpo não vira texto: entra como ilegível, e os outros seguem."""
    do_fio = {"estado": "gravado", "conversa": caso.conversa_id}
    await correio("Bom", horas=1, **do_fio)
    ruim = await correio("Ruim", horas=2, text="corpo torto", **do_fio)
    legivel = garantia_emails.texto.legivel

    def quebra(corpo):
        if corpo == "corpo torto":
            raise ValueError("não é HTML")
        return legivel(corpo)

    monkeypatch.setattr(garantia_emails.texto, "legivel", quebra)
    auth_as(await make_user(role=UserRole.ADMIN))
    assert [(i["assunto"], i["texto"]) for i in await _emails(client, caso.id)] == [
        ("Bom", "Texto inventado."),
        ("(não foi possível ler)", None),
    ]
    assert (await _um(client, caso.id, ruim))["texto"] is None


async def test_anexos_de_cada_email_sem_o_conteudo(
    client, db, caso, correio, make_user, auth_as, monkeypatch
):
    do_fio = {"estado": "gravado", "conversa": caso.conversa_id}
    com_dois = await correio("Com dois", horas=1, anexos=2, **do_fio)
    foto = await correio.arquivo(com_dois, "foto.jpg", corpo=b"12345")
    nota = await correio.arquivo(com_dois, "nota.pdf", "application/pdf")
    com_um = await correio("Com um", horas=2, anexos=1)
    db.add(
        MailAttachment(
            message_id=uuid.UUID(com_um),
            metadata_enc=b"0123456789ab-estragado",
            content_enc=b"x",
            size=1,
        )
    )
    await db.commit()
    await correio("Sem nenhum", horas=3, **do_fio)
    auth_as(await make_user(permissions=LE))
    dois, um, nenhum = await _emails(client, caso.id)
    assert sorted(dois["anexos"], key=lambda a: a["nome"]) == [
        {"id": foto, "nome": "foto.jpg", "tipo": "image/jpeg", "tamanho": 5, "papel": None,
         "url": f"/api/garantias/sac/{caso.id}/anexos/{foto}"},
        {"id": nota, "nome": "nota.pdf", "tipo": "application/pdf", "tamanho": 8, "papel": None,
         "url": f"/api/garantias/sac/{caso.id}/anexos/{nota}"},
    ]  # fmt: skip
    # O anexo estragado não derruba a lista.
    assert [(a["nome"], a["tipo"], a["tamanho"]) for a in um["anexos"]] == [(None, None, 1)]
    assert nenhum["anexos"] == []


# ── Um e-mail inteiro (M-899) ────────────────────────────────────────────────


async def _um(client, caso_id, message_id):
    r = await client.get(f"/api/garantias/sac/{caso_id}/emails/{message_id}")
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "private, no-store"
    return r.json()


async def _um_recusado(client, caso_id, message_id):
    r = await client.get(f"/api/garantias/sac/{caso_id}/emails/{message_id}")
    assert set(r.json()) == {"detail"}
    return r.status_code, r.json()["detail"]["code"]


async def test_abre_o_email_inteiro_com_a_citacao(client, caso, correio, make_user, auth_as):
    citacao = "Em seg., 12 de out. de 2026 às 10:00, SAC <sac@uranyx.com.br> escreveu:\n> Olá, Ana"
    link = "https://loja.exemplo.com/reset-password?token=abc123"
    comprido = "b" * 30_000
    eid = await correio(
        "Re: o aparelho", horas=1, estado="gravado", conversa=caso.conversa_id, anexos=1,
        para=SAC, cc=["filho@example.com"], reply_to=OUTRO,
        text=f"Segue a foto.\n{link}\n{comprido}\n\n{citacao}",
        html="<p>Segue a foto.</p>",
    )  # fmt: skip
    foto = await correio.arquivo(eid, "foto.jpg")
    auth_as(await make_user(permissions=LE))
    d = await _um(client, caso.id, eid)
    assert set(d) == {
        "id", "recebido_em", "direcao", "pasta", "de", "de_nome", "para", "cc", "reply_to",
        "assunto", "texto", "links_removidos", "formulario", "de_terceiro", "anexos",
    }  # fmt: skip
    assert (d["id"], d["direcao"], d["pasta"], d["formulario"]) == (
        eid,
        "inbound",
        "Entrada",
        False,
    )
    assert (d["de"], d["de_nome"], d["para"], d["cc"]) == (
        CLIENTE, "Nome Inventado", [SAC], ["filho@example.com"],
    )  # fmt: skip
    assert d["reply_to"] == [OUTRO]
    # Inteiro: com a citação e sem o corte; protegido como na Caixa.
    assert "> Olá, Ana" in d["texto"] and comprido in d["texto"]
    assert "abc123" not in d["texto"] and d["links_removidos"] == 1
    assert [a["url"] for a in d["anexos"]] == [f"/api/garantias/sac/{caso.id}/anexos/{foto}"]
    [item] = await _emails(client, caso.id)
    assert (d["assunto"], d["recebido_em"]) == (item["assunto"], item["recebido_em"])


async def test_responder_para_so_quando_e_outro_endereco(client, caso, correio, make_user, auth_as):
    eid = await correio("Igual", horas=1, reply_to=CLIENTE.upper())
    auth_as(await make_user(role=UserRole.ADMIN))
    assert (await _um(client, caso.id, eid))["reply_to"] == []


async def test_todo_email_da_lista_abre_e_o_resto_nao(
    client, db, caso, correio, make_user, auth_as
):
    """A mesma régua da lista: a conversa, as outras do cliente e o sem conversa."""
    do_fio = {"estado": "gravado", "conversa": caso.conversa_id}
    await correio("Do fio", horas=0, **do_fio)
    outra = await _conversa(db, "mail-fio:1", comprador=CLIENTE)
    await correio("De outra conversa dele", horas=-900, estado="gravado", conversa=outra)
    await correio("Da resposta do SAC", de=SAC, para=CLIENTE, horas=1, enviado=True)
    await correio(f"Re: [{PROTOCOLO}]", de=OUTRO, horas=2)
    alheia = await _conversa(db, "mail-fio:2", comprador=OUTRO)
    fora = [
        await correio(f"[{PROTOCOLO}] SAC", de=OUTRO, horas=1, estado="gravado", conversa=alheia),
        await correio("De outra pessoa", de=OUTRO, horas=2),
        await correio("Antigo demais", horas=-24.1),
        await correio(
            "Cópia de outra caixa", horas=3, estado="duplicado", conversa=caso.conversa_id
        ),
        await correio("Estragado e sem conversa", horas=4, bruto=b"0123456789ab-estragado"),
        str(uuid.uuid4()),
    ]
    na_lixeira = await correio("Excluído no DaVinci", horas=5, **do_fio)
    db.add(MailLixeira(message_id=uuid.UUID(na_lixeira), excluido_em=datetime.now(UTC)))
    await db.commit()
    for quem in ({"role": UserRole.ADMIN}, {"permissions": LE}):
        auth_as(await make_user(**quem))
        itens = await _emails(client, caso.id)
        assert len(itens) == 4
        for i in itens:
            assert (await _um(client, caso.id, i["id"]))["assunto"] == i["assunto"]
        for eid in [*fora, na_lixeira]:
            assert await _um_recusado(client, caso.id, eid) == (404, "email_nao_encontrado")


async def test_privado_e_seguranca_so_o_admin_abre(
    client, caso, caixas, correio, make_user, auth_as
):
    do_fio = {"conversa": caso.conversa_id}
    escondidos = [
        await correio("Privado", horas=1, estado="privado", **do_fio),
        await correio("Segurança", horas=2, estado="seguranca", **do_fio),
        await correio("Privado sem a ponte", horas=3, caixa=caixas[1], selo="privado"),
        await correio("Segurança sem a ponte", horas=4, seguranca=True),
        await correio("Ninguém leu ainda", horas=5, selo=None),
    ]
    arquivos = [await correio.arquivo(e, "foto.jpg") for e in escondidos]
    auth_as(await make_user(permissions=LE | ATENDENTE))
    for eid, aid in zip(escondidos, arquivos, strict=True):
        assert await _um_recusado(client, caso.id, eid) == (404, "email_nao_encontrado")
        assert (await _arquivo(client, caso.id, aid)).status_code == 404
    auth_as(await make_user(role=UserRole.ADMIN))
    for eid, aid in zip(escondidos, arquivos, strict=True):
        assert (await _um(client, caso.id, eid))["id"] == eid
        assert (await _arquivo(client, caso.id, aid)).status_code == 200


async def test_o_email_inteiro_tem_o_acesso_da_lista(
    client, db, caso, correio, make_user, auth_as, monkeypatch
):
    eid = await correio("O formulário", horas=0, estado="gravado", conversa=caso.conversa_id)
    de_outra_loja = await _caso(
        db, await _garantia(db, "600002", loja="L9"), protocolo="US-26-0102"
    )
    dele = await correio("Dele", de=OUTRO, horas=0, estado="gravado",
                         conversa=de_outra_loja.conversa_id)  # fmt: skip
    auth_as(await make_user(permissions=LE))
    assert await _um_recusado(client, de_outra_loja.id, dele) == (404, "sac_nao_encontrado")
    assert await _um_recusado(client, 999_999, eid) == (404, "sac_nao_encontrado")
    assert (await client.get(f"/api/garantias/sac/{caso.id}/emails/nada")).status_code == 422
    conv = await db.get(AtendimentoConversa, caso.conversa_id)
    conv.dados = {"mail": {**conv.dados["mail"], "clientes": [CLIENTE, OUTRO]}}
    await db.commit()
    assert await _um_recusado(client, caso.id, eid) == (403, "sem_acesso_emails")
    monkeypatch.setattr(acesso, "ve_garantia", lambda _u: False)
    assert await _um_recusado(client, caso.id, eid) == (403, "forbidden")


# ── O arquivo de qualquer e-mail do caso (M-899) ─────────────────────────────


async def _arquivo(client, caso_id, anexo_id):
    return await client.get(f"/api/garantias/sac/{caso_id}/anexos/{anexo_id}")


async def test_abre_o_arquivo_de_qualquer_email_do_caso(
    client, db, caso, correio, make_user, auth_as
):
    """O da resposta do SAC sem conversa e o de outra conversa do cliente; o alheio, não."""
    sem_conversa = await correio("A resposta", de=SAC, para=CLIENTE, horas=1, enviado=True,
                                 estado="ignorado", motivo="enviado_sem_conversa")  # fmt: skip
    outra = await _conversa(db, "mail-fio:1", comprador=CLIENTE)
    de_outra = await correio("Outra conversa", horas=2, estado="gravado", conversa=outra)
    alheia = await _conversa(db, "mail-fio:2", comprador=OUTRO)
    do_alheio = await correio("De outra cliente", de=OUTRO, horas=3, estado="gravado",
                              conversa=alheia)  # fmt: skip
    solto = await correio("Solto, de outra cliente", de=OUTRO, horas=4)
    auth_as(await make_user(permissions=LE | ATENDENTE))
    for eid in (sem_conversa, de_outra):
        r = await _arquivo(
            client, caso.id, await correio.arquivo(eid, "foto.jpg", corpo=b"\xff\xd8")
        )
        assert (r.status_code, r.content) == (200, b"\xff\xd8"), r.text
        assert r.headers["content-type"] == "image/jpeg"
        assert r.headers["content-security-policy"] == "sandbox"
        assert r.headers["cache-control"] == "private, no-store"
    for eid in (do_alheio, solto):
        r = await _arquivo(client, caso.id, await correio.arquivo(eid, "foto.jpg"))
        assert (r.status_code, r.json()["detail"]["code"]) == (404, "anexo_nao_encontrado")


async def test_so_da_equipe_tira_o_privado_tambem_para_o_admin(
    db, caso, caixas, correio, make_user
):
    """O laudo (M-900) lê os e-mails por aqui: o que é privado não vai para a IA nem do admin."""
    await correio("O formulário", horas=0, estado="gravado", conversa=caso.conversa_id)
    await correio("Privado", horas=1, estado="privado", conversa=caso.conversa_id)
    await correio("Privado sem a ponte", horas=2, caixa=caixas[1], selo="privado")
    admin = await make_user(role=UserRole.ADMIN)
    assert len(await garantia_emails.do_cliente(db, caso, admin)) == 3
    [item] = await garantia_emails.do_cliente(db, caso, admin, so_da_equipe=True)
    assert item.assunto == "O formulário"


async def test_a_ia_do_gerentao_nao_ve_o_privado_nem_o_de_seguranca(
    client, db, caso, caixas, correio, make_user, auth_as
):
    """Ela entra como administrador (16/12/2026), mas lê o e-mail pela régua da equipe."""
    do_fio = {"conversa": caso.conversa_id}
    await correio("O formulário", horas=0, estado="gravado", **do_fio)
    escondidos = [
        await correio("Privado", horas=1, estado="privado", **do_fio),
        await correio("Segurança", horas=2, estado="seguranca", **do_fio),
        await correio("Privado sem a ponte", horas=3, caixa=caixas[1], selo="privado"),
    ]
    gerente = await make_user(role=UserRole.ADMIN)
    gerente.open_id = f"gerente:{gerente.id}"
    await db.commit()
    [item] = await garantia_emails.do_cliente(db, caso, gerente)
    assert item.assunto == "O formulário"
    auth_as(gerente)
    for eid in escondidos:
        assert await _um_recusado(client, caso.id, eid) == (404, "email_nao_encontrado")


# ── O outro caso do cliente que a pessoa não abriria ────────────────────────


async def _recusados(client, caso_id, email, anexo):
    assert await _um_recusado(client, caso_id, email) == (404, "email_nao_encontrado")
    r = await _arquivo(client, caso_id, anexo)
    assert (r.status_code, r.json()["detail"]["code"]) == (404, "anexo_nao_encontrado")


async def test_o_outro_caso_com_outra_pessoa_nao_abre_por_este(
    client, db, caso, correio, make_user, auth_as
):
    """Joana escreveu no protocolo do 2º caso da Maria, e ninguém decidiu: ele dá 403, e pelo 1º o
    e-mail dela também não sai (a lista, o inteiro, o arquivo, o PDF e o que vai para a IA)."""
    await correio("Do 1º caso", horas=0, estado="gravado", conversa=caso.conversa_id)
    g = await _garantia(db, "600002")
    outro = await _caso(db, g, protocolo="US-26-0150")
    conv = await db.get(AtendimentoConversa, outro.conversa_id)
    conv.comprador_id = CLIENTE
    conv.dados = {"mail": {**conv.dados["mail"], "alertas": [constantes.ALERTA_OUTRO_REMETENTE]}}
    await db.commit()
    de_joana = await correio("Meus documentos", de=OUTRO, horas=1, estado="gravado", anexos=1,
                             conversa=outro.conversa_id, text="SEGREDO DA JOANA")  # fmt: skip
    foto = await correio.arquivo(de_joana, "documento.jpg")
    sem_caso = await _conversa(db, "mail-fio:1", comprador=CLIENTE)
    await correio("De conversa sem caso", horas=2, estado="gravado", conversa=sem_caso)

    async def _pdf_e_laudo(user):
        r = await client.get(f"/api/garantias/sac/{caso.id}/pdf", params={"partes": "historico"})
        k = await db.get(GarantiaSac, caso.id)
        fatos = await rotas._fatos_do_laudo(db, k, None, user)
        return "SEGREDO" in _corrido(r.content), "SEGREDO" in garantia_laudo.entrada(fatos)

    for quem in ({"role": UserRole.ADMIN}, {"permissions": LE | ATENDENTE}):
        user = await make_user(**quem)
        auth_as(user)
        assert await _recusa(client, outro.id) == (403, "sem_acesso_emails")
        assert await _assuntos(client, caso.id) == ["Do 1º caso", "De conversa sem caso"]
        await _recusados(client, caso.id, de_joana, foto)
        assert await _pdf_e_laudo(user) == (False, False)
    # A pessoa decidiu que o 2º caso é desta cliente: abre lá e aqui.
    outro = await db.get(GarantiaSac, outro.id)
    outro.confirmado_em = datetime.now(UTC)
    await db.commit()
    assert await _assuntos(client, outro.id) == ["Meus documentos", "De conversa sem caso"]
    assert len(await _emails(client, caso.id)) == 3
    assert (await _um(client, caso.id, de_joana))["texto"] == "SEGREDO DA JOANA"
    assert (await _arquivo(client, caso.id, foto)).status_code == 200
    assert await _pdf_e_laudo(user) == (True, True)


@pytest.mark.parametrize("com_venda", [True, False])
async def test_o_outro_caso_fora_das_lojas_nao_abre_por_este(
    client, db, caso, correio, make_user, auth_as, com_venda
):
    """O outro caso do cliente, de outra loja ou sem venda: 404 para a pessoa, também por aqui."""
    await correio("Do 1º caso", horas=0, estado="gravado", conversa=caso.conversa_id)
    g = await _garantia(db, "600002", loja="L9") if com_venda else None
    outro = await _caso(db, g, protocolo="US-26-0150")
    conv = await db.get(AtendimentoConversa, outro.conversa_id)
    conv.comprador_id = CLIENTE
    await db.commit()
    dele = await correio("Do 2º caso", horas=1, estado="gravado", conversa=conv.id, anexos=1)
    foto = await correio.arquivo(dele, "foto.jpg")
    auth_as(await make_user(permissions=LE | ATENDENTE))
    assert await _recusa(client, outro.id) == (404, "sac_nao_encontrado")
    assert await _assuntos(client, caso.id) == ["Do 1º caso"]
    await _recusados(client, caso.id, dele, foto)
    auth_as(await make_user(role=UserRole.ADMIN))
    assert await _assuntos(client, caso.id) == ["Do 1º caso", "Do 2º caso"]
    assert (await _arquivo(client, caso.id, foto)).status_code == 200


# ── O CPF de quem não pode ver ───────────────────────────────────────────────

CPF_MASCARADO = "***.982.247-**"
DO_COMPRADOR = (
    "529.982",
    "247-25",
    "52998224725",
    "529 982",
    "98888",
    "13400",
    "Flores",
    "Centro,",
)


async def test_sem_a_permissao_o_cpf_e_o_comprador_nao_aparecem_nos_emails(
    client, caso, correio, make_user, auth_as
):
    """A resposta que cita o formulário (inteira, só a citação, a cópia depois de uma frase ou a
    citação cortada) e o CPF que o cliente digita, no texto e no assunto."""
    do_fio = {"estado": "gravado", "conversa": caso.conversa_id}
    cru = _formulario(protocolo=PROTOCOLO)
    citado = "\n".join(f"> {linha}" for linha in cru.splitlines())
    cabeca = "Em 12/10/2026 10:00, SAC <sac@uranyx.com.br> escreveu:"
    cortado = "\n".join(citado.splitlines()[:11]) + "\n> […]"
    textos = {
        "Resposta": f"Pode enviar o aparelho.\n\n{cabeca}\n{citado}",
        "Só a citação": citado,
        "Cópia depois da frase": f"Segue a cópia do que mandei:\n\n{cru}",
        "Citação cortada": f"Ok.\n\n{cabeca}\n{cortado}",
    }
    for n, (assunto, corpo) in enumerate(textos.items()):
        await correio(assunto, horas=n + 1, text=corpo, **do_fio)
    digitado = (
        "Meu CPF é 529 982 247 25, o nº 10 529.982.247-25 ou 52998224725. O do meu pai é"
        " 111.444.777 - 35. Pedido 2000012345678901, NF 2611, tel 19 98765-4321, em 18/10/2026."
    )
    mascarado = (
        f"Meu CPF é {CPF_MASCARADO}, o nº 10 {CPF_MASCARADO} ou {CPF_MASCARADO}. O do meu pai é"
        " ***.444.777-**. Pedido 2000012345678901, NF 2611, tel 19 98765-4321, em 18/10/2026."
    )
    await correio("CPF 529.982.247-25", horas=5, text=digitado, **do_fio)

    auth_as(await make_user(permissions=LE))
    itens = {i["assunto"]: i for i in await _emails(client, caso.id)}
    assert set(itens) == {*textos, f"CPF {CPF_MASCARADO}"}
    for assunto, item in itens.items():
        inteiro = await _um(client, caso.id, item["id"])
        assert inteiro["assunto"] == assunto
        if assunto in textos:
            for fora in DO_COMPRADOR:
                assert fora not in item["texto"] and fora not in inteiro["texto"], (assunto, fora)
            assert "[dados do comprador]" in inteiro["texto"]
        else:
            assert item["texto"] == inteiro["texto"] == mascarado
    # O resto do formulário citado fica.
    resposta = await _um(client, caso.id, itens["Resposta"]["id"])
    assert "> Número do pedido261001ABCD1234" in resposta["texto"]
    assert "> Descrição detalhada do defeitoO celular não liga" in resposta["texto"]
    assert itens["Resposta"]["texto"] == "Pode enviar o aparelho."

    # O administrador e quem tem a permissão leem como veio.
    ve_cpf = LE | {"garantias_cpf": {"view": True}}
    for quem in ({"role": UserRole.ADMIN}, {"permissions": ve_cpf}):
        auth_as(await make_user(**quem))
        itens = {i["assunto"]: i for i in await _emails(client, caso.id)}
        assert itens["CPF 529.982.247-25"]["texto"] == digitado
        assert itens["Só a citação"]["texto"] == citado
        inteiro = await _um(client, caso.id, itens["Resposta"]["id"])
        assert inteiro["texto"] == textos["Resposta"]


async def test_o_pdf_e_o_laudo_saem_iguais_para_quem_nao_ve_o_cpf(
    client, db, caso, correio, make_user, auth_as
):
    """Eles tiram o dado pessoal por conta própria: sem o CPF mascarado, que traz 6 números dele, e
    com a mesma entrada da IA (o hash dela diz se o laudo mudou)."""
    await correio("CPF", horas=1, estado="gravado", conversa=caso.conversa_id,
                  text="Meu CPF é 529.982.247-25.")  # fmt: skip
    vistos = set()
    for quem in ({"role": UserRole.ADMIN}, {"permissions": LE}):
        user = await make_user(**quem)
        auth_as(user)
        r = await client.get(f"/api/garantias/sac/{caso.id}/pdf", params={"partes": "historico"})
        assert "Meu CPF é [CPF]." in _corrido(r.content)
        fatos = await rotas._fatos_do_laudo(db, await db.get(GarantiaSac, caso.id), None, user)
        vistos.add(garantia_laudo.entrada(fatos))
    [entrada] = vistos
    assert "982" not in entrada


# ── De terceiro ──────────────────────────────────────────────────────────────


async def test_marca_o_email_que_nao_e_do_cliente_nem_foi_para_ele(
    client, db, caso, correio, make_user, auth_as
):
    """O técnico e o recado interno entram pelo protocolo no assunto. Na dúvida, fica como era."""
    tecnico = "tecnico@example.com"
    do_fio = {"estado": "gravado", "conversa": caso.conversa_id}
    conv = await db.get(AtendimentoConversa, caso.conversa_id)
    conv.comprador_id = CLIENTE
    # Um chamado dela, de outro endereço, que a equipe agrupou.
    agrupada = await _conversa(db, "mail-fio:1", comprador=CLIENTE,
                               clientes=[CLIENTE, "maria.trabalho@example.com"])  # fmt: skip
    esperado = {}

    async def manda(assunto, terceiro, **como):
        esperado[f"{assunto} [{PROTOCOLO}]"] = terceiro
        await correio(f"{assunto} [{PROTOCOLO}]", horas=len(esperado), **como)

    await manda("Formulário", None, de="nao-responda@envio.exemplo.com.br",
                mensagem_id=caso.mensagem_id, **do_fio)  # fmt: skip
    await manda("Do cliente", None, **do_fio)
    await manda("Para o cliente", None, de=SAC, para=CLIENTE, enviado=True)
    await manda("Para o técnico", tecnico, de=SAC, para=tecnico, enviado=True)
    await manda("Do técnico", tecnico, de=tecnico, **do_fio)
    await manda("Do técnico, sem conversa", tecnico, de=tecnico)
    await manda("Do técnico, com ela em cópia", None, de=tecnico, cc=[CLIENTE])
    await manda("Dela, de outro endereço agrupado", None, de="maria.trabalho@example.com")
    await manda("Dela, com o nome dela", None, de="mdanota@example.com",
                from_name="MARIA DA NOTA")  # fmt: skip
    await correio("Da conversa agrupada", horas=20, estado="gravado", conversa=agrupada)
    esperado["Da conversa agrupada"] = None
    await correio("", horas=21, bruto=b"0123456789ab-estragado", **do_fio)
    esperado["(não foi possível ler)"] = None

    auth_as(await make_user(role=UserRole.ADMIN))
    itens = await _emails(client, caso.id)
    assert {i["assunto"]: i["de_terceiro"] for i in itens} == {
        a: t is not None for a, t in esperado.items()
    }
    for i in itens:
        assert (await _um(client, caso.id, i["id"]))["de_terceiro"] is i["de_terceiro"]
        assert "terceiro" not in i, "o endereço já vai no De e no Para"
    k = await db.get(GarantiaSac, caso.id)
    por_dentro = await garantia_emails.do_cliente(db, k, await make_user(role=UserRole.ADMIN))
    assert {i.assunto: i.terceiro for i in por_dentro} == esperado

    # Sem o e-mail do cliente no formulário não há como saber: nenhum.
    k.campos = {**k.campos, "email": "não tenho"}
    await db.commit()
    assert not any(i["de_terceiro"] for i in await _emails(client, caso.id))


async def test_a_resposta_para_outro_endereco_do_cliente_e_dele(
    client, db, caso, correio, make_user, auth_as
):
    """Maria escreve de outro endereço, com o nome (ou o apelido) dela: a resposta para lá foi para
    ela. O técnico, mesmo com ela em cópia, continua outra pessoa."""
    tecnico, dela, apelido = "tecnico@example.com", "m.nota@example.com", "maria_n@example.com"
    do_fio = {"estado": "gravado", "conversa": caso.conversa_id}
    await correio("Dela, de outro endereço", horas=1, de=dela, from_name="Maria da Nota", **do_fio)
    await correio("Dela, com o apelido", horas=2, de=apelido, from_name="maria_n", **do_fio)
    await correio("Do técnico com ela em cópia", horas=3, de=tecnico, from_name="Téc. Bruno",
                  cc=[CLIENTE], **do_fio)  # fmt: skip
    saidas = {}
    for n, para in enumerate((dela, apelido, tecnico)):
        saidas[para] = await correio(f"Para {para}", horas=4 + n, de=SAC, para=para, enviado=True,
                                     **do_fio)  # fmt: skip
    auth_as(await make_user(role=UserRole.ADMIN))
    itens = await _emails(client, caso.id)
    assert {i["assunto"] for i in itens if i["de_terceiro"]} == {f"Para {tecnico}"}
    for para, id_ in saidas.items():
        assert (await _um(client, caso.id, id_))["de_terceiro"] is (para == tecnico)


async def test_o_formulario_do_site_mandado_pelo_cliente_e_dele(
    client, caso, correio, make_user, auth_as
):
    """Chega de sac@ para sac@: o cliente está no "E-mail:" do corpo. O de outra pessoa, não."""
    do_fio = {"estado": "gravado", "conversa": caso.conversa_id}
    for n, contato in enumerate((CLIENTE, OUTRO)):
        corpo = f"Nome: Alguém\nE-mail: {contato}\nMensagem: esquenta"
        await correio(f"Dúvida de {contato}", horas=n, de=SAC, para=SAC, text=corpo, **do_fio)
    auth_as(await make_user(role=UserRole.ADMIN))
    itens = await _emails(client, caso.id)
    assert [i["de_terceiro"] for i in itens] == [False, True]


async def test_o_caso_juntado_nao_perde_os_proprios_emails(
    client, db, caso, correio, make_user, auth_as
):
    """O 2º caso foi agrupado num 1º que a pessoa não abre (sem venda): ela segue lendo o formulário
    e os e-mails do protocolo do 2º, com as fotos, e nada do 1º."""
    antigo = await _caso(db, None, protocolo="US-26-0001")
    convs = [await db.get(AtendimentoConversa, k.conversa_id) for k in (antigo, caso)]
    for conv in convs:
        conv.comprador_id = CLIENTE
        conv.dados = {**conv.dados, "fonte": ponte.FONTE_TUTA}
    form = await correio("O formulário do 2º", horas=1, estado="gravado", anexos=1,
                         conversa=caso.conversa_id, mensagem_id=caso.mensagem_id,
                         text=_formulario(protocolo=PROTOCOLO))  # fmt: skip
    foto = await correio.arquivo(form, "01-produto.jpg")
    await correio(f"Re: [{PROTOCOLO}]", horas=2, estado="gravado", conversa=caso.conversa_id,
                  protocolo=PROTOCOLO)  # fmt: skip
    do_1 = await correio("Só do 1º", horas=3, estado="gravado", conversa=antigo.conversa_id,
                         protocolo="US-26-0001")  # fmt: skip
    await chamados.agrupar(db, convs[1], convs[0], await make_user(role=UserRole.ADMIN))
    await db.commit()

    atendente = await make_user(permissions=LE | ATENDENTE)
    auth_as(atendente)
    assert await _recusa(client, antigo.id) == (404, "sac_nao_encontrado")
    assert await _assuntos(client, caso.id) == ["O formulário do 2º", f"Re: [{PROTOCOLO}]"]
    assert (await _emails(client, caso.id))[0]["formulario"] is True
    assert (await _arquivo(client, caso.id, foto)).status_code == 200
    assert await _um_recusado(client, caso.id, do_1) == (404, "email_nao_encontrado")
    k = await db.get(GarantiaSac, caso.id)
    assert [a.nome for a in await rotas._anexos_do_sac(db, k, atendente)] == ["01-produto.jpg"]

    # Outra pessoa escreveu no chamado que ficou, e ninguém decidiu: só o formulário.
    conv = await db.get(AtendimentoConversa, antigo.conversa_id)
    mail = {**conv.dados["mail"], "protocolo": "US-26-0001"}
    conv.dados = {**conv.dados, "mail": {**mail, "alertas": [constantes.ALERTA_OUTRO_REMETENTE]}}
    await db.commit()
    for quem in ({"role": UserRole.ADMIN}, {"permissions": LE | ATENDENTE}):
        auth_as(await make_user(**quem))
        assert await _assuntos(client, caso.id) == ["O formulário do 2º"]
    k.confirmado_em = datetime.now(UTC)
    await db.commit()
    assert await _assuntos(client, caso.id) == ["O formulário do 2º", f"Re: [{PROTOCOLO}]"]


async def test_o_outro_caso_com_email_na_lixeira_nao_abre_por_este(
    client, db, caso, correio, make_user, auth_as
):
    """Um e-mail do 2º caso foi para a lixeira do DaVinci: ele dá 403, e a citação dele também não
    sai por aqui."""
    await correio("Do 1º caso", horas=0, estado="gravado", conversa=caso.conversa_id)
    outro = await _caso(db, await _garantia(db, "600002"), protocolo="US-26-0150")
    conv = await db.get(AtendimentoConversa, outro.conversa_id)
    conv.comprador_id = CLIENTE
    conv.dados = {**conv.dados, "fonte": ponte.FONTE_TUTA}
    await db.commit()
    do_2 = {"estado": "gravado", "conversa": outro.conversa_id}
    apagado = await correio("Apagado", horas=1, text="SEGREDO", **do_2)
    resposta = await correio("Resposta", horas=2, text="Ok.\n\n> SEGREDO", **do_2)
    auth_as(await make_user(role=UserRole.ADMIN))
    assert await _assuntos(client, caso.id) == ["Do 1º caso", "Apagado", "Resposta"]
    db.add(MailLixeira(message_id=uuid.UUID(apagado), excluido_em=datetime.now(UTC)))
    await db.commit()
    assert await _recusa(client, outro.id) == (403, "sem_acesso_emails")
    assert await _assuntos(client, caso.id) == ["Do 1º caso"]
    assert await _um_recusado(client, caso.id, resposta) == (404, "email_nao_encontrado")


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
        assert await _assuntos(client, caso.id) == ["O formulário", "Restaurado"]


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
        "O formulário", "De site", "De loja sem ficha", "A ponte liberou",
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
    assert await _assuntos(client, caso.id) == ["O formulário", "Privado", "Segurança"]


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
        assert await _assuntos(client, caso.id) == ["O formulário", f"Re: [{PROTOCOLO}]"], digitado
    k.campos = {**k.campos, "email": f"  {CLIENTE.title()} "}
    await db.commit()
    await correio("Do cliente", horas=4)
    assert (await _assuntos(client, caso.id))[-1] == "Do cliente"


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
        "A resposta", "Recebido 0", "Recebido 1", "Recebido 2",
    ]  # fmt: skip


async def test_no_maximo_os_200_mais_novos(client, caso, correio, make_user, auth_as, monkeypatch):
    assert (garantia_emails.ITENS_MAX, garantia_emails.SEM_CONVERSA_MAX) == (200, 2000)
    monkeypatch.setattr(garantia_emails, "ITENS_MAX", 3)
    for n in range(3):
        await correio(f"Na conversa {n}", horas=n, estado="gravado", conversa=caso.conversa_id)
        await correio(f"Sem conversa {n}", horas=n + 0.5)
    auth_as(await make_user(role=UserRole.ADMIN))
    assert await _assuntos(client, caso.id) == ["Sem conversa 1", "Na conversa 2", "Sem conversa 2"]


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
    monkeypatch.setattr(acesso, "ve_garantia", lambda _u: False)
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
    solto = await correio("Sem passar pela ponte", horas=1, selo=None)
    foto = await correio.arquivo(solto, "foto.jpg")
    auth_as(await make_user(role=UserRole.ADMIN))

    async def retrato():
        contas = []
        for tabela in (
            MailMessageMeta, MailCaixaIndice, AtendimentoConversa, GarantiaSac, GarantiaLog,
        ):  # fmt: skip
            contas.append(await db.scalar(select(func.count()).select_from(tabela)))
        contas.append(await db.scalar(select(func.max(MailMessage.updated_at))))
        contas.append(await db.scalar(select(func.max(AtendimentoConversa.updated_at))))
        return contas

    antes = await retrato()
    assert len(await _emails(client, caso.id)) == 2
    await _um(client, caso.id, solto)
    assert (await _arquivo(client, caso.id, foto)).status_code == 200
    assert await retrato() == antes
