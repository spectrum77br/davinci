"""Casador da aba Status — liga cada pedido da Logística à regra que casa.

`find_matching_rule` acha a linha da aba Status cuja chave (`status_plataforma`)
bate com a assinatura PT do pedido (prefere a regra específica da plataforma,
cai na geral); `resumo_acoes` resume o que o sistema faria. O endpoint
`GET /api/logistica` devolve `acao_match`/`acao_status_id`/`acao_resumo` por
pedido.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import LogisticaStatus, User, UserRole, UserStatus
from app.services import logistica_match, logistica_rules


@pytest_asyncio.fixture
async def admin(db: AsyncSession) -> User:
    email = f"adm-{uuid.uuid4().hex[:6]}@davinci-test.com"
    u = User(open_id=f"email:{email}", email=email, role=UserRole.ADMIN, status=UserStatus.ACTIVE)
    db.add(u)
    await db.commit()
    await db.refresh(u)
    return u


# ---- find_matching_rule (sem DB) ----


def _rule(**kw) -> LogisticaStatus:
    return LogisticaStatus(**kw)


def test_match_por_chave_normalizada():
    rows = [_rule(status_plataforma="Pago | Entregue", alterar_status_bling="Em andamento")]
    r = logistica_match.find_matching_rule(
        rows, assinatura="  pago | entregue ", plataforma=None, localizacao=None
    )
    assert r is rows[0]


def test_match_prefere_especifica_sobre_geral():
    geral = _rule(status_plataforma="Pago | Entregue", plataforma=None)
    espec = _rule(status_plataforma="Pago | Entregue", plataforma="Mercado Livre")
    r = logistica_match.find_matching_rule(
        [geral, espec], assinatura="Pago | Entregue", plataforma="Mercado Livre", localizacao=None
    )
    assert r is espec


def test_find_matching_rules_devolve_todas_da_chave():
    # Máquina de estados: mesma chave, duas transições distintas.
    a = _rule(status_plataforma="Pago | Entregue", status_atual="Em digitação",
              alterar_status_bling="Em andamento")
    b = _rule(status_plataforma="Pago | Entregue", status_atual="Em andamento",
              alterar_status_bling="Entregue")
    outra = _rule(status_plataforma="Pago | Cancelado", alterar_status_bling="Cancelado")
    got = logistica_match.find_matching_rules(
        [a, b, outra], assinatura="pago | entregue", plataforma=None, localizacao=None
    )
    assert got == [a, b]


def test_find_matching_rules_prefere_especificas():
    geral = _rule(status_plataforma="Pago | Entregue", plataforma=None,
                  alterar_status_bling="Entregue")
    espec = _rule(status_plataforma="Pago | Entregue", plataforma="Mercado Livre",
                  alterar_status_bling="Em andamento")
    got = logistica_match.find_matching_rules(
        [geral, espec], assinatura="Pago | Entregue", plataforma="Mercado Livre", localizacao=None
    )
    assert got == [espec]  # havendo específica, ignora a geral


def test_find_matching_rules_vazio_sem_assinatura():
    a = _rule(status_plataforma="Pago | Entregue", alterar_status_bling="Entregue")
    assert logistica_match.find_matching_rules([a], assinatura="", plataforma=None, localizacao=None) == []


def test_match_cai_na_geral_quando_plataforma_nao_bate():
    geral = _rule(status_plataforma="Pago | Entregue", plataforma=None)
    outra = _rule(status_plataforma="Pago | Entregue", plataforma="Shopee")
    r = logistica_match.find_matching_rule(
        [outra, geral], assinatura="Pago | Entregue", plataforma="Mercado Livre", localizacao=None
    )
    assert r is geral


def test_match_sem_regra_e_assinatura_vazia():
    rows = [_rule(status_plataforma="Pago | Enviado")]
    for assinatura in ("Pago | Entregue", "", None):
        assert (
            logistica_match.find_matching_rule(
                rows, assinatura=assinatura, plataforma=None, localizacao=None
            )
            is None
        )


# ---- resumo_acoes (sem DB) ----


def test_resumo_lista_so_acoes_preenchidas():
    r = _rule(
        alterar_status_bling="Em andamento",
        monitoramento=True,
        abrir_chamado=True,
        abrir_reembolso=False,
        mensagem_chamado="oi",
        mensagem_bling="",
        mensagem_threema="avisar",
    )
    assert logistica_match.resumo_acoes(r) == [
        "Status Bling → Em andamento",
        "Monitorar",
        "Abrir chamado",
        "Mensagem do chamado",
        "Mensagem Threema",
    ]


def test_resumo_vazio_para_regra_sem_acao_e_none():
    vazia = _rule(status_plataforma="Pago | Entregue")
    assert logistica_match.resumo_acoes(vazia) == []
    assert logistica_match.resumo_acoes(None) == []


# ---- deve_monitorar / estado_resolvido (sem DB) ----


def test_deve_monitorar_qualquer_regra_com_monitoramento():
    a = _rule(alterar_status_bling="Entregue", monitoramento=False)
    b = _rule(alterar_status_bling="Em andamento", monitoramento=True)
    assert logistica_match.deve_monitorar([a, b]) is True
    assert logistica_match.deve_monitorar([a]) is False
    assert logistica_match.deve_monitorar([]) is False


def test_monitorar_da_transicao_vale_no_destino_sem_regra_propria():
    """ML 290714 (19/09): "Em andamento → Problemas" com Monitorar. Chegou em
    Problemas, sem regra pra (chave, Problemas): resolvido no alvo da cadeia,
    mas o Monitorar da transição segura a linha no painel. Regra cadastrada
    pro destino (mesmo sem Monitorar) continua mandando."""
    transicao = _rule(
        status_atual="Em andamento", alterar_status_bling="Problemas",
        monitoramento=True, abrir_chamado=True,
    )
    assert logistica_match.estado_resolvido([transicao], "Problemas") is True
    assert logistica_match.deve_monitorar([transicao], "Problemas") is True
    # Ainda em "Em andamento" a própria regra é a aplicável (como antes).
    assert logistica_match.deve_monitorar([transicao], "Em andamento") is True
    # Transição sem Monitorar não empresta nada; estado que não é alvo, idem.
    sem = _rule(status_atual="Em andamento", alterar_status_bling="Problemas")
    assert logistica_match.deve_monitorar([sem], "Problemas") is False
    assert logistica_match.deve_monitorar([transicao], "Entregue") is False
    # Regra própria do destino decide: sem Monitorar nela, esconde.
    destino = _rule(status_atual="Problemas")
    assert logistica_match.deve_monitorar([transicao, destino], "Problemas") is False
    destino_mon = _rule(status_atual="Problemas", monitoramento=True)
    assert logistica_match.deve_monitorar([sem, destino_mon], "Problemas") is True


def test_estado_resolvido_abrir_chamado_conta_como_feito_com_numero():
    # Regra pede chamado: pendente enquanto a linha não tem o nº; com o nº
    # (motor abriu ou operador colou) deixa de segurar a linha no painel.
    r = _rule(abrir_chamado=True, mensagem_chamado="revisar")
    assert logistica_match.estado_resolvido([r], "Entregue") is False
    assert logistica_match.estado_resolvido([r], "Entregue", chamado_aberto=True) is True
    # Reembolso continua manual → segue pendente mesmo com chamado aberto.
    rr = _rule(abrir_reembolso=True)
    assert logistica_match.estado_resolvido([rr], "Entregue", chamado_aberto=True) is False


def test_estado_resolvido_no_alvo_final():
    # Cadeia: Em digitação→Em andamento→Entregue. No alvo final "Entregue"
    # não há mais transição partindo dele → resolvido.
    a = _rule(status_atual="Em digitação", alterar_status_bling="Em andamento")
    b = _rule(status_atual="Em andamento", alterar_status_bling="Entregue")
    assert logistica_match.estado_resolvido([a, b], "Entregue") is True
    # No meio da cadeia (Em andamento é alvo de A mas ainda parte de B) → não.
    assert logistica_match.estado_resolvido([a, b], "Em andamento") is False


def test_apelidos_enviado_etiqueta_e_em_digitacao_casam_nos_dois_sentidos():
    # 21 = Em digitação (canônico desde 03/09/2026); 83965 = Enviado Etiqueta
    # (legado). A aba Status compara situação por NOME, então regra escrita com
    # um apelido tem que casar pedido que está no outro — nos dois sentidos —
    # até os pedidos legados drenarem.
    nova = _rule(status_atual="Em digitação", alterar_status_bling="Em andamento")
    legada = _rule(status_atual="Enviado Etiqueta", alterar_status_bling="Em andamento")
    assert logistica_match.regras_aplicaveis([nova], "Enviado Etiqueta") == [nova]
    assert logistica_match.regras_aplicaveis([legada], "Em digitação") == [legada]
    assert logistica_match.regra_ativa([nova], "Enviado Etiqueta") is nova
    assert logistica_match.regra_ativa([legada], "Em digitação") is legada
    # Transição pendente a partir do apelido → não resolvido; no alvo → resolvido.
    assert logistica_match.estado_resolvido([nova], "Enviado Etiqueta") is False
    assert logistica_match.estado_resolvido([legada], "Em digitação") is False
    # Alvo escrito com um apelido conta como "já no alvo" quando o Bling diz o outro.
    para_etiqueta = _rule(status_atual="Em aberto", alterar_status_bling="Enviado Etiqueta")
    assert logistica_match.estado_resolvido([para_etiqueta], "Em digitação") is True


def test_estado_resolvido_curinga_e_casos_negativos():
    curinga = _rule(alterar_status_bling="Cancelado")  # sem status_atual = vale de qualquer estado
    assert logistica_match.estado_resolvido([curinga], "Cancelado") is True
    assert logistica_match.estado_resolvido([curinga], "Em aberto") is False
    assert logistica_match.estado_resolvido([], "Entregue") is False
    assert logistica_match.estado_resolvido([curinga], None) is False


def test_estado_resolvido_regra_sem_acao_esconde():
    # Regra sem NENHUMA ação = chave conhecida/ok → esconde. Pra manter a chave
    # à vista o operador marca Monitorar; pra espiar os escondidos existe o
    # "Mostrar tudo" do painel.
    vazia = _rule(status_plataforma="Pago | Entregue")
    assert logistica_match.estado_resolvido([vazia], "Entregue") is True
    assert logistica_match.estado_resolvido([vazia], None) is True  # nem depende do status
    # Só monitoramento (sem outra ação): resolvido, mas o front mantém via monitorar.
    so_mon = _rule(monitoramento=True)
    assert logistica_match.estado_resolvido([so_mon], "Entregue") is True
    assert logistica_match.deve_monitorar([so_mon], "Entregue") is True


def test_estado_resolvido_acao_manual_pendente_fica():
    # Mensagem/chamado/reembolso pendentes mantêm a linha visível (há trabalho).
    for kw in (
        {"mensagem_bling": "oi"},
        {"mensagem_chamado": "oi"},
        {"mensagem_threema": "oi"},
        {"abrir_chamado": True},
        {"abrir_reembolso": True},
    ):
        r = _rule(**kw)
        assert logistica_match.estado_resolvido([r], "Entregue") is False


def test_estado_resolvido_acao_de_outro_estado_nao_conta():
    # Caso real 287618: mesma chave com 2 regras. Uma pro estado "Em andamento"
    # (com chamado/reembolso/monitorar/mensagens), outra pro estado "Problemas"
    # (sem ação). O pedido está em "Problemas" → a regra de "Em andamento" NÃO se
    # aplica agora; a vazia aplicável esconde. "Problemas" não tem passe-livre
    # (saiu em 17/09): pra ver o pedido nesse estado, Monitorar na regra dele.
    acao = _rule(
        status_plataforma="Retido", status_atual="Em andamento",
        abrir_chamado=True, abrir_reembolso=True,
        mensagem_chamado="x", mensagem_threema="x", monitoramento=True,
    )
    sem = _rule(status_plataforma="Retido", status_atual="Problemas")
    assert logistica_match.estado_resolvido([acao, sem], "Problemas") is True
    assert logistica_match.deve_monitorar([acao, sem], "Problemas") is False
    # Mas QUANDO o pedido está em "Em andamento", a regra se aplica → fica visível.
    assert logistica_match.estado_resolvido([acao, sem], "Em andamento") is False
    assert logistica_match.deve_monitorar([acao, sem], "Em andamento") is True


def test_estado_resolvido_alvo_de_outro_estado_nao_bloqueia():
    # Caso real 287924: chave "Cancelado | Não entregue | Devolvido ao hub | Envio"
    # com 2 regras — (1) status_atual "Em andamento" → "Aguardando Devolução";
    # (2) status_atual "Problemas" → NÃO faz nada. O pedido está em "Problemas".
    # A regra aplicável (2) não pede nada → esconde, mesmo a regra (1) tendo um
    # alvo ainda não atingido (ela vale quando o pedido estiver no estado dela).
    r1 = _rule(status_atual="Em andamento", alterar_status_bling="Aguardando Devolução")
    r2 = _rule(status_atual="Problemas")  # sem ação
    assert logistica_match.estado_resolvido([r1, r2], "Problemas") is True
    assert logistica_match.deve_monitorar([r1, r2], "Problemas") is False
    # Em "Em andamento" a regra (1) se aplica e tem transição pendente → fica.
    assert logistica_match.estado_resolvido([r1, r2], "Em andamento") is False


def test_combinacao_sem_cadastro_nao_esconde():
    # Caso real 23/09, Amazon 293002: "Cancelado | Etiqueta cancelada" parado em
    # "Em digitação". A chave só tem regra pra OUTRO estado, sem troca de
    # status — não há regra pra (chave, Em digitação). Antes dava "resolvido"
    # (sumia do painel e nem pintava); agora fica visível e vermelha.
    outra = _rule(status_plataforma="Cancelado | Etiqueta cancelada", status_atual="Cancelado")
    assert logistica_match.regra_ativa([outra], "Em digitação") is None
    assert logistica_match.estado_resolvido([outra], "Em digitação") is False
    assert logistica_match.deve_monitorar([outra], "Em digitação") is False
    # No estado cadastrado continua obedecendo a regra (vazia → esconde).
    assert logistica_match.estado_resolvido([outra], "Cancelado") is True
    # Chegou pelo alvo de uma regra da chave → fim da cadeia, resolvido (como antes).
    trouxe = _rule(status_atual="Em aberto", alterar_status_bling="Cancelado")
    assert logistica_match.estado_resolvido([trouxe], "Cancelado") is True
    assert logistica_match.estado_resolvido([trouxe], "Em digitação") is False


def test_regra_ativa_desambigua_pelo_status_atual():
    # A regra MOSTRADA/aplicada tem que respeitar onde o pedido está (287924).
    r1 = _rule(status_atual="Em andamento", alterar_status_bling="Aguardando Devolução")
    r2 = _rule(status_atual="Problemas")  # sem ação
    assert logistica_match.regra_ativa([r1, r2], "Problemas") is r2
    assert logistica_match.regra_ativa([r1, r2], "Em andamento") is r1
    # Em "Problemas" a regra ativa (r2) não pede nada → sem setinha, resumo vazio.
    assert logistica_match.resumo_acoes(logistica_match.regra_ativa([r1, r2], "Problemas")) == []
    # Estado sem regra exata cai no curinga; sem curinga é None — regra de
    # OUTRO estado não empresta match/ações (o painel pinta de vermelho:
    # combinação chave+estado sem cadastro, bug relatado 19/08).
    curinga = _rule(alterar_status_bling="Cancelado")
    assert logistica_match.regra_ativa([r1, curinga], "Entregue") is curinga
    assert logistica_match.regra_ativa([r1, r2], "Entregue") is None
    assert logistica_match.regra_ativa([], "Problemas") is None


def test_regras_aplicaveis_exatas_primeiro_e_sem_emprestimo():
    # Aplicáveis = status_atual igual ao Bling atual (primeiro) + curingas.
    # Regra de outro estado fica de fora; lista vazia = combinação sem regra.
    exata = _rule(status_atual="Problemas", mensagem_threema="avisar")
    outra = _rule(status_atual="Em andamento", mensagem_threema="não é esta")
    curinga = _rule(mensagem_threema="qualquer estado")
    assert logistica_match.regras_aplicaveis([outra, curinga, exata], "Problemas") == [
        exata,
        curinga,
    ]
    assert logistica_match.regras_aplicaveis([outra, exata], "Entregue") == []
    assert logistica_match.regras_aplicaveis([outra], None) == []


def test_regra_com_varios_status_atual_vale_pra_qualquer_um():
    # Vinicius 24/09: a mesma chave com as mesmas ações em "Em aberto" e em
    # "Em andamento" é UMA linha com os dois status marcados.
    r = _rule(status_atual="Em aberto; Em andamento", alterar_status_bling="Entregue")
    assert logistica_match.regras_aplicaveis([r], "Em aberto") == [r]
    assert logistica_match.regras_aplicaveis([r], "em andamento") == [r]
    assert logistica_match.regras_aplicaveis([r], "Problemas") == []
    assert logistica_match.regra_ativa([r], "Em andamento") is r
    # Transição pendente nos dois estados; no alvo, resolvido.
    assert logistica_match.estado_resolvido([r], "Em aberto") is False
    assert logistica_match.estado_resolvido([r], "Em andamento") is False
    assert logistica_match.estado_resolvido([r], "Entregue") is True
    # Fora dos marcados (e fora do alvo) é combinação sem cadastro: não esconde.
    assert logistica_match.estado_resolvido([r], "Problemas") is False
    # Apelido "Enviado Etiqueta" (legado) casa "Em digitação" também na lista.
    e = _rule(status_atual="Em aberto; Enviado Etiqueta", monitoramento=True)
    assert logistica_match.regras_aplicaveis([e], "Em digitação") == [e]
    assert logistica_match.deve_monitorar([e], "Em digitação") is True


def test_juntar_status_atual_normaliza():
    j = logistica_match.juntar_status_atual
    assert j(["Em aberto", " Em andamento ", "", "em aberto"]) == "Em aberto; Em andamento"
    assert j("Em aberto ;Em andamento;") == "Em aberto; Em andamento"
    assert j("Em aberto") == "Em aberto"
    assert j([]) is None
    assert j("  ") is None
    assert j(None) is None
    assert logistica_match.status_atuais("Em aberto; Em andamento") == ["Em aberto", "Em andamento"]
    assert logistica_match.status_atuais(None) == []


def test_regras_repetidas_junta_so_o_que_faz_a_mesma_coisa():
    from datetime import UTC, datetime, timedelta

    t0 = datetime(2026, 9, 1, tzinfo=UTC)
    chave = "Pago | Pronto p/ envio | Aguardando NF"

    def r(i: int, **kw) -> LogisticaStatus:
        base = dict(
            id=uuid.uuid4(), plataforma="Mercado Livre", status_plataforma=chave,
            created_at=t0 + timedelta(days=i),
        )
        return _rule(**{**base, **kw})

    # O caso do print: mesma chave e ações, só o Status Atual muda. A mais
    # antiga fica; "mercado livre" minúsculo é a mesma plataforma pro casador.
    aberto = r(1, status_atual="Em aberto", monitoramento=True)
    andamento = r(0, plataforma="mercado livre", status_atual="Em andamento", monitoramento=True)
    grupos, conflitos = logistica_match.regras_repetidas([aberto, andamento])
    assert conflitos == []
    assert len(grupos) == 1
    assert grupos[0].manter is andamento
    assert grupos[0].apagar == [aberto]
    assert grupos[0].status_atual == "Em andamento; Em aberto"

    # O exemplo dele: "Entregue" troca status e abre chamado, o outro não → separadas.
    entregue = r(0, status_atual="Entregue", alterar_status_bling="Aguardando Devolução",
                 abrir_chamado=True)
    aberto2 = r(1, status_atual="Em aberto")
    assert logistica_match.regras_repetidas([entregue, aberto2]) == ([], [])

    # Qualquer diferença separa: mensagem (uma letra), Threema, monitorar, chave, plataforma.
    base = dict(status_atual="Em aberto", mensagem_bling="Aguardando NF")
    for diferente in (
        dict(mensagem_bling="Aguardando NF."),
        dict(mensagem_threema="avisar"),
        dict(threema_recipients="ABCD1234"),
        dict(monitoramento=True),
        dict(abrir_reembolso=True),
        dict(status_plataforma="Pago | Pronto p/ envio | Etiqueta impressa"),
        dict(plataforma="Shopee"),
        dict(plataforma=None),
    ):
        a = r(0, **base)
        b = r(1, **{**base, "status_atual": "Em andamento", **diferente})
        assert logistica_match.regras_repetidas([a, b]) == ([], []), diferente

    # Mesmos destinatários em outra ordem e espaço nas pontas = iguais.
    a = r(0, status_atual="Em aberto", mensagem_threema=" oi ", threema_recipients="AAA,BBB")
    b = r(1, status_atual="Em andamento", mensagem_threema="oi", threema_recipients="BBB, AAA")
    assert len(logistica_match.regras_repetidas([a, b])[0]) == 1

    # Imagens: iguais pelo conteúdo juntam; diferentes não.
    assert len(logistica_match.regras_repetidas([a, b], anexos={a.id: ["h1"], b.id: ["h1"]})[0]) == 1
    assert logistica_match.regras_repetidas([a, b], anexos={a.id: ["h1"]}) == ([], [])

    # Curinga (sem Status Atual) nunca entra — juntar mudaria o que ela cobre.
    cur = r(0, monitoramento=True)
    esp = r(1, status_atual="Em aberto", monitoramento=True)
    assert logistica_match.regras_repetidas([cur, esp]) == ([], [])

    # Conflito: as iguais dividem "Em aberto" com outra que faz OUTRA coisa →
    # não mexe (hoje vale a primeira; juntar poderia trocar qual vale).
    x = r(0, status_atual="Em aberto", monitoramento=True)
    y = r(1, status_atual="Em andamento", monitoramento=True)
    z = r(2, status_atual="Em aberto", abrir_chamado=True)
    grupos, conflitos = logistica_match.regras_repetidas([x, y, z])
    assert grupos == []
    assert len(conflitos) == 1 and set(map(id, conflitos[0])) == {id(x), id(y), id(z)}


def test_estado_resolvido_threema_enviado_resolve():
    # Regra só com Mensagem Threema: pendente até enviar; depois de enviado
    # (threema_enviado=True) deixa de contar → resolvido (some).
    so_threema = _rule(status_plataforma="x", mensagem_threema="avisar")
    assert logistica_match.estado_resolvido([so_threema], "Entregue") is False
    assert (
        logistica_match.estado_resolvido([so_threema], "Entregue", threema_enviado=True)
        is True
    )
    # Se ainda houver OUTRA ação (ex. mensagem_bling), enviar o Threema não
    # resolve sozinho — segue visível.
    misto = _rule(mensagem_threema="avisar", mensagem_bling="colar no bling")
    assert (
        logistica_match.estado_resolvido([misto], "Entregue", threema_enviado=True)
        is False
    )


def test_estado_resolvido_mensagem_bling_feita_pela_regra():
    # Mensagem Bling: pendente até ESTA regra escrever no pedido (carimbo com o
    # id dela, pelo motor ou pelo botão). O carimbo de OUTRA regra não vale.
    regra = _rule(id=uuid.uuid4(), status_plataforma="x", mensagem_bling="Cancelado pela Amazon")
    assert logistica_match.estado_resolvido([regra], "Em aberto") is False
    assert (
        logistica_match.estado_resolvido([regra], "Em aberto", mensagem_bling_regra_id=uuid.uuid4())
        is False
    )
    assert (
        logistica_match.estado_resolvido([regra], "Em aberto", mensagem_bling_regra_id=regra.id)
        is True
    )


def test_problemas_sem_passe_livre_obedece_o_monitorar_do_estado():
    # Caso real 17/09: 6 TikTok em "Problemas" (Reembolso solicitado / pago sem
    # devolução / Devolução solicitada) com regra cadastrada pro estado, sem
    # Monitorar e sem ação, apareciam no painel só pelo passe-livre de 360d.
    # Agora "Problemas" é um estado como outro qualquer: regra vazia esconde,
    # Monitorar na regra do estado mostra. A regra de transição (DE = Em
    # andamento, com Monitorar) não empresta o monitoramento depois da troca.
    transicao = _rule(
        status_plataforma="Reembolso solicitado", status_atual="Em andamento",
        alterar_status_bling="Problemas", abrir_chamado=True, monitoramento=True,
    )
    em_problemas = _rule(status_plataforma="Reembolso solicitado", status_atual="Problemas")
    rules = [transicao, em_problemas]
    assert logistica_match.estado_resolvido(rules, "Problemas", chamado_aberto=True) is True
    assert logistica_match.deve_monitorar(rules, "Problemas") is False  # → escondido
    em_problemas.monitoramento = True
    assert logistica_match.deve_monitorar(rules, "Problemas") is True  # → visível


def test_devolucao_travada_caso_291683():
    # Caso real 291683 (Eduardo 04/09: "esse pedido nao mudou o status para
    # aguardando devolução automatico"). ML fechou a reclamação a favor do
    # comprador e aprovou o retorno (return_status=ready_to_ship), mas a chave
    # só tinha regra pro estado "Aguardando Devolução" — nenhuma partia de
    # "Entregue". Sem regra aplicável, `estado_resolvido` ESCONDIA a linha:
    # o pedido travava sem aparecer no painel.
    meli = {
        "order_status": "cancelled",
        "ship_status": "delivered",
        "cancel_group": "mediations",
        "return_status": "ready_to_ship",
        "claim_stage": "claim",
        "claim_status": "closed",
        "benefited": "complainant",
    }
    chave = logistica_rules.assinatura_para("Mercado Livre", meli)
    terminal = _rule(
        plataforma="Mercado Livre", status_plataforma=chave,
        status_atual="Aguardando Devolução",
    )
    # Antes do cadastro: combinação sem regra. Desde 23/09 `estado_resolvido`
    # já não esconde (regra geral, qualquer chave); o radar segue marcando.
    assert logistica_match.estado_resolvido([terminal], "Entregue") is False
    assert (
        logistica_match.devolucao_travada(
            [terminal], plataforma="Mercado Livre", meli_status=meli, status_bling="Entregue"
        )
        is True
    )
    # Depois de cadastrar a transição que faltava, não é mais buraco.
    transicao = _rule(
        plataforma="Mercado Livre", status_plataforma=chave,
        status_atual="Entregue", alterar_status_bling="Aguardando Devolução",
    )
    assert (
        logistica_match.devolucao_travada(
            [terminal, transicao],
            plataforma="Mercado Livre", meli_status=meli, status_bling="Entregue",
        )
        is False
    )
    # E o pedido já movido para Aguardando Devolução também não é buraco.
    assert (
        logistica_match.devolucao_travada(
            [terminal, transicao],
            plataforma="Mercado Livre", meli_status=meli,
            status_bling="Aguardando Devolução",
        )
        is False
    )


def test_devolucao_travada_respeita_regra_de_nao_fazer_nada():
    # Devolução já ENTREGUE ao vendedor e disputa ganha por ele: a aba Status tem
    # regra explícita "Entregue → (nada)". Decisão do operador, não buraco —
    # o radar não pode ressuscitar essas linhas no painel (pedidos 285872/289958).
    meli = {
        "order_status": "paid", "ship_status": "delivered", "return_status": "delivered",
        "claim_stage": "claim", "claim_status": "closed", "benefited": "respondent",
    }
    chave = logistica_rules.assinatura_para("Mercado Livre", meli)
    sem_acao = _rule(plataforma="Mercado Livre", status_plataforma=chave, status_atual="Entregue")
    assert (
        logistica_match.devolucao_travada(
            [sem_acao], plataforma="Mercado Livre", meli_status=meli, status_bling="Entregue"
        )
        is False
    )


def test_devolucao_travada_so_com_devolucao_viva_e_bling_atrasado():
    vivo = {"return_status": "ready_to_ship"}
    encerrado = {"return_status": "cancelled"}
    sem_dev = {"order_status": "paid", "ship_status": "delivered"}
    kw = {"plataforma": "Mercado Livre", "status_bling": "Entregue"}
    assert logistica_match.devolucao_travada([], meli_status=vivo, **kw) is True
    # Devolução encerrada ou inexistente: nada a destravar.
    assert logistica_match.devolucao_travada([], meli_status=encerrado, **kw) is False
    assert logistica_match.devolucao_travada([], meli_status=sem_dev, **kw) is False
    assert logistica_match.devolucao_travada([], meli_status=None, **kw) is False
    # Bling já adiante na esteira (ou fora dela): não é atraso.
    for situacao in ("Aguardando Devolução", "Cancelado", "Resolvido", "Problemas", None):
        assert (
            logistica_match.devolucao_travada(
                [], plataforma="Mercado Livre", meli_status=vivo, status_bling=situacao
            )
            is False
        )
    # "Enviado Etiqueta" é apelido de "Em digitação" — conta como esteira.
    assert (
        logistica_match.devolucao_travada(
            [], plataforma="Mercado Livre", meli_status=vivo, status_bling="Enviado Etiqueta"
        )
        is True
    )


def test_devolucao_travada_shopee_e_tiktok():
    # O sinal de devolução viva vale pros três marketplaces que expõem returns.
    for plat, status in (("Shopee", "REQUESTED"), ("TikTok", "RETURN_OR_REFUND_REQUEST_PENDING")):
        assert (
            logistica_match.devolucao_travada(
                [], plataforma=plat, meli_status={"return_status": status},
                status_bling="Em andamento",
            )
            is True
        )


# ---- endpoint GET /api/logistica ----


@pytest.mark.asyncio
async def test_list_traz_casador(
    client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    auth_as(admin)
    meli = {"order_status": "paid", "ship_status": "delivered"}
    chave = logistica_rules.assinatura_pt(meli)
    assert chave  # "Pago | Entregue"

    # Regra na aba Status que casa com a chave, com um par de ações.
    rs = await client.post(
        "/api/logistica/status",
        json={
            "status_plataforma": chave,
            "alterar_status_bling": "Em andamento",
            "abrir_chamado": True,
        },
    )
    assert rs.status_code == 201, rs.text
    status_id = rs.json()["id"]

    # Pedido ML com a mesma assinatura.
    rc = await client.post(
        "/api/logistica",
        json={"plataforma": "Mercado Livre", "meli_status": meli},
    )
    assert rc.status_code == 201, rc.text

    r = await client.get("/api/logistica?plataforma=ml")
    assert r.status_code == 200, r.text
    linha = next(x for x in r.json() if x["status_plataforma"] == chave)
    assert linha["acao_match"] is True
    assert linha["acao_status_id"] == status_id
    assert linha["acao_resumo"] == ["Status Bling → Em andamento", "Abrir chamado"]


@pytest.mark.asyncio
async def test_list_sem_regra_acao_match_false(
    client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    auth_as(admin)
    meli = {"order_status": "paid", "ship_status": "shipped"}
    rc = await client.post(
        "/api/logistica",
        json={"plataforma": "Mercado Livre", "meli_status": meli},
    )
    assert rc.status_code == 201, rc.text
    chave = logistica_rules.assinatura_pt(meli)

    r = await client.get("/api/logistica?plataforma=ml")
    assert r.status_code == 200, r.text
    linha = next(x for x in r.json() if x["status_plataforma"] == chave)
    assert linha["acao_match"] is False
    assert linha["acao_status_id"] is None
    assert linha["acao_resumo"] == []


# ---- Condição "Localização contém" (Vinicius 06/10, ML 300064) ----

_APREENDIDO = "BR — Objeto apreendido por órgão de fiscalização"


def _cands(rows, localizacao, plataforma="Mercado Livre", assinatura="Pago | Enviado"):
    return logistica_match.find_matching_rules(
        rows, assinatura=assinatura, plataforma=plataforma, localizacao=localizacao
    )


def test_localizacao_casa_sem_maiuscula_nem_acento():
    r = _rule(status_plataforma="Pago | Enviado", localizacao_contem="Apreensão; EXTRAVIADO")
    assert logistica_match.localizacao_casa(r, "Objeto em apreensao pela fiscalização")
    assert logistica_match.localizacao_casa(r, "objeto extraviado")
    assert not logistica_match.localizacao_casa(r, "Objeto em trânsito")
    assert not logistica_match.localizacao_casa(r, None)
    assert not logistica_match.localizacao_casa(r, "")
    # Sem condição: vale sempre, até sem Localização.
    assert logistica_match.localizacao_casa(_rule(status_plataforma="x"), None)


def test_regra_com_condicao_passa_na_frente_da_normal():
    normal = _rule(plataforma="Mercado Livre", status_plataforma="Pago | Enviado",
                   status_atual="Em andamento")
    apreendido = _rule(plataforma="Mercado Livre", status_plataforma="Pago | Enviado",
                       status_atual="Em andamento", localizacao_contem="apreendido",
                       monitoramento=True)
    rows = [normal, apreendido]

    cands = _cands(rows, _APREENDIDO)
    assert cands == [apreendido, normal]  # com condição na frente
    assert logistica_match.regra_ativa(cands, "Em andamento") is apreendido
    assert logistica_match.deve_monitorar(cands, "Em andamento") is True  # fica na tela

    cands = _cands(rows, "Objeto em trânsito - por favor aguarde")
    assert cands == [normal]
    assert logistica_match.deve_monitorar(cands, "Em andamento") is False
    assert logistica_match.estado_resolvido(cands, "Em andamento") is True  # some, como hoje


def test_condicao_geral_vence_especifica_sem_condicao():
    especifica = _rule(plataforma="Mercado Livre", status_plataforma="Pago | Enviado")
    geral_cond = _rule(status_plataforma="Pago | Enviado", localizacao_contem="apreendido")
    assert _cands([especifica, geral_cond], _APREENDIDO) == [geral_cond, especifica]
    assert _cands([especifica, geral_cond], "Em trânsito") == [especifica]
    # No estado coberto pela geral com condição (curinga), ela decide sozinha.
    assert logistica_match.regras_aplicaveis(
        _cands([especifica, geral_cond], _APREENDIDO), "Em andamento"
    ) == [geral_cond]


def test_condicao_especifica_vence_condicao_geral():
    geral_cond = _rule(status_plataforma="Pago | Enviado", localizacao_contem="apreendido")
    esp_cond = _rule(plataforma="Mercado Livre", status_plataforma="Pago | Enviado",
                     localizacao_contem="fiscalização")
    assert _cands([geral_cond, esp_cond], _APREENDIDO) == [esp_cond]
    assert _cands([geral_cond, esp_cond], _APREENDIDO, plataforma="Shopee") == [geral_cond]


def test_condicao_que_nao_casa_nao_conta():
    # Regra da plataforma com condição que não casa não tira a geral do jogo.
    esp_cond = _rule(plataforma="Mercado Livre", status_plataforma="Pago | Enviado",
                     localizacao_contem="extraviado")
    geral = _rule(status_plataforma="Pago | Enviado")
    assert _cands([esp_cond, geral], _APREENDIDO) == [geral]
    assert _cands([esp_cond], _APREENDIDO) == []
    assert _cands([esp_cond], None) == []


def test_estado_sem_regra_com_condicao_cai_na_normal():
    # Vinicius 16/10: a regra com condição só decide nos estados que ela lista.
    # O apreendido foi pra Problemas; com condição só há regra pra "Em
    # andamento" → em Problemas decide a normal da chave (aqui sem ação nem
    # Monitorar: some do painel — pra segurar, cadastrar a condição também em
    # Problemas, com Monitorar).
    normal_problemas = _rule(plataforma="Mercado Livre", status_plataforma="Pago | Enviado",
                             status_atual="Problemas")
    apreendido = _rule(plataforma="Mercado Livre", status_plataforma="Pago | Enviado",
                       status_atual="Em andamento", localizacao_contem="apreendido",
                       monitoramento=True)
    cands = _cands([normal_problemas, apreendido], _APREENDIDO)
    assert cands == [apreendido, normal_problemas]
    assert logistica_match.regra_ativa(cands, "Problemas") is normal_problemas
    assert logistica_match.estado_resolvido(cands, "Problemas") is True
    assert logistica_match.deve_monitorar(cands, "Problemas") is False

    apreendido_problemas = _rule(plataforma="Mercado Livre", status_plataforma="Pago | Enviado",
                                 status_atual="Problemas", localizacao_contem="apreendido",
                                 monitoramento=True)
    cands = _cands([normal_problemas, apreendido, apreendido_problemas], _APREENDIDO)
    assert logistica_match.regra_ativa(cands, "Problemas") is apreendido_problemas
    assert logistica_match.deve_monitorar(cands, "Problemas") is True


def test_estado_sem_regra_nenhuma_segue_vermelho():
    # Nem com condição nem normal pro estado: combinação sem cadastro, vermelha.
    normal = _rule(plataforma="Mercado Livre", status_plataforma="Pago | Enviado",
                   status_atual="Em aberto")
    apreendido = _rule(plataforma="Mercado Livre", status_plataforma="Pago | Enviado",
                       status_atual="Em andamento", localizacao_contem="apreendido")
    cands = _cands([normal, apreendido], _APREENDIDO)
    assert logistica_match.regra_ativa(cands, "Problemas") is None
    assert logistica_match.estado_resolvido(cands, "Problemas") is False


def test_amazon_302142_entregue_aguardando_devolucao_nao_fica_vermelho():
    # Vinicius 16/10: Amazon "Enviado" com a Localização "Objeto entregue ao
    # destinatário" e o Bling em "Aguardando Devolução". A regra com condição
    # (Em andamento → Entregue) não cobre esse estado; a normal da chave cobre
    # (sem ação) → resolve, não pinta.
    def amz(**kw):
        return _rule(plataforma="Amazon", status_plataforma="Enviado", **kw)

    entregue = amz(status_atual="Em andamento",
                   localizacao_contem="objeto entregue ao destinatário",
                   alterar_status_bling="Entregue")
    normal = amz(status_atual="Aguardando Devolução; Em andamento; Em digitação; Entregue")
    loc = "Sao Luis/Sao Luis — Objeto entregue ao destinatário"
    cands = _cands([entregue, normal], loc, plataforma="Amazon", assinatura="Enviado")

    assert logistica_match.regra_ativa(cands, "Aguardando Devolução") is normal
    assert logistica_match.estado_resolvido(cands, "Aguardando Devolução") is True
    # Em andamento a condição segue mandando: troca pra Entregue pendente.
    assert logistica_match.regra_ativa(cands, "Em andamento") is entregue
    assert logistica_match.estado_resolvido(cands, "Em andamento") is False
    # Já em Entregue: a normal cobre, nada a fazer.
    assert logistica_match.estado_resolvido(cands, "Entregue") is True


def test_juntar_localizacao_contem_normaliza():
    j = logistica_match.juntar_localizacao_contem
    assert j("apreendido;  Apreendido ; extraviado;") == "apreendido; extraviado"
    assert j(["Apreensão", "apreensao", " roubo  furtado "]) == "Apreensão; roubo furtado"
    assert j("") is None
    assert j(None) is None
    assert j([" ", ";"]) is None


def test_regras_repetidas_respeitam_a_condicao():
    base = {"plataforma": "Mercado Livre", "status_plataforma": "Pago | Enviado",
            "monitoramento": True}
    sem = _rule(id=uuid.uuid4(), status_atual="Em aberto", **base)
    com = _rule(id=uuid.uuid4(), status_atual="Em andamento", localizacao_contem="apreendido",
                **base)
    grupos, conflitos = logistica_match.regras_repetidas([sem, com])
    assert grupos == [] and conflitos == []  # condições diferentes não se juntam

    com2 = _rule(id=uuid.uuid4(), status_atual="Problemas", localizacao_contem="APREENDIDO",
                 **base)
    grupos, _ = logistica_match.regras_repetidas([sem, com, com2])
    assert len(grupos) == 1
    assert {grupos[0].manter.id, *(r.id for r in grupos[0].apagar)} == {com.id, com2.id}


@pytest.mark.asyncio
async def test_list_condicao_localizacao_mostra_o_apreendido(
    client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    auth_as(admin)
    meli = {"order_status": "paid", "ship_status": "shipped"}
    chave = logistica_rules.assinatura_pt(meli)

    rn = await client.post(
        "/api/logistica/status",
        json={"plataforma": "Mercado Livre", "status_plataforma": chave,
              "status_atual": ["Em andamento"]},
    )
    assert rn.status_code == 201, rn.text
    rc = await client.post(
        "/api/logistica/status",
        json={"plataforma": "Mercado Livre", "status_plataforma": chave,
              "status_atual": ["Em andamento"], "localizacao_contem": " apreendido ;",
              "monitoramento": True},
    )
    assert rc.status_code == 201, rc.text
    assert rc.json()["localizacao_contem"] == "apreendido"

    for pedido, loc in (("300064", _APREENDIDO), ("300065", "Objeto em trânsito")):
        r = await client.post(
            "/api/logistica",
            json={"plataforma": "Mercado Livre", "pedido_bling": pedido, "meli_status": meli,
                  "localizacao": loc, "status_bling": "Em andamento"},
        )
        assert r.status_code == 201, r.text

    lista = (await client.get("/api/logistica?plataforma=ml")).json()
    linhas = {x["pedido_bling"]: x for x in lista}
    assert linhas["300064"]["acao_status_id"] == rc.json()["id"]
    assert linhas["300064"]["acao_monitorar"] is True
    assert linhas["300065"]["acao_status_id"] == rn.json()["id"]
    assert linhas["300065"]["acao_monitorar"] is False
    assert linhas["300065"]["acao_resolvido"] is True

    # M-793: apagar a condição deixaria a regra na chave da normal, com a mesma
    # Situação e outra ação (Monitorar) — contradição: 409, nada muda.
    rp = await client.patch(
        f"/api/logistica/status/{rc.json()['id']}", json={"localizacao_contem": ""}
    )
    assert rp.status_code == 409, rp.text
    assert rp.json()["detail"]["id"] == rn.json()["id"]
    assert rp.json()["detail"]["message"] == (
        f"Já existe regra para Mercado Livre · {chave} · Situação Em andamento que faz "
        "outra coisa. Ajuste a existente."
    )
    regras = {x["id"]: x for x in (await client.get("/api/logistica/status")).json()}
    assert regras[rc.json()["id"]]["localizacao_contem"] == "apreendido"
    # Sem a condição E sem o Monitorar ela fica igual à normal: as duas juntam
    # (fica a normal, a mais antiga).
    rp = await client.patch(
        f"/api/logistica/status/{rc.json()['id']}",
        json={"localizacao_contem": "", "monitoramento": False},
    )
    assert rp.status_code == 200, rp.text
    assert rp.json()["id"] == rn.json()["id"]
    assert rp.json()["localizacao_contem"] is None
    assert rp.json()["removidas"] == [rc.json()["id"]]


@pytest.mark.asyncio
async def test_list_amazon_302142_condicao_nao_tira_a_normal_de_outro_estado(
    client: AsyncClient, admin: User, auth_as: Callable[[User | None], None]
):
    auth_as(admin)
    amz = {"order_status": "Shipped"}
    chave = logistica_rules.assinatura_para("Amazon", amz)
    assert chave == "Enviado"

    rc = await client.post(
        "/api/logistica/status",
        json={"plataforma": "Amazon", "status_plataforma": chave,
              "status_atual": ["Em andamento"],
              "localizacao_contem": "objeto entregue ao destinatário",
              "alterar_status_bling": "Entregue"},
    )
    assert rc.status_code == 201, rc.text
    rn = await client.post(
        "/api/logistica/status",
        json={"plataforma": "Amazon", "status_plataforma": chave,
              "status_atual": ["Aguardando Devolução", "Em andamento", "Em digitação",
                               "Entregue"]},
    )
    assert rn.status_code == 201, rn.text

    loc = "Sao Luis/Sao Luis — Objeto entregue ao destinatário"
    for pedido, status_bling in (("302142", "Aguardando Devolução"), ("302143", "Em andamento")):
        r = await client.post(
            "/api/logistica",
            json={"plataforma": "Amazon", "pedido_bling": pedido, "meli_status": amz,
                  "localizacao": loc, "status_bling": status_bling},
        )
        assert r.status_code == 201, r.text

    lista = (await client.get("/api/logistica?plataforma=amazon")).json()
    linhas = {x["pedido_bling"]: x for x in lista}
    # Aguardando Devolução: a normal cobre → casa e resolve (não pinta, some).
    assert linhas["302142"]["acao_match"] is True
    assert linhas["302142"]["acao_status_id"] == rn.json()["id"]
    assert linhas["302142"]["acao_resolvido"] is True
    # Em andamento: a com condição manda (troca pra Entregue pendente).
    assert linhas["302143"]["acao_status_id"] == rc.json()["id"]
    assert linhas["302143"]["acao_resolvido"] is False


# ---- Flex tem as regras dele (Vinicius 13/11/2026, Shopee 308933) ----


def test_plataforma_da_regra_flex():
    pr = logistica_match.plataforma_da_regra
    assert pr("Shopee", True) == "Shopee Flex"
    assert pr("Mercado Livre", True) == "Mercado Livre Flex"
    assert pr(" mercado livre ", True) == "Mercado Livre Flex"
    # Não é Flex, ou ainda não lido: a plataforma do pedido.
    assert pr("Shopee", False) == "Shopee"
    assert pr("Shopee", None) == "Shopee"
    # Plataforma sem Flex não muda.
    assert pr("Amazon", True) == "Amazon"


def test_pedido_flex_nao_casa_regra_da_shopee():
    shopee = _rule(plataforma="Shopee", status_plataforma="Processado", status_atual="Em digitação")
    plat = logistica_match.plataforma_regra_da_linha(
        _linha(plataforma="Shopee", envio_flex=True)
    )
    assert logistica_match.find_matching_rules(
        [shopee], assinatura="Processado", plataforma=plat, localizacao=None
    ) == []


def test_pedido_flex_casa_so_a_regra_flex():
    shopee = _rule(plataforma="Shopee", status_plataforma="Processado")
    flex = _rule(plataforma="Shopee Flex", status_plataforma="Processado", monitoramento=True)
    flex_row = _linha(plataforma="Shopee", envio_flex=True)
    normal_row = _linha(plataforma="Shopee", envio_flex=False)
    for row, esperado in ((flex_row, [flex]), (normal_row, [shopee])):
        assert logistica_match.find_matching_rules(
            [shopee, flex],
            assinatura="Processado",
            plataforma=logistica_match.plataforma_regra_da_linha(row),
            localizacao=None,
        ) == esperado


def test_pedido_flex_segue_a_regra_geral():
    geral = _rule(plataforma=None, status_plataforma="Enviado", monitoramento=True)
    row = _linha(plataforma="Mercado Livre", envio_flex=True)
    assert logistica_match.find_matching_rules(
        [geral],
        assinatura="Enviado",
        plataforma=logistica_match.plataforma_regra_da_linha(row),
        localizacao=None,
    ) == [geral]


def test_robo_status_bling_usa_a_regra_flex():
    from app.services import logistica_bling

    shopee = _rule(
        plataforma="Shopee", status_plataforma="Processado", alterar_status_bling="Cancelado"
    )
    flex = _rule(
        plataforma="Shopee Flex",
        status_plataforma="Processado",
        alterar_status_bling="Em andamento",
    )
    meli = {"order_status": "PROCESSED"}
    chave = logistica_rules.assinatura_para("Shopee", meli)
    assert chave == "Processado"
    row = _linha(plataforma="Shopee", envio_flex=True, meli_status=meli)
    # Sem regra Flex: o robô não usa a da Shopee.
    assert logistica_bling.alterar_status_bling_para([shopee], row) is None
    assert logistica_bling.alterar_status_bling_para([shopee, flex], row) == "Em andamento"


def _linha(**kw):
    from app.models import Logistica

    return Logistica(**kw)


@pytest.mark.asyncio
async def test_list_pedido_flex_sem_regra_flex_fica_vermelho(
    client: AsyncClient,
    db: AsyncSession,
    admin: User,
    auth_as: Callable[[User | None], None],
):
    """Caso 308933: a regra "Shopee · Processado · Em digitação" (sem ação)
    escondia o pedido da Entrega Direta. Agora o Flex não usa ela: sem regra
    Shopee Flex, fica vermelho (sem match, não resolvido); com a regra Flex,
    vale a dela."""
    from app.models import Logistica

    auth_as(admin)
    meli = {"order_status": "PROCESSED", "logistics_status": "LOGISTICS_REQUEST_CREATED"}
    chave = logistica_rules.assinatura_para("Shopee", meli)
    rs = await client.post(
        "/api/logistica/status",
        json={"plataforma": "Shopee", "status_plataforma": chave, "status_atual": ["Em digitação"]},
    )
    assert rs.status_code == 201, rs.text
    for pedido, flex in (("308933", True), ("308934", False)):
        db.add(
            Logistica(
                plataforma="Shopee",
                pedido_bling=pedido,
                meli_status=meli,
                status_bling="Em digitação",
                envio_flex=flex,
            )
        )
    await db.commit()

    lista = (await client.get("/api/logistica?plataforma=shopee")).json()
    linhas = {x["pedido_bling"]: x for x in lista}
    # Pedido comum: a regra da Shopee, sem ação → resolvido (escondido).
    assert linhas["308934"]["acao_status_id"] == rs.json()["id"]
    assert linhas["308934"]["acao_resolvido"] is True
    # O pedido Flex fica só na aba Flex (13/11/2026) para quem vê o Flex.
    assert "308933" not in linhas
    lista = (await client.get("/api/logistica?envio=flex")).json()
    linhas = {x["pedido_bling"]: x for x in lista}
    # Pedido Flex: nenhuma regra Shopee Flex → vermelho.
    assert linhas["308933"]["acao_match"] is False
    assert linhas["308933"]["acao_resolvido"] is False

    rf = await client.post(
        "/api/logistica/status",
        json={
            "plataforma": "Shopee Flex",
            "status_plataforma": chave,
            "status_atual": ["Em digitação"],
            "monitoramento": True,
        },
    )
    assert rf.status_code == 201, rf.text
    lista = (await client.get("/api/logistica?envio=flex")).json()
    linhas = {x["pedido_bling"]: x for x in lista}
    assert linhas["308933"]["acao_status_id"] == rf.json()["id"]
    assert linhas["308933"]["acao_monitorar"] is True
    assert "308934" not in linhas
