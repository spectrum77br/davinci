<script setup lang="ts">
// Janela do pagamento da DUIMP do lote da Importação — M-275 (02/12/2026): a mesma de antes (saiu
// da página), aberta pelo "Lançar pagamento" do painel do lote ou pela oferta depois de inserir o
// PDF da DUIMP. Lança as contas a pagar em N parcelas iguais (o resto dos centavos na última),
// mensais ou semanais a partir do 1º vencimento: POST …/di-pagamento, a rota de sempre (quem grava:
// importacao.edit; administrador). Textos sem "Bling" nem "DI" (pedido).
// O valor é texto (não type=number) para aceitar o formato digitado: "208.500,00"; a linha embaixo
// confere a conta ("R$ 208.500,00 em 3x de R$ 69.500,00"), contra o erro de casa decimal.
// `onAtualizado` e `onRecarregar` são funções (não eventos): a resposta que chega depois de a
// janela fechar ainda chega a quem abriu.
// M-1109 (Financeiro passo 3, 18/12/2026): as contas vão para Contas › Pagar no nome do PARCEIRO
// escolhido aqui (não mais fixo em isatrading). O campo "Parceiro *" no topo é o mesmo seletor do
// Parceiro do lote (ImportacaoFornecedor: ativos A–Z), com o "+" (só administrador: a rota de incluir
// parceiro é dele) e vem preenchido com o parceiro da linha DUIMP da Regra de lançamento, se houver
// (GET …/di-pagamento, que também traz o que se mostra embaixo só para ler: Empresa compradora do lote,
// Categoria da linha DUIMP, Nº do documento, Centro de custo do lote e Origem). Sem parceiro: "Escolha o
// parceiro." e nada é enviado. O aviso "Sem integração" saiu (nada vai mais para fora).
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { Plus, X } from 'lucide-vue-next'
import { isoToday } from '~/lib/date'
import {
  MSG_ESCOLHA_PARCEIRO, ROTULO_PARCEIRO_DUIMP, TEXTO_DUIMP, avisoDuimpLancada, lerValor, linhaDaDuimp, nomeDoLote,
  type LoteImportacao, type PreviaDuimp,
} from '~/lib/importacaoLote'

const props = defineProps<{
  lote: LoteImportacao
  api?: (path: string, opts?: any) => Promise<any>
  onAtualizado?: (lote: LoteImportacao) => void
  // Lançamento parcial: o servidor gravou o que deu; quem abriu relê os lotes.
  onRecarregar?: () => void
}>()
const emit = defineEmits<{ fechar: [] }>()

const { api: apiPadrao } = useApi()
const chamar = (path: string, opts?: any): Promise<any> => (props.api ?? apiPadrao)(path, opts)
const toasts = useToasts()
const auth = useAuthStore()
const isAdmin = computed(() => Boolean(auth.isAdmin))

const form = reactive({
  valor_total: '',
  parcelas: 1,
  periodo: 'mensal' as 'mensal' | 'semanal',
  primeiro_vencimento: isoToday(),
  saving: false,
})
const nome = computed(() => nomeDoLote(props.lote))
const tituloId = `janela-pagamento-${Math.random().toString(36).slice(2, 9)}`

// ── M-1109: o Parceiro (sugerido pela Regra de lançamento) e o que se mostra só para ler ──
type Parceiro = { id: string; nome: string }
const parceiro = ref<Parceiro | null>(null)
const mexeu = ref(false) // a pessoa já escolheu: a sugestão que chegar depois não troca
const erroParceiro = ref('')
const previaDuimp = ref<PreviaDuimp | null>(null)
// O parceiro novo do "+": a lista do seletor (lida uma vez) é montada de novo.
const versaoLista = ref(0)

const textoMesmo = (v: unknown) => (typeof v === 'string' && v.trim() ? v : null)
const empresa = computed(() => textoMesmo(previaDuimp.value?.empresa) ?? textoMesmo(props.lote.empresa) ?? '—')
const categoria = computed(() => textoMesmo(previaDuimp.value?.categoria) ?? '—')
const linha = computed(() => linhaDaDuimp(
  previaDuimp.value ?? { numero_documento: props.lote.nome, centro_custo: null, origem: `DUIMP · ${props.lote.nome}` },
  form.parcelas,
))

async function lerPrevia() {
  try {
    const p = (await chamar(`/api/importacao/lotes/${props.lote.id}/di-pagamento`)) as PreviaDuimp
    previaDuimp.value = p
    if (!mexeu.value && !parceiro.value && p?.parceiro_id) {
      parceiro.value = { id: String(p.parceiro_id), nome: String(p.parceiro ?? '') }
    }
  } catch {
    previaDuimp.value = null // sem a prévia, a janela lança igual (só não sugere o parceiro)
  }
}
function escolherParceiro(p: Parceiro) {
  mexeu.value = true
  parceiro.value = { id: String(p.id), nome: String(p.nome) }
  erroParceiro.value = ''
}

// ── "+" do Parceiro (só administrador): só o nome, em minúsculas, como o "+" da Contas e da Cotação ──
const janelaParceiro = ref(false)
const nomeParceiro = ref('')
const erroNovo = ref('')
const incluindo = ref(false)
const campoNome = ref<HTMLInputElement | null>(null)
async function abrirIncluirParceiro() {
  if (!isAdmin.value || form.saving || incluindo.value) return
  nomeParceiro.value = ''
  erroNovo.value = ''
  janelaParceiro.value = true
  await nextTick()
  campoNome.value?.focus()
}
function fecharIncluirParceiro() {
  if (!incluindo.value) janelaParceiro.value = false
}
function digitarNome(ev: Event) {
  const el = ev.target as HTMLInputElement
  const ini = el.selectionStart
  const fim = el.selectionEnd
  nomeParceiro.value = el.value.toLowerCase()
  el.value = nomeParceiro.value
  if (ini != null && fim != null) el.setSelectionRange(ini, fim)
}
function mensagem(e: any): string {
  const d = e?.data?.detail
  const m = typeof d?.message === 'string' ? d.message : typeof d?.mensagem === 'string' ? d.mensagem : ''
  return m.trim()
}
async function incluirParceiro() {
  if (incluindo.value) return
  const texto = nomeParceiro.value.trim()
  if (!texto) {
    erroNovo.value = 'Digite o nome do parceiro.'
    return
  }
  incluindo.value = true
  erroNovo.value = ''
  try {
    const novo = (await chamar('/api/financeiro/parceiros', { method: 'POST', body: { nome: texto } })) as Parceiro
    escolherParceiro(novo)
    versaoLista.value++
    janelaParceiro.value = false
  } catch (e: any) {
    erroNovo.value = mensagem(e) || 'Não foi possível incluir o parceiro.'
  } finally {
    incluindo.value = false
  }
}

const reais = (n: number) => n.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' })
function valorLido(): number {
  const n = lerValor(form.valor_total)
  return n == null || Number.isNaN(n) ? Number.NaN : n
}
function formatarValor() {
  const n = valorLido()
  if (!Number.isFinite(n) || n <= 0) return
  form.valor_total = n.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}
const previa = computed(() => {
  const n = valorLido()
  if (!Number.isFinite(n) || n <= 0) return ''
  const p = form.parcelas > 0 ? form.parcelas : 1
  return `${reais(n)} em ${p}x de ${reais(n / p)}`
})

async function lancar() {
  if (form.saving) return
  const escolhido = parceiro.value
  if (!escolhido) {
    erroParceiro.value = MSG_ESCOLHA_PARCEIRO
    return
  }
  const valor = valorLido()
  if (!Number.isFinite(valor) || valor <= 0) {
    toasts.warning('Valor inválido', 'Informe o valor total da DUIMP.')
    return
  }
  if (!form.primeiro_vencimento) {
    toasts.warning('Vencimento inválido', 'Informe o primeiro vencimento.')
    return
  }
  form.saving = true
  try {
    const lote = await chamar(`/api/importacao/lotes/${props.lote.id}/di-pagamento`, {
      method: 'POST',
      body: {
        parceiro_id: escolhido.id,
        valor_total: valor,
        parcelas: form.parcelas,
        periodo: form.periodo,
        primeiro_vencimento: form.primeiro_vencimento,
      },
    })
    props.onAtualizado?.(lote)
    toasts.success('Pagamento lançado', avisoDuimpLancada(form.parcelas, form.periodo, escolhido.nome))
    emit('fechar')
  } catch (e: any) {
    const code = e?.data?.detail?.code
    // `ja_lancado`: a porta do Financeiro achou a conta deste lote (dois cliques ao mesmo tempo).
    if (code === 'di_pagamento_ja_lancado' || code === 'ja_lancado') {
      toasts.warning('Já lançado', 'O pagamento desta DUIMP já foi lançado.')
      emit('fechar')
    } else if (code === 'di_sem_numero') {
      toasts.warning('Falta o nº da DUIMP', 'Preencha o nº da DUIMP no lote antes de lançar.')
      emit('fechar')
    } else if (code === 'agente_invalido') {
      // O parceiro saiu do cadastro enquanto a janela estava aberta: escolher outro.
      erroParceiro.value = mensagem(e) || MSG_ESCOLHA_PARCEIRO
    } else if (code === 'di_pagamento_parcial') {
      toasts.error(
        'Lançamento parcial',
        `Parte das parcelas falhou (${e?.data?.detail?.lancadas ?? 0} lançadas). Confira as contas a pagar antes de tentar de novo.`,
      )
      props.onRecarregar?.()
      emit('fechar')
    } else {
      toasts.error('Falha no lançamento', mensagem(e) || 'Erro ao lançar o pagamento.')
    }
  } finally {
    form.saving = false
  }
}

function aoTecla(ev: KeyboardEvent) {
  if (ev.key !== 'Escape') return
  if (janelaParceiro.value) return fecharIncluirParceiro()
  if (!form.saving) emit('fechar')
}
onMounted(() => {
  document.addEventListener('keydown', aoTecla)
  void lerPrevia()
})
onBeforeUnmount(() => document.removeEventListener('keydown', aoTecla))
</script>

<template>
  <Teleport to="body">
    <div
      class="fixed inset-0 z-[80] flex items-center justify-center bg-black/40 p-4"
      @click.self="!form.saving && !janelaParceiro && emit('fechar')"
    >
      <div
        role="dialog"
        aria-modal="true"
        :aria-labelledby="tituloId"
        class="w-full max-w-md rounded-lg bg-background shadow-xl"
        data-janela-pagamento
      >
        <div class="flex items-center justify-between border-b px-4 py-3">
          <h3 :id="tituloId" class="text-sm font-semibold" data-titulo-janela>Pagamento da DUIMP — {{ nome }}</h3>
          <button type="button" class="text-muted-foreground hover:text-foreground" aria-label="Fechar" :disabled="form.saving" @click="emit('fechar')">
            <X class="size-4" />
          </button>
        </div>
        <div class="space-y-3 p-4 text-sm">
          <p class="text-[11px] text-muted-foreground" data-texto-topo>{{ TEXTO_DUIMP }}</p>
          <div class="flex flex-col gap-1" data-campo="parceiro">
            <span class="text-[10px] text-muted-foreground">{{ ROTULO_PARCEIRO_DUIMP }}</span>
            <div class="flex gap-1">
              <div class="min-w-0 flex-1">
                <ImportacaoFornecedor
                  :key="versaoLista"
                  :valor="parceiro?.id ?? null"
                  :nome="parceiro?.nome ?? null"
                  :api="chamar"
                  :desligado="form.saving"
                  rotulo="Parceiro"
                  pela-esquerda
                  @escolher="escolherParceiro"
                />
              </div>
              <button
                v-if="isAdmin"
                type="button"
                class="flex h-8 w-8 shrink-0 items-center justify-center rounded border bg-background hover:bg-muted disabled:opacity-50"
                title="Incluir parceiro"
                aria-label="Incluir parceiro"
                :disabled="form.saving"
                data-acao="incluir-parceiro"
                @click="abrirIncluirParceiro"
              ><Plus class="size-4" /></button>
            </div>
            <p v-if="erroParceiro" class="text-[11px] text-destructive" role="alert" data-erro-parceiro>{{ erroParceiro }}</p>
          </div>
          <label class="flex flex-col gap-1">
            <span class="text-[10px] text-muted-foreground">Valor total (R$) *</span>
            <input
              v-model="form.valor_total"
              type="text"
              inputmode="decimal"
              class="h-8 rounded border bg-background px-2 text-right"
              placeholder="208.500,00"
              data-campo="valor_total"
              @blur="formatarValor"
            />
          </label>
          <p v-if="previa" class="-mt-2 text-[11px] text-muted-foreground" data-previa>{{ previa }}</p>
          <div class="grid grid-cols-2 gap-3">
            <label class="flex flex-col gap-1">
              <span class="text-[10px] text-muted-foreground">Parcelas *</span>
              <input v-model.number="form.parcelas" type="number" min="1" max="60" class="h-8 rounded border bg-background px-2 text-right" data-campo="parcelas" />
            </label>
            <label class="flex flex-col gap-1">
              <span class="text-[10px] text-muted-foreground">Período *</span>
              <select v-model="form.periodo" class="h-8 rounded border bg-background px-2" data-campo="periodo">
                <option value="mensal">Mensal</option>
                <option value="semanal">Semanal</option>
              </select>
            </label>
          </div>
          <label class="flex flex-col gap-1">
            <span class="text-[10px] text-muted-foreground">Primeiro vencimento *</span>
            <input v-model="form.primeiro_vencimento" type="date" class="h-8 rounded border bg-background px-2" data-campo="primeiro_vencimento" />
          </label>
          <!-- M-1109: só para ler — de onde vêm a Empresa, a Categoria, o Nº do documento, o centro e a Origem. -->
          <div class="space-y-0.5 rounded border bg-muted/40 px-3 py-2 text-[11px] text-muted-foreground" data-resumo-duimp>
            <div>Empresa: <span class="text-foreground" data-resumo="empresa">{{ empresa }}</span></div>
            <div>Categoria: <span class="text-foreground" data-resumo="categoria">{{ categoria }}</span></div>
            <div data-resumo="linha">{{ linha }}</div>
          </div>
        </div>
        <div class="flex justify-end gap-2 border-t px-4 py-3">
          <button type="button" class="rounded-md border px-3 py-1 text-sm" :disabled="form.saving" @click="emit('fechar')">Cancelar</button>
          <button
            type="button"
            class="rounded-md bg-primary px-3 py-1 text-sm text-primary-foreground disabled:opacity-50"
            :disabled="form.saving"
            data-acao="lancar"
            @click="lancar"
          >
            {{ form.saving ? 'Lançando…' : 'Lançar pagamento' }}
          </button>
        </div>
      </div>
    </div>

    <!-- "+" do Parceiro: só o nome (o resto se completa em Cadastros › Financeiro › Parceiro). -->
    <div
      v-if="janelaParceiro"
      class="fixed inset-0 z-[90] flex items-center justify-center bg-black/40 p-4"
      data-janela="parceiro"
      @click.self="fecharIncluirParceiro"
    >
      <form
        role="dialog"
        aria-modal="true"
        aria-labelledby="duimp-incluir-parceiro"
        class="w-full max-w-sm space-y-3 rounded-lg border bg-background p-4 shadow-xl"
        @submit.prevent="incluirParceiro"
      >
        <div class="flex items-center justify-between">
          <h3 id="duimp-incluir-parceiro" class="text-sm font-semibold">Incluir parceiro</h3>
          <button type="button" class="text-muted-foreground hover:text-foreground" aria-label="Fechar" :disabled="incluindo" @click="fecharIncluirParceiro">
            <X class="size-4" />
          </button>
        </div>
        <label class="block text-xs text-muted-foreground">
          Nome *
          <input
            ref="campoNome"
            :value="nomeParceiro"
            type="text"
            autocomplete="off"
            class="mt-1 h-8 w-full rounded border bg-background px-2 text-sm text-foreground"
            :disabled="incluindo"
            data-campo="nome-parceiro"
            @input="digitarNome"
          />
          <span class="mt-1 block text-[11px]">Fica em letras minúsculas. O resto se completa em Cadastros › Financeiro › Parceiro.</span>
        </label>
        <p v-if="erroNovo" class="text-xs text-destructive" role="alert" data-erro-novo>{{ erroNovo }}</p>
        <div class="flex justify-end gap-2">
          <button type="button" class="rounded-md border px-3 py-1 text-sm" :disabled="incluindo" @click="fecharIncluirParceiro">Cancelar</button>
          <button type="submit" class="rounded-md bg-primary px-3 py-1 text-sm text-primary-foreground disabled:opacity-50" :disabled="incluindo" data-acao="confirmar-parceiro">
            {{ incluindo ? 'Incluindo…' : 'Incluir' }}
          </button>
        </div>
      </form>
    </div>
  </Teleport>
</template>
