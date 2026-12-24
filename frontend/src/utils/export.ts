import type { CitationSource, Message } from '../types';

function safeFilename(name: string, fallback: string): string {
  const cleaned = name.replace(/[^a-z0-9._-]+/gi, '_').replace(/^_+|_+$/g, '');
  return cleaned || fallback;
}

export function downloadMarkdownFile(filenameBase: string, content: string): void {
  const blob = new Blob([content], { type: 'text/markdown;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.setAttribute('download', `${safeFilename(filenameBase, 'export')}.md`);
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

// Match the document number in the private chat selector. Put it first so
// truncating a long filename still leaves a distinguishable label.
export function citationLabel(source: CitationSource): string {
  return source.document_id == null ? source.filename : `#${source.document_id} · ${source.filename}`;
}

function uniqueSources(sources: CitationSource[]): CitationSource[] {
  const seen = new Set<string>();
  return sources.filter((src) => {
    const key = `${src.document_id ?? ''}:${src.filename}:${src.page ?? ''}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

export function formatMessageMarkdown(msg: Message): string {
  if (!msg.sources?.length) return msg.content;
  const labels = uniqueSources(msg.sources).map(src =>
    `- ${citationLabel(src)} (Page ${src.page ?? 'N/A'})`
  );
  return `${msg.content}\n\n*Retrieved Sources:*\n${labels.join('\n')}`;
}

export function formatConversationMarkdown(title: string, messages: Message[]): string {
  let md = `# AI Knowledge Assistant Chat Export\n**Title:** ${title || 'Conversation'}\n**Date:** ${new Date().toLocaleString()}\n\n---\n\n`;
  messages.forEach((msg) => {
    const role = msg.role === 'user' ? 'User' : 'AI Assistant';
    md += `### ${role}\n${formatMessageMarkdown(msg)}\n\n`;
    md += `---\n\n`;
  });
  return md;
}

export function formatSummaryMarkdown(filename: string, summary: string): string {
  return `# Executive Summary: ${filename}\n**Generated:** ${new Date().toLocaleString()}\n\n---\n\n${summary}\n`;
}

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function markdownToSimpleHtml(md: string): string {
  const codeBlocks: string[] = [];
  const withPlaceholders = md.replace(/```[\w-]*\n([\s\S]*?)```/g, (_match, code: string) => {
    const idx = codeBlocks.length;
    codeBlocks.push(`<pre><code>${escapeHtml(code.trimEnd())}</code></pre>`);
    return `@@CODE_BLOCK_${idx}@@`;
  });

  const lines = withPlaceholders.split('\n');
  const htmlParts: string[] = [];
  let listType: 'ul' | 'ol' | null = null;
  let tableRows: string[][] = [];

  const closeList = () => {
    if (listType) {
      htmlParts.push(`</${listType}>`);
      listType = null;
    }
  };

  const inlineFormat = (line: string) =>
    escapeHtml(line)
      .replace(/`([^`]+)`/g, '<code>$1</code>')
      .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
      .replace(/\*([^*]+)\*/g, '<em>$1</em>');

  const flushTable = () => {
    if (tableRows.length === 0) return;
    const header = tableRows[0];
    const body = tableRows.slice(1);
    htmlParts.push('<table><thead><tr>' + header.map((c) => `<th>${inlineFormat(c)}</th>`).join('') + '</tr></thead>');
    if (body.length > 0) {
      htmlParts.push(
        '<tbody>' +
          body.map((r) => '<tr>' + r.map((c) => `<td>${inlineFormat(c)}</td>`).join('') + '</tr>').join('') +
          '</tbody>'
      );
    }
    htmlParts.push('</table>');
    tableRows = [];
  };

  for (const rawLine of lines) {
    const trimmed = rawLine.trim();
    if (!trimmed) {
      closeList();
      flushTable();
      continue;
    }

    if (trimmed.startsWith('|') && trimmed.endsWith('|')) {
      closeList();
      const cells = trimmed
        .slice(1, -1)
        .split('|')
        .map((c) => c.trim());
      if (cells.every((c) => /^:?-{2,}:?$/.test(c))) {
        continue; // Skip Markdown separator row
      }
      tableRows.push(cells);
      continue;
    }
    flushTable();

    if (trimmed.startsWith('@@CODE_BLOCK_') && trimmed.endsWith('@@')) {
      closeList();
      const idx = Number(trimmed.slice(13, -2));
      htmlParts.push(codeBlocks[idx] ?? '');
      continue;
    }
    if (trimmed === '---') {
      closeList();
      htmlParts.push('<hr />');
      continue;
    }
    if (trimmed.startsWith('### ')) {
      closeList();
      htmlParts.push(`<h3>${inlineFormat(trimmed.slice(4))}</h3>`);
    } else if (trimmed.startsWith('## ')) {
      closeList();
      htmlParts.push(`<h2>${inlineFormat(trimmed.slice(3))}</h2>`);
    } else if (trimmed.startsWith('# ')) {
      closeList();
      htmlParts.push(`<h1>${inlineFormat(trimmed.slice(2))}</h1>`);
    } else if (/^[-*]\s+/.test(trimmed)) {
      if (listType !== 'ul') {
        closeList();
        htmlParts.push('<ul>');
        listType = 'ul';
      }
      htmlParts.push(`<li>${inlineFormat(trimmed.replace(/^[-*]\s+/, ''))}</li>`);
    } else if (/^\d+\.\s+/.test(trimmed)) {
      if (listType !== 'ol') {
        closeList();
        htmlParts.push('<ol>');
        listType = 'ol';
      }
      htmlParts.push(`<li>${inlineFormat(trimmed.replace(/^\d+\.\s+/, ''))}</li>`);
    } else {
      closeList();
      htmlParts.push(`<p>${inlineFormat(trimmed)}</p>`);
    }
  }
  closeList();
  flushTable();
  return htmlParts.join('\n');
}

export function exportMarkdownAsPdf(title: string, markdownContent: string): boolean {
  const bodyHtml = markdownToSimpleHtml(markdownContent);
  const iframe = document.createElement('iframe');
  iframe.style.position = 'fixed';
  iframe.style.right = '0';
  iframe.style.bottom = '0';
  iframe.style.width = '0';
  iframe.style.height = '0';
  iframe.style.border = '0';
  document.body.appendChild(iframe);

  const doc = iframe.contentWindow?.document;
  if (!doc || !iframe.contentWindow) {
    document.body.removeChild(iframe);
    return false;
  }

  doc.open();
  doc.write(`<!doctype html>
<html>
<head>
  <meta charset="utf-8" />
  <title>${escapeHtml(title)}</title>
  <style>
    body {
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      color: #0f172a;
      line-height: 1.6;
      max-width: 800px;
      margin: 32px auto;
      padding: 0 24px;
    }
    h1 { font-size: 22px; margin-bottom: 8px; border-bottom: 2px solid #e2e8f0; padding-bottom: 8px; break-after: avoid; page-break-after: avoid; }
    h2 { font-size: 17px; margin-top: 22px; color: #1e293b; break-after: avoid; page-break-after: avoid; }
    h3 { font-size: 14px; margin-top: 16px; color: #334155; break-after: avoid; page-break-after: avoid; }
    p { margin: 8px 0; font-size: 13px; orphans: 3; widows: 3; }
    ul, ol { margin: 8px 0 8px 20px; font-size: 13px; }
    li { margin: 4px 0; break-inside: avoid; page-break-inside: avoid; }
    hr { border: 0; border-top: 1px solid #e2e8f0; margin: 16px 0; }
    code { background: #f1f5f9; padding: 2px 5px; border-radius: 4px; font-size: 12px; }
    pre { background: #f8fafc; border: 1px solid #e2e8f0; padding: 12px; border-radius: 8px; overflow-x: auto; break-inside: avoid; page-break-inside: avoid; }
    pre code { background: none; padding: 0; }
    table { width: 100%; border-collapse: collapse; margin: 12px 0; font-size: 12px; }
    thead { display: table-header-group; }
    tr { break-inside: avoid; page-break-inside: avoid; }
    th, td { border: 1px solid #cbd5e1; padding: 6px 10px; text-align: left; }
    th { background: #f1f5f9; font-weight: 600; }
    @page { margin: 14mm 12mm; }
    @media print {
      body { margin: 0; padding: 16px; }
    }
  </style>
</head>
<body>
  ${bodyHtml}
</body>
</html>`);
  doc.close();

  const cleanup = () => {
    if (iframe.parentNode) {
      iframe.parentNode.removeChild(iframe);
    }
  };

  setTimeout(() => {
    try {
      iframe.contentWindow?.focus();
      iframe.contentWindow?.print();
    } finally {
      setTimeout(cleanup, 1500);
    }
  }, 150);
  return true;
}
