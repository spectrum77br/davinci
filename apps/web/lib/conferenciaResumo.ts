// Conferência › Resumo (M-429): as linhas (M-999), o texto, a cor e a largura das colunas da tabela. Os números vêm
// prontos do GET /api/marketing/conferencia-shopee/resumo: aqui nada é somado nem recalculado.
import { dinheiro, inteiro, percentual } from './conferencia'

export type PlataformaResumo = 'shopee' | 'ml' | 'amazon' | 'tiktok'
export type ModoResumo = 'diario' | 'semanal' | 'quinzenal' | 'mensal'
type Tipo = 'dinheiro' | 'inteiro' | 'porcentagem'
type Unidade = '%' | 'p.p.'
type Bom = 'sobe' | 'desce' | 'neutro'
/** Um número por centro de custo (pelo id) e o "geral"; null = sem dado. */
type PorCentro = Record<string, number | null>

export interface RespostaResumo {
  plataforma: PlataformaResumo
  modo: ModoResumo
  atualizado_texto: string
  centros: { id: string; nome: string }[]
  periodos: { rotulo: string }[]
  variacao_rotulo: string
  linhas: {
    chave: string
    rotulo: string
    tipo: Tipo
    bom: Bom
    valores: PorCentro[]
    variacao: { unidade: Unidade; valores: PorCentro }
  }[]
}

/** Os parâmetros da rota do Resumo e do Excel dele. Sem `centros` = todos; [] = nenhum. */
export function consultaDoResumo(plataforma: PlataformaResumo, modo: ModoResumo, centros?: string[]): string {
  return new URLSearchParams({ plataforma, modo, ...(centros && { centros: centros.join() }) }).toString()
}

/** 1234.5 → "1.234,50" (sem "R$"), 1442815 → "1.442.815", 0.27 → "0,27%"; null → "—". */
export function textoValor(v: number | null | undefined, tipo: Tipo): string {
  if (tipo === 'dinheiro') return dinheiro(v).replace('R$ ', '')
  return tipo === 'inteiro' ? inteiro(v) : percentual(v, 2)
}

/** Para que lado foi a Variação: 0 = empate (menos que 0,05% ou 0,005 p.p.) ou sem dado. */
function sentido(v: number | null | undefined, unidade: Unidade): number {
  return v == null || Math.abs(v) < (unidade === '%' ? 0.05 : 0.005) ? 0 : Math.sign(v)
}

/** 42 → "+42,0%", -0.06 → "−0,06 p.p."; empate sai sem sinal; null → "—". */
export function textoVariacao(v: number | null | undefined, unidade: Unidade): string {
  if (v == null) return '—'
  const sinal = ['−', '', '+'][sentido(v, unidade) + 1]
  const numero = unidade === '%' ? percentual(Math.abs(v), 1) : percentual(Math.abs(v), 2).replace('%', ' p.p.')
  return sinal + numero
}

/** Verde no que é bom para a métrica, vermelho no contrário. */
export function corVariacao(v: number | null | undefined, unidade: Unidade, bom: Bom): 'verde' | 'vermelho' | 'nenhuma' {
  const s = sentido(v, unidade)
  if (!s || bom === 'neutro') return 'nenhuma'
  return (s > 0) === (bom === 'sobe') ? 'verde' : 'vermelho'
}

/** As colunas de cada período (e da Variação): os centros e, com 2 ou mais, o Geral no fim. */
export function colunasDoResumo(centros: RespostaResumo['centros']): { id: string; nome: string }[] {
  return centros.length > 1 ? [...centros, { id: 'geral', nome: 'Geral' }] : centros
}

type Linha = RespostaResumo['linhas'][number]

/** M-999 (Prévia 178): as 2 colunas de cada centro (e do Geral) em cada período e na Variação. */
export const METADES = ['Afiliados', 'Ads'] as const

/** Uma linha da tabela: o par Afiliados | Ads, ou uma célula só (colspan 2) no centro. */
export interface LinhaDaTela {
  chave: string
  rotulo: string
  /** A linha do servidor inteira de cada metade (tipo, bom, valores, variação): [afiliados, Ads] ou [ela só]. */
  metades: Linha[]
}

// As linhas do servidor (resumo.py) que viram par, com o nome da linha da tela.
const PARES: [rotulo: string, afiliados: string, ads: string][] = [
  ['Vendas (R$)', 'vendas_afiliados', 'vendas_ads'],
  ['Impressões', 'impressoes_afiliados', 'impressoes_ads'],
  ['Conversão', 'conversao_afiliados', 'conversao_ads'],
  ['Investimento (R$)', 'invest_afiliados', 'invest_ads'],
]

/**
 * As linhas da tela (M-999): as 10 do servidor viram 6, os 4 pares (Afiliados à esquerda) e, numa
 * célula só, as que não têm par (% investimento / vendas e Vendas no período), na ordem que vieram.
 * Par que veio pela metade: a metade que veio fica sozinha, com o nome dela. Nenhum centro marcado:
 * as 10 de antes, como vieram (só o nome aparece). PURA.
 */
export function linhasDaTela(r: Pick<RespostaResumo, 'centros' | 'linhas'>): LinhaDaTela[] {
  const sozinha = (l: Linha): LinhaDaTela => ({ chave: l.chave, rotulo: l.rotulo, metades: [l] })
  if (!r.centros.length) return r.linhas.map(sozinha)
  const soltas = new Map(r.linhas.map((l) => [l.chave, l]))
  const pares = PARES.flatMap(([rotulo, ...chaves]): LinhaDaTela[] => {
    const metades = chaves.map((c) => soltas.get(c))
    if (!metades.every((m): m is Linha => !!m)) return []
    for (const c of chaves) soltas.delete(c)
    return [{ chave: chaves.join('|'), rotulo, metades }]
  })
  return [...pares, ...r.linhas.filter((l) => soltas.get(l.chave) === l).map(sozinha)]
}

// Do folgado ao apertado: `lado` = de cada lado do texto; `grupo` = antes de cada período.
const APERTOS = [
  { lado: 4, grupo: 16, letra: 12 },
  { lado: 2, grupo: 16, letra: 12 },
  { lado: 2, grupo: 8, letra: 12 },
  { lado: 2, grupo: 16, letra: 11 },
  { lado: 2, grupo: 8, letra: 11 },
]

export interface Medidas {
  letra: number
  grupo: number
  metrica: number
  /** As colunas de um período (os 4 iguais) e as da Variação: 2 por centro (Afiliados | Ads), com o
   *  recuo do grupo na 1ª (o Afiliados do 1º centro). */
  periodo: number[]
  variacao: number[]
  /** null = cabe (a tabela ocupa tudo e o resto da divisão fica na Métrica); senão, rola de lado. */
  largura: number | null
}

const soma = (ns: number[]) => ns.reduce((a, b) => a + b, 0)

/**
 * A largura de cada coluna, pelo texto. `medir` = a largura de um texto na tela. Não coube em
 * `disponivel`: recuos menores e, depois, letra 11px; ainda não, volta ao normal e rola de lado.
 */
export function medidasDoResumo(
  r: RespostaResumo, disponivel: number, medir: (texto: string, letra: number, negrito: boolean) => number,
): Medidas {
  const colunas = colunasDoResumo(r.centros)
  const linhas = linhasDaTela(r)
  const pares = linhas.filter((l) => l.metades.length === 2)
  const unicas = linhas.filter((l) => l.metades.length === 1)
  const opcoes = APERTOS.map((a) => {
    const maior = (textos: string[], letra: number, negrito: boolean) =>
      Math.ceil(Math.max(0, ...textos.map((t) => medir(t, letra, negrito)))) + 2 * a.lado
    // Um grupo de colunas, 2 por centro: cada metade com o rótulo dela e o maior texto dela nos pares;
    // o par cabe a célula só e, com 2 ou mais centros, o nome do centro (o que falta, metade em cada
    // uma); o título do grupo cabe em todas.
    const grupo = (textos: (l: Linha, id: string) => string[], titulos: string[]) => {
      const cols = colunas.flatMap((c) => {
        const negrito = c.id === 'geral'
        const par = METADES.map((rotulo, k) =>
          Math.max(maior([rotulo], 11, true), maior(pares.flatMap((l) => textos(l.metades[k], c.id)), a.letra, negrito)))
        const junto = Math.max(
          maior(unicas.flatMap((l) => textos(l.metades[0], c.id)), a.letra, negrito),
          colunas.length > 1 ? maior([c.nome], 11, true) : 0,
        )
        const falta = Math.ceil(Math.max(0, junto - soma(par)) / 2)
        return par.map((w) => w + falta)
      })
      const falta = Math.ceil(Math.max(0, maior(titulos, 11, true) - soma(cols)) / cols.length)
      return cols.map((w, i) => w + falta + (i ? 0 : a.grupo))
    }
    const periodo = grupo((l, id) => l.valores.map((v) => textoValor(v[id], l.tipo)), r.periodos.map((p) => p.rotulo))
    const variacao = grupo((l, id) => [textoVariacao(l.variacao.valores[id], l.variacao.unidade)], [r.variacao_rotulo])
    // No celular o nome da métrica quebra em 2 linhas (cabem nos 34px) para sobrar tela aos números.
    // Com 1 centro, o nome dele fica embaixo da "Métrica", no cabeçalho.
    const metrica = disponivel < 640 ? 112 : 8 + Math.max(
      maior(linhas.map((l) => l.rotulo), a.letra, false),
      colunas.length === 1 ? maior([colunas[0].nome], 11, true) : 0,
    )
    return { letra: a.letra, grupo: a.grupo, metrica, periodo, variacao, largura: metrica + r.periodos.length * soma(periodo) + soma(variacao) }
  })
  const cabe = opcoes.find((o) => o.largura <= disponivel)
  if (!cabe) return opcoes[0]
  const sobra = Math.floor((disponivel - cabe.largura) / ((r.periodos.length + 1) * 2 * colunas.length))
  const mais = (w: number) => w + sobra
  return { ...cabe, periodo: cabe.periodo.map(mais), variacao: cabe.variacao.map(mais), largura: null }
}
