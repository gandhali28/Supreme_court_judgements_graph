import React, { useMemo, useState, useCallback } from 'react'

// Vertical order of nodes (1 to last) for plain list display
const VERTICAL_ORDER = [
  'case_overview',
  'case_context',
  'case_facts',
  'case_issue',
  'litigation',
  'litigation_lower',
  'litigation_high',
  'dispute',
  'dispute_app',
  'dispute_resp',
  'applicable_law',
  'court_outcome',
]

function parseOverviewPoints(points) {
  const titleCandidates = []
  const fields = []
  for (const p of points || []) {
    const str = String(p)
    const colonIdx = str.indexOf(':')
    if (colonIdx > 0) {
      const label = str.slice(0, colonIdx).trim()
      const value = str.slice(colonIdx + 1).trim()
      fields.push({ label, value })
    } else if (str.trim()) {
      titleCandidates.push(str)
    }
  }
  const title = titleCandidates[0] || ''
  return { title, fields }
}

function NodeCardContent({ node }) {
  const points = Array.isArray(node.points) ? node.points : []
  const isOverview = node.id === 'case_overview'

  if (isOverview) {
    const { title, fields } = parseOverviewPoints(points)
    return (
      <>
        {title && (
          <div style={{ fontWeight: 700, marginBottom: 6 }}>
            {title}
          </div>
        )}
        <div style={{ fontSize: 13 }}>
          {fields.map((f, i) => (
            <div key={i} style={{ marginBottom: 4 }}>
              <span style={{ fontWeight: 600 }}>{f.label}:</span>{' '}
              <span>{f.value}</span>
            </div>
          ))}
        </div>
      </>
    )
  }

  if (points.length === 0) return null
  return (
    <ul style={{ paddingLeft: 18, margin: 0, fontSize: 13 }}>
      {points.map((p, i) => (
        <li key={i} style={{ marginBottom: 4 }}>{p}</li>
      ))}
    </ul>
  )
}

function GraphView({ graph }) {
  const [expandedIds, setExpandedIds] = useState(() => new Set())

  const orderedNodes = useMemo(() => {
    if (!graph || !graph.nodes || !graph.nodes.length) return []
    const byId = new Map(graph.nodes.map((n) => [n.id, n]))
    const ordered = []
    for (const id of VERTICAL_ORDER) {
      if (byId.has(id)) {
        ordered.push(byId.get(id))
        byId.delete(id)
      }
    }
    byId.forEach((n) => ordered.push(n))
    return ordered
  }, [graph])

  const toggle = useCallback((id) => {
    setExpandedIds((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }, [])

  if (!graph) return null
  if (orderedNodes.length === 0) return null

  return (
    <div
      style={{
        marginTop: '1.5rem',
        border: '1px solid #ddd',
        borderRadius: 8,
        background: '#f5f7fb',
        padding: '1rem',
        maxHeight: 700,
        overflowY: 'auto',
      }}
    >
      {orderedNodes.map((node, index) => {
        const num = index + 1
        const isExpanded = expandedIds.has(node.id)
        const isMain = node.type === 'main'
        const hasContent =
          (Array.isArray(node.points) && node.points.length > 0) ||
          node.id === 'case_overview'

        return (
          <div key={node.id}>
            <div
              style={{
                padding: '12px 14px',
                borderRadius: 8,
                border: isMain
                  ? '1px solid #4f81bd'
                  : '1px solid #999',
                background: isMain
                  ? 'linear-gradient(135deg, #e8f1ff, #ffffff)'
                  : '#ffffff',
                boxShadow: '0 1px 4px rgba(0,0,0,0.06)',
              }}
            >
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  gap: 8,
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <span
                    style={{
                      fontWeight: 700,
                      color: '#1f3b6d',
                      minWidth: 24,
                    }}
                  >
                    {num}.
                  </span>
                  <span
                    style={{
                      fontWeight: 700,
                      color: '#1f3b6d',
                      fontSize: 15,
                    }}
                  >
                    {node.label || node.id}
                  </span>
                </div>
                {hasContent && (
                  <button
                    type="button"
                    onClick={() => toggle(node.id)}
                    aria-label={isExpanded ? 'Collapse' : 'Expand'}
                    style={{
                      width: 28,
                      height: 28,
                      borderRadius: 6,
                      border: '1px solid #ccc',
                      background: '#fff',
                      fontSize: 16,
                      lineHeight: 1,
                      cursor: 'pointer',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                    }}
                  >
                    {isExpanded ? '−' : '+'}
                  </button>
                )}
              </div>
              {hasContent && isExpanded && (
                <div
                  style={{
                    marginTop: 12,
                    paddingTop: 12,
                    borderTop: '1px solid rgba(0,0,0,0.08)',
                  }}
                >
                  <NodeCardContent node={node} />
                </div>
              )}
            </div>
            {index < orderedNodes.length - 1 && (
              <div
                style={{
                  display: 'flex',
                  justifyContent: 'center',
                  padding: '8px 0',
                }}
              >
                <span style={{ fontSize: 18, color: '#4f81bd' }}>↓</span>
              </div>
            )}
          </div>
        )
      })}
    </div>
  )
}

export default GraphView
