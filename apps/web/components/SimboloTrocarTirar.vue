<script setup lang="ts">
// Prévia 152 (13/12/2026, M-856/M-857/M-858): a peça "Símbolo/Logo com Trocar e Tirar". É a coluna Símbolo
// do cadastro Plataforma (M-783, pages/cadastro-plataforma.vue) virada peça, e as três telas usam ela:
//   - Cadastros › Marketing › Redes sociais: o Símbolo de cada rede (M-856);
//   - Cadastros › Marketing › Marcas x sites: o Logo da marca (M-857);
//   - Cadastros › Atendimento › Zap: o Símbolo do número (M-858). No número de marca, mostra o logo
//     da marca, e o Trocar grava esse logo, sem Tirar.
// O que aparece:
//   - a imagem (22 px de altura, object-contain). Com `larguraMax` maior, um logo largo pode ir até
//     esse limite, por exemplo 64 px; sem ele, a imagem fica quadrada;
//   - sem imagem, ou se a imagem não carrega, o slot `vazio` (padrão: "—");
//   - ao lado, só para quem edita: "Trocar" (text-xs text-primary) e, só com imagem própria, "Tirar"
//     (text-xs text-muted-foreground, vermelho ao passar o mouse). Sem ponto entre eles.
// Os cliques em Trocar e Tirar param na peça (@click.stop): a janela de editar a linha não abre.
// Trocar: abre a escolha do arquivo, confere o formato e o tamanho antes de mandar e envia em multipart
// (campo `file`) para a `rota`. Tirar: manda DELETE para `rotaTirar` (ou para a `rota`). Se der certo,
// emite `trocou` ou `tirou` com a resposta do servidor, e a tela relê a linha. Se for recusado, emite
// `erro` com a frase (a tela mostra em vermelho) e a imagem antiga continua.
// Exemplo (a tela Redes sociais):
//   <SimboloTrocarTirar :src="r.simbolo" :proprio="!!r.simbolo" :pode-editar="canEdit"
//     :rota="`/api/redes-sociais-cadastro/${r.id}/simbolo`" :rotulo="`o símbolo de ${r.nome}`"
//     @trocou="carregar" @tirou="carregar" @erro="(m) => (erro = m)" />
import { computed, ref, watch } from 'vue'
import { Loader2 } from 'lucide-vue-next'

const props = withDefaults(defineProps<{
  // O endereço da imagem que aparece (a própria ou a de reserva). Vazio = o slot `vazio`.
  src?: string | null
  // Tem imagem própria: mostra o "Tirar" (se `podeTirar`).
  proprio?: boolean
  // Quem pode trocar e tirar. Sem isso, só a imagem.
  podeEditar?: boolean
  // Para onde vai o arquivo (multipart, campo `file`). Sem rota, não aparece o "Trocar".
  rota?: string | null
  // Para onde vai o DELETE do "Tirar". Padrão: a `rota`.
  rotaTirar?: string | null
  // false: nunca mostra o "Tirar" (por exemplo, o logo da marca no Zap).
  podeTirar?: boolean
  metodo?: 'PUT' | 'POST'
  // Formatos aceitos (MIME e extensões), o limite em bytes e como a recusa fala deles.
  tipos?: string[]
  extensoes?: string[]
  maxBytes?: number
  formatos?: string
  // Altura da imagem (px) e até onde a largura pode ir. Sem `larguraMax`, a imagem fica quadrada.
  tamanho?: number
  larguraMax?: number
  // Cor de fundo atrás da imagem (o logo branco da 7buyers vem com `logo_fundo` "#EE1C25", M-855). Sem cor: nada.
  fundo?: string | null
  // De quem é a imagem, para quem usa leitor de tela: "o símbolo do Instagram".
  rotulo: string
  dicaTrocar?: string
  dicaTirar?: string
  // Códigos do servidor traduzidos em frase (detail.code → texto).
  erros?: Record<string, string>
  // Desliga os dois botões (por exemplo, enquanto outra linha está gravando).
  desligado?: boolean
}>(), {
  src: null,
  proprio: false,
  podeEditar: false,
  rota: null,
  rotaTirar: null,
  podeTirar: true,
  metodo: 'PUT',
  tipos: () => ['image/png', 'image/jpeg', 'image/svg+xml'],
  extensoes: () => ['png', 'jpg', 'jpeg', 'svg'],
  maxBytes: 200 * 1024,
  formatos: 'PNG, JPG ou SVG',
  tamanho: 22,
  larguraMax: undefined,
  fundo: null,
  dicaTrocar: undefined,
  dicaTirar: undefined,
  erros: () => ({}),
  desligado: false,
})

const emit = defineEmits<{
  trocou: [resposta: unknown]
  tirou: [resposta: unknown]
  erro: [mensagem: string]
  ocupado: [sim: boolean]
}>()

const { api } = useApi()
const arquivo = ref<HTMLInputElement | null>(null)
const salvando = ref<'trocar' | 'tirar' | null>(null)
// A imagem que não carregou (endereço quebrado) cai no `vazio`. Volta a tentar quando o endereço muda.
const quebrou = ref(false)
watch(() => props.src, () => { quebrou.value = false })

const temImagem = computed(() => !!props.src && !quebrou.value)
const mostraTrocar = computed(() => props.podeEditar && !!props.rota)
const mostraTirar = computed(() => props.podeEditar && props.podeTirar && props.proprio && !!(props.rotaTirar || props.rota))
const largo = computed(() => !!props.larguraMax && props.larguraMax > props.tamanho)
const estiloImagem = computed(() => ({
  ...(largo.value
    ? { height: `${props.tamanho}px`, width: 'auto', maxWidth: `${props.larguraMax}px` }
    : { width: `${props.tamanho}px`, height: `${props.tamanho}px` }),
  ...(props.fundo ? { backgroundColor: props.fundo, borderRadius: '3px', padding: '1px 2px' } : {}),
}))
const aceita = computed(() => [...props.tipos, ...props.extensoes.map((e) => `.${e}`)].join(','))
const limiteTexto = computed(() => (props.maxBytes >= 1024 * 1024
  ? `${Math.round(props.maxBytes / (1024 * 1024))} MB`
  : `${Math.round(props.maxBytes / 1024)} KB`))

// A frase do servidor: detail texto, detail.mensagem/message, o código traduzido em `erros` ou o código.
function msgErro(e: any): string {
  const d = e?.data?.detail
  if (typeof d === 'string') return props.erros[d] || d
  if (d?.mensagem) return String(d.mensagem)
  if (d?.code && props.erros[d.code]) return props.erros[d.code]
  if (d?.code === 'forbidden') return 'Você não tem permissão para trocar esta imagem.'
  // A recusa de validação do servidor (lista de campos) não é frase para a tela.
  if (Array.isArray(d)) return 'O servidor não aceitou esta imagem. Tente outro arquivo.'
  return d?.message || d?.code || e?.message || 'erro'
}

function ocupar(o: 'trocar' | 'tirar' | null) {
  salvando.value = o
  emit('ocupado', o !== null)
}

function trocar() {
  if (!mostraTrocar.value || salvando.value || props.desligado) return
  if (arquivo.value) {
    arquivo.value.value = ''
    arquivo.value.click()
  }
}

async function aoEscolher(ev: Event) {
  const file = (ev.target as HTMLInputElement | null)?.files?.[0]
  if (!file || !props.rota) return
  const ext = (file.name.split('.').pop() || '').toLowerCase()
  const tipoOk = (!!file.type && props.tipos.includes(file.type)) || props.extensoes.includes(ext)
  if (!tipoOk) {
    emit('erro', `Envie uma imagem ${props.formatos}.`)
    return
  }
  if (file.size > props.maxBytes) {
    emit('erro', `A imagem passa de ${limiteTexto.value}. Envie uma menor.`)
    return
  }
  ocupar('trocar')
  try {
    const fd = new FormData()
    fd.append('file', file)
    const resposta = await api(props.rota, { method: props.metodo, body: fd })
    quebrou.value = false
    emit('trocou', resposta)
  } catch (e: any) {
    emit('erro', msgErro(e))
  } finally {
    ocupar(null)
  }
}

async function tirar() {
  const rota = props.rotaTirar || props.rota
  if (!mostraTirar.value || !rota || salvando.value || props.desligado) return
  ocupar('tirar')
  try {
    const resposta = await api(rota, { method: 'DELETE' })
    emit('tirou', resposta)
  } catch (e: any) {
    emit('erro', msgErro(e))
  } finally {
    ocupar(null)
  }
}
</script>

<template>
  <span class="inline-flex flex-wrap items-center gap-x-1.5 gap-y-0.5 sm:flex-nowrap" data-peca="simbolo-trocar-tirar">
    <img
      v-if="temImagem"
      :src="src || ''"
      alt=""
      aria-hidden="true"
      class="inline-block shrink-0 object-contain"
      :class="largo ? 'object-left' : ''"
      :style="estiloImagem"
      data-simbolo="imagem"
      @error="quebrou = true"
    />
    <span v-else class="inline-flex shrink-0 items-center" data-simbolo="vazio"><slot name="vazio"><span class="text-muted-foreground">—</span></slot></span>
    <template v-if="mostraTrocar">
      <button
        type="button"
        class="text-xs text-primary hover:underline disabled:opacity-40"
        :disabled="salvando !== null || desligado"
        :title="dicaTrocar"
        :aria-label="`Trocar ${rotulo}`"
        data-acao="trocar"
        @click.stop="trocar"
        @keydown.enter.stop
      >
        <Loader2 v-if="salvando === 'trocar'" class="inline size-3 animate-spin" /> Trocar
      </button>
      <button
        v-if="mostraTirar"
        type="button"
        class="text-xs text-muted-foreground hover:text-destructive hover:underline disabled:opacity-40"
        :disabled="salvando !== null || desligado"
        :title="dicaTirar"
        :aria-label="`Tirar ${rotulo}`"
        data-acao="tirar"
        @click.stop="tirar"
        @keydown.enter.stop
      >
        <Loader2 v-if="salvando === 'tirar'" class="inline size-3 animate-spin" /> Tirar
      </button>
      <input
        ref="arquivo"
        type="file"
        :accept="aceita"
        class="hidden"
        data-campo="arquivo"
        @click.stop
        @change="aoEscolher"
      />
    </template>
  </span>
</template>
