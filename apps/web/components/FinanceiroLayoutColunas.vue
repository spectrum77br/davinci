<script setup lang="ts">
import { ChevronDown } from 'lucide-vue-next'
import { PopoverRoot, PopoverTrigger, PopoverPortal, PopoverContent } from 'reka-ui'
import type { useLayoutContas } from '~/composables/useLayoutContas'

defineProps<{ layout: ReturnType<typeof useLayoutContas> }>()
</script>

<template>
  <PopoverRoot>
    <PopoverTrigger as-child>
      <button type="button" class="btn btn-sm h-7 py-0" data-acao="layout" title="Escolher e ordenar as colunas">
        Layout <ChevronDown class="ml-1 size-3" />
      </button>
    </PopoverTrigger>
    <PopoverPortal>
      <PopoverContent side="bottom" align="start" :side-offset="4" :collision-padding="8" data-menu-layout
        class="z-[70] max-h-[var(--reka-popover-content-available-height)] w-64 max-w-[calc(100vw-16px)] overflow-y-auto rounded-md border bg-background p-2 shadow-lg">
        <div class="flex h-6 items-center gap-[6px] whitespace-nowrap px-1 text-xs">
          <button type="button" class="text-primary hover:underline" @click="layout.marcarTodas(true)">Marcar todas</button>
          <span class="text-muted-foreground">·</span>
          <button type="button" class="text-primary hover:underline" @click="layout.marcarTodas(false)">Limpar</button>
          <span class="text-muted-foreground">·</span>
          <button type="button" class="text-primary hover:underline" @click="layout.original()">Ordem original</button>
        </div>
        <div class="border-t pt-1">
          <div v-for="c in layout.lista" :key="c.chave" :data-ordem-item="c.chave" :class="layout.classe(c.chave)" :style="layout.estilo(c.chave)">
            <div class="ordem-linha flex h-6 items-center gap-2 rounded px-1 text-xs hover:bg-muted/50" @pointerdown="layout.pegar(c.chave, $event)">
              <span class="ordem-alca" :title="layout.dica" aria-hidden="true"></span>
              <label class="flex min-w-0 flex-1 cursor-pointer items-center gap-2">
                <input type="checkbox" class="size-4 shrink-0 accent-primary" :checked="!layout.ocultas.includes(c.chave)" @change="layout.mostrar(c.chave, ($event.target as HTMLInputElement).checked)" />
                <span class="truncate">{{ c.rotulo }}</span>
              </label>
            </div>
          </div>
        </div>
      </PopoverContent>
    </PopoverPortal>
  </PopoverRoot>
</template>
