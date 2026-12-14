// O LAYOUT da Caixa por origem (M-860, Harry 13/12/2026): o de CADA PESSOA, como o da Vendas — no
// navegador, com o id da pessoa na chave ("Cada usuario tem o seu próprio layout"). Guarda a ordem
// dos blocos (useOrdemColunas: arrastar pela alça, "Ordem original"), os blocos escondidos, os
// filtros (Plataforma = o Filtrar do bloco Contas, Conta, Equipe, e o Filtrar de Redes, Sites e
// WhatsApp) e o botão Arquivadas. Lido só no cliente, sempre com try; ler nunca grava.
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { BLOCOS_DA_CAIXA, blocosVisiveis, chaveDaOrdem, chaveDoLayout, lerLayout, layoutPadrao, type LayoutCaixa } from '~/components/AtendimentoCaixaOrigens.vue'
import { useOrdemColunas } from '~/composables/useOrdemColunas'

export function useCaixaOrigens(usuario: string | null | undefined) {
  const chave = chaveDoLayout(usuario)
  const layout = ref<LayoutCaixa>(layoutPadrao())
  let lido = false
  onMounted(() => {
    try {
      layout.value = lerLayout(localStorage.getItem(chave))
    } catch {
      // sem localStorage: vale só nesta visita
    }
    void nextTick(() => { lido = true })
  })
  watch(layout, (v) => {
    if (!lido) return
    try {
      localStorage.setItem(chave, JSON.stringify(v))
    } catch {
      // sem localStorage: vale só nesta visita
    }
  }, { deep: true })
  const ordem = useOrdemColunas(BLOCOS_DA_CAIXA, { chave: chaveDaOrdem(usuario) })
  const blocos = computed(() => blocosVisiveis(ordem.lista.value.map((b) => b.chave), layout.value))
  return { layout, ordem, blocos }
}
