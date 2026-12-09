<script setup lang="ts">
// Admin › Celulares (09/12/2026): cadastrar e editar um celular de prontidão.
// A chave do túnel e a senha da tela saem do preparo no Mac
// (infra/celulares-prontidao/celular/preparar_celular.sh): aqui só se cola.
// A chave de acesso do droidVNC-NG fica só no celular (o DaVinci não usa).
// Gravar a chave ou a senha da tela, reativar e liberar o aviso de "chave usada
// em dois lugares" pedem o segundo código (mudam para onde a tela leva).
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import { Eye, EyeOff, Loader2, TriangleAlert, X } from 'lucide-vue-next'
import { type Celular, type FormCelular, conferirForm, corpoForm, hora, mensagemErro, precisaCodigo } from '~/lib/celulares'

const props = defineProps<{ celular: Celular | null }>()
const emit = defineEmits<{ fechar: []; salvo: [celular: Celular, novo: boolean] }>()

const { api } = useApi()
const novo = computed(() => props.celular === null)
const f = reactive<FormCelular>({
  nome: props.celular?.nome ?? '',
  titular: props.celular?.titular ?? '',
  lojas: props.celular?.lojas ?? '',
  observacao: props.celular?.observacao ?? '',
  chave_publica: '',
  senha_vnc: '',
  codigo: '',
  liberar_alerta: false,
})
const salvando = ref(false)
const erro = ref('')
const verSenha = ref(false)
const primeiro = ref<HTMLInputElement | null>(null)
const campoCodigo = ref<HTMLInputElement | null>(null)
// Desativado: o Reativar também pede o código, então o campo já aparece.
const mostrarCodigo = computed(() => precisaCodigo(f) || (!novo.value && props.celular?.ativo === false))

async function focarCodigo() {
  await nextTick()
  campoCodigo.value?.focus()
}
// "Já conferi": o campo do código fica no fim do quadro; leva até ele.
watch(() => f.liberar_alerta, (v) => { if (v) void focarCodigo() })

async function salvar() {
  erro.value = conferirForm(f) ?? ''
  if (erro.value || salvando.value) {
    if (precisaCodigo(f) && !f.codigo) void focarCodigo()
    return
  }
  salvando.value = true
  try {
    const corpo = corpoForm(f, novo.value)
    const c = novo.value
      ? await api<Celular>('/api/celulares', { method: 'POST', body: corpo, retry: 0 })
      : await api<Celular>(`/api/celulares/${props.celular!.id}`, { method: 'PATCH', body: corpo, retry: 0 })
    f.senha_vnc = ''
    f.codigo = ''
    emit('salvo', c, novo.value)
  } catch (e) {
    erro.value = mensagemErro(e, 'Não deu para salvar. Tente de novo.')
    f.codigo = ''
    if (precisaCodigo(f)) void focarCodigo()
  } finally {
    salvando.value = false
  }
}

async function ativar(ativo: boolean) {
  const c = props.celular
  if (!c || salvando.value) return
  if (!ativo && !window.confirm(`Desativar ${c.nome}? A chave sai do servidor e o celular para de conectar.`)) return
  if (ativo && !(f.codigo ?? '').trim()) {
    erro.value = 'Digite o segundo código para reativar.'
    void focarCodigo()
    return
  }
  salvando.value = true
  erro.value = ''
  try {
    const corpo: Record<string, string | boolean> = ativo ? { ativo, password: (f.codigo ?? '').trim() } : { ativo }
    const r = await api<Celular>(`/api/celulares/${c.id}`, { method: 'PATCH', body: corpo, retry: 0 })
    f.codigo = ''
    emit('salvo', r, false)
  } catch (e) {
    erro.value = mensagemErro(e, 'Não deu para salvar. Tente de novo.')
    f.codigo = ''
  } finally {
    salvando.value = false
  }
}

onMounted(async () => {
  await nextTick()
  primeiro.value?.focus()
})
</script>

<template>
  <Teleport to="body">
    <div class="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" @click.self="emit('fechar')">
      <form
        data-janela="celular"
        role="dialog"
        aria-modal="true"
        :aria-label="novo ? 'Cadastrar celular' : `Editar ${celular?.nome}`"
        class="flex max-h-[92vh] w-full max-w-lg flex-col rounded-xl border bg-background shadow-xl"
        @submit.prevent="salvar"
        @keydown.escape="emit('fechar')"
      >
        <div class="flex items-start gap-3 border-b px-5 py-4">
          <div class="min-w-0 flex-1">
            <h2 class="text-lg font-semibold leading-tight">{{ novo ? 'Cadastrar celular' : `Editar ${celular?.nome}` }}</h2>
            <p v-if="!novo" class="text-xs text-muted-foreground">
              nº {{ celular!.id }} · portas {{ celular!.porta_vnc }} (tela) e {{ celular!.porta_ctl }} (controle)
            </p>
            <p v-else class="text-xs text-muted-foreground">Depois de salvar, use o nº dele no preparo.</p>
          </div>
          <button type="button" class="rounded-md p-1 text-muted-foreground hover:bg-accent hover:text-foreground" aria-label="fechar" @click="emit('fechar')">
            <X class="size-5" />
          </button>
        </div>

        <div class="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4">
          <div
            v-if="!novo && celular!.alerta"
            data-alerta-form
            role="alert"
            class="space-y-2 rounded-lg border border-red-300 bg-red-50 p-3 text-sm text-red-800 dark:border-red-900 dark:bg-red-950/40 dark:text-red-200"
          >
            <p class="flex items-start gap-2 font-medium">
              <TriangleAlert class="mt-0.5 size-4 shrink-0" />
              <span>Chave usada em dois lugares ({{ hora(celular!.alerta.quando) }}). O Abrir está bloqueado.</span>
            </p>
            <p>{{ celular!.alerta.texto }} Alguém pode ter copiado a chave do celular. O mais seguro é preparar o celular de novo (chave nova).</p>
            <label class="flex items-center gap-2">
              <input v-model="f.liberar_alerta" data-campo="liberar" type="checkbox" class="size-4">
              <span>Já conferi: liberar o Abrir</span>
            </label>
          </div>

          <label class="block space-y-1">
            <span class="text-sm font-medium">Nome</span>
            <input
              ref="primeiro"
              v-model="f.nome"
              data-campo="nome"
              maxlength="60"
              required
              class="campo"
              placeholder="Ex.: Celular Ana"
            >
          </label>
          <label class="block space-y-1">
            <span class="text-sm font-medium">Titular</span>
            <input v-model="f.titular" data-campo="titular" maxlength="120" required class="campo" placeholder="Quem fica com o celular">
            <span class="block text-xs text-muted-foreground">1 celular = 1 titular.</span>
          </label>
          <label class="block space-y-1">
            <span class="text-sm font-medium">Lojas <span class="font-normal text-muted-foreground">(opcional)</span></span>
            <input v-model="f.lojas" data-campo="lojas" maxlength="500" class="campo" placeholder="Lojas do titular">
          </label>
          <label class="block space-y-1">
            <span class="text-sm font-medium">Observação <span class="font-normal text-muted-foreground">(opcional)</span></span>
            <textarea v-model="f.observacao" data-campo="observacao" maxlength="1000" rows="2" class="campo" />
          </label>

          <div class="space-y-4 rounded-lg border bg-muted/30 p-3">
            <p class="text-xs text-muted-foreground">Estes dois o preparo mostra no fim (no Mac).</p>
            <label class="block space-y-1">
              <span class="text-sm font-medium">Chave do celular</span>
              <textarea
                v-model="f.chave_publica"
                data-campo="chave"
                maxlength="1000"
                rows="3"
                spellcheck="false"
                autocomplete="off"
                class="campo campo-chave font-mono"
                :placeholder="novo ? 'ssh-ed25519 AAAA… davinci-celular-7' : 'Deixe vazio para manter'"
              />
              <span v-if="!novo && celular!.impressao_chave" class="block break-all text-xs text-muted-foreground">
                Atual: <span class="font-mono">{{ celular!.impressao_chave }}</span>
              </span>
              <span v-else-if="!novo" class="block text-xs text-amber-700 dark:text-amber-400">Sem chave: o celular não conecta.</span>
            </label>
            <label class="block space-y-1">
              <span class="text-sm font-medium">Senha da tela</span>
              <span class="relative block">
                <input
                  v-model="f.senha_vnc"
                  data-campo="senha"
                  :type="verSenha ? 'text' : 'password'"
                  maxlength="8"
                  autocomplete="new-password"
                  spellcheck="false"
                  class="campo campo-senha font-mono"
                  :placeholder="!novo && celular!.tem_senha_vnc ? 'Deixe vazio para manter' : '8 letras ou números'"
                >
                <button
                  type="button"
                  class="absolute inset-y-0 right-0 flex w-10 items-center justify-center text-muted-foreground hover:text-foreground"
                  :aria-label="verSenha ? 'esconder senha' : 'mostrar senha'"
                  @click="verSenha = !verSenha"
                >
                  <EyeOff v-if="verSenha" class="size-4" /><Eye v-else class="size-4" />
                </button>
              </span>
              <span v-if="!novo && !celular!.tem_senha_vnc" class="block text-xs text-amber-700 dark:text-amber-400">Sem senha: não dá para abrir a tela.</span>
            </label>
          </div>

          <label v-if="mostrarCodigo" class="block space-y-1" data-bloco="codigo">
            <span class="text-sm font-medium">Segundo código</span>
            <input
              ref="campoCodigo"
              v-model="f.codigo"
              data-campo="codigo-form"
              type="password"
              autocomplete="off"
              maxlength="200"
              class="campo"
            >
            <span class="block text-xs text-muted-foreground">A mesma senha extra do Abrir. Pedida para gravar a chave ou a senha da tela, reativar e liberar o aviso.</span>
          </label>

          <p v-if="erro" data-erro="form" role="alert" class="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
            {{ erro }}
          </p>
        </div>

        <div class="flex flex-wrap items-center gap-2 border-t px-5 py-4">
          <Button
            v-if="!novo && celular!.ativo"
            type="button"
            data-acao="desativar"
            variant="outline"
            class="h-11 border-red-300 text-red-700 hover:bg-red-50 hover:text-red-800 dark:border-red-900 dark:text-red-400"
            :disabled="salvando"
            @click="ativar(false)"
          >Desativar</Button>
          <Button v-else-if="!novo" type="button" data-acao="reativar" variant="outline" class="h-11" :disabled="salvando" @click="ativar(true)">Reativar</Button>
          <Button type="button" variant="outline" class="ml-auto h-11" :disabled="salvando" @click="emit('fechar')">Cancelar</Button>
          <Button type="submit" data-acao="salvar" class="h-11 min-w-28 text-base" :disabled="salvando">
            <Loader2 v-if="salvando" class="mr-2 size-4 animate-spin" />
            {{ salvando ? 'Salvando…' : 'Salvar' }}
          </Button>
        </div>
      </form>
    </div>
  </Teleport>
</template>

<style scoped>
.campo {
  display: flex;
  width: 100%;
  min-height: 2.75rem;
  border-radius: 0.375rem;
  border: 1px solid hsl(var(--input));
  background: hsl(var(--background));
  padding: 0.5rem 0.75rem;
  font-size: 1rem;
  line-height: 1.5rem;
}
.campo-senha {
  padding-right: 2.75rem;
}
.campo-chave {
  font-size: 0.8rem;
  line-height: 1.2rem;
  word-break: break-all;
}
.campo:focus-visible {
  outline: none;
  box-shadow: 0 0 0 2px hsl(var(--ring));
}
</style>
