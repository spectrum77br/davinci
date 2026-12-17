// M-959 (Prévia 167, parte D1, 16/12/2026): a subaba Devolução da tela Pedidos para quem tem a linha Devoluções dos
// grupos (o /me: erp_devolucao). Com as telas de verdade num navegador de mentira (jsdom), no molde do
// pedidos2-devolucoes-m868.cjs; a rota e o /me de verdade: tests/test_grupos_atendimento_devolucao_m959.py. Aqui: as
// três equipes e o Churchill (Pedidos de consulta + Devoluções), o thatcher (Estoque + Devoluções, sem erp_pedidos), quem
// só tem Devoluções, o operador de estoque e o administrador; e que a tela só lê, sem o Financeiro.
const {test,afterEach}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {createRequire}=require('node:module');
const {randomUUID}=require('node:crypto');
const webRequire=createRequire(path.resolve(__dirname,'../../web/package.json'));
const {JSDOM}=webRequire('jsdom');
const assets=path.resolve(__dirname,'../app/erp_local/static');
const ler=name=>fs.readFileSync(path.join(assets,name),'utf8');
const html=ler('index.html').replace('<body>','<body data-erp-portao="1" class="embedded">');
const codigo=[...html.matchAll(/<script src="\/assets\/([^"]+)"/g)].map(m=>ler(m[1])).join('\n');
const realCss=['style.css','bling-layout.css'].map(ler).join('\n');
const doms=new Set();
afterEach(()=>{for(const dom of doms)dom.window.close();doms.clear();});
const settle=async(n=20)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const {fake,plain}=require('./pedidos2_dubles.cjs');
const ROTA='/api/pedidos-venda/devolucoes';
const v={view:true,edit:false,delete:false};
const pessoa=(permissions,resto)=>({id:'u-1',name:'pessoa',role:'user',status:'active',permissions,stock_tags:['pi'],erp:false,erp_movimentacao:false,erp_produtos:false,erp_pedidos:false,erp_devolucao:false,colunas:{},...resto});
// Quem é quem nos grupos (16/12/2026): Vendas, Churchill e Cairo SA; o thatcher; só Devoluções; o operador.
// M-1015 (17/12/2026): Vendas com a linha Manutenção (pedidos_manutencao; o /me: erp_manutencao), como depois da
// migração 0687.
const VENDAS=pessoa({controle_estoque:v,erp_pedidos:v,pedidos_manutencao:v,devolucoes:v,logistica:v},{erp_pedidos:true,erp_manutencao:true,erp_devolucao:true});
const THATCHER=pessoa({controle_estoque:v,devolucoes:v,chamados:v},{erp_movimentacao:true,erp_pedidos:true,erp_devolucao:true});
const SO_DEVOLUCAO=pessoa({devolucoes:v},{erp_devolucao:true});
const OPERADOR=pessoa({controle_estoque:v},{erp_movimentacao:true,erp_pedidos:true});

async function setup(me,{hash='orders/store',...opts}={}){
 const dom=new JSDOM(html,{url:`http://127.0.0.1:8765/erp?embed=1#${hash}`,runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document;
 const ok=(status,data)=>({ok:status<400,status,headers:{get:()=>null},json:async()=>plain(data)});
 const f=fake({administrador:false,...opts,rotas:async x=>{
  if(x.u.pathname==='/api/auth/me')return ok(200,me);
  if(x.u.pathname==='/api/pedidos-consulta/lista')return ok(200,{items:[],total:0,opcoes:{plataformas:[],contas:[],equipes:[],situacoes:[],categorias:[],tags:[]}});
 }});
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 w.URL.createObjectURL=()=>'blob:x';w.URL.revokeObjectURL=()=>{};w.HTMLAnchorElement.prototype.click=function(){};
 const st=d.createElement('style');st.textContent=realCss;d.head.append(st);
 w.fetch=(url,options)=>f.handle(url,options);
 w.eval(codigo+`;window.__m={subaba:()=>pvSubaba,barrados:()=>[...erpBarrados],pedir:(u,o)=>fetch(u,o).then(r=>r.status,e=>e.message),nivel:()=>erpNivel,tem:id=>pvTemSubaba(id),doMenu:()=>pvSubabaDoMenu()};`);
 await settle();
 const e={w,d,f,m:w.__m};
 e.abas=()=>[...d.querySelectorAll('#pv-subabas [data-pv-subaba]')].map(b=>b.textContent.trim()+(b.classList.contains('active')?'*':''));
 e.calls=p=>f.calls.filter(c=>c.path===p);
 e.ir=async id=>{d.querySelector(`[data-pv-subaba="${id}"]`).click();await settle();};
 e.linhas=()=>d.querySelectorAll('tr[data-pdo-linha]').length;
 return e;
}
const soLe=e=>{
 const dela=e.f.calls.filter(c=>c.path.startsWith(ROTA));
 assert.ok(dela.length>=1);assert.ok(dela.every(c=>c.path===ROTA&&c.method==='GET'),JSON.stringify(dela.map(c=>[c.method,c.path])));
 assert.equal(e.d.querySelector('[data-pdo-financeiro]'),null);assert.equal(e.d.querySelector('[data-pdo-fin]'),null);
 assert.doesNotMatch(e.d.querySelector('[data-pv-devolucoes]').textContent,/Financeiro/);
 assert.deepEqual([...e.m.barrados()],[]);
};

test('M-959 item 2: o Pedidos de consulta com Devoluções ganha a subaba Devolução, sem mudar a de entrada; a lista abre, só para ler',async()=>{
 const e=await setup(VENDAS);
 assert.deepEqual(e.abas(),['Devolução','Logística*','Manutenção','Pedidos']);
 assert.equal(e.calls(ROTA).length,0,'a lista só é lida quando a pessoa abre a subaba');
 await e.ir('devolucao');
 assert.deepEqual(e.abas(),['Devolução*','Logística','Manutenção','Pedidos']);assert.equal(e.linhas(),14);
 assert.ok(e.d.querySelector('[data-pv-devolucoes]').classList.contains('pv-consulta'));soLe(e);
 await e.ir('pedidos');assert.equal(e.m.subaba(),'pedidos');assert.equal(e.calls('/api/pedidos-consulta/lista').length>=1,true);
});

test('M-959 item 2: o thatcher (Estoque + Devoluções, sem erp_pedidos) vê Devolução e Pedidos, e abre na Pedidos como antes',async()=>{
 const e=await setup(THATCHER);
 assert.deepEqual(e.abas(),['Devolução','Pedidos*']);
 await e.ir('devolucao');assert.equal(e.linhas(),14);soLe(e);
});

test('M-959 item 2: quem só tem Devoluções entra na Pedidos e vê só a Devolução: sem fileira, sem a lista de pedidos e sem outra rota',async()=>{
 for(const hash of ['orders/store','orders','']){
  const e=await setup(SO_DEVOLUCAO,{hash});
  assert.equal(e.m.nivel(),'movimentacao',hash);assert.equal(e.m.subaba(),'devolucao',hash);
  assert.deepEqual(e.abas(),[],'com uma subaba só, nem a fileira');assert.equal(e.linhas(),14);soLe(e);
  assert.deepEqual([...new Set(e.f.calls.map(c=>`${c.method} ${c.path}`))].sort(),['GET /api/auth/me',`GET ${ROTA}`],hash);
 }
});

test('M-959 item 2: quem só tem Devoluções não escapa dela: os avisos do menu e as rotas dos outros',async()=>{
 const e=await setup(SO_DEVOLUCAO);
 for(const id of ['pedidos','logistica','manutencao','reembolsos','gerente'])assert.equal(e.m.tem(id),false,id);
 e.m.doMenu();await settle();assert.equal(e.m.subaba(),'devolucao');
 const antes=e.f.calls.length;
 for(const [u,o] of [['/api/pedidos-consulta/lista'],[`${ROTA}/financeiro`,{method:'POST',body:'{}'}],[`${ROTA}/financeiro/previa`,{method:'POST',body:'{}'}],[ROTA,{method:'POST',body:'{}'}],['/api/erp-local/state'],['/api/pedidos-venda/manutencao']])assert.equal(await e.m.pedir(u,o),'Fora do acesso desta tela.',u);
 assert.equal(e.f.calls.length,antes,'nada saiu da tela');
});

test('M-959: o operador de estoque e quem tem o Pedidos sem Devoluções ficam como estavam',async()=>{
 const op=await setup(OPERADOR);
 assert.deepEqual(op.abas(),[],'só a Pedidos: sem a fileira');assert.equal(op.m.subaba(),'pedidos');assert.equal(op.calls(ROTA).length,0);
 assert.equal(await op.m.pedir(ROTA),'Fora do acesso desta tela.');
 const sem=await setup({...VENDAS,permissions:{controle_estoque:v,erp_pedidos:v,pedidos_manutencao:v},erp_devolucao:false});
 assert.deepEqual(sem.abas(),['Manutenção*','Pedidos']);assert.equal(await sem.m.pedir(ROTA),'Fora do acesso desta tela.');
});

test('M-959: o administrador continua com a subaba inteira, com o Financeiro',async()=>{
 const e=await setup({...pessoa({}),role:'admin',erp:true},{administrador:true});
 assert.ok(e.abas().includes('Devolução'),e.abas().join());await e.ir('devolucao');
 assert.equal(e.linhas(),14);assert.ok(e.d.querySelector('[data-pdo-financeiro]'));
 assert.equal(e.d.querySelector('[data-pv-devolucoes]').classList.contains('pv-consulta'),false);
});
