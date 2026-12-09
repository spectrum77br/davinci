import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useOrdemColunas } from '~/composables/useOrdemColunas'

type ColunaContas = { chave: string; rotulo: string }

export function useLayoutContas<T extends ColunaContas>(colunas: T[], prefixo: string) {
  const ordem = useOrdemColunas(colunas, { chave: `${prefixo}.colunasOrdem` })
  const chaveOcultas = `${prefixo}.colunasOcultas`
  const ocultas = ref<string[]>([])
  onMounted(() => {
    try {
      const salvas = (localStorage.getItem(chaveOcultas) ?? '').split(',')
      ocultas.value = colunas.filter(c => salvas.includes(c.chave)).map(c => c.chave)
    } catch { /* sem armazenamento, usa o layout desta visita */ }
    watch(ocultas, valor => {
      try { localStorage.setItem(chaveOcultas, valor.join(',')) } catch { /* só nesta visita */ }
    })
  })
  function mostrar(chave: string, visivel: boolean) {
    ocultas.value = visivel ? ocultas.value.filter(c => c !== chave) : [...ocultas.value, chave]
  }
  function marcarTodas(visivel: boolean) {
    ocultas.value = visivel ? [] : colunas.map(c => c.chave)
  }
  const visiveis = computed(() => ordem.lista.value.filter(c => !ocultas.value.includes(c.chave)))
  return reactive({ ...ordem, ocultas, visiveis, mostrar, marcarTodas })
}
