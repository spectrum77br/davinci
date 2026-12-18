// M-836 e M-837 (Devolução vai para Pedidos, partes D e E, prévia aprovada pelo dono em 13/12/2026): a coluna Devolução
// (o "Iniciar", a data), a janela "Devolução do pedido N" (por peça) e as peças no painel "Situações do pedido N", com as
// telas de verdade (os arquivos na ordem do index.html) num navegador de mentira (jsdom). As rotas são dublês no formato
// do contrato da parte B (contrato_devolucao_1412.md v3) e da rota de situação (M-837); a gravação de verdade (estoque,
// pior, histórico, chamado) fica no pytest do servidor (tests/test_pedido_pecas_m836_m837.py e o da parte B).
// Os exemplos do texto como dados inventados: Shopee 2612041TSXF7J8 (kit dg060 + a003 + a004), ML 2000015873341921
// (não chegou, Problemas = R$ 358,00), 2610095ATEW2M4 (dg078 excluído), Amazon 702-9728815-7495414 (malas b098).
// Como administrador (pode_iniciar), como quem não pode mudar a situação e como quem só consulta.
const {test,afterEach}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {createRequire}=require('node:module');
const {randomUUID}=require('node:crypto');
const webRequire=createRequire(path.resolve(__dirname,'../../web/package.json'));
const {JSDOM}=webRequire('jsdom');
const assets=path.resolve(__dirname,'../app/erp_local/static');
const html=fs.readFileSync(path.join(assets,'index.html'),'utf8');
const scripts=[...html.matchAll(/<script src="\/assets\/([^"]+)"/g)].map(m=>m[1]);
const code=scripts.map(name=>fs.readFileSync(path.join(assets,name),'utf8')).join('\n').replace("let pvSubaba=null;","let pvSubaba='pedidos';");
const realCss=['style.css','bling-layout.css'].map(f=>fs.readFileSync(path.join(assets,f),'utf8')).join('\n');
const doms=new Set();
afterEach(()=>{for(const dom of doms)dom.window.close();doms.clear();});
const settle=async(n=10)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const {fake,plain,VENDAS,VORTAN}=require('./pedidos2_dubles.cjs');

const AGUARDANDO=83957,ENTREGUE=83953,MANUTENCAO=84677,PERDIMENTO=83956,PROBLEMAS=83960,RESOLVIDO=545902;
const NOMES={[AGUARDANDO]:'Aguardando Devolução',[ENTREGUE]:'Entregue',[MANUTENCAO]:'Manutenção',[PERDIMENTO]:'Perdimento',[PROBLEMAS]:'Problemas',[RESOLVIDO]:'Resolvido'};
const sit=id=>({id,nome:NOMES[id]});
const base=plain(VENDAS.find(v=>v.number==='261130KQCTTCRB'));
const venda=(number,bling,situacao,extra={})=>({...base,number,bling_number:bling,bling_situation:situacao,status:'Devolvido',status_nome:'Devolvido',etiqueta:null,...extra});
const SHOPEE=venda('2612041TSXF7J8','910001',AGUARDANDO,{store:'atlas',buyer:'Alex Douglas Oliveira Pinto',total:'1199.90',skus:['dg060+a003+a004'],itens:[{sku:'dg060+a003+a004',nome:'Kit Uranyx C68 Plus + Fone + Relógio',quantidade:'1',categoria:'Celular Kit',tag:'',kit:true,componentes:[]}]});
const ML=venda('2000015873341921','910004',AGUARDANDO,{channel:'ml',store:'forpaper',plataforma:'ML',buyer:'Cliente Forpaper',total:'420.00'});
const EXCLUIDO=venda('2610095ATEW2M4','910003',AGUARDANDO,{buyer:'Cliente C3',total:'899.00'});
const SALVO=venda('2612050SALVO01','910005',PERDIMENTO,{buyer:'Cliente Salvo',total:'960.00'});
const ATENDIDO=venda('2612060OUTRO01','910006',6,{buyer:'Cliente Em Aberto',total:'50.00'});
const ARMS=[{armazem:'.ci',disponivel:0},{armazem:'.pi',disponivel:3},{armazem:'.sp',disponivel:1}];
const peca=(chave,codigo,nome,custo,extra={})=>({chave,codigo,nome,custo,celular:false,situacao:null,detalhe:'',valor_cobrar:null,estoque:'ativo',aviso:null,armazens:ARMS,codigo_sugerido:null,...extra});
const SERVICOS=[{nome:'Limpeza',valor_maximo:40},{nome:'Troca de película',valor_maximo:20}];
const RESPONSAVEIS=[{id:'u-ana',nome:'Ana'},{id:'u-harry',nome:'harry potter'}];
const previa=(numero,mkt,pecas,extra={})=>({numero,pedido_marketplace:mkt,conta:'Shopee Atlas',compra:'2026-12-03T13:00:00+00:00',total:1199.9,situacao:sit(AGUARDANDO),eu:'u-harry',devolucao_em:null,
 pode_salvar:true,motivo:null,salva:false,video:null,responsaveis:RESPONSAVEIS,servicos:SERVICOS,estoque_ok:true,pecas,...extra});
const PREVIAS={
 // dg060 é celular: a lista do servidor já vem sem .cd/.dv; o .cd aqui prova a 2ª trava da tela.
 '910001':previa('910001','2612041TSXF7J8',[peca('dg060+a003+a004#1:dg060','dg060','Uranyx C68 Plus 16.128',850,{celular:true,armazens:[...ARMS,{armazem:'.cd',disponivel:9}]}),peca('dg060+a003+a004#1:a003','a003','Uranyx Fone bluetooth',45),peca('dg060+a003+a004#1:a004','a004','Uranyx Relógio',65)]),
 '910004':previa('910004','2000015873341921',[peca('b113.16.20.24#1:b113.16','b113.16','Mala b113 16"',58),peca('b113.16.20.24#1:b113.20','b113.20','Mala b113 20"',130),peca('b113.16.20.24#1:b113.24','b113.24','Mala b113 24"',170)],{conta:'ML forpaper'}),
 '910003':previa('910003','2610095ATEW2M4',[peca('dg078#1','dg078','Uranyx C3 16.128 - Preto',700,{celular:true,estoque:'excluido',aviso:'dg078 está excluído. Ao salvar ele volta ativo, com Vendas = Sim, no mesmo código'})]),
};
// As peças já gravadas do 910005 (o painel da parte E): a do texto, com o pedido em Perdimento (a pior).
const PECAS_SALVAS=[
 {id:'id-dg060',chave:'k1:dg060',codigo:'dg060',nome:'Uranyx C68 Plus 16.128',situacao:sit(MANUTENCAO),detalhe:'Limpeza R$ 30,00 + Troca de película R$ 15,00 · cobrado R$ 45,00 (serviços)',chegou:true,
  destinos:[{id:RESOLVIDO,nome:'Resolvido',bloqueado:true,motivo_bloqueio:'Finalize esta peça em Pedidos › Manutenção.'}],motivo:'Finalize esta peça em Pedidos › Manutenção.'},
 {id:'id-a003',chave:'k1:a003',codigo:'a003',nome:'Uranyx Fone bluetooth',situacao:sit(RESOLVIDO),detalhe:'+1 no .pi',chegou:true,destinos:[{id:PERDIMENTO,nome:'Perdimento'}],motivo:null},
 {id:'id-a004',chave:'k1:a004',codigo:'a004',nome:'Uranyx Relógio',situacao:sit(PERDIMENTO),detalhe:'cobrado R$ 65,00 (custo)',chegou:true,destinos:[{id:PROBLEMAS,nome:'Problemas'},{id:RESOLVIDO,nome:'Resolvido'}],motivo:null},
];
PREVIAS['910005']=previa('910005','2612050SALVO01',PECAS_SALVAS.map(p=>peca(p.chave,p.codigo,p.nome,{dg060:850,a003:45,a004:65}[p.codigo],{id:p.id,situacao:p.situacao,chegou:true})),{pode_salvar:false,motivo:'A devolução deste pedido já foi salva. Para mudar uma peça, use Situações do pedido.',salva:true,situacao:sit(PERDIMENTO),devolucao_em:'2026-12-13T22:40:00+00:00'});
const SITUACOES={
 '910005':{situacao:sit(PERDIMENTO),destinos:[{id:ENTREGUE,nome:'Entregue',bloqueado:true,motivo_bloqueio:'Entregue é só para o pedido todo, pelo Iniciar (quando nada chegou).'},{id:PROBLEMAS,nome:'Problemas'},{id:RESOLVIDO,nome:'Resolvido'}],pode_mudar:true,motivo:null,pecas:PECAS_SALVAS},
 '910001':{situacao:sit(AGUARDANDO),destinos:[ENTREGUE,MANUTENCAO,PERDIMENTO,PROBLEMAS,RESOLVIDO].map(sit),pode_mudar:true,motivo:null,pecas:[]},
};

async function setup(opts={}){
 const address='http://127.0.0.1:8765/erp?embed=1#orders/store';
 const dom=new JSDOM(opts.portao?html.replace('<body>','<body data-erp-portao="1" class="embedded">'):html,{url:address,runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document;
 const resp=(status,data)=>({ok:status<400,status,headers:{get:()=>null},json:async()=>JSON.parse(JSON.stringify(data)),blob:async()=>new Blob([''])});
 const x={podeIniciar:opts.podeIniciar!==false,expedicao:{'910005':{devolucao_em:'2026-12-13T22:40:00+00:00'}},previas:plain(PREVIAS),situacoes:plain(SITUACOES),salvarResp:null,situacaoResp:null,expErro:false};
 const rotas=({u,method,body,f})=>{
  if(u.pathname==='/api/auth/me')return resp(200,f.me);
  if(u.pathname==='/api/pedidos-consulta/lista')return resp(200,{items:f.vendas,total:f.vendas.length,offset:0,limit:50,situations:Object.fromEntries(Object.entries(NOMES)),opcoes:{plataformas:[],contas:[],equipes:[],situacoes:[],categorias:[],tags:[]},plataformas_cadastro:f.plataformas});
  if(u.pathname==='/api/pedidos-venda/expedicao')return x.expErro?resp(503,{}):resp(200,{pedidos:Object.fromEntries(body.numeros.filter(n=>x.expedicao[n]).map(n=>[n,{video_envio:null,video_devolucao:null,...x.expedicao[n]}])),pode_iniciar:x.podeIniciar});
  const m=u.pathname.match(/^\/api\/pedidos-venda\/(\d+)\/(devolucao|situacoes|situacao)$/);if(!m)return null;
  const [,n,what]=m;
  if(what==='devolucao'&&method==='GET')return x.previas[n]?resp(200,x.previas[n]):resp(404,{detail:{code:'pedido_nao_encontrado',message:'Pedido não encontrado.'}});
  if(what==='devolucao'&&method==='POST'){
   if(x.salvarResp)return resp(...(typeof x.salvarResp==='function'?x.salvarResp(body):x.salvarResp));
   return resp(200,{numero:n,repetido:false,situacao:sit(PERDIMENTO),devolucao_em:'2026-12-13T23:05:00+00:00',observacao:'Devolução: dg060 Manutenção · a003 Resolvido · a004 Perdimento',pecas:[],cobrar:{total:110,pecas:[]},chamado:null});
  }
  if(what==='situacoes'&&x.situacoes[n])return resp(200,{numero:n,trocas:[],...x.situacoes[n]});
  if(what==='situacao'&&method==='POST'&&x.situacoes[n]){
   if(x.situacaoResp)return resp(...(typeof x.situacaoResp==='function'?x.situacaoResp(body):x.situacaoResp));
   return null;
  }
  return null;
 };
 const f=fake({...opts,rotas});f.me=opts.me;
 f.vendas=[SHOPEE,ML,EXCLUIDO,SALVO,ATENDIDO].map(plain);
 f.state.situations.names={...f.state.situations.names,...NOMES};
 opts.prepara?.(f,x);
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 const st=d.createElement('style');st.textContent=realCss;d.head.append(st);
 w.fetch=(url,options)=>f.handle(url,options);
 w.eval(code);
 await settle(14);
 const e={dom,w,d,f,x};
 e.calls=(p,m)=>f.calls.filter(c=>c.path===p&&(!m||c.method===m));
 e.headers=()=>[...d.querySelectorAll('table.pv-grid thead th:not(.pv-resto)')].map(th=>th.textContent.trim());
 e.row=n=>[...d.querySelectorAll('tr[data-pv-row]')].find(tr=>tr.dataset.pvRow.endsWith('|'+n));
 e.cell=(n,label)=>{const i=e.headers().indexOf(label);assert.ok(i>=0,'coluna à vista: '+label);return e.row(n).children[i];};
 e.notice=()=>d.getElementById('notice').textContent;
 e.janela=()=>d.getElementById('pdv-janela');
 e.q=sel=>e.janela()?.querySelector(sel);
 e.qa=sel=>[...(e.janela()?.querySelectorAll(sel)||[])];
 e.change=async(el,checked)=>{assert.ok(el,'o campo existe');if(checked!==undefined)el.checked=checked;el.dispatchEvent(new w.Event('change',{bubbles:true}));await settle(3);};
 e.type=async(el,value)=>{assert.ok(el,'o campo existe');el.focus();el.value=value;el.dispatchEvent(new w.Event('input',{bubbles:true}));await settle(2);};
 e.iniciar=async n=>{e.cell(n,'Devolução').querySelector('[data-pv-devolucao]').click();await settle(8);return e.janela();};
 e.linha=cod=>e.q(`tr[data-pdv-codigo="${cod}"]`);
 e.falta=()=>e.q('[data-pdv-falta]').textContent;
 e.salvar=()=>e.q('[data-pdv-salvar]');
 e.erro=()=>{const b=e.q('.p2-dialog-error');return b&&!b.hidden?b.textContent:'';};
 e.texto=sel=>e.q(sel)?.textContent.replace(/\s+/g,' ').trim();
 e.painel=async n=>{e.cell(n,'Situação').querySelector('[data-pv-situacoes]').click();await settle(10);return d.getElementById('pv-painel');};
 return e;
}

// ─── D: a coluna ─────────────────────────────────────────────────────────────────────────────────
test('M-836: the Devolução column comes after Vídeo devolução — "Iniciar" (yellow) only in Aguardando Devolução for who can change the situation, the date of the saved devolução, "—" elsewhere; without the right, "—" with the hint',async()=>{
 const e=await setup();
 // Ligada por padrão, a última do grupo Devolução (o Vídeo devolução, antes dela, nasce desligado); depois dela só o
 // Reembolso, do grupo Problemas (M-911).
 assert.deepEqual(e.headers().slice(-2),['Devolução','Reembolso']);
 e.d.querySelector('[data-pv-menu="layout"]').click();await settle(3);
 const linhas=[...e.d.querySelectorAll('[data-pv-layout-row]')].map(r=>r.dataset.pvLayoutRow);
 assert.equal(linhas[linhas.indexOf('video_devolucao')+1],'devolucao');
 e.d.querySelector('[data-pv-menu="layout"]').click();await settle(3);
 const b=e.cell('2612041TSXF7J8','Devolução').querySelector('button.pv-devolucao-iniciar');
 assert.ok(b);assert.deepEqual([b.textContent,b.type],['Iniciar','button']);
 assert.equal(e.w.getComputedStyle(b).backgroundColor,'rgb(254, 240, 138)');
 assert.equal(e.cell('2612050SALVO01','Devolução').textContent,'13/12/2026');
 assert.match(e.cell('2612050SALVO01','Devolução').getAttribute('title'),/^Devolução salva em 13\/12\/2026 19:40$/);
 assert.equal(e.cell('2612060OUTRO01','Devolução').textContent,'—');
 // Quem não pode mudar a situação (o servidor diz): sem botão, com a dica.
 const s=await setup({podeIniciar:false});
 const c=s.cell('2612041TSXF7J8','Devolução');
 assert.equal(c.querySelector('button'),null);assert.equal(c.textContent,'—');assert.ok(c.hasAttribute('data-pv-devolucao-sem'));
 assert.equal(s.cell('2612050SALVO01','Devolução').textContent,'13/12/2026');
});

// ─── D: a janela, o exemplo da Shopee ────────────────────────────────────────────────────────────
test('M-836: Shopee 2612041TSXF7J8 — one row per piece without tag, Manutenção (fábrica Não, Limpeza 30 + Troca de película 15), Resolvido in .pi (celular never .cd), Perdimento by cost; "Ao salvar" shows the worst and one claim of R$ 110,00; Salvar sends the B contract with an Idempotency-Key and the row follows',async()=>{
 const e=await setup(),d=e.d;
 const j=await e.iniciar('2612041TSXF7J8');
 assert.ok(j?.open,'a janela abre');
 assert.equal(e.calls('/api/pedidos-venda/910001/devolucao','GET').length,1);
 // M-1049 (Prévia 185): o aria-label com o nome da plataforma + o nº; o título com o símbolo + o nº (o svg da Shopee tem a letra).
 assert.equal(j.getAttribute('aria-label'),'Devolução do pedido Shopee 2612041TSXF7J8');
 assert.ok(j.querySelector('h2 .store-mark'));assert.equal(j.querySelector('h2 .pv-pedido-num').textContent,'2612041TSXF7J8');
 assert.match(j.querySelector('h2').textContent,/^Devolução do pedido /);assert.doesNotMatch(j.querySelector('h2').textContent,/910001|Bling/);
 assert.equal(e.texto('[data-pdv-sub]'),'Shopee Atlas · Alex P. · 03/12/2026 · Kit Uranyx C68 Plus + Fone + Relógio · R$ 1.199,90');
 assert.equal(e.q('[data-pdv-resp]').value,'u-harry','o Responsável começa em quem abriu');
 assert.match(e.falta(),/^Falta: O pacote chegou\?\.$/);assert.ok(e.salvar().disabled);
 await e.change(e.q('[data-pdv-chegou][value="sim"]'),true);
 assert.deepEqual(e.qa('tr[data-pdv-codigo]').map(t=>t.dataset.pdvCodigo),['dg060','a003','a004']);
 assert.ok(!/\b[a-z]+\d+\.(cd|ci|dv|pi|ra|sp)\b/.test(e.q('[data-pdv-tabela]').textContent),'código sem tag');
 assert.doesNotMatch(e.falta(),/Vídeo/,'o vídeo é opcional (17/12/2026)');assert.match(e.falta(),/O que fazer \(dg060\)/);
 // dg060: Manutenção, fábrica Não, os dois serviços (o máximo vale: 45 > 40 fica "Falta").
 await e.change(e.linha('dg060').querySelector(`[data-pdv-oque][value="${MANUTENCAO}"]`),true);
 await e.change(e.linha('dg060').querySelector('[data-pdv-fabrica][value="nao"]'),true);
 await e.change(e.linha('dg060').querySelector('[data-pdv-servico][value="Limpeza"]'),true);
 await e.type(e.linha('dg060').querySelector('[data-pdv-serv="Limpeza"]'),'45');
 assert.ok(!e.q('[data-pdv-serv-falta="0:Limpeza"]').hidden,'acima do máximo');
 await e.type(e.linha('dg060').querySelector('[data-pdv-serv="Limpeza"]'),'30');
 assert.ok(e.q('[data-pdv-serv-falta="0:Limpeza"]').hidden);
 await e.change(e.linha('dg060').querySelector('[data-pdv-servico][value="Troca de película"]'),true);
 await e.type(e.linha('dg060').querySelector('[data-pdv-serv="Troca de película"]'),'15,00');
 assert.equal(e.texto('[data-pdv-efeito="0"]'),'Abre chamado na Shopee cobrando R$ 45,00 (serviços).');
 // a003: Resolvido, só os armazéns da lista; o dg060 (celular) nunca mostraria .cd.
 await e.change(e.linha('a003').querySelector(`[data-pdv-oque][value="${RESOLVIDO}"]`),true);
 assert.deepEqual([...e.linha('a003').querySelectorAll('[data-pdv-arm]')].map(x=>x.value),['.ci','.pi','.sp']);
 await e.change(e.linha('a003').querySelector('[data-pdv-arm][value=".pi"]'),true);
 assert.equal(e.texto('[data-pdv-efeito="1"]'),'Entrada de 1 no a003, no armazém pi. Sem chamado.');
 // a004: Perdimento, fábrica Não → o custo.
 await e.change(e.linha('a004').querySelector(`[data-pdv-oque][value="${PERDIMENTO}"]`),true);
 await e.change(e.linha('a004').querySelector('[data-pdv-fabrica][value="nao"]'),true);
 assert.equal(e.texto('[data-pdv-efeito="2"]'),'Abre chamado na Shopee cobrando R$ 65,00 (custo).');
 assert.equal(e.texto('[data-pdv-ao-situacao]'),'Situação do pedido: Perdimento · a pior das peças');
 assert.equal(e.texto('[data-pdv-ao-chamado]'),'Um chamado só, na Shopee: Limpeza R$ 30,00 + Troca de película R$ 15,00 (dg060) + Perdimento Uranyx Relógio R$ 65,00 (a004, custo) = R$ 110,00');
 assert.equal(e.texto('[data-pdv-ao-reembolso]'),'Quando reembolsar, a linha entra sozinha em Pedidos › Reembolsos.');
 // 17/12/2026 (Eduardo: "tire a obrigatoriedade do video devolução"): sem vídeo nada falta (o rótulo sem *); o que foi
 // digitado e não é link trava; o link solta.
 assert.equal(e.falta(),'');assert.ok(!e.salvar().disabled);assert.equal(e.texto('[data-pdv-video-rotulo]'),'Vídeo da devolução');
 await e.type(e.q('[data-pdv-video]'),'video da cliente');
 assert.equal(e.falta(),'Falta: Vídeo da devolução (link).');assert.ok(e.salvar().disabled);
 await e.type(e.q('[data-pdv-video]'),'https://drive.example/video-dg060');
 assert.equal(e.falta(),'');assert.ok(!e.salvar().disabled);
 // O Estoque em dúvida (503 com `retomar`): a janela fica aberta e o próximo Salvar manda o `retomar` de volta,
 // com a MESMA chave; uma recusa (409) sem ele limpa. O reenvio usa sempre a mesma chave.
 const retomar={chave:'devolucao-peca:910001:dg060+a003+a004#1:a003:0123456789ab',sku:'a003.pi'};
 e.x.salvarResp=[503,{detail:{code:'estoque_fora',message:'O Estoque não respondeu e pode ter entrado 1 em a003.pi. NÃO feche esta janela e NÃO tire nada à mão: salve de novo aqui (o que já entrou não entra de novo).',retomar}}];
 e.salvar().click();await settle(8);
 assert.ok(e.janela(),'fica aberta');assert.match(e.erro(),/NÃO feche esta janela/);
 e.x.salvarResp=[409,{detail:{code:'pecas_mudaram',message:'As peças do pedido mudaram. Abra a janela de novo.'}}];
 e.salvar().click();await settle(8);
 assert.ok(e.janela(),'fica aberta');assert.equal(e.erro(),'As peças do pedido mudaram. Abra a janela de novo.');
 e.x.salvarResp=null;
 e.salvar().click();await settle(10);
 const posts=e.calls('/api/pedidos-venda/910001/devolucao','POST');assert.equal(posts.length,3);
 assert.ok(posts[0].headers['Idempotency-Key']);
 assert.ok(posts.every(p=>p.headers['Idempotency-Key']===posts[0].headers['Idempotency-Key']),'a mesma chave no reenvio do mesmo envio, com ou sem o retomar');
 assert.equal(posts[0].body.retomar,undefined);assert.deepEqual(posts[1].body.retomar,retomar,'depois da dúvida, o retomar volta');
 assert.equal(posts[2].body.retomar,undefined,'a recusa sem retomar limpa');
 assert.deepEqual(posts[2].body,{responsavel_id:'u-harry',chegou:true,video:'https://drive.example/video-dg060',o_que_aconteceu:null,pecas:[
  {chave:'dg060+a003+a004#1:dg060',situacao_id:MANUTENCAO,fabrica:false,servicos:[{nome:'Limpeza',valor:30},{nome:'Troca de película',valor:15}],armazem:null,produto_veio:null},
  {chave:'dg060+a003+a004#1:a003',situacao_id:RESOLVIDO,fabrica:null,servicos:[],armazem:'.pi',produto_veio:null},
  {chave:'dg060+a003+a004#1:a004',situacao_id:PERDIMENTO,fabrica:false,servicos:[],armazem:null,produto_veio:null}]});
 assert.equal(e.janela(),null,'fecha');
 assert.equal(e.cell('2612041TSXF7J8','Situação').textContent.trim(),'Perdimento');
 assert.equal(e.cell('2612041TSXF7J8','Devolução').textContent,'13/12/2026');
 assert.match(e.notice(),/Devolução do pedido Shopee 2612041TSXF7J8 salva\. Situação: Perdimento\./);
 assert.equal(d.querySelector('[data-pv-devolucao]')?.dataset.pvDevolucao.endsWith('2612041TSXF7J8'),false);
});

test('M-836: ML 2000015873341921 that did not arrive — "O que aconteceu?" with Manutenção and Resolvido locked, no video needed; Problemas charges the three costs (R$ 358,00) and sends o_que_aconteceu with no pieces',async()=>{
 const e=await setup();
 await e.iniciar('2000015873341921');
 await e.change(e.q('[data-pdv-chegou][value="nao"]'),true);
 assert.equal(e.q('[data-pdv-tabela]'),null);
 assert.ok(e.q(`[data-pdv-aconteceu][value="${MANUTENCAO}"]`).disabled);assert.ok(e.q(`[data-pdv-aconteceu][value="${RESOLVIDO}"]`).disabled);
 assert.equal(e.falta(),'Falta: O que aconteceu?.');
 await e.change(e.q(`[data-pdv-aconteceu][value="${PROBLEMAS}"]`),true);
 assert.equal(e.texto('[data-pdv-ao-situacao]'),'Situação do pedido: Problemas');
 assert.equal(e.texto('[data-pdv-ao-chamado]'),'Um chamado só, na ML: Problemas: b113.16 R$ 58,00 + b113.20 R$ 130,00 + b113.24 R$ 170,00 (custo) = R$ 358,00');
 assert.equal(e.falta(),'');
 e.salvar().click();await settle(10);
 assert.deepEqual(e.calls('/api/pedidos-venda/910004/devolucao','POST')[0].body,{responsavel_id:'u-harry',chegou:false,video:null,o_que_aconteceu:PROBLEMAS,pecas:[]});
});

test('M-836: dg078 excluded — the server warning shows under Resolvido (it comes back active in the same code), the celular never lists .cd; Estoque out or a pedido that cannot be saved keeps Salvar off with the reason',async()=>{
 const e=await setup();
 await e.iniciar('2610095ATEW2M4');
 await e.change(e.q('[data-pdv-chegou][value="sim"]'),true);
 await e.change(e.linha('dg078').querySelector(`[data-pdv-oque][value="${RESOLVIDO}"]`),true);
 assert.equal(e.texto('[data-pdv-volta="0"]'),'dg078 está excluído. Ao salvar ele volta ativo, com Vendas = Sim, no mesmo código.');
 assert.ok(![...e.linha('dg078').querySelectorAll('[data-pdv-arm]')].some(x=>['.cd','.dv'].includes(x.value)));
 const s=await setup({prepara:(f,x)=>{x.previas['910001'].estoque_ok=false;x.previas['910004'].pode_salvar=false;x.previas['910004'].motivo='O pedido não está mais em Aguardando Devolução. Abra o pedido de novo.';}});
 await s.iniciar('2612041TSXF7J8');
 assert.match(s.texto('[data-pdv-estoque-fora]'),/^Não foi possível ler o Estoque agora/);
 s.q('[data-pdv-cancelar]').click();await settle(3);assert.equal(s.janela(),null,'Cancelar fecha sem gravar');
 await s.iniciar('2000015873341921');
 assert.equal(s.texto('[data-pdv-nao-salva]'),'O pedido não está mais em Aguardando Devolução. Abra o pedido de novo.');
 await s.change(s.q('[data-pdv-chegou][value="nao"]'),true);await s.change(s.q(`[data-pdv-aconteceu][value="${ENTREGUE}"]`),true);
 assert.ok(s.salvar().disabled);
 assert.equal(s.calls('/api/pedidos-venda/910004/devolucao','POST').length,0);
});

test('M-836: Perdimento with "Chegou outro produto no lugar" asks to register it — the Novo produto form without its Salvar: code "sai na sequência" (locked, never typed), an Armazém group without .cd/.dv for a celular',async()=>{
 const e=await setup();
 await e.iniciar('2612041TSXF7J8');
 await e.change(e.q('[data-pdv-chegou][value="sim"]'),true);
 await e.change(e.linha('dg060').querySelector(`[data-pdv-oque][value="${PERDIMENTO}"]`),true);
 assert.equal(e.linha('dg060').querySelector('[data-pdv-cadastrar]'),null,'o link só com a caixinha marcada');
 await e.change(e.linha('dg060').querySelector('[data-pdv-outro="0"]'),true);
 assert.match(e.falta(),/Cadastrar o produto \(dg060\)/);
 e.linha('dg060').querySelector('[data-pdv-cadastrar="0"]').click();await settle(8);
 const p=e.d.getElementById('pdv-produto');assert.ok(p,'o formulário do Novo produto');
 const sku=p.querySelector('[name=sku]');assert.deepEqual([sku.value,sku.placeholder,sku.disabled],['','sai na sequência',true]);
 assert.deepEqual([...p.querySelectorAll('[data-pdv-prod-arm-opcao]')].map(x=>x.value),['.ci','.pi','.sp']);
 assert.equal(p.querySelector('[data-novo-save]').textContent,'Salvar e dar entrada');assert.ok(p.querySelector('[data-novo-save]').disabled);
 p.querySelector('[data-novo-cancel]').click();await settle(3);
 assert.equal(e.d.getElementById('pdv-produto'),null);assert.ok(e.janela(),'a janela da devolução segue aberta');
});

test('M-836: who only consults (the Pedidos of the groups) without Devoluções "editar" — the server says no pode_iniciar: the date or "—", never the button, and nothing opens',async()=>{
 const me={id:'u-pi',name:'operador pi',role:'user',status:'active',permissions:{erp_pedidos:{view:true}},stock_tags:['pi'],erp:false,erp_movimentacao:false,erp_produtos:false,erp_pedidos:true,colunas:{}};
 const e=await setup({portao:true,me,podeIniciar:false});
 assert.equal(e.d.querySelector('[data-pv-devolucao]'),null);
 assert.equal(e.cell('2612041TSXF7J8','Devolução').textContent,'—');
 assert.equal(e.cell('2612050SALVO01','Devolução').textContent,'13/12/2026');
 assert.equal(e.calls('/api/pedidos-venda/910001/devolucao').length,0);
});

test('17/12 (Eduardo: "a thatcher precisa ver o botão iniciar", "o grupo dela no caso"): the group with Devoluções "editar" reads the Pedidos of the groups — the server says pode_iniciar, the list shows "Iniciar", the window opens, saves like the administrator and the row shows the date',async()=>{
 const me={id:'u-th',name:'thatcher',role:'user',status:'active',permissions:{erp_pedidos:{view:true},devolucoes:{view:true,edit:true}},stock_tags:['dv'],erp:false,erp_movimentacao:false,erp_produtos:false,erp_pedidos:true,erp_devolucao:true,colunas:{}};
 const e=await setup({portao:true,me});
 assert.ok(e.calls('/api/pedidos-consulta/lista','POST').length>=1,'a lista é a de consulta');
 const b=e.cell('2000015873341921','Devolução').querySelector('button.pv-devolucao-iniciar');
 assert.ok(b);assert.equal(b.textContent,'Iniciar');
 await e.iniciar('2000015873341921');
 assert.ok(e.janela(),'a janela abriu');
 assert.equal(e.calls('/api/pedidos-venda/910004/devolucao').length,1);
 await e.change(e.q('[data-pdv-chegou][value="nao"]'),true);
 await e.change(e.q(`[data-pdv-aconteceu][value="${PROBLEMAS}"]`),true);
 assert.equal(e.falta(),'');
 e.salvar().click();await settle(10);
 assert.deepEqual(e.calls('/api/pedidos-venda/910004/devolucao','POST')[0].body,{responsavel_id:'u-harry',chegou:false,video:null,o_que_aconteceu:PROBLEMAS,pecas:[]});
 assert.equal(e.janela(),null);
 assert.match(e.cell('2000015873341921','Devolução').textContent,/^\d{2}\/\d{2}\/\d{4}$/);
});

// ─── E: as peças no painel ───────────────────────────────────────────────────────────────────────
test('M-837: the panel shows "Situação das peças" on top (the order is the worst), a Peça selector; the piece in Manutenção has its destinations locked with the Finalizar sentence; one piece with Resolvido opens the window with only it and sends peca + pecas to the situation route',async()=>{
 const e=await setup(),d=e.d;
 const p=await e.painel('2612050SALVO01');
 assert.equal(p.querySelector('[data-pv-pecas] h3').textContent,'Situação das peças');
 assert.equal(p.querySelector('[data-pv-pecas-pior]').textContent,'Situação do pedido: Perdimento · a pior das peças');
 assert.deepEqual([...p.querySelectorAll('tr[data-pv-peca]')].map(tr=>[...tr.children].map(td=>td.textContent)),[
  ['Uranyx C68 Plus 16.128','dg060','Manutenção','Limpeza R$ 30,00 + Troca de película R$ 15,00 · cobrado R$ 45,00 (serviços)'],
  ['Uranyx Fone bluetooth','a003','Resolvido','+1 no .pi'],
  ['Uranyx Relógio','a004','Perdimento','cobrado R$ 65,00 (custo)']]);
 const sel=()=>d.querySelector('#pv-painel [data-pv-mudar-peca]');
 assert.deepEqual([...sel().options].map(o=>o.textContent),['Peça: todas','dg060 · Uranyx C68 Plus 16.128','a003 · Uranyx Fone bluetooth','a004 · Uranyx Relógio']);
 // dg060 (Manutenção): o Resolvido travado com a frase.
 sel().value='0';sel().dispatchEvent(new e.w.Event('change',{bubbles:true}));await settle(3);
 const para=()=>d.querySelector('#pv-painel [data-pv-mudar-para]');
 para().value=String(RESOLVIDO);para().dispatchEvent(new e.w.Event('change',{bubbles:true}));await settle(3);
 assert.equal(d.querySelector('#pv-painel [data-pv-mudar-bloqueio]').textContent,'Finalize esta peça em Pedidos › Manutenção.');
 assert.ok(d.querySelector('#pv-painel [data-pv-mudar-salvar]').disabled);
 // a004: Resolvido pede o Armazém → a janela só com ela, o "O que fazer" fixo.
 sel().value='2';sel().dispatchEvent(new e.w.Event('change',{bubbles:true}));await settle(3);
 assert.match(d.querySelector('#pv-painel').textContent,/Situação atual\s*Perdimento/);
 para().value=String(RESOLVIDO);para().dispatchEvent(new e.w.Event('change',{bubbles:true}));await settle(3);
 const obs=d.querySelector('#pv-painel [data-pv-mudar-obs]');obs.value='achado na caixa';obs.dispatchEvent(new e.w.Event('input',{bubbles:true}));
 d.querySelector('#pv-painel [data-pv-mudar-salvar]').click();await settle(10);
 assert.ok(e.janela(),'a janela da devolução abre');
 assert.deepEqual(e.qa('tr[data-pdv-codigo]').map(t=>t.dataset.pdvCodigo),['a004']);
 assert.equal(e.texto('[data-pdv-oque-fixo="0"]'),'Resolvido');
 assert.equal(e.q('[data-pdv-resp]'),null,'sem o topo da devolução');assert.equal(e.q('[data-pdv-nao-salva]'),null,'o "já salva" da rota Salvar não vale aqui');
 assert.equal(e.texto('[data-pdv-ao-situacao]'),'Situação do pedido: Manutenção · a pior das peças');
 assert.equal(e.falta(),'Falta: Armazém (a004).');
 await e.change(e.linha('a004').querySelector('[data-pdv-arm][value=".pi"]'),true);
 const depois=PECAS_SALVAS.map(x=>x.codigo==='a004'?{...x,situacao:sit(RESOLVIDO),detalhe:'+1 no .pi',destinos:[]}:x);
 e.x.situacaoResp=[200,{numero:'910005',trocas:[{id:1,data:'13/12/2026',hora:'23:10',de:sit(PERDIMENTO),para:sit(MANUTENCAO),usuario:'harry potter',observacao:'Devolução: a004 Resolvido · achado na caixa'}],situacao:sit(MANUTENCAO),destinos:[],pode_mudar:true,motivo:null,pecas:depois}];
 e.salvar().click();await settle(10);
 const post=e.calls('/api/pedidos-venda/910005/situacao','POST');assert.equal(post.length,1);
 assert.deepEqual(post[0].body,{de:PERDIMENTO,para:RESOLVIDO,observacao:'achado na caixa',peca:'id-a004',pecas:[{peca:'id-a004',fabrica:null,servicos:[],armazem:'.pi',produto_veio:null}]});
 assert.equal(e.janela(),null);
 // M-1049: o aviso do modo peça com o nome da plataforma + o nº dela (a rota segue com o 910005).
 assert.match(e.notice(),/^Pedido Shopee 2612050SALVO01: a004 em Resolvido\. Situação do pedido: Manutenção\.$/);
 assert.equal([...d.querySelectorAll('#pv-painel tr[data-pv-peca]')][2].children[2].textContent,'Resolvido');
 assert.equal(e.cell('2612050SALVO01','Situação').textContent.trim(),'Manutenção','a lista acompanha sem reler');
});

test('M-837 (conferência no ar 14/12): Estoque in doubt — the 503 brings `retomar` and the next Salvar of the same window sends it back (no +1 twice); a response that never arrived or is not a server refusal (network, proxy 502, 500) keeps it; a later refusal without it clears it; the panel shows the C sentence when the claim fails',async()=>{
 const e=await setup(),d=e.d;
 await e.painel('2612050SALVO01');
 const sel=()=>d.querySelector('#pv-painel [data-pv-mudar-peca]'),para=()=>d.querySelector('#pv-painel [data-pv-mudar-para]');
 const escolher=async(el,v)=>{el.value=v;el.dispatchEvent(new e.w.Event('change',{bubbles:true}));await settle(3);};
 await escolher(sel(),'2');await escolher(para(),String(RESOLVIDO));
 d.querySelector('#pv-painel [data-pv-mudar-salvar]').click();await settle(10);
 await e.change(e.linha('a004').querySelector('[data-pdv-arm][value=".pi"]'),true);
 const retomar={chave:'devolucao-peca:910005:a004#1:0123456789ab',sku:'a004.pi'};
 const duvida='O Estoque não respondeu e pode ter entrado 1 em a004.pi. NÃO feche esta janela e NÃO tire nada à mão: salve de novo aqui (o que já entrou não entra de novo).';
 const guardada='Não foi possível falar com o Estoque agora: tente de novo em instantes. A entrada de a004.pi fica guardada no Estoque: NÃO feche esta janela e NÃO tire nada à mão; salve de novo aqui (o que já entrou não entra de novo). Se não for salvar, avise quem cuida do Estoque: pode ter ficado +1 em a004.pi.';
 // 1º dúvida; 2º a rede cai (a resposta não chega); 3º o proxy dá 502 sem resposta do servidor; 4º erro 500 sem
 // recusa; 5º o servidor recusa e devolve o MESMO retomar; 6º recusa sem ele (o Estoque recusou a chave); 7º salva.
 const respostas=[[503,{detail:{code:'estoque_fora',message:duvida,retomar}}],'rede',[502,{}],[500,{detail:'Internal Server Error'}],[503,{detail:{code:'estoque_fora',message:guardada,retomar}}],[409,{detail:{code:'estoque_recusou',message:'O Estoque recusou a entrada de a004.pi: inativo. Nada foi gravado.'}}],[200,{numero:'910005',trocas:[],...SITUACOES['910005']}]];
 e.x.situacaoResp=()=>{const r=respostas.shift();if(r==='rede')throw new TypeError('Failed to fetch');return r;};
 e.salvar().click();await settle(10);
 assert.ok(e.janela(),'a janela fica aberta');assert.equal(e.erro(),duvida);
 e.salvar().click();await settle(10);
 assert.ok(e.janela());assert.match(e.erro(),/Pode ter sido gravado/);
 e.salvar().click();await settle(10);
 assert.ok(e.janela());
 e.salvar().click();await settle(10);
 assert.ok(e.janela());
 e.salvar().click();await settle(10);
 assert.ok(e.janela());assert.equal(e.erro(),guardada);
 e.salvar().click();await settle(10);
 assert.ok(e.janela());assert.match(e.erro(),/recusou a entrada de a004\.pi/);
 e.salvar().click();await settle(10);
 const posts=e.calls('/api/pedidos-venda/910005/situacao','POST');assert.equal(posts.length,7);
 assert.ok(posts.every(p=>p.headers['Idempotency-Key']===posts[0].headers['Idempotency-Key']),'a mesma chave');
 assert.equal(posts[0].body.retomar,undefined,'o 1º envio vai sem');
 for(const i of [1,2,3,4,5])assert.deepEqual(posts[i].body.retomar,retomar,`envio ${i+1}: o retomar continua (rede, 502, 500, recusa que o devolve)`);
 assert.equal(posts[6].body.retomar,undefined,'a recusa do servidor sem `retomar` limpa: o Estoque recusou a chave de vez');
 assert.equal(e.janela(),null);
 // O caminho da pergunta (Problemas): a C caiu → a frase dela no aviso (a peça ficou gravada).
 const falhou='O chamado da devolução não foi aberto por um erro no sistema: as peças ficaram gravadas. Avise o administrador.';
 await escolher(sel(),'2');await escolher(para(),String(PROBLEMAS));
 d.querySelector('#pv-painel [data-pv-mudar-salvar]').click();await settle(3);
 e.x.situacaoResp=()=>[200,{numero:'910005',trocas:[],...SITUACOES['910005'],chamado:{chamado_id:null,texto:falhou,valor:65,acao:'erro',enviado:false}}];
 d.querySelector('#pv-painel [data-pv-mudar-confirmar]').click();await settle(8);
 assert.equal(e.notice(),falhou);
});

test('M-837: a piece to Problemas asks the usual question and posts with peca; "Peça: todas" with Resolvido opens the window with the pieces that are not in Manutenção nor already there; a pedido in Aguardando Devolução without pieces opens the whole window; who cannot change sees the pieces without selector',async()=>{
 const e=await setup(),d=e.d;
 await e.painel('2612050SALVO01');
 const sel=()=>d.querySelector('#pv-painel [data-pv-mudar-peca]'),para=()=>d.querySelector('#pv-painel [data-pv-mudar-para]');
 const escolher=async(el,v)=>{el.value=v;el.dispatchEvent(new e.w.Event('change',{bubbles:true}));await settle(3);};
 await escolher(sel(),'2');await escolher(para(),String(PROBLEMAS));
 d.querySelector('#pv-painel [data-pv-mudar-salvar]').click();await settle(3);
 assert.equal(e.janela(),null,'Problemas não pede dado');
 assert.equal(d.querySelector('#pv-painel [data-pv-mudar-pergunta]').textContent,'Mudar a peça a004 de Perdimento para Problemas?');
 e.x.situacaoResp=b=>[200,{numero:'910005',trocas:[],...SITUACOES['910005']}];
 d.querySelector('#pv-painel [data-pv-mudar-confirmar]').click();await settle(8);
 assert.deepEqual(e.calls('/api/pedidos-venda/910005/situacao','POST')[0].body,{de:PERDIMENTO,para:PROBLEMAS,observacao:null,peca:'id-a004'});
 // "Peça: todas" + Resolvido: a dg060 (Manutenção) e a a003 (já Resolvido) ficam de fora.
 await escolher(sel(),'');await escolher(para(),String(RESOLVIDO));
 d.querySelector('#pv-painel [data-pv-mudar-salvar]').click();await settle(10);
 assert.deepEqual(e.qa('tr[data-pdv-codigo]').map(t=>t.dataset.pdvCodigo),['a004']);
 e.q('[data-pdv-fechar]').click();await settle(3);
 // Aguardando Devolução sem peças: as saídas abrem a janela inteira (o lado já escolhido).
 const a=await setup();
 await a.painel('2612041TSXF7J8');
 const p2=a.d.querySelector('#pv-painel [data-pv-mudar-para]');p2.value=String(RESOLVIDO);p2.dispatchEvent(new a.w.Event('change',{bubbles:true}));await settle(3);
 assert.equal(a.d.querySelector('#pv-painel [data-pv-mudar-peca]'),null,'sem peças, sem seletor');
 a.d.querySelector('#pv-painel [data-pv-mudar-salvar]').click();await settle(10);
 assert.ok(a.janela());assert.ok(a.q('[data-pdv-chegou][value="sim"]').checked);
 assert.deepEqual(a.qa('[data-pdv-oque]:checked').map(x=>Number(x.value)),[RESOLVIDO,RESOLVIDO,RESOLVIDO]);
 assert.equal(a.calls('/api/pedidos-venda/910001/situacao','POST').length,0,'nada grava direto');
 // A janela não serve (pedido da tela Devolução antiga / sem peça vendida: pela_janela falso): a pergunta de sempre.
 const t=await setup({prepara:(f,x)=>{x.situacoes['910001']={...x.situacoes['910001'],pela_janela:false};}});
 await t.painel('2612041TSXF7J8');
 const p3=t.d.querySelector('#pv-painel [data-pv-mudar-para]');p3.value=String(ENTREGUE);p3.dispatchEvent(new t.w.Event('change',{bubbles:true}));await settle(3);
 t.d.querySelector('#pv-painel [data-pv-mudar-salvar]').click();await settle(5);
 assert.equal(t.janela(),null,'sem janela');assert.ok(t.d.querySelector('#pv-painel [data-pv-mudar-pergunta]'),'a pergunta de sempre');
 // Quem não pode mudar: as peças, sem o Mudar.
 const s=await setup({prepara:(f,x)=>{x.situacoes['910005']={...x.situacoes['910005'],pode_mudar:false,motivo:'Você não pode mudar a situação deste pedido.',destinos:[],pecas:PECAS_SALVAS.map(p=>({...p,destinos:[]}))};}});
 const ps=await s.painel('2612050SALVO01');
 assert.equal(ps.querySelectorAll('tr[data-pv-peca]').length,3);
 assert.equal(ps.querySelector('[data-pv-mudar-peca]'),null);
 assert.equal(ps.querySelector('[data-pv-sem-mudar]').textContent,'Você não pode mudar a situação deste pedido.');
});
