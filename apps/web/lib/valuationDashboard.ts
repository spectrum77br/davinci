// Financeiro › Valuation › aba Dashboard (M-1064, Prévia 156, 17/12/2026): as contas da tela, sem
// Vue, para o componente (components/ValuationDashboard.vue) e o teste (tests/valuation-dashboard-m1064.cjs).
// Os números vêm prontos das duas rotas (M-1062 GET /api/financeiro/valuation/dashboard e M-1063
// GET /api/financeiro/valuation/dashboard/horario); aqui só a barra de cada dia/mês, os rótulos e a
// geometria dos gráficos — SEMPRE EM BARRAS (regra do dono), SVG à mão como o Marketing › Desempenho
// (utils/desempenho.ts geomBarras), com a linha do zero: a rentabilidade negativa desce abaixo dela.

export type Agrupar = 'dia' | 'mes'
export type Totais = {
  faturamento: number
  rentabilidade: number
  rentabilidade_pct: number | null
  custo_vendido: number
  estoque_fim: number | null
  pct_vendido: number | null
  meses_para_vender: number | null
  pedidos: number
}
export type Ponto = {
  data: string
  faturamento: number
  rentabilidade: number
  base: number
  custo_vendido: number
  pedidos: number
}
export type Serie = Totais & { chave: string; nome: string; pontos: Ponto[] }
export type Dashboard = {
  inicio: string
  fim: string
  agrupar: Agrupar
  comparar: string[]
  opcoes: { plataformas: { codigo: string; nome: string }[]; centros: { id: string; nome: string }[]; produtos: string[] }
  totais: Totais
  series: Serie[]
}
export type Hora = { hora: number; valor: number; pedidos: number; pct: number }
export type HorarioSerie = { chave: string; nome: string; horas: Hora[]; melhores: number[] }
export type Horario = {
  series: HorarioSerie[]
  pedidos: number
  horas: Hora[]
  fortes: number[]
  pct_fortes: number
  fracas: number[]
}

export const ROTA_DASHBOARD = '/api/financeiro/valuation/dashboard'
export const ROTA_HORARIO = '/api/financeiro/valuation/dashboard/horario'
export const CHAVE_TOTAL = 'total'
export const CHAVE_OUTROS = 'outros'
export const DIAS_PADRAO = 30
export const PERIODOS = [7, 15, 30, 90, 180, 365]
export const DIAS_MAX = 731 // o mesmo teto da rota (valuation_dashboard.DIAS_MAX)

export type Indicador = 'faturamento' | 'rentabilidade' | 'rentabilidade_pct' | 'pct_vendido'
export const INDICADORES: { valor: Indicador; nome: string; formato: 'brl' | 'pct' }[] = [
  { valor: 'faturamento', nome: 'Faturamento', formato: 'brl' },
  { valor: 'rentabilidade', nome: 'Rentabilidade', formato: 'brl' },
  { valor: 'rentabilidade_pct', nome: 'Rentabilidade %', formato: 'pct' },
  { valor: 'pct_vendido', nome: '% vendido do estoque', formato: 'pct' },
]
// As cores fixas dos indicadores sem Comparar (Faturamento roxo, Rentabilidade verde,
// Rentabilidade % azul, % vendido laranja) e as das séries com Comparar ("Outros" cinza).
export const COR_INDICADOR: Record<Indicador, string> = {
  faturamento: '#7c3aed',
  rentabilidade: '#16a34a',
  rentabilidade_pct: '#2563eb',
  pct_vendido: '#ea580c',
}
export const CORES_SERIES = ['#7c3aed', '#16a34a', '#2563eb', '#ea580c', '#db2777']
export const COR_OUTROS = '#9ca3af'
export function corDaSerie(chave: string, i: number): string {
  return chave === CHAVE_OUTROS ? COR_OUTROS : CORES_SERIES[i % CORES_SERIES.length]
}

export type Dimensao = 'centro' | 'plataforma' | 'produto'
export const COMPARAR: { valor: Dimensao; nome: string }[] = [
  { valor: 'centro', nome: 'Centro de custo' },
  { valor: 'plataforma', nome: 'Plataforma' },
  { valor: 'produto', nome: 'Produto' },
]

export function rotuloIndicadores(marcados: readonly string[]): string {
  if (marcados.length === INDICADORES.length) return 'Indicadores: todos'
  return `Indicadores: ${marcados.length}`
}
/** "Comparar: Produto + Plataforma", na ordem em que foram marcados; nenhum: "Comparar". */
export function rotuloComparar(escolhidos: readonly string[]): string {
  const nomes = escolhidos.map((v) => COMPARAR.find((c) => c.valor === v)?.nome).filter(Boolean)
  return nomes.length ? `Comparar: ${nomes.join(' + ')}` : 'Comparar'
}
/** O rótulo de um filtro de lista: "Plataforma", "Plataforma: Shopee" ou "Plataforma: 3". */
export function rotuloFiltro(titulo: string, escolhidos: readonly string[], nome: (v: string) => string): string {
  if (!escolhidos.length) return titulo
  if (escolhidos.length === 1) return `${titulo}: ${nome(escolhidos[0])}`
  return `${titulo}: ${escolhidos.length}`
}

export type Parametros = {
  inicio: string
  fim: string
  agrupar?: Agrupar
  comparar: readonly string[]
  plataformas: readonly string[]
  centros: readonly string[]
  produtos: readonly string[]
}
/** A consulta das duas rotas: as listas como chave repetida (iguais nas duas); o /horario sem o
 *  agrupar. */
export function consulta(p: Parametros): string {
  const q = new URLSearchParams()
  q.set('inicio', p.inicio)
  q.set('fim', p.fim)
  if (p.agrupar) q.set('agrupar', p.agrupar)
  for (const v of p.comparar) q.append('comparar', v)
  for (const v of p.plataformas) q.append('plataformas', v)
  for (const v of p.centros) q.append('centros', v)
  for (const v of p.produtos) q.append('produtos', v)
  return q.toString()
}

/** O período dos últimos `dias` até `hoje` (AAAA-MM-DD). */
export function ultimosDias(dias: number, hoje: string): { inicio: string; fim: string } {
  const [y, m, d] = hoje.split('-').map(Number)
  const ini = new Date(Date.UTC(y, m - 1, d - (dias - 1)))
  return { inicio: ini.toISOString().slice(0, 10), fim: hoje }
}
export function problemaDasDatas(de: string, ate: string): string | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(de) || !/^\d{4}-\d{2}-\d{2}$/.test(ate)) return 'Escolha as duas datas.'
  if (de > ate) return 'A data inicial vem depois da final.'
  const dias = (Date.parse(`${ate}T00:00:00Z`) - Date.parse(`${de}T00:00:00Z`)) / 86_400_000 + 1
  if (dias > DIAS_MAX) return `Escolha um período de até ${DIAS_MAX} dias.`
  return null
}

/** A barra de um dia/mês da série. Rentabilidade % = rentabilidade ÷ base; % vendido = custo vendido
 *  do ponto ÷ (custo vendido + estoque que sobrou da série) — as barras somam o card. Sem estoque
 *  (null) ou sem base: sem barra (null). */
export function valorDoPonto(ind: Indicador, p: Ponto, s: Serie): number | null {
  if (ind === 'faturamento') return p.faturamento
  if (ind === 'rentabilidade') return p.rentabilidade
  if (ind === 'rentabilidade_pct') return p.base ? (p.rentabilidade / p.base) * 100 : null
  if (s.estoque_fim == null) return null
  const divisor = s.custo_vendido + s.estoque_fim
  return divisor > 0 ? (p.custo_vendido / divisor) * 100 : null
}

export function rotuloData(iso: string, agrupar: Agrupar): string {
  const [y, m, d] = iso.split('-')
  if (agrupar === 'mes') {
    const nome = new Date(Number(y), Number(m) - 1, 1).toLocaleDateString('pt-BR', { month: 'short' }).replace('.', '')
    return `${nome}/${y.slice(2)}`
  }
  return `${d}/${m}`
}
export const hh = (h: number) => `${String(h).padStart(2, '0')}h`
export function horasTexto(horas: readonly number[]): string {
  return horas.length ? horas.map(hh).join(', ') : '—'
}
/** As 3 horas de maior valor do conjunto (a linha Total da tabela), em ordem de hora, como os
 *  "melhores" de cada série da rota. */
export function melhoresDoConjunto(horas: readonly Hora[]): number[] {
  return [...horas].filter((h) => h.valor > 0).sort((a, b) => b.valor - a.valor || a.hora - b.hora).slice(0, 3)
    .map((h) => h.hora).sort((a, b) => a - b)
}

export function fmtBRL(n: number | null | undefined): string {
  if (n == null || !Number.isFinite(n)) return '—'
  return n.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' })
}
export function fmtPct(n: number | null | undefined, casas = 1): string {
  if (n == null || !Number.isFinite(n)) return '—'
  return `${n.toLocaleString('pt-BR', { minimumFractionDigits: casas, maximumFractionDigits: casas })}%`
}
export function fmtMeses(n: number | null | undefined): string {
  if (n == null || !Number.isFinite(n)) return '—'
  const t = n.toLocaleString('pt-BR', { minimumFractionDigits: 1, maximumFractionDigits: 1 })
  return `${t} ${n < 2 ? 'mês' : 'meses'}` // "0,9 mês", "5,7 meses"
}
export function fmtValor(ind: Indicador, n: number | null | undefined): string {
  return INDICADORES.find((i) => i.valor === ind)?.formato === 'pct' ? fmtPct(n) : fmtBRL(n)
}
/** O valor do eixo, curto: R$ 1,2 mi · R$ 35 mil · 12%. */
export function fmtEixo(n: number, formato: 'brl' | 'pct'): string {
  if (formato === 'pct') return `${Math.round(n).toLocaleString('pt-BR')}%`
  const a = Math.abs(n)
  if (a >= 1e6) return `R$ ${(n / 1e6).toLocaleString('pt-BR', { maximumFractionDigits: 1 })} mi`
  if (a >= 1e3) return `R$ ${Math.round(n / 1e3).toLocaleString('pt-BR')} mil`
  return `R$ ${Math.round(n).toLocaleString('pt-BR')}`
}

// ── a geometria das barras ──────────────────────────────────────────────────
export type Barra = { s: number; i: number; x: number; y: number; w: number; h: number; v: number }
export type Geometria = {
  W: number
  H: number
  PAD: { t: number; r: number; b: number; l: number }
  barras: Barra[]
  zeroY: number
  yMax: number
  yMin: number
  passo: number
}
/** Barras lado a lado: `valores[s][i]` = a série s no dia/mês i (null = sem barra). O eixo vai do
 *  menor (ou 0) ao maior (ou 0): o negativo desce abaixo da linha do zero. */
export function geomBarrasGrupo(
  valores: readonly (readonly (number | null)[])[],
  W = 720,
  H = 180,
  PAD = { t: 8, r: 8, b: 22, l: 64 },
): Geometria {
  let yMax = 0
  let yMin = 0
  for (const serie of valores) {
    for (const v of serie) {
      if (v == null || !Number.isFinite(v)) continue
      if (v > yMax) yMax = v
      if (v < yMin) yMin = v
    }
  }
  if (yMax === yMin) yMax = yMin + 1
  const iw = W - PAD.l - PAD.r
  const ih = H - PAD.t - PAD.b
  const escala = ih / (yMax - yMin)
  const zeroY = PAD.t + yMax * escala
  const n = Math.max(0, ...valores.map((s) => s.length))
  const k = Math.max(1, valores.length)
  const passo = n ? iw / n : iw
  const grupo = 0.8 * passo
  const w = grupo / k
  const barras: Barra[] = []
  valores.forEach((serie, s) => {
    serie.forEach((v, i) => {
      if (v == null || !Number.isFinite(v)) return
      const h = Math.abs(v) * escala
      barras.push({ s, i, x: PAD.l + i * passo + (passo - grupo) / 2 + s * w, y: v >= 0 ? zeroY - h : zeroY, w, h, v })
    })
  })
  return { W, H, PAD, barras, zeroY, yMax, yMin, passo }
}
/** Quais rótulos do eixo x aparecem (no máximo ~12, sempre o primeiro e o último). */
export function rotulosVisiveis(n: number, max = 12): boolean[] {
  const a = Math.max(1, Math.ceil(n / max))
  return Array.from({ length: n }, (_, i) => i % a === 0 || i === n - 1)
}

// ── a tabela ────────────────────────────────────────────────────────────────
export const COLUNAS = [
  { chave: 'serie', rotulo: 'Série' },
  { chave: 'pedidos', rotulo: 'Pedidos válidos' },
  { chave: 'faturamento', rotulo: 'Faturamento' },
  { chave: 'rentabilidade', rotulo: 'Rentabilidade' },
  { chave: 'rentabilidade_pct', rotulo: 'Rentabilidade %' },
  { chave: 'pct_vendido', rotulo: '% vendido do estoque' },
  { chave: 'meses', rotulo: 'Meses para vender o estoque' },
  { chave: 'melhores', rotulo: 'Melhores horários' },
] as const
export type Linha = { chave: string; nome: string; totais: Totais; melhores: number[] | null; total?: boolean }
/** As linhas: uma por série (a "melhores" da /horario pela chave) e, com Comparar, a linha Total. */
export function linhasDaTabela(d: Dashboard | null, h: Horario | null): Linha[] {
  if (!d) return []
  const melhores = (chave: string) => h?.series.find((s) => s.chave === chave)?.melhores ?? null
  const linhas: Linha[] = d.series.map((s) => ({ chave: s.chave, nome: s.nome, totais: s, melhores: melhores(s.chave) }))
  if (d.series.length !== 1 || d.series[0].chave !== CHAVE_TOTAL) {
    linhas.push({ chave: '__total', nome: 'Total', totais: d.totais, melhores: h ? melhoresDoConjunto(h.horas) : null, total: true })
  }
  return linhas
}
export function textoDaCelula(l: Linha, coluna: string): string {
  const t = l.totais
  switch (coluna) {
    case 'serie': return l.nome
    case 'pedidos': return t.pedidos.toLocaleString('pt-BR')
    case 'faturamento': return fmtBRL(t.faturamento)
    case 'rentabilidade': return fmtBRL(t.rentabilidade)
    case 'rentabilidade_pct': return fmtPct(t.rentabilidade_pct)
    case 'pct_vendido': return fmtPct(t.pct_vendido)
    case 'meses': return fmtMeses(t.meses_para_vender)
    case 'melhores': return l.melhores ? horasTexto(l.melhores) : '—'
    default: return ''
  }
}
