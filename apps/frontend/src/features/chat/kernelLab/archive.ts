import fair from './fair.csv?raw'
import catalog from './catalog.csv?raw'
import scale from './scale.csv?raw'
import samples from './samples.csv?raw'
import regression from './regression.csv?raw'
import snapshot from './snapshot.csv?raw'
import matrix from './matrix.csv?raw'

// Fixed numeric and identifier columns from rCore 9d165ea, docs/experiments.
export const archive = { fair, catalog, scale, samples, regression, snapshot, matrix }
export type Row = Record<string, string>
export function rows(key: keyof typeof archive): Row[] {
  const [header, ...lines] = archive[key].trim().split(/\r?\n/)
  const names = header.split(',')
  return lines.map(line => {
    const values = line.split(',')
    return Object.fromEntries(names.map((name, i) => [name, values[i]]))
  })
}

export function median(data: Row[], field: string) {
  const values = data.map(row => Number(row[field])).sort((a, b) => a - b)
  const i = Math.floor(values.length / 2)
  return values.length % 2 ? values[i] : (values[i - 1] + values[i]) / 2
}
