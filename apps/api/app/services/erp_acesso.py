"""Quem abre o DaVinci ERP (Marco, 18/11/2026: thorfinn e heisenberg; 23/11/2026: harry potter;
25/11/2026: joana dark, para Produtos 2 e Pedidos 2).

Admin E (e-mail em `ERP_USUARIOS` ou id em `LIBERADOS_POR_ID`); com a lista do .env vazia, vale a
do App Uranyx (`APP_URANYX_USUARIOS`), que é exatamente thorfinn e heisenberg. Quem o Marco libera
depois entra pelo id do usuário no DaVinci (nome e e-mail mudam, o id não), sem mexer no .env. O
portão do Caddy (/api/erp-gate/authorize) e a chave `erp` do `/api/auth/me` (que o menu lê) usam
esta mesma função, então nunca discordam. Sem ninguém nas listas, ninguém entra.
"""

from collections.abc import Mapping

from app.config import get_settings
from app.models import User, UserRole
from app.models.enums import UserStatus


def usuarios_liberados() -> frozenset[str]:
    settings = get_settings()
    bruto = settings.erp_usuarios or settings.app_uranyx_usuarios or ""
    return frozenset(e.strip().lower() for e in bruto.split(",") if e.strip())


# Liberados pelo Marco pelo id do usuário no DaVinci (continua precisando ser admin).
LIBERADOS_POR_ID = frozenset(
    {
        "439ac041-2a38-4457-a2e4-61bf79ca8533",  # harry potter, 23/11/2026
        "cea25322-c4e5-4b82-b8e3-56029cc948e4",  # joana dark, 25/11/2026
    }
)


def liberado(user: User) -> bool:
    if user.role != UserRole.ADMIN:
        return False
    # 15/12/2026 (Eduardo, para o Gerentão: "pode liberar ela toda"): a IA com a API toda usa as
    # rotas de Pedidos e Estoque do DaVinci, que avisam antes de gravar. No ERP em si ela não entra:
    # o portão (routers/erp_gate.py) a recusa, porque lá não há aviso nem Histórico.
    if getattr(user, "e_gerente_openbot", False):
        return True
    email = (user.email or "").strip().lower()
    return email in usuarios_liberados() or str(getattr(user, "id", "")) in LIBERADOS_POR_ID


def _tem_tag(user: User) -> bool:
    from app.services.sku_tags import tags_da_pessoa

    return bool(tags_da_pessoa(user.stock_tags))


# M-258 (dono, 02/12/2026: "Cada tag vai poder ver apenas a sua movimentação"): o segundo nível de
# acesso ao Estoque (antigo Produtos 2), SÓ a aba Movimentação, para quem não é administrador e tem
# Controle de Estoque "ver" e ao menos uma tag de estoque. A chave é a mesma das três leituras da
# Movimentação (services/estoque_movimentacao.SO_ADMINISTRADOR): enquanto ela estiver ligada (o ok do
# Eduardo ou do Thorfinn ainda não veio), ninguém entra por aqui. Administrador fica como hoje: o
# liberado abre o ERP inteiro (nível completo, `liberado`); o de fora da lista, nada.
def so_movimentacao(user: User) -> bool:
    from app.services import estoque_movimentacao

    if estoque_movimentacao.SO_ADMINISTRADOR:
        return False
    if user.role == UserRole.ADMIN or getattr(user, "status", None) != UserStatus.ACTIVE:
        return False
    if not ((user.permissions or {}).get("controle_estoque") or {}).get("view", False):
        return False
    return _tem_tag(user)


# 05/12/2026 (dono, para o marrocos): a aba Produtos do Estoque só para consultar, dada em
# Permissões (estoque_produtos "ver") a quem não é administrador e tem tag de estoque. Entra pela
# mesma porta da Movimentação (a tela, sem nenhum dado do ERP) e pode vir com ela ou sozinha.
def ve_produtos(user: User) -> bool:
    if user.role == UserRole.ADMIN or getattr(user, "status", None) != UserStatus.ACTIVE:
        return False
    if not ((user.permissions or {}).get("estoque_produtos") or {}).get("view", False):
        return False
    return _tem_tag(user)


# 11/12/2026 (dono, para o pessoal de vendas: "em estoque ... eles possam abrir"; "o pessoal de
# vendas podem alterar"): a caixinha da tela "Estoque — aba Produtos" (estoque_produtos) no cadastro
# dos grupos passa a valer inteira, sempre pela soma dos grupos da pessoa (users.permissions):
#   Ver     → a lista (como antes) e a página do produto só para olhar, com o Custo (R$) só para
#             ler (Eduardo, 11/12: "pode liberar o custo também"; alterar custo continua só do
#             administrador), sem Fiscal, fornecedor, Condição de venda e Prioridade;
#   Editar  → também altera, na página, SÓ Descrição, Cor, Produto modelo, Garantia, EAN e as
#             medidas e o peso Reais (services/estoque_consulta_produto.CAMPOS);
#   Excluir → nada a mais (excluir produto continua só do administrador; marcar Excluir liga Editar
#             e Ver sozinho, services/acesso_grupos._uma).
# Sempre dentro das tags de estoque da pessoa (sem tag, nada). Esta é a regra única: as rotas, o /me
# (`erp_produtos`, `erp_produtos_editar`) e a tela leem daqui. Editar sem Ver não vale.
def produtos_edita(user: User) -> bool:
    if not ve_produtos(user):
        return False
    p = (user.permissions or {}).get("estoque_produtos")
    return isinstance(p, Mapping) and (p.get("edit") is True or p.get("delete") is True)


# A caixinha da linha Pedidos › Manutenção do cadastro dos grupos (M-1015; `ve_manutencao` abaixo).
MANUTENCAO = "pedidos_manutencao"


# 17/12/2026 (Eduardo: "preciso que aquele negocio de incluir na manutenção, nao fique so para
# admin"): o botão "Manutenção" da página do produto no Estoque › Produtos dos grupos (a peça sai do
# Estoque e entra em Pedidos › Manutenção, routers/pedido_manutencao.mandar_do_estoque). Vale a
# caixinha do cadastro dos grupos: a linha Pedidos › Manutenção com Ver e Editar (Excluir liga os
# dois), para quem tem a aba Produtos do Estoque (`ve_produtos`: Ver e uma tag de estoque). A rota
# ainda confere que o código está nas tags e nos centros de custo da pessoa
# (services/estoque_consulta_produto.codigo_na_cerca). O Pedidos inteiro (`liberado`), sempre.
# M-1015 (17/12/2026): a linha Pedidos › Manutenção tem a chave dela (`pedidos_manutencao`); antes
# era a mesma `erp_pedidos` da linha Pedidos, e quem tem só a Pedidos não tem mais o botão.
def manda_do_estoque(user: User) -> bool:
    if liberado(user):
        return True
    if not ve_produtos(user):
        return False
    p = (user.permissions or {}).get(MANUTENCAO)
    return (
        isinstance(p, Mapping)
        and p.get("view") is True
        and (p.get("edit") is True or p.get("delete") is True)
    )


def ve_pedidos_estoque(user: User) -> bool:
    """Consulta operacional em Pedidos. Não libera o ERP nem suas rotas de dados."""
    if user.role != UserRole.USER or getattr(user, "status", None) != UserStatus.ACTIVE:
        return False
    permissoes = user.permissions or {}
    return (permissoes.get("controle_estoque") or {}).get("view") is True and (
        _tem_tag(user) or permissoes.get("controle_estoque_pedidos_todas_tags") is True
    )


# 09/12/2026 (Marco, os grupos de Cadastros › Usuários grupos: "pedidos também poderá ver"): a
# tela Operação › Pedidos só para consultar, dada pela permissão `erp_pedidos` ("ver") a quem não
# é administrador. A cerca é a do Controle de Estoque › Pedidos (services/pedidos_consulta.cerca):
# as tags de estoque da pessoa (ou todas, para o gerente de etiquetas) e as lojas da equipe dela;
# sem tag e sem ser gerente de etiquetas não há o que mostrar, então nem entra. Pela mesma porta
# da Movimentação (a tela, sem nenhum dado do ERP no navegador: quem lê é a API do DaVinci).
# 10/12/2026 (Eduardo: "o pessoal do controle de estoque onde eles emitem as etiquetas ... vao
# ser migrados para a aba nova pedidos ... eles so vao ver os processos deles"; "controle de
# estoque vamos tirar, vai ficar so pedidos"): o operador de estoque (`ve_pedidos_estoque`:
# Controle de Estoque "ver" e tag) passa a ler os pedidos por esta tela, sem precisar da permissão
# erp_pedidos. Antes ele ficava de fora de propósito, porque a cerca daqui é por pedido; o dono
# aceitou que o pedido dividido entre armazéns apareça para os dois (a etiqueta continua só com
# TODOS os itens dentro, routers/estoque.py). A cerca é a de 09/12 (store_sales_filtros.within):
# a tag dos códigos do pedido e do armazém que a reserva escolheu (a Tag de envio do sistema).
def ve_pedidos(user: User) -> bool:
    if user.role == UserRole.ADMIN or getattr(user, "status", None) != UserStatus.ACTIVE:
        return False
    if ve_pedidos_estoque(user):
        return True
    permissoes = user.permissions or {}
    if (permissoes.get("erp_pedidos") or {}).get("view") is not True:
        return False
    return _tem_tag(user) or permissoes.get("controle_estoque_pedidos_todas_tags") is True


# M-1015 (17/12/2026, dono: "quando desmarco a flag manutenção, desmarca de pedidos. corrigir."): a
# subaba Pedidos › Manutenção tem a caixinha dela no cadastro dos grupos (`pedidos_manutencao`),
# separada da linha Pedidos (`erp_pedidos`). Ver = lê a lista (custo e valor), com a cerca de antes,
# a do Pedidos de consulta (as tags de estoque da pessoa, ou todas para o gerente de etiquetas, e
# as lojas da equipe, routers/pedido_manutencao._na_cerca): sem tag e sem ser
# gerente de etiquetas não há o que mostrar, então nem entra. Quem tem só ela (sem a Pedidos)
# entra na tela Pedidos e vê só esta subaba, como a Devolução (`ve_devolucao`). O operador de
# estoque sem a caixinha continua sem ela (antes de 10/12 também não lia). Gravar:
# `edita_manutencao`, abaixo (18/12/2026).
def ve_manutencao(user: User) -> bool:
    if user.role == UserRole.ADMIN or getattr(user, "status", None) != UserStatus.ACTIVE:
        return False
    permissoes = user.permissions if isinstance(user.permissions, Mapping) else {}
    p = permissoes.get(MANUTENCAO)
    if not (isinstance(p, Mapping) and p.get("view") is True):
        return False
    return _tem_tag(user) or permissoes.get("controle_estoque_pedidos_todas_tags") is True


# 18/12/2026 (Eduardo, o dono: "O usuário thatcher não tem acesso para poder finalizar o
# produto"; "isso tem que se basear na configuração de grupo", "não pode ter uma trava", "se marcar
# que é para ver é para ver"): quem grava na subaba Pedidos › Manutenção — o Técnico, o Serviço e o
# Valor (PATCH), a prévia e o Finalizar (com o Tentar de novo) — é o Pedidos inteiro (`liberado`) e
# quem tem a linha Pedidos › Manutenção dos grupos com Ver e Editar (Excluir liga os dois, como
# `manda_do_estoque`, mas SEM exigir a aba Produtos do Estoque), dentro da cerca da leitura
# (`ve_manutencao`: a tag de estoque ou o gerente de etiquetas; as linhas, as da lista:
# routers/pedido_manutencao._na_cerca). Antes era só o Pedidos inteiro
# (`deps.erp.require_erp_pedidos`). O Financeiro (M-866) continua só do administrador; Ver sem
# Editar continua só leitura.
def edita_manutencao(user: User) -> bool:
    if liberado(user):
        return True
    if not ve_manutencao(user):
        return False
    p = (user.permissions if isinstance(user.permissions, Mapping) else {}).get(MANUTENCAO)
    return isinstance(p, Mapping) and (p.get("edit") is True or p.get("delete") is True)


# 16/12/2026 (M-959, Prévia 167): a subaba Pedidos › Devolução deixou de ser só de administrador e
# abre com a linha Devoluções dos grupos (`devolucoes` Ver), a mesma da tela Devoluções. Não pede o
# Pedidos dos grupos nem tag de estoque: quem só tem `devolucoes` entra na tela Pedidos e vê só esta
# subaba. A cerca da lista está em services/devolucao_financeiro.na_cerca. O Financeiro dela continua
# só do administrador.
def ve_devolucao(user: User) -> bool:
    if user.role == UserRole.ADMIN or getattr(user, "status", None) != UserStatus.ACTIVE:
        return False
    devolucoes = (user.permissions or {}).get("devolucoes")
    return isinstance(devolucoes, Mapping) and devolucoes.get("view") is True


# 14/12/2026 (a etiqueta do Melhor Envio passou para o painel do Envio da tela Pedidos): quem só
# consulta os pedidos e tem a linha "Pedidos — Envios Melhor Envio" dos grupos (qualquer caixinha
# dela). A mesma régua em routers/melhor_envio_envios.pode e no painel que abre na coluna Envio da
# lista (pedidos2-melhor-envio.js). 17/12/2026: a coluna Envio em si não depende mais desta linha:
# vale a caixinha do grupo (o POST /api/pedidos-venda/logistica é de deps.erp.require_pedidos_ler).
def ve_melhor_envio(user: User) -> bool:
    caixinhas = (user.permissions or {}).get("melhor_envio") or {}
    return ve_pedidos(user) and any(
        caixinhas.get(acao) is True for acao in ("view", "edit", "delete")
    )


# 11/12/2026 (Marco, para tirar a tela antiga Operação › Produtos: "deixa eles de venda ali, as 3
# equipes, ver essa parte de anúncio toda pra vincular"): as abas Anúncios e Produto x Anúncio do
# Estoque para quem não é administrador e tem a permissão `produtos` "ver" (londres, israel e
# marrocos, que vinculavam pela tela antiga). Pela mesma porta da Movimentação (a tela, sem nenhum
# dado do ERP no navegador): quem lê o ERP é a API do DaVinci (routers/estoque_anuncios). Vincular,
# desfazer, o estoque virtual e o "Atualizar por conta" continuam nas rotas de sempre, com a
# permissão delas (`produtos` "editar").
def ve_anuncios(user: User) -> bool:
    if user.role == UserRole.ADMIN or getattr(user, "status", None) != UserStatus.ACTIVE:
        return False
    return ((user.permissions or {}).get("produtos") or {}).get("view") is True


# 11/12/2026 (Marco, sobre o Alterar, o Incluir e o Tirar produto do painel do pedido: "só admin e
# as equipes podem alterar, fazer essas coisas que botamos tudo em Produtos ... as 3 de vendas"):
# mexe nos produtos do pedido o administrador que abre o Pedidos inteiro (`liberado`) e quem é de
# uma equipe de venda (`users.sales_teams` com o código de uma equipe de Cadastros › Venda ›
# Equipe) e lê os pedidos (`ve_pedidos`). Ninguém mais: o pessoal do
# estoque e dos armazéns continua só consultando. Para a equipe o painel abre só com a venda, os
# produtos e as alterações (routers/pedidos_consulta, GET /resumo), dentro da cerca dela.
def das_equipes_de_venda(user: User) -> bool:
    """M-925 (15/12/2026): pela última leitura do cadastro das equipes (a equipe nova vale como as
    de antes). Quem confere um acesso chama `equipes_do_cadastro` antes."""
    from app.services.equipes import e_codigo_de_equipe

    return any(e_codigo_de_equipe(n) for n in (getattr(user, "sales_teams", None) or []))


def altera_produtos_do_pedido(user: User | None) -> bool:
    if user is None or getattr(user, "status", None) != UserStatus.ACTIVE:
        return False
    if user.role == UserRole.ADMIN:
        return liberado(user)
    return das_equipes_de_venda(user) and ve_pedidos(user)


def operador_de_estoque(user: User) -> bool:
    """Quem trabalha na tela Pedidos no lugar do Controle de Estoque (10/12/2026): o Layout dele é
    travado nas colunas de trabalho (services/acesso_colunas.da_pessoa), menos para quem tem o
    Layout liberado (`layout_liberado`: a caixinha do grupo que lhe abre Pedidos; sem Pedidos, a
    chave por pessoa)."""
    return ve_pedidos_estoque(user)


# 11/12/2026 (Eduardo: "pro pessoal israel, marrocos e londres tem que liberar layout"): a chave
# solta por pessoa (como a `controle_estoque_pedidos_todas_tags`; a soma dos grupos não mexe nela;
# não tem tela) tira a trava do operador de estoque na tela Pedidos: o botão Layout volta, com as
# colunas da consulta, e a tela começa nas colunas de trabalho. Só vale para quem NÃO tem a tela
# Pedidos (`erp_pedidos` "ver"); para quem tem, manda a caixinha do grupo (abaixo).
LAYOUT_LIBERADO = "controle_estoque_pedidos_layout"


# 11/12/2026, à tarde (Eduardo marcou "A pessoa usa o Layout nesta tabela" na Pedidos do grupo do
# churchill e o Layout não apareceu: "tem que valer ali no cadastro onde eu tentei; se eu cliquei
# ali eu libero para quem eu quiser"): a caixinha do grupo solta a trava. Ela só existe no grupo
# que abre a tela Pedidos (`erp_pedidos` "ver"); o operador de estoque que tem esse Pedidos fica
# com o Layout liberado, a não ser que TODOS os grupos dele que abrem a tela o tirem
# (services/acesso_colunas.resultado: vale o mais aberto).
# O CADASTRO MANDA NOS DOIS SENTIDOS: para quem tem Pedidos quem decide é SÓ a caixinha, mesmo
# com a chave por pessoa ligada (churchill, israel, londres e marrocos têm as duas: seguem
# liberados enquanto a caixinha do grupo estiver marcada; desmarcada, volta a trava inteira, as
# colunas de trabalho e as três situações). Antes a chave vencia sempre e o cadastro só ligava.
# Quem só tem o Controle de Estoque (nenhum grupo lhe abre Pedidos: o pessoal dos armazéns)
# continua travado, a não ser pela chave.
# O que se olha é `users.permissions["erp_pedidos"]`: a soma dos grupos e também a permissão antiga
# por pessoa, de quem nunca entrou em grupo (essa não tem caixinha: fica liberada). Permissão em
# formato torto (lista, texto, true, 1: só por gravação direta no banco) não é Pedidos e não
# derruba o /me nem a lista.
def layout_liberado(user: User) -> bool:
    permissoes = user.permissions if isinstance(user.permissions, Mapping) else {}
    pedidos = permissoes.get("erp_pedidos")
    if isinstance(pedidos, Mapping) and pedidos.get("view") is True:
        from app.services import acesso_colunas  # ela importa este módulo dentro de da_pessoa

        return not acesso_colunas.sem_layout_dos_grupos(user, "pedidos")
    return permissoes.get(LAYOUT_LIBERADO) is True


# 11/12/2026 (Eduardo, sobre o pessoal dos armazéns: "preciso que eles possam ver a situação também
# em aberto... Sim, travar nas 3"): Em aberto (o pedido com a previsão de envio, antes de a etiqueta
# liberar), Em digitação (a etiqueta) e Em andamento (o que já saiu). O Cancelado, o Entregue e a
# venda que ainda nem tem pedido no sistema (não paga, cancelada na plataforma) saem da lista e da
# busca pelo número dele (services/pedidos_consulta.cerca), e a tela abre com as três, sem o
# filtro de fábrica em Em aberto (services/acesso_colunas.da_pessoa, `situacoes`). Vale para o
# operador de estoque com o Layout travado; quem tem o Layout liberado (`layout_liberado`: o grupo
# que lhe abre Pedidos com o Layout; sem Pedidos, a chave), quem só consulta pelos grupos
# (`erp_pedidos`) e o administrador continuam com todas.
SITUACOES_DO_ARMAZEM = (6, 21, 15)


def situacoes_do_armazem(user: User) -> tuple[int, ...] | None:
    """As situações do pedido que a pessoa lê na tela Pedidos; None = todas."""
    if operador_de_estoque(user) and not layout_liberado(user):
        return SITUACOES_DO_ARMAZEM
    return None


def nivel(user: User) -> str | None:
    """ "completo" (o ERP inteiro), "movimentacao" (só o que é da pessoa: as abas Produtos, de
    consulta, e/ou Movimentação do Estoque, das tags dela, e/ou o Pedidos de consulta, e/ou as
    abas Anúncios e Produto x Anúncio, e/ou as subabas Devolução e Manutenção da Pedidos) ou
    None."""
    if liberado(user):
        return "completo"
    if (
        so_movimentacao(user)
        or ve_produtos(user)
        or ve_pedidos(user)
        or ve_anuncios(user)
        or ve_devolucao(user)
        or ve_manutencao(user)
    ):
        return "movimentacao"
    return None
