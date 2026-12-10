<script setup lang="ts">
// Admin › Celulares (09/12/2026): a tela do celular ao vivo, por cima de tudo.
// noVNC 1.7.0 copiado em public/vendor/novnc (carregado só aqui, no navegador).
// O WebSocket é aberto aqui mesmo (e entregue ao noVNC) para saber o código de
// fechamento da ponte (ver lib/celulares.ts mensagemFechou e
// apps/api/app/celulares/ponte.py). O ticket vai no subprotocolo, nunca no endereço.
//
// "Encerrar" chama o POST /encerrar ANTES de fechar a ligação (contrato da API):
// a captura para no celular. Fechar a aba ou sair da página também para (a ponte
// manda o "stop" quando a ligação cai).
//
// 10/12/2026: com ws_url_sp na abertura, tenta antes a ligação por São Paulo (os bytes
// ficam no Brasil); se ela não abrir, cai sozinha na de sempre, pela Alemanha, com o
// mesmo ticket (lib/celulares.ts abrirLigacao). A barra de cima mostra por onde foi; sem a
// SP (ws_url_sp vazio, CELULARES_SP_WS_URL desligado) não houve escolha e a barra fica como
// sempre foi, sem o "via".
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { ClipboardPaste, Eye, Hand, House, Layers, Loader2, Power, Undo2, X } from 'lucide-vue-next'
import {
  BOTOES_ANDROID, NOVNC_RFB, TEXTO_VIA, type Abertura, type Celular, type Encerramento, type Tecla, type Via,
  abrirLigacao, enderecoSp, faltaTexto, keysymDoCaractere, mensagemErro, mensagemFechou, podeReabrir,
} from '~/lib/celulares'

const props = defineProps<{ celular: Celular; abertura: Abertura }>()
// fechar: volta à lista com um aviso (ou nenhum); reabrir: pedir o código de novo.
const emit = defineEmits<{ fechar: [aviso: { tipo: 'ok' | 'erro'; texto: string } | null]; reabrir: [] }>()

const { api } = useApi()

type Fase = 'carregando' | 'conectando' | 'ao_vivo' | 'encerrando' | 'fechou'
const fase = ref<Fase>('carregando')
const soOlhar = ref(false)
const motivo = ref('')
const reabrivel = ref(true)
const fimEm = ref(0)
const agora = ref(Date.now())
const colarAberto = ref(false)
const texto = ref('')
const digitando = ref(false)
const avisoColar = ref('')
const via = ref<Via | null>(null)
const alvo = ref<HTMLDivElement | null>(null)
const caixaTexto = ref<HTMLTextAreaElement | null>(null)
// O objeto RFB do noVNC (sem tipos: vem de um módulo carregado em tempo de execução).
const rfb = shallowRef<any>(null)

let ws: WebSocket | null = null
// Saiu da tela no meio da espera pela de São Paulo: desiste dela e não abre a outra.
const desistir = new AbortController()
let codigoFechou = 0
let falhaSenha = false
let porBotao = false
let copiouNoCelular = false
let desmontado = false
// A ligação caiu antes de a ponte rodar (ela é quem manda o "stop" ao fechar): a
// captura ligada pelo Abrir ficaria ligada. Ao sair, a tela manda o Encerrar.
let pararAoSair = false
// Códigos em que a ponte do servidor não chegou a rodar: 0/1006 = não conectou,
// 1008 = recusado antes de aceitar, 4401 = ticket recusado.
const SEM_PONTE = new Set([0, 1006, 1008, 4401])
let chegouAoVivo = false
let relogio: ReturnType<typeof setInterval> | undefined
let tempoAviso: ReturnType<typeof setTimeout> | undefined
// A senha da tela fica só na memória, até conectar.
let senha = props.abertura.senha_vnc

const maxMin = computed(() => Math.round(props.abertura.sessao_max_s / 60))
const ociosoMin = computed(() => Math.round(props.abertura.ocioso_s / 60))
const falta = computed(() => (fimEm.value ? fimEm.value - agora.value : 0))
const aoVivo = computed(() => fase.value === 'ao_vivo')
const mexe = computed(() => aoVivo.value && !soOlhar.value)

function fechou(codigo: number, msg: string) {
  if (fase.value === 'fechou') return
  fase.value = 'fechou'
  motivo.value = msg
  reabrivel.value = podeReabrir(codigo)
  avisoColar.value = ''
  pararAoSair = !chegouAoVivo && SEM_PONTE.has(codigo)
  colarAberto.value = false
  senha = ''
  rfb.value = null
  clearInterval(relogio)
}

async function conectar() {
  let RFB: any
  try {
    // Fora do empacotamento do Vite: o arquivo está em public/ e é carregado como está.
    RFB = (await import(/* @vite-ignore */ NOVNC_RFB)).default
  } catch {
    fechou(0, 'Não deu para carregar a tela. Recarregue a página.')
    return
  }
  if (desmontado || !alvo.value) return
  fase.value = 'conectando'
  let lig: { ws: WebSocket; via: Via } | null
  try {
    lig = await abrirLigacao(props.abertura, {
      local: window.location,
      criar: (url, protocolos) => {
        const s = new WebSocket(url, protocolos)
        s.binaryType = 'arraybuffer'
        return s
      },
      sinal: desistir.signal,
    })
  } catch {
    fechou(0, 'Não deu para abrir a ligação com a tela. Abra de novo.')
    return
  }
  // Daqui até o new RFB tudo roda na mesma volta (sem await): a de São Paulo já chega
  // aberta e o noVNC tem de estar ouvindo antes da 1ª mensagem do celular.
  if (!lig) return
  if (desmontado || porBotao || !alvo.value) {
    try { lig.ws.close() } catch { /* já fechada */ }
    return
  }
  ws = lig.ws
  // O "via" só quando houve escolha (a SP foi oferecida); sem SP, a barra de sempre.
  via.value = enderecoSp(props.abertura.ws_url_sp) ? lig.via : null
  // Registrado antes do noVNC: roda antes do "disconnect" dele.
  ws.addEventListener('close', (e) => { codigoFechou = e.code })
  const r = new RFB(alvo.value, ws, { credentials: { password: senha }, shared: true })
  r.scaleViewport = true
  r.resizeSession = false
  r.clipViewport = false
  r.showDotCursor = true
  r.background = '#0a0a0a'
  r.viewOnly = soOlhar.value
  r.addEventListener('connect', aoConectar)
  r.addEventListener('disconnect', aoDesconectar)
  r.addEventListener('credentialsrequired', () => r.sendCredentials({ password: senha }))
  r.addEventListener('securityfailure', () => { falhaSenha = true })
  rfb.value = r
}

function aoConectar() {
  chegouAoVivo = true
  fase.value = 'ao_vivo'
  senha = ''
  fimEm.value = Date.now() + props.abertura.sessao_max_s * 1000
  agora.value = Date.now()
  clearInterval(relogio)
  relogio = setInterval(() => { agora.value = Date.now() }, 1000)
  rfb.value?.focus()
}

function aoDesconectar() {
  if (porBotao || desmontado) return
  const conectado = fase.value === 'ao_vivo'
  let msg: string
  if (falhaSenha) msg = 'A senha da tela não bateu. Cole de novo a senha do preparo em Editar.'
  else if (!conectado && (codigoFechou === 1006 || codigoFechou === 0)) msg = 'Não conectou na tela. Abra de novo.'
  else msg = mensagemFechou(codigoFechou, { max_min: maxMin.value, ocioso_min: ociosoMin.value })
  fechou(codigoFechou, msg)
}

function alternarSoOlhar() {
  soOlhar.value = !soOlhar.value
  if (rfb.value) rfb.value.viewOnly = soOlhar.value
  if (!soOlhar.value) rfb.value?.focus()
}

// Voltar / Início / Apps abertos (atalhos do droidVNC-NG).
function apertar(teclas: Tecla[]) {
  const r = rfb.value
  if (!r || !mexe.value) return
  for (const t of teclas) r.sendKey(t.keysym, t.code, true)
  for (const t of [...teclas].reverse()) r.sendKey(t.keysym, t.code, false)
  r.focus()
}

async function abrirColar() {
  if (!mexe.value) return
  avisoColar.value = ''
  colarAberto.value = true
  await nextTick()
  caixaTexto.value?.focus()
}

function mostrarAviso(msg: string) {
  avisoColar.value = msg
  clearTimeout(tempoAviso)
  tempoAviso = setTimeout(() => { avisoColar.value = '' }, 8000)
}

// Digita no campo selecionado do celular, letra por letra (não passa pela área de transferência).
async function digitar() {
  const r = rfb.value
  const t = texto.value
  if (!r || !t || !mexe.value || digitando.value) return
  digitando.value = true
  try {
    for (const ch of t) {
      if (!rfb.value || !mexe.value) break
      const ks = keysymDoCaractere(ch)
      if (ks !== null) r.sendKey(ks, '')
      await new Promise((ok) => setTimeout(ok, 25))
    }
  } finally {
    digitando.value = false
  }
  texto.value = ''
  colarAberto.value = false
  mostrarAviso('Digitado no campo do celular.')
  r.focus()
}

// Põe o texto na área de transferência do celular (lá: tocar e segurar no campo › Colar).
function copiar() {
  const r = rfb.value
  if (!r || !texto.value || !mexe.value) return
  r.clipboardPasteFrom(texto.value)
  copiouNoCelular = true
  texto.value = ''
  colarAberto.value = false
  mostrarAviso('Copiado no celular: toque e segure no campo e escolha Colar. Ao encerrar, apagamos.')
  r.focus()
}

async function encerrar() {
  if (fase.value === 'encerrando') return
  porBotao = true
  // Ainda esperando a de São Paulo: desiste dela (e não abre a outra).
  desistir.abort()
  fase.value = 'encerrando'
  colarAberto.value = false
  const r = rfb.value
  // Apaga o que foi copiado na área de transferência do celular (senha, por exemplo).
  if (r && copiouNoCelular) {
    try {
      r.viewOnly = false
      r.clipboardPasteFrom('')
    } catch { /* a ligação já caiu */ }
  }
  let res: Encerramento | null = null
  let erro = ''
  try {
    res = await api<Encerramento>(`/api/celulares/${props.celular.id}/encerrar`, { method: 'POST', timeout: 25000, retry: 0 })
  } catch (e) {
    erro = mensagemErro(e)
  }
  try { r?.disconnect() } catch { /* já fechada */ }
  rfb.value = null
  senha = ''
  const nome = props.celular.nome
  if (res?.parou) emit('fechar', { tipo: 'ok', texto: `Encerrado. A tela de ${nome} parou.` })
  else if (res) emit('fechar', { tipo: 'erro', texto: `Fechado aqui, mas ${nome} não confirmou que parou. Ele para sozinho em até 30 min.` })
  else emit('fechar', { tipo: 'erro', texto: `Fechado aqui (${erro}). A tela de ${nome} para quando a ligação cai.` })
}

// Sem ponte, ninguém mandou o "stop": manda o Encerrar (sem esperar nem avisar).
function pararSeFicouLigada() {
  if (!pararAoSair) return
  pararAoSair = false
  api(`/api/celulares/${props.celular.id}/encerrar`, { method: 'POST', timeout: 25000, retry: 0 }).catch(() => {})
}

function voltar() {
  pararSeFicouLigada()
  emit('fechar', null)
}

// Abrir de novo: o próximo Abrir (mesma pessoa) reaproveita a captura, sem "stop" no meio.
function reabrir() {
  pararAoSair = false
  emit('reabrir')
}

onMounted(() => {
  document.body.style.overflow = 'hidden'
  void conectar()
})

onBeforeUnmount(() => {
  desmontado = true
  desistir.abort()
  document.body.style.overflow = ''
  clearInterval(relogio)
  clearTimeout(tempoAviso)
  senha = ''
  pararSeFicouLigada()
  // Saiu da página sem Encerrar: fechar a ligação faz o servidor mandar o "stop".
  try { rfb.value?.disconnect() } catch { /* já fechada */ }
  try { if (ws && ws.readyState < 2) ws.close() } catch { /* já fechada */ }
  rfb.value = null
})
</script>

<template>
  <Teleport to="body">
    <div
      data-tela
      class="celular-tela fixed inset-0 z-[60] flex flex-col bg-neutral-950 text-white"
      role="dialog"
      aria-modal="true"
      :aria-label="`Tela do celular ${celular.nome}`"
    >
      <!-- Barra de cima: quem é, tempo e os botões grandes. -->
      <header class="flex flex-wrap items-center gap-2 border-b border-white/10 px-3 py-2">
        <div class="mr-auto flex min-w-0 items-center gap-2">
          <span
            class="size-3 shrink-0 rounded-full"
            :class="aoVivo ? 'bg-emerald-400 ring-4 ring-emerald-400/20' : 'bg-zinc-500'"
            aria-hidden="true"
          />
          <div class="min-w-0">
            <div class="truncate text-base font-semibold leading-tight">{{ celular.nome }}</div>
            <div class="truncate text-xs text-white/60">
              {{ celular.titular }}
              <template v-if="aoVivo"> · <span :class="falta < 120000 ? 'font-semibold text-amber-300' : ''">{{ faltaTexto(falta) }}</span></template>
              <span v-if="via" data-via :title="via === 'sp' ? 'A tela passa pelo servidor de São Paulo.' : 'A tela passa pelo servidor da Alemanha.'" class="text-[11px] text-white/40"> · {{ TEXTO_VIA[via] }}</span>
            </div>
          </div>
        </div>
        <button
          v-if="fase !== 'fechou'"
          type="button"
          class="tela-botao"
          :class="soOlhar ? 'bg-amber-400 text-black hover:bg-amber-300' : 'bg-white/10 hover:bg-white/20'"
          data-botao="so-olhar"
          :aria-pressed="soOlhar"
          :disabled="!aoVivo"
          @click="alternarSoOlhar"
        >
          <Eye v-if="soOlhar" class="size-5" /><Hand v-else class="size-5" />
          {{ soOlhar ? 'Só olhando' : 'Só olhar' }}
        </button>
        <button v-if="fase !== 'fechou'" type="button" data-botao="colar" class="tela-botao bg-white/10 hover:bg-white/20" :disabled="!mexe" @click="abrirColar">
          <ClipboardPaste class="size-5" /> Colar texto
        </button>
        <button
          v-if="fase !== 'fechou'"
          type="button"
          data-botao="encerrar"
          class="tela-botao bg-red-600 hover:bg-red-500"
          :disabled="fase === 'encerrando'"
          @click="encerrar"
        >
          <Loader2 v-if="fase === 'encerrando'" class="size-5 animate-spin" /><Power v-else class="size-5" />
          {{ fase === 'encerrando' ? 'Encerrando…' : 'Encerrar' }}
        </button>
      </header>

      <!-- A tela do celular (o noVNC desenha aqui e ajusta ao espaço). -->
      <div class="relative min-h-0 flex-1">
        <div ref="alvo" data-alvo class="absolute inset-0" />

        <div
          v-if="fase === 'carregando' || fase === 'conectando'"
          class="absolute inset-0 flex flex-col items-center justify-center gap-3 text-white/80"
        >
          <Loader2 class="size-10 animate-spin" />
          <p class="text-base">Ligando a tela…</p>
        </div>

        <div v-if="fase === 'fechou'" class="absolute inset-0 flex items-center justify-center bg-neutral-950/90 p-4">
          <div role="alert" data-fechou class="w-full max-w-sm space-y-4 rounded-xl border border-white/15 bg-neutral-900 p-5 text-center">
            <p class="text-lg font-semibold">A tela fechou</p>
            <p data-motivo class="text-sm text-white/80">{{ motivo }}</p>
            <div class="flex flex-col gap-2 sm:flex-row">
              <button
                v-if="reabrivel"
                type="button"
                data-botao="reabrir"
                class="tela-botao flex-1 justify-center bg-emerald-600 hover:bg-emerald-500"
                @click="reabrir"
              >Abrir de novo</button>
              <button type="button" data-botao="voltar-lista" class="tela-botao flex-1 justify-center bg-white/10 hover:bg-white/20" @click="voltar">
                Voltar à lista
              </button>
            </div>
          </div>
        </div>

        <p
          v-if="avisoColar"
          data-aviso-colar
          role="status"
          class="pointer-events-none absolute inset-x-0 bottom-3 mx-auto w-fit max-w-[90%] rounded-lg bg-black/80 px-3 py-2 text-center text-sm"
        >{{ avisoColar }}</p>
      </div>

      <!-- Botões do Android (o mouse não faz os gestos da borda). -->
      <footer v-if="fase !== 'fechou'" class="flex flex-wrap items-center justify-center gap-2 border-t border-white/10 px-3 py-2">
        <button type="button" data-botao="android-voltar" class="tela-botao bg-white/10 hover:bg-white/20" :disabled="!mexe" @click="apertar(BOTOES_ANDROID.voltar)">
          <Undo2 class="size-5" /> Voltar
        </button>
        <button type="button" data-botao="android-inicio" class="tela-botao bg-white/10 hover:bg-white/20" :disabled="!mexe" @click="apertar(BOTOES_ANDROID.inicio)">
          <House class="size-5" /> Início
        </button>
        <button type="button" data-botao="android-apps" class="tela-botao bg-white/10 hover:bg-white/20" :disabled="!mexe" @click="apertar(BOTOES_ANDROID.apps)">
          <Layers class="size-5" /> Apps abertos
        </button>
        <p class="w-full text-center text-xs text-white/50">
          <template v-if="soOlhar">Só olhando: toques e teclas não vão ao celular. </template>
          Fecha sozinha em {{ maxMin }} min, ou com {{ ociosoMin }} min sem mexer.
        </p>
      </footer>

      <!-- Colar texto: digita no campo do celular ou põe na área de transferência dele. -->
      <div
        v-if="colarAberto"
        class="absolute inset-0 z-10 flex items-center justify-center bg-black/60 p-4"
        @click.self="colarAberto = false"
      >
        <form
          data-janela="colar"
          role="dialog"
          aria-modal="true"
          aria-label="Colar texto no celular"
          class="w-full max-w-md space-y-3 rounded-xl bg-background p-5 text-foreground shadow-xl"
          @submit.prevent="digitar"
        >
          <div class="flex items-start">
            <h2 class="text-lg font-semibold">Colar texto no celular</h2>
            <button type="button" class="ml-auto rounded-md p-1 text-muted-foreground hover:bg-accent" aria-label="fechar" @click="colarAberto = false">
              <X class="size-5" />
            </button>
          </div>
          <p class="text-sm text-muted-foreground">Antes, toque no campo do celular (e-mail, senha…).</p>
          <textarea
            ref="caixaTexto"
            v-model="texto"
            data-campo="texto"
            rows="3"
            maxlength="500"
            autocomplete="off"
            autocapitalize="off"
            spellcheck="false"
            class="w-full rounded-md border border-input bg-background px-3 py-2 font-mono text-base focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            placeholder="Cole ou digite aqui"
          />
          <div class="flex flex-col gap-2 sm:flex-row">
            <Button type="submit" data-botao="digitar" class="h-12 flex-1 text-base" :disabled="!texto || digitando">
              <Loader2 v-if="digitando" class="mr-2 size-5 animate-spin" />
              {{ digitando ? 'Digitando…' : 'Digitar no campo' }}
            </Button>
            <Button type="button" data-botao="copiar" variant="outline" class="h-12 flex-1 text-base" :disabled="!texto || digitando" @click="copiar">
              Copiar no celular
            </Button>
          </div>
        </form>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.celular-tela {
  height: 100dvh;
}
.tela-botao {
  display: inline-flex;
  align-items: center;
  gap: 0.5rem;
  min-height: 2.75rem;
  padding: 0 1rem;
  border-radius: 0.6rem;
  font-size: 0.95rem;
  font-weight: 600;
  transition: background-color 0.15s;
}
.tela-botao:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}
.tela-botao:focus-visible {
  outline: 2px solid #fff;
  outline-offset: 2px;
}
</style>
