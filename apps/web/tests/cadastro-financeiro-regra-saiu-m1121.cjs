// Run from apps/web: node tests/cadastro-financeiro-regra-saiu-m1121.cjs
// M-1121 (Prévia 204, 19/12/2026, pedido do dono: "Vamos excluir essa tabela de regras. Vai ficar muito
// genérico."): sai a aba Cadastros › Financeiro › Regra de lançamento. O que este teste trava:
//   1. a terceira fileira do Financeiro sem a aba (Conta financeira | Contas | Parceiro), em nenhum lugar do menu;
//      o grupo de acesso "Financeiro" sem ela; o clique em Cadastros › Financeiro continua no Parceiro;
//   2. o endereço antigo (favorito, link) leva a Cadastros › Financeiro (a subaba Parceiro), sem página de erro,
//      com ou sem maiúsculas e barra no fim; os outros endereços ficam;
//   3. a página e as rotas saíram: nenhuma tela chama /api/financeiro/juncoes; o servidor não inclui o roteador;
//   4. a janela da DUIMP sem a linha da Categoria e sem ler parceiro da prévia (a montagem de verdade está em
//      importacao-duimp-m1109.cjs); a janela Financeiro do ERP (Devolução, Manutenção, Conferência) com o
//      "Salvar regra" de antes (erp_local_tests/financeiro-lancar-m866.cjs).
// Só leitura de arquivos e módulos; nenhuma rede.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { ler, transpile, nav } = require('./topo-cadastros.cjs')

const WEB = path.resolve(__dirname, '..')
const ANTIGO = '/cadastros/financeiro-regra-lancamento'
const semComentario = (s) => s.replace(/\/\*[\s\S]*?\*\//g, '').replace(/<!--[\s\S]*?-->/g, '').replace(/(^|[^:'"`])\/\/.*$/gm, '$1')
const ADMIN = { role: 'admin', status: 'active', permissions: {} }

// ─────────────── 1. a aba saiu
{
  const fin = nav.TABS_CADASTROS_GRUPO.find((g) => g.label === 'Financeiro')
  assert.deepEqual(fin.abas.map((t) => t.label), ['Conta financeira', 'Contas', 'Parceiro'])
  const todas = (abas) => abas.flatMap((t) => [t, ...todas(t.abas ?? [])])
  const menu = todas([...nav.TABS_CADASTROS, ...nav.TABS_CADASTROS_GRUPO])
  assert.ok(!menu.some((t) => t.label === 'Regra de lançamento' || t.to === ANTIGO), 'em nenhum lugar do menu')
  assert.deepEqual(nav.tabRoutes(fin).filter((r) => r.includes('regra')), [])
  assert.equal(nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, ADMIN).find((g) => g.label === 'Financeiro').to, '/cadastros/financeiro-parceiro', 'o clique em Financeiro abre no Parceiro')
  const acesso = ler('lib/acessoGrupos.ts')
  assert.match(acesso, /\{ nome: 'Financeiro', soAdmin: true, inclui: 'Conta financeira › Banco, Conta financeira › Categoria, Conta financeira › Conta financeira, Contas › Categoria, Contas › Grupo, Contas › Tipo, Parceiro › Categoria, Parceiro › Parceiro' \}/)
  assert.doesNotMatch(semComentario(acesso), /Regra de lançamento/)
  assert.doesNotMatch(semComentario(ler('lib/navGroups.ts')), /Regra de lançamento|regra-lancamento/)
}

// ─────────────── 2. o endereço antigo leva a Cadastros › Financeiro
{
  const mw = transpile(ler('middleware/financeiro-parceiro.global.ts'))
  const m = { exports: {} }
  new Function('module', 'exports', 'defineNuxtRouteMiddleware', 'navigateTo', mw)(m, m.exports, (f) => f, (para, opcoes) => ({ para, opcoes }))
  const ir = m.exports.default
  for (const de of [ANTIGO, `${ANTIGO}/`, '/Cadastros/Financeiro-Regra-Lancamento', `${ANTIGO}//`]) {
    assert.deepEqual(ir({ path: de }), { para: '/cadastros/financeiro-parceiro', opcoes: { replace: true } }, de)
  }
  // Os de antes continuam (M-1103) e os outros ficam onde estão.
  assert.deepEqual(ir({ path: '/cadastros/financeiro-cliente' }), { para: '/cadastros/financeiro-parceiro', opcoes: { replace: true } })
  for (const fica of ['/cadastros/financeiro-parceiro', '/cadastros/financeiro-categoria', '/cadastros/financeiro-regra', '/cadastros/financeiro-regra-lancamento-x', '/api/financeiro/juncoes', '/']) {
    assert.equal(ir({ path: fica }), undefined, fica)
  }
}

// ─────────────── 3. a página e as rotas saíram
{
  assert.ok(!fs.existsSync(path.join(WEB, 'pages/cadastro-financeiro-regra-lancamento.vue')), 'a página saiu')
  const fontes = []
  ;(function varrer(dir) {
    for (const f of fs.readdirSync(dir, { withFileTypes: true })) {
      const p = path.join(dir, f.name)
      if (f.isDirectory()) varrer(p)
      else if (/\.(vue|ts)$/.test(f.name)) fontes.push(p)
    }
  })(WEB + '/pages')
  for (const d of ['components', 'composables', 'lib', 'stores', 'middleware', 'layouts', 'plugins', 'utils']) {
    if (fs.existsSync(path.join(WEB, d))) (function varrer(dir) {
      for (const f of fs.readdirSync(dir, { withFileTypes: true })) {
        const p = path.join(dir, f.name)
        if (f.isDirectory()) varrer(p)
        else if (/\.(vue|ts)$/.test(f.name)) fontes.push(p)
      }
    })(path.join(WEB, d))
  }
  for (const f of fontes) {
    const s = semComentario(fs.readFileSync(f, 'utf8'))
    assert.doesNotMatch(s, /\/api\/financeiro\/juncoes/, path.relative(WEB, f))
    if (!f.endsWith('financeiro-parceiro.global.ts')) assert.doesNotMatch(s, /financeiro-regra-lancamento/, path.relative(WEB, f))
  }
  const main = ler('../api/app/main.py')
  assert.doesNotMatch(main.replace(/#.*$/gm, ''), /financeiro_juncoes/)
  assert.ok(!fs.existsSync(path.join(WEB, '../api/app/routers/financeiro_juncoes.py')), 'o roteador saiu')
  // A tabela fica (a regra do valor da Devolução, da Manutenção e da Conferência).
  assert.ok(fs.existsSync(path.join(WEB, '../api/app/models/financeiro_juncoes.py')))
  assert.ok(fs.existsSync(path.join(WEB, '../api/alembic/versions/0713_financeiro_juncoes_esvaziar.py')))
}

// ─────────────── 4. a janela da DUIMP e a janela Financeiro do ERP
{
  const duimp = semComentario(ler('components/ImportacaoLotePagamento.vue'))
  assert.doesNotMatch(duimp, /data-resumo="categoria"|Categoria|previaDuimp\.value\??\.parceiro/)
  assert.match(duimp, /data-resumo="empresa"/)
  const tipos = ler('lib/importacaoLote.ts').split('export type PreviaDuimp')[1].split('}')[0]
  assert.doesNotMatch(tipos, /parceiro|categoria/)
  const erp = ler('../api/app/erp_local/static/financeiro-lancar.js')
  assert.match(erp, /data-fin-lancar-salvar disabled>Salvar regra</)
  assert.match(erp, /FIN_LANCAR_REGRAS='\/api\/financeiro\/regras'/)
  assert.doesNotMatch(erp, /financeiro\/juncoes/)
}

console.log('cadastro-financeiro-regra-saiu-m1121: aba fora, endereço antigo, página e rotas fora, DUIMP e ERP ok')
