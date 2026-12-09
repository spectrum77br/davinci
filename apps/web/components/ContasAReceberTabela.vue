<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { Plus, RefreshCw } from 'lucide-vue-next'
import { useLayoutContas } from '~/composables/useLayoutContas'
import { rotaDeLote, useSelecaoLote } from '~/composables/useSelecaoLote'
import { apiErrMsg } from '~/lib/apiError'
import { isoToday } from '~/lib/date'
import { formatBRL, lerValor, valorParaCampo } from '~/lib/imobilizado'

type Conta = {
  id: string
  descricao: string
  pagador: string | null
  valor: string
  vencimento: string
  data_recebimento: string | null
}

const rota = '/api/financeiro/contas-a-receber'
const { api, bloquear } = useFinanceiroContasApi()
const admin = useIsAdmin()
const contas = ref<Conta[]>([])
const carregando = ref(false)
const erro = ref('')
let leitura = 0

async function carregar() {
  const atual = ++leitura
  carregando.value = true
  erro.value = ''
  try {
    const lista = await api<Conta[]>(rota)
    if (leitura === atual) contas.value = lista
  } catch (e) {
    if (leitura === atual) erro.value = apiErrMsg(e)
  } finally {
    if (leitura === atual) carregando.value = false
  }
}
onMounted(carregar)

function dia(valor: string | null) {
  return valor ? valor.split('-').reverse().join('/') : '—'
}

function situacao(conta: Conta) {
  if (conta.data_recebimento) return 'Recebida'
  return conta.vencimento < isoToday() ? 'Vencida' : 'Em aberto'
}

const layout = useLayoutContas([
  { chave: 'descricao', rotulo: 'Descrição', esquerda: true, texto: (c: Conta) => c.descricao },
  { chave: 'pagador', rotulo: 'Pagador', esquerda: true, texto: (c: Conta) => c.pagador || '—' },
  { chave: 'valor', rotulo: 'Valor', texto: (c: Conta) => formatBRL(c.valor) },
  { chave: 'vencimento', rotulo: 'Vencimento', texto: (c: Conta) => dia(c.vencimento) },
  { chave: 'data_recebimento', rotulo: 'Recebimento', texto: (c: Conta) => dia(c.data_recebimento) },
  { chave: 'situacao', rotulo: 'Situação', texto: situacao },
], 'financeiro.contasAReceber')

const lote = rotaDeLote<Conta>({ api, url: rota + '/excluir-varias', idDe: c => c.id })
const selecao = useSelecaoLote<Conta>({
  itens: contas,
  idDe: c => c.id,
  nomeDe: c => [c.descricao, c.pagador, formatBRL(c.valor), dia(c.vencimento)].filter(Boolean).join(' · '),
  singular: 'conta', plural: 'contas', genero: 'a',
  excluir: { pode: admin, dica: 'Só administrador', lote: lote.lote },
  aoTerminar: carregar,
})

function atualizar() {
  selecao.limpar()
  return carregar()
}

const formulario = ref(false)
const editando = ref<Conta | null>(null)
const campos = ref({ descricao: '', pagador: '', valor: '', vencimento: '', data_recebimento: '' })
const salvando = ref(false)
const erroFormulario = ref('')

function abrir(conta: Conta | null) {
  editando.value = conta
  campos.value = {
    descricao: conta?.descricao ?? '', pagador: conta?.pagador ?? '',
    valor: valorParaCampo(conta?.valor),
    vencimento: conta?.vencimento ?? '', data_recebimento: conta?.data_recebimento ?? '',
  }
  erroFormulario.value = ''
  formulario.value = true
}

async function salvar() {
  if (salvando.value) return
  const camposAtuais = campos.value
  const descricao = camposAtuais.descricao.trim()
  if (!descricao || !camposAtuais.vencimento) {
    erroFormulario.value = 'Preencha a descrição e o vencimento.'
    return
  }
  if (camposAtuais.data_recebimento > isoToday()) {
    erroFormulario.value = 'A data de recebimento não pode ser posterior a hoje.'
    return
  }
  const quantia = lerValor(camposAtuais.valor)
  if ('erro' in quantia) {
    erroFormulario.value = quantia.erro
    return
  }
  if (quantia.valor.split('.')[0].length > 12) {
    erroFormulario.value = 'O valor máximo é R$ 999.999.999.999,99.'
    return
  }
  const valores = {
    descricao, pagador: camposAtuais.pagador.trim() || null, valor: quantia.valor,
    vencimento: camposAtuais.vencimento, data_recebimento: camposAtuais.data_recebimento || null,
  }
  erroFormulario.value = ''
  salvando.value = true
  try {
    const conta = editando.value
    if (conta) {
      // O PATCH leva só as mudanças do operador, preservando alterações simultâneas em outros campos.
      const alteracoes = Object.fromEntries(Object.entries(valores).filter(([campo, valor]) => {
        if (campo === 'valor') return Number(valor) !== Number(conta.valor)
        return valor !== conta[campo as keyof typeof valores]
      }))
      if (Object.keys(alteracoes).length) await api(rota + '/' + conta.id, { method: 'PATCH', body: alteracoes })
    } else {
      await api(rota, { method: 'POST', body: valores })
    }
    formulario.value = false
    await carregar()
  } catch (e) {
    erroFormulario.value = apiErrMsg(e)
  } finally {
    salvando.value = false
  }
}
</script>

<template>
  <div class="space-y-4">
    <h1 class="text-[22px] font-semibold tracking-[-0.55px]">Contas a receber</h1>
    <div class="flex flex-wrap items-center gap-2">
      <FinanceiroLayoutColunas :layout="layout" />
      <Button size="sm" variant="ghost" :disabled="carregando" data-acao="recarregar" @click="atualizar">
        <RefreshCw class="mr-1 size-4" /> Recarregar
      </Button>
      <button v-if="admin" type="button" class="btn btn-sm h-7 py-0" data-acao="incluir" @click="abrir(null)">
        <Plus class="mr-1 size-4" /> Incluir
      </button>
      <FinanceiroBloquear @click="bloquear" />
      <SelecaoLoteBarra :selecao="selecao">
        <template #janela>
          <p class="text-xs text-muted-foreground">A exclusão desses lançamentos é definitiva.</p>
        </template>
      </SelecaoLoteBarra>
    </div>

    <p v-if="erro" class="text-sm text-destructive" role="alert">{{ erro }}</p>
    <SelecaoLoteResultado :selecao="selecao" />
    <div class="hidden overflow-x-auto rounded border-[0.75px] md:block">
      <table class="tabela-padrao w-full min-w-[640px] border-collapse text-sm">
        <thead><tr>
          <th class="w-8 px-2 py-2" aria-label="Seleção"></th>
          <th v-for="coluna in layout.visiveis" :key="coluna.chave" class="whitespace-nowrap px-3 py-2"
            :class="{ 'text-left': coluna.esquerda }" v-bind="layout.cabecalho(coluna.chave)">{{ coluna.rotulo }}</th>
        </tr></thead>
        <tbody>
          <tr v-for="conta in contas" :key="conta.id" class="cursor-pointer" @click="abrir(conta)"
            tabindex="0" @keydown.enter.self="abrir(conta)" :aria-label="'Editar ' + conta.descricao">
            <td class="px-2 py-1 text-center" @click.stop><SelecaoLoteCaixa :selecao="selecao" :item="conta" /></td>
            <td v-for="coluna in layout.visiveis" :key="coluna.chave" class="px-3 py-2"
              :class="{ 'text-left': coluna.esquerda }">{{ coluna.texto(conta) }}</td>
          </tr>
          <tr v-if="!contas.length && !erro"><td :colspan="layout.visiveis.length + 1" class="py-6 text-center text-muted-foreground">
            {{ carregando ? 'Carregando…' : 'Nenhuma conta a receber.' }}
          </td></tr>
        </tbody>
      </table>
    </div>

    <div class="space-y-2 md:hidden">
      <div v-for="conta in contas" :key="conta.id" class="relative cursor-pointer rounded-md border p-3 pl-9"
        @click="abrir(conta)" tabindex="0" @keydown.enter.self="abrir(conta)" :aria-label="'Editar ' + conta.descricao">
        <SelecaoLoteCaixa :selecao="selecao" :item="conta" canto />
        <dl class="grid gap-1 text-xs">
          <div v-for="coluna in layout.visiveis" :key="coluna.chave" class="flex justify-between gap-2">
            <dt class="text-muted-foreground">{{ coluna.rotulo }}</dt><dd class="break-words text-right">{{ coluna.texto(conta) }}</dd>
          </div>
        </dl>
      </div>
      <p v-if="!contas.length && !erro" class="rounded-md border py-6 text-center text-sm text-muted-foreground">
        {{ carregando ? 'Carregando…' : 'Nenhuma conta a receber.' }}
      </p>
    </div>

    <NfseDialog v-model:open="formulario" :titulo="editando ? 'Editar conta a receber' : 'Nova conta a receber'"
      tamanho="sm" :fechavel="!salvando" foco-inicial="#receber-descricao">
      <form id="form-conta-a-receber" class="space-y-3" @submit.prevent="salvar">
        <div><Label for="receber-descricao">Descrição *</Label>
          <Input id="receber-descricao" v-model="campos.descricao" required /></div>
        <div><Label for="receber-pagador">Pagador</Label>
          <Input id="receber-pagador" v-model="campos.pagador" /></div>
        <div><Label for="receber-valor">Valor (R$) *</Label>
          <Input id="receber-valor" v-model="campos.valor" required inputmode="decimal" placeholder="0,00" /></div>
        <div><Label for="receber-vencimento">Vencimento *</Label>
          <Input id="receber-vencimento" v-model="campos.vencimento" type="date" required /></div>
        <div><Label for="receber-data">Data de recebimento</Label>
          <Input id="receber-data" v-model="campos.data_recebimento" type="date" :max="isoToday()" /></div>
        <p v-if="erroFormulario" class="text-sm text-destructive" role="alert">{{ erroFormulario }}</p>
      </form>
      <template #rodape>
        <Button type="button" variant="ghost" :disabled="salvando" @click="formulario = false">Cancelar</Button>
        <Button type="submit" form="form-conta-a-receber" :disabled="salvando">{{ salvando ? 'Salvando…' : 'Salvar' }}</Button>
      </template>
    </NfseDialog>
  </div>
</template>
