<script setup lang="ts">
// M-990 (Prévia 157, 16/12/2026) — Compras › Cotação: a janela "Fotos · <produto>", com
// "<fornecedor> · <departamento>" embaixo do título. Abre pela coluna Fotos ("—" ou o número). As fotos
// ficam no MEGA, na pasta da linha (servidor da M-989: <raiz do departamento>/Cotação/<produto>).
//  - Quem edita: a área tracejada "Arraste as fotos aqui" e o botão "Anexar fotos" (amarelo, várias de
//    uma vez; fotos e PDF, até 60 por envio): POST multipart (campo `files`), que devolve a lista nova.
//  - A grade de miniaturas (o JPEG de 320 px do servidor, ?miniatura=1), com o nome e a data; o PDF da
//    simulação ("Usar fator") aparece como "PDF". Clicar abre o arquivo inteiro. O ✕ (quem edita) tira
//    da lista e manda o arquivo para a lixeira do MEGA, depois de perguntar.
//  - "Nenhuma foto ainda" sem arquivo; "Guardadas no MEGA: <pasta>"; Fechar.
// Cada envio ou ✕ manda `arquivos` com a quantidade nova (o número da coluna Fotos).
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { FileText, Upload, X } from 'lucide-vue-next'
import {
  ACEITA_FOTOS, BOTAO_ANEXAR, MAX_POR_ENVIO, SEM_FOTOS, TEXTO_ARRASTE,
  perguntaTirarArquivo, rotaArquivo, subtituloDoItem, textoDataArquivo, textoDoErro, textoPasta, tituloFotos,
  type ArquivoCotacao, type CotacaoItem, type ListaDeArquivos,
} from '~/lib/importacaoCotacao'

const props = defineProps<{
  item: CotacaoItem
  departamento: string
  podeEditar: boolean
  api?: (path: string, opts?: any) => Promise<any>
}>()
const emit = defineEmits<{
  fechar: []
  /** A quantidade de arquivos depois de enviar ou tirar. */
  arquivos: [n: number]
}>()

const { api: apiPadrao, url } = useApi()
const chamar = (path: string, opts?: any): Promise<any> => (props.api ?? apiPadrao)(path, opts)
const rota = `/api/importacao/cotacao-itens/${encodeURIComponent(props.item.id)}/arquivos`
const tituloId = `fotos-${props.item.id}`

const lista = ref<ListaDeArquivos | null>(null)
const carregando = ref(true)
const erro = ref<string | null>(null)
const aviso = ref<string | null>(null)
const enviando = ref(false)
const tirando = ref<string | null>(null)
const arrastes = ref(0)
const campoArquivos = ref<HTMLInputElement | null>(null)
const falhas = ref<string[]>([]) // miniaturas que não carregaram: fica o quadro com o nome

const arquivos = computed<ArquivoCotacao[]>(() => lista.value?.arquivos ?? [])
// O servidor diz se pode (pode_editar); sem a resposta, a permissão da tela.
const podeEnviar = computed(() => (lista.value?.pode_editar ?? props.podeEditar) && props.podeEditar)
const ehPdf = (a: ArquivoCotacao) => a.tipo === 'pdf' || /\.pdf$/i.test(a.nome)

function aplicar(r: ListaDeArquivos) {
  lista.value = { pasta: r?.pasta ?? lista.value?.pasta ?? null, arquivos: Array.isArray(r?.arquivos) ? r.arquivos : [], pode_editar: r?.pode_editar ?? lista.value?.pode_editar }
  emit('arquivos', lista.value.arquivos.length)
}

async function carregar() {
  carregando.value = true
  erro.value = null
  try {
    const r = (await chamar(rota)) as ListaDeArquivos
    lista.value = { pasta: r?.pasta ?? null, arquivos: Array.isArray(r?.arquivos) ? r.arquivos : [], pode_editar: r?.pode_editar }
  } catch (e: any) {
    erro.value = textoDoErro(e, 'Não foi possível ler as fotos. Tente de novo.')
  } finally {
    carregando.value = false
  }
}

async function enviar(files: File[]) {
  if (!files.length || enviando.value || !podeEnviar.value) return
  enviando.value = true
  erro.value = null
  aviso.value = null
  let feitos = 0
  try {
    for (let i = 0; i < files.length; i += MAX_POR_ENVIO) {
      const fd = new FormData()
      for (const f of files.slice(i, i + MAX_POR_ENVIO)) fd.append('files', f, f.name)
      aplicar((await chamar(rota, { method: 'POST', body: fd })) as ListaDeArquivos)
      feitos += Math.min(MAX_POR_ENVIO, files.length - i)
    }
  } catch (e: any) {
    const msg = textoDoErro(e, 'Não foi possível enviar as fotos. Tente de novo.')
    erro.value = feitos ? `${msg} (${feitos} de ${files.length} já tinham sido enviadas)` : msg
  } finally {
    enviando.value = false
  }
}
function escolher() {
  campoArquivos.value?.click()
}
function escolhidos(ev: Event) {
  const el = ev.target as HTMLInputElement
  const files = [...(el.files ?? [])]
  el.value = ''
  void enviar(files)
}
function soltar(ev: DragEvent) {
  arrastes.value = 0
  void enviar([...(ev.dataTransfer?.files ?? [])])
}

async function tirar(a: ArquivoCotacao) {
  if (!podeEnviar.value || tirando.value) return
  if (!window.confirm(perguntaTirarArquivo(a))) return
  tirando.value = a.id
  erro.value = null
  aviso.value = null
  try {
    const r = (await chamar(`${rota}/${encodeURIComponent(a.id)}`, { method: 'DELETE' })) as { ok?: boolean; mega?: boolean; aviso?: string | null }
    if (lista.value) aplicar({ ...lista.value, arquivos: lista.value.arquivos.filter((x) => x.id !== a.id) })
    if (r?.aviso) aviso.value = r.aviso
  } catch (e: any) {
    erro.value = textoDoErro(e, 'Não foi possível tirar o arquivo. Tente de novo.')
  } finally {
    tirando.value = null
  }
}

function fechar() {
  if (!enviando.value) emit('fechar')
}
function tecla(ev: KeyboardEvent) {
  if (ev.key === 'Escape') fechar()
}
onMounted(() => {
  window.addEventListener('keydown', tecla)
  void carregar()
})
onBeforeUnmount(() => window.removeEventListener('keydown', tecla))
</script>

<template>
  <Teleport to="body">
    <div class="fixed inset-0 z-[80] flex items-center justify-center bg-black/40 p-4" @click.self="fechar">
      <div role="dialog" aria-modal="true" :aria-labelledby="tituloId" class="janela-fotos rounded-lg bg-background shadow-xl" data-janela-fotos>
        <div class="flex items-start justify-between gap-3 border-b px-4 py-3">
          <div class="min-w-0">
            <h3 :id="tituloId" class="text-sm font-semibold" data-titulo-janela>{{ tituloFotos(item) }}</h3>
            <div class="janela-cinza" data-sub-janela>{{ subtituloDoItem(item, departamento) }}</div>
          </div>
          <button
            type="button"
            class="text-muted-foreground hover:text-foreground"
            title="Fechar"
            aria-label="Fechar"
            data-acao="x-janela"
            :disabled="enviando"
            @click="fechar"
          >
            <X class="size-4" />
          </button>
        </div>

        <div class="janela-corpo space-y-3 px-4 py-3">
          <div
            v-if="podeEnviar"
            class="fotos-area"
            :class="{ 'fotos-arrastando': arrastes > 0 }"
            data-area-fotos
            @dragenter.prevent="arrastes++"
            @dragover.prevent
            @dragleave.prevent="arrastes = Math.max(0, arrastes - 1)"
            @drop.prevent="soltar"
          >
            <Upload class="size-4 text-muted-foreground" />
            <span data-texto-arraste>{{ enviando ? 'Enviando…' : TEXTO_ARRASTE }}</span>
            <button
              type="button"
              class="janela-botao janela-principal"
              data-acao="anexar-fotos"
              :disabled="enviando"
              @click="escolher"
            >{{ BOTAO_ANEXAR }}</button>
            <input
              ref="campoArquivos"
              type="file"
              multiple
              :accept="ACEITA_FOTOS"
              class="hidden"
              data-campo-arquivos
              @change="escolhidos"
            />
          </div>

          <div v-if="carregando" class="janela-cinza" data-carregando>Carregando…</div>
          <div v-else-if="!arquivos.length && !erro" class="janela-cinza" data-sem-fotos>{{ SEM_FOTOS }}</div>
          <div v-else-if="arquivos.length" class="fotos-grade" data-grade-fotos>
            <figure v-for="a in arquivos" :key="a.id" class="fotos-item" :data-arquivo="a.id">
              <a
                class="fotos-quadro"
                :href="url(rotaArquivo(item.id, a.id))"
                target="_blank"
                rel="noopener"
                :title="`Abrir ${a.nome}`"
              >
                <span v-if="ehPdf(a)" class="fotos-pdf" data-pdf><FileText class="size-5" />PDF</span>
                <span v-else-if="falhas.includes(a.id)" class="fotos-pdf" data-sem-miniatura>Foto</span>
                <img
                  v-else
                  :src="url(rotaArquivo(item.id, a.id, true))"
                  :alt="a.nome"
                  loading="lazy"
                  data-miniatura
                  @error="falhas = [...falhas, a.id]"
                />
              </a>
              <figcaption class="fotos-legenda">
                <span class="fotos-nome" :title="a.nome" data-nome-arquivo>{{ a.nome }}</span>
                <span class="janela-cinza" data-data-arquivo>{{ textoDataArquivo(a.enviado_em) }}</span>
              </figcaption>
              <button
                v-if="podeEnviar"
                type="button"
                class="fotos-tirar"
                :title="`Tirar ${a.nome}`"
                :aria-label="`Tirar ${a.nome}`"
                :disabled="tirando === a.id"
                data-acao="tirar-arquivo"
                @click="tirar(a)"
              >
                <X class="size-3" />
              </button>
            </figure>
          </div>

          <div v-if="erro" class="janela-erro" role="alert" data-erro-fotos>{{ erro }}</div>
          <div v-if="aviso" class="janela-erro" role="alert" data-aviso-fotos>{{ aviso }}</div>
          <div class="janela-cinza fotos-pasta" data-pasta>{{ textoPasta(lista?.pasta) }}</div>
        </div>

        <div class="flex items-center justify-end gap-2 border-t px-4 py-3">
          <button type="button" class="janela-botao" data-acao="fechar-fotos" :disabled="enviando" @click="fechar">Fechar</button>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.janela-fotos {
  display: flex;
  flex-direction: column;
  width: 100%;
  max-width: 760px;
  max-height: calc(100vh - 32px);
  color: hsl(var(--foreground));
}
.janela-corpo {
  overflow: auto;
}
/* A área tracejada de soltar as fotos, com o botão amarelo. */
.fotos-area {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: center;
  gap: 10px;
  padding: 18px 12px;
  font-size: 12px;
  border: 2px dashed hsl(var(--muted-foreground) / 0.3);
  border-radius: 8px;
}
.fotos-arrastando {
  border-color: hsl(var(--primary));
  background-color: hsl(var(--primary) / 0.08);
}
.fotos-grade {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(132px, 1fr));
  gap: 10px;
}
.fotos-item {
  position: relative;
  min-width: 0;
  margin: 0;
}
.fotos-quadro {
  display: flex;
  align-items: center;
  justify-content: center;
  aspect-ratio: 1 / 1;
  overflow: hidden;
  border: 0.75px solid rgb(229, 231, 235);
  border-radius: 6px;
  background-color: hsl(var(--muted));
}
.fotos-quadro img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.fotos-pdf {
  display: inline-flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  font-size: 13px;
  font-weight: 700;
  color: hsl(var(--muted-foreground));
}
.fotos-legenda {
  display: flex;
  flex-direction: column;
  margin-top: 4px;
  min-width: 0;
}
.fotos-nome {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12px;
}
.fotos-tirar {
  position: absolute;
  top: 4px;
  right: 4px;
  display: grid;
  place-items: center;
  width: 20px;
  height: 20px;
  border-radius: 9999px;
  background-color: hsl(var(--background));
  border: 0.75px solid rgb(229, 231, 235);
  color: hsl(var(--muted-foreground));
}
.fotos-tirar:hover {
  color: hsl(var(--destructive));
}
.fotos-pasta {
  word-break: break-all;
}
.janela-cinza {
  font-size: 12px;
  color: hsl(var(--muted-foreground));
}
.janela-erro {
  font-size: 12px;
  color: hsl(var(--destructive));
}
.janela-botao {
  height: 30px;
  padding: 0 12px;
  font-size: 12px;
  border: 1px solid hsl(var(--border));
  border-radius: 6px;
  background-color: hsl(var(--background));
}
.janela-principal {
  border-color: hsl(var(--primary));
  background-color: hsl(var(--primary));
  color: hsl(var(--primary-foreground));
  font-weight: 600;
}
.janela-botao:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
</style>
