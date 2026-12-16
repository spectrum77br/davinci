// Cadastros › Usuários › Histórico (M-967): põe o caminho da tela aberta (lib/localDaTela) nos pedidos
// que vão para a API do próprio DaVinci. Sem Nuxt aqui, para o teste rodar solto.
import { CABECALHO_LOCAL, valorDoCabecalho } from '~/lib/localDaTela'

let lerLocal: () => string | null = () => null

/** O plugin diz como ler a tela aberta; no servidor (SSR) ninguém diz e nada é mandado. */
export function usarLocal(ler: () => string | null) {
  lerLocal = ler
}

/** Os cabeçalhos do pedido com o Local junto. Sem tela conhecida, os mesmos que vieram. */
export function comLocal(cabecalhos?: HeadersInit): HeadersInit | undefined {
  let local: string | null = null
  try {
    local = lerLocal()
  } catch { /* o Histórico nunca atrapalha o pedido */ }
  if (!local) return cabecalhos
  const todos = new Headers(cabecalhos)
  todos.set(CABECALHO_LOCAL, valorDoCabecalho(local))
  return todos
}

/** Só a API do próprio site: endereço de fora (TikTok, Google) nunca recebe o cabeçalho. */
export function ehDaApi(endereco: string, origem: string): boolean {
  try {
    const u = new URL(endereco, origem)
    return u.origin === origem && u.pathname.startsWith('/api/')
  } catch {
    return false
  }
}

/** Os pedidos feitos direto no `fetch` (Excel, etiquetas, planilhas), que não passam pelo useApi. */
export function fetchComLocal(real: typeof fetch, origem: string): typeof fetch {
  return (entrada, opcoes) => {
    const pedido = typeof Request !== 'undefined' && entrada instanceof Request ? entrada : null
    if (!ehDaApi(pedido ? pedido.url : String(entrada), origem)) return real(entrada, opcoes)
    const antes = opcoes?.headers ?? pedido?.headers
    const depois = comLocal(antes)
    return depois === antes ? real(entrada, opcoes) : real(entrada, { ...opcoes, headers: depois })
  }
}
