"""Tool catalog exposed only through the regular Chat API."""

from __future__ import annotations

from typing import Any, Awaitable, Callable
import asyncio
from copy import copy
import hashlib
import json
from pathlib import Path

from adapters.kernel.protocols import KernelAdapterError
from app.config import settings
from app.tools.catalog import ReadOnlyToolCatalog
from app.tools.contracts import ToolPayload, ToolUnavailableError
from app.tools.kernel_trace import kernel_trace_evidence
from app.tools.local_runtime import LocalRuntimeToolError, LocalRuntimeToolExecutor
from app.tools.permissions import ChatApprovalMode, ChatPermissionService
from app.tools.terminal import WorkspaceTerminalExecutor
from app.tools.command_jobs import CommandJobs


class ChatToolCatalog(ReadOnlyToolCatalog):
    """Chat tools backed by AgentOS, with legacy terminal compatibility only."""

    FILE_TOOL_NAMES = ("read_file", "list_files", "write_file", "patch_file")
    COMMAND_TOOL_NAMES = ("run_command", "get_command_output", "cancel_command")
    KERNEL_TOOL_NAMES = (
        "kernel.system.ping", "kernel.system.capabilities", "kernel.agent.create",
        "kernel.tool.list", "kernel.fs.list", "kernel.context.query",
        "kernel.agent.info", "kernel.domain.info", "kernel.domain.release",
        "kernel.agent.programs", "kernel.agent.subject", "kernel.file.search", "kernel.file.read", "kernel.context.record",
        "kernel.shell.run", "kernel.shell.poll",
        "kernel.agent.worker_receipt", "kernel.agent.loop_trace",
        "kernel.file.create", "kernel.file.write_text", "kernel.file.set_attribute", "kernel.file.grant_read",
        "kernel.capability.create", "kernel.capability.info", "kernel.capability.delegate",
        "kernel.capability.restrict", "kernel.capability.revoke", "kernel.capability.query_domain",
        "kernel.capability.subject", "kernel.capability.next", "kernel.capability.rotate",
        "kernel.request.reconcile",
    )
    TOOL_NAMES = (*ReadOnlyToolCatalog.TOOL_NAMES, *FILE_TOOL_NAMES, "terminal", "read_archived_tool_result", *KERNEL_TOOL_NAMES)
    supports_call_id = True
    supports_permission_events = True

    def __init__(
        self,
        *,
        local_runtime_executor: LocalRuntimeToolExecutor | None = None,
        legacy_terminal_enabled: bool | None = None,
        permission_service: ChatPermissionService | None = None,
        workspace_executor_factory: Callable[[], LocalRuntimeToolExecutor] | None = None,
        kernel_tool_provider: Any = None,
    ) -> None:
        super().__init__()
        self._command_jobs = CommandJobs()
        self._local_runtime_executor = local_runtime_executor
        self._workspace_executor_factory = workspace_executor_factory
        self._kernel_tool_provider = kernel_tool_provider
        # Composition roots explicitly inject the Chat policy. Keeping the
        # default empty preserves the unbound catalog's existing behavior.
        self.permission_service = permission_service
        self._workspace_id = (
            str(getattr(getattr(local_runtime_executor, "authorization", None), "workspace_id", ""))
            if local_runtime_executor is not None
            else ""
        )
        self._legacy_terminal_enabled = (
            bool(settings.CHAT_TERMINAL_ENABLED)
            if legacy_terminal_enabled is None
            else bool(legacy_terminal_enabled)
        )
        self._terminal_executor = (
            WorkspaceTerminalExecutor() if self._legacy_terminal_enabled else None
        )
        supports_shell = self._supports_capability("shell.exec")
        names = [*ReadOnlyToolCatalog.TOOL_NAMES, 'read_archived_tool_result']
        if self._local_runtime_executor is not None:
            names.extend(
                name
                for name in self.FILE_TOOL_NAMES
                if self._supports_capability(self._file_capability(name))
            )
        if supports_shell:
            names.extend(self.COMMAND_TOOL_NAMES)
        if self._legacy_terminal_enabled:
            names.append("terminal")
        if self._kernel_tool_provider is not None:
            names.extend(definition.name for definition in self._kernel_tool_provider.list_tools())
        # Keep the class-level tuple for compatibility, but let production
        # composition explicitly remove the legacy tool from this catalog.
        self.TOOL_NAMES = tuple(names)
        self.workspace_rules = ''
        self._rules_seen = set()
        self._journal = None
        self._protocol_session = None
        self._restore_executor = workspace_executor_factory
        self.is_guest_workspace = False

    def bind_workspace(self):
        bound = copy(self)
        bound._local_runtime_executor = (
            self._workspace_executor_factory() if self._workspace_executor_factory else self._local_runtime_executor)
        bound._workspace_executor_factory = None
        if bound._local_runtime_executor is not None:
            bound._workspace_id = bound._local_runtime_executor.authorization.workspace_id
        bound._rules_seen = set()
        bound._journal = None
        bound._protocol_session = None
        return bound

    def for_guest_workspace(self) -> "ChatToolCatalog":
        # Do not resolve a host workspace or replay host observations in a Guest turn.
        guest = ChatToolCatalog(kernel_tool_provider=self._kernel_tool_provider,
                                permission_service=self.permission_service, legacy_terminal_enabled=False)
        guest.is_guest_workspace = True
        return guest

    async def guest_workspace_status(self) -> str:
        if not settings.TOOL_RUNTIME_ENABLED or self._kernel_tool_provider is None:
            return "disabled"
        from adapters.kernel.protocols import KernelAdapterError
        try:
            await asyncio.wait_for(self._kernel_tool_provider.backend.call("system.capabilities"), timeout=10)
        except (KernelAdapterError, TimeoutError):
            return "offline"
        return "connected"

    def _binding(self):
        executor = self._local_runtime_executor
        binding = getattr(executor, 'workspace_binding', None)
        if not binding:
            raise ToolUnavailableError('Select an authorized workspace before workspace search')
        executor.validate_workspace()
        return binding

    async def _ensure_code_index(self):
        from app.rag.code_index_builder import code_index_builder
        from app.tools.workspace_context import WorkspaceCodeIndex
        from app.security.internal_auth import current_trusted_user
        actor = current_trusted_user()
        binding = self._binding()
        identity = [getattr(actor, 'user_id', ''), getattr(actor, 'tenant_id', ''), binding]
        key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        root = Path(binding['workspaceRoot']).resolve()
        builder = WorkspaceCodeIndex(root=root, cache_dir=code_index_builder.cache_dir / 'workspaces' / key,
                                     validate=self._local_runtime_executor.validate_workspace)
        return builder, root, {'workspaceId': binding['workspaceId']}

    async def warmup(self):
        return {'codebase_search': {'status': 'workspace-scoped'}}

    async def _rules(self, path='.'):
        from app.tools.workspace_context import project_instructions
        binding = self._binding()
        records = await asyncio.to_thread(project_instructions, binding, path)
        self._local_runtime_executor.validate_workspace()
        return records

    async def prepare_session(self, session):
        self._protocol_session = session
        if self.is_guest_workspace:
            return
        executor = self._local_runtime_executor
        if getattr(executor, 'workspace_binding', None):
            rules = await self._rules()
            binding = executor.workspace_binding
            visible_binding = {key: binding[key] for key in ('workspaceId', 'workspaceRoot', 'rootIdentity')}
            self.workspace_rules = ('Active workspace: ' + json.dumps(visible_binding, ensure_ascii=False)
                + '\nHistorical file evidence can belong to another workspace or an older file version. '
                  'Read files again in this workspace before relying on that evidence for changes.\n\n'
                + '\n\n'.join(record['path'] + '\n' + record['content'] for record in rules))
            self._rules_seen.update((record['path'], record['sha256']) for record in rules)
        if session is None:
            return
        from app.tools.operation_journal import OperationJournal
        self._journal = OperationJournal(Path(session.db_path))
        if getattr(executor, 'workspace_binding', None):
            executor.bind_operation_scope(session.session_id)
        await asyncio.to_thread(self._journal.initialize)
        await self._reconcile_session(session)

    def _executor_for(self, binding):
        if self._restore_executor:
            return self._restore_executor(binding)
        executor = self._local_runtime_executor
        if getattr(executor, 'workspace_binding', None) != binding:
            raise PermissionError('Stored operation belongs to a different workspace')
        executor.validate_workspace()
        return executor

    @staticmethod
    def _annotate_workspace(payload, binding):
        payload.data['workspace'] = {key: binding[key] for key in ('workspaceId', 'rootIdentity')}
        result = payload.data.get('result')
        if isinstance(result, dict) and isinstance(result.get('content'), str):
            result['fileVersion'] = hashlib.sha256(result['content'].encode('utf-8')).hexdigest()
        return payload

    async def _recover_command_output(self, row, arguments):
        after = arguments.get('after', 0)
        if isinstance(after, bool) or not isinstance(after, int) or after < 0:
            raise ValueError('COMMAND_CURSOR_INVALID')
        CommandJobs._wait(arguments.get('wait_ms', 0))
        payload = await self._recover_operation(row)
        # Volatile event cursors do not survive an AI process restart. Return an
        # explicit full snapshot; never claim the old cursor was continued.
        payload.data.update(outputCursor=0, cursorReset=True, changed=True)
        return payload

    async def _recover_operation(self, row):
        from app.tools.operation_journal import OperationJournal
        payload = OperationJournal.payload(row)
        if payload:
            payload.data.setdefault('executionId', row['execution_id'])
            payload.data.setdefault('status', (payload.data.get('activity') or {}).get('status', 'completed'))
            return payload
        binding = json.loads(row['binding'])
        executor = self._executor_for(binding)
        executor.bind_operation_scope(row['route'])
        recovery = await asyncio.wait_for(executor.reconcile(row['call_id'], row['tool']), timeout=10)
        if recovery.get('executionId'):
            await asyncio.to_thread(self._journal.admitted, row['route'], row['call_id'], recovery['executionId'])
        result = recovery.get('result')
        if result is None:
            if row['tool'] == 'run_command' and recovery.get('state') in {'RECEIVED', 'AUTHORIZED', 'STARTED'}:
                return ToolPayload(summary='Command is still running', data={
                    'executionId': recovery.get('executionId'), 'status': 'running',
                    'activity': {'kind': 'terminal', 'status': 'running',
                                 'executionId': recovery.get('executionId')}})
            raise LocalRuntimeToolError('TOOL_OUTCOME_UNKNOWN',
                'The previous operation is unconfirmed; inspect its receipt before retrying')
        output = dict(result.output)
        status = recovery['state'].lower()
        payload = ToolPayload(summary='Reconciled ' + status, data={
            'result': output, 'terminal': output if row['tool'] == 'run_command' else None,
            'workspace': {key: binding[key] for key in ('workspaceId', 'rootIdentity')},
            'executionId': recovery.get('executionId'), 'status': status,
            'error': result.error.model_dump(mode='json') if result.error else None,
            'activity': {'status': status, 'tool': row['tool'],
                         'executionId': recovery.get('executionId'), 'reconciled': True}})
        self._annotate_workspace(payload, binding)
        await asyncio.to_thread(self._journal.settle, row['route'], row['call_id'], payload)
        return payload

    async def _reconcile_session(self, session):
        from agents import SQLiteSession
        pending = await asyncio.to_thread(self._journal.pending, session.session_id)
        if not pending:
            return
        raw = await SQLiteSession.get_items(session)
        calls = {item.get('call_id') for item in raw if item.get('type') == 'function_call'}
        outputs = {item.get('call_id') for item in raw if item.get('type') == 'function_call_output'}
        for row in pending:
            call_id = row['call_id']
            if call_id in outputs:
                await asyncio.to_thread(self._journal.mark_journalized, session.session_id, call_id)
                continue
            if call_id not in calls:
                await session.add_items([{'type': 'function_call', 'call_id': call_id,
                    'name': row['tool'], 'arguments': row['arguments']}])
                calls.add(call_id)
            try:
                payload = await self._recover_operation(row)
            except (RuntimeError, PermissionError, ValueError, TimeoutError):
                # balanced_view supplies an explicit unknown outcome. No execution is replayed.
                continue
            from app.context_compaction.protocol import model_tool_data
            failed = payload.data.get('status') in {'failed', 'cancelled'}
            await session.add_items([{'type': 'function_call_output', 'call_id': call_id,
                'output': json.dumps({'ok': not failed, 'tool': row['tool'], 'summary': payload.summary,
                    'data': model_tool_data(row['tool'], payload.data),
                    'sources': [source.public_dict() for source in payload.sources]}, ensure_ascii=False)}])
            await asyncio.to_thread(self._journal.mark_journalized, session.session_id, call_id)

    async def _execute_recorded(self, executor, name, arguments, executor_kwargs):
        journal, session = self._journal, self._protocol_session
        binding = getattr(executor, 'workspace_binding', None)
        if journal is None or session is None or not binding:
            return await executor.execute(name, arguments, **executor_kwargs)
        route, call_id = session.session_id, executor_kwargs['call_id']
        row, created = await asyncio.to_thread(journal.begin, route, call_id, binding, name,
            arguments, executor_kwargs.get('request_id', call_id))
        if not created:
            return await self._recover_operation(row)
        sink = executor_kwargs.get('event_sink')
        async def record_event(event, data):
            if data.get('executionId'):
                await asyncio.to_thread(journal.admitted, route, call_id, data['executionId'])
            if sink:
                await sink(event, data)
        kwargs = dict(executor_kwargs)
        if name == 'run_command':
            kwargs['event_sink'] = record_event
        payload = await executor.execute(name, arguments, **kwargs)
        if isinstance(payload.data, dict):
            self._annotate_workspace(payload, binding)
        execution_id = (payload.data.get('result') or {}).get('executionId') if isinstance(payload.data, dict) else None
        if execution_id:
            await asyncio.to_thread(journal.admitted, route, call_id, execution_id)
        await asyncio.to_thread(journal.settle, route, call_id, payload)
        return payload

    def availability(self, provider: str | None = None) -> dict[str, dict[str, Any]]:
        result = super().availability(provider)
        if self._kernel_tool_provider is not None:
            for definition in self._kernel_tool_provider.list_tools():
                read_only = self._kernel_tool_provider.is_read_only(definition.name)
                result[definition.name] = {
                    "available": bool(settings.TOOL_RUNTIME_ENABLED),
                    "provider": "rcore-agent-os-bridge",
                    "readOnly": read_only,
                    "scope": "QEMU rCore Guest",
                    "connected": bool(getattr(self._kernel_tool_provider.backend, "connected", False)),
                    "bootId": getattr(self._kernel_tool_provider.backend, "boot_id", None),
                    "approvalRequired": not read_only,
                }
        result['read_archived_tool_result'] = {'available': bool(settings.TOOL_RUNTIME_ENABLED),
            'provider': 'oscode-journal', 'readOnly': True, 'scope': 'authenticated conversation route'}
        for name, capability_id in {
            "read_file": "fs.read",
            "list_files": "fs.list",
            "write_file": "fs.write",
            "patch_file": "fs.patch",
            }.items():
            result[name] = {
                "available": bool(settings.TOOL_RUNTIME_ENABLED)
                and self._local_runtime_executor is not None
                and self._supports_capability(capability_id),
                "provider": "agentos-local-runtime",
                "readOnly": False,
                "scope": "trusted workspace",
                "capabilityId": capability_id,
            }
        result["run_command"] = {
            "available": bool(settings.TOOL_RUNTIME_ENABLED)
            and self._local_runtime_executor is not None
            and self._supports_capability("shell.exec"),
            "provider": "agentos-local-runtime",
            "readOnly": False,
            "scope": "current Windows user (approval required)",
            "capabilityId": "shell.exec",
            "securityProfile": "host_approved",
        }
        for name in ('get_command_output', 'cancel_command'):
            result[name] = {**result['run_command'], 'readOnly': name == 'get_command_output'}
        if self._legacy_terminal_enabled and self._terminal_executor is not None:
            result["terminal"] = {
                "available": bool(settings.TOOL_RUNTIME_ENABLED)
                and self._terminal_executor.root.is_dir(),
                "provider": "chat-workspace-legacy",
                "readOnly": False,
                "scope": "configured workspace",
                "legacy": True,
            }
        return result

    @staticmethod
    def _file_capability(tool_name: str) -> str:
        return {
            "read_file": "fs.read",
            "list_files": "fs.list",
            "write_file": "fs.write",
            "patch_file": "fs.patch",
        }[tool_name]

    def _supports_capability(self, capability_id: str) -> bool:
        if self._local_runtime_executor is None:
            return False
        checker = getattr(self._local_runtime_executor, "supports_capability", None)
        if checker is None:
            # Keep lightweight test and integration doubles compatible with the
            # original execute-only Local Runtime tool contract.
            return True
        return bool(checker(capability_id))

    async def execute(
        self,
        name: str,
        arguments: dict[str, Any],
        *,
        role_id: str | None = None,
        provider: str | None = None,
        call_id: str | None = None,
        session_id: str | None = None,
        request_id: str | None = None,
        approval_mode: ChatApprovalMode = "ask",
        protocol_session=None,
        permission_event_sink: Callable[[str, dict[str, Any]], Awaitable[None]] | None = None,
    ) -> ToolPayload:
        if self._workspace_executor_factory:
            return await self.bind_workspace().execute(name, arguments, role_id=role_id,
                provider=provider, call_id=call_id, session_id=session_id, request_id=request_id,
                approval_mode=approval_mode, protocol_session=protocol_session,
                permission_event_sink=permission_event_sink)
        if name in self.KERNEL_TOOL_NAMES:
            if not settings.TOOL_RUNTIME_ENABLED or self._kernel_tool_provider is None:
                raise ToolUnavailableError(f"rCore kernel tool is unavailable: {name}")
            if self.permission_service is not None:
                # Kernel operations are scoped to the Guest, never to a host workspace path.
                await self.permission_service.authorize(
                    tool_name=name,
                    arguments={**arguments, "path": "."},
                    call_id=str(call_id or ""),
                    session_id=str(session_id or ""),
                    workspace_id="rcore-guest",
                    emit=permission_event_sink,
                    approval_mode=approval_mode,
                )
            call_options: dict[str, Any] = {
                "call_id": str(call_id or ""),
                "timeout_seconds": float(settings.RCORE_KERNEL_BRIDGE_TIMEOUT_SECONDS),
            }
            if not self._kernel_tool_provider.is_read_only(name) and call_id:
                call_options["idempotency_key"] = hashlib.sha256(
                    f"oscode:{session_id or ''}:{call_id or ''}:{name}".encode("utf-8")
                ).hexdigest()
            try:
                result = await self._kernel_tool_provider.execute(name, arguments, **call_options)
                output = dict(result.output)
            except KernelAdapterError as exc:
                # ABI operation 7 uses ENOENT to signal the end of the caller's Capability enumeration.
                if name != "kernel.capability.next" or exc.code != "KERNEL_ERRNO" or exc.errno != -2:
                    raise
                output = {"handle": None, "exhausted": True, "request_id": exc.request_id}
            status = str(output.get("status") or "completed") if name == "kernel.request.reconcile" else "completed"
            summary = (
                "No further live Capability entries are visible to the Guest Bridge."
                if name == "kernel.capability.next" and output.get("exhausted") is True
                else f"rCore Guest {name} operation {status}"
            )
            monitor_trace = None
            if name == "kernel.agent.worker_receipt":
                receipt = output["receipt"]
                summary = (
                    f"Worker PID {receipt['pid']} 使用授权 #{receipt['handle']} 读取文件 "
                    f"#{receipt['file_id']}，共 {receipt['bytes_read']} 字节"
                    if receipt is not None else "该 AgentDomain 尚无已记录的 Worker 读取结果"
                )
            elif name == "kernel.agent.loop_trace":
                monitor_trace = output["trace"]
                summary = (
                    f"Monitor PID {monitor_trace['pid']} · Domain #{output['domain_id']}"
                    if monitor_trace is not None else "该 Domain 尚无此类唤醒后的巡检记录"
                )
            elif name == "kernel.context.record" and output.get("tool_name"):
                summary = f"上下文 #{output['sequence']} · {output['tool_name']} · errno {output['errno']}"
            elif name == "kernel.file.set_attribute":
                attribute = "类型" if output["attribute"] == "kind" else "标签"
                summary = f"已将 Guest 文件 #{output['file_id']} 的{attribute}设为 {output['value']}"
            return ToolPayload(
                summary=summary,
                data={
                    "status": status,
                    "result": output,
                    "activity": {
                        "kind": "kernel_operation",
                        "status": status,
                        "tool": name,
                        "guest": "rCore",
                        "kernelEvidence": kernel_trace_evidence(output),
                        "summary": summary,
                        **({"monitorTrace": monitor_trace} if monitor_trace is not None else {}),
                    },
                },
            )
        if name == 'read_archived_tool_result':
            from app.llm.chat_session import conversation_scope
            session = protocol_session
            if (not settings.TOOL_RUNTIME_ENABLED or session is None or session.projection_store is None
                    or conversation_scope(session.context_id) != session.session_id.split(':')[0]):
                raise ToolUnavailableError('Authenticated protocol journal is unavailable')
            reference = str(arguments.get('reference') or '')
            if not reference.startswith('journal:'):
                raise ValueError('ARCHIVED_RESULT_REFERENCE_INVALID')
            data = await asyncio.to_thread(session.projection_store.result, reference[8:],
                                          arguments.get('offset', 0), arguments.get('limit', 8192))
            return ToolPayload(summary='Archived original tool result (bounded read)', data=data)
        if name in (*self.FILE_TOOL_NAMES, *self.COMMAND_TOOL_NAMES):
            if not settings.TOOL_RUNTIME_ENABLED:
                raise ToolUnavailableError(f"local runtime tool is unavailable: {name}")
            if self._local_runtime_executor is None:
                raise LocalRuntimeToolError(
                    "LOCAL_RUNTIME_UNAVAILABLE", "Local Runtime is unavailable."
                )
            executor = self._workspace_executor_factory() if self._workspace_executor_factory else self._local_runtime_executor
            workspace_id = executor.authorization.workspace_id if self._workspace_executor_factory else self._workspace_id
            from app.security.internal_auth import current_trusted_user
            actor = current_trusted_user()
            owner = (getattr(actor, 'user_id', ''), getattr(actor, 'tenant_id', ''), workspace_id, str(session_id or ''))
            if name == 'get_command_output':
                try:
                    return await self._command_jobs.output(str(arguments.get('execution_id') or ''), owner=owner,
                        after=arguments.get('after', 0), wait_ms=arguments.get('wait_ms', 0))
                except ValueError as exc:
                    if not str(exc).startswith('COMMAND_JOB_UNKNOWN') or self._journal is None:
                        raise
                    row = await asyncio.to_thread(self._journal.owned_execution,
                        self._protocol_session.session_id, workspace_id, str(arguments.get('execution_id') or ''))
                    return await self._recover_command_output(row, arguments)
            if name == 'cancel_command':
                execution_id = str(arguments.get('execution_id') or '')
                try:
                    job = self._command_jobs.owned(execution_id, owner)
                except ValueError as exc:
                    if not str(exc).startswith('COMMAND_JOB_UNKNOWN') or self._journal is None:
                        raise
                    row = await asyncio.to_thread(self._journal.owned_execution,
                        self._protocol_session.session_id, workspace_id, execution_id)
                    bound = self._executor_for(json.loads(row['binding']))
                    bound.bind_operation_scope(row['route'])
                    state = await bound.reconcile(row['call_id'], row['tool'])
                    if state.get('executionId') != execution_id:
                        raise PermissionError('Command execution identity changed')
                    if state.get('state') in {'RECEIVED', 'AUTHORIZED', 'STARTED'}:
                        await bound.client.cancel(execution_id=execution_id,
                            request_id=row['request_id'], invocation_id=row['call_id'])
                    payload = await self._recover_operation(row)
                    payload.data['cancellationRequested'] = True
                    return payload
                if not job.task.done():
                    await executor.cancel(f'{job.request_id}:{job.call_id}')
                result = await self._command_jobs.output(job.execution_id, owner=owner, after=job.cursor, wait_ms=1000)
                result.data['cancellationRequested'] = True
                return result
            if getattr(executor, 'workspace_binding', None):
                path = str(arguments.get('cwd' if name == 'run_command' else 'path') or '.')
                rules = await self._rules(path)
                unseen = [rule for rule in rules if (rule['path'], rule['sha256']) not in self._rules_seen]
                self._rules_seen.update((rule['path'], rule['sha256']) for rule in rules)
                if unseen:
                    return ToolPayload(summary='Read updated project instructions before continuing',
                        data={'operationExecuted': False, 'projectInstructions': unseen,
                              'workspaceId': workspace_id})
            if self.permission_service is not None:
                await self.permission_service.authorize(
                    tool_name=name,
                    arguments=arguments,
                    call_id=str(call_id or ""),
                    session_id=str(session_id or ""),
                    workspace_id=workspace_id,
                    emit=permission_event_sink,
                    approval_mode=approval_mode,
                )
            del role_id, provider
            executor_kwargs: dict[str, Any] = {"call_id": str(call_id or "")}
            if name in self.COMMAND_TOOL_NAMES:
                executor_kwargs.update({
                    "request_id": str(request_id or session_id or call_id or ""),
                    "event_sink": permission_event_sink,
                })
            if name == 'run_command':
                async def execute(sink):
                    return await self._execute_recorded(executor, name, arguments,
                        {**executor_kwargs, 'event_sink': sink})
                return await self._command_jobs.start(execute, owner=owner,
                    request_id=executor_kwargs['request_id'], call_id=str(call_id or ''),
                    sink=permission_event_sink, yield_ms=arguments.get('yield_time_ms', 1000))
            return await self._execute_recorded(executor, name, arguments, executor_kwargs)
        if name == "terminal" and not self._legacy_terminal_enabled:
            raise ToolUnavailableError("legacy container terminal is disabled")
        return await super().execute(
            name,
            arguments,
            role_id=role_id,
            provider=provider,
        )

    async def _read_file(self, arguments: dict[str, Any], *, call_id: str | None = None, **_: Any) -> ToolPayload:
        return await self.execute("read_file", arguments, call_id=call_id)

    async def _list_files(self, arguments: dict[str, Any], *, call_id: str | None = None, **_: Any) -> ToolPayload:
        return await self.execute("list_files", arguments, call_id=call_id)

    async def _write_file(self, arguments: dict[str, Any], *, call_id: str | None = None, **_: Any) -> ToolPayload:
        return await self.execute("write_file", arguments, call_id=call_id)

    async def _patch_file(self, arguments: dict[str, Any], *, call_id: str | None = None, **_: Any) -> ToolPayload:
        return await self.execute("patch_file", arguments, call_id=call_id)

    async def _terminal(self, arguments: dict[str, Any], **_: Any) -> ToolPayload:
        if self._terminal_executor is None:
            raise ToolUnavailableError("legacy container terminal is disabled")
        result = await self._terminal_executor.execute(
            str(arguments.get("command") or ""),
            cwd=str(arguments.get("cwd") or "."),
            timeout_seconds=arguments.get("timeout_seconds"),
        )
        return ToolPayload(
            summary=f"terminal command completed (exit code {result['exitCode']})",
            data={"terminal": result},
        )

    async def cancel(self, request_id: str) -> bool:
        if self._local_runtime_executor is None:
            return False
        cancel = getattr(self._local_runtime_executor, "cancel", None)
        if cancel is None:
            return False
        return await cancel(request_id)

    def detach_commands(self, request_id: str) -> None:
        self._command_jobs.detach(request_id)


__all__ = ["ChatToolCatalog"]
