import {describe,it,expect,vi} from 'vitest';
import {registerChat} from '../src/chat.js';

async function fixture(running=false, owned=true){
  const handlers=new Map<string,any>();
  const app={beginActivity:()=>()=>{},addHook:vi.fn(),post:(path:string,handler:any)=>handlers.set(path,handler),
    get:vi.fn(),delete:vi.fn()} as any;
  const command='12345678-1234-1234-1234-123456789abc';
  const prepared={id:'assistant',conversation_id:'conversation',context_id:'context',metadata:{clientRequestId:command,chatExecutionId:'existing'}};
  const query=vi.fn(async(sql:string,params:any[])=>{
    if(sql.includes('FROM conversations WHERE'))return {rows:owned?[{id:'conversation',context_id:'context'}]:[],rowCount:owned?1:0};
    if(sql.includes("m.metadata->>'chatExecutionId'=$2"))return {rows:owned?[prepared]:[],rowCount:owned?1:0};
    if(sql.includes("metadata->>'clientRequestId'"))return {rows:[{...prepared,metadata:{...prepared.metadata,clientRequestFingerprint:
      (await import('node:crypto')).createHash('sha256').update(JSON.stringify({text:'queued work',contextId:'context',workspaceMode:'chat',clientRequestId:command})).digest('hex')}}],rowCount:1};
    if(sql.includes("chatExecutionState'='running'"))return {rows:running?[{id:'running'}]:[],rowCount:running?1:0};
    return {rows:[],rowCount:1};
  });
  const db={query,connect:async()=>({query,release:()=>{}})} as any;
  const gateway={request:vi.fn(async(path:string,options:any)=>{
    expect(path).toBe('/ai/chat/inbox');
    return Response.json(options.body.action==='claim'?{items:[{command_id:command,text:'queued work',workspace:{workspaceId:'trusted'}}]}:
      {revision:1,held:false,items:[]});
  })} as any;
  await registerChat(app,db,gateway);
  const request={params:{contextId:'context'},localIdentity:{actorId:'owner',tenantId:null},body:{action:'resume',revision:1}};
  return {handler:handlers.get('/api/chat/inbox/:contextId'),cancel:handlers.get('/api/chat/executions/:id/cancel'),request,gateway,query};
}

describe('OScode gateway inbox admission',()=>{
  it('checks conversation ownership before accessing the inbox',async()=>{
    const f=await fixture(false,false);
    await expect(f.handler(f.request)).rejects.toMatchObject({statusCode:404});
    expect(f.gateway.request).not.toHaveBeenCalled();
  });
  it('does not pause the current queue on a late cancellation of an older execution',async()=>{
    const f=await fixture(true);
    const id='12345678-1234-1234-1234-123456789abc';
    await expect(f.cancel({...f.request,params:{id}})).resolves.toEqual({chatExecutionId:id,cancelled:false});
    expect(f.gateway.request).not.toHaveBeenCalled();
  });
  it('never starts a second execution while the conversation is running',async()=>{
    const f=await fixture(true);await f.handler(f.request);
    expect(f.gateway.request.mock.calls.map(([,options]:any)=>options.body.action)).not.toContain('claim');
  });
  it('reconciles preparation after a lost acknowledgement using the same command id',async()=>{
    const f=await fixture();await f.handler(f.request);
    const actions=f.gateway.request.mock.calls.map(([,options]:any)=>options.body);
    expect(actions).toContainEqual(expect.objectContaining({action:'ack',command_id:'12345678-1234-1234-1234-123456789abc'}));
    expect(f.gateway.request.mock.calls.every(([path]:any)=>path==='/ai/chat/inbox')).toBe(true);
  });
});
