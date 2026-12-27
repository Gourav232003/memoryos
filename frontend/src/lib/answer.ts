/** Splits an answer into lines, bullets and citation markers. Text is never treated as HTML. */
export type Piece = { text: string } | { cite: number }
export interface Line {
  bullet: boolean
  pieces: Piece[]
}

export function parseAnswer(text: string): Line[] {
  return text
    .split('\n')
    .filter((l) => l.trim())
    .map((line) => {
      const bullet = /^\s*([-*•]|\d+[.)])\s+/.exec(line)
      const body = bullet ? line.slice(bullet[0].length) : line
      const pieces: Piece[] = []
      for (const part of body.split(/(\[\d+\])/)) {
        const cite = /^\[(\d+)\]$/.exec(part)
        if (cite) pieces.push({ cite: Number(cite[1]) })
        else if (part) pieces.push({ text: part.replaceAll('**', '') })
      }
      return { bullet: Boolean(bullet), pieces }
    })
}
