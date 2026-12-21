import { expect, it } from 'vitest';
import { citationLabel, formatConversationMarkdown } from '../src/utils/export';

it('distinguishes identical filenames and pages while deduplicating the same source', () => {
  const sources = [41, 75, 41].map(document_id => ({
    document_id, filename: 'report.pdf', page: 2, content: 'excerpt',
  }));
  const markdown = formatConversationMarkdown('Comparison', [{
    id: 1, role: 'assistant', content: 'Answer', created_at: '', sources,
  }]);
  expect(markdown).toContain('#41 · report.pdf (Page 2)');
  expect(markdown).toContain('#75 · report.pdf (Page 2)');
  expect(markdown.match(/report\.pdf/g)).toHaveLength(2);
  expect(citationLabel({ ...sources[0], document_id: null })).toBe('report.pdf');
});
