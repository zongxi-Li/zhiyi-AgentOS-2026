import { fileApi, type FileInfo } from '@/services/api/file'

export async function extractAttachment(file: FileInfo): Promise<string> {
  const blob = await fileApi.downloadFile(file.type, file.name)
  if (/\.(pdf|docx?)$/i.test(file.name)) {
    const result = await fileApi.extractDocumentText(new File([blob], file.name))
    return result.text
  }
  return new TextDecoder('utf-8', { fatal: true }).decode(await blob.arrayBuffer())
}
