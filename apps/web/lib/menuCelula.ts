// O menu que abre na célula de uma tabela que rola por dentro (v-menu-celula). Fica preso à janela
// (`fixed`), embaixo da célula ou em cima, para a rolagem não o cortar na última linha nem na última
// coluna. Acompanha a célula e some enquanto ela está fora da moldura (a div role="region" em volta da
// tabela), atrás do cabeçalho ou atrás da coluna parada. Um aberto por vez.
// M-415 (Contas: Faturador, Impressão e Tipo) e M-417 (Empresas: o balão da loja), 03/12/2026.
let seguirCelula = () => {}
export const vMenuCelula = {
  mounted(el: HTMLElement) {
    seguirCelula = () => {
      const c = el.parentElement!.getBoundingClientRect()
      const m = el.closest('[role="region"]')!.getBoundingClientRect()
      const cima = el.closest('table')?.tHead?.getBoundingClientRect().bottom ?? m.top
      const lado = el.closest('tr')?.querySelector('.sticky')?.getBoundingClientRect().right ?? m.left
      const [larg, alt] = [el.offsetWidth, el.offsetHeight]
      const top = c.bottom + alt + 8 <= window.innerHeight ? c.bottom : c.top - alt
      el.style.top = `${Math.max(8, top)}px`
      el.style.left = `${Math.max(8, Math.min((c.left + c.right - larg) / 2, window.innerWidth - larg - 8))}px`
      el.style.visibility = c.bottom > cima && c.top < m.bottom && c.right > lado && c.left < m.right ? '' : 'hidden'
    }
    seguirCelula()
    window.addEventListener('scroll', seguirCelula, true)
    window.addEventListener('resize', seguirCelula)
  },
  updated: () => seguirCelula(),
  beforeUnmount() {
    window.removeEventListener('scroll', seguirCelula, true)
    window.removeEventListener('resize', seguirCelula)
  },
}
