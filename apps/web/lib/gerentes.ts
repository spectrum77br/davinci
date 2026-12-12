// Gerentes (M-718, 10/12/2026, Prévia 132): a aba "Gerente" (Tarefas e Resumo) da Vendas vai para
// outras telas, cada uma com a lista PRÓPRIA (a tarefa guarda a área, `pricing_tarefas.area`). Aqui,
// sem tela: o nome de cada área, as frases da lista vazia e quem vê (o espelho de
// apps/api/app/services/gerentes.py; o servidor confere de novo em cada rota). Quem vê (decisão do
// Eduardo, 10/12/2026): "quem já vê a tela" — nenhuma permissão nova; o Estoque, desde 12/12, também
// com a caixinha do grupo (veOGerenteDoEstoque). Incluir, editar e excluir continuam só do
// administrador (os componentes).
//
// tests/gerentes-m718.cjs roda estas funções soltas.

// M-723: + a Conciliação. M-722: + a Marketing. M-724: + a Pedidos. M-730: + o Atendimento.
// M-728: + a Contas (Financeiro › Contas › Gerente). M-801: + a Valuation (Financeiro › Valuation › Gerente)
// e a Compras (Compras › Gerente).
export type AreaGerente =
  | 'estoque' | 'pedidos' | 'conciliacao' | 'marketing' | 'atendimento' | 'contas' | 'valuation' | 'compras'
export type Permissoes = Record<string, { view?: boolean } | undefined> | null | undefined
// O que /api/auth/me devolve e a regra usa: as permissões e as chaves do ERP (services/erp_acesso).
export type Pessoa = {
  role?: string | null
  permissions?: Permissoes
  erp?: boolean | null
  erp_movimentacao?: boolean | null
  erp_produtos?: boolean | null
  erp_pedidos?: boolean | null
  erp_pedidos_estoque?: boolean | null
  atendimento?: boolean | null
} | null | undefined

// Quem, sem ser administrador, abre a lista de tarefas e o Resumo da área (o administrador vê sempre).
type Regra = (p: NonNullable<Pessoa>) => boolean

type RegraDaArea = {
  // "do Estoque": para as frases ("Nenhuma tarefa do Estoque ainda…").
  doNome: string
  tarefas: Regra
  resumo: Regra
}

// Eduardo 12/12/2026 ("Em estoque é pro pessoal ver só movimentação ... É pra aparecer só movimentação em
// estoque pra eles"): a caixinha "Estoque — aba Gerente" do cadastro de grupos (a permissão `estoque_gerente`,
// composables/useCan.ts), desligada de fábrica.
export const GERENTE_DO_ESTOQUE = 'estoque_gerente'

// Quem vê o Gerente do Estoque: o ERP inteiro (o administrador liberado, como antes) ou quem abre a tela
// Estoque no nível restrito (a Movimentação ou a Produtos, a conta de middleware/erp.ts) E tem a caixinha do
// grupo. Até 12/12 bastava abrir o Estoque (M-718). A mesma regra de services/gerentes.ve_o_gerente_do_estoque
// e do gerente.js (gerentePodeDe).
export const veOGerenteDoEstoque: Regra = (p) =>
  p.erp === true
  || ((p.erp_movimentacao === true || p.erp_produtos === true) && p.permissions?.[GERENTE_DO_ESTOQUE]?.view === true)

// M-724: quem vê o Gerente da Pedidos do ERP: o ERP inteiro ou o Pedidos de consulta (`erp_pedidos`), MENOS o
// pessoal do estoque (`erp_pedidos_estoque`, que desde 10/12 lê os pedidos na mesma tela e não vê o Gerente até o
// Eduardo decidir) — a conta de services/gerentes.ve_os_pedidos e do gerente.js (gerentePedidosDe).
export const veOsPedidos: Regra = (p) =>
  p.erp === true || (p.erp_pedidos === true && p.erp_pedidos_estoque !== true)

// M-723: quem tem o ver de `conciliacao` (quem só tem a Margem entra na tela, mas não vê o Gerente).
export const veAConciliacao: Regra = (p) => p.permissions?.conciliacao?.view === true

// M-722: quem abre os Criativos da Marketing (`marketing_criativos`; quem só tem as Lives não vê o
// Gerente) — services/gerentes.py, a mesma regra.
export const veAMarketing: Regra = (p) => p.permissions?.marketing_criativos?.view === true

// M-730: quem vê o Atendimento (a chave `atendimento` do /me: toda pessoa ativa, menos o operador
// de estoque) — services/gerentes.ve_o_atendimento, a mesma regra.
export const veOAtendimento: Regra = (p) => p.atendimento === true

// M-801: quem abre a Compras (o ver de `importacao`) — services/gerentes.py, a mesma regra.
export const veACompras: Regra = (p) => p.permissions?.importacao?.view === true

export const REGRAS_GERENTE: Record<AreaGerente, RegraDaArea> = {
  estoque: { doNome: 'do Estoque', tarefas: veOGerenteDoEstoque, resumo: veOGerenteDoEstoque },
  pedidos: { doNome: 'da Pedidos', tarefas: veOsPedidos, resumo: veOsPedidos },
  conciliacao: { doNome: 'da Conciliação', tarefas: veAConciliacao, resumo: veAConciliacao },
  marketing: { doNome: 'da Marketing', tarefas: veAMarketing, resumo: veAMarketing },
  atendimento: { doNome: 'do Atendimento', tarefas: veOAtendimento, resumo: veOAtendimento },
  // M-728 (10/12/2026): a Contas é só do administrador (ver e mexer), como a própria Contas
  // (pages/financeiro/contas.vue, middleware 'admin'; o servidor responde 403 admin_only). Ninguém
  // mais passa: o administrador passa antes da regra (podeVerTarefas / podeVerResumo).
  contas: { doNome: 'da Contas', tarefas: () => false, resumo: () => false },
  // M-801 (11/12/2026): a Valuation é só do administrador, como a própria tela (pages/financeiro/valuation.vue,
  // middleware 'admin') e como a Contas (o servidor responde 403 admin_only).
  valuation: { doNome: 'da Valuation', tarefas: () => false, resumo: () => false },
  // M-801: a Compras, quem abre a Compras (o ver de `importacao`) — services/gerentes.py, a mesma regra.
  compras: { doNome: 'da Compras', tarefas: veACompras, resumo: veACompras },
}

// M-722 / M-728: as áreas sem o centro da Vendas (os segments): a lista e o Resumo delas não leem
// /api/segments (a Contas tem o Centro de custo do cadastro de centros, que vem nas opções da lista).
// O espelho de AREAS_SEM_CENTRO de apps/api/app/models/pricing_tarefa.py. M-801: + a Valuation e a Compras.
export const AREAS_SEM_CENTRO_WEB: readonly AreaGerente[] = ['marketing', 'contas', 'valuation', 'compras']

// M-801: as áreas que têm só Tarefa, Frequência e Observação (como a Contas, sem o Centro de custo do
// cadastro e sem o Agente; a Cobrança Nenhuma ou um usuário). O espelho de AREAS_COMO_CONTAS menos a Contas.
export const AREAS_SO_TAREFA_WEB: readonly AreaGerente[] = ['valuation', 'compras']

export function ehAreaGerente(v: unknown): v is AreaGerente {
  return typeof v === 'string' && Object.prototype.hasOwnProperty.call(REGRAS_GERENTE, v)
}

export function podeVerTarefas(p: Pessoa, area: AreaGerente): boolean {
  if (!p) return false
  if (p.role === 'admin') return true
  return REGRAS_GERENTE[area].tarefas(p)
}

export function podeVerResumo(p: Pessoa, area: AreaGerente): boolean {
  if (!p) return false
  if (p.role === 'admin') return true
  return REGRAS_GERENTE[area].resumo(p)
}

export function podeVerGerente(p: Pessoa, area: AreaGerente): boolean {
  return podeVerTarefas(p, area) || podeVerResumo(p, area)
}

// As frases da lista vazia (o texto de cada pedido).
export function fraseTarefasVazia(area: AreaGerente): string {
  return `Nenhuma tarefa ${REGRAS_GERENTE[area].doNome} ainda. Use Incluir para criar a primeira.`
}

export function fraseResumoVazio(area: AreaGerente): string {
  return `Nenhuma linha. O resumo aparece quando as tarefas ${REGRAS_GERENTE[area].doNome} forem feitas.`
}

// Os centros (departamentos) da lista e do Resumo: as raízes ativas de /api/segments, sem as que
// saíram da barra (Catálogo), em ordem A–Z pelo nome — a mesma conta da Vendas
// (pages/pricing/[tab].vue: loadSegments e departamentosDasTarefas). Sem a leitura (quem não tem
// a permissão segmentos), a reserva de sempre, sem o id (a lista lê pelo slug).
export type CentroDasTarefas = { slug: string; nome: string; segmentId: string }
export type SegmentoRaiz = { id: string; parent_id: string | null; name: string; slug: string; active: boolean }

export const CENTROS_FORA_DA_BARRA = new Set(['catalogo'])
export const CENTROS_RESERVA: readonly CentroDasTarefas[] = [
  { slug: 'celular', nome: 'Celular', segmentId: '' },
  { slug: 'eletro', nome: 'Eletro', segmentId: '' },
  { slug: 'mala', nome: 'Mala', segmentId: '' },
]

export function centrosDasRaizes(rows: readonly SegmentoRaiz[] | null | undefined): CentroDasTarefas[] {
  const raizes = (rows ?? [])
    .filter((r) => r.parent_id === null && r.active && !CENTROS_FORA_DA_BARRA.has(r.slug))
    .sort((a, b) => a.name.localeCompare(b.name, 'pt-BR'))
  if (!raizes.length) return CENTROS_RESERVA.map((c) => ({ ...c }))
  return raizes.map((r) => ({ slug: r.slug, nome: r.name, segmentId: r.id }))
}
