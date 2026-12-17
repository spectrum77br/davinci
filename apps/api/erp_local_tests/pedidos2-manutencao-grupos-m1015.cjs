// M-1015 (17/12/2026; dono: "quando desmarco a flag manutenção, desmarca de pedidos. corrigir."): a subaba Manutenção da
// tela Pedidos pela linha Manutenção dos grupos (o /me: erp_manutencao, services/erp_acesso.ve_manutencao), separada
// da linha Pedidos (erp_pedidos). Com as telas de verdade num navegador de mentira (jsdom), no molde do
// pedidos2-devolucoes-grupos-m959.cjs; a rota e o /me de verdade: tests/test_pedidos_manutencao_m1015.py. Aqui: quem
// tem só a Manutenção (entra na Pedidos e vê só ela, só para ler), quem tem só a Pedidos (sem a subaba e sem a rota),
// a Manutenção com a Devolução, e o grupo Vendas com as duas (como antes).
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
const ROTA='/api/pedidos-venda/manutencao';
const v={view:true,edit:false,delete:false};
const pessoa=(permissions,resto)=>({id:'u-1',name:'pessoa',role:'user',status:'active',permissions,stock_tags:['pi'],erp:false,erp_movimentacao:false,erp_produtos:false,erp_pedidos:false,erp_devolucao:false,erp_manutencao:false,colunas:{},...resto});
// O grupo Vendas depois da migração 0687 (as duas linhas); o mesmo com a Manutenção desmarcada (a foto aprovada) e com
// a Pedidos desmarcada; a Manutenção com a Devolução, sem a Pedidos.
const VENDAS=pessoa({controle_estoque:v,erp_pedidos:v,pedidos_manutencao:v,devolucoes:v,logistica:v},{erp_pedidos:true,erp_manutencao:true,erp_devolucao:true});
const SO_PEDIDOS=pessoa({erp_pedidos:{view:true,edit:true,delete:true}},{erp_pedidos:true});
const SO_MANUTENCAO=pessoa({pedidos_manutencao:{view:true,edit:true,delete:true}},{erp_manutencao:true});
const MANUTENCAO_E_DEVOLUCAO=pessoa({pedidos_manutencao:v,devolucoes:v},{erp_manutencao:true,erp_devolucao:true});

async function setup(me,{hash='orders/store',...opts}={}){
 const dom=new JSDOM(html,{url:`http://127.0.0.1:8765/erp?embed=1#${hash}`,runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document;
 const ok=(status,data)=>({ok:status<400,status,headers:{get:()=>null},json:async()=>plain(data)});
 // O DaVinci diz que a consulta não grava (pode_editar: false), como routers/pedido_manutencao.lista.
 const f=fake({administrador:false,podeEditar:false,...opts,rotas:async x=>{
  if(x.u.pathname==='/api/auth/me')return ok(200,me);
  if(x.u.pathname==='/api/pedidos-consulta/lista')return ok(200,{items:[],total:0,opcoes:{plataformas:[],contas:[],equipes:[],situacoes:[],categorias:[],tags:[]}});
 }});
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 w.URL.createObjectURL=()=>'blob:x';w.URL.revokeObjectURL=()=>{};w.HTMLAnchorElement.prototype.click=function(){};
 const st=d.createElement('style');st.textContent=realCss;d.head.append(st);
 w.fetch=(url,options)=>f.handle(url,options);
 w.eval(codigo+`;window.__m={subaba:()=>pvSubaba,barrados:()=>[...erpBarrados],pedir:(u,o)=>fetch(u,o).then(r=>r.status,e=>e.message),nivel:()=>erpNivel,tem:id=>pvTemSubaba(id),doMenu:()=>pvSubabaDoMenu(),pessoa:()=>erpPessoa};`);
 await settle();
 const e={w,d,f,m:w.__m};
 e.abas=()=>[...d.querySelectorAll('#pv-subabas [data-pv-subaba]')].map(b=>b.textContent.trim()+(b.classList.contains('active')?'*':''));
 e.calls=p=>f.calls.filter(c=>c.path===p);
 e.ir=async id=>{d.querySelector(`[data-pv-subaba="${id}"]`).click();await settle();};
 e.linhas=()=>d.querySelectorAll('tr[data-pm-linha]').length;
 return e;
}
// Só leitura: a lista sai só por GET, sem caixinha, sem Excel, sem o botão das células e sem o Finalizar.
const soLe=e=>{
 const dela=e.f.calls.filter(c=>c.path.startsWith(ROTA));
 assert.ok(dela.length>=1);assert.ok(dela.every(c=>c.path===ROTA&&c.method==='GET'),JSON.stringify(dela.map(c=>[c.method,c.path])));
 const sec=e.d.querySelector('[data-pv-manutencao]');
 assert.ok(sec.classList.contains('pv-consulta'));
 assert.equal(sec.querySelector('[data-pm-pick]'),null);assert.equal(sec.querySelector('[data-pm-excel]'),null);
 assert.equal(sec.querySelector('[data-pm-abrir]'),null);assert.equal(sec.querySelector('[data-pm-finalizar]'),null);
 assert.deepEqual([...e.m.barrados()],[]);
};

test('M-1015 item 4: quem tem só a Manutenção entra na Pedidos e vê só ela, sem fileira, sem a lista de pedidos e sem outra rota',async()=>{
 for(const hash of ['orders/store','orders','']){
  const e=await setup(SO_MANUTENCAO,{hash});
  assert.equal(e.m.nivel(),'movimentacao',hash);assert.equal(e.m.subaba(),'manutencao',hash);
  assert.deepEqual(e.abas(),[],'com uma subaba só, nem a fileira');assert.equal(e.linhas(),5,hash);soLe(e);
  assert.deepEqual([...new Set(e.f.calls.map(c=>`${c.method} ${c.path}`))].sort(),['GET /api/auth/me',`GET ${ROTA}`],hash);
 }
});

test('M-1015 item 4: quem tem só a Manutenção não escapa dela: o menu volta a ela e as rotas dos outros não saem',async()=>{
 const e=await setup(SO_MANUTENCAO);
 for(const id of ['pedidos','logistica','devolucao','reembolsos','gerente'])assert.equal(e.m.tem(id),false,id);
 e.m.doMenu();await settle();assert.equal(e.m.subaba(),'manutencao');
 const antes=e.f.calls.length;
 for(const [u,o] of [['/api/pedidos-consulta/lista'],[`${ROTA}/m1`,{method:'PATCH',body:'{}'}],[`${ROTA}/m1/finalizar`],[`${ROTA}/m1/finalizar`,{method:'POST',body:'{}'}],[ROTA,{method:'POST',body:'{}'}],['/api/pedidos-venda/devolucoes'],['/api/erp-local/state']])assert.equal(await e.m.pedir(u,o),'Fora do acesso desta tela.',u);
 assert.equal(e.f.calls.length,antes,'nada saiu da tela');
});

test('M-1015 item 4: quem tem só a Pedidos (Ver, Editar e Excluir) não vê a subaba Manutenção nem lê a lista dela',async()=>{
 const e=await setup(SO_PEDIDOS);
 assert.equal(e.m.subaba(),'pedidos');assert.equal(e.m.tem('manutencao'),false);
 assert.deepEqual(e.abas(),[],'só a Pedidos: sem a fileira');
 assert.equal(e.calls(ROTA).length,0);
 assert.equal(await e.m.pedir(ROTA),'Fora do acesso desta tela.');
 assert.ok(e.calls('/api/pedidos-consulta/lista').length>=1,'a lista de pedidos abre como antes');
 // O menu de fora (o DaVinci) não leva à Manutenção.
 e.m.doMenu();await settle();assert.equal(e.m.subaba(),'pedidos');
});

test('M-1015: a Manutenção com a Devolução, sem a Pedidos: as duas subabas, abrindo na Manutenção',async()=>{
 const e=await setup(MANUTENCAO_E_DEVOLUCAO);
 assert.deepEqual(e.abas(),['Devolução','Manutenção*']);assert.equal(e.linhas(),5);soLe(e);
 assert.equal(e.m.tem('pedidos'),false);assert.equal(e.calls('/api/pedidos-consulta/lista').length,0);
 await e.ir('devolucao');assert.equal(e.m.subaba(),'devolucao');
 await e.ir('manutencao');assert.equal(e.m.subaba(),'manutencao');assert.equal(e.linhas(),5);
});

test('M-1015: o grupo Vendas com as duas linhas fica como antes (Devolução, Logística, Manutenção e Pedidos)',async()=>{
 const e=await setup(VENDAS);
 assert.deepEqual(e.abas(),['Devolução','Logística*','Manutenção','Pedidos']);
 await e.ir('manutencao');assert.equal(e.linhas(),5);soLe(e);
 await e.ir('pedidos');assert.equal(e.m.subaba(),'pedidos');assert.ok(e.calls('/api/pedidos-consulta/lista').length>=1);
});

test('M-1015 item 3: a subaba Manutenção segue o /me (erp_manutencao), não a permissão erp_pedidos',async()=>{
 // A Pedidos marcada nas permissões e o servidor dizendo que a Manutenção não (a linha desmarcada no grupo).
 const e=await setup({...VENDAS,permissions:{...VENDAS.permissions,pedidos_manutencao:{view:false,edit:false,delete:false}},erp_manutencao:false});
 assert.deepEqual(e.abas(),['Devolução','Logística*','Pedidos']);assert.equal(e.m.pessoa().manutencao,false);
 assert.equal(await e.m.pedir(ROTA),'Fora do acesso desta tela.');
 // Sem nenhuma das três (Pedidos, Devolução, Manutenção) e sem Estoque: a tela não abre.
 const nada=await setup(pessoa({pedidos_manutencao:v}));
 assert.equal(nada.m.nivel(),'nenhum');
});
