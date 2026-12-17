"""As colunas das tabelas por grupo (Cadastros › Usuários grupos, 09/12/2026).

Pedido do Marco (08 e 09/12/2026): além das telas, o grupo diz QUAIS COLUNAS de cada tabela as
pessoas dele veem ("ele não terá essa ideia de Layout: poderá ver o que for permitido para o
grupo dele"), de um jeito simples de ver e ligar. Administrador segue vendo tudo.

O que fica gravado:
- no grupo (`acesso_grupos.colunas`): só o que foge do padrão, por tabela —
  {"contas": {"ocultas": ["password", "email"], "sem_layout": true}}. Tabela que não está ali =
  todas as colunas, com o Layout da pessoa, como sempre foi (coluna nova nasce à vista);
- na pessoa (`users.colunas_grupo`): o RESULTADO, regravado junto com `users.permissions`
  (services/acesso_grupos). Vale o mais aberto entre os grupos que liberam a tela da tabela: a
  coluna só some se TODOS a desligam; o Layout só sai se TODOS o tiram.

Coluna desligada some da tela (no web: lib/acessoGrupos.colunasDaPessoa e a página da tabela). As
que têm `campos` o servidor também deixa de mandar (`cortar`), e a rota que revela o dado recusa
(a da Senha de Contas, routers/pricing). Para uma tabela entrar aqui: a lista das colunas (a mesma
chave e o mesmo nome do Layout da tela; o teste do web confere) e a tela (o recurso de permissão)
que a abre.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from app.models import User, UserRole


@dataclass(frozen=True)
class Coluna:
    chave: str
    rotulo: str
    # Campos da resposta que o servidor apaga quando a coluna está desligada. Vazio = a coluna só
    # some da tela (o dado continua na resposta).
    campos: tuple[str, ...] = ()
    # 16/12/2026 (Eduardo: "no Monitorar tem filtros hoje, você esqueceu de colocar para mim poder
    # marcar"): as opções do Filtrar da coluna que o grupo também liga e desliga, cada uma
    # (chave, nome). Gravadas nas `ocultas` como "coluna:opção" (OPCAO), na ordem da tabela.
    opcoes: tuple[tuple[str, str], ...] = ()

    @property
    def chaves_das_opcoes(self) -> tuple[str, ...]:
        return tuple(opcao(self.chave, o) for o, _ in self.opcoes)


def opcao(coluna: str, chave: str) -> str:
    """A chave de uma opção do Filtrar de uma coluna nas `ocultas`: "logistica:problemas"."""
    return f"{coluna}:{chave}"


@dataclass(frozen=True)
class Tabela:
    chave: str
    tela: str  # o recurso de permissão que abre a tabela
    nome: str  # como aparece na janela do grupo
    colunas: tuple[Coluna, ...]
    # A tela tem o botão Layout para a pessoa? Sem ele (colunas paradas), o grupo só liga e desliga
    # colunas: não há Layout para tirar.
    layout: bool = True

    @property
    def chaves(self) -> tuple[str, ...]:
        return tuple(c.chave for c in self.colunas)

    @property
    def todas(self) -> tuple[str, ...]:
        """As colunas e, logo depois de cada uma, as opções do Filtrar dela (16/12/2026)."""
        return tuple(k for c in self.colunas for k in (c.chave, *c.chaves_das_opcoes))


# Cadastros › Contas (pages/store-info.vue, COLUNAS). Os dados de acesso e de cadastro da conta o
# servidor corta (routers/pricing.list_store_info); a Senha também fecha a rota que a revela.
_CONTAS = Tabela(
    chave="contas",
    tela="lojas_info",
    nome="Contas",
    colunas=(
        Coluna("platform", "Plataforma"),
        Coluna("account_name", "Conta"),
        Coluna("nf_faturador_id", "Faturador"),
        Coluna("nf_faturador_produto_id", "Faturador produto"),
        Coluna("nf_etiqueta_id", "Etiqueta"),
        Coluna("etiqueta_horarios", "Horário Etiqueta"),
        Coluna("nf_impressao_id", "Impressão"),
        Coluna("cpf_name", "Responsável", campos=("cpf_name",)),
        Coluna("commercial_team", "Equipe"),
        Coluna("server", "Servidor", campos=("server",)),
        Coluna("cnpj", "CNPJ", campos=("cnpj",)),
        Coluna("banco", "Banco", campos=("banco_id", "banco_nome")),
        Coluna("email", "E-mail", campos=("email",)),
        Coluna("phone", "Fone", campos=("phone",)),
        Coluna("password", "Senha", campos=("has_password",)),
        Coluna("shipping_address", "End. Envio", campos=("shipping_address",)),
        Coluna("return_address", "End. Devolução", campos=("return_address",)),
        Coluna("flex_tag", "Flex"),
        Coluna("observation", "Obs", campos=("observation",)),
        # M-979 (16/12/2026): a coluna "Tipo" virou "Centro de custo"; a chave continua.
        Coluna("departments", "Centro de custo"),
        Coluna("has_pricing", "Vendas"),
        Coluna("has_integration", "Integração"),
        # M-996 (17/12/2026): a coluna Bling ID saiu da tela e daqui. O dado fica no banco e no GET
        # de Contas para todos (os robôs e o escopo usam); "bling_store_id" guardado num grupo ou em
        # users.colunas_grupo é descartado por _uma, sem travar o grupo (routers/acesso_grupos).
        Coluna("upseseller", "Upseller"),
        # M-676: as Exceções ficam na janela da Restrição (saiu a coluna Exceções).
        Coluna("uf_restrictions", "Restrição"),
    ),
)

# Operação › Estoque › aba Movimentação (erp_local/static/product-movement.js, movColunas), de quem
# entra pelo Controle de Estoque "ver" e as tags de estoque (services/erp_acesso.so_movimentacao).
# A Descrição fica sempre. Coluna desligada some da lista, do Layout e do Excel; o dado continua na
# resposta de /api/estoque/movimentacao (a tela precisa dele para as contas e os quadros).
_ESTOQUE_MOVIMENTACAO = Tabela(
    chave="estoque_movimentacao",
    tela="controle_estoque",
    nome="Estoque › Movimentação",
    colunas=(
        Coluna("produto_modelo", "Produto modelo"),
        Coluna("cor", "Cor"),
        Coluna("condicao", "Condição"),
        Coluna("code", "Código (SKU)"),
        Coluna("centro_custo", "Centro de custo"),
        Coluna("categoria", "Produto categoria"),
        Coluna("estoque", "Estoque"),
        Coluna("entrada", "Entrada"),
        Coluna("saida", "Saída"),
        Coluna("saldo", "Saldo"),
        Coluna("reserva", "Reserva"),
        Coluna("pedidos_enviados", "Pedidos enviados"),
        Coluna("pedidos_conferidos", "Pedidos conferidos"),
        Coluna("conferido", "Conferido"),
        # M-872 (14/12/2026): o dia em que a Conferência gerou o pagamento dos pedidos conferidos.
        Coluna("financeiro", "Financeiro"),
    ),
)

# Operação › Estoque › aba Produtos de quem só consulta (erp_local/static/product-consulta.js;
# permissão estoque_produtos). Colunas paradas, sem Layout. A Descrição fica sempre.
_ESTOQUE_PRODUTOS = Tabela(
    chave="estoque_produtos",
    tela="estoque_produtos",
    nome="Estoque › Produtos",
    layout=False,
    colunas=(
        Coluna("produto_modelo", "Produto modelo"),
        Coluna("cor", "Cor"),
        Coluna("condicao", "Condição"),
        Coluna("code", "Código"),
        Coluna("estoque", "Estoque"),
        Coluna("fotos", "Fotos"),
    ),
)

# Operação › Pedidos para quem não é administrador (erp_local/static/pedidos2.js: pvColumns, as de
# PV_CONSULTA; routers/pedidos_consulta.py). Cliente, CEP e Total o servidor também deixa de
# mandar (services/pedidos_consulta.lista); a Categoria de venda, as Produtos condições e o Centro
# de custo fechados ele nem calcula. 16/12/2026: os grupos do Monitorar
# (routers/pedido_logistica.GRUPOS, na mesma ordem e com o mesmo nome; lá não se importa daqui por
# causa do ciclo de imports).
MONITORAR_OPCOES: tuple[tuple[str, str], ...] = (
    ("problemas_sem_chamado", "Problemas sem chamado"),
    ("problemas", "Problemas"),
    ("sem_regra", "Sem regra"),
    ("divergencia", "Divergência"),
    ("correios_parado", "Correios parados"),
    ("monitorar", "Monitorar"),
)

_PEDIDOS = Tabela(
    chave="pedidos",
    tela="erp_pedidos",
    nome="Pedidos",
    # M-785 e M-786 (11/12/2026): na ordem dos grupos do Layout da tela (são 6 desde a M-911, de
    # 15/12/2026: Pedido, Estoque, Logística, Envio, Devolução, Problemas). Entrou a Plataforma (só
    # o símbolo, antes da Conta); saíram o Número (o número do sistema antigo) e o Rastreamento,
    # que a tela não tem mais.
    colunas=(
        Coluna("data", "Data"),
        Coluna("cliente", "Cliente", campos=("buyer",)),
        Coluna("cep", "CEP", campos=("cep",)),
        Coluna("plataforma", "Plataforma"),
        Coluna("conta", "Conta"),
        Coluna("situacao", "Situação"),
        Coluna("total", "Total (R$)", campos=("total",)),
        Coluna("produtos", "Descrição"),
        Coluna("sku", "Código"),
        Coluna("qtd", "Quantidade"),
        Coluna("produtos_categoria", "Produtos categoria"),
        # 16/12/2026 (Eduardo: "precisa ter todos corretamente"): as três do cadastro do DaVinci, na
        # ordem do Layout da tela. O dado vem com a lista
        # (services/pedidos_consulta.regras_da_pagina), que não calcula a coluna fechada (por isso
        # sem `campos`). Fora das colunas de trabalho do estoque (COLUNAS_DO_ESTOQUE não muda).
        Coluna("categoria_venda", "Categoria de venda"),
        Coluna("produtos_condicoes", "Produtos condições"),
        Coluna("centro_custo", "Centro de custo"),
        # 10/12/2026: Status na plataforma e Envio (a leitura da Logística) e Chamado entram na
        # consulta para o pessoal do estoque (as colunas de trabalho deles, abaixo).
        Coluna("status", "Status na plataforma"),
        # 16/12/2026 (Eduardo: "não está aparecendo em Logística na hora de colocar no grupo
        # Localização e Monitorar, precisa ter todos"): Localização (a mesma leitura do Status, com
        # a mesma regra) e Monitorar (os grupos da Logística › Monitorar, só os pedidos da cerca).
        Coluna("localizacao", "Localização"),
        # 17/12/2026: a Previsão de entrega fechada também sai da resposta (o filtro e a contagem
        # dela, services/pedidos_consulta.FILTROS_DAS_COLUNAS): o Filtrar dela é de quem a vê.
        Coluna("previsao_entrega", "Previsão de entrega", campos=("previsao_entrega",)),
        # As opções são os grupos da Logística › Monitorar (routers/pedido_logistica.GRUPOS; o
        # teste confere): a opção desligada não vem na rota do Monitorar para a pessoa.
        Coluna("logistica", "Monitorar", opcoes=MONITORAR_OPCOES),
        Coluna("envio", "Envio"),
        # M-817 (12/12/2026): "Corte", o mesmo nome da tela (era "Horário de corte").
        Coluna("corte", "Corte"),
        Coluna("imprimir", "Imprimir etiqueta"),
        Coluna("etiqueta", "Etiqueta"),
        Coluna("tag_envio", "Tag de envio"),
        Coluna("video_envio", "Vídeo envio"),
        Coluna("impressao", "Impressão"),
        # 16/12/2026: a Nota (XML e DANFE da NF produto), só para quem tem Notas fiscais "ver".
        Coluna("nota", "Nota"),
        Coluna("video_devolucao", "Vídeo devolução"),
        # M-836 (13/12/2026, Devolução → Pedidos, parte D): o botão Iniciar da devolução no pedido
        # em Aguardando Devolução (só para quem pode mudar a situação) ou a data da devolução
        # salva. Fica fora das colunas de trabalho do estoque (COLUNAS_DO_ESTOQUE não muda).
        Coluna("devolucao", "Devolução"),
        # 14/12/2026 (Marco: "a parte de reembolso tem que ser incluída pra eles também"): a soma
        # dos reembolsos do pedido, que abre a janela "Reembolsos do pedido". A tela só a mostra a
        # quem tem a subaba Reembolsos (o Reembolso "ver" dos grupos); a soma vem de rota própria
        # (routers/pedido_reembolso.py), na cerca da equipe.
        Coluna("reembolso", "Reembolso"),
        Coluna("chamado", "Chamado"),
    ),
)

TABELAS: tuple[Tabela, ...] = (_CONTAS, _ESTOQUE_MOVIMENTACAO, _ESTOQUE_PRODUTOS, _PEDIDOS)
POR_CHAVE: dict[str, Tabela] = {t.chave: t for t in TABELAS}


def para_a_tela() -> list[dict[str, Any]]:
    """As tabelas como a janela do grupo as desenha (`servidor` = o servidor corta o dado)."""
    return [
        {
            "chave": t.chave,
            "tela": t.tela,
            "nome": t.nome,
            "layout": t.layout,
            "colunas": [
                {
                    "chave": c.chave,
                    "rotulo": c.rotulo,
                    "servidor": bool(c.campos),
                    **(
                        {"opcoes": [{"chave": opcao(c.chave, o), "rotulo": n} for o, n in c.opcoes]}
                        if c.opcoes
                        else {}
                    ),
                }
                for c in t.colunas
            ],
        }
        for t in TABELAS
    ]


def desconhecidas(colunas: Any) -> list[str]:
    """O que não existe (a rota recusa o grupo que trouxer): tabela ou "tabela.coluna"."""
    if not isinstance(colunas, Mapping):
        return []
    sobra: list[str] = []
    for chave, valor in colunas.items():
        tabela = POR_CHAVE.get(str(chave))
        if tabela is None:
            sobra.append(str(chave))
            continue
        ocultas = valor.get("ocultas") if isinstance(valor, Mapping) else None
        for c in ocultas if isinstance(ocultas, list) else []:
            if c not in tabela.todas:
                sobra.append(f"{chave}.{c}")
    return sorted(sobra)


def _uma(tabela: Tabela, valor: Any) -> dict[str, Any]:
    valor = valor if isinstance(valor, Mapping) else {}
    pedidas = valor.get("ocultas")
    pedidas = set(pedidas) if isinstance(pedidas, list) else set()
    return {
        "ocultas": [c for c in tabela.todas if c in pedidas],  # na ordem da tabela
        "sem_layout": tabela.layout and valor.get("sem_layout") is True,
    }


def _telas_abertas(permissoes: Any) -> set[str]:
    if not isinstance(permissoes, Mapping):
        return set()
    return {
        str(tela)
        for tela, p in permissoes.items()
        if isinstance(p, Mapping) and any(p.get(a) is True for a in ("view", "edit", "delete"))
    }


def limpar(colunas: Any, permissoes: Any) -> dict[str, dict[str, Any]]:
    """As colunas de um grupo como ficam gravadas: só as tabelas das telas que ele abre e só o
    que foge do padrão (alguma coluna desligada ou o Layout tirado)."""
    if not isinstance(colunas, Mapping):
        return {}
    abertas = _telas_abertas(permissoes)
    saida: dict[str, dict[str, Any]] = {}
    for tabela in TABELAS:
        if tabela.tela not in abertas or tabela.chave not in colunas:
            continue
        uma = _uma(tabela, colunas[tabela.chave])
        if uma["ocultas"] or uma["sem_layout"]:
            saida[tabela.chave] = uma
    return saida


def resultado(grupos: Iterable[tuple[Any, Any]]) -> dict[str, dict[str, Any]] | None:
    """O `users.colunas_grupo` da pessoa a partir dos (telas, colunas) dos grupos dela.

    Por tabela, contam só os grupos que abrem a tela dela; vale o mais aberto: a coluna some se
    todos a desligam e o Layout sai se todos o tiram. None = nada fechado."""
    pares = [(_telas_abertas(p), limpar(c, p)) for p, c in grupos]
    saida: dict[str, dict[str, Any]] = {}
    for tabela in TABELAS:
        dos_que_abrem = [c.get(tabela.chave) for abertas, c in pares if tabela.tela in abertas]
        if not dos_que_abrem:
            continue
        comuns = set(tabela.todas)
        for uma in dos_que_abrem:
            comuns &= set(uma["ocultas"]) if uma else set()
        sem_layout = all(uma is not None and uma["sem_layout"] for uma in dos_que_abrem)
        if comuns or sem_layout:
            saida[tabela.chave] = {
                "ocultas": [c for c in tabela.todas if c in comuns],
                "sem_layout": sem_layout,
            }
    return saida or None


# 10/12/2026 (Eduardo: o pessoal do Controle de Estoque passa a trabalhar na tela Pedidos,
# "travada em layout"): para o operador de estoque (services/erp_acesso.operador_de_estoque) a
# tabela "pedidos" abre com as colunas de trabalho — as do Controle de Estoque que a tela Pedidos
# já tem — e sem o botão Layout; o que os grupos dele fecham continua fechado (da_pessoa).
# 11/12/2026: travado, a não ser que `erp_acesso.layout_liberado` (a caixinha "A pessoa usa o
# Layout nesta tabela" do grupo que lhe abre Pedidos; sem Pedidos, a chave por pessoa): aí as
# colunas de trabalho são só o começo (`padrao`) e o Layout é dele.
# O Pedido marketplace é fixo na tela. Revisão de 10/12: o Corte (o prazo de envio que
# o Controle de Estoque mostra) entra; Chamado e Vídeo envio saem (o Eduardo: "eles nem usam
# isso"). M-785 e M-786 (11/12/2026): entra a Plataforma (o símbolo saiu da Conta) e saem o
# Número e o Rastreamento, que a tela Pedidos não tem mais.
COLUNAS_DO_ESTOQUE = (
    "data",
    "cliente",
    "plataforma",
    "conta",
    "situacao",
    "produtos",
    "sku",
    "qtd",
    "status",
    "previsao_entrega",
    "envio",
    "corte",
    "imprimir",
    "etiqueta",
    "tag_envio",
    "impressao",
)


def _travada_do_estoque() -> dict[str, Any]:
    return {
        "ocultas": [c for c in _PEDIDOS.chaves if c not in COLUNAS_DO_ESTOQUE],
        "sem_layout": True,
    }


def da_pessoa(user: User | None) -> dict[str, dict[str, Any]]:
    """O que o /me manda para a tela: por tabela, as colunas desligadas e se o Layout saiu.
    Administrador (e quem não tem nada fechado): vazio. O operador de estoque travado (sem o
    `erp_acesso.layout_liberado`): a "pedidos" nas colunas do Controle de Estoque, SOMADA ao que os
    grupos dele fecham (uma coluna que o grupo fecha continua fechada, também no que o servidor
    manda: campos_cortados), sem Layout e com as três situações. O liberado: só o que os grupos
    fecham, com o Layout e `padrao` (as colunas de trabalho, para começar)."""
    saida = _dos_grupos(user)
    if user is not None and user.role != UserRole.ADMIN:
        from app.services import erp_acesso

        if erp_acesso.operador_de_estoque(user) and erp_acesso.layout_liberado(user):
            # 11/12/2026: o Layout liberado (erp_acesso.layout_liberado: a caixinha do grupo que
            # abre Pedidos para a pessoa; sem Pedidos, a chave solta dela). A tabela fica como a
            # de quem consulta (só o que os grupos fecham); `padrao` = as colunas que a tela marca
            # enquanto a pessoa não escolhe as dela no Layout.
            do_grupo = dict(saida.get(_PEDIDOS.chave) or {"ocultas": [], "sem_layout": False})
            fechadas = set(do_grupo["ocultas"])
            do_grupo["padrao"] = [c for c in COLUNAS_DO_ESTOQUE if c not in fechadas]
            saida[_PEDIDOS.chave] = do_grupo
        elif erp_acesso.operador_de_estoque(user):
            travada = _travada_do_estoque()
            do_grupo = (saida.get(_PEDIDOS.chave) or {}).get("ocultas") or ()
            fechadas = set(travada["ocultas"]) | set(do_grupo)
            saida[_PEDIDOS.chave] = {
                "ocultas": [c for c in _PEDIDOS.todas if c in fechadas],
                "sem_layout": True,
                # 11/12/2026: as situações que ele lê (erp_acesso.SITUACOES_DO_ARMAZEM; o servidor
                # já cerca a lista nelas). Com elas a tela abre sem o filtro Situação de fábrica
                # (só Em aberto): as três de uma vez.
                "situacoes": list(erp_acesso.SITUACOES_DO_ARMAZEM),
            }
    return saida


def _dos_grupos(user: User | None) -> dict[str, dict[str, Any]]:
    """Só o que os grupos da pessoa fecham (users.colunas_grupo)."""
    if user is None or user.role == UserRole.ADMIN:
        return {}
    guardado = user.colunas_grupo
    if not isinstance(guardado, Mapping):
        return {}
    saida: dict[str, dict[str, Any]] = {}
    for tabela in TABELAS:
        if tabela.chave in guardado:
            uma = _uma(tabela, guardado[tabela.chave])
            if uma["ocultas"] or uma["sem_layout"]:
                saida[tabela.chave] = uma
    return saida


def ocultas(user: User | None, tabela: str) -> frozenset[str]:
    """As colunas da tabela desligadas para a pessoa."""
    return frozenset(da_pessoa(user).get(tabela, {}).get("ocultas", ()))


def opcoes_fechadas(user: User | None, tabela: str, coluna: str) -> frozenset[str]:
    """16/12/2026: as opções do Filtrar da coluna que os grupos da pessoa desligam (sem o prefixo
    "coluna:")."""
    prefixo = opcao(coluna, "")
    return frozenset(c[len(prefixo) :] for c in ocultas(user, tabela) if c.startswith(prefixo))


def campos_cortados(user: User | None, tabela: str) -> frozenset[str]:
    """Os campos da resposta que a pessoa não recebe nesta tabela."""
    fechadas = ocultas(user, tabela)
    if not fechadas:
        return frozenset()
    return frozenset(
        campo for c in POR_CHAVE[tabela].colunas if c.chave in fechadas for campo in c.campos
    )


# Uma mesma coluna dos grupos pode reunir mais de um campo na separação de pedidos.
_PEDIDOS_OPERACIONAIS = {
    "data": ("data", "data_pedido", "data_envio"),
    "cliente": ("cliente",),
    "situacao": ("status",),
    "conta": ("loja",),
    "corte": ("ship_deadline", "ship_deadline_agenda"),
    "produtos": ("produto",),
    "sku": ("sku",),
    "qtd": ("quantidade",),
    "tag_envio": ("tag",),
    "imprimir": ("etiqueta_disponivel", "etiqueta_restrita", "nf_caixa", "estoque_compartilhado"),
    "etiqueta": ("etiqueta_em",),
    "impressao": ("etiqueta_impressa_em", "previsao_impressa_em"),
    "video_envio": ("video", "pede_video"),
}


def sem_layout_dos_grupos(user: User | None, tabela: str) -> bool:
    return bool(_dos_grupos(user).get(tabela, {}).get("sem_layout", False))


def campos_fechados_na_operacao(user: User) -> frozenset[str]:
    # Só os grupos: a trava do operador de estoque (da_pessoa) é da tela Pedidos e não corta o
    # Controle de Estoque nem a PedidosEstoque (o número do pedido, a etiqueta e o corte de lá).
    fechadas = _dos_grupos(user).get("pedidos", {}).get("ocultas", ())
    return frozenset(
        campo for coluna in fechadas for campo in _PEDIDOS_OPERACIONAIS.get(coluna, ())
    )


def cortar(saida: Any, campos: frozenset[str]) -> Any:
    """Apaga da resposta (um schema do pydantic) os campos cortados: o booleano vira False, o
    resto vira None. Devolve a própria resposta."""
    for campo in campos:
        atual = getattr(saida, campo, None)
        setattr(saida, campo, False if isinstance(atual, bool) else None)
    return saida
