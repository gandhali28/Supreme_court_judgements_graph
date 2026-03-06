import { useState, useEffect, useCallback } from 'react'
import GraphView from './GraphView.jsx'

const API_BASE = '/api'

export default function App() {
  const [years, setYears] = useState([])
  const [year, setYear] = useState('')
  const [caseIdentifiers, setCaseIdentifiers] = useState([])
  const [caseId, setCaseId] = useState('')
  const [loadingYears, setLoadingYears] = useState(true)
  const [loadingCases, setLoadingCases] = useState(false)
  const [loadingDownload, setLoadingDownload] = useState(false)
  const [loadingGraph, setLoadingGraph] = useState(false)
  const [graph, setGraph] = useState(null)
  const [message, setMessage] = useState({ type: null, text: '' })

  useEffect(() => {
    let cancelled = false
    setLoadingYears(true)
    fetch(`${API_BASE}/years`)
      .then((res) => {
        if (!res.ok) throw new Error(res.statusText)
        return res.json()
      })
      .then((data) => {
        if (!cancelled) setYears(data.years || [])
      })
      .catch((err) => {
        if (!cancelled) setMessage({ type: 'error', text: `Failed to load years: ${err.message}` })
      })
      .finally(() => {
        if (!cancelled) setLoadingYears(false)
      })
    return () => { cancelled = true }
  }, [])

  useEffect(() => {
    if (!year) {
      setCaseIdentifiers([])
      setCaseId('')
      setGraph(null)
      return
    }
    let cancelled = false
    setLoadingCases(true)
    setCaseId('')
    setCaseIdentifiers([])
    fetch(`${API_BASE}/cases?year=${encodeURIComponent(year)}`)
      .then((res) => {
        if (!res.ok) throw new Error(res.statusText)
        return res.json()
      })
      .then((data) => {
        if (!cancelled) setCaseIdentifiers(data.case_identifiers || [])
      })
      .catch((err) => {
        if (!cancelled) setMessage({ type: 'error', text: `Failed to load cases: ${err.message}` })
      })
      .finally(() => {
        if (!cancelled) setLoadingCases(false)
      })
    return () => { cancelled = true }
  }, [year])

  const handleDownload = useCallback(() => {
    if (!year || !caseId) {
      setMessage({ type: 'error', text: 'Please select both year and case.' })
      return
    }
    setMessage({ type: null, text: '' })
    setLoadingDownload(true)
    const params = new URLSearchParams({ year, case_id: caseId })
    fetch(`${API_BASE}/download?${params}`, { method: 'GET' })
      .then(async (res) => {
        const text = await res.text()
        if (!res.ok) {
          try {
            const d = JSON.parse(text)
            throw new Error(d.detail || res.statusText)
          } catch (e) {
            if (e instanceof SyntaxError) throw new Error(text || res.statusText)
            throw e
          }
        }
        return text ? JSON.parse(text) : {}
      })
      .then((data) => {
        setMessage({
          type: 'success',
          text: data.ok
            ? `Documents downloaded to Case-documents: ${data.pdf_path || ''}, ${data.metadata_path || ''}`
            : 'Download completed.',
        })
      })
      .catch((err) => {
        setMessage({ type: 'error', text: err.message || 'Download failed.' })
      })
      .finally(() => setLoadingDownload(false))
  }, [year, caseId])

  const handleShowGraph = useCallback(() => {
    if (!year || !caseId) {
      setMessage({ type: 'error', text: 'Please select both year and case.' })
      return
    }
    setMessage({ type: null, text: '' })
    setLoadingGraph(true)
    const params = new URLSearchParams({ year, case_id: caseId })
    fetch(`${API_BASE}/graph?${params}`, { method: 'GET' })
      .then(async (res) => {
        const text = await res.text()
        if (!res.ok) {
          try {
            const d = JSON.parse(text)
            throw new Error(d.detail || res.statusText)
          } catch (e) {
            if (e instanceof SyntaxError) throw new Error(text || res.statusText)
            throw e
          }
        }
        return text ? JSON.parse(text) : {}
      })
      .then((data) => {
        if (data && data.graph) {
          setGraph(data.graph)
          setMessage({ type: 'success', text: 'Graph generated successfully.' })
        } else {
          setGraph(null)
          setMessage({ type: 'error', text: 'Graph data not found in response.' })
        }
      })
      .catch((err) => {
        setGraph(null)
        setMessage({ type: 'error', text: err.message || 'Failed to generate graph.' })
      })
      .finally(() => setLoadingGraph(false))
  }, [year, caseId])

  return (
    <div style={{ maxWidth: 560, margin: '0 auto' }}>
      <h1 style={{ marginBottom: '1.5rem' }}>Supreme Court Document Selection</h1>
      <p style={{ color: '#666', marginBottom: '1.5rem' }}>
        Select a year and case to download the judgment PDF and metadata to the Case-documents folder.
      </p>

      <div style={{ marginBottom: '1rem' }}>
        <label htmlFor="year" style={{ display: 'block', marginBottom: 4, fontWeight: 500 }}>Year</label>
        <select
          id="year"
          value={year}
          onChange={(e) => setYear(e.target.value)}
          disabled={loadingYears}
          style={{ width: '100%', padding: '8px 12px', fontSize: 16 }}
        >
          <option value="">-- Select year --</option>
          {years.map((y) => (
            <option key={y} value={y}>{y}</option>
          ))}
        </select>
        {loadingYears && <span style={{ marginLeft: 8, color: '#666' }}>Loading…</span>}
      </div>

      <div style={{ marginBottom: '1rem' }}>
        <label htmlFor="case_identifier" style={{ display: 'block', marginBottom: 4, fontWeight: 500 }}>Case identifier</label>
        <select
          id="case_identifier"
          value={caseId}
          onChange={(e) => setCaseId(e.target.value)}
          disabled={!year || loadingCases}
          style={{ width: '100%', padding: '8px 12px', fontSize: 16 }}
        >
          <option value="">-- Select case --</option>
          {caseIdentifiers.map((id) => (
            <option key={id} value={id}>{id}</option>
          ))}
        </select>
        {loadingCases && <span style={{ marginLeft: 8, color: '#666' }}>Loading…</span>}
      </div>

      <div style={{ display: 'flex', gap: '0.75rem', marginBottom: '0.5rem' }}>
        <button
          type="button"
          onClick={handleDownload}
          disabled={!year || !caseId || loadingDownload}
          style={{
            padding: '10px 20px',
            fontSize: 16,
            cursor: !year || !caseId || loadingDownload ? 'not-allowed' : 'pointer',
            opacity: !year || !caseId || loadingDownload ? 0.7 : 1,
          }}
        >
          {loadingDownload ? 'Downloading…' : 'Download documents'}
        </button>
        <button
          type="button"
          onClick={handleShowGraph}
          disabled={!year || !caseId || loadingGraph}
          style={{
            padding: '10px 20px',
            fontSize: 16,
            cursor: !year || !caseId || loadingGraph ? 'not-allowed' : 'pointer',
            opacity: !year || !caseId || loadingGraph ? 0.7 : 1,
          }}
        >
          {loadingGraph ? 'Generating graph…' : 'Show graph'}
        </button>
      </div>

      {message.text && (
        <div
          role="alert"
          style={{
            marginTop: '1rem',
            padding: 12,
            borderRadius: 6,
            backgroundColor: message.type === 'error' ? '#fee' : '#efe',
            color: message.type === 'error' ? '#c00' : '#060',
          }}
        >
          {message.text}
        </div>
      )}

      {graph && (
        <GraphView graph={graph} />
      )}
    </div>
  )
}
