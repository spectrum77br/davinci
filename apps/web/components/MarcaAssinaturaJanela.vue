<script setup lang="ts">
// M-857 (Prévia 152, 13/12/2026): a janela lateral do e-mail da Cadastros › Marketing › Marcas x sites.
// Abre no clique de um e-mail da coluna E-mail (só quem edita marca) e não abre o Editar marca.
// Molde: o painel da Pedidos (erp_local/static/pedidos2-paineis.js, .pv-painel em bling-layout.css):
// 480px à direita, de cima a baixo, sem fundo escuro (a lista continua à esquerda); título = o e-mail;
// embaixo, cinza 12px, "<marca> · caixa SAC" (ou Admin; outro e-mail: só a marca); "× Fechar" no alto à
// direita (Esc também fecha).
// Dentro: "De: <e-mail>" e a assinatura do servidor (GET /api/marca-emails/{marca_id}/assinatura?email=X:
// a MESMA que a resposta do Atendimento põe no fim do e-mail; M-855 acrescenta "E-mail: X" e o WhatsApp).
// Se faltar logotipo ou fone (`falta`), aparece "Sem assinatura: falta … no cadastro." no lugar dela.
// Botões: Copiar assinatura | Copiar HTML | Editar.
// Editar = o que a subaba E-mails (que saiu) fazia, para esta marca: Empresa e Site e "+ Incluir caixa"
// (outro e-mail na lista E-mail, a lista inteira) num PATCH /api/marcas/{id} só com o que mudou
// (marcas:edit), e depois as caixas SAC e Admin (PUT /api/marca-emails/{marca_id}, email_padroes:edit).
// Salvar | Cancelar; salvou, relê a assinatura e avisa a tela (`salvou`), que relê a coluna. Nada é apagado.
// M-874: a lista E-mail agora apaga caixa (o e-mail que sai leva a caixa SAC/Admin junto). Por isso o
// "+ Incluir caixa" relê a marca no servidor e põe o novo na lista DE AGORA: um e-mail ou uma caixa que
// outra pessoa pôs enquanto a janela estava aberta não sai sem ninguém ter visto.
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { AlertCircle, ClipboardCopy, Code, Loader2, Pencil, Plus } from 'lucide-vue-next'
import { apiErrMsg, MARCAS_ERROS } from '~/lib/apiError'

type Caixa = 'sac' | 'admin' | null
type MarcaDaJanela = {
  id: string
  nome: string
  site: string | null
  company_id: string | null
  empresa_razao_social: string | null
  // O Login (campo email): nunca entra na lista E-mail (o "+ Incluir caixa" recusa, como o Editar marca).
  email?: string | null
  // A lista E-mail com a caixa de cada um (M-855): SAC e Admin para quem não lê a grade das caixas.
  emails_caixa?: { email: string; caixa: Caixa }[]
}
type Assinatura = { html: string; texto: string; caixa?: Caixa; marca?: string; falta?: string[] }
type EmpresaRef = { id: string; apelido: string; razao_social: string; cnpj: string | null }
type LinhaCaixas = { marca: { id: string }; emails: { sac?: string | null; admin?: string | null } }

const props = defineProps<{
  marca: MarcaDaJanela
  email: string
  caixa?: Caixa
  // A lista E-mail inteira da marca (M-855). Sem ela (servidor de antes), sem "+ Incluir caixa".
  emails?: string[]
}>()
const emit = defineEmits<{ fechar: []; salvou: [] }>()

const { api } = useApi()
const podeMarca = useCan('marcas', 'edit')
const podeCaixas = useCan('email_padroes', 'edit')
const podeVerCaixas = useCan('email_padroes', 'view')

// O erro do servidor: detail.mensagem (M-855) ou o código traduzido.
function msgErro(e: any): string {
  const d = e?.data?.detail
  if (d && typeof d === 'object' && !Array.isArray(d) && d.mensagem) return String(d.mensagem)
  return apiErrMsg(e, MARCAS_ERROS)
}

// ---------------------------------------------------------------- a assinatura
const assinatura = ref<Assinatura | null>(null)
const carregando = ref(false)
const erro = ref('')
let pedido = 0
async function carregar() {
  const n = ++pedido
  carregando.value = true
  erro.value = ''
  try {
    const q = new URLSearchParams({ email: props.email })
    const r = await api<Assinatura>(`/api/marca-emails/${props.marca.id}/assinatura?${q}`)
    if (n !== pedido) return
    assinatura.value = r
  } catch (e: any) {
    if (n !== pedido) return
    assinatura.value = null
    erro.value = `Não foi possível montar a assinatura: ${msgErro(e)}`
  } finally {
    if (n === pedido) carregando.value = false
  }
}
// Outra marca ou outro e-mail (não a mesma marca relida depois do Salvar): relê e fecha o Editar.
watch(() => `${props.marca.id}|${props.email}`, () => { editando.value = false; void carregar() })
onMounted(carregar)

const caixa = computed<Caixa>(() => (assinatura.value?.caixa !== undefined ? assinatura.value.caixa : (props.caixa ?? null)) ?? null)
const subtitulo = computed(() => (caixa.value ? `${props.marca.nome} · caixa ${caixa.value === 'sac' ? 'SAC' : 'Admin'}` : props.marca.nome))
const NOMES_FALTA: Record<string, string> = { logotipo: 'o logotipo', fone: 'o fone' }
const falta = computed(() => (assinatura.value?.falta ?? []).map((f) => NOMES_FALTA[f] || f))
const fraseFalta = computed(() => {
  const l = falta.value
  if (!l.length) return ''
  const juntos = l.length === 1 ? l[0] : `${l.slice(0, -1).join(', ')} e ${l[l.length - 1]}`
  return `Sem assinatura: falta ${juntos} no cadastro.`
})
const temAssinatura = computed(() => !!assinatura.value?.html && !falta.value.length)

// ---------------------------------------------------------------- copiar
const sigEl = ref<HTMLElement | null>(null)
const aviso = ref('')
function avisar(msg: string) {
  aviso.value = msg
  setTimeout(() => { if (aviso.value === msg) aviso.value = '' }, 3500)
}
// Como HTML (o Tuta cola com logo, tabela e links) + texto puro de reserva (a cópia da E-mails de antes).
async function copiarAssinatura() {
  const a = assinatura.value
  if (!a?.html || carregando.value || !temAssinatura.value) return
  await nextTick()
  const texto = a.texto || sigEl.value?.innerText || ''
  try {
    await navigator.clipboard.write([new ClipboardItem({
      'text/html': new Blob([a.html], { type: 'text/html' }),
      'text/plain': new Blob([texto], { type: 'text/plain' }),
    })])
    avisar('Assinatura copiada. Cole no Tuta com Cmd+V.')
  } catch {
    let ok = false
    if (sigEl.value) {
      const r = document.createRange()
      r.selectNodeContents(sigEl.value)
      const sel = getSelection()
      sel?.removeAllRanges(); sel?.addRange(r)
      try { ok = document.execCommand('copy') } catch { /* sem cópia */ }
    }
    avisar(ok ? 'Assinatura copiada. Cole no Tuta com Cmd+V.' : 'Não deu para copiar direto. A assinatura ficou selecionada: use Cmd+C.')
  }
}
async function copiarHtml() {
  const a = assinatura.value
  if (!a?.html || carregando.value || !temAssinatura.value) return
  try { await navigator.clipboard.writeText(a.html); avisar('HTML copiado.') }
  catch { avisar('Não foi possível copiar o HTML.') }
}

// ---------------------------------------------------------------- Editar
const editando = ref(false)
const salvando = ref(false)
const erroEditar = ref('')
const linhaCaixas = ref<LinhaCaixas | null>(null)
const semCaixas = ref('')
const empresas = ref<EmpresaRef[]>([])
const f = ref({ company_id: '' as string, site: '', sac: '', admin: '', nova: '' })
const novaAberta = ref(false)
const empresaLabel = (c: EmpresaRef) => `${c.apelido} — ${c.razao_social}`
const podeEditar = computed(() => podeMarca.value || podeCaixas.value)

async function abrirEditar() {
  if (!podeEditar.value) return
  editando.value = true
  erroEditar.value = ''
  semCaixas.value = ''
  novaAberta.value = false
  f.value = { company_id: props.marca.company_id ?? '', site: props.marca.site ?? '', sac: '', admin: '', nova: '' }
  linhaCaixas.value = null
  // As caixas SAC e Admin de hoje (a grade de /api/marca-emails: só marcas com conta nas redes). A grade pede
  // email_padroes:view; sem ela (só marcas), SAC e Admin vêm da lista da própria marca, só para ver.
  if (!podeCaixas.value && !podeVerCaixas.value) {
    const lista = props.marca.emails_caixa || []
    const sac = lista.find((x) => x.caixa === 'sac')?.email ?? null
    const admin = lista.find((x) => x.caixa === 'admin')?.email ?? null
    // Só para mostrar (desligados): o PUT das caixas pede email_padroes:edit, que esta pessoa não tem.
    if (sac || admin) linhaCaixas.value = { marca: { id: props.marca.id }, emails: { sac, admin } }
    f.value.sac = sac ?? ''
    f.value.admin = admin ?? ''
  } else try {
    const g = await api<{ rows: LinhaCaixas[] }>('/api/marca-emails')
    const linha = g.rows.find((r) => r.marca.id === props.marca.id) ?? null
    linhaCaixas.value = linha
    if (linha) {
      f.value.sac = linha.emails.sac ?? ''
      f.value.admin = linha.emails.admin ?? ''
    } else {
      semCaixas.value = 'As caixas SAC e Admin só existem para marca com conta em Cadastros › Marketing › Marcas x redes sociais.'
    }
  } catch (e: any) {
    semCaixas.value = `Não foi possível ler as caixas SAC e Admin: ${msgErro(e)}`
  }
  if (podeMarca.value && !empresas.value.length) {
    try {
      empresas.value = [...await api<EmpresaRef[]>('/api/marcas/empresas')].sort((a, b) => empresaLabel(a).localeCompare(empresaLabel(b), 'pt-BR'))
    } catch (e: any) {
      erroEditar.value = msgErro(e)
    }
  }
}
function cancelar() {
  if (salvando.value) return
  editando.value = false
  erroEditar.value = ''
}
const normal = (v: string | null | undefined) => (v ?? '').trim().toLowerCase()
const siteValido = (v: string) => /^https?:\/\/\S+$/i.test(v)
const emailValido = (v: string) => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v)

async function salvar() {
  if (salvando.value) return
  erroEditar.value = ''
  const site = f.value.site.trim()
  const nova = normal(f.value.nova)
  if (podeMarca.value && site && !siteValido(site)) { erroEditar.value = MARCAS_ERROS.site_invalido || 'O site começa com http:// ou https://.'; return }
  if (nova && !emailValido(nova)) { erroEditar.value = 'O e-mail da caixa nova não é válido.'; return }
  if (nova && nova === normal(props.marca.email)) { erroEditar.value = 'Esse é o Login: ele não entra na lista E-mail.'; return }
  // A marca e as caixas DESTA gravação: clicar noutro e-mail durante o Salvar troca as props, nunca o destino.
  const marcaId = props.marca.id
  const linha = linhaCaixas.value
  const emailsAgora = props.emails
  salvando.value = true
  let mudou = false
  let gravouMarca = false
  try {
    // 1) Empresa, Site e "+ Incluir caixa": a gravação de Marcas, um PATCH só com o que mudou. Vai ANTES
    //    das caixas: a lista E-mail que a janela tem é a de agora (o PUT das caixas muda a lista no servidor).
    if (podeMarca.value) {
      const corpo: Record<string, unknown> = {}
      if ((f.value.company_id || null) !== (props.marca.company_id || null)) corpo.company_id = f.value.company_id || null
      if (site !== (props.marca.site ?? '')) corpo.site = site || null
      if (nova && emailsAgora !== undefined && !emailsAgora.some((e) => normal(e) === nova)) {
        const agora = await api<{ emails?: string[] }>(`/api/marcas/${marcaId}`)
        const lista = agora.emails ?? emailsAgora
        if (!lista.some((e) => normal(e) === nova)) corpo.emails = [...lista, nova]
      }
      if (Object.keys(corpo).length) {
        await api(`/api/marcas/${marcaId}`, { method: 'PATCH', body: corpo })
        mudou = true
        gravouMarca = true
      }
    }
    // 2) As caixas SAC e Admin (a gravação da E-mails de antes): só se mudaram.
    if (podeCaixas.value && linha && linha.marca.id === marcaId && (normal(f.value.sac) !== normal(linha.emails.sac) || normal(f.value.admin) !== normal(linha.emails.admin))) {
      await api(`/api/marca-emails/${marcaId}`, { method: 'PUT', body: { sac: normal(f.value.sac) || null, admin: normal(f.value.admin) || null } })
      mudou = true
    }
    editando.value = false
  } catch (e: any) {
    // A Empresa/Site/caixa nova já gravaram e só as caixas falharam: dizer o que ficou e o que não.
    erroEditar.value = gravouMarca ? `A marca foi salva, mas as caixas SAC e Admin não: ${msgErro(e)}` : msgErro(e)
  } finally {
    salvando.value = false
    if (mudou) {
      void carregar()
      emit('salvou')
    }
  }
}

// ---------------------------------------------------------------- fechar (botão e Esc)
function fechar() {
  if (salvando.value) return
  emit('fechar')
}
function aoTeclar(ev: KeyboardEvent) {
  if (ev.key === 'Escape') fechar()
}
onMounted(() => window.addEventListener('keydown', aoTeclar))
onBeforeUnmount(() => window.removeEventListener('keydown', aoTeclar))
</script>

<template>
  <aside
    class="fixed inset-y-0 right-0 z-[60] flex w-[480px] max-w-[100vw] flex-col border-l-[0.75px] border-border bg-background text-xs text-foreground shadow-xl"
    role="dialog"
    aria-labelledby="marca-janela-titulo"
    data-janela="assinatura"
  >
    <div class="flex items-start justify-between gap-3 px-4 pb-3 pt-4">
      <div class="min-w-0">
        <h2 id="marca-janela-titulo" class="break-all text-base font-semibold leading-6" data-janela-titulo>{{ email }}</h2>
        <p class="mt-0.5 text-xs text-muted-foreground" data-janela-sub>{{ subtitulo }}</p>
      </div>
      <button type="button" class="btn btn-sm h-7 shrink-0 py-0" data-acao="fechar" @click="fechar">× Fechar</button>
    </div>

    <div class="min-h-0 flex-1 space-y-3 overflow-y-auto px-4 pb-4">
      <!-- A assinatura: "De:" e o HTML do servidor (o mesmo do Atendimento). -->
      <div class="overflow-hidden rounded-lg border">
        <div class="border-b px-4 py-2 text-xs text-muted-foreground">De: <span class="font-mono" data-de>{{ email }}</span></div>
        <div class="overflow-x-auto bg-white px-5 py-5 text-[#222]">
          <p v-if="carregando && !assinatura" class="text-sm text-[#777]"><Loader2 class="mr-1 inline size-4 animate-spin" />Montando a assinatura…</p>
          <p v-else-if="fraseFalta" class="text-sm text-[#777]" data-aviso="sem-assinatura">{{ fraseFalta }}</p>
          <div v-else-if="assinatura?.html" ref="sigEl" data-assinatura v-html="assinatura.html" />
          <p v-else-if="!erro" class="text-sm text-[#777]">Sem assinatura.</p>
        </div>
      </div>
      <p v-if="erro" role="alert" class="flex items-center gap-2 text-xs text-destructive"><AlertCircle class="size-4 shrink-0" /> {{ erro }}</p>

      <div class="flex flex-wrap items-center gap-2">
        <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="!temAssinatura || carregando" data-acao="copiar-assinatura" @click="copiarAssinatura">
          <ClipboardCopy class="mr-1 size-4" /> Copiar assinatura
        </button>
        <button type="button" class="btn btn-sm h-7 py-0" :disabled="!temAssinatura || carregando" data-acao="copiar-html" @click="copiarHtml">
          <Code class="mr-1 size-4" /> Copiar HTML
        </button>
        <button v-if="podeEditar && !editando" type="button" class="btn btn-sm h-7 py-0" data-acao="editar" @click="abrirEditar">
          <Pencil class="mr-1 size-4" /> Editar
        </button>
        <span role="status" class="text-xs font-semibold text-emerald-600">{{ aviso }}</span>
      </div>

      <!-- Editar: os campos da E-mails de antes (Empresa, Site, SAC, Admin) e "+ Incluir caixa". -->
      <div v-if="editando" class="space-y-2 rounded-lg border p-3" data-editar>
        <label v-if="podeMarca" class="block text-xs text-muted-foreground">
          Empresa
          <select v-model="f.company_id" class="mt-1 h-8 w-full rounded border border-input bg-background px-2 text-xs text-foreground" data-campo="empresa">
            <option value="">—</option>
            <option v-for="c in empresas" :key="c.id" :value="c.id">{{ empresaLabel(c) }}</option>
          </select>
        </label>
        <label v-if="podeMarca" class="block text-xs text-muted-foreground">
          Site
          <input v-model="f.site" type="text" autocomplete="off" spellcheck="false" placeholder="https://…" class="mt-1 h-8 w-full rounded border border-input bg-background px-2 text-xs text-foreground" data-campo="site" />
        </label>
        <template v-if="linhaCaixas">
          <label class="block text-xs text-muted-foreground">
            SAC
            <input v-model="f.sac" type="email" autocomplete="off" spellcheck="false" :disabled="!podeCaixas" class="mt-1 h-8 w-full rounded border border-input bg-background px-2 text-xs text-foreground disabled:opacity-60" data-campo="sac" />
          </label>
          <label class="block text-xs text-muted-foreground">
            Admin
            <input v-model="f.admin" type="email" autocomplete="off" spellcheck="false" :disabled="!podeCaixas" class="mt-1 h-8 w-full rounded border border-input bg-background px-2 text-xs text-foreground disabled:opacity-60" data-campo="admin" />
          </label>
        </template>
        <p v-if="semCaixas" class="text-xs text-muted-foreground" data-aviso="sem-caixas">{{ semCaixas }}</p>
        <template v-if="podeMarca && emails !== undefined">
          <button v-if="!novaAberta" type="button" class="text-xs text-primary hover:underline" data-acao="incluir-caixa" @click="novaAberta = true">
            <Plus class="inline size-3.5" /> Incluir caixa
          </button>
          <label v-else class="block text-xs text-muted-foreground">
            Caixa nova (entra na lista E-mail)
            <input v-model="f.nova" type="email" autocomplete="off" spellcheck="false" placeholder="outro@marca.com.br" class="mt-1 h-8 w-full rounded border border-input bg-background px-2 text-xs text-foreground" data-campo="caixa-nova" />
          </label>
        </template>
        <p v-if="erroEditar" role="alert" class="text-xs text-destructive" data-aviso="erro-editar">{{ erroEditar }}</p>
        <div class="flex justify-end gap-2 pt-1">
          <button type="button" class="btn btn-sm h-7 py-0" :disabled="salvando" data-acao="cancelar" @click="cancelar">Cancelar</button>
          <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="salvando" data-acao="salvar" @click="salvar">
            <Loader2 v-if="salvando" class="mr-1 size-4 animate-spin" /> Salvar
          </button>
        </div>
      </div>
    </div>
  </aside>
</template>
