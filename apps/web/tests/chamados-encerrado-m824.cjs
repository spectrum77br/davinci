// Run from apps/web: node tests/chamados-encerrado-m824.cjs
// M-824 (12/12/2026, dono pelo Harry): o estado do CHAMADO fechado de vez (resolvido=True) aparece
// como "Encerrado" — e não "Concluído"/"Resolvido" — na Devoluções, na janela do chamado, na
// Devoluções antiga, na Logística, no Flex e nos Pedidos (a tela nova e a de Estoque). Só rótulos: a
// API, os códigos ('resolvido', 'concluido', chamado_concluido, chamado_resolvido_na_aba) e o
// valor 'resolvido' do Layout › Chamado não mudam. O 'Resolvido' da SITUAÇÃO do pedido fica.
// Roda as funções de verdade de cada tela (tiradas do próprio arquivo) com chamados inventados.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')

const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')
const semComentarios = (f) => f.replace(/<!--[\s\S]*?-->/g, '').replace(/^\s*\/\/.*$/gm, '')
const js = (fonte) => ts.transpileModule(fonte, { compilerOptions: { target: ts.ScriptTarget.ES2022 } }).outputText
// Tira do .vue/.ts a declaração (função ou const) com esse nome.
function declaracao(fonte, nome) {
  const src = ts.createSourceFile('x.ts', fonte, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)
  const st = src.statements.find((s) => (ts.isFunctionDeclaration(s) && s.name?.text === nome)
    || (ts.isVariableStatement(s) && s.declarationList.declarations[0].name.getText(src) === nome))
  assert.ok(st, `${nome} existe`)
  return js(st.getText(src))
}
const scriptDe = (vue) => /<script setup lang="ts">([\s\S]*?)<\/script>/.exec(vue)[1]

// ---------------------------------------------------------------- 1) Devoluções
{
  const f = ler('../pages/devolucoes.vue')
  assert.match(f, /i\.chamado \? \(i\.tem_chamado_aberto \? 'Aberto' : 'Encerrado'\) : ''/, 'Excel: Encerrado')
  assert.match(f, /\{\{ i\.tem_chamado_aberto \? 'Aberto' : 'Encerrado' \}\}<\/span>/, 'coluna Chamado: Encerrado')
  assert.match(f, /title="O que os chamados encerrados ganharam">Recebido</)
  assert.match(f, /'· ainda aberto' : '· encerrado'/)
  assert.match(f, /sem chamado encerrado com valor\./)
  assert.match(f, /Recebido = o valor gravado ao encerrar o chamado, quando é lucro\. Chamado encerrado com prejuízo conta R\$ 0,00 aqui/)
  assert.doesNotMatch(semComentarios(f), /Concluído|concluído|concluídos|ao concluir/, 'nada de "Concluído" de chamado')
  // NÃO mexer: o Resolvida da devolução e o bloco Resolver
  assert.match(f, /Resolvida/)
}

// ---------------------------------------------------------------- 2) a janela do chamado (DevolucaoChamado)
{
  const f = ler('../components/DevolucaoChamado.vue')
  const s = scriptDe(f)
  const ABA = new Function(`${declaracao(s, 'ABA_CHAMADOS')}; return ABA_CHAMADOS`)()
  assert.equal(ABA.concluido, 'Encerrado')
  assert.equal(ABA.encerrado, 'Encerrado')
  assert.match(s, /if \(j\.resolvido\) return \{ texto: 'Encerrado', cor: CINZA, dica: 'Chamado encerrado na aba Chamados' \}/)
  assert.match(s, /chamado_concluido: 'O chamado já foi encerrado de vez: reabra na aba Chamados pra instruir a IA\.'/)
  assert.doesNotMatch(semComentarios(f), /Concluído|concluído/)
}

// ---------------------------------------------------------------- 3) Devoluções antiga
{
  const f = ler('../pages/devolucoes-antigo.vue')
  assert.match(f, /'O motivo não pede mais chamado, então o chamado da devolução ficou Encerrado na aba Chamados\.'/)
  assert.match(f, /'O chamado antigo ficou Encerrado na aba Chamados e um novo foi aberto com o motivo novo\.'/)
  assert.doesNotMatch(f, /conclua pela aba Chamados/)
}

// ---------------------------------------------------------------- 4) Logística
{
  const f = ler('../pages/logistica.vue')
  const s = scriptDe(f)
  const { situacaoChamado, COR } = new Function('temChamadoAberto',
    `${declaracao(s, 'situacaoChamado')}; ${declaracao(s, 'COR_SITUACAO_CHAMADO')}; return { situacaoChamado, COR: COR_SITUACAO_CHAMADO }`,
  )((c) => c.aberto)
  assert.equal(situacaoChamado({ aberto: true, chamado_aba: { resolvido: false } }), 'Aberto')
  assert.equal(situacaoChamado({ aberto: false, chamado_aba: { resolvido: true } }), 'Encerrado')
  assert.equal(situacaoChamado({ aberto: false, chamado_aba: null }), null)
  assert.deepEqual(Object.keys(COR), ['Aberto', 'Encerrado'], 'a cor segue o rótulo novo')
  assert.match(s, /chamado_resolvido_na_aba: 'O chamado deste pedido foi encerrado na aba Chamados sem protocolo — nada a abrir\.'/)
  assert.doesNotMatch(semComentarios(f), /'Concluído'|Concluído:/)
  // NÃO mexer: o 'Resolvido' da situação do pedido
  assert.match(f, /Resolvido/)
}

// ---------------------------------------------------------------- 5) Flex
{
  const f = ler('../../api/app/erp_local/static/flex-pedidos.js')
  const linha = /const fpSituacaoChamado=.*$/m.exec(f)[0]
  const fpSituacaoChamado = new Function('fpChamadoAberto', `${linha}; return fpSituacaoChamado`)((c) => c.aberto)
  assert.equal(fpSituacaoChamado({ aberto: true }), 'Aberto')
  assert.equal(fpSituacaoChamado({ aberto: false, chamado_aba: { resolvido: true } }), 'Encerrado')
  assert.equal(fpSituacaoChamado({ aberto: false, chamado_aba: null }), null)
  assert.doesNotMatch(f, /Concluído/)
  const acoes = ler('../../api/app/erp_local/static/flex-pedidos-acoes.js')
  assert.match(acoes, /chamado_resolvido_na_aba:'O chamado deste pedido foi encerrado na aba Chamados sem protocolo — nada a abrir\.'/)
}

// ---------------------------------------------------------------- 6) Pedidos (ERP) e o Estoque da tela
{
  const p2 = ler('../../api/app/erp_local/static/pedidos2.js')
  assert.match(p2, /if\(key==='chamado'\)return \[\['aberto','Aberto'\],\['resolvido','Encerrado'\],\['sem','Sem chamado'\]\];/, "o valor 'resolvido' fica; o rótulo é Encerrado")
  assert.match(p2, /estado=v\.estado==='aberto'\?'Aberto':'Encerrado'/, 'Excel')
  assert.match(p2, /const word=ch\.estado==='aberto'\?'Aberto':'Encerrado';/, 'célula')
  const paineis = ler('../../api/app/erp_local/static/pedidos2-paineis.js')
  assert.match(paineis, /pvCampo\('Estado',ch\.resolvido\?'Encerrado':'Aberto'\)/)
  assert.doesNotMatch(paineis, /pvCampo\('Estado',ch\.resolvido\?'Resolvido'/)

  const est = scriptDe(ler('../components/PedidosEstoque.vue'))
  const chamado = new Function(`${declaracao(est, 'chamado')}; return chamado`)()
  assert.equal(chamado({ resolvido: true, chamado: '123' }), 'Encerrado')
  assert.equal(chamado({ resolvido: false, chamado: '123' }), 'Nº 123')

  const ce = scriptDe(ler('../pages/controle-estoque.vue'))
  const rotulo = new Function(`${declaracao(ce, 'chamadoAtrasoLabel')}; return chamadoAtrasoLabel`)()
  assert.equal(rotulo({ resolvido: true, chamado: '9' }), 'encerrado')
  assert.equal(rotulo({ resolvido: false, chamado: '9' }), 'nº 9')
}

console.log('chamados-encerrado-m824: ok — Devoluções, janela do chamado, Devoluções antiga, Logística, Flex e Pedidos mostram "Encerrado" no chamado fechado (códigos iguais)')
