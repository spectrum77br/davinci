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
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { X } from 'lucide-vue-next'
import type { LoteImportacao } from '~/lib/importacaoLote'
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
const pode = computed(() => !carregando.value && !enviando.value && podeFechar(itens.value, marcados.value, divisao.value))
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
  } catch (e: any) {
    erro.value = textoDaRecusa(e)
    armazens.value = []
    itens.value = []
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
    const novo = await chamar(`/api/importacao/lotes/${props.lote.id}/fechar`, {
      method: 'POST',
      body: corpoDoFechar(props.iso, itens.value, marcados.value, divisao.value),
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
onBeforeUnmount(() => window.removeEventListener('keydown', tecla))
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
          <div v-if="erro" class="fechar-erro mt-2" role="alert" data-erro-janela>{{ erro }}</div>
        </div>

        <div class="flex items-center justify-end gap-2 border-t px-4 py-3">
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
