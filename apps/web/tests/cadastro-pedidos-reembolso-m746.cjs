// Run from apps/web: node tests/cadastro-pedidos-reembolso-m746.cjs
// M-746 (Prévia 142, Parte A, 11/12/2026) criou Cadastros › Pedidos › Reembolso, os tipos de reembolso, só de
// ver. M-832 (Devolução → Pedidos, parte A, 13/12/2026; o dono: "Não existe mais tipo de reembolso. A situação
// gera um reembolso.") TIROU a aba. Trava o que fica:
//  - a aba Reembolso não aparece no grupo Pedidos (Serviços | Situação | Transições, abre em Serviços);
//  - a página antiga é só um redirecionamento (definePageMeta com redirect) de /cadastros/pedidos-reembolso
//    para /cadastros/pedidos-servicos: sem tela, sem chamada à API;
//  - o vue-router de verdade leva o endereço antigo ao novo;
//  - NÃO saem: o GET /api/reembolso-tipos (só leitura, com a permissão das vizinhas), a tabela
//    `reembolso_tipos` (reembolsos.tipo_id aponta para ela) e o nome antigo no Histórico.
// A tela nova tem o seu teste: tests/cadastro-pedidos-servicos-m832.cjs. Só dados FALSOS; nenhuma rede.
const assert = require('node:assert/strict')
const { parse } = require('vue/compiler-sfc')
const { nav, ler } = require('./topo-cadastros.cjs')

const fonte = ler('pages/cadastro-pedidos-reembolso.vue')
const { descriptor, errors } = parse(fonte, { filename: 'cadastro-pedidos-reembolso.vue' })
assert.deepEqual(errors, [])
const codigo = descriptor.scriptSetup.content.replace(/\/\/.*$/gm, '')

;(async () => {
  // ─────────────── a aba saiu
  {
    const pedidos = nav.TABS_CADASTROS_GRUPO.find((g) => g.label === 'Pedidos')
    assert.deepEqual(pedidos.abas.map((t) => t.label), ['Serviços', 'Situação', 'Transições'])
    assert.ok(!nav.TABS_CADASTROS_GRUPO.some((g) => (g.abas || []).some((t) => t.to === '/cadastros/pedidos-reembolso')), 'nenhuma aba leva ao endereço antigo')
    assert.equal(pedidos.to, '/cadastros/pedidos-servicos')
  }

  // ─────────────── a página antiga: só o redirecionamento
  {
    assert.match(codigo, /^\s*definePageMeta\(\{\s*path: '\/cadastros\/pedidos-reembolso',\s*redirect: '\/cadastros\/pedidos-servicos',\s*\}\)\s*$/)
    assert.doesNotMatch(codigo, /\bimport\b|useApi|useAjuda|reembolso-tipos|fetch\(/, 'nada além do redirecionamento')
    assert.equal(descriptor.template.content.trim(), '<div />')
    // O vue-router de verdade: o endereço antigo cai no novo (o redirect do definePageMeta vira o da rota).
    const { createRouter, createMemoryHistory } = require('vue-router')
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/cadastros/pedidos-reembolso', redirect: '/cadastros/pedidos-servicos' },
        { path: '/cadastros/pedidos-servicos', name: 'servicos', component: {} },
      ],
    })
    await router.push('/cadastros/pedidos-reembolso')
    assert.equal(router.currentRoute.value.fullPath, '/cadastros/pedidos-servicos')
    assert.equal(router.currentRoute.value.name, 'servicos')
  }

  // ─────────────── o que fica: a leitura dos tipos, a tabela e o nome no Histórico
  {
    const rotaApi = ler('../api/app/routers/reembolso_tipos.py')
    assert.match(rotaApi, /router = APIRouter\(prefix="\/api\/reembolso-tipos"/)
    assert.match(rotaApi, /_user: Annotated\[User, Depends\(require_permission\("cadastro_produtos", "view"\)\)\],/)
    assert.doesNotMatch(rotaApi, /@router\.(post|put|patch|delete)/, 'nenhuma rota que grava')
    assert.match(ler('../api/app/models/reembolso.py'), /__tablename__ = "reembolso_tipos"/, 'a tabela fica')
    const nomes = ler('../api/app/historico/nomes.py')
    assert.ok(nomes.includes('    "/cadastros/pedidos-reembolso": "Cadastros › Pedidos › Reembolso",'), 'o Histórico antigo')
  }

  console.log('cadastro-pedidos-reembolso-m746: ok')
})().catch((e) => { console.error(e); process.exit(1) })
