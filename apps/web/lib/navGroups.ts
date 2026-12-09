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
   *  Histórico só abre para quem o Eduardo liberou). */
  soComChave?: 'historico'
  /** Aba que é um grupo de outras abas (17/11/2026: Integrações dentro de
   *  Cadastros; 28/11/2026, M-148: a aba
   *  Cadastros, com as 12 sub-abas desde a M-172 e 14 desde a M-208). Aparece se a pessoa
   *  vê alguma delas, leva à primeira que ela vê e fica marcada em todas. */
  abas?: RouteTab[]
  /** M-442: a aba que o grupo abre para quem a vê, mesmo com outra antes na fileira
   *  (destinoDoGrupo). No máximo uma por grupo. */
  entrada?: boolean
  /** Bolinha vermelha da aba (as pendências que o menu lateral já conta). */
  ponto?: 'tarefas' | 'faturas'
}

type UserLike = {
  role?: string | null
  permissions?: Record<string, Record<string, boolean> | undefined> | null
  historico?: boolean | null
} | null | undefined

/** Abas que ESTE usuário pode ver (mesma regra do useCan: admin vê tudo). */
export function allowedTabs(tabs: RouteTab[], user: UserLike): RouteTab[] {
  if (!user) return []
  const isAdmin = user.role === 'admin'
  const visiveis: RouteTab[] = []
  for (const t of tabs) {
    if (t.soComChave && user[t.soComChave] !== true) continue
    if (t.adminOnly && !isAdmin) continue
    if (t.resource && !isAdmin && ![t.resource, ...(t.tambemCom ?? [])].some((r) => user.permissions?.[r]?.view === true)) continue
    if (t.abas) {
      const dentro = allowedTabs(t.abas, user)
      if (!dentro.length) continue
      visiveis.push({ ...t, to: dentro[0].to })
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
  const telas = telasVisiveis(tabs, user)
  return (telas.find((t) => t.entrada) ?? telas[0])?.to
}

/** Rotas em que a aba fica marcada: a dela ou, num grupo, as de todas as abas de dentro. */
export function tabRoutes(t: RouteTab): string[] {
  return t.abas ? t.abas.flatMap(tabRoutes) : [t.to]
}

/** Pendências (bolinha) da aba e das abas de dentro. */
export function tabPontos(t: RouteTab): NonNullable<RouteTab['ponto']>[] {
  return [...(t.ponto ? [t.ponto] : []), ...(t.abas ?? []).flatMap(tabPontos)]
}

// ── Configurações (17/11/2026, Novos procedimentos 10): Usuários e Faturas
// saíram do menu e viraram abas de Configurações. Desde 08/12/2026 Usuários e
// Permissões saíram daqui: são Cadastros › Usuários e Cadastros › Usuários grupos
// (TABS_USUARIOS). Desde 09/12/2026 (Marco: "as tarefas que ficaram ali em configs também têm
// que se encaixar nessa aba de usuários") Tarefas voltou para junto de Usuários: é a 3ª aba de
// Cadastros › Usuários. Faturas é o painel das faturas a pagar, não o Faturamento das vendas.
export const TABS_CONFIGURACOES: RouteTab[] = [
  { to: '/configuracoes', label: 'Configurações', resource: 'configuracoes' },
  { to: '/faturas', label: 'Faturas', adminOnly: true, ponto: 'faturas' },
]

// ── Integrações (17/11/2026, Novos procedimentos 9): era o item Integrações
// de Sistema (Sincronizações · Integrações · Alertas) e virou a aba
// Integrações de Cadastros, com o Histórico dentro. Mesmas permissões de
// antes; o Histórico continua só para quem o Eduardo liberou (nem todo admin).
// Precisa vir antes de TABS_CADASTROS, que a usa.
export const TABS_INTEGRACOES: RouteTab[] = [
  { to: '/integrations', label: 'Integrações', resource: 'integracoes' },
  { to: '/sincronizacoes', label: 'Sincronizações', resource: 'sincronizacoes' },
  { to: '/alertas', label: 'Alertas', resource: 'alertas' },
  { to: '/historico', label: 'Histórico', soComChave: 'historico' },
]

/** Abas em ordem alfabética do nome mostrado (português: "E-mails" antes de "Empresas", acento
 *  não muda a ordem). Devolve uma cópia; as abas em si não mudam. */
export function abasEmOrdemAZ(tabs: RouteTab[]): RouteTab[] {
  return [...tabs].sort((a, b) => a.label.localeCompare(b.label, 'pt-BR'))
}

// ── Cadastros como grupo (M-148, Harry 28/11/2026): a aba "Cadastros" da primeira fileira virou
// um grupo, como Integrações — a segunda fileira com 14 sub-abas (11 na M-148, Pedidos transições
// na M-172 e Produtos composição e Produtos modelo na M-208), também em A–Z pelo nome (ordenada
// aqui na hora, como a primeira fileira). Ela fica
// marcada em todas as sub-abas (e o item Cadastros
// do menu lateral também) e o clique leva à aba de entrada ou à primeira sub-aba que a pessoa vê
// (administrador: Centro de custo, M-654). Marcas, Redes sociais, Produtos e Centro de custo saíram da primeira fileira
// e vieram para cá; a tela Cadastros de antes virou Lojas e-mail / Lojas celular / Lojas servidor
// e a de Cadastros › Produtos, Produtos categoria / condições / cor, Tag de envio e Categoria de
// venda.
// Cada sub-aba tem caminho próprio, /cadastros/<sub-aba> (nunca /cadastros puro). Os endereços
// antigos continuam valendo: /marcas, /redes-sociais, /cadastro-centro-custo e /cadastro-produtos
// (este em Produtos categoria) levam à sub-aba (nuxt.config.ts, routeRules) e /cadastros, como o
// clique em Cadastros no menu lateral, à aba de entrada (`entrada`) ou, para quem não a vê, à
// primeira sub-aba que a pessoa vê (pages/cadastros/index.vue).
// Permissão = a da tela de onde a sub-aba veio: as três Lojas, a de Cadastros (`cadastro`);
// Produtos …, Tag de envio, Categoria de venda, Centro de custo e Pedidos transições, a de
// Cadastros › Produtos (`cadastro_produtos`; criar, editar e excluir seguem só admin); Marcas e
// Redes sociais, as delas.
// Precisa vir antes de TABS_CADASTROS, que a usa.
export const TABS_CADASTROS_GRUPO: RouteTab[] = abasEmOrdemAZ([
  // A tela Cadastros de antes (cadastros de fone, e-mail e servidor das lojas), uma sub-aba por
  // tipo (pages/cadastros/lojas.vue). O tipo domínio não tem sub-aba (fica guardado).
  { to: '/cadastros/lojas-email', label: 'Contas e-mail', resource: 'cadastro' },
  { to: '/cadastros/lojas-celular', label: 'Contas celular', resource: 'cadastro' },
  { to: '/cadastros/lojas-servidor', label: 'Contas servidor', resource: 'cadastro' },
  // Marcas e Redes Sociais (Eduardo, 15/09/2026): cadastro das marcas da
  // operação (INPI, domínio) e das contas por plataforma — que depois recebem
  // o envio automático de vídeos.
  { to: '/cadastros/marcas', label: 'Marcas', resource: 'marcas' },
  { to: '/cadastros/redes-sociais', label: 'Redes sociais', resource: 'redes_sociais' },
  // Cadastros › Produtos (M-29, 24/11/2026), uma sub-aba por tipo (pages/cadastro-produtos.vue):
  // a lista oficial de categorias, condições, cores e tags de envio, lida pelo Produtos 2, e as
  // categorias de venda (os grupos de margem/frete da aba Contas da Tabela de Preços).
  // M-654 (08/12/2026, dono: "o padrão é tabela e depois o que ela significa para a tabela"):
  // Produtos categoria/condições/cor/composição/modelo viraram Estoque …, e Categoria de venda
  // virou Venda categoria. Só o nome: caminhos, tabelas e permissões ficam.
  { to: '/cadastros/produtos-categoria', label: 'Estoque categoria', resource: 'cadastro_produtos' },
  { to: '/cadastros/produtos-condicoes', label: 'Estoque condições', resource: 'cadastro_produtos' },
  { to: '/cadastros/produtos-cor', label: 'Estoque cor', resource: 'cadastro_produtos' },
  // M-208 (01/12/2026): as composições (Kit 1 = +a001 …) e os modelos (M1 Listrada …) de cada
  // centro de custo, lidos pelo cadastro do Produtos 2. Entram sozinhas depois de Estoque
  // categoria e de Estoque cor (abasEmOrdemAZ).
  { to: '/cadastros/produtos-composicao', label: 'Estoque composição', resource: 'cadastro_produtos' },
  { to: '/cadastros/produtos-modelo', label: 'Estoque modelo', resource: 'cadastro_produtos' },
  { to: '/cadastros/tag-envio', label: 'Tag de envio', resource: 'cadastro_produtos' },
  { to: '/cadastros/categoria-venda', label: 'Venda categoria', resource: 'cadastro_produtos' },
  // Centro de custo (M-76, 25/11/2026): Celular, Eletro, Mala e os novos — a fonte do menu
  // "Centro de custo" das Categorias de venda. Vê quem vê Produtos; mexer, só admin.
  // M-654 (08/12/2026): é a aba de entrada de Cadastros (era Venda categoria).
  { to: '/cadastros/centro-custo', label: 'Centro de custo', resource: 'cadastro_produtos', entrada: true },
  // Pedidos transições (M-172, 29/11/2026): o quadro de transições de situação dos pedidos de
  // venda (origem → destino, as três ações e o Status), em paralelo ao sistema de hoje — nada é
  // executado por ele. Vê quem vê Produtos; criar, editar e excluir, só admin. Entra sozinha
  // entre Marcas e Produtos categoria (abasEmOrdemAZ).
  { to: '/cadastros/pedidos-transicoes', label: 'Pedidos transições', resource: 'cadastro_produtos' },
  // Origem fiscal (M-533, 06/12/2026): as 9 origens da mercadoria (0 a 8) da M-532, as opções da aba Fiscal da ficha
  // do Produtos 2. Só administrador (pages/cadastro-origem-fiscal.vue). Entra sozinha entre Marcas e Pedidos
  // transições (abasEmOrdemAZ).
  { to: '/cadastros/origem-fiscal', label: 'Origem fiscal', adminOnly: true },
])

// Usuários (08/12/2026): as pessoas do DaVinci e os grupos que dizem o que cada uma abre. Vieram de
// Configurações › Usuários e Permissões (os endereços /users e /permissoes trazem para cá). Só
// administrador. É uma aba da PRIMEIRA fileira de Cadastros (pedido do Marco: "usuários vai lá pra
// cima"), com as duas telas dentro, como Integrações. Rotas fora de /cadastros/ como as das outras
// abas da primeira fileira (as de /cadastros/* são as sub-abas do grupo Cadastros).
// Precisa vir antes de TABS_CADASTROS, que a usa.
export const TABS_USUARIOS: RouteTab[] = [
  { to: '/usuarios', label: 'Usuários', adminOnly: true },
  { to: '/usuarios-grupos', label: 'Usuários grupos', adminOnly: true },
  // Tarefas (09/12/2026, veio de Configurações): `adminOnly` só na BARRA. A tela é de todos, e
  // quem não é admin continua com o item "Tarefas" próprio no menu (sem a barra, só as dele).
  { to: '/tarefas', label: 'Tarefas', adminOnly: true, ponto: 'tarefas' },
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
  // M-148: o grupo Cadastros (as 14 sub-abas de TABS_CADASTROS_GRUPO). O `to` é só o ponto de
  // partida: para cada pessoa a aba leva à primeira sub-aba que ela vê (allowedTabs).
  { to: '/cadastros', label: 'Cadastros', abas: TABS_CADASTROS_GRUPO },
  { to: '/store-info', label: 'Contas', resource: 'lojas_info' },
  // M-496 (05/12/2026): a aba Segmentos saiu; o endereço antigo leva a Venda categoria
  // (/cadastros/categoria-venda; middleware/admin-segments.global.ts).
  // Padrões de e-mail por marca e canal (logo, assinatura, prévia, teste).
  { to: '/email-padroes', label: 'E-mails', resource: 'email_padroes' },
  // Biblioteca de legendas do robô de postagem (Eduardo, 16/09/2026): cadastro
  // DA MARCA, como os padrões de e-mail — por isso mora aqui e não na aba
  // Criativos. A permissão é a da tela dos criativos (`marketing_criativos`),
  // que é quem manda no robô de postagem.
  { to: '/legendas', label: 'Legendas', resource: 'marketing_criativos' },
  // Imobilizado (06/10/2026): bens da empresa e quem responde por cada um.
  // Sem `resource` de propósito: quem não tem a permissão vê só os itens de
  // que é responsável (a tela e a API filtram). Admin/Gestor veem todos.
  { to: '/imobilizado', label: 'Imobilizado' },
  // Envios Threema (tarefa 16, 19/11/2026): cada aviso do Threema — quem
  // recebe, se está ligado, como foi o último envio. Só admin. Rota fora de
  // /cadastros/ de propósito: a aba Cadastros acende nas rotas /cadastros/* das sub-abas.
  { to: '/envios-threema', label: 'Threema', adminOnly: true },
  // Banco (M-443, 04/12/2026): banco, agência e conta de cada empresa. Só admin. Fica em 1º na
  // fileira (A–Z), mas o item Cadastros do menu continua abrindo a aba de entrada.
  { to: '/bancos', label: 'Banco', adminOnly: true },
  // Integrações (17/11/2026): Integrações · Sincronizações · Alertas · Histórico.
  { to: '/integrations', label: 'Integrações', abas: TABS_INTEGRACOES },
  // Usuários (08/12/2026): Usuários · Usuários grupos · Tarefas (esta desde 09/12/2026). Só
  // admin; por último na fileira (A–Z).
  { to: '/usuarios', label: 'Usuários', adminOnly: true, abas: TABS_USUARIOS },
])

export const TABS_NF: RouteTab[] = [
  { to: '/nf-cadastros', label: 'Faturador', resource: 'nf_faturador', tambemCom: ['controle_estoque'] },
  { to: '/nf-faturamento', label: 'Faturamento NF', resource: 'nf_faturamento' },
]
