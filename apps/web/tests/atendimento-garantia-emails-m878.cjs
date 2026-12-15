// node tests/atendimento-garantia-emails-m878.cjs — M-878 (14/12/2026): os e-mails trocados com o
// cliente na aba Garantia do Atendimento (GET /api/garantias/sac/{id}/emails, M-877). A setinha da
// tabela saiu com as 3 colunas (M-903, 15/12/2026): os e-mails ficam na coluna do meio. Aqui, o
// que as duas usam: a rota, as chaves do e-mail (as mesmas do schema), as frases e as funções puras.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { parse } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText
function sfc(rel) {
  const filename = path.resolve(__dirname, rel)
  const fonte = fs.readFileSync(filename, 'utf8')
  const { descriptor, errors } = parse(fonte, { filename })
  assert.deepEqual(errors, [], rel)
  return { descriptor, fonte, filename }
}
const cache = new Map()
function requerer(nome) {
  if (!nome.startsWith('~/')) return require(nome)
  if (nome.endsWith('.css')) return {}
  if (!cache.has(nome)) {
    const rel = nome.slice(2)
    const mod = { exports: {} }
    const fonte = rel.endsWith('.vue') ? sfc(`../${rel}`).descriptor.script.content : fs.readFileSync(path.resolve(__dirname, `../${rel}.ts`), 'utf8')
    new Function('require', 'module', 'exports', transpile(fonte))(requerer, mod, mod.exports)
    cache.set(nome, mod.exports)
  }
  return cache.get(nome)
}
const api = (rel) => fs.readFileSync(path.resolve(__dirname, '../../api/app', rel), 'utf8')
const trecho = (html, re) => {
  const m = re.exec(html)
  assert.ok(m, String(re))
  return m[0]
}

const tela = sfc('../components/AtendimentoAbaGarantia.vue')
const G = requerer('~/components/AtendimentoAbaGarantia.vue')

// ------------------------------------------------ o contrato com o backend
{
  const py = api('routers/garantias.py')
  assert.match(py, /@router\.get\("\/sac\/\{sac_id\}\/emails", response_model=GarantiaEmailsOut\)/)
  assert.match(py, /_erro\(403, "sem_acesso_emails"\)/)
  assert.match(py, /_erro\(404, "email_nao_encontrado"\)/)
  assert.ok(requerer('~/lib/garantias').ERROS.email_nao_encontrado, 'o e-mail que não abre tem frase (M-899)')
  assert.equal(G.rotaDosEmails(10), '/api/garantias/sac/10/emails')
  const bloco = trecho(api('schemas/garantia.py'), /class GarantiaEmailOut\(BaseModel\):[\s\S]*?\n\n\nclass GarantiaEmailsOut\(BaseModel\):\n    itens: list\[GarantiaEmailOut\]/)
  const doServidor = [...bloco.split('class GarantiaEmailsOut')[0].matchAll(/\n    ([a-z_]+): /g)].map((m) => m[1]).filter((c) => c !== 'model_config')
  const daTela = [...trecho(tela.fonte, /export type EmailTrocado = \{[\s\S]*?\n\}/).matchAll(/\n  ([a-z_]+): /g)].map((m) => m[1])
  assert.deepEqual(daTela, doServidor, 'a tela lê as chaves que a rota manda')
  assert.equal(requerer('~/lib/garantias').ERROS.sem_acesso_emails, G.SEM_ACESSO_EMAILS)
}

// ------------------------------------------------ as funções puras
{
  assert.deepEqual([...G.COLUNAS_EMAILS], ['Data', 'Sentido', 'De', 'Assunto', 'Pasta'])
  assert.equal(G.sentido('sent'), 'Enviado')
  assert.equal(G.sentido('inbound'), 'Recebido')
  assert.equal(G.dataHora('2026-12-14T17:16:00Z'), '14/12/2026 14:16', 'horário de Brasília')
  assert.equal(G.dataHora('2026-12-10T09:07:00+00:00'), '10/12/2026 06:07')
  assert.equal(G.dataHora(null), '—')
  assert.equal(G.SEM_EMAILS, 'Nenhum e-mail com este cliente')
  assert.equal(G.CARREGANDO_EMAILS, 'Carregando…')
  assert.equal(G.SEM_ACESSO_EMAILS, 'Sem acesso aos e-mails deste formulário')
}

console.log('atendimento-garantia-emails-m878: ok')
