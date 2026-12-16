<script lang="ts">
// O resumo do caso aberto na Garantia do Atendimento (M-905, Prévia 162, 15/12/2026): a coluna da
// direita, com as abas Pedido | Produto | Formulário | Laudo no visual da Caixa. Só o Custo e o
// Laudo gravam; o resto é leitura. A ficha e o laudo vêm da leitura por caso que a coluna do meio
// também usa (useGarantiaCaso). O custo do Estoque nunca aparece aqui.
import { dataBR, type Anexo, type Formulario } from '~/components/AtendimentoAbaGarantia.vue'
import type { BlocoGarantia, LeituraDaGarantia } from '~/composables/useGarantiaCaso'
import type { CampoDaFicha, FichaPedido } from '~/lib/fichaPedido'
import type { Prazo } from '~/lib/garantias'

// "12 meses, até 06/10/2027".
export function prazoDaVenda(g: Pick<BlocoGarantia, 'prazo_meses' | 'fim_garantia'>): string {
  if (g.prazo_meses === 0) return 'sem garantia'
  const meses = g.prazo_meses === null ? '' : `${g.prazo_meses} ${g.prazo_meses === 1 ? 'mês' : 'meses'}`
  return [meses, g.fim_garantia && `até ${dataBR(g.fim_garantia)}`].filter(Boolean).join(', ')
}
// "faltam 22 dias (até 06/01/2027)" ou "vencido (até 06/10/2026)".
export function prazoDaPeca(p: Prazo | null): string {
  if (!p) return ''
  const n = p.dias_restantes
  const falta = !p.coberto_hoje ? 'vencido' : n <= 0 ? 'vence hoje' : n === 1 ? 'falta 1 dia' : `faltam ${n} dias`
  return `${falta} (até ${dataBR(p.fim)})`
}

// Os grupos da ficha, com os rótulos de AtendimentoPedido.vue (sem os Dados adicionais).
export function gruposDoPedido(f: FichaPedido): { titulo: string; campos: CampoDaFicha[] }[] {
  const { cliente: c, endereco: e, transportador: t, detalhes: d } = f
  return [
    { titulo: 'Dados do cliente', campos: [
      { rotulo: 'Cliente', valor: c?.nome }, { rotulo: 'CPF/CNPJ', valor: c?.documento },
      { rotulo: 'Conta', valor: c?.conta }, { rotulo: 'Situação na conta', valor: c?.situacao_na_conta },
    ] },
    { titulo: 'Endereço de entrega', campos: [
      { rotulo: 'Nome', valor: e?.nome }, { rotulo: 'CEP', valor: e?.cep }, { rotulo: 'UF', valor: e?.uf },
      { rotulo: 'Cidade', valor: e?.cidade }, { rotulo: 'Bairro', valor: e?.bairro }, { rotulo: 'Endereço', valor: e?.endereco },
      { rotulo: 'Número', valor: e?.numero }, { rotulo: 'Complemento', valor: e?.complemento }, { rotulo: 'Telefone', valor: e?.telefone },
    ] },
    { titulo: 'Transportador', campos: [{ rotulo: 'Logística', valor: t?.logistica }, { rotulo: 'Serviço', valor: t?.servico }] },
    { titulo: 'Detalhes da venda', campos: [
      { rotulo: 'Número do pedido', valor: d?.numero_pedido, mono: true }, { rotulo: 'Data da venda', valor: d?.data_venda },
      { rotulo: 'Número loja virtual', valor: d?.numero_loja_virtual, mono: true }, { rotulo: 'Origem canal venda', valor: d?.origem },
      { rotulo: 'Situação', valor: d?.situacao },
    ] },
  ]
}
export function camposDaGarantia(g: BlocoGarantia): CampoDaFicha[] {
  return [
    { rotulo: 'Prazo', valor: prazoDaVenda(g) }, { rotulo: 'Hardware', valor: prazoDaPeca(g.hardware) },
    { rotulo: 'Software', valor: prazoDaPeca(g.software) }, { rotulo: 'Entregue em', valor: dataBR(g.entrega?.data) },
    { rotulo: 'Nota fiscal', valor: g.nf_numero }, { rotulo: 'Conserto', valor: g.conserto?.rotulo },
  ]
}

// O Custo que terminou de salvar com o caso já fora da tela (o voltar do celular, outra aba): a lista
// recebe quando ele abrir de novo. `de` = o que ela tinha; se já trouxe outro valor, vale o dela.
const custoPorAvisar = new Map<number, { de: number | null; para: number | null }>()
</script>

<script setup lang="ts">
import { X } from 'lucide-vue-next'
import { dataHora, lerCusto, prazo, textoDaCelula } from '~/components/AtendimentoAbaGarantia.vue'
import { semDadoPessoal } from '~/lib/dadoPessoal'
import { CARREGANDO, NAO_LEU, VAZIO } from '~/lib/fichaPedido'
import { fraseDoErro, rotaDoCaso } from '~/lib/garantiaCaso'

const props = defineProps<{
  caso: Formulario
  leitura: LeituraDaGarantia
  podeMexer: boolean
  hoje: string
}>()
const emit = defineEmits<{
  (e: 'fechar'): void
  (e: 'custo-salvo', f: Formulario): void
  (e: 'abrir-anexo', url: string, nome: string): void
}>()
const { api } = useApi()
const auth = useAuthStore()
const toasts = useToasts()

const ABAS = [
  { v: 'pedido', l: 'Pedido' },
  { v: 'produto', l: 'Produto' },
  { v: 'formulario', l: 'Formulário' },
  { v: 'laudo', l: 'Laudo' },
] as const
const aba = ref<(typeof ABAS)[number]['v']>('pedido')
const rolagem = ref<HTMLElement | null>(null)
// Outro caso abre em Pedido, como a Caixa.
watch(() => props.caso.id, () => { aba.value = 'pedido' })
watch([aba, () => props.caso.id], () => { if (rolagem.value) rolagem.value.scrollTop = 0 })

// ─── a ficha (abas Pedido e Produto) ────────────────────────────────────────
const lida = computed(() => props.leitura.ficha.dados)
const ficha = computed(() => (lida.value?.estado === 'ficha' ? lida.value : null))
const garantia = computed(() => lida.value?.garantia ?? null)
const semVenda = computed(() => lida.value?.motivo === 'sem_venda')
// Por que não há ficha; null com ela na tela (ou sem venda, que tem o aviso próprio).
const semFicha = computed(() => {
  const { estado, dados, erro } = props.leitura.ficha
  if (dados) return dados.estado === 'ficha' || semVenda.value ? null : dados.texto || NAO_LEU
  if (estado === 'lendo') return CARREGANDO
  return (estado === 'sem_acesso' && erro) || NAO_LEU
})

// ─── o formulário ───────────────────────────────────────────────────────────
// O que o cliente escreveu no site: sem CPF, telefone, CEP e e-mail para quem não vê o dado inteiro.
const doCliente = (texto: string | null) => (auth.user?.erp === true ? texto : semDadoPessoal(texto))
const formulario = computed<CampoDaFicha[]>(() => {
  const f = props.caso
  const p = prazo(f, props.hoje)
  return [
    { rotulo: 'Protocolo', valor: f.protocolo, mono: true }, { rotulo: 'Recebido em', valor: dataHora(f.recebido_em) },
    { rotulo: 'Nota fiscal (cliente)', valor: doCliente(f.nf_cliente && `NF ${f.nf_cliente}`)?.slice(3) }, { rotulo: 'Produto (cliente)', valor: doCliente(f.produto_cliente) },
    { rotulo: 'Data do defeito', valor: doCliente(textoDaCelula(f, 'data_defeito', props.hoje)) }, { rotulo: 'Prazo', valor: p.texto, vermelho: p.vencido },
    { rotulo: 'Queda', valor: textoDaCelula(f, 'queda', props.hoje) }, { rotulo: 'Conexão', valor: doCliente(f.conexao) },
  ]
})
const defeito = computed(() => doCliente(props.caso.defeito) || VAZIO)
const arquivos = computed(() => [...props.caso.fotos, ...(props.caso.video ? [props.caso.video] : [])])
const nomeDoArquivo = (a: Anexo) => a.papel || a.nome || (a.id === props.caso.video?.id ? 'Vídeo' : 'Foto')

// ─── o Custo: salva ao sair do campo (ou Enter); vazio apaga ────────────────
// Por caso: o erro e o que foi digitado num não aparecem no outro.
const custoDigitado = ref<Record<number, string>>({})
const custoErro = ref<Record<number, string>>({})
const custoSalvando = ref<Record<number, boolean>>({})
const custoNoCampo = computed(() => custoDigitado.value[props.caso.id] ?? (props.caso.custo === null ? '' : String(props.caso.custo).replace('.', ',')))
let fechou = false
onBeforeUnmount(() => { fechou = true })
function entregarCusto() {
  const f = props.caso
  const c = custoPorAvisar.get(f.id)
  custoPorAvisar.delete(f.id)
  if (c && c.de === f.custo) emit('custo-salvo', { ...f, custo: c.para })
}
onMounted(entregarCusto)
watch(() => props.caso.id, entregarCusto)
async function salvarCusto() {
  const f = props.caso
  const digitado = custoDigitado.value[f.id]
  if (digitado === undefined || custoSalvando.value[f.id]) return
  const valor = lerCusto(digitado)
  if (valor === undefined) {
    custoErro.value[f.id] = 'Custo inválido: use só números, com até 2 casas (ex.: 150,50).'
    return
  }
  delete custoErro.value[f.id]
  if (valor === f.custo) {
    delete custoDigitado.value[f.id]
    return
  }
  custoSalvando.value[f.id] = true
  try {
    const r = await api<{ custo: number | null }>(rotaDoCaso(f.id, 'custo'), { method: 'PUT', body: { custo: valor } })
    // A linha pode ter mudado enquanto salvava (finalizou, vinculou): vai a de agora.
    const custo = r?.custo ?? valor
    if (fechou) custoPorAvisar.set(f.id, { de: f.custo, para: custo })
    else emit('custo-salvo', { ...(props.caso.id === f.id ? props.caso : f), custo })
    delete custoDigitado.value[f.id]
  } catch (e: any) {
    custoErro.value[f.id] = fraseDoErro(e, 'Não deu para salvar o custo')
    // Quem sai do campo clicando em outro caso ou em outra aba não veria a frase ao lado dele.
    toasts.error(`${f.protocolo}: ${custoErro.value[f.id]}`)
  } finally {
    delete custoSalvando.value[f.id]
  }
}
</script>

<template>
  <div class="flex min-h-0 flex-1 flex-col" data-garantia-resumo-abas>
    <div class="flex shrink-0 items-stretch border-b px-1" role="tablist" aria-label="resumo do caso">
      <button
        v-for="a in ABAS"
        :key="a.v"
        type="button"
        role="tab"
        :aria-selected="aba === a.v"
        class="-mb-px inline-flex items-center gap-1 border-b-2 px-3 py-2.5 text-sm"
        :class="aba === a.v ? 'border-primary font-medium text-primary' : 'border-transparent text-muted-foreground hover:text-foreground'"
        :data-aba="a.v"
        @click="aba = a.v"
      >
        {{ a.l }}
      </button>
      <button type="button" class="my-auto ml-auto rounded p-1 hover:bg-muted" title="esconder o painel" aria-label="esconder o painel" data-acao="fechar-resumo" @click="emit('fechar')">
        <X class="size-4" />
      </button>
    </div>

    <div ref="rolagem" class="min-h-0 flex-1 overflow-y-auto overscroll-contain text-sm">
      <!-- ═══ PEDIDO e PRODUTO sem a ficha: lendo, o porquê ou a venda não achada ═══ -->
      <template v-if="aba === 'pedido' || aba === 'produto'">
        <p v-if="semFicha" class="px-3 pt-3 text-xs text-muted-foreground" data-ficha-estado>{{ semFicha }}</p>
        <div v-else-if="semVenda" class="space-y-1 px-3 py-3 text-xs" data-sem-venda>
          <p class="font-medium text-red-600 dark:text-red-400">Venda não reconhecida</p>
          <p v-if="aba === 'pedido'" class="text-muted-foreground">A NF e o CPF do formulário não acharam a venda. Use Vincular venda, em cima, e o pedido aparece aqui.</p>
          <p v-else class="break-words text-muted-foreground">o cliente escreveu: {{ doCliente(caso.produto_cliente) || VAZIO }}</p>
        </div>
      </template>

      <div v-if="aba === 'pedido' && !semVenda" class="divide-y px-3 py-3" data-resumo-pedido>
        <template v-if="ficha"><AtendimentoFichaGrupo v-for="g in gruposDoPedido(ficha)" :key="g.titulo" :titulo="g.titulo" :campos="g.campos" /></template>
        <AtendimentoFichaGrupo v-if="garantia" titulo="Garantia" :campos="camposDaGarantia(garantia)" />
      </div>

      <div v-else-if="aba === 'produto' && !semVenda" data-resumo-produto>
        <AtendimentoFichaProdutos v-if="ficha" :ficha="ficha" so-leitura />
        <div class="mx-3 border-t py-3">
          <AtendimentoFichaGrupo titulo="Cadastro" :campos="[{ rotulo: 'Modelo', valor: caso.produto_modelo }, { rotulo: 'Centro de custo', valor: caso.centro_custo }]" />
        </div>
      </div>

      <!-- ═══ FORMULÁRIO ═══ -->
      <div v-else-if="aba === 'formulario'" class="divide-y px-3 py-3" data-resumo-formulario>
        <AtendimentoFichaGrupo titulo="Formulário" :campos="formulario" />
        <AtendimentoFichaGrupo titulo="Defeito">
          <p class="whitespace-pre-line break-words text-xs leading-4" data-defeito>{{ defeito }}</p>
        </AtendimentoFichaGrupo>
        <AtendimentoFichaGrupo titulo="Arquivos">
          <div v-if="arquivos.length" class="flex flex-wrap gap-1">
            <button v-for="a in arquivos" :key="a.id" type="button" class="btn btn-sm h-6 max-w-full py-0 text-xs" data-arquivo @click="emit('abrir-anexo', a.url, nomeDoArquivo(a))"><span class="truncate">{{ nomeDoArquivo(a) }}</span></button>
          </div>
          <p v-else class="text-xs">{{ VAZIO }}</p>
        </AtendimentoFichaGrupo>
        <AtendimentoFichaGrupo titulo="Atendimento">
          <div class="space-y-1 text-xs leading-4">
            <label class="flex items-center justify-between gap-3">
              <span class="text-muted-foreground">Custo</span>
              <input
                type="text"
                inputmode="decimal"
                class="h-6 w-24 rounded border border-input bg-background px-1.5 text-right text-xs tabular-nums disabled:opacity-50"
                :value="custoNoCampo"
                :disabled="!podeMexer || custoSalvando[caso.id]"
                placeholder="R$"
                :aria-label="`Custo de ${caso.protocolo}`"
                data-campo-custo
                @input="custoDigitado[caso.id] = ($event.target as HTMLInputElement).value"
                @blur="salvarCusto"
                @keydown.enter.prevent="($event.target as HTMLInputElement).blur()"
              />
            </label>
            <p v-if="custoErro[caso.id]" class="text-red-600 dark:text-red-400" role="alert" data-custo-erro>{{ custoErro[caso.id] }}</p>
            <div class="flex items-start justify-between gap-3"><span class="text-muted-foreground">Finalizado</span><span data-finalizado>{{ caso.finalizado ? 'Sim' : 'Não' }}</span></div>
          </div>
        </AtendimentoFichaGrupo>
      </div>

      <!-- ═══ LAUDO ═══ -->
      <AtendimentoGarantiaLaudo v-else-if="aba === 'laudo'" :caso="caso" :leitura="leitura" :pode-mexer="podeMexer" />
    </div>
  </div>
</template>
