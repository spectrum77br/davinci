// Ordem das colunas de uma tabela, mudada arrastando a linha no menu Layout ▾ (M-470, 04/12/2026).
// Aqui só as regras, sem tela nem navegador: a peça que arrasta, mostra e grava é o
// composables/useOrdemColunas.ts. A tela guarda neste navegador a lista inteira das chaves das
// colunas (marcadas ou não), em JSON, numa chave só dela (ex.: "consorcio.colunasOrdem").

/** O que lê o que está guardado (o localStorage, ou um de mentira nos testes). */
export type Armazem = { getItem(chave: string): string | null }

/**
 * A ordem guardada (texto JSON) sobre a de fábrica. Coluna desconhecida ou repetida sai; coluna
 * nova (que a lista guardada não tem) entra logo após a que vem antes dela na fábrica, ou no
 * começo. Sem texto ou estragado = a de fábrica.
 */
export function lerOrdem(texto: string | null | undefined, fabrica: readonly string[]): string[] {
  let lida: unknown = null
  try {
    lida = texto ? JSON.parse(texto) : null
  } catch { /* estragado: a de fábrica */ }
  if (!Array.isArray(lida)) return [...fabrica]
  const ordem: string[] = []
  for (const chave of lida) {
    if (typeof chave === 'string' && fabrica.includes(chave) && !ordem.includes(chave)) ordem.push(chave)
  }
  // Na ordem da fábrica: a anterior de uma nova já está na lista (guardada ou recém-posta).
  fabrica.forEach((chave, i) => {
    if (ordem.includes(chave)) return
    const anterior = i > 0 ? ordem.indexOf(fabrica[i - 1]!) : -1
    ordem.splice(anterior + 1, 0, chave)
  })
  return ordem
}

/** A ordem desta tela: sem chave (só na memória) ou sem armazém (navegador sem localStorage) = a de fábrica. */
export function ordemGuardada(chave: string | null | undefined, fabrica: readonly string[], armazem?: Armazem | null): string[] {
  if (!chave || !armazem) return [...fabrica]
  try {
    return lerOrdem(armazem.getItem(chave), fabrica)
  } catch {
    return [...fabrica]
  }
}

/**
 * Leva `chave` para antes de `antesDe`. `antesDe` null = no fim do menu: logo após a última linha
 * dele (`noMenu`), antes das colunas que não aparecem no menu (só ADM, de outro departamento...),
 * que ficam no lugar. Sem `noMenu`, todas estão no menu. Chave fora da lista: nada muda. Solta onde
 * estava no menu (a mesma linha embaixo, ou no fim se era a última): também não, mesmo que entre as
 * duas haja colunas que não aparecem nele (M-477).
 */
export function moverColuna(ordem: readonly string[], chave: string, antesDe: string | null, noMenu?: readonly string[]): string[] {
  if (!ordem.includes(chave) || chave === antesDe) return [...ordem]
  if (noMenu) {
    const menu = ordem.filter((c) => noMenu.includes(c))
    if ((menu[menu.indexOf(chave) + 1] ?? null) === antesDe) return [...ordem]
  }
  const resto = ordem.filter((c) => c !== chave)
  let lugar: number
  if (antesDe != null) {
    lugar = resto.indexOf(antesDe)
    if (lugar < 0) return [...ordem]
  } else if (noMenu) {
    const ultima = resto.reduce((u, c, i) => (noMenu.includes(c) ? i : u), -1)
    lugar = ultima < 0 ? ordem.indexOf(chave) : ultima + 1
  } else {
    lugar = resto.length
  }
  resto.splice(lugar, 0, chave)
  return resto
}

export function mesmaOrdem(a: readonly string[], b: readonly string[]): boolean {
  return a.length === b.length && a.every((c, i) => c === b[i])
}

/**
 * Onde o traço do arrasto entra: antes da 1ª linha (de cima para baixo) cujo meio está abaixo do
 * ponteiro (`y`, na vertical da tela). null = depois da última.
 */
export function alvoDoTraco(linhas: readonly { chave: string, meio: number }[], y: number): string | null {
  return linhas.find((l) => l.meio > y)?.chave ?? null
}

/** A coluna no cabeçalho da tabela: onde ela começa e acaba na tela, na horizontal. */
export type CaixaDoCabecalho = { chave: string, esquerda: number, direita: number }

/**
 * Arrastando a coluna pelo próprio cabeçalho da tabela (08/12/2026): o vão entre colunas mais perto
 * do ponteiro (`x`, na horizontal da tela), que é onde o traço fica. `antesDe` = a coluna logo
 * depois dele (null = depois da última; undefined = o vão é um dos dois ao lado dela mesma: ali ela
 * já está, sem traço e sem mudar nada). Coluna que não está no cabeçalho: null.
 */
export function vaoDoCabecalho(caixas: readonly CaixaDoCabecalho[], chave: string, x: number): { x: number, antesDe: string | null | undefined } | null {
  const de = caixas.findIndex((c) => c.chave === chave)
  if (de < 0) return null
  const vaos = [...caixas.map((c) => c.esquerda), caixas[caixas.length - 1]!.direita]
  let em = 0
  vaos.forEach((v, i) => {
    if (Math.abs(v - x) < Math.abs(vaos[em]! - x)) em = i
  })
  return { x: vaos[em]!, antesDe: em === de || em === de + 1 ? undefined : (caixas[em]?.chave ?? null) }
}
