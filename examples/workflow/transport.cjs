'use strict';
// Aucune activation au chargement du module. Les textes restent chez l'hôte.
const {spawn} = require('node:child_process');
const readline = require('node:readline');
const path = require('node:path');
const fs = require('node:fs');
const {createHash} = require('node:crypto');
const roles = new Map([['orkyna-review', 'source'], ['orkyna-test', 'policy']]);

function check(ok) {
    if (!ok) throw new Error('incomplete_or_untrusted');
}
function answer(raw) {
    const data = JSON.parse(raw);
    check(Object.keys(data).sort().join() === 'executed,inputs,values' &&
        JSON.stringify(data.inputs) === '[49,50,51]' && data.executed === false &&
        Array.isArray(data.values) && data.values.length === 3 && data.values.every(Number.isSafeInteger));
    return data.values;
}
function read(host, role, args, identity) {
    const alias = roles.get(role);
    check(alias && args && Object.keys(args).length === 1 && args.alias === alias && host.active());
    return host.request({op:'read',role,args,...identity});
}
function windowsBroker(root,token) {
    const home = path.join(root,'home');
    const requests = fs.openSync(path.join(home,'requests.bin'),'r+');
    const responses = fs.openSync(path.join(home,'responses.bin'),'r');
    let index=0, closed=false, pending=Promise.resolve();
    function close(){
        if (!closed) {
            closed=true;
            fs.closeSync(requests);
            fs.closeSync(responses);
        }
    }
    token.onCancellationRequested(close);
    async function exchange(message){
        const body=Buffer.from(JSON.stringify(message));
        check(!closed && body.length<=32767 && index<16);
        const pos=index++ * 65536;
        check(fs.writeSync(requests,body,0,body.length,pos+9)===body.length);
        const header=Buffer.from(String(body.length).padStart(8,'0')+'\n');
        check(fs.writeSync(requests,header,0,9,pos)===9);
        const start=Date.now();
        while(!closed && Date.now()-start<30000){
            if(fs.readSync(responses,header,0,9,pos)===9 && header[8]===10){
                const size=Number(header.toString());
                check(Number.isInteger(size) && size>0 && size<=65527);
                const result=Buffer.alloc(size);
                check(fs.readSync(responses,result,0,size,pos+9)===size);
                const data=JSON.parse(result.toString());
                check(Object.hasOwn(data,'ok'));
                return data.ok;
            }
            await new Promise(resolve=>setTimeout(resolve,20));
        }
        throw new Error('engine_blocked');
    }
    return {request:message=>pending=pending.then(()=>exchange(message)),close};
}
function engine(root, name, probe, token) {
    const windows = process.platform === 'win32';
    if (windows && process.env.ORKYNA_CASE===name) return windowsBroker(root,token);
    check(!windows || probe);
    const args = ['./isolate.sh',name,probe ? '--probe' : '--serve'];
    const child = spawn(windows ? path.join(process.env.SystemRoot,'System32','wsl.exe') : '/bin/bash',
        windows ? ['-d','Ubuntu','--cd',root,'--exec','/usr/bin/env','-i','PATH=/usr/bin:/usr/sbin',
                   '/bin/bash',...args] : args,
        {cwd:root,windowsHide:true,stdio:['pipe','pipe','ignore']});
    const waiting = [];
    let ended = false;
    function close() {
        if (ended) return;
        ended = true;
        child.stdin.end();
        for (const entry of waiting.splice(0)) entry.reject(new Error('engine_blocked'));
    }
    token.onCancellationRequested(close);
    for (const stream of [child,child.stdin,child.stdout]) stream.on('error',close);
    child.on('close',close);
    readline.createInterface({input:child.stdout}).on('line',line=>{
        try {
            const result = JSON.parse(line);
            check(waiting.length && Object.hasOwn(result,'ok'));
            waiting.shift().resolve(result.ok);
        } catch { close(); }
    });
    const request = msg=>new Promise((resolve,reject)=>{
        check(!ended && !token.isCancellationRequested);
        waiting.push({resolve,reject});
        child.stdin.write(JSON.stringify(msg)+'\n');
    });
    return {request,close};
}
function verify(root) {
    const inventory = JSON.parse(fs.readFileSync(path.join(root,'inventaire.json'),'utf8'));
    const staged = process.platform==='win32' && Boolean(process.env.ORKYNA_CASE);
    const names = Object.keys(inventory).filter(n=>/^(workspace|extension)\//.test(n) ||
        (!staged && (n.startsWith('engine/') || n==='isolate.sh')));
    check(names.length === (staged ? 5 : 12));
    for (const name of names) {
        check(!name.includes('..') && !name.includes('\\'));
        const file = path.join(root,name);
        const stat = fs.lstatSync(file);
        check(stat.isFile() && stat.nlink === 1 && path.relative(fs.realpathSync.native(file),file) === '' &&
            createHash('sha256').update(fs.readFileSync(file)).digest('hex') === inventory[name]);
    }
    for (const relative of ['extension','workspace']) {
        const walk = folder => {
            for (const entry of fs.readdirSync(path.join(root,folder),{withFileTypes:true})) {
                const name = folder+'/'+entry.name;
                check(!entry.isSymbolicLink());
                if (entry.isDirectory()) walk(name);
                else check(names.includes(name));
            }
        };
        walk(relative);
    }
    return true;
}

// Les deux contextes sont créés par l'extension. Aucune filiation native déduite.
async function copilot(v, model, host, token) {
    check(model.vendor === 'copilot');
    const values = {};
    for (const [role, alias] of roles) {
        const messages = [v.LanguageModelChatMessage.User(host.instructions[role] +
            '\nUtilise orkyna_read une fois puis retourne uniquement le JSON demandé.')];
        const tool = {name:'orkyna_read', description:'Lecture de la cible autorisée',
            inputSchema:{type:'object', properties:{alias:{type:'string',enum:[alias]}},
                         required:['alias'],additionalProperties:false}};
        check(host.active());
        const first = await model.sendRequest(messages, {tools:[tool]}, token);
        let call;
        for await (const part of first.stream) {
            if (part instanceof v.LanguageModelToolCallPart) {
                check(!call && part.name === tool.name && part.callId);
                call = part;
            }
        }
        check(call);
        const text = await read(host, role, call.input, {call:call.callId});
        messages.push(v.LanguageModelChatMessage.Assistant([call]),
            v.LanguageModelChatMessage.User([new v.LanguageModelToolResultPart(
                call.callId, [new v.LanguageModelTextPart(text)])]));
        check(host.active());
        const last = await model.sendRequest(messages, {tools:[tool]}, token);
        let raw = '';
        for await (const part of last.stream) {
            check(!(part instanceof v.LanguageModelToolCallPart));
            if (part instanceof v.LanguageModelTextPart) raw += part.value;
            check(raw.length <= 4096);
        }
        values[alias] = answer(raw);
        await host.request({op:'finish',role,call:call.callId,answer:JSON.parse(raw)});
    }
    return {provider:'copilot', engine:null, delegation:'extension', nativeParent:null,
            coverage:'partial', simultaneous:false, values};
}

function protocol(host, send, done) {
    let parent, next = 2;
    const children = new Map(), claimed = new Set(), values = {};
    return msg => {
        check(host.active());
        const {id, method, params:p} = msg;
        if (!method) {
            check(!msg.error && msg.result);
            if (id === 1) {
                send({method:'initialized',params:{}});
                send({id:2,method:'thread/start',params:{cwd:host.cwd, ephemeral:true,
                    model:host.model, sandbox:'read-only', approvalPolicy:'never',
                    dynamicTools:[host.tool]}});
            } else if (id === 2) {
                check(!parent && msg.result.thread?.id);
                parent = msg.result.thread.id;
                return host.request({op:'parent',parent}).then(()=>send({id:++next,method:'turn/start',
                    params:{threadId:parent,input:[{type:'text',text:host.prompt +
                        [...roles.keys()].map(role=>'\n'+role+' · '+host.instructions[role]).join('') +
                        '\nChaque enfant utilise orkyna_read une fois et retourne uniquement son JSON.'}]}}));
            }
            return;
        }
        if (method === 'thread/started') {
            const t = p.thread, source = t.source?.subAgent?.thread_spawn;
            const role = t.agentRole ?? source?.agent_role;
            if (!role && !t.parentThreadId && !source) return;
            check(parent && t.id && t.id !== parent && !children.has(t.id) &&
                (t.parentThreadId ?? source?.parent_thread_id) === parent &&
                (!source || (source.parent_thread_id === parent &&
                    (!source.agent_role || source.agent_role === role))) &&
                roles.has(role) && !claimed.has(role));
            claimed.add(role);
            children.set(t.id,{role});
            return;
        }
        const c = children.get(p?.threadId);
        if (method === 'turn/started' && c) {
            check(!c.turn && p.turn.id);
            c.turn = p.turn.id;
        } else if (method === 'item/tool/call') {
            check(id != null && c?.turn && c.turn === p.turnId && !c.call && p.callId &&
                p.tool === 'orkyna_read' && !p.namespace && !c.closed);
            c.call = p.callId;
            return read(host,c.role,p.arguments,{parent,child:p.threadId,turn:p.turnId,call:p.callId})
                .then(text=>send({id,result:{success:true,contentItems:[{type:'inputText',text}]}}));
        } else if (id != null) {
            throw new Error('unexpected_request');
        } else if (method === 'item/completed' && c) {
            check(!c.closed && c.turn && c.turn === p.turnId);
            const item = p.item;
            if (item.type === 'dynamicToolCall') {
                check(c.call && c.call === item.id && item.tool === 'orkyna_read' &&
                    item.status === 'completed' && item.success === true && !c.confirmed);
                c.confirmed = true;
            } else if (item.type === 'agentMessage' && item.phase !== 'commentary') {
                check(c.confirmed && !c.result);
                c.result = answer(item.text);
                c.answer = JSON.parse(item.text);
            } else check(['reasoning','agentMessage','plan'].includes(item.type));
        } else if (method === 'turn/completed' && c) {
            check(!c.closed && c.turn === p.turn.id && p.turn.status === 'completed' && c.confirmed && c.result);
            c.closed = true;
            values[roles.get(c.role)] = c.result;
            return host.request({op:'finish',role:c.role,child:p.threadId,turn:c.turn,call:c.call,
                                 success:c.confirmed,answer:c.answer});
        } else if (method === 'turn/completed' && p.threadId === parent) {
            check(p.turn.status === 'completed' && values.source && values.policy);
            done({provider:'codex', nativeParent:true, coverage:'partial', simultaneous:null, values});
        }
    };
}

async function codexRelay(host, probe=false) {
    const input=fs.openSync(path.join(host.home,'codex.in'),'r+');
    const output=fs.openSync(path.join(host.home,'codex.out'),'r');
    const decoder=new (require('node:string_decoder').StringDecoder)('utf8');
    const chunk=Buffer.alloc(65536);
    let tail='', received=0, version=false, result;
    const send=msg=>fs.writeSync(input,JSON.stringify(msg)+'\n');
    const receive=protocol({...host,cwd:path.resolve(host.home,'..','..','cli','workspace')},send,r=>{result=r;});
    const started=Date.now();
    try {
        fs.writeSync(input,'START\n');
        while(host.active() && Date.now()-started<120000) {
            const count=fs.readSync(output,chunk,0,chunk.length,received);
            if (!count) {
                await new Promise(resolve=>setTimeout(resolve,25));
                continue;
            }
            received+=count;
            check(received<=16777216);
            const lines=(tail+decoder.write(chunk.subarray(0,count))).split('\n');
            tail=lines.pop();
            for(const line of lines) {
                if (!version) {
                    check(line.trim()==='codex-cli 0.180.0');
                    version=true;
                    if(probe) return;
                    send({id:1,method:'initialize',params:{clientInfo:{name:'orkyna_j16',version:'1.0.0'},
                        capabilities:{experimentalApi:true}}});
                } else {
                    await receive(JSON.parse(line));
                    if(result) return result;
                }
            }
        }
        throw new Error('codex_incomplete');
    } finally {
        fs.writeSync(input,Buffer.from([0]));
        fs.closeSync(input);
        fs.closeSync(output);
    }
}



async function confirmAccount(v, name) {
    let account = 'ChatGPT · compte de test connecté par code appareil';
    if (name === 'T105') {
        const accounts = await v.authentication.getAccounts('github');
        if (accounts.length !== 1) {
            v.window.showWarningMessage('Dans Comptes, connectez uniquement le compte GitHub de test autorisé pour Copilot, puis relancez la commande.');
            return false;
        }
        account = 'GitHub · ' + accounts[0].label;
    }
    return await v.window.showWarningMessage(account +
        ' — Confirmez le compte facturé, le quota inclus et le blocage de tout dépassement payant.',
        {modal:true}, 'Compte et plafond vérifiés') === 'Compte et plafond vérifiés';
}

function activate(context) {
    const v = require('vscode');
    const base = context.extensionPath;
    const host = JSON.parse(fs.readFileSync(path.join(base,'host.json'),'utf8'));
    const cwd = path.join(path.dirname(base),'workspace');
    let used = false;
    context.subscriptions.push(v.commands.registerCommand('orkyna.'+host.case, async () => {
        const active = () => v.workspace.isTrusted && !v.env.remoteName &&
            v.workspace.workspaceFolders?.length === 1 &&
            path.relative(cwd,v.workspace.workspaceFolders[0].uri.fsPath) === '' && verify(path.dirname(base));
        if (used || !active()) return v.window.showErrorMessage('Atelier indisponible ou déjà utilisé.');
        const useCodex = host.case === 'T104';
        if (process.platform !== 'win32' || process.env.ORKYNA_CASE !== host.case) return;
        if (!await confirmAccount(v,host.case)) return;
        const model = await v.window.showInputBox({prompt:'Identifiant exact du modèle autorisé'});
        if (!model) return;
        const ok = await v.window.showWarningMessage(host.case+' · '+model+
            ' · Confirmer autorisation, isolation, mandats et plafond de coût externe. Appels réels facturables.',
            {modal:true},'Exécuter');
        if (!ok || used || !active()) return;
        used = true;
        await v.window.withProgress({location:v.ProgressLocation.Notification,title:host.case,cancellable:true},
            async (_,cancel) => {
                const source = new v.CancellationTokenSource();
                const sub = cancel.onCancellationRequested(()=>source.cancel());
                const timer = setTimeout(()=>source.cancel(),120000);
                const run = {...host, cwd, model, home:path.join(path.dirname(base),'home'),
                    active:()=>active() && !source.token.isCancellationRequested};
                const bridge = engine(path.dirname(base),host.case,false,source.token);
                try {
                    run.request = bridge.request;
                    run.instructions = await bridge.request({op:'start', case:host.case, model,
                        version:useCodex ? '0.180.0' : v.version});
                    let result;
                    if (useCodex) result = await codexRelay(run);
                    else {
                        const matches = await v.lm.selectChatModels({vendor:'copilot',id:model});
                        check(matches.length === 1);
                        result = await copilot(v,matches[0],run,source.token);
                    }
                    check(run.active());
                    const report = await bridge.request({op:'report'});
                    v.window.showInformationMessage('Orkyna · '+report.verdict+' · '+JSON.stringify({
                        launches:report.launches,summary:report.summary,provider:result.provider,
                        nativeParent:result.nativeParent,runtimeVerified:report.runtime_verified
                    }),{modal:true});
                } catch {
                    v.window.showErrorMessage('Recette incomplète. Vérifier les arrêts et le retrait dans l’atelier.');
                } finally {bridge.close(); clearTimeout(timer); sub.dispose(); source.dispose();}
            });
    }));
}
module.exports = {activate,protocol,copilot,verify,engine,codexRelay,confirmAccount};
