// Cadastros › Usuários › Histórico (M-967, 16/12/2026): os tipos da resposta, como cada registro é
// contado e as contas do período (o filtro Horário do Layout e a janela do Excel). Sem tela aqui.
import { isoToday } from '~/lib/date'

export type Campo = { campo: string; nome: string; antes: string | null; depois: string | null }
export type Alteracao = {
  id: number
  tabela: string
  entidade: string
  operacao: 'I' | 'U' | 'D' | 'X'
  verbo: string
  item: string
  campos: Campo[]
  vezes: number
}
export type Evento = {
  id: number
  criado_em: string
  ator: string | null
  via: string
  tela: string | null
  acao: string | null
  // M-966: a coluna Ação pronta (o que fez, o item, "+N alterações" e "terminou com erro").
  acao_texto?: string | null
  metodo: string
  status: number
  n_alteracoes: number
  itens: string | null
  alteracoes: Alteracao[]
}
export type Detalhe = Evento & { pagina: string | null; caminho: string; ip: string | null; corpo: unknown; motivo?: string | null }
export type Opcao = { id: string; nome: string }

// ── como o registro é contado ────────────────────────────────────────────────
export function oQue(e: Evento): string {
  const a = e.alteracoes[0]
  if (!a) return e.acao || 'ação'
  if (e.acao) return e.acao
  return `${a.verbo} ${a.entidade.toLowerCase()}`
}
export function vezesTotal(e: Evento): number {
  return e.alteracoes.reduce((s, a) => s + (a.vezes || 1), 0)
}
export function corVerbo(op?: string): string {
  if (op === 'I') return 'pill-success'
  if (op === 'D') return 'pill-danger'
  if (op === 'U') return 'pill-info'
  return 'pill-muted'
}

// "16/12/2026 08:24:17", hora de Brasília.
const DIA_E_HORA = new Intl.DateTimeFormat('pt-BR', {
  timeZone: 'America/Sao_Paulo',
  day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
})
export function diaEHora(v: string | null | undefined): string {
  const d = new Date(v ?? '')
  return Number.isNaN(d.getTime()) ? '—' : DIA_E_HORA.format(d).replace(',', '')
}

// ── período (dias de Brasília, AAAA-MM-DD; o De e o Até entram na conta) ─────
export const MAX_DIAS = 366
export type Periodo = { de: string; ate: string }
export type Atalho = 'hoje' | '7' | '30'
export const ATALHOS: ReadonlyArray<{ valor: Atalho; rotulo: string; dias: number }> = [
  { valor: 'hoje', rotulo: 'Hoje', dias: 1 },
  { valor: '7', rotulo: 'Últimos 7 dias', dias: 7 },
  { valor: '30', rotulo: 'Últimos 30 dias', dias: 30 },
]

const emDias = (iso: string) => {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso)
  return m ? Date.UTC(+m[1], +m[2] - 1, +m[3]) / 86_400_000 : Number.NaN
}
/** Quantos dias há no período, contando o De e o Até. */
export function diasDoPeriodo(p: Periodo): number {
  return emDias(p.ate) - emDias(p.de) + 1
}
/** Os últimos `dias` dias, contando hoje. */
export function ultimosDias(dias: number, hoje = isoToday()): Periodo {
  return { de: new Date((emDias(hoje) - dias + 1) * 86_400_000).toISOString().slice(0, 10), ate: hoje }
}
export function periodoDoAtalho(atalho: Atalho, hoje = isoToday()): Periodo {
  return ultimosDias(ATALHOS.find((a) => a.valor === atalho)!.dias, hoje)
}
/** O atalho que dá exatamente este período (a caixinha que fica marcada), ou ''. */
export function atalhoDoPeriodo(p: Periodo, hoje = isoToday()): Atalho | '' {
  return p.ate === hoje ? ATALHOS.find((a) => a.dias === diasDoPeriodo(p))?.valor ?? '' : ''
}
/** A frase do erro do período, ou '' quando ele vale. As mesmas do servidor (M-966). */
export function erroDoPeriodo(p: Periodo): string {
  const dias = diasDoPeriodo(p)
  if (Number.isNaN(dias)) return 'Escolha o De e o Até.'
  if (dias < 1) return 'O Até vem antes do De.'
  return dias > MAX_DIAS ? 'No máximo 366 dias.' : ''
}
