// M-838 (13/12/2026, parte F de 8): o Finalizar da subaba Manutenção da tela Pedidos do ERP, com as telas de verdade
// (os arquivos na ordem do index.html) num navegador de mentira (jsdom). Troca o pedidos2-manutencao-finalizar-m695
// (a escolha Novo/Salvado saiu). As rotas são dublês no formato de routers/pedido_manutencao.py (PREVIAS_M838 e
// finalizarM838, aqui); a rota de verdade, o z, a entrada no Estoque e a situação do pedido ficam no pytest
// (tests/test_manutencao_finalizar_m838.py).
// Aqui: a coluna Finalizado (botão, data e dica; o Tentar de novo); a janela (×, "Pedido N", a linha Descrição ·
// Código · Quantidade · Armazém*, o z que vai ser criado, as outras peças com a situação); sem Novo/Salvado; o armazém
// obrigatório (caixinhas de escolha única, o sugerido marcado, celular sem cd e dv); os campos que faltam para o z; o
// envio (sem condição, "Finalizando…", um envio só, a mesma chave no reenvio); a mensagem com a situação real; o
// Tentar de novo na janela quando o z ou a entrada não terminou; as recusas; nenhum texto citando o Bling ou a
// Devolução; o modo consulta sem botão.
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
const realCss=['style.css','bling-layout.css'].map(f=>fs.readFileSync(path.join(assets,f),'utf8')).join('\n');
const doms=new Set();
afterEach(()=>{for(const dom of doms)dom.window.close();doms.clear();});
const settle=async(n=10)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const {fake,MANUTENCAO_M695}=require('./pedidos2_dubles.cjs');
const ROTA='/api/pedidos-venda/manutencao';
const SEM_RESPOSTA='Pode ter sido gravado: repita o MESMO envio para conferir (nada é lançado duas vezes).';
const EU_PEDIDOS={id:'u-pi',name:'operador pi',role:'user',status:'active',permissions:{controle_estoque:{view:true,edit:true},erp_pedidos:{view:true}},stock_tags:['pi'],erp:false,erp_movimentacao:false,erp_produtos:false,erp_pedidos:true,colunas:{}};


// A prévia do DaVinci (GET …/manutencao/{id}/finalizar, M-838): m1 dg010 celular (os armazéns sem cd e dv; o pi
// sugerido; as outras peças com a situação), m3 a mala (com cd e dv, nada sugerido, o z pede Cor e NCM), m7 já z (cria
// OUTRO z, o próximo) e m6 (o Estoque não montou o z agora).
const ARM_CEL=[{armazem:'.ci',nome:'ci'},{armazem:'.pi',nome:'pi'},{armazem:'.ra',nome:'ra'},{armazem:'.sp',nome:'sp'}];
const ARM_TODOS=[{armazem:'.cd',nome:'cd'},{armazem:'.ci',nome:'ci'},{armazem:'.dv',nome:'dv'},{armazem:'.pi',nome:'pi'}];
const zTexto=(z,nome,n=1)=>`Cria o ${z} · ${nome} · Salvado, Ativo, Vendas Sim, sem kits · Entrada de ${n} ${n===1?'unidade':'unidades'} no armazém escolhido`;
const base={valor:null,tentar_de_novo:false,erro_entrada:null,estoque_lido:true,estoque_status:null,pode_finalizar:true,finalizado:null};
const PREVIAS_M838={
 m1:{...base,id:'m1',pedido:'2000018509205724',pedido_marketplace:'2000018509205724',pedido_bling:'313500',produto:'Uranyx F105 12.64 - Preto',codigo:'dg010',quantidade:1,valor:45,
  outras_pecas:[{codigo:'a003',condicao:'Resolvido'},{codigo:'a004',condicao:'Perdimento'}],
  z:{codigo:'z2845',nome:'Uranyx F105 12.64 - Preto',texto:zTexto('z2845','Uranyx F105 12.64 - Preto'),faltam:[],erro:null},armazens:ARM_CEL,armazem:'.pi',celular:true},
 m3:{...base,id:'m3',pedido:'261119P0T83BCG',pedido_marketplace:'261119P0T83BCG',pedido_bling:null,produto:'Mala Lisa M2 tamanho 20 - Cinza Escuro (DT - DTLG014 - DT14)',codigo:'b030.18',quantidade:1,outras_pecas:[],
  z:{codigo:'z2845',nome:'Mala Lisa M2 tamanho 20 - Cinza Escuro (DT - DTLG014 - DT14)',texto:zTexto('z2845','Mala Lisa M2 tamanho 20 - Cinza Escuro (DT - DTLG014 - DT14)'),
   faltam:[{campo:'cor',rotulo:'Cor',tipo:'lista',opcoes:[{id:'cor-1',nome:'Cinza Escuro'},{id:'cor-2',nome:'Preto'}]},{campo:'ncm',rotulo:'NCM',tipo:'texto',opcoes:[]}],erro:null},armazens:ARM_TODOS,armazem:null,celular:false},
 m6:{...base,id:'m6',pedido:'587417757030843409',pedido_marketplace:'587417757030843409',pedido_bling:'313520',produto:'Uranyx Note 13 8.256 - Azul',codigo:'dg107',quantidade:1,outras_pecas:[],
  z:{codigo:'z2845',nome:'Uranyx Note 13 8.256 - Azul',texto:zTexto('z2845','Uranyx Note 13 8.256 - Azul'),faltam:[],erro:'O Estoque do DaVinci não respondeu agora: tente de novo em instantes.'},armazens:ARM_CEL,armazem:'.ci',celular:true},
 m7:{...base,id:'m7',pedido:'2000015342626300',pedido_marketplace:'2000015342626300',pedido_bling:'313521',produto:'Uranyx A17',codigo:'z0399',quantidade:2,outras_pecas:[],
  z:{codigo:'z2845',nome:'Uranyx A17',texto:zTexto('z2845','Uranyx A17',2),faltam:[],erro:null},armazens:ARM_CEL,armazem:'.pi',celular:true},
};
// O POST do dublê, como a rota: sem condição (a aba de antes recebe 409 tela_velha); o armazém da lista; os campos que
// faltam. `f.falharEntrada` = o z ou a entrada não terminou (200 com o Tentar de novo; a prévia passa a mostrá-lo).
// O Tentar de novo não confere armazém nem campos (o MESMO z, o MESMO armazém).
const FIN_DIA='2026-12-10',FIN_DIA_BR='10/12/2026';
const MSG_OK='Finalizado: z2845 criado. O pedido segue em Perdimento (a004).';
const MSG_FALHOU='O Estoque do DaVinci não respondeu: a entrada não foi feita. Use Tentar de novo no Finalizar.';
const PENDENTE='Finalizado em 10/12/2026. A criação do z2845 ou a entrada no estoque não terminou: abra o Finalizar e use Tentar de novo.';
function finalizarM838(f,id,body){
 const item=f.manutencao.find(i=>i.id===id),p=f.previas[id];
 const recusa=(status,code,message,mais={})=>[status,{detail:{code,message,...mais}}];
 if(!item||!p)return recusa(404,'lancamento_nao_encontrado','Lançamento não encontrado: atualize a lista.');
 if(body?.condicao)return recusa(409,'tela_velha','A janela do Finalizar mudou: atualize a página (F5) e finalize de novo. Nada foi gravado.');
 const z=p.z.codigo;
 let arm;
 if(p.tentar_de_novo)arm=p.armazens.find(a=>a.armazem===p.armazem);
 else{
  if(item.finalizado)return recusa(409,'ja_finalizado',`Este lançamento já foi finalizado em ${item.finalizado.split('-').reverse().join('/')}.`);
  arm=p.armazens.find(a=>a.armazem===body?.armazem);
  if(!arm)return recusa(422,'armazem_invalido','Escolha um dos armazéns da janela.');
  const faltam=(p.z.faltam||[]).filter(c=>!String(body.campos?.[c.campo]??'').trim());
  if(faltam.length)return recusa(422,'faltam_campos',`Falta preencher: ${faltam.map(c=>c.rotulo).join(', ')}.`,{faltam});
 }
 if(f.falharEntrada){
  Object.assign(p,{tentar_de_novo:true,armazem:arm.armazem,erro_entrada:'O Estoque do DaVinci não respondeu.',pode_finalizar:true});
  Object.assign(item,{tentar_de_novo:true,pode_finalizar:true,finalizado:null,finalizado_resumo:PENDENTE,estoque_status:'falhou'});
  return [200,{id,finalizado:null,condicao:'Salvado',codigo:z,armazem:arm.nome,estoque_status:'falhou',tentar_de_novo:true,resumo:PENDENTE,situacao:null,mensagem:MSG_FALHOU}];
 }
 const resumo=`Resolvido em ${FIN_DIA_BR}. ${z} criado (Salvado) · entrada no armazém ${arm.nome}`;
 item.fin={finalizado:FIN_DIA,condicao:'Salvado',codigo:z,armazem:arm.nome,resumo};
 Object.assign(p,{tentar_de_novo:false,erro_entrada:null});
 Object.assign(item,{finalizado:FIN_DIA,finalizado_resumo:resumo,pode_finalizar:false,tentar_de_novo:false,estoque_status:'ok'});
 return [200,{id,finalizado:FIN_DIA,condicao:'Salvado',codigo:z,armazem:arm.nome,estoque_status:'ok',tentar_de_novo:false,resumo,situacao:'Perdimento',mensagem:f.mensagem||MSG_OK,...(f.chamado?{chamado:f.chamado}:{})}];
}
const DICA='Criar o z novo (Salvado) e dar entrada no armazém escolhido';
const DICA_TENTAR='A criação do z ou a entrada no estoque não terminou: abra o Finalizar e use Tentar de novo';
// Nenhum texto da janela cita o Bling nem a tela Devolução (M-838 item G).
const semBlingNemDevolucao=e=>{const j=e.janela();const t=j.textContent+[...j.querySelectorAll('[title]')].map(x=>x.getAttribute('title')).join(' ');return !/bling|devolu/i.test(t);};

async function setup(opts={}){
 const address='http://127.0.0.1:8765/erp?embed=1#orders/store';
 const dom=new JSDOM(opts.portao?html.replace('<body>','<body data-erp-portao="1" class="embedded">'):html,{url:address,runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document,f=fake({manutencao:MANUTENCAO_M695,previas:PREVIAS_M838,...opts});f.finalizarResp=({id,body})=>finalizarM838(f,id,body);opts.prepara?.(f);
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 const st=d.createElement('style');st.textContent=realCss;d.head.append(st);
 w.fetch=(url,options)=>f.handle(url,options);
 w.eval(code);
 await settle();
 const e={dom,w,d,f};
 e.calls=(p,m)=>f.calls.filter(c=>c.path===p&&(!m||c.method===m));
 e.posts=id=>e.calls(`${ROTA}/${id}/finalizar`,'POST');
 e.entrar=async()=>{d.querySelector('[data-pv-subaba="manutencao"]').click();await settle();};
 e.headers=()=>[...d.querySelectorAll('table[data-pm-grid] thead th:not(.pv-resto):not(.pv-pick)')].map(th=>th.textContent.trim());
 e.row=id=>d.querySelector(`tr[data-pm-linha="${id}"]`);
 e.cell=(id,label)=>{const i=e.headers().indexOf(label);assert.ok(i>=0,'coluna à vista: '+label);return [...e.row(id).querySelectorAll('td:not(.pv-pick):not(.pv-resto)')][i];};
 e.texto=(id,label)=>e.cell(id,label).textContent.trim();
 e.css=el=>w.getComputedStyle(el);
 e.notice=()=>d.getElementById('notice').textContent;
 e.botao=id=>d.querySelector(`[data-pm-finalizar="${id}"]`);
 e.janela=()=>d.getElementById('pm-fin');
 e.abrir=async id=>{e.botao(id).click();await settle();return e.janela();};
 e.q=sel=>e.janela()?.querySelector(sel);
 e.qa=sel=>[...(e.janela()?.querySelectorAll(sel)||[])];
 e.arm=v=>e.q(`[data-pm-fin-arm][value="${v}"]`);
 // Nenhum código com a tag de envio na janela (texto e dicas).
 e.semTag=()=>{const j=e.janela();const t=j.textContent+[...j.querySelectorAll('[title]')].map(x=>x.getAttribute('title')).join(' ');return !/\b[a-z]+\d+\.(cd|ci|dv|pi|ra|sp)\b/i.test(t);};
 e.ir=()=>e.q('[data-pm-fin-ir]');
 e.armazens=()=>e.qa('[data-pm-fin-arm]').map(x=>[x.closest('label').textContent.trim(),x.checked]);
 e.erro=()=>{const b=e.q('.p2-dialog-error');return b&&!b.hidden?b.textContent:'';};
 e.change=async(el,checked)=>{if(checked!==undefined)el.checked=checked;el.dispatchEvent(new w.Event('change',{bubbles:true}));await settle(2);};
 e.type=async(el,value)=>{el.focus();el.value=value;el.dispatchEvent(new w.Event('input',{bubbles:true}));await settle(2);};
 e.key=(el,key)=>el.dispatchEvent(new w.KeyboardEvent('keydown',{key,bubbles:true,cancelable:true}));
 e.fundo=()=>{const j=e.janela();j.dispatchEvent(new w.MouseEvent('mousedown',{bubbles:true}));j.dispatchEvent(new w.MouseEvent('click',{bubbles:true}));};
 return e;
}

test('M-838: Finalizado is the last column — pending shows the 24px "Finalizar" button with the new hint; finalized shows dd/mm/aaaa with the summary; the entry whose z or entrada did not finish shows the button again with the "Tentar de novo" hint; no button without pode_finalizar, without write access and in consulta',async()=>{
 const e=await setup();await e.entrar();
 assert.equal(e.headers().at(-1),'Finalizado');
 const b=e.botao('m1');
 assert.deepEqual([b.textContent,b.getAttribute('title'),b.type],['Finalizar',DICA,'button']);
 assert.deepEqual([e.css(b).height,e.css(b).backgroundColor],['24px','rgb(255, 255, 255)']);
 assert.deepEqual([e.texto('m2','Finalizado'),e.cell('m2','Finalizado').getAttribute('title')],['09/12/2026','Resolvido em 09/12/2026. dg023 voltou Novo ao armazém sp']);
 assert.equal(e.botao('m2'),null);
 const t=await setup({manutencao:MANUTENCAO_M695.map(i=>i.id==='m1'?{...i,tentar_de_novo:true,pode_finalizar:true,finalizado:null,finalizado_resumo:PENDENTE,estoque_status:'falhou'}:i)});await t.entrar();
 assert.deepEqual([t.botao('m1').textContent,t.botao('m1').getAttribute('title'),t.cell('m1','Finalizado').getAttribute('title')],['Finalizar',DICA_TENTAR,PENDENTE]);
 const c=await setup({manutencao:MANUTENCAO_M695.map(i=>i.id==='m1'?{...i,pode_finalizar:false}:i)});await c.entrar();
 assert.equal(c.botao('m1'),null);assert.equal(c.texto('m1','Finalizado'),'—');
 const s=await setup({podeEditar:false});await s.entrar();
 assert.equal(s.d.querySelector('[data-pm-finalizar]'),null);
 const resposta=(status,data)=>({ok:status<400,status,headers:{get:()=>null},json:async()=>JSON.parse(JSON.stringify(data))});
 const rotas=({u,f})=>u.pathname==='/api/auth/me'?resposta(200,f.me):u.pathname==='/api/pedidos-consulta/lista'?resposta(200,{items:[],total:0,offset:0,limit:50,situations:{},opcoes:{plataformas:[],contas:[],equipes:[]}}):null;
 const q=await setup({portao:true,rotas,podeEditar:false,prepara:f=>{f.me=EU_PEDIDOS;}});
 await settle(12);await q.entrar();
 assert.ok(q.d.querySelector('[data-pv-manutencao].pv-consulta'));
 assert.equal(q.d.querySelector('[data-pm-finalizar]'),null);
 assert.equal(q.f.calls.filter(x=>x.path.endsWith('/finalizar')).length,0);
});

test('M-838: the window — × and "Pedido N", ONE line Descrição · Código · Quantidade · Armazém*, NO Novo/Salvado; the armazém is a required single choice (celular without cd and dv, the suggested one checked; "Escolha o armazém." when none); the z text, the celular note and the other pieces with their situation; nothing cites the Bling or the Devolução; ×, Cancelar, Esc and the backdrop close without saving',async()=>{
 const e=await setup();await e.entrar();
 const j=await e.abrir('m1');
 assert.ok(j);assert.equal(j.querySelector('h2').textContent,'Finalizar manutenção');
 assert.equal(e.q('.pm-fin-pedido').textContent,'Pedido 2000018509205724');
 assert.deepEqual(e.qa('.pm-fin-tabela th').map(x=>x.textContent),['Descrição','Código','Quantidade','Armazém*']);
 assert.deepEqual(e.qa('.pm-fin-tabela tbody td').slice(0,3).map(x=>x.textContent),['Uranyx F105 12.64 - Preto','dg010','1']);
 assert.equal(e.qa('[data-pm-fin-cond]').length,0,'sem Novo/Salvado');
 assert.equal(e.q('select'),null,'nunca seletor com seta');
 assert.deepEqual(e.armazens(),[['ci',false],['pi',true],['ra',false],['sp',false]]);
 assert.equal(e.q('[data-pm-fin-z]').textContent,'Cria o z2845 · Uranyx F105 12.64 - Preto · Salvado, Ativo, Vendas Sim, sem kits · Entrada de 1 unidade no armazém escolhido.');
 assert.equal(e.q('[data-pm-fin-celular]').textContent,'Celular não vai para os armazéns cd e dv.');
 assert.equal(e.q('[data-pm-fin-outras]').textContent,'Outras peças do pedido: a003 Resolvido, a004 Perdimento.');
 assert.ok(semBlingNemDevolucao(e));assert.ok(e.semTag());
 assert.deepEqual([e.ir().textContent,e.ir().disabled],['Finalizar',false]);
 // Desmarcar o armazém: "Escolha o armazém." e o Finalizar desliga; outro armazém liga (escolha única).
 await e.change(e.arm('.pi'),false);
 assert.equal(e.q('[data-pm-fin-armazem] [data-pm-fin-texto]').textContent,'Escolha o armazém.');
 assert.equal(e.ir().disabled,true);
 await e.change(e.arm('.sp'),true);
 assert.deepEqual(e.armazens(),[['ci',false],['pi',false],['ra',false],['sp',true]]);
 assert.equal(e.ir().disabled,false);
 await e.change(e.arm('.ci'),true);
 assert.deepEqual(e.armazens().filter(([,on])=>on),[['ci',true]]);
 // × fecha sem gravar; Cancelar, Esc e o fundo também.
 e.q('[data-pm-fin-fechar]').click();await settle();assert.equal(e.janela(),null);
 await e.abrir('m1');e.q('[data-pm-fin-cancelar]').click();await settle();assert.equal(e.janela(),null);
 await e.abrir('m1');e.key(e.janela(),'Escape');await settle();assert.equal(e.janela(),null);
 await e.abrir('m1');e.fundo();await settle();assert.equal(e.janela(),null);
 assert.equal(e.posts('m1').length,0);
 // A mala (não é celular): cd e dv na lista, nada sugerido.
 await e.abrir('m3');
 assert.deepEqual(e.armazens(),[['cd',false],['ci',false],['dv',false],['pi',false]]);
 assert.equal(e.q('[data-pm-fin-celular]'),null);
 assert.equal(e.q('[data-pm-fin-armazem] [data-pm-fin-texto]').textContent,'Escolha o armazém.');
});

test('M-838: Finalizar sends only the armazém and the fields (no condition), closes, shows the real situation ("Finalizado: z2845 criado. O pedido segue em Perdimento (a004).") and the date with the summary; the piece already a z creates ANOTHER z (z2845, 2 unidades)',async()=>{
 const e=await setup();await e.entrar();
 await e.abrir('m1');await e.change(e.arm('.sp'),true);
 e.ir().click();await settle();
 assert.deepEqual(e.posts('m1')[0].body,{armazem:'.sp',campos:{}});
 assert.ok(e.posts('m1')[0].headers['Idempotency-Key']);
 assert.equal(e.janela(),null);
 assert.equal(e.notice(),MSG_OK);
 assert.ok(!e.d.getElementById('notice').classList.contains('error'));
 assert.deepEqual([e.texto('m1','Finalizado'),e.cell('m1','Finalizado').getAttribute('title')],['10/12/2026','Resolvido em 10/12/2026. z2845 criado (Salvado) · entrada no armazém sp']);
 assert.equal(e.botao('m1'),null);
 // Já z (z0399): o texto diz que cria o z2845, com as 2 unidades.
 await e.abrir('m7');
 assert.equal(e.q('[data-pm-fin-z]').textContent,'Cria o z2845 · Uranyx A17 · Salvado, Ativo, Vendas Sim, sem kits · Entrada de 2 unidades no armazém escolhido.');
 assert.deepEqual(e.qa('.pm-fin-tabela tbody td').slice(1,3).map(x=>x.textContent),['z0399','2']);
 e.f.mensagem='Finalizado: z2845 criado. O pedido passa para Resolvido.';
 e.ir().click();await settle();
 assert.deepEqual(e.posts('m7')[0].body,{armazem:'.pi',campos:{}});
 assert.equal(e.notice(),'Finalizado: z2845 criado. O pedido passa para Resolvido.');
});

test('Conferência no ar 14/12: the chamado (parte C) in error on Finalizar — the window closes (the z and the piece are saved) and the message with the C phrase shows in red',async()=>{
 const FALHOU='O chamado da devolução não foi aberto/refeito agora (erro no sistema). As peças foram gravadas; abra o chamado pela aba Chamados.';
 const e=await setup({prepara:f=>{f.chamado={chamado_id:null,texto:FALHOU,valor:30,acao:'erro',enviado:false};f.mensagem=`${MSG_OK} ${FALHOU}`;}});await e.entrar();
 await e.abrir('m1');await e.change(e.arm('.sp'),true);
 e.ir().click();await settle();
 assert.equal(e.janela(),null);
 assert.equal(e.notice(),`${MSG_OK} ${FALHOU}`);
 assert.ok(e.d.getElementById('notice').classList.contains('error'));
 assert.equal(e.texto('m1','Finalizado'),'10/12/2026');
});

test('M-838: the z asks the missing fields (list as single-choice caixinhas, text as field) under "Para criar o z2845, falta preencher:"; Finalizar only with the armazém and all answered; 422 faltam_campos shows the message and the new field, keeping the answers',async()=>{
 const e=await setup();await e.entrar();
 await e.abrir('m3');
 assert.equal(e.q('[data-pm-fin-faltam] .pm-fin-nota').textContent,'Para criar o z2845, falta preencher:');
 assert.equal(e.ir().disabled,true);
 await e.change(e.arm('.cd'),true);
 assert.equal(e.ir().disabled,true,'faltam os campos');
 await e.change(e.q('[data-pm-fin-opcao="cor"][value="cor-1"]'),true);
 assert.equal(e.ir().disabled,true);
 await e.type(e.q('[data-pm-fin-campo="ncm"]'),'4202.12.20');
 assert.equal(e.ir().disabled,false);
 // O DaVinci pede mais um campo: a mensagem e o campo novo, com as respostas de antes.
 e.f.previas.m3.z.faltam.push({campo:'categoria',rotulo:'Categoria',tipo:'texto',opcoes:[]});
 e.ir().click();await settle();
 assert.equal(e.erro(),'Falta preencher: Categoria.');
 assert.deepEqual(e.qa('[data-pm-fin-campo]').map(x=>[x.dataset.pmFinCampo,x.value]),[['ncm','4202.12.20'],['categoria','']]);
 assert.equal(e.q('[data-pm-fin-opcao="cor"][value="cor-1"]').checked,true);
 assert.equal(e.ir().disabled,true);
 await e.type(e.q('[data-pm-fin-campo="categoria"]'),'Malas');
 e.ir().click();await settle();
 assert.deepEqual(e.posts('m3').at(-1).body,{armazem:'.cd',campos:{cor:'cor-1',ncm:'4202.12.20',categoria:'Malas'}});
 assert.equal(e.janela(),null);
});

test('M-838: the z or the entrada did not finish — the window stays, read again, with the server message, the reason and "Tentar de novo" (the same z, the armazém as text, nothing to choose); the cell shows the button with the "Tentar de novo" hint; Tentar de novo sends no armazém and finishes; reopening from the column also offers it',async()=>{
 const e=await setup();await e.entrar();
 await e.abrir('m1');e.f.falharEntrada=true;
 e.ir().click();await settle();
 assert.ok(e.janela(),'a janela fica');
 assert.ok(!e.erro(),'o motivo fica só no aviso amarelo, sem repetir em vermelho');
 assert.equal(e.q('[data-pm-fin-repetir]').textContent,'O Estoque do DaVinci não respondeu. Use Tentar de novo: o mesmo z2845, nada é criado duas vezes.');
 assert.equal(e.qa('[data-pm-fin-arm]').length,0,'o armazém não muda');
 assert.equal(e.q('[data-pm-fin-armazem]').textContent,'pi');
 assert.deepEqual([e.ir().textContent,e.ir().disabled],['Tentar de novo',false]);
 assert.ok(semBlingNemDevolucao(e));
 assert.deepEqual([e.botao('m1').getAttribute('title'),e.cell('m1','Finalizado').getAttribute('title')],[DICA_TENTAR,PENDENTE]);
 // Fechar e abrir pela coluna: o Tentar de novo de novo.
 e.q('[data-pm-fin-cancelar]').click();await settle();
 await e.abrir('m1');
 assert.deepEqual([e.ir().textContent,e.ir().disabled],['Tentar de novo',false]);
 e.f.falharEntrada=false;
 e.ir().click();await settle();
 assert.deepEqual(e.posts('m1').at(-1).body,{armazem:null,campos:{}});
 assert.equal(e.janela(),null);assert.equal(e.notice(),MSG_OK);
 assert.deepEqual([e.texto('m1','Finalizado'),e.botao('m1')],['10/12/2026',null]);
});

test('M-838: sending — "Finalizando…", a 2nd click does not send again, Esc/×/Cancelar/backdrop do not close while sending; no answer keeps the window with the message and the retry goes with the SAME Idempotency-Key; another window, another key',async()=>{
 const e=await setup();await e.entrar();
 await e.abrir('m1');
 const caminho=`${ROTA}/m1/finalizar`;
 e.f.hold(caminho);
 e.ir().click();await settle(3);e.ir().click();await settle(3);
 assert.equal(e.posts('m1').length,1,'um envio só');
 assert.deepEqual([e.ir().textContent,e.ir().disabled,e.janela().dataset.busy],['Finalizando…',true,'1']);
 assert.equal(e.q('[data-pm-fin-cancelar]').disabled,true);assert.equal(e.q('[data-pm-fin-fechar]').disabled,true);
 assert.ok(e.qa('[data-pm-fin-arm]').every(c=>c.disabled),'nada muda durante o envio');
 const esc=new e.w.KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true});e.janela().dispatchEvent(esc);await settle(3);
 assert.ok(e.janela(),'Esc travado');
 e.q('[data-pm-fin-fechar]').click();e.fundo();await settle(3);
 assert.ok(e.janela(),'× e fundo travados');
 e.f.release(caminho);await settle();
 assert.equal(e.janela(),null);assert.equal(e.posts('m1').length,1);
 const r=await setup();await r.entrar();
 await r.abrir('m1');
 r.f.finalizarResp=[503,{}];
 r.ir().click();await settle();
 assert.equal(r.erro(),SEM_RESPOSTA);assert.ok(r.janela());
 r.f.finalizarResp=({id,body})=>finalizarM838(r.f,id,body);
 r.ir().click();await settle();
 const [um,dois]=r.posts('m1');
 assert.equal(dois.headers['Idempotency-Key'],um.headers['Idempotency-Key'],'a mesma chave no reenvio');
 assert.equal(r.janela(),null);
 const n=await setup();await n.entrar();
 await n.abrir('m1');n.f.finalizarResp=()=>{throw new Error('rede');};
 n.ir().click();await settle();
 assert.equal(n.erro(),SEM_RESPOSTA);
 n.q('[data-pm-fin-cancelar]').click();await settle();
 n.f.finalizarResp=({id,body})=>finalizarM838(n.f,id,body);
 await n.abrir('m1');n.ir().click();await settle();
 const [a,b]=n.posts('m1');
 assert.notEqual(b.headers['Idempotency-Key'],a.headers['Idempotency-Key'],'janela nova, chave nova');
});

test('M-838: refusals show the server message in the window (tela_velha, armazem_invalido; ja_finalizado reads the list again); the z the Estoque could not build now shows the reason and keeps Finalizar off; estoque_lido=false offers "Tentar de novo"; the preview that fails shows the message and "Tentar de novo"; an already finalized entry shows the summary without Finalizar',async()=>{
 const e=await setup();await e.entrar();
 await e.abrir('m1');
 e.f.finalizarResp=[409,{detail:{code:'tela_velha',message:'A janela do Finalizar mudou: atualize a página (F5) e finalize de novo. Nada foi gravado.'}}];
 e.ir().click();await settle();
 assert.equal(e.erro(),'A janela do Finalizar mudou: atualize a página (F5) e finalize de novo. Nada foi gravado.');
 e.f.finalizarResp=[422,{detail:{code:'armazem_celular',message:'Celular não vai para os armazéns cd e dv: escolha outro.'}}];
 e.ir().click();await settle();
 assert.equal(e.erro(),'Celular não vai para os armazéns cd e dv: escolha outro.');
 const leituras=e.calls(ROTA,'GET').length;
 e.f.finalizarResp=[409,{detail:{code:'ja_finalizado',message:'Este lançamento já foi finalizado em 10/12/2026.'}}];
 e.ir().click();await settle();
 assert.equal(e.erro(),'Este lançamento já foi finalizado em 10/12/2026.');
 assert.equal(e.calls(ROTA,'GET').length,leituras+1,'a lista é lida de novo');
 e.q('[data-pm-fin-fechar]').click();await settle();
 // O z que o Estoque não montou agora: o motivo; o Finalizar fica desligado.
 await e.abrir('m6');
 assert.equal(e.q('[data-pm-fin-z-erro]').textContent,'O Estoque do DaVinci não respondeu agora: tente de novo em instantes.');
 assert.equal(e.ir().disabled,true);
 e.q('[data-pm-fin-fechar]').click();await settle();
 // Sem a leitura do Estoque: o aviso com o Tentar de novo; ler de novo liga.
 const s=await setup({prepara:x=>{x.previas.m1.estoque_lido=false;}});await s.entrar();
 await s.abrir('m1');
 assert.match(s.q('[data-pm-fin-estoque-fora]').textContent,/^Não foi possível ler o Estoque agora: tente de novo em instantes\./);
 assert.equal(s.ir().disabled,true);
 s.f.previas.m1.estoque_lido=true;
 s.q('[data-pm-fin-estoque-fora] [data-pm-fin-tentar]').click();await settle();
 assert.equal(s.q('[data-pm-fin-estoque-fora]'),null);assert.equal(s.ir().disabled,false);
 // Revisão da M-838: o Tentar de novo (o MESMO z) não depende da leitura do Estoque inteiro: fica ligado e sem o aviso.
 const t=await setup({prepara:x=>{Object.assign(x.previas.m1,{estoque_lido:false,tentar_de_novo:true,armazem:'.pi',erro_entrada:'O Estoque do DaVinci não respondeu.'});}});await t.entrar();
 await t.abrir('m1');
 assert.equal(t.q('[data-pm-fin-estoque-fora]'),null);
 assert.deepEqual([t.ir().textContent,t.ir().disabled],['Tentar de novo',false]);
 // A prévia que falha: a mensagem e o Tentar de novo.
 const p=await setup();await p.entrar();
 p.f.previaResp=[503,{detail:{code:'erp_fora',message:'O Estoque do DaVinci não respondeu.'}}];
 await p.abrir('m1');
 assert.equal(p.erro(),'O Estoque do DaVinci não respondeu.');
 assert.ok(p.q('[data-pm-fin-tentar]'));assert.equal(p.ir().disabled,true);
 p.f.previaResp=null;p.q('[data-pm-fin-tentar]').click();await settle();
 assert.equal(p.erro(),'');assert.equal(p.ir().disabled,false);
 // Já finalizado (outra aba): o resumo, sem armazém para escolher, sem Finalizar.
 const f=await setup({prepara:x=>{x.previas.m1.finalizado={em:'2026-12-09',condicao:'Salvado',codigo:'z2845',armazem:'pi',resumo:'Resolvido em 09/12/2026. z2845 criado (Salvado) · entrada no armazém pi'};}});
 await f.entrar();await f.abrir('m1');
 assert.equal(f.q('[data-pm-fin-feito]').textContent,'Já finalizado em 09/12/2026: Resolvido em 09/12/2026. z2845 criado (Salvado) · entrada no armazém pi.');
 assert.equal(f.qa('[data-pm-fin-arm]').length,0);assert.equal(f.ir().disabled,true);
});
