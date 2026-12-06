// Barra da sub-aba Importação (Celular, Eletro e Mala) — M-281 (02/12/2026): a busca, o Estoque ▾,
// o Layout ▾ (colunas e "Filtrar") e o nome do arquivo do Excel ▾. Só as regras, sem tela: a página
// (pages/importacao.vue) guarda o estado e desenha os menus; tests/importacao-m281.cjs roda estas
// funções soltas (por isso sem import).
//
// Regras do pedido:
//  - Buscar: em codigo_estoque, sku, nome_estoque e Descrição, sem diferenciar maiúscula nem acento;
//  - filtro de caixas (Estoque, Produto modelo, Produto modelo fabricante, Cor, Reposição): guarda as
//    DESMARCADAS — tudo marcado = sem filtro; nada marcado = nenhuma linha; no mesmo filtro soma (ou);
//    nome novo (que apareceu depois) entra marcado;
//  - filtro de número (Custo, 30d): Igual a (já marcado), Maior que ou Menor que e o valor; Maior e
//    Menor não incluem o igual; vazio ou inválido = sem filtro; vírgula é decimal, ponto é milhar;
//  - linha sem número não passa em filtro de número nem no Estoque ligado;
//  - Lote (M-410, 03/12/2026): uma caixa por lote em aberto, pelo id; passa a linha com Quant em algum
//    lote marcado (a página diz quem passa; opcoesDeLotes, aqui, diz as caixas);
//  - filtros e busca juntos (e), mesmo com a coluna escondida.

export type OpcaoFiltro = { valor: string; rotulo: string }
export type Comparacao = 'eq' | 'gt' | 'lt'
export type FiltroNumero = { op: Comparacao; texto: string }

// "(em branco)": a linha sem o nome (Produto modelo, Produto modelo fabricante, Cor). Fica no fim.
export const EM_BRANCO = ''
export const ROTULO_EM_BRANCO = '(em branco)'

export const COMPARACOES: ReadonlyArray<{ valor: Comparacao; rotulo: string }> = [
  { valor: 'eq', rotulo: 'Igual a' },
  { valor: 'gt', rotulo: 'Maior que' },
  { valor: 'lt', rotulo: 'Menor que' },
]

// Estoque (o botão da barra e o "Filtrar" da linha Estoque do Layout: o mesmo estado).
export const OPCOES_ESTOQUE: ReadonlyArray<OpcaoFiltro> = [
  { valor: 'negativo', rotulo: 'Negativo' },
  { valor: 'positivo', rotulo: 'Positivo' },
  { valor: 'zerado', rotulo: 'Zerado' },
]

// Reposição, como o filtro de antes: Falta (abaixo de 0), Sem dado ("—"), Sobra (0 ou mais).
export const OPCOES_REPOSICAO: ReadonlyArray<OpcaoFiltro> = [
  { valor: 'falta', rotulo: 'Falta' },
  { valor: 'sem_dado', rotulo: 'Sem dado' },
  { valor: 'sobra', rotulo: 'Sobra' },
]

// Os filtros da barra e do Layout. 'nomes' = caixas com os nomes do departamento; 'caixas' = caixas
// fixas (no Lote, os lotes em aberto); 'numero' = Igual a / Maior que / Menor que e o valor.
export type ChaveFiltro = 'produto_modelo' | 'produto_modelo_fabricante' | 'cor' | 'custo' | 'estoque' | 'vendas_30d' | 'reposicao' | 'lote'
export type FiltroNomes = 'produto_modelo' | 'produto_modelo_fabricante' | 'cor'
export type FiltroCaixas = FiltroNomes | 'estoque' | 'reposicao' | 'lote'
export type FiltroDeNumero = 'custo' | 'vendas_30d'
export const FILTROS_NOMES: ReadonlyArray<FiltroNomes> = ['produto_modelo', 'produto_modelo_fabricante', 'cor']
export const FILTROS_NUMERO: ReadonlyArray<FiltroDeNumero> = ['custo', 'vendas_30d']
export const FILTROS_CAIXAS: ReadonlyArray<FiltroCaixas> = [...FILTROS_NOMES, 'estoque', 'reposicao', 'lote']

// O Layout ▾: as caixinhas, nesta ordem (a de fábrica das colunas), começam marcadas. A Descrição não sai
// (DUIMP e NCM, que ficavam fora, saíram da tabela na M-520). M-410 (03/12/2026): "Lote" são as colunas dos lotes em
// aberto (antes, não saíam). "Filtrar" em todas, menos Código e Lotes fechados. O rótulo do campo do
// número: "R$" no Custo, "Vendas" no 30d.
export type ChaveLayout = 'produto_modelo' | 'produto_modelo_fabricante' | 'cor' | 'codigo' | 'custo' | 'estoque' | 'vendas_30d' | 'reposicao' | 'lote' | 'lotes_fechados'
export const COLUNAS_LAYOUT: ReadonlyArray<{ chave: ChaveLayout; rotulo: string; filtro: ChaveFiltro | null }> = [
  { chave: 'produto_modelo', rotulo: 'Produto modelo', filtro: 'produto_modelo' },
  { chave: 'produto_modelo_fabricante', rotulo: 'Produto modelo fabricante', filtro: 'produto_modelo_fabricante' },
  { chave: 'cor', rotulo: 'Cor', filtro: 'cor' },
  { chave: 'codigo', rotulo: 'Código', filtro: null },
  { chave: 'custo', rotulo: 'Custo', filtro: 'custo' },
  { chave: 'estoque', rotulo: 'Estoque', filtro: 'estoque' },
  { chave: 'vendas_30d', rotulo: '30d', filtro: 'vendas_30d' },
  { chave: 'reposicao', rotulo: 'Reposição', filtro: 'reposicao' },
  { chave: 'lote', rotulo: 'Lote', filtro: 'lote' },
  { chave: 'lotes_fechados', rotulo: 'Lotes fechados', filtro: null },
]
export const ROTULO_NUMERO: Record<FiltroDeNumero, string> = { custo: 'R$', vendas_30d: 'Vendas' }
// Com mais de 8 nomes, a caixa ganha a busca no alto ("Buscar modelo…" ou "Buscar cor…").
export const NOMES_SEM_BUSCA = 8
export const PLACEHOLDER_BUSCA: Record<FiltroNomes, string> = {
  produto_modelo: 'Buscar modelo…',
  produto_modelo_fabricante: 'Buscar modelo…',
  cor: 'Buscar cor…',
}

// As colunas escondidas ficam neste navegador, uma chave só para os 3 departamentos (guarda as
// DESMARCADAS: vazio = tudo à mostra).
export const CHAVE_COLUNAS_OCULTAS = 'importacao.colunasOcultas'
export function lerColunasOcultas(texto: string | null | undefined): ChaveLayout[] {
  const validas = new Set<string>(COLUNAS_LAYOUT.map((c) => c.chave))
  const lidas = String(texto ?? '').split(',').map((s) => s.trim()).filter((s) => validas.has(s))
  return [...new Set(lidas)] as ChaveLayout[]
}

// Sem acento, minúsculo e com um espaço só: a comparação da busca e da busca dos nomes.
export function semAcento(v: unknown): string {
  return String(v ?? '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/\s+/g, ' ').trim()
}

// A busca da barra: passa a linha em que algum dos campos tem o texto (vazio = todas).
export function passaBusca(campos: ReadonlyArray<unknown>, busca: string): boolean {
  const q = semAcento(busca)
  if (!q) return true
  return campos.some((c) => semAcento(c).includes(q))
}

// O número digitado no Custo e no 30d. Vírgula é decimal e ponto é milhar: "630", "630,5",
// "1.234", "1.234,56" (o "R$" na frente é ignorado). Vazio ou outra coisa ("630.50", "-5", "abc",
// "1.23") = null (sem filtro).
export function numeroDigitado(texto: unknown): number | null {
  const t = String(texto ?? '').trim().replace(/^R\$\s*/i, '')
  const m = /^(\d{1,3}(?:\.\d{3})+|\d+)(?:,(\d+))?$/.exec(t)
  if (!m) return null
  const n = Number(`${m[1].replace(/\./g, '')}${m[2] ? `.${m[2]}` : ''}`)
  return Number.isFinite(n) ? n : null
}

// Filtro de número ligado = o valor digitado é um número.
export function numeroLigado(f: FiltroNumero | undefined): boolean {
  return !!f && numeroDigitado(f.texto) != null
}

// Passa no filtro de número? Desligado, passa; linha sem número, não. `casas`: compara com o valor
// arredondado como a tela mostra (Custo: centavos — "629,995" é "630,00" e é igual a 630).
export function passaNumero(valor: number | null | undefined, f: FiltroNumero | undefined, casas: number | null = null): boolean {
  if (!f) return true
  const alvo = numeroDigitado(f.texto)
  if (alvo == null) return true
  if (valor == null || !Number.isFinite(Number(valor))) return false
  const escala = casas == null ? 1 : 10 ** casas
  const arredonda = (n: number) => (casas == null ? n : Math.round(n * escala))
  const a = arredonda(Number(valor))
  const b = arredonda(alvo)
  return f.op === 'gt' ? a > b : f.op === 'lt' ? a < b : a === b
}

// Em que caixa do Estoque a linha cai; sem número = null (não passa com o filtro ligado).
export function chaveEstoque(v: number | null | undefined): string | null {
  if (v == null || !Number.isFinite(Number(v))) return null
  const n = Number(v)
  return n < 0 ? 'negativo' : n > 0 ? 'positivo' : 'zerado'
}

// Em que caixa da Reposição a linha cai: sem conta ("—") é "Sem dado".
export function chaveReposicao(valor: number | null | undefined): string {
  if (valor == null || !Number.isFinite(Number(valor))) return 'sem_dado'
  return Number(valor) < 0 ? 'falta' : 'sobra'
}

// O nome da linha num filtro de nomes ('' = "(em branco)").
export function chaveNome(v: unknown): string {
  return String(v ?? '').trim()
}

// As caixas de um filtro de nomes: os nomes do departamento em A–Z, com o número na ordem (Kit 2
// antes de Kit 10), sem repetir, e "(em branco)" no fim se alguma linha não tiver.
const ORDEM_NOMES = new Intl.Collator('pt-BR', { numeric: true, sensitivity: 'base' })
export function opcoesDeNomes(valores: Iterable<unknown>): OpcaoFiltro[] {
  const vistos = new Set<string>()
  let branco = false
  for (const v of valores) {
    const n = chaveNome(v)
    if (n) vistos.add(n)
    else branco = true
  }
  const az = [...vistos].sort((a, b) => ORDEM_NOMES.compare(a, b) || (a < b ? -1 : a > b ? 1 : 0))
  return [...az.map((n) => ({ valor: n, rotulo: n })), ...(branco ? [{ valor: EM_BRANCO, rotulo: ROTULO_EM_BRANCO }] : [])]
}

// M-410: as caixas do filtro Lote: os lotes em aberto, na ordem das colunas, com o nome em maiúsculas.
// Cada caixa é um lote, pelo id (dois com o mesmo nome aparecem duas vezes).
export const SEM_LOTE_ABERTO = 'Nenhum lote em aberto'
export function opcoesDeLotes(lotes: ReadonlyArray<{ id: string; nome: string; is_aberto: boolean }>): OpcaoFiltro[] {
  return lotes.filter((l) => l.is_aberto).map((l) => ({ valor: l.id, rotulo: l.nome.toUpperCase() }))
}

// A busca de dentro da caixa só esconde nomes (o "(em branco)" fica); marcas e "Marcar todas ·
// Limpar" valem para todos.
export function nomeEscondido(opcao: OpcaoFiltro, busca: string): boolean {
  const q = semAcento(busca)
  return !!q && opcao.valor !== EM_BRANCO && !semAcento(opcao.rotulo).includes(q)
}

// Ligado = alguma caixa que existe está desmarcada.
export function caixasLigado(desmarcadas: ReadonlyArray<string> | undefined, opcoes: ReadonlyArray<OpcaoFiltro>): boolean {
  if (!desmarcadas?.length) return false
  const off = new Set(desmarcadas)
  return opcoes.some((o) => off.has(o.valor))
}

// Passa no filtro de caixas? Desligado, passa; sem chave (Estoque sem número), não; senão, a caixa
// dela tem de estar marcada.
export function passaCaixas(chave: string | null, desmarcadas: ReadonlyArray<string> | undefined, opcoes: ReadonlyArray<OpcaoFiltro>): boolean {
  if (!caixasLigado(desmarcadas, opcoes)) return true
  if (chave == null) return false
  return !desmarcadas!.includes(chave)
}

// "compras-celular-2026-12-02.xlsx": a lista como está na tela (M-517: antes "importacao-…").
export function nomeArquivoLista(categoria: string, hojeIso: string): string {
  return `compras-${categoria}-${hojeIso}.xlsx`
}

// Número de verdade no Excel; vazio (ou o que não é número) em branco.
export function numeroOuVazio(v: unknown): number | '' {
  if (v == null || v === '') return ''
  const n = Number(v)
  return Number.isFinite(n) ? n : ''
}

// "68 produtos · 3 lotes" (os à vista); 1 no singular.
export function textoContagem(produtos: number, lotes: number): string {
  return `${produtos} ${produtos === 1 ? 'produto' : 'produtos'} · ${lotes} ${lotes === 1 ? 'lote' : 'lotes'}`
}
