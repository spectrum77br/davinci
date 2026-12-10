<script setup lang="ts">
// Cadastros › Origem fiscal (M-533, 06/12/2026; pedido do dono na Prévia 104): as origens da mercadoria (0 a 8) da M-532
// — as opções da aba Fiscal da ficha do produto (Estoque › Produtos 2). Só para administrador (a sub-aba e a página).
// Barra Buscar | Layout | Excel | Atualizar | Nova origem e, à direita, "9 origens" (as linhas na tela). Tabela no
// padrão da tela Vendas (.tabela-padrao): Código (no centro, fixo) | Descrição (à esquerda), na ordem do Código; a
// Descrição muda na própria célula e grava ao sair dela (o Código nunca muda); a lixeira só aparece na origem que
// nenhum produto usa (`pode_excluir` do servidor: a 0, a do produto novo, nunca sai). Sem título nem frase
// repetidos: o topo é o de Cadastros. As rotas são as da M-532 (routers/origens_fiscais.py: GET para quem acessa o
// Produtos 2; POST, PATCH e DELETE só administrador; o Histórico registra pelo gatilho do banco).
// M-553 (Harry 06/12/2026, pedido do dono; regra 18): incluir e excluir como Estoque › Produtos, com a
// peça comum da M-550 (composables/useSelecaoLote.ts, components/SelecaoLote*.vue). Saiu a coluna
// Ações (a lixeira por linha): na frente de cada linha, a caixinha de seleção; Código e Descrição
// como antes. Na barra, Buscar | Layout | Excel | Atualizar | + Incluir (branco; a mesma linha nova
// do "Nova origem", que sai: Código e Descrição, com Salvar e Cancelar na célula da Descrição) e, à
// direita, Selecionar todos | lixeira | "9 origens · 0 selecionadas" (as da busca e do filtro de
// agora; o × limpa). A lixeira abre "Excluir selecionadas" com a pergunta de hoje e o uso de cada
// uma, vindo do servidor ("Sem uso", "Em uso por N produtos", "Origem 0 não pode ser excluída"); o
// Excluir só liga quando ele chega. A rota é POST /api/origens-fiscais/excluir-varios: cada origem
// pelas travas do DELETE de um só (a 0 nunca sai; a que algum produto usa, também não). As recusadas
// continuam marcadas, com o motivo no aviso do fim. Trocar a busca ou o filtro do Layout e o
// Atualizar limpam a seleção; nunca vai ao servidor origem escondida. Só o administrador inclui e
// exclui (o `pode_editar` do GET): para os outros, + Incluir, lixeira e caixinhas desligados.
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { AlertCircle, ChevronDown, Download, Plus, RefreshCw, Search } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { EM_BRANCO, caixasLigado, chaveNome, nomeEscondido, opcoesDeNomes, passaBusca, passaCaixas, semAcento, type OpcaoFiltro } from '~/lib/importacaoFiltros'
import { useOrdemColunas } from '~/composables/useOrdemColunas'
import { rotaDeLote, useSelecaoLote } from '~/composables/useSelecaoLote'
import { isoToday } from '~/lib/date'

definePageMeta({
  path: '/cadastros/origem-fiscal',
  middleware: ['admin'],
})

const { api } = useApi()
const isAdmin = useIsAdmin()

// A ajuda da tela (o "?" do topo).
useAjuda({
  titulo: 'Cadastros',
  conteudo: [
    {
      titulo: 'Como ler a tabela',
      itens: [
        { termo: 'Origem fiscal', texto: 'as origens da mercadoria (0 a 8). São as opções da Origem fiscal na aba Fiscal da ficha do produto (Estoque › Produtos 2).' },
        { termo: 'Código', texto: 'fixo; não muda.' },
        { termo: 'Descrição', texto: 'clique na célula para mudar; grava ao sair dela (Enter também). Esc desfaz.' },
      ],
    },
    {
      titulo: 'Barra de botões',
      itens: [
        { termo: 'Buscar', texto: 'procura no Código e na Descrição.' },
        { termo: 'Layout', texto: 'escolhe as colunas e, em "Filtrar", filtra por coluna. Arraste a linha da coluna para mudar a ordem; Ordem original volta como era.' },
        { termo: 'Excel', texto: 'baixa todas as origens.' },
        { termo: 'Atualizar', texto: 'lê de novo (e limpa a seleção).' },
        { termo: '+ Incluir', texto: 'abre uma linha no alto para o Código (0 a 8, que ainda não exista) e a Descrição.' },
        { termo: 'Selecionar todos', texto: 'marca as origens que estão na tela (as da busca e do filtro de agora). Trocar a busca ou o filtro limpa a seleção.' },
        { termo: 'Lixeira', texto: 'exclui as origens marcadas, depois de confirmar; a janela mostra o uso de cada uma. A 0, a do produto novo, nunca sai; a que algum produto usa também não: continuam marcadas, com o motivo.' },
      ],
    },
    {
      titulo: 'Observação',
      itens: ['Esta sub-aba é só para administradores.'],
    },
  ],
})

// ── O que vem do servidor (M-532) ─────────────────────────────────────
const ROTA = '/api/origens-fiscais'
type Origem = { codigo: string, descricao: string, texto?: string, produtos?: number, pode_excluir?: boolean }
// Na ordem de fábrica (a do "Ordem original").
const COLUNAS = [
  { chave: 'codigo', rotulo: 'Código' },
  { chave: 'descricao', rotulo: 'Descrição' },
] as const
type Campo = (typeof COLUNAS)[number]['chave']

const VAZIO = '—'
// Como está no servidor, na ordem do Código (0 a 8); `lido` = a última leitura deu certo.
const gravados = ref<Origem[]>([])
// M-553: o `pode_editar` do GET (só o administrador inclui e exclui); até ele chegar, o papel.
const podeEditarApi = ref<boolean | null>(null)
const podeEditar = computed(() => podeEditarApi.value ?? isAdmin.value)
const lido = ref(false)
const carregando = ref(false)
const erro = ref<string | null>(null)

// A frase do servidor (detail.message; as rotas da M-532 mandam {code, message}); senão, o código.
function msgErro(e: any): string {
  const d = e?.data?.detail
  if (typeof d === 'string') return d
  return d?.message || d?.mensagem || d?.code || e?.message || 'erro'
}

// Uma ida ao servidor por vez, na ordem dos cliques: o Atualizar clicado logo depois de mexer numa
// célula só lê quando ela já gravou.
let fila = Promise.resolve()
function naFila(tarefa: () => Promise<void>): Promise<void> {
  erro.value = null
  fila = fila.then(tarefa).catch((e) => { erro.value = msgErro(e) })
  return fila
}

const porCodigo = (a: Origem, b: Origem) => Number(a.codigo) - Number(b.codigo)
async function carregar() {
  carregando.value = true
  lido.value = false
  try {
    const r = await api<{ origens: Origem[], pode_editar?: boolean }>(ROTA)
    if (typeof r?.pode_editar === 'boolean') podeEditarApi.value = r.pode_editar
    gravados.value = (Array.isArray(r?.origens) ? r.origens : [])
      .map((o) => ({ ...o, codigo: String(o.codigo), descricao: String(o.descricao ?? '') }))
      .sort(porCodigo)
    lido.value = true
    aplicarFiltros()
  } finally {
    carregando.value = false
  }
}

// ── Editar a Descrição ────────────────────────────────────────────────
// A célula mostra o valor novo já ao sair dela, por cima do gravado; recusado, o gravado reaparece.
const emEspera = ref<{ codigo: string, descricao: string }[]>([])
const origens = computed(() => gravados.value.map((o): Origem =>
  Object.assign({}, o, ...emEspera.value.filter((m) => m.codigo === o.codigo).map((m) => ({ descricao: m.descricao })))))

function gravar(codigo: string, descricao: string) {
  emEspera.value.push({ codigo, descricao })
  return naFila(async () => {
    try {
      const row = gravados.value.find((o) => o.codigo === codigo)
      if (!row) return
      const out = await api<Partial<Origem>>(`${ROTA}/${encodeURIComponent(codigo)}`, { method: 'PATCH', body: { descricao } })
      Object.assign(row, { descricao: typeof out?.descricao === 'string' ? out.descricao : descricao }, typeof out?.texto === 'string' ? { texto: out.texto } : {})
    } finally {
      emEspera.value.shift() // uma por vez, na ordem: a primeira é esta
    }
  })
}

// O campo fica por cima do texto da célula e só aparece no foco, já com o valor dela. Esse valor
// fica guardado no campo (defaultValue): sair sem digitar não grava, mesmo que a linha mude no meio.
function preencher(row: Origem, e: Event) {
  const entrada = e.target as HTMLInputElement
  entrada.value = entrada.defaultValue = row.descricao ?? ''
}
function sair(e: Event) {
  (e.target as HTMLInputElement).blur()
}
function aoSair(row: Origem, e: Event) {
  const entrada = e.target as HTMLInputElement
  const valor = entrada.value.trim()
  if (valor !== entrada.defaultValue) void gravar(row.codigo, valor)
}

// ── + Incluir (a linha nova) ──────────────────────────────────────────
// A linha do topo, ainda sem gravar. Enquanto o servidor não responde (`salvando`), ela fica parada.
const novo = ref<Origem | null>(null)
const salvando = ref(false)
const moldura = ref<HTMLElement | null>(null)
function abrirNovo() {
  if (novo.value || !podeEditar.value) return
  novo.value = { codigo: '', descricao: '' }
  moldura.value?.scrollTo(0, 0)
}
function cancelarNovo() {
  novo.value = null
  erro.value = null
}
function salvarNovo() {
  if (!novo.value || salvando.value) return
  const codigo = novo.value.codigo.trim()
  const descricao = novo.value.descricao.trim()
  salvando.value = true
  void naFila(async () => {
    const criada = await api<Origem>(ROTA, { method: 'POST', body: { codigo, descricao } })
      .finally(() => { salvando.value = false })
    novo.value = null
    await carregar()
    // A origem nova aparece mesmo com busca ou filtro ligado.
    codigosVisiveis.value.add(String(criada?.codigo ?? codigo))
  })
}

// ── Colunas (Layout ▾) ────────────────────────────────────────────────
// As colunas escondidas ficam neste navegador (guarda as ESCONDIDAS: coluna nova nasce à vista).
const CHAVE_COLUNAS_OCULTAS = 'origemFiscal.colunasOcultas'
const colunasOcultas = ref<string[]>([])
function mostrarColuna(chave: string, sim: boolean) {
  const resto = colunasOcultas.value.filter((c) => c !== chave)
  colunasOcultas.value = sim ? resto : [...resto, chave]
}
function marcarColunas(sim: boolean) {
  colunasOcultas.value = sim ? [] : COLUNAS.map((c) => c.chave)
}

// M-471: a ordem das colunas (marcadas ou não), arrastando a linha no Layout ▾; fica neste
// navegador, numa chave junto da das escondidas. Marcar e desmarcar não mexem nela.
const {
  lista: colunasOrdenadas,
  original: ordemOriginal,
  pegar: pegarColuna,
  classe: classeDaColuna,
  estilo: estiloDaColuna,
  dica: dicaDaAlca,
  cabecalho: cabecalhoDaColuna,
} = useOrdemColunas(COLUNAS, { chave: 'origemFiscal.colunasOrdem' })
// A linha nova precisa das duas, mesmo a escondida.
const colunasVisiveis = computed(() => colunasOrdenadas.value.filter((c) => novo.value || !colunasOcultas.value.includes(c.chave)))

// Lido só depois de montar (no servidor não há localStorage).
onMounted(() => {
  try {
    const guardadas = (localStorage.getItem(CHAVE_COLUNAS_OCULTAS) ?? '').split(',')
    colunasOcultas.value = guardadas.filter((chave) => COLUNAS.some((c) => c.chave === chave))
  } catch { /* navegador sem armazenamento: tudo à vista */ }
  watch(colunasOcultas, (v) => {
    try {
      localStorage.setItem(CHAVE_COLUNAS_OCULTAS, v.join(','))
    } catch { /* vale só nesta visita */ }
  })
})

// ── Busca e filtros ───────────────────────────────────────────────────
const busca = ref('')
// O "Filtrar" guarda as desmarcadas (tudo marcado = sem filtro; valor novo entra marcado). Não
// fica guardado: recarregar a página limpa.
const filtros = reactive<Record<Campo, string[]>>({ codigo: [], descricao: [] })
// As caixas do Código na ordem 0 a 8; as da Descrição em A–Z.
const opcoes = computed(() => ({
  codigo: origens.value.map((o) => ({ valor: chaveNome(o.codigo), rotulo: o.codigo })).filter((o) => o.valor),
  descricao: opcoesDeNomes(origens.value.map((o) => o.descricao)),
}) as Record<Campo, OpcaoFiltro[]>)
function filtroLigado(campo: Campo): boolean {
  return caixasLigado(filtros[campo], opcoes.value[campo])
}
const layoutLigado = computed(() => COLUNAS.some((c) => filtroLigado(c.chave)))

// Quem aparece é decidido quando a busca ou um filtro muda (ou ao atualizar): editar uma célula
// não faz a linha sumir da tela.
const codigosVisiveis = ref(new Set<string>())
function aplicarFiltros() {
  codigosVisiveis.value = new Set(origens.value
    .filter((o) => passaBusca(COLUNAS.map((c) => o[c.chave]), busca.value)
      && COLUNAS.every((c) => passaCaixas(chaveNome(o[c.chave]), filtros[c.chave], opcoes.value[c.chave])))
    .map((o) => o.codigo))
}
watch(() => JSON.stringify([semAcento(busca.value), filtros]), aplicarFiltros)
const naTela = computed(() => origens.value.filter((o) => codigosVisiveis.value.has(o.codigo)))
const linhas = computed(() => [...(novo.value ? [novo.value] : []), ...naTela.value])

// ── Excluir várias (M-553, a peça da M-550) ───────────────────────────
// As linhas da peça são as da tela (busca e filtro de agora, sem a linha nova): "9 origens · 0
// selecionadas". O nome na janela e nos recusados é o de hoje: "8 - Nacional, …".
const nomeDaOrigem = (o: Origem) => `${o.codigo} - ${o.descricao || VAZIO}`
// A pergunta da lixeira de hoje; com várias, o mesmo jeito para todas (a lista vem embaixo).
function fraseExcluir(itens: Origem[]): string {
  return itens.length === 1
    ? `Excluir a origem fiscal ${nomeDaOrigem(itens[0])}?`
    : `Excluir as ${itens.length} origens fiscais marcadas?`
}
const lote = rotaDeLote<Origem>({ api, url: `${ROTA}/excluir-varios`, idDe: (o) => o.codigo })
const selecao = useSelecaoLote<Origem>({
  itens: naTela,
  idDe: (o) => o.codigo,
  nomeDe: nomeDaOrigem,
  singular: 'origem',
  plural: 'origens',
  genero: 'a',
  // Trocar a busca ou o filtro do Layout limpa (a releitura, não).
  limparAo: [busca, () => JSON.stringify(filtros)],
  excluir: {
    pode: podeEditar,
    dica: 'Só administrador',
    // O uso de cada uma ("Sem uso", "Em uso por 3 produtos", "Origem 0 não pode ser excluída").
    detalhe: lote.detalhe,
    lote: lote.lote,
    frase: fraseExcluir,
  },
  // A releitura depois do Excluir (os recusados continuam marcados).
  aoTerminar: () => naFila(carregar),
})
// O Atualizar limpa a seleção antes de ler de novo.
function atualizar() {
  selecao.limpar()
  return naFila(carregar)
}

// Quadros do "Filtrar" abertos no Layout ▾ (vários de uma vez): coluna -> a busca de dentro dele.
const quadros = reactive<Record<string, string>>({})
function alternarQuadro(campo: Campo) {
  if (campo in quadros) delete quadros[campo]
  else quadros[campo] = ''
}
const VALORES_SEM_BUSCA = 12
function temBusca(campo: Campo): boolean {
  return opcoes.value[campo].filter((o) => o.valor !== EM_BRANCO).length > VALORES_SEM_BUSCA
}
function marcarValor(campo: Campo, valor: string, sim: boolean) {
  const resto = filtros[campo].filter((v) => v !== valor)
  filtros[campo] = sim ? resto : [...resto, valor]
}
function marcarValores(campo: Campo, sim: boolean) {
  filtros[campo] = sim ? [] : opcoes.value[campo].map((o) => o.valor)
}

// ── Excel ─────────────────────────────────────────────────────────────
// Todas as origens, na ordem do Código (com ou sem busca e filtro), Código | Descrição, no mesmo .csv do Excel das
// outras sub-abas de Cadastros: vírgula, tudo entre aspas e o BOM para o Excel abrir os acentos certos.
function baixarExcel() {
  if (!origens.value.length) return
  const linhasCsv = [['Código', 'Descrição'], ...origens.value.map((o) => [o.codigo, o.descricao || VAZIO])]
  const csv = linhasCsv.map((r) => r.map((v) => `"${String(v).replace(/"/g, '""')}"`).join(',')).join('\n')
  const blob = new Blob(['﻿' + csv], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `cadastros-origem-fiscal-${isoToday()}.csv`
  a.click()
  URL.revokeObjectURL(url)
}

// Depois dos filtros: o carregar() já os aplica nas linhas que chegam.
await naFila(carregar)
</script>

<template>
  <div class="space-y-4 lg:-mb-[3px]">
    <CadastrosTopo>
      <CadastrosSubAbas />
      <template #barra>
        <div class="relative flex-1 min-w-[200px] max-w-sm" data-campo-busca>
          <Search class="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            v-model="busca"
            type="text"
            autocomplete="off"
            placeholder="buscar código, descrição..."
            aria-label="Buscar origem fiscal"
            class="h-7 w-full rounded border border-input bg-background pl-7 pr-2 py-0 text-sm"
            data-campo="busca"
          />
        </div>
        <!-- Layout ▾ como o de Cadastros › Banco: as caixinhas das colunas e o "Filtrar" de cada uma, com o quadro
             logo abaixo. Filtro ligado: botão cheio na cor do tema. Arrastar a linha muda a ordem das colunas. -->
        <PopoverRoot>
          <PopoverTrigger as-child>
            <button
              type="button"
              class="btn btn-sm h-7 py-0"
              :class="layoutLigado ? 'border-primary bg-primary text-primary-foreground hover:bg-primary hover:text-primary-foreground' : ''"
              data-acao="layout"
              :title="layoutLigado ? 'Escolher as colunas e filtrar as linhas (há filtro ligado)' : 'Escolher as colunas e filtrar as linhas'"
            >
              Layout
              <ChevronDown class="ml-1 h-3 w-3" />
            </button>
          </PopoverTrigger>
          <PopoverPortal>
            <PopoverContent
              side="bottom"
              align="start"
              :side-offset="4"
              :collision-padding="8"
              data-menu-layout
              class="z-[70] max-h-[var(--reka-popover-content-available-height)] w-64 max-w-[calc(100vw-16px)] overflow-y-auto rounded-md border bg-background p-2 shadow-lg"
            >
              <div class="flex h-6 items-center gap-[6px] whitespace-nowrap px-1 text-xs">
                <button type="button" class="text-primary hover:underline" data-acao="layout-marcar-todas" @click="marcarColunas(true)">Marcar todas</button>
                <span class="text-muted-foreground">·</span>
                <button type="button" class="text-primary hover:underline" data-acao="layout-limpar" @click="marcarColunas(false)">Limpar</button>
                <span class="text-muted-foreground">·</span>
                <button type="button" class="text-primary hover:underline" data-acao="layout-ordem-original" @click="ordemOriginal()">Ordem original</button>
              </div>
              <div class="border-t pt-1">
                <div
                  v-for="c in colunasOrdenadas"
                  :key="c.chave"
                  :class="classeDaColuna(c.chave)"
                  :style="estiloDaColuna(c.chave)"
                  :data-ordem-item="c.chave"
                >
                  <div class="ordem-linha flex h-6 items-center gap-2 rounded px-1 text-xs hover:bg-muted/50" :data-layout-item="c.chave" @pointerdown="pegarColuna(c.chave, $event)">
                    <span class="ordem-alca" :title="dicaDaAlca" aria-hidden="true"></span>
                    <label class="flex min-w-0 flex-1 cursor-pointer items-center gap-2">
                      <input
                        type="checkbox"
                        class="size-4 shrink-0 accent-primary"
                        :checked="!colunasOcultas.includes(c.chave)"
                        @change="mostrarColuna(c.chave, ($event.target as HTMLInputElement).checked)"
                      />
                      <span class="truncate">{{ c.rotulo }}</span>
                    </label>
                    <button
                      type="button"
                      class="shrink-0 text-[11px] text-primary hover:underline"
                      :class="filtroLigado(c.chave) ? 'font-bold' : 'font-medium'"
                      :aria-expanded="c.chave in quadros"
                      :aria-label="`${filtroLigado(c.chave) ? 'Filtro ligado' : 'Filtrar'}: ${c.rotulo}`"
                      @click="alternarQuadro(c.chave)"
                    >
                      {{ filtroLigado(c.chave) ? 'Filtro ligado' : 'Filtrar' }}
                    </button>
                  </div>
                  <div v-if="c.chave in quadros" class="mx-1 mb-1 rounded border-[0.75px] bg-muted/40 px-1.5 py-1 text-xs" :data-quadro="c.chave">
                    <input
                      v-if="temBusca(c.chave)"
                      v-model="quadros[c.chave]"
                      type="text"
                      autocomplete="off"
                      placeholder="Buscar..."
                      :aria-label="`Buscar em ${c.rotulo}`"
                      class="h-6 w-full rounded border bg-background px-1.5 text-xs"
                    />
                    <div class="flex h-6 items-center gap-2">
                      <button type="button" class="text-primary hover:underline" @click="marcarValores(c.chave, true)">Marcar todas</button>
                      <span class="text-muted-foreground">·</span>
                      <button type="button" class="text-primary hover:underline" @click="marcarValores(c.chave, false)">Limpar</button>
                    </div>
                    <div class="max-h-[132px] overflow-y-auto">
                      <label
                        v-for="o in opcoes[c.chave]"
                        v-show="!nomeEscondido(o, quadros[c.chave] ?? '')"
                        :key="o.valor"
                        class="flex h-6 cursor-pointer items-center gap-2"
                        :title="o.rotulo"
                      >
                        <input
                          type="checkbox"
                          class="size-4 shrink-0 accent-primary"
                          :checked="!filtros[c.chave].includes(o.valor)"
                          @change="marcarValor(c.chave, o.valor, ($event.target as HTMLInputElement).checked)"
                        />
                        <span class="truncate">{{ o.rotulo }}</span>
                      </label>
                    </div>
                  </div>
                </div>
              </div>
            </PopoverContent>
          </PopoverPortal>
        </PopoverRoot>
        <button
          type="button"
          class="btn btn-sm h-7 py-0"
          :disabled="!origens.length"
          title="Baixar todas as informações desta tabela"
          data-acao="excel"
          @click="baixarExcel"
        >
          <Download class="h-4 w-4 mr-1" /> Excel
        </button>
        <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="carregando" data-acao="atualizar" @click="atualizar">
          <RefreshCw class="size-4 mr-1" :class="{ 'animate-spin': carregando }" /> Atualizar
        </button>
        <!-- M-553: "+ Incluir" branco (a linha nova de antes, do "Nova origem"); só administrador. -->
        <button
          type="button"
          class="btn btn-sm h-7 py-0"
          :disabled="!!novo || !podeEditar"
          :title="podeEditar ? undefined : 'Só administrador'"
          data-acao="incluir"
          @click="abrirNovo"
        >
          <Plus class="size-4 mr-1" /> Incluir
        </button>
        <!-- M-553: à direita, a peça da M-550: Selecionar todos | lixeira | "9 origens · 0 selecionadas" ×. -->
        <SelecaoLoteBarra :selecao="selecao" />
      </template>
    </CadastrosTopo>

    <div v-if="erro" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive flex items-center gap-2" role="alert">
      <AlertCircle class="h-4 w-4 shrink-0" /> {{ erro }}
    </div>

    <!-- M-553: o fim da lixeira — "1 excluída; 1 recusada:" e as recusadas com o motivo. -->
    <SelecaoLoteResultado :selecao="selecao" />

    <!-- Tabela no padrão do tema (.tabela-padrao), uma moldura só. A partir de 1024px rola por dentro, com o
         cabeçalho preso (três fileiras de abas desde a M-692: 340px). O Código no centro, com a largura fixa; a Descrição à
         esquerda, com o resto. M-553: sem a coluna Ações; na frente, a caixinha de seleção (32px, cabeçalho
         vazio; o clique nela só marca). A linha nova leva Salvar e Cancelar na célula da Descrição. -->
    <div ref="moldura" class="rounded border-[0.75px] overflow-x-auto scroll-pt-10 lg:overflow-auto lg:max-h-[max(240px,calc(100vh-340px))]">
      <table class="tabela-padrao w-full border-collapse">
        <thead class="sticky top-0 z-10">
          <tr>
            <th class="h-[34px] w-8 px-2 py-[5px]" aria-label="Seleção" data-coluna="selecao"></th>
            <th
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="h-[34px] px-2 py-[5px]"
              :class="c.chave === 'codigo' ? 'w-24 text-center' : 'text-left'"
              v-bind="cabecalhoDaColuna(c.chave)"
            >{{ c.rotulo }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!linhas.length">
            <td :colspan="colunasVisiveis.length + 1" class="py-6 text-center text-muted-foreground">
              {{ carregando ? 'Carregando...' : lido && !origens.length ? 'Nenhuma origem cadastrada' : 'Nenhuma linha' }}
            </td>
          </tr>
          <tr v-for="row in linhas" :key="row === novo ? 'novo' : row.codigo" :data-linha="row === novo ? 'novo' : row.codigo">
            <td class="h-[34px] w-8 px-2 py-0 text-center" data-coluna="selecao" @click.stop>
              <SelecaoLoteCaixa v-if="row !== novo" :selecao="selecao" :item="row" />
            </td>
            <td
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="relative h-[34px] whitespace-nowrap px-2 py-0"
              :class="c.chave === 'codigo' ? 'text-center' : 'text-left'"
              :data-celula="c.chave"
            >
              <div v-if="row === novo" class="flex items-center gap-1">
                <input
                  v-model="row[c.chave]"
                  type="text"
                  :maxlength="c.chave === 'codigo' ? 1 : 200"
                  :inputmode="c.chave === 'codigo' ? 'numeric' : 'text'"
                  autocomplete="off"
                  :readonly="salvando"
                  :placeholder="`${c.rotulo} *`"
                  :aria-label="c.rotulo"
                  class="h-6 w-full min-w-0 flex-1 rounded border bg-background px-1 text-xs"
                  :class="c.chave === 'codigo' ? 'text-center' : 'text-left'"
                  @keydown.enter="salvarNovo"
                />
                <template v-if="c.chave === 'descricao'">
                  <button type="button" class="btn btn-sm btn-primary h-6 py-0" data-acao="salvar" :disabled="salvando" @click="salvarNovo">Salvar</button>
                  <button type="button" class="btn btn-sm h-6 py-0" data-acao="cancelar" :disabled="salvando" @click="cancelarNovo">Cancelar</button>
                </template>
              </div>
              <template v-else-if="c.chave === 'codigo'">{{ row.codigo }}</template>
              <template v-else>
                {{ row.descricao || VAZIO }}
                <label class="absolute inset-0 flex cursor-text items-center px-0.5">
                  <input
                    type="text"
                    maxlength="200"
                    autocomplete="off"
                    :aria-label="`Descrição da origem ${row.codigo}`"
                    class="h-6 w-full rounded border border-ring bg-background px-1 text-left text-xs opacity-0 outline-none focus:opacity-100"
                    @focus="preencher(row, $event)"
                    @blur="aoSair(row, $event)"
                    @keydown.enter="sair"
                    @keydown.esc="preencher(row, $event); sair($event)"
                  />
                </label>
              </template>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
