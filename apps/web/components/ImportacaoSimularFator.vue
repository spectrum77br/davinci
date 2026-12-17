<script setup lang="ts">
// M-990 (Prévia 157, 16/12/2026) — Compras › Cotação: a janela "Simular fator · <produto>", com
// "<fornecedor> · <departamento>" embaixo do título. Abre pelo link "Simular" da coluna Fator (só na
// linha com Valor USD).
//  - Esquerda: o grupo PRODUTO (Valor USD e "MOQ (capacidade do container)", da linha) e todos os itens
//    do Simulador já com os valores do produto (os do Simulador e, por cima, os que ele mudou só para
//    ele: simulador_proprio). Aqui o câmbio é editável. Embaixo: "Vêm do Simulador; o que mudar aqui fica
//    só neste produto". O que difere do Simulador fica marcado.
//  - Direita: a conta (POST /api/importacao/simulador/calcular com o `proprio` = só o que difere) e
//    "Fator estimado: 2,03 · chega por R$ 223,84 (preço base R$ 240,00 não muda)".
//  - Rodapé: "A simulação vai para as Fotos do produto" | Cancelar | "Usar fator 2,03" (amarelo; quem
//    edita): POST /cotacao-itens/{id}/usar-fator {quantidade, valor_usd, proprio}, que grava o fator, o
//    MOQ, o Valor USD e o simulador_proprio (só o que difere), e o PDF da simulação nas Fotos (M-989).
//    O preço base (Valor R$) não muda. A resposta vai para a lista (`usado`), que fecha a janela e avisa
//    se o PDF não subiu.
// Quem só vê também simula (a conta é de leitura), mas não tem o "Usar fator".
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { X } from 'lucide-vue-next'
import {
  CHAVE_CAMBIO, GRUPO_PRODUTO, GRUPOS_SIMULADOR, TEXTO_VAI_PARA_FOTOS, TEXTO_VEM_DO_SIMULADOR,
  proprioDiferente, rotuloCambio, subtituloDoItem, textoDoErro, textoFatorEstimado, textoUsarFator,
  tituloSimular, valoresDoProduto,
  type Calculo, type CotacaoItem, type RespostaUsarFator, type Simulador,
} from '~/lib/importacaoCotacao'

const props = defineProps<{
  item: CotacaoItem
  /** celular | eletro | mala (o subtítulo). */
  departamento: string
  podeEditar: boolean
  api?: (path: string, opts?: any) => Promise<any>
}>()
const emit = defineEmits<{
  fechar: []
  usado: [resposta: RespostaUsarFator]
}>()

const { api: apiPadrao } = useApi()
const chamar = (path: string, opts?: any): Promise<any> => (props.api ?? apiPadrao)(path, opts)

const tituloId = `simular-${props.item.id}`
const GRUPOS = [GRUPO_PRODUTO, ...GRUPOS_SIMULADOR]

const sim = ref<Simulador | null>(null)
const carregando = ref(true)
const erroLeitura = ref<string | null>(null)
const valores = ref<Record<string, number | null>>({})
const base = computed(() => (sim.value ? valoresDoProduto(sim.value, null) : null))
const aviso = ref<string | null>(null)

const calc = ref<Calculo | null>(null)
const calculando = ref(false)
const erroConta = ref<string | null>(null)
const enviando = ref(false)
const erroEnvio = ref<string | null>(null)

const quantidade = computed(() => valores.value.moq ?? null)
const valorUsd = computed(() => valores.value.valor_usd ?? null)
const proprio = computed(() => (sim.value ? proprioDiferente(sim.value, valores.value) : {}))
const vazioConta = computed(() => {
  if (!(Number(valorUsd.value) > 0)) return 'Preencha o Valor USD para fazer a conta.'
  if (!(Number(quantidade.value) > 0)) return 'Preencha o MOQ (capacidade do container) para fazer a conta.'
  return ''
})
const fatorTexto = computed(() => (calc.value ? textoFatorEstimado(calc.value, props.item.valor_brl) : ''))
const botao = computed(() => textoUsarFator(calc.value))
const pode = computed(() => props.podeEditar && !!calc.value && !calculando.value && !enviando.value && !erroConta.value && !vazioConta.value)

async function carregar() {
  carregando.value = true
  erroLeitura.value = null
  try {
    const s = (await chamar('/api/importacao/simulador')) as Simulador
    sim.value = s
    valores.value = {
      valor_usd: props.item.valor_usd ?? null,
      moq: props.item.moq ?? null,
      ...valoresDoProduto(s, props.item.simulador_proprio),
    }
  } catch (e: any) {
    erroLeitura.value = textoDoErro(e, 'Não foi possível ler o Simulador. Tente de novo.')
  } finally {
    carregando.value = false
  }
  if (sim.value) void calcular()
}

let vez = 0
async function calcular() {
  const minha = ++vez
  erroConta.value = null
  if (vazioConta.value) {
    calc.value = null
    calculando.value = false
    return
  }
  calculando.value = true
  try {
    const r = (await chamar('/api/importacao/simulador/calcular', {
      method: 'POST',
      body: { valor_unitario_usd: valorUsd.value, quantidade: quantidade.value, proprio: proprio.value },
    })) as Calculo
    if (minha !== vez) return
    calc.value = r
  } catch (e: any) {
    if (minha !== vez) return
    calc.value = null
    erroConta.value = textoDoErro(e, 'Não foi possível fazer a conta. Tente de novo.')
  } finally {
    if (minha === vez) calculando.value = false
  }
}
function mudar(chave: string, valor: number | null) {
  valores.value = { ...valores.value, [chave]: valor }
  aviso.value = null
  erroEnvio.value = null
  void calcular()
}
function invalido(texto: string) {
  aviso.value = texto
}

async function usar() {
  if (!pode.value) return
  enviando.value = true
  erroEnvio.value = null
  try {
    const r = (await chamar(`/api/importacao/cotacao-itens/${props.item.id}/usar-fator`, {
      method: 'POST',
      body: { quantidade: quantidade.value, valor_usd: valorUsd.value, proprio: proprio.value },
    })) as RespostaUsarFator
    emit('usado', r)
  } catch (e: any) {
    erroEnvio.value = textoDoErro(e, 'Não foi possível usar o fator. Tente de novo.')
  } finally {
    enviando.value = false
  }
}
function cancelar() {
  if (!enviando.value) emit('fechar')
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
  vez++
})
</script>

<template>
  <Teleport to="body">
    <div class="fixed inset-0 z-[80] flex items-center justify-center bg-black/40 p-4" @click.self="cancelar">
      <div role="dialog" aria-modal="true" :aria-labelledby="tituloId" class="janela-simular rounded-lg bg-background shadow-xl" data-janela-simular>
        <div class="flex items-start justify-between gap-3 border-b px-4 py-3">
          <div class="min-w-0">
            <h3 :id="tituloId" class="text-sm font-semibold" data-titulo-janela>{{ tituloSimular(item) }}</h3>
            <div class="janela-cinza" data-sub-janela>{{ subtituloDoItem(item, departamento) }}</div>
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
          <div v-if="carregando" class="janela-cinza" data-carregando>Carregando…</div>
          <div v-else-if="erroLeitura" class="janela-erro" role="alert" data-erro-leitura>{{ erroLeitura }}</div>
          <div v-else class="simular-colunas">
            <div>
              <ImportacaoSimuladorCampos
                :grupos="GRUPOS"
                :valores="valores"
                :rotulo-cambio="rotuloCambio(sim?.data_cambio)"
                :vazios="['valor_usd', 'moq']"
                :base="base"
                :editavel="!enviando"
                @mudar="mudar"
                @invalido="invalido"
              />
              <div class="janela-cinza mt-2" data-vem-do-simulador>{{ TEXTO_VEM_DO_SIMULADOR }}</div>
              <div v-if="aviso" class="janela-erro mt-1" role="alert" data-aviso-campo>{{ aviso }}</div>
            </div>
            <div class="simular-direita">
              <ImportacaoSimuladorConta :calculo="calc" :carregando="calculando" :erro="erroConta" :vazio="vazioConta" />
              <div v-if="calc && !erroConta" class="simular-fator" data-fator-estimado>{{ fatorTexto }}</div>
            </div>
          </div>
          <div v-if="erroEnvio" class="janela-erro mt-2" role="alert" data-erro-janela>{{ erroEnvio }}</div>
        </div>

        <div class="flex items-center justify-end gap-2 border-t px-4 py-3">
          <span v-if="podeEditar" class="janela-cinza mr-auto" data-vai-para-fotos>{{ TEXTO_VAI_PARA_FOTOS }}</span>
          <button type="button" class="janela-botao" data-acao="cancelar-simular" :disabled="enviando" @click="cancelar">Cancelar</button>
          <button
            v-if="podeEditar"
            type="button"
            class="janela-botao janela-principal"
            data-acao="usar-fator"
            :disabled="!pode"
            @click="usar"
          >{{ botao }}</button>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
/* Larga: os valores à esquerda e a conta à direita (em tela estreita, uma embaixo da outra). */
.janela-simular {
  display: flex;
  flex-direction: column;
  width: 100%;
  max-width: 1000px;
  max-height: calc(100vh - 32px);
  color: hsl(var(--foreground));
}
.janela-corpo {
  overflow: auto;
}
.simular-colunas {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 20px;
  align-items: start;
}
@media (min-width: 900px) {
  .simular-colunas {
    grid-template-columns: minmax(0, 420px) minmax(0, 1fr);
  }
}
.simular-direita {
  position: sticky;
  top: 0;
}
.simular-fator {
  margin-top: 10px;
  font-size: 13px;
  font-weight: 700;
}
.janela-cinza {
  font-size: 12px;
  color: hsl(var(--muted-foreground));
}
.janela-erro {
  font-size: 12px;
  color: hsl(var(--destructive));
}
.janela-botao {
  height: 30px;
  padding: 0 12px;
  font-size: 12px;
  border: 1px solid hsl(var(--border));
  border-radius: 6px;
  background-color: hsl(var(--background));
}
.janela-principal {
  border-color: hsl(var(--primary));
  background-color: hsl(var(--primary));
  color: hsl(var(--primary-foreground));
  font-weight: 600;
}
.janela-botao:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
</style>
