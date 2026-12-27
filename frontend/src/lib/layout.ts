import { forceCenter, forceCollide, forceLink, forceManyBody, forceSimulation, forceX, forceY, type SimulationNodeDatum } from 'd3-force'
import type { Graph } from './types'

export const radius = (mentions: number) => Math.min(30, 9 + Math.sqrt(mentions) * 3)

interface Point extends SimulationNodeDatum {
  id: string
  r: number
}

/** A settled force layout. d3-force seeds positions deterministically, so a graph always looks the same. */
export function layout(graph: Graph): Map<string, { x: number; y: number }> {
  const points: Point[] = graph.nodes.map((n) => ({ id: n.id, r: radius(n.mentions) }))
  const known = new Set(points.map((p) => p.id))
  const links = graph.edges
    .filter((e) => known.has(e.source) && known.has(e.target))
    .map((e) => ({ source: e.source, target: e.target }))
  forceSimulation(points)
    .force('link', forceLink<Point, { source: string; target: string }>(links).id((p) => p.id).distance(115).strength(0.3))
    .force('charge', forceManyBody().strength(-420).distanceMax(700))
    .force('collide', forceCollide<Point>((p) => p.r + 34))
    .force('x', forceX(0).strength(0.05))
    .force('y', forceY(0).strength(0.09))
    .force('centre', forceCenter(0, 0))
    .stop()
    .tick(280)
  return new Map(points.map((p) => [p.id, { x: p.x!, y: p.y! }]))
}
