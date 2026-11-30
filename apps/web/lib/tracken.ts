// Aba Flex › coluna Tracken: a consulta que a TELA faz no rastreio público da
// transportadora do Flex (o Tracken responde 403 ao servidor, fora do Brasil).
// Saiu de pages/logistica.vue em 30/11/2026 para dar para testar sem navegador
// (tests/logistica-flex-tracken-cep.cjs).
//
// OS DOIS CEPs (dono, 30/11/2026 — pedido 311099): o Tracken só acha a remessa
// com o CEP que ELE tem — o da ETIQUETA, que a loja gera com o endereço de
// agora. O cliente que muda o endereço na loja depois da compra deixa o Bling
// com o CEP antigo (311099: Bling 02730-020, etiqueta 02849-020) e a busca com
// o do Bling dizia "ainda não está na transportadora". Por isso o servidor
// manda os dois (`cep_entrega` = o que a loja diz; `cep` = o do Bling) e a
// tela busca PRIMEIRO com o da entrega e, sem achar, com o do Bling. Iguais =
// uma busca só, como antes; sem o da loja, só o do Bling, como antes.

export const TRACKEN_URL = 'https://tracken.app.br/tracken/api/getconsulta/rastreio'

export type TrackenAlvo = {
  logistica_id: string
  pedido: string | null
  rastreio: string | null
  cep: string | null
  cep_entrega?: string | null
}
export type TrackenResultado = { logistica_id: string; lista?: unknown[]; erro?: string }

const digitos = (v: string | null | undefined) => String(v || '').replace(/\D/g, '')

// Os CEPs na ordem da busca: o da entrega (o da etiqueta) e depois o do Bling,
// sem repetir (o mesmo CEP com e sem traço conta como um).
export function cepsDaBusca(a: Pick<TrackenAlvo, 'cep' | 'cep_entrega'>): string[] {
  const out: string[] = []
  for (const c of [a.cep_entrega, a.cep]) {
    const v = (c || '').trim()
    if (v && digitos(v).length === 8 && !out.some((x) => digitos(x) === digitos(v))) out.push(v)
  }
  return out
}

// Os números com que se procura o pedido: o da venda como nota fiscal, o
// rastreio e o da venda como rastreio (o que existir, sem repetir).
export function camposDaBusca(a: Pick<TrackenAlvo, 'pedido' | 'rastreio'>): Array<[string, string]> {
  const tentativas: Array<[string, string]> = []
  for (const [campo, v] of [['notafiscal', a.pedido], ['pedidonf', a.rastreio], ['pedidonf', a.pedido]] as const) {
    const valor = (v || '').trim()
    if (valor && !tentativas.some(([c, x]) => c === campo && x === valor)) tentativas.push([campo, valor])
  }
  return tentativas
}

export type TrackenDeps = {
  // A vez de consultar (uma por vez, com folga) — a fila da tela.
  vez: () => Promise<void>
  // A tela fechou: para sem dizer nada do pedido.
  parar: () => boolean
  // O Tracken bloqueou (429 ou "Failed to fetch"): a tela espera a pausa.
  bloqueou: () => void
  fetch: typeof fetch
  tempoMaxMs: number
}

// Consulta UM pedido. null = o Tracken bloqueou, não respondeu ou a tela
// fechou: nada a dizer do pedido. `lista: []` = nenhum CEP achou.
export async function consultarUmTracken(a: TrackenAlvo, d: TrackenDeps): Promise<TrackenResultado | null> {
  const ceps = cepsDaBusca(a)
  if (!ceps.length) return { logistica_id: a.logistica_id, erro: 'sem o CEP do cliente (nem no Bling nem na loja)' }
  const tentativas = camposDaBusca(a)
  if (!tentativas.length) return { logistica_id: a.logistica_id, erro: 'pedido sem número da plataforma e sem rastreio' }
  for (const cep of ceps) {
    for (const [campo, valor] of tentativas) {
      const corpo = { cpfcnpj: '', notafiscal: '', pedidonf: '', codpedido: '', cepdest: cep, [campo]: valor }
      await d.vez()
      if (d.parar()) return null
      let r: Response
      try {
        r = await d.fetch(TRACKEN_URL, {
          method: 'POST',
          headers: { 'Content-Type': 'text/plain;charset=UTF-8' },
          body: JSON.stringify(corpo),
          credentials: 'omit',
          signal: AbortSignal.timeout(d.tempoMaxMs),
        })
      } catch {
        d.bloqueou()
        return null
      }
      // (Hoje o 429 cai no catch acima — vem sem CORS; aqui, se um dia vier com.)
      if (r.status === 429) {
        d.bloqueou()
        return null
      }
      if (!r.ok) return { logistica_id: a.logistica_id, erro: `o Tracken respondeu ${r.status}` }
      let j: any
      try {
        j = await r.json()
      } catch {
        return { logistica_id: a.logistica_id, erro: 'resposta inesperada do Tracken' }
      }
      if (j?.success && Array.isArray(j.list) && j.list.length) return { logistica_id: a.logistica_id, lista: j.list.slice(0, 20) }
      const msg = String(j?.error || '')
      if (j?.success || /nenhum registro/i.test(msg)) continue
      return { logistica_id: a.logistica_id, erro: msg.slice(0, 250) || 'resposta inesperada do Tracken' }
    }
  }
  return { logistica_id: a.logistica_id, lista: [] }
}

type ComCepDivergente = { cep_divergente?: { bling: string; entrega: string; nf_segura?: boolean } | null }

// O aviso da linha da aba Flex quando o CEP do Bling não é o da entrega.
export function avisoCepDivergente(c: ComCepDivergente): string {
  const d = c.cep_divergente
  if (!d?.bling || !d?.entrega) return ''
  return `CEP do Bling diferente do da entrega (Bling ${d.bling} · entrega ${d.entrega})`
}

// A dica (title) do aviso. A frase da NF só quando o servidor diz que a NF
// automática do DaVinci está de fato segurando o pedido (`nf_segura`) — o ML
// com NF_AUTO_ML=false tem a nota pelo robô do Eduardo, fora dela, e a frase
// faria parecer que a nota está segura (revisão de 30/11).
export function tituloCepDivergente(c: ComCepDivergente): string {
  const d = c.cep_divergente
  if (!d?.bling || !d?.entrega) return ''
  const base = 'O cliente mudou o endereço na loja depois da compra: a etiqueta (e a transportadora) tem o CEP da entrega; o Bling ficou com o antigo.'
  return d.nf_segura
    ? `${base} A NF automática do DaVinci segura este pedido até o endereço ser corrigido no Bling.`
    : base
}
