import { expect, it } from 'vitest';
import { citationLabel, formatConversationMarkdown, formatMessageMarkdown } from '../src/utils/export';

it('distinguishes identical filenames and pages while deduplicating the same source', () => {
  const sources = [41, 75, 41].map(document_id => ({
    document_id, filename: 'report.pdf', page: 2, content: 'excerpt',
  }));
  const message = {
    id: 1, role: 'assistant' as const, content: 'Answer', created_at: '', sources,
  };
  const answer = formatMessageMarkdown(message);
  const markdown = formatConversationMarkdown('Comparison', [message]);
  expect(answer).toContain('#41 · report.pdf');
  expect(answer).toContain('#75 · report.pdf');
  expect(markdown).toContain(answer);
  expect(markdown).toContain('#41 · report.pdf (Page 2)');
  expect(markdown).toContain('#75 · report.pdf (Page 2)');
  expect(markdown.match(/report\.pdf/g)).toHaveLength(2);
  expect(citationLabel({ ...sources[0], document_id: null })).toBe('report.pdf');
});
