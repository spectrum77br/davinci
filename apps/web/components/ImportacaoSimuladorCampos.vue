<script setup lang="ts">
// M-990 (Prévia 157, 16/12/2026) — Compras: os grupos de valores do Simulador, com o valor à direita.
// Comuns à aba Simulador (components/ImportacaoSimulador.vue: o câmbio do dia travado, o resto grava no
// Simulador) e à janela "Simular fator" (components/ImportacaoSimularFator.vue: o grupo PRODUTO na frente
// e tudo editável, só para aquele produto). Os grupos, os rótulos e os formatos estão em
// lib/importacaoCotacao.ts: alíquota aparece e se digita em % (18,00%) e sai daqui em fração (0,18);
// dinheiro com duas casas (6.500,00); MOQ inteiro (2.270); câmbio com até 4 casas (5,7691).
// O valor grava ao sair do campo (ou Enter): sai `mudar` com o número; o que não é número sai como
// `invalido` (com o texto do que digitar) e o campo volta ao valor de antes.
import { Lock } from 'lucide-vue-next'
import {
  CHAVE_CAMBIO, lerDoCampo, textoCampoInvalido, textoDoCampo, vTextoCampo as vTexto,
  type CampoSimulador, type GrupoSimulador,
} from '~/lib/importacaoCotacao'

const props = defineProps<{
  grupos: ReadonlyArray<GrupoSimulador>
  /** Os números (alíquota em fração). */
  valores: Record<string, number | null | undefined>
  /** "Câmbio do dia · PTAX venda 16/12". */
  rotuloCambio: string
  /** As chaves que só aparecem (na aba, o câmbio do dia). */
  travados?: ReadonlyArray<string>
  /** As chaves que podem ficar vazias (na janela, o Valor USD e o MOQ). */
  vazios?: ReadonlyArray<string>
  editavel: boolean
  /** Na janela: os valores do Simulador; o que difere deles fica marcado (só deste produto). */
  base?: Record<string, number | null | undefined> | null
}>()
const emit = defineEmits<{
  mudar: [chave: string, valor: number | null]
  invalido: [texto: string]
}>()

const rotulo = (c: CampoSimulador) => (c.chave === CHAVE_CAMBIO ? props.rotuloCambio : c.rotulo)
const texto = (c: CampoSimulador) => textoDoCampo(props.valores[c.chave], c.unidade)
const travado = (c: CampoSimulador) => !!props.travados?.includes(c.chave)
function proprio(c: CampoSimulador): boolean {
  const b = props.base?.[c.chave]
  const v = props.valores[c.chave]
  return b != null && v != null && Math.abs(Number(v) - Number(b)) > 1e-9
}
function dica(c: CampoSimulador): string | undefined {
  if (!proprio(c)) return undefined
  return `Só neste produto (Simulador: ${textoDoCampo(props.base?.[c.chave], c.unidade)})`
}

function confirmar(c: CampoSimulador, ev: Event) {
  const el = ev.target as HTMLInputElement
  const n = lerDoCampo(el.value, c.unidade)
  const atual = props.valores[c.chave] ?? null
  if ((n == null && !props.vazios?.includes(c.chave)) || (n != null && Number.isNaN(n))) {
    el.value = textoDoCampo(atual, c.unidade)
    emit('invalido', textoCampoInvalido({ ...c, rotulo: rotulo(c) }))
    return
  }
  el.value = textoDoCampo(n, c.unidade)
  const mesmo = n == null ? atual == null : atual != null && Math.abs(Number(atual) - n) < 1e-9
  if (!mesmo) emit('mudar', c.chave, n)
}
</script>

<template>
  <div class="sim-campos" data-simulador-campos>
    <section v-for="g in grupos" :key="g.titulo" class="sim-grupo" :data-grupo="g.titulo">
      <div class="sim-titulo" data-titulo-grupo>{{ g.titulo }}</div>
      <div v-for="c in g.campos" :key="c.chave" class="sim-linha" :data-campo-simulador="c.chave">
        <span class="sim-rotulo" data-rotulo>{{ rotulo(c) }}</span>
        <span
          v-if="travado(c)"
          class="sim-travado"
          title="Vem do Banco Central, uma vez por dia"
          data-travado
        ><Lock class="size-3 shrink-0 opacity-60" /><span data-valor-travado>{{ texto(c) || '—' }}</span></span>
        <input
          v-else
          v-texto="texto(c)"
          type="text"
          inputmode="decimal"
          autocomplete="off"
          class="sim-valor"
          :class="{ 'sim-proprio': proprio(c) }"
          :disabled="!editavel"
          :title="dica(c)"
          :aria-label="rotulo(c)"
          :data-valor="c.chave"
          :data-proprio="proprio(c) ? '1' : undefined"
          @change="confirmar(c, $event)"
          @keydown.enter="($event.target as HTMLInputElement).blur()"
        />
      </div>
    </section>
  </div>
</template>

<style scoped>
.sim-campos {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
/* O nome do grupo no visual dos grupos dos menus (LOTE, SITUAÇÃO): 11px, negrito, cinza. */
.sim-titulo {
  display: flex;
  align-items: center;
  height: 24px;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.55px;
  text-transform: uppercase;
  color: hsl(var(--muted-foreground));
  border-bottom: 1px solid hsl(var(--border));
}
.sim-linha {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  min-height: 32px;
  border-bottom: 1px solid rgb(229, 231, 235);
}
.sim-rotulo {
  min-width: 0;
  font-size: 12px;
}
.sim-valor,
.sim-travado {
  flex-shrink: 0;
  width: 128px;
  height: 26px;
  padding: 0 8px;
  font-size: 12px;
  text-align: right;
  font-variant-numeric: tabular-nums;
}
.sim-valor {
  border: 0.75px solid rgb(229, 231, 235);
  border-radius: 4px;
  background-color: hsl(var(--background));
}
.sim-valor:focus {
  outline: 1px solid hsl(var(--primary));
  border-color: hsl(var(--primary));
}
/* Sem edição: a letra da célula; só o cursor diz que não edita. */
.sim-valor:disabled {
  cursor: not-allowed;
  opacity: 1;
  border-color: transparent;
  background: transparent;
}
/* Na janela Simular: o que este produto mudou (fica só nele). */
.sim-proprio {
  border-color: hsl(var(--primary));
  font-weight: 600;
}
.sim-travado {
  display: inline-flex;
  align-items: center;
  justify-content: flex-end;
  gap: 6px;
  color: hsl(var(--muted-foreground));
}
</style>
