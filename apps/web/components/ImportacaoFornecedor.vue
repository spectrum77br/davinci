<script setup lang="ts">
// M-754 (Prévia 143, 11/12/2026) — Compras: a lista "Fornecedor" do lote (no painel do lote e na
// janela Fechar lote). Vem de Cadastros › Financeiro › Fornecedor pela rota da Compras (GET
// /api/importacao/fornecedores, só id e nome: quem fecha o lote tem a permissão da Compras, não a do
// Financeiro). Botão com o nome (vazio: "Escolher fornecedor"); clicou, abre a caixa de busca e a
// lista A–Z, lida na primeira vez que abre. Escolher manda `escolher` com {id, nome}; Esc ou clicar
// fora fecha sem mudar nada.
// A caixa fica presa à tela (position: fixed), alinhada pela direita do campo e com pelo menos
// 220px: na janela Fechar lote ela não é cortada pela parte que rola e no painel do lote não passa
// da borda direita. Sem espaço embaixo, abre para cima. Rolar a página fecha a caixa (ela não
// acompanharia o campo); mudar o tamanho da janela só a reposiciona.
// M-876 (14/12/2026): na janela Fechar lote o campo é estreito (a largura do Vencimento) e fica à
// esquerda; ali a caixa abre alinhada pela ESQUERDA do campo (`pela-esquerda`), para não passar da
// borda da janela. Sem espaço à direita, ela volta para dentro da tela. O painel do lote não muda.
// M-1103 (Financeiro passo 3, 18/12/2026): os textos dizem "Parceiro" (Fornecedor e Cliente viraram o
// Parceiro); a lista (o servidor, M-1099) traz os parceiros ATIVOS em A–Z e o escolhido, mesmo
// inativo, segue no botão. Nomes internos (data-fornecedor-*, fornecedor_id) não mudam.
// M-1106 (Financeiro passo 3, 18/12/2026): com `empresa`, a mesma peça escolhe a Empresa compradora do lote (no
// painel, acima do Parceiro): a lista é a de GET /api/importacao/empresas (id e apelido, A–Z; quem edita o lote
// tem a permissão da Compras, não a de Empresas), os textos dizem "empresa" e as marcas são data-empresa-* (as do
// Parceiro não se repetem na tela).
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
  /** M-876: a caixa alinhada pela esquerda do campo (na janela Fechar lote). */
  pelaEsquerda?: boolean
  /** M-1106: escolhe a Empresa compradora (GET /api/importacao/empresas), não o Parceiro. */
  empresa?: boolean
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
const botao = ref<HTMLElement | null>(null)
const caixa = ref<HTMLElement | null>(null)
const campoBusca = ref<HTMLInputElement | null>(null)
const posicao = ref<Record<string, string>>({})
// A caixa: pelo menos 220px de largura, ~280px de altura (busca + 220px de lista), 8px de folga.
const LARGURA = 220
const ALTURA = 280
const FOLGA = 8

// M-1106: os textos e a rota de cada uso (Parceiro, o de sempre; Empresa compradora).
const T = computed(() => props.empresa
  ? {
      rota: '/api/importacao/empresas', vazio: 'Escolher empresa', rotulo: 'Empresa compradora', buscar: 'Buscar empresa',
      erro: 'Não foi possível ler as empresas. Tente de novo.', nenhum: 'Nenhuma empresa cadastrada. Cadastre em Cadastros › Empresas.',
      semBusca: 'Nenhuma empresa com', acao: 'abrir-empresas', marca: 'data-empresa-lista', marcaNome: 'data-empresa-nome',
    }
  : {
      rota: '/api/importacao/fornecedores', vazio: VAZIO_FORNECEDOR, rotulo: 'Parceiro', buscar: 'Buscar parceiro',
      erro: 'Não foi possível ler os parceiros. Tente de novo.', nenhum: 'Nenhum parceiro ativo. Cadastre em Cadastros › Financeiro › Parceiro.',
      semBusca: 'Nenhum parceiro com', acao: 'abrir-fornecedores', marca: 'data-fornecedor-lista', marcaNome: 'data-fornecedor-nome',
    })
const visiveis = computed(() => filtrarFornecedores(lista.value ?? [], busca.value))
const texto = computed(() => (props.valor ? props.nome || '—' : T.value.vazio))

async function carregar() {
  if (carregando.value) return
  carregando.value = true
  erro.value = ''
  try {
    const r = (await chamar(T.value.rota)) as (Fornecedor & { apelido?: string | null })[]
    lista.value = Array.isArray(r) ? r.map((f) => ({ id: String(f.id), nome: String(f.nome ?? f.apelido ?? '') })) : []
  } catch (e: any) {
    lista.value = null
    erro.value = mensagemDoServidor(e, T.value.erro)
  } finally {
    carregando.value = false
  }
}

function posicionar() {
  const r = botao.value?.getBoundingClientRect()
  if (!r) return
  const largura = Math.max(r.width, LARGURA)
  const alvo = props.pelaEsquerda ? r.left : r.right - largura
  const esquerda = Math.max(FOLGA, Math.min(alvo, window.innerWidth - largura - FOLGA))
  const embaixo = window.innerHeight - r.bottom
  const base = { left: `${Math.round(esquerda)}px`, width: `${Math.round(largura)}px` }
  posicao.value = embaixo < ALTURA && r.top > embaixo
    ? { ...base, bottom: `${Math.round(window.innerHeight - r.top + 4)}px` }
    : { ...base, top: `${Math.round(r.bottom + 4)}px` }
}
function foraDaLista(ev: MouseEvent) {
  if (raiz.value && !raiz.value.contains(ev.target as Node)) fechar()
}
// Rolar a lista de dentro não fecha; rolar o resto (a janela, o painel, a página) fecha.
function aoRolar(ev: Event) {
  if (caixa.value && ev.target instanceof Node && caixa.value.contains(ev.target)) return
  fechar()
}
function escutar(sim: boolean) {
  const muda = sim ? 'addEventListener' : 'removeEventListener'
  document[muda]('mousedown', foraDaLista as EventListener, true)
  document[muda]('scroll', aoRolar, true)
  window[muda]('resize', posicionar)
}
function fechar() {
  aberto.value = false
  busca.value = ''
  escutar(false)
}
async function abrir() {
  if (props.desligado) return
  if (aberto.value) return fechar()
  posicionar()
  aberto.value = true
  escutar(true)
  if (lista.value === null) void carregar()
  await nextTick()
  campoBusca.value?.focus({ preventScroll: true })
}
function escolher(f: Fornecedor) {
  fechar()
  if (f.id !== props.valor) emit('escolher', f)
}
// Esc fecha só a lista (não a janela de baixo); Enter na busca escolhe o primeiro da lista (Enter
// numa opção, chegando nela pelo Tab, escolhe ela mesma: o clique do botão).
function tecla(ev: KeyboardEvent) {
  if (ev.key === 'Escape') {
    ev.stopPropagation()
    fechar()
  } else if (ev.key === 'Enter' && ev.target === campoBusca.value) {
    ev.preventDefault()
    const primeiro = visiveis.value[0]
    if (primeiro) escolher(primeiro)
  }
}
onBeforeUnmount(() => escutar(false))
</script>

<template>
  <div ref="raiz" class="forn-raiz" v-bind="{ [T.marca]: '' }">
    <button
      ref="botao"
      type="button"
      class="forn-botao rounded border"
      :class="[compacto ? 'forn-compacto' : 'h-8', valor ? '' : 'text-muted-foreground']"
      :disabled="desligado"
      :aria-expanded="aberto"
      :aria-label="rotulo || T.rotulo"
      :data-acao="T.acao"
      @click="abrir"
    >
      <span class="forn-nome" v-bind="{ [T.marcaNome]: '' }">{{ texto }}</span>
      <ChevronDown class="size-3.5 shrink-0 opacity-60" />
    </button>
    <div
      v-if="aberto"
      ref="caixa"
      class="forn-caixa"
      :style="posicao"
      role="listbox"
      data-fornecedor-caixa
      @keydown="tecla"
    >
      <input
        ref="campoBusca"
        v-model="busca"
        type="text"
        class="forn-busca h-8 rounded border"
        :placeholder="`${T.buscar}…`"
        autocomplete="off"
        :aria-label="T.buscar"
        data-campo="busca-fornecedor"
      />
      <div v-if="carregando" class="forn-aviso" data-fornecedor-carregando>Carregando…</div>
      <div v-else-if="erro" class="forn-aviso forn-erro" role="alert" data-fornecedor-erro>{{ erro }}</div>
      <div v-else-if="lista && !lista.length" class="forn-aviso" data-fornecedor-vazio>
        {{ T.nenhum }}
      </div>
      <div v-else-if="!visiveis.length" class="forn-aviso" data-fornecedor-nenhum>{{ T.semBusca }} "{{ busca.trim() }}".</div>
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
/* Presa à tela: lugar e largura vêm de posicionar() (no :style). Acima da janela (z 80). */
.forn-caixa {
  position: fixed;
  z-index: 90;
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
