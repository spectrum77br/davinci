<script setup lang="ts">
// Cadastros › Pedidos › Situação (M-692, Harry 10/12/2026, pedido do dono na Prévia 129): as situações
// ativas dos pedidos (hoje 13), em A–Z, numa coluna só, Nome, à esquerda. SÓ PARA VER (decisão do dono):
// enquanto os pedidos vêm de fora, situação criada, renomeada ou apagada só no DaVinci não existiria lá.
// Por isso não há + Incluir, janela de editar (clicar na linha não abre nada) nem lixeira, e esta tela
// não chama nenhuma rota que grava.
// Não é tabela nova: é a lista de `situacao_bling` (models/situacao_bling.py) que já serve de escolha
// em Pedidos › Transições, lida pela mesma rota de lá: GET /api/pedido-transicoes/situacoes (as ativas,
// em A–Z; routers/pedido_transicoes.py). Quem vê: a permissão das vizinhas, `cadastro_produtos` (view).
// O espelho diário continua em services/bling_situacoes_sync.py; o Atualizar só busca a lista de novo.
// O topo é o de Cadastros (components/CadastrosTopo.vue), com as três fileiras (grupo Pedidos aberto).
// Barra: Layout (filtro por Nome, com Marcar todas · Limpar; filtro ligado = botão cheio na cor do
// tema) | Excel (todas as situações ativas, .csv do molde) | Atualizar (cheio na cor do tema) e, à
// direita, a peça da M-550 só com "Selecionar todos" e "13 situações · 0 selecionadas" (× limpa), sem
// lixeira. Na frente de cada linha, a caixinha de seleção; sem coluna Ações. Tabela no padrão do tema
// (.tabela-padrao, como Vendas): cabeçalho numa linha, sem maiúsculas; sem listras, só o traço entre
// as linhas. A moldura rola por dentro a partir de 1024px (três fileiras: 100vh − 340px).
import { computed, ref } from 'vue'
import { AlertCircle, ChevronDown, Download, RefreshCw } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { useSelecaoLote } from '~/composables/useSelecaoLote'
import { isoToday } from '~/lib/date'

definePageMeta({
  path: '/cadastros/pedidos-situacao',
  middleware: ['permission'],
  permission: { resource: 'cadastro_produtos', action: 'view' },
})

// A ajuda da tela (o "?" do topo).
useAjuda({
  titulo: 'Cadastros',
  conteudo: [
    {
      titulo: 'Como ler a tabela',
      itens: [
        { termo: 'Situação', texto: 'as situações ativas dos pedidos, em ordem alfabética. São as mesmas da escolha de origem e destino em Pedidos › Transições.' },
        { termo: 'Só para ver', texto: 'aqui não se inclui, edita nem exclui situação: clicar na linha não abre nada.' },
      ],
    },
    {
      titulo: 'Barra de botões',
      itens: [
        { termo: 'Layout', texto: 'filtra as linhas pelo Nome (Marcar todas · Limpar). Com filtro ligado, o botão fica cheio.' },
        { termo: 'Excel', texto: 'baixa todas as situações ativas.' },
        { termo: 'Atualizar', texto: 'busca a lista de novo (e limpa a seleção).' },
        { termo: 'Selecionar todos', texto: 'marca as situações que estão na tela (as do filtro de agora). Trocar o filtro limpa a seleção.' },
      ],
    },
  ],
})

type Situacao = { id: number; nome: string }
const ROTA = '/api/pedido-transicoes/situacoes'

const { api } = useApi()
const situacoes = ref<Situacao[]>([])
// `lido` = a última leitura deu certo.
const lido = ref(false)
const carregando = ref(false)
const erro = ref<string | null>(null)

// A–Z em português, sem olhar acento nem maiúscula (como o servidor).
const az = (a: string, b: string) => a.localeCompare(b, 'pt-BR', { sensitivity: 'base' })

// A frase do servidor (detail.message); a falta de permissão, em frase de gente; senão, o código.
function msgErro(e: any): string {
  const d = e?.data?.detail
  if (typeof d === 'string') return d
  if (d?.code === 'forbidden') return 'Você não tem permissão para esta tela.'
  return d?.message || d?.mensagem || d?.code || e?.message || 'erro'
}

async function carregar() {
  carregando.value = true
  erro.value = null
  try {
    const r = await api<{ situacoes: Situacao[] }>(ROTA)
    situacoes.value = (Array.isArray(r?.situacoes) ? r.situacoes : [])
      .map((s) => ({ id: Number(s.id), nome: String(s.nome ?? '') }))
      .sort((a, b) => az(a.nome, b.nome) || a.id - b.id)
    lido.value = true
  } catch (e: any) {
    lido.value = false
    erro.value = msgErro(e)
  } finally {
    carregando.value = false
  }
}

// ── Layout ▾: o filtro por Nome ───────────────────────────────────────
// Guarda as desmarcadas (tudo marcado = sem filtro; situação nova entra marcada). Vale só para a
// tela (não grava); o Atualizar mantém o que está marcado.
const desmarcadas = ref<string[]>([])
const opcoesNome = computed(() => [...new Set(situacoes.value.map((s) => s.nome))].sort(az))
const marcado = (nome: string) => !desmarcadas.value.includes(nome)
function alternarNome(nome: string, marcar: boolean) {
  const resto = desmarcadas.value.filter((n) => n !== nome)
  desmarcadas.value = marcar ? resto : [...resto, nome]
}
function marcarNomes(marcar: boolean) {
  desmarcadas.value = marcar ? [] : [...opcoesNome.value]
}
const filtroLigado = computed(() => opcoesNome.value.some((n) => !marcado(n)))
// As linhas da tela: as do filtro de agora, em A–Z.
const visiveis = computed(() => situacoes.value.filter((s) => marcado(s.nome)))

// ── Seleção (a peça da M-550, sem ação nenhuma) ───────────────────────
// Só "Selecionar todos" e o contador "13 situações · 0 selecionadas": sem lixeira nem botões extras
// (nada aqui grava). Trocar o filtro limpa a seleção; o Atualizar também.
const selecao = useSelecaoLote<Situacao>({
  itens: visiveis,
  idDe: (s) => s.id,
  nomeDe: (s) => s.nome,
  singular: 'situação',
  plural: 'situações',
  genero: 'a',
  limparAo: [() => desmarcadas.value.join('\n')],
  podeMarcar: true,
})
function atualizar() {
  selecao.limpar()
  return carregar()
}

// ── Excel ─────────────────────────────────────────────────────────────
// Todas as situações ativas (com ou sem filtro), em A–Z, no mesmo .csv do Excel das outras abas de
// Cadastros: vírgula, tudo entre aspas e o BOM para o Excel abrir os acentos certos. O nome do arquivo
// vem da chave da aba (pedidos-situacao), não do nome mostrado.
function baixarExcel() {
  if (!situacoes.value.length) return
  const linhasCsv = [['Nome'], ...situacoes.value.map((s) => [s.nome])]
  const csv = linhasCsv.map((r) => r.map((v) => `"${String(v).replace(/"/g, '""')}"`).join(',')).join('\n')
  const blob = new Blob(['\uFEFF' + csv], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `cadastros-pedidos-situacao-${isoToday()}.csv`
  a.click()
  URL.revokeObjectURL(url)
}

await carregar()
</script>

<template>
  <div class="space-y-4 lg:-mb-[3px]">
    <!-- O topo de Cadastros: o título, as três fileiras (Cadastros › Pedidos › Situação) e a barra. -->
    <CadastrosTopo>
      <CadastrosSubAbas />
      <!-- Layout | Excel | Atualizar (btn btn-sm h-7 py-0: 12px, peso 500, 28px), da esquerda; o menu do
           Layout abre alinhado à esquerda do botão, sem sair da tela. Sem + Incluir. À direita, a peça
           da M-550 (Selecionar todos | contador), terminando na borda da tabela (48rem). -->
      <template #barra>
        <PopoverRoot>
          <PopoverTrigger as-child>
            <button
              type="button"
              class="btn btn-sm h-7 py-0"
              :class="{ 'border-primary bg-primary text-primary-foreground hover:bg-primary/90 hover:text-primary-foreground': filtroLigado }"
              :title="filtroLigado ? 'Filtrar as linhas pelo Nome (há filtro ligado)' : 'Filtrar as linhas pelo Nome'"
              data-acao="layout"
            >
              Layout
              <ChevronDown class="h-3 w-3 ml-1" />
            </button>
          </PopoverTrigger>
          <PopoverPortal>
            <PopoverContent
              side="bottom"
              align="start"
              :side-offset="4"
              :collision-padding="8"
              data-menu-layout
              class="z-[70] max-w-[calc(100vw-16px)] max-h-[var(--reka-popover-content-available-height)] overflow-y-auto rounded-md border bg-background p-2 shadow-lg"
            >
              <div class="w-64 min-w-0" data-filtro="nome">
                <div class="px-1 pb-1 text-[11px] font-semibold">Nome</div>
                <div class="flex items-center gap-2 px-1 pb-1 text-[11px]">
                  <button type="button" class="text-primary hover:underline" data-acao="nome-marcar-todas" @click="marcarNomes(true)">Marcar todas</button>
                  <span class="text-muted-foreground">·</span>
                  <button type="button" class="text-primary hover:underline" data-acao="nome-limpar" @click="marcarNomes(false)">Limpar</button>
                </div>
                <div class="max-h-60 overflow-y-auto border-t pt-1">
                  <label
                    v-for="n in opcoesNome"
                    :key="n"
                    class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-xs font-normal hover:bg-muted/50"
                    :title="n"
                  >
                    <input
                      type="checkbox"
                      class="size-4 shrink-0 accent-primary"
                      :checked="marcado(n)"
                      :data-valor="n"
                      @change="alternarNome(n, ($event.target as HTMLInputElement).checked)"
                    />
                    <span class="truncate">{{ n }}</span>
                  </label>
                </div>
              </div>
            </PopoverContent>
          </PopoverPortal>
        </PopoverRoot>
        <button
          type="button"
          class="btn btn-sm h-7 py-0"
          :disabled="!situacoes.length"
          title="Baixar todas as informações desta tabela"
          data-acao="excel"
          @click="baixarExcel"
        >
          <Download class="h-4 w-4 mr-1" /> Excel
        </button>
        <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="carregando" data-acao="atualizar" @click="atualizar">
          <RefreshCw class="size-4 mr-1" :class="{ 'animate-spin': carregando }" /> Atualizar
        </button>
        <SelecaoLoteBarra :selecao="selecao" class="mr-[max(0px,calc(100%_-_48rem))]" />
      </template>
    </CadastrosTopo>

    <div v-if="erro" class="max-w-3xl rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive flex items-center gap-2" role="alert">
      <AlertCircle class="h-4 w-4 shrink-0" /> {{ erro }}
    </div>

    <!-- Tabela no padrão do tema (.tabela-padrao), uma moldura só, de 48rem. A partir de 1024px rola por
         dentro, com o cabeçalho preso (três fileiras de abas: 340px). Na frente, a caixinha de seleção
         (32px, cabeçalho vazio); depois o Nome, à esquerda, numa linha. A linha não abre nada. -->
    <div class="rounded border-[0.75px] overflow-x-auto lg:overflow-auto lg:max-h-[max(240px,calc(100vh-340px))] max-w-3xl" data-tabela-situacoes>
      <table class="tabela-padrao w-full border-collapse">
        <colgroup>
          <col class="w-8" data-coluna="selecao" />
          <col data-coluna="nome" />
        </colgroup>
        <thead class="sticky top-0 z-10">
          <tr>
            <th class="h-[34px] w-8 px-2 py-[5px]" aria-label="Seleção" data-coluna="selecao"></th>
            <th class="h-[34px] whitespace-nowrap px-2 py-[5px] text-left" data-coluna="nome">Nome</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!visiveis.length">
            <td colspan="2" class="py-6 text-center text-muted-foreground">
              {{ carregando ? 'Carregando...' : lido && !situacoes.length ? 'Nenhuma situação ativa' : 'Nenhuma linha' }}
            </td>
          </tr>
          <tr v-for="s in visiveis" :key="s.id" :data-linha="s.id">
            <td class="h-[34px] w-8 px-2 py-0 text-center" data-coluna="selecao">
              <SelecaoLoteCaixa :selecao="selecao" :item="s" />
            </td>
            <td class="h-[34px] whitespace-nowrap px-2 py-0 text-left" data-celula="nome">{{ s.nome }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
