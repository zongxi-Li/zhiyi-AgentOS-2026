import { mkdtempSync, mkdirSync, readFileSync, rmSync, symlinkSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import koffi from 'koffi'
import { describe, expect, it } from 'vitest'
import { HandsService } from '../hands/service.ts'
import { HandsCredentialStore } from '../hands/keys.ts'
import { TrustedGrantStore, issueTestGrant } from '../hands/grant-store.ts'
import { callHandle, executionEnvelope, pollTerminal, signRequest } from './service-client.ts'

async function withWorkspace(root: string, check: (service: HandsService) => Promise<void>) {
  const dataDir = mkdtempSync(join(tmpdir(), 'hands-root-ledger-'))
  const service = new HandsService({ workspaceRoot: root, dataDir,
    credentials: new HandsCredentialStore([{ credentialId: 'root-test', secret: 'root-secret' }]),
    grants: new TrustedGrantStore([issueTestGrant({ grantId: 'g', workspaceId: 'w',
      canonicalRoot: root, capabilities: ['fs.write'], allowedCallers: ['root-test'] })]),
  })
  try {
    await service.start()
    await check(service)
  } finally {
    await service.stop()
    rmSync(dataDir, { recursive: true, force: true })
  }
}

function post(service: HandsService) {
  return callHandle(service, signRequest({ credentialId: 'root-test', secret: 'root-secret',
    method: 'POST', path: '/v1/executions', idempotencyKey: 'write',
    body: executionEnvelope({ grantId: 'g', workspaceId: 'w', idempotencyKey: 'write', capabilityId: 'fs.write' }),
  }))
}

describe('workspace root filesystem identity', () => {
  it.skipIf(process.platform !== 'win32')('accepts a real Windows 8.3 workspace and writes inside it', async (context) => {
    const root = mkdtempSync(join(tmpdir(), 'hands long workspace '))
    try {
      const getShortPath = koffi.load('kernel32.dll').func('uint32_t __stdcall GetShortPathNameW(str16, void *, uint32_t)')
      const buffer = Buffer.alloc(65536)
      const length = getShortPath(root, buffer, 32768) as number
      expect(length).toBeGreaterThan(0)
      const shortRoot = buffer.toString('utf16le', 0, length * 2)
      if (shortRoot.toLowerCase() === root.toLowerCase()) context.skip()
      await withWorkspace(shortRoot, async (service) => {
        const accepted = post(service)
        expect(accepted.status).toBe(202)
        const terminal = await pollTerminal(service, accepted.body.executionId,
          { credentialId: 'root-test', secret: 'root-secret' })
        expect(terminal.body.state).toBe('COMPLETED')
        expect(readFileSync(join(root, 'out.txt'), 'utf8')).toBe('written-by-test')
      })
    } finally { rmSync(root, { recursive: true, force: true }) }
  })

  it.each(['root', 'ancestor'])('rejects a junction at the workspace %s', async (position) => {
    const parent = mkdtempSync(join(tmpdir(), 'hands-root-links-'))
    try {
      const target = join(parent, 'target')
      mkdirSync(join(target, 'child'), { recursive: true })
      const link = join(parent, 'link')
      symlinkSync(target, link, process.platform === 'win32' ? 'junction' : 'dir')
      await withWorkspace(position === 'root' ? link : join(link, 'child'), async (service) => {
        expect(post(service)).toMatchObject({ status: 403, body: { error: { code: 'PATH_REPARSE_POINT' } } })
      })
    } finally { rmSync(parent, { recursive: true, force: true }) }
  })
})
