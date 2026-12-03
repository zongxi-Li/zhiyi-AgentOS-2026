import {afterEach,beforeEach,describe,expect,it,vi} from 'vitest'
import {mount,flushPromises} from '@vue/test-utils'
import OScodeInbox from './OScodeInbox.vue'
const mocks=vi.hoisted(()=>({post:vi.fn()}))
vi.mock('@/utils/request',()=>({default:{post:mocks.post}}))
vi.mock('@/config/modelSettings',()=>({loadModelSettings:()=>({selectedModel:'test',thinkingMode:'disabled'})}))
let wrappers:ReturnType<typeof mount>[]=[]
const empty={revision:1,held:false,items:[],latestExecution:'first'}
beforeEach(()=>{mocks.post.mockReset();mocks.post.mockResolvedValue({data:empty})})
afterEach(()=>{wrappers.forEach(w=>w.unmount());wrappers=[]})
function render(){const wrapper=mount(OScodeInbox,{props:{contextId:'context',busy:true,draft:'requirement'}});wrappers.push(wrapper);return wrapper}
describe('OScode inbox',()=>{
  it('refreshes history when the first queued execution appears in an idle conversation',async()=>{
    const wrapper=render();await wrapper.setProps({busy:false});await flushPromises()
    expect(wrapper.emitted('executionChanged')).toBeTruthy()
  })
  it('routes guidance and queue separately and clears a draft only after confirmation',async()=>{
    const wrapper=render();await flushPromises()
    await wrapper.findAll('button').find(b=>b.text().includes('引导当前'))!.trigger('click');await flushPromises()
    const submitted=mocks.post.mock.calls.find(([,body])=>body.action==='submit')![1]
    expect(submitted).toMatchObject({delivery:'next-step',text:'requirement'})
    expect(submitted.settings).not.toHaveProperty('apiKey')
    expect(wrapper.emitted('accepted')).toEqual([['requirement']])
  })
  it('reuses command identity when submission acknowledgement is lost',async()=>{
    const wrapper=render();await flushPromises()
    mocks.post.mockImplementation(async(_url,body)=>{if(body.action==='submit')throw Error('connection lost');return {data:empty}})
    for(let i=0;i<2;i++){await wrapper.findAll('button').find(b=>b.text()==='排队发送')!.trigger('click');await flushPromises()}
    const submitted=mocks.post.mock.calls.filter(([,body])=>body.action==='submit')
    expect(submitted).toHaveLength(2);expect(submitted[0][1].command_id).toBe(submitted[1][1].command_id)
    expect(wrapper.emitted('accepted')).toBeUndefined()
    expect(wrapper.text()).toContain('操作未确认')
  })
  it('does not restore withdrawn text into a different conversation',async()=>{
    const item={command_id:'queued',text:'old draft',delivery:'next-turn',state:'queued'}
    mocks.post.mockResolvedValue({data:{...empty,items:[item]}})
    const wrapper=render();await wrapper.setProps({draft:''});await flushPromises()
    let settle!:(value:any)=>void
    mocks.post.mockImplementation((_url,body)=>body.action==='remove'?new Promise(resolve=>{settle=resolve}):Promise.resolve({data:empty}))
    await wrapper.findAll('button').find(b=>b.text()==='撤回编辑')!.trigger('click')
    await wrapper.setProps({contextId:'other'});settle({data:empty});await flushPromises()
    expect(wrapper.emitted('edit')).toBeUndefined()
  })
})
