<script setup lang="ts">
// Cadastros › Usuários grupos, a janela do grupo (08/12/2026): o nome, a descrição e as telas que
// o grupo libera (Ver / Editar / Excluir por tela, com a cascata de sempre: excluir liga editar e
// ver; editar liga ver). É a matriz que ficava na página de cada pessoa, agora uma por grupo.
//   - grupo novo: "Copiar as telas de" preenche as caixinhas com o que uma pessoa abre hoje (dá
//     para ajustar antes de salvar; a pessoa NÃO entra no grupo por isso);
//   - grupo que já tem pessoas: antes de gravar a tela confere (PATCH ?so_conferir=true) e mostra o
//     que cada pessoa ganha e perde; só grava depois do "Salvar assim";
//   - as duas telas do e-mail (`foraDosGrupos`) não aparecem: quem liga é Atendimento › E-mail ›
//     Administração, por pessoa. As telas que o servidor conhece e esta lista não mostra ficam como
//     estão (a matriz inteira volta para o servidor).
import { computed, reactive, ref } from 'vue'
import { Loader2, Save, X } from 'lucide-vue-next'
import { RESOURCE_GROUPS, RESOURCE_LABELS } from '~/composables/useCan'
import {
  ACOES, TITULO_DA_ACAO, comCascata, erroDaApi, resumoDasMudancas, telasLigadas,
  type Acao, type Grupo, type Matriz, type MudancaDaPessoa,
} from '~/lib/acessoGrupos'

type PessoaParaCopiar = { id: string, nome: string, permissions: Record<string, any> }

const props = defineProps<{
  grupo: Grupo | null // null = grupo novo
  telas: readonly string[]
  pessoas: readonly PessoaParaCopiar[]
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

function marcar(tela: string, acao: Acao, ligar: boolean) {
  matriz[tela] = comCascata(matriz[tela], acao, ligar)
  conferido.value = null
}
function linha(tela: string, ligar: boolean) {
  matriz[tela] = ligar ? { view: true, edit: true, delete: true } : vazia()
  conferido.value = null
}
function coluna(acao: Acao, ligar: boolean) {
  for (const t of mostradas.value) matriz[t] = comCascata(matriz[t], acao, ligar)
  conferido.value = null
}

// Grupo novo: as caixinhas como o que a pessoa escolhida abre hoje.
const copiarDe = ref('')
function copiar() {
  const pessoa = props.pessoas.find((p) => p.id === copiarDe.value)
  Object.assign(matriz, matrizDe(pessoa?.permissions))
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
    const corpo = { nome: nome.value, descricao: descricao.value, permissoes: { ...matriz } }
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
      await api(url, { method: 'PATCH', body: telasMudaram.value ? corpo : { nome: corpo.nome, descricao: corpo.descricao } })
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
            {{ ligadas }} {{ ligadas === 1 ? 'tela ligada' : 'telas ligadas' }}<template v-if="grupo"> · {{ grupo.pessoas.length }} {{ grupo.pessoas.length === 1 ? 'pessoa' : 'pessoas' }}</template>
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
          No grupo: {{ grupo.pessoas.map((p) => p.nome).join(', ') }}. Quem entra e quem sai: Cadastros › Usuários, Editar.
        </p>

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
                <th class="w-28 px-2 py-[5px] text-center">Linha</th>
              </tr>
            </thead>
            <tbody>
              <template v-for="g in secoes" :key="g.label">
                <tr>
                  <td :colspan="ACOES.length + 2" class="bg-muted/40 px-2 py-1 text-left text-[10px] font-semibold uppercase tracking-[0.12em] text-muted-foreground">{{ g.label }}</td>
                </tr>
                <tr v-for="t in g.telas" :key="t" :data-tela="t">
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
                  <td class="px-2 py-1 text-center text-[11px]">
                    <button type="button" class="text-primary hover:underline" @click="linha(t, true)">tudo</button>
                    ·
                    <button type="button" class="text-primary hover:underline" @click="linha(t, false)">nada</button>
                  </td>
                </tr>
              </template>
            </tbody>
          </table>
        </div>
        <p class="text-[11px] text-muted-foreground">
          Ver abre a tela; Editar e Excluir liberam mexer nela (marcar Excluir liga Editar e Ver). As caixas de e-mail de cada pessoa seguem em Atendimento › E-mail › Administração.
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
