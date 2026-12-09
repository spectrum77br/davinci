<script setup lang="ts">
// App Uranyx › Smart Cooking: a foto de uma receita da máquina (a principal ou a
// de um passo). Envia por POST maquina/fotos (contrato 2, seção 6.5): a API do
// app recorta no centro em 3:2 e devolve o caminho do JPEG 1200×800 que a
// máquina vai receber. Enviar não muda a receita: o caminho volta em
// `update:caminho` e entra no próximo Salvar (no editor) ou no "Trocar foto"
// (na gaveta da do fornecedor). Com `molduras`, desenha por cima as três
// imagens que a máquina tira da foto (1024×600, 420×600 e 280×150).
import { ImageOff, Loader2, Upload, X } from 'lucide-vue-next'
import { Button } from '~/components/ui/button'
import { useAppUranyx } from '~/composables/useAppUranyx'
import {
  erroAppUranyx, FOTO_MAQUINA_SAIDA, FOTO_TIPOS, formatarTamanho, molduraCentral, MOLDURAS_FOTO_MAQUINA,
  problemaFotoMaquina, urlArquivoMaquina, type FotoMaquinaEnviada,
} from '~/lib/appUranyx'

const props = withDefaults(defineProps<{
  caminho?: string | null
  rotulo?: string
  molduras?: boolean
  desabilitado?: boolean
  // O botão de tirar a foto (no editor, "Tirar"; na gaveta, "Voltar à original").
  podeTirar?: boolean
  rotuloTirar?: string
  // Frase fixa embaixo (a foto de passo: "a máquina nunca recebeu foto de passo").
  aviso?: string | null
  // No editor a foto entra no próximo Salvar; na gaveta, já na troca.
  valeAoSalvar?: boolean
}>(), {
  caminho: null,
  rotulo: 'Foto',
  molduras: false,
  desabilitado: false,
  podeTirar: true,
  rotuloTirar: 'Tirar',
  aviso: null,
  valeAoSalvar: true,
})
const emit = defineEmits<{ (e: 'update:caminho', v: string | null): void }>()

const { subirFotoMaquina } = useAppUranyx()
const toasts = useToasts()
const entrada = ref<HTMLInputElement | null>(null)
const enviando = ref(false)
const erro = ref<string | null>(null)
const enviada = ref<FotoMaquinaEnviada | null>(null)
const verMolduras = ref(true)
const quebrada = ref(false)

// Outra foto (outra receita, ou salvou): a mensagem da anterior sai.
watch(() => props.caminho, (c) => {
  quebrada.value = false
  if (c !== enviada.value?.caminho) enviada.value = null
})

// "Foto pronta" em verde: no editor, já ao enviar (entra no Salvar); na gaveta,
// só quando a receita já tem a foto nova. Se o "Trocar foto" da gaveta falhar
// (409 de revisão, 422, queda), a receita fica com a de antes e o verde não
// fica ao lado do erro.
const enviadaPronta = computed(() => {
  const e = enviada.value
  return e && (props.valeAoSalvar || props.caminho === e.caminho) ? e : null
})

const url = computed(() => urlArquivoMaquina(props.caminho))
const quadros = computed(() => MOLDURAS_FOTO_MAQUINA.map((m) => ({ ...m, ...molduraCentral(FOTO_MAQUINA_SAIDA, m) })))

function escolher() {
  if (enviando.value || props.desabilitado) return
  entrada.value?.click()
}

async function aoEscolher(ev: Event) {
  const alvo = ev.target as HTMLInputElement
  const arquivo = alvo.files?.[0]
  alvo.value = '' // permite escolher o mesmo arquivo de novo
  if (!arquivo) return
  await enviar(arquivo)
}

async function enviar(arquivo: File) {
  const problema = problemaFotoMaquina(arquivo)
  if (problema) {
    erro.value = problema
    return
  }
  enviando.value = true
  erro.value = null
  try {
    const r = await subirFotoMaquina(arquivo)
    enviada.value = r
    emit('update:caminho', r.caminho)
  } catch (e: any) {
    // O erro de reduzir a foto (no navegador) já vem em português; o da API do
    // app traz a frase do arquivo em `campos.arquivo`.
    const er = erroAppUranyx(e, 'Não deu para enviar a foto')
    const texto = e?.local ? String(e.message) : (er.campos.arquivo || er.texto)
    erro.value = texto
    toasts.error('A foto não foi', texto)
  } finally {
    enviando.value = false
  }
}
</script>

<template>
  <div class="space-y-2">
    <div class="relative aspect-[3/2] w-full max-w-md overflow-hidden rounded-lg border bg-muted/30">
      <img
        v-if="url && !quebrada"
        :src="url"
        :alt="rotulo"
        class="size-full object-cover"
        loading="lazy"
        @error="quebrada = true"
      />
      <div v-else class="grid size-full place-items-center text-xs text-muted-foreground">
        <span class="flex flex-col items-center gap-1">
          <ImageOff class="size-5" aria-hidden="true" />
          {{ url ? 'a foto não abriu' : 'sem foto' }}
        </span>
      </div>
      <template v-if="molduras && url && !quebrada && verMolduras">
        <div
          v-for="q in quadros"
          :key="q.chave"
          class="pointer-events-none absolute border border-dashed"
          :class="q.chave === 'tela' ? 'border-white/90' : q.chave === 'vertical' ? 'border-sky-300/90' : 'border-amber-300/90'"
          :style="{ left: `${q.esquerda}%`, top: `${q.topo}%`, width: `${q.largura}%`, height: `${q.altura}%` }"
          :title="q.rotulo"
        >
          <span class="absolute left-0.5 top-0.5 rounded bg-black/60 px-1 text-[10px] leading-4 text-white">{{ q.rotulo }}</span>
        </div>
      </template>
      <div v-if="enviando" class="absolute inset-0 grid place-items-center bg-background/60">
        <Loader2 class="size-6 animate-spin text-muted-foreground" />
      </div>
    </div>

    <div class="flex flex-wrap items-center gap-2">
      <input
        ref="entrada"
        type="file"
        :accept="FOTO_TIPOS.join(',')"
        class="hidden"
        aria-hidden="true"
        tabindex="-1"
        @change="aoEscolher"
      />
      <Button type="button" size="sm" variant="outline" :disabled="enviando || desabilitado" @click="escolher">
        <Loader2 v-if="enviando" class="mr-1 size-4 animate-spin" />
        <Upload v-else class="mr-1 size-4" />
        {{ enviando ? 'Enviando…' : caminho ? 'Trocar foto' : 'Enviar foto' }}
      </Button>
      <Button
        v-if="caminho && podeTirar"
        type="button"
        size="sm"
        variant="ghost"
        :disabled="enviando || desabilitado"
        @click="emit('update:caminho', null)"
      >
        <X class="mr-1 size-4" /> {{ rotuloTirar }}
      </Button>
      <label v-if="molduras && url" class="ml-auto flex items-center gap-1.5 text-xs text-muted-foreground">
        <input v-model="verMolduras" type="checkbox" class="size-3.5" /> molduras da máquina
      </label>
    </div>
    <p class="text-xs text-muted-foreground">
      JPEG, PNG ou WebP até 15 MB, com pelo menos 960×640 depois do recorte. O servidor recorta no centro em 3:2 e
      grava JPEG 1200×800 (a máquina só mostra JPEG).
    </p>
    <p v-if="enviadaPronta" class="text-xs text-emerald-700 dark:text-emerald-400">
      {{ enviadaPronta.ja_existia ? 'Esta foto já tinha sido enviada' : `Foto pronta (${enviadaPronta.largura}×${enviadaPronta.altura}, ${formatarTamanho(enviadaPronta.tamanho)})` }}.
      <template v-if="valeAoSalvar">Vale quando salvar.</template>
    </p>
    <p v-if="aviso" class="text-xs text-amber-700 dark:text-amber-400">{{ aviso }}</p>
    <p v-if="erro" class="text-xs text-red-600 dark:text-red-400">{{ erro }}</p>
  </div>
</template>
