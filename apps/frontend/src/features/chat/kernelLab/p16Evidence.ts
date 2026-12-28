// Audited P16 archives in the rCore tree, under os/target/<run>/p16/summary.json.
// The paired gain is the median of per-block changes, not a ratio of group medians.
export const p16Evidence = [
  {
    archive: 'acg-p16-MtMPgtjR',
    name: '正式轮',
    blocks: 8,
    stall: {
      ksMs: 51.58955,
      kaMs: 53.99025,
      improvement: 3.332477665729854,
      ci: [-125.55175487031214, 19.719579316572837] as const,
      wins: 6,
      loanKsMs: 28.6072,
      loanKaMs: 0.0113,
      transfers: 8,
      preemptions: 6
    },
    cpu4: {
      ksMs: 44.8342,
      kaMs: 44.0825,
      improvement: 0.5181581060983473,
      ci: [-9.953241628119402, 2.8327811189799443] as const,
      wins: 4
    },
    fairnessErrorDelta: { equal: -0.09216694497987632, double: 0.23923088621839383 }
  },
  {
    archive: 'acg-p16-repeat-WcdtYmnC',
    name: '同镜像复测',
    blocks: 8,
    stall: {
      ksMs: 45.4574,
      kaMs: 46.6926,
      improvement: -2.3222719076931737,
      ci: [-8.406110523167541, 2.8443944882319823] as const,
      wins: 3,
      loanKsMs: 20.6225,
      loanKaMs: 0.01115,
      transfers: 8,
      preemptions: 7
    },
    cpu4: {
      ksMs: 39.6123,
      kaMs: 43.3142,
      improvement: -0.16283009213785915,
      ci: [-11.880600626874628, 5.536342988206212] as const,
      wins: 4
    },
    fairnessErrorDelta: { equal: -0.10035306367822372, double: 0.3438560448401873 }
  }
] as const

export function formatP16Percent(value: number, unit = '%'): string {
  return `${value > 0 ? '+' : ''}${value.toFixed(2)}${unit}`
}
