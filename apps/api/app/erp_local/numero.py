"""O número do produto (M-359): o código sem a tag de envio de cada peça.

A mesma regra do cadastro do produto no DaVinci (services/produto_regras.sku_base, que usa
services/sku_tag_envio.numeracao_do_sku), aqui sem banco: quem pede manda as tags de Cadastros ›
Produtos, "Tag de envio" (a tela já as lê do DaVinci, product-list.js loadCatalogLists; quem grava
em todas as tags usa a lista guardada no ERP, tags_envio.py, M-355). Peça a peça ("+" separa), sem
diferenciar maiúscula, tira a tag da lista em que a peça termina (a mais longa, se mais de uma
casar), uma só, e só se sobrar numeração.
dg054.sp → dg054; dg054.ci+a003.ci → dg054+a003; b025.12 e z2827.us ficam inteiros (".12" e
".us" não são tags da lista). Nada é gravado e nenhum código muda.
"""

# Mais tags do que isso não é a lista de Cadastros: o pedido fica como se não as trouxesse.
TAGS_MAX = 200


def tags_da_lista(raw):
    """As tags de envio de um parâmetro (separadas por vírgula ou por linha), como
    `tags_de_envio`: sem espaços em volta, minúsculas, sem as vazias, a mais longa primeiro. Uma
    tag com "+" nunca é o fim de uma peça: fica fora. Uma lista grande demais vale como vazia."""
    partes = str(raw or "").replace("\n", ",").split(",")
    tags = {p.strip().lower() for p in partes}
    tags = {t for t in tags if t and "+" not in t}
    if len(tags) > TAGS_MAX:
        return ()
    return tuple(sorted(tags, key=lambda t: (-len(t), t)))


def numero(sku, tags):
    """O código sem a tag de cada peça, em minúsculas. `tags` como `tags_da_lista` devolve (a
    mais longa primeiro); sem tags, o código inteiro em minúsculas."""
    pecas = []
    for peca in str(sku or "").split("+"):
        s = peca.strip().lower()
        for t in tags:
            if t and len(s) > len(t) and s.endswith(t):
                s = s[: -len(t)]
                break
        pecas.append(s)
    return "+".join(pecas)
