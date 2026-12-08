/** Locate `snippet` inside `content` (whitespace/case tolerant) and wrap it in <mark>. */

function normalizeWithMap(text: string): { norm: string; map: number[] } {
  let norm = "";
  const map: number[] = [];
  let prevSpace = false;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (/\s/.test(ch)) {
      if (prevSpace) continue;
      prevSpace = true;
      norm += " ";
    } else {
      prevSpace = false;
      norm += ch.toLowerCase();
    }
    map.push(i);
  }
  return { norm, map };
}

function cleanSnippet(snippet: string): string {
  return snippet
    .replace(/^[\s.…]+|[\s.…]+$/g, "")
    .replace(/\s+/g, " ")
    .toLowerCase();
}

export function findSnippetRange(content: string, snippet: string | null | undefined): [number, number] | null {
  if (!snippet) return null;
  const target = cleanSnippet(snippet);
  if (target.length < 8) return null;
  const { norm, map } = normalizeWithMap(content);
  const candidates = [target, target.slice(0, 120), target.slice(0, 60), target.slice(-60)];
  for (const cand of candidates) {
    if (cand.length < 8) continue;
    const idx = norm.indexOf(cand);
    if (idx >= 0) {
      // Extend a prefix match toward the full snippet length when possible.
      const endNorm = Math.min(norm.length, idx + (cand === target.slice(-60) ? cand.length : target.length));
      const start = map[idx];
      const end = (map[endNorm - 1] ?? map[map.length - 1]) + 1;
      return [start, end];
    }
  }
  return null;
}

export function HighlightedText({ content, snippet }: { content: string; snippet?: string | null }) {
  const range = findSnippetRange(content, snippet);
  if (!range) return <>{content}</>;
  const [s, e] = range;
  return (
    <>
      {content.slice(0, s)}
      <mark className="snippet-highlight" data-highlight>
        {content.slice(s, e)}
      </mark>
      {content.slice(e)}
    </>
  );
}
