import { API_BASE_URL, getAccessToken, refreshSession } from '../../services/api'

/** XMLHttpRequest exposes real upload bytes; fetch does not expose upload progress. */
export function uploadDocument(
  path: string,
  file: File,
  folderId: string | null,
  onProgress: (percent: number) => void,
): Promise<void> {
  const send = (allowRefresh: boolean): Promise<void> =>
    new Promise((resolve, reject) => {
      const request = new XMLHttpRequest()
      request.open('POST', `${API_BASE_URL}${path}`)
      request.withCredentials = true
      const token = getAccessToken()
      if (token) request.setRequestHeader('Authorization', `Bearer ${token}`)
      request.upload.onprogress = (event) => {
        if (event.lengthComputable) onProgress(Math.round((event.loaded / event.total) * 100))
      }
      request.onerror = () => reject(new Error('Upload connection failed. Try again.'))
      request.onabort = () => reject(new Error('Upload was cancelled.'))
      request.onload = () => {
        if (request.status >= 200 && request.status < 300) {
          onProgress(100)
          resolve()
          return
        }
        if (request.status === 401 && allowRefresh) {
          void refreshSession().then((refreshed) => {
            if (refreshed) void send(false).then(resolve, reject)
            else reject(new Error('Your session expired. Sign in and retry the upload.'))
          }, reject)
          return
        }
        let detail = `Upload failed (${request.status}).`
        try {
          const problem = JSON.parse(request.responseText) as { detail?: string; title?: string }
          detail = problem.detail ?? problem.title ?? detail
        } catch {
          /* server did not return JSON */
        }
        reject(new Error(detail))
      }
      const body = new FormData()
      body.append('file', file)
      if (folderId) body.append('folder_id', folderId)
      request.send(body)
    })
  return send(true)
}
