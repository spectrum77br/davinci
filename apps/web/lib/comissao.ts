// Vendas › Faturamento › Comissão (M-956, Prévia 168, 15/12/2026): o que é puro (sem tela) da
// components/ComissaoPainel.vue — o formato do servidor (GET /api/comissao, M-955), o texto de cada
// célula, o "Filtrar" do Layout ▾, o Total e quem pode ser lançado. As contas (faturamento, margem,
// comissão, estorno e a foto do mês lançado) são do servidor; aqui só se mostra e se soma.
import { EM_BRANCO, ROTULO_EM_BRANCO, passaCaixas, type OpcaoFiltro } from '~/lib/importacaoFiltros'

export type LinhaComissao = {
  equipe_id: number
  numero: number
  nome: string
  // O Fornecedor da equipe (Cadastros › Venda › Equipe): quem recebe a conta. Sem ele não se lança.
  fornecedor: { id: string; nome: string } | null
  faturamento: number
  // Fração (0,327 = 32,7%), como a Margem da aba Faturamento; null = "—".
  margem: number | null
  // A foto do último dia do mês fechado; null = mês atual (a tela conta agora) ou mês sem foto.
  pendencias: number | null
  // A Comissão (%) do cadastro: 0.4 = 0,40%; null = equipe sem comissão.
  pct: number | null
  comissao: number | null
  // Quanto desconta (positivo); 0 = nada.
  estorno: number
  // O mês dos pedidos do estorno (3 meses antes).
  estorno_mes?: string | null
  a_pagar: number | null
  // Já lançado: o dia e a conta. Os números da linha são os da foto do lançamento.
  pago: { em: string; conta_id?: string | null } | null
}
export type RespostaComissao = { mes: string; linhas: LinhaComissao[] }

export type ItemEstorno = {
  numero: string | null
  loja: string | null
  total: number | null
  situacao: string | null
  aguardando_devolucao_data: string | null
}

export type ChaveComissao = 'equipe' | 'faturamento' | 'pendencias' | 'margem' | 'comissao' | 'estorno' | 'a_pagar'
// As colunas do Layout ▾, na ordem de fábrica. A do Financeiro (a caixinha) é sempre a última e não sai.
export const COLUNAS_COMISSAO: ReadonlyArray<{ chave: ChaveComissao; rotulo: string }> = [
  { chave: 'equipe', rotulo: 'Equipe' },
  { chave: 'faturamento', rotulo: 'Faturamento' },
  { chave: 'pendencias', rotulo: 'Pendências' },
  { chave: 'margem', rotulo: 'Margem' },
  { chave: 'comissao', rotulo: 'Comissão' },
  { chave: 'estorno', rotulo: 'Estorno' },
  { chave: 'a_pagar', rotulo: 'A pagar' },
]

export const VAZIO = '—'
const MESES = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez']

// "2026-12" -> "dez/2026" (como a aba Faturamento).
export function mesCurto(ym: string): string {
  const [y, m] = ym.split('-').map(Number)
  return `${MESES[m - 1]}/${y}`
}
export function mesMais(ym: string, passo: number): string {
  const [y, m] = ym.split('-').map(Number)
  const n = y * 12 + (m - 1) + passo
  return `${Math.floor(n / 12)}-${String((n % 12) + 1).padStart(2, '0')}`
}
// O mês dos pedidos que entram no estorno: 3 meses antes.
export function mesDoEstorno(ym: string): string {
  return mesMais(ym, -3)
}

const centavos = (v: number) => Math.round(v * 100) / 100
export function reais(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return VAZIO
  // + 0: nada de "-R$ 0,00".
  return (centavos(v) + 0).toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' })
}
// A Margem com 1 casa, já arredondada (o "-0,0%" não aparece nem fica vermelho), como na aba Faturamento.
export function pctMargem(v: number | null | undefined): number | null {
  if (v == null || !Number.isFinite(v)) return null
  const pct = Math.round(v * 1000) / 10
  return pct === 0 ? 0 : pct
}
export function textoMargem(v: number | null | undefined): string {
  const pct = pctMargem(v)
  return pct == null ? VAZIO : `${pct.toLocaleString('pt-BR', { minimumFractionDigits: 1, maximumFractionDigits: 1 })}%`
}
export function textoPct(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return VAZIO
  return `${v.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}%`
}
// "2026-12-15" -> "15/12/2026" e "15/12".
export function dataBr(iso: string | null | undefined): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso ?? '')
  return m ? `${m[3]}/${m[2]}/${m[1]}` : VAZIO
}
export function diaMes(iso: string | null | undefined): string {
  return dataBr(iso).slice(0, 5)
}

// O número atrás de cada coluna: ordena as caixas do "Filtrar". Estorno zero = "—".
export function valorDe(l: LinhaComissao, chave: ChaveComissao): number | string | null {
  switch (chave) {
    case 'equipe': return l.nome
    case 'faturamento': return l.faturamento
    case 'pendencias': return l.pendencias
    case 'margem': return pctMargem(l.margem)
    case 'comissao': return l.comissao
    case 'estorno': return l.estorno ? l.estorno : null
    case 'a_pagar': return l.a_pagar
  }
}
export function textoDaCelula(l: LinhaComissao, chave: ChaveComissao): string {
  const v = valorDe(l, chave)
  if (v == null || v === '') return VAZIO
  switch (chave) {
    case 'equipe': return String(v)
    case 'pendencias': return Number(v).toLocaleString('pt-BR')
    case 'margem': return textoMargem(l.margem)
    default: return reais(Number(v))
  }
}

// ── "Filtrar" do Layout ▾: os textos da coluna, com os números pelo valor ("R$ 900,00" antes de
// "R$ 1.000,00") e "(em branco)" no fim. Guarda os DESMARCADOS. ──
const AZ = new Intl.Collator('pt-BR', { numeric: true, sensitivity: 'base' })
const chaveDoFiltro = (l: LinhaComissao, chave: ChaveComissao) => {
  const t = textoDaCelula(l, chave)
  return t === VAZIO ? EM_BRANCO : t
}
export function opcoesDaColuna(linhas: ReadonlyArray<LinhaComissao>, chave: ChaveComissao): OpcaoFiltro[] {
  const vistos = new Map<string, number | string | null>()
  for (const l of linhas) {
    const k = chaveDoFiltro(l, chave)
    if (!vistos.has(k)) vistos.set(k, valorDe(l, chave))
  }
  const branco = vistos.delete(EM_BRANCO)
  const lista = [...vistos]
    .sort(([ta, a], [tb, b]) => (typeof a === 'number' && typeof b === 'number' ? a - b : 0) || AZ.compare(ta, tb))
    .map(([valor]) => ({ valor, rotulo: valor }))
  return branco ? [...lista, { valor: EM_BRANCO, rotulo: ROTULO_EM_BRANCO }] : lista
}
export function passaFiltro(
  l: LinhaComissao, chave: ChaveComissao, desmarcados: ReadonlyArray<string> | undefined, opcoes: ReadonlyArray<OpcaoFiltro>,
): boolean {
  return passaCaixas(chaveDoFiltro(l, chave), desmarcados, opcoes)
}

// ── Total (o que está à vista; a Margem não soma) ──
export type TotalComissao = Record<'faturamento' | 'comissao' | 'estorno' | 'a_pagar', number> & { pendencias: number | null }
export function totalDe(linhas: ReadonlyArray<LinhaComissao>): TotalComissao {
  const soma = (f: (l: LinhaComissao) => number | null) => centavos(linhas.reduce((t, l) => t + (f(l) ?? 0), 0))
  const com = linhas.filter((l) => l.pendencias != null)
  return {
    faturamento: soma((l) => l.faturamento),
    comissao: soma((l) => l.comissao),
    estorno: soma((l) => l.estorno),
    a_pagar: soma((l) => l.a_pagar),
    pendencias: com.length ? com.reduce((t, l) => t + (l.pendencias ?? 0), 0) : null,
  }
}

// ── Financeiro ──
// Tem a caixinha ligada: com valor (o negativo também) e ainda não lançada.
export function podeMarcar(l: LinhaComissao): boolean {
  return !l.pago && !!l.a_pagar
}
export function porQueNaoMarca(l: LinhaComissao): string {
  if (l.pct == null) return 'Preencha a Comissão (%) da equipe em Cadastros › Venda › Equipe.'
  return 'Sem valor para lançar.'
}
export const SEM_FORNECEDOR = 'Escolha o Fornecedor em Cadastros › Venda › Equipe'
export function textoContas(n: number): string {
  return `${n} ${n === 1 ? 'conta' : 'contas'}`
}
// O que vai ao servidor: só as equipes com Fornecedor, cada uma com o valor que a pessoa viu.
export function corpoDoLancamento(mes: string, linhas: ReadonlyArray<LinhaComissao>, vencimento: string) {
  return {
    mes,
    equipes: linhas.filter((l) => podeMarcar(l) && l.fornecedor).map((l) => ({ equipe_id: l.equipe_id, valor_visto: l.a_pagar as number })),
    vencimento,
  }
}
// A frase da recusa é a do servidor; sem ela (a rede caiu), a da tela.
export function fraseDaRecusa(e: any, padrao: string): string {
  const d = e?.data?.detail
  if (d && typeof d === 'object' && !Array.isArray(d)) return String(d.message || d.mensagem || padrao)
  return typeof d === 'string' && d ? d : padrao
}
// O servidor respondeu "não" (4xx): nada foi lançado. Sem resposta ou 5xx, não dá para saber.
export function servidorRecusou(e: any): boolean {
  const s = Number(e?.statusCode ?? e?.status ?? e?.response?.status)
  return s >= 400 && s < 500
}
