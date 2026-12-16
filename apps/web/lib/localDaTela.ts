// Cadastros › Usuários › Histórico (M-967, 16/12/2026): o Local de cada registro é o caminho da tela
// aberta, do menu até a subaba ("Cadastros › Integrações › Alertas"). O site manda esse caminho em cada
// pedido à API, no cabeçalho X-DaVinci-Local (plugins/local-da-tela.client.ts e composables/useApi.ts);
// o servidor confere se o nome é conhecido e grava (apps/api/app/historico/middleware.py). As telas do
// ERP dentro do DaVinci mandam o delas (apps/api/app/erp_local/static/local-da-tela.js).
//
// De onde sai o caminho:
//   1. as fileiras do lib/navGroups, com o menu na frente (Cadastros, Faturador e Financeiro › Contas);
//   2. as outras telas do menu (MENU, abaixo), com o nome que o Histórico já usava;
//   3. a aba que a tela guarda no endereço (?tab=, ?aba=…: SUBABAS, abaixo).
// Nome repetido em seguida aparece uma vez só: a aba Usuários de Cadastros › Usuários é "Cadastros ›
// Usuários" e as subabas do grupo Cadastros são "Cadastros › Estoque › Categoria".
//
// Nome novo aqui = nome novo na lista do servidor (apps/api/app/historico/locais.py): sem ele o servidor
// não acha o nome e fica com a regra de antes. As fileiras do navGroups são conferidas com ela em
// apps/api/tests/test_historico_local.py, e as abas daqui e do ERP em tests/historico-usuarios-m967.cjs.
import {
  allowedTabs, tabRoutes, TABS_CADASTROS, TABS_CONFIGURACOES, TABS_CONTAS, TABS_NF, type RouteTab,
} from '~/lib/navGroups'

export const CABECALHO_LOCAL = 'X-DaVinci-Local'
const SEPARADOR = ' › '

export type EnderecoDaTela = { path: string; query?: Record<string, unknown> }
type Pessoa = Parameters<typeof allowedTabs>[1]

/** "Cadastros", "Cadastros", "Estoque" → "Cadastros › Estoque". */
export function juntarLocal(partes: ReadonlyArray<string | null | undefined>): string {
  const limpas: string[] = []
  for (const p of partes) {
    const nome = String(p ?? '').trim()
    if (nome && nome !== limpas[limpas.length - 1]) limpas.push(nome)
  }
  return limpas.join(SEPARADOR)
}

// ── 1. as fileiras do navGroups ──────────────────────────────────────────────
const FILEIRAS: ReadonlyArray<{ menu: string[]; abas: RouteTab[] }> = [
  { menu: ['Cadastros'], abas: TABS_CADASTROS },
  { menu: ['Faturador'], abas: TABS_NF },
  { menu: ['Financeiro', 'Contas'], abas: TABS_CONTAS },
  { menu: ['Configurações'], abas: TABS_CONFIGURACOES },
]
const naRota = (path: string, rota: string) => path === rota || path.startsWith(`${rota}/`)

function caminhoNasAbas(abas: RouteTab[], path: string): string[] | null {
  for (const aba of abas) {
    if (!tabRoutes(aba).some((r) => naRota(path, r))) continue
    const dentro = aba.abas ? caminhoNasAbas(aba.abas, path) : []
    if (dentro) return [aba.label, ...dentro]
  }
  return null
}

// ── 2. as telas do menu que não têm fileira no navGroups ─────────────────────
// O endereço mais longo vence. Tela que saiu do menu e ainda abre pelo endereço também está aqui.
const MENU: Record<string, string[]> = {
  '/pricing': ['Vendas'],
  '/produtos': ['Produtos'],
  '/erp-produtos': ['Estoque'],
  '/erp-pedidos': ['Pedidos'],
  '/marketing': ['Marketing'],
  '/controle-estoque': ['Controle de Estoque'],
  '/devolucoes': ['Devoluções'],
  '/logistica': ['Logística'],
  '/chamados': ['Chamados'],
  '/atendimento': ['Atendimento'],
  '/app-uranyx': ['App Uranyx'],
  '/financeiro/valuation': ['Valuation'],
  '/financeiro/suprimentos': ['Compras', 'Certificações'],
  '/conciliacao': ['Conciliação'],
  '/importacao': ['Compras'],
  '/mudancas': ['Mudanças'],
  '/margem-audit': ['Auditoria de pedidos'],
  '/ouvidoria/robos': ['Ouvidoria', 'Robôs'],
  '/ouvidoria/juridico': ['Ouvidoria', 'Jurídico'],
  '/denuncia': ['Ouvidoria', 'Denúncia'],
  '/celulares': ['Celulares'],
  '/tarefas': ['Tarefas'],
}

// ── 3. a aba guardada no endereço ────────────────────────────────────────────
// Só as telas que mantêm o endereço em dia quando a pessoa troca de aba. `nada` = a aba que abre sem
// nada no endereço (para o administrador, o Gerente); sem ela, fica só o nome da tela.
type Subabas = {
  campo: string
  abas: Record<string, string>
  nada?: (ehAdmin: boolean, query: Record<string, unknown>) => string | undefined
  /** As subabas que esta pessoa vê, na ordem da tela, quando o grupo escolhe (sem isso, todas). */
  minhas?: (pessoa: Pessoa) => readonly string[] | undefined
}
const GERENTE: Record<string, string> = { tarefas: 'Tarefas', resumo: 'Resumo', chamados: 'Chamados' }
// Só o Gerente da Chamados tem a subaba Casos (components/GerenteArea.vue).
const gerenteDe = (rota: string) => (rota === '/chamados' ? { casos: 'Casos', ...GERENTE } : GERENTE)
const gerenteDoAdmin = (ehAdmin: boolean) => (ehAdmin ? 'gerente' : undefined)
const SUBABAS: Record<string, Subabas> = {
  '/produtos': { campo: 'aba', abas: { produtos: 'Produtos', anuncios: 'Anúncios' } },
  '/marketing': {
    campo: 'aba',
    abas: { gerente: 'Gerente', criativos: 'Criativos', desempenho: 'Desempenho', lives: 'Lives', roteiros: 'Roteiros' },
    nada: gerenteDoAdmin,
  },
  '/chamados': { campo: 'tab', abas: { gerente: 'Gerente', chamados: 'Chamados', ia: 'IA de Chamado' } },
  '/atendimento': {
    campo: 'tab',
    abas: { gerente: 'Gerente', caixa: 'Caixa', mail: 'E-mail', garantia: 'Garantia', metricas: 'Métricas' },
    nada: (ehAdmin, query) => (ehAdmin && !query.conversa ? 'gerente' : 'caixa'),
    minhas: (pessoa) => (pessoa?.role !== 'admin' && Array.isArray(pessoa?.atendimento_abas) ? pessoa.atendimento_abas : undefined),
  },
  '/financeiro/valuation': {
    campo: 'tab',
    abas: { gerente: 'Gerente', saldo: 'A Receber', estoque: 'Estoque', resumo: 'Resumo' },
    nada: gerenteDoAdmin,
  },
  '/conciliacao': {
    campo: 'visao',
    abas: { gerente: 'Gerente', extrato: 'Extrato do dia', margem: 'Margem', pedidos: 'Pedidos', resumo: 'Resumo' },
    nada: gerenteDoAdmin,
  },
  '/importacao': { campo: 'cat', abas: { gerente: 'Gerente', lote: 'Lote' }, nada: gerenteDoAdmin },
  '/ouvidoria/robos': { campo: 'aba', abas: { robos: 'Robôs', ocorrencias: 'Ocorrências' } },
  '/ouvidoria/juridico': {
    campo: 'aba',
    abas: { gerente: 'Gerente', processos: 'Processos' },
    nada: (ehAdmin) => (ehAdmin ? 'gerente' : 'processos'),
  },
  '/denuncia': { campo: 'aba', abas: { anuncios: 'Anúncios e denúncias', casos: 'Casos', robo: 'Robô' }, nada: () => 'anuncios' },
  '/emissao-servico': { campo: 'area', abas: { servico: 'Emissão de Serviço', compra: 'Compra' }, nada: () => 'servico' },
  '/envios-threema': { campo: 'aba', abas: { grupos: 'Grupos', contatos: 'Contatos externos' } },
}
// A Vendas guarda a aba no próprio endereço (/pricing/<aba>).
const VENDAS: Record<string, string[]> = {
  tabela: ['Vendas'],
  contas: ['Contas'],
  conferencia: ['Ads'],
  tarefas: ['Gerente', 'Tarefas'],
  resumo: ['Gerente', 'Resumo'],
  chamados: ['Gerente', 'Chamados'],
  faturamento: ['Faturamento'],
  comissao: ['Faturamento', 'Comissão'],
}
// O Gerente das telas do ERP é uma página só (/gerente?area=…), dentro de um quadro. A subaba dele não
// vai para o endereço: fica "Estoque › Gerente".
const GERENTE_DAS_AREAS: Record<string, string> = { estoque: 'Estoque', pedidos: 'Pedidos' }

const texto = (v: unknown) => (typeof v === 'string' ? v : '')
const proprio = <T>(tabela: Record<string, T>, chave: string): T | undefined =>
  (Object.prototype.hasOwnProperty.call(tabela, chave) ? tabela[chave] : undefined)

function daSubaba(rota: string, query: Record<string, unknown>, pessoa: Pessoa): string[] {
  const ehAdmin = pessoa?.role === 'admin'
  const s = proprio(SUBABAS, rota)
  if (!s) return []
  // Aba sem nome aqui (um departamento da Compras, um endereço errado): fica só o nome da tela.
  let pedida = texto(query[s.campo]) || s.nada?.(ehAdmin, query)
  // A que a pessoa não vê: a tela abre a Caixa ou, sem ela, a primeira das suas (pages/atendimento.vue, abaInicial).
  const minhas = s.minhas?.(pessoa)
  if (minhas && !minhas.includes(pedida ?? '')) pedida = minhas.includes('caixa') ? 'caixa' : minhas[0]
  if (!pedida || !proprio(s.abas, pedida)) return []
  // Sem a aba Gerente (só do administrador), a tela abre outra: fica só o nome dela.
  if (pedida === 'gerente' && !ehAdmin) return []
  const gerente = pedida === 'gerente' ? proprio(gerenteDe(rota), texto(query.gerente)) : undefined
  return gerente ? [s.abas[pedida], gerente] : [s.abas[pedida]]
}

/** O caminho da tela aberta, ou null (tela sem nome: o servidor usa a regra de antes). */
export function localDaTela(rota: EnderecoDaTela, pessoa: Pessoa): string | null {
  const path = rota.path.replace(/\/+$/, '') || '/'
  const query = rota.query ?? {}

  if (path === '/gerente') {
    const tela = proprio(GERENTE_DAS_AREAS, texto(query.area))
    return tela ? juntarLocal([tela, 'Gerente']) : null
  }
  for (const f of FILEIRAS) {
    // Só o que a pessoa vê: quem não é administrador abre Tarefas pelo menu, fora de Cadastros.
    const nasAbas = caminhoNasAbas(allowedTabs(f.abas, pessoa), path)
    if (!nasAbas) continue
    const gerente = path === '/financeiro/contas/gerente' ? proprio(GERENTE, texto(query.gerente)) : undefined
    return juntarLocal([...f.menu, ...nasAbas, ...daSubaba(path, query, pessoa), gerente])
  }
  const tela = Object.keys(MENU).filter((r) => naRota(path, r)).sort((a, b) => b.length - a.length)[0]
  if (!tela) return null
  if (tela === '/pricing') return juntarLocal([...MENU[tela], ...(proprio(VENDAS, path.slice('/pricing/'.length)) ?? [])])
  return juntarLocal([...MENU[tela], ...daSubaba(path, query, pessoa)])
}

/** Cabeçalho só aceita letra sem acento: o caminho vai com os % do endereço, e o servidor desfaz. */
export function valorDoCabecalho(local: string): string {
  return encodeURIComponent(local)
}

/** Todos os caminhos que o site pode mandar, sem repetir: a lista de nomes conhecidos do servidor. */
export function locaisDoSite(): string[] {
  const todos: string[] = []
  const folhas = (menu: string[], abas: RouteTab[]) => {
    for (const a of abas) {
      if (a.abas) folhas([...menu, a.label], a.abas)
      else {
        todos.push(juntarLocal([...menu, a.label]))
        todos.push(...comSubabas([...menu, a.label], a.to))
      }
    }
  }
  const comSubabas = (base: string[], rota: string) => Object.entries(proprio(SUBABAS, rota)?.abas ?? {}).flatMap(([chave, nome]) => [
    juntarLocal([...base, nome]),
    ...(chave === 'gerente' ? Object.values(gerenteDe(rota)).map((g) => juntarLocal([...base, nome, g])) : []),
  ])
  for (const f of FILEIRAS) folhas(f.menu, f.abas)
  todos.push(...Object.values(GERENTE).map((g) => juntarLocal(['Financeiro', 'Contas', 'Gerente', g])))
  for (const [rota, base] of Object.entries(MENU)) todos.push(juntarLocal(base), ...comSubabas(base, rota))
  for (const abas of Object.values(VENDAS)) todos.push(juntarLocal(['Vendas', ...abas]))
  for (const tela of Object.values(GERENTE_DAS_AREAS)) todos.push(juntarLocal([tela, 'Gerente']))
  return [...new Set(todos)].sort((a, b) => a.localeCompare(b, 'pt-BR'))
}
