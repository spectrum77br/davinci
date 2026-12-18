import { computed } from 'vue'

export type Resource =
  | 'produtos'
  | 'anuncios'
  | 'estoque_produtos'
  | 'estoque_gerente'
  | 'erp_pedidos'
  | 'pedidos_manutencao'
  | 'melhor_envio'
  | 'melhor_envio_comprar'
  | 'marketing'
  | 'marketing_criativos'
  | 'marketing_lives'
  | 'tabela_precos'
  | 'tabela_precos_contas'
  | 'tabela_precos_produtos'
  | 'tabela_precos_tarefas'
  | 'tabela_precos_concorrencia'
  | 'tabela_precos_todas_contas'
  | 'margem'
  | 'conciliacao'
  | 'faturamento'
  | 'controle_estoque'
  | 'financeiro_consorcio'
  | 'financeiro_pagar'
  | 'financeiro_receber'
  | 'celulares'
  | 'financeiro_suprimentos'
  | 'imobilizado'
  | 'importacao'
  | 'devolucoes'
  | 'devolucoes_mover'
  | 'devolucoes_resolver'
  | 'reembolso'
  | 'logistica'
  | 'notas_fiscais'
  | 'chamados'
  | 'chamados_ia'
  | 'garantias'
  | 'garantias_atendimento'
  | 'garantias_cpf'
  | 'atendimento'
  | 'atendimento_email'
  | 'atendimento_email_aba'
  | 'atendimento_email_leitura'
  | 'atendimento_email_operacao'
  | 'atendimento_sites'
  | 'atendimento_caixa'
  | 'atendimento_metricas'
  | 'atendimento_redes'
  | 'atendimento_zap'
  | 'sincronizacoes'
  | 'sync_logs'
  | 'integracoes'
  | 'alertas'
  | 'empresa'
  | 'cadastro'
  | 'lojas_info'
  | 'nf_faturador'
  | 'nf_faturamento'
  | 'emissao_servico'
  | 'segmentos'
  | 'marcas'
  | 'redes_sociais'
  | 'email_padroes'
  | 'cadastro_produtos'
  | 'cadastro_atendimento'
  | 'ouvidoria'
  | 'denuncia'
  | 'usuarios'
  | 'usuarios_historico'
  | 'permissoes'
  | 'configuracoes'
  | 'sistema_mudancas'

export type Action = 'view' | 'edit' | 'delete'

export type ResourceGroup = {
  label: string
  resources: Resource[]
}

// Ordem e agrupamento ESPELHAM a barra lateral (components/AppSidebar.vue):
// Operação → Pós-venda → Financeiro → Suprimentos → Cadastros → Ouvidoria →
// Admin. Manter os dois em sincronia pra a tela de Permissões refletir o menu.
// (Sistema sumiu daqui em 17/11/2026: Integrações foi para Cadastros, e o que
// sobrou no menu, a Auditoria de pedidos, é só do dono, sem permissão.)
export const RESOURCE_GROUPS: ResourceGroup[] = [
  {
    label: 'Operação',
    resources: [
      'produtos',
      'anuncios',
      // Estoque › aba Produtos só para consultar (05/12/2026): só o view vale, e só nas tags de
      // estoque da pessoa. Mesmo nome em apps/api/app/schemas/permissions.py.
      'estoque_produtos',
      // M-823 (Eduardo 12/12/2026: o Gerente é só do administrador): saíram daqui as caixinhas que só abriam o
      // Gerente — 'estoque_gerente' ("Estoque — aba Gerente", de 12/12) e 'tabela_precos_tarefas' ("Vendas —
      // Tarefas") —, porque não abrem mais nada ("caixinha que a tela mostra e o código ignora é defeito"). O tipo e o
      // rótulo ficam, e o que está gravado nos grupos e nas pessoas também (o cadastro de grupos devolve as telas do
      // servidor como vieram: nada se perde ao gravar). Como a 'atendimento', fora desta lista.
      // Operação › Pedidos só para consultar (09/12/2026, Marco): só o view vale, para quem não é
      // administrador e tem tag de estoque; a pessoa vê os pedidos das suas tags e das lojas da
      // sua equipe. Mesmo nome em apps/api/app/schemas/permissions.py.
      'erp_pedidos',
      // Pedidos › Manutenção (M-1015, 17/12/2026; dono: "quando desmarco a flag manutenção, desmarca de pedidos.
      // corrigir."): a caixinha da subaba, separada da Pedidos. Mesmo nome em apps/api/app/schemas/permissions.py.
      'pedidos_manutencao',
      // Melhor Envio no painel do Envio da tela Pedidos (13 e 14/12/2026, Eduardo): a etiqueta do envio próprio. Mesmos
      // nomes em apps/api/app/schemas/permissions.py; o servidor confere em routers/melhor_envio_envios.py.
      'melhor_envio',
      'melhor_envio_comprar',
      'marketing',
      'marketing_criativos',
      // Só a aba Lives do Marketing (03/12/2026): quem tem só esta vê e cadastra
      // lives sem ver Criativos/Roteiros/Desempenho. Mesmo nome em
      // apps/api/app/schemas/permissions.py.
      'marketing_lives',
      'tabela_precos',
      'tabela_precos_contas',
      'tabela_precos_produtos',
      'tabela_precos_concorrencia',
      'tabela_precos_todas_contas',
      'faturamento',
      'controle_estoque',
    ],
  },
  {
    label: 'Pós-venda',
    // Atendimento (25/09/2026): caixa única das conversas das lojas com a
    // sugestão da IA. view = ler a fila; edit = responder, mexer no modo da
    // loja, no manual e nas respostas prontas; delete = apagar regra/resposta.
    // FASE DE OBSERVAÇÃO (SO_ADMIN em apps/api/app/routers/atendimento.py):
    // fica FORA desta lista. Desde 07/10/2026 toda pessoa ativa VÊ (só
    // leitura, com "Sugerir" e 👍/👎) e só ATENDIMENTO_USUARIOS mexe — quem
    // vê e quem mexe vêm do /me (`atendimento`, `atendimento_mexe`), não do
    // JSON de permissões, que ninguém tem: pôr o recurso de volta aqui agora
    // tiraria a caixa de quem acabou de ganhá-la, ou mostraria caixinhas que
    // não mudam nada. O tipo e o rótulo continuam; quando a fase acabar,
    // 'atendimento' volta para o fim desta lista.
    // Garantias (07/10/2026) — Painel de Garantia Uranyx. As três permissões
    // do documento (§6) não cabem num recurso só (a cascata delete→edit→view):
    // `garantias` view = Consultar e edit = Cadastrar; `garantias_atendimento`
    // edit = Registrar atendimento ("Vincular à garantia" no /atendimento);
    // `garantias_cpf` view = ver o CPF completo no detalhe. Mesmos nomes em
    // apps/api/app/schemas/permissions.py.
    // A permissão da aba abre as Filas; a leitura da Central exige a concessão
    // específica e o escopo de caixas autorizado pelo servidor. O recurso
    // legado `atendimento_email` continua sem conceder acesso à aba.
    resources: [
      // `devolucoes_mover` (10/11/2026): só o edit vale — muda o painel do
      // pedido (Devoluções ↔ Fraude). Admin sempre pode. `devolucoes_resolver`
      // (16/11/2026): idem pro Resolver/reabrir do painel novo.
      // `notas_fiscais` (17/11/2026) abre a aba Notas fiscais da Logística:
      // fica logo depois de `logistica`, como no menu.
      'devolucoes', 'devolucoes_mover', 'devolucoes_resolver', 'reembolso', 'logistica', 'notas_fiscais', 'chamados', 'chamados_ia',
      'garantias', 'garantias_atendimento', 'garantias_cpf',
      'atendimento_email', 'atendimento_email_aba', 'atendimento_email_leitura', 'atendimento_email_operacao',
      // Atendimento › Sites (01/12/2026, o dono: o "cairo sa" não é admin e
      // precisa da área Sites): view = vê o chat do carrinho e o SAC/Laudo dos
      // sites (a caixa Admin nunca); edit = responde o SAC/Laudo. Mesmo nome em
      // apps/api/app/schemas/permissions.py.
      'atendimento_sites', 'atendimento_caixa', 'atendimento_metricas', 'atendimento_redes', 'atendimento_zap',
    ],
  },
  {
    // Financeiro = Consórcio, Conciliação e Margem (na tela de Permissões). Valuation é
    // admin-only — não aparece aqui. Certificações e Importação são do
    // ciclo de compra/importação e foram pra Suprimentos (menu).
    // 15/12/2026 (Eduardo): a Conciliação veio de Operação, como no menu, com a Margem (uma aba dela).
    // M-973/M-975 (Prévia 172, 16/12/2026): Contas › Pagar e Receber (o que o administrador faz na aba: "Tudo
    // liberado") e Celulares só para ver a lista. Mesmos nomes em apps/api/app/schemas/permissions.py.
    label: 'Financeiro',
    resources: ['financeiro_consorcio', 'financeiro_pagar', 'financeiro_receber', 'conciliacao', 'margem', 'celulares'],
  },
  {
    // Suprimentos = ciclo de compra/importação. `financeiro_suprimentos` é a
    // tela "Certificações" (aba da Importação; desde 05/11/2026 fora do menu,
    // a rota /financeiro/suprimentos segue abrindo). Simulação e DNP saíram.
    label: 'Suprimentos',
    resources: [
      'financeiro_suprimentos',
      'importacao',
    ],
  },
  {
    label: 'Cadastros',
    resources: [
      'empresa', 'cadastro', 'lojas_info', 'nf_faturador', 'nf_faturamento',
      // Emissão de Serviço (28/09/2026): NFS-e pela NFE.io, aba de Cadastros (ao lado de Empresas).
      'emissao_servico', 'segmentos',
      // Marcas e Redes Sociais (15/09/2026) — abas novas do grupo Cadastros.
      'marcas', 'redes_sociais', 'email_padroes',
      // Imobilizado (06/10/2026): bens da empresa. view = vê todos (Gestor);
      // edit = cadastra/edita/transfere; delete = dá baixa (Administrador de
      // patrimônio). Sem view a pessoa vê só os itens dela.
      'imobilizado',
      // Integrações (17/11/2026, antes no grupo Sistema): a aba Integrações de
      // Cadastros, com Sincronizações e Alertas dentro. Sync Logs não está no
      // menu (só /sync-logs), mas é da mesma família.
      'integracoes', 'sincronizacoes', 'alertas', 'sync_logs',
      // Produtos (M-29, 24/11/2026): a aba de categorias e tags de envio. Só o
      // view vale; criar, editar e excluir são só de administrador.
      'cadastro_produtos',
      // Cadastros › Atendimento › Contas (Prévia 176, 17/12/2026, dono: "Caixinha própria"): só o view vale (abre a
      // aba); ligar o agente e os ajustes da caixa seguem só do administrador. Nasce desmarcada em todos os grupos.
      // Mesmo nome em apps/api/app/schemas/permissions.py.
      'cadastro_atendimento',
    ],
  },
  {
    // Ouvidoria (21/09/2026) = os robôs de vigilância (Vigia de importação…)
    // e o que eles encontraram. Vinicius: por último no menu, logo acima de
    // Admin. Um recurso só cobre a página inteira (Robôs + Ocorrências):
    // view = olhar; edit = ligar/desligar robô, rodar agora, tratar/ignorar.
    label: 'Ouvidoria',
    // Denúncia (30/09/2026): Anúncios, Denúncias, Casos (+ Jurídico, que pede
    // também Chamados) — item dentro da Ouvidoria. Só leitura.
    resources: ['ouvidoria', 'denuncia'],
  },
  {
    label: 'Admin',
    resources: ['usuarios', 'usuarios_historico', 'permissoes', 'configuracoes'],
  },
  {
    // Sistema › Mudanças só para ver (18/12/2026, Eduardo: "em mudanças libere para o usuario harry conseguir ver
    // tbm"). No menu, a Mudanças fica na seção Retirar (a do administrador) e, para quem não é administrador e tem a
    // caixinha, no fim. A tela NÃO lê esta caixinha pelo useCan (que deixa todo administrador passar): lê o
    // `mudancas_ver` do /me, que o servidor calcula também para o administrador. Mesmo nome em
    // apps/api/app/schemas/permissions.py.
    label: 'Retirar',
    resources: ['sistema_mudancas'],
  },
]

export const RESOURCES: Resource[] = RESOURCE_GROUPS.flatMap((g) => g.resources)

export const ACTIONS: Action[] = ['view', 'edit', 'delete']

export const RESOURCE_LABELS: Record<Resource, string> = {
  produtos: 'Produtos',
  anuncios: 'Anúncios (desde 13/11/2026 é a aba Anúncios de Produtos)',
  // 11/12/2026 (dono, para o pessoal de vendas): a caixinha vale inteira — o texto diz o que o servidor faz com
  // cada uma (services/erp_acesso.ve_produtos e produtos_edita; routers/estoque_consulta.py). Excluir não libera
  // nada a mais (excluir produto continua só do administrador).
  estoque_produtos:
    'Estoque — aba Produtos (Ver: a lista e a página do produto só para olhar, com o Custo · Editar: altera Descrição, Cor, Produto modelo, Garantia, EAN, medidas e peso · Excluir: nada a mais · só nas tags de estoque da pessoa)',
  // Eduardo 12/12/2026 ("Em estoque é pro pessoal ver só movimentação ... É pra aparecer só movimentação em estoque
  // pra eles"): o texto diz o que o servidor faz com cada caixinha (services/gerentes.ve_o_gerente_do_estoque). Ver dá
  // a aba Gerente (Tarefas e Resumo do Estoque) a quem já abre o Estoque; sem ela, o Estoque abre direto na
  // Movimentação (ou na 1ª aba que a pessoa tem). Editar e Excluir ninguém lê: incluir, editar e excluir tarefa é só
  // do administrador, que vê o Gerente sempre.
  // M-823 (12/12/2026): a caixinha saiu do cadastro de grupos (o Gerente é só do administrador); o rótulo fica para o
  // "deixa de ter" de quem ainda a tem gravada.
  estoque_gerente: 'Estoque — aba Gerente (saiu em 13/12/2026: o Gerente é só do administrador; não abre mais nada)',
  // 11/12/2026 (dono: "acesso tem que valer no cadastro de grupos"; e, na alteração de produto do pedido, "a do
  // Marco"): o texto diz o que o servidor faz com cada caixinha. Ver abre a tela (services/erp_acesso.ve_pedidos);
  // Editar e Excluir: nada a mais; alterar, incluir e tirar produto do pedido é da EQUIPE, não da caixinha
  // (erp_acesso.altera_produtos_do_pedido: o administrador e as três equipes de venda); o reembolso é da linha
  // Reembolso (routers/pedido_reembolsos.py). M-794: a subaba Logística segue a linha Logística (ver lê as regras de
  // status, editar grava; nivel.js, erpPessoa.logistica / logisticaEdita). M-1015 (17/12/2026): a subaba Manutenção e o
  // botão Manutenção do Estoque › Produtos seguem a linha Manutenção (`pedidos_manutencao`, abaixo).
  erp_pedidos:
    'Pedidos (Ver: a tela Pedidos, só nas tags de estoque e nas lojas da equipe da pessoa · alterar, incluir e tirar produto do pedido: só o administrador e as três equipes de venda, pela equipe e não por esta caixinha · a subaba Manutenção segue a linha Manutenção · o reembolso segue a linha Reembolso · a subaba Logística segue a linha Logística)',
  // M-1015 (17/12/2026): a caixinha da subaba Manutenção, separada da Pedidos (services/erp_acesso.ve_manutencao e
  // manda_do_estoque). 17/12/2026 (Eduardo: "preciso que aquele negocio de incluir na manutenção, nao fique so para
  // admin"): Editar (ou Excluir) com a aba Produtos do Estoque manda a peça do estoque para a Manutenção.
  pedidos_manutencao:
    'Pedidos › Manutenção (Ver: a subaba, com o custo e o valor, só nas tags de estoque e nas lojas da equipe da pessoa; quem tem só ela entra na tela Pedidos e vê só esta subaba · Editar ou Excluir: com a aba Estoque › Produtos, o botão Manutenção da página do produto, que tira a peça do estoque (só das tags de estoque e dos centros de custo da pessoa) e a põe aqui · gravar Técnico, Serviço e Finalizar: só o administrador)',
  // 13/12/2026 (Eduardo): o texto diz o que o servidor faz com cada caixinha (routers/melhor_envio_envios.py).
  melhor_envio:
    'Pedidos — Envios Melhor Envio (Ver: a etiqueta do Melhor Envio no painel do Envio próprio, na tela Pedidos · Editar: preenche, cota, autoriza dentro do frete projetado, põe no carrinho, gera, imprime e busca o rastreio · Excluir: cancela o envio · autorizar acima do projetado: só o administrador)',
  melhor_envio_comprar:
    'Pedidos — Envios Melhor Envio: comprar a etiqueta (Editar: compra e GASTA o saldo do Melhor Envio · precisa também do Ver da linha de cima)',
  marketing: 'Marketing (Ads)',
  marketing_criativos: 'Marketing — Criativos',
  marketing_lives: 'Marketing — só a aba Lives',
  // M-527 (06/12/2026): a tela virou "Vendas"; as chaves `tabela_precos*` ficam (quem tinha, segue tendo).
  tabela_precos: 'Vendas',
  tabela_precos_contas: 'Vendas — Contas',
  tabela_precos_todas_contas: 'Vendas — Ver todas as contas',
  // M-529 (06/12/2026): a sub-aba Produtos saiu; a permissão continua (a leitura do cadastro, as fotos e o MEGA do
  // Estoque › Produtos dependem dela), como a da Concorrência diz o que sobrou.
  tabela_precos_produtos: 'Vendas — Produtos (a sub-aba saiu em 06/12/2026: vale para o cadastro, as fotos e o MEGA do Estoque › Produtos)',
  // M-823: saiu do cadastro de grupos (o Gerente da Vendas é só do administrador).
  tabela_precos_tarefas: 'Vendas — Tarefas (saiu em 13/12/2026: o Gerente é só do administrador; não abre mais nada)',
  tabela_precos_concorrencia: 'Vendas — Concorrência (a aba saiu em 13/11/2026: esta permissão não abre mais nada)',
  margem: 'Margem',
  conciliacao: 'Conciliação — pedido × financeiro das contas (view) e marcar/finalizar (edit)',
  faturamento: 'Faturamento (desde 13/11/2026 é o botão Faturamento da tela Vendas)',
  controle_estoque: 'Controle de Estoque',
  financeiro_consorcio: 'Consórcio',
  // M-973 (16/12/2026, "Tudo liberado"): Ver = a lista (com o PIX na Pagar); Editar = incluir, editar e o Pago;
  // Excluir = excluir (apps/api/app/services/contas_acesso.py).
  financeiro_pagar: 'Contas › Pagar',
  financeiro_receber: 'Contas › Receber',
  // M-975: só o Ver vale (a lista, sem a configuração); abrir e configurar continuam só do dono e do admin de
  // confiança (apps/api/app/celulares/acesso.py).
  celulares: 'Celulares',
  financeiro_suprimentos: 'Certificações',
  imobilizado: 'Imobilizado (patrimônio)',
  // M-517 (05/12/2026): a tela virou "Compras"; a chave `importacao` fica (quem tinha, segue tendo).
  importacao: 'Compras',
  devolucoes: 'Devoluções',
  devolucoes_mover: 'Devoluções — mover pedido entre Acompanhamento e Fraude (editar)',
  devolucoes_resolver: 'Devoluções — resolver e reabrir (editar)',
  reembolso: 'Reembolso',
  logistica: 'Logística',
  notas_fiscais: 'Notas Fiscais (desde 17/11/2026 é a aba Notas fiscais da Logística)',
  chamados: 'Chamados',
  chamados_ia: 'Chamados › IA de Chamado (ver: abre a subaba; editar: liga, desliga e muda as regras da IA)',
  garantias: 'Garantias — Consultar (view) e Cadastrar (edit)',
  garantias_atendimento: 'Garantias — Registrar atendimento (edit)',
  garantias_cpf: 'Garantias — Ver o CPF completo (view)',
  atendimento: 'Atendimento',
  atendimento_email: 'Atendimento — aba E-mail (desde 30/10/2026 só admin: esta permissão não abre mais a aba)',
  atendimento_email_aba: 'Atendimento — ver a aba E-mail (só ler, nas contas da pessoa; as ações seguem de admin)',
  atendimento_email_leitura: 'Atendimento — caixa de e-mail (somente leitura)',
  atendimento_email_operacao: 'Atendimento — operar e-mail (editar: enviar; excluir: lixeira local)',
  atendimento_caixa: 'Atendimento › Caixa',
  atendimento_metricas: 'Atendimento › Métricas',
  atendimento_redes: 'Atendimento › Redes sociais',
  atendimento_zap: 'Atendimento › Zap',
  atendimento_sites: 'Atendimento › Sites (chat do carrinho e SAC/Laudo dos sites; editar: responde o SAC/Laudo — a caixa Admin dos sites segue só de admin)',
  sincronizacoes: 'Sincronizações',
  sync_logs: 'Sync Logs',
  integracoes: 'Integrações',
  alertas: 'Alertas',
  empresa: 'Empresa',
  // M-148: a tela Cadastros de antes virou as sub-abas Lojas e-mail, Lojas celular e Lojas servidor.
  cadastro: 'Cadastro — Contas e-mail, Contas celular e Contas servidor',
  lojas_info: 'Contas (info)',
  nf_faturador: 'Faturador',
  nf_faturamento: 'Faturamento NF',
  emissao_servico: 'Contabilidade (Emissão de Serviço e Compra)',
  segmentos: 'Segmentos',
  // M-857 (13/12/2026): a aba virou "Marcas x sites" (só o nome; a chave fica).
  marcas: 'Marcas x sites',
  // M-719 (10/12/2026): a aba virou "Marcas x redes sociais" (só o nome; a chave fica).
  redes_sociais: 'Marcas x redes sociais',
  // M-857: a aba E-mails saiu; a permissão vale na janela do e-mail da Marcas x sites (ver a assinatura e
  // mudar as caixas SAC e Admin).
  email_padroes: 'E-mails — assinatura e caixas SAC e Admin (janela do e-mail da Marcas x sites)',
  // M-148: a tela Cadastros › Produtos virou cinco sub-abas de Cadastros (mais Centro de custo).
  // M-172: a sub-aba Pedidos transições (o quadro de transições de situação) também.
  cadastro_atendimento: 'Cadastros › Atendimento › Contas (Ver: abre a aba · ligar o agente e os ajustes da caixa seguem só do administrador)',
  cadastro_produtos: 'Produtos — sub-abas Venda categoria, Centro de custo, Pedidos serviços, Pedidos situação, Pedidos transições, Estoque categoria, composição, condições, cor e modelo e Tag de envio (ver; criar, editar e excluir só admin)',
  ouvidoria: 'Robôs (Ouvidoria)',
  denuncia: 'Denúncia (Anúncios, Denúncias, Casos)',
  usuarios: 'Usuários',
  usuarios_historico: 'Usuários — Histórico',
  sistema_mudancas: 'Mudanças (Ver: a lista e o detalhe dos pedidos de mudança do sistema, só para olhar · aprovar, recusar e cancelar a aprovação: só os aprovadores)',
  permissoes: 'Permissões',
  configuracoes: 'Configurações',
}

export function useCan(resource: Resource, action: Action) {
  const auth = useAuthStore()
  return computed(() => {
    const u = auth.user
    if (!u) return false
    if (u.role === 'admin') return true
    // Lojas é somente leitura para os demais papéis, inclusive com grants antigos.
    if (resource === 'lojas_info' && action !== 'view') return false
    if (resource === 'atendimento_email_leitura' && action !== 'view') return false
    return u.permissions?.[resource]?.[action] === true
  })
}
