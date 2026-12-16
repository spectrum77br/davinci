<script setup lang="ts">
// Cadastros › Usuários › Grupos, a janela do grupo. M-964 (Prévia 167, 16/12/2026): a lista comprida de telas virou
// uma ÁRVORE na ordem do menu, com Ver | Editar | Excluir em cada aba e em cada subaba (lib/acessoGrupos: ARVORE).
//   - a caixinha da aba marca e desmarca a mesma coluna em todas as subabas; com só algumas marcadas, o traço. A
//     cascata é a de sempre: Excluir liga Editar e Ver; Editar liga Ver; tirar o Ver tira os três;
//   - a setinha abre e fecha; a aba sem nada marcado começa fechada; a busca abre o que achar;
//   - 16/12/2026 (Eduardo: "é para colocar do ladinho, igual em pedidos"): as subabas de DENTRO de uma subaba (Cadastros ›
//     Contas: Celular, E-mail…) não são mais linhas embaixo: ficam num botão ao lado, como o das colunas, que abre um
//     quadro com o Ver, o Editar e o Excluir de cada uma;
//   - a subaba só do administrador mostra "—" e "só administrador" e fica fora da conta da aba;
//   - o que se grava são as chaves de sempre. As que não têm linha aqui (anuncios, reembolso, garantias_cpf…) vão
//     e voltam como vieram, e quem salva sem mexer não manda nada para o servidor;
//   - Colunas das tabelas (09/12/2026): o que o grupo vê de cada tabela, na linha da subaba. O que fica gravado e
//     como vale para a pessoa: apps/api/app/services/acesso_colunas.py;
//   - grupo novo: "Copiar as telas de" preenche as caixinhas com o que uma pessoa abre hoje (ela NÃO entra no grupo);
//   - grupo que já tem pessoas: antes de gravar a tela confere (PATCH ?so_conferir=true) e mostra o que cada uma
//     ganha e perde; só grava depois do "Salvar assim".
// A descrição do grupo saiu da tela; a gravada fica como está.
import { computed, reactive, ref } from 'vue'
import { ChevronDown, ChevronRight, Loader2, Lock, Save, Search, X } from 'lucide-vue-next'
import { RESOURCE_LABELS } from '~/composables/useCan'
import {
  ACOES, ARVORE, TITULO_DA_ACAO, aoMarcar, blocosDaTabela, caixinhasDe, chavesDaTabela, colunasParaGravar, comBloco, comColuna, contagemDasColunas, dicaDoLayout, erroDaApi,
  escolhaDaTabela, legendaDoLayout, linhasDoQuadro, marcaDa, marcaDoBloco, nomesPelaArvore, notaDa, resumoDaTabela, resumoDasMudancas, resumoDasSubabas,
  type Acao, type BlocoDeColunas, type ColunasDoGrupo, type Grupo, type Linha, type Matriz, type MudancaDaPessoa, type TabelaDoGrupo,
} from '~/lib/acessoGrupos'
import { passaBusca } from '~/lib/importacaoFiltros'

type PessoaParaCopiar = { id: string, nome: string, permissions: Record<string, any> }

const props = defineProps<{
  grupo: Grupo | null // null = grupo novo
  telas: readonly string[]
  pessoas: readonly PessoaParaCopiar[]
  // As tabelas com colunas que um grupo pode desligar (a lista vem do servidor).
  tabelas?: readonly TabelaDoGrupo[]
}>()
const emit = defineEmits<{ (e: 'fechar'): void, (e: 'salvo'): void }>()
const { api } = useApi()

const nome = ref(props.grupo?.nome ?? '')
const usuarios = computed(() => (props.grupo?.pessoas ?? []).map((p) => p.nome).sort((a, b) => a.localeCompare(b, 'pt-BR')).join(', '))

// TODAS as telas de grupo do servidor, também as que a árvore não mostra: nenhuma se perde ao gravar.
const vazia = () => ({ view: false, edit: false, delete: false })
function matrizDe(origem: Record<string, any> | null | undefined): Matriz {
  const m: Matriz = {}
  for (const t of props.telas) {
    const p = origem?.[t]
    m[t] = typeof p === 'object' && p ? { view: !!p.view, edit: !!p.edit, delete: !!p.delete } : vazia()
  }
  return m
}
const matriz = reactive<Matriz>(matrizDe(props.grupo?.permissoes))
const original = JSON.stringify(matriz)
const telasMudaram = computed(() => JSON.stringify(matriz) !== original)

// ── A árvore à vista ──────────────────────────────────────────────────
/** Começa aberta a aba com alguma subaba marcada; os quadros das subabas de dentro começam fechados (o botão diz quantas). */
const abertasNoComeco = () => new Set(ARVORE.flatMap((s) => s.abas).filter((aba) => aba.dentro && marcaDa(matriz, aba, 'view') !== 'nao').map((aba) => aba.id))
const abertas = ref(abertasNoComeco())
const buscaTela = ref('')
const buscando = computed(() => !!buscaTela.value.trim())
const estaAberta = (l: Linha) => buscando.value || abertas.value.has(l.id)
function abrirOuFechar(l: Linha) {
  if (!abertas.value.delete(l.id)) abertas.value.add(l.id)
}
// A busca olha o caminho inteiro: achar a aba traz as subabas dela, achar a subaba traz a aba.
const achou = (l: Linha): boolean => passaBusca([l.id], buscaTela.value) || (l.dentro ?? []).some(achou)
type LinhaNaTela = { l: Linha, nivel: number, tab?: TabelaDoGrupo }
const naTela = (l: Linha, nivel: number): LinhaNaTela => ({ l, nivel, tab: props.tabelas?.find((t) => t.chave === l.tabela) })
function aVista(abas: readonly Linha[]): LinhaNaTela[] {
  return abas.filter(achou).flatMap((aba) => [naTela(aba, 0), ...(aba.dentro && estaAberta(aba) ? aba.dentro.filter(achou).map((l) => naTela(l, 1)) : [])])
}
// O quadro das subabas, em duas metades lado a lado (a ordem desce a primeira e continua na segunda). Na busca, só as achadas.
function metadesDoQuadro(l: Linha) {
  const todas = linhasDoQuadro(l).filter((x) => achou(x.l))
  const meio = Math.ceil(todas.length / 2)
  return todas.length > 3 ? [todas.slice(0, meio), todas.slice(meio)] : [todas]
}
const secoesNaTela = computed(() => ARVORE.map((s) => ({ secao: s.secao, linhas: aVista(s.abas) })).filter((s) => s.linhas.length))

function marcar(l: Linha, acao: Acao, ligar: boolean) {
  Object.assign(matriz, aoMarcar(matriz, l, acao, ligar))
  conferido.value = null
}
// O texto de sempre da permissão (o que cada caixinha faz) fica na dica do mouse.
const dica = (l: Linha) => (l.chave ? RESOURCE_LABELS[l.chave] : undefined)
const NOMES = nomesPelaArvore(RESOURCE_LABELS)

// ── As colunas das tabelas (09/12/2026) ───────────────────────────────
// `colunas`: a escolha do grupo por tabela (só o que foge do padrão vai para o servidor).
const colunas = reactive<ColunasDoGrupo>(JSON.parse(JSON.stringify(props.grupo?.colunas ?? {})))
const paraGravar = computed(() => colunasParaGravar(colunas, props.tabelas ?? [], matriz))
const colunasOriginais = JSON.stringify(colunasParaGravar(props.grupo?.colunas ?? {}, props.tabelas ?? [], props.grupo?.permissoes ?? {}))
const colunasMudaram = computed(() => JSON.stringify(paraGravar.value) !== colunasOriginais)
// As tabelas com o quadro das colunas aberto (várias de uma vez); sem o Ver da tela, o quadro não aparece.
const quadros = ref(new Set<string>())
function abrirColunas(t: TabelaDoGrupo) {
  if (!quadros.value.delete(t.chave)) quadros.value.add(t.chave)
}
const abreATela = (t: TabelaDoGrupo) => !!matriz[t.tela]?.view
const quadroAberto = (t: TabelaDoGrupo) => quadros.value.has(t.chave) && abreATela(t)
const escolha = (t: TabelaDoGrupo) => escolhaDaTabela(colunas, t.chave)
const ligada = (t: TabelaDoGrupo, chave: string) => !escolha(t).ocultas.includes(chave)
function ligarColuna(t: TabelaDoGrupo, chave: string, ligar: boolean) {
  colunas[t.chave] = comColuna(t, escolha(t), chave, ligar)
}
// O título do bloco (Pedido, Estoque, Logística…) marca e desmarca as colunas dele, como no Layout da tela.
function ligarBloco(t: TabelaDoGrupo, b: BlocoDeColunas, ligar: boolean) {
  colunas[t.chave] = comBloco(t, escolha(t), b, ligar)
}
// "Marcar todas" e "Limpar", como no menu Layout das tabelas.
function marcarTodas(t: TabelaDoGrupo, sim: boolean) {
  colunas[t.chave] = { ocultas: sim ? [] : chavesDaTabela(t), sem_layout: escolha(t).sem_layout }
}
function comLayout(t: TabelaDoGrupo, sim: boolean) {
  colunas[t.chave] = { ocultas: escolha(t).ocultas, sem_layout: !sim }
}

// Grupo novo: as caixinhas como o que a pessoa escolhida abre hoje.
const copiarDe = ref('')
function copiar() {
  Object.assign(matriz, matrizDe(props.pessoas.find((p) => p.id === copiarDe.value)?.permissions))
  abertas.value = abertasNoComeco()
}

// O que muda para as pessoas do grupo (só aparece quando alguma muda): a tela pede o "Salvar assim".
const conferido = ref<MudancaDaPessoa[] | null>(null)
const salvando = ref(false)
const erro = ref<string | null>(null)
async function salvar() {
  if (salvando.value) return
  erro.value = null
  const novoNome = nome.value.trim()
  if (!novoNome) { erro.value = 'Dê um nome ao grupo.'; return }
  // Só vai o que mudou: o nome, as telas (com as colunas, que as seguem) ou só as colunas.
  const telas = { permissoes: { ...matriz }, colunas: paraGravar.value }
  const corpo = props.grupo
    ? {
        ...(novoNome !== props.grupo.nome ? { nome: novoNome } : {}),
        ...(telasMudaram.value ? telas : colunasMudaram.value ? { colunas: telas.colunas } : {}),
      }
    : { nome: novoNome, ...telas }
  if (!Object.keys(corpo).length) { emit('fechar'); return }
  salvando.value = true
  try {
    if (!props.grupo) {
      await api('/api/acesso/grupos', { method: 'POST', body: corpo })
    } else {
      const url = `/api/acesso/grupos/${props.grupo.id}`
      if (telasMudaram.value && props.grupo.pessoas.length && !conferido.value) {
        const r = await api<{ mudancas: MudancaDaPessoa[] }>(url, { method: 'PATCH', query: { so_conferir: true }, body: { permissoes: telas.permissoes } })
        if (r.mudancas.length) {
          conferido.value = r.mudancas // mostra e espera o "Salvar assim"
          return
        }
      }
      await api(url, { method: 'PATCH', body: corpo })
    }
    emit('salvo')
    emit('fechar')
  } catch (e) {
    erro.value = erroDaApi(e, 'Não consegui salvar o grupo.')
  } finally {
    salvando.value = false
  }
}
function fechar() {
  if (!salvando.value) emit('fechar')
}
const CAMPO = 'h-8 w-full rounded border border-input bg-background px-2 text-sm'
const RECUO = ['pl-2', 'pl-7']
const RECUO_DO_QUADRO = ['', 'pl-4', 'pl-8']
const BOTAO_AO_LADO = 'inline-flex max-w-full items-center gap-1 whitespace-nowrap rounded border px-1.5 py-0.5'
</script>

<template>
  <div
    class="fixed inset-0 z-50 !mt-0 flex items-center justify-center bg-black/40 p-4"
    role="dialog"
    aria-modal="true"
    :aria-label="grupo ? `Editar o grupo ${grupo.nome}` : 'Novo grupo'"
    data-grupo-editar
    @click.self="fechar"
  >
    <form class="flex max-h-[92vh] w-full max-w-4xl flex-col rounded-lg border bg-background shadow-lg" @submit.prevent="salvar">
      <div class="flex items-start justify-between gap-3 border-b px-5 py-4">
        <div class="min-w-0">
          <h2 class="truncate font-semibold">{{ grupo ? grupo.nome : 'Novo grupo' }}</h2>
          <p v-if="grupo" class="text-xs text-muted-foreground" data-grupo-usuarios>{{ usuarios || 'Nenhum usuário' }}</p>
        </div>
        <button type="button" class="rounded p-1 hover:bg-muted" aria-label="Fechar" @click="fechar"><X class="size-4" /></button>
      </div>

      <div class="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4">
        <div class="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <label class="text-xs">Nome *<input v-model="nome" type="text" maxlength="60" autocomplete="off" placeholder="ex.: Vendas" :class="CAMPO" data-campo="nome" /></label>
          <label v-if="!grupo && pessoas.length" class="text-xs" title="Preenche as caixinhas com o que a pessoa abre hoje; ela não entra no grupo por isso.">Copiar as telas de
            <select v-model="copiarDe" :class="CAMPO" data-campo="copiar" @change="copiar">
              <option value="">— começar em branco —</option>
              <option v-for="p in pessoas" :key="p.id" :value="p.id">{{ p.nome }}</option>
            </select>
          </label>
        </div>
        <div class="relative max-w-xs">
          <Search class="pointer-events-none absolute left-2 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
          <input v-model="buscaTela" type="text" autocomplete="off" placeholder="buscar tela..." aria-label="Buscar tela" class="h-7 w-full rounded border border-input bg-background py-0 pl-7 pr-2 text-sm" data-campo="busca-tela" />
        </div>

        <div class="overflow-x-auto rounded border-[0.75px]">
          <table class="tabela-padrao w-full border-collapse" data-grupo-telas>
            <thead>
              <tr>
                <th class="px-2 py-[5px] text-left">Tela</th>
                <th v-for="a in ACOES" :key="a" class="w-12 px-1 py-[5px] text-center sm:w-16">{{ TITULO_DA_ACAO[a] }}</th>
                <th class="w-80 px-2 py-[5px] text-left">Subabas e colunas</th>
              </tr>
            </thead>
            <tbody>
              <tr v-if="!secoesNaTela.length">
                <td :colspan="ACOES.length + 2" class="px-2 py-4 text-center text-xs text-muted-foreground" data-grupo-vazio>Nenhuma tela com esse nome.</td>
              </tr>
              <template v-for="s in secoesNaTela" :key="s.secao">
                <tr>
                  <td :colspan="ACOES.length + 2" class="bg-muted/40 px-2 py-1 text-left text-[10px] font-semibold uppercase tracking-[0.12em] text-muted-foreground" data-secao>{{ s.secao }}</td>
                </tr>
                <template v-for="{ l, nivel, tab } in s.linhas" :key="l.id">
                  <tr class="h-[30px]" :data-linha="l.id" :data-nivel="nivel">
                    <td class="min-w-40 py-0 pr-2 text-left sm:whitespace-nowrap" :class="[RECUO[nivel], nivel ? '' : 'font-semibold']" :title="dica(l)">
                      <div class="flex flex-wrap items-center gap-x-2" :class="l.dentro && !nivel ? '' : 'pl-[18px]'">
                        <button
                          v-if="l.dentro && !nivel"
                          type="button"
                          class="inline-flex items-center gap-1 text-left hover:underline"
                          :aria-expanded="estaAberta(l)"
                          :disabled="buscando"
                          data-acao="abrir-linha"
                          @click="abrirOuFechar(l)"
                        >
                          <ChevronDown v-if="estaAberta(l)" class="size-3.5 shrink-0" /><ChevronRight v-else class="size-3.5 shrink-0" />{{ l.nome }}
                        </button>
                        <span v-else>{{ l.nome }}</span>
                        <span v-if="notaDa(matriz, l)" class="text-[11px] font-normal text-muted-foreground" data-nota>{{ notaDa(matriz, l) }}</span>
                      </div>
                    </td>
                    <td v-for="a in ACOES" :key="a" class="px-1 py-0 text-center" :data-acao-da-linha="a">
                      <input
                        v-if="caixinhasDe(l, a).length"
                        type="checkbox"
                        class="size-4 accent-primary align-middle"
                        :checked="marcaDa(matriz, l, a) === 'sim'"
                        :indeterminate.prop="marcaDa(matriz, l, a) === 'parte'"
                        :aria-label="`${TITULO_DA_ACAO[a]}: ${l.id}`"
                        @change="marcar(l, a, ($event.target as HTMLInputElement).checked)"
                      />
                      <span v-else class="text-muted-foreground">—</span>
                    </td>
                    <td class="px-2 py-0.5 text-left text-[11px]">
                      <div class="flex flex-wrap items-center gap-1">
                        <span v-if="l.inclui" class="text-muted-foreground" title="As abas de dentro, que abrem todas com esta caixinha" data-inclui>{{ l.inclui }}</span>
                        <button
                          v-if="nivel && l.dentro"
                          type="button"
                          :class="[BOTAO_AO_LADO, linhasDoQuadro(l).some((x) => x.l.chave && marcaDa(matriz, x.l, 'view') === 'sim') ? 'border-primary text-primary' : 'border-input hover:bg-muted']"
                          :aria-expanded="estaAberta(l)"
                          :disabled="buscando"
                          :title="`Escolher o que o grupo abre dentro de ${l.nome}`"
                          :data-subabas-de="l.id"
                          @click="abrirOuFechar(l)"
                        >
                          <ChevronDown v-if="estaAberta(l)" class="size-3 shrink-0" /><ChevronRight v-else class="size-3 shrink-0" />
                          <span class="truncate">{{ resumoDasSubabas(matriz, l) }}</span>
                        </button>
                        <button
                          v-if="tab"
                          type="button"
                          :class="[BOTAO_AO_LADO, paraGravar[tab.chave] ? 'border-primary text-primary' : 'border-input hover:bg-muted']"
                          :disabled="!abreATela(tab)"
                          :aria-expanded="quadroAberto(tab)"
                          :title="abreATela(tab) ? 'Escolher as colunas que o grupo vê nesta tela' : 'Ligue o Ver para escolher as colunas'"
                          :data-colunas-de="tab.chave"
                          @click="abrirColunas(tab)"
                        >
                          <ChevronDown v-if="quadroAberto(tab)" class="size-3 shrink-0" /><ChevronRight v-else class="size-3 shrink-0" />
                          <span class="truncate">{{ abreATela(tab) ? resumoDaTabela(tab, escolha(tab)) : 'Colunas' }}</span>
                        </button>
                      </div>
                    </td>
                  </tr>
                  <!-- As subabas de dentro: o quadro que o botão ao lado abre, cada uma com as caixinhas dela. -->
                  <tr v-if="nivel && l.dentro && estaAberta(l)" :data-subabas-quadro="l.id">
                    <td :colspan="ACOES.length + 2" class="bg-muted/20 px-3 py-2 text-left">
                      <div class="grid grid-cols-1 gap-x-8 rounded-md border bg-background p-2 text-xs" :class="metadesDoQuadro(l).length > 1 ? 'sm:grid-cols-2' : 'sm:max-w-md'">
                        <div v-for="(metade, i) in metadesDoQuadro(l)" :key="i">
                          <div class="h-5 grid-cols-[minmax(0,1fr)_repeat(3,3rem)] items-center border-b text-[11px] font-semibold" :class="i ? 'hidden sm:grid' : 'grid'">
                            <span class="truncate">{{ i ? '' : l.nome }}</span>
                            <span v-for="a in ACOES" :key="a" class="text-center">{{ TITULO_DA_ACAO[a] }}</span>
                          </div>
                          <div v-for="x in metade" :key="x.l.id" class="grid min-h-6 grid-cols-[minmax(0,1fr)_repeat(3,3rem)] items-center rounded py-0.5 hover:bg-muted/50" :data-linha="x.l.id" :data-nivel="x.nivel + 2" :title="dica(x.l)">
                            <span class="min-w-0 leading-tight" :class="[RECUO_DO_QUADRO[x.nivel], x.l.dentro ? 'font-medium' : '']">{{ x.l.nome }}<span v-if="x.l.inclui" class="ml-1.5 text-[11px] text-muted-foreground" data-inclui>{{ x.l.inclui }}</span><span v-if="notaDa(matriz, x.l)" class="ml-1.5 text-[11px] font-normal text-muted-foreground" data-nota>{{ notaDa(matriz, x.l) }}</span></span>
                            <span v-for="a in ACOES" :key="a" class="text-center" :data-acao-da-linha="a">
                              <input
                                v-if="caixinhasDe(x.l, a).length"
                                type="checkbox"
                                class="size-4 accent-primary align-middle"
                                :checked="marcaDa(matriz, x.l, a) === 'sim'"
                                :indeterminate.prop="marcaDa(matriz, x.l, a) === 'parte'"
                                :aria-label="`${TITULO_DA_ACAO[a]}: ${x.l.id}`"
                                @change="marcar(x.l, a, ($event.target as HTMLInputElement).checked)"
                              />
                              <span v-else class="text-muted-foreground">—</span>
                            </span>
                          </div>
                        </div>
                      </div>
                    </td>
                  </tr>
                  <tr v-if="tab && quadroAberto(tab)" :data-colunas-quadro="tab.chave">
                    <td :colspan="ACOES.length + 2" class="bg-muted/20 px-3 py-2 text-left">
                      <!-- As caixinhas no desenho do menu Layout das tabelas (pedido do Marco, 09/12/2026). -->
                      <div class="rounded-md border bg-background p-2" :data-tabela="tab.chave">
                        <div class="flex min-h-6 flex-wrap items-center gap-x-[6px] px-1 text-xs">
                          <span class="mr-1 font-semibold">{{ tab.nome }}</span>
                          <button type="button" class="text-primary hover:underline" data-acao="colunas-marcar-todas" @click="marcarTodas(tab, true)">Marcar todas</button>
                          <span class="text-muted-foreground">·</span>
                          <button type="button" class="text-primary hover:underline" data-acao="colunas-limpar" @click="marcarTodas(tab, false)">Limpar</button>
                          <span class="ml-auto text-muted-foreground" data-tabela-resumo>{{ contagemDasColunas(tab, escolha(tab)) }} colunas à vista</span>
                        </div>
                        <div class="columns-2 gap-x-4 border-t pt-1 sm:columns-3 md:columns-4">
                          <!-- 16/12/2026: nos mesmos blocos do Layout da tela (lib/acessoGrupos, blocosDaTabela); tabela sem blocos, a lista corrida. -->
                          <div v-for="b in blocosDaTabela(tab)" :key="b.nome" :class="b.nome ? 'break-inside-avoid pb-2' : 'contents'" :role="b.nome ? 'group' : undefined" :aria-label="b.nome || undefined" :data-bloco="b.nome || undefined">
                            <label v-if="b.nome" class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 text-xs font-semibold hover:bg-muted/50" :title="`Marcar ou desmarcar todas as colunas de ${b.nome}`">
                              <input
                                type="checkbox"
                                class="size-4 shrink-0 accent-primary"
                                :checked="marcaDoBloco(b, escolha(tab)) === 'sim'"
                                :indeterminate.prop="marcaDoBloco(b, escolha(tab)) === 'parte'"
                                data-bloco-todas
                                @change="ligarBloco(tab, b, ($event.target as HTMLInputElement).checked)"
                              />
                              <span class="truncate">{{ b.nome }}</span>
                            </label>
                            <template v-for="c in b.colunas" :key="c.chave">
                            <label
                              class="flex h-6 cursor-pointer break-inside-avoid items-center gap-2 rounded px-1 text-xs hover:bg-muted/50"
                              :class="b.nome && 'pl-7'"
                              :title="c.servidor ? 'Desmarcada, o servidor nem envia este dado.' : undefined"
                            >
                              <input
                                type="checkbox"
                                class="size-4 shrink-0 accent-primary"
                                :checked="ligada(tab, c.chave)"
                                :data-coluna="c.chave"
                                @change="ligarColuna(tab, c.chave, ($event.target as HTMLInputElement).checked)"
                              />
                              <span class="truncate">{{ c.rotulo }}</span>
                              <Lock v-if="c.servidor" class="size-3 shrink-0 text-muted-foreground" aria-label="o servidor corta" />
                            </label>
                            <!-- 16/12/2026: as opções do Filtrar da coluna (os grupos do Monitorar), embaixo dela; com a coluna
                                 desligada elas não valem e ficam apagadas. -->
                              <div v-if="c.opcoes?.length" class="break-inside-avoid" :data-opcoes-de="c.chave" role="group" :aria-label="`Filtrar ${c.rotulo}`">
                                <label
                                  v-for="o in c.opcoes"
                                  :key="o.chave"
                                  class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 text-xs hover:bg-muted/50"
                                  :class="[b.nome ? 'pl-12' : 'pl-7', !ligada(tab, c.chave) && 'opacity-50']"
                                  :title="`Filtrar ${c.rotulo}: desmarcada, a pessoa não vê esta opção nem os pedidos dela nesta coluna.`"
                                >
                                  <input
                                    type="checkbox"
                                    class="size-4 shrink-0 accent-primary"
                                    :checked="ligada(tab, o.chave)"
                                    :disabled="!ligada(tab, c.chave)"
                                    :data-opcao="o.chave"
                                    @change="ligarColuna(tab, o.chave, ($event.target as HTMLInputElement).checked)"
                                  />
                                  <span class="truncate">{{ o.rotulo }}</span>
                                </label>
                              </div>
                            </template>
                          </div>
                        </div>
                        <!-- Tabela de colunas paradas (sem o botão Layout na tela): não há Layout para tirar. -->
                        <label
                          v-if="tab.layout !== false"
                          class="mt-1 flex h-6 cursor-pointer items-center gap-2 border-t px-1 pt-1 text-xs"
                          :title="dicaDoLayout(tab)"
                        >
                          <input type="checkbox" class="size-4 shrink-0 accent-primary" :checked="!escolha(tab).sem_layout" data-campo="layout" @change="comLayout(tab, ($event.target as HTMLInputElement).checked)" />
                          <span>A pessoa usa o Layout nesta tabela</span>
                        </label>
                        <!-- 11/12/2026: na Pedidos a caixinha também é a trava do pessoal do Controle de Estoque (lib/acessoGrupos, legendaDoLayout). -->
                        <p v-if="tab.layout !== false && legendaDoLayout(tab)" class="pb-1 pl-7 pr-1 text-[11px] leading-snug text-muted-foreground" data-layout-legenda>{{ legendaDoLayout(tab) }}</p>
                      </div>
                    </td>
                  </tr>
                </template>
              </template>
            </tbody>
          </table>
        </div>
      </div>

      <!-- Fora da parte que rola: a árvore é comprida, e a conferência tem de ficar à vista ao clicar em Salvar. -->
      <div v-if="conferido" class="max-h-[30vh] shrink-0 space-y-1 overflow-y-auto border-t border-amber-500/50 bg-amber-500/10 px-5 py-2 text-xs" role="status" data-grupo-conferido>
        <p class="font-semibold">Com estas telas, {{ conferido.length === 1 ? '1 pessoa do grupo muda' : `${conferido.length} pessoas do grupo mudam` }}:</p>
        <p v-for="m in conferido" :key="m.id" :data-muda="m.id">
          <span class="font-medium">{{ m.nome }}</span>
          <template v-if="m.ganha.length"> — passa a ter: {{ resumoDasMudancas(m.ganha, NOMES) }}</template>
          <template v-if="m.perde.length"> — <span class="text-destructive">deixa de ter: {{ resumoDasMudancas(m.perde, NOMES) }}</span></template>
        </p>
      </div>

      <div class="flex flex-wrap items-center justify-end gap-2 border-t px-5 py-3">
        <p v-if="erro" role="alert" class="mr-auto min-w-0 flex-1 text-xs text-destructive" data-grupo-erro>{{ erro }}</p>
        <button type="button" class="btn btn-sm h-8 py-0" :disabled="salvando" @click="fechar">Cancelar</button>
        <button type="submit" class="btn btn-sm btn-primary h-8 py-0" :disabled="salvando" data-acao="salvar">
          <Loader2 v-if="salvando" class="mr-1 size-3.5 animate-spin" /><Save v-else class="mr-1 size-3.5" /> {{ conferido ? 'Salvar assim' : 'Salvar' }}
        </button>
      </div>
    </form>
  </div>
</template>
