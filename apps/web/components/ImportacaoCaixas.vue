<script setup lang="ts">
// Caixas de marcar de um filtro da Importação — M-281 (02/12/2026): o Estoque ▾ da barra e, no
// Layout ▾, o "Filtrar" do Produto modelo, do Produto modelo fabricante, da Cor, do Estoque, da
// Reposição (sem nenhuma caixa, o texto `vazio`, M-410; M-668, 08/12/2026: o filtro Lote, que o usava, passou
// para o menu Lotes ▾ da página). No visual do Layout do Estoque › Produtos: "Marcar todas · Limpar" no alto e as caixas
// (12px, linhas de 24px, caixinha de 16px na cor do tema), com rolagem depois de 168px.
// Guarda as DESMARCADAS (v-model:desmarcadas): tudo marcado = []; nome novo entra marcado.
// Com mais de 8 nomes (sem contar o "(em branco)") e `placeholderBusca`, a busca no alto ("Buscar
// modelo…" ou "Buscar cor…") só esconde nomes: as marcas e o "Marcar todas · Limpar" valem para
// todos. A busca é desta caixa (fechou, zerou), como o filtro, que não fica guardado.
import { computed, ref } from 'vue'
import { Search } from 'lucide-vue-next'
import { EM_BRANCO, NOMES_SEM_BUSCA, nomeEscondido, type OpcaoFiltro } from '~/lib/importacaoFiltros'

const props = defineProps<{
  chave: string
  opcoes: ReadonlyArray<OpcaoFiltro>
  desmarcadas: ReadonlyArray<string>
  placeholderBusca?: string
  vazio?: string
}>()
const emit = defineEmits<{ 'update:desmarcadas': [valor: string[]] }>()

const busca = ref('')
const comBusca = computed(() =>
  !!props.placeholderBusca && props.opcoes.filter((o) => o.valor !== EM_BRANCO).length > NOMES_SEM_BUSCA)
const escondido = (o: OpcaoFiltro) => comBusca.value && nomeEscondido(o, busca.value)
const marcada = (valor: string) => !props.desmarcadas.includes(valor)

function marcar(valor: string, sim: boolean) {
  const resto = props.desmarcadas.filter((v) => v !== valor)
  emit('update:desmarcadas', sim ? resto : [...resto, valor])
}
// "Marcar todas" esvazia as desmarcadas; "Limpar" desmarca todas as que existem.
function marcarTodas(sim: boolean) {
  emit('update:desmarcadas', sim ? [] : props.opcoes.map((o) => o.valor))
}
</script>

<template>
  <div :data-caixas="chave">
    <div v-if="comBusca" class="relative mb-1.5">
      <Search class="absolute left-2 top-1/2 size-3 -translate-y-1/2 text-muted-foreground" />
      <input
        v-model="busca"
        type="search"
        autocomplete="off"
        class="h-7 w-full rounded border bg-background pl-7 pr-2 text-xs"
        :placeholder="placeholderBusca"
        :aria-label="placeholderBusca"
        :data-busca-filtro="chave"
      />
    </div>
    <div class="flex h-6 items-center gap-2 px-1 text-xs">
      <button type="button" class="text-primary hover:underline" :data-acao="`${chave}-marcar-todas`" @click="marcarTodas(true)">Marcar todas</button>
      <span class="text-muted-foreground">·</span>
      <button type="button" class="text-primary hover:underline" :data-acao="`${chave}-limpar`" @click="marcarTodas(false)">Limpar</button>
    </div>
    <div class="max-h-[168px] overflow-y-auto border-t pt-0.5">
      <label
        v-for="o in opcoes"
        v-show="!escondido(o)"
        :key="o.valor"
        class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 text-xs hover:bg-muted/50"
      >
        <input
          type="checkbox"
          class="size-4 shrink-0 accent-primary"
          :checked="marcada(o.valor)"
          :data-opcao-filtro="`${chave}:${o.valor}`"
          @change="marcar(o.valor, ($event.target as HTMLInputElement).checked)"
        />
        <span class="truncate" :title="o.rotulo">{{ o.rotulo }}</span>
      </label>
      <div v-if="vazio && !opcoes.length" class="flex h-6 items-center px-1 text-xs text-muted-foreground">{{ vazio }}</div>
    </div>
  </div>
</template>
