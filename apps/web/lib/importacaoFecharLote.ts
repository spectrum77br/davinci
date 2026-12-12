// M-740 (10/12/2026) — Compras › a janela "Fechar lote AG001": as regras, sem tela (testadas em
// tests/importacao-m740.cjs). O lote fechado lança a Entrada só no Estoque do DaVinci, dividida
// entre os armazéns marcados; com um só marcado, tudo entra nele; com mais de um, a pessoa escreve
// quanto de cada produto vai para cada um e a soma tem de dar a quantidade do lote.
import { departamentoDoLote, nomeDoLote, textoData, textoRodape, type LoteImportacao } from '~/lib/importacaoLote'
import type { PagamentoDaPrevia } from '~/lib/importacaoPagamento'

// A recusa do servidor e as partes que falharam ficam em lib/importacaoLote.ts (o painel também usa).
export { SEM_PERMISSAO_FECHAR as SEM_PERMISSAO, textoDaRecusa, textoDasFalhas } from '~/lib/importacaoLote'

/** Um produto do lote com quantidade > 0 (GET /api/importacao/lotes/{id}/fechar → itens). */
export type ItemDoFechar = { item_id: string; descricao: string; cor: string; codigo: string; quantidade: number }
/** Uma parte: quanto de um produto vai para um armazém. */
export type ParteDoFechar = { item_id: string; armazem: string; quantidade: number }
export type PreviaDoFechar = {
  armazens: string[]
  itens: ItemDoFechar[]
  /** O que este lote já lançou (fechado, reaberto): fechar de novo só com a mesma divisão. */
  lancadas?: ParteDoFechar[]
  /** M-754: a seção Pagamento (lib/importacaoPagamento.ts). */
  pagamento?: PagamentoDaPrevia | null
}
/** quantidade[item_id][armazem] — o que está escrito nos campos (texto vazio = 0). */
export type Divisao = Record<string, Record<string, number>>

export const TEXTO_UM_ARMAZEM = 'Todos os produtos do lote entram no armazém marcado.'
export const TEXTO_VARIOS = 'Mais de um armazém marcado: escreva quanto de cada produto vai para cada um. A soma tem de dar a quantidade do lote.'
export const TEXTO_SO_DAVINCI = 'A entrada vai só para o Estoque do DaVinci.'

const az = (xs: readonly string[]) => [...xs].sort((a, b) => a.localeCompare(b, 'pt-BR'))
const inteiro = (v: unknown) => {
  const n = Number(v)
  return Number.isFinite(n) ? n : 0
}

/** "Fechar lote AG001". */
export function tituloDoFechar(lote: Pick<LoteImportacao, 'nome'>): string {
  return `Fechar lote ${nomeDoLote(lote)}`
}

/** Embaixo do título: "Celular · fechamento 10/12/2026 · 2 produtos · 140 peças". */
export function subtituloDoFechar(lote: Pick<LoteImportacao, 'categoria'>, iso: string, itens: readonly ItemDoFechar[]): string {
  const dep = departamentoDoLote(lote)
  const resto = `fechamento ${textoData(iso)} · ${textoRodape(itens.length, pecasDoLote(itens))}`
  return dep ? `${dep} · ${resto}` : resto
}

export function pecasDoLote(itens: readonly ItemDoFechar[]): number {
  return itens.reduce((s, i) => s + inteiro(i.quantidade), 0)
}

/** As colunas dos armazéns marcados, A–Z (a ordem de marcar só decide quem fica com a quantidade). */
export function colunas(marcados: readonly string[]): string[] {
  return az(marcados)
}

/**
 * Marcar um armazém: o 1º marcado fica com a quantidade toda de cada produto; cada um marcado
 * depois entra com 0.
 */
export function marcar(itens: readonly ItemDoFechar[], marcados: readonly string[], divisao: Divisao, armazem: string): { marcados: string[]; divisao: Divisao } {
  if (marcados.includes(armazem)) return { marcados: [...marcados], divisao }
  const primeiro = marcados.length === 0
  const nova: Divisao = {}
  for (const i of itens) nova[i.item_id] = { ...(divisao[i.item_id] ?? {}), [armazem]: primeiro ? inteiro(i.quantidade) : 0 }
  return { marcados: [...marcados, armazem], divisao: nova }
}

/** Desmarcar: a quantidade da coluna volta para a primeira coluna que sobrou (A–Z). */
export function desmarcar(itens: readonly ItemDoFechar[], marcados: readonly string[], divisao: Divisao, armazem: string): { marcados: string[]; divisao: Divisao } {
  const resto = marcados.filter((m) => m !== armazem)
  const herda = az(resto)[0]
  const nova: Divisao = {}
  for (const i of itens) {
    const linha = { ...(divisao[i.item_id] ?? {}) }
    const volta = inteiro(linha[armazem])
    delete linha[armazem]
    if (herda) linha[herda] = inteiro(linha[herda]) + volta
    nova[i.item_id] = linha
  }
  return { marcados: resto, divisao: nova }
}

/** O que já foi lançado (lote reaberto) vem marcado e escrito: só essa divisão fecha de novo. */
export function daPrevia(previa: PreviaDoFechar): { marcados: string[]; divisao: Divisao } {
  const marcados: string[] = []
  const divisao: Divisao = {}
  for (const p of previa.lancadas ?? []) {
    if (!previa.armazens.includes(p.armazem)) continue
    if (!marcados.includes(p.armazem)) marcados.push(p.armazem)
    divisao[p.item_id] = { ...(divisao[p.item_id] ?? {}), [p.armazem]: inteiro(p.quantidade) }
  }
  for (const i of previa.itens) {
    const linha = divisao[i.item_id] ?? {}
    for (const m of marcados) if (linha[m] == null) linha[m] = 0
    divisao[i.item_id] = linha
  }
  return { marcados, divisao }
}

/** Quanto do produto vai para o armazém (com um só marcado, a quantidade toda). */
export function quantidadeNo(item: ItemDoFechar, marcados: readonly string[], divisao: Divisao, armazem: string): number {
  if (marcados.length === 1) return marcados[0] === armazem ? inteiro(item.quantidade) : 0
  return inteiro(divisao[item.item_id]?.[armazem])
}

/** Escrito num campo: só inteiro ≥ 0 (o resto vale NaN e a soma não fecha). */
export function lerQuantidade(texto: unknown): number {
  const s = String(texto ?? '').trim()
  if (s === '') return 0
  return /^\d+$/.test(s) ? Number(s) : Number.NaN
}

/** As linhas com a soma diferente: "A soma do dg090 dá 50; o lote tem 60." */
export function somasErradas(itens: readonly ItemDoFechar[], marcados: readonly string[], divisao: Divisao): string[] {
  if (marcados.length < 2) return []
  const avisos: string[] = []
  for (const i of itens) {
    const soma = marcados.reduce((s, m) => s + Number(divisao[i.item_id]?.[m] ?? 0), 0)
    if (Number.isNaN(soma)) avisos.push(`Quantidade inválida no ${i.codigo}.`)
    else if (soma !== inteiro(i.quantidade)) avisos.push(`A soma do ${i.codigo} dá ${soma}; o lote tem ${inteiro(i.quantidade)}.`)
  }
  return avisos
}

/** O botão: "Fechar lote e lançar 140 peças" (lote sem peças: "Fechar lote"). */
export function textoDoBotao(itens: readonly ItemDoFechar[]): string {
  const pecas = pecasDoLote(itens)
  if (!itens.length || pecas <= 0) return 'Fechar lote'
  return `Fechar lote e lançar ${pecas.toLocaleString('pt-BR')} ${pecas === 1 ? 'peça' : 'peças'}`
}

/** Dá para fechar: lote sem peças sempre; senão, um armazém marcado e as somas certas. */
export function podeFechar(itens: readonly ItemDoFechar[], marcados: readonly string[], divisao: Divisao): boolean {
  if (!itens.length) return true
  return marcados.length > 0 && somasErradas(itens, marcados, divisao).length === 0
}

/** O corpo do POST /api/importacao/lotes/{id}/fechar: só as partes com quantidade. */
export function corpoDoFechar(iso: string, itens: readonly ItemDoFechar[], marcados: readonly string[], divisao: Divisao): { fechamento: string; divisao: ParteDoFechar[] } {
  const partes: ParteDoFechar[] = []
  for (const i of itens) {
    for (const armazem of colunas(marcados)) {
      const quantidade = quantidadeNo(i, marcados, divisao, armazem)
      if (quantidade > 0) partes.push({ item_id: i.item_id, armazem, quantidade })
    }
  }
  return { fechamento: iso, divisao: partes }
}
