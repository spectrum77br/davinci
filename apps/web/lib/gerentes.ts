// Gerentes (M-718, 10/12/2026, Prévia 132): a aba "Gerente" (Tarefas e Resumo) da Vendas vai para
// outras telas, cada uma com a lista PRÓPRIA (a tarefa guarda a área, `pricing_tarefas.area`). Aqui,
// sem tela: o nome de cada área, as frases da lista vazia e quem vê (o espelho de
// apps/api/app/services/gerentes.py; o servidor confere de novo em cada rota).
// Quem vê (M-823, decisão do Eduardo de 12/12/2026): o Gerente INTEIRO (Tarefas, Resumo e Chamados) é SÓ do
// administrador, em todas as telas; os demais veem os chamados pela tela Chamados. As caixinhas que só abriam o
// Gerente ("Estoque — aba Gerente" e "Vendas — Tarefas") saíram do cadastro de grupos (composables/useCan.ts).
// Incluir, editar e excluir continuam só do administrador (os componentes).
//
// tests/gerentes-m718.cjs roda estas funções soltas.

// M-723: + a Conciliação. M-722: + a Marketing. M-724: + a Pedidos. M-730: + o Atendimento.
// M-728: + a Contas (Financeiro › Contas › Gerente). M-801: + a Valuation (Financeiro › Valuation › Gerente)
// e a Compras (Compras › Gerente). M-825: + o Jurídico (Ouvidoria › Jurídico › Gerente).
// M-830 (13/12/2026, Prévia 151): + a Chamados (Pós-venda › Chamados › Gerente), com centro, plataformas e contas
// como a Pedidos; sem a sub-aba Chamados (não está no ORIGENS_DO_GERENTE: a própria tela é a Chamados).
export type AreaGerente =
  | 'estoque' | 'pedidos' | 'conciliacao' | 'marketing' | 'atendimento' | 'contas' | 'valuation' | 'compras'
  | 'juridico' | 'chamados'
export type Permissoes = Record<string, { view?: boolean } | undefined> | null | undefined
// O que /api/auth/me devolve e a regra usa (M-823: só o papel).
export type Pessoa = {
  role?: string | null
  permissions?: Permissoes
} | null | undefined

type RegraDaArea = {
  // "do Estoque": para as frases ("Nenhuma tarefa do Estoque ainda…").
  doNome: string
}

export const REGRAS_GERENTE: Record<AreaGerente, RegraDaArea> = {
  estoque: { doNome: 'do Estoque' },
  pedidos: { doNome: 'da Pedidos' },
  conciliacao: { doNome: 'da Conciliação' },
  marketing: { doNome: 'da Marketing' },
  atendimento: { doNome: 'do Atendimento' },
  contas: { doNome: 'da Contas' },
  valuation: { doNome: 'da Valuation' },
  compras: { doNome: 'da Compras' },
  juridico: { doNome: 'do Jurídico' },
  chamados: { doNome: 'da Chamados' },
}

// M-722 / M-728: as áreas sem o centro da Vendas (os segments): a lista e o Resumo delas não leem
// /api/segments (a Contas tem o Centro de custo do cadastro de centros, que vem nas opções da lista).
// O espelho de AREAS_SEM_CENTRO de apps/api/app/models/pricing_tarefa.py. M-801: + a Valuation e a Compras.
// M-825: + o Jurídico.
export const AREAS_SEM_CENTRO_WEB: readonly AreaGerente[] = ['marketing', 'contas', 'valuation', 'compras', 'juridico']

// M-801: as áreas que têm só Tarefa, Frequência e Observação (como a Contas, sem o Centro de custo do
// cadastro e sem o Agente; a Cobrança Nenhuma ou um usuário). O espelho de AREAS_COMO_CONTAS menos a Contas.
// M-825: + o Jurídico.
export const AREAS_SO_TAREFA_WEB: readonly AreaGerente[] = ['valuation', 'compras', 'juridico']

export function ehAreaGerente(v: unknown): v is AreaGerente {
  return typeof v === 'string' && Object.prototype.hasOwnProperty.call(REGRAS_GERENTE, v)
}

// M-823 (Eduardo 12/12/2026): só o administrador, em todas as áreas (o servidor dá 403 admin_only a quem não é).
export function podeVerTarefas(p: Pessoa, _area: AreaGerente | 'vendas'): boolean {
  return p?.role === 'admin'
}

export function podeVerResumo(p: Pessoa, _area: AreaGerente | 'vendas'): boolean {
  return p?.role === 'admin'
}

export function podeVerGerente(p: Pessoa, area: AreaGerente | 'vendas'): boolean {
  return podeVerTarefas(p, area) || podeVerResumo(p, area)
}

// M-823: a sub-aba "Chamados" do Gerente (depois de Tarefas | Resumo): os chamados da área pela tela Chamados
// (components/ChamadosPainel.vue, modo 'gerente'), filtrados pelas origens da área (GET /api/chamados?origens=a,b;
// o servidor devolve a lista vazia se nenhuma vale, nunca tudo). A Vendas (pages/pricing/[tab].vue) fica junto.
// A Compras e a Valuation NÃO têm a sub-aba (não estão no mapa).
export type AreaComChamados = AreaGerente | 'vendas'
export const ORIGENS_DO_GERENTE: Partial<Record<AreaComChamados, readonly string[]>> = {
  pedidos: ['logistica', 'melhor_envio', 'devolucao'],
  atendimento: ['atendimento'],
  conciliacao: ['conciliacao'],
  contas: ['contas'],
  estoque: ['estoque'],
  marketing: ['marketing'],
  vendas: ['margem', 'vendas'],
  // M-825: o Jurídico, os chamados de origem Jurídico (o "+ Abrir chamado" grava 'juridico').
  juridico: ['juridico'],
}

// O "+ Abrir chamado" da sub-aba: as origens que a pessoa pode escolher (uma = já marcada). O Melhor Envio não é
// origem de chamado criado à mão (só a sincronização grava; o servidor recusa com 422), então a Pedidos abre só
// Logística ou Devolução.
export function origensDoGerente(area: AreaComChamados): string[] {
  return [...(ORIGENS_DO_GERENTE[area] ?? [])]
}

export function origensParaAbrir(area: AreaComChamados): string[] {
  return origensDoGerente(area).filter((o) => o !== 'melhor_envio')
}

export function temChamados(area: AreaComChamados): boolean {
  return origensDoGerente(area).length > 0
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
