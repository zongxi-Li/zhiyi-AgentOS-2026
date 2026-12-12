# 知弈 AgentOS 当前架构图

> 视角：一次 ACG 请求从输入、规划、执行到输出与审计的真实主链。
> 原则：`ExecutionRuntime` 是唯一执行真源；Identity V2 只做身份一致性、投影与查询。
> 目录核对：2026-12-12。先看[五平面与实现对照](README.md)，部件、编排和适配器目录见 [AgentOS 结构说明](../../apps/agentOS/README.md)。
>
> Task / Step、AgentPool、资源调度、上下文、审查与局部修订的职责见 [ACG 器件协作合同](acg-component-coordination.md)。

```mermaid
flowchart TB
    U[用户]

    subgraph Product[产品接入层]
        FE[Vue 3 工作台<br/>apps/frontend]
        BE[Fastify Gateway<br/>apps/backend<br/>鉴权、用户与业务 API]
        PG[(PostgreSQL<br/>用户与产品业务数据)]
    end

    subgraph App[Python 应用与领域装配层]
        API[FastAPI<br/>apps/agent/app/main.py<br/>/ai/agentos/v2]
        COORD[RunExecutionCoordinator<br/>后台任务生命周期]
        WIRE[Composition Root<br/>apps/agent/app/execution/wiring.py]
        PACKS[应用 Pack<br/>apps/agent/packs/workspace]
        EXT[模型、工具、检索适配器<br/>LLM Gateway / Tool Runtime / RAG]
    end

    subgraph Kernel[WKN AgentOS 唯一执行内核 · agentOS/]
        RT[ExecutionRuntime 公开门面<br/>runtime/orchestration 应用用例]

        subgraph Plan[准备阶段]
            PLANNER[Planner<br/>意图与能力规划]
            BLUEPRINT[ACG Blueprint<br/>有类型节点与边]
            PACKAGE[ACGPackageCompiler<br/>编译包与绑定规格]
            COMPILER[ACGGraphCompiler<br/>校验包与构建执行图]
        end

        subgraph Execute[执行阶段]
            GRAPH[ACGExecutionGraph<br/>确定性推进、并行超步、条件控制]
            SCHED[Scheduler<br/>依赖判定与就绪集选择]
            RESOURCE[Resource<br/>健康过滤、评分、绑定与 Lease]
            NODE[ACGNodeRunner<br/>Context → Agent → Audit → Commit]
        end

        subgraph Govern[贯穿执行的治理能力]
            COMM[Communication Broker<br/>字段白名单、ContextPack、熵预算]
            MEM[Memory<br/>受控召回与写入]
            AUDIT[Audit / Review<br/>证据、策略、人工屏障]
            RECOVERY[Recovery<br/>Checkpoint、Failure、GraphPatch]
        end
    end

    subgraph Truth[持久化与查询]
        WSTORE[(Workflow Store<br/>Mission / Run / Step)]
        CSTORE[(Checkpoint Store)]
        VSTORE[(Execution Value Store<br/>正文与 outputRef)]
        MSTORE[(Memory Store)]
        PSTORE[(Provenance Store)]
        DSTORE[(Decision Store)]
        IDV2[(Identity V2<br/>Mission / TaskPlan / Blueprint / Run / Attempt<br/>查询投影，不执行节点)]
        REDIS[(Memurai / Redis 协议<br/>资源租约与 Provider 状态)]
    end

    U --> FE --> BE --> API
    BE --> PG
    API --> COORD --> RT
    WIRE -. 启动装配 .-> API
    WIRE -. 注册 .-> PACKS
    WIRE -. 注入 .-> EXT

    RT --> PLANNER --> BLUEPRINT --> PACKAGE --> COMPILER --> GRAPH
    GRAPH -->|查询就绪步骤| SCHED
    GRAPH -->|执行回调| READY[运行时就绪节点回调]
    READY -->|申请绑定| RESOURCE
    READY -->|绑定成功| NODE
    PACKS -. 提供能力 .-> PLANNER
    NODE --> EXT

    GRAPH <--> COMM
    NODE <--> COMM
    NODE <--> MEM
    NODE --> AUDIT
    GRAPH <--> RECOVERY
    RESOURCE <--> REDIS

    RT <--> WSTORE
    RT <--> CSTORE
    NODE <--> VSTORE
    MEM <--> MSTORE
    COMM <--> PSTORE
    AUDIT <--> DSTORE
    RT -- 生命周期事件 --> IDV2

    IDV2 -. V2 查询 .-> API
    WSTORE -. 运行状态 .-> API
    VSTORE -. outputRef 解引用 .-> API
    API --> BE --> FE --> U

    classDef core fill:#eef2ff,stroke:#6366f1,stroke-width:2px,color:#171738;
    classDef projection fill:#f5f3ff,stroke:#8b5cf6,color:#30255f;
    classDef store fill:#f8fafc,stroke:#94a3b8,color:#27364a;
    classDef product fill:#f0fdf4,stroke:#4f8f70,color:#173b2b;
    class RT,GRAPH,NODE core;
    class IDV2 projection;
    class WSTORE,CSTORE,VSTORE,MSTORE,PSTORE,DSTORE,REDIS,PG store;
    class FE,BE product;
```

## 阅读顺序

1. Vue 发起 Mission 请求，[Fastify 网关](../../apps/backend/src/gateway.ts) 将 `/api/agentos/v2` 转发到 FastAPI 的 `/ai/agentos/v2`。
2. FastAPI 的 Coordinator 只管理异步任务生命周期，不承担图执行语义。
3. 唯一的 `ExecutionRuntime` 创建或读取 Mission/Run，调用 Planner 形成 Blueprint。
4. [包编译器](../../apps/agentOS/src/components/planner/package_compiler.py) 生成执行包，[图编译器](../../apps/agentOS/src/components/executor/compiler.py) 校验并构建执行图。ExecutionGraph 按控制流推进，委派 Scheduler 选择就绪步骤。
5. Resource 提供资源绑定和容量租约，NodeRunner 装配最小 ContextPack、调用 Agent、审计并提交引用。当前就绪选择与资源准入分阶段执行。
6. Workflow、Checkpoint、正文、Memory、Provenance、Decision 分开持久化。
7. Identity V2 消费生命周期事件并形成稳定查询投影，但绝不调度或执行节点。
8. 前端查询 Run、图、Trace、血缘和 outputRef，形成最终可视化闭环。

## 不能混淆的边界

- `frontend/`：展示和交互，不推断运行真相。
- `backend/`：产品网关、鉴权和业务数据，不执行 ACG。
- `agent/`：FastAPI 应用、依赖装配和领域 Pack，不应复制内核算法。
- `agentOS/`：规划、调度、图执行、通信、记忆、审计与恢复的唯一核心。
- `agentOS/src/runtime/`：composition/orchestration/projections/events/compatibility 五组；公开入口保留在根目录。
- `agentOS/src/components/mission/identity_lifecycle.py`：身份生命周期；写入协调归 runtime/orchestration，查询投影归 runtime/projections。
- `agentOS/src/components/environment/`：内容工作区，以及独立的 Hands 工具引擎与 compact 上下文引擎。
- `agentOS/src/components/safe/`：模型拆分推理与隐私边界；模型分区合同的校验不等于执行能力或差分隐私。
