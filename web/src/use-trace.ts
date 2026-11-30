import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { casePath, type TraceEvent } from './api'

type Connection = 'connecting' | 'connected' | 'retrying' | 'paused'

export function useTrace(caseId: string) {
  const client = useQueryClient()
  const [events, setEvents] = useState<TraceEvent[]>([])
  const [paused, setPaused] = useState(false)
  const [connection, setConnection] = useState<Connection>('connecting')
  const cursor = useRef(0)

  useEffect(() => {
    if (paused) return
    const source = new EventSource(`/api${casePath(caseId)}/events?after=${cursor.current}`)
    source.onopen = () => setConnection('connected')
    source.onerror = () => setConnection('retrying')
    source.addEventListener('trace', (message: MessageEvent<string>) => {
      const trace = JSON.parse(message.data) as TraceEvent
      if (trace.seq <= cursor.current) return
      cursor.current = trace.seq
      setEvents((current) => [...current, trace])
      if (trace.node_name.startsWith('fulfillment.') || [
        'revision.saved', 'run.held', 'run.started', 'review.approved', 'review.rejected',
        'case.frozen', 'policy.affected', 'precedent.saved',
      ].includes(trace.node_name)) {
        void client.invalidateQueries({ queryKey: ['dossier', caseId] })
        void client.invalidateQueries({ queryKey: ['cases'] })
      }
    })
    return () => source.close()
  }, [caseId, client, paused])

  function toggle() {
    setConnection(paused ? 'connecting' : 'paused')
    setPaused(!paused)
  }

  return { connection, events, paused, toggle }
}
