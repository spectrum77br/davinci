// M-756 (Prévia 144, 11/12/2026): a lista de marketplaces vem do cadastro Cadastros › Contas ›
// Plataforma (composables/usePlataformas.ts). MARKETPLACES (os códigos, na ordem do cadastro),
// MARKETPLACE_LABELS e MARKETPLACE_SHORT (os dois com o Nome do cadastro: ml = "ML", aliexpress =
// "AliExpress", tiktok = "TikTok") são reativos: começam com as 11 de antes (a reserva) e mudam
// sozinhos quando a leitura chega ou o cadastro muda. Quem usa só lê (v-for, [mk], .filter…).
// Código fora do cadastro não tem rótulo: quem mostra usa o código (como já fazia com `?? valor`).
import { reactive } from 'vue'
import { aoMudarPlataformas, carregarPlataformas, type Plataforma } from '~/composables/usePlataformas'

// Código de plataforma do cadastro (as 11 de antes ou uma incluída depois).
export type Marketplace =
  | 'ml' | 'shopee' | 'amazon' | 'aliexpress'
  | 'temu' | 'tiktok' | 'shein' | 'magalu' | 'carrefour' | 'netshoes' | 'site'
  | (string & {})

export const MARKETPLACES: Marketplace[] = reactive<Marketplace[]>([])
export const MARKETPLACE_LABELS: Record<Marketplace, string> = reactive<Record<string, string>>({})
export const MARKETPLACE_SHORT: Record<Marketplace, string> = reactive<Record<string, string>>({})

function espelhar(lista: readonly Plataforma[]) {
  MARKETPLACES.splice(0, MARKETPLACES.length, ...lista.map((p) => p.codigo))
  for (const mapa of [MARKETPLACE_LABELS, MARKETPLACE_SHORT]) {
    for (const k of Object.keys(mapa)) if (!lista.some((p) => p.codigo === k)) delete mapa[k]
    for (const p of lista) mapa[p.codigo] = p.nome
  }
}
aoMudarPlataformas(espelhar)
// Quem só importa as listas também dispara a leitura (no navegador; no servidor fica a reserva).
void carregarPlataformas()

export type StoreStatus =
  | 'active' | 'inactive' | 'closing' | 'banned' | 'pending' | 'under_review'

export const STORE_STATUS_LABELS: Record<StoreStatus, string> = {
  active: 'X',
  inactive: 'inativa',
  closing: 'fechar',
  banned: 'banido',
  pending: '?',
  under_review: '?',
}

export const STORE_STATUS_CLASSES: Record<StoreStatus, string> = {
  active: 'text-green-400 font-semibold',
  inactive: 'text-muted-foreground line-through',
  closing: 'text-amber-400',
  banned: 'text-red-400',
  pending: 'text-muted-foreground',
  under_review: 'text-muted-foreground',
}

export function useMarketplaces() {
  void carregarPlataformas()
  return {
    MARKETPLACES,
    MARKETPLACE_LABELS,
    MARKETPLACE_SHORT,
    STORE_STATUS_LABELS,
    STORE_STATUS_CLASSES,
  }
}
