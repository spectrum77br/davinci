<script setup lang="ts">
// Cadastros › Pedidos › Reembolso (M-746, Prévia 142, Parte A, 11/12/2026; pedido do dono: "crie em
// cadastro. Pedidos. Uma subaba reembolso […] Logística, cliente, manutenção, extraviado e sucata"):
// os tipos de reembolso, em A–Z, numa coluna só, Nome, à esquerda. É a fonte do campo "Tipo do
// reembolso" e do filtro Tipo de reembolso da subaba Pedidos › Reembolsos.
// A tela é igual à vizinha Situação (pages/cadastro-pedidos-situacao.vue): SÓ PARA VER — sem
// + Incluir, janela de editar (clicar na linha não abre nada) nem lixeira; não chama rota que grava.
// Lê GET /api/reembolso-tipos (routers/reembolso_tipos.py; tabela `reembolso_tipos`, que nasce com
// os 5 tipos do dono). Quem vê: a permissão das vizinhas, `cadastro_produtos` (view).
// O topo é o de Cadastros (components/CadastrosTopo.vue), com as três fileiras (grupo Pedidos aberto).
// Barra: Layout (filtro por Nome, com Marcar todas · Limpar; filtro ligado = botão cheio na cor do
// tema) | Excel (todos os tipos, .csv do molde) | Atualizar (cheio na cor do tema) e, à direita, a
// peça da M-550 só com "Selecionar todos" e "5 tipos · 0 selecionados" (× limpa), sem lixeira. Na
// frente de cada linha, a caixinha de seleção; sem coluna Ações. Tabela no padrão do tema
// (.tabela-padrao): cabeçalho numa linha, sem maiúsculas; sem listras, só o traço entre as linhas.
// A moldura rola por dentro a partir de 1024px (três fileiras: 100vh − 340px).
import { computed, ref } from 'vue'
import { AlertCircle, ChevronDown, Download, RefreshCw } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { useSelecaoLote } from '~/composables/useSelecaoLote'
import { isoToday } from '~/lib/date'

definePageMeta({
  path: '/cadastros/pedidos-reembolso',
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
        { termo: 'Reembolso', texto: 'os tipos de reembolso, em ordem alfabética. São os mesmos do campo Tipo do reembolso e do filtro Tipo de reembolso em Pedidos › Reembolsos.' },
        { termo: 'Só para ver', texto: 'aqui não se inclui, edita nem exclui tipo: clicar na linha não abre nada.' },
      ],
    },
    {
      titulo: 'Barra de botões',
      itens: [
        { termo: 'Layout', texto: 'filtra as linhas pelo Nome (Marcar todas · Limpar). Com filtro ligado, o botão fica cheio.' },
        { termo: 'Excel', texto: 'baixa todos os tipos.' },
        { termo: 'Atualizar', texto: 'busca a lista de novo (e limpa a seleção).' },
        { termo: 'Selecionar todos', texto: 'marca os tipos que estão na tela (os do filtro de agora). Trocar o filtro limpa a seleção.' },
      ],
    },
  ],
})

type Tipo = { id: string; nome: string }
const ROTA = '/api/reembolso-tipos'

const { api } = useApi()
const tipos = ref<Tipo[]>([])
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
    const r = await api<{ tipos: Tipo[] }>(ROTA)
    tipos.value = (Array.isArray(r?.tipos) ? r.tipos : [])
      .map((t) => ({ id: String(t.id), nome: String(t.nome ?? '') }))
      .sort((a, b) => az(a.nome, b.nome) || a.id.localeCompare(b.id))
    lido.value = true
  } catch (e: any) {
    lido.value = false
    erro.value = msgErro(e)
  } finally {
    carregando.value = false
  }
}

// ── Layout ▾: o filtro por Nome ───────────────────────────────────────
// Guarda os desmarcados (tudo marcado = sem filtro; tipo novo entra marcado). Vale só para a tela
// (não grava); o Atualizar mantém o que está marcado.
const desmarcadas = ref<string[]>([])
const opcoesNome = computed(() => [...new Set(tipos.value.map((t) => t.nome))].sort(az))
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
const visiveis = computed(() => tipos.value.filter((t) => marcado(t.nome)))

// ── Seleção (a peça da M-550, sem ação nenhuma) ───────────────────────
// Só "Selecionar todos" e o contador "5 tipos · 0 selecionados": sem lixeira nem botões extras
// (nada aqui grava). Trocar o filtro limpa a seleção; o Atualizar também.
const selecao = useSelecaoLote<Tipo>({
  itens: visiveis,
  idDe: (t) => t.id,
  nomeDe: (t) => t.nome,
  singular: 'tipo',
  plural: 'tipos',
  genero: 'o',
  limparAo: [() => desmarcadas.value.join('\n')],
  podeMarcar: true,
})
function atualizar() {
  selecao.limpar()
  return carregar()
}

// ── Excel ─────────────────────────────────────────────────────────────
// Todos os tipos (com ou sem filtro), em A–Z, no mesmo .csv do Excel das outras abas de Cadastros:
// vírgula, tudo entre aspas e o BOM para o Excel abrir os acentos certos. O nome do arquivo vem da
// chave da aba (pedidos-reembolso), não do nome mostrado.
function baixarExcel() {
  if (!tipos.value.length) return
  const linhasCsv = [['Nome'], ...tipos.value.map((t) => [t.nome])]
  const csv = linhasCsv.map((r) => r.map((v) => `"${String(v).replace(/"/g, '""')}"`).join(',')).join('\n')
  const blob = new Blob(['\uFEFF' + csv], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `cadastros-pedidos-reembolso-${isoToday()}.csv`
  a.click()
  URL.revokeObjectURL(url)
}

await carregar()
</script>

<template>
  <div class="space-y-4 lg:-mb-[3px]">
    <!-- O topo de Cadastros: o título, as três fileiras (Cadastros › Pedidos › Reembolso) e a barra. -->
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
          :disabled="!tipos.length"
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
    <div class="rounded border-[0.75px] overflow-x-auto lg:overflow-auto lg:max-h-[max(240px,calc(100vh-340px))] max-w-3xl" data-tabela-reembolso-tipos>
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
              {{ carregando ? 'Carregando...' : lido && !tipos.length ? 'Nenhum tipo de reembolso' : 'Nenhuma linha' }}
            </td>
          </tr>
          <tr v-for="t in visiveis" :key="t.id" :data-linha="t.id">
            <td class="h-[34px] w-8 px-2 py-0 text-center" data-coluna="selecao">
              <SelecaoLoteCaixa :selecao="selecao" :item="t" />
            </td>
            <td class="h-[34px] whitespace-nowrap px-2 py-0 text-left" data-celula="nome">{{ t.nome }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
