<script setup lang="ts">
// Cadastros › Envios Threema › Grupos (tarefa 16, C7). Um grupo é uma lista
// de pessoas e contatos externos que vários envios usam ("Estoque e NF",
// "Robô da Margem"...). Mudar o grupo muda quem recebe em todos os envios que
// o usam — por isso cada um mostra "usado em N envios". Grupo em uso não se
// apaga (a API responde 409 com a lista). Só admin.
//
// M-558 (Harry 07/12/2026, pedido do dono; regra 18, a peça comum da M-550): sem a coluna Ações
// (lápis e lixeira da linha). A caixinha de seleção vem na 1ª coluna; clicar na linha abre o
// formulário do lápis. Na barra da página (pages/envios-threema.vue): Ligar a emergência |
// + Incluir (o formulário do "Novo grupo", que saiu) e, à direita, Selecionar todos | lixeira |
// "7 grupos · 0 selecionados" ×. A lixeira abre "Excluir selecionados" com o Uso de cada um, do
// servidor (POST /api/threema/grupos/excluir-varios no "só conferir": "usado em 4 envios" ou "não
// está em nenhum envio"; o Excluir liga quando ele chega). Só o Excluir apaga (cada grupo pelo
// DELETE de hoje): o em uso é recusado com a frase do 409, segue marcado, e o motivo aparece no
// aviso do fim. Só administrador (a dica de hoje). Trocar de sub-aba limpa a seleção (este painel
// sai da tela); não guarda entre páginas (não há páginas).
import { computed, onMounted, reactive, ref } from 'vue'
import { rotaDeLote, useSelecaoLote } from '~/composables/useSelecaoLote'
import type { GrupoOut, Pessoas, RefSel } from '~/lib/enviosThreema'

const emit = defineEmits<{ (e: 'mudou'): void }>()
const { api } = useApi()
const isAdmin = useIsAdmin()

const pessoas = ref<Pessoas | null>(null)
const carregando = ref(false)
const erro = ref<string | null>(null)
const msg = ref<string | null>(null)

async function carregar() {
  carregando.value = true
  try {
    pessoas.value = await api<Pessoas>('/api/threema/pessoas')
  } catch {
    erro.value = 'Não deu para carregar os grupos.'
  } finally {
    carregando.value = false
  }
}
onMounted(carregar)

const grupos = computed(() => pessoas.value?.grupos ?? [])

// formulário: novo (id null) ou editando um grupo
const aberto = ref(false)
const form = reactive({ id: null as string | null, nome: '', descricao: '', membros: [] as RefSel[] })
const salvando = ref(false)

function novo() {
  Object.assign(form, { id: null, nome: '', descricao: '', membros: [] })
  aberto.value = true
  erro.value = null
}
function editar(g: GrupoOut) {
  Object.assign(form, {
    id: g.id,
    nome: g.nome,
    descricao: g.descricao || '',
    membros: g.membros.map((m) => ({ tipo: m.tipo, id: m.id, nome: m.nome })),
  })
  aberto.value = true
  erro.value = null
}

async function salvar() {
  if (!form.nome.trim() || salvando.value) return
  salvando.value = true
  erro.value = null
  msg.value = null
  const body = {
    nome: form.nome,
    descricao: form.descricao.trim() || null,
    membros: form.membros.map(({ tipo, id }) => ({ tipo, id })),
  }
  try {
    if (form.id) await api(`/api/threema/grupos/${form.id}`, { method: 'PATCH', body })
    else await api('/api/threema/grupos', { method: 'POST', body })
    aberto.value = false
    msg.value = form.id ? 'Grupo salvo.' : 'Grupo criado.'
    await carregar()
    emit('mudou')
  } catch (e: any) {
    erro.value = e?.data?.detail?.message || 'Não deu para salvar o grupo.'
  } finally {
    salvando.value = false
  }
}

function usadoEm(g: GrupoOut): string {
  const n = new Set(g.usado_em.map((u) => u.chave)).size
  if (!n) return 'não está em nenhum envio'
  return `usado em ${n} ${n === 1 ? 'envio' : 'envios'}`
}

// ---------------------------------------------------------------- M-558: incluir/excluir vários
const rotaLote = rotaDeLote<GrupoOut>({ api, url: '/api/threema/grupos/excluir-varios', idDe: (g) => g.id })
const selecao = useSelecaoLote<GrupoOut>({
  itens: grupos,
  idDe: (g) => g.id,
  nomeDe: (g) => g.nome,
  singular: 'grupo',
  plural: 'grupos',
  genero: 'o',
  total: () => grupos.value.length,
  excluir: {
    pode: isAdmin,
    dica: 'Só administrador',
    detalhe: rotaLote.detalhe,
    lote: rotaLote.lote,
  },
  // A releitura (e a lista de envios da página, como depois do apagar de antes).
  aoTerminar: async () => {
    erro.value = null
    msg.value = null
    await carregar()
    emit('mudou')
  },
})
// Clicar na linha abre o formulário do lápis (só o administrador, como o lápis de antes).
function abrirLinha(g: GrupoOut) {
  if (isAdmin.value) editar(g)
}
// M-416: o botão da barra fica na página (pages/envios-threema.vue); M-558: o "+ Incluir" chama o
// `novo` e a barra da peça usa a `selecao` daqui.
defineExpose({ novo, selecao })
</script>

<template>
  <div class="space-y-3">
    <p class="text-sm text-muted-foreground" data-texto-grupos>
      Mudar um grupo muda na hora quem recebe em todos os envios do DaVinci que o usam. Nos
      envios do Mac, só passa a valer quando o Mac ler o Cadastro (até lá eles usam a lista do Mac).
    </p>
    <p v-if="erro" class="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950/30 dark:text-red-300" data-erro>{{ erro }}</p>
    <p v-if="msg" class="rounded-md border border-emerald-300 bg-emerald-50 px-3 py-2 text-sm text-emerald-800 dark:bg-emerald-950/30 dark:text-emerald-300">{{ msg }}</p>
    <!-- M-558: o fim do Excluir — "2 excluídos" e, em vermelho, os recusados com o motivo. -->
    <SelecaoLoteResultado :selecao="selecao" />

    <div v-if="aberto" class="space-y-2 rounded-md border p-3" data-form-grupo>
      <label class="block text-sm">
        Nome
        <input v-model="form.nome" maxlength="80" class="mt-1 h-9 w-full rounded-md border bg-background px-2 text-sm" />
      </label>
      <label class="block text-sm">
        Descrição
        <input v-model="form.descricao" maxlength="500" class="mt-1 h-9 w-full rounded-md border bg-background px-2 text-sm" />
      </label>
      <div class="text-sm">Quem está no grupo</div>
      <EnviosThreemaSeletor v-model="form.membros" :pessoas="pessoas" :tipos="['usuario', 'contato']" />
      <div class="flex gap-2">
        <button type="button" class="h-9 rounded-md bg-primary px-4 text-sm text-primary-foreground disabled:opacity-50" :disabled="!form.nome.trim() || salvando" @click="salvar">
          {{ form.id ? 'Salvar' : 'Criar grupo' }}
        </button>
        <button type="button" class="h-9 rounded-md border px-3 text-sm" @click="aberto = false">cancelar</button>
      </div>
    </div>

    <!-- M-558: sem a coluna Ações; a caixinha de seleção na 1ª coluna (cabeçalho vazio). Clicar
         na linha (menos na caixinha) abre o formulário do lápis; pelo teclado, Tab até a linha e
         Enter. -->
    <div class="table-card overflow-x-auto">
      <table class="w-full text-sm">
        <thead>
          <tr><th class="w-8" aria-label="Seleção" data-coluna="selecao" /><th class="text-left">Grupo</th><th class="text-left">Quem está</th><th class="text-left">Uso</th></tr>
        </thead>
        <tbody>
          <tr v-if="!carregando && pessoas && !grupos.length">
            <td colspan="4" class="py-6 text-center text-muted-foreground">Nenhum grupo ainda.</td>
          </tr>
          <tr
            v-for="g in grupos"
            :key="g.id"
            :data-grupo="g.id"
            class="align-top"
            :class="{ 'cursor-pointer': isAdmin }"
            :tabindex="isAdmin ? 0 : undefined"
            @click="abrirLinha(g)"
            @keydown.enter.self="abrirLinha(g)"
          >
            <td class="text-center" data-coluna="selecao" @click.stop>
              <SelecaoLoteCaixa :selecao="selecao" :item="g" />
            </td>
            <td>
              <div class="font-medium">{{ g.nome }}</div>
              <div v-if="g.descricao" class="text-xs text-muted-foreground">{{ g.descricao }}</div>
            </td>
            <td class="text-xs">
              <span v-if="!g.membros.length" class="text-red-700 dark:text-red-400">ninguém</span>
              <span v-for="(m, i) in g.membros" :key="i" :class="m.valido ? '' : 'text-amber-700 dark:text-amber-400'">
                {{ m.nome }}<span v-if="!m.valido"> ({{ m.aviso }})</span><span v-if="i < g.membros.length - 1">, </span>
              </span>
            </td>
            <td class="text-xs text-muted-foreground" :title="g.usado_em.map((u) => u.nome).join(', ')">{{ usadoEm(g) }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
