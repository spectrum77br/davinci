<script setup lang="ts">
import { KeyRound, Loader2, X } from 'lucide-vue-next'
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'

// Cadastros › Usuários › Tarefas › "Gerentes do OpenBot" (Eduardo, 14/12/2026: porta de leitura dos gerentes do
// OpenBot): a janela em que o administrador cadastra a senha de cada gerente e escolhe as áreas que ele pode LER
// (GET /api/gerente-agente/*, routers/gerente_agente.py). No molde da janela do Conector do Claude
// (pages/tarefas.vue), com role="dialog" e o Esc.
//
// A senha NUNCA passa por aqui: ela nasce no Mac mini, com "porta.py senha", fica no .env da pasta do gerente e só
// a digital dela (o sha256, 64 letras e números) vem para o cadastro. A senha também tem 64 letras, então é fácil
// colar a errada: o campo da digital se apaga sozinho quando o que entrou não é uma digital, e nada é enviado.
//
// 15/12/2026, Eduardo: "pode liberar ela toda". Quem é cadastrado com "API toda" (o Gerentão) lê e muda o DaVinci
// como administrador; o servidor avisa antes de cada gravação e deixa senha, acesso e pagamento só com o Eduardo
// (services/gerente_api.py). O acesso não muda depois: para trocar, revoga e cadastra de novo.

type Area = { chave: string; rotulo: string }
type Gerente = {
  id: string
  nome: string
  areas: string[]
  api_toda: boolean
  criado_por: string | null
  created_at: string
  last_used_at: string | null
  revoked_at: string | null
}
type Resposta = { areas: Area[]; itens: Gerente[] }

const emit = defineEmits<{ (e: 'fechar'): void }>()
const { api } = useApi()

const dados = ref<Resposta | null>(null)
const carregando = ref(false)
// O que está gravando agora: 'novo' ou o id do gerente (um de cada vez).
const ocupado = ref<string | null>(null)
const erro = ref<string | null>(null)
const erroNovo = ref<string | null>(null)

const COMANDO = 'DAVINCI_GERENTE_DIR="<pasta do gerente>" python3 ~/OpenBot/Shared/davinci/porta/porta.py senha'

const areas = computed(() => dados.value?.areas ?? [])
const gerentes = computed(() => dados.value?.itens ?? [])
const rotuloDa = (chave: string) => areas.value.find(a => a.chave === chave)?.rotulo || chave

// ---------------------------------------------------------------- os erros, em português
// O nome é único entre os ativos e a digital, na tabela inteira (models/gerente_agente.py): quem troca a senha
// revoga a antiga e cadastra a nova com o mesmo nome.
const ERROS: Record<string, string> = {
  admin_only: 'Só o administrador cuida dos gerentes do OpenBot.',
  nome_repetido: 'Já existe um gerente ativo com esse nome. Escreva outro ou, para trocar a senha dele, revogue a antiga antes.',
  nome_de_usuario: 'Esse nome já é de um usuário, mesmo que desabilitado (Cadastros › Usuários). Escreva outro.',
  digital_repetida: 'Essa digital já foi cadastrada (as revogadas também contam). Cada gerente tem a própria senha: crie outra com o comando acima e a pasta dele.',
  not_found: 'Esse gerente não está mais no cadastro.',
  revogada: 'Esse gerente já foi revogado: as áreas dele não mudam mais.',
}
// O 422 do servidor diz o campo em `loc`; a frase dele (em inglês, com o valor recusado) não vai para a tela.
const ERROS_CAMPO: Record<string, string> = {
  nome: 'Confira o nome: de 1 a 80 letras.',
  areas: 'Confira as áreas: marque ao menos uma da lista.',
  digital: 'Confira a digital: são 64 letras e números.',
}
const codigoDe = (e: any): string => e?.data?.detail?.code || ''
function motivo(e: any, padrao: string): string {
  const detail = e?.data?.detail
  if (Array.isArray(detail)) {
    const campos = detail.flatMap((d: any) => (Array.isArray(d?.loc) ? d.loc : []))
    const frases = Object.keys(ERROS_CAMPO).filter(c => campos.includes(c)).map(c => ERROS_CAMPO[c])
    if (frases.length) return frases.join(' ')
  }
  if (ERROS[codigoDe(e)]) return ERROS[codigoDe(e)]
  if ((e?.statusCode ?? e?.status) === 422) return 'O DaVinci recusou os dados: confira o nome, as áreas e a digital.'
  return padrao
}

async function carregar() {
  carregando.value = true
  try {
    dados.value = await api<Resposta>('/api/gerentes-openbot')
  } catch (e: any) {
    erro.value = motivo(e, 'Não deu para ler a lista dos gerentes. Feche a janela e abra de novo.')
  } finally {
    carregando.value = false
  }
}

// ---------------------------------------------------------------- novo gerente
type Novo = { nome: string; areas: string[]; digital: string; apiToda: boolean }
const emBranco = (): Novo => ({ nome: '', areas: [], digital: '', apiToda: false })
const novo = ref<Novo>(emBranco())
const EH_DIGITAL = /^[0-9a-f]{64}$/

// Aceita a linha inteira que o porta.py mostra ("digital (sha256): …"): vale a última palavra.
function lerDigital(ev: Event) {
  const campo = ev.target as HTMLInputElement
  const lido = (campo.value.trim().split(/\s+/).pop() || '').toLowerCase()
  if (campo.value.length >= 32 && !/^[0-9a-f]+$/.test(lido)) {
    // Pode ser a própria senha: sai da tela na hora, sem ir a lugar nenhum.
    campo.value = ''
    novo.value.digital = ''
    erroNovo.value = 'Isso não é a digital, e o campo foi apagado. Se era a senha, ela fica só no Mac mini: aqui entra a digital que o "porta.py senha" mostra.'
    return
  }
  novo.value.digital = lido
  erroNovo.value = null
}

function faltaNoNovo(): string | null {
  if (!novo.value.nome.trim()) return 'Escreva o nome do gerente.'
  if (!novo.value.apiToda && !novo.value.areas.length) return 'Marque ao menos uma área.'
  if (!EH_DIGITAL.test(novo.value.digital)) {
    return `A digital tem 64 letras e números (0 a 9 e "a" a "f")${novo.value.digital ? `; aqui há ${novo.value.digital.length}` : ''}. Ela aparece no Mac mini quando você roda o comando acima com a pasta do gerente.`
  }
  return null
}

async function criar() {
  if (ocupado.value) return
  erroNovo.value = faltaNoNovo()
  if (erroNovo.value) return
  const nome = novo.value.nome.trim()
  if (novo.value.apiToda && !confirm(`Liberar a API toda para "${nome}"? Ele vai poder ler e mudar o DaVinci como administrador. Senhas, acessos e pagamentos continuam só com você.`)) return
  ocupado.value = 'novo'
  erro.value = null
  try {
    await api('/api/gerentes-openbot', {
      method: 'POST',
      body: {
        nome,
        areas: novo.value.apiToda ? areas.value.map(a => a.chave) : naOrdem(novo.value.areas),
        digital: novo.value.digital,
        api_toda: novo.value.apiToda,
      },
    })
    novo.value = emBranco()
    await carregar()
  } catch (e: any) {
    erroNovo.value = motivo(e, 'Não deu para cadastrar o gerente. Tente de novo.')
  } finally {
    ocupado.value = null
  }
}

// ---------------------------------------------------------------- mudar as áreas e revogar
// As áreas em edição de cada linha, pelo id (só as linhas com o "mudar" aberto; a revogada nunca).
const rascunhos = ref<Record<string, string[]>>({})
const editando = (g: Gerente) => !g.revoked_at && !!rascunhos.value[g.id]
// Na ordem da lista do servidor, e só as áreas que existem nela.
const naOrdem = (chaves: string[]) => areas.value.map(a => a.chave).filter(c => chaves.includes(c))
const mudou = (g: Gerente) =>
  editando(g) && [...rascunhos.value[g.id]].sort().join() !== [...g.areas].sort().join()
function alternarEdicao(g: Gerente) {
  if (editando(g)) delete rascunhos.value[g.id]
  else rascunhos.value[g.id] = [...g.areas]
}

async function naLinha(g: Gerente, padrao: string, acao: () => Promise<unknown>) {
  if (ocupado.value) return
  ocupado.value = g.id
  erro.value = null
  try {
    await acao()
    delete rascunhos.value[g.id]
    await carregar()
  } catch (e: any) {
    // A linha mudou em outra aba (revogada ou apagada): a lista é relida e o motivo fica.
    if (['revogada', 'not_found'].includes(codigoDe(e))) {
      delete rascunhos.value[g.id]
      await carregar()
    }
    erro.value = `${g.nome}: ${motivo(e, padrao)}`
  } finally {
    ocupado.value = null
  }
}
const salvarAreas = (g: Gerente) =>
  naLinha(g, 'não deu para salvar as áreas. Tente de novo.', () =>
    api(`/api/gerentes-openbot/${g.id}`, { method: 'PATCH', body: { areas: naOrdem(rascunhos.value[g.id]) } }))

function revogar(g: Gerente) {
  if (!confirm(`Revogar a senha do gerente "${g.nome}"? Ele perde o acesso ao DaVinci na hora, e essa senha não volta a valer.`)) return
  return naLinha(g, 'não deu para revogar. Tente de novo.', () => api(`/api/gerentes-openbot/${g.id}`, { method: 'DELETE' }))
}

// ---------------------------------------------------------------- datas
function fmtDataHora(iso: string | null): string {
  if (!iso) return '—'
  return new Date(iso).toLocaleString('pt-BR', { day: '2-digit', month: '2-digit', year: '2-digit', hour: '2-digit', minute: '2-digit' })
}
// O mesmo "há quanto tempo" da IA de Chamado (components/ChamadosIa.vue).
function haQuanto(iso: string | null): string {
  if (!iso) return 'nunca'
  const min = Math.round((Date.now() - new Date(iso).getTime()) / 60000)
  if (min < 1) return 'agora'
  if (min < 60) return `há ${min} min`
  const h = Math.round(min / 60)
  if (h < 48) return `há ${h} h`
  return `há ${Math.round(h / 24)} dias`
}

// ---------------------------------------------------------------- abrir e fechar
const dialogo = ref<HTMLElement | null>(null)
let voltarPara: HTMLElement | null = null
function aoTeclar(ev: KeyboardEvent) {
  if (ev.key === 'Escape') emit('fechar')
}
onMounted(() => {
  voltarPara = document.activeElement instanceof HTMLElement ? document.activeElement : null
  dialogo.value?.focus()
  window.addEventListener('keydown', aoTeclar)
  void carregar()
})
onBeforeUnmount(() => {
  window.removeEventListener('keydown', aoTeclar)
  if (voltarPara?.isConnected) voltarPara.focus()
})
</script>

<template>
  <div class="fixed inset-0 !mt-0 bg-black/60 flex items-center justify-center z-50 p-4" data-janela="gerentes-openbot" @click.self="emit('fechar')">
    <!-- O !mt-0 tira a margem que o space-y da página põe na janela (sobrava uma faixa clara em cima). -->
    <div
      ref="dialogo"
      class="bg-background border rounded-lg w-full max-w-4xl p-5 space-y-4 max-h-[90vh] overflow-y-auto outline-none"
      role="dialog"
      aria-modal="true"
      aria-labelledby="gerentes-openbot-titulo"
      tabindex="-1"
    >
      <div class="flex items-center">
        <h2 id="gerentes-openbot-titulo" class="text-lg font-semibold flex items-center gap-2"><KeyRound class="size-5" /> Gerentes do OpenBot</h2>
        <Button class="ml-auto" size="sm" variant="ghost" aria-label="Fechar" data-acao="fechar" @click="emit('fechar')">
          <X class="size-4" />
        </Button>
      </div>
      <div class="text-sm text-muted-foreground space-y-1">
        <p>
          Cada gerente do OpenBot entra no DaVinci com a própria senha. Você escolhe se ele só <b>lê</b> as áreas marcadas
          ou se usa a <b>API toda</b>.
        </p>
        <p>A senha nasce no Mac mini. Rode lá este comando, com a pasta do gerente no lugar de &lt;pasta do gerente&gt;:</p>
        <!-- O mesmo comando do passo 2 de apps/gerente-porta/LEIAME.md: sem a pasta, o porta.py não roda. -->
        <code class="block select-all rounded bg-muted px-2 py-1 font-mono text-xs [overflow-wrap:anywhere]" data-comando>{{ COMANDO }}</code>
        <p>
          Ela fica guardada nessa pasta, e o comando mostra a <b>digital</b> dela, que não permite descobrir a senha. Aqui
          entra só a digital: a senha nunca passa por esta tela.
        </p>
      </div>

      <!-- Novo gerente: as áreas são as que o servidor devolve. -->
      <form v-if="dados" class="space-y-3 rounded-md border p-3" data-novo-gerente @submit.prevent="criar">
        <div class="grid gap-3 sm:grid-cols-[1fr_2fr]">
          <div>
            <Label for="gerente-novo-nome">Nome</Label>
            <Input id="gerente-novo-nome" v-model="novo.nome" maxlength="80" autocomplete="off" placeholder="ex.: Gerente de Vendas" data-campo="nome" />
          </div>
          <div>
            <Label for="gerente-novo-digital">Digital da senha</Label>
            <!-- Sem o Input comum: ele guarda uma cópia do texto, e a senha colada por engano ficaria na tela. -->
            <input
              id="gerente-novo-digital"
              :value="novo.digital"
              type="text"
              class="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 font-mono text-xs ring-offset-background placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
              autocomplete="off"
              autocapitalize="off"
              spellcheck="false"
              placeholder="64 letras e números, do porta.py senha"
              data-campo="digital"
              @input="lerDigital"
            />
          </div>
        </div>
        <fieldset>
          <legend class="text-sm font-medium">O que ele pode fazer</legend>
          <div class="mt-1 space-y-1.5 text-sm" data-campo="acesso">
            <label class="flex cursor-pointer items-start gap-1.5">
              <input v-model="novo.apiToda" type="radio" name="gerente-acesso" class="mt-0.5 size-4 accent-primary" :value="false" data-acesso="areas" />
              <span>Só ler as áreas marcadas</span>
            </label>
            <label class="flex cursor-pointer items-start gap-1.5">
              <input v-model="novo.apiToda" type="radio" name="gerente-acesso" class="mt-0.5 size-4 accent-primary" :value="true" data-acesso="toda" />
              <span>
                API toda: lê e muda o DaVinci como administrador
                <span class="block text-xs text-muted-foreground">
                  Antes de cada mudança o DaVinci avisa o gerente dos cuidados e pede o motivo, e tudo fica no Histórico com o
                  nome dele. Senhas, acessos e pagamentos continuam só com você.
                </span>
              </span>
            </label>
          </div>
        </fieldset>
        <fieldset v-if="!novo.apiToda">
          <legend class="text-sm font-medium">Áreas que ele lê</legend>
          <div class="mt-1 flex flex-wrap gap-x-4 gap-y-1.5" data-campo="areas">
            <label v-for="a in areas" :key="a.chave" class="flex cursor-pointer items-center gap-1.5 whitespace-nowrap text-sm">
              <input v-model="novo.areas" type="checkbox" class="size-4 accent-primary" :value="a.chave" /> {{ a.rotulo }}
            </label>
          </div>
        </fieldset>
        <div class="flex flex-wrap items-center gap-3">
          <Button size="sm" type="submit" :disabled="!!ocupado" data-acao="cadastrar">
            <Loader2 v-if="ocupado === 'novo'" class="size-4 mr-1 animate-spin" /> Cadastrar gerente
          </Button>
          <p v-if="erroNovo" class="min-w-0 flex-1 text-sm text-red-500" role="alert" data-erro-novo>{{ erroNovo }}</p>
        </div>
      </form>

      <div v-if="erro" class="text-sm text-red-500" role="alert" data-erro>{{ erro }}</div>

      <div class="border rounded-md overflow-x-auto">
        <table class="w-full text-sm">
          <thead class="bg-muted/40 text-left">
            <tr class="whitespace-nowrap">
              <th class="px-3 py-2">Gerente</th>
              <th class="px-3 py-2">Acesso</th>
              <th class="px-3 py-2">Criada em/por</th>
              <th class="px-3 py-2">Último uso</th>
              <th class="px-3 py-2">Situação</th>
              <th class="px-3 py-2"></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="g in gerentes" :key="g.id" class="border-t align-top" :class="g.revoked_at ? 'opacity-50' : ''" :data-gerente="g.nome">
              <td class="px-3 py-2 font-medium">{{ g.nome }}</td>
              <td class="px-3 py-2 min-w-[220px]" data-coluna="areas">
                <span v-if="g.api_toda" class="font-medium" data-rotulos>API toda</span>
                <div v-else-if="editando(g)" class="flex flex-wrap gap-x-3 gap-y-1">
                  <label v-for="a in areas" :key="a.chave" class="flex cursor-pointer items-center gap-1.5 whitespace-nowrap text-xs">
                    <input v-model="rascunhos[g.id]" type="checkbox" class="size-4 accent-primary" :value="a.chave" :disabled="!!ocupado" /> {{ a.rotulo }}
                  </label>
                </div>
                <span v-else class="mr-2" data-rotulos>{{ g.areas.map(rotuloDa).join(', ') || '—' }}</span>
                <button
                  v-if="!g.revoked_at && !g.api_toda"
                  type="button"
                  class="text-xs text-muted-foreground underline hover:text-foreground"
                  :class="editando(g) ? 'mt-1 block' : ''"
                  :disabled="!!ocupado"
                  data-acao="mudar-areas"
                  @click="alternarEdicao(g)"
                >{{ editando(g) ? 'cancelar' : 'mudar' }}</button>
              </td>
              <td class="px-3 py-2 whitespace-nowrap">
                {{ fmtDataHora(g.created_at) }}
                <div class="text-xs text-muted-foreground">{{ g.criado_por || '—' }}</div>
              </td>
              <td class="px-3 py-2 whitespace-nowrap" :title="g.last_used_at ? fmtDataHora(g.last_used_at) : 'Essa senha ainda não foi usada'" data-coluna="ultimo-uso">{{ haQuanto(g.last_used_at) }}</td>
              <td class="px-3 py-2 whitespace-nowrap" :title="g.revoked_at ? `Revogada em ${fmtDataHora(g.revoked_at)}` : undefined" data-coluna="situacao">{{ g.revoked_at ? 'Revogada' : 'Ativa' }}</td>
              <td class="px-3 py-2 whitespace-nowrap text-right">
                <Button
                  v-if="mudou(g)"
                  size="sm"
                  variant="outline"
                  :disabled="!!ocupado || !rascunhos[g.id].length"
                  :title="rascunhos[g.id].length ? undefined : 'Marque ao menos uma área'"
                  data-acao="salvar-areas"
                  @click="salvarAreas(g)"
                >Salvar áreas</Button>
                <Button v-if="!g.revoked_at" size="sm" variant="ghost" class="text-red-500" :disabled="!!ocupado" data-acao="revogar" @click="revogar(g)">Revogar</Button>
              </td>
            </tr>
            <tr v-if="dados && !gerentes.length">
              <td colspan="6" class="px-3 py-4 text-center text-muted-foreground" data-vazio>nenhum gerente cadastrado ainda</td>
            </tr>
            <tr v-if="!dados && carregando">
              <td colspan="6" class="px-3 py-4 text-center text-muted-foreground"><Loader2 class="inline size-4 mr-1 animate-spin" /> carregando…</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>
