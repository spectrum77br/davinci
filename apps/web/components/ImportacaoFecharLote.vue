<script setup lang="ts">
// M-740 (10/12/2026) — Compras › a janela "Fechar lote AG001".
//
// "Fechar lote" (e a data digitada no Fechamento de um lote aberto) abre esta janela no lugar da
// pergunta de antes. Em cima, as caixinhas dos armazéns (Cadastros › Tag de envio, A–Z, nenhuma
// marcada); embaixo, os produtos do lote com quantidade. Um armazém marcado: tudo entra nele. Mais
// de um: uma coluna por armazém, o 1º marcado fica com a quantidade toda e a pessoa escreve quanto
// vai para cada um (a soma tem de dar a quantidade do lote). Fechar manda POST
// /api/importacao/lotes/{id}/fechar {fechamento, divisao}; a recusa fica na janela. A entrada vai só
// para o Estoque do DaVinci. As regras estão em lib/importacaoFecharLote.ts.
//
// M-754 (Prévia 143, 11/12/2026): depois de "A entrada vai só para o Estoque do DaVinci.", separada
// por uma linha, a seção Pagamento (regras em lib/importacaoPagamento.ts; servidor da M-753):
// com Frete %, "Planilha de frete" OU "Contas › Pagar"; sem, "Vai para Contas › Pagar". Na Contas, uma
// caixa cinza com "Fornecedor *" (a lista do painel, já com o Fornecedor do lote), o prazo (À vista /
// Parcelado) e "Contas que serão lançadas" (prévia do servidor). Sem Valor realizado, o aviso vermelho
// no lugar do prazo. Falta o destino ou, na Contas, o Fornecedor: o botão fica desligado com a frase do
// que falta. O lote que já lançou as contas (reaberto) só mostra que já foram lançadas e não manda o
// pagamento.
// M-876 (14/12/2026, pedido do dono): o Fornecedor saiu do topo da seção para dentro da caixa da
// Contas; com "Planilha de frete" ele não aparece e o lote fecha sem ele.
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { X } from 'lucide-vue-next'
import type { LoteImportacao } from '~/lib/importacaoLote'
import {
  BOTAO_AVISTA, BOTAO_PARCELADO, DICA_FORNECEDOR, FALTA_REALIZADO, ROTULO_FORNECEDOR, ROTULO_PARCELAS,
  ROTULO_PRAZO, ROTULO_PRIMEIRO, ROTULO_VENCIMENTO, TEXTO_JA_LANCADAS, TITULO_CONTAS, TITULO_PLANILHA,
  TITULO_PREVIA, TITULO_SO_CONTAS,
  avisoSemRealizado, corpoPagamento, destinoDe, estadoInicial, faltaPagamento, mensagemDoServidor,
  pedirPrevia, prazoDe, rotuloPagamento, semRealizado, textoContas, textoDataBr, textoParcela,
  textoPlanilha, textoReais,
  type ContaPrevista, type Destino, type EstadoPagamento, type Fornecedor, type PagamentoDaPrevia,
} from '~/lib/importacaoPagamento'
import {
  colunas, corpoDoFechar, daPrevia, desmarcar, lerQuantidade, marcar, podeFechar, somasErradas,
  subtituloDoFechar, textoDaRecusa, textoDoBotao, tituloDoFechar,
  TEXTO_SO_DAVINCI, TEXTO_UM_ARMAZEM, TEXTO_VARIOS,
  type Divisao, type ItemDoFechar, type PreviaDoFechar,
} from '~/lib/importacaoFecharLote'

const props = defineProps<{
  lote: LoteImportacao
  /** A data do fechamento (hoje, pelo botão; ou a digitada no campo). */
  iso: string
  api?: (path: string, opts?: any) => Promise<any>
}>()
const emit = defineEmits<{
  cancelar: []
  /** O lote fechado, como o servidor devolveu (com `falhas`). */
  fechado: [lote: LoteImportacao & { falhas?: Array<{ codigo: string; armazem: string; motivo: string }> }]
}>()

const { api: apiPadrao } = useApi()
const chamar = (path: string, opts?: any): Promise<any> => (props.api ?? apiPadrao)(path, opts)

const tituloId = `fechar-lote-${props.lote.id}`
const titulo = computed(() => tituloDoFechar(props.lote))

const carregando = ref(true)
const enviando = ref(false)
const erro = ref('')
const armazens = ref<string[]>([])
const itens = ref<ItemDoFechar[]>([])
// A ordem de marcar (o 1º marcado fica com a quantidade toda); as colunas saem A–Z.
const marcados = ref<string[]>([])
// O que está escrito nos campos: campos[item_id][armazem].
const campos = reactive<Record<string, Record<string, string>>>({})

const subtitulo = computed(() => subtituloDoFechar(props.lote, props.iso, itens.value))
const temPecas = computed(() => itens.value.length > 0)
const cols = computed(() => colunas(marcados.value))
const divisao = computed<Divisao>(() => {
  const d: Divisao = {}
  for (const i of itens.value) {
    d[i.item_id] = {}
    for (const m of marcados.value) d[i.item_id][m] = lerQuantidade(campos[i.item_id]?.[m])
  }
  return d
})
const avisos = computed(() => somasErradas(itens.value, marcados.value, divisao.value))

// ── Pagamento (M-754) ────────────────────────────────────────────────────────
const pagamento = ref<PagamentoDaPrevia | null>(null)
const estado = reactive<EstadoPagamento>(estadoInicial({
  fornecedor_id: null, fornecedor: null, frete_pct: null, tem_frete: false, transportadora: null, realizado: 0,
  frete_usd: null, total_usd: null, centro_custo: null, observacao: '', conta_lancada: false,
}, props.iso))
const destino = computed(() => (pagamento.value ? destinoDe(pagamento.value, estado) : null))
const falta = computed(() => faltaPagamento(pagamento.value, estado))
// A frase do que falta, ao lado do botão (o Valor realizado já tem o aviso vermelho na seção).
const fraseFalta = computed(() => (falta.value && falta.value !== FALTA_REALIZADO ? falta.value : ''))
const faltaPrazo = computed(() => {
  const p = prazoDe(estado)
  return 'falta' in p ? p.falta : ''
})
function escolherFornecedor(f: Fornecedor) {
  estado.fornecedor = f
  erro.value = ''
}
function escolherDestino(d: Destino) {
  estado.destino = d
  erro.value = ''
}

// "Contas que serão lançadas": a prévia do servidor (POST …/contas-previa), refeita quando o prazo
// muda (uma de cada vez: a resposta velha não apaga a nova).
const contasPrevistas = ref<ContaPrevista[]>([])
const carregandoPrevia = ref(false)
const erroPrevia = ref('')
let vezPrevia = 0
let esperaPrevia: ReturnType<typeof setTimeout> | null = null
async function lerPrevia(prazo: { parcelas: number; vencimento: string }, vez: number) {
  try {
    const r = (await chamar(`/api/importacao/lotes/${props.lote.id}/fechar/contas-previa`, { method: 'POST', body: prazo })) as ContaPrevista[]
    if (vez !== vezPrevia) return
    contasPrevistas.value = Array.isArray(r) ? r : []
    erroPrevia.value = ''
  } catch (e: any) {
    if (vez !== vezPrevia) return
    contasPrevistas.value = []
    erroPrevia.value = mensagemDoServidor(e, 'Não foi possível calcular as contas. Tente de novo.')
  } finally {
    if (vez === vezPrevia) carregandoPrevia.value = false
  }
}
watch(
  () => JSON.stringify(pedirPrevia(pagamento.value, estado)),
  (pedido) => {
    if (esperaPrevia) clearTimeout(esperaPrevia)
    const vez = ++vezPrevia
    const prazo = JSON.parse(pedido) as { parcelas: number; vencimento: string } | null
    contasPrevistas.value = []
    erroPrevia.value = ''
    carregandoPrevia.value = !!prazo
    if (!prazo) return
    esperaPrevia = setTimeout(() => { void lerPrevia(prazo, vez) }, 250)
  },
)

// A prévia das contas recusada (ex.: parcela menor que R$ 0,01) também segura o botão: o servidor
// recusaria o fechamento com a mesma frase.
const pode = computed(() => !carregando.value && !enviando.value && podeFechar(itens.value, marcados.value, divisao.value) && !falta.value
  && !erroPrevia.value)
const botao = computed(() => textoDoBotao(itens.value))

function escrever(d: Divisao) {
  for (const k of Object.keys(campos)) delete campos[k]
  for (const i of itens.value) {
    campos[i.item_id] = {}
    for (const m of marcados.value) campos[i.item_id][m] = String(d[i.item_id]?.[m] ?? 0)
  }
}
function alternar(armazem: string, ligado: boolean) {
  const feito = ligado
    ? marcar(itens.value, marcados.value, divisao.value, armazem)
    : desmarcar(itens.value, marcados.value, divisao.value, armazem)
  marcados.value = feito.marcados
  escrever(feito.divisao)
  erro.value = ''
}
function digitar(item: ItemDoFechar, armazem: string, ev: Event) {
  campos[item.item_id] = { ...(campos[item.item_id] ?? {}), [armazem]: (ev.target as HTMLInputElement).value }
  erro.value = ''
}

async function carregar() {
  carregando.value = true
  erro.value = ''
  try {
    const previa = (await chamar(`/api/importacao/lotes/${props.lote.id}/fechar`)) as PreviaDoFechar
    armazens.value = [...(previa.armazens ?? [])].sort((a, b) => a.localeCompare(b, 'pt-BR'))
    itens.value = previa.itens ?? []
    const feito = daPrevia({ armazens: armazens.value, itens: itens.value, lancadas: previa.lancadas })
    marcados.value = feito.marcados
    escrever(feito.divisao)
    pagamento.value = previa.pagamento ?? null
    if (previa.pagamento) Object.assign(estado, estadoInicial(previa.pagamento, props.iso))
  } catch (e: any) {
    erro.value = textoDaRecusa(e)
    armazens.value = []
    itens.value = []
    pagamento.value = null
  } finally {
    carregando.value = false
  }
}
const falhou = computed(() => !carregando.value && !!erro.value && !armazens.value.length && !itens.value.length)

async function fechar() {
  if (!pode.value) return
  enviando.value = true
  erro.value = ''
  try {
    const corpo: Record<string, unknown> = corpoDoFechar(props.iso, itens.value, marcados.value, divisao.value)
    const pago = corpoPagamento(pagamento.value, estado)
    if (pago) corpo.pagamento = pago
    const novo = await chamar(`/api/importacao/lotes/${props.lote.id}/fechar`, {
      method: 'POST',
      body: corpo,
    })
    emit('fechado', novo)
  } catch (e: any) {
    erro.value = textoDaRecusa(e)
  } finally {
    enviando.value = false
  }
}
function cancelar() {
  if (!enviando.value) emit('cancelar')
}
function tecla(ev: KeyboardEvent) {
  if (ev.key === 'Escape') cancelar()
}

onMounted(() => {
  window.addEventListener('keydown', tecla)
  void carregar()
})
onBeforeUnmount(() => {
  window.removeEventListener('keydown', tecla)
  if (esperaPrevia) clearTimeout(esperaPrevia)
  vezPrevia++
})
</script>

<template>
  <Teleport to="body">
    <div class="fixed inset-0 z-[80] flex items-center justify-center bg-black/40 p-4" @click.self="cancelar">
      <div
        role="dialog"
        aria-modal="true"
        :aria-labelledby="tituloId"
        class="janela-fechar rounded-lg bg-background shadow-xl"
        data-janela-fechar
      >
        <div class="flex items-start justify-between gap-3 border-b px-4 py-3">
          <div class="min-w-0">
            <h3 :id="tituloId" class="text-sm font-semibold" data-titulo-janela>{{ titulo }}</h3>
            <div v-if="!carregando && !falhou" class="fechar-cinza" data-sub-janela>{{ subtitulo }}</div>
          </div>
          <button
            type="button"
            class="text-muted-foreground hover:text-foreground"
            title="Fechar"
            aria-label="Fechar"
            data-acao="x-janela"
            :disabled="enviando"
            @click="cancelar"
          >
            <X class="size-4" />
          </button>
        </div>

        <div class="janela-corpo px-4 py-3">
          <div v-if="carregando" class="fechar-cinza" data-carregando>Carregando…</div>
          <template v-else-if="temPecas">
            <div class="fechar-rotulo">Armazém de entrada *</div>
            <div class="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1" data-armazens>
              <label v-for="a in armazens" :key="a" class="fechar-caixinha">
                <input
                  type="checkbox"
                  :checked="marcados.includes(a)"
                  :disabled="enviando"
                  :data-armazem="a"
                  @change="alternar(a, ($event.target as HTMLInputElement).checked)"
                />
                <span>{{ a }}</span>
              </label>
            </div>

            <table class="fechar-tabela mt-3" data-tabela-fechar>
              <thead>
                <tr>
                  <th class="text-left">Descrição</th>
                  <th class="text-left">Cor</th>
                  <th class="text-left">Código</th>
                  <th class="text-right">Quant.</th>
                  <th v-if="cols.length === 1" class="text-left" data-col-armazem>Armazém</th>
                  <template v-else>
                    <th v-for="a in cols" :key="a" class="text-right" :data-col="a">{{ a }}</th>
                  </template>
                </tr>
              </thead>
              <tbody>
                <tr v-for="i in itens" :key="i.item_id" :data-item="i.item_id">
                  <td class="fechar-descricao" :title="i.descricao">{{ i.descricao }}</td>
                  <td>{{ i.cor }}</td>
                  <td data-codigo>{{ i.codigo }}</td>
                  <td class="text-right tabular-nums" data-quant>{{ i.quantidade }}</td>
                  <td v-if="cols.length === 1" data-armazem-unico>{{ cols[0] }}</td>
                  <template v-else>
                    <td v-for="a in cols" :key="a" class="text-right">
                      <input
                        class="fechar-campo"
                        inputmode="numeric"
                        :value="campos[i.item_id]?.[a] ?? '0'"
                        :disabled="enviando"
                        :data-parte="a"
                        :aria-label="`${i.codigo} no ${a}`"
                        @input="digitar(i, a, $event)"
                      />
                    </td>
                  </template>
                </tr>
              </tbody>
            </table>

            <div v-for="aviso in avisos" :key="aviso" class="fechar-cinza mt-1" data-aviso-soma>{{ aviso }}</div>
            <div v-if="cols.length === 1" class="fechar-cinza mt-2" data-texto-armazens>{{ TEXTO_UM_ARMAZEM }}</div>
            <div v-else-if="cols.length > 1" class="fechar-cinza mt-2" data-texto-armazens>{{ TEXTO_VARIOS }}</div>
            <div class="fechar-cinza mt-2" data-so-davinci>{{ TEXTO_SO_DAVINCI }}</div>
          </template>

          <!-- M-754: a seção Pagamento, separada por uma linha. -->
          <div v-if="!carregando && !falhou && pagamento" class="fechar-pagamento" data-pagamento>
            <div v-if="pagamento.conta_lancada" class="text-xs" data-ja-lancadas>{{ TEXTO_JA_LANCADAS }}</div>
            <template v-else>
              <div class="text-[10px] text-muted-foreground" data-rotulo-pagamento>{{ rotuloPagamento(pagamento) }}</div>
              <div class="mt-1 space-y-2" :role="pagamento.tem_frete ? 'radiogroup' : undefined" data-opcoes-pagamento>
                <div
                  v-if="pagamento.tem_frete"
                  class="fechar-opcao"
                  :class="destino === 'frete' ? 'fechar-opcao-marcada' : ''"
                  data-opcao="frete"
                >
                  <label class="fechar-opcao-cabeca">
                    <input
                      type="radio"
                      :name="`pagamento-${lote.id}`"
                      value="frete"
                      :checked="destino === 'frete'"
                      :disabled="enviando"
                      data-destino="frete"
                      @change="escolherDestino('frete')"
                    />
                    <span class="min-w-0">
                      <span class="block text-xs font-semibold">{{ TITULO_PLANILHA }}</span>
                      <span class="fechar-cinza block" data-texto-planilha>{{ textoPlanilha(pagamento) }}</span>
                    </span>
                  </label>
                </div>
                <div class="fechar-opcao" :class="destino === 'contas' ? 'fechar-opcao-marcada' : ''" data-opcao="contas">
                  <label class="fechar-opcao-cabeca">
                    <input
                      v-if="pagamento.tem_frete"
                      type="radio"
                      :name="`pagamento-${lote.id}`"
                      value="contas"
                      :checked="destino === 'contas'"
                      :disabled="enviando"
                      data-destino="contas"
                      @change="escolherDestino('contas')"
                    />
                    <span class="min-w-0">
                      <span class="block text-xs font-semibold" data-titulo-contas>{{ pagamento.tem_frete ? TITULO_CONTAS : TITULO_SO_CONTAS }}</span>
                      <span class="fechar-cinza block" data-texto-contas>{{ textoContas(pagamento) }}</span>
                    </span>
                  </label>

                  <!-- Na Contas, numa caixa cinza: o Fornecedor (M-876) e o prazo (sem Valor
                       realizado, o aviso no lugar do prazo). -->
                  <div v-if="destino === 'contas'" class="fechar-prazo" data-prazo>
                    <div class="text-[10px] text-muted-foreground" data-rotulo-fornecedor>
                      {{ ROTULO_FORNECEDOR }} <span data-dica-fornecedor>{{ DICA_FORNECEDOR }}</span>
                    </div>
                    <div class="fechar-largura mt-1" data-campo-fornecedor>
                      <ImportacaoFornecedor
                        :valor="estado.fornecedor?.id ?? null"
                        :nome="estado.fornecedor?.nome ?? null"
                        :api="api"
                        :desligado="enviando"
                        rotulo="Fornecedor"
                        pela-esquerda
                        @escolher="escolherFornecedor"
                      />
                    </div>
                    <div v-if="semRealizado(pagamento)" class="fechar-erro mt-2" role="alert" data-sem-realizado>{{ avisoSemRealizado(pagamento) }}</div>
                    <template v-else>
                      <div class="mt-2 text-[10px] text-muted-foreground" data-rotulo-prazo>{{ ROTULO_PRAZO }}</div>
                      <div class="mt-1 flex flex-wrap gap-2">
                        <button
                          type="button"
                          class="h-8 rounded border px-3 text-xs"
                          :class="estado.modo === 'avista' ? 'border-primary bg-primary font-semibold text-primary-foreground' : 'bg-background'"
                          :aria-pressed="estado.modo === 'avista'"
                          :disabled="enviando"
                          data-prazo-modo="avista"
                          @click="estado.modo = 'avista'"
                        >{{ BOTAO_AVISTA }}</button>
                        <button
                          type="button"
                          class="h-8 rounded border px-3 text-xs"
                          :class="estado.modo === 'parcelado' ? 'border-primary bg-primary font-semibold text-primary-foreground' : 'bg-background'"
                          :aria-pressed="estado.modo === 'parcelado'"
                          :disabled="enviando"
                          data-prazo-modo="parcelado"
                          @click="estado.modo = 'parcelado'"
                        >{{ BOTAO_PARCELADO }}</button>
                      </div>
                      <div class="mt-2 flex flex-wrap items-end gap-3">
                        <label v-if="estado.modo === 'avista'" class="block">
                          <span class="block text-[10px] text-muted-foreground">{{ ROTULO_VENCIMENTO }}</span>
                          <input v-model="estado.vencimento" type="date" class="fechar-largura h-8 rounded border bg-background px-2 text-xs" :disabled="enviando" data-campo="vencimento" />
                        </label>
                        <template v-else>
                          <label class="block">
                            <span class="block text-[10px] text-muted-foreground">{{ ROTULO_PARCELAS }}</span>
                            <input v-model="estado.parcelas" type="text" inputmode="numeric" class="h-8 w-20 rounded border bg-background px-2 text-xs" :disabled="enviando" data-campo="parcelas" />
                          </label>
                          <label class="block">
                            <span class="block text-[10px] text-muted-foreground">{{ ROTULO_PRIMEIRO }}</span>
                            <input v-model="estado.vencimento" type="date" class="fechar-largura h-8 rounded border bg-background px-2 text-xs" :disabled="enviando" data-campo="vencimento" />
                          </label>
                        </template>
                      </div>
                      <div class="mt-2 text-[10px] text-muted-foreground">{{ TITULO_PREVIA }}</div>
                      <div v-if="faltaPrazo" class="fechar-cinza" data-falta-prazo>{{ faltaPrazo }}</div>
                      <div v-else-if="carregandoPrevia" class="fechar-cinza" data-previa-carregando>Calculando…</div>
                      <div v-else-if="erroPrevia" class="fechar-erro" role="alert" data-erro-previa>{{ erroPrevia }}</div>
                      <div v-else-if="contasPrevistas.length" class="fechar-contas-moldura">
                        <table class="fechar-contas" data-contas-previstas>
                          <thead>
                            <tr>
                              <th class="text-left">Parcela</th>
                              <th class="text-left">Vencimento</th>
                              <th class="text-right">Valor</th>
                            </tr>
                          </thead>
                          <tbody>
                            <tr v-for="(c, i) in contasPrevistas" :key="i">
                              <td>{{ textoParcela(c.parcela) }}</td>
                              <td>{{ textoDataBr(c.vencimento) }}</td>
                              <td class="text-right tabular-nums">{{ textoReais(c.valor) }}</td>
                            </tr>
                          </tbody>
                        </table>
                      </div>
                    </template>
                  </div>
                </div>
              </div>
            </template>
          </div>
          <div v-if="erro" class="fechar-erro mt-2" role="alert" data-erro-janela>{{ erro }}</div>
        </div>

        <div class="flex items-center justify-end gap-2 border-t px-4 py-3">
          <span v-if="fraseFalta && !falhou" class="fechar-cinza mr-auto" data-falta-pagamento>{{ fraseFalta }}</span>
          <button type="button" class="fechar-botao" data-acao="cancelar-fechar" :disabled="enviando" @click="cancelar">Cancelar</button>
          <button
            v-if="!falhou"
            type="button"
            class="fechar-botao fechar-principal"
            data-acao="confirmar-fechar"
            :disabled="!pode"
            @click="fechar"
          >{{ botao }}</button>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.janela-fechar {
  display: flex;
  flex-direction: column;
  width: 100%;
  max-width: 760px;
  max-height: calc(100vh - 32px);
  color: hsl(var(--foreground));
}
.janela-corpo {
  overflow: auto;
}
.fechar-cinza {
  font-size: 12px;
  color: hsl(var(--muted-foreground));
}
.fechar-rotulo {
  font-size: 11px;
  font-weight: 600;
}
.fechar-caixinha {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  cursor: pointer;
}
.fechar-caixinha input {
  width: 16px;
  height: 16px;
  accent-color: hsl(var(--primary));
}
.fechar-tabela {
  width: 100%;
  border-collapse: collapse;
}
.fechar-tabela th {
  font-size: 11px;
  font-weight: 700;
  padding: 0 8px;
  height: 34px;
  white-space: nowrap;
  border-bottom: 1px solid hsl(var(--border));
}
.fechar-tabela td {
  font-size: 12px;
  padding: 0 8px;
  height: 34px;
  white-space: nowrap;
  border-bottom: 1px solid hsl(var(--border));
}
.fechar-descricao {
  max-width: 280px;
  overflow: hidden;
  text-overflow: ellipsis;
}
.fechar-campo {
  width: 64px;
  height: 24px;
  padding: 0 6px;
  font-size: 12px;
  text-align: right;
  border: 1px solid hsl(var(--border));
  border-radius: 4px;
  background-color: hsl(var(--background));
}
.fechar-campo:focus {
  outline: 1px solid hsl(var(--primary));
  border-color: hsl(var(--primary));
}
.fechar-erro {
  font-size: 12px;
  color: hsl(var(--destructive));
}
/* M-754: a seção Pagamento, separada por uma linha. */
.fechar-pagamento {
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px solid hsl(var(--border));
}
/* M-876: o Fornecedor e o Vencimento com a mesma largura (cabe "Escolher fornecedor" inteiro). */
.fechar-largura {
  width: 160px;
}
.fechar-opcao {
  padding: 8px 10px;
  border: 1px solid hsl(var(--border));
  border-radius: 6px;
}
.fechar-opcao-marcada {
  border-color: hsl(var(--primary));
}
.fechar-opcao-cabeca {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  cursor: pointer;
}
.fechar-opcao-cabeca input {
  margin-top: 2px;
  width: 14px;
  height: 14px;
  flex-shrink: 0;
  accent-color: hsl(var(--primary));
}
.fechar-prazo {
  margin-top: 8px;
  padding: 8px 10px;
  border-radius: 6px;
  background-color: hsl(var(--muted));
}
.fechar-contas-moldura {
  max-height: 180px;
  margin-top: 4px;
  overflow-y: auto;
}
.fechar-contas {
  border-collapse: collapse;
}
.fechar-contas th {
  font-size: 11px;
  font-weight: 700;
  padding: 0 12px 0 0;
  height: 24px;
  white-space: nowrap;
}
.fechar-contas td {
  font-size: 12px;
  padding: 0 12px 0 0;
  height: 24px;
  white-space: nowrap;
}
.fechar-botao {
  height: 30px;
  padding: 0 12px;
  font-size: 12px;
  border: 1px solid hsl(var(--border));
  border-radius: 6px;
  background-color: hsl(var(--background));
}
.fechar-principal {
  border-color: hsl(var(--primary));
  background-color: hsl(var(--primary));
  color: hsl(var(--primary-foreground));
  font-weight: 600;
}
.fechar-botao:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
</style>
