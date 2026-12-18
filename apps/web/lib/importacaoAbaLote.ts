// Aba "Lote" da Importação — M-280 (02/12/2026), pedido do dono: "Ao lado de mala, crie "lote"": "um
// resumo de todos os lotes: celular, eletro, mala. Colocar as informações que existem […]. Colocar o
// centro de custo dos produtos." Só as regras, sem tela: as colunas, os filtros, os formatos, o Total e
// as linhas do Excel. Quem desenha é components/ImportacaoLotes.vue (a página, pages/importacao.vue, só
// abre a aba). tests/importacao-m280.cjs roda estas funções soltas.
//
// Regras do pedido:
//  - os lotes vêm prontos da rota GET /api/importacao/lotes/resumo (M-272): previsto, realizado, saldo
//    e prazo já calculados; centros_custo, produtos e quantidade de cada lote; nada se conta aqui além
//    do Total das linhas à vista;
//  - Buscar: parte do nome, sem diferenciar maiúscula nem acento;
//  - Centro de custo: os dos lotes, A–Z ("(em branco)" no fim, se houver); lote com dois aparece se um
//    estiver marcado; Situação: Aberto, Fechado; nada marcado = nenhuma linha (guarda as DESMARCADAS,
//    como os filtros da M-281);
//  - Layout: as colunas na ordem da tela, menos Lote (a escolha fica neste navegador);
//  - formatos: Prazo só o número; valores sem "R$"; sem realizado, realizado e saldo 0,00; Taxa 5,64;
//    Frete % 14 (guardado 0,14); Adicional 12,00; vazio "—";
//  - Total: Valor previsto, Valor realizado, Saldo (soma dos saldos) e Quantidade das linhas da tela;
//  - Excel: a lista da tela com o Total, números e datas de verdade; DUIMP só o número; Simulação "PDF"
//    ou vazio; "lotes-2026-12-02.xlsx".
// M-1106 (Financeiro passo 3, 18/12/2026): a coluna "Empresa compradora" (a empresa que compra o lote, M-1105)
// depois do Centro de custo, na tabela, no Layout e no Excel; vazia, "—" (no Excel, em branco).
// Textos sem "Bling" nem "DI".
import {
  nomeDoLote, saldoDoLote, temRealizado, textoAdicional, textoData, textoFretePct, textoPrazo, textoTaxa,
  textoValor, type LoteImportacao,
} from './importacaoLote'
import { caixasLigado, chaveNome, opcoesDeNomes, semAcento, EM_BRANCO, type OpcaoFiltro } from './importacaoFiltros'
import type { CelulaPlanilha } from './planilhaXlsx'

/** Um lote do resumo (GET /api/importacao/lotes/resumo): os campos do GET /lotes e mais estes três. */
export type LoteDoResumo = LoteImportacao & {
  centros_custo?: string[] | null
  produtos?: number | null
  quantidade?: number | null
}
export type TotaisDoResumo = {
  lotes: number
  previsto?: string | number
  realizado?: string | number
  saldo?: string | number
  quantidade?: number
}
export type RespostaResumo = { items: LoteDoResumo[]; totais: TotaisDoResumo }

// As colunas da tabela, na ordem de fábrica (M-474: muda pelo Layout ▾, menos a do Lote).
export type ChaveColunaLote =
  | 'lote' | 'centro_custo' | 'empresa' | 'situacao' | 'abertura' | 'fechamento' | 'prazo' | 'previsto' | 'realizado'
  | 'saldo' | 'produtos' | 'quantidade' | 'transportadora' | 'taxa' | 'frete_pct' | 'adicional' | 'duimp'
  | 'simulacao'
export const COLUNAS_LOTE: ReadonlyArray<{ chave: ChaveColunaLote; rotulo: string; largura: number }> = [
  { chave: 'lote', rotulo: 'Lote', largura: 84 },
  { chave: 'centro_custo', rotulo: 'Centro de custo', largura: 120 },
  { chave: 'empresa', rotulo: 'Empresa compradora', largura: 136 },
  { chave: 'situacao', rotulo: 'Situação', largura: 72 },
  { chave: 'abertura', rotulo: 'Abertura', largura: 80 },
  { chave: 'fechamento', rotulo: 'Fechamento', largura: 84 },
  { chave: 'prazo', rotulo: 'Prazo', largura: 52 },
  { chave: 'previsto', rotulo: 'Valor previsto', largura: 100 },
  { chave: 'realizado', rotulo: 'Valor realizado', largura: 100 },
  { chave: 'saldo', rotulo: 'Saldo', largura: 96 },
  { chave: 'produtos', rotulo: 'Produtos', largura: 64 },
  { chave: 'quantidade', rotulo: 'Quantidade', largura: 76 },
  { chave: 'transportadora', rotulo: 'Transportadora', largura: 104 },
  { chave: 'taxa', rotulo: 'Taxa', largura: 56 },
  { chave: 'frete_pct', rotulo: 'Frete %', largura: 56 },
  { chave: 'adicional', rotulo: 'Adicional', largura: 70 },
  { chave: 'duimp', rotulo: 'DUIMP', largura: 176 },
  { chave: 'simulacao', rotulo: 'Simulação', largura: 72 },
]
// O Layout ▾: as colunas na ordem de fábrica, menos Lote (que nunca sai). Começam marcadas.
export type ChaveLayoutLote = Exclude<ChaveColunaLote, 'lote'>
export const COLUNAS_LAYOUT_LOTE = COLUNAS_LOTE.filter((c) => c.chave !== 'lote') as ReadonlyArray<{ chave: ChaveLayoutLote; rotulo: string; largura: number }>

// As colunas escondidas ficam neste navegador (guarda as DESMARCADAS: vazio = tudo à mostra). Busca e
// filtros não ficam guardados.
export const CHAVE_COLUNAS_OCULTAS_LOTE = 'importacao.lotes.colunasOcultas'
export function lerColunasOcultasLote(texto: string | null | undefined): ChaveLayoutLote[] {
  const validas = new Set<string>(COLUNAS_LAYOUT_LOTE.map((c) => c.chave))
  const lidas = String(texto ?? '').split(',').map((s) => s.trim()).filter((s) => validas.has(s))
  return [...new Set(lidas)] as ChaveLayoutLote[]
}

// ── Filtros ──────────────────────────────────────────────────────────────────

export const OPCOES_SITUACAO: ReadonlyArray<OpcaoFiltro> = [
  { valor: 'aberto', rotulo: 'Aberto' },
  { valor: 'fechado', rotulo: 'Fechado' },
]

/** Os centros de custo do lote (sem vazios nem repetidos), na ordem da rota. */
export function centrosDoLote(lote: Pick<LoteDoResumo, 'centros_custo'>): string[] {
  const vistos: string[] = []
  for (const c of lote.centros_custo ?? []) {
    const n = chaveNome(c)
    if (n && !vistos.includes(n)) vistos.push(n)
  }
  return vistos
}

/** As caixas do Centro de custo: os dos lotes A–Z e "(em branco)" no fim, se algum lote não tiver. */
export function opcoesCentros(lotes: ReadonlyArray<Pick<LoteDoResumo, 'centros_custo'>>): OpcaoFiltro[] {
  const valores: string[] = []
  for (const l of lotes) {
    const cs = centrosDoLote(l)
    if (cs.length) valores.push(...cs)
    else valores.push(EM_BRANCO)
  }
  return opcoesDeNomes(valores)
}

/** "aberto" ou "fechado" (fechado = tem data de fechamento). */
export function situacaoDoLote(lote: Pick<LoteDoResumo, 'fechamento'>): 'aberto' | 'fechado' {
  return lote.fechamento ? 'fechado' : 'aberto'
}

/** Buscar: parte do nome, sem diferenciar maiúscula nem acento (vazio = todos). */
export function passaBuscaLote(lote: Pick<LoteDoResumo, 'nome'>, busca: string): boolean {
  const q = semAcento(busca)
  return !q || semAcento(lote.nome).includes(q)
}

/** Centro de custo: desligado, passa; senão, algum centro do lote (ou o "(em branco)") marcado. */
export function passaCentro(
  lote: Pick<LoteDoResumo, 'centros_custo'>,
  desmarcadas: ReadonlyArray<string> | undefined,
  opcoes: ReadonlyArray<OpcaoFiltro>,
): boolean {
  if (!caixasLigado(desmarcadas, opcoes)) return true
  const cs = centrosDoLote(lote)
  return (cs.length ? cs : [EM_BRANCO]).some((c) => !desmarcadas!.includes(c))
}

/** Situação: desligado, passa; senão, a do lote marcada. */
export function passaSituacao(lote: Pick<LoteDoResumo, 'fechamento'>, desmarcadas: ReadonlyArray<string> | undefined): boolean {
  if (!caixasLigado(desmarcadas, OPCOES_SITUACAO)) return true
  return !desmarcadas!.includes(situacaoDoLote(lote))
}

export type FiltrosLote = { busca: string; centros: ReadonlyArray<string>; situacao: ReadonlyArray<string> }

/** As linhas da tela, na ordem da rota: busca e filtros juntos (e). */
export function filtrarLotes<T extends LoteDoResumo>(lotes: ReadonlyArray<T>, f: FiltrosLote): T[] {
  const opcoes = opcoesCentros(lotes)
  return lotes.filter((l) => passaBuscaLote(l, f.busca) && passaCentro(l, f.centros, opcoes) && passaSituacao(l, f.situacao))
}

/** Algum filtro ou a busca escondendo linhas (o "Limpar filtro" limpa os três). */
export function filtroDosLotesLigado(lotes: ReadonlyArray<LoteDoResumo>, f: FiltrosLote): boolean {
  return !!semAcento(f.busca) || caixasLigado(f.centros, opcoesCentros(lotes)) || caixasLigado(f.situacao, OPCOES_SITUACAO)
}

// ── Formatos (a tabela) ──────────────────────────────────────────────────────

const numero = (v: unknown): number | null => {
  if (v == null || v === '') return null
  const n = Number(v)
  return Number.isFinite(n) ? n : null
}
const centavos = (v: unknown): number => Math.round((numero(v) ?? 0) * 100)

/** Vários centros separados por vírgula; nenhum "—". */
export function textoCentros(lote: Pick<LoteDoResumo, 'centros_custo'>): string {
  const cs = centrosDoLote(lote)
  return cs.length ? cs.join(', ') : '—'
}

/** M-1106: a Empresa compradora (o apelido); vazia "—". */
export const textoEmpresaLote = (lote: Pick<LoteDoResumo, 'empresa'>): string => String(lote.empresa ?? '').trim() || '—'

/** "Aberto" ou "Fechado". */
export function textoSituacao(lote: Pick<LoteDoResumo, 'fechamento'>): string {
  return situacaoDoLote(lote) === 'fechado' ? 'Fechado' : 'Aberto'
}

/** O realizado que vale: o número da rota; sem realizado (vazio ou 0), 0. */
export function realizadoDoLote(lote: Pick<LoteDoResumo, 'realizado'>): number {
  return temRealizado(lote) ? (numero(lote.realizado) ?? 0) : 0
}

/** "392.000,00" (sem R$); o que não é número "—". */
export function textoMoeda(v: unknown): string {
  return textoValor(v)
}

/** Valor realizado: "384.286,53"; sem realizado "0,00". */
export function textoRealizadoLote(lote: Pick<LoteDoResumo, 'realizado'>): string {
  return textoValor(realizadoDoLote(lote))
}

/** Saldo: o da rota (realizado vazio ou 0 = 0,00), sem R$. */
export function textoSaldoLote(lote: Pick<LoteDoResumo, 'realizado' | 'saldo'>): string {
  return textoValor(saldoDoLote(lote))
}

/** Número inteiro com o ponto de milhar ("39.344"); vazio "—". */
export function textoInteiro(v: unknown): string {
  const n = numero(v)
  return n == null ? '—' : Math.trunc(n).toLocaleString('pt-BR')
}

/** Prazo só o número ("194"); vazio "—". */
export const textoPrazoLote = (lote: Pick<LoteDoResumo, 'prazo'>): string => textoPrazo(lote.prazo)
/** "22/04/2026"; vazio "—". */
export const textoDataLote = (iso: string | null | undefined): string => textoData(iso)
/** Taxa "5,64"; vazio "—". */
export const textoTaxaLote = (lote: Pick<LoteDoResumo, 'taxa'>): string => textoTaxa(lote.taxa) || '—'
/** Frete % "14" (guardado 0,14); vazio "—". */
export const textoFreteLote = (lote: Pick<LoteDoResumo, 'frete_pct'>): string => textoFretePct(lote.frete_pct) || '—'
/** Adicional "12,00"; vazio "—". */
export const textoAdicionalLote = (lote: Pick<LoteDoResumo, 'adicional'>): string => textoAdicional(lote.adicional) || '—'
/** Transportadora; vazio "—". */
export const textoTransportadora = (lote: Pick<LoteDoResumo, 'transportadora'>): string => String(lote.transportadora ?? '').trim() || '—'
/** DUIMP: o número; vazio "—". */
export const textoDuimp = (lote: Pick<LoteDoResumo, 'di_numero'>): string => String(lote.di_numero ?? '').trim() || '—'

/** "14 lotes" (os que estão na tela); 1 no singular. */
export function textoContagemLotes(n: number): string {
  return `${n} ${n === 1 ? 'lote' : 'lotes'}`
}

// ── Total (as linhas da tela) ────────────────────────────────────────────────

export type TotalDaTela = { previsto: number; realizado: number; saldo: number; quantidade: number }

/**
 * A linha "Total": Valor previsto, Valor realizado, Saldo (a soma dos saldos, não previsto − realizado
 * dos totais) e Quantidade das linhas da tela. Somado em centavos (sem sobra de vírgula).
 */
export function totalDaTela(lotes: ReadonlyArray<LoteDoResumo>): TotalDaTela {
  let previsto = 0
  let realizado = 0
  let saldo = 0
  let quantidade = 0
  for (const l of lotes) {
    previsto += centavos(l.previsto)
    realizado += Math.round(realizadoDoLote(l) * 100)
    saldo += Math.round(saldoDoLote(l) * 100)
    quantidade += Math.trunc(numero(l.quantidade) ?? 0)
  }
  return { previsto: previsto / 100, realizado: realizado / 100, saldo: saldo / 100, quantidade }
}

// ── Entrada de estoque (fechar o lote pelo painel, nesta aba) ────────────────

export type AvisoEntrada = { tipo: 'success' | 'warning' | 'error'; titulo: string; texto: string }

/**
 * Fechado um lote pelo painel (todo departamento, M-740), a aba relê os contadores da entrada de
 * estoque a cada 4 s (como a grade) e, no fim, avisa com os mesmos textos da grade. null = ainda
 * lançando (ou nada a lançar).
 */
export function avisoFimDaEntrada(
  nome: string,
  l: Pick<LoteImportacao, 'bling_stock_total' | 'bling_stock_sent' | 'bling_stock_skipped' | 'bling_stock_errors'>,
): AvisoEntrada | null {
  const total = l.bling_stock_total ?? 0
  const sent = l.bling_stock_sent ?? 0
  const skipped = l.bling_stock_skipped ?? 0
  const errs = l.bling_stock_errors ?? 0
  if (total <= 0 || sent + skipped + errs < total) return null
  if (errs > 0) {
    return {
      tipo: 'error',
      titulo: `Lote ${nome}: entrada de estoque com ${errs} erro${errs > 1 ? 's' : ''}`,
      texto: `${sent} feitos, ${skipped} pulados, ${errs} com erro. Use "Lançar de novo" no painel do lote: só os que falharam são lançados.`,
    }
  }
  if (skipped > 0) {
    return {
      tipo: 'warning',
      titulo: `Lote ${nome}: entrada de estoque (parcial)`,
      texto: `${sent} feitos, ${skipped} pulados (sem quantidade ou código não encontrado).`,
    }
  }
  return {
    tipo: 'success',
    titulo: `Lote ${nome}: entrada de estoque lançada ✓`,
    texto: `${sent} ${sent === 1 ? 'lançamento feito' : 'lançamentos feitos'}.`,
  }
}

// ── Excel ────────────────────────────────────────────────────────────────────

/** "lotes-2026-12-02.xlsx". */
export function nomeArquivoLotes(hojeIso: string): string {
  return `lotes-${hojeIso}.xlsx`
}

const numeroOuVazio = (v: unknown): number | '' => {
  const n = numero(v)
  return n == null ? '' : n
}
const centavosOuVazio = (v: unknown): number | '' => {
  const n = numero(v)
  return n == null ? '' : Math.round(n * 100) / 100
}
const dataOuVazio = (iso: string | null | undefined): CelulaPlanilha => (/^\d{4}-\d{2}-\d{2}$/.test(String(iso ?? '')) ? { data: String(iso) } : '')

/** Uma célula do Excel: o número de verdade (como a tela mostra), a data de verdade ou o texto. */
export function celulaExcelLote(lote: LoteDoResumo, chave: ChaveColunaLote): CelulaPlanilha {
  switch (chave) {
    case 'lote': return nomeDoLote(lote)
    case 'centro_custo': return centrosDoLote(lote).join(', ')
    case 'empresa': return String(lote.empresa ?? '').trim()
    case 'situacao': return textoSituacao(lote)
    case 'abertura': return dataOuVazio(lote.abertura)
    case 'fechamento': return dataOuVazio(lote.fechamento)
    case 'prazo': return numeroOuVazio(lote.prazo)
    case 'previsto': return centavosOuVazio(lote.previsto)
    case 'realizado': return Math.round(realizadoDoLote(lote) * 100) / 100
    case 'saldo': return Math.round(saldoDoLote(lote) * 100) / 100
    case 'produtos': return numeroOuVazio(lote.produtos)
    case 'quantidade': return numeroOuVazio(lote.quantidade)
    case 'transportadora': return String(lote.transportadora ?? '').trim()
    case 'taxa': return numeroOuVazio(lote.taxa)
    // Frete % como a tela mostra (14), não o guardado (0,14).
    case 'frete_pct': {
      const n = numero(lote.frete_pct)
      return n == null ? '' : Math.round(n * 100 * 10000) / 10000
    }
    case 'adicional': return centavosOuVazio(lote.adicional)
    case 'duimp': return String(lote.di_numero ?? '').trim()
    case 'simulacao': return lote.tem_simulacao_pdf ? 'PDF' : ''
  }
}

/**
 * A planilha: o cabeçalho (as colunas à vista, na ordem da tela), uma linha por lote da tela (na
 * ordem da tela) e, com linhas, o "Total" no fim (Valor previsto, Valor realizado, Saldo e
 * Quantidade; o resto em branco).
 */
export function linhasExcelLotes(
  lotes: ReadonlyArray<LoteDoResumo>,
  colunas: ReadonlyArray<{ chave: ChaveColunaLote; rotulo: string }>,
): CelulaPlanilha[][] {
  const linhas: CelulaPlanilha[][] = [colunas.map((c) => c.rotulo)]
  for (const l of lotes) linhas.push(colunas.map((c) => celulaExcelLote(l, c.chave)))
  if (lotes.length) {
    const t = totalDaTela(lotes)
    linhas.push(colunas.map((c, i): CelulaPlanilha => {
      if (c.chave === 'previsto') return t.previsto
      if (c.chave === 'realizado') return t.realizado
      if (c.chave === 'saldo') return t.saldo
      if (c.chave === 'quantidade') return t.quantidade
      return i === 0 ? 'Total' : ''
    }))
  }
  return linhas
}
