<script setup lang="ts">
import { computed, onActivated, onMounted, ref } from 'vue'
import { FileUp, Loader2, Trash2, Upload } from 'lucide-vue-next'

const { api } = useApi()
const rotuloEquipe = (nomes: string[]) => `Equipe ${nomes.map((n) => n.replace(/^Equipe /, '')).join(', ')}`

type NfAttempt = { store: string; success: boolean; error: string | null; shipping_id: string | null }
type NfResult = {
  filename: string
  success: boolean
  order_id?: string | null
  store_name?: string | null
  shipping_id?: string | null
  error?: string | null
  attempts_details?: NfAttempt[]
}
const nfFiles = ref<File[]>([])
const nfStores = ref<string[]>([])
const nfSelectedStores = ref<Set<string>>(new Set())
const nfProcessing = ref(false)
const nfCurrentFile = ref<string | null>(null)
const nfResults = ref<NfResult[]>([])
// Equipe de vendas (30/10/2026): quem é de uma equipe só recebe da API as
// lojas ML dela (e o envio recusa loja de fora). Vazio = sem cerca de equipe.
const nfEquipeNomes = ref<string[]>([])

const nfSuccessCount = computed(() => nfResults.value.filter((r) => r.success).length)
const nfFailCount = computed(() => nfResults.value.filter((r) => !r.success).length)

let loadingStores = false
async function loadNfStores() {
  if (loadingStores) return
  loadingStores = true
  try {
    const r = await api<{
      stores: string[]
      equipe?: { numeros: number[]; nomes: string[] } | null
    }>('/api/nf/stores')
    // Pré-seleciona só o que a API devolveu (para a equipe, só as lojas dela).
    nfStores.value = [...new Set(r.stores || [])]
    nfSelectedStores.value = new Set(nfStores.value)
    nfEquipeNomes.value = r.equipe?.nomes || []
  } catch (e: any) {
    console.error('Falha lojas NF:', e)
  } finally {
    loadingStores = false
  }
}
// 403 `loja_de_outra_equipe`: o servidor recusou ANTES de chamar o ML.
function nfErroEquipe(lojas: string[] | undefined): string {
  return `Não enviado: conta(s) de outra equipe na seleção (${(lojas || []).join(', ')}). `
    + 'A lista de contas foi atualizada; confira e envie de novo.'
}
function onNfFileChange(ev: Event) {
  const inp = ev.target as HTMLInputElement
  if (!inp.files) return
  const next = Array.from(inp.files)
  nfFiles.value = [
    ...nfFiles.value,
    ...next.filter((nf) =>
      !nfFiles.value.some((f) => f.name === nf.name && f.size === nf.size),
    ),
  ]
  inp.value = ''
}
function removeNfFile(idx: number) {
  nfFiles.value.splice(idx, 1)
}
function clearNfAll() {
  nfFiles.value = []
  nfResults.value = []
  nfCurrentFile.value = null
}
function toggleNfStore(name: string) {
  const s = new Set(nfSelectedStores.value)
  if (s.has(name)) s.delete(name); else s.add(name)
  nfSelectedStores.value = s
}
async function processNfFiles() {
  if (!nfFiles.value.length || !nfSelectedStores.value.size) return
  nfProcessing.value = true
  nfResults.value = []
  // Loja de outra equipe na seleção: a seleção é a mesma pra todos os
  // arquivos, então os seguintes nem vão ao servidor (mesma recusa).
  let barradoEquipe: string | null = null
  for (const file of nfFiles.value) {
    if (barradoEquipe) {
      nfResults.value.push({ filename: file.name, success: false, error: barradoEquipe, attempts_details: [] })
      continue
    }
    nfCurrentFile.value = file.name
    const fd = new FormData()
    fd.append('file', file)
    for (const s of nfSelectedStores.value) fd.append('selected_stores', s)
    try {
      const r = await api<Omit<NfResult, 'filename'>>('/api/nf/upload', { method: 'POST', body: fd })
      nfResults.value.push({ filename: file.name, ...r })
    } catch (e: any) {
      const det = e?.data?.detail
      if (det?.code === 'loja_de_outra_equipe') barradoEquipe = nfErroEquipe(det.lojas)
      nfResults.value.push({
        filename: file.name,
        success: false,
        error: barradoEquipe || det?.code || e?.message || 'erro',
        attempts_details: [],
      })
    }
  }
  nfCurrentFile.value = null
  nfProcessing.value = false
  // A lista estava velha (a equipe ou a loja mudou): busca a da equipe de novo.
  if (barradoEquipe) void loadNfStores()
}

// Ao voltar para a aba, preserva a seleção atual e tenta carregar novamente se a lista estiver vazia.
function loadStoresIfEmpty() {
  if (!nfStores.value.length) void loadNfStores()
}
onMounted(loadStoresIfEmpty)
onActivated(loadStoresIfEmpty)
</script>

<template>
  <div class="space-y-4">
    <!-- Stores picker -->
    <section class="border rounded-md p-3 space-y-2">
      <div class="flex items-center justify-between">
        <h3 class="font-semibold text-sm">Contas ML alvo</h3>
        <span class="text-xs text-muted-foreground">
          {{ nfSelectedStores.size }} de {{ nfStores.length }} selecionada(s)
        </span>
      </div>
      <!-- Equipe de vendas (30/10/2026): a lista vem cercada pelas lojas da equipe. -->
      <p v-if="nfEquipeNomes.length" class="text-xs text-muted-foreground">
        {{ rotuloEquipe(nfEquipeNomes) }}: aqui aparecem só as contas ML da sua equipe.
      </p>
      <div v-if="!nfStores.length" class="text-xs text-muted-foreground">
        {{ nfEquipeNomes.length ? 'Nenhuma conta ML ativa da sua equipe.' : 'Nenhuma integração ML ativa encontrada.' }}
      </div>
      <div v-else class="flex flex-wrap gap-1.5">
        <button
          v-for="s in nfStores"
          :key="s"
          type="button"
          class="rounded-full border px-2.5 py-1 text-xs transition-colors"
          :class="nfSelectedStores.has(s) ? 'bg-primary text-primary-foreground border-primary' : 'border-muted-foreground/40 hover:bg-muted'"
          @click="toggleNfStore(s)"
        >
          {{ s }}
        </button>
      </div>
    </section>

    <!-- File picker -->
    <section class="border rounded-md p-3 space-y-2">
      <div class="flex flex-wrap items-center gap-2">
        <label class="inline-flex items-center gap-1.5 rounded-md border px-3 py-1.5 text-sm cursor-pointer hover:bg-muted">
          <FileUp class="size-3.5" /> Selecionar XMLs
          <input type="file" accept=".xml" multiple class="hidden" @change="onNfFileChange" />
        </label>
        <span class="text-xs text-muted-foreground">{{ nfFiles.length }} arquivo(s)</span>
        <button
          v-if="nfFiles.length"
          class="ml-auto inline-flex items-center gap-1 rounded-md border border-destructive text-destructive px-2.5 py-1 text-xs hover:bg-destructive/10"
          @click="clearNfAll"
        >
          <Trash2 class="size-3" /> Limpar
        </button>
        <button
          class="inline-flex items-center gap-1.5 rounded-md bg-primary text-primary-foreground px-3 py-1.5 text-sm hover:opacity-90 disabled:opacity-50"
          :disabled="nfProcessing || !nfFiles.length || !nfSelectedStores.size"
          @click="processNfFiles"
        >
          <Loader2 v-if="nfProcessing" class="size-3.5 animate-spin" />
          <Upload v-else class="size-3.5" />
          {{ nfProcessing ? 'Enviando…' : `Enviar (${nfFiles.length})` }}
        </button>
      </div>
      <ul v-if="nfFiles.length" class="text-xs space-y-1 border-t pt-2">
        <li v-for="(f, idx) in nfFiles" :key="idx" class="flex items-center gap-2">
          <FileUp class="size-3 text-muted-foreground shrink-0" />
          <span class="truncate flex-1">{{ f.name }}</span>
          <span class="text-muted-foreground">{{ (f.size / 1024).toFixed(0) }} KiB</span>
          <button v-if="!nfProcessing" class="text-muted-foreground hover:text-destructive" @click="removeNfFile(idx)">
            <Trash2 class="size-3" />
          </button>
        </li>
      </ul>
    </section>

    <div
      v-if="nfProcessing && nfCurrentFile"
      class="rounded border bg-muted/20 px-3 py-2 text-sm flex items-center gap-2"
    >
      <Loader2 class="size-3 animate-spin" />
      Processando: <strong>{{ nfCurrentFile }}</strong>
      ({{ nfResults.length + 1 }} de {{ nfFiles.length }})
    </div>

    <!-- Results -->
    <section v-if="nfResults.length" class="space-y-2">
      <div class="flex items-center gap-3 text-sm">
        <h3 class="font-semibold">Resultados</h3>
        <span class="text-emerald-700">✓ {{ nfSuccessCount }}</span>
        <span class="text-red-700">✕ {{ nfFailCount }}</span>
      </div>
      <div class="border rounded-md divide-y">
        <div
          v-for="(r, idx) in nfResults"
          :key="idx"
          class="p-3 text-xs"
          :class="r.success ? 'bg-emerald-50/40' : 'bg-red-50/40'"
        >
          <div class="flex items-center gap-2 flex-wrap">
            <span v-if="r.success" class="text-emerald-700 font-bold">✓</span>
            <span v-else class="text-red-700 font-bold">✕</span>
            <strong class="truncate">{{ r.filename }}</strong>
            <span v-if="r.order_id" class="text-muted-foreground font-mono">pedido {{ r.order_id }}</span>
            <span v-if="r.success" class="ml-auto text-emerald-800">→ {{ r.store_name }}</span>
            <span v-else class="ml-auto text-red-700">{{ r.error || 'falha' }}</span>
          </div>
          <details v-if="r.attempts_details && r.attempts_details.length" class="mt-1.5">
            <summary class="cursor-pointer text-[10px] text-muted-foreground hover:text-foreground">
              {{ r.attempts_details.length }} tentativa(s)
            </summary>
            <ul class="mt-1 pl-4 space-y-0.5 text-[11px]">
              <li v-for="(a, i) in r.attempts_details" :key="i" class="flex items-center gap-2">
                <span v-if="a.success" class="text-emerald-700">✓</span>
                <span v-else class="text-red-700">✕</span>
                <span class="font-medium">{{ a.store }}</span>
                <span v-if="a.shipping_id" class="text-muted-foreground">ship={{ a.shipping_id }}</span>
                <span v-if="!a.success" class="text-muted-foreground italic">{{ a.error }}</span>
              </li>
            </ul>
          </details>
        </div>
      </div>
    </section>
  </div>
</template>
