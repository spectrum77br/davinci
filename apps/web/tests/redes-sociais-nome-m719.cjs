// Run from apps/web: node tests/redes-sociais-nome-m719.cjs
// M-719 (10/12/2026, Prévia 133): Cadastros › Marketing — a sub-aba "Redes sociais" virou "Marcas x
// redes sociais". Só o nome muda (a aba, o nome da permissão em Usuários grupos e o Histórico):
// caminho (/cadastros/redes-sociais), arquivo (pages/redes-sociais.vue), redirect de /redes-sociais
// (a volta do login da Shopee: /redes-sociais?shopee=…), permissão `redes_sociais` e o conteúdo
// ficam. No grupo Marketing a ordem é A–Z: Marcas | Marcas x redes sociais | (Redes sociais, o
// cadastro novo da M-720). Só leitura de arquivos e libs; nenhuma rede.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')
const libs = new Map()
function requerer(nome) {
  const m = /^~\/(lib|composables)\/(.+)$/.exec(nome)
  if (!m) return require(nome)
  if (!libs.has(nome)) {
    const exp = {}
    new Function('exports', 'require', transpile(ler(`../${m[1]}/${m[2]}.ts`)))(exp, requerer)
    libs.set(nome, exp)
  }
  return libs.get(nome)
}
const nav = requerer('~/lib/navGroups')
const NOVO = 'Marcas x redes sociais'

// ── a aba: nome novo, mesmo caminho e permissão, no grupo Marketing
{
  const mkt = nav.TABS_CADASTROS_GRUPO.find((g) => g.label === 'Marketing')
  assert.ok(mkt, 'grupo Marketing')
  const aba = mkt.abas.find((t) => t.to === '/cadastros/redes-sociais')
  assert.ok(aba, 'a aba continua em /cadastros/redes-sociais')
  assert.equal(aba.label, NOVO)
  assert.equal(aba.resource, 'redes_sociais', 'a permissão não muda')
  assert.ok(!aba.adminOnly)
  // Nenhuma aba de Cadastros com o nome de antes apontando para a tela das contas.
  const todas = nav.TABS_CADASTROS_GRUPO.flatMap((g) => g.abas)
  assert.deepEqual(todas.filter((t) => t.to === '/cadastros/redes-sociais').map((t) => t.label), [NOVO])
  assert.ok(!todas.some((t) => t.label === 'Redes Sociais'), 'sem o "Redes Sociais" de antes')
  // A–Z: Marcas | Marcas x redes sociais (e, com a M-720, Redes sociais depois).
  const rotulos = mkt.abas.map((t) => t.label)
  // M-789: Insumos (antes) e Tipos (depois) são só de administrador; entre as de todos, a mesma ordem.
  assert.deepEqual(mkt.abas.filter((t) => !t.adminOnly).map((t) => t.label).slice(0, 2), ['Marcas', NOVO])
  assert.deepEqual([...rotulos].sort((a, b) => a.localeCompare(b, 'pt-BR')), rotulos, 'Marketing em A–Z')
  assert.ok(['Marcas', NOVO, 'Redes sociais'].sort((a, b) => a.localeCompare(b, 'pt-BR')).join('|') === `Marcas|${NOVO}|Redes sociais`,
    'a ordem pedida (Marcas | Marcas x redes sociais | Redes sociais) é a A–Z')
  // A aba fica marcada na página dela (e com a query da volta da Shopee).
  assert.equal(nav.grupoDaRota(nav.TABS_CADASTROS_GRUPO, '/cadastros/redes-sociais').label, 'Marketing')
  // Quem tem só `redes_sociais` vê a aba, com o nome novo.
  const u = { status: 'active', role: 'user', permissions: { redes_sociais: { view: true } } }
  const vistas = nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, u).flatMap((g) => nav.allowedTabs(g.abas, u).map((t) => `${g.label} › ${t.label}`))
  assert.ok(vistas.includes(`Marketing › ${NOVO}`), JSON.stringify(vistas))
}

// ── a página: mesmo arquivo, mesmo caminho, mesma permissão
{
  const s = ler('../pages/redes-sociais.vue')
  assert.match(s, /definePageMeta\(\{[\s\S]{0,250}path: '\/cadastros\/redes-sociais',\s*middleware: \['permission'\],\s*permission: \{ resource: 'redes_sociais', action: 'view' \},\s*\}\)/)
  // O título da tela é "Cadastros" (CadastrosTopo); a aba do navegador é a do app ("DaVinci"): nenhum
  // dos dois repete o nome da sub-aba, então não há outro lugar com o nome de antes.
  assert.doesNotMatch(s, /useHead\(/)
  assert.match(ler('../components/CadastrosTopo.vue'), />Cadastros<\/h1>/)
}

// ── os endereços antigos e a volta da Shopee
{
  const cfg = ler('../nuxt.config.ts')
  assert.ok(cfg.includes(`    '/redes-sociais': { redirect: '/cadastros/redes-sociais' },`), '/redes-sociais leva à aba (com a query)')
  const router = ler('../../api/app/routers/redes_sociais.py')
  assert.ok(router.includes(`/redes-sociais?{urlencode(q)}", status_code=302`), 'a volta do login da Shopee continua em /redes-sociais?shopee=…')
}

// ── o nome da permissão (Cadastros › Usuários grupos)
{
  const can = requerer('~/composables/useCan')
  assert.equal(can.RESOURCE_LABELS.redes_sociais.startsWith(NOVO), true, can.RESOURCE_LABELS.redes_sociais)
  assert.ok(can.RESOURCE_GROUPS.find((g) => g.label === 'Cadastros').resources.includes('redes_sociais'), 'a chave fica')
}

// ── Histórico (apps/api/app/historico/nomes.py): o nome novo e os dois de antes em TELAS_RENOMEADAS.
// Com o grupo no meio, como as mensagens (coordenadora, 10/12): "Cadastros › Marketing › Marcas x redes sociais".
{
  const nomes = ler('../../api/app/historico/nomes.py')
  const HISTORICO = `Cadastros › Marketing › ${NOVO}`
  for (const rota of ['/cadastros/redes-sociais', '/redes-sociais', '/api/redes-sociais']) {
    assert.ok(nomes.includes(`    "${rota}": "${HISTORICO}",`), `nomes.py: ${rota}`)
  }
  for (const antes of ['Cadastros › Redes Sociais', 'Cadastros › Redes sociais']) {
    assert.ok(nomes.includes(`    "${antes}": "${HISTORICO}",`), `nomes.py: ${antes} → o nome novo`)
  }
  assert.ok(!nomes.includes(`"Cadastros › ${NOVO}"`), 'sem o nome curto (sem o grupo)')
}

// ── As 6 mensagens que tinham ficado só com "Marcas x redes sociais" (coordenadora, 10/12): o caminho completo.
{
  const CAMINHO = `Cadastros › Marketing › ${NOVO}`
  const ap = ler('../lib/apiError.ts')
  assert.ok(ap.includes(`marca_sem_redes_sociais: 'Essa marca não tem conta em ${CAMINHO}',`))
  const ep = ler('../pages/email-padroes.vue')
  // As duas frases com o caminho completo como link (a da célula vazia não repete o nome no link).
  assert.ok(ep.includes(`Nenhuma marca com conta em <NuxtLink to="/cadastros/redes-sociais" class="underline">${CAMINHO}</NuxtLink>.`))
  assert.ok(ep.includes(`Só aparecem as marcas com conta em <NuxtLink to="/cadastros/redes-sociais" class="underline">${CAMINHO}</NuxtLink>.`))
  assert.ok(!ep.includes('Cadastrar em Marcas x redes sociais'))
  assert.ok(ep.includes(`(tabela acima e ${CAMINHO})`))
  assert.ok(ler('../pages/marcas.vue').includes(`editar em ${CAMINHO}</NuxtLink>`))
  const vigia = ler('../../api/app/services/vigia_leitura_atendimento.py')
  assert.ok(vigia.includes(`"Ver o token do DaVinci Publicador em ${CAMINHO} "\n    "(e o escopo de "`))
}

console.log('redes-sociais-nome-m719: ok')
