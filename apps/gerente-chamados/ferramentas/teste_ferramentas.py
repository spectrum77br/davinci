#!/usr/bin/env python3
"""Teste das ferramentas do gerente de chamados, sem rede e sem dado real.

    python3 ferramentas/teste_ferramentas.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from argparse import Namespace
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import abrir  # noqa: E402
import entrar  # noqa: E402
import evidencia  # noqa: E402
import ficha_caso  # noqa: E402
import ler_casos  # noqa: E402
import login_loja  # noqa: E402
import pronto  # noqa: E402
import propor  # noqa: E402
import tela_fase  # noqa: E402
import trabalho  # noqa: E402

AGORA = datetime(2026, 12, 14, 15, 0, tzinfo=timezone.utc)


def _m(dias: float, direcao: str, tipo: str, texto: str, status: str = "enviada") -> dict:
    return {"direcao": direcao, "tipo": tipo, "status": status,
            "created_at": (AGORA - timedelta(days=dias)).isoformat(), "texto": texto}


PEDIDO = ("Solicito a revisão do caso e o reembolso do valor do produto, pois a devolução "
          "chegou com o item danificado conforme as fotos enviadas na abertura.")
NEGA = ("A revisão foi concluída e a decisão foi mantida. Não consigo abrir outro atendimento "
        "para este mesmo caso.")


def _caso(*msgs: dict) -> dict:
    return {"chamado_id": "x", "pedido_bling": "1", "plataforma": "ml",
            "created_at": (AGORA - timedelta(days=30)).isoformat(), "mensagens": list(msgs)}


def main() -> None:
    f = ficha_caso.ficha
    # 1) caso limpo: uma abertura, uma resposta nova
    livre = f(_caso(_m(3, "enviada", "abertura", PEDIDO),
                    _m(2, "recebida", "resposta", "Recebemos a sua disputa, ela está em análise.")), agora=AGORA)
    assert livre["veredito"] == "LIVRE", livre

    # 2) o loop: mesmo pedido 3×, mesma resposta 3×
    loop = f(_caso(*[x for d in (9, 6, 3) for x in (
        _m(d, "enviada", "replica", PEDIDO + f" Pedido {d}."),
        _m(d - 0.5, "recebida", "resposta", "Olá! Já estamos verificando a sua solicitação, aguarde."))]), agora=AGORA)
    assert loop["veredito"] == "MUDE" and loop["mesmo_pedido_vezes"] == 3, loop

    # 3) decisão final e nós insistindo depois dela
    final = f(_caso(_m(9, "enviada", "abertura", PEDIDO), _m(8, "recebida", "resposta", NEGA),
                    _m(7, "enviada", "replica", "Peço que um supervisor reavalie com o orçamento em anexo."),
                    _m(6, "recebida", "resposta", NEGA)), agora=AGORA)
    assert final["veredito"] == "PARE" and final["decisao_final"], final

    # 3b) "não há decisão final" é a decisão que ainda não saiu: não conta como final
    pend = f(_caso(_m(9, "enviada", "abertura", PEDIDO),
                   _m(8, "recebida", "resposta", "O recurso está em análise. No momento não há decisão final."),
                   _m(7, "enviada", "replica", "Segue o orçamento do conserto em anexo, para a análise.")), agora=AGORA)
    assert not pend["decisao_final"] and pend["veredito"] != "PARE", pend
    ainda = f(_caso(_m(9, "enviada", "abertura", PEDIDO),
                    _m(8, "recebida", "resposta", "O recurso para essa decisão ainda não está disponível. Por isso, "
                       "ainda não consigo abrir um recurso por aqui. O próximo passo é aguardar o desfecho."),
                    _m(7, "enviada", "replica", "Segue o vídeo da embalagem em anexo, para quando o recurso abrir.")), agora=AGORA)
    assert not ainda["decisao_final"] and ainda["veredito"] != "PARE", ainda

    # 4) prazo prometido ainda correndo
    prazo = f(_caso(_m(2, "enviada", "abertura", PEDIDO),
                    _m(1, "recebida", "resposta", "Sua disputa foi aprovada. O valor será creditado em até 7 dias úteis.")), agora=AGORA)
    assert prazo["veredito"] == "ESPERE" and prazo["prazo_correndo"], prazo

    # 5) canal bloqueado por excesso de casos (ML, dezembro/2026)
    bloq = f(_caso(_m(1, "enviada", "abertura", PEDIDO),
                   _m(1, "recebida", "resposta", "E-mail não disponível. Percebemos que você abriu vários casos nos últimos dias.")), agora=AGORA)
    assert bloq["veredito"] == "PARE" and bloq["canal_bloqueado"], bloq

    # 6) rascunho igual ao que já foi
    rasc = f(_caso(_m(3, "enviada", "abertura", PEDIDO),
                   _m(2, "recebida", "resposta", "Precisamos de mais informações sobre o estado do produto.")),
             rascunho=PEDIDO + " Aguardo retorno.", agora=AGORA)
    assert rasc["veredito"] == "MUDE" and rasc["rascunho_igual"], rasc

    # 7) mensagem que falhou não conta como tentativa
    falhou = f(_caso(_m(3, "enviada", "abertura", PEDIDO, "falhou"), _m(2, "enviada", "abertura", PEDIDO, "falhou"),
                     _m(1, "enviada", "abertura", PEDIDO)), agora=AGORA)
    assert falhou["mesmo_pedido_vezes"] == 1 and falhou["nossas_que_falharam"] == 2, falhou

    c = entrar.classificar
    assert c("https://seller.shopee.com.br/portal/sale/returnrefundcancel") == "entrou"
    assert c("https://accounts.shopee.com.br/seller/login?next=x") == "login_caiu"
    assert c("https://www.mercadolivre.com/jms/mlb/lgz/login?go=x") == "login_caiu"
    assert c("https://sellercentral.amazon.com.br/ap/signin?x=1") == "login_caiu"
    assert c("https://seller-br.tiktok.com/\n⚠ CAPTCHA NA TELA (desafio) — pare aqui") == "captcha"
    assert c("PERFIL EM USO: o perfil abc está aberto por outro robô") == "perfil_em_uso"
    assert c("fetch failed") == "erro"
    assert c("FORA DA FASE (ler): fase `ler`: o gerente ainda não abre loja") == "fora_da_fase"
    # Shopee Oliveira, 15/12/2026: página inicial do AdsPower não é "entrou", com ou sem plataforma
    assert c("https://start.adspower.net/", "shopee") == "outra_pagina"
    assert c("https://start.adspower.net/") == "outra_pagina"
    assert c("https://seller.shopee.com.br/portal/sale/returnrefundcancel", "shopee") == "entrou"
    assert c("https://www.google.com/", "shopee") == "outra_pagina"
    assert c("https://shopee.com.br.entrar.io/portal", "shopee") == "outra_pagina"
    assert c("https://accounts.shopee.com.br/seller/login?next=x", "shopee") == "login_caiu"
    assert c("about:blank", "shopee") == "erro"
    # `--url` de outro site (frete, e-mail): vale o site pedido; o AdsPower continua não valendo
    assert c("https://app.melhorenvio.com.br/envios", "ml", "https://app.melhorenvio.com.br/x") == "entrou"
    assert c("https://start.adspower.net/", "ml", "https://start.adspower.net/") == "outra_pagina"
    assert c("https://sellercentral.amazon.com.br/safet-claims", "amazon") == "entrou"
    assert c("https://seller-br.tiktok.com/\n⚠ CAPTCHA NA TELA (desafio) — pare aqui", "tiktok") == "captcha"
    # a primeira ida perdida para a página do AdsPower: vai mais uma vez, e só uma
    respostas = ["https://start.adspower.net/", "https://seller.shopee.com.br/portal/sale/returnrefundcancel"]
    feitas: list[str] = []

    def ir_falso() -> str:
        feitas.append(respostas[min(len(feitas), len(respostas) - 1)])
        return feitas[-1]

    assert entrar.ir_ate_a_loja(ir_falso, "shopee", "", espera=0)[0] == "entrou" and len(feitas) == 2
    respostas[:] = ["https://start.adspower.net/"]
    feitas.clear()
    assert entrar.ir_ate_a_loja(ir_falso, "shopee", "", espera=0)[0] == "outra_pagina" and len(feitas) == 2
    respostas[:] = ["https://accounts.shopee.com.br/seller/login"]
    feitas.clear()
    assert entrar.ir_ate_a_loja(ir_falso, "shopee", "", espera=0)[0] == "login_caiu" and len(feitas) == 1

    # porteiro da tela: na fase `olhar` lê e navega, não mexe; `ler` não abre loja; `agir` tudo
    p = tela_fase.permitido
    assert p("olhar", "abc", "ir", ["https://seller.shopee.com.br/portal/sale/order"])[0]
    assert p("olhar", "abc", "texto", ["3000"])[0] and p("olhar", "abc", "foto", ["tmp/p.png"])[0]
    assert p("olhar", "abc", "clicar", ["Em andamento"])[0] and p("olhar", "abc", "clicar", ["Ver detalhes"])[0]
    for alvo in ("Enviar", "Recorrer", "Contestar", "E-mail", "Fale conosco", "Confirmar", "Abrir disputa", "Aceitar proposta"):
        assert not p("olhar", "abc", "clicar", [alvo])[0], alvo
    for cmd in ("escrever", "anexar", "tecla", "ponto", "js", "ws"):
        assert not p("olhar", "abc", cmd, ["#1", "texto"])[0], cmd
    assert not p("olhar", "abc", "ir", ["javascript:alert(1)"])[0]
    assert p("olhar", "-", "entrada", [])[0] and not p("olhar", "-", "mega", ["https://mega.nz/x"])[0]
    assert not p("ler", "abc", "texto", [])[0] and not p("ler", "abc", "ir", ["https://x"])[0]
    assert p("agir", "abc", "escrever", ["#1", "texto"])[0] and p("agir", "abc", "clicar", ["Enviar"])[0]
    # proposta: só os campos da rota, sem vazios; sem `faria` ou com campo estranho não grava;
    # ficha MUDE ou PARE tem de dizer o que muda ("nada a mudar" só cabe em ESPERE e LIVRE)
    base = {"pedido_bling": 303842, "faria": " Esperar até 22/12. ", "texto": ""}
    limpa = propor.limpar({**base, "ficha": "PARE", "diferente": "Pede um dado, não um prazo."})
    assert limpa == {"pedido_bling": "303842", "ficha": "PARE", "faria": "Esperar até 22/12.",
                     "diferente": "Pede um dado, não um prazo."}, limpa
    assert propor.limpar({**base, "ficha": "espere", "diferente": "Nada a mudar."})["ficha"] == "espere"
    assert "diferente" not in propor.limpar({**base, "ficha": "LIVRE"})
    for ruim in ({"pedido_bling": "1"}, {"faria": "Esperar."},
                 {"pedido_bling": "1", "faria": "Esperar.", "enviar": True},
                 {**base, "ficha": "MUDE"}, {**base, "ficha": "mude", "diferente": "Nada a mudar."},
                 {**base, "ficha": "PARE", "diferente": "Sem mudança agora."}):
        try:
            propor.limpar(ruim)
        except ValueError:
            continue
        raise AssertionError(ruim)
    # parecidos: o caso ou a plataforma; sem os dois, ou com limite fora de 1 a 12, não pede
    vazio = {"pedido": None, "id": None, "chamado": None, "plataforma": None, "origem": None,
             "termo": None, "limite": 5}
    pp = ler_casos.corpo_parecidos
    assert pp(Namespace(**{**vazio, "pedido": "303842", "termo": "extravio"})) == {
        "pedido_bling": "303842", "termo": "extravio", "limite": 5}
    assert pp(Namespace(**{**vazio, "plataforma": "shopee", "origem": "devolucao", "limite": 3})) == {
        "plataforma": "shopee", "origem": "devolucao", "limite": 3}
    for ruim in (vazio, {**vazio, "origem": "devolucao"}, {**vazio, "pedido": "1", "limite": 50}):
        try:
            pp(Namespace(**ruim))
            raise AssertionError(f"devia recusar: {ruim}")
        except SystemExit:
            pass
    _login()
    _abertura()
    _trabalho()
    _ativacao()
    _antiga()
    print("ok: 9 casos da ficha anti-loop, 23 da entrada nas contas, 9 do porteiro da tela, "
          "9 da proposta, 5 dos parecidos, 24 do login, 21 da abertura, 15 da decisão, 10 da ativação "
          "e 8 do que é da IA antiga")


def _antiga() -> None:
    """O que é da IA antiga não é exemplo (Marco, 15/12/2026): a análise dela é registro, o ✓/✗ que
    ela recebeu não entra no manual do gerente, e o lembrete automático não é pedido."""
    eu = "Gerente de Chamados"
    dela = "Análise da IA de Chamado [espera]: sem novidade → aguardar a plataforma"
    minha = "Análise da Gerente de Chamados [prazo]: a Shopee prometeu até 29/12 → aguardar a plataforma"
    # 1: quem assina
    q = ler_casos.quem_assinou
    assert (q(dela), q(minha), q("Análise do robô [x]: y")) == ("ia de chamado", "gerente de chamados", "robô")
    assert q("Conferido na tela, pelo lembrete") == "" and q(None) == ""
    # 2: na conversa, só a análise que não é do gerente sai marcada; o resto fica como veio
    caso = _caso(_m(5, "enviada", "abertura", PEDIDO), _m(4, "enviada", "analise", dela),
                 _m(2, "recebida", "resposta", NEGA), _m(1, "enviada", "analise", minha))
    marcado = ler_casos.marcar_antigas(caso, eu)["mensagens"]
    assert [m.get("vale_como") for m in marcado] == [None, ler_casos.ANTIGA, None, None]
    assert all("vale_como" not in m for m in caso["mensagens"])
    # 3: sem saber o próprio nome, nenhuma análise passa por decisão do gerente
    assert sum("vale_como" in m for m in ler_casos.marcar_antigas(caso, "")["mensagens"]) == 2
    # 4: o manual. As regras inteiras; do ✓/✗, só o das decisões do gerente
    av = lambda certo, decisao, correcao=None: {"certo": certo, "decisao": decisao, "correcao": correcao}  # noqa: E731
    cerebro = {"nome": eu, "ligada": True, "regras": [{"quando": "a", "faca": "b"}, {"quando": "c", "faca": "d"}],
               "aprendizado": [av(False, dela, "tente pelo plugin"), av(False, minha, "o prazo era 22/12"),
                               av(True, dela), av(True, dela), av(True, dela), av(True, minha)]}
    m = ler_casos.manual_do_gerente(cerebro)
    assert m["correcoes"] == [av(False, minha, "o prazo era 22/12")] and len(m["regras"]) == 2 and m["ligada"]
    assert m["placar"] == {"acertou": 1, "errou": 1} and m["da_ia_antiga_fora"] == {"acertou": 3, "errou": 1}
    assert "aprendizado" not in m and "correcoes_da_ia_antiga" not in m and "plugin" not in json.dumps(m)
    # 5: --antigo mostra as correções dela como registro; o ✓ dela nunca aparece
    antigo = ler_casos.manual_do_gerente(cerebro, com_antigo=True)["correcoes_da_ia_antiga"]
    assert len(antigo) == 1 and antigo[0]["vale_como"] == ler_casos.ANTIGA and antigo[0]["certo"] is False
    # 6: o caso como o gerente lê traz a marca
    lido = trabalho._para_ler(caso, eu)
    assert [m.get("vale_como") for m in lido["mensagens"]] == [None, ler_casos.ANTIGA, None, None]
    # 7: lembrete automático não é pedido de pessoa nem ordem
    pedido = {"quando": "2026-12-15T10:00", "texto": "Faz 2 dias sem novidade: confira na tela."}
    peso = trabalho.peso_da_instrucao
    assert peso({**pedido, "autor": "sistema"}) == trabalho.LEMBRETE and "sem abrir a tela" in trabalho.LEMBRETE
    assert peso({**pedido, "autor": "israel"}) == trabalho.RECADO and peso({**pedido, "autor": "heisenberg"}) == "ordem"
    assert trabalho._para_ler({**caso, "instrucao": {**pedido, "autor": "sistema"}}, eu)["instrucao"]["vale_como"] == trabalho.LEMBRETE
    # 8: as voltas da IA antiga não contam como rodada do gerente: 16 análises dela não dão MUDE
    girou = _caso(_m(20, "enviada", "abertura", PEDIDO), *[_m(19 - i, "enviada", "analise", dela) for i in range(16)])
    assert ficha_caso.ficha(girou, agora=AGORA)["veredito"] == "MUDE"
    f = ficha_caso.ficha(ler_casos.marcar_antigas(girou, eu), agora=AGORA)
    assert (f["veredito"], f["analises"], f["analises_da_ia_antiga"]) == ("LIVRE", 0, 16), f
    assert trabalho._para_ler(girou, eu)["ficha"]["veredito"] == "LIVRE" and "fora da conta" in ficha_caso._texto(f)


def _trabalho() -> None:
    """trabalho.py: ler vale sempre; decidir e mandar prova só em `agir`; a ficha segura o loop."""
    t = trabalho
    # 1-2: a fase
    for fase in ("ler", "olhar", "agir"):
        for cmd in ("pendentes", "caso", "exemplos", "pagamento", "prova-shopee"):
            assert t.fora_da_fase(fase, cmd) is None, (fase, cmd)
    for fase in ("ler", "olhar"):
        assert "FORA DA FASE" in t.fora_da_fase(fase, "decidir")
        assert "FORA DA FASE" in t.fora_da_fase(fase, "prova-shopee", True)
    assert t.fora_da_fase("agir", "decidir") is None and t.fora_da_fase("agir", "prova-shopee", True) is None
    assert evidencia.permitido("olhar", "conferir")[0] and evidencia.permitido("agir", "fotos")[0]
    assert not evidencia.permitido("ler", "conferir")[0] and not evidencia.permitido("olhar", "enviar")[0]
    assert evidencia.permitido("agir", "enviar")[0] and not evidencia.permitido("agir", "apagar")[0]
    # 3: a digital do caso muda com fala nova, pedido de pessoa ou bloqueio
    base = {"chamado_id": "c1", "mensagens": [{"id": "m1"}]}
    d0 = t.digital(base)
    assert d0 == t.digital(dict(base)) and len(d0) == 16
    assert len({d0, t.digital({**base, "mensagens": [{"id": "m1"}, {"id": "m2"}]}),
                t.digital({**base, "instrucao": {"quando": "2026-12-15T10:00"}}),
                t.digital({**base, "bloqueio": {"desde": "2026-12-15T09:00"}}), t.digital({"chamado_id": "c1"})}) == 5
    # 4-5: decisões que o DaVinci aceita
    ok = {"chamado_id": "c1", "classe": "shopee_pede_prova", "resumo": "Esperar até 18/12: a Shopee analisa a prova."}
    fala = {"quem": "plataforma", "texto": "Em análise.", "quando": "2026-12-15T10:05"}
    for d in ({**ok, "acao": "esperar"},
              {**ok, "acao": "responder", "texto_replica": "Segue o comprovante pedido.", "reanexar_abertura": True},
              {**ok, "acao": "resolver", "valor_recuperado": 197.0, "protocolo": "PO-211-D01", "conversa": [fala]},
              {**ok, "acao": "humano", "parado": "captcha"}):
        assert t.validar(d) is None, (d, t.validar(d))
    # 6-9: decisões recusadas antes de sair
    for ruim, pedaco in (
        ({**ok, "acao": "aguardar"}, "acao tem de ser"),
        ({**ok, "acao": "responder"}, "exige texto_replica"),
        ({**ok, "acao": "esperar", "texto_replica": "x"}, "só com acao=responder"),
        ({**ok, "acao": "esperar", "resumo": "Aguardar a plataforma."}, "esperar sem data"),
        ({**ok, "acao": "resolver", "parado": "login"}, "só com acao=humano"),
        ({**ok, "acao": "humano", "enviar": True}, "campos desconhecidos"),
        ({**ok, "acao": "humano", "resumo": "x" * 601}, "resumo"),
        ({**ok, "acao": "humano", "classe": ""}, "classe"),
        ({**ok, "acao": "humano", "protocolo": "com espaço"}, "protocolo"),
        ({**ok, "acao": "humano", "conversa": [{**fala, "quem": "loja"}]}, "quem"),
        ({"acao": "humano", "classe": "x", "resumo": "y"}, "falta chamado_id"),
    ):
        erro = t.validar(ruim)
        assert erro and pedaco in erro, (ruim, erro)
    # 10-12: a ficha. PARE só abre com ORDEM (Marco ou Eduardo); texto repetido não sai
    final = _caso(_m(9, "enviada", "abertura", PEDIDO), _m(8, "recebida", "resposta", NEGA),
                  _m(7, "enviada", "replica", "Peço que um supervisor reavalie com o orçamento em anexo."),
                  _m(6, "recebida", "resposta", NEGA))
    novo = {**ok, "acao": "responder", "texto_replica": "Encaminho o laudo técnico emitido ontem pela assistência."}
    assert "PARE" in t.freio_da_ficha(final, novo, AGORA)
    pedido = {"quando": "2026-12-15T10:00", "texto": "manda o laudo"}
    for autor in (" Thorfinn ", "heisenberg"):
        assert t.freio_da_ficha({**final, "instrucao": {**pedido, "autor": autor}}, novo, AGORA) is None
    # 13-15: "Só Marco e Eduardo" (Marco, 15/12/2026): recado da equipe não abre o PARE nem vira ordem
    for autor in ("cairo sa", "israel", "Devoluções (thatcher)", "harry potter", "sistema", "", None):
        erro = t.freio_da_ficha({**final, "instrucao": {**pedido, "autor": autor}}, novo, AGORA)
        assert erro and "PARE" in erro and "não é ordem" in erro, (autor, erro)
    assert t.e_ordem({**pedido, "autor": "thorfinn"}) and not t.e_ordem({**pedido, "autor": "thorfinn 2"})
    assert not t.e_ordem(None) and not t.e_ordem({}) and not t.e_ordem(pedido)
    lido = t._para_ler({**final, "instrucao": {**pedido, "autor": "cairo sa"}})["instrucao"]
    assert lido["vale_como"].startswith("recado da equipe") and lido["texto"] == "manda o laudo"
    assert t._para_ler({**final, "instrucao": {**pedido, "autor": "thorfinn"}})["instrucao"]["vale_como"] == "ordem"
    assert "instrucao" not in t._para_ler(final) or t._para_ler(final)["instrucao"] is None
    assert t.freio_da_ficha(final, {**ok, "acao": "esperar"}, AGORA) is None
    livre = _caso(_m(3, "enviada", "abertura", PEDIDO), _m(2, "recebida", "resposta", "Recebemos, está em análise."))
    assert "barrou o texto" in t.freio_da_ficha(livre, {**novo, "texto_replica": PEDIDO}, AGORA)
    assert t.freio_da_ficha(livre, novo, AGORA) is None


def _ativacao() -> None:
    """O que deixa a troca de guarda em "só ativar": ensaio da decisão, o começo da rodada numa
    linha e a conferência que separa ferramenta (tem de estar ok) de chave (ordem do Marco)."""
    t = trabalho
    # 1-3: o ensaio vale em qualquer fase; decidir de verdade e guardar print só em `agir`
    for fase in ("ler", "olhar", "agir"):
        assert t.fora_da_fase(fase, "decidir", ensaio=True) is None, fase
        assert t.fora_da_fase(fase, "precheck") is None, fase
    for fase in ("ler", "olhar"):
        assert "FORA DA FASE" in t.fora_da_fase(fase, "decidir")
        assert "FORA DA FASE" in t.fora_da_fase(fase, "guardar-print")
    assert t.fora_da_fase("agir", "guardar-print") is None
    # 4-6: o começo da rodada. Hoje (olhar, desligado): nada a fazer e quatro coisas faltando
    filas = [{"fila": "ml"}, {"fila": "loja", "espera": None}, {"fila": "loja", "espera": "Shopee fora do horário"}]
    hoje = t.retrato("olhar", {"ligada": False, "exclusivo": False, "abre_ml": False}, 0, [])
    assert hoje["trabalho"] is False and len(hoje["falta_para_agir"]) == 4
    ativo = t.retrato("agir", {"ligada": True, "exclusivo": True, "abre_ml": True}, 3, filas)
    assert ativo == {"fase": "agir", "ligado": True, "guarda": True, "abre_ml": True, "casos": 3,
                     "aberturas_ml": 1, "aberturas_loja": 1, "trabalho": True, "falta_para_agir": []}
    meio = t.retrato("agir", {"ligada": True, "exclusivo": False, "abre_ml": True}, 0, [])
    assert meio["falta_para_agir"] == ["a guarda dos chamados é de outro cérebro"] and not meio["trabalho"]
    # 7-10: a conferência. Ferramenta faltando = não pronto; só chave faltando = pronto para ativar
    f = pronto.item
    ok = [f("ferramenta", "Node 18 ou mais novo", True, "v22.1.0"), f("ferramenta", "AdsPower responde", True)]
    chaves = [f("chave", "FASE.txt = agir", False, "está `olhar`"), f("chave", "gerente ligado no DaVinci", False, "desligado")]
    v = pronto.veredito(ok + chaves)
    assert v["pronto"] and not v["ativo"] and v["falta_ferramenta"] == [] and len(v["falta_chave"]) == 2
    assert v["frase"].startswith("Pronto para ativar")
    v = pronto.veredito(ok + chaves + [f("ferramenta", "puppeteer-core", False, "não está aqui")])
    assert not v["pronto"] and not v["ativo"] and v["falta_ferramenta"] == ["puppeteer-core: não está aqui"]
    v = pronto.veredito(ok + chaves + [f("aviso", "MEGAcmd", False, "não instalado")])  # aviso não impede
    assert v["pronto"] and v["avisos"] == ["MEGAcmd: não instalado"] and v["falta_ferramenta"] == []
    v = pronto.veredito(ok + [f("chave", "FASE.txt = agir", True)])
    assert v["pronto"] and v["ativo"] and v["frase"].startswith("Ativo")
    with tempfile.TemporaryDirectory() as d:  # pasta vazia: faltam os manuais, as ferramentas e a entrada
        faltas = {i["item"]: i for i in pronto._locais(Path(d), Path(d))}
        assert not faltas["manuais na pasta"]["ok"] and "TELAS-DAS-LOJAS.md" in faltas["manuais na pasta"]["detalhe"]
        assert not faltas["pasta de entrada das provas"]["ok"] and faltas["FASE.txt = agir"]["detalhe"] == "está `ler`"
        (Path(d) / pronto.ENTRADA).mkdir()
        (Path(d) / "FASE.txt").write_text("# só o Marco muda\nagir\n")
        feitas = {i["item"]: i for i in pronto._locais(Path(d), Path(d))}
        assert feitas["pasta de entrada das provas"]["ok"] and feitas["FASE.txt = agir"]["ok"]
    assert pronto.ENTRADA == tela_fase.ENTRADA


def _abertura() -> None:
    """abrir.py: o que mexe só na fase `agir`; o resultado é conferido antes de ir ao DaVinci."""
    # 1-2: fila e provas valem em qualquer fase; pegar, resultado e print só em `agir`
    for fase in ("ler", "olhar", "agir"):
        assert abrir.fora_da_fase(fase, "fila") is None and abrir.fora_da_fase(fase, "provas") is None
    for cmd in ("pegar", "resultado", "print", "novo"):
        assert "FORA DA FASE" in abrir.fora_da_fase("olhar", cmd), cmd
        assert "FORA DA FASE" in abrir.fora_da_fase("ler", cmd), cmd
        assert abrir.fora_da_fase("agir", cmd) is None, cmd
    # 3: as duas filas viram uma lista só, com a fila de origem e a conta de provas
    juntas = abrir.juntar(
        [{"mensagem_id": "m1", "chamado_id": "c1", "plataforma": "ml", "texto": "Frete.", "anexos": []}],
        [{"mensagem_id": "m2", "chamado_id": "c2", "plataforma": "shopee", "texto": "Só reembolso.",
          "anexos": ["a", "b"], "tipo": "abrir"}], datetime(2026, 12, 15, 13, 0, tzinfo=timezone.utc))
    assert [(t["fila"], t["mensagem_id"], t["provas"]) for t in juntas] == [("ml", "m1", 0), ("loja", "m2", 2)]
    assert "tipo" not in juntas[1] and juntas[0]["pedido_bling"] is None and juntas[1]["espera"] is None
    # 4: a Shopee só de segunda a sexta, das 8h às 21h30 de Brasília (terça 10h sim; 21h30, sábado e 7h59 não)
    sh = [{"mensagem_id": "m2", "plataforma": " Shopee "}, {"mensagem_id": "m3", "plataforma": "tiktok"}]
    for dia, hora, minuto, atende in ((15, 13, 0, True), (16, 0, 30, False), (19, 15, 0, False), (15, 10, 59, False)):
        quando = datetime(2026, 12, dia, hora, minuto, tzinfo=timezone.utc)
        assert abrir.shopee_atendendo(quando) is atende, quando
        espera = [t["espera"] for t in abrir.juntar([], sh, quando)]
        assert espera == [None if atende else abrir.ESPERA_SHOPEE, None], (quando, espera)
    # 5-10: resultado que o DaVinci aceitaria
    v = abrir.validar_resultado
    fala = {"quem": "plataforma", "texto": "Vou encaminhar.", "quando": "2026-12-15T10:05", "autor": "Ana"}
    assert v("ml", {"mensagem_id": "m1", "ok": True, "consulta": "503014489", "conversa": [fala]}) is None
    assert v("loja", {"mensagem_id": "m2", "ok": True, "protocolo": "202612151212203377",
                      "resumo": "Tíquete aberto com as 2 fotos.", "portal": False}) is None
    assert v("loja", {"mensagem_id": "m2", "ok": False, "erro": "humano: a tela pede um documento"}) is None
    assert v("ml", {"mensagem_id": "m1", "ok": False, "erro": "quebra-cabeça", "parado": "captcha"}) is None
    assert v("loja", {"mensagem_id": "m2", "ok": False, "erro": "sessão caiu", "parado": "login"}) is None
    assert abrir.validar_conversa(None) is None
    # 11-15: resultado recusado AQUI, antes de o DaVinci dar 422 com a abertura já feita na tela
    for fila, ruim, pedaco in (
        ("ml", {"mensagem_id": "m1", "ok": True, "consulta": "CAS-1"}, "nº da consulta"),
        ("ml", {"mensagem_id": "m1", "ok": True, "consulta": "503014489", "protocolo": "x"}, "não conhece"),
        ("loja", {"mensagem_id": "m2", "ok": True, "protocolo": "2026 1215"}, "protocolo e resumo"),
        ("loja", {"mensagem_id": "m2", "ok": True, "protocolo": "2026 1215", "resumo": "Aberto."}, "sem espaço"),
        ("loja", {"mensagem_id": "m2", "ok": True, "protocolo": "20261215", "resumo": "x" * 601}, "600"),
        ("loja", {"mensagem_id": "m2", "ok": True, "protocolo": "20261215", "resumo": "Ok.",
                  "parado": "login"}, "não leva"),
        ("loja", {"mensagem_id": "m2", "ok": False}, "precisa de erro"),
        ("loja", {"mensagem_id": "m2", "ok": False, "erro": "x", "parado": "senha"}, "parado"),
        ("ml", {"mensagem_id": "m1", "ok": "sim"}, "mensagem_id e de ok"),
        ("ml", {"ok": True, "consulta": "503014489"}, "mensagem_id e de ok"),
        ("ml", {"mensagem_id": "m1", "ok": True, "consulta": "503014489",
                "conversa": [{**fala, "quem": "ml"}]}, "quem"),
        ("ml", {"mensagem_id": "m1", "ok": True, "consulta": "503014489",
                "conversa": [{**fala, "quando": "15/12 10:05"}]}, "quando"),
        ("ml", {"mensagem_id": "m1", "ok": True, "consulta": "503014489",
                "conversa": [{**fala, "comprador": "x"}]}, "só quem"),
    ):
        erro = v(fila, ruim)
        assert erro and pedaco in erro, (ruim, erro)
    # 16-19: procurar e criar (Marco, 15/12/2026). `achados` lê em qualquer fase; `novo` cria só em
    # `agir`, o ensaio para antes do DaVinci, e o pedido de criação é conferido antes de sair
    for fase in ("ler", "olhar", "agir"):
        assert abrir.fora_da_fase(fase, "achados") is None
        assert abrir.fora_da_fase(fase, "novo", ensaio=True) is None
    bom = {"pedido": "500200", "origem": "logistica", "motivo": "extravio sem chamado no Reembolso",
           "texto": "Solicito o reembolso do produto extraviado, entregue à transportadora em 02/12."}
    assert abrir.validar_novo(bom) is None
    assert abrir.validar_novo({**bom, "a_pedido_de": "Eduardo", "refund_id": "0" * 8 + "-0000-0000-0000-" + "0" * 12}) is None
    for ruim, pedaco in (
        ({**bom, "pedido": " "}, "falta o pedido"),
        ({**bom, "origem": "melhor_envio"}, "origem"),
        ({**bom, "motivo": "abre"}, "motivo"),
        ({**bom, "texto": "abre chamado"}, "texto"),
        ({**bom, "a_pedido_de": "Cairo"}, "recado, não ordem"),
        ({**bom, "refund_id": "123"}, "refund_id"),
        ({**bom, "enviar": True}, "campos desconhecidos"),
        ("500200", "objeto JSON"),
    ):
        erro = abrir.validar_novo(ruim)
        assert erro and pedaco in erro, (ruim, erro)
    achados = {"reembolso_total": 43, "reembolso_prejuizo": 772.32, "reembolso": [{"refund_id": "r1"}],
               "aberturas_paradas": [{"chamado_id": "c1"}, {"chamado_id": "c2"}], "ouvidoria": [],
               "avaliacoes": [{"avaliacao_id": "a1"}, {"avaliacao_id": "a2"}],
               "cobrancas": [{"chamado_id": "c2"}], "cobrancas_total": 9, "cobrancas_valor": 2070.0}
    assert abrir.resumo_achados(achados) == {
        "reembolso_sem_chamado": 43, "prejuizo_sem_chamado": 772.32, "aberturas_paradas": 2, "ouvidoria_abertas": 0,
        "avaliacoes_baixas": 2, "cobrancas_sem_envio": 9, "valor_a_cobrar": 2070.0}
    # 20-21: o que já tem conclusão anotada sai da lista (não se pensa o mesmo achado toda rodada);
    # `visto` e `achados` valem em qualquer fase, porque só mexem na pasta do gerente
    limpo, fora = abrir.tirar_vistos(achados, {"a1": {"nota": "culpa nossa, sem o que contestar"}, "c2": {}})
    assert fora == 2 and limpo["avaliacoes"] == [{"avaliacao_id": "a2"}]
    assert limpo["aberturas_paradas"] == [{"chamado_id": "c1"}] and limpo["reembolso"] == [{"refund_id": "r1"}]
    # a cobrança da devolução por peça não sai com `visto`: só quando é gravada ou decidida
    assert limpo["cobrancas"] == [{"chamado_id": "c2"}]
    assert achados["avaliacoes"] == [{"avaliacao_id": "a1"}, {"avaliacao_id": "a2"}]  # o original não muda
    for fase in ("ler", "olhar", "agir"):
        assert abrir.fora_da_fase(fase, "visto") is None


def _login() -> None:
    """Login com os dados da loja: onde pode digitar, quando para antes de pedir a senha, e a
    senha que não sai. Sem rede, sem navegador: o `login.mjs` e o DaVinci são trocados."""
    ll = login_loja
    senha, usuario = "S3nh@-de-teste", "5511900000000"
    form = {"ok": True, "host": "br.seller.temu.com", "tem_senha": True, "tem_usuario": True}
    # 1-2: só host da plataforma (nome parecido não serve) e só plataforma liberada
    assert all(ll.host_permitido("temu", h) for h in ("br.seller.temu.com", "seller.temu.com", "temu.com"))
    assert all(ll.host_permitido(pl, h) for pl, h in (
        ("shopee", "accounts.shopee.com.br"), ("shopee", "seller.shopee.com.br"), ("tiktok", "seller-br.tiktok.com"),
        ("ml", "www.mercadolivre.com.br"), ("ml", "www.mercadolibre.com"), ("ml", "www.mercadolivre.com")))
    assert not any(ll.host_permitido(pl, h) for pl, h in (
        ("temu", "temu.com.entrar.io"), ("temu", "naotemu.com"), ("temu", ""),
        ("shopee", "shopee.com.br.entrar.io"), ("shopee", "shopee.com"), ("tiktok", "tiktok.com.entrar.io"),
        ("ml", "mercadolivre.com.br.entrar.io"), ("ml", "mercadopago.com.br"), ("shopee", "www.mercadolivre.com.br"),
        ("amazon", "sellercentral.amazon.com.br")))
    # 3-8: o que para ANTES de pedir a senha (nada disso gasta a tentativa do dia)
    pp = ll.pode_pedir_senha
    assert pp("olhar", "temu", form) == (True, "") and pp("agir", "temu", form) == (True, "")
    assert pp("ler", "temu", form) == (False, "fora_da_fase")
    assert pp("olhar", "amazon", form) == (False, "plataforma_fechada")
    assert pp("olhar", "shopee", {**form, "host": "accounts.shopee.com.br"}) == (True, "")
    assert pp("olhar", "shopee", form) == (False, "host_fora")  # página da Temu num perfil da Shopee
    assert pp("olhar", "temu", {**form, "captcha": "desafio"}) == (False, "captcha")
    assert pp("olhar", "temu", {**form, "host": "accounts.outro.com"}) == (False, "host_fora")
    semcx = {"ok": True, "host": "br.seller.temu.com"}
    assert pp("olhar", "temu", semcx) == (False, "sem_campo")
    assert pp("olhar", "temu", {**semcx, "pede_codigo": True}) == (False, "pede_codigo")
    # Mercado Livre com a conta lembrada: abre na escolha do método, que tem a opção "Senha"
    metodo = {"ok": True, "host": "www.mercadolivre.com.br", "tem_senha": False, "tem_usuario": False, "pede_codigo": True}
    assert pp("olhar", "ml", metodo) == (False, "pede_codigo")
    assert pp("olhar", "ml", {**metodo, "escolhe_senha": True}) == (True, "")
    assert pp("olhar", "ml", {**metodo, "escolhe_senha": True, "captcha": "desafio"}) == (False, "captcha")
    assert pp("olhar", "temu", {"ok": False, "detalhe": "PERFIL EM USO"}) == (False, "erro")
    # 9: a última barreira troca usuário e senha em qualquer texto que fosse sair
    sujo = ll.sem_segredo({"detalhe": f"falhou com {senha} de {usuario}", "n": 1}, senha, usuario)
    assert senha not in json.dumps(sujo) and usuario not in json.dumps(sujo) and sujo["n"] == 1

    chamadas: list[tuple] = []
    hosts = [["temu.com"]]
    resposta_login = [(200, {"uso_id": "u-1", "usuario": usuario, "senha": senha, "conta": "barbosa"})]

    def falso_node(perfil: str, modo: str, entrada: str | None = None) -> dict:
        chamadas.append(("node", modo))
        if modo == "olhar":
            return dict(form)
        dados = json.loads(entrada or "{}")
        assert dados == {"usuario": usuario, "senha": senha, "hosts": hosts[0]}, "entrada do login.mjs"
        return {"resultado": "pede_codigo", "host": "br.seller.temu.com", "detalhe": f"eco {senha}"}

    def falso_davinci(cfg: dict, rota: str, corpo: dict) -> tuple[int, dict]:
        chamadas.append(("davinci", rota, dict(corpo)))
        if rota == "login-loja":
            return resposta_login[0][0], dict(resposta_login[0][1])
        return 200, {"ok": True}

    guardado = (ll._node, ll._davinci, ll._cfg, ll.tela_fase.fase)
    ll._node, ll._davinci, ll._cfg, ll.tela_fase.fase = falso_node, falso_davinci, lambda: {}, lambda: "olhar"
    try:
        # 10: plataforma fechada não olha a tela nem fala com o DaVinci
        r = ll.logar("perfil-x", "95", "amazon")
        assert r["resultado"] == "plataforma_fechada" and r["tentativa_gasta"] is False and not chamadas, r
        # 11: caminho inteiro. A senha vai só para o login.mjs; o resultado volta ao DaVinci
        r = ll.logar("perfil-x", "115", "Temu")
        assert r["resultado"] == "pede_codigo" and r["tentativa_gasta"] is True and r["conta"] == "barbosa", r
        assert "falta" in r and senha not in json.dumps(r) and usuario not in json.dumps(r), r
        assert chamadas == [("node", "olhar"), ("davinci", "login-loja", {"plataforma": "temu", "perfil": "115"}),
                            ("node", "preencher"),
                            ("davinci", "login-loja/resultado", {"uso_id": "u-1", "resultado": "pede_codigo"})], chamadas
        # 12: o DaVinci recusou a 2ª do dia: não preenche nada
        chamadas.clear()
        resposta_login[0] = (429, {"detail": {"code": "login_ja_tentado_hoje"}})
        r = ll.logar("perfil-x", "115", "temu")
        assert r["resultado"] == "ja_tentou_hoje" and ("node", "preencher") not in chamadas, (r, chamadas)
    finally:
        ll._node, ll._davinci, ll._cfg, ll.tela_fase.fase = guardado
    # 15: todo resultado em que a pessoa tem o que fazer diz o que falta
    assert "usuario_nao_cabe" in ll.RESULTADOS and "usuario_nao_cabe" in ll.O_QUE_FALTA
    # 16-17: a tela de login de QUALQUER plataforma fica guardada, sem nada além do que a página mostra
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        visto = {"ok": True, "host": "seller-br.tiktok.com", "tem_senha": True, "tem_usuario": True,
                 "usuario_pede": "telefone", "caixas": ["tel: mobile", "password: password (escolhida)"], "lixo": "x"}
        linha = ll.registrar_tela(Path(d) / "estado", "tiktok", "137", visto, "2026-12-15T10:00:00-03:00")
        assert linha["plataforma"] == "tiktok" and linha["perfil"] == "137" and "lixo" not in linha, linha
        ll.registrar_tela(Path(d) / "estado", "shopee", "70", {"ok": False, "detalhe": "PERFIL EM USO"}, "2026-12-15T10:01:00-03:00")
        gravado = (Path(d) / "estado" / "telas-de-login.jsonl").read_text(encoding="utf-8").splitlines()
        assert len(gravado) == 2 and json.loads(gravado[0])["usuario_pede"] == "telefone", gravado
    # 18-19: o `visto` que o entrar.py já tem não faz olhar a página de novo; e o aviso sai na recusa
    ll._node, ll._davinci, ll._cfg, ll.tela_fase.fase = falso_node, falso_davinci, lambda: {}, lambda: "olhar"
    try:
        chamadas.clear()
        coberta = {"ok": True, "host": "br.seller.temu.com", "aviso": "a caixa de senha está coberta por outra coisa"}
        r = ll.logar("perfil-x", "115", "temu", coberta)
        assert r["resultado"] == "sem_campo" and r["tentativa_gasta"] is False and r["aviso"] and not chamadas, (r, chamadas)
        resposta_login[0] = (200, {"uso_id": "u-2", "usuario": usuario, "senha": senha, "conta": "barbosa"})
        r = ll.logar("perfil-x", "115", "temu", dict(form))
        assert ("node", "olhar") not in chamadas and r["tentativa_gasta"] is True, (r, chamadas)
        # 20: Shopee, TikTok e ML digitam (Marco, 15/12: "e ml tambem"), cada uma só no host dela,
        # e o DaVinci fica sabendo o que a caixa de usuário da tela aceita
        for pl, numero, host, lista, pede in (
            ("shopee", "70", "accounts.shopee.com.br", ["shopee.com.br"], "qualquer"),
            ("tiktok", "81", "seller-br.tiktok.com", ["tiktok.com"], "email"),
            ("ml", "90", "www.mercadolivre.com.br", ["mercadolivre.com.br", "mercadolibre.com", "mercadolivre.com"], "qualquer"),
        ):
            chamadas.clear()
            hosts[0] = lista
            r = ll.logar("perfil-x", numero, pl, {**form, "host": host, "usuario_pede": pede})
            assert r["tentativa_gasta"] is True and senha not in json.dumps(r), r
            assert chamadas[0] == ("davinci", "login-loja", {"plataforma": pl, "perfil": numero, "tela_pede": pede}), chamadas
        # 21: a loja lembrou a conta (só a caixa de senha): não diz nada sobre a caixa de usuário
        chamadas.clear()
        hosts[0] = ["tiktok.com"]
        ll.logar("perfil-x", "81", "tiktok", {"ok": True, "host": "seller-br.tiktok.com", "tem_senha": True, "usuario_pede": "telefone"})
        assert chamadas[0] == ("davinci", "login-loja", {"plataforma": "tiktok", "perfil": "81"}), chamadas
        # 22: o DaVinci viu que o login do cadastro não cabe na tela: nada é digitado nem gasto
        chamadas.clear()
        resposta_login[0] = (409, {"detail": {"code": "login_nao_cabe", "cadastro_tem": "usuario"}})
        r = ll.logar("perfil-x", "81", "tiktok", {**form, "host": "seller-br.tiktok.com", "usuario_pede": "telefone"})
        assert r["resultado"] == "usuario_nao_cabe" and r["tentativa_gasta"] is False and r["usuario_pede"] == "telefone", r
        assert "falta" in r and ("node", "preencher") not in chamadas, (r, chamadas)
        # 23: o cadastro tem "sac@marca" (e-mail sem o fim): o DaVinci não entrega, nada é gasto
        chamadas.clear()
        resposta_login[0] = (409, {"detail": {"code": "loja_login_incompleto"}})
        r = ll.logar("perfil-x", "70", "shopee", {**form, "host": "accounts.shopee.com.br", "usuario_pede": "qualquer"})
        assert r["resultado"] == "cadastro_incompleto" and r["tentativa_gasta"] is False and "falta" in r, r
        assert ("node", "preencher") not in chamadas, chamadas
    finally:
        ll._node, ll._davinci, ll._cfg, ll.tela_fase.fase = guardado
    # 13-14: depois do login, só volta à página de chamados se a loja deixou entrar
    idas: list[int] = []

    def ir() -> str:
        idas.append(1)
        return "https://br.seller.temu.com/return-refund-list.html"

    assert entrar.depois_do_login({"resultado": "entrou"}, ir, "antes")[0] == "entrou" and idas == [1]
    assert entrar.depois_do_login({"resultado": "captcha"}, ir, "antes") == ("captcha", "antes")
    assert entrar.depois_do_login({"resultado": "pede_codigo"}, ir, "antes") == ("login_caiu", "antes")
    assert idas == [1]


if __name__ == "__main__":
    main()
