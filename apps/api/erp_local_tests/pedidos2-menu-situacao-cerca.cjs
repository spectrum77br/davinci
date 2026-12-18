// 18/12/2026 (a thatcher sem Em digitação no menu: cerca de tag, nenhum pedido das tags dela em Em aberto nem em Em
// digitação; o botão dizia "Situação (1)" com a lista vazia e a caixinha marcada não aparecia para ser desmarcada).
// O menu Situação de quem só consulta: as situações que a resposta traz (o ERP manda as da lista inteira:
// test_store_sales_lista.py) e, se a resposta não trouxer a marcada, ela continua no menu, marcada, para poder sair.
// Com as telas de verdade do ERP (os arquivos na ordem do index.html) num navegador de mentira (jsdom), como o
// pedidos2-filtros-layout-m912.cjs. Nada sai daqui: o fetch dublê (pedidos2_dubles.cjs) responde.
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
const code=scripts.map(name=>fs.readFileSync(path.join(assets,name),'utf8')).join('\n');
const codeNaPedidos=code.replace("let pvSubaba=null;","let pvSubaba='pedidos';");
if(codeNaPedidos===code)throw new Error('pedidos2.js: a subaba nasce null (ainda não decidida)');
const doms=new Set();
afterEach(()=>{for(const dom of doms)dom.window.close();doms.clear();});
const settle=async(n=12)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const {fake}=require('./pedidos2_dubles.cjs');
const CONSULTA_ROTA='/api/pedidos-consulta/lista';
const resposta=(status,data)=>({ok:status<400,status,headers:{get:()=>null},json:async()=>JSON.parse(JSON.stringify(data))});
// Como a thatcher: o Pedidos de consulta dos grupos, com as tags dv e us (a cerca é do servidor).
const EU={id:'u-dv',name:'operadora dv',role:'user',status:'active',permissions:{controle_estoque:{view:true},erp_pedidos:{view:true}},stock_tags:['dv','us'],erp:false,erp_movimentacao:false,erp_produtos:false,erp_pedidos:true,colunas:{}};
// As situações que o ERP manda com a correção: as da lista inteira (as mesmas do administrador).
const TODAS=[{id:83955,nome:'Aguardando Cancelamento'},{id:83957,nome:'Aguardando Devolução'},{id:12,nome:'Cancelado'},{id:6,nome:'Em aberto'},{id:15,nome:'Em andamento'},{id:21,nome:'Em digitação'},{id:83953,nome:'Entregue'},{id:84677,nome:'Manutenção'},{id:83956,nome:'Perdimento'},{id:83960,nome:'Problemas'},{id:545902,nome:'Resolvido'}];
// O que o ERP de antes mandava: só as situações dos pedidos que ela via (sem Em aberto e sem Em digitação).
const SO_AS_DELA=TODAS.filter(s=>s.id!==6&&s.id!==21);

async function setup(situacoes){
 const dom=new JSDOM(html.replace('<body>','<body data-erp-portao="1" class="embedded">'),{url:'http://127.0.0.1:8765/erp?embed=1#orders/store',runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document;
 const rotas=({u,body,f})=>{
  if(u.pathname==='/api/auth/me')return resposta(200,EU);
  if(u.pathname!==CONSULTA_ROTA)return null;
  // A cerca dela: nenhum pedido em Em aberto nem em Em digitação.
  const vazia=Array.isArray(body.situacoes)&&body.situacoes.every(s=>s===6||s===21);
  return resposta(200,{items:vazia?[]:f.vendas,total:vazia?0:f.vendas.length,offset:body.offset,limit:body.limit,situations:{6:'Em aberto',21:'Em digitação'},
   opcoes:{plataformas:[{id:'shopee',nome:'Shopee'}],contas:[],equipes:[],situacoes,categorias:[],tags:['.dv']}});
 };
 const f=fake({rotas});
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 w.fetch=(url,options)=>f.handle(url,options);
 w.eval(codeNaPedidos);
 await settle();
 const e={w,d,f};
 e.listas=()=>f.calls.filter(c=>c.path===CONSULTA_ROTA);
 e.botao=()=>d.querySelector('[data-pv-menu="situacao"]');
 e.abrir=async()=>{if(!d.querySelector('[data-pv-menu-box="situacao"]'))e.botao().click();await settle();return d.querySelector('[data-pv-menu-box="situacao"]');};
 e.opcoes=()=>[...d.querySelectorAll('[data-pv-menu-box="situacao"] [data-pv-option="situacao"]')].map(i=>[i.value,i.closest('label').textContent,i.checked]);
 e.marca=async(v,on)=>{const i=d.querySelector(`[data-pv-menu-box="situacao"] [data-pv-option="situacao"][value="${v}"]`);i.checked=on;i.dispatchEvent(new w.Event('change',{bubbles:true}));await settle();};
 return e;
}

test('18/12/2026 menu Situação de quem tem cerca de tag: com as situações da lista inteira, Em aberto (a de fábrica, marcada) e Em digitação estão no menu; marcar Em digitação a leva ao pedido da lista; desmarcar tudo tira o filtro',async()=>{
 const e=await setup(TODAS);
 assert.equal(e.listas().at(-1).body.situacoes?.join(),'6','abre em Em aberto, como sempre');
 assert.equal(e.botao().textContent.trim(),'Situação (1)');
 await e.abrir();
 const nomes=e.opcoes().map(o=>o[1]);
 assert.ok(nomes.includes('Em aberto')&&nomes.includes('Em digitação'),nomes.join(' | '));
 assert.deepEqual(nomes,[...TODAS.map(s=>s.nome).sort((a,b)=>a.localeCompare(b,'pt-BR')),'Sem situação']);
 assert.deepEqual(e.opcoes().filter(o=>o[2]).map(o=>o[0]),['6'],'a marcada aparece marcada');
 await e.marca('21',true);
 assert.deepEqual(e.listas().at(-1).body.situacoes,[6,21]);
 await e.marca('6',false);await e.marca('21',false);
 assert.equal(e.listas().at(-1).body.situacoes,undefined,'sem caixinha marcada, sem filtro');
 assert.equal(e.botao().textContent.trim(),'Situação');
});

test('18/12/2026 menu Situação: se a resposta não traz a situação marcada (o ERP de antes), ela continua no menu, marcada, com o nome, e pode ser desmarcada',async()=>{
 const e=await setup(SO_AS_DELA);
 assert.equal(e.botao().textContent.trim(),'Situação (1)');
 await e.abrir();
 const marcada=e.opcoes().find(o=>o[0]==='6');
 assert.deepEqual(marcada,['6','Em aberto',true],'Em aberto, a de fábrica, aparece marcada');
 assert.equal(e.opcoes().filter(o=>o[0]==='21').length,0,'a que não está marcada nem na resposta não é inventada');
 assert.equal(e.opcoes().at(-1)[1],'Sem situação','"Sem situação" segue por último');
 await e.marca('6',false);
 assert.equal(e.listas().at(-1).body.situacoes,undefined,'desmarcada: a lista volta sem o filtro');
 assert.equal(e.botao().textContent.trim(),'Situação');
 assert.equal(e.opcoes().filter(o=>o[0]==='6').length,0,'desmarcada e fora da resposta, sai do menu');
});
