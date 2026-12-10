// Gerentes (M-718): os centros da lista de tarefas e do Resumo fora da Vendas (a Vendas lê os dela
// em pages/pricing/[tab].vue). A conta é a de lib/gerentes.ts (centrosDasRaizes).
import { onMounted, ref } from 'vue'
import { CENTROS_RESERVA, centrosDasRaizes, type CentroDasTarefas, type SegmentoRaiz } from '~/lib/gerentes'

export function useCentrosDasTarefas() {
  const { api } = useApi()
  const centros = ref<CentroDasTarefas[]>(CENTROS_RESERVA.map((c) => ({ ...c })))
  onMounted(async () => {
    try {
      centros.value = centrosDasRaizes(await api<SegmentoRaiz[]>('/api/segments'))
    } catch {
      // Sem a leitura: fica a reserva (a lista lê pelo slug).
    }
  })
  return centros
}
