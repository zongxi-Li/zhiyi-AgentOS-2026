import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import LabTelemetry from './LabTelemetry.vue'
import { decodeTelemetry, intervalStats } from './liveTelemetry'

function sample(time: number, boot = 'A') {
  const values = Array(48).fill(0)
  values.splice(0, 14, 3, 1, 1, 1, 6, 10, 3, time / 100, 1, 2, 1, 1, 2, 3)
  values.splice(14, 6, 0, time / 2, 2, time / 4, 3, time / 5)
  values.splice(30, 3, 2, 3, 8)
  return { boot_id: boot, generation: 1, domain_id: 1, uptime_ms: time, hz: 1000, telemetry_v1: values }
}

describe('live telemetry', () => {
  it('matches CPU counters by domain id despite slot rotation', () => {
    const a = decodeTelemetry(sample(1000))!
    const v = sample(3000)
    v.telemetry_v1.splice(16, 4, 3, 600, 2, 750)
    const b = decodeTelemetry(v)!
    const point = intervalStats(a, b)!
    expect([...point.cpu]).toEqual([[0, 50], [3, 20], [2, 25]])
    expect(point.rate).toBe(10)
    expect(intervalStats(a, a)).toBeUndefined()
    expect(intervalStats(a, decodeTelemetry(sample(3000, 'B'))!)).toBeUndefined()
    expect(decodeTelemetry({ telemetry_v1: [1] })).toBeUndefined()
  })

  it('draws real edges and restarts the timeline after errors', async () => {
    const ui = mount(LabTelemetry, { props: { sample: sample(1000), stale: false } })
    expect(ui.get('.flow').text()).toBe('域 28 条域 3')
    expect(ui.text()).toContain('节省 12 KiB')
    await ui.setProps({ sample: sample(3000) })
    await ui.setProps({ sample: sample(5000) })
    expect(ui.findAll('polygon')).toHaveLength(3)
    expect(ui.text()).toContain('10.0 条/秒')
    await ui.setProps({ stale: true })
    await ui.setProps({ stale: false, sample: sample(9000) })
    expect(ui.find('svg').exists()).toBe(false)
    expect(ui.text()).toContain('— 条/秒')
    ui.unmount()
  })
})
