<script setup lang="ts">
// Cadastros › Envios Threema › Contatos externos (tarefa 16, C7): quem recebe
// aviso sem login no DaVinci (ex.: "Roma"). É a mesma lista do seletor da
// Ouvidoria › Robôs e do Informar. O ID aparece só com as 2 primeiras letras;
// ID que já é de alguém de Usuários é recusado ("já é de Fulano": escolha a
// pessoa). Contato em uso (num envio ou grupo, ou numa lista da configuração
// antiga, onde recebe de verdade hoje) não se apaga. Só admin.
//
// M-558 (Harry 07/12/2026, pedido do dono; regra 18, a peça comum da M-550): sem a coluna Ações
// (renomear, desativar/reativar e lixeira da linha) e sem o formulário de cima. A caixinha de
// seleção vem na 1ª coluna; clicar no nome abre o renomear de antes. Na barra da página
// (pages/envios-threema.vue): Ligar a emergência | + Incluir (a janela com os campos e as
// conferências do formulário de antes) e, à direita, Selecionar todos | Desativar | lixeira |
// "1 contato · 0 selecionados" ×. Desativar (como a lixeira): só inativos marcados, vira
// "Reativar"; misturados, age só nos ativos (os inativos ficam de fora, ainda marcados). A janela
// avisa, para cada ativo em uso, "<nome> está em N lista(s): vai parar de receber por elas" (do Uso
// da linha); um por um pelo PATCH de hoje (o mesmo registro); o resultado "N desativados" traz o
// aviso de hoje de cada um em uso. A lixeira abre "Excluir selecionados" com o Uso de cada um, do
// servidor (POST /api/threema/contatos/excluir-varios no "só conferir": as listas, ou "—"); só o
// Excluir apaga (cada um pelo DELETE de hoje): o em uso é recusado com a frase do 409 e segue
// marcado. Tudo só administrador (a dica de hoje). Trocar de sub-aba limpa a seleção.
import { computed, nextTick, onMounted, reactive, ref } from 'vue'
import { Plus, X } from 'lucide-vue-next'
import { numeroLote, rotaDeLote, useSelecaoLote, type AcaoLote, type SelecaoLote } from '~/composables/useSelecaoLote'
import {
  avisosDesativarContato, notaDesativadoContato, threemaIdValido, type ContatoOut, type Pessoas,
} from '~/lib/enviosThreema'

const emit = defineEmits<{ (e: 'mudou'): void }>()
const { api } = useApi()
const isAdmin = useIsAdmin()

const lista = ref<ContatoOut[]>([])
// Só depois de carregar a lista dá para dizer "nenhum contato" (se a
// consulta falhou, o vazio enganaria).
const carregou = ref(false)
const carregando = ref(false)
const erro = ref<string | null>(null)
const msg = ref<string | null>(null)

async function carregar() {
  carregando.value = true
  try {
    lista.value = (await api<Pessoas>('/api/threema/pessoas')).contatos
    carregou.value = true
  } catch {
    erro.value = 'Não deu para carregar os contatos.'
  } finally {
    carregando.value = false
  }
}
onMounted(carregar)

// ---------------------------------------------------------------- + Incluir (M-558: numa janela)
// Os campos e as conferências do formulário de antes: nome, ID no formato do Threema (8
// letras/números) e observação; a recusa do servidor ("já é de Fulano") aparece na janela.
const novo = reactive({ nome: '', threema_id: '', observacao: '' })
const idOk = computed(() => threemaIdValido(novo.threema_id))
const salvando = ref(false)
const incluindo = ref(false)
const erroIncluir = ref<string | null>(null)
const campoNome = ref<HTMLInputElement | null>(null)

function incluir() {
  if (!isAdmin.value) return
  Object.assign(novo, { nome: '', threema_id: '', observacao: '' })
  erroIncluir.value = null
  incluindo.value = true
  // O cursor já no Nome (e o Esc fecha a janela).
  nextTick(() => campoNome.value?.focus())
}
function fecharIncluir() {
  if (!salvando.value) incluindo.value = false
}

async function criar() {
  if (!novo.nome.trim() || !idOk.value || salvando.value) return
  salvando.value = true
  erroIncluir.value = null
  erro.value = null
  msg.value = null
  try {
    await api('/api/threema/contatos', {
      method: 'POST',
      body: { nome: novo.nome, threema_id: novo.threema_id, observacao: novo.observacao.trim() || null },
    })
    Object.assign(novo, { nome: '', threema_id: '', observacao: '' })
    incluindo.value = false
    msg.value = 'Contato cadastrado.'
    await carregar()
    emit('mudou')
  } catch (e: any) {
    erroIncluir.value = e?.data?.detail?.message || 'Não deu para cadastrar o contato.'
  } finally {
    salvando.value = false
  }
}

// ---------------------------------------------------------------- renomear (clicar no nome)
async function mudar(c: ContatoOut, body: Record<string, unknown>, ok: string) {
  erro.value = null
  msg.value = null
  try {
    await api(`/api/threema/contatos/${c.id}`, { method: 'PATCH', body })
    msg.value = ok
    await carregar()
    emit('mudou')
  } catch (e: any) {
    erro.value = e?.data?.detail?.message || 'Não deu para salvar o contato.'
  }
}
function renomear(c: ContatoOut) {
  if (!isAdmin.value) return
  const nome = prompt('Novo nome do contato:', c.nome)
  if (nome && nome.trim() && nome.trim() !== c.nome) mudar(c, { nome }, 'Nome trocado.')
}
const ORIGEM: Record<string, string> = { tela: 'cadastrado aqui', migracao: 'veio da Ouvidoria', semeadura: 'veio da semente' }

// ---------------------------------------------------------------- M-558: Desativar, Reativar e lixeira
// A recusa de um item sem chamar o servidor (a peça mostra o motivo e ele segue marcado).
function recusa(motivo: string): Error {
  return Object.assign(new Error(motivo), { data: { detail: { message: motivo } } })
}
const FICOU_DE_FORA = 'já estava inativo, ficou de fora.'
const JA_ATIVO = 'já estava ativo, ficou de fora.'

// "Desativar o contato marcado?"; misturados, só os ativos ("Desativar os 2 contatos ativos
// marcados? O inativo fica de fora (continua marcado).").
function fraseDesativar(itens: ContatoOut[]): string {
  const ativos = itens.filter((c) => c.ativo).length
  const fora = itens.length - ativos
  const ativo = fora ? ' ativo' : ''
  const alvo = ativos === 1 ? `o contato${ativo} marcado` : `os ${numeroLote(ativos)} contatos${ativo ? ' ativos' : ''} marcados`
  if (!fora) return `Desativar ${alvo}?`
  const resto = fora === 1 ? 'O inativo fica de fora (continua marcado).' : `Os ${numeroLote(fora)} inativos ficam de fora (continuam marcados).`
  return `Desativar ${alvo}? ${resto}`
}

// Um por um pelo PATCH de hoje (a mesma rota e o mesmo registro do "desativar"/"reativar" da linha
// de antes). O erro do servidor é a recusa do item (com a frase dele); o `api` é chamado direto.
const desativar: AcaoLote<ContatoOut> = {
  chave: 'desativar',
  rotulo: 'Desativar',
  pode: isAdmin,
  dica: 'Só administrador',
  andamento: true,
  frase: (itens) => fraseDesativar(itens),
  umPorUm: async (c) => {
    if (!c.ativo) throw recusa(FICOU_DE_FORA)
    await api(`/api/threema/contatos/${c.id}`, { method: 'PATCH', body: { ativo: false } })
    // O aviso de hoje ("está em 1 lista(s): desativado, para de receber por elas.").
    const nota = notaDesativadoContato(c)
    return nota ? { nota } : undefined
  },
}
const reativar: AcaoLote<ContatoOut> = {
  chave: 'reativar',
  rotulo: 'Reativar',
  pode: isAdmin,
  dica: 'Só administrador',
  andamento: true,
  umPorUm: async (c) => {
    if (c.ativo) throw recusa(JA_ATIVO)
    await api(`/api/threema/contatos/${c.id}`, { method: 'PATCH', body: { ativo: true } })
  },
}

const rotaLote = rotaDeLote<ContatoOut>({ api, url: '/api/threema/contatos/excluir-varios', idDe: (c) => c.id })
const selecao: SelecaoLote<ContatoOut> = useSelecaoLote<ContatoOut>({
  itens: lista,
  idDe: (c) => c.id,
  nomeDe: (c) => c.nome,
  singular: 'contato',
  plural: 'contatos',
  genero: 'o',
  total: () => lista.value.length,
  excluir: {
    pode: isAdmin,
    dica: 'Só administrador',
    detalhe: rotaLote.detalhe,
    lote: rotaLote.lote,
  },
  // Só inativos marcados: "Reativar"; senão (nenhum, só ativos ou misturados): "Desativar".
  extras: () => (soInativos() ? [reativar] : [desativar]),
  aoTerminar: async () => {
    erro.value = null
    msg.value = null
    await carregar()
    emit('mudou')
  },
})
function soInativos(): boolean {
  const marcados = selecao.selecionados
  return marcados.length > 0 && marcados.every((c) => !c.ativo)
}
// Os avisos da janela do Desativar, para cada ativo em uso (a página desenha, no slot da barra).
function avisos(acao: AcaoLote<ContatoOut> | null | undefined, itens: ContatoOut[]): string[] {
  return acao?.chave === 'desativar' ? itens.flatMap((c) => avisosDesativarContato(c)) : []
}
// O "+ Incluir" e a barra da peça ficam na página (pages/envios-threema.vue).
defineExpose({ incluir, selecao, avisos })
</script>

<template>
  <div class="space-y-3">
    <p class="text-sm text-muted-foreground">
      Quem recebe aviso e não tem login no DaVinci. Quem tem login vem de Configurações › Usuários.
    </p>
    <p v-if="erro" class="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950/30 dark:text-red-300" data-erro>{{ erro }}</p>
    <p v-if="msg" class="rounded-md border border-emerald-300 bg-emerald-50 px-3 py-2 text-sm text-emerald-800 dark:bg-emerald-950/30 dark:text-emerald-300">{{ msg }}</p>
    <!-- M-558: o fim do Desativar/Reativar/Excluir — "2 desativados" e, em vermelho, os recusados
         com o motivo; em cinza, o aviso de hoje de cada um em uso. -->
    <SelecaoLoteResultado :selecao="selecao" />

    <!-- M-558: sem a coluna Ações; a caixinha de seleção na 1ª coluna (cabeçalho vazio). O nome
         abre o renomear de antes. -->
    <div class="table-card overflow-x-auto">
      <table class="w-full text-sm">
        <thead>
          <tr><th class="w-8" aria-label="Seleção" data-coluna="selecao" /><th class="text-left">Contato</th><th class="text-left">ID</th><th class="text-left">Uso</th><th class="text-left">Situação</th></tr>
        </thead>
        <tbody>
          <tr v-if="!carregando && carregou && !lista.length">
            <td colspan="5" class="py-6 text-center text-muted-foreground">Nenhum contato externo.</td>
          </tr>
          <tr v-for="c in lista" :key="c.id" :data-contato="c.id" class="align-top" :class="{ 'text-muted-foreground': !c.ativo }">
            <td class="text-center" data-coluna="selecao">
              <SelecaoLoteCaixa :selecao="selecao" :item="c" />
            </td>
            <td>
              <button
                v-if="isAdmin"
                type="button"
                class="text-left font-medium hover:underline"
                :title="`Renomear ${c.nome}`"
                data-renomear
                @click="renomear(c)"
              >{{ c.nome }}</button>
              <div v-else class="font-medium">{{ c.nome }}</div>
              <div v-if="c.observacao" class="text-xs text-muted-foreground">{{ c.observacao }}</div>
              <div class="text-xs text-muted-foreground">{{ ORIGEM[c.origem] || c.origem }}</div>
              <div v-if="c.e_de_usuario" class="text-xs text-amber-700 dark:text-amber-400">o ID é de {{ c.e_de_usuario }} em Usuários</div>
            </td>
            <td class="text-xs">{{ c.threema_id }}</td>
            <td class="text-xs text-muted-foreground">
              {{ c.usado_em.length ? c.usado_em.map((u) => u.nome).join(', ') : '—' }}
            </td>
            <td class="text-xs">{{ c.ativo ? 'ativo' : 'inativo' }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- M-558: o "+ Incluir" da barra abre esta janela (no lugar do formulário de cima): os campos
         e as conferências de antes; Cadastrar só liga com nome e ID no formato. -->
    <div
      v-if="incluindo"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      data-janela="incluir-contato"
      @click.self="fecharIncluir"
    >
      <div
        class="w-full max-w-sm rounded-lg border border-border bg-background p-4 shadow-xl space-y-3"
        role="dialog"
        aria-modal="true"
        aria-label="Novo contato externo"
        @keydown.esc="fecharIncluir"
      >
        <div class="flex items-center justify-between">
          <h3 class="text-base font-semibold">Novo contato externo</h3>
          <button type="button" class="p-1 hover:bg-muted rounded" title="Fechar" data-acao="fechar-incluir" @click="fecharIncluir"><X class="h-4 w-4" /></button>
        </div>
        <div class="space-y-2" data-form-contato>
          <label class="block text-sm">
            Nome
            <input ref="campoNome" v-model="novo.nome" maxlength="80" class="mt-1 block h-9 w-full rounded-md border bg-background px-2 text-sm" data-campo="nome" />
          </label>
          <label class="block text-sm">
            ID do Threema
            <input v-model="novo.threema_id" maxlength="8" class="mt-1 block h-9 w-32 rounded-md border bg-background px-2 text-sm uppercase" placeholder="ABCD1234" data-campo="threema_id" />
          </label>
          <p v-if="novo.threema_id && !idOk" class="text-xs text-amber-700 dark:text-amber-400" data-id-invalido>
            O ID do Threema tem 8 letras/números.
          </p>
          <label class="block text-sm">
            Observação
            <input v-model="novo.observacao" maxlength="500" class="mt-1 block h-9 w-full rounded-md border bg-background px-2 text-sm" data-campo="observacao" />
          </label>
        </div>
        <p v-if="erroIncluir" class="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950/30 dark:text-red-300" data-erro>{{ erroIncluir }}</p>
        <div class="flex justify-end gap-2">
          <button type="button" class="btn btn-sm btn-ghost h-7 py-0" :disabled="salvando" data-acao="cancelar-incluir" @click="fecharIncluir">Cancelar</button>
          <button
            type="button"
            class="btn btn-sm btn-primary h-7 py-0"
            :disabled="!novo.nome.trim() || !idOk || salvando"
            data-acao="cadastrar-contato"
            @click="criar"
          ><Plus class="size-4 mr-1" /> Cadastrar</button>
        </div>
      </div>
    </div>
  </div>
</template>
