// Run from apps/web: node tests/lojas-equipe.cjs
// Equipe da loja (03/11/2026): o rótulo real da página de Contas, as opções do select e o aviso antes
// de trocar (trocar a equipe troca quem vê a loja). M-922 (15/12/2026): a lista vem de Cadastros ›
// Venda › Equipe (GET /api/equipes), pela lib/equipes.ts; a reserva é a das 3 de hoje.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { parse } = require('vue/compiler-sfc')

const filename = path.resolve(__dirname, '../pages/store-info.vue')
const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
assert.deepEqual(errors, [])
const script = descriptor.scriptSetup.content
const source = ts.createSourceFile(filename, script, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)
const rotulo = source.statements.find((s) => ts.isFunctionDeclaration(s) && s.name?.text === 'rotuloEquipeLoja')
assert.ok(rotulo, 'rotuloEquipeLoja exists')
const transpilar = (codigo) => {
  const r = ts.transpileModule(codigo, {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS }, reportDiagnostics: true,
  })
  assert.deepEqual(r.diagnostics, [])
  return r.outputText
}

// ─────────────── M-922: lib/equipes.ts de verdade
const lib = {}
new Function('exports', transpilar(fs.readFileSync(path.resolve(__dirname, '../lib/equipes.ts'), 'utf8')))(lib)
const { EQUIPES_RESERVA, equipesDaApi, equipePeloCodigo, nomePeloNumero } = lib
assert.deepEqual(EQUIPES_RESERVA.map((e) => [e.id, e.numero, e.nome]), [[101, 1, 'Equipe 1'], [102, 2, 'Equipe 2'], [103, 3, 'Equipe 3']])
{
  const lida = equipesDaApi([
    { id: 110, numero: 10, nome: 'Equipe 10' }, { id: 104, numero: 4, nome: ' Vendas Norte ' },
    { id: 102, numero: 2, nome: 'equipe 2', extra: true }, { id: 101, numero: 1, nome: 'Equipe 1' },
    // Os que não servem: sem nome, número em texto, zero, negativo, quebrado, vazio e nulo.
    { id: 105, numero: 5, nome: '  ' }, { id: 106, numero: '6', nome: 'X' }, { id: 0, numero: 7, nome: 'X' },
    { id: 108, numero: -8, nome: 'X' }, { id: 109.5, numero: 9, nome: 'X' }, { numero: 9, nome: 'X' }, null, 'Equipe 3',
  ])
  assert.deepEqual(lida, [
    { id: 101, numero: 1, nome: 'Equipe 1' }, { id: 102, numero: 2, nome: 'equipe 2' },
    { id: 110, numero: 10, nome: 'Equipe 10' }, { id: 104, numero: 4, nome: 'Vendas Norte' },
  ], 'A–Z com o número pelo valor ("Equipe 10" depois de "Equipe 2"), sem os ruins')
  for (const ruim of [null, undefined, {}, { id: 1, numero: 1, nome: 'X' }, 'Equipe 1', [], [{ id: 1 }], [null]]) {
    assert.equal(equipesDaApi(ruim), null, `${JSON.stringify(ruim)}: quem chama fica com a lista de antes`)
  }
  assert.equal(nomePeloNumero(lida, 4), 'Vendas Norte')
  assert.equal(nomePeloNumero(lida, 7), 'Equipe 7', 'fora da lista (a leitura falhou)')
  assert.equal(nomePeloNumero(lida, null), '—')
  assert.equal(nomePeloNumero(lida, undefined), '—')
  assert.equal(equipePeloCodigo(lida, 104)?.nome, 'Vendas Norte')
  for (const codigo of [4, 201, 10001, null, undefined]) assert.equal(equipePeloCodigo(lida, codigo), null, String(codigo))
}

// O rótulo da página (célula, cartão, Filtrar e aviso) é o Nome do cadastro.
const rotuloCom = (lista) => new Function('equipes', 'nomePeloNumero', `${transpilar(rotulo.getText(source))}\nreturn rotuloEquipeLoja`)({ value: lista }, nomePeloNumero)
const rotuloEquipeLoja = rotuloCom([...EQUIPES_RESERVA])
assert.equal(rotuloEquipeLoja(1), 'Equipe 1')
assert.equal(rotuloEquipeLoja(2), 'Equipe 2')
assert.equal(rotuloEquipeLoja(3), 'Equipe 3')
// M-445 (04/12/2026): sem equipe = "—" (o menu de edição e o aviso da troca seguem "Sem equipe").
assert.equal(rotuloEquipeLoja(null), '—')
assert.equal(rotuloEquipeLoja(undefined), '—')
assert.equal(rotuloCom([{ id: 101, numero: 1, nome: 'Vendas Sul' }])(1), 'Vendas Sul')

const tpl = descriptor.template.content
// As opções saem da lista do cadastro, pelo Nome; nada de "Equipe 1/2" nem lista fixa na página.
assert.match(tpl, /<option value="">Sem equipe<\/option>\s*<option v-for="e in equipes" :key="e\.id" :value="String\(e\.numero\)">\{\{ e\.nome \}\}<\/option>/)
assert.doesNotMatch(tpl + script, /EQUIPES_DA_LOJA|Equipe \{\{|\[1, 2, 3\]/)
// Nome de equipe também não é escrito na tela: vem do cadastro.
assert.doesNotMatch(tpl + script, /Londres|Israel|Marrocos/)
assert.doesNotMatch(tpl, /`Equipe \$\{row\.commercial_team\}`/)
// O cartão do celular e a célula da tabela usam o mesmo rótulo.
assert.equal((tpl.match(/rotuloEquipeLoja\(row\.commercial_team\)/g) || []).length, 2)
// Trocar a equipe pede confirmação e fecha a edição antes (o blur não grava duas vezes).
const inicio = script.indexOf("} else if (field === 'commercial_team') {")
const ramo = script.slice(inicio, script.indexOf("} else if (field === 'password') {", inicio))
assert.ok(inicio > 0 && ramo.length > 0, 'commercial_team branch found')
assert.match(ramo, /cancelEdit\(\)\s*\n\s*if \(!confirm\(aviso\)\) return/)
assert.match(ramo, /row\.commercial_team == null \? 'Sem equipe'/)
assert.match(ramo, /passa a aparecer para a \$\{depois\}/)
// O Atendimento segue a equipe da conta (M-962): o aviso diz que muda junto. O Zap não (M-981): quem
// tem o Zap marcado no grupo vê todos os números.
assert.equal((ramo.match(/O Atendimento \(conversas, e-mails e Garantia\) muda junto\. O Zap não muda: quem tem o Zap marcado no grupo vê todos os números\./g) || []).length, 2)
assert.doesNotMatch(ramo, /Zap do número dela/)
assert.doesNotMatch(ramo, /em todas as telas/)
console.log('lojas-equipe: ok')

// Cadastros › Usuários, a janela da pessoa (M-965, 16/12/2026): as equipes das contas são as do
// cadastro, pelo Nome, sem mapa fixo.
const usuarios = parse(fs.readFileSync(path.resolve(__dirname, '../components/UsuarioEditar.vue'), 'utf8'),
  { filename: 'UsuarioEditar.vue' }).descriptor
assert.doesNotMatch(usuarios.scriptSetup.content, /EQUIPE_DO_VINCULO|101: 1/)
assert.match(usuarios.scriptSetup.content, /equipes\.value\.map\(\(e\) => \(\{ valor: e\.id, rotulo: e\.nome \}\)\)/)
// M-977 (16/12/2026): o select Equipe (a Equipe única, `commercial_team`, da M-923) saiu da janela.
assert.doesNotMatch(usuarios.template.content, /data-campo="equipe"|commercial_team|:value="e\.numero"/)
assert.doesNotMatch(usuarios.scriptSetup.content, /commercial_team|duoke/)
assert.doesNotMatch(fs.readFileSync(path.resolve(__dirname, '../lib/acessoGrupos.ts'), 'utf8'), /EQUIPES|nomeDaEquipe/)
assert.doesNotMatch(usuarios.template.content, /Londres|Israel|Marrocos/)
console.log('usuarios-equipe: ok')
