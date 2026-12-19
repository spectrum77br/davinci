// Grupos de navegação unificados (pedido do Eduardo, 08/2026): páginas que
// antes eram itens separados no menu lateral agora aparecem como UMA entrada
// no menu + uma barra de abas no topo de cada página do grupo (RouteTabs).
// As ROTAS continuam as mesmas — links salvos, permissões por página e
// middleware não mudam; só a navegação visível fica mais compacta.
import type { Resource } from '~/composables/useCan'

export type RouteTab = {
  to: string
  label: string
  /** Permissão de view exigida pra VER a aba (admin sempre vê). */
  resource?: Resource
  /** Outro recurso que dá acesso a uma parte desta tela. */
  tambemCom?: Resource[]
  /** Só admins veem a aba. */
  adminOnly?: boolean
  /** Só quem vem com esta chave `true` no /me — vale até para admin (o
   *  Histórico só abre para quem o Eduardo liberou; M-731: Cadastros › Atendimento, só quem vê o
   *  Atendimento, a mesma régua do middleware `atendimento`; desde a Prévia 176, 17/12/2026, a aba
   *  Contas pede também a caixinha própria `cadastro_atendimento` — as duas juntas). */
  soComChave?: 'historico' | 'historico_threema' | 'atendimento'
  /** Com `resource`: a aba também aparece para quem vem com esta chave `true` no /me — a caixinha OU
   *  a chave (Prévia 176, 17/12/2026: o Imobilizado, para quem responde por algum bem). */
  ouComChave?: 'imobilizado_responsavel'
  /** Aba que é um grupo de outras abas (17/11/2026: Integrações dentro de
   *  Cadastros; 28/11/2026, M-148: a aba
   *  Cadastros, com as 12 sub-abas desde a M-172 e 14 desde a M-208; desde a M-692, 10/12/2026, os
   *  6 grupos, cada um com as abas dele: grupo dentro de grupo). Aparece se a pessoa vê alguma
   *  delas, leva à primeira que ela vê e fica marcada em todas. */
  abas?: RouteTab[]
  /** M-442: a aba que o grupo abre para quem a vê, mesmo com outra antes na fileira
   *  (destinoDoGrupo; M-1103: também o link do grupo na fileira, allowedTabs). No máximo uma por grupo. */
  entrada?: boolean
  /** Bolinha vermelha da aba (as pendências que o menu lateral já conta). M-727: 'contas' = as
   *  contas a pagar vencidas ou vencendo (a aba Pagar de Financeiro › Contas). M-789: 'insumos' = os
   *  insumos vencidos ou vencendo até amanhã (a subaba Insumos de Cadastros › Marketing; o menu
   *  lateral não ganha bolinha). */
  ponto?: 'tarefas' | 'contas' | 'insumos'
}

type UserLike = {
  role?: string | null
  permissions?: Record<string, Record<string, boolean> | undefined> | null
  historico?: boolean | null
  historico_threema?: boolean | null
  atendimento?: boolean | null
  atendimento_abas?: readonly string[] | null
  imobilizado_responsavel?: boolean | null
} | null | undefined

/** Abas que ESTE usuário pode ver (mesma regra do useCan: admin vê tudo). */
export function allowedTabs(tabs: RouteTab[], user: UserLike): RouteTab[] {
  if (!user) return []
  const isAdmin = user.role === 'admin'
  const visiveis: RouteTab[] = []
  for (const t of tabs) {
    if (t.soComChave && user[t.soComChave] !== true) continue
    if (t.adminOnly && !isAdmin) continue
    if (
      t.resource && !isAdmin && !(t.ouComChave && user[t.ouComChave] === true)
      && ![t.resource, ...(t.tambemCom ?? [])].some((r) => user.permissions?.[r]?.view === true)
    ) continue
    if (t.abas) {
      const dentro = allowedTabs(t.abas, user)
      if (!dentro.length) continue
      // M-967: sem as de dentro que são só do administrador. Quem tem a aba Usuários só pelo Histórico
      // não acende Cadastros em /tarefas (para ele, o item Tarefas do menu) nem ganha a bolinha delas.
      const abas = !isAdmin && t.abas.some((a) => a.adminOnly) ? t.abas.filter((a) => !a.adminOnly) : t.abas
      // M-1103 (18/12/2026): o grupo leva à aba de entrada dele (`entrada`), se a pessoa a vê; senão, à
      // primeira que ela vê (Cadastros › Financeiro abre no Parceiro, não na Categoria).
      visiveis.push({ ...t, to: (dentro.find((a) => a.entrada) ?? dentro[0]).to, abas })
      continue
    }
    visiveis.push(t)
  }
  return visiveis
}

/** As telas que a pessoa vê, na ordem das fileiras (num grupo, as abas de dentro). */
function telasVisiveis(tabs: RouteTab[], user: UserLike): RouteTab[] {
  return allowedTabs(tabs, user).flatMap((t) => (t.abas ? telasVisiveis(t.abas, user) : [t]))
}

/** M-442 (dono, 04/12/2026): aonde leva o clique no grupo — à aba de entrada (`entrada`), se a
 *  pessoa a vê; senão, à primeira que ela vê. Sem nenhuma, undefined. */
export function destinoDoGrupo(tabs: RouteTab[], user: UserLike): string | undefined {
  return (telaDeEntrada(tabs, user) ?? telasVisiveis(tabs, user)[0])?.to
}

/** A tela de entrada que a pessoa vê: a aba `entrada` deste nível (descendo nela) ou, sem ela, a primeira de
 *  entrada de dentro das abas, na ordem. M-1119 (19/12/2026): a `entrada` de uma subaba só vale dentro da aba
 *  dela (Financeiro abre no Parceiro, não na subaba Conta financeira, a primeira em A–Z com `entrada`). */
function telaDeEntrada(tabs: RouteTab[], user: UserLike): RouteTab | undefined {
  const vistas = allowedTabs(tabs, user)
  const marcada = vistas.find((t) => t.entrada)
  if (marcada) return marcada.abas ? (telaDeEntrada(marcada.abas, user) ?? telasVisiveis(marcada.abas, user)[0]) : marcada
  for (const t of vistas) {
    const dentro = t.abas ? telaDeEntrada(t.abas, user) : undefined
    if (dentro) return dentro
  }
  return undefined
}

/** Rotas em que a aba fica marcada: a dela ou, num grupo, as de todas as abas de dentro. */
export function tabRoutes(t: RouteTab): string[] {
  return t.abas ? t.abas.flatMap(tabRoutes) : [t.to]
}

/** Pendências (bolinha) da aba e das abas de dentro. */
export function tabPontos(t: RouteTab): NonNullable<RouteTab['ponto']>[] {
  return [...(t.ponto ? [t.ponto] : []), ...(t.abas ?? []).flatMap(tabPontos)]
}

// M-727 (Prévia 137, 10/12/2026): Financeiro › Contas, um item só do menu no lugar de Contas a
// pagar e Contas a receber, com as abas Pagar | Receber. Só administrador. A bolinha de vencimento
// fica na Pagar (e no item Contas do menu).
// M-728 (10/12/2026): + a aba Gerente (Tarefas e Resumo, a lista PRÓPRIA da Contas:
// pages/financeiro/contas.vue), só administrador e sem bolinha.
// M-800 (11/12/2026, regra do dono): o Gerente é a 1ª aba (e a que abre) e as outras ficam em A–Z.
// M-805 (11/12/2026): + a aba Consórcio (o Consórcio saiu do menu lateral e veio para cá), para o
// administrador e para quem tem o Consórcio "ver" (financeiro_consorcio), como a tela de antes; essa
// pessoa vê só ela. Gerente, Pagar e Receber continuam só do administrador.
// M-974 (Prévia 172, 16/12/2026): Pagar e Receber pelos grupos (financeiro_pagar e financeiro_receber). O Gerente
// segue só do administrador.
export const TABS_CONTAS: RouteTab[] = [
  { to: '/financeiro/contas/gerente', label: 'Gerente', adminOnly: true },
  { to: '/financeiro/contas/consorcio', label: 'Consórcio', resource: 'financeiro_consorcio' },
  { to: '/financeiro/contas/pagar', label: 'Pagar', resource: 'financeiro_pagar', ponto: 'contas' },
  { to: '/financeiro/contas/receber', label: 'Receber', resource: 'financeiro_receber' },
]

// Configurações gerais. As tarefas ficam em Cadastros e as contas no Financeiro.
export const TABS_CONFIGURACOES: RouteTab[] = [
  { to: '/configuracoes', label: 'Configurações', resource: 'configuracoes' },
]

// ── Integrações (17/11/2026, Novos procedimentos 9): era o item Integrações
// de Sistema (Sincronizações · Integrações · Alertas) e virou a aba
// Integrações de Cadastros. Mesmas permissões de antes. M-968 (16/12/2026): o
// Histórico saiu daqui; agora é Cadastros › Usuários › Histórico (/historico leva lá).
// Precisa vir antes de TABS_CADASTROS, que a usa.
export const TABS_INTEGRACOES: RouteTab[] = [
  { to: '/integrations', label: 'Integrações', resource: 'integracoes' },
  { to: '/sincronizacoes', label: 'Sincronizações', resource: 'sincronizacoes' },
  { to: '/alertas', label: 'Alertas', resource: 'alertas' },
]

/** Abas em ordem alfabética do nome mostrado (português: "E-mails" antes de "Empresas", acento
 *  não muda a ordem). Devolve uma cópia; as abas em si não mudam. */
export function abasEmOrdemAZ(tabs: RouteTab[]): RouteTab[] {
  return [...tabs].sort((a, b) => a.label.localeCompare(b.label, 'pt-BR'))
}

// ── Cadastros como grupo (M-148, Harry 28/11/2026): a aba "Cadastros" da primeira fileira virou
// um grupo, como Integrações — a segunda fileira com as sub-abas, também em A–Z pelo nome (ordenada
// aqui na hora, como a primeira fileira). Ela fica marcada em todas as sub-abas (e o item Cadastros
// do menu lateral também) e o clique leva à aba de entrada ou à primeira sub-aba que a pessoa vê
// (administrador: Centro de custo, M-654). Marcas, Redes sociais, Produtos e Centro de custo saíram
// da primeira fileira e vieram para cá; a tela Cadastros de antes virou Contas e-mail / celular /
// servidor e a de Cadastros › Produtos, as de Estoque, Tag de envio e Categoria de venda.
// M-692 (Harry 10/12/2026, pedido do dono na Prévia 129): as 15 sub-abas viraram 6 GRUPOS (a segunda
// fileira) e cada grupo tem as abas dele (a terceira fileira, components/CadastrosSubAbas.vue), tudo
// em A–Z pelo nome mostrado: Conciliação · Contas · Estoque · Marketing · Pedidos · Venda. O nome da
// aba é o que ela é DENTRO do grupo ("Contas celular" → Contas › Celular). Só o nome e o lugar
// mudam: caminhos, telas e permissões ficam. O `to` do grupo é só o ponto de partida: para cada
// pessoa o grupo leva à primeira aba dele que ela vê (allowedTabs), e o grupo some para quem não vê
// nenhuma. Pedidos ganhou a aba Situação (pages/cadastro-pedidos-situacao.vue, só de ver); Técnico
// e Serviço entram depois, pela equipe (a ordem sai sozinha: Serviço, Situação, Técnico, Transições).
// Cada aba tem caminho próprio, /cadastros/<aba> (nunca /cadastros puro). Os endereços antigos
// continuam valendo: /marcas, /redes-sociais, /cadastro-centro-custo e /cadastro-produtos (este em
// Estoque › Categoria) levam à aba (nuxt.config.ts, routeRules) e /cadastros, como o clique em
// Cadastros no menu lateral, à aba de entrada (`entrada`) ou, para quem não a vê, à primeira aba que
// a pessoa vê (pages/cadastros/index.vue).
// Permissão = a da tela de onde a aba veio: as três de Contas, a de Cadastros (`cadastro`); as de
// Estoque (menos Origem fiscal), Venda › Categoria, Centro de custo e as de Pedidos, a de
// Cadastros › Produtos (`cadastro_produtos`; criar, editar e excluir seguem só admin); Origem
// fiscal, só administrador; Marcas e Marcas x redes sociais (M-719; era Redes sociais), as delas.
// M-731 (Harry 10/12/2026, Prévia 138, 3 de 3): o grupo ATENDIMENTO, com SÓ as abas Contas e Zap,
// vai NO FIM, depois de Venda — fora da A–Z, porque o texto do pedido manda ("no fim, depois de
// Venda"). Contas (pages/cadastro-atendimento-contas.vue): as caixas de todas as contas, que eram a
// aba "Contas e modo" do Atendimento, sem o Modo; quem vê é quem vê o Atendimento (a chave
// `atendimento` do /me, a mesma do middleware `atendimento` e de "Contas e modo"). Zap
// (pages/cadastro-atendimento-zap.vue): os números do WhatsApp e, numa linha fechada, os Apps da
// Meta; só administrador, como hoje (a API dá 404 para os outros).
// Precisa vir antes de TABS_CADASTROS, que a usa.
export const TABS_CADASTROS_GRUPO: RouteTab[] = [...abasEmOrdemAZ([
  // Centro de custo (M-76, 25/11/2026): Celular, Eletro, Mala e os novos — a fonte do menu
  // "Centro de custo" das Categorias de venda. Vê quem vê Produtos; mexer, só admin.
  // M-654 (08/12/2026): é a aba de entrada de Cadastros (era Venda categoria).
  { to: '/cadastros/centro-custo', label: 'Conciliação', abas: abasEmOrdemAZ([
    { to: '/cadastros/centro-custo', label: 'Centro de custo', resource: 'cadastro_produtos', entrada: true },
  ]) },
  // M-755 (Prévia 144, 11/12/2026): o grupo Contas (Celular, E-mail e Servidor) saiu daqui e subiu
  // para a aba Contas da primeira fileira (TABS_CADASTROS_CONTAS, abaixo).
  // Cadastros › Produtos (M-29, 24/11/2026), uma aba por tipo (pages/cadastro-produtos.vue): a lista
  // oficial de categorias, condições, cores e tags de envio, lida pelo Produtos 2. M-208
  // (01/12/2026): as composições (Kit 1 = +a001 …) e os modelos (M1 Listrada …) de cada centro de
  // custo. M-654 (08/12/2026): Produtos … viraram Estoque …; M-692: Estoque › Categoria etc.
  // Origem fiscal (M-533, 06/12/2026): as 9 origens da mercadoria (0 a 8) da M-532, as opções da aba
  // Fiscal da ficha do Produtos 2. Só administrador (pages/cadastro-origem-fiscal.vue).
  { to: '/cadastros/produtos-categoria', label: 'Estoque', abas: abasEmOrdemAZ([
    { to: '/cadastros/produtos-categoria', label: 'Categoria', resource: 'cadastro_produtos' },
    { to: '/cadastros/produtos-condicoes', label: 'Condições', resource: 'cadastro_produtos' },
    { to: '/cadastros/produtos-cor', label: 'Cor', resource: 'cadastro_produtos' },
    { to: '/cadastros/produtos-composicao', label: 'Composição', resource: 'cadastro_produtos' },
    { to: '/cadastros/produtos-modelo', label: 'Modelo', resource: 'cadastro_produtos' },
    { to: '/cadastros/origem-fiscal', label: 'Origem fiscal', adminOnly: true },
    { to: '/cadastros/tag-envio', label: 'Tag de envio', resource: 'cadastro_produtos' },
  ]) },
  // Financeiro (M-726, Prévia 137, 10/12/2026): Fornecedor e Cliente (pages/cadastro-financeiro.vue),
  // os "agentes" da Contas. Só administrador (decisão do Eduardo, 10/12/2026), como a Contas: a aba,
  // a página (middleware `admin`) e o servidor. Quem não é administrador não vê o grupo.
  // M-972 (Prévia 171, 16/12/2026): Cliente modelo e Fornecedor modelo (pages/cadastro-financeiro-modelo.vue),
  // também só administrador. A–Z: Cliente | Cliente modelo | Fornecedor | Fornecedor modelo; o grupo
  // segue abrindo em Cliente.
  // M-1068 (Financeiro fase 1, 17/12/2026): a aba Conta financeira (pages/cadastro-conta-financeira.vue),
  // que era a aba Banco da primeira fileira (/bancos leva para cá). Só administrador, como a de antes.
  // A–Z: Cliente | Cliente modelo | Conta financeira | Fornecedor | Fornecedor modelo.
  // M-1094 (Financeiro fase 2, Prévia 188, 17/12/2026): a aba Categoria (pages/cadastro-financeiro-categoria.vue),
  // o cadastro das categorias financeiras (M-1093). Só administrador, como as outras. A–Z: Categoria | Cliente |
  // Cliente modelo | Conta financeira | Fornecedor | Fornecedor modelo; o grupo abre na primeira (Categoria).
  // M-1103 (Financeiro passo 3, 18/12/2026, prévias 189/190): Fornecedor e Cliente viraram o Parceiro
  // (pages/cadastro-financeiro.vue) e os modelos o Parceiro modelo (pages/cadastro-financeiro-modelo.vue);
  // os endereços de antes levam para lá (middleware/financeiro-parceiro.global.ts). Só administrador,
  // A–Z: Categoria | Conta financeira | Parceiro | Parceiro modelo; o grupo abre no Parceiro.
  // M-1106 (Financeiro passo 4, 18/12/2026): a aba Regra de lançamento (pages/cadastro-financeiro-regra-lancamento.vue),
  // as 7 junções que lançam contas (M-1105). Só administrador, como as outras; entra no A–Z.
  // M-1116 (Prévia 201, 19/12/2026): a aba Categoria virou "Contas", com as subabas Categoria, Grupo e Tipo
  // (a QUARTA fileira, components/CadastrosSubAbas.vue), em A–Z; abre na Categoria (a tela de antes, no mesmo
  // endereço). Grupo e Tipo: pages/cadastro-financeiro-grupo-tipo.vue, os cadastros da M-1115. Só
  // administrador, como as outras. A–Z da terceira fileira: Conta financeira | Contas | Parceiro | Parceiro
  // modelo | Regra de lançamento. A aba Contas da PRIMEIRA fileira (TABS_CADASTROS_CONTAS) é outra e não muda.
  // M-1117 (Prévia 201, 19/12/2026): o "Parceiro modelo" saiu da terceira fileira e passou a se chamar Categoria
  // (a categoria de parceiro): a aba Parceiro ganhou as subabas Categoria | Parceiro (A–Z, na quarta fileira); o
  // clique em Parceiro (e no grupo) abre na subaba Parceiro. Os endereços continuam os mesmos. A–Z da terceira
  // fileira: Conta financeira | Contas | Parceiro | Regra de lançamento.
  // M-1119 (Prévia 202, 19/12/2026): a aba Conta financeira ganhou as subabas Banco | Categoria | Conta financeira
  // (A–Z, na quarta fileira), os cadastros da M-1118 (pages/cadastro-conta-financeira-cadastros.vue); o clique em
  // Conta financeira abre na subaba Conta financeira, no endereço de antes. Só administrador, como as outras.
  // M-1121 (Prévia 204, 19/12/2026): saiu a aba Regra de lançamento (a página e as rotas /api/financeiro/juncoes); o
  // endereço antigo leva a Cadastros › Financeiro (middleware/financeiro-parceiro.global.ts). Os valores da Devolução,
  // da Manutenção e da Conferência continuam nas janelas Financeiro delas. A–Z da terceira fileira: Conta financeira |
  // Contas | Parceiro.
  { to: '/cadastros/financeiro-parceiro', label: 'Financeiro', abas: abasEmOrdemAZ([
    { to: '/cadastros/financeiro-categoria', label: 'Contas', abas: abasEmOrdemAZ([
      { to: '/cadastros/financeiro-categoria', label: 'Categoria', adminOnly: true },
      { to: '/cadastros/financeiro-categoria-grupo', label: 'Grupo', adminOnly: true },
      { to: '/cadastros/financeiro-categoria-tipo', label: 'Tipo', adminOnly: true },
    ]) },
    { to: '/cadastros/financeiro-conta-financeira', label: 'Conta financeira', abas: abasEmOrdemAZ([
      { to: '/cadastros/financeiro-conta-banco', label: 'Banco', adminOnly: true },
      { to: '/cadastros/financeiro-conta-categoria', label: 'Categoria', adminOnly: true },
      { to: '/cadastros/financeiro-conta-financeira', label: 'Conta financeira', adminOnly: true, entrada: true },
    ]) },
    { to: '/cadastros/financeiro-parceiro', label: 'Parceiro', entrada: true, abas: abasEmOrdemAZ([
      { to: '/cadastros/financeiro-parceiro-modelo', label: 'Categoria', adminOnly: true },
      { to: '/cadastros/financeiro-parceiro', label: 'Parceiro', adminOnly: true, entrada: true },
    ]) },
  ]) },
  // Marcas e Redes Sociais (Eduardo, 15/09/2026): cadastro das marcas da operação (INPI, domínio) e
  // das contas por plataforma — que depois recebem o envio automático de vídeos.
  // M-719 (10/12/2026, Prévia 133): a aba das contas por plataforma ("Redes sociais") virou "Marcas x
  // redes sociais" — só o nome; caminho (/cadastros/redes-sociais), tela e permissão ficam.
  // M-720 (10/12/2026, Prévia 133): "Redes sociais" é o cadastro das redes (as colunas da Marcas x
  // redes sociais), em /cadastros/redes-sociais-cadastro, com a mesma permissão (`redes_sociais`).
  // M-789 (11/12/2026, Prévia 145): Insumos (pages/cadastro-marketing-insumos.vue, com a bolinha de
  // vencimento) e Tipos (pages/cadastro-marketing-tipos.vue), só administrador (a aba, a página e o
  // servidor). A–Z: Insumos | Marcas | Marcas x redes sociais | Redes sociais | Tipos — o clique em
  // Marketing leva o administrador a Insumos; quem não é administrador ia a Marcas.
  // M-857 (Prévia 152, 13/12/2026): "Marcas" vira "Marcas x sites" (só o nome; endereço, tela e
  // permissão ficam). A–Z: Insumos | Marcas x redes sociais | Marcas x sites | Redes sociais | Tipos.
  // Quem não é administrador vai à primeira que vê (com as duas, a Marcas x redes sociais).
  { to: '/cadastros/marcas', label: 'Marketing', abas: abasEmOrdemAZ([
    { to: '/cadastros/marketing-insumos', label: 'Insumos', adminOnly: true, ponto: 'insumos' },
    { to: '/cadastros/marcas', label: 'Marcas x sites', resource: 'marcas' },
    { to: '/cadastros/redes-sociais', label: 'Marcas x redes sociais', resource: 'redes_sociais' },
    { to: '/cadastros/redes-sociais-cadastro', label: 'Redes sociais', resource: 'redes_sociais' },
    { to: '/cadastros/marketing-tipos', label: 'Tipos', adminOnly: true },
  ]) },
  // Pedidos transições (M-172, 29/11/2026): o quadro de transições de situação dos pedidos de venda
  // (origem → destino, as ações e o Status), em paralelo ao sistema de hoje — nada é executado por
  // ele. M-692: virou Pedidos › Transições, e Pedidos › Situação (as situações ativas, só de ver)
  // entrou ao lado. Vê quem vê Produtos; nas Transições, criar, editar e excluir, só admin.
  // M-746 (Prévia 142, 11/12/2026): Pedidos › Reembolso, os tipos de reembolso, só de ver. M-832
  // (13/12/2026, Devolução → Pedidos, parte A): a aba Reembolso SAIU ("Não existe mais tipo de
  // reembolso. A situação gera um reembolso."; o endereço antigo só redireciona) e entrou Pedidos ›
  // Serviços (pages/cadastro-pedidos-servicos.vue: Nome e Valor máximo; incluir e excluir só
  // administrador). Em A–Z: Serviços | Situação | Transições; por ser a primeira, é onde o grupo abre.
  { to: '/cadastros/pedidos-servicos', label: 'Pedidos', abas: abasEmOrdemAZ([
    { to: '/cadastros/pedidos-servicos', label: 'Serviços', resource: 'cadastro_produtos' },
    { to: '/cadastros/pedidos-situacao', label: 'Situação', resource: 'cadastro_produtos' },
    { to: '/cadastros/pedidos-transicoes', label: 'Transições', resource: 'cadastro_produtos' },
  ]) },
  // As categorias de venda (os grupos de margem/frete da aba Contas da Tabela de Preços), em
  // pages/cadastro-produtos.vue. M-654: Categoria de venda virou Venda categoria; M-692: Venda ›
  // Categoria.
  // M-919 (Prévia 165, 15/12/2026): Venda › Equipe, as equipes de venda (pages/cadastro-venda-equipe.vue),
  // só administrador: a aba, a página (middleware `admin`) e o servidor. O grupo segue abrindo em Categoria.
  { to: '/cadastros/categoria-venda', label: 'Venda', abas: abasEmOrdemAZ([
    { to: '/cadastros/categoria-venda', label: 'Categoria', resource: 'cadastro_produtos' },
    { to: '/cadastros/venda-equipe', label: 'Equipe', adminOnly: true },
  ]) },
]),
  // M-731: no fim, depois de Venda (fora da A–Z, como o pedido manda). As abas, em A–Z: Contas | Zap.
  // M-755 (Prévia 144, 11/12/2026): + E-mails (a tela /email-padroes, que era a aba "E-mails" da
  // primeira fileira), a 3ª, nesta ordem: Contas | Zap | E-mails. Mesma tela, endereço e permissão.
  // M-857 (Prévia 152, 13/12/2026): a E-mails saiu. O que ela fazia (SAC, Admin, Empresa, Site e a
  // assinatura) está na janela do e-mail da Marketing › Marcas x sites; /email-padroes leva para lá
  // (nuxt.config.ts). Ficam Contas | Zap.
  { to: '/cadastros/atendimento-contas', label: 'Atendimento', abas: [
    // Prévia 176 (17/12/2026, dono: "Caixinha própria"): quem vê o Atendimento E tem a caixinha
    // Cadastros › Atendimento › Contas (cadastro_atendimento "ver"; admin passa na caixinha).
    { to: '/cadastros/atendimento-contas', label: 'Contas', soComChave: 'atendimento', resource: 'cadastro_atendimento' },
    { to: '/cadastros/atendimento-zap', label: 'Zap', soComChave: 'atendimento', adminOnly: true },
  ] },
]

// M-755 (Prévia 144, 11/12/2026): a aba Contas da primeira fileira de Cadastros ganhou a fileira
// Contas | Celular | E-mail | Plataforma | Servidor (nesta ordem; components/CadastrosContasAbas.vue
// nas quatro telas). Contas = a tabela de sempre (/store-info); Celular, E-mail e Servidor = as
// telas de Cadastros › Cadastros › Contas, nos MESMOS endereços e com a mesma permissão
// (`cadastro`). Em todas, a aba de cima acesa é "Contas". Cada pessoa vê só as que já via; com uma
// só, a fileira some (RouteTabs).
// M-756 (Prévia 144, 11/12/2026): Plataforma (pages/cadastro-plataforma.vue), o cadastro único das
// plataformas, entre E-mail e Servidor. Vê quem vê a Contas (`lojas_info`); incluir, renomear,
// mudar a ordem, excluir e (M-783) trocar o símbolo, só administrador.
export const TABS_CADASTROS_CONTAS: RouteTab[] = [
  { to: '/store-info', label: 'Contas', resource: 'lojas_info' },
  { to: '/cadastros/lojas-celular', label: 'Celular', resource: 'cadastro' },
  { to: '/cadastros/lojas-email', label: 'E-mail', resource: 'cadastro' },
  { to: '/cadastros/plataforma', label: 'Plataforma', resource: 'lojas_info' },
  { to: '/cadastros/lojas-servidor', label: 'Servidor', resource: 'cadastro' },
]

/** M-692: o grupo de `tabs` em que a rota `path` está (o que fica marcado na fileira), ou undefined. */
export function grupoDaRota(tabs: RouteTab[], path: string): RouteTab | undefined {
  return tabs.find((t) => t.abas && tabRoutes(t).some((to) => path === to || path.startsWith(to + '/')))
}

// Usuários (08/12/2026): as pessoas do DaVinci e os grupos que dizem o que cada uma abre. Vieram de
// Configurações › Usuários e Permissões (os endereços /users e /permissoes trazem para cá). Só
// administrador, menos a subaba Histórico (M-967). É uma aba da PRIMEIRA fileira de Cadastros (pedido
// do Marco: "usuários vai lá pra cima"), com as telas dentro, como Integrações. Rotas fora de /cadastros/ como as das outras
// abas da primeira fileira (as de /cadastros/* são as sub-abas do grupo Cadastros).
// Precisa vir antes de TABS_CADASTROS, que a usa.
export const TABS_USUARIOS: RouteTab[] = [
  { to: '/usuarios', label: 'Usuários', adminOnly: true },
  { to: '/usuarios-grupos', label: 'Grupos', adminOnly: true },
  // Tarefas (09/12/2026, veio de Configurações): `adminOnly` só na BARRA. A tela é de todos, e
  // quem não é admin continua com o item "Tarefas" próprio no menu (sem a barra, só as dele).
  { to: '/tarefas', label: 'Tarefas', adminOnly: true, ponto: 'tarefas' },
  // M-967 (16/12/2026): o que cada pessoa fez. Aparece para quem está na lista "Quem pode ver" ou tem o
  // Histórico no grupo (a chave `historico` do /me), administrador ou não.
  { to: '/usuarios-historico', label: 'Histórico', soComChave: 'historico' },
]

// Threema (M-968, 16/12/2026): o cadastro dos avisos e, ao lado, todos os envios (a lista que ficava em
// Integrações › Histórico › Envios Threema). Os Envios só para quem está na lista "Quem pode ver" do
// Histórico (a chave `historico_threema` do /me). Precisa vir antes de TABS_CADASTROS, que a usa.
export const TABS_THREEMA: RouteTab[] = [
  { to: '/envios-threema', label: 'Threema', adminOnly: true },
  { to: '/threema-envios', label: 'Envios', soComChave: 'historico_threema' },
]

// M-147 (Harry 28/11/2026, regra do dono: "Sempre obedecer a regra de ordenação de A a Z"): a
// primeira fileira de Cadastros sai em A–Z pelo nome da aba, ordenada aqui na hora — aba nova
// já entra no lugar certo, em qualquer posição da lista abaixo. Desde a M-148 a segunda fileira
// do grupo Cadastros (acima) também; as outras (Integrações, Configurações…) seguem na ordem
// escrita. O menu lateral usa a mesma lista, mas o item "Cadastros" abre a aba de entrada
// (Centro de custo desde a M-654; antes Categoria de venda, M-442) mesmo com outra antes em A–Z; quem não a vê cai na primeira que vê.
export const TABS_CADASTROS: RouteTab[] = abasEmOrdemAZ([
  { to: '/companies', label: 'Empresas', resource: 'empresa' },
  // Contabilidade (ex-Emissão de Serviço, 23/10/2026) mora ao lado de Empresas — Eduardo,
  // 30/09/2026: "é para ficar lá em cadastros, não em nf faturador". Dentro: Emissão
  // de Serviço (NFS-e pela NFE.io) e Compra.
  { to: '/emissao-servico', label: 'Contabilidade', resource: 'emissao_servico' },
  // M-148: o grupo Cadastros (desde a M-692, os 6 grupos de TABS_CADASTROS_GRUPO). O `to` é só o ponto de
  // partida: para cada pessoa a aba leva à primeira sub-aba que ela vê (allowedTabs).
  { to: '/cadastros', label: 'Cadastros', abas: TABS_CADASTROS_GRUPO },
  // M-755: Contas virou um grupo com as abas dele (TABS_CADASTROS_CONTAS); leva à primeira que a
  // pessoa vê (a tabela Contas para quem a vê).
  { to: '/store-info', label: 'Contas', abas: TABS_CADASTROS_CONTAS },
  // M-496 (05/12/2026): a aba Segmentos saiu; o endereço antigo leva a Venda categoria
  // (/cadastros/categoria-venda; middleware/admin-segments.global.ts).
  // Padrões de e-mail por marca e canal (logo, assinatura, prévia, teste). M-755 (11/12/2026): saiu da
  // primeira fileira e virou a aba E-mails de Cadastros › Cadastros › Atendimento.
  // Biblioteca de legendas do robô de postagem (Eduardo, 16/09/2026): cadastro
  // DA MARCA, como os padrões de e-mail — por isso mora aqui e não na aba
  // Criativos. A permissão é a da tela dos criativos (`marketing_criativos`),
  // que é quem manda no robô de postagem.
  { to: '/legendas', label: 'Legendas', resource: 'marketing_criativos' },
  // Imobilizado (06/10/2026): bens da empresa e quem responde por cada um. Admin/Gestor veem todos.
  // Prévia 176 (17/12/2026, dono: "Caixinha ou responsável"): a aba é de quem tem a caixinha
  // (`imobilizado` ver) ou responde por algum bem (`imobilizado_responsavel` do /me); este vê só os
  // itens dele (a tela e a API filtram). Quem não tem nenhum dos dois não vê a aba (middleware/imobilizado.ts).
  { to: '/imobilizado', label: 'Imobilizado', resource: 'imobilizado', ouComChave: 'imobilizado_responsavel' },
  // Envios Threema (tarefa 16, 19/11/2026): cada aviso do Threema — quem
  // recebe, se está ligado, como foi o último envio. Só admin. M-968: Threema · Envios. Rota fora de
  // /cadastros/ de propósito: a aba Cadastros acende nas rotas /cadastros/* das sub-abas.
  { to: '/envios-threema', label: 'Threema', abas: TABS_THREEMA },
  // Banco (M-443, 04/12/2026) saiu da fileira na M-1068 (17/12/2026): virou a aba Conta financeira de
  // Cadastros › Cadastros › Financeiro; /bancos leva para lá (middleware/bancos-conta-financeira.global.ts).
  // Integrações (17/11/2026): Integrações · Sincronizações · Alertas.
  { to: '/integrations', label: 'Integrações', abas: TABS_INTEGRACOES },
  // Usuários (08/12/2026): Usuários · Grupos · Tarefas (esta desde 09/12/2026) · Histórico (M-967).
  // Por último na fileira (A–Z). Cada subaba guarda a sua regra: as três primeiras são só do
  // administrador; quem não é e vê o Histórico abre a aba só com ele.
  { to: '/usuarios', label: 'Usuários', abas: TABS_USUARIOS },
])

// Prévia 176 (17/12/2026, dono: "Não tem acesso ao faturador, porém aparece o faturador no usuário"): o Faturador,
// inclusive o Upload NF, é só de quem tem a caixinha Faturador (nf_faturador). O Estoque › Movimentação
// (controle_estoque) não o abre mais; o Upload NF pede as duas (pages/nf-cadastros.vue).
export const TABS_NF: RouteTab[] = [
  { to: '/nf-cadastros', label: 'Faturador', resource: 'nf_faturador' },
  { to: '/nf-faturamento', label: 'Faturamento NF', resource: 'nf_faturamento' },
]
