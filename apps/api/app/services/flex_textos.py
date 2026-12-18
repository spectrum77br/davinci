"""Motivos do Flex em português claro, para a tela (Logística › Flex ›
Anúncios Flex). Projeto Flex, etapa 4.

O motor (services/flex_motor) grava o motivo de cada decisão do jeito de quem
programa — "saldo Flex 2 em dg053.sp: precisa de 3 para ligar" — e o MESMO
texto vai para a trilha (flex_log), que serve para conferir o que o robô fez
letra por letra. Quem decide (o dono) lê a tela, não a trilha: aqui o texto
vira uma frase simples, sem "histerese", "saldo Flex" ou nome de chave do .env.

Fica separado do motor de propósito: não muda o que já está gravado nem o que
os testes do motor conferem. Os testes deste arquivo rodam a regra de verdade
(`flex_motor.decidir`) em cada ramo e falham se o motor ganhar um motivo novo
sem tradução. Texto que não casa com nada volta como veio — nunca some.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from app.services import flex_local


def _local() -> str:
    """A cidade do local de saída do Flex (aba Flex — São Bernardo do Campo de
    fábrica): "5 peças livres em São Bernardo do Campo". Lida na hora de
    traduzir (services/flex_local), não fixa."""
    return flex_local.cidade()


# ---- Promoção da Shopee (12/11/2026) -------------------------------------------
# A Shopee não deixa mudar o envio (`logistic_info`) de anúncio em promoção:
# "Cannot update logistic info because the product has promotion". O motor lê
# QUAL promoção (`get_item_promotion`) e grava no detalhe da recusa com este
# prefixo; a tela diz o nome em português (Vinicius: "conseguimos saber se é
# oferta relâmpago ou desconto da loja?").
SHOPEE_RECUSA_PROMOCAO = "has promotion"
PREFIXO_PROMOCAO = "em promoção na Shopee:"
_NOMES_PROMOCAO = (
    ("flash", "Oferta Relâmpago"),
    ("discount", "Desconto da loja"),
    ("campaign", "Campanha da Shopee"),
    ("platform_sale", "Campanha da Shopee"),
    ("brand", "Campanha da Shopee"),
    ("bundle", "Leve Mais por Menos"),
    ("add_on", "Compre Junto"),
    ("add-on", "Compre Junto"),
)


def _quando(ts: object) -> str | None:
    """Unix (segundos) → "30/11 23:59" no horário de Brasília."""
    from datetime import UTC, datetime
    from zoneinfo import ZoneInfo

    try:
        n = int(ts)  # type: ignore[call-overload]
    except (TypeError, ValueError):
        return None
    if n <= 0:
        return None
    d = datetime.fromtimestamp(n, UTC).astimezone(ZoneInfo("America/Sao_Paulo"))
    return d.strftime("%d/%m %H:%M")


def promocoes_shopee(promocoes: list[dict]) -> list[str]:
    """As promoções de um anúncio (como o `get_item_promotion` manda) em
    português, sem repetir: "Desconto da loja até 30/11 23:59", "Oferta
    Relâmpago (agendada, começa 15/11 10:00)". Tipo desconhecido: como veio."""
    out: list[str] = []
    for p in promocoes:
        tipo = str(p.get("promotion_type") or "").strip()
        baixo = tipo.lower()
        nome = next((n for chave, n in _NOMES_PROMOCAO if chave in baixo), tipo or "promoção")
        if str(p.get("promotion_staging") or "").strip().lower() == "upcoming":
            comeca = _quando(p.get("start_time"))
            texto = f"{nome} (agendada{f', começa {comeca}' if comeca else ''})"
        else:
            ate = _quando(p.get("end_time"))
            texto = f"{nome} até {ate}" if ate else nome
        if texto not in out:
            out.append(texto)
    return out


def _pecas(n: int) -> str:
    if n <= 0:
        return "nenhuma peça livre"
    return "1 peça livre" if n == 1 else f"{n} peças livres"


def _so(n: int) -> str:
    """ "Só 2 peças livres" / "Sem peça livre" (saldo zero ou negativo: há
    pedido Flex esperando mais peça do que o .sp tem)."""
    return "Sem peça livre" if n <= 0 else f"Só {_pecas(n)}"


def _fora_da_origem(local: str, cidades: str, cep: str | None) -> str:
    onde = f"{cidades} (CEP {cep})" if cep else cidades
    return (
        f"A saída do Flex desta conta no Mercado Livre está em {onde}, não em {local}. "
        "Troque o endereço do Flex no painel do Mercado Livre — até lá o sistema não mexe "
        "nos anúncios dela."
    )


def _cap(texto: str) -> str:
    return texto[:1].upper() + texto[1:]


def _sem_ponto(texto: str) -> str:
    """Frase traduzida dentro de parênteses: sem o ponto final e em minúscula."""
    t = texto.strip().rstrip(".")
    return t[:1].lower() + t[1:]


def _anuncios(m: int) -> str:
    return "1 anúncio" if m == 1 else f"{m} anúncios"


_SALDO = r"saldo Flex (?P<n>-?\d+) em (?P<sku>\S+)"

# (padrão, frase). A ordem importa: o "limite" carrega outro motivo no fim e
# é traduzido primeiro (o resto passa por motivo_claro de novo).
_REGRAS: list[tuple[re.Pattern[str], Callable[[re.Match[str]], str]]] = [
    # A CONTA não pode ter Flex (revisão de 02/10/2026 — flex_motor.bloqueio_da_conta).
    (
        re.compile(r"^conta sem Flex ativo no ML \(status (?P<s>.+)\)$"),
        lambda m: (
            f"A conta não tem o Flex ativo no Mercado Livre (assinatura: {m['s']}). "
            "Enquanto não tiver, o sistema não mexe nos anúncios dela."
        ),
    ),
    (
        re.compile(r"^não deu para conferir a assinatura do Flex da conta no ML$"),
        lambda m: (
            "Ainda não deu para conferir se a conta tem o Flex no Mercado Livre — o sistema "
            "não mexe nos anúncios dela até conferir."
        ),
    ),
    (
        re.compile(r"^conta sem tag de envio em uso no Flex$"),
        lambda m: (
            "O sistema ainda não mexe no Flex desta conta: a tag de envio dela não está em uso."
        ),
    ),
    # A SAÍDA do Flex da conta (Eduardo, 08/10/2026: "o motoboy vai sair de
    # São Bernardo" — flex_motor.bloqueio_da_origem).
    (
        re.compile(
            r"^saída do Flex da conta fora de (?P<local>[^:]+): (?P<c>[^(]+?)"
            r"(?: \(CEP (?P<cep>[^)]+)\))?$"
        ),
        lambda m: _fora_da_origem(m["local"], m["c"], m["cep"]),
    ),
    (
        re.compile(r"^não deu para ler de onde sai o Flex da conta no ML$"),
        lambda m: (
            "Ainda não deu para ler de onde sai o Flex desta conta no Mercado Livre — o sistema "
            f"só mexe nos anúncios dela quando confirmar que a saída é em {_local()}."
        ),
    ),
    (
        re.compile(r"^não deu para conferir a Entrega Direta da loja na Shopee$"),
        lambda m: (
            "Ainda não deu para conferir se a loja tem a Entrega Direta ligada na Shopee — o "
            "sistema não mexe nos anúncios dela até conferir."
        ),
    ),
    (
        re.compile(r"^a loja não tem o canal Entrega Direta na Shopee$"),
        lambda m: "A loja não tem o canal Entrega Direta na Shopee.",
    ),
    (
        re.compile(r"^Entrega Direta desligada na loja — ligue no Seller Center primeiro$"),
        lambda m: (
            "A Entrega Direta está desligada na loja. Ligue no Seller Center primeiro — sem "
            "ela, ligar no anúncio não adianta."
        ),
    ),
    (
        re.compile(r"^anúncio fora do DaVinci — sem vínculo$"),
        lambda m: (
            "O anúncio existe na conta, mas não está ligado a nenhum produto do DaVinci — o "
            "Flex fica desligado."
        ),
    ),
    (
        re.compile(
            r"^anúncio (?P<st>.+?) na plataforma — o Flex fica desligado até reativar$"
        ),
        lambda m: (
            f"O anúncio está {m['st']} na plataforma — o Flex fica desligado. Quando ele "
            "voltar a ficar ativo, o sistema confere de novo."
        ),
    ),
    (
        re.compile(r"^Shopee só leitura \(flex_shopee_escrita\) — (?P<resto>.+)$"),
        lambda m: (
            "Na Shopee o sistema só confere: ligar a Entrega Direta é à mão no Seller Center. "
            f"{motivo_claro(m['resto'])}"
        ),
    ),
    (
        re.compile(
            r"^limite de (?P<m>\d+) anúncio\(s\) com Flex na família (?P<f>\S+) — (?P<resto>.+)$"
        ),
        lambda m: (
            f"A família {m['f']} já tem {_anuncios(int(m['m']))} com Flex, que é o limite. "
            f"{motivo_claro(m['resto'])}"
        ),
    ),
    (
        re.compile(rf"^{_SALDO} abaixo de (?P<d>\d+)$"),
        lambda m: (
            f"{_so(int(m['n']))} em {_local()} ({m['sku']}) — com menos de {m['d']} "
            "o Flex fica desligado."
        ),
    ),
    (
        re.compile(rf"^{_SALDO} \(liga com (?P<l>\d+)\)$"),
        lambda m: (
            f"{_cap(_pecas(int(m['n'])))} em {_local()} ({m['sku']}) — dá para ter Flex "
            f"(o mínimo é {m['l']})."
        ),
    ),
    (
        re.compile(rf"^{_SALDO}: entre (?P<d>\d+) e (?P<l>\d+), continua ligado \(histerese\)$"),
        lambda m: (
            f"{_cap(_pecas(int(m['n'])))} em {_local()} ({m['sku']}). O Flex já estava ligado e "
            f"continua até ficar com menos de {m['d']}."
        ),
    ),
    (
        re.compile(
            rf"^{_SALDO}: ligado fora do DaVinci — precisa de (?P<l>\d+) para continuar ligado$"
        ),
        lambda m: (
            f"{_so(int(m['n']))} em {_local()} ({m['sku']}). O Flex foi ligado fora do DaVinci "
            f"(aplicativo da loja, Seller Center ou padrão da conta) e só fica ligado com "
            f"{m['l']} ou mais."
        ),
    ),
    (
        re.compile(rf"^{_SALDO}: precisa de (?P<l>\d+) para ligar$"),
        lambda m: (
            f"{_so(int(m['n']))} em {_local()} ({m['sku']}) — precisa de {m['l']} para ligar "
            "o Flex."
        ),
    ),
    (
        re.compile(r"^(?P<sku>\S+) não existe ativo — sem estoque \.\w+ conhecido, nunca liga$"),
        lambda m: (
            f"O produto {m['sku']} não existe (ou está inativo) no DaVinci — sem saber quanto "
            f"há em {_local()}, o Flex não liga."
        ),
    ),
    (
        re.compile(r"^(?P<sku>\S+) não existe ativo$"),
        lambda m: f"o produto {m['sku']} não existe (ou está inativo) no DaVinci",
    ),
    (
        re.compile(r"^variação (?P<v>.+) com vínculo morto no DaVinci$"),
        lambda m: (
            f"A variação {m['v']} do anúncio não recebe mais o estoque do DaVinci (vínculo "
            f"desfeito). Com Flex ela também sairia de {_local()}, sem peça garantida — o Flex "
            "fica desligado."
        ),
    ),
    (
        re.compile(r"^variação (?P<v>.+) sem vínculo com produto do DaVinci$"),
        lambda m: (
            f"A variação {m['v']} do anúncio não está ligada a nenhum produto do DaVinci. Com "
            f"Flex ela também sairia de {_local()}, sem peça garantida — o Flex fica desligado."
        ),
    ),
    (
        re.compile(
            r"^variação (?P<v>.+?) parada sem \.\w+ \((?P<x>.+)\) — volta a vender quando o "
            r"estoque for publicado$"
        ),
        lambda m: (
            f"A variação {m['v']} está sem estoque agora, mas não pode ter Flex "
            f"({_sem_ponto(motivo_claro(m['x']) or m['x'])}). Quando o estoque voltar, ela "
            f"venderia pelo Flex sem peça em {_local()} — o Flex fica desligado."
        ),
    ),
    (
        re.compile(r"^anúncio sem vínculo vivo com produto do DaVinci$"),
        lambda m: "O anúncio não está ligado a nenhum produto do DaVinci — o Flex fica desligado.",
    ),
    (
        re.compile(r"^nenhuma variação com estoque publicado$"),
        lambda m: "Nenhuma variação do anúncio está com estoque à venda.",
    ),
    (
        re.compile(r"^variação sem produto no DaVinci$"),
        lambda m: "Uma variação do anúncio não tem produto no DaVinci.",
    ),
    (
        re.compile(r"^(?P<sku>\S+): produto inativo ou excluído$"),
        lambda m: f"O produto {m['sku']} está inativo ou foi excluído.",
    ),
    (
        re.compile(r"^(?P<sku>\S+): sem lote de venda \(ou kit com lotes misturados\)$"),
        lambda m: (
            f"O produto {m['sku']} não é de um lote de venda (.ci, .ra, .sa, .pi ou .sp) "
            "ou é um kit com lotes misturados."
        ),
    ),
    (
        re.compile(r"^(?P<sku>\S+): lote \.(?P<tag>\w+) fora dos lotes de venda$"),
        lambda m: f"O produto {m['sku']} é do lote .{m['tag']}, que não é de venda.",
    ),
    (
        re.compile(r"^(?P<sku>\S+): kit — kits fora do Flex nesta fase \(flex_kits\)$"),
        lambda m: f"O produto {m['sku']} é um kit — por enquanto kits não entram no Flex.",
    ),
    (
        re.compile(r"^a plataforma recusou ligar: (?:\d+ )?em promoção na Shopee: (?P<p>.+)$"),
        lambda m: (
            f"A Shopee não deixa mudar o envio de anúncio em promoção — este está em "
            f"{m['p']}. Tire o anúncio da promoção no Seller Center (ou espere ela acabar)."
            + _de_novo()
        ),
    ),
    (
        # Recusa gravada antes de 12/11/2026 (sem o nome da promoção).
        re.compile(r"^a plataforma recusou ligar: .*has promotion.*$"),
        lambda m: (
            "A Shopee não deixa mudar o envio de anúncio em promoção (desconto da loja, "
            "Oferta Relâmpago ou campanha). Tire o anúncio da promoção no Seller Center."
            + _de_novo()
        ),
    ),
    (
        # M-1112 (18/12/2026): a tag da conta desligada no botão Flex de Estoque › Anúncios.
        re.compile(r"^Desligado no botão Flex por (?P<quem>.+) em (?P<dia>\d\d/\d\d)$"),
        lambda m: (
            f"Desligado no botão Flex (Estoque › Anúncios) por {m['quem']} em {m['dia']}: o "
            "sistema não liga o Flex nesta conta até um administrador ligar a tag de novo, e "
            "desliga outra vez se alguém ligar na conta."
        ),
    ),
    (
        # M-1111 (18/12/2026): a recusa que não é passageira, com a varredura de 1 hora.
        re.compile(r"^Não autorizado: (?P<x>.+)$"),
        lambda m: (
            f"Não autorizado: a loja recusa ligar o Flex ({m['x']}). O sistema tenta 1 vez por "
            "dia por 7 dias e depois para; volta sozinho se o Flex aparecer ligado na loja ou "
            "se o anúncio voltar a ativo."
        ),
    ),
    (
        re.compile(r"^a plataforma recusou ligar: (?P<x>.+)$"),
        lambda m: f"A plataforma não aceitou ligar o Flex ({m['x']})." + _de_novo(),
    ),
    (
        re.compile(r"^emergência: desligado por uma pessoa$"),
        lambda m: "Desligado pelo botão de emergência.",
    ),
    (
        # Desligar selecionados (12/11/2026 — flex_motor.desligar; saiu na M-1114, 18/12/2026:
        # fica para as linhas gravadas antes).
        re.compile(r"^desligado por uma pessoa na tela$"),
        lambda m: (
            "Desligado por uma pessoa (Desligar selecionados). "
            + (
                "Volta a ligar pela regra do saldo."
                if _pelo_estoque()
                else "Não volta a ligar sozinho (o Aprovar saiu em 18/12)."
            )
        ),
    ),
]


def _pelo_estoque() -> bool:
    """A chave FLEX_PELO_ESTOQUE (M-1110) está ligada?"""
    from app.services import saldo_lojas_erp

    return saldo_lojas_erp.flex_pelo_estoque()


def _de_novo() -> str:
    """Revisão de 18/12/2026: o "Tentar novamente" e o Aprovar saíram na M-1114. Com a chave do
    Flex pelo Estoque, a varredura de 1 hora tenta de novo sozinha (o Não autorizado, 1 vez por dia
    por 7 dias); sem ela (a volta pela chave), nada tenta de novo sozinho."""
    if _pelo_estoque():
        return " O sistema tenta de novo sozinho na varredura de 1 hora."
    return " O sistema não tenta de novo sozinho."


def motivo_claro(motivo: str | None, local: flex_local.LocalFlex | None = None) -> str | None:
    """O motivo do motor numa frase para o dono. Desconhecido: como veio. `local`: de onde a conta
    sai (`flex_local.dos_textos`)."""
    if local is not None:
        with flex_local.fixar(local):
            return motivo_claro(motivo)
    if motivo is None:
        return None
    texto = motivo.strip()
    if not texto:
        return None
    for padrao, frase in _REGRAS:
        m = padrao.match(texto)
        if m:
            return frase(m)
    return texto
