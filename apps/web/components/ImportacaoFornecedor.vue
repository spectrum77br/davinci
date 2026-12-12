<script setup lang="ts">
// M-754 (Prévia 143, 11/12/2026) — Compras: a lista "Fornecedor" do lote (no painel do lote e na
// janela Fechar lote). Vem de Cadastros › Financeiro › Fornecedor pela rota da Compras (GET
// /api/importacao/fornecedores, só id e nome: quem fecha o lote tem a permissão da Compras, não a do
// Financeiro). Botão com o nome (vazio: "Escolher fornecedor"); clicou, abre a caixa de busca e a
// lista A–Z, lida na primeira vez que abre. Escolher manda `escolher` com {id, nome}; Esc ou clicar
// fora fecha sem mudar nada.
import { computed, nextTick, onBeforeUnmount, ref } from 'vue'
import { ChevronDown } from 'lucide-vue-next'
import {
  VAZIO_FORNECEDOR, filtrarFornecedores, mensagemDoServidor, type Fornecedor,
} from '~/lib/importacaoPagamento'

const props = defineProps<{
  /** O id escolhido (null = nenhum). */
  valor: string | null
  /** O nome do escolhido (o lote já traz; a lista é lida só ao abrir). */
  nome: string | null
  api?: (path: string, opts?: any) => Promise<any>
  desligado?: boolean
  /** Rótulo para quem usa leitor de tela. */
  rotulo?: string
  /** No painel do lote: da altura dos outros campos (24px); na janela, h-8. */
  compacto?: boolean
}>()
const emit = defineEmits<{ escolher: [fornecedor: Fornecedor] }>()

const { api: apiPadrao } = useApi()
const chamar = (path: string, opts?: any): Promise<any> => (props.api ?? apiPadrao)(path, opts)

const aberto = ref(false)
const busca = ref('')
const lista = ref<Fornecedor[] | null>(null)
const carregando = ref(false)
const erro = ref('')
const raiz = ref<HTMLElement | null>(null)
const campoBusca = ref<HTMLInputElement | null>(null)

const visiveis = computed(() => filtrarFornecedores(lista.value ?? [], busca.value))
const texto = computed(() => (props.valor ? props.nome || '—' : VAZIO_FORNECEDOR))

async function carregar() {
  if (carregando.value) return
  carregando.value = true
  erro.value = ''
  try {
    const r = (await chamar('/api/importacao/fornecedores')) as Fornecedor[]
    lista.value = Array.isArray(r) ? r.map((f) => ({ id: String(f.id), nome: String(f.nome ?? '') })) : []
  } catch (e: any) {
    lista.value = null
    erro.value = mensagemDoServidor(e, 'Não foi possível ler os fornecedores. Tente de novo.')
  } finally {
    carregando.value = false
  }
}

function foraDaLista(ev: MouseEvent) {
  if (raiz.value && !raiz.value.contains(ev.target as Node)) fechar()
}
function fechar() {
  aberto.value = false
  busca.value = ''
  document.removeEventListener('mousedown', foraDaLista, true)
}
async function abrir() {
  if (props.desligado) return
  if (aberto.value) return fechar()
  aberto.value = true
  document.addEventListener('mousedown', foraDaLista, true)
  if (lista.value === null) void carregar()
  await nextTick()
  campoBusca.value?.focus()
}
function escolher(f: Fornecedor) {
  fechar()
  if (f.id !== props.valor) emit('escolher', f)
}
// Esc fecha só a lista (não a janela de baixo); Enter escolhe o primeiro da busca.
function tecla(ev: KeyboardEvent) {
  if (ev.key === 'Escape') {
    ev.stopPropagation()
    fechar()
  } else if (ev.key === 'Enter') {
    ev.preventDefault()
    const primeiro = visiveis.value[0]
    if (primeiro) escolher(primeiro)
  }
}
onBeforeUnmount(() => document.removeEventListener('mousedown', foraDaLista, true))
</script>

<template>
  <div ref="raiz" class="forn-raiz" data-fornecedor-lista>
    <button
      type="button"
      class="forn-botao rounded border"
      :class="[compacto ? 'forn-compacto' : 'h-8', valor ? '' : 'text-muted-foreground']"
      :disabled="desligado"
      :aria-expanded="aberto"
      :aria-label="rotulo || 'Fornecedor'"
      data-acao="abrir-fornecedores"
      @click="abrir"
    >
      <span class="forn-nome" data-fornecedor-nome>{{ texto }}</span>
      <ChevronDown class="size-3.5 shrink-0 opacity-60" />
    </button>
    <div v-if="aberto" class="forn-caixa" role="listbox" data-fornecedor-caixa @keydown="tecla">
      <input
        ref="campoBusca"
        v-model="busca"
        type="text"
        class="forn-busca h-8 rounded border"
        placeholder="Buscar fornecedor…"
        autocomplete="off"
        aria-label="Buscar fornecedor"
        data-campo="busca-fornecedor"
      />
      <div v-if="carregando" class="forn-aviso" data-fornecedor-carregando>Carregando…</div>
      <div v-else-if="erro" class="forn-aviso forn-erro" role="alert" data-fornecedor-erro>{{ erro }}</div>
      <div v-else-if="lista && !lista.length" class="forn-aviso" data-fornecedor-vazio>
        Nenhum fornecedor cadastrado. Cadastre em Cadastros › Financeiro › Fornecedor.
      </div>
      <div v-else-if="!visiveis.length" class="forn-aviso" data-fornecedor-nenhum>Nenhum fornecedor com "{{ busca.trim() }}".</div>
      <ul v-else class="forn-opcoes">
        <li v-for="f in visiveis" :key="f.id">
          <button
            type="button"
            role="option"
            class="forn-opcao"
            :class="f.id === valor ? 'forn-escolhido' : ''"
            :aria-selected="f.id === valor"
            :data-fornecedor="f.id"
            @click="escolher(f)"
          >{{ f.nome }}</button>
        </li>
      </ul>
    </div>
  </div>
</template>

<style scoped>
.forn-raiz {
  position: relative;
  min-width: 0;
  width: 100%;
}
.forn-botao {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  width: 100%;
  min-width: 0;
  padding: 0 8px;
  font-size: 12px;
  text-align: left;
  background-color: hsl(var(--background));
}
.forn-compacto {
  height: 24px;
  padding: 0 6px;
  border-width: 0.75px;
  border-color: rgb(229, 231, 235);
  border-radius: 4px;
}
.forn-botao:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}
.forn-botao:focus-visible {
  outline: 1px solid hsl(var(--primary));
  border-color: hsl(var(--primary));
}
.forn-nome {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.forn-caixa {
  position: absolute;
  top: calc(100% + 4px);
  left: 0;
  right: 0;
  z-index: 90;
  min-width: 220px;
  padding: 6px;
  border: 1px solid hsl(var(--border));
  border-radius: 6px;
  background-color: hsl(var(--background));
  box-shadow: 0 10px 25px -5px rgb(0 0 0 / 0.2);
}
.forn-busca {
  width: 100%;
  padding: 0 8px;
  font-size: 12px;
  background-color: hsl(var(--background));
}
.forn-busca:focus {
  outline: 1px solid hsl(var(--primary));
  border-color: hsl(var(--primary));
}
.forn-opcoes {
  max-height: 220px;
  margin-top: 4px;
  overflow-y: auto;
}
.forn-opcao {
  display: block;
  width: 100%;
  padding: 6px 8px;
  border-radius: 4px;
  font-size: 12px;
  text-align: left;
}
.forn-opcao:hover {
  background-color: hsl(var(--muted));
}
.forn-escolhido {
  font-weight: 600;
}
.forn-aviso {
  padding: 8px 4px 4px;
  font-size: 12px;
  color: hsl(var(--muted-foreground));
}
.forn-erro {
  color: hsl(var(--destructive));
}
</style>
