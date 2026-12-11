// node tests/atendimento-mail-m733.cjs — M-733 (Harry 10/12/2026, Prévia 139): "excluir de vez, não
// esconder". Sem rede. Confere, nos arquivos de verdade:
//  - FILAS, PASTAS E REGRAS, CONFIGURAR, ADMINISTRAÇÃO (e o seletor de leitores, que só a
//    administração usava): os componentes foram apagados e ninguém mais os chama;
//  - RASCUNHOS DO DAVINCI e MEUS ENVIOS: os botões e as telas saíram do editor (as rotas e os
//    registros ficam: o envio do Atendimento usa);
//  - a aba E-mail sem contadores e sem as propriedades das Filas; a contagem segue só para a barra
//    de lojas da Caixa (`?por_loja=true`);
//  - a caixa de e-mail só de administrador também no servidor (services/atendimento/acesso.py);
//  - o que FICA: as categorias (rotas de pastas e regras), a ponte (ligada pelo dado de cada caixa,
//    sem reescrever), o vínculo automático, a Lixeira desta caixa.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

const web = (rel) => fs.readFileSync(path.resolve(__dirname, '..', rel), 'utf8')
const api = (rel) => fs.readFileSync(path.resolve(__dirname, '../../api/app', rel), 'utf8')
const semComentarios = (s) => s.replace(/<!--[\s\S]*?-->/g, '').split('\n').filter((l) => !l.trim().startsWith('//')).join('\n')
function arquivos(dir) {
  const saida = []
  for (const e of fs.readdirSync(path.resolve(__dirname, '..', dir), { withFileTypes: true })) {
    const rel = `${dir}/${e.name}`
    if (e.isDirectory()) saida.push(...arquivos(rel))
    else if (/\.(vue|ts)$/.test(e.name)) saida.push(rel)
  }
  return saida
}

// ------------------------------------------------ as telas apagadas de vez
const APAGADAS = ['AtendimentoMailFilas', 'AtendimentoMailInformativos', 'AtendimentoMailPastas', 'AtendimentoMailConfigurar', 'AtendimentoMailUsuarios', 'AtendimentoMailLeitores']
for (const nome of APAGADAS) {
  assert.equal(fs.existsSync(path.resolve(__dirname, `../components/${nome}.vue`)), false, `${nome}.vue apagado`)
}
const fontes = ['components', 'pages', 'composables', 'lib', 'layouts', 'middleware'].filter((d) => fs.existsSync(path.resolve(__dirname, '..', d))).flatMap(arquivos)
for (const rel of fontes) {
  const codigo = semComentarios(web(rel))
  for (const nome of APAGADAS) assert.ok(!new RegExp(`\\b(Lazy)?${nome}\\b`).test(codigo), `${rel} ainda usa ${nome}`)
}

// ------------------------------------------------ a aba E-mail: só as caixas
{
  const mail = web('components/AtendimentoMail.vue')
  assert.match(mail, /const props = defineProps<\{ isAdmin: boolean; canOperate\?: boolean; paused\?: boolean \}>\(\)/, 'sem as propriedades das Filas')
  assert.match(mail, /const emit = defineEmits<\{ \(e: 'openConversation', id: string\): void \}>\(\)/)
  const codigo = semComentarios(mail)
  for (const saiu of ['section.value', 'section ===', 'type Section', 'chooseSection', 'rememberedSection', 'createMailbox', 'Cadastrar caixa', 'configuring', 'changedAdministration', 'conversationCounts', 'canReadQueues', '/api/atendimento/email/admin']) {
    assert.ok(!codigo.includes(saiu), `AtendimentoMail.vue: saiu ${saiu}`)
  }
  assert.match(codigo, /<AtendimentoMailLixeira v-if="canManageMessages"/, 'a Lixeira desta caixa fica')
  assert.match(mail, /notice\.value = 'Mensagem registrada para envio pelo Mac\./, 'enviada, a aba avisa (sem Meus envios)')
}

// ------------------------------------------------ Rascunhos do DaVinci e Meus envios
{
  const composer = semComentarios(web('components/AtendimentoMailComposer.vue'))
  for (const saiu of ['Rascunhos do DaVinci', 'Meus envios', 'Salvar rascunho', 'showList', 'restore(', 'saveDraft', 'removeDraft', 'resolveOutgoing', '/drafts', '/outbox', 'semBarra']) {
    assert.ok(!composer.includes(saiu), `editor: saiu ${saiu}`)
  }
  assert.match(composer, /defineExpose\(\{ open, composeAllowed \}\)/, 'a Nova mensagem da linha do filtro abre o editor')
  // As rotas e os registros ficam (o envio do Atendimento usa).
  const central = api('routers/mail.py')
  for (const rota of ['"/mailboxes/{mailbox_id}/drafts"', '"/mailboxes/{mailbox_id}/outbox"']) assert.ok(central.includes(rota), `rota fica: ${rota}`)
}

// ------------------------------------------------ a página: sem contadores da aba
{
  const pagina = web('pages/atendimento.vue')
  assert.doesNotMatch(pagina, /'\/api\/atendimento\/email\/contagens'\)/, 'a contagem sem por_loja (o número da aba) saiu')
  assert.match(pagina, /if \(!querPorLoja\.value\) return\n[\s\S]{0,160}\/api\/atendimento\/email\/contagens\?por_loja=true/, 'só a barra de lojas da Caixa pergunta')
  assert.doesNotMatch(pagina, /useCan\('atendimento_email_(aba|leitura|operacao)'/)
  assert.doesNotMatch(pagina, /emailSecao|emailEsperando|leFilasEmail|podeExcluirNasFilasEmail|emailContagensProntas/)
  assert.match(pagina, /<LazyAtendimentoMail\s+v-show="!emailConversa"\s+:is-admin="isAdmin"\s+:can-operate="mexe && ehAdmin"\s+:paused="!!emailConversa"\s+@open-conversation="abrirConversaDoEmail"\s+\/>/)
  assert.match(pagina, /:can-edit="ehAdmin && canResponder"/, 'a conversa de e-mail na aba: só admin edita')
  assert.match(pagina, /import type \{ ContagensDeConversa \} from '~\/components\/AtendimentoLojas\.vue'/)
  assert.match(web('components/AtendimentoLojas.vue'), /export type ContagensDeConversa = /)
}

// ------------------------------------------------ o servidor: só administrador
{
  const acesso = api('services/atendimento/acesso.py')
  for (const fn of ['ve_caixa_email', 've_aba_email']) {
    assert.match(acesso, new RegExp(`def ${fn}\\(user: User\\) -> bool:\\n    """[^"]*"""\\n    return user\\.role == UserRole\\.ADMIN\\n`), `${fn}: só admin`)
  }
  assert.match(acesso, /def opera_caixa_email\(user: User, \*, excluir: bool = False\) -> bool:\n    """[^"]*"""\n    return user\.status == UserStatus\.ACTIVE and user\.role == UserRole\.ADMIN\n/)
  assert.match(acesso, /def so_le_filas_email\(user: User\) -> bool:\n    """[\s\S]*?"""\n    return False/)
  assert.match(acesso, /def le_filas_email\(user: User\) -> bool:\n    """[^"]*"""\n    return pode_mexer\(user\)\n/)
  assert.doesNotMatch(acesso, /_leitura_email_concedida/, 'as concessões da aba não abrem mais nada')
}

// ------------------------------------------------ o que fica
{
  const rotas = api('routers/atendimento_email.py')
  for (const rota of ['@router.get("/pastas")', '@router.patch("/pastas/{pasta_id}")', '@router.get("/regras")', '@router.put("/regras")']) {
    assert.ok(rotas.includes(rota), `categorias: ${rota} fica (Uranyx/Charlots como "Site")`)
  }
  assert.match(api('services/mail_atendimento/ponte.py'), /if not cfg\.ponte_ligada/, 'a ponte segue pelo dado de cada caixa (as duas ligadas)')
}

console.log('ok — atendimento-mail-m733: Filas, Pastas e regras, Configurar, Administração, Rascunhos e Meus envios apagados de vez; aba sem contadores; caixa só de admin no servidor; categorias, ponte e Lixeira ficam')
