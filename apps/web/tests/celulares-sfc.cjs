// Run from apps/web: node tests/celulares-sfc.cjs
// Admin › Celulares (09/12/2026): a página DE VERDADE (pages/celulares.vue) com a tela
// (components/CelularTela.vue) e o cadastro (components/CelularForm.vue), montada no jsdom.
// Servidor de mentira e noVNC de mentira (só dados FALSOS, nenhuma rede). Confere:
//  - quem vê: a página responde 404 sem `celulares_ver: true` no /me; o item do menu idem (admin sem a
//    chave não vê). M-975 (16/12/2026): com `celulares_ver` e sem `celulares` (a caixinha Celulares Ver do
//    grupo), só a LISTA: nenhum botão (Abrir, Cadastrar, Editar, Encerrar), sem o "Para preparar" (nem o
//    GET /servidor) e o aviso de que só vê;
//  - a lista: bolinha verde/cinza, o texto do estado, o "último sinal", Abrir desligado quando não dá;
//  - Abrir: o segundo código no corpo ({password}), os erros em português, a tela com o WebSocket do
//    ws_path e os subprotocolos (o ticket nunca no endereço) e a senha da tela para o noVNC;
//  - a tela: Só olhar (viewOnly), Voltar/Início/Apps (atalhos do droidVNC-NG), Colar texto (digitar
//    letra por letra ou copiar no celular), Encerrar = apaga o copiado, POST /encerrar e só depois
//    fecha; as mensagens de cada código de fechamento da ponte; o Encerrar quando a ponte nem rodou;
//  - o cadastro: POST/PATCH com os campos do contrato (vazio = mantém a chave e a senha), a chave
//    colada com quebra de linha, a senha da tela conferida antes, Desativar;
//  - o noVNC copiado em public/vendor/novnc: versão, licenças e todo import do core existe;
//  - a ponte de São Paulo (10/12/2026): com ws_url_sp tenta a SP com os mesmos subprotocolos; abriu =
//    usa a SP (o noVNC criado na mesma volta do "open") e mostra "via São Paulo"; recusou antes de
//    abrir ou passou de 8 s = cai na de sempre (Alemanha) com o MESMO ticket e mostra "via Alemanha";
//    sem ws_url_sp = direto, e a barra fica como sempre foi (sem "via").
//  - o túnel pela VPN (10/12/2026): o aviso âmbar no cartão sem sinal (causa provável, hora, loja e o
//    que fazer no Hiddify) e o mesmo texto no erro do Abrir fora do ar com detalhe "vpn".
// Os códigos de erro e de fechamento são lidos da API de verdade (routers/celulares.py, ponte.py).
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/', pretendToBeVisual: true })
for (const nome of ['window', 'document', 'Document', 'ShadowRoot', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'KeyboardEvent', 'FocusEvent', 'getComputedStyle', 'localStorage', 'navigator']) {
  Object.defineProperty(globalThis, nome, { value: nome === 'window' ? window : window[nome], configurable: true, writable: true })
}
const ts = require('typescript')
const Vue = require('vue')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const transpile = (source, module = ts.ModuleKind.CommonJS) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')
const RAIZ = path.resolve(__dirname, '../../..')

// ═══════════════════════════════════════════════ lib/celulares.ts
const lib = {}
new Function('exports', 'require', transpile(ler('../lib/celulares.ts')))(lib, require)
{
  const agora = Date.parse('2026-12-09T17:10:00Z') // 14:10 em Brasília
  assert.equal(lib.hora('2026-12-09T17:02:00Z'), '14:02')
  assert.equal(lib.hora(null), '')
  assert.equal(lib.haQuanto(null, agora), 'nunca')
  assert.equal(lib.haQuanto('2026-12-09T17:09:40Z', agora), 'agora')
  assert.equal(lib.haQuanto('2026-12-09T17:07:00Z', agora), 'há 3 min')
  assert.equal(lib.haQuanto('2026-12-09T15:00:00Z', agora), 'há 2 h')
  assert.equal(lib.haQuanto('2026-12-07T17:02:00Z', agora), '07/12 14:02')

  const base = { ativo: true, tem_chave: true, tem_senha_vnc: true, online: true, estado: 'pronto', sessao: null }
  assert.equal(lib.bolinhaVerde(base), true)
  assert.equal(lib.bolinhaVerde({ ...base, estado: 'em_uso' }), true)
  for (const estado of ['offline', 'sem_resposta', 'sem_chave', 'inativo', 'nao_sondado']) {
    assert.equal(lib.bolinhaVerde({ ...base, online: estado === 'sem_resposta', estado }), false, estado)
  }
  assert.equal(lib.textoEstado(base), 'Pronto')
  assert.equal(lib.textoEstado({ estado: 'em_uso', sessao: { por: 'Ana', desde: '2026-12-09T17:02:00Z', minha: false } }), 'Em uso por Ana desde 14:02')
  assert.equal(lib.textoEstado({ estado: 'em_uso', sessao: { por: 'Eu', desde: null, minha: true } }), 'Aberto por você')
  assert.equal(lib.textoEstado({ estado: 'offline' }), 'Sem sinal')
  assert.deepEqual(lib.podeAbrir(base), { pode: true, motivo: null })
  assert.equal(lib.podeAbrir({ ...base, estado: 'sem_resposta', online: false }).pode, true, 'não responde: deixa tentar')
  assert.equal(lib.podeAbrir({ ...base, estado: 'offline', online: false }).motivo, 'Sem sinal.')
  assert.equal(lib.podeAbrir({ ...base, tem_senha_vnc: false }).motivo, 'Falta a senha da tela (Editar).')
  assert.deepEqual(lib.podeAbrir({ ...base, alerta: { quando: '2026-12-09T17:02:00Z', motivo: 'disputa', texto: 'x' } }), { pode: false, motivo: 'Chave usada em dois lugares (Editar).' })
  assert.equal(lib.podeAbrir({ ...base, estado: 'em_uso', sessao: { por: 'Ana', minha: false } }).pode, false)
  assert.equal(lib.podeAbrir({ ...base, estado: 'em_uso', sessao: { por: 'Eu', minha: true } }).pode, true, 'a minha: abre de novo')

  // As teclas: Latin-1 direto, o resto no intervalo Unicode do X11; Enter e Tab.
  assert.equal(lib.keysymDoCaractere('A'), 0x41)
  assert.equal(lib.keysymDoCaractere('@'), 0x40)
  assert.equal(lib.keysymDoCaractere('ç'), 0xe7)
  assert.equal(lib.keysymDoCaractere('€'), 0x010020ac)
  assert.equal(lib.keysymDoCaractere('\n'), 0xff0d)
  assert.equal(lib.keysymDoCaractere('\t'), 0xff09)
  assert.equal(lib.keysymDoCaractere('\u0007'), null)
  assert.equal(lib.enderecoTela('/api/celulares/3/tela', { protocol: 'https:', host: 'app.hadken.com' }), 'wss://app.hadken.com/api/celulares/3/tela')
  assert.equal(lib.enderecoTela('/api/celulares/3/tela', { protocol: 'http:', host: 'localhost:3000' }), 'ws://localhost:3000/api/celulares/3/tela')
  // A SP (10/12/2026): só um WebSocket de verdade, sem ?/# (nada é posto no endereço).
  assert.equal(lib.ESPERA_SP_MS, 8000)
  assert.deepEqual(lib.TEXTO_VIA, { sp: 'via São Paulo', de: 'via Alemanha' })
  assert.equal(lib.enderecoSp('wss://tela-sp.hadken.com/tela/3'), 'wss://tela-sp.hadken.com/tela/3')
  assert.equal(lib.enderecoSp(' ws://localhost:8080/tela/3 '), 'ws://localhost:8080/tela/3')
  for (const ruim of [null, undefined, '', 'https://tela-sp.hadken.com/tela/3', 'wss://tela-sp.hadken.com', 'wss://tela-sp.hadken.com/tela/3?ticket=x', 'wss://tela-sp.hadken.com/tela/3#x', 'javascript:alert(1)', 'wss://a b/tela/3']) {
    assert.equal(lib.enderecoSp(ruim), null, String(ruim))
  }
  assert.equal(lib.faltaTexto(18 * 60000 - 1), 'Fecha em 18 min')
  assert.equal(lib.faltaTexto(40000), 'Fecha em 40 s')
  assert.equal(lib.faltaTexto(0), 'Fechando…')

  // O formulário: a chave colada com quebra de linha vira uma linha; vazio no editar = mantém.
  const CHAVE = 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFakeFakeFakeFakeFakeFakeFakeFakeFakeFake davinci-celular-7'
  const f0 = { nome: ' Celular Ana ', titular: 'Ana', lojas: '', observacao: '', chave_publica: CHAVE.replace(' davinci', '\ndavinci'), senha_vnc: 'Ab3dE6g8' }
  // Chave ou senha da tela pedem o segundo código (mudam para onde a tela leva).
  assert.match(lib.conferirForm(f0), /segundo código/)
  assert.equal(lib.precisaCodigo(f0), true)
  const f = { ...f0, codigo: ' codigo-certo ' }
  assert.equal(lib.conferirForm(f), null)
  assert.deepEqual(lib.corpoForm(f, true), { nome: 'Celular Ana', titular: 'Ana', lojas: '', observacao: '', chave_publica: CHAVE, senha_vnc: 'Ab3dE6g8', password: 'codigo-certo' })
  assert.deepEqual(lib.corpoForm({ ...f, chave_publica: '', senha_vnc: '', liberar_alerta: true }, false), { nome: 'Celular Ana', titular: 'Ana', lojas: '', observacao: '', liberar_alerta: true, password: 'codigo-certo' })
  assert.equal(lib.precisaCodigo({ ...f0, chave_publica: '', senha_vnc: '' }), false, 'nome/lojas: sem código')
  assert.deepEqual(lib.corpoForm({ ...f, chave_publica: '', senha_vnc: '' }, false), { nome: 'Celular Ana', titular: 'Ana', lojas: '', observacao: '' })
  assert.deepEqual(lib.corpoForm({ ...f, chave_publica: '', senha_vnc: '' }, true).chave_publica, '', 'no cadastro a chave pode ficar para depois')
  assert.match(lib.conferirForm({ ...f, nome: '  ' }), /nome/)
  assert.match(lib.conferirForm({ ...f, chave_publica: 'ssh-rsa AAAAB3Nza' }), /ssh-ed25519/)
  assert.match(lib.conferirForm({ ...f, senha_vnc: 'abc' }), /6 a 8/)
  assert.match(lib.conferirForm({ ...f, senha_vnc: 'abc déf' }), /6 a 8/)
  assert.equal(lib.conferirForm({ ...f, chave_publica: '', senha_vnc: '' }), null)
}

// Todo código de erro da API de verdade tem texto em português (nada de "celular_offline" na tela).
{
  const rota = fs.readFileSync(path.join(RAIZ, 'apps/api/app/routers/celulares.py'), 'utf8')
  const codigos = new Set()
  for (const m of rota.matchAll(/(?:falha|_erro)\(\s*(?:\d+|429 if [^,]+),\s*"([a-z_]+)"/g)) codigos.add(m[1])
  for (const m of rota.matchAll(/ControleError\("([a-z_]+)"/g)) codigos.add(m[1])
  const controle = fs.readFileSync(path.join(RAIZ, 'apps/api/app/celulares/controle.py'), 'utf8')
  for (const m of controle.matchAll(/ControleError\(\s*"([a-z_]+)"/g)) codigos.add(m[1])
  for (const c of ['celulares_restrito', 'wrong_password', 'muitas_tentativas', 'senha_nao_configurada']) codigos.add(c)
  assert.ok(codigos.size >= 15, `achou os códigos da API (${[...codigos]})`)
  for (const code of codigos) {
    const msg = lib.mensagemErro({ data: { detail: { code } } })
    assert.notEqual(msg, code, `${code} tem texto`)
    assert.ok(!/_/.test(msg), `${code}: ${msg}`)
  }
  assert.equal(lib.mensagemErro({ data: { detail: { code: 'em_uso', por: 'Ana', desde: '2026-12-09T17:02:00Z' } } }), 'Em uso por Ana desde 14:02.')
  assert.equal(lib.mensagemErro({ data: { detail: { code: 'celular_erro', detalhe: 'nao_ligou' } } }), 'O celular não ligou a tela (a tela não ligou).')
  assert.match(lib.mensagemErro({ data: { detail: { code: 'chave_invalida', motivo: 'tipo' } } }), /ssh-ed25519/)
  assert.match(lib.mensagemErro({ data: { detail: [{ loc: ['body', 'nome'], msg: 'too long' }] } }), /tamanho/)
  assert.equal(lib.mensagemErro({ statusCode: 502 }), 'O servidor não respondeu. Tente de novo.')

  // 10/12/2026: o túnel pela VPN (o Hiddify levando o Termux). Só "provável causa": não dá para
  // saber qual celular foi. Sem a loja, some o trecho dela; sem nada, só a causa.
  const PASSOS = 'No Hiddify desse celular: Configurações › Roteamento › Roteamento por aplicativo ligado, Apenas proxy, só o Chrome. Depois desligue e ligue a VPN.'
  assert.equal(lib.PASSOS_VPN, PASSOS)
  assert.equal(lib.causaVpn({ quando: '2026-12-09T17:05:00Z', loja: 'Loja Falsa 2' }), 'Provável causa: a VPN do Hiddify desviou o túnel do DaVinci para a loja Loja Falsa 2 às 14:05.')
  assert.equal(lib.causaVpn({ quando: '2026-12-09T17:05:00Z', loja: null }), 'Provável causa: a VPN do Hiddify desviou o túnel do DaVinci às 14:05.')
  assert.equal(lib.causaVpn({ quando: '2026-12-09T17:05:00Z', loja: '  ' }), 'Provável causa: a VPN do Hiddify desviou o túnel do DaVinci às 14:05.')
  assert.equal(lib.causaVpn(null), 'Provável causa: a VPN do Hiddify desviou o túnel do DaVinci.')
  assert.equal(lib.avisoVpn({ quando: '2026-12-09T17:05:00Z', loja: 'Loja Falsa 2' }), `Provável causa: a VPN do Hiddify desviou o túnel do DaVinci para a loja Loja Falsa 2 às 14:05. ${PASSOS}`)
  // O erro do Abrir: fora do ar com detalhe "vpn" (API: routers/celulares.py, app/celulares/vpn.py).
  assert.equal(
    lib.mensagemErro({ statusCode: 502, data: { detail: { code: 'celular_offline', detalhe: 'vpn', vpn: { quando: '2026-12-09T17:05:00Z', loja: 'Loja Falsa 2' } } } }),
    `O celular está sem sinal. Provável causa: a VPN do Hiddify desviou o túnel do DaVinci para a loja Loja Falsa 2 às 14:05. ${PASSOS}`,
  )
  assert.equal(
    lib.mensagemErro({ data: { detail: { code: 'celular_offline', detalhe: 'vpn', vpn: { quando: '2026-12-09T17:05:00Z', loja: null } } } }),
    `O celular está sem sinal. Provável causa: a VPN do Hiddify desviou o túnel do DaVinci às 14:05. ${PASSOS}`,
  )
  assert.match(lib.mensagemErro({ data: { detail: { code: 'celular_offline', detalhe: 'vpn' } } }), /^O celular está sem sinal\. Provável causa: a VPN do Hiddify desviou o túnel do DaVinci\. No Hiddify/)
  // Sem o detalhe (ou com outro): a frase de sempre.
  assert.equal(lib.mensagemErro({ data: { detail: { code: 'celular_offline', detalhe: null } } }), 'O celular está sem sinal (desligado, sem internet ou fora da tomada).')
  assert.equal(lib.mensagemErro({ data: { detail: { code: 'celular_offline' } } }), 'O celular está sem sinal (desligado, sem internet ou fora da tomada).')
  // A API manda o detalhe "vpn" no fora do ar (e só nele).
  assert.match(rota, /"detalhe": "vpn"/)
  assert.match(rota, /if e\.code == "celular_offline":/)

  // Cada fechamento da ponte tem a própria frase.
  const ponte = fs.readFileSync(path.join(RAIZ, 'apps/api/app/celulares/ponte.py'), 'utf8')
  const fech = new Set([...ponte.matchAll(/\((4\d\d\d), "/g)].map((m) => Number(m[1])))
  for (const m of rota.matchAll(/recusar\("[a-z_]+", (4\d\d\d)/g)) fech.add(Number(m[1]))
  // 10/12/2026: as recusas da rota tela viraram a tabela RECUSAS_TELA (a ponte de São Paulo usa a mesma).
  for (const m of rota.matchAll(/"[a-z_]+": \((4\d\d\d), "/g)) fech.add(Number(m[1]))
  for (const c of [4401, 4404, 4409]) assert.ok(fech.has(c), `recusa ${c} achada na API`)
  assert.ok(fech.size >= 9, `códigos de fechamento: ${[...fech]}`)
  const padrao = lib.mensagemFechou(1234)
  for (const c of fech) assert.notEqual(lib.mensagemFechou(c), padrao, `fechamento ${c}`)
  // A ponte de São Paulo (infra/celulares-prontidao/sp) fecha com os mesmos códigos (contrato de
  // 10/12/2026) e repassa os da Alemanha: todos têm frase. Pares "(código, texto)" do arquivo dela também.
  for (const c of [4001, 4002, 4003, 4004, 4005, 4502, 4503, 4500, 4401, 4404, 4409]) {
    assert.notEqual(lib.mensagemFechou(c), padrao, `fechamento ${c} (ponte de São Paulo)`)
  }
  const ponteSp = path.join(RAIZ, 'infra/celulares-prontidao/sp/ponte/ponte_sp.py')
  if (fs.existsSync(ponteSp)) {
    for (const m of fs.readFileSync(ponteSp, 'utf8').matchAll(/\b(4[0-5]\d\d)\s*[,:]\s*["']/g)) {
      assert.notEqual(lib.mensagemFechou(Number(m[1])), padrao, `fechamento ${m[1]} da ponte de São Paulo`)
    }
  }
  assert.equal(lib.mensagemFechou(4002, { max_min: 20 }), 'Passou do tempo máximo (20 min). Abra de novo se precisar.')
  assert.equal(lib.podeReabrir(4004), false)
  assert.equal(lib.podeReabrir(4003), true)
}

// ═══════════════════════════════════════════════ noVNC copiado (public/vendor/novnc)
{
  const pasta = path.resolve(__dirname, '../public/vendor/novnc')
  assert.equal(lib.NOVNC_RFB, '/vendor/novnc/core/rfb.js')
  assert.ok(fs.existsSync(path.resolve(__dirname, '../public' + lib.NOVNC_RFB)))
  const versao = fs.readFileSync(path.join(pasta, 'VERSAO.md'), 'utf8')
  assert.ok(versao.includes(`# noVNC ${lib.NOVNC_VERSAO} `), 'VERSAO.md = NOVNC_VERSAO')
  for (const f of ['LICENSE.txt', 'AUTHORS', 'docs/LICENSE.MPL-2.0', 'vendor/pako/LICENSE']) assert.ok(fs.existsSync(path.join(pasta, f)), f)
  assert.match(fs.readFileSync(path.join(pasta, 'LICENSE.txt'), 'utf8'), /MPL 2\.0/)
  assert.match(fs.readFileSync(path.join(pasta, 'docs/LICENSE.MPL-2.0'), 'utf8'), /Mozilla Public License Version 2\.0/)
  const arquivos = []
  const andar = (d) => { for (const e of fs.readdirSync(d, { withFileTypes: true })) e.isDirectory() ? andar(path.join(d, e.name)) : e.name.endsWith('.js') && arquivos.push(path.join(d, e.name)) }
  andar(path.join(pasta, 'core'))
  andar(path.join(pasta, 'vendor'))
  assert.ok(arquivos.length > 40)
  let imports = 0
  for (const arq of arquivos) {
    for (const m of fs.readFileSync(arq, 'utf8').matchAll(/^\s*(?:import|export)\s[^'"]*?from\s+["']([^"']+)["']/gm)) {
      assert.ok(m[1].startsWith('./') || m[1].startsWith('../'), `${arq}: import de pacote ${m[1]}`)
      assert.ok(fs.existsSync(path.resolve(path.dirname(arq), m[1])), `${path.relative(pasta, arq)} importa ${m[1]}, que não existe`)
      imports++
    }
  }
  assert.ok(imports > 60, `${imports} imports conferidos`)
}

// ═══════════════════════════════════════════════ menu, /me e o redirect antigo
{
  assert.doesNotMatch(ler('../nuxt.config.ts'), /'\/celulares'/, 'o redirect antigo para /configuracoes saiu')
  assert.match(ler('../stores/auth.ts'), /celulares\?: boolean/)
  assert.match(ler('../stores/auth.ts'), /celulares_ver\?: boolean/)
  const nav = {}
  new Function('exports', 'require', transpile(ler('../lib/navGroups.ts')))(nav, require)
  function montarMenu(user) {
    const { descriptor } = parse(ler('../components/AppSidebar.vue'))
    let src = descriptor.scriptSetup.content
    const icones = src.match(/import\s*\{([^}]*)\}\s*from\s*'lucide-vue-next'/)[1].split(',').map((s) => s.trim()).filter(Boolean)
    src = src.replace(/^import[\s\S]*?from\s+'[^']+'\s*$/gm, '').replace(/import\.meta\.client/g, 'false')
    const params = {
      computed: Vue.computed, ref: Vue.ref, watch: Vue.watch, nextTick: Vue.nextTick, onMounted: () => {}, onScopeDispose: () => {},
      ...nav, useState: (k, ini) => Vue.ref(ini()),
      defineProps: () => ({}), withDefaults: (p, d) => ({ ...d, ...p, collapsed: false }), defineEmits: () => () => {},
      useAuthStore: () => ({ user, isAdmin: user.role === 'admin' }), useRoute: () => ({ path: '/celulares' }),
      useRuntimeConfig: () => ({ public: { enableMarketing: false } }), useApi: () => ({ api: async () => ({ count: 0 }) }),
    }
    for (const n of icones) params[n] = {}
    const nomes = Object.keys(params)
    return new Function(...nomes, transpile(src, ts.ModuleKind.ESNext) + '\nreturn { visibleSections, isActive }')(...nomes.map((n) => params[n]))
  }
  const rotas = (m) => m.visibleSections.value.flatMap((s) => s.items.map((i) => i.to))
  const A = { status: 'active', role: 'admin', permissions: {} }
  // M-975: o item lê `celulares_ver` (quem abre ou a caixinha Celulares Ver do grupo).
  const casos = [
    [{ ...A, celulares: true, celulares_ver: true }, true],
    [{ ...A, celulares: false, celulares_ver: false }, false],
    [{ ...A }, false],
    [{ status: 'active', role: 'user', celulares: false, celulares_ver: true, permissions: { celulares: { view: true } } }, true],
    [{ status: 'active', role: 'user', celulares: true, permissions: { configuracoes: { view: true } } }, false],
  ]
  for (const [u, ve] of casos) {
    const m = montarMenu(u)
    assert.equal(rotas(m).includes('/celulares'), ve, JSON.stringify(u))
    if (ve) {
      const financeiro = m.visibleSections.value.find((s) => s.label === 'Financeiro') // M-960: era Admin
      const item = financeiro.items.find((i) => i.to === '/celulares')
      assert.equal(item.label, 'Celulares')
      assert.equal(m.isActive(item), true)
    }
  }
  assert.match(fs.readFileSync(path.join(RAIZ, 'apps/api/app/historico/nomes.py'), 'utf8'), /"\/celulares": "Celulares"/)
}

// ═══════════════════════════════════════════════ a página no jsdom
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })

// noVNC de mentira: guarda o que a tela pede e dispara os eventos como o de verdade.
const rfbs = []
class RFBFalso extends window.EventTarget {
  constructor(alvo, canal, opcoes) {
    super()
    Object.assign(this, { alvo, canal, opcoes, teclas: [], colados: [], desligou: 0, focos: 0, viewOnly: false, credenciais: [] })
    rfbs.push(this)
  }
  sendKey(keysym, code, down) {
    if (this.viewOnly) return
    if (down === undefined) { this.sendKey(keysym, code, true); this.sendKey(keysym, code, false); return }
    this.teclas.push([keysym, down])
  }
  clipboardPasteFrom(t) { if (!this.viewOnly) this.colados.push(t) }
  sendCredentials(c) { this.credenciais.push(c) }
  focus() { this.focos++ }
  disconnect() {
    this.desligou++
    this.canal.close()
    this.dispatchEvent(new window.CustomEvent('disconnect', { detail: { clean: true } }))
  }
  conectar() { this.dispatchEvent(new window.CustomEvent('connect', { detail: {} })) }
  // A ponte fecha com um código: o WebSocket fecha e depois o noVNC avisa.
  cair(codigo) {
    this.canal.fechar(codigo)
    this.dispatchEvent(new window.CustomEvent('disconnect', { detail: { clean: false } }))
  }
}
const sockets = []
class WSFalso extends window.EventTarget {
  constructor(url, protocolos) {
    super()
    Object.assign(this, { url, protocolos, readyState: 0, binaryType: 'blob', fechados: 0 })
    sockets.push(this)
  }
  close() { this.fechados++; this.readyState = 3 }
  // O servidor aceitou a ligação.
  abrir() {
    this.readyState = 1
    this.dispatchEvent(new window.Event('open'))
  }
  // O servidor recusou antes de aceitar (resposta HTTP): o navegador dá "error" e fecha com 1006.
  recusar() {
    this.dispatchEvent(new window.Event('error'))
    this.fechar(1006)
  }
  fechar(code) {
    this.readyState = 3
    const e = new window.Event('close')
    e.code = code
    this.dispatchEvent(e)
  }
}
globalThis.WebSocket = WSFalso
window.WebSocket = WSFalso
window.confirm = () => true

function requerer(nome) {
  if (nome === 'vue') return Vue
  if (nome === 'lucide-vue-next') return icones
  if (nome === '~/lib/celulares') return lib
  if (nome === lib.NOVNC_RFB) return { __esModule: true, default: RFBFalso }
  throw new Error(`import inesperado: ${nome}`)
}

function compilar(rel, id) {
  const arq = path.resolve(__dirname, rel)
  const { descriptor, errors } = parse(fs.readFileSync(arq, 'utf8'), { filename: arq })
  assert.deepEqual(errors, [])
  const sc = compileScript(descriptor, { id })
  const tp = compileTemplate({ source: descriptor.template.content, filename: arq, id, compilerOptions: { isTS: true, bindingMetadata: sc.bindings } })
  assert.deepEqual(tp.errors, [], rel)
  const tmod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(tp.code))(requerer, tmod, tmod.exports)
  return { codigo: transpile(sc.content), render: tmod.exports.render }
}
const FONTES = {
  pagina: compilar('../pages/celulares.vue', 'celulares'),
  CelularTela: compilar('../components/CelularTela.vue', 'celular-tela'),
  CelularForm: compilar('../components/CelularForm.vue', 'celular-form'),
  PageHeader: compilar('../components/PageHeader.vue', 'page-header'),
}
function carregar(fonte, globais) {
  const nomes = Object.keys(globais)
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...nomes, fonte.codigo)(requerer, mod, mod.exports, ...nomes.map((n) => globais[n]))
  return { ...mod.exports.default, render: fonte.render }
}
const Botao = { props: ['variant', 'size', 'as', 'asChild'], setup: (_, { slots }) => () => Vue.h('button', null, slots.default?.()) }

const CHAVE = 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFakeFakeFakeFakeFakeFakeFakeFakeFakeFake davinci-celular-7'
const celular = (o) => ({
  lojas: null, observacao: null, ativo: true, tem_chave: true, impressao_chave: 'SHA256:falsa', tem_senha_vnc: true, alerta: null,
  online: false, tela_ligada: null, ultimo_sinal_em: null, sessao: null, criado_em: null, atualizado_em: null,
  porta_vnc: 15900 + o.id, porta_ctl: 16900 + o.id, ...o,
})
const LISTA = () => [
  celular({ id: 1, nome: 'Celular Ana', titular: 'Ana Teste', lojas: 'Loja Falsa 1', estado: 'pronto', online: true, ultimo_sinal_em: new Date(Date.now() - 60000).toISOString() }),
  celular({ id: 2, nome: 'Celular Bruno', titular: 'Bruno Teste', estado: 'offline', ultimo_sinal_em: new Date(Date.now() - 3 * 3600000).toISOString(), vpn_suspeita: { quando: '2026-12-09T17:05:00Z', loja: 'Loja Falsa 2' } }),
  celular({ id: 3, nome: 'Celular Carla', titular: 'Carla Teste', estado: 'em_uso', online: true, sessao: { por: 'Outra Pessoa', desde: '2026-12-09T17:02:00Z', estado: 'ativa', minha: false } }),
  celular({ id: 4, nome: 'Celular Davi', titular: 'Davi Teste', estado: 'sem_chave', tem_chave: false, impressao_chave: null, tem_senha_vnc: false }),
  celular({ id: 5, nome: 'Celular Velho', titular: 'Ex Titular', estado: 'inativo', ativo: false }),
  celular({ id: 6, nome: 'Celular Fábio', titular: 'Fábio Teste', estado: 'pronto', online: true, alerta: { quando: '2026-12-09T17:05:00Z', motivo: 'disputa', texto: 'A chave deste celular tentou entrar de outro lugar enquanto ele estava conectado.' } }),
]
const recusa = (status, detail) => Object.assign(new Error(`[API] ${status}`), { statusCode: status, data: { detail } })
const ABERTURA = (id, sp = null) => ({
  ticket: 'TICKETFALSO', senha_vnc: 'Ab3dE6g8', ws_path: `/api/celulares/${id}/tela`, subprotocolos: ['binary', 'tkt.TICKETFALSO'],
  sessao_id: `s${Math.random()}`, ticket_expira_s: 60, sessao_max_s: 1200, ocioso_s: 300, substituiu: false,
  ws_url_sp: sp ? `${sp}/${id}` : null,
})

function servidor() {
  const estado = { lista: LISTA(), chamadas: [], codigo: 'codigo-certo', abrir: null, eventos: [], chavesGravadas: true, sp: null }
  const api = async (url, opts = {}) => {
    const metodo = opts.method ?? 'GET'
    const corpo = opts.body ? structuredClone(opts.body) : undefined
    estado.chamadas.push({ metodo, url, corpo })
    estado.eventos.push(`${metodo} ${url}`)
    if (metodo === 'GET' && url === '/api/celulares') return structuredClone(estado.lista)
    if (metodo === 'GET' && url === '/api/celulares/servidor') {
      return { host: 'app.hadken.com', porta: 2222, usuario: 'tunel', host_key_alias: 'davinci-tunel', chave_servidor: 'ssh-ed25519 AAAAfalsa', known_hosts: 'davinci-tunel ssh-ed25519 AAAAfalsa', arquivo_chaves: 'ok' }
    }
    let m = /^\/api\/celulares\/(\d+)\/abrir$/.exec(url)
    if (m && metodo === 'POST') {
      if (estado.abrir) throw estado.abrir
      if (corpo.password !== estado.codigo) throw recusa(403, { code: 'wrong_password' })
      return ABERTURA(Number(m[1]), estado.sp)
    }
    m = /^\/api\/celulares\/(\d+)\/encerrar$/.exec(url)
    if (m && metodo === 'POST') {
      estado.aoEncerrar?.()
      return { ok: true, parou: true, erro: null, havia_sessao: true }
    }
    const sensivel = corpo && (corpo.chave_publica || corpo.senha_vnc || corpo.liberar_alerta || corpo.ativo === true)
    if (sensivel && corpo.password !== estado.codigo) throw recusa(403, { code: corpo.password ? 'wrong_password' : 'codigo_obrigatorio' })
    if (metodo === 'POST' && url === '/api/celulares') {
      const c = celular({ id: 7, ...corpo, estado: 'nao_sondado', tem_chave: !!corpo.chave_publica, tem_senha_vnc: !!corpo.senha_vnc })
      estado.lista.push(c)
      return c
    }
    m = /^\/api\/celulares\/(\d+)$/.exec(url)
    if (m && metodo === 'PATCH') {
      const c = estado.lista.find((x) => x.id === Number(m[1]))
      Object.assign(c, corpo.ativo === false ? { ativo: false, estado: 'inativo' } : {})
      if (corpo.ativo === true) Object.assign(c, { ativo: true, estado: 'nao_sondado' })
      if (corpo.liberar_alerta) c.alerta = null
      // A chave trocada com o disco do servidor cheio: o banco salvou, o arquivo não.
      return { ...structuredClone(c), chaves_gravadas: corpo.chave_publica ? estado.chavesGravadas : null }
    }
    throw recusa(404, { code: 'nao_existe' })
  }
  return { estado, api }
}

const esperar = async (ms = 0) => {
  if (ms) await new Promise((r) => setTimeout(r, ms))
  for (let i = 0; i < 10; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
const texto = (no) => (no?.textContent ?? '').replace(/\s+/g, ' ').trim()

async function montar({ user = { status: 'active', role: 'admin', celulares: true, celulares_ver: true }, lista } = {}) {
  const srv = servidor()
  if (lista) srv.estado.lista = lista
  let meta = null
  const abortados = []
  const g = {
    definePageMeta: (m) => { meta = m },
    useAuthStore: () => ({ user }),
    abortNavigation: (e) => { abortados.push(e); return 'abortado' },
    createError: (e) => e,
    useApi: () => ({ api: srv.api }),
  }
  const app = Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(carregar(FONTES.pagina, g)) }) })
  app.config.warnHandler = () => {}
  app.component('Button', Botao)
  app.component('PageHeader', carregar(FONTES.PageHeader, {}))
  app.component('CelularTela', carregar(FONTES.CelularTela, { useApi: g.useApi }))
  app.component('CelularForm', carregar(FONTES.CelularForm, { useApi: g.useApi }))
  const el = document.createElement('div')
  document.body.appendChild(el)
  app.mount(el)
  await esperar()
  const $ = (s) => document.querySelector(s)
  const clicar = async (alvo) => {
    const no = typeof alvo === 'string' ? $(alvo) : alvo
    assert.ok(no, `achou ${alvo}`)
    assert.ok(!no.disabled, `${alvo} ligado`)
    no.click()
    await esperar()
  }
  const digitar = async (seletor, valor) => {
    const no = $(seletor)
    assert.ok(no, `achou ${seletor}`)
    no.value = valor
    no.dispatchEvent(new window.Event('input', { bubbles: true }))
    await esperar()
  }
  const enviar = async (seletor) => {
    $(seletor).dispatchEvent(new window.Event('submit', { bubbles: true, cancelable: true }))
    await esperar()
  }
  const cartao = (id) => $(`[data-celular="${id}"]`)
  const noCartao = (id, s) => cartao(id)?.querySelector(s)
  return {
    srv, meta, abortados, $, clicar, digitar, enviar, cartao, noCartao, el,
    chamadas: (metodo, re) => srv.estado.chamadas.filter((c) => c.metodo === metodo && re.test(c.url)),
    fechar: () => { app.unmount(); el.remove(); document.body.innerHTML = '' },
  }
}

;(async () => {
  // ─── lib: abrirLigacao (São Paulo × Alemanha), com o WebSocket de mentira
  {
    const LOCAL = { protocol: 'https:', host: 'app.hadken.com' }
    const AB = { ws_path: '/api/celulares/3/tela', subprotocolos: ['binary', 'tkt.TICKETFALSO'] }
    const SP3 = 'wss://tela-sp.hadken.com/tela/3'
    const DE3 = 'wss://app.hadken.com/api/celulares/3/tela'
    const fabrica = (recusa = () => false) => {
      const feitos = []
      const criar = (url, protocolos) => {
        if (recusa(url)) throw new Error('SecurityError')
        const s = new WSFalso(url, protocolos)
        feitos.push(s)
        return s
      }
      return { feitos, criar, urls: () => feitos.map((s) => s.url) }
    }
    const ligar = (ab, f, extra = {}) => lib.abrirLigacao(ab, { local: LOCAL, criar: f.criar, esperaMs: 50, ...extra })
    const semTicket = (f) => f.feitos.forEach((s) => assert.ok(!s.url.includes('TICKET'), `o ticket não vai no endereço: ${s.url}`))

    // Sem SP (ou endereço estranho): direto a de sempre, conectando, como antes.
    for (const sp of [undefined, null, '', 'https://tela-sp.hadken.com/tela/3', `${SP3}?ticket=x`]) {
      const f = fabrica()
      const lig = await ligar({ ...AB, ws_url_sp: sp }, f)
      assert.equal(lig.via, 'de', String(sp))
      assert.deepEqual(f.urls(), [DE3], String(sp))
      assert.equal(lig.ws, f.feitos[0])
      assert.deepEqual(lig.ws.protocolos, AB.subprotocolos)
      assert.notEqual(lig.ws.protocolos, AB.subprotocolos, 'cópia: a lista da abertura não é a do socket')
      assert.equal(lig.ws.readyState, 0)
    }
    // A SP abriu: usa a SP (aberta), sem abrir a outra.
    {
      const f = fabrica()
      const p = ligar({ ...AB, ws_url_sp: SP3 }, f, { esperaMs: 1000 })
      assert.deepEqual(f.urls(), [SP3], 'a tentativa pela SP sai na hora')
      assert.deepEqual(f.feitos[0].protocolos, AB.subprotocolos, 'os mesmos subprotocolos')
      await esperar(10)
      f.feitos[0].abrir()
      assert.deepEqual(await p, { ws: f.feitos[0], via: 'sp' })
      assert.equal(f.feitos[0].fechados, 0)
      assert.deepEqual(f.urls(), [SP3])
    }
    // A SP recusou antes de abrir (error e depois close 1006): UMA de sempre, com o mesmo ticket.
    {
      const f = fabrica()
      const p = ligar({ ...AB, ws_url_sp: SP3 }, f)
      f.feitos[0].recusar()
      const lig = await p
      assert.equal(lig.via, 'de')
      assert.deepEqual(f.urls(), [SP3, DE3])
      assert.equal(lig.ws, f.feitos[1])
      assert.deepEqual(lig.ws.protocolos, ['binary', 'tkt.TICKETFALSO'])
      semTicket(f)
    }
    // Só o close (sem error) também cai.
    {
      const f = fabrica()
      const p = ligar({ ...AB, ws_url_sp: SP3 }, f)
      f.feitos[0].fechar(1006)
      assert.equal((await p).via, 'de')
      assert.deepEqual(f.urls(), [SP3, DE3])
    }
    // Passou do tempo: fecha a tentativa e cai na de sempre.
    {
      const f = fabrica()
      const lig = await ligar({ ...AB, ws_url_sp: SP3 }, f, { esperaMs: 20 })
      assert.equal(f.feitos[0].fechados, 1, 'fechou a tentativa pela SP')
      assert.equal(lig.via, 'de')
      assert.deepEqual(f.urls(), [SP3, DE3])
    }
    // O navegador recusou o endereço da SP (conteúdo misto, por exemplo): a de sempre.
    {
      const f = fabrica((url) => url.startsWith('wss://tela-sp'))
      const lig = await ligar({ ...AB, ws_url_sp: SP3 }, f)
      assert.equal(lig.via, 'de')
      assert.deepEqual(f.urls(), [DE3])
    }
    // Erro ao criar a de sempre: a promessa falha (a tela mostra o erro, como antes).
    {
      await assert.rejects(ligar(AB, fabrica(() => true)), /SecurityError/)
      const f = fabrica((url) => url === DE3)
      const p = ligar({ ...AB, ws_url_sp: SP3 }, f)
      f.feitos[0].recusar()
      await assert.rejects(p, /SecurityError/)
    }
    // Desistiu no meio da espera (saiu da tela): fecha a tentativa e não abre a outra.
    {
      const f = fabrica()
      const ac = new AbortController()
      const p = ligar({ ...AB, ws_url_sp: SP3 }, f, { sinal: ac.signal, esperaMs: 1000 })
      ac.abort()
      assert.equal(await p, null)
      assert.equal(f.feitos[0].fechados, 1)
      assert.deepEqual(f.urls(), [SP3])
      const f2 = fabrica()
      assert.equal(await ligar({ ...AB, ws_url_sp: SP3 }, f2, { sinal: ac.signal }), null, 'já desistido: nada')
      assert.equal(await ligar(AB, f2, { sinal: ac.signal }), null)
      assert.deepEqual(f2.urls(), [])
    }
    sockets.length = 0
  }

  // ─── quem entra: sem a chave do /me, 404 (como página inexistente)
  {
    const t = await montar()
    const mw = t.meta.middleware[0]
    for (const [user, passa] of [
      [{ role: 'admin', status: 'active', celulares: true, celulares_ver: true }, true],
      [{ role: 'admin', status: 'active', celulares: false, celulares_ver: false }, false],
      [{ role: 'admin', status: 'active' }, false],
      [{ role: 'user', status: 'active', celulares: false, celulares_ver: true }, true], // M-975: só vê
      [{ role: 'admin', status: 'active', celulares: true }, false], // a página lê a `celulares_ver`
      [null, false],
    ]) {
      const r = new Function('useAuthStore', 'abortNavigation', 'createError', `return (${mw.toString()})`)(() => ({ user }), (e) => ({ abortou: e }), (e) => e)({ fullPath: '/celulares' })
      if (passa) assert.equal(r, undefined)
      else assert.equal(r.abortou.statusCode, 404)
    }
    t.fechar()
  }

  // ─── M-975: quem só vê (a caixinha Celulares Ver do grupo). A API manda a lista sem a configuração.
  {
    const CONFIG = ['tem_chave', 'impressao_chave', 'tem_senha_vnc', 'porta_vnc', 'porta_ctl', 'alerta', 'vpn_suspeita', 'chaves_gravadas']
    const semConfig = LISTA().map((c) => ({ ...c, ...Object.fromEntries(CONFIG.map((k) => [k, null])) }))
    const v = await montar({ user: { status: 'active', role: 'user', celulares: false, celulares_ver: true }, lista: semConfig })
    assert.deepEqual(v.abortados, [])
    assert.equal(v.chamadas('GET', /^\/api\/celulares$/).length, 1)
    for (const pedaco of ['Celular Ana', 'nº 1', 'Ana Teste', 'Loja Falsa 1', 'Pronto']) assert.ok(texto(v.cartao(1)).includes(pedaco), pedaco)
    assert.match(texto(v.cartao(2)), /Sem sinal · último sinal há 3 h/)
    assert.match(texto(v.cartao(3)), /Em uso por Outra Pessoa/)
    assert.match(texto(v.$('[data-so-ver]')), /Você vê a lista\. Abrir e configurar os celulares é só do dono e do administrador de confiança\./)
    // Nenhum botão de mexer, nem o preparo; sem a dica "Cole a chave em Editar" nem "Falta a senha da tela".
    for (const acao of ['abrir', 'cadastrar', 'editar', 'encerrar']) assert.equal(v.$(`[data-acao="${acao}"]`), null, acao)
    assert.ok(!texto(v.el).includes('Para preparar um celular'))
    assert.ok(!texto(v.el).includes('Cole a chave em Editar'))
    assert.ok(!texto(v.el).includes('Falta a senha da tela'))
    assert.equal(v.$('[data-vpn]'), null)
    assert.equal(v.$('[data-alerta]'), null)
    // Os desativados aparecem, sem o Editar.
    assert.ok(v.$('[data-inativo="5"]'))
    assert.equal(v.$('[data-inativo="5"] button'), null)
    assert.deepEqual(v.srv.estado.chamadas.map((c) => `${c.metodo} ${c.url}`), ['GET /api/celulares'])
    v.fechar()
  }
  // Quem abre vê o aviso? Não: só quem só vê.
  {
    const d = await montar()
    assert.equal(d.$('[data-so-ver]'), null)
    d.fechar()
  }
  // Lista vazia: quem abre lê o "Cadastre aqui…"; quem só vê, que o dono cadastra.
  {
    const dono = await montar({ lista: [] })
    assert.match(texto(dono.el), /Nenhum celular cadastrado\.\s*Cadastre aqui, depois rode o preparo no Mac com o nº dele\./)
    assert.equal(dono.$('[data-vazio-so-ver]'), null)
    dono.fechar()
    const ve = await montar({ user: { status: 'active', role: 'user', celulares: false, celulares_ver: true }, lista: [] })
    assert.equal(texto(ve.$('[data-vazio-so-ver]')), 'Quando o dono cadastrar, os celulares aparecem aqui.')
    assert.ok(!texto(ve.el).includes('Cadastre aqui'), 'sem o "Cadastre aqui"')
    ve.fechar()
  }

  // ─── a lista
  const t = await montar()
  assert.deepEqual(t.chamadas('GET', /^\/api\/celulares$/).length, 1)
  assert.equal(t.noCartao(1, '[data-bolinha]').dataset.bolinha, 'verde')
  assert.equal(texto(t.noCartao(1, '[data-estado]')), 'Pronto')
  for (const pedaco of ['Celular Ana', 'nº 1', 'Ana Teste', 'Loja Falsa 1']) assert.ok(texto(t.cartao(1)).includes(pedaco), pedaco)
  assert.match(texto(t.cartao(1)), /último sinal há 1 min/)
  assert.equal(t.noCartao(2, '[data-bolinha]').dataset.bolinha, 'cinza')
  assert.match(texto(t.cartao(2)), /Sem sinal · último sinal há 3 h/)
  assert.equal(t.noCartao(2, '[data-acao="abrir"]').disabled, true, 'sem sinal: Abrir desligado')
  // Túnel pela VPN: aviso âmbar com a causa provável e o que fazer no Hiddify (só aviso).
  assert.equal(texto(t.noCartao(2, '[data-vpn]')), `Provável causa: a VPN do Hiddify desviou o túnel do DaVinci para a loja Loja Falsa 2 às 14:05. ${lib.PASSOS_VPN}`)
  assert.match(t.noCartao(2, '[data-vpn]').className, /amber/)
  assert.match(texto(t.cartao(2)), /Celular desligado, sem internet ou fora da tomada\./, 'a dica de sempre continua')
  for (const id of [1, 3, 4, 6]) assert.equal(t.noCartao(id, '[data-vpn]'), null, `sem aviso de VPN no ${id}`)
  assert.equal(t.noCartao(3, '[data-bolinha]').dataset.bolinha, 'verde')
  assert.match(texto(t.noCartao(3, '[data-estado]')), /^Em uso por Outra Pessoa desde 14:02$/)
  assert.equal(t.noCartao(3, '[data-acao="abrir"]'), null, 'em uso por outra pessoa: sem Abrir')
  assert.ok(t.noCartao(3, '[data-acao="encerrar"]'), 'em uso: Encerrar no cartão')
  assert.equal(t.noCartao(1, '[data-acao="encerrar"]'), null)
  assert.match(texto(t.cartao(4)), /Falta a chave/)
  assert.equal(t.noCartao(4, '[data-acao="abrir"]').disabled, true)
  assert.match(texto(t.noCartao(6, '[data-alerta]')), /Chave usada em dois lugares às 14:05/)
  assert.equal(t.noCartao(6, '[data-acao="abrir"]').disabled, true, 'aviso de chave: Abrir desligado')
  assert.equal(t.noCartao(1, '[data-alerta]'), null)
  assert.equal(t.cartao(5), null, 'desativado fora dos cartões')
  assert.ok(t.$('[data-inativo="5"]'), 'desativado na lista de baixo')

  // ─── Abrir: código errado, depois o certo
  await t.clicar(t.noCartao(1, '[data-acao="abrir"]'))
  assert.ok(t.$('[data-janela="codigo"]'))
  await t.digitar('[data-campo="codigo"]', 'errado')
  await t.enviar('[data-janela="codigo"]')
  assert.equal(texto(t.$('[data-erro="abrir"]')), 'Código errado.')
  assert.equal(t.$('[data-campo="codigo"]').value, '', 'o código errado sai do campo')
  t.srv.estado.abrir = recusa(409, { code: 'em_uso', por: 'Outra Pessoa', desde: '2026-12-09T17:02:00Z' })
  await t.digitar('[data-campo="codigo"]', 'codigo-certo')
  await t.enviar('[data-janela="codigo"]')
  assert.equal(texto(t.$('[data-erro="abrir"]')), 'Em uso por Outra Pessoa desde 14:02.')
  t.srv.estado.abrir = recusa(502, { code: 'celular_erro', detalhe: 'nao_ligou' })
  await t.digitar('[data-campo="codigo"]', 'codigo-certo')
  await t.enviar('[data-janela="codigo"]')
  assert.equal(texto(t.$('[data-erro="abrir"]')), 'O celular não ligou a tela (a tela não ligou).')
  // Fora do ar com o túnel pela VPN: a causa provável e o que fazer, na janela do código.
  t.srv.estado.abrir = recusa(502, { code: 'celular_offline', detalhe: 'vpn', vpn: { quando: '2026-12-09T17:05:00Z', loja: 'Loja Falsa 1' } })
  await t.digitar('[data-campo="codigo"]', 'codigo-certo')
  await t.enviar('[data-janela="codigo"]')
  assert.equal(texto(t.$('[data-erro="abrir"]')), `O celular está sem sinal. Provável causa: a VPN do Hiddify desviou o túnel do DaVinci para a loja Loja Falsa 1 às 14:05. ${lib.PASSOS_VPN}`)
  t.srv.estado.abrir = recusa(502, { code: 'celular_offline', detalhe: 'vpn', vpn: { quando: '2026-12-09T17:05:00Z', loja: null } })
  await t.digitar('[data-campo="codigo"]', 'codigo-certo')
  await t.enviar('[data-janela="codigo"]')
  assert.equal(texto(t.$('[data-erro="abrir"]')), `O celular está sem sinal. Provável causa: a VPN do Hiddify desviou o túnel do DaVinci às 14:05. ${lib.PASSOS_VPN}`)
  assert.ok(t.$('[data-janela="codigo"]'), 'a janela fica aberta para tentar de novo')
  t.srv.estado.abrir = null
  await t.digitar('[data-campo="codigo"]', 'codigo-certo')
  await t.enviar('[data-janela="codigo"]')
  const posts = t.chamadas('POST', /\/abrir$/)
  assert.deepEqual(posts.at(-1), { metodo: 'POST', url: '/api/celulares/1/abrir', corpo: { password: 'codigo-certo' } })
  assert.equal(t.$('[data-janela="codigo"]'), null)
  assert.ok(t.$('[data-tela]'), 'a tela abriu')
  let rfb = rfbs.at(-1)
  let ws = sockets.at(-1)
  assert.equal(ws.url, 'ws://localhost/api/celulares/1/tela', 'o ticket não vai no endereço')
  assert.equal(sockets.length, 1, 'sem ws_url_sp: direto a da Alemanha, sem tentar a SP')
  assert.deepEqual(ws.protocolos, ['binary', 'tkt.TICKETFALSO'])
  assert.equal(ws.binaryType, 'arraybuffer')
  assert.equal(rfb.canal, ws, 'o noVNC recebe o WebSocket aberto pela tela')
  assert.equal(rfb.alvo, t.$('[data-alvo]'))
  assert.deepEqual(rfb.opcoes.credentials, { password: 'Ab3dE6g8' })
  assert.equal(rfb.scaleViewport, true, 'ajusta a tela ao espaço')
  assert.equal(rfb.resizeSession, false)
  assert.match(texto(t.$('[data-tela]')), /Ligando a tela/)
  assert.equal(t.$('[data-botao="colar"]').disabled, true, 'antes de conectar, sem mexer')
  rfb.conectar()
  await esperar()
  assert.doesNotMatch(texto(t.$('[data-tela]')), /Ligando a tela/)
  assert.match(texto(t.$('[data-tela] header')), /Celular Ana ?Ana Teste · Fecha em 20 min/)
  // Sem a SP (CELULARES_SP_WS_URL vazio) a barra fica como sempre foi: nada de "via".
  assert.equal(t.$('[data-via]'), null, 'sem ws_url_sp: não houve escolha, sem "via" na barra')
  assert.doesNotMatch(texto(t.$('[data-tela] header')), /via (São Paulo|Alemanha)/)
  assert.equal(rfb.focos > 0, true, 'o teclado vai para o celular')

  // Só olhar
  await t.clicar('[data-botao="so-olhar"]')
  assert.equal(rfb.viewOnly, true)
  assert.equal(t.$('[data-botao="so-olhar"]').getAttribute('aria-pressed'), 'true')
  assert.equal(t.$('[data-botao="android-voltar"]').disabled, true)
  assert.equal(t.$('[data-botao="colar"]').disabled, true)
  assert.match(texto(t.$('[data-tela] footer')), /Só olhando/)
  await t.clicar('[data-botao="so-olhar"]')
  assert.equal(rfb.viewOnly, false)

  // Voltar, Início, Apps abertos
  await t.clicar('[data-botao="android-voltar"]')
  await t.clicar('[data-botao="android-inicio"]')
  await t.clicar('[data-botao="android-apps"]')
  assert.deepEqual(rfb.teclas, [
    [0xff1b, true], [0xff1b, false],
    [0xff50, true], [0xff50, false],
    [0xffe3, true], [0xffe1, true], [0xff1b, true], [0xff1b, false], [0xffe1, false], [0xffe3, false],
  ])
  rfb.teclas.length = 0

  // Colar texto › Digitar no campo (letra por letra) e Copiar no celular
  await t.clicar('[data-botao="colar"]')
  assert.ok(t.$('[data-janela="colar"]'))
  await t.digitar('[data-campo="texto"]', 'Ab@ç')
  await t.enviar('[data-janela="colar"]')
  await esperar(250)
  assert.deepEqual(rfb.teclas, [[0x41, true], [0x41, false], [0x62, true], [0x62, false], [0x40, true], [0x40, false], [0xe7, true], [0xe7, false]])
  assert.deepEqual(rfb.colados, [], 'digitar não usa a área de transferência')
  assert.equal(t.$('[data-janela="colar"]'), null)
  assert.match(texto(t.$('[data-aviso-colar]')), /Digitado/)
  await t.clicar('[data-botao="colar"]')
  await t.digitar('[data-campo="texto"]', 'segredo')
  await t.clicar('[data-botao="copiar"]')
  assert.deepEqual(rfb.colados, ['segredo'])
  assert.match(texto(t.$('[data-aviso-colar]')), /toque e segure/)

  // Encerrar: apaga o copiado, POST /encerrar e só depois fecha a ligação (mesmo em Só olhar).
  await t.clicar('[data-botao="so-olhar"]')
  const antes = t.srv.estado.eventos.length
  const origDisconnect = rfb.disconnect.bind(rfb)
  rfb.disconnect = () => { t.srv.estado.eventos.push('disconnect'); origDisconnect() }
  await t.clicar('[data-botao="encerrar"]')
  assert.deepEqual(rfb.colados, ['segredo', ''], 'apagou o que copiou no celular')
  assert.deepEqual(t.srv.estado.eventos.slice(antes, antes + 2), ['POST /api/celulares/1/encerrar', 'disconnect'])
  assert.equal(t.$('[data-tela]'), null, 'voltou à lista')
  assert.equal(texto(t.$('[data-aviso="ok"]')), 'Encerrado. A tela de Celular Ana parou.')
  assert.equal(document.body.style.overflow, '')

  // A ponte fecha sozinha (sem uso): a frase e o Abrir de novo (pede o código outra vez).
  async function abrirDeNovo(id = 1) {
    await t.clicar(t.noCartao(id, '[data-acao="abrir"]'))
    await t.digitar('[data-campo="codigo"]', 'codigo-certo')
    await t.enviar('[data-janela="codigo"]')
    return [rfbs.at(-1), sockets.at(-1)]
  }
  ;[rfb, ws] = await abrirDeNovo()
  rfb.conectar()
  await esperar()
  const encerrarAntes = t.chamadas('POST', /\/encerrar$/).length
  rfb.cair(4003)
  await esperar()
  assert.equal(texto(t.$('[data-motivo]')), 'Fechou por falta de uso (5 min sem tocar).')
  assert.equal(t.$('[data-botao="encerrar"]'), null)
  await t.clicar('[data-botao="reabrir"]')
  assert.equal(t.$('[data-tela]'), null)
  assert.ok(t.$('[data-janela="codigo"]'), 'Abrir de novo pede o código')
  assert.equal(t.chamadas('POST', /\/encerrar$/).length, encerrarAntes, 'a ponte já parou: sem Encerrar a mais')
  await t.digitar('[data-campo="codigo"]', 'codigo-certo')
  await t.enviar('[data-janela="codigo"]')
  ;[rfb, ws] = [rfbs.at(-1), sockets.at(-1)]
  rfb.conectar()
  await esperar()
  rfb.cair(4503)
  await esperar()
  assert.match(texto(t.$('[data-motivo]')), /O celular caiu/)
  await t.clicar('[data-botao="voltar-lista"]')
  assert.equal(t.chamadas('POST', /\/encerrar$/).length, encerrarAntes, 'caiu depois de conectar: a ponte manda o stop')

  // Não conectou (a ponte nem rodou): ao voltar, a tela manda o Encerrar (a captura não fica ligada).
  ;[rfb, ws] = await abrirDeNovo()
  rfb.cair(1006)
  await esperar()
  assert.equal(texto(t.$('[data-motivo]')), 'Não conectou na tela. Abra de novo.')
  await t.clicar('[data-botao="voltar-lista"]')
  assert.equal(t.chamadas('POST', /\/encerrar$/).length, encerrarAntes + 1)

  // Senha da tela errada (o VNC recusou).
  ;[rfb, ws] = await abrirDeNovo()
  rfb.dispatchEvent(new window.CustomEvent('securityfailure', { detail: { status: 1 } }))
  rfb.cair(1000)
  await esperar()
  assert.match(texto(t.$('[data-motivo]')), /senha da tela não bateu/)
  await t.clicar('[data-botao="voltar-lista"]')

  // Aberta de novo em outra aba: sem "Abrir de novo".
  ;[rfb, ws] = await abrirDeNovo()
  rfb.conectar()
  await esperar()
  rfb.cair(4004)
  await esperar()
  assert.equal(texto(t.$('[data-motivo]')), 'Você abriu este celular em outra aba.')
  assert.equal(t.$('[data-botao="reabrir"]'), null)
  await t.clicar('[data-botao="voltar-lista"]')

  // ─── a ponte de São Paulo (10/12/2026)
  const SP = 'wss://tela-sp.hadken.com/tela'
  // Só microtarefas (nenhum setTimeout): a 1ª mensagem do celular chegaria na próxima volta.
  const microtarefas = async () => { for (let i = 0; i < 30; i++) await Promise.resolve() }
  // Abre com a SP ligada; devolve a tentativa pela SP (ainda conectando).
  async function abrirComSp(tt = t, id = 1) {
    tt.srv.estado.sp = SP
    const nRfb = rfbs.length
    const nSock = sockets.length
    await tt.clicar(tt.noCartao(id, '[data-acao="abrir"]'))
    await tt.digitar('[data-campo="codigo"]', 'codigo-certo')
    await tt.enviar('[data-janela="codigo"]')
    assert.equal(sockets.length, nSock + 1, 'primeiro só a tentativa pela SP')
    const sp = sockets.at(-1)
    assert.equal(sp.url, `${SP}/${id}`, 'SP: o ticket não vai no endereço')
    assert.deepEqual(sp.protocolos, ['binary', 'tkt.TICKETFALSO'], 'SP: os mesmos subprotocolos')
    assert.equal(sp.binaryType, 'arraybuffer')
    assert.equal(rfbs.length, nRfb, 'esperando a SP: o noVNC ainda não nasceu')
    assert.match(texto(tt.$('[data-tela]')), /Ligando a tela/)
    assert.equal(tt.$('[data-via]'), null)
    return { sp, nRfb, nSock }
  }
  // Depois da tentativa pela SP: a da Alemanha, com o MESMO ticket, entregue ao noVNC.
  function caiuNaAlemanha({ nRfb, nSock }) {
    assert.equal(sockets.length, nSock + 2, 'caiu na da Alemanha')
    const de = sockets.at(-1)
    assert.equal(de.url, 'ws://localhost/api/celulares/1/tela')
    assert.deepEqual(de.protocolos, ['binary', 'tkt.TICKETFALSO'], 'o mesmo ticket (a SP não gastou)')
    assert.equal(de.binaryType, 'arraybuffer')
    assert.equal(rfbs.length, nRfb + 1, 'um noVNC só')
    assert.equal(rfbs.at(-1).canal, de)
    assert.equal(texto(t.$('[data-via]')), '· via Alemanha')
    return [rfbs.at(-1), de]
  }

  // A SP abriu: usa a SP, com o noVNC criado na mesma volta do "open" e "via São Paulo".
  {
    const { sp, nRfb, nSock } = await abrirComSp()
    sp.abrir()
    await microtarefas()
    assert.equal(rfbs.length, nRfb + 1, 'o noVNC nasce na mesma volta do "open" da SP')
    rfb = rfbs.at(-1)
    assert.equal(rfb.canal, sp, 'o noVNC recebe a ligação da SP (já aberta)')
    assert.equal(sockets.length, nSock + 1, 'abriu pela SP: não abre a da Alemanha')
    assert.deepEqual(rfb.opcoes.credentials, { password: 'Ab3dE6g8' })
    await esperar()
    assert.equal(texto(t.$('[data-via]')), '· via São Paulo')
    rfb.conectar()
    await esperar()
    assert.match(texto(t.$('[data-tela] header')), /Fecha em 20 min · via São Paulo/)
    // Mesmos códigos de fechamento (a ponte da SP fecha igual à da Alemanha).
    const enc = t.chamadas('POST', /\/encerrar$/).length
    rfb.cair(4002)
    await esperar()
    assert.equal(texto(t.$('[data-motivo]')), 'Passou do tempo máximo (20 min). Abra de novo se precisar.')
    await t.clicar('[data-botao="voltar-lista"]')
    assert.equal(t.chamadas('POST', /\/encerrar$/).length, enc, 'a ponte da SP rodou: ela manda o stop')
  }

  // A SP aceitou mas a Alemanha recusou o ticket (ok:false): fecha com o código dela, sem a outra.
  {
    const { sp, nSock } = await abrirComSp()
    sp.abrir()
    await esperar()
    rfb = rfbs.at(-1)
    const enc = t.chamadas('POST', /\/encerrar$/).length
    rfb.cair(4401)
    await esperar()
    assert.equal(texto(t.$('[data-motivo]')), 'O acesso venceu. Clique em Abrir de novo.')
    assert.equal(sockets.length, nSock + 1, 'aceitou e fechou: não tenta a da Alemanha')
    await t.clicar('[data-botao="voltar-lista"]')
    assert.equal(t.chamadas('POST', /\/encerrar$/).length, enc + 1, 'a ponte nem rodou: a tela manda o Encerrar')
  }

  // A SP recusou antes de abrir (sem túnel lá, 503): cai na da Alemanha com o mesmo ticket.
  {
    const antes = await abrirComSp()
    antes.sp.recusar()
    await esperar()
    ;[rfb, ws] = caiuNaAlemanha(antes)
    rfb.conectar()
    await esperar()
    assert.match(texto(t.$('[data-tela] header')), /Fecha em 20 min · via Alemanha/)
    rfb.cair(4003)
    await esperar()
    assert.equal(texto(t.$('[data-motivo]')), 'Fechou por falta de uso (5 min sem tocar).', 'o 1006 da SP não vira o motivo')
    await t.clicar('[data-botao="voltar-lista"]')
  }

  // A SP demorou mais de 8 s: fecha a tentativa e cai na da Alemanha (relógio de mentira só p/ os 8 s).
  {
    const esperas = []
    const [st, ct] = [globalThis.setTimeout, globalThis.clearTimeout]
    globalThis.setTimeout = (fn, ms, ...a) => (ms === lib.ESPERA_SP_MS ? (esperas.push(fn), { espera: esperas.length }) : st(fn, ms, ...a))
    globalThis.clearTimeout = (id) => (id && id.espera ? undefined : ct(id))
    try {
      const antes = await abrirComSp()
      assert.equal(esperas.length, 1, 'esperando a SP por 8 s')
      await esperar(30)
      assert.equal(rfbs.length, antes.nRfb, 'antes dos 8 s: ainda esperando a SP')
      assert.equal(antes.sp.fechados, 0)
      esperas.shift()()
      await esperar()
      assert.equal(antes.sp.fechados, 1, 'passou de 8 s: fechou a tentativa pela SP')
      ;[rfb, ws] = caiuNaAlemanha(antes)
      rfb.conectar()
      await esperar()
      assert.match(texto(t.$('[data-tela] header')), /via Alemanha/)
      await t.clicar('[data-botao="encerrar"]')
      assert.equal(t.$('[data-tela]'), null)
    } finally {
      globalThis.setTimeout = st
      globalThis.clearTimeout = ct
    }
  }

  // Encerrar enquanto espera a SP: desiste dela e não abre a da Alemanha.
  {
    const { sp, nRfb, nSock } = await abrirComSp()
    const enc = t.chamadas('POST', /^\/api\/celulares\/1\/encerrar$/).length
    let noPost = null
    t.srv.estado.aoEncerrar = () => { noPost = { fechados: sp.fechados, sockets: sockets.length } }
    await t.clicar('[data-botao="encerrar"]')
    await esperar()
    t.srv.estado.aoEncerrar = null
    assert.deepEqual(noPost, { fechados: 1, sockets: nSock + 1 }, 'já no POST /encerrar a tentativa pela SP estava fechada')
    assert.equal(sp.fechados, 1, 'Encerrar na espera: fechou a tentativa pela SP')
    assert.equal(sockets.length, nSock + 1, 'e não abriu a da Alemanha')
    assert.equal(rfbs.length, nRfb)
    assert.equal(t.chamadas('POST', /^\/api\/celulares\/1\/encerrar$/).length, enc + 1)
    assert.equal(t.$('[data-tela]'), null)
  }
  t.srv.estado.sp = null

  // Encerrar pelo cartão (sessão de outra pessoa): confirma e manda.
  await t.clicar(t.noCartao(3, '[data-acao="encerrar"]'))
  assert.equal(t.chamadas('POST', /^\/api\/celulares\/3\/encerrar$/).length, 1)
  assert.match(texto(t.$('[data-aviso="ok"]')), /Celular Carla parou/)

  // ─── cadastro
  await t.clicar('[data-acao="cadastrar"]')
  assert.ok(t.$('[data-janela="celular"]'))
  await t.digitar('[data-campo="nome"]', 'Celular Eva')
  await t.digitar('[data-campo="titular"]', 'Eva Teste')
  await t.digitar('[data-campo="senha"]', 'abc')
  await t.enviar('[data-janela="celular"]')
  assert.match(texto(t.$('[data-erro="form"]')), /6 a 8/)
  assert.equal(t.chamadas('POST', /^\/api\/celulares$/).length, 0, 'senha curta: nem manda')
  await t.digitar('[data-campo="senha"]', '')
  await t.enviar('[data-janela="celular"]')
  assert.deepEqual(t.chamadas('POST', /^\/api\/celulares$/)[0].corpo, { nome: 'Celular Eva', titular: 'Eva Teste', lojas: '', observacao: '', chave_publica: '' })
  assert.equal(t.$('[data-janela="celular"]'), null)
  assert.equal(texto(t.$('[data-aviso="ok"]')), 'Cadastrado: Celular Eva é o nº 7. No preparo, use --id 7.')
  assert.ok(t.cartao(7))

  // Editar: vazio mantém a chave e a senha; a chave colada com quebra de linha vira uma linha.
  await t.clicar(t.noCartao(1, '[data-acao="editar"]'))
  assert.equal(t.$('[data-campo="nome"]').value, 'Celular Ana')
  assert.match(texto(t.$('[data-janela="celular"]')), /SHA256:falsa/)
  await t.digitar('[data-campo="lojas"]', 'Loja Falsa 2')
  await t.enviar('[data-janela="celular"]')
  assert.deepEqual(t.chamadas('PATCH', /^\/api\/celulares\/1$/)[0].corpo, { nome: 'Celular Ana', titular: 'Ana Teste', lojas: 'Loja Falsa 2', observacao: '' })
  await t.clicar(t.noCartao(1, '[data-acao="editar"]'))
  assert.equal(t.$('[data-campo="codigo-form"]'), null, 'sem chave nem senha: sem o código')
  await t.digitar('[data-campo="chave"]', CHAVE.replace(' davinci', '\ndavinci'))
  await t.digitar('[data-campo="senha"]', 'Zz9yX8w7')
  assert.ok(t.$('[data-campo="codigo-form"]'), 'chave/senha: pede o segundo código')
  const patches1 = t.chamadas('PATCH', /^\/api\/celulares\/1$/).length
  await t.enviar('[data-janela="celular"]')
  assert.match(texto(t.$('[data-erro="form"]')), /segundo código/)
  assert.equal(t.chamadas('PATCH', /^\/api\/celulares\/1$/).length, patches1, 'sem o código: nem manda')
  await t.digitar('[data-campo="codigo-form"]', 'errado')
  await t.enviar('[data-janela="celular"]')
  assert.equal(texto(t.$('[data-erro="form"]')), 'Código errado.')
  assert.equal(t.$('[data-campo="codigo-form"]').value, '', 'o código errado sai do campo')
  t.srv.estado.chavesGravadas = false
  await t.digitar('[data-campo="codigo-form"]', 'codigo-certo')
  await t.enviar('[data-janela="celular"]')
  const ultimo = t.chamadas('PATCH', /^\/api\/celulares\/1$/).at(-1).corpo
  assert.equal(ultimo.chave_publica, CHAVE)
  assert.equal(ultimo.senha_vnc, 'Zz9yX8w7')
  assert.equal(ultimo.password, 'codigo-certo')
  assert.match(texto(t.$('[data-aviso="erro"]')), /NÃO gravou o arquivo de chaves/, 'arquivo de chaves não gravado: aviso vermelho')
  t.srv.estado.chavesGravadas = true

  // Aviso de chave em dois lugares: Editar › "Já conferi" pede o código e libera o Abrir.
  await t.clicar(t.noCartao(6, '[data-acao="editar"]'))
  assert.match(texto(t.$('[data-alerta-form]')), /tentou entrar de outro lugar/)
  t.$('[data-campo="liberar"]').click()
  await esperar()
  await t.digitar('[data-campo="codigo-form"]', 'codigo-certo')
  await t.enviar('[data-janela="celular"]')
  const lib6 = t.chamadas('PATCH', /^\/api\/celulares\/6$/).at(-1).corpo
  assert.equal(lib6.liberar_alerta, true)
  assert.equal(lib6.password, 'codigo-certo')
  await esperar()
  assert.equal(t.noCartao(6, '[data-alerta]'), null)
  assert.equal(t.noCartao(6, '[data-acao="abrir"]').disabled, false)

  // Reativar pede o código no próprio botão.
  await t.clicar('[data-inativo="5"] [data-acao="editar"]')
  assert.ok(t.$('[data-campo="codigo-form"]'), 'desativado: o campo do código já aparece')
  const patches5 = t.chamadas('PATCH', /^\/api\/celulares\/5$/).length
  await t.clicar('[data-acao="reativar"]')
  assert.match(texto(t.$('[data-erro="form"]')), /segundo código para reativar/)
  assert.equal(t.chamadas('PATCH', /^\/api\/celulares\/5$/).length, patches5)
  await t.digitar('[data-campo="codigo-form"]', 'codigo-certo')
  await t.clicar('[data-acao="reativar"]')
  assert.deepEqual(t.chamadas('PATCH', /^\/api\/celulares\/5$/).at(-1).corpo, { ativo: true, password: 'codigo-certo' })

  // Desativar (confirma).
  await t.clicar(t.noCartao(2, '[data-acao="editar"]'))
  await t.clicar('[data-acao="desativar"]')
  assert.deepEqual(t.chamadas('PATCH', /^\/api\/celulares\/2$/).at(-1).corpo, { ativo: false })

  // Sair da página com a tela aberta: fecha a ligação (a ponte manda o stop), sem POST a mais.
  ;[rfb, ws] = await abrirDeNovo()
  rfb.conectar()
  await esperar()
  const encerrarFinal = t.chamadas('POST', /\/encerrar$/).length
  t.fechar()
  assert.equal(rfb.desligou, 1)
  assert.equal(t.chamadas('POST', /\/encerrar$/).length, encerrarFinal)

  // Saiu da página esperando a SP: fecha a tentativa e não abre a da Alemanha.
  {
    const t2 = await montar()
    const { sp, nSock } = await abrirComSp(t2)
    t2.fechar()
    await esperar()
    assert.equal(sp.fechados, 1)
    assert.equal(sockets.length, nSock + 1)
  }

  console.log('celulares-sfc: ok')
  process.exit(0)
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
