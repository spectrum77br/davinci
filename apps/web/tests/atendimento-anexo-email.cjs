// node tests/atendimento-anexo-email.cjs — PDF (e foto) na resposta de e-mail da
// conversa da PONTE (02/12/2026). O Eduardo: "nos e-mails, o atendimento tem que
// deixar anexar arquivo PDF" (a equipe: "não consigo anexar arquivos pdf no
// e-mail" — a etiqueta de postagem da devolução). O "Anexar" e o "NF" da
// conversa de e-mail mandam o arquivo NO MESMO e-mail da resposta (POST /foto,
// que no servidor vira o job da fila da Central com `attachments`). A tela:
//  - manda qual e-mail responder (`mail_message_id`) e o "enviar mesmo assim" do
//    "não responder" (`confirmar_nao_responde`), como o texto (`extrasDoEmail`);
//  - pergunta nas travas confirmáveis do e-mail e reenvia confirmando;
//  - o texto que vai junto é o CORPO do e-mail: várias linhas (textarea), só no e-mail;
//  - as travas do anexo no e-mail são as do texto (`bloqueioEnvio`), e a
//    confirmável não trava o botão;
//  - o "tentar de novo" não reenvia só o texto de um PDF que falhou;
//  - o servidor: a conversa da ponte aceita PDF como ARQUIVO, com texto, tudo num
//    e-mail; o responder põe os arquivos no job (o formato do compositor).
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { parse, compileTemplate } = require('vue/compiler-sfc')

function sfc(rel) {
  const filename = path.resolve(__dirname, rel)
  const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
  assert.deepEqual(errors, [], rel)
  const compiled = compileTemplate({ source: descriptor.template.content, filename, id: path.basename(rel), compilerOptions: { isTS: true } })
  assert.deepEqual(compiled.errors, [], `${rel}: template compila`)
  return descriptor
}
function trecho(src, ini, fim) {
  const a = src.indexOf(ini)
  const b = src.indexOf(fim, a + 1)
  assert.ok(a >= 0 && b > a, `trecho ${ini} … ${fim}`)
  return src.slice(a, b)
}
const api = (rel) => fs.readFileSync(path.resolve(__dirname, '../../api/app', rel), 'utf8')

const conversa = sfc('../components/AtendimentoConversa.vue')
const cs = conversa.scriptSetup.content
const tela = conversa.template.content

// 1. O POST do anexo leva o e-mail escolhido e o "enviar mesmo assim".
const postar = trecho(cs, 'async function postarAnexos(', 'async function enviarFoto(')
assert.match(postar, /confirmarNaoResponde = false\)/, 'postarAnexos recebe o "enviar mesmo assim"')
assert.match(postar, /extrasDoEmail\(confirmarNaoResponde\)/, 'os extras do e-mail, como no texto')
assert.match(postar, /fd\.append\('mail_message_id', extras\.mail_message_id\)/)
assert.match(postar, /fd\.append\('confirmar_nao_responde', 'true'\)/)

// 2. A trava confirmável do e-mail pergunta e reenvia confirmando.
const envio = trecho(cs, 'async function enviarFoto(', '// ─── "tentar de novo"')
assert.match(envio, /ehEmail\.value && CODIGOS_CONFIRMAVEIS\.has\(r\.code\)/)
assert.match(envio, /postarAnexos\(id, lote, legendaDoLote, vista, confirmar, true\)/)

// A fila do Tuta confirma que o anexo ficou salvo. Só o recibo confirma o envio.
assert.match(envio, /emailNaFila = r\.mensagem\?\.status === 'enviando' && r\.mensagem\.email\?\.tipo === 'resposta'/)
assert.match(envio, /if \(emailNaFila\) toasts\.info\(AVISO_EMAIL_NA_FILA\.titulo, AVISO_EMAIL_NA_FILA\.texto\)\s+else if \(saiu\) toasts\.success/)

// 3. O texto do e-mail com anexo: textarea só no e-mail; o input de sempre fora dele.
assert.match(tela, /<textarea\s+v-if="envioFoto\?\.legenda_permitida && ehEmail"[\s\S]*?data-legenda-email/)
assert.match(tela, /<input\s+v-else-if="envioFoto\?\.legenda_permitida"\s+v-model="legendaFoto"/)
assert.match(tela, /vão todos no mesmo e-mail, junto do texto abaixo/)

// 4. As travas do anexo no e-mail são as do texto; a confirmável não trava o botão.
const motivo = trecho(cs, 'const motivoSemFoto = computed(', 'const fotoInput')
assert.match(motivo, /if \(ehEmail\.value\) \{\s+if \(bloqueioEnvio\.value\) return bloqueioEnvio\.value\s+if \(ef\.pode \|\| CODIGOS_CONFIRMAVEIS\.has\(ef\.codigo \|\| ''\)\) return ''/)

// 5. O "tentar de novo" não manda só o texto do PDF que falhou.
const tentar = trecho(cs, 'function podeTentarDeNovo(', '// Com mensagem na fila')
assert.match(tentar, /m\.tipo === 'arquivo'\) return false/)

// 6. O servidor: a conversa da ponte aceita o PDF como arquivo, com texto, num e-mail.
const foto = api('services/atendimento/foto.py')
assert.match(trecho(foto, 'def motivo_sem_foto(', 'def aceita_pdf('), /if e_email_da_ponte\(conversa\):\s+# [^\n]*\n\s+return None/)
assert.match(trecho(foto, 'def aceita_pdf(', 'def como_vai_o_pdf('), /or e_email_da_ponte\(conversa\)/)
assert.match(trecho(foto, 'def legenda_obrigatoria(', 'def legenda_permitida('), /e_email_da_ponte\(/)
assert.match(trecho(foto, 'def numa_mensagem(', 'def max_anexos('), /e_email_da_ponte\(/)
const enviar = api('services/atendimento/enviar.py')
assert.match(trecho(enviar, 'async def enviar_foto(', 'async def enviar_nf_automatica('), /if e_conversa_da_ponte\(conversa\):[\s\S]*?responder\.enfileirar_resposta\([\s\S]*?anexos=/)
const responder = api('services/mail_atendimento/responder.py')
assert.match(trecho(responder, 'async def enfileirar_resposta(', 'def fila_viva_existe('), /attachments=\[[\s\S]*?"content_type": f\.mime,[\s\S]*?base64\.b64encode\(f\.conteudo\)/)
const central = api('services/mail_central.py')
assert.match(trecho(central, 'async def queue_reply(', 'def outbox_view('), /if attachments:\s+payload\["attachments"\]/)

console.log('atendimento-anexo-email: ok')
