// Conciliação — rótulos, cores e formatação compartilhados pela página e pelos
// componentes (aba Pedidos, Extrato do dia, Resumo). Desenho em
// docs/conciliacao-avaliacao.md.

export const SITUACOES: Array<{ key: string; label: string; cls: string }> = [
  { key: 'bateu', label: 'Bateu', cls: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-300' },
  { key: 'aguardando', label: 'Aguardando liberação', cls: 'bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300' },
  { key: 'vencido', label: 'Não liberado (vencido)', cls: 'bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-300' },
  { key: 'recebido_a_menos', label: 'Recebido a menos', cls: 'bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-300' },
  { key: 'recebido_a_mais', label: 'Recebido a mais', cls: 'bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300' },
  { key: 'estornado_depois', label: 'Estornado depois', cls: 'bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-300' },
  { key: 'cancelado', label: 'Cancelado', cls: 'bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-200' },
  { key: 'sem_venda', label: 'Venda não lida', cls: 'bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-200' },
  { key: 'falta_frete', label: 'Falta frete (Melhor Envio)', cls: 'bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300' },
  // 16/10 (revisão, aprovado): pedido que saiu da loja no Bling não some mais — fica marcado
  { key: 'fora_da_loja', label: 'Saiu da conta', cls: 'bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300' },
  // 19/10 (revisão): liberou, mas parte ficou retida em reserva (reclamação/estorno) — não é "bateu"
  { key: 'em_disputa', label: 'Em disputa (retido)', cls: 'bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-300' },
]

export const ETAPAS: Array<{ key: string; label: string; cls: string }> = [
  { key: 'aguardando', label: 'aguardando', cls: 'bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300' },
  { key: 'conciliado', label: 'conciliado', cls: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-300' },
  { key: 'pendencia', label: 'pendência', cls: 'bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-300' },
  { key: 'finalizado', label: 'finalizado', cls: 'bg-slate-200 text-slate-800 dark:bg-slate-700 dark:text-slate-100' },
  { key: 'reaberto', label: 'reaberto', cls: 'bg-violet-100 text-violet-800 dark:bg-violet-900/40 dark:text-violet-300' },
]

// Status de uma linha do extrato na conciliação (Extrato do dia).
export const STATUS_MOV: Record<string, { label: string; cls: string; dot: string }> = {
  automatico: { label: 'casou sozinho', cls: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-300', dot: '●' },
  manual: { label: 'vinculado à mão', cls: 'bg-blue-100 text-blue-800 dark:bg-blue-900/40 dark:text-blue-300', dot: '●' },
  classificado: { label: 'sem pedido, classificado', cls: 'bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-200', dot: '●' },
  anterior: { label: 'pedido anterior ao início', cls: 'bg-slate-200 text-slate-600 dark:bg-slate-700 dark:text-slate-300', dot: '○' },
  pendente: { label: 'pendente', cls: 'bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300', dot: '●' },
  divergente: { label: 'divergente', cls: 'bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-300', dot: '●' },
}

export const TIPOS_MOV: Record<string, string> = {
  venda_liberada: 'Venda liberada',
  mediacao: 'Mediação (reclamação perdida)',
  mediacao_cancelada: 'Mediação cancelada',
  estorno: 'Estorno',
  chargeback: 'Chargeback',
  disputa: 'Disputa',
  reserva_disputa: 'Reserva por reclamação',
  reserva_estorno: 'Reserva pra estorno',
  reserva_frete_devolucao: 'Reserva do frete de devolução',
  reserva_saque: 'Reserva pro saque',
  reserva_pagamento: 'Reserva de pagamento',
  reserva_temu: 'Reserva da Temu (fica no saque e volta)',
  reserva_outra: 'Reserva (outra)',
  fatura_cobrada: 'Fatura do ML cobrada do saldo',
  cobranca_divida: 'Segurado pra pagar a fatura (dívida)',
  saque: 'Saque',
  frete: 'Frete',
  frete_cancelado: 'Frete cancelado',
  frete_devolucao: 'Frete de devolução',
  antecipacao: 'Antecipação',
  saque_confirmado: 'Saque confirmado',
  saque_cancelado: 'Saque cancelado',
  ajuste_shopee: 'Ajuste da Shopee',
  compensacao_shopee: 'Compensação da Shopee',
  ajuste_tiktok: 'Ajuste da TikTok',
  ajuste_amazon: 'Ajuste da Amazon',
  publicidade: 'Publicidade (Ads)',
  credito: 'Crédito',
  imposto: 'Imposto',
  outro: 'Outro',
  fatura_tarifa_venda: 'Fatura: custo por vender',
  fatura_tarifa_cobranca: 'Fatura: custo por cobrar',
  fatura_parcelamento: 'Fatura: taxa de parcelamento',
  fatura_parcelamento_comprador: 'Fatura: parcelamento pago pelo comprador',
  fatura_frete: 'Fatura: Mercado Envios',
  fatura_publicidade: 'Fatura: publicidade',
  fatura_imposto: 'Fatura: ICMS DIFAL',
  fatura_bonificacao: 'Fatura: bonificação (devolução de tarifa)',
  fatura_outro: 'Fatura: outra cobrança',
}

export function fmtMoney(v: number | null | undefined, vazio = '—') {
  if (v === null || v === undefined) return vazio
  if (Math.abs(v) < 0.005) v = 0 // nada de "-0,00"
  return v.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}
export function fmtPct(v: number | null | undefined) {
  if (v === null || v === undefined) return '—'
  return `${(v * 100).toLocaleString('pt-BR', { minimumFractionDigits: 1, maximumFractionDigits: 1 })}%`
}
export function fmtDia(v: string | null | undefined) {
  if (!v) return '—'
  return new Date(v).toLocaleDateString('pt-BR', { day: '2-digit', month: '2-digit' })
}
export function fmtDiaHora(v: string | null | undefined) {
  if (!v) return '—'
  return new Date(v).toLocaleString('pt-BR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })
}
export function fmtHora(v: string | null | undefined) {
  if (!v) return '—'
  return new Date(v).toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' })
}
export function sitCls(key: string) {
  return SITUACOES.find((s) => s.key === key)?.cls || 'bg-slate-200 text-slate-700'
}
export function etapaCls(key: string) {
  return ETAPAS.find((s) => s.key === key)?.cls || 'bg-slate-200 text-slate-700'
}
export function tipoMov(t: string) {
  return TIPOS_MOV[t] || t
}
export function sinal(v: number | null | undefined, cls: { pos: string; neg: string }) {
  if (v === null || v === undefined) return ''
  if (v > 0.005) return cls.pos
  if (v < -0.005) return cls.neg
  return ''
}
// Datas no fuso do navegador (toISOString() é UTC: às 21h de Brasília já seria "amanhã").
function isoLocal(d: Date) {
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}
// '2026-11' → 'Novembro 2026'
export function tituloMes(mes: string) {
  const [ano, m] = mes.split('-')
  const nome = new Date(Number(ano), Number(m) - 1, 1).toLocaleDateString('pt-BR', { month: 'long' })
  return `${nome.charAt(0).toUpperCase()}${nome.slice(1)} ${ano}`
}

// Painéis por mês (Chamados e Conciliação): a lista vem do dia mais novo pro mais velho.
export function porMes<T extends { dia: string }>(dias: T[]): Array<{ mes: string; dias: T[] }> {
  const saida: Array<{ mes: string; dias: T[] }> = []
  for (const d of dias) {
    const mes = d.dia.slice(0, 7)
    const ultimo = saida[saida.length - 1]
    if (ultimo?.mes === mes) ultimo.dias.push(d)
    else saida.push({ mes, dias: [d] })
  }
  return saida
}

export function ontemISO() {
  const d = new Date()
  d.setDate(d.getDate() - 1)
  return isoLocal(d)
}
export function somaDias(iso: string, n: number) {
  const d = new Date(iso + 'T12:00:00')
  d.setDate(d.getDate() + n)
  return isoLocal(d)
}
export function hojeISO() {
  return isoLocal(new Date())
}
// 16/10, revisão: `?dia=` do link do vigia e datas digitadas chegam sem conferência.
// Vale só AAAA-MM-DD que existe no calendário (2026-02-31 viraria 03/03 e não passa).
export function diaValido(v: unknown): v is string {
  return typeof v === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(v) && somaDias(v, 0) === v
}

// ---------------------------------------------------------------------------------
// Rateio de despesa entre pedidos (tarefa 14, aprovada pelo dono em 19/11/2026).
// A linha de despesa sem pedido (Ads da Amazon, ajuste no extrato; Product Ads do ML
// na fatura) é dividida entre pedidos da MESMA loja: a parte de cada um sai só do
// Sobrou e da margem dele (como o ICMS DIFAL e o frete pago fora), sem mexer no
// recebido nem na situação. A linha fica com a classificação 'rateado', que NÃO é um
// botão de classificar: só o diálogo do rateio põe e só o Desfazer tira (o servidor
// recusa o PATCH com 409 `linha_rateada`).
export const CLASSIFICACAO_RATEADO = 'rateado'
export const ROTULO_RATEADO = 'Rateada entre pedidos'
// O rótulo da classificação de uma linha: o servidor não põe 'rateado' na lista de
// rótulos (ela vira os botões), então a tela garante o nome certo.
export function rotuloClassificacao(m: { classificacao: string | null; classificacao_label?: string | null }) {
  if (m.classificacao === CLASSIFICACAO_RATEADO) return ROTULO_RATEADO
  return m.classificacao_label || m.classificacao || ''
}

export type CriterioRateio = 'proporcional' | 'iguais' | 'digitado'
// Os 3 critérios do dono, na ordem dele; o proporcional vem marcado (decisão 1).
export const CRITERIOS_RATEIO: Array<{ key: CriterioRateio; label: string; dica: string }> = [
  { key: 'proporcional', label: 'Proporcional ao valor do pedido', dica: 'pedido maior leva parte maior (pelo total do pedido)' },
  { key: 'iguais', label: 'Partes iguais', dica: 'o mesmo valor para cada pedido; o centavo que sobra vai para o pedido maior' },
  { key: 'digitado', label: 'Digitar o valor de cada pedido', dica: 'a soma tem de bater no centavo com o total' },
]
export function rotuloCriterio(c: string | null | undefined) {
  return CRITERIOS_RATEIO.find((x) => x.key === c)?.label || c || ''
}

// As linhas que o rateio aceita (decisão 8) — o mesmo filtro do servidor, só para a
// tela decidir se oferece "Ou ratear entre pedidos". Quem decide é o servidor.
// Nunca: saque, reserva, fatura do ML cobrada do saldo, segurado pra dívida, imposto
// (o DIFAL vai pro pedido), crédito, linha com pedido, pedido anterior ao início.
const TIPOS_QUE_NAO_SE_RATEIAM = new Set(['saque', 'saque_confirmado', 'saque_cancelado', 'fatura_cobrada', 'cobranca_divida', 'imposto'])
const CLASSIFICACOES_QUE_SE_RATEIAM = new Set(['', 'publicidade', 'ajuste', 'outro'])
export function podeRatear(m: { tipo: string; pedido_bling: string | null; classificacao: string | null; status?: string; debito: number | null; credito: number | null }) {
  if (m.pedido_bling || m.status === 'anterior') return false
  if (Math.round(((m.debito || 0) - (m.credito || 0)) * 100) <= 0) return false
  if (m.tipo.startsWith('reserva_') || TIPOS_QUE_NAO_SE_RATEIAM.has(m.tipo)) return false
  return CLASSIFICACOES_QUE_SE_RATEIAM.has(m.classificacao || '')
}

// Uma linha de despesa no diálogo (o GET /despesas-sem-pedido; a linha do Extrato e a
// origem de um rateio desfeito viram a mesma coisa). `valor` = débito − crédito.
export type LinhaDespesa = {
  id: string
  origem?: string | null
  tipo: string
  tipo_label?: string | null
  data: string | null
  descricao: string | null
  valor: number
  classificacao?: string | null
  dia_fechado?: boolean
  // débito de ajuste com crédito de MESMO valor no mesmo dia: provavelmente se anulam (aviso, não bloqueia)
  tem_credito_igual?: boolean
}
export function linhaDoMovimento(m: { id: string; origem?: string | null; tipo: string; tipo_label?: string | null; data: string | null; descricao: string | null; debito: number | null; credito: number | null; classificacao?: string | null }, diaFechado = false): LinhaDespesa {
  return {
    id: m.id,
    origem: m.origem ?? null,
    tipo: m.tipo,
    tipo_label: m.tipo_label || tipoMov(m.tipo),
    data: m.data,
    descricao: m.descricao,
    valor: Math.round(((m.debito || 0) - (m.credito || 0)) * 100) / 100,
    classificacao: m.classificacao ?? null,
    dia_fechado: diaFechado,
  }
}

// O rateio como o servidor devolve (GET /rateios, GET /rateios/{id}, POST /rateios).
// 17/12 (M-1082): numeroloja = o nº do pedido na plataforma (o que a tela mostra)
export type ParteRateio = { pedido_id?: string | null; pedido_bling: string; numeroloja?: string | null; base?: number | null; valor: number; situacao?: string | null; situacao_label?: string | null; ativa?: boolean; cancelado?: boolean }
// `movimento_id` é a ligação com a linha; o resto é a FOTO da linha na hora do rateio
export type OrigemRateio = { id?: string; movimento_id?: string | null; origem?: string | null; tipo?: string | null; tipo_label?: string | null; data?: string | null; descricao?: string | null; descricao_linha?: string | null; valor: number; orfa?: boolean }
export type Rateio = {
  id: string
  integration_id?: string | null
  loja?: string | null
  ativo?: boolean
  valor_total: number
  criterio: CriterioRateio
  criterio_label?: string | null
  n_pedidos?: number
  n_linhas?: number
  periodo_de?: string | null
  periodo_ate?: string | null
  descricao?: string | null
  criado_por?: string | null
  criado_em?: string | null
  desfeito_por?: string | null
  desfeito_em?: string | null
  desfeito_motivo?: string | null
  origens?: OrigemRateio[]
  partes?: ParteRateio[]
  avisos?: { tem_pedido_cancelado?: boolean; pedidos_cancelados?: string[]; orfao?: boolean } | null
  tem_pedido_cancelado?: boolean
  orfao?: boolean
}
// O rateio ativo de uma linha do Extrato (vem junto da linha): a caixa da linha rateada.
export type RateioDaLinha = {
  id: string
  valor_total: number
  criterio: CriterioRateio
  criterio_label?: string | null
  descricao?: string | null
  n_pedidos?: number
  criado_por?: string | null
  criado_em?: string | null
}
// O bloco "Rateios recebidos" do Raio-X: a parte DESTE pedido em cada rateio ativo.
export type RateioRecebido = {
  rateio_id: string
  valor: number
  base?: number | null
  descricao?: string | null
  criado_por?: string | null
  criado_em?: string | null
  criterio?: CriterioRateio | null
  criterio_label?: string | null
  valor_total?: number | null
  periodo_de?: string | null
  periodo_ate?: string | null
  n_pedidos?: number | null
  n_linhas?: number | null
  origens?: OrigemRateio[]
  avisos?: { tem_pedido_cancelado?: boolean; orfao?: boolean } | null
  tem_pedido_cancelado?: boolean
  // os nº dos pedidos do rateio que deixaram de ser venda depois (a chave do Refazer)
  pedidos_cancelados?: string[]
  // 17/12 (M-1083): os mesmos pelo nº na plataforma, na mesma ordem (o que a tela mostra)
  pedidos_cancelados_plataforma?: string[]
  // ESTE pedido deixou de ser venda depois do rateio
  este_cancelado?: boolean
  orfao?: boolean
}
// A lista do GET /rateios, venha ela como lista ou dentro de `rateios`/`itens`.
export function listaDeRateios(r: unknown): Rateio[] {
  const o = r as Record<string, unknown> | unknown[] | null
  const l = Array.isArray(o) ? o : o && typeof o === 'object' ? (o.rateios ?? o.itens ?? o.items) : null
  return Array.isArray(l) ? (l.filter((x) => x && typeof x === 'object' && (x as Rateio).id) as Rateio[]) : []
}
// Um pedido do rateio foi cancelado/devolvido/saiu da loja depois (decisão 6): a parte
// fica nele e a tela oferece Refazer. Nada é redistribuído sozinho.
export function temPedidoCancelado(r: { tem_pedido_cancelado?: boolean; avisos?: { tem_pedido_cancelado?: boolean } | null } | null | undefined) {
  return !!(r?.tem_pedido_cancelado || r?.avisos?.tem_pedido_cancelado)
}
export function rateioOrfao(r: { orfao?: boolean; avisos?: { orfao?: boolean } | null } | null | undefined) {
  return !!(r?.orfao || r?.avisos?.orfao)
}
// "Rateada entre 3 pedidos por fulana em 19/11 10:30"
export function textoRateada(n: number | null | undefined, por: string | null | undefined, em: string | null | undefined) {
  const quantos = n ? `entre ${n} pedido${n === 1 ? '' : 's'}` : 'entre pedidos'
  return `Rateada ${quantos}${por ? ` por ${por}` : ''}${em ? ` em ${fmtDiaHora(em)}` : ''}`
}
// "Publicidade (Ads) 12/11 · Ajuste da Amazon 13/11" (até 3; depois "+N")
export function resumoOrigens(origens: OrigemRateio[] | null | undefined) {
  const l = origens || []
  const partes = l.slice(0, 3).map((o) => [o.tipo_label || (o.tipo ? tipoMov(o.tipo) : 'linha'), o.data ? fmtDia(o.data) : ''].filter(Boolean).join(' '))
  if (l.length > 3) partes.push(`+${l.length - 3}`)
  return partes.join(' · ')
}

// O id da loja pelo nome (o rateio usa o id; o resto da Conciliação, o nome).
export async function idDaLoja(api: (url: string, opts?: any) => Promise<any>, conta: string): Promise<string | null> {
  const r = await api('/api/conciliacao/lojas')
  const lojas: Array<{ conta: string; integration_id: string }> = Array.isArray(r?.lojas) ? r.lojas : []
  return lojas.find((l) => l.conta === conta)?.integration_id || null
}

export const URL_RATEIOS = '/api/conciliacao/rateios'
export function urlRateio(id: string) {
  return `${URL_RATEIOS}/${encodeURIComponent(id)}`
}
export function urlDesfazerRateio(id: string) {
  return `${urlRateio(id)}/desfazer`
}
// Desfazer pede motivo (decisão 5: strip, pelo menos 3 letras; o servidor confere de novo).
export const MOTIVO_DESFAZER_MIN = 3
export function problemaDoMotivo(motivo: string | null | undefined): string | null {
  const t = (motivo || '').trim()
  if (!t) return 'Escreva o motivo para desfazer o rateio.'
  if (t.length < MOTIVO_DESFAZER_MIN) return `O motivo precisa de pelo menos ${MOTIVO_DESFAZER_MIN} letras.`
  return null
}
// O aviso depois do Desfazer: a linha que volta sem destino reabre o dia fechado dela.
export function textoDesfeito(r: { dias_reabertos?: string[] | null } | null | undefined) {
  const dias = (r?.dias_reabertos || []).filter(Boolean)
  if (!dias.length) return 'As linhas voltaram como estavam e o Sobrou dos pedidos foi refeito.'
  const lista = dias.map((d) => fmtDia(`${d}T12:00:00`)).join(', ')
  return `A linha voltou sem destino e o dia ${lista} foi reaberto: classifique ou vincule para fechar de novo.`
}

// As recusas do rateio em frase simples (o `detail.code` do servidor). A frase do
// servidor manda quando vem; esta é a reserva.
export const ERROS_RATEIO: Record<string, string> = {
  rodada_em_andamento: 'O robô está recalculando esta conta agora. Espere um minuto e tente de novo.',
  linha_rateada: 'Esta linha já está rateada entre pedidos (alguém fez agora, ou em outra aba). Leia de novo; para mudar, desfaça o rateio primeiro.',
  linha_nao_rateavel: 'Uma ou mais linhas escolhidas não podem ser rateadas.',
  ja_desfeito: 'Este rateio já tinha sido desfeito (talvez por outra pessoa). Leia de novo.',
  motivo_obrigatorio: 'Escreva o motivo para desfazer (pelo menos 3 letras).',
  rateio_nao_encontrado: 'Rateio não encontrado: leia de novo.',
  sem_pedidos: 'Nenhum pedido no período: a despesa continua nas Cobranças.',
  pedido_nao_pode_receber: 'Um ou mais pedidos deixaram de ser venda (cancelado, devolvido, estornado, saiu da conta ou venda não lida) e não recebem parte.',
  pedido_nao_encontrado: 'Um ou mais pedidos não existem na Conciliação ou são de outra conta.',
  pedido_repetido: 'O mesmo pedido apareceu duas vezes na lista.',
  base_zero: 'Algum pedido não tem valor total: tire o pedido ou use partes iguais.',
  soma_nao_bate: 'A soma das partes não bate com o total no centavo.',
  parte_invalida: 'Toda parte tem de ser maior que zero.',
  forbidden: 'Você não tem permissão para ratear (pede Conciliação › editar).',
}
// Nestes a nossa frase diz mais que a do servidor ("rodada em andamento, tente em instantes").
const FRASE_DA_TELA = new Set(['rodada_em_andamento', 'forbidden'])
export type ErroRateio = { code: string | null; texto: string; detalhes: string[] }
function statusDe(e: any): number | null {
  const s = e?.status ?? e?.statusCode ?? e?.response?.status
  return typeof s === 'number' ? s : null
}
// Um item da lista que vem junto da recusa (linhas ou pedidos com o motivo de cada um).
function detalheEmTexto(x: unknown): string {
  if (typeof x === 'string' || typeof x === 'number') return String(x)
  if (!x || typeof x !== 'object') return ''
  const o = x as Record<string, unknown>
  // 17/12 (M-1083): o pedido pelo nº na plataforma (sem ele, o nº de hoje)
  const quem = [o.numeroloja || o.pedido_bling, o.numero, o.descricao, o.tipo_label, o.data ? fmtDia(String(o.data)) : null].filter((v) => v !== null && v !== undefined && v !== '').join(' ')
  const porque = o.motivo ?? o.message ?? o.mensagem ?? o.msg
  return [quem, porque].filter(Boolean).join(': ')
}
// Uma linha da recusa (409 linha_rateada manda só o id; 422 linha_nao_rateavel manda
// {id, motivo, ...}) como ela aparece na tela: o id não aparece em lugar nenhum dela.
function linhaEmTexto(x: unknown, nomeDaLinha: (id: string) => string | null): string {
  const o = x && typeof x === 'object' ? (x as Record<string, unknown>) : null
  const id = typeof x === 'string' || typeof x === 'number' ? String(x) : o && o.id != null ? String(o.id) : null
  const nome = id ? nomeDaLinha(id) : null
  if (!nome) return o ? detalheEmTexto(o) : 'uma linha que não está nesta lista'
  const porque = o ? o.motivo ?? o.message ?? o.mensagem : null
  return [nome, porque].filter(Boolean).join(': ')
}
// O erro da API em frase + a lista do porquê. Com `nomeDaLinha`, as linhas da recusa
// saem como estão na tela (data, tipo, valor) no lugar do id. PURA.
export function erroDoRateio(e: any, reserva = 'Não consegui fazer o rateio agora.', nomeDaLinha?: (id: string) => string | null): ErroRateio {
  const d = e?.data?.detail
  const st = statusDe(e)
  // validação do FastAPI (lista de campos)
  if (Array.isArray(d)) {
    return { code: null, texto: 'Algum campo foi recusado pelo servidor.', detalhes: d.map(detalheEmTexto).filter(Boolean) }
  }
  const obj = d && typeof d === 'object' ? (d as Record<string, unknown>) : null
  const code = obj && typeof obj.code === 'string' ? obj.code : st === 403 ? 'forbidden' : null
  const doServidor = obj ? [obj.message, obj.mensagem, obj.detail].find((v) => typeof v === 'string' && v.trim()) as string | undefined : typeof d === 'string' && d.trim() ? d : undefined
  const detalhes: string[] = []
  // "detalhes" ([{pedido_bling, motivo}]) diz mais que "pedidos" (só os nºs): vale ele
  const comDetalhes = Array.isArray(obj?.detalhes)
  // 17/12 (M-1083): "pedidos_plataforma"/"faltando_plataforma" (o nº na plataforma), quando
  // vierem, no lugar de "pedidos"/"faltando"
  const naPlataforma: Record<string, string> = { pedidos: 'pedidos_plataforma', faltando: 'faltando_plataforma' }
  for (const k of ['linhas', comDetalhes ? 'detalhes' : 'pedidos', 'faltando', 'sobrando', 'motivos', 'itens']) {
    const alt = naPlataforma[k]
    const lista = alt && Array.isArray(obj?.[alt]) ? obj?.[alt] : obj?.[k]
    if (Array.isArray(lista)) detalhes.push(...lista.map((x) => (k === 'linhas' && nomeDaLinha ? linhaEmTexto(x, nomeDaLinha) : detalheEmTexto(x))).filter(Boolean))
  }
  const texto = (code && FRASE_DA_TELA.has(code) ? ERROS_RATEIO[code] : null) || doServidor?.trim() || (code && ERROS_RATEIO[code]) || reserva
  return { code, texto, detalhes }
}
// A resposta não chegou (rede, 5xx): o rateio pode ter sido gravado.
export function respostaIncerta(e: any) {
  const st = statusDe(e)
  return !st || st >= 500
}
