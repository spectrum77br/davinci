// node tests/envios-threema-edicao-sfc.cjs — Cadastros › Envios Threema, edição (tarefa 16, C7).
// Sem rede e sem dado real:
//  - lib/enviosThreema: a confirmação ao desligar (com o que acontece com os
//    avisos), a do teste, o formato do Threema e o aviso de Usuários;
//  - a gaveta: envio do Mac editável (o seletor de Pessoas, Grupos e
//    Contatos externos; desligar pede confirmação; o PATCH só leva o que
//    mudou); envio do servidor não migrado só leitura e SEM "Mandar teste"
//    (seria envio novo para a lista antiga); item 1 (migrado) com o teste,
//    sem interruptor e com a lista de cada regra;
//  - a página: as abas Envios | Grupos | Contatos externos e o botão de
//    emergência;
//  - o seletor, os grupos (409 em uso) e os contatos (ID no formato);
//  - Usuários: o formato do Threema e o aviso antes de suspender/excluir.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText

function sfc(rel) {
  const filename = path.resolve(__dirname, rel)
  const fonte = fs.readFileSync(filename, 'utf8')
  const { descriptor, errors } = parse(fonte, { filename })
  assert.deepEqual(errors, [], rel)
  const tpl = compileTemplate({ source: descriptor.template.content, filename, id: path.basename(rel), compilerOptions: { isTS: true } })
  assert.deepEqual(tpl.errors, [], `${rel}: template compila`)
  compileScript(descriptor, { id: path.basename(rel) })
  return { descriptor, fonte, filename }
}

const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const libs = new Map()
let montadosAtual = []
const vueDoTeste = { ...Vue, onMounted: (fn) => montadosAtual.push(fn), onBeforeUnmount: () => {} }
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'vue') return vueDoTeste
  // M-558: os painéis de Grupos e Contatos usam a peça de seleção (composables/useSelecaoLote).
  const m = /^~\/(lib|composables)\/(.+)$/.exec(nome)
  if (!m) return require(nome)
  if (!libs.has(nome)) {
    const exp = {}
    const fonte = fs.readFileSync(path.resolve(__dirname, '..', m[1], `${m[2]}.ts`), 'utf8')
    new Function('exports', 'require', transpile(fonte))(exp, requerer)
    libs.set(nome, exp)
  }
  return libs.get(nome)
}
const lib = requerer('~/lib/enviosThreema')
const semComentarios = (html) => html.replace(/<!--[\s\S]*?-->/g, '')
const esperar = () => new Promise((r) => setTimeout(r, 0))

// O setup de verdade fora de um app e o HTML de um app SSR com o MESMO estado.
// Um componente filho de verdade (template dentro do setup), para a gaveta
// mostrar o seletor.
function componente(rel) {
  const { descriptor } = sfc(rel)
  const script = compileScript(descriptor, { id: path.basename(rel), inlineTemplate: true })
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(script.content))(requerer, mod, mod.exports)
  return mod.exports.default
}
const SELETOR = componente('../components/EnviosThreemaSeletor.vue')
// M-416 (03/12/2026): o topo de Cadastros desenha as fileiras e a barra (o de verdade está travado
// em tests/envios-threema-sfc.cjs).
const TOPO = { setup: (_, { slots }) => () => Vue.h('div', [slots.default?.(), slots.barra?.()]) }

function montar(rel, { responder, props = {}, query = {}, user = { role: 'admin' }, componentes = { EnviosThreemaSeletor: SELETOR, CadastrosTopo: TOPO } }) {
  const { descriptor, filename } = sfc(rel)
  const script = compileScript(descriptor, { id: path.basename(rel), inlineTemplate: false })
  const tpl = compileTemplate({ source: descriptor.template.content, filename, id: path.basename(rel), compilerOptions: { isTS: true, bindingMetadata: script.bindings } })
  const chamadas = []
  const montados = []
  montadosAtual = montados
  const route = Vue.reactive({ query: { ...query } })
  const emitidos = []
  const g = {
    definePageMeta: () => {},
    useRoute: () => route,
    useRouter: () => ({ replace: ({ query: q }) => { route.query = { ...q } } }),
    useAuthStore: () => ({ user }),
    useIsAdmin: () => Vue.computed(() => user?.role === 'admin'),
    useApi: () => ({
      api: async (url, opts = {}) => {
        chamadas.push({ url, method: opts.method || 'GET', query: { ...(opts.query || {}) }, body: opts.body })
        return structuredClone(await responder(url, opts))
      },
    }),
  }
  const nomes = Object.keys(g)
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...nomes, transpile(script.content))(requerer, mod, mod.exports, ...nomes.map((n) => g[n]))
  const tmod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(tpl.code))(requerer, tmod, tmod.exports)
  const comp = mod.exports.default
  const propsReativas = Vue.reactive({ ...props })
  const bruto = comp.setup(propsReativas, { emit: (n, ...a) => emitidos.push([n, ...a]), expose: () => {}, attrs: {}, slots: {} })
  const estado = Vue.proxyRefs(bruto)
  const filho = { ...comp, render: tmod.exports.render, setup: () => bruto }
  async function html() {
    const a = Vue.createSSRApp({ render: () => Vue.h(filho, { ...propsReativas }) })
    a.config.warnHandler = () => {}
    for (const [n, c] of Object.entries(componentes)) a.component(n, c)
    return semComentarios(await renderToString(a))
  }
  return { html, estado, chamadas, route, props: propsReativas, emitidos, async montar() { for (const fn of montados) await fn(); await esperar() } }
}

const confirmacoes = []
let responderConfirm = true
globalThis.confirm = (t) => { confirmacoes.push(t); return responderConfirm }

// ---------------------------------------------------------------- dados falsos
const PESSOAS = {
  usuarios: [
    { id: 'u-h', nome: 'harry potter', email: 'h@x', admin: false, tem_threema: true, valido: true, aviso: null },
    { id: 'u-sem', nome: 'Sem Threema', email: 's@x', admin: false, tem_threema: false, valido: false, aviso: 'Sem Threema sem Threema' },
  ],
  grupos: [{ id: 'g-1', nome: 'Estoque e NF', descricao: null, membros: [{ tipo: 'usuario', id: 'u-h', nome: 'harry potter', valido: true, aviso: null }], usado_em: [{ chave: 'devolucoes.codigos_ml_tuta', nome: 'Códigos' }] }],
  contatos: [
    { id: 'c-r', nome: 'Roma', threema_id: 'VB…', ativo: true, origem: 'migracao', observacao: null, usado_em: [], e_de_usuario: null },
    { id: 'c-x', nome: 'Antigo', threema_id: 'XX…', ativo: false, origem: 'tela', observacao: null, usado_em: [], e_de_usuario: null },
  ],
}
const BASE = {
  painel: 'Devoluções', aba: null, descricao: 'x', frequencia_tipo: 'horario', frequencia_texto: '08:00',
  remetente: null, gerenciado: true, migrado: false, fatia: 'mac', interruptor: 'proprio', ao_desligar: 'acumula',
  ao_desligar_texto: 'ao religar, os pendentes saem de uma vez', escopo_tipo: null, por_que_nao_edita: null,
  onde_configurar: '.env do Mac (DEVOL_CODIGOS_THREEMA_TO)', tem_reaviso: false, reaviso_horas: null, ativo: true,
  ativo_texto: 'ligado (segue o interruptor de hoje)', ativo_cadastro: null, ativo_alterado_por: null, ativo_alterado_em: null,
  observacao: null, semeado_em: null, depende_de: [], ultimo: null, situacao: 'mac_env', situacoes: ['mac_env'], faixas: [],
  destinatarios: [], antes: null, regras: [], emergencia: { usar_legado: false, alterado_por: null, alterado_em: null, env_desligado: false },
}
// Até a C13 o Mac usa a lista e o liga/desliga dele: aqui só a lista se edita.
const MAC = {
  ...BASE, chave: 'devolucoes.codigos_ml_tuta', nome: 'Códigos de devolução do ML', onde_roda: 'mac', editavel: true, desligavel: false,
  por_que_nao_desliga: 'Quem liga e desliga este aviso hoje é o próprio Mac: o Ligado daqui passa a valer quando o Mac ler o Cadastro.',
  ativo_texto: 'ligado no Mac (quem liga e desliga é o próprio Mac)',
  quem_recebe: { via: 'mac_env', motivo: null, fonte: '.env do Mac (DEVOL_CODIGOS_THREEMA_TO)', nomes: [], avisos: [], total: 0 },
}
// Depois que o Mac lê o Cadastro (via=cadastro no registro), o Ligado vale.
const MAC_LE = {
  ...MAC, desligavel: true, por_que_nao_desliga: null, ativo_texto: 'ligado',
  quem_recebe: { ...MAC.quem_recebe, via: 'cadastro', nomes: [{ nome: 'harry potter', tipo: 'usuario' }], total: 1 },
  destinatarios: [{ tipo: 'usuario', id: 'u-h', nome: 'harry potter', valido: true, aviso: null }],
}
const SERVIDOR = {
  ...BASE, chave: 'logistica.informar', painel: 'Logística', nome: 'Informar da Logística', onde_roda: 'servidor', remetente: 'logistica',
  editavel: false, desligavel: true, fatia: 'F2', ao_desligar: 'recusa', ao_desligar_texto: 'o botão recusa o envio enquanto estiver desligado',
  por_que_nao_edita: 'Ainda usa a configuração antiga. Para mudar quem recebe: Logística › Informar.',
  quem_recebe: { via: 'legado', motivo: 'nao_migrado', fonte: "Informar 'logistica'", nomes: [{ nome: 'harry potter', tipo: 'usuario' }, { nome: 'heisenberg', tipo: 'usuario' }], avisos: [], total: 2 },
}
const ITEM1 = {
  ...SERVIDOR, chave: 'logistica.mensagem_regra', nome: 'Mensagem da regra de status', migrado: true, editavel: true, desligavel: false,
  interruptor: 'fixo', ao_desligar: '—', ao_desligar_texto: '', escopo_tipo: 'regra_status', por_que_nao_edita: null,
  quem_recebe: { via: 'cadastro', motivo: null, fonte: null, nomes: [{ nome: 'harry potter', tipo: 'usuario' }], avisos: [], total: 1 },
  destinatarios: [{ tipo: 'usuario', id: 'u-h', nome: 'harry potter', valido: true, aviso: null }],
  regras: [{ id: 'r1', plataforma: null, status_plataforma: 'Extraviado', tem_mensagem: true, mensagem: 'Confira', usa_padrao: true, antes: { nomes: [], avisos: [] }, cadastro: [] }],
}
const SEM_LOTES = { items: [], mais: false }

;(async () => {
  // ---------------------------------------------------------------- lib
  {
    assert.equal(lib.textoConfirmarDesligar(MAC), 'Desligar "Códigos de devolução do ML"?\nEnquanto estiver desligado, ao religar, os pendentes saem de uma vez.')
    assert.equal(
      lib.textoConfirmarDesligar({ nome: 'X', ao_desligar: 'descarta', ao_desligar_texto: 'os avisos deste período se perdem' }),
      'Desligar "X"?\nEnquanto estiver desligado, os avisos deste período se perdem.',
    )
    assert.equal(lib.textoConfirmarTeste(SERVIDOR), 'Mandar "[TESTE] Informar da Logística" pelo Threema agora para: harry potter, heisenberg?')
    for (const ok of ['ABCD1234', ' abcd1234 ', '*ABC1234']) assert.ok(lib.threemaIdValido(ok), ok)
    for (const ruim of ['', 'ABC', 'ABCD12345', 'ABCD-123', '**ABC123']) assert.ok(!lib.threemaIdValido(ruim), ruim)
    assert.equal(lib.normalizarThreema(' abcd1234 '), 'ABCD1234')
    // O aviso vai por via. Configuração antiga: a lista guarda o ID — ela
    // CONTINUA recebendo depois de suspender (nunca "param de chegar"), e o
    // aviso diz onde tirar. "Única" só no que já lê o Cadastro.
    const r = {
      usuario: { id: 'u', nome: 'cairo sa', tem_threema: true },
      envios: [
        { chave: 'a', nome: 'Prazo de contestação', painel: 'Devoluções', onde_roda: 'servidor', via: 'legado', unico: false, grupo: null, onde: 'lista fixa no servidor, só o técnico muda (.env do servidor: THREEMA_RECIPIENTS)' },
        { chave: 'b', nome: 'Kit', painel: 'Controle de Estoque', onde_roda: 'servidor', via: 'legado', unico: false, grupo: null, onde: 'Controle de Estoque › Informar' },
        { chave: 'c', nome: 'Relatório da noite', painel: 'Chamados', onde_roda: 'mac', via: 'mac_env', unico: false, grupo: null },
        { chave: 'd', nome: 'Vigia migrado', painel: 'Logística', onde_roda: 'servidor', via: 'cadastro', unico: true, grupo: null },
      ],
      total: 4, unicos: 1, pela_configuracao_antiga: 2, envios_do_mac_no_env: 9,
    }
    const t = lib.textoAvisoPessoa(r, 'suspender esta pessoa')
    assert.match(t, /^cairo sa recebe 3 envios do Threema\./, 'o do Mac (lista de lá) não conta')
    assert.match(t, /Em 1 ela é a única da lista: esses avisos deixam de chegar a qualquer pessoa — Vigia migrado\./)
    assert.match(t, /2 usam a configuração antiga \(Prazo de contestação, Kit\): o ID dela continua nessas listas e ela CONTINUA recebendo \(suspender aqui não tira\)\./)
    assert.match(t, /Para tirar: Controle de Estoque › Informar; lista fixa no servidor, só o técnico muda \(THREEMA_RECIPIENTS\)\./)
    // os robôs da Ouvidoria e as listas fixas viram uma linha cada
    const varios = {
      ...r,
      envios: [
        ...['Vigia A', 'Vigia B'].map((n) => ({ chave: n, nome: n, painel: 'Ouvidoria', onde_roda: 'servidor', via: 'legado', unico: false, grupo: null, onde: `Ouvidoria › Robôs › ${n} › Avisar (sem ninguém, o .env do servidor)` })),
        { chave: 'x', nome: 'X', painel: 'P', onde_roda: 'servidor', via: 'legado', unico: false, grupo: null, onde: 'lista fixa no servidor, só o técnico muda (.env do servidor: TIKTOK_REEMBOLSO_THREEMA_RECIPIENTS / NF_SEM_ESTOQUE_THREEMA_RECIPIENTS)' },
        { chave: 'y', nome: 'Y', painel: 'P', onde_roda: 'servidor', via: 'legado', unico: false, grupo: null, onde: 'lista fixa no servidor, só o técnico muda (.env do servidor: NF_SEM_ESTOQUE_THREEMA_RECIPIENTS)' },
      ],
    }
    assert.match(lib.textoAvisoPessoa(varios, 'x'), /Para tirar: Ouvidoria › Robôs › Avisar de 2 robôs; lista fixa no servidor, só o técnico muda \(TIKTOK_REEMBOLSO_THREEMA_RECIPIENTS, NF_SEM_ESTOQUE_THREEMA_RECIPIENTS\)\./)
    assert.match(t, /Fora isso, 9 envios do Mac ainda usam a lista do próprio Mac: o DaVinci não sabe se ela está lá\./)
    assert.match(t, /\nA lista completa: Cadastros › Threema › "Só os envios de cairo sa"\.\n/)
    assert.match(t, /Quer mesmo suspender esta pessoa\?$/)
    assert.ok(!/param de chegar/.test(t))
    assert.match(lib.textoAvisoPessoa(r, 'apagar o Threema'), /\(apagar o Threema aqui não tira\)/)
    assert.match(lib.textoAvisoPessoa(r, 'excluir (desabilitar) este usuário'), /\(excluir aqui não tira\)/)
    assert.match(lib.textoAvisoPessoa(r, 'trocar o Threema'), /o ID antigo dela continua nessas listas: os avisos seguem indo para ele, não para o novo\./)
    assert.equal(lib.textoAvisoPessoa({ ...r, envios: [], total: 0, unicos: 0, pela_configuracao_antiga: 0 }, 'x'), null)
    assert.equal(lib.textoAvisoPessoa({ ...r, envios: [r.envios[2]], total: 1, unicos: 0, pela_configuracao_antiga: 0 }, 'x'), null, 'só o Mac: nada a perguntar')
    // item 1: a pessoa só no 👤 de uma regra — o aviso diz qual
    const soRegra = {
      ...r,
      envios: [{ chave: 'logistica.mensagem_regra', nome: 'Mensagem da regra', painel: 'Logística', onde_roda: 'servidor', via: 'legado', unico: false, grupo: null, regras: ['Extraviado'], onde: 'Logística › Status: o 👤 de cada regra' }],
      total: 1, unicos: 0, pela_configuracao_antiga: 1, envios_do_mac_no_env: 0,
    }
    const tr = lib.textoAvisoPessoa(soRegra, 'x')
    assert.match(tr, /1 usa a configuração antiga \(Mensagem da regra \(regra Extraviado\)\)/)
    assert.ok(!/Fora isso/.test(tr))
    // várias regras: só a contagem (o nome de uma regra pode ser enorme)
    const duas = { ...soRegra, envios: [{ ...soRegra.envios[0], regras: ['A | B | C', 'D | E'] }] }
    assert.match(lib.textoAvisoPessoa(duas, 'x'), /\(Mensagem da regra \(2 regras\)\)/)
    // configuração antiga: até 4 nomes e "e mais N"
    const muitos = { ...soRegra, envios: ['a', 'b', 'c', 'd', 'e', 'f'].map((n) => ({ ...soRegra.envios[0], chave: n, nome: n, regras: [] })) }
    assert.match(lib.textoAvisoPessoa(muitos, 'x'), /6 usam a configuração antiga \(a, b, c, d e mais 2\)/)
    // contato externo: o Cadastro e a configuração antiga dizem coisas diferentes
    const roma = {
      nome: 'Roma',
      usado_em: [
        { chave: 'x', nome: 'Grupo A' },
        { chave: 'ouvidoria.vigia_correios', nome: 'Correios · configuração antiga', legado: true },
      ],
    }
    // M-558: a confirmação do "desativar" da linha virou a janela "Desativar selecionados" (o
    // aviso antes: "vai parar de receber por elas") e o aviso de hoje no resultado (depois).
    const antes = lib.avisosDesativarContato({ ...roma, ativo: true })
    assert.equal(antes[0], 'Roma está em 1 lista(s): vai parar de receber por elas.')
    assert.match(antes[1], /^Roma recebe hoje pela configuração antiga \(Correios · configuração antiga\): desativado, continua recebendo por lá, mas some do seletor/)
    assert.equal(antes.length, 2)
    assert.deepEqual(lib.avisosDesativarContato({ ...roma, ativo: false }), [], 'inativo: fica de fora, sem aviso')
    assert.deepEqual(lib.avisosDesativarContato({ ...roma, ativo: true, usado_em: [] }), [], 'sem uso: sem aviso')
    const depois = lib.notaDesativadoContato(roma)
    assert.match(depois, /^está em 1 lista\(s\): desativado, para de receber por elas\. recebe hoje pela configuração antiga \(Correios · configuração antiga\): desativado, continua recebendo por lá/)
    assert.ok(!/lista\(s\)/.test(lib.notaDesativadoContato({ ...roma, usado_em: [roma.usado_em[1]] })), 'só antiga: sem o "para de receber"')
    assert.equal(lib.notaDesativadoContato({ ...roma, usado_em: [] }), '')
  }

  // ---------------------------------------------------------------- gaveta: envio do Mac
  {
    let detalhe = MAC
    const m = montar('../components/EnviosThreemaGaveta.vue', {
      props: { chave: MAC.chave, regra: null },
      responder: (url, opts) => {
        if (url === '/api/threema/pessoas') return PESSOAS
        if (url.endsWith('/registros')) return SEM_LOTES
        if (opts.method === 'PATCH') {
          detalhe = { ...MAC, destinatarios: [{ tipo: 'usuario', id: 'u-h', nome: 'harry potter', valido: true, aviso: null }], avisos_da_edicao: ['O Mac ainda usa o .env: esta lista passa a valer quando o Mac ler o Cadastro.'] }
          return detalhe
        }
        return detalhe
      },
    })
    await esperar(); await esperar(); await esperar()
    assert.ok(m.chamadas.some((c) => c.url === '/api/threema/pessoas'), 'o editável carrega as pessoas')
    let html = await m.html()
    assert.match(html, /data-bloco="edicao"/)
    assert.match(html, /O Mac ainda usa o \.env: esta lista passa a valer quando o Mac ler o Cadastro\./)
    assert.match(html, /data-bloco="pessoas"[\s\S]*data-bloco="grupos"[\s\S]*data-bloco="contatos"/, 'os três blocos')
    assert.match(html, /<button[^>]*disabled[^>]*data-pessoa="u-sem"/, 'sem Threema: apagado')
    assert.match(html, /to="\/usuarios\?editar=u-sem"[^>]*>[^<]*Sem Threema sem Threema: acertar/, 'com o link para acertar em Cadastros › Usuários (o Editar da pessoa)')
    assert.ok(!/Antigo/.test(html), 'contato inativo não aparece para escolher')
    assert.ok(!/data-acao="testar"/.test(html), 'o envio do Mac não tem teste daqui')
    assert.match(html, /data-acao="salvar"[^>]*disabled|disabled[^>]*data-acao="salvar"/, 'sem mudança, Salvar fica apagado')

    // até o Mac ler o Cadastro, o liga/desliga é dele: sem a caixa Ligado
    assert.ok(!/data-campo="ativo"/.test(html), 'Mac no .env: sem o Ligado')
    assert.match(html, /data-sem-interruptor[^>]*>\s*Quem liga e desliga este aviso hoje é o próprio Mac/)
    assert.match(html, /ligado no Mac \(quem liga e desliga é o próprio Mac\)/)
    assert.match(html, /O Mac ainda não registra os envios aqui/)
    // a lista se edita (vale depois da C13), sem pergunta
    m.estado.form.lista = [{ tipo: 'usuario', id: 'u-h', nome: 'harry potter' }]
    const nConfirm = confirmacoes.length
    await m.estado.salvar()
    assert.equal(confirmacoes.length, nConfirm, 'mudar a lista não pergunta')
    const patch = m.chamadas.find((c) => c.method === 'PATCH')
    assert.equal(patch.url, '/api/threema/envios/devolucoes.codigos_ml_tuta')
    assert.deepEqual(patch.body, { destinatarios: [{ tipo: 'usuario', id: 'u-h' }] }, 'só o que mudou')
    assert.deepEqual(m.emitidos.at(-1), ['mudou'])
    assert.match(m.estado.msg, /^Salvo\. O Mac ainda usa o \.env/)
    assert.equal(m.estado.temMudanca, false)
    // observação sozinha
    m.estado.form.observacao = ' confere o ID '
    await m.estado.salvar()
    assert.deepEqual(m.chamadas.filter((c) => c.method === 'PATCH').at(-1).body, { observacao: 'confere o ID' })
  }

  // ---------------------------------------------------------------- gaveta: Mac que já lê o Cadastro
  {
    let detalhe = MAC_LE
    const m = montar('../components/EnviosThreemaGaveta.vue', {
      props: { chave: MAC_LE.chave, regra: null },
      responder: (url, opts) => {
        if (url === '/api/threema/pessoas') return PESSOAS
        if (url.endsWith('/registros')) return SEM_LOTES
        if (opts.method === 'PATCH') {
          detalhe = { ...MAC_LE, ativo: false, ativo_texto: 'desligado', avisos_da_edicao: [] }
          return detalhe
        }
        return detalhe
      },
    })
    await esperar(); await esperar(); await esperar()
    const html = await m.html()
    assert.match(html, /data-campo="ativo"/)
    assert.ok(!/O Mac ainda usa o \.env: esta lista/.test(html), 'já lê o Cadastro: sem o aviso azul')
    assert.match(html, /Se desligar: ao religar, os pendentes saem de uma vez\./)
    // desligar pede confirmação; recusar não grava
    m.estado.form.ativo = false
    responderConfirm = false
    await m.estado.salvar()
    assert.equal(confirmacoes.at(-1), lib.textoConfirmarDesligar(MAC_LE))
    assert.ok(!m.chamadas.some((c) => c.method === 'PATCH'))
    // fechar com mudança não salva pergunta antes (e recusar mantém aberta)
    m.estado.fechar()
    assert.equal(confirmacoes.at(-1), 'Descartar as mudanças que não foram salvas?')
    assert.equal(m.emitidos.length, 0)
    responderConfirm = true
    await m.estado.salvar()
    assert.deepEqual(m.chamadas.find((c) => c.method === 'PATCH').body, { ativo: false })
    assert.equal(m.estado.msg, 'Salvo.')
    // sem mudança, fecha sem perguntar
    const n = confirmacoes.length
    m.estado.fechar()
    assert.equal(confirmacoes.length, n)
    assert.deepEqual(m.emitidos.at(-1), ['fechar'])
  }

  // ---------------------------------------------------------------- gaveta: servidor não migrado
  {
    const m = montar('../components/EnviosThreemaGaveta.vue', {
      props: { chave: SERVIDOR.chave, regra: null },
      responder: (url, opts) => {
        if (url.endsWith('/registros')) return SEM_LOTES
        return SERVIDOR
      },
    })
    await esperar(); await esperar()
    assert.ok(!m.chamadas.some((c) => c.url === '/api/threema/pessoas'), 'só leitura não carrega o seletor')
    const html = await m.html()
    assert.ok(!/data-bloco="edicao"/.test(html), 'não migrado: sem edição')
    assert.match(html, /data-so-leitura[^>]*>Ainda usa a configuração antiga\. Para mudar quem recebe: Logística › Informar\./)
    assert.ok(!/data-acao="testar"/.test(html), 'não migrado: sem teste (seria envio novo para a lista antiga)')
    assert.equal(m.estado.podeTestar, false)
  }

  // ---------------------------------------------------------------- gaveta: item 1 migrado
  {
    const m = montar('../components/EnviosThreemaGaveta.vue', {
      props: { chave: ITEM1.chave, regra: 'r1' },
      responder: (url, opts) => {
        if (url === '/api/threema/pessoas') return PESSOAS
        if (url.endsWith('/teste')) return { enviados: ['harry potter'], falharam: ['heisenberg'], remetente: 'logistica' }
        if (url.endsWith('/registros')) return SEM_LOTES
        return ITEM1
      },
    })
    await esperar(); await esperar(); await esperar()
    let html = await m.html()
    // migrado: o teste confere a lista daqui
    assert.match(html, /data-acao="testar"/)
    await m.estado.testar()
    assert.equal(confirmacoes.at(-1), lib.textoConfirmarTeste(ITEM1))
    const post = m.chamadas.find((c) => c.method === 'POST')
    assert.equal(post.url, '/api/threema/envios/logistica.mensagem_regra/teste')
    assert.equal(m.estado.msg, 'Teste enviado (remetente logistica) para: harry potter. Não chegou para: heisenberg.')
    html = await m.html()
    assert.match(html, /data-sem-interruptor[^>]*>\s*Sem interruptor: quem liga e desliga é a Mensagem de cada regra\./)
    assert.ok(!/data-campo="ativo"/.test(html), 'item 1 sem o liga/desliga')
    assert.match(html, /Quem recebe \(padrão\)/)
    assert.match(html, /data-regra="r1"[\s\S]*Lista própria/)
    m.estado.editarRegra(ITEM1.regras[0])
    m.estado.listaRegra = [{ tipo: 'contato', id: 'c-r', nome: 'Roma' }]
    await m.estado.salvarRegra(ITEM1.regras[0])
    const put = m.chamadas.find((c) => c.method === 'PUT')
    assert.equal(put.url, '/api/threema/envios/logistica.mensagem_regra/regras/r1')
    assert.deepEqual(put.body, { destinatarios: [{ tipo: 'contato', id: 'c-r' }] })
    await m.estado.salvarRegra(ITEM1.regras[0], true)
    assert.equal(m.chamadas.at(-1).method, 'DELETE')
  }

  // ---------------------------------------------------------------- a página: abas e emergência
  {
    const LISTA = {
      gerado_em: 'x', emergencia: { usar_legado: false, alterado_por: null, alterado_em: null, env_desligado: false },
      paineis: ['Logística'], contagem: {}, total: 60, envios: [SERVIDOR], pessoa: null,
    }
    const m = montar('../pages/envios-threema.vue', { responder: () => LISTA })
    await m.montar()
    let html = await m.html()
    assert.match(html, /aria-current="page"[^>]*>Envios<\/button>/)
    assert.match(html, />Contatos externos<\/button>/)
    assert.match(html, /data-acao="emergencia"[^>]*>Ligar a emergência</)
    m.estado.trocarAba('grupos')
    assert.equal(m.route.query.aba, 'grupos')
    html = await m.html()
    assert.match(html, /<EnviosThreemaGrupos/i)
    assert.ok(!/data-envio=/.test(html), 'na aba Grupos a lista de envios some')
    m.estado.trocarAba('envios')
    assert.equal(m.route.query.aba, undefined)
    responderConfirm = false
    await m.estado.alternarEmergencia()
    assert.match(confirmacoes.at(-1), /^Ligar a emergência\? TODOS os envios voltam para a configuração antiga/)
    assert.ok(!m.chamadas.some((c) => c.method === 'POST'))
    responderConfirm = true
    await m.estado.alternarEmergencia()
    const post = m.chamadas.find((c) => c.method === 'POST')
    assert.deepEqual(post, { url: '/api/threema/emergencia', method: 'POST', query: {}, body: { usar_legado: true } })
    assert.equal(m.chamadas.at(-1).url, '/api/threema/envios', 'recarrega depois')
  }

  // ---------------------------------------------------------------- seletor
  {
    const m = montar('../components/EnviosThreemaSeletor.vue', {
      props: { modelValue: [{ tipo: 'grupo', id: 'g-1', nome: 'Estoque e NF' }], pessoas: PESSOAS, tipos: ['usuario', 'contato'], max: 2 },
      responder: () => ({}),
    })
    let html = await m.html()
    assert.ok(!/data-bloco="grupos"/.test(html), 'membro de grupo não é grupo')
    assert.match(html, /Estoque e NF <span class="text-muted-foreground">\(grupo\)/)
    m.estado.adicionar({ tipo: 'usuario', id: 'u-h', nome: 'harry potter' })
    assert.deepEqual(m.emitidos.at(-1), ['update:modelValue', [
      { tipo: 'grupo', id: 'g-1', nome: 'Estoque e NF' }, { tipo: 'usuario', id: 'u-h', nome: 'harry potter' },
    ]])
    m.props.modelValue = m.emitidos.at(-1)[1]
    html = await m.html()
    assert.match(html, /No máximo 2 por lista\./)
    m.estado.tirar(0)
    assert.deepEqual(m.emitidos.at(-1)[1], [{ tipo: 'usuario', id: 'u-h', nome: 'harry potter' }])
    m.estado.busca = 'rom'
    html = await m.html()
    assert.match(html, /Roma/)
    assert.ok(!/harry potter<!?-?-?>?\s*<\/button>/.test(html.replace(/data-escolhidos[\s\S]*?<\/div>/, '')))
  }

  // ---------------------------------------------------------------- grupos
  // M-558: a lixeira da linha saiu; o grupo em uso é recusado pela rota de lote (a frase do 409),
  // segue marcado e o motivo vai no aviso do fim (a tela inteira em tests/envios-threema-selecao-m558.cjs).
  {
    const EM_USO = "O grupo 'Estoque e NF' está em uso: Códigos. Tire-o desses envios antes."
    const m = montar('../components/EnviosThreemaGrupos.vue', {
      responder: (url, opts) => {
        if (url === '/api/threema/grupos/excluir-varios') {
          return opts.body.so_conferir
            ? { detalhes: { 'g-1': 'usado em 1 envio' }, recusados: [] }
            : { excluidos: [], recusados: [{ id: 'g-1', nome: 'Estoque e NF', motivo: EM_USO }], notas: [] }
        }
        return url === '/api/threema/pessoas' ? PESSOAS : { id: 'g-2', nome: 'Novo', descricao: null }
      },
    })
    await m.montar()
    let html = await m.html()
    assert.match(html, /Estoque e NF/)
    assert.match(html, /usado em 1 envio/)
    m.estado.novo()
    m.estado.form.nome = 'Chamados ML (Mac)'
    m.estado.form.membros = [{ tipo: 'usuario', id: 'u-h', nome: 'harry potter' }]
    await m.estado.salvar()
    const post = m.chamadas.find((c) => c.method === 'POST')
    assert.deepEqual(post.body, { nome: 'Chamados ML (Mac)', descricao: null, membros: [{ tipo: 'usuario', id: 'u-h' }] })
    const sel = m.estado.selecao
    sel.alternar(PESSOAS.grupos[0])
    await sel.abrir(sel.excluir)
    assert.equal(sel.detalheTexto(PESSOAS.grupos[0]), 'usado em 1 envio')
    await sel.confirmar()
    assert.ok(!m.chamadas.some((c) => c.method === 'DELETE'), 'sem o DELETE de um por um')
    assert.deepEqual(sel.resultado.recusados, [{ id: 'g-1', nome: 'Estoque e NF', motivo: EM_USO }])
    assert.equal(sel.selecionados.length, 1, 'o recusado segue marcado')
    html = await m.html()
    assert.ok(!/Grupo criado\./.test(html), 'o aviso de sucesso anterior some')
  }

  // ---------------------------------------------------------------- contatos
  {
    const m = montar('../components/EnviosThreemaContatos.vue', {
      responder: (url, opts) => {
        if (opts.method === 'POST') {
          const e = new Error('409'); e.data = { detail: { code: 'id_de_usuario', message: 'Esse ID já é de harry potter (Cadastros › Usuários): escolha a pessoa em Pessoas.' } }; throw e
        }
        return PESSOAS
      },
    })
    await m.montar()
    let html = await m.html()
    assert.match(html, /Roma[\s\S]*veio da Ouvidoria[\s\S]*VB…/)
    // M-558: o formulário de cima virou a janela do "+ Incluir" (os mesmos campos e conferências)
    assert.ok(!/data-form-contato/.test(html), 'sem o formulário de cima')
    m.estado.incluir()
    m.estado.novo.nome = 'Lisboa'
    m.estado.novo.threema_id = 'abc'
    html = await m.html()
    assert.match(html, /data-janela="incluir-contato"[\s\S]*data-form-contato/)
    assert.match(html, /data-id-invalido/)
    await m.estado.criar()
    assert.ok(!m.chamadas.some((c) => c.method === 'POST'), 'ID fora do formato não vai')
    m.estado.novo.threema_id = 'tsth0002'
    await m.estado.criar()
    assert.equal(m.chamadas.at(-1).method, 'POST')
    html = await m.html()
    assert.match(html, /data-erro[^>]*>Esse ID já é de harry potter/)
    assert.match(html, /data-janela="incluir-contato"/, 'a recusa fica na janela, aberta')
    // em uso só pela configuração antiga: o Desativar (na barra) avisa na janela, com o texto dela;
    // Cancelar não manda nada
    const romaAntigo = { ...PESSOAS.contatos[0], usado_em: [{ chave: 'ouvidoria.vigia_correios', nome: 'Correios · configuração antiga', legado: true }] }
    const desativar = m.estado.selecao.extras[0]
    assert.equal(desativar.rotulo, 'Desativar')
    assert.deepEqual(m.estado.avisos(desativar, [romaAntigo]), lib.avisosDesativarContato(romaAntigo))
    m.estado.selecao.alternar(PESSOAS.contatos[0])
    await m.estado.selecao.abrir(desativar)
    m.estado.selecao.fechar()
    assert.ok(!m.chamadas.some((c) => c.method === 'PATCH'), 'cancelou: nada vai')
  }

  // ---------------------------------------------------------------- Usuários
  {
    // 08/12/2026: a lista é Cadastros › Usuários e a pessoa, a janela dela.
    const lista = fs.readFileSync(path.resolve(__dirname, '../pages/cadastro-usuarios.vue'), 'utf8')
    // M-952: o lápis do Threema saiu da lista; trocar ou apagar (com o aviso dos envios) é só na janela.
    assert.doesNotMatch(lista, /confirmarEnviosThreema|editingThreema/)
    assert.match(lista, /api<EnviosDaPessoa>\(`\/api\/threema\/pessoas\/\$\{u\.id\}\/envios`\)/)
    const um = fs.readFileSync(path.resolve(__dirname, '../components/UsuarioEditar.vue'), 'utf8')
    assert.match(um, /threemaNovo && !threemaIdValido\(threemaNovo\)/)
    assert.match(um, /'suspender esta pessoa'/)
    assert.match(um, /trocar o Threema/)
    assert.match(um, /apagar o Threema/)
    // M-574: o "excluir (desabilitar)" saiu da página da pessoa; o aviso vai na janela da lixeira
    // dos marcados, na lista (sem a pergunta do fim: a pergunta é a da janela). M-976: a lixeira
    // APAGA ("excluir este usuário").
    assert.doesNotMatch(um, /excluir \(desabilitar\)/)
    assert.match(lista, /textoAvisoPessoa\(r, 'excluir este usuário'\)\?\.replace\(\/\\nQuer mesmo \[\^\\n\]\*\$\/, ''\)/)
    sfc('../pages/cadastro-usuarios.vue')
    sfc('../components/UsuarioEditar.vue')
  }
  console.log('envios-threema-edicao-sfc: ok')
})().catch((e) => { console.error(e); process.exit(1) })
