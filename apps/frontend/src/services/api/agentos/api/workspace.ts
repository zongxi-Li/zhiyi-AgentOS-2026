import { agentosRequest } from '../client'
import type { MissionWorkspaceProjection, WorkspaceFileListing, WorkspaceFileReadResponse } from '../types'

export const createWorkspaceApi = () => ({
  async getMissionWorkspace(
    missionId: string,
    options: { runId?: string; signal?: AbortSignal; timeout?: number; includeRecovery?: boolean } = {}
  ): Promise<MissionWorkspaceProjection> {
    const response = await agentosRequest.get<MissionWorkspaceProjection>(
      `/missions/${encodeURIComponent(missionId)}/workspace`,
      {
        params: {
          runId: options.runId || undefined,
          ...(options.includeRecovery === undefined ? {} : { includeRecovery: options.includeRecovery })
        },
        signal: options.signal,
        ...(options.timeout === undefined ? {} : { timeout: options.timeout })
      }
    )
    return response.data
  },

  async readWorkspaceFile(missionId: string, path: string, options: { runId?: string; signal?: AbortSignal } = {}) {
    const response = await agentosRequest.get<WorkspaceFileReadResponse>(
      `/missions/${encodeURIComponent(missionId)}/workspace/file`,
      { params: { path, runId: options.runId }, signal: options.signal }
    )
    return response.data
  },

  async saveWorkspaceFile(missionId: string, request: {path: string; content: string; expectedVersion: string; operationId: string; runId?: string}) {
    const {runId, ...body} = request
    const response = await agentosRequest.post<{path: string; version: string}>(
      `/missions/${encodeURIComponent(missionId)}/workspace/file`, body, { params: { runId } })
    return response.data
  },

  async listWorkspaceFiles(
    missionId: string,
    path = '.',
    options: { runId?: string; signal?: AbortSignal } = {}
  ): Promise<WorkspaceFileListing> {
    const response = await agentosRequest.get<WorkspaceFileListing>(
      `/missions/${encodeURIComponent(missionId)}/workspace/files`,
      { params: { path, maxEntries: 1000, runId: options.runId }, signal: options.signal }
    )
    return response.data
  }
})
