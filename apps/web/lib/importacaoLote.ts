// Painel do lote da Importação — M-275 (02/12/2026). Só as regras, sem tela: os textos, os
// formatos, a leitura do que se digita, as perguntas e as linhas de Pagamento e Entrada de estoque.
// Quem desenha é components/ImportacaoLotePainel.vue (o painel), ImportacaoLotePdf.vue (a janela do
// PDF da DUIMP e da Simulação) e ImportacaoLotePagamento.vue (a janela do pagamento). A página
// (pages/importacao.vue) e a aba Lote (outro pedido) usam os mesmos, pelo departamento DO LOTE (não
// o aberto na tela). tests/importacao-m275.cjs roda estas funções soltas (por isso sem import).
//
// Regras do pedido:
//  - textos do painel e das janelas sem "Bling" nem "DI" (é DUIMP);
//  - vazio "—"; prazo só o número; previsto e realizado "392.000,00"; Saldo com R$ ("R$ 7.713,47"):
//    o do servidor, mas realizado vazio ou 0 = R$ 0,00;
//  - Taxa "5,6"; Frete % mostra 18 e guarda 0,18; Adicional "12,00"; realizado aceita 384.286,53;
//  - datas: gravam ao sair do campo ou no Enter; data pela metade não grava (nem fecha o lote).

export type TipoPdf = 'duimp' | 'simulacao'

export type LoteImportacao = {
  id: string
  categoria?: string | null
  nome: string
  abertura: string // YYYY-MM-DD
  fechamento: string | null
  realizado: string | number | null
  previsto: string | number | null
  previsto_manual?: string | number | null
  saldo: string | number | null
  prazo: number | null
  is_aberto?: boolean
  transportadora?: string | null
  taxa?: string | number | null
  frete_pct?: string | number | null
  adicional?: string | number | null
  bling_stock_total?: number
  bling_stock_sent?: number
  bling_stock_skipped?: number
  bling_stock_errors?: number
  di_numero?: string | null
  tem_simulacao_pdf?: boolean
  tem_di_pdf?: boolean
  di_pagamento?: Record<string, any> | null
  // M-753/M-754: o Fornecedor do lote (Cadastros › Financeiro › Fornecedor) e para onde foi o
  // pagamento ao fechar ('frete' | 'contas'; vazio nos lotes de antes).
  fornecedor_id?: string | null
  fornecedor?: string | null
  // M-1106 (M-1105, migration 0703): a Empresa compradora (id e apelido; null sem empresa).
  company_id?: string | null
  empresa?: string | null
  pagamento_destino?: string | null
}

// O teto do PDF (o mesmo do servidor, _DI_PDF_MAX_BYTES): 8 MB.
export const PDF_MAX_BYTES = 8 * 1024 * 1024

const ROTULO_DEPARTAMENTO: Record<string, string> = { celular: 'Celular', eletro: 'Eletro', mala: 'Mala' }

const numero = (v: unknown): number | null => {
  if (v == null || v === '') return null
  const n = Number(v)
  return Number.isFinite(n) ? n : null
}

/** O nome do lote como a tela mostra: em maiúsculas ("AG299"). */
export function nomeDoLote(lote: Pick<LoteImportacao, 'nome'>): string {
  return String(lote.nome ?? '').trim().toUpperCase()
}

/** Departamento do lote ("celular" → "Celular"). */
export function departamentoDoLote(lote: Pick<LoteImportacao, 'categoria'>): string {
  const c = String(lote.categoria ?? '').trim().toLowerCase()
  return ROTULO_DEPARTAMENTO[c] ?? (c ? c.charAt(0).toUpperCase() + c.slice(1) : '')
}

/** Fechado = tem data de fechamento. */
export function loteFechado(lote: Pick<LoteImportacao, 'fechamento'>): boolean {
  return !!lote.fechamento
}

/** Embaixo do nome, no alto do painel: "Celular · aberto" ou "Celular · fechado". */
export function subtituloDoLote(lote: Pick<LoteImportacao, 'categoria' | 'fechamento'>): string {
  const situacao = loteFechado(lote) ? 'fechado' : 'aberto'
  const dep = departamentoDoLote(lote)
  return dep ? `${dep} · ${situacao}` : situacao
}

/** Celular: o realizado é calculado (só leitura); Eletro e Mala: digitado. */
export function realizadoCalculado(lote: Pick<LoteImportacao, 'categoria'>): boolean {
  return String(lote.categoria ?? '').trim().toLowerCase() === 'celular'
}

/** "392.000,00" (2 casas, sem R$); vazio ou o que não é número "—". */
export function textoValor(v: unknown): string {
  const n = numero(v)
  if (n == null) return '—'
  return n.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

/** Há realizado: o número existe e não é 0. */
export function temRealizado(lote: Pick<LoteImportacao, 'realizado'>): boolean {
  const n = numero(lote.realizado)
  return n != null && n !== 0
}

/** O saldo que vale: o do servidor; realizado vazio ou 0 = 0 (M-270). */
export function saldoDoLote(lote: Pick<LoteImportacao, 'realizado' | 'saldo'>): number {
  if (!temRealizado(lote)) return 0
  return numero(lote.saldo) ?? 0
}

/** "R$ 7.713,47"; realizado vazio ou 0 = "R$ 0,00". */
export function textoSaldo(lote: Pick<LoteImportacao, 'realizado' | 'saldo'>): string {
  const n = saldoDoLote(lote)
  return `R$ ${n.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

/** No painel, o saldo fica vermelho se for maior que 0. */
export function saldoVermelho(lote: Pick<LoteImportacao, 'realizado' | 'saldo'>): boolean {
  return saldoDoLote(lote) > 0
}

/** Prazo do processo: só o número ("194"); vazio "—". */
export function textoPrazo(prazo: unknown): string {
  const n = numero(prazo)
  return n == null ? '—' : String(Math.trunc(n))
}

/** Data ISO (YYYY-MM-DD) → "22/04/2026"; vazio "—". */
export function textoData(iso: string | null | undefined): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso ?? ''))
  return m ? `${m[3]}/${m[2]}/${m[1]}` : '—'
}

/** Taxa como se digita: "5,6" (até 4 casas, sem zeros à toa); vazio "". */
export function textoTaxa(v: unknown): string {
  const n = numero(v)
  return n == null ? '' : n.toLocaleString('pt-BR', { maximumFractionDigits: 4 })
}

/** Frete %: guardado 0,18, mostrado "18" (até 2 casas); vazio "". */
export function textoFretePct(v: unknown): string {
  const n = numero(v)
  return n == null ? '' : (n * 100).toLocaleString('pt-BR', { maximumFractionDigits: 2 })
}

/** Adicional: "12,00" (2 casas); vazio "". */
export function textoAdicional(v: unknown): string {
  const n = numero(v)
  return n == null ? '' : n.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

/** Realizado no campo: "384.286,53"; vazio "". */
export function textoRealizado(v: unknown): string {
  const n = numero(v)
  return n == null ? '' : n.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

/**
 * Número digitado nos campos de Taxa, Frete % e Adicional, como antes (parseBRNumber): vírgula
 * decimal; com vírgula e ponto, o ponto é milhar ("1.234,56"); só ponto, decimal ("5.08").
 * Vazio = null; o que não é número = NaN (não grava).
 */
export function lerNumero(texto: string | null | undefined): number | null {
  const s = String(texto ?? '').trim()
  if (s === '') return null
  let normal = s
  if (s.includes(',') && s.includes('.')) normal = s.replace(/\./g, '').replace(',', '.')
  else if (s.includes(',')) normal = s.replace(',', '.')
  if (!/^-?\d+(\.\d+)?$/.test(normal)) return Number.NaN
  return Number(normal)
}

/**
 * Valor em reais digitado (Valor realizado): "384.286,53", "384286,53", "384.286" (ponto de
 * milhar quando os grupos têm 3 dígitos) ou "1234.5". Aceita "R$". Vazio = null; o que não é
 * número = NaN (não grava).
 */
export function lerValor(texto: string | null | undefined): number | null {
  const s = String(texto ?? '').replace(/R\$/g, '').replace(/\s/g, '')
  if (s === '') return null
  let normal: string
  if (s.includes(',')) normal = s.replace(/\./g, '').replace(',', '.')
  // "0.350" nunca é milhar (03/12/2026): só "1.250", "12.500", "1.234.567" — o 1º bloco não começa com 0.
  else if (/^[1-9]\d{0,2}(\.\d{3})+$/.test(s)) normal = s.replace(/\./g, '')
  else normal = s
  if (!/^-?\d+(\.\d+)?$/.test(normal)) return Number.NaN
  return Number(normal)
}

/** Frete % digitado ("18") → o que se guarda (0,18). Vazio = null; inválido = NaN. */
export function lerFretePct(texto: string | null | undefined): number | null {
  const n = lerNumero(texto)
  if (n == null || Number.isNaN(n)) return n
  return Number((n / 100).toFixed(6))
}

export type DataLida = { tipo: 'vazia' } | { tipo: 'data'; iso: string } | { tipo: 'incompleta' }

/**
 * O campo de data ao sair dele (ou no Enter). `incompleta` = o navegador diz que o que está no
 * campo não é uma data inteira (validity.badInput: "02/11/____"). Ano fora de 2000–2099 também é
 * data pela metade: digitando o ano, o campo passa por 0002, 0020 e 0202 antes de 2026. Data pela
 * metade não grava (e não fecha o lote).
 */
export function lerData(valor: string | null | undefined, incompleta = false): DataLida {
  if (incompleta) return { tipo: 'incompleta' }
  const s = String(valor ?? '').trim()
  if (s === '') return { tipo: 'vazia' }
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s)
  if (!m) return { tipo: 'incompleta' }
  const [ano, mes, dia] = [Number(m[1]), Number(m[2]), Number(m[3])]
  if (ano < 2000 || ano > 2099 || mes < 1 || mes > 12 || dia < 1) return { tipo: 'incompleta' }
  const ultimo = new Date(Date.UTC(ano, mes, 0)).getUTCDate()
  if (dia > ultimo) return { tipo: 'incompleta' }
  return { tipo: 'data', iso: s }
}

// ── Perguntas (window.confirm) ───────────────────────────────────────────────

// M-740 (10/12/2026): fechar não pergunta mais — abre a janela "Fechar lote AG001"
// (components/ImportacaoFecharLote.vue, regras em lib/importacaoFecharLote.ts).

/** "Reabrir" ou apagar a data de fechamento. */
export function perguntaReabrir(lote: Pick<LoteImportacao, 'nome'>): string {
  return `Reabrir o lote ${nomeDoLote(lote)}? Ao fechar de novo, entra outra linha no Resumo.`
}

/** "Excluir lote" (a de antes). */
export function perguntaExcluir(lote: Pick<LoteImportacao, 'nome'>): string {
  return `Excluir lote ${nomeDoLote(lote)}? Isso apaga TODAS as quantidades pedidas dele.`
}

const NOME_PDF: Record<TipoPdf, string> = { duimp: 'DUIMP', simulacao: 'Simulação' }

export function perguntaTrocarPdf(lote: Pick<LoteImportacao, 'nome'>, tipo: TipoPdf): string {
  return `Trocar o PDF da ${NOME_PDF[tipo]} do lote ${nomeDoLote(lote)}?`
}

export function perguntaApagarPdf(lote: Pick<LoteImportacao, 'nome'>, tipo: TipoPdf): string {
  return `Apagar o PDF da ${NOME_PDF[tipo]} do lote ${nomeDoLote(lote)}?`
}

/** Inserida a DUIMP, a oferta do pagamento (a de antes, sem "Bling" nem "DI"). M-1109: sem o nome fixo
 *  (isatrading): o parceiro se escolhe na janela. */
export function perguntaPagamento(lote: Pick<LoteImportacao, 'nome'>): string {
  return `Inserir o pagamento da DUIMP para o lote ${nomeDoLote(lote)}?`
}

// ── M-1109 (18/12/2026): a janela "Pagamento da DUIMP" lança em Contas › Pagar ───────────────────

/** GET /api/importacao/lotes/{id}/di-pagamento: o parceiro sugerido (a linha DUIMP da Regra de lançamento) e
 *  o que a janela mostra só para ler. */
export type PreviaDuimp = {
  parceiro_id: string | null
  parceiro: string | null
  empresa: string | null
  categoria: string | null
  centro_custo: string | null
  numero_documento: string
  origem: string
  lancado?: boolean
}

export const TEXTO_DUIMP =
  'Lança as contas a pagar em Contas › Pagar, no nome do parceiro escolhido, dividindo o valor total nas parcelas escolhidas.'
export const ROTULO_PARCEIRO_DUIMP = 'Parceiro *'
export const MSG_ESCOLHA_PARCEIRO = 'Escolha o parceiro.'

/** O Nº do documento das contas: "EL06" numa só; "EL06/1, EL06/2" em 2; "EL06/1, EL06/2…" em mais. */
export function documentosDaDuimp(numero: string, parcelas: number): string {
  const n = Number.isInteger(parcelas) && parcelas > 0 ? parcelas : 1
  if (n === 1) return numero
  return `${numero}/1, ${numero}/2${n > 2 ? '…' : ''}`
}

/** "Nº do documento: EL06/1, EL06/2… · Centro de custo: Mala · Origem: DUIMP · EL06" ("—" sem centro). */
export function linhaDaDuimp(
  previa: Pick<PreviaDuimp, 'numero_documento' | 'centro_custo' | 'origem'>,
  parcelas: number,
): string {
  return [
    `Nº do documento: ${documentosDaDuimp(previa.numero_documento, parcelas)}`,
    `Centro de custo: ${previa.centro_custo || '—'}`,
    `Origem: ${previa.origem}`,
  ].join(' · ')
}

/** O aviso de sucesso: "3x (mensal) em nome de <parceiro>." (o título é "Pagamento lançado"). */
export function avisoDuimpLancada(parcelas: number, periodo: string, parceiro: string): string {
  return `${parcelas}x (${periodo}) em nome de ${parceiro}.`
}

// ── Janela do PDF ─────────────────────────────────────────────────────────────

/** "DUIMP do lote EL02 · 26BR0002129910-3" (sem número, só até o lote) ou "Simulação do lote AG299". */
export function tituloJanelaPdf(lote: Pick<LoteImportacao, 'nome' | 'di_numero'>, tipo: TipoPdf): string {
  const base = `${NOME_PDF[tipo]} do lote ${nomeDoLote(lote)}`
  const num = String(lote.di_numero ?? '').trim()
  return tipo === 'duimp' && num ? `${base} · ${num}` : base
}

export function temPdf(lote: Pick<LoteImportacao, 'tem_di_pdf' | 'tem_simulacao_pdf'>, tipo: TipoPdf): boolean {
  return tipo === 'duimp' ? !!lote.tem_di_pdf : !!lote.tem_simulacao_pdf
}

export const TEXTO_SEM_PDF = 'Nenhum PDF ainda. Clique em Inserir PDF ou arraste o arquivo para cá.'
export const ERRO_PDF_GRANDE = 'O PDF pode ter até 8 MB.'
export const ERRO_PDF_TIPO = 'O arquivo precisa ser um PDF.'
export const ERRO_PDF_VAZIO = 'O arquivo está vazio.'

/** O arquivo antes de enviar: o que há de errado nele (null = pode ir). */
export function problemaDoArquivo(arq: { name?: string; type?: string; size?: number } | null | undefined): string | null {
  if (!arq) return ERRO_PDF_TIPO
  const tipo = String(arq.type ?? '').toLowerCase()
  const nome = String(arq.name ?? '').toLowerCase()
  if (tipo !== 'application/pdf' && !(tipo === '' && nome.endsWith('.pdf'))) return ERRO_PDF_TIPO
  if (!arq.size) return ERRO_PDF_VAZIO
  if (arq.size > PDF_MAX_BYTES) return ERRO_PDF_GRANDE
  return null
}

/** O erro do servidor no envio (di_pdf_* ou simulacao_pdf_*), em português. */
export function erroDoEnvio(codigo: string | null | undefined): string {
  const c = String(codigo ?? '')
  if (c.endsWith('_grande')) return ERRO_PDF_GRANDE
  if (c.endsWith('_tipo_invalido')) return ERRO_PDF_TIPO
  if (c.endsWith('_vazio')) return ERRO_PDF_VAZIO
  return 'Não foi possível inserir o PDF.'
}

// ── Pagamento e Entrada de estoque ────────────────────────────────────────────

export type LinhaPagamento = 'lancado' | 'lancar' | 'falta_numero'

/**
 * A linha Pagamento, como antes: "lançado"; com o PDF da DUIMP e o número, o link "Lançar
 * pagamento"; só com o PDF, "falta o nº da DUIMP"; senão, sem a linha (null). Quem só vê: só o
 * "lançado" (sem link).
 */
export function linhaPagamento(
  lote: Pick<LoteImportacao, 'di_pagamento' | 'tem_di_pdf' | 'di_numero'>,
  podeEditar: boolean,
): LinhaPagamento | null {
  if (lote.di_pagamento?.status === 'ok') return 'lancado'
  if (!podeEditar || !lote.tem_di_pdf) return null
  return String(lote.di_numero ?? '').trim() ? 'lancar' : 'falta_numero'
}

type ContadoresEstoque = Pick<LoteImportacao,
  'bling_stock_total' | 'bling_stock_sent' | 'bling_stock_skipped' | 'bling_stock_errors' | 'fechamento' | 'categoria'>

export function stockProcessed(l: ContadoresEstoque): number {
  return (l.bling_stock_sent ?? 0) + (l.bling_stock_skipped ?? 0) + (l.bling_stock_errors ?? 0)
}
export function stockPending(l: ContadoresEstoque): number {
  return Math.max(0, (l.bling_stock_total ?? 0) - stockProcessed(l))
}
/**
 * Em andamento = fechado + resto pendente + (algum item já processado OU vigiado neste navegador,
 * `vigiando`). O "processado > 0" evita chamar de "lançando" os lotes antigos (fechados antes da
 * entrada de estoque existir, contadores zerados).
 */
export function stockRunning(l: ContadoresEstoque, vigiando = false): boolean {
  return !!l.fechamento && stockPending(l) > 0 && (stockProcessed(l) > 0 || vigiando)
}

export type EntradaEstoque = { texto: string; dica: string; tom: 'lancando' | 'erro' | 'pulado' | 'ok' }

/**
 * A linha Entrada de estoque, em todo departamento (M-740, 10/12/2026: a contagem é por produto e
 * armazém), no lote fechado com algo a lançar: "lançando 5 de 22", "2 com erro", "3 pulados" (só
 * lote fechado antes da mudança), "1 por lançar" (parou no meio) ou "22 lançamentos feitos"; dica
 * "22 feitos, 0 pulados, 0 com erro" (e os pendentes, se houver).
 */
export function entradaEstoque(l: ContadoresEstoque, vigiando = false): EntradaEstoque | null {
  const total = l.bling_stock_total ?? 0
  if (!l.fechamento || total <= 0) return null
  const rodando = stockRunning(l, vigiando)
  const enviados = l.bling_stock_sent ?? 0
  const pulados = l.bling_stock_skipped ?? 0
  const erros = l.bling_stock_errors ?? 0
  const pendentes = stockPending(l)
  const dica = `${enviados} feitos, ${pulados} pulados, ${erros} com erro` + (pendentes > 0 ? `, ${pendentes} por lançar` : '')
  if (rodando) return { texto: `lançando ${stockProcessed(l)} de ${total}`, dica, tom: 'lancando' }
  if (erros > 0) return { texto: `${erros} com erro`, dica, tom: 'erro' }
  if (pendentes > 0) return { texto: `${pendentes} por lançar`, dica, tom: 'erro' }
  if (pulados > 0) return { texto: `${pulados} ${pulados === 1 ? 'pulado' : 'pulados'}`, dica, tom: 'pulado' }
  return { texto: `${enviados} ${enviados === 1 ? 'lançamento feito' : 'lançamentos feitos'}`, dica, tom: 'ok' }
}

// ── Fechar lote (M-740): a recusa do servidor e as partes que falharam ───────────────────────────
export const SEM_PERMISSAO_FECHAR = 'Sem permissão para fechar o lote.'

/** A recusa do servidor: o texto dele (detail.message); 403 = sem permissão. */
export function textoDaRecusa(e: any): string {
  const status = e?.status ?? e?.statusCode ?? e?.response?.status
  if (status === 403) return SEM_PERMISSAO_FECHAR
  const detalhe = e?.data?.detail
  if (detalhe && typeof detalhe === 'object' && typeof detalhe.message === 'string' && detalhe.message.trim()) return detalhe.message
  return 'Não foi possível fechar o lote. Tente de novo.'
}

/** Depois de fechar: as partes que falharam, para o aviso ("dg091 no .ci: motivo"). */
export function textoDasFalhas(falhas: ReadonlyArray<{ codigo?: string; armazem?: string; motivo?: string }> | null | undefined): string {
  return (falhas ?? []).map((f) => `${f.codigo ?? ''} no ${f.armazem ?? ''}: ${f.motivo ?? ''}`.trim()).join(' · ')
}

/** Rodapé: "7 produtos · 636 peças" (os produtos com quantidade no lote e a soma). */
export function textoRodape(produtos: number, pecas: number): string {
  const p = Number(produtos) || 0
  const q = Number(pecas) || 0
  return `${p.toLocaleString('pt-BR')} ${p === 1 ? 'produto' : 'produtos'} · ${q.toLocaleString('pt-BR')} ${q === 1 ? 'peça' : 'peças'}`
}
