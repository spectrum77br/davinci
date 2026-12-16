<script setup lang="ts">
// Cadastros › Usuários grupos, a janela do grupo (08/12/2026): o nome, a descrição e as telas que
// o grupo libera (Ver / Editar / Excluir por tela, com a cascata de sempre: excluir liga editar e
// ver; editar liga ver). É a matriz que ficava na página de cada pessoa, agora uma por grupo.
//   - grupo novo: "Copiar as telas de" preenche as caixinhas com o que uma pessoa abre hoje (dá
//     para ajustar antes de salvar; a pessoa NÃO entra no grupo por isso);
//   - grupo que já tem pessoas: antes de gravar a tela confere (PATCH ?so_conferir=true) e mostra o
//     que cada pessoa ganha e perde; só grava depois do "Salvar assim";
//   - 09/12/2026 (Marco: "dar a flexibilidade de telas e ver as colunas das tabelas, de uma forma
//     simples de visualizar e ativar"): a lista abre só com as telas LIGADAS do grupo ("Todas"
//     mostra as outras, e a busca acha pelo nome); a tela que tem tabela ganha o botão "Colunas",
//     que abre as colunas dela em etiquetas (clicar liga ou desliga) e a caixa do Layout. O que
//     fica gravado e como vale para a pessoa: apps/api/app/services/acesso_colunas.py. A coluna
//     "Linha" (tudo · nada) saiu: marcar Excluir liga os três e desmarcar Ver desliga os três;
//   - as duas telas do e-mail (`foraDosGrupos`) não aparecem: quem liga é Atendimento › E-mail ›
//     Administração, por pessoa. As telas que o servidor conhece e esta lista não mostra ficam como
//     estão (a matriz inteira volta para o servidor).
import { computed, reactive, ref } from 'vue'
import { ChevronDown, ChevronRight, Loader2, Lock, Save, Search, X } from 'lucide-vue-next'
import { RESOURCE_GROUPS, RESOURCE_LABELS } from '~/composables/useCan'
import {
  ACOES, TITULO_DA_ACAO, colunasDesligadas, colunasParaGravar, comCascata, comColuna, contagemDasColunas, dicaDoLayout, erroDaApi,
  escolhaDaTabela, legendaDoLayout, resumoDaTabela, resumoDasMudancas, telasLigadas,
  type Acao, type ColunasDoGrupo, type Grupo, type Matriz, type MudancaDaPessoa, type TabelaDoGrupo,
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
const descricao = ref(props.grupo?.descricao ?? '')
const vazia = () => ({ view: false, edit: false, delete: false })
function matrizDe(origem: Record<string, any> | null | undefined): Matriz {
  // As telas de grupo do servidor, mais as que a origem já traz (nenhuma se perde ao gravar).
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

// Só as telas que o servidor aceita em grupo, nas seções do menu de sempre.
const dentro = computed(() => new Set(props.telas))
const secoes = computed(() => RESOURCE_GROUPS
  .map((g) => ({ label: g.label, telas: g.resources.filter((r) => dentro.value.has(r)) }))
  .filter((g) => g.telas.length))
const mostradas = computed(() => secoes.value.flatMap((g) => g.telas))
const ligadas = computed(() => telasLigadas(matriz, mostradas.value))

// ── O que a lista mostra: só as ligadas (o começo, no grupo que já tem telas) ou todas; e a busca.
// A tela desligada agora não some na hora (`fixas`: as que estavam à vista ao escolher "Ligadas").
const modo = ref<'ligadas' | 'todas'>(props.grupo && ligadas.value ? 'ligadas' : 'todas')
const buscaTela = ref('')
const fixas = ref(new Set(mostradas.value.filter((t) => matriz[t]?.view)))
function mostrar(qual: 'ligadas' | 'todas') {
  modo.value = qual
  fixas.value = new Set(mostradas.value.filter((t) => matriz[t]?.view))
}
const aVista = (t: string) =>
  (modo.value === 'todas' || !!matriz[t]?.view || fixas.value.has(t)) && passaBusca([RESOURCE_LABELS[t as keyof typeof RESOURCE_LABELS] ?? t], buscaTela.value)
const secoesNaTela = computed(() => secoes.value
  .map((g) => ({ label: g.label, telas: g.telas.filter(aVista) }))
  .filter((g) => g.telas.length))
const telasNaTela = computed(() => secoesNaTela.value.flatMap((g) => g.telas))

function marcar(tela: string, acao: Acao, ligar: boolean) {
  matriz[tela] = comCascata(matriz[tela], acao, ligar)
  if (!matriz[tela].view) abertas.value = abertas.value.filter((t) => t !== tela)
  conferido.value = null
}
// "todas · nenhuma" do cabeçalho: as telas que estão à vista na lista.
function coluna(acao: Acao, ligar: boolean) {
  for (const t of telasNaTela.value) marcar(t, acao, ligar)
}

// ── As colunas das tabelas (09/12/2026) ───────────────────────────────
// `colunas`: a escolha do grupo por tabela (só o que foge do padrão vai para o servidor).
const colunas = reactive<ColunasDoGrupo>(JSON.parse(JSON.stringify(props.grupo?.colunas ?? {})))
const tabelasDaTela = computed(() => {
  const m = new Map<string, TabelaDoGrupo[]>()
  for (const t of props.tabelas ?? []) m.set(t.tela, [...(m.get(t.tela) ?? []), t])
  return m
})
const paraGravar = computed(() => colunasParaGravar(colunas, props.tabelas ?? [], matriz))
const colunasOriginais = JSON.stringify(colunasParaGravar(props.grupo?.colunas ?? {}, props.tabelas ?? [], props.grupo?.permissoes ?? {}))
const colunasMudaram = computed(() => JSON.stringify(paraGravar.value) !== colunasOriginais)
const desligadas = computed(() => colunasDesligadas(colunas, props.tabelas ?? [], matriz))
// As telas com o quadro das colunas aberto (vários de uma vez).
const abertas = ref<string[]>([])
function abrirColunas(tela: string) {
  abertas.value = abertas.value.includes(tela) ? abertas.value.filter((t) => t !== tela) : [...abertas.value, tela]
}
const escolha = (t: TabelaDoGrupo) => escolhaDaTabela(colunas, t.chave)
const ligada = (t: TabelaDoGrupo, chave: string) => !escolha(t).ocultas.includes(chave)
function ligarColuna(t: TabelaDoGrupo, chave: string, ligar: boolean) {
  colunas[t.chave] = comColuna(t, escolha(t), chave, ligar)
}
// "Marcar todas" e "Limpar", como no menu Layout das tabelas.
function marcarTodas(t: TabelaDoGrupo, sim: boolean) {
  colunas[t.chave] = { ocultas: sim ? [] : t.colunas.map((c) => c.chave), sem_layout: escolha(t).sem_layout }
}
function comLayout(t: TabelaDoGrupo, sim: boolean) {
  colunas[t.chave] = { ocultas: escolha(t).ocultas, sem_layout: !sim }
}
const resumoDasTabelas = (tela: string) => (tabelasDaTela.value.get(tela) ?? []).map((t) => resumoDaTabela(t, escolha(t))).join(' · ')
const temFechado = (tela: string) => (tabelasDaTela.value.get(tela) ?? []).some((t) => !!paraGravar.value[t.chave])

// Grupo novo: as caixinhas como o que a pessoa escolhida abre hoje.
const copiarDe = ref('')
function copiar() {
  const pessoa = props.pessoas.find((p) => p.id === copiarDe.value)
  Object.assign(matriz, matrizDe(pessoa?.permissions))
  mostrar(pessoa && ligadas.value ? 'ligadas' : 'todas')
}

// O que muda para as pessoas do grupo (só aparece quando alguma muda): a tela pede o "Salvar assim".
const conferido = ref<MudancaDaPessoa[] | null>(null)
const salvando = ref(false)
const erro = ref<string | null>(null)
async function salvar() {
  if (salvando.value) return
  erro.value = null
  if (!nome.value.trim()) { erro.value = 'Dê um nome ao grupo.'; return }
  salvando.value = true
  try {
    const corpo = { nome: nome.value, descricao: descricao.value, permissoes: { ...matriz }, colunas: paraGravar.value }
    if (!props.grupo) {
      await api('/api/acesso/grupos', { method: 'POST', body: corpo })
    } else {
      const url = `/api/acesso/grupos/${props.grupo.id}`
      if (telasMudaram.value && props.grupo.pessoas.length && !conferido.value) {
        const r = await api<{ mudancas: MudancaDaPessoa[] }>(url, { method: 'PATCH', query: { so_conferir: true }, body: { permissoes: corpo.permissoes } })
        if (r.mudancas.length) {
          conferido.value = r.mudancas // mostra e espera o "Salvar assim"
          return
        }
      }
      // Só vai o que mudou: as telas (com as colunas, que as seguem), só as colunas, ou só o nome.
      const soNome = { nome: corpo.nome, descricao: corpo.descricao }
      await api(url, { method: 'PATCH', body: telasMudaram.value ? corpo : colunasMudaram.value ? { ...soNome, colunas: corpo.colunas } : soNome })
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
</script>

<template>
  <div
    class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
    role="dialog"
    aria-modal="true"
    :aria-label="grupo ? `Editar o grupo ${grupo.nome}` : 'Novo grupo'"
    data-grupo-editar
    @click.self="fechar"
  >
    <form class="flex max-h-[92vh] w-full max-w-3xl flex-col rounded-lg border bg-background shadow-lg" @submit.prevent="salvar">
      <div class="flex items-start justify-between gap-3 border-b px-5 py-4">
        <div class="min-w-0">
          <h2 class="truncate font-semibold">{{ grupo ? grupo.nome : 'Novo grupo' }}</h2>
          <p class="text-xs text-muted-foreground" data-grupo-resumo>
            {{ ligadas }} {{ ligadas === 1 ? 'tela ligada' : 'telas ligadas' }}<template v-if="desligadas"> · {{ desligadas }} {{ desligadas === 1 ? 'coluna desligada' : 'colunas desligadas' }}</template><template v-if="grupo"> · {{ grupo.pessoas.length }} {{ grupo.pessoas.length === 1 ? 'pessoa' : 'pessoas' }}</template>
          </p>
        </div>
        <button type="button" class="rounded p-1 hover:bg-muted" aria-label="Fechar" @click="fechar"><X class="size-4" /></button>
      </div>

      <div class="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4">
        <div class="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <label class="text-xs">Nome *<input v-model="nome" type="text" maxlength="60" autocomplete="off" placeholder="ex.: Vendas" :class="CAMPO" data-campo="nome" /></label>
          <label class="text-xs">Descrição<input v-model="descricao" type="text" maxlength="200" autocomplete="off" placeholder="para que serve o grupo" :class="CAMPO" data-campo="descricao" /></label>
        </div>
        <label v-if="!grupo && pessoas.length" class="block text-xs sm:w-1/2">Copiar as telas de
          <select v-model="copiarDe" :class="CAMPO" data-campo="copiar" @change="copiar">
            <option value="">— começar em branco —</option>
            <option v-for="p in pessoas" :key="p.id" :value="p.id">{{ p.nome }}</option>
          </select>
          <span class="mt-1 block text-[11px] text-muted-foreground">Preenche as caixinhas com o que a pessoa abre hoje; ela não entra no grupo por isso.</span>
        </label>
        <p v-if="grupo?.pessoas.length" class="text-xs text-muted-foreground" data-grupo-pessoas>
          No grupo: {{ grupo.pessoas.map((p) => p.nome).join(', ') }}. Quem entra e quem sai: Cadastros › Usuários, clique na pessoa.
        </p>

        <!-- O que a lista mostra: as ligadas (o começo) ou todas, e a busca pelo nome da tela. -->
        <div class="flex flex-wrap items-center gap-2" data-grupo-filtro>
          <div class="inline-flex overflow-hidden rounded border border-input text-xs" role="group" aria-label="Telas à vista">
            <button
              type="button"
              class="h-7 px-2.5"
              :class="modo === 'ligadas' ? 'bg-primary text-primary-foreground' : 'bg-background hover:bg-muted'"
              :aria-pressed="modo === 'ligadas'"
              data-modo="ligadas"
              @click="mostrar('ligadas')"
            >Ligadas ({{ ligadas }})</button>
            <button
              type="button"
              class="h-7 border-l border-input px-2.5"
              :class="modo === 'todas' ? 'bg-primary text-primary-foreground' : 'bg-background hover:bg-muted'"
              :aria-pressed="modo === 'todas'"
              data-modo="todas"
              @click="mostrar('todas')"
            >Todas ({{ mostradas.length }})</button>
          </div>
          <div class="relative min-w-[180px] max-w-xs flex-1">
            <Search class="pointer-events-none absolute left-2 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
            <input v-model="buscaTela" type="text" autocomplete="off" placeholder="buscar tela..." aria-label="Buscar tela" class="h-7 w-full rounded border border-input bg-background py-0 pl-7 pr-2 text-sm" data-campo="busca-tela" />
          </div>
        </div>

        <div class="overflow-x-auto rounded border-[0.75px]">
          <table class="tabela-padrao w-full border-collapse" data-grupo-telas>
            <thead>
              <tr>
                <th class="px-2 py-[5px] text-left">Tela</th>
                <th v-for="a in ACOES" :key="a" class="w-24 px-2 py-[5px] text-center">
                  {{ TITULO_DA_ACAO[a] }}
                  <span class="block text-[10px] font-normal">
                    <button type="button" class="underline" :data-coluna-todas="a" @click="coluna(a, true)">todas</button>
                    ·
                    <button type="button" class="underline" :data-coluna-nenhuma="a" @click="coluna(a, false)">nenhuma</button>
                  </span>
                </th>
                <th class="w-44 px-2 py-[5px] text-left">Colunas das tabelas</th>
              </tr>
            </thead>
            <tbody>
              <tr v-if="!secoesNaTela.length">
                <td :colspan="ACOES.length + 2" class="px-2 py-4 text-center text-xs text-muted-foreground" data-grupo-vazio>
                  {{ buscaTela.trim() ? 'Nenhuma tela com esse nome.' : 'Nenhuma tela ligada: escolha "Todas" para ligar.' }}
                </td>
              </tr>
              <template v-for="g in secoesNaTela" :key="g.label">
                <tr>
                  <td :colspan="ACOES.length + 2" class="bg-muted/40 px-2 py-1 text-left text-[10px] font-semibold uppercase tracking-[0.12em] text-muted-foreground">{{ g.label }}</td>
                </tr>
                <template v-for="t in g.telas" :key="t">
                  <tr :data-tela="t">
                    <td class="px-2 py-1 text-left">{{ RESOURCE_LABELS[t] }}</td>
                    <td v-for="a in ACOES" :key="a" class="px-2 py-1 text-center">
                      <input
                        type="checkbox"
                        class="size-4 accent-primary"
                        :checked="matriz[t]?.[a]"
                        :aria-label="`${TITULO_DA_ACAO[a]}: ${RESOURCE_LABELS[t]}`"
                        @change="marcar(t, a, ($event.target as HTMLInputElement).checked)"
                      />
                    </td>
                    <td class="px-2 py-1 text-left text-[11px]">
                      <button
                        v-if="tabelasDaTela.has(t)"
                        type="button"
                        class="inline-flex max-w-full items-center gap-1 rounded border px-1.5 py-0.5"
                        :class="temFechado(t) ? 'border-primary text-primary' : 'border-input hover:bg-muted'"
                        :disabled="!matriz[t]?.view"
                        :aria-expanded="abertas.includes(t)"
                        :title="matriz[t]?.view ? 'Escolher as colunas que o grupo vê nesta tela' : 'Ligue o Ver para escolher as colunas'"
                        :data-colunas-de="t"
                        @click="abrirColunas(t)"
                      >
                        <ChevronDown v-if="abertas.includes(t)" class="size-3 shrink-0" /><ChevronRight v-else class="size-3 shrink-0" />
                        <span class="truncate">{{ matriz[t]?.view ? resumoDasTabelas(t) : 'Colunas' }}</span>
                      </button>
                    </td>
                  </tr>
                  <tr v-if="abertas.includes(t) && matriz[t]?.view" :data-colunas-quadro="t">
                    <td :colspan="ACOES.length + 2" class="space-y-2 bg-muted/20 px-3 py-2 text-left">
                      <!-- As caixinhas no desenho do menu Layout das tabelas (pedido do Marco, 09/12/2026). -->
                      <div v-for="tab in tabelasDaTela.get(t)" :key="tab.chave" class="rounded-md border bg-background p-2" :data-tabela="tab.chave">
                        <div class="flex min-h-6 flex-wrap items-center gap-x-[6px] px-1 text-xs">
                          <span class="mr-1 font-semibold">{{ tab.nome }}</span>
                          <button type="button" class="text-primary hover:underline" data-acao="colunas-marcar-todas" @click="marcarTodas(tab, true)">Marcar todas</button>
                          <span class="text-muted-foreground">·</span>
                          <button type="button" class="text-primary hover:underline" data-acao="colunas-limpar" @click="marcarTodas(tab, false)">Limpar</button>
                          <span class="ml-auto text-muted-foreground" data-tabela-resumo>{{ contagemDasColunas(tab, escolha(tab)) }} colunas à vista</span>
                        </div>
                        <div class="columns-2 gap-x-4 border-t pt-1 sm:columns-3 md:columns-4">
                          <label
                            v-for="c in tab.colunas"
                            :key="c.chave"
                            class="flex h-6 cursor-pointer break-inside-avoid items-center gap-2 rounded px-1 text-xs hover:bg-muted/50"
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
        <p class="text-[11px] text-muted-foreground">
          Ver abre a tela; Editar e Excluir liberam mexer nela (marcar Excluir liga os três; desmarcar Ver desliga os três). Em Colunas, marque as que o grupo vê, como no Layout: a desmarcada some da tabela para quem está só neste grupo (quem está em outro grupo que a mostra continua vendo), e as com cadeado o servidor nem envia. As caixas de e-mail de cada pessoa seguem em Atendimento › E-mail › Administração.
        </p>

        <div v-if="conferido" class="space-y-1 rounded border border-amber-500/50 bg-amber-500/10 px-3 py-2 text-xs" role="status" data-grupo-conferido>
          <p class="font-semibold">Com estas telas, {{ conferido.length === 1 ? '1 pessoa do grupo muda' : `${conferido.length} pessoas do grupo mudam` }}:</p>
          <p v-for="m in conferido" :key="m.id" :data-muda="m.id">
            <span class="font-medium">{{ m.nome }}</span>
            <template v-if="m.ganha.length"> — passa a ter: {{ resumoDasMudancas(m.ganha, RESOURCE_LABELS) }}</template>
            <template v-if="m.perde.length"> — <span class="text-destructive">deixa de ter: {{ resumoDasMudancas(m.perde, RESOURCE_LABELS) }}</span></template>
          </p>
        </div>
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
