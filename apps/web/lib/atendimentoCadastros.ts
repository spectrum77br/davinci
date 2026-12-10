// M-731 (Harry 10/12/2026, Prévia 138, 3 de 3): as réguas PURAS de Cadastros › Atendimento — Contas
// (pages/cadastro-atendimento-contas.vue) e Zap (pages/cadastro-atendimento-zap.vue). Aqui não há
// tela nem rede: o teste (tests/cadastro-atendimento-m731.cjs) confere cada régua.
//
// Pedido do dono: "resumir o erro… passando o mouse mostra o tempo em aberto e observações";
// "Última leitura, apenas o tempo em aberto em horas"; "agente ativado ou desativado"; "ativado e
// desativado não precisa ficar dentro de uma célula verde".

export const VAZIO = '—'

// ── o erro resumido em poucas palavras ───────────────────────────────────────
// Na ordem em que se confere (a primeira que bate vale). Os textos de hoje na produção (10/12/2026)
// que cada uma pega estão no teste: "DaVinci fora (HTTP 502)", "imap TimeoutError", "ReadTimeout",
// "ConnectTimeout", "ConnectError", "ProxyError", "invalid_acceess_token", "missing refresh_token",
// "HTTP 503", "code=500", "HTTP 400 bad_request", "401/105005", "DBAPIError"…
// O "DaVinci fora" vem antes de tudo (o robô do Mac mini não conseguiu entregar: o 502 é do DaVinci,
// não da plataforma); o tempo esgotado antes da falta de conexão ("ConnectTimeout" é demora).
export const RESUMOS_DE_ERRO: ReadonlyArray<{ resumo: string; regra: RegExp }> = [
  { resumo: 'DaVinci fora do ar', regra: /davinci fora|davinci (est[aá] )?fora do ar/i },
  { resumo: 'Erro de proxy', regra: /proxy/i },
  { resumo: 'Token vencido', regra: /invalid_ac+e+s+_token|access[_ ]token (inv[aá]lid|expir)|refresh_token|token (vencido|expirado|inv[aá]lido|revogado)|expired[_ ]token|token[_ ]expired/i },
  { resumo: 'Demorou a responder', regra: /timeout|timed out|tempo esgotado/i },
  { resumo: 'Sem conexão', regra: /connecterror|connection (refused|reset|error)|sem conex[aã]o/i },
  { resumo: 'Erro no banco', regra: /dbapierror|integrityerror|operationalerror|programmingerror|asyncpg|sqlalchemy|erro no banco/i },
  { resumo: 'Plataforma fora do ar', regra: /\bhttp 5\d\d\b|\bcode=5\d\d\b|\b5\d\d (internal|service|bad gateway|gateway)/i },
  { resumo: 'Pedido recusado', regra: /\bhttp 4\d\d\b|\bcode=4\d\d\b|\b4\d\d\/\d+|\b4\d\d (bad_request|unauthorized|forbidden|not found|too many)/i },
]
export const OUTRO_ERRO = 'Outro erro'

/** O erro em poucas palavras ('' = sem erro). */
export function resumoDoErro(texto: string | null | undefined): string {
  const t = String(texto ?? '').trim()
  if (!t) return ''
  return RESUMOS_DE_ERRO.find((r) => r.regra.test(t))?.resumo ?? OUTRO_ERRO
}

// ── as horas ─────────────────────────────────────────────────────────────────
function instante(iso: string | null | undefined): number | null {
  if (!iso) return null
  const t = new Date(iso).getTime()
  return Number.isNaN(t) ? null : t
}

/** Só as horas desde `iso`: "< 1 h", "3 h", "241 h" (para baixo); '' sem data. */
export function horasDesde(iso: string | null | undefined, agora: number): string {
  const t = instante(iso)
  if (t === null) return ''
  const h = Math.floor(Math.max(0, agora - t) / 3_600_000)
  return h < 1 ? '< 1 h' : `${h.toLocaleString('pt-BR')} h`
}

/** "Já leu de novo depois": a última leitura boa é mais nova que o erro. */
export function erroResolvido(c: { ultimo_ok_em?: string | null; ultimo_erro_em?: string | null }): boolean {
  const ok = instante(c.ultimo_ok_em)
  const er = instante(c.ultimo_erro_em)
  return ok !== null && er !== null && ok > er
}

/** O que aparece com o mouse sobre o erro: o tempo em aberto (ou "já resolvido") e a mensagem inteira. */
export function dicaDoErro(
  c: { ultimo_erro?: string | null; ultimo_erro_em?: string | null; ultimo_ok_em?: string | null },
  agora: number,
): string {
  const msg = String(c.ultimo_erro ?? '').trim()
  if (!msg) return ''
  const horas = horasDesde(c.ultimo_erro_em, agora)
  const aberto = erroResolvido(c) ? 'já resolvido: leu de novo depois' : `Em aberto: ${horas || VAZIO}`
  return `${aberto}\nObservações: ${msg}`
}

// ── Ativado / Desativado (texto simples, sem cor) ────────────────────────────
export const ATIVADO = 'Ativado'
export const DESATIVADO = 'Desativado'
export function ativadoTexto(v: boolean | null | undefined): string {
  return v ? ATIVADO : DESATIVADO
}

// A Conexão do Zap (os códigos de `zap_saude.conexao`): "Ativado" é o número na API do WhatsApp
// funcionando (conectado; ainda sem mensagem; o webhook só não conferido na última leitura);
// "Desativado", fora da API (no celular, sem registro) ou parado por token, assinatura, restrição
// ou erro da Meta. O motivo de hoje fica no título da célula (passando o mouse).
export const CONEXAO_ATIVADA = ['conectado', 'sem_eventos', 'webhook_nao_conferido']
export function conexaoTexto(codigo: string | null | undefined): string {
  return ativadoTexto(CONEXAO_ATIVADA.includes(String(codigo ?? '')))
}
