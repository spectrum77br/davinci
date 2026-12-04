<script setup lang="ts">
// O filtro "Plataforma ▾" da Conferência (04/12/2026, Marco): caixas de marcar,
// "Marcar todas · Limpar", no molde dos filtros do Estoque e das Tarefas. Fica
// na barra do relatório, ao lado do Tipo ("semana fechada"), e não numa fileira
// própria. Quem guarda as marcadas e o aberto/fechado é o
// components/PrecosConferencia.vue: o botão mora na barra do primeiro relatório
// da tela, e o menu continua aberto quando o primeiro passa a ser outro.
import { computed } from 'vue'
import { ChevronDown } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { PLATAFORMAS, rotuloFiltroPlataformas, type Plataforma } from '~/lib/conferencia'

const props = defineProps<{ marcadas: Plataforma[] }>()
const emit = defineEmits<{ mudar: [novas: Plataforma[]] }>()
const aberto = defineModel<boolean>('aberto', { default: false })

const rotulo = computed(() => rotuloFiltroPlataformas(props.marcadas))

function alternar(p: Plataforma) {
  emit('mudar', props.marcadas.includes(p) ? props.marcadas.filter((x) => x !== p) : [...props.marcadas, p])
}
</script>

<template>
  <PopoverRoot v-model:open="aberto">
    <PopoverTrigger as-child>
      <button type="button" class="btn btn-sm h-8 py-0" data-filtro-plataforma-conferencia>
        {{ rotulo }}
        <ChevronDown class="ml-1 h-3 w-3" />
      </button>
    </PopoverTrigger>
    <PopoverPortal>
      <PopoverContent
        side="bottom"
        align="start"
        :side-offset="4"
        :collision-padding="8"
        data-menu-plataforma-conferencia
        class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
      >
        <div class="flex items-center gap-2 px-1 pb-1 text-xs">
          <button
            type="button" class="text-primary hover:underline"
            data-acao="plataforma-conferencia-marcar-todas"
            @click="emit('mudar', PLATAFORMAS.map((p) => p.chave))"
          >
            Marcar todas
          </button>
          <span class="text-muted-foreground">·</span>
          <button
            type="button" class="text-primary hover:underline"
            data-acao="plataforma-conferencia-limpar"
            @click="emit('mudar', [])"
          >
            Limpar
          </button>
        </div>
        <div class="max-h-72 overflow-y-auto border-t pt-1">
          <label
            v-for="p in PLATAFORMAS"
            :key="p.chave"
            class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50"
          >
            <input
              type="checkbox"
              class="size-4 accent-primary"
              :checked="marcadas.includes(p.chave)"
              :data-campo="`plataforma-conferencia-${p.chave}`"
              @change="alternar(p.chave)"
            />
            {{ p.rotulo }}
          </label>
        </div>
      </PopoverContent>
    </PopoverPortal>
  </PopoverRoot>
</template>
