from typing import Literal, get_args

from pydantic import BaseModel, RootModel, model_validator

Resource = Literal[
    "produtos",
    "anuncios",
    # Estoque › aba Produtos só para consultar (05/12/2026, o dono: "se não estiver lá na
    # tabela de permissão (...) já crie"): produtos, kits, fotos e o estoque de cada tag de envio,
    # só das tags de estoque da pessoa. 11/12/2026 (dono, para o pessoal de vendas): a caixinha
    # vale inteira. `view` = a lista (sem Custo) e a página do produto só para olhar, com o Custo
    # só para ler; `edit` = também altera, na página, Descrição, Cor, Produto modelo, Garantia,
    # EAN e as medidas e o peso Reais; `delete` = nada a mais (excluir produto é só do
    # administrador). Lida em services/erp_acesso.ve_produtos e produtos_edita e em
    # routers/estoque_consulta.py; mesmo nome no useCan.ts.
    "estoque_produtos",
    # Estoque › aba Gerente (Eduardo 12/12/2026: "Em estoque é pro pessoal ver só movimentação"):
    # a caixinha do cadastro de grupos que dá a aba Gerente (Tarefas e Resumo do Estoque) a quem
    # não é administrador e já abre o Estoque (a Movimentação ou a Produtos, com tag). Desligada,
    # a pessoa não vê a aba nem lê as rotas do Gerente do Estoque (403). Só o `view` vale: incluir,
    # editar e excluir tarefa continuam só do administrador; o administrador liberado vê sempre.
    # Lida em services/gerentes.ve_o_gerente_do_estoque; mesmo nome no useCan.ts.
    # M-823 (Eduardo 12/12/2026): o Gerente é só do administrador; a caixinha não abre mais nada e
    # saiu do cadastro de grupos (useCan.ts, RESOURCE_GROUPS). A chave fica aceita e o que está
    # gravado fica.
    "estoque_gerente",
    # Marketing — dashboards de Ads (ML/Shopee) e aba Criativos (briefing
    # + arquivos + aprovação → MEGA). Mesmos nomes usados no useCan e nos
    # require_permission dos routers marketing.py / marketing_creatives.py.
    "marketing",
    "marketing_criativos",
    # Marketing › só a aba Lives (03/12/2026, Eduardo: "faz uma regra que eles só
    # veem a aba Lives em Marketing, as outras não" — londres e marrocos cadastram
    # as lives da equipe). view = ver a lista e as gravações; edit = cadastrar,
    # corrigir, regravar e apagar live. Quem já tem `marketing_criativos` continua
    # com a aba (routers/marketing_lives.py aceita os dois). Mesmo nome no useCan.ts.
    "marketing_lives",
    "tabela_precos",
    "tabela_precos_contas",
    "tabela_precos_produtos",
    # Tabela de Preços › Tarefas (M-218, 01/12/2026): só `view` vale — vê todas as
    # tarefas do departamento, sem a cerca de equipe da Contas. Criar, editar e
    # excluir são só de administrador, conferido na rota
    # (routers/pricing_tarefas.py). A migration 0542 deu o view a quem já via a
    # Tabela de Preços. Mesmo nome no useCan.ts. M-823 (12/12/2026): o Gerente da Vendas é só do
    # administrador; a caixinha não abre mais nada e saiu do cadastro de grupos (a chave e o que está
    # gravado ficam).
    "tabela_precos_tarefas",
    "tabela_precos_concorrencia",
    # Solta a cerca de EQUIPE só dentro da Tabela de Preços (Eduardo, 10/09:
    # o israel é da equipe 2 e precisa ver todas as contas ali, e só ali).
    # Lida em routers/pricing.py:_escopo_precos; as outras abas seguem
    # cercadas por sales_teams.
    "tabela_precos_todas_contas",
    "margem",
    "conciliacao",
    "faturamento",
    "controle_estoque",
    # Operação › Pedidos (a tela de pedidos do ERP) para quem não é administrador (09/12/2026,
    # Marco: os grupos de Cadastros › Usuários grupos; "pedidos também poderá ver"): só consulta,
    # com a cerca do Controle de Estoque › Pedidos (as tags de estoque da pessoa e as lojas da
    # equipe dela) e as colunas que o grupo deixa. Só o `view` vale. Lida em
    # services/erp_acesso.ve_pedidos e routers/pedidos_consulta.py; mesmo nome no useCan.ts.
    "erp_pedidos",
    # Pedidos › Manutenção (M-1015, 17/12/2026; dono: "quando desmarco a flag manutenção, desmarca
    # de pedidos. corrigir."): a subaba tem a caixinha dela; antes ia junto com `erp_pedidos`.
    # view = lê a lista (custo e valor), com a cerca do Pedidos de consulta (as tags de estoque e
    # as lojas da equipe; os centros de custo da pessoa não cortam a lista); quem tem só ela entra
    # na tela Pedidos e vê só esta subaba. view + edit (ou delete) = o botão "Manutenção" da página
    # do produto no Estoque › Produtos dos grupos (este, só nas tags e nos centros da pessoa).
    # Gravar Técnico, Serviço e Finalizar segue só do Pedidos inteiro. Lida em
    # services/erp_acesso.ve_manutencao e manda_do_estoque; mesmo nome no useCan.ts. A migração
    # 0687 copiou o `erp_pedidos` de cada grupo e de cada pessoa para cá.
    "pedidos_manutencao",
    # Melhor Envio (13/12/2026, Eduardo): a etiqueta do envio próprio, no painel do Envio da tela
    # Pedidos. `melhor_envio` view = vê o envio no painel; edit = preenche, cota, autoriza
    # (dentro do frete projetado), põe no carrinho, gera, imprime e busca o rastreio; delete =
    # cancela o envio. `melhor_envio_comprar` edit = compra a etiqueta (GASTA o saldo do Melhor
    # Envio). Administrador sempre pode; autorizar fora do projetado é só dele. Lidas em
    # routers/melhor_envio_envios.py e no static/nivel.js do ERP; mesmos nomes no useCan.ts.
    "melhor_envio",
    "melhor_envio_comprar",
    "devolucoes",
    # Devoluções › mover o pedido entre os painéis Devoluções e Fraude
    # (Cairo, 10/11/2026: a equipe ficava passando pedido de um painel pro
    # outro). Só `edit` vale; admin sempre pode. Quem tem só `devolucoes`
    # continua editando a linha, mas não muda o painel. Lida em
    # routers/devolutions.py:patch_acompanhamento_rastreio; mesmo nome no
    # useCan.ts.
    "devolucoes_mover",
    # Devoluções › Resolver e reabrir no painel novo (Vinicius, 16/11/2026:
    # "somente adm e o Cairo consegue clicar em resolver uma devolução"). Só
    # `edit` vale; admin sempre pode. Lida em routers/devolucoes_painel.py
    # (_pode_resolver); mesmo nome no useCan.ts.
    "devolucoes_resolver",
    "reembolso",
    # Logística — casos de pós-venda a acompanhar + aba Status. Sugestão de
    # status Bling a partir da assinatura de status do Meli.
    "logistica",
    # Notas Fiscais — consulta/export de NF-e das contas bling_notas. Desde
    # 17/11/2026 a tela é a aba Notas fiscais da Logística (XML e PDF da DANFE).
    "notas_fiscais",
    # Chamados — aba de Pós-venda que centraliza os chamados abertos nas
    # plataformas (origem Margem/Logística/Devolução), com histórico,
    # réplica manual/automática e alterar status Bling.
    "chamados",
    # Chamados › IA de Chamado (Eduardo, 16/12/2026: "quero mexer em chamados, mas não quero que
    # ninguém veja IA de Chamado"): a subaba tem a caixinha dela; antes ia junto com `chamados`.
    # view = abre; edit = liga, desliga e muda as regras. Sem ela, só o administrador. O ✓/✗ da
    # decisão dentro da conversa do chamado segue `chamados`. Mesmo nome no useCan.ts.
    "chamados_ia",
    # Garantias (07/10/2026) — Painel de Garantia Uranyx, em Pós-venda. As
    # três permissões do documento não cabem num recurso só (a cascata
    # delete→edit→view): `garantias` view = Consultar e edit = Cadastrar;
    # `garantias_atendimento` edit = Registrar atendimento ("Vincular à
    # garantia" no Comunicador); `garantias_cpf` view = ver o CPF completo no
    # detalhe (a lista é sempre mascarada). Mesmos nomes no useCan.ts.
    "garantias",
    "garantias_atendimento",
    "garantias_cpf",
    # Atendimento › aba E-mail só para VER (04/11/2026): `acesso.ve_aba_email`.
    # Mesmo nome no useCan.ts.
    "atendimento_email_aba",
    # Atendimento (25/09/2026) — caixa única das conversas de Shopee, ML,
    # TikTok e Amazon, com rascunho da IA. view lê a fila; edit responde e
    # mexe no manual/respostas prontas; delete apaga regra/modelo. Mesmo
    # nome no useCan.ts. SÓ ADMIN por enquanto (30/09/2026): o router exige
    # admin (SO_ADMIN em routers/atendimento.py) e o recurso saiu da tela de
    # Permissões; fica aqui para o JSON salvo validar e para quando abrir.
    "atendimento",
    # Atendimento › aba E-mail (28/10/2026): a aba é só de admin desde 27/10;
    # o Eduardo: "bote o user marrocos no davinci pra poder ver tambem a aba de
    # emails". Só `view` vale: quem tem vê a aba E-mail inteira (as listas de
    # todas as lojas, os chamados dos sites, a saúde das caixas) SEM virar
    # admin. Mexer (responder, vincular, configurar caixa) continua de quem
    # mexe no /atendimento (`acesso.pode_mexer`). Lida em
    # services/atendimento/acesso.py:ve_aba_email; mesmo nome no useCan.ts.
    # 28/10/2026: `edit` (junto com o view) = RESPONDER o e-mail recebido nas
    # caixas que a pessoa vê (`acesso.responde_email`), sem virar admin.
    "atendimento_email",
    # Exceção explícita de leitura da Central. Não reativa concessões antigas
    # nem permite enviar/configurar; cada caixa mantém sua lista de leitores.
    "atendimento_email_leitura",
    # Operação nas caixas já autorizadas; edit envia, delete permite lixeira local.
    "atendimento_email_operacao",
    # Atendimento › Sites (01/12/2026, o dono: o "cairo sa", que não é admin,
    # precisa da área Sites): `view` = vê o CHAT do carrinho dos sites e os
    # e-mails/chamados dos 4 sites só nas caixas SAC e Laudo — NUNCA a Admin (tem
    # e-mail interno: renovação, avisos de API); `edit` = responde o SAC/Laudo dos
    # sites. Admin continua vendo tudo. Lida em services/atendimento/acesso.py
    # (`ve_sites`, `responde_sites`) e no escopo (`escopo_do_atendimento`);
    # mesmo nome no useCan.ts.
    "atendimento_sites",
    # As subabas do Atendimento pelo grupo (Prévia 167: M-959 e M-962). Caixa e Métricas: `view` abre.
    # Redes sociais: `view` = Direct e comentários. Zap: `view` = todos os números do Zap (M-981),
    # `edit` = responde. Mesmos nomes no useCan.ts; nenhuma tira a pessoa do operador de
    # estoque (services/atendimento/acesso.py:SO_DE_ESTOQUE).
    "atendimento_caixa",
    "atendimento_metricas",
    "atendimento_redes",
    "atendimento_zap",
    # Legacy single-bucket — no longer used by any route after the
    # financeiro_* split below, but kept in the literal so stored
    # permissions JSON containing the old key still validates.
    "financeiro",
    # Per-planilha financeiro grants. Each backs a sidebar entry and
    # a path-prefix in apps/api/app/routers/financeiro.py.
    "financeiro_consorcio",
    "financeiro_suprimentos",
    "financeiro_simulacao",
    "financeiro_dnp",
    # Financeiro › Contas › Pagar e Receber pelos grupos (M-973, Prévia 172, dono 16/12/2026: "Tudo
    # liberado"). Quem tem a caixinha faz na aba o que o administrador faz: view = vê a lista (com o
    # PIX e a conta do fornecedor na Pagar); edit = inclui, edita e marca/desfaz o Pago; delete =
    # exclui. A IA do Gerentão continua sem PIX e com o Pago bloqueado. Lidas em
    # services/contas_acesso.py (routers/financeiro_contas.py, financeiro_agentes.py,
    # centros_custo.py e o aviso de vencimento do worker); mesmos nomes no useCan.ts.
    # Não é "financeiro_contas": esse é o nome da área do Gerente (services/gerentes.py).
    "financeiro_pagar",
    "financeiro_receber",
    # Financeiro › Celulares só para VER a lista (M-975, Prévia 172, dono 16/12/2026). Só o `view`
    # vale: abrir, cadastrar, editar e encerrar continuam só do dono e do admin de confiança
    # (celulares/acesso.py). Quem só vê não recebe chave, portas nem nada da configuração. Mesmo
    # nome no useCan.ts.
    "celulares",
    # Cadastros › Imobilizado (06/10/2026): bens da empresa. view = vê todos
    # (Gestor); edit = cadastra, edita e transfere; delete = dá baixa
    # (Administrador de patrimônio). Sem view a pessoa vê só os itens de que é
    # responsável. Mesmo nome no useCan.ts.
    "imobilizado",
    # Legacy — Valuation virou admin-only (require_admin no router), o
    # resource não é mais usado em runtime. Mantido aqui pra JSONB salvo
    # antes da mudança não falhar na validação (mesmo precedente do
    # "financeiro" legacy acima).
    "financeiro_valuation",
    # Importação module — controle de pedidos de importação (malas/China)
    "importacao",
    "sincronizacoes",
    "sync_logs",
    "integracoes",
    "alertas",
    "empresa",
    "cadastro",
    "lojas_info",
    # NF automáticas — cadastros (Faturador/Etiqueta/Impressão) e painel de
    # faturamento por etapa. Antes admin-only; viraram recursos concedíveis.
    "nf_faturador",
    "nf_faturamento",
    # NF Faturador › Emissão de Serviço (28/09/2026): NFS-e Nacional de
    # intermediação pelo Emissor Nacional. Emitir/conferir = edit, cancelar =
    # delete. Mesmo nome no useCan.ts.
    "emissao_servico",
    "segmentos",
    # Cadastros › Marcas e Redes Sociais (15/09/2026): marcas da operação
    # (INPI, domínio, login) e as contas por plataforma — que mais tarde
    # recebem a auto-postagem de vídeos. Mesmos nomes no useCan.ts.
    "marcas",
    "redes_sociais",
    # Cadastros › E-mails: padrões de e-mail por marca e canal (logo,
    # assinatura, prévia e envio de teste).
    "email_padroes",
    # Cadastros › Produtos (M-29, 24/11/2026): a lista de categorias e tags de
    # envio (Tipo | Nome). Só `view` vale (abre a aba); criar, editar e excluir
    # são só de administrador no servidor (routers/produto_cadastros.py).
    # Mesmo nome no useCan.ts.
    "cadastro_produtos",
    # Cadastros › Atendimento › Contas (Prévia 176, 17/12/2026, dono: "Caixinha
    # própria"): só `view` vale (abre a aba). Ligar o agente e os ajustes da
    # caixa seguem só do administrador que mexe (routers/atendimento.py,
    # _so_admin); GET /api/atendimento/canais segue do Atendimento. Nasce
    # desmarcada em todos os grupos (sem migração). Mesmo nome no useCan.ts.
    "cadastro_atendimento",
    # Ouvidoria › Robôs (21/09/2026): catálogo dos robôs (modo, última
    # rodada, quem avisa) + ocorrências que eles abriram. Grupo próprio no
    # menu, entre Cadastros e Admin — mesmo nome no useCan.ts.
    "ouvidoria",
    # Denúncia (30/09/2026): Anúncios, Denúncias e Casos da fiscalização da
    # marca — cópia que o Mac mini da Makisa manda. Só leitura (view); item
    # dentro da Ouvidoria no menu. Mesmo nome no useCan.ts.
    "denuncia",
    "usuarios",
    # Cadastros › Usuários › Histórico (M-966): só `view` vale. Mesmo nome no useCan.ts.
    "usuarios_historico",
    # Sistema › Mudanças só para VER (18/12/2026, Eduardo: "em mudanças libere para o usuario
    # harry conseguir ver tbm"): só o `view` vale — a lista e o detalhe dos pedidos, sem Aprovar,
    # Recusar nem Cancelar (esses seguem só dos aprovadores, `sistema_mudanca_aprovador`). Lida
    # À MÃO, também para administrador (services/sistema_mudancas.so_ve; nunca require_permission,
    # que deixa todo administrador passar). Quem não é administrador ganha pelo grupo; o
    # administrador, pela janela dele em Cadastros › Usuários, que só os aprovadores mudam
    # (PUT /api/sistema-mudancas/quem-ve/{id}). Nasce desmarcada para todos (sem migração).
    # Mesmo nome no useCan.ts.
    "sistema_mudancas",
    "permissoes",
    "configuracoes",
]
RESOURCES: tuple[str, ...] = get_args(Resource)

Action = Literal["view", "edit", "delete"]


class ResourcePerm(BaseModel):
    view: bool = False
    edit: bool = False
    delete: bool = False

    @model_validator(mode="after")
    def cascade(self) -> "ResourcePerm":
        if self.delete:
            self.edit = True
            self.view = True
        elif self.edit:
            self.view = True
        return self


class Permissions(RootModel[dict[Resource, ResourcePerm]]):
    @model_validator(mode="after")
    def fill_defaults(self) -> "Permissions":
        current = self.root or {}
        self.root = {r: current.get(r, ResourcePerm()) for r in RESOURCES}
        return self

    def to_jsonb(self) -> dict:
        return {r: p.model_dump() for r, p in self.root.items()}

    @classmethod
    def from_jsonb(cls, data: dict | None) -> "Permissions":
        return cls.model_validate(data or {})
