"""`semear` e `conferir` do Cadastro dos envios Threema (tarefa 16, C5).

* invariante: depois de `semear --aplicar` de todas as fatias, `conferir` dá 0
  diferenças em todas as chaves e escopos (regras com 👤 inclusive);
* os grupos da semente nascem com a lista de hoje; o ID compartilhado fica com
  o usuário ativo (admin, depois o mais antigo); ID desconhecido vira contato
  com o nome do .env (ou "Sem nome"); ID torto fica de fora e aparece;
* sem `--aplicar` nada é gravado; rodar duas vezes não muda nada;
  `--sobrescrever` é recusado em chave migrada e refaz a semente velha;
  grupo com pessoas diferentes para o comando sem gravar nada;
* regra com 👤 e sem mensagem também é semeada; o Mac não é tocado;
* a linha de comando mascara os IDs e sai com 1 quando há diferença.
"""

from __future__ import annotations

import pytest
from sqlalchemy import func, select, text

from app.config import get_settings
from app.models import (
    ThreemaContato,
    ThreemaEnvio,
    ThreemaEnvioDestinatario,
    ThreemaGrupo,
    ThreemaGrupoMembro,
    ThreemaInformarConfig,
    User,
    UserRole,
    UserStatus,
)
from app.services import threema_envios
from app.services.threema_catalogo import (
    ENVIOS,
    G_AVISOS_GERAIS,
    G_ESTOQUE_NF,
    G_IA_CHAMADO,
    K,
)
from tests.test_threema_resolver import desmigrar, migrar
from tests.threema_cadastro_apoio import (  # noqa: F401 — fixture
    ID,
    limpar_ouvidoria,
    montar,
)

pytestmark = pytest.mark.usefixtures("limpar_ouvidoria")


def _desmigrar_fatia(monkeypatch, fatia: str) -> None:
    """As chaves da fatia com `migrado=False` (como no código em que ainda não
    foram publicadas) — é o que deixa o `--sobrescrever`. A regra da semente
    continua a de AGORA: para simular o código de antes de verdade, use
    `codigo_da_f1`."""
    desmigrar(monkeypatch, *(d.chave for d in ENVIOS if d.fatia == fatia and d.migrado))


def regra_da_f1(d) -> bool:
    """O `_lista_vazia_desliga` do código da F1 (commit 0f965b23): só a lista
    do .env; a linha do Informar vazia de envio automático ainda não."""
    return d.interruptor == "proprio" and bool(d.legado.envs) and not d.legado.interruptor_env


def codigo_da_f1(monkeypatch) -> None:
    """O código da F1 rodando a semente da F2 (o procedimento antigo do
    desenho: "antes de publicar, com o código antigo"): as chaves da F2 ainda
    não migradas E a regra da lista vazia da F1 (sem ela, a semente não
    desliga a linha do Informar vazia e não tira a lista vazia do grupo). Use
    num `monkeypatch.context()` para voltar ao código da F2 depois."""
    _desmigrar_fatia(monkeypatch, "F2")
    monkeypatch.setattr(threema_envios, "_lista_vazia_desliga", regra_da_f1)


async def _semear(db, fatia, **kw):
    res = await threema_envios.semear(db, fatia=fatia, **kw)
    await db.commit()
    return res


async def _todas(db) -> None:
    for fatia in ("F1", "F2", "F3", "F4"):
        await _semear(db, fatia, aplicar=True)


async def _contagem(db) -> dict[str, int]:
    await db.commit()
    out = {}
    for modelo in (ThreemaEnvioDestinatario, ThreemaGrupo, ThreemaGrupoMembro, ThreemaContato):
        out[modelo.__tablename__] = (
            await db.execute(select(func.count()).select_from(modelo))
        ).scalar_one()
    out["semeados"] = (
        await db.execute(
            select(func.count())
            .select_from(ThreemaEnvio)
            .where(ThreemaEnvio.semeado_em.is_not(None))
        )
    ).scalar_one()
    return out


@pytest.mark.asyncio
async def test_semente_de_todas_as_fatias_e_conferir_sem_diferenca(db, monkeypatch):
    c = await montar(db, monkeypatch)
    # antes: tudo sem semente, e a conferência sem filtro não reprova
    antes = await threema_envios.conferir(db)
    assert {x.situacao for x in antes} == {"sem_semente"}
    await _todas(db)
    itens = await threema_envios.conferir(db)
    diferentes = [
        (x.chave, x.escopo, x.so_no_legado, x.so_no_cadastro)
        for x in itens
        if x.situacao != "igual"
    ]
    assert diferentes == []
    # todas as chaves do servidor gerenciadas, e o item 1 com as 2 regras de 👤
    gerenciados = {d.chave for d in ENVIOS if d.onde_roda == "servidor" and d.gerenciado}
    assert {x.chave for x in itens} == gerenciados
    escopos = {x.escopo for x in itens if x.chave == K.LOGISTICA_MENSAGEM_REGRA}
    assert escopos == {
        None,
        str(c.regras["com_pessoa"].id),
        str(c.regras["pessoa_sem_mensagem"].id),
    }
    # o Mac e os informativos não foram tocados
    linhas = {r.chave: r for r in (await db.execute(select(ThreemaEnvio))).scalars()}
    for d in ENVIOS:
        assert (linhas[d.chave].semeado_em is not None) == (d.chave in gerenciados), d.chave
    # a semente não mexe no liga/desliga, fora o envio cujo desligado de hoje
    # é a lista vazia: no cenário, o da soma por família (o .env dele não tem
    # ninguém, como em produção) e o prazo de resposta das Devoluções (a linha
    # `devolucoes_auto` não existe, como em produção) nascem desligados
    assert {d.chave for d in ENVIOS if linhas[d.chave].ativo is not None} == {
        K.PRODUTOS_VIGIA_SOMA_FAMILIA,
        K.DEVOLUCOES_PRAZO_RESPOSTA_LOJA,
    }
    assert linhas[K.PRODUTOS_VIGIA_SOMA_FAMILIA].ativo is False
    assert linhas[K.DEVOLUCOES_PRAZO_RESPOSTA_LOJA].ativo is False


@pytest.mark.asyncio
async def test_os_grupos_da_semente_nascem_com_a_lista_de_hoje(db, monkeypatch):
    c = await montar(db, monkeypatch)
    await _semear(db, "F1", aplicar=True)
    grupos = {g.nome: g for g in (await db.execute(select(ThreemaGrupo))).scalars()}
    assert set(grupos) == {G_AVISOS_GERAIS, G_ESTOQUE_NF, "TikTok e chamados"}

    async def membros(nome):
        ms = (
            await db.execute(
                select(ThreemaGrupoMembro)
                .where(ThreemaGrupoMembro.grupo_id == grupos[nome].id)
                .order_by(ThreemaGrupoMembro.ordem)
            )
        ).scalars()
        return [m.user_id for m in ms]

    u = c.usuarios
    assert await membros(G_ESTOQUE_NF) == [
        u[q].id for q in ("londres", "harry", "heisenberg", "cairo_sa")
    ]
    assert await membros(G_AVISOS_GERAIS) == [u[q].id for q in ("churchill", "londres", "cairo_sa")]
    # os envios do grupo apontam para o grupo (uma linha)
    linhas = (
        (
            await db.execute(
                select(ThreemaEnvioDestinatario).where(
                    ThreemaEnvioDestinatario.envio_chave == K.CONTROLE_ESTOQUE_NF_SEM_LEITURA_BLING
                )
            )
        )
        .scalars()
        .all()
    )
    assert [(x.tipo, x.grupo_id, x.criado_por) for x in linhas] == [
        ("grupo", grupos[G_ESTOQUE_NF].id, "semente F1")
    ]
    # envio sem grupo: uma linha por pessoa, na ordem (o Tuta: o thatcher)
    tuta = (
        (
            await db.execute(
                select(ThreemaEnvioDestinatario).where(
                    ThreemaEnvioDestinatario.envio_chave == K.DEVOLUCOES_CODIGOS_TUTA_SERVIDOR
                )
            )
        )
        .scalars()
        .all()
    )
    assert [(x.tipo, x.user_id) for x in tuta] == [("usuario", u["thatcher"].id)]


@pytest.mark.asyncio
async def test_id_compartilhado_fica_com_o_usuario_ativo_admin_primeiro(db, monkeypatch):
    c = await montar(db, monkeypatch)
    # M5: "cairo" suspenso e "cairo sa" ativo → cairo sa (sem aviso: só 1 ativo)
    # e dois ATIVOS com o mesmo ID: o admin vence, e o caso é impresso
    outro = User(
        open_id="email:outro@davinci-test.com",
        email="outro@davinci-test.com",
        name="outro londres",
        role=UserRole.USER,
        status=UserStatus.ACTIVE,
        threema=ID["londres"],
    )
    db.add(outro)
    await db.commit()
    res = await _semear(db, "F1", aplicar=True)
    g = (
        await db.execute(select(ThreemaGrupo).where(ThreemaGrupo.nome == G_AVISOS_GERAIS))
    ).scalar_one()
    membros = (
        (
            await db.execute(
                select(ThreemaGrupoMembro.user_id).where(ThreemaGrupoMembro.grupo_id == g.id)
            )
        )
        .scalars()
        .all()
    )
    assert c.usuarios["londres"].id in membros and outro.id not in membros
    assert c.usuarios["cairo_sa"].id in membros and c.usuarios["cairo"].id not in membros
    assert any("2 usuários ativos" in caso and "ficou com londres" in caso for caso in res.casos)
    assert not any("cairo" in caso for caso in res.casos)


@pytest.mark.asyncio
async def test_id_desconhecido_vira_contato_e_id_torto_fica_de_fora(db, monkeypatch):
    await montar(db, monkeypatch)
    s = get_settings()
    monkeypatch.setattr(
        s, "shipment_muda_threema_recipients", f"{ID['so_env']},TSTX0010,ROMA,{ID['roma']}"
    )
    res = await _semear(db, "F1", chaves=[K.LOGISTICA_LOJA_MUDA], aplicar=True)
    contatos = {
        c.threema_id: (c.nome, c.origem)
        for c in (await db.execute(select(ThreemaContato))).scalars()
    }
    assert contatos[ID["so_env"]] == ("Só no env", "semeadura")
    assert contatos["TSTX0010"] == ("Sem nome (TS…)", "semeadura")
    assert contatos[ID["roma"]] == ("Roma", "migracao")  # o que já existia é reaproveitado
    # o contato novo também entra no espelho antigo (linha `diretorio`)
    espelho = (
        await db.execute(
            select(ThreemaInformarConfig.recipients).where(
                ThreemaInformarConfig.contexto == "diretorio"
            )
        )
    ).scalar_one()
    assert f"{ID['so_env']}:Só no env" in espelho.split(",")
    assert any("não tem o formato" in caso for caso in res.casos)
    # o ID torto aparece como diferença na conferência
    (item,) = await threema_envios.conferir(db, chaves=[K.LOGISTICA_LOJA_MUDA])
    assert item.situacao == "diferente"
    assert [x.id for x in item.so_no_legado] == ["ROMA"] and item.so_no_cadastro == []


@pytest.mark.asyncio
async def test_sem_aplicar_nada_e_gravado(db, monkeypatch):
    await montar(db, monkeypatch)
    antes = await _contagem(db)
    res = await _semear(db, "F2")
    assert not res.aplicado
    assert any(p.situacao == "semear" for p in res.planos)
    assert await _contagem(db) == antes


@pytest.mark.asyncio
async def test_rodar_duas_vezes_nao_muda_nada(db, monkeypatch):
    await montar(db, monkeypatch)
    await _semear(db, "F1", aplicar=True)
    depois_1 = await _contagem(db)
    ids_1 = sorted(
        str(x) for x in (await db.execute(select(ThreemaEnvioDestinatario.id))).scalars()
    )
    res = await _semear(db, "F1", aplicar=True)
    assert {p.situacao for p in res.planos} == {"ja_semeado"}
    assert await _contagem(db) == depois_1
    ids_2 = sorted(
        str(x) for x in (await db.execute(select(ThreemaEnvioDestinatario.id))).scalars()
    )
    assert ids_1 == ids_2


@pytest.mark.asyncio
async def test_sobrescrever_recusado_em_chave_migrada(db, monkeypatch):
    await montar(db, monkeypatch)
    migrar(monkeypatch, K.LOGISTICA_LOJA_MUDA)
    antes = await _contagem(db)
    with pytest.raises(threema_envios.CadastroError) as erro:
        await threema_envios.semear(db, fatia="F1", aplicar=True, sobrescrever=True)
    await db.rollback()
    res = erro.value.args[1]
    assert any("--sobrescrever recusado" in e and K.LOGISTICA_LOJA_MUDA in e for e in res.erros)
    assert await _contagem(db) == antes


@pytest.mark.asyncio
async def test_sobrescrever_refaz_a_semente_velha(db, monkeypatch):
    await montar(db, monkeypatch)
    _desmigrar_fatia(monkeypatch, "F1")
    await _semear(db, "F1", aplicar=True)
    # o .env mudou depois da semente: a semente envelheceu
    monkeypatch.setattr(get_settings(), "nf_sem_estoque_threema_recipients", ID["joana"])
    itens = await threema_envios.conferir(db, fatia="F1")
    velhas = {x.chave for x in itens if x.situacao == "diferente"}
    assert K.LOGISTICA_VIGIA_AUTOMACAO in velhas
    # sem --sobrescrever: já semeado, nada muda
    res = await _semear(db, "F1", aplicar=True)
    assert {p.situacao for p in res.planos} == {"ja_semeado"}
    await _semear(db, "F1", aplicar=True, sobrescrever=True)
    itens = await threema_envios.conferir(db, fatia="F1")
    assert [x.chave for x in itens if x.situacao != "igual"] == []


@pytest.mark.asyncio
async def test_sobrescrever_nao_refaz_grupo_usado_por_outra_fatia(db, monkeypatch):
    await montar(db, monkeypatch)
    _desmigrar_fatia(monkeypatch, "F1")
    await _semear(db, "F1", aplicar=True)
    await _semear(db, "F4", aplicar=True)  # item 1 usa "Avisos gerais" também
    monkeypatch.setattr(get_settings(), "threema_recipients", ID["joana"])
    with pytest.raises(threema_envios.CadastroError) as erro:
        await threema_envios.semear(db, fatia="F1", aplicar=True, sobrescrever=True)
    await db.rollback()
    erros = erro.value.args[1].erros
    assert any(G_AVISOS_GERAIS in e and K.LOGISTICA_MENSAGEM_REGRA in e for e in erros)


@pytest.mark.asyncio
async def test_grupo_com_pessoas_diferentes_para_sem_gravar(db, monkeypatch):
    await montar(db, monkeypatch)
    row = (
        await db.execute(
            select(ThreemaInformarConfig).where(
                ThreemaInformarConfig.contexto == "logistica_amazon"
            )
        )
    ).scalar_one()
    row.recipients = ID["joana"]
    await db.commit()
    antes = await _contagem(db)
    with pytest.raises(threema_envios.CadastroError) as erro:
        await threema_envios.semear(db, fatia="F2", aplicar=True)
    await db.rollback()
    assert any("'Amazon' sairia com pessoas diferentes" in e for e in erro.value.args[1].erros)
    assert await _contagem(db) == antes
    # e a linha de comando diz que nada foi gravado, com IDs mascarados
    saida: list[str] = []
    assert (
        await threema_envios.executar(["semear", "--fatia", "F2", "--aplicar"], saida.append) == 1
    )
    assert "RECUSADO, nada foi gravado" in saida[-1]
    assert not any(ID["joana"] in linha for linha in saida)


@pytest.mark.asyncio
async def test_regra_com_pessoa_e_sem_mensagem_tambem_e_semeada(db, monkeypatch):
    c = await montar(db, monkeypatch)
    await _semear(db, "F4", aplicar=True)
    linhas = (
        (
            await db.execute(
                select(ThreemaEnvioDestinatario).where(
                    ThreemaEnvioDestinatario.envio_chave == K.LOGISTICA_MENSAGEM_REGRA
                )
            )
        )
        .scalars()
        .all()
    )
    por_regra: dict = {}
    for x in linhas:
        por_regra.setdefault(x.logistica_status_id, []).append(x)
    assert set(por_regra) == {
        None,
        c.regras["com_pessoa"].id,
        c.regras["pessoa_sem_mensagem"].id,
    }
    assert [x.user_id for x in por_regra[c.regras["pessoa_sem_mensagem"].id]] == [
        c.usuarios["heisenberg"].id
    ]
    assert [x.tipo for x in por_regra[None]] == ["grupo"]  # o padrão: Avisos gerais


@pytest.mark.asyncio
async def test_linha_de_comando_mascara_e_reprova_a_diferenca(db, monkeypatch):
    await montar(db, monkeypatch)
    saida: list[str] = []
    # conferir sem filtro antes de semear: tudo sem semente, sai 0
    assert await threema_envios.executar(["conferir"], saida.append) == 0
    assert "sem semente: " in saida[-1]
    # com --fatia, sem semente reprova (é o portão da fatia)
    assert await threema_envios.executar(["conferir", "--fatia", "F1"], saida.append) == 1
    # semear: dry-run imprime o plano mascarado
    saida.clear()
    assert await threema_envios.executar(["semear", "--fatia", "F1"], saida.append) == 0
    texto = "\n".join(saida)
    assert "só o plano" in texto and "TS…" in texto
    for rid in ID.values():
        assert rid not in texto
    assert (
        await threema_envios.executar(["semear", "--fatia", "F1", "--aplicar"], saida.append) == 0
    )
    assert await threema_envios.executar(["conferir", "--fatia", "F1"], saida.append) == 0
    # alguém tira uma pessoa do grupo no Cadastro: a conferência mostra e reprova
    await db.execute(
        text(
            "DELETE FROM threema_grupo_membro WHERE user_id = "
            "(SELECT id FROM users WHERE name = 'heisenberg')"
        )
    )
    await db.commit()
    saida.clear()
    assert await threema_envios.executar(["conferir", "--fatia", "F1"], saida.append) == 1
    texto = "\n".join(saida)
    assert "só no legado: heisenberg (TS…)" in texto
    for rid in ID.values():
        assert rid not in texto
    assert await threema_envios.executar(["sincronizar"], saida.append) == 0
    assert "61 envios" in saida[-1]  # 63 até a M-1021 e a M-1022


@pytest.mark.asyncio
async def test_fatia_do_mac_e_chave_de_outra_fatia_sao_recusadas(db, monkeypatch):
    await montar(db, monkeypatch)
    with pytest.raises(threema_envios.CadastroError, match="fatia inválida"):
        await threema_envios.semear(db, fatia="mac")
    with pytest.raises(threema_envios.CadastroError, match="fora da seleção"):
        await threema_envios.semear(db, fatia="F1", chaves=[K.MARGEM_INFORMAR])
    with pytest.raises(threema_envios.CadastroError, match="fora da seleção"):
        await threema_envios.semear(db, fatia="F1", chaves=[K.DEVOLUCOES_CODIGOS_ML_TUTA])


@pytest.mark.asyncio
async def test_conferir_mostra_desligado_no_cadastro(db, monkeypatch):
    await montar(db, monkeypatch)
    await _semear(db, "F1", chaves=[K.LOGISTICA_LOJA_MUDA], aplicar=True)
    await db.execute(
        text("UPDATE threema_envio SET ativo = false WHERE chave = :c"),
        {"c": K.LOGISTICA_LOJA_MUDA},
    )
    await db.commit()
    (item,) = await threema_envios.conferir(db, chaves=[K.LOGISTICA_LOJA_MUDA])
    assert (item.situacao, item.ativo_legado, item.ativo_cadastro) == ("diferente", True, False)
    assert item.so_no_legado == [] and item.so_no_cadastro == []


@pytest.mark.asyncio
async def test_env_vazio_nasce_desligado_e_o_sobrescrever_acompanha_a_lista(db, monkeypatch):
    """Envio cujo desligado de hoje é o .env vazio (os portões de .env): a
    semente grava `ativo=false` com a lista vazia — NULL seria ligado com
    ninguém, com registro e sino a cada rodada — e a conferência dá igual.
    Refeita com gente no .env (`--sobrescrever`, código de antes da fatia),
    volta a NULL (o interruptor de hoje). Envio de outra fonte (o usuário pelo
    nome) não é tocado mesmo vazio."""
    await montar(db, monkeypatch, variante="vazias")
    _desmigrar_fatia(monkeypatch, "F1")
    chave = K.CONTROLE_ESTOQUE_NF_SEM_LEITURA_BLING
    res = await _semear(db, "F1", aplicar=True)
    planos = {p.chave: p for p in res.planos}
    assert (planos[chave].refs, planos[chave].ativo, planos[chave].grava_ativo) == ([], False, True)
    tuta = planos[K.DEVOLUCOES_CODIGOS_TUTA_SERVIDOR]  # "thatcher" sem Threema
    assert (tuta.refs, tuta.grava_ativo) == ([], False)
    linhas = {r.chave: r for r in (await db.execute(select(ThreemaEnvio))).scalars()}
    assert linhas[chave].ativo is False
    assert linhas[K.DEVOLUCOES_CODIGOS_TUTA_SERVIDOR].ativo is None
    itens = await threema_envios.conferir(db, fatia="F1")
    assert [x.chave for x in itens if x.situacao != "igual"] == []
    item = next(x for x in itens if x.chave == chave)
    assert (item.ativo_legado, item.ativo_cadastro, item.desligado_pela_lista) == (
        False,
        False,
        True,
    )
    # o .env ganhou gente: a semente envelheceu (lista e liga/desliga)
    monkeypatch.setattr(get_settings(), "nf_sem_estoque_threema_recipients", ID["joana"])
    (item,) = await threema_envios.conferir(db, chaves=[chave])
    assert (item.situacao, item.ativo_legado, item.ativo_cadastro) == ("diferente", True, False)
    await _semear(db, "F1", aplicar=True, sobrescrever=True)
    linha = await db.get(ThreemaEnvio, chave, populate_existing=True)
    assert linha.ativo is None
    (item,) = await threema_envios.conferir(db, chaves=[chave])
    assert (item.situacao, item.ativo_legado, item.ativo_cadastro) == ("igual", True, True)


@pytest.mark.asyncio
async def test_linha_do_informar_vazia_de_envio_automatico_nasce_desligada(db, monkeypatch):
    """F2: a linha do Informar vazia (ou ausente) de um envio AUTOMÁTICO é o
    desligado de hoje (`if not recipients: return`, calado): a semente grava
    `ativo=false` e a conferência dá igual. O botão (manual) vazio não: a lista
    vazia dele é o 422 do "Enviar agora", e o envio fica `ativo` NULL. A
    semente roda com o código da F2 (o procedimento do `semear`)."""
    await montar(db, monkeypatch, variante="vazias")
    chaves = [
        K.LOGISTICA_INFORMAR,
        K.LOGISTICA_AMAZON_INFORMAR,
        K.LOGISTICA_AMAZON_PRAZOS,
        K.DEVOLUCOES_PRAZO_RESPOSTA_LOJA,
        K.DEVOLUCOES_INFORMAR,
        K.CONTROLE_ESTOQUE_INFORMAR,
    ]
    res = await _semear(db, "F2", chaves=chaves, aplicar=True)
    planos = {p.chave: p for p in res.planos}
    automaticos = {K.LOGISTICA_AMAZON_PRAZOS, K.DEVOLUCOES_PRAZO_RESPOSTA_LOJA}
    for chave in chaves:
        esperado = (False, True) if chave in automaticos else (None, False)
        assert (planos[chave].ativo, planos[chave].grava_ativo) == esperado, chave
    texto = "\n".join(threema_envios._texto_semente(res))
    assert "nasce DESLIGADO (hoje a lista vazia do Informar é o desligado" in texto
    linhas = {r.chave: r for r in (await db.execute(select(ThreemaEnvio))).scalars()}
    assert {c: linhas[c].ativo for c in chaves} == {
        c: (False if c in automaticos else None) for c in chaves
    }
    itens = await threema_envios.conferir(db, chaves=chaves)
    assert [(x.chave, x.situacao) for x in itens] == [(c, "igual") for c in chaves]
    amazon = next(x for x in itens if x.chave == K.LOGISTICA_AMAZON_PRAZOS)
    assert (amazon.ativo_legado, amazon.ativo_cadastro, amazon.desligado_pela_lista) == (
        False,
        False,
        True,
    )
    # a linha ganhou gente: a semente envelheceu, e o texto diz qual lista
    row = (
        await db.execute(
            select(ThreemaInformarConfig).where(
                ThreemaInformarConfig.contexto == "logistica_amazon_auto"
            )
        )
    ).scalar_one()
    row.recipients = ID["joana"]
    await db.commit()
    (item,) = await threema_envios.conferir(db, chaves=[K.LOGISTICA_AMAZON_PRAZOS])
    assert (item.situacao, item.ativo_legado, item.ativo_cadastro) == ("diferente", True, False)
    # `ativo` NULL sem nenhuma linha (a semente de um código que ainda não
    # conhecia a regra) também é o desligado de hoje: igual
    row.recipients = ""
    await db.commit()
    linha = await db.get(ThreemaEnvio, K.LOGISTICA_AMAZON_PRAZOS, populate_existing=True)
    linha.ativo = None
    await db.commit()
    (item,) = await threema_envios.conferir(db, chaves=[K.LOGISTICA_AMAZON_PRAZOS])
    assert (item.situacao, item.ativo_legado, item.ativo_cadastro) == ("igual", False, False)
    # e o contrário: Cadastro ligado (de verdade) sem ninguém com a linha
    # vazia é diferença
    linha.ativo = True
    await db.commit()
    saida: list[str] = []
    assert (
        await threema_envios.executar(
            ["conferir", "--chaves", K.LOGISTICA_AMAZON_PRAZOS], saida.append
        )
        == 1
    )
    assert "(lista do Informar vazia)" in "\n".join(saida)


@pytest.mark.asyncio
async def test_lista_vazia_que_nasce_desligada_nao_entra_no_grupo(db, monkeypatch):
    """F2/C9d: a IA de Chamado parada (15) e o robô de Denúncia (44) dividem o
    grupo "IA de Chamado" (o 44 lia a `chamados_ia` de reserva). Com a linha
    `denuncia_robo` salva VAZIA (o 44 hoje não manda para ninguém, sem cair na
    reserva), o 44 nasce desligado e FORA do grupo — sem "pessoas diferentes"
    parando a semente — e o 15 fica no grupo com a lista dele."""
    await montar(db, monkeypatch, variante="vazias")
    chaves = [K.CHAMADOS_IA_PARADA, K.DENUNCIA_ROBO_PRECISA_ALGUEM]
    res = await _semear(db, "F2", chaves=chaves, aplicar=True)
    planos = {p.chave: p for p in res.planos}
    ia, robo = planos[K.CHAMADOS_IA_PARADA], planos[K.DENUNCIA_ROBO_PRECISA_ALGUEM]
    assert (ia.grupo, [r.threema_id for r in ia.refs], ia.ativo) == (
        G_IA_CHAMADO,
        [ID["cairo_sa"]],
        None,
    )
    assert (robo.grupo, robo.refs, robo.ativo, robo.grava_ativo) == (None, [], False, True)
    linhas = (
        (
            await db.execute(
                select(ThreemaEnvioDestinatario).where(
                    ThreemaEnvioDestinatario.envio_chave == K.DENUNCIA_ROBO_PRECISA_ALGUEM
                )
            )
        )
        .scalars()
        .all()
    )
    assert linhas == []
    itens = await threema_envios.conferir(db, chaves=chaves)
    assert [(x.chave, x.situacao) for x in itens] == [(c, "igual") for c in chaves]


@pytest.mark.asyncio
@pytest.mark.parametrize("variante", ["cheio", "reservas", "vazias"])
async def test_semente_da_f2_com_o_codigo_da_f2_confere_em_todas_as_variantes(
    db, monkeypatch, variante
):
    """O procedimento (docstring do `semear`): publicar a F2 — chave migrada
    sem semente usa o legado exato — e semear com o código DELA, sem
    `--sobrescrever`; o `conferir --fatia F2` dá 0 diferenças. O prazo de
    resposta das Devoluções (a linha `devolucoes_auto` não existe ou está
    vazia em todas as variantes, como em produção) nasce desligado."""
    await montar(db, monkeypatch, variante=variante)
    antes = await threema_envios.conferir(db, fatia="F2")
    assert {x.situacao for x in antes} == {"sem_semente"}
    assert all(x.migrado for x in antes)
    res = await _semear(db, "F2", aplicar=True)
    assert {p.situacao for p in res.planos} == {"semear"}
    saida: list[str] = []
    assert await threema_envios.executar(["conferir", "--fatia", "F2"], saida.append) == 0, saida
    linha = await db.get(ThreemaEnvio, K.DEVOLUCOES_PRAZO_RESPOSTA_LOJA, populate_existing=True)
    assert linha.ativo is False
    # rodar de novo (sem --sobrescrever) não muda nada
    antes = await _contagem(db)
    res = await _semear(db, "F2", aplicar=True)
    assert {p.situacao for p in res.planos} == {"ja_semeado"}
    assert await _contagem(db) == antes


@pytest.mark.asyncio
async def test_semente_da_f2_com_o_codigo_da_f1_nao_deixa_o_item_10_ligado_sem_ninguem(
    db, monkeypatch
):
    """Revisão da F2: a semente rodada com o código da F1 (o procedimento
    antigo) passa no portão de antes de publicar, mas deixa o prazo de
    resposta das Devoluções (10) `ativo` NULL e sem ninguém — a regra da F1
    não conhecia a linha do Informar vazia. Com o código da F2, NULL sem
    nenhuma linha é o desligado de hoje: a conferência continua igual e o
    resolver diz desligado (sem registro nem sino a cada rodada)."""
    await montar(db, monkeypatch)
    chave = K.DEVOLUCOES_PRAZO_RESPOSTA_LOJA
    with monkeypatch.context() as m:
        codigo_da_f1(m)
        await _semear(db, "F2", aplicar=True)
        antes = await threema_envios.conferir(db, fatia="F2")
        assert {x.situacao for x in antes} == {"igual"}
    linha = await db.get(ThreemaEnvio, chave, populate_existing=True)
    assert linha.ativo is None
    linhas = (
        (
            await db.execute(
                select(ThreemaEnvioDestinatario).where(
                    ThreemaEnvioDestinatario.envio_chave == chave
                )
            )
        )
        .scalars()
        .all()
    )
    assert linhas == []
    # publicada a F2: o conferir de depois também dá 0 diferenças
    itens = await threema_envios.conferir(db, fatia="F2")
    assert [(x.chave, x.situacao) for x in itens if x.situacao != "igual"] == []
    item = next(x for x in itens if x.chave == chave)
    assert (item.ativo_legado, item.ativo_cadastro, item.desligado_pela_lista) == (
        False,
        False,
        True,
    )
    threema_envios.limpar_cache()
    r = await threema_envios.resolver(chave, session=db)
    assert (r.via, r.ativo, r.ids, r.motivo) == ("cadastro", False, (), threema_envios.DESLIGADO)
    # o código da F2 por cima não muda a semente já feita (ja_semeado), e
    # continua desligado
    res = await _semear(db, "F2", aplicar=True)
    assert {p.situacao for p in res.planos} == {"ja_semeado"}


@pytest.mark.asyncio
async def test_semente_da_f2_com_o_codigo_da_f1_e_a_linha_da_denuncia_vazia_e_recusada(
    db, monkeypatch
):
    """Com a linha `denuncia_robo` salva vazia (o 44 não cai na reserva
    `chamados_ia`), o código da F1 junta o 15 e o 44 no grupo "IA de
    Chamado" com pessoas diferentes e RECUSA a fatia inteira (nada é
    gravado). Com o código da F2 (o procedimento), a mesma semente passa e
    confere."""
    await montar(db, monkeypatch, variante="vazias")
    antes = await _contagem(db)
    with monkeypatch.context() as m:
        codigo_da_f1(m)
        with pytest.raises(threema_envios.CadastroError) as erro:
            await threema_envios.semear(db, fatia="F2", aplicar=True)
        await db.rollback()
    erros = erro.value.args[1].erros
    assert any(G_IA_CHAMADO in e and K.DENUNCIA_ROBO_PRECISA_ALGUEM in e for e in erros), erros
    assert await _contagem(db) == antes
    await _semear(db, "F2", aplicar=True)
    itens = await threema_envios.conferir(db, fatia="F2")
    assert [(x.chave, x.situacao) for x in itens if x.situacao != "igual"] == []
