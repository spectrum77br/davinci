// Ordem das colunas pelo menu Layout ▾ (M-470, 04/12/2026): a peça comum das tabelas.
// Arrastando a linha da coluna no menu, ela vai para outro lugar; a tabela segue a ordem na hora
// (sem reler o servidor) e ela fica guardada neste navegador. As regras estão no
// lib/ordemColunas.ts e o desenho (alça, linha levantada, traço) no assets/css/ordemColunas.css.
//
// Uso (a 1ª foi o Financeiro › Consórcio):
//   const { lista, original, pegar, classe, estilo, dica } = useOrdemColunas(COLUNAS, { chave: 'tela.colunasOrdem' })
//   - `lista`: as colunas na ordem (o menu mostra todas; cabeçalho e células, as marcadas dela);
//   - `original()`: o botão "Ordem original" (volta a de fábrica e apaga a chave);
//   - no menu, cada coluna num bloco `<div :data-ordem-item="c.chave" :class="classe(c.chave)"
//     :style="estilo(c.chave)">` (a linha e a caixa aberta do Filtrar dela, que andam juntas),
//     filhos diretos de um mesmo elemento; a linha com `class="ordem-linha"` e
//     `@pointerdown="pegar(c.chave, $event)"`, e dentro dela, fora do label,
//     `<span class="ordem-alca" :title="dica" aria-hidden="true"></span>`.
//   Linha do menu que não é coluna fica depois dos blocos, sem data-ordem-item (sem alça nem arrasto).
// `chave` null = a ordem fica só na memória. Coluna fora do menu (só ADM, de outro departamento)
// continua na lista, no lugar dela.
import { computed, onBeforeUnmount, onMounted, reactive, ref, toValue, type MaybeRefOrGetter } from 'vue'
import { alvoDoTraco, lerOrdem, mesmaOrdem, moverColuna, ordemGuardada } from '~/lib/ordemColunas'
import '~/assets/css/ordemColunas.css'

export const DICA_DA_ALCA = 'Arraste para mudar a ordem'
const PASSO_DO_NOME = 4 // px que o ponteiro anda até o arrasto pelo nome começar
const BORDA = 24 // px perto da borda de cima ou de baixo em que o menu rola sozinho
const ROLAGEM = 8 // px por quadro

type Opcoes<T> = {
  chave: string | null // no localStorage; null = só na memória
  chaveDe?: (coluna: T) => string // a chave de cada coluna (padrão: `coluna.chave`)
}

type Arrasto = {
  chave: string
  item: HTMLElement // o bloco da coluna (linha e caixa do Filtrar)
  lista: HTMLElement // o pai dos blocos
  rolagem: HTMLElement | null // o que rola (o menu)
  ponteiro: number
  x0: number
  y0: number
  y: number
  rolagem0: number
  fim: number // até onde o menu rola (medido antes: a linha levantada o estica)
  comecou: boolean
  cancelado: boolean // Esc: só espera soltar, para o clique não marcar a caixinha
  quadro: number
}

function armazem(): Storage | null {
  try {
    return typeof localStorage === 'undefined' ? null : localStorage
  } catch {
    return null // navegador que barra o armazenamento
  }
}

function rolagemDe(el: HTMLElement | null): HTMLElement | null {
  for (let e = el; e; e = e.parentElement) {
    if (/(auto|scroll)/.test(getComputedStyle(e).overflowY)) return e
  }
  return null
}

function blocosDe(lista: HTMLElement): HTMLElement[] {
  return [...lista.children].filter((el): el is HTMLElement => (el as HTMLElement).dataset?.ordemItem != null)
}

export function useOrdemColunas<T>(colunas: MaybeRefOrGetter<readonly T[]>, opcoes: Opcoes<T>) {
  const chaveDe = opcoes.chaveDe ?? ((c: T) => (c as { chave: string }).chave)
  const fabrica = computed(() => toValue(colunas).map(chaveDe))
  const guardada = ref<string[] | null>(null) // null = a de fábrica

  // Lida só depois de montar (no servidor não há localStorage). Ler nunca grava.
  onMounted(() => {
    guardada.value = ordemGuardada(opcoes.chave, fabrica.value, armazem())
  })

  // A ordem de todas as colunas, sempre inteira (coluna nova ou que saiu também aqui).
  const ordem = computed(() => (guardada.value ? lerOrdem(JSON.stringify(guardada.value), fabrica.value) : [...fabrica.value]))
  const lista = computed(() => {
    const porChave = new Map(toValue(colunas).map((c) => [chaveDe(c), c]))
    return ordem.value.map((c) => porChave.get(c)!)
  })

  function gravar(nova: string[]) {
    guardada.value = nova
    if (!opcoes.chave) return
    try {
      armazem()?.setItem(opcoes.chave, JSON.stringify(nova))
    } catch { /* vale só nesta visita */ }
  }

  /** Leva a coluna para antes de `antesDe` (null = no fim do menu). Na mesma ordem, nada grava. */
  function mover(chave: string, antesDe: string | null, noMenu?: readonly string[]) {
    const nova = moverColuna(ordem.value, chave, antesDe, noMenu)
    if (!mesmaOrdem(nova, ordem.value)) gravar(nova)
  }

  /** "Ordem original": a de fábrica, sem a chave guardada. Caixinhas e filtros ficam. */
  function original() {
    encerrar()
    guardada.value = null
    if (!opcoes.chave) return
    try {
      armazem()?.removeItem(opcoes.chave)
    } catch { /* nada guardado */ }
  }

  // ── O arrasto (ponteiro: mouse e toque) ──
  // Pela alça começa na hora; pelo nome, depois de 4px (o clique simples marca a caixinha).
  // A lista só muda ao soltar; até lá a linha levantada segue o ponteiro e o traço mostra onde entra.
  let arrasto: Arrasto | null = null
  const visual = reactive({
    chave: null as string | null,
    dy: 0,
    alvo: undefined as string | null | undefined, // antes desta; null = no fim; undefined = sem traço
    ultima: null as string | null, // a última linha do menu (fora a levantada): o traço do fim
  })

  function pegar(chave: string, e: PointerEvent) {
    if (arrasto || e.button !== 0 || !e.isPrimary) return
    const tocado = e.target as Element | null
    const pelaAlca = Boolean(tocado?.closest?.('.ordem-alca'))
    // Caixinha, Filtrar e o que mais for de clicar não arrastam.
    if (!pelaAlca && tocado?.closest?.('input, button, select, textarea, a')) return
    const item = (e.currentTarget as HTMLElement | null)?.closest<HTMLElement>('[data-ordem-item]')
    const lista = item?.parentElement
    if (!item || !lista) return
    if (pelaAlca) e.preventDefault() // nem seleciona texto nem tira o foco
    arrasto = {
      chave, item, lista, rolagem: rolagemDe(lista), ponteiro: e.pointerId,
      x0: e.clientX, y0: e.clientY, y: e.clientY, rolagem0: 0, fim: 0, comecou: false, cancelado: false, quadro: 0,
    }
    window.addEventListener('pointermove', aoMover, true)
    window.addEventListener('pointerup', aoSoltar, true)
    window.addEventListener('pointercancel', encerrar, true)
    window.addEventListener('keydown', aoTecla, true)
    if (pelaAlca) comecar()
  }

  function comecar() {
    const a = arrasto!
    a.comecou = true
    a.rolagem0 = a.rolagem?.scrollTop ?? 0
    a.fim = a.rolagem ? a.rolagem.scrollHeight - a.rolagem.clientHeight : 0
    visual.chave = a.chave
    atualizar()
    a.quadro = requestAnimationFrame(rolarNaBorda)
  }

  function aoMover(e: PointerEvent) {
    const a = arrasto
    if (!a || e.pointerId !== a.ponteiro || a.cancelado) return
    a.y = e.clientY
    if (!a.comecou) {
      if (Math.hypot(e.clientX - a.x0, e.clientY - a.y0) < PASSO_DO_NOME) return
      comecar()
      return
    }
    e.preventDefault()
    atualizar()
  }

  // A linha segue o ponteiro (e a rolagem do menu); o traço vai antes da linha embaixo dele.
  function atualizar() {
    const a = arrasto
    if (!a || !a.comecou || a.cancelado) return
    if (!a.lista.isConnected || !a.item.isConnected) return encerrar() // menu fechado ou redesenhado
    visual.dy = a.y - a.y0 + (a.rolagem?.scrollTop ?? 0) - a.rolagem0
    const outras = blocosDe(a.lista).filter((el) => el !== a.item)
    visual.ultima = outras.at(-1)?.dataset.ordemItem ?? null
    visual.alvo = alvoDoTraco(outras.map((el) => {
      const r = el.getBoundingClientRect()
      return { chave: el.dataset.ordemItem!, meio: r.top + r.height / 2 }
    }), a.y)
  }

  // Com o ponteiro na borda de cima ou de baixo, o menu rola sozinho e o traço é recalculado.
  function rolarNaBorda() {
    const a = arrasto
    if (!a || !a.comecou || a.cancelado) return
    if (!a.lista.isConnected || !a.item.isConnected) return encerrar()
    const r = a.rolagem
    if (r) {
      const caixa = r.getBoundingClientRect()
      const passo = a.y < caixa.top + BORDA ? -ROLAGEM : a.y > caixa.bottom - BORDA ? ROLAGEM : 0
      const antes = r.scrollTop
      if (passo) r.scrollTop = Math.min(antes + passo, a.fim)
      if (r.scrollTop !== antes) atualizar()
    }
    if (arrasto === a) a.quadro = requestAnimationFrame(rolarNaBorda)
  }

  function aoSoltar(e: PointerEvent) {
    const a = arrasto
    if (!a || e.pointerId !== a.ponteiro) return
    if (!a.comecou) return encerrar() // clique simples: marca como sempre
    engolirClique()
    if (a.cancelado) return encerrar()
    atualizar()
    const alvo = visual.alvo
    const valido = arrasto === a && a.lista.isConnected && a.item.isConnected
    const noMenu = valido ? blocosDe(a.lista).map((el) => el.dataset.ordemItem!) : []
    encerrar()
    if (!valido || alvo === undefined || !noMenu.includes(a.chave) || (alvo !== null && !noMenu.includes(alvo))) return
    mover(a.chave, alvo, noMenu)
  }

  // Esc no arrasto só cancela: o menu não fecha (vem antes do Esc do menu).
  function aoTecla(e: KeyboardEvent) {
    const a = arrasto
    if (e.key !== 'Escape' || !a?.comecou || a.cancelado) return
    e.preventDefault()
    e.stopImmediatePropagation()
    a.cancelado = true
    cancelAnimationFrame(a.quadro)
    limparVisual()
  }

  // O clique que vem com o soltar não marca a caixinha.
  function engolirClique() {
    const engolir = (ev: Event) => {
      ev.preventDefault()
      ev.stopPropagation()
    }
    window.addEventListener('click', engolir, { capture: true, once: true })
    setTimeout(() => window.removeEventListener('click', engolir, true), 0)
  }

  function limparVisual() {
    visual.chave = null
    visual.dy = 0
    visual.alvo = undefined
    visual.ultima = null
  }

  function encerrar() {
    const a = arrasto
    if (!a) return
    arrasto = null
    cancelAnimationFrame(a.quadro)
    window.removeEventListener('pointermove', aoMover, true)
    window.removeEventListener('pointerup', aoSoltar, true)
    window.removeEventListener('pointercancel', encerrar, true)
    window.removeEventListener('keydown', aoTecla, true)
    limparVisual()
  }
  onBeforeUnmount(encerrar)

  /** As classes do bloco da coluna no menu: levantada e o traço. */
  function classe(chave: string): Record<string, boolean> {
    const arrastando = visual.chave != null
    return {
      'ordem-item': true,
      'ordem-levantada': visual.chave === chave,
      'ordem-traco-antes': arrastando && visual.alvo === chave,
      'ordem-traco-depois': arrastando && visual.alvo === null && visual.ultima === chave,
    }
  }
  /** A linha levantada segue o ponteiro na vertical, 6px à direita. */
  function estilo(chave: string): Record<string, string> | undefined {
    return visual.chave === chave ? { transform: `translate(6px, ${visual.dy}px)` } : undefined
  }

  return { ordem, lista, original, mover, pegar, classe, estilo, dica: DICA_DA_ALCA }
}
