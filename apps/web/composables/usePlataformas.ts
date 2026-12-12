// M-756 (Prévia 144, 11/12/2026): a lista única de plataformas na tela, lida do cadastro
// Cadastros › Contas › Plataforma (GET /api/plataformas → [{codigo, nome, ordem, simbolo}], na
// ordem do cadastro, para todo usuário logado). O CÓDIGO (ml, shopee…) é a chave de tudo o que é
// gravado, comparado ou filtrado; o NOME é só o que aparece.
//
//   const plataformas = usePlataformas()
//   plataformas.lista()             // Plataforma[] na ordem do cadastro (reativo)
//   plataformas.nome('ml')          // 'ML' ('mercadolivre' vale ml); fora do cadastro → o código
//   plataformas.nome('xyz', 'Hoje') // fora do cadastro → o 2º argumento
//   plataformas.ordem('ml')         // 1; fora do cadastro → 9999 (vai para o fim)
//   plataformas.simbolo('ml')       // endereço da imagem enviada (M-783) ou '' (vale o desenho de hoje)
//
// Um estado só para o app inteiro: a leitura é feita uma vez (e de novo quando uma tela pede depois
// de 60 s, ou com carregar(true) — o cadastro chama depois de mudar). Se a leitura falhar, valem as
// 11 de antes do cadastro (PLATAFORMAS_RESERVA). composables/useMarketplaces.ts segue esta lista
// (MARKETPLACES, MARKETPLACE_LABELS e MARKETPLACE_SHORT).
//
// Hidratação (achado da M-764, 12/12/2026): o servidor desenha sempre com a reserva; se a lista lida
// for aplicada ANTES de o Vue terminar de hidratar o HTML do servidor, ele corrige o texto mas não
// `class`/`title`, e a aba marcada ou a dica ficam erradas depois que o cadastro for reordenado ou
// renomeado. Por isso, enquanto o app hidrata, a lista lida fica guardada e só vale quando ele
// termina (plugins/plataformas-hidratacao.client.ts → esperarHidratacao); aí as telas redesenham
// normalmente.
import { reactive, ref } from 'vue'

export interface Plataforma {
  codigo: string
  nome: string
  ordem: number
  simbolo: string
}

export const PLATAFORMAS_RESERVA: readonly Plataforma[] = Object.freeze([
  ['ml', 'ML'], ['shopee', 'Shopee'], ['amazon', 'Amazon'], ['aliexpress', 'AliExpress'],
  ['temu', 'Temu'], ['tiktok', 'TikTok'], ['shein', 'Shein'], ['magalu', 'Magalu'],
  ['carrefour', 'Carrefour'], ['netshoes', 'Netshoes'], ['site', 'Site'],
].map(([codigo, nome], i) => Object.freeze({ codigo, nome, ordem: i + 1, simbolo: '' })))

export const ORDEM_FORA = 9999
const RELER_APOS_MS = 60_000

/** O código como o cadastro guarda: minúsculo, sem espaço; 'mercadolivre'/'Mercado Livre' → 'ml'. */
export function codigoDaPlataforma(valor: unknown): string {
  const c = String(valor ?? '').replace(/\s+/g, '').toLowerCase()
  return c === 'mercadolivre' || c === 'mercado_livre' ? 'ml' : c
}

const estado = reactive<{ lista: Plataforma[] }>({ lista: PLATAFORMAS_RESERVA.map((p) => ({ ...p })) })
const carregado = ref(false)
let leitura: Promise<void> | null = null
let lidoEm = 0
const ouvintes: Array<(lista: readonly Plataforma[]) => void> = []

// 'antes': o plugin ainda não rodou (o app nem montou); 'hidratando'; 'pronta'.
let fase: 'antes' | 'hidratando' | 'pronta' = 'antes'
let guardada: Plataforma[] | null = null

/** A página veio desenhada do servidor (o mesmo critério do Nuxt). */
function veioDoServidor(): boolean {
  if (typeof window === 'undefined' || typeof document === 'undefined') return false
  const nuxt = (window as any).__NUXT__
  if (nuxt?.serverRendered != null) return !!nuxt.serverRendered
  return (document.getElementById('__NUXT_DATA__') as HTMLElement | null)?.dataset?.ssr === 'true'
}

function segurar(): boolean {
  if (typeof window === 'undefined') return false
  return fase === 'hidratando' || (fase === 'antes' && veioDoServidor())
}

/** Para plugins/plataformas-hidratacao.client.ts: o app vai hidratar. Devolve o "terminou". */
export function esperarHidratacao(): () => void {
  fase = 'hidratando'
  return hidratacaoTerminou
}

/** O app terminou de hidratar (ou nem hidrata): a lista guardada vale agora. */
export function hidratacaoTerminou(): void {
  fase = 'pronta'
  const lista = guardada
  guardada = null
  if (lista) trocar(lista)
}

/** Para quem espelha a lista (useMarketplaces): chamado já com a lista de agora e a cada mudança. */
export function aoMudarPlataformas(fn: (lista: readonly Plataforma[]) => void) {
  ouvintes.push(fn)
  fn(estado.lista)
}

function valida(dados: unknown): Plataforma[] | null {
  if (!Array.isArray(dados)) return null
  const lista: Plataforma[] = []
  for (const p of dados) {
    if (!p || typeof p.codigo !== 'string' || !p.codigo || typeof p.nome !== 'string') continue
    lista.push({ codigo: p.codigo, nome: p.nome, ordem: Number(p.ordem) || 0, simbolo: typeof p.simbolo === 'string' ? p.simbolo : '' })
  }
  return lista.length ? lista.sort((a, b) => a.ordem - b.ordem || a.codigo.localeCompare(b.codigo)) : null
}

function trocar(lista: Plataforma[]) {
  estado.lista.splice(0, estado.lista.length, ...lista)
  carregado.value = true
  lidoEm = Date.now()
  for (const fn of ouvintes) fn(estado.lista)
}

/** Troca a lista (de todas as telas abertas); durante a hidratação, guarda para quando ela terminar. */
export function aplicarPlataformas(dados: unknown): boolean {
  const lista = valida(dados)
  if (!lista) return false
  if (segurar()) {
    guardada = lista
    lidoEm = Date.now()
  } else trocar(lista)
  return true
}

/** Lê /api/plataformas (uma leitura por vez). `forcar` lê de novo mesmo com a lista fresca. */
export function carregarPlataformas(forcar = false): Promise<void> {
  if (typeof window === 'undefined') return Promise.resolve()
  if (leitura) return leitura
  if (!forcar && (carregado.value || guardada) && Date.now() - lidoEm < RELER_APOS_MS) return Promise.resolve()
  const buscar = (globalThis as any).$fetch as ((url: string, opts?: any) => Promise<unknown>) | undefined
  if (!buscar) return Promise.resolve()
  leitura = buscar('/api/plataformas', { credentials: 'include' })
    .then((dados) => { aplicarPlataformas(dados) })
    .catch(() => { /* sem a leitura: fica a lista de agora (a reserva, se nunca leu) */ })
    .finally(() => { leitura = null })
  return leitura
}

function achar(codigo: unknown): Plataforma | undefined {
  const alvo = codigoDaPlataforma(codigo)
  return estado.lista.find((p) => p.codigo === alvo)
}

export function usePlataformas() {
  void carregarPlataformas()
  return {
    lista: (): Plataforma[] => estado.lista,
    nome: (codigo: unknown, padrao?: string): string =>
      achar(codigo)?.nome ?? (padrao !== undefined ? padrao : String(codigo ?? '')),
    ordem: (codigo: unknown): number => achar(codigo)?.ordem ?? ORDEM_FORA,
    simbolo: (codigo: unknown): string => achar(codigo)?.simbolo ?? '',
    carregado,
    carregar: (forcar = true) => carregarPlataformas(forcar),
  }
}
