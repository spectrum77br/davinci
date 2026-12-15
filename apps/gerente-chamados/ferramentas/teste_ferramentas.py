#!/usr/bin/env python3
"""Teste das ferramentas do gerente de chamados, sem rede e sem dado real.

    python3 ferramentas/teste_ferramentas.py
"""

from __future__ import annotations

import sys
from argparse import Namespace
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import entrar  # noqa: E402
import ficha_caso  # noqa: E402
import ler_casos  # noqa: E402
import propor  # noqa: E402
import tela_fase  # noqa: E402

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
    print("ok: 9 casos da ficha anti-loop, 8 da entrada nas contas, 9 do porteiro da tela, "
          "9 da proposta e 5 dos parecidos")


if __name__ == "__main__":
    main()
