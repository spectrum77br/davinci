// Tema de cada usuário (M-235/M-236, pedido do dono de 02/12/2026: "deixe as sugestoes como
// escolha"). A cor (6) e o tema do menu (Dia/Noite) ficam gravados na conta da pessoa
// (/api/settings: tema_cor, tema_menu); todos começam em Azul e Dia.
//
// - A cor vai no <html data-tema="id"> (plugins/tema.ts) e o Noite põe `dark` só na raiz do
//   menu lateral e da barra de cima (layouts/default.vue). As cores estão no globals.css.
// - Sem piscar: o cookie davinci_tema ("<usuário>:<cor>:<menu>", 1 ano) leva a escolha ao
//   servidor, que já desenha a página com ela. No navegador, depois de hidratar e ao entrar, o
//   GET /api/settings confirma e corrige (falhou: fica o cookie, sem erro na tela).
// - Login, tela pública, cookie inválido ou de outro usuário: Azul e Dia.
// - `trocar` (a engrenagem, AppTemaEngrenagem): muda na hora, grava o cookie e manda o PATCH
//   só do campo; se falhar, avisa e a marcação volta. Vale o último clique: um PATCH por vez
//   por campo, e o que foi clicado enquanto um ia junto sai logo depois dele.
import { computed } from 'vue'

export type TemaCor = 'amarelo' | 'azul' | 'azul-marinho' | 'rosa' | 'roxo' | 'verde'
export type TemaMenu = 'dia' | 'noite'
export type TemaCampo = 'cor' | 'menu'
export type TemaEscolha = { u: string; cor: TemaCor; menu: TemaMenu }

// A–Z, como no menu da engrenagem. Os ids são os de `[data-tema="id"]` no globals.css e os
// aceitos pela API (CHECK da user_settings).
export const TEMA_CORES: ReadonlyArray<{ id: TemaCor; nome: string }> = [
  { id: 'amarelo', nome: 'Amarelo' },
  { id: 'azul', nome: 'Azul' },
  { id: 'azul-marinho', nome: 'Azul-marinho' },
  { id: 'rosa', nome: 'Rosa' },
  { id: 'roxo', nome: 'Roxo' },
  { id: 'verde', nome: 'Verde' },
]
export const TEMA_MENUS: ReadonlyArray<{ id: TemaMenu; nome: string }> = [
  { id: 'dia', nome: 'Dia' },
  { id: 'noite', nome: 'Noite' },
]
export const TEMA_COR_PADRAO: TemaCor = 'azul'
export const TEMA_MENU_PADRAO: TemaMenu = 'dia'
export const TEMA_COOKIE = 'davinci_tema'
const UM_ANO = 365 * 24 * 60 * 60
// As mesmas de middleware/auth.global.ts: nelas o tema não vale (Azul e Dia).
const ROTAS_PUBLICAS = ['/login', '/pending-approval', '/privacidade', '/exclusao-de-dados']
const CAMPO_DA_API: Record<TemaCampo, 'tema_cor' | 'tema_menu'> = { cor: 'tema_cor', menu: 'tema_menu' }

export function ehTemaCor(v: unknown): v is TemaCor {
  return TEMA_CORES.some((c) => c.id === v)
}
export function ehTemaMenu(v: unknown): v is TemaMenu {
  return TEMA_MENUS.some((m) => m.id === v)
}

// "<usuário>:<cor>:<menu>"; qualquer outra coisa é cookie inválido (null).
export function lerCookieTema(valor: unknown): TemaEscolha | null {
  if (typeof valor !== 'string') return null
  const partes = /^([\w-]{1,64}):([a-z-]{1,20}):([a-z]{1,10})$/.exec(valor)
  if (!partes) return null
  const [, u, cor, menu] = partes
  return ehTemaCor(cor) && ehTemaMenu(menu) ? { u, cor, menu } : null
}
export function valorCookieTema(e: TemaEscolha): string {
  return `${e.u}:${e.cor}:${e.menu}`
}

// Um PATCH por vez por campo (só no navegador; o servidor nunca troca o tema).
type Fila = { enviando: boolean; pendente: boolean; versao: number }
const filas: Record<TemaCampo, Fila> = {
  cor: { enviando: false, pendente: false, versao: 0 },
  menu: { enviando: false, pendente: false, versao: 0 },
}

export function useTema() {
  const auth = useAuthStore()
  const router = useRouter()
  const { api } = useApi()
  const toast = useToasts()
  // A escolha como está no cookie / na tela, e a última que a conta confirmou (GET ou PATCH ok).
  const escolha = useState<TemaEscolha | null>('tema:escolha', () => null)
  const confirmado = useState<TemaEscolha | null>('tema:confirmado', () => null)

  const usuario = computed(() => {
    const u = auth.user
    return u && u.status === 'active' ? u.id : null
  })
  const valida = computed<TemaEscolha | null>(() => {
    const uid = usuario.value
    if (!uid || ROTAS_PUBLICAS.includes(router.currentRoute.value.path)) return null
    const e = escolha.value
    return e && e.u === uid ? e : null
  })
  const cor = computed<TemaCor>(() => valida.value?.cor ?? TEMA_COR_PADRAO)
  const menu = computed<TemaMenu>(() => valida.value?.menu ?? TEMA_MENU_PADRAO)
  const noite = computed(() => menu.value === 'noite')

  // O plugin chama no servidor com o cookie do pedido (o navegador recebe pelo payload).
  function iniciar(valorDoCookie: unknown) {
    if (escolha.value !== null) return
    const e = lerCookieTema(valorDoCookie)
    escolha.value = e
    confirmado.value = e
  }

  function gravarCookie(e: TemaEscolha) {
    if (!import.meta.client) return
    try {
      const seguro = window.location.protocol === 'https:' ? '; Secure' : ''
      document.cookie = `${TEMA_COOKIE}=${valorCookieTema(e)}; Path=/; Max-Age=${UM_ANO}; SameSite=Lax${seguro}`
    } catch {
      // Navegador sem cookie: o tema vale nesta visita e o GET acerta na próxima.
    }
  }

  function aplicar(e: TemaEscolha) {
    escolha.value = e
    gravarCookie(e)
  }

  // GET /api/settings: confirma e corrige o cookie. Falhou: fica o cookie, sem erro na tela.
  // O campo trocado na engrenagem enquanto o GET ia não volta para o valor velho.
  async function confirmar() {
    const uid = usuario.value
    if (!import.meta.client || !uid) return
    const versoes = { cor: filas.cor.versao, menu: filas.menu.versao }
    let s: { tema_cor?: unknown; tema_menu?: unknown } | null
    try {
      s = await api<{ tema_cor?: unknown; tema_menu?: unknown }>('/api/settings')
    } catch {
      return
    }
    if (usuario.value !== uid || !s || !ehTemaCor(s.tema_cor) || !ehTemaMenu(s.tema_menu)) return
    const daConta: TemaEscolha = { u: uid, cor: s.tema_cor, menu: s.tema_menu }
    const atual = escolha.value?.u === uid ? escolha.value : null
    const mexeu = (campo: TemaCampo) => filas[campo].versao !== versoes[campo] || filas[campo].enviando
    const nova: TemaEscolha = {
      u: uid,
      cor: atual && mexeu('cor') ? atual.cor : daConta.cor,
      menu: atual && mexeu('menu') ? atual.menu : daConta.menu,
    }
    const antes = confirmado.value?.u === uid ? confirmado.value : daConta
    confirmado.value = {
      u: uid,
      cor: mexeu('cor') ? antes.cor : daConta.cor,
      menu: mexeu('menu') ? antes.menu : daConta.menu,
    }
    aplicar(nova)
  }

  function nomeDe(campo: TemaCampo, id: string) {
    const lista: ReadonlyArray<{ id: string; nome: string }> = campo === 'cor' ? TEMA_CORES : TEMA_MENUS
    return lista.find((x) => x.id === id)?.nome ?? id
  }

  // O PATCH falhou e ninguém clicou de novo: volta para o que a conta tem e avisa.
  function desfazer(campo: TemaCampo, uid: string, valor: string) {
    if (usuario.value !== uid) return
    const padrao = campo === 'cor' ? TEMA_COR_PADRAO : TEMA_MENU_PADRAO
    const volta = confirmado.value?.u === uid ? confirmado.value[campo] : padrao
    const e = escolha.value
    if (e && e.u === uid && e[campo] === valor) aplicar({ ...e, [campo]: volta } as TemaEscolha)
    toast.error('Tema não gravado', [
      `Não foi possível gravar ${campo === 'cor' ? 'a cor' : 'o tema do menu'} na sua conta; voltou para ${nomeDe(campo, volta)}. Tente de novo.`,
    ])
  }

  async function enviar(campo: TemaCampo, uid: string) {
    const fila = filas[campo]
    if (fila.enviando) {
      fila.pendente = true
      return
    }
    fila.enviando = true
    try {
      for (;;) {
        fila.pendente = false
        const e = escolha.value
        if (!e || e.u !== uid || usuario.value !== uid) return
        const valor = e[campo]
        try {
          await api('/api/settings', { method: 'PATCH', body: { [CAMPO_DA_API[campo]]: valor } })
          const c = confirmado.value
          if (c?.u === uid) confirmado.value = { ...c, [campo]: valor } as TemaEscolha
        } catch {
          // Clicou de novo enquanto este ia: vale o último clique, que sai agora.
          if (!fila.pendente) {
            desfazer(campo, uid, valor)
            return
          }
        }
        if (!fila.pendente) return
      }
    } finally {
      fila.enviando = false
    }
  }

  function trocar(campo: TemaCampo, valor: string) {
    const uid = usuario.value
    if (!import.meta.client || !uid) return
    if (campo === 'cor' ? !ehTemaCor(valor) : !ehTemaMenu(valor)) return
    const atual: TemaEscolha = valida.value ?? { u: uid, cor: cor.value, menu: menu.value }
    // Sempre uma marcada: clicar na marcada não muda nem grava.
    if (atual[campo] === valor) return
    if (confirmado.value?.u !== uid) confirmado.value = { ...atual }
    aplicar({ ...atual, [campo]: valor } as TemaEscolha)
    filas[campo].versao++
    void enviar(campo, uid)
  }

  return { cor, menu, noite, iniciar, confirmar, trocar }
}
