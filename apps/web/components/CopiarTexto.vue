<script setup lang="ts">
// O botão de copiar de uma célula ou de uma janela (a chave PIX da Contas › Pagar, 15/12/2026). Copia, mostra o ✓
// por um instante e não deixa o clique chegar à linha da tabela. Sem a permissão do navegador (página fora do
// https, celular antigo), copia pela seleção; se nem assim, avisa na dica para copiar à mão.
import { onBeforeUnmount, ref } from 'vue'
import { Check, Copy } from 'lucide-vue-next'

const props = defineProps<{ texto: string; rotulo: string }>()
const estado = ref<'' | 'ok' | 'erro'>('')
let relogio: ReturnType<typeof setTimeout> | undefined
onBeforeUnmount(() => clearTimeout(relogio))

function pelaSelecao(): boolean {
  const campo = document.createElement('textarea')
  campo.value = props.texto
  campo.setAttribute('readonly', '')
  campo.style.position = 'fixed'
  campo.style.opacity = '0'
  document.body.appendChild(campo)
  campo.select()
  let deu = false
  try { deu = document.execCommand('copy') } catch { /* fica falso */ }
  campo.remove()
  return deu
}

async function copiar() {
  let deu = false
  try {
    await navigator.clipboard.writeText(props.texto)
    deu = true
  } catch { deu = pelaSelecao() }
  estado.value = deu ? 'ok' : 'erro'
  clearTimeout(relogio)
  relogio = setTimeout(() => { estado.value = '' }, 1600)
}
</script>

<template>
  <button
    type="button"
    class="inline-flex size-6 shrink-0 items-center justify-center rounded text-muted-foreground hover:bg-muted hover:text-foreground"
    :title="estado === 'ok' ? 'Copiado' : estado === 'erro' ? 'Não deu para copiar: selecione e copie à mão' : rotulo"
    :aria-label="estado === 'ok' ? 'Copiado' : rotulo"
    data-copiar
    @click.stop="copiar"
  >
    <Check v-if="estado === 'ok'" class="size-3.5 text-emerald-600" />
    <Copy v-else class="size-3.5" :class="{ 'text-destructive': estado === 'erro' }" />
  </button>
</template>
