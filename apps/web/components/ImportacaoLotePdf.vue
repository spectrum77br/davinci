<script setup lang="ts">
// Janela do PDF do lote da Importação — M-275 (02/12/2026), pedido do dono: na DUIMP, "um botão ao
// lado" do número para o PDF ("inserir ou apagar"); "o mesmo botão em simulação".
//
// Janela de 640px: "DUIMP do lote EL02 · 26BR0002129910-3" (sem número, só até o lote) ou
// "Simulação do lote AG299"; "Fechar" no canto de cima, à direita (o Esc e o clique fora também
// fecham); "Inserir PDF" (sem arquivo) ou "Inserir outro" e "Apagar" (apagado sem arquivo), só para
// quem grava (importacao.edit; administrador). O PDF abre aqui dentro, sem baixar: a tela lê o
// arquivo (GET …/di-pdf ou …/simulacao-pdf, que o servidor manda como anexo) e mostra a cópia num
// quadro. Sem arquivo: "Nenhum PDF ainda. Clique em Inserir PDF ou arraste o arquivo para cá." (e o
// arquivo pode ser solto na janela). Trocar e apagar perguntam antes; erro em vermelho ("O PDF pode
// ter até 8 MB.") e o PDF de antes fica. Rotas da M-271: POST …/di e …/simulacao (campo "file"),
// DELETE …/di-pdf e …/simulacao-pdf; todas respondem o lote, que vai para quem abriu
// (`onAtualizado`, com `inserido` quando entrou um PDF: na DUIMP, o painel oferece o pagamento).
//
// Pelo lote (o departamento dele, não o aberto): a aba Lote (outro pedido) usa a mesma janela.
// Textos sem "Bling" nem "DI". `onAtualizado` é uma função (não um evento): a resposta que chega
// depois de a janela fechar ainda chega a quem abriu.
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { FileText, Upload, Trash2, Loader2 } from 'lucide-vue-next'
import {
  TEXTO_SEM_PDF, erroDoEnvio, perguntaApagarPdf, perguntaTrocarPdf, problemaDoArquivo, temPdf,
  tituloJanelaPdf, type LoteImportacao, type TipoPdf,
} from '~/lib/importacaoLote'

const props = defineProps<{
  lote: LoteImportacao
  tipo: TipoPdf
  podeEditar: boolean
  // A chamada à API de quem abriu (a página conta as gravações no ar); sem ela, a do useApi.
  api?: (path: string, opts?: any) => Promise<any>
  onAtualizado?: (lote: LoteImportacao, info: { inserido: boolean }) => void
}>()
const emit = defineEmits<{ fechar: [] }>()

const { api: apiPadrao, url } = useApi()
const chamar = (path: string, opts?: any): Promise<any> => (props.api ?? apiPadrao)(path, opts)

const titulo = computed(() => tituloJanelaPdf(props.lote, props.tipo))
const tituloId = `janela-pdf-${Math.random().toString(36).slice(2, 9)}`
// Tem arquivo: o do lote, até a resposta de um envio ou de um apagar mudar (quem abriu atualiza o
// lote logo depois; enquanto isso, vale o que a janela acabou de fazer).
const tem = ref(temPdf(props.lote, props.tipo))
watch(() => temPdf(props.lote, props.tipo), (v) => { tem.value = v })

const caminho = computed(() => (props.tipo === 'duimp'
  ? { ler: 'di-pdf', enviar: 'di', apagar: 'di-pdf' }
  : { ler: 'simulacao-pdf', enviar: 'simulacao', apagar: 'simulacao-pdf' }))

const endereco = ref('') // a cópia do PDF no quadro (blob:)
const carregando = ref(false)
const enviando = ref(false)
const apagando = ref(false)
const erro = ref('')
const arrastando = ref(false)
const seletor = ref<HTMLInputElement | null>(null)
let leitura = 0
// 02/12/2026: a janela já fechou (desmontada). O envio que volta depois disso não cria outra cópia
// do PDF (ninguém mais a soltaria: o arquivo, até 8 MB, ficava preso na memória da aba).
let montada = true

function mostrar(arquivo: Blob | null) {
  if (endereco.value) URL.revokeObjectURL(endereco.value)
  endereco.value = arquivo ? URL.createObjectURL(arquivo) : ''
}

async function carregar() {
  const vez = ++leitura
  if (!tem.value) {
    mostrar(null)
    return
  }
  carregando.value = true
  try {
    const resp = await fetch(url(`/api/importacao/lotes/${props.lote.id}/${caminho.value.ler}`), {
      credentials: 'include',
      cache: 'no-store',
    })
    if (!resp.ok) throw new Error(String(resp.status))
    const blob = await resp.blob()
    if (vez !== leitura) return
    mostrar(new Blob([blob], { type: 'application/pdf' }))
  } catch {
    if (vez === leitura) erro.value = 'Não foi possível abrir o PDF.'
  } finally {
    if (vez === leitura) carregando.value = false
  }
}

const ocupado = computed(() => enviando.value || apagando.value)

function escolherArquivo() {
  if (!props.podeEditar || ocupado.value) return
  seletor.value?.click()
}

function aoEscolher(ev: Event) {
  const input = ev.target as HTMLInputElement
  const arquivo = input.files?.[0] ?? null
  input.value = ''
  if (arquivo) void enviar(arquivo)
}

async function enviar(arquivo: File) {
  if (!props.podeEditar || ocupado.value) return
  erro.value = ''
  const problema = problemaDoArquivo(arquivo)
  if (problema) {
    erro.value = problema
    return
  }
  if (tem.value && !confirm(perguntaTrocarPdf(props.lote, props.tipo))) return
  // Arrastado de alguns lugares, o PDF chega sem o tipo: vai como PDF (o servidor confere o tipo).
  const pdf = arquivo.type === 'application/pdf'
    ? arquivo
    : new File([arquivo], arquivo.name || 'arquivo.pdf', { type: 'application/pdf' })
  enviando.value = true
  try {
    const fd = new FormData()
    fd.append('file', pdf)
    const lote = await chamar(`/api/importacao/lotes/${props.lote.id}/${caminho.value.enviar}`, {
      method: 'POST',
      body: fd,
    })
    // Fechada antes de o envio voltar: sem cópia no quadro (a resposta ainda vai para quem abriu).
    if (montada) {
      leitura++
      carregando.value = false
      tem.value = true
      mostrar(pdf)
    }
    props.onAtualizado?.(lote, { inserido: true })
  } catch (e: any) {
    // O de antes fica (o servidor não gravou nada).
    erro.value = erroDoEnvio(e?.data?.detail?.code)
  } finally {
    enviando.value = false
  }
}

async function apagar() {
  if (!props.podeEditar || !tem.value || ocupado.value) return
  erro.value = ''
  if (!confirm(perguntaApagarPdf(props.lote, props.tipo))) return
  apagando.value = true
  try {
    const lote = await chamar(`/api/importacao/lotes/${props.lote.id}/${caminho.value.apagar}`, { method: 'DELETE' })
    leitura++
    carregando.value = false
    tem.value = false
    mostrar(null)
    props.onAtualizado?.(lote, { inserido: false })
  } catch {
    erro.value = 'Não foi possível apagar o PDF.'
  } finally {
    apagando.value = false
  }
}

// 02/12/2026: o padrão do navegador (abrir o arquivo solto na própria aba e sair do DaVinci) fica
// sempre cancelado: na caixa (também para quem só vê, sem enviar nada) e no fundo escuro em volta
// (aoArrastarFora/aoSoltarFora, só cancela). Só quem grava envia o que soltou na caixa.
function aoArrastar(ev: DragEvent) {
  ev.preventDefault()
  if (!props.podeEditar) return
  if (ev.dataTransfer) ev.dataTransfer.dropEffect = 'copy'
  arrastando.value = true
}
function aoSoltar(ev: DragEvent) {
  ev.preventDefault()
  arrastando.value = false
  if (!props.podeEditar) return
  const arquivo = ev.dataTransfer?.files?.[0]
  if (arquivo) void enviar(arquivo)
}
function aoArrastarFora(ev: DragEvent) {
  ev.preventDefault()
}
function aoSoltarFora(ev: DragEvent) {
  ev.preventDefault()
}

function aoTecla(ev: KeyboardEvent) {
  if (ev.key === 'Escape') emit('fechar')
}

onMounted(() => {
  void carregar()
  document.addEventListener('keydown', aoTecla)
})
onBeforeUnmount(() => {
  montada = false
  leitura++
  mostrar(null)
  document.removeEventListener('keydown', aoTecla)
})
</script>

<template>
  <Teleport to="body">
    <div
      class="fixed inset-0 z-[80] flex items-center justify-center bg-black/40 p-4"
      data-janela-pdf-fundo
      @click.self="emit('fechar')"
      @dragover="aoArrastarFora"
      @drop="aoSoltarFora"
    >
      <div
        role="dialog"
        aria-modal="true"
        :aria-labelledby="tituloId"
        class="janela-pdf flex max-h-[calc(100vh-32px)] w-[640px] max-w-full flex-col rounded-lg bg-background shadow-xl"
        :data-janela-pdf="tipo"
        @dragover="aoArrastar"
        @dragleave="arrastando = false"
        @drop="aoSoltar"
      >
        <div class="flex items-center gap-3 border-b px-4 py-3">
          <h3 :id="tituloId" class="min-w-0 flex-1 truncate text-sm font-semibold" :title="titulo" data-titulo-janela>{{ titulo }}</h3>
          <button type="button" class="btn btn-sm h-7 shrink-0 py-0" data-acao="fechar-janela" @click="emit('fechar')">Fechar</button>
        </div>
        <div v-if="podeEditar" class="flex flex-wrap items-center gap-2 border-b px-4 py-2">
          <button
            type="button"
            class="btn btn-sm btn-primary h-7 py-0"
            :disabled="ocupado"
            data-acao="inserir-pdf"
            @click="escolherArquivo"
          >
            <Upload class="mr-1 size-3.5" /> {{ tem ? 'Inserir outro' : 'Inserir PDF' }}
          </button>
          <button
            type="button"
            class="btn btn-sm h-7 py-0 text-red-700 disabled:text-muted-foreground"
            :disabled="!tem || ocupado"
            data-acao="apagar-pdf"
            @click="apagar"
          >
            <Trash2 class="mr-1 size-3.5" /> Apagar
          </button>
          <span v-if="enviando || apagando" class="inline-flex items-center gap-1 text-xs text-muted-foreground">
            <Loader2 class="size-3.5 animate-spin" /> {{ enviando ? 'Inserindo…' : 'Apagando…' }}
          </span>
          <input
            ref="seletor"
            type="file"
            accept="application/pdf,.pdf"
            class="hidden"
            data-campo="arquivo-pdf"
            @change="aoEscolher"
          />
        </div>
        <p v-if="erro" class="px-4 pt-2 text-xs text-red-700" role="alert" data-erro-pdf>{{ erro }}</p>
        <div class="min-h-0 flex-1 p-4" :class="arrastando ? 'bg-muted/40' : ''">
          <div v-if="carregando" class="py-10 text-center text-xs text-muted-foreground">Carregando…</div>
          <iframe
            v-else-if="tem && endereco"
            :src="endereco"
            :title="titulo"
            class="h-[70vh] w-full rounded border bg-white"
            data-quadro-pdf
          />
          <div
            v-else-if="!tem"
            class="flex flex-col items-center gap-2 rounded border border-dashed py-10 text-center text-xs text-muted-foreground"
            data-sem-pdf
          >
            <FileText class="size-6" />
            <span>{{ TEXTO_SEM_PDF }}</span>
          </div>
        </div>
      </div>
    </div>
  </Teleport>
</template>
