// M-754 (Prévia 143, aprovada pelo dono com fotos, 11/12/2026) — Compras: o campo Fornecedor do
// lote e a seção Pagamento da janela "Fechar lote AG299". As regras, sem tela (testadas em
// tests/importacao-m754.cjs). O servidor é o da M-753 (routers/importacao.py):
//  - GET /api/importacao/fornecedores — a lista (Cadastros › Financeiro › Fornecedor, só id e nome);
//  - GET /api/importacao/lotes/{id}/fechar → `pagamento` (o Fornecedor do lote, Frete %, realizado,
//    o frete e o total em US$, o centro de custo, a observação, se já há conta);
//  - POST /api/importacao/lotes/{id}/fechar/contas-previa {parcelas, vencimento} → as contas;
//  - POST /api/importacao/lotes/{id}/fechar com `pagamento` {fornecedor_id, destino, prazo}.
// Com Frete %: Planilha de frete OU Contas › Pagar (uma de cada vez). Sem: Contas › Pagar sempre.
// Na Contas: o Fornecedor (é ele quem recebe), o prazo (À vista, uma conta; Parcelado, mensal) e
// "Contas que serão lançadas".
// M-876 (14/12/2026, pedido do dono): o Fornecedor só é pedido na Contas. Na Planilha de frete o
// campo não aparece e o lote fecha sem ele (servidor da M-875; o que o lote já tem vai junto).
import { textoFretePct } from '~/lib/importacaoLote'

export type Fornecedor = { id: string; nome: string }

/** GET /api/importacao/lotes/{id}/fechar → `pagamento`. Números em texto ("59359.92"). */
export type PagamentoDaPrevia = {
  fornecedor_id: string | null
  fornecedor: string | null
  frete_pct: string | number | null
  tem_frete: boolean
  transportadora: string | null
  realizado: string | number | null
  frete_usd: string | number | null
  total_usd: string | number | null
  centro_custo: string | null
  observacao: string
  conta_lancada: boolean
  pagamento_destino?: string | null
}

export type Destino = 'frete' | 'contas'
export type ModoPrazo = 'avista' | 'parcelado'
/** O que a pessoa escolheu na seção. `parcelas` é o texto do campo (só no Parcelado). */
export type EstadoPagamento = {
  fornecedor: Fornecedor | null
  destino: Destino | null
  modo: ModoPrazo
  vencimento: string
  parcelas: string
}
/** Uma linha de "Contas que serão lançadas" (POST …/contas-previa). */
export type ContaPrevista = { parcela: string; vencimento: string; valor: string | number }

export const PARCELAS_MIN = 2
export const PARCELAS_MAX = 120
// M-1103 (Financeiro passo 3, 18/12/2026): o campo e os textos dizem "Parceiro" (Fornecedor e Cliente
// viraram o Parceiro). Nomes internos (fornecedor_id, *_FORNECEDOR) não mudam.
export const VAZIO_FORNECEDOR = 'Escolher parceiro'
export const ROTULO_FORNECEDOR = 'Parceiro *'
export const DICA_FORNECEDOR = '(vem do campo Parceiro do lote)'
export const TITULO_PLANILHA = 'Planilha de frete'
export const TITULO_CONTAS = 'Contas › Pagar'
export const TITULO_SO_CONTAS = 'Vai para Contas › Pagar'
export const ROTULO_PRAZO = 'Prazo de pagamento *'
export const BOTAO_AVISTA = 'À vista (uma conta)'
export const BOTAO_PARCELADO = 'Parcelado (mensal)'
export const ROTULO_VENCIMENTO = 'Vencimento *'
export const ROTULO_PARCELAS = 'Parcelas *'
export const ROTULO_PRIMEIRO = '1º vencimento *'
export const TITULO_PREVIA = 'Contas que serão lançadas:'
export const TEXTO_JA_LANCADAS = 'As contas deste lote já foram lançadas na Contas › Pagar.'
export const FALTA_FORNECEDOR = 'Escolha o parceiro do lote.'
export const FALTA_DESTINO = 'Escolha o pagamento: Planilha de frete ou Contas › Pagar.'
export const FALTA_REALIZADO = 'Preencha o Valor realizado do lote antes de fechar.'
export const FALTA_VENCIMENTO = 'Informe o vencimento.'
export const FALTA_PARCELAS = `Parcelas: de ${PARCELAS_MIN} a ${PARCELAS_MAX}.`

const numero = (v: unknown): number | null => {
  if (v == null || v === '') return null
  const n = Number(v)
  return Number.isFinite(n) ? n : null
}
const duasCasas = (n: number) => n.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

/** "R$ 59.359,92" (vazio = R$ 0,00). */
export function textoReais(v: unknown): string {
  return `R$ ${duasCasas(numero(v) ?? 0)}`
}
/** "US$ 1.595,70" (vazio = US$ 0,00). */
export function textoDolar(v: unknown): string {
  return `US$ ${duasCasas(numero(v) ?? 0)}`
}
/** "18%". */
export function textoPct(fretePct: unknown): string {
  return `${textoFretePct(fretePct) || '0'}%`
}
/** "10/01/2027". */
export function textoDataBr(iso: string | null | undefined): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso ?? ''))
  return m ? `${m[3]}/${m[2]}/${m[1]}` : ''
}
/** A Parcela da conta: "1/3"; a conta à vista ("—") é "Só conta". */
export function textoParcela(parcela: string | null | undefined): string {
  const p = String(parcela ?? '').trim()
  return !p || p === '—' ? 'Só conta' : p
}

/** Busca na lista: sem acento, sem maiúscula, por pedaço do nome. */
export function semAcento(texto: string): string {
  return String(texto ?? '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().trim()
}
export function filtrarFornecedores(lista: readonly Fornecedor[], busca: string): Fornecedor[] {
  const q = semAcento(busca)
  return q ? lista.filter((f) => semAcento(f.nome).includes(q)) : [...lista]
}

export function semRealizado(p: Pick<PagamentoDaPrevia, 'realizado'>): boolean {
  return (numero(p.realizado) ?? 0) <= 0
}

/** "Pagamento * — o lote tem Frete % (18%)" ou "Pagamento — o lote não tem Frete %: …". */
export function rotuloPagamento(p: Pick<PagamentoDaPrevia, 'tem_frete' | 'frete_pct'>): string {
  return p.tem_frete
    ? `Pagamento * — o lote tem Frete % (${textoPct(p.frete_pct)})`
    : 'Pagamento — o lote não tem Frete %: o parceiro recebe ao finalizar a entrega'
}

/** A Planilha de frete: "O frete do lote, US$ 1.595,70 (18% de US$ 8.865,00), entra no Saldo a
 * pagar da aba Frete, na transportadora king." (sem transportadora, sem o fim). */
export function textoPlanilha(p: Pick<PagamentoDaPrevia, 'frete_usd' | 'frete_pct' | 'total_usd' | 'transportadora'>): string {
  const onde = String(p.transportadora ?? '').trim()
  return `O frete do lote, ${textoDolar(p.frete_usd)} (${textoPct(p.frete_pct)} de ${textoDolar(p.total_usd)}), entra no Saldo a pagar da aba Frete${onde ? `, na transportadora ${onde}` : ''}.`
}

/** A Contas › Pagar: "R$ 59.359,92 (Valor realizado) para o parceiro, centro de custo Celular,
 * observação "Lote AG299". O lote sai da aba Frete." (sem Frete %, sem a última frase). */
export function textoContas(p: Pick<PagamentoDaPrevia, 'realizado' | 'centro_custo' | 'observacao' | 'tem_frete'>): string {
  const base = `${textoReais(p.realizado)} (Valor realizado) para o parceiro, centro de custo ${p.centro_custo ?? ''}, observação "${p.observacao}".`
  return p.tem_frete ? `${base} O lote sai da aba Frete.` : base
}

/** O aviso vermelho no lugar do prazo: "Preencha o Valor realizado do lote antes de fechar. Hoje
 * está vazio (R$ 0,00)." */
export function avisoSemRealizado(p: Pick<PagamentoDaPrevia, 'realizado'>): string {
  const n = numero(p.realizado) ?? 0
  return `${FALTA_REALIZADO} Hoje está ${n === 0 ? 'vazio (R$ 0,00)' : textoReais(n)}.`
}

/** O estado de quando a janela abre: o Fornecedor do lote; sem Frete %, a Contas; com, nada
 * escolhido (ou o escolhido antes, se o lote foi reaberto); À vista no dia do fechamento. */
export function estadoInicial(p: PagamentoDaPrevia, iso: string): EstadoPagamento {
  const antes = p.pagamento_destino === 'frete' || p.pagamento_destino === 'contas' ? p.pagamento_destino : null
  return {
    fornecedor: p.fornecedor_id ? { id: p.fornecedor_id, nome: p.fornecedor ?? '' } : null,
    destino: p.tem_frete ? antes : 'contas',
    modo: 'avista',
    vencimento: iso,
    parcelas: String(PARCELAS_MIN),
  }
}

/** Para onde vai: com Frete %, o escolhido; sem, a Contas. */
export function destinoDe(p: Pick<PagamentoDaPrevia, 'tem_frete'>, e: Pick<EstadoPagamento, 'destino'>): Destino | null {
  return p.tem_frete ? e.destino : 'contas'
}

/** Parcelas digitadas: só inteiro; senão NaN. */
export function lerParcelas(texto: unknown): number {
  const s = String(texto ?? '').trim()
  return /^\d+$/.test(s) ? Number(s) : Number.NaN
}

/** O prazo como o servidor quer, ou o que falta. À vista = 1 parcela. */
export function prazoDe(e: Pick<EstadoPagamento, 'modo' | 'vencimento' | 'parcelas'>): { parcelas: number; vencimento: string } | { falta: string } {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(String(e.vencimento ?? ''))) return { falta: FALTA_VENCIMENTO }
  if (e.modo === 'avista') return { parcelas: 1, vencimento: e.vencimento }
  const n = lerParcelas(e.parcelas)
  if (!Number.isInteger(n) || n < PARCELAS_MIN || n > PARCELAS_MAX) return { falta: FALTA_PARCELAS }
  return { parcelas: n, vencimento: e.vencimento }
}

/** O que falta para fechar ('' = nada): o destino; na Planilha de frete, mais nada; na Contas, o
 * Fornecedor, o Valor realizado e o prazo (M-876). O lote que já lançou as contas não pede nada. */
export function faltaPagamento(p: PagamentoDaPrevia | null | undefined, e: EstadoPagamento): string {
  if (!p || p.conta_lancada) return ''
  const destino = destinoDe(p, e)
  if (!destino) return FALTA_DESTINO
  if (destino === 'frete') return ''
  if (!e.fornecedor?.id) return FALTA_FORNECEDOR
  if (semRealizado(p)) return FALTA_REALIZADO
  const prazo = prazoDe(e)
  return 'falta' in prazo ? prazo.falta : ''
}

/** O `pagamento` do POST …/fechar (undefined = não manda: já lançado). Na Planilha de frete, sem um
 * Fornecedor escolhido, vai `fornecedor_id: null` (M-876): o servidor fecha e não mexe no do lote. */
export function corpoPagamento(p: PagamentoDaPrevia | null | undefined, e: EstadoPagamento): Record<string, unknown> | undefined {
  if (!p || p.conta_lancada) return undefined
  const destino = destinoDe(p, e)
  const corpo: Record<string, unknown> = { fornecedor_id: e.fornecedor?.id ?? null, destino }
  if (destino === 'contas') {
    const prazo = prazoDe(e)
    if (!('falta' in prazo)) corpo.prazo = prazo
  }
  return corpo
}

/** Pedir a prévia das contas só quando ela dá: vai para a Contas, há realizado e o prazo está certo. */
export function pedirPrevia(p: PagamentoDaPrevia | null | undefined, e: EstadoPagamento): { parcelas: number; vencimento: string } | null {
  if (!p || p.conta_lancada || destinoDe(p, e) !== 'contas' || semRealizado(p)) return null
  const prazo = prazoDe(e)
  return 'falta' in prazo ? null : prazo
}

/** A recusa do servidor ao ler a lista ou a prévia: o texto dele; senão, o padrão dado. */
export function mensagemDoServidor(e: any, padrao: string): string {
  const d = e?.data?.detail
  if (d && typeof d === 'object') {
    const m = typeof d.message === 'string' ? d.message : typeof d.mensagem === 'string' ? d.mensagem : ''
    if (m.trim()) return m
  }
  return padrao
}
