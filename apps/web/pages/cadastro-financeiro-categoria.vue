<script setup lang="ts">
// Cadastros › Cadastros › Financeiro › Categoria (M-1094, Financeiro fase 2, 17/12/2026, prévia 188
// aprovada pelo dono: "Pode enviar"). A categoria financeira (o plano de contas), do cadastro da
// M-1093 (/api/financeiro/categorias). Molde: a aba Conta financeira (M-1068). A mesma permissão das
// outras abas do Financeiro: só administrador (a aba, a página e o servidor).
// M-1116 (Prévia 201, 19/12/2026, "Troque o nome categoria por contas. Crie 3 cadastros em subaba no
// contas. Categoria, grupo e tipo."): esta tela é a subaba Categoria de Cadastros › Financeiro › Contas (a
// quarta fileira: Categoria | Grupo | Tipo), no mesmo endereço. O Grupo e o Tipo vêm dos cadastros da M-1115
// (/api/financeiro/categoria-grupos e /categoria-tipos; as outras duas subabas, pages/cadastro-financeiro-
// grupo-tipo.vue), não mais de outra categoria nem de uma lista fixa.
//   - Colunas: Categoria (à esquerda; a chave guardada continua 'nome') | Grupo | Tipo | Ativa
//     (centralizadas). Grupo = o nome do grupo ("—" sem); Tipo = o nome do tipo; Ativa: "Sim" / "Não".
//   - Linhas agrupadas pela linha de grupo do padrão, uma por tipo do cadastro, em A–Z: "DESPESA · N
//     CATEGORIAS", "FORA DO RESULTADO · N CATEGORIAS"… (grupo sem linha à vista some). Em cada uma, A–Z
//     pelo grupo e, no mesmo grupo, pela categoria; a sem grupo entra pelo nome dela (a "Contas Consumo"
//     sem grupo e, logo abaixo, ÁGUA, ENERGIA… do grupo Contas Consumo, como antes).
//   - Barra: buscar (categoria, grupo) | Layout | Atualizar | + Incluir; à direita, a peça da M-550:
//     Selecionar todos | lixeira | "N categorias · N selecionadas". Excluir o que não pode (a categoria em
//     uso) mostra o motivo e oferece desativar.
//   - Incluir: a linha do alto, como nas outras abas: Categoria *, Grupo (os grupos ativos, opcional),
//     Tipo * (os tipos ativos), Ativa (marcada), Salvar e Cancelar. Editar clicando na célula (Categoria
//     digitada; Grupo, Tipo e Ativa pelo menu). Nos menus, só os ativos, em A–Z; o inativo só continua no
//     menu de quem já está nele, marcado.
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { AlertCircle, ChevronDown, Plus, RefreshCw, Search } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { EM_BRANCO, caixasLigado, chaveNome, nomeEscondido, opcoesDeNomes, passaBusca, passaCaixas, semAcento, type OpcaoFiltro } from '~/lib/importacaoFiltros'
import { useOrdemColunas } from '~/composables/useOrdemColunas'
import { detalheTextoLote, rotaDeLote, useSelecaoLote } from '~/composables/useSelecaoLote'

definePageMeta({
  path: '/cadastros/financeiro-categoria',
  middleware: ['admin'],
})

const { api } = useApi()
const isAdmin = useIsAdmin()

// ── O que vem do servidor (M-1093; M-1115: o Grupo e o Tipo dos cadastros) ──
const ROTA = '/api/financeiro/categorias'
const ROTA_GRUPOS = '/api/financeiro/categoria-grupos'
const ROTA_TIPOS = '/api/financeiro/categoria-tipos'
type Categoria = {
  id: string
  nome: string
  grupo_id: string | null
  grupo: string | null
  tipo_id: string
  tipo_nome: string
  ativa: boolean
}
// Os cadastros dos menus (M-1115): todos, ativos e inativos, em A–Z.
type Grupo = { id: string, nome: string, ativo: boolean }
type Tipo = { id: string, nome: string, ativo: boolean }
// Na ordem de fábrica (a do "Ordem original"). A chave da Categoria continua 'nome' (o Layout guardado).
const COLUNAS = [
  { chave: 'nome', rotulo: 'Categoria' },
  { chave: 'grupo', rotulo: 'Grupo' },
  { chave: 'tipo', rotulo: 'Tipo' },
  { chave: 'ativa', rotulo: 'Ativa' },
] as const
type Campo = (typeof COLUNAS)[number]['chave']
// À esquerda só a Categoria; o resto no centro.
const ESQUERDA: Campo[] = ['nome']

const VAZIO = '—'
// Como está no servidor; `lido` = a última leitura deu certo.
const gravados = ref<Categoria[]>([])
const listaGrupos = ref<Grupo[]>([])
const listaTipos = ref<Tipo[]>([])
const lido = ref(false)
const carregando = ref(false)
const erro = ref<string | null>(null)

function msgErro(e: any): string {
  const detail = e?.data?.detail
  return typeof detail === 'string' ? detail : detail?.mensagem || detail?.code || e?.message || 'erro'
}

// Uma ida ao servidor por vez, na ordem dos cliques: o Atualizar clicado logo depois de mexer numa
// célula só lê quando ela já gravou.
let fila = Promise.resolve()
function naFila(tarefa: () => Promise<void>): Promise<void> {
  erro.value = null
  fila = fila.then(tarefa).catch((e) => { erro.value = msgErro(e) })
  return fila
}
// O mesmo lugar na fila para a rota de lote, mas a resposta e o erro voltam para a peça.
function naVez<T>(tarefa: () => Promise<T>): Promise<T> {
  const vez = fila.then(tarefa)
  fila = vez.then(() => {}, () => {})
  return vez
}

// As categorias e, para os menus, os grupos e os tipos (o Atualizar relê os três).
async function carregar() {
  carregando.value = true
  lido.value = false
  try {
    const [c, g, t] = await Promise.all([api<Categoria[]>(ROTA), api<Grupo[]>(ROTA_GRUPOS), api<Tipo[]>(ROTA_TIPOS)])
    gravados.value = Array.isArray(c) ? c : []
    listaGrupos.value = Array.isArray(g) ? g : []
    listaTipos.value = Array.isArray(t) ? t : []
    lido.value = true
    aplicarFiltros()
  } finally {
    carregando.value = false
  }
}

// ── Editar ────────────────────────────────────────────────────────────
// A célula mostra o valor novo já ao sair dela, por cima do gravado; recusado, o gravado reaparece.
const emEspera = ref<{ id: string, naTela: Partial<Categoria> }[]>([])
const categorias = computed(() => gravados.value.map((row): Categoria =>
  Object.assign({}, row, ...emEspera.value.filter((m) => m.id === row.id).map((m) => m.naTela))))

// Vai ao servidor só `mudou` (grupo_id, tipo_id…); `naTela` (o nome do grupo ou do tipo) só aparece
// enquanto ele não responde. A resposta traz a categoria inteira, com os nomes.
function gravar(id: string, mudou: Partial<Categoria>, naTela: Partial<Categoria> = {}) {
  emEspera.value.push({ id, naTela: { ...mudou, ...naTela } })
  return naFila(async () => {
    try {
      const row = gravados.value.find((c) => c.id === id)
      if (!row) return
      const volta = await api<Categoria>(`${ROTA}/${id}`, { method: 'PATCH', body: mudou })
      Object.assign(row, volta && typeof volta === 'object' && 'id' in volta ? volta : { ...mudou, ...naTela })
    } finally {
      emEspera.value.shift() // uma por vez, na ordem: a primeira é esta
    }
  })
}

// O que a célula mostra (e o que a busca e o Filtrar do Layout leem); vazio = "—" na tela.
function textoDe(row: Categoria, campo: Campo): string {
  switch (campo) {
    case 'grupo': return row.grupo ?? ''
    case 'tipo': return row.tipo_nome ?? ''
    case 'ativa': return row.ativa ? 'Sim' : 'Não'
    default: return row.nome ?? ''
  }
}

// A Categoria: o campo fica por cima do texto da célula e só aparece no foco, já com o valor dela. Esse
// valor fica guardado no campo (defaultValue): sair sem digitar não grava.
function preencher(row: Categoria, e: Event) {
  const entrada = e.target as HTMLInputElement
  entrada.value = entrada.defaultValue = row.nome ?? ''
}
function sair(e: Event) {
  (e.target as HTMLInputElement).blur()
}
function aoSair(row: Categoria, e: Event) {
  const entrada = e.target as HTMLInputElement
  const valor = entrada.value.trim()
  if (valor === entrada.defaultValue.trim()) return
  if (!valor) {
    erro.value = 'A Categoria é obrigatória.'
    return
  }
  void gravar(row.id, { nome: valor })
}

// ── Menus (Grupo, Tipo e Ativa) ───────────────────────────────────────
// Um aberto por vez: "<campo>:<id da linha>" ('' = a linha nova).
const menuAberto = ref<string | null>(null)
const buscaGrupo = ref('')
function abrirMenu(campo: string, row: Categoria, abrir: boolean) {
  menuAberto.value = abrir ? `${campo}:${row.id}` : null
  buscaGrupo.value = ''
}
const menuDe = (campo: string, row: Categoria) => menuAberto.value === `${campo}:${row.id}`
const az = (a: string, b: string) => a.localeCompare(b, 'pt-BR', { sensitivity: 'base' })
const azNome = (a: { nome: string }, b: { nome: string }) => az(a.nome, b.nome)
// Os grupos e os tipos dos cadastros (M-1115), em A–Z. O inativo não é oferecido (desativar é o que se faz
// com o que não pode sair); só continua no menu de quem já está nele, marcado.
function gruposPara(row: Categoria): Grupo[] {
  return listaGrupos.value.filter((g) => g.ativo || g.id === row.grupo_id).sort(azNome)
}
function tiposPara(row: Categoria): Tipo[] {
  return listaTipos.value.filter((t) => t.ativo || t.id === row.tipo_id).sort(azNome)
}
function escolherGrupo(row: Categoria, grupo: Grupo | null) {
  const grupoId = grupo?.id ?? null
  if (!row.id) Object.assign(row, { grupo_id: grupoId, grupo: grupo?.nome ?? null })
  else if (grupoId !== row.grupo_id) void gravar(row.id, { grupo_id: grupoId }, { grupo: grupo?.nome ?? null })
  menuAberto.value = null
}
function escolherTipo(row: Categoria, tipo: Tipo) {
  if (!row.id) Object.assign(row, { tipo_id: tipo.id, tipo_nome: tipo.nome })
  else if (tipo.id !== row.tipo_id) void gravar(row.id, { tipo_id: tipo.id }, { tipo_nome: tipo.nome })
  menuAberto.value = null
}
function escolherAtiva(row: Categoria, ativa: boolean) {
  if (ativa !== row.ativa) void gravar(row.id, { ativa })
  menuAberto.value = null
}

// ── Nova categoria (o "+ Incluir" da barra) ───────────────────────────
// A linha do topo, ainda sem id. Enquanto o servidor não responde (`salvando`), ela fica parada.
const novo = ref<Categoria | null>(null)
const salvando = ref(false)
const moldura = ref<HTMLElement | null>(null)
function abrirNovo() {
  novo.value = { id: '', nome: '', grupo_id: null, grupo: null, tipo_id: '', tipo_nome: '', ativa: true }
  moldura.value?.scrollTo(0, 0)
}
function cancelarNovo() {
  novo.value = null
  erro.value = null
}
function salvarNovo() {
  const n = novo.value
  if (!n || salvando.value) return
  if (!n.nome.trim() || !n.tipo_id) {
    erro.value = 'Preencha a Categoria e o Tipo.'
    return
  }
  const corpo = { nome: n.nome.trim(), grupo_id: n.grupo_id, tipo_id: n.tipo_id, ativa: n.ativa }
  salvando.value = true
  return naFila(async () => {
    const criado = await api<Categoria>(ROTA, { method: 'POST', body: corpo })
      .finally(() => { salvando.value = false })
    novo.value = null
    await carregar()
    // A nova aparece mesmo com busca ou filtro ligado.
    idsVisiveis.value.add(criado.id)
  })
}

// ── Colunas (Layout ▾) ────────────────────────────────────────────────
// As colunas escondidas ficam neste navegador (guarda as ESCONDIDAS: coluna nova nasce à vista).
const CHAVE_COLUNAS_OCULTAS = 'categoriasFinanceiras.colunasOcultas'
const colunasOcultas = ref<string[]>([])
function mostrarColuna(chave: string, sim: boolean) {
  const resto = colunasOcultas.value.filter((c) => c !== chave)
  colunasOcultas.value = sim ? resto : [...resto, chave]
}
function marcarColunas(sim: boolean) {
  colunasOcultas.value = sim ? [] : COLUNAS.map((c) => c.chave)
}
// M-471: a ordem das colunas, arrastando a linha no Layout ▾; fica neste navegador.
const {
  lista: colunasOrdenadas,
  original: ordemOriginal,
  pegar: pegarColuna,
  classe: classeDaColuna,
  estilo: estiloDaColuna,
  dica: dicaDaAlca,
  cabecalho: cabecalhoDaColuna,
} = useOrdemColunas(COLUNAS, { chave: 'categoriasFinanceiras.colunasOrdem' })
// A linha nova precisa de todas, mesmo as escondidas.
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
// O "Filtrar" guarda as desmarcadas (tudo marcado = sem filtro; valor novo entra marcado).
const filtros = reactive(Object.fromEntries(COLUNAS.map((c) => [c.chave, [] as string[]])) as Record<Campo, string[]>)
const opcoes = computed(() => Object.fromEntries(
  COLUNAS.map((c) => [c.chave, opcoesDeNomes(categorias.value.map((row) => textoDe(row, c.chave)))]),
) as Record<Campo, OpcaoFiltro[]>)
function filtroLigado(campo: Campo): boolean {
  return caixasLigado(filtros[campo], opcoes.value[campo])
}
const layoutLigado = computed(() => COLUNAS.some((c) => filtroLigado(c.chave)))

// Quem aparece é decidido quando a busca ou um filtro muda (ou ao atualizar): editar uma célula
// não faz a linha sumir da tela. A busca olha a categoria e o grupo.
const idsVisiveis = ref(new Set<string>())
function aplicarFiltros() {
  idsVisiveis.value = new Set(categorias.value
    .filter((row) => passaBusca([row.nome, row.grupo ?? ''], busca.value)
      && COLUNAS.every((c) => passaCaixas(chaveNome(textoDe(row, c.chave)), filtros[c.chave], opcoes.value[c.chave])))
    .map((row) => row.id))
}
watch(() => JSON.stringify([semAcento(busca.value), filtros]), aplicarFiltros)
const visiveis = computed(() => categorias.value.filter((row) => idsVisiveis.value.has(row.id)))
function nCategorias(n: number): string {
  return `${n} categoria${n === 1 ? '' : 's'}`
}
// As linhas de grupo do padrão: uma por tipo, em A–Z pelo nome do tipo (Despesa, Fora do resultado,
// Receita…); sem linha à vista, sai. Em cada uma, A–Z pelo grupo e, no mesmo grupo, pela categoria; a
// sem grupo entra pelo nome dela (logo acima das do grupo de mesmo nome, como antes).
function naOrdem(a: Categoria, b: Categoria): number {
  return az(a.grupo || a.nome, b.grupo || b.nome) || Number(!!a.grupo) - Number(!!b.grupo) || az(a.nome, b.nome)
}
const secoes = computed(() => {
  const porTipo = new Map<string, { tipo: string, nome: string, linhas: Categoria[] }>()
  for (const row of visiveis.value) {
    const s = porTipo.get(row.tipo_id) ?? { tipo: row.tipo_id, nome: row.tipo_nome ?? '', linhas: [] }
    s.linhas.push(row)
    porTipo.set(row.tipo_id, s)
  }
  return [...porTipo.values()]
    .sort((a, b) => az(a.nome, b.nome) || a.tipo.localeCompare(b.tipo))
    .map((s) => ({ tipo: s.tipo, titulo: `${s.nome} · ${nCategorias(s.linhas.length)}`.toLocaleUpperCase('pt-BR'), linhas: s.linhas.sort(naOrdem) }))
})
const nenhumaLinha = computed(() => !novo.value && !visiveis.value.length)
// Coluna da caixinha + as à vista (a linha de grupo ocupa todas).
const totalColunas = computed(() => colunasVisiveis.value.length + 1)

// ── Excluir vários (a peça da M-550) ──────────────────────────────────
const nomeCategoria = (c: Categoria) => c.nome
const rotaLote = rotaDeLote<Categoria>({ api, url: `${ROTA}/excluir-varios`, idDe: (c) => c.id })
const selecao = useSelecaoLote<Categoria>({
  itens: () => secoes.value.flatMap((g) => g.linhas),
  idDe: (c) => c.id,
  nomeDe: nomeCategoria,
  singular: 'categoria',
  plural: 'categorias',
  genero: 'a',
  // Não fica guardada: mudar a busca ou o Filtrar do Layout limpa (o Atualizar também, abaixo).
  limparAo: [busca, () => JSON.stringify(filtros)],
  excluir: {
    pode: isAdmin,
    dica: 'Só administrador',
    detalhe: rotaLote.detalhe,
    lote: (ids, ctx) => naVez(() => rotaLote.lote(ids, ctx)),
    lista: false, // a lista da janela é a da tela: "Frete (em 3 contas a pagar/receber)"
  },
  aoTerminar: () => naFila(carregar),
})
// O Atualizar limpa a seleção e relê (a releitura depois do Excluir não limpa as recusadas).
function atualizar() {
  selecao.limpar()
  return naFila(carregar)
}
// Excluir o que não pode: o motivo (no resultado da peça) e, aqui, desativar as recusadas que
// ainda estão ativas.
const recusadasAtivas = computed(() => {
  const ids = new Set((selecao.resultado?.recusados ?? []).map((r) => String(r.id)))
  return categorias.value.filter((c) => ids.has(c.id) && c.ativa)
})
function desativarRecusadas() {
  const alvo = recusadasAtivas.value.map((c) => c.id)
  return naFila(async () => {
    for (const id of alvo) await api(`${ROTA}/${id}`, { method: 'PATCH', body: { ativa: false } })
    // Feito: o aviso fecha e as que ficaram marcadas saem da seleção.
    selecao.fecharResultado()
    selecao.limpar()
    await carregar()
  })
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
            placeholder="buscar categoria, grupo..."
            aria-label="Buscar categoria"
            class="h-7 w-full rounded border border-input bg-background pl-7 pr-2 py-0 text-sm"
            data-campo="busca"
          />
        </div>
        <!-- Layout ▾ como o da Conta financeira: as caixinhas das colunas e o "Filtrar" de cada uma.
             Filtro ligado: botão cheio na cor do tema. Arrastar a linha muda a ordem das colunas. -->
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
        <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="carregando" data-acao="atualizar" @click="atualizar">
          <RefreshCw class="size-4 mr-1" :class="{ 'animate-spin': carregando }" /> Atualizar
        </button>
        <button
          type="button"
          class="btn btn-sm h-7 py-0"
          :disabled="!!novo || !isAdmin"
          :title="isAdmin ? undefined : 'Só administrador'"
          data-acao="incluir"
          @click="abrirNovo"
        >
          <Plus class="size-4 mr-1" /> Incluir
        </button>
        <!-- À direita, a barra da peça: Selecionar todos | lixeira | "65 categorias · 0 selecionadas" ×.
             Na janela, cada categoria com o uso entre parênteses. -->
        <SelecaoLoteBarra :selecao="selecao">
          <template #janela="{ itens, detalhes }">
            <ul class="max-h-48 overflow-y-auto list-disc pl-4 text-xs space-y-0.5" data-lista-selecao>
              <li v-for="c in itens" :key="c.id">
                {{ nomeCategoria(c) }}<span v-if="detalheTextoLote(detalhes?.[c.id])" class="text-muted-foreground" data-detalhe> ({{ detalheTextoLote(detalhes?.[c.id]) }})</span>
              </li>
            </ul>
            <p class="text-xs text-muted-foreground" data-aviso="em-uso">A categoria em uso não sai: continua na lista e pode ser desativada.</p>
          </template>
        </SelecaoLoteBarra>
      </template>
    </CadastrosTopo>

    <div v-if="erro" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive flex items-center gap-2" role="alert">
      <AlertCircle class="h-4 w-4 shrink-0" /> {{ erro }}
    </div>

    <!-- O fim do Excluir: "2 excluídas" e, em vermelho, as recusadas com o motivo. -->
    <SelecaoLoteResultado :selecao="selecao" />
    <!-- Excluir o que não pode: a oferta de desativar as recusadas que ainda estão ativas. -->
    <div v-if="recusadasAtivas.length" class="flex items-center gap-2 rounded border px-3 py-2 text-xs" role="status" data-aviso="desativar-recusadas">
      <span class="min-w-0 flex-1">
        {{ recusadasAtivas.length === 1 ? 'A categoria que não pôde sair pode ser desativada: fica no cadastro, como inativa.' : `As ${recusadasAtivas.length} categorias que não puderam sair podem ser desativadas: ficam no cadastro, como inativas.` }}
      </span>
      <button type="button" class="btn btn-sm h-6 shrink-0 py-0" data-acao="desativar-recusadas" @click="desativarRecusadas">
        Desativar
      </button>
    </div>

    <!-- Tabela no padrão do tema (.tabela-padrao), uma moldura só. Quatro fileiras no topo (Cadastros ›
         Cadastros › Financeiro › Contas, M-1116): a partir de 1024px rola por dentro, com o cabeçalho preso. -->
    <div ref="moldura" class="rounded border-[0.75px] overflow-x-auto scroll-pt-10 lg:overflow-auto lg:max-h-[max(240px,calc(100vh-390px))]">
      <table class="tabela-padrao w-full border-collapse" data-tabela-categorias-financeiras>
        <thead class="sticky top-0 z-10">
          <tr>
            <!-- A caixinha de seleção na 1ª coluna (cabeçalho vazio). -->
            <th class="h-[34px] w-8 px-2 py-[5px]" aria-label="Seleção" data-coluna="selecao"></th>
            <th
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="h-[34px] min-w-[96px] px-2 py-[5px]"
              :class="ESQUERDA.includes(c.chave) ? 'text-left' : 'text-center'"
              v-bind="cabecalhoDaColuna(c.chave)"
            >{{ c.rotulo }}</th>
          </tr>
        </thead>
        <tbody>
          <!-- Ocupa também a coluna da caixinha. -->
          <tr v-if="nenhumaLinha">
            <td :colspan="totalColunas" class="py-6 text-center text-muted-foreground">
              {{ carregando ? 'Carregando...' : lido && !categorias.length ? 'Nenhuma categoria cadastrada' : 'Nenhuma linha' }}
            </td>
          </tr>
          <!-- A linha nova, no alto. -->
          <tr v-if="novo" data-linha="novo">
            <td class="h-[34px] w-8 px-2 py-0 text-center" data-coluna="selecao"></td>
            <td
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="relative h-[34px] whitespace-nowrap px-2 py-0"
              :class="ESQUERDA.includes(c.chave) ? 'text-left' : 'text-center'"
              :data-celula="c.chave"
            >
              <input
                v-if="c.chave === 'nome'"
                v-model="novo.nome"
                type="text"
                size="1"
                maxlength="100"
                autocomplete="off"
                :readonly="salvando"
                placeholder="Categoria *"
                aria-label="Categoria *"
                class="h-6 w-full min-w-0 rounded border bg-background px-1 text-left text-xs"
                data-novo-campo="nome"
                @keydown.enter="salvarNovo"
              />
              <PopoverRoot v-else-if="c.chave === 'grupo'" :open="menuDe('grupo', novo)" @update:open="abrirMenu('grupo', novo, $event)">
                <PopoverTrigger
                  class="h-6 w-full rounded border bg-background px-1"
                  :class="{ 'text-muted-foreground': !novo.grupo_id }"
                  :disabled="salvando"
                  data-novo-grupo
                >
                  {{ novo.grupo || 'Grupo' }}
                </PopoverTrigger>
                <PopoverPortal>
                  <PopoverContent side="bottom" align="start" :side-offset="4" :collision-padding="8" data-menu-grupo class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 text-xs shadow-lg">
                    <input v-model="buscaGrupo" type="text" autocomplete="off" placeholder="buscar grupo..." aria-label="Buscar grupo" class="mb-1 h-7 w-full rounded border bg-background px-1.5 text-xs" />
                    <div class="max-h-[240px] overflow-y-auto">
                      <label class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50">
                        <input type="checkbox" class="size-4 shrink-0 accent-primary" :checked="!novo.grupo_id" @change="escolherGrupo(novo, null)" />
                        <span class="text-muted-foreground">Sem grupo</span>
                      </label>
                      <label v-for="g in gruposPara(novo)" v-show="passaBusca([g.nome], buscaGrupo)" :key="g.id" class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50" :title="g.nome">
                        <input type="checkbox" class="size-4 shrink-0 accent-primary" :checked="g.id === novo.grupo_id" @change="escolherGrupo(novo, ($event.target as HTMLInputElement).checked ? g : null)" />
                        <span class="truncate">{{ g.nome }}</span>
                      </label>
                    </div>
                  </PopoverContent>
                </PopoverPortal>
              </PopoverRoot>
              <PopoverRoot v-else-if="c.chave === 'tipo'" :open="menuDe('tipo', novo)" @update:open="abrirMenu('tipo', novo, $event)">
                <PopoverTrigger
                  class="h-6 w-full rounded border bg-background px-1"
                  :class="{ 'text-muted-foreground': !novo.tipo_id }"
                  :disabled="salvando"
                  data-novo-tipo
                >
                  {{ novo.tipo_id ? `${novo.tipo_nome} *` : 'Tipo *' }}
                </PopoverTrigger>
                <PopoverPortal>
                  <PopoverContent side="bottom" align="start" :side-offset="4" :collision-padding="8" data-menu-tipo class="z-[70] max-h-[var(--reka-popover-content-available-height)] w-44 max-w-[calc(100vw-16px)] overflow-y-auto rounded-md border bg-background p-2 text-xs shadow-lg">
                    <label v-for="t in tiposPara(novo)" :key="t.id" class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50" :title="t.nome">
                      <input type="checkbox" class="size-4 shrink-0 accent-primary" :checked="t.id === novo.tipo_id" @change="escolherTipo(novo, t)" />
                      <span class="truncate">{{ t.nome }}</span>
                    </label>
                  </PopoverContent>
                </PopoverPortal>
              </PopoverRoot>
              <!-- Ativa (marcada) e, ao lado, Salvar e Cancelar. -->
              <div v-else-if="c.chave === 'ativa'" class="flex items-center justify-center gap-1">
                <input v-model="novo.ativa" type="checkbox" class="size-4 shrink-0 accent-primary" :disabled="salvando" aria-label="Ativa" data-novo-ativa />
                <button type="button" class="btn btn-sm btn-primary h-6 shrink-0 py-0" data-acao="salvar" :disabled="salvando" @click="salvarNovo">Salvar</button>
                <button type="button" class="btn btn-sm h-6 shrink-0 py-0" data-acao="cancelar" :disabled="salvando" @click="cancelarNovo">Cancelar</button>
              </div>
            </td>
          </tr>
          <template v-for="g in secoes" :key="g.tipo">
            <!-- A linha de grupo do padrão (uma célula só, sem caixinha). -->
            <tr :data-grupo="g.tipo">
              <td :colspan="totalColunas" class="px-3 py-1.5 text-left text-[11px] font-bold tracking-[0.55px] text-muted-foreground border-b border-border">{{ g.titulo }}</td>
            </tr>
            <tr v-for="row in g.linhas" :key="row.id" :data-linha="row.id">
              <!-- A caixinha só marca (não abre campo). -->
              <td class="h-[34px] w-8 px-2 py-0 text-center" data-coluna="selecao" @click.stop>
                <SelecaoLoteCaixa :selecao="selecao" :item="row" />
              </td>
              <td
                v-for="c in colunasVisiveis"
                :key="c.chave"
                class="relative h-[34px] whitespace-nowrap px-2 py-0"
                :class="ESQUERDA.includes(c.chave) ? 'text-left' : 'text-center'"
                :data-celula="c.chave"
              >
                <!-- A Categoria: a célula com o campo por cima, que só aparece no foco. -->
                <template v-if="c.chave === 'nome'">
                  {{ row.nome || VAZIO }}
                  <label class="absolute inset-0 flex cursor-text items-center px-0.5">
                    <input
                      type="text"
                      maxlength="100"
                      autocomplete="off"
                      aria-label="Categoria"
                      class="h-6 w-full rounded border border-ring bg-background px-1 text-left text-xs opacity-0 outline-none focus:opacity-100"
                      @focus="preencher(row, $event)"
                      @blur="aoSair(row, $event)"
                      @keydown.enter="sair"
                      @keydown.esc="preencher(row, $event); sair($event)"
                    />
                  </label>
                </template>
                <PopoverRoot v-else-if="c.chave === 'grupo'" :open="menuDe('grupo', row)" @update:open="abrirMenu('grupo', row, $event)">
                  <PopoverTrigger class="h-[33px] w-full">{{ textoDe(row, 'grupo') || VAZIO }}</PopoverTrigger>
                  <PopoverPortal>
                    <PopoverContent side="bottom" align="center" :side-offset="4" :collision-padding="8" data-menu-grupo class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 text-xs shadow-lg">
                      <input v-model="buscaGrupo" type="text" autocomplete="off" placeholder="buscar grupo..." aria-label="Buscar grupo" class="mb-1 h-7 w-full rounded border bg-background px-1.5 text-xs" />
                      <div class="max-h-[240px] overflow-y-auto">
                        <label class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50">
                          <input type="checkbox" class="size-4 shrink-0 accent-primary" :checked="!row.grupo_id" @change="escolherGrupo(row, null)" />
                          <span class="text-muted-foreground">Sem grupo</span>
                        </label>
                        <label v-for="gr in gruposPara(row)" v-show="passaBusca([gr.nome], buscaGrupo)" :key="gr.id" class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50" :title="gr.nome">
                          <input type="checkbox" class="size-4 shrink-0 accent-primary" :checked="gr.id === row.grupo_id" @change="escolherGrupo(row, ($event.target as HTMLInputElement).checked ? gr : null)" />
                          <span class="truncate">{{ gr.nome }}</span>
                        </label>
                      </div>
                    </PopoverContent>
                  </PopoverPortal>
                </PopoverRoot>
                <PopoverRoot v-else-if="c.chave === 'tipo'" :open="menuDe('tipo', row)" @update:open="abrirMenu('tipo', row, $event)">
                  <PopoverTrigger class="h-[33px] w-full">{{ textoDe(row, 'tipo') || VAZIO }}</PopoverTrigger>
                  <PopoverPortal>
                    <PopoverContent side="bottom" align="center" :side-offset="4" :collision-padding="8" data-menu-tipo class="z-[70] max-h-[var(--reka-popover-content-available-height)] w-44 max-w-[calc(100vw-16px)] overflow-y-auto rounded-md border bg-background p-2 text-xs shadow-lg">
                      <label v-for="t in tiposPara(row)" :key="t.id" class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50" :title="t.nome">
                        <input type="checkbox" class="size-4 shrink-0 accent-primary" :checked="t.id === row.tipo_id" @change="escolherTipo(row, t)" />
                        <span class="truncate">{{ t.nome }}</span>
                      </label>
                    </PopoverContent>
                  </PopoverPortal>
                </PopoverRoot>
                <PopoverRoot v-else-if="c.chave === 'ativa'" :open="menuDe('ativa', row)" @update:open="abrirMenu('ativa', row, $event)">
                  <PopoverTrigger class="h-[33px] w-full">{{ textoDe(row, 'ativa') }}</PopoverTrigger>
                  <PopoverPortal>
                    <PopoverContent side="bottom" align="center" :side-offset="4" :collision-padding="8" data-menu-ativa class="z-[70] w-28 rounded-md border bg-background p-2 text-xs shadow-lg">
                      <label v-for="op in [true, false]" :key="String(op)" class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50">
                        <input type="checkbox" class="size-4 shrink-0 accent-primary" :checked="op === row.ativa" @change="escolherAtiva(row, op)" />
                        <span>{{ op ? 'Sim' : 'Não' }}</span>
                      </label>
                    </PopoverContent>
                  </PopoverPortal>
                </PopoverRoot>
              </td>
            </tr>
          </template>
        </tbody>
      </table>
    </div>
  </div>
</template>
