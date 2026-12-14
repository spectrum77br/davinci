<script setup lang="ts">
// Cadastros › Pedidos › Serviços (M-832, Devolução → Pedidos, parte A de 8; prévia aprovada pelo dono em
// 13/12/2026): os serviços da Manutenção, cada um com o seu Valor máximo. "Só serviços daqui podem ser
// escolhidos na Manutenção e no chamado; o valor lançado não passa do máximo." Começa VAZIO.
// Servidor: routers/pedido_servicos.py (/api/pedido-servicos; tabela `pedido_servicos`, migration 0633).
// Regras: Nome obrigatório, até 120 letras, sem repetir (sem diferenciar maiúscula); Valor máximo maior que
// zero e até 99.999.999,99. Sem editar: clicar na linha não abre nada (para mudar, exclua e inclua de novo).
// Excluir APAGA do cadastro; o que já foi lançado na Manutenção guarda o nome e o valor.
// Quem vê: a permissão das vizinhas, `cadastro_produtos` (view). Incluir e excluir: só administrador, como
// nas Transições (o servidor recusa os outros); aqui, para quem não é, + Incluir e a lixeira ficam
// desligados com a dica "Só administrador" (a peça da M-550), e as caixinhas continuam marcando.
// O topo é o de Cadastros (components/CadastrosTopo.vue), com as três fileiras (grupo Pedidos aberto).
// Barra: Layout (filtro por Nome, com Marcar todas · Limpar; filtro ligado = botão cheio na cor do tema) |
// Excel (todos os serviços, .csv do molde) | Atualizar (cheio na cor do tema) | + Incluir e, à direita, a
// peça da M-550: Selecionar todos | lixeira | "N serviços · 0 selecionados" (× limpa). Na frente de cada
// linha, a caixinha de seleção; sem coluna Ações. Tabela no padrão do tema (.tabela-padrao). A moldura rola
// por dentro a partir de 1024px (três fileiras: 100vh − 340px).
import { computed, ref } from 'vue'
import { AlertCircle, ChevronDown, Download, Loader2, Plus, RefreshCw, X } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { numeroLote, rotaDeLote, useSelecaoLote } from '~/composables/useSelecaoLote'
import { isoToday } from '~/lib/date'

definePageMeta({
  path: '/cadastros/pedidos-servicos',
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
        { termo: 'Serviços', texto: 'os serviços da Manutenção, em ordem alfabética. Só serviços daqui podem ser escolhidos na Manutenção e no chamado.' },
        { termo: 'Valor máximo', texto: 'o teto do serviço: o valor lançado não passa dele.' },
        { termo: 'Sem editar', texto: 'clicar na linha não abre nada. Para mudar, exclua e inclua de novo.' },
      ],
    },
    {
      titulo: 'Barra de botões',
      itens: [
        { termo: 'Layout', texto: 'filtra as linhas pelo Nome (Marcar todas · Limpar). Com filtro ligado, o botão fica cheio.' },
        { termo: 'Excel', texto: 'baixa todos os serviços.' },
        { termo: 'Atualizar', texto: 'busca a lista de novo (e limpa a seleção).' },
        { termo: '+ Incluir', texto: 'serviço novo, com Nome e Valor máximo (só administrador).' },
        { termo: 'Lixeira', texto: 'exclui de vez os marcados (só administrador). O que já foi lançado na Manutenção guarda o nome e o valor.' },
      ],
    },
  ],
})

type Servico = { id: string; nome: string; valor_maximo: number }
const ROTA = '/api/pedido-servicos'
const SO_ADMIN = 'Só administrador'
const NOME_MAX = 120
const AVISO_INCLUIR = 'Só serviços daqui podem ser escolhidos na Manutenção e no chamado; o valor lançado não passa do máximo.'

const { api } = useApi()
const isAdmin = useIsAdmin()
const servicos = ref<Servico[]>([])
// `lido` = a última leitura deu certo.
const lido = ref(false)
const carregando = ref(false)
const erro = ref<string | null>(null)

// A–Z em português, sem olhar acento nem maiúscula.
const az = (a: string, b: string) => a.localeCompare(b, 'pt-BR', { sensitivity: 'base' })
// 40 → "40,00"; 1500 → "1.500,00" (o Valor máximo, com vírgula).
const brl = (v: number) => Number(v).toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

// A frase do servidor (detail.mensagem); a falta de permissão, em frase de gente; senão, o código.
function msgErro(e: any): string {
  const d = e?.data?.detail
  if (typeof d === 'string') return d
  if (d?.code === 'forbidden') return 'Você não tem permissão para esta tela.'
  if (d?.code === 'admin_only') return 'Só administrador.'
  if (Array.isArray(d) && d[0]?.msg) return String(d[0].msg)
  return d?.mensagem || d?.message || d?.code || e?.message || 'erro'
}

async function carregar() {
  carregando.value = true
  erro.value = null
  try {
    const r = await api<{ servicos: Servico[] }>(ROTA)
    servicos.value = (Array.isArray(r?.servicos) ? r.servicos : [])
      .map((s) => ({ id: String(s.id), nome: String(s.nome ?? ''), valor_maximo: Number(s.valor_maximo) }))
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
// Guarda os desmarcados (tudo marcado = sem filtro; serviço novo entra marcado). Vale só para a tela.
const desmarcadas = ref<string[]>([])
const opcoesNome = computed(() => [...new Set(servicos.value.map((s) => s.nome))].sort(az))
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
const visiveis = computed(() => servicos.value.filter((s) => marcado(s.nome)))

// ── Seleção e lixeira (a peça da M-550) ───────────────────────────────
// Exclui de vez. A janela pergunta ao servidor antes (só conferir) e mostra o máximo de cada um.
const rotaLote = rotaDeLote<Servico>({ api, url: `${ROTA}/excluir-varios`, idDe: (s) => s.id })
function fraseLote(itens: Servico[]): string {
  if (itens.length === 1) return `Excluir o serviço “${itens[0].nome}”?`
  return `Excluir os ${numeroLote(itens.length)} serviços marcados?`
}
const selecao = useSelecaoLote<Servico>({
  itens: visiveis,
  idDe: (s) => s.id,
  nomeDe: (s) => s.nome,
  singular: 'serviço',
  plural: 'serviços',
  genero: 'o',
  limparAo: [() => desmarcadas.value.join('\n')],
  // As caixinhas marcam para todos (Selecionar todos e o contador); excluir, só o administrador.
  podeMarcar: true,
  excluir: {
    pode: isAdmin,
    dica: SO_ADMIN,
    detalhe: rotaLote.detalhe,
    lote: rotaLote.lote,
    frase: (itens) => fraseLote(itens),
  },
  aoTerminar: () => carregar(),
})
function atualizar() {
  selecao.limpar()
  return carregar()
}

// ── Excel ─────────────────────────────────────────────────────────────
// Todos os serviços (com ou sem filtro), em A–Z, no mesmo .csv das outras abas de Cadastros: vírgula,
// tudo entre aspas e o BOM para o Excel abrir os acentos. O Valor máximo com vírgula (40,00).
function baixarExcel() {
  if (!servicos.value.length) return
  const linhasCsv = [['Nome', 'Valor máximo (R$)'], ...servicos.value.map((s) => [s.nome, brl(s.valor_maximo)])]
  const csv = linhasCsv.map((r) => r.map((v) => `"${String(v).replace(/"/g, '""')}"`).join(',')).join('\n')
  const blob = new Blob(['﻿' + csv], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `cadastros-pedidos-servicos-${isoToday()}.csv`
  a.click()
  URL.revokeObjectURL(url)
}

// ── + Incluir (a janela "Incluir serviço") ────────────────────────────
const cadAberto = ref(false)
const cadNome = ref('')
const cadValor = ref('')
const cadErro = ref<string | null>(null)
const cadSalvando = ref(false)

function abrirCadastro() {
  if (!isAdmin.value) return
  cadAberto.value = true
  cadNome.value = ''
  cadValor.value = ''
  cadErro.value = null
}
function fecharCadastro() {
  if (cadSalvando.value) return
  cadAberto.value = false
}

// "40", "40,00", "1.500,00" → número; "40.00" / "12.5" (ponto como vírgula), como o servidor;
// vazio ou fora do formato → null (o servidor confere de novo).
function valorDigitado(texto: string): number | null {
  const s = texto.replace(/R\$/g, '').replace(/\s/g, '')
  let v: number
  if (/^(\d{1,3}(\.\d{3})*|\d+)(,\d{1,2})?$/.test(s)) v = Number(s.replace(/\./g, '').replace(',', '.'))
  else if (/^\d+\.\d{1,2}$/.test(s)) v = Number(s)
  else return null
  return Number.isFinite(v) ? v : null
}

async function salvarCadastro() {
  // O Enter no campo chega aqui mesmo com o Salvar desligado: sem isto, Enter duas vezes manda duas vezes.
  if (cadSalvando.value) return
  const nome = cadNome.value.trim()
  if (!nome) {
    cadErro.value = 'Digite o nome do serviço.'
    return
  }
  const v = valorDigitado(cadValor.value)
  if (v === null || v <= 0 || v > 99999999.99) {
    cadErro.value = 'Valor máximo inválido: use um valor maior que zero, ex.: 40,00.'
    return
  }
  cadSalvando.value = true
  cadErro.value = null
  try {
    await api(ROTA, { method: 'POST', body: { nome, valor_maximo: cadValor.value.trim() } })
    cadSalvando.value = false
    fecharCadastro()
    await carregar()
  } catch (e: any) {
    cadErro.value = msgErro(e)
  } finally {
    cadSalvando.value = false
  }
}

await carregar()
</script>

<template>
  <div class="space-y-4 lg:-mb-[3px]">
    <!-- O topo de Cadastros: o título, as três fileiras (Cadastros › Pedidos › Serviços) e a barra. -->
    <CadastrosTopo>
      <CadastrosSubAbas />
      <!-- Layout | Excel | Atualizar | + Incluir (btn btn-sm h-7 py-0), da esquerda. À direita, a peça da
           M-550 (Selecionar todos | lixeira | "3 serviços · 0 selecionados" ×), terminando na borda da
           tabela (48rem). -->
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
          :disabled="!servicos.length"
          title="Baixar todas as informações desta tabela"
          data-acao="excel"
          @click="baixarExcel"
        >
          <Download class="h-4 w-4 mr-1" /> Excel
        </button>
        <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="carregando" data-acao="atualizar" @click="atualizar">
          <RefreshCw class="size-4 mr-1" :class="{ 'animate-spin': carregando }" /> Atualizar
        </button>
        <button
          type="button"
          class="btn btn-sm h-7 py-0"
          :disabled="!isAdmin"
          :title="isAdmin ? 'Incluir um serviço' : SO_ADMIN"
          data-acao="incluir"
          @click="abrirCadastro()"
        >
          <Plus class="size-4 mr-1" /> Incluir
        </button>
        <SelecaoLoteBarra :selecao="selecao" class="mr-[max(0px,calc(100%_-_48rem))]">
          <template #janela>
            <p class="text-xs text-amber-800 dark:text-amber-300" data-aviso="de-vez">
              Excluir apaga o serviço do cadastro. O que já foi lançado na Manutenção guarda o nome e o valor.
            </p>
          </template>
        </SelecaoLoteBarra>
      </template>
    </CadastrosTopo>

    <div v-if="erro" class="max-w-3xl rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive flex items-center gap-2" role="alert">
      <AlertCircle class="h-4 w-4 shrink-0" /> {{ erro }}
    </div>

    <!-- O fim da lixeira: "2 excluídos" e, em vermelho, os recusados com o motivo. -->
    <SelecaoLoteResultado :selecao="selecao" class="max-w-3xl" />

    <!-- Tabela no padrão do tema (.tabela-padrao), uma moldura só, de 48rem. A partir de 1024px rola por
         dentro, com o cabeçalho preso (três fileiras de abas: 340px). Na frente, a caixinha de seleção
         (32px, cabeçalho vazio); depois o Nome, à esquerda, e o Valor máximo (R$), à direita, com vírgula.
         A linha não abre nada (sem editar). -->
    <div class="rounded border-[0.75px] overflow-x-auto lg:overflow-auto lg:max-h-[max(240px,calc(100vh-340px))] max-w-3xl" data-tabela-servicos>
      <table class="tabela-padrao w-full border-collapse">
        <colgroup>
          <col class="w-8" data-coluna="selecao" />
          <col data-coluna="nome" />
          <col class="w-40" data-coluna="valor-maximo" />
        </colgroup>
        <thead class="sticky top-0 z-10">
          <tr>
            <th class="h-[34px] w-8 px-2 py-[5px]" aria-label="Seleção" data-coluna="selecao"></th>
            <th class="h-[34px] whitespace-nowrap px-2 py-[5px] text-left" data-coluna="nome">Nome</th>
            <th class="h-[34px] whitespace-nowrap px-2 py-[5px] text-right" data-coluna="valor-maximo">Valor máximo (R$)</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!visiveis.length">
            <td colspan="3" class="py-6 text-center text-muted-foreground" data-vazio>
              <Loader2 v-if="carregando" class="inline h-4 w-4 animate-spin" />
              {{ carregando ? 'Carregando...' : lido && !servicos.length ? 'Nenhum serviço cadastrado' : 'Nenhuma linha' }}
            </td>
          </tr>
          <tr v-for="s in visiveis" :key="s.id" :data-linha="s.nome">
            <td class="h-[34px] w-8 px-2 py-0 text-center" data-coluna="selecao">
              <SelecaoLoteCaixa :selecao="selecao" :item="s" />
            </td>
            <td class="h-[34px] whitespace-nowrap px-2 py-0 text-left" data-celula="nome">{{ s.nome }}</td>
            <td class="h-[34px] whitespace-nowrap px-2 py-0 text-right tabular-nums" data-celula="valor-maximo">{{ brl(s.valor_maximo) }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- + Incluir: "Incluir serviço", com o aviso, Nome* e Valor máximo (R$)*, Cancelar e Salvar. -->
    <div
      v-if="cadAberto"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      data-janela="cadastro"
      @click.self="fecharCadastro"
    >
      <div class="w-full max-w-sm rounded-lg border border-border bg-background p-4 shadow-xl space-y-3">
        <div class="flex items-center justify-between">
          <h3 class="font-semibold text-sm">Incluir serviço</h3>
          <button class="p-1 hover:bg-muted rounded" title="Fechar" @click="fecharCadastro"><X class="h-4 w-4" /></button>
        </div>
        <p class="text-xs text-muted-foreground" data-aviso="incluir">{{ AVISO_INCLUIR }}</p>
        <div v-if="cadErro" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive flex items-center gap-2" data-aviso="erro">
          <AlertCircle class="h-3.5 w-3.5 shrink-0" /> {{ cadErro }}
        </div>
        <label class="block text-xs text-muted-foreground">
          Nome *
          <input
            v-model="cadNome"
            type="text"
            :maxlength="NOME_MAX"
            placeholder="ex.: Limpeza"
            class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground"
            data-campo="cadastro-nome"
            @keydown.enter="salvarCadastro"
          />
        </label>
        <label class="block text-xs text-muted-foreground">
          Valor máximo (R$) *
          <input
            v-model="cadValor"
            type="text"
            inputmode="decimal"
            maxlength="20"
            placeholder="ex.: 40,00"
            class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground"
            data-campo="cadastro-valor"
            @keydown.enter="salvarCadastro"
          />
        </label>
        <div class="flex justify-end gap-2">
          <Button size="sm" variant="ghost" :disabled="cadSalvando" data-acao="cancelar-cadastro" @click="fecharCadastro">Cancelar</Button>
          <Button size="sm" :disabled="cadSalvando" data-acao="salvar-cadastro" @click="salvarCadastro">
            <Loader2 v-if="cadSalvando" class="size-4 mr-1 animate-spin" /> Salvar
          </Button>
        </div>
      </div>
    </div>
  </div>
</template>
