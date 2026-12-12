<script setup lang="ts">
// Cadastros › E-mails (Eduardo, 05/10/2026): os endereços do Tuta de cada
// marca só das marcas com conta em Redes Sociais. Desde 28/10/2026 são só
// dois — sac@ e admin@ ("oq n for do sac cai em admin"). Os endereços são
// aliases da conta principal do Tuta. Só cadastro: nada aqui cria endereço
// nem envia e-mail.
// Assinatura (Eduardo, 07/10/2026): prévia por marca e caixa, com "Copiar
// assinatura" (HTML com logo) pra colar em Configurações → E-mail do Tuta.
// Desde 28/10/2026 a assinatura vem da API (GET /api/marca-emails/{id}/
// assinatura): é a MESMA que a resposta do /atendimento põe no fim do e-mail.
// M-150 (Harry 28/11/2026): Empresa e Site saíram da tela Marcas e passam a ser
// editados aqui, em duas colunas depois de Marca (Marca | Empresa | Site | SAC |
// Admin | botões). Gravam em marcas.company_id e marcas.site pela gravação de
// Marcas (PATCH /api/marcas/{id}: a mesma conferência e a permissão `marcas`),
// mandando só o campo mexido. Empresa: o nome na célula ("—" sem empresa); o
// clique abre logo abaixo um menu de caixinhas de escolha única com as empresas
// que Marcas oferecia (GET /api/marcas/empresas), em A–Z: marcar grava e fecha,
// desmarcar grava vazio, clique fora / Esc fecha sem gravar. Site: campo na
// célula, grava ao sair dele. Quem não pode editar Marcas vê só o texto. O
// "Salvar" da linha segue só para SAC e Admin; a Assinatura é refeita depois de
// gravar (usa o valor novo). Letras do padrão (cabeçalho 11px/600, células 12px,
// linhas de 34px, campos e botões de 24px).
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { apiErrMsg, MARCAS_ERROS } from '~/lib/apiError'
import { MARCA_EMAIL_TIPO_LABELS, type MarcaEmailTipo } from '~/lib/redesSociais'
import { AlertCircle, Check, ClipboardCopy, Code, Copy, Loader2, RefreshCw, Wand2 } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'

definePageMeta({
  middleware: ['permission'],
  permission: { resource: 'email_padroes', action: 'view' },
})

type Marca = {
  id: string; nome: string; slug: string; ativo: boolean; site: string | null; sac_fone?: string | null; has_logo: boolean; updated_at: string
  // M-150: a Empresa da assinatura (id e razão social; sem empresa = null).
  company_id?: string | null; empresa_razao_social?: string | null
  // Da assinatura (app/services/assinatura_email.py).
  nome_exibicao: string; cor: string; logo_publico: boolean; fone_formatado: string
}
type Emails = Record<MarcaEmailTipo, string | null>
type Row = { marca: Marca; emails: Emails }
type Grid = { tipos: MarcaEmailTipo[]; rows: Row[] }

function tipoLabel(t: string) { return MARCA_EMAIL_TIPO_LABELS[t as MarcaEmailTipo] || t }
function logoSrc(m: Marca) { return `/api/marcas/${m.id}/logo?v=${encodeURIComponent(m.updated_at)}` }
// Domínio do site da marca (https://www.uranyx.com.br → uranyx.com.br) pra sugerir sac@dominio.
function dominio(site: string | null): string | null {
  if (!site) return null
  try { return new URL(site).hostname.replace(/^www\./, '') || null } catch { return null }
}
function sugestao(m: Marca, tipo: string): string {
  const d = dominio(m.site)
  return d ? `${tipo}@${d}` : `${tipo}@marca.com.br`
}
function rascunhoDe(row: Row): Record<string, string> {
  return Object.fromEntries(Object.entries(row.emails).map(([t, e]) => [t, e ?? '']))
}

const { api } = useApi()
const canEdit = useCan('email_padroes', 'edit')
// M-150: Empresa e Site gravam pela rota de Marcas — quem não pode editar Marcas vê só o texto.
const canEditMarcas = useCan('marcas', 'edit')
const grid = ref<Grid>({ tipos: [], rows: [] })
const rascunhos = ref<Record<string, Record<string, string>>>({})
const loading = ref(false)
// SSR/primeira pintura: sem `loaded` a tela dizia "Nenhuma marca" antes do fetch.
const loaded = ref(false)
const error = ref('')
const success = ref('')
const salvando = ref<string | null>(null)
const copiado = ref('')

function normal(v: string | undefined) { return (v ?? '').trim().toLowerCase() }
function sujo(row: Row) {
  const r = rascunhos.value[row.marca.id]
  return !!r && grid.value.tipos.some(t => normal(r[t]) !== normal(row.emails[t] ?? ''))
}
function podePreencher(row: Row) {
  const r = rascunhos.value[row.marca.id]
  return !!r && !!dominio(row.marca.site) && grid.value.tipos.some(t => !normal(r[t]))
}
const algumSujo = computed(() => grid.value.rows.some(sujo))

async function load() {
  if (algumSujo.value && !confirm('Há e-mails não salvos. Recarregar e perder as alterações?')) return
  loading.value = true
  error.value = ''
  try {
    grid.value = await api<Grid>('/api/marca-emails')
    rascunhos.value = Object.fromEntries(grid.value.rows.map(r => [r.marca.id, rascunhoDe(r)]))
    sites.value = Object.fromEntries(grid.value.rows.map(r => [r.marca.id, r.marca.site ?? '']))
    loaded.value = true
    // "Atualizar" também refaz a prévia (o cadastro da marca pode ter mudado;
    // a prévia que falhou tenta de novo).
    agendarAssinatura()
  } catch (e) { error.value = apiErrMsg(e, MARCAS_ERROS) }
  finally { loading.value = false }
}
onMounted(load)

function preencher(row: Row) {
  const r = rascunhos.value[row.marca.id]
  for (const t of grid.value.tipos) if (!normal(r[t])) r[t] = sugestao(row.marca, t)
}
async function salvar(row: Row) {
  if (!canEdit.value || salvando.value || !sujo(row)) return
  const r = rascunhos.value[row.marca.id]
  salvando.value = row.marca.id
  error.value = ''
  success.value = ''
  try {
    const body = Object.fromEntries(grid.value.tipos.map(t => [t, normal(r[t]) || null]))
    const out = await api<Row>(`/api/marca-emails/${row.marca.id}`, { method: 'PUT', body })
    row.emails = out.emails
    rascunhos.value[row.marca.id] = rascunhoDe(out)
    success.value = `E-mails de ${row.marca.nome} salvos.`
  } catch (e) { error.value = `${row.marca.nome}: ${apiErrMsg(e, MARCAS_ERROS)}` }
  finally { salvando.value = null }
}
// ---- M-150: Empresa e Site da marca (gravação de Marcas, só o campo mexido)
type EmpresaRef = { id: string; apelido: string; razao_social: string; cnpj: string | null }
const empresas = ref<EmpresaRef[]>([])
let empresasPedido: Promise<void> | null = null
// O texto da opção, como era no select de Marcas.
function empresaLabel(c: EmpresaRef) { return `${c.apelido} — ${c.razao_social}` }
// As empresas que Marcas oferece (GET /api/marcas/empresas), em A–Z; buscadas uma vez, no
// primeiro menu aberto.
function carregarEmpresas() {
  if (!empresasPedido) {
    empresasPedido = api<EmpresaRef[]>('/api/marcas/empresas')
      .then((l) => { empresas.value = [...l].sort((a, b) => empresaLabel(a).localeCompare(empresaLabel(b), 'pt-BR')) })
      .catch((e) => { empresasPedido = null; error.value = apiErrMsg(e, MARCAS_ERROS) })
  }
  return empresasPedido
}
// A marca com o menu de Empresa aberto (um por vez).
const empresaAberta = ref<string | null>(null)
function abrirEmpresa(row: Row, aberto: boolean) {
  empresaAberta.value = aberto && canEditMarcas.value ? row.marca.id : null
  if (empresaAberta.value) void carregarEmpresas()
}
const gravandoMarca = ref<string | null>(null)
// PATCH de Marcas com SÓ o campo mexido; a linha e a Assinatura pegam o valor novo.
async function gravarMarca(row: Row, body: { company_id?: string | null; site?: string | null }) {
  gravandoMarca.value = row.marca.id
  error.value = ''
  success.value = ''
  try {
    const out = await api<{ company_id: string | null; empresa_razao_social: string | null; site: string | null }>(
      `/api/marcas/${row.marca.id}`, { method: 'PATCH', body })
    row.marca.company_id = out.company_id
    row.marca.empresa_razao_social = out.empresa_razao_social
    row.marca.site = out.site
    sites.value[row.marca.id] = out.site ?? ''
    agendarAssinatura()
    return true
  } catch (e) {
    error.value = `${row.marca.nome}: ${apiErrMsg(e, MARCAS_ERROS)}`
    return false
  } finally {
    gravandoMarca.value = null
  }
}
// Escolha única: marcar grava e fecha; desmarcar a marcada grava vazio.
async function escolherEmpresa(row: Row, id: string) {
  empresaAberta.value = null
  if (!canEditMarcas.value) return
  await gravarMarca(row, { company_id: row.marca.company_id === id ? null : id })
}
// Site: o que está no campo; grava ao sair dele (vazio = sem site). Mesma regra do servidor
// (schemas/marcas._site): começa com http:// ou https://.
const sites = ref<Record<string, string>>({})
function siteValido(v: string) { return /^https?:\/\/\S+$/i.test(v) }
async function gravarSite(row: Row) {
  if (!canEditMarcas.value) return
  const v = (sites.value[row.marca.id] ?? '').trim()
  if (v === (row.marca.site ?? '')) { sites.value[row.marca.id] = v; return }
  if (v && !siteValido(v)) { error.value = `${row.marca.nome}: ${MARCAS_ERROS.site_invalido}`; return }
  await gravarMarca(row, { site: v || null })
}

async function copiar(email: string) {
  try {
    await navigator.clipboard.writeText(email)
    copiado.value = email
    setTimeout(() => { if (copiado.value === email) copiado.value = '' }, 1500)
  } catch { error.value = 'Não foi possível copiar. Selecione o e-mail e copie com Ctrl+C ou Cmd+C.' }
}

// ---- Assinatura pro Tuta
const sigMarcaId = ref('')
const sigTipo = ref<MarcaEmailTipo>('sac')
const sigEmail = ref('')
const sigFone = ref('')
const sigAviso = ref('')
const sigEl = ref<HTMLElement | null>(null)
const assinaturaHtml = ref('')
const assinaturaTexto = ref('')
// A prévia pedida à API depois de 250 ms parado; só a ÚLTIMA resposta vale
// (cada mudança invalida o pedido em curso: a resposta velha não aparece nem
// libera o copiar). Falhou: a prévia some (nunca copia a de outra marca).
const sigCarregando = ref(false)
const sigErro = ref('')
let sigPedido = 0
let sigTimer: ReturnType<typeof setTimeout> | undefined
// Sem escolha ainda: a primeira marca que já tem e-mail salvo (hoje a uranyx).
const sigRow = computed(() => grid.value.rows.find(r => r.marca.id === sigMarcaId.value)
  ?? grid.value.rows.find(r => Object.values(r.emails).some(Boolean)) ?? grid.value.rows[0] ?? null)
// E-mail da caixa: o que está digitado/salvo na tabela; vazio = sugestão do site.
function emailDaCaixa(row: Row, tipo: MarcaEmailTipo) {
  return normal(rascunhos.value[row.marca.id]?.[tipo]) || row.emails[tipo] || sugestao(row.marca, tipo)
}
function resetAssinatura() {
  const row = sigRow.value
  if (!row) return
  sigEmail.value = emailDaCaixa(row, sigTipo.value)
  sigFone.value = row.marca.fone_formatado
}
watch([() => sigRow.value?.marca.id, sigTipo], resetAssinatura)
async function buscarAssinatura() {
  const row = sigRow.value
  const n = ++sigPedido
  if (!row) { assinaturaHtml.value = ''; assinaturaTexto.value = ''; sigCarregando.value = false; return }
  const q = new URLSearchParams({ tipo: sigTipo.value, email: sigEmail.value.trim(), fone: sigFone.value.trim() })
  sigCarregando.value = true
  try {
    const out = await api<{ html: string; texto: string }>(`/api/marca-emails/${row.marca.id}/assinatura?${q}`)
    if (n !== sigPedido) return
    assinaturaHtml.value = out.html
    assinaturaTexto.value = out.texto
    sigErro.value = ''
  } catch (e) {
    if (n !== sigPedido) return
    assinaturaHtml.value = ''
    assinaturaTexto.value = ''
    sigErro.value = `Não foi possível montar a assinatura: ${apiErrMsg(e, MARCAS_ERROS)}`
  } finally {
    if (n === sigPedido) sigCarregando.value = false
  }
}
function agendarAssinatura() {
  clearTimeout(sigTimer)
  sigPedido++
  sigCarregando.value = true
  sigErro.value = ''
  sigTimer = setTimeout(buscarAssinatura, 250)
}
watch([() => sigRow.value?.marca.id, sigTipo, sigEmail, sigFone], agendarAssinatura)
function avisar(msg: string) {
  sigAviso.value = msg
  setTimeout(() => { if (sigAviso.value === msg) sigAviso.value = '' }, 3500)
}
// Copia como HTML (o Tuta cola com logo, tabela e links) + texto puro de reserva.
// Com a prévia atualizando, o botão fica desligado (nunca copia a de antes).
async function copiarAssinatura() {
  const html = assinaturaHtml.value
  if (!html || sigCarregando.value) return
  await nextTick()
  const texto = assinaturaTexto.value || sigEl.value?.innerText || ''
  try {
    await navigator.clipboard.write([new ClipboardItem({
      'text/html': new Blob([html], { type: 'text/html' }),
      'text/plain': new Blob([texto], { type: 'text/plain' }),
    })])
    avisar('Assinatura copiada. Cole no Tuta com Cmd+V.')
  } catch {
    // Sem Clipboard API: seleciona a prévia renderizada e usa o copiar do navegador.
    let ok = false
    if (sigEl.value) {
      const r = document.createRange()
      r.selectNodeContents(sigEl.value)
      const sel = getSelection()
      sel?.removeAllRanges(); sel?.addRange(r)
      try { ok = document.execCommand('copy') } catch {}
    }
    avisar(ok ? 'Assinatura copiada. Cole no Tuta com Cmd+V.' : 'Não deu para copiar direto. A assinatura ficou selecionada: use Cmd+C.')
  }
}
async function copiarAssinaturaHtml() {
  if (!assinaturaHtml.value || sigCarregando.value) return
  try { await navigator.clipboard.writeText(assinaturaHtml.value); avisar('HTML copiado.') }
  catch { avisar('Não foi possível copiar o HTML.') }
}
</script>

<template>
  <div class="space-y-4">
    <!-- M-415 (03/12/2026): o topo de Cadastros (components/CadastrosTopo.vue), sem o título e a
         frase da tela; na barra, só o Atualizar (o antigo "recarregar"). As notas ficam 10px abaixo
         da tabela e a Assinatura, 20px abaixo delas. -->
    <CadastrosTopo>
      <!-- M-755 (11/12/2026): a tela virou a aba E-mails de Cadastros › Cadastros › Atendimento: as
           fileiras do grupo Cadastros (Atendimento aceso) e a do Atendimento (E-mails acesa). -->
      <CadastrosSubAbas />
      <template #barra>
        <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="loading" data-acao="atualizar" @click="load">
          <RefreshCw class="size-4 mr-1" :class="{ 'animate-spin': loading }" /> Atualizar
        </button>
      </template>
    </CadastrosTopo>
    <p v-if="error" role="alert" class="text-sm text-destructive flex items-center gap-2"><AlertCircle class="size-4" /> {{ error }}</p>
    <p v-if="success" role="status" class="text-sm text-emerald-600 flex items-center gap-2"><Check class="size-4" /> {{ success }}</p>
    <!-- M-150: Marca | Empresa | Site | SAC | Admin | botões. Células com recuo 4px 8px, linhas
         de 34px; campos SAC, Admin e Site e os botões "padrão" e "Salvar" com 24px. O menu da
         Empresa vai para o <body> (PopoverPortal): a moldura não o corta.
         M-241 (02/12/2026): tabela no padrão do tema (.tabela-padrao, globals.css): cabeçalho e
         linha com o mouse na cor do tema, células brancas 12px/400 pretas, tudo no centro (campos
         e botões também) e só a Marca à esquerda, só o traço horizontal; uma moldura só, a de
         fora (0,75px, raio 4px). Os campos Site, SAC e Admin viram texto simples na célula (sem
         caixinha; a borda aparece só no foco). Saíram o fundo, a letra, o alinhamento, o traço
         e o hover próprios, que venciam os comuns. -->
    <div class="rounded border-[0.75px] overflow-auto">
      <table class="tabela-padrao w-full text-sm border-collapse">
        <thead><tr>
          <th class="px-2 py-2 min-w-[150px]">Marca</th>
          <th class="px-2 py-2 min-w-[160px]">Empresa</th>
          <th class="px-2 py-2 min-w-[200px]">Site</th>
          <th v-for="t in grid.tipos" :key="t" class="px-2 py-2 min-w-[220px]">{{ tipoLabel(t) }}</th>
          <th v-if="canEdit" class="px-2 py-2 w-px" />
        </tr></thead>
        <tbody>
          <tr v-if="!loaded"><td :colspan="grid.tipos.length + 4" class="p-8 text-center text-xs text-muted-foreground">{{ error ? 'Não foi possível carregar.' : 'Carregando e-mails…' }}</td></tr>
          <tr v-else-if="!grid.rows.length"><td :colspan="grid.tipos.length + 4" class="p-8 text-center text-xs text-muted-foreground">
            Nenhuma marca com conta em <NuxtLink to="/cadastros/redes-sociais" class="underline">Cadastros › Marketing › Marcas x redes sociais</NuxtLink>.
          </td></tr>
          <tr v-for="row in grid.rows" :key="row.marca.id" class="h-[34px]" :data-marca="row.marca.nome">
            <td class="px-2 py-1"><div class="flex items-center gap-2">
              <img v-if="row.marca.has_logo" :src="logoSrc(row.marca)" :alt="`Logo ${row.marca.nome}`" class="size-6 rounded border bg-white object-contain" />
              <span :class="{ 'opacity-50': !row.marca.ativo }">{{ row.marca.nome }}</span>
            </div></td>
            <!-- Empresa: o nome ("—" sem empresa), sem seta; com edição de Marcas, o clique abre as
                 caixinhas de escolha única (A–Z). -->
            <td class="px-2 py-1" data-coluna="empresa">
              <PopoverRoot v-if="canEditMarcas" :open="empresaAberta === row.marca.id" @update:open="(v) => abrirEmpresa(row, v)">
                <PopoverTrigger as-child>
                  <button type="button" class="block w-full truncate text-center" :class="{ 'text-muted-foreground': !row.marca.empresa_razao_social }"
                    :disabled="gravandoMarca === row.marca.id" :title="`Empresa da assinatura da ${row.marca.nome}`" data-acao="empresa">
                    {{ row.marca.empresa_razao_social || '—' }}
                  </button>
                </PopoverTrigger>
                <PopoverPortal>
                  <PopoverContent side="bottom" align="start" :side-offset="4" :collision-padding="8" data-menu-empresa
                    class="z-[70] w-64 max-w-[calc(100vw-16px)] max-h-72 overflow-y-auto rounded-md border bg-background p-2 shadow-lg">
                    <p v-if="!empresas.length" class="px-1 text-xs leading-6 text-muted-foreground">carregando empresas…</p>
                    <label v-for="c in empresas" :key="c.id"
                      class="flex cursor-pointer items-center gap-2 rounded px-1 text-xs font-normal leading-6 text-foreground hover:bg-muted/50">
                      <input type="checkbox" class="size-4 shrink-0 accent-primary" :checked="row.marca.company_id === c.id" :data-empresa="c.id"
                        @change="escolherEmpresa(row, c.id)" />
                      <span class="truncate">{{ empresaLabel(c) }}</span>
                    </label>
                  </PopoverContent>
                </PopoverPortal>
              </PopoverRoot>
              <span v-else class="block truncate" :class="{ 'text-muted-foreground': !row.marca.empresa_razao_social }">{{ row.marca.empresa_razao_social || '—' }}</span>
            </td>
            <!-- Site: campo na célula (grava ao sair dele); sem edição de Marcas, só o texto. -->
            <td class="px-2 py-1" data-coluna="site">
              <input v-if="canEditMarcas" v-model="sites[row.marca.id]" type="text" autocomplete="off" spellcheck="false"
                placeholder="https://…" :disabled="gravandoMarca === row.marca.id" :aria-label="`Site da ${row.marca.nome}`"
                class="h-6 w-full rounded border border-transparent bg-transparent px-2 text-xs text-center focus:border-input focus:outline-none" data-campo="site" @blur="gravarSite(row)" />
              <span v-else class="break-all" :class="{ 'text-muted-foreground': !row.marca.site }">{{ row.marca.site || '—' }}</span>
            </td>
            <td v-for="t in grid.tipos" :key="t" class="px-2 py-1">
              <div class="flex items-center justify-center gap-1">
                <input v-if="canEdit" v-model="rascunhos[row.marca.id][t]" type="email" autocomplete="off" spellcheck="false"
                  class="h-6 w-full rounded border border-transparent bg-transparent px-2 text-xs text-center focus:border-input focus:outline-none" :placeholder="`ex.: ${sugestao(row.marca, t)}`" :disabled="salvando === row.marca.id"
                  :aria-label="`E-mail de ${tipoLabel(t)} da ${row.marca.nome}`" @keydown.enter="salvar(row)" />
                <span v-else class="break-all" :class="{ 'text-muted-foreground': !row.emails[t] }">{{ row.emails[t] || '—' }}</span>
                <button v-if="row.emails[t]" type="button" class="shrink-0 rounded p-1 text-muted-foreground hover:bg-accent hover:text-foreground"
                  :title="copiado === row.emails[t] ? 'Copiado!' : 'Copiar e-mail'" :aria-label="`Copiar ${row.emails[t]}`" @click="copiar(row.emails[t]!)">
                  <Check v-if="copiado === row.emails[t]" class="size-3.5 text-emerald-600" /><Copy v-else class="size-3.5" />
                </button>
              </div>
            </td>
            <td v-if="canEdit" class="px-2 py-1"><div class="flex items-center justify-center gap-1">
              <button v-if="podePreencher(row)" type="button" class="btn btn-sm btn-ghost h-6 py-0" :disabled="salvando === row.marca.id"
                title="Preencher os vazios com sac@ e admin@ do site da marca" data-acao="padrao" @click="preencher(row)">
                <Wand2 class="size-3.5 mr-1" /> padrão
              </button>
              <button type="button" class="btn btn-sm btn-primary h-6 py-0" :disabled="!sujo(row) || !!salvando" data-acao="salvar" @click="salvar(row)">
                <Loader2 v-if="salvando === row.marca.id" class="size-3.5 mr-1 animate-spin" /> Salvar
              </button>
            </div></td>
          </tr>
        </tbody>
      </table>
    </div>
    <div class="!mt-2.5 space-y-1 text-xs text-muted-foreground">
      <p>Só aparecem as marcas com conta em <NuxtLink to="/cadastros/redes-sociais" class="underline">Cadastros › Marketing › Marcas x redes sociais</NuxtLink>. Para incluir outra marca, cadastre a conta dela lá.</p>
      <p>Os endereços são criados no Tuta (Configurações → E-mail). Aqui fica só o cadastro: o DaVinci não cria endereço nem envia e-mail por eles. Deixe vazio e salve para apagar.</p>
    </div>

    <section v-if="sigRow" class="!mt-5 space-y-3" aria-labelledby="sig-titulo">
      <div>
        <h2 id="sig-titulo" class="text-lg font-semibold">Assinatura</h2>
        <p class="text-sm text-muted-foreground">Escolha a marca e a caixa, confira a prévia e copie para colar no Tuta. O logo vem do site da marca.</p>
      </div>
      <div class="flex flex-wrap gap-2" role="group" aria-label="Marca da assinatura">
        <button v-for="row in grid.rows" :key="row.marca.id" type="button"
          class="flex items-center gap-2 rounded-full border px-4 py-1.5 text-sm font-semibold hover:bg-accent"
          :class="row.marca.id === sigRow.marca.id ? 'border-primary ring-1 ring-primary' : ''"
          :aria-pressed="row.marca.id === sigRow.marca.id" @click="sigMarcaId = row.marca.id">
          <span class="size-2.5 rounded-full" :style="{ background: row.marca.cor }" />{{ row.marca.nome_exibicao }}
        </button>
      </div>
      <div class="grid gap-4 lg:grid-cols-[280px_minmax(0,1fr)] items-start">
        <div class="rounded-lg border p-4 space-y-4">
          <div class="space-y-1.5">
            <span class="text-xs font-semibold uppercase tracking-wider text-muted-foreground">Caixa de e-mail</span>
            <div class="flex gap-1.5" role="group" aria-label="Caixa de e-mail">
              <Button v-for="t in grid.tipos" :key="t" size="sm" class="flex-1" :variant="sigTipo === t ? 'default' : 'outline'"
                :aria-pressed="sigTipo === t" @click="sigTipo = t">{{ tipoLabel(t) }}</Button>
            </div>
          </div>
          <div class="space-y-1.5">
            <label for="sig-email" class="text-xs font-semibold uppercase tracking-wider text-muted-foreground">E-mail</label>
            <Input id="sig-email" v-model="sigEmail" type="email" autocomplete="off" spellcheck="false" class="h-9" />
          </div>
          <div class="space-y-1.5">
            <label for="sig-fone" class="text-xs font-semibold uppercase tracking-wider text-muted-foreground">Telefone / WhatsApp</label>
            <Input id="sig-fone" v-model="sigFone" autocomplete="off" class="h-9" placeholder="+55 11 90000-0000" />
          </div>
          <p class="text-xs text-muted-foreground">E-mail e telefone vêm do cadastro (tabela acima e Cadastros › Marketing › Marcas x redes sociais). Mudar aqui vale só para esta cópia.</p>
          <p v-if="!sigRow.marca.logo_publico" class="text-xs rounded-md border border-amber-500/40 bg-amber-500/10 p-2">
            Sem logo público para {{ sigRow.marca.nome_exibicao }}: a assinatura usa o nome em texto.
          </p>
          <p class="text-xs text-muted-foreground">A resposta enviada pelo atendimento do DaVinci sai com esta mesma assinatura (a da caixa que envia: sac@ = SAC, admin@ = Admin).</p>
        </div>
        <div class="space-y-3 min-w-0">
          <div class="rounded-lg border overflow-hidden">
            <div class="border-b px-4 py-2 text-xs text-muted-foreground">De: <span class="font-mono">{{ sigEmail }}</span></div>
            <div class="bg-white text-[#222] px-6 py-6 overflow-x-auto">
              <p class="mb-4 text-sm leading-relaxed text-[#333]" style="font-family:Arial,Helvetica,sans-serif">Olá, tudo bem?<br>Segue abaixo como a assinatura vai aparecer no fim do e-mail.</p>
              <div ref="sigEl" v-html="assinaturaHtml" />
              <p v-if="!assinaturaHtml && sigCarregando" class="text-sm text-[#777]">Montando a assinatura…</p>
            </div>
          </div>
          <div class="flex flex-wrap items-center gap-2">
            <Button size="sm" :disabled="!assinaturaHtml || sigCarregando" @click="copiarAssinatura">
              <Loader2 v-if="sigCarregando" class="size-4 mr-1 animate-spin" /><ClipboardCopy v-else class="size-4 mr-1" /> Copiar assinatura
            </Button>
            <Button size="sm" variant="outline" :disabled="!assinaturaHtml || sigCarregando" @click="copiarAssinaturaHtml"><Code class="size-4 mr-1" /> Copiar HTML</Button>
            <span role="status" class="text-sm font-semibold text-emerald-600">{{ sigAviso }}</span>
            <span v-if="sigErro" role="alert" class="text-sm text-destructive">{{ sigErro }}</span>
          </div>
          <details class="rounded-lg border px-4 py-3 text-sm">
            <summary class="cursor-pointer font-semibold">Como colar no Tuta</summary>
            <ol class="mt-2 list-decimal space-y-1 pl-5 text-muted-foreground">
              <li>Abra o Tuta logado na conta da marca (ex.: <b class="text-foreground">{{ sigEmail }}</b>).</li>
              <li>Vá em <b class="text-foreground">Configurações → E-mail → Assinatura de e-mail</b> e escolha <b class="text-foreground">Personalizada</b>.</li>
              <li>Apague o texto padrão e cole com <b class="text-foreground">Cmd+V</b> o que foi copiado em “Copiar assinatura”.</li>
              <li>Se a imagem não aparecer na colagem, use “Copiar HTML” e cole no modo HTML/código do editor.</li>
              <li>Repita para cada endereço que tiver assinatura própria.</li>
            </ol>
          </details>
        </div>
      </div>
    </section>
  </div>
</template>
