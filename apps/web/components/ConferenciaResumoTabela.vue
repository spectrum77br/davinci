<script setup lang="ts">
// Conferência › Resumo: a tabela (M-429). As métricas × os 4 últimos períodos do modo, cada um com
// os centros marcados (e o Geral, com 2 ou mais), e a Variação do último sobre o anterior. M-999: cada
// centro com 2 colunas, Afiliados | Ads, e 6 linhas (as 10 do servidor em pares; % e Vendas no período
// numa célula só). Os números vêm prontos do servidor; as linhas, os textos, as cores e as larguras,
// do lib/conferenciaResumo.ts.
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useResizeObserver } from '@vueuse/core'
import { AlertTriangle } from 'lucide-vue-next'
import { apiErrMsg } from '~/lib/apiError'
import {
  METADES, colunasDoResumo, consultaDoResumo, corVariacao, linhasDaTela, medidasDoResumo, textoValor, textoVariacao,
  type ModoResumo, type PlataformaResumo, type RespostaResumo,
} from '~/lib/conferenciaResumo'

const props = defineProps<{
  plataforma: PlataformaResumo
  modo: ModoResumo
  /** Os centros marcados (M-1001: o slug do departamento; o servidor também aceita o id da raiz);
   *  [] = nenhum; sem a prop = todos. */
  centros?: string[]
}>()
// O "Atualizado em …" da barra acima da tabela.
const emit = defineEmits<{ atualizado: [texto: string] }>()

const { api } = useApi()

const CORES = { verde: 'text-emerald-600', vermelho: 'text-red-600', nenhuma: '' }

const dados = ref<RespostaResumo | null>(null)
const lendo = ref(false)
const erro = ref<string | null>(null)

// Texto (e não a lista) para só ler de novo quando muda de verdade.
const consulta = computed(() => consultaDoResumo(props.plataforma, props.modo, props.centros))

// A consulta da tabela que está na tela.
const naTela = ref('')
function mostrar(r: RespostaResumo | null, q = '') {
  dados.value = r
  naTela.value = q
  emit('atualizado', r?.atualizado_texto ?? 'Atualizado em —')
}

// Só a última leitura pedida vale: resposta atrasada de outra aba ou modo não entra na tela.
let leitura = 0
async function ler() {
  const esta = ++leitura
  const q = consulta.value
  // De outra plataforma nada fica à vista; de outro modo ou centro, fica apagada até a nova chegar.
  if (dados.value?.plataforma !== props.plataforma) mostrar(null)
  erro.value = null
  lendo.value = true
  try {
    const r = await api<RespostaResumo>(`/api/marketing/conferencia-shopee/resumo?${q}`)
    if (esta === leitura) mostrar(r, q)
  } catch (e) {
    // Releitura que falhou: a tabela já lida continua valendo.
    if (esta !== leitura || naTela.value === q) return
    mostrar(null)
    erro.value = apiErrMsg(e, { forbidden: 'Sem permissão para ver o Marketing.' })
  } finally {
    if (esta === leitura) lendo.value = false
  }
}
onMounted(ler)
watch(consulta, ler)
onBeforeUnmount(() => { leitura++ })
// Quem monta relê quando uma atualização termina.
defineExpose({ ler })

const colunas = computed(() => colunasDoResumo(dados.value?.centros ?? []))
// M-999: 6 linhas com centro marcado; sem nenhum, as 10 de antes.
const linhas = computed(() => (dados.value ? linhasDaTela(dados.value) : []))

// M-915 (dono, 15/12/2026, opção A): os períodos alternam branco e cinza-claro para uma semana se separar da outra: o
// 1º fica como era, o 2º cinza, o 3º como era… A Variação conta como o próximo da sequência. Exceção aprovada à regra de
// não pintar célula; o cinza está no <style> (as classes bg-… deixariam a célula fora da linha com o mouse).
const faixa = (grupo: number) => grupo % 2 === 1

// ---------- larguras

const moldura = ref<HTMLElement | null>(null)
const disponivel = ref(0)
useResizeObserver(moldura, ([m]) => { disponivel.value = m.contentRect.width })

let pincel: CanvasRenderingContext2D | null = null
const medidas = computed(() => {
  if (!dados.value || !moldura.value || !disponivel.value) return null
  pincel ??= document.createElement('canvas').getContext('2d')!
  const { fontFamily } = getComputedStyle(moldura.value)
  return medidasDoResumo(dados.value, disponivel.value, (texto, letra, negrito) => {
    pincel!.font = `${negrito ? 700 : 400} ${letra}px ${fontFamily}`
    return pincel!.measureText(texto).width
  })
})

// Rolando de lado, abre no fim (o período mais novo e a Variação); redimensionar não mexe.
// O nextTick espera as larguras irem para a tela: antes delas não há o que rolar.
watch(() => !!medidas.value && naTela.value, async (aberta) => {
  await nextTick()
  if (aberta && moldura.value) moldura.value.scrollLeft = moldura.value.scrollWidth
})
</script>

<template>
  <div
    v-if="erro"
    class="space-y-2 rounded-md border border-amber-500/30 bg-amber-500/10 p-4 text-sm text-amber-700"
  >
    <p class="flex items-center gap-1.5">
      <AlertTriangle class="size-4 shrink-0" /> Não consegui carregar o Resumo agora.
    </p>
    <div class="flex flex-wrap items-center gap-3">
      <button class="btn btn-sm" @click="ler()">Tentar de novo</button>
      <span class="break-all text-[11px] opacity-80">{{ erro }}</span>
    </div>
  </div>

  <div v-else-if="!dados" class="space-y-2" aria-busy="true">
    <div v-for="i in 9" :key="i" class="h-[34px] animate-pulse rounded-md bg-muted/40" />
  </div>

  <div
    v-else ref="moldura"
    class="max-h-[70vh] overflow-auto rounded border transition-opacity"
    :class="lendo && 'pointer-events-none opacity-60'" :aria-busy="lendo"
  >
    <table
      class="tabela-padrao resumo" :class="medidas?.letra === 11 && 'letra-menor'" aria-label="Resumo da conferência"
      :style="{ width: medidas?.largura ? `${medidas.largura}px` : '100%', '--grupo': `${medidas?.grupo}px`, '--metrica': `${medidas?.metrica}px` }"
    >
      <colgroup v-if="medidas">
        <col :style="medidas.largura ? { width: `${medidas.metrica}px` } : undefined">
        <template v-for="p in dados.periodos.length" :key="p">
          <col v-for="(w, i) in medidas.periodo" :key="i" :style="{ width: `${w}px` }">
        </template>
        <col v-for="(w, i) in medidas.variacao" :key="i" :style="{ width: `${w}px` }">
      </colgroup>
      <thead class="sticky top-0 z-20">
        <tr class="h-6">
          <!-- 1 centro: o nome dele embaixo, na 2ª linha; 2 ou mais: centro e Afiliados | Ads em 2 linhas -->
          <th class="metrica" :rowspan="colunas.length > 1 ? 3 : undefined" scope="col">Métrica</th>
          <template v-if="colunas.length">
            <th
              v-for="(rotulo, g) in [...dados.periodos.map((p) => p.rotulo), dados.variacao_rotulo]" :key="rotulo"
              :colspan="2 * colunas.length" class="inicio" :class="{ faixa: faixa(g) }" scope="colgroup"
            >
              <span class="periodo">{{ rotulo }}</span>
            </th>
          </template>
          <!-- nenhum centro marcado: só a Métrica -->
          <th v-else />
        </tr>
        <tr v-if="colunas.length > 1" class="h-6">
          <template v-for="g in dados.periodos.length + 1" :key="g">
            <th
              v-for="(c, i) in colunas" :key="c.id"
              colspan="2" :class="{ inicio: !i, faixa: faixa(g - 1) }" scope="colgroup"
            >
              {{ c.nome }}
            </th>
          </template>
        </tr>
        <tr v-if="colunas.length" class="h-6">
          <th v-if="colunas.length === 1" class="metrica" scope="col">{{ colunas[0].nome }}</th>
          <template v-for="g in dados.periodos.length + 1" :key="g">
            <template v-for="(c, i) in colunas" :key="c.id">
              <th v-for="(m, k) in METADES" :key="m" :class="{ inicio: !i && !k, faixa: faixa(g - 1) }" scope="col">{{ m }}</th>
            </template>
          </template>
        </tr>
      </thead>
      <tbody>
        <tr v-for="l in linhas" :key="l.chave" class="h-[34px]">
          <th class="metrica bg-white" scope="row">{{ l.rotulo }}</th>
          <template v-for="(_, p) in dados.periodos" :key="p">
            <template v-for="(c, i) in colunas" :key="c.id">
              <td
                v-for="(m, k) in l.metades" :key="m.chave" :colspan="l.metades.length === 1 ? 2 : undefined"
                :class="{ inicio: !i && !k, faixa: faixa(p), 'font-bold': c.id === 'geral' }"
              >
                {{ textoValor(m.valores[p]?.[c.id], m.tipo) }}
              </td>
            </template>
          </template>
          <template v-for="(c, i) in colunas" :key="c.id">
            <td
              v-for="(m, k) in l.metades" :key="m.chave" :colspan="l.metades.length === 1 ? 2 : undefined"
              :class="[
                { inicio: !i && !k, faixa: faixa(dados.periodos.length), 'font-bold': c.id === 'geral' },
                CORES[corVariacao(m.variacao.valores[c.id], m.variacao.unidade, m.bom)],
              ]"
            >
              {{ textoVariacao(m.variacao.valores[c.id], m.variacao.unidade) }}
            </td>
          </template>
          <td v-if="!colunas.length" />
        </tr>
      </tbody>
    </table>
  </div>
</template>

<style scoped>
/* O que a .tabela-padrao não faz: as colunas com a largura do lib/conferenciaResumo.ts (o recuo do
   texto já está nela) e a Métrica parada. "separate" para o traço da coluna parada ir junto. */
.resumo {
  table-layout: fixed;
  border-collapse: separate;
  border-spacing: 0;
}
.resumo th,
.resumo td { padding: 0; white-space: nowrap; }
.resumo .inicio { padding-left: var(--grupo); }
/* M-915: o período cinza, no cabeçalho (no lugar da cor do tema) e no corpo. O mouse pinta por cima. */
.resumo .faixa { background-color: rgb(247, 248, 250); }
/* E o traço entre as linhas do cabeçalho dele (2 ou 3, M-999), que é da cor do cabeçalho (globals.css). */
.resumo > thead > tr:not(:last-child) > .faixa { border-bottom-color: rgb(247, 248, 250); }
.resumo .metrica {
  position: sticky;
  left: 0;
  z-index: 10;
  padding-left: 8px;
  text-align: left;
  white-space: normal;
  line-height: 14px;
}
/* O nome do período não some ao rolar de lado enquanto houver coluna dele à vista. */
.resumo .periodo {
  display: inline-block;
  position: sticky;
  left: calc(var(--metrica) + 8px);
  right: 8px;
}
.resumo.letra-menor > tbody > tr > :is(th, td) { font-size: 11px; }
</style>
