import React from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
import rehypeHighlight from 'rehype-highlight';
import 'katex/dist/katex.min.css';

interface MarkdownRendererProps {
  content: string;
}

/**
 * Convert LaTeX \(...\) and \[...\] delimiters into $...$ and $$...$$
 * outside code blocks/spans so remark-math renders them before Markdown unescapes backslashes.
 */
function normalizeMathDelimiters(markdown: string): string {
  if (!markdown) return '';

  const codePattern = /(```[\s\S]*?```|~~~[\s\S]*?~~~|`[^`\n]+`)/g;
  const parts = markdown.split(codePattern);

  return parts
    .map((part, index) => {
      // Odd indices are fenced or inline code matches — leave untouched
      if (index % 2 === 1) return part;

      // Replace \[ ... \] display math first (supports multiline environments like \begin{cases})
      let normalized = part.replace(
        /\\\[([\s\S]*?)\\\]/g,
        (_match, expr: string) => `\n$$\n${expr.trim()}\n$$\n`
      );

      // Replace \( ... \) inline math
      normalized = normalized.replace(
        /\\\(([\s\S]*?)\\\)/g,
        (_match, expr: string) => `$${expr.trim()}$`
      );

      return normalized;
    })
    .join('');
}

export const MarkdownRenderer: React.FC<MarkdownRendererProps> = ({ content }) => {
  const normalizedContent = normalizeMathDelimiters(content);

  return (
    <div className="markdown-body max-w-none space-y-2 leading-relaxed">
      <ReactMarkdown
        remarkPlugins={[remarkGfm, remarkMath]}
        rehypePlugins={[[rehypeKatex, { strict: false, throwOnError: false }], rehypeHighlight]}
      >
        {normalizedContent}
      </ReactMarkdown>
    </div>
  );
};
