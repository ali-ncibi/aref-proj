import type { components } from '~/types/api'

export interface QuotaSnapshot {
  messages_used_today: number | null
  messages_limit: number | null
  tokens_used_this_month: number | null
  tokens_limit: number | null
  expires_at?: string | null
}

export type Citation = components['schemas']['Citation']

export interface StreamHandlers {
  onToken: (text: string) => void
  onToolStart?: (name: string, args: Record<string, unknown>) => void
  onToolEnd?: (name: string, ok: boolean, preview: string) => void
  onCitations?: (items: Citation[]) => void
  onQuota?: (quota: QuotaSnapshot) => void
  onError?: (code: string, message: string) => void
  onDone?: (payload: { run_id?: string; message_id?: string | null }) => void
}

interface Frame {
  event: string
  data: string
}

function parseFrame(raw: string): Frame | null {
  let event = 'message'
  const data: string[] = []
  for (const line of raw.split('\n')) {
    if (line.startsWith('event:')) event = line.slice(6).trim()
    else if (line.startsWith('data:')) data.push(line.slice(5).trim())
  }
  if (!data.length) return null
  return { event, data: data.join('\n') }
}

export function useChatStream() {
  const streaming = ref(false)
  let controller: AbortController | null = null

  async function send(conversationId: string, content: string, handlers: StreamHandlers) {
    controller = new AbortController()
    streaming.value = true
    try {
      const response = await fetch(`/api/conversations/${conversationId}/messages`, {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
        body: JSON.stringify({ content }),
        signal: controller.signal,
      })

      if (!response.ok) {
        const body = await response.json().catch(() => null)
        const detail = body?.detail
        const message =
          (typeof detail === 'string' ? detail : detail?.message) ??
          'The server rejected this message.'
        const code = (typeof detail === 'object' && detail?.code) || 'request_failed'
        handlers.onError?.(code, message)
        return
      }
      if (!response.body) {
        handlers.onError?.('no_stream', 'This browser cannot read streamed answers.')
        return
      }

      const reader = response.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''

      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        const parts = buffer.split('\n\n')
        buffer = parts.pop() ?? ''
        for (const part of parts) {
          const frame = parseFrame(part)
          if (!frame) continue
          const payload = JSON.parse(frame.data)
          switch (frame.event) {
            case 'token':
              handlers.onToken(payload.text ?? '')
              break
            case 'tool_start':
              handlers.onToolStart?.(payload.name, payload.args ?? {})
              break
            case 'tool_end':
              handlers.onToolEnd?.(payload.name, payload.ok, payload.preview ?? '')
              break
            case 'citations':
              handlers.onCitations?.(payload.items ?? [])
              break
            case 'quota':
              handlers.onQuota?.(payload)
              break
            case 'error':
              handlers.onError?.(payload.code, payload.message)
              break
            case 'done':
              handlers.onDone?.(payload)
              break
          }
        }
      }
    } catch (error) {
      if ((error as Error).name !== 'AbortError') {
        handlers.onError?.('network', 'The connection dropped. Reload to see the saved answer.')
      }
    } finally {
      streaming.value = false
      controller = null
    }
  }

  function stop() {
    controller?.abort()
  }

  return { streaming, send, stop }
}
