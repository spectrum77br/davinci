// node tests/plataformas-ouvidoria-denuncia-m779.cjs — M-779 (Prévia 144, 2 de 3; 12/12/2026): a Ouvidoria e a Denúncia
// seguem o cadastro de Plataforma (Cadastros › Contas › Plataforma, M-756: composables/usePlataformas.ts).
//  · O código (ml, shopee…) continua a chave de tudo; só o TEXTO vem do Nome do cadastro.
//  · Código que aparece nos dados e não está no cadastro: o texto de hoje. Nada some.
//  · Cores ficam; a plataforma do cadastro sem cor usa o cinza de "desconhecida", com o Nome.
//  · bling, "interno" e Anatel não são marketplace: fixos.
// Partes: components/OuvidoriaPlataforma.vue (plataformaInfo, ordemDasPlataformas), pages/ouvidoria/robos.vue (o
// filtro e o botão do link) e lib/denuncia.ts (linhasPorSite, a tabela do relatório do dia em DenunciaRelatorio.vue).
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript } = require('vue/compiler-sfc')

const web = (rel) => fs.readFileSync(path.resolve(__dirname, '..', rel), 'utf8')
const transpile = (source) => {
  const out = ts.transpileModule(source, {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
    reportDiagnostics: true,
  })
  assert.deepEqual(out.diagnostics, [])
  return out.outputText
}
function modulo(fonte, requerer) {
  const mod = { exports: {} }
  new Function('module', 'exports', 'require', transpile(fonte))(mod, mod.exports, requerer)
  return mod.exports
}
// O composable de verdade (fora do navegador ele não lê nada: fica a reserva das 11, como no servidor).
const P = modulo(web('composables/usePlataformas.ts'), (n) => (n === 'vue' ? Vue : require(n)))
const requerer = (n) => {
  if (n === 'vue') return Vue
  if (n === '~/composables/usePlataformas') return P
  throw new Error('import inesperado: ' + n)
}
// O <script lang="ts"> de fora do setup do OuvidoriaPlataforma.vue (o que a página importa).
const sfc = parse(web('components/OuvidoriaPlataforma.vue'), { filename: 'OuvidoriaPlataforma.vue' })
assert.deepEqual(sfc.errors, [])
const O = modulo(sfc.descriptor.script.content, requerer)
const D = modulo(web('lib/denuncia.ts'), requerer)
const RESERVA = P.PLATAFORMAS_RESERVA.map((p) => ({ ...p }))
const cadastro = (lista) => assert.equal(P.aplicarPlataformas(lista), true)

async function principal() {
  // ------------------------------------------------ Ouvidoria: nome, nome curto e cor
  cadastro(RESERVA)
  // O export antigo saiu (a lista fixa de 5); ninguém mais importa PLATAFORMAS dele.
  assert.equal(O.PLATAFORMAS, undefined)
  for (const f of ['pages/ouvidoria/robos.vue', 'components/DenunciaRelatorio.vue']) {
    assert.doesNotMatch(web(f), /\bPLATAFORMAS\b(?!_)/, f)
  }
  // Nome e nome curto = o Nome do cadastro: "ML" no chip da aba Robôs E na coluna das Ocorrências.
  assert.deepEqual(O.plataformaInfo('ml'), { nome: 'ML', curto: 'ML', cor: 'bg-yellow-400 ring-1 ring-yellow-500/70' })
  assert.deepEqual(O.plataformaInfo(' Shopee '), { nome: 'Shopee', curto: 'Shopee', cor: 'bg-orange-600' })
  assert.deepEqual(O.plataformaInfo('tiktok'), { nome: 'TikTok', curto: 'TikTok', cor: 'bg-black dark:bg-white' })
  assert.deepEqual(O.plataformaInfo('amazon').cor, 'bg-amber-500')
  assert.deepEqual(O.plataformaInfo('magalu').cor, 'bg-sky-500')
  // A do cadastro sem cor: o cinza de hoje, com o Nome do cadastro.
  assert.deepEqual(O.plataformaInfo('aliexpress'), { nome: 'AliExpress', curto: 'AliExpress', cor: 'bg-gray-400 dark:bg-gray-500' })
  // bling e "interno": fixos.
  assert.deepEqual(O.plataformaInfo('bling'), { nome: 'Bling', curto: 'Bling', cor: 'bg-emerald-500' })
  assert.deepEqual(O.plataformaInfo('interno'), { nome: 'interno', curto: 'interno', cor: 'bg-gray-400 dark:bg-gray-500' })
  // Desconhecida: o código cru, cinza (como hoje).
  assert.deepEqual(O.plataformaInfo('xpto'), { nome: 'xpto', curto: 'xpto', cor: 'bg-gray-400 dark:bg-gray-500' })
  assert.deepEqual(O.plataformaInfo(null), { nome: '—', curto: '—', cor: 'bg-gray-400 dark:bg-gray-500' })

  // O cadastro renomeia e reordena: o texto segue; a cor (pelo código) não muda.
  cadastro([
    { codigo: 'shopee', nome: 'Shopee BR', ordem: 1 },
    { codigo: 'ml', nome: 'Mercado Livre', ordem: 2 },
    { codigo: 'tiktok', nome: 'TikTok Shop', ordem: 3 },
    { codigo: 'temu', nome: 'Temu', ordem: 4 },
  ])
  assert.deepEqual(O.plataformaInfo('ml'), { nome: 'Mercado Livre', curto: 'Mercado Livre', cor: 'bg-yellow-400 ring-1 ring-yellow-500/70' })
  assert.equal(O.plataformaInfo('shopee').nome, 'Shopee BR')
  // Código dos dados que saiu do cadastro: o texto de hoje (nada some).
  assert.deepEqual(O.plataformaInfo('amazon'), { nome: 'Amazon', curto: 'Amazon', cor: 'bg-amber-500' })
  assert.deepEqual(O.plataformaInfo('magalu'), { nome: 'Magalu', curto: 'Magalu', cor: 'bg-sky-500' })
  // Ordem do filtro: a do cadastro, depois bling e interno, por último as desconhecidas em A–Z; só os códigos dados.
  assert.deepEqual(
    O.ordemDasPlataformas(['interno', 'zeta', 'amazon', 'bling', 'ML', 'shopee', 'alfa']),
    ['shopee', 'ml', 'bling', 'interno', 'alfa', 'amazon', 'zeta'],
  )
  assert.deepEqual(O.ordemDasPlataformas([]), [])

  // O chip de verdade (o componente inteiro): o Nome do cadastro no texto e na dica.
  {
    const comp = compileScript(sfc.descriptor, { id: 'ouv-m779', inlineTemplate: true })
    // Os imports viram require (os do vue com o "as" do compilador; o composable, o de verdade).
    const fonte = comp.content
      .replace(/^import \{([^}]*)\} from ['"]([^'"]+)['"];?$/gm, (_, nomes, de) => `const {${nomes.replace(/\s+as\s+/g, ': ')}} = require('${de}')`)
      .replace(/export default /, 'module.exports = ')
    const mod = { exports: {} }
    const js = transpile(fonte)
    new Function('module', 'exports', 'require', js)(mod, mod.exports, requerer)
    const html = await renderToString(Vue.createSSRApp(mod.exports, { codigo: 'shopee', curto: true, caixa: true }))
    assert.match(html, /title="Shopee BR"/)
    assert.match(html, /bg-orange-600/)
    assert.match(html, />\s*Shopee BR\s*</)
  }

  // ------------------------------------------------ Ouvidoria › Ocorrências: o botão do link
  const robos = web('pages/ouvidoria/robos.vue')
  // A descoberta pelo domínio fica; o texto é o Nome do cadastro (para ML, Shopee, TikTok e Amazon); outra, "Abrir".
  for (const [dominio, cod] of [["l.includes('mercadolivre') || l.includes('mercadolibre')", 'ml'], ["l.includes('shopee')", 'shopee'], ["l.includes('tiktok')", 'tiktok'], ["l.includes('amazon')", 'amazon']]) {
    assert.ok(robos.includes(`if (${dominio}) return { label: plataformaInfo('${cod}').nome, interno: false }`), cod)
  }
  assert.match(robos, /if \(l\.includes\('bling\.com'\)\) return \{ label: 'Abrir no Bling', interno: false \}/)
  assert.match(robos, /return \{ label: 'Abrir', interno: false \}\n\}/)
  // O filtro: só o que aparece nos robôs e nas ocorrências, comparando o código; na ordem de ordemDasPlataformas.
  assert.match(robos, /return ordemDasPlataformas\(vistas\)\.map\(\(cod\) => \(\{ cod, nome: plataformaInfo\(cod\)\.nome \}\)\)/)

  // ------------------------------------------------ Denúncia › relatório do dia
  const n = {
    achou: { por_site: {
      'Mercado Livre': { Nosso: 3, Diversos: 1, Outros: 1 },
      Anatel: { Nosso: 1 },
      'TikTok Shop': { Nosso: 2 },
      Shopee: { Nosso: 5, Diversos: 2 },
      Amazon: { Diversos: 4 },
      'Site Estranho': { Outros: 7 },
    } },
    denunciou: { por_site: { 'Mercado Livre': { Nosso: 2, Diversos: 1 }, Shopee: { Nosso: 1 } } },
    respostas: { por_site: { 'Mercado Livre': { removidos: 1, recusados: 1, sem_resposta: 2 }, Anatel: { sem_resposta: 1 } } },
  }
  const linha = (site, vals) => ({ site, achouNosso: 0, achouDiversos: 0, denNosso: 0, denDiversos: 0, removidos: 0, recusados: 0, semResposta: 0, ...vals })
  // O cadastro de hoje (a reserva): ML, Shopee, Amazon, TikTok (na ordem do cadastro), a Anatel logo depois e o texto sem
  // par no fim, com o texto do robô. Os números não mudam.
  const hoje = D.linhasPorSite(n, RESERVA)
  assert.deepEqual(hoje.map((l) => l.site), ['ML', 'Shopee', 'Amazon', 'TikTok', 'Anatel', 'Site Estranho'])
  assert.deepEqual(hoje[0], linha('ML', { achouNosso: 3, achouDiversos: 2, denNosso: 2, denDiversos: 1, removidos: 1, recusados: 1, semResposta: 2 }))
  assert.deepEqual(hoje[3], linha('TikTok', { achouNosso: 2 }))
  assert.deepEqual(hoje[4], linha('Anatel', { achouNosso: 1, semResposta: 1 }))
  assert.deepEqual(hoje[5], linha('Site Estranho', { achouDiversos: 7 }))
  // O Total (a soma das linhas) é o mesmo de antes: a régua de antes, aqui, para conferir.
  const SITES = ['Mercado Livre', 'Shopee', 'TikTok Shop', 'Amazon', 'Anatel']
  const antes = (() => {
    const nomes = new Set([...Object.keys(n.achou.por_site), ...Object.keys(n.denunciou.por_site), ...Object.keys(n.respostas.por_site)])
    return SITES.filter((s) => nomes.has(s)).concat([...nomes].filter((s) => !SITES.includes(s))).map((s) => {
      const a = n.achou.por_site[s]; const d = n.denunciou.por_site[s]; const r = n.respostas.por_site[s]
      return linha(s, { achouNosso: a?.Nosso || 0, achouDiversos: (a?.Diversos || 0) + (a?.Outros || 0), denNosso: d?.Nosso || 0, denDiversos: (d?.Diversos || 0) + (d?.Outros || 0), removidos: r?.removidos || 0, recusados: r?.recusados || 0, semResposta: r?.sem_resposta || 0 })
    })
  })()
  const soma = (ls) => ls.reduce((t, l) => Object.fromEntries(Object.keys(t).map((k) => [k, k === 'site' ? '' : t[k] + l[k]])), linha('', {}))
  assert.deepEqual(soma(hoje), soma(antes))
  // Dois textos no mesmo código somam numa linha; outro texto casa pelo código ou pelo Nome do cadastro, sem diferenciar
  // maiúscula nem acento.
  const n2 = {
    achou: { por_site: { 'Mercado Livre': { Nosso: 1 }, ML: { Nosso: 2 }, 'SHÔPEE': { Diversos: 3 }, aliexpress: { Nosso: 4 } } },
    denunciou: { por_site: {} },
    respostas: { por_site: {} },
  }
  assert.deepEqual(D.linhasPorSite(n2, RESERVA).map((l) => [l.site, l.achouNosso, l.achouDiversos]), [['ML', 3, 0], ['Shopee', 0, 3], ['AliExpress', 4, 0]])
  // O cadastro reordena e renomeia: a ordem e o Nome seguem; o que saiu do cadastro fica no fim com o texto de hoje.
  const outro = [{ codigo: 'tiktok', nome: 'TikTok', ordem: 1 }, { codigo: 'ml', nome: 'Mercado Livre', ordem: 2 }]
  assert.deepEqual(D.linhasPorSite(n, outro).map((l) => l.site), ['TikTok', 'Mercado Livre', 'Anatel', 'Shopee', 'Amazon', 'Site Estranho'])
  // "TikTok Shop" fora do cadastro: o texto de hoje ("TikTok").
  assert.deepEqual(D.linhasPorSite(n, [{ codigo: 'ml', nome: 'ML', ordem: 1 }]).map((l) => l.site), ['ML', 'Anatel', 'TikTok', 'Shopee', 'Amazon', 'Site Estranho'])
  // Sem números: nenhuma linha.
  assert.deepEqual(D.linhasPorSite(null, RESERVA), [])
  assert.deepEqual(D.linhasPorSite({ achou: { por_site: {} }, denunciou: { por_site: {} }, respostas: { por_site: {} } }, RESERVA), [])
  // A tabela da tela usa a régua com a lista do cadastro; o Excel continua o do servidor.
  const rel = web('components/DenunciaRelatorio.vue')
  assert.match(rel, /const porSite = computed\(\(\) => linhasPorSite\(rel\.value\?\.numeros, plataformas\.lista\(\)\)\)/)
  assert.match(rel, /\/api\/denuncia\/relatorios\/\$\{props\.dia\}\/excel/)
  assert.doesNotMatch(rel, /const SITES = /)

  console.log('ok: plataformas-ouvidoria-denuncia-m779')
}

principal().catch((e) => {
  console.error(e)
  process.exit(1)
})
