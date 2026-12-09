import { inject, onMounted, onScopeDispose, ref, watch, type InjectionKey } from 'vue'
import { mensagemDaSenhaExtra } from './useSenhaExtra'

const TOKEN = 'davinci.valuation.token'
const EXPIRA = 'davinci.valuation.token_exp'
const PESSOA = 'davinci.valuation.token_user'

export function limparSessaoValuation() {
  if (import.meta.server) return
  try {
    for (const chave of [TOKEN, EXPIRA, PESSOA]) sessionStorage.removeItem(chave)
  } catch { /* O desbloqueio também funciona em memória. */ }
}

/** O Valuation e as contas compartilham a mesma autorização do servidor nesta aba. */
export function useAcessoValuation() {
  const auth = useAuthStore()
  const { api: consultar } = useApi()
  const token = ref<string | null>(null)
  const senha = ref('')
  const erro = ref<string | null>(null)
  const desbloqueando = ref(false)
  let expiraEm = 0
  let relogio: ReturnType<typeof setTimeout> | undefined
  let ativo = true

  function trancar() {
    clearTimeout(relogio)
    limparSessaoValuation()
    token.value = null
    expiraEm = 0
    senha.value = ''
    erro.value = null
  }

  function liberar(chave: string, expira: number) {
    clearTimeout(relogio)
    expiraEm = expira
    relogio = setTimeout(trancar, Math.max(0, expira - Date.now()))
    token.value = chave
  }

  onMounted(() => {
    try {
      const chave = sessionStorage.getItem(TOKEN)
      const expira = Number(sessionStorage.getItem(EXPIRA)) * 1000
      if (chave && Number.isFinite(expira) && expira > Date.now() && auth.user?.id === sessionStorage.getItem(PESSOA)) {
        liberar(chave, expira)
      } else {
        trancar()
      }
    } catch { /* Sem sessionStorage, a tela inicia trancada. */ }
  })
  watch(() => auth.user?.id, trancar, { flush: 'sync' })
  onScopeDispose(() => {
    ativo = false
    clearTimeout(relogio)
  })

  async function desbloquear() {
    const pessoa = auth.user?.id
    if (!pessoa || !senha.value || desbloqueando.value) return false
    desbloqueando.value = true
    erro.value = null
    try {
      const r = await consultar<{ token: string; expires_in: number }>('/api/financeiro/valuation/unlock', {
        method: 'POST', body: { password: senha.value },
      })
      if (!ativo || auth.user?.id !== pessoa) return false
      const expira = Math.floor(Date.now() / 1000) + r.expires_in - 30
      liberar(r.token, expira * 1000)
      try {
        sessionStorage.setItem(PESSOA, pessoa)
        sessionStorage.setItem(EXPIRA, String(expira))
        sessionStorage.setItem(TOKEN, r.token)
      } catch { /* A chave em memória continua sujeita ao mesmo prazo. */ }
      return true
    } catch (e) {
      if (ativo && auth.user?.id === pessoa) erro.value = mensagemDaSenhaExtra(e)
      return false
    } finally {
      senha.value = ''
      desbloqueando.value = false
    }
  }

  async function api<T>(path: string, opts: Parameters<typeof consultar>[1] = {}): Promise<T> {
    const chave = token.value
    if (!ativo || !chave || Date.now() >= expiraEm) {
      if (ativo) trancar()
      throw new Error('Acesso financeiro bloqueado.')
    }
    const headers = new Headers(opts.headers)
    headers.set('X-Valuation-Token', chave)
    try {
      const resposta = await consultar<T>(path, { ...opts, headers })
      if (!ativo || chave !== token.value || Date.now() >= expiraEm) throw new Error('Acesso financeiro encerrado.')
      return resposta as T
    } catch (e: any) {
      if (ativo && chave === token.value && (e?.response?.status === 401 || e?.response?.status === 403 || e?.data?.detail?.code === 'valuation_locked')) trancar()
      throw e
    }
  }

  return { token, senha, erro, desbloqueando, desbloquear, trancar, api }
}

export const ACESSO_CONTAS: InjectionKey<ReturnType<typeof useAcessoValuation>> = Symbol('acesso-contas')

export function useFinanceiroContasApi() {
  const acesso = inject(ACESSO_CONTAS)
  if (!acesso) throw new Error('A tabela precisa estar dentro de FinanceiroContasAcesso.')
  return { api: acesso.api, bloquear: acesso.trancar }
}
