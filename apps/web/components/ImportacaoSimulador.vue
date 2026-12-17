<script setup lang="ts">
// M-990 (Prévia 157, 16/12/2026) — Compras › Celular/Eletro/Mala › Simulador (a última sub-aba). É o
// MESMO Simulador nos três departamentos (decisão do dono; servidor da M-987: GET/PATCH
// /api/importacao/simulador e POST /simulador/calcular).
//  - Esquerda: os grupos com o valor à direita (components/ImportacaoSimuladorCampos.vue): CÂMBIO E
//    FRETE ("Câmbio do dia · PTAX venda 16/12", travado: vem do Banco Central uma vez por dia; o câmbio
//    de Compras, a Taxa de cada lote, é outro e não se mistura), IMPOSTOS NA IMPORTAÇÃO, TAXAS POR
//    CONTAINER (R$), SOBRE O SUBTOTAL e SOBRE O CIF; embaixo, "O mesmo Simulador para Celular, Eletro e
//    Mala". Mudar um valor grava na hora (PATCH só com ele), só para quem pode editar (`pode_editar` do
//    servidor); alíquota em % na tela e em fração no servidor. A recusa volta o valor e avisa.
//  - Direita: o quadro "Teste" com Valor unitário (US$) e Quantidade (começa com o exemplo da planilha
//    do dono: US$ 20,38 × 2.050), a conta linha a linha em US$ e R$ (components/ImportacaoSimuladorConta.vue)
//    e "Fator: 2,05". A conta se refaz ao digitar (300 ms depois da última tecla) e depois de gravar.
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { AlertCircle, X } from 'lucide-vue-next'
import {
  CHAVE_CAMBIO, GRUPOS_SIMULADOR, TEXTO_SIMULADOR_UNICO,
  lerInteiro, lerNumero, rotuloCambio, textoDoErro, textoFatorTeste,
  type Calculo, type Simulador,
} from '~/lib/importacaoCotacao'

const props = defineProps<{
  /** O `api` da página (conta as gravações para a releitura automática). */
  api?: (path: string, opts?: any) => Promise<any>
}>()

const { api: apiPadrao } = useApi()
const chamar = (path: string, opts?: any): Promise<any> => (props.api ?? apiPadrao)(path, opts)

const ROTA = '/api/importacao/simulador'
const sim = ref<Simulador | null>(null)
const carregando = ref(true)
const falhou = ref(false)
const aviso = ref<string | null>(null)
const podeEditar = computed(() => !!sim.value?.pode_editar)
const valores = computed<Record<string, number | null>>(() => {
  const s = sim.value
  if (!s) return {}
  return { ...(s as Record<string, number | null>), [CHAVE_CAMBIO]: s.cambio_dia ?? null }
})

async function ler() {
  carregando.value = true
  try {
    sim.value = (await chamar(ROTA)) as Simulador
    falhou.value = false
  } catch {
    falhou.value = true
  } finally {
    carregando.value = false
  }
  if (sim.value) void calcular()
}

// Cada campo grava sozinho; a resposta (o Simulador inteiro) entra, e o campo que alguém está
// digitando não muda (vTextoCampo).
async function mudar(chave: string, valor: number | null) {
  const s = sim.value
  if (!s || !podeEditar.value || chave === CHAVE_CAMBIO) return
  const antes = s[chave] ?? null
  sim.value = { ...s, [chave]: valor }
  aviso.value = null
  try {
    const novo = (await chamar(ROTA, { method: 'PATCH', body: { [chave]: valor } })) as Simulador
    if (novo && typeof novo === 'object') sim.value = { ...sim.value, ...novo }
  } catch (e: any) {
    if (sim.value) sim.value = { ...sim.value, [chave]: antes }
    aviso.value = textoDoErro(e, 'Não foi possível gravar o valor. Tente de novo.')
  }
  void calcular()
}
function invalido(texto: string) {
  aviso.value = texto
}

// ── O quadro Teste ──
const testeUsd = ref('20,38')
const testeQtd = ref('2.050')
const calc = ref<Calculo | null>(null)
const calculando = ref(false)
const erroConta = ref<string | null>(null)
const vazioConta = ref('')
let vez = 0
let espera: ReturnType<typeof setTimeout> | null = null
function agendar() {
  if (espera) clearTimeout(espera)
  espera = setTimeout(() => { espera = null; void calcular() }, 300)
}
async function calcular() {
  if (espera) { clearTimeout(espera); espera = null }
  const minha = ++vez
  const usd = lerNumero(testeUsd.value)
  const qtd = lerInteiro(testeQtd.value)
  erroConta.value = null
  if (usd == null || Number.isNaN(usd) || usd <= 0 || qtd == null || Number.isNaN(qtd) || qtd <= 0) {
    calc.value = null
    calculando.value = false
    vazioConta.value = usd != null && (Number.isNaN(usd) || usd <= 0)
      ? 'Valor unitário: digite um valor, como 20,38.'
      : qtd != null && (Number.isNaN(qtd) || qtd <= 0)
        ? 'Quantidade: digite um número inteiro, como 2.050.'
        : 'Preencha o Valor unitário e a Quantidade.'
    return
  }
  calculando.value = true
  try {
    const r = (await chamar(`${ROTA}/calcular`, { method: 'POST', body: { valor_unitario_usd: usd, quantidade: qtd } })) as Calculo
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

onMounted(() => { void ler() })
onBeforeUnmount(() => {
  if (espera) clearTimeout(espera)
  vez++
})

// Para o teste (tests/importacao-cotacao-m990.cjs).
defineExpose({ calcular, ler })
</script>

<template>
  <div class="space-y-[13px]" data-aba-simulador>
    <div v-if="aviso" class="text-sm text-destructive flex items-center gap-2" data-aviso-simulador>
      <AlertCircle class="size-3.5" /> {{ aviso }}
      <button
        type="button"
        class="inline-flex items-center rounded hover:opacity-70"
        title="Fechar o aviso"
        aria-label="Fechar o aviso"
        data-acao="fechar-aviso-simulador"
        @click="aviso = null"
      >
        <X class="size-3.5" />
      </button>
    </div>

    <div v-if="carregando && !sim" class="text-xs text-muted-foreground" data-simulador-carregando>Carregando…</div>
    <div v-else-if="falhou && !sim" class="text-xs text-destructive" data-simulador-falhou>Não foi possível ler o Simulador. Tente de novo.</div>

    <div v-else-if="sim" class="sim-colunas">
      <div class="sim-quadro" data-simulador-valores>
        <ImportacaoSimuladorCampos
          :grupos="GRUPOS_SIMULADOR"
          :valores="valores"
          :rotulo-cambio="rotuloCambio(sim.data_cambio)"
          :travados="[CHAVE_CAMBIO]"
          :editavel="podeEditar"
          @mudar="mudar"
          @invalido="invalido"
        />
        <div class="sim-nota" data-simulador-unico>{{ TEXTO_SIMULADOR_UNICO }}</div>
      </div>

      <div class="sim-quadro" data-quadro-teste>
        <div class="sim-quadro-titulo" data-titulo-teste>Teste</div>
        <div class="flex flex-wrap items-end gap-3">
          <label class="block">
            <span class="sim-rotulo-campo">Valor unitário (US$)</span>
            <input
              v-model="testeUsd"
              type="text"
              inputmode="decimal"
              autocomplete="off"
              class="sim-campo-teste"
              data-teste="valor"
              @input="agendar"
            />
          </label>
          <label class="block">
            <span class="sim-rotulo-campo">Quantidade</span>
            <input
              v-model="testeQtd"
              type="text"
              inputmode="numeric"
              autocomplete="off"
              class="sim-campo-teste"
              data-teste="quantidade"
              @input="agendar"
            />
          </label>
        </div>
        <div class="mt-3">
          <ImportacaoSimuladorConta :calculo="calc" :carregando="calculando" :erro="erroConta" :vazio="vazioConta" />
        </div>
        <div v-if="calc && !erroConta" class="sim-fator" data-fator-teste>{{ textoFatorTeste(calc.fator) }}</div>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* Duas colunas lado a lado (em tela estreita, uma embaixo da outra). */
.sim-colunas {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}
@media (min-width: 1024px) {
  .sim-colunas {
    grid-template-columns: minmax(0, 440px) minmax(0, 560px);
  }
}
.sim-quadro {
  padding: 12px;
  border: 0.75px solid rgb(229, 231, 235);
  border-radius: 6px;
  background-color: hsl(var(--background));
}
.sim-quadro-titulo {
  margin-bottom: 8px;
  font-size: 13px;
  font-weight: 600;
}
.sim-nota {
  margin-top: 10px;
  font-size: 12px;
  color: hsl(var(--muted-foreground));
}
.sim-rotulo-campo {
  display: block;
  font-size: 10px;
  color: hsl(var(--muted-foreground));
}
.sim-campo-teste {
  width: 140px;
  height: 28px;
  padding: 0 8px;
  font-size: 12px;
  text-align: right;
  font-variant-numeric: tabular-nums;
  border: 0.75px solid rgb(229, 231, 235);
  border-radius: 4px;
  background-color: hsl(var(--background));
}
.sim-campo-teste:focus {
  outline: 1px solid hsl(var(--primary));
  border-color: hsl(var(--primary));
}
.sim-fator {
  margin-top: 10px;
  font-size: 14px;
  font-weight: 700;
}
</style>
