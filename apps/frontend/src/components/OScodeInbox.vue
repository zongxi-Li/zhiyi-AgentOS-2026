<template>
  <section v-if="contextId" class="oscode-inbox" aria-label="任务引导与消息队列">
    <div v-if="busy" class="inbox-actions">
      <button type="button" :disabled="pending || !draft.trim()" @click="submit('next-step')">引导当前任务 <kbd>Enter</kbd></button>
      <button type="button" :disabled="pending || !draft.trim()" @click="submit('next-turn')">排队发送</button>
      <span>补充要求会在下一次模型调用前生效</span>
    </div>
    <div v-if="snapshot.items.length || snapshot.held" class="inbox-queue">
      <div class="inbox-heading"><strong>{{ snapshot.held ? '队列已暂停' : '待处理输入' }}</strong><span>{{ snapshot.items.length }} 条</span>
        <button v-if="snapshot.held" type="button" :disabled="pending" @click="mutate({action:'resume',revision:snapshot.revision})">继续队列</button>
        <button v-else type="button" :disabled="pending" @click="mutate({action:'hold',revision:snapshot.revision})">暂停</button>
      </div>
      <div v-for="item in snapshot.items" :key="item.command_id" class="inbox-row">
        <span class="inbox-status">{{ item.state === 'claimed' ? '正在投递' : item.delivery === 'next-step' ? '待引导' : '已排队' }}</span>
        <span class="inbox-text" :title="item.text">{{ item.text }}</span>
        <button type="button" :disabled="pending || item.state === 'claimed' || !!draft.trim()" @click="withdraw(item)">撤回编辑</button>
        <button type="button" :disabled="pending || item.state === 'claimed'" @click="mutate({action:'remove',command_id:item.command_id,revision:snapshot.revision})">删除</button>
      </div>
    </div>
    <div v-if="error" class="inbox-error" role="alert">{{ error }} <button type="button" @click="refresh">重试</button></div>
  </section>
</template>
<script setup lang="ts">
import {onMounted,onUnmounted,ref,watch} from 'vue'
import request from '@/utils/request'
import {loadModelSettings} from '@/config/modelSettings'
const props=defineProps<{contextId:string|null;busy:boolean;draft:string;approvalMode?:string}>()
const emit=defineEmits<{accepted:[text:string];edit:[text:string];executionChanged:[]}>()
type Item={command_id:string;text:string;state:string;delivery:string}
const snapshot=ref<{revision:number;held:boolean;items:Item[];execution?:string|null}>({revision:0,held:false,items:[]})
const pending=ref(false),error=ref('')
let submission: {key:string;payload:Record<string,unknown>}|null=null
let timer:ReturnType<typeof setTimeout>|undefined, alive=true, fetching=false, latest=''
async function operation(context:string,payload:Record<string,unknown>){
  return (await request.post(`/chat/inbox/${encodeURIComponent(context)}`,payload,{timeout:15000,silent:true})).data
}
function message(failure:any){
  const code=failure?.response?.data?.error || failure?.response?.data?.code || failure?.response?.data?.detail?.code
  return code==='INBOX_MODEL_NOT_SERVER_CONFIGURED'?'请先在服务端模型档案中配置该供应商，队列不会保存临时密钥。':code==='INBOX_EXECUTION_CHANGED'?'当前任务已变化，输入已保留，请确认后重发。':code==='INBOX_WORKSPACE_CHANGED'?'工作区已变化，请返回提交时的工作区后继续。':code==='INBOX_REVISION_STALE'?'队列已变化，已刷新，请重试。':code==='INBOX_NO_ACTIVE_EXECUTION'?'当前执行尚未就绪或已结束，请使用排队发送。':'队列操作未确认，请重试。'
}
async function refresh(){
  const context=props.contextId
  if(!context || fetching) return
  fetching=true
  try{
    const result=await operation(context,{action:'list'})
    if(!alive || props.contextId!==context)return
    snapshot.value=result;error.value=''
    if(result.latestExecution && result.latestExecution!==latest && (!props.busy || !latest)){
      latest=result.latestExecution
      if(!props.busy)emit('executionChanged')
    }
  }catch(failure){if(alive && props.contextId===context)error.value=message(failure)}
  finally{fetching=false}
}
async function mutate(payload:Record<string,unknown>){
  const context=props.contextId
  if(!context || pending.value)return false
  pending.value=true
  try{
    const result=await operation(context,payload)
    if(!alive || props.contextId!==context)return false
    snapshot.value=result;error.value='';return true
  }catch(failure){if(props.contextId===context){const detail=message(failure);if(failure?.response?.data?.error==='INBOX_EXECUTION_CHANGED')submission=null;await refresh();error.value=detail}return false}
  finally{pending.value=false}
}
async function submit(delivery:'next-step'|'next-turn'){
  const text=props.draft.trim()
  if(!text)return
  const selected=loadModelSettings() as any
  const settings=Object.fromEntries(Object.entries({model:selected.selectedModel,baseUrl:selected.baseUrl,
    thinkingMode:selected.thinkingMode,reasoningEffort:selected.reasoningEffort,approvalMode:props.approvalMode}).filter(([,v])=>typeof v==='string'))
  const key=JSON.stringify([props.contextId,text,delivery,settings])
  if(submission?.key!==key)submission={key,payload:{action:'submit',command_id:crypto.randomUUID(),text,delivery,settings,...(delivery==='next-step'?{execution:snapshot.value.execution}: {})}}
  if(await mutate(submission.payload)){submission=null;emit('accepted',text)}
}
async function withdraw(item:Item){
  if(props.draft.trim())return
  if(await mutate({action:'remove',command_id:item.command_id,revision:snapshot.value.revision}))emit('edit',item.text)
}
watch(()=>props.contextId,()=>{latest='';snapshot.value={revision:0,held:false,items:[]};error.value='';void refresh()})
watch(()=>props.busy,()=>void refresh())
onMounted(()=>{const tick=async()=>{await refresh();if(alive)timer=setTimeout(tick,props.busy || snapshot.value.items.length?1500:5000)};void tick()})
onUnmounted(()=>{alive=false;clearTimeout(timer)})
defineExpose({submit})
</script>
<style scoped>
.oscode-inbox{margin:12px 4px;color:var(--text-secondary,#969cab);font-size:12px}
.inbox-actions,.inbox-heading,.inbox-row{display:flex;align-items:center;gap:12px}
.inbox-actions{flex-wrap:wrap}.inbox-actions>span{font-size:11px}
button{border:1px solid var(--border-color,#3a4050);background:transparent;color:inherit;border-radius:7px;padding:6px 10px;cursor:pointer}
button:hover:not(:disabled){background:var(--bg-hover,rgba(110,135,180,.12));color:var(--text-primary,#b2cafa)}button:disabled{opacity:.45;cursor:default}kbd{font-size:10px;margin-left:6px;opacity:.6}
.inbox-queue{margin-top:12px;padding:12px;border:1px solid var(--border-color,#3a4050);border-radius:10px}.inbox-heading{margin-bottom:8px}.inbox-heading>span{margin-right:auto}
.inbox-row{padding:8px 0}.inbox-text{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.inbox-status{font-size:11px;color:#739fe2}.inbox-row button{padding:3px 6px;flex-shrink:0}.inbox-error{margin-top:8px;color:#d99b6b}
</style>
