export interface User {
  id: string
  email: string
  name: string
  created_at: string
}

export interface Doc {
  id: string
  title: string
  filename: string
  file_type: 'pdf' | 'docx' | 'txt' | 'md' | 'csv'
  size_bytes: number
  version: number
  is_current: boolean
  tags: string[]
  meta: {
    flagged_passages?: number
    near_duplicate_of?: { id: string; title: string; similarity: number } | null
    pages?: number
    author?: string
    [k: string]: unknown
  }
  status: 'queued' | 'processing' | 'ready' | 'failed'
  error: string | null
  summary: string | null
  word_count: number
  chunk_count: number
  created_at: string
}

export interface Passage {
  id: string
  ordinal: number
  text: string
  heading: string | null
  page: number | null
  flagged: boolean
}

export interface RelatedDoc {
  document_id: string
  title: string
  score: number
  surprise: number
  shared: string[]
  excerpt: string
  their_excerpt: string
}

export type MemoryKind = 'fact' | 'definition' | 'event' | 'preference' | 'note'

export interface Memory {
  id: string
  content: string
  kind: MemoryKind
  status: 'active' | 'outdated'
  status_reason: string | null
  origin: 'document' | 'conversation' | 'manual'
  importance: number
  confidence: number
  pinned: boolean
  event_date: string | null
  access_count: number
  created_at: string
  updated_at: string
  entities: { id: string; name: string }[]
  evidence: {
    excerpt: string
    score: number
    document_id: string | null
    document_title: string | null
    chunk_id: string | null
    from_conversation: boolean
    current: boolean
  }[]
  contradicted: boolean
}

export interface Period {
  period: string
  memories: number
  kinds: Record<string, number>
  documents: { id: string; title: string; version: number }[]
  concepts: { id: string; name: string }[]
  highlights: { id: string; content: string; kind: MemoryKind; confidence: number }[]
}

export interface Hit {
  kind: 'chunk' | 'memory'
  id: string
  text: string
  score: number
  title: string
  document_id: string | null
  heading: string | null
  page: number | null
  confidence: number | null
  vector_rank: number | null
  keyword_rank: number | null
  flagged: boolean
}

export interface SearchResult {
  interpreted_as: string
  since: string | null
  until: string | null
  hits: Hit[]
  memories: Hit[]
  timings: Record<string, number>
}

export type EntityType =
  | 'concept'
  | 'person'
  | 'organisation'
  | 'place'
  | 'event'
  | 'work'
  | 'document'

export interface GraphNode {
  id: string
  name: string
  type: EntityType
  mentions: number
  documents: number
  degree: number
}

export interface GraphEdge {
  id: string
  source: string
  target: string
  type: string
  confidence: number
}

export interface Graph {
  nodes: GraphNode[]
  edges: GraphEdge[]
  total_entities: number
  total_relations: number
}

export interface EntityDetail {
  id: string
  name: string
  type: EntityType
  first_seen: string
  mentions: number
  documents: { id: string; title: string; mentions: number }[]
  memories: { id: string; content: string; kind: MemoryKind; confidence: number }[]
  relations: {
    id: string
    type: string
    confidence: number
    source: { id: string; name: string }
    target: { id: string; name: string }
    evidence: { excerpt: string; document_id: string; title: string }[]
  }[]
}

export interface EntityHit {
  id: string
  name: string
  type: EntityType
  mentions: number
}

export interface Source {
  kind: 'chunk' | 'memory' | 'message'
  id: string
  document_id: string | null
  conversation_id: string | null
  title: string
  heading: string | null
  page: number | null
  excerpt: string
  score: number
  confidence: number | null
}

export interface Message {
  id: string
  role: 'user' | 'assistant'
  content: string
  sources: Source[]
  meta: {
    provider?: string
    abstained?: boolean
    computed?: boolean
    checks?: { text: string; supported: boolean; score: number; source: number | null }[]
    removed?: string[]
    notice?: string | null
    remembered?: string[]
    latency_ms?: number
  }
}

export interface Conversation {
  id: string
  title: string
  created_at: string
  updated_at: string
}

export interface Connection {
  id: string
  score: number
  similarity: number
  surprise: number
  shared: string[]
  a: { id: string; title: string; excerpt: string }
  b: { id: string; title: string; excerpt: string }
}

export interface Topic {
  id: string
  label: string
  keywords: string[]
  passages: number
  documents: number
  cohesion?: number
}

export interface Gaps {
  concepts: {
    entity_id: string
    name: string
    score: number
    depth: number
    reasons: string[]
  }[]
  questions: { question: string; times: number; last_asked: string }[]
}

export interface Contradiction {
  id: string
  score: number
  explanation: string
  status: string
  resolution: string | null
  created_at: string
  memory_a: Memory
  memory_b: Memory
}

export interface Recommendation {
  entity_id: string
  name: string
  score: number
  interest: number
  novelty: number
  connectivity: number
  related_to: string[]
}

export interface PathStep {
  entity_id: string
  name: string
  role: 'before' | 'target' | 'after'
  depth: number
  status: 'known' | 'partial' | 'new'
  documents: { id: string; title: string; mentions: number }[]
}

export interface DashboardData {
  totals: {
    documents: number
    documents_this_week: number
    memories: number
    memories_this_week: number
    entities: number
    relations: number
    words: number
    open_contradictions: number
    processing: number
  }
  entity_types: Record<string, number>
  average_confidence: number | null
  topics: Topic[]
  growth: { date: string; documents: number; memories: number; concepts: number }[]
  retrieval: {
    questions: number
    answered: number
    median_ms: number | null
    p95_ms: number | null
    average_relevance: number | null
    daily: { date: string; answered: number; unanswered: number }[]
  }
  activity: { id: string; kind: string; title: string; ref_id: string | null; at: string }[]
}

export interface AppSettings {
  llm_provider: string
  remember_conversations: boolean
  providers: { name: string; label: string; external: boolean }[]
}
