<script setup lang="ts">
// Admin › Celulares (09/12/2026). Plano aprovado pelo dono:
// relatorios/celulares_prontidao/plano.md. Os celulares da facial ficam na casa
// do titular; daqui você abre a tela deles (com o segundo código), liga o IP da
// loja, entra no Mercado Livre e clica em Encerrar antes da facial.
//
// Só o dono e os admins de CELULARES_USUARIOS (o /me manda `celulares: true`);
// para os outros, inclusive admin, a página responde como se não existisse. A
// API confere de novo (apps/api/app/routers/celulares.py).
//
// O que NÃO muda: o IP da loja no celular (Empresas › Usar este IP no celular).
//
// M-975 (Prévia 172, dono 16/12/2026): quem tem a caixinha Celulares Ver do grupo (o /me manda
// `celulares_ver: true`) entra e vê SÓ a lista, sem a configuração (a API não manda). Abrir,
// Cadastrar, Editar, Encerrar e o "Para preparar um celular" aparecem só para quem abre
// (`celulares: true`, o dono e CELULARES_USUARIOS).
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { Check, ChevronDown, Copy, Loader2, MonitorSmartphone, Pencil, Plus, Power, RefreshCw, Smartphone, TriangleAlert, X } from 'lucide-vue-next'
import {
  type Abertura, type Celular, type Encerramento, type Servidor,
  avisoVpn, bolinhaVerde, dicaEstado, haQuanto, hora, mensagemErro, podeAbrir, textoEstado, textoArquivoChaves,
} from '~/lib/celulares'

definePageMeta({
  middleware: [
    (to) => {
      const auth = useAuthStore()
      if (auth.user?.celulares_ver !== true) {
        // Mesma resposta de uma página que não existe (como o Histórico).
        return abortNavigation(
          createError({ statusCode: 404, statusMessage: `Page not found: ${to.fullPath}`, fatal: true }),
        )
      }
    },
  ],
})

const { api } = useApi()
const auth = useAuthStore()
// M-975: abre e configura (o dono e o admin de confiança). Sem isto, só a lista.
const abre = computed(() => auth.user?.celulares === true)

const lista = ref<Celular[]>([])
const carregou = ref(false)
const carregando = ref(false)
const erroLista = ref('')
const aviso = ref<{ tipo: 'ok' | 'erro'; texto: string } | null>(null)
const agora = ref(Date.now())
const atualizadoEm = ref<string | null>(null)

const ativos = computed(() => lista.value.filter((c) => c.ativo))
const inativos = computed(() => lista.value.filter((c) => !c.ativo))

// Abrir: o segundo código (a senha extra de Empresas/Valuation), depois a tela.
const pedindo = ref<Celular | null>(null)
const codigo = ref('')
const erroAbrir = ref('')
const abrindo = ref(false)
const campoCodigo = ref<HTMLInputElement | null>(null)
const tela = ref<{ celular: Celular; abertura: Abertura } | null>(null)

// Cadastro / edição.
const editando = ref<Celular | 'novo' | null>(null)
const encerrandoId = ref<number | null>(null)

// Dados para o preparo (GET /servidor), só quando abre o quadro.
const servidor = ref<Servidor | null>(null)
const erroServidor = ref('')
const copiado = ref(false)

let poll: ReturnType<typeof setInterval> | undefined
let relogio: ReturnType<typeof setInterval> | undefined
let tempoAviso: ReturnType<typeof setTimeout> | undefined
let desmontado = false

function mostrar(a: { tipo: 'ok' | 'erro'; texto: string } | null) {
  aviso.value = a
  clearTimeout(tempoAviso)
  if (a?.tipo === 'ok') tempoAviso = setTimeout(() => { aviso.value = null }, 10000)
}

async function carregar(silencioso = false) {
  if (carregando.value || desmontado) return
  carregando.value = true
  try {
    const r = await api<Celular[]>('/api/celulares', { query: { sondar: true }, timeout: 20000, retry: 0 })
    if (desmontado) return
    lista.value = r
    erroLista.value = ''
    atualizadoEm.value = new Date().toISOString()
  } catch (e) {
    if (desmontado) return
    if (!silencioso || !carregou.value) erroLista.value = mensagemErro(e, 'Não deu para carregar a lista.')
  } finally {
    carregando.value = false
    carregou.value = true
  }
}

async function pedirAbrir(c: Celular) {
  if (!abre.value || !podeAbrir(c).pode) return
  pedindo.value = c
  codigo.value = ''
  erroAbrir.value = ''
  await nextTick()
  campoCodigo.value?.focus()
}

function fecharPedido() {
  if (abrindo.value) return
  pedindo.value = null
  codigo.value = ''
}

async function abrir() {
  const c = pedindo.value
  if (!c || !codigo.value || abrindo.value) return
  abrindo.value = true
  erroAbrir.value = ''
  try {
    // O "start" no celular pode levar até ~25 s.
    const ab = await api<Abertura>(`/api/celulares/${c.id}/abrir`, {
      method: 'POST',
      body: { password: codigo.value },
      timeout: 45000,
      retry: 0,
    })
    codigo.value = ''
    pedindo.value = null
    mostrar(null)
    tela.value = { celular: c, abertura: ab }
  } catch (e) {
    erroAbrir.value = mensagemErro(e, 'Não deu para abrir. Tente de novo.')
    codigo.value = ''
    await nextTick()
    campoCodigo.value?.focus()
  } finally {
    abrindo.value = false
  }
}

function telaFechou(a: { tipo: 'ok' | 'erro'; texto: string } | null) {
  tela.value = null
  if (a) mostrar(a)
  void carregar(true)
}

function reabrir() {
  const c = tela.value?.celular
  tela.value = null
  if (c) void pedirAbrir(c)
}

// Encerrar pelo cartão: fecha a sessão de qualquer pessoa (a sua em outra aba ou presa).
async function encerrarCartao(c: Celular) {
  const dono = c.sessao && !c.sessao.minha ? c.sessao.por : null
  if (dono && !window.confirm(`Fechar a sessão de ${dono}? A tela de ${c.nome} para na hora.`)) return
  encerrandoId.value = c.id
  try {
    const r = await api<Encerramento>(`/api/celulares/${c.id}/encerrar`, { method: 'POST', timeout: 25000, retry: 0 })
    mostrar(r.parou
      ? { tipo: 'ok', texto: `Encerrado. A tela de ${c.nome} parou.` }
      : { tipo: 'erro', texto: `${c.nome} não confirmou que parou. Ele para sozinho em até 30 min.` })
  } catch (e) {
    mostrar({ tipo: 'erro', texto: mensagemErro(e) })
  } finally {
    encerrandoId.value = null
    void carregar(true)
  }
}

function salvo(c: Celular, novo: boolean) {
  editando.value = null
  if (c.chaves_gravadas === false) {
    // O banco salvou, mas o authorized_keys do túnel não: a chave antiga pode continuar valendo.
    mostrar({
      tipo: 'erro',
      texto: `${c.nome} salvo, mas o servidor NÃO gravou o arquivo de chaves: a chave antiga pode continuar valendo e o Abrir fica bloqueado. Salve de novo em 1 min; se repetir, chame o suporte.`,
    })
  } else {
    mostrar({
      tipo: 'ok',
      texto: novo
        ? `Cadastrado: ${c.nome} é o nº ${c.id}. No preparo, use --id ${c.id}.`
        : `${c.nome} salvo.`,
    })
  }
  void carregar(true)
}

async function abriuPreparo(e: Event) {
  if (!(e.target as HTMLDetailsElement).open || servidor.value) return
  erroServidor.value = ''
  try {
    servidor.value = await api<Servidor>('/api/celulares/servidor', { retry: 0 })
  } catch (err) {
    erroServidor.value = mensagemErro(err, 'Não deu para ler os dados do servidor.')
  }
}

async function copiarKnownHosts() {
  if (!servidor.value?.known_hosts) return
  try {
    await navigator.clipboard.writeText(servidor.value.known_hosts)
    copiado.value = true
    setTimeout(() => { copiado.value = false }, 2000)
  } catch {
    copiado.value = false
  }
}

function corEstado(c: Celular): string {
  if (bolinhaVerde(c)) return 'text-emerald-700 dark:text-emerald-400'
  if (c.estado === 'sem_resposta' || c.estado === 'sem_chave') return 'text-amber-700 dark:text-amber-400'
  return 'text-muted-foreground'
}

onMounted(() => {
  void carregar()
  // A lista se atualiza sozinha (o servidor guarda o sinal por 10 s); para com a tela aberta.
  poll = setInterval(() => {
    if (!tela.value && !pedindo.value && document.visibilityState === 'visible') void carregar(true)
  }, 15000)
  relogio = setInterval(() => { agora.value = Date.now() }, 30000)
})

onBeforeUnmount(() => {
  desmontado = true
  clearInterval(poll)
  clearInterval(relogio)
  clearTimeout(tempoAviso)
  codigo.value = ''
})
</script>

<template>
  <div>
    <PageHeader title="Celulares" description="A tela dos celulares da facial. Verde = pronto para abrir.">
      <template #actions>
        <Button variant="outline" class="h-11" :disabled="carregando" @click="carregar()">
          <RefreshCw class="mr-2 size-4" :class="carregando ? 'animate-spin' : ''" /> Atualizar
        </Button>
        <Button v-if="abre" data-acao="cadastrar" class="h-11 text-base" @click="editando = 'novo'">
          <Plus class="mr-2 size-5" /> Cadastrar celular
        </Button>
      </template>
    </PageHeader>

    <div
      v-if="aviso"
      :data-aviso="aviso.tipo"
      :role="aviso.tipo === 'erro' ? 'alert' : 'status'"
      class="mb-4 flex items-start gap-2 rounded-lg border px-4 py-3 text-sm"
      :class="aviso.tipo === 'ok'
        ? 'border-emerald-200 bg-emerald-50 text-emerald-900 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-200'
        : 'border-amber-200 bg-amber-50 text-amber-900 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200'"
    >
      <span class="flex-1">{{ aviso.texto }}</span>
      <button type="button" class="rounded p-0.5 opacity-70 hover:opacity-100" aria-label="fechar aviso" @click="mostrar(null)">
        <X class="size-4" />
      </button>
    </div>

    <p v-if="!abre" data-so-ver class="mb-4 text-sm text-muted-foreground">
      Você vê a lista. Abrir e configurar os celulares é só do dono e do administrador de confiança.
    </p>

    <p
      v-if="erroLista"
      role="alert"
      class="mb-4 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300"
    >{{ erroLista }}</p>

    <div v-if="!carregou" class="flex items-center gap-2 py-10 text-muted-foreground">
      <Loader2 class="size-5 animate-spin" /> Carregando…
    </div>

    <div v-else-if="!ativos.length && !erroLista" class="rounded-xl border border-dashed px-6 py-12 text-center">
      <Smartphone class="mx-auto mb-3 size-10 text-muted-foreground" />
      <p class="text-base font-medium">Nenhum celular cadastrado.</p>
      <p v-if="abre" class="mt-1 text-sm text-muted-foreground">Cadastre aqui, depois rode o preparo no Mac com o nº dele.</p>
      <p v-else class="mt-1 text-sm text-muted-foreground" data-vazio-so-ver>Quando o dono cadastrar, os celulares aparecem aqui.</p>
    </div>

    <!-- Os celulares ativos: um cartão por celular, com botões grandes. -->
    <div v-else class="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
      <article
        v-for="c in ativos"
        :key="c.id"
        :data-celular="c.id"
        class="flex flex-col gap-3 rounded-xl border bg-card p-4 shadow-sm"
        :aria-label="`${c.nome}, ${textoEstado(c)}`"
      >
        <div class="flex items-start gap-3">
          <span
            class="mt-1.5 size-4 shrink-0 rounded-full"
            :data-bolinha="bolinhaVerde(c) ? 'verde' : 'cinza'"
            :class="bolinhaVerde(c) ? 'bg-emerald-500 ring-4 ring-emerald-500/20' : 'bg-zinc-300 dark:bg-zinc-600'"
            :title="bolinhaVerde(c) ? 'Verde: o celular respondeu' : 'Cinza: o celular não respondeu'"
            aria-hidden="true"
          />
          <div class="min-w-0 flex-1">
            <div class="flex items-baseline gap-2">
              <h2 class="truncate text-lg font-semibold leading-tight">{{ c.nome }}</h2>
              <span class="shrink-0 text-xs text-muted-foreground">nº {{ c.id }}</span>
            </div>
            <p class="truncate text-sm">{{ c.titular }}</p>
            <p v-if="c.lojas" class="truncate text-xs text-muted-foreground" :title="c.lojas">{{ c.lojas }}</p>
          </div>
        </div>

        <div class="space-y-0.5 text-sm">
          <p>
            <span data-estado class="font-semibold" :class="corEstado(c)">{{ textoEstado(c) }}</span>
            <span class="text-muted-foreground"> · último sinal {{ haQuanto(c.ultimo_sinal_em, agora) }}</span>
          </p>
          <p v-if="dicaEstado(c) && (abre || c.estado !== 'sem_chave')" class="text-xs text-muted-foreground">{{ dicaEstado(c) }}</p>
          <p v-if="c.tem_chave && !c.tem_senha_vnc" class="text-xs text-amber-700 dark:text-amber-400">Falta a senha da tela (Editar).</p>
          <p v-if="c.alerta" data-alerta class="flex items-start gap-1.5 rounded-md bg-red-50 px-2 py-1.5 text-xs font-medium text-red-800 dark:bg-red-950/40 dark:text-red-200">
            <TriangleAlert class="mt-px size-3.5 shrink-0" />
            <span>Chave usada em dois lugares às {{ hora(c.alerta.quando) }}. Abrir bloqueado: prepare de novo ou libere em Editar.</span>
          </p>
          <!-- 10/12/2026: o túnel chegou pela VPN depois do último sinal (só aviso, não bloqueia). -->
          <p v-if="c.vpn_suspeita" data-vpn class="flex items-start gap-1.5 rounded-md bg-amber-50 px-2 py-1.5 text-xs font-medium text-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
            <TriangleAlert class="mt-px size-3.5 shrink-0" />
            <span>{{ avisoVpn(c.vpn_suspeita) }}</span>
          </p>
          <p v-if="c.observacao" class="line-clamp-2 text-xs text-muted-foreground" :title="c.observacao">{{ c.observacao }}</p>
        </div>

        <div v-if="abre" class="mt-auto flex flex-wrap gap-2 pt-1">
          <!-- Em uso por outra pessoa: só o Encerrar (abrir daria "em uso"). -->
          <Button
            v-if="!(c.estado === 'em_uso' && c.sessao && !c.sessao.minha)"
            data-acao="abrir"
            class="h-12 min-w-32 flex-1 text-base"
            :disabled="!podeAbrir(c).pode"
            :title="podeAbrir(c).motivo ?? ''"
            @click="pedirAbrir(c)"
          >
            <MonitorSmartphone class="mr-2 size-5" /> {{ c.sessao?.minha ? 'Abrir de novo' : 'Abrir' }}
          </Button>
          <Button
            v-if="c.estado === 'em_uso'"
            data-acao="encerrar"
            variant="outline"
            class="h-12 border-red-300 text-red-700 hover:bg-red-50 hover:text-red-800 dark:border-red-900 dark:text-red-400"
            :disabled="encerrandoId === c.id"
            @click="encerrarCartao(c)"
          >
            <Loader2 v-if="encerrandoId === c.id" class="mr-2 size-4 animate-spin" /><Power v-else class="mr-2 size-4" /> Encerrar
          </Button>
          <Button data-acao="editar" variant="outline" class="h-12" @click="editando = c">
            <Pencil class="mr-2 size-4" /> Editar
          </Button>
        </div>
      </article>
    </div>

    <p v-if="atualizadoEm" class="mt-3 text-xs text-muted-foreground">Atualizado às {{ hora(atualizadoEm) }}. A lista se atualiza sozinha.</p>

    <!-- Desativados: fora do servidor; Editar › Reativar devolve. -->
    <details v-if="inativos.length" class="group mt-6 rounded-xl border">
      <summary class="flex cursor-pointer list-none items-center gap-2 px-4 py-3 text-sm font-medium">
        <ChevronDown class="size-4 transition-transform group-open:rotate-180" /> Desativados ({{ inativos.length }})
      </summary>
      <ul class="divide-y border-t">
        <li v-for="c in inativos" :key="c.id" :data-inativo="c.id" class="flex items-center gap-3 px-4 py-2 text-sm">
          <span class="size-3 shrink-0 rounded-full bg-zinc-300 dark:bg-zinc-600" aria-hidden="true" />
          <span class="min-w-0 flex-1 truncate"><b>{{ c.nome }}</b> · {{ c.titular }} <span class="text-muted-foreground">· nº {{ c.id }}</span></span>
          <Button v-if="abre" data-acao="editar" variant="outline" size="sm" @click="editando = c">Editar</Button>
        </li>
      </ul>
    </details>

    <!-- O que o preparo no Mac pede (infra/celulares-prontidao/celular/LEIA-ME.md). -->
    <details v-if="abre" class="group mt-6 rounded-xl border" @toggle="abriuPreparo">
      <summary class="flex cursor-pointer list-none items-center gap-2 px-4 py-3 text-sm font-medium">
        <ChevronDown class="size-4 transition-transform group-open:rotate-180" /> Para preparar um celular
      </summary>
      <div class="space-y-3 border-t px-4 py-3 text-sm">
        <ol class="list-decimal space-y-1 pl-5">
          <li>Cadastre aqui (nome e titular) e anote o nº.</li>
          <li>No Mac, com o celular no cabo: <code class="rounded bg-muted px-1">preparar_celular.sh --id N</code></li>
          <li>Em Editar, cole a chave e a senha da tela que o preparo mostrou e digite o segundo código.</li>
          <li>Em até 2 min a bolinha fica verde. Responda "s" no Mac: ele apaga de lá a chave privada e a senha.</li>
        </ol>
        <p v-if="erroServidor" role="alert" class="text-red-700 dark:text-red-400">{{ erroServidor }}</p>
        <div v-else-if="servidor" class="space-y-2 rounded-lg bg-muted/40 p-3">
          <p>Túnel: <span class="font-mono">{{ servidor.usuario }}@{{ servidor.host }}</span>, porta <b>{{ servidor.porta }}</b></p>
          <div v-if="servidor.known_hosts" class="space-y-1">
            <p>Chave do servidor (o preparo pede):</p>
            <div class="flex items-start gap-2">
              <code class="min-w-0 flex-1 break-all rounded bg-background px-2 py-1 text-xs">{{ servidor.known_hosts }}</code>
              <Button variant="outline" size="sm" @click="copiarKnownHosts">
                <Check v-if="copiado" class="mr-1 size-4" /><Copy v-else class="mr-1 size-4" /> {{ copiado ? 'Copiado' : 'Copiar' }}
              </Button>
            </div>
          </div>
          <p v-else class="text-amber-700 dark:text-amber-400">O túnel ainda não está no ar (sem chave do servidor).</p>
          <p class="text-xs text-muted-foreground">Arquivo de chaves no servidor: {{ textoArquivoChaves(servidor.arquivo_chaves) }}.</p>
        </div>
        <p v-else class="text-muted-foreground">Carregando…</p>
      </div>
    </details>

    <!-- Abrir: pede o segundo código. -->
    <Teleport to="body">
      <div
        v-if="pedindo"
        class="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
        @click.self="fecharPedido"
      >
        <form
          data-janela="codigo"
          role="dialog"
          aria-modal="true"
          :aria-label="`Abrir a tela de ${pedindo.nome}`"
          class="w-full max-w-sm space-y-4 rounded-xl border bg-background p-5 shadow-xl"
          @submit.prevent="abrir"
          @keydown.escape="fecharPedido"
        >
          <div class="flex items-start">
            <div class="min-w-0 flex-1">
              <h2 class="text-lg font-semibold leading-tight">Abrir {{ pedindo.nome }}</h2>
              <p class="text-sm text-muted-foreground">{{ pedindo.titular }}</p>
            </div>
            <button type="button" class="rounded-md p-1 text-muted-foreground hover:bg-accent" aria-label="fechar" :disabled="abrindo" @click="fecharPedido">
              <X class="size-5" />
            </button>
          </div>
          <label class="block space-y-1">
            <span class="text-sm font-medium">Segundo código</span>
            <input
              ref="campoCodigo"
              v-model="codigo"
              data-campo="codigo"
              type="password"
              autocomplete="off"
              maxlength="200"
              :disabled="abrindo"
              class="flex h-12 w-full rounded-md border border-input bg-background px-3 text-base focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
            <span class="block text-xs text-muted-foreground">A mesma senha extra de Empresas e Valuation.</span>
          </label>
          <p v-if="erroAbrir" data-erro="abrir" role="alert" class="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
            {{ erroAbrir }}
          </p>
          <p v-if="abrindo" class="flex items-center gap-2 text-sm text-muted-foreground">
            <Loader2 class="size-4 animate-spin" /> Ligando a tela do celular (até 30 s)…
          </p>
          <Button type="submit" class="h-12 w-full text-base" :disabled="!codigo || abrindo">
            {{ abrindo ? 'Abrindo…' : 'Abrir a tela' }}
          </Button>
        </form>
      </div>
    </Teleport>

    <CelularForm
      v-if="abre && editando"
      :celular="editando === 'novo' ? null : editando"
      @fechar="editando = null"
      @salvo="salvo"
    />

    <CelularTela
      v-if="tela"
      :key="tela.abertura.sessao_id"
      :celular="tela.celular"
      :abertura="tela.abertura"
      @fechar="telaFechou"
      @reabrir="reabrir"
    />
  </div>
</template>
