<script lang="ts">
export interface CitationClickPayload {
  doc: string;
  chunk: string;
  raw: string;
}
</script>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue';
import { t } from '@/i18n';
import AhIcon from '@/components/ui/AhIcon.vue';

const props = withDefaults(
  defineProps<{
    content: string;
    compact?: boolean;
  }>(),
  {
    compact: false,
  },
);

const emit = defineEmits<{
  'citation-click': [payload: CitationClickPayload];
}>();

interface CodeSegment {
  type: 'code';
  id: number;
  lang: string;
  code: string;
}

interface HtmlSegment {
  type: 'html';
  id: number;
  html: string;
}

type MarkdownSegment = CodeSegment | HtmlSegment;

const copiedIdx = ref<number | null>(null);
const copyErrorIdx = ref<number | null>(null);
let copyResetTimer: ReturnType<typeof setTimeout> | null = null;

function escapeHtml(input: string): string {
  return input
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function sanitizeUrl(rawUrl: string): string | null {
  const unescaped = rawUrl
    .replace(/&amp;/g, '&')
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'")
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>');

  const decoded = unescaped
    .replace(/&#(\d+);?/g, (_, dec: string) => {
      const code = Number(dec);
      return Number.isFinite(code) ? String.fromCharCode(code) : '';
    })
    .replace(/&#x([0-9a-fA-F]+);?/g, (_, hex: string) => {
      const code = parseInt(hex, 16);
      return Number.isFinite(code) ? String.fromCharCode(code) : '';
    });

  const compact = decoded.replace(/[\u0000-\u0020\u007F]+/g, '').trim();
  if (!compact) return null;

  if (/^(?:\/(?!\/)|\.\/|\.\.\/|#)/.test(compact)) {
    return unescaped.trim();
  }

  const schemeMatch = /^([a-zA-Z][a-zA-Z0-9+.-]*):/.exec(compact);
  if (schemeMatch?.[1]) {
    const scheme = schemeMatch[1].toLowerCase();
    if (scheme === 'http' || scheme === 'https' || scheme === 'mailto') {
      return unescaped.trim();
    }
    return null;
  }

  return null;
}

function formatEmphasis(text: string): string {
  let out = text;
  out = out.replace(/\*\*\*([^*\n]+)\*\*\*/g, '<strong><em>$1</em></strong>');
  out = out.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>');
  out = out.replace(/__([^_\n]+)__/g, '<strong>$1</strong>');
  out = out.replace(/\*([^*\n]+)\*/g, '<em>$1</em>');
  out = out.replace(
    /(^|[\s(])_([^_\n]+)_(?=[\s).,!?:;]|$)/g,
    '$1<em>$2</em>',
  );
  out = out.replace(/~~([^~\n]+)~~/g, '<del>$1</del>');
  return out;
}

interface CodePlaceholder {
  html: string;
  plainEscaped: string;
}

function restoreCodeAsPlain(text: string, codePlaceholders: CodePlaceholder[]): string {
  return text.replace(/\u0000CODE:(\d+)\u0000/g, (_, idxStr: string) => {
    return codePlaceholders[Number(idxStr)]?.plainEscaped ?? '';
  });
}

function replaceLinks(
  input: string,
  tagPlaceholders: string[],
  codePlaceholders: CodePlaceholder[],
): string {
  let out = '';
  let i = 0;

  while (i < input.length) {
    if (input[i] === '[') {
      const closeBracket = input.indexOf(']', i + 1);
      if (
        closeBracket > i + 1 &&
        input[closeBracket + 1] === '(' &&
        !input.slice(i + 1, closeBracket).includes('\n')
      ) {
        const openParen = closeBracket + 1;
        let depth = 1;
        let j = openParen + 1;
        let closeParen = -1;
        let inQuotes = false;

        while (j < input.length) {
          const ch = input[j];
          if (ch === '\n') break;

          if (input.startsWith('&quot;', j)) {
            const escapedQuote = j > openParen + 1 && input[j - 1] === '\\';
            if (!escapedQuote) {
              if (inQuotes) {
                inQuotes = false;
              } else if (j > openParen + 1 && /\s/.test(input[j - 1] ?? '')) {
                inQuotes = true;
              }
            }
            j += 6;
            continue;
          }

          if (ch === '"') {
            const escapedQuote = j > openParen + 1 && input[j - 1] === '\\';
            if (!escapedQuote) {
              if (inQuotes) {
                inQuotes = false;
              } else if (j > openParen + 1 && /\s/.test(input[j - 1] ?? '')) {
                inQuotes = true;
              }
            }
            j++;
            continue;
          }

          if (!inQuotes) {
            if (ch === '(') {
              depth++;
            } else if (ch === ')') {
              depth--;
              if (depth === 0) {
                closeParen = j;
                break;
              }
            }
          }
          j++;
        }

        if (closeParen > openParen + 1) {
          const label = input.slice(i + 1, closeBracket);
          const rawTarget = input.slice(openParen + 1, closeParen);
          const titleSplit = /^([\s\S]+?)\s+(?:&quot;|")[^"]*(?:&quot;|")\s*$/.exec(
            rawTarget.trim(),
          );
          const urlWithPlaceholders = titleSplit?.[1] ?? rawTarget;
          const url = restoreCodeAsPlain(urlWithPlaceholders, codePlaceholders);
          const safe = sanitizeUrl(url);
          const formattedLabel = formatEmphasis(label);
          const tagHtml =
            safe !== null
              ? `<a class="md-link" href="${escapeHtml(safe)}" target="_blank" rel="noopener noreferrer">${formattedLabel}</a>`
              : `<span class="md-unsafe-link" title="${escapeHtml(t('markdown.blockedUnsafeUrl'))}">${formattedLabel}</span>`;
          const idx = tagPlaceholders.length;
          tagPlaceholders.push(tagHtml);
          out += `\u0000TAG:${idx}\u0000`;
          i = closeParen + 1;
          continue;
        }
      }
    }

    out += input[i];
    i++;
  }

  return out;
}

function formatInline(rawText: string): string {
  const clean = rawText.replace(/\u0000/g, '');
  const codePlaceholders: CodePlaceholder[] = [];
  const tagPlaceholders: string[] = [];

  const withPlaceholders = clean.replace(/`([^`\n]+)`/g, (_, code: string) => {
    const idx = codePlaceholders.length;
    const escapedCode = escapeHtml(code);
    codePlaceholders.push({
      html: `<code class="md-inline-code">${escapedCode}</code>`,
      plainEscaped: `\`${escapedCode}\``,
    });
    return `\u0000CODE:${idx}\u0000`;
  });

  const escaped = escapeHtml(withPlaceholders);

  // Links [label](url) or [label](url "title") with balanced parentheses, placeholder-protected
  let formatted = replaceLinks(escaped, tagPlaceholders, codePlaceholders);

  // Citations [doc#chunk] (after links so [doc#1](https://...) renders as link), placeholder-protected
  formatted = formatted.replace(
    /\[([^\]#\n]+)#([^\]\s\n]+)\]/g,
    (_, doc: string, chunk: string) => {
      const idx = tagPlaceholders.length;
      const docAttr = restoreCodeAsPlain(doc, codePlaceholders);
      const chunkAttr = restoreCodeAsPlain(chunk, codePlaceholders);
      tagPlaceholders.push(
        `<button type="button" class="md-citation-badge" data-testid="md-citation-badge" data-citation-doc="${docAttr}" data-citation-chunk="${chunkAttr}">[${doc}#${chunk}]</button>`,
      );
      return `\u0000TAG:${idx}\u0000`;
    },
  );

  // Bold + italic / Bold / Italic / Strikethrough (runs only on non-tag prose)
  formatted = formatEmphasis(formatted);

  formatted = formatted.replace(/\u0000TAG:(\d+)\u0000/g, (_, idxStr: string) => {
    return tagPlaceholders[Number(idxStr)] ?? '';
  });

  return formatted.replace(/\u0000CODE:(\d+)\u0000/g, (_, idxStr: string) => {
    return codePlaceholders[Number(idxStr)]?.html ?? '';
  });
}

function isTableSeparator(line: string): boolean {
  return /^\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)*\|?\s*$/.test(line);
}

function parseTableRow(line: string): string[] {
  const trimmed = line.trim();
  const stripped = trimmed.replace(/^\|/, '').replace(/\|$/, '');
  return stripped.split('|').map((cell) => cell.trim());
}

function isBlockBoundary(lines: string[], idx: number): boolean {
  const line = lines[idx] ?? '';
  if (!line.trim()) return true;
  if (/^#{1,6}\s+/.test(line)) return true;
  if (/^(?:---|\*\*\*|___)\s*$/.test(line)) return true;
  if (/^>\s?/.test(line)) return true;
  if (/^\s*[-*+]\s+/.test(line)) return true;
  if (/^\s*\d+\.\s+/.test(line)) return true;
  if (
    line.includes('|') &&
    idx + 1 < lines.length &&
    isTableSeparator(lines[idx + 1] ?? '')
  ) {
    return true;
  }
  return false;
}

function renderProseLines(lines: string[]): string {
  const out: string[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i] ?? '';
    if (!line.trim()) {
      i++;
      continue;
    }

    const headingMatch = /^(#{1,6})\s+(.+)$/.exec(line);
    if (headingMatch?.[1] && headingMatch[2] !== undefined) {
      const level = headingMatch[1].length;
      out.push(`<h${level} class="md-h${level}">${formatInline(headingMatch[2])}</h${level}>`);
      i++;
      continue;
    }

    if (/^(?:---|\*\*\*|___)\s*$/.test(line)) {
      out.push('<hr class="md-hr" />');
      i++;
      continue;
    }

    if (/^>\s?/.test(line)) {
      const quoteLines: string[] = [];
      while (i < lines.length && /^>\s?/.test(lines[i] ?? '')) {
        quoteLines.push((lines[i] ?? '').replace(/^>\s?/, ''));
        i++;
      }
      out.push(
        `<blockquote class="md-blockquote"><p>${quoteLines.map(formatInline).join('<br />')}</p></blockquote>`,
      );
      continue;
    }

    if (
      line.includes('|') &&
      i + 1 < lines.length &&
      isTableSeparator(lines[i + 1] ?? '')
    ) {
      const headers = parseTableRow(line);
      i += 2;
      const bodyRows: string[][] = [];
      while (i < lines.length) {
        const rowLine = lines[i] ?? '';
        if (!rowLine.trim() || !rowLine.includes('|')) break;
        bodyRows.push(parseTableRow(rowLine));
        i++;
      }
      const thead = `<thead><tr>${headers.map((h) => `<th>${formatInline(h)}</th>`).join('')}</tr></thead>`;
      const tbody = `<tbody>${bodyRows
        .map(
          (cells) =>
            `<tr>${headers.map((_, colIdx) => `<td>${formatInline(cells[colIdx] ?? '')}</td>`).join('')}</tr>`,
        )
        .join('')}</tbody>`;
      out.push(`<div class="table-scroll"><table class="md-table">${thead}${tbody}</table></div>`);
      continue;
    }

    if (/^\s*[-*+]\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length) {
        const m = /^\s*[-*+]\s+(.+)$/.exec(lines[i] ?? '');
        if (!m?.[1]) break;
        items.push(`<li>${formatInline(m[1])}</li>`);
        i++;
      }
      out.push(`<ul class="md-list md-ul">${items.join('')}</ul>`);
      continue;
    }

    if (/^\s*\d+\.\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length) {
        const m = /^\s*\d+\.\s+(.+)$/.exec(lines[i] ?? '');
        if (!m?.[1]) break;
        items.push(`<li>${formatInline(m[1])}</li>`);
        i++;
      }
      out.push(`<ol class="md-list md-ol">${items.join('')}</ol>`);
      continue;
    }

    const paraLines: string[] = [line];
    i++;
    while (i < lines.length && !isBlockBoundary(lines, i)) {
      paraLines.push(lines[i] ?? '');
      i++;
    }
    out.push(`<p class="md-p">${paraLines.map(formatInline).join('<br />')}</p>`);
  }

  return out.join('');
}

const segments = computed<MarkdownSegment[]>(() => {
  const normalized = (props.content ?? '').replace(/\r\n/g, '\n').replace(/\r/g, '\n');
  if (!normalized) return [];

  const lines = normalized.split('\n');
  const result: MarkdownSegment[] = [];
  let proseBuffer: string[] = [];
  let inFence = false;
  let fenceChar = '';
  let fenceLang = '';
  let codeBuffer: string[] = [];
  let segSeq = 0;

  function flushProse(): void {
    if (proseBuffer.length === 0) return;
    const html = renderProseLines(proseBuffer);
    proseBuffer = [];
    if (html) {
      result.push({ type: 'html', id: segSeq++, html });
    }
  }

  for (const line of lines) {
    if (!inFence) {
      const openMatch = /^\s*(```|~~~)([a-zA-Z0-9_+-]*)\s*$/.exec(line);
      if (openMatch?.[1]) {
        flushProse();
        inFence = true;
        fenceChar = openMatch[1];
        fenceLang = openMatch[2] || 'text';
        codeBuffer = [];
      } else {
        proseBuffer.push(line);
      }
    } else {
      const closeMatch = /^\s*(```|~~~)\s*$/.exec(line);
      if (closeMatch?.[1] === fenceChar) {
        result.push({
          type: 'code',
          id: segSeq++,
          lang: fenceLang,
          code: codeBuffer.join('\n'),
        });
        inFence = false;
        fenceChar = '';
        fenceLang = '';
        codeBuffer = [];
      } else {
        codeBuffer.push(line);
      }
    }
  }

  if (inFence) {
    result.push({
      type: 'code',
      id: segSeq++,
      lang: fenceLang,
      code: codeBuffer.join('\n'),
    });
  } else {
    flushProse();
  }

  return result;
});

async function copyCode(idx: number, text: string): Promise<void> {
  let ok = false;
  if (
    typeof navigator !== 'undefined' &&
    navigator.clipboard &&
    typeof navigator.clipboard.writeText === 'function'
  ) {
    try {
      await navigator.clipboard.writeText(text);
      ok = true;
    } catch {
      ok = false;
    }
  }

  if (!ok && typeof document !== 'undefined') {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    try {
      ok = typeof document.execCommand === 'function' && document.execCommand('copy');
    } catch {
      ok = false;
    } finally {
      document.body.removeChild(ta);
    }
  }

  if (copyResetTimer !== null) {
    clearTimeout(copyResetTimer);
  }
  if (ok) {
    copiedIdx.value = idx;
    copyErrorIdx.value = null;
  } else {
    copiedIdx.value = null;
    copyErrorIdx.value = idx;
  }
  copyResetTimer = setTimeout(() => {
    copiedIdx.value = null;
    copyErrorIdx.value = null;
  }, 1800);
}

function handleContainerClick(event: MouseEvent): void {
  const target = (event.target as HTMLElement | null)?.closest<HTMLElement>('[data-citation-doc]');
  if (!target) return;
  const doc = target.getAttribute('data-citation-doc') ?? '';
  const chunk = target.getAttribute('data-citation-chunk') ?? '';
  emit('citation-click', {
    doc,
    chunk,
    raw: `[${doc}#${chunk}]`,
  });
}

onBeforeUnmount(() => {
  if (copyResetTimer !== null) {
    clearTimeout(copyResetTimer);
  }
});
</script>

<template>
  <div
    class="md-view"
    :class="{ 'is-compact': compact }"
    data-testid="markdown-view"
    @click="handleContainerClick"
  >
    <template v-for="seg in segments" :key="seg.id">
      <div v-if="seg.type === 'code'" class="md-code-block" data-testid="md-code-block">
        <div class="md-code-header">
          <span class="md-code-lang font-mono" data-testid="md-code-lang">{{ seg.lang }}</span>
          <button
            type="button"
            class="md-copy-btn"
            data-testid="md-copy-btn"
            @click="copyCode(seg.id, seg.code)"
          >
            <AhIcon :name="copiedIdx === seg.id ? 'check' : 'copy'" :size="13" />
            <span>{{
              copiedIdx === seg.id
                ? t('markdown.copied')
                : copyErrorIdx === seg.id
                  ? t('markdown.copyFailed')
                  : t('markdown.copy')
            }}</span>
          </button>
        </div>
        <pre class="md-code-pre"><code>{{ seg.code }}</code></pre>
      </div>

      <!-- eslint-disable-next-line vue/no-v-html -->
      <div v-else class="md-prose" v-html="seg.html" />
    </template>
  </div>
</template>

<style scoped>
.md-view {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  min-width: 0;
  color: var(--text-primary);
  font-size: var(--text-base);
  line-height: 1.6;
  overflow-wrap: anywhere;
}

.md-view.is-compact {
  gap: var(--space-2);
  font-size: var(--text-sm);
}

.md-prose {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  min-width: 0;
}

.md-prose :deep(.md-h1),
.md-prose :deep(.md-h2),
.md-prose :deep(.md-h3),
.md-prose :deep(.md-h4),
.md-prose :deep(.md-h5),
.md-prose :deep(.md-h6) {
  margin: var(--space-1) 0 0;
  font-weight: 600;
  color: var(--text-primary);
  line-height: 1.3;
}

.md-prose :deep(.md-h1) {
  font-size: var(--text-xl);
}
.md-prose :deep(.md-h2) {
  font-size: var(--text-lg);
}
.md-prose :deep(.md-h3) {
  font-size: var(--text-md);
}
.md-prose :deep(.md-h4),
.md-prose :deep(.md-h5),
.md-prose :deep(.md-h6) {
  font-size: var(--text-base);
}

.md-prose :deep(.md-hr) {
  border: 0;
  border-top: 1px solid var(--border-subtle);
  margin: var(--space-2) 0;
}

.md-prose :deep(.md-blockquote) {
  margin: 0;
  padding: var(--space-2) var(--space-3);
  border-left: 3px solid var(--accent-primary);
  background-color: var(--bg-elevated);
  border-radius: 0 var(--radius-sm) var(--radius-sm) 0;
  color: var(--text-secondary);
}

.md-prose :deep(.md-ul),
.md-prose :deep(.md-ol) {
  padding-left: var(--space-5);
  margin: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.md-prose :deep(.md-ul) {
  list-style: disc;
}

.md-prose :deep(.md-ol) {
  list-style: decimal;
}

.md-prose :deep(.md-inline-code) {
  padding: 1px 6px;
  border-radius: var(--radius-sm);
  background-color: var(--bg-inset);
  border: 1px solid var(--border-subtle);
  font-family: var(--font-mono);
  font-size: 0.85em;
}

.md-prose :deep(.md-link) {
  color: var(--accent-primary-hover);
  text-decoration: underline;
  text-underline-offset: 2px;
}

.md-prose :deep(.md-unsafe-link) {
  color: var(--text-muted);
  text-decoration: line-through;
}

.md-prose :deep(.md-citation-badge) {
  display: inline-flex;
  align-items: center;
  padding: 1px 6px;
  margin: 0 2px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--domain-wiki);
  background-color: var(--domain-wiki-soft);
  color: var(--domain-wiki);
  font-family: var(--font-mono);
  font-size: var(--text-xs);
  line-height: 1.3;
  vertical-align: baseline;
}

.md-prose :deep(.md-citation-badge:hover) {
  filter: brightness(1.15);
}

.md-prose :deep(.md-table) {
  width: 100%;
  border-collapse: collapse;
  font-size: var(--text-sm);
}

.md-prose :deep(.md-table th),
.md-prose :deep(.md-table td) {
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--border-subtle);
  text-align: left;
}

.md-prose :deep(.md-table th) {
  background-color: var(--bg-elevated);
  font-weight: 600;
}

.md-code-block {
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  background-color: var(--bg-inset);
  overflow: hidden;
  min-width: 0;
}

.md-code-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  padding: 6px var(--space-3);
  background-color: var(--bg-surface);
  border-bottom: 1px solid var(--border-subtle);
}

.md-code-lang {
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

.md-copy-btn {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  padding: 2px 6px;
  border: none;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-secondary);
  font-size: var(--text-xs);
}

.md-copy-btn:hover {
  background-color: var(--bg-hover);
  color: var(--text-primary);
}

.md-code-pre {
  margin: 0;
  border: none;
  border-radius: 0;
  max-width: 100%;
  overflow-x: auto;
}
</style>
