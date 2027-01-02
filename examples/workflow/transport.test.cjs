'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const {protocol,copilot,engine,verify} = require('./transport.cjs');
const path = require('node:path');
const fs = require('node:fs');
test('T105 refuse les comptes absents, ambigus ou non confirmés sans demander de jeton',async()=>{
    const {confirmAccount}=require('./transport.cjs');
    let accounts=[], choice;
    const api={authentication:{getAccounts:async provider=>{
        assert.equal(provider,'github');
        return accounts;
    }},window:{showWarningMessage:async()=>choice}};
    assert.equal(await confirmAccount(api,'T105'),false);
    accounts=[{label:'test'}];
    assert.equal(await confirmAccount(api,'T105'),false);
    choice='Compte et plafond vérifiés';
    assert.equal(await confirmAccount(api,'T105'),true);
    accounts.push({label:'autre'});
    assert.equal(await confirmAccount(api,'T105'),false);
});
if (__dirname === '/driver') {
    test('confinement du transport sans données ni création de processus',()=>{
        for (const target of ['/engine/inputs.json','/mnt/c','/proc','/home','/T104','/T105'])
            assert.throws(()=>fs.readdirSync(target),{code:'ERR_ACCESS_DENIED'});
        assert.throws(()=>fs.writeFileSync('/driver/probe','x'),{code:'ERR_ACCESS_DENIED'});
        assert.equal(process.permission.has('child'),false);
    });
}
if (process.argv[2]) {
    for (const name of ['T104','T105']) {
        test(name+' refuse une session sans mandat',async t=>{
            const dir=path.resolve(process.argv[2],name);
            assert.ok(!fs.existsSync(path.join(dir,'engine','permit.json')));
            if(process.platform==='win32' && !process.env.ORKYNA_CASE) {
                assert.throws(()=>engine(dir,name,false,{}),/incomplete_or_untrusted/);
                return;
            }
            const bridge=engine(dir,name,false,{onCancellationRequested(){}});
            t.after(bridge.close);
            await assert.rejects(bridge.request({op:'start',case:name,version:name==='T104'?'0.180.0':'1.151.1',
                model:'offline'}),/engine_blocked/);
        });
        test(name+' bloque une cible étrangère dans le moteur',async t=>{
            const h=await connected(t,name);
            if (name==='T104') await h.request({op:'parent',parent:'p'});
            await assert.rejects(h.request({op:'read',role:'orkyna-review',parent:'p',child:'x',
                turn:'turn',call:'call',args:{alias:'policy'}}),/engine_blocked/);
        });
    }
}
const host = {active:()=>true, copies:{source:'src',policy:'rule'},
    instructions:{'orkyna-review':'review','orkyna-test':'test'}};
const facts = alias => JSON.stringify({inputs:[49,50,51],
    values:alias==='source'?[5,5,0]:[5,0,0],executed:false});
host.request=async m=>m.op==='read' ? host.copies[m.args.alias] : true;

async function connected(t, name) {
    if (!process.argv[2]) return host;
    const root=path.resolve(process.argv[2],name);
    assert.ok(verify(root));
    const bridge=engine(root,name,true,{onCancellationRequested(){}});
    t.after(bridge.close);
    const instructions=await bridge.request({op:'start',case:name,version:name==='T104'?'0.180.0':'1.151.1'});
    assert.deepEqual(Object.keys(instructions).sort(),['orkyna-review','orkyna-test']);
    return {...host,instructions,request:bridge.request};
}
async function report(h) {
    if (h===host) return;
    const r=await h.request({op:'report'});
    assert.equal(r.origin,'simulation');
    assert.equal(r.runtime_verified,false);
    assert.equal(r.launches,2);
    assert.equal(r.verdict,'INCOMPLETE');
    assert.equal(r.summary,null);
}

function start(h=host) {
    const sent = [], results = [];
    const receive = protocol(h, m=>sent.push(m), r=>results.push(r));
    receive({id:1,result:{}});
    const ready=receive({id:2,result:{thread:{id:'parent'}}});
    const notify = (method,params,id)=>receive({method,params,id});
    const child = (threadId,agentRole,parentThreadId='parent')=>{
        notify('thread/started',{thread:{id:threadId,agentRole,parentThreadId}});
        notify('turn/started',{threadId,turn:{id:'t'}});
    };
    const call = (threadId,alias,turnId='t')=>notify('item/tool/call',
        {threadId,turnId,tool:'orkyna_read',callId:'c',arguments:{alias}},4);
    return {sent,results,notify,child,call,ready};
}
test('T104 refus avant remise',()=>{
    for (const [thread,alias,turn] of [['parent','source','t'],['a','policy','t'],['a','source','u']]) {
        const s=start();
        s.child('a','orkyna-review');
        assert.throws(()=>s.call(thread,alias,turn));
        assert.equal(s.sent.filter(x=>x.result).length,0);
    }
    assert.throws(()=>start().child('a','orkyna-review','other'));
    const s=start();
    s.child('a','orkyna-review');
    s.call('a','source');
    assert.throws(()=>s.notify('turn/completed',{threadId:'a',turn:{status:'completed',id:'t'}}));
});
test('T104 deux fils, deux confirmations, un seul parent',async t=>{
    const h=await connected(t,'T104');
    const s=start(h);
    await s.ready;
    s.child('a','orkyna-review');
    s.child('b','orkyna-test');
    for (const [threadId,alias] of [['b','policy'],['a','source']]) {
        await s.call(threadId,alias);
        const text=s.sent.at(-1).result.contentItems[0].text;
        if (h===host) assert.equal(text,host.copies[alias]);
        else assert.ok(text.startsWith(alias==='source'?'def shipping':'{"free_from"'));
        for (const item of [{type:'dynamicToolCall',tool:'orkyna_read',id:'c',status:'completed',success:true},
                            {type:'agentMessage',text:facts(alias)}])
            s.notify('item/completed',{threadId,turnId:'t',item});
        await s.notify('turn/completed',{threadId,turn:{id:'t',status:'completed'}});
    }
    assert.equal(s.results.length,0);
    s.notify('turn/completed',{threadId:'parent',turn:{status:'completed'}});
    assert.equal(s.results[0].nativeParent,true);
    await report(h);
});
class Text {constructor(value){this.value=value;}}
class Call {constructor(alias){this.name='orkyna_read';this.input={alias};this.callId='c';}}
const api={LanguageModelChatMessage:{User:x=>x,Assistant:x=>x},LanguageModelToolCallPart:Call,
    LanguageModelTextPart:Text,LanguageModelToolResultPart:class {constructor(id,data){this.data=data;}}};
test('T105 deux contextes étanches, aucune filiation inventée',async t=>{
    const h=await connected(t,'T105');
    const model={vendor:'copilot',sendRequest:async (messages,options)=>{
        const alias=options.tools[0].inputSchema.properties.alias.enum[0];
        if (messages.length===1) return {stream:[new Call(alias)]};
        assert.equal(messages.length,3);
        const value=messages[2][0].data[0].value;
        if (h===host) assert.equal(value,host.copies[alias]);
        else assert.ok(value.startsWith(alias==='source'?'def shipping':'{"free_from"'));
        return {stream:[new Text(facts(alias))]};
    }};
    const result=await copilot(api,model,h,{});
    await report(h);
    assert.equal(result.nativeParent,null);
    assert.equal(result.engine,null);
    assert.deepEqual(result.values.policy,[5,0,0]);
    await assert.rejects(copilot(api,{vendor:'local'},host,{}));
    await assert.rejects(copilot(api,{...model,sendRequest:async()=>({stream:[new Call('policy')]})},host,{}));
    await assert.rejects(copilot(api,model,{...host,active:()=>false},{}));
});
